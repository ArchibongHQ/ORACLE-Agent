/** [2026-09-05 Phase 1 — 50-pick unification regression tests]
 *  Locks the owner-decision invariants so they cannot silently regress:
 *    1. Lumped rows: a fixture's qualifying markets ship ADJACENT (one visual
 *       row) and never exceed TWO markets per fixture (§9 matrix).
 *    2. Zero opposing pairs inside one fixture (complement + side guards).
 *    3. Exactly min(outputSize, viable) DISTINCT fixtures — 50 via the pipeline.
 *    4. Stake caps (A/B ≤1.5 · C ≤0.5 · D/E ≤0.25) with stakePct clamped.
 *       [2026-10-02 S4/R1] The `fillerTier3` marker is DELETED — it documented
 *       padding, and R1 makes 39 a ceiling with no fillers.
 *    5. Rank order (2026-09-08 owner directive): confluence seats (same
 *       fixture) → dataSupportScoreOf (evidence across fixtures) →
 *       consensus/tier tie-breaks → modelProb → tier → overallScore.
 *  Exercises the exported pure `selectLumpedSlate` with synthetic candidates —
 *  the same function the engine's runOracleBetMarketEngine delegates to.
 */
import { describe, expect, it } from "vitest";
import {
  type EngineGreenFlags,
  greenFlagScoreOf,
  type MarketType,
  type OracleBetCandidate,
  runOracleBetMarketEngine,
  selectLumpedSlate,
} from "../src/index.js";

/** [2026-09-07 — HT seat directive] "A fixture with heavy strong HF Over 0.5
 *  or 1.5 should get a HT bet market." Locks the seat differential: equal
 *  consensus, the FH-over candidate with heavy fhConfluence + strong
 *  half-grid probability takes the primary from a data-support-favoured
 *  full-match candidate; weak-prob, under, and thin-confluence FH picks do
 *  not earn the seat. */
describe("[2026-09-07 — P3/P5] green-flag + news-gate evidence scoring", () => {
  const gfHeavy: EngineGreenFlags = {
    flags: [
      { kind: "stats", label: "High home attack", basis: "stats", strength: "data" },
      { kind: "stats", label: "Corner history", basis: "stats", strength: "data" },
      { kind: "xg", label: "Real xG", basis: "xg", strength: "data" },
      { kind: "regime", label: "High-scoring signal", basis: "model", strength: "signal" },
    ],
    flagCount: 4,
    strength: 3.5,
    completeness: 1,
    regime: "high-scoring",
    dqs: 85,
    recommended: null,
  };

  it("weights data-strength flags 1, signal flags 0.5, capped at 1", () => {
    // 3 data + 1 signal = 3.5 → 3.5/6 ≈ 0.583
    expect(greenFlagScoreOf(gfHeavy)).toBeCloseTo(3.5 / 6, 6);
    expect(greenFlagScoreOf({ ...gfHeavy, flags: [] })).toBe(0);
    // 12 data flags saturate at 1
    const many: EngineGreenFlags = {
      ...gfHeavy,
      flags: Array.from({ length: 12 }, (_, i) => ({
        kind: "stats",
        label: `f${i}`,
        basis: "stats",
        strength: "data",
      })),
    };
    expect(greenFlagScoreOf(many)).toBe(1);
  });

  it("a green-flag/news-backed pick outranks an equal gate-count pick", () => {
    const deduped = [
      // Higher gate flags + edge, but NO green flags and NO news evidence
      mk({ home: "G1", away: "G2", marketType: "over25", consensus: 8, flagCount: 4, edge: 0.1 }),
      // Equal consensus; verified green flags + confirmed news evidence class
      mk({
        home: "G1",
        away: "G2",
        marketType: "btts_yes",
        consensus: 8,
        flagCount: 4,
        greenFlagScore: greenFlagScoreOf(gfHeavy),
        newsEvidence: { count: 4, conflicts: 0, stale: 0, unverified: 0, supported: true },
      }),
    ];
    const { selected } = selectLumpedSlate(deduped, 50);
    expect(selected[0]?.marketType).toBe("btts_yes");
  });

  it("absent greenFlagScore/newsEvidence changes nothing (fail-open)", () => {
    const deduped = [
      mk({ home: "G3", away: "G4", marketType: "over25", consensus: 8, flagCount: 4, edge: 0.1 }),
      mk({ home: "G3", away: "G4", marketType: "btts_yes", consensus: 8, flagCount: 4 }),
    ];
    const { selected } = selectLumpedSlate(deduped, 50);
    // edge-capped term decides: over25 (0.1) beats btts_yes (0.08 default)
    expect(selected[0]?.marketType).toBe("over25");
  });
});

describe("[2026-09-07 — HT seat directive] selectLumpedSlate", () => {
  const fhHeavy = { count: 3, detail: ["FH share ≥55%", "FH both ≥45%", "home FT×FH"] };

  it("seats a heavy strong FH Over fixture's primary in the HT market", () => {
    const deduped = [
      // Full-match candidate: equal consensus, HIGHER data support — would win
      // the primary on the ordinary keys. The FH seat must outrank it.
      mk({
        home: "HTA",
        away: "HTB",
        marketType: "over25",
        consensus: 8,
        modelProb: 0.75,
        flagCount: 4,
        dqs: 85,
        edge: 0.1,
      }),
      mk({
        home: "HTA",
        away: "HTB",
        marketType: "fh_over05",
        consensus: 8,
        modelProb: 0.7, // strong (≥ 0.55)
        fhConfluence: fhHeavy, // heavy (3 ≥ bar 2)
      }),
    ];
    const { selected } = selectLumpedSlate(deduped, 50);
    expect(selected[0]?.marketType).toBe("fh_over05");
    expect(selected[0]?.companionPick?.marketType).toBe("over25");
  });

  it("does NOT seat weak-prob, under, or thin-confluence FH picks", () => {
    const weak = [
      // not strong: modelProb 0.4 < 0.55 (also note: still above the 0.35 floor)
      mk({
        home: "W1",
        away: "W2",
        marketType: "fh_over05",
        consensus: 8,
        modelProb: 0.4,
        fhConfluence: fhHeavy,
      }),
      mk({
        home: "W1",
        away: "W2",
        marketType: "over25",
        consensus: 8,
        modelProb: 0.7,
        flagCount: 4,
        dqs: 85,
      }),
      // under: FH unders are never owner-directed
      mk({
        home: "W3",
        away: "W4",
        marketType: "fh_under15",
        consensus: 8,
        modelProb: 0.8,
        fhConfluence: fhHeavy,
      }),
      mk({
        home: "W3",
        away: "W4",
        marketType: "over25",
        consensus: 8,
        modelProb: 0.7,
        flagCount: 4,
        dqs: 85,
      }),
      // thin: 1 indicator < FH_CONFLUENCE_MIN 2
      mk({
        home: "W5",
        away: "W6",
        marketType: "fh_over05",
        consensus: 8,
        modelProb: 0.7,
        fhConfluence: { count: 1, detail: ["FH share ≥55%"] },
      }),
      mk({
        home: "W5",
        away: "W6",
        marketType: "over25",
        consensus: 8,
        modelProb: 0.7,
        flagCount: 4,
        dqs: 85,
      }),
    ];
    const { selected } = selectLumpedSlate(weak, 50);
    const primaries = new Map(selected.map((c) => [fxKey(c), c.marketType]));
    expect(primaries.get("w1|w2")).toBe("over25");
    expect(primaries.get("w3|w4")).toBe("over25");
    expect(primaries.get("w5|w6")).toBe("over25");
  });
});

// [2026-09-08 — OWNER DIRECTIVE locked] "The pick should be the market the
// data supports most, not the market with the largest arithmetic EV."
// The slate sort order IS the objective: confluence seats (same fixture) →
// dataSupportScoreOf (across fixtures) → consensus/tier tie-breaks. These
// tests pin each layer so the away-flood regression cannot return.
describe("[2026-09-08 — evidence-led slate order (owner directive)]", () => {
  it("evidence-heavy pick outranks a thin-data tier-1 consensus pick (across fixtures)", () => {
    const deduped = [
      // Top-league, high method-consensus — but thin scraped data: 1 flag,
      // no green flags, DQS 50, no evidence signals. OLD order (consensus
      // primary) shipped this first; the directive says data support decides.
      mk({
        home: "Thin1",
        away: "Thin2",
        league: "Premier League",
        marketType: "over25",
        consensus: 9,
        tier: "A",
        flagCount: 1,
        dqs: 50,
        modelProb: 0.5,
        edge: 0.1,
      }),
      // Tier-2 league, modest consensus — but heavy independent evidence:
      // 6 data flags, strong green-flag score, real-xG λ basis, H2H record,
      // manual-method tag, DQS 90, honest modelProb.
      mk({
        home: "Rich1",
        away: "Rich2",
        league: "Championship",
        marketType: "over25",
        consensus: 5,
        tier: "B",
        flagCount: 6,
        greenFlagScore: 0.9,
        dqs: 90,
        modelProb: 0.75,
        edge: 0.06,
        lambdaBasis: "xg-ensemble",
        h2hRecord: "3W-1D-1L",
        methodTag: "MANUAL",
      }),
    ];
    const { selected } = selectLumpedSlate(deduped, 50);
    expect(fxKey(selected[0]!)).toBe("rich1|rich2");
  });

  it("dominant-side affinity (sideOfMarket, not startsWith) orders goal-seated side candidates", () => {
    const dom = { count: 4, detail: ["home goals diff +9", "H2H 3W/5", "form +2", "xG tilt"] };
    const deduped = [
      // Same goal-rich fixture, both goal-seated (≥ bar). The data side is
      // HOME for the fixture; the AWAY-side DNB must NOT take the primary
      // from the home-side DNB via arithmetic keys alone.
      mk({
        home: "Aff1",
        away: "Aff2",
        marketType: "dnb_away",
        dominantSide: "home",
        goalConfluence: dom,
        modelProb: 0.62,
        edge: 0.12,
      }),
      mk({
        home: "Aff1",
        away: "Aff2",
        marketType: "dnb_home",
        dominantSide: "home",
        goalConfluence: dom,
        modelProb: 0.58,
        edge: 0.05,
      }),
    ];
    const { selected } = selectLumpedSlate(deduped, 50);
    // Both ship (one per fixture; 2nd may be companion) — but the fixture's
    // PRIMARY must be the data-side (home) market.
    const primary = selected.find((c) => fxKey(c) === "aff1|aff2");
    expect(primary?.marketType).toBe("dnb_home");
  });
});

const fxKey = (c: { home: string; away: string }): string =>
  `${c.home.toLowerCase()}|${c.away.toLowerCase()}`;

let seq = 0;
function mk(overrides: Partial<OracleBetCandidate> = {}): OracleBetCandidate {
  seq += 1;
  const i = seq;
  return {
    home: `Home ${i}`,
    away: `Away ${i}`,
    league: "Premier League", // league tier 1 — NOT a filler by league
    kickoffUtc: "2026-09-05T20:00:00Z",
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

describe("[Phase 1] selectLumpedSlate — one-row-per-fixture invariants", () => {
  it("[2026-09-06] one ranked row per fixture; the 2nd market is a companionPick", () => {
    const deduped = [
      mk({ home: "F1", away: "F2", marketType: "over25", consensus: 9 }),
      mk({ home: "F3", away: "F4", marketType: "over15", consensus: 8 }),
      mk({ home: "F1", away: "F2", marketType: "btts_yes", consensus: 8.5 }),
      mk({ home: "F1", away: "F2", marketType: "over35", consensus: 8 }), // 3rd market of F1|F2
      mk({ home: "F5", away: "F6", marketType: "dc_1x", consensus: 7 }),
    ];
    const { selected, selectedFixtures } = selectLumpedSlate(deduped, 50);
    const perFixture = new Map<string, number>();
    const runs: string[] = [];
    let lastKey = "";
    for (const c of selected) {
      const k = fxKey(c);
      perFixture.set(k, (perFixture.get(k) ?? 0) + 1);
      if (k !== lastKey) runs.push(k);
      lastKey = k;
    }
    // [2026-09-06 — owner contract] ONE row per fixture: F1's over25 is the
    // primary; btts_yes (2nd) attaches as companionPick; over35 (3rd) dropped.
    expect(selected.length).toBe(3); // F1 + F3 + F5 — one row each
    for (const [, n] of perFixture) expect(n).toBe(1);
    expect(new Set(runs).size).toBe(runs.length);
    expect(selectedFixtures.size).toBe(3);
    // the companion (btts_yes) rides on F1's row, never a second ranked row
    const f1 = selected.find((c) => fxKey(c) === "f1|f2");
    expect(f1?.companionPick?.marketType).toBe("btts_yes");
    expect(f1?.companionPick?.family).toBeDefined();
  });

  it("never carries both legs of a complement pair or opposite sides", () => {
    const deduped = [
      mk({ home: "C1", away: "C2", marketType: "over25", consensus: 9 }),
      mk({ home: "C1", away: "C2", marketType: "under25", consensus: 8 }), // complement
      mk({ home: "C3", away: "C4", marketType: "ah_home_minus05", consensus: 9 }),
      mk({ home: "C3", away: "C4", marketType: "ah_away_plus05", consensus: 8 }), // mirror
      mk({ home: "C5", away: "C6", marketType: "btts_yes", consensus: 9 }),
      mk({ home: "C5", away: "C6", marketType: "btts_no", consensus: 8 }), // GG/NG
    ];
    const { selected } = selectLumpedSlate(deduped, 50);
    const perFixture = new Map<string, Set<string>>();
    for (const c of selected) {
      const k = fxKey(c);
      const set = perFixture.get(k) ?? new Set<string>();
      set.add(String(c.marketType));
      perFixture.set(k, set);
    }
    for (const [, types] of perFixture) {
      expect(types.has("over25") && types.has("under25")).toBe(false);
      expect(types.has("ah_home_minus05") && types.has("ah_away_plus05")).toBe(false);
      expect(types.has("btts_yes") && types.has("btts_no")).toBe(false);
    }
  });

  it("delivers exactly outputSize DISTINCT fixtures when the pool allows", () => {
    const deduped: OracleBetCandidate[] = [];
    for (let i = 0; i < 60; i++) {
      deduped.push(
        mk({
          home: `Club ${i}`,
          away: `Rival ${i}`,
          marketType: i % 2 === 0 ? "over25" : "dc_1x",
        })
      );
    }
    const { selected, selectedFixtures } = selectLumpedSlate(deduped, 50);
    const distinct = new Set(selected.map(fxKey));
    expect(selectedFixtures.size).toBe(50);
    expect(distinct.size).toBe(50);
    expect(selected.length).toBe(50);
  });

  /**
   * [2026-10-02 overhaul S4/R1] The `fillerTier3` annotation is DELETED.
   *
   * It existed to mark "a pick boarded only because a tier-3-league league cap
   * left room", and it is the annotation behind the report's "listed for
   * completeness" caveat — i.e. it documented padding. R1 makes 39 a CEILING
   * with no fillers at all, so a row on the board is a row that cleared S1.
   * The stake caps themselves are unchanged and still asserted below; only the
   * filler MARKER is gone, and this test now pins that it stays gone.
   */
  it("no longer flags Tier-3 fillers; still clamps stakes to the conviction-tier caps", () => {
    const deduped = [
      // top-league tier-A pick: cap 1.5
      mk({ home: "T1", away: "T2", tier: "A", stakePct: 2.0 }),
      // tier-C pick: cap 0.5
      mk({ home: "T3", away: "T4", tier: "C", stakePct: 0.9 }),
      // tier-3-league tier-B pick: used to be a "filler by league", cap still 1.5
      mk({ home: "T5", away: "T6", tier: "B", league: "Scottish Premiership", stakePct: 1.2 }),
      // tier-E pick: cap 0.25
      mk({ home: "T7", away: "T8", tier: "E", stakePct: 0.4 }),
    ];
    const { selected } = selectLumpedSlate(deduped, 50);
    const byKey = new Map(selected.map((c) => [fxKey(c), c]));
    expect(byKey.get("t1|t2")?.stakeCapPct).toBe(1.5);
    expect(byKey.get("t1|t2")?.stakePct).toBe(1.5); // clamped from 2.0
    expect(byKey.get("t3|t4")?.stakeCapPct).toBe(0.5);
    expect(byKey.get("t3|t4")?.stakePct).toBe(0.5);
    expect(byKey.get("t5|t6")?.stakeCapPct).toBe(1.5);
    expect(byKey.get("t7|t8")?.stakeCapPct).toBe(0.25);
    expect(byKey.get("t7|t8")?.stakePct).toBe(0.25);
    // The filler marker is gone from the candidate type AND from every row.
    for (const c of selected) {
      expect((c as Record<string, unknown>)["fillerTier3"]).toBeUndefined();
    }
  });

  it("[2026-09-08 directive] ranks by data support first; consensus is the tie-break", () => {
    const deduped = [
      // tier-C high-consensus but THIN data (1 flag, DQS 55)…
      mk({ home: "R1", away: "R2", tier: "C", consensus: 9, flagCount: 1, dqs: 55, edge: 0.02 }),
      // …loses to equal-ish evidence: same flag/DQS, slightly lower consensus,
      // but a tier-A league boost cannot rescue the thin-data row.
      mk({ home: "R3", away: "R4", tier: "A", consensus: 5, flagCount: 1, dqs: 55, edge: 0.02 }),
      // same evidence family, more flags beat fewer even with a smaller edge
      mk({ home: "R5", away: "R6", tier: "B", consensus: 7, flagCount: 5, dqs: 55, edge: 0.02 }),
      mk({ home: "R7", away: "R8", tier: "B", consensus: 7, flagCount: 1, dqs: 55, edge: 0.5 }),
      // evidence-heavy row beats the high-consensus thin rows outright
      mk({
        home: "R9",
        away: "R10",
        tier: "B",
        consensus: 5,
        flagCount: 6,
        greenFlagScore: 0.9,
        dqs: 90,
        modelProb: 0.75,
        edge: 0.06,
        lambdaBasis: "xg-ensemble",
        h2hRecord: "3W-1D-1L",
        methodTag: "MANUAL",
      }),
    ];
    const { selected } = selectLumpedSlate(deduped, 50);
    expect(selected.map(fxKey)).toEqual([
      "r9|r10", // heavy independent evidence — the directive's #1 key
      "r5|r6", // 5 data flags beat 1 flag despite the smaller edge
      "r7|r8", // 1 flag but a large capped edge → still above the thin rows
      "r1|r2", // equal thin evidence with R3: consensus 9 (tie-break) wins
      "r3|r4", // tier-A boost does NOT rescue the thin-data row
    ]);
  });

  it("runOracleBetMarketEngine delegates to the same selection (smoke)", () => {
    const slate = runOracleBetMarketEngine([], { date: "2026-09-05", outputSize: 50 });
    expect(slate.selectedTop39.length).toBe(0);
    expect(slate.fixtureCount).toBe(0);
  });

  // ── [2026-09-06 — owner confluence directive] goals-family seat ─────────────
  it("seats the goals family for a goal-rich fixture with a dominant side", () => {
    const deduped = [
      // goal-rich fixture (5/6 indicators) with a data-dominant HOME side:
      // the raw DNB Away longshot must NOT become the primary — the home or-over
      // market earns the SEAT (owner: "if Home is to Win too → Home or Over 2.5").
      mk({
        home: "Seat1",
        away: "Seat2",
        marketType: "dnb_away",
        modelProb: 0.38,
        ev: 0.3,
        flagCount: 2,
        dqs: 55,
        goalConfluence: {
          count: 5,
          detail: ["real xG", "FT 3.1 avg", "BTTS rates", "SOT attack", "O2.5 base"],
        },
        dominantSide: "home",
      }),
      mk({
        home: "Seat1",
        away: "Seat2",
        marketType: "home_or_over25",
        modelProb: 0.58,
        ev: 0.06,
        flagCount: 3,
        dqs: 70,
        goalConfluence: {
          count: 5,
          detail: ["real xG", "FT 3.1 avg", "BTTS rates", "SOT attack", "O2.5 base"],
        },
        dominantSide: "home",
      }),
      // unrelated fixture — must be unaffected by Seat1's confluence
      mk({ home: "Seat3", away: "Seat4", marketType: "over25", consensus: 8 }),
    ];
    const { selected } = selectLumpedSlate(deduped, 50);
    const seat1 = selected.find((c) => fxKey(c) === "seat1|seat2");
    expect(seat1?.marketType).toBe("home_or_over25"); // seats the goals-family pick
    expect(seat1?.bookOdds).toBeDefined();
    // the DNB away is not the primary; it can ride as companion at most
    const dnbPrimary = selected.find(
      (c) => fxKey(c) === "seat1|seat2" && c.marketType === "dnb_away"
    );
    const seat1row = selected.find((c) => fxKey(c) === "seat1|seat2");
    expect(dnbPrimary).toBeUndefined(); // never the primary
    expect(seat1row?.companionPick?.marketType).not.toBe("dnb_away");
  });

  it("seats Over 2.5 as the goals family when no side dominates", () => {
    const deduped = [
      // goal-rich, no dominant side → Over 2.5 seats over the raw side pick
      mk({
        home: "Seat5",
        away: "Seat6",
        marketType: "dc_x2",
        modelProb: 0.42,
        ev: 0.2,
        flagCount: 2,
        dqs: 55,
        goalConfluence: { count: 4, detail: ["real xG", "FT 2.9 avg", "BTTS rates", "O2.5 base"] },
        dominantSide: null,
      }),
      mk({
        home: "Seat5",
        away: "Seat6",
        marketType: "over25",
        modelProb: 0.55,
        ev: 0.05,
        flagCount: 3,
        dqs: 70,
        goalConfluence: { count: 4, detail: ["real xG", "FT 2.9 avg", "BTTS rates", "O2.5 base"] },
        dominantSide: null,
      }),
    ];
    const { selected } = selectLumpedSlate(deduped, 50);
    const row = selected.find((c) => fxKey(c) === "seat5|seat6");
    expect(row?.marketType).toBe("over25");
  });

  it("does NOT force a goals seat below the confluence threshold (N−1)", () => {
    const deduped = [
      // only 2 indicators (< VL.goalRichConfluenceMin=3) — the seat must NOT fire
      mk({
        home: "Seat7",
        away: "Seat8",
        marketType: "dnb_away",
        modelProb: 0.5,
        ev: 0.1,
        flagCount: 4,
        dqs: 80,
        goalConfluence: { count: 2, detail: ["real xG", "season goals"] },
        dominantSide: null,
      }),
      mk({
        home: "Seat7",
        away: "Seat8",
        marketType: "over25",
        modelProb: 0.51,
        ev: 0.02,
        flagCount: 2,
        dqs: 60,
        goalConfluence: { count: 2, detail: ["real xG", "season goals"] },
        dominantSide: null,
      }),
    ];
    const { selected } = selectLumpedSlate(deduped, 50);
    const row = selected.find((c) => fxKey(c) === "seat7|seat8");
    // below the threshold: normal data-support ranking applies (dnb wins on
    // flags/EV, no forced goals seat)
    expect(row?.marketType).toBe("dnb_away");
  });
});

import { cornersMeans, nbTailOver } from "../src/marketsV3/engines/corners.js";
// ── [2026-09-07 — P1.4 corner seat + P1.3 corners delivery pool] ─────────────
import {
  CATALOGUE_COMPLEMENT,
  fixtureCornersMeans,
} from "../src/marketsV3/oracleBetMarketEngine.js";

describe("[2026-09-07 — P1.3/P1.4] corners delivery pool + corner-rich seat", () => {
  const cornerConf = (n: number) => ({
    count: n,
    detail: [
      "home corners 6.2/4.0",
      "away corners 5.4/3.6",
      "league rate high",
      "height edge",
      "PV corners 10.8",
      "recent trend up",
    ].slice(0, n),
  });

  it("CATALOGUE_COMPLEMENT carries all five corner over/under pairs (both directions)", () => {
    for (const l of ["7_5", "8_5", "9_5", "10_5", "11_5"]) {
      const over = `corners_over_${l}` as MarketType;
      const under = `corners_under_${l}` as MarketType;
      expect(CATALOGUE_COMPLEMENT[over]).toBe(under);
      expect(CATALOGUE_COMPLEMENT[under]).toBe(over);
    }
  });

  it("fixtureCornersMeans: null without corner data; matchup-blended means with it", () => {
    const noData = {
      home: "H",
      away: "A",
      league: "L",
      kickoffUtc: "x",
    } as unknown as OracleBetCandidate;
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    expect(fixtureCornersMeans(noData as unknown as Record<string, unknown>)).toBeNull();
    const means = cornersMeans({
      cornersForH: 6.2,
      cornersAgainstH: 4.0,
      cornersForA: 5.4,
      cornersAgainstA: 3.6,
      dispersion: 10,
    });
    expect(means).not.toBeNull();
    // blended home ≈ avg(6.2, 3.6), away ≈ avg(5.4, 4.0) → total ≈ 9.6
    expect(means!.total).toBeGreaterThan(9);
    expect(means!.total).toBeLessThan(10.5);
    // negative-binomial tail is monotone in the line and sane at 7.5-11.5
    const p75 = nbTailOver(7.5, means!.total, means!.r);
    const p115 = nbTailOver(11.5, means!.total, means!.r);
    expect(p75).toBeGreaterThan(p115);
    expect(p75).toBeLessThan(1);
    expect(p115).toBeGreaterThan(0);
  });

  it("seats Total Corners Over 8.5 for a corner-rich fixture over a raw side longshot", () => {
    const deduped = [
      mk({
        home: "Cor1",
        away: "Cor2",
        marketType: "dnb_away",
        market: "DNB Away",
        modelProb: 0.42,
        ev: 0.25,
        flagCount: 2,
        dqs: 55,
      }),
      mk({
        home: "Cor1",
        away: "Cor2",
        marketType: "corners_over_8_5",
        market: "Total Corners Over 8.5",
        modelProb: 0.58,
        ev: 0.07,
        flagCount: 4,
        dqs: 72,
        cornerConfluence: cornerConf(6),
      }),
      mk({ home: "Cor3", away: "Cor4", marketType: "over25", consensus: 8 }),
    ];
    const { selected } = selectLumpedSlate(deduped, 50);
    const row = selected.find((c) => fxKey(c) === "cor1|cor2");
    expect(row?.marketType).toBe("corners_over_8_5");
    const dnbPrimary = selected.find(
      (c) => fxKey(c) === "cor1|cor2" && c.marketType === "dnb_away"
    );
    expect(dnbPrimary).toBeUndefined();
  });

  it("does NOT force the corner seat below the confluence threshold (N−1)", () => {
    const deduped = [
      mk({
        home: "Cor5",
        away: "Cor6",
        marketType: "dnb_away",
        market: "DNB Away",
        modelProb: 0.5,
        ev: 0.1,
        flagCount: 4,
        dqs: 80,
      }),
      mk({
        home: "Cor5",
        away: "Cor6",
        marketType: "corners_over_8_5",
        market: "Total Corners Over 8.5",
        modelProb: 0.52,
        ev: 0.03,
        flagCount: 2,
        dqs: 60,
        cornerConfluence: cornerConf(4), // < VL.cornerConfluenceMin = 5
      }),
    ];
    const { selected } = selectLumpedSlate(deduped, 50);
    const row = selected.find((c) => fxKey(c) === "cor5|cor6");
    expect(row?.marketType).toBe("dnb_away");
  });

  it("goals seat outranks the corner seat on a fixture rich in BOTH signals", () => {
    const conf = cornerConf(6);
    const deduped = [
      mk({
        home: "Both1",
        away: "Both2",
        marketType: "corners_over_8_5",
        market: "Total Corners Over 8.5",
        modelProb: 0.58,
        ev: 0.07,
        flagCount: 4,
        dqs: 72,
        goalConfluence: {
          count: 5,
          detail: ["real xG", "FT 3.1 avg", "BTTS rates", "SOT attack", "O2.5 base"],
        },
        cornerConfluence: conf,
        dominantSide: "home",
      }),
      mk({
        home: "Both1",
        away: "Both2",
        marketType: "home_or_over25",
        market: "Home or Over 2.5",
        modelProb: 0.58,
        ev: 0.06,
        flagCount: 3,
        dqs: 70,
        goalConfluence: {
          count: 5,
          detail: ["real xG", "FT 3.1 avg", "BTTS rates", "SOT attack", "O2.5 base"],
        },
        cornerConfluence: conf,
        dominantSide: "home",
      }),
    ];
    const { selected } = selectLumpedSlate(deduped, 50);
    const row = selected.find((c) => fxKey(c) === "both1|both2");
    expect(row?.marketType).toBe("home_or_over25");
  });

  it("never ships both legs of a corner over/under pair (complement guard)", () => {
    const deduped = [
      mk({
        home: "Pair1",
        away: "Pair2",
        marketType: "corners_over_8_5",
        market: "Total Corners Over 8.5",
        consensus: 9,
      }),
      mk({
        home: "Pair1",
        away: "Pair2",
        marketType: "corners_under_8_5",
        market: "Total Corners Under 8.5",
        consensus: 8,
      }),
    ];
    const { selected } = selectLumpedSlate(deduped, 50);
    const types = selected.filter((c) => fxKey(c) === "pair1|pair2").map((c) => c.marketType);
    expect(types).not.toContain("corners_under_8_5");
    const cornersCount = types.filter((t) => String(t).startsWith("corners_")).length;
    expect(cornersCount).toBeLessThanOrEqual(1);
  });
});

describe("[2026-09-22 — N6 funnel telemetry] selectLumpedSlate funnel contract", () => {
  it("returns a per-floor funnel that accounts for every input row", () => {
    const deduped = [
      mk({ home: "F1", away: "G1", marketType: "over25", modelProb: 0.5, dqs: 80, tallyScore: 5 }),
      mk({
        home: "F2",
        away: "G2",
        marketType: "over25",
        modelProb: 0.5,
        dqs: 80,
        tallyScore: 0.5,
      }),
      mk({ home: "F3", away: "G3", marketType: "over25", modelProb: 0.2, dqs: 80, tallyScore: 5 }),
      mk({ home: "F4", away: "G4", marketType: "over25", modelProb: 0.5, dqs: 10, tallyScore: 5 }),
    ];
    const { funnel } = selectLumpedSlate(deduped, 50);
    expect(funnel.preFloor).toBe(4);
    expect(funnel.vetted).toBe(1);
    expect(funnel.tallyBarRejected).toBe(1);
    expect(funnel.modelProbRejected).toBe(1);
    expect(funnel.dqsRejected).toBe(1);
    expect(funnel.distinctFixturesVetted).toBe(1);
    // [2026-09-22 N6 fix] F2 clears both VL floors and carries tally 0.5 — the
    // refill tier's floor exactly — so it is eligible AND used (seats are free).
    expect(funnel.complementEligible).toBe(1);
    expect(funnel.complementUsed).toBe(1);
    expect(funnel.filled).toBe(2);
    expect(
      funnel.filled + (funnel.outputSize - Math.min(funnel.outputSize, 50))
    ).toBeGreaterThanOrEqual(funnel.filled);
  });

  it("reports cappedBySize=false + filled<outputSize when floors vet too few rows (N6 signature)", () => {
    const deduped = [
      mk({ home: "F1", away: "G1", marketType: "over25", modelProb: 0.5, dqs: 80, tallyScore: 5 }),
      mk({ home: "F2", away: "G2", marketType: "over25", modelProb: 0.2, dqs: 5, tallyScore: 0.2 }),
    ];
    const { selected, funnel } = selectLumpedSlate(deduped, 50);
    expect(selected).toHaveLength(1);
    expect(funnel.filled).toBe(1);
    expect(funnel.cappedBySize).toBe(false);
  });
});
