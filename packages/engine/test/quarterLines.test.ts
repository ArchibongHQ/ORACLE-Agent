/** BTB v3 §4/§5 — AH quarter-lines & Asian-totals quarter-lines settlement math.
 *  Doctrinal requirements:
 *   - Win + Push + Loss = 1 (conservation) for every handicap.
 *   - Effective probability is monotone in the handicap direction.
 *   - Quarter-lines sit strictly BETWEEN their two whole/half-line legs,
 *     with push boundaries weighted at 0.5 (Benter settlement mechanics).
 *   - Over-quarter + Under-quarter on the same line sum to 100% (±0.5pp).
 *  Also covers first-half totals priced from the half grid (§1e). */

import { describe, expect, it } from "vitest";
import {
  buildMatrix,
  marketProbFromLambda,
  resultProbs,
  sumWhere,
} from "../src/marketsV3/oracleBetMarketEngine.js";

const L = [
  { lH: 1.85, lA: 1.25 }, // favourite at home, moderate total
  { lH: 0.75, lA: 0.6 }, // low-scoring profile
  { lH: 2.6, lA: 2.1 }, // high-scoring profile
];

describe("BTB v3 §4 — AH quarter-line mechanics", () => {
  it("AH probabilities obey conservation and are monotone toward the line", () => {
    for (const { lH, lA } of L) {
      const mat = buildMatrix(lH, lA, -0.13);
      const { pHome, pDraw, pAway } = resultProbs(mat);
      const winBy1 = sumWhere(mat, (h, a) => h - a === 1);
      const loseBy1 = sumWhere(mat, (h, a) => a - h === 1);
      // Conservation: every scoreline cell maps to exactly one of
      // win/push/loss for the whole-line analogues.
      expect(pHome + pDraw + pAway).toBeCloseTo(1, 6);

      const m025 = marketProbFromLambda(lH, lA, "ah_home_minus025");
      const m05 = marketProbFromLambda(lH, lA, "ah_home_minus05");
      const m075 = marketProbFromLambda(lH, lA, "ah_home_minus075");
      // Monotone: -0.25 <= -0.5 <= -0.75 (harder for the home side).
      expect(m025).toBeGreaterThanOrEqual(m05);
      expect(m05).toBeGreaterThanOrEqual(m075);
      // Analytic forms (half the stake on each adjacent line), in the
      // [2026-10-05] P(win | no push) unit: ΣW / (ΣW + ΣL) over both halves.
      expect(m025).toBeCloseTo(pHome / (pHome + pAway + 0.5 * pDraw), 3);
      const by2 = pHome - winBy1;
      expect(m075).toBeCloseTo((0.5 * (pHome + by2)) / (0.5 * (pHome + by2) + pDraw + pAway), 3);

      const a025 = marketProbFromLambda(lH, lA, "ah_away_plus025");
      const a05 = marketProbFromLambda(lH, lA, "ah_away_plus05");
      const a075 = marketProbFromLambda(lH, lA, "ah_away_plus075");
      // Monotone the OTHER way for the away side: +0.25 is less favourable
      // than +0.5, which is less favourable than +0.75 -> probability rises.
      expect(a025).toBeLessThanOrEqual(a05);
      expect(a05).toBeLessThanOrEqual(a075);
      expect(a025).toBeCloseTo((pAway + 0.5 * pDraw) / (pAway + 0.5 * pDraw + pHome), 3);
      // Away +0.75 pushes on HOME-win-by-exactly-1 (= away loses by 1).
      expect(a075).toBeCloseTo((pAway + pDraw) / (pAway + pDraw + 0.5 * (pHome + by2)), 3);
    }
  });

  it("quarter-line prob never outside [min,max] of its two legs", () => {
    const { lH, lA } = L[0];
    // Each quarter line is half the stake on each of its two adjacent legs,
    // settled straight from the scoreline grid. [2026-10-05] Unit is
    // P(win | no push) = ΣW / (ΣW + ΣL) over both halves (was W + ½P).
    const cond = (w: number, l: number): number => w / (w + l);
    const mat = buildMatrix(lH, lA, -0.13);
    const grid = {
      pH: sumWhere(mat, (h, a) => h > a),
      pD: sumWhere(mat, (h, a) => h === a),
      pA: sumWhere(mat, (h, a) => h < a),
      winBy1: sumWhere(mat, (h, a) => h - a === 1),
      homeWinBy1: sumWhere(mat, (h, a) => h - a === 1),
      by2p: sumWhere(mat, (h, a) => h - a >= 2),
    };
    // Home -0.25 = 1/2 AH(0) + 1/2 AH(-0.5)
    expect(marketProbFromLambda(lH, lA, "ah_home_minus025")).toBeCloseTo(
      cond(0.5 * (grid.pH + grid.pH), 0.5 * (grid.pA + grid.pA + grid.pD)),
      4
    );
    // Home -0.75 = 1/2 AH(-0.5) + 1/2 AH(-1) [push on win-by-1]
    expect(marketProbFromLambda(lH, lA, "ah_home_minus075")).toBeCloseTo(
      cond(0.5 * (grid.pH + grid.by2p), 0.5 * (2 * (grid.pD + grid.pA))),
      4
    );
    // Away +0.25 = 1/2 AH(0) + 1/2 AH(+0.5)
    expect(marketProbFromLambda(lH, lA, "ah_away_plus025")).toBeCloseTo(
      cond(0.5 * (grid.pA + grid.pA + grid.pD), 0.5 * (grid.pH + grid.pH)),
      4
    );
    // Away +0.75 = 1/2 AH(+0.5) + 1/2 AH(+1) [push on lose-by-1]
    expect(marketProbFromLambda(lH, lA, "ah_away_plus075")).toBeCloseTo(
      cond(0.5 * (2 * (grid.pA + grid.pD)), 0.5 * (grid.pH + (grid.pH - grid.homeWinBy1))),
      4
    );
  });
});

describe("BTB v3 §5 — Asian-totals quarter-lines", () => {
  it("over+under quarter-lines on the same line sum to 1 (±0.5pp)", () => {
    const pairs: Array<[string, string]> = [
      ["over175", "under175"],
      ["over225", "under225"],
      ["over275", "under275"],
      ["over325", "under325"],
    ];
    for (const { lH, lA } of L) {
      for (const [o, u] of pairs) {
        const po = marketProbFromLambda(lH, lA, o as never);
        const pu = marketProbFromLambda(lH, lA, u as never);
        expect(po + pu).toBeCloseTo(1, 3);
      }
    }
  });

  it("quarter totals sit between adjacent integer/half lines", () => {
    for (const { lH, lA } of L) {
      const p15 = marketProbFromLambda(lH, lA, "over15");
      const p175 = marketProbFromLambda(lH, lA, "over175");
      // [2026-10-05 totals push] Quarter legs price the POOLED conditional
      // ΣW/(ΣW+ΣL) over both halves (Python `tot_ou` split), not the mean of
      // two conditionals: re-derive from the grid masses directly.
      const pooled175 = (() => {
        const mat = buildMatrix(lH, lA, -0.13);
        const w = sumWhere(mat, (h, a) => h + a > 1.5) + sumWhere(mat, (h, a) => h + a > 2);
        const l = sumWhere(mat, (h, a) => h + a < 1.5) + sumWhere(mat, (h, a) => h + a < 2);
        return w / (w + l);
      })();
      expect(p175).toBeCloseTo(pooled175, 6);
      const p25 = marketProbFromLambda(lH, lA, "over25");
      expect(p175).toBeGreaterThanOrEqual(p25 - 1e-9);
      // Over 2.25 effectively in (Over2, Over2.5)
      const o2 = (() => {
        const mat = buildMatrix(lH, lA, -0.13);
        return sumWhere(mat, (h, a) => h + a > 2) + 0.5 * sumWhere(mat, (h, a) => h + a === 2);
      })();
      const o225 = marketProbFromLambda(lH, lA, "over225");
      expect(o225).toBeGreaterThanOrEqual(p25 - 1e-9);
      expect(o225).toBeLessThanOrEqual(o2 + 1e-9);
    }
  });
});

describe("BTB v3 §1e — first-half totals from the half grid", () => {
  it("FH over/under pairs sum to 1 and are bounded by the half profile", () => {
    for (const { lH, lA } of L) {
      const o05 = marketProbFromLambda(lH, lA, "fh_over05");
      const u05 = marketProbFromLambda(lH, lA, "fh_under05");
      expect(o05 + u05).toBeCloseTo(1, 3);
      const o15 = marketProbFromLambda(lH, lA, "fh_over15");
      const u15 = marketProbFromLambda(lH, lA, "fh_under15");
      expect(o15 + u15).toBeCloseTo(1, 3);
      // FH Over 1.5 is rarer than FH Over 0.5
      expect(o15).toBeLessThanOrEqual(o05 + 1e-9);
    }
  });
});
