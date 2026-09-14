/** [2026-09-06 — owner confluence directive] Data-consumption confluence tests:
 *  the fixture-level goal-richness / corner-richness independent-indicator
 *  counters and the data-dominant side that drive the goals-family seat and
 *  (Batch-2) corners-family seat. Locks the counters themselves so the seat
 *  directive never operates on fabricated confluence.
 */
import { describe, expect, it } from "vitest";
import { deriveDataConsumption } from "../src/marketsV3/dataConsumption.js";
import type { OracleEngineFixture } from "../src/marketsV3/oracleBetMarketEngine.js";

function mk(rawScraped: Record<string, unknown>): OracleEngineFixture {
  return {
    home: "Home",
    away: "Away",
    league: "Premier League",
    kickoffUtc: "2026-09-06T20:00:00Z",
    rawScraped,
  } as OracleEngineFixture;
}

const goalRichStats = {
  stats: {
    goals: {
      home: { avg_scored: 2.2, avg_conceded: 0.9 },
      away: { avg_scored: 1.9, avg_conceded: 1.1 },
    },
    recentGoals: { home: { scored_avg: 3.1 }, away: { scored_avg: 2.6 } },
    scoringConceding: {
      home: {
        btts_rate: 0.6,
        failed_to_score_rate: 0.1,
        clean_sheet_rate: 0.3,
        scoring_1h_rate: 0.4,
      },
      away: {
        btts_rate: 0.55,
        failed_to_score_rate: 0.15,
        clean_sheet_rate: 0.2,
        scoring_1h_rate: 0.35,
      },
    },
    possessionValue: { home: { shots_on_target_avg: 4.1 }, away: { shots_on_target_avg: 2.1 } },
    xg: {
      home: { xgf: 1.9, xga: 1.0, xg_confidence: "high" },
      away: { xgf: 1.6, xga: 1.2, xg_confidence: "high" },
    },
    overunder: { home: { over_2_5: 0.62 }, away: { over_2_5: 0.58 } },
  },
};

const cornerRichStats = {
  stats: {
    recentCorners: { home: 6.2, away: 5.4 },
    recentCornersAgainst: { home: 4.0, away: 3.6 },
    squadAverages: { home: { height_cm: 184 }, away: { height_cm: 182 } },
  },
};

describe("[2026-09-06] data-consumption confluence counters", () => {
  it("counts ≥3 independent goal-richness indicators + dominant side from stats", () => {
    const ds = deriveDataConsumption(mk(goalRichStats as Record<string, unknown>));
    expect(ds.goalConfluence).toBeDefined();
    expect(ds.goalConfluence!.count).toBeGreaterThanOrEqual(3);
    // real xG + FT trend + BTTS + SOT + O2.5 baseline all present
    expect(ds.goalConfluence!.detail).toContain("real xG");
    expect(ds.goalConfluence!.detail.some((d) => d.startsWith("FT"))).toBe(true);
    expect(ds.goalConfluence!.detail).toContain("BTTS rates");
    expect(ds.goalConfluence!.detail).toContain("SOT attack");
    expect(ds.goalConfluence!.detail).toContain("O2.5 base");
    // dominant side: home avg_scored 2.2 vs away 1.9 → Δ 0.3 < 0.35 bar → null
    expect(ds.dominantSide).toBeNull();
  });

  it("sets dominant side when one side out-scores by ≥ the differential bar", () => {
    const ds = deriveDataConsumption(
      mk({
        stats: {
          goals: { home: { avg_scored: 2.4 }, away: { avg_scored: 1.6 } },
          recentGoals: { home: { scored_avg: 2.9 } },
        },
      } as Record<string, unknown>)
    );
    expect(ds.dominantSide).toBe("home");
  });

  it("[2026-09-14 E6 — v3 H-6] corner means count; blob PRESENCE never does", () => {
    const ds = deriveDataConsumption(mk(cornerRichStats as Record<string, unknown>));
    expect(ds.corners).toBeDefined();
    expect(ds.cornerConfluence).toBeDefined();
    // total ≈ (6.2+3.6)/2 + (5.4+4.0)/2 = 4.9 + 4.7 = 9.6 → ≥9.5 indicator fires
    expect(ds.cornerConfluence!.detail.some((d) => d.startsWith("total"))).toBe(true);
    // [E6 regression pin — flipped from the presence-bonus era] recentCorners
    // + squadAverages blobs exist here but carry NO shot volume / H2H corner
    // stats ⇒ they add NOTHING: count is exactly the mean indicators (1).
    expect(ds.cornerConfluence!.count).toBe(1);
    expect(ds.cornerConfluence!.detail).not.toContain("corner history");
    expect(ds.cornerConfluence!.detail).not.toContain("squad height");
  });

  it("[2026-09-14 E6] 6-field shot volume ≥15 counts once; <6 fields flags C3-PARSE (never silent)", () => {
    const shots = (h: Array<[number, number, number]>, a: Array<[number, number, number]>) => ({
      stats: {
        possessionValue: {
          home: {
            shots_on_target_avg: h[0][0],
            shots_off_target_avg: h[0][1],
            shots_blocked_avg: h[0][2],
          },
          away: {
            shots_on_target_avg: a[0][0],
            shots_off_target_avg: a[0][1],
            shots_blocked_avg: a[0][2],
          },
        },
      },
    });
    // 4.5+4.0+3.5 home + 3.0+2.5+2.0 away = 19.5 ≥ 15, all 6 fields proven
    const full = deriveDataConsumption(
      mk(shots([[4.5, 4.0, 3.5]], [[3.0, 2.5, 2.0]]) as Record<string, unknown>)
    );
    expect(full.cornerConfluence).toBeDefined();
    expect(full.cornerConfluence!.count).toBe(1);
    expect(full.cornerConfluence!.detail).toContain("shot volume 19.5 (6 fields)");

    // 5 fields only (away blocked absent) ⇒ the C3-PARSE flag rides at
    // count 0 — a VISIBLE handled state, never a silent skip.
    const partial = deriveDataConsumption(
      mk({
        stats: {
          possessionValue: {
            home: { shots_on_target_avg: 4.5, shots_off_target_avg: 4.0, shots_blocked_avg: 3.5 },
            away: { shots_on_target_avg: 3.0, shots_off_target_avg: 2.5 },
          },
        },
      } as Record<string, unknown>)
    );
    expect(partial.cornerConfluence).toBeDefined();
    expect(partial.cornerConfluence!.count).toBe(0); // no counted indicator…
    expect(partial.cornerConfluence!.detail.some((d) => d.startsWith("C3-PARSE: 5/6"))).toBe(true); // …but the flag is visible
  });

  it("[2026-09-14 E6] H2H corner stats count; scorelines-only H2H never does", () => {
    const withCorners = deriveDataConsumption(
      mk({
        stats: {
          h2h: {
            total: 2,
            matches: [
              { home_goals: 2, away_goals: 1, home_corners: 7, away_corners: 4 },
              { home_goals: 1, away_goals: 1, home_corners: 5, away_corners: 6 },
            ],
          },
        },
      } as Record<string, unknown>)
    );
    expect(withCorners.cornerConfluence).toBeDefined();
    expect(withCorners.cornerConfluence!.count).toBe(1);
    expect(withCorners.cornerConfluence!.detail).toContain("H2H corner stats");

    // scorelines only — a "corner" substring or bare scoreline is NOT evidence
    const scorelinesOnly = deriveDataConsumption(
      mk({
        stats: {
          h2h: {
            total: 2,
            matches: [
              { home_goals: 2, away_goals: 1 },
              { home_goals: 1, away_goals: 1 },
            ],
          },
        },
      } as Record<string, unknown>)
    );
    expect(scorelinesOnly.cornerConfluence).toBeUndefined();
  });

  it("reports zero confluence for an empty scrape (never fabricates)", () => {
    const ds = deriveDataConsumption(mk({ stats: {} }));
    expect(ds.goalConfluence).toBeUndefined();
    expect(ds.cornerConfluence).toBeUndefined();
    expect(ds.fhConfluence).toBeUndefined();
    expect(ds.dominantSide).toBeNull();
  });

  it("[2026-09-07 — HT seat] counts the first-half family from FH-share signals", () => {
    // home scoring_1h_rate 0.62 → indicator 1 (≥0.55); both ≥0.45 → indicator
    // 2; home recent FT trend 2.4 ≥2.2 with fh ≥0.5 → indicator 3.
    const ds = deriveDataConsumption(
      mk({
        stats: {
          recentGoals: { home: { scored_avg: 2.4 }, away: { scored_avg: 1.6 } },
          scoringConceding: {
            home: { scoring_1h_rate: 0.62 },
            away: { scoring_1h_rate: 0.5 },
          },
        },
      } as Record<string, unknown>)
    );
    expect(ds.fhConfluence).toBeDefined();
    expect(ds.fhConfluence!.count).toBe(3);
    expect(ds.fhConfluence!.detail).toContain("FH share ≥55%");
    expect(ds.fhConfluence!.detail).toContain("FH both ≥45%");
    expect(ds.fhConfluence!.detail).toContain("home FT×FH");
  });

  it("[2026-09-07 — HT seat] league-norm FH shares (~0.45) never fabricate confluence", () => {
    const ds = deriveDataConsumption(
      mk({
        stats: {
          recentGoals: { home: { scored_avg: 1.2 }, away: { scored_avg: 1.1 } },
          scoringConceding: {
            home: { scoring_1h_rate: 0.44 },
            away: { scoring_1h_rate: 0.4 },
          },
        },
      } as Record<string, unknown>)
    );
    expect(ds.fhConfluence).toBeUndefined();
  });

  it("[2026-09-09 — P8 wiring] goals-per-minute histogram feeds the goal confluence (Indicator 7)", () => {
    // goalMinutes is a B-0/P8 token-host shell: the scraper does NOT capture it
    // yet (today's lake is 0/202), so this must fire ONLY when the histogram is
    // actually present and dense (side sum ≥ 3) — and stay inert otherwise.
    const dense = deriveDataConsumption(
      mk({
        stats: {
          goalMinutes: {
            home: [
              { minute: 12, n: 1 },
              { minute: 34, n: 1 },
              { minute: 51, n: 1 },
              { minute: 78, n: 1 },
            ],
            away: [{ minute: 23, n: 1 }],
          },
        },
      } as Record<string, unknown>)
    );
    // home sums to 4 ≥ 3 → the indicator fires
    expect(dense.goalConfluence).toBeDefined();
    expect(dense.goalConfluence!.detail.some((d) => d.startsWith("per-min goals"))).toBe(true);

    const sparse = deriveDataConsumption(
      mk({
        stats: { goalMinutes: { home: [{ minute: 12, n: 1 }], away: [] } },
      } as Record<string, unknown>)
    );
    // sums are 1 and 0 — never fabricate above the 3-goal bar
    expect(sparse.goalConfluence).toBeUndefined();

    const absent = deriveDataConsumption(mk({ stats: {} }));
    expect(absent.goalConfluence).toBeUndefined();
  });

  it("[2026-09-10 Phase D] H2H overs rate feeds goal confluence (Indicator 8)", () => {
    // 5 meetings, 4 of them ≥ 3 total goals (5-2, 4-2, 6-2, 3-0) → overs 4/5 =
    // 0.8 ≥ 0.6 with n ≥ 3 → an independent goal-richness indicator.
    const ds = deriveDataConsumption(
      mk({
        stats: {
          h2h: {
            total: 5,
            matches: [
              { home_goals: 5, away_goals: 2 },
              { home_goals: 4, away_goals: 2 },
              { home_goals: 6, away_goals: 2 },
              { home_goals: 3, away_goals: 0 },
              { home_goals: 1, away_goals: 0 },
            ],
          },
        },
      } as Record<string, unknown>)
    );
    expect(ds.goalConfluence).toBeDefined();
    expect(ds.goalConfluence!.detail.some((d) => d.startsWith("H2H overs 4/5"))).toBe(true);

    // A single big meeting is not evidence (n < 3) — stays inert.
    const thin = deriveDataConsumption(
      mk({ stats: { h2h: { matches: [{ home_goals: 4, away_goals: 3 }] } } } as Record<
        string,
        unknown
      >)
    );
    expect(thin.goalConfluence?.detail.some((d) => d.startsWith("H2H overs")) ?? false).toBe(false);
  });

  it("[2026-09-10 Phase D] SH goal volume from recent-match half times feeds goal confluence (Indicator 9)", () => {
    // recentMatchDetails: gf vs htGf per side. Home: (4-1, 3-1, 4-0) → SH 3,2,4
    // avg 3.0 ≥ 1.5 → the independent SH-goals indicator fires.
    const ds = deriveDataConsumption(
      mk({
        stats: {
          recentMatchDetails: {
            home: [
              { gf: 4, htGf: 1 },
              { gf: 3, htGf: 1 },
              { gf: 4, htGf: 0 },
            ],
            away: [
              { gf: 1, htGf: 0 },
              { gf: 2, htGf: 1 },
            ],
          },
        },
      } as Record<string, unknown>)
    );
    expect(ds.goalConfluence).toBeDefined();
    expect(ds.goalConfluence!.detail.some((d) => d.startsWith("SH 3.0 avg"))).toBe(true);

    // Late-game-low recent matches (both halves roughly equal) never fabricate.
    const quiet = deriveDataConsumption(
      mk({
        stats: {
          recentMatchDetails: {
            home: [
              { gf: 1, htGf: 1 },
              { gf: 0, htGf: 0 },
            ],
          },
        },
      } as Record<string, unknown>)
    );
    expect(quiet.goalConfluence?.detail.some((d) => d.startsWith("SH")) ?? false).toBe(false);
  });
});
