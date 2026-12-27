// Shared fixture for the extension's browser tests: a Chromium profile with the unpacked
// extension, a disposable native host and two local sites on different origins.
import { chromium } from "playwright"
import assert from "node:assert/strict"
import { createHash, generateKeyPairSync } from "node:crypto"
import { chmodSync, cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import http from "node:http"
import os from "node:os"
import path from "node:path"
import { fileURLToPath } from "node:url"

const repository = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../../../../..")
const source = path.join(repository, "apps/browser-extension")
const demoDirectory = path.join(source, "demo")

export const login = { record_id: "r1", title: "Demo account", username: "demo-user", password: "synthetic-pass-1" }

const pages = {
  "/hidden": `<form method="post"><input name="u" autocomplete="username"><input type="password" name="p" style="display:none"></form><input id="plain">`,
  "/frame": `<iframe id="f" src="/"></iframe>`,
  "/script-focus": `<form method="post"><input id="u" autocomplete="username"><input id="p" type="password"></form>
    <script>document.getElementById("u").focus(); document.getElementById("u").click(); document.getElementById("u").dispatchEvent(new MouseEvent("click", {bubbles: true}))</script>`,
  // Like a page that keeps its own state: every input event writes that state back to all fields.
  "/controlled": `<form method="post"><label>Username <input name="u" autocomplete="username"></label><label>Password <input type="password" name="p"></label></form>
    <script>const state = { u: "", p: "" }; const form = document.forms[0]
    form.addEventListener("input", event => { state[event.target.name] = event.target.value; for (const name of ["u", "p"]) form.elements[name].value = state[name] })</script>`,
  "/navigate-away": `<form method="post"><input id="u" autocomplete="username"><input id="p" type="password"></form>`,
}

function serve() {
  return new Promise((resolve, reject) => {
    const server = http.createServer((request, response) => {
      const route = new URL(request.url, "http://x").pathname
      let body = pages[route]
      const file = route === "/" ? "index.html" : route.slice(1)
      if (body === undefined && /^[a-z-]+\.html$/.test(file) && existsSync(path.join(demoDirectory, file)))
        body = readFileSync(path.join(demoDirectory, file))
      if (body === undefined) body = readFileSync(path.join(demoDirectory, "index.html"))
      response.writeHead(200, { "Content-Type": "text/html" })
      response.end(body)
    })
    server.once("error", reject)
    server.listen(0, "127.0.0.1", () => resolve(server))
  })
}

export async function startFixture() {
  const temporary = mkdtempSync(path.join(os.tmpdir(), "heisenberg-ext-"))
  const statePath = path.join(temporary, "state.json")
  const logPath = path.join(temporary, "host.log")
  const profile = path.join(temporary, "profile")
  const extension = path.join(temporary, "extension")
  cpSync(path.join(source, "chromium"), extension, { recursive: true })
  const { publicKey } = generateKeyPairSync("rsa", { modulusLength: 2048 })
  const key = publicKey.export({ type: "spki", format: "der" })
  const extensionId = createHash("sha256").update(key).digest("hex").slice(0, 32)
    .replace(/[0-9a-f]/g, digit => String.fromCharCode(97 + parseInt(digit, 16)))
  const manifestPath = path.join(extension, "manifest.json")
  writeFileSync(manifestPath, JSON.stringify({ ...JSON.parse(readFileSync(manifestPath, "utf8")), key: key.toString("base64") }))
  const host = path.join(temporary, "fake_host.py")
  cpSync(path.join(source, "tests/fake_host.py"), host)
  chmodSync(host, 0o700)
  const hosts = path.join(profile, "NativeMessagingHosts")
  mkdirSync(hosts, { recursive: true })
  writeFileSync(path.join(hosts, "com.heisenberg.vault.json"), JSON.stringify({
    name: "com.heisenberg.vault", description: "Disposable test host", path: host,
    type: "stdio", allowed_origins: [`chrome-extension://${extensionId}/`],
  }))
  const site = await serve()
  const other = await serve()
  const siteOrigin = `http://127.0.0.1:${site.address().port}/`
  const otherOrigin = `http://127.0.0.1:${other.address().port}/`
  writeFileSync(logPath, "")

  const defaults = () => ({ locked: false, logins: { [siteOrigin.slice(0, -1)]: [login] } })
  const set = patch => writeFileSync(statePath, JSON.stringify({ ...defaults(), ...patch }))
  set({})
  const log = () => readFileSync(logPath, "utf8").split("\n").filter(Boolean).map(line => JSON.parse(line))
  const clearLog = () => writeFileSync(logPath, "")
  const fills = () => log().filter(item => item.action === "fill").length

  const browser = await chromium.launchPersistentContext(profile, {
    headless: true,
    ...(process.env.HEISENBERG_TEST_CHROMIUM ? { executablePath: process.env.HEISENBERG_TEST_CHROMIUM } : { channel: "chromium" }),
    env: { ...process.env, HEISENBERG_FAKE_HOST_STATE: statePath, HEISENBERG_FAKE_HOST_LOG: logPath },
    args: [`--disable-extensions-except=${extension}`, `--load-extension=${extension}`],
  })

  // The suggestion box lives in a closed shadow root, so read it through the DevTools protocol.
  async function suggestion(page) {
    const cdp = await page.context().newCDPSession(page)
    try {
      const { root } = await cdp.send("DOM.getDocument", { depth: -1, pierce: true })
      const find = node => node.localName === "heisenberg-autofill" ? node : (node.children ?? []).map(find).find(Boolean)
      const found = find(root)
      if (!found) return null
      const text = node => (node.nodeType === 3 ? node.nodeValue : "") +
        [...(node.shadowRoots ?? []), ...(node.children ?? [])].map(text).join(" ")
      return text(found).replace(/\s+/g, " ").trim()
    } finally {
      await cdp.detach()
    }
  }
  async function waitForSuggestion(page, expected) {
    for (let attempt = 0; attempt < 40; attempt++) {
      const value = await suggestion(page)
      if (expected === null ? value === null : value?.includes(expected)) return value
      await page.waitForTimeout(100)
    }
    assert.fail(`suggestion never matched ${expected}; got ${await suggestion(page)}`)
  }
  async function open(origin, route = "/") {
    const page = await browser.newPage()
    await page.goto(origin + route.slice(1))
    return page
  }

  return {
    browser, siteOrigin, otherOrigin, extensionId, set, log, clearLog, fills, suggestion, waitForSuggestion, open,
    async close() {
      await browser.close()
      site.close()
      other.close()
      rmSync(temporary, { recursive: true, force: true })
    },
  }
}
