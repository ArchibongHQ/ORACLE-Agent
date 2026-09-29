import { describe, expect, it } from "vitest";
import { buildLearningRows, corrBandOf, sliceKeyOf } from "../src/learningLoop.js";
import { slateRowsToAnalysisRecords } from "../src/slateSettlementBridge.js";

function shippedRow() {
  return {
    home: "Arsenal",
    away: "Chelsea",
    league: "Premier League",
    kickoffUtc: "2026-09-20T15:00:00.000Z",
    market: "Over 2.5 Goals",
    marketType: "over25",
    bookOdds: 1.9,
    modelProb: 0.6,
    ev: 0.14,
    edge: 0.07,
    lambda: { lH: 1.6, lA: 1.1, rho: 0.05 },
    tier: "B",
    corroborationCount: 4,
    corroborationReasons: ["venue scoring rates", "real xG data"],
    varianceBand: "med",
    marketFair: 0.53,
  };
}

describe("learningLoop — EP2-12", () => {
  it("corr bands follow the prompt's 2/3/4/5/6+ slices; null ⇒ unknown", () => {
    expect([1, 2].map(corrBandOf)).toEqual(["2", "2"]);
    expect(corrBandOf(3)).toBe("3");
    expect(corrBandOf(5)).toBe("5");
    expect([6, 9].map(corrBandOf)).toEqual(["6+", "6+"]);
    expect(corrBandOf(null)).toBe("unknown");
    expect(corrBandOf(undefined)).toBe("unknown");
  });

  it("slice keys combine tier × band × family", () => {
    expect(sliceKeyOf({ tier: "B", corroborationCount: 4, leagueFamily: "Premier League" })).toBe(
      "B×4×Premier League"
    );
    expect(sliceKeyOf({ tier: null, corroborationCount: null, leagueFamily: "Unknown" })).toBe(
      "?×unknown×Unknown"
    );
  });

  it("shipped rows carry every EP2 field; dropped rows carry what exists, nulls elsewhere", () => {
    const rows = buildLearningRows(
      "2026-09-28",
      [
        {
          home: "Alpha",
          away: "Beta",
          league: "Premier League",
          market: "Over 2.5 Goals",
          marketType: "over25",
          bookOdds: 2.0,
          modelProb: 0.6,
          marketFair: 0.53,
          ev: 0.14,
          edge: 0.07,
          tier: "B",
          corroborationCount: 4,
          corroborationReasons: ["venue scoring rates"],
          varianceBand: "med",
        },
      ],
      [
        {
          fixture: "Gamma v Delta",
          league: "Eliteserien",
          market: "Double Chance 1X",
          policyTier: "C",
          wouldDropReason: "league_family_cap",
        },
      ]
    );
    expect(rows).toHaveLength(2);
    const [s, d] = rows;
    expect(s?.rowKind).toBe("shipped");
    expect(s?.edgePp).toBeCloseTo(7, 8);
    expect(s?.devigProb).toBe(0.53);
    expect(s?.closingOdds).toBeNull();
    expect(s?.wouldDropReason).toBeNull();
    expect(d?.rowKind).toBe("dropped");
    expect(d?.tier).toBe("C");
    expect(d?.wouldDropReason).toBe("league_family_cap");
    expect(d?.oddsAtPublish).toBeNull();
    expect(d?.corroborationCount).toBeNull();
    expect(d?.closingOdds).toBeNull();
  });

  it("round-trips through JSON byte-stable (the replay-write contract)", () => {
    const rows = buildLearningRows("2026-09-28", [shippedRow()], []);
    const back = JSON.parse(JSON.stringify(rows));
    expect(back).toEqual(rows);
  });

  it("bridge stamps ep2Learning on EP2 rows; pre-EP2 rows omit the block", () => {
    const withEp2 = slateRowsToAnalysisRecords([shippedRow()], "2026-09-28");
    expect(withEp2.records).toHaveLength(1);
    expect(withEp2.records[0]?.ep2Learning).toMatchObject({
      rowKind: "shipped",
      tier: "B",
      corroborationCount: 4,
      corroborationReasons: ["venue scoring rates", "real xG data"],
      varianceBand: "med",
      devigProb: 0.53,
      oddsAtPublish: 1.9,
      leagueFamily: "Premier League",
      closingOdds: null,
    });
    expect(withEp2.records[0]?.ep2Learning?.edgePp).toBeCloseTo(7, 8);
    const {
      tier,
      corroborationCount,
      corroborationReasons,
      varianceBand,
      marketFair,
      edge,
      ...legacy
    } = shippedRow();
    void tier;
    void corroborationCount;
    void corroborationReasons;
    void varianceBand;
    void marketFair;
    void edge;
    const withoutEp2 = slateRowsToAnalysisRecords([legacy], "2026-09-28");
    expect(withoutEp2.records).toHaveLength(1);
    expect(withoutEp2.records[0]?.ep2Learning).toBeUndefined();
    expect(withoutEp2.records[0]?.schemaVersion).toBe(1);
  });

  it("is deterministic: same inputs ⇒ same rows", () => {
    const a = buildLearningRows("2026-09-28", [shippedRow()], []);
    const b = buildLearningRows("2026-09-28", [shippedRow()], []);
    expect(a).toEqual(b);
  });
});
