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
    "Delete",
    "Enter",
    "AltLeft",
    "Digit2",
    "F1",
  ]) {
    assert.equal(eligibleCode(code), true)
  }
  assert.equal(eligibleCode(""), false)
  assert.equal(eligibleCode("Unidentified"), false)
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

test("completed score survives partial input, status polls and pause until the next recording", async () => {
  const verification = {
    accepted: true,
    reason: "match",
    distance: 1.25,
    threshold: 3,
  }
  let scored = false
  let active = true
  const controller = new LiveController(
    api({
      samples: async () => {
        const result = {
          ...ready,
          capture_active: true,
          verification: scored ? null : verification,
        }
        scored = true
        return result
      },
      status: async () => ({ ...ready, capture_active: active }),
      pause: async () => {
        active = false
        return { ...ready, status: "paused" }
      },
    })
  )
  controller.setConsent(true)
  await controller.command("verify")
  for (const at of [10, 100]) {
    controller.down("KeyA", at, false)
    controller.up("KeyA", at + 50, false)
    await controller.tick()
    assert.deepEqual(
      controller.getSnapshot().lastScore?.verification,
      verification
    )
  }
  for (let i = 0; i < 10; i++) await controller.tick()
  assert.deepEqual(
    controller.getSnapshot().lastScore?.verification,
    verification
  )
  await controller.command("pause")
  assert.deepEqual(
    controller.getSnapshot().lastScore?.verification,
    verification
  )
  await controller.command("verify")
  assert.equal(controller.getSnapshot().lastScore, null)
})

test("two typists can save one score each across recordings and comparison clears on withdrawal", async () => {
  let distance = 7
  const controller = new LiveController(
    api({
      samples: async () => ({
        ...ready,
        capture_active: true,
        verification: {
          accepted: false,
          reason: "behavior_mismatch",
          distance,
          threshold: 3,
        },
      }),
    })
  )
  controller.setConsent(true)
  for (const group of ["owner", "guest"]) {
    await controller.command("verify")
    controller.down("KeyA", 10, false)
    controller.up("KeyA", 70, false)
    await controller.tick()
    await controller.command("pause")
    controller.saveScore(group)
    controller.saveScore(group)
    distance = 60
  }
  assert.deepEqual(controller.getSnapshot().comparison, {
    owner: [7],
    guest: [60],
  })
  controller.setConsent(false)
  assert.deepEqual(controller.getSnapshot().comparison, {
    owner: [],
    guest: [],
  })
})

test("demo calibration freezes the separator and tests only new windows", async () => {
  const { calibrateDemo } =
    await import("../apps/web/src/behavior/demo-calibration.ts")
  assert.equal(calibrateDemo({ owner: [1, 2], guest: [5, 6, 7] }), null)
  assert.equal(
    calibrateDemo({ owner: [1, 2, 7], guest: [5, 6, 7] }).threshold,
    null
  )
  let distance = 0
  const controller = new LiveController(
    api({
      samples: async () => ({
        ...ready,
        capture_active: true,
        verification: {
          accepted: false,
          reason: "behavior_mismatch",
          distance,
          threshold: 3,
        },
      }),
    })
  )
  controller.setConsent(true)
  async function record(group, value) {
    distance = value
    await controller.command("verify")
    controller.down("KeyA", 10, false)
    controller.up("KeyA", 70, false)
    await controller.tick()
    await controller.command("pause")
    controller.saveScore(group)
  }
  for (const value of [7, 10, 20]) await record("owner", value)
  for (const value of [40, 50, 60]) await record("guest", value)
  controller.beginDemoTest()
  assert.equal(controller.getSnapshot().calibration.threshold, 30)
  assert.deepEqual(controller.getSnapshot().comparison, {
    owner: [],
    guest: [],
  })
  assert.equal(controller.getSnapshot().lastScore, null)
  await record("guest", 15)
  assert.equal(controller.getSnapshot().calibration.threshold, 30)
  assert.deepEqual(controller.getSnapshot().comparison.guest, [15])
  assert.equal(controller.getSnapshot().lastScore.verification.threshold, 3)
})

test("enrollment and profile confirmations survive ordinary status checks", async () => {
  let saved = false
  const pending = { ...ready, model_ready: false, enrollment_sessions: 2 }
  const controller = new LiveController(
    api({
      samples: async () => ({ ...pending, status: "enrollment_recorded" }),
      status: async () => (saved ? ready : pending),
      finish: async () => {
        saved = true
        return ready
      },
    })
  )
  controller.setConsent(true)
  await controller.command("enroll")
  controller.down("KeyA", 10, false)
  controller.up("KeyA", 70, false)
  await controller.tick()
  for (let i = 0; i < 10; i++) await controller.tick()
  assert.deepEqual(controller.getSnapshot().enrollmentNotice, {
    kind: "recorded",
    count: 2,
  })
  await controller.command("finish")
  for (let i = 0; i < 10; i++) await controller.tick()
  assert.deepEqual(controller.getSnapshot().enrollmentNotice, {
    kind: "saved",
    count: 2,
  })
})

test("editing keys and symbol modifiers emit timing samples in one uninterrupted recording", async () => {
  const controller = new LiveController(
    api({
      samples: async (samples) => {
        assert.equal(samples.length, 6)
        assert.ok(samples.every((sample) => Object.keys(sample).length === 3))
        return {
          ...ready,
          capture_active: true,
          buffered_samples: samples.length,
        }
      },
    })
  )
  controller.setConsent(true)
  await controller.command("enroll")
  const keys = ["KeyA", "Enter", "Backspace", "Delete", "ShiftLeft", "Digit2"]
  for (const [index, code] of keys.entries()) {
    const down = 100 * index
    if (eligibleCode(code)) controller.down(code, down, false)
    if (eligibleCode(code)) controller.up(code, down + 42, false)
  }
  await controller.tick()
  assert.equal(controller.getSnapshot().observed, 6)
  assert.equal(controller.getSnapshot().active, true)
})
