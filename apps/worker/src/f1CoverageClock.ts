/** [2026-09-24 Q6 — F1 CLV coverage clock (observe-only)]
 *
 *  The F1 gate ("CLV gates nothing until the closing-odds ledger matches
 *  ≥60% of picks over 7 consecutive days") has never been MEASURED — the
 *  ledgers exist (clv_ledger_{date}.json since the 2026-09-20 revival) but
 *  nothing accumulates their day-by-day coverage, so "is the bar reached?"
 *  was unanswerable. This module is the clock: every time the CLV ledger is
 *  refreshed (closingOddsSweepJob → refreshClvLedgerFromArtifacts), today's
 *  matched/picks/coverage is recorded into a bounded history and the
 *  consecutive-day streak toward the bar is recomputed.
 *
 *  OBSERVE-ONLY BY DESIGN: reaching the bar LOGS that F1 enablement is an
 *  owner call — it never flips any gate, never changes any selection or
 *  settlement behavior. Fail-open everywhere: a malformed ledger, corrupt
 *  clock file, or unwritable path logs a WARN and returns null, never throws
 *  (the ledger refresh that calls this must not be able to fail because of
 *  its observability sidecar).
 */
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { writeHeartbeat } from "./workerUtils.js";

const __dir = dirname(fileURLToPath(import.meta.url));
const ROOT = join(__dir, "../../..");

export const F1_COVERAGE_BAR_PCT = 60;
export const F1_COVERAGE_BAR_DAYS = 7;

export interface F1ClockDay {
  date: string;
  picks: number;
  matched: number;
  /** matched/picks × 100, one decimal. */
  pct: number;
}

export interface F1ClockState {
  /** Bounded history (most recent 60 recorded days), ascending by date. */
  history: F1ClockDay[];
  /** Consecutive days ending TODAY with pct ≥ F1_COVERAGE_BAR_PCT. */
  streak: number;
  /** streak ≥ F1_COVERAGE_BAR_DAYS. Never auto-acts — logging only. */
  barReached: boolean;
}

const CLOCK_FILE = "f1_coverage_clock.json";
const MAX_HISTORY_DAYS = 60;

/** Read the clock file; missing/corrupt/malformed ⇒ empty history (never throws). */
export function readF1CoverageClock(clockPath: string): F1ClockDay[] {
  try {
    const raw = JSON.parse(readFileSync(clockPath, "utf8")) as unknown;
    if (!Array.isArray(raw)) return [];
    const days: F1ClockDay[] = [];
    for (const row of raw) {
      const d = row as Partial<F1ClockDay>;
      if (
        typeof d?.date !== "string" ||
        !/^\d{4}-\d{2}-\d{2}$/.test(d.date) ||
        typeof d?.picks !== "number" ||
        !Number.isFinite(d.picks) ||
        typeof d?.matched !== "number" ||
        !Number.isFinite(d.matched) ||
        typeof d?.pct !== "number" ||
        !Number.isFinite(d.pct)
      ) {
        continue; // malformed row — skip, keep the rest
      }
      days.push({ date: d.date, picks: d.picks, matched: d.matched, pct: d.pct });
    }
    return days;
  } catch {
    return [];
  }
}

/** Pure: consecutive days ending `today` with pct ≥ bar. A missing day, a
 *  sub-bar day, or a day with zero picks breaks the streak (no picks is not
 *  coverage evidence). History need not be sorted. */
export function streakOf(
  history: F1ClockDay[],
  today: string,
  barPct: number = F1_COVERAGE_BAR_PCT
): number {
  const byDate = new Map(history.map((d) => [d.date, d]));
  let streak = 0;
  const cursor = new Date(`${today}T00:00:00Z`);
  if (Number.isNaN(cursor.getTime())) return 0;
  for (;;) {
    const day = byDate.get(cursor.toISOString().slice(0, 10));
    if (!day || day.picks <= 0 || day.pct < barPct) break;
    streak += 1;
    cursor.setUTCDate(cursor.getUTCDate() - 1);
  }
  return streak;
}

/** Record today's ledger coverage and recompute the streak. `entries` is the
 *  CLV ledger's entries (only `matched` is read). Idempotent per date: a
 *  same-day re-run REPLACES today's row instead of duplicating it. An empty
 *  entries array records nothing (no picks is not coverage evidence — the
 *  caller only invokes this when picks exist, but the contract is explicit).
 *  Never throws; returns the new state, or null when nothing was recorded. */
export function updateF1CoverageClock(
  today: string,
  entries: ReadonlyArray<{ matched?: boolean }>,
  opts: { dir?: string } = {}
): F1ClockState | null {
  try {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(today)) return null;
    if (!Array.isArray(entries) || entries.length === 0) {
      process.stdout.write(
        `[f1-coverage] ${today}: no picks in the ledger — clock not updated (no picks is not coverage evidence)\n`
      );
      return null;
    }
    const picks = entries.length;
    const matched = entries.filter((e) => e?.matched === true).length;
    const pct = Math.round((matched / picks) * 1000) / 10;
    const clockPath = join(opts.dir ?? join(ROOT, ".tmp"), CLOCK_FILE);
    const history = readF1CoverageClock(clockPath).filter((d) => d.date !== today);
    history.push({ date: today, picks, matched, pct });
    history.sort((a, b) => a.date.localeCompare(b.date));
    const bounded = history.slice(-MAX_HISTORY_DAYS);
    const streak = streakOf(bounded, today);
    const barReached = streak >= F1_COVERAGE_BAR_DAYS;
    writeFileSync(clockPath, JSON.stringify(bounded, null, 2), "utf8");
    process.stdout.write(
      `[f1-coverage] ${today}: matched ${matched}/${picks} (${pct.toFixed(1)}%) — streak ${streak}/${F1_COVERAGE_BAR_DAYS} toward the F1 bar (≥${F1_COVERAGE_BAR_PCT}% × ${F1_COVERAGE_BAR_DAYS} consecutive days)\n`
    );
    if (barReached) {
      process.stdout.write(
        `[f1-coverage] F1 COVERAGE BAR REACHED (${streak} consecutive days ≥${F1_COVERAGE_BAR_PCT}%) — enabling the F1 CLV gate is an OWNER CALL, never auto-flipped\n`
      );
    }
    writeHeartbeat("f1Coverage", { date: today, picks, matched, pct, streak, barReached });
    return { history: bounded, streak, barReached };
  } catch (err) {
    process.stderr.write(`[f1-coverage] WARN clock update failed: ${String(err)}\n`);
    return null;
  }
}
