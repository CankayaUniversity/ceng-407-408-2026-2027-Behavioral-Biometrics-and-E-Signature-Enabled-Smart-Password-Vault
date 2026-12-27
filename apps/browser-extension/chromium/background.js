import { siteOrigin } from "./origin.js"
import { onStatus, trackFill } from "./lockdown.js"

const hostName = "com.heisenberg.vault"
const ask = request => chrome.runtime.sendNativeMessage(hostName, { version: 1, ...request })

// The page origin comes from the browser's record of the sender, never from the message body.
async function senderContext(sender) {
  if (sender.id !== chrome.runtime.id || sender.frameId !== 0 || !Number.isInteger(sender.tab?.id)) return null
  const origin = siteOrigin(sender.url)
  if (!origin || sender.origin !== origin) return null
  const tab = await chrome.tabs.get(sender.tab.id)
  if (!tab.active || siteOrigin(tab.url) !== origin) return null
  return { origin, tabId: tab.id }
}

async function stillThere({ origin, tabId }) {
  const tab = await chrome.tabs.get(tabId)
  return tab.active && siteOrigin(tab.url) === origin
}

async function handle(message, sender) {
  const context = await senderContext(sender)
  if (!context) return { ok: false, code: "UNSUPPORTED_SITE" }
  if (message?.type === "suggest") {
    const reply = await ask({ action: "list", origin: context.origin })
    if (!reply.ok) return { ok: false, code: reply.code }
    return { ok: true, ticket: reply.ticket, entries: reply.entries.map(({ record_id, title }) => ({ record_id, title })),
      ...(reply.confirm === true ? { confirm: true } : {}) }
  }
  if (message?.type === "fill" && typeof message.ticket === "string" && typeof message.record_id === "string") {
    const credential = await ask({ action: "fill", origin: context.origin, ticket: message.ticket, record_id: message.record_id })
    if (!credential.ok) return { ok: false, code: credential.code }
    if (credential.expiresAt < Date.now() || !await stillThere(context)) return { ok: false, code: "PAGE_CHANGED" }
    await trackFill(chrome, context.origin).catch(() => {})
    return { ok: true, username: credential.username, password: credential.password, expiresAt: credential.expiresAt }
  }
  return { ok: false, code: "INVALID_REQUEST" }
}

chrome.runtime.onMessage.addListener((message, sender, reply) => {
  handle(message, sender).then(reply, () => reply({ ok: false, code: "BRIDGE_UNAVAILABLE" }))
  return true
})

// Session watch. One open native port keeps the host (and this worker) alive and
// asks the desktop for its session status every two seconds. When the desktop
// reports a new restriction, the sites we filled are signed out (lockdown.js).
let port = null
let timer = null
const POLL_MS = 2000

function stopWatching() {
  clearInterval(timer)
  timer = null
  port = null
}

function watch() {
  if (port) return
  let opened
  try {
    opened = chrome.runtime.connectNative(hostName)
  } catch {
    return
  }
  port = opened
  opened.onMessage.addListener(reply => { onStatus(chrome, reply).catch(() => {}) })
  opened.onDisconnect.addListener(() => { if (port === opened) stopWatching() })
  const poll = () => { try { opened.postMessage({ version: 1, action: "status" }) } catch { stopWatching() } }
  poll()
  timer = setInterval(poll, POLL_MS)
}

chrome.alarms.create("watch", { periodInMinutes: 1 })
chrome.alarms.onAlarm.addListener(alarm => { if (alarm.name === "watch") watch() })
chrome.runtime.onStartup.addListener(watch)
chrome.runtime.onInstalled.addListener(watch)
watch()
