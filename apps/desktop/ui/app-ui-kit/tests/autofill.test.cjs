const assert = require("node:assert/strict")
const { execFile } = require("node:child_process")
const { mkdtemp, rm } = require("node:fs/promises")
const { join, resolve } = require("node:path")
const { test } = require("node:test")
const { createAutofillHandler, siteOrigin, startAutofill } = require("../electron/autofill.cjs")

const origin = "https://login.example.test"
const record = {
  record_id: "sample", title: "Test account", url: origin + "/login",
  username: "demo", password: "synthetic-password", notes: "private note",
}
const request = (action, extra = {}) => ({ version: 1, action, origin, ...extra })

function vaultFixture() {
  let generation = 1
  const calls = []
  return {
    get generation() { return generation },
    revoke() { generation++ },
    enforceLocalPolicy: () => true,
    calls,
    call: async operation => {
      calls.push(operation)
      return { ok: true, result: operation === "list" ? [
        record,
        { ...record, record_id: "other", url: "https://other.example.test" },
      ] : record }
    },
  }
}

test("origin matching requires HTTPS or loopback and preserves the port", () => {
  assert.equal(siteOrigin("https://LOGIN.example.test:443/login"), origin)
  assert.equal(siteOrigin("https://login.example.test:8443/"), origin + ":8443")
  assert.equal(siteOrigin("https://user@login.example.test/"), null)
  assert.equal(siteOrigin("http://login.example.test/"), null)
  assert.equal(siteOrigin("http://127.0.0.1:8765/"), "http://127.0.0.1:8765")
})

test("lists titles only, rejects a foreign origin and consumes a selection once", async () => {
  const vault = vaultFixture()
  const handle = createAutofillHandler(vault, () => false)
  const list = await handle(request("list"))
  assert.deepEqual(list.entries, [{ record_id: record.record_id, title: record.title }])
  const fill = { ticket: list.ticket, record_id: record.record_id }
  assert.equal((await handle(request("fill", { ...fill, origin: "https://other.example.test" }))).ok, false)
  assert.equal((await handle(request("fill", { ...fill, record_id: "other" }))).ok, false)
  assert.deepEqual(vault.calls, ["list"])
  const reply = await handle(request("fill", fill))
  assert.equal(reply.ok, true)
  assert.deepEqual(Object.keys(reply).sort(), ["expiresAt", "ok", "password", "username"])
  assert.equal(reply.password, record.password)
  assert.equal((await handle(request("fill", fill))).ok, false)
})

test("locking during an in-flight read discards the reply", async () => {
  const vault = vaultFixture()
  const handle = createAutofillHandler(vault, () => false)
  const { ticket } = await handle(request("list"))
  const response = Promise.withResolvers()
  vault.call = async () => response.promise
  const pending = handle(request("fill", { ticket, record_id: record.record_id }))
  vault.revoke()
  response.resolve({ ok: true, result: record })
  assert.deepEqual(await pending, { ok: false, code: "VAULT_LOCKED" })
})

test("reauthentication and changed credential origin both prevent release", async () => {
  const vault = vaultFixture()
  let blocked = false
  const handle = createAutofillHandler(vault, () => blocked)
  const first = await handle(request("list"))
  blocked = true
  assert.equal((await handle(request("fill", { ticket: first.ticket, record_id: record.record_id }))).ok, false)
  blocked = false
  const { ticket } = await handle(request("list"))
  vault.call = async () => ({ ok: true, result: { ...record, url: "https://elsewhere.example.test" } })
  assert.deepEqual(await handle(request("fill", { ticket, record_id: record.record_id })),
    { ok: false, code: "ORIGIN_MISMATCH" })
})

test("a session that expires during a read releases no credential", async () => {
  const vault = vaultFixture()
  const handle = createAutofillHandler(vault, () => false)
  const { ticket } = await handle(request("list"))
  vault.call = async () => ({ ok: false, code: "UNAUTHORIZED_SESSION" })
  const reply = await handle(request("fill", { ticket, record_id: record.record_id }))
  assert.deepEqual(reply, { ok: false, code: "UNAUTHORIZED_SESSION" })
  // The selection was consumed, so it cannot be replayed once the session is back.
  vault.call = async () => ({ ok: true, result: record })
  assert.equal((await handle(request("fill", { ticket, record_id: record.record_id }))).code, "SELECTION_EXPIRED")
  vault.call = async () => ({ ok: false, code: "UNAUTHORIZED_SESSION" })
  assert.deepEqual(await handle(request("list")), { ok: false, code: "UNAUTHORIZED_SESSION" })
})

test("a local risk restriction blocks new lists and fills before the vault is touched", async () => {
  const vault = vaultFixture()
  const handle = createAutofillHandler(vault, () => false)
  const { ticket } = await handle(request("list"))
  vault.calls.length = 0
  let restricted = true
  vault.enforceLocalPolicy = () => {
    // The real bridge retires the vault when the restriction starts, which ends every selection.
    if (restricted) vault.revoke()
    return !restricted
  }
  assert.deepEqual(await handle(request("list")), { ok: false, code: "VAULT_LOCKED" })
  assert.deepEqual(await handle(request("fill", { ticket, record_id: record.record_id })), { ok: false, code: "VAULT_LOCKED" })
  assert.deepEqual(vault.calls, [])
  // After a fresh unlock the old selection stays dead.
  restricted = false
  assert.equal((await handle(request("fill", { ticket, record_id: record.record_id }))).code, "SELECTION_EXPIRED")
  assert.equal((await handle(request("list"))).ok, true)
})

test("a selection does not survive lock and unlock", async () => {
  const vault = vaultFixture()
  const handle = createAutofillHandler(vault, () => false)
  const { ticket } = await handle(request("list"))
  vault.revoke()
  assert.deepEqual(await handle(request("fill", { ticket, record_id: record.record_id })), { ok: false, code: "SELECTION_EXPIRED" })
  assert.deepEqual(vault.calls, ["list"])
})

test("a selection expires after 30 seconds", async t => {
  t.mock.timers.enable({ apis: ["Date"], now: 1_000_000 })
  const vault = vaultFixture()
  const handle = createAutofillHandler(vault, () => false)
  const { ticket } = await handle(request("list"))
  t.mock.timers.tick(30_001)
  assert.deepEqual(await handle(request("fill", { ticket, record_id: record.record_id })), { ok: false, code: "SELECTION_EXPIRED" })
  assert.deepEqual(vault.calls, ["list"])
})

test("a credential reply is valid for a short moment only", async t => {
  t.mock.timers.enable({ apis: ["Date"], now: 1_000_000 })
  const handle = createAutofillHandler(vaultFixture(), () => false)
  const { ticket } = await handle(request("list"))
  const reply = await handle(request("fill", { ticket, record_id: record.record_id }))
  assert.equal(reply.expiresAt - Date.now(), 1500)
})

test("native messaging framing reaches the desktop through a private socket", { skip: process.platform === "win32" }, async () => {
  const directory = await mkdtemp("/tmp/heisenberg-fill-test-")
  const stop = await startAutofill(createAutofillHandler(vaultFixture(), () => false), directory)
  const python = process.env.HEISENBERG_PYTHON || "python3"
  const host = resolve(__dirname, "../../../../browser-extension/native_host.py")
  const send = async value => new Promise((done, reject) => {
    const bytes = Buffer.from(JSON.stringify(value))
    const header = Buffer.alloc(4)
    header.writeUInt32LE(bytes.length)
    const child = execFile(python, [host], {
      env: { ...process.env, HEISENBERG_AUTOFILL_DIRECTORY: directory },
      encoding: "buffer",
    }, (error, stdout) => {
      if (error) return reject(error)
      try {
        assert.equal(stdout.readUInt32LE(), stdout.length - 4)
        done(JSON.parse(stdout.subarray(4)))
      } catch (error) { reject(error) }
    })
    child.stdin.end(Buffer.concat([header, bytes]))
  })
  try {
    const reply = await send(request("list"))
    assert.equal(reply.entries.length, 1)
    const fill = await send(request("fill", { ticket: reply.ticket, record_id: record.record_id }))
    assert.equal(fill.ok, true)
    assert.equal(fill.password, record.password)
  } finally {
    stop()
    await rm(directory, { recursive: true, force: true })
  }
})

test("with confirmation on, the password is read only after the fingerprint", async () => {
  const vault = vaultFixture()
  const asked = []
  let answer = true
  const confirm = async request => { asked.push(request); assert.deepEqual(vault.calls, ["list"]); return answer }
  const handle = createAutofillHandler(vault, () => false, undefined, undefined, () => confirm)
  const list = await handle(request("list"))
  assert.equal(list.confirm, true)
  assert.deepEqual(asked, [], "opening the list asks for nothing")
  const reply = await handle(request("fill", { ticket: list.ticket, record_id: record.record_id }))
  assert.equal(reply.password, record.password)
  assert.deepEqual(asked, [{ origin, title: record.title }])

  for (const refusal of [false, "CONFIRMATION_DECLINED", "CONFIRMATION_EXPIRED"]) {
    vault.calls.length = 0
    answer = refusal
    const { ticket } = await handle(request("list"))
    const refused = await handle(request("fill", { ticket, record_id: record.record_id }))
    assert.deepEqual(refused, { ok: false, code: refusal || "CONFIRMATION_DECLINED" })
    assert.deepEqual(vault.calls, ["list"], "a refused fill never reads the password")
    answer = true
    assert.equal((await handle(request("fill", { ticket, record_id: record.record_id }))).code, "SELECTION_EXPIRED")
  }
})

test("a vault that locks during the fingerprint request releases nothing", async () => {
  const vault = vaultFixture()
  const handle = createAutofillHandler(vault, () => false, undefined, undefined,
    () => async () => { vault.revoke(); return true })
  const { ticket } = await handle(request("list"))
  assert.deepEqual(await handle(request("fill", { ticket, record_id: record.record_id })),
    { ok: false, code: "VAULT_LOCKED" })
  assert.deepEqual(vault.calls, ["list"])
})

test("with confirmation off the list reply is unchanged", async () => {
  const list = await createAutofillHandler(vaultFixture(), () => false)(request("list"))
  assert.equal("confirm" in list, false)
})
