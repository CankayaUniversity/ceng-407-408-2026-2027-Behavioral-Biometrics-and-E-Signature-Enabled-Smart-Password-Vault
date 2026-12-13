// APP-03: isolated real backend, enrolled simulator and Electron login lifecycle.
import { _electron as electron } from "playwright"
import { spawn, execFileSync } from "node:child_process"
import { mkdtempSync, writeFileSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import path from "node:path"
import { fileURLToPath } from "node:url"
import assert from "node:assert/strict"
const kit = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..")
const repository = path.resolve(kit, "../../../..")
const temporary = mkdtempSync(path.join(tmpdir(), "heisenberg-login-ui-"))
const python =
  process.env.HEISENBERG_PYTHON ||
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
  HEISENBERG_PYTHON: python,
  DATABASE_URL: `sqlite:///${path.join(temporary, "backend.db")}`,
  HEISENBERG_LOCAL_BACKEND_PORT: process.env.HEISENBERG_LOCAL_BACKEND_PORT || "8000",
}
delete env.ELECTRON_RUN_AS_NODE
let desktop, backend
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
  const page = await desktop.firstWindow()
  const errors = []
  page.on("pageerror", (error) => errors.push(error.message))
  await page
    .getByRole("button", { name: "Explore demo workspace", exact: true })
    .click()
  await page
    .getByRole("heading", { name: "Demo Preview", exact: true })
    .waitFor()
  await page.getByRole("button", { name: "Dashboard", exact: true }).click()
  await page.getByRole("heading", { name: "Login", exact: true }).waitFor()
  await page.getByRole("button", { name: "Begin sign-in", exact: true }).click()
  await page
    .getByRole("status")
    .filter({ hasText: "Complete local user and device enrollment" })
    .waitFor()
  await page
    .getByRole("button", { name: "Create user and enroll device", exact: true })
    .click()
  // Mock enrollment must not produce a private signing device or session.
  await page.getByRole("combobox", { name: /^Service/ }).selectOption("mock")
  await page.getByLabel("Display name", { exact: true }).fill("Mock login attempt")
  await page.getByRole("button", { name: "Continue", exact: true }).click()
  await page.getByLabel("Simulated device ID", { exact: true }).fill("mock-login-device")
  await page.getByRole("button", { name: "Continue", exact: true }).click()
  await page.getByRole("button", { name: "Start enrollment", exact: true }).click()
  await page.getByRole("status").filter({ hasText: "Enrollment steps completed" }).waitFor()
  await page.getByRole("button", { name: "Login", exact: true }).click()
  await page.getByRole("button", { name: "Begin sign-in", exact: true }).click()
  await page.getByRole("status").filter({ hasText: "Complete local user and device enrollment" }).waitFor()
  await page.getByRole("button", { name: "Enrollment", exact: true }).click()
  await page.getByRole("button", { name: "Start a new enrollment", exact: true }).click()
  await page.getByRole("combobox", { name: /^Service/ }).selectOption("local")
  await page.getByLabel("Display name", { exact: true }).fill("APP03 smoke")
  await page.getByRole("button", { name: "Continue", exact: true }).click()
  await page
    .getByLabel("Simulated device ID", { exact: true })
    .fill("app03-smoke-device")
  await page
    .getByLabel("Finger slot", { exact: true })
    .selectOption("right_index")
  await page.getByRole("button", { name: "Continue", exact: true }).click()
  await page
    .getByRole("button", { name: "Start enrollment", exact: true })
    .click()
  await page
    .getByRole("status")
    .filter({ hasText: "Enrollment steps completed" })
    .waitFor()
  await page.getByRole("button", { name: "Login", exact: true }).click()
  async function begin() {
    await page
      .getByRole("button", { name: "Begin sign-in", exact: true })
      .click()
    await page
      .getByRole("status")
      .filter({ hasText: "Authentication: AUTH_PENDING" })
      .waitFor()
  }
  // Leaving Login cancels a pending attempt; preview cannot complete it later.
  await begin()
  await page.getByRole("button", { name: "Explore demo workspace", exact: true }).click()
  await page.getByRole("heading", { name: "Demo Preview", exact: true }).waitFor()
  await page.getByRole("button", { name: "Dashboard", exact: true }).click()
  await page.getByRole("heading", { name: "Login", exact: true }).waitFor()
  await begin()
  assert.equal(
    await page
      .getByRole("button", { name: "Begin sign-in", exact: true })
      .isDisabled(),
    true
  )
  await page
    .getByRole("button", { name: "Simulate failed finger scan", exact: true })
    .click()
  await page
    .getByRole("status")
    .filter({ hasText: "Authentication: FAILED" })
    .waitFor()
  assert.equal(
    await page.getByRole("heading", { name: "Dashboard", exact: true }).count(),
    0
  )
  await begin()
  execFileSync(
    python,
    [
      "-c",
      "from datetime import datetime,timedelta,timezone; from services.backend.app.database.connection import SessionLocal; from services.backend.app.models import AuthChallenge; from sqlalchemy import update; s=SessionLocal(); s.execute(update(AuthChallenge).values(expires_at=datetime.now(timezone.utc)-timedelta(seconds=1))); s.commit()",
    ],
    { cwd: repository, env }
  )
  await page
    .getByRole("button", {
      name: "Simulate successful finger scan",
      exact: true,
    })
    .click()
  await page
    .getByRole("status")
    .filter({ hasText: "Authentication: EXPIRED" })
    .waitFor()
  await begin()
  await page
    .getByRole("button", {
      name: "Simulate successful finger scan",
      exact: true,
    })
    .click()
  await page.getByRole("heading", { name: "Dashboard", exact: true }).waitFor()
  await page
    .getByRole("status")
    .filter({ hasText: "Session: TRUSTED" })
    .waitFor()
  const snapshot = await page.evaluate(() => window.desktopAuth.status())
  assert.equal(snapshot.state, "TRUSTED")
  for (const field of [
    "access_token",
    "session_id",
    "user_id",
    "challenge_id",
    "signature",
  ])
    assert.equal(field in snapshot, false)
  await page
    .getByRole("button", { name: "Security Status", exact: true })
    .click()
  await page
    .getByRole("region", { name: "Live behavioral verification", exact: true })
    .getByRole("status")
    .filter({ hasText: "Session: signed-in" })
    .waitFor()
  await page.getByRole("button", { name: "Dashboard", exact: true }).click()
  await page.getByRole("heading", { name: "Dashboard", exact: true }).waitFor()
  assert.equal(
    await page
      .getByRole("button", { name: "Dashboard", exact: true })
      .getAttribute("aria-current"),
    "page"
  )
  await page.screenshot({
    path: path.join(temporary, "desktop-login.png"),
    fullPage: true,
    animations: "disabled",
  })
  await page
    .getByRole("button", { name: "Sign out of application", exact: true })
    .click()
  await page.getByRole("heading", { name: "Login", exact: true }).waitFor()
  assert.equal(
    await page.getByRole("heading", { name: "Dashboard", exact: true }).count(),
    0
  )
  await begin()
  await page
    .getByRole("button", {
      name: "Simulate successful finger scan",
      exact: true,
    })
    .click()
  await page.getByRole("heading", { name: "Dashboard", exact: true }).waitFor()
  // A real backend revocation must remove the protected view on status refresh.
  execFileSync(
    python,
    [
      "-c",
      "from services.backend.app.database.connection import SessionLocal; from services.backend.app.models import Session; from sqlalchemy import update; s=SessionLocal(); s.execute(update(Session).values(state='REVOKED')); s.commit()",
    ],
    { cwd: repository, env }
  )
  await page.getByRole("heading", { name: "Authentication failed", exact: true }).waitFor()
  await page.getByRole("button", { name: "Go to sign-in", exact: true }).click()
  await begin()
  await page
    .getByRole("button", {
      name: "Simulate successful finger scan",
      exact: true,
    })
    .click()
  await page.getByRole("heading", { name: "Dashboard", exact: true }).waitFor()
  await page.reload()
  await page.getByRole("heading", { name: "Login", exact: true }).waitFor()
  await page.getByRole("button", { name: "Begin sign-in", exact: true }).click()
  await page
    .getByRole("status")
    .filter({ hasText: ["darwin", "win32"].includes(process.platform)
      ? "Authentication: AUTH_PENDING"
      : "Complete local user and device enrollment" })
    .waitFor()
  assert.equal(
    await page.getByRole("heading", { name: "Dashboard", exact: true }).count(),
    0
  )
  assert.deepEqual(errors, [])
  console.log(
    `APP-03 real backend + Electron login, failed/expired attempts, preview guard, shared session, logout, revocation and restart passed. Screenshot: ${temporary}/desktop-login.png`
  )
} catch (error) {
  if (desktop)
    await (
      await desktop.firstWindow()
    ).screenshot({ path: path.join(temporary, "failure.png"), fullPage: true })
  console.error(`Failure artifacts: ${temporary}`)
  throw error
} finally {
  await desktop?.close()
  backend?.kill()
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
