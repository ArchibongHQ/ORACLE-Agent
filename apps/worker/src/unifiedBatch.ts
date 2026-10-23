/** Phase 5 (scrape-triggered batch) — the shared daily->goals sequence,
 *  extracted so three independent trigger points (09:35 WAT cron, the
 *  back-online hourly check, and a new immediate hook fired right after a
 *  successful morning scrape) all funnel through ONE in-flight-guarded,
 *  freshness-gated entry point instead of duplicating the same body at
 *  three call sites racing each other.
 *
 *  Whichever trigger reaches runUnifiedBatchOnce first does the real work;
 *  the others become no-ops — either the in-flight guard (a run is already
 *  underway) or the freshness check (today's batch already completed). The
 *  scrape-complete hook is the interesting new case: on a normal morning it
 *  reaches here first, well ahead of the 09:35 WAT cron tick, so the cron
 *  and back-online triggers become the redundant fallback path instead of
 *  the primary one — the batch now starts the moment data is actually
 *  ready, not on a fixed wall-clock guess of when that usually happens. */

import { fixturesPartitionExists, loadDailyFixtures } from "@oracle/runtime";
import {
  ACQUIRE_CHAIN_TIMEOUT_MS,
  awaitAcquireDailyJobOrTimeout,
  cardSizeVerdict,
  MIN_CARD_EVENTS,
} from "./dailyAcquisition.js";
import { runOracleBetCandidatesBatch } from "./oracleBetCandidates.js";
import { readLastBatch, watDateString, writeHeartbeat } from "./workerUtils.js";

/** Same-day freshness window for a completed unified batch — unchanged from
 *  index.ts's pre-Phase-5 DAILY_BATCH_STALE_MS, moved here since this module
 *  is now the one place that decides "should a batch run happen." */
const DAILY_BATCH_STALE_MS = 20 * 60 * 60 * 1000; // ~20h — same-day batch is always fresher than this

/** Exported so index.ts's checkHeartbeatFreshness can use the identical
 *  freshness rule for its own outer "should we even attempt a back-online
 *  trigger" gate — single source of truth, not two independently-maintained
 *  copies of the same 20h/same-WAT-date logic. */
export function isDailyBatchFreshForToday(lastBatchAt: string | undefined): boolean {
  if (!lastBatchAt) return false;
  if (watDateString(new Date(lastBatchAt)) !== watDateString()) return false;
  return Date.now() - new Date(lastBatchAt).getTime() < DAILY_BATCH_STALE_MS;
}

export type UnifiedBatchTrigger = "cron" | "back-online" | "scrape-complete" | "daily-heartbeat";

let _unifiedBatchInFlight: Promise<void> | null = null;

/** Run the daily->goals sequence exactly once for today, no matter which
 *  trigger reaches this function first. Race-safe across all three trigger
 *  points: the in-flight guard makes a second concurrent caller await the
 *  SAME promise instead of starting a duplicate run; the freshness check
 *  (read fresh from the heartbeat file on every call, not cached) makes a
 *  later caller — once today's batch already completed via an earlier
 *  trigger — a fast no-op instead of a redundant re-run.
 *
 *  [2026-09-12 — auto-send fix] `afterBatch` (optional) fires once the batch
 *  completes. The fixture report (booking → render → Telegram) used to be
 *  chained ONLY behind acquireDailyJob's completion at each cron site — on a
 *  slow/hung acquire (09-12: "acquire-daily still running after 20min —
 *  proceeding anyway") the report never fired even after the analysis
 *  completed and wrote the HTML. runUnifiedBatchOnce is THE single completion
 *  point for the day's analysis, so the worker passes its fixture-report
 *  trigger here: the HTML + booking code ship the moment analysis lands,
 *  independent of how long the scrape took. */
export function runUnifiedBatchOnce(
  trigger: UnifiedBatchTrigger,
  afterBatch?: () => Promise<void> | void
): Promise<void> {
  if (_unifiedBatchInFlight) {
    process.stdout.write(`[unified-batch] skip (${trigger}) — already running\n`);
    return _unifiedBatchInFlight;
  }
  if (isDailyBatchFreshForToday(readLastBatch()?.at)) {
    process.stdout.write(`[unified-batch] skip (${trigger}) — already fresh for today\n`);
    return Promise.resolve();
  }
  process.stdout.write(`[unified-batch] starting (trigger: ${trigger})\n`);
  const run = (async () => {
    await awaitAcquireDailyJobOrTimeout(ACQUIRE_CHAIN_TIMEOUT_MS);
    // [2026-10-22 audit R6, owner-approved] Never analyse a card that is not
    // there. A1's 16-event board was not a small card, it was a broken scrape,
    // and nothing in the chain said so. The gate names the number and the fix;
    // ORACLE_ALLOW_SMALL_CARD=1 is the owner override for a genuinely thin day.
    const today = watDateString();
    // The gate is about a PARTIAL card, not an absent one: no partition at all
    // is the acquire's own failure and has its own guards, so this must fail
    // open (it also keeps the trigger logic testable without a lake).
    if (fixturesPartitionExists(today)) {
      let events = 0;
      try {
        const idx = await loadDailyFixtures(today);
        events = idx?.events.length ?? 0;
      } catch {
        events = 0;
      }
      const verdict = cardSizeVerdict(events, process.env.ORACLE_ALLOW_SMALL_CARD === "1");
      if (!verdict.ok) {
        process.stderr.write(`[unified-batch] CARD GATE — ${verdict.message}\n`);
        writeHeartbeat("unifiedBatchCardGate", {
          at: new Date().toISOString(),
          date: today,
          events,
          gate: MIN_CARD_EVENTS,
        });
        return;
      }
      process.stdout.write(`[unified-batch] ${verdict.message}\n`);
    }
    // [issue #2] The 09:35 unified-batch body is now the oracle-bet-candidates
    // flow (Output A Top 50 + Output B Top 5 Bankers) — replaces the legacy
    // runDailyBatch + runGoalsBatch sequence. Outputs C & D are dropped.
    await runOracleBetCandidatesBatch();
    // [2026-09-12 — auto-send fix] Fire the post-batch fixture-report hook
    // (fire-and-forget: sendDailyFixtureReport has its own in-flight guard, so
    // a concurrent cron-site trigger is a fast no-op). The report (booking →
    // render → Telegram) must ship the moment the day's analysis lands, never
    // gated on the scrape chain that feeds it.
    if (afterBatch) void afterBatch();
  })().finally(() => {
    _unifiedBatchInFlight = null;
  });
  _unifiedBatchInFlight = run;
  return run;
}

/** Test-only: reset module state between cases. */
export function _resetUnifiedBatch(): void {
  _unifiedBatchInFlight = null;
}
