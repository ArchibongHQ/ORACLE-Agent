/** Unit tests for packages/runtime/src/dnbDetector.ts — the improved
 *  conditional DNB detector (issue #10). Pure math: no I/O. */
import { describe, expect, it } from "vitest";
import { evaluateDnb } from "../src/dnbDetector.js";

const base = {
  modelHomePct: 55,
  modelDrawPct: 25,
  modelAwayPct: 20,
  bookHomeOdds: 1.7,
  bookAwayOdds: 4.0,
  favoriteOdds: 1.7,
  opponentVenuePpg: 1.2,
};

describe("evaluateDnb", () => {
  it("computes the conditional DNB probability (draw removed)", () => {
    // P(Home | no draw) = 0.55 / (0.55 + 0.20) = 0.7333
    const v = evaluateDnb({ ...base, outcome: "Home" });
    expect(v.modelProb).toBeCloseTo(0.7333, 3);
    expect(v.status).toBe("pick");
  });

  it("rejects a DNB below the 55% floor", () => {
    const v = evaluateDnb({
      ...base,
      modelHomePct: 30,
      modelDrawPct: 40,
      modelAwayPct: 30,
      outcome: "Home",
    });
    expect(v.status).toBeNull();
  });

  it("flags an underdog DNB against a blowout favourite as watchlist", () => {
    // Away is the underdog (20%), favourite is home at 1.3 with weak away venue
    const v = evaluateDnb({
      ...base,
      modelHomePct: 70,
      modelDrawPct: 20,
      modelAwayPct: 10,
      bookHomeOdds: 1.3,
      bookAwayOdds: 6.0,
      favoriteOdds: 1.3,
      opponentVenuePpg: 0.4,
      outcome: "Away",
    });
    expect(v.status).toBe("watchlist");
  });

  it("assigns Very High confidence for a large edge", () => {
    // model 0.7333 @ 1.7 → implied 0.588 → edge ~14.5pp → Very High
    const v = evaluateDnb({ ...base, outcome: "Home" });
    expect(v.confidence).toBe("Very High");
  });

  it("rejects when the book odds exceed the 3.50 cap", () => {
    const v = evaluateDnb({ ...base, bookHomeOdds: 4.0, outcome: "Home" });
    expect(v.status).toBeNull();
  });
});
