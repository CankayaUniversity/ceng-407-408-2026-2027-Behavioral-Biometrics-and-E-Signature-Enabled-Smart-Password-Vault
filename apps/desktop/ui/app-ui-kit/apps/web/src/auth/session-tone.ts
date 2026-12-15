import type { StatusTone } from "@workspace/ui/components/status-badge"
import type { SessionState } from "./session-controller"

/** Visual tone and short label for each backend session state. Presentation only. */
export const sessionTone: Record<SessionState, { tone: StatusTone; label: string }> = {
  TRUSTED: { tone: "success", label: "Trusted" },
  AUTH_PENDING: { tone: "info", label: "Pending" },
  SIGNED_OUT: { tone: "neutral", label: "No session" },
  SUSPICIOUS: { tone: "danger", label: "Restricted" },
  LOCKED: { tone: "danger", label: "Locked" },
  REAUTH_REQUIRED: { tone: "warning", label: "Verify now" },
  EXPIRED: { tone: "warning", label: "Expired" },
  REVOKED: { tone: "danger", label: "Revoked" },
  FAILED: { tone: "danger", label: "Failed" },
  UNAVAILABLE: { tone: "warning", label: "Offline" },
}
