export type SessionState =
  | "SIGNED_OUT"
  | "AUTH_PENDING"
  | "TRUSTED"
  | "FAILED"
  | "EXPIRED"
  | "REVOKED"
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
  "REAUTH_REQUIRED",
  "UNAVAILABLE",
]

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
  invalidate = () => {
    this.generation++
    this.publish(signedOut("SESSION_INVALIDATED"))
  }
  expireLocally() {
    if (
      ["TRUSTED", "AUTH_PENDING"].includes(this.state.state) &&
      this.state.expires_at &&
      Date.parse(this.state.expires_at) <= Date.now()
    ) {
      this.generation++
      this.publish({ ...signedOut("SESSION_EXPIRED"), state: "EXPIRED" })
    }
  }
  private accept(value: unknown) {
    this.publish({ ...parse(value), busy: false, phase: "idle" })
    this.expireLocally()
  }
  async refresh(): Promise<boolean> {
    this.expireLocally()
    if (!this.api || this.polling || this.state.busy) return false
    const generation = this.generation
    this.polling = true
    try {
      const result = await this.api.status()
      if (generation !== this.generation) return false
      if ((result as { status?: string })?.status === "busy") return false
      this.accept(result)
      return this.trusted()
    } catch {
      if (generation === this.generation)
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
      this.accept(result)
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
