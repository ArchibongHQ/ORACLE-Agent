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
  applyPivotValueGuard,
  deriveDataConsumption,
  type MarketType,
  type OracleBetCandidate,
  type OracleEngineFixture,
  type PivotGuardCandidate,
  parseV3TallyMode,
  pivotValueGuard,
  runOracleBetMarketEngine,
  selectLumpedSlate,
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
      // F5 stats-sufficiency + data-backing: real scoring inputs, xG basis
      // and overs evidence so the fixture is ANALYZED with a live candidate
      // (the rawScraped below stays SUPPRESSION-shaped for the ladder).
      stats: {
        goals: {
          home: { avg_scored: 1.8, avg_conceded: 1.2 },
          away: { avg_scored: 1.7, avg_conceded: 1.4 },
        },
        xg: {
          home: { xgf: 1.9, xga: 1.1, xg_confidence: "high" },
          away: { xgf: 1.8, xga: 1.3, xg_confidence: "high" },
        },
        overunder: { home: { over_2_5: 0.62 }, away: { over_2_5: 0.58 } },
        h2h: {
          total: 4,
          matches: [
            { homeGoals: 3, awayGoals: 1 },
            { homeGoals: 2, awayGoals: 2 },
            { homeGoals: 3, awayGoals: 2 },
            { homeGoals: 2, awayGoals: 1 },
          ],
        },
        form: { home: { last5: "WWDWW" }, away: { last5: "DWLLW" } },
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

// ── 6. E4 — v3 D-6/F-8 thin-sample stake discipline ─────────────────────────
describe("[E4-wiring] thinSample stakes — scoringN + 0.25×/0.5×/1× ladder", () => {
  const savedTally = process.env.ORACLE_V3_TALLY;
  afterEach(() => {
    if (savedTally === undefined) delete process.env.ORACLE_V3_TALLY;
    else process.env.ORACLE_V3_TALLY = savedTally;
  });

  it("deriveDataConsumption exposes per-side scoringN (absent row ⇒ null, fail-open)", () => {
    const ds = deriveDataConsumption(
      mkSignals({
        stats: {
          scoringConceding: {
            home: { matches: 2, scored_avg: 4, conceded_avg: 2 },
            away: { matches: 5, btts_rate: 0.3 },
          },
        },
      } as Record<string, unknown>)
    );
    expect(ds.scoringN).toEqual({ home: 2, away: 5 });
    const none = deriveDataConsumption(mkSignals({ stats: {} }));
    expect(none.scoringN).toBeUndefined();
  });

  const mkMkt = (desc: string, spec: string | null, outcomes: Array<[string, number]>) => ({
    id: desc,
    name: desc,
    desc,
    specifier: spec,
    outcomes: outcomes.map(([d, o]) => ({ id: d, desc: d, odds: String(o) })),
  });
  /** Twin fixture identical in λ basis (fx.stats) + odds; ONLY the raw
   *  scoring-row sample depth differs (counts rows normalising to the SAME
   *  2.0/1.0 rates — E1 — so EV is identical across twins). */
  const twin = (tag: string, homeN: number) =>
    ({
      eventId: `thin-${tag}`,
      home: `${tag} FC`,
      away: `${tag} United`,
      league: "Premier League",
      kickoffUtc: "2026-09-13T19:00:00Z",
      stats: {
        goals: {
          // attacking profile — μ≈3.0 so Over 2.5 @2.9 clears the +EV bar
          // (a defensive twin prices Over negative and no candidate exists)
          home: { avg_scored: 1.8, avg_conceded: 1.2 },
          away: { avg_scored: 1.7, avg_conceded: 1.4 },
        },
        // real-xG λ basis + ≥2 corroborations + overs evidence — without
        // these the Over dies to the data-backing / goals-down vetoes
        xg: {
          home: { xgf: 1.9, xga: 1.1, xg_confidence: "high" },
          away: { xgf: 1.8, xga: 1.3, xg_confidence: "high" },
        },
        overunder: { home: { over_2_5: 0.62 }, away: { over_2_5: 0.58 } },
        h2h: {
          total: 4,
          matches: [
            { homeGoals: 3, awayGoals: 1 },
            { homeGoals: 2, awayGoals: 2 },
            { homeGoals: 3, awayGoals: 2 },
            { homeGoals: 2, awayGoals: 1 },
          ],
        },
        form: { home: { last5: "WWDWW" }, away: { last5: "DWLLW" } },
      },
      odds: {
        allMarkets: [
          mkMkt("1X2", null, [
            ["Home", 2.4],
            ["Draw", 3.4],
            ["Away", 2.9],
          ]),
          mkMkt("Over/Under", "total=2.5", [
            ["Over 2.5", 2.9],
            ["Under 2.5", 1.35],
          ]),
          mkMkt("Asian Handicap -1", "hcp=-1", [
            ["Home (-1.0)", 3.1],
            ["Away (+1.0)", 1.38],
          ]),
        ],
      },
      rawScraped: {
        stats: {
          scoringConceding: {
            // counts-shaped: scored 2n > n ⇒ ÷n ⇒ identical rates for every n
            home: { matches: homeN, scored_avg: 2 * homeN, conceded_avg: homeN },
          },
        },
      },
    }) as unknown as OracleEngineFixture;

  const overStake = (fx: OracleEngineFixture) => {
    const slate = runOracleBetMarketEngine([fx], {
      outputSize: 50,
      nowUtc: new Date("2026-09-13T18:00:00Z"),
    });
    const over = slate.candidates.find((c) => c.marketType === "over25");
    return { stake: over?.stakePct ?? 0, thin: over?.thinSample === true };
  };

  it("live: n=1 ⇒ min-stake cap · n=2 ⇒ ×0.5 · n=3 ⇒ full tier; flags ride", () => {
    process.env.ORACLE_V3_TALLY = "live";
    const n3 = overStake(twin("Deep", 3));
    const n2 = overStake(twin("Thin", 2));
    const n1 = overStake(twin("One", 1));
    // identical λ/EV twins — the sample depth is the ONLY stake input
    expect(n3.stake).toBeGreaterThan(0);
    expect(n2.stake).toBeCloseTo(n3.stake / 2, 1);
    expect(n1.stake).toBeLessThanOrEqual(0.25);
    expect(n1.stake).toBeLessThanOrEqual(n2.stake);
    // the thin rows can ship but never at full risk — flag always rides
    expect(n3.thin).toBe(false);
    expect(n2.thin).toBe(true);
    expect(n1.thin).toBe(true);
  });

  it("shadow (default): stakes UNTOUCHED across n=1/n=2/n=3 (B2 gate), flags ride", () => {
    delete process.env.ORACLE_V3_TALLY;
    const n3 = overStake(twin("DeepS", 3));
    const n2 = overStake(twin("ThinS", 2));
    const n1 = overStake(twin("OneS", 1));
    expect(n1.stake).toBe(n3.stake);
    expect(n2.stake).toBe(n3.stake);
    expect(n1.thin).toBe(true);
    expect(n2.thin).toBe(true);
    expect(n3.thin).toBe(false);
  });
});

// ── 7. E5 — v3 H-5 pivot value guard on surfaced AH legs ────────────────────
describe("[E5-wiring] pivotValueGuard — v3 H-5 truth table (verbatim bars)", () => {
  it("+1.0 received: 1.14 fails, 1.30 passes, 1.35 clean", () => {
    expect(pivotValueGuard({ leg: "+1.0", price: 1.14, winOrDrawRate: 0.8 })).toEqual({
      ok: false,
      reason: "H-5 pivot-value-fail: received +1.0 at 1.14 < 1.30",
    });
    expect(pivotValueGuard({ leg: "+1.0", price: 1.3, winOrDrawRate: null }).ok).toBe(true);
    expect(pivotValueGuard({ leg: "+1.0", price: 1.35, winOrDrawRate: 0.5 }).ok).toBe(true);
  });

  it("+1.5 fallback: 1.16 + W-or-D 65% ships; 1.16 + 50% fails; 1.14 fails; unverifiable fails", () => {
    expect(pivotValueGuard({ leg: "+1.5", price: 1.16, winOrDrawRate: 0.65 }).ok).toBe(true);
    expect(pivotValueGuard({ leg: "+1.5", price: 1.16, winOrDrawRate: 0.5 })).toEqual({
      ok: false,
      reason: "H-5 pivot-value-fail: +1.5 fallback W-or-D 50% < 60%",
    });
    expect(pivotValueGuard({ leg: "+1.5", price: 1.14, winOrDrawRate: 0.8 }).reason).toContain(
      "1.14 < 1.15"
    );
    expect(pivotValueGuard({ leg: "+1.5", price: 1.16, winOrDrawRate: null }).reason).toContain(
      "unverifiable"
    );
  });

  it("any other surfaced line is not the v3 pivot form", () => {
    expect(
      pivotValueGuard({ leg: "ah_home_minus05", price: 1.9, winOrDrawRate: 0.9 }).reason
    ).toContain("not a received +1.0/+1.5 pivot leg");
  });
});

describe("[E5-wiring] applyPivotValueGuard — surfaced pivotedFrom legs (candidate level)", () => {
  const savedTally = process.env.ORACLE_V3_TALLY;
  afterEach(() => {
    if (savedTally === undefined) delete process.env.ORACLE_V3_TALLY;
    else process.env.ORACLE_V3_TALLY = savedTally;
  });

  const leg = (marketType: string, bookOdds: number): PivotGuardCandidate => ({
    home: "Guarded FC",
    away: "Pivot United",
    marketType,
    bookOdds,
    pivotedFrom: "Under 2.5 Goals", // the banned board-top Under it replaced
    tier: "B",
    gateReasons: [],
  });

  it("board-top Under + surfaced AH +1.0 at 1.14 ⇒ flagged + live tier demoted; 1.35 ⇒ clean", () => {
    process.env.ORACLE_V3_TALLY = "live";
    const cheap = leg("ah_away_plus1", 1.14);
    applyPivotValueGuard([cheap], { home: "LLDLL", away: "WWDWW" }, "live");
    expect(cheap.pivotValueFail).toContain("+1.0 at 1.14 < 1.30");
    expect(cheap.gateReasons.some((g) => g.includes("H-5 pivot-value-fail"))).toBe(true);
    expect(cheap.tier).toBe("C"); // demoted one step — never a clean ship

    const fair = leg("ah_away_plus1", 1.35);
    applyPivotValueGuard([fair], { home: "LLDLL", away: "WWDWW" }, "live");
    expect(fair.pivotValueFail).toBeUndefined();
    expect(fair.tier).toBe("B"); // clean value — original tier kept
  });

  it("+1.5 at 1.16 with W-or-D 65% ⇒ ships; with 50% ⇒ flagged + demoted", () => {
    const solid = leg("ah_away_plus15", 1.16);
    applyPivotValueGuard([solid], { home: "LLDLL", away: "WWDDW" }, "live"); // 4/5 = 80% ≥ 60%
    expect(solid.pivotValueFail).toBeUndefined();

    const shaky = leg("ah_away_plus15", 1.16);
    applyPivotValueGuard([shaky], { home: "LLDLL", away: "WLLLL" }, "live"); // 1/5 = 20%
    expect(shaky.pivotValueFail).toContain("W-or-D 20% < 60%");
    expect(shaky.tier).toBe("C");
  });

  it("shadow flags but NEVER demotes the tier (B2 gate); non-pivot legs untouched", () => {
    delete process.env.ORACLE_V3_TALLY;
    const cheap = leg("ah_away_plus1", 1.14);
    applyPivotValueGuard([cheap], { home: "LLDLL", away: "WWDWW" }, "shadow");
    expect(cheap.pivotValueFail).toContain("< 1.30");
    expect(cheap.tier).toBe("B"); // shadow never mutates

    const plain = leg("ah_away_plus1", 1.35);
    delete plain.pivotedFrom; // an ordinary AH candidate — guard skips it
    applyPivotValueGuard([plain], { home: "LLDLL", away: "WWDWW" }, "live");
    expect(plain.pivotValueFail).toBeUndefined();
    expect(plain.gateReasons).toEqual([]);
  });

  it("non-received surfaced lines carrying pivotedFrom are flagged as not the v3 pivot form", () => {
    const structural = leg("ah_home_minus05", 1.9);
    applyPivotValueGuard([structural], { home: "WWDWW", away: "LLDLL" }, "shadow");
    expect(structural.pivotValueFail).toContain("not a received +1.0/+1.5 pivot leg");
  });
});
