/** [2026-10-02 E2] Margin-removal tests for the shared probability core.
 *  The properties asserted here are the ones that distinguish the methods from
 *  each other (power > proportional on the favourite; Shin sums to 1 on a real
 *  1X2), plus the degenerate books the engine meets every day: a fair pair, a
 *  single outcome, a book with no margin, and garbage prices. */
import { describe, expect, it } from "vitest";
import {
  DevigInputError,
  devigPower,
  devigProportional,
  devigShin,
  impliedProbabilities,
  marginOf,
} from "../src/core/index.js";

const sum = (v: readonly number[]): number => v.reduce((s, x) => s + x, 0);

describe("E2 — marginOf", () => {
  it("is Σ(1/o) − 1 and is positive on an over-rounded book", () => {
    const odds = [1.47, 2.75];
    expect(marginOf(odds)).toBeCloseTo(1 / 1.47 + 1 / 2.75 - 1, 12);
    expect(marginOf(odds)).toBeGreaterThan(0);
  });

  it("is exactly zero on a fair pair", () => {
    expect(marginOf([2.0, 2.0])).toBeCloseTo(0, 12);
  });

  it("rejects a book it cannot price rather than guessing", () => {
    expect(() => marginOf([])).toThrow(DevigInputError);
    expect(() => marginOf([1.47, Number.NaN])).toThrow(DevigInputError);
    expect(() => marginOf([1.47, 1.0])).toThrow(DevigInputError);
  });
});

describe("E2 — devigPower", () => {
  it("removes the margin: the two-way book sums to 1", () => {
    const p = devigPower([1.47, 2.75]);
    expect(p).toHaveLength(2);
    expect(sum(p)).toBeCloseTo(1, 10);
  });

  it("gives the favourite STRICTLY MORE than the proportional method", () => {
    // The distinguishing property of the power method: Σpᵢᵏ = 1 with k > 1 on
    // an over-rounded book raises the favourite's share (the documented
    // favourite–longshot bias) where proportional scaling leaves it alone.
    const power = devigPower([1.47, 2.75]);
    const prop = devigProportional([1.47, 2.75]);
    expect(power[0]).toBeGreaterThan(prop[0]!);
    // …and the longshot correspondingly less, so both stay a valid distribution.
    expect(power[1]).toBeLessThan(prop[1]!);
  });

  it("leaves an already-fair book untouched (k = 1 fast path)", () => {
    const p = devigPower([2.0, 2.0]);
    expect(p[0]).toBeCloseTo(0.5, 12);
    expect(p[1]).toBeCloseTo(0.5, 12);
    expect(sum(p)).toBeCloseTo(1, 12);
  });

  it("returns [1] for a single outcome (a certainty has no margin to strip)", () => {
    expect(devigPower([1.85])).toEqual([1]);
  });

  it("sums to 1 on a three-way book and still ranks the shortest price highest", () => {
    const p = devigPower([1.97, 3.39, 4.61]);
    expect(sum(p)).toBeCloseTo(1, 10);
    // Monotone book: shorter price ⇒ larger fair probability, every method.
    expect(p[0]).toBeGreaterThan(p[1]!);
    expect(p[1]).toBeGreaterThan(p[2]!);
  });

  it("is idempotent under a fair book of any size", () => {
    for (const n of [2, 3, 4]) {
      const fair = Array.from({ length: n }, () => n);
      expect(sum(devigPower(fair))).toBeCloseTo(1, 10);
    }
  });

  it("throws on a non-finite or sub-1 price (never normalises garbage)", () => {
    expect(() => devigPower([1.47, Number.NaN])).toThrow(DevigInputError);
    expect(() => devigPower([1.47, 0.9])).toThrow(DevigInputError);
    expect(() => devigPower([1.47, Number.POSITIVE_INFINITY])).toThrow(DevigInputError);
    expect(() => devigPower([])).toThrow(DevigInputError);
  });
});

describe("E2 — devigProportional", () => {
  it("normalises implied probabilities by the booksum", () => {
    const odds = [1.47, 2.75];
    const p = devigProportional(odds);
    expect(p[0]).toBeCloseTo(1 / 1.47 / marginSum(odds), 12);
    expect(sum(p)).toBeCloseTo(1, 12);
  });

  it("agrees with power on a book with no margin (both are k = 1)", () => {
    const a = devigPower([2.0, 2.0]);
    const b = devigProportional([2.0, 2.0]);
    expect(a[0]).toBeCloseTo(b[0]!, 12);
  });
});

describe("E2 — devigShin", () => {
  it("removes the margin on a real 1X2 book (sums to 1)", () => {
    const p = devigShin([1.97, 3.39, 4.61]);
    expect(p).toHaveLength(3);
    expect(sum(p)).toBeCloseTo(1, 9);
    expect(p.every((v) => v > 0)).toBe(true);
  });

  it("keeps the 1X2 ordering (home > draw > away on this book)", () => {
    const p = devigShin([1.97, 3.39, 4.61]);
    expect(p[0]).toBeGreaterThan(p[1]!);
    expect(p[1]).toBeGreaterThan(p[2]!);
  });

  it("rejects non-three-way books (Shin is the 1X2 method)", () => {
    expect(() => devigShin([1.47, 2.75])).toThrow(DevigInputError);
  });
});

describe("E2 — impliedProbabilities", () => {
  it("is the raw 1/o per outcome, unsummed", () => {
    expect(impliedProbabilities([2.0, 4.0])).toEqual([0.5, 0.25]);
  });

  it("rejects certainty-or-worse prices", () => {
    expect(() => impliedProbabilities([1.0])).toThrow(DevigInputError);
    expect(() => impliedProbabilities([-2, 3])).toThrow(DevigInputError);
  });
});

/** Helper: Σ(1/o) for the raw book (pre-de-vig). */
function marginSum(odds: readonly number[]): number {
  return odds.reduce((s, o) => s + 1 / o, 0);
}
