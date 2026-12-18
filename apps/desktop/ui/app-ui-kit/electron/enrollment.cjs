const { spawn } = require("node:child_process")
const { createInterface } = require("node:readline")
const path = require("node:path")
const fs = require("node:fs")

const repository = path.resolve(__dirname, "../../../../..")

class EnrollmentBridge {
  constructor(profileDirectory = null, identityStore = null) {
    this.profileDirectory = profileDirectory
    this.identityStore = identityStore
    this.identityTask = null
    this.generation = 0
    this.unpersisted = false
    this.child = null
    this.pending = null
    this.onStopped = () => {}
  }

  start() {
    const local = path.join(
      repository,
      ".venv",
      process.platform === "win32" ? "Scripts/python.exe" : "bin/python"
    )
    const python =
      process.env.HEISENBERG_PYTHON ||
      (fs.existsSync(local)
        ? local
        : process.platform === "win32"
          ? "python"
          : "python3")
    const child = spawn(
      python,
      ["-u", "-m", "apps.desktop.services.enrollment_worker", ...(this.profileDirectory ? [this.profileDirectory] : [])],
      {
        cwd: repository,
        stdio: ["pipe", "pipe", "ignore"],
        windowsHide: true,
      }
    )
    this.child = child
    const lines = createInterface({ input: child.stdout })
    lines.on("line", (line) => {
      if (this.child !== child || !this.pending) return
      try {
        const result = JSON.parse(line)
        this.pending.resolve(result)
      } catch {
        this.pending.resolve({ error: "OUTCOME_UNKNOWN", retryable: false })
        this.stop()
      }
    })
    const failed = () => {
      if (this.child !== child) return
      this.stop("BRIDGE_UNAVAILABLE")
    }
    child.on("error", failed)
    child.on("exit", failed)
    child.stdin.on("error", failed)
  }


  async call(command, data) {
    if (!this.identityStore) return this.request(command, data)
    if (this.pending || this.identityTask)
      return { error: "BUSY", retryable: false }

    if (this.unpersisted && command !== "complete")
      return { error: "DEVICE_IDENTITY_SAVE_FAILED", retryable: true }

    // Status must not start a worker, decrypt a key or imply authorization.
    if (command === "auth_status" && !this.child) {
      try {
        const saved = await this.identityStore.exists()
        return {
          schema_version: 1,
          state: "SIGNED_OUT",
          authenticated: false,
          reason: saved ? "DEVICE_SAVED" : "RE_ENROLLMENT_REQUIRED",
          device_ready: false,
          expires_at: null,
          mode: "simulator",
        }
      } catch {
        return { error: "DEVICE_IDENTITY_UNREADABLE", retryable: false }
      }
    }

    const restore = !this.child && ["auth_begin", "live_login"].includes(command)
    if (!restore && !["register", "complete"].includes(command))
      return this.request(command, data)

    const generation = this.generation
    const isCurrent = () => generation === this.generation
    const task = this.withIdentity(command, data, restore, isCurrent)
    this.identityTask = task
    try {
      return await task
    } finally {
      if (this.identityTask === task) this.identityTask = null
    }
  }

  async withIdentity(command, data, restore, isCurrent) {
    const fail = (error, retryable = false) => ({ error, retryable })
    const store = this.identityStore
    if (command === "complete") {
      const result = await this.request(command, data)
      if (result.error || !isCurrent()) return result
      this.unpersisted = true
      try {
        const { identity } = await this.request("export_device_identity")
        if (!identity || !await store.save(identity, isCurrent))
          throw new Error("Incomplete device identity save")
      } catch {
        return isCurrent()
          ? { ...result, ...fail("DEVICE_IDENTITY_SAVE_FAILED", true) }
          : fail("CANCELLED")
      }
      if (!isCurrent()) return fail("CANCELLED")
      this.unpersisted = false
      return result
    }

    let exists
    try {
      exists = await store.exists()
    } catch {
      return fail("DEVICE_IDENTITY_UNREADABLE")
    }
    if (!isCurrent()) return fail("CANCELLED")
    if (restore && !exists) return fail("RE_ENROLLMENT_REQUIRED")
    if (!restore && exists) return fail("DEVICE_ALREADY_SAVED")
    try {
      if (!await store.isAvailable()) return fail("DEVICE_STORAGE_UNAVAILABLE")
    } catch {
      return fail("DEVICE_STORAGE_UNAVAILABLE")
    }
    if (!isCurrent()) return fail("CANCELLED")
    if (restore) {
      let identity
      try {
        identity = await store.load()
      } catch {
        return fail("DEVICE_IDENTITY_UNREADABLE")
      }
      if (!isCurrent()) return fail("CANCELLED")
      this.start()
      const result = await this.request("restore_device_identity", identity)
      if (!isCurrent()) return fail("CANCELLED")
      if (result.error) {
        this.stop("CANCELLED", false)
        return fail("DEVICE_IDENTITY_UNREADABLE")
      }
    }
    return this.request(command, data)
  }

  request(command, data) {
    if (this.pending)
      return Promise.resolve({ error: "BUSY", retryable: false })

    if (command === "register") {
      if (this.child)
        return Promise.resolve({ error: "ALREADY_STARTED", retryable: false })
      this.start()
    }

    if (!this.child)
      return Promise.resolve({
        error:
          command === "sign_login_challenge"
            ? "RE_ENROLLMENT_REQUIRED"
            : "BRIDGE_UNAVAILABLE",
        retryable: false,
      })

    return new Promise((resolve) => {
      const timer = setTimeout(() => this.stop("OUTCOME_UNKNOWN"), 12000)
      this.pending = {
        resolve: (value) => {
          clearTimeout(timer)
          this.pending = null
          resolve(value)
        },
      }
      this.child.stdin.write(JSON.stringify({ command, data }) + "\n")
    })
  }


  signLoginChallenge(challenge, scanSuccess) {
    return this.call("sign_login_challenge", {
      challenge,
      scanSuccess,
    })
  }

  stop(code = "CANCELLED", notify = true) {
    const child = this.child
    this.generation++
    this.unpersisted = false
    this.child = null
    this.pending?.resolve({ error: code, retryable: false })
    if (notify) this.onStopped()
    child?.kill()
  }
}

module.exports = { EnrollmentBridge }
