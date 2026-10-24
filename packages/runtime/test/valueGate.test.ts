/** [V-3 made real — §4.6] The gate must be RED on the board that shipped on
 *  2026-10-24 and GREEN on a board that can justify itself. The bad-board fixture
 *  is the plan's own words: 39 STRONG rows at a mean EV of −3.15 % with nothing
 *  but the model basis behind them — the board `qcPass: true` used to wave
 *  through. */
import { describe, expect, it } from "vitest";
import { runValueGate, type ValueGateRow } from "../src/validationHarness.js";

/** 39 STRONG rows, odds 2.0, model EV = −3.15 % ⇒ modelProb = 0.48425, and no
 *  value basis anywhere on the artefact. */
function badBoard(): ValueGateRow[] {
  return Array.from({ length: 39 }, (_, i) => ({
    rowId: `H${i}|A${i}::Over 2.5 Goals`,
    market: "Over 2.5 Goals",
    tier: "STRONG",
    odds: 2,
    modelProb: (1 - 0.0315) / 2,
  }));
}

/** Same shape, but every row records the probability the board prices with. */
function justifiedBoard(): ValueGateRow[] {
  return badBoard().map((r) => ({ ...r, valueProb: 0.55 })); // +10.00 % at odds 2.0
}

const codes = (rows: ValueGateRow[], extra: { evFloor?: number } = {}): string[] =>
  runValueGate({ rows, ...extra }).map((f) => f.code);

describe("valueGate — §4.6 red/green", () => {
  it("RED: the plan's bad board (39 STRONG at −3.15 %, no value basis) fails", () => {
    const failures = runValueGate({ rows: badBoard() });
    expect(failures.length).toBeGreaterThan(0);
    expect(failures.map((f) => f.code)).toEqual(["unjustified_strong", "basis_coverage"]);
    const unjustified = failures[0]!;
    expect(unjustified.rowIds).toHaveLength(39);
    expect(unjustified.detail).toContain("-3.15%");
    expect(unjustified.detail).toContain("39 of 39 STRONG rows");
  });

  it("GREEN: a board whose STRONG rows carry a value basis and clear the floor passes", () => {
    expect(runValueGate({ rows: justifiedBoard() })).toEqual([]);
  });

  it("names the row when a STRONG row is negative on the value basis", () => {
    const rows = justifiedBoard();
    rows[7] = { ...rows[7]!, valueProb: 0.45 }; // −10.00 % at odds 2.0
    const failures = runValueGate({ rows });
    const neg = failures.find((f) => f.code === "negative_strong_ev");
    expect(neg).toBeDefined();
    expect(neg?.rowIds).toEqual([rows[7]!.rowId]);
    expect(neg?.detail).toContain("1 of 39 STRONG rows");
  });

  it("fails a positive mean that still sits under a raised floor", () => {
    expect(codes(justifiedBoard(), { evFloor: 0.05 })).toEqual([]); // +10 % > 5 %
    expect(codes(justifiedBoard(), { evFloor: 0.2 })).toEqual(["mean_ev_below_floor"]);
  });

  it("judges the SHIPPED value EV when the row records one", () => {
    const rows = justifiedBoard();
    rows[0] = { ...rows[0]!, ev: -0.5 }; // recorded number wins over 0.55 × 2 − 1
    const failures = runValueGate({ rows });
    expect(failures.some((f) => f.code === "negative_strong_ev")).toBe(true);
  });

  it("ignores every tier except STRONG, and an all-clear slate is not a failure", () => {
    const supported = badBoard().map((r) => ({ ...r, tier: "SUPPORTED" }));
    expect(runValueGate({ rows: supported })).toEqual([]);
    expect(runValueGate({ rows: [] })).toEqual([]);
  });
});
