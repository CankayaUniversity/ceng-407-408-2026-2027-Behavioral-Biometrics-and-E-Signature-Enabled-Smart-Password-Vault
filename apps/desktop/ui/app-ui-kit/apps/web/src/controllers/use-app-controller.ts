import { useEffect, useRef, useState, useSyncExternalStore } from "react"
import { isRestricted, SessionController } from "../auth/session-controller"
import type { SessionState } from "../auth/session-controller"

export type PageId =
  "login" | "dashboard" | "security" | "enrollment" | "preview" | "vault"
export const PAGE_TITLES: Record<PageId, string> = {
  login: "Login",
  dashboard: "Dashboard",
  security: "Security Status",
  enrollment: "Enrollment",
  preview: "Demo Preview",
  vault: "Password Vault",
}

function blockedPage(state: SessionState): PageId {
  return isRestricted(state) ||
    ["EXPIRED", "REVOKED", "FAILED", "UNAVAILABLE"].includes(state)
    ? "security"
    : "login"
}

function isProtected(page: PageId) {
  return page === "dashboard" || page === "vault"
}

export function useAppController() {
  const navigationGeneration = useRef(0)
  const [page, setPage] = useState<PageId>("login")
  const [session] = useState(() => new SessionController(window.desktopAuth))
  const auth = useSyncExternalStore(session.subscribe, session.getSnapshot)
  useEffect(() => {
    let ticks = 0
    void session.refresh()
    const timer = setInterval(() => {
      session.expireLocally()
      if (++ticks % 5 === 0) void session.refresh()
    }, 1000)
    const unsubscribe = window.desktopAuth?.onInvalidated?.(() => {
      session.invalidate()
      void session.refresh()
    })
    let wasRestricted = false
    const unsubscribeSession = session.subscribe(() => {
      const { state, reason } = session.getSnapshot()
      const restricted = isRestricted(state)
      // Show the verification page once, from any page. Leaving it afterwards stays possible.
      if (restricted && !wasRestricted) setPage("security")
      wasRestricted = restricted
      if (session.trusted() || reason === "SESSION_INVALIDATED") return
      setPage((current) =>
        isProtected(current) ? blockedPage(state) : current
      )
    })
    return () => {
      clearInterval(timer)
      unsubscribe?.()
      unsubscribeSession()
    }
  }, [session])
  const activePage =
    isProtected(page) && !session.trusted() ? blockedPage(auth.state) : page
  async function navigate(next: string) {
    const generation = ++navigationGeneration.current
    if (next === "dashboard" || next === "vault") {
      const confirmed = await session.refresh()
      if (generation === navigationGeneration.current)
        setPage(
          confirmed && session.trusted()
            ? next
            : blockedPage(session.getSnapshot().state)
        )
      return
    }
    if (["login", "security", "enrollment", "preview"].includes(next)) {
      const pending = session.getSnapshot()
      if (
        next !== "login" &&
        !session.trusted() &&
        (pending.busy || pending.state === "AUTH_PENDING")
      ) {
        void session.run("logout")
      }
      setPage(next as PageId)
    }
  }

  return {
    activePage,
    pageTitle: PAGE_TITLES[activePage],
    navigate,
    session,
    auth,
  }
}
