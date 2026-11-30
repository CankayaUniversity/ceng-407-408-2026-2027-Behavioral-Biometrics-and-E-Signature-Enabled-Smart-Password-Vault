import { test } from "node:test"
import assert from "node:assert/strict"
import {
  ScopedTimingCollector,
  eligibleCode,
} from "../apps/web/src/behavior/timing.ts"
import { LiveController } from "../apps/web/src/behavior/live-controller.ts"
import { LiveBehaviorBridge } from "../electron/live-behavior.cjs"

test("timings are emitted in press order during rollover and contain no keys", () => {
  const timing = new ScopedTimingCollector()
  timing.down("KeyA", 10)
  timing.down("KeyB", 20)
  assert.deepEqual(timing.up("KeyB", 40), [])
  assert.deepEqual(timing.up("KeyA", 50), [
    { dwell_ms: 40, down_down_ms: null, flight_ms: null },
    { dwell_ms: 20, down_down_ms: 10, flight_ms: -30 },
  ])
})

test("autorepeat, lost releases, long gaps and interruption cannot fabricate transitions", () => {
  const timing = new ScopedTimingCollector()
  timing.down("KeyA", 0)
  timing.down("KeyA", 20, true)
  assert.deepEqual(timing.up("KeyA", 100), [
    { dwell_ms: 100, down_down_ms: null, flight_ms: null },
  ])
  timing.down("KeyB", 3000)
  assert.deepEqual(timing.up("KeyB", 3100), [
    { dwell_ms: 100, down_down_ms: null, flight_ms: null },
  ])
  timing.down("KeyC", 3200)
  timing.reset()
  assert.deepEqual(timing.up("KeyC", 3300), [])
  timing.down("KeyD", 3400)
  timing.down("KeyE", 5500)
  assert.deepEqual(timing.up("KeyE", 5600), [
    { dwell_ms: 100, down_down_ms: null, flight_ms: null },
  ])
  assert.equal(eligibleCode("KeyA"), true)
  for (const code of [
    "Backspace",
    "Enter",
    "ControlLeft",
    "F1",
    "secret password",
  ])
    assert.equal(eligibleCode(code), false)
})

const ready = {
  status: "ready",
  authenticated: true,
  capture_active: false,
  model_ready: true,
}
function api(overrides = {}) {
  return {
    login: async () => ready,
    status: async () => ready,
    start: async () => ({ ...ready, capture_active: true }),
    samples: async () => ({
      ...ready,
      capture_active: true,
      buffered_samples: 0,
    }),
    pause: async () => ({ ...ready, status: "paused" }),
    finish: async () => ready,
    logout: async () => ({
      status: "stopped",
      authenticated: false,
      capture_active: false,
    }),
    deleteProfile: async () => ({ ...ready, model_ready: false }),
    ...overrides,
  }
}

test("controller never captures without consent and clears input on blur/logout", async () => {
  let calls = 0
  const controller = new LiveController(
    api({
      samples: async (batch) => {
        calls++
        assert.equal(batch.length, 1)
        return ready
      },
    })
  )
  assert.equal(await controller.command("enroll"), false)
  controller.setConsent(true)
  assert.equal(await controller.command("enroll"), true)
  controller.down("KeyA", 10, false)
  controller.up("KeyA", 80, false)
  await controller.tick()
  assert.equal(calls, 1)
  assert.equal(controller.getSnapshot().active, false)
  await controller.command("verify")
  controller.down("KeyA", 100, false)
  controller.interrupt()
  controller.up("KeyA", 150, false)
  await controller.tick()
  assert.equal(calls, 1)
  await controller.command("logout")
  assert.equal(controller.getSnapshot().consent, false)
})

test("late samples after logout cannot restore verification or active collection", async () => {
  let resolve
  const controller = new LiveController(
    api({
      samples: () =>
        new Promise((r) => {
          resolve = r
        }),
    })
  )
  controller.setConsent(true)
  await controller.command("verify")
  controller.down("KeyA", 10, false)
  controller.up("KeyA", 80, false)
  const pending = controller.tick()
  await controller.command("logout")
  resolve({ ...ready, capture_active: true, verification: { accepted: true } })
  await pending
  assert.equal(controller.getSnapshot().result.status, "stopped")
  assert.equal(controller.getSnapshot().active, false)
})

test("native bridge disables capture immediately, serializes pause and discards late scores", async () => {
  const commands = []
  let resolve
  const bridge = new LiveBehaviorBridge({
    call: async (command) => {
      commands.push(command)
      if (command === "live_samples")
        return new Promise((r) => {
          resolve = r
        })
      return { ...ready, capture_active: command === "live_start" }
    },
  })
  assert.equal((await bridge.call("samples", {})).status, "paused")
  await bridge.call("start", { consent: true, mode: "verify" })
  const pending = bridge.call("samples", { samples: [] })
  await new Promise((r) => setImmediate(r))
  const stopped = bridge.call("logout")
  assert.equal(bridge.active, false)
  resolve({ ...ready, capture_active: true, verification: { accepted: true } })
  assert.equal((await pending).status, "cancelled")
  await stopped
  assert.deepEqual(commands, ["live_start", "live_samples", "live_logout"])
  assert.equal(bridge.active, false)
})
