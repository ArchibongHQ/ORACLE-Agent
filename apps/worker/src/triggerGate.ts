/** [Audit 2026] BatchTriggerPolicy extraction — deferred item #8.
 *
 *  index.ts's two back-online trigger blocks (lake/acquire and daily batch)
 *  duplicated the same three-part gate inline:
 *
 *    1. slot floor   — don't fire before the WAT wall-clock slot
 *    2. repeat cap   — don't retry a failing trigger more than once per window
 *    3. crash-loop cooldown — don't fire while the process is in cooldown
 *
 *  This module owns that policy in one testable place. The caller keeps its
 *  own trigger-specific freshness predicate (isLakeFreshForToday /
 *  isDailyBatchFreshForToday) — those stay at the call site because they read
 *  different heartbeat signals; everything time-based lives here.
 */
import { watMinutesSinceMidnight } from "./workerUtils.js";

export interface TriggerGateOptions {
  /** WAT minutes-since-midnight floor before this trigger may fire. */
  slotMinutes: number;
  /** Minimum ms between two firings of this trigger. */
  repeatMs: number;
}

export class TriggerGate {
  private lastFiredAt = 0;

  constructor(private readonly opts: TriggerGateOptions) {}

  /** True when all three time-based gates pass. Pure check — does NOT record
   *  a firing; call markFired() only when the triggered job actually starts. */
  shouldFire(now = Date.now(), crashLoopCooldownUntil = 0): boolean {
    if (watMinutesSinceMidnight() < this.opts.slotMinutes) return false;
    if (now - this.lastFiredAt < this.opts.repeatMs) return false;
    if (now < crashLoopCooldownUntil) return false;
    return true;
  }

  /** Record a firing (call AFTER shouldFire() passed and the job is starting). */
  markFired(now = Date.now()): void {
    this.lastFiredAt = now;
  }

  /** Test hook. */
  reset(): void {
    this.lastFiredAt = 0;
  }
}
