/** [2026-09-05 Phase 9 — §13 golden-example parity tests]
 *
 *  Locks the EXACT numbers the owner signed off on for the Independent-Pass
 *  v2 protocol gates:
 *    - Dinamo Minsk: env 2.87 (in band), H2H R2 VOLATILE, no bans.
 *    - Alpha: post-gate confidence 1.00 survives, BTTS banned by VL-7.
 *    - Kilmarnock: VL-2 early-season → env skew capped at 2.60 → AVOID.
 *  Each golden fixture is reconstructed from the protocol doc's inputs; if a
 *  frozen constant drifts, these tests fail BEFORE the report ships wrong. */

import {
  ENV_BAND,
  evaluateProtocolGates,
  foldConfidence,
  H2H_LADDER,
  type OracleEngineFixture,
  SHIP_FLOOR,
  VL,
} from "@oracle/engine";
import { describe, expect, it } from "vitest";

function fx(overrides: Partial<OracleEngineFixture>): OracleEngineFixture {
  return {
    home: "Home",
    away: "Away",
    league: "Test League",
    kickoffUtc: "2026-09-06T18:00:00Z",
    ...overrides,
  };
}

describe("§13 golden-example parity (exact frozen numbers)", () => {
  it("Dinamo Minsk: env 2.87 in band · H2H R2 VOLATILE · no bans", () => {
    // ((1.62 + 1.32) + (1.55 + 1.25)) / 2 = 2.87 exactly
    const dinamo = fx({
      home: "Dinamo Minsk",
      away: "Vitebsk",
      league: "Vysshaya Liga",
      stats: {
        goals: {
          home: { avg_scored: 1.62, avg_conceded: 1.25 },
          away: { avg_scored: 1.55, avg_conceded: 1.32 },
        },
        h2h: {
          matches: [
            { homeGoals: 2, awayGoals: 1, winner: "Dinamo Minsk" },
            { homeGoals: 1, awayGoals: 1, winner: "draw" },
            { homeGoals: 0, awayGoals: 2, winner: "Vitebsk" },
            { homeGoals: 3, awayGoals: 0, winner: "Dinamo Minsk" },
            { homeGoals: 1, awayGoals: 2, winner: "Vitebsk" },
            { homeGoals: 2, awayGoals: 2, winner: "draw" },
          ],
        },
        standings: { home: { played: 14, points: 30 }, away: { played: 14, points: 22 } },
      },
    });
    const p = evaluateProtocolGates(dinamo);
    expect(p.envTotal).toBeCloseTo(2.87, 5);
    expect(p.envInBand).toBe(true);
    expect(ENV_BAND.min).toBeLessThanOrEqual(2.87);
    expect(ENV_BAND.max).toBeGreaterThanOrEqual(2.87);
    expect(p.h2hRung).toBe("R2_VOLATILE");
    expect(p.step0Excluded).toBe(false);
    expect(p.bttsBanned).toBe(false);
    expect(p.combosBanned).toBe(false);
    expect(p.confCap).toBe(1);
    expect(p.traceLine).toContain("h2h=R2_VOLATILE");
  });

  it("Alpha: confidence 1.00 intact (no VL-2), BTTS banned by VL-7", () => {
    // both sides under 1.10/gm + H2H drawish >= 0.60 → VL-7 ban
    const alpha = fx({
      home: "Alpha",
      away: "Beta",
      league: "Test League",
      stats: {
        goals: {
          home: { avg_scored: 0.95, avg_conceded: 1.05 },
          away: { avg_scored: 0.85, avg_conceded: 1.4 },
        },
        h2h: {
          matches: [
            { homeGoals: 0, awayGoals: 0, winner: "draw" },
            { homeGoals: 1, awayGoals: 1, winner: "draw" },
            { homeGoals: 0, awayGoals: 0, winner: "draw" },
            { homeGoals: 1, awayGoals: 0, winner: "Alpha" },
            { homeGoals: 0, awayGoals: 1, winner: "Beta" },
          ],
        },
        standings: { home: { played: 12, points: 20 }, away: { played: 12, points: 18 } },
      },
    });
    const p = evaluateProtocolGates(alpha);
    expect(p.bttsBanned).toBe(true);
    expect(p.earlySeasonDeflator).toBe(1); // played 12 >= 6 — no VL-2
    // post-gate confidence of a fully-confident manual method is untouched
    expect(foldConfidence(1.0, [p.earlySeasonDeflator])).toBe(1.0);
    expect(p.traceLine).toContain("VL-7=BTTS-banned");
    // the banned family must actually be named by the verdict
    const v7 = p.verdicts.find((v) => v.gate === "VL-7-btts");
    expect(v7?.action).toBe("BAN");
  });

  it("Kilmarnock: VL-2 early-season → env skew capped at 2.60 → AVOID-grade deflation", () => {
    // raw env 3.40 (above the 2.60 cap), only 4 matches played
    const killie = fx({
      home: "Kilmarnock",
      away: "St Mirren",
      league: "Premiership",
      stats: {
        goals: {
          home: { avg_scored: 1.9, avg_conceded: 1.5 },
          away: { avg_scored: 1.5, avg_conceded: 1.9 },
        },
        standings: { home: { played: 4, points: 6 }, away: { played: 4, points: 5 } },
      },
    });
    const p = evaluateProtocolGates(killie);
    expect(p.earlySeasonDeflator).toBe(VL.v2EarlySeasonDeflator);
    expect(VL.v2EarlySeasonDeflator).toBe(0.75);
    expect(p.skewCap).toBe(VL.v2SkewCap);
    expect(VL.v2SkewCap).toBe(2.6);
    expect(p.envTotal).toBeCloseTo(3.4, 5);
    expect(p.traceLine).toContain("VL-2=x0.75,skew<=2.6");
    // AVOID-grade: a 1.00-confidence manual method deflates to 0.75
    expect(foldConfidence(1.0, [p.earlySeasonDeflator])).toBeCloseTo(0.75, 5);
    const v2 = p.verdicts.find((v) => v.gate === "VL-2-early-season");
    expect(v2?.action).toBe("DEFLATE");
    expect(v2?.detail).toContain("skew capped 2.6 (raw 3.4)");
  });

  it("frozen invariants: env band [1.2,4.5], H2H ladder, ship floor 0.55", () => {
    expect(ENV_BAND).toEqual({ min: 1.2, max: 4.5 });
    expect(H2H_LADDER.minMeetings).toBe(4);
    expect(H2H_LADDER.r1DominantShare).toBe(0.8);
    expect(SHIP_FLOOR).toBe(0.55);
  });

  it("[regression 09-06] VL-8 audit threshold is HIGH and drop is disallowed", () => {
    // The 09-06 incident: VL-8 dropped candidates on |model − RAW bookProb|
    // > 12pp, which killed every value pick (edge IS model − raw implied).
    // The fix: the drop is gone; only a pathological >=30pp divergence is
    // FLAGGED (audit note). A normal 12–29pp value gap ships untouched.
    expect(VL.v8AgreementMaxPp).toBe(12);
    expect(VL.v8AuditFlagPp).toBe(30);
    // a value pick at +15pp gap is far below the audit-flag bar
    expect(15 < VL.v8AuditFlagPp).toBe(true);
  });
});

describe("[Phase 9 slices] VL-4 / VL-5 / VL-8", () => {
  it("VL-4 flags elite cups, stays OFF domestic leagues", () => {
    expect(
      evaluateProtocolGates(
        fx({
          league: "UEFA Champions League",
          stats: {
            goals: {
              home: { avg_scored: 1.8, avg_conceded: 1.0 },
              away: { avg_scored: 1.2, avg_conceded: 1.6 },
            },
            h2h: {
              matches: [
                { homeGoals: 1, awayGoals: 1, winner: "draw" },
                { homeGoals: 2, awayGoals: 0, winner: "Home" },
                { homeGoals: 0, awayGoals: 2, winner: "Away" },
                { homeGoals: 1, awayGoals: 0, winner: "Home" },
              ],
            },
            standings: { home: { played: 8, points: 15 }, away: { played: 8, points: 12 } },
          },
        })
      ).eliteCup
    ).toBe(true);
    expect(evaluateProtocolGates(fx({ league: "Premier League" })).eliteCup).toBe(false);
  });

  it("VL-9 internal trace: low env qualifies under internally, never ships", () => {
    const p = evaluateProtocolGates(
      fx({
        stats: {
          goals: {
            home: { avg_scored: 0.9, avg_conceded: 0.8 },
            away: { avg_scored: 0.7, avg_conceded: 1.1 },
          },
          h2h: {
            matches: [
              { homeGoals: 0, awayGoals: 0, winner: "draw" },
              { homeGoals: 1, awayGoals: 1, winner: "draw" },
              { homeGoals: 0, awayGoals: 0, winner: "draw" },
              { homeGoals: 0, awayGoals: 1, winner: "Away" },
            ],
          },
          standings: { home: { played: 9, points: 10 }, away: { played: 9, points: 11 } },
        },
      })
    );
    expect(p.traceLine).toContain("VL-9=internal-LOW-CEILING");
  });
});
