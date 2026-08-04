/** Unit tests for packages/runtime/src/guardrails.ts — Blowout Favorite Check,
 *  Long Shot Inflation Guard, Implausible-Edge caps. Pure math: no I/O. */
import { describe, expect, it } from "vitest";
import {
  checkBlowoutFavorite,
  checkImplausibleEdge,
  checkLongShotTrap,
} from "../src/guardrails.js";

describe("checkBlowoutFavorite", () => {
  it("passes when the pick does not fade the favourite", () => {
    const v = checkBlowoutFavorite({
      pickFadesFavorite: false,
      favoriteOdds: 1.3,
      opponentVenuePpg: 0.4,
    });
    expect(v.reject).toBe(false);
  });

  it("rejects a fade against a short favourite with a weak-venue opponent", () => {
    const v = checkBlowoutFavorite({
      pickFadesFavorite: true,
      favoriteOdds: 1.3,
      opponentVenuePpg: 0.4,
    });
    expect(v.reject).toBe(true);
    expect(v.label).toBe("Blowout Favorite");
  });

  it("passes when the favourite is not short (odds > 1.40)", () => {
    const v = checkBlowoutFavorite({
      pickFadesFavorite: true,
      favoriteOdds: 1.6,
      opponentVenuePpg: 0.4,
    });
    expect(v.reject).toBe(false);
  });

  it("passes when the opponent venue PPG is not weak", () => {
    const v = checkBlowoutFavorite({
      pickFadesFavorite: true,
      favoriteOdds: 1.3,
      opponentVenuePpg: 1.2,
    });
    expect(v.reject).toBe(false);
  });

  it("passes when favourite odds are unknown", () => {
    const v = checkBlowoutFavorite({
      pickFadesFavorite: true,
      favoriteOdds: null,
      opponentVenuePpg: 0.4,
    });
    expect(v.reject).toBe(false);
  });
});

describe("checkLongShotTrap", () => {
  it("passes for odds below 4.00 (not a longshot)", () => {
    const v = checkLongShotTrap({
      odds: 3.5,
      modelProb: 0.3,
      marketFairProb: 0.28,
      completeness: 0.9,
      hasRealXg: true,
    });
    expect(v.reject).toBe(false);
  });

  it("rejects a longshot whose blended edge is below +5%", () => {
    // odds 5.0, model 0.25, market 0.18 → blend toward market with low weight
    const v = checkLongShotTrap({
      odds: 5.0,
      modelProb: 0.25,
      marketFairProb: 0.18,
      completeness: 0.5,
      hasRealXg: false,
    });
    expect(v.reject).toBe(true);
    expect(v.label).toBe("Long Shot Trap");
  });

  it("passes a longshot whose blended edge clears +5%", () => {
    // odds 5.0, model 0.30, market 0.20, high completeness → blend edge high
    const v = checkLongShotTrap({
      odds: 5.0,
      modelProb: 0.3,
      marketFairProb: 0.2,
      completeness: 1.0,
      hasRealXg: true,
    });
    expect(v.reject).toBe(false);
  });
});

describe("checkImplausibleEdge", () => {
  it("rejects raw edge > 12pp", () => {
    const v = checkImplausibleEdge({ rawEdgePt: 15, odds: 2.0 });
    expect(v.reject).toBe(true);
    expect(v.label).toBe("Implausible Edge");
  });

  it("rejects odds > 3.00 with edge/q ratio > 40%", () => {
    const v = checkImplausibleEdge({ rawEdgePt: 20, odds: 4.0 });
    expect(v.reject).toBe(true);
  });

  it("applies -2pt penalty for volatile league with raw edge > 8", () => {
    const v = checkImplausibleEdge({ rawEdgePt: 9, odds: 2.0, volatile: true });
    expect(v.reject).toBe(false);
    expect(v.edgeDeltaPt).toBe(-2);
  });

  it("passes a normal edge", () => {
    const v = checkImplausibleEdge({ rawEdgePt: 5, odds: 2.0 });
    expect(v.reject).toBe(false);
    expect(v.edgeDeltaPt).toBe(0);
  });
});
