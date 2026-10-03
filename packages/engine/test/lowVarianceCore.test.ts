import { describe, expect, it } from "vitest";
import type { OracleEngineFixture } from "../src/marketsV3/oracleBetMarketEngine.js";
import {
  classifyLeagueArchetype,
  comboLegsQualify,
  defensiveResilienceIndex,
  gateDriOverBtts,
  LOW_VARIANCE_TYPES,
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

/** Mirror of the engine's caller-side card proxy (oracleBetMarketEngine.ts,
 *  `cardsProxy`, fixed by E1): the expected TOTAL cards in the match = both
 *  sides' yellow averages + both sides' red averages, null when either side is
 *  absent (never a 2.0 default — that fabricated a match total from one side's
 *  rate). Pinned here so the sum semantics cannot silently regress. */
function expectedMatchCards(f: OracleEngineFixture): number | null {
  const yH = f.stats?.cards?.home?.yellowAvg ?? null;
  const yA = f.stats?.cards?.away?.yellowAvg ?? null;
  if (yH == null || yA == null) return null;
  return yH + yA + (f.stats?.cards?.home?.redAvg ?? 0) + (f.stats?.cards?.away?.redAvg ?? 0);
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

describe("Phase 1.3 — volatility-adjusted probability [2026-10-02 E1]", () => {
  it("is an exact identity when model and market agree and cards are neutral", () => {
    // σ = 0 (no model-vs-market disagreement) and cardFactor = 1 (4.0 total
    // cards ⇒ no card signal) ⇒ the branch must return the blend EXACTLY.
    expect(volatilityAdjustedProb(0.75, 0.75, 0.75, 4.0).pAdj).toBe(0.75);
  });

  it("damps toward the market fair q — never above the blend, never below q", () => {
    // Blend 0.80, model 0.85, fair 0.75. Damping shrinks the model's DEVIATION
    // from the market, so the result lands between q and the blend.
    const { pAdj } = volatilityAdjustedProb(0.8, 0.85, 0.75, 2.0);
    expect(pAdj).toBeLessThanOrEqual(0.8);
    expect(pAdj).toBeGreaterThanOrEqual(0.75);
  });

  it("card-heavy fixtures damp further (cardFactor never above 1)", () => {
    // 5.5 expected TOTAL cards ⇒ cardFactor = 1 − (5.5 − 4)/10 = 0.85.
    //
    // NOTE — the overhaul plan quotes 0.7925 for the tuple (0.80, 0.80, 0.75,
    // 5.5), but that number is only reachable when σ_model = 0, i.e. when
    // pModel EQUALS qFair. With pModel 0.80 against qFair 0.75 the engine has
    // real disagreement, so σ = ½·0.05 = 0.025 and both damping factors apply:
    //     0.75 + (0.80 − 0.75)·(1 − 0.025)·0.85 = 0.7914375
    // The formula is the plan's, verbatim; the threshold is not tuned to reach
    // the plan's number. Both the σ=0 value and the σ=0.025 value are pinned.
    const { pAdj, sigmaModel, cardFactor } = volatilityAdjustedProb(0.8, 0.8, 0.75, 5.5);
    expect(cardFactor).toBeCloseTo(0.85, 12);
    expect(sigmaModel).toBeCloseTo(0.025, 12);
    expect(pAdj).toBeCloseTo(0.7914375, 10);
    // The plan's 0.7925 is exactly the σ = 0 case (model agrees with the market).
    expect(volatilityAdjustedProb(0.8, 0.75, 0.75, 5.5).pAdj).toBeCloseTo(0.7925, 10);
  });

  it("never leaves [q, blend] — property over 1000 seeded tuples", () => {
    // Deterministic LCG (never Math.random) so a regression reproduces exactly.
    let seed = 20261002;
    const rand = () => {
      seed = (seed * 1664525 + 1013904223) >>> 0;
      return seed / 0x100000000;
    };
    for (let i = 0; i < 1000; i++) {
      const q = 0.05 + rand() * 0.9;
      const pModel = 0.05 + rand() * 0.9;
      const blend = q + (pModel - q) * (0.2 + rand() * 0.8);
      const cards = rand() < 0.3 ? null : rand() * 12;
      const { pAdj } = volatilityAdjustedProb(blend, pModel, q, cards);
      expect(pAdj).toBeGreaterThanOrEqual(Math.min(q, blend) - 1e-12);
      expect(pAdj).toBeLessThanOrEqual(Math.max(q, blend) + 1e-12);
    }
  });

  it("cardsProxy: no cards ⇒ inert (cardFactor 1), one-sided ⇒ still inert", () => {
    const none = volatilityAdjustedProb(0.6, 0.6, 0.6, null);
    expect(none.cardFactor).toBe(1);
    expect(none.pAdj).toBeCloseTo(0.6, 12);
    // The caller's proxy is null (never a 2.0 default) when a side is missing.
    const oneSided = expectedMatchCards(fx({ cards: { home: { yellowAvg: 2.4 } } }));
    expect(oneSided).toBeNull();
    expect(volatilityAdjustedProb(0.6, 0.6, 0.6, oneSided).cardFactor).toBe(1);
  });

  it("cardsProxy: SUM of both sides' rates (a per-match total, not a mean)", () => {
    const total = expectedMatchCards(
      fx({
        cards: {
          home: { yellowAvg: 2.4, redAvg: 0.1 },
          away: { yellowAvg: 3.1, redAvg: 0.2 },
        },
      })
    );
    expect(total).toBeCloseTo(5.8, 12); // 2.4 + 3.1 + 0.1 + 0.2
    // Read as a MATCH total it is card-heavy (≥ 4.5), so it damps and it
    // escalates the archetype — the old per-team MEAN (2.9) did neither.
    expect(volatilityAdjustedProb(0.8, 0.8, 0.75, total).cardFactor).toBeLessThan(1);
    expect(classifyLeagueArchetype("Mid League", { "Mid League": 0.52 }, total)).toBe("chaotic");
  });
});

describe("Phase 1.4 — low-variance tier boost [2026-10-02 E8: DELETED]", () => {
  it("no longer exists — the Aug-28 n=12 settlement cannot justify a tier boost", () => {
    // The function was deleted with its tests (repo rule: delete the code, its
    // tests and its doc mentions together). LOW_VARIANCE_TYPES survives as the
    // published matrix-membership annotation only — it confers no tier.
    expect(LOW_VARIANCE_TYPES.has("dc_12")).toBe(true);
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
