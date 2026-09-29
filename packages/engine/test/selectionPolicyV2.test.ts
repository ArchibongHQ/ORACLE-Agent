import { describe, expect, it } from "vitest";
import {
  buildBoardPolicyCensus,
  isComboRow,
  type PolicyRow,
  parseSelectionV2Mode,
  policyKeyOf,
  policyTierOf,
} from "../src/marketsV3/selectionPolicyV2.js";

function row(overrides: Partial<PolicyRow> = {}): PolicyRow {
  return {
    home: "Alpha",
    away: "Beta",
    league: "Premier League",
    market: "Over 2.5 Goals",
    marketType: "over25",
    modelProb: 0.8,
    ev: 0.05,
    corroborationCount: 4,
    ...overrides,
  };
}

describe("selectionPolicyV2 — EP2-6 (shadow census)", () => {
  it("mode parse: unset/garbage ⇒ safe off; shadow/on honored", () => {
    expect(parseSelectionV2Mode(undefined)).toBe("off");
    expect(parseSelectionV2Mode("bogus")).toBe("off");
    expect(parseSelectionV2Mode("SHADOW")).toBe("shadow");
    expect(parseSelectionV2Mode("on")).toBe("on");
  });

  it("tier bars: A/B/C/null on the pinned bars", () => {
    expect(policyTierOf({ modelProb: 0.8, ev: 0.01, corroborationCount: 3 })).toBe("A");
    expect(policyTierOf({ modelProb: 0.79, ev: 0.05, corroborationCount: 5 })).toBe("B");
    expect(policyTierOf({ modelProb: 0.7, ev: 0.03, corroborationCount: 2 })).toBe("B");
    expect(policyTierOf({ modelProb: 0.45, ev: 0.15, corroborationCount: 2 })).toBe("C");
    expect(policyTierOf({ modelProb: 0.44, ev: 0.5, corroborationCount: 6 })).toBeNull();
    expect(policyTierOf({ modelProb: 0.9, ev: -0.01, corroborationCount: 6 })).toBeNull();
  });

  it("within-tier rank: corroboration desc, then goals-family first, then EV desc", () => {
    const pool = [
      row({
        home: "A1",
        market: "Double Chance 1X",
        marketType: "dc_1x",
        modelProb: 0.82,
        ev: 0.2,
        corroborationCount: 5,
      }),
      row({ home: "A2", marketType: "over25", modelProb: 0.81, ev: 0.01, corroborationCount: 5 }),
      row({ home: "A3", marketType: "over25", modelProb: 0.85, ev: 0.3, corroborationCount: 3 }),
    ];
    const c = buildBoardPolicyCensus(pool, { n: 39 });
    expect(c.boarded).toBe(3);
    // A2 and A1 tie on corr 5 — the goals row boards first despite lower EV.
    expect(c.rows.map((r) => r.key)).toEqual([
      expect.stringContaining("a2"),
      expect.stringContaining("a1"),
      expect.stringContaining("a3"),
    ]);
    expect(c.byTier).toEqual({ A: 3, B: 0, C: 0 });
  });

  it("combo penalty: single-λ outranks a combo at equal keys", () => {
    expect(isComboRow({ marketType: "home_or_over25" })).toBe(true);
    expect(isComboRow({ marketType: "over25" })).toBe(false);
    expect(isComboRow({ marketType: "over25", occamPenalty: 2 })).toBe(true);
    const pool = [
      row({
        home: "C1",
        marketType: "home_or_over25",
        modelProb: 0.8,
        ev: 0.05,
        corroborationCount: 4,
      }),
      row({ home: "C2", marketType: "over25", modelProb: 0.8, ev: 0.05, corroborationCount: 4 }),
    ];
    const c = buildBoardPolicyCensus(pool, { n: 39 });
    expect(c.rows[0]?.key).toContain("c2");
  });

  it("caps: ≤1 per fixture and ≤8 per league family, with named reasons", () => {
    const pool = [
      row({ home: "F1", away: "G1", league: "Premier League", corroborationCount: 5 }),
      row({
        home: "F1",
        away: "G1",
        league: "Premier League",
        market: "BTTS Yes",
        marketType: "btts_yes",
        corroborationCount: 4,
      }),
      ...Array.from({ length: 9 }, (_, i) =>
        row({ home: `H${i}`, away: `K${i}`, league: "Premier League", corroborationCount: 5 })
      ),
    ];
    const c = buildBoardPolicyCensus(pool, { n: 39 });
    expect(c.droppedByReason.fixture_cap).toBe(1);
    expect(c.byLeagueFamily["Premier League"]).toBe(8);
    expect(c.droppedByReason.league_family_cap).toBe(2);
    // Census reconciles: seen = boarded + Σ dropped.
    const droppedTotal = Object.values(c.droppedByReason).reduce((a, b) => a + b, 0);
    expect(c.seen).toBe(c.boarded + droppedTotal);
  });

  it("outlier-affected rows need ≥4 corroborations", () => {
    const pool = [
      row({ home: "O1", away: "P1", eventId: "ev1", corroborationCount: 3 }),
      row({ home: "O2", away: "P2", eventId: "ev2", corroborationCount: 4 }),
    ];
    const c = buildBoardPolicyCensus(pool, { n: 39, outlierScreenKeys: ["ev1", "ev2"] });
    expect(c.boarded).toBe(1);
    expect(c.rows[0]?.key).toBe("id:ev2");
    expect(c.droppedByReason.corr_below_cap_outlier).toBe(1);
    expect(c.droppedByCorr).toBe(1);
  });

  it("N is a ceiling: fills to N then slate_full, never pads", () => {
    const pool = [row({ home: "N1" }), row({ home: "N2" })];
    const c = buildBoardPolicyCensus(pool, { n: 1 });
    expect(c.boarded).toBe(1);
    expect(c.droppedByReason.slate_full).toBe(1);
    const thin = buildBoardPolicyCensus([], { n: 39 });
    expect(thin.boarded).toBe(0);
  });

  it("goalsShare measures the goals-family fraction of the shadow board", () => {
    const pool = [
      row({ home: "G1", marketType: "over25", corroborationCount: 4 }),
      row({ home: "G2", marketType: "dc_1x", modelProb: 0.8, ev: 0.05, corroborationCount: 4 }),
    ];
    const c = buildBoardPolicyCensus(pool, { n: 39 });
    expect(c.boarded).toBe(2);
    expect(c.goalsShare).toBe(0.5);
  });

  it("on-path mapping is total: every census row maps back onto the pool", () => {
    // Tricky identities: punctuation/case variants, eventId vs name keys.
    const pool = [
      row({ home: "FC St. Pauli", away: "Hamburger SV", market: "Over 2.5 Goals" }),
      row({
        home: "FC St. Pauli",
        away: "Hamburger SV",
        market: "BTTS Yes",
        marketType: "btts_yes",
      }),
      row({
        home: "Maccabi Bney Reine",
        away: "Hapoel Ra`anana FC",
        eventId: "sr:match:1",
        corroborationCount: 5,
      }),
      row({
        home: "UPPER",
        away: "lower",
        market: "Over 1.5 Goals",
        marketType: "over15",
        modelProb: 0.85,
        ev: 0.04,
        corroborationCount: 5,
      }),
    ];
    const c = buildBoardPolicyCensus(pool, { n: 39, mode: "on" });
    const poolByKey = new Map(pool.map((r) => [`${policyKeyOf(r)}|${r.market}`, r]));
    expect(c.rows.length).toBeGreaterThan(0);
    for (const cr of c.rows) {
      expect(poolByKey.has(`${cr.key}|${cr.market}`)).toBe(true);
    }
    // No two census rows collide on the same pool key (no double-boarding).
    const keys = c.rows.map((cr) => `${cr.key}|${cr.market}`);
    expect(new Set(keys).size).toBe(keys.length);
  });
});
