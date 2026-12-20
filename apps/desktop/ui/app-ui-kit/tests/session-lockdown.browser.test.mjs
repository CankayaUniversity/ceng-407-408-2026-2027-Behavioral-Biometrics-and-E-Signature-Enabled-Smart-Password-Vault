// Browser tests for G3: the extension ends the sessions of sites it filled when the
// desktop reports a new restriction. Disposable native host, real Chromium.
import assert from "node:assert/strict"
import { after, before, test } from "node:test"
import { startFixture } from "./support/extension-fixture.mjs"

let fixture
before(async () => { fixture = await startFixture() })
after(async () => { await fixture?.close() })

async function until(check, what, attempts = 150) {
  for (let i = 0; i < attempts; i++) {
    if (await check()) return
    await new Promise(resolve => setTimeout(resolve, 100))
  }
  assert.fail(`timed out waiting for ${what}`)
}
// Closing a tab that the extension just reloaded can wait for a long time. The browser is
// closed at the end anyway, so do not let a stuck close hold the test.
const closeQuietly = page => Promise.race([page.close().catch(() => {}), new Promise(resolve => setTimeout(resolve, 2000))])
const names = async () => (await fixture.browser.cookies()).map(cookie => cookie.name)
const session = (restrictionId, epoch = "run-1") => ({ session: { state: "restricted", restrictionId, epoch } })

async function fillOnce(page) {
  await page.getByLabel("Username").click()
  await fixture.waitForSuggestion(page, "Demo account")
  await page.keyboard.press("ArrowDown")
  await page.keyboard.press("Enter")
  await page.waitForFunction(() => document.querySelector("[type=password]").value !== "")
}

test("a new restriction signs out the site that was filled and leaves other sites alone", async () => {
  const { open, siteOrigin, set, browser } = fixture
  set({ session: { state: "trusted", restrictionId: 0, epoch: "run-1" } })
  await browser.addCookies([
    { name: "demo_sid", value: "synthetic", url: siteOrigin },
    { name: "keep_me", value: "synthetic", url: "http://localhost:9/" },
  ])
  const page = await open(siteOrigin)
  await page.evaluate(() => { window.openSession = true })
  await fillOnce(page)
  // Let the extension see the trusted state once, then restrict.
  await new Promise(resolve => setTimeout(resolve, 2600))
  set(session(1))
  await until(async () => !(await names()).includes("demo_sid"), "the session cookie to be removed")
  assert.ok((await names()).includes("keep_me"), "a site that was never filled is untouched")
  await until(async () => (await page.evaluate(() => window.openSession).catch(() => "reloading")) === undefined, "the tab to reload")
  await closeQuietly(page)
})

test("the same restriction does not act twice and an unfilled site is never touched", async () => {
  const { open, siteOrigin, set, browser } = fixture
  await browser.addCookies([{ name: "second_sid", value: "synthetic", url: siteOrigin }])
  const page = await open(siteOrigin) // opened, but no credential is filled
  set(session(1)) // already handled in the previous test
  await new Promise(resolve => setTimeout(resolve, 3000))
  assert.ok((await names()).includes("second_sid"))
  set(session(2)) // a new restriction, but nothing was filled in this run
  await new Promise(resolve => setTimeout(resolve, 3000))
  assert.ok((await names()).includes("second_sid"), "nothing was filled, so nothing is closed")
  await closeQuietly(page)
})

test("a restarted desktop (new epoch) does not close sessions by itself", async () => {
  const { open, siteOrigin, set, browser } = fixture
  const page = await open(siteOrigin)
  await fillOnce(page)
  await new Promise(resolve => setTimeout(resolve, 2600))
  set(session(0, "run-2")) // desktop restarted: remembered, not acted on
  await new Promise(resolve => setTimeout(resolve, 3000))
  assert.ok((await names()).includes("second_sid"))
  set(session(1, "run-2")) // a real restriction in the new run
  await until(async () => !(await names()).includes("second_sid"), "the cookie to be removed")
  await closeQuietly(page)
})
