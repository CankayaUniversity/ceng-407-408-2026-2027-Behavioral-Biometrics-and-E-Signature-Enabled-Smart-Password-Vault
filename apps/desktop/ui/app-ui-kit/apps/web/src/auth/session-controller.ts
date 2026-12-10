export type SessionState =
  | "SIGNED_OUT"
  | "AUTH_PENDING"
  | "TRUSTED"
  | "FAILED"
  | "EXPIRED"
  | "REVOKED"
  | "SUSPICIOUS"
  | "LOCKED"
  | "REAUTH_REQUIRED"
  | "UNAVAILABLE"
export type SessionReply = {
  schema_version: number
  state: SessionState
  authenticated: boolean
  reason: string
  device_ready: boolean
  expires_at: string | null
  mode: "simulator"
}
export interface AuthAPI {
  begin(): Promise<unknown>
  complete(scanSuccess: boolean): Promise<unknown>
  status(): Promise<unknown>
  logout(): Promise<unknown>
  onInvalidated?(callback: () => void): () => void
}
declare global {
  interface Window {
    desktopAuth?: AuthAPI
  }
}
export type AuthSnapshot = SessionReply & {
  busy: boolean
  phase: "idle" | "requesting" | "verifying" | "signing_out"
}
const signedOut = (reason = "NOT_SIGNED_IN"): AuthSnapshot => ({
  schema_version: 1,
  state: "SIGNED_OUT",
  authenticated: false,
  reason,
  device_ready: false,
  expires_at: null,
  mode: "simulator",
  busy: false,
  phase: "idle",
})
const states: SessionState[] = [
  "SIGNED_OUT",
  "AUTH_PENDING",
  "TRUSTED",
  "FAILED",
  "EXPIRED",
  "REVOKED",
  "SUSPICIOUS",
  "LOCKED",
  "REAUTH_REQUIRED",
  "UNAVAILABLE",
]

export function isRestricted(state: SessionState) {
  return (
    state === "SUSPICIOUS" || state === "LOCKED" || state === "REAUTH_REQUIRED"
  )
}

export function canReauthenticate(state: SessionState) {
  return state === "SUSPICIOUS" || state === "REAUTH_REQUIRED"
}

function hasExpired({ state, expires_at }: SessionReply) {
  return (
    (state === "TRUSTED" || state === "AUTH_PENDING" || isRestricted(state)) &&
    expires_at !== null &&
    Date.parse(expires_at) <= Date.now()
  )
}

function parse(value: unknown): SessionReply {
  const data = value as SessionReply
  if (
    !data ||
    data.schema_version !== 1 ||
    !states.includes(data.state) ||
    data.mode !== "simulator" ||
    typeof data.authenticated !== "boolean" ||
    data.authenticated !== (data.state === "TRUSTED") ||
    typeof data.device_ready !== "boolean" ||
    typeof data.reason !== "string" ||
    (data.expires_at !== null &&
      (typeof data.expires_at !== "string" ||
        !Number.isFinite(Date.parse(data.expires_at)))) ||
    (["TRUSTED", "AUTH_PENDING"].includes(data.state) && !data.expires_at)
  )
    throw new Error("Invalid session reply")
  return {
    schema_version: 1,
    state: data.state,
    authenticated: data.authenticated,
    reason: data.reason,
    device_ready: data.device_ready,
    expires_at: data.expires_at,
    mode: "simulator",
  }
}

export class SessionController {
  private state: AuthSnapshot
  private listeners = new Set<() => void>()
  private generation = 0
  private polling = false
  private recoveryRequired = false
  private api: AuthAPI | undefined
  constructor(api: AuthAPI | undefined) {
    this.api = api
    this.state = api
      ? signedOut()
      : { ...signedOut("BRIDGE_UNAVAILABLE"), state: "UNAVAILABLE" }
  }
  getSnapshot = () => this.state
  subscribe = (listener: () => void) => {
    this.listeners.add(listener)
    return () => {
      this.listeners.delete(listener)
    }
  }
  private publish(state: AuthSnapshot) {
    this.state = state
    this.listeners.forEach((listener) => listener())
  }
  trusted() {
    return (
      this.state.state === "TRUSTED" &&
      this.state.authenticated &&
      !!this.state.expires_at &&
      Date.parse(this.state.expires_at) > Date.now()
    )
  }
  reauthenticationContext() {
    return canReauthenticate(this.state.state) &&
      this.state.device_ready &&
      !this.state.busy &&
      (!this.state.expires_at || Date.parse(this.state.expires_at) > Date.now())
      ? String(this.generation)
      : null
  }
  invalidate = () => {
    if (this.trusted()) this.recoveryRequired = true
    this.generation++
    this.publish(signedOut("SESSION_INVALIDATED"))
  }
  expireLocally() {
    if (hasExpired(this.state)) {
      this.generation++
      this.publish({ ...signedOut("SESSION_EXPIRED"), state: "EXPIRED" })
    }
  }
  private accept(reply: SessionReply) {
    if (isRestricted(reply.state)) this.recoveryRequired = true
    if (hasExpired(reply)) {
      this.generation++
      this.publish({ ...signedOut("SESSION_EXPIRED"), state: "EXPIRED" })
      return
    }
    this.publish({ ...reply, busy: false, phase: "idle" })
  }
  refresh = () => this.checkStatus()

  confirmReauthentication = async (
    current: () => boolean,
    finish?: () => Promise<boolean>
  ) => {
    while (this.polling && current())
      await new Promise((resolve) => setTimeout(resolve, 25))
    return this.reauthenticationContext() && current()
      ? this.checkStatus(current, finish)
      : false
  }

  private async checkStatus(
    current?: () => boolean,
    finish?: () => Promise<boolean>
  ): Promise<boolean> {
    this.expireLocally()
    if (!this.api || this.polling || this.state.busy) return false
    const generation = this.generation
    this.polling = true
    try {
      const result = await this.api.status()
      if (generation !== this.generation || (current && !current()))
        return false
      if ((result as { status?: string })?.status === "busy") return false
      const reply = parse(result)
      if (reply.state === "TRUSTED" && this.recoveryRequired) {
        if (!current) return false
        if (!hasExpired(reply) && finish) {
          if (!(await finish()) || generation !== this.generation || !current())
            return false
        }
        if (!hasExpired(reply)) this.recoveryRequired = false
      }
      this.accept(reply)
      return this.trusted()
    } catch {
      if (generation === this.generation && (!current || current()))
        this.publish({
          ...signedOut("BRIDGE_UNAVAILABLE"),
          state: "UNAVAILABLE",
        })
      return false
    } finally {
      this.polling = false
    }
  }
  async run(command: "begin" | "complete" | "logout", scanSuccess = true) {
    if (this.state.busy && command !== "logout") return false
    const generation = ++this.generation
    const pending =
      command === "complete" && this.state.state === "AUTH_PENDING"
    this.publish({
      ...(pending ? this.state : signedOut()),
      busy: true,
      phase:
        command === "begin"
          ? "requesting"
          : command === "complete"
            ? "verifying"
            : "signing_out",
    })
    if (!this.api) {
      this.publish({ ...signedOut("BRIDGE_UNAVAILABLE"), state: "UNAVAILABLE" })
      return false
    }
    try {
      const result =
        command === "begin"
          ? await this.api.begin()
          : command === "complete"
            ? await this.api.complete(scanSuccess)
            : await this.api.logout()
      if (generation !== this.generation) return false
      const reply = parse(result)
      if (reply.state === "TRUSTED") {
        if (command !== "complete") throw new Error("Unexpected session reply")
        if (!hasExpired(reply)) this.recoveryRequired = false
      }
      this.accept(reply)
      return this.trusted()
    } catch {
      if (generation === this.generation)
        this.publish({
          ...signedOut("BRIDGE_UNAVAILABLE"),
          state: "UNAVAILABLE",
        })
      return false
    }
  }
}
