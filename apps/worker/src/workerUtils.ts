/** [PR-9, worker god-file split] Shared helpers used by index.ts AND by 2+ of
 *  the extracted pipeline modules (dailyAcquisition.ts, goalsAccumulator.ts,
 *  resolveYesterday.ts) — kept here instead of in index.ts
 *  so importing them never creates a circular import back into index.ts.
 *
 *  Four families:
 *   - WAT calendar helpers (watDateString/watYesterdayString/watMinutesSinceMidnight)
 *   - Heartbeat-file state (writeHeartbeat + the read-side helpers that share
 *     the same on-disk file) and the lake-freshness check built on top of it.
 *   - mergeBatchChunks: a pure BatchResult-merge helper used by the legacy
 *     goals chunk loops (goalsAccumulator.ts's runGoalsBatch). It lives here
 *     rather than in a pipeline file because goalsV3Pipeline.ts already imports
 *     finalizeGoalsSelection from goalsAccumulator.ts — putting the merge in
 *     either of those and importing it from the other would close a long
 *     import cycle back into the goals pipeline.
 *   - runPythonScript [PR-10]: the shared execFile(python, [script]) wrapper
 *     every worker Python-tool call site used to reimplement inline, with an
 *     opt-in DNS-aware retry for the two real scrape entry points.
 */

import { type ChildProcess, type ExecFileException, execFile } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import type { BatchResult } from "@oracle/engine";
import { isRetriableNetworkError, withRetry } from "@oracle/engine";
import { fixturesPartitionExists, killProcessTree, loadDailyFixtures } from "@oracle/runtime";
import { type AcquisitionStatus, dayProvenEmpty } from "./acquisitionStatus.js";
import { ROOT } from "./workerContext.js";

// ── WAT calendar date ────────────────────────────────────────────────────────
// The whole schedule (cron slots, "today's" lake/report/heartbeat freshness,
// "yesterday's" resolve target) is defined in WAT (UTC+1, no DST) terms. Every
// "what date is it" computation in this file MUST use this — NOT
// `new Date().toISOString().slice(0, 10)`, which is a UTC calendar date and
// silently disagrees with the WAT one for the first hour of each WAT day
// (00:00-00:59 WAT = still "yesterday" in UTC). That mismatch was the root
// cause of the 2026-07-02 incident: the back-online staleness checks
// (isLakeFreshForToday/isDailyBatchFreshForToday) compared UTC dates, so the
// moment the UTC day rolled over at 01:00 WAT, yesterday's still-fresh
// acquisition looked "stale for today" and fired the full scrape+analysis+
// goals pipeline hours early — then the real 09:30 WAT slot fired again on
// top of it. Fixed 2026-07-02; see watDateString/watYesterdayString.
const WAT_OFFSET_MS = 60 * 60 * 1000; // UTC+1, no DST (W. Central Africa Standard Time)
// IANA zone matching WAT (UTC+1, no DST) — passed explicitly to every
// cron.schedule() call in index.ts so the schedule no longer depends on the
// host's system clock (see the cron-daemon block's comment for the incident this fixes).
export const WAT_TZ = "Africa/Lagos";

export function watDateString(d: Date = new Date()): string {
  return new Date(d.getTime() + WAT_OFFSET_MS).toISOString().slice(0, 10);
}

export function watYesterdayString(d: Date = new Date()): string {
  return watDateString(new Date(d.getTime() - 86_400_000));
}

export function watMinutesSinceMidnight(d: Date = new Date()): number {
  const watDate = new Date(d.getTime() + WAT_OFFSET_MS);
  return watDate.getUTCHours() * 60 + watDate.getUTCMinutes();
}

/** [2026-09-13 — SINGLE-DELIVERY LAW] Picks-TEXT gate shared by every pick
 *  producer (oracle-bet-candidates batch summary, goals supplement). The ONE
 *  daily picks delivery is the HTML report document (rendered + sent by the
 *  fixture-report chain); the legacy Telegram TEXT pick summaries are OFF by
 *  default and restored only via ORACLE_ALLOW_PICKS_TEXT=on (debug/opt-in).
 *  Operational alerts (no-fixtures, markets-empty, delivery failure) never
 *  pass through this gate — they call sendTelegramText directly. */
export function allowPicksText(): boolean {
  return process.env.ORACLE_ALLOW_PICKS_TEXT === "on";
}

// ── Job logging + heartbeat ───────────────────────────────────────────────────
// Every cron job runs through logJob (index.ts) so a failure is always visible
// in the log, and successful batch/resolve runs stamp .tmp/worker_heartbeat.json
// (read by the web /health endpoint) so a silently-dead worker is detectable.

/** [2026-09-24 — test/production heartbeat-path leak fix] The production
 *  heartbeat path, overridable via `ORACLE_HEARTBEAT_FILE`. Root cause of the
 *  finding: the ledger-refresh path scopes its clock sidecar to `opts.tmpDir`
 *  (so a test run's real artifact lands in the test tmp dir) but the heartbeat
 *  write below targets the ROOT-anchored path derived from the DIST location —
 *  so the worker end-to-end suites (clvLedgerRefresh/f1CoverageClock) stamped
 *  `f1Coverage`/`clvLedger` into the LIVE `.tmp/worker_heartbeat.json` with
 *  fixture values while production read them as state. A test runner now points
 *  this env at its own tmp path; production leaves it unset.
 *
 *  Deliberately a module-level const so every existing call site keeps using
 *  one resolved path (no call-site churn). */
export const HEARTBEAT_FILE =
  process.env.ORACLE_HEARTBEAT_FILE?.trim() || join(ROOT, ".tmp", "worker_heartbeat.json");

/** Max heartbeat event keys retained (F-14: the file grew unbounded — 35KB). */
export const HEARTBEAT_MAX_KEYS = 60;

export function writeHeartbeat(event: string, detail: Record<string, unknown> = {}): void {
  try {
    let current: Record<string, unknown> = {};
    try {
      current = JSON.parse(readFileSync(HEARTBEAT_FILE, "utf8")) as Record<string, unknown>;
    } catch {
      /* first write or corrupt file — start fresh */
    }
    current[event] = { at: new Date().toISOString(), ...detail };
    mkdirSync(dirname(HEARTBEAT_FILE), { recursive: true });
    // [v2-P5 F-14] Bound the file: keep the 60 most recent by `.at`.
    const keys = Object.keys(current);
    if (keys.length > HEARTBEAT_MAX_KEYS) {
      const stamp = (k: string): string =>
        ((current[k] as { at?: unknown } | null)?.at as string) ?? "";
      keys
        .sort((a, b) => (stamp(a) < stamp(b) ? -1 : stamp(a) > stamp(b) ? 1 : 0))
        .slice(0, keys.length - HEARTBEAT_MAX_KEYS)
        .forEach((k) => {
          delete current[k];
        });
    }
    writeFileSync(HEARTBEAT_FILE, JSON.stringify(current, null, 2), "utf8");
  } catch (err) {
    process.stderr.write(`[worker] heartbeat write failed: ${String(err)}\n`);
  }
}

function readLastAcquire(): { at?: string; date?: string } | undefined {
  try {
    const current = JSON.parse(readFileSync(HEARTBEAT_FILE, "utf8")) as Record<
      string,
      { at?: string; date?: string } | undefined
    >;
    return current.lastAcquire;
  } catch {
    return undefined;
  }
}

/** [Phase 5, scrape-triggered batch] Exported so unifiedBatch.ts's
 *  freshness check and index.ts's own back-online outer gate share ONE
 *  heartbeat-read implementation instead of three independently-maintained
 *  copies of the same try/JSON.parse/catch shape (maintainability review
 *  finding, 2026-07-21) — mirrors readLastAcquire above exactly, just keyed
 *  on the `lastBatch` heartbeat event instead of `lastAcquire`. */
export function readLastBatch(): { at?: string } | undefined {
  try {
    const current = JSON.parse(readFileSync(HEARTBEAT_FILE, "utf8")) as Record<
      string,
      { at?: string } | undefined
    >;
    return current.lastBatch;
  } catch {
    return undefined;
  }
}

/** [2026-11-11] One heartbeat event by key, for the guards that need to know
 *  whether a one-time notice already went out for this date. Total: a missing or
 *  corrupt file reads as "no event". */
export function readHeartbeatEntry<T extends Record<string, unknown> = Record<string, unknown>>(
  event: string
): (T & { at?: string }) | undefined {
  try {
    const current = JSON.parse(readFileSync(HEARTBEAT_FILE, "utf8")) as Record<string, unknown>;
    const entry = current[event];
    return entry && typeof entry === "object" ? (entry as T & { at?: string }) : undefined;
  } catch {
    return undefined;
  }
}

// Fixture-report follow-up state: when sendDailyFixtureReport() blocks — either
// on no fixtures at all, or on marketsEmpty — it stamps fixtureReportPlaceholder
// (with a `reason` so the two distinct blocked states don't suppress each
// other's one-time Telegram notice on the same day) so the hourly heartbeat
// tick (checkHeartbeatFreshness, index.ts) knows to retry until the enriched
// spreadsheet ships (stamped as fixtureReportDelivered) — see
// dailyAcquisition.ts's sendDailyFixtureReport for both send sites.
export function readFixtureReportState(): {
  placeholderDate?: string;
  placeholderReason?: string;
  deliveredDate?: string;
  /** [2026-10-03] Last attempt date (any exit path stamps fixtureReportAttempt
   *  on entry) — lets the watchdog distinguish "tried and blocked" from
   *  "never ran at all" (2026-10-03: no attempt all day, invisible). */
  attemptDate?: string;
  /** [2026-10-14 ledger/heartbeat reconciliation] The delivered stamp's own
   *  timestamp + counts, so the reconciler can tell "a delivery landed after
   *  this stamp" (afternoon re-send of a regenerated board) from "the stamp
   *  already covers the latest delivery". Additive — existing readers ignore
   *  what they do not use. */
  deliveredAt?: string;
  deliveredPicks?: number;
  deliveredViable?: number;
} {
  try {
    const current = JSON.parse(readFileSync(HEARTBEAT_FILE, "utf8")) as Record<
      string,
      { at?: string; date?: string; reason?: string; picks?: unknown; viable?: unknown } | undefined
    >;
    const delivered = current.fixtureReportDelivered;
    return {
      placeholderDate: current.fixtureReportPlaceholder?.date,
      placeholderReason: current.fixtureReportPlaceholder?.reason,
      deliveredDate: delivered?.date,
      attemptDate: current.fixtureReportAttempt?.date,
      deliveredAt: delivered?.at,
      deliveredPicks: typeof delivered?.picks === "number" ? delivered.picks : undefined,
      deliveredViable: typeof delivered?.viable === "number" ? delivered.viable : undefined,
    };
  } catch {
    return {};
  }
}

// Lake-staleness back-online trigger: unlike the plain staleness alert
// (checkHeartbeatFreshness, index.ts), this gates whether runDailyBatch
// (dailyBatch.ts) needs to re-run acquisition itself.
const LAKE_STALE_MS = 20 * 60 * 60 * 1000; // ~20h — same-day acquisition is always fresher than this

/** True when TODAY's (WAT) fixtures partition exists in the lake and, when the
 *  heartbeat also carries a `lastAcquire` stamp for today, that stamp is inside
 *  LAKE_STALE_MS. Gates both runDailyBatch's gap-fill scrape (dailyBatch.ts)
 *  and the back-online trigger in checkHeartbeatFreshness (index.ts).
 *
 *  [2026-09-24 incident — ARTIFACT-FIRST freshness] The old form REQUIRED a
 *  `lastAcquire` heartbeat key and returned false when it was absent, so the
 *  entire catch-up chain silently hinged on a mutable JSON key plus the two
 *  ticks that evaluate it (the 09:30 WAT cron and the hourly heartbeat tick).
 *  Live evidence that day: the heartbeat carried NO `lastAcquire` key at all,
 *  `dt=2026-09-24` never existed under .tmp/oracle-daily/fixtures (the newest
 *  partition was dt=2026-09-23), the 09:30 acquire cron never fired, the 09:00Z
 *  hourly tick never fired, and the day ended with a "no SportyBet fixtures"
 *  notice instead of a card.
 *
 *  The acquire's own on-disk output is now the source of truth: no partition
 *  for today ⇒ NOT fresh, whatever the heartbeat does or does not say. A
 *  present partition plus a today-dated stamp is authoritative; a present
 *  partition with no stamp is still trusted, because that partition can only
 *  have been written by an acquisition that actually ran for today (the same
 *  date-keyed partition is what the whole downstream pipeline reads).
 *
 *  `deps` exists so tests inject the probe + clock instead of touching the real
 *  lake — production callers pass nothing and are unchanged. */
export function isLakeFreshForToday(
  deps: { partitionExists?: (dt: string) => boolean; now?: Date } = {}
): boolean {
  const now = deps.now ?? new Date();
  const today = watDateString(now);
  const partitionExists = deps.partitionExists ?? fixturesPartitionExists;
  // Artifact truth FIRST — a missing/stale/lost heartbeat key can no longer
  // veto recovery.
  if (!partitionExists(today)) return false;
  const lastAcquire = readLastAcquire();
  if (lastAcquire?.date === today && lastAcquire.at) {
    // Recency guard: a stamp older than the window means the partition on disk
    // is leftovers, not today's completed morning acquisition.
    return now.getTime() - new Date(lastAcquire.at).getTime() < LAKE_STALE_MS;
  }
  return true;
}

/** [2026-09-29 incident — EMPTY partition] The morning acquire scraped zero
 *  events (every source 0, including a pages=0 SportyBet listing — a transient
 *  upstream blip, proven by a 120-event listing minutes later) yet still wrote
 *  today's partition (schema-only 1.5KB parquet) and an empty sidecar. The
 *  existence gate above passed all day: no card, no re-fire, no Telegram.
 *
 *  Population truth: today's partition must contain ≥1 fixture. Null/unreadable
 *  ⇒ false (fail-closed toward re-scrape, which is bounded by the 6h repeat
 *  cap at the call site). `deps` injects the loader + clock for tests.
 *
 *  Callers: the daily-coverage watchdog ONLY. isLakeFreshForToday is left
 *  untouched — gap-fill/back-online semantics depend on its existence form. */
export async function isLakePopulatedForToday(
  deps: { loadFixtures?: (dt: string) => Promise<{ events: unknown[] } | null>; now?: Date } = {}
): Promise<boolean> {
  const now = deps.now ?? new Date();
  const today = watDateString(now);
  const load = deps.loadFixtures ?? loadDailyFixtures;
  try {
    const idx = await load(today);
    return (idx?.events.length ?? 0) > 0;
  } catch {
    return false;
  }
}

/** [2026-11-03 zero-fixture outage] Does today still need a scrape it can
 *  trust? The acquisition gates used to ask only `isLakeFreshForToday()`, i.e.
 *  "does the partition exist". On 2026-11-03 the 06:12 WAT run wrote an EMPTY
 *  dt=2026-11-03 partition while every source was unreachable (DNS down,
 *  ERR_INTERNET_DISCONNECTED, 0 listing pages walked), so existence reported
 *  "fresh" for the rest of the day and the back-online trigger — the one path
 *  built for exactly this — never fired when connectivity returned at 06:52.
 *  The hourly follow-up and the 09:00 heartbeat agreed with it (`no-fixtures`,
 *  then "night run confirmed"), and no card shipped until a manual one-shot.
 *
 *  So the gate asks the question it actually means: "is there a card we could
 *  analyse?". An empty partition is only settled when the scrape itself says
 *  the day is genuinely empty (`"empty"`: it walked listing pages and SportyBet
 *  reported zero fixtures) — that keeps a real empty day quiet, as documented.
 *  A transport failure (`"unreachable"`) stays recoverable, and `"unknown"`
 *  (no sidecar, or a producer too old to stamp the verdict) errs toward
 *  recovery, which matches the pre-2026-09-29 handling of a missing artifact.
 *
 *  Pure so the three recovery nets (back-online, gate re-arm, watchdog re-fire)
 *  share one tested decision instead of three copies of a condition. */
export function shouldRecoverLake(
  lakeFresh: boolean,
  lakePopulated: boolean,
  acquisitionStatus: AcquisitionStatus
): boolean {
  if (!lakeFresh) return true;
  if (lakePopulated) return false;
  return !dayProvenEmpty(acquisitionStatus);
}

// ── Memory telemetry ─────────────────────────────────────────────────────────
// Instrumentation-only, added while diagnosing the 2026-07-05 worker OOM
// (crashed at ~509-517MB, before the Servy heap-ceiling fix was corrected from
// a stale 512MB to the intended 2048MB — see oracle_machine_crash_2026_07_05
// memory). The real daily fixture pool is O(100-250), not the ~18.5k first
// assumed, so rather than redesign loadSportyBetIndex/gating against an
// unconfirmed problem, this logs real before/after numbers per job phase so a
// future OOM (or steady hour-over-hour growth) can be pinned to a specific
// phase instead of guessed at.
export function logMemoryUsage(label: string): void {
  const mem = process.memoryUsage();
  const mb = (n: number) => Math.round(n / 1024 / 1024);
  process.stdout.write(
    `[mem] ${label} heapUsedMB=${mb(mem.heapUsed)} rssMB=${mb(mem.rss)} externalMB=${mb(mem.external)}\n`
  );
}

// ── Batch chunk merge ────────────────────────────────────────────────────────

/** Merge multiple BatchResult chunks (from the priority-ordered chunk loop) into a
 *  single BatchResult so downstream summarizeBatch / selectGoalsAccumulator callers
 *  see one unified result, identical to what a single runAnalysis call would return. */
export function mergeBatchChunks(chunks: BatchResult[]): BatchResult {
  if (!chunks.length) throw new Error("mergeBatchChunks: no chunks to merge");
  const first = chunks[0]!;
  return {
    runId: first.runId,
    calibrationSnapshotId: first.calibrationSnapshotId,
    date: first.date,
    rankingMode: first.rankingMode,
    ...(first.dryRun != null ? { dryRun: first.dryRun } : {}),
    jobs: chunks.flatMap((c) => c.jobs),
    completedCount: chunks.reduce((s, c) => s + c.completedCount, 0),
    errorCount: chunks.reduce((s, c) => s + c.errorCount, 0),
    actionableCount: chunks.reduce((s, c) => s + c.actionableCount, 0),
    totalRecommendedStakePct: chunks.reduce((s, c) => s + c.totalRecommendedStakePct, 0),
    cost: {
      estimatedUsd: chunks.reduce((s, c) => s + c.cost.estimatedUsd, 0),
      ceilingUsd: first.cost.ceilingUsd,
      halted: chunks.some((c) => c.cost.halted),
    },
    errors: chunks.flatMap((c) => c.errors),
  };
}

// ── Python tool runner ───────────────────────────────────────────────────────
// [PR-10] Consolidates the execFile(python, [script, ...args]) promise-wrapper
// shape that dailyAcquisition.ts (5x), dailyBatch.ts (1x), and
// goalsAccumulator.ts (1x) each reimplemented independently before this PR.

export interface PythonRunResult {
  err: ExecFileException | null;
  stdout: string;
  stderr: string;
}

// A spawned Python process's network failures speak a different vocabulary
// than Node's — requests/Playwright raise "getaddrinfo failed"/"Name or
// service not known"/"ERR_NAME_NOT_RESOLVED", landed in stderr, not in
// execFile's err.message (which is just "Command failed: ..."). Check both
// isRetriableNetworkError (Node-side, e.g. a bad PYTHON_BIN path) and this
// stderr pattern (Python-side) so a transient DNS/connection blip is caught
// whichever side reports it — the same failure class already observed for
// Telegram AND scrapers (oracle_dns_and_llm_session_limit_investigation).
function isRetriableScrapeFailure(err: ExecFileException | null, stderr: string): boolean {
  if (!err) return false;
  if (isRetriableNetworkError(err)) return true;
  return /getaddrinfo failed|name or service not known|err_name_not_resolved|failed to establish a new connection|max retries exceeded|connection aborted|err_connection/i.test(
    stderr
  );
}

// [2026-07-16, silent-failure-logging fix] execFile has no timeout by
// default (0 = unbounded). Confirmed via production logs: a weekly
// kaggle-refresh step (squad-availability) logged its own internal ERROR and
// then never produced a completion line — the sequential await chain in
// runWeeklyKaggleRefresh just stalled silently on that one hung subprocess,
// stranding every step after it with zero visible failure signal for weeks.
// 15 minutes is comfortably above every observed real workload (today's full
// acquireDaily scrape+enrichment was ~6min) while still bounding a hang far
// below the outer ACQUIRE_CHAIN_TIMEOUT_MS (20min, dailyAcquisition.ts) umbrella that
// already tolerates a slow-but-alive inner job.
const DEFAULT_PYTHON_TIMEOUT_MS = 15 * 60 * 1000;

/** Runs `python script args...` via execFile, resolving with `{ err, stdout,
 *  stderr }` — never rejects, matching every existing call site's own
 *  best-effort logging/degrade behavior (a failed tool run must never abort
 *  the caller's job). Pass retryOnNetworkError for the two real
 *  network-scrape entry points (acquireDaily, scrapeFixtures) to retry a
 *  transient DNS/connection failure (with backoff) before giving up — not
 *  worth it for the lower-stakes best-effort tools (kaggle refresh, lineups,
 *  closing-odds, fotmob-xg), which already degrade gracefully on any single
 *  failure. Every call is bounded by timeoutMs (default
 *  DEFAULT_PYTHON_TIMEOUT_MS) — on expiry the whole process tree is killed
 *  (killProcessTree, not a bare child.kill(), for the same Windows
 *  orphaned-subprocess reason documented on that helper) and a synthesized
 *  timeout error is resolved, so a hung script always surfaces as a logged
 *  failure instead of stalling its caller forever. */
export interface PythonRunOptions {
  cwd: string;
  retryOnNetworkError?: boolean;
  timeoutMs?: number;
  /** [2026-10-22 audit R6] Live line forwarding. Without this a scrape is
   *  invisible for its whole run: execFile only hands back the piped output at
   *  completion, so a 20-minute silence and a 20-minute hang look identical in
   *  the log — the exact defect A7 describes. A caller that passes these sees
   *  every stage line as it is printed, and the buffered result is unchanged. */
  onStdout?: (chunk: string) => void;
  onStderr?: (chunk: string) => void;
}

export function runPythonScript(
  python: string,
  script: string,
  args: string[],
  opts: PythonRunOptions
): Promise<PythonRunResult> {
  const timeoutMs = opts.timeoutMs ?? DEFAULT_PYTHON_TIMEOUT_MS;
  const attempt = (): Promise<PythonRunResult> =>
    new Promise((resolve) => {
      // `timer` is created BEFORE execFile is called (not after, as a naive
      // reading might suggest) so `clearTimeout(timer)` in the callback below
      // always operates on a real, already-scheduled timer — never on a
      // not-yet-assigned variable. Real execFile always invokes its callback
      // asynchronously (never synchronously), but relying on that guarantee
      // isn't necessary here and a same-tick callback (as this project's own
      // execFile mocks use in tests) would otherwise leave the timer orphaned
      // to fire later against a `child` that may not exist. `child` uses
      // optional chaining below for the same reason.
      let child: ChildProcess | undefined;
      const timer = setTimeout(() => {
        if (child?.pid != null) killProcessTree(child.pid);
        // Deliberately does NOT match isRetriableScrapeFailure's DNS-shaped
        // patterns or isRetriableNetworkError below — a hang that just ate
        // timeoutMs is expensive to retry and likely to hang again for the
        // same reason, unlike a fast-failing DNS blip. retryOnNetworkError
        // callers get exactly one attempt on a timeout, not withRetry's
        // backoff-and-retry treatment.
        resolve({
          err: Object.assign(new Error(`${script} timed out after ${timeoutMs}ms`), {
            killed: true,
          }) as ExecFileException,
          stdout: "",
          stderr: "",
        });
      }, timeoutMs);
      child = execFile(python, [script, ...args], { cwd: opts.cwd }, (err, stdout, stderr) => {
        clearTimeout(timer);
        resolve({ err, stdout, stderr });
      });
      // [R6] Forward output as it arrives. `execFile`'s callback only fires at
      // exit, so attaching to the streams is the only way a caller can see the
      // scrape's own `[acquire_daily]` lines while it runs.
      if (opts.onStdout)
        child.stdout?.on("data", (d: Buffer | string) => opts.onStdout?.(String(d)));
      if (opts.onStderr)
        child.stderr?.on("data", (d: Buffer | string) => opts.onStderr?.(String(d)));
    });
  if (!opts.retryOnNetworkError) return attempt();
  let last: PythonRunResult = { err: null, stdout: "", stderr: "" };
  return withRetry(
    async () => {
      last = await attempt();
      if (isRetriableScrapeFailure(last.err, last.stderr)) throw last.err;
      return last;
    },
    2,
    (n) => 5_000 * 2 ** n,
    () => true // the wrapped fn above only throws when isRetriableScrapeFailure already said yes
  ).catch(() => last); // retries exhausted — resolve with the last real attempt, never reject
}
