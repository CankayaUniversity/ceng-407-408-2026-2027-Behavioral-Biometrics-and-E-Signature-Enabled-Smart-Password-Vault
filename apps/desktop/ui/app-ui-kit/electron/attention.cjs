// Tracks "attention mode": the stretch after someone comes back from a long
// idle gap, when the person at the keyboard is least certain. While it is on,
// one mismatching window is enough for the backend to restrict the session, and
// no password is released until a window has matched.
//
// Idle time is system-wide (no key, mouse or scroll anywhere). All times are in
// milliseconds on one monotonic clock passed in by the caller.
const DEFAULT_IDLE_MS = 2 * 60 * 1000
const DEFAULT_ATTENTION_MS = 2 * 60 * 1000
const MIN_MS = 5 * 1000
const MAX_MS = 60 * 60 * 1000

function configured(name, fallback, env) {
  const raw = env[name]
  if (raw === undefined || raw === "") return fallback
  const value = Number(raw)
  return Number.isInteger(value) && value >= MIN_MS && value <= MAX_MS ? value : fallback
}

function settingsFromEnvironment(env = process.env) {
  return {
    idleMs: configured("HEISENBERG_ATTENTION_IDLE_MS", DEFAULT_IDLE_MS, env),
    attentionMs: configured("HEISENBERG_ATTENTION_MS", DEFAULT_ATTENTION_MS, env),
  }
}

class AttentionTracker {
  constructor({ idleMs = DEFAULT_IDLE_MS, attentionMs = DEFAULT_ATTENTION_MS } = {}) {
    this.idleMs = idleMs
    this.attentionMs = attentionMs
    this.reset()
  }

  reset() {
    this.armed = false
    this.until = -Infinity
    this.confirmed = false
    this.lastIdle = 0
  }

  // Call about once a second with the current system idle time.
  update(idleMs, now) {
    if (!Number.isFinite(idleMs) || idleMs < 0 || !Number.isFinite(now)) return this.active(now)
    if (idleMs >= this.idleMs) this.armed = true
    // Idle time fell: input came back. After a long gap this starts attention.
    if (this.armed && idleMs < this.lastIdle) {
      this.armed = false
      this.confirmed = false
      this.until = now + this.attentionMs
    }
    this.lastIdle = idleMs
    return this.active(now)
  }

  active(now) {
    return !this.confirmed && now < this.until
  }

  // A window that matched the owner's profile ends attention early.
  confirm() {
    this.confirmed = true
  }

  remainingMs(now) {
    return this.active(now) ? Math.max(0, this.until - now) : 0
  }
}

module.exports = { AttentionTracker, settingsFromEnvironment, DEFAULT_IDLE_MS, DEFAULT_ATTENTION_MS }
