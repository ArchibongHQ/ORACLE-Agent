/** [issue #2/#4] The oracle-bet-candidates delivery flow — replaces the legacy
 *  unified-batch body (runDailyBatch + runGoalsBatch) at the 09:35 WAT slot.
 *
 *  Per the owner's decisions:
 *  - Output A: Top 39 ALL-MARKETS (S/M/L/X odds-based gates, status quo).
 *  - Output B: Top 5 Bankers (L = 3-4% / X = 5% stake classes) — the only
 *    other output; Outputs C & D are dropped.
 *  - The Top 5 Bankers are sent to Telegram alongside the report content.
 *  - The same flow re-routes the punt prompts (issue #4): analyze EVERY
 *    fixture in the slip, keep all fixtures, adjust the bet market only.
 *
 *  This module is the deterministic engine path: it loads the SportyBet
 *  sidecar, runs the consensus ranker (rankBetCandidates) across the full
 *  low-variance market suite, builds Output A + Output B, and delivers via
 *  the existing notify pipeline. It does NOT invoke Claude/Cline — the
 *  ranking math is deterministic (the skill's consensus methodology). */
import { readFileSync, statSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import type { ClosingOddsSnapshot, OracleBetCandidate, OracleBetMarketSlate } from "@oracle/engine";
import { SLATE_CEILING } from "@oracle/engine";
import type { BatchSummary } from "@oracle/notify";
import { buildNotifiers, notifyAll } from "@oracle/notify";
import type { BetCandidate } from "@oracle/runtime";
import {
  buildClvLedger,
  buildTopBankers,
  type ClvPickInput,
  formatTopBankers,
  loadDailyNews,
  loadSportyBetIndex,
  runDisplaySlate,
  slateRowsToAnalysisRecords,
  teamSlug,
} from "@oracle/runtime";
import { env, STORE_PATH } from "./workerContext.js";
import { gapManifestFromSlate, persistGapManifest } from "./gapManifest.js";
import { allowPicksText, watDateString, writeHeartbeat } from "./workerUtils.js";

const __dir = dirname(fileURLToPath(import.meta.url));
const ROOT = join(__dir, "../../..");

/** Output A size — the 39 ceiling. [2026-09-24 D-4 owner ruling; superseded by R1
 *  on 2026-10-02, which sets the ceiling at 39] 39 is a CEILING, not a floor:
 *  min(39, qualifiers) best-first. Re-exports the engine's single
 *  SLATE_CEILING so the two can never drift again (the old 39-vs-50
 *  two-constant drift shipped truncated cards). */
export const OUTPUT_A_MAX = SLATE_CEILING;

/** [2026-08-21, merged-engine] The holistic layer is no longer a separate
 *  Python post-processing step. analyze_bets.py is RETIRED — its full
 *  methodology (Dixon-Coles ensemble, de-vig, DQS, gates G1–G7, A–E ranking,
 *  Occam penalty, verdict table) was ported into the Oracle Bet Market &
 *  Deterministic Engine (packages/engine/src/marketsV3/oracleBetMarketEngine.ts)
 *  and now runs IN-PROCESS via runOracleBetMarketSlate, together with the
 *  deterministic ranker it used to sit on top of. One engine, one pass, one
 *  JSON. */

/** Adapt an engine candidate onto the runtime BetCandidate shape so the
 *  existing Top-5-Bankers selector and formatters keep working unchanged. */
function toBetCandidate(c: OracleBetCandidate): BetCandidate {
  return {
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
  };
}

/** [2026-08-22 owner fix D] Load the day's news-intel rows for every team in
 *  the slate from the daily news lake (Perplexity enrichment written by
 *  acquireDailyJob's runNewsEnrichment). Sequential per-slug DuckDB reads are
 *  fine here (the news partition is small); a missing partition yields an
 *  empty map and the engine simply runs without the annotation. */
async function buildNewsByTeam(
  events: Array<{ home: string; away: string }>,
  date: string
): Promise<Map<string, Array<{ source: string; summary: string }>>> {
  const slugs = new Set<string>();
  for (const e of events) {
    slugs.add(teamSlug(e.home));
    slugs.add(teamSlug(e.away));
  }
  const byTeam = new Map<string, Array<{ source: string; summary: string }>>();
  for (const slug of slugs) {
    const rows = await loadDailyNews(date, slug);
    if (rows?.length) byTeam.set(slug, rows);
  }
  return byTeam;
}

/** Build the oracle-bet-candidates slate (Output A + Output B) from today's
 *  SportyBet sidecar via the MERGED Oracle Bet Market & Deterministic Engine
 *  (one deterministic pass — see the module header). Returns null when there
 *  are no fixtures to rank. */
export async function buildOracleBetCandidates(): Promise<{
  outputA: OracleBetCandidate[];
  outputB: ReturnType<typeof buildTopBankers>;
  slate: OracleBetMarketSlate;
  topPicksSummary: string;
  topBankersSummary: string;
  fixtureCount: number;
  /** [2026-09-12 — raw-scrape-in-HTML fix] Sidecar events verbatim. The batch no
   *  longer writes top39_final_{date}.json (2026-10-04); `runTop39Pipeline` is the
   *  sole writer and loads its own index to persist rawFixtures, so this field is
   *  for the batch's own telemetry/summary readers only. */
  index: NonNullable<Awaited<ReturnType<typeof loadSportyBetIndex>>>;
  /** [2026-10-23] The display read found NO board on disk (engine failure card).
   *  Callers must not treat this as "an analysis happened": no freshness stamp,
   *  no gap manifest. See the block above `outputA`. */
  engineFailed: boolean;
  /** The engine's own failure detail, for the log line ("" when not failed). */
  failureDetail: string;
} | null> {
  const today = watDateString();
  const index = await loadSportyBetIndex(today);
  if (!index?.events.length) {
    process.stdout.write("[oracle-bet-candidates] no SportyBet fixtures — skipping\n");
    return null;
  }

  // [2026-08-22 owner fix D; SUPERSEDED 2026-08-25 M1] News-intel is now a
  // GATING input inside the engine (DQS adjust, tier shift, GEM evidence,
  // conflicting-source NO BET) — no longer a non-gating annotation.
  const newsByTeam = await buildNewsByTeam(index.events, today);
  if (newsByTeam.size > 0) {
    process.stdout.write(
      `[oracle-bet-candidates] news-intel attached for ${newsByTeam.size} teams
`
    );
  }
  // Per-fixture news coverage summary (issue #2 visibility).
  const fixturesWithNews = index.events.filter((e) => {
    const h = newsByTeam.get(teamSlug(e.home))?.length ?? 0;
    const a = newsByTeam.get(teamSlug(e.away))?.length ?? 0;
    return h + a > 0;
  }).length;
  process.stdout.write(
    `[oracle-bet-candidates] news coverage: ${fixturesWithNews}/${index.events.length} fixtures have intel rows\n`
  );

  // [Benter/Kaunitz F7] Build the consensus reference map from the T-30m
  // closing-odds sweep snapshots so the ENGINE consumes closing-line data
  // (consensus edge gate on 1X2). Fail-open: storage unavailable => inert.
  const consensusByEvent = new Map<string, { home?: number; draw?: number; away?: number }>();
  try {
    const { MemoryAdapter } = await import("@oracle/storage");
    const { STORAGE_KEYS } = await import("@oracle/storage");
    const storage = new MemoryAdapter(STORE_PATH);
    const snaps =
      (await storage.get<ClosingOddsSnapshot[]>(STORAGE_KEYS.closingOddsSnapshots)) ?? [];
    const num = (v: unknown): number | undefined => {
      const n = typeof v === "string" ? Number(v) : typeof v === "number" ? v : NaN;
      return Number.isFinite(n) && n > 1 ? n : undefined;
    };
    for (const s of snaps) {
      const h = num(s.odds["1x2"]?.home);
      const d = num(s.odds["1x2"]?.draw);
      const a = num(s.odds["1x2"]?.away);
      if (h != null || d != null || a != null) {
        consensusByEvent.set(s.eventId, {
          ...(h != null ? { home: h } : {}),
          ...(d != null ? { draw: d } : {}),
          ...(a != null ? { away: a } : {}),
        });
      }
    }
    process.stdout.write(
      `[oracle-bet-candidates] consensus prices attached for ${consensusByEvent.size} fixture(s)\n`
    );
  } catch (err) {
    process.stderr.write(`[oracle-bet-candidates] WARN consensus attach failed: ${String(err)}\n`);
  }

  // [2026-10-04 P8] Routed through the engine facade in ts-equivalent form. This
  // second writer carries its own opts (minMarkets, Gate-12 base rates) and has
  // no engine inputs file, so it cannot delegate to runTop39Pipeline (that also
  // renders + books) and cannot run Python; the delivered board is the pipeline's.
  // [2026-10-11 W5b D20a] Display-only: the Python board the daily run wrote
  // (verifier verdicts applied), or an explicit NO-BET card. The TS engine no
  // longer decides anything, so the TS-engine inputs prepared above (news,
  // consensus, Gate-12 base rates) are not consumed here any more.
  const slate = await runDisplaySlate({ date: today });

  // [2026-10-23] `runDisplaySlate` is a DISPLAY read of the board Python wrote.
  // When there is no board on disk yet (the 06:00 chain starts the analysis
  // after this step) it returns `engineFailureSlate(...)`, which is a NO-BET card
  // with `viableCount: 0`, an empty `selectedTop39` and NO gapManifest. Treating
  // that object as a finding is how this step came to log "0 actionable of 0
  // viable" every morning and to persist an empty gap manifest over a real one
  // (285 entries on 2026-10-23). See ./gapManifest.ts for the evidence.
  const engineFailed = Boolean((slate as { engineFailure?: unknown }).engineFailure);
  const failureDetail = engineFailed
    ? String((slate as { engineFailure?: { detail?: string } }).engineFailure?.detail ?? "unknown")
    : "";

  const outputA = slate.selectedTop39;
  const outputB = buildTopBankers(outputA.map(toBetCandidate));

  const topPicksSummary = [
    `Verdict: ${slate.verdictSummary.bestSupported} (confidence ${slate.verdictSummary.confidence})`,
    `Biggest risk: ${slate.verdictSummary.biggestRisk}`,
    slate.sanityGates.note !== "clean" ? `Sanity gates: ${slate.sanityGates.note}` : "",
    slate.noBet ? "NO BET — no qualifying +EV candidates today." : "",
  ]
    .filter(Boolean)
    .join("\n");

  return {
    outputA,
    outputB,
    slate,
    engineFailed,
    failureDetail,
    topPicksSummary,
    topBankersSummary: formatTopBankers(outputB),
    fixtureCount: index.events.length,
    // [2026-09-12 — raw-scrape-in-HTML fix] The unified-batch producer must
    // persist the raw sidecar payload VERBATIM (home/away/kickoff/marketCount +
    // the full enriched detail incl. odds/allMarkets, stats, statscoverage)
    // exactly like the send-path producer (top39Pipeline.mjs) does — without
    // it the rendered HTML ships ZERO per-fixture raw-detail sections and the
    // QC check degrades to an empty-vacuous pass.
    index,
  };
}

/** Path of today's machine-readable Top-39 candidate JSON. `dir` is injectable
 *  for tests; production always uses the repo's .tmp. */
export function top39JsonPath(today: string, dir: string = join(ROOT, ".tmp")): string {
  return join(dir, `top39_final_${today}.json`);
}

/** [2026-09-20 CLV revival] The CLV ledger's pick universe, re-read from the
 *  day's persisted slate artifact instead of an in-memory slate. The ledger
 *  was historically written ONLY inside deliverOracleBetCandidates (report
 *  time, ~08:55 WAT) — before any T-30m closing window had opened — so every
 *  ledger since 2026-08-25 shipped matched=0. Re-reading the artifact lets the
 *  sweep (and any settle cron) rebuild the ledger AFTER closing snapshots
 *  land. Reads the normalized selectedTop39 rows (odds/kickoff mirrors of
 *  bookOdds/kickoffUtc — the renderer contract, written by `runTop39Pipeline`). */
export function readTodayClvPicks(today: string, dir: string = join(ROOT, ".tmp")): ClvPickInput[] {
  try {
    const data = JSON.parse(readFileSync(top39JsonPath(today, dir), "utf8")) as {
      selectedTop39?: Array<{
        home: string;
        away: string;
        kickoffUtc: string;
        market: string;
        bookOdds?: number;
        odds?: number;
        eventId?: string;
      }>;
    };
    const rows = data.selectedTop39 ?? [];
    const picks: ClvPickInput[] = [];
    for (const r of rows) {
      const bookOdds = r.bookOdds ?? r.odds;
      if (!r.home || !r.away || !r.kickoffUtc || !r.market || typeof bookOdds !== "number")
        continue;
      picks.push({
        home: r.home,
        away: r.away,
        kickoffUtc: r.kickoffUtc,
        market: r.market,
        bookOdds,
        ...(r.eventId ? { eventId: r.eventId } : {}),
      });
    }
    return picks;
  } catch {
    return [];
  }
}

/** Deliver the oracle-bet-candidates slate via the notify pipeline (Telegram
 *  + any configured channels). The Top 5 Bankers ride the summary's
 *  sanityNote (the existing free-text field, rendered verbatim by
 *  formatSummaryText/Html) so they appear alongside the report content.
 *
 *  [2026-10-04] This function NO LONGER WRITES `.tmp/top39_final_{date}.json`.
 *
 *  It used to, which made it a SECOND writer of a file `runTop39Pipeline` also
 *  writes — in the same run, moments apart. `runUnifiedBatchOnce` awaits this
 *  function and then fires `afterBatch` = `sendDailyFixtureReport`, which runs
 *  the pipeline. So every morning the batch's board was built, written, and then
 *  unconditionally overwritten before anything could read it. Two consequences
 *  beyond the wasted work:
 *
 *    - The two payloads were NOT equivalent. This one shipped `selectedTop39`
 *      with `odds` / `kickoff` / `stakePct` aliases bolted on, and none of
 *      `slipPolicy`, `bookingCodes`, `validationHarness`, `webGate` or
 *      `kickoffGate`. The pipeline's is the superset. Whichever ran last decided
 *      the file, so the artifact's contents depended on statement order rather
 *      than on a decision anyone made.
 *    - The 2026-08-21 empty-slate clobber guard was attached to THIS write, so it
 *      protected a file that was about to be overwritten anyway, while the
 *      pipeline's write — the one that survives — had no guard at all. The guard
 *      now lives in `packages/runtime/src/slateFileGuard.ts` and runs on the
 *      pipeline's write, which is where a clobber could actually happen.
 *
 *  What remains here is what this function is actually for: the `lastBatch`
 *  heartbeat that `isDailyBatchFreshForToday` reads to stop the hourly
 *  back-online trigger re-running the batch all afternoon, and the opt-in picks
 *  text. */
export async function deliverOracleBetCandidates(): Promise<void> {
  const slate = await buildOracleBetCandidates();
  if (!slate) return;

  const today = watDateString();

  process.stdout.write(
    slate.engineFailed
      ? `[oracle-bet-candidates] WARN no board on disk (${slate.failureDetail.slice(0, 160)}) — ` +
          "this step only READS Python's board; the report path runs the engine and writes it\n"
      : `[oracle-bet-candidates] analysed ${slate.fixtureCount} fixtures, ` +
          `${slate.outputA.length} actionable of ${slate.slate.viableCount} viable ` +
          `(slate persistence is runTop39Pipeline's job — one writer)\n`
  );

  // [2026-08-26 #11 / 2026-09-13] SINGLE-DELIVERY LAW — single-render: the one
  // daily HTML report is rendered AND sent exclusively by the fixture-report
  // chain (sendDailyFixtureReport → runTop39Pipeline, which owns the
  // freshness/re-render logic and the persistence). Nothing is rendered or sent
  // from here, so there is no second render and no duplicate Telegram delivery.

  const summary: BatchSummary = {
    date: today,
    analysed: slate.fixtureCount,
    actionableCount: slate.outputA.length,
    errors: 0,
    actionable: slate.outputA.map((c) => ({
      home: c.home,
      away: c.away,
      league: c.league,
      kickoff: c.kickoffUtc,
      market: c.market,
      side: c.market,
      odds: c.bookOdds,
      // [Benter framework] Real fractional-Kelly stakes now flow from the engine
      // (quarter-Kelly × tier conviction, capped 2%) — previously hardcoded 0.
      stakePct: c.stakePct ?? 0,
      confidence: c.modelProb,
      tier: "qualified" as const,
    })),
    sanityNote: [slate.topPicksSummary, slate.topBankersSummary].filter(Boolean).join("\n\n"),
  };

  // [2026-08-26 #11, hardened 2026-09-13] SINGLE-DELIVERY LAW — picks TEXT is
  // off unless explicitly opted in. The ONE daily picks delivery is the HTML
  // report document sent by the fixture-report chain moments later; this
  // BatchSummary previously pushed the full picks list as a Telegram
  // sendMessage wall (truncated at 4096 chars), duplicating the report. Picks
  // text returns ONLY via ORACLE_ALLOW_PICKS_TEXT=on (debug/opt-in).
  if (allowPicksText()) {
    const notifiers = buildNotifiers(env);
    if (notifiers.length) {
      await notifyAll(notifiers, summary);
    }
  } else {
    process.stdout.write(
      "[oracle-bet-candidates] SINGLE-DELIVERY: picks text suppressed — the HTML report document is the one daily picks delivery " +
        "(set ORACLE_ALLOW_PICKS_TEXT=on to restore the legacy text summary)\n"
    );
  }

  // [bugfix 2026-08-21] Write "lastBatch" — the key isDailyBatchFreshForToday()
  // (unifiedBatch.ts) actually reads. This module previously wrote only
  // "lastOracleBetCandidates", so freshness NEVER stuck and the hourly
  // back-online trigger re-ran the whole batch repeatedly (confirmed live
  // 2026-08-21: 4 runs — 08:35 cron + 09:00/11:23/12:09 back-online), each
  // re-invoking the analysis and later runs clobbering the good top39 JSON
  // with an empty slate. "lastOracleBetCandidates" is kept as an alias for
  // telemetry/back-compat with anything reading the old key.
  // [2026-10-23] A FAILED display read must not stamp freshness. `lastBatch` is
  // what `isDailyBatchFreshForToday` (and therefore every back-online batch
  // trigger) reads, and on 2026-10-23 it was stamped at 06:51:42Z by a run that
  // had read no board at all (`records: 0`) - four minutes before Python wrote
  // the board it was supposedly reporting. Leaving the stamp alone on failure
  // means the day stays "not analysed yet" and the 6h-gated back-online trigger
  // gets its honest retry once the engine is healthy again; stamping it means
  // the worker believes a NO-BET failure card is a finished analysis.
  if (slate.engineFailed) {
    process.stderr.write(
      "[oracle-bet-candidates] WARN engine board unavailable - NOT stamping lastBatch " +
        `(freshness stays open for a real run): ${slate.failureDetail.slice(0, 200)}\n`
    );
  } else {
    writeHeartbeat("lastBatch", {
      trigger: "unified-batch",
      fixtures: slate.fixtureCount,
      records: slate.outputA.length,
      halted: false,
    });
    writeHeartbeat("lastOracleBetCandidates", {
      date: today,
      fixtures: slate.fixtureCount,
      outputA: slate.outputA.length,
      outputB: slate.outputB.length,
    });
  }
  // [Phase 5 hybrid flow] Persist the engine's per-fixture gap manifest so the
  // stats gap-fill consumes it on its next run - closing the worker ->
  // engine(gap manifest) -> worker(second-pass fill) -> final-analysis loop.
  // [2026-10-23 F-04] Guarded: `persistGapManifest` refuses a failure slate, so
  // a read that found no board can no longer overwrite a real manifest with an
  // empty one (285 entries were lost to exactly that on 2026-10-23). The
  // authoritative writer is the report path (dailyAcquisition), which persists
  // the manifest of the board it just shipped. Fail-open either way.
  try {
    persistGapManifest(gapManifestFromSlate(slate.slate, today, "display-slate"), {
      reason: "display read returned no board (engine failure, or no slate on disk yet)",
    });
  } catch (err) {
    process.stderr.write(
      `[oracle-bet-candidates] WARN gap-manifest heartbeat failed: ${String(err)}\n`
    );
  }
  // [Benter framework] CLV ledger — join delivered picks against T-30m closing
  // snapshots; persist .tmp/clv_ledger_{date}.json + log rolling mean. This is
  // the honest long-run edge KPI (positive mean CLV ⇒ real edge regardless of
  // short-term variance). Fail-open, never blocks delivery.
  try {
    const { MemoryAdapter } = await import("@oracle/storage");
    const { STORAGE_KEYS } = await import("@oracle/storage");
    const storage = new MemoryAdapter(STORE_PATH);
    const snapshots =
      (await storage.get<ClosingOddsSnapshot[]>(STORAGE_KEYS.closingOddsSnapshots)) ?? [];
    const ledger = buildClvLedger(
      slate.outputA.map((c) => ({
        home: c.home,
        away: c.away,
        kickoffUtc: c.kickoffUtc,
        market: c.market,
        bookOdds: c.bookOdds,
        ...(c.eventId ? { eventId: c.eventId } : {}),
      })),
      snapshots
    );
    const ledgerPath = join(ROOT, ".tmp", `clv_ledger_${today}.json`);
    writeFileSync(ledgerPath, JSON.stringify(ledger, null, 2), "utf8");
    process.stdout.write(
      `[oracle-bet-candidates] CLV ledger: ${ledger.matchedCount}/${slate.outputA.length} picks matched to closing snapshots` +
        (ledger.meanClvPct != null
          ? ` — mean CLV ${ledger.meanClvPct > 0 ? "+" : ""}${ledger.meanClvPct}%`
          : "") +
        `\n`
    );
    writeHeartbeat("clvLedger", {
      date: today,
      matched: ledger.matchedCount,
      picks: slate.outputA.length,
      meanClvPct: ledger.meanClvPct,
    });
  } catch (err) {
    process.stderr.write(`[oracle-bet-candidates] WARN CLV ledger failed: ${String(err)}\n`);
  }
  // [S0 settlement-shelf revival] Dual-write the shipped slate onto
  // STORAGE_KEYS.analysisRecords so resolveDay's settle path reads REAL
  // shipped picks (not a frozen shelf). Same pattern as the CLV ledger block
  // above: fail-open, never blocks delivery. Rows without a persisted λ panel
  // are skipped+counted (no honest 1x2 derivable — never fabricated).
  try {
    const { MemoryAdapter } = await import("@oracle/storage");
    const { STORAGE_KEYS } = await import("@oracle/storage");
    const storage = new MemoryAdapter(STORE_PATH);
    const bridge = slateRowsToAnalysisRecords(slate.outputA, today);
    if (bridge.records.length > 0) {
      await storage.upsertBulk(
        STORAGE_KEYS.analysisRecords,
        bridge.records as unknown as Record<string, unknown>[],
        "analysisId"
      );
    }
    process.stdout.write(
      `[oracle-bet-candidates] settlement shelf: ${bridge.records.length}/${slate.outputA.length} shipped picks persisted` +
        (bridge.skippedNoLambda > 0 ? ` (${bridge.skippedNoLambda} skipped: no lambda)` : "") +
        (bridge.skippedNoFamily > 0
          ? ` (${bridge.skippedNoFamily} skipped: no settle family)`
          : "") +
        `\n`
    );
  } catch (err) {
    process.stderr.write(
      `[oracle-bet-candidates] WARN settlement shelf write failed: ${String(err)}\n`
    );
  }
  process.stdout.write(
    `[oracle-bet-candidates] delivered — Output A:${slate.outputA.length} Output B:${slate.outputB.length} (${slate.fixtureCount} fixtures)\n`
  );
}

/** [2026-09-20 CLV revival] Rebuild + persist today's CLV ledger from the
 *  persisted slate artifact and the CURRENT closing-odds snapshot store.
 *  Idempotent, fail-open — called after the sweep persists new snapshots (and
 *  usable by a settle cron) so the ledger reflects closing prices that arrived
 *  AFTER report time. `tmpDir`/`storeDir` are injectable for tests. Returns
 *  the ledger for logging/heartbeat reuse; null when there were no picks or
 *  the rebuild failed (never throws). */
export async function refreshClvLedgerFromArtifacts(
  today: string,
  opts: { tmpDir?: string; storeDir?: string } = {}
): Promise<unknown | null> {
  try {
    const picks = readTodayClvPicks(today, opts.tmpDir);
    if (picks.length === 0) return null;
    const { MemoryAdapter } = await import("@oracle/storage");
    const { STORAGE_KEYS } = await import("@oracle/storage");
    const storage = opts.storeDir
      ? new MemoryAdapter(opts.storeDir)
      : new MemoryAdapter(STORE_PATH);
    const snapshots =
      (await storage.get<ClosingOddsSnapshot[]>(STORAGE_KEYS.closingOddsSnapshots)) ?? [];
    const ledger = buildClvLedger(picks, snapshots);
    const ledgerPath = join(opts.tmpDir ?? join(ROOT, ".tmp"), `clv_ledger_${today}.json`);
    writeFileSync(ledgerPath, JSON.stringify(ledger, null, 2), "utf8");
    process.stdout.write(
      `[clv-ledger] refreshed from snapshots: ${ledger.matchedCount}/${picks.length} picks matched` +
        (ledger.meanClvPct != null
          ? ` — mean CLV ${ledger.meanClvPct > 0 ? "+" : ""}${ledger.meanClvPct}%`
          : "") +
        `\n`
    );
    writeHeartbeat("clvLedger", {
      date: today,
      matched: ledger.matchedCount,
      picks: picks.length,
      meanClvPct: ledger.meanClvPct,
    });
    // [2026-09-24 Q6 — F1 coverage clock] Every ledger refresh records the
    // day's matched/coverage and recomputes the consecutive-day streak toward
    // the F1 bar (≥60% × 7 days). Observe-only: it logs, never gates.
    const { updateF1CoverageClock } = await import("./f1CoverageClock.js");
    updateF1CoverageClock(today, ledger.entries, { dir: opts.tmpDir });
    return ledger;
  } catch (err) {
    process.stderr.write(`[clv-ledger] WARN refresh failed: ${String(err)}\n`);
    return null;
  }
}

/**
 * [2026-10-21 CLV staleness] Rebuild the ledger when the delivered board changed
 * under it. A re-price re-render (`top39_final_<date>.json`) rewrites the board
 * without producing a closing-odds snapshot, so the snapshot-triggered refresh
 * never fired: on 2026-10-21 the ledger (and the F1 coverage clock) kept the
 * 10:00 board's `picks: 6` while the board that actually shipped had 5 after the
 * fresh re-price. Settlement grades today's picks off the ledger, so its
 * denominator must always be the board that was delivered.
 *
 * Cheap and idempotent: compares two mtimes and only then re-reads the board.
 * Fail-open, never throws.
 */
export async function refreshClvLedgerIfBoardChanged(
  today: string,
  opts: { tmpDir?: string; storeDir?: string } = {}
): Promise<unknown | null> {
  const dir = opts.tmpDir ?? join(ROOT, ".tmp");
  try {
    const boardMtime = statSync(top39JsonPath(today, dir)).mtimeMs;
    let ledgerMtime = 0;
    try {
      ledgerMtime = statSync(join(dir, `clv_ledger_${today}.json`)).mtimeMs;
    } catch {
      ledgerMtime = 0; // no ledger yet: the board is the newer artifact, build it
    }
    if (boardMtime <= ledgerMtime) return null;
  } catch {
    return null; // no board artifact (pre-report): nothing to reconcile against
  }
  return refreshClvLedgerFromArtifacts(today, opts);
}

/** The 09:35 WAT unified-batch replacement. Runs the oracle-bet-candidates
 *  flow (Output A + Output B) instead of the legacy runDailyBatch +
 *  runGoalsBatch sequence. */
export async function runOracleBetCandidatesBatch(): Promise<void> {
  await deliverOracleBetCandidates();
}
