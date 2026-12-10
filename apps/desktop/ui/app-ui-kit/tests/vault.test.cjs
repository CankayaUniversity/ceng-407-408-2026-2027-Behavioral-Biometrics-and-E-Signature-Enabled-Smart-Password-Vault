const assert = require("node:assert/strict")
const { test } = require("node:test")
const { VaultBridge } = require("../electron/vault.cjs")

test("lock invalidates a binding lookup before it can launch a worker", async () => {
  let resolveBinding
  const bridge = new VaultBridge(
    null,
    {
      call: () =>
        new Promise((resolve) => {
          resolveBinding = resolve
        }),
    },
    () => {}
  )
  const result = bridge.call("status")
  await new Promise((resolve) => setImmediate(resolve))
  await bridge.call("lock")
  resolveBinding({ binding: { user_id: "test-user" } })
  assert.deepEqual(await result, { ok: false, code: "VAULT_LOCKED" })
  assert.equal(bridge.child, null)
})

test("worker operations and invalid inputs are rejected before session lookup", async () => {
  const bridge = new VaultBridge(
    null,
    {
      call: () => assert.fail("Invalid request reached the session worker"),
    },
    () => {}
  )
  for (const [operation, payload] of [
    ["shutdown", {}],
    ["get", { record_id: "../vault.json" }],
    ["unlock", { master_password: "á".repeat(2049) }],
    ["add", { title: [], username: "", password: "" }],
  ])
    assert.deepEqual(await bridge.call(operation, payload), {
      ok: false,
      code: "INVALID_REQUEST",
    })
})

const { EventEmitter } = require("node:events")
const trustedBinding = {
  binding: {
    session_id: "test-session",
    user_id: "test-user",
    bearer_token: "test-only",
  },
  last_reauth_at: null,
}

function existingBridge(readBinding) {
  const bridge = new VaultBridge(null, { call: readBinding }, () => {})
  const child = new EventEmitter()
  child.stdin = { end: () => child.emit("close") }
  bridge.child = child
  bridge.boundSession = trustedBinding
  return bridge
}

test("a direct reveal against a running worker still requires a current native binding", async () => {
  const bridge = existingBridge(async () => ({}))
  bridge.exchange = () =>
    assert.fail("An unauthorized request reached the vault worker")
  assert.deepEqual(
    await bridge.call("get", {
      record_id: "00000000-0000-0000-0000-000000000001",
    }),
    {
      ok: false,
      code: "UNAUTHORIZED_SESSION",
    }
  )
})

test("a worker's late successful reply is discarded when its native binding changes", async () => {
  let lookups = 0
  const bridge = existingBridge(async () =>
    ++lookups === 1
      ? trustedBinding
      : { ...trustedBinding, last_reauth_at: "new-recovery-generation" }
  )
  bridge.exchange = async () => ({
    ok: true,
    result: { password: "synthetic-sensitive-data" },
  })
  assert.deepEqual(
    await bridge.call("get", {
      record_id: "00000000-0000-0000-0000-000000000001",
    }),
    {
      ok: false,
      code: "UNAUTHORIZED_SESSION",
    }
  )
  assert.equal(bridge.child, null)
})
