const assert = require("node:assert/strict")
const { test } = require("node:test")
const { AttentionTracker, settingsFromEnvironment } = require("../electron/attention.cjs")
const { createAutofillHandler } = require("../electron/autofill.cjs")

const second = 1000
// Simulates one tick per second. `idle` is what getSystemIdleTime would report.
function run(tracker, steps) {
  const seen = []
  for (const idle of steps) seen.push(tracker.update(idle))
  return seen
}

test("short pauses never start attention mode", () => {
  const tracker = new AttentionTracker({ idleMs: 120 * second })
  const seen = run(tracker, [0, 30 * second, 60 * second, 90 * second, 0, 0])
  assert.equal(seen.some(Boolean), false)
})

test("input after a long idle gap starts attention mode", () => {
  const tracker = new AttentionTracker({ idleMs: 10 * second })
  const seen = run(tracker, [2000, 6000, 12000, 14000, 0, 1000])
  assert.deepEqual(seen, [false, false, false, false, true, true])
})

test("time passing never ends attention mode", () => {
  const tracker = new AttentionTracker({ idleMs: 10 * second })
  run(tracker, [11000, 0])
  // Ten minutes of ordinary input without any evidence.
  const seen = run(tracker, Array.from({ length: 600 }, (_, i) => (i % 3) * 500))
  assert.equal(seen.every(Boolean), true)
  assert.equal(tracker.active(), true)
})

test("idle alone does not start attention, only the return of input does", () => {
  const tracker = new AttentionTracker({ idleMs: 10 * second })
  const seen = run(tracker, [11000, 12000, 13000, 14000])
  assert.equal(seen.some(Boolean), false)
})

test("a long gap reports once that the person is away, before input returns", () => {
  let away = 0
  const tracker = new AttentionTracker({ idleMs: 10 * second, onAway: () => away++ })
  run(tracker, [0, 9000])
  assert.equal(away, 0)
  run(tracker, [10000, 11000, 60000])
  assert.equal(away, 1)
  assert.equal(tracker.active(), false)
  run(tracker, [0, 2000]) // back, still not confirmed
  assert.equal(away, 1)
  run(tracker, [12000]) // a second gap
  assert.equal(away, 2)
})

test("a matching window or a fresh fingerprint ends attention mode", () => {
  const tracker = new AttentionTracker({ idleMs: 10 * second })
  run(tracker, [11000, 0])
  assert.equal(tracker.active(), true)
  tracker.confirm()
  assert.equal(tracker.active(), false)
  // A new long gap arms it again.
  run(tracker, [11000, 0])
  assert.equal(tracker.active(), true)
})

test("bad readings are ignored and reset clears everything", () => {
  const tracker = new AttentionTracker({ idleMs: 10 * second })
  assert.equal(tracker.update(NaN), false)
  assert.equal(tracker.update(-5), false)
  run(tracker, [11000, 0])
  tracker.reset()
  assert.equal(tracker.active(), false)
})

test("the idle threshold comes from the environment and falls back when invalid", () => {
  assert.deepEqual(settingsFromEnvironment({}), { idleMs: 120000 })
  assert.deepEqual(settingsFromEnvironment({ HEISENBERG_ATTENTION_IDLE_MS: "15000" }), { idleMs: 15000 })
  assert.deepEqual(settingsFromEnvironment({ HEISENBERG_ATTENTION_IDLE_MS: "10" }), { idleMs: 120000 })
  assert.deepEqual(settingsFromEnvironment({ HEISENBERG_ATTENTION_IDLE_MS: "99999999999" }), { idleMs: 120000 })
  // The old attention length setting no longer does anything.
  assert.deepEqual(settingsFromEnvironment({ HEISENBERG_ATTENTION_MS: "60000" }), { idleMs: 120000 })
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
