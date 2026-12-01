import { useEffect, useRef, useState, useSyncExternalStore } from "react"
import { SessionController } from "../auth/session-controller"

export type PageId =
  "login" | "dashboard" | "security" | "enrollment" | "preview" | "vault"
  "login" | "dashboard" | "security" | "enrollment" | "preview"
export const PAGE_TITLES: Record<PageId, string> = {
  login: "Login",
  dashboard: "Dashboard",
  security: "Security Status",
  enrollment: "Enrollment",
  preview: "Demo Preview",
  vault: "Password Vault",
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
    const unsubscribe = window.desktopAuth?.onInvalidated?.(session.invalidate)
    return () => {
      clearInterval(timer)
      unsubscribe?.()
    }
  }, [session])
  const activePage =
    ["dashboard", "vault"].includes(page) && !session.trusted() ? "login" : page
  async function navigate(next: string) {
    const generation = ++navigationGeneration.current
    if (next === "dashboard" || next === "vault") {
      const confirmed = await session.refresh()
      if (generation === navigationGeneration.current)
        setPage(confirmed ? next : "login")
  const activePage = page === "dashboard" && !session.trusted() ? "login" : page
  async function navigate(next: string) {
    const generation = ++navigationGeneration.current
    if (next === "dashboard") {
      const confirmed = await session.refresh()
      if (generation === navigationGeneration.current) setPage(confirmed ? "dashboard" : "login")
      return
    }
    if (["login", "security", "enrollment", "preview"].includes(next)) {
      const pending = session.getSnapshot()
      if (
        next !== "login" &&
        !session.trusted() &&
        (pending.busy || pending.state === "AUTH_PENDING")
      ) {
      if (next !== "login" && !session.trusted() && (pending.busy || pending.state === "AUTH_PENDING")) {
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
