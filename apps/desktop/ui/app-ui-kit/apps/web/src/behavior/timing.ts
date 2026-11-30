export type TimingSample = {
  dwell_ms: number
  down_down_ms: number | null
  flight_ms: number | null
}
type Press = { down: number; up: number | null; previous: Press | null }

// Key identities exist only to pair currently held keys. No text is read, and
// only timing samples leave this object. Emit in press order, including rollover.
export class ScopedTimingCollector {
  private pressed = new Map<string, Press>()
  private pending: Press[] = []
  private previous: Press | null = null
  private lastTime = -1
  reset() {
    this.pressed.clear()
    this.pending = []
    this.previous = null
    this.lastTime = -1
  }
  down(code: string, now: number, repeat = false) {
    if (repeat) return
    if (!Number.isFinite(now) || now < this.lastTime) {
      this.reset()
      return
    }
    if (
      this.pressed.size >= 32 ||
      this.pending.length >= 100 ||
      (this.previous && now - this.previous.down > 2000) ||
      [...this.pressed.values()].some((p) => now - p.down > 2000)
    )
      this.reset()
    this.lastTime = now
    if (this.pressed.has(code)) return
    const press: Press = { down: now, up: null, previous: this.previous }
    this.pressed.set(code, press)
    this.pending.push(press)
    this.previous = press
  }
  up(code: string, now: number, repeat = false): TimingSample[] {
    if (repeat) return []
    if (!Number.isFinite(now) || now < this.lastTime) {
      this.reset()
      return []
    }
    this.lastTime = now
    const press = this.pressed.get(code)
    if (!press) return []
    this.pressed.delete(code)
    press.up = now
    const samples: TimingSample[] = []
    while (this.pending.length) {
      const first = this.pending[0]!
      const prior = first.previous
      if (first.up === null || (prior && prior.up === null)) break
      this.pending.shift()
      const dwell = first.up - first.down
      const linked =
        prior &&
        prior.up !== null &&
        prior.up > prior.down &&
        prior.up - prior.down <= 2000
      if (dwell > 0 && dwell <= 2000) {
        samples.push({
          dwell_ms: dwell,
          down_down_ms: linked ? first.down - prior.down : null,
          flight_ms: linked ? first.down - prior.up! : null,
        })
      }
      first.previous = null
    }
    return samples
  }
}

export function eligibleCode(code: string) {
  return /^(Key[A-Z]|Digit[0-9]|Space|BracketLeft|BracketRight|Semicolon|Quote|Slash|Backslash|Comma|Period|Minus|Equal|IntlBackslash|IntlRo|IntlYen)$/.test(
    code
  )
}
