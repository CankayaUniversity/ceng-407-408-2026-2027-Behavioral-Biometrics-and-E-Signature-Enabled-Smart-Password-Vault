// Tracks "attention mode": the stretch after someone comes back from a long
// idle gap, when the person at the keyboard is least certain. While it is on,
// one mismatching window is enough for the backend to restrict the session, and
// no password is released.
//
// Attention only ends with evidence: a window that matched the owner's typing
// profile, or a fresh fingerprint (the session becoming trusted again). Time
// passing proves nothing, so there is no timeout.
//
// Idle time is system-wide (no key, mouse or scroll anywhere), in milliseconds.
const DEFAULT_IDLE_MS = 2 * 60 * 1000
const MIN_MS = 5 * 1000
const MAX_MS = 60 * 60 * 1000

function configured(name, fallback, env, max = MAX_MS) {
  const raw = env[name]
  if (raw === undefined || raw === "") return fallback
  const value = Number(raw)
  return Number.isInteger(value) && value >= MIN_MS && value <= max ? value : fallback
}

function settingsFromEnvironment(env = process.env) {
  return { idleMs: configured("HEISENBERG_ATTENTION_IDLE_MS", DEFAULT_IDLE_MS, env) }
}

// After a step-up (or a restriction during attention) the person has this long
// to scan a fingerprint before the sites that were filled are signed out.
const DEFAULT_GRACE_MS = 30 * 1000
const MAX_GRACE_MS = 10 * 60 * 1000

function stepUpGraceMs(env = process.env) {
  return configured("HEISENBERG_STEPUP_GRACE_MS", DEFAULT_GRACE_MS, env, MAX_GRACE_MS)
}

class AttentionTracker {
  // `onAway` runs once per gap, when it becomes long enough and before anyone
  // is back at the keyboard.
  constructor({ idleMs = DEFAULT_IDLE_MS, onAway = () => {} } = {}) {
    this.idleMs = idleMs
    this.onAway = onAway
    this.reset()
  }

  reset() {
    this.armed = false
    this.pending = false
    this.lastIdle = 0
  }

  // Call about once a second with the current system idle time.
  update(idleMs) {
    if (!Number.isFinite(idleMs) || idleMs < 0) return this.active()
    if (idleMs >= this.idleMs && !this.armed) {
      this.armed = true
      this.onAway()
    }
    // Idle time fell: input came back. After a long gap this starts attention.
    if (this.armed && idleMs < this.lastIdle) {
      this.armed = false
      this.pending = true
    }
    this.lastIdle = idleMs
    return this.active()
  }

  active() {
    return this.pending
  }

  // Evidence that the owner is back: a matching window or a fresh fingerprint.
  confirm() {
    this.pending = false
  }
}

module.exports = { AttentionTracker, settingsFromEnvironment, stepUpGraceMs, DEFAULT_IDLE_MS, DEFAULT_GRACE_MS }
