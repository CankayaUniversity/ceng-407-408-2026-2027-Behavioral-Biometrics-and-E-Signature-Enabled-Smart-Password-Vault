import { chromium } from "playwright"
import assert from "node:assert/strict"
import { createHash, generateKeyPairSync } from "node:crypto"
import { cpSync, mkdirSync, readFileSync, writeFileSync, chmodSync } from "node:fs"
import http from "node:http"
import path from "node:path"

export async function openAutofillFixture(repository, temporary, autofillDirectory) {
  const source = path.join(repository, "apps/browser-extension")
  const extension = path.join(temporary, "browser-extension")
  const profile = path.join(temporary, "browser-profile")
  cpSync(path.join(source, "chromium"), extension, { recursive: true })
  const { publicKey } = generateKeyPairSync("rsa", { modulusLength: 2048 })
  const key = publicKey.export({ type: "spki", format: "der" })
  const id = createHash("sha256").update(key).digest("hex").slice(0, 32)
    .replace(/[0-9a-f]/g, digit => String.fromCharCode(97 + parseInt(digit, 16)))
  const manifestPath = path.join(extension, "manifest.json")
  writeFileSync(manifestPath, JSON.stringify({
    ...JSON.parse(readFileSync(manifestPath, "utf8")),
    key: key.toString("base64"),
    // Automation invokes the adapter without clicking the toolbar. Restrict the test grant to loopback.
    host_permissions: ["http://127.0.0.1/*"],
  }))
  const host = path.join(temporary, "native-host.py")
  cpSync(path.join(source, "native_host.py"), host)
  chmodSync(host, 0o700)
  const directory = path.join(profile, "NativeMessagingHosts")
  mkdirSync(directory, { recursive: true })
  writeFileSync(path.join(directory, "com.heisenberg.vault.json"), JSON.stringify({
    name: "com.heisenberg.vault", description: "Disposable autofill test host", path: host,
    type: "stdio", allowed_origins: [`chrome-extension://${id}/`],
  }))

  const demo = readFileSync(path.join(source, "demo/index.html"))
  const listen = async () => {
    const server = http.createServer((_request, response) => {
      response.writeHead(200, { "Content-Type": "text/html" })
      response.end(demo)
    })
    await new Promise((resolve, reject) => {
      server.once("error", reject)
      server.listen(0, "127.0.0.1", resolve)
    })
    return server
  }
  const site = await listen()
  const other = await listen()
  const url = server => `http://127.0.0.1:${server.address().port}/`
  let browser
  try {
    browser = await chromium.launchPersistentContext(profile, {
      ...(process.env.HEISENBERG_TEST_CHROMIUM
        ? { executablePath: process.env.HEISENBERG_TEST_CHROMIUM } : { channel: "chromium" }),
      headless: true,
      env: {
        ...process.env,
        HEISENBERG_AUTOFILL_DIRECTORY: autofillDirectory,
      },
      args: [`--disable-extensions-except=${extension}`, `--load-extension=${extension}`],
    })
    const runner = await browser.newPage()
    await runner.goto(`chrome-extension://${id}/popup.html`)
    const page = await browser.newPage()
    await page.goto(url(site))
    return {
      origin: url(site),
      async run(title, username, password) {
        async function list() {
          await page.bringToFront()
          return runner.evaluate(async () => {
            const { browserAutofill } = await import("./popup.js")
            return browserAutofill(chrome).list()
          })
        }
        const selection = await list()
        assert.equal(selection.ok, true, selection.code)
        const entry = selection.entries.find(item => item.title === title)
        assert.ok(entry)
        const result = await runner.evaluate(async ({ selection, record }) => {
          const { browserAutofill } = await import("./popup.js")
          return browserAutofill(chrome).fill(selection, record)
        }, { selection, record: entry.record_id })
        assert.equal(result.ok, true, result.code)
        assert.equal(await page.getByLabel("Username").inputValue(), username)
        assert.equal(await page.getByLabel("Password").inputValue(), password)
        await page.goto(url(other))
        const unrelated = await list()
        assert.deepEqual(unrelated.entries, [])
        assert.equal(await page.getByLabel("Password").inputValue(), "")
        await page.goto(url(site))

        const stale = await list()
        assert.equal(stale.ok, true)
        await page.reload()
        const afterReload = await runner.evaluate(async selection => {
          const { browserAutofill } = await import("./popup.js")
          return browserAutofill(chrome).fill(selection, selection.entries[0].record_id)
            .catch(() => ({ ok: false }))
        }, stale)
        assert.equal(afterReload.ok, false)
        assert.equal(await page.getByLabel("Password").inputValue(), "")
      },
      async checkLocked() {
        await page.bringToFront()
        const result = await runner.evaluate(async () => {
          const { browserAutofill } = await import("./popup.js")
          return browserAutofill(chrome).list()
        })
        assert.equal(result.ok, false)
        assert.ok(["VAULT_LOCKED", "UNAUTHORIZED_SESSION"].includes(result.code), result.code)
        assert.equal(await page.getByLabel("Password").inputValue(), "")
      },
      async close() {
        await browser.close()
        site.close()
        other.close()
      },
    }
  } catch (error) {
    await browser?.close()
    site.close()
    other.close()
    throw error
  }
}
