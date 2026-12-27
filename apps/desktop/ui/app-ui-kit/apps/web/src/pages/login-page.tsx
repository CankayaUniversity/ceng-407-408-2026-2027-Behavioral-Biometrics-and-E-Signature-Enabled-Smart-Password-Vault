import { useEffect, useRef } from "react"
import { Check, Fingerprint, LogIn, ShieldCheck, UserPlus } from "lucide-react"
import { Button } from "@workspace/ui/components/button"
import { StatusBadge } from "@workspace/ui/components/status-badge"
import { sessionTone } from "../auth/session-tone"
import type { AuthSnapshot } from "../auth/session-controller"
import { SessionController } from "../auth/session-controller"

const messages: Record<string, string> = {
  SESSION_INVALIDATED:
    "Your session or device connection changed. Sign in again, or enroll the device if it is unavailable.",
  RE_ENROLLMENT_REQUIRED:
    "Complete local user and device enrollment before signing in.",
  DEVICE_IDENTITY_UNREADABLE:
    "The saved device could not be opened. Check your OS key store and retry. If the key is lost, ask for device recovery.",
  DEVICE_IDENTITY_SAVE_FAILED:
    "The paired device has not been saved. Return to Enrollment and retry the failed step.",
  DEVICE_STORAGE_UNAVAILABLE:
    "The operating system's secure storage is unavailable. Unlock it and try again.",
  CHALLENGE_REJECTED:
    "The backend could not accept this device. Check that it is still registered and has not been revoked.",
  SCAN_REJECTED:
    "The simulated finger scan failed. Start a new sign-in attempt.",
  REPLAY_REJECTED: "This attempt has already been used. Start a fresh sign-in.",
  DEVICE_UNAVAILABLE:
    "The simulator disconnected. Reconnect it and begin a new sign-in. The previous attempt cannot be resumed.",
  INVALID_LOGIN_RESPONSE:
    "The sign-in response could not be verified. Begin a new sign-in.",
  DEVICE_MISMATCH:
    "The response belongs to another device. Sign-in was rejected.",
  CHALLENGE_EXPIRED: "The sign-in attempt expired. Start a new attempt.",
  SESSION_EXPIRED: "Your session expired. Sign in again.",
  SESSION_REJECTED: "Your session is no longer accepted. Sign in again.",
  SESSION_RESTRICTED:
    "Your session is restricted. Protected views are unavailable.",
  BACKEND_UNAVAILABLE:
    "The local backend is unavailable. Check that it is running, then start a new attempt.",
  BRIDGE_UNAVAILABLE:
    "The desktop connection is unavailable. Open the desktop app and check its Python setup.",
  OUTCOME_UNKNOWN:
    "The result could not be confirmed. You remain signed out; start a fresh attempt when the connection is available.",
  REVOKE_UNCONFIRMED:
    "Signed out locally. The server could not confirm revocation; this app discarded its session credential.",
}
// Long enough to see the accepted scan before the dashboard opens.
const SIGNED_IN_PAUSE_MS = 600

export function LoginPage({
  auth,
  session,
  onEnroll,
  onPreview,
  onSignedIn,
}: {
  auth: AuthSnapshot
  session: SessionController
  onEnroll: () => void
  onPreview: () => void
  onSignedIn: () => void
}) {
  const timer = useRef<number | undefined>(undefined)
  const mounted = useRef(false)
  useEffect(() => {
    mounted.current = true
    return () => {
      // Someone who opened another page meanwhile stays there.
      mounted.current = false
      window.clearTimeout(timer.current)
    }
  }, [])
  async function complete(success: boolean) {
    if (!(await session.run("complete", success)) || !mounted.current) return
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches
    timer.current = window.setTimeout(onSignedIn, still ? 0 : SIGNED_IN_PAUSE_MS)
  }
  return (
    <section
      className="mx-auto max-w-2xl space-y-5 rounded-2xl border border-border bg-card/60 p-8 shadow-sm"
      aria-label="Desktop sign-in"
    >
      <div className="flex items-start justify-between gap-4">
        <div className="flex items-center gap-4">
          {auth.authenticated ? (
            <span
              key="done"
              className="scan-done flex size-12 items-center justify-center rounded-xl bg-success/15 text-success ring-1 ring-success/40"
            >
              <Check aria-hidden="true" className="size-7" />
            </span>
          ) : (
            <span
              key="scan"
              className={`flex size-12 items-center justify-center rounded-xl bg-primary/15 text-primary ring-1 ring-primary/30 ${
                auth.state === "AUTH_PENDING" ? "scan-wait" : ""
              }`}
            >
              <Fingerprint aria-hidden="true" className="size-7" />
            </span>
          )}
          <h2 className="text-xl font-semibold">Sign in to Heisenberg Vault</h2>
        </div>
        <StatusBadge
          tone={sessionTone[auth.state].tone}
          pulse={auth.state === "AUTH_PENDING"}
        >
          {sessionTone[auth.state].label}
        </StatusBadge>
      </div>
      <p className="text-sm text-muted-foreground">
        Use your enrolled simulator device. This is a
        simulated fingerprint scan; the backend still verifies a fresh signed
        response. Signing in does not unlock a password vault.
      </p>
      <div
        role="status"
        aria-live="polite"
        className="space-y-1 rounded-lg border border-border bg-muted/30 p-4 text-sm"
      >
        <p className="font-medium">Authentication: {auth.state}</p>
        {auth.busy && (
          <p>
            {auth.phase === "requesting"
              ? "Requesting a new sign-in attempt…"
              : auth.phase === "verifying"
                ? "Verifying signed device response…"
                : "Signing out…"}
          </p>
        )}
        <p>
          {auth.device_ready
            ? "Enrolled simulator ready."
            : auth.reason === "DEVICE_SAVED"
              ? "Saved simulator found. Choose Begin sign-in to restore it."
              : "No simulator loaded."}
        </p>
        {auth.expires_at && (
          <p>
            {auth.state === "AUTH_PENDING" ? "Attempt" : "Session"} expires:{" "}
            {new Date(auth.expires_at).toLocaleTimeString()}
          </p>
        )}
        {messages[auth.reason] && <p>{messages[auth.reason]}</p>}
        {["FAILED", "UNAVAILABLE"].includes(auth.state) &&
          !messages[auth.reason] && (
            <p>
              Sign-in could not be confirmed. Start a fresh attempt or check
              local enrollment.
            </p>
          )}
      </div>
      <div className="flex flex-wrap gap-3">
        <Button
          disabled={
            auth.busy || auth.state === "AUTH_PENDING" || auth.authenticated
          }
          onClick={() => void session.run("begin")}
        >
          <LogIn aria-hidden="true" className="size-4" />
          Begin sign-in
        </Button>
        {auth.state === "AUTH_PENDING" && (
          <>
            <Button
              variant="success"
              className="page-enter"
              disabled={auth.busy}
              onClick={() => void complete(true)}
            >
              <ShieldCheck aria-hidden="true" className="size-4" />
              Simulate successful finger scan
            </Button>
            <Button
              variant="destructive"
              className="page-enter"
              disabled={auth.busy}
              onClick={() => void complete(false)}
            >
              Simulate failed finger scan
            </Button>
          </>
        )}
        {(auth.busy || auth.state === "AUTH_PENDING" || auth.authenticated) && (
          <Button variant="outline" onClick={() => void session.run("logout")}>
            {auth.authenticated ? "Sign out" : "Cancel sign-in"}
          </Button>
        )}
        <Button variant="outline" onClick={onEnroll}>
          <UserPlus aria-hidden="true" className="size-4" />
          Create user and enroll device
        </Button>
        <Button variant="ghost" onClick={onPreview}>
          Explore demo workspace
        </Button>
        {auth.authenticated && (
          <Button onClick={onSignedIn}>Open dashboard</Button>
        )}
      </div>
      <p className="text-sm text-muted-foreground">
        After restarting on macOS, use Begin sign-in with your saved
        simulator. Windows is untested and Linux requires a new enrollment
        after exit.
        Demo Preview cannot authorize access to your vault.
      </p>
    </section>
  )
}
