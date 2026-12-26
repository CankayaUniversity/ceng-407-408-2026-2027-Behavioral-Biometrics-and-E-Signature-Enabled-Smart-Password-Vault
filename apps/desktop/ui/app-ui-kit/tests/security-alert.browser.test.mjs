import assert from "node:assert/strict"
import { test } from "node:test"
import { fileURLToPath } from "node:url"
import path from "node:path"
import { chromium } from "playwright"

const dist = fileURLToPath(new URL("../apps/web/dist/", import.meta.url))

test("security alerts and a late credential reply in the rendered workspace", async () => {
  const browser = await chromium.launch({
    channel: process.env.PLAYWRIGHT_CHROMIUM_CHANNEL,
  })
  try {
    const page = await browser.newPage()
    await page.route("https://heisenberg.test/**", async (route) => {
      const name = new URL(route.request().url()).pathname
      await route.fulfill({
        path: path.join(dist, name === "/" ? "index.html" : name),
      })
    })
    await page.addInitScript(() => {
      const entry = {
        record_id: "00000000-0000-0000-0000-000000000001",
        title: "Synthetic entry",
        username: "demo",
        url: "",
        password: "synthetic-visible-password",
        notes: "synthetic-private-notes",
      }
      const { password: _password, notes: _notes, ...summary } = entry
      let state = "TRUSTED"
      let locked = false
      let authChanged, vaultChanged, resolveReveal
      const ok = (result) => ({ ok: true, result })
      const reply = () => ({
        state,
        schema_version: 1,
        authenticated: state === "TRUSTED",
        mode: "simulator",
        device_ready: true,
        reason: "private-diagnostics-must-remain-hidden",
        expires_at: new Date(Date.now() + 60_000).toISOString(),
      })
      window.desktopAuth = {
        status: async () => reply(),
        begin: async () => {
          state = "AUTH_PENDING"
          return reply()
        },
        complete: async () => {
          state = "TRUSTED"
          return reply()
        },
        logout: async () => {
          state = "SIGNED_OUT"
          return reply()
        },
        onInvalidated: (callback) => {
          authChanged = callback
          return () => {
            authChanged = undefined
          }
        },
      }
      window.desktopVault = {
        status: async () => ok({ state: locked ? "locked" : "unlocked" }),
        list: async () => ok([summary]),
        lock: async () => {
          locked = true
          return ok(null)
        },
        unlock: async (value) => {
          if (value !== "synthetic-master")
            return { ok: false, code: "UNLOCK_FAILED" }
          locked = false
          return ok(null)
        },
        get: async () =>
          window.fixture.deferReveal
            ? new Promise((resolve) => {
                resolveReveal = resolve
              })
            : ok(entry),
        onInvalidated: (callback) => {
          vaultChanged = callback
          return () => {
            vaultChanged = undefined
          }
        },
      }
      window.fixture = {
        deferReveal: false,
        pending: () => !!resolveReveal,
        restrict: (next) => {
          state = next
          locked = true
          authChanged?.()
          vaultChanged?.("UNAUTHORIZED_SESSION")
        },
        unlock: () => {
          locked = false
        },
        resolveReveal: () => resolveReveal(ok(entry)),
      }
    })
    await page.goto("https://heisenberg.test/")
    const button = (name) => page.getByRole("button", { name, exact: true })
    const alertSection = page.getByRole("region", { name: "Session security" })
    await button("Security Status").click()
    await alertSection
      .getByRole("heading", { name: "Session verified" })
      .waitFor()
    for (const from of ["Enrollment", "Login"]) {
      await button(from).click()
      await button(from).focus()
      await page.evaluate(() => window.fixture.restrict("SUSPICIOUS"))
      await alertSection
        .getByRole("heading", { name: "Suspicious activity" })
        .waitFor()
      // Keys still being typed when the window comes forward must not press a button.
      for (const key of ["a", "Space", "Enter", "Space"])
        await page.keyboard.press(key)
      await page.waitForTimeout(400)
      const top = await alertSection.evaluate(
        (element) => element.getBoundingClientRect().top
      )
      assert.ok(top > 0 && top < 400, "the alert stays on screen")
      await button("Enrollment").click()
      await button("Open Security Status").waitFor()
      await page.evaluate(() => window.fixture.restrict("SUSPICIOUS"))
      await button("Login").click()
      await button("Begin sign-in").click()
      await button("Simulate successful finger scan").click()
      await page
        .getByRole("heading", { name: "Dashboard", exact: true })
        .waitFor()
    }
    await page.evaluate(() => window.fixture.unlock())
    await button("Vault").click()
    await button("Check vault status").click()
    await button("Reveal").click()
    await page
      .getByText("synthetic-visible-password", { exact: false })
      .waitFor()
    await button("Hide entry").click()
    await page.evaluate(() => {
      window.fixture.deferReveal = true
    })
    await button("Reveal").click()
    await page.waitForFunction(() => window.fixture.pending())
    await page.evaluate(() => window.fixture.restrict("REAUTH_REQUIRED"))
    await alertSection
      .getByRole("alert")
      .getByRole("heading", { name: "Reauthentication required" })
      .waitFor()
    assert.equal(await button("Vault").isDisabled(), true)
    assert.equal(await button("Start verification").isDisabled(), true)
    await button("Go to sign-in").focus()
    assert.equal(
      await button("Go to sign-in").evaluate(
        (element) => element === document.activeElement
      ),
      true
    )
    await page.evaluate(async () => {
      window.fixture.resolveReveal()
      await new Promise(requestAnimationFrame)
      await new Promise(requestAnimationFrame)
    })
    assert.equal(
      await page
        .getByText(/synthetic-visible-password|synthetic-private-notes/)
        .count(),
      0
    )
    assert.equal(
      await page.getByRole("region", { name: "Password vault" }).count(),
      0
    )

    for (const [state, heading] of [
      ["SUSPICIOUS", "Suspicious activity"],
      ["LOCKED", "Session locked"],
      ["EXPIRED", "Session expired"],
      ["REVOKED", "Session revoked"],
      ["FAILED", "Authentication failed"],
      ["UNAVAILABLE", "Security service unavailable"],
    ]) {
      await page.evaluate((next) => window.fixture.restrict(next), state)
      await alertSection
        .getByRole("alert")
        .getByRole("heading", { name: heading })
        .waitFor()
    }
    assert.equal(
      await page.getByText("private-diagnostics-must-remain-hidden").count(),
      0
    )

    await button("Go to sign-in").press("Enter")
    await button("Explore demo workspace").click()
    await page.getByText(/Demo preview only/).waitFor()
    assert.equal(
      await page.getByRole("region", { name: "Password vault" }).count(),
      0
    )
    await button("Login").click()
    await button("Begin sign-in").click()
    await button("Simulate successful finger scan").click()
    await page
      .getByRole("heading", { name: "Dashboard", exact: true })
      .waitFor()
    await button("Vault").click()
    await button("Check vault status").click()
    const passwordInput = page.getByLabel("Master password")
    await passwordInput.fill("wrong")
    await button("Unlock vault").click()
    await page.getByText(/Could not unlock the vault/).waitFor()
    assert.equal(await button("Reveal").count(), 0)
    await passwordInput.fill("synthetic-master")
    await button("Unlock vault").click()
    await button("Reveal").waitFor()
  } finally {
    await browser.close()
  }
})

test("simulated three-finger input resets on cancel and submits in click order", async () => {
  const browser = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHROMIUM_CHANNEL })
  try {
    const page = await browser.newPage()
    await page.route("https://heisenberg.test/**", route => {
      const name = new URL(route.request().url()).pathname
      return route.fulfill({ path: path.join(dist, name === "/" ? "index.html" : name) })
    })
    await page.addInitScript(() => {
      window.desktopAuth = {
        status: async () => ({
          schema_version: 1, state: "REAUTH_REQUIRED", authenticated: false, reason: "REAUTH_REQUIRED",
          mode: "simulator", device_ready: true, expires_at: new Date(Date.now() + 60000).toISOString(),
        }),
        onInvalidated: () => () => {},
      }
      window.desktopReauth = {
        begin: async () => ({ attemptId: crypto.randomUUID(), expiresAt: Date.now() + 60000, threeFinger: true }),
        cancel: async () => {},
        verify: async (_flow, _attempt, scans) => {
          window.submittedScans = scans
          return { result: "failed" }
        },
      }
    })
    await page.goto("https://heisenberg.test/")
    const button = name => page.getByRole("button", { name, exact: true })
    await button("Security Status").click()
    await button("Start verification").click()
    await button("Scan ring").click()
    await button("Cancel verification").click()
    await button("Retry verification").click()
    await page.getByText("Simulated right-hand scans (0/3)").waitFor()
    for (const slot of ["index", "middle", "ring"]) await button("Scan " + slot).click()
    await button("Verify simulated sequence").click()
    await page.waitForFunction(() => Array.isArray(window.submittedScans))
    assert.deepEqual(await page.evaluate(() => window.submittedScans),
      ["right_index", "right_middle", "right_ring"])
  } finally {
    await browser.close()
  }
})
