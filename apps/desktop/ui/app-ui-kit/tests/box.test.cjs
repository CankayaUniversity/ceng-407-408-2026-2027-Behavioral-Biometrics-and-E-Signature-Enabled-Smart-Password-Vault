const { test } = require("node:test")
const assert = require("node:assert/strict")
const { SimulatedBox } = require("../electron/box.cjs")
const { SessionWatch } = require("../electron/session-watch.cjs")
const { createTray } = require("../electron/tray.cjs")

const trusted = { trusted: true, state: "TRUSTED", attentionActive: false, now: 0 }

test("the box starts plugged in and can be pulled and put back", () => {
  const box = new SimulatedBox()
  assert.equal(box.connected, true)
  box.unplug()
  assert.equal(box.connected, false)
  box.plug()
  assert.equal(box.connected, true)
})

test("the refusal is a signed-out reply with the disconnect reason", () => {
  const reply = new SimulatedBox().refusal()
  assert.equal(reply.authenticated, false)
  assert.equal(reply.state, "UNAVAILABLE")
  assert.equal(reply.reason, "DEVICE_UNAVAILABLE")
})

test("pulling the box ends filled sessions at once, even during attention", () => {
  const watch = new SessionWatch({ graceMs: 30000 })
  watch.update(trusted)
  watch.sever()
  assert.equal(watch.restrictionId, 1)
  assert.equal(watch.inGrace, false)
  // The logout that follows is the same loss, not a second one.
  watch.update({ trusted: false, state: "SIGNED_OUT", attentionActive: true, now: 1000 })
  assert.equal(watch.restrictionId, 1)
})

test("pulling the box cuts a running grace period short", () => {
  const watch = new SessionWatch({ graceMs: 30000 })
  watch.update(trusted)
  watch.update({ trusted: false, state: "SUSPICIOUS", attentionActive: true, now: 1000 })
  assert.equal(watch.restrictionId, 0)
  watch.sever()
  assert.equal(watch.restrictionId, 1)
  watch.update({ trusted: false, state: "SUSPICIOUS", attentionActive: true, now: 40000 })
  assert.equal(watch.restrictionId, 1)
})

test("a sign-in that the watch has not seen yet still counts, no session does not", () => {
  const signedIn = new SessionWatch()
  signedIn.sever({ trusted: true })
  assert.equal(signedIn.restrictionId, 1)
  const nobody = new SessionWatch()
  nobody.sever()
  assert.equal(nobody.restrictionId, 0)
})

test("the menu bar offers to unplug or plug the box", () => {
  let menu = []
  const electron = {
    nativeImage: { createFromPath: () => ({ setTemplateImage() {} }) },
    Menu: { buildFromTemplate: items => items },
    Tray: class { setToolTip() {} setContextMenu(items) { menu = items } on() {} destroy() {} },
  }
  let connected = true
  let toggles = 0
  const tray = createTray({
    electron,
    view: () => ({ authenticated: connected, monitor: "off", boxConnected: connected }),
    showWindow() {}, verifyNow() {}, lockVault() {}, toggleMonitor() {}, quit() {},
    toggleBox: () => { toggles++; connected = !connected },
  })
  const labels = () => menu.map(item => item.label)
  assert.ok(labels().includes("Unplug box (simulator)"))
  menu.find(item => item.label === "Unplug box (simulator)").click()
  tray.refresh()
  assert.equal(toggles, 1)
  assert.ok(labels().includes("Box: unplugged (simulator)"))
  assert.ok(labels().includes("Plug box back in (simulator)"))
})
