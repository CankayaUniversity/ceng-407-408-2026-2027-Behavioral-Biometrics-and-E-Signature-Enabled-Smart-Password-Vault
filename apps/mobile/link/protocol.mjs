const encode = bytes => btoa(String.fromCharCode(...new Uint8Array(bytes)))
  .replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "")

export async function identity(keys) {
  const raw = await crypto.subtle.exportKey("raw", keys.publicKey)
  const digest = await crypto.subtle.digest("SHA-256", raw)
  const hex = Array.from(new Uint8Array(digest, 0, 16), x => x.toString(16).padStart(2, "0")).join("")
  return {
    public_key: encode(raw),
    device_id: hex.replace(/^(.{8})(.{4})(.{4})(.{4})(.*)$/, "$1-$2-$3-$4-$5"),
  }
}

export async function loginProof(challenge, account, device, privateKey) {
  const { challenge_id, device_id, nonce, purpose, request_id, user_id, version } = challenge
  if (version !== 1 || user_id !== account || device_id !== device || purpose !== "login")
    throw new Error("Unexpected challenge")
  // DEVICE_AUTH_V1 uses compact JSON with recursively sorted ASCII field names.
  const proof = {
    challenge_id, device_id, payload: { nonce, purpose, request_id, user_id, verified: true }, version,
  }
  const bytes = new TextEncoder().encode("DEVICE_AUTH_V1\0" + JSON.stringify(proof))
  return { ...proof, signature: encode(await crypto.subtle.sign("Ed25519", privateKey, bytes)) }
}
