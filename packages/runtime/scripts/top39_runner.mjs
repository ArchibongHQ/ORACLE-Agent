#!/usr/bin/env node
/**
 * ORACLE Top-39 runner - [2026-08-29 W3] now a THIN CLI SHIM.
 *
 * All orchestration logic (sidecar load, news/platform/consensus/calibration
 * opts assembly, engine slate, JSON persistence + immutable archive, HTML
 * render) lives in ONE place: packages/runtime/src/top39Pipeline.ts - shared
 * verbatim by the worker cron (sendDailyFixtureReport) and this CLI. The
 * engine (packages/engine/src/marketsV3/oracleBetMarketEngine.ts) remains the
 * ONLY code that analyses fixtures and produces bet markets.
 *
 * Usage (PowerShell, from repo root):
 *   cd packages/runtime; node scripts/top39_runner.mjs 2026-08-07
 *   ORACLE_NOW_UTC=... node scripts/top39_runner.mjs 2026-08-28  (re-runs)
 */
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { runTop39Pipeline } from "../dist/index.js";

const __dir = dirname(fileURLToPath(import.meta.url));
const ROOT = join(__dir, "../../..");
const DATE = process.argv[2] ?? new Date().toISOString().slice(0, 10);

const result = await runTop39Pipeline({
  date: DATE,
  root: ROOT,
  ...(process.env.ORACLE_NOW_UTC ? { nowUtc: new Date(process.env.ORACLE_NOW_UTC) } : {}),
});

if (!result) {
  console.error(`ERROR: no SportyBet fixtures available for ${DATE}`);
  process.exit(1);
}

console.log(`Slate viable: ${result.viableCount} | selected: ${result.selectedCount}`);
console.log(`JSON: ${result.jsonPath}`);
if (result.archivePath) console.log(`Archive: ${result.archivePath}`);
if (result.htmlPath) console.log(`HTML:  ${result.htmlPath}`);

// Legacy console summary: read back the persisted JSON and print the ranked
// picks so the CLI stays useful for spot-checks.
const payload = JSON.parse(readFileSync(result.jsonPath, "utf8"));
console.log(`\n=== MERGED ENGINE TOP ${payload.selectedTop39.length} (consensus ranked) ===`);
payload.selectedTop39.forEach((c, i) => {
  const odds = c.odds ?? 0;
  const evPct = (c.ev ?? 0) * 100;
  console.log(
    `${i + 1}. ${c.home} v ${c.away} | ${c.market} @ ${odds.toFixed(2)} | ` +
      `model ${((c.modelProb ?? 0) * 100).toFixed(1)}% | EV ${evPct >= 0 ? "+" : ""}${evPct.toFixed(1)}% | ` +
      `DQS ${c.dqs ?? 0} | ${c.tier ?? "?"}${c.lowVariance ? " [LV]" : ""}`
  );
});
if ((payload.reserves ?? []).length > 0) {
  console.log(`\n=== RESERVES (just outside) ===`);
  payload.reserves.forEach((c, i) => {
    console.log(`R${i + 1}. ${c.home} v ${c.away} | ${c.market} @ ${(c.odds ?? 0).toFixed(2)}`);
  });
}
