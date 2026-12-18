// Extension behavior when the session, the vault or the page changes while a fill is in flight.
// Uses a disposable native host that answers like the desktop bridge does.
import assert from "node:assert/strict"
import { after, afterEach, before, test } from "node:test"
import { startFixture } from "./support/extension-fixture.mjs"

let fixture
before(async () => { fixture = await startFixture() })
afterEach(() => { fixture.set({}); fixture.clearLog() })
after(async () => { await fixture?.close() })

async function openList(page) {
  await page.getByLabel("Username").click()
  await fixture.waitForSuggestion(page, "Demo account")
}
const choose = async page => {
  await page.keyboard.press("ArrowDown")
  await page.keyboard.press("Enter")
}
async function assertEmpty(page) {
  assert.equal(await page.getByLabel("Username").inputValue(), "")
  assert.equal(await page.getByLabel("Password").inputValue(), "")
}

test("a session that expires after the list was shown fills nothing and says to sign in", async () => {
  const { open, siteOrigin, set, waitForSuggestion } = fixture
  const page = await open(siteOrigin)
  await openList(page)
  set({ session_expired: true })
  await choose(page)
  await waitForSuggestion(page, "Sign in to Heisenberg")
  await assertEmpty(page)
  await page.close()
})

test("a session that is already expired shows the sign-in notice instead of the list", async () => {
  const { open, siteOrigin, set, waitForSuggestion, suggestion } = fixture
  set({ session_expired: true })
  const page = await open(siteOrigin)
  await page.getByLabel("Username").click()
  const text = await waitForSuggestion(page, "Sign in to Heisenberg")
  assert.ok(!text.includes("Demo account"))
  assert.ok(!(await suggestion(page)).includes("synthetic-pass-1"))
  await assertEmpty(page)
  await page.close()
})

test("locking the vault while the desktop is still answering discards the credential", async () => {
  const { open, siteOrigin, set, waitForSuggestion, fills } = fixture
  const page = await open(siteOrigin)
  set({ fill_delay_ms: 1500 })
  await openList(page)
  const before = fills()
  await choose(page)
  await page.waitForTimeout(400)
  set({ fill_delay_ms: 1500, locked: true })
  await waitForSuggestion(page, "locked")
  assert.equal(fills(), before + 1, "the request did reach the desktop")
  await assertEmpty(page)
  await page.close()
})

test("a risk restriction stops a new fill and shows the locked notice", async () => {
  const { open, siteOrigin, set, waitForSuggestion, fills } = fixture
  set({ restricted: true })
  const page = await open(siteOrigin)
  await page.getByLabel("Username").click()
  const text = await waitForSuggestion(page, "locked")
  assert.ok(!text.includes("Demo account"))
  assert.equal(fills(), 0, "no credential was requested")
  await assertEmpty(page)
  await page.close()
})

test("a restriction that starts after the list was shown blocks that selection", async () => {
  const { open, siteOrigin, set, waitForSuggestion } = fixture
  const page = await open(siteOrigin)
  await openList(page)
  set({ restricted: true })
  await choose(page)
  await waitForSuggestion(page, "locked")
  await assertEmpty(page)
  set({})
  await page.getByLabel("Username").click()
  await waitForSuggestion(page, "Demo account")
  await choose(page)
  await page.waitForFunction(() => document.querySelector("[type=password]").value !== "")
  assert.equal(await page.getByLabel("Password").inputValue(), "synthetic-pass-1")
  await page.close()
})

test("navigating to another site while a fill is pending never delivers the credential", async () => {
  const { open, siteOrigin, otherOrigin, set, fills } = fixture
  const page = await open(siteOrigin, "/navigate-away")
  set({ fill_delay_ms: 1200 })
  await page.locator("#u").click()
  await fixture.waitForSuggestion(page, "Demo account")
  const before = fills()
  await choose(page)
  await page.waitForTimeout(300)
  await page.goto(otherOrigin + "navigate-away")
  await page.waitForTimeout(1800)
  assert.equal(fills(), before + 1)
  assert.equal(await page.locator("#u").inputValue(), "")
  assert.equal(await page.locator("#p").inputValue(), "")
  await page.close()
})

test("a lookalike origin and a cross-origin form action get no suggestion", async () => {
  const { open, siteOrigin, otherOrigin, suggestion, log } = fixture
  const cases = [[otherOrigin, "/"], [otherOrigin, "/decoy.html"], [siteOrigin, "/decoy.html"]]
  for (const [origin, route] of cases) {
    const page = await open(origin, route)
    await page.getByLabel("Username").click()
    await page.waitForTimeout(500)
    assert.equal(await suggestion(page), null, origin + route)
    await assertEmpty(page)
    await page.close()
  }
  // The decoy on the other origin and the matching origin's lookalike never reach a fill.
  assert.ok(log().every(item => item.action === "list"))
  assert.equal(fixture.fills(), 0)
})

test("with the desktop app closed a page stays quiet", async () => {
  const { open, siteOrigin, set, suggestion } = fixture
  set({ bridge_down: true })
  const page = await open(siteOrigin)
  await page.getByLabel("Username").click()
  await page.waitForTimeout(500)
  assert.equal(await suggestion(page), null)
  await assertEmpty(page)
  await page.close()
})

test("closing the desktop app after a choice explains what happened", async () => {
  const { open, siteOrigin, set, waitForSuggestion } = fixture
  const page = await open(siteOrigin)
  await openList(page)
  set({ bridge_down: true })
  await choose(page)
  await waitForSuggestion(page, "could not be reached")
  await assertEmpty(page)
  await page.close()
})
