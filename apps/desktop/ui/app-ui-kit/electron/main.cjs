const path = require("node:path");
const { performance } = require("node:perf_hooks");
const { app, BrowserWindow, ipcMain, powerMonitor, safeStorage, screen } = require("electron");
const { LiveBehaviorBridge } = require("./live-behavior.cjs");
const { VaultBridge, operations } = require("./vault.cjs");
const { BehaviorBridge } = require("./behavior.cjs");
const { EnrollmentBridge } = require("./enrollment.cjs");
const { createAutofillHandler, startAutofill } = require("./autofill.cjs");
const { DeviceIdentityStore } = require("./device-identity.cjs");
const { pathToFileURL } = require("node:url");
const fs = require("node:fs");
const { randomBytes } = require("node:crypto");
const { InputMonitorBridge, verificationStartDue } = require("./input-monitor.cjs");
const { createTray } = require("./tray.cjs");
const { SessionWatch, RESTRICTED } = require("./session-watch.cjs");
const { ScreenReturn } = require("./screen-return.cjs");
const { SimulatedBox } = require("./box.cjs");
const { FillPrompt, readFillConfirmation, writeFillConfirmation, confirmWithDevice } = require("./fill-prompt.cjs");
const { publishSnapshot, createPublisher } = require("./publish.cjs");
const { AttentionTracker, settingsFromEnvironment, stepUpGraceMs } = require("./attention.cjs");

const VAULT_IDLE_MS = 5 * 60 * 1000;
const DEV_URL = "http://127.0.0.1:5173";
const isDevelopment = !app.isPackaged && process.argv.includes("--dev");
const MONITOR_RETRY_MS = 15 * 1000;
let mainWindow = null;
let quitting = false;
app.on("before-quit", () => { quitting = true; });

function createWindow() {
  const userData = app.getPath("userData");
  const identityStore = ["darwin", "win32"].includes(process.platform)
    ? new DeviceIdentityStore(userData, safeStorage)
    : null;
  const enrollment = new EnrollmentBridge(path.join(userData, "behavioral-profiles"), identityStore);
  const live = new LiveBehaviorBridge(enrollment);
  const behavior = new BehaviorBridge(path.join(app.getPath("userData"), "behavioral-demo-profiles"));
  const window = new BrowserWindow({
    width: 1280,
    height: 820,
    minWidth: 960,
    minHeight: 640,
    title: "Heisenberg Vault",
    backgroundColor: "#090d17",
    show: false,
    webPreferences: {
      nodeIntegration: false,
      contextIsolation: true,
      sandbox: true,
      webSecurity: true,
      preload: path.join(__dirname, "preload.cjs"),
    },
  });

  const contents = window.webContents;
  let authChangesPending = 0;
  let reauthFlow = null;
  const box = new SimulatedBox();
  const vaultAuthorizationPending = () => !box.connected || authChangesPending > 0 || reauthFlow !== null;
  let screenLocked = false;
  let suspended = false;
  let rendererUnavailable = false;
  let lastActivity = performance.now();
  const vault = new VaultBridge(
    path.join(userData, "vaults"),
    enrollment,
    code => {
      if (contents.isDestroyed()) return;
      try {
        contents.send("vault:invalidated", code);
        if (code === "UNAUTHORIZED_SESSION") contents.send("auth:invalidated");
      } catch {
        if (!contents.isDestroyed()) contents.reload();
      }
    },
    () => screenLocked || suspended || rendererUnavailable ||
      performance.now() - lastActivity >= VAULT_IDLE_MS
  );
  // The vault worker takes one request at a time. Queue the window's requests
  // and the phone publication so that neither is turned away as busy.
  let vaultQueue = Promise.resolve();
  const vaultCall = (operation, data) => {
    if (operation === "lock") return vault.call(operation, data);
    const next = vaultQueue.then(() => vault.call(operation, data));
    vaultQueue = next.catch(() => {});
    return next;
  };
  // Keep the phone's copy current after the first confirmed publication.
  const publisher = createPublisher(() => publishSnapshot({
    vault: {
      get generation() { return vault.generation; },
      enforceLocalPolicy: () => vault.enforceLocalPolicy(),
      call: vaultCall,
    },
    enrollment,
    blocked: () => window.isDestroyed() || screenLocked || suspended || rendererUnavailable ||
      vaultAuthorizationPending(),
    userData,
    safeStorage,
  }), { onError: () => console.warn("Phone copy not updated; it is retried after the next change or unlock") });
  let syncing = false;
  contents.on("before-input-event", (event, input) => {
    if (input.type !== "keyDown" || !input.shift || !(input.meta || input.control) ||
        input.code !== "KeyY" || input.isAutoRepeat) return;
    event.preventDefault();
    const blocked = () => window.isDestroyed() || screenLocked || suspended ||
      rendererUnavailable || authChangesPending > 0 || !!reauthFlow || managingDevices;
    if (syncing || blocked()) return;
    syncing = true;
    const { dialog } = require("electron");
    void require("./sync.cjs").syncVault({ window, vault, enrollment, blocked, userData, dialog, safeStorage })
      .catch(() => {
        if (!blocked()) dialog.showErrorBox("Sync stopped",
          "Check the unlocked vault, trusted session, key storage and latest revision before retrying.");
      }).finally(() => { syncing = false; publisher.schedule(); });
  });
  let managingDevices = false;
  contents.on("before-input-event", (event, input) => {
    if (input.type !== "keyDown" || !input.shift || !(input.meta || input.control) ||
        input.code !== "KeyD" || input.isAutoRepeat) return;
    event.preventDefault();
    const blocked = () => window.isDestroyed() || screenLocked || suspended ||
      rendererUnavailable || authChangesPending > 0 || !!reauthFlow;
    if (syncing || managingDevices || blocked()) return;
    managingDevices = true;
    void require("./devices.cjs").manageDevices(window, enrollment, blocked, require("electron"))
      .finally(() => { managingDevices = false; });
  });
  const checkVaultPolicy = () => vault.enforceLocalPolicy();
  let stopAutofill;
  // Optional: every fill needs its own fingerprint. It confirms one fill only,
  // so the vault stays open and the session is not touched.
  const fillConfirmationFile = path.join(userData, "fill-confirmation.json");
  let fillConfirmation = readFillConfirmation(fillConfirmationFile);
  const fillPrompt = new FillPrompt({ BrowserWindow, ipcMain, screen });
  const confirmOnce = async text => {
    const answer = await fillPrompt.ask(text);
    if (answer === "busy") return "CONFIRMATION_PENDING";
    if (answer !== "approved") return answer === "expired" ? "CONFIRMATION_EXPIRED" : "CONFIRMATION_DECLINED";
    return await confirmWithDevice(live) || "CONFIRMATION_FAILED";
  };
  const confirmFill = ({ origin, title }) => confirmOnce({
    heading: "Fingerprint needed to fill",
    first: `Login: ${title}`,
    second: `Site: ${new URL(origin).host}`,
  });
  const toggleFillConfirmation = async () => {
    try {
      const allowed = !fillConfirmation || (box.connected && live.authenticated === true && await confirmOnce({
        heading: "Fingerprint needed to change this",
        first: "Stop asking before every fill?",
        second: "Passwords will then fill without a scan.",
      }) === true);
      if (allowed) {
        writeFillConfirmation(fillConfirmationFile, !fillConfirmation);
        fillConfirmation = !fillConfirmation;
      }
    } catch {
      console.warn("The fill setting was not saved");
    }
    trayView = ""; // the menu flips its own check mark on a click, so draw it again
    refreshTray();
  };
  const defaultUserData = userData === path.join(app.getPath("appData"), app.name);
  if (process.platform === "darwin" && (defaultUserData || process.env.HEISENBERG_AUTOFILL_DIRECTORY)) {
    const blocked = () => window.isDestroyed() || vaultAuthorizationPending();
    // While attention is on, asking to fill is what asks for a fingerprint.
    const fillGate = () => {
      const needed = verificationNeeded();
      if (needed) requestStepUp();
      return needed;
    };
    void startAutofill(createAutofillHandler(vault, blocked, fillGate, () => sessionStatus(),
      () => fillConfirmation ? confirmFill : null))
      .then(stop => {
        if (window.isDestroyed()) stop();
        else stopAutofill = stop;
      })
      .catch(() => console.warn("Browser autofill bridge unavailable"));
  }
  // Idle time is system-wide, so working in a browser keeps the vault open
  // even while this window is closed or in the background.
  const syncSystemIdle = () => {
    try {
      const idleMs = powerMonitor.getSystemIdleTime() * 1000;
      lastActivity = Math.max(lastActivity, performance.now() - idleMs);
      return idleMs;
    } catch {
      return null; // keep the window-only clock
    }
  };
  // Attention mode: after a long idle gap the next input is checked more
  // strictly and nothing is autofilled until a window matches (see attention.cjs).
  // An open vault would still show passwords to whoever sits down, so it locks
  // as soon as the gap is long enough.
  const attention = new AttentionTracker({
    ...settingsFromEnvironment(),
    onAway: () => { if (vault.child || vault.busy) void vault.retire(); },
  });
  // Coming back from a locked screen or sleep also needs a fingerprint, with or
  // without monitoring (see screen-return.cjs).
  const screenReturn = new ScreenReturn();
  const verificationNeeded = () => screenReturn.due ||
    (monitorEnabled && attention.active(performance.now()));
  // The browser extension asks for this to end the sessions it filled when the
  // desktop session stops being trusted (restricted, revoked, expired, signed out).
  const epoch = randomBytes(8).toString("hex");
  const watch = new SessionWatch({ graceMs: stepUpGraceMs() });
  const sessionStatus = () => ({
    state: box.connected && live.authenticated ? "trusted" : "restricted",
    restrictionId: watch.restrictionId,
    epoch,
  });
  let stepUpInFlight = false;
  let wasRestricted = false;
  let stepUpAt = -Infinity;
  let typingProgress = 0;
  const showMainWindow = () => {
    if (window.isDestroyed()) return;
    window.show();
    window.focus();
  };
  // Ask the backend for a fresh fingerprint. It only ever makes the session
  // stricter; the person recovers through the normal fingerprint sign-in.
  const requestStepUp = () => {
    if (stepUpInFlight || !box.connected || live.authenticated !== true) return;
    stepUpInFlight = true;
    stepUpAt = performance.now();
    void live.call("auth-step_up").then(result => {
      // Asked and answered: a quick fingerprint must not be followed by a second request.
      if (result?.authenticated === false) screenReturn.update({ trusted: false });
      if (result?.authenticated === false && RESTRICTED.has(result.state)) {
        live.onSessionLost();
        showMainWindow();
      }
    }).finally(() => { stepUpInFlight = false; });
  };
  // Without the box there is no session: revoke it and keep revoking if a
  // sign-in that was already on its way finishes late.
  const endSessionWithoutBox = () => {
    watch.sever({ trusted: live.authenticated === true });
    reauthFlow = null;
    authChangesPending++;
    void vault.retire();
    void live.call("auth-logout").finally(() => { authChangesPending--; });
    live.onSessionLost();
  };
  const toggleBox = () => {
    if (box.connected) {
      box.unplug();
      endSessionWithoutBox();
      showMainWindow();
    } else {
      box.plug(); // signing in again takes a fingerprint and the master password
    }
    refreshTray();
  };
  const idleTimer = setInterval(() => {
    if (!box.connected && live.authenticated === true && !live.pending) endSessionWithoutBox();
    const { ownerBack } = watch.update({
      trusted: box.connected && live.authenticated === true,
      state: live.state,
      attentionActive: attention.active(),
      stepUpAt,
      now: performance.now(),
    });
    if (ownerBack) attention.confirm(); // a fresh fingerprint is evidence
    if (screenReturn.update({ trusted: live.authenticated === true })) requestStepUp();
    // Say why access stopped, even when the person is working in another app.
    const restricted = RESTRICTED.has(live.state);
    if (restricted && !wasRestricted) showMainWindow();
    wasRestricted = restricted;
    if (fillPrompt.open && (!box.connected || live.authenticated !== true || screenLocked || suspended)) fillPrompt.dismiss();
    const idleMs = syncSystemIdle();
    if (monitorEnabled && idleMs !== null) attention.update(idleMs);
    else if (!monitorEnabled) attention.reset();
    checkVaultPolicy();
    refreshTray();
  }, 1000);
  contents.on("input-event", () => {
    checkVaultPolicy();
    lastActivity = performance.now();
  });
  const personBack = reason => {
    screenReturn.back(reason, { trusted: live.authenticated === true });
    if (screenReturn.due) requestStepUp();
  };
  const lockScreen = () => { screenLocked = true; screenReturn.away("lock"); checkVaultPolicy(); };
  const unlockScreen = () => { screenLocked = false; checkVaultPolicy(); personBack("lock"); };
  const suspend = () => { suspended = true; screenReturn.away("sleep"); checkVaultPolicy(); };
  const resume = () => { suspended = false; checkVaultPolicy(); personBack("sleep"); };
  powerMonitor.on("lock-screen", lockScreen);
  powerMonitor.on("unlock-screen", unlockScreen);
  powerMonitor.on("suspend", suspend);
  powerMonitor.on("resume", resume);
  window.on("unresponsive", () => { rendererUnavailable = true; checkVaultPolicy(); });
  window.on("responsive", () => { rendererUnavailable = false; checkVaultPolicy(); });
  contents.on("render-process-gone", () => {
    rendererUnavailable = true;
    checkVaultPolicy();
    enrollment.stop();
  });
  for (const operation of operations) {
    ipcMain.handle(`vault:${operation}`, (event, data) => {
      if (!trusted(event)) throw new Error("Untrusted vault request");
      if (vaultAuthorizationPending() && operation !== "lock") return { ok: false, code: "UNAUTHORIZED_SESSION" };
      return vaultCall(operation, data).then(reply => {
        if (reply.ok && ["unlock", "add", "update", "delete"].includes(operation)) publisher.schedule();
        return reply;
      });
    });
  }

  const builtUrl = pathToFileURL(path.join(__dirname, "../apps/web/dist/index.html")).href;
  function trusted(event) {
    return event.sender === window.webContents && event.senderFrame === window.webContents.mainFrame &&
      (isDevelopment ? event.senderFrame.url === DEV_URL + "/" : event.senderFrame.url === builtUrl);
  }
  for (const command of ["register", "complete", "cancel"]) {
    ipcMain.handle(`enrollment:${command}`, (event, data) => {
      if (!trusted(event)) throw new Error("Untrusted enrollment request");
      if (command === "cancel") {
        live.stop();
        enrollment.stop();
        return;
      }
      if (command === "register" && (!data || typeof data !== "object" ||
          typeof data.displayName !== "string" || data.displayName.length > 100 ||
          typeof data.deviceId !== "string" || data.deviceId.length > 36 ||
          typeof data.fingerSlot !== "string" || data.fingerSlot.length > 20)) {
        return { error: "VALIDATION_ERROR", retryable: false };
      }
      if (!box.connected) return { error: "DISCONNECTED", retryable: true };
      return enrollment.call(command, command === "register" ? {
        displayName: data.displayName, deviceId: data.deviceId, fingerSlot: data.fingerSlot, threeFinger: data.threeFinger,
      } : undefined);
    });
  }
  for (const command of ["play", "pause", "logout", "delete"]) {
    ipcMain.handle(`behavior:${command}`, (event, data) => {
      if (!trusted(event)) throw new Error("Untrusted behavior request");
      if (command === "play") {
        if (!data || data.consent !== true ||
            !["enroll-1", "enroll-2", "genuine", "impostor"].includes(data.action)) {
          behavior.stop("consent_required");
          return { status: "consent_required" };
        }
        return behavior.call(command, { consent: true, action: data.action });
      }
      return behavior.call(command);
    });
  }
  const liveCommands = ["login", "status", "start", "samples", "pause", "finish", "logout", "delete"];
  for (const command of liveCommands) {
    ipcMain.handle(`live-behavior:${command}`, (event, data) => {
      if (!trusted(event)) throw new Error("Untrusted timing request");
      let payload;
      if (command === "login") {
        if (!data || typeof data.scanSuccess !== "boolean") return { status: "invalid_command" };
        payload = { scanSuccess: data.scanSuccess };
      } else if (command === "start") {
        if (!data || data.consent !== true || !["enroll", "verify"].includes(data.mode)) {
          return live.call("pause");
        }
        payload = { consent: true, mode: data.mode };
      } else if (command === "samples") {
        const fields = ["dwell_ms", "down_down_ms", "flight_ms"];
        if (!data || !Array.isArray(data.samples) || data.samples.length > 100 ||
            data.samples.some(sample => !sample || typeof sample !== "object" ||
              Object.keys(sample).length !== 3 || fields.some(field => !(field in sample)) ||
              fields.some(field => sample[field] !== null && (typeof sample[field] !== "number" || !Number.isFinite(sample[field]))))) {
          return live.call("pause");
        }
        payload = { samples: data.samples };
      }
      if (command === "login" && !box.connected) return { status: "login_failed" };
      if (!["login", "logout"].includes(command)) return live.call(command, payload);
      reauthFlow = null;
      authChangesPending++;
      void vault.retire();
      return live.call(command, payload).finally(() => { authChangesPending--; });
    });
  }
  const authCommands = ["begin", "complete", "status", "logout"];
  for (const command of authCommands) {
    ipcMain.handle(`auth:${command}`, (event, data) => {
      if (!trusted(event)) throw new Error("Untrusted authentication request");
      if (command === "complete" && (!data || typeof data.scanSuccess !== "boolean")) {
        return { state: "FAILED", authenticated: false, reason: "INVALID_SCAN_REQUEST" };
      }
      if (!box.connected && command !== "logout") return box.refusal();
      if (command !== "status") {
        reauthFlow = null;
        authChangesPending++;
        void vault.retire();
      }
      return live.call(`auth-${command}`, command === "complete" ? { scanSuccess: data.scanSuccess } : undefined).then(result => {
        if (command === "status" && result.authenticated !== true && result.status !== "busy") void vault.retire();
        return result;
      }).finally(() => { if (command !== "status") authChangesPending--; });
    });
  }
  const reauthCommands = ["begin", "verify", "cancel", "finish"];
  const validHandle = value => typeof value === "string" && /^[a-f0-9]{32}$/.test(value);
  for (const command of reauthCommands) {
    ipcMain.handle(`reauth:${command}`, async (event, data) => {
      if (!trusted(event)) throw new Error("Untrusted reauthentication request");
      if (!validHandle(data?.flowId)) return { result: "failed" };
      if (!box.connected && command !== "cancel") return { result: "unavailable" };
      if (command === "begin") {
        if (reauthFlow || authChangesPending) return { result: "unavailable" };
        const flow = { id: data.flowId, phase: "requesting" };
        reauthFlow = flow;
        void vault.retire();
        const reply = await live.call("auth-reauth_begin");
        if (reauthFlow !== flow) return { result: "failed" };
        if (!validHandle(reply.attemptId) || !Number.isSafeInteger(reply.expiresAt)) {
          reauthFlow = null;
          return { result: ["failed", "limit_reached"].includes(reply.result)
            ? reply.result : "unavailable" };
        }
        flow.phase = "waiting";
        flow.attemptId = reply.attemptId;
        return { attemptId: flow.attemptId, expiresAt: reply.expiresAt, threeFinger: reply.threeFinger === true };
      }
      const flow = reauthFlow;
      if (flow?.id !== data.flowId) return { result: "failed" };
      if (command === "cancel") {
        reauthFlow = null;
        authChangesPending++;
        void vault.retire();
        try {
          const reply = await live.call("auth-reauth_cancel");
          if (reply.state === "SIGNED_OUT" && !contents.isDestroyed()) contents.send("auth:invalidated");
        } finally {
          authChangesPending--;
        }
        return { result: "cancelled" };
      }
      if (data.attemptId !== flow.attemptId || !validHandle(data.attemptId))
        return { result: "failed" };
      if (command === "finish") {
        if (flow.phase !== "verified") return { result: "failed" };
        reauthFlow = null;
        return { result: "finished" };
      }
      if (flow.phase !== "waiting") return { result: "failed" };
      flow.phase = "verifying";
      const scans = Array.isArray(data.scans) && data.scans.length <= 3 &&
        data.scans.every(slot => ["right_index", "right_middle", "right_ring"].includes(slot))
        ? data.scans : [];
      const reply = await live.call("auth-reauth_verify", { attemptId: flow.attemptId, scans });
      if (reauthFlow !== flow) return { result: "failed" };
      if (reply.result === "verified") flow.phase = "verified";
      return { result: ["verified", "failed", "expired", "unavailable"].includes(reply.result)
        ? reply.result : "unavailable" };
    });
  }
  live.onSessionLost = () => {
    void vault.retire();
    if (!contents.isDestroyed()) contents.send("auth:invalidated");
  };
  enrollment.onStopped = () => {
    reauthFlow = null;
    void vault.retire();
    live.stop();
    if (!contents.isDestroyed()) contents.send("auth:invalidated");
  };
  // System-wide keyboard and mouse timing. Opt-in, remembered per user, and it
  // only ever carries timings (never which key) into the existing verify path.
  const monitorPreference = path.join(userData, "input-monitor.json");
  const readMonitorPreference = () => {
    try { return JSON.parse(fs.readFileSync(monitorPreference, "utf8")).enabled === true; } catch { return false; }
  };
  const writeMonitorPreference = enabled => {
    try { fs.writeFileSync(monitorPreference, JSON.stringify({ enabled }), { mode: 0o600 }); } catch { /* not remembered */ }
  };
  let monitorEnabled = readMonitorPreference();
  let lastVerifyAttempt = -Infinity;
  const monitor = new InputMonitorBridge();
  let tray = null;
  let trayView = "";
  const trayState = () => ({
    authenticated: live.authenticated,
    monitor: monitor.state,
    monitorEnabled,
    fillConfirmation,
    attention: verificationNeeded(),
    progress: typingProgress,
    restricted: RESTRICTED.has(live.state),
    boxConnected: box.connected,
  });
  const refreshTray = () => {
    const view = trayState();
    const key = JSON.stringify(view);
    if (key === trayView) return;
    trayView = key;
    tray?.refresh();
  };
  monitor.onState = refreshTray;
  monitor.onActivity = ({ progress }) => {
    typingProgress = progress;
    refreshTray();
  };
  monitor.onSamples = samples => {
    if (!monitorEnabled || !live.active) return;
    const inAttention = attention.active(performance.now());
    void live.call("samples", { samples, attention: inAttention }).then(result => {
      if (result?.verification?.reason === "match") attention.confirm();
      if (result?.authenticated === false) void live.call("auth-status"); // learn the reason now
    });
  };
  const startMonitor = () => { monitorEnabled = true; monitor.start(); refreshTray(); };
  const stopMonitor = () => {
    monitorEnabled = false;
    monitor.stop();
    void live.call("pause");
    refreshTray();
  };
  const toggleMonitor = async () => {
    if (monitorEnabled) {
      writeMonitorPreference(false);
      stopMonitor();
      return;
    }
    const { dialog } = require("electron");
    const answer = await dialog.showMessageBox(window.isDestroyed() ? undefined : window, {
      type: "question",
      buttons: ["Turn on", "Cancel"],
      defaultId: 1,
      cancelId: 1,
      title: "Monitor keyboard and mouse timing",
      message: "Turn on system-wide timing monitoring?",
      detail: "Heisenberg Vault measures when keys are pressed and released and how much the mouse is used, in every app, to check that the person at the keyboard is you. It never records which keys you press or what you type. You can turn this off here at any time.",
    });
    if (answer.response !== 0) return;
    writeMonitorPreference(true);
    startMonitor();
  };
  const monitorTimer = setInterval(() => {
    refreshTray();
    // Decide first: any call below makes live.pending true at once.
    const startDue = verificationStartDue({
      monitorEnabled, monitorState: monitor.state, authenticated: box.connected && live.authenticated,
      active: live.active, pending: live.pending, sinceLastMs: performance.now() - lastVerifyAttempt,
      retryMs: MONITOR_RETRY_MS,
    });
    if (startDue) {
      lastVerifyAttempt = performance.now();
      void live.call("start", { consent: true, mode: "verify" });
      return;
    }
    // Keep the session state fresh even when the window is hidden.
    if (!live.pending) void live.call("auth-status");
  }, 5000);
  try {
    tray = createTray({
      electron: require("electron"),
      view: trayState,
      showWindow: showMainWindow,
      verifyNow: () => { if (box.connected && live.authenticated) requestStepUp(); else showMainWindow(); },
      toggleBox,
      lockVault: () => { void vault.retire(); },
      toggleMonitor,
      toggleFillConfirmation: () => { void toggleFillConfirmation(); },
      quit: () => app.quit(),
    });
  } catch {
    console.warn("Menu bar entry unavailable");
  }
  if (monitorEnabled) startMonitor();

  // Closing the window keeps the app, the vault bridge and browser autofill
  // running. Quit from the menu bar entry or the app menu.
  window.on("close", event => {
    if (quitting || window.isDestroyed()) return;
    event.preventDefault();
    window.hide();
  });

  window.on("closed", () => {
    mainWindow = null;
    clearInterval(monitorTimer);
    publisher.stop();
    monitor.stop();
    fillPrompt.dispose();
    tray?.destroy();
    stopAutofill?.();
    clearInterval(idleTimer);
    powerMonitor.off("lock-screen", lockScreen);
    powerMonitor.off("unlock-screen", unlockScreen);
    powerMonitor.off("suspend", suspend);
    powerMonitor.off("resume", resume);
    for (const operation of operations) ipcMain.removeHandler(`vault:${operation}`);
    live.stop();
    enrollment.stop();
    behavior.stop();
    for (const command of authCommands) ipcMain.removeHandler(`auth:${command}`);
    for (const command of reauthCommands) ipcMain.removeHandler(`reauth:${command}`);
    for (const command of liveCommands) ipcMain.removeHandler(`live-behavior:${command}`);
    for (const command of ["play", "pause", "logout", "delete"]) ipcMain.removeHandler(`behavior:${command}`);
    for (const command of ["register", "complete", "cancel"]) ipcMain.removeHandler(`enrollment:${command}`);
  });

  window.setMenuBarVisibility(false);
  contents.on("did-start-loading", () => {
    rendererUnavailable = false;
    live.stop();
    enrollment.stop();
    behavior.stop();
  });

  window.once("ready-to-show", () => {
    window.show();
  });
  mainWindow = window;

  window.webContents.setWindowOpenHandler(() => ({
    action: "deny",
  }));

  window.webContents.on("will-navigate", (event, url) => {
    if (isDevelopment && new URL(url).origin === DEV_URL) {
      return;
    }

    event.preventDefault();
  });

  window.webContents.session.setPermissionRequestHandler(
    (_webContents, _permission, callback) => {
      callback(false);
    },
  );

  window.webContents.session.setPermissionCheckHandler(() => false);

  const loading = isDevelopment
    ? window.loadURL(DEV_URL)
    : window.loadFile(
        path.join(__dirname, "../apps/web/dist/index.html"),
      );

  loading.catch((error) => {
    console.error("Unable to load the desktop interface:", error.message);
    app.quit();
  });
}

app.whenReady().then(() => {
  createWindow();

  app.on("activate", () => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.show();
    } else if (BrowserWindow.getAllWindows().length === 0) {
      createWindow();
    }
  });
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") {
    app.quit();
  }
});
