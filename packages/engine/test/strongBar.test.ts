import { describe, expect, it } from "vitest";
import { rankMarket } from "../src/marketsV3/oracleBetMarketEngine.js";
import {
  getStrongBar,
  parseStrongBar,
  resetStrongBar,
  STRONG_BAR_FALLBACK,
  setStrongBar,
} from "../src/marketsV3/strongBar.js";

/** [v2-P8 F-09] The STRONGLY bar is a data-derived conjunction (overall AND
 *  prob) with the 85 / 0.65 fallback — never a single hard-coded number. */

const highScore = {
  modelProb: 0.9,
  modelAgreement: "high" as const,
  dataQuality: 100,
  forecastStabilityPpChange: 0,
  marketDisagreementPp: 20,
  occamPenalty: 0,
};
// overall = .3*90+.25*90+.2*100+.15*100+.1*20 = 86.5 (>85)

describe("strongBar", () => {
  it("fallback is 85 / 0.65 when no config exists", () => {
    resetStrongBar();
    expect(getStrongBar()).toEqual(STRONG_BAR_FALLBACK);
    expect(parseStrongBar(undefined, {})).toEqual({ overallGt: 85, probGt: 0.65 });
  });

  it("invalid JSON or env restores the fallback (never throws, never regresses)", () => {
    expect(parseStrongBar("{{{nope", {})).toEqual({ overallGt: 85, probGt: 0.65 });
    expect(parseStrongBar(undefined, { ORACLE_STRONG_BAR: "bogus" })).toEqual({
      overallGt: 85,
      probGt: 0.65,
    });
  });

  it("valid calibration JSON sets both halves of the conjunction", () => {
    const bar = parseStrongBar(
      JSON.stringify({ overall_gt: 85, prob_gt: 0.85, ledgerRows: 36, confidence: "low" }),
      {}
    );
    expect(bar).toEqual({ overallGt: 85, probGt: 0.85 });
  });

  it("rankMarket grades STRONGLY only when BOTH halves clear", () => {
    resetStrongBar();
    // overall 85.5 (>85) via a large disagreement term, but prob 0.6
    // (<=0.65) → the prob half demotes to Recommended.
    expect(
      rankMarket({ ...highScore, modelProb: 0.6, marketDisagreementPp: 100 }).classification
    ).toBe("Recommended");
    // both clear → STRONGLY.
    expect(rankMarket(highScore).classification).toBe("STRONGLY Recommended");
  });

  it("a calibrated bar moves the prob half (deleting JSON restores 0.65)", () => {
    setStrongBar({ overallGt: 85, probGt: 0.85 });
    // overall 91.5 (>85), prob 0.8 (<=0.85) → Recommended under the new bar.
    expect(
      rankMarket({ ...highScore, modelProb: 0.8, marketDisagreementPp: 100 }).classification
    ).toBe("Recommended");
    resetStrongBar(); // ← what happens when docs/strong_bar_calibration.json is deleted
    expect(
      rankMarket({ ...highScore, modelProb: 0.8, marketDisagreementPp: 100 }).classification
    ).toBe("STRONGLY Recommended");
  });
});
