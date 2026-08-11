/** Unit tests for packages/runtime/src/betCandidates.ts — consensus ranking math,
 *  de-vig, EV filter, DQS, summarizeTopPicks. Pure math: no engine runs, no network. */
import { describe, expect, it } from "vitest";
import { rankBetCandidates, summarizeTopPicks } from "../src/betCandidates.js";

function gf(flags: string[], flagCount?: number) {
  return {
    flags: flags.map((f) => ({ label: f, side: "home" as const })),
    flagCount: flagCount ?? flags.length,
  };
}

function panel(overPct = 60, bttsPct = 55, ou25OverPct = 58) {
  return {
    result1x2: [{ modelPct: overPct }, { modelPct: 35 }, { modelPct: 100 - overPct - 35 }],
    btts: [{ modelPct: bttsPct }],
    goalsOU: [{ line: 2.5, overPct: ou25OverPct }],
  };
}

function ev(overrides: Record<string, unknown> = {}) {
  return {
    eventId: "evt-1",
    home: "Arsenal",
    away: "Chelsea",
    league: "Premier League",
    kickoff_utc: "2026-08-03T20:00:00Z",
    detail: {
      eventId: "evt-1",
      odds: {
        "1x2": { home: 1.85, draw: 3.6, away: 4.2 },
        btts: { yes: 1.75, no: 2.05 },
        ou25: { over: 1.8, under: 2.0 },
        allMarkets: Array(120).fill({ id: "1", outcomes: [] }),
      },
      stats: {
        form: { home: { last5: [1, 1, 1, 0, 1] }, away: { last5: [1, 0, 0, 1, 0] } },
        overunder: { home: { over25_pct: 0.7 }, away: { over25_pct: 0.6 } },
        scoringConceding: {
          home: { matches: 5, scored_avg: 2.0, conceded_avg: 0.6, btts_rate: 0.6 },
          away: { matches: 5, scored_avg: 0.8, conceded_avg: 2.2, btts_rate: 0.4 },
        },
        h2h: { total: 3 },
        congestion: { home: { matches: 2 }, away: { matches: 3 } },
        disciplinary: { home: { yellow_per_match: 2.1 }, away: { yellow_per_match: 2.5 } },
        squadAverages: { home: {}, away: {} },
      },
    },
    ...overrides,
  } as any;
}

describe("rankBetCandidates", () => {
  it("returns [] when any required input is missing (odds/gf/panel)", () => {
    const events = [ev()];
    const gfMap = new Map([["evt-1", gf([])]]);
    const panelMap = new Map([["evt-1", null]]);
    expect(rankBetCandidates(events, gfMap, panelMap)).toEqual([]);
  });

  it("allows a side-specific market (Home Win) with 1 green flag, per SKILL spec", () => {
    // SKILL spec: a side-specific market (Home/Away outcome) needs only ≥1
    // corroborating flag, while non-side markets need ≥2. Home Win is
    // side-specific, so 1 flag is sufficient.
    const events = [ev()];
    const gfMap = new Map([["evt-1", gf(["Goal Machine"], 1)]]);
    const panelMap = new Map([["evt-1", panel()]]);
    const out = rankBetCandidates(events, gfMap, panelMap);
    const home = out.find((c) => c.market === "Home Win");
    expect(home).toBeDefined();
    expect(home!.flagCount).toBe(1);
  });

  it("skips a non-side market (BTTS Yes) with fewer than 2 green flags", () => {
    // Non-side markets (BTTS, Over/Under) still need ≥2 flags per the spec.
    const events = [ev()];
    const gfMap = new Map([["evt-1", gf(["Goal Machine"], 1)]]);
    const panelMap = new Map([["evt-1", panel()]]);
    const out = rankBetCandidates(events, gfMap, panelMap);
    expect(out.find((c) => c.market === "BTTS Yes")).toBeUndefined();
  });

  it("produces a Home Win candidate with correct consensus when model > market + flags", () => {
    const events = [ev()];
    const gfMap = new Map([["evt-1", gf(["Goal Machine", "Heavy Superior"], 2)]]);
    // model 60% vs market ~52% → ~8pp raw edge (under the 12pp implausible cap)
    const panelMap = new Map([["evt-1", panel(60)]]);
    const out = rankBetCandidates(events, gfMap, panelMap);
    expect(out.length).toBeGreaterThanOrEqual(1);
    const home = out.find((c) => c.market === "Home Win");
    expect(home).toBeDefined();
    expect(home!.bookOdds).toBeCloseTo(1.85, 2);
    expect(home!.ev).toBeGreaterThan(0);
    expect(home!.flags).toEqual(["Goal Machine", "Heavy Superior"]);
    // consensus = flagCount + dqs/100*3 + min(1, ev*3) = 2 + ~2.61 + min(1, 0.7225*3)
    expect(home!.consensus).toBeGreaterThan(4.5);
  });

  it("ranks by consensus descending", () => {
    const cheap = ev({ home: "A", away: "B", eventId: "cheap" });
    const rich = ev({ home: "C", away: "D", eventId: "rich" });
    const gfMap = new Map([
      ["cheap", gf(["Goal Machine"], 1)], // filtered out (<2)
      ["rich", gf(["Goal Machine", "BTTS Banker"], 2)],
    ]);
    const panelMap = new Map([
      ["cheap", panel(50)],
      ["rich", panel(80)],
    ]);
    const out = rankBetCandidates([cheap, rich], gfMap, panelMap);
    // only "rich" qualifies; consensus must be > 0
    expect(out.length).toBeGreaterThanOrEqual(1);
    for (let i = 1; i < out.length; i++) {
      expect(out[i - 1].consensus).toBeGreaterThanOrEqual(out[i].consensus);
    }
  });

  it("produces BTTS Yes and Over 2.5 candidates alongside 1X2", () => {
    const events = [ev()];
    const gfMap = new Map([["evt-1", gf(["Goal Machine", "Heavy Superior", "BTTS Banker"], 3)]]);
    const panelMap = new Map([["evt-1", panel(60, 62, 65)]]);
    const out = rankBetCandidates(events, gfMap, panelMap);
    const markets = out.map((c) => c.market);
    expect(markets).toContain("Home Win");
    expect(markets).toContain("BTTS Yes");
    expect(markets).toContain("Over 2.5");
  });

  it("skips candidates with EV <= 0 (1X2) or <= 0.02 (BTTS/O2.5)", () => {
    const events = [ev()];
    // modelPct 50% on home @ 1.85 => ev = 0.925 - 1 = -0.075 => filtered
    const gfMap = new Map([["evt-1", gf(["Goal Machine", "Heavy Superior"], 2)]]);
    const panelMap = new Map([["evt-1", panel(50)]]);
    const out = rankBetCandidates(events, gfMap, panelMap);
    expect(out.filter((c) => c.market === "Home Win").length).toBe(0);
  });
});

describe("summarizeTopPicks", () => {
  it("returns empty string for empty input", () => {
    expect(summarizeTopPicks([])).toBe("");
  });

  it("groups by first flag kind and caps at 3 entries", () => {
    const candidates = [
      { flags: ["Goal Machine"], market: "Home Win", ev: 0.1, consensus: 5 } as any,
      { flags: ["Goal Machine"], market: "Away Win", ev: 0.08, consensus: 4.5 } as any,
      { flags: ["Heavy Superior"], market: "Home Win", ev: 0.12, consensus: 6 } as any,
      { flags: ["BTTS Banker"], market: "BTTS Yes", ev: 0.09, consensus: 4 } as any,
    ];
    const s = summarizeTopPicks(candidates);
    expect(s).toContain("Top 4 value picks:");
    expect(s).toContain("2× Goal Machine");
    expect(s).toContain("1× Heavy Superior");
    expect(s).toContain("1× BTTS Banker");
  });

  it("falls back to market when flags array is empty", () => {
    const candidates = [{ flags: [], market: "Home Win", ev: 0.1, consensus: 5 } as any];
    const s = summarizeTopPicks(candidates);
    expect(s).toContain("1× Home Win");
  });

  it("respects the n cap", () => {
    const candidates = Array.from({ length: 50 }, (_, i) => ({
      flags: ["Goal Machine"],
      market: "Home Win",
      ev: 0.1,
      consensus: 10 - i,
    })) as any;
    const s = summarizeTopPicks(candidates, 10);
    expect(s).toContain("Top 10 value picks:");
  });
});
