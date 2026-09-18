/** [2026-09-05 Phase 2 — green flags overhaul regression tests]
 *  Locks the owner sample bars and the 2026-09-05 false-positive fix:
 *    1. The live-HTML "1 matches: scored 2, conceded 1" profile NEVER raises a
 *       stats/rate green flag (venue n<3), even with fat rates.
 *    2. Overall rate flags are suppressed below n≥6 and STAMPED with their
 *       sample size when they fire.
 *    3. New stat groups (HT/SH share, corners, cards, H2H unders, rest,
 *       availability, referee) fire only under their bars and are stamped.
 *    4. Factual single-data-point signals (rest, availability, referee)
 *       carry no sample bar by nature.
 *  Exercises the exported pure `buildEngineGreenFlags`.
 */
import { describe, expect, it } from "vitest";
import {
  buildEngineGreenFlags,
  type FixtureAnalysis,
  type OracleEngineFixture,
} from "../src/index.js";

function analysisFor(
  stats: Record<string, unknown>,
  extra: Partial<OracleEngineFixture> = {}
): FixtureAnalysis {
  const fixture = {
    home: "Alpha FC",
    away: "Beta United",
    league: "Premier League",
    kickoffUtc: "2026-09-06T19:00:00Z",
    odds: { "1x2": { home: 1.5, draw: 4.2, away: 6.5 }, allMarkets: [] },
    stats,
    ...extra,
  } as unknown as OracleEngineFixture;
  return {
    fixture,
    status: "ANALYZED",
    lH: 1.6,
    lA: 1.1,
    ensemble: { hasRealXg: false },
    pHome: 0.55,
    pDraw: 0.3,
    pAway: 0.15,
    dqs: 70,
    regime: {
      lowScoring: false,
      highScoring: false,
      drawHeavy: false,
      homeDominant: true,
      awayDominant: false,
      balanced: false,
      volatile: false,
      signals: ["test"],
    },
    candidates: [],
    vetoedBy: [],
  } as unknown as FixtureAnalysis;
}

describe("[Phase 2] green flags — owner sample bars", () => {
  it("the '1 matches: scored 2, conceded 1' profile raises NO stats flag (venue n<3 regression)", () => {
    const stats = {
      goals: {
        home: { avg_scored: 2.9, avg_conceded: 0.8 },
        away: { avg_scored: 1.1, avg_conceded: 2.4 },
      },
      cards: {
        home: { yellowAvg: 3.5, redAvg: 0.3 },
        away: { yellowAvg: 3.0, redAvg: 0.2 },
      },
      corners: {
        home: { for: 8.0, against: 3.0 },
        away: { for: 4.0, against: 7.0 },
      },
    };
    // nHome/nAway = 1 reproduces "1 matches: scored 2, conceded 1"
    const gf = buildEngineGreenFlags(analysisFor(stats, { nHome: 1, nAway: 1 }));
    // overall n=1 (< 6) suppresses every season-rate flag; venue undefined
    const statsFlags = gf.flags.filter((f) => f.kind === "stats");
    expect(statsFlags).toEqual([]);
    expect(gf.flags.find((f) => f.label.includes("High home attack"))).toBeUndefined();
    expect(gf.flags.find((f) => f.label.includes("Card-heavy fixture"))).toBeUndefined();
    expect(gf.flags.find((f) => f.label.includes("Corner-heavy fixture"))).toBeUndefined();
    expect(gf.flags.find((f) => f.label.includes("n=1"))).toBeUndefined();
  });

  it("overall rate flags fire ONLY at n≥6 and are stamped with the sample", () => {
    const stats = {
      goals: {
        home: { avg_scored: 2.9, avg_conceded: 0.8 },
        away: { avg_scored: 1.1, avg_conceded: 2.4 },
      },
      cards: {
        home: { yellowAvg: 5.0, redAvg: 0.4 },
        away: { yellowAvg: 4.5, redAvg: 0.1 },
      },
      corners: {
        home: { for: 11.5, against: 11.0 },
        away: { for: 11.0, against: 11.5 },
      },
    };
    const gf = buildEngineGreenFlags(analysisFor(stats, { nHome: 8, nAway: 8 }));
    const highAttack = gf.flags.find((f) => f.label.includes("High home attack"));
    expect(highAttack).toBeTruthy();
    expect(highAttack!.sampleSize).toBe(8);
    expect(highAttack!.label).toContain("(n=8)");
    const cards = gf.flags.find((f) => f.label.includes("Card-heavy fixture"));
    expect(cards).toBeTruthy();
    expect(cards!.sampleSize).toBe(8);
    const corners = gf.flags.find((f) => f.label.includes("Corner-heavy fixture"));
    expect(corners).toBeTruthy();
    expect(corners!.sampleSize).toBe(8);
    // all rate flags have a stamped sample >= 6
    for (const f of gf.flags) {
      if (f.kind === "stats") {
        expect(f.sampleSize).toBeGreaterThanOrEqual(6);
        expect(f.label).toMatch(/n=\d+/);
      }
    }
  });

  it("venue HT/SH share flags fire only at n≥3 and are stamped", () => {
    const base = {
      goals: {
        home: { avg_scored: 2.0, avg_conceded: 1.2 },
        away: { avg_scored: 1.4, avg_conceded: 1.6 },
      },
    };
    const recentMatches = (n: number) => ({
      home: Array.from({ length: n }, () => ({ gf: 2, ga: 1, htGf: 1.4 })),
      away: Array.from({ length: n }, () => ({ gf: 1.4, ga: 2, htGf: 1.0 })),
    });
    // shares: 1.4/2.0=0.70 and 1.0/1.4=0.71 → both >=0.6 → fast-starters (n=3)
    const rich = { ...base, recentMatches: recentMatches(3) };
    const gf = buildEngineGreenFlags(analysisFor(rich, { nHome: 8, nAway: 8 }));
    const fast = gf.flags.find((f) => f.label.includes("Fast starters"));
    expect(fast).toBeTruthy();
    expect(fast!.sampleSize).toBe(3);
    expect(fast!.label).toContain("(n=3)");

    // n=2 venue share must NOT fire
    const thin = analysisFor({ ...base, recentMatches: recentMatches(2) }, { nHome: 8, nAway: 8 });
    const gfThin = buildEngineGreenFlags(thin);
    expect(gfThin.flags.find((f) => f.label.includes("Fast starters"))).toBeUndefined();
  });

  it("H2H unders flag fires at n≥3 with the meeting sample stamped", () => {
    const stats = {
      goals: {
        home: { avg_scored: 2.0, avg_conceded: 1.2 },
        away: { avg_scored: 1.4, avg_conceded: 1.6 },
      },
      h2h: {
        total: 4,
        matches: [
          { homeGoals: 0, awayGoals: 1 },
          { homeGoals: 1, awayGoals: 0 },
          { homeGoals: 1, awayGoals: 1 },
          { homeGoals: 0, awayGoals: 0 },
        ],
      },
    };
    const gf = buildEngineGreenFlags(analysisFor(stats, { nHome: 10, nAway: 10 }));
    const unders = gf.flags.find((f) => f.label.includes("H2H unders trend"));
    expect(unders).toBeTruthy();
    expect(unders!.sampleSize).toBe(4);
    expect(unders!.label).toContain("4/4 under 2.5");
  });

  it("factual signals (rest edge, key-player out, card-prone referee) need no sample bar", () => {
    const stats = {
      goals: {
        home: { avg_scored: 2.0, avg_conceded: 1.2 },
        away: { avg_scored: 1.4, avg_conceded: 1.6 },
      },
      congestion: { home: { rest_days: 5.0 }, away: { rest_days: 8.2 } },
      availability: { home: { keyPlayerPresent: 0 } },
    };
    const gfExtras = {
      nHome: 20,
      nAway: 20,
      refereeCardsRate: 5.1,
      refereeCardsRateSrc: "empirical",
    } as unknown as Partial<OracleEngineFixture>;
    const gf = buildEngineGreenFlags(analysisFor(stats, gfExtras));
    const restEdge = gf.flags.find((f) => f.label.includes("Rest edge away"));
    expect(restEdge).toBeTruthy();
    expect(restEdge!.sampleSize).toBeUndefined();
    const keyOut = gf.flags.find((f) => f.label.includes("Key player out (home)"));
    expect(keyOut).toBeTruthy();
    const ref = gf.flags.find((f) => f.label.includes("Card-prone referee"));
    expect(ref).toBeTruthy();
    // a league-mean fallback referee must NEVER fire (would fabricate a trait)
    const noRefExtras = {
      nHome: 20,
      nAway: 20,
      refereeCardsRate: 5.1,
      refereeCardsRateSrc: "league_mean_fallback",
    } as unknown as Partial<OracleEngineFixture>;
    const noRef = buildEngineGreenFlags(analysisFor(stats, noRefExtras));
    expect(noRef.flags.find((f) => f.label.includes("Card-prone referee"))).toBeUndefined();
  });
});
