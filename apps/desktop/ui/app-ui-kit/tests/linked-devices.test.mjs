import assert from "node:assert/strict"
import test from "node:test"
import { manageDevices } from "../electron/devices.cjs"

for (const approve of [false, true]) {
  test("phone approval requires explicit native confirmation: " + approve, async () => {
    const calls = []
    const replies = [1, approve ? 1 : 0, 0]
    const enrollment = {
      async call(command, payload) {
        assert.equal(command, "linked_devices")
        calls.push(payload)
        return { ok: true, session: "owner", data: { user_id: "account", devices: [] } }
      },
    }
    await manageDevices({}, enrollment, () => false, {
      clipboard: { readText: async () => "x".repeat(43) },
      dialog: { showMessageBox: async () => ({ response: replies.shift() }) },
    })
    assert.deepEqual(calls.map(c => c.action), approve ? ["list", "approve"] : ["list"])
    if (approve) assert.equal(calls[1].session, "owner")
  })
}
