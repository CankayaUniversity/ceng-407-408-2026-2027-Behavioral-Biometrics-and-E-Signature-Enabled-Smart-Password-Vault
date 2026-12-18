
const { test } = require("node:test")
const assert = require("node:assert/strict")
const { once } = require("node:events")
const { EnrollmentBridge } = require("../electron/enrollment.cjs")
const { DeviceIdentityStore } = require("../electron/device-identity.cjs")
const { mkdtemp, readFile, rm } = require("node:fs/promises")
const { join } = require("node:path")
const { tmpdir } = require("node:os")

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

test("identity store publishes one encrypted record and never overwrites it", async () => {
  const directory = await mkdtemp(join(tmpdir(), "heisenberg-device-store-"))
  const saved = { private_key: "test-only" }
  const encrypted = Buffer.from("opaque ciphertext from test key store")
  const store = new DeviceIdentityStore(directory, {
    isAsyncEncryptionAvailable: async () => true,
    encryptStringAsync: async () => encrypted,
    decryptStringAsync: async (contents) => {
      assert.deepEqual(contents, encrypted)
      return { result: JSON.stringify(saved) }
    },
  })
  try {
    assert.equal(await store.save(saved, () => false), false)
    assert.equal(await store.exists(), false)
    assert.equal(await store.save(saved, () => true), true)
    assert.deepEqual(await readFile(store.filename), encrypted)
    assert.deepEqual(await store.load(), saved)
    await assert.rejects(store.save({ private_key: "different" }, () => true), { code: "EEXIST" })
    assert.deepEqual(await store.load(), saved)
  } finally {
    await rm(directory, { recursive: true, force: true })
  }
})

test("failed identity save blocks login and can retry without registering again", async () => {
  const identity = { private_key: "test-only" }
  let blocked = true
  const bridge = new EnrollmentBridge(null, {
    save: async (input) => {
      assert.deepEqual(input, identity)
      if (blocked) throw new Error("Key store unavailable")
      return true
    },
  })
  const commands = []
  bridge.request = async (command) => {
    commands.push(command)
    return command === "export_device_identity"
      ? { identity }
      : { error: null, snapshot: { paired: true } }
  }
  const failed = await bridge.call("complete")
  assert.equal(failed.error, "DEVICE_IDENTITY_SAVE_FAILED")
  assert.equal(failed.retryable, true)
  assert.equal((await bridge.call("auth_begin")).error, "DEVICE_IDENTITY_SAVE_FAILED")
  blocked = false
  assert.deepEqual(await bridge.call("complete"), { error: null, snapshot: { paired: true } })
  assert.deepEqual(commands, ["complete", "export_device_identity", "complete", "export_device_identity"])
})

test("cold status distinguishes saved, missing and unreadable devices without signing in", async () => {
  for (const saved of [false, true]) {
    const bridge = new EnrollmentBridge(null, { exists: async () => saved })
    const status = await bridge.call("auth_status")
    assert.equal(status.reason, saved ? "DEVICE_SAVED" : "RE_ENROLLMENT_REQUIRED")
    assert.equal(status.state, "SIGNED_OUT")
    assert.equal(status.device_ready, false)
    assert.equal(status.authenticated, false)
    assert.equal(bridge.child, null)
  }
  const bridge = new EnrollmentBridge(null, {
    exists: async () => { throw new Error("Storage unavailable") },
  })
  assert.equal((await bridge.call("auth_status")).error, "DEVICE_IDENTITY_UNREADABLE")
  assert.equal(bridge.child, null)
})
