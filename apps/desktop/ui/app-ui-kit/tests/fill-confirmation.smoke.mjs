// Real Electron and backend with a throwaway profile: with the setting on, a fill
// waits for a fingerprint, and the vault and the session stay open afterwards.
import { _electron as electron } from "playwright"
import { spawn, execFileSync } from "node:child_process"
import { existsSync, mkdtempSync, mkdirSync, readFileSync, writeFileSync, rmSync } from "node:fs"
import path from "node:path"
import { fileURLToPath } from "node:url"
import assert from "node:assert/strict"

const kit = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..")
const repository = path.resolve(kit, "../../../..")
// A short path: Unix socket names are limited to about 100 characters.
const temporary = mkdtempSync("/tmp/hv-fill-")
const sockets = path.join(temporary, "s")
const profile = path.join(temporary, "profile")
const setting = path.join(profile, "fill-confirmation.json")
mkdirSync(sockets, { mode: 0o700 })
mkdirSync(profile, { mode: 0o700 })
writeFileSync(setting, '{"enabled":true}')
const python = process.env.HEISENBERG_PYTHON || path.join(repository, ".venv/bin/python")
const entry = path.join(temporary, "launch.cjs")
// The menu is native, so keep the last template to be able to click an item.
writeFileSync(entry, `const {app,Menu}=require("electron");app.setPath("userData",${JSON.stringify(profile)});
const build=Menu.buildFromTemplate.bind(Menu);Menu.buildFromTemplate=t=>{if(t[0]?.label==="Heisenberg Vault")globalThis.trayMenu=t;return build(t)};
require(${JSON.stringify(path.join(kit, "electron/main.cjs"))});`)
const env = {
  ...process.env,
  HEISENBERG_PYTHON: python,
  DATABASE_URL: `sqlite:///${path.join(temporary, "backend.db")}`,
  HEISENBERG_LOCAL_BACKEND_PORT: process.env.HEISENBERG_LOCAL_BACKEND_PORT || "8000",
  HEISENBERG_AUTOFILL_DIRECTORY: sockets,
}
delete env.ELECTRON_RUN_AS_NODE
const wait = ms => new Promise(resolve => setTimeout(resolve, ms))
async function until(check, what, limit = 10000) {
  const end = Date.now() + limit
  while (Date.now() < end) {
    if (await check()) return
    await wait(100)
  }
  throw new Error(`Timeout: ${what}`)
}
// Speak to the real native host, exactly as the browser does.
const host = path.join(repository, "apps/browser-extension/native_host.py")
const ask = request => new Promise((resolve, reject) => {
  const body = Buffer.from(JSON.stringify({ version: 1, ...request }))
  const header = Buffer.alloc(4)
  header.writeUInt32LE(body.length)
  const child = spawn(python, [host], { env, stdio: ["pipe", "pipe", "ignore"] })
  const chunks = []
  child.stdout.on("data", chunk => chunks.push(chunk))
  child.on("error", reject)
  child.on("close", () => { try { resolve(JSON.parse(Buffer.concat(chunks).subarray(4))) } catch (error) { reject(error) } })
  child.stdin.end(Buffer.concat([header, body]))
})
const origin = "http://127.0.0.1:8765"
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
  await button("Enrollment").click()
  await page.getByRole("combobox", { name: /^Service/ }).selectOption("local")
  await page.getByLabel("Display name", { exact: true }).fill("Fill smoke")
  await button("Continue").click()
  await page.getByLabel("Simulated device ID", { exact: true }).fill("fill-smoke-device")
  await page.getByLabel("Finger slot", { exact: true }).selectOption("right_index")
  await button("Continue").click()
  await button("Start enrollment").click()
  await status("Enrollment steps completed").waitFor()
  await button("Login").click()
  await button("Begin sign-in").click()
  await button("Simulate successful finger scan").click()
  await status("Session: TRUSTED").waitFor()
  const created = await page.evaluate(() => window.desktopVault.create("Synthetic-Master-Pass-123"))
  assert.equal(created.ok, true, created.code)
  const unlocked = await page.evaluate(() => window.desktopVault.unlock("Synthetic-Master-Pass-123"))
  assert.equal(unlocked.ok, true, unlocked.code)
  const added = await page.evaluate(url => window.desktopVault.add({
    title: "Smoke login", username: "smoke-user", password: "synthetic-pass", url, notes: "",
  }), origin + "/login")
  assert.equal(added.ok, true, added.code)

  const prompts = () => desktop.windows().filter(item => item.url().endsWith("fill-prompt.html"))
  const startFill = async () => {
    const list = await ask({ action: "list", origin })
    assert.equal(list.ok, true, list.code)
    assert.equal(list.confirm, true)
    assert.equal(prompts().length, 0)
    const reply = ask({ action: "fill", origin, ticket: list.ticket, record_id: list.entries[0].record_id })
    await until(() => prompts().length === 1, "fingerprint window")
    const prompt = prompts()[0]
    await prompt.getByText("Login: Smoke login").waitFor()
    return { prompt, reply }
  }
  const trusted = async () => {
    assert.equal((await page.evaluate(() => window.desktopAuth.status())).state, "TRUSTED")
    assert.equal((await page.evaluate(() => window.desktopVault.list())).ok, true, "the vault stays open")
    assert.equal((await ask({ action: "status" })).restrictionId, 0)
  }

  // Slower than the ten seconds other requests get: a person may need the time.
  const slow = await startFill()
  if (process.env.HEISENBERG_SMOKE_SCREENSHOT) await slow.prompt.screenshot({ path: process.env.HEISENBERG_SMOKE_SCREENSHOT })
  await wait(11000)
  await slow.prompt.getByRole("button", { name: /Scan fingerprint/ }).click()
  const filled = await slow.reply
  assert.equal(filled.ok, true, filled.code)
  assert.equal(filled.password, "synthetic-pass")
  await until(() => prompts().length === 0, "window closed")
  await trusted()

  const refused = await startFill()
  await refused.prompt.getByRole("button", { name: "Cancel" }).click()
  assert.deepEqual(await refused.reply, { ok: false, code: "CONFIRMATION_DECLINED" })
  await trusted()

  // Turning the setting off takes a fingerprint as well.
  const toggle = () => desktop.evaluate(() => {
    globalThis.trayMenu.find(item => item.label === "Ask for a fingerprint before every fill").click()
  })
  const enabled = () => JSON.parse(readFileSync(setting, "utf8")).enabled
  await toggle()
  await until(() => prompts().length === 1, "setting window")
  await prompts()[0].getByRole("button", { name: "Cancel" }).click()
  await until(() => prompts().length === 0, "setting window closed")
  assert.equal(enabled(), true)
  await toggle()
  await until(() => prompts().length === 1, "setting window")
  await prompts()[0].getByRole("button", { name: /Scan fingerprint/ }).click()
  await until(() => enabled() === false, "setting off")
  const list = await ask({ action: "list", origin })
  assert.equal("confirm" in list, false)
  const direct = await ask({ action: "fill", origin, ticket: list.ticket, record_id: list.entries[0].record_id })
  assert.equal(direct.password, "synthetic-pass")
  assert.equal(prompts().length, 0)
  await toggle()
  await until(() => enabled() === true, "setting on again")
  assert.ok(existsSync(setting))
  console.log("fill confirmation smoke ok")
} catch (error) {
  process.exitCode = 1
  console.error(error)
} finally {
  await desktop?.close().catch(() => {})
  backend?.kill()
  rmSync(temporary, { recursive: true, force: true })
}
