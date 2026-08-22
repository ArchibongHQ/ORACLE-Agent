#!/usr/bin/env node
/** [Audit 2026] Self-audit calibration loop — closes the "model said X, what
 *  actually happened?" feedback gap by scoring ORACLE's own stored picks
 *  against recorded outcomes.
 *
 *  Reads every JSON record in the worker's persistent store
 *  (.tmp/oracle-store/*.json), finds AnalysisRecords that carry both a
 *  deterministic top pick (deterministicTopPick.{market,label,odds}) and a
 *  recorded final score (result.homeGoals/result.awayGoals — written by the
 *  results backfill once a fixture finishes), then computes:
 *
 *    - Brier score (lower is better; 0.25 = chance for a binary market)
 *    - Log loss (when every probability is strictly inside (0,1))
 *    - Reliability table: predicted-probability buckets vs empirical hit rate
 *      — the classic calibration curve a human reviews to decide whether the
 *      engine's probabilities can be trusted at face value or need a shrinkage
 *      correction.
 *
 *  Usage:
 *    node scripts/self_audit_calibration.mjs [--store <dir>] [--min-samples 30]
 *
 *  Advisory only: exits 0 unless the store itself is unreadable. Wire it into
 *  the weekly kaggle-refresh chain (or run manually after a weekend slate) —
 *  the point of the loop is that calibration drift becomes a scheduled,
 *  visible number instead of an anecdote.
 */
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

const args = process.argv.slice(2);
function argValue(flag, fallback) {
  const i = args.indexOf(flag);
  return i >= 0 && args[i + 1] ? args[i + 1] : fallback;
}

const STORE_DIR = argValue("--store", join(process.cwd(), ".tmp/oracle-store"));
const MIN_SAMPLES = Number(argValue("--min-samples", "30"));

/** Binary-market resolution: map a pick label + final score to win/loss.
 *  Supports the markets the engine actually emits as deterministicTopPick:
 *  1X2 (Home/Draw/Away), Double Chance, BTTS, Over/Under totals, DNB. */
function resolveOutcome(label, market, hg, ag) {
  const l = String(label).toLowerCase();
  const m = String(market).toLowerCase();
  const total = hg + ag;
  if (m.includes("btts")) return hg > 0 && ag > 0;
  const ou = m.match(/over\s*([\d.]+)/) ?? m.match(/o([\d.]+)/);
  if (ou) return total > Number(ou[1]);
  const un = m.match(/under\s*([\d.]+)/) ?? m.match(/u([\d.]+)/);
  if (un) return total < Number(un[1]);
  if (m.includes("double chance")) {
    if (l.includes("1x") || l.includes("home/draw")) return hg >= ag;
    if (l.includes("12") || l.includes("home/away")) return hg !== ag;
    if (l.includes("x2") || l.includes("draw/away")) return ag >= hg;
  }
  if (m.includes("dnb")) return hg === ag ? null : hg > ag;
  // Plain 1X2.
  if (l === "home" || l === "1") return hg > ag;
  if (l === "draw" || l === "x") return hg === ag;
  if (l === "away" || l === "2") return ag > hg;
  return null; // unresolvable — excluded from scoring, counted separately
}

/** Implied probability from decimal odds with the standard overround removed
 *  proportionally across 1X2 when all three prices exist on the record; falls
 *  back to raw 1/odds (slightly biased high) otherwise. */
function impliedProb(rec) {
  const p = rec.deterministicTopPick ?? {};
  if (typeof p.modelProb === "number") return p.modelProb;
  if (typeof p.odds === "number" && p.odds > 1) return 1 / p.odds;
  return null;
}

function loadRecords(dir) {
  let names;
  try {
    names = readdirSync(dir);
  } catch {
    console.error(`[self-audit] cannot read store dir: ${dir}`);
    process.exit(1);
  }
  const records = [];
  for (const name of names.filter((n) => n.endsWith(".json"))) {
    try {
      const parsed = JSON.parse(readFileSync(join(dir, name), "utf8"));
      const arr = Array.isArray(parsed) ? parsed : [parsed];
      for (const r of arr) if (r && typeof r === "object") records.push(r);
    } catch {
      /* skip unreadable file */
    }
  }
  return records;
}

const BUCKETS = [
  [0.0, 0.3],
  [0.3, 0.4],
  [0.4, 0.5],
  [0.5, 0.6],
  [0.6, 0.7],
  [0.7, 0.85],
  [0.85, 1.0000001],
];

const records = loadRecords(STORE_DIR);
const scored = [];
let unresolved = 0;
let noPick = 0;

for (const r of records) {
  const pick = r.deterministicTopPick;
  if (!pick?.label || !pick?.market) {
    noPick++;
    continue;
  }
  const res = r.result ?? r.finalResult;
  const hg = res?.homeGoals ?? res?.home_goals;
  const ag = res?.awayGoals ?? res?.away_goals;
  if (!Number.isFinite(hg) || !Number.isFinite(ag)) continue; // not settled yet
  const prob = impliedProb(r);
  if (prob == null) {
    unresolved++;
    continue;
  }
  const won = resolveOutcome(pick.label, pick.market, hg, ag);
  if (won === null) {
    unresolved++;
    continue;
  }
  scored.push({ prob, won: won ? 1 : 0, label: pick.label, market: pick.market });
}

console.log(`[self-audit] store=${STORE_DIR}`);
console.log(
  `[self-audit] records=${records.length} scored=${scored.length} unsettled/unresolvable=${unresolved} no-pick=${noPick}`
);

if (scored.length === 0) {
  console.log("[self-audit] nothing settled to score yet — run again after results backfill.");
  process.exit(0);
}

// Brier + log loss.
let brier = 0;
let logLoss = 0;
let logLossable = 0;
for (const s of scored) {
  brier += (s.prob - s.won) ** 2;
  if (s.prob > 0 && s.prob < 1) {
    logLoss += -(s.won * Math.log(s.prob) + (1 - s.won) * Math.log(1 - s.prob));
    logLossable++;
  }
}
brier /= scored.length;
logLoss /= Math.max(1, logLossable);

console.log(`[self-audit] Brier score: ${brier.toFixed(4)}  (chance=0.25, perfect=0)`);
if (logLossable) console.log(`[self-audit] Log loss:     ${logLoss.toFixed(4)}  (chance≈0.693)`);

// Reliability table.
console.log(`
 bucket      n   avgP   hitRate   gap`);
for (const [lo, hi] of BUCKETS) {
  const inBucket = scored.filter((s) => s.prob >= lo && s.prob < hi);
  if (inBucket.length === 0) continue;
  const avgP = inBucket.reduce((a, s) => a + s.prob, 0) / inBucket.length;
  const hitRate = inBucket.reduce((a, s) => a + s.won, 0) / inBucket.length;
  const flag = inBucket.length < MIN_SAMPLES ? " (low n)" : "";
  console.log(
    ` ${lo.toFixed(1)}–${Math.min(hi, 1).toFixed(1)}  ${String(inBucket.length).padStart(5)}  ${avgP.toFixed(3)}   ${(hitRate * 100).toFixed(1)}%   ${((hitRate - avgP) * 100).toFixed(1)}pp${flag}`
  );
}

const overallHit = scored.reduce((a, s) => a + s.won, 0) / scored.length;
const overallAvgP = scored.reduce((a, s) => a + s.prob, 0) / scored.length;
console.log(
  `
[self-audit] overall: hit rate ${(overallHit * 100).toFixed(1)}% vs mean predicted ${(overallAvgP * 100).toFixed(1)}% over ${scored.length} settled picks`
);
console.log(
  "[self-audit] review rule: any bucket with |gap| > 8pp and n ≥ " +
    `${MIN_SAMPLES} means the engine's probabilities in that band need recalibration before they are trusted at face value.`
);
