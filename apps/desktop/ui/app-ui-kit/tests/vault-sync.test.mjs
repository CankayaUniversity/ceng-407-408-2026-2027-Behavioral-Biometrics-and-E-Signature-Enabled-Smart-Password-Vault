import test from "node:test"
import assert from "node:assert/strict"
import { mkdtemp, rm } from "node:fs/promises"
import { existsSync } from "node:fs"
import { tmpdir } from "node:os"
import path from "node:path"
import { syncVault } from "../electron/sync.cjs"
import { syncSession } from "../../../../mobile/link/sync.mjs"

const ready = existsSync(new URL("../../../../mobile/link/portable.mjs", import.meta.url))
test("desktop upload, phone edit and desktop review", { skip: !ready }, async t => {
  const userData = await mkdtemp(path.join(tmpdir(), "sync-"))
  const original = global.fetch
  t.after(async () => { global.fetch = original; await rm(userData, {recursive:true}) })
  let blob, revision = 0, key
  global.fetch = async (_, options) => {
    if (options.method === "PUT") {
      assert.equal(Number(options.headers["X-Vault-Version"]), revision)
      blob = options.body
      revision++
      return Response.json({ revision })
    }
    return revision ? new Response(blob, { headers: { "X-Vault-Version": String(revision) } })
                    : new Response(null, {status:204})
  }
  const session = {user_id: crypto.randomUUID(), session_id: crypto.randomUUID()}
  let entry = {record_id:crypto.randomUUID(), title:"Demo", username:"test", password:"synthetic", url:"", notes:""}
  const vault = {
    enforceLocalPolicy: () => true, generation: 1,
    async call(op, data) {
      if (op === "update") entry = data
      return { ok:true, result:op === "list" ? [entry] : entry }
    },
  }
  const desktop = () => syncVault({
    userData, vault, blocked: () => false,
    enrollment: { call: async () => ({binding:{...session, bearer_token:"test"}}) },
    safeStorage: {isEncryptionAvailable:()=>true, getSelectedStorageBackend:()=>"mock",
      encryptString: s => Buffer.from(s), decryptString: b => b.toString()},
    dialog: { showMessageBox: async (_, opts) => {
      if (opts.message === "Private transfer key") key = Buffer.from(opts.detail.split("\n")[0],"base64")
      return { response:1 }
    }},
  })
  await desktop()
  assert.equal(Buffer.from(blob).includes("synthetic"), false)
  await syncSession(session, "phone", key, rows => { rows[0].title = "Updated"; return true })
  await desktop()
  assert.equal(entry.title,"Updated")
  assert.equal(entry.password,"synthetic")
  assert.equal(revision,2)
})
