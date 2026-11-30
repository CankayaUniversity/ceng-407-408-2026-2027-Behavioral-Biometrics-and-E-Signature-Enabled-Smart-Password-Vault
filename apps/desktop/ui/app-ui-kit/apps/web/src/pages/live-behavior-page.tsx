import { useEffect, useRef, useState, useSyncExternalStore } from "react"
import { Button } from "@workspace/ui/components/button"
import { LiveController } from "../behavior/live-controller"
import { eligibleCode } from "../behavior/timing"

export function LiveBehaviorPage() {
  const [controller] = useState(() => new LiveController(window.liveBehavior))
  const state = useSyncExternalStore(
    controller.subscribe,
    controller.getSnapshot
  )
  const area = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const timer = setInterval(() => {
      void controller.tick()
    }, 500)
    const hidden = () => {
      if (document.hidden) controller.interrupt()
    }
    const blur = () => controller.interrupt()
    document.addEventListener("visibilitychange", hidden)
    window.addEventListener("blur", blur)
    return () => {
      clearInterval(timer)
      document.removeEventListener("visibilitychange", hidden)
      window.removeEventListener("blur", blur)
      controller.close()
    }
  }, [controller])
  async function start(mode: "enroll" | "verify") {
    if (await controller.command(mode)) area.current?.focus()
  }
  const result = state.result
  return (
    <section
      className="space-y-5 rounded-xl border border-border p-6"
      aria-label="Live behavioral verification"
    >
      <h2 className="text-xl font-semibold">Live behavioral verification</h2>
      <p>
        First complete local user/device enrollment. Sign in below using that
        enrolled simulator. Only timing inside the practice area is measured;
        other fields and applications are never monitored.
      </p>
      <div className="flex flex-wrap gap-3">
        <Button
          disabled={state.busy || state.active}
          onClick={() => void controller.command("login")}
        >
          Sign in with enrolled simulator
        </Button>
        <Button
          variant="outline"
          onClick={() => void controller.command("logout")}
        >
          Sign out
        </Button>
      </div>
      <p>
        Simulator mode: the sign-in button simulates a successful finger scan
        and submits a signed device response to the backend. A behavioral match
        does not unlock a vault.
      </p>
      <label className="flex gap-2">
        <input
          type="checkbox"
          checked={state.consent}
          onChange={(event) => controller.setConsent(event.target.checked)}
        />
        I consent to timing collection in this practice area and local storage
        of my behavioral profile.
      </label>
      <div className="flex flex-wrap gap-3">
        <Button
          disabled={
            !state.consent ||
            !result.authenticated ||
            state.busy ||
            state.active
          }
          onClick={() => void start("enroll")}
        >
          Start enrollment recording
        </Button>
        <Button
          disabled={!result.authenticated || state.busy || state.active}
          onClick={() => void controller.command("finish")}
        >
          Save profile
        </Button>
        <Button
          disabled={
            !state.consent ||
            !result.authenticated ||
            !result.model_ready ||
            state.busy ||
            state.active
          }
          onClick={() => void start("verify")}
        >
          Start live verification
        </Button>
        <Button
          variant="outline"
          onClick={() => void controller.command("pause")}
        >
          Pause live collection
        </Button>
        <Button
          variant="outline"
          disabled={!result.authenticated}
          onClick={() => void controller.command("delete")}
        >
          Delete my behavioral profile
        </Button>
      </div>
      <p>
        Complete at least two separate enrollment recordings of 100 valid
        presses each, then save your profile. Enrollment automatically pauses
        after each full recording. Start verification for a new recording.
      </p>
      <div
        ref={area}
        role="textbox"
        tabIndex={state.active ? 0 : -1}
        aria-label="Timing practice area"
        aria-readonly="true"
        className="rounded-lg border border-border p-8 focus:outline-2 focus:outline-primary"
        onBlur={() => controller.interrupt()}
        onPaste={(event) => {
          event.preventDefault()
          controller.interrupt()
        }}
        onCompositionStart={() => controller.interrupt()}
        onKeyDown={(event) => {
          if (event.code === "Tab") return
          event.preventDefault()
          if (event.code === "ShiftLeft" || event.code === "ShiftRight") return
          if (
            event.ctrlKey ||
            event.altKey ||
            event.metaKey ||
            event.nativeEvent.isComposing ||
            !eligibleCode(event.code)
          ) {
            controller.interrupt()
            return
          }
          controller.down(event.code, performance.now(), event.repeat)
        }}
        onKeyUp={(event) => {
          if (eligibleCode(event.code))
            controller.up(event.code, performance.now(), event.repeat)
        }}
      >
        {state.active
          ? "Type normally here. Text is neither displayed nor retained."
          : "Start a recording to enable this area."}
      </div>
      <div role="status" aria-live="polite">
        <p>Live status: {result.status}</p>
        <p>
          Session: {result.authenticated ? "signed-in" : "not signed-in"};
          collection: {state.active ? "active" : "paused"}
        </p>
        <p>
          Valid presses in this recording: {state.observed}; pending enrollment
          recordings: {result.enrollment_sessions ?? 0}
        </p>
        <p>Profile: {result.model_ready ? "ready" : "not ready"}</p>
        {result.verification && (
          <p>
            Behavioral observation: {result.verification.reason}; distance{" "}
            {result.verification.distance?.toFixed(3)}. No access decision.
          </p>
        )}
        {result.quality && (
          <p>
            Transition coverage:{" "}
            {(result.quality.down_down_coverage * 100).toFixed(0)}% /{" "}
            {(result.quality.flight_coverage * 100).toFixed(0)}%
          </p>
        )}
      </div>
      <p className="text-sm text-muted-foreground">
        Leaving the area, switching windows, shortcuts or composition pause
        collection and clear an incomplete window. Leaving this page signs out.
        Only profile summaries are saved locally. The current comparison
        threshold is uncalibrated and is not a confidence percentage.
      </p>
    </section>
  )
}
