import { useEffect, useRef, useState } from "react"
import type { FormEvent } from "react"
import { Eye, KeyRound, Lock, Pencil, Plus, RefreshCw, Trash2 } from "lucide-react"
import { Button } from "@workspace/ui/components/button"
import { StatusBadge } from "@workspace/ui/components/status-badge"
import { Input } from "@workspace/ui/components/input"
import type { SessionController } from "../auth/session-controller"

type VaultState = "not_created" | "locked" | "unlocked"
type Summary = {
  record_id: string
  title: string
  username: string
  url: string
}
type Fields = Omit<Summary, "record_id"> & { password: string; notes: string }
type Detail = Summary & Fields
type Reply<T> = { ok: true; result: T } | { ok: false; code: string }
interface VaultAPI {
  status(): Promise<Reply<{ state: VaultState }>>
  create(password: string): Promise<Reply<null>>
  unlock(password: string): Promise<Reply<null>>
  lock(): Promise<Reply<null>>
  list(): Promise<Reply<Summary[]>>
  get(id: string): Promise<Reply<Detail>>
  add(fields: Fields): Promise<Reply<null>>
  update(id: string, fields: Fields): Promise<Reply<null>>
  delete(id: string): Promise<Reply<null>>
  onInvalidated(callback: (code: string) => void): () => void
}
declare global {
  interface Window {
    desktopVault?: VaultAPI
  }
}

const messages: Record<string, string> = {
  BUSY: "The service is busy. Try again.",
  INVALID_REQUEST: "Check the required fields and shorten any long entries.",
  UNLOCK_FAILED: "Could not unlock the vault. Check your master password.",
  UNAUTHORIZED_SESSION: "Sign in again to access your vault.",
  VAULT_LOCKED: "The vault is locked.",
  VAULT_ALREADY_EXISTS:
    "A vault already exists. Check its status and unlock it.",
  CREDENTIAL_NOT_FOUND: "This entry no longer exists. Refresh the list.",
  INTEGRITY_FAILURE:
    "The vault data could not be verified. The vault is locked.",
  STORAGE_FAILURE:
    "Could not access or save the vault file. Refresh before retrying.",
  BRIDGE_TIMEOUT:
    "The vault did not respond in time. Check its status before retrying.",
  BRIDGE_ERROR: "The local vault service is unavailable.",
}
const labels = {
  title: "Title",
  username: "Username",
  password: "Password",
  url: "Website",
  notes: "Notes",
}
const fields = Object.keys(labels) as (keyof Fields)[]
type Panel =
  | { mode: "add" }
  | { mode: "view" | "edit"; entry: Detail }
  | { mode: "delete"; entry: Summary }

export function VaultPage({ session }: { session: SessionController }) {
  const api = window.desktopVault
  const [state, setState] = useState<VaultState | null>(null)
  const [entries, setEntries] = useState<Summary[]>([])
  const [panel, setPanel] = useState<Panel | null>(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState("")
  const generation = useRef(0)
  const inFlight = useRef(false)
  const clear = useRef<(code?: string) => void>(() => {})
  useEffect(() => {
    const invalidate = () => {
      generation.current++
    }
    clear.current = (code) => {
      invalidate()
      inFlight.current = false
      setBusy(false)
      setEntries([])
      setPanel(null)
      setState(null)
      setMessage(
        code
          ? (messages[code] ??
              "The vault service could not complete the request.")
          : ""
      )
    }
    const unsubscribe = api?.onInvalidated((code) => clear.current(code))
    const unsubscribeSession = session.subscribe(() => {
      if (!session.trusted()) clear.current("UNAUTHORIZED_SESSION")
    })
    return () => {
      invalidate()
      unsubscribe?.()
      unsubscribeSession()
      void api?.lock().catch(() => {})
    }
  }, [api, session])

  async function run<T>(
    request: (isCurrent: () => boolean) => Promise<Reply<T>>,
    accept: (value: T) => void
  ) {
    if (inFlight.current || !session.trusted()) return
    const current = generation.current
    const isCurrent = () => current === generation.current && session.trusted()
    inFlight.current = true
    setBusy(true)
    setMessage("")
    try {
      const reply = await request(isCurrent)
      if (!isCurrent()) return
      if (reply.ok) accept(reply.result)
      else {
        if (["VAULT_LOCKED", "UNAUTHORIZED_SESSION"].includes(reply.code))
          clear.current(reply.code)
        else
          setMessage(
            messages[reply.code] ??
              "The vault service could not complete the request."
          )
      }
    } catch {
      if (current === generation.current) clear.current("BRIDGE_ERROR")
    } finally {
      if (current === generation.current) {
        inFlight.current = false
        setBusy(false)
      }
    }
  }

  async function readState(
    isCurrent: () => boolean
  ): Promise<Reply<{ state: VaultState; entries: Summary[] }>> {
    const status = await api!.status()
    if (!status.ok) return status
    if (!isCurrent()) return { ok: false, code: "UNAUTHORIZED_SESSION" }
    if (status.result.state !== "unlocked")
      return { ok: true, result: { state: status.result.state, entries: [] } }
    const list = await api!.list()
    return list.ok
      ? { ok: true, result: { state: "unlocked", entries: list.result } }
      : list
  }

  function acceptState(result: { state: VaultState; entries: Summary[] }) {
    setState(result.state)
    setEntries(result.entries)
    setPanel(null)
  }

  function passwordSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const data = new FormData(form)
    const password = String(data.get("master_password") ?? "")
    if (state === "not_created" && password !== data.get("confirm")) {
      form.reset()
      setMessage("The master passwords do not match.")
      return
    }
    form.reset()
    void run(async (isCurrent) => {
      const reply =
        state === "not_created"
          ? await api!.create(password)
          : await api!.unlock(password)
      return reply.ok ? readState(isCurrent) : reply
    }, acceptState)
  }

  function saveEntry(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const values = {
      title: String(form.get("title")),
      username: String(form.get("username")),
      password: String(form.get("password")),
      url: String(form.get("url")),
      notes: String(form.get("notes")),
    }
    const id = panel?.mode === "edit" ? panel.entry.record_id : null
    event.currentTarget.reset()
    setPanel(null)
    void run(async (isCurrent) => {
      const reply = id ? await api!.update(id, values) : await api!.add(values)
      if (!reply.ok) return reply
      return isCurrent()
        ? api!.list()
        : { ok: false, code: "UNAUTHORIZED_SESSION" }
    }, setEntries)
  }

  function detail(id: string, mode: "view" | "edit") {
    setPanel(null)
    void run(
      () => api!.get(id),
      (entry) => setPanel({ mode, entry })
    )
  }

  if (!api) return <p>The vault is available in the desktop app.</p>

  return (
    <section
      className="space-y-5 rounded-xl border border-border bg-card/40 p-6"
      aria-label="Password vault"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <StatusBadge
            tone={
              state === "unlocked"
                ? "warning"
                : state === "locked"
                  ? "success"
                  : "neutral"
            }
          >
            {state === "unlocked"
              ? "Unlocked"
              : state === "locked"
                ? "Locked"
                : state === "not_created"
                  ? "No vault"
                  : "Unknown"}
          </StatusBadge>
        <p role="status" className="text-sm text-muted-foreground">
          {message ||
            (busy
              ? "Working…"
              : state === "not_created"
                ? "No vault yet."
                : state === "unlocked"
                  ? "Vault unlocked."
                  : state === "locked"
                    ? "Vault locked."
                    : "Check your vault status to continue.")}
        </p>
        </div>
        {(state === "unlocked" || busy) && (
          <Button
            variant="outline"
            onClick={() => {
              clear.current("VAULT_LOCKED")
              void api.lock().catch(() => {})
            }}
          >
            <Lock aria-hidden="true" className="size-4" />
            Lock vault
          </Button>
        )}
      </div>
      {state === null && (
        <Button
          disabled={busy}
          onClick={() => void run(readState, acceptState)}
        >
          Check vault status
        </Button>
      )}
      {(state === "not_created" || state === "locked") && (
        <form
          onSubmit={passwordSubmit}
          className="max-w-md space-y-4"
          key={state}
        >
          <label className="block space-y-1">
            <span>Master password</span>
            <Input
              name="master_password"
              type="password"
              autoComplete={state === "not_created" ? "new-password" : "off"}
              required
              maxLength={4096}
            />
          </label>
          {state === "not_created" && (
            <label className="block space-y-1">
              <span>Confirm master password</span>
              <Input
                name="confirm"
                type="password"
                autoComplete="new-password"
                required
                maxLength={4096}
              />
            </label>
          )}
          <Button disabled={busy} type="submit">
            {state === "not_created" ? "Create vault" : "Unlock vault"}
          </Button>
        </form>
      )}
      {state === "unlocked" && (
        <>
          <div className="flex gap-3">
            <Button disabled={busy} onClick={() => setPanel({ mode: "add" })}>
              <Plus aria-hidden="true" className="size-4" />
              Add entry
            </Button>
            <Button
              disabled={busy}
              variant="outline"
              onClick={() => {
                setPanel(null)
                void run(api.list, setEntries)
              }}
            >
              <RefreshCw aria-hidden="true" className="size-4" />
              Refresh entries
            </Button>
          </div>
          {entries.length === 0 && (
            <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-border py-10 text-center">
              <KeyRound aria-hidden="true" className="size-8 text-muted-foreground" />
              <p>No entries yet.</p>
              <p className="text-sm text-muted-foreground">
                Add your first credential. It is encrypted before it is saved.
              </p>
            </div>
          )}
          <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border">
            {entries.map((entry) => (
              <li
                key={entry.record_id}
                className="flex flex-wrap items-center justify-between gap-3 bg-card/60 px-4 py-3"
              >
                <div className="flex min-w-0 items-center gap-3">
                  <span
                    aria-hidden="true"
                    className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-primary/15 text-base font-semibold text-primary uppercase"
                  >
                    {(entry.title || "?").charAt(0)}
                  </span>
                  <div className="min-w-0 break-words">
                    <p className="font-semibold">{entry.title}</p>
                    <p className="text-sm text-muted-foreground">
                      {entry.username} {entry.url}
                    </p>
                  </div>
                </div>
                <div className="flex flex-wrap gap-2">
                  <Button
                    disabled={busy}
                    variant="outline"
                    onClick={() => detail(entry.record_id, "view")}
                  >
                    <Eye aria-hidden="true" className="size-4" />
                    Reveal
                  </Button>
                  <Button
                    disabled={busy}
                    variant="outline"
                    onClick={() => detail(entry.record_id, "edit")}
                  >
                    <Pencil aria-hidden="true" className="size-4" />
                    Edit
                  </Button>
                  <Button
                    disabled={busy}
                    variant="destructive"
                    onClick={() => setPanel({ mode: "delete", entry })}
                  >
                    <Trash2 aria-hidden="true" className="size-4" />
                    Delete
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
      {panel?.mode === "view" && (
        <section
          aria-label="Revealed entry"
          className="space-y-3 rounded-xl border border-warning/40 bg-warning/5 p-4"
        >
          <h2 className="font-semibold">{panel.entry.title}</h2>
          <p className="break-all">Password: {panel.entry.password}</p>
          {panel.entry.notes && (
            <p className="break-words whitespace-pre-wrap">
              {panel.entry.notes}
            </p>
          )}
          <Button variant="outline" onClick={() => setPanel(null)}>
            Hide entry
          </Button>
        </section>
      )}
      {(panel?.mode === "edit" || panel?.mode === "add") && (
        <form
          onSubmit={saveEntry}
          aria-label={panel.mode === "edit" ? "Edit entry" : "New entry"}
          key={panel.mode === "edit" ? panel.entry.record_id : "new"}
          className="max-w-lg space-y-3 rounded-xl border border-border bg-muted/20 p-4"
        >
          {fields.map((field) => (
            <label key={field} className="block space-y-1">
              <span>{labels[field]}</span>
              <Input
                name={field}
                type={field === "password" ? "password" : "text"}
                autoComplete="off"
                required={field === "title"}
                defaultValue={panel.mode === "edit" ? panel.entry[field] : ""}
              />
            </label>
          ))}
          <div className="flex gap-3">
            <Button disabled={busy} type="submit">
              Save entry
            </Button>
            <Button
              variant="outline"
              type="button"
              onClick={() => setPanel(null)}
            >
              Cancel
            </Button>
          </div>
        </form>
      )}
      {panel?.mode === "delete" && (
        <section
          aria-label="Confirm deletion"
          className="space-y-3 rounded-xl border border-destructive/40 bg-destructive/5 p-4"
        >
          <p>
            Delete <strong>{panel.entry.title}</strong> from this vault?
          </p>
          <div className="flex gap-3">
            <Button
              variant="destructive"
              disabled={busy}
              onClick={() => {
                const id = panel.entry.record_id
                setPanel(null)
                void run(async (isCurrent) => {
                  const reply = await api.delete(id)
                  if (!reply.ok) return reply
                  return isCurrent()
                    ? api.list()
                    : { ok: false, code: "UNAUTHORIZED_SESSION" }
                }, setEntries)
              }}
            >
              Confirm delete
            </Button>
            <Button variant="outline" onClick={() => setPanel(null)}>
              Cancel
            </Button>
          </div>
        </section>
      )}
    </section>
  )
}
