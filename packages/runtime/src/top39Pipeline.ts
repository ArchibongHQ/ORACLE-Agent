/**
 * [2026-08-29 W3 — ONE orchestration] The single Top-39 pipeline shared by the
 * worker cron and the CLI shim. Before this file, apps/worker/src/
 * oracleBetCandidates.ts and packages/runtime/scripts/top39_runner.mjs each
 * wired the engine with slightly different opts (news/platform/consensus/
 * calibration) — the exact divergence the single-engine architecture law
 * forbids. Every consumer now calls THIS function; the engine
 * (oracleBetMarketEngine.ts) remains the only analyst.
 *
 * Responsibilities (all IO lives here, not in the engine):
 *   1. load the SportyBet index for the date
 *   2. assemble engine opts: news intel, lake baselines, consensus, platform
 *      predictions, calibration factor (all fail-open when absent)
 *   3. run the engine slate ONCE
 *   4. persist .tmp/top39_final_{date}.json + an immutable timestamped archive
 *      (the settlement seeder joins against the archive, never the overwriteable
 *      primary — the Aug-28 lesson)
 *   5. render the HTML report (render_top39_html.py) and return its path
 */
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import {
  buildNewsByTeam,
  loadLakeBaselines,
  loadPlatformByFixture,
  loadSportyBetIndex,
  runOracleBetMarketSlate,
} from "./index.js";

export interface Top39PipelineResult {
  date: string;
  jsonPath: string;
  archivePath: string | null;
  htmlPath: string | null;
  viableCount: number;
  selectedCount: number;
}

function loadCalibrationFactor(root: string): number | undefined {
  const f = join(root, ".tmp/oracle-store/calibration_factor.json");
  if (!existsSync(f)) return undefined;
  try {
    const j = JSON.parse(readFileSync(f, "utf8"));
    if (j?.accepted === true && typeof j.factor === "number" && j.factor > 0) return j.factor;
  } catch {
    /* malformed — inert */
  }
  return undefined;
}

function loadConsensusByEvent(root: string) {
  const store = join(root, ".tmp/oracle-store/closingOddsSnapshots.json");
  if (!existsSync(store)) return new Map();
  try {
    const snaps = JSON.parse(readFileSync(store, "utf8"));
    const num = (v: unknown): number | undefined => {
      const n = typeof v === "string" ? Number(v) : typeof v === "number" ? v : NaN;
      return Number.isFinite(n) && n > 1 ? n : undefined;
    };
    const m = new Map();
    for (const s of Array.isArray(snaps) ? snaps : []) {
      const h = num(s?.odds?.["1x2"]?.home);
      const d = num(s?.odds?.["1x2"]?.draw);
      const a = num(s?.odds?.["1x2"]?.away);
      if (h != null || d != null || a != null) {
        m.set(s.eventId, {
          ...(h != null ? { home: h } : {}),
          ...(d != null ? { draw: d } : {}),
          ...(a != null ? { away: a } : {}),
        });
      }
    }
    return m;
  } catch {
    return new Map();
  }
}

export interface Top39PipelineOpts {
  date: string;
  /** Repo root (worker passes ROOT; CLI defaults to the repo root). */
  root: string;
  /** Deterministic analysis clock (ORACLE_NOW_UTC re-runs). */
  nowUtc?: Date;
  /** Skip HTML rendering (JSON-only runs). */
  skipRender?: boolean;
  /** Python binary for the renderer. */
  pythonBin?: string;
}

export async function runTop39Pipeline(
  opts: Top39PipelineOpts
): Promise<Top39PipelineResult | null> {
  const { date, root } = opts;
  const index = await loadSportyBetIndex(date);
  if (!index?.events?.length) return null; // caller decides the no-fixtures UX

  const newsByTeam = await buildNewsByTeam(index.events, date);
  const lakeBaselines = loadLakeBaselines();
  const consensusByEvent = loadConsensusByEvent(root);
  const platformByFixture = loadPlatformByFixture(root, date);
  const calibrationFactor = loadCalibrationFactor(root);

  const slate = runOracleBetMarketSlate(index.events, {
    date,
    outputSize: 50, // [2026-09-05 Phase 1 — owner decision 4: exactly 50 picks]
    newsByTeam,
    lakeBaselines,
    ...(process.env.ORACLE_NOW_UTC || opts.nowUtc
      ? { nowUtc: opts.nowUtc ?? new Date(process.env.ORACLE_NOW_UTC as string) }
      : {}),
    ...(consensusByEvent.size > 0 ? { consensusByEvent } : {}),
    ...(platformByFixture.size > 0 ? { platformByFixture } : {}),
    ...(calibrationFactor != null ? { calibrationFactor } : {}),
  });

  const selected = slate.selectedTop39 ?? [];
  const selectedSet = new Set(selected);
  const rendererRows = selected.map((c) => ({ ...c, odds: c.bookOdds ?? 0 }));
  // [C3] Just-outside reserves — next 5 ranked candidates not selected.
  const reserves = (slate.candidates ?? [])
    .filter((c) => !selectedSet.has(c))
    .sort((a, b) => (b.consensus ?? 0) - (a.consensus ?? 0))
    .slice(0, 5)
    .map((c) => ({ ...c, odds: c.bookOdds ?? 0 }));

  mkdirSync(join(root, ".tmp"), { recursive: true });
  const jsonPath = join(root, ".tmp", `top39_final_${date}.json`);
  // [P4 RSS-P5] Source provenance + feed health — the report shows which tier
  // (lake → feed → scraper sidecar) served the card and the feed's shape.
  const { getFeedHealth } = await import("./selectFixtures.js");
  const feedHealth = await getFeedHealth(date);
  const payload = {
    date,
    generatedAt: new Date().toISOString(),
    analysisVersion: slate.analysisVersion,
    fixturesAnalyzed: slate.fixturesAnalyzed,
    viableCount: slate.viableCount,
    fixtureCount: slate.fixtureCount ?? selectedSet.size,
    indexSource: index.source ?? "sidecar",
    feedHealth,
    top39: rendererRows,
    selectedTop39: rendererRows,
    reserves,
    verdictTable: slate.verdictTable,
    verdictSummary: slate.verdictSummary,
    sanityGates: slate.sanityGates,
    noBet: slate.noBet,
    validationChecks: slate.validationChecks,
    // [2026-08-31 RC5 fix] Veto Census + per-fixture topVetoes — the WHY behind
    // every missing market ships inside the delivered artifact.
    vetoCensus: slate.vetoCensus,
    fixtureReports: slate.fixtureReports ?? [],
    gapManifest: slate.gapManifest ?? [],
    // [2026-09-03 owner directive] ALL fixtures scraped daily from SportyBet ship
    // in the report, alongside the full scraped stats/odds data and news intel/gap-fill.
    // Persist the raw sidecar events verbatim (home/away/league/kickoff/marketCount
    // + the full enriched detail: odds, stats (+xg/availability/weather/referee/
    // liveInjuries merged), statscoverage). The renderer shows every single one under
    // a per-fixture dropdown — engine status is irrelevant here, nothing is dropped.
    rawFixtures: index.events.map((e) => ({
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
  writeFileSync(jsonPath, JSON.stringify(payload, null, 2));

  // Immutable archive — the settlement seeder joins against THIS, never the
  // overwriteable primary (the Aug-28 pre-settlement artifact was lost).
  const archiveDir = join(root, ".tmp", "reports", "archive");
  mkdirSync(archiveDir, { recursive: true });
  const stamp = new Date().toISOString().replace(/[:.]/g, "-");
  const archivePath = join(archiveDir, `top39_final_${date}_${stamp}.json`);
  writeFileSync(archivePath, readFileSync(jsonPath));

  // Render the HTML report (Python renderer) unless skipped.
  let htmlPath: string | null = null;
  if (!opts.skipRender) {
    const script = join(root, "packages", "runtime", "scripts", "render_top39_html.py");
    if (existsSync(script)) {
      const py = opts.pythonBin ?? process.env.PYTHON_BIN ?? "python";
      const res = spawn(py, [script, date], { cwd: root, stdio: "ignore" });
      await new Promise<void>((resolve) => res.on("close", () => resolve()));
      const candidate = join(root, ".tmp", "reports", `oracle-top39-bets-${date}.html`);
      if (existsSync(candidate)) htmlPath = candidate;
    }
  }

  return {
    date,
    jsonPath,
    archivePath,
    htmlPath,
    viableCount: slate.viableCount,
    selectedCount: slate.fixtureCount ?? rendererRows.length,
  };
}
