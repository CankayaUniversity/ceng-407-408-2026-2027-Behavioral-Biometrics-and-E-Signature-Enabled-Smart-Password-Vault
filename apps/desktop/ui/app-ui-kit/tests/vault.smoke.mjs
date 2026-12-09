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
      "8000",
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
  const button = (name) => page.getByRole("button", { name, exact: true })
  const vault = page.getByRole("region", {
    name: "Password vault",
    exact: true,
  })
  const status = (text) =>
    vault.getByRole("status").filter({ hasText: text }).waitFor()
  const master = "test-master-only-for-smoke"
  const password = "synthetic-entry-secret"
  const updated = "updated-entry-secret"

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
  await button("Save entry").click()
  await vault.getByText("Test website", { exact: true }).waitFor()
  assert.equal(await vault.getByText(password, { exact: false }).count(), 0)
  const summaries = await page.evaluate(() => window.desktopVault.list())
  assert.equal(summaries.ok, true)
  assert.equal("password" in summaries.result[0], false)
  await button("Reveal").click()
  await vault.getByText(password, { exact: false }).waitFor()
  await button("Lock vault").click()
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
  await login()
  await status("Vault locked.")
  await unlock(master)
  await status("Vault unlocked.")
  await button("Reveal").click()
  await vault.getByText(updated, { exact: false }).waitFor()
  execFileSync(
    python,
    [
      "-c",
      "from services.backend.app.database.connection import SessionLocal; from services.backend.app.models import Session; from sqlalchemy import update; s=SessionLocal(); s.execute(update(Session).values(state='REVOKED')); s.commit()",
    ],
    { cwd: repository, env }
  )
  await page.getByRole("heading", { name: "Authentication failed", exact: true }).waitFor()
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
  assert.deepEqual(errors, [])
  console.log(
    "APP-04 Electron vault create, unlock, CRUD, encrypted storage, lock and logout passed."
  )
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
