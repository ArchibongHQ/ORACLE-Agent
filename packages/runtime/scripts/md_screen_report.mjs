#!/usr/bin/env node
/**
 * [E1 + E1b — 2026-09-27] MD-screen census + before/after report.
 *
 *  Runs the ingestion plausibility gate (packages/engine/src/marketsV3/
 *  matchPlausibility.ts) over the day's ALREADY-SCRAPED sidecar and reports:
 *    1. the excluded-box ledger, verbatim (fixture, date, score, rule);
 *    2. which leagues/dates carry the impossible boxes (R5 clusters) — the
 *       Feed-Corruption Census the master prompt v3.0 Step 2.5 asks for;
 *    3. the BEFORE/AFTER effect on the exact numbers that feed λ, the DRI
 *       recency tilt, the clean-sheet rate and the HT split — so the reader can
 *       see which fixtures were mispriced and by how much.
 *
 *  This is a REPORT. It never mutates the sidecar, the engine artifact or the
 *  delivered HTML; it reads the same scrape the engine consumed and writes one
 *  `.tmp/reports/md_screen_{date}.json`.
 *
 *  Usage: node packages/runtime/scripts/md_screen_report.mjs [YYYY-MM-DD]
 *         ORACLE_MD_SCREEN=shadow node ... 2026-09-27   # audit the soft band
 */
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import {
  detectFeedCorruptionClusters,
  formatMdLedgerRow,
  MD_SCREEN_ENV,
  MD_SOFT_ENV,
  resolveMdScreenConfig,
  screenMatchDetails,
} from "@oracle/engine";
import { loadSportyBetIndex } from "../dist/index.js";

const __dir = dirname(fileURLToPath(import.meta.url));
const ROOT = join(__dir, "../../..");
const DATE = process.argv[2] ?? new Date().toISOString().slice(0, 10);

/** Env loader (no dotenv dependency; an already-exported var still wins). */
try {
  const { existsSync } = await import("node:fs");
  const envPath = join(ROOT, ".env");
  if (existsSync(envPath)) process.loadEnvFile(envPath);
} catch {
  /* fail-open — the gate's own env reads decide the mode */
}

/** The MD-derived aggregates the engine's λ / DRI / csRate / HT-split consume.
 *  `before` is what the engine consumed pre-E1; `after` is post-screen. */
function mdRates(boxes) {
  const n = boxes.length;
  if (n === 0) return { n: 0, gfAvg: null, gaAvg: null, totalAvg: null, cleanSheetRate: null };
  let gf = 0;
  let ga = 0;
  let cs = 0;
  let withHt = 0;
  let htGoals = 0;
  for (const b of boxes) {
    gf += b.gf;
    ga += b.ga;
    if (b.ga === 0) cs += 1;
    // Observed htGf only — an R4-synthesized cell must not be reported as
    // measured half-time evidence.
    if (b.htGfInferred !== true && b.htGf != null && b.htGa != null) {
      withHt += 1;
      htGoals += b.htGf + b.htGa;
    }
  }
  return {
    n,
    gfAvg: gf / n,
    gaAvg: ga / n,
    totalAvg: (gf + ga) / n,
    cleanSheetRate: cs / n,
    /** Pooled 1H share actually observed on the boxes that carry HT. */
    halfShare: withHt > 0 && gf + ga > 0 ? htGoals / (gf + ga) : null,
  };
}

const round = (v, dp = 3) => (v == null ? null : Math.round(v * 10 ** dp) / 10 ** dp);

const cfg = resolveMdScreenConfig();
// The "before" leg must be the PRE-E1 numbers unconditionally, so it is always
// computed in "off" mode regardless of what the ambient env says.
const cfgOff = { ...cfg, mode: "off", softEnforce: false };

const index = await loadSportyBetIndex(DATE);
if (!index?.events?.length) {
  // biome-ignore lint/suspicious/noConsole: one-shot CLI diagnostics
  console.error(`no SportyBet sidecar events for ${DATE}`);
  process.exit(1);
}

const perFixture = [];
const ledgers = [];
let boxesScraped = 0;
let boxesExcluded = 0;
let boxesFlaggedOnly = 0;
let htBackfilled = 0;
let allLostFixtures = 0;
let affectedFixtures = 0;
let modeOffDiffers = 0;

for (const e of index.events) {
  const raw = e.detail?.stats?.recentMatchDetails ?? null;
  if (!raw) continue;
  const before = [...(raw.home ?? []), ...(raw.away ?? [])];
  boxesScraped += before.length;

  const on = screenMatchDetails(raw, cfg);
  const off = screenMatchDetails(raw, cfgOff);
  const after = [...on.home, ...on.away];
  const all = [...off.home, ...off.away];

  boxesExcluded += on.summary.excluded;
  boxesFlaggedOnly += on.summary.flaggedOnly;
  htBackfilled += on.summary.htInferred;
  if (on.summary.allLost) allLostFixtures += 1;
  if (on.summary.ledger.length > 0) affectedFixtures += 1;

  const rBefore = mdRates(all);
  const rAfter = mdRates(after);
  const changed =
    rBefore.n !== rAfter.n ||
    round(rBefore.totalAvg) !== round(rAfter.totalAvg) ||
    round(rBefore.cleanSheetRate) !== round(rAfter.cleanSheetRate);
  if (changed) modeOffDiffers += 1;

  const key = `${e.home}|${e.away}`;
  ledgers.push({ key, league: e.league ?? "", ledger: on.summary.ledger });

  if (on.summary.ledger.length > 0 || on.summary.htInferred > 0) {
    perFixture.push({
      key,
      league: e.league ?? "",
      kickoffUtc: e.kickoff_utc ?? null,
      mode: on.summary.mode,
      rules: on.summary.rules,
      reportedOnly: on.summary.reportedOnly,
      scraped: before.length,
      kept: after.length,
      excluded: on.summary.excluded,
      htInferred: on.summary.htInferred,
      allLost: on.summary.allLost,
      before: {
        ...rBefore,
        gfAvg: round(rBefore.gfAvg),
        gaAvg: round(rBefore.gaAvg),
        totalAvg: round(rBefore.totalAvg),
        cleanSheetRate: round(rBefore.cleanSheetRate),
        halfShare: round(rBefore.halfShare),
      },
      after: {
        ...rAfter,
        gfAvg: round(rAfter.gfAvg),
        gaAvg: round(rAfter.gaAvg),
        totalAvg: round(rAfter.totalAvg),
        cleanSheetRate: round(rAfter.cleanSheetRate),
        halfShare: round(rAfter.halfShare),
      },
      excludedBoxes: on.summary.ledger
        .filter((r) => r.excluded)
        .map((r) => ({ side: r.side, gf: r.gf, ga: r.ga, date: r.date, rule: r.rule })),
      ledgerLines: on.summary.ledger.map(formatMdLedgerRow),
    });
  }
}

// ── R5 clusters + per-league census ─────────────────────────────────────────
const clusters = detectFeedCorruptionClusters(ledgers, 3);

const byLeague = new Map();
for (const f of ledgers) {
  const corrupt = f.ledger.filter((r) => r.excluded).length;
  const flagged = f.ledger.filter((r) => !r.excluded && r.rule !== "MD-NULL").length;
  if (corrupt === 0 && flagged === 0) continue;
  const cur = byLeague.get(f.league) ?? {
    league: f.league,
    fixtures: 0,
    boxesExcluded: 0,
    boxesFlagged: 0,
  };
  cur.fixtures += 1;
  cur.boxesExcluded += corrupt;
  cur.boxesFlagged += flagged;
  byLeague.set(f.league, cur);
}
const leagueBreaks = [...byLeague.values()].sort(
  (a, b) =>
    b.boxesExcluded - a.boxesExcluded || b.fixtures - a.fixtures || a.league.localeCompare(b.league)
);

const report = {
  date: DATE,
  generatedAt: new Date().toISOString(),
  gate: {
    env: { screen: MD_SCREEN_ENV, soft: MD_SOFT_ENV },
    mode: cfg.mode,
    hardMaxTotal: cfg.hardMaxTotal,
    softMaxTotal: cfg.softMaxTotal,
    softEnforced: cfg.softEnforce,
  },
  totals: {
    fixturesScraped: index.events.length,
    fixturesWithMdDetails: ledgers.length,
    boxesScraped,
    boxesExcluded,
    boxesFlaggedOnly,
    htBackfilled,
    fixturesAffected: affectedFixtures,
    fixturesAllMdLost: allLostFixtures,
    /** Fixtures whose MD-derived rates actually move — the mispriced set. */
    fixturesRatesChanged: modeOffDiffers,
  },
  clusters,
  leagueBreaks,
  affected: perFixture.sort((a, b) => b.excluded - a.excluded || a.key.localeCompare(b.key)),
};

const outDir = join(ROOT, ".tmp/reports");
mkdirSync(outDir, { recursive: true });
const outPath = join(outDir, `md_screen_${DATE}.json`);
writeFileSync(outPath, JSON.stringify(report, null, 2), "utf8");

// biome-ignore lint/suspicious/noConsole: one-shot CLI diagnostics
console.log(
  `[md-screen] ${DATE} mode=${cfg.mode} soft=${cfg.softEnforce ? "on" : "shadow"} | ` +
    `boxes ${boxesScraped} scraped, ${boxesExcluded} EXCLUDED, ${boxesFlaggedOnly} flagged-only, ` +
    `${htBackfilled} HT backfilled | ${affectedFixtures} fixtures affected, ` +
    `${modeOffDiffers} with changed MD rates, ${allLostFixtures} all-MD-lost | ` +
    `${clusters.length} corruption clusters`
);
for (const c of clusters.slice(0, 10)) {
  // biome-ignore lint/suspicious/noConsole: one-shot CLI diagnostics
  console.log(
    `  cluster[${c.scope}] ${c.league ?? "(all leagues)"} ${c.date} ` +
      `modal ${c.modalShape} (total ${c.modalTotal}) across ${c.fixtures} fixtures`
  );
}
// biome-ignore lint/suspicious/noConsole: one-shot CLI diagnostics
console.log(`[md-screen] wrote ${outPath}`);
