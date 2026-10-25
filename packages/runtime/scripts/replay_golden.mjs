#!/usr/bin/env node
/**
 * [2026-10-02 — ORACLE overhaul P0/G1] Golden replay CLI.
 *
 * Re-runs the FULL selection path against the frozen 2026-10-02 sidecar
 * (`docs/evidence/golden/2026-10-02/sportybet_sidecar_2026-10-02.trimmed.json.gz`)
 * with a frozen clock, and writes a board + slip snapshot under
 * `.tmp/replay/<date>/`. Nothing is booked, sent, or written outside that
 * directory — the replay is the measurement instrument every later phase is
 * scored against (plan §5 P0/G1–G3, acceptance numbers in §1.3).
 *
 * Usage (repo root):
 *   pnpm replay:golden
 *   node packages/runtime/scripts/replay_golden.mjs [sidecarPath] [date]
 *   node packages/runtime/scripts/replay_golden.mjs --date 2026-10-03
 *
 * `--date <d>` selects a registered golden day (GOLDEN_DAYS): its sidecar, its
 * frozen clock and its output dir. With no `--date` the 2026-10-02 behaviour is
 * unchanged (positional sidecarPath/date still work).
 */
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const ROOT = join(here, "..", "..", "..");
// pathToFileURL, not join: Node's ESM loader rejects a bare "C:\…" specifier.
const runtime = await import(
  pathToFileURL(join(ROOT, "packages", "runtime", "dist", "index.js")).href
);

const argv = process.argv.slice(2);
const di = argv.indexOf("--date");
const flagDate = di >= 0 ? argv[di + 1] : undefined;
if (di >= 0 && !flagDate) {
  console.error("[replay] --date needs a value (YYYY-MM-DD)");
  process.exit(2);
}
if (di >= 0) argv.splice(di, 2);
const day = flagDate ? runtime.goldenDay(flagDate) : undefined;

const sidecar = argv[0] ?? day?.sidecarPath ?? runtime.GOLDEN_SIDECAR_PATH;
const date = argv[1] ?? day?.date ?? runtime.GOLDEN_DATE;
const nowUtc = day?.nowUtc ?? runtime.GOLDEN_NOW_UTC;

const index = runtime.buildGoldenIndex(sidecar, date);
console.log(`[replay] golden sidecar ${sidecar}`);
console.log(`[replay] ${index.events.length} events, date ${index.date}`);

const outDir = join(ROOT, ".tmp", "replay", date);
mkdirSync(outDir, { recursive: true });

// Booking is a Playwright/browser side effect and Telegram is a network call:
// both are hard-off for a replay (the artifacts are the point, not the code).
process.env.ENABLE_SPORTYBET_BOOKING = "false";
// [2026-10-04 P8] The replay stays HERMETIC: `ts` (no Python spawn) unless the
// caller explicitly sets ORACLE_ENGINE. The default flag is `shadow`, which would
// otherwise make a replay wait on (and depend on) the Python engine.
if (!process.env.ORACLE_ENGINE?.trim()) process.env.ORACLE_ENGINE = "ts";

const started = Date.now();
const result = await runtime.runTop39Pipeline({
  date,
  root: ROOT,
  index,
  outDir,
  // [2026-10-03 P0 / 2026-10-04 P8 — engine-merge seam] The frozen sidecar path,
  // the frozen clock AND analyst "replay" are stated explicitly, so a Python spawn
  // gets `--sidecar <golden> --now <GOLDEN_NOW_UTC> --analyst replay`. Without
  // them a replay silently used the live sidecar and the host clock — the exact
  // drift plan §4.2 calls out.
  ...runtime.goldenEngineOpts(sidecar, nowUtc),
});

if (!result) {
  console.error(`[replay] no board produced for ${date}`);
  process.exit(1);
}

const board = JSON.parse(readFileSync(result.jsonPath, "utf8"));
const rows = board.selectedTop39 ?? [];
const slips = board.slipPolicy?.codes ?? [];

// [G2] Compact, committable board snapshot: row identity + the priced fields
// only. The full payload is 47 MB (rawFixtures carries the whole catalogue for
// 224 events) and must never enter git; the baseline a later phase diffs
// against only needs the rows and their numbers.
const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
const baselineRows = rows.map((r, i) => ({
  rank: i + 1,
  home: r.home,
  away: r.away,
  league: r.league ?? null,
  kickoffUtc: r.kickoffUtc ?? null,
  market: r.market,
  marketType: r.marketType ?? null,
  bookOdds: num(r.bookOdds) ?? num(r.odds),
  modelProb: num(r.modelProb),
  marketFair: num(r.marketFair),
  ev: num(r.ev),
  edge: num(r.edge),
  tier: r.tier ?? null,
  track: r.track ?? null,
  pivotedFrom: r.pivotedFrom ?? null,
}));
const baseline = {
  date,
  nowUtc,
  generatedBy: "pnpm replay:golden (unmodified code = baseline)",
  fixturesAnalyzed: board.fixturesAnalyzed ?? null,
  viableCount: board.viableCount ?? null,
  boardSize: baselineRows.length,
  ceiling: board.boardCounts?.ceiling ?? null,
  familyMix: baselineRows.reduce((acc, r) => {
    const k = String(r.marketType ?? "unknown");
    acc[k] = (acc[k] ?? 0) + 1;
    return acc;
  }, {}),
  meanEv: baselineRows.length
    ? baselineRows.reduce((s, r) => s + (r.ev ?? 0), 0) / baselineRows.length
    : null,
  meanModelProb: baselineRows.length
    ? baselineRows.reduce((s, r) => s + (r.modelProb ?? 0), 0) / baselineRows.length
    : null,
  rows: baselineRows,
};
writeFileSync(join(outDir, "baseline.json"), `${JSON.stringify(baseline, null, 2)}\n`);

const summary = {
  date,
  nowUtc,
  sidecar,
  elapsedMs: Date.now() - started,
  fixturesAnalyzed: board.fixturesAnalyzed ?? null,
  viableCount: board.viableCount ?? null,
  boardSize: rows.length,
  ceiling: board.boardCounts?.ceiling ?? null,
  familyMix: baseline.familyMix,
  meanEv: baseline.meanEv,
  meanModelProb: baseline.meanModelProb,
  htmlPath: result.htmlPath ?? null,
  htmlBytes: result.htmlPath ? readFileSync(result.htmlPath).length : null,
  slips: slips.map((s) => ({
    kind: s.kind,
    label: s.label,
    legs: s.legs.length,
    combinedOdds: s.combinedOdds,
    hitProbModel: s.hitProbModel,
  })),
  caption: result.caption ?? null,
  noBet: result.noBet ?? false,
};

writeFileSync(join(outDir, "board.json"), JSON.stringify(board, null, 2));
writeFileSync(join(outDir, "slips.json"), JSON.stringify(slips, null, 2));
writeFileSync(join(outDir, "summary.json"), `${JSON.stringify(summary, null, 2)}\n`);

// Formatted first, then interpolated: biome's useTemplate forbids building a
// string with `+` inside a template placeholder, and two nested ternaries
// inline were hard to read anyway. Values and separators are unchanged.
const evText = summary.meanEv == null ? "n/a" : `${(summary.meanEv * 100).toFixed(2)}%`;
const htmlText =
  summary.htmlBytes == null ? "none" : `${(summary.htmlBytes / 1024 / 1024).toFixed(1)}MB`;

console.log(
  `[replay] board=${summary.boardSize}/${summary.ceiling} viable=${summary.viableCount} ` +
    `meanEV=${evText} ` +
    `html=${htmlText} ` +
    `slips=[${summary.slips.map((s) => `${s.kind}:${s.legs}`).join(", ")}] in ${summary.elapsedMs}ms`
);
console.log(
  `[replay] wrote ${join(outDir, "board.json")} + slips.json + summary.json + baseline.json`
);
if (summary.caption) {
  console.log(`[replay] caption (${summary.caption.length} chars, limit 1024):`);
  console.log(summary.caption);
}
