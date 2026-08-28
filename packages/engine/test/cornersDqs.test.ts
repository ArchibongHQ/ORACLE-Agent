/** [B4/B5 2026-08-28] Corners + cards are now consumed by the engine:
 *  computeDqs rewards their presence, and the analysis flags a data-backed
 *  corner/card signal when mean data exists. These tests lock that no future
 *  edit silently drops corner/card data from the scoring. */
import { describe, expect, it } from "vitest";
import { computeDqs, type OracleEngineFixture } from "../src/index.js";

function baseFixture(): OracleEngineFixture {
  return {
    home: "Team A",
    away: "Team B",
    league: "League",
    kickoffUtc: new Date().toISOString(),
    odds: { "1x2": { home: 2.0, draw: 3.4, away: 3.6 } },
    nHome: 14,
    nAway: 14,
    stats: {},
  };
}

describe("computeDqs — corner/card consumption (B4/B5)", () => {
  it("a fixture WITHOUT corner/card data gets no bonus", () => {
    const dqs = computeDqs(baseFixture());
    // odds 1x2 = 15 pts only, no small-sample penalty (n >= 6)
    expect(dqs).toBe(15);
  });

  it("a fixture WITH corner+card means scores higher than one without", () => {
    const rich = baseFixture();
    rich.stats = {
      goals: {
        home: { avg_scored: 1.6, avg_conceded: 1.1 },
        away: { avg_scored: 1.2, avg_conceded: 1.4 },
      },
      corners: {
        home: { for: 6.2, against: 3.5 },
        away: { for: 4.1, against: 5.4 },
      },
      cards: {
        home: { yellowAvg: 2.2, redAvg: 0.1 },
        away: { yellowAvg: 2.6, redAvg: 0.0 },
      },
    };
    const poor = baseFixture();
    poor.stats = {
      goals: {
        home: { avg_scored: 1.6, avg_conceded: 1.1 },
        away: { avg_scored: 1.2, avg_conceded: 1.4 },
      },
    };
    const dqsRich = computeDqs(rich);
    const dqsPoor = computeDqs(poor);
    // odds 15 + goals 30 = 45 base; corners (+4) and cards (+3) must show up
    expect(dqsRich).toBeGreaterThan(dqsPoor);
    expect(dqsRich - dqsPoor).toBe(7);
    expect(dqsPoor).toBe(45);
  });

  it("corner-only or card-only data still increments DQS", () => {
    const cornerOnly = baseFixture();
    cornerOnly.stats = {
      corners: {
        home: { for: 6.0, against: 3.0 },
        away: { for: 4.0, against: 5.0 },
      },
    };
    expect(computeDqs(cornerOnly)).toBe(19); // 15 (odds) + 4 (corners)
  });
});
