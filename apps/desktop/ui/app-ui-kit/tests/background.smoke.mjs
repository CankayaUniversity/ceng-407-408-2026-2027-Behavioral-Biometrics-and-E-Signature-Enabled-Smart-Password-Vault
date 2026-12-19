// Real Electron with a throwaway profile: closing the window keeps the app alive.
import { _electron as electron } from "playwright"
import { mkdtempSync, writeFileSync, rmSync, existsSync } from "node:fs"
import { tmpdir } from "node:os"
import path from "node:path"
import { fileURLToPath } from "node:url"
import assert from "node:assert/strict"

const kit = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..")
const temporary = mkdtempSync(path.join(tmpdir(), "heisenberg-background-"))
const entry = path.join(temporary, "launch.cjs")
writeFileSync(
  entry,
  `const {app}=require("electron");app.setPath("userData",${JSON.stringify(path.join(temporary, "profile"))});require(${JSON.stringify(path.join(kit, "electron/main.cjs"))});`
)
const env = { ...process.env }
delete env.ELECTRON_RUN_AS_NODE
let desktop
try {
  assert.ok(existsSync(path.join(kit, "apps/web/dist/index.html")), "build the web app first")
  desktop = await electron.launch({ args: [entry], env })
  const page = await desktop.firstWindow()
  await page.waitForLoadState("domcontentloaded")
  const state = () => desktop.evaluate(({ BrowserWindow }) => {
    const windows = BrowserWindow.getAllWindows()
    return { count: windows.length, visible: windows.some(w => w.isVisible()) }
  })
  for (let i = 0; i < 50 && !(await state()).visible; i++) await new Promise(resolve => setTimeout(resolve, 100))
  assert.deepEqual(await state(), { count: 1, visible: true })

  // Close the window. The app, and its window object, must survive hidden.
  await desktop.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].close())
  await new Promise(resolve => setTimeout(resolve, 500))
  assert.deepEqual(await state(), { count: 1, visible: false })

  // Reopening (menu bar click or Dock icon) shows the same window again.
  await desktop.evaluate(({ app }) => app.emit("activate"))
  await new Promise(resolve => setTimeout(resolve, 300))
  assert.deepEqual(await state(), { count: 1, visible: true })

  // Quitting is still possible and really ends the app.
  const closed = new Promise(resolve => desktop.process().once("exit", resolve))
  await desktop.evaluate(({ app }) => app.quit())
  await Promise.race([closed, new Promise((_, reject) => setTimeout(() => reject(new Error("app did not quit")), 10000))])
  desktop = null
  console.log("background smoke ok")
} finally {
  await desktop?.close().catch(() => {})
  rmSync(temporary, { recursive: true, force: true })
}
