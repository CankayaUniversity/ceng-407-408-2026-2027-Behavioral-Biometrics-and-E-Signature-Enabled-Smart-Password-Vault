// Shared site rule. HTTPS sites and loopback HTTP demo sites only, no embedded credentials.
export function siteOrigin(value) {
  try {
    const url = new URL(value)
    const loopback = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname)
    return !url.username && !url.password &&
      (url.protocol === "https:" || (loopback && url.protocol === "http:"))
      ? url.origin : null
  } catch {
    return null
  }
}
