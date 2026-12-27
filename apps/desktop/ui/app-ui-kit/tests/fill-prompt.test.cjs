const assert = require("node:assert/strict")
const { EventEmitter } = require("node:events")
const { mkdtempSync, rmSync, writeFileSync } = require("node:fs")
const os = require("node:os")
const path = require("node:path")
const { test } = require("node:test")
const { FillPrompt, readFillConfirmation, writeFillConfirmation, confirmWithDevice } = require("../electron/fill-prompt.cjs")
const { LiveBehaviorBridge } = require("../electron/live-behavior.cjs")

function setup(lifetimeMs = 1000) {
  const windows = []
  const handlers = new Map()
  class BrowserWindow extends EventEmitter {
    constructor(options) {
      super()
      this.options = options
      this.destroyed = false
      this.webContents = Object.assign(new EventEmitter(), { mainFrame: {}, setWindowOpenHandler() {} })
      windows.push(this)
    }
    setAlwaysOnTop() {}
    setMenuBarVisibility() {}
    loadFile() { return Promise.resolve() }
    showInactive() { this.shown = true }
    isDestroyed() { return this.destroyed }
    destroy() { this.destroyed = true; this.emit("closed") }
  }
  const prompt = new FillPrompt({
    BrowserWindow,
    ipcMain: { handle: (name, fn) => handlers.set(name, fn), removeHandler: name => handlers.delete(name) },
    screen: { getCursorScreenPoint: () => ({ x: 0, y: 0 }), getDisplayNearestPoint: () => ({ workArea: { x: 0, y: 0, width: 1000, height: 800 } }) },
    lifetimeMs,
  })
  const send = (name, window, value) => handlers.get(`fill-prompt:${name}`)(
    { sender: window.webContents, senderFrame: window.webContents.mainFrame }, value)
  return { prompt, windows, handlers, send }
}

test("one answer from the prompt window settles the request and closes it", async () => {
  const { prompt, windows, send } = setup()
  for (const [approved, expected] of [[true, "approved"], [false, "declined"], ["yes", "declined"]]) {
    const answer = prompt.ask({ heading: "h" })
    const window = windows.at(-1)
    assert.deepEqual(send("details", window), { heading: "h" })
    send("answer", window, approved)
    assert.equal(await answer, expected)
    assert.equal(window.destroyed, true)
    assert.equal(prompt.open, false)
  }
})

test("another window cannot read or answer the request", async () => {
  const { prompt, windows, send } = setup()
  const answer = prompt.ask({ heading: "h" })
  const stranger = { webContents: { mainFrame: {} } }
  assert.equal(send("details", stranger), null)
  send("answer", stranger, true)
  assert.equal(prompt.open, true)
  windows[0].destroy()
  assert.equal(await answer, "declined")
})

test("a second request is refused, silence expires and dismiss declines", async () => {
  const { prompt } = setup(30)
  const first = prompt.ask({})
  assert.equal(await prompt.ask({}), "busy")
  assert.equal(await first, "expired")
  const second = prompt.ask({})
  prompt.dismiss()
  assert.equal(await second, "declined")
})

test("the setting is off by default, remembered, and a damaged file keeps it on", () => {
  const directory = mkdtempSync(path.join(os.tmpdir(), "heisenberg-fill-"))
  const file = path.join(directory, "fill-confirmation.json")
  try {
    assert.equal(readFillConfirmation(file), false)
    writeFillConfirmation(file, true)
    assert.equal(readFillConfirmation(file), true)
    writeFillConfirmation(file, false)
    assert.equal(readFillConfirmation(file), false)
    writeFileSync(file, "{")
    assert.equal(readFillConfirmation(file), true)
  } finally {
    rmSync(directory, { recursive: true, force: true })
  }
})

test("the device check waits for a busy worker and accepts only a confirmed reply", async () => {
  const live = replies => ({ call: async () => replies.shift() })
  const quick = { attempts: 3, delayMs: 1 }
  assert.equal(await confirmWithDevice(live([{ status: "busy" }, { result: "confirmed" }]), quick), true)
  assert.equal(await confirmWithDevice(live([{ result: "failed" }]), quick), false)
  assert.equal(await confirmWithDevice(live([undefined]), quick), false)
  assert.equal(await confirmWithDevice(live([{ status: "busy" }, { status: "busy" }, { status: "busy" }]), quick), false)
})

test("confirming a fill does not stop the typing check", async () => {
  const live = new LiveBehaviorBridge({ call: async () => ({ result: "confirmed" }) })
  live.active = true
  live.authenticated = true
  const { generation } = live
  assert.deepEqual(await live.call("auth-confirm_fill", { scanSuccess: true }), { result: "confirmed" })
  assert.equal(live.active, true)
  assert.equal(live.authenticated, true)
  assert.equal(live.generation, generation)
})
