/** [2026-09-08 — owner allowed-markets] Goal Bounds + Both-Halves-Under-1.5:
 *  pricing paths (marketProbFromLambda) and catalogue bindings
 *  (scanCataloguePrices) for the two families the owner's allowed list carries
 *  that had no priced types: "Goal Bounds - Away 1-3+" and
 *  "Both Halves Under 1.5 - No". */
import { describe, expect, it } from "vitest";
import {
  type MarketType,
  marketProbFromLambda,
  type OracleEngineFixture,
  scanCataloguePrices,
} from "../src/index.js";

const fxWith = (
  allMarkets: Array<{
    desc: string;
    specifier?: string;
    outcomes: Array<{ desc: string; odds: number }>;
  }>
): OracleEngineFixture =>
  ({
    home: "Spartak Pleven",
    away: "Hebar Pazardzhik",
    league: "Bulgarian Second League",
    odds: { allMarkets },
  }) as unknown as OracleEngineFixture;

describe("[2026-09-08 — owner allowed-markets: goal bounds + both halves]", () => {
  it("Goal Bounds prices team-goals bands from the FT grid marginal", () => {
    // Home λ 2.0, away λ 1.0: home "1-3+" ≈ Poisson(2) P(≥1) ≈ 0.86
    // ([2026-10-03 review GB] the top band is open-ended — was P(1..3) ≈ 0.72;
    // ρ-corrected grid — assert a generous honest range, never a point guess).
    const band = marketProbFromLambda(2.0, 1.0, "gb_home_1_3" as MarketType);
    expect(band).toBeGreaterThan(0.55);
    expect(band).toBeLessThan(0.9);
    // Away 0-1 with away λ 1.0 ≈ P(0)+P(1) ≈ 0.736.
    const low = marketProbFromLambda(2.0, 1.0, "gb_away_0_1" as MarketType);
    expect(low).toBeGreaterThan(0.5);
    expect(low).toBeLessThan(0.9);
    // High band 3-5 on a low λ is small.
    const high = marketProbFromLambda(2.0, 1.0, "gb_away_3_5" as MarketType);
    expect(high).toBeLessThan(0.15);
    // Side integrity: home band with home λ dominant > mirrored away band.
    const awayMirror = marketProbFromLambda(2.0, 1.0, "gb_away_1_3" as MarketType);
    expect(awayMirror).toBeLessThan(band);
  });

  it("Both Halves Under 1.5 No is the goals-side complement of Yes", () => {
    const yes = marketProbFromLambda(1.5, 1.5, "bh_under15_yes" as MarketType);
    const no = marketProbFromLambda(1.5, 1.5, "bh_under15_no" as MarketType);
    expect(yes + no).toBeCloseTo(1, 6);
    // Mid-scoring fixture (μ 3.0): at least one 2+-goal half is more likely
    // than both halves being quiet — the No leg is the goals-side bet.
    expect(no).toBeGreaterThan(yes);
    // A goals-heavy fixture pushes No higher.
    const noHeavy = marketProbFromLambda(2.2, 1.8, "bh_under15_no" as MarketType);
    expect(noHeavy).toBeGreaterThan(no);
  });

  it("scanCataloguePrices binds Goal Bounds bands and the BH No leg", () => {
    const fx = fxWith([
      {
        desc: "Goal Bounds - Away",
        outcomes: [
          { desc: "0-1", odds: 3.5 },
          { desc: "1-3+", odds: 1.22 },
        ],
      },
      {
        desc: "Goal Bounds - Home",
        outcomes: [{ desc: "3-5+", odds: 6.5 }],
      },
      {
        desc: "Both Halves Under 1.5",
        outcomes: [
          { desc: "Yes", odds: 3.2 },
          { desc: "No", odds: 1.36 },
        ],
      },
    ]);
    const scanned = scanCataloguePrices(fx);
    expect(scanned["gb_away_1_3" as MarketType]).toBe(1.22);
    expect(scanned["gb_away_0_1" as MarketType]).toBe(3.5);
    expect(scanned["gb_home_3_5" as MarketType]).toBe(6.5);
    expect(scanned["bh_under15_no" as MarketType]).toBe(1.36);
    expect(scanned["bh_under15_yes" as MarketType]).toBe(3.2);
  });

  it("scanner skips unsupported bands and missing sides honestly", () => {
    const fx = fxWith([
      {
        desc: "Goal Bounds",
        outcomes: [{ desc: "4-6+", odds: 9.0 }], // no side prefix, no block side
      },
      {
        desc: "Goal Bounds - Away",
        outcomes: [{ desc: "7-9+", odds: 51.0 }], // outside the band table
      },
    ]);
    const scanned = scanCataloguePrices(fx);
    expect(scanned["gb_away_7_9" as MarketType]).toBeUndefined();
    expect(scanned["gb_away_1_3" as MarketType]).toBeUndefined();
  });
});
