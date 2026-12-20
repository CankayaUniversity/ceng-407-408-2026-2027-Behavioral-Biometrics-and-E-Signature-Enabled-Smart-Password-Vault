// APP-04: isolated real backend, enrolled simulator and Electron login lifecycle.
import { _electron as electron } from "playwright"
import { spawn, execFileSync } from "node:child_process"
import { mkdirSync, mkdtempSync, writeFileSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import path from "node:path"
import { fileURLToPath } from "node:url"
import assert from "node:assert/strict"
const kit = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..")
const repository = path.resolve(kit, "../../../..")
const demo = process.argv.includes("--demo")
if (demo) assert.equal(process.platform, "darwin", "APP-07 requires macOS")
const temporary = mkdtempSync(path.join(tmpdir(), "heisenberg-vault-ui-"))
const autofillDirectory = process.env.HEISENBERG_TEST_AUTOFILL === "1"
  ? mkdtempSync("/tmp/heisenberg-fill-smoke-") : null
const python =
  process.env.HEISENBERG_PYTHON ||
  path.join(
    repository,
    ".venv",
    process.platform === "win32" ? "Scripts/python.exe" : "bin/python"
  )
mkdirSync(path.join(temporary, "profile"), { mode: 0o700 })
const entry = path.join(temporary, "launch.cjs")
writeFileSync(
  entry,
  `const {app}=require("electron");app.setPath("userData",${JSON.stringify(path.join(temporary, "profile"))});require(${JSON.stringify(path.join(kit, "electron/main.cjs"))});`
)
const calibration = path.join(temporary, "calibration.json")
const env = {
  ...process.env,
  HEISENBERG_PYTHON: python,
  BEHAVIORAL_CALIBRATION_REPORT: calibration,
  DATABASE_URL: `sqlite:///${path.join(temporary, "backend.db")}`,
  HEISENBERG_LOCAL_BACKEND_PORT: process.env.HEISENBERG_LOCAL_BACKEND_PORT || "8000",
  ...(autofillDirectory ? { HEISENBERG_AUTOFILL_DIRECTORY: autofillDirectory } : {}),
}
delete env.ELECTRON_RUN_AS_NODE
const requiredRiskWindows = env.AI07_POLICY_MODE === "multi-window"
  ? Number(env.AI07_REQUIRED_WINDOWS || "3") : 1
let desktop, backend, autofill
async function run() {
  const riskFixture = JSON.parse(
    execFileSync(
      python,
      [
        "-c",
        [
          "import json",
          "from packages.behavioral_ai.features import FEATURE_VERSION",
          "from packages.behavioral_ai.realtime.playback import synthetic_window",
          "print(json.dumps([FEATURE_VERSION, synthetic_window(1), synthetic_window(2), synthetic_window(3, impostor=True)]))",
        ].join("\n"),
      ],
      { cwd: repository, env, encoding: "utf8" }
    )
  )
  const [featureVersion, firstWindow, secondWindow, elevatedWindow] =
    riskFixture
  writeFileSync(
    calibration,
    JSON.stringify({
      report_version: 1,
      feature_version: featureVersion,
      model: { name: "standardized-rms-baseline-v1" },
      protocol: { acceptance_rule: "distance <= threshold" },
      calibration: { threshold: 2 },
    })
  )
  execFileSync(python, ["-m", "services.backend.app.database.init_db"], {
    cwd: repository,
    env,
  })
  backend = spawn(
    python,
    [
      "-m",
      "uvicorn",
      "services.backend.app.main:app",
      "--host",
      "127.0.0.1",
      "--port",
      env.HEISENBERG_LOCAL_BACKEND_PORT,
    ],
    { cwd: repository, env, stdio: ["ignore", "ignore", "pipe"] }
  )
  await new Promise((resolve, reject) => {
    const timer = setTimeout(
      () => reject(new Error("Disposable backend startup timeout")),
      10000
    )
    backend.on("error", reject)
    backend.on("exit", () => {
      clearTimeout(timer)
      reject(new Error("Backend startup failed or port occupied"))
    })
    backend.stderr.on("data", (chunk) => {
      if (chunk.toString().includes("Uvicorn running")) {
        clearTimeout(timer)
        resolve()
      }
    })
  })
  desktop = await electron.launch({ args: [entry], env })
  let page = await desktop.firstWindow()
  const errors = []
  page.on("pageerror", (error) => errors.push(error.message))
  const button = (name) => page.getByRole("button", { name, exact: true })
  const vaultRegion = () =>
    page.getByRole("region", {
      name: "Password vault",
      exact: true,
    })
  let vault = vaultRegion()
  const status = (text) =>
    vault.getByRole("status").filter({ hasText: text }).waitFor()
  const master = "test-master-only-for-smoke"
  const password = "synthetic-entry-secret"
  const updated = "updated-entry-secret"
  const durable = ["darwin", "win32"].includes(process.platform)

  await button("Vault").click()
  await page.getByRole("heading", { name: "Login", exact: true }).waitFor()
  assert.equal(
    (await page.evaluate(() => window.desktopVault.status())).code,
    "UNAUTHORIZED_SESSION"
  )
  await button("Create user and enroll device").click()
  await page.getByText(/Finish enrollment before quitting/).waitFor()
  await page.getByLabel("Display name", { exact: true }).fill("APP04 smoke")
  await button("Continue").click()
  await page
    .getByLabel("Simulated device ID", { exact: true })
    .fill("app04-smoke-device")
  await page
    .getByLabel("Finger slot", { exact: true })
    .selectOption("right_index")
  await button("Continue").click()
  await button("Start enrollment").click()
  await page
    .getByRole("status")
    .filter({ hasText: "Enrollment steps completed" })
    .waitFor()
  function trustedSessionIds() {
    const output = execFileSync(
      python,
      [
        "-c",
        [
          "import json",
          "from sqlalchemy import select",
          "from services.backend.app.database.connection import SessionLocal",
          "from services.backend.app.models import Session",
          "with SessionLocal() as db:",
          "    ids = db.scalars(select(Session.session_id).where(Session.state == 'TRUSTED')).all()",
          "    print(json.dumps(ids))",
        ].join("\n"),
      ],
      { cwd: repository, env, encoding: "utf8" }
    )
    return JSON.parse(output)
  }
  async function login() {
    const previous = new Set(trustedSessionIds())
    await button("Login").click()
    await button("Begin sign-in").click()
    await button("Simulate successful finger scan").click()
    await page
      .getByRole("heading", { name: "Dashboard", exact: true })
      .waitFor()
    await button("Vault").click()
    await button("Check vault status").click()
    const [sessionId, ...unexpected] = trustedSessionIds().filter(
      (id) => !previous.has(id)
    )
    assert.ok(
      sessionId && unexpected.length === 0,
      "Expected one new trusted session"
    )
    return sessionId
  }
  async function unlock(value) {
    await vault.getByLabel("Master password", { exact: true }).fill(value)
    await button("Unlock vault").click()
  }
  let recoverySession = await login()
  await status("No vault yet.")
  await vault.getByLabel("Master password", { exact: true }).fill(master)
  await vault
    .getByLabel("Confirm master password", { exact: true })
    .fill(master)
  await button("Create vault").click()
  await status("Vault locked.")
  await unlock("wrong-password")
  await status("Could not unlock")
  await unlock(master)
  await status("Vault unlocked.")
  await button("Add entry").click()
  const form = vault.getByRole("form", { name: "New entry" })
  await form.getByLabel("Title", { exact: true }).fill("Test website")
  await form.getByLabel("Username", { exact: true }).fill("smoke-user")
  await form.getByLabel("Password", { exact: true }).fill(password)
  const notes = "synthetic-recovery-notes"
  await form.getByLabel("Notes", { exact: true }).fill(notes)
  if (process.env.HEISENBERG_TEST_AUTOFILL === "1") {
    const { openAutofillFixture } = await import("./autofill.smoke.mjs")
    autofill = await openAutofillFixture(repository, temporary, autofillDirectory)
    await form.getByLabel("Website", { exact: true }).fill(autofill.origin)
  }
  await button("Save entry").click()
  await vault.getByText("Test website", { exact: true }).waitFor()
  assert.equal(await vault.getByText(password, { exact: false }).count(), 0)
  const summaries = await page.evaluate(() => window.desktopVault.list())
  assert.equal(summaries.ok, true)
  assert.equal("password" in summaries.result[0], false)
  if (autofill) await autofill.run("Test website", "smoke-user", password)
  await button("Reveal").click()
  await vault.getByText(password, { exact: false }).waitFor()
  await button("Lock vault").click()
  if (autofill) await autofill.checkLocked()
  await button("Check vault status").waitFor()
  assert.equal(await vault.getByText(password, { exact: false }).count(), 0)
  await button("Check vault status").click()
  await status("Vault locked.")
  await unlock(master)
  await status("Vault unlocked.")
  await button("Edit").click()
  await vault
    .getByRole("form", { name: "Edit entry" })
    .getByLabel("Password", { exact: true })
    .fill(updated)
  await button("Save entry").click()
  await button("Reveal").click()
  await vault.getByText(updated, { exact: false }).waitFor()
  const { readdirSync, readFileSync } = await import("node:fs")
  const directory = path.join(temporary, "profile", "vaults")
  const files = readdirSync(directory).filter((name) => name.endsWith(".json"))
  assert.equal(files.length, 1)
  const encrypted = readFileSync(path.join(directory, files[0]), "utf8")
  for (const secret of [master, password, updated, "smoke-user"])
    assert.equal(encrypted.includes(secret), false)

  if (durable) {
    const identity = readFileSync(
      path.join(temporary, "profile", "simulator-device.v1.enc")
    )
    assert.ok(identity.length > 0)
    assert.equal(identity.includes("private_key"), false)
    assert.equal(identity.includes("app04-smoke-device"), false)
    const firstSession = recoverySession
    const firstOwner = sessionSnapshot(firstSession)[3]
    const originalProcess = desktop.process()
    await desktop.close()
    assert.equal(originalProcess.exitCode, 0, "Electron did not quit cleanly")
    desktop = await electron.launch({ args: [entry], env })
    page = await desktop.firstWindow()
    vault = vaultRegion()
    page.on("pageerror", (error) => errors.push(error.message))
    assert.equal(
      (await page.evaluate(() => window.desktopVault.status())).code,
      "UNAUTHORIZED_SESSION"
    )
    await page.getByText(/Saved simulator found/).waitFor()
    await page.getByText("Authentication: SIGNED_OUT", { exact: true }).waitFor()
    recoverySession = await login()
    assert.notEqual(recoverySession, firstSession)
    assert.equal(sessionSnapshot(recoverySession)[3], firstOwner, "Account changed after restart")
    assert.equal((await page.evaluate(() => window.desktopVault.list())).code, "VAULT_LOCKED")
    await status("Vault locked.")
    await unlock(master)
    await status("Vault unlocked.")
    await button("Reveal").click()
    await vault.getByText(updated, { exact: false }).waitFor()
    const restored = await page.evaluate(() => window.desktopVault.list())
    assert.equal(restored.ok, true)
    assert.equal(restored.result.length, 1)
    assert.equal(restored.result[0].record_id, summaries.result[0].record_id)
    console.log("ACC-01 full restart, fresh login, same owner and encrypted entry passed.")
    assert.deepEqual(
      readdirSync(directory).filter((name) => name.endsWith(".json")),
      files
    )
  }

  function sessionSnapshot(id) {
    return JSON.parse(
      execFileSync(
        python,
        [
          "-c",
          [
            "import json, sys",
            "from services.backend.app.database.connection import SessionLocal",
            "from services.backend.app.models import Session",
            "with SessionLocal() as db:",
            "    session = db.get(Session, sys.argv[1])",
            "    print(json.dumps([session.state, session.expires_at.isoformat(), session.last_reauth_at is not None, session.user_id]))",
          ].join("\n"),
          id,
        ],
        { cwd: repository, env, encoding: "utf8" }
      )
    )
  }
  const [initialState, originalExpiry, , owner] = sessionSnapshot(recoverySession)
  assert.equal(initialState, "TRUSTED")
  await vault.getByText(notes, { exact: false }).waitFor()
  for (const window of [firstWindow, secondWindow]) {
    assert.equal(
      (await page.evaluate(() => window.liveBehavior.start("enroll", true)))
        .capture_active,
      true
    )
    const report = await page.evaluate(
      (samples) => window.liveBehavior.samples(samples),
      window
    )
    assert.equal(report.status, "enrollment_recorded")
  }
  assert.equal(
    (await page.evaluate(() => window.liveBehavior.finish())).model_ready,
    true
  )
  assert.equal(
    (await page.evaluate(() => window.liveBehavior.start("verify", true)))
      .capture_active,
    true
  )
  for (let index = 0; index < requiredRiskWindows; index++) {
    await page.evaluate(
      (samples) => window.liveBehavior.samples(samples),
      elevatedWindow
    )
    if (index + 1 < requiredRiskWindows)
      assert.equal(sessionSnapshot(recoverySession)[0], "TRUSTED")
  }
  assert.equal(sessionSnapshot(recoverySession)[0], "SUSPICIOUS")
  await page
    .getByRole("heading", { name: "Suspicious activity", exact: true })
    .waitFor()
  assert.equal(await page.getByText(updated, { exact: false }).count(), 0)
  assert.equal(await page.getByText(notes, { exact: false }).count(), 0)
  assert.equal(
    (
      await page.evaluate(
        (id) => window.desktopVault.get(id),
        summaries.result[0].record_id
      )
    ).code,
    "UNAUTHORIZED_SESSION"
  )
  await button("Start verification").click()
  await button("Confirm simulated fingerprint").waitFor()
  if (!demo) {
    if (autofill) await autofill.checkLocked()
    await button("Cancel verification").click()
    await button("Confirm simulated fingerprint").waitFor({ state: "hidden" })
    assert.equal(
      (await page.evaluate(() => window.desktopVault.status())).code,
      "UNAUTHORIZED_SESSION"
    )
    await button("Retry verification").click()
    await button("Confirm simulated fingerprint").waitFor()
    execFileSync(
      python,
      [
        "-c",
        [
          "import sys",
          "from datetime import datetime, timedelta, timezone",
          "from sqlalchemy import select",
          "from services.backend.app.database.connection import SessionLocal",
          "from services.backend.app.models import AuthChallenge",
          "with SessionLocal.begin() as db:",
          "    challenge = db.scalars(select(AuthChallenge).where(",
          "        AuthChallenge.session_id == sys.argv[1], AuthChallenge.purpose == 'reauthentication',",
          "        AuthChallenge.consumed_at.is_(None))).one()",
          "    challenge.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)",
        ].join("\n"),
        recoverySession,
      ],
      { cwd: repository, env }
    )
    await button("Confirm simulated fingerprint").click()
    await page
      .getByRole("status")
      .filter({ hasText: "The challenge expired" })
      .waitFor()
    assert.equal(sessionSnapshot(recoverySession)[0], "REAUTH_REQUIRED")
    assert.equal(
      (await page.evaluate(() => window.desktopVault.status())).code,
      "UNAUTHORIZED_SESSION"
    )
    await button("Retry verification").click()
  }
  await button("Confirm simulated fingerprint").click()
  await page
    .getByRole("status")
    .filter({ hasText: "Session authorization restored" })
    .waitFor()
  assert.deepEqual(sessionSnapshot(recoverySession), [
    "TRUSTED",
    originalExpiry,
    true,
    owner,
  ])
  assert.equal(
    (await page.evaluate(() => window.desktopVault.list())).code,
    "VAULT_LOCKED"
  )
  await button("Vault").click()
  await button("Check vault status").click()
  await status("Vault locked.")
  await unlock(master)
  await status("Vault unlocked.")
  await button("Reveal").click()
  await vault.getByText(updated, { exact: false }).waitFor()
  console.log(
    "DEV-12 real backend/device reauthentication restored the session and required a fresh vault unlock."
  )

  await button("Sign out of application").click()
  await page.getByRole("heading", { name: "Login", exact: true }).waitFor()
  await page
    .getByRole("status")
    .filter({ hasText: "Authentication: SIGNED_OUT" })
    .waitFor()
  assert.equal(await page.getByText(updated, { exact: false }).count(), 0)
  assert.equal(
    (await page.evaluate(() => window.desktopVault.status())).code,
    "UNAUTHORIZED_SESSION"
  )
  if (demo) {
    assert.deepEqual(errors, [])
    console.log("APP-07 synthetic risk, fresh fingerprint reauthentication, vault unlock and sign-out passed.")
    return
  }
  const riskSessionId = await login()
  await status("Vault locked.")
  await unlock(master)
  await status("Vault unlocked.")
  await button("Reveal").click()
  await vault.getByText(updated, { exact: false }).waitFor()
  const listed = await page.evaluate(() => window.desktopVault.list())
  assert.equal(listed.ok, true)
  const recordId = listed.result[0].record_id
  // The idle timer reconciles the app clock with system activity on every tick.
  const restoreIdleClocks = await desktop.evaluateHandle(({ powerMonitor }) => {
    const performance = process.getBuiltinModule("node:perf_hooks").performance
    const now = performance.now.bind(performance)
    const idleSeconds = 5 * 60
    const replace = (target, key, value) => {
      const original = Object.getOwnPropertyDescriptor(target, key)
      Object.defineProperty(target, key, { configurable: true, value })
      return () => {
        if (original) Object.defineProperty(target, key, original)
        else delete target[key]
      }
    }
    const restoreSystem = replace(powerMonitor, "getSystemIdleTime", () => idleSeconds)
    try {
      const restoreApp = replace(performance, "now", () => now() + idleSeconds * 1000)
      return () => {
        restoreApp()
        restoreSystem()
      }
    } catch (error) {
      restoreSystem()
      throw error
    }
  })
  try {
    await status("The vault is locked.")
    assert.equal(await page.getByText(updated, { exact: false }).count(), 0)
    assert.deepEqual(
      await page.evaluate((id) => window.desktopVault.get(id), recordId),
      {
        ok: false,
        code: "VAULT_LOCKED",
      }
    )
  } finally {
    await restoreIdleClocks.evaluate((restore) => restore())
    await restoreIdleClocks.dispose()
  }
  await page.mouse.move(100, 100)
  await button("Check vault status").click()
  await status("Vault locked.")
  await unlock(master)
  await status("Vault unlocked.")
  await button("Reveal").click()
  await vault.getByText(updated, { exact: false }).waitFor()
  execFileSync(
    python,
    [
      "-c",
      [
        "import sys",
        "from datetime import datetime, timezone",
        "from uuid import uuid4",
        "from services.backend.app.database.connection import SessionLocal",
        "from services.backend.app.models import Session",
        "from services.backend.app.behavioral_risk_service import ingest_behavioral_risk, RiskIngestResult",
        "from services.backend.app.schemas.behavioral_risk import BehavioralRiskEventRequest",
        "with SessionLocal.begin() as db:",
        "    active = db.get(Session, sys.argv[1])",
        "    assert active is not None and active.state == 'TRUSTED'",
        "    profile_id = uuid4()",
        "    for sequence in range(1, int(sys.argv[2]) + 1):",
        "        report = BehavioralRiskEventRequest(",
        "            schema_version=1, claimed_user_id=active.user_id, window_id=uuid4(),",
        "            profile_id=profile_id, sequence=sequence, observed_at=datetime.now(timezone.utc).isoformat(),",
        "            source='scoped-input', quality='scored', risk_level='elevated',",
        "        )",
        "        assert ingest_behavioral_risk(db, active, report) is RiskIngestResult.ACCEPTED",
      ].join("\n"),
      riskSessionId,
      String(requiredRiskWindows),
    ],
    { cwd: repository, env }
  )
  await page
    .getByRole("heading", { name: "Suspicious activity", exact: true })
    .waitFor()
  if (autofill) {
    await autofill.checkLocked()
    console.log("FILL-01 Chromium filled a matching form and refused a different origin, a locked vault and a restricted session.")
  }
  assert.equal(await page.getByText(updated, { exact: false }).count(), 0)
  const rejected = await page.evaluate(
    async (id) => window.desktopVault.get(id),
    recordId
  )
  assert.deepEqual(rejected, { ok: false, code: "UNAUTHORIZED_SESSION" })
  assert.equal((await page.evaluate(() => window.desktopVault.lock())).ok, true)
  await login()
  await status("Vault locked.")
  await unlock(master)
  await status("Vault unlocked.")
  execFileSync(
    python,
    [
      "-c",
      "from services.backend.app.database.connection import SessionLocal; from services.backend.app.models import Session; from sqlalchemy import update; s=SessionLocal(); s.execute(update(Session).values(state='REVOKED')); s.commit()",
    ],
    { cwd: repository, env }
  )
  await page
    .getByRole("heading", { name: "Authentication failed", exact: true })
    .waitFor()
  assert.equal(await page.getByText(updated, { exact: false }).count(), 0)
  assert.equal(
    (await page.evaluate(() => window.desktopVault.status())).code,
    "UNAUTHORIZED_SESSION"
  )
  await login()
  await status("Vault locked.")
  await unlock(master)
  await status("Vault unlocked.")
  await button("Delete").click()
  await button("Confirm delete").click()
  await vault.getByText("No entries yet.", { exact: true }).waitFor()
  if (durable) {
    await desktop.close()
    execFileSync(
      python,
      [
        "-c",
        "from services.backend.app.database.connection import SessionLocal; from services.backend.app.models import Device; from sqlalchemy import update; from datetime import datetime, timezone; s=SessionLocal(); s.execute(update(Device).values(revoked_at=datetime.now(timezone.utc))); s.commit()",
      ],
      { cwd: repository, env }
    )
    desktop = await electron.launch({ args: [entry], env })
    page = await desktop.firstWindow()
    await button("Login").click()
    await button("Begin sign-in").click()
    await page
      .getByRole("status")
      .filter({ hasText: "The backend could not accept this device" })
      .waitFor()
    assert.equal(
      (await page.evaluate(() => window.desktopVault.status())).code,
      "UNAUTHORIZED_SESSION"
    )
    console.log(
      "ACC-01 full Electron restart restored the same locked vault, and revoked-device login was denied."
    )
  }
  assert.deepEqual(errors, [])
  console.log(
    "APP-04 Electron vault create, unlock, CRUD, encrypted storage, lock and logout passed."
  )
}

try {
  await run()
} finally {
  await autofill?.close()
  await desktop?.close()
  if (backend?.pid && backend.exitCode === null && backend.signalCode === null) {
    const stopped = new Promise((resolve) => backend.once("exit", resolve))
    backend.kill()
    await stopped
  }
  if (autofillDirectory) rmSync(autofillDirectory, { recursive: true, force: true })
  rmSync(temporary, { recursive: true, force: true })
}
