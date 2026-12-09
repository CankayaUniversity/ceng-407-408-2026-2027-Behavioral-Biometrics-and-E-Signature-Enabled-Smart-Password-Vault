import { LiveBehaviorPage } from "./live-behavior-page"
import { BehaviorPage } from "./behavior-page"
import type {
  AuthSnapshot,
  SessionController,
} from "../auth/session-controller"
import { SecurityAlert } from "./security-alert"
import { Badge } from "@workspace/ui/components/badge"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@workspace/ui/components/card"

const dashboardCards = [
  {
    title: "Session",
    status: "Preview only",
    description: "A fresh signed device login is required.",
  },
  {
    title: "Password vault",
    status: "Unavailable",
    description: "Sign in and use your master password to open the vault.",
  },
  {
    title: "Fingerprint device",
    status: "Not connected",
    description: "The device simulator is not connected.",
  },
  {
    title: "Behavioral monitoring",
    status: "Not running",
    description: "No live behavioral analysis is running.",
  },
]

export function DashboardPage({ auth }: { auth?: AuthSnapshot }) {
  return (
    <div className="space-y-6">
      <p className="text-sm text-muted-foreground">
        {auth?.authenticated
          ? "Signed-in workspace. Open Vault to manage your local credentials."
          : "Demo preview only. No authentication or credential access is provided."}
      </p>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {dashboardCards.map((original) => {
          const item =
            auth?.authenticated && original.title === "Session"
              ? {
                  ...original,
                  status: auth.state,
                  description:
                    "Confirmed through the private backend session credential.",
                }
              : auth?.device_ready && original.title === "Fingerprint device"
                ? {
                    ...original,
                    status: "Enrolled simulator",
                    description:
                      "Simulated fingerprint device; no real sensor.",
                  }
                : original
          return (
            <Card key={item.title}>
              <CardHeader>
                <CardTitle>
                  <h2>{item.title}</h2>
                </CardTitle>
                <CardDescription>{item.description}</CardDescription>
              </CardHeader>

              <CardContent>
                <Badge variant="outline">{item.status}</Badge>
              </CardContent>
            </Card>
          )
        })}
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
