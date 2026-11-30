// Native gate: renderer requests cannot choose the claimed user or session.
class LiveBehaviorBridge {
  constructor(enrollment) {
    this.enrollment = enrollment
    this.generation = 0
    this.active = false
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
    if (["samples", "status"].includes(command) && this.pending)
      return Promise.resolve({ status: "busy" })
    if (!["samples", "status"].includes(command)) this.stop()
    const generation = this.generation
    this.pending++
    const task = this.tail
      .then(async () => {
        if (generation !== this.generation)
          return { status: "cancelled", capture_active: false }
        const result = await this.enrollment.call(`live_${command}`, data)
        if (generation !== this.generation)
          return { status: "cancelled", capture_active: false }
        if (result.error) {
          this.active = false
          return {
            status: result.error === "BUSY" ? "busy" : "re_enrollment_required",
            capture_active: false,
          }
        }
        this.active = result.capture_active === true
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
