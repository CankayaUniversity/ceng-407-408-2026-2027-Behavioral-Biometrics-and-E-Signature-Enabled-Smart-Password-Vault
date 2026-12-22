// Counts the times the desktop session stopped being trusted, which is what the
// browser extension uses to sign out the sites it filled.
//
// A restriction that happens while attention is on, or right after the app
// asked for a fingerprint, is uncertain evidence. The person then has a grace
// period to scan a fingerprint: if the session is trusted again in time nothing
// is counted. Anything else (sign out, revoke, expiry, a restriction outside
// attention) is counted at once.
const RESTRICTED = new Set(["SUSPICIOUS", "REAUTH_REQUIRED"])
const RECENT_STEP_UP_MS = 30 * 1000

class SessionWatch {
  constructor({ graceMs = 30 * 1000 } = {}) {
    this.graceMs = graceMs
    this.restrictionId = 0
    this.wasTrusted = false
    this.graceDeadline = null
  }

  // Call about once a second. Returns { ownerBack: true } when the session just
  // became trusted again (a fresh fingerprint or a new sign-in).
  update({ trusted, state, attentionActive, stepUpAt = -Infinity, now }) {
    const restricted = RESTRICTED.has(state)
    if (this.wasTrusted && !trusted) {
      const uncertain = restricted && (attentionActive || now - stepUpAt < RECENT_STEP_UP_MS)
      if (uncertain) this.graceDeadline = now + this.graceMs
      else this.restrictionId++
    }
    const ownerBack = !this.wasTrusted && trusted
    if (trusted) this.graceDeadline = null
    if (this.graceDeadline !== null && !trusted && (now >= this.graceDeadline || !restricted)) {
      this.restrictionId++
      this.graceDeadline = null
    }
    this.wasTrusted = trusted
    return { ownerBack }
  }

  // The box was pulled out. That is not uncertain evidence, so there is no grace
  // period: count at once if there was, or may just have been, a session to end.
  sever({ trusted = false } = {}) {
    if (this.wasTrusted || trusted || this.graceDeadline !== null) this.restrictionId++
    this.wasTrusted = false
    this.graceDeadline = null
  }

  get inGrace() {
    return this.graceDeadline !== null
  }
}

module.exports = { SessionWatch, RESTRICTED }
