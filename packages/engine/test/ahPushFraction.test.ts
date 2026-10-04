// [2026-10-04] `pushFractionOf` returned 0 for all three QUARTER rungs of the AH
// ladder (0.25 / 0.75 / 2.25), so every one of them was booked as though it
// settled outright.
//
// A quarter line is half the stake on each of two adjacent half lines, and one
// of them refunds:
//   -0.25 = half on  0.0 + half on -0.5 -> the LEVEL leg pushes on a draw
//   -0.75 = half on -0.5 + half on -1.0 -> the -1.0 leg pushes on a 1-goal margin
//   -2.25 = half on -2.0 + half on -2.5 -> the -2.0 leg pushes on a 2-goal margin
//
// On the test grid the -2.25 rung refunds on ~20% of scorelines and was reported
// as 0. That is the E9 defect class — the plan's §3 records a DNB row shipped at
// +9.5% EV whose push-aware EV was -21.4% — and it survived here because the
// digit-to-line decoding sent "25" to 2.5, a margin that integer goals can never
// produce, which made the bug look like a correct zero.
//
// EXPECTATIONS ARE DERIVED, NOT PINS. Each expected fraction is computed from the
// scoreline matrix directly: count the cells each leg wins on, pushes on and
// loses on, and take push/(win+push). A hand-copied number would have been
// copied out of the buggy code.

import { describe, expect, it } from "vitest";
import { buildMatrix, pushFractionOf } from "../src/marketsV3/oracleBetMarketEngine.js";

const L_H = 1.9;
const L_A = 1.1;
const RHO = -0.13;

/** Every scoreline in the grid, weighted by its Dixon-Coles cell probability.
 *  Uses the pricer's own `buildMatrix`, so the oracle cannot drift from the code
 *  under test — and `ahWinPushSplit` reads the same matrix. */
function grid(): Array<{ h: number; a: number; p: number }> {
  const mat = buildMatrix(L_H, L_A, RHO);
  const cells: Array<{ h: number; a: number; p: number }> = [];
  for (let h = 0; h < mat.length; h++) {
    for (let a = 0; a < mat[h]!.length; a++) {
      const p = mat[h]![a]!;
      if (p > 0) cells.push({ h, a, p });
    }
  }
  return cells;
}

/** push / (win + push) for a single half line, counted off the scorelines. */
function fractionOfLine(
  cells: ReturnType<typeof grid>,
  side: "home" | "away",
  line: number
): number {
  let win = 0;
  let push = 0;
  for (const { h, a, p } of cells) {
    const margin = side === "home" ? h + line - a : a + line - h;
    if (margin > 1e-9) win += p;
    else if (Math.abs(margin) <= 1e-9) push += p;
  }
  const total = win + push;
  return total > 0 ? push / total : 0;
}

/** Half the stake on each adjacent half line. */
function fractionOfQuarter(
  cells: ReturnType<typeof grid>,
  side: "home" | "away",
  line: number
): number {
  const hi = Math.round(line * 2) / 2;
  const lo = hi - 0.5;
  return (fractionOfLine(cells, side, lo) + fractionOfLine(cells, side, hi)) / 2;
}

const CELLS = grid();

describe("pushFractionOf — every refundable AH rung reports its refund", () => {
  it("the grid is non-degenerate (a zeroed grid would pass every case below)", () => {
    const mass = CELLS.reduce((s, c) => s + c.p, 0);
    expect(mass).toBeGreaterThan(0.9);
    expect(mass).toBeLessThan(1.1);
    expect(CELLS.length).toBeGreaterThan(100);
  });

  // The three rungs that were wrong.
  it("ah_home_minus025 (-0.25) refunds on a draw", () => {
    expect(pushFractionOf("ah_home_minus025", L_H, L_A, RHO)).toBeCloseTo(
      fractionOfQuarter(CELLS, "home", -0.25),
      10
    );
    expect(pushFractionOf("ah_home_minus025", L_H, L_A, RHO)).toBeGreaterThan(0);
  });

  it("ah_home_minus075 (-0.75) refunds on a 1-goal margin", () => {
    expect(pushFractionOf("ah_home_minus075", L_H, L_A, RHO)).toBeCloseTo(
      fractionOfQuarter(CELLS, "home", -0.75),
      10
    );
    expect(pushFractionOf("ah_home_minus075", L_H, L_A, RHO)).toBeGreaterThan(0);
  });

  it("ah_home_minus25 (-2.25) refunds on a 2-goal margin", () => {
    // The headline case: ~20% of scorelines on this grid land on that margin.
    expect(pushFractionOf("ah_home_minus25", L_H, L_A, RHO)).toBeCloseTo(
      fractionOfQuarter(CELLS, "home", -2.25),
      10
    );
    expect(pushFractionOf("ah_home_minus25", L_H, L_A, RHO)).toBeGreaterThan(0.1);
  });

  // Mirrored rungs (home -0.25 vs away +0.25) push on the SAME event, but this
  // function returns push/(win+push) of each bet's OWN mass, and the home side
  // wins far more often on this grid — so the two fractions are legitimately
  // different numbers. What must hold is that each equals its own side's
  // derivation; asserting equality between them would assert a falsehood.
  it("each mirrored rung is derived against its own side", () => {
    const cases: ReadonlyArray<[string, "home" | "away", number]> = [
      ["ah_home_minus025", "home", -0.25],
      ["ah_away_plus025", "away", 0.25],
      ["ah_home_plus025", "home", 0.25],
      ["ah_away_minus025", "away", -0.25],
      ["ah_home_minus075", "home", -0.75],
      ["ah_away_plus075", "away", 0.75],
      ["ah_home_plus075", "home", 0.75],
      ["ah_away_minus075", "away", -0.75],
      ["ah_home_minus25", "home", -2.25],
      ["ah_away_plus25", "away", 2.25],
      ["ah_home_plus25", "home", 2.25],
      ["ah_away_minus25", "away", -2.25],
    ];
    for (const [mt, side, line] of cases) {
      expect(pushFractionOf(mt, L_H, L_A, RHO)).toBeCloseTo(
        fractionOfQuarter(CELLS, side, line),
        10
      );
      expect(pushFractionOf(mt, L_H, L_A, RHO)).toBeGreaterThan(0);
    }
  });

  // The rungs that were already right, pinned so the fix cannot overshoot into
  // them — a quarter blend must not leak onto a half line.
  it("half lines report no push (a half-goal margin is unreachable)", () => {
    for (const mt of [
      "ah_home_minus05",
      "ah_home_plus05",
      "ah_home_minus15",
      "ah_home_plus15",
      "ah_home_minus35",
      "ah_home_plus35",
      "ah_away_minus05",
      "ah_away_plus15",
      "ah_away_minus35",
    ]) {
      expect(pushFractionOf(mt, L_H, L_A, RHO)).toBe(0);
    }
  });

  it("whole lines report the push on their exact margin", () => {
    for (const [mt, side, line] of [
      ["ah_home_minus1", "home", -1],
      ["ah_home_plus1", "home", 1],
      ["ah_home_minus2", "home", -2],
      ["ah_home_plus3", "home", 3],
      ["ah_away_minus3", "away", -3],
    ] as const) {
      expect(pushFractionOf(mt, L_H, L_A, RHO)).toBeCloseTo(
        fractionOfLine(CELLS, side as "home" | "away", line),
        10
      );
      expect(pushFractionOf(mt, L_H, L_A, RHO)).toBeGreaterThan(0);
    }
  });

  it("DNB refunds the draw", () => {
    expect(pushFractionOf("dnb_home", L_H, L_A, RHO)).toBeCloseTo(
      fractionOfLine(CELLS, "home", 0),
      10
    );
    expect(pushFractionOf("dnb_away", L_H, L_A, RHO)).toBeCloseTo(
      fractionOfLine(CELLS, "away", 0),
      10
    );
  });

  it("a market that settles outright still reports no push", () => {
    for (const mt of ["over25", "under25", "btts_yes", "dc_1x", "match_result"]) {
      expect(pushFractionOf(mt, L_H, L_A, RHO)).toBe(0);
    }
  });

  it("the 2.25 rung is not confused with a 2.5 margin", () => {
    // The regression in one assertion: a 2.5-goal margin is unreachable, so if
    // the code decodes "25" as 2.5 it gets a structural 0 here and this fails.
    const asTwoPointFive = fractionOfLine(CELLS, "home", -2.5);
    expect(asTwoPointFive).toBe(0);
    expect(pushFractionOf("ah_home_minus25", L_H, L_A, RHO)).toBeGreaterThan(asTwoPointFive);
  });
});
