/** [2026-09-13 E3-wiring — v3 F-7] Family-ladder WIRING tests.
 *
 *  E3 (commit 21a3339) landed the pure familyLadder module; this slice wires
 *  it into the engine: the NEW v3 Supp rule counter + HT-INEL marker
 *  (deriveDataConsumption), the ORACLE_V3_TALLY tri-state, selectLumpedSlate
 *  shadow-never-mutates / live-re-seats, and the full-engine trail emission
 *  into fixtureReports.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  deriveDataConsumption,
  parseV3TallyMode,
  runOracleBetMarketEngine,
  selectLumpedSlate,
  type MarketType,
  type OracleBetCandidate,
  type OracleEngineFixture,
} from "../src/index.js";

function mkSignals(rawScraped: Record<string, unknown>): OracleEngineFixture {
  return {
    home: "Home",
    away: "Away",
    league: "Premier League",
    kickoffUtc: "2026-09-13T20:00:00Z",
    rawScraped,
  } as OracleEngineFixture;
}

let seq = 0;
function mk(overrides: Partial<OracleBetCandidate> = {}): OracleBetCandidate {
  seq += 1;
  return {
    home: "Ladder FC",
    away: "Trail United",
    league: "Premier League",
    kickoffUtc: "2026-09-13T20:00:00Z",
    market: "Over 2.5 Goals",
    marketType: "over25" as MarketType,
    bookOdds: 1.9,
    modelProb: 0.6,
    bookProb: 0.52,
    fairOdds: 1.92,
    ev: 0.08,
    edge: 0.08,
    flagCount: 3,
    flags: ["x"],
    gateReasons: [],
    gatePass: true,
    dqs: 80,
    consensus: 5,
    overallScore: 70,
    classification: "Recommended",
    tier: "B",
    occamPenalty: 0,
    regime: "balanced",
    rationale: "synthetic",
    source: "holistic",
    gem: false,
    ...overrides,
  } as OracleBetCandidate;
}

/** All-four-rules suppression rawScraped (every value an A-10-clean rate). */
const suppAllFour = {
  stats: {
    overunder: {
      home: { over_2_5: 0.4, over_3_5: 0.3 },
      away: { over_2_5: 0.42, over_3_5: 0.32 },
    },
    scoringConceding: {
      home: {
        btts_rate: 0.3,
        failed_to_score_rate: 0.55,
        clean_sheet_rate: 0.4,
        scoring_1h_rate: 0.25,
      },
      away: {
        btts_rate: 0.25,
        failed_to_score_rate: 0.5,
        clean_sheet_rate: 0.45,
        scoring_1h_rate: 0.28,
      },
    },
  },
};
// ── 1. suppression counter + HT-INEL marker ─────────────────────────────────
describe("[E3-wiring] deriveDataConsumption — suppressionConfluence + htIneligible", () => {
  it("counts all four v3 Supp rules (any TWO seat the family)", () => {
    const ds = deriveDataConsumption(mkSignals(suppAllFour as Record<string, unknown>));
    expect(ds.suppressionConfluence).toBeDefined();
    expect(ds.suppressionConfluence!.count).toBe(4);
    expect(ds.suppressionConfluence!.detail).toContain("both O2.5 ≤.45");
    expect(ds.suppressionConfluence!.detail).toContain("both O3.5 ≤.35");
    expect(ds.suppressionConfluence!.detail.some((d) => d.startsWith("FTS 1.05 ≥1.0"))).toBe(true);
    expect(ds.suppressionConfluence!.detail).toContain("both 1H ≤.3");
    expect(ds.htIneligible).toBeUndefined(); // clean scoring rows ⇒ NOT ineligible
  });

  it("asymmetric O-rates count nothing (both-sides gate, fail-open)", () => {
    const ds = deriveDataConsumption(
      mkSignals({
        stats: {
          // home low, away 0.5 > 0.45 → rule 1 dead; no O3.5; FTS sum 0.6; 1H 0.4
          overunder: { home: { over_2_5: 0.4 }, away: { over_2_5: 0.5 } },
          scoringConceding: {
            home: { failed_to_score_rate: 0.3, scoring_1h_rate: 0.4 },
            away: { failed_to_score_rate: 0.3, scoring_1h_rate: 0.4 },
          },
        },
      } as Record<string, unknown>)
    );
    expect(ds.suppressionConfluence).toBeUndefined();
  });

  it("empty stats blobs never fabricate a rule (regression pin)", () => {
    const ds = deriveDataConsumption(mkSignals({ stats: {} }));
    expect(ds.suppressionConfluence).toBeUndefined();
    expect(ds.htIneligible).toBeUndefined();
  });

  it("HT rates em-dash mark the fixture HT-INELIGIBLE (present-but-invalid ≠ absent)", () => {
    const ds = deriveDataConsumption(
      mkSignals({
        stats: {
          scoringConceding: {
            home: { btts_rate: 0.4, scoring_1h_rate: 0.35 },
            away: { btts_rate: 0.35, scoring_1h_rate: "—" },
          },
        },
      } as Record<string, unknown>)
    );
    expect(ds.htIneligible).toBe(true);
    expect(ds.scoringConceding?.away?.fh).toBeNull(); // E1 normaliser semantics
    expect(ds.scoringConceding?.home?.fh).toBeCloseTo(0.35, 6);
  });
});

// ── 2. tri-state flag ────────────────────────────────────────────────────────
describe("[E3-wiring] parseV3TallyMode — ORACLE_V3_TALLY truth table", () => {
  it("unset/empty/shadow ⇒ shadow (safe default); live/off pass through", () => {
    expect(parseV3TallyMode(undefined)).toBe("shadow");
    expect(parseV3TallyMode("")).toBe("shadow");
    expect(parseV3TallyMode("shadow")).toBe("shadow");
    expect(parseV3TallyMode("live")).toBe("live");
    expect(parseV3TallyMode(" LIVE ")).toBe("live");
    expect(parseV3TallyMode("off")).toBe("off");
    expect(parseV3TallyMode("lives")).toBe("shadow"); // a typo can NEVER go live
    expect(parseV3TallyMode("true")).toBe("shadow");
  });
});
// ── 3+4. selectLumpedSlate — shadow never mutates; live re-seats ────────────
describe("[E3-wiring] selectLumpedSlate — ladder seat arbitration", () => {
  const savedTally = process.env.ORACLE_V3_TALLY;
  let logs: string[] = [];
  let spy: ReturnType<typeof vi.spyOn> | undefined;

  beforeEach(() => {
    delete process.env.ORACLE_V3_TALLY;
    logs = [];
    spy = vi.spyOn(process.stdout, "write").mockImplementation((chunk: unknown) => {
      logs.push(String(chunk));
      return true;
    });
  });
  afterEach(() => {
    spy?.mockRestore();
    if (savedTally === undefined) delete process.env.ORACLE_V3_TALLY;
    else process.env.ORACLE_V3_TALLY = savedTally;
  });

  const cornerVerdict = {
    family: "CORNERS",
    descentTrail: "G0↓S0↓H0↓C3+priced→corners",
    stakeTier: "min",
  };

  it("shadow (default): a ladder disagreement logs and NEVER mutates the row", () => {
    const deduped = [
      mk({ marketType: "over25", consensus: 9, modelProb: 0.68, familyLadder: cornerVerdict }),
      mk({
        marketType: "corners_over95" as MarketType,
        consensus: 5,
        modelProb: 0.55,
        familyLadder: cornerVerdict,
      }),
    ];
    const { selected, selectedFixtures } = selectLumpedSlate(deduped, 50);
    expect(selected.length).toBe(1);
    expect(selected[0]!.marketType).toBe("over25"); // engine seat ships unchanged
    expect(selectedFixtures.size).toBe(1);
    const shadowLine = logs.find((l) => l.includes("SHADOW seat-vs-EV"));
    expect(shadowLine).toBeDefined();
    expect(shadowLine).toContain("engine=GOALS");
    expect(shadowLine).toContain("ladder=CORNERS");
  });

  it("live: the ladder re-seats the row to the family's best candidate", () => {
    process.env.ORACLE_V3_TALLY = "live";
    const deduped = [
      // over25 wins the ordinary sort (higher modelProb ⇒ log-odds data
      // support) — only the ladder re-seat can hand the seat to CORNERS.
      mk({ marketType: "over25", consensus: 9, modelProb: 0.68, familyLadder: cornerVerdict }),
      mk({
        marketType: "corners_over95" as MarketType,
        consensus: 5,
        modelProb: 0.55, // above the 0.35 slate floor
        familyLadder: cornerVerdict,
      }),
    ];
    const { selected, selectedFixtures } = selectLumpedSlate(deduped, 50);
    expect(selected.length).toBe(1);
    // tally supremacy: evidence wins the SEAT, EV the rank within it
    expect(selected[0]!.marketType).toBe("corners_over95");
    expect(selectedFixtures.size).toBe(1);
    expect(logs.some((l) => l.includes("LIVE re-seat") && l.includes("GOALS→CORNERS"))).toBe(true);
  });

  it("live: ladder PASS drops the fixture — never a below-bar pick", () => {
    process.env.ORACLE_V3_TALLY = "live";
    const passVerdict = {
      family: "PASS",
      descentTrail: "G0↓S0↓H-INEL↓C3!priced→pass",
      stakeTier: "min",
    };
    const deduped = [
      mk({ marketType: "over25", consensus: 9, familyLadder: passVerdict }),
      mk({ home: "Other", away: "Side", marketType: "btts_yes", consensus: 5 }), // no ladder ⇒ keep
    ];
    const { selected, selectedFixtures } = selectLumpedSlate(deduped, 50);
    expect(selected.length).toBe(1);
    expect(selected[0]!.marketType).toBe("btts_yes");
    expect(selectedFixtures.size).toBe(1);
    expect(
      logs.some((l) => l.includes("→PASS (dropped") && l.includes("never a below-bar pick"))
    ).toBe(true);
  });

  it("candidates without a ladder verdict are skipped (fail-open, legacy inputs)", () => {
    const deduped = [mk({ marketType: "over25", consensus: 9 })];
    const { selected } = selectLumpedSlate(deduped, 50);
    expect(selected.length).toBe(1);
    expect(selected[0]!.marketType).toBe("over25");
    expect(logs.some((l) => l.includes("familyLadder"))).toBe(false);
  });
});
// ── 5. full engine — the verdict + trail ride into fixtureReports ───────────
describe("[E3-wiring] runOracleBetMarketEngine — trail emission", () => {
  const savedTally = process.env.ORACLE_V3_TALLY;
  afterEach(() => {
    if (savedTally === undefined) delete process.env.ORACLE_V3_TALLY;
    else process.env.ORACLE_V3_TALLY = savedTally;
  });

  it("emits the ladder verdict + descent trail per fixture (S4+priced on a suppressed synth)", () => {
    delete process.env.ORACLE_V3_TALLY; // shadow default — wiring inert, trail renders
    const mkMarket = (
      desc: string,
      specifier: string | null,
      outcomes: Array<[string, number]>
    ) => ({
      id: desc,
      name: desc,
      desc,
      specifier,
      outcomes: outcomes.map(([d, o]) => ({ id: d, desc: d, odds: String(o) })),
    });
    const fx = {
      eventId: "ladder-synth-1",
      home: "Alpha FC",
      away: "Beta United",
      league: "Premier League",
      kickoffUtc: "2026-09-13T19:00:00Z",
      // F5 stats-sufficiency: real scoring inputs so the fixture is ANALYZED
      // (low-scoring profile, consistent with the suppression rawScraped).
      stats: {
        goals: {
          home: { avg_scored: 1.2, avg_conceded: 0.8 },
          away: { avg_scored: 0.9, avg_conceded: 1.1 },
        },
      },
      odds: {
        allMarkets: [
          mkMarket("1X2", null, [
            ["Home", 2.4],
            ["Draw", 3.4],
            ["Away", 2.9],
          ]),
          // Over priced high enough to clear the +EV bar on a ~2.2-total
          // environment (a shipped candidate exists to carry the stamps).
          mkMarket("Over/Under", "total=2.5", [
            ["Over 2.5", 2.9],
            ["Under 2.5", 1.35],
          ]),
          // the priced ±1.0 pivot leg — unlocks the SUPPRESSION seat
          mkMarket("Asian Handicap -1", "hcp=-1", [
            ["Home (-1.0)", 3.1],
            ["Away (+1.0)", 1.38],
          ]),
        ],
      },
      rawScraped: suppAllFour,
    } as unknown as OracleEngineFixture;

    // nowUtc BEFORE kickoff (the tradability buffer skips near-KO fixtures)
    const slate = runOracleBetMarketEngine([fx], {
      outputSize: 50,
      nowUtc: new Date("2026-09-13T18:00:00Z"),
    });
    const report = slate.fixtureReports[0];
    expect(report).toBeDefined();
    expect(report!.familyLadder).toBeDefined();
    expect(report!.familyLadder!.family).toBe("SUPPRESSION");
    expect(report!.familyLadder!.descentTrail).toContain("S4+priced→suppression");
    expect(report!.familyLadder!.stakeTier).toBe("full");
    // every candidate of the fixture carries the slim verdict (the re-seat input)
    for (const c of slate.candidates) {
      expect(c.familyLadder).toBeDefined();
      expect(c.familyLadder!.family).toBe("SUPPRESSION");
      expect(c.suppressionConfluence?.count).toBe(4);
    }
  });
});
