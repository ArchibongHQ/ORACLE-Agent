/** [2026-09-14 E7+E9 — v3 X/H-7/B-6] Confidence grading + Strength Index.
 *
 *  Locks the computed grade (never narrated) and the best-first sort:
 *    - A: family ≥5 indicators, ALL scoring rows n≥3, T1 (tier A/B), price
 *      within ~10% of fair, zero negative modifiers, no descent.
 *    - B: family 4–5 indicators, n≥2, T1/T2/T3.
 *    - C: family at bar, any n=1 row, descent, corner rows (≤0.25%), or a
 *      negative H-7 modifier (E7: caps at C regardless of count).
 *  bindStakeGrade: A⇒≤1.5%, B⇒tier, C⇒≤0.5% (corners ≤0.25%), applied as
 *  min(grade-bound, row stake) — an E4-thin row is never upgraded.
 */
import { describe, expect, it } from "vitest";
import {
  bindStakeGrade,
  gradeRow,
  strengthIndex,
  tallyScoreToCount,
} from "../src/confidenceGrade.js";

const base = {
  indicatorCount: 5,
  nHome: 5,
  nAway: 5,
  tier: "A",
  negativeModifier: null,
  descent: false,
  priceVsFair: 0.05,
  isCorners: false,
};

describe("[E7+E9] gradeRow — the v3 X boundary table", () => {
  it("5-count / n≥3 / T1 / clean / price ≈ fair ⇒ A", () => {
    expect(gradeRow(base)).toBe("A");
  });

  it("E7: a negative H-7 modifier caps at C regardless of count", () => {
    expect(gradeRow({ ...base, negativeModifier: "H-5 pivot-value-fail: …" })).toBe("C");
  });

  it("descent rows are C (the seat came off a lower ladder rung)", () => {
    expect(gradeRow({ ...base, descent: true })).toBe("C");
  });

  it("any n=1 scoring row ⇒ C; a missing row is fail-open (not thin)", () => {
    expect(gradeRow({ ...base, nHome: 1 })).toBe("C");
    expect(gradeRow({ ...base, nAway: 1 })).toBe("C");
    expect(gradeRow({ ...base, nHome: null, nAway: null })).toBe("A");
  });

  it("price beyond ~10% of fair drops A to B; tier C/D drops A too", () => {
    expect(gradeRow({ ...base, priceVsFair: 0.14 })).toBe("B");
    expect(gradeRow({ ...base, tier: "C" })).toBe("B");
  });

  it("4-count with n≥2 ⇒ B (T1/T2/T3) but D/E tier ⇒ C; at-bar ⇒ C", () => {
    expect(gradeRow({ ...base, indicatorCount: 4, nHome: 2, nAway: 2, tier: "B" })).toBe("B");
    expect(gradeRow({ ...base, indicatorCount: 4, nHome: 2, nAway: 2, tier: "D" })).toBe("C");
    expect(gradeRow({ ...base, indicatorCount: 3 })).toBe("C");
  });

  it("corner rows are always C (≤0.25% binding)", () => {
    expect(gradeRow({ ...base, isCorners: true })).toBe("C");
  });
});

describe("[2026-09-19 tally-supremacy] tallyScoreToCount — weighted→integer", () => {
  it("each full 1.0 of weight is one indicator; ≥0.5 remainder rounds up", () => {
    expect(tallyScoreToCount(3.0)).toBe(3);
    expect(tallyScoreToCount(3.4)).toBe(3);
    expect(tallyScoreToCount(3.6)).toBe(4);
    expect(tallyScoreToCount(1.4)).toBe(1);
  });

  it("ANY stamped score counts as at least one indicator (slate tallyBar parity)", () => {
    expect(tallyScoreToCount(0.4)).toBe(1);
    expect(tallyScoreToCount(1.0)).toBe(1);
  });

  it("absent/non-finite scores degrade to 0 (legacy candidates fail-open)", () => {
    expect(tallyScoreToCount(null)).toBe(0);
    expect(tallyScoreToCount(undefined)).toBe(0);
    expect(tallyScoreToCount(Number.NaN)).toBe(0);
  });
});

describe("[E7+E9] bindStakeGrade — min(grade-bound, row stake)", () => {
  it("A ⇒ ≤1.5% cap; B ⇒ tier stake; C ⇒ ≤0.5%; corners ⇒ ≤0.25%", () => {
    expect(bindStakeGrade("A", 2.0, false)).toBe(1.5);
    expect(bindStakeGrade("A", 1.2, false)).toBe(1.2);
    expect(bindStakeGrade("B", 0.8, false)).toBe(0.8);
    expect(bindStakeGrade("C", 1.2, false)).toBe(0.5);
    expect(bindStakeGrade("C", 1.2, true)).toBe(0.25);
  });

  it("E4 reconcile: a thin row's halved stake is NEVER upgraded by its grade", () => {
    // A-grade row whose stake was E4-halved to 0.3% stays 0.3%
    expect(bindStakeGrade("A", 0.3, false)).toBe(0.3);
    expect(bindStakeGrade("A", 0, false)).toBe(0);
  });
});

describe("[E7+E9] strengthIndex — best-first re-sort (B-6)", () => {
  it("sorts by grade ⇒ count desc ⇒ stake desc ⇒ price asc; never mutates", () => {
    const rows = [
      {
        home: "C1",
        away: "C2",
        market: "Over 2.5",
        grade: "C" as const,
        indicatorCount: 3,
        stakePct: 0.5,
        bookOdds: 1.9,
      },
      {
        home: "B1",
        away: "B2",
        market: "BTTS Yes",
        grade: "B" as const,
        indicatorCount: 4,
        stakePct: 0.8,
        bookOdds: 1.8,
      },
      {
        home: "A1",
        away: "A2",
        market: "Over 2.5",
        grade: "A" as const,
        indicatorCount: 5,
        stakePct: 1.4,
        bookOdds: 1.75,
      },
      {
        home: "B3",
        away: "B4",
        market: "Over 1.5",
        grade: "B" as const,
        indicatorCount: 5,
        stakePct: 0.9,
        bookOdds: 1.5,
      },
      {
        home: "B5",
        away: "B6",
        market: "O1.5",
        grade: "B" as const,
        indicatorCount: 4,
        stakePct: 1.0,
        bookOdds: 1.4,
      },
    ];
    const idx = strengthIndex(rows);
    expect(idx.map((r) => r.home)).toEqual(["A1", "B3", "B5", "B1", "C1"]);
    // deterministic + non-mutating
    expect(rows[0].home).toBe("C1");
    const again = strengthIndex(rows);
    expect(again.map((r) => r.home)).toEqual(idx.map((r) => r.home));
  });
});
