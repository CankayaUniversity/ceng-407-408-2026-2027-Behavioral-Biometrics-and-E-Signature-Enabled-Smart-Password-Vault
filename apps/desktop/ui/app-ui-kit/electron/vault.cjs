const { spawn } = require("node:child_process")
const { createHash, randomUUID } = require("node:crypto")
const { mkdir, lstat } = require("node:fs/promises")
const { existsSync } = require("node:fs")
const path = require("node:path")

const repository = path.resolve(__dirname, "../../../../..")
const uuid = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/
const limits = {
  title: 512,
  username: 1024,
  password: 4096,
  url: 2048,
  notes: 8192,
}
const operations = [
  "status",
  "create",
  "unlock",
  "lock",
  "list",
  "get",
  "add",
  "update",
  "delete",
]
const wire = [
  "get_vault_status",
  "create_vault",
  "unlock_vault",
  "lock_vault",
  "list_credentials",
  "get_credential",
  "add_credential",
  "update_credential",
  "delete_credential",
]
const errors = new Set([
  "INVALID_REQUEST",
  "UNSUPPORTED_VERSION",
  "UNSUPPORTED_OPERATION",
  "REQUEST_TOO_LARGE",
  "BUSY",
  "UNAUTHORIZED_SESSION",
  "VAULT_LOCKED",
  "VAULT_ALREADY_EXISTS",
  "UNLOCK_FAILED",
  "CREDENTIAL_NOT_FOUND",
  "INTEGRITY_FAILURE",
  "STORAGE_FAILURE",
  "INTERNAL_ERROR",
])
const fail = (code) => ({ ok: false, code })

function sameBinding(first, second) {
  return (
    first.binding.session_id === second.binding.session_id &&
    first.binding.user_id === second.binding.user_id &&
    first.binding.bearer_token === second.binding.bearer_token &&
    first.last_reauth_at === second.last_reauth_at
  )
}

function payloadFor(operation, data) {
  if (["status", "list", "lock"].includes(operation)) return {}
  if (!data || typeof data !== "object" || Array.isArray(data)) return null
  if (["create", "unlock"].includes(operation)) {
    const password = data.master_password
    return typeof password === "string" &&
      password &&
      Buffer.byteLength(password) <= 4096
      ? { master_password: password }
      : null
  }
  const payload = {}
  if (operation !== "add") {
    if (typeof data.record_id !== "string" || !uuid.test(data.record_id))
      return null
    payload.record_id = data.record_id
  }
  if (["add", "update"].includes(operation)) {
    for (const [key, limit] of Object.entries(limits)) {
      if (typeof data[key] !== "string" || Buffer.byteLength(data[key]) > limit)
        return null
      payload[key] = data[key]
    }
    if (!payload.title.trim()) return null
  }
  return payload
}

function record(value, detail = false) {
  if (
    !value ||
    typeof value.record_id !== "string" ||
    !uuid.test(value.record_id)
  )
    throw new Error()
  const fields = detail ? Object.keys(limits) : ["title", "username", "url"]
  const result = { record_id: value.record_id }
  for (const key of fields) {
    if (typeof value[key] !== "string") throw new Error()
    result[key] = value[key]
  }
  return result
}

function sanitize(operation, value) {
  if (operation === "status") {
    if (!["not_created", "locked", "unlocked"].includes(value?.state))
      throw new Error()
    return { state: value.state }
  }
  if (operation === "list") {
    if (!Array.isArray(value)) throw new Error()
    return value.map((item) => record(item))
  }
  if (operation === "get") return record(value, true)
  // Creation and add IDs are not needed by the renderer.
  return null
}

class VaultBridge {
  constructor(
    directory,
    enrollment,
    onInvalidated,
    isLocallyRestricted = () => false
  ) {
    this.directory = directory
    this.enrollment = enrollment
    this.onInvalidated = onInvalidated
    this.isLocallyRestricted = isLocallyRestricted
    this.locallyRestricted = false
    this.generation = 0
    this.child = null
    this.boundSession = null
    this.pending = null
    this.busy = false
    this.retiring = Promise.resolve()
  }

  enforceLocalPolicy() {
    let restricted
    try {
      restricted = this.isLocallyRestricted()
    } catch {
      restricted = true
    }
    if (restricted && !this.locallyRestricted && (this.child || this.busy))
      void this.retire()
    this.locallyRestricted = restricted
    return !restricted
  }

  retire(code = "VAULT_LOCKED") {
    this.generation++
    const child = this.child
    this.child = null
    this.boundSession = null
    this.pending?.finish(fail(code))
    if (child) {
      this.retiring = new Promise((resolve) => {
        const timer = setTimeout(() => child.kill(), 1500)
        child.once("close", () => {
          clearTimeout(timer)
          resolve()
        })
        child.stdin.end(
          JSON.stringify({
            version: 1,
            id: randomUUID(),
            operation: "shutdown",
            payload: {},
          }) + "\n"
        )
      })
    }
    try {
      this.onInvalidated(code)
    } catch {
      // A disconnected renderer cannot prevent worker retirement.
    }
    return this.retiring
  }

  spawn(file) {
    const local = path.join(
      repository,
      ".venv",
      process.platform === "win32" ? "Scripts/python.exe" : "bin/python"
    )
    const python =
      process.env.HEISENBERG_PYTHON ||
      (existsSync(local)
        ? local
        : process.platform === "win32"
          ? "python"
          : "python3")
    const child = spawn(
      python,
      [
        "-u",
        "-m",
        "apps.desktop.services.vault_worker",
        file,
        `http://127.0.0.1:${Number(process.env.HEISENBERG_LOCAL_BACKEND_PORT || 8000)}`,
      ],
      {
        cwd: repository,
        stdio: ["pipe", "pipe", "ignore"],
        windowsHide: true,
      }
    )
    this.child = child
    let buffer = ""
    child.stdout.setEncoding("ascii")
    child.stdout.on("data", (chunk) => {
      if (child !== this.child) return
      buffer += chunk
      if (buffer.length > 8 * 1024 * 1024) {
        void this.retire("BRIDGE_ERROR")
        return
      }
      try {
        let newline
        while (child === this.child && (newline = buffer.indexOf("\n")) >= 0) {
          const reply = JSON.parse(buffer.slice(0, newline))
          buffer = buffer.slice(newline + 1)
          if (reply.version !== 1) throw new Error()
          if (
            reply.event === "session_invalidated" &&
            Object.keys(reply).length === 2
          ) {
            void this.retire("UNAUTHORIZED_SESSION")
            return
          }
          const pending = this.pending
          if (
            !pending ||
            reply.id !== pending.id ||
            typeof reply.ok !== "boolean"
          )
            throw new Error()
          if (reply.ok)
            pending.finish({
              ok: true,
              result: sanitize(pending.operation, reply.result),
            })
          else {
            const code = reply.error?.code
            if (!errors.has(code)) throw new Error()
            pending.finish(fail(code))
          }
        }
      } catch {
        void this.retire("BRIDGE_ERROR")
      }
    })
    const failed = () => {
      if (this.child === child) void this.retire("BRIDGE_ERROR")
    }
    child.on("error", failed)
    child.stdin.on("error", failed)
    child.stdout.on("error", failed)
    child.stdout.on("end", failed)
    child.on("close", () => {
      if (this.child !== child) return
      this.child = null
      void this.retire("BRIDGE_ERROR")
    })
  }

  exchange(frame, id, operation) {
    return new Promise((resolve) => {
      const timer = setTimeout(() => {
        void this.retire("BRIDGE_TIMEOUT")
      }, 25000)
      this.pending = {
        id,
        operation,
        finish: (result) => {
          clearTimeout(timer)
          this.pending = null
          resolve(result)
        },
      }
      this.child.stdin.write(JSON.stringify(frame) + "\n")
    })
  }

  async call(operation, data) {
    if (!operations.includes(operation)) return fail("INVALID_REQUEST")
    const payload = payloadFor(operation, data)
    if (!payload) return fail("INVALID_REQUEST")
    if (operation === "lock") {
      await this.retire()
      return { ok: true, result: null }
    }
    if (!this.enforceLocalPolicy()) return fail("VAULT_LOCKED")
    if (this.busy) return fail("BUSY")
    const generation = this.generation
    this.busy = true
    try {
      await this.retiring
      if (!this.enforceLocalPolicy() || generation !== this.generation)
        return fail("VAULT_LOCKED")
      const session = await this.enrollment.call("vault_binding")
      if (!this.enforceLocalPolicy() || generation !== this.generation)
        return fail("VAULT_LOCKED")
      if (session.error === "BUSY") return fail("BUSY")
      if (
        !session.binding ||
        (this.child && !sameBinding(this.boundSession, session))
      ) {
        void this.retire("UNAUTHORIZED_SESSION")
        return fail("UNAUTHORIZED_SESSION")
      }
      if (!this.child) {
        const { binding } = session
        await mkdir(this.directory, { recursive: true, mode: 0o700 })
        const directory = await lstat(this.directory)
        if (
          !directory.isDirectory() ||
          (process.platform !== "win32" &&
            (directory.uid !== process.getuid() || directory.mode & 0o077))
        )
          return fail("STORAGE_FAILURE")
        if (!this.enforceLocalPolicy() || generation !== this.generation)
          return fail("VAULT_LOCKED")
        const file =
          createHash("sha256").update(binding.user_id).digest("hex") + ".json"
        this.spawn(path.join(this.directory, file))
        const bound = await this.exchange(binding, null, "bootstrap")
        if (!bound.ok || generation !== this.generation) {
          if (generation === this.generation) void this.retire(bound.code)
          return fail(bound.code || "VAULT_LOCKED")
        }
        this.boundSession = session
      }
      if (!this.enforceLocalPolicy()) return fail("VAULT_LOCKED")
      const id = randomUUID()
      const result = await this.exchange(
        {
          version: 1,
          id,
          operation: wire[operations.indexOf(operation)],
          payload,
        },
        id,
        operation
      )
      if (!this.enforceLocalPolicy() || generation !== this.generation)
        return result.ok ? fail("VAULT_LOCKED") : result
      if (result.ok) {
        const current = await this.enrollment.call("vault_binding")
        if (!this.enforceLocalPolicy() || generation !== this.generation)
          return fail("VAULT_LOCKED")
        if (current.error === "BUSY") {
          void this.retire()
          return fail("BUSY")
        }
        if (!current.binding || !sameBinding(session, current)) {
          void this.retire("UNAUTHORIZED_SESSION")
          return fail("UNAUTHORIZED_SESSION")
        }
      }
      if (
        !result.ok &&
        [
          "UNAUTHORIZED_SESSION",
          "INTEGRITY_FAILURE",
          "STORAGE_FAILURE",
          "INTERNAL_ERROR",
        ].includes(result.code)
      )
        void this.retire(result.code)
      return result
    } catch {
      if (generation === this.generation) void this.retire("BRIDGE_ERROR")
      return fail("BRIDGE_ERROR")
    } finally {
      this.busy = false
    }
  }
}
module.exports = { VaultBridge, operations }
