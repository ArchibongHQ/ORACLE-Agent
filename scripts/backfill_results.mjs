#!/usr/bin/env node
/** [Audit 2026] Results backfill — owner action #2, activates the calibration loop.
 *
 *  resolveDay() writes ResolutionRecord[] (with final scores) to the store but
 *  never stamps those scores back onto the originating AnalysisRecords, so
 *  self_audit_calibration.mjs (which reads result.homeGoals/result.awayGoals
 *  off analysis records) starves even though resolutions exist.
 *
 *  This job is a pure offline join — no network calls:
 *    resolutionRecords.fixtureId → analysisRecords[].result
 *
 *  Idempotent: records that already carry a result are left untouched; only
 *  records whose fixtureId has a resolution AND no stamped result are updated,
 *  and the file is written back once, atomically (tmp+rename).
 *
 *  Usage:
 *    node scripts/backfill_results.mjs [--store <dir>] [--dry-run]
 */
import { existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const args = process.argv.slice(2);
function argValue(flag, fallback) {
  const i = args.indexOf(flag);
  return i >= 0 && args[i + 1] ? args[i + 1] : fallback;
}
function hasFlag(flag) {
  return args.includes(flag);
}

const STORE_DIR = argValue("--store", join(process.cwd(), ".tmp/oracle-store"));
const DRY_RUN = hasFlag("--dry-run");
const ANALYSIS_FILE = join(STORE_DIR, "oracle_v2026_analysis.json");
const RESOLUTION_FILE = join(STORE_DIR, "oracle_v2026_resolution.json");

if (!existsSync(ANALYSIS_FILE)) {
  process.stderr.write(`[backfill] no analysis store at ${ANALYSIS_FILE} — nothing to do
`);
  process.exit(0);
}
if (!existsSync(RESOLUTION_FILE)) {
  process.stderr.write(
    `[backfill] no resolution store at ${RESOLUTION_FILE} — run resolve first, then re-run this
`
  );
  process.exit(0);
}

/** Load an array-of-records store file. Tolerates both a bare array and a
 *  {records: [...]} wrapper shape. */
function loadRecords(file) {
  const raw = JSON.parse(readFileSync(file, "utf8"));
  if (Array.isArray(raw)) return raw;
  if (raw && Array.isArray(raw.records)) return raw.records;
  return null;
}

const analysis = loadRecords(ANALYSIS_FILE);
const resolutions = loadRecords(RESOLUTION_FILE);
if (!Array.isArray(analysis) || !Array.isArray(resolutions)) {
  process.stderr.write(
    `[backfill] unexpected store shape — expected record arrays
`
  );
  process.exit(1);
}

// Latest resolution wins (re-resolves can append duplicates).
const byFixture = new Map();
for (const r of resolutions) {
  if (!r || typeof r.fixtureId !== "string") continue;
  const hg = r.homeGoals;
  const ag = r.awayGoals;
  // ResolutionRecords may carry score nested (score.fullTime) in some shapes.
  const altHg = r.score?.fullTime?.home;
  const altAg = r.score?.fullTime?.away;
  const homeGoals = Number.isFinite(hg) ? hg : Number.isFinite(altHg) ? altHg : undefined;
  const awayGoals = Number.isFinite(ag) ? ag : Number.isFinite(altAg) ? altAg : undefined;
  if (!Number.isFinite(homeGoals) || !Number.isFinite(awayGoals)) continue;
  byFixture.set(r.fixtureId, {
    homeGoals,
    awayGoals,
    actualResult:
      r.actualResult ?? (homeGoals > awayGoals ? "home" : homeGoals < awayGoals ? "away" : "draw"),
    resolvedAt: r.resolvedAt ?? r.runId ?? null,
  });
}

let matched = 0;
let alreadyStamped = 0;
let unresolved = 0;
for (const rec of analysis) {
  if (!rec || typeof rec.fixtureId !== "string") continue;
  if (rec.result && Number.isFinite(rec.result.homeGoals)) {
    alreadyStamped++;
    continue;
  }
  const res = byFixture.get(rec.fixtureId);
  if (!res) {
    unresolved++;
    continue;
  }
  rec.result = { ...res, source: "backfill" };
  matched++;
}

process.stdout.write(
  `[backfill] analysis=${analysis.length} resolutions=${byFixture.size} ` +
    `stamped=${matched} already-stamped=${alreadyStamped} still-unresolved=${unresolved}
`
);

if (DRY_RUN || matched === 0) {
  process.stdout.write(
    `[backfill] dry-run or nothing to stamp — store not modified
`
  );
  process.exit(0);
}

// Atomic-ish write: tmp + rename so a crash mid-write can't truncate the store.
mkdirSync(STORE_DIR, { recursive: true });
const tmp = `${ANALYSIS_FILE}.tmp`;
writeFileSync(tmp, JSON.stringify(analysis));
renameSync(tmp, ANALYSIS_FILE);
process.stdout.write(`[backfill] wrote ${matched} stamped results → ${ANALYSIS_FILE}
`);
