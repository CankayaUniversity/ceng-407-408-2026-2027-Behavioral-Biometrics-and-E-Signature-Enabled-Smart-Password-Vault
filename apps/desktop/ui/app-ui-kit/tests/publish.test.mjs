import test from "node:test"
import assert from "node:assert/strict"
import { createHash } from "node:crypto"
import { mkdtemp, rm, writeFile } from "node:fs/promises"
import { tmpdir } from "node:os"
import path from "node:path"
import publisher from "../electron/publish.cjs"
import { seal, openSnapshot, transferKey } from "../../../../mobile/link/portable.mjs"

const { mergeSnapshot, publishSnapshot, createPublisher } = publisher
const SECRET = "test-secret"
const row = (title, id = crypto.randomUUID()) =>
  ({ record_id: id, title, username: "u", password: "synthetic", url: "", notes: "" })
const titles = rows => rows.map(item => item.title).sort()
const publishedFrom = local => mergeSnapshot(local, [], {}, SECRET).published

test("new and changed desktop entries reach the phone", () => {
  const a = row("a")
  const published = publishedFrom([a])
  const merged = mergeSnapshot([{ ...a, password: "changed" }, row("b")], [a], published, SECRET)
  assert.equal(merged.changed, true)
  assert.deepEqual(titles(merged.rows), ["a", "b"])
  assert.equal(merged.rows.find(item => item.record_id === a.record_id).password, "changed")
})

test("a desktop deletion is published, a phone addition is kept", () => {
  const a = row("a"), b = row("b"), phone = row("phone")
  const merged = mergeSnapshot([a], [a, b, phone], publishedFrom([a, b]), SECRET)
  assert.deepEqual(titles(merged.rows), ["a", "phone"])
  assert.equal(merged.changed, true)
})

test("phone edits and deletions survive while the desktop left the entry alone", () => {
  const a = row("a"), b = row("b")
  const merged = mergeSnapshot([a, b], [{ ...a, title: "a on phone" }], publishedFrom([a, b]), SECRET)
  assert.deepEqual(titles(merged.rows), ["a on phone"])
  assert.equal(merged.changed, false)
})

test("when both changed an entry the desktop wins", () => {
  const a = row("a")
  const merged = mergeSnapshot([{ ...a, title: "desk" }], [{ ...a, title: "phone" }], publishedFrom([a]), SECRET)
  assert.deepEqual(titles(merged.rows), ["desk"])
})

test("without a publication record nothing on the phone is dropped", () => {
  const a = row("a"), phone = row("phone")
  const merged = mergeSnapshot([{ ...a, title: "desk" }, row("new")], [a, phone], {}, SECRET)
  assert.deepEqual(titles(merged.rows), ["desk", "new", "phone"])
})

async function setup(t, { paired = true } = {}) {
  const userData = await mkdtemp(path.join(tmpdir(), "publish-"))
  t.after(() => rm(userData, { recursive: true }))
  const owner = crypto.randomUUID()
  const secret = Buffer.alloc(32, 7).toString("base64")
  const key = await transferKey(Buffer.from(secret, "base64"))
  if (paired) await writeFile(path.join(userData, "transfer-" + createHash("sha256").update(owner).digest("hex")), secret)
  const server = { blob: null, revision: 0, puts: 0, conflicts: 0 }
  const local = []
  const vault = {
    generation: 1,
    enforceLocalPolicy: () => true,
    call: async (op, data) => ({ ok: true, result: op === "list" ? local.map(item => ({ ...item }))
      : { ...local.find(item => item.record_id === data.record_id) } }),
  }
  const fetchImpl = async (_, options) => {
    if (options.method === "PUT") {
      if (server.conflicts-- > 0) return new Response(null, { status: 409 })
      assert.equal(Number(options.headers["X-Vault-Version"]), server.revision)
      server.blob = options.body
      server.revision++
      server.puts++
      return Response.json({})
    }
    return server.revision
      ? new Response(server.blob, { headers: { "X-Vault-Version": String(server.revision) } })
      : new Response(null, { status: 204 })
  }
  const publish = (extra = {}) => publishSnapshot({
    vault, userData, fetchImpl, blocked: () => false,
    enrollment: { call: async () => ({ binding: { user_id: owner, session_id: "s", bearer_token: "t" } }) },
    safeStorage: { decryptString: bytes => bytes.toString() },
    ...extra,
  })
  const phone = () => openSnapshot(new Uint8Array(server.blob), key, owner, server.revision)
  const firstPublication = async rows => {
    server.blob = await seal(rows, key, owner, 1)
    server.revision = 1
  }
  return { server, local, publish, phone, firstPublication }
}

test("entries added after the first publication reach the phone", async t => {
  const { server, local, publish, phone, firstPublication } = await setup(t)
  local.push(row("one"), row("two"))
  await firstPublication(local)
  assert.equal(await publish(), "unchanged")
  local.push(row("three"))
  assert.equal(await publish(), "published")
  assert.deepEqual(titles(await phone()), ["one", "three", "two"])
  local.shift()
  assert.equal(await publish(), "published")
  assert.deepEqual(titles(await phone()), ["three", "two"])
  assert.equal(server.puts, 2)
})

test("nothing is sent before the person published once", async t => {
  const unpaired = await setup(t, { paired: false })
  unpaired.local.push(row("one"))
  assert.equal(await unpaired.publish(), "not_published")
  const empty = await setup(t)
  empty.local.push(row("one"))
  assert.equal(await empty.publish(), "not_published")
  assert.equal(empty.server.puts + unpaired.server.puts, 0)
})

test("a concurrent phone save is read again, and a locked desktop stops", async t => {
  const { server, local, publish, firstPublication } = await setup(t)
  local.push(row("one"))
  await firstPublication(local)
  local.push(row("two"))
  server.conflicts = 1
  assert.equal(await publish(), "published")
  await assert.rejects(publish({ blocked: () => true }))
  assert.equal(server.puts, 1)
})

test("changes close together publish once, a change during a run runs again", async () => {
  let runs = 0, release
  const gate = new Promise(resolve => { release = resolve })
  const publisher = createPublisher(async () => { runs++; if (runs === 1) await gate }, { delayMs: 5 })
  publisher.schedule()
  publisher.schedule()
  await new Promise(resolve => setTimeout(resolve, 30))
  assert.equal(runs, 1)
  publisher.schedule()
  await new Promise(resolve => setTimeout(resolve, 30))
  release()
  await new Promise(resolve => setTimeout(resolve, 30))
  assert.equal(runs, 2)
  publisher.stop()
})
