const assert = require("node:assert/strict")
const { test } = require("node:test")
const { ScreenReturn } = require("../electron/screen-return.cjs")

const signedIn = { trusted: true }
const signedOut = { trusted: false }

test("unlocking the screen of a signed-in session asks for a fingerprint", () => {
  const screen = new ScreenReturn()
  screen.away("lock")
  assert.equal(screen.update(signedIn), false) // nobody is back yet
  screen.back("lock", signedIn)
  assert.equal(screen.due, true)
  assert.equal(screen.update(signedIn), true)
})

test("nothing is asked when no session was trusted", () => {
  const screen = new ScreenReturn()
  screen.away("lock")
  screen.back("lock", signedOut)
  assert.equal(screen.update(signedOut), false)
  assert.equal(screen.update(signedIn), false) // a later sign-in is fresh
})

test("waking up behind a locked screen waits for the unlock", () => {
  const screen = new ScreenReturn()
  screen.away("sleep")
  screen.away("lock")
  screen.back("sleep", signedIn)
  assert.equal(screen.due, false)
  screen.back("lock", signedIn)
  assert.equal(screen.due, true)
})

test("sleep without a screen lock also asks", () => {
  const screen = new ScreenReturn()
  screen.away("sleep")
  screen.back("sleep", signedIn)
  assert.equal(screen.update(signedIn), true)
})

test("a lost request is repeated until the session is restricted", () => {
  const screen = new ScreenReturn()
  screen.away("lock")
  screen.back("lock", signedIn)
  assert.deepEqual([signedIn, signedIn, signedIn].map(s => screen.update(s)), [true, true, true])
  assert.equal(screen.update(signedOut), false)
  assert.equal(screen.update(signedIn), false) // the fingerprint was given
})

test("locking again before the request was answered pauses it", () => {
  const screen = new ScreenReturn()
  screen.away("lock")
  screen.back("lock", signedIn)
  screen.away("lock")
  assert.equal(screen.update(signedIn), false)
  screen.back("lock", signedIn)
  assert.equal(screen.update(signedIn), true)
})

test("an unlock without a lock changes nothing", () => {
  const screen = new ScreenReturn()
  screen.back("lock", signedIn)
  assert.equal(screen.due, false)
})
