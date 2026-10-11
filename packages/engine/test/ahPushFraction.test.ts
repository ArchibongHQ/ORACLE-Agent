// [2026-10-04] `pushFractionOf` — the refunded share of an AH bet's settled stake.
//
// History. The quarter rungs (0.25 / 0.75 / 2.25) first returned 0 (the digit
// "25" was decoded as 2.5, a margin integer goals never produce). The fix for
// that then AVERAGED the two legs' ratios, 0.5*P_a/(W_a+P_a) + 0.5*P_b/(W_b+P_b),
// which is only right when both legs have the same win+push mass. Settling the
// stake gives (P_a+P_b)/(W_a+W_b+P_a+P_b); the two differ on -0.25, +0.75 and
// -2.25 (6 of the 12 quarter types, both sides), where the average understated
// the push and so overstated EV.
//
// EXPECTATIONS ARE DERIVED, NOT PINS, AND NOT A RESTATEMENT OF THE CODE. Each
// expected fraction comes from a brute-force settlement simulation: walk every
// scoreline of the pricer's own Dixon-Coles grid, settle the stake exactly as a
// bookmaker does (a quarter line is half the stake on each adjacent half line,
// each half settling win / push / loss on its own), and take
// refunded-stake / (winning-stake + refunded-stake). The line each market type
// stands for is read from `AH_LADDER` — the source routing table `ahType` uses —
// not decoded from the type name's digits.

import { describe, expect, it } from "vitest";
import type { MarketType } from "../src/marketsV3/marketTypes.js";
import { AH_LADDER, buildMatrix, pushFractionOf } from "../src/marketsV3/oracleBetMarketEngine.js";

const L_H = 1.9;
const L_A = 1.1;
const RHO = -0.13;

type Cell = { h: number; a: number; p: number };

/** Every scoreline in the grid, weighted by its Dixon-Coles cell probability.
 *  Uses the pricer's own `buildMatrix`, so the oracle cannot drift from the
 *  scoreline model under test; the settlement logic below is independent. */
function grid(): Cell[] {
  const mat = buildMatrix(L_H, L_A, RHO);
  const cells: Cell[] = [];
  for (let h = 0; h < mat.length; h++) {
    for (let a = 0; a < mat[h]!.length; a++) {
      const p = mat[h]![a]!;
      if (p > 0) cells.push({ h, a, p });
    }
  }
  return cells;
}
const CELLS = grid();

const isQuarter = (line: number): boolean => Math.abs(line * 2 - Math.round(line * 2)) > 1e-9;

/** The stake legs of a bet at `line`: a quarter line is ½ on each adjacent half
 *  line (-2.25 -> -2.0 & -2.5; +0.75 -> +0.5 & +1.0); anything else is the full
 *  stake on the line itself. */
function stakeLegs(line: number): Array<{ line: number; stake: number }> {
  if (!isQuarter(line)) return [{ line, stake: 1 }];
  const down = Math.floor(line * 2) / 2;
  return [
    { line: down, stake: 0.5 },
    { line: down + 0.5, stake: 0.5 },
  ];
}

/** Brute-force settlement: expected winning and refunded STAKE of a bet. */
function settle(side: "home" | "away", line: number): { win: number; push: number } {
  let win = 0;
  let push = 0;
  for (const { h, a, p } of CELLS) {
    const raw = side === "home" ? h - a : a - h;
    for (const leg of stakeLegs(line)) {
      const m = raw + leg.line;
      if (m > 1e-9) win += p * leg.stake;
      else if (Math.abs(m) <= 1e-9) push += p * leg.stake;
    }
  }
  return { win, push };
}

function exactFraction(side: "home" | "away", line: number): number {
  const { win, push } = settle(side, line);
  return win + push > 0 ? push / (win + push) : 0;
}

/** The superseded formula: mean of the two legs' own push ratios. */
function averagedRatios(side: "home" | "away", line: number): number {
  const legs = stakeLegs(line);
  return legs.reduce((s, leg) => s + exactFraction(side, leg.line), 0) / legs.length;
}

/** Every AH type with the side and signed line the source ladder routes it from. */
const LADDER_CASES: Array<{ mt: MarketType; side: "home" | "away"; line: number }> =
  AH_LADDER.flatMap(([abs, hG, hR, aR, aG]) => [
    { mt: hG, side: "home" as const, line: -abs },
    { mt: hR, side: "home" as const, line: abs },
    { mt: aR, side: "away" as const, line: abs },
    { mt: aG, side: "away" as const, line: -abs },
  ]);

describe("pushFractionOf — exact half-stake settlement", () => {
  it("the grid is non-degenerate (a zeroed grid would pass every case below)", () => {
    const mass = CELLS.reduce((s, c) => s + c.p, 0);
    expect(mass).toBeGreaterThan(0.9);
    expect(mass).toBeLessThan(1.1);
    expect(CELLS.length).toBeGreaterThan(100);
  });

  it("the ladder is the full 40-type table", () => {
    // [2026-10-07] 36 → 40: ±2.5 ("250") joined the ladder as the 10th rung.
    expect(new Set(LADDER_CASES.map((c) => c.mt)).size).toBe(40);
  });

  it.each(LADDER_CASES)("$mt equals the brute-force settlement", ({ mt, side, line }) => {
    expect(pushFractionOf(mt, L_H, L_A, RHO)).toBeCloseTo(exactFraction(side, line), 12);
  });

  // The 6 quarter types where averaging ratios was wrong. Asserting the two
  // formulas are SEPARABLE here is what stops this test from passing against
  // the superseded implementation.
  const DIFFERING: ReadonlyArray<[MarketType, "home" | "away", number]> = [
    ["ah_home_minus025", "home", -0.25],
    ["ah_away_minus025", "away", -0.25],
    ["ah_home_plus075", "home", 0.75],
    ["ah_away_plus075", "away", 0.75],
    ["ah_home_minus25", "home", -2.25],
    ["ah_away_minus25", "away", -2.25],
  ];
  it.each(DIFFERING)("%s: exact push, not the mean of ratios", (mt, side, line) => {
    const exact = exactFraction(side, line);
    const avg = averagedRatios(side, line);
    expect(Math.abs(exact - avg)).toBeGreaterThan(1e-4);
    expect(exact).toBeGreaterThan(avg); // the average understated the refund
    expect(pushFractionOf(mt, L_H, L_A, RHO)).toBeCloseTo(exact, 12);
  });

  // The other 6 quarter types: one leg's win+push mass equals the other's, so
  // the two formulas coincide. Pinned so the claim "6 of 12" stays true.
  const COINCIDING: ReadonlyArray<[MarketType, "home" | "away", number]> = [
    ["ah_home_plus025", "home", 0.25],
    ["ah_away_plus025", "away", 0.25],
    ["ah_home_minus075", "home", -0.75],
    ["ah_away_minus075", "away", -0.75],
    ["ah_home_plus25", "home", 2.25],
    ["ah_away_plus25", "away", 2.25],
  ];
  it.each(COINCIDING)("%s: averaging happened to agree", (mt, side, line) => {
    expect(averagedRatios(side, line)).toBeCloseTo(exactFraction(side, line), 12);
    expect(pushFractionOf(mt, L_H, L_A, RHO)).toBeGreaterThan(0);
  });

  it("half lines report no push (a half-goal margin is unreachable)", () => {
    for (const { mt, line } of LADDER_CASES) {
      if (!isQuarter(line) && !Number.isInteger(line)) {
        expect(pushFractionOf(mt, L_H, L_A, RHO)).toBe(0);
      }
    }
  });

  it("the 2.25 rung is not confused with a 2.5 margin", () => {
    expect(exactFraction("home", -2.5)).toBe(0);
    expect(pushFractionOf("ah_home_minus25", L_H, L_A, RHO)).toBeGreaterThan(0.1);
  });

  it("DNB refunds the draw", () => {
    expect(pushFractionOf("dnb_home", L_H, L_A, RHO)).toBeCloseTo(exactFraction("home", 0), 12);
    expect(pushFractionOf("dnb_away", L_H, L_A, RHO)).toBeCloseTo(exactFraction("away", 0), 12);
  });

  it("a market that settles outright still reports no push", () => {
    for (const mt of ["over25", "under25", "btts_yes", "dc_1x", "match_result"]) {
      expect(pushFractionOf(mt, L_H, L_A, RHO)).toBe(0);
    }
  });
});
