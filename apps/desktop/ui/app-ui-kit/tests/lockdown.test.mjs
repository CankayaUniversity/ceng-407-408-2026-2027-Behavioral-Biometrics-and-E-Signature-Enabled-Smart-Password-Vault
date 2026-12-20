import { test } from "node:test"
import assert from "node:assert/strict"
import { createAutofillHandler } from "../electron/autofill.cjs"
import { FILLED_KEY, FILLED_TTL_MS, MAX_FILLED, lockdown, onStatus, trackFill } from "../../../../browser-extension/chromium/lockdown.js"

const site = "http://127.0.0.1:8771"
const other = "https://other.example.test"

// A tiny stand-in for the chrome.* APIs the module uses.
function fakeChrome({ cookies = [], tabs = [] } = {}) {
  const store = {}
  const removed = []
  const reloaded = []
  const jar = [...cookies]
  const api = {
    storage: { local: {
      get: async key => (key in store ? { [key]: structuredClone(store[key]) } : {}),
      set: async values => { Object.assign(store, structuredClone(values)) },
    } },
    cookies: {
      getAll: async query => jar.filter(c => query.url
        ? c.domain.replace(/^\./, "") === new URL(query.url).hostname.replace(/^\[|\]$/g, "")
        : c.domain.replace(/^\./, "") === query.domain),
      remove: async ({ url, name }) => {
        removed.push({ url, name })
        const index = jar.findIndex(c => c.name === name)
        if (index >= 0) jar.splice(index, 1)
        return { url, name }
      },
    },
    tabs: {
      query: async ({ url }) => tabs.filter(t => t.url.startsWith(url.slice(0, -1))),
      reload: async id => { reloaded.push(id) },
    },
  }
  return { api, store, removed, reloaded, jar }
}
const cookie = (domain, name, path = "/") => ({ domain, name, path, secure: false, storeId: "0", value: "SECRET-VALUE" })

test("only origins that were filled are touched", async () => {
  const f = fakeChrome({
    cookies: [cookie("127.0.0.1", "demo_mail_sid"), cookie("other.example.test", "keep")],
    tabs: [{ id: 1, url: site + "/home" }, { id: 2, url: other + "/" }],
  })
  await trackFill(f.api, site)
  const summary = await lockdown(f.api)
  assert.deepEqual(summary, { origins: 1, cookies: 1, tabs: 1 })
  assert.deepEqual(f.removed.map(r => r.name), ["demo_mail_sid"])
  assert.deepEqual(f.reloaded, [1])
  assert.deepEqual(f.jar.map(c => c.name), ["keep"])
})

test("cookies set for a parent domain or another path are found and removed once", async () => {
  const f = fakeChrome({ cookies: [cookie(".example.test", "wide"), cookie("example.test", "deep", "/app")] })
  await trackFill(f.api, "https://example.test")
  const summary = await lockdown(f.api)
  assert.equal(summary.cookies, 2)
  assert.deepEqual(f.removed.map(r => r.url).sort(), ["http://example.test/app", "http://example.test/"].sort())
})

test("lockdown clears its own list and a second one does nothing", async () => {
  const f = fakeChrome({ cookies: [cookie("127.0.0.1", "a")] })
  await trackFill(f.api, site)
  await lockdown(f.api)
  assert.deepEqual(await lockdown(f.api), { origins: 0, cookies: 0, tabs: 0 })
})

test("nothing is remembered for unsupported origins and the list stays bounded and fresh", async () => {
  const f = fakeChrome()
  for (const bad of ["http://example.test", "https://user@example.test", "javascript:1", "https://example.test/path", ""])
    await trackFill(f.api, bad)
  assert.deepEqual(f.store[FILLED_KEY] ?? {}, {})
  for (let i = 0; i < MAX_FILLED + 20; i++) await trackFill(f.api, `https://site${i}.example.test`, 1_000_000 + i)
  assert.equal(Object.keys(f.store[FILLED_KEY]).length, MAX_FILLED)
  const old = fakeChrome({ cookies: [cookie("old.example.test", "x")] })
  await trackFill(old.api, "https://old.example.test", 0)
  assert.equal((await lockdown(old.api, FILLED_TTL_MS + 1)).origins, 0)
  assert.equal(old.removed.length, 0)
})

test("a stubborn cookie does not stop the others", async () => {
  const f = fakeChrome({ cookies: [cookie("127.0.0.1", "first"), cookie("127.0.0.1", "second")] })
  const real = f.api.cookies.remove
  f.api.cookies.remove = async args => { if (args.name === "first") throw new Error("no"); return real(args) }
  await trackFill(f.api, site)
  assert.equal((await lockdown(f.api)).cookies, 1)
})

test("a restriction is acted on once, a first sighting and a new desktop run are not", async () => {
  const f = fakeChrome({ cookies: [cookie("127.0.0.1", "sid")], tabs: [{ id: 7, url: site + "/home" }] })
  await trackFill(f.api, site)
  const status = (restrictionId, epoch = "run-1") => ({ ok: true, state: "restricted", restrictionId, epoch })
  assert.equal(await onStatus(f.api, status(0)), null) // first sighting
  assert.equal(await onStatus(f.api, status(0)), null) // nothing new
  assert.equal(await onStatus(f.api, status(1, "run-2")), null) // desktop restarted
  assert.deepEqual(await onStatus(f.api, status(2, "run-2")), { origins: 1, cookies: 1, tabs: 1 })
  assert.equal(await onStatus(f.api, status(2, "run-2")), null) // same restriction again
  assert.equal(await onStatus(f.api, status(0, "run-2")), null) // counter went down
  assert.deepEqual(f.reloaded, [7])
})

test("malformed status replies are ignored", async () => {
  const f = fakeChrome()
  for (const bad of [null, {}, { ok: false }, { ok: true, restrictionId: -1, epoch: "a" },
    { ok: true, restrictionId: 1.5, epoch: "a" }, { ok: true, restrictionId: 1 }, { ok: true, restrictionId: 1, epoch: "x".repeat(65) }])
    assert.equal(await onStatus(f.api, bad), null)
  assert.deepEqual(f.store, {})
})

test("the desktop answers status without a vault and rejects extra fields", async () => {
  let called = 0
  const vault = { generation: 1, enforceLocalPolicy: () => true, call: async () => { called++; return { ok: true, result: [] } } }
  const handle = createAutofillHandler(vault, () => true, () => false, () => ({ state: "trusted", restrictionId: 3, epoch: "e" }))
  assert.deepEqual(await handle({ version: 1, action: "status" }), { ok: true, state: "trusted", restrictionId: 3, epoch: "e" })
  assert.equal((await handle({ version: 1, action: "status", origin: "https://a.test" })).ok, false)
  assert.equal(called, 0)
})
