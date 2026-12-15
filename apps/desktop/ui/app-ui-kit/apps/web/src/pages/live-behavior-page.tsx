import { useEffect, useRef, useState, useSyncExternalStore } from "react"
import { Button } from "@workspace/ui/components/button"
import { StatusBadge } from "@workspace/ui/components/status-badge"
import { LiveController } from "../behavior/live-controller"
import { MIN_CALIBRATION_WINDOWS } from "../behavior/demo-calibration"
import type { ComparisonGroup } from "../behavior/demo-calibration"
import { eligibleCode } from "../behavior/timing"

const comparisonLabels: Record<ComparisonGroup, string> = {
  owner: "Profile owner",
  guest: "Guest",
}
const comparisonGroups = ["owner", "guest"] as const

/** Shows a distance against its threshold. Lower is closer to the profile. */
function DistanceMeter({
  distance,
  threshold,
}: {
  distance: number
  threshold: number
}) {
  const within = distance <= threshold
  const width = Math.min(distance / (threshold * 2), 1) * 100
  return (
    <div
      className="space-y-1"
      role="img"
      aria-label={`Distance ${distance.toFixed(2)} against threshold ${threshold}`}
    >
      <div className="relative h-3 overflow-hidden rounded-full bg-muted">
        <div
          className={
            within
              ? "h-full rounded-full bg-success transition-all"
              : "h-full rounded-full bg-destructive transition-all"
          }
          style={{ width: `${width}%` }}
        />
        <div className="absolute inset-y-0 left-1/2 w-0.5 bg-foreground/70" />
      </div>
      <div className="flex justify-between text-xs text-muted-foreground">
        <span>Closer to profile</span>
        <span>Threshold</span>
        <span>Further</span>
      </div>
    </div>
  )
}

function median(scores: readonly number[]) {
  const sorted = [...scores].sort((a, b) => a - b)
  const lower = Math.floor((sorted.length - 1) / 2)
  const upper = Math.floor(sorted.length / 2)
  return (sorted[lower]! + sorted[upper]!) / 2
}

export function LiveBehaviorPage({
  authenticated,
}: {
  authenticated: boolean
}) {
  const [controller] = useState(() => new LiveController(window.liveBehavior))
  const state = useSyncExternalStore(
    controller.subscribe,
    controller.getSnapshot
  )
  const area = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!authenticated) controller.interrupt()
  }, [authenticated, controller])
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
  const calibration = state.calibration
  const demoThreshold = calibration?.threshold
  const canCalibrate = comparisonGroups.every(
    (group) => state.comparison[group].length >= MIN_CALIBRATION_WINDOWS
  )
  const score = state.lastScore?.verification
  const recordings = result.enrollment_sessions ?? 0
  const progress = Math.min(state.observed, 100)
  const notice = state.enrollmentNotice
  const enrollmentMessage =
    notice?.kind === "recorded"
      ? `Recording ${notice.count} added to your draft profile.`
      : notice?.kind === "saved"
        ? "Profile saved. You can start live verification."
        : notice?.kind === "incomplete"
          ? "Recording paused before it was added. Start a new recording."
          : notice?.kind === "low_quality"
            ? "Too few usable transitions. Start a new recording and type at your normal pace."
            : notice?.kind === "limit"
              ? "Recording limit reached. Save your profile to continue."
              : notice?.kind === "failed"
                ? "The action could not be completed. Check your session and try again."
                : notice?.kind === "saving"
                  ? "Saving your profile…"
                  : result.model_ready
                    ? "Your saved profile is ready."
                    : "Record at least two samples before saving your profile."
  return (
    <section
      className="space-y-5 rounded-xl border border-border p-6"
      aria-label="Live behavioral verification"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-xl font-semibold">Live behavioral verification</h2>
        <div className="flex flex-wrap gap-2">
          <StatusBadge tone={result.authenticated ? "success" : "neutral"}>
            {result.authenticated ? "Signed in" : "Not signed in"}
          </StatusBadge>
          <StatusBadge tone={result.model_ready ? "success" : "warning"}>
            {result.model_ready ? "Profile ready" : "Profile not ready"}
          </StatusBadge>
          <StatusBadge tone={state.active ? "info" : "neutral"} pulse={state.active}>
            {state.active ? "Collecting" : "Paused"}
          </StatusBadge>
        </div>
      </div>
      <p className="text-sm text-muted-foreground">
        First complete local user/device enrollment and sign in from Login. Only
        timing inside the practice area is measured; other fields and
        applications are never monitored.
      </p>
      <p className="text-sm text-muted-foreground">
        Sign in from the Login page before starting a recording. Behavioral
        verification uses that same application session and never grants access.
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
          {state.active && state.recordingMode === "enroll"
            ? "Recording…"
            : "Start enrollment recording"}
        </Button>
        <Button
          disabled={
            !authenticated ||
            !state.consent ||
            !result.authenticated ||
            state.busy ||
            state.active ||
            recordings < 2
          }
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
      <section
        className="space-y-3 rounded-lg border border-border bg-muted/30 p-4"
        aria-label="Profile enrollment progress"
      >
        <h3 className="font-semibold">Profile enrollment</h3>
        <div role="status" aria-live="polite">
          <p className="font-medium">
            {recordings} recordings ready to save · minimum 2
          </p>
          {authenticated && <p>{enrollmentMessage}</p>}
        </div>
        {state.active && state.recordingMode === "enroll" && (
          <div className="space-y-1">
            <p>
              {progress < 100
                ? `Recording ${recordings + 1} · ${progress} / 100 valid presses`
                : "100 presses collected. Checking the recording…"}
            </p>
            <progress
              className="w-full accent-primary"
              max={100}
              value={progress}
              aria-label="Valid presses in this recording"
            />
          </div>
        )}
        <p className="text-sm text-muted-foreground">
          After each completed recording, press Start enrollment recording
          again. Save profile combines the pending recordings into one profile.
          Only the profile owner should type here.
        </p>
      </section>
      <div
        ref={area}
        role="textbox"
        tabIndex={state.active ? 0 : -1}
        aria-label="Timing practice area"
        aria-readonly="true"
        className="rounded-lg border border-border p-8 focus:outline-2 focus:outline-primary"
        onBlur={() => controller.interrupt()}
        onPaste={(event) => event.preventDefault()}
        onKeyDown={(event) => {
          // Tab keeps its standard keyboard navigation behavior.
          if (event.code !== "Tab") event.preventDefault()
          if (eligibleCode(event.code)) {
            controller.down(event.code, event.timeStamp, event.repeat)
          }
        }}
        onKeyUp={(event) => {
          if (eligibleCode(event.code))
            controller.up(event.code, event.timeStamp, event.repeat)
        }}
      >
        {state.active
          ? "Type here. Editing and modifier keys count when the app receives both press and release. Typed text is not displayed or saved."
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
        {result.quality && !result.verification && (
          <p>
            Transition coverage:{" "}
            {(result.quality.down_down_coverage * 100).toFixed(0)}% /{" "}
            {(result.quality.flight_coverage * 100).toFixed(0)}%
          </p>
        )}
      </div>
      {authenticated && state.consent && state.lastScore && (
        <section
          aria-label="Latest completed verification"
          className="space-y-2 rounded-lg border border-border p-4"
        >
          <h3 className="font-semibold">Latest completed verification</h3>
          <p
            className={
              state.lastScore.verification.accepted
                ? "font-medium text-success"
                : "font-medium text-destructive"
            }
          >
            App decision:{" "}
            {state.lastScore.verification.accepted
              ? "Match"
              : "Behavior mismatch"}
            {" · "}Distance {state.lastScore.verification.distance?.toFixed(3)}
            {" · "}Threshold {state.lastScore.verification.threshold}
          </p>
          {score?.distance != null && (
            <DistanceMeter
              distance={score.distance}
              threshold={state.lastScore.verification.threshold ?? demoThreshold ?? 3}
            />
          )}
          {demoThreshold != null && score?.distance != null && (
            <p className="font-medium">
              Demo result:{" "}
              {score.distance <= demoThreshold
                ? "Within demo threshold"
                : "Outside demo threshold"}
              {" · "}Demo threshold {demoThreshold.toFixed(2)}
            </p>
          )}
          {state.lastScore.quality && (
            <p className="text-sm text-muted-foreground">
              Transition coverage:{" "}
              {(state.lastScore.quality.down_down_coverage * 100).toFixed(0)}% /{" "}
              {(state.lastScore.quality.flight_coverage * 100).toFixed(0)}%
            </p>
          )}
          <p className="text-sm text-muted-foreground">
            Lower distance means closer to your profile.
          </p>
        </section>
      )}
      {authenticated && state.consent && result.model_ready && (
        <section
          className="space-y-3 rounded-lg border border-border p-4"
          aria-label="Score comparison"
        >
          <div>
            <h3 className="font-semibold">Compare two typists</h3>
            <p className="text-sm text-muted-foreground">
              {calibration
                ? "Test round. Record new windows with the same profile."
                : "Calibration round. Save at least three windows per person to compare their score ranges."}
            </p>
          </div>
          <div className="rounded-md bg-muted/40 p-3 text-sm">
            <p className="font-medium">Practice passage</p>
            <p>
              The morning was cool and quiet. We walked down the street, stopped
              for coffee, and watched the city wake up around us.
            </p>
            <p className="text-muted-foreground">
              Both typists use this passage at their normal pace. After the
              score appears, pause and save it under the person who typed.
            </p>
          </div>
          {calibration && (
            <div
              className="rounded-md border border-border p-3 text-sm"
              role="status"
            >
              <p>
                Calibration distances · Owner{" "}
                {calibration.scores.owner
                  .map((value) => value.toFixed(2))
                  .join(", ")}{" "}
                · Guest{" "}
                {calibration.scores.guest
                  .map((value) => value.toFixed(2))
                  .join(", ")}
              </p>
              <p>
                {demoThreshold == null
                  ? "These ranges did not separate in the expected direction. Compare the new distances without a demo threshold."
                  : `Frozen demo threshold: ${demoThreshold.toFixed(2)}. The app decision still uses its existing threshold.`}
              </p>
            </div>
          )}
          <div className="flex flex-wrap gap-2">
            {comparisonGroups.map((group) => (
              <Button
                key={group}
                variant="outline"
                disabled={
                  !state.lastScore ||
                  state.scoreSaved ||
                  state.comparison[group].length >= 10
                }
                onClick={() => controller.saveScore(group)}
              >
                Save as {comparisonLabels[group].toLowerCase()}
              </Button>
            ))}
            {!calibration && (
              <Button
                disabled={!canCalibrate || state.active || state.busy}
                onClick={() => controller.beginDemoTest()}
              >
                Finish calibration and start test
              </Button>
            )}
            <Button
              variant="ghost"
              onClick={() => controller.clearComparison()}
            >
              Clear scores
            </Button>
          </div>
          <table className="w-full table-fixed text-left text-sm">
            <thead>
              <tr>
                {comparisonGroups.map((group) => (
                  <th key={group} scope="col" className="py-2">
                    {comparisonLabels[group]}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              <tr>
                {comparisonGroups.map((group) => {
                  const scores = state.comparison[group]
                  return (
                    <td key={group} className="pr-3 align-top">
                      {scores.length ? (
                        <>
                          <p className="break-words">
                            {scores
                              .map((score) => score.toFixed(2))
                              .join(" · ")}
                          </p>
                          <p className="font-medium">
                            Median {median(scores).toFixed(2)} ({scores.length}{" "}
                            {scores.length === 1 ? "window" : "windows"})
                          </p>
                          {demoThreshold != null && (
                            <p>
                              {
                                scores.filter((value) => value <= demoThreshold)
                                  .length
                              }{" "}
                              / {scores.length} within demo threshold
                            </p>
                          )}
                        </>
                      ) : (
                        <p className="text-muted-foreground">
                          No saved windows
                        </p>
                      )}
                    </td>
                  )
                })}
              </tr>
            </tbody>
          </table>
        </section>
      )}
      <p className="text-sm text-muted-foreground">
        Moving focus away from the practice area pauses collection and clears an
        incomplete window. Leaving this page pauses collection; application
        sign-out is separate. Only profile summaries are saved locally. The
        current comparison threshold is uncalibrated and is not a confidence
        percentage.
      </p>
    </section>
  )
}
