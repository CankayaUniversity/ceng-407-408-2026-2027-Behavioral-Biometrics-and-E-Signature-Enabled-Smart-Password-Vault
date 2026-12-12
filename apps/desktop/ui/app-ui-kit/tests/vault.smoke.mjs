// APP-04: isolated real backend, enrolled simulator and Electron login lifecycle.
import { _electron as electron } from "playwright"
import { spawn, execFileSync } from "node:child_process"
import { mkdtempSync, writeFileSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import path from "node:path"
import { fileURLToPath } from "node:url"
import assert from "node:assert/strict"
const kit = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..")
const repository = path.resolve(kit, "../../../..")
const temporary = mkdtempSync(path.join(tmpdir(), "aegis-vault-ui-"))
const autofillDirectory = process.env.AEGIS_TEST_AUTOFILL === "1"
  ? mkdtempSync("/tmp/aegis-fill-smoke-") : null
const python =
  process.env.AEGIS_PYTHON ||
  path.join(
    repository,
    ".venv",
    process.platform === "win32" ? "Scripts/python.exe" : "bin/python"
  )
const entry = path.join(temporary, "launch.cjs")
writeFileSync(
  entry,
  `const {app}=require("electron");app.setPath("userData",${JSON.stringify(path.join(temporary, "profile"))});require(${JSON.stringify(path.join(kit, "electron/main.cjs"))});`
)
const env = {
  ...process.env,
  AEGIS_PYTHON: python,
  DATABASE_URL: `sqlite:///${path.join(temporary, "backend.db")}`,
  AEGIS_LOCAL_BACKEND_PORT: process.env.AEGIS_LOCAL_BACKEND_PORT || "8000",
  ...(autofillDirectory ? { AEGIS_AUTOFILL_DIRECTORY: autofillDirectory } : {}),
}
delete env.ELECTRON_RUN_AS_NODE
let desktop, backend, autofill
try {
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
      env.AEGIS_LOCAL_BACKEND_PORT,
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
    await button("Login").click()
    await button("Begin sign-in").click()
    await button("Simulate successful finger scan").click()
    await page
      .getByRole("heading", { name: "Dashboard", exact: true })
      .waitFor()
    await button("Vault").click()
    await button("Check vault status").click()
  }
  async function unlock(value) {
    await vault.getByLabel("Master password", { exact: true }).fill(value)
    await button("Unlock vault").click()
  }
  await login()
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
  if (process.env.AEGIS_TEST_AUTOFILL === "1") {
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
    await desktop.close()
    desktop = await electron.launch({ args: [entry], env })
    page = await desktop.firstWindow()
    vault = vaultRegion()
    page.on("pageerror", (error) => errors.push(error.message))
    assert.equal(
      (await page.evaluate(() => window.desktopVault.status())).code,
      "UNAUTHORIZED_SESSION"
    )
    await login()
    await status("Vault locked.")
    await unlock(master)
    await status("Vault unlocked.")
    await button("Reveal").click()
    await vault.getByText(updated, { exact: false }).waitFor()
    assert.deepEqual(
      readdirSync(directory).filter((name) => name.endsWith(".json")),
      files
    )
  }

  execFileSync(
    python,
    ["-c", `
from services.backend.app.database.connection import SessionLocal
from services.backend.app.models import Session
from sqlalchemy import update
with SessionLocal.begin() as db:
    db.execute(update(Session).where(Session.state == "TRUSTED").values(state="SUSPICIOUS"))
`],
    { cwd: repository, env }
  )
  await button("Security Status").click()
  await button("Start verification").click()
  await button("Confirm simulated fingerprint").waitFor()
  await button("Cancel verification").click()
  await button("Confirm simulated fingerprint").waitFor({ state: "hidden" })
  assert.equal((await page.evaluate(() => window.desktopVault.status())).code, "UNAUTHORIZED_SESSION")
  await button("Retry verification").click()
  await button("Confirm simulated fingerprint").click()
  await page.getByRole("status").filter({ hasText: "Session authorization restored" }).waitFor()
  await button("Vault").click()
  await button("Check vault status").click()
  await status("Vault locked.")
  await unlock(master)
  await status("Vault unlocked.")
  await button("Reveal").click()
  await vault.getByText(updated, { exact: false }).waitFor()
  console.log("DEV-12 real backend/device reauthentication restored the session and required a fresh vault unlock.")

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
  const previousSessions = new Set(trustedSessionIds())
  await login()
  const newSessions = trustedSessionIds().filter((id) => !previousSessions.has(id))
  assert.equal(newSessions.length, 1, "Expected one trusted session from this login")
  const [riskSessionId] = newSessions
  await status("Vault locked.")
  await unlock(master)
  await status("Vault unlocked.")
  await button("Reveal").click()
  await vault.getByText(updated, { exact: false }).waitFor()
  const listed = await page.evaluate(() => window.desktopVault.list())
  assert.equal(listed.ok, true)
  const recordId = listed.result[0].record_id
  // Advance the native clock. The actual VLT-06 timer must retire the idle worker.
  await desktop.evaluate(() => {
    const performance = process.getBuiltinModule("node:perf_hooks").performance
    const now = performance.now.bind(performance)
    Object.defineProperty(performance, "now", {
      configurable: true,
      value: () => now() + 5 * 60 * 1000,
    })
  })
  await status("The vault is locked.")
  assert.equal(await page.getByText(updated, { exact: false }).count(), 0)
  assert.deepEqual(
    await page.evaluate((id) => window.desktopVault.get(id), recordId),
    {
      ok: false,
      code: "VAULT_LOCKED",
    }
  )
  await desktop.evaluate(() => {
    delete process.getBuiltinModule("node:perf_hooks").performance.now
  })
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
        "    report = BehavioralRiskEventRequest(",
        "        schema_version=1, claimed_user_id=active.user_id, window_id=uuid4(),",
        "        profile_id=uuid4(), sequence=1, observed_at=datetime.now(timezone.utc).isoformat(),",
        "        source='scoped-input', quality='scored', risk_level='elevated',",
        "    )",
        "    assert ingest_behavioral_risk(db, active, report) is RiskIngestResult.ACCEPTED",
      ].join("\n"),
      riskSessionId,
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
} finally {
  await autofill?.close()
  await desktop?.close()
  backend?.kill()
  if (autofillDirectory) rmSync(autofillDirectory, { recursive: true, force: true })
  for (const name of [
    "profile",
    "backend.db",
    "backend.db-journal",
    "backend.db-wal",
    "backend.db-shm",
    "launch.cjs",
  ])
    rmSync(path.join(temporary, name), { recursive: true, force: true })
}
