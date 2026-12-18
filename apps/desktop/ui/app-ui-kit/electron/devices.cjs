// Native dialogs only. No access tokens or device-management IPC in web content.
async function manageDevices(window, enrollment, blocked, { clipboard, dialog }) {
  const ask = async (message, detail, choices = []) => {
    if (blocked()) return -1
    const { response } = await dialog.showMessageBox(window, {
      message, detail, buttons: ["Close", ...choices], defaultId: 0, cancelId: 0,
    })
    return response
  }
  let session
  async function request(action, data = {}) {
    if (blocked()) throw new Error()
    const result = await enrollment.call("linked_devices", { action, session, ...data })
    if (!result.ok || blocked()) throw new Error()
    session = result.session
    return result.data
  }

  try {
    const { devices, user_id } = await request("list")
    const lines = devices.map(d =>
      d.device_id + (d.current ? " (this device)" : d.revoked ? " (revoked)" : ""))
    const other = devices.filter(d => !d.current && !d.revoked)
    const choice = await ask("Linked devices", "Account: " + user_id + "\n\n" +
      lines.join("\n") + "\n\nTo link, copy the public key from your phone first.",
      ["Read public key from clipboard", ...(other.length ? ["Revoke a device"] : [])])
    if (choice === 1 && !blocked()) {
      // Electron 45 returns a Promise here, earlier versions a string.
      const key = String(await clipboard.readText()).trim()
      if (!/^[A-Za-z0-9_-]{43}$/.test(key)) {
        await ask("Invalid public key", "Copy only the 43-character phone public key.")
        return
      }
      const id = require("node:crypto").createHash("sha256")
        .update(Buffer.from(key, "base64url")).digest("hex").slice(0, 32)
        .replace(/^(.{8})(.{4})(.{4})(.{4})(.*)$/, "$1-$2-$3-$4-$5")
      if (await ask("Allow this phone to sign in?", "Compare this entire ID with your phone. " +
          "Only approve a match.\n\n" + id, ["Approve phone"]) !== 1) return
      await request("approve", { public_key: key })
      await ask("Phone linked", "Enter this account ID on your phone:\n" + user_id)
    } else if (choice === 2) {
      for (const device of other) {
        const action = await ask("Review linked device", device.device_id,
          ["Next", "Revoke this device"])
        if (action < 1) return
        if (action === 2) {
          if (await ask("End all sessions for this device?", device.device_id,
              ["Confirm revocation"]) !== 1) return
          await request("revoke", { device_id: device.device_id })
          await ask("Device revoked", device.device_id)
          return
        }
      }
    }
  } catch {
    if (!blocked()) await ask("Device request unavailable",
      "Check your trusted session and reopen the list to verify the current state.")
  }
}

module.exports = { manageDevices }
