
const { test } = require("node:test")
const assert = require("node:assert/strict")
const { once } = require("node:events")
const { EnrollmentBridge } = require("../electron/enrollment.cjs")

test("login does not automatically create a new worker", async () => {
  const bridge = new EnrollmentBridge()

  const result = await bridge.signLoginChallenge({}, true)

  assert.equal(result.error, "RE_ENROLLMENT_REQUIRED")
  assert.equal(result.retryable, false)
  assert.equal(bridge.child, null)
})

test("login challenge is forwarded to the existing bridge", async () => {
  const bridge = new EnrollmentBridge()
  const challenge = { challenge_id: "test-challenge" }

  bridge.call = async (command, data) => {
    assert.equal(command, "sign_login_challenge")
    assert.deepEqual(data.challenge, challenge)
    assert.equal(data.scanSuccess, true)

    return { error: null }
  }

  const result = await bridge.signLoginChallenge(challenge, true)

  assert.equal(result.error, null)
})

test("worker termination and restart require enrollment", async () => {
  const bridge = new EnrollmentBridge()

  const challenge = {
    version: 1,
    challenge_id: "test-challenge",
    request_id: "test-request",
    user_id: "test-user",
    device_id: "test-device",
    purpose: "login",
    nonce: "test-nonce",
    expires_at: new Date(Date.now() + 60000).toISOString(),
  }

  try {
    bridge.start()

    const firstChild = bridge.child
    const initial = await bridge.signLoginChallenge(challenge, true)

    assert.equal(initial.error, "RE_ENROLLMENT_REQUIRED")

    const exited = once(firstChild, "exit")
    bridge.stop()
    await exited

    assert.equal(bridge.child, null)

    const stopped = await bridge.signLoginChallenge(challenge, true)

    assert.equal(stopped.error, "RE_ENROLLMENT_REQUIRED")
    assert.equal(bridge.child, null)

    bridge.start()

    assert.notEqual(bridge.child, firstChild)

    const restarted = await bridge.signLoginChallenge(challenge, true)

    assert.equal(restarted.error, "RE_ENROLLMENT_REQUIRED")
    assert.equal(restarted.response, undefined)
  } finally {
    bridge.stop()
  }
})
