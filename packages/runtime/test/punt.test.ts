import type { BatchResult } from "@oracle/engine";
import { describe, expect, it, vi } from "vitest";
import type { RawLeg } from "../../../apps/booking/src/loadCode.js";
import type { PuntLeg } from "../src/punt.js";
import { counterSlip, loadedSlipToJobs, rawLegToMarketSide } from "../src/punt.js";
import type { SportyBetEventDetail } from "../src/selectFixtures.js";
import { loadSportyBetIndex, sidecarKey } from "../src/selectFixtures.js";

vi.mock("../src/selectFixtures.js", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/selectFixtures.js")>();
  return { ...actual, loadSportyBetIndex: vi.fn() };
});

// ── Test fixtures ─────────────────────────────────────────────────────────────

function rawLeg(over: Partial<RawLeg> = {}): RawLeg {
  return {
    home: "Arsenal",
    away: "Chelsea",
    league: "Premier League",
    marketDesc: "1X2",
    outcomeDesc: "Home",
    odds: 2.0,
    ...over,
  };
}

/** Minimal FixtureJob-ish placeholder (counterSlip only checks job !== null). */
const fakeJob = {
  home: "Arsenal",
  away: "Chelsea",
  league: "Premier League",
  kickoff: "",
} as PuntLeg["job"];

/** Build a minimal BatchResult whose only meaningful field is jobs[] (what counterSlip reads). */
function batchWith(
  jobs: {
    home: string;
    away: string;
    pick: "NO_EDGE" | { market: string; side?: string; odds: number; stake?: number };
    confidence: number;
    lowScoring?: boolean;
  }[]
): BatchResult {
  return {
    runId: "t",
    calibrationSnapshotId: "",
    date: "2026-06-07",
    rankingMode: "MAX_EV",
    jobs: jobs.map((j) => ({
      status: "ok",
      home: j.home,
      away: j.away,
      decision: {
        primaryPick: j.pick === "NO_EDGE" ? { market: "1x2", side: "home", odds: 1.5 } : j.pick,
        grade: j.pick === "NO_EDGE" ? "NO_EDGE" : "STRONG",
        confidence: j.confidence,
        rationale: "",
        rejectedAndWhy: [],
      },
      ...(j.lowScoring
        ? {
            result: {
              lowScoreRegime: { regime: "LOW_SCORING" },
              ahPivot: { recommendation: "AH +0.5 home", rationale: "0-0 wins this line" },
            },
          }
        : {}),
    })) as unknown as BatchResult["jobs"],
    completedCount: jobs.length,
    errorCount: 0,
    actionableCount: 0,
    totalRecommendedStakePct: 0,
    cost: { estimatedUsd: 0, ceilingUsd: null, halted: false },
    errors: [],
  };
}

// ── rawLegToMarketSide ────────────────────────────────────────────────────────

describe("rawLegToMarketSide", () => {
  it("maps Over/Under total goals", () => {
    expect(rawLegToMarketSide(rawLeg({ marketDesc: "Total", outcomeDesc: "Over 2.5" }))).toEqual({
      market: "Goals O/U",
      side: "Over 2.5",
    });
  });

  it("maps 1X2 home/draw/away", () => {
    expect(rawLegToMarketSide(rawLeg({ outcomeDesc: "Home" })).side).toBe("Home Win");
    expect(rawLegToMarketSide(rawLeg({ outcomeDesc: "Draw" })).side).toBe("Draw");
    expect(rawLegToMarketSide(rawLeg({ outcomeDesc: "Away" })).side).toBe("Away Win");
  });

  it("maps BTTS yes/no", () => {
    expect(
      rawLegToMarketSide(rawLeg({ marketDesc: "Both Teams to Score", outcomeDesc: "Yes" }))
    ).toEqual({
      market: "BTTS",
      side: "Yes",
    });
  });
});

// ── counterSlip verdicts ──────────────────────────────────────────────────────

describe("counterSlip", () => {
  it("NO_COVERAGE: keeps his pick when the fixture has no job", () => {
    const legs: PuntLeg[] = [{ raw: rawLeg(), job: null }];
    const [leg] = counterSlip(legs, batchWith([]));
    expect(leg?.verdict).toBe("NO_COVERAGE");
    expect(leg?.pick.side).toBe("Home Win");
    expect(leg?.oracleConfidence).toBeNull();
  });

  it("KEPT_LOW_CONVICTION: keeps his pick when ORACLE returns NO_EDGE grade", () => {
    const legs: PuntLeg[] = [{ raw: rawLeg(), job: fakeJob }];
    const batch = batchWith([{ home: "Arsenal", away: "Chelsea", pick: "NO_EDGE", confidence: 0 }]);
    const [leg] = counterSlip(legs, batch);
    expect(leg?.verdict).toBe("KEPT_LOW_CONVICTION");
    expect(leg?.pick.side).toBe("Home Win");
  });

  it("CONFIRMED: keeps his pick when ORACLE agrees on market+side", () => {
    const legs: PuntLeg[] = [
      { raw: rawLeg({ marketDesc: "1X2", outcomeDesc: "Home" }), job: fakeJob },
    ];
    const batch = batchWith([
      {
        home: "Arsenal",
        away: "Chelsea",
        pick: { market: "1X2", side: "Home Win", odds: 2.0 },
        confidence: 0.7,
      },
    ]);
    const [leg] = counterSlip(legs, batch);
    expect(leg?.verdict).toBe("CONFIRMED");
    expect(leg?.oracleConfidence).toBe(0.7);
  });

  it("ADJUSTED: swaps to ORACLE's pick when its confidence clears the threshold", () => {
    // His pick: Home @ 2.0 → implied 0.50. ORACLE: Away Win @ 70% → 0.70-0.50 = 0.20 ≥ 0.05.
    const legs: PuntLeg[] = [{ raw: rawLeg({ outcomeDesc: "Home", odds: 2.0 }), job: fakeJob }];
    const batch = batchWith([
      {
        home: "Arsenal",
        away: "Chelsea",
        pick: { market: "1X2", side: "Away Win", odds: 3.2, stake: 0.04 },
        confidence: 0.7,
      },
    ]);
    const [leg] = counterSlip(legs, batch);
    expect(leg?.verdict).toBe("ADJUSTED");
    expect(leg?.pick.side).toBe("Away Win");
    expect(leg?.pick.odds).toBe(3.2);
  });

  it("KEPT_LOW_CONVICTION: keeps his pick when ORACLE disagrees but below threshold", () => {
    // His pick: Home @ 1.25 → implied 0.80. ORACLE: Away @ 82% → 0.82-0.80 = 0.02 < 0.05.
    const legs: PuntLeg[] = [{ raw: rawLeg({ outcomeDesc: "Home", odds: 1.25 }), job: fakeJob }];
    const batch = batchWith([
      {
        home: "Arsenal",
        away: "Chelsea",
        pick: { market: "1X2", side: "Away Win", odds: 1.22 },
        confidence: 0.82,
      },
    ]);
    const [leg] = counterSlip(legs, batch);
    expect(leg?.verdict).toBe("KEPT_LOW_CONVICTION");
    expect(leg?.pick.side).toBe("Home Win"); // his pick kept
  });

  it("surfaces the AH-pivot safety note whenever the fixture is flagged LOW_SCORING, regardless of verdict (Q4d)", () => {
    const legs: PuntLeg[] = [
      { raw: rawLeg({ marketDesc: "1X2", outcomeDesc: "Home" }), job: fakeJob },
    ];
    const batch = batchWith([
      {
        home: "Arsenal",
        away: "Chelsea",
        pick: { market: "1X2", side: "Home Win", odds: 2.0 },
        confidence: 0.7,
        lowScoring: true,
      },
    ]);
    const [leg] = counterSlip(legs, batch);
    expect(leg?.verdict).toBe("CONFIRMED");
    expect(leg?.ahPivotNote).toContain("Low-scoring regime");
    expect(leg?.ahPivotNote).toContain("AH +0.5 home");
  });

  it("leaves ahPivotNote unset when the fixture is not LOW_SCORING", () => {
    const legs: PuntLeg[] = [
      { raw: rawLeg({ marketDesc: "1X2", outcomeDesc: "Home" }), job: fakeJob },
    ];
    const batch = batchWith([
      {
        home: "Arsenal",
        away: "Chelsea",
        pick: { market: "1X2", side: "Home Win", odds: 2.0 },
        confidence: 0.7,
      },
    ]);
    const [leg] = counterSlip(legs, batch);
    expect(leg?.ahPivotNote).toBeUndefined();
  });
});

// ── loadedSlipToJobs ──────────────────────────────────────────────────────────

describe("loadedSlipToJobs", () => {
  it("returns all job:null when no odds key and nothing in cache", async () => {
    // [2026-09-06 fix] Both legs use FICTIONAL fixtures. The original used the
    // rawLeg() default (Arsenal v Chelsea, PL) — a real fixture that IS in the
    // live scraped sidecar on matchdays, so jobFromSidecar built a real job and
    // the job:null assertion failed on live data. The sibling test below already
    // established the fictional-fixture convention for exactly this reason.
    const slip = {
      code: "X",
      legs: [
        rawLeg({ home: "Fictional FC", away: "Made Up United", league: "Nowhere League" }),
        rawLeg({ home: "Test Town", away: "Mock City", league: "Nowhere League" }),
      ],
      totalOdds: 4,
      loadedAt: "",
    };
    const legs = await loadedSlipToJobs(slip, { oddsApiKey: undefined });
    expect(legs).toHaveLength(2);
    expect(legs.every((l) => l.job === null)).toBe(true);
  });

  it("returns job:null for a fixture not in the odds-api or sidecar", async () => {
    // "Fictional FC vs Made Up United" will never appear in any live sidecar.
    const slip = {
      code: "X",
      legs: [rawLeg({ home: "Fictional FC", away: "Made Up United", league: "Nowhere League" })],
      totalOdds: 2,
      loadedAt: "",
    };
    const legs = await loadedSlipToJobs(slip, { oddsApiKey: undefined });
    expect(legs).toHaveLength(1);
    expect(legs[0]!.job).toBeNull();
  });

  it("wires sidecar stats into a sidecar-built job — rawStatsBlock + override reach the engine, not just bare odds", async () => {
    // Before the Phase-3.4 fix, jobFromSidecar returned only flattened odds — a
    // punt leg's engine job carried none of the scraped stats. Assert the fix:
    // the override, soft-context, and rawStatsBlock the main pipeline already
    // gets via fixtures.ts injectSidecarOdds now also land here.
    const detail: SportyBetEventDetail = {
      eventId: "e_test",
      odds: { "1x2": { home: 1.9, draw: 3.3, away: 4.0 } },
      stats: {
        goals: { home: { avg_scored: 2.0 }, away: { avg_scored: 1.4 } },
        overunder: { home: { over25_pct: 0.6 }, away: { over25_pct: 0.5 } },
      },
      statscoverage: null,
    };
    const key = sidecarKey("Fictional FC", "Made Up United");
    vi.mocked(loadSportyBetIndex).mockResolvedValue({
      date: "2026-06-29",
      byKey: new Map([[key, 10]]),
      detailByKey: new Map([[key, detail]]),
      events: [
        {
          home: "Fictional FC",
          away: "Made Up United",
          marketCount: 10,
          league: "Nowhere League",
          kickoff_utc: "2026-06-29T15:00:00Z",
          detail,
        },
      ],
    });

    const slip = {
      code: "X",
      legs: [rawLeg({ home: "Fictional FC", away: "Made Up United", league: "Nowhere League" })],
      totalOdds: 2,
      loadedAt: "",
    };
    const legs = await loadedSlipToJobs(slip, { oddsApiKey: undefined });
    const job = legs[0]?.job;
    expect(job).not.toBeNull();
    expect(job?.state?.telemetry?.rawStatsBlock).toBe(detail.stats);
    expect(job?.state?.pipeline?.fetched?.sportyBetStats).toBe(detail.stats);
  }, 60_000); // Python-engine round trip: ~16s alone, >30s under full-suite load
});
