import { LiveBehaviorPage } from "./live-behavior-page"
import { BehaviorPage } from "./behavior-page"
import type {
  AuthSnapshot,
  SessionController,
} from "../auth/session-controller"
import { SecurityAlert } from "./security-alert"
import type { ReactNode } from "react"
import { Activity, Fingerprint, LockKeyhole, ShieldAlert, ShieldCheck } from "lucide-react"
import { Button } from "@workspace/ui/components/button"
import { StatusBadge } from "@workspace/ui/components/status-badge"
import type { StatusTone } from "@workspace/ui/components/status-badge"
import { isRestricted } from "../auth/session-controller"
import { sessionTone } from "../auth/session-tone"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@workspace/ui/components/card"

type Card = {
  title: string
  icon: ReactNode
  tone: StatusTone
  status: string
  description: string
}

export function DashboardPage({
  auth,
  onNavigate,
}: {
  auth?: AuthSnapshot
  onNavigate?: (page: string) => void
}) {
  const live = Boolean(auth?.authenticated)
  const state = auth?.state
  const restricted = state ? isRestricted(state) : false

  const sessionCard: Card = live
    ? {
        title: "Session",
        icon: <ShieldCheck aria-hidden="true" className="size-5" />,
        tone: sessionTone[auth!.state].tone,
        status: auth!.state,
        description: "Confirmed through the private backend session credential.",
      }
    : auth && state !== "SIGNED_OUT"
      ? {
          title: "Session",
          icon: <ShieldAlert aria-hidden="true" className="size-5" />,
          tone: sessionTone[state!].tone,
          status: state!,
          description: "Protected views stay closed until a fresh signed login.",
        }
      : {
          title: "Session",
          icon: <ShieldCheck aria-hidden="true" className="size-5" />,
          tone: "neutral",
          status: "Preview only",
          description: "A fresh signed device login is required.",
        }
  const vaultCard: Card = {
    title: "Password vault",
    icon: <LockKeyhole aria-hidden="true" className="size-5" />,
    ...(live
      ? {
          tone: "success" as const,
          status: "Locked",
          description:
            "Opens only with your master password. It locks again when you leave the Vault page.",
        }
      : {
          tone: "neutral" as const,
          status: "Sign in required",
          description: "Sign in and use your master password to open the vault.",
        }),
  }
  const deviceCard: Card = auth?.device_ready
    ? {
        title: "Fingerprint device",
        icon: <Fingerprint aria-hidden="true" className="size-5" />,
        tone: "success",
        status: "Enrolled simulator",
        description: "Simulated fingerprint device; no real sensor.",
      }
    : {
        title: "Fingerprint device",
        icon: <Fingerprint aria-hidden="true" className="size-5" />,
        tone: "neutral",
        status: "Not connected",
        description: "The device simulator is not connected.",
      }
  const behaviorCard: Card = restricted
    ? {
        title: "Behavioral monitoring",
        icon: <Activity aria-hidden="true" className="size-5" />,
        tone: "danger",
        status: "Risk detected",
        description: "Typing behavior did not match the profile, so access was restricted.",
      }
    : live
      ? {
          title: "Behavioral monitoring",
          icon: <Activity aria-hidden="true" className="size-5" />,
          tone: "info",
          status: "Runs on Security Status",
          description: "Start live verification there. Monitoring pauses when you leave that page.",
        }
      : {
          title: "Behavioral monitoring",
          icon: <Activity aria-hidden="true" className="size-5" />,
          tone: "neutral",
          status: "Not running",
          description: "No live behavioral analysis is running.",
        }
  const cards = [sessionCard, vaultCard, deviceCard, behaviorCard]
  const hero = live
    ? {
        tone: "success" as const,
        icon: <ShieldCheck aria-hidden="true" className="size-7" />,
        title: "You are protected",
        text: "Session verified. The vault keeps its own master-password lock.",
      }
    : restricted
      ? {
          tone: "danger" as const,
          icon: <ShieldAlert aria-hidden="true" className="size-7" />,
          title: "Access restricted",
          text: "Credential access is paused. Verify your session to continue.",
        }
      : null

  return (
    <div className="space-y-6">
      <p className="text-sm text-muted-foreground">
        {auth?.authenticated
          ? "Signed-in workspace. Open Vault to manage your local credentials."
          : "Demo preview only. No authentication or credential access is provided."}
      </p>

      {hero && (
        <div
          className={
            hero.tone === "success"
              ? "flex flex-wrap items-center justify-between gap-4 rounded-xl border border-success/30 bg-success/10 p-5"
              : "flex flex-wrap items-center justify-between gap-4 rounded-xl border border-destructive/40 bg-destructive/10 p-5"
          }
        >
          <div className="flex items-center gap-4">
            <span
              className={
                hero.tone === "success"
                  ? "flex size-12 items-center justify-center rounded-full bg-success/20 text-success"
                  : "flex size-12 items-center justify-center rounded-full bg-destructive/20 text-destructive"
              }
            >
              {hero.icon}
            </span>
            <div>
              <p className="text-lg font-semibold">{hero.title}</p>
              <p className="text-sm text-muted-foreground">{hero.text}</p>
            </div>
          </div>
          {onNavigate && (
            <div className="flex flex-wrap gap-2">
              {live ? (
                <>
                  <Button size="lg" onClick={() => onNavigate("vault")}>
                    Open vault
                  </Button>
                  <Button size="lg" variant="outline" onClick={() => onNavigate("security")}>
                    Security status
                  </Button>
                </>
              ) : (
                <Button size="lg" variant="destructive" onClick={() => onNavigate("security")}>
                  Verify session
                </Button>
              )}
            </div>
          )}
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {cards.map((item) => (
          <Card key={item.title}>
            <CardHeader>
              <CardTitle className="flex items-center gap-3">
                <span className="flex size-9 items-center justify-center rounded-lg bg-muted text-muted-foreground">
                  {item.icon}
                </span>
                <h2>{item.title}</h2>
              </CardTitle>
              <CardDescription>{item.description}</CardDescription>
            </CardHeader>
            <CardContent>
              <div>
                <StatusBadge tone={item.tone}>{item.status}</StatusBadge>
              </div>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  )
}

export function SecurityStatusPage({
  auth,
  session,
  onLogin,
}: {
  auth: AuthSnapshot
  session: SessionController
  onLogin: () => void
}) {
  return (
    <div className="space-y-6">
      <SecurityAlert auth={auth} session={session} onLogin={onLogin} />
      <LiveBehaviorPage authenticated={auth.authenticated} />
      <details>
        <summary className="cursor-pointer">
          Synthetic playback demonstration
        </summary>
        <BehaviorPage />
      </details>
      <Card>
        <CardHeader>
          <CardTitle>
            <h2>Security overview</h2>
          </CardTitle>
          <CardDescription>
            Behavioral observations do not grant access to the password vault.
          </CardDescription>
        </CardHeader>

        <CardContent>
          <p className="text-sm leading-6 text-muted-foreground">
            Signed simulator session status is shown in the live panel above.
            The vault uses its own lock. Risk aggregation and automatic locking
            will be implemented separately.
          </p>
        </CardContent>
      </Card>
    </div>
  )
}
