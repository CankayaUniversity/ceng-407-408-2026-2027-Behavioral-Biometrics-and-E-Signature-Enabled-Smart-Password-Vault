// Remembers that someone came back from a locked screen or from sleep while the
// session was still trusted. The operating system password does not prove who is
// at the keyboard, so the session needs a fresh fingerprint.
//
// The request stays due until the session is seen as not trusted. A request that
// is lost while the computer wakes up is then sent again.
class ScreenReturn {
  constructor() {
    this.reasons = new Set()
    this.due = false
  }

  // `reason` is "lock" or "sleep". Both can be active at the same time.
  away(reason) {
    this.reasons.add(reason)
  }

  // Someone is back only when the screen is unlocked and the computer is awake.
  back(reason, { trusted }) {
    if (!this.reasons.delete(reason) || this.reasons.size > 0) return
    if (trusted) this.due = true
  }

  // Call about once a second. Returns true when the fingerprint has to be asked.
  update({ trusted }) {
    if (!trusted) this.due = false
    return this.due && this.reasons.size === 0
  }
}

module.exports = { ScreenReturn }
