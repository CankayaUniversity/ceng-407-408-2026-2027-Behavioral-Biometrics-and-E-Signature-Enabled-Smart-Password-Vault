import { siteOrigin as activeOrigin } from "./origin.js"

const hostName = "com.heisenberg.vault"

// Chrome serializes this function into the extension's isolated world.
export function useLoginForm(origin, credential = null) {
  if (window !== window.top || location.origin !== origin ||
      document.visibilityState !== "visible") return false
  const usable = input => input instanceof HTMLInputElement && !input.readOnly &&
    !input.matches(":disabled") && getComputedStyle(input).visibility === "visible" &&
    input.getClientRects().length > 0
  const forms = Array.from(document.forms).flatMap(form => {
    if (form.method !== "post" || new URL(form.action, location.href).origin !== origin) return []
    const passwords = [...form.querySelectorAll('input[type="password"]')]
    if (passwords.length !== 1 || !usable(passwords[0]) ||
        passwords[0].autocomplete.toLowerCase().split(/\s+/).includes("new-password")) return []
    const candidates = [...form.querySelectorAll('input:not([type]), input[type="text"], input[type="email"]')]
      .filter(usable)
    const marked = candidates.filter(input => input.autocomplete.toLowerCase().split(/\s+/).includes("username"))
    const usernames = marked.length ? marked : candidates
    return usernames.length === 1 &&
      usernames[0].form === form && passwords[0].form === form
      ? [[usernames[0], passwords[0]]] : []
  })
  if (forms.length !== 1) return false
  if (credential === null) return true
  if (credential.expiresAt < Date.now()) return false

  const [username, password] = forms[0]
  const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set
  // One field at a time, for the same reason as in content.js.
  for (const [input, value] of [[username, credential.username], [password, credential.password]]) {
    set.call(input, value)
    input.dispatchEvent(new Event("input", { bubbles: true }))
    input.dispatchEvent(new Event("change", { bubbles: true }))
  }
  return true
}

export function browserAutofill(api) {
  const active = async () => (await api.tabs.query({ active: true, currentWindow: true }))[0]
  const ask = (request) => api.runtime.sendNativeMessage(hostName, { version: 1, ...request })
  return {
    async list() {
      const tab = await active()
      const origin = activeOrigin(tab?.url)
      if (!origin || !Number.isInteger(tab?.id)) return { ok: false, code: "UNSUPPORTED_SITE" }
      const [document] = await api.scripting.executeScript({
        target: { tabId: tab.id, frameIds: [0] },
        func: useLoginForm, args: [origin],
      })
      if (!document?.result || !document.documentId) return { ok: false, code: "NO_LOGIN_FORM" }
      const reply = await ask({ action: "list", origin })
      return { ...reply, origin, tabId: tab.id, documentId: document.documentId }
    },
    async fill({ origin, tabId, documentId, ticket }, recordId) {
      const sameTab = async () => {
        const tab = await active()
        return tab?.id === tabId && activeOrigin(tab.url) === origin
      }
      if (!await sameTab()) return { ok: false, code: "PAGE_CHANGED" }
      const target = { tabId, documentIds: [documentId] }
      const [probe] = await api.scripting.executeScript({ target, func: useLoginForm, args: [origin] })
      if (!probe?.result) return { ok: false, code: "NO_LOGIN_FORM" }
      const credential = await ask({ action: "fill", origin, ticket, record_id: recordId })
      if (!credential.ok) return credential
      if (!await sameTab() || credential.expiresAt < Date.now())
        return { ok: false, code: "PAGE_CHANGED" }
      const [filled] = await api.scripting.executeScript({
        target, func: useLoginForm,
        args: [origin, { username: credential.username, password: credential.password, expiresAt: credential.expiresAt }],
      })
      return filled?.result ? { ok: true } : { ok: false, code: "PAGE_CHANGED" }
    },
  }
}

const messages = {
  UNSUPPORTED_SITE: "Open a supported sign-in page.",
  NO_LOGIN_FORM: "No supported sign-in form was found.",
  PAGE_CHANGED: "The page changed or the request expired. Open the extension again.",
  VAULT_LOCKED: "Unlock your vault in Heisenberg and open the extension again.",
  UNAUTHORIZED_SESSION: "Sign in to Heisenberg and unlock your vault.",
  VERIFICATION_NEEDED: "Heisenberg needs to confirm it is you. Open the Heisenberg window and scan your fingerprint, then open the extension again.",
  SELECTION_EXPIRED: "This selection expired. Open the extension again.",
  BUSY: "Heisenberg is busy. Open the extension again.",
}

async function showPopup() {
  const status = document.querySelector("#status")
  const entries = document.querySelector("#entries")
  const browser = browserAutofill(chrome)
  const unavailable = "Heisenberg Autofill is unavailable. Open Heisenberg and check the browser host setup."
  try {
    const selection = await browser.list()
    document.querySelector("#origin").textContent = selection.origin ?? ""
    if (!selection.ok) {
      status.textContent = messages[selection.code] ?? unavailable
      return
    }
    if (selection.confirm && selection.entries.length) {
      // This popup closes as soon as the fingerprint window is clicked.
      status.textContent = "A fingerprint is needed for every fill. Click the login field on the page and choose the login there."
      return
    }
    status.textContent = selection.entries.length ? "Choose a saved login." : "No saved logins match this site."
    for (const { title, record_id } of selection.entries) {
      const item = document.createElement("li")
      const button = document.createElement("button")
      button.textContent = title
      button.addEventListener("click", async () => {
        entries.replaceChildren()
        status.textContent = "Checking vault access…"
        try {
          const reply = await browser.fill(selection, record_id)
          status.textContent = reply.ok ? "Filled. Review the form before signing in." : messages[reply.code] ?? unavailable
        } catch {
          status.textContent = messages.PAGE_CHANGED
        }
      })
      item.append(button)
      entries.append(item)
    }
  } catch {
    status.textContent = unavailable
  }
}

if (globalThis.chrome?.runtime && typeof document !== "undefined") void showPopup()
