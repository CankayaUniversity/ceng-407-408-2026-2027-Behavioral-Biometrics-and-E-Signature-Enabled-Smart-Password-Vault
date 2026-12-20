const assert = require("node:assert/strict")
const { test } = require("node:test")
const { SessionWatch } = require("../electron/session-watch.cjs")
const { stepUpGraceMs } = require("../electron/attention.cjs")

const second = 1000
// One reading per second.
function feed(watch, readings, start = 0) {
  let now = start
  const results = []
  for (const reading of readings) {
    now += second
    results.push(watch.update({ now, ...reading }))
  }
  return { results, now }
}
const trusted = { trusted: true, state: "TRUSTED", attentionActive: false }
const restricted = (extra = {}) => ({ trusted: false, state: "SUSPICIOUS", attentionActive: false, ...extra })

test("a restriction outside attention is counted at once", () => {
  const watch = new SessionWatch({ graceMs: 30 * second })
  feed(watch, [trusted, trusted, restricted()])
  assert.equal(watch.restrictionId, 1)
  assert.equal(watch.inGrace, false)
})

test("it is counted once per loss of trust, not once per second", () => {
  const watch = new SessionWatch({ graceMs: 30 * second })
  feed(watch, [trusted, restricted(), restricted(), restricted(), trusted, restricted()])
  assert.equal(watch.restrictionId, 2)
})

test("signing out, revoking and expiry are always counted at once", () => {
  for (const state of ["SIGNED_OUT", "REVOKED", "EXPIRED", "FAILED"]) {
    const watch = new SessionWatch({ graceMs: 30 * second })
    feed(watch, [trusted, { trusted: false, state, attentionActive: true }])
    assert.equal(watch.restrictionId, 1, state)
  }
})

test("a restriction during attention waits for a fingerprint, then counts", () => {
  const watch = new SessionWatch({ graceMs: 5 * second })
  feed(watch, [trusted, restricted({ attentionActive: true })])
  assert.equal(watch.restrictionId, 0)
  assert.equal(watch.inGrace, true)
  feed(watch, [restricted({ attentionActive: true }), restricted({ attentionActive: true })], 2 * second)
  assert.equal(watch.restrictionId, 0)
  const later = feed(watch, Array(6).fill(restricted({ attentionActive: true })), 4 * second)
  assert.equal(watch.restrictionId, 1)
  assert.equal(watch.inGrace, false)
  assert.ok(later.now > 5 * second)
})

test("a fingerprint inside the grace period counts nothing and reports the owner back", () => {
  const watch = new SessionWatch({ graceMs: 30 * second })
  const { results } = feed(watch, [trusted, restricted({ attentionActive: true }), restricted({ attentionActive: true }), trusted])
  assert.equal(watch.restrictionId, 0)
  assert.deepEqual(results.map(r => r.ownerBack), [true, false, false, true])
  assert.equal(watch.inGrace, false)
})

test("a step-up asked a moment ago counts as uncertain even without attention", () => {
  const watch = new SessionWatch({ graceMs: 30 * second })
  feed(watch, [trusted, restricted({ stepUpAt: 1500 })])
  assert.equal(watch.restrictionId, 0)
  assert.equal(watch.inGrace, true)
})

test("an old step-up does not excuse a later restriction", () => {
  const watch = new SessionWatch({ graceMs: 30 * second })
  feed(watch, [trusted, trusted, restricted({ stepUpAt: -100 * second })])
  assert.equal(watch.restrictionId, 1)
})

test("the session being revoked during the grace period counts at once", () => {
  const watch = new SessionWatch({ graceMs: 60 * second })
  feed(watch, [trusted, restricted({ attentionActive: true }), { trusted: false, state: "REVOKED", attentionActive: true }])
  assert.equal(watch.restrictionId, 1)
  assert.equal(watch.inGrace, false)
})

test("the grace period comes from the environment and falls back when invalid", () => {
  assert.equal(stepUpGraceMs({}), 30000)
  assert.equal(stepUpGraceMs({ HEISENBERG_STEPUP_GRACE_MS: "45000" }), 45000)
  assert.equal(stepUpGraceMs({ HEISENBERG_STEPUP_GRACE_MS: "10" }), 30000)
  assert.equal(stepUpGraceMs({ HEISENBERG_STEPUP_GRACE_MS: "99999999" }), 30000)
  assert.equal(stepUpGraceMs({ HEISENBERG_STEPUP_GRACE_MS: "soon" }), 30000)
})
