const { test } = require("node:test")
const assert = require("node:assert/strict")
const { EventEmitter } = require("node:events")
const { PassThrough } = require("node:stream")
const { InputMonitorBridge, validSamples, verificationStartDue } = require("../electron/input-monitor.cjs")

function fakeProcess() {
  const child = new EventEmitter()
  child.stdout = new PassThrough()
  child.stdin = Object.assign(new EventEmitter(), { end() { child.stdinClosed = true } })
  child.kill = () => { child.killed = true }
  const bridge = new InputMonitorBridge({ spawnProcess: () => child, python: () => "python" })
  return { child, bridge }
}
const send = (child, message) => child.stdout.write(JSON.stringify(message) + "\n")
const tick = () => new Promise(resolve => setImmediate(resolve))
const window100 = () => Array.from({ length: 100 }, () => ({ dwell_ms: 80, down_down_ms: 150, flight_ms: 70 }))

test("states follow the worker: starting, listening, off", async () => {
  const { child, bridge } = fakeProcess()
  const states = []
  bridge.onState = state => states.push(state)
  bridge.start()
  send(child, { type: "ready", permission: "granted" })
  await tick()
  bridge.stop()
  assert.deepEqual(states, ["starting", "listening", "off"])
  assert.equal(child.killed, true)
  assert.equal(child.stdinClosed, true)
})

test("a full window of timing samples is passed on", async () => {
  const { child, bridge } = fakeProcess()
  const received = []
  bridge.onSamples = samples => received.push(samples)
  bridge.start()
  send(child, { type: "samples", samples: window100() })
  await tick()
  assert.equal(received.length, 1)
  assert.equal(received[0].length, 100)
})

test("samples with extra fields, too many rows or bad numbers are dropped", async () => {
  const { child, bridge } = fakeProcess()
  const received = []
  bridge.onSamples = samples => received.push(samples)
  bridge.start()
  send(child, { type: "samples", samples: [{ dwell_ms: 80, down_down_ms: null, flight_ms: null, key: "a" }] })
  send(child, { type: "samples", samples: [...window100(), window100()[0]] })
  send(child, { type: "samples", samples: [{ dwell_ms: "80", down_down_ms: null, flight_ms: null }] })
  send(child, { type: "samples", samples: [] })
  send(child, { type: "samples" })
  await tick()
  assert.deepEqual(received, [])
  assert.equal(validSamples(window100()), true)
})

test("denied permission is reported and is not overwritten when the worker exits", async () => {
  const { child, bridge } = fakeProcess()
  bridge.start()
  send(child, { type: "ready", permission: "denied" })
  send(child, { type: "error", code: "INPUT_MONITORING_DENIED" })
  await tick()
  assert.equal(bridge.state, "denied")
  child.emit("exit", 3)
  assert.equal(bridge.state, "denied")
})

test("a worker that dies unexpectedly makes the monitor unavailable", async () => {
  const { child, bridge } = fakeProcess()
  bridge.start()
  send(child, { type: "ready", permission: "granted" })
  await tick()
  child.emit("exit", 1)
  assert.equal(bridge.state, "unavailable")
})

test("a missing interpreter makes the monitor unavailable", () => {
  const bridge = new InputMonitorBridge({ spawnProcess: () => { throw new Error("ENOENT") } })
  bridge.start()
  assert.equal(bridge.state, "unavailable")
})

test("activity heartbeats give the last input time and ignore garbage lines", async () => {
  const { child, bridge } = fakeProcess()
  const beats = []
  bridge.onActivity = beat => beats.push(beat)
  bridge.start()
  child.stdout.write("not json\n")
  send(child, { type: "activity", keys: 3, mouse: 7, idle_ms: 1500, progress: 42 })
  send(child, { type: "activity", keys: 1, mouse: 1, idle_ms: "soon" })
  await tick()
  assert.ok(Date.now() - bridge.lastActivityAt >= 1500 - 50)
  send(child, { type: "activity", keys: 0, mouse: 0, idle_ms: 10, progress: 5000 })
  send(child, { type: "activity", keys: 0, mouse: 0, idle_ms: 20, progress: "many" })
  await tick()
  // Typing progress is clamped to a window and missing or bad values count as 0.
  assert.deepEqual(beats, [
    { keys: 3, mouse: 7, idleMs: 1500, progress: 42 },
    { keys: 0, mouse: 0, idleMs: 10, progress: 100 },
    { keys: 0, mouse: 0, idleMs: 20, progress: 0 },
  ])
})

test("start twice runs one worker and stop clears activity", () => {
  let spawned = 0
  const child = fakeProcess().child
  const bridge = new InputMonitorBridge({ spawnProcess: () => { spawned++; return child }, python: () => "python" })
  bridge.start()
  bridge.start()
  assert.equal(spawned, 1)
  bridge.lastActivityAt = 1
  bridge.stop()
  assert.equal(bridge.lastActivityAt, null)
  assert.equal(bridge.state, "off")
})

test("live verification starts only when monitoring, session and idle worker agree", () => {
  const ready = { monitorEnabled: true, monitorState: "listening", authenticated: true, active: false, pending: 0, sinceLastMs: 20000, retryMs: 15000 }
  assert.equal(verificationStartDue(ready), true)
  for (const change of [
    { monitorEnabled: false }, { monitorState: "starting" }, { authenticated: false },
    { active: true }, { pending: 1 }, { sinceLastMs: 5000 },
  ]) assert.equal(verificationStartDue({ ...ready, ...change }), false, JSON.stringify(change))
  // The first attempt after launch is never held back by the retry window.
  assert.equal(verificationStartDue({ ...ready, sinceLastMs: Infinity }), true)
})
