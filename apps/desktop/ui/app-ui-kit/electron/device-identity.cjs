const { randomUUID } = require("node:crypto")
const fs = require("node:fs/promises")
const path = require("node:path")

class DeviceIdentityStore {
  constructor(directory, safeStorage) {
    this.filename = path.join(directory, "simulator-device.v1.enc")
    this.safeStorage = safeStorage
  }

  async exists() {
    try {
      await fs.lstat(this.filename)
      return true
    } catch (error) {
      if (error.code === "ENOENT") return false
      throw error
    }
  }

  isAvailable() {
    return this.safeStorage.isAsyncEncryptionAvailable()
  }

  async load() {
    const info = await fs.lstat(this.filename)
    if (!info.isFile() || info.size === 0 || info.size > 4096) {
      throw new Error("Invalid encrypted device file")
    }
    const encrypted = await fs.readFile(this.filename)
    const { result } = await this.safeStorage.decryptStringAsync(encrypted)
    return JSON.parse(result)
  }

  async save(identity, isCurrent) {
    const encrypted = await this.safeStorage.encryptStringAsync(JSON.stringify(identity))
    const staged = `${this.filename}.${randomUUID()}.tmp`
    await fs.mkdir(path.dirname(this.filename), { recursive: true, mode: 0o700 })
    try {
      const file = await fs.open(staged, "wx", 0o600)
      try {
        await file.writeFile(encrypted)
        await file.sync()
      } finally {
        await file.close()
      }
      if (!isCurrent()) return false
      // Publish the complete file without replacing a device saved by another instance.
      await fs.link(staged, this.filename)
      return true
    } finally {
      await fs.unlink(staged).catch(() => {})
    }
  }
}

module.exports = { DeviceIdentityStore }
