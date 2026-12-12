const utf8 = new TextEncoder()
const uuid = /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/
function validate(rows) {
  const ids = new Set()
  if (!Array.isArray(rows)) throw Error("Expected records")
  for (const row of rows) {
    if (Object.keys(row).sort().join() !== "notes,password,record_id,title,url,username" ||
        Object.values(row).some(v => typeof v !== "string") || !row.title.trim() ||
        !uuid.test(row.record_id) || ids.has(row.record_id)) throw Error("Invalid record")
    ids.add(row.record_id)
  }
  return rows
}
function parameters(owner, version, iv) {
  if (!uuid.test(owner) || !Number.isSafeInteger(version) || version < 1) throw Error("Invalid context")
  return { name: "AES-GCM", iv, additionalData: utf8.encode("AV01:" + owner + ":" + version) }
}
export function transferKey(raw) {
  if (raw.byteLength !== 32) throw Error("Invalid key size")
  return crypto.subtle.importKey("raw", raw, "AES-GCM", false, ["encrypt", "decrypt"])
}
export async function seal(rows, key, owner, version) {
  const data = utf8.encode(JSON.stringify(validate(rows)))
  if (data.length + 32 > 1048576) throw Error("Too large")
  const iv = crypto.getRandomValues(new Uint8Array(12))
  const out = new Uint8Array(data.length + 32)
  out.set(utf8.encode("AV01"))
  out.set(iv, 4)
  out.set(new Uint8Array(await crypto.subtle.encrypt(parameters(owner, version, iv), key, data)), 16)
  return out
}
export async function openSnapshot(blob, key, owner, version) {
  if (blob.length < 34 || blob.length > 1048576 || new TextDecoder().decode(blob.slice(0,4)) !== "AV01")
    throw Error("Invalid snapshot")
  const data = await crypto.subtle.decrypt(parameters(owner, version, blob.slice(4,16)), key, blob.slice(16))
  return validate(JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(data)))
}
