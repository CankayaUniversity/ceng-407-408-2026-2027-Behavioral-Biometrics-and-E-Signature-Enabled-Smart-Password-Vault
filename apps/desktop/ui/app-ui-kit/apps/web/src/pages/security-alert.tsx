import { useEffect, useState, useSyncExternalStore } from "react"
import {
  Alert,
  AlertDescription,
  AlertTitle,
} from "@workspace/ui/components/alert"
import { Button } from "@workspace/ui/components/button"
import {
  CheckCircle2,
  Fingerprint,
  Info,
  ShieldAlert,
  TriangleAlert,
} from "lucide-react"
import { canReauthenticate } from "../auth/session-controller"
import type {
  AuthSnapshot,
  SessionController,
  SessionState,
} from "../auth/session-controller"
import { ReauthenticationAttempt } from "../auth/reauthentication"
import { desktopReauthenticationAPI } from "../auth/reauthentication"
import type {
  AttemptPhase,
  ReauthenticationAPI,
} from "../auth/reauthentication"

const securityMessages: Record<SessionState, [string, string]> = {
  TRUSTED: [
    "Session verified",
    "Open Vault and use your master password if the vault is locked.",
  ],
  SIGNED_OUT: [
    "Signed out",
    "Sign in with an enrolled simulator to access the vault.",
  ],
  AUTH_PENDING: [
    "Sign-in pending",
    "Complete or cancel the current sign-in attempt on the Login page.",
  ],
  SUSPICIOUS: [
    "Suspicious activity",
    "Credential access is paused while your session is restricted.",
  ],
  LOCKED: [
    "Session locked",
    "Credential access is blocked. Start a fresh sign-in.",
  ],
  REAUTH_REQUIRED: [
    "Reauthentication required",
    "Verify your session again before opening the vault.",
  ],
  EXPIRED: [
    "Session expired",
    "This session can no longer be used. Start a new sign-in.",
  ],
  REVOKED: [
    "Session revoked",
    "This session can no longer be used. Start a new sign-in.",
  ],
  FAILED: [
    "Authentication failed",
    "Authorization could not be confirmed. Start a fresh sign-in.",
  ],
  UNAVAILABLE: [
    "Security service unavailable",
    "Check the desktop and backend connection, then check session status again.",
  ],
}

const alertStyle: Record<
  SessionState,
  { variant: "default" | "success" | "warning" | "destructive"; icon: "ok" | "info" | "warn" | "alert" }
> = {
  TRUSTED: { variant: "success", icon: "ok" },
  SIGNED_OUT: { variant: "default", icon: "info" },
  AUTH_PENDING: { variant: "default", icon: "info" },
  SUSPICIOUS: { variant: "destructive", icon: "alert" },
  LOCKED: { variant: "destructive", icon: "alert" },
  REAUTH_REQUIRED: { variant: "warning", icon: "warn" },
  EXPIRED: { variant: "warning", icon: "warn" },
  REVOKED: { variant: "destructive", icon: "alert" },
  FAILED: { variant: "destructive", icon: "alert" },
  UNAVAILABLE: { variant: "warning", icon: "warn" },
}

const attemptMessages: Record<AttemptPhase, string> = {
  ready: "Ready to request a fresh challenge.",
  requesting: "Requesting a fresh challenge…",
  waiting: "Waiting for simulated fingerprint confirmation.",
  verifying:
    "Verifying the simulator response and checking session authorization…",
  confirmed:
    "Session authorization restored. Use your master password to unlock the vault.",
  failed: "Verification failed. Retry with a fresh challenge.",
  expired: "The challenge expired. Retry with a fresh challenge.",
  timeout: "The verification request timed out. Retry with a fresh challenge.",
  cancelled: "Verification cancelled.",
  limit_reached: "Reauthentication attempts exhausted. Go to sign-in to continue.",
  unavailable:
    "Verification service unavailable. Retry when the connection returns.",
}

function SimulatedSequence({ submit }: { submit: (scans: string[]) => void }) {
  const [scans, setScans] = useState<string[]>([])
  return <fieldset>
    <legend>Simulated right-hand scans ({scans.length}/3)</legend>
    {["index", "middle", "ring"].map(finger =>
      <Button key={finger} disabled={scans.length === 3}
        onClick={() => setScans(previous => [...previous, "right_" + finger])}>
        Scan {finger}
      </Button>)}
    <Button onClick={() => submit(scans)}>Verify simulated sequence</Button>
  </fieldset>
}

export function SecurityAlert({
  auth,
  session,
  onLogin,
  api,
}: {
  auth: AuthSnapshot
  session: SessionController
  onLogin: () => void
  api?: ReauthenticationAPI
}) {
  const [hostAPI] = useState(() => api ?? desktopReauthenticationAPI(window.desktopReauth))
  const [attempt] = useState(
    () =>
      new ReauthenticationAttempt(
        hostAPI,
        () => session.reauthenticationContext(),
        session.confirmReauthentication
      )
  )
  const phase = useSyncExternalStore(attempt.subscribe, attempt.getSnapshot)
  useEffect(() => {
    let previous = session.reauthenticationContext()
    const unsubscribe = session.subscribe(() => {
      attempt.sessionChanged(previous, session.trusted())
      previous = session.reauthenticationContext()
    })
    return () => {
      unsubscribe()
      attempt.cancel()
    }
  }, [attempt, session])

  const [title, description] = securityMessages[auth.state]
  const recoverable = canReauthenticate(auth.state)
  const active = ["requesting", "waiting", "verifying"].includes(phase)
  return (
    <section aria-label="Session security" className="space-y-3">
      <Alert
        variant={alertStyle[auth.state].variant}
        className={
          alertStyle[auth.state].variant === "destructive" ||
          alertStyle[auth.state].variant === "warning"
            ? "p-5"
            : undefined
        }
        role={
          auth.state === "TRUSTED" || auth.state === "SIGNED_OUT"
            ? "status"
            : "alert"
        }
      >
        {alertStyle[auth.state].icon === "ok" && (
          <CheckCircle2 aria-hidden="true" className="size-5" />
        )}
        {alertStyle[auth.state].icon === "info" && (
          <Info aria-hidden="true" className="size-5" />
        )}
        {alertStyle[auth.state].icon === "warn" && (
          <TriangleAlert aria-hidden="true" className="size-5" />
        )}
        {alertStyle[auth.state].icon === "alert" && (
          <ShieldAlert aria-hidden="true" className="size-5" />
        )}
        <AlertTitle className="text-base font-semibold">
          <h2>{title}</h2>
        </AlertTitle>
        <AlertDescription>{description}</AlertDescription>
      </Alert>
      {recoverable && !hostAPI && (
        <p className="text-sm text-muted-foreground">
          The desktop simulator bridge does not support in-session verification
          yet. You can start a fresh sign-in.
        </p>
      )}
      {hostAPI &&
        (recoverable ||
          (auth.state === "TRUSTED" && phase === "confirmed")) && (
          <p
            role="status"
            className={
              phase === "confirmed"
                ? "flex items-center gap-2 rounded-lg border border-success/30 bg-success/10 px-3 py-2 text-sm text-success"
                : ["failed", "expired", "timeout", "limit_reached"].includes(phase)
                  ? "rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive"
                  : "flex items-center gap-2 rounded-lg border border-border bg-muted/40 px-3 py-2 text-sm"
            }
          >
            {phase === "waiting" && (
              <Fingerprint aria-hidden="true" className="size-4 shrink-0" />
            )}
            {attemptMessages[phase]}
          </p>
        )}
      <div className="flex flex-wrap gap-2">
        {recoverable && (
          <Button
            disabled={!hostAPI || !session.reauthenticationContext() || active || phase === "limit_reached"}
            onClick={() => void attempt.start()}
          >
            {phase === "ready" ? "Start verification" : "Retry verification"}
          </Button>
        )}
        {recoverable && phase === "waiting" && attempt.threeFinger && (
          <SimulatedSequence submit={scans => void attempt.verify(scans)} />
        )}
        {recoverable && phase === "waiting" && !attempt.threeFinger && (
          <Button onClick={() => void attempt.verify()}>
            Confirm simulated fingerprint
          </Button>
        )}
        {recoverable && active && (
          <Button variant="outline" onClick={attempt.cancel}>
            Cancel verification
          </Button>
        )}
        {auth.state === "UNAVAILABLE" && (
          <Button variant="outline" onClick={() => void session.refresh()}>
            Check session status
          </Button>
        )}
        {auth.state !== "TRUSTED" && (
          <Button variant="outline" onClick={onLogin}>
            Go to sign-in
          </Button>
        )}
      </div>
    </section>
  )
}
