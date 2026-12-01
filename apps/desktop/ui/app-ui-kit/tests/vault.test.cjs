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
