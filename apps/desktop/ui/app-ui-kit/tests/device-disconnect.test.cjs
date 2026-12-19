const { test } = require("node:test")
const assert = require("node:assert/strict")
const { once } = require("node:events")
const { EnrollmentBridge } = require("../electron/enrollment.cjs")
const { LiveBehaviorBridge } = require("../electron/live-behavior.cjs")

test("worker loss cancels an outstanding login without retrying it", async () => {
  const bridge = new EnrollmentBridge()
  let stops = 0
  bridge.onStopped = () => stops++
  bridge.start()
  const worker = bridge.child
  const exited = once(worker, "exit")
  try {
    const pending = bridge.call("auth_complete", { scanSuccess: true })
    assert.ok(bridge.pending)
    bridge.stop("BRIDGE_UNAVAILABLE")
    assert.deepEqual(await pending, { error: "BRIDGE_UNAVAILABLE", retryable: false })
    await exited
    assert.equal(stops, 1)
    assert.equal(bridge.child, null)
    assert.equal(bridge.pending, null)
  } finally {
    bridge.stop("CANCELLED", false)
  }
})

test("a late success from the disconnected worker cannot authorize its replacement", async () => {
  const started = Promise.withResolvers()
  const reply = Promise.withResolvers()
  const live = new LiveBehaviorBridge({
    call(command) {
      if (command === "auth_status") return { state: "SIGNED_OUT", authenticated: false }
      started.resolve(command)
      return reply.promise
    },
  })
  const pending = live.call("auth-complete", { scanSuccess: true })
  assert.equal(await started.promise, "auth_complete")
  live.stop()
  reply.resolve({ state: "TRUSTED", authenticated: true })
  assert.equal((await pending).status, "cancelled")
  assert.equal(live.authenticated, false)
  assert.equal((await live.call("auth-status")).state, "SIGNED_OUT")
})
