// Real Electron and backend with a throwaway profile: after the screen is
// unlocked the session needs a fingerprint, and without one the extension is
// told to sign out the filled sites when the grace period ends.
import { _electron as electron } from "playwright"
import { spawn, execFileSync } from "node:child_process"
import { mkdtempSync, mkdirSync, readFileSync, writeFileSync, rmSync } from "node:fs"
import net from "node:net"
import path from "node:path"
import { fileURLToPath } from "node:url"
import assert from "node:assert/strict"

const kit = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..")
const repository = path.resolve(kit, "../../../..")
// A short path: Unix socket names are limited to about 100 characters.
const temporary = mkdtempSync("/tmp/hv-screen-")
const sockets = path.join(temporary, "s")
mkdirSync(sockets, { mode: 0o700 })
const python = process.env.HEISENBERG_PYTHON || path.join(repository, ".venv/bin/python")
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
  HEISENBERG_AUTOFILL_DIRECTORY: sockets,
  HEISENBERG_STEPUP_GRACE_MS: "6000",
}
delete env.ELECTRON_RUN_AS_NODE
const wait = ms => new Promise(resolve => setTimeout(resolve, ms))
async function until(check, what, limit = 10000) {
  const end = Date.now() + limit
  while (Date.now() < end) {
    if (await check()) return
    await wait(200)
  }
  throw new Error(`Timeout: ${what}`)
}
// What the browser extension asks every two seconds.
const extensionStatus = () => new Promise((resolve, reject) => {
  const name = readFileSync(path.join(sockets, "active"), "ascii")
  const client = net.createConnection(path.join(sockets, name))
  let data = ""
  client.on("connect", () => client.write('{"version":1,"action":"status"}\n'))
  client.on("data", chunk => { data += chunk })
  client.on("end", () => resolve(JSON.parse(data)))
  client.on("error", reject)
})
let desktop, backend
try {
  execFileSync(python, ["-m", "services.backend.app.database.init_db"], { cwd: repository, env })
  backend = spawn(python, ["-m", "uvicorn", "services.backend.app.main:app", "--host", "127.0.0.1",
    "--port", env.HEISENBERG_LOCAL_BACKEND_PORT], { cwd: repository, env, stdio: ["ignore", "ignore", "pipe"] })
  let ready = false
  backend.stderr.on("data", chunk => { if (chunk.toString().includes("Uvicorn running")) ready = true })
  await until(() => {
    if (backend.exitCode !== null) throw new Error("Backend startup failed or port occupied")
    return ready
  }, "backend startup")

  desktop = await electron.launch({ args: [entry], env })
  const page = await desktop.firstWindow()
  const button = name => page.getByRole("button", { name, exact: true })
  const status = text => page.getByRole("status").filter({ hasText: text })
  const power = event => desktop.evaluate(({ powerMonitor }, name) => { powerMonitor.emit(name) }, event)
  const session = async () => (await page.evaluate(() => window.desktopAuth.status())).state

  await button("Enrollment").click()
  await page.getByRole("combobox", { name: /^Service/ }).selectOption("local")
  await page.getByLabel("Display name", { exact: true }).fill("Screen smoke")
  await button("Continue").click()
  await page.getByLabel("Simulated device ID", { exact: true }).fill("screen-smoke-device")
  await page.getByLabel("Finger slot", { exact: true }).selectOption("right_index")
  await button("Continue").click()
  await button("Start enrollment").click()
  await status("Enrollment steps completed").waitFor()
  await button("Login").click()
  await button("Begin sign-in").click()
  await button("Simulate successful finger scan").click()
  await status("Session: TRUSTED").waitFor()
  const before = await extensionStatus()
  assert.equal(before.state, "trusted")

  // Locking alone does not end the session.
  await power("lock-screen")
  await wait(2500)
  assert.equal((await extensionStatus()).state, "trusted")

  // Unlocking asks for a fingerprint. The filled sites stay open for now.
  await power("unlock-screen")
  await until(async () => (await extensionStatus()).state === "restricted", "fingerprint request")
  assert.equal((await extensionStatus()).restrictionId, before.restrictionId)

  // A fingerprint in time brings the session back and counts nothing.
  await button("Start verification").click()
  await button("Confirm simulated fingerprint").click()
  await until(async () => (await extensionStatus()).state === "trusted", "recovery")
  await wait(7000)
  const recovered = await extensionStatus()
  assert.equal(recovered.state, "trusted")
  assert.equal(recovered.restrictionId, before.restrictionId)

  // The same after sleep, this time nobody scans: the sites are signed out.
  await power("suspend")
  await power("lock-screen")
  await power("resume")
  await wait(1500)
  assert.equal((await extensionStatus()).state, "trusted")
  await power("unlock-screen")
  await until(async () => (await extensionStatus()).state === "restricted", "second request")
  await until(async () => (await extensionStatus()).restrictionId === before.restrictionId + 1, "sign-out of the sites")
  assert.notEqual(await session(), "TRUSTED")
  console.log("screen lock smoke ok")
} catch (error) {
  await (await desktop?.firstWindow())?.screenshot({ path: path.join(temporary, "failure.png") }).catch(() => {})
  console.error(`Failure artifacts: ${temporary}`)
  throw error
} finally {
  await desktop?.close().catch(() => {})
  backend?.kill()
  if (!process.exitCode) for (const name of ["profile", "s", "launch.cjs", "backend.db"])
    rmSync(path.join(temporary, name), { recursive: true, force: true })
}
