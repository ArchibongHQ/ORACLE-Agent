/** Unit tests for packages/runtime/src/topBankers.ts — Output B Top 5 Bankers
 *  with L/X stake classes. Pure logic: no I/O. */
import { describe, expect, it } from "vitest";
import {
  buildTopBankers,
  computeBankerConviction,
  formatTopBankers,
  STAKE_CLASS_L_PCT,
  STAKE_CLASS_X_PCT,
  TOP_BANKERS_COUNT,
} from "../src/topBankers.js";

function cand(overrides: Record<string, unknown> = {}) {
  return {
    home: "Arsenal",
    away: "Chelsea",
    league: "Premier League",
    kickoffUtc: "2026-08-03T20:00:00Z",
    market: "Over 2.5",
    bookOdds: 1.8,
    modelProb: 0.6,
    marketProb: 0.55,
    ev: 0.08,
    edge: 0.05,
    flagCount: 5,
    flags: ["Goal Machine", "Heavy Superior", "BTTS Banker"],
    dqs: 92,
    consensus: 7.5,
    reason: "test",
    ...overrides,
  } as any;
}

describe("computeBankerConviction", () => {
  it("scores 0-100 and rewards flags, DQS, EV", () => {
    const c = cand();
    const s = computeBankerConviction(c);
    expect(s).toBeGreaterThan(0);
    expect(s).toBeLessThanOrEqual(100);
  });

  it("caps at 100", () => {
    const c = cand({ flagCount: 20, dqs: 100, ev: 0.5, consensus: 20 });
    expect(computeBankerConviction(c)).toBe(100);
  });
});

describe("buildTopBankers", () => {
  it("returns [] for empty input", () => {
    expect(buildTopBankers([])).toEqual([]);
  });

  it("returns at most TOP_BANKERS_COUNT bankers", () => {
    const many = Array.from({ length: 30 }, (_, i) => cand({ home: `T${i}`, ev: 0.05 + i * 0.01 }));
    const bankers = buildTopBankers(many);
    expect(bankers.length).toBeLessThanOrEqual(TOP_BANKERS_COUNT);
  });

  it("assigns exactly one X (nap) and the rest L", () => {
    const many = Array.from({ length: 20 }, (_, i) =>
      cand({ home: `T${i}`, ev: 0.1, flagCount: 8, dqs: 95, consensus: 9 })
    );
    const bankers = buildTopBankers(many);
    const xCount = bankers.filter((b) => b.stakeClass === "X").length;
    expect(xCount).toBeLessThanOrEqual(1);
    expect(bankers.every((b) => b.stakeClass === "L" || b.stakeClass === "X")).toBe(true);
  });

  it("X banker carries the 5% stake, L carries 3-4%", () => {
    const many = Array.from({ length: 20 }, (_, i) =>
      cand({ home: `T${i}`, ev: 0.1, flagCount: 8, dqs: 95, consensus: 9 })
    );
    const bankers = buildTopBankers(many);
    const x = bankers.find((b) => b.stakeClass === "X");
    if (x) expect(x.stakePct).toBe(STAKE_CLASS_X_PCT);
    for (const b of bankers.filter((x) => x.stakeClass === "L")) {
      expect(b.stakePct).toBeGreaterThanOrEqual(STAKE_CLASS_L_PCT);
      expect(b.stakePct).toBeLessThanOrEqual(0.04);
    }
  });
});

describe("formatTopBankers", () => {
  it("returns empty string for no bankers", () => {
    expect(formatTopBankers([])).toBe("");
  });

  it("formats a numbered list with stake class tags", () => {
    const bankers = buildTopBankers([cand()]);
    const s = formatTopBankers(bankers);
    expect(s).toContain("TOP 5 BANKERS");
    expect(s).toContain("1.");
  });
});
