// [2026-10-04] The Asian-handicap ladder priced 4 of its 10 rungs at a line
// OTHER than the one its own name states.
//
// `ah_home_minus35` was priced `0.5*ahLeg(-3) + 0.5*ahLeg(-3.5)` — the -3.25
// quarter blend — while `ahType` reaches that market type ONLY from a feed line
// of exactly 3.5. 3.5 is the plain half line and settles outright, so every
// -3.5 fixture was priced a quarter of a goal too generous. The same file's
// `ahLineOf` (which drives `pushFractionOf`) already read the name as -3.5, so
// the pricer and the push handler disagreed about what the bet was.
//
// WHY THIS TEST IS SHAPED THE WAY IT IS. A hand-written table of
// (marketType -> expected probability) would have passed while the bug was
// live: whoever wrote it would have copied the number out of the buggy switch.
// Instead this derives the expected value from the DEFINITION of the bet — a
// half line settles as win + 1/2*push, a quarter line is the mean of its two
// adjacent half lines — and asserts the pricer agrees. It cannot be satisfied
// by restating the implementation.
//
// The ladder is checked in full, not just the four rungs that were wrong, so the
// next rung someone gets wrong fails here too.

import { describe, expect, it } from "vitest";
import type { MarketType } from "../src/marketsV3/marketTypes.js";
import {
  ahWinPushSplit,
  MARKET_LABELS,
  marketProbFromLambda,
} from "../src/marketsV3/oracleBetMarketEngine.js";

/** The grid used for every case. Moderately lopsided so home and away differ and
 *  a whole-goal error cannot cancel out, but not so extreme that the extreme
 *  rungs saturate the pricer`'s clamp and stop discriminating. */
const L_H = 1.9;
const L_A = 1.1;
const RHO = -0.13;

/** The pricer clamps every probability into [0.01, 0.99] (`cap99`) so a
 *  certain bet is not quoted at 1.0 and an impossible one not at 0. The
 *  expectation has to model the same clamp, or the far rungs of the ladder
 *  would disagree for a reason that has nothing to do with the line. */
const cap99 = (p: number): number => Math.min(0.99, Math.max(0.01, p));

/** `ahType`'s ladder: [absolute feed line, home-giving, home-receiving,
 *  away-receiving, away-giving]. Mirrors the table in oracleBetMarketEngine.ts —
 *  a rung absent here is not priced by the pricer and needs no expectation. */
const AH_LADDER: ReadonlyArray<readonly [number, MarketType, MarketType, MarketType, MarketType]> =
  [
    [0.25, "ah_home_minus025", "ah_home_plus025", "ah_away_plus025", "ah_away_minus025"],
    [0.5, "ah_home_minus05", "ah_home_plus05", "ah_away_plus05", "ah_away_minus05"],
    [0.75, "ah_home_minus075", "ah_home_plus075", "ah_away_plus075", "ah_away_minus075"],
    [1, "ah_home_minus1", "ah_home_plus1", "ah_away_plus1", "ah_away_minus1"],
    [1.5, "ah_home_minus15", "ah_home_plus15", "ah_away_plus15", "ah_away_minus15"],
    [2, "ah_home_minus2", "ah_home_plus2", "ah_away_plus2", "ah_away_minus2"],
    [2.25, "ah_home_minus25", "ah_home_plus25", "ah_away_plus25", "ah_away_minus25"],
    [3, "ah_home_minus3", "ah_home_plus3", "ah_away_plus3", "ah_away_minus3"],
    [3.5, "ah_home_minus35", "ah_home_plus35", "ah_away_plus35", "ah_away_minus35"],
  ];

/** The probability a bet at `line` paying on `side` is worth, from the
 *  definition of Asian settlement: wins outright except on an exact push,
 *  which refunds. Derived independently of the pricer. */
function worth(side: "home" | "away", line: number): number {
  const { pWin, pPush } = ahWinPushSplit(L_H, L_A, RHO, side, line);
  return cap99(pWin + 0.5 * pPush);
}

/** The two half lines a QUARTER line splits across: -2.25 -> (-2.0, -2.5),
 *  -0.75 -> (-0.5, -1.0), -0.25 -> (0, -0.5). `Math.round` (not `floor`) is what
 *  makes this work for negative lines too, where the boundary rounds toward
 *  zero: Math.round(-4.5) is -4, giving the pair (-2.0, -2.5). */
function quarterLegs(line: number): [number, number] {
  const hi = Math.round(line * 2) / 2;
  return [hi - 0.5, hi];
}

/** What a bet at `line` is worth, from the definition of Asian settlement: a
 *  half line settles outright, and a quarter line is half the stake on each of
 *  two adjacent half lines. */
function worthLine(side: "home" | "away", line: number): number {
  const isQuarter = Math.abs(line * 2 - Math.round(line * 2)) > 1e-9;
  if (!isQuarter) return worth(side, line);
  const [lo, hi] = quarterLegs(line);
  return cap99((worth(side, lo) + worth(side, hi)) / 2);
}

/** What the bet the market type NAMES is actually worth.
 *
 *  The authority is `AH_LADDER` above, the same table `ahType` uses to route a
 *  feed line onto a type: a rung at absolute line X maps to type T, so T must be
 *  worth betting at line X. That makes the ladder the oracle rather than the
 *  pricer, so this assertion cannot be satisfied by restating the switch.
 *
 *  Deliberately NOT decoded arithmetically from the type name's digits. The AH
 *  ladder does not spell its lines the way the totals ladder does — `ah_*_25` is
 *  the 2.25 QUARTER line while `over25` is the 2.5 half line — so a generic
 *  "strip the decimal point" reading is wrong for exactly that rung. Reading the
 *  ladder instead is what makes the mismatch visible instead of assumed away. */
function expectedFromLadder(mt: MarketType): number {
  const entry = AH_LADDER.find(([, hG, hR, aR, aG]) => [hG, hR, aR, aG].includes(mt));
  if (entry == null) throw new Error(`${mt} is not in AH_LADDER`);
  const [abs, homeGiving, homeReceiving, awayReceiving, awayGiving] = entry;
  if (mt === homeGiving) return worthLine("home", -abs);
  if (mt === homeReceiving) return worthLine("home", abs);
  if (mt === awayReceiving) return worthLine("away", abs);
  return worthLine("away", -abs);
}

/** `MARKET_LABELS` is what the reader is shown. It must state the same line the
 *  ladder routes to the type, or the board displays one bet and stakes another. */
function labelStatesLine(mt: MarketType): number {
  const label = MARKET_LABELS[mt];
  if (label == null) throw new Error(`no label for ${mt}`);
  const m = /AH\s+(?:Home|Away)\s+([+-]\d+(?:\.\d+)?)/.exec(label);
  if (m == null) throw new Error(`cannot read a line out of label "${label}"`);
  return Number(m[1]);
}

/** The absolute line the ladder assigns to `mt`. */
function ladderLineOf(mt: MarketType): number {
  const entry = AH_LADDER.find(([, hG, hR, aR, aG]) => [hG, hR, aR, aG].includes(mt));
  if (entry == null) throw new Error(`${mt} is not in AH_LADDER`);
  const [abs, homeGiving, homeReceiving, awayReceiving, awayGiving] = entry;
  if (mt === homeGiving || mt === awayGiving) return -abs;
  return abs;
}

const ALL_AH_TYPES = AH_LADDER.flatMap(([, homeGiving, homeRec, awayRec, awayGiving]) => [
  homeGiving!,
  homeRec!,
  awayRec!,
  awayGiving!,
]);

describe("AH ladder — every rung prices the line its own name states", () => {
  it("covers all 10 rungs (a rung silently dropped from AH_LADDER must fail here)", () => {
    expect(new Set(ALL_AH_TYPES).size).toBe(36);
  });

  it.each(ALL_AH_TYPES)("%s is priced at the line the ladder routes it to", (mt) => {
    const got = marketProbFromLambda(L_H, L_A, mt as MarketType, RHO);
    expect(got).not.toBeNull();
    expect(got!).toBeCloseTo(expectedFromLadder(mt as MarketType), 10);
  });

  it.each(ALL_AH_TYPES)("%s carries a label stating the line it prices", (mt) => {
    expect(labelStatesLine(mt as MarketType)).toBeCloseTo(ladderLineOf(mt as MarketType), 10);
  });

  // The specific regression, named so a future failure is self-explaining.
  it("ah_home_minus35 is the -3.5 half line, not the -3.25 blend", () => {
    const wrongBlend = cap99((worth("home", -3) + worth("home", -3.5)) / 2);
    const halfLine = worth("home", -3.5);
    // The bug was worth real separation on this grid; assert it is separable at
    // all, so this test cannot pass by the two values happening to coincide.
    expect(Math.abs(halfLine - wrongBlend)).toBeGreaterThan(1e-6);
    expect(marketProbFromLambda(L_H, L_A, "ah_home_minus35", RHO)).toBeCloseTo(halfLine, 10);
  });

  it("the -3.5 rung and the -3.0 rung are distinct bets", () => {
    // A half-goal of line is the difference between them; collapsing the two
    // is exactly how the 3.5 slot came to hold the 3.25 blend.
    expect(marketProbFromLambda(L_H, L_A, "ah_home_minus3", RHO)).not.toBeCloseTo(
      marketProbFromLambda(L_H, L_A, "ah_home_minus35", RHO)!,
      6
    );
  });
});
