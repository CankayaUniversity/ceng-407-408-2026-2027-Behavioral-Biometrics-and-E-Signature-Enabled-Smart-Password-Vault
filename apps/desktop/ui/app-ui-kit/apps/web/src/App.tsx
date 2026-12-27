import { useEffect, useRef } from "react"
import {
  LayoutDashboard,
  LockKeyhole,
  LogIn,
  LogOut,
  ShieldAlert,
  ShieldCheck,
  UserPlus,
} from "lucide-react"

import { Button } from "@workspace/ui/components/button"
import { Navigation } from "@workspace/ui/components/navigation"
import { StatusBadge } from "@workspace/ui/components/status-badge"

import { useAppController } from "./controllers/use-app-controller"
import { VaultPage } from "./pages/vault-page"
import { LoginPage } from "./pages/login-page"
import { EnrollmentPage } from "./pages/enrollment-page"
import { DashboardPage, SecurityStatusPage } from "./pages/desktop-pages"
import { isRestricted } from "./auth/session-controller"
import { sessionTone } from "./auth/session-tone"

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
  const scroller = useRef<HTMLElement>(null)
  useEffect(() => {
    scroller.current?.scrollTo({ top: 0 })
  }, [activePage])
  const heading = useRef<HTMLHeadingElement>(null)
  const verifying = isRestricted(auth.state) && activePage === "security"
  useEffect(() => {
    // The window can come forward while someone is typing. Keep those keys off the buttons.
    if (verifying) heading.current?.focus()
  }, [verifying])
  const showSessionBar =
    auth.authenticated ||
    isRestricted(auth.state) ||
    auth.state === "AUTH_PENDING"
  const showRestrictedBanner =
    isRestricted(auth.state) && activePage !== "security"

  return (
    <div className="flex h-svh overflow-hidden bg-background text-foreground">
      <aside className="flex h-svh w-64 shrink-0 flex-col overflow-y-auto border-r border-sidebar-border bg-sidebar p-4">
        <div className="mb-8 flex items-center gap-3 px-2 py-3">
          <div className="flex size-10 items-center justify-center rounded-xl bg-primary/15 text-primary ring-1 ring-primary/30">
            <ShieldCheck aria-hidden="true" className="size-6" />
          </div>

          <div>
            <p className="font-semibold tracking-tight">Heisenberg Vault</p>
            <p className="text-xs text-muted-foreground">Security Workspace</p>
          </div>
        </div>

        <Navigation
          items={navigationItems.map((item) => ({
            ...item,
            disabled:
              isRestricted(auth.state) &&
              ["dashboard", "vault"].includes(item.id),
            hint:
              isRestricted(auth.state) &&
              ["dashboard", "vault"].includes(item.id)
                ? "Unavailable while the session is restricted. Verify on Security Status."
                : undefined,
          }))}
          activeId={activePage}
          onNavigate={navigate}
          ariaLabel="Main navigation"
          className="w-full border-0 bg-transparent p-0"
        />

        <div className="mt-auto space-y-3 rounded-xl border border-sidebar-border bg-card/60 p-3">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs text-muted-foreground">Session</span>
            <StatusBadge
              tone={sessionTone[auth.state].tone}
              pulse={auth.state === "AUTH_PENDING"}
            >
              {sessionTone[auth.state].label}
            </StatusBadge>
          </div>
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs text-muted-foreground">Device</span>
            <StatusBadge tone={auth.device_ready ? "success" : "neutral"}>
              {auth.device_ready
                ? "Simulator enrolled"
                : auth.reason === "DEVICE_SAVED"
                  ? "Simulator saved"
                  : "Not loaded"}
            </StatusBadge>
          </div>
          <p className="text-[11px] leading-4 text-muted-foreground">
            Simulated fingerprint device. No physical sensor is used.
          </p>
        </div>
      </aside>

      <main
        ref={scroller}
        className="relative min-w-0 flex-1 overflow-y-auto"
      >
        {(showSessionBar || showRestrictedBanner) && (
          <div
            className={`sticky top-0 z-20 space-y-3 border-b border-border bg-background/90 px-8 py-3 backdrop-blur ${
              // Only when a sign-in starts. A restriction shows at once.
              auth.state === "AUTH_PENDING" ? "bar-enter" : ""
            }`}
          >
        {showSessionBar && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-card/60 px-4 py-2.5">
            <p role="status" className="flex items-center gap-2 text-sm">
              <StatusBadge
                tone={sessionTone[auth.state].tone}
                pulse={auth.state === "AUTH_PENDING"}
              >
                Session: {auth.state}
              </StatusBadge>
            </p>
            <Button
              variant="outline"
              size="sm"
              onClick={() => void session.run("logout")}
            >
              <LogOut aria-hidden="true" className="size-4" />
              Sign out of application
            </Button>
          </div>
        )}
        {showRestrictedBanner && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-destructive/40 bg-destructive/10 px-4 py-3 text-destructive">
            <p className="flex items-center gap-2 text-sm font-medium">
              <ShieldAlert aria-hidden="true" className="size-5" />
              Your session is restricted. Vault and credential access are paused.
            </p>
            <Button size="sm" variant="destructive" onClick={() => void navigate("security")}>
              Open Security Status
            </Button>
          </div>
        )}
          </div>
        )}
        <div className="mx-auto w-full max-w-6xl px-8 py-8">
        <header className="mb-8 border-b border-border pb-6">
          <p className="mb-2 text-xs tracking-widest text-muted-foreground uppercase">
            Workspace
          </p>
          <h1
            ref={heading}
            tabIndex={-1}
            onKeyDown={(event) => {
              // Space would scroll the warning off the screen.
              if (verifying && event.key === " ") event.preventDefault()
            }}
            className="text-3xl font-semibold tracking-tight outline-none"
          >
            <span
              key={activePage}
              className={activePage === "security" ? "block" : "page-enter block"}
            >
              {pageTitle}
            </span>
          </h1>
        </header>

        {activePage === "login" && (
          <div className="page-enter">
            <LoginPage
              auth={auth}
              session={session}
              onPreview={() => void navigate("preview")}
              onEnroll={() => void navigate("enrollment")}
              onSignedIn={() => void navigate("dashboard")}
            />
          </div>
        )}

        {activePage === "dashboard" && (
          <div className="page-enter">
            <DashboardPage auth={auth} onNavigate={(page) => void navigate(page)} />
          </div>
        )}
        {activePage === "vault" && (
          <div className="page-enter">
            <VaultPage session={session} />
          </div>
        )}
        {activePage === "preview" && (
          <div className="page-enter">
            <DashboardPage />
          </div>
        )}

        {activePage === "security" && (
          <SecurityStatusPage
            auth={auth}
            session={session}
            onLogin={() => void navigate("login")}
          />
        )}
        <section
          hidden={activePage !== "enrollment"}
          className="page-enter"
          aria-label="User and device enrollment"
        >
          <EnrollmentPage />
        </section>
        </div>
      </main>
    </div>
  )
}
