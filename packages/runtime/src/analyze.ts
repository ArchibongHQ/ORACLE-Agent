/** Canonical analyse + persist + manifest path, shared by worker cron, CLI, and web.
 *  Extracted from apps/worker/src/index.ts runDailyBatch() so every access surface uses
 *  one identical engine path. Does NOT fetch fixtures and does NOT close storage —
 *  the caller owns the fixture source and the adapter lifecycle. */
import { mkdir, writeFile } from "node:fs/promises";
import { join } from "node:path";
import type {
  AnalysisRecord,
  BatchOptions,
  BatchResult,
  CalibrationMetrics,
  ClosingOddsSnapshot,
  DecisionShadow,
  FixtureJob,
  FixtureOutcome,
  GoalsCrossCheckFn,
  OracleConfig,
  PickRef,
  RunManifest,
} from "@oracle/engine";
import { ANALYSIS_SCHEMA_VERSION, RUN_MANIFEST_SCHEMA_VERSION, runBatch } from "@oracle/engine";
import type { StoragePort } from "@oracle/storage";
import { STORAGE_KEYS } from "@oracle/storage";
import {
  AUTO_TIGHTEN_ENV,
  autoTightenCalibration,
  autoTightenModeFromEnv,
  formatAutoTighten,
  type TightenResult,
} from "./calibrationAutoTighten.js";
import {
  appendResolvedToLedger,
  formatCalibrationMetrics,
  loadLedgerState,
  type SettlementFamilyBreakdown,
} from "./calibrationFeed.js";
import { findFixtureEnrichmentHtml, loadFixtureEnrichmentContext } from "./dailyFixtureReport.js";
import { buildManifestMarketCoverage } from "./marketsV3/slateOutputs.js";
import { renderReport, writeReport } from "./report.js";
import type { ResolveResult } from "./resolveFixtures.js";
import { resolveRecords, resolveUnmatchedViaWebSearch } from "./resolveFixtures.js";

/** Cap the persisted run-manifest history. The local PGlite store rewrites this
 *  whole array on every run; without a cap it grows unbounded and eventually
 *  corrupts the WASM heap. 90 ≈ a quarter of daily+goals runs — ample for
 *  recent-history queries while keeping the blob small. */
const MAX_MANIFEST_HISTORY = 90;

/** CLV-eligible leagues (Tier-1 with Pinnacle coverage). */
export const CLV_ELIGIBLE_LEAGUES = new Set([
  "Premier League",
  "La Liga",
  "Bundesliga",
  "Serie A",
  "Ligue 1",
  "Champions League",
  "Europa League",
  "FIFA World Cup",
]);

export interface AnalyzeOptions {
  /** Manifest trigger label (default 'manual'). */
  trigger?: RunManifest["trigger"];
  /** Persist analysis records + manifest to storage and disk (default true). */
  persist?: boolean;
  /** Write the HTML report to .tmp/reports/ on disk (default true). */
  writeReportToDisk?: boolean;
  /** Batch options forwarded to runBatch (rankingMode, marketWhitelist, onProgress, …). */
  batchOptions?: BatchOptions;
  /** When true, the HTML report includes a per-fixture enrichment dropdown
   *  (xG provenance, travel, motivation, completeness, lineups, news) sourced
   *  from dailyFixtureReport.ts — same fields the Telegram daily report shows.
   *  Off by default (worker/CLI reports are unaffected); apps/web's /analyze
   *  route opts in so the web UI gets enrichment parity. */
  includeFixtureEnrichment?: boolean;
}

export interface AnalyzeResult {
  batch: BatchResult;
  records: AnalysisRecord[];
  manifest: RunManifest;
  reportHtml: string;
  reportPath: string | null;
}

async function writeManifest(manifest: RunManifest, outDir = ".tmp/manifests"): Promise<string> {
  await mkdir(outDir, { recursive: true });
  const outPath = join(outDir, `manifest-${manifest.runId}.json`);
  await writeFile(outPath, JSON.stringify(manifest, null, 2), "utf8");
  return outPath;
}

function slugifyFixture(home: string, away: string): string {
  const s = (n: string) =>
    n
      .toLowerCase()
      .replace(/\s+/g, "_")
      .replace(/[^a-z0-9_]/g, "");
  return `${s(home)}_vs_${s(away)}`;
}

/** Writes GLM-5.2 shadow-decision comparisons to disk for manual review — never
 *  read back into the pipeline. One file per fixture per run, under
 *  .tmp/decision_shadow/. Best-effort: a write failure must not abort the run. */
async function writeDecisionShadows(
  jobs: FixtureOutcome[],
  shadows: Map<string, { real: PickRef; shadow: DecisionShadow }>,
  outDir = ".tmp/decision_shadow"
): Promise<void> {
  if (shadows.size === 0) return;
  await mkdir(outDir, { recursive: true });
  for (const job of jobs) {
    const entry = shadows.get(job.fixtureId);
    if (!entry) continue;
    const outPath = join(outDir, `${slugifyFixture(job.home, job.away)}.json`);
    await writeFile(
      outPath,
      JSON.stringify(
        {
          fixtureId: job.fixtureId,
          home: job.home,
          away: job.away,
          league: job.league,
          kickoff: job.kickoff,
          realPick: entry.real,
          shadowModel: entry.shadow.model,
          shadowPick: entry.shadow.pick.primaryPick,
          agree: entry.shadow.agree,
          writtenAt: new Date().toISOString(),
        },
        null,
        2
      ),
      "utf8"
    );
  }
}

/** Run the full analysis pipeline over a set of fixture jobs. */
export async function runAnalysis(
  jobs: FixtureJob[],
  deps: { storage: StoragePort; config: OracleConfig; goalsCrossCheck?: GoalsCrossCheckFn },
  opts: AnalyzeOptions = {}
): Promise<AnalyzeResult> {
  const { storage, config } = deps;
  const trigger = opts.trigger ?? "manual";
  const persist = opts.persist ?? true;
  const writeToDisk = opts.writeReportToDisk ?? true;

  // PR-7 read side: load the calibration ledger once per run. In "on" mode stamp
  // each job's state.ledger so the engine's calibFactor + isotonic 1x2 calibration
  // (execution/index.ts:1709/1813) activate live; in "shadow" mode only log the
  // would-be metrics without applying (no behaviour change); "off" skips entirely.
  // [Wave 2, WS2-A] "segment" stamps state.ledger exactly like "on" — the ledger
  // still needs to be live for makeCalibFactorResolver's per-segment read to have
  // anything to resolve against; only the READ (which factor gets picked, inside
  // calibration/index.ts) differs between "on" and "segment", not whether the
  // ledger is attached at all.
  // Fail-open: loadLedgerState returns null on any read/parse error → calibFactor 1.0.
  const calibMode = config.calibrationLedger ?? "shadow";
  if (calibMode !== "off") {
    const ledgerState = await loadLedgerState(storage, config.calibrationEpochStart);
    if (ledgerState && ledgerState.metrics.resolvedCount > 0) {
      const summary = formatCalibrationMetrics(ledgerState.metrics);
      if (calibMode === "on" || calibMode === "segment") {
        for (const job of jobs) {
          job.state = {
            ...(job.state ?? {}),
            ledger: ledgerState as unknown as NonNullable<FixtureJob["state"]>["ledger"],
          };
        }
        process.stdout.write(`[calibration] ledger active (${calibMode}) — ${summary}\n`);
      } else {
        process.stdout.write(`[calibration] shadow (not applied) — ${summary}\n`);
      }
    }
  }

  const startedAt = new Date().toISOString();
  const batch = await runBatch(
    jobs,
    { storage, config, goalsCrossCheck: deps.goalsCrossCheck },
    opts.batchOptions ?? {}
  );

  // Build analysis records from successful jobs
  const records: AnalysisRecord[] = batch.jobs.flatMap((j) => {
    if (j.status !== "ok") return [];
    const r = j.result;
    return [
      {
        analysisId: j.analysisId,
        runId: j.runId,
        schemaVersion: ANALYSIS_SCHEMA_VERSION,
        calibrationSnapshotId: batch.calibrationSnapshotId,
        fixtureId: j.fixtureId,
        home: j.home,
        away: j.away,
        league: j.league,
        kickoff: j.kickoff,
        lambdaH: (r.bayesian_lH as number | undefined) ?? 0,
        lambdaA: (r.bayesian_lA as number | undefined) ?? 0,
        probabilities: { home: r.fp.home, draw: r.fp.draw, away: r.fp.away },
        regime: String(
          (r.lowScoreRegime as Record<string, unknown> | undefined)?.regime ?? "STANDARD"
        ),
        rankingMode: batch.rankingMode,
        evMarkets: r.evMarkets,
        llmPick: j.decision,
        deterministicTopPick: j.primaryPick,
        decisionReplay: j.decisionReplay,
        frozenOddsAtAnalysis:
          ((r.fetched as Record<string, unknown> | undefined)?.odds as
            | Record<string, unknown>
            | undefined) ??
          (r.fetched as Record<string, unknown> | undefined) ??
          null,
        liquidityTag: CLV_ELIGIBLE_LEAGUES.has(j.league) ? "CLV_ELIGIBLE" : "CALIBRATION_ONLY",
        analysedAt: new Date().toISOString(),
      } satisfies AnalysisRecord,
    ];
  });

  if (persist && records.length > 0) {
    // Persistence is best-effort: a storage failure (e.g. a corrupted local
    // PGlite store) must never abort the run before selection + notify happen.
    try {
      await storage.upsertBulk(
        STORAGE_KEYS.analysisRecords,
        records as unknown as Record<string, unknown>[],
        "analysisId"
      );
    } catch (err) {
      process.stderr.write(
        `[analyze] WARN: analysisRecords persist failed (non-fatal): ${
          err instanceof Error ? err.message : String(err)
        }\n`
      );
    }
  }

  // Report
  let enrichmentByFixture: Map<string, string> | undefined;
  if (opts.includeFixtureEnrichment) {
    try {
      const ctx = await loadFixtureEnrichmentContext(batch.date);
      if (ctx) {
        enrichmentByFixture = new Map();
        for (const j of batch.jobs) {
          if (j.status !== "ok") continue;
          const fixtureHtml = findFixtureEnrichmentHtml(j.home, j.away, ctx);
          if (fixtureHtml) enrichmentByFixture.set(`${j.home}|${j.away}`, fixtureHtml);
        }
      }
    } catch {
      // Missing/unreadable SportyBet index for this date — cards render without enrichment.
    }
  }
  const reportHtml = renderReport(batch, enrichmentByFixture);
  let reportPath: string | null = null;
  if (writeToDisk) reportPath = await writeReport(batch);

  // RunManifest (PRD §11A)
  const finishedAt = new Date().toISOString();
  const fixtures: FixtureOutcome[] = batch.jobs.map((j) => {
    if (j.status === "error") {
      return {
        fixtureId: j.fixtureId,
        home: j.home,
        away: j.away,
        league: j.league,
        kickoff: j.kickoff,
        status: "error",
        pick: null,
        grade: null,
        confidence: null,
        errorCode: j.errorCode,
        errorMessage: j.reason,
        stakePct: null,
      } satisfies FixtureOutcome;
    }
    const pick = j.decision.primaryPick;
    const grade = j.decision.grade;
    return {
      fixtureId: j.fixtureId,
      home: j.home,
      away: j.away,
      league: j.league,
      kickoff: j.kickoff,
      status: "ok",
      pick,
      grade,
      confidence: j.decision.confidence,
      errorCode: null,
      errorMessage: null,
      stakePct: grade !== "NO_EDGE" && grade !== "MISSING_DATA" ? (pick.stake ?? 0) * 100 : null,
    } satisfies FixtureOutcome;
  });

  // PR-20: slate-wide route-coverage rollup — telemetry only, additive to the
  // manifest. ORACLE_MARKETS_COVERAGE=off (config.marketsCoverageNote===false)
  // skips the computation entirely (byte-identical manifest to pre-PR-20).
  const marketCoverage = buildManifestMarketCoverage(batch.jobs, config.marketsCoverageNote);

  const manifest: RunManifest = {
    runId: batch.runId,
    schemaVersion: RUN_MANIFEST_SCHEMA_VERSION,
    startedAt,
    finishedAt,
    mode: batch.rankingMode,
    trigger,
    calibrationSnapshotId: batch.calibrationSnapshotId,
    fixtures,
    totals: {
      analysed: batch.completedCount,
      actionable: batch.actionableCount,
      errors: batch.errorCount,
      totalRecommendedStakePct: batch.totalRecommendedStakePct,
    },
    cost: batch.cost,
    errors: batch.errors,
    ...(marketCoverage ? { marketCoverage } : {}),
  };

  if (persist) {
    // Best-effort: never let a storage abort kill the run before it returns to
    // the caller (which still has to select + notify). Also cap the manifest
    // history so the local store can't grow unbounded into WASM-heap corruption.
    try {
      const existing = (await storage.get<RunManifest[]>(STORAGE_KEYS.runManifests)) ?? [];
      const capped = [...existing, manifest].slice(-MAX_MANIFEST_HISTORY);
      await storage.set(STORAGE_KEYS.runManifests, capped);
    } catch (err) {
      process.stderr.write(
        `[analyze] WARN: runManifests persist failed (non-fatal): ${
          err instanceof Error ? err.message : String(err)
        }\n`
      );
    }
    // The on-disk manifest JSON is the canonical record; keep it even if the
    // DB write above failed.
    try {
      await writeManifest(manifest);
    } catch (err) {
      process.stderr.write(
        `[analyze] WARN: manifest file write failed (non-fatal): ${
          err instanceof Error ? err.message : String(err)
        }\n`
      );
    }
    // GLM-5.2 shadow comparisons — observability only, never read back into the
    // pipeline. See oracle_pending_plans (2026-06-18, GLM-5.2 decision-layer research).
    try {
      const shadows = new Map<string, { real: PickRef; shadow: DecisionShadow }>();
      for (const j of batch.jobs) {
        if (j.status === "ok" && j.decisionShadow) {
          shadows.set(j.fixtureId, { real: j.decision.primaryPick, shadow: j.decisionShadow });
        }
      }
      await writeDecisionShadows(fixtures, shadows);
    } catch (err) {
      process.stderr.write(
        `[analyze] WARN: decision shadow write failed (non-fatal): ${
          err instanceof Error ? err.message : String(err)
        }\n`
      );
    }
  }

  return { batch, records, manifest, reportHtml, reportPath };
}

// ── Resolution path (CLI `resolve`, worker 14:00) ─────────────────────────────

export interface ResolveDayResult extends ResolveResult {
  date: string;
  candidates: number;
  /** PR-7: number of resolved picks settled into the calibration ledger this run
   *  (undefined when calibrationMode="off" or nothing resolved). */
  ledgerAppended?: number;
  /** PR-7: post-append calibration metrics for the resolve report / Telegram. */
  calibrationMetrics?: CalibrationMetrics;
  /** [audit fix] Per-family settle/skip breakdown from this run's
   *  appendResolvedToLedger call — surfaces a ledger that's silently biased
   *  toward 1x2-derivable families instead of hiding it behind ledgerAppended's
   *  one aggregate number. */
  ledgerByFamily?: SettlementFamilyBreakdown;
  /** [2026-09-05 Phase 9 — §12.4] S-tags (S1/S9/S10/S11) stamped on unmatched
   *  AnalysisRecords this resolve run, keyed by fixtureId — advisory audit
   *  trail (never invented; only observable failure classes are stamped). */
  failureTags?: Record<string, string>;
  /** [2026-09-24 D-3 F1 hooks] fixtureIds voided this run on an explicit feed
   *  signal (postponed/abandoned/cancelled). Voided rows are NEVER scored as
   *  losses and are excluded from the calibration ledger — this list is the
   *  count-only audit trail. Empty/absent when nothing voided or when the
   *  ORACLE_F1_HOOKS=off kill-switch is set. */
  voided?: string[];
  /** [A7 — calibration auto-tighten] Recomputed multiplicative calibration
   *  factor from the freshly-extended ledger (same estimator as
   *  tools/compute_calibration.py). Undefined when the tighten is off
   *  (ORACLE_CALIB_AUTO_TIGHTEN=off). Shadow mode computes + reports without
   *  touching the engine-consumed factor file. */
  calibrationTighten?: TightenResult;
}

/** Resolve all analysis records whose kickoff falls on `date` (YYYY-MM-DD).
 *  Reads records from storage, fetches results, writes ResolutionRecord[] back.
 *  Tries API-Football first (broad league coverage, narrow date window), falls back
 *  to football-data.org (narrow league coverage, any date) — see resolveFixtures.ts.
 *  When geminiApiKey is provided, runs B5 postmortem synthesis on losses (batched). */
export async function resolveDay(
  storage: StoragePort,
  keys: {
    footballDataApiKey?: string;
    oddsApiKey?: string;
    geminiApiKey?: string;
    apiFootballKey?: string;
  },
  date: string,
  webSearchFallback: { enabled?: boolean; minConsensus?: number } = {},
  // [Wave-2, WS2-A] "segment" write-settles exactly like "on" (the `!== "off"`
  // check below already covers it — no branch needed for the write side); only
  // makeCalibFactorResolver's READ side (calibration/index.ts) resolves a
  // per-segment factor differently. `epochStart` threads OracleConfig.
  // calibrationEpochStart down to calculate()'s segment accumulation gate.
  calibration: {
    mode?: "off" | "shadow" | "on" | "segment";
    maxLedger?: number;
    epochStart?: string;
  } = {}
): Promise<ResolveDayResult> {
  const allRecords = (await storage.get<AnalysisRecord[]>(STORAGE_KEYS.analysisRecords)) ?? [];
  const dayRecords = allRecords.filter((r) => r.kickoff.startsWith(date));

  // [S0-Step-2] Auto-tighten runs BEFORE the early return so it learns from
  // the WHOLE ledger window even on a day with zero new settlements (the
  // estimator reads the ledger, not today's batch). Tighten-only semantics
  // unchanged: only an ACCEPTED result (n≥30, 0.7≤factor≤1.0, Brier strictly
  // improves) ever touches the factor file. The window epoch is the resolve
  // caller's own calibration.epochStart (same value the ledger write below
  // uses) — NOT re-derived from the ledger, which carries no epoch.
  let calibrationTighten: TightenResult | undefined;
  const tightenMode = autoTightenModeFromEnv(process.env[AUTO_TIGHTEN_ENV]);
  if (tightenMode !== "off") {
    try {
      const t = await autoTightenCalibration(storage, {
        mode: tightenMode,
        epochStart: calibration.epochStart,
      });
      calibrationTighten = t.result ?? undefined;
      const line = formatAutoTighten(t.result);
      if (line) {
        const tag = t.factorWritten
          ? `[calibration] auto-tighten ON — factor file written`
          : `[calibration] auto-tighten (${tightenMode}${t.note ? `; ${t.note}` : ""})`;
        process.stdout.write(`${tag} — ${line}\n`);
      }
    } catch (err) {
      process.stderr.write(
        `[calibration] WARN: auto-tighten failed (non-fatal): ${
          err instanceof Error ? err.message : String(err)
        }\n`
      );
    }
  }

  if (!dayRecords.length) {
    return { date, candidates: 0, resolved: [], unmatched: [], conflicts: [], calibrationTighten };
  }

  // PR-8b: real T-30m closing-odds snapshots, when captured — preferred over
  // the KICKOFF_PROXY Odds-API path inside resolveRecord/resolveRecords.
  const allSnapshots =
    (await storage.get<ClosingOddsSnapshot[]>(STORAGE_KEYS.closingOddsSnapshots)) ?? [];
  const snapshotsByFixture = new Map(allSnapshots.map((s) => [s.fixtureId, s]));

  // API sources first (structured, fixture-ID-exact). No early-exit when both keys
  // are absent — CLAUDE.md §6 no-data-blocker: the web-search consensus fallback
  // below always runs on whatever resolveRecords couldn't (or, with no keys, didn't
  // even try to) resolve.
  const apiResult =
    keys.footballDataApiKey || keys.apiFootballKey
      ? await resolveRecords(
          dayRecords,
          keys.footballDataApiKey,
          keys.oddsApiKey,
          keys.apiFootballKey,
          snapshotsByFixture
        )
      : { resolved: [], unmatched: dayRecords.map((r) => r.fixtureId), conflicts: [] };

  let resolved = apiResult.resolved;
  let unmatched = apiResult.unmatched;
  const conflicts = [...apiResult.conflicts];

  // Web-search consensus fallback for whatever the API chain couldn't match —
  // minor leagues outside both free tiers' coverage, API outages, etc.
  if (webSearchFallback.enabled !== false && unmatched.length > 0) {
    const runId =
      resolved[0]?.runId ?? `resolve_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
    const webResult = await resolveUnmatchedViaWebSearch(
      dayRecords,
      unmatched,
      runId,
      webSearchFallback.minConsensus ?? 2
    );
    resolved = [...resolved, ...webResult.resolved];
    unmatched = webResult.unmatched;
    conflicts.push(...webResult.conflicts);
  }

  // [2026-09-24 D-3 F1 hooks, LIVE] Shared settle-or-void path: a voided record
  // (explicit feed signal only) is NEVER scored as a loss and is excluded from
  // the calibration ledger below. Absence of a result stays unmatched. Kill
  // switch: ORACLE_F1_HOOKS=off disables the void exclusion (voided rows then
  // flow through the legacy path unchanged).
  const f1HooksOn = (process.env.ORACLE_F1_HOOKS ?? "on").trim().toLowerCase() !== "off";
  const settled = f1HooksOn ? resolved.filter((r) => !r.voided) : resolved;
  const voided = f1HooksOn ? resolved.filter((r) => r.voided) : [];
  if (voided.length > 0) {
    process.stdout.write(
      `[resolve] ${date}: ${voided.length} voided (${voided.map((r) => `${r.fixtureId}:${r.voided?.reason}`).join(", ")}) — excluded from ledger, never scored as losses\n`
    );
  }
  const staleUnsettled = dayRecords.filter(
    (r) =>
      !settled.some((s) => s.fixtureId === r.fixtureId) &&
      !voided.some((v) => v.fixtureId === r.fixtureId)
  );
  if (staleUnsettled.length > 0) {
    process.stdout.write(
      `[resolve] stale-unsettled: ${staleUnsettled.length} fixtures past kickoff with no feed result — kept unmatched, never voided by inference\n`
    );
  }

  if (settled.length) {
    await storage.bulkWrite(STORAGE_KEYS.resolutionRecords, settled);
  }

  // ── [2026-09-05 Phase 9 — §12.4] S-tag stamping on unmatched records ────────
  // The failure taxonomy (engine protocolConstants FAILURE_TAGS S1–S11) is
  // stamped onto the AnalysisRecord VERBATIM when the failure class is
  // observable at resolve time, so calibrationFeed's failureTagOf picks it up
  // if that fixture ever reaches the ledger — and the analysis snapshot
  // itself carries the tag for audit. Only three sites are safely observable
  // from this call: S1 (SportyBet site unreachable per the booking probe),
  // S10 (the resolve API chain threw), S11 (ledger write failed — stamped on
  // the MAIN day shelf, not fabricated from resolved picks).
  const failureTags = new Map<string, string>(); // fixtureId -> S-tag
  const siteProbe =
    unmatched.length > 0
      ? await import("@oracle/booking").then(
          (b) => b.isSiteUp().catch(() => ({ up: true })),
          () => ({ up: true })
        )
      : null;
  if (siteProbe && !siteProbe.up) {
    // S1 — SportyBet upstream unreachable at resolve time; the no-result is
    // an upstream cause, not a fixture/analysis defect.
    for (const fid of unmatched) failureTags.set(fid, "S1");
  } else if (unmatched.length > 0) {
    // S9 — every source (API chains + web-search fallback) exhausted and the
    // fixture still has no delivered resolution this run. Advisory only.
    for (const fid of unmatched) failureTags.set(fid, "S9"); // no result delivered for the fixture
  }

  // PR-7 write side: settle each resolved pick into the calibration ledger. Active
  // in shadow+on (only explicit "off" disables the write). Non-fatal — a ledger
  // failure must never abort the resolve run.
  let ledgerAppended: number | undefined;
  let calibrationMetrics: CalibrationMetrics | undefined;
  let ledgerByFamily: SettlementFamilyBreakdown | undefined;
  const calibMode = calibration.mode ?? "shadow";
  if (calibMode !== "off" && settled.length) {
    try {
      const r = await appendResolvedToLedger(storage, settled, dayRecords, {
        maxLedger: calibration.maxLedger,
        epochStart: calibration.epochStart,
      });
      ledgerAppended = r.appended;
      calibrationMetrics = r.metrics;
      ledgerByFamily = r.byFamily;
    } catch (err) {
      // [Phase 9 §12.4] S11 — the ledger write itself failed (the observable
      // branch the taxonomy names for exactly this class).
      for (const fid of resolved.map((r) => r.fixtureId)) {
        if (!failureTags.has(fid)) failureTags.set(fid, "S11");
      }
      process.stderr.write(
        `[calibration] WARN: ledger append failed (non-fatal): ${
          err instanceof Error ? err.message : String(err)
        }\n`
      );
    }
  }

  // ── [A7 — calibration auto-tighten, S0-moved] ─────────────────────────────────
  // The tighten ran BEFORE the early return above (same block, same tighten-
  // only semantics) so a quiet day still learns from the ledger window. This
  // stale second copy is deleted by design — see the S0-Step-2 block.
  // calibrationTighten is already set; nothing to recompute here.

  // Persist the S-tags onto the AnalysisRecord shelf (verbatim; never invented).
  if (failureTags.size > 0) {
    const tagged = allRecords.map((r) =>
      failureTags.has(r.fixtureId) ? { ...r, failureTag: failureTags.get(r.fixtureId) } : r
    );
    try {
      await storage.set(STORAGE_KEYS.analysisRecords, tagged);
    } catch {
      /* non-fatal — tags are advisory */
    }
  }

  // B5: postmortem synthesis for losses (advisory, non-fatal)
  if (keys.geminiApiKey && settled.length) {
    try {
      const { synthesizePostmortems } = await import("@oracle/llm");
      const losses = settled
        .filter((r) => r.actualResult !== undefined)
        .map((r) => {
          const src = dayRecords.find((d) => d.fixtureId === r.fixtureId);
          const picked = src?.deterministicTopPick?.label ?? "unknown";
          const won =
            r.actualResult ===
            (picked.toLowerCase().includes("away")
              ? "away"
              : picked.toLowerCase().includes("draw")
                ? "draw"
                : "home");
          return won
            ? null
            : {
                fixtureId: r.fixtureId,
                homeTeam: src?.home ?? r.fixtureId,
                awayTeam: src?.away ?? "",
                marketPicked: picked,
                rootCause: "SSSVO_IGNORED" as const,
                signalsThatFired: [],
                signalsThatShouldHaveFired: [],
              };
        })
        .filter((x): x is NonNullable<typeof x> => x !== null);

      if (losses.length) {
        const ctx = {
          config: { claudeApiKey: "", geminiApiKey: keys.geminiApiKey, bankroll: 0 },
          requestedAt: new Date().toISOString(),
        };
        const synthResults = await synthesizePostmortems(losses, ctx);
        for (const r of synthResults) {
          if (r.synthesizedRule) {
          }
        }
      }
    } catch {
      /* non-fatal */
    }
  }

  return {
    date,
    candidates: dayRecords.length,
    resolved: settled,
    unmatched,
    conflicts,
    voided: voided.map((r) => r.fixtureId),
    failureTags: Object.fromEntries(failureTags),
    ledgerAppended,
    calibrationMetrics,
    ledgerByFamily,
    calibrationTighten,
  };
}
