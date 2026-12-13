const { randomBytes, createHash } = require("node:crypto")
const fs = require("node:fs/promises")
const path = require("node:path")
const { pathToFileURL } = require("node:url")

// Main process only. Never send a bearer, key or decrypted snapshot to the renderer.
async function syncVault({ window, vault, enrollment, blocked, userData, dialog, safeStorage }) {
  const codec = await import(pathToFileURL(path.resolve(__dirname, "../../../../mobile/link/portable.mjs")).href)
  const generation = vault.generation
  function check() {
    if (blocked() || generation !== vault.generation || !vault.enforceLocalPolicy()) throw Error()
  }
  async function call(op, data) {
    check()
    const reply = await vault.call(op, data)
    check()
    if (!reply.ok) throw Error()
    return reply.result
  }
  async function ask(message, detail, action) {
    check()
    const result = await dialog.showMessageBox(window, {
      message, detail, buttons: action ? ["Cancel", action] : ["Close"], cancelId: 0, defaultId: 0,
    })
    check()
    return result.response === 1
  }
  const local = await call("list")
  const { binding } = await enrollment.call("vault_binding")
  check()
  const owner = binding.user_id
  const port = Number(process.env.HEISENBERG_LOCAL_BACKEND_PORT || 8000)
  const url = "http://127.0.0.1:" + port + "/v1/sessions/" + encodeURIComponent(binding.session_id) + "/vault"
  const headers = { Authorization: "Bearer " + binding.bearer_token }
  const get = () => fetch(url, { headers, redirect: "error", signal: AbortSignal.timeout(10000) })
  const remote = await get()
  check()
  if (!remote.ok || !safeStorage.isEncryptionAvailable() ||
      (process.platform === "linux" && safeStorage.getSelectedStorageBackend() === "basic_text")) throw Error()
  const file = path.join(userData, "transfer-" + createHash("sha256").update(owner).digest("hex"))
  let secret
  if (remote.status === 204) {
    if (!local.length || !await ask("Publish first encrypted snapshot?",
      "Include all " + local.length + " unlocked entries in the private test backend.", "Publish")) return
    const rows = []
    for (const row of local) rows.push(await call("get", row))
    try {
      secret = safeStorage.decryptString(await fs.readFile(file))
    } catch (error) {
      if (error.code !== "ENOENT") throw error
      secret = randomBytes(32).toString("base64")
      await fs.writeFile(file, safeStorage.encryptString(secret), { mode: 0o600, flag: "wx" })
    }
    const key = await codec.transferKey(Buffer.from(secret, "base64"))
    const body = await codec.seal(rows, key, owner, 1)
    await call("list")
    const saved = await fetch(url, { method: "PUT", redirect: "error", body,
      signal: AbortSignal.timeout(10000), headers: { ...headers,
        "Content-Type": "application/octet-stream", "X-Vault-Version": "0" } })
    if (!saved.ok) throw Error()
  } else {
    secret = safeStorage.decryptString(await fs.readFile(file))
    const revision = Number(remote.headers.get("X-Vault-Version"))
    const key = await codec.transferKey(Buffer.from(secret, "base64"))
    const rows = await codec.openSnapshot(new Uint8Array(await remote.arrayBuffer()), key, owner, revision)
    for (const row of rows) {
      if (!local.some(item => item.record_id === row.record_id)) continue
      const before = await call("get", row)
      const same = (a,b) => Object.keys(a).every(k => a[k] === b[k])
      if (before.title === row.title) continue
      if (!await ask("Review revision " + revision, "Rename local entry “" + before.title +
          "” to “" + row.title + "”?", "Replace entry")) return
      const latest = await get()
      if (latest.status !== 200 || Number(latest.headers.get("X-Vault-Version")) !== revision ||
          !same(before, await call("get", row))) throw Error()
      await call("update", { ...before, title: row.title })
    }
  }
  await call("list")
  if (await ask("Snapshot synchronized", "Reveal the private transfer key only in a private setting.",
                "Show key")) {
    await call("list")
    await ask("Private transfer key", secret + "\nEnter only on your paired phone. Close immediately.")
  }
}
module.exports = { syncVault }
