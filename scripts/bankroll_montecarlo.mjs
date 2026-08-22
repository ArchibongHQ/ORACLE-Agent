#!/usr/bin/env node
/** [Audit 2026] Bankroll Monte-Carlo harness — answers "how much of the
 *  bankroll is actually at risk under this staking plan?" BEFORE real money
 *  rides on ORACLE's edge estimates.
 *
 *  Simulates N seasons of a pick stream (win rate × average decimal odds)
 *  under three staking plans:
 *
 *    - flat      : fixed % of starting bankroll per bet
 *    - frac-kelly: fractional Kelly on the stated edge (default quarter-Kelly,
 *                  the standard robustness choice when the edge estimate is
 *                  itself uncertain — full Kelly's variance is brutal and its
 *                  assumptions never hold in practice)
 *    - proportional: fixed % of CURRENT bankroll per bet
 *
 *  Reports per plan: median final bankroll, 5th/95th percentile, max drawdown
 *  percentiles, and risk of ruin (bankroll dropping below the ruin floor).
 *
 *  Usage:
 *    node scripts/bankroll_montecarlo.mjs [--bets 200] [--edge 0.05]
 *        [--odds 2.10] [--sims 10000] [--start 100] [--ruin 20]
 *
 *  --edge is the model's estimated edge per bet (modelProb − fairProb), NOT
 *  the raw hit rate; hit rate is derived as p = (1+edge)·(1/odds), clamped.
 *  Feed it the Brier-calibrated probabilities from self_audit_calibration.mjs,
 *  not the engine's raw optimism.
 */
const args = process.argv.slice(2);
function argValue(flag, fallback) {
  const i = args.indexOf(flag);
  return i >= 0 && args[i + 1] ? args[i + 1] : fallback;
}

const BETS = Number(argValue("--bets", "200"));
const EDGE = Number(argValue("--edge", "0.05"));
const ODDS = Number(argValue("--odds", "2.1"));
const SIMS = Number(argValue("--sims", "10000"));
const START = Number(argValue("--start", "100"));
const RUIN_FLOOR = Number(argValue("--ruin", "20"));

if (!(ODDS > 1)) {
  console.error("[mc] --odds must be > 1");
  process.exit(1);
}
// Fair probability implied by the price; model probability = fair + edge.
const fairP = 1 / ODDS;
const p = Math.min(0.99, Math.max(0.01, fairP + EDGE));
const b = ODDS - 1; // net payout multiple for a winning bet

function simulate(stakeOf) {
  let ruined = 0;
  const finals = [];
  const maxDDs = [];
  for (let s = 0; s < SIMS; s++) {
    let bank = START;
    let peak = START;
    let dd = 0;
    for (let i = 0; i < BETS; i++) {
      if (bank < RUIN_FLOOR) break;
      const stake = stakeOf(bank, i);
      if (stake <= 0 || stake > bank) continue;
      if (Math.random() < p) bank += stake * b;
      else bank -= stake;
      if (bank > peak) peak = bank;
      const curDD = (peak - bank) / peak;
      if (curDD > dd) dd = curDD;
    }
    if (bank < RUIN_FLOOR) ruined++;
    finals.push(bank);
    maxDDs.push(dd);
  }
  finals.sort((a, c) => a - c);
  maxDDs.sort((a, c) => a - c);
  const q = (arr, f) => arr[Math.floor(f * (arr.length - 1))];
  return {
    median: q(finals, 0.5),
    p5: q(finals, 0.05),
    p95: q(finals, 0.95),
    dd50: q(maxDDs, 0.5),
    dd95: q(maxDDs, 0.95),
    ruin: ruined / SIMS,
  };
}

console.log(
  `[mc] bets=${BETS} odds=${ODDS.toFixed(2)} fairP=${(fairP * 100).toFixed(1)}% modelP=${(p * 100).toFixed(1)}% edge=${(EDGE * 100).toFixed(1)}pp sims=${SIMS}`
);
console.log(`[mc] start=${START} ruin-floor=${RUIN_FLOOR}`);
console.log(`
 plan          median   p5      p95     DD50    DD95    ruin%`);
const plans = [
  ["flat 2%", simulate(() => START * 0.02)],
  ["flat 5%", simulate(() => START * 0.05)],
  ["prop 2%", simulate((bank) => bank * 0.02)],
  ["prop 5%", simulate((bank) => bank * 0.05)],
  [
    "qtr-Kelly",
    simulate((bank) => {
      const kelly = (p * b - (1 - p)) / b; // f* = (pb−q)/b
      return Math.max(0, bank * kelly * 0.25);
    }),
  ],
];
for (const [name, r] of plans) {
  console.log(
    ` ${name.padEnd(12)} ${r.median.toFixed(1).padStart(6)} ${r.p5.toFixed(1).padStart(7)} ${r.p95.toFixed(1).padStart(7)} ${(r.dd50 * 100).toFixed(1).padStart(5)}% ${(r.dd95 * 100).toFixed(1).padStart(5)}% ${(r.ruin * 100).toFixed(2).padStart(5)}`
  );
}
console.log(`
[mc] read: DD95 is the drawdown you should EXPECT to live through once per ~20 seasons;`);
console.log(
  `[mc] ruin% above ~1-2% at your chosen floor means the staking plan is too aggressive for this edge.`
);
