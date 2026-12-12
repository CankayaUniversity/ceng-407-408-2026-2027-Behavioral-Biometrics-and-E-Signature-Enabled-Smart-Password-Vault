// Acquire a fresh trusted session per action. Never persist tokens or keys.
export async function syncSession(session, token, rawKey, edit) {
  const { transferKey, openSnapshot, seal } = await import("./portable.mjs")
  const key = await transferKey(rawKey)
  const path = "/v1/sessions/" + encodeURIComponent(session.session_id) + "/vault"
  const options = { credentials: "omit", redirect: "error", cache: "no-store",
    headers: { Authorization: "Bearer " + token } }
  const response = await fetch(path, { ...options, signal: AbortSignal.timeout(10000) })
  if (response.status === 204) return "Publish the first snapshot from desktop."
  if (!response.ok) throw Error("Download failed")
  const revision = Number(response.headers.get("X-Vault-Version"))
  const data = new Uint8Array(await response.arrayBuffer())
  const rows = await openSnapshot(data, key, session.user_id, revision)
  if (!edit(rows)) return "Opened revision " + revision + ". No changes."
  const body = await seal(rows, key, session.user_id, revision + 1)
  const saved = await fetch(path, {
    ...options, method: "PUT", body, signal: AbortSignal.timeout(10000),
    headers: { ...options.headers, "Content-Type": "application/octet-stream",
      "X-Vault-Version": String(revision) },
  })
  if (saved.status === 409) return "Another device saved first. Reload and reapply your edit."
  if (!saved.ok) throw Error("Save failed")
  return "Saved revision " + (revision + 1)
}
