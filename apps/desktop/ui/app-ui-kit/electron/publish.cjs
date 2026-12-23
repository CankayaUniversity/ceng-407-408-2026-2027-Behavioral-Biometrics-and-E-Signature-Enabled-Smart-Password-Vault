// Keeps the phone's copy current. After the first publication, which the person
// confirms with Cmd/Ctrl+Shift+Y, desktop changes are published on their own.
//
// The desktop wins where it changed an entry since the last publication. Where it
// did not, the phone's edit or deletion is kept. Entries added on the phone stay
// in the snapshot. Nothing here writes into the desktop vault.
const { createHash, createHmac } = require("node:crypto")
const fs = require("node:fs/promises")
const path = require("node:path")
const { pathToFileURL } = require("node:url")

const FIELDS = ["record_id", "title", "username", "password", "url", "notes"]

// Keyed, so the local publication record cannot be used to guess passwords.
const fingerprint = (row, secret) =>
  createHmac("sha256", secret).update(JSON.stringify(FIELDS.map(field => row[field]))).digest("hex")

function mergeSnapshot(local, remote, published, secret) {
  const mac = row => fingerprint(row, secret)
  const onPhone = new Map(remote.map(row => [row.record_id, row]))
  const rows = []
  const next = {}
  for (const row of local) {
    const id = row.record_id
    const theirs = onPhone.get(id)
    const unchanged = published[id] === mac(row)
    next[id] = mac(row)
    onPhone.delete(id)
    if (unchanged) {
      if (theirs) rows.push(theirs) // the phone's version, edited or not
    } else {
      rows.push(row)
    }
  }
  // What is left exists only in the snapshot: keep it unless the desktop
  // published it before, which means it has since been deleted here.
  for (const [id, row] of onPhone) if (!Object.hasOwn(published, id)) rows.push(row)
  const before = new Map(remote.map(row => [row.record_id, mac(row)]))
  const changed = rows.length !== remote.length || rows.some(row => before.get(row.record_id) !== mac(row))
  return { rows, published: next, changed }
}

const digest = text => createHash("sha256").update(text).digest("hex")

// Returns "not_published", "unchanged" or "published". Throws if it cannot finish.
async function publishSnapshot({ vault, enrollment, blocked, userData, safeStorage, fetchImpl = fetch }) {
  const generation = vault.generation
  function check() {
    if (blocked() || generation !== vault.generation || !vault.enforceLocalPolicy()) throw Error("Stopped")
  }
  async function call(op, data) {
    check()
    const reply = await vault.call(op, data)
    check()
    if (!reply.ok) throw Error(reply.code || "Vault unavailable")
    return reply.result
  }
  check()
  const { binding } = await enrollment.call("vault_binding")
  check()
  const owner = binding.user_id
  let secret
  try {
    secret = safeStorage.decryptString(await fs.readFile(path.join(userData, "transfer-" + digest(owner))))
  } catch (error) {
    if (error.code === "ENOENT") return "not_published"
    throw error
  }
  const codec = await import(pathToFileURL(path.resolve(__dirname, "../../../../mobile/link/portable.mjs")).href)
  const key = await codec.transferKey(Buffer.from(secret, "base64"))
  const port = Number(process.env.HEISENBERG_LOCAL_BACKEND_PORT || 8000)
  const url = "http://127.0.0.1:" + port + "/v1/sessions/" + encodeURIComponent(binding.session_id) + "/vault"
  const headers = { Authorization: "Bearer " + binding.bearer_token }
  const record = path.join(userData, "published-" + digest(owner) + ".json")

  const local = []
  for (const row of await call("list")) local.push(await call("get", row))

  // One retry: the phone may save between our read and our write.
  for (let attempt = 0; attempt < 2; attempt++) {
    const remote = await fetchImpl(url, { headers, redirect: "error", signal: AbortSignal.timeout(10000) })
    check()
    if (remote.status === 204) return "not_published"
    if (!remote.ok) throw Error("Snapshot unavailable")
    const revision = Number(remote.headers.get("X-Vault-Version"))
    const current = await codec.openSnapshot(new Uint8Array(await remote.arrayBuffer()), key, owner, revision)
    let published = {}
    try {
      published = JSON.parse(await fs.readFile(record, "utf8"))
    } catch (error) {
      if (error.code !== "ENOENT" && !(error instanceof SyntaxError)) throw error
    }
    const merged = mergeSnapshot(local, current, published, secret)
    if (merged.changed) {
      const body = await codec.seal(merged.rows, key, owner, revision + 1)
      check()
      const saved = await fetchImpl(url, { method: "PUT", redirect: "error", body,
        signal: AbortSignal.timeout(10000), headers: { ...headers,
          "Content-Type": "application/octet-stream", "X-Vault-Version": String(revision) } })
      if (saved.status === 409) continue
      if (!saved.ok) throw Error("Snapshot not saved")
    }
    await fs.writeFile(record, JSON.stringify(merged.published), { mode: 0o600 })
    return merged.changed ? "published" : "unchanged"
  }
  throw Error("Snapshot kept changing")
}

// Runs `publish` shortly after the last change, never twice at once.
function createPublisher(publish, { delayMs = 1500, onError = () => {} } = {}) {
  let timer = null
  let running = false
  let again = false
  async function run() {
    timer = null
    if (running) { again = true; return }
    running = true
    try {
      await publish()
    } catch (error) {
      onError(error)
    } finally {
      running = false
      if (again) { again = false; schedule() }
    }
  }
  function schedule() {
    if (timer) clearTimeout(timer)
    timer = setTimeout(run, delayMs)
  }
  return { schedule, stop: () => { if (timer) clearTimeout(timer); timer = null; again = false } }
}

module.exports = { mergeSnapshot, publishSnapshot, createPublisher }
