// Inline suggestion for sign-in forms. Runs in the extension's isolated world in the top frame only.
// The page never receives a password until the user selects an entry with a real click or key press.
(() => {
  const origin = location.origin
  const hostTag = "heisenberg-autofill"
  const lifetime = 30_000
  let busy = false
  const confirmLifetime = 45_000
  let session = null // { host, inputs, anchor, ticket, items, confirm, active, timer }

  const usable = input => input instanceof HTMLInputElement && !input.readOnly &&
    !input.matches(":disabled") && getComputedStyle(input).visibility === "visible" &&
    input.getClientRects().length > 0
  const has = (input, token) => input.autocomplete.toLowerCase().split(/\s+/).includes(token)

  // Same rules as the toolbar flow: one POST form, same-origin action, one password, one username.
  function findLoginForm() {
    if (window !== window.top || document.visibilityState !== "visible") return null
    const found = Array.from(document.forms).flatMap(form => {
      if (form.method !== "post" || new URL(form.action, location.href).origin !== origin) return []
      const passwords = [...form.querySelectorAll('input[type="password"]')]
      if (passwords.length !== 1 || !usable(passwords[0]) || has(passwords[0], "new-password")) return []
      const candidates = [...form.querySelectorAll('input:not([type]), input[type="text"], input[type="email"]')].filter(usable)
      const marked = candidates.filter(input => has(input, "username"))
      const usernames = marked.length ? marked : candidates
      return usernames.length === 1 && usernames[0].form === form && passwords[0].form === form
        ? [[usernames[0], passwords[0]]] : []
    })
    return found.length === 1 ? found[0] : null
  }

  function close() {
    if (!session) return
    clearTimeout(session.timer)
    session.host.remove()
    session = null
  }

  function fillForm(inputs, credential) {
    const current = findLoginForm()
    if (!current || current[0] !== inputs[0] || current[1] !== inputs[1]) return false
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set
    // Finish one field before the next: a page that keeps its own state writes it
    // back to every field on an event and would wipe a value it has not seen yet.
    for (const [input, value] of [[inputs[0], credential.username], [inputs[1], credential.password]]) {
      set.call(input, value)
      input.dispatchEvent(new Event("input", { bubbles: true }))
      input.dispatchEvent(new Event("change", { bubbles: true }))
    }
    return true
  }

  async function choose(index) {
    let current = session
    const item = current?.items[index]
    if (!item || busy) return
    busy = true
    try {
      const { ticket } = current
      if (current.confirm) {
        show({ inputs: current.inputs, anchor: current.anchor, items: [], note: messages.CONFIRM })
        current = session
      }
      const reply = await chrome.runtime.sendMessage({ type: "fill", ticket, record_id: item.record_id })
      const done = reply?.ok && reply.expiresAt >= Date.now() && session === current &&
        fillForm(current.inputs, reply)
      close()
      if (!done) show(null, reply?.ok === false ? reply.code : "PAGE_CHANGED")
    } catch {
      close()
      show(null, "BRIDGE_UNAVAILABLE")
    } finally {
      busy = false
    }
  }

  const messages = {
    VAULT_LOCKED: "Heisenberg is locked. Unlock your vault in the app.",
    UNAUTHORIZED_SESSION: "Sign in to Heisenberg and unlock your vault.",
    VERIFICATION_NEEDED: "Heisenberg needs to confirm it is you. Open the Heisenberg window and scan your fingerprint, then try again.",
    CONFIRM: "Scan your fingerprint in the Heisenberg window to fill this login.",
    CONFIRMATION_DECLINED: "Nothing was filled. The fingerprint request was cancelled.",
    CONFIRMATION_EXPIRED: "Nothing was filled. The fingerprint request ran out of time.",
    CONFIRMATION_FAILED: "Nothing was filled. The fingerprint was not accepted.",
    CONFIRMATION_PENDING: "Answer the open fingerprint request in the Heisenberg window first.",
    PAGE_CHANGED: "The page changed. Click the field to try again.",
    SELECTION_EXPIRED: "This selection expired. Click the field to try again.",
    BRIDGE_UNAVAILABLE: "Heisenberg could not be reached. Open the desktop app and try again.",
  }

  function show(request, code) {
    if (!request && !messages[code]) return
    const anchor = request?.anchor ?? (findLoginForm() ?? [])[0]
    if (!anchor) return
    close()
    const host = document.createElement(hostTag)
    const root = host.attachShadow({ mode: "closed" })
    const style = document.createElement("style")
    style.textContent = `
      :host { all: initial; position: fixed; inset: auto; margin: 0; padding: 0; border: 0; background: none; overflow: visible; }
      .box { font: 14px system-ui, sans-serif; color: #111; background: #fff; border: 1px solid #888;
             border-radius: 6px; box-shadow: 0 4px 16px rgba(0,0,0,.25); min-width: 220px; max-width: 360px; padding: 4px; }
      .note { padding: 6px 8px; color: #444; }
      .brand { padding: 2px 8px; font-size: 11px; color: #666; }
      button { all: unset; display: block; box-sizing: border-box; width: 100%; padding: 7px 8px; cursor: pointer;
               border-radius: 4px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
      button:hover, button[aria-selected="true"] { background: #e8f0fe; }`
    const box = document.createElement("div")
    box.className = "box"
    box.setAttribute("role", "listbox")
    box.setAttribute("aria-label", "Heisenberg saved logins")
    const brand = document.createElement("div")
    brand.className = "brand"
    brand.textContent = "Heisenberg"
    box.append(brand)
    const buttons = []
    if (request && !request.note) {
      request.items.forEach((item, index) => {
        const button = document.createElement("button")
        button.type = "button"
        button.setAttribute("role", "option")
        button.textContent = item.title
        // Synthetic clicks from page script have isTrusted === false.
        button.addEventListener("click", event => { if (event.isTrusted) void choose(index) })
        button.addEventListener("mousedown", event => event.preventDefault())
        buttons.push(button)
        box.append(button)
      })
    } else {
      const note = document.createElement("div")
      note.className = "note"
      note.textContent = request?.note ?? messages[code]
      box.append(note)
    }
    root.append(style, box)
    host.setAttribute("popover", "manual")
    document.documentElement.append(host)
    host.showPopover()
    const rect = anchor.getBoundingClientRect()
    host.style.left = `${Math.max(0, Math.min(rect.left, innerWidth - 240))}px`
    host.style.top = `${Math.min(rect.bottom + 2, innerHeight - 40)}px`
    session = {
      host, buttons, anchor, inputs: request?.inputs ?? [anchor], ticket: request?.ticket, items: request?.items ?? [],
      confirm: request?.confirm === true, active: -1, timer: setTimeout(close, request?.note ? confirmLifetime : lifetime),
    }
  }

  function highlight(delta) {
    if (!session?.buttons.length) return
    const count = session.buttons.length
    session.active = (session.active + delta + count) % count
    session.buttons.forEach((button, index) => button.setAttribute("aria-selected", String(index === session.active)))
  }

  async function suggest(inputs, anchor) {
    if (busy) return
    busy = true
    try {
      const reply = await chrome.runtime.sendMessage({ type: "suggest" })
      // The user may have moved on while the desktop was answering.
      const now = findLoginForm()
      if (!now || now[0] !== inputs[0] || now[1] !== inputs[1]) return
      if (reply?.ok && reply.entries.length) show({ inputs, anchor, ticket: reply.ticket, items: reply.entries, confirm: reply.confirm })
      // Stay quiet on ordinary pages when the desktop app is simply not running.
      else if (reply?.ok === false && reply.code !== "BRIDGE_UNAVAILABLE") show(null, reply.code)
    } catch {
      // Extension reloaded or desktop unavailable: stay quiet on ordinary pages.
    } finally {
      busy = false
    }
  }

  // Only a real click on a login field opens the list. Focus alone, script focus and page load never do.
  document.addEventListener("click", event => {
    if (!event.isTrusted) return
    const path = event.composedPath()
    if (session && path.includes(session.host)) return
    const inputs = findLoginForm()
    if (inputs && inputs.includes(event.target)) void suggest(inputs, event.target)
    else close()
  }, true)

  document.addEventListener("keydown", event => {
    if (!event.isTrusted || !session) return
    if (event.key === "Escape") return void close()
    if (!session.buttons.length) return
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault()
      highlight(event.key === "ArrowDown" ? 1 : -1)
    } else if (event.key === "Enter" && session.active >= 0) {
      event.preventDefault()
      void choose(session.active)
    }
  }, true)

  for (const name of ["scroll", "resize", "pagehide"]) window.addEventListener(name, close, true)
  document.addEventListener("visibilitychange", close)
})()
