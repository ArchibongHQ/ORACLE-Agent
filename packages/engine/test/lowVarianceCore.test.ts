import { describe, expect, it } from "vitest";
import type { OracleEngineFixture } from "../src/marketsV3/oracleBetMarketEngine.js";
import {
  classifyLeagueArchetype,
  comboLegsQualify,
  defensiveResilienceIndex,
  gateDriOverBtts,
  lowVarianceTierBoost,
  volatilityAdjustedProb,
} from "../src/marketsV3/oracleBetMarketEngine.js";

function fx(stats: Partial<OracleEngineFixture["stats"]>): OracleEngineFixture {
  return {
    home: "H",
    away: "A",
    league: "Test League",
    kickoffUtc: "2026-08-28T19:00:00Z",
    stats: stats as OracleEngineFixture["stats"],
  };
}

describe("Phase 1.1 — league archetype classification", () => {
  it("classifies defensive / balanced / chaotic from the O2.5 base rate", () => {
    const base = { "Low League": 0.42, "Mid League": 0.52, "Wild League": 0.6 };
    expect(classifyLeagueArchetype("Low League", base, null)).toBe("defensive");
    expect(classifyLeagueArchetype("Mid League", base, null)).toBe("balanced");
    expect(classifyLeagueArchetype("Wild League", base, null)).toBe("chaotic");
  });

  it("escalates a card-heavy fixture environment to chaotic", () => {
    const base = { "Mid League": 0.52 };
    expect(classifyLeagueArchetype("Mid League", base, 4.8)).toBe("chaotic");
    expect(classifyLeagueArchetype("Mid League", base, 3.8)).toBe("balanced");
  });

  it("defaults to balanced (inert) when no data exists", () => {
    expect(classifyLeagueArchetype("Unknown", undefined, null)).toBe("balanced");
  });
});

describe("Phase 1.2 — Defensive Resilience Index", () => {
  it("uses the DOC-EXACT clean-sheet rate from per-match details (venue-filtered)", () => {
    // Home team: 2 home clean sheets in 3 home matches → CS rate 0.67.
    // Away team: 1 away clean sheet in 2 away matches → 0.5.
    const fxCS = fx({
      recentMatches: {
        home: [
          { venue: "home", gf: 2, ga: 0 },
          { venue: "home", gf: 1, ga: 0 },
          { venue: "away", gf: 0, ga: 2 },
          { venue: "home", gf: 1, ga: 1 },
        ],
        away: [
          { venue: "away", gf: 1, ga: 0 },
          { venue: "away", gf: 2, ga: 1 },
          { venue: "home", gf: 0, ga: 0 },
        ],
      },
    });
    const dri = defensiveResilienceIndex(fxCS);
    expect(dri).toBeCloseTo((2 / 3 + 1 / 2) / 2, 2); // 0.583
  });

  it("accepts a single CS sample on one side without fabricating the other", () => {
    const fxOne = fx({
      recentMatches: { home: [{ venue: "home", gf: 1, ga: 0 }] },
    });
    const dri = defensiveResilienceIndex(fxOne);
    expect(dri).toBe(1); // 1/1 clean sheets, no away data → single-sided fallback
  });

  it("falls back to the conceded-rate proxy when no per-match details exist", () => {
    const porous = defensiveResilienceIndex(
      fx({ goals: { home: { avg_conceded: 1.9 }, away: { avg_conceded: 2.0 } } })
    );
    expect(porous).toBeLessThan(0.2);
  });
  it("returns high DRI for two solid defences and low for porous ones", () => {
    const solid = defensiveResilienceIndex(
      fx({ goals: { home: { avg_conceded: 0.6 }, away: { avg_conceded: 0.7 } } })
    );
    const porous = defensiveResilienceIndex(
      fx({ goals: { home: { avg_conceded: 1.9 }, away: { avg_conceded: 2.0 } } })
    );
    expect(solid).toBeGreaterThan(0.5);
    expect(porous).toBeLessThan(0.2);
  });

  it("is null when no conceded-rate data exists (never fabricated)", () => {
    expect(defensiveResilienceIndex(fx({}))).toBeNull();
  });

  it("uses real xGA to refine the conceded component", () => {
    const withXga = defensiveResilienceIndex(
      fx({
        goals: { home: { avg_conceded: 1.2 }, away: { avg_conceded: 1.2 } },
        xg: { home: { xga: 0.5 }, away: { xga: 0.5 } },
      })
    );
    const without = defensiveResilienceIndex(
      fx({ goals: { home: { avg_conceded: 1.2 }, away: { avg_conceded: 1.2 } } })
    );
    expect(withXga).toBeGreaterThan(without!);
  });

  it("DRI gate vetoes Over 2.5 / BTTS-Yes only in low-scoring spots", () => {
    const dri = 0.6;
    expect(gateDriOverBtts(dri, 0.9, 1.0, "over25")).toBe(true); // μ 1.9
    expect(gateDriOverBtts(dri, 1.6, 1.5, "over25")).toBe(false); // μ 3.1 — model disagrees
    expect(gateDriOverBtts(dri, 0.9, 1.0, "over15")).toBe(false); // not a gated market
    expect(gateDriOverBtts(null, 0.9, 1.0, "over25")).toBe(false); // no data
  });
});

describe("Phase 1.3 — volatility-adjusted probability", () => {
  it("damps by model-market disagreement (σ) and is bounded", () => {
    const { pAdj } = volatilityAdjustedProb(0.6, 0.8, 0.5, null);
    expect(pAdj).toBeLessThan(0.6);
    expect(pAdj).toBeGreaterThan(0.4); // σ capped at 0.2 → never destructive
  });

  it("applies the card factor: card-heavy damps, card-light slightly lifts", () => {
    const heavy = volatilityAdjustedProb(0.6, 0.6, 0.6, 4.8);
    const light = volatilityAdjustedProb(0.6, 0.6, 0.6, 3.2);
    const none = volatilityAdjustedProb(0.6, 0.6, 0.6, null);
    expect(heavy.pAdj).toBeLessThan(none.pAdj);
    expect(light.pAdj).toBeGreaterThan(none.pAdj);
    expect(light.cardFactor).toBeLessThanOrEqual(1.1);
  });
});

describe("Phase 1.4 — low-variance tier boost", () => {
  it("boosts one step for qualifying picks, never above A", () => {
    expect(lowVarianceTierBoost("C", { prob: 0.8, ev: 0.04, archetype: "balanced", dqs: 75 })).toBe(
      "B"
    );
    expect(lowVarianceTierBoost("B", { prob: 0.8, ev: 0.04, archetype: "balanced", dqs: 75 })).toBe(
      "A"
    );
    expect(lowVarianceTierBoost("A", { prob: 0.9, ev: 0.05, archetype: "balanced", dqs: 90 })).toBe(
      "A"
    );
  });

  it("never boosts in chaotic archetypes, thin data, or sub-75% probability", () => {
    expect(lowVarianceTierBoost("C", { prob: 0.8, ev: 0.04, archetype: "chaotic", dqs: 75 })).toBe(
      "C"
    );
    expect(lowVarianceTierBoost("C", { prob: 0.8, ev: 0.04, archetype: "balanced", dqs: 60 })).toBe(
      "C"
    );
    expect(lowVarianceTierBoost("C", { prob: 0.7, ev: 0.04, archetype: "balanced", dqs: 75 })).toBe(
      "C"
    );
    expect(
      lowVarianceTierBoost("C", { prob: 0.8, ev: -0.01, archetype: "balanced", dqs: 75 })
    ).toBe("C");
  });
});

describe("Phase 1.5 — combo decoupling", () => {
  // Defensive-league fixture: model says low-scoring, book prices the Over fat.
  const catalogue = {
    dc_1x: 1.4,
    dc_12: 1.35,
    dc_x2: 2.5,
    over25: 2.2,
    under25: 1.7,
  };

  it("vetoes the combo when the goals leg carries no model edge", () => {
    // μ = 1.9 → P(over25) ≈ 0.35 « fair ~0.45 → over leg fails
    const res = comboLegsQualify("dcx2_and_over25", 1.0, 0.9, -0.13, [0.5, 0.28, 0.22], catalogue);
    expect(res.ok).toBe(false);
    expect(res.leg).toBe("over25");
  });

  it("passes when both legs independently carry edge", () => {
    // μ = 3.4, home-dominant: dc_1x strong, over25 strong
    const res = comboLegsQualify("dc1x_and_over25", 2.4, 1.0, -0.13, [0.62, 0.2, 0.18], catalogue);
    expect(res.ok).toBe(true);
  });

  it("fails closed when a leg has no de-vig reference", () => {
    const res = comboLegsQualify("dc1x_and_over25", 2.4, 1.0, -0.13, null, {
      dc_1x: 1.4,
      dc_12: 1.35,
      dc_x2: 2.5,
    });
    expect(res.ok).toBe(false);
  });

  it("passes through non-gated markets", () => {
    expect(comboLegsQualify("over15", 2.0, 1.0, -0.13, null, {}).ok).toBe(true);
  });
});
