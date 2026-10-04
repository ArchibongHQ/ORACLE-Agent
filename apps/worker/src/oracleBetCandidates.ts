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
import { mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import type { ClosingOddsSnapshot, OracleBetCandidate, OracleBetMarketSlate } from "@oracle/engine";
import { deriveO25BaseRates, SLATE_CEILING } from "@oracle/engine";
import type { BatchSummary } from "@oracle/notify";
import { buildNotifiers, notifyAll } from "@oracle/notify";
import type { BetCandidate } from "@oracle/runtime";
import {
  buildClvLedger,
  buildTopBankers,
  type ClvPickInput,
  formatTopBankers,
  loadDailyNews,
  loadLakeBaselineSamples,
  loadLakeBaselines,
  loadPlatformByFixture,
  loadSportyBetIndex,
  runDisplaySlate,
  runOracleBetMarketSlate,
  slateRowsToAnalysisRecords,
  teamSlug,
} from "@oracle/runtime";
import { env, STORE_PATH } from "./workerContext.js";
import { allowPicksText, watDateString, writeHeartbeat } from "./workerUtils.js";

const __dir = dirname(fileURLToPath(import.meta.url));
const ROOT = join(__dir, "../../..");

/** Absolute lake-baselines artifact path. This process's cwd is the Servy
 *  StartupDirectory (apps/worker), so the runtime loaders' bare relative
 *  default would silently miss the file tools/compute_league_baselines.py
 *  writes at <repo root>/.tmp/oracle-store/ — same reason workerContext passes
 *  an absolute path to buildConfig. */
const LAKE_BASELINES_PATH = join(STORE_PATH, "league_baselines.json");

/** Output A size — the Top-50 ceiling. [2026-09-24 D-4 owner ruling] 50 is a
 *  CEILING, not a floor: min(50, qualifiers) best-first. Re-exports the
 *  engine's single SLATE_CEILING so the two can never drift again (the old
 *  39-vs-50 two-constant drift shipped truncated cards). */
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
  /** [2026-09-12 — raw-scrape-in-HTML fix] Sidecar events verbatim, so the
   *  batch producer can persist rawFixtures (full scraped details) into the
   *  top39_final JSON the renderer turns into per-fixture raw sections. */
  index: NonNullable<Awaited<ReturnType<typeof loadSportyBetIndex>>>;
} | null> {
  const today = watDateString();
  const index = await loadSportyBetIndex(today);
  if (!index?.events.length) {
    process.stdout.write("[oracle-bet-candidates] no SportyBet fixtures — skipping\n");
    return null;
  }

  // >150 scraped-markets depth floor (owner rule), env-overridable.
  const minMarketsEnv = Number.parseInt(process.env.ORACLE_MIN_MARKETS ?? "", 10);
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
  const slate = await runDisplaySlate({
    date: today,
    tsRun: () =>
      runOracleBetMarketSlate(index.events, {
        date: today,
        ...(Number.isFinite(minMarketsEnv) ? { minMarkets: minMarketsEnv } : {}),
        outputSize: OUTPUT_A_MAX,
        // [BTB Gate 12] League Over-2.5 base RATES drive totals/BTTS anchoring — a
        // probability in (0,1), NOT the artifact's goals/game. [2026-09-23 review R3]
        // three fixes in one place:
        //  (a) SCALE: the lake `byName` map stores gpg (2.5-3.2); handing it to the
        //      gate as a "base rate" made every Over/BTTS estimate diverge from a
        //      nonsensical base. Converted here with the engine's own Poisson tail.
        //  (b) SAMPLE HONESTY: each league's gpg is shrunk toward the doctrine prior
        //      by its match count — a gpg off a handful of matches must not be
        //      trusted at full weight.
        //  (c) PATH: the bare relative default silently misses the file when this
        //      process's cwd is apps/worker — the same absolute-path fix
        //      workerContext applies to the engine config.
        ...(() => {
          const gpg = loadLakeBaselines(LAKE_BASELINES_PATH);
          if (!gpg) {
            process.stderr.write(
              `[oracle-bet-candidates] WARN Gate-12 base rates unavailable — ${LAKE_BASELINES_PATH} missing/empty (run tools/compute_league_baselines.py); totals/BTTS anchoring stays OFF (never assumed)\n`
            );
            return {};
          }
          const rates = deriveO25BaseRates(gpg, loadLakeBaselineSamples(LAKE_BASELINES_PATH));
          return Object.keys(rates).length > 0 ? { leagueBaseO25: rates } : {};
        })(),
        ...(newsByTeam.size > 0 ? { newsByTeam } : {}),
        ...(consensusByEvent.size > 0 ? { consensusByEvent } : {}),
        // [BTB v3 Stage 18] Consensus Cross-Examination intake — cache written by
        // tools/scrape_platform_predictions.py; absent ⇒ stage UNAVAILABLE.
        ...(() => {
          try {
            const byFixture = loadPlatformByFixture(__dir ? ROOT : process.cwd(), today);
            return byFixture.size > 0 ? { platformByFixture: byFixture } : {};
          } catch {
            return {};
          }
        })(),
      }),
  });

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
 *  bookOdds/kickoffUtc — the renderer contract, line ~313). */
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

/** Count of selected candidates in a top39_final JSON file, or -1 when the
 *  file is missing/unreadable/not the expected shape. */
function countTop39Selected(path: string): number {
  try {
    const data = JSON.parse(readFileSync(path, "utf8")) as {
      selected?: unknown[];
      selectedTop39?: unknown[];
      candidates?: unknown[];
    };
    const n = Array.isArray(data.selected)
      ? data.selected.length
      : Array.isArray(data.selectedTop39)
        ? data.selectedTop39.length
        : Array.isArray(data.candidates)
          ? data.candidates.length
          : -1;
    return n;
  } catch {
    return -1;
  }
}

/** [bugfix 2026-08-21] Empty-slate clobber guard. A later re-run of the batch
 *  (back-online trigger before the heartbeat fix, manual re-run, etc.) can
 *  legitimately produce 0 viable candidates — every fixture has kicked off by
 *  then, or the sidecar went stale. Overwriting the morning's good
 *  top39_final_{date}.json with that empty result destroyed the day's real
 *  slate AND made the re-sent dashboard empty (confirmed live 2026-08-21:
 *  the 12:29 run wrote "0 selected of 0 viable" over the 11:51 run's 39).
 *  Rule: if a previous run today already produced selections and this run
 *  produced none, keep the previous file. Returns true when the new output
 *  was kept, false when the previous good slate was preserved. */
export function preserveGoodSlate(jsonPath: string): boolean {
  let backupPath: string | null = null;
  try {
    const prev = readFileSync(jsonPath, "utf8");
    backupPath = `${jsonPath}.prev`;
    writeFileSync(backupPath, prev, "utf8");
  } catch {
    /* no previous slate — nothing to protect */
  }
  return (
    backupPath === null ||
    countTop39Selected(jsonPath) > 0 ||
    (() => {
      if (backupPath && countTop39Selected(backupPath) > 0) {
        renameSync(backupPath, jsonPath);
        process.stdout.write(
          `[oracle-bet-candidates] preserved previous good slate (${countTop39Selected(jsonPath)} selected) — new run produced none
`
        );
        return false;
      }
      return true;
    })()
  );
}

/** Deliver the oracle-bet-candidates slate via the notify pipeline (Telegram
 *  + any configured channels). The Top 5 Bankers ride the summary's
 *  sanityNote (the existing free-text field, rendered verbatim by
 *  formatSummaryText/Html) so they appear alongside the report content. */
export async function deliverOracleBetCandidates(): Promise<void> {
  const slate = await buildOracleBetCandidates();
  if (!slate) return;

  const today = watDateString();

  // [2026-08-21, merged-engine] Write the engine's slate JSON directly —
  // analyze_bets.py is retired and this replaces its file write. The shape
  // (selectedTop39 + verdictTable + validationChecks) is exactly what
  // render_top39_html.py's holistic branch already renders.
  try {
    const jsonPath = top39JsonPath(today);
    mkdirSync(dirname(jsonPath), { recursive: true });
    // [2026-08-25 odds=0.00 FIX] The renderer reads `odds` on each pick row;
    // the engine emits `bookOdds`. Normalize selectedTop39 rows so every
    // renderer-compatible field is present (odds, kickoff alias, stake).
    const slateJson = {
      ...slate.slate,
      selectedTop39: slate.slate.selectedTop39.map((c) => ({
        ...c,
        odds: c.bookOdds,
        kickoff: c.kickoffUtc,
        stakePct: c.stakePct ?? 0,
      })),
      // [2026-09-12 — raw-scrape-in-HTML fix] Persist the COMPLETE scraped
      // payload per fixture so render_top39_html.py's per-fixture raw section
      // (Raw scrape JSON full dump + every statscoverage area + full markets
      // catalogue) renders for EVERY fixture. Nothing omitted, engine status
      // irrelevant — this is exactly what the send path's producer persists.
      // 09-10/09-11 evening artifacts lacked this on the batch path and the
      // HTML silently shipped zero raw sections (QC vacuously passed on len 0).
      rawFixtures: (slate.index?.events ?? []).map((e) => ({
        key: e.eventId ?? `${e.home}-${e.away}`,
        eventId: e.eventId ?? null,
        home: e.home,
        away: e.away,
        league: e.league ?? null,
        leagueId: e.leagueId ?? null,
        kickoff_utc: e.kickoff_utc ?? null,
        marketCount: e.marketCount ?? 0,
        detail: e.detail ?? null,
      })),
    };
    writeFileSync(jsonPath, JSON.stringify(slateJson, null, 2), "utf8");
    process.stdout.write(
      `[oracle-bet-candidates] wrote ${jsonPath} (${slate.outputA.length} selected of ${slate.slate.viableCount} viable)\n`
    );
  } catch (err) {
    process.stderr.write(
      `[oracle-bet-candidates] WARN could not write slate JSON: ${String(err)}\n`
    );
  }

  // [bugfix 2026-08-21] Protect the morning's good slate from being clobbered
  // by a later empty re-run (see preserveGoodSlate above).
  preserveGoodSlate(top39JsonPath(today));

  // [2026-08-26 #11 / 2026-09-13] SINGLE-DELIVERY LAW — single-render: the one
  // daily HTML report is rendered AND sent exclusively by the fixture-report
  // chain (sendDailyFixtureReport → runTop39Pipeline, which owns the
  // freshness/re-render logic). This batch writes ONLY the top39_final JSON;
  // a second render here would duplicate work and a second send here would
  // duplicate the daily Telegram delivery.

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
  // [Phase 5 hybrid flow] Persist the engine's per-fixture gap manifest so the
  // 07:00 stats gap-fill job consumes it on its next run — closing the
  // worker → engine(gap manifest) → worker(second-pass fill) → final-analysis
  // loop. Fail-open: a heartbeat write failure never blocks delivery.
  try {
    const manifest = slate.slate.gapManifest ?? [];
    const gapTally: Record<string, number> = {};
    for (const g of manifest) for (const m of g.missing) gapTally[m] = (gapTally[m] ?? 0) + 1;
    writeHeartbeat("oracleGapManifest", {
      date: today,
      fixturesWithGaps: manifest.length,
      gaps: manifest,
      tally: gapTally,
    });
    process.stdout.write(
      `[oracle-bet-candidates] gap manifest persisted: ${manifest.length} fixture(s) ` +
        `with missing inputs (${
          Object.entries(gapTally)
            .map(([k, v]) => `${k}×${v}`)
            .join(", ") || "none"
        })\n`
    );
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

/** The 09:35 WAT unified-batch replacement. Runs the oracle-bet-candidates
 *  flow (Output A + Output B) instead of the legacy runDailyBatch +
 *  runGoalsBatch sequence. */
export async function runOracleBetCandidatesBatch(): Promise<void> {
  await deliverOracleBetCandidates();
}
