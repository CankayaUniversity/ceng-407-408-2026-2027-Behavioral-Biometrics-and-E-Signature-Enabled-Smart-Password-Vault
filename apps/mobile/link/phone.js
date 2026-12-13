import { identity, loginProof } from "./protocol.mjs"

const el = id => document.getElementById(id)
const report = text => { el("status").textContent = text }

async function loadKeys() {
  const candidate = await crypto.subtle.generateKey("Ed25519", false, ["sign", "verify"])
  return new Promise((resolve, reject) => {
    const open = indexedDB.open("heisenberg-link-v1", 1)
    open.onupgradeneeded = () => open.result.createObjectStore("device")
    open.onerror = () => reject(open.error)
    open.onsuccess = () => {
      const db = open.result
      const tx = db.transaction("device", "readwrite")
      const store = tx.objectStore("device")
      const read = store.get("signing")
      read.onsuccess = () => { if (!read.result) store.add(candidate, "signing") }
      tx.oncomplete = () => { db.close(); resolve(read.result || candidate) }
      tx.onabort = () => { db.close(); reject(tx.error) }
    }
  })
}

async function api(path, body, token) {
  const headers = { "Content-Type": "application/json" }
  if (token) headers.Authorization = "Bearer " + token
  const response = await fetch("/v1/" + path, {
    method: body ? "POST" : "GET", headers, body: body && JSON.stringify(body),
    credentials: "omit", redirect: "error", cache: "no-store", signal: AbortSignal.timeout(10000),
  })
  if (!response.ok) throw new Error("Request rejected")
  return response.json()
}

async function start() {
  const keys = await loadKeys()
  const { public_key, device_id } = await identity(keys)
  el("key").textContent = public_key
  el("fingerprint").textContent = device_id
  el("copy").disabled = el("verify").disabled = false
  el("copy").onclick = async () => {
    try {
      await navigator.clipboard.writeText(public_key)
      report("Public key copied.")
    } catch { report("Select and copy the public key manually.") }
  }
  el("account").value = localStorage.getItem("heisenberg-account") || ""
  el("sync").disabled = false
  el("sync").onclick = () => run(true)
  el("verify").onclick = () => run(false)
  async function run(sync) {
    const user_id = el("account").value.trim()
    if (!/^[a-f0-9-]{36}$/.test(user_id)) return report("Check the account ID.")
    const encoded = el("transfer").value.trim()
    el("transfer").value = ""
    el("sync").disabled = el("verify").disabled = true
    report("Checking account…")
    let result = "Sign-in failed. Check the account and device approval."
    try {
      const { challenge } = await api("auth/challenges", { user_id, device_id, purpose: "login" })
      const proof = await loginProof(challenge, user_id, device_id, keys.privateKey)
      const { session, access_token } = await api("auth/verify", proof)
      const path = "sessions/" + session.session_id
      try {
        const list = await api(path + "/devices", undefined, access_token)
        if (list.user_id === user_id && list.devices.some(d => d.current && d.device_id === device_id)) {
          localStorage.setItem("heisenberg-account", user_id)
          result = "Phone verified. Test session closed. Vault remains locked."
          if (sync) {
            result = "Sync failed. Check the key and current revision."
            const { syncSession } = await import("./sync.mjs")
            const raw = Uint8Array.from(atob(encoded), x => x.charCodeAt(0))
            try {
              result = await syncSession(session, access_token, raw, rows => {
                if (!rows.length) return false
                const choice = prompt(rows.map((row,i) => (i+1) + ". " + row.title).join("\n") +
                  "\nChoose an entry number to rename")
                const row = rows[Number(choice)-1]
                if (!row) return false
                const title = prompt("New title", row.title)?.trim()
                if (!title || title === row.title || new TextEncoder().encode(title).length > 512) return false
                row.title = title
                return true
              })
            } finally { raw.fill(0) }
          }
        }
      } finally {
        try { await api(path + "/revoke", {}, access_token) }
        catch { result = "Session closure unconfirmed. Check devices on desktop." }
      }
    } catch { /* Keep backend details private. */ }
    finally { report(result); el("sync").disabled = el("verify").disabled = false }
  }
}
start().catch(() => report("Use HTTPS and a browser supporting Ed25519 and IndexedDB."))
