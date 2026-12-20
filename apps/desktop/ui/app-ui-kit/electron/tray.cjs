const path = require("node:path")

const MONITOR_LABEL = {
  off: "Input monitoring: off",
  starting: "Input monitoring: starting…",
  listening: "Input monitoring: on",
  denied: "Input monitoring: permission needed",
  unavailable: "Input monitoring: unavailable",
}

// Menu bar (macOS) or system tray (Windows/Linux) entry that keeps the app
// reachable after the window is closed. `view()` returns the live status and
// the callbacks do the work, so this file holds no security logic.
function createTray({ electron, view, showWindow, lockVault, toggleMonitor, quit }) {
  const { Tray, Menu, nativeImage } = electron
  const icon = nativeImage.createFromPath(path.join(__dirname, "assets", "trayTemplate.png"))
  if (process.platform === "darwin") icon.setTemplateImage(true)
  const tray = new Tray(icon)

  function render() {
    const state = view()
    const session = state.authenticated ? "Session: trusted" : "Session: signed out"
    tray.setToolTip(`Heisenberg Vault · ${session.toLowerCase()}${state.attention ? " · confirming it is you" : ""}`)
    tray.setContextMenu(Menu.buildFromTemplate([
      { label: "Heisenberg Vault", enabled: false },
      { label: session, enabled: false },
      { label: MONITOR_LABEL[state.monitor] || MONITOR_LABEL.off, enabled: false },
      ...(state.attention ? [{ label: "Attention: confirming it is you", enabled: false }] : []),
      { type: "separator" },
      { label: "Open Heisenberg Vault", click: showWindow },
      { label: "Lock vault", click: lockVault },
      {
        label: "Monitor keyboard and mouse timing",
        type: "checkbox",
        checked: state.monitorEnabled,
        click: toggleMonitor,
      },
      { type: "separator" },
      { label: "Quit", click: quit },
    ]))
  }

  tray.on("click", showWindow)
  render()
  return { refresh: render, destroy: () => tray.destroy() }
}

module.exports = { createTray, MONITOR_LABEL }
