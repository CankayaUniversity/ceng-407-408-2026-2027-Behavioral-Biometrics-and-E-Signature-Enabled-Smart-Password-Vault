// Real local backend, enrolled simulator, Electron and measured keyboard events.
import { _electron as electron } from "playwright"
import { spawn, execFileSync } from "node:child_process"
import { mkdtempSync, writeFileSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import path from "node:path"
import { fileURLToPath } from "node:url"
import assert from "node:assert/strict"
const kit = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..")
const repository = path.resolve(kit, "../../../..")
const temporary = mkdtempSync(path.join(tmpdir(), "heisenberg-live-ui-"))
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
  await page
    .getByRole("button", { name: "Create user and enroll device" })
    .click()
  await page.getByLabel("Display name", { exact: true }).fill("Live AI smoke")
  await page.getByRole("button", { name: "Continue", exact: true }).click()
  await page
    .getByLabel("Simulated device ID", { exact: true })
    .fill("live-smoke-device")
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
  await page
    .getByRole("button", { name: "Security Status", exact: true })
    .click()
  const panel = page.getByRole("region", {
    name: "Live behavioral verification",
    exact: true,
  })
  assert.equal(
    await panel
      .getByRole("button", { name: "Start enrollment recording" })
      .isDisabled(),
    true
  )
  await page.getByRole("button", { name: "Login", exact: true }).click()
  await page.getByRole("button", { name: "Begin sign-in", exact: true }).click()
  await page
    .getByRole("button", { name: "Simulate failed finger scan", exact: true })
    .click()
  await page
    .getByRole("status")
    .filter({ hasText: "Authentication: FAILED" })
    .waitFor()
  await page.getByRole("button", { name: "Begin sign-in", exact: true }).click()
  await page
    .getByRole("button", {
      name: "Simulate successful finger scan",
      exact: true,
    })
    .click()
  await page.getByRole("heading", { name: "Dashboard", exact: true }).waitFor()
  await page
    .getByRole("button", { name: "Security Status", exact: true })
    .click()
  await panel
    .getByRole("status")
    .filter({ hasText: "Session: signed-in" })
    .waitFor()
  await panel.getByRole("checkbox").check()
  const area = panel.getByRole("textbox", { name: "Timing practice area" })
  async function typeWindow() {
    for (const key of ["Enter", "Backspace", "Delete", "Shift+Digit2"]) {
      await page.keyboard.press(key, { delay: 20 })
    }
    const counter = panel.getByText(/Valid presses in this recording: \d+/)
    assert.match(
      await counter.innerText(),
      /Valid presses in this recording: 5;/
    )
    for (let i = 0; i < 95; i++)
      await page.keyboard.press(i % 2 ? "a" : "b", { delay: 12 })
    // The collector intentionally drops zero-duration/repeated/lost events.
    // Complete a valid 100-press window rather than assuming every OS event qualifies.
    for (let retry = 0; retry < 5; retry++) {
      const count = Number(
        (await counter.innerText()).match(
          /Valid presses in this recording: (\d+)/
        )?.[1]
      )
      if (count >= 100) break
      await page.keyboard.press("c", { delay: 20 })
    }
  }
  for (let session = 1; session <= 2; session++) {
    await panel
      .getByRole("button", { name: "Start enrollment recording" })
      .click()
    await area.focus()
    await typeWindow()
    await panel
      .getByRole("status")
      .filter({ hasText: `pending enrollment recordings: ${session}` })
      .waitFor()
    await panel
      .getByRole("status")
      .filter({ hasText: "collection: paused" })
      .waitFor()
    assert.equal(
      await area.innerText(),
      "Start a recording to enable this area."
    )
  }
  await panel.getByRole("button", { name: "Save profile", exact: true }).click()
  await panel
    .getByRole("status")
    .filter({ hasText: "Profile: ready" })
    .waitFor()
  await panel.getByRole("button", { name: "Start live verification" }).click()
  await area.focus()
  await typeWindow()
  const score = panel.getByRole("region", {
    name: "Latest completed verification",
  })
  await score.waitFor()
  assert.match(await score.innerText(), /Distance \d/)
  await page.screenshot({
    path: path.join(temporary, "live-verification.png"),
    fullPage: true,
  })
  // Moving focus outside the scope pauses immediately; no secret field is sampled.
  await panel.getByRole("checkbox").focus()
  await panel
    .getByRole("status")
    .filter({ hasText: "collection: paused" })
    .waitFor()
  assert.match(await score.innerText(), /Distance \d/)
  const comparison = panel.getByRole("region", { name: "Score comparison" })
  await comparison
    .getByRole("button", { name: "Save as profile owner" })
    .click()
  await comparison.getByText(/Median .*1 window/).waitFor()
  if (
    !(await comparison
      .getByRole("button", { name: "Save as guest" })
      .isDisabled())
  ) {
    throw new Error("A window must not be saved twice")
  }
  await panel
    .getByRole("button", { name: "Delete my behavioral profile" })
    .click()
  await panel
    .getByRole("status")
    .filter({ hasText: "Profile: not ready" })
    .waitFor()
  assert.equal(
    await panel
      .getByRole("button", { name: "Start live verification" })
      .isDisabled(),
    true
  )
  await panel.getByRole("checkbox").uncheck()
  await panel
    .getByRole("status")
    .filter({ hasText: "Session: not signed-in" })
    .waitFor()
  const states = execFileSync(
    python,
    [
      "-c",
      "from services.backend.app.database.connection import SessionLocal; from services.backend.app.models import Session; from sqlalchemy import select; s=SessionLocal(); print(','.join(s.scalars(select(Session.state)).all()))",
    ],
    { cwd: repository, env }
  ).toString()
  assert.match(states, /REVOKED/)
  assert.deepEqual(errors, [])
  console.log(
    `Real signed login + scoped keyboard + enrollment + verification + deletion/logout passed. Screenshot: ${temporary}/live-verification.png`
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
