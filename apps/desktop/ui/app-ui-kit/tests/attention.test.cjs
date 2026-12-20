const assert = require("node:assert/strict")
const { test } = require("node:test")
const { AttentionTracker, settingsFromEnvironment } = require("../electron/attention.cjs")
const { createAutofillHandler } = require("../electron/autofill.cjs")

const second = 1000
// Simulates one tick per second. `idle` is what getSystemIdleTime would report.
function run(tracker, steps) {
  let now = 0
  const seen = []
  for (const idle of steps) {
    now += second
    seen.push(tracker.update(idle, now))
  }
  return { seen, now }
}

test("short pauses never start attention mode", () => {
  const tracker = new AttentionTracker({ idleMs: 120 * second, attentionMs: 120 * second })
  const { seen } = run(tracker, [0, 30 * second, 60 * second, 90 * second, 0, 0])
  assert.equal(seen.some(Boolean), false)
})

test("input after a long idle gap starts attention mode for a limited time", () => {
  const tracker = new AttentionTracker({ idleMs: 10 * second, attentionMs: 5 * second })
  const { seen, now } = run(tracker, [2000, 6000, 12000, 14000, 0, 1000, 2000, 3000, 4000, 5000, 6000, 7000])
  // Active from the first tick with input, for 5 seconds.
  assert.deepEqual(seen, [false, false, false, false, true, true, true, true, true, false, false, false])
  assert.equal(tracker.active(now), false)
})

test("idle alone does not start attention, only the return of input does", () => {
  const tracker = new AttentionTracker({ idleMs: 10 * second, attentionMs: 30 * second })
  const { seen } = run(tracker, [11000, 12000, 13000, 14000])
  assert.equal(seen.some(Boolean), false)
})

test("a matching window ends attention mode early", () => {
  const tracker = new AttentionTracker({ idleMs: 10 * second, attentionMs: 60 * second })
  const { now } = run(tracker, [11000, 0])
  assert.equal(tracker.active(now), true)
  tracker.confirm()
  assert.equal(tracker.active(now), false)
  // A new long gap arms it again.
  const next = run(tracker, [11000, 0])
  assert.equal(tracker.active(next.now + now), true)
})

test("bad readings are ignored and reset clears everything", () => {
  const tracker = new AttentionTracker({ idleMs: 10 * second, attentionMs: 60 * second })
  assert.equal(tracker.update(NaN, 1000), false)
  assert.equal(tracker.update(-5, 2000), false)
  run(tracker, [11000, 0])
  tracker.reset()
  assert.equal(tracker.active(5000), false)
})

test("remaining time counts down", () => {
  const tracker = new AttentionTracker({ idleMs: 10 * second, attentionMs: 10 * second })
  tracker.update(11000, 1000)
  tracker.update(0, 2000)
  assert.equal(tracker.remainingMs(2000), 10000)
  assert.equal(tracker.remainingMs(7000), 5000)
  assert.equal(tracker.remainingMs(13000), 0)
})

test("settings come from the environment and fall back when invalid", () => {
  assert.deepEqual(settingsFromEnvironment({}), { idleMs: 120000, attentionMs: 120000 })
  assert.deepEqual(
    settingsFromEnvironment({ HEISENBERG_ATTENTION_IDLE_MS: "15000", HEISENBERG_ATTENTION_MS: "60000" }),
    { idleMs: 15000, attentionMs: 60000 })
  assert.deepEqual(
    settingsFromEnvironment({ HEISENBERG_ATTENTION_IDLE_MS: "10", HEISENBERG_ATTENTION_MS: "soon" }),
    { idleMs: 120000, attentionMs: 120000 })
  assert.deepEqual(
    settingsFromEnvironment({ HEISENBERG_ATTENTION_IDLE_MS: "99999999999" }),
    { idleMs: 120000, attentionMs: 120000 })
})

const origin = "https://login.example.test"
const record = { record_id: "r", title: "T", url: origin + "/login", username: "u", password: "synthetic-password" }
function vault() {
  const calls = []
  return {
    generation: 1, calls, enforceLocalPolicy: () => true,
    call: async operation => { calls.push(operation); return { ok: true, result: operation === "list" ? [record] : record } },
  }
}

test("autofill releases nothing while the person is not yet confirmed", async () => {
  const fixture = vault()
  let needed = true
  const handle = createAutofillHandler(fixture, () => false, () => needed)
  const refused = await handle({ version: 1, action: "list", origin })
  assert.deepEqual(refused, { ok: false, code: "VERIFICATION_NEEDED" })
  assert.deepEqual(fixture.calls, [])

  needed = false
  const list = await handle({ version: 1, action: "list", origin })
  assert.equal(list.ok, true)
  // Attention starts again between the list and the fill: nothing is released.
  needed = true
  const fill = await handle({ version: 1, action: "fill", origin, ticket: list.ticket, record_id: "r" })
  assert.deepEqual(fill, { ok: false, code: "VERIFICATION_NEEDED" })
  assert.equal(JSON.stringify(fill).includes("synthetic-password"), false)
})
