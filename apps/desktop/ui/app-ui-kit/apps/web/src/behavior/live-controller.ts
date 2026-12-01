import { ScopedTimingCollector } from "./timing.ts"
import type { TimingSample } from "./timing.ts"
import { calibrateDemo } from "./demo-calibration.ts"
import type {
  ComparisonGroup,
  DemoCalibration,
  DemoScores,
} from "./demo-calibration.ts"

export type LiveResult = {
  status: string
  authenticated?: boolean
  capture_active?: boolean
  model_ready?: boolean
  buffered_samples?: number
  enrollment_sessions?: number
  enrollment_windows?: number
  verification?: {
    accepted: boolean
    reason: string
    distance: number | null
    threshold: number | null
  } | null
  quality?: { down_down_coverage: number; flight_coverage: number } | null
}
export interface LiveAPI {
  login(scanSuccess: boolean): Promise<LiveResult>
  status(): Promise<LiveResult>
  start(mode: "enroll" | "verify", consent: boolean): Promise<LiveResult>
  samples(samples: TimingSample[]): Promise<LiveResult>
  pause(): Promise<LiveResult>
  finish(): Promise<LiveResult>
  logout(): Promise<LiveResult>
  deleteProfile(): Promise<LiveResult>
}
declare global {
  interface Window {
    liveBehavior?: LiveAPI
  }
}
type EnrollmentNotice =
  | { kind: "recorded" | "saved"; count: number }
  | { kind: "saving" | "incomplete" | "low_quality" | "limit" | "failed" }

type Snapshot = {
  consent: boolean
  busy: boolean
  active: boolean
  observed: number
  enrollmentNotice: EnrollmentNotice | null
  recordingMode: "enroll" | "verify" | null
  result: LiveResult
  comparison: DemoScores
  calibration: DemoCalibration | null
  scoreSaved: boolean
  lastScore: {
    verification: NonNullable<LiveResult["verification"]>
    quality: LiveResult["quality"]
  } | null
}

export class LiveController {
  private state: Snapshot = {
    consent: false,
    busy: false,
    active: false,
    observed: 0,
    enrollmentNotice: null,
    recordingMode: null,
    result: { status: "session_required" },
    lastScore: null,
    comparison: { owner: [], guest: [] },
    calibration: null,
    scoreSaved: false,
  }
  private listeners = new Set<() => void>()
  private timing = new ScopedTimingCollector()
  private queue: TimingSample[] = []
  private generation = 0
  private sending = false
  private buffer = 0
  private idleTicks = 9
  constructor(privateAPI: LiveAPI | undefined) {
    this.api = privateAPI
  }
  private api: LiveAPI | undefined
  subscribe = (listener: () => void) => {
    this.listeners.add(listener)
    return () => {
      this.listeners.delete(listener)
    }
  }
  getSnapshot = () => this.state
  private update(patch: Partial<Snapshot>) {
    this.state = { ...this.state, ...patch }
    this.listeners.forEach((l) => l())
  }
  private reset() {
    this.timing.reset()
    this.queue = []
    this.buffer = 0
    this.update({ active: false })
  }
  setConsent(consent: boolean) {
    this.update({ consent })
    if (!consent) void this.command("logout")
  }
  clearComparison() {
    this.update({
      comparison: { owner: [], guest: [] },
      calibration: null,
      lastScore: null,
      scoreSaved: false,
    })
  }
  beginDemoTest() {
    const { active, calibration, comparison, consent, result } = this.state
    if (
      active ||
      calibration ||
      !consent ||
      !result.authenticated ||
      !result.model_ready
    )
      return
    const next = calibrateDemo(comparison)
    if (!next) return
    // Calibration windows cannot be counted again as test evidence.
    this.update({
      calibration: next,
      comparison: { owner: [], guest: [] },
      lastScore: null,
      scoreSaved: false,
    })
  }
  saveScore(group: ComparisonGroup) {
    const { consent, result, lastScore, scoreSaved, comparison } = this.state
    const distance = lastScore?.verification.distance
    if (
      !consent ||
      !result.authenticated ||
      !result.model_ready ||
      scoreSaved ||
      distance == null ||
      !Number.isFinite(distance) ||
      comparison[group].length >= 10
    )
      return
    this.update({
      comparison: { ...comparison, [group]: [...comparison[group], distance] },
      scoreSaved: true,
    })
  }
  async command(
    action:
      "login" | "pause" | "finish" | "logout" | "delete" | "enroll" | "verify",
    scanSuccess = true
  ) {
    const generation = ++this.generation
    const previous = this.state
    this.reset()
    if (action === "finish")
      this.update({ enrollmentNotice: { kind: "saving" } })
    if (action === "enroll" || action === "logout" || action === "delete")
      this.update({ enrollmentNotice: null })
    if (action !== "pause") this.update({ lastScore: null, scoreSaved: false })
    if (action !== "pause" && action !== "verify") this.clearComparison()
    if (!this.api) {
      this.update({ result: { status: "desktop_bridge_unavailable" } })
      return false
    }
    if ((action === "enroll" || action === "verify") && !this.state.consent) {
      this.update({ result: { status: "consent_required" } })
      return false
    }
    this.update({
      busy: true,
      result: {
        ...this.state.result,
        status: "working",
        verification: null,
        quality: null,
      },
    })
    try {
      const result =
        action === "login"
          ? await this.api.login(scanSuccess)
          : action === "logout"
            ? await this.api.logout()
            : action === "pause"
              ? await this.api.pause()
              : action === "finish"
                ? await this.api.finish()
                : action === "delete"
                  ? await this.api.deleteProfile()
                  : await this.api.start(action, this.state.consent)
      if (generation !== this.generation) return false
      if (!result.authenticated || !result.model_ready) this.clearComparison()
      let enrollmentNotice = this.state.enrollmentNotice
      if (action === "finish") {
        enrollmentNotice =
          result.status === "ready" && result.model_ready
            ? { kind: "saved", count: previous.result.enrollment_sessions ?? 0 }
            : { kind: "failed" }
      } else if (
        action === "pause" &&
        previous.active &&
        previous.recordingMode === "enroll"
      ) {
        enrollmentNotice = { kind: "incomplete" }
      } else if (action === "enroll" && !result.capture_active) {
        enrollmentNotice = { kind: "failed" }
      }
      this.update({
        enrollmentNotice,
        recordingMode:
          result.capture_active && (action === "enroll" || action === "verify")
            ? action
            : null,
        result,
        lastScore:
          result.authenticated && result.model_ready
            ? this.state.lastScore
            : null,
        busy: false,
        active: result.capture_active === true,
        observed:
          action === "enroll" || action === "verify" ? 0 : this.state.observed,
        consent: action === "logout" ? false : this.state.consent,
      })
      return result.capture_active === true
    } catch {
      if (generation === this.generation) {
        this.clearComparison()
        this.update({
          busy: false,
          active: false,
          enrollmentNotice:
            action === "enroll" || action === "finish"
              ? { kind: "failed" }
              : this.state.enrollmentNotice,
          result: { status: "bridge_error" },
          lastScore: null,
        })
      }
      return false
    }
  }
  down(code: string, now: number, repeat: boolean) {
    if (this.state.active) this.timing.down(code, now, repeat)
  }
  up(code: string, now: number, repeat: boolean) {
    if (!this.state.active) return
    const samples = this.timing.up(code, now, repeat)
    this.queue.push(...samples)
    this.update({ observed: this.state.observed + samples.length })
    if (this.queue.length > 200) void this.command("pause")
  }
  interrupt() {
    if (this.state.active) void this.command("pause")
    else this.timing.reset()
  }
  async tick() {
    if (!this.api || this.sending || this.state.busy) return
    const generation = this.generation
    const api = this.api
    if (!this.queue.length) {
      this.idleTicks++
      if (this.idleTicks < 10) return
    }
    this.idleTicks = 0
    this.sending = true
    try {
      // One bounded timing batch in flight. No queue of keyboard requests.
      const batch =
        this.state.active && this.queue.length
          ? this.queue.slice(0, Math.min(20, 100 - this.buffer))
          : null
      const result = batch ? await api.samples(batch) : await api.status()
      if (generation !== this.generation || result.status === "busy") return
      if (batch) this.queue.splice(0, batch.length)
      this.buffer = result.buffered_samples ?? 0
      const active = result.capture_active === true
      if (!active) this.reset()
      const verification = result.verification
      let lastScore = this.state.lastScore
      let scoreSaved = this.state.scoreSaved
      if (!result.authenticated || !result.model_ready || !this.state.consent) {
        lastScore = null
        this.clearComparison()
      } else if (
        verification &&
        verification.distance !== null &&
        verification.threshold !== null
      ) {
        lastScore = { verification, quality: result.quality }
        scoreSaved = false
      }
      let enrollmentNotice = this.state.enrollmentNotice
      if (batch && this.state.recordingMode === "enroll") {
        if (result.status === "enrollment_recorded")
          enrollmentNotice = {
            kind: "recorded",
            count: result.enrollment_sessions ?? 0,
          }
        else if (result.status === "insufficient_coverage")
          enrollmentNotice = { kind: "low_quality" }
        else if (result.status === "enrollment_limit")
          enrollmentNotice = { kind: "limit" }
        else if (!active) enrollmentNotice = { kind: "failed" }
      }
      if (!result.authenticated) enrollmentNotice = null
      this.update({
        result,
        active,
        lastScore,
        scoreSaved,
        enrollmentNotice,
        recordingMode: active ? this.state.recordingMode : null,
      })
    } catch {
      if (generation === this.generation) {
        this.reset()
        this.clearComparison()
        this.update({ result: { status: "bridge_error" }, lastScore: null })
      }
    } finally {
      this.sending = false
    }
  }
  close() {
    void this.command("pause")
  }
}
