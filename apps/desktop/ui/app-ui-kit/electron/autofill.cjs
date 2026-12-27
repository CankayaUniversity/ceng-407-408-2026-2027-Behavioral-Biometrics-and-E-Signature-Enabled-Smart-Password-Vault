const { randomBytes } = require("node:crypto")
const fs = require("node:fs/promises")
const net = require("node:net")
const path = require("node:path")

const requestLimit = 8192
const ticketLifetime = 30_000
// Long enough for a person to scan a finger (see fill-prompt.cjs).
const replyLifetime = 45_000
const fail = (code) => ({ ok: false, code })

function siteOrigin(value) {
  if (typeof value !== "string" || value.length > 2048) return null
  try {
    const url = new URL(value)
    const local = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname)
    if (url.username || url.password ||
        (url.protocol !== "https:" && !(local && url.protocol === "http:"))) return null
    return url.origin
  } catch {
    return null
  }
}

// `verificationNeeded` is true while the person at the keyboard is not yet
// confirmed (attention mode). Nothing is released until it clears.
// `sessionStatus` reports whether the desktop session is trusted and counts how
// often it stopped being trusted, so the extension can end browser sessions.
const noSession = () => ({ state: "unknown", restrictionId: 0, epoch: "none" })

// `confirmation` returns null, or a function that asks for a fingerprint for one
// fill and resolves to true or an error code.
function createAutofillHandler(vault, blocked, verificationNeeded = () => false, sessionStatus = noSession,
  confirmation = () => null) {
  const tickets = new Map()
  const current = generation =>
    !blocked() && vault.enforceLocalPolicy() && generation === vault.generation

  return async request => {
    if (request?.version === 1 && request.action === "status" && Object.keys(request).length === 2)
      return { ok: true, ...sessionStatus() }
    const origin = siteOrigin(request?.origin)
    if (request?.version !== 1 || !origin || request.origin !== origin ||
        !["list", "fill"].includes(request.action)) return fail("INVALID_REQUEST")
    const generation = vault.generation
    if (!current(generation)) return fail("VAULT_LOCKED")
    if (verificationNeeded()) return fail("VERIFICATION_NEEDED")

    if (request.action === "list") {
      const response = await vault.call("list")
      if (!response.ok) return fail(response.code)
      if (!current(generation)) return fail("VAULT_LOCKED")
      const matches = response.result.filter(item => siteOrigin(item.url) === origin)
      if (!matches.length) return { ok: true, entries: [] }
      // Keep only a bounded number of short-lived, origin- and vault-bound selections.
      if (tickets.size >= 32) tickets.delete(tickets.keys().next().value)
      const ticket = randomBytes(16).toString("hex")
      tickets.set(ticket, {
        origin, generation, expires: Date.now() + ticketLifetime,
        records: new Map(matches.map(item => [item.record_id, item.title])),
      })
      return {
        ok: true,
        ticket,
        entries: matches.map(({ record_id, title }) => ({ record_id, title })),
        ...(confirmation() ? { confirm: true } : {}),
      }
    }

    const selection = tickets.get(request.ticket)
    if (!selection || selection.origin !== origin ||
        selection.generation !== generation || selection.expires <= Date.now() ||
        !selection.records.has(request.record_id)) return fail("SELECTION_EXPIRED")
    tickets.delete(request.ticket)
    const confirm = confirmation()
    if (confirm) {
      // The password is not even read before the fingerprint is accepted.
      const answer = await confirm({ origin, title: selection.records.get(request.record_id) })
      if (answer !== true) return fail(typeof answer === "string" ? answer : "CONFIRMATION_DECLINED")
      if (!current(generation)) return fail("VAULT_LOCKED")
      if (verificationNeeded()) return fail("VERIFICATION_NEEDED")
      selection.expires = Date.now() + ticketLifetime
    }
    const response = await vault.call("get", { record_id: request.record_id })
    if (!response.ok) return fail(response.code)
    if (!current(generation) || selection.expires <= Date.now()) return fail("VAULT_LOCKED")
    if (verificationNeeded()) return fail("VERIFICATION_NEEDED")
    if (siteOrigin(response.result.url) !== origin) return fail("ORIGIN_MISMATCH")
    return {
      ok: true,
      username: response.result.username,
      password: response.result.password,
      expiresAt: Date.now() + 1500,
    }
  }
}

async function startAutofill(handle, directory = process.env.HEISENBERG_AUTOFILL_DIRECTORY ||
  `/tmp/heisenberg-autofill-${process.getuid()}`) {
  await fs.mkdir(directory, { recursive: true, mode: 0o700 })
  const info = await fs.lstat(directory)
  if (!info.isDirectory() || info.uid !== process.getuid() || (info.mode & 0o077))
    throw new Error("Unsafe autofill directory")

  const name = randomBytes(8).toString("hex")
  const socket = path.join(directory, name)
  const pointer = path.join(directory, "active")
  const staged = path.join(directory, `${name}.tmp`)
  const clients = new Set()
  const server = net.createServer(client => {
    clients.add(client)
    client.on("close", () => clients.delete(client))
    client.on("error", () => client.destroy())
    client.setTimeout(10_000, () => client.destroy())
    let data = Buffer.alloc(0)
    client.on("data", receive)
    function receive(chunk) {
      if (data.length + chunk.length > requestLimit) return client.destroy()
      data = Buffer.concat([data, chunk])
      const newline = data.indexOf(10)
      if (newline < 0) return
      client.off("data", receive)
      if (newline !== data.length - 1) return client.destroy()
      client.setTimeout(replyLifetime)
      Promise.resolve()
        .then(() => handle(JSON.parse(data.subarray(0, newline).toString("utf8"))))
        .then(reply => { if (!client.destroyed) client.end(JSON.stringify(reply) + "\n") })
        .catch(() => { if (!client.destroyed) client.end(JSON.stringify(fail("BRIDGE_ERROR")) + "\n") })
    }
  })
  server.maxConnections = 8
  try {
    await new Promise((resolve, reject) => {
      server.once("error", reject)
      server.listen(socket, () => {
        server.off("error", reject)
        resolve()
      })
    })
    await fs.chmod(socket, 0o600)
    await fs.writeFile(staged, name, { flag: "wx", mode: 0o600 })
    await fs.rename(staged, pointer)
  } catch (error) {
    server.close()
    await fs.unlink(staged).catch(() => {})
    throw error
  }
  return () => {
    for (const client of clients) client.destroy()
    server.close()
    // The next app instance replaces the pointer. The socket itself closes here.
  }
}

module.exports = { createAutofillHandler, startAutofill, siteOrigin }
