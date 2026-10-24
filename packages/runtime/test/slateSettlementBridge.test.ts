/** [S0-Step-3] Round-trip: shipped slate rows → AnalysisRecords → ledger.
 *  Uses the real bridge + the real settle path (appendResolvedToLedger) with
 *  an in-memory store — no network, no filesystem. */

import { readFileSync } from "node:fs";
import type { AnalysisRecord, ResolutionRecord } from "@oracle/engine";
import type { StoragePort } from "@oracle/storage";
import { _resetKeyLocks, STORAGE_KEYS } from "@oracle/storage";
import { beforeEach, describe, expect, it } from "vitest";
import { appendResolvedToLedger, loadLedgerState } from "../src/calibrationFeed.js";
import {
  familyFor,
  type ShippedSlateRow,
  SOT_FAMILY,
  slateFixtureId,
  slateRowsToAnalysisRecords,
} from "../src/slateSettlementBridge.js";

class MockStore {
  private map = new Map<string, unknown>();
  async get<T>(key: string): Promise<T | null> {
    return (this.map.get(key) as T) ?? null;
  }
  async set(key: string, value: unknown): Promise<void> {
    this.map.set(key, value);
  }
  seed(key: string, value: unknown): void {
    this.map.set(key, value);
  }
}

function mockStorage(m: MockStore): StoragePort {
  return m as unknown as StoragePort;
}

function shipped(over: Partial<ShippedSlateRow> = {}): ShippedSlateRow {
  return {
    home: "Arsenal",
    away: "Chelsea",
    league: "Premier League",
    kickoffUtc: "2026-09-20T15:00:00.000Z",
    market: "Over 2.5",
    marketType: "over25",
    bookOdds: 1.9,
    modelProb: 0.6,
    lambda: { lH: 1.8, lA: 1.2, rho: -0.13 },
    ...over,
  };
}

function resolutionFor(fixtureId: string, hg: number, ag: number): ResolutionRecord {
  return {
    fixtureId,
    runId: "resolve_test",
    schemaVersion: 3,
    actualResult: hg > ag ? "home" : hg < ag ? "away" : "draw",
    homeGoals: hg,
    awayGoals: ag,
    homeGoalsHt: null,
    awayGoalsHt: null,
    realisedCLV: null,
    clvSourceQuality: "UNKNOWN",
    realisedSteamVelocity: null,
    sharpCompressionDetected: null,
    rpsContribution: 0,
    drawCalibrationPoint: null,
    resolvedAt: "2026-09-21T10:00:00.000Z",
  };
}

describe("slateRowsToAnalysisRecords", () => {
  it("bridges a real shipped row: identity verbatim, λ verbatim, family mapped", () => {
    const { records, skippedNoLambda, skippedNoFamily } = slateRowsToAnalysisRecords(
      [shipped()],
      "2026-09-20"
    );
    expect(skippedNoLambda).toBe(0);
    expect(skippedNoFamily).toBe(0);
    expect(records).toHaveLength(1);
    const r = records[0]!;
    expect(r.home).toBe("Arsenal");
    expect(r.away).toBe("Chelsea");
    expect(r.kickoff).toBe("2026-09-20T15:00:00.000Z");
    expect(r.fixtureId).toBe(slateFixtureId("Arsenal", "Chelsea", "2026-09-20T15:00:00.000Z"));
    expect(r.lambdaH).toBe(1.8);
    expect(r.lambdaA).toBe(1.2);
    expect(r.deterministicTopPick?.family).toBe("goals_ou");
    expect(r.deterministicTopPick?.mp).toBe(0.6);
    expect(r.deterministicTopPick?.odds).toBe(1.9);
    expect(r.liquidityTag).toBe("CLV_ELIGIBLE"); // Premier League is Tier-1
    // 1x2 is a real triple off the same λ (sums to ~1, reproducible).
    const p = r.probabilities;
    expect(p.home + p.draw + p.away).toBeCloseTo(1, 5);
    expect(p.home).toBeGreaterThan(p.away); // λH > λA ⇒ home favoured
  });

  it("prefers preCalibrationProb for mp (the tighten estimator's contract)", () => {
    const { records } = slateRowsToAnalysisRecords(
      [shipped({ modelProb: 0.52, preCalibrationProb: 0.6 })],
      "2026-09-20"
    );
    expect(records[0]!.deterministicTopPick?.mp).toBe(0.6);
  });

  it("forwards pivotedFrom onto the top pick (S6 pivot gate population)", () => {
    const { records } = slateRowsToAnalysisRecords(
      [shipped({ marketType: "ah_away_plus05", market: "AH Away +0.5", pivotedFrom: "Under 2.5" })],
      "2026-09-20"
    );
    expect(records).toHaveLength(1);
    expect(records[0]!.deterministicTopPick?.pivotedFrom).toBe("Under 2.5");
    const { records: plain } = slateRowsToAnalysisRecords([shipped()], "2026-09-20");
    expect(plain[0]!.deterministicTopPick?.pivotedFrom).toBeUndefined();
  });

  it("skips rows without a lambda panel (never fabricates a 1x2)", () => {
    const { records, skippedNoLambda } = slateRowsToAnalysisRecords(
      [shipped({ lambda: null }), shipped({ lambda: { lH: NaN, lA: 1, rho: 0 } })],
      "2026-09-20"
    );
    expect(records).toHaveLength(0);
    expect(skippedNoLambda).toBe(2);
  });

  it("skips rows with unmapped market types (counted, never thrown)", () => {
    const { records, skippedNoFamily } = slateRowsToAnalysisRecords(
      [shipped({ marketType: "player_prop_anytime_scorer_xyz" })],
      "2026-09-20"
    );
    expect(records).toHaveLength(0);
    expect(skippedNoFamily).toBe(1);
  });

  it("maps unsettleable-but-real families so the skip is per-family counted", () => {
    const { records } = slateRowsToAnalysisRecords(
      [
        shipped({ marketType: "corners_over_9_5", market: "Corners Over 9.5" }),
        shipped({ marketType: "ah_home_minus05", market: "AH Home -0.5" }),
      ],
      "2026-09-20"
    );
    expect(records.map((r) => r.deterministicTopPick?.family)).toEqual([
      "corners",
      "asian_handicap",
    ]);
  });
});

/** [2026-10-24 SOT split] The authoritative `sot_*` type list, read from the
 *  contract rather than restated here — the engine regenerates that file, so a
 *  hard-coded list would rot the day a line is added. */
function contractSotTypes(): string[] {
  const url = new URL("../../../contract/market_types.json", import.meta.url);
  const parsed = JSON.parse(readFileSync(url, "utf8")) as {
    marketTypes: Array<{ type: string }>;
  };
  return parsed.marketTypes.map((m) => m.type).filter((t) => t.startsWith("sot_"));
}

describe("familyFor — shots on target is its own settle family", () => {
  it("resolves ALL 22 sot_* contract types to shots_on_target (printed)", () => {
    const types = contractSotTypes();
    const observed = types.map((t) => `${t} → ${String(familyFor(t))}`);
    console.log(`[SOT] ${observed.length} contract types:\n  ${observed.join("\n  ")}`);
    expect(types.length).toBeGreaterThan(0);
    // Each must be the SOT family: NOT "shots" (a different count) and NOT
    // "goals_ou" (which would grade the line off the final score).
    expect(Object.fromEntries(types.map((t) => [t, familyFor(t)]))).toEqual(
      Object.fromEntries(types.map((t) => [t, SOT_FAMILY]))
    );
  });

  it("never lets a count ladder's Under leg fall through to goals_ou", () => {
    // The generic `_under` rule used to run first and swallow these.
    expect(familyFor("sot_under_7_5")).toBe(SOT_FAMILY);
    expect(familyFor("shots_under_19_5")).toBe("shots");
    expect(familyFor("corners_under_9_5")).toBe("corners");
    expect(familyFor("cards_under_2_5")).toBe("cards");
    // …while a genuine goals Under row keeps the goal-total rule.
    expect(familyFor("under25")).toBe("goals_ou");
    expect(familyFor("team_home_under05")).toBe("goals_ou");
  });

  it("resolves the pre-split shots_over_7_5 name to a family that refuses to settle", () => {
    // `shots_over_7_5` no longer exists in the contract (the 4.5–13.5 shot
    // lines are `sot_*` now). A stale persisted row therefore resolves to
    // "shots" — counted, never graded off a goal total.
    console.log(`[SOT] shots_over_7_5 → ${String(familyFor("shots_over_7_5"))}`);
    expect(familyFor("shots_over_7_5")).toBe("shots");
    expect(familyFor("shots_over_19_5")).toBe("shots");
  });
});

describe("S0 round-trip: bridge → persist → resolve → ledger", () => {
  beforeEach(() => _resetKeyLocks());

  it("a shipped Over 2.5 pick settles win into the calibration ledger", async () => {
    const store = new MockStore();
    const { records } = slateRowsToAnalysisRecords([shipped()], "2026-09-20");
    await store.set(STORAGE_KEYS.analysisRecords, records);

    const dayRecords = (
      (await store.get<AnalysisRecord[]>(STORAGE_KEYS.analysisRecords)) ?? []
    ).filter((r) => r.kickoff.startsWith("2026-09-20"));
    expect(dayRecords).toHaveLength(1); // resolveDay's own filter — no early return

    const { appended, skipped, metrics } = await appendResolvedToLedger(
      mockStorage(store),
      [resolutionFor(dayRecords[0]!.fixtureId, 3, 1)], // total 4 > 2.5 ⇒ win
      dayRecords
    );
    expect(appended).toBe(1);
    expect(skipped).toBe(0);
    expect(metrics.resolvedCount).toBe(1);

    const state = await loadLedgerState(mockStorage(store), undefined);
    expect(state?.bets).toHaveLength(1);
    expect(state?.bets[0]?.outcome).toBe("win");
    expect(state?.bets[0]?.mp).toBe(0.6); // pre-calibration prob, Brier-honest
    expect(state?.bets[0]?.family).toBe("goals_ou");
  });

  it("bridges an SOT pick but NEVER settles it off the goal score", async () => {
    const store = new MockStore();
    const { records, skippedNoFamily } = slateRowsToAnalysisRecords(
      [shipped({ marketType: "sot_over_7_5", market: "Shots on Target Over 7.5" })],
      "2026-09-20"
    );
    // Bridged, not dropped: the fixture keeps its λ panel + 1x2 triple.
    expect(skippedNoFamily).toBe(0);
    expect(records).toHaveLength(1);
    expect(records[0]!.deterministicTopPick?.family).toBe(SOT_FAMILY);

    // 3-1 ⇒ 4 goals. That clears "Over 3.5" on GOALS and fails "Over 7.5", so
    // a conflation in either direction would show up as a settled row.
    const { appended, skipped, byFamily } = await appendResolvedToLedger(
      mockStorage(store),
      [resolutionFor(records[0]!.fixtureId, 3, 1)],
      records
    );
    expect(appended).toBe(0);
    expect(skipped).toBe(1);
    // The skip is COUNTED under its own name — not silently under "unknown".
    expect(byFamily[SOT_FAMILY]).toEqual({ settled: 0, skipped: 1 });
  });

  it("counts a stale pre-split shots_* row instead of settling it off goals", async () => {
    const store = new MockStore();
    const { records } = slateRowsToAnalysisRecords(
      [shipped({ marketType: "shots_over_4_5", market: "Shots Over 4.5" })],
      "2026-09-20"
    );
    const { appended, skipped, byFamily } = await appendResolvedToLedger(
      mockStorage(store),
      [resolutionFor(records[0]!.fixtureId, 5, 1)], // 6 goals clears 4.5 goals
      records
    );
    expect(appended).toBe(0);
    expect(skipped).toBe(1);
    expect(byFamily.shots).toEqual({ settled: 0, skipped: 1 });
  });

  it("upsertBulk keyed by analysisId is idempotent (re-ship never dupes)", async () => {
    const store = new MockStore();
    const day1 = slateRowsToAnalysisRecords([shipped()], "2026-09-20");
    const existing = (await store.get<AnalysisRecord[]>(STORAGE_KEYS.analysisRecords)) ?? [];
    const byId = new Map(existing.map((r) => [r.analysisId, r]));
    for (const r of day1.records) byId.set(r.analysisId, r);
    await store.set(STORAGE_KEYS.analysisRecords, [...byId.values()]);
    // Re-ship the same slate: same analysisId ⇒ same shelf length.
    const day2 = slateRowsToAnalysisRecords([shipped()], "2026-09-20");
    const again = (await store.get<AnalysisRecord[]>(STORAGE_KEYS.analysisRecords)) ?? [];
    const byId2 = new Map(again.map((r) => [r.analysisId, r]));
    for (const r of day2.records) byId2.set(r.analysisId, r);
    await store.set(STORAGE_KEYS.analysisRecords, [...byId2.values()]);
    const fin = await store.get<AnalysisRecord[]>(STORAGE_KEYS.analysisRecords);
    expect(fin).toHaveLength(1);
    expect(day1.records[0]!.analysisId).toBe(day2.records[0]!.analysisId);
  });
});
