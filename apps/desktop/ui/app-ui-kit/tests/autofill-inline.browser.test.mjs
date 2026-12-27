// Browser tests for FILL-02 inline suggestions. Uses a disposable native host, not the desktop app.
import assert from "node:assert/strict"
import { after, afterEach, before, test } from "node:test"
import { startFixture } from "./support/extension-fixture.mjs"

let fixture
before(async () => { fixture = await startFixture() })
afterEach(() => fixture.set({}))
after(async () => { await fixture?.close() })

test("click shows a suggestion, keyboard selection fills both fields", async () => {
  const { open, siteOrigin, suggestion, waitForSuggestion, log } = fixture
  const page = await open(siteOrigin)
  await page.getByLabel("Username").click()
  await waitForSuggestion(page, "Demo account")
  assert.ok(!(await suggestion(page)).includes("synthetic-pass-1"))
  assert.deepEqual(log().map(item => item.action).filter(action => action === "fill"), [])
  await page.keyboard.press("ArrowDown")
  await page.keyboard.press("Enter")
  await page.waitForFunction(() => document.querySelector("[type=password]").value !== "")
  assert.equal(await page.getByLabel("Username").inputValue(), "demo-user")
  assert.equal(await page.getByLabel("Password").inputValue(), "synthetic-pass-1")
  await waitForSuggestion(page, null)
  await page.close()
})

test("a real mouse click on the suggestion fills the form", async () => {
  const { open, siteOrigin, waitForSuggestion } = fixture
  const page = await open(siteOrigin)
  const field = page.getByLabel("Password")
  await field.click()
  await waitForSuggestion(page, "Demo account")
  const list = await page.evaluate(() => {
    const { x, y, width, height } = document.querySelector("heisenberg-autofill").getBoundingClientRect()
    return { x, y, width, height }
  })
  const input = await field.boundingBox()
  assert.ok(Math.abs(list.x - input.x) < 2, "the list sits under the clicked field")
  // The first entry is the last row of the list.
  await page.mouse.click(list.x + list.width / 2, list.y + list.height - 18)
  await page.waitForFunction(() => document.querySelector("[type=password]").value !== "")
  assert.equal(await page.getByLabel("Username").inputValue(), "demo-user")
  await page.close()
})

test("a synthetic click on the suggestion never fills", async () => {
  const { open, siteOrigin, waitForSuggestion, fills } = fixture
  const page = await open(siteOrigin)
  await page.getByLabel("Username").click()
  await waitForSuggestion(page, "Demo account")
  const before = fills()
  await page.evaluate(() => document.querySelector("heisenberg-autofill").click())
  await page.waitForTimeout(300)
  assert.equal(await page.getByLabel("Password").inputValue(), "")
  assert.equal(fills(), before)
  await page.close()
})

test("a site without a saved login shows nothing", async () => {
  const { open, otherOrigin, suggestion } = fixture
  const page = await open(otherOrigin)
  await page.getByLabel("Username").click()
  await page.waitForTimeout(500)
  assert.equal(await suggestion(page), null)
  assert.equal(await page.getByLabel("Password").inputValue(), "")
  await page.close()
})

test("page load, script focus and synthetic clicks never ask the desktop", async () => {
  const { open, siteOrigin, suggestion, log } = fixture
  const before = log().length
  const page = await open(siteOrigin, "/script-focus")
  await page.waitForTimeout(600)
  await page.evaluate(() => document.getElementById("p").focus())
  await page.waitForTimeout(300)
  assert.equal(await suggestion(page), null)
  assert.equal(log().length, before)
  await page.close()
})

test("hidden password field and cross-origin form action are ignored", async () => {
  const { open, siteOrigin, suggestion } = fixture
  for (const route of ["/hidden", "/decoy.html"]) {
    const page = await open(siteOrigin, route)
    await page.locator("input[name=u], input[name=username], #plain").first().click({ force: true })
    await page.waitForTimeout(400)
    assert.equal(await suggestion(page), null, route)
    await page.close()
  }
})

test("an iframe never gets a suggestion", async () => {
  const { open, siteOrigin, suggestion, log } = fixture
  const before = log().length
  const page = await open(siteOrigin, "/frame")
  await page.frameLocator("#f").getByLabel("Username").click()
  await page.waitForTimeout(500)
  assert.equal(await suggestion(page), null)
  assert.equal(log().length, before)
  await page.close()
})

test("a locked vault shows a locked notice and fills nothing", async () => {
  const { open, siteOrigin, waitForSuggestion, set } = fixture
  set({ locked: true })
  const page = await open(siteOrigin)
  await page.getByLabel("Username").click()
  const text = await waitForSuggestion(page, "locked")
  assert.ok(!text.includes("Demo account"))
  assert.equal(await page.getByLabel("Password").inputValue(), "")
  await page.close()
})

test("an expired credential reply is not applied", async () => {
  const { open, siteOrigin, waitForSuggestion, set } = fixture
  set({ now_ms: 1 })
  const page = await open(siteOrigin)
  await page.getByLabel("Username").click()
  await waitForSuggestion(page, "Demo account")
  await page.keyboard.press("ArrowDown")
  await page.keyboard.press("Enter")
  await page.waitForTimeout(500)
  assert.equal(await page.getByLabel("Password").inputValue(), "")
  assert.equal(await page.getByLabel("Username").inputValue(), "")
  await page.close()
})

test("the toolbar popup flow still lists and fills", async () => {
  const { open, siteOrigin, browser, extensionId } = fixture
  const page = await open(siteOrigin)
  const runner = await browser.newPage()
  await runner.goto(`chrome-extension://${extensionId}/popup.html`)
  await page.bringToFront()
  const selection = await runner.evaluate(async () => {
    const { browserAutofill } = await import("./popup.js")
    return browserAutofill(chrome).list()
  })
  assert.equal(selection.ok, true, selection.code)
  const result = await runner.evaluate(async ({ selection, record }) => {
    const { browserAutofill } = await import("./popup.js")
    return browserAutofill(chrome).fill(selection, record)
  }, { selection, record: selection.entries[0].record_id })
  assert.equal(result.ok, true, result.code)
  assert.equal(await page.getByLabel("Password").inputValue(), "synthetic-pass-1")
  await runner.close()
  await page.close()
})

test("with confirmation on, the page waits for the fingerprint and then fills", async () => {
  const { open, siteOrigin, waitForSuggestion, set } = fixture
  set({ confirm: true, fill_delay_ms: 1500 })
  const page = await open(siteOrigin)
  await page.getByLabel("Username").click()
  await waitForSuggestion(page, "Demo account")
  await page.keyboard.press("ArrowDown")
  await page.keyboard.press("Enter")
  await waitForSuggestion(page, "Scan your fingerprint")
  assert.equal(await page.getByLabel("Password").inputValue(), "")
  await page.waitForFunction(() => document.querySelector("[type=password]").value !== "")
  assert.equal(await page.getByLabel("Username").inputValue(), "demo-user")
  await waitForSuggestion(page, null)
  await page.close()
})

test("a cancelled fingerprint request fills nothing and says so", async () => {
  const { open, siteOrigin, waitForSuggestion, set } = fixture
  set({ confirm: true, fill_code: "CONFIRMATION_DECLINED" })
  const page = await open(siteOrigin)
  await page.getByLabel("Username").click()
  await waitForSuggestion(page, "Demo account")
  await page.keyboard.press("ArrowDown")
  await page.keyboard.press("Enter")
  await waitForSuggestion(page, "Nothing was filled")
  assert.equal(await page.getByLabel("Password").inputValue(), "")
  await page.close()
})

for (const label of ["Username", "Password"]) {
  test(`a page that restores its own state is filled at once from the ${label} field`, async () => {
    const { open, siteOrigin, waitForSuggestion } = fixture
    const page = await open(siteOrigin, "/controlled")
    await page.getByLabel(label).click()
    await waitForSuggestion(page, "Demo account")
    await page.keyboard.press("ArrowDown")
    await page.keyboard.press("Enter")
    await waitForSuggestion(page, null)
    assert.equal(await page.getByLabel("Username").inputValue(), "demo-user")
    assert.equal(await page.getByLabel("Password").inputValue(), "synthetic-pass-1")
    await page.close()
  })
}

test("the toolbar popup also fills a page that restores its own state", async () => {
  const { open, siteOrigin, browser, extensionId } = fixture
  const page = await open(siteOrigin, "/controlled")
  const runner = await browser.newPage()
  await runner.goto(`chrome-extension://${extensionId}/popup.html`)
  await page.bringToFront()
  const result = await runner.evaluate(async () => {
    const { browserAutofill } = await import("./popup.js")
    const popup = browserAutofill(chrome)
    const selection = await popup.list()
    return popup.fill(selection, selection.entries[0].record_id)
  })
  assert.equal(result.ok, true, result.code)
  assert.equal(await page.getByLabel("Username").inputValue(), "demo-user")
  assert.equal(await page.getByLabel("Password").inputValue(), "synthetic-pass-1")
  await runner.close()
  await page.close()
})
