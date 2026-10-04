/** [2026-10-03 lambda hotfix — PR-A] Regression pins for the ensemble-lambda
 *  rewrite in `buildEnsembleLambda`:
 *
 *   - ratings are shrunk toward 1.0 BEFORE lambda is built (not the finished
 *     lambda toward a shared league mean AFTER HFA), so supremacy and the home
 *     advantage survive thin samples;
 *   - lambda is CONTINUOUS across n = 9 -> 10 (the old code had an n < 10 cliff);
 *   - each side's form separates the two lambdas (home form lifts home only);
 *   - the La Roche v Aubagne fixture from the 2026-10-03 audit no longer prices
 *     the away side as a 52.7% favourite.
 *
 *  Rows are written red against the pre-fix engine first. */
import { describe, expect, it } from "vitest";
import {
  analyzeFixture,
  buildEnsembleLambda,
  buildMatrix,
  HFA_DEFAULT,
  marketProbFromLambda,
  type OracleEngineFixture,
  resultProbs,
} from "../src/marketsV3/oracleBetMarketEngine.js";

const NOW = new Date("2026-10-03T17:00:00Z");

/** Two identical sides, no xG / form / recency / 1X2 and no venue split — so
 *  the ONLY asymmetry left is the mandatory HFA multiplier. */
function equalFixture(): OracleEngineFixture {
  return {
    home: "Equal Home",
    away: "Equal Away",
    league: "Premier League",
    kickoffUtc: "2026-10-03T18:00:00Z",
    stats: {
      goals: {
        home: { avg_scored: 1.425, avg_conceded: 1.425 },
        away: { avg_scored: 1.425, avg_conceded: 1.425 },
      },
    },
    nHome: 8,
    nAway: 8,
  };
}

/** A moderately-skewed profile at a chosen sample size. No odds / form /
 *  recency / xG, so the ONLY thing that changes between n = 9 and n = 10 is the
 *  rating-shrink trust weight — isolating the removed `n < 10` cliff. */
function skewedFixture(n: number): OracleEngineFixture {
  return {
    home: "Moderate Home",
    away: "Moderate Away",
    league: "Premier League",
    kickoffUtc: "2026-10-03T18:00:00Z",
    stats: {
      goals: {
        home: { avg_scored: 1.6, avg_conceded: 1.1 },
        away: { avg_scored: 1.1, avg_conceded: 1.5 },
      },
    },
    nHome: n,
    nAway: n,
  };
}

describe("[2026-10-03 PR-A] ratings are shrunk before lambda is built", () => {
  it("equal teams keep the pure HFA ratio (lH / lA = HFA^2)", () => {
    const { lH, lA } = buildEnsembleLambda(equalFixture());
    // The DC grid preserves the marginal ratio to ~1e-6, so this is exact.
    expect(Math.abs(lH / lA - HFA_DEFAULT ** 2)).toBeLessThan(1e-6);
    // Sharper: the shrunk ratings must NOT have flattened supremacy. A pure
    // post-HFA pull toward one shared league mean (the deleted Step 4) drove
    // this ratio toward 1 at n = 8; it must stay above the HFA-only ratio.
    expect(lH / lA).toBeGreaterThan(1.15);
  });

  it("lambda is continuous across n = 9 -> 10 (no cliff)", () => {
    const a9 = buildEnsembleLambda(skewedFixture(9));
    const a10 = buildEnsembleLambda(skewedFixture(10));
    expect(Math.abs(a9.lH - a10.lH)).toBeLessThan(0.02);
    expect(Math.abs(a9.lA - a10.lA)).toBeLessThan(0.02);
    // And the favourite is preserved at both sample sizes.
    expect(a9.lH).toBeGreaterThan(a9.lA);
    expect(a10.lH).toBeGreaterThan(a10.lA);
  });
});

describe("[2026-10-03 PR-A] form separates the two sides", () => {
  it("a 5W home vs a 1W away lifts lambdaH and trims lambdaA", () => {
    const base = buildEnsembleLambda(equalFixture());
    const fx = equalFixture();
    fx.stats!.form = { home: { last5: "WWWWW" }, away: { last5: "WLLLL" } };
    const formed = buildEnsembleLambda(fx);
    expect(formed.lH).toBeGreaterThan(base.lH);
    expect(formed.lA).toBeLessThan(base.lA);
  });
});

// ── La Roche v Aubagne (2026-10-03 audit) ────────────────────────────────────
/** Standings shape from the audit: H {pos 1, played 8, gf 12, ga 7, 5W3D0L},
 *  A {pos 16, played 8, gf 5, ga 9}. The engine's goals rates are gf/ga per
 *  game: home 12/8 = 1.5 scored, 7/8 = 0.875 conceded; away 5/8 = 0.625
 *  scored, 9/8 = 1.125 conceded. Odds are the audit's book. */
function laroche(): OracleEngineFixture {
  return {
    home: "La Roche",
    away: "Aubagne",
    league: "Ligue 3",
    kickoffUtc: "2026-10-03T18:00:00Z",
    odds: {
      "1x2": { home: 1.77, draw: 3.7, away: 4.3 },
      ah: { home: 1.75, away: 2.0, line: -0.5 },
      ou25: { over: 1.85, under: 1.92 },
      dnb: { home: 1.5, away: 2.5 },
    },
    stats: {
      goals: {
        home: { avg_scored: 1.5, avg_conceded: 0.875 },
        away: { avg_scored: 0.625, avg_conceded: 1.125 },
      },
      standings: {
        home: { played: 8, points: 18 },
        away: { played: 8, points: 6 },
      },
    },
    nHome: 8,
    nAway: 8,
  };
}

describe("[2026-10-03 PR-A] La Roche regression", () => {
  it("the away side is no longer priced as a 52.7% favourite", () => {
    const r = buildEnsembleLambda(laroche());
    const rp = resultProbs(buildMatrix(r.lH, r.lA, r.info.rho));
    const pX2 = rp.pAway + rp.pDraw; // AH Away +0.5 cover = X2
    expect(pX2).toBeLessThan(0.47);
    // At the audit's 2.00 there is therefore NO edge on AH Away +0.5.
    expect(pX2 * 2.0 - 1).toBeLessThan(0);
  });

  it("AH Away +0.5 cannot be a +EV row at the audit's 2.00", () => {
    const r = buildEnsembleLambda(laroche());
    const p = marketProbFromLambda(r.lH, r.lA, "ah_away_plus05", r.info.rho);
    expect(p).not.toBeNull();
    // The engine's own AH-+0.5 price agrees with the X2 above, so the shipped
    // 52.7% claim is unreachable and the row cannot clear a positive-EV gate.
    expect(p as number).toBeLessThan(0.47);
    expect((p as number) * 2.0 - 1).toBeLessThan(0);
    // Board-level belt-and-braces: no gate-passing +EV away-AH row exists.
    const a = analyzeFixture(laroche(), NOW);
    const awayAh = a.candidates.filter((c) => c.marketType === "ah_away_plus05");
    expect(awayAh.some((c) => c.gatePass && c.ev > 0)).toBe(false);
  });
});
