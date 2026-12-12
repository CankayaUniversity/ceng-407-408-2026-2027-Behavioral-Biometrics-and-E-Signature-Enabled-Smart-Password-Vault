/** UI adapter for the trusted host. IDs are opaque attempt handles. */
type ChallengeReply =
  | { attemptId: string; expiresAt: number; threeFinger?: boolean }
  | { result: "failed" | "unavailable" }

export interface ReauthenticationAPI {
  begin(signal: AbortSignal): Promise<ChallengeReply>
  verify(
    attemptId: string,
    signal: AbortSignal,
    scans?: string[]
  ): Promise<"verified" | "failed" | "expired" | "unavailable">
  finish?(attemptId: string, signal: AbortSignal): Promise<boolean>
}

interface DesktopReauthentication {
  begin(flowId: string): Promise<ChallengeReply>
  verify(flowId: string, attemptId: string, scans?: string[]): Promise<{
    result: "verified" | "failed" | "expired" | "unavailable"
  }>
  cancel(flowId: string): Promise<unknown>
  finish(flowId: string, attemptId: string): Promise<{ result: string }>
}

declare global {
  interface Window {
    desktopReauth?: DesktopReauthentication
  }
}

export function desktopReauthenticationAPI(
  host: DesktopReauthentication | undefined
): ReauthenticationAPI | undefined {
  if (!host) return undefined
  const flows = new WeakMap<AbortSignal, string>()
  return {
    begin(signal) {
      const flow = crypto.randomUUID().replaceAll("-", "")
      flows.set(signal, flow)
      signal.addEventListener(
        "abort",
        () => {
          void host.cancel(flow).catch(() => {})
        },
        { once: true }
      )
      return host.begin(flow)
    },
    async verify(attemptId, signal, scans) {
      const flow = flows.get(signal)
      if (!flow || signal.aborted) return "failed"
      return (await host.verify(flow, attemptId, scans)).result
    },
    async finish(attemptId, signal) {
      const flow = flows.get(signal)
      if (!flow || signal.aborted) return false
      return (await host.finish(flow, attemptId)).result === "finished"
    },
  }
}

export type AttemptPhase =
  | "ready"
  | "requesting"
  | "waiting"
  | "verifying"
  | "confirmed"
  | "failed"
  | "expired"
  | "timeout"
  | "cancelled"
  | "unavailable"

const REQUEST_TIMEOUT_MS = 15_000

export class ReauthenticationAttempt {
  private phase: AttemptPhase = "ready"
  private active: AbortController | undefined
  private challenge: { attemptId: string; expiresAt: number; threeFinger?: boolean } | undefined
  private timer: ReturnType<typeof setTimeout> | undefined
  private deadline = 0
  private confirming: AbortController | undefined
  private listeners = new Set<() => void>()
  private api: ReauthenticationAPI | undefined
  private context: () => string | null
  private confirm: (
    current: () => boolean,
    finish?: () => Promise<boolean>
  ) => Promise<boolean>

  constructor(
    api: ReauthenticationAPI | undefined,
    context: () => string | null,
    confirm: (
      current: () => boolean,
      finish?: () => Promise<boolean>
    ) => Promise<boolean>
  ) {
    this.api = api
    this.context = context
    this.confirm = confirm
  }

  getSnapshot = () => this.phase
  subscribe = (listener: () => void) => {
    this.listeners.add(listener)
    return () => {
      this.listeners.delete(listener)
    }
  }

  private publish(phase: AttemptPhase) {
    this.phase = phase
    for (const listener of this.listeners) listener()
  }

  private finish(phase: AttemptPhase) {
    clearTimeout(this.timer)
    const attempt = this.active
    this.active = undefined
    this.challenge = undefined
    if (phase !== "confirmed") attempt?.abort()
    this.publish(phase)
  }

  private arm(deadline: number, phase: "timeout" | "expired") {
    clearTimeout(this.timer)
    this.deadline = deadline
    this.timer = setTimeout(
      () => this.finish(phase),
      Math.max(0, deadline - Date.now())
    )
  }

  cancel = () => {
    if (this.active) this.finish("cancelled")
  }

  sessionChanged = (previous: string | null, trusted: boolean) => {
    if (!this.active || (trusted && this.confirming === this.active)) return
    if (previous !== this.context() || previous === null) {
      this.cancel()
    }
  }

  async start() {
    const context = this.context()
    if (!this.api || this.active || !context) return
    const attempt = new AbortController()
    this.active = attempt
    this.arm(Date.now() + REQUEST_TIMEOUT_MS, "timeout")
    this.publish("requesting")
    try {
      const challenge = await this.api.begin(attempt.signal)
      if (this.active !== attempt) return
      if (context !== this.context()) return this.finish("cancelled")
      if (Date.now() >= this.deadline) return this.finish("timeout")
      if (challenge && "result" in challenge)
        return this.finish(
          challenge.result === "unavailable" ? "unavailable" : "failed"
        )
      if (
        typeof challenge?.attemptId !== "string" ||
        !/^[A-Za-z0-9_-]{1,128}$/.test(challenge.attemptId) ||
        !Number.isFinite(challenge.expiresAt)
      )
        return this.finish("failed")
      if (challenge.expiresAt <= Date.now()) return this.finish("expired")
      this.challenge = challenge
      this.arm(challenge.expiresAt, "expired")
      this.publish("waiting")
    } catch {
      if (this.active === attempt) this.finish("unavailable")
    }
  }

  get threeFinger() { return this.challenge?.threeFinger === true }

  async verify(scans?: string[]) {
    const attempt = this.active
    const challenge = this.challenge
    const context = this.context()
    if (
      !this.api ||
      !attempt ||
      !challenge ||
      !context ||
      this.phase !== "waiting"
    )
      return
    const verifyDeadline = Date.now() + REQUEST_TIMEOUT_MS
    const limit = Math.min(verifyDeadline, challenge.expiresAt)
    const end = () => (limit === challenge.expiresAt ? "expired" : "timeout")
    const current = () =>
      this.active === attempt &&
      context === this.context() &&
      Date.now() < limit
    this.arm(limit, end())
    this.publish("verifying")
    try {
      const result = await this.api.verify(challenge.attemptId, attempt.signal, scans)
      if (this.active !== attempt) return
      if (Date.now() >= limit) return this.finish(end())
      if (!current()) return this.finish("cancelled")
      if (result !== "verified") {
        return this.finish(
          result === "expired" || result === "unavailable" ? result : "failed"
        )
      }
      this.confirming = attempt
      const finish = this.api.finish
      const confirmed = await this.confirm(
        current,
        finish ? () => finish(challenge.attemptId, attempt.signal) : undefined
      )
      if (this.active === attempt) {
        this.finish(
          confirmed ? "confirmed" : Date.now() >= limit ? end() : "failed"
        )
      }
    } catch {
      if (this.active === attempt) this.finish("unavailable")
    } finally {
      if (this.confirming === attempt) this.confirming = undefined
    }
  }
}
