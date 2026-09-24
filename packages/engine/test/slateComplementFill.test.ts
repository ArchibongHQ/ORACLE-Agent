/** [2026-09-22 N6 fix — owner call "flip everything"] The slate COMPLEMENT
 *  refill's invariants. The defect (N6): the tally-supremacy bar
 *  (`tallyScore >= 1`) filtered the slate so hard that the owner's locked
 *  50-fixture law was silently broken — 2026-09-22 shipped 5 rows of 81
 *  candidates while floor-passing tally-0.9 rows died, and tally-supremacy
 *  ranking buried them. The fix keeps the bar as the PRIMARY law and refills
 *  unfilled seats from evidence-present rows (VL floors + tally ≥
 *  VL.slateComplementMinTally).
 *
 *  These tests pin the four properties that must never regress:
 *    1. a primary (tally ≥ 1) row always outranks a refill row;
 *    2. an empty slate refills toward outputSize (the owner's 50-fixture law);
 *    3. a row with no verified indicator (tally 0 / sub-bar / non-finite)
 *       never boards;
 *    4. every boarder still clears the VL floors, and the funnel accounts for
 *       the refill exactly. */
import { describe, expect, it } from "vitest";
import { type OracleBetCandidate, selectLumpedSlate } from "../src/index.js";

function mk(overrides: Partial<OracleBetCandidate> = {}): OracleBetCandidate {
  return {
    home: "T1",
    away: "T2",
    league: "Premier League",
    kickoffUtc: "2026-09-22T19:00:00Z",
    market: "Over 2.5",
    marketType: "over25",
    bookOdds: 1.9,
    modelProb: 0.62,
    bookProb: 0.52,
    fairOdds: 1.92,
    ev: 0.08,
    edge: 0.08,
    flagCount: 3,
    flags: ["x"],
    gateReasons: [],
    gatePass: true,
    dqs: 80,
    consensus: 5,
    overallScore: 70,
    classification: "Recommended",
    tier: "B",
    occamPenalty: 0,
    regime: "balanced",
    rationale: "synthetic",
    source: "holistic",
    gem: false,
    ...overrides,
  } as OracleBetCandidate;
}

/** Distinct-fixture row (one row per fixture keeps the fill loop's ≤1 row per
 *  fixture contract out of the way). */
function row(i: number, overrides: Partial<OracleBetCandidate> = {}): OracleBetCandidate {
  return mk({ home: `H${i}`, away: `A${i}`, ...overrides });
}

describe("[2026-09-22 N6 fix] slate complement refill", () => {
  it("refill never displaces a primary row — leftover seats only", () => {
    const deduped = [
      row(1, { tallyScore: 3 }),
      row(2, { tallyScore: 2 }),
      row(3, { tallyScore: 0.9, ev: 0.4, flagCount: 5 }), // tempting refill
      row(4, { tallyScore: 0.6 }),
    ];
    const { selected, funnel } = selectLumpedSlate(deduped, 2);
    expect(selected).toHaveLength(2);
    expect(selected.map((s) => s.home)).toEqual(["H1", "H2"]);
    expect(selected.every((s) => s.slateComplement === undefined)).toBe(true);
    expect(funnel.complementEligible).toBe(2);
    expect(funnel.complementUsed).toBe(0);
    expect(funnel.cappedBySize).toBe(true);
  });

  it("the N6 regression: a 5-primary slate of 81 candidates refills toward 50", () => {
    const deduped: OracleBetCandidate[] = [];
    for (let i = 1; i <= 5; i++) deduped.push(row(i, { tallyScore: 2 }));
    for (let i = 6; i <= 81; i++) deduped.push(row(i, { tallyScore: 0.9 }));
    const { selected, selectedFixtures, funnel } = selectLumpedSlate(deduped, 50);
    expect(selected).toHaveLength(50); // the owner's lock, no longer broken
    expect(funnel.filled).toBe(50);
    expect(funnel.cappedBySize).toBe(true);
    expect(funnel.complementEligible).toBe(76);
    expect(funnel.complementUsed).toBe(45);
    expect(selected.slice(0, 5).every((s) => s.slateComplement === undefined)).toBe(true);
    expect(selected.slice(5).every((s) => s.slateComplement === true)).toBe(true);
    expect(selectedFixtures.size).toBe(selected.length); // one row per fixture
    // Invariant: every boarder clears BOTH VL floors (0.35 model / 40 DQS).
    for (const s of selected) {
      expect(s.modelProb ?? 0).toBeGreaterThanOrEqual(0.35);
      expect(s.dqs ?? 0).toBeGreaterThanOrEqual(40);
    }
  });

  it("an unverified row (tally 0, sub-bar or non-finite) never boards, seats free or not", () => {
    const deduped = [
      row(1, { tallyScore: 2 }),
      row(2, { tallyScore: 0 }),
      row(3, { tallyScore: 0.4 }),
      row(4, { tallyScore: Number.NaN }),
      row(5, { tallyScore: -3 }),
    ];
    const { selected, funnel } = selectLumpedSlate(deduped, 50);
    expect(selected).toHaveLength(1);
    expect(selected[0]?.home).toBe("H1");
    expect(funnel.complementEligible).toBe(0);
    expect(funnel.complementUsed).toBe(0);
    expect(funnel.tallyBarRejected).toBe(4);
    expect(funnel.cappedBySize).toBe(false);
  });

  it("refill rows keep the honesty flags honest (dataSupport false, methodology true)", () => {
    const deduped = [row(1, { tallyScore: 0.9 }), row(2, { tallyScore: 3 })];
    const { selected } = selectLumpedSlate(deduped, 50);
    const refill = selected.find((s) => s.home === "H1");
    const primary = selected.find((s) => s.home === "H2");
    expect(refill?.slateComplement).toBe(true);
    expect(refill?.dataSupport).toBe(false);
    expect(refill?.methodologyApplied).toBe(true); // a real tally ranked it
    expect(primary?.dataSupport).toBe(true);
    expect(primary?.slateComplement).toBeUndefined();
  });

  it("floor-failing rows are never eligible for the refill", () => {
    const deduped = [
      row(1, { tallyScore: 2 }),
      row(2, { tallyScore: 0.9, modelProb: 0.2 }), // fails VL.minModelProb
      row(3, { tallyScore: 0.9, dqs: 10 }), // fails VL.minDqsForSlate
    ];
    const { selected, funnel } = selectLumpedSlate(deduped, 50);
    expect(selected).toHaveLength(1);
    expect(funnel.complementEligible).toBe(0);
    expect(funnel.modelProbRejected).toBe(1);
    expect(funnel.dqsRejected).toBe(1);
  });

  // [2026-09-24 N6 replay pin] The selection law's closed form, pinned directly:
  // selected.length === min(outputSize, distinct seat count). A slate whose
  // seats are fewer than the owner's 50 stays honest (no filler padding —
  // seats ran out, the card says so); a slate with more seats caps at 50.
  it("pins selected === min(outputSize, seats): 30 seats → 30 rows; 60 seats → capped at 50", () => {
    const small = Array.from({ length: 30 }, (_, i) => row(i + 1, { tallyScore: 2 }));
    const a = selectLumpedSlate(small, 50);
    expect(a.selected).toHaveLength(30);
    expect(a.funnel.filled).toBe(30);
    expect(a.funnel.cappedBySize).toBe(false);
    expect(a.selected.every((s) => s.slateComplement === undefined)).toBe(true); // all primary

    const big = Array.from({ length: 60 }, (_, i) => row(i + 1, { tallyScore: 2 }));
    const b = selectLumpedSlate(big, 50);
    expect(b.selected).toHaveLength(50);
    expect(b.funnel.filled).toBe(50);
    expect(b.funnel.cappedBySize).toBe(true);
  });
});
