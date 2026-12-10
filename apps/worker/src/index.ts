/** ORACLE scheduled worker — thin cron shell.
 *  node-cron, one MORNING sequence (WAT = UTC+1, owner rulings 2026-10-21 and
 *  2026-10-22):
 *  daily-run @06:00 WAT = stats gap-fill + FotMob live-xG refresh -> acquire-daily
 *  (scrape + lake + sidecar + enrichments) -> fixture HTML report, with the
 *  unified batch (the deterministic engine's all-markets slate — oracle-bet-
 *  candidates OUTPUT-A Top-39 + OUTPUT-B Top-5 Bankers, delivered as the ONE
 *  daily HTML report document by the fixture-report chain, per the SINGLE-
 *  DELIVERY LAW) fired the moment the scrape lands (onScrapeComplete) and
 *  re-tried by the 06:10 fallback slot. Two HEARTBEATS then read the result:
 *  09:00 WAT confirms the morning actually produced today's card and, only if
 *  it did not (machine was off, daemon dead across the slot), re-runs the chain;
 *  11:00 WAT is the final word and the catch-up. resolve-yesterday +
 *  punt prompt stay at 10:00 WAT (retries @12:00/13:00 WAT).
 *
 *  [2026-10-22] The chain moved 00:05 -> 06:00 WAT by owner ruling. Measured
 *  reason: at 00:44 WAT the SportyBet card held 8 events for the new day and
 *  the identical query at 06:0x WAT held 139; `[daily-run] chain done` appears
 *  0 times in 80,553 log lines, so the 00:05 slot never completed a chain.
 *  The 2026-10-21 "resumption at 00:05" ruling is SUPERSEDED here, not deleted:
 *  its reasoning (keep the chain on one side of the WAT date rollover) still
 *  holds and is why the slot floor moved with the chain to 06:00.
 *  All analysis/fixture/report logic lives in @oracle/runtime; this file only schedules. */

import {
  closeSync,
  mkdirSync,
  openSync,
  readFileSync,
  readSync,
  renameSync,
  statSync,
  writeFileSync,
} from "node:fs";
import { dirname, join } from "node:path";
import { sendBoardWithheldNotice, sendPuntPrompt } from "@oracle/bot";
import {
  type BatchSummary,
  buildNotifiers,
  ledgerPath,
  notifyAll,
  pruneLedger,
} from "@oracle/notify";
import { markPrompted, SLIP_LABELS, shouldReprompt } from "@oracle/runtime";
import cron from "node-cron";
import { dayProvenEmpty } from "./acquisitionStatus.js";
import {
  AGREEMENT_COMPARE_CRON,
  AGREEMENT_COMPARE_NAME,
  runAgreementCompare,
} from "./agreementCompare.js";
import { checkBuildFreshness, setStaleBuildNote } from "./buildFreshness.js";
import { loadCatalogOverlay } from "./catalogOverlay.js";
import { planChainPreamble, runChainPreambleCatchUp } from "./chainPreamble.js";
import { CS_FIT_TIMEOUT_MS, csFitMaxAgeDays, shouldRefitCsModel } from "./csFit.js";
import {
  ACQUIRE_CHAIN_TIMEOUT_MS,
  acquireDailyJob,
  awaitAcquireDailyJobOrTimeout,
  closingOddsSweepJob,
  learningLoopJob,
  readAcquisitionStatus,
  reconcileFixtureDeliveryHeartbeat,
  runCatalogDiffRefresh,
  runWeeklyKaggleRefresh,
  sendDailyFixtureReport,
  setPreEngineHook,
} from "./dailyAcquisition.js";
import { dailyHeartbeatVerdict } from "./dailyHeartbeat.js";
import { printEffectiveConfig } from "./effectiveConfig.js";
import { footballDataNeedsFetch } from "./footballDataFresh.js";
import { runGoalsBatch } from "./goalsAccumulator.js";
import { INPUT_PREFLIGHT_FLAG, runInputPreflight } from "./inputHealth.js";
import { flagEnabled, LEARNING_LOOP_CRON, LEARNING_LOOP_NAME } from "./learningLoop.js";
import { isLiveXgFreshForToday, isLiveXgOkForToday, runLiveXgRefresh } from "./liveXgRefresh.js";
// [2026-11-11] `--recodes`: re-issue a delivered day's missing booking codes from
// the artifacts on disk (never re-runs the engine, never mints a second code).
import { recodesDateArg, runRecodesCli, runResendCli } from "./recodes.js";
import { resolveYesterdayFixtures } from "./resolveYesterday.js";
import { deliverResultsBoard } from "./resultsBoard.js";
import {
  isStatsGapFillFreshForToday,
  runSidecarGapFillPass,
  runStatsGapFill,
  statsGapFillStateForToday,
} from "./statsGapFill.js";
import { runStatsStoryGate, STATS_GATE_CRON, STATS_GATE_NAME } from "./statsStoryGate.js";
// [Audit 2026] BatchTriggerPolicy extraction (deferred item #8) — the shared
// slot-floor/6h-repeat/crash-loop gate for both back-online triggers below.
import { TriggerGate } from "./triggerGate.js";
import { isDailyBatchFreshForToday, runUnifiedBatchOnce } from "./unifiedBatch.js";
import { shouldRetryUnreachableScrape } from "./unreachableRetry.js";
import { config, env, MARKET_CATALOG_OVERLAY_PATH, PYTHON_BIN, ROOT } from "./workerContext.js";
import {
  HEARTBEAT_FILE,
  isLakeFreshForToday,
  isLakePopulatedForToday,
  logMemoryUsage,
  readFixtureReportState,
  readLastBatch,
  runPythonScript,
  shouldRecoverLake,
  WAT_TZ,
  watDateString,
  watMinutesSinceMidnight,
  watYesterdayString,
  writeHeartbeat,
} from "./workerUtils.js";

// One-shot CLI mode: any of these flags runs a single job and exits, instead of
// starting the cron daemon. Detected up front so the cron schedules below are
// skipped — otherwise the registered timers keep the event loop alive forever
// and the process hangs after the job finishes (looking like a timeout).
const ONE_SHOT_FLAGS = [
  "--run-now",
  "--run-goals-now",
  "--refresh-kaggle",
  "--run-resolve",
  "--run-acquire-now",
  "--run-acquire-and-report",
  "--run-report-now",
  // [2026-10-21 nightly-chain smoke tests; slots moved 2026-10-22] The daily
  // chain runs at 06:00 WAT and has two heartbeats (09:00 confirm, 11:00 final
  // word). Neither path can be exercised without waiting for those clocks, so
  // both are exposed as one-shot flags: run the whole chain on demand (the same
  // function the 06:00 cron calls), or run the heartbeat's verdict logic and
  // see exactly what it would decide.
  "--run-daily-chain",
  "--run-daily-heartbeat",
  // [2026-10-21 owner-approved re-delivery] Re-sends today's already-delivered
  // card once, after a corrected board has been produced. Separate from
  // --run-report-now because that path is deliberately idempotent: the
  // daily-delivered guard would short-circuit before the pipeline ever ran.
  // [2026-10-21 owner ruling #3] It now REQUIRES --redeliver-reason "<why>";
  // the reason is stored in the delivery ledger, so a second board for one day
  // is always traceable back to a stated cause.
  "--force-redeliver",
  "--redeliver-reason",
  // [2026-11-11] Re-code a delivered day's missing booking codes and re-send the
  // card. One-shot by nature: it rewrites `.tmp/booking_{date}.json` and delivers
  // a second document for that date, so it must never be part of a cron.
  "--recodes",
  // [2026-11-11] Re-send a delivered day's card with the current caption logic —
  // no booking, no engine. Same one-shot rule (a second document needs a reason).
  "--resend",
  // [owner 2026-12-05] Grade and deliver the results & settlement board on demand
  // (`--results-board --date=YYYY-MM-DD [--no-fetch]`). One-shot: the ledger keeps
  // it write-once per date, so a manual run cannot double-post.
  "--results-board",
  "--date",
] as const;
const IS_ONE_SHOT = process.argv.some((a) => ONE_SHOT_FLAGS.includes(a as never));

/** `--redeliver-reason "text"` (or `--redeliver-reason=text`); undefined when absent. */
function redeliverReasonArg(argv: readonly string[] = process.argv): string | undefined {
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i] as string;
    if (arg === "--redeliver-reason") {
      const next = argv[i + 1];
      return next && !next.startsWith("--") ? next : undefined;
    }
    if (arg.startsWith("--redeliver-reason=")) return arg.slice("--redeliver-reason=".length);
  }
  return undefined;
}

// PR-11: one-time startup dump of the resolved ORACLE_* flags, ahead of the
// IS_ONE_SHOT branch below so it prints for one-shot CLI runs too, not just
// the cron daemon — a misconfigured deploy should be visible from the first
// log line, not discovered hours later from unexplained behavior.
printEffectiveConfig();

// Build-freshness watchdog — flags any workspace package whose dist/ predates
// its own src/ (a rebuild was skipped/forgotten before this deploy started).
// Ahead of the IS_ONE_SHOT branch below, same rationale as printEffectiveConfig
// just above: a stale-dist deploy should be visible from the first log lines,
// for one-shot CLI runs too, not just the cron daemon. Never throws
// (checkBuildFreshness's own try/catch) and never blocks startup either way.
const staleBuildWarnings = checkBuildFreshness(ROOT);
for (const w of staleBuildWarnings) {
  process.stderr.write(`[build-freshness] WARN ${w}\n`);
}
if (staleBuildWarnings.length > 0) {
  setStaleBuildNote(`⚠️ build freshness: ${staleBuildWarnings.join("; ")}`);
}

// PR-21: runtime catalog overlay (markets observed since catalog.generated.ts
// was last regenerated) — loaded once at process start, ahead of the
// IS_ONE_SHOT branch below, so it's active for one-shot CLI runs too, not
// just the cron daemon. ORACLE_CATALOG_OVERLAY=on to enable (default off).
if (config.catalogOverlay) {
  const added = loadCatalogOverlay(join(ROOT, MARKET_CATALOG_OVERLAY_PATH));
  if (added > 0) process.stdout.write(`[catalog] overlay: +${added} ids\n`);
}

// Run a single async job to completion, then flush stdio and exit deterministically.
// Flushing matters because stdout to a pipe (non-TTY parent) is async-buffered on
// some platforms. Use exitCode + natural exit rather than a bare process.exit():
// on Windows, calling process.exit() while undici's keep-alive sockets from a
// just-completed fetch() are mid-teardown trips a libuv assertion
// (`!(handle->flags & UV_HANDLE_CLOSING)`, src/win/async.c:94). Nothing else keeps
// the event loop alive in one-shot mode (cron timers are gated behind IS_ONE_SHOT),
// so setting exitCode and returning lets Node exit on its own once handles settle.
async function runOnce(label: string, job: () => Promise<void>): Promise<void> {
  try {
    await job();
    await flushStdio();
    process.exitCode = 0;
  } catch (err: unknown) {
    const msg = err instanceof Error ? (err.stack ?? err.message) : String(err);
    process.stderr.write(`[worker] ${label} FAILED — ${msg}\n`);
    await flushStdio();
    process.exitCode = 1;
  }
}

// Resolve once both stdout and stderr have drained their write buffers.
function flushStdio(): Promise<void> {
  const drain = (s: NodeJS.WriteStream): Promise<void> =>
    s.writableLength === 0 ? Promise.resolve() : new Promise((r) => s.write("", () => r()));
  return Promise.all([drain(process.stdout), drain(process.stderr)]).then(() => undefined);
}

// ── Job logging + heartbeat ───────────────────────────────────────────────────
// Every cron job runs through logJob so a failure is always visible in the log,
// and successful batch/resolve runs stamp .tmp/worker_heartbeat.json (read by
// the web /health endpoint) so a silently-dead worker is detectable.
// WAT calendar (watDateString/watYesterdayString/watMinutesSinceMidnight/WAT_TZ)
// and writeHeartbeat live in ./workerUtils.js — see there for the WAT-vs-UTC
// incident this depends on getting right.

const BOT_HEARTBEAT_FILE = join(ROOT, ".tmp", "bot_heartbeat.json");

// ── Crash-loop guard ─────────────────────────────────────────────────────────
// Servy's recoveryAction=RestartService (maxRestartAttempts=0, i.e. unbounded)
// relaunches a crashed worker unconditionally. If the crash happens inside the
// back-online batch itself (e.g. the 2026-07-05 OOM during runDailyBatch's
// [select]/[scrape] phase), the fresh process starts, checkHeartbeatFreshness
// sees the batch still isn't fresh for today, and immediately re-triggers the
// same expensive batch — a tight restart loop with no backoff. Confirmed in
// practice: 11 restarts in ~13 minutes on 2026-07-03 (~65s apart, matching how
// fast each attempt re-crashed). This guard detects "the previous process
// died within CRASH_LOOP_WINDOW_MS of starting, without a clean SIGINT/SIGTERM
// exit" and, if so, holds off the back-online retriggers for
// CRASH_LOOP_COOLDOWN_MS so Servy's restarts don't just keep re-running
// straight into the same crash.
const PROCESS_STATE_FILE = join(ROOT, ".tmp", "worker_process_state.json");
const CRASH_LOOP_WINDOW_MS = 3 * 60 * 1000; // previous start died within 3 min = crash, not a long healthy run
const CRASH_LOOP_COOLDOWN_MS = 10 * 60 * 1000; // hold off back-online retriggers this long after a detected crash loop

let crashLoopCooldownUntil = 0;

// event/at (not startedAt/cleanExit) so "when" always means the same thing —
// a prior startedAt/cleanExit shape read "start time" on one write path and
// "exit time" on the other, a latent trap for any future uptime-based check.
function writeProcessState(event: "start" | "clean-exit"): void {
  try {
    const tmpPath = `${PROCESS_STATE_FILE}.tmp`;
    writeFileSync(
      tmpPath,
      JSON.stringify({ event, at: new Date().toISOString() }, null, 2),
      "utf8"
    );
    // Atomic rename so a crash mid-write (the exact OOM/BSOD scenario this
    // guard exists to catch) can't leave a truncated file that the next
    // start's JSON.parse chokes on and silently treats as "never ran before".
    renameSync(tmpPath, PROCESS_STATE_FILE);
  } catch (err) {
    process.stderr.write(`[worker] process-state write failed: ${String(err)}\n`);
  }
}

// Fire-and-forget so a slow Telegram send never delays startup — every other
// staleness alert in this file (checkHeartbeatFreshness, checkBotHeartbeatFreshness)
// pushes through the same buildNotifiers/notifyAll pipeline; crash-loop detection
// was stderr-only (Servy log only), which pages nobody if the underlying crash is
// deterministic and the loop just keeps recurring every cooldown window instead.
async function alertCrashLoopDetected(
  prevAt: string | undefined,
  cooldownUntil: number
): Promise<void> {
  const notifiers = buildNotifiers(env);
  if (!notifiers.length) return;
  const alertSummary: BatchSummary = {
    date: watDateString(),
    analysed: 0,
    actionableCount: 0,
    errors: 0,
    actionable: [],
    alertText: `worker crash loop detected — previous start (${
      prevAt ?? "unknown, corrupt state file"
    }) did not exit cleanly and died within ${
      CRASH_LOOP_WINDOW_MS / 1000
    }s. Holding off back-online batch retriggers until ${new Date(cooldownUntil).toISOString()}.`,
  };
  await notifyAll(notifiers, alertSummary);
}

function checkCrashLoopOnStartup(): void {
  let raw: string | null = null;
  try {
    raw = readFileSync(PROCESS_STATE_FILE, "utf8");
  } catch {
    /* no previous state file — first start, nothing to detect */
  }
  if (raw !== null) {
    let armCooldown = false;
    let prevAt: string | undefined;
    try {
      const prev = JSON.parse(raw) as { event?: string; at?: string };
      prevAt = prev.at;
      if (
        prev.event === "start" &&
        prev.at &&
        Date.now() - new Date(prev.at).getTime() < CRASH_LOOP_WINDOW_MS
      ) {
        armCooldown = true;
      }
    } catch {
      // Corrupt/truncated file — can't rule out a mid-write crash, so don't
      // treat it the same as a clean first start.
      armCooldown = true;
    }
    if (armCooldown) {
      crashLoopCooldownUntil = Date.now() + CRASH_LOOP_COOLDOWN_MS;
      process.stderr.write(
        `[worker] crash loop detected (previous start ${
          prevAt ?? "unknown (corrupt state file)"
        } did not exit cleanly and died within ${
          CRASH_LOOP_WINDOW_MS / 1000
        }s) — holding off back-online batch retriggers until ${new Date(
          crashLoopCooldownUntil
        ).toISOString()}\n`
      );
      void alertCrashLoopDetected(prevAt, crashLoopCooldownUntil);
    }
  }
  writeProcessState("start");
}

function markCleanExit(): void {
  writeProcessState("clean-exit");
}

// Staleness alert: catches two distinct failure modes —
// (a) called once at startup, it flags "the daemon itself was dead" (the previous
//     process's lastBatch is already stale by the time a fresh process starts — this
//     is exactly what happened 2026-06-18→06-20, caught only by manual inspection);
// (b) called hourly while running, it flags "the daemon is alive but lastBatch hasn't
//     advanced" (a job silently hanging/erroring without tripping logJob's catch).
// It cannot detect "the daemon process itself has since died" from inside that same
// process — that requires an external watchdog (e.g. a Windows Service supervisor),
// which is a separate, larger change.
const HEARTBEAT_STALE_MS = 36 * 60 * 60 * 1000; // 36h — daily batch + some slack
let lastStaleAlertSentAt = 0;
const STALE_ALERT_REPEAT_MS = 12 * 60 * 60 * 1000; // don't re-alert more than every 12h

// Daily-batch back-online trigger: the 09:35 WAT cron slot is a single point
// in time — if the worker process is mid-restart at exactly that minute (Servy
// auto-restart, machine sleep/wake, etc.) the whole day's run is silently
// skipped with no catch-up, unlike acquireDailyJob below which retries on
// every hourly tick until it succeeds. Confirmed in practice: 2026-06-25
// through 06-28 all missed the (then-06:00 UTC) slot, leaving oracle-{date}.html
// and the booking-eligible picks stale for days. Mirrors isLakeFreshForToday/
// LAKE_TRIGGER_REPEAT_MS below, but keyed off lastBatch instead of lastAcquire.
const DAILY_BATCH_TRIGGER_REPEAT_MS = 6 * 60 * 60 * 1000; // don't retry a failing batch more than every 6h
// Slot floors for the back-online triggers below: "today has no data yet" is
// true and expected for every minute before the scheduled cron slot, so
// without this floor the first hourly tick after WAT midnight (~00:00-01:00
// WAT) always mistook "too early" for "missed" and fired the whole
// acquire+report+goals-batch chain hours ahead of schedule, every night —
// confirmed nightly in .tmp/servy_worker_stdout.log back to at least 2026-06-24,
// independent of any crash-loop.
// [2026-10-21 owner ruling — daily resumption moved to midnight]
// [2026-10-21 owner ruling #2 — resumption starts at 00:05, not 00:00]
// SUPERSEDED 2026-10-22, kept on the record rather than deleted: the reasoning
// (keep the whole chain on one side of the WAT date rollover, off the midnight
// lake-writer race) is still correct — only the hour changed.
// [2026-10-22 owner ruling — daily chain moves to 06:00 WAT] Measured defect:
// at 00:44 WAT the SportyBet card held 8 events for the new day, and the
// identical query at 06:0x WAT held 139. The 16 fixtures the 00:05 run captured
// were every one of them overnight Americas kick-offs (00:00Z-01:20Z), and
// `[daily-run] chain done` appears 0 times in 80,553 log lines — the 00:05 slot
// has never completed a chain. The floor therefore becomes 360 minutes =
// 06:00 WAT, i.e. the chain slot itself.
// The five-minute floor was deliberate and stays explained: the overnight feed
// is still settling at 00:00 and the lake writer and the acquisition used to
// race across the midnight boundary; a floor can only ever block BEFORE the
// slot, never after it, so raising it cannot delay anything that is already due.
//
// The 360 is load-bearing, not cosmetic. checkHeartbeatFreshness (hourly,
// `0 * * * *` below) fires a FULL acquireDailyJob + report whenever
// isLakeFreshForToday() is false for the CURRENT WAT date. The WAT date rolls
// over at midnight while the chain is not due until 06:00, so at 01:00, 02:00,
// 03:00, 04:00 and 05:00 WAT the lake is legitimately absent for today and a
// five-minute floor calls that "missed": five full acquisitions hours before
// the chain, against a card that is empty by definition at that hour.
const ACQUIRE_SLOT_MINUTES = 360; // 06:00 WAT — daily-run (gap-fill -> live-xG -> scrape -> report)
// Same floor for the batch gate. dailyBatchTriggerGate reads
// isDailyBatchFreshForToday (a 20h window keyed on the last batch date), which
// is false for the new WAT date in exactly the same 00:00-06:00 window, so a
// five-minute floor re-ran the full unified batch at 02:00-05:00 WAT too. It
// moves with the acquire floor above; leaving it at 5 keeps half the bug.
const DAILY_BATCH_SLOT_MINUTES = 360; // 06:00 WAT — unified-batch fallback only
// Heartbeats (cron literals `0 9 * * *` and `0 11 * * *` below).
//   09:00 WAT = CONFIRM. Reads the morning's four outputs (live-xG, lake,
//   analysis, delivered report) and re-runs the chain only when one is
//   genuinely absent — machine off at 06:00, daemon dead across the slot, or a
//   chain that died before the report. Distinct from the hourly
//   checkHeartbeatFreshness back-online logic: that one keeps retrying all day,
//   this one is the owner-visible "did the morning run?" checkpoint.
//   11:00 WAT = FINAL WORD + catch-up. By then a 1,000-fixture run (measured:
//   lake partition written ~07:15-07:35, report done by ~08:27 worst case) has
//   long finished, so a board still missing at 11:00 is a real failure, and the
//   re-run is the day's last automatic chance to produce a card at all.
//   [2026-10-22] The 09:30 slot is GONE: it was the "final word" for a 00:05
//   chain that never completed a chain, so it never had a night to be final
//   about. 11:00 replaces it, with a known finish time behind it.
//
// Coverage-watchdog grace (the `*/20 * * * *` schedule below). The chain runs
// the gap-fill and the ~13-minute live-xG browser pass BEFORE the scrape, so
// the fixture partition legitimately lands later than the slot. Measured on the
// 2026-10-22 model: 100 fixtures done by ~06:32 WAT, 1,000 by ~07:33, 1,500 by
// ~08:07. The gate is `watMinutesSinceMidnight() < slot + grace`, so:
//     slot 360 + grace 200 = 560m = 09:20 WAT — the first */20 tick after a
//     1,500-fixture day (08:07 worst measured finish), and deliberately one
//     tick after the 09:00 confirm heartbeat so the watchdog never races it.
// The old value was 90: slot 5 + 90 = 95m = 01:35 WAT, harmless. Carried over
// unchanged to a 06:00 slot it would have been slot+90 = 450m = 07:30 WAT —
// inside a normal 1,000-fixture run — and the watchdog would have logged "NO
// fixtures partition" and re-fired the acquisition through lakeTriggerGate on a
// day that was merely still working (the 2026-10-22 race class).
const WATCHDOG_GRACE_MINUTES = 200;

// [reliability fix] Hard ceiling on resolveYesterdayFixtures — confirmed live:
// a 2026-07-11 internet outage wedged this job 2+ hours with no ceiling at
// all (no job-level timeout existed anywhere in its call chain). Applied at
// every call site below (10:00 WAT cron, --run-now, --run-resolve), not just
// the cron slot, via resolveYesterdayWithTimeout.
const RESOLVE_YESTERDAY_TIMEOUT_MS = 15 * 60 * 1000; // 15 min

/** Races resolveYesterdayFixtures() against RESOLVE_YESTERDAY_TIMEOUT_MS — same
 *  Promise.race idiom as acquireChain.ts's awaitAcquireOrTimeout, adapted here
 *  as a self-contained wrapper (no shared "in-flight" tracking needed since,
 *  unlike the acquire chain, nothing else waits on this particular job from a
 *  second call site). On timeout this logs and returns so the caller (logJob,
 *  or a one-shot --run-* invocation) isn't blocked — the underlying job is NOT
 *  cancelled, it keeps running in the background and its eventual result is
 *  discarded (see resolveFixtures.ts's own web-search-sweep cap and
 *  fixtures.ts's killProcessTree for the pieces of that background work that
 *  DO get torn down). The timer is cleared on whichever branch wins so a fast
 *  run doesn't hold the process open for the full 15 minutes in one-shot CLI
 *  mode — see runOnce's comment above on why the event loop must drain
 *  naturally here, not via process.exit(). */
function resolveYesterdayWithTimeout(): Promise<void> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<void>((resolve) => {
    timer = setTimeout(() => {
      process.stderr.write(
        `[worker] resolve-yesterday timed out after ${RESOLVE_YESTERDAY_TIMEOUT_MS / 60_000}min — abandoning this run\n`
      );
      resolve();
    }, RESOLVE_YESTERDAY_TIMEOUT_MS);
  });
  return Promise.race([resolveYesterdayFixtures(), timeout]).finally(() => {
    if (timer) clearTimeout(timer);
  });
}

// [2026-09-05 Phase 4 — daily calibration activated] After resolve-yesterday
// has settled the previous day's picks into the ledger, recompute the
// calibration_factor.json (engine's calibrationFactor opt) DAILY — not just
// weekly/manually. Same tool the pipeline consumed all along:
// tools/compute_calibration.py reads .tmp/oracle-store/oracle_v2026_ledger.json
// and writes .tmp/oracle-store/calibration_factor.json. Fail-open: any missing
// ledger/tool just leaves the factor stale/inert (engine stays at factor 1.0);
// never blocks the resolve or batch path.
const CALIBRATION_RECOMPUTE_TIMEOUT_MS = 120_000;
async function runDailyCalibrationRecompute(): Promise<void> {
  const { spawn } = await import("node:child_process");
  const { existsSync } = await import("node:fs");
  const { join } = await import("node:path");
  const root = process.env.ORACLE_ROOT ?? join(process.cwd(), "..");
  const ledger = join(root, ".tmp", "oracle-store", "oracle_v2026_ledger.json");
  const script = join(root, "tools", "compute_calibration.py");
  if (!existsSync(ledger) || !existsSync(script)) {
    process.stdout.write("[calibration] skip — ledger or compute_calibration.py missing\n");
    return;
  }
  await new Promise<void>((resolve) => {
    const py = process.env.PYTHON_BIN ?? "python";
    const child = spawn(py, [script, "--window-days", "28"], {
      cwd: rootExists(root) ? root : undefined,
      stdio: "inherit",
      env: { ...process.env, PYTHONIOENCODING: "utf-8", PYTHONUTF8: "1" },
    });
    const timer = setTimeout(() => {
      process.stderr.write("[calibration] recompute timed out — leaving factor stale\n");
      child.kill();
      resolve();
    }, CALIBRATION_RECOMPUTE_TIMEOUT_MS);
    child.on("close", () => {
      clearTimeout(timer);
      resolve();
    });
    child.on("error", () => {
      clearTimeout(timer);
      resolve();
    });
  });
}

// Tiny helper — root may not exist relative to cwd in every entrypoint.
function rootExists(p: string): boolean {
  try {
    return require("node:fs").existsSync(p);
  } catch {
    return false;
  }
}

// Lake-staleness back-online trigger: unlike the alert above, this actively
// re-runs acquisition rather than just notifying — so a daemon that was down
// across 06:00 WAT catches up as soon as it restarts, instead of waiting for
// tomorrow's cron slot. Freshness window (LAKE_STALE_MS) lives in
// ./workerUtils.js's isLakeFreshForToday, imported above.
const LAKE_TRIGGER_REPEAT_MS = 6 * 60 * 60 * 1000; // don't retry a failing acquisition more than every 6h

// [Audit 2026] The two back-online trigger gates — policy extracted into
// triggerGate.ts so the slot/repeat/cooldown rules live in one tested place.
const lakeTriggerGate = new TriggerGate({
  slotMinutes: ACQUIRE_SLOT_MINUTES,
  repeatMs: LAKE_TRIGGER_REPEAT_MS,
});
const dailyBatchTriggerGate = new TriggerGate({
  slotMinutes: DAILY_BATCH_SLOT_MINUTES,
  repeatMs: DAILY_BATCH_TRIGGER_REPEAT_MS,
});

// [2026-10-23] Chain-preamble catch-up gate (see ./chainPreamble.ts for the
// measured defect). Same slot floor as the acquire trigger — before 06:00 a
// missing gap-fill is simply "not due yet" — and a 6h repeat cap so a failing
// gap-fill cannot re-spend 13 minutes of fetches on every hourly tick. No
// re-arm on failure: unlike an acquisition (which returns nothing and must be
// retried), a partial gap-fill already stamped its heartbeat with the reason,
// and the next honest attempt is the next chain run.
const chainPreambleGate = new TriggerGate({
  slotMinutes: ACQUIRE_SLOT_MINUTES,
  repeatMs: 6 * 60 * 60 * 1000,
});

// [2026-11-26 DNS outage] Spacing state for the unreachable-scrape retry lane
// (the `*/15 * * * *` schedule below). Deliberately in-process only: after a
// restart the lane should retry SOONER, not later — recovering a board the
// network cost us is the whole job, so a lost timestamp errs in the safe
// direction. 0 = never fired in this process, which the predicate reads as
// "infinitely long ago".
let lastUnreachableRetryAt = 0;

// readFixtureReportState/isLakeFreshForToday live in ./workerUtils.js — both
// read the same HEARTBEAT_FILE imported above.

// [Phase 5, scrape-triggered batch] Passed as acquireDailyJob's onAcquired
// hook at both real-scrape call sites below (06:00 WAT chain + the lake
// back-online trigger) — fires runUnifiedBatchOnce the moment fixtures are
// actually acquired, instead of only ever starting the daily->goals sequence
// on the next clock tick (09:35 WAT cron) or the next hourly back-online
// check. Routed through logJob (not a bare `void` call) so a rejection from
// runDailyBatch/runGoalsBatch is logged the same way the cron/back-online
// triggers already handle it, instead of becoming an unhandled promise
// rejection — Node terminates the process by default on those (adversarial
// review finding, 2026-07-21: this trigger fires first on a normal morning,
// so leaving it unguarded would turn an ordinary downstream batch failure
// into a full daemon crash). Not awaited here either way: acquireDailyJob's
// own promise (and therefore the sendDailyFixtureReport call that follows it
// at each site) must not block on the entire downstream batch finishing.
// runUnifiedBatchOnce's own in-flight guard + freshness check make the LATER
// cron/back-online triggers a fast no-op once this has already started or
// finished today's run — never a duplicate.
/** football-data.co.uk download (05:30 WAT). Fail-open: logs only; the 06:00 chain never waits on it. */
async function runFootballDataFetch(): Promise<void> {
  // One fetch at a time: the 05:30 cron, the 06:00 chain and the scrape-complete hook can all ask for it.
  if (fdFetchInFlight) return fdFetchInFlight;
  fdFetchInFlight = runFootballDataFetchOnce().finally(() => {
    fdFetchInFlight = null;
  });
  return fdFetchInFlight;
}
let fdFetchInFlight: Promise<void> | null = null;

/** Catch-up for a missed 05:30 cron (box off/asleep): fetch now when the copy is a day old. Fail-open, never throws. */
function ensureFootballDataFresh(reason: string): Promise<void> {
  if (fdFetchInFlight) return fdFetchInFlight;
  let stamp: unknown = null;
  try {
    stamp = JSON.parse(
      readFileSync(join(ROOT, ".tmp", "football_data_uk", "last_run.json"), "utf8")
    ) as unknown;
  } catch {
    stamp = null;
  }
  if (!footballDataNeedsFetch(stamp, Date.now())) return Promise.resolve();
  process.stdout.write(
    `[fd-fetch] ${reason}: the local football-data copy is stale or unstamped - fetching now (the 05:30 slot was missed)\n`
  );
  return runFootballDataFetch();
}

async function runFootballDataFetchOnce(): Promise<void> {
  try {
    const r = await runPythonScript(
      PYTHON_BIN,
      "-m",
      [
        "tools.fetch_football_data_uk",
        "--data-root",
        join(ROOT, ".tmp"),
        "--quiet",
        "--budget-s",
        "540",
      ],
      { cwd: ROOT, timeoutMs: 600_000 }
    );
    if (r.stderr) process.stderr.write(r.stderr);
    if (r.err) process.stderr.write(`[fd-fetch] FAILED - ${r.err.message}\n`);
  } catch (err) {
    process.stderr.write(`[fd-fetch] FAILED - ${String(err)}\n`);
  }
}

/** DC-DI correct-score refit right after the football-data fetch, only when .tmp/cs_model.json is missing or older
 *  than ORACLE_CS_FIT_DAYS (default 7). Fail-open: logs only; 20 min cap; the 06:00 chain never waits on it. */
async function runCsModelFit(today: string): Promise<void> {
  try {
    const out = join(ROOT, ".tmp", "cs_model.json");
    let mtimeMs: number | null = null;
    try {
      mtimeMs = statSync(out).mtimeMs;
    } catch {
      mtimeMs = null;
    }
    if (!shouldRefitCsModel(mtimeMs, Date.now(), csFitMaxAgeDays(process.env.ORACLE_CS_FIT_DAYS)))
      return;
    const r = await runPythonScript(
      PYTHON_BIN,
      "-m",
      [
        "tools.hfpts_cs_model",
        "fit",
        "--as-of",
        today,
        "--out",
        out,
        "--data-root",
        join(ROOT, ".tmp"),
      ],
      { cwd: ROOT, timeoutMs: CS_FIT_TIMEOUT_MS }
    );
    if (r.stdout) process.stdout.write(r.stdout);
    if (r.stderr) process.stderr.write(r.stderr);
    if (r.err) process.stderr.write(`[cs-fit] FAILED - ${r.err.message}\n`);
  } catch (err) {
    process.stderr.write(`[cs-fit] FAILED - ${String(err)}\n`);
  }
}

/** Per-team football-data numbers for today's slate (Elo, venue rates; counted by the Python engine since owner 2026-11-29). Fail-open. */
async function runFootballDataFeatures(today: string): Promise<void> {
  try {
    const r = await runPythonScript(
      PYTHON_BIN,
      "-m",
      [
        "tools.football_data_features",
        "--data-root",
        ".tmp",
        "--slate",
        ".tmp/fixtures/sportybet_today.json",
        "--as-of",
        today,
      ],
      { cwd: ROOT, timeoutMs: 120_000 }
    );
    if (r.stderr) process.stderr.write(r.stderr);
    if (r.err) process.stderr.write(`[fd-features] FAILED - ${r.err.message}\n`);
  } catch (err) {
    process.stderr.write(`[fd-features] FAILED - ${String(err)}\n`);
  }
}

// [2026-11-23 Issue 4] Input-health preflight (./inputHealth.ts), once per WAT date, shared by
// every path that reaches the engine (sendDailyFixtureReport's pre-engine hook + onScrapeComplete).
// Only memoised once today's sidecar is on disk: a run against yesterday's file must not count.
const inputPreflightByDate = new Map<string, Promise<unknown>>();
function sidecarDateOnDisk(): string | null {
  let fd: number | null = null;
  try {
    fd = openSync(join(ROOT, ".tmp", "fixtures", "sportybet_today.json"), "r");
    const buf = Buffer.alloc(200);
    const head = buf.toString("utf8", 0, readSync(fd, buf, 0, 200, 0));
    return /"date"\s*:\s*"(\d{4}-\d{2}-\d{2})"/.exec(head)?.[1] ?? null;
  } catch {
    return null;
  } finally {
    if (fd !== null) closeSync(fd);
  }
}
function ensureInputPreflight(date: string): Promise<unknown> {
  const prior = inputPreflightByDate.get(date);
  if (prior) return prior;
  if (sidecarDateOnDisk() !== date) {
    process.stdout.write(`[input-health] skipped — sidecar on disk is not ${date} yet\n`);
    return Promise.resolve(null);
  }
  const job = (async () => {
    const { sendTelegramText } = await import("@oracle/notify");
    const token = env.TELEGRAM_BOT_TOKEN;
    const chat = env.TELEGRAM_CHAT_ID;
    return runInputPreflight(date, {
      root: ROOT,
      python: PYTHON_BIN,
      env: { ...env, ...process.env },
      stat: (p) => {
        try {
          const s = statSync(p);
          return { size: s.size, mtimeMs: s.mtimeMs };
        } catch {
          return null;
        }
      },
      readJson: (p) => {
        try {
          return JSON.parse(readFileSync(p, "utf8")) as unknown;
        } catch {
          return null;
        }
      },
      writeJson: (p, v) => {
        mkdirSync(dirname(p), { recursive: true });
        writeFileSync(p, JSON.stringify(v, null, 2), "utf8");
      },
      runPython: (python, script, args, opts) => runPythonScript(python, script, args, opts),
      send: token && chat ? (text) => sendTelegramText(token, chat, text) : undefined,
      csFitDays: csFitMaxAgeDays(process.env.ORACLE_CS_FIT_DAYS),
    });
  })().catch((err) => {
    process.stderr.write(`[input-health] FAILED (ignored) - ${String(err)}\n`);
    return null;
  });
  inputPreflightByDate.set(date, job);
  return job;
}
setPreEngineHook(ensureInputPreflight);

function onScrapeComplete(count: number): void {
  if (count > 0)
    logJob("unified-batch@scrape-complete", async () => {
      // [2026-11-29] Backstop for a missed 05:30 fetch: the engine must not read a stale football-data copy. Normally
      // already done (started with the chain, below) or in flight; capped so a slow site can never hold the engine.
      await Promise.race([
        ensureFootballDataFresh("scrape-complete"),
        new Promise<void>((resolve) => setTimeout(resolve, 9 * 60_000).unref()),
      ]);
      // [2026-11-01] The sidecar-dependent gap-fill steps (injuries/referee AI-mode + remerge) can only run
      // once today's sidecar exists, so they run HERE, before the engine reads it. Best-effort, bounded.
      try {
        await runSidecarGapFillPass();
      } catch (err) {
        process.stderr.write(`[stats-gapfill] sidecar pass failed: ${String(err)}
`);
      }
      // [2026-09-12 — auto-send fix] post-batch hook: fire the fixture report
      // (booking → render → Telegram) the moment analysis completes, instead
      // of leaving it chained behind the (possibly slow/hung) acquire job.
      // [2026-11-23 Issue 4] The preflight builds the features (and every other missing input)
      // before the engine; the report path awaits the same run via setPreEngineHook.
      if (flagEnabled({ ...env, ...process.env }, INPUT_PREFLIGHT_FLAG))
        await ensureInputPreflight(watDateString());
      else await runFootballDataFeatures(watDateString());
      return runUnifiedBatchOnce("scrape-complete", () => sendDailyFixtureReport());
    });
}

// ── Daily chain @06:00 WAT + heartbeats @09:00/11:00 WAT ──────────────────────
// [2026-10-22 owner ruling] Supersedes the 2026-10-21 "12:00AM WAT" ruling
// quoted below. Quote of that earlier ruling, kept for the record: "Move the
// daily match resumption time to start from 12:00AM WAT (scrape, enrichments,
// analysis, HTML report, etc.) with a heartbeat check at 09:30 AM WAT (this is
// to confirm it ran, and if didn't because the machine was down, it triggers
// the full batch run)."
// Why it moved: at 00:44 WAT the card held 8 events for the new day and the
// same query at 06:0x WAT held 139 — nothing is published before dawn, so a
// midnight chain scraped an empty board by construction. The 09:30 heartbeat
// became 09:00 (confirm) + 11:00 (final word + catch-up).
//
// Order is a dependency chain, not a set of clock assumptions:
//   gap-fill      -> the analysis must see complete stats/xG/injuries tables
//   live-xG       -> the rolling team prior the engine reads at analysis time
//   acquire-daily -> scrape + lake + sidecar (+ injuries/availability top-ups);
//                    onScrapeComplete fires the unified batch the moment
//                    fixtures exist, so analysis starts without waiting for this
//                    function to return
//   catalog diff  -> rewrite the market-catalog overlay from the sidecar just
//                    written (was a 09:42 cron guessing that the scrape had
//                    landed; here it is structural)
//   report        -> booking -> render -> Telegram (single-delivery guarded; the
//                    batch's own afterBatch hook fires the same call)
//
// `dailyChainInFlight` is the flag the batch-fallback cron reads: while this
// chain is running, the fallback must not run its own batch/report — the chain
// is about to acquire and report itself, and a concurrent report reads a lake
// that has not been written yet (2026-10-22: stamped `no-fixtures` for a day
// whose acquisition had not started). The flag is slot-independent, so it
// still holds now that the pair sits at 06:00/06:10 rather than 00:05/00:10.
let dailyChainInFlight = false;

async function runDailyChain(): Promise<void> {
  process.stdout.write(`[daily-run] start ${new Date().toISOString()} (WAT ${watDateString()})\n`);
  const t0 = Date.now();
  // [2026-10-22 00:05-WAT incident, kept as the reason this flag exists] The
  // fallback (now 06:10, then 00:10) used to run its own batch + fixture report
  // unconditionally, on the assumption that the 00:05 chain would be done inside
  // 300s. It is not: stats gap-fill (208s) plus live-xG (135s) alone are 343s,
  // so on 2026-10-22 the fallback fired the report at 00:10:04 while this chain
  // was still in live-xG — i.e. BEFORE the chain had acquired anything — and
  // stamped `no-fixtures` for a day that had not been looked at. The flag makes
  // "chain first, fallback second" a fact rather than a ten-minute assumption.
  dailyChainInFlight = true;
  try {
    void ensureFootballDataFresh("daily-run"); // background: gap-fill + live-xG + the scrape take far longer than the fetch
    await runStatsGapFill();
    await runLiveXgRefresh();
    await acquireDailyJob(onScrapeComplete);
    try {
      await runCatalogDiffRefresh();
    } catch (err) {
      // Advisory only — a failed overlay diff must never cost the day's card.
      process.stderr.write(`[daily-run] catalog-diff skipped: ${String(err)}\n`);
    }
    await sendDailyFixtureReport();
    process.stdout.write(`[daily-run] chain done in ${((Date.now() - t0) / 1000).toFixed(1)}s\n`);
  } finally {
    dailyChainInFlight = false;
  }
}

/** Daily heartbeat — scheduled twice, `0 9 * * *` (09:00 WAT, CONFIRM) and
 *  `0 11 * * *` (11:00 WAT, FINAL WORD + catch-up). Answers ONE question — "did
 *  the morning actually produce today's board?" — then either confirms it or
 *  re-runs the whole chain. Same idempotent verdict at both slots.
 *
 *  It is deliberately stricter than `checkHeartbeatFreshness`'s back-online
 *  gates: those retry the moment a stale lake is seen, all day long, which is
 *  right for the 06:00 scrape but can hide a chain that died between the scrape
 *  and the report. This checkpoint looks at all four outputs (xG refresh, lake,
 *  analysis, delivered report) and only escalates when one is genuinely absent.
 *
 *  A lake that is fresh but EMPTY is not a miss: zero fixtures is a legitimate
 *  day, the chain already stamped the no-fixtures placeholder, and re-running
 *  would just scrape nothing again. */
/** [2026-11-03 zero-fixture outage] Does today still need a scrape it can
 *  trust?
 *
 *  `isLakeFreshForToday()` answers "is there a partition", which is the wrong
 *  question after a bad morning: the 06:12 WAT run on 2026-11-03 wrote an EMPTY
 *  `dt=2026-11-03` partition while every source was unreachable, so existence
 *  reported "fresh" for the rest of the day. That single true is what stopped
 *  the back-online trigger — the one path built for exactly this case — from
 *  ever firing when connectivity returned at 06:52.
 *
 *  An empty partition is treated as recovered only when the scrape itself says
 *  the day is genuinely empty (`acquisitionStatus === "empty"`, i.e. it read
 *  listing pages and SportyBet reported zero fixtures). That keeps a real empty
 *  day quiet — the documented "re-running would just scrape nothing again"
 *  rule — while a transport failure stays recoverable.
 *
 *  Async because population reads the lake, not the heartbeat; the DECISION
 *  itself is the pure, tested `shouldRecoverLake()` in workerUtils.ts so all
 *  three recovery nets cannot drift apart. */
async function lakeNeedsRecovery(): Promise<boolean> {
  return shouldRecoverLake(
    isLakeFreshForToday(),
    await isLakePopulatedForToday(),
    readAcquisitionStatus()
  );
}

async function runDailyHeartbeat(): Promise<void> {
  const today = watDateString();
  const reportState = readFixtureReportState();
  const lakeOk = isLakeFreshForToday();
  const lakePopulated = lakeOk ? await isLakePopulatedForToday() : false;
  // Distinguishes "the gap-fill never ran" from "it ran and finished partial" —
  // see statsGapFillStateForToday's comment. Both are advisory in the verdict,
  // both are printed on the line, and the WARN lines say which one.
  const gapFill = statsGapFillStateForToday();
  const verdict = dailyHeartbeatVerdict({
    date: today,
    xgOk: isLiveXgOkForToday(),
    gapFillOk: gapFill.ranToday && !gapFill.partial,
    gapFillPartial: gapFill.ranToday && gapFill.partial,
    lakeOk,
    lakePopulated,
    // [2026-11-03] "We couldn't look" must never read as "nothing to deliver".
    // The verdict itself is passed through so the heartbeat applies the SAME
    // rule as the recovery net (dayProvenEmpty) instead of a second opinion.
    acquisitionStatus: readAcquisitionStatus(),
    batchOk: isDailyBatchFreshForToday(readLastBatch()?.at),
    reportDeliveredDate: reportState.deliveredDate,
    reportPlaceholderDate: reportState.placeholderDate,
    reportPlaceholderReason: reportState.placeholderReason,
  });
  process.stdout.write(`${verdict.line}\n`);
  if (verdict.warnings.length) {
    for (const w of verdict.warnings) process.stderr.write(`[daily-heartbeat] WARN — ${w}\n`);
  }
  writeHeartbeat("dailyHeartbeat", {
    date: today,
    at: new Date().toISOString(),
    confirmed: verdict.confirmed,
    reason: verdict.reason || undefined,
    // "confirmed" answers "did the board ship"; warnings answer "was it built on
    // complete data". Keeping them apart is the point — 2026-10-23 was confirmed
    // with a gap-fill that had never run.
    warnings: verdict.warnings.length ? verdict.warnings : undefined,
    reran: false,
  });
  if (verdict.confirmed) {
    process.stdout.write("[daily-heartbeat] night run confirmed — nothing to re-run\n");
    return;
  }

  // MISS: the machine was off (or the daemon died) across the 06:00 WAT slot.
  // Page the owner, then run the same chain the cron would have run.
  process.stderr.write(`[daily-heartbeat] MISS — ${verdict.reason}; re-running the full batch\n`);
  const notifiers = buildNotifiers(env);
  if (notifiers.length) {
    const alertSummary: BatchSummary = {
      date: today,
      analysed: 0,
      actionableCount: 0,
      errors: 0,
      actionable: [],
      alertText:
        `Daily heartbeat (09:00/11:00 WAT): the morning run did not produce today's board (${verdict.reason}). ` +
        `State: ${verdict.line}. ` +
        "Re-running the full batch (enrichments -> scrape -> analysis -> HTML) now.",
    };
    try {
      await notifyAll(notifiers, alertSummary);
    } catch (err) {
      process.stderr.write(`[daily-heartbeat] alert failed: ${String(err)}\n`);
    }
  }
  await runDailyChain();
  // The chain's own onScrapeComplete/afterBatch path renders and sends; this is
  // the belt-and-braces call for the case where the scrape landed but the batch
  // hook never fired (runUnifiedBatchOnce is idempotent per day).
  await runUnifiedBatchOnce("daily-heartbeat", () => sendDailyFixtureReport());
  writeHeartbeat("dailyHeartbeat", {
    date: today,
    at: new Date().toISOString(),
    confirmed: dailyHeartbeatVerdict({
      date: today,
      xgOk: isLiveXgOkForToday(),
      gapFillOk: statsGapFillStateForToday().ranToday && !statsGapFillStateForToday().partial,
      gapFillPartial: statsGapFillStateForToday().ranToday && statsGapFillStateForToday().partial,
      lakeOk: isLakeFreshForToday(),
      lakePopulated: await isLakePopulatedForToday(),
      acquisitionStatus: readAcquisitionStatus(),
      batchOk: isDailyBatchFreshForToday(readLastBatch()?.at),
      reportDeliveredDate: readFixtureReportState().deliveredDate,
    }).confirmed,
    reran: true,
  });
}

/** [2026-11-26 DNS outage] Retry lane for a scrape that could not REACH the
 *  source. Runs every 15 min and does exactly what the hourly back-online block
 *  does — acquire, then report — while the day's placeholder says
 *  `scrape-unreachable` and no board has shipped.
 *
 *  Why the hourly tick alone is not enough (measured 2026-11-26): the chain
 *  failed at 05:00Z, the very next hourly tick retried 2 min later inside the
 *  same outage and burned itself on `CARD GATE — card 0 events`, and the tick
 *  after that (07:00Z) is the one that finally found the network back. Recovery
 *  took 2h49m, of which ~1h was "no attempt was even scheduled". With this lane
 *  the same morning has five attempts in that hour instead of none.
 *
 *  Bounded by design: only an unreachable SOURCE qualifies (a real empty day
 *  stamps `no-fixtures`, which must never be retried), the spacing is 15 min,
 *  and the lane stops at 12:00 WAT — by then the 11:00 WAT final-word heartbeat
 *  has paged the owner and re-run the chain, so more background scraping can
 *  only duplicate work. All state and thresholds live in ./unreachableRetry.ts. */
async function retryUnreachableScrape(): Promise<void> {
  const today = watDateString();
  const state = readFixtureReportState();
  const retry = shouldRetryUnreachableScrape({
    today,
    deliveredDate: state.deliveredDate,
    placeholderDate: state.placeholderDate,
    placeholderReason: state.placeholderReason,
    minutesSinceMidnight: watMinutesSinceMidnight(),
    msSinceLastAttempt: Date.now() - lastUnreachableRetryAt,
  });
  if (!retry) return;
  lastUnreachableRetryAt = Date.now();
  process.stdout.write(
    `[worker] ${today}: scrape was unreachable and no board has shipped — retry lane re-acquiring (the hourly tick would wait up to 60 min)\n`
  );
  // The same pair as the back-online block above, for the same reasons:
  // acquireDailyJob's run lock turns a second in-flight attempt into a no-op,
  // its onScrapeComplete hook starts the batch the moment fixtures land, and the
  // report call covers the case where the scrape landed but the hook did not.
  // Nothing here can double-send: sendDailyFixtureReport is delivery-guarded.
  await acquireDailyJob(onScrapeComplete);
  await sendDailyFixtureReport();
}

async function checkHeartbeatFreshness(): Promise<void> {
  // Called at startup and hourly (cron.schedule("0 * * * *", ...) below) — this
  // doubles as an hourly baseline memory reading independent of which jobs ran,
  // so a steady hour-over-hour climb is visible even on an hour with no batch.
  logMemoryUsage("hourly-tick");

  // [audit F-F] Bound the delivery ledger: keep the last 7 WAT dates so
  // `.tmp/delivery_ledger.json` cannot grow unbounded (same bug class as F-14).
  try {
    const keep: string[] = [];
    const now = Date.now();
    for (let d = 0; d < 7; d++) keep.push(watDateString(new Date(now - d * 86400_000)));
    pruneLedger(ledgerPath(ROOT), keep);
  } catch {
    /* ledger hygiene must never break the freshness tick */
  }

  // [2026-10-14 ledger/heartbeat gap] A board delivered outside the worker's
  // sendDailyFixtureReport (manual regeneration + resend script, bot /report)
  // writes the ledger but never stamps the heartbeat. Heal that here too, so a
  // ledger-only delivery is reflected within the hour even when no report run
  // fires on this tick. Fail-open like the prune above.
  try {
    reconcileFixtureDeliveryHeartbeat();
  } catch {
    /* bookkeeping must never break the freshness tick */
  }

  let lastBatchAt: string | undefined;
  try {
    const current = JSON.parse(readFileSync(HEARTBEAT_FILE, "utf8")) as Record<
      string,
      { at?: string } | undefined
    >;
    lastBatchAt = current.lastBatch?.at;
  } catch (err) {
    // [2026-09-24 incident — silent recovery failure] An unreadable/absent
    // heartbeat used to `return` here, which disabled BOTH back-online triggers
    // for that whole tick with no line in the log — the exact silent-failure
    // class that let 2026-09-24 run on yesterday's lake (and combined with a
    // 09:30 acquire cron (that was the slot on 2026-09-24; it is 06:00 since
    // 2026-10-22) and a 09:00Z hourly tick that never fired, ended the day
    // with a "no SportyBet fixtures" notice instead of a card). Treat "cannot
    // read the heartbeat" as "nothing is fresh": keep going with lastBatchAt
    // undefined and let the freshness predicates — which now read the on-disk
    // partitions as the source of truth — decide.
    process.stderr.write(
      `[worker] WARN heartbeat unreadable (${String(err)}) — evaluating back-online triggers anyway\n`
    );
  }

  // ── Chain-preamble catch-up (2026-10-23) ───────────────────────────────────
  // Runs BEFORE the acquire/batch triggers below, on purpose: the measured
  // 2026-10-23 defect was a morning whose scrape, analysis and report all
  // succeeded while the two steps that FEED the analysis (stats gap-fill,
  // live-xG) never ran at all, because they had exactly one caller — the 06:00
  // chain — and the daemon had started after 06:00. Enriching after the scrape
  // is enriching too late: `onScrapeComplete` fires the unified batch the
  // moment fixtures land. So the missing preamble is awaited here first, and
  // only then is the scrape allowed to start. Bounded by DEFAULT_PREAMBLE_BUDGET_MS
  // so a hung browser cannot cost the day's card (the work keeps running in the
  // background; the scrape proceeds).
  // See ./chainPreamble.ts for the full evidence trail and the four rules that
  // decide when this must NOT run (pre-slot, chain in flight, card already
  // shipped, no-fixtures day).
  {
    const preambleState = {
      gapFillFresh: isStatsGapFillFreshForToday(),
      xgFresh: isLiveXgFreshForToday(),
      minutesSinceMidnight: watMinutesSinceMidnight(),
      slotMinutes: ACQUIRE_SLOT_MINUTES,
      reportDeliveredToday: readFixtureReportState().deliveredDate === watDateString(),
      noFixturesToday:
        readFixtureReportState().placeholderDate === watDateString() &&
        readFixtureReportState().placeholderReason === "no-fixtures",
      chainInFlight: dailyChainInFlight,
    };
    const preamblePlan = planChainPreamble(preambleState);
    if (
      (preamblePlan.runGapFill || preamblePlan.runXg) &&
      chainPreambleGate.shouldFire(Date.now(), crashLoopCooldownUntil)
    ) {
      chainPreambleGate.markFired();
      await runChainPreambleCatchUp(preambleState, {
        runGapFill: runStatsGapFill,
        runXg: runLiveXgRefresh,
      });
      // [2026-11-23 owner: xG retry on a no-network boot] A failed live-xG run must get its one
      // retry on the next tick, not 6 h later when the card is already out. Only when the
      // gap-fill is fresh, so the 13-minute gap-fill is never re-spent; LIVE_XG_MAX_ATTEMPTS
      // closes the day after the retry, so this cannot loop.
      if (preamblePlan.runXg && !isLiveXgFreshForToday() && isStatsGapFillFreshForToday()) {
        chainPreambleGate.rearm();
      }
    }
  }

  // Checked before any lastBatch-related early return below, so a healthy
  // lastBatch never short-circuits this independent trigger.
  //
  // [2026-11-03 zero-fixture outage] Was `!isLakeFreshForToday()` — existence
  // only, so an empty partition written by a run with no internet (06:12 WAT
  // that morning) locked this trigger out for the whole day even after the
  // network came back at 06:52. `lakeNeedsRecovery()` asks the question this
  // trigger actually means: "is there a card we could analyse?"
  if (
    (await lakeNeedsRecovery()) &&
    lakeTriggerGate.shouldFire(Date.now(), crashLoopCooldownUntil)
  ) {
    lakeTriggerGate.markFired();
    process.stdout.write(
      "[worker] daily lake stale/missing — triggering back-online acquisition\n"
    );
    // After back-online acquisition completes, send the fixture report only —
    // deliberately does NOT also fire runGoalsBatch here [2026-07-10 cron
    // merge]. The daily-batch back-online trigger below now runs the full
    // unified daily->goals sequence, and both `if` blocks in this function
    // read `lastBatchAt` from the SAME heartbeat snapshot at the top of this
    // pass — a true back-online case (machine off across both 09:30 AND 09:35
    // WAT) has both the lake AND the daily batch stale simultaneously, so
    // both blocks fire in the same pass. Running runGoalsBatch from both
    // would double-run it for the same day. The daily-batch trigger's own
    // awaitAcquireDailyJobOrTimeout already waits for the acquireDailyJob this
    // block kicks off, so deferring the unified sequence to it is safe, not
    // just non-duplicating. (Known accepted gap: if runDailyBatch succeeds —
    // which writes the lastBatch heartbeat isDailyBatchFreshForToday checks —
    // but the chained runGoalsBatch then throws, no back-online trigger will
    // retry goals until the next calendar day; same class of gap as any other
    // logJob() failure here, which logs and does not auto-retry.)
    logJob("acquire-daily@back-online", async () => {
      void ensureFootballDataFresh("back-online");
      await acquireDailyJob(onScrapeComplete);
      // [2026-09-21 outage-day recovery fix] acquireDailyJob() only stamps
      // lastAcquire when fixtures were actually acquired (see its comment), so
      // a back-online run that completed with ZERO fixtures — e.g. every
      // source unreachable during a network outage, the fail-open empty
      // sidecar — leaves the lake stale for today. Without re-arming, the 6h
      // LAKE_TRIGGER_REPEAT_MS repeat cap then blocks every hourly tick from
      // retrying and the day stays dataless even after connectivity returns
      // (observed live 2026-09-21: back-online fired 09:59Z during an outage,
      // network healed ~10:0xZ, next allowed retry was 16:59 WAT). Re-arming
      // restores hourly retries until a run actually acquires fixtures —
      // lakeNeedsRecovery() is re-checked so a successful (or genuinely empty)
      // day never re-arms. [2026-11-03] The check is population-aware now: the
      // old `!isLakeFreshForToday()` returned FALSE for the empty partition a
      // network-outage run leaves behind, so no re-arm happened and recovery
      // waited for the next 6h window instead of the next hour.
      if (await lakeNeedsRecovery()) lakeTriggerGate.rearm();
      await sendDailyFixtureReport();
    });
  }

  // Same back-online pattern for the engine-decision daily batch — see
  // DAILY_BATCH_STALE_MS comment above for why this is needed independently
  // of the lake/acquire trigger above.
  if (
    !isDailyBatchFreshForToday(lastBatchAt) &&
    dailyBatchTriggerGate.shouldFire(Date.now(), crashLoopCooldownUntil)
  ) {
    dailyBatchTriggerGate.markFired();
    process.stdout.write(
      "[worker] daily batch stale/missing for today — triggering back-online run\n"
    );
    // [audit fix, P0-4] This trigger and the lake/acquire back-online trigger
    // above are two independent `if` blocks that can both fire in the same
    // checkHeartbeatFreshness() pass (e.g. a machine coming back online with
    // both the lake AND the batch stale) — without this handoff, this
    // logJob's runDailyBatch could start concurrently with the other one's
    // acquireDailyJob, the same race the cron-slot fix addresses below.
    //
    // [2026-07-10 cron merge] This is now also the SOLE back-online path for
    // runGoalsBatch — the lake/acquire trigger above deliberately stopped
    // calling it (see that trigger's comment) so a back-online restart runs
    // the unified daily->goals sequence exactly once, mirroring the merged
    // 09:35 WAT cron job's own daily-then-goals order (structural dependency:
    // goals' cross-batch veto reads the RunManifests runDailyBatch just wrote).
    // [Phase 5, scrape-triggered batch] Body is now runUnifiedBatchOnce —
    // this outer `if`'s slot-floor/6h-repeat/crash-loop gate decides WHETHER
    // to attempt a back-online trigger at all; runUnifiedBatchOnce's own
    // in-flight guard + fresh freshness re-check decide whether the attempt
    // actually does anything (a no-op if onScrapeComplete already covered
    // today, e.g. the lake/acquire trigger above just fired it).
    logJob("unified-batch@back-online", async () => {
      // [2026-11-30] A service restart lands here (not on acquire@back-online), and the
      // football-data stamp was never written that day: catch up the missed 05:30 fetch.
      void ensureFootballDataFresh("daily-batch-back-online");
      // [2026-09-12 — auto-send fix] post-batch hook: fire the fixture report
      // once the back-online analysis lands (see runUnifiedBatchOnce).
      await runUnifiedBatchOnce("back-online", () => sendDailyFixtureReport());
      // [2026-09-21 outage-day recovery fix] Mirror of the acquire re-arm
      // above: a batch that could not actually run (no fixtures — everything
      // unreachable during the outage) leaves lastBatch stale, and the 6h
      // DAILY_BATCH_TRIGGER_REPEAT_MS cap would otherwise block retries until
      // long after the network heals. The tick's own lastBatchAt snapshot is
      // stale by definition here, so re-read the heartbeat before deciding.
      if (!isDailyBatchFreshForToday(readLastBatch()?.at)) dailyBatchTriggerGate.rearm();
    });
  }

  // Fixture-report enrichment follow-up: sendDailyFixtureReport() sent today's
  // "blocked by data depth" placeholder but hasn't yet delivered the enriched
  // spreadsheet — retry every hour until allMarkets lands. sendDailyFixtureReport
  // is idempotent here: still-empty re-checks just re-skip without re-pinging.
  //
  // [2026-07-19 under-ban-delivery-choke fix] This hourly retry used to call
  // sendDailyFixtureReport directly with no gate on acquisition still being in
  // progress — it is a separate, independently-scheduled job with no built-in
  // dependency on acquire-daily@back-online (or the 06:00 cron slot) actually
  // finishing. Confirmed in production 2026-07-19: this job fired at 09:06:45
  // while acquire-daily was still running (it didn't finish until 09:08:25,
  // "ok in 769.5s"), delivering a report built from partially-updated on-disk
  // state — the report HTML shrank from 13.1MB (07-18) to 11.3MB (07-19)
  // despite an equal-or-higher fixture count, because [lineups] fetches were
  // still streaming in after the report had already been written and sent.
  // fixtureReportInFlight (dailyAcquisition.ts) only guards against this job
  // re-entering itself concurrently — it does not know whether acquisition is
  // still running. Fix: await acquisition first, same as the sibling
  // unified-batch@back-online block above (awaitAcquireDailyJobOrTimeout is a
  // no-op if nothing is tracked, and bails after ACQUIRE_CHAIN_TIMEOUT_MS so a
  // hung acquire job can't permanently starve this retry).
  const reportState = readFixtureReportState();
  const todayStr = watDateString();
  // [2026-08-22 owner fix A] The old gate required placeholderDate === today,
  // which meant a day where the report job DIED before stamping anything
  // (e.g. the 09:03 crash mid-render) had NO retry path at all — the stale
  // placeholder from YESTERDAY didn't match today, so the hourly follow-up
  // never fired and the report stayed undelivered all day. New rule: retry
  // whenever today isn't delivered AND today has no active suppression
  // (no-fixtures). A stale yesterday-placeholder no longer blocks anything.
  const suppressedToday =
    reportState.placeholderDate === todayStr && reportState.placeholderReason === "no-fixtures";
  // [2026-09-24 premature-alert fix] Before the acquire slot, "today isn't
  // delivered" is EXPECTED - firing the follow-up then sends a no-fixtures
  // alert for a card whose scrape hasn't had its chance yet (observed live:
  // the 08:41 WAT daemon-startup tick sent the exact "no SportyBet fixtures
  // for 2026-09-24" Telegram the owner quoted - its data-health line matches
  // the 07:41Z servy log line to the field). Skip audibly until the slot.
  if (watMinutesSinceMidnight() < ACQUIRE_SLOT_MINUTES) {
    process.stdout.write(
      `[worker] fixture-report follow-up: pre-acquire-slot (${watMinutesSinceMidnight()}m < ${ACQUIRE_SLOT_MINUTES}m), nothing is late yet - skipping`
    );
    return;
  }
  if (reportState.deliveredDate !== todayStr && !suppressedToday) {
    logJob("fixture-report@enriched-followup", async () => {
      await awaitAcquireDailyJobOrTimeout(ACQUIRE_CHAIN_TIMEOUT_MS);
      await sendDailyFixtureReport();
    });
  }
  // [2026-10-03] Missing-attempt alarm: on 2026-10-03 sendDailyFixtureReport
  // never ran even once (no `[fixture-report] start` all day) and nothing
  // said so — the heartbeat still showed yesterday's DELIVERED. Past the
  // acquire slot + WATCHDOG_GRACE_MINUTES, "today not delivered AND no attempt
  // today" is EXPECTED-never: log LOUDLY so the day cannot pass silently again.
  // (The hourly follow-up above already covers "attempted but blocked".)
  // [2026-10-22] The horizon used to be a bare slot + 60, which was 01:05 WAT
  // against a 00:05 slot. With the slot at 06:00 that same +60 is 07:00 WAT —
  // inside a normal 1,000-fixture run (measured finish ~07:33) — so the alarm
  // would fire a false LOUD line on every big day. It now shares the coverage
  // watchdog's grace, i.e. slot 360 + 200 = 09:20 WAT, past every measured run.
  if (
    reportState.deliveredDate !== todayStr &&
    reportState.attemptDate !== todayStr &&
    !suppressedToday &&
    watMinutesSinceMidnight() >= ACQUIRE_SLOT_MINUTES + WATCHDOG_GRACE_MINUTES
  ) {
    process.stderr.write(
      `[worker] LOUD — no fixture-report attempt for ${todayStr} ${watMinutesSinceMidnight() - ACQUIRE_SLOT_MINUTES}min past the acquire slot (no start line today) — sendDailyFixtureReport may never have run; inspect the worker log\n`
    );
  }

  if (!lastBatchAt) return;

  const ageMs = Date.now() - new Date(lastBatchAt).getTime();
  if (ageMs < HEARTBEAT_STALE_MS) return;
  if (Date.now() - lastStaleAlertSentAt < STALE_ALERT_REPEAT_MS) return;
  lastStaleAlertSentAt = Date.now();

  const ageHours = (ageMs / 3_600_000).toFixed(1);
  process.stderr.write(`[worker] STALE — lastBatch was ${ageHours}h ago (${lastBatchAt})\n`);

  const notifiers = buildNotifiers(env);
  if (!notifiers.length) return;
  // [2026-09-05 Phase 7] Distinguish failure modes in the alert: SportyBet
  // site-up probe (cheap endpoint) vs a genuinely-down worker. A site-up +
  // batch-stale is a scheduler/worker problem; site-down + batch-stale is an
  // upstream outage the back-online triggers will resolve when the site heals.
  let siteUp = true;
  try {
    const { isSiteUp } = await import("@oracle/booking");
    siteUp = (await isSiteUp()).up;
  } catch {
    // fail-open: booking package unloaded — keep the alert generic
  }
  const alertSummary: BatchSummary = {
    date: watDateString(),
    analysed: 0,
    actionableCount: 0,
    errors: 0,
    actionable: [],
    alertText:
      `daily batch hasn't run in ${ageHours}h (last: ${lastBatchAt}) — ` +
      (siteUp
        ? `worker may be down (SportyBet site is UP)`
        : `SportyBet site unreachable — likely an upstream outage`),
  };
  await notifyAll(notifiers, alertSummary);
}

// Cross-service staleness: the worker is the one daemon guaranteed to be running
// (it's the one with this check), so it also watches the Telegram bot's heartbeat
// (apps/bot/src/index.ts writeBotHeartbeat() — written after each successful
// getUpdates poll cycle, every ~50s normally). Sending the alert itself does NOT
// depend on the bot's poll loop: Telegram's sendMessage works from any process
// holding the token, so this can reach the owner even while the bot is down.
const BOT_HEARTBEAT_STALE_MS = 10 * 60 * 1000; // 10 min — generous vs. the ~50s poll cadence
let lastBotStaleAlertSentAt = 0;
const BOT_STALE_ALERT_REPEAT_MS = 60 * 60 * 1000; // re-alert hourly while still down (more urgent than the daily batch)
// [2026-10-15 supervisor nudge] The worker cannot restart a sibling Servy
// service, but on 2026-10-15 the bot sat dead across the whole morning batch
// with only hourly alerts to show for it. Writing a machine-readable nudge
// the supervisor (scripts/supervise.mjs / Servy recovery) watches lets the
// restart happen in minutes instead of whenever a human reads Telegram.
const BOT_RESTART_REQUEST_FILE = join(ROOT, ".tmp", "bot_restart_requested.json");
const BOT_RESTART_REQUEST_COOLDOWN_MS = 15 * 60 * 1000;
let lastBotRestartRequestAt = 0;

function requestBotRestart(detail: string): void {
  try {
    if (Date.now() - lastBotRestartRequestAt < BOT_RESTART_REQUEST_COOLDOWN_MS) return;
    lastBotRestartRequestAt = Date.now();
    const tmpPath = `${BOT_RESTART_REQUEST_FILE}.tmp`;
    writeFileSync(
      tmpPath,
      JSON.stringify({ at: new Date().toISOString(), reason: detail }, null, 2),
      "utf8"
    );
    renameSync(tmpPath, BOT_RESTART_REQUEST_FILE);
    process.stderr.write(`[worker] BOT STALE — restart requested (${detail})\n`);
  } catch (err) {
    process.stderr.write(`[worker] bot-restart request write failed: ${String(err)}\n`);
  }
}

async function checkBotHeartbeatFreshness(): Promise<void> {
  let lastPollAt: string | undefined;
  let missing = false;
  try {
    const current = JSON.parse(readFileSync(BOT_HEARTBEAT_FILE, "utf8")) as { at?: string };
    lastPollAt = current.at;
    if (!lastPollAt) missing = true;
  } catch {
    missing = true; // never started, or the file was removed — also worth alerting on
  }

  const ageMs = missing ? Infinity : Date.now() - new Date(lastPollAt!).getTime();
  if (!missing && ageMs < BOT_HEARTBEAT_STALE_MS) return; // healthy — nothing to do
  const detail = missing
    ? "no heartbeat recorded (bot never started, or .tmp/bot_heartbeat.json is missing)"
    : `last successful poll was ${(ageMs / 60_000).toFixed(0)}m ago (${lastPollAt})`;
  requestBotRestart(detail); // machine-readable nudge for the supervisor, every stale tick (15m cooldown)
  if (Date.now() - lastBotStaleAlertSentAt < BOT_STALE_ALERT_REPEAT_MS) return;
  lastBotStaleAlertSentAt = Date.now();

  process.stderr.write(`[worker] BOT STALE — ${detail}\n`);

  const notifiers = buildNotifiers(env);
  if (!notifiers.length) return;
  const alertSummary: BatchSummary = {
    date: watDateString(),
    analysed: 0,
    actionableCount: 0,
    errors: 0,
    actionable: [],
    alertText: `Telegram bot appears offline — ${detail}. Incoming commands (/run, /punt, /confirm, etc.) won't work until it's restarted.`,
  };
  await notifyAll(notifiers, alertSummary);
}

// logMemoryUsage lives in ./workerUtils.js — instrumentation added while
// diagnosing the 2026-07-05 worker OOM (see oracle_machine_crash_2026_07_05 memory).

function logJob(name: string, fn: () => Promise<unknown>): void {
  const started = Date.now();
  process.stdout.write(`[worker] ${new Date().toISOString()} ${name}: start\n`);
  logMemoryUsage(`${name}:start`);
  fn()
    .then(() => {
      const s = ((Date.now() - started) / 1000).toFixed(1);
      process.stdout.write(`[worker] ${new Date().toISOString()} ${name}: ok in ${s}s\n`);
      logMemoryUsage(`${name}:ok`);
    })
    .catch((err: unknown) => {
      const s = ((Date.now() - started) / 1000).toFixed(1);
      const msg = err instanceof Error ? (err.stack ?? err.message) : String(err);
      process.stderr.write(
        `[worker] ${new Date().toISOString()} ${name}: FAILED after ${s}s — ${msg}\n`
      );
      logMemoryUsage(`${name}:failed`);
    });
}

// ── Punt prompt (single delivery; owner ruling in chat 2026-09-30
// "confirmed": the 12:00/13:00 retry slots are DELETED — single delivery,
// no retries, overriding the plan's keep-default) ──
// Four booking-code slips per day (SLIP_LABELS — "Full Board", "Goals Only",
// "DC Only", "ACCA Builder"; owner ruling R2 fixes exactly four). One prompt at
// 10:00 WAT covering all four codes. No retries: a single text message carries
// all four codes; unfilled slips simply roll.

async function sendDailyPuntPrompt(retry: boolean): Promise<void> {
  // [2026-10-15 — no empty prompts] The board must be delivered before any
  // booking-code prompt goes out. On 2026-10-15 the engine crashed at import
  // (bad contract edit) and the harness correctly withheld the board, yet
  // this cron still fired all three prompts + the "0 analysed" summary on a
  // day with no picks. Gate on the delivery stamp; a withheld board gets ONE
  // honest notice naming the cause (placeholder reason), never punt prompts.
  const state = readFixtureReportState();
  if (state.deliveredDate !== watDateString()) {
    const cause =
      state.placeholderDate === watDateString() && state.placeholderReason
        ? `Board withheld (${state.placeholderReason}).`
        : `Today's board has not been delivered yet.`;
    await sendBoardWithheldNotice(cause);
    return;
  }
  for (let slipIndex = 0; slipIndex < SLIP_LABELS.length; slipIndex++) {
    if (retry && !shouldReprompt(ROOT, slipIndex)) continue; // already fulfilled today
    markPrompted(ROOT, slipIndex);
    await sendPuntPrompt(slipIndex);
  }
}

// ── GBM re-validation (Wave-2 telemetry, WS2-E) ─────────────────────────────
// tools/gbm_residual.py re-trains + walk-forward validates the residual GBM
// against Pinnacle-devigged closing odds and reports the RPS delta vs the
// +0.002 accept-gate threshold (PRD §8.3 / RPS_IMPROVEMENT_THRESHOLD in that
// script). This is intentionally cadenced to ~4 gameweeks (~28 days), not
// weekly: a gameweek's worth of new results barely moves a walk-forward RPS
// estimate, so re-running every 7 days would just burn CPU/log noise for no
// new signal. node-cron has no native "every N weeks" expression that stays
// aligned across month boundaries (cron's day-of-month field can't express
// "every 28 days" without drifting once months of differing length are
// involved), so this uses the simpler, more robust combination: a WEEKLY cron
// tick (same Sunday 03:00 WAT slot pattern as the other off-peak jobs in this
// file) gated by an internal last-run timestamp — the job itself is a no-op
// on any tick inside the 28-day window, and self-heals if a tick is missed
// (a dead process across several Sundays just runs late on the next tick,
// same back-online philosophy as the other staleness checks above).
//
// ⚠️ NON-NEGOTIABLE: this job NEVER flips ORACLE_V3_RATINGS, ORACLE_GBM_*, or
// any other config flag, no matter what the validation reports. Per this
// repo's standing rule, GBM/ratings graduate to shadow/live ONLY by a human
// reading this log and clearing the +0.002 RPS significance bar by hand —
// never by code. This job's ENTIRE job is to log the result somewhere a
// human will see it; it must not import or call anything from env.ts,
// workerContext.ts's config, or any flag-writing path.
const GBM_REVALIDATION_STATE_FILE = join(ROOT, ".tmp", "gbm_revalidation_state.json");
const GBM_REVALIDATION_INTERVAL_MS = 28 * 24 * 60 * 60 * 1000; // ~4 gameweeks

function shouldRunGbmRevalidation(): boolean {
  try {
    const raw = readFileSync(GBM_REVALIDATION_STATE_FILE, "utf8");
    const state = JSON.parse(raw) as { lastRunAt?: string };
    if (!state.lastRunAt) return true;
    return Date.now() - new Date(state.lastRunAt).getTime() >= GBM_REVALIDATION_INTERVAL_MS;
  } catch {
    return true; // no state file yet (first tick ever) or corrupt — run and (re)establish it
  }
}

function writeGbmRevalidationState(): void {
  try {
    const tmpPath = `${GBM_REVALIDATION_STATE_FILE}.tmp`;
    writeFileSync(
      tmpPath,
      JSON.stringify({ lastRunAt: new Date().toISOString() }, null, 2),
      "utf8"
    );
    renameSync(tmpPath, GBM_REVALIDATION_STATE_FILE); // atomic, same pattern as writeProcessState above
  } catch (err) {
    process.stderr.write(`[gbm-revalidation] state write failed: ${String(err)}\n`);
  }
}

/** Runs tools/gbm_residual.py to completion and logs its RPS-delta verdict.
 *  Read-only w.r.t. config/flags — see the non-negotiable comment above. Same
 *  best-effort execFile pattern as the other Python-tool crons in this repo
 *  (see dailyAcquisition.ts's runFotmobXgRefresh): a failure here degrades to
 *  a stderr log line, never throws, never takes down the worker daemon. */
async function runGbmRevalidation(): Promise<void> {
  if (!shouldRunGbmRevalidation()) {
    process.stdout.write("[gbm-revalidation] skipped — last run within the 28-day window\n");
    return;
  }
  const python = PYTHON_BIN;
  const script = join(ROOT, "tools", "gbm_residual.py");
  const start = Date.now();
  const { err, stdout, stderr } = await runPythonScript(python, script, [], { cwd: ROOT });
  if (stdout) process.stdout.write(stdout);
  if (stderr) process.stderr.write(stderr);
  const elapsed = ((Date.now() - start) / 1000).toFixed(1);
  if (err) {
    process.stderr.write(`[gbm-revalidation] FAILED after ${elapsed}s — ${err.message}\n`);
    // Do NOT update the state timestamp on failure — a failed run should not
    // block a retry on the next weekly tick from re-attempting sooner than 28 days.
    return;
  }
  process.stdout.write(
    `[gbm-revalidation] done in ${elapsed}s — see PASS/FAIL verdict above vs the +0.002 RPS ` +
      "accept gate. Read-only: no flag was touched by this job regardless of the result.\n"
  );
  writeGbmRevalidationState();
}

/** [PR 4b] Nightly stats-story gate (./statsStoryGate.ts): suspension state + calibration maps, one
 *  Telegram summary line per story. Fail-open; never throws. */
async function statsStoryGateJob(): Promise<void> {
  const { sendTelegramText } = await import("@oracle/notify");
  const token = env.TELEGRAM_BOT_TOKEN;
  const chat = env.TELEGRAM_CHAT_ID;
  const status = await runStatsStoryGate({
    root: ROOT,
    python: PYTHON_BIN,
    env: { ...env, ...process.env },
    runPython: (python, script, args, opts) => runPythonScript(python, script, args, opts),
    send: token && chat ? (text) => sendTelegramText(token, chat, text) : undefined,
  });
  process.stdout.write(`[stats-gate] ${status}\n`);
}

/** [fix plan issue 8] Nightly agreement-vs-engine comparison (./agreementCompare.ts): grades the shadow arm,
 *  keeps the one-way arm state, one Telegram line a day. Fail-open; never throws. */
async function agreementCompareJob(): Promise<void> {
  const { sendTelegramText } = await import("@oracle/notify");
  const token = env.TELEGRAM_BOT_TOKEN;
  const chat = env.TELEGRAM_CHAT_ID;
  const status = await runAgreementCompare({
    root: ROOT,
    python: PYTHON_BIN,
    env: { ...env, ...process.env },
    runPython: (python, script, args, opts) => runPythonScript(python, script, args, opts),
    send: token && chat ? (text) => sendTelegramText(token, chat, text) : undefined,
  });
  process.stdout.write(`[agreement-compare] ${status}\n`);
}

/** [owner 2026-12-05] Evening results & settlement board — the third daily document, 23:59 WAT.
 *
 *  It grades the day (`tools/results_board.py`: booked slips × the shared `book_as_grade` grader × a fresh
 *  results fetch), renders one HTML page and sends it in its own ledger slot (`board3`). The ledger makes the send
 *  write-once per date, so the 00:09 retry below re-grades and re-renders but can never double-post the board.
 *  Never throws: the status line goes to the log either way, and the morning boards are untouched.
 */
async function resultsBoardJob(date: string, opts: { noFetch?: boolean } = {}): Promise<void> {
  const token = env.TELEGRAM_BOT_TOKEN;
  const chat = env.TELEGRAM_CHAT_ID;
  if (!token || !chat) {
    process.stderr.write(
      "[results-board] WARN Telegram creds missing — graded board stays on disk\n"
    );
    return;
  }
  const res = await deliverResultsBoard({
    date,
    root: ROOT,
    token,
    chatId: chat,
    ...(opts.noFetch === true ? { noFetch: true } : {}),
  });
  process.stdout.write(`[results-board] ${date} ${res.status}: ${res.detail}\n`);
}

// Cron daemon — skipped entirely in one-shot CLI mode (see IS_ONE_SHOT above) so a
// single --run-* invocation exits cleanly instead of being held open by these timers.
if (!IS_ONE_SHOT) {
  // Must run before checkHeartbeatFreshness so a detected crash loop already
  // gates that very first back-online check, not just subsequent hourly ticks.
  checkCrashLoopOnStartup();

  // Catches "the daemon itself was dead" — the previous process's lastBatch is
  // already stale by the time this fresh process starts (see checkHeartbeatFreshness
  // comment above for the two failure modes this can and can't detect).
  void checkHeartbeatFreshness();
  void checkBotHeartbeatFreshness();

  // Every schedule below is pinned to explicit WAT (timezone: WAT_TZ) so the
  // fire time is correct regardless of the host's system clock — node-cron
  // otherwise evaluates cron expressions against the process's LOCAL
  // timezone, which silently produced a one-hour-early schedule here (this
  // box's local clock already IS WAT, so "30 8 * * *" fired at 08:30 WAT
  // local, not the intended 09:30 WAT the comments described as "08:30 UTC").
  // Fixed 2026-07-02 alongside the watDateString() staleness-date fix above —
  // see that comment for the related incident this schedule shift caused.

  // 1+2. DAILY RUN — 06:00 WAT (owner ruling 2026-10-22; supersedes the
  // 2026-10-21 "12:00AM WAT" ruling). One job, dependency-ordered (see
  // runDailyChain): stats gap-fill -> FotMob live-xG -> acquire-daily (scrape +
  // lake + sidecar + enrichments) -> catalog diff -> fixture report; the unified
  // batch fires the moment the scrape lands via onScrapeComplete, so the
  // analysis overlaps the rest of this chain instead of queueing behind it.
  //
  // This replaces the 2026-10-12 layout (gap-fill 07:00, 09:15 gate, acquire
  // 09:30, batch 09:35). The old order existed so the 09:30 card saw fresh
  // morning lines; the chain now runs the gap-fill inline and the card covers
  // the whole slate from 06:00 on, and the 09:00 WAT heartbeat below is what
  // confirms it actually ran (11:00 is the final word).
  // No Playwright swarm concurrency: live-xG's browser pass finishes before the
  // scrape starts (the 2026-07-05 OOM class this ordering avoids).
  // [2026-10-22 owner ruling — 00:05 -> 06:00 WAT] Measured: at 00:44 WAT the
  // SportyBet card held 8 events for the new day, the identical query at 06:0x
  // WAT held 139, and the 16 fixtures the 00:05 run did capture were all
  // overnight Americas kick-offs (00:00Z-01:20Z). `[daily-run] chain done`
  // appears 0 times in 80,553 log lines — the 00:05 slot never completed a
  // chain. The 2026-10-21 rationale for 00:05 (stay on one side of the WAT date
  // rollover) is not deleted, it is superseded: 06:00 is on the same side of the
  // rollover and on the right side of the book's publishing window.
  // The batch FALLBACK below moves with it, 10 minutes later, so the "chain
  // first, fallback second" ordering the paragraphs above depend on stays
  // structural rather than a race on one clock minute.
  cron.schedule(
    "30 5 * * *",
    () =>
      logJob("fd-fetch@05:30-WAT", async () => {
        await runFootballDataFetch();
        await runCsModelFit(watDateString());
      }),
    {
      timezone: WAT_TZ,
    }
  );
  cron.schedule("0 6 * * *", () => logJob("daily-run@06:00-WAT", runDailyChain), {
    timezone: WAT_TZ,
  });

  // 3. Unified Batch FALLBACK — 06:10 WAT, exactly 10 minutes after the chain.
  // On a healthy morning onScrapeComplete already started (or finished) today's
  // run, so runUnifiedBatchOnce's in-flight guard + per-day freshness check make
  // this a fast no-op logged as "already fresh for today". It exists for the
  // scrape-landed-but-hook-never-fired case (and for a chain that crashed after
  // the sidecar write).
  //
  // The goals pipeline's cross-batch veto reads the RunManifests runDailyBatch
  // just wrote, so daily MUST complete before goals starts — running them
  // sequentially inside runUnifiedBatchOnce (not two adjacent cron slots) keeps
  // that dependency structural rather than a ten-minute clock assumption.
  cron.schedule(
    "10 6 * * *",
    () =>
      logJob("unified-batch@06:10-WAT", () => {
        // [2026-10-22 00:05-WAT incident, slots since moved to 06:00/06:10] The
        // chain is still in flight at +10 min on every normal morning: gap-fill
        // + live-xG alone are 343s, and the acquire chain that follows runs far
        // longer, so running the batch + report here would race an acquisition
        // that has not happened yet. Skip the whole fallback while the chain
        // owns the slot; its own report call follows the acquisition.
        if (dailyChainInFlight) {
          process.stdout.write(
            "[unified-batch] skip — 06:00 daily chain still running (it acquires, then reports)\n"
          );
          return Promise.resolve();
        }
        // [2026-09-12 — auto-send fix] post-batch hook: fire the fixture report
        // once the analysis lands (see runUnifiedBatchOnce).
        return runUnifiedBatchOnce("cron", () => sendDailyFixtureReport());
      }),
    { timezone: WAT_TZ }
  );

  // 3b. CONFIRM HEARTBEAT — 09:00 WAT. Same idempotent verdict function as the
  // 11:00 slot below: it reads the morning's four outputs and either confirms
  // them or starts the catch-up re-run. After a 06:00 chain this is no longer a
  // rescue path — it is the checkpoint with ~2.5h of measured slack behind it
  // (1,000-fixture run finishes ~07:33, 1,500 ~08:07), so a miss here means the
  // chain really did not happen.
  cron.schedule("0 9 * * *", () => logJob("daily-heartbeat@09:00-WAT", runDailyHeartbeat), {
    timezone: WAT_TZ,
  });

  // 3c. FINAL-WORD HEARTBEAT — 11:00 WAT (owner ruling 2026-10-22: the 09:30
  // slot is replaced). This is the last automatic chance to notice a missing
  // board and produce one: nothing upstream can still be running by 11:00 on any
  // measured day, so a MISS is a real failure and the catch-up re-run it starts
  // has until the afternoon to deliver. It also catches the case where the
  // 09:00 confirm started a re-run that then died.
  // [2026-10-22] The 09:30 slot this replaces is deleted, not kept: it was the
  // "final word" for a 00:05 chain that never completed a chain. No 09:30 slot
  // remains anywhere in this file.
  cron.schedule("0 11 * * *", () => logJob("daily-heartbeat@11:00-WAT", runDailyHeartbeat), {
    timezone: WAT_TZ,
  });

  // 4. Resolve yesterday's results — 10:00 WAT.
  cron.schedule(
    "0 10 * * *",
    () => logJob("resolve-yesterday@10:00-WAT", resolveYesterdayWithTimeout),
    { timezone: WAT_TZ }
  );
  // [2026-09-05 Phase 4] Daily calibration recompute — 10:05 WAT, AFTER resolve
  // settles yesterday's ledger rows. Fail-open (missing ledger/tool just skips);
  // never waits on resolve's completion (independent, non-blocking).
  cron.schedule(
    "5 10 * * *",
    () => logJob("calibration-recompute@10:05-WAT", runDailyCalibrationRecompute),
    { timezone: WAT_TZ }
  );

  // 5. Punt prompt — single 10:00 WAT delivery (owner D2 2026-09-30: the
  // 12:00/13:00 retry slots are deleted — single delivery, no retries).
  // Runs alongside resolve-yesterday above; independent jobs, no shared state.
  cron.schedule(
    "0 10 * * *",
    () => logJob("punt-prompt@10:00-WAT", () => sendDailyPuntPrompt(false)),
    { timezone: WAT_TZ }
  );

  // 6. Kaggle refresh — DAILY 04:00 WAT (was Saturday-only until 2026-11-01). kaggle_fetch.py skips any
  //    dataset still inside its own cadence window, so on a day the Kaggle files have not moved this is
  //    the cheap local re-derivation (transfermarkt, availability, xG table); on a day they have, the
  //    06:00 WAT chain reads them fresh. The function keeps its historical name.
  cron.schedule("0 4 * * *", () => logJob("kaggle-refresh", runWeeklyKaggleRefresh), {
    timezone: WAT_TZ,
  });

  // 6b. Daily catalog-diff refresh — 06:35 WAT ([2026-09-10 data-health]).
  //  It used to be a 09:42 slot that guessed "the 09:30 acquisition has landed
  //  by now"; the overlay is refreshed inside runDailyChain() deterministically
  //  (right after acquire-daily returns), so this slot is only the belt-and-
  //  braces re-run for a chain that died before it got there. Cheap (--diff-only
  //  reads the sidecar already on disk) and still part of the weekly chain.
  //  [2026-10-22 — moved 00:35 -> 06:35 with the chain] It must sit AFTER the
  //  chain's own diff, i.e. after ~06:35 on a normal day. Left at 00:35 against
  //  a 06:00 chain it would run 5.5h BEFORE the sidecar it diffs is rewritten,
  //  diffing yesterday's overlay against yesterday's sidecar — the exact shape
  //  already visible in the log as a `removed vs previous: 334` shrink
  //  (the 2026-10-22 stale-overlay run). 06:35 keeps the original intent (a
  //  post-chain belt-and-braces pass) and stays well inside the 06:00-08:00
  //  window the chain owns.
  cron.schedule("35 6 * * *", () => logJob("catalog-diff@06:35-WAT", runCatalogDiffRefresh), {
    timezone: WAT_TZ,
  });

  // 7. Heartbeat freshness check — every hour, on the hour (timezone is a
  // no-op for an every-hour cadence, but pinned for consistency).
  cron.schedule("0 * * * *", () => void checkHeartbeatFreshness(), { timezone: WAT_TZ });

  // [2026-11-26 DNS outage] UNREACHABLE-SCRAPE RETRY LANE — the hourly tick
  // above is the only retry after a scrape that could not reach SportyBet, and
  // one of those ticks is always spent retrying too early (2 min after the
  // chain's own failure, on 2026-11-26), which is how a board that was ready at
  // 07:13Z shipped at 07:49Z instead of ~07:20Z. Every 15 min, and a no-op on
  // every day that is not an unreachable-source day: the predicate in
  // ./unreachableRetry.ts requires today's `scrape-unreachable` placeholder,
  // no delivered board, 15 min of spacing and a 12:00 WAT cutoff.
  //
  // Deliberately NOT wrapped in logJob: logJob writes a start/ok pair on every
  // tick whether or not the lane fires, i.e. 96 no-op lines a day on a healthy
  // morning. The function logs its own line when it acts, and this catch keeps
  // a rejection from becoming an unhandled rejection (which would kill the
  // daemon) without the idle noise.
  cron.schedule(
    "*/15 * * * *",
    () => {
      retryUnreachableScrape().catch((err: unknown) => {
        process.stderr.write(
          `[unreachable-retry] FAILED - ${err instanceof Error ? (err.stack ?? err.message) : String(err)}\n`
        );
      });
    },
    { timezone: WAT_TZ }
  );

  // [2026-09-24 incident] DAILY-COVERAGE WATCHDOG — the morning acquisition had
  // exactly two chances to notice it had not run: the acquire cron and the
  // hourly checkHeartbeatFreshness tick. On 2026-09-24 NEITHER fired, today's
  // `dt=` fixtures partition was never written, and the day produced a "no
  // SportyBet fixtures for <today>" notice instead of a card — with nothing in
  // the log saying the acquisition never landed. This watchdog is independent of
  // both paths: once the acquire slot has clearly passed (slot +
  // WATCHDOG_GRACE_MINUTES, i.e. 360 + 200 = 560m = 09:20 WAT since the
  // 2026-10-22 move to 06:00), a missing today-partition logs LOUDLY and
  // re-fires acquisition through the existing lakeTriggerGate, so the 6h repeat
  // cap and the crash-loop cooldown still bound how often it can hammer the
  // scrape. On a healthy day it is a silent no-op (fresh partition ⇒ return).
  // [2026-09-29 incident — EMPTY partition] Existence is not enough: the
  // morning acquire can write a schema-only partition + empty sidecar (all
  // sources 0 on a transient blip) and the gate above passes all day. So a
  // present partition is re-checked for POPULATION — empty today ⇒ same LOUD
  // + re-fire path. isLakeFreshForToday itself is untouched (gap-fill and
  // back-online depend on its existence form).
  //
  // [2026-11-03 zero-fixture outage] The re-fire also consults the scrape's own
  // verdict (see the dayProvenEmpty branch below): an empty partition the
  // scrape PROVED is empty is settled, everything else (unreachable, unknown,
  // 0 listing pages walked) is a miss that keeps retrying.
  cron.schedule(
    "*/20 * * * *",
    () =>
      logJob("daily-coverage-watchdog", async () => {
        if (watMinutesSinceMidnight() < ACQUIRE_SLOT_MINUTES + WATCHDOG_GRACE_MINUTES) return;
        if (isLakeFreshForToday()) {
          if (await isLakePopulatedForToday()) return;
          // [2026-11-03 zero-fixture outage] An empty partition is only a MISS
          // when the scrape could not prove it looked. When the verdict says the
          // day is genuinely empty, re-firing just scrapes nothing again — the
          // rule this watchdog's own comment states. Before this split the
          // verdict did not exist, so a real empty day was re-fired every 6h.
          if (dayProvenEmpty(readAcquisitionStatus())) {
            process.stderr.write(
              `[watchdog] empty fixtures partition for ${watDateString()} — the scrape proved the day is genuinely empty, nothing to re-fire\n`
            );
            return;
          }
          process.stderr.write(
            `[watchdog] EMPTY fixtures partition for ${watDateString()} — acquisition ran but scraped 0 events (or could not reach the source); re-firing via the lake trigger gate\n`
          );
        } else {
          process.stderr.write(
            `[watchdog] NO fixtures partition for ${watDateString()} — the acquisition has not landed today; re-firing via the lake trigger gate\n`
          );
        }
        if (!lakeTriggerGate.shouldFire(Date.now(), crashLoopCooldownUntil)) {
          process.stderr.write(
            "[watchdog] re-fire suppressed by the 6h repeat / crash-loop gate\n"
          );
          return;
        }
        lakeTriggerGate.markFired();
        await acquireDailyJob(onScrapeComplete);
        // [2026-11-03 zero-fixture outage] A re-fire that acquires nothing (the
        // outage is still on) must not consume the 6h window: re-arm so the
        // next tick can try again, exactly as the back-online trigger does.
        // lakeNeedsRecovery() is the same question, so a genuine empty day (or a
        // successful scrape) leaves the gate closed.
        if (await lakeNeedsRecovery()) lakeTriggerGate.rearm();
      }),
    { timezone: WAT_TZ }
  );

  // 8. Bot heartbeat check — every 10 min (its own staleness threshold is
  // 10 min, not the 36h daily-batch threshold, so it needs tighter polling).
  cron.schedule("*/10 * * * *", () => void checkBotHeartbeatFreshness(), { timezone: WAT_TZ });

  // 9. Closing-odds sweep — every 5 min (PR-8a). Timezone pin is a no-op for
  // this cadence (minutes are timezone-invariant) — kept for consistency with
  // the hourly/10-min jobs above. Restart-safe: re-derives "who's due" from
  // storage every tick rather than tracking any in-memory per-fixture timer.
  cron.schedule("*/5 * * * *", () => logJob("closing-odds-sweep", closingOddsSweepJob), {
    timezone: WAT_TZ,
  });

  // 9b. Learning loop — nightly settle (every analysed fixture's candidates -> outcomes.jsonl)
  // then refit contract/method_state.json. [2026-10-11 L16] The closing-odds capture it needs
  // rides the 5-min sweep above (ORACLE_CLOSING_ODDS); this is the nightly half
  // (ORACLE_LEARNING_LOOP, default on). Schedule/name constants: learningLoop.ts.
  cron.schedule(LEARNING_LOOP_CRON, () => logJob(LEARNING_LOOP_NAME, learningLoopJob), {
    timezone: WAT_TZ,
  });

  // 10. GBM re-validation — Sunday 03:00 WAT (weekly cron tick, internally
  // gated to ~4 gameweeks — see runGbmRevalidation's header comment for why
  // this shape was chosen over trying to express "every 28 days" in cron
  // syntax directly). Telemetry only: logs the tools/gbm_residual.py RPS-delta
  // verdict vs the +0.002 accept gate. NEVER auto-enables ORACLE_V3_RATINGS or
  // any other flag — see the loud warning on runGbmRevalidation itself.
  cron.schedule("0 3 * * 0", () => logJob("gbm-revalidation@sun-03:00-WAT", runGbmRevalidation), {
    timezone: WAT_TZ,
  });

  // 11. [PR 4b] stats-v1 story gate — 10:50 WAT, after the learning loop's results fetch + settle.
  cron.schedule(STATS_GATE_CRON, () => logJob(STATS_GATE_NAME, statsStoryGateJob), {
    timezone: WAT_TZ,
  });

  // 12. [fix plan issue 8] agreement shadow vs engine arm — 10:55 WAT, after the stats-story gate.
  cron.schedule(AGREEMENT_COMPARE_CRON, () => logJob(AGREEMENT_COMPARE_NAME, agreementCompareJob), {
    timezone: WAT_TZ,
  });

  // 13. [owner 2026-12-05] Results & settlement board — 23:59 WAT, the day's own date.
  //     Two reasons for this exact slot: (a) the owner reads the day's outcome before bed; (b) almost every
  //     kick-off on the board has finished by then, so the board is about results, not predictions. Fixtures that
  //     end after the cut-off are rendered as PENDING with the reason — never guessed, never counted as losses.
  //     Write-once in the ledger (`board3`), so nothing else in the chain can duplicate it.
  cron.schedule(
    "59 23 * * *",
    () => logJob("results-board@23:59-WAT", () => resultsBoardJob(watDateString())),
    { timezone: WAT_TZ }
  );

  // 13b. One retry, ten minutes into the new day, for the date that just ended. A Telegram blip or a gismo timeout
  //      at 23:59 would otherwise mean the day is never settled in the chat. The ledger refuses the second send if
  //      the first one landed, so this is a retry, not a second board.
  cron.schedule(
    "9 0 * * *",
    () => logJob("results-board-retry@00:09-WAT", () => resultsBoardJob(watYesterdayString())),
    { timezone: WAT_TZ }
  );
}

// Graceful shutdown — stop cron schedules so the daemon exits cleanly under SIGINT/SIGTERM.
for (const sig of ["SIGINT", "SIGTERM"] as const) {
  process.on(sig, () => {
    process.stdout.write(`[worker] ${sig} received — stopping cron schedules\n`);
    for (const task of cron.getTasks().values()) task.stop();
    // Only the daemon writes PROCESS_STATE_FILE (checkCrashLoopOnStartup is
    // gated the same way) — a one-shot invocation signaled mid-run must not
    // stamp cleanExit:true over the daemon's own crash-loop tracking.
    if (!IS_ONE_SHOT) markCleanExit();
    process.exit(0);
  });
}

if (process.argv.includes("--run-acquire-now")) {
  void runOnce("--run-acquire-now", () => acquireDailyJob());
}

// [2026-08-22 owner fix A] One-shot for the Telegram /run command: scrape +
// news enrichment + fixture HTML report in one process, bypassing the cron
// chain. handleRun in apps/bot spawns this fire-and-forget after its own
// summary so a Telegram trigger ALWAYS produces the full HTML report.
if (process.argv.includes("--run-acquire-and-report")) {
  void runOnce("--run-acquire-and-report", async () => {
    await acquireDailyJob(onScrapeComplete);
    await sendDailyFixtureReport();
  });
}

if (process.argv.includes("--run-now")) {
  // [2026-10-25 single-writer] Was `runDailyBatch("manual")` — the second,
  // never-scheduled analyst (runAnalysis + goals hook + its own RunManifest).
  // Two code paths meant two meanings of "today's analysis", two authors of
  // `lastBatch`, and two engines that could disagree about the same sidecar. The
  // canonical chain is the one the 06:00 cron runs: acquire → report →
  // settlement. `--run-now` now runs exactly that, so a manual run can never
  // produce an artefact the scheduled path would not.
  void runOnce("--run-now", async () => {
    await acquireDailyJob(onScrapeComplete);
    await sendDailyFixtureReport();
    await resolveYesterdayWithTimeout();
  });
}

if (process.argv.includes("--run-goals-now")) {
  void runOnce("--run-goals-now", () => runGoalsBatch("manual"));
}

if (process.argv.includes("--refresh-kaggle")) {
  void runOnce("--refresh-kaggle", () => runWeeklyKaggleRefresh());
}

if (process.argv.includes("--run-resolve")) {
  void runOnce("--run-resolve", () => resolveYesterdayWithTimeout());
}

if (process.argv.includes("--run-report-now")) {
  void runOnce("--run-report-now", sendDailyFixtureReport);
}

// [2026-10-21 owner-approved re-delivery] Same pipeline as --run-report-now,
// with the daily-delivered guard bypassed exactly once. Writes its own ledger
// record for the NEW content hash, so the override cannot leak into tomorrow.
if (process.argv.includes("--force-redeliver")) {
  void runOnce("--force-redeliver", () =>
    sendDailyFixtureReport({
      forceRedeliver: true,
      redeliveryReason: redeliverReasonArg(),
    })
  );
}

// [2026-11-11] `--recodes --date=YYYY-MM-DD --redeliver-reason "..."`: re-issue
// the booking codes a delivered day is missing. On 2026-11-11 a 4.5-min DNS outage
// during the board re-price left 13 of 14 slips without codes; re-running the whole
// engine would have changed nothing about the board, so this re-books ONLY the
// kinds with no code from the day's method file, keeps every code that exists
// (`GU5252`), re-renders the card from the day's JSON artifact and re-sends it with
// the reason in the ledger. Refuses to run without a stated reason.
if (process.argv.includes("--recodes")) {
  void runOnce("--recodes", async () => {
    const date = recodesDateArg(process.argv);
    await runRecodesCli({
      ...(date ? { date } : {}),
      reason: String(redeliverReasonArg() ?? ""),
      dryRun: process.argv.includes("--dry-run"),
    });
  });
}

// [2026-11-11] `--resend --date=YYYY-MM-DD --redeliver-reason "..."`: deliver the
// day's card again with the CURRENT caption logic. Added the same evening as
// `--recodes` because that recovery was itself lossy: the artifact held eight codes
// and the 1,024-character caption cut two of them. The artifact was right, the card
// was wrong, and the owner still needed the codes — the same board, one more
// reasoned delivery. Never books, never rebuilds the board.
if (process.argv.includes("--resend")) {
  void runOnce("--resend", async () => {
    const date = recodesDateArg(process.argv);
    await runResendCli({
      ...(date ? { date } : {}),
      reason: String(redeliverReasonArg() ?? ""),
      dryRun: process.argv.includes("--dry-run"),
    });
  });
}

// [owner 2026-12-05] `--results-board [--date=YYYY-MM-DD] [--no-fetch]`: grade and
// deliver the evening results & settlement board on demand. Default date = today
// (WAT). `--no-fetch` grades whatever results are already on disk, which is what
// you want when re-rendering after a late score arrives.
if (process.argv.includes("--results-board")) {
  void runOnce("--results-board", () =>
    resultsBoardJob(recodesDateArg(process.argv) ?? watDateString(), {
      noFetch: process.argv.includes("--no-fetch"),
    })
  );
}

// [2026-10-21 nightly-chain smoke test; slot moved 2026-10-22] Runs exactly
// what the 06:00 WAT cron runs — stats gap-fill, live-xG refresh, acquire-daily
// (+ onScrapeComplete firing the unified batch), catalog diff, fixture report —
// so the 06:00 path can be exercised on demand instead of waiting for the clock.
if (process.argv.includes("--run-daily-chain")) {
  void runOnce("--run-daily-chain", runDailyChain);
}

// [2026-10-21 daily-heartbeat smoke test; slots moved 2026-10-22] Runs the
// daily heartbeat verbatim (the same function behind the 09:00 confirm and the
// 11:00 final word), including the re-run when it decides the morning never
// produced today's board. Safe to run twice: the verdict is read from disk and
// the re-run path is the same guarded chain as the cron.
if (process.argv.includes("--run-daily-heartbeat")) {
  void runOnce("--run-daily-heartbeat", runDailyHeartbeat);
}
