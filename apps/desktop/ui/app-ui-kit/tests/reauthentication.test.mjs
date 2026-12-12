import assert from "node:assert/strict"
import { test } from "node:test"
import { ReauthenticationAttempt } from "../apps/web/src/auth/reauthentication.ts"
import { SessionController } from "../apps/web/src/auth/session-controller.ts"

const deferred = () => Promise.withResolvers()
const sessionReply = (state, expires_at = null) => ({
  schema_version: 1,
  state,
  authenticated: state === "TRUSTED",
  reason: "FIXTURE",
  expires_at,
  device_ready: true,
  mode: "simulator",
})
const future = () => new Date(Date.now() + 60_000).toISOString()
const challenge = (id) => ({ attemptId: id, expiresAt: Date.now() + 60_000 })

function fixture(begin, verify, finish) {
  let status = async () => sessionReply("REAUTH_REQUIRED", future())
  const session = new SessionController({
    status: () => status(),
    logout: async () => sessionReply("SIGNED_OUT"),
  })
  const context = () => session.reauthenticationContext()
  const attempt = new ReauthenticationAttempt(
    { begin, verify, finish },
    context,
    session.confirmReauthentication
  )
  let previous = context()
  session.subscribe(() => {
    attempt.sessionChanged(previous, session.trusted())
    previous = context()
  })
  return {
    attempt,
    session,
    setStatus: (next) => {
      status = next
    },
  }
}

test("a duplicate start or verify is ignored and retry uses a new attempt", async () => {
  const response = deferred()
  let starts = 0
  const seen = []
  const { attempt, session } = fixture(
    async () => challenge("attempt-" + ++starts),
    async (id) => {
      seen.push(id)
      return response.promise
    }
  )
  await session.refresh()
  const start = attempt.start()
  assert.equal(attempt.getSnapshot(), "requesting")
  await attempt.start()
  await start
  assert.equal(attempt.getSnapshot(), "waiting")
  const verify = attempt.verify()
  assert.equal(attempt.getSnapshot(), "verifying")
  await attempt.verify()
  response.resolve("failed")
  await verify
  assert.deepEqual(seen, ["attempt-1"])
  assert.equal(attempt.getSnapshot(), "failed")
  await attempt.start()
  assert.equal(starts, 2)
  attempt.cancel()
})

test("verified attempt requires independent, current authorization", async () => {
  const { attempt, session, setStatus } = fixture(
    async () => challenge("fresh"),
    async () => "verified"
  )
  await session.refresh()
  await attempt.start()
  await attempt.verify()
  assert.equal(attempt.getSnapshot(), "failed")
  assert.equal(session.trusted(), false)
  setStatus(async () => sessionReply("TRUSTED", future()))
  assert.equal(
    await session.refresh(),
    false,
    "polling alone must not restore access"
  )
  await attempt.start()
  await attempt.verify()
  assert.equal(attempt.getSnapshot(), "confirmed")
  assert.equal(session.trusted(), true)
})

for (const transition of [
  "cancel",
  "retry",
  "logout",
  "expiry",
  "disconnect",
]) {
  test("late success is discarded after " + transition, async () => {
    const proof = deferred()
    let signal
    let starts = 0
    const { attempt, session, setStatus } = fixture(
      async () => challenge("attempt-" + ++starts),
      async (_, value) => {
        signal = value
        return proof.promise
      }
    )
    await session.refresh()
    await attempt.start()
    const old = attempt.verify()
    if (transition === "logout") await session.run("logout")
    else if (transition === "expiry") {
      setStatus(async () => sessionReply("EXPIRED"))
      await session.refresh()
    } else if (transition === "disconnect") {
      session.invalidate()
    } else {
      attempt.cancel()
      if (transition === "retry") await attempt.start()
    }
    assert.equal(signal.aborted, true)
    setStatus(async () => sessionReply("TRUSTED", future()))
    proof.resolve("verified")
    await old
    assert.equal(session.trusted(), false)
    assert.equal(
      attempt.getSnapshot(),
      transition === "retry" ? "waiting" : "cancelled"
    )
    attempt.cancel()
  })
}

test("cancellation also discards pending backend status confirmation", async () => {
  const reply = deferred()
  const requested = deferred()
  const { attempt, session, setStatus } = fixture(
    async () => challenge("fresh"),
    async () => "verified"
  )
  await session.refresh()
  setStatus(() => {
    requested.resolve()
    return reply.promise
  })
  await attempt.start()
  const verification = attempt.verify()
  await requested.promise
  attempt.cancel()
  reply.resolve(sessionReply("TRUSTED", future()))
  await verification
  assert.equal(session.trusted(), false)
  assert.equal(attempt.getSnapshot(), "cancelled")
})

test("timeout, expired challenge, and unavailable service allow a fresh retry", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] })
  const request = deferred()
  let calls = 0
  const { attempt, session } = fixture(
    async () => {
      calls++
      if (calls === 1) return request.promise
      if (calls === 2)
        return { attemptId: "expired", expiresAt: Date.now() - 1 }
      if (calls === 3) throw new Error("private backend diagnostic")
      return challenge("fresh")
    },
    async () => "verified"
  )
  await session.refresh()
  const pending = attempt.start()
  t.mock.timers.tick(15_000)
  assert.equal(attempt.getSnapshot(), "timeout")
  request.resolve(challenge("late"))
  await pending
  assert.equal(attempt.getSnapshot(), "timeout")
  await attempt.start()
  assert.equal(attempt.getSnapshot(), "expired")
  await attempt.start()
  assert.equal(attempt.getSnapshot(), "unavailable")
  await attempt.start()
  assert.equal(attempt.getSnapshot(), "waiting")
  attempt.cancel()
})

test("an expired trusted reply is never published and polling cannot restore access", async () => {
  const { attempt, session, setStatus } = fixture(
    async () => challenge("fresh"),
    async () => "verified"
  )
  const seen = []
  session.subscribe(() => seen.push(session.getSnapshot().state))
  await session.refresh()
  setStatus(async () => sessionReply("TRUSTED", new Date(0).toISOString()))
  await attempt.start()
  await attempt.verify()
  assert.equal(session.getSnapshot().state, "EXPIRED")
  assert.equal(seen.includes("TRUSTED"), false)
  setStatus(async () => sessionReply("TRUSTED", future()))
  assert.equal(await session.refresh(), false)
})

test("challenge expiry disarms a pending verification before its reply", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] })
  const proof = deferred()
  const { attempt, session, setStatus } = fixture(
    async () => ({ attemptId: "expiring", expiresAt: Date.now() + 1000 }),
    async () => proof.promise
  )
  await session.refresh()
  await attempt.start()
  const verifying = attempt.verify()
  t.mock.timers.tick(1000)
  assert.equal(attempt.getSnapshot(), "expired")
  setStatus(async () => sessionReply("TRUSTED", future()))
  proof.resolve("verified")
  await verifying
  assert.equal(session.trusted(), false)
})

test("BE-12 entering REAUTH_REQUIRED keeps the pending challenge on the same attempt", async () => {
  const pendingChallenge = deferred()
  const { attempt, session, setStatus } = fixture(
    () => pendingChallenge.promise,
    async () => "failed"
  )
  setStatus(async () => sessionReply("SUSPICIOUS", future()))
  await session.refresh()
  const start = attempt.start()
  setStatus(async () => sessionReply("REAUTH_REQUIRED", future()))
  await session.refresh()
  assert.equal(attempt.getSnapshot(), "requesting")
  pendingChallenge.resolve(challenge("backend-challenge"))
  await start
  assert.equal(attempt.getSnapshot(), "waiting")
  await attempt.verify()
  assert.equal(attempt.getSnapshot(), "failed")
  assert.equal(session.trusted(), false)
})

test("a backend LOCKED session is outside BE-12 challenge eligibility", async () => {
  const { attempt, session, setStatus } = fixture(
    () => assert.fail("LOCKED must not issue a challenge"),
    () => assert.fail("LOCKED must not submit proof")
  )
  setStatus(async () => sessionReply("LOCKED", future()))
  await session.refresh()
  await attempt.start()
  assert.equal(attempt.getSnapshot(), "ready")
  assert.equal(session.trusted(), false)
})

test("the backend attempt limit remains visible and stops further local retries", async () => {
  let starts = 0
  const { attempt, session } = fixture(
    async () => {
      starts++
      return { result: "limit_reached" }
    },
    async () => assert.fail("No proof can be submitted without a challenge")
  )
  await session.refresh()
  await attempt.start()
  assert.equal(attempt.getSnapshot(), "limit_reached")
  assert.equal(session.trusted(), false)
  await attempt.start()
  assert.equal(starts, 1)
})

test("a failed native acknowledgement never publishes restored authorization", async () => {
  const checked = deferred()
  const native = deferred()
  const { attempt, session, setStatus } = fixture(
    async () => challenge("fresh"),
    async () => "verified",
    () => {
      checked.resolve()
      return native.promise
    }
  )
  await session.refresh()
  await attempt.start()
  setStatus(async () => sessionReply("TRUSTED", future()))
  const pending = attempt.verify()
  await checked.promise
  assert.equal(session.trusted(), false)
  native.resolve(false)
  await pending
  assert.equal(attempt.getSnapshot(), "failed")
  assert.equal(await session.refresh(), false)
})

test("the native unavailable outcome is shown as a service error", async () => {
  const { attempt, session } = fixture(
    async () => ({ result: "unavailable" }),
    async () => assert.fail("No proof should be submitted")
  )
  await session.refresh()
  await attempt.start()
  assert.equal(attempt.getSnapshot(), "unavailable")
  assert.equal(session.trusted(), false)
})
