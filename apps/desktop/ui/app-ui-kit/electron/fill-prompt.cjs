const fs = require("node:fs")
const path = require("node:path")

const PROMPT_LIFETIME_MS = 30 * 1000

// A small window that asks for one fingerprint scan. It floats above the browser
// without taking the focus from it, so the page that asked stays in front. One
// request at a time. `ask` resolves to "approved", "declined", "expired" or "busy".
class FillPrompt {
  constructor({ BrowserWindow, ipcMain, screen, lifetimeMs = PROMPT_LIFETIME_MS }) {
    this.BrowserWindow = BrowserWindow
    this.ipcMain = ipcMain
    this.screen = screen
    this.lifetimeMs = lifetimeMs
    this.current = null
    const own = event => this.current && !this.current.window.isDestroyed() &&
      event.sender === this.current.window.webContents &&
      event.senderFrame === this.current.window.webContents.mainFrame
    ipcMain.handle("fill-prompt:details", event => own(event) ? this.current.text : null)
    ipcMain.handle("fill-prompt:answer", (event, approved) => {
      if (own(event)) this.finish(approved === true ? "approved" : "declined")
    })
  }

  get open() {
    return this.current !== null
  }

  ask(text) {
    if (this.current) return Promise.resolve("busy")
    const width = 420
    const height = 168
    const { workArea } = this.screen.getDisplayNearestPoint(this.screen.getCursorScreenPoint())
    const window = new this.BrowserWindow({
      width,
      height,
      useContentSize: true,
      x: Math.round(workArea.x + (workArea.width - width) / 2),
      y: Math.round(workArea.y + 60),
      title: "Fingerprint needed",
      backgroundColor: "#111827",
      show: false,
      resizable: false,
      minimizable: false,
      maximizable: false,
      fullscreenable: false,
      skipTaskbar: true,
      alwaysOnTop: true,
      ...(process.platform === "darwin" ? { type: "panel" } : {}),
      webPreferences: {
        nodeIntegration: false,
        contextIsolation: true,
        sandbox: true,
        preload: path.join(__dirname, "fill-prompt-preload.cjs"),
      },
    })
    window.setAlwaysOnTop(true, "floating")
    window.setMenuBarVisibility(false)
    window.webContents.setWindowOpenHandler(() => ({ action: "deny" }))
    window.webContents.on("will-navigate", event => event.preventDefault())
    return new Promise(resolve => {
      this.current = { window, text, resolve, timer: setTimeout(() => this.finish("expired"), this.lifetimeMs) }
      window.once("ready-to-show", () => { if (!window.isDestroyed()) window.showInactive() })
      window.on("closed", () => { if (this.current?.window === window) this.finish("declined") })
      window.loadFile(path.join(__dirname, "fill-prompt.html")).catch(() => {
        if (this.current?.window === window) this.finish("declined")
      })
    })
  }

  finish(result) {
    const current = this.current
    if (!current) return
    this.current = null
    clearTimeout(current.timer)
    if (!current.window.isDestroyed()) current.window.destroy()
    current.resolve(result)
  }

  // Close an open request, for example when the vault locks meanwhile.
  dismiss() {
    this.finish("declined")
  }

  dispose() {
    this.dismiss()
    for (const channel of ["details", "answer"]) this.ipcMain.removeHandler(`fill-prompt:${channel}`)
  }
}

// The setting is off until the user turns it on. A file that exists but cannot
// be understood counts as on: a damaged file must not remove the protection.
function readFillConfirmation(file) {
  let text
  try {
    text = fs.readFileSync(file, "utf8")
  } catch (error) {
    return error.code !== "ENOENT"
  }
  try {
    return JSON.parse(text).enabled !== false
  } catch {
    return true
  }
}

function writeFillConfirmation(file, enabled) {
  fs.writeFileSync(file, JSON.stringify({ enabled }), { mode: 0o600 })
}

// The scan alone is not enough: the device signs a fresh challenge and the
// session worker checks it. The worker may be busy for a moment.
async function confirmWithDevice(live, { attempts = 20, delayMs = 100 } = {}) {
  for (let attempt = 0; attempt < attempts; attempt++) {
    const reply = await live.call("auth-confirm_fill", { scanSuccess: true })
    if (reply?.result === "confirmed") return true
    if (reply?.status !== "busy") return false
    await new Promise(resolve => setTimeout(resolve, delayMs))
  }
  return false
}

module.exports = { FillPrompt, readFillConfirmation, writeFillConfirmation, confirmWithDevice }
