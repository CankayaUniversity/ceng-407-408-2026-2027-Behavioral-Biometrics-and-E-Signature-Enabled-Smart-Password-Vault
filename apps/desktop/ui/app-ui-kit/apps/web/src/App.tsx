import {
  LayoutDashboard,
  LockKeyhole,
  LogIn,
  ShieldCheck,
  UserPlus,
} from "lucide-react"
import { LayoutDashboard, LogIn, ShieldCheck, UserPlus } from "lucide-react"

import { Badge } from "@workspace/ui/components/badge"
import { Navigation } from "@workspace/ui/components/navigation"

import { useAppController } from "./controllers/use-app-controller"
import { VaultPage } from "./pages/vault-page"
import { LoginPage } from "./pages/login-page"
import { EnrollmentPage } from "./pages/enrollment-page"
import { DashboardPage, SecurityStatusPage } from "./pages/desktop-pages"

const navigationItems = [
  {
    id: "enrollment",
    label: "Enrollment",
    icon: <UserPlus aria-hidden="true" className="size-4" />,
  },
  {
    id: "login",
    label: "Login",
    icon: <LogIn aria-hidden="true" className="size-4" />,
  },
  {
    id: "dashboard",
    label: "Dashboard",
    icon: <LayoutDashboard aria-hidden="true" className="size-4" />,
  },
  {
    id: "vault",
    label: "Vault",
    icon: <LockKeyhole aria-hidden="true" className="size-4" />,
  },
  {
    id: "security",
    label: "Security Status",
    icon: <ShieldCheck aria-hidden="true" className="size-4" />,
  },
]

export function App() {
  const { activePage, pageTitle, navigate, session, auth } = useAppController()

  return (
    <div className="flex min-h-svh bg-background text-foreground">
      <aside className="flex w-64 shrink-0 flex-col border-r border-sidebar-border bg-sidebar p-4">
        <div className="mb-8 flex items-center gap-3 px-2 py-3">
          <div className="flex size-10 items-center justify-center rounded-xl bg-primary/10 text-primary">
            <ShieldCheck aria-hidden="true" className="size-6" />
          </div>

          <div>
            <p className="font-semibold tracking-tight">Aegis Vault</p>
            <p className="text-xs text-muted-foreground">Security Workspace</p>
          </div>
        </div>

        <Navigation
          items={navigationItems}
          activeId={activePage}
          onNavigate={navigate}
          ariaLabel="Main navigation"
          className="w-full border-0 bg-transparent p-0"
        />

        <div className="mt-auto space-y-3 px-2 pt-8">
          <Badge variant="outline">Enrollment + behavioral verification</Badge>
          <p className="text-xs leading-5 text-muted-foreground">
            Sign in with your enrolled simulator. Behavioral verification uses
            the same session. Open Vault to manage local credentials.
            the same session. Vault access remains unavailable.
          </p>
        </div>
      </aside>

      <main className="min-w-0 flex-1 p-8">
        {(auth.authenticated || auth.state === "AUTH_PENDING") && (
          <div className="mb-4 flex items-center justify-between">
            <p role="status">Session: {auth.state}</p>
            <button
              className="rounded border border-border px-4 py-2"
              onClick={() => void session.run("logout")}
            >
              Sign out of application
            </button>
          </div>
        )}
        <header className="mb-8 border-b border-border pb-6">
          <p className="mb-2 text-xs tracking-widest text-muted-foreground uppercase">
            Workspace
          </p>
          <h1 className="text-3xl font-semibold tracking-tight">{pageTitle}</h1>
        </header>

        {activePage === "login" && (
          <LoginPage
            auth={auth}
            session={session}
            onPreview={() => void navigate("preview")}
            onEnroll={() => void navigate("enrollment")}
            onSignedIn={() => void navigate("dashboard")}
          />
        )}

        {activePage === "dashboard" && <DashboardPage auth={auth} />}
        {activePage === "vault" && <VaultPage />}
        {activePage === "preview" && <DashboardPage />}

        {activePage === "security" && (
          <SecurityStatusPage authenticated={auth.authenticated} />
        )}
        <section
          hidden={activePage !== "enrollment"}
          aria-label="User and device enrollment"
        >
          <EnrollmentPage />
        </section>
      </main>
    </div>
  )
}
