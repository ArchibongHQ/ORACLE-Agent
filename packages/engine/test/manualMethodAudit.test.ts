import { describe, expect, it } from "vitest";
import { classifyFixture, formPPG, seasonPPG } from "../src/marketsV3/manualMethodLayer.js";
import type { OracleEngineFixture } from "../src/marketsV3/oracleBetMarketEngine.js";
import {
  h2hSideRecord,
  sideOfMarket,
  winRequiredSideOf,
} from "../src/marketsV3/oracleBetMarketEngine.js";

/** [2026-08-31 H5 regression — the RC9/H2 fixes against the REAL 08-31 card]
 *  Aston Villa v Arsenal: the engine shipped "Home Over 1.5 @4.4" against a
 *  6.51/4.58/1.54 market because (a) H2H team names were dropped (per-team
 *  dominance unreadable) and (b) no market-contradiction guard existed.
 *  These tests lock both fixes with the fixture's actual scraped data. */

const VILLA_ARSENAL_H2H = [
  { homeTeam: "Arsenal", awayTeam: "Aston Villa", homeGoals: 4, awayGoals: 1 },
  { homeTeam: "Aston Villa", awayTeam: "Arsenal", homeGoals: 2, awayGoals: 1 },
  { homeTeam: "Arsenal", awayTeam: "Aston Villa", homeGoals: 2, awayGoals: 2 },
  { homeTeam: "Aston Villa", awayTeam: "Arsenal", homeGoals: 0, awayGoals: 2 },
  { homeTeam: "Arsenal", awayTeam: "Aston Villa", homeGoals: 0, awayGoals: 2 },
  { homeTeam: "Aston Villa", awayTeam: "Arsenal", homeGoals: 1, awayGoals: 0 },
  { homeTeam: "Aston Villa", awayTeam: "Arsenal", homeGoals: 2, awayGoals: 4 },
  { homeTeam: "Arsenal", awayTeam: "Aston Villa", homeGoals: 2, awayGoals: 1 },
  { homeTeam: "Aston Villa", awayTeam: "Arsenal", homeGoals: 0, awayGoals: 1 },
  { homeTeam: "Arsenal", awayTeam: "Aston Villa", homeGoals: 3, awayGoals: 1 },
];

const villaFixture = (h2hMatches: Array<Record<string, unknown>>): OracleEngineFixture =>
  ({
    home: "Aston Villa",
    away: "Arsenal",
    league: "Premier League",
    kickoffUtc: "2026-08-31T19:00:00Z",
    stats: { h2h: { total: h2hMatches.length, matches: h2hMatches } },
  }) as unknown as OracleEngineFixture;

describe("RC9 — h2hSideRecord resolves per-team dominance", () => {
  it("Aston Villa v Arsenal: Arsenal leads 6-1-3 (not 5-1-4 match-relative)", () => {
    const rec = h2hSideRecord(villaFixture(VILLA_ARSENAL_H2H));
    expect(rec.sample).toBe(10);
    // Villa (fixture home) won 3, Arsenal won 6, 1 draw.
    expect(rec.homeWins).toBe(3);
    expect(rec.awayWins).toBe(6);
    expect(rec.draws).toBe(1);
    // 6/10 meetings went over 2.5 goals.
    expect(rec.overs).toBe(6);
    expect(rec.h2hBackedAway).toBe(true);
    expect(rec.h2hBackedHome).toBe(false);
  });

  it("empty/malformed H2H yields a zero sample (never fabricated)", () => {
    const rec = h2hSideRecord(villaFixture([{ homeGoals: null, awayGoals: null }]));
    expect(rec.sample).toBe(0);
    expect(rec.h2hBackedHome).toBe(false);
    expect(rec.h2hBackedAway).toBe(false);
  });
});

describe("H2 — win-required side classification", () => {
  it("classifies win-required vs insurance markets correctly", () => {
    expect(winRequiredSideOf("dc_1x")).toBe("home");
    expect(winRequiredSideOf("dnb_away")).toBe("away");
    expect(winRequiredSideOf("ah_home_minus05")).toBe("home");
    expect(winRequiredSideOf("ah_away_plus15")).toBeNull(); // insurance
    expect(winRequiredSideOf("over25")).toBeNull();
    expect(winRequiredSideOf("team_home_over15")).toBeNull();
    expect(sideOfMarket("team_home_over15")).toBe("home");
  });
});

describe("H3 — manual-method classifier on the real card", () => {
  const villaInput = {
    goalsHome: { avg_scored: 0, avg_conceded: 4 },
    goalsAway: { avg_scored: 3, avg_conceded: 0 },
    formHome: "LLLLW",
    formAway: "WWWLL",
    standingsHome: { points: 0, played: 1 },
    standingsAway: { points: 3, played: 1 },
    h2h: h2hSideRecord(villaFixture(VILLA_ARSENAL_H2H)),
    market: [0.147, 0.208, 0.645], // de-vigged 6.51/4.58/1.54
  };

  it("Aston Villa v Arsenal is NOT a home pick — the away side dominates", () => {
    const v = classifyFixture(villaInput);
    expect(v.strengthEdge).toBeLessThan(0);
    // The verdict must never tell the owner to back Villa.
    expect(v.pick).not.toMatch(/Home/);
  });

  it("Djurgardens-class fixture (H2H 8/10 unders) classifies LOW-CEILING", () => {
    const v = classifyFixture({
      goalsHome: { avg_scored: 2.176, avg_conceded: 1.118 },
      goalsAway: { avg_scored: 1.5, avg_conceded: 1.438 },
      formHome: "WLLWW",
      formAway: "LLWLL",
      standingsHome: { points: 27, played: 17 },
      standingsAway: { points: 20, played: 16 },
      h2h: { homeWins: 3, draws: 3, awayWins: 4, overs: 2, sample: 10 },
      market: [0.61, 0.19, 0.2],
    });
    expect(v.tag).toBe("LOW-CEILING");
    expect(v.pick).toMatch(/Under/);
  });

  it("Sirius v Malmo-class fixture (H2H 8/10 overs) classifies GOALS-RICH", () => {
    const v = classifyFixture({
      goalsHome: { avg_scored: 2.611, avg_conceded: 1.444 },
      goalsAway: { avg_scored: 1.778, avg_conceded: 1.667 },
      formHome: "WLLDW",
      formAway: "WLWLW",
      standingsHome: { points: 40, played: 18 },
      standingsAway: { points: 28, played: 18 },
      h2h: { homeWins: 5, draws: 1, awayWins: 4, overs: 8, sample: 10 },
      market: [0.51, 0.23, 0.26],
    });
    expect(v.tag).toBe("GOALS-RICH");
  });

  it("form PPG and season PPG are honest", () => {
    expect(formPPG("WWWWW")).toBe(3);
    expect(formPPG("LLLLL")).toBe(0);
    expect(formPPG(undefined)).toBe(1.5);
    expect(seasonPPG({ points: 40, played: 18 })).toBeCloseTo(2.22, 2);
    expect(seasonPPG({ points: 9, played: 2 })).toBeNull(); // <5 sample
  });
});

import { detectHighStakes, handicapRiskVetoReason } from "../src/marketsV3/ownerOverrides.js";

describe("O1-O2 owner overrides", () => {
  it("O1 downgrades -1.5 vs a low-block opponent (concedes <1.5/gm)", () => {
    const r = handicapRiskVetoReason({
      marketType: "ah_home_minus15",
      favProb: 0.72,
      oppConceded: 1.2,
      oppScored: 1.4,
    });
    expect(r).toMatch(/downgrade -1.5/);
  });
  it("O1 flags the control-not-blowout profile structurally (no team names)", () => {
    const r = handicapRiskVetoReason({
      marketType: "ah_home_minus15",
      favProb: 0.8,
      oppConceded: 2.0,
      oppScored: 0.6,
    });
    expect(r).toMatch(/control-not-blowout/);
  });
  it("O1 keeps -1.5 when the opponent is neither a low block nor sterile", () => {
    expect(
      handicapRiskVetoReason({
        marketType: "ah_home_minus15",
        favProb: 0.7,
        oppConceded: 1.9,
        oppScored: 1.6,
      })
    ).toBeNull();
  });
  it("O2 detects the Braga v Guimaraes rivalry structurally", () => {
    const s = detectHighStakes({
      home: "Braga",
      away: "Vitoria SC Guimaraes",
      league: "Liga Portugal",
      kickoffUtc: "2026-08-31T00:00:00Z",
    });
    expect(s.highStakes).toBe(true);
    expect(s.reason).toBe("rivalry pair");
  });
  it("O2 top-4 clash with PPG gap <=0.5 is high-stakes", () => {
    const s = detectHighStakes(
      { home: "A", away: "B", league: "X", kickoffUtc: "2026-08-31T00:00:00Z" },
      { home: { pos: 1, points: 30, played: 10 }, away: { pos: 3, points: 28, played: 10 } }
    );
    expect(s.highStakes).toBe(true);
  });
  it("O2 mid-table mismatch is not high-stakes", () => {
    const s = detectHighStakes(
      { home: "A", away: "B", league: "X", kickoffUtc: "2026-08-31T00:00:00Z" },
      { home: { pos: 6, points: 15, played: 10 }, away: { pos: 14, points: 8, played: 10 } }
    );
    expect(s.highStakes).toBe(false);
  });
});
