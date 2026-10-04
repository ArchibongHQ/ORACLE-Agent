import { describe, expect, it } from "vitest";
import { buildGovernance } from "../src/governance.js";

const ROWS = [
  { home: "Alpha", away: "Beta", market: "Over 2.5 Goals" },
  { home: "Gamma", away: "Delta", market: "Double Chance 1X", occamPenalty: 2 },
];

function baseInput() {
  return {
    sidecarEvents: 478,
    fixturesAnalyzed: 159,
    fixtureReports: [
      { status: "ANALYZED" },
      { status: "ANALYZED" },
      { status: "GATE_VETOED" },
      { status: "INSUFFICIENT_DATA" },
    ],
    mdScreenCensus: {
      fixturesScreened: 116,
      excluded: 22,
      flaggedOnly: 44,
      htInferred: 832,
      allLost: 0,
      fixtures: [
        { key: "ev1", fixture: "Alpha v Beta", excluded: 2, htInferred: 1, allLost: false },
        { key: "ev2", fixture: "Zeta v Eta", excluded: 1, htInferred: 0, allLost: false },
      ],
    },
    boardRows: ROWS,
    harness: {
      mode: "shadow",
      verdict: "PASS",
      v1: { sampled: 5, matched: 5, skipped: 0 },
      vPi: { status: "PASS", matched: 89, mismatched: 0, skipped: 0 },
      vDiv: { status: "PASS", groupsChecked: 69 },
      vNull: { status: "PASS", tailGuardedOnBoard: 0 },
      v3: "PENDING",
      quarantine: [],
      quarantineEnforced: false,
    },
    priceIntegrityCensus: { mode: "on", candidateLegsChecked: 89, matched: 89, mismatched: 0 },
    candidateCensus: { enumerated: 3155, pricedEligible: 89, viableDeduped: 84, shipped: 28 },
    webGateStatus: "OK",
    nullMapCensus: { noGoalsSourceCount: 43, missingByField: { playerAvailability: 42 } },
    playerPropsAbsent: true,
    tailGuardedRows: 0,
  };
}

describe("governance — EP2-11", () => {
  it("coverage is computed, never typed (vetoed rows are explained, not skipped)", () => {
    const g = buildGovernance(baseInput());
    expect(g.coverage.sidecar).toBe(478);
    expect(g.coverage.reported).toBe(4);
    expect(g.coverage.analyzed).toBe(159);
    expect(g.coverage.byStatus).toEqual({ ANALYZED: 2, GATE_VETOED: 1, INSUFFICIENT_DATA: 1 });
    // 478 sidecar payloads but only 4 reports in this fixture ⇒ 474 skipped.
    expect(g.coverage.skipped).toBe(474);
    // Full coverage ⇒ zero skipped.
    const full = buildGovernance({
      ...baseInput(),
      sidecarEvents: 4,
      fixturesAnalyzed: 2,
    });
    expect(full.coverage.skipped).toBe(0);
  });

  it("rank-effect lists the boarded row on the touched fixture, not the untouched one", () => {
    const g = buildGovernance(baseInput());
    expect(g.outlierRankEffect.affectedBoardedRows).toEqual([
      { fixture: "Alpha v Beta", market: "Over 2.5 Goals", excluded: 2, htInferred: 1 },
    ]);
  });

  it("states unavailability lines instead of synthesising", () => {
    const g = buildGovernance({
      ...baseInput(),
      webGateStatus: "BLOCKED",
      deviationRiskCount: 3,
      consensusZeroed: 12,
      tailGuardedRows: 2,
    });
    // [2026-10-03 STE] These four assertions pinned the old free-text strings.
    // The lines are now ASD-STE100 controlled English, so the tests assert the
    // new wording. The substance each line carries is unchanged: the external
    // data did not arrive, some matches have no source for goal data, player
    // market data is absent, and some rows are shown for display only.
    expect(g.unavailability.some((l) => l.includes("The external data did not arrive"))).toBe(true);
    expect(
      g.unavailability.some((l) => l.includes("43 fixtures have no source for granular goal data"))
    ).toBe(true);
    expect(
      g.unavailability.some((l) => l.includes("Data for player markets is not available"))
    ).toBe(true);
    expect(
      g.unavailability.some((l) => l.includes("The report shows 2 rows for display only"))
    ).toBe(true);
  });

  it("clean run states no unavailability and quotes harness + funnel", () => {
    const g = buildGovernance({
      ...baseInput(),
      nullMapCensus: { noGoalsSourceCount: 0, missingByField: {} },
      playerPropsAbsent: false,
    });
    expect(g.unavailability).toEqual([]);
    expect(g.harness?.verdict).toBe("PASS");
    expect(g.funnel?.shipped).toBe(28);
    expect(g.quarantine.count).toBe(0);
    expect(g.combosOnBoard).toBe(1);
  });

  it("is deterministic: same inputs ⇒ same census", () => {
    expect(buildGovernance(baseInput())).toEqual(buildGovernance(baseInput()));
  });
});
