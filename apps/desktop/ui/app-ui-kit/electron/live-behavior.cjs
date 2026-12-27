// Native gate: renderer requests cannot choose the claimed user or session.
class LiveBehaviorBridge {
  constructor(enrollment) {
    this.enrollment = enrollment
    this.generation = 0
    this.active = false
    this.authenticated = false
    this.state = "SIGNED_OUT"
    this.onSessionLost = () => {}
    this.pending = 0
    this.tail = Promise.resolve()
  }
  stop() {
    this.generation++
    this.active = false
  }
  call(command, data) {
    if (
      ![
        "auth-begin",
        "auth-complete",
        "auth-status",
        "auth-logout",
        "auth-reauth_begin",
        "auth-reauth_verify",
        "auth-reauth_cancel",
        "auth-step_up",
        "auth-confirm_fill",
        "login",
        "status",
        "start",
        "samples",
        "pause",
        "finish",
        "logout",
        "delete",
      ].includes(command)
    ) {
      return Promise.resolve({ status: "invalid_command" })
    }
    if (command === "samples" && !this.active)
      return Promise.resolve({ status: "paused", capture_active: false })
    if (["samples", "status", "auth-status"].includes(command) && this.pending)
      return Promise.resolve({ status: "busy" })
    // Confirming one fill leaves the session and the typing check as they are.
    if (!["samples", "status", "auth-status", "auth-confirm_fill"].includes(command)) this.stop()
    const terminal = ["auth-logout", "logout", "auth-reauth_cancel"].includes(command)
    const generation = this.generation
    this.pending++
    const task = this.tail
      .then(async () => {
        if (generation !== this.generation && !terminal)
          return { status: "cancelled", capture_active: false }
        const result = await this.enrollment.call(
          command.startsWith("auth-")
            ? command.replace("auth-", "auth_")
            : `live_${command}`,
          data
        )
        if (generation !== this.generation && !terminal)
          return { status: "cancelled", capture_active: false }
        if (result.error) {
          this.active = false
          if (command.startsWith("auth-") && result.error !== "BUSY") {
            return {
              schema_version: 1,
              state: "SIGNED_OUT",
              authenticated: false,
              reason: [
                "DEVICE_IDENTITY_UNREADABLE",
                "DEVICE_IDENTITY_SAVE_FAILED",
                "DEVICE_STORAGE_UNAVAILABLE",
                "BRIDGE_UNAVAILABLE",
              ].includes(result.error) ? result.error : "RE_ENROLLMENT_REQUIRED",
              device_ready: false,
              expires_at: null,
              mode: "simulator",
            }
          }
          return {
            status: result.error === "BUSY" ? "busy" : "re_enrollment_required",
            capture_active: false,
          }
        }
        if (generation === this.generation) {
          if (typeof result.authenticated === "boolean") {
            const lost = this.authenticated && !result.authenticated
            this.authenticated = result.authenticated
            if (typeof result.state === "string") this.state = result.state
            if (lost && !command.startsWith("auth-")) this.onSessionLost()
          }
          if ("capture_active" in result)
            this.active = result.capture_active === true
          if (result.authenticated === false) this.active = false
        }
        return result
      })
      .catch(() => {
        this.active = false
        return { status: "bridge_error", capture_active: false }
      })
      .finally(() => {
        this.pending--
      })
    this.tail = task
    return task
  }
}
module.exports = { LiveBehaviorBridge }
