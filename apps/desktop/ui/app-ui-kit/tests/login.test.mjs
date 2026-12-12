import { test } from "node:test"
import assert from "node:assert/strict"
import { SessionController } from "../apps/web/src/auth/session-controller.ts"
import { LiveBehaviorBridge } from "../electron/live-behavior.cjs"

const reply = (state, overrides = {}) => ({
  schema_version: 1,
  state,
  authenticated: state === "TRUSTED",
  device_ready: true,
  reason: "TEST",
  expires_at: ["AUTH_PENDING", "TRUSTED"].includes(state)
    ? new Date(Date.now() + 60000).toISOString()
    : null,
  mode: "simulator",
  ...overrides,
})
function api(overrides = {}) {
  return {
    begin: async () => reply("AUTH_PENDING"),
    complete: async (scan) => reply(scan ? "TRUSTED" : "FAILED"),
    status: async () => reply("SIGNED_OUT"),
    logout: async () => reply("SIGNED_OUT"),
    ...overrides,
  }
}

test("pending does not authorize; successful signed result and fresh status enable dashboard guard", async () => {
  const controller = new SessionController(
    api({ status: async () => reply("TRUSTED") })
  )
  assert.equal(await controller.run("begin"), false)
  assert.equal(controller.getSnapshot().state, "AUTH_PENDING")
  assert.equal(controller.trusted(), false)
  assert.equal(await controller.run("complete", true), true)
  assert.equal(await controller.refresh(), true)
  await controller.run("logout")
  assert.equal(controller.trusted(), false)
})

test("failed scan, expired session, invalid success and browser-only mode fail closed", async () => {
  const controller = new SessionController(api())
  await controller.run("begin")
  await controller.run("complete", false)
  assert.equal(controller.getSnapshot().state, "FAILED")
  assert.equal(controller.trusted(), false)
  const expired = new SessionController(
    api({
      complete: async () =>
        reply("TRUSTED", { expires_at: new Date(0).toISOString() }),
    })
  )
  assert.equal(await expired.run("complete"), false)
  assert.equal(expired.getSnapshot().state, "EXPIRED")
  const invalid = new SessionController(
    api({ complete: async () => ({ authenticated: true, state: "TRUSTED" }) })
  )
  assert.equal(await invalid.run("complete"), false)
  assert.equal(invalid.trusted(), false)
  assert.equal(await new SessionController(undefined).run("begin"), false)
})

test("late login or poll reply after logout cannot restore dashboard access", async () => {
  let resolveLogin, resolveStatus
  const controller = new SessionController(
    api({
      complete: () =>
        new Promise((resolve) => {
          resolveLogin = resolve
        }),
      status: () =>
        new Promise((resolve) => {
          resolveStatus = resolve
        }),
    })
  )
  const poll = controller.refresh()
  const login = controller.run("complete")
  await controller.run("logout")
  resolveStatus(reply("TRUSTED"))
  resolveLogin(reply("TRUSTED"))
  await Promise.all([poll, login])
  assert.equal(controller.getSnapshot().state, "SIGNED_OUT")
  assert.equal(controller.trusted(), false)
})

test("duplicate submit is ignored and worker invalidation discards a late success", async () => {
  let resolve,
    calls = 0
  const controller = new SessionController(
    api({
      complete: () => {
        calls++
        return new Promise((r) => {
          resolve = r
        })
      },
    })
  )
  const pending = controller.run("complete")
  await controller.run("complete")
  controller.invalidate()
  resolve(reply("TRUSTED"))
  await pending
  assert.equal(calls, 1)
  assert.equal(controller.trusted(), false)
})

test("session status failure immediately removes previously trusted UI state", async () => {
  const controller = new SessionController(
    api({
      status: async () => {
        throw new Error("private")
      },
    })
  )
  await controller.run("complete")
  assert.equal(controller.trusted(), true)
  assert.equal(await controller.refresh(), false)
  assert.equal(controller.getSnapshot().state, "UNAVAILABLE")
  assert.equal(
    JSON.stringify(controller.getSnapshot()).includes("private"),
    false
  )
})

test("native logout cannot be cancelled by the timing panel unmount pause", async () => {
  const calls = []
  const bridge = new LiveBehaviorBridge({
    call: async (command) => {
      calls.push(command)
      return command.startsWith("auth_")
        ? reply("SIGNED_OUT")
        : { status: "paused", capture_active: false }
    },
  })
  const logout = bridge.call("auth-logout")
  const pause = bridge.call("pause")
  await Promise.all([logout, pause])
  assert.deepEqual(calls, ["auth_logout", "live_pause"])
  assert.equal(bridge.active, false)
})

test("authentication status checks preserve active timing on a trusted session", async () => {
  const bridge = new LiveBehaviorBridge({
    call: async (command) =>
      command === "auth_status"
        ? reply("TRUSTED")
        : { status: "collecting", capture_active: true },
  })
  await bridge.call("start")
  assert.equal(bridge.active, true)
  await bridge.call("auth-status")
  assert.equal(bridge.active, true)
})

test("behavioral session rejection invalidates the shared application view", async () => {
  let lost = 0
  const bridge = new LiveBehaviorBridge({
    call: async (command) =>
      command === "auth_status"
        ? reply("TRUSTED")
        : {
            status: "session_required",
            authenticated: false,
            capture_active: false,
          },
  })
  bridge.onSessionLost = () => {
    lost++
  }
  await bridge.call("auth-status")
  await bridge.call("status")
  assert.equal(lost, 1)
  assert.equal(bridge.active, false)
})

test("sandboxed preload exposes the minimal auth API and unsubscribes notifications", async () => {
  const { readFileSync } = await import("node:fs")
  const { runInNewContext } = await import("node:vm")
  const surfaces = {},
    listeners = new Map(),
    calls = []
  runInNewContext(
    readFileSync(new URL("../electron/preload.cjs", import.meta.url), "utf8"),
    {
      require(name) {
        assert.equal(name, "electron")
        return {
          contextBridge: {
            exposeInMainWorld: (name, api) => {
              surfaces[name] = api
            },
          },
          ipcRenderer: {
            invoke: async (...args) => {
              calls.push(args)
              return reply("SIGNED_OUT")
            },
            on: (name, callback) => listeners.set(name, callback),
            removeListener: (name) => listeners.delete(name),
          },
        }
      },
    }
  )
  assert.deepEqual(Object.keys(surfaces).sort(), [
    "behavior",
    "desktopAuth",
    "desktopReauth",
    "desktopVault",
    "enrollment",
    "liveBehavior",
  ])
  await surfaces.desktopAuth.complete(true)
  assert.equal(calls[0][0], "auth:complete")
  assert.equal(calls[0][1].scanSuccess, true)
  assert.deepEqual(Object.keys(surfaces.desktopReauth).sort(), ["begin", "cancel", "finish", "verify"])
  await surfaces.desktopReauth.verify("opaque-flow", "opaque-attempt")
  assert.equal(calls[1][0], "reauth:verify")
  assert.deepEqual(Object.keys(calls[1][1]).sort(), ["attemptId", "flowId"])
  const scans = ["right_index", "right_middle", "right_ring"]
  await surfaces.desktopReauth.verify("opaque-flow", "opaque-attempt", scans)
  assert.equal(calls[2][0], "reauth:verify")
  assert.deepEqual(Object.keys(calls[2][1]).sort(), ["attemptId", "flowId", "scans"])
  assert.deepEqual(calls[2][1].scans, scans)
  let invalidated = 0
  const unsubscribe = surfaces.desktopAuth.onInvalidated(() => {
    invalidated++
  })
  listeners.get("auth:invalidated")()
  unsubscribe()
  assert.equal(invalidated, 1)
  assert.equal(listeners.size, 0)
})
