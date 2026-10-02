import { describe, expect, it } from "vitest";
import { skellamAHCover, skellamPMF, skellamProbs } from "../src/math/index.js";

/** Phase 4.3 shadow evaluation: the Skellam AH/supremacy cross-check is built
 *  and verified, live by default since flip-on 16a8fc3 (`useSkellam` defaults
 *  true). These tests prove the path is mathematically sound (monotone,
 *  bounded, symmetric) and pin the clarified cover semantics:
 *  cover(−0.5) = P(K ≥ 0) = P(home win or draw), NOT P(home wins). */
describe("skellamAHCover shadow evaluation", () => {
  it("PMF normalises over the cover window", () => {
    let s = 0;
    for (let k = -8; k <= 8; k++) s += skellamPMF(k, 1.6, 1.2);
    expect(s).toBeGreaterThan(0.999);
    expect(s).toBeLessThanOrEqual(1);
  });

  it("cover is monotone decreasing in the line", () => {
    const covers = [-1.5, -1.0, -0.5, 0.0, 0.5, 1.0].map((l) => skellamAHCover(1.6, 1.2, l));
    for (let i = 1; i < covers.length; i++) {
      expect(covers[i]!).toBeLessThanOrEqual(covers[i - 1]!);
    }
  });

  it("symmetric lambdas are complementary around pick'em (k > line over integers)", () => {
    // Clarified semantics (doc fix, predicate unchanged): k > −0.5 admits k = 0
    // (draws), so cover(−0.5) = P(win or draw) = P(K ≥ 0). What IS invariant:
    // cover(−0.5) + cover(+0.5) = 1 under symmetry — pin that, plus the
    // decomposition cover(−0.5) = P(home) + P(draw).
    // Precision 4 (not 10): the ±8 truncation window drops ~1e-5 tail mass.
    expect(skellamAHCover(1.4, 1.4, -0.5) + skellamAHCover(1.4, 1.4, 0.5)).toBeCloseTo(1, 4);
  });

  it("cover(-0.5) = P(home win or draw), cover(0) = P(home win outright)", () => {
    const lH = 1.6,
      lA = 1.1;
    const probs = skellamProbs(lH, lA);
    expect(skellamAHCover(lH, lA, -0.5)).toBeCloseTo(probs.home + probs.draw, 3);
    expect(skellamAHCover(lH, lA, 0)).toBeCloseTo(probs.home, 3);
  });

  it("stronger home side covers -0.5 more often than a weak one", () => {
    expect(skellamAHCover(2.4, 0.8, -0.5)).toBeGreaterThan(skellamAHCover(1.2, 1.4, -0.5));
  });

  it("output stays inside [0, 1]", () => {
    expect(skellamAHCover(3.5, 0.4, -2.5)).toBeLessThanOrEqual(1);
    expect(skellamAHCover(0.4, 3.5, 2.5)).toBeGreaterThanOrEqual(0);
  });
});
