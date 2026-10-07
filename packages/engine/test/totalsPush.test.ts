// [2026-10-05] Push-aware EV for refundable TOTALS (whole + quarter lines).
//
// Same defect class as the AH conditional-unit fix (#173): whole-line totals
// (over/under 10/20/30/40) priced W+½P and quarter totals (175/225/275/325)
// blended two W+½P legs, while `pushAwareEvOf` expects P(win | no push) — and
// `pushStakeSplitOf` returned null so EV fell back to plain p·odds-1, booking
// every refund as a loss. Python prices the same markets exactly
// (`tot_ou` → (over, under, push); `p_cond = p_win/(p_win+p_loss)`;
// `ev_ship = (1-p_push)·(p_ship·odds-1)`).
//
// Expectations are DERIVED from a brute-force settlement over the pricer's own
// Dixon-Coles grid (independent of the code under test), never pinned.

import { describe, expect, it } from "vitest";
import {
  buildMatrix,
  marketProbFromLambda,
  pushAwareEvOf,
  sumWhere,
} from "../src/marketsV3/oracleBetMarketEngine.js";
import { isPushCapableMarket } from "../src/marketsV3/selectionV3.js";

const LAMBDAS = [
  { lH: 1.0, lA: 1.6 },
  { lH: 1.85, lA: 1.25 },
  { lH: 0.75, lA: 0.6 },
] as const;
const RHO = -0.13;

/** Brute-force (over, push, under) mass for a totals line off the grid. */
function totSplit(lH: number, lA: number, line: number): { w: number; p: number; l: number } {
  const mat = buildMatrix(lH, lA, RHO);
  const over = sumWhere(mat, (h, a) => h + a > line);
  const push = sumWhere(mat, (h, a) => Math.abs(h + a - line) < 1e-9);
  return { w: over, p: push, l: 1 - over - push };
}

describe("totals conditional unit", () => {
  it("whole-line totals price P(over | no push) = W/(W+L)", () => {
    for (const { lH, lA } of LAMBDAS) {
      for (const [mt, line] of [
        ["over20", 2],
        ["over10", 1],
        ["over30", 3],
      ] as const) {
        const s = totSplit(lH, lA, line);
        expect(marketProbFromLambda(lH, lA, mt as never)).toBeCloseTo(s.w / (s.w + s.l), 6);
      }
    }
  });

  it("quarter totals price the pooled conditional over both halves", () => {
    for (const { lH, lA } of LAMBDAS) {
      for (const [mt, lo, hi] of [
        ["over225", 2, 2.5],
        ["over175", 1.5, 2],
      ] as const) {
        const a = totSplit(lH, lA, lo);
        const b = totSplit(lH, lA, hi);
        const pooled = (a.w + b.w) / (a.w + b.w + a.l + b.l);
        expect(marketProbFromLambda(lH, lA, mt as never)).toBeCloseTo(pooled, 6);
      }
    }
  });

  it("over+under sum to 1 on every refundable totals line", () => {
    for (const { lH, lA } of LAMBDAS) {
      for (const pair of [
        ["over20", "under20"],
        ["over225", "under225"],
      ] as const) {
        const po = marketProbFromLambda(lH, lA, pair[0] as never)!;
        const pu = marketProbFromLambda(lH, lA, pair[1] as never)!;
        expect(po + pu).toBeCloseTo(1, 6);
      }
    }
  });
});

describe("totals push-aware EV", () => {
  it("pushAwareEvOf matches brute-force settlement EV on whole lines", () => {
    for (const { lH, lA } of LAMBDAS) {
      const s = totSplit(lH, lA, 2);
      const p = s.w / (s.w + s.l);
      const odds = 1.95;
      const expected = s.w * (odds - 1) - s.l;
      expect(pushAwareEvOf("over20", p, odds, lH, lA, RHO)).toBeCloseTo(expected, 6);
    }
  });

  it("pushAwareEvOf matches brute-force settlement EV on quarter lines", () => {
    for (const { lH, lA } of LAMBDAS) {
      const a = totSplit(lH, lA, 2);
      const b = totSplit(lH, lA, 2.5);
      // Half stake on each half: EV = ½·EV(2.0-half) + ½·EV(2.5-half).
      const w = 0.5 * (a.w + b.w);
      const l = 0.5 * (a.l + b.l);
      const odds = 1.95;
      const expected = w * (odds - 1) - l;
      const p = (a.w + b.w) / (a.w + b.w + a.l + b.l);
      expect(pushAwareEvOf("over225", p, odds, lH, lA, RHO)).toBeCloseTo(expected, 6);
    }
  });

  it("isPushCapableMarket covers refundable totals, not half lines", () => {
    for (const mt of ["over20", "under20", "over225", "under225", "over10", "over30"]) {
      expect(isPushCapableMarket(mt)).toBe(true);
    }
    for (const mt of ["over25", "under15", "over05", "team_home_over15"]) {
      expect(isPushCapableMarket(mt)).toBe(false);
    }
  });
});
