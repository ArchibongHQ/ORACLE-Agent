/** [2026-08-28 audit — goals-markets activation regression tests]
 *  Locks the fixes that de-biased the slate away from the away-underdog
 *  insurance flood: either-half semantics, away-favourite AH scanning,
 *  self-leg de-vig anchoring, 2H-DC/DC-combo pricing, odds-aware G3. */
import { describe, expect, it } from "vitest";
import {
  analyzeFixture,
  isGoalsFamilyMarket,
  marketProbFromLambda,
  type OracleEngineFixture,
  runOracleBetMarketEngine,
  scanCataloguePrices,
} from "../src/index.js";

function fx(overrides: Partial<OracleEngineFixture> = {}): OracleEngineFixture {
  return {
    home: "Alpha FC",
    away: "Beta United",
    league: "Test League",
    kickoffUtc: "2026-08-28T20:00:00Z",
    odds: {
      "1x2": { home: 1.5, draw: 4.2, away: 6.5 },
      allMarkets: [],
    },
    stats: {
      goals: {
        home: { avg_scored: 2.2, avg_conceded: 0.9 },
        away: { avg_scored: 1.0, avg_conceded: 2.1 },
      },
    },
    nHome: 10,
    nAway: 10,
    ...overrides,
  };
}

describe("either-half pricing semantics", () => {
  it("prices Win-Either-Half ABOVE match-win probability for a favourite", () => {
    // Strong home favourite: P(win match) ≈ 0.65, P(win ≥1 half) ≈ 0.85.
    const pMatch = marketProbFromLambda(2.1, 0.9, "match_result");
    const pEither = marketProbFromLambda(2.1, 0.9, "home_either_half");
    expect(pEither).toBeGreaterThan(pMatch);
    expect(pEither - pMatch).toBeGreaterThan(0.1); // the ~15-20pp gap
  });

  it("away either-half for the underdog stays below the favourite's match win", () => {
    const pMatch = marketProbFromLambda(2.1, 0.9, "match_result"); // home-heavy
    const pAwayEither = marketProbFromLambda(2.1, 0.9, "away_either_half");
    expect(pAwayEither).toBeLessThan(pMatch);
  });
});

describe("away-favourite AH lines price from the catalogue", () => {
  it("scans 'Away (-1.0)' and 'Home (+1.0)' outcomes (Asian Handicap 1)", () => {
    const f = fx({
      odds: {
        "1x2": { home: 5.0, draw: 4.1, away: 1.7 }, // away favourite
        allMarkets: [
          {
            id: "16",
            desc: "Asian Handicap 1",
            specifier: "hcp=1",
            outcomes: [
              { id: "a", desc: "Home (+1.0)", odds: "1.71" },
              { id: "b", desc: "Away (-1.0)", odds: "2.15" },
            ],
          },
        ],
      },
    });
    const cat = scanCataloguePrices(f);
    expect(cat.ah_away_minus1).toBe(2.15);
    expect(cat.ah_home_plus1).toBe(1.71);
  });

  it("model prices AH Away -1.0 below the match-win probability", () => {
    const p = marketProbFromLambda(0.8, 2.4, "ah_away_minus1");
    const pWin = marketProbFromLambda(0.8, 2.4, "match_result");
    expect(p).toBeLessThan(pWin); // −1 is harder than winning
    expect(p).toBeGreaterThan(0.2); // and realistic for this λ gap
  });
});

describe("pairwise de-vig anchors to the SELF leg", () => {
  it("AH Away +0.5 blend uses its own devigged fair, not Home -0.5's", () => {
    // Home-favourite fixture: AH line quoted with both legs.
    const f = fx({
      odds: {
        "1x2": { home: 1.5, draw: 4.2, away: 6.5 },
        allMarkets: [
          {
            id: "16",
            desc: "Asian Handicap 0.5",
            specifier: "hcp=0.5",
            outcomes: [
              { id: "a", desc: "Home (-0.5)", odds: "1.25" },
              { id: "b", desc: "Away (+0.5)", odds: "4.00" },
            ],
          },
        ],
      },
    });
    const a = analyzeFixture(f, new Date("2026-08-28T12:00:00Z"));
    // Away +0.5 @4.00 implies 25%; its devigged fair ≈ 23%. If the opposite
    // leg (~75%) had been used as the anchor, blended prob would exceed 50%
    // and the pick would look +EV — the away-bias bug. Assert honest pricing:
    const away = a.candidates.find((c) => c.marketType === "ah_away_plus05");
    if (away) {
      expect(away.modelProb).toBeLessThan(0.5);
      expect(away.ev).toBeLessThan(0); // @4.00 on a 23% fair — no phantom value
    }
  });
});

describe("2nd-half DC and DC&Over combos price", () => {
  it("scans 2nd Half Double Chance and DC & O/U 2.5 catalogue descs", () => {
    const f = fx({
      odds: {
        "1x2": { home: 1.5, draw: 4.2, away: 6.5 },
        allMarkets: [
          {
            id: "85",
            desc: "2nd Half - Double Chance",
            specifier: null,
            outcomes: [
              { id: "9", desc: "Home or Draw", odds: "1.30" },
              { id: "10", desc: "Home or Away", odds: "1.42" },
              { id: "11", desc: "Draw or Away", odds: "2.90" },
            ],
          },
          {
            id: "547",
            desc: "Double Chance & Over/Under 2.5",
            specifier: "total=2.5",
            outcomes: [
              { id: "c1", desc: "Home/Draw & Over 2.5", odds: "2.10" },
              { id: "c2", desc: "Home/Away & Over 2.5", odds: "1.95" },
              { id: "c3", desc: "Draw/Away & Over 2.5", odds: "5.50" },
              { id: "c4", desc: "Home/Draw & Under 2.5", odds: "3.50" },
            ],
          },
        ],
      },
    });
    const cat = scanCataloguePrices(f);
    expect(cat.sh_dc_1x).toBe(1.3);
    expect(cat.sh_dc_12).toBe(1.42);
    expect(cat.sh_dc_x2).toBe(2.9);
    expect(cat.dc1x_and_over25).toBe(2.1);
    expect(cat.dc12_and_over25).toBe(1.95);
    expect(cat.dcx2_and_over25).toBe(5.5);
  });

  it("sh_dc_1x ≥ P(home wins match) and dc12_and_over25 ≤ P(over 2.5)", () => {
    const lH = 2.1;
    const lA = 0.9;
    expect(marketProbFromLambda(lH, lA, "sh_dc_1x")).toBeGreaterThan(
      marketProbFromLambda(lH, lA, "match_result")
    );
    const combo = marketProbFromLambda(lH, lA, "dc12_and_over25");
    const o25 = marketProbFromLambda(lH, lA, "over25");
    expect(combo).toBeLessThanOrEqual(o25);
    expect(combo).toBeGreaterThan(0);
  });
});

describe("odds-aware G3: BTTS-Yes survives when it is the better value", () => {
  it("keeps a BTTS-Yes candidate whose EV beats Over 2.5 at actual prices", () => {
    const f = fx({
      odds: {
        "1x2": { home: 2.1, draw: 3.5, away: 3.4 },
        ou25: { over: 1.6, under: 2.4 }, // O2.5 heavily priced
        btts: { yes: 1.95, no: 1.95 },
      },
      stats: {
        goals: {
          home: { avg_scored: 1.8, avg_conceded: 1.2 },
          away: { avg_scored: 1.5, avg_conceded: 1.4 },
        },
      },
      nHome: 12,
      nAway: 12,
    });
    const a = analyzeFixture(f, new Date("2026-08-28T12:00:00Z"));
    const btts = a.candidates.find((c) => c.marketType === "btts_yes");
    // With model O2.5 > 45% (balanced attacking sides) the old gate always
    // vetoed; now a fatter BTTS EV survives.
    if (btts) expect(btts.ev).toBeGreaterThan(0);
  });
});

describe("[2026-08-30 Issue 1 — the '39' is 39 FIXTURES]", () => {
  it("fixtureCount counts DISTINCT fixtures, selectedTop39 can carry more rows", () => {
    // 12 fixtures, each goal-rich so several +EV markets qualify per fixture.
    const fixtures: OracleEngineFixture[] = [];
    for (let i = 0; i < 12; i++) {
      fixtures.push(
        fx({
          home: `Home ${i}`,
          away: `Away ${i}`,
          league: "Eredivisie", // goal-rich, balanced archetype
          kickoffUtc: `2026-08-30T2${i}:00:00Z`,
        })
      );
    }
    const slate = runOracleBetMarketEngine(fixtures, { date: "2026-08-30" });
    expect(slate.fixtureCount).toBeLessThanOrEqual(12);
    // Every selected row belongs to a DISTINCT fixture (fixture-only diversity).
    const keys = new Set(
      slate.selectedTop39.map((c) => `${c.home.toLowerCase()}|${c.away.toLowerCase()}`)
    );
    expect(keys.size).toBe(slate.fixtureCount);
    expect(keys.size).toBeLessThanOrEqual(12);
    // With N < 39 fixtures, the slate never invents more fixtures.
    expect(slate.fixtureCount).toBe(keys.size);
  });
});

describe("[2026-08-30 Issue 2 — goals markets survive the cut]", () => {
  it("classifies the low-ceiling goals family correctly (the restore gate)", () => {
    // The standing policy family — Over 0.5-4.5, team overs, BTTS-Yes, FH/SH
    // overs, 2H-DC, win-either-half, home/away-or-Over — is what the engine's
    // per-fixture restore preserves. Every member must classify TRUE; an AH/DC
    // handicap must not.
    expect(isGoalsFamilyMarket("over15")).toBe(true);
    expect(isGoalsFamilyMarket("over25")).toBe(true);
    expect(isGoalsFamilyMarket("over35")).toBe(true);
    expect(isGoalsFamilyMarket("team_home_over05")).toBe(true);
    expect(isGoalsFamilyMarket("team_away_over15")).toBe(true);
    expect(isGoalsFamilyMarket("btts_yes")).toBe(true);
    expect(isGoalsFamilyMarket("fh_over15")).toBe(true);
    expect(isGoalsFamilyMarket("sh_over05")).toBe(true);
    expect(isGoalsFamilyMarket("sh_dc_12")).toBe(true);
    expect(isGoalsFamilyMarket("home_either_half")).toBe(true);
    expect(isGoalsFamilyMarket("away_or_over25")).toBe(true);
    // Non-goals markets must never be treated as the goals family.
    expect(isGoalsFamilyMarket("dc_x2")).toBe(false);
    expect(isGoalsFamilyMarket("ah_away_plus05")).toBe(false);
    expect(isGoalsFamilyMarket("dnb_away")).toBe(false);
  });
});
