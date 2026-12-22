// The presentation's "box" is simulated in software, so pulling it out is too:
// a menu bar item flips this switch. While it is out nothing can sign in, read
// the vault or autofill, and the session that was open is ended. The state is
// not stored: the box is plugged in again when the app starts.
class SimulatedBox {
  constructor() {
    this.connected = true
  }

  unplug() {
    this.connected = false
  }

  plug() {
    this.connected = true
  }

  // Same shape as a sign-in reply, with the reason the sign-in page already explains.
  refusal() {
    return {
      schema_version: 1,
      state: "UNAVAILABLE",
      authenticated: false,
      reason: "DEVICE_UNAVAILABLE",
      device_ready: false,
      expires_at: null,
      mode: "simulator",
    }
  }
}

module.exports = { SimulatedBox }
