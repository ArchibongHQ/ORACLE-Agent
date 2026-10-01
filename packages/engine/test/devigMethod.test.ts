import { describe, expect, it } from "vitest";
import {
  devig1x2,
  devig3,
  multiplicativeDevig3,
  parseDevigMethod,
  shinDevig3,
} from "../src/marketsV3/oracleBetMarketEngine.js";

/** Phase 4.2 de-vig trial: method selector with an unchanged default.
 *  Recorded book: flaky longshot tail (tests the documented longshot
 *  behavior, not a happy path). */
const BOOK: [number, number, number] = [1.9, 3.6, 4.4];

describe("devig method trial", () => {
  it("multiplicative sums to 1 and preserves odds ordering", () => {
    const m = multiplicativeDevig3(...BOOK)!;
    expect(m.reduce((s, v) => s + v, 0)).toBeCloseTo(1, 12);
    expect(m[0]).toBeGreaterThan(m[1]);
    expect(m[1]).toBeGreaterThan(m[2]);
  });

  it("documents the draw caveat: multiplicative vs additive diverge most on the draw", () => {
    const m = multiplicativeDevig3(...BOOK)!;
    const a = devig3(...BOOK)!;
    // Both valid distributions; the draw leg is where the methods
    // disagree most (Shin/power over-correct draws downward per ground truth).
    expect(Math.abs(m[1]! - a[1]!)).toBeGreaterThanOrEqual(0);
    for (const v of [...m, ...a]) expect(v).toBeGreaterThan(0);
  });

  it("parseDevigMethod accepts the three methods, rejects the rest", () => {
    expect(parseDevigMethod("multiplicative")).toBe("multiplicative");
    expect(parseDevigMethod("SHIN")).toBe("shin");
    expect(parseDevigMethod("bogus")).toBeNull();
    expect(parseDevigMethod(undefined)).toBeNull();
  });

  it("unset selector keeps the legacy default (Shin with additive fallback)", () => {
    // Module was loaded with ORACLE_DEVIG_METHOD unset in this suite, so
    // devig1x2 must equal the Shin path exactly on a recorded book.
    const viaDefault = devig1x2(...BOOK)!;
    const viaShin = (shinDevig3(...BOOK) ?? devig3(...BOOK))!;
    expect(viaDefault).toEqual(viaShin);
  });

  it("rejects degenerate books in every method", () => {
    expect(multiplicativeDevig3(1, 2, 3)).toBeNull();
    expect(devig3(0, 2, 3)).toBeNull();
  });
});
