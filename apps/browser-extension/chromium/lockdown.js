import { siteOrigin } from "./origin.js"

// Ends the browser sessions of sites Heisenberg filled when the desktop reports
// that the session is no longer trusted. It only ever touches origins this
// extension filled itself, and it never reads a cookie value.
export const FILLED_KEY = "filledOrigins"
export const SEEN_KEY = "lastRestriction"
export const FILLED_TTL_MS = 24 * 60 * 60 * 1000
export const MAX_FILLED = 100

async function load(api) {
  const stored = (await api.storage.local.get(FILLED_KEY))[FILLED_KEY]
  return stored && typeof stored === "object" && !Array.isArray(stored) ? stored : {}
}

// Remember that a credential was filled on this origin, so its session can be
// ended later. Only the origin and the time are stored.
export async function trackFill(api, origin, now = Date.now()) {
  if (!siteOrigin(origin) || siteOrigin(origin) !== origin) return
  const filled = await load(api)
  filled[origin] = now
  const newest = Object.entries(filled)
    .filter(([, at]) => Number.isFinite(at) && now - at <= FILLED_TTL_MS)
    .sort((a, b) => b[1] - a[1])
    .slice(0, MAX_FILLED)
  await api.storage.local.set({ [FILLED_KEY]: Object.fromEntries(newest) })
}

function cookieUrl(cookie) {
  const host = cookie.domain.startsWith(".") ? cookie.domain.slice(1) : cookie.domain
  return `${cookie.secure ? "https" : "http"}://${host.includes(":") ? `[${host}]` : host}${cookie.path}`
}

// Delete every cookie of the filled sites and reload their open tabs, so a
// page that was signed in comes back signed out.
export async function lockdown(api, now = Date.now()) {
  const filled = await load(api)
  const origins = Object.entries(filled)
    .filter(([origin, at]) => siteOrigin(origin) === origin && Number.isFinite(at) && now - at <= FILLED_TTL_MS)
    .map(([origin]) => origin)
  const summary = { origins: origins.length, cookies: 0, tabs: 0 }
  const removed = new Set()
  for (const origin of origins) {
    const { hostname } = new URL(origin)
    const found = [
      ...await api.cookies.getAll({ url: origin + "/" }),
      ...await api.cookies.getAll({ domain: hostname.replace(/^\[|\]$/g, "") }),
    ]
    for (const cookie of found) {
      const key = `${cookie.storeId}|${cookie.domain}|${cookie.path}|${cookie.name}`
      if (removed.has(key)) continue
      removed.add(key)
      try {
        const done = await api.cookies.remove({ url: cookieUrl(cookie), name: cookie.name, storeId: cookie.storeId })
        if (done) summary.cookies++
      } catch {
        // keep going: one stubborn cookie must not leave the others behind
      }
    }
  }
  const reloaded = new Set()
  for (const origin of origins) {
    for (const tab of await api.tabs.query({ url: origin + "/*" })) {
      if (reloaded.has(tab.id)) continue
      reloaded.add(tab.id)
      try {
        await api.tabs.reload(tab.id, { bypassCache: true })
        summary.tabs++
      } catch {
        // the tab was closed meanwhile
      }
    }
  }
  await api.storage.local.set({ [FILLED_KEY]: {} })
  return summary
}

// `status` is the desktop's reply: { ok, state, restrictionId, epoch }.
// Act once per new restriction of the same desktop run. A first sighting, a new
// desktop run or a smaller counter only update what we remember.
export async function onStatus(api, status, now = Date.now()) {
  if (!status || status.ok !== true || !Number.isSafeInteger(status.restrictionId) ||
      status.restrictionId < 0 || typeof status.epoch !== "string" || status.epoch.length > 64) return null
  const seen = (await api.storage.local.get(SEEN_KEY))[SEEN_KEY]
  await api.storage.local.set({ [SEEN_KEY]: { epoch: status.epoch, restrictionId: status.restrictionId } })
  if (!seen || seen.epoch !== status.epoch || status.restrictionId <= seen.restrictionId) return null
  return lockdown(api, now)
}
