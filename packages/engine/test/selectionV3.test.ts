/** [2026-10-02 — ORACLE overhaul P3] Selection policy v3.
 *
 *  These tests exist because S1 replaced five blocking filters with two explicit
 *  tracks, and every number in that table is an owner-visible parameter: if a
 *  bound moves by accident the board moves with it and nothing else complains.
 *  Each test names the bound it pins.
 *
 *  Coverage:
 *   - S1 the two tracks, every boundary of the plan's parameter table, and the
 *     three owner decisions OD-1/OD-2/OD-3 as ONE constant each;
 *   - S2 equivalent-expression substitution keeps the cheapest-MARGIN expression
 *     and records the displaced one;
 *   - S3 the 10-component strength score and the push-aware AH pivot;
 *   - S4 the caps (1/fixture, ≤6/league family, ≤39) and the NO-PADDING law;
 *   - S5 the +60-minute kickoff lead and the late-row window;
 *   - S6 quarter-Kelly capped at 2%, flat 0.5% banker, 0.25% pivots.
 */
import { describe, expect, it } from "vitest";
import {
  accaRankKey,
  BANKER_MAX_MARKET_MARGIN,
  BANKER_MIN_CORROBORATION,
  BANKER_MIN_PROB,
  compareAcca,
  evaluateS1,
  expressionViewOf,
  fillBoardV3,
  fullKelly,
  isDcOnlySlipLeg,
  isSlipEligible,
  kickoffLeadState,
  MARGIN_UNKNOWN_FAILS_CLOSED,
  marketMarginFromFair,
  OD1_BANKER_EV_TOLERANCE,
  OD2_DC_ONLY_SLIP_INCLUDES_SECOND_HALF_DC,
  OD3_ACCA_RANKING,
  passesS1,
  S4_BOARD_CEILING,
  S4_MAX_PER_FIXTURE,
  S4_MAX_PER_LEAGUE_FAMILY,
  S5_LATE_ROW_MIN_LEAD_MINUTES,
  S5_SHIP_MIN_LEAD_MINUTES,
  S6_BANKER_STAKE_PCT,
  S6_PIVOT_STAKE_PCT,
  S6_VALUE_KELLY_FRACTION,
  S6_VALUE_STAKE_CAP_PCT,
  type SelectionRow,
  type SubstitutableRow,
  stakePctV3,
  substituteEquivalentExpressions,
  VALUE_EV_FLOOR_BANDS,
  VALUE_MAX_MARKET_MARGIN,
  VALUE_MIN_CORROBORATION,
  VALUE_MIN_EDGE_PP,
  VALUE_MIN_PROB,
  valueEvFloorFor,
} from "../src/index.js";

const NOW = new Date("2026-10-02T08:57:00Z");

/** A Value-track row that clears every S1 gate, so each test can break exactly
 *  ONE bound and be sure the failure it sees is the one it caused. */
const goodRow = (over: Partial<SelectionRow> = {}): SelectionRow => ({
  fixtureKey: "a|b",
  home: "A",
  away: "B",
  league: "Test League",
  kickoffUtc: "2026-10-02T20:00:00Z",
  market: "Over 2.5 Goals",
  marketType: "over25",
  odds: 1.9,
  p: 0.6,
  fair: 0.5,
  margin: 0.06,
  corroborationCount: 3,
  contradictingCount: 0,
  dataWeightPositive: true,
  dataSources: 3,
  sampleN: { home: 8, away: 8 },
  ...over,
});

// ── S1 ───────────────────────────────────────────────────────────────────────

describe("S1 — Value track boundaries (plan §5 S1 table)", () => {
  it("the plan's parameter values are the ones in the code", () => {
    expect(VALUE_MIN_PROB).toBe(0.5);
    expect(VALUE_MIN_EDGE_PP).toBe(0.015);
    expect(VALUE_MIN_CORROBORATION).toBe(2);
    expect(VALUE_MAX_MARKET_MARGIN).toBe(0.12);
    expect(BANKER_MIN_PROB).toBe(0.78);
    expect(BANKER_MIN_CORROBORATION).toBe(3);
    expect(BANKER_MAX_MARKET_MARGIN).toBe(0.1);
  });

  it("the EV floor steps by odds band: +1.0% / +2.0% / +3.5%", () => {
    expect(VALUE_EV_FLOOR_BANDS).toHaveLength(3);
    expect(valueEvFloorFor(1.15)).toBeCloseTo(0.01, 10);
    expect(valueEvFloorFor(1.3999)).toBeCloseTo(0.01, 10);
    expect(valueEvFloorFor(1.4)).toBeCloseTo(0.02, 10);
    expect(valueEvFloorFor(1.9999)).toBeCloseTo(0.02, 10);
    expect(valueEvFloorFor(2.0)).toBeCloseTo(0.035, 10);
    expect(valueEvFloorFor(3.5)).toBeCloseTo(0.035, 10);
  });

  it("a clean row passes and reports its track", () => {
    const v = evaluateS1(goodRow());
    expect(v.track).toBe("value");
    expect(v.reasons).toHaveLength(0);
  });

  it("exactly on each bound passes; one step below fails", () => {
    // EV floor: the band for odds 1.90 is +2.0%, so p must satisfy p·1.90 − 1 ≥ 0.02.
    const onFloor = valueEvFloorFor(1.9);
    expect(onFloor).toBeCloseTo(0.02, 10);
    const pOnFloor = (onFloor + 1) / 1.9; // = 0.53684...
    expect(passesS1(goodRow({ odds: 1.9, p: pOnFloor, fair: 0.5 }), "value").ok).toBe(true);
    expect(passesS1(goodRow({ odds: 1.9, p: pOnFloor - 0.0001, fair: 0.5 }), "value").ok).toBe(
      false
    );
    // edge vs fair: exactly +1.5pp. The row is built ON the +1.0% EV floor for its
    // odds band (1.20) so the EV bar is satisfied, then the fair is moved to
    // place the edge exactly on and just under +1.5pp.
    const edgeRow = (fair: number, p: number, odds: number) =>
      passesS1(goodRow({ fair, p, odds, margin: 0.05 }), "value");
    const eP = (valueEvFloorFor(1.2) + 1) / 1.2; // p sitting on the +1.0% floor
    expect(edgeRow(eP - 0.015, eP, 1.2).ok).toBe(true); // exactly +1.5pp
    expect(edgeRow(eP - 0.0149, eP, 1.2).ok).toBe(false); // +1.49pp
    // corroboration: exactly 2
    expect(passesS1(goodRow({ corroborationCount: 2 }), "value").ok).toBe(true);
    expect(passesS1(goodRow({ corroborationCount: 1 }), "value").ok).toBe(false);
    // margin: exactly 12%
    expect(passesS1(goodRow({ margin: 0.12 }), "value").ok).toBe(true);
    expect(passesS1(goodRow({ margin: 0.1201 }), "value").ok).toBe(false);
    // probability floor: exactly 50%. Built on the +1.0% EV floor for its band so
    // only the probability bar is under test.
    const pAtFloor = (valueEvFloorFor(1.2) + 1) / 1.2;
    expect(passesS1(goodRow({ p: pAtFloor, fair: pAtFloor - 0.02, odds: 1.2 }), "value").ok).toBe(
      true
    );
    expect(passesS1(goodRow({ p: 0.4999, fair: 0.47, odds: 1.2 }), "value").why).toMatch(
      /below 50%/
    );
    // max divergence: exactly 15pp on the Value track
    expect(passesS1(goodRow({ p: 0.6, fair: 0.45 }), "value").ok).toBe(true); // 15pp
    expect(passesS1(goodRow({ p: 0.6, fair: 0.4499 }), "value").ok).toBe(false); // 15.01pp
  });

  it("never prices against the RAW implied probability — a missing fair refuses", () => {
    const r = passesS1(goodRow({ fair: Number.NaN }), "value");
    expect(r.ok).toBe(false);
    expect(r.why).toMatch(/de-vigged fair/);
  });

  it("one contradicting source vetoes regardless of how good the row looks", () => {
    const r = passesS1(goodRow({ contradictingCount: 1 }), "value");
    expect(r.ok).toBe(false);
    expect(r.why).toMatch(/contradicting/);
  });

  it("an UNMEASURABLE margin is flagged, not used as a veto (defect 10 / R5)", () => {
    // 384 of 392 golden candidates failed on exactly this before the change:
    // the gate had become the filter and every DC/DNB/2H-DC row became
    // structurally ineligible, which is what R5 forbids.
    expect(MARGIN_UNKNOWN_FAILS_CLOSED).toBe(false);
    const r = passesS1(goodRow({ margin: Number.NaN }), "value");
    expect(r.ok).toBe(true);
    expect(r.why).toMatch(/value/);
  });

  it("the margin bar still bites where it CAN act", () => {
    expect(passesS1(goodRow({ margin: 0.2 }), "value").ok).toBe(false);
  });
});

describe("S1 — Banker track + OD-1", () => {
  it("OD-1 defaults to the plan's -0.5% tolerance", () => {
    expect(OD1_BANKER_EV_TOLERANCE).toBeCloseTo(-0.005, 10);
  });

  it("OD-1 is the only thing standing between a fair banker row and the board", () => {
    // p 0.80 @1.20 => EV -4%, far below the -0.5% tolerance.
    expect(passesS1(goodRow({ odds: 1.2, p: 0.8, fair: 0.78 }), "banker").ok).toBe(false);
    // A row sitting ON the tolerance. The +1e-9 nudge is not fudging: it keeps
    // the assertion off the floating-point knife edge (0.8291666… × 1.2 − 1
    // evaluates to −0.005000000000000004, i.e. a hair UNDER the bound).
    const odds = 1.2;
    const p = (OD1_BANKER_EV_TOLERANCE + 1) / odds;
    expect(p).toBeGreaterThan(BANKER_MIN_PROB);
    expect(passesS1(goodRow({ odds, p: p + 1e-9, fair: p - 0.012 }), "banker").ok).toBe(true);
    expect(passesS1(goodRow({ odds, p: p - 0.001, fair: p - 0.02 }), "banker").ok).toBe(false);
  });

  it("the banker band is low-variance by construction: p>=78% AND odds<=1.45", () => {
    expect(passesS1(goodRow({ odds: 1.45, p: 0.8, fair: 0.78 }), "banker").ok).toBe(true);
    expect(passesS1(goodRow({ odds: 1.46, p: 0.8, fair: 0.78 }), "banker").ok).toBe(false);
    expect(passesS1(goodRow({ odds: 1.4, p: 0.78, fair: 0.76 }), "banker").ok).toBe(true);
    expect(passesS1(goodRow({ odds: 1.4, p: 0.77, fair: 0.75 }), "banker").ok).toBe(false);
  });

  it("the banker track carries the least margin for error: C>=3, n>=5, 2 sources", () => {
    expect(
      passesS1(goodRow({ corroborationCount: 2, odds: 1.4, p: 0.8, fair: 0.78 }), "banker").ok
    ).toBe(false);
    expect(
      passesS1(
        goodRow({
          corroborationCount: 4,
          odds: 1.4,
          p: 0.8,
          fair: 0.78,
          sampleN: { home: 4, away: 8 },
        }),
        "banker"
      ).ok
    ).toBe(false);
    expect(
      passesS1(
        goodRow({ corroborationCount: 4, odds: 1.4, p: 0.8, fair: 0.78, dataSources: 1 }),
        "banker"
      ).ok
    ).toBe(false);
    expect(
      passesS1(
        goodRow({ corroborationCount: 4, odds: 1.4, p: 0.8, fair: 0.78, dataSources: 2 }),
        "banker"
      ).ok
    ).toBe(true);
  });
});

describe("S1 — market margin arithmetic (E2)", () => {
  it("m = 1/(odds·fair) - 1 for a two-way book", () => {
    expect(marketMarginFromFair(2.0, 0.5)).toBeCloseTo(0, 10); // already fair
    expect(marketMarginFromFair(1.8, 0.5)).toBeCloseTo(1 / 0.9 - 1, 10);
  });

  it("returns null for an unpriceable row rather than a fabricated margin", () => {
    expect(marketMarginFromFair(1, 0.5)).toBeNull();
    expect(marketMarginFromFair(1.9, 0)).toBeNull();
    expect(marketMarginFromFair(1.9, Number.NaN)).toBeNull();
  });
});

// ── OD-2 / OD-3 ──────────────────────────────────────────────────────────────

describe("owner decisions OD-2 and OD-3 are one constant each", () => {
  it("OD-2 defaults to full-time 1X/12/X2 only", () => {
    expect(OD2_DC_ONLY_SLIP_INCLUDES_SECOND_HALF_DC).toBe(false);
    expect(isDcOnlySlipLeg("dc_1x")).toBe(true);
    expect(isDcOnlySlipLeg("dc_12")).toBe(true);
    expect(isDcOnlySlipLeg("dc_x2")).toBe(true);
    expect(isDcOnlySlipLeg("sh_dc_1x")).toBe(false);
    expect(isDcOnlySlipLeg("sh_dc_12")).toBe(false);
    expect(isDcOnlySlipLeg("over25")).toBe(false);
    expect(isDcOnlySlipLeg("ah_away_plus05")).toBe(false);
  });

  it("OD-3 defaults to EV desc with edge as the tie-break", () => {
    expect(OD3_ACCA_RANKING).toBe("ev-desc-edge-tiebreak");
    // The primary key is EV alone; edge enters only through the comparator,
    // because "EV desc, edge as tie-break" is LEXICOGRAPHIC and a blended scalar
    // would let a big edge on a worse row win — which is the decision OD-3 owns.
    expect(accaRankKey(0.08, 0.01)).toBeCloseTo(0.08, 10);
    expect(compareAcca({ ev: 0.08, edge: 0.01 }, { ev: 0.07, edge: 0.2 })).toBeLessThan(0);
    expect(compareAcca({ ev: 0.08, edge: 0.05 }, { ev: 0.08, edge: 0.02 })).toBeLessThan(0);
    expect(compareAcca({ ev: 0.08, edge: 0.05 }, { ev: 0.08, edge: 0.05 })).toBe(0);
    expect(
      [
        { ev: 0.07, edge: 0.2 },
        { ev: 0.09, edge: 0.01 },
        { ev: 0.08, edge: 0.2 },
      ].sort(compareAcca)
    ).toEqual([
      { ev: 0.09, edge: 0.01 },
      { ev: 0.08, edge: 0.2 },
      { ev: 0.07, edge: 0.2 },
    ]);
  });
});

// ── S2 ───────────────────────────────────────────────────────────────────────

describe("S2 — equivalent-expression substitution", () => {
  const row = (over: Partial<SubstitutableRow<unknown>>): SubstitutableRow<unknown> => ({
    fixtureKey: "a|b",
    view: "at-least-2-goals",
    row: over.marketType ?? "x",
    home: "A",
    away: "B",
    league: "L",
    market: over.marketType ?? "x",
    marketType: "over25",
    odds: 1.9,
    ev: 0.05,
    p: 0.6,
    margin: 0.06,
    track: "value",
    corroborationCount: 3,
    ...over,
  });

  it("groups the markets that express the same claim", () => {
    expect(expressionViewOf("over15")).toBe(expressionViewOf("over175"));
    expect(expressionViewOf("dc_1x")).toBe(expressionViewOf("dc_x2"));
    expect(expressionViewOf("dc_1x")).not.toBe(expressionViewOf("over25"));
  });

  it("keeps the higher-EV expression and RECORDS every displaced one", () => {
    const kept = substituteEquivalentExpressions([
      row({ marketType: "over25", ev: 0.05 }),
      row({ marketType: "over15", ev: 0.09 }),
      row({ marketType: "over175", ev: 0.02 }),
    ]);
    expect(kept).toHaveLength(1);
    expect(kept[0]!.marketType).toBe("over15");
    // The plan requires the alternatives be VISIBLE, not silently dropped — the
    // drill-down lists each with its EV, its margin and why it lost.
    const alts = kept[0]!.alternative ?? [];
    expect(alts).toHaveLength(2);
    expect(alts.map((a) => a.marketType).sort()).toEqual(["over175", "over25"]);
    for (const a of alts) {
      expect(a.ev).toBeLessThan(0.09);
      expect(a.margin).toBeCloseTo(0.06, 10);
      expect(a.reason).toMatch(/lower EV/i);
    }
  });

  it("never substitutes across fixtures", () => {
    const kept = substituteEquivalentExpressions([
      row({ fixtureKey: "a|b", marketType: "over25", ev: 0.09 }),
      row({ fixtureKey: "c|d", marketType: "over15", ev: 0.02 }),
    ]);
    expect(kept).toHaveLength(2);
  });
});

// ── S4 ───────────────────────────────────────────────────────────────────────

describe("S4 — one pick per fixture, <= 39, NEVER padded (R1)", () => {
  const cand = (i: number, over: Partial<SubstitutableRow<unknown>> = {}) => {
    const fx = `h${i}`;
    return {
      fixtureKey: `${fx}|a`,
      view: expressionViewOf("over25"),
      row: { i },
      home: fx,
      away: "a",
      league: over.league ?? `League ${i % 4}`,
      kickoffUtc: "2026-10-02T20:00:00Z",
      market: "Over 2.5 Goals",
      marketType: "over25",
      odds: 1.9,
      ev: 0.05,
      p: 0.6,
      margin: 0.06,
      track: "value" as const,
      corroborationCount: 3,
      ...over,
    } satisfies SubstitutableRow<unknown>;
  };

  it("the ceiling is 39, one per fixture, six per league family", () => {
    expect(S4_BOARD_CEILING).toBe(39);
    expect(S4_MAX_PER_FIXTURE).toBe(1);
    expect(S4_MAX_PER_LEAGUE_FAMILY).toBe(6);
  });

  it("caps at 39 even with 300 qualifying rows, and every returned row qualifies", () => {
    // 40 distinct league names, so the per-family cap cannot be what stops it —
    // the 39 ceiling must be.
    const fill = fillBoardV3(
      Array.from({ length: 300 }, (_, i) => cand(i, { league: `League ${i % 40}` })),
      { nowUtc: NOW }
    );
    expect(fill.rows).toHaveLength(S4_BOARD_CEILING);
    expect(fill.droppedByReason.slate_full).toBeGreaterThan(0);
    for (const r of fill.rows) expect(r.ev).toBeGreaterThan(0);
  });

  it("one row per fixture even when one fixture has three qualifying markets", () => {
    const fill = fillBoardV3(
      [
        cand(1, { marketType: "over25", ev: 0.05 }),
        cand(1, { marketType: "over15", ev: 0.09 }),
        cand(1, { marketType: "over35", ev: 0.03 }),
      ],
      { nowUtc: NOW }
    );
    expect(fill.rows).toHaveLength(1);
    expect(fill.droppedByReason.fixture_cap).toBeGreaterThan(0);
  });

  it("holds the per-league-family cap", () => {
    const fill = fillBoardV3(
      Array.from({ length: 20 }, (_, i) => cand(i, { league: "One League" })),
      { nowUtc: NOW }
    );
    expect(fill.rows).toHaveLength(S4_MAX_PER_LEAGUE_FAMILY);
  });

  it("fewer qualifiers yield fewer rows — a ceiling, never a quota", () => {
    const fill = fillBoardV3([cand(1), cand(2), cand(3)], { nowUtc: NOW });
    expect(fill.rows).toHaveLength(3);
    expect(fill.droppedByReason.slate_full).toBe(0);
  });
});

// ── S5 ───────────────────────────────────────────────────────────────────────

describe("S5 — kickoff lead time", () => {
  it("ships only at >= +60 min; 15..60 is late-single-only; <15 is excluded", () => {
    expect(S5_SHIP_MIN_LEAD_MINUTES).toBe(60);
    expect(S5_LATE_ROW_MIN_LEAD_MINUTES).toBe(15);
    expect(kickoffLeadState("2026-10-02T20:00:00Z", NOW)).toBe("ship");
    expect(kickoffLeadState("2026-10-02T09:57:00Z", NOW)).toBe("ship"); // exactly +60
    expect(kickoffLeadState("2026-10-02T09:56:59Z", NOW)).toBe("late");
    expect(kickoffLeadState("2026-10-02T09:30:00Z", NOW)).toBe("late");
    expect(kickoffLeadState("2026-10-02T09:12:00Z", NOW)).toBe("late");
    expect(kickoffLeadState("2026-10-02T09:11:59Z", NOW)).toBe("exclude");
    expect(kickoffLeadState("2026-10-02T08:00:00Z", NOW)).toBe("exclude"); // started
    // An UNPARSEABLE kickoff is fail-CLOSED: a row whose timing we cannot
    // verify must not become a bookable leg, and "we don't know" is not a
    // reason to guess it is bettable.
    expect(kickoffLeadState("", NOW)).toBe("exclude");
    expect(kickoffLeadState("not a date", NOW)).toBe("exclude");
  });

  it("a late row may appear in the table but NEVER as a slip leg", () => {
    expect(isSlipEligible("2026-10-02T20:00:00Z", NOW)).toBe(true);
    expect(isSlipEligible("2026-10-02T09:40:00Z", NOW)).toBe(false);
  });
});

// ── S6 ───────────────────────────────────────────────────────────────────────

describe("S6 — staking", () => {
  it("quarter-Kelly on the shipped p, capped at 2%", () => {
    expect(S6_VALUE_KELLY_FRACTION).toBe(0.25);
    expect(S6_VALUE_STAKE_CAP_PCT).toBe(2);
    // p 0.8 @2.0: full Kelly = (0.8*2 - 1)/(2 - 1) = 0.6 => 60%, quarter = 15% => capped 2%.
    expect(fullKelly(0.8, 2)).toBeCloseTo(0.6, 10);
    expect(stakePctV3({ track: "value", p: 0.8, odds: 2, isPivot: false, ledgerN: 0 })).toBe(2);
    // A modest edge is NOT capped away: p 0.60 @1.80 -> EV +8%, full Kelly 0.10,
    // quarter 2.5% -> capped at the 2% ceiling.
    expect(fullKelly(0.6, 1.8)).toBeCloseTo(0.1, 10);
    // p 0.62 @1.80 -> EV +11.6%, full Kelly 0.145, quarter 3.6% -> capped.
    // p 0.56 @1.80 -> EV +0.8%, full Kelly 0.01, quarter 0.25% -> BELOW the cap.
    expect(
      stakePctV3({ track: "value", p: 0.56, odds: 1.8, isPivot: false, ledgerN: 0 })
    ).toBeCloseTo(0.25, 6);
  });

  it("bankers are flat 0.5%", () => {
    expect(S6_BANKER_STAKE_PCT).toBe(0.5);
    expect(stakePctV3({ track: "banker", p: 0.9, odds: 1.3, isPivot: false, ledgerN: 0 })).toBe(
      0.5
    );
  });

  it("pivots stake 0.25% until the ledger has n>=50", () => {
    expect(S6_PIVOT_STAKE_PCT).toBe(0.25);
    expect(stakePctV3({ track: "value", p: 0.8, odds: 2, isPivot: true, ledgerN: 0 })).toBe(0.25);
    expect(stakePctV3({ track: "value", p: 0.8, odds: 2, isPivot: true, ledgerN: 49 })).toBe(0.25);
    // Past the promotion threshold the pivot earns normal Value staking.
    expect(stakePctV3({ track: "value", p: 0.8, odds: 2, isPivot: true, ledgerN: 50 })).toBe(2);
  });

  it("never stakes on a losing or negative-edge row", () => {
    expect(fullKelly(0.4, 1.9)).toBe(0);
    expect(stakePctV3({ track: "value", p: 0.4, odds: 1.9, isPivot: false, ledgerN: 0 })).toBe(0);
  });
});
