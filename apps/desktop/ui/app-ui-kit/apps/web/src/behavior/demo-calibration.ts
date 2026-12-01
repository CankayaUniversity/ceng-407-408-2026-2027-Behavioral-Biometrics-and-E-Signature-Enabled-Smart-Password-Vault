export type ComparisonGroup = "owner" | "guest"
export type DemoScores = Record<ComparisonGroup, readonly number[]>
export const MIN_CALIBRATION_WINDOWS = 3

export type DemoCalibration = {
  scores: DemoScores
  threshold: number | null
}

export function calibrateDemo(scores: DemoScores): DemoCalibration | null {
  if (
    scores.owner.length < MIN_CALIBRATION_WINDOWS ||
    scores.guest.length < MIN_CALIBRATION_WINDOWS
  )
    return null
  const ownerMax = Math.max(...scores.owner)
  const guestMin = Math.min(...scores.guest)
  return {
    scores,
    threshold:
      ownerMax < guestMin ? ownerMax + (guestMin - ownerMax) / 2 : null,
  }
}
