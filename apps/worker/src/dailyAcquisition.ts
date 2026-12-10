/** [PR-9, worker god-file split] The 09:30 WAT acquisition family, extracted
 *  from index.ts's "thin cron shell": scrape -> Parquet lake write -> news
 *  enrichment -> fixture report (acquireDailyJob/sendDailyFixtureReport),
 *  plus the off-peak FotMob refresh (02:00 WAT) and the T-30m closing-odds
 *  sweep (every 5 min) that both piggyback on the same SportyBet sidecar
 *  this family produces, and the weekly Kaggle dataset refresh. index.ts
 *  wires these into cron.schedule(...) and the --run-* one-shot flags. */

import { createHash } from "node:crypto";
import {
  closeSync,
  existsSync,
  fstatSync,
  openSync,
  readFileSync,
  readSync,
  statSync,
  writeFileSync,
} from "node:fs";
import { join } from "node:path";
import { gzipSync } from "node:zlib";
import type { ClosingOddsSnapshot } from "@oracle/engine";
import {
  ledgerPath,
  readLedger,
  redeliveryReasonOk,
  sendTelegramDocument,
  sendTelegramText,
} from "@oracle/notify";
import {
  adaptShippedRows,
  type BetCandidate,
  buildTopBankers,
  ENGINE_PYTHON_TIMEOUT_CEILING_MS,
  fetchSharpFairPrice,
  findSportyBetEventId,
  formatShippedBankers,
  formatTopBankers,
  generateAndWriteFixtureWorkbook,
  LEAGUE_TO_SPORT,
  loadShippedSlate,
  loadSportyBetIndex,
  runDisplaySlate,
  runTop39Pipeline,
  SHARP_ODDS_STORAGE_KEY,
  type SharpOddsRecord,
  SPORTYBET_SIDECAR_PATH,
  sharpOddsRecordId,
  summarizeTopPicks,
} from "@oracle/runtime";
import { MemoryAdapter, STORAGE_KEYS } from "@oracle/storage";
import { awaitAcquireOrTimeout, trackAcquireJob } from "./acquireChain.js";
// [2026-11-03 zero-fixture outage] The verdict's vocabulary lives in a leaf
// module (acquisitionStatus.ts) because the daily heartbeat interprets it too
// and must stay dependency-free.
import type { AcquisitionStatus } from "./acquisitionStatus.js";
import { alertAnalystOutage, alertEngineFallback } from "./analystAlert.js";
import { NETWORK_OUTAGE_PLAIN, readBookingCodeCensus, withBookingCodes } from "./captionCodes.js";
import {
  minutesToKickoff,
  type SharpSweepCandidate,
  type SweepCandidate,
  selectDueFixtures,
  selectDueSharpFixtures,
} from "./closingOddsSweep.js";
import { buildFixtureFeeds } from "./fixtureFeed.js";
import { persistGapManifestFromBoard } from "./gapManifest.js";
import {
  type LoopDeps,
  runLearningHealthCheck,
  runLearningLoop,
  runMethodClosingCapture,
  runStatsClvStep,
} from "./learningLoop.js";
import {
  refreshClvLedgerFromArtifacts,
  refreshClvLedgerIfBoardChanged,
} from "./oracleBetCandidates.js";
import { acquireRunLock, releaseRunLock } from "./runLock.js";
import { deliverStoryBoard } from "./storyBoard.js";
import { alertTelegramCredentialFailure } from "./telegramCredentialAlert.js";
import {
  config,
  env,
  MARKET_CATALOG_OVERLAY_PATH,
  PYTHON_BIN,
  ROOT,
  STORE_PATH,
} from "./workerContext.js";
import {
  isLakeFreshForToday,
  readFixtureReportState,
  readHeartbeatEntry,
  readLastBatch,
  runPythonScript,
  watDateString,
  watYesterdayString,
  writeHeartbeat,
} from "./workerUtils.js";

export type { AcquisitionStatus } from "./acquisitionStatus.js";

import { formatXgCoverageNote } from "./xgCoverageNote.js";

/** Telegram's sendDocument caption limit is 1024 characters. The HTML report
 *  caption concatenates the xG note + data-health line + slate profile + Top-39
 *  summary + Top-5 Bankers — which can exceed the limit (observed 2026-08-05:
 *  "Bad Request: message caption is too long"). Truncate to the hard limit,
 *  cutting at a newline boundary when possible so the visible text stays clean. */
const TELEGRAM_CAPTION_LIMIT = 1024;
const CAPTION_TRUNCATED_TAIL = "\n… (caption truncated)";
/** Lines the preserved-board body fit must never drop: the booking-code slip
 *  lines (anchored on the same emoji prefixes captionCodes.ts keys on) and the
 *  "attachment zipped" instruction. */
const PROTECTED_BODY_LINE_RE = /^(🎟|⚽|🛡|🎯|🧩|\[attachment zipped)/u;

/** Cut `text` to at most `max` UTF-16 units without splitting a surrogate pair
 *  (an emoji cut in half is an invalid character), preferring a newline boundary
 *  so the visible text stays clean. */
function cutCleanly(text: string, max: number): string {
  if (text.length <= max) return text;
  let cut = text.slice(0, Math.max(0, max));
  const last = cut.charCodeAt(cut.length - 1);
  if (last >= 0xd800 && last <= 0xdbff) cut = cut.slice(0, -1);
  const lastNewline = cut.lastIndexOf("\n");
  return lastNewline > max * 0.7 ? cut.slice(0, lastNewline) : cut;
}

/** The result is ALWAYS within TELEGRAM_CAPTION_LIMIT (the old version appended
 *  its marker after cutting at the limit, so it could exceed it).
 *
 *  `keepHead` (the preserved-board note) is never truncated: only the body after
 *  it is shortened. Body lines that are not booking-code lines are dropped from
 *  the bottom up first, so the codes the owner acts on survive; a clean hard cut
 *  is the last resort. */
export function truncateCaption(caption: string, keepHead = ""): string {
  if (caption.length <= TELEGRAM_CAPTION_LIMIT) return caption;
  if (keepHead && caption.startsWith(keepHead)) {
    const budget = TELEGRAM_CAPTION_LIMIT - keepHead.length - CAPTION_TRUNCATED_TAIL.length;
    // lines[0] is the empty remainder of the head's own line (or the blank
    // separator); it always stays.
    const lines = caption.slice(keepHead.length).split("\n");
    for (let i = lines.length - 1; i > 0 && lines.join("\n").length > budget; i--) {
      if (!PROTECTED_BODY_LINE_RE.test(lines[i] as string)) lines.splice(i, 1);
    }
    return `${keepHead}${cutCleanly(lines.join("\n"), budget)}${CAPTION_TRUNCATED_TAIL}`;
  }
  const body = cutCleanly(caption, TELEGRAM_CAPTION_LIMIT - CAPTION_TRUNCATED_TAIL.length);
  return `${body}${CAPTION_TRUNCATED_TAIL}`;
}

/** The preserved-board note is the first paragraph of the pipeline caption
 *  (`preservedBoardCaption` = `${note}\n\n${priorCaption}`). */
export function preservedCaptionHead(caption: string): string {
  const i = caption.indexOf("\n\n");
  return i > 0 ? caption.slice(0, i) : caption;
}

/** PR-26: the acquisition-artifact freshness/yield line (tools/lib/
 *  artifact_health.py) — surfaces exactly the failure class that made the
 *  FotMob-tier-yields-0 and 6-week-stale-availability-CSV incidents this
 *  audit train fixed invisible in the first place: the acquisition code ran,
 *  exited 0, and nothing downstream noticed the output was empty or old.
 *  Pure local file reads on the Python side (no network calls), so this is
 *  fast and safe to call inline; best-effort like every other Python
 *  subprocess call in this file — a failure here must never block the
 *  fixture report it's annotating. */
export async function getDataHealthLine(): Promise<string | null> {
  const { err, stdout, stderr } = await runPythonScript(
    PYTHON_BIN,
    join(ROOT, "tools", "acquire_daily.py"),
    ["--health"],
    { cwd: ROOT }
  );
  // Forward stderr unconditionally, same as every other Python-subprocess
  // call site in this file — a warning printed on an otherwise-successful
  // --health run (e.g. an unreadable artifact) must still surface somewhere.
  if (stderr) process.stderr.write(stderr);
  if (err) {
    process.stderr.write(`[fixture-report] data-health check failed: ${err.message}\n`);
    return null;
  }
  const line = stdout.trim();
  return line.length > 0 ? line : null;
}

// ── Daily acquisition (Parquet lake) ─────────────────────────────────────────
// tools/acquire_daily.py wraps the same SportyBet/Gismo scrape as
// scrapeFixtures() in goalsAccumulator.ts, additionally writing the
// date-partitioned Parquet lake (.tmp/oracle-daily/) that
// packages/runtime/src/dailyStore.ts reads — the latency seam: a fresh lake
// lets fetchTodaysFixtures skip the live odds chain. It still writes the
// legacy JSON sidecar, so deleting the lake degrades back to today's exact
// existing behavior.

// Shared in-flight guard: acquireDailyJob (06:00 WAT chain + back-online
// trigger) and the chain preamble's gap-fill call both invoke acquireDaily()
// independently, gated by the same isLakeFreshForToday() check — if the chain is
// still in progress (or just failed) when the hourly triggers fire, they'd
// otherwise spawn a second acquire_daily.py concurrently, the exact
// concurrent-write corruption mode (sportybet_today.json / Parquet
// partitions) this lake was built to avoid. A second caller awaits the
// in-flight run's result instead of starting its own.
let _acquireDailyInFlight: Promise<number> | null = null;

/** [2026-10-03] Kill timer for acquire_daily.py / scrape_fixtures.py. MUST stay
 *  above scrape_fixtures.py's ENRICH_BUDGET_SEC default (1200s) plus listing
 *  and lake-write time, so the scraper's own graceful budget stop fires first.
 *  It was 25 min under a 30-min budget — the kill always won ("timed out after
 *  1500000ms", acquired:0, no lake write). Pinned by timeoutLadder.test.ts.
 *  [2026-10-22 audit R6] 40 -> 30 min. R6 asked for 25; the audit's own §5b
 *  measurement says the full card (116 events) takes ~25 min on its own, so 25
 *  would have killed healthy runs. 30 keeps the ladder's 10-min headroom over
 *  the scraper's 20-min budget and still bounds the hang the audit saw. */
export const ACQUIRE_PY_TIMEOUT_MS = 30 * 60 * 1000; // 30 min

/** [2026-10-22 audit R6] The card-size precondition: a board built from a
 *  handful of events is not a small board, it is a broken scrape (A1: 16 events
 *  against 132 on the card). The gate warns and refuses to analyse; the owner
 *  override exists for a genuinely thin day (international break). */
export const MIN_CARD_EVENTS = 100;

export function cardSizeVerdict(
  events: number,
  override = false
): { ok: boolean; message: string } {
  if (events >= MIN_CARD_EVENTS || override) {
    return { ok: true, message: `card ${events} events (gate: ${MIN_CARD_EVENTS})` };
  }
  return {
    ok: false,
    message:
      `card ${events} events is below the ${MIN_CARD_EVENTS}-event gate — the scrape is ` +
      `partial, not the card. Analysis skipped. Override: ORACLE_ALLOW_SMALL_CARD=1`,
  };
}

/** [2026-10-03 A3] Kill timer for the `--enrich-missing` top-up.
 *  [2026-10-12] 15 → 60 min: the top-up is unbounded by default
 *  (ORACLE_TOPUP_BUDGET_SEC=0 runs to completion), so this kill is the
 *  backstop, not the top-up's own graceful stop. 60 min covers the worst
 *  observed tail (626 missing ≈ 36 min at 0.29 fix/s) with headroom; the
 *  top-up's incremental checkpoints keep partial progress on a kill.
 *  Pinned by timeoutLadder.test.ts. */
export const TOPUP_ENRICH_TIMEOUT_MS = 60 * 60 * 1000; // 60 min

/** Below this enrich coverage the main pass's budget evidently stopped early. */
export const ENRICH_TOPUP_BELOW_PCT = 95;

/** The sidecar's `coverage.enrichedPct` (null when absent/unreadable).
 *  [2026-10-03 review F8] Tail-read only: write_sportybet_sidecar emits
 *  date, scraped_at, events, coverage in that order, so the small coverage block
 *  is at the END of a 33MB+ file - no full JSON.parse for one number. */
export function readSidecarEnrichedPct(path: string = SPORTYBET_SIDECAR_PATH): number | null {
  try {
    const fd = openSync(path, "r");
    try {
      const size = fstatSync(fd).size;
      const len = Math.min(size, 64 * 1024);
      const buf = Buffer.alloc(len);
      const read = readSync(fd, buf, 0, len, size - len);
      const tail = buf.toString("utf8", 0, read);
      const at = tail.lastIndexOf('"coverage"');
      if (at < 0) return null;
      const m = /"enrichedPct"\s*:\s*(-?\d+(?:\.\d+)?)/.exec(tail.slice(at));
      return m ? Number(m[1]) : null;
    } finally {
      closeSync(fd);
    }
  } catch {
    return null; // unknown -> caller does not spawn the top-up
  }
}

/** [2026-11-03 zero-fixture outage] The scrape's own verdict on today's
 *  acquisition, read from the sidecar's additive `coverage` block.
 *
 *  Why this exists: `coverage.eventsForDate === 0` is ambiguous. On 2026-11-03
 *  06:12 WAT every source was unreachable (DNS + ERR_INTERNET_DISCONNECTED), the
 *  browserless sweep walked 0 listing pages, and the sidecar was written as a
 *  plain zero-fixture card. `sendDailyFixtureReport` read that as a genuinely
 *  empty day, stamped the *legitimate* `no-fixtures` placeholder, told the owner
 *  "no SportyBet fixtures found", and every recovery net (hourly follow-up,
 *  09:00 heartbeat, back-online acquire) treated the day as settled. The same
 *  scrape four hours later returned 172 events / pages=4 / apiTotalNum=181.
 *
 *  Values:
 *   - `"ok"`          — fixtures in hand.
 *   - `"empty"`       — reached SportyBet, it reported zero fixtures for the
 *                        date. A real empty day; `no-fixtures` is honest.
 *   - `"unreachable"` — retryable: no listing page was fetched at all, or the
 *                        API reported fixtures that never reached the card.
 *                        Nothing downstream may call this day empty.
 *   - `"unknown"`     — absent/stale sidecar or an older producer that does not
 *                        stamp the key. Callers keep the pre-fix behaviour, so
 *                        this change cannot regress a profile that lacks it.
 *
 *  Tail-read only, same technique (and for the same 33MB reason) as
 *  readSidecarEnrichedPct: `write_sportybet_sidecar` emits
 *  date, scraped_at, events, coverage in that order, so `date` is in the head
 *  and `coverage` in the tail — never a full JSON.parse for two short strings. */
export function readAcquisitionStatus(
  path: string = SPORTYBET_SIDECAR_PATH,
  today: string = watDateString()
): AcquisitionStatus {
  try {
    const fd = openSync(path, "r");
    try {
      const size = fstatSync(fd).size;
      // Head: which date does this sidecar describe? A stale sidecar must never
      // speak for today (the same date-arbiter rule the lake partition uses).
      const headLen = Math.min(size, 512);
      const headBuf = Buffer.alloc(headLen);
      const headRead = readSync(fd, headBuf, 0, headLen, 0);
      const head = headBuf.toString("utf8", 0, headRead);
      const dateMatch = /"date"\s*:\s*"(\d{4}-\d{2}-\d{2})"/.exec(head);
      if (!dateMatch || dateMatch[1] !== today) return "unknown";
      // Tail: the coverage block.
      const len = Math.min(size, 64 * 1024);
      const buf = Buffer.alloc(len);
      const read = readSync(fd, buf, 0, len, size - len);
      const tail = buf.toString("utf8", 0, read);
      const at = tail.lastIndexOf('"coverage"');
      if (at < 0) return "unknown";
      const m = /"acquisitionStatus"\s*:\s*"(ok|empty|unreachable)"/.exec(tail.slice(at));
      return (m?.[1] as AcquisitionStatus | undefined) ?? "unknown";
    } finally {
      closeSync(fd);
    }
  } catch {
    return "unknown"; // no sidecar / unreadable -> legacy behaviour
  }
}

/** [2026-10-03 A3] One top-up pass over fixtures the main scrape shipped with
 *  odds/stats None (522/683 on 2026-10-03). Fail-open: any failure is logged and
 *  swallowed - the daily must never wait on, or die from, the top-up. */
export async function runEnrichTopUp(knownPct?: number | null): Promise<void> {
  try {
    const pct = knownPct === undefined ? readSidecarEnrichedPct() : knownPct;
    if (pct === null || pct >= ENRICH_TOPUP_BELOW_PCT) return;
    process.stdout.write(
      `[enrich-topup] coverage ${pct}% < ${ENRICH_TOPUP_BELOW_PCT}% - running --enrich-missing\n`
    );
    const { err, stdout, stderr } = await runPythonScript(
      PYTHON_BIN,
      join(ROOT, "tools", "scrape_fixtures.py"),
      ["--enrich-missing"],
      { cwd: ROOT, timeoutMs: TOPUP_ENRICH_TIMEOUT_MS }
    );
    if (stdout) process.stdout.write(stdout);
    if (stderr) process.stderr.write(stderr);
    if (err) process.stderr.write(`enrich top-up error: ${err.message}\n`);
  } catch (e) {
    process.stderr.write(
      `enrich top-up failed (ignored): ${e instanceof Error ? e.message : String(e)}\n`
    );
  }
}

// Exported: the chain preamble's gap-fill scrape shares this exact
// in-flight guard with acquireDailyJob below — see the comment above.
export function acquireDaily(): Promise<number> {
  if (_acquireDailyInFlight) return _acquireDailyInFlight;
  const python = PYTHON_BIN;
  const script = join(ROOT, "tools", "acquire_daily.py");
  // [2026-07-16, silent-failure-logging fix] Explicit longer timeoutMs — this
  // is one of the two "real network-scrape entry points" runPythonScript's
  // own docstring calls out as different from the lower-stakes best-effort
  // tools the new 15-minute DEFAULT_PYTHON_TIMEOUT_MS was calibrated against
  // (today's real run: ~9min end-to-end). 25 minutes stays comfortably above
  // the outer ACQUIRE_CHAIN_TIMEOUT_MS (20min, exported below) that callers already
  // use to stop *waiting* on this job without killing it — so a legitimately
  // slow-but-alive scrape on a bad day still gets to finish rather than being
  // killed just because it's slower than the tools this default was tuned for.
  const run = runPythonScript(python, script, [], {
    cwd: ROOT,
    retryOnNetworkError: true,
    timeoutMs: ACQUIRE_PY_TIMEOUT_MS,
    // [R6] Stream the scrape's own stage lines. Without this the log is silent
    // until exit, which is how a 16-event card shipped with no visible warning.
    onStdout: (chunk) => process.stdout.write(chunk),
    onStderr: (chunk) => process.stderr.write(chunk),
  })
    .then(({ err, stdout }) => {
      // [R6] The scrape was already forwarded line by line through onStdout /
      // onStderr above. Writing the buffered copies here as well would print
      // every stage line twice for the whole run — the live logging fix would
      // look like a duplicate-line bug. `stdout` is kept only for the
      // `acquired:N` acceptance count below.
      if (err) process.stderr.write(`acquire_daily error: ${err.message}\n`);
      const m = stdout.match(/acquired:(\d+)/);
      return m ? parseInt(m[1], 10) : 0;
    })
    .finally(() => {
      _acquireDailyInFlight = null;
    });
  _acquireDailyInFlight = run;
  return run;
}

// News enrichment runs as the second acquisition step (after fixtures land) —
// best-effort, never blocks. This is the ONLY place live news scraping happens:
// enrich_news.py populates the lake/file cache for ALL scraped fixtures here, so
// downstream analysis (the goals pipeline runs cacheOnly) reads pre-enriched data
// and never launches per-fixture live scraping mid-analysis.
//
// [NEWS-A 2026-09-04] Explicit 25-minute timeoutMs (was the 15-minute
// DEFAULT_PYTHON_TIMEOUT_MS — the 900000ms kill that fired before the news
// partition write ran, leaving the news lake empty since 08-31). Paired with
// enrich_news.py's own per-source wall-clock bounds + incremental lake writes,
// so even a still-expiring run now leaves a valid partial partition on disk
// instead of none at all.
export const NEWS_ENRICH_TIMEOUT_MS = 25 * 60 * 1000; // 25 min

// [2026-10-09] Cloud news/xG sync bound. Best-effort enrichment, so the cap is
// deliberately small: on 2026-10-09 it had no explicit timeoutMs and burned the
// full 15-min default before being killed, pushing the day's card 15 min late
// for data that was never going to affect the board. tools/sync_cloud_news.py
// DOES bound each of its own git calls (GIT_TIMEOUT_S = 60), but that did not
// bound the process — a hung git whose pipes stay open keeps the parent in
// subprocess.run past its own timeout on Windows, so the only reliable bound
// is this worker-side one, which kills the whole process tree. A kill leaves
// the news partition untouched (this step only ever merges rows it has
// fetched), so the next day's sync picks up where it left off.
export const CLOUD_NEWS_SYNC_TIMEOUT_MS = 5 * 60 * 1000; // 5 min

export function runNewsEnrichment(): Promise<void> {
  if (!config.enableNewsIntel) return Promise.resolve();
  const python = PYTHON_BIN;
  const script = join(ROOT, "tools", "enrich_news.py");
  return runPythonScript(python, script, [], {
    cwd: ROOT,
    timeoutMs: NEWS_ENRICH_TIMEOUT_MS,
  }).then(({ err, stdout, stderr }) => {
    if (stdout) process.stdout.write(stdout);
    if (stderr) process.stderr.write(stderr);
    if (err) process.stderr.write(`enrich_news error: ${err.message}\n`);
  });
}

// Cloud-routine news/xG sync runs AFTER news enrichment, never before or
// alongside it: enrich_news.py's daily_store.write_table REPLACES the news
// partition wholesale, so if it ran second it would wipe the cloud_news rows
// this step merges in. tools/sync_cloud_news.py must therefore always be the
// last writer of the day for the news partition. Best-effort like every
// other Python subprocess here — a failure never blocks the acquisition run.
function runCloudNewsSync(): Promise<void> {
  if (!config.cloudNewsSync) return Promise.resolve();
  const python = PYTHON_BIN;
  const script = join(ROOT, "tools", "sync_cloud_news.py");
  return runPythonScript(python, script, [], {
    cwd: ROOT,
    // [2026-10-09] Explicit 5-min bound. With no timeoutMs this silently fell
    // back to runPythonScript's DEFAULT_PYTHON_TIMEOUT_MS (15 min) — the
    // longest step of the 2026-10-09 acquire, where the script's internal
    // `git fetch` hung on the network for the full 900s. It is a
    // best-effort merge of already-fetched cloud rows (minutes of work at
    // most on a healthy day), and it sits on the acquire->report path, so
    // every second it hangs is a second today's card is late.
    timeoutMs: CLOUD_NEWS_SYNC_TIMEOUT_MS,
  }).then(({ err, stdout, stderr }) => {
    if (stdout) process.stdout.write(stdout);
    if (stderr) process.stderr.write(stderr);
    if (err) process.stderr.write(`sync_cloud_news error: ${err.message}\n`);
  });
}

/** [audit fix, P0-4] Cap on how long a caller waits for a still-in-flight
 *  acquire-daily job before proceeding anyway — the "fallback cron" half of
 *  the fix: a hung/dead acquire job must not permanently starve the rest of
 *  the day's pipeline. Exported so index.ts's fixture-report@enriched-followup
 *  retry and unifiedBatch.ts's runUnifiedBatchOnce (an unrelated job and an
 *  unrelated module with the identical "don't wait forever on acquisition"
 *  need) share one bound instead of independently hardcoding the same
 *  20-minute figure. */
export const ACQUIRE_CHAIN_TIMEOUT_MS = 130 * 60 * 1000; // 130 min
// [2026-10-03] 20 → 65 min. The tracked job is scrape + news + cloud sync and
// ran 42-59 min live, so every day logged "still running after 20min —
// proceeding anyway" and the report built on a half-enriched sidecar. 65 min =
// ACQUIRE_PY_TIMEOUT_MS + NEWS_ENRICH_TIMEOUT_MS, the chain's worst case before
// cloud sync (pinned by timeoutLadder.test.ts).
// [2026-10-03 A3] 65 -> 80 min: the chain now also runs the enrich top-up
// (TOPUP_ENRICH_TIMEOUT_MS, 15 min) between the scrape and news enrichment.
// [2026-10-12] 80 -> 130 min: the top-up is unbounded by default with a 60-min
// worker kill (TOPUP_ENRICH_TIMEOUT_MS), so the worst case is kill 40 + topup
// 60 + news 25 + margin (pinned by timeoutLadder.test.ts).
// [2026-10-09] cloud sync now has its own explicit 5-min cap
// (CLOUD_NEWS_SYNC_TIMEOUT_MS) instead of the 15-min default, so the ladder's
// worst case drops from ~95 min to ~85 (scrape 40 + top-up 15 + news 25 +
// cloud 5). The 80-min bound above is a "stop WAITING" bound for callers, not
// a kill — the job itself keeps running past it — and timeoutLadder.test.ts
// only pins `chain >= kill + topup + news` (80 >= 80), never the cloud step.

/** Full 09:30 WAT acquisition job: scrape -> lake write -> enrich top-up (only
 *  when coverage.enrichedPct < 95; runEnrichTopUp) -> news enrichment ->
 *  cloud news/xG sync -> heartbeat. Only stamps lastAcquire when fixtures
 *  were actually acquired, so a failed run leaves the lake-staleness check
 *  above free to keep retrying rather than masking the failure with a fresh
 *  timestamp.
 *
 *  [audit fix, P0-4] Tracked via trackAcquireJob so a caller can await its
 *  actual completion instead of firing on a fixed wall-clock offset — see
 *  acquireChain.ts. [Phase 5 update] The 09:35 WAT cron slot no longer
 *  awaits this directly; it now goes through unifiedBatch.ts's
 *  runUnifiedBatchOnce, which awaits it internally the same way.
 *
 *  [Phase 5, scrape-triggered batch] Optional `onAcquired` fires — fire-
 *  and-forget, NOT awaited — the moment fixtures are actually acquired
 *  (count > 0), before this function's own promise resolves. A dependency-
 *  injected callback rather than a direct import of unifiedBatch.ts's
 *  runUnifiedBatchOnce: unifiedBatch.ts imports acquireDaily from this file, so
 *  this file importing it back would create a real module
 *  cycle. The caller (index.ts, which already sits above both modules)
 *  wires the two together instead. Callers that don't need the downstream
 *  cascade (e.g. the --run-acquire-now one-shot CLI flag) simply omit it. */
export function acquireDailyJob(onAcquired?: (count: number) => void): Promise<void> {
  // [2026-10-09] Cross-process guard: the watchdog catch-up drives this same
  // job from a SECOND node process, where the in-process
  // `_acquireDailyInFlight`/trackAcquireJob state below simply does not exist,
  // so two processes can scrape the lake/sidecar underneath each other
  // (observed 2026-10-09 09:30). A separate lock name from "report" so a slow
  // scrape can never delay delivery.
  const lock = acquireRunLock(ROOT, "acquire");
  if (!lock.ok) {
    process.stdout.write(
      `[acquire-daily] skip — ${lock.reason} (another process is already running the job)\n`
    );
    return Promise.resolve();
  }
  if (lock.note) process.stdout.write(`[acquire-daily] run-lock: ${lock.note}\n`);
  return trackAcquireJob(
    (async () => {
      try {
        const count = await acquireDaily();
        // [2026-10-22 00:05-WAT incident] Stamp `lastAcquire` the moment the
        // fixtures actually land, NOT after the best-effort enrichment below.
        // It used to sit after runNewsEnrichment (25-min cap) + runCloudNewsSync
        // (5-min cap), so on a night when news enrichment stalled the heartbeat
        // still claimed yesterday's acquisition for ~30 minutes while today's
        // partition was already on disk — and every reader of this stamp
        // (isLakeFreshForToday, the coverage watchdog, the daily heartbeat
        // verdict, the report's own not-yet-acquired guard) was reading a lie.
        if (count > 0) writeHeartbeat("lastAcquire", { date: watDateString(), fixtures: count });
        if (count > 0) await runEnrichTopUp();
        await runNewsEnrichment();
        // Must run after runNewsEnrichment — see runCloudNewsSync's comment
        // above (write_table partition-replace semantics).
        await runCloudNewsSync();
        if (count > 0) {
          onAcquired?.(count);
        }
      } finally {
        releaseRunLock(lock.handle);
      }
    })()
  );
}

/** [audit fix, P0-4] Wait for acquireDailyJob (up to ACQUIRE_CHAIN_TIMEOUT_MS)
 *  before starting the caller's own heavy work — logs and proceeds anyway if
 *  the bound is hit (the "fallback cron" requirement). */
export function awaitAcquireDailyJobOrTimeout(timeoutMs: number): Promise<void> {
  return awaitAcquireOrTimeout(timeoutMs, () => {
    process.stdout.write(
      `[worker] acquire-daily still running after ${Math.round(timeoutMs / 60000)}min — proceeding anyway\n`
    );
  });
}

/** Telegram sendDocument cap — mirrors TELEGRAM_SEND_CAP_BYTES in
 *  @oracle/runtime's top39Pipeline (importing it here would create a module
 *  cycle: top39Pipeline ← dailyAcquisition via runTop39Pipeline re-export
 *  chain through index.ts). Kept as a literal with a test pinning equality. */
export const WORKER_SEND_CAP_BYTES = 50 * 1024 * 1024;

/** [2026-10-03] Fail-closed QC gate: the sha256 recorded in
 *  `.tmp/reports/oracle-top39-qc-{date}.json` must match the HTML about to be
 *  sent. A re-render that overwrote the file after QC (or a renderer exit-2
 *  before the QC block, as on 2026-10-03) leaves a stale `qcPass:true`
 *  certifying a different file — sending it would certify a lie. Missing QC
 *  file ⇒ pass-through (older pipeline) with a loud line, so this gate only
 *  ever blocks on POSITIVE evidence of staleness, never on absence. */
export function verifyQcMatches(htmlPath: string, date: string): boolean {
  const qcPath = join(ROOT, ".tmp", "reports", `oracle-top39-qc-${date}.json`);
  if (!existsSync(qcPath)) {
    process.stdout.write(
      `[fixture-report] no QC file for ${date} — proceeding without the hash gate\n`
    );
    return true;
  }
  try {
    const qc = JSON.parse(readFileSync(qcPath, "utf8")) as {
      artifactSha256?: string;
      artifactBytes?: number;
    };
    if (!qc.artifactSha256) {
      process.stdout.write(`[fixture-report] QC file for ${date} carries no sha — proceeding\n`);
      return true;
    }
    const actual = createHash("sha256").update(readFileSync(htmlPath)).digest("hex");
    if (actual !== qc.artifactSha256) {
      process.stderr.write(
        `[fixture-report] QC STALE for ${date}: file sha ${actual.slice(0, 12)}… ≠ QC sha ${qc.artifactSha256.slice(0, 12)}… (QC bytes ${qc.artifactBytes}, disk bytes ${statSync(htmlPath).size}) — blocking send\n`
      );
      return false;
    }
    return true;
  } catch (err) {
    process.stderr.write(`[fixture-report] QC check failed open for ${date}: ${String(err)}\n`);
    return true;
  }
}

/** Gzip `partPath` when it exceeds the send cap; otherwise return unchanged.
 *  Belt-and-braces behind the pipeline's own gzipOversizePart (which handles
 *  the fresh-render path) — this one covers legacy part files already on disk.
 *  Never throws: failure returns the original path. */
export function gzipOversizeLocal(partPath: string): string {
  let size = 0;
  try {
    size = statSync(partPath).size;
  } catch {
    return partPath;
  }
  if (size <= WORKER_SEND_CAP_BYTES || partPath.endsWith(".gz")) return partPath;
  try {
    const gzPath = `${partPath}.gz`;
    writeFileSync(gzPath, gzipSync(readFileSync(partPath), { level: 9 }));
    process.stdout.write(
      `[fixture-report] ${partPath.split(/[\\/]/).pop()} is ${(size / 1024 / 1024).toFixed(1)}MB (>50MB cap) — sending gzipped (${(statSync(gzPath).size / 1024 / 1024).toFixed(1)}MB)\n`
    );
    return gzPath;
  } catch (err) {
    process.stderr.write(`[fixture-report] gzip fallback failed for ${partPath}: ${String(err)}\n`);
    return partPath;
  }
}

/** Daily raw-fixture-data report (item #5): every SportyBet fixture for the
 *  day + its accompanying odds/stats/lineups/news — independent of engine
 *  selection or the goals funnel. Generated + sent to Telegram as a document
 *  attachment immediately after the 09:30 WAT scrape, before anything else
 *  (goals batch, daily batch) — per owner instruction "trigger immediately
 *  after scrape and before any other thing." Best-effort: a failure here
 *  (missing token, write error) is logged but never blocks the rest of the run. */
// Guards against the lake-stale back-online chain (acquireDailyJob ->
// sendDailyFixtureReport) and the hourly enriched-followup retry firing this
// concurrently — both are fire-and-forget logJob calls with no shared lock,
// so without this they could both pass the marketsEmpty check at once and
// double-send the Telegram document.
let fixtureReportInFlight = false;
let fixtureReportInFlightSince = 0;
/** Identity of the run that owns the lease, so a wedged run that finally
 *  finishes cannot free the lock out from under the run that reclaimed it. */
let fixtureReportRunId = 0;
/** [2026-10-03] Bounded lease on the in-flight guard. A wedged run (e.g. the
 *  09:00 enriched-followup holding the flag through three hourly ticks on
 *  2026-10-03 while acquisition ran 59 min) used to block every retry until
 *  process exit. Past the lease the flag is reclaimed with a loud line — the
 *  new run still respects the deliveredDate guard, so this can never
 *  double-send a delivered day.
 *
 *  [2026-10-25] The lease has to outlive the engine's own budget, or the report
 *  that is still legitimately running the engine gets reclaimed and a second
 *  copy starts (two engines, one sidecar). The engine ceiling is 45 min, so the
 *  lease is that plus 10 min of slack. */
export const FIXTURE_REPORT_LEASE_MS = ENGINE_PYTHON_TIMEOUT_CEILING_MS + 10 * 60 * 1000;

/** Pure lease decision, exported for tests: true when a stale in-flight flag
 *  may be reclaimed at `nowMs`. */
export function shouldReclaimFixtureReportLease(inFlightSinceMs: number, nowMs: number): boolean {
  return nowMs - inFlightSinceMs > FIXTURE_REPORT_LEASE_MS;
}

// ── Delivery-bookkeeping reconciliation (2026-10-14 incident) ───────────────
// Root cause: the afternoon board regeneration (top39_final rewritten 15:06Z,
// HTML re-sent 15:07Z) wrote a SECOND `.tmp/delivery_ledger.json` record via a
// delivery path OUTSIDE sendDailyFixtureReport below (manual regeneration +
// resend script), which calls the ledger writer directly and never stamps the
// heartbeat. The worker log shows no `[fixture-report] start` anywhere near
// 15:06-15:08Z, yet the ledger holds the second record while
// `fixtureReportDelivered` still carries the morning stamp (17 picks / 5633
// viable). The ledger write and the heartbeat stamp were only ever coupled
// inside the canonical send path — every other sender breaks the invariant
// "every ledger delivery record for a date has a matching
// fixtureReportDelivered heartbeat stamp (same date/picks/viable)".
//
// This worker cannot own those external senders (script, bot), so it heals the
// bookkeeping instead: whenever the ledger shows a document delivery for today
// that the heartbeat does not reflect, stamp it from the board artifact on
// disk. Fail-open throughout — reconciliation must never break delivery.

/** One ledger document delivery, reduced to the fields the reconciler needs. */
export interface LedgerDocumentDelivery {
  at?: string;
  byteLength?: number;
  subject?: string;
}

/** Board counts read off the decided artifact, for the delivered stamp. */
export interface BoardDeliveryCounts {
  picks?: number;
  viable?: number;
  /** On-disk bytes of the canonical HTML, to match against the ledger record. */
  htmlBytes?: number;
}

/** Best-effort read of the decided board's counts for `date`. Null when the
 *  artifact is absent/unreadable — the reconciler then stamps date-only
 *  rather than nothing (the delivered guard matters more than the counts). */
export function readBoardDeliveryCounts(root: string, date: string): BoardDeliveryCounts | null {
  try {
    const parsed = JSON.parse(
      readFileSync(join(root, ".tmp", `top39_final_${date}.json`), "utf8")
    ) as { selectedTop39?: unknown; viableCount?: unknown; fixturesAnalyzed?: unknown };
    const picks = Array.isArray(parsed.selectedTop39) ? parsed.selectedTop39.length : undefined;
    const viable =
      typeof parsed.viableCount === "number"
        ? parsed.viableCount
        : typeof parsed.fixturesAnalyzed === "number"
          ? parsed.fixturesAnalyzed
          : undefined;
    let htmlBytes: number | undefined;
    try {
      htmlBytes = statSync(join(root, ".tmp", "reports", `oracle-top39-bets-${date}.html`)).size;
    } catch {
      /* split/absent HTML — bytes stay unknown, counts still usable */
    }
    if (picks === undefined && viable === undefined && htmlBytes === undefined) return null;
    return {
      ...(picks !== undefined ? { picks } : {}),
      ...(viable !== undefined ? { viable } : {}),
      ...(htmlBytes !== undefined ? { htmlBytes } : {}),
    };
  } catch {
    return null;
  }
}

export interface ReconcileDeliveryDeps {
  ledgerRecordsForToday?: () => LedgerDocumentDelivery[];
  boardCounts?: () => BoardDeliveryCounts | null;
  heartbeat?: () => {
    deliveredDate?: string;
    deliveredAt?: string;
    deliveredPicks?: number;
    deliveredViable?: number;
  };
  stamp?: (detail: Record<string, unknown>) => void;
}

export type ReconcileDeliveryOutcome = "stamped-missing" | "refreshed-counts" | "noop";

/** [2026-10-25 single-author] Heal `lastBatch` from the ledger.
 *
 *  `lastBatch` is the stamp every back-online/unified-batch trigger reads
 *  (`isDailyBatchFreshForToday`) to decide whether the day has been analysed.
 *  It now has exactly ONE writer: the delivery-success branch of
 *  `sendDailyFixtureReport`. A delivery that lands OUTSIDE this function
 *  (regeneration script, bot /report) still proves the day was analysed, so the
 *  reconciler heals the stamp from the ledger — the same posture it already
 *  takes for `fixtureReportDelivered`. It is deliberately NOT done on every
 *  board read: that was the second author, and it made a read look like an
 *  analysis (frozen 2026-10-23T06:51:42Z across two delivered days).
 *
 *  Returns true when it stamped. Fail-open: never throws. `deps` injects the
 *  side effects so tests never touch the real ledger/heartbeat. */
export function healLastBatchFromLedger(
  today: string = watDateString(),
  deps: {
    ledgerRecordsForToday?: () => LedgerDocumentDelivery[];
    lastBatchAt?: () => string | undefined;
    stamp?: (detail: Record<string, unknown>) => void;
  } = {}
): boolean {
  try {
    const records = deps.ledgerRecordsForToday
      ? deps.ledgerRecordsForToday()
      : readLedger(ledgerPath(ROOT))
          .records.filter((r) => r.date === today && r.kind === "document")
          .map((r) => ({ at: r.at, byteLength: r.byteLength, subject: r.subject }));
    if (records.length === 0) return false;
    const at = deps.lastBatchAt ? deps.lastBatchAt() : readLastBatch()?.at;
    // Same WAT day ⇒ the stamp is already honest (DAILY_BATCH_STALE_MS is ~20h,
    // so a same-day stamp is always fresh for today's triggers).
    if (at !== undefined && watDateString(new Date(at)) === today) return false;
    const stamp =
      deps.stamp ?? ((detail: Record<string, unknown>) => writeHeartbeat("lastBatch", detail));
    stamp({ trigger: "reconcile", date: today, records: records.length, halted: false });
    process.stdout.write(
      `[fixture-report] reconcile: ledger shows a document delivery for ${today} but lastBatch is absent/stale — stamped it (trigger: reconcile)\n`
    );
    return true;
  } catch (err) {
    process.stderr.write(
      `[fixture-report] lastBatch reconcile failed open: ${err instanceof Error ? err.message : String(err)}\n`
    );
    return false;
  }
}

/** Heal a ledger-only delivery: stamp `fixtureReportDelivered` when the repo
 *  ledger holds a document delivery for `today` that the heartbeat does not
 *  reflect — either no stamp at all (`stamped-missing`), or a stale stamp
 *  predating the latest delivery whose counts disagree with the board now on
 *  disk (`refreshed-counts`). Otherwise `noop`.
 *
 *  `deps` injects every side effect so tests pin the invariant without touching
 *  the real ledger/artifact/heartbeat (same pattern as `isLakeFreshForToday`'s
 *  `deps` in workerUtils.ts). Never throws: any failure returns `noop` after a
 *  stderr line, so bookkeeping can never break delivery. */
export function reconcileFixtureDeliveryHeartbeat(
  today: string = watDateString(),
  deps: ReconcileDeliveryDeps = {}
): ReconcileDeliveryOutcome {
  try {
    let records: LedgerDocumentDelivery[];
    try {
      records = deps.ledgerRecordsForToday
        ? deps.ledgerRecordsForToday()
        : readLedger(ledgerPath(ROOT))
            .records.filter((r) => r.date === today && r.kind === "document")
            .sort((a, b) => (a.at < b.at ? -1 : a.at > b.at ? 1 : 0))
            .map((r) => ({ at: r.at, byteLength: r.byteLength, subject: r.subject }));
    } catch {
      return "noop"; // unreadable ledger — nothing to reconcile against
    }
    if (records.length === 0) return "noop";
    const latest = records[records.length - 1] as LedgerDocumentDelivery;
    const hb = deps.heartbeat ? deps.heartbeat() : readFixtureReportState();
    const stamp =
      deps.stamp ??
      ((detail: Record<string, unknown>) => writeHeartbeat("fixtureReportDelivered", detail));
    const path =
      typeof latest.subject === "string" && latest.subject.startsWith("oracle-top39-bets-")
        ? "top39-pipeline"
        : "document";
    if (hb.deliveredDate !== today) {
      // A delivery landed entirely outside this function (regeneration/replay
      // script, bot /report): the ledger proves it, the heartbeat missed it.
      let counts: BoardDeliveryCounts | null = null;
      try {
        counts = deps.boardCounts ? deps.boardCounts() : readBoardDeliveryCounts(ROOT, today);
      } catch {
        counts = null; // date-only stamp below — the guard matters more than the counts
      }
      stamp({
        at: new Date().toISOString(),
        date: today,
        path,
        ...(counts && typeof counts.picks === "number" ? { picks: counts.picks } : {}),
        ...(counts && typeof counts.viable === "number" ? { viable: counts.viable } : {}),
        reconciled: true,
        ledgerRecords: records.length,
      });
      process.stdout.write(
        `[fixture-report] reconcile: ledger shows ${records.length} document delivery(ies) for ${today} with no heartbeat stamp — stamped fixtureReportDelivered\n`
      );
      return "stamped-missing";
    }
    // The stamp covers today but a LATER delivery postdates it (the 2026-10-14
    // shape: morning stamp 09:12Z, second ledger record 15:07Z). Refresh the
    // counts only when the board on disk IS that latest delivery (byte match),
    // so a regeneration that was never re-sent cannot rewrite the stamp.
    // ISO-8601 UTC stamps compare lexicographically = chronologically.
    if (hb.deliveredAt && latest.at && latest.at > hb.deliveredAt) {
      let counts: BoardDeliveryCounts | null = null;
      try {
        counts = deps.boardCounts ? deps.boardCounts() : readBoardDeliveryCounts(ROOT, today);
      } catch {
        counts = null;
      }
      if (
        counts &&
        typeof counts.picks === "number" &&
        typeof counts.viable === "number" &&
        typeof counts.htmlBytes === "number" &&
        latest.byteLength === counts.htmlBytes &&
        (hb.deliveredPicks !== counts.picks || hb.deliveredViable !== counts.viable)
      ) {
        stamp({
          at: new Date().toISOString(),
          date: today,
          path,
          picks: counts.picks,
          viable: counts.viable,
          reconciled: true,
          ledgerRecords: records.length,
        });
        process.stdout.write(
          `[fixture-report] reconcile: latest ledger delivery for ${today} (${latest.at}) postdates the heartbeat stamp (${hb.deliveredAt}) — refreshed fixtureReportDelivered to ${counts.picks} picks / ${counts.viable} viable\n`
        );
        return "refreshed-counts";
      }
    }
    return "noop";
  } catch (err) {
    process.stderr.write(
      `[fixture-report] delivery reconcile failed open: ${err instanceof Error ? err.message : String(err)}\n`
    );
    return "noop";
  }
}

/** [2026-10-21 owner-approved re-delivery] Options for one explicit override of
 *  the daily-delivered guard. Nothing in the cron path ever passes this — the
 *  only caller is the `--force-redeliver` one-shot flag, which the owner runs by
 *  hand after a corrected card has been produced (today's case: the 12-slip
 *  board replaced a delivered 11-slip board whose evidence engine had gone
 *  dark). The ledger still records the new content hash, so tomorrow's guards
 *  see the re-delivery as the delivered state instead of a phantom duplicate. */
export interface ForceRedeliverOptions {
  /** Bypass the "already delivered for today" short-circuit, once. */
  forceRedeliver?: boolean;
  /** [2026-10-21 owner ruling #3] Why the day is being delivered again. Required
   *  whenever `forceRedeliver` is set, and stored in the delivery ledger — a
   *  second board may never go out without a recorded reason. */
  redeliveryReason?: string | null;
}

/** [2026-11-23 Issue 4] Awaited right before the engine runs (index.ts installs the input-health
 *  preflight here). Unset = no-op, so tests and one-off callers are unchanged. Fail-open. */
let preEngineHook: ((date: string) => Promise<unknown>) | null = null;
export function setPreEngineHook(fn: ((date: string) => Promise<unknown>) | null): void {
  preEngineHook = fn;
}

export async function sendDailyFixtureReport(
  opts: ForceRedeliverOptions = {},
  deps: { acquisitionStatus?: () => AcquisitionStatus } = {}
): Promise<void> {
  if (fixtureReportInFlight) {
    if (shouldReclaimFixtureReportLease(fixtureReportInFlightSince, Date.now())) {
      process.stderr.write(
        `[fixture-report] lease expired after ${Math.round((Date.now() - fixtureReportInFlightSince) / 60000)}min — reclaiming (previous run wedged or still working past the lease)\n`
      );
    } else {
      process.stdout.write("[fixture-report] skip — already running\n");
      return;
    }
  }
  // [2026-10-09] Cross-process guard, taken BEFORE the in-process lease is
  // claimed: the watchdog catch-up drives this exact function from a second
  // node process, and on 2026-10-09 both pipelines wrote the board and the
  // HTML concurrently (the TS-only board overwrote the python board
  // mid-render). The lease only ever dedupes within ONE process; this lock
  // dedupes across them. Fail-open (never skip because a lock file
  // misbehaved) — the delivered-guard and the lease still stand behind it.
  const startedAt = new Date();
  const today = watDateString(startedAt);
  const hasCreds = Boolean(env.TELEGRAM_BOT_TOKEN && env.TELEGRAM_CHAT_ID);
  const reportLock = acquireRunLock(ROOT, "report");
  if (!reportLock.ok) {
    process.stdout.write(
      `[fixture-report] skip — ${reportLock.reason} (another process owns the pipeline)\n`
    );
    return;
  }
  if (reportLock.note) process.stdout.write(`[fixture-report] run-lock: ${reportLock.note}\n`);
  // [2026-10-05] One finally for the whole post-acquire body: the flag used
  // to be released only by the workbook try below, so every early return
  // below (delivered guard, harness-fail, QC/caption gates) left it set for
  // the 30-minute lease and retries logged "already running". The date/creds
  // consts stay above the try so the catch's FAILED ping can read them.
  let myRunId = 0;
  try {
    // [2026-10-09] The lease is claimed INSIDE the try, so the cross-process
    // lock taken above and its release in the finally are adjacent — nothing
    // that could throw sits between acquiring a lock and the code that
    // releases it (a throw there would leak the lock until its 90-min TTL).
    fixtureReportInFlight = true;
    fixtureReportInFlightSince = Date.now();
    myRunId = ++fixtureReportRunId;
    process.stdout.write(`[fixture-report] start ${startedAt.toISOString()} (creds=${hasCreds})\n`);
    // [2026-08-05, duplicate-send fix] Daily-delivered guard: if the report was
    // already successfully delivered for today, short-circuit immediately. This
    // stops the hourly enriched-followup retry (checkHeartbeatFreshness) and the
    // back-online trigger from re-sending the full report (HTML + fixtures +
    // N markets files) multiple times per day — the 10x duplicate-send incident.
    // The guard reads the heartbeat fresh on every call (not cached) so a
    // legitimate same-day re-run (e.g. a manual --run-report-now after a
    // delivery failure) still works: the heartbeat only stamps
    // fixtureReportDelivered when ALL files actually delivered (succeeded === total).
    // [2026-10-14 ledger/heartbeat gap] A board delivered outside this function
    // (manual regeneration + resend script, bot /report) writes the ledger but
    // never stamps the heartbeat, so the guard below cannot see it. Reconcile
    // first — a healed stamp makes the guard skip correctly instead of
    // double-sending. Fail-open (never throws).
    reconcileFixtureDeliveryHeartbeat(today);
    // [2026-10-25 single-author] The same ledger is the proof that `lastBatch`
    // should be stamped, so the freshness gate and the delivered guard can never
    // disagree again (see healLastBatchFromLedger).
    healLastBatchFromLedger(today);
    const deliveredState = readFixtureReportState();
    if (deliveredState.deliveredDate === today) {
      if (opts.forceRedeliver !== true) {
        process.stdout.write(
          `[fixture-report] skip — already delivered for ${today} (${deliveredState.deliveredDate})\n`
        );
        return;
      }
      // [2026-10-21] Owner-approved override: the day WAS delivered, but the
      // delivered card was produced while the evidence engine was dark, so the
      // owner asked for the corrected card to go out once more. Loud, because a
      // silent second delivery is exactly what this guard exists to prevent.
      // [2026-10-21 owner ruling #3] The override now needs a REASON, and the
      // reason rides into the ledger with the delivery. A flag on its own is a
      // keypress, not a justification, and today's incident was two boards for
      // one day with no record of why the second went out.
      if (!redeliveryReasonOk(opts.redeliveryReason)) {
        process.stderr.write(
          `[fixture-report] REFUSED — --force-redeliver needs --redeliver-reason "why" (at least 12 characters) for ${today}; nothing was sent\n`
        );
        return;
      }
      process.stderr.write(
        `[fixture-report] REDELIVERY override — delivered guard bypassed for ${today} (owner-approved; reason: ${String(opts.redeliveryReason).trim()})\n`
      );
    }
    // [2026-08-29 W0 — delivery diagnostics + W3 unified pipeline] Every run
    // stamps an ATTEMPT heartbeat (outcome+reason on every exit path) — the
    // Aug-29/30 silent non-delivery was invisible because this function only
    // heartbeat DELIVERED. Primary path: the ONE Top-39 pipeline (engine report
    // with per-fixture stats + news intel + gap provenance embedded). The
    // workbook flow below stays as the fail-safe fallback so delivery can never
    // regress, but it is no longer the daily analysis report.
    writeHeartbeat("fixtureReportAttempt", {
      at: new Date().toISOString(),
      date: today,
      path: "top39-pipeline",
    });
    try {
      if (preEngineHook) {
        try {
          await preEngineHook(today);
        } catch (err) {
          process.stderr.write(
            `[fixture-report] pre-engine hook failed (ignored): ${String(err)}\n`
          );
        }
      }
      const pipeline = await runTop39Pipeline({ date: today, root: ROOT, pythonBin: PYTHON_BIN });
      // [2026-09-17 E10 — v3 G-10] The validation harness runs LIVE-mode-blocking
      // only (ORACLE_V3_HARNESS=live; default shadow never fails). A FAIL means
      // the board did NOT render — the operational alert deliberately BYPASSES
      // the picks gate (same class as no-fixtures/delivery-failed), and the
      // placeholder stamp wires the failure into the hourly heartbeat retry.
      // Repeat alerts are suppressed for the (date, reason) like the no-fixtures
      // branch above, so an hourly retry doesn't spam the chat all day.
      if (pipeline?.harnessFailed) {
        // [2026-10-09] Collapsed by code + the first board-scope reason. The
        // old `.join(", ")` emitted the code once per failing check, so a
        // vocabulary drift reached the owner as 40 identical `V1-MISMATCH`
        // tokens with no cause — the message has to name WHY the board was
        // withheld, and stay well inside Telegram's 4096-char text limit.
        const notOk = (pipeline.harness?.checks ?? []).filter((c) => !c.ok);
        const byCode = new Map<string, number>();
        for (const c of notOk) byCode.set(c.code, (byCode.get(c.code) ?? 0) + 1);
        const failed =
          [...byCode.entries()].map(([code, n]) => (n > 1 ? `${code} ×${n}` : code)).join(", ") ||
          "none";
        const firstBoardReason = notOk.find((c) => c.scope !== "row")?.detail ?? "";
        process.stderr.write(
          `[fixture-report] V-HARNESS: FAIL for ${today} — board NOT rendered (codes: ${failed})\n`
        );
        const harnessState = readFixtureReportState();
        const harnessFlagged =
          harnessState.placeholderDate === today &&
          harnessState.placeholderReason === "harness-fail";
        const alertText =
          `ORACLE — V-HARNESS FAIL for ${today} — the board was WITHHELD: no slips, ` +
          `no booking codes and no HTML were sent. ` +
          `${notOk.length} failing check(s). Codes: ${failed}. ` +
          (firstBoardReason ? `Cause: ${firstBoardReason.slice(0, 900)}. ` : "") +
          `Withheld board: .tmp/top39_withheld_${today}.json (checks: validationHarness.checks)`;
        // [2026-11-22 harness-fail leak] A FAIL sends ONE short text notice and
        // nothing else. The 2026-10-25 "withheld card" shipped the rendered HTML
        // as a document, and that page still carried the day's slips and every
        // booking code (the renderer reads them from the booking artifact, not
        // from the emptied rows): on 2026-11-22 message 2700 delivered 12
        // unchecked codes under a "withheld" caption. No document on a FAIL.
        if (hasCreds && !harnessFlagged) {
          await sendTelegramText(
            env.TELEGRAM_BOT_TOKEN as string,
            env.TELEGRAM_CHAT_ID as string,
            alertText
          );
        }
        if (!harnessFlagged) {
          writeHeartbeat("fixtureReportPlaceholder", { date: today, reason: "harness-fail" });
        }
        return;
      }
      // [2026-10-18] The board rendered, but its Opus review may have shipped short
      // (it was silently unavailable 10-16..10-18). Tell the owner once per day.
      await alertAnalystOutage({
        jsonPath: pipeline?.jsonPath,
        date: today,
        botToken: hasCreds ? (env.TELEGRAM_BOT_TOKEN as string) : undefined,
        chatId: hasCreds ? (env.TELEGRAM_CHAT_ID as string) : undefined,
      });
      // [2026-10-28 D7] HFPTS failed and the deprecated python engine decided the board:
      // same once-per-day Telegram pattern.
      await alertEngineFallback({
        jsonPath: pipeline?.jsonPath,
        date: today,
        botToken: hasCreds ? (env.TELEGRAM_BOT_TOKEN as string) : undefined,
        chatId: hasCreds ? (env.TELEGRAM_CHAT_ID as string) : undefined,
      });
      // [2026-10-23] The board the owner is about to receive is on disk NOW, so
      // this — not the candidates step — is where the "board side outputs" are
      // stamped, for every delivery path (06:00 chain, scrape-complete hook,
      // back-online retry, daily heartbeat): the machine-readable feeds
      // (.tmp/feeds, see ./fixtureFeed.ts) are rebuilt from the same sidecar,
      // and the engine gap manifest is re-read from the board that actually
      // shipped (see ./gapManifest.ts). Both are best-effort by construction and
      // both used to be nobody's job: `.tmp/feeds` was frozen at 2026-09-04, and
      // the manifest heartbeat was written from a display read that ran four
      // minutes BEFORE the engine wrote the board.
      await buildFixtureFeeds(today);
      persistGapManifestFromBoard(today, "report-pipeline");
      // [2026-09-17 E10b — QUARANTINE rollout, owner Option B] A ROW-scope
      // failure does NOT block the board: the card must always arrive. The
      // withheld rows are already excluded from the HTML table, the Strength
      // Index and the booking slip, and the report's own QUARANTINE section
      // accounts for each one. No extra Telegram message is sent — the
      // single-delivery law allows exactly ONE document per day and the card
      // carries the full detail — but the worker log + heartbeat record the
      // count so a rising quarantine rate is visible without opening the report.
      const quarantined = pipeline?.harness?.quarantine ?? [];
      if (quarantined.length > 0) {
        const quarantinedEnforced = Boolean(pipeline?.harness?.quarantineEnforced);
        process.stderr.write(
          `[fixture-report] V-HARNESS: PARTIAL for ${today} — ${quarantined.length} row(s) ` +
            `${quarantinedEnforced ? "WITHHELD" : "detected (advisory — nothing withheld)"}: ` +
            `${quarantined
              .slice(0, 8)
              .map((q) => `${q.key} ${q.market} [${q.codes.join("+")}]`)
              .join("; ")}\n`
        );
        writeHeartbeat("validationQuarantine", {
          date: today,
          count: quarantined.length,
          enforced: quarantinedEnforced,
        });
      }
      if (pipeline?.htmlPath && hasCreds) {
        // [2026-09-12 — 413 delivery fix] The report may approach Telegram's
        // 50MB sendDocument limit (09-12: 81.6MB → 413 → workbook fallback).
        // The pipeline pre-splits oversized HTML into -part{i}of{n} files under
        // the budget and gzips anything still over; deliver every part. Absent
        // htmlPartPaths (older dist), fall back to the single file.
        //
        // [2026-10-03] Fail-closed QC gate: the 2026-10-03 card was re-rendered
        // to 14.4MB AFTER its 12:40 QC (5.9MB) — the 8MB renderer gate wrote the
        // HTML then exited 2 before the QC block, leaving a stale `qcPass:true`
        // certifying a file no longer on disk. The sha recorded in
        // `oracle-top39-qc-{date}.json` must match the file about to be sent;
        // on mismatch we stamp `qc-mismatch` (wiring the hourly retry) instead
        // of shipping an uncertified artifact.
        if (!verifyQcMatches(pipeline.htmlPath, today)) {
          writeHeartbeat("fixtureReportPlaceholder", { date: today, reason: "qc-mismatch" });
          return;
        }
        // [2026-10-03] Fail-closed caption gate: the 2026-10-03 artifact
        // shipped with "`delivery.caption` is absent". An empty caption means
        // the owner gets codes with no context — block and retry like QC.
        if (!pipeline.caption || pipeline.caption.trim().length === 0) {
          process.stderr.write(
            `[fixture-report] caption absent for ${today} — blocking send (retry will re-run the pipeline)\n`
          );
          writeHeartbeat("fixtureReportPlaceholder", { date: today, reason: "caption-missing" });
          return;
        }
        const rawPartPaths =
          pipeline.htmlPartPaths?.length && pipeline.htmlPartPaths.length > 0
            ? pipeline.htmlPartPaths
            : [pipeline.htmlPath];
        // Belt-and-braces: any part over the cap that reached us un-gzipped
        // (e.g. legacy part files on disk) is gzipped here, never skipped.
        const partPaths = rawPartPaths.map((p) => gzipOversizeLocal(p));
        const total = partPaths.length;
        let succeeded = 0;
        // [2026-10-02 overhaul B3/R3] The caption is BUILT by the pipeline
        // (packages/runtime/src/deliveryCaption.ts) and carries all four booking
        // codes (R2) plus the data-health line. The booked code strings only exist
        // AFTER booking, so they are merged in here from the booking artifact;
        // anything not booked keeps its "— not booked (reason)" line. The old
        // hand-written caption ("Low-Variance Top-50 ... ") carried NO codes at
        // all, which is the defect R3 fixes.
        const caption = withBookingCodes(pipeline.caption, today, ROOT);
        // [2026-11-11] Silence was the other half of the defect. On 2026-11-11 a
        // 4.5-min DNS outage during the board re-price left EVERY slip that draws
        // from the board unbooked: the card said "not booked (reason)" thirteen
        // times and nothing raised its voice, so a day with zero booking codes
        // shipped looking like an ordinary no-bet day. Now: a day with at least one
        // ELIGIBLE slip and zero codes gets its own stderr WARN, a heartbeat record
        // and one Telegram notice, and the notice names the cause (a wire problem is
        // not a mapping problem). Delivered board is NOT withheld — the picks and the
        // HTML are still worth having; the codes can be re-issued with `--recodes`.
        const census = readBookingCodeCensus(today, ROOT);
        if (census?.allMissing) {
          const cause = census.networkDown
            ? NETWORK_OUTAGE_PLAIN
            : "the booking step returned no code";
          process.stderr.write(
            `[fixture-report] WARN no booking code issued for ${today} — ${census.eligible} slip(s) were eligible (${census.missingKinds.join(", ")}) and zero booked: ${cause}\n`
          );
          const alreadyAlerted = readHeartbeatEntry<{ date?: string }>("bookingCodesAlert")?.date;
          if (hasCreds && alreadyAlerted !== today) {
            await sendTelegramText(
              env.TELEGRAM_BOT_TOKEN as string,
              env.TELEGRAM_CHAT_ID as string,
              `ORACLE — ${today}: no booking code could be issued. ${census.eligible} slip(s) were due a code (${census.missingKinds.join(", ")}) and none booked — ${cause}. The board is still being delivered; the codes can be re-issued without rebuilding it.`
            );
            writeHeartbeat("bookingCodesAlert", {
              date: today,
              eligible: census.eligible,
              missing: census.missingKinds,
              networkDown: census.networkDown,
            });
          }
        }
        // [2026-10-05] The empty-slate guard kept an earlier good board (PR #153):
        // the HTML, slip codes, counts and `caption` all describe THAT board and the
        // caption leads with an explicit "Board preserved" note, so delivering it is
        // not a contradiction — and it is the right call here, because the
        // deliveredDate guard at the top proves this day's board was never
        // delivered. Staying silent would leave the owner with nothing while the
        // hourly retry re-ran the same preserved result. What must NOT happen is a
        // fresh NO-BET / "new board" message (the pipeline never builds one for a
        // preserved board), so this only logs + heartbeats the preservation.
        const boardPreserved = pipeline.boardPreserved === true;
        if (boardPreserved) {
          process.stdout.write(
            `[fixture-report] BOARD PRESERVED for ${today} — empty re-run refused, delivering the earlier board (${pipeline.selectedCount} picks) with its labelled caption\n`
          );
          writeHeartbeat("boardPreserved", { date: today, picks: pipeline.selectedCount });
        }
        for (let i = 0; i < total; i++) {
          const partSuffix = total > 1 ? ` [file ${i + 1}/${total}]` : "";
          const path = partPaths[i] as string;
          const zipped = path.endsWith(".gz");
          const ok = await sendTelegramDocument(
            env.TELEGRAM_BOT_TOKEN as string,
            env.TELEGRAM_CHAT_ID as string,
            path,
            // Codes ride part 1 only: repeating four codes on every part of a
            // split document makes the first line ambiguous about which part is
            // the one to act on. A gzipped part notes it so the owner unzips.
            truncateCaption(
              i === 0
                ? zipped
                  ? `${caption}\n[attachment zipped — unzip to open in browser]`
                  : caption
                : `${caption.split("\n")[0] ?? ""}${partSuffix}${zipped ? " (zipped)" : ""}`,
              // Preserved board: the note is never the part that gets cut.
              boardPreserved ? preservedCaptionHead(caption) : ""
            ),
            // [2026-10-13 ledger fix] Date-scope the dedupe to the board date and
            // anchor the ledger at the repo root: without these the record lands
            // in process.cwd()/.tmp (the Servy service cwd, not the checkout),
            // so the repo ledger never shows the delivery and hourly retries
            // lose their double-send guard.
            // [2026-10-21 owner ruling #3] The write-once guard lives in the
            // ledger: a date holds ONE document unless this call carries both
            // the override and its reason.
            {
              deliveryDate: today,
              ledgerRoot: ROOT,
              forceRedelivery: opts.forceRedeliver === true,
              redeliveryReason: opts.redeliveryReason ?? null,
            }
          );
          if (ok) succeeded++;
        }
        if (succeeded === total) {
          // [2026-10-25 single-author] The board is on the owner's phone NOW, so
          // this is the one place that may say "the day has been analysed".
          // `lastBatch` drives every back-online/unified-batch freshness gate;
          // it used to be written by a second analyst (deleted) and by a mere
          // display read (removed), which is why it froze at 2026-10-23T06:51:42Z
          // while boards kept shipping. A deliverable board is the proof; a
          // read, a render or an attempted send is not.
          writeHeartbeat("lastBatch", {
            trigger: "fixture-report",
            date: today,
            fixtures: pipeline.viableCount,
            records: pipeline.selectedCount,
            halted: false,
          });
          writeHeartbeat("fixtureReportDelivered", {
            at: new Date().toISOString(),
            date: today,
            path: "top39-pipeline",
            picks: pipeline.selectedCount,
            viable: pipeline.viableCount,
            ...(boardPreserved ? { boardPreserved: true } : {}),
          });
          process.stdout.write(
            `[fixture-report] DELIVERED engine top39 report for ${today} (${pipeline.selectedCount} picks / ${pipeline.viableCount} viable)\n`
          );
          // [owner 2026-11-29] HTML 2 board beside the canonical one. This is the path every real day takes, so the
          // call must live here too (the later call only ran on the spreadsheet fallback). Never throws.
          const board2 = await deliverStoryBoard({
            date: today,
            root: ROOT,
            token: env.TELEGRAM_BOT_TOKEN as string,
            chatId: env.TELEGRAM_CHAT_ID as string,
            forceRedelivery: opts.forceRedeliver === true,
            redeliveryReason: opts.redeliveryReason ?? null,
          });
          process.stdout.write(`[story-board] ${board2.status}: ${board2.detail}\n`);
          return;
        }
        process.stdout.write(
          `[fixture-report] engine-report send failed (${succeeded}/${total}) — falling back to workbook flow\n`
        );
        // [2026-12-03..05] A revoked token failed EVERY board send for three days
        // and only wrote stderr lines. Ask getMe whether the credential is the
        // reason; if it is, page the owner once for this date.
        await alertTelegramCredentialFailure({
          date: today,
          botToken: env.TELEGRAM_BOT_TOKEN,
          env: { ...env, ...process.env } as Record<string, string | undefined>,
        });
        writeHeartbeat("fixtureReportAttempt", {
          at: new Date().toISOString(),
          date: today,
          path: "workbook-fallback",
          reason: "pipeline-send-failed",
        });
      } else if (pipeline && !pipeline.htmlPath) {
        process.stdout.write(
          "[fixture-report] pipeline produced JSON but no HTML (renderer missing?) — falling back to workbook flow\n"
        );
      }
      // pipeline === null → no fixtures: fall through to the legacy no-fixtures
      // branch below (it owns the placeholder/UX for that state).
    } catch (pipelineErr) {
      process.stdout.write(
        `[fixture-report] top39-pipeline failed: ${pipelineErr instanceof Error ? pipelineErr.message : String(pipelineErr)} — falling back to workbook flow\n`
      );
      writeHeartbeat("fixtureReportAttempt", {
        at: new Date().toISOString(),
        date: today,
        path: "workbook-fallback",
        reason: "pipeline-throw",
      });
    }
    // Spreadsheets (.xlsx) replace the old HTML report — a small Fixtures file
    // (one row per fixture, every captured field) plus per-outcome Markets
    // file(s), split under the Telegram per-file size budget.
    const result = await generateAndWriteFixtureWorkbook(today, join(ROOT, ".tmp/reports"));
    // PR-26: computed once here, unconditionally — a stale/missing artifact
    // is directly relevant diagnostic context for EVERY outcome below (the
    // success caption, the no-fixtures alert, and the markets-not-enriched
    // BLOCKED alert all append it), not just the happy path. One snapshot
    // shared by all of them rather than re-running the check per branch and
    // risking a slightly different result each time.
    const dataHealthLine = await getDataHealthLine();
    if (result) {
      // PR-19: log the xG coverage line unconditionally (even on the
      // marketsEmpty early-return below) — it's a data-availability signal
      // independent of whether markets depth has enriched yet, and it's the
      // one place the historical silent-zero FotMob-tier bug becomes visible
      // in the worker's own logs, not just build_xg_table.py's stdout.
      process.stdout.write(`[fixture-report] ${formatXgCoverageNote(result.xgCoverage)}\n`);
    }
    if (dataHealthLine) process.stdout.write(`[fixture-report] ${dataHealthLine}\n`);
    if (!result) {
      // [2026-10-22 00:05-WAT incident] "no fixtures" and "nobody has acquired
      // today's fixtures yet" are DIFFERENT states and must not share a
      // placeholder. On 2026-10-22 the 00:10 WAT fallback fired this report 4s
      // after the 00:05 chain had merely finished its xG refresh — 208s of
      // stats gap-fill + 135s of live-xG put the chain's own acquisition 5
      // minutes past the fallback's slot — so the report read an empty
      // `dt=2026-10-22` and stamped `no-fixtures` for a day it had never
      // actually looked at. Nothing later corrected it: the placeholder says
      // "zero fixtures" (a legitimate, re-run-is-pointless state) and the
      // hourly heartbeat honours that.
      //
      // The artifact is the arbiter: only claim an empty day when today's
      // fixtures partition is actually on disk. No partition ⇒ the acquisition
      // has not landed ⇒ say so and return; the coverage watchdog (every 20
      // min) and checkHeartbeatFreshness own that recovery, not this report.
      if (!isLakeFreshForToday()) {
        process.stderr.write(
          `[fixture-report] WARN no fixtures partition for ${today} — the acquisition has not landed yet; not stamping the no-fixtures placeholder\n`
        );
        return;
      }
      // No-fixtures is a real, reportable state — surface it loudly (was a silent
      // return that made "the report never fired" indistinguishable from a crash).
      //
      // [2026-11-03 zero-fixture outage] ...but ONLY when the scrape actually
      // looked. Before this split, a transport failure (DNS/socket down, 0
      // listing pages walked) was indistinguishable from an empty match day, so
      // 06:12 WAT on 2026-11-03 stamped the *legitimate* `no-fixtures`
      // placeholder and told the owner "no fixtures found" when the truth was
      // "we never reached SportyBet". That single stamp is what switched off
      // every recovery net: the hourly follow-up treats `no-fixtures` as
      // settled (index.ts's `suppressedToday`), the 09:00 heartbeat calls an
      // unpopulated partition "nothing to deliver", and the chain preamble
      // refuses to re-run on a no-fixtures day. A retryable failure must
      // therefore never borrow that reason.
      const acquisitionStatus = deps.acquisitionStatus
        ? deps.acquisitionStatus()
        : readAcquisitionStatus(SPORTYBET_SIDECAR_PATH, today);
      if (acquisitionStatus === "unreachable") {
        process.stderr.write(
          `[fixture-report] WARN the ${today} scrape could not reach SportyBet (transport/DNS failure: 0 listing pages or zero events from an API that reported fixtures) — NOT stamping no-fixtures; the day stays retryable\n`
        );
        const unreachableState = readFixtureReportState();
        const unreachableFlagged =
          unreachableState.placeholderDate === today &&
          unreachableState.placeholderReason === "scrape-unreachable";
        if (hasCreds && !unreachableFlagged) {
          await sendTelegramText(
            env.TELEGRAM_BOT_TOKEN as string,
            env.TELEGRAM_CHAT_ID as string,
            `ORACLE — ${today}: the SportyBet scrape could not reach the source (network/transport failure), so no card was built. This is NOT an empty match day — retrying automatically.${dataHealthLine ? `\n${dataHealthLine}` : ""}`
          );
        }
        if (!unreachableFlagged) {
          writeHeartbeat("fixtureReportPlaceholder", {
            date: today,
            reason: "scrape-unreachable",
          });
        }
        return;
      }
      process.stderr.write("[fixture-report] WARN no SportyBet fixtures available for today\n");
      // Same placeholder/heartbeat suppression as the marketsEmpty branch below —
      // was firing the Telegram send unconditionally on every cron run (the
      // 3+/day spam bug), with no way for the hourly heartbeat retry to know it
      // had already flagged today as blocked. Keyed by (date, reason) rather
      // than date alone: a same-day transition from "no fixtures" to
      // "fixtures but markets not enriched" is a materially different blocked
      // state and must still get its own one-time notice.
      const noFixturesState = readFixtureReportState();
      const noFixturesFlagged =
        noFixturesState.placeholderDate === today &&
        noFixturesState.placeholderReason === "no-fixtures";
      if (hasCreds && !noFixturesFlagged) {
        await sendTelegramText(
          env.TELEGRAM_BOT_TOKEN as string,
          env.TELEGRAM_CHAT_ID as string,
          `ORACLE — no SportyBet fixtures found for ${today}.${dataHealthLine ? `\n${dataHealthLine}` : ""}`
        );
      }
      if (!noFixturesFlagged) {
        writeHeartbeat("fixtureReportPlaceholder", { date: today, reason: "no-fixtures" });
      }
      return;
    }
    if (result.marketsEmpty) {
      // Markets depth not yet enriched — the report cron raced the scrape's
      // allMarkets pass (the historical cause of header-only "Markets" sheets).
      // [2026-08-05, HTML-report fix] Previously this returned early and
      // blocked the ENTIRE report (HTML + fixtures + markets) from being sent,
      // so on a day when the allMarkets pass lagged, the HTML report never
      // reached Telegram at all. The HTML page and fixtures spreadsheet are
      // still valuable without full market depth — only the markets files are
      // deferred. We send the HTML + fixtures now, skip the markets files, and
      // let the hourly heartbeat retry deliver the markets files once enriched.
      process.stderr.write(
        `[fixture-report] WARN allMarkets not yet enriched for ${today} (${result.fixtureCount} fixtures) — sending HTML + fixtures, deferring markets files; hourly retry will deliver them once enriched\n`
      );
      const marketsEmptyState = readFixtureReportState();
      const marketsEmptyFlagged =
        marketsEmptyState.placeholderDate === today &&
        marketsEmptyState.placeholderReason === "markets-empty";
      if (hasCreds && !marketsEmptyFlagged) {
        await sendTelegramText(
          env.TELEGRAM_BOT_TOKEN as string,
          env.TELEGRAM_CHAT_ID as string,
          `ORACLE — ${today} markets depth not yet enriched — sending HTML + fixtures now, markets files will follow once ready.${dataHealthLine ? `\n${dataHealthLine}` : ""}`
        );
      }
      if (!marketsEmptyFlagged) {
        writeHeartbeat("fixtureReportPlaceholder", { date: today, reason: "markets-empty" });
      }
      // [2026-08-21, single-file delivery] Send ONLY the HTML page — the owner
      // no longer wants spreadsheets on Telegram. The hourly retry
      // (checkHeartbeatFreshness) will re-enter sendDailyFixtureReport once
      // markets are enriched and deliver the enriched HTML then.
      if (hasCreds) {
        // [2026-08-22 HTML-split] Deliver every part — usually one; an
        // oversized page arrives as -part{i}of{n} files under the 50MB cap.
        let partsSent = 0;
        for (let i = 0; i < result.htmlPartPaths.length; i++) {
          const partSuffix =
            result.htmlPartPaths.length > 1
              ? ` [file ${i + 1}/${result.htmlPartPaths.length}]`
              : "";
          const sent = await sendTelegramDocument(
            env.TELEGRAM_BOT_TOKEN as string,
            env.TELEGRAM_CHAT_ID as string,
            result.htmlPartPaths[i] as string,
            `ORACLE fixtures & markets (open in browser — tap a fixture to expand its markets) — ${today} (${result.fixtureCount} fixtures)${partSuffix} [markets pending]\n${formatXgCoverageNote(result.xgCoverage)}${dataHealthLine ? `\n${dataHealthLine}` : ""}${result.slateGreenFlagProfile ? `\n${result.slateGreenFlagProfile}` : ""}`,
            { deliveryDate: today, ledgerRoot: ROOT }
          );
          if (sent) partsSent++;
        }
        if (partsSent === result.htmlPartPaths.length) {
          process.stdout.write(`[fixture-report] delivered HTML for ${today} — markets deferred\n`);
        } else {
          process.stderr.write(
            `[fixture-report] WARN HTML delivery failed for ${today} (${partsSent}/${result.htmlPartPaths.length})\n`
          );
          // [2026-12-03..05] Same credential alarm on the workbook fallback: this
          // branch is the only path a day takes when no engine pipeline ran, so a
          // revoked token would otherwise stay silent here too (deduped per date).
          await alertTelegramCredentialFailure({
            date: today,
            botToken: env.TELEGRAM_BOT_TOKEN,
            env: { ...env, ...process.env } as Record<string, string | undefined>,
          });
        }
      } else {
        process.stderr.write(
          `[fixture-report] WARN Telegram creds missing — HTML on disk at ${result.htmlPagePath}, not delivered\n`
        );
      }
      return;
    }
    // [2026-08-21, single-file delivery] The ONE daily Telegram file is the
    // consolidated HTML report (owner rule: no more spreadsheets on Telegram).
    // The xlsx workbooks are still written to disk (LLM feed / debug) but are
    // never sent.
    const allPaths = [...result.htmlPartPaths, result.fixturesPath, ...result.marketsPaths];
    for (const p of allPaths) {
      const kb = Math.round(statSync(p).size / 1024);
      process.stdout.write(`[fixture-report] wrote ${p} (${kb}KB)\n`);
    }

    // Top-39 value-picks summary + Top-5 Bankers for the Telegram caption
    // (Phase F + issue #3). Fail-open: any error (or missing index) yields an
    // empty string and the caption still sends — the summary is a bonus line,
    // never a blocker.
    let topPicksSummary = "";
    let topBankersSummary = "";
    try {
      const index = await loadSportyBetIndex(today);
      if (index?.events.length) {
        // [2026-08-25 engine-consolidation, owner mandate #5/#9] The caption
        // summary now consumes THE SINGLE ENGINE slate — no parallel
        // summarizeGreenFlags/rankBetCandidates path. selectedTop39 rows adapt
        // onto the BetCandidate shape so summarizeTopPicks/buildTopBankers keep
        // working unchanged.
        // [2026-10-04 P8] Through the engine facade (display-only, ts mode — the
        // caption summary has no engine inputs file; the DELIVERED board is the
        // one runTop39Pipeline decides under ORACLE_ENGINE).
        // [2026-10-04] Describe the board that SHIPPED, not a fresh re-run. A
        // re-run at send time is a different board: kickoff gates move, prices
        // drift, and after cutover it is a different engine entirely. The
        // pipeline's artifact is the decided board, so it wins when present;
        // the live re-run remains for intraday sends before delivery.
        const shipped = loadShippedSlate(ROOT, today);
        process.stdout.write(
          `[fixture-report] caption summary source: ${shipped.source} (${shipped.reason}` +
            (shipped.decidedBy ? `, decided by ${shipped.decidedBy}` : ``) +
            `)\n`
        );
        // The artifact's rows are the pipeline's decided candidates, with a few
        // key names that differ between the TS and Python paths. The typed
        // adapter maps both, leaves stake-0 Supported rows out of the picks
        // (context, not bets), and drops a row it cannot describe (no home/away/
        // odds/EV/p) rather than inventing a number — every drop is logged.
        let gapManifest: Array<Record<string, unknown>> = shipped.gapManifest;
        let adapted: BetCandidate[];
        // Python-decided boards: the engine already chose its bankers and their
        // stake (flat 0.5%), so the caption quotes those rows as decided instead
        // of letting buildTopBankers re-class them L/X at 3-5%.
        let pythonBankers: string | null = null;
        if (shipped.source === "artifact") {
          const a = adaptShippedRows(shipped.rows);
          const dropped = Object.entries(a.dropped);
          if (dropped.length > 0) {
            const n = dropped.reduce((t, [, c]) => t + c, 0);
            process.stdout.write(
              `[fixture-report] caption adapter dropped ${n} row(s): ` +
                `${dropped.map(([why, c]) => `${why}=${c}`).join(", ")}\n`
            );
          }
          adapted = a.bets;
          if (shipped.decidedBy === "python") pythonBankers = formatShippedBankers(shipped.rows);
        } else {
          const live = await runDisplaySlate({ date: today, root: ROOT });
          gapManifest = live.gapManifest as Array<Record<string, unknown>>;
          adapted = live.selectedTop39.map((c) => ({
            home: c.home,
            away: c.away,
            league: c.league,
            kickoffUtc: c.kickoffUtc,
            market: c.market,
            bookOdds: c.bookOdds,
            modelProb: c.modelProb,
            marketProb: c.bookProb,
            ev: c.ev,
            edge: c.edge,
            flagCount: c.flagCount,
            flags: c.flags,
            dqs: c.dqs,
            consensus: c.consensus,
            reason: c.rationale,
          }));
        }
        topPicksSummary = summarizeTopPicks(adapted);
        // Output B — Top 5 Bankers (issue #1/#3): the five highest-conviction
        // picks from Output A, each with EV/flag-count/DQS and an L/X stake
        // class. Sent alongside the report content per the owner's request.
        topBankersSummary = pythonBankers ?? formatTopBankers(buildTopBankers(adapted));
        // [Phase 5 hybrid flow] Surface the engine's gap manifest so the
        // second-pass gap-fill (07:00 stats job) knows which inputs were
        // missing for today's fixtures. Log-only here — fail-open summary.
        if (gapManifest.length > 0) {
          process.stdout.write(
            `[fixture-report] gap manifest: ${gapManifest.length} fixture(s) with missing inputs ` +
              `(top gaps: ${[...new Set(gapManifest.flatMap((g) => g.missing))].slice(0, 5).join(", ")})\n`
          );
        }
      }
    } catch {
      topPicksSummary = "";
      topBankersSummary = "";
    }

    if (hasCreds) {
      // [2026-08-22 HTML-split] The consolidated HTML may exceed Telegram's
      // 50MB sendDocument limit on a fully-enriched slate (confirmed live:
      // 50MB sendDocument cap; 59 MB was the rejected file, not the limit). htmlPartPaths is [page] when it fits, else the
      // fixture-boundary part files — each delivered with its own caption.
      const total = result.htmlPartPaths.length;
      // Track actual delivery outcome — sendTelegramDocument reports
      // success/failure so the "delivered" log and heartbeat stay honest.
      let succeeded = 0;
      for (let i = 0; i < total; i++) {
        const partSuffix = total > 1 ? ` [file ${i + 1}/${total}]` : "";
        if (
          await sendTelegramDocument(
            env.TELEGRAM_BOT_TOKEN as string,
            env.TELEGRAM_CHAT_ID as string,
            result.htmlPartPaths[i] as string,
            truncateCaption(
              `ORACLE fixtures & markets (open in browser — tap a fixture to expand its markets) — ${today} (${result.fixtureCount} fixtures)${partSuffix}\n${formatXgCoverageNote(result.xgCoverage)}${dataHealthLine ? `\n${dataHealthLine}` : ""}${result.slateGreenFlagProfile ? `\n${result.slateGreenFlagProfile}` : ""}${i === 0 && topPicksSummary ? `\n${topPicksSummary}` : ""}${i === 0 && topBankersSummary ? `\n\n${topBankersSummary}` : ""}`
            ),
            { deliveryDate: today, ledgerRoot: ROOT }
          )
        ) {
          succeeded++;
        }
      }
      if (total > 0 && succeeded === total) {
        process.stdout.write(
          `[fixture-report] delivered ${total} file(s) to Telegram in ${Date.now() - startedAt.getTime()}ms\n`
        );
        writeHeartbeat("fixtureReportDelivered", { date: today });
      } else {
        // Don't stamp fixtureReportDelivered. index.ts's hourly follow-up
        // (checkHeartbeatFreshness) only re-triggers sendDailyFixtureReport
        // when placeholderDate === today && deliveredDate !== today — it does
        // not read `reason`, so reusing the placeholder stamp here (same as
        // the blocked branches above) is what actually wires a delivery
        // failure into that existing hourly retry, instead of leaving the
        // report undelivered for the rest of the day.
        process.stderr.write(
          `[fixture-report] WARN ${total - succeeded}/${total} file(s) failed to deliver to Telegram for ${today}\n`
        );
        writeHeartbeat("fixtureReportPlaceholder", { date: today, reason: "delivery-failed" });
      }
      // [owner 2026-11-29] HTML 2 board: the second daily document (story-to-market selections with rationale).
      // Its own ledger slot (date-scoped, write-once); a failure here never touches the canonical delivery.
      const board2 = await deliverStoryBoard({
        date: today,
        root: ROOT,
        token: env.TELEGRAM_BOT_TOKEN as string,
        chatId: env.TELEGRAM_CHAT_ID as string,
        forceRedelivery: opts.forceRedeliver === true,
        redeliveryReason: opts.redeliveryReason ?? null,
      });
      process.stdout.write(`[story-board] ${board2.status}: ${board2.detail}\n`);
    } else {
      // Was a silent skip — now explicit so an unconfigured box is obvious in logs.
      process.stderr.write(
        `[fixture-report] WARN Telegram creds missing — spreadsheets on disk at ${allPaths.join(", ")}, not delivered\n`
      );
    }
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    process.stderr.write(`[fixture-report] FAILED — ${msg}\n`);
    // Best-effort failure ping so a delivery failure is visible in the chat, not
    // just buried in service logs.
    if (hasCreds) {
      await sendTelegramText(
        env.TELEGRAM_BOT_TOKEN as string,
        env.TELEGRAM_CHAT_ID as string,
        `ORACLE — daily fixture report FAILED for ${today}: ${msg}`
      ).catch(() => {});
    }
  } finally {
    // [2026-10-03 review] Release only if this run still owns the lease.
    if (fixtureReportRunId === myRunId) fixtureReportInFlight = false;
    // [2026-10-09] Every exit path above (delivered guard, harness-fail,
    // QC/caption gate, success, throw) funnels through here, so the
    // cross-process lock can never outlive the run it is guarding.
    releaseRunLock(reportLock.handle);
  }
}

// ── Weekly Kaggle dataset refresh (Saturday 03:00 UTC) ────────────────────────

// [2026-07-16, silent-failure-logging fix] Returns the outcome (not just
// void) so runWeeklyKaggleRefresh can tally pass/fail across the whole chain
// instead of a failure only being visible by grepping this one step's own
// log lines — a partial weekly failure (e.g. squad-availability) previously
// had no chain-level signal at all.
function runKaggleTool(
  label: string,
  scriptName: string,
  args: string[] = []
): Promise<{ label: string; ok: boolean }> {
  const python = PYTHON_BIN;
  const script = join(ROOT, "tools", scriptName);
  const start = Date.now();
  process.stdout.write(`[kaggle-refresh] ${label}: starting\n`);
  return runPythonScript(python, script, args, { cwd: ROOT }).then(({ err, stdout, stderr }) => {
    if (stdout) process.stdout.write(stdout);
    if (stderr) process.stderr.write(stderr);
    const elapsed = ((Date.now() - start) / 1000).toFixed(1);
    if (err) {
      process.stderr.write(
        `[kaggle-refresh] ${label}: FAILED after ${elapsed}s — ${err.message}\n`
      );
      return { label, ok: false };
    }
    process.stdout.write(`[kaggle-refresh] ${label}: done in ${elapsed}s\n`);
    return { label, ok: true };
  });
}

export async function runWeeklyKaggleRefresh(): Promise<void> {
  const credPath =
    process.platform === "win32"
      ? join(process.env.USERPROFILE ?? "", ".kaggle", "kaggle.json")
      : join(process.env.HOME ?? "", ".kaggle", "kaggle.json");
  // [2026-07-17] KAGGLE_API_TOKEN is the modern kaggle-package (2.2.1+,
  // kagglesdk) auth path — verified working via a live `kaggle datasets
  // list` call — checked alongside the legacy KAGGLE_USERNAME/KAGGLE_KEY
  // pair so this warning doesn't falsely claim "no credentials" once the
  // token is configured (it previously only recognized the legacy pair).
  const hasEnvAuth =
    (Boolean(process.env.KAGGLE_USERNAME) && Boolean(process.env.KAGGLE_KEY)) ||
    Boolean(process.env.KAGGLE_API_TOKEN);
  if (!existsSync(credPath) && !hasEnvAuth) {
    const msg = `[kaggle-refresh] no Kaggle credentials found (checked ${credPath}, KAGGLE_USERNAME/KAGGLE_KEY, and KAGGLE_API_TOKEN) — downloads will fail`;
    // [Audit 2026] ORACLE_KAGGLE_STRICT=1 promotes this from a WARNING to a hard
    // failure: when the weekly refresh is scheduled but creds are absent, every
    // run silently produced 0 useful downloads while logging "9/9 ok" (the tools
    // exit 0 even when Kaggle rejects them). Strict mode makes the misconfiguration
    // impossible to miss. Default remains warn for local/dev runs.
    if (process.env.ORACLE_KAGGLE_STRICT === "1") {
      throw new Error(msg);
    }
    process.stderr.write(`[kaggle-refresh] WARNING: ${msg}\n`);
  }

  process.stdout.write("[kaggle-refresh] === weekly refresh start ===\n");
  const wall = Date.now();
  const results: { label: string; ok: boolean }[] = [];

  // [2026-10-21] THE MISSING DOWNLOAD STEP. Every tool below reads
  // `.tmp/kaggle/…` and degrades to a named skip when the dataset is absent —
  // and nothing in this repo ever downloaded one, so `.tmp/kaggle/` was simply
  // missing on this box and the whole chain logged "N/N ok" over empty data
  // (availability_features.csv sat at its 2026-06-10 file for 133 days while
  // gapfill_daily.py printed "skipped:Kaggle player-scores not downloaded").
  // kaggle_fetch.py fetches ONLY the files the tools read (-f per file, not the
  // full ~800 MB dataset), exits 1 when a required file is still missing after
  // the attempt, and skips anything still inside its own cadence window — so
  // this step is idempotent and cheap on a healthy Saturday.
  results.push(
    await runKaggleTool("kaggle-download", "kaggle_fetch.py", [
      "--datasets",
      // [2026-10-21 owner decision] beat-the-bookie was added: the next step
      // (odds_timeseries) already reads .tmp/kaggle/beat-the-bookie, so without
      // the download the line-movement features were always absent. No fotmob
      // key: FotMob is live-HTTP (/api/data/), refreshed by runFotmobXgRefresh
      // at 02:00 WAT — it has no Kaggle slug and no download step.
      "player-scores,xg-ppda,beat-the-bookie",
    ])
  );

  results.push(
    await runKaggleTool("odds_timeseries", "fetch_odds_timeseries.py", [
      "--btb-dir",
      ".tmp/kaggle/beat-the-bookie",
      "--ah-dir",
      ".tmp/kaggle/ah-odds",
    ])
  );
  results.push(await runKaggleTool("spi", "fetch_spi.py"));
  results.push(await runKaggleTool("fbref", "fetch_fbref.py"));
  results.push(
    await runKaggleTool("transfermarkt", "fetch_transfermarkt.py", [
      "--player-scores-dir",
      ".tmp/kaggle/player-scores",
    ])
  );
  // PR-25: match-day squad availability (availIdxHome/Away, keyPlayerHome/Away
  // → the Wave-2 availability→λ multipliers) derived from the SAME
  // player-scores snapshot fetch_transfermarkt just refreshed above — MUST run
  // after it, same dependency fetch_squad_availability.py's own docstring
  // documents. Previously only ran from a daily acquire_daily.py call gated
  // behind ORACLE_FETCH_SQUAD_AVAILABILITY=on (default off, so it never ran in
  // production — availability_features.csv sat stale for weeks). The
  // underlying Kaggle dataset only changes weekly anyway, so re-deriving it
  // daily would just be redundant CPU/IO for a byte-identical result between
  // Saturdays — the weekly cadence is the correct one, not just the cheap one.
  // No env flag here, matching every other unconditional fetcher in this list.
  results.push(
    await runKaggleTool("squad-availability", "fetch_squad_availability.py", [
      "--kaggle-dir",
      ".tmp/kaggle/player-scores",
    ])
  );
  // [2026-11-01] This step used to be `fetch_xg.py --kaggle-ppda-dir ...`, a flag fetch_xg.py has never
  // accepted (argparse exit 2), so the "xg" step FAILED on every run while the downloaded xg-ppda file
  // (understat_per_game.csv) was never processed. fetch_xg.py already runs every day inside gapfill_daily;
  // the Kaggle file is read by fetch_ppda.py, which is what belongs here.
  results.push(
    await runKaggleTool("ppda", "fetch_ppda.py", ["--kaggle-dir", ".tmp/kaggle/xg-ppda"])
  );
  // build_xg_table MUST run AFTER both fetch_fbref (adds xG columns) and fetch_xg
  // (Understat per-match CSVs) — it merges both into the rolling team-xG prior,
  // Understat winning on collisions, FBref extending coverage to WC/Brazil/etc.
  results.push(await runKaggleTool("xg-table", "build_xg_table.py"));
  // Static venue table for the travel-friction + altitude engine features.
  results.push(await runKaggleTool("travel", "fetch_travel.py"));
  // PR-21: catalog freshness — --diff-only means the committed
  // catalog.generated.ts is read for the diff baseline but never overwritten
  // (a real catalog regeneration is still a hand-reviewed, separate step);
  // --json-out writes the newly-observed entries for the runtime overlay
  // (ORACLE_CATALOG_OVERLAY=on, apps/worker/src/catalogOverlay.ts) to pick
  // up next process start. Advisory — always runs, independent of that flag.
  results.push(
    await runKaggleTool("catalog-diff", "build_market_catalog.py", [
      "--in",
      ".tmp/fixtures/sportybet_today.json",
      "--out",
      "packages/engine/src/markets/catalog.generated.ts",
      "--diff-only",
      "--json-out",
      MARKET_CATALOG_OVERLAY_PATH,
    ])
  );

  const total = ((Date.now() - wall) / 1000).toFixed(1);
  const failed = results.filter((r) => !r.ok).map((r) => r.label);
  const okCount = results.length - failed.length;
  const tally =
    failed.length > 0
      ? `${okCount}/${results.length} ok — FAILED: ${failed.join(", ")}`
      : `${okCount}/${results.length} ok`;
  process.stdout.write(`[kaggle-refresh] === weekly refresh complete in ${total}s: ${tally} ===\n`);
}

// ── FotMob live-xG refresh (02:00 WAT, PR-7) ────────────────────────────────

/** Standalone, off-peak trigger for the FotMob live-xG refresh — decoupled
 *  from acquire-daily's 09:30 critical path (see the 02:00 cron registration's
 *  comment for the full BSOD-collision rationale). Shells out to
 *  acquire_daily.py --live-xg-refresh, which reads the on-disk sidecar for
 *  team names rather than re-scraping. Same non-fatal execFile pattern as
 *  runKaggleTool — a failure here must never take down the worker daemon. */
export function runFotmobXgRefresh(): Promise<void> {
  const python = PYTHON_BIN;
  const script = join(ROOT, "tools", "acquire_daily.py");
  const start = Date.now();
  return runPythonScript(python, script, ["--live-xg-refresh"], { cwd: ROOT }).then(
    ({ err, stdout, stderr }) => {
      if (stdout) process.stdout.write(stdout);
      if (stderr) process.stderr.write(stderr);
      const elapsed = ((Date.now() - start) / 1000).toFixed(1);
      if (err) {
        process.stderr.write(`[fotmob-xg-refresh] FAILED after ${elapsed}s — ${err.message}\n`);
      } else {
        process.stdout.write(`[fotmob-xg-refresh] done in ${elapsed}s\n`);
      }
    }
  );
}

// ── Daily catalog-diff refresh (09:50 WAT, [2026-09-10 data-health]) ────────

/** Daily catalog-diff refresh — the overlay artifact
 *  (MARKET_CATALOG_OVERLAY_PATH) previously only updated inside the weekly
 *  kaggle-refresh chain (Sat 04:00), and that chain's run was swallowed by the
 *  worker's crash-loop, leaving the health line at "catalog-overlay 3 (4.9d
 *  old)". The diff is cheap (reads the on-disk sidecar, writes --json-out
 *  even when the diff is empty) so it now runs DAILY after the 09:30
 *  acquisition lands. Same non-fatal execFile pattern as runFotmobXgRefresh —
 *  a failure here must never take down the worker daemon. */
export function runCatalogDiffRefresh(): Promise<void> {
  const python = PYTHON_BIN;
  const script = join(ROOT, "tools", "build_market_catalog.py");
  const start = Date.now();
  return runPythonScript(
    python,
    script,
    [
      "--in",
      ".tmp/fixtures/sportybet_today.json",
      "--out",
      "packages/engine/src/markets/catalog.generated.ts",
      "--diff-only",
      "--json-out",
      MARKET_CATALOG_OVERLAY_PATH,
    ],
    { cwd: ROOT }
  ).then(({ err, stdout, stderr }) => {
    if (stdout) process.stdout.write(stdout);
    if (stderr) process.stderr.write(stderr);
    const elapsed = ((Date.now() - start) / 1000).toFixed(1);
    if (err) {
      process.stderr.write(`[catalog-diff] FAILED after ${elapsed}s — ${err.message}\n`);
    } else {
      process.stdout.write(`[catalog-diff] done in ${elapsed}s\n`);
    }
  });
}

// ── Sharp-reference fair-price capture — sharp_fair_at_pick (P1-4, Wave 2) ──
// fetchSharpFairPrice's capture PRIMITIVE for the moment a pick's price is
// first known. NOT wired into the real decision path from this file — the
// place a pick's price actually first gets recorded is
// packages/engine/src/batch/index.ts (AnalysisRecord creation) via
// apps/worker/src/dailyBatch.ts, both owned by other concurrent Wave-2
// workstreams and explicitly off-limits to WS2-C (see this workstream's task
// brief). This function is the ready-to-call capture primitive those call
// sites should invoke once a pick's {fixtureId, home, away, league, kickoff,
// market, side, pickOdds} is known — callers MUST treat it as fire-and-forget
// (`void captureSharpFairAtPick(pick)`, never an inline blocking await in a
// per-fixture decision loop) since fetchSharpFairPrice's subprocess call can
// take several seconds on the AI-Mode fallback tier. Fail-open: any sharp-
// feed miss still persists a record with sharp_fair_at_pick:null,
// source:"unavailable" — the pick itself is never blocked or delayed by this
// (the caller already logged/priced the pick before invoking this), and a
// persisted "unavailable" record still counts toward pick-coverage
// accounting (sharpFeed.ts's computeSharpFeedCoverage) so a genuine feed
// outage is visible in the ≥95% criterion rather than silently absent.
export interface PickDecidedForSharpCapture {
  fixtureId: string;
  home: string;
  away: string;
  league: string;
  kickoff: string;
  market: string;
  side: string;
  pickOdds: number;
}

export async function captureSharpFairAtPick(pick: PickDecidedForSharpCapture): Promise<void> {
  const storage = new MemoryAdapter(STORE_PATH);
  const now = new Date().toISOString();

  let fair: { fair: number; source: string } | null = null;
  try {
    fair = await fetchSharpFairPrice(pick.fixtureId, pick.market, pick.side, {
      home: pick.home,
      away: pick.away,
      league: pick.league,
      kickoff: pick.kickoff,
      sportKey: LEAGUE_TO_SPORT[pick.league],
      oddsApiKey: config.oddsApiKey,
    });
  } catch {
    fair = null; // belt-and-braces — fetchSharpFairPrice already fails open
  }

  const record: SharpOddsRecord = {
    id: sharpOddsRecordId(pick.fixtureId, pick.market, pick.side),
    fixtureKey: pick.fixtureId,
    market: pick.market,
    side: pick.side,
    pick_odds: pick.pickOdds,
    sharp_fair_at_pick: fair?.fair ?? null,
    sharp_fair_at_close: null,
    source: fair?.source ?? "unavailable",
    capturedAt: now,
  };

  try {
    await storage.upsertBulk(
      SHARP_ODDS_STORAGE_KEY,
      [record as unknown as Record<string, unknown>],
      "id"
    );
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    process.stderr.write(
      `[sharp-odds] failed to persist sharp_fair_at_pick for ${pick.fixtureId}: ${msg}\n`
    );
  }
}

// ── T-30m closing-odds sweep (every 5 min, PR-8a) ────────────────────────────
// Persisted-state, periodically-swept design (not an in-memory setTimeout per
// fixture): restart-safe by construction — every tick re-reads AnalysisRecords
// + closingOddsSnapshots from storage and re-derives "who's due" fresh, so a
// Servy-triggered restart mid-window just means the next tick (<=5min later)
// still catches any fixture still inside the 25-35min band. See the
// checkCrashLoopOnStartup comment (index.ts) for why in-memory timers can't be
// trusted on this box (11 restarts observed in ~13min once).

/** Odds-only, no-Playwright per-fixture re-scrape via closing_odds_snapshot.py
 *  — one batched process invocation per tick covering every due fixture, not
 *  one spawn per fixture. Same non-fatal execFile pattern as the other fetch
 *  tiers: a failure degrades to an empty result, never throws. */
function fetchClosingOddsSnapshot(
  eventIds: string[]
): Promise<Record<string, Record<string, unknown>>> {
  if (eventIds.length === 0) return Promise.resolve({});
  const python = PYTHON_BIN;
  const script = join(ROOT, "tools", "closing_odds_snapshot.py");
  return runPythonScript(python, script, eventIds, { cwd: ROOT }).then(
    ({ err, stdout, stderr }) => {
      if (stderr) process.stderr.write(stderr);
      if (err) {
        process.stderr.write(`[closing-odds] snapshot fetch FAILED — ${err.message}\n`);
        return {};
      }
      try {
        return JSON.parse(stdout.trim()) as Record<string, Record<string, unknown>>;
      } catch {
        process.stderr.write("[closing-odds] snapshot fetch: unparseable stdout\n");
        return {};
      }
    }
  );
}

/** sharp_fair_at_close capture (P1-4, Wave 2) — rides the same 25-35min
 *  pre-kickoff tick as the SportyBet odds-only snapshot above, but is fully
 *  independent: its own storage key (SHARP_ODDS_STORAGE_KEY), its own dedup
 *  set, and it never touches closingOddsSnapshots. A fixture only advances
 *  here if it already has a sharp_fair_at_pick record to attach the close
 *  price to (see captureSharpFairAtPick) — nothing to do otherwise. Never
 *  throws: any per-fixture fetchSharpFairPrice miss just leaves that record
 *  without a close price for this tick, retried automatically next tick like
 *  every other step in this sweep. */
async function sweepSharpFairAtClose(
  storage: MemoryAdapter,
  candidates: SharpSweepCandidate[],
  now: Date
): Promise<void> {
  if (candidates.length === 0) return;

  const existing = (await storage.get<SharpOddsRecord[]>(SHARP_ODDS_STORAGE_KEY)) ?? [];
  if (existing.length === 0) return; // nothing captured at pick-time yet — nothing to close out

  const byId = new Map(existing.map((r) => [sharpOddsRecordId(r.fixtureKey, r.market, r.side), r]));
  const alreadyClosed = new Set(
    existing.filter((r) => r.sharp_fair_at_close != null).map((r) => r.fixtureKey)
  );

  const due = selectDueSharpFixtures(candidates, alreadyClosed, now);
  if (due.length === 0) return;

  let captured = 0;
  for (const f of due) {
    const record = byId.get(sharpOddsRecordId(f.fixtureId, f.market, f.side));
    if (!record) continue; // no at-pick capture exists for this exact market/side

    let result: { fair: number; source: string } | null = null;
    try {
      result = await fetchSharpFairPrice(f.fixtureId, f.market, f.side, {
        home: f.home,
        away: f.away,
        league: f.league,
        kickoff: f.kickoff,
        sportKey: f.league ? LEAGUE_TO_SPORT[f.league] : undefined,
        oddsApiKey: config.oddsApiKey,
      });
    } catch {
      result = null; // belt-and-braces — fetchSharpFairPrice already fails open
    }
    if (!result) continue;

    record.sharp_fair_at_close = result.fair;
    record.sharp_fair_at_close_source = result.source;
    record.closeCapturedAt = now.toISOString();
    captured++;
  }

  if (captured > 0) {
    await storage.set(SHARP_ODDS_STORAGE_KEY, existing);
    process.stdout.write(
      `[sharp-odds] captured sharp_fair_at_close for ${captured}/${due.length} due fixture(s)\n`
    );
  }
}

/** [2026-09-20 CLV revival — A1] Sidecar-derived sweep candidates. The old
 *  STORAGE_KEYS.analysisRecords feed was a shelf the unified-batch pipeline
 *  never wrote (frozen 2026-08-22), so `candidates` was empty every tick and
 *  ZERO closing snapshots were ever persisted. Candidates now come from the
 *  live sidecar index this module already produces. analysedAt = the sidecar's
 *  own `scraped_at` stamp (cheap first-2KB read of the 33MB JSON), so the
 *  "latest wins" rerun-dedup compares scrape generations, not clock ticks. */
function readSidecarScrapedAt(): string {
  try {
    const fd = openSync(SPORTYBET_SIDECAR_PATH, "r");
    try {
      const buf = Buffer.alloc(2048);
      const read = readSync(fd, buf, 0, buf.length, 0);
      const m = /"scraped_at"\s*:\s*"([^"]+)"/.exec(buf.toString("utf8", 0, read));
      if (m && !Number.isNaN(Date.parse(m[1]))) return m[1];
    } finally {
      closeSync(fd);
    }
  } catch {
    /* fall through to epoch */
  }
  return new Date(0).toISOString();
}

async function loadSweepCandidates(today: string): Promise<SweepCandidate[]> {
  const scrapedAt = readSidecarScrapedAt();
  const index = await loadSportyBetIndex(today);
  if (!index) return [];
  const candidates: SweepCandidate[] = [];
  for (const e of index.events) {
    const kickoff = e.kickoff_utc ?? "";
    if (!kickoff) continue;
    candidates.push({
      // Name-based identity (NOT the sr: id): the same key the closing-snapshot
      // store dedupes on AND the pair grammar buildClvLedger's byPair join
      // expects ("Home|Away"). The SportyBet sr: id is resolved separately at
      // fetch time via findSportyBetEventId and stored as the snapshot's
      // eventId for exact odds lookups.
      fixtureId: `${e.home}|${e.away}`,
      home: e.home,
      away: e.away,
      kickoff,
      analysedAt: scrapedAt,
    });
  }
  return candidates;
}

/** The sharp-close sweep needs market/side/pickOdds to re-price; the sidecar
 *  candidate path doesn't carry a deterministic top pick, so those stay
 *  undefined and selectDueSharpFixtures drops them (documented no-op — never
 *  throws). Kept as a named mapper so the call site stays honest. */
function sharpCandidatesFromSweep(candidates: SweepCandidate[]): SharpSweepCandidate[] {
  return candidates.map((c) => ({
    fixtureId: c.fixtureId,
    home: c.home,
    away: c.away,
    kickoff: c.kickoff,
    analysedAt: c.analysedAt,
  }));
}

/** One sweep tick: find today's/yesterday's analysed fixtures currently 25-35
 *  min from kickoff that don't already have a snapshot, resolve their
 *  SportyBet eventId via today's sidecar index, batch-fetch odds-only, and
 *  upsert the results keyed by fixtureId. Never throws — every step degrades
 *  to "try again next tick" rather than aborting the cron daemon.
 *
 *  Also runs the independent sharp_fair_at_close sweep (P1-4, Wave 2) —
 *  see sweepSharpFairAtClose above — before the SportyBet-specific steps
 *  below have a chance to early-return, so a fixture with nothing new for
 *  the SportyBet snapshot (already captured, no eventId, etc.) still gets a
 *  sharp-close attempt. */
async function legacyClosingOddsSweep(): Promise<void> {
  const storage = new MemoryAdapter(STORE_PATH);
  const today = watDateString();

  // [2026-10-21 CLV staleness] A re-price re-render rewrites the delivered board
  // without a closing-odds snapshot, so the ledger's `picks` denominator went stale
  // (6 on a 5-pick delivered board). Rebuild it whenever the board is newer.
  await refreshClvLedgerIfBoardChanged(today);

  const candidates = await loadSweepCandidates(today);
  if (candidates.length === 0) {
    // A1 alarm: an empty candidate feed while the sidecar HAS events is the
    // stale-feed signature that hid the outage for 27 days.
    try {
      const idx = await loadSportyBetIndex(today);
      const sidecarEvents = idx?.events.length ?? 0;
      if (sidecarEvents > 0) {
        process.stderr.write(
          `[closing-odds] WARN ${sidecarEvents} sidecar event(s) but 0 sweep candidates — kickoffs missing from the sidecar (stale-feed alarm)\n`
        );
      }
    } catch {
      /* index load failure already logged upstream */
    }
    process.stdout.write("[closing-odds] tick: candidates=0 due=0 snapshotted=0\n");
    return;
  }
  const inWindow = candidates.filter((c) => {
    const m = minutesToKickoff(c.kickoff, new Date());
    return Number.isFinite(m) && m >= 0 && m <= 60;
  });
  process.stdout.write(
    `[closing-odds] tick: candidates=${candidates.length} inWindow(<=60m)=${inWindow.length}\n`
  );

  await sweepSharpFairAtClose(storage, sharpCandidatesFromSweep(candidates), new Date());

  const existingSnapshots =
    (await storage.get<ClosingOddsSnapshot[]>(STORAGE_KEYS.closingOddsSnapshots)) ?? [];
  const alreadySnapshotted = new Set(existingSnapshots.map((s) => s.fixtureId));

  const due = selectDueFixtures(candidates, alreadySnapshotted, new Date());
  if (due.length === 0) {
    process.stdout.write("[closing-odds] tick: due=0 (none in the 25-35min window)\n");
    return;
  }

  const sportyIndex = await loadSportyBetIndex(today);
  if (!sportyIndex) {
    process.stdout.write("[closing-odds] sportybet index unavailable this tick — skipping\n");
    return;
  }

  const withEventId: Array<{ fixtureId: string; eventId: string; kickoff: string }> = [];
  for (const f of due) {
    const eventId = findSportyBetEventId(sportyIndex, f.home, f.away);
    if (eventId) withEventId.push({ fixtureId: f.fixtureId, eventId, kickoff: f.kickoff });
  }
  if (withEventId.length === 0) {
    process.stdout.write(
      `[closing-odds] ${due.length} fixture(s) due, none had a resolvable eventId\n`
    );
    return;
  }

  const results = await fetchClosingOddsSnapshot(withEventId.map((f) => f.eventId));
  const now = new Date().toISOString();
  const snapshots: ClosingOddsSnapshot[] = [];
  for (const f of withEventId) {
    const odds = results[f.eventId];
    if (!odds) continue;
    snapshots.push({
      fixtureId: f.fixtureId,
      eventId: f.eventId,
      kickoff: f.kickoff,
      snapshotAt: now,
      odds: odds as ClosingOddsSnapshot["odds"],
    });
  }
  if (snapshots.length === 0) {
    process.stdout.write(
      `[closing-odds] tick: eligible=${withEventId.length}, fetch returned 0 usable odds\n`
    );
    return;
  }

  await storage.upsertBulk(
    STORAGE_KEYS.closingOddsSnapshots,
    snapshots as unknown as Record<string, unknown>[],
    "fixtureId"
  );
  process.stdout.write(
    `[closing-odds] tick: snapshotted ${snapshots.length}/${due.length} due fixture(s)\n`
  );
  // [2026-09-20 CLV revival — A2] Closing prices now exist where the ledger can
  // see them: rebuild today's ledger so matched/meanCLV reflect post-report
  // captures instead of the one-shot 08:55 write that predated every window.
  await refreshClvLedgerFromArtifacts(today);
}

// ── [2026-10-11 L16] learning data loop (spec §16.9-§16.10) ─────────────────
// Logic + flags live in learningLoop.ts (unit-tested, dependency-free); this is the wiring.
function learningDeps(): LoopDeps {
  return {
    root: ROOT,
    python: PYTHON_BIN,
    env: { ...env, ...process.env },
    runPython: (python, script, args, opts) => runPythonScript(python, script, args, opts),
  };
}

/** The closing-odds sweep tick: the legacy T-30m parsed-market snapshot (unchanged) PLUS the
 *  capture of every scored candidate's booked-outcome price for fixtures kicking off within 20
 *  min (ORACLE_CLOSING_ODDS, default on). One cron slot, one job: the capture runs in `finally`
 *  so the legacy sweep's early returns can never skip it, and it never throws. */
export async function closingOddsSweepJob(): Promise<void> {
  try {
    await legacyClosingOddsSweep();
  } finally {
    try {
      await runMethodClosingCapture(watDateString(), learningDeps());
    } catch (err) {
      process.stderr.write(
        `[closing-odds] method capture error — ${err instanceof Error ? err.message : String(err)}\n`
      );
    }
  }
}

/** Nightly: settle EVERY analysed fixture's candidates for yesterday (and the day before, to
 *  pick up late results/closes) into .tmp/learning/outcomes.jsonl, then refit
 *  contract/method_state.json. Flag ORACLE_LEARNING_LOOP (default on). */
export async function learningLoopJob(): Promise<void> {
  const now = new Date();
  const dayBefore = watYesterdayString(new Date(now.getTime() - 86_400_000));
  const status = await runLearningLoop([watYesterdayString(now), dayBefore], learningDeps());
  process.stdout.write(`[learning] nightly loop: ${status}\n`);
  // Unattended self-check (owner-approved): verify the loop wrote what it should; alert on FAIL.
  if (status === "disabled") return;
  const date = watYesterdayString(now);
  // [stats-v1 PR 5] CLV per stats leg, rolled up per story; Telegram alert when rolling CLV < 0. Fail-open.
  try {
    const alerts = await runStatsClvStep(date, learningDeps());
    if (env.TELEGRAM_BOT_TOKEN && env.TELEGRAM_CHAT_ID) {
      for (const text of alerts) {
        await sendTelegramText(env.TELEGRAM_BOT_TOKEN, env.TELEGRAM_CHAT_ID, text);
      }
    }
  } catch (err) {
    process.stderr.write(
      `[learning] stats CLV alert error — ${err instanceof Error ? err.message : String(err)}\n`
    );
  }
  const health = await runLearningHealthCheck(date, learningDeps());
  const failing = health.failing.length ? ` (${health.failing.join(", ")})` : "";
  // [2026-10-13] The Telegram suffix names only FAIL/ERROR checks; the log line
  // above keeps every non-OK check (WARNs included) for diagnostics.
  const failed = health.failed.length ? ` (${health.failed.join(", ")})` : "";
  process.stdout.write(`[learning] health ${date}: ${health.status}${failing}\n`);
  if (
    (health.status === "FAIL" || health.status === "ERROR") &&
    env.TELEGRAM_BOT_TOKEN &&
    env.TELEGRAM_CHAT_ID
  ) {
    await sendTelegramText(
      env.TELEGRAM_BOT_TOKEN,
      env.TELEGRAM_CHAT_ID,
      `ORACLE — learning loop health ${health.status} for ${date}${failed}. See .tmp/health/learning_${date}.json.`
    );
  }
}
