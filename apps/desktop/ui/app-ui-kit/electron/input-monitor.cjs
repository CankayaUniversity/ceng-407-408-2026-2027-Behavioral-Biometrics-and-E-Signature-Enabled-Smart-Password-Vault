const { spawn } = require("node:child_process")
const { createInterface } = require("node:readline")
const path = require("node:path")
const fs = require("node:fs")

const repository = path.resolve(__dirname, "../../../../..")
const FIELDS = ["dwell_ms", "down_down_ms", "flight_ms"]

function pythonPath() {
  const local = path.join(
    repository,
    ".venv",
    process.platform === "win32" ? "Scripts/python.exe" : "bin/python"
  )
  return (
    process.env.HEISENBERG_PYTHON ||
    (fs.existsSync(local) ? local : process.platform === "win32" ? "python" : "python3")
  )
}

function validSamples(value) {
  return Array.isArray(value) && value.length > 0 && value.length <= 100 &&
    value.every(sample => sample && typeof sample === "object" &&
      Object.keys(sample).length === FIELDS.length &&
      FIELDS.every(field => field in sample &&
        (sample[field] === null || (typeof sample[field] === "number" && Number.isFinite(sample[field])))))
}

// Runs the system-wide timing capture as a child process. It only ever
// receives timing samples and activity counters, never which key was pressed.
// States: off, starting, listening, denied, unavailable.
class InputMonitorBridge {
  constructor({ spawnProcess = spawn, python = pythonPath } = {}) {
    this.spawnProcess = spawnProcess
    this.python = python
    this.child = null
    this.state = "off"
    this.lastActivityAt = null
    this.onSamples = () => {}
    this.onState = () => {}
    this.onActivity = () => {}
  }

  setState(state) {
    if (this.state === state) return
    this.state = state
    this.onState(state)
  }

  start() {
    if (this.child) return
    this.setState("starting")
    let child
    try {
      child = this.spawnProcess(
        this.python(),
        ["-u", "-m", "apps.desktop.services.input_monitor"],
        { cwd: repository, stdio: ["pipe", "pipe", "ignore"], windowsHide: true }
      )
    } catch {
      this.setState("unavailable")
      return
    }
    this.child = child
    const lines = createInterface({ input: child.stdout })
    lines.on("line", line => {
      if (this.child !== child) return
      let message
      try {
        message = JSON.parse(line)
      } catch {
        return
      }
      if (!message || typeof message !== "object") return
      if (message.type === "ready") {
        if (message.permission === "denied") this.setState("denied")
        else this.setState("listening")
      } else if (message.type === "error") {
        this.setState(message.code === "INPUT_MONITORING_DENIED" ? "denied" : "unavailable")
      } else if (message.type === "samples" && validSamples(message.samples)) {
        this.onSamples(message.samples)
      } else if (message.type === "activity" && Number.isFinite(message.idle_ms)) {
        this.lastActivityAt = Date.now() - message.idle_ms
        this.onActivity({
          keys: message.keys | 0,
          mouse: message.mouse | 0,
          idleMs: message.idle_ms,
          progress: Number.isInteger(message.progress) ? Math.min(Math.max(message.progress, 0), 100) : 0,
        })
      }
    })
    const ended = () => {
      if (this.child !== child) return
      this.child = null
      if (this.state !== "denied") this.setState("unavailable")
    }
    child.on("error", ended)
    child.on("exit", ended)
    child.stdin.on("error", () => {})
  }

  stop() {
    const child = this.child
    this.child = null
    if (child) {
      try {
        child.stdin.end()
        child.kill()
      } catch {
        // already gone
      }
    }
    this.lastActivityAt = null
    this.setState("off")
  }
}

/**
 * Whether the periodic check should start live verification now. Decide this
 * before any other call is issued in the same tick: each call raises the
 * pending count at once, and a check made after it would always see "busy".
 */
function verificationStartDue({ monitorEnabled, monitorState, authenticated, active, pending, sinceLastMs, retryMs }) {
  return monitorEnabled === true && monitorState === "listening" && authenticated === true &&
    active !== true && !pending && sinceLastMs >= retryMs
}

module.exports = { InputMonitorBridge, validSamples, verificationStartDue }
