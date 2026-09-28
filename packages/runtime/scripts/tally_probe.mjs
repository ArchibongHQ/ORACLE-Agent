#!/usr/bin/env node
/**
 * [E3a — 2026-09-27] The measurement that must land BEFORE any slot-definition
 * change: does the tally structurally prefer the HIGHER-variance expression of
 * identical evidence?
 *
 *  Hypothesis under test (plan §3.E3a): `goalsOver`'s thresholds are frozen at
 *  the 2.5/3.5 lines (G1 season-μ ≥ 2.8, G3 O2.5 ≥ 0.55, G5 O3.5 ≥ 0.4) while
 *  the CANDIDATE's line varies. Over 1.5 and Over 2.5 on one fixture therefore
 *  draw from the same bundle of slot reads, so Over 1.5 can never out-tally
 *  Over 2.5 — and the seat, whose law is argmax-tally, is pushed toward the
 *  tail. If that holds on live data, the family mix on the board is a MECHANICAL
 *  consequence of the slot definitions, not a judgement call — which is exactly
 *  the kind of finding that justifies the E3a fix (and forbids "prefer Over 1.5"
 *  as a policy override, which would break tally supremacy).
 *
 *  Read-only: loads the same sidecar the engine consumed, re-runs the engine's
 *  own analyzeFixture, and reports. Never writes the artifact or the page.
 *
 *  Usage: node packages/runtime/scripts/tally_probe.mjs [YYYY-MM-DD]
 */
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { analyzeFixture } from "@oracle/engine";
import { loadSportyBetIndex, toOracleEngineFixture } from "../dist/index.js";

const __dir = dirname(fileURLToPath(import.meta.url));
const ROOT = join(__dir, "../../..");
const DATE = process.argv[2] ?? new Date().toISOString().slice(0, 10);

try {
  const { existsSync } = await import("node:fs");
  const envPath = join(ROOT, ".env");
  if (existsSync(envPath)) process.loadEnvFile(envPath);
} catch {
  /* fail-open — the engine's own env reads decide */
}

/** Line families we compare: the mainline and the tail reading of one fixture's
 *  SAME goals evidence. `over 1.5` vs `over 2.5` is the pair the audit named. */
const lineKey = (market) => {
  const m = String(market ?? "").toLowerCase();
  if (/\bover\s*1\.5\b/.test(m)) return "o15";
  if (/\bover\s*2\.5\b/.test(m)) return "o25";
  if (/\bover\s*3\.5\b/.test(m)) return "o35";
  return null;
};

const index = await loadSportyBetIndex(DATE);
if (!index?.events?.length) {
  // biome-ignore lint/suspicious/noConsole: one-shot CLI diagnostics
  console.error(`no SportyBet sidecar events for ${DATE}`);
  process.exit(1);
}

const nowUtc = process.env.ORACLE_NOW_UTC ? new Date(process.env.ORACLE_NOW_UTC) : new Date();
const perFixture = [];
let analyzed = 0;

for (const e of index.events) {
  let analysis;
  try {
    analysis = analyzeFixture(toOracleEngineFixture(e), nowUtc);
  } catch {
    continue; // one hostile fixture must not abort the probe
  }
  if (analysis.status !== "ANALYZED") continue;
  analyzed += 1;
  const by = {};
  for (const c of analysis.candidates ?? []) {
    const k = lineKey(c.market);
    if (k) by[k] = c;
  }
  if (by.o15 && by.o25) {
    perFixture.push({
      fixture: `${e.home} v ${e.away}`,
      league: e.league ?? null,
      o15: {
        tally: by.o15.tallyScore ?? 0,
        matched: by.o15.tallyMatched ?? 0,
        total: by.o15.tallyTotal ?? 0,
        odds: by.o15.odds ?? null,
        mp: by.o15.modelProb ?? null,
      },
      o25: {
        tally: by.o25.tallyScore ?? 0,
        matched: by.o25.tallyMatched ?? 0,
        total: by.o25.tallyTotal ?? 0,
        odds: by.o25.odds ?? null,
        mp: by.o25.modelProb ?? null,
      },
      delta: (by.o15.tallyScore ?? 0) - (by.o25.tallyScore ?? 0),
    });
  }
}

const n = perFixture.length;
const deltas = perFixture.map((f) => f.delta).sort((a, b) => a - b);
const mean = n > 0 ? deltas.reduce((s, v) => s + v, 0) / n : 0;
const median = n > 0 ? deltas[Math.floor(n / 2)] : 0;
// delta = tally(O1.5) − tally(O2.5). POSITIVE ⇒ the mainline line carries the
// stronger tally; NEGATIVE ⇒ the seat is being steered toward the tail line.
const o15Wins = perFixture.filter((f) => f.delta > 0).length;
const o25Wins = perFixture.filter((f) => f.delta < 0).length;
const ties = perFixture.filter((f) => f.delta === 0).length;
// Denominator drift: the two lines examine different slot totals on some
// fixtures, which is itself attributable evidence (different side assembly),
// so it is reported rather than averaged away.
const denomDiffer = perFixture.filter((f) => f.o15.total !== f.o25.total).length;
const MIN_N = Number(process.env.ORACLE_TALLY_PROBE_MIN_N ?? 20);

/** Slot-level explanation: which ids each reading verifies, so the delta is
 *  attributable rather than merely observed. */
const explain = (() => {
  const s = perFixture[0];
  return s ? { fixture: s.fixture, o15: s.o15, o25: s.o25 } : null;
})();

const report = {
  date: DATE,
  generatedAt: new Date().toISOString(),
  fixturesAnalyzed: analyzed,
  fixturesWithBothLines: n,
  o15OutTallies: o15Wins,
  o25OutTallies: o25Wins,
  ties,
  denominatorDiffers: denomDiffer,
  deltaMean: Number(mean.toFixed(4)),
  deltaMedian: median,
  deltaMin: deltas[0] ?? null,
  deltaMax: deltas[n - 1] ?? null,
  /** Verdict, stated honestly for the sample actually collected. A structural
   *  claim needs breadth, so a thin day reports INSUFFICIENT SAMPLE rather than
   *  promoting one fixture's arithmetic into a conclusion. */
  structuralVerdict:
    n < MIN_N
      ? `INSUFFICIENT SAMPLE (n=${n} < ${MIN_N}) — instrument shipped; accumulate one run per day before acting`
      : o25Wins / n >= 0.9
        ? "CONFIRMED — O1.5 is structurally disfavoured (a policy-free slot fix is justified)"
        : o25Wins / n >= 0.6
          ? "PARTIAL — the tail line out-tallies the mainline more often than not; inspect the per-fixture table"
          : "NOT CONFIRMED — the mix is not explained by frozen thresholds",
  sample: explain,
  fixtures: perFixture.sort((a, b) => a.delta - b.delta),
};

const outDir = join(ROOT, ".tmp", "reports");
mkdirSync(outDir, { recursive: true });
const outPath = join(outDir, `tally_probe_${DATE}.json`);
writeFileSync(outPath, JSON.stringify(report, null, 2), "utf8");

// biome-ignore lint/suspicious/noConsole: one-shot CLI report
console.log(
  `[tally-probe] ${DATE} analyzed=${analyzed} comparable=${n} | O1.5 out-tallies O2.5 on ${o15Wins}/${n}` +
    ` (ties ${ties}) | delta mean ${mean.toFixed(3)} median ${median} min ${deltas[0] ?? "-"} max ${deltas[n - 1] ?? "-"}`
);
// biome-ignore lint/suspicious/noConsole: one-shot CLI report
console.log(`[tally-probe] ${report.structuralVerdict}`);
if (explain)
  // biome-ignore lint/suspicious/noConsole: one-shot CLI report
  console.log(
    `[tally-probe] sample ${explain.fixture}: O1.5 tally ${explain.o15.tally} (${explain.o15.matched}/${explain.o15.total}) ` +
      `vs O2.5 tally ${explain.o25.tally} (${explain.o25.matched}/${explain.o25.total})`
  );
// biome-ignore lint/suspicious/noConsole: one-shot CLI report
console.log(`[tally-probe] wrote ${outPath}`);
