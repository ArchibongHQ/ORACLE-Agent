import { describe, expect, it } from "vitest";
import {
  buildExtraTickets,
  buildShadowSlip,
  buildSlipTicketPicks,
  parseSlipPolicyMode,
  type SlipRow,
} from "../src/slipPolicy.js";

function row(overrides: Partial<SlipRow> = {}): SlipRow {
  return {
    home: "Alpha",
    away: "Beta",
    market: "Over 1.5 Goals",
    marketType: "over15",
    odds: 1.22,
    bookOdds: 1.22,
    modelProb: 0.85,
    corroborationCount: 4,
    varianceBand: "low",
    stakePct: 1.0,
    stillToPlay: true,
    ...overrides,
  };
}

describe("slipPolicy — EP2-8 (shadow)", () => {
  it("mode parse: unset/garbage ⇒ safe off; shadow/on honored", () => {
    expect(parseSlipPolicyMode(undefined)).toBe("off");
    expect(parseSlipPolicyMode("bogus")).toBe("off");
    expect(parseSlipPolicyMode("SHADOW")).toBe("shadow");
    expect(parseSlipPolicyMode("on")).toBe("on");
  });

  it("builds a singles layer plus ≤4-leg builders on distinct fixtures", () => {
    const rows = [
      row({ home: "A1", away: "B1", corroborationCount: 6 }),
      row({ home: "A2", away: "B2", corroborationCount: 5 }),
      row({
        home: "A3",
        away: "B3",
        marketType: "over25",
        market: "Over 2.5 Goals",
        odds: 2.1,
        bookOdds: 2.1,
        corroborationCount: 5,
      }),
      row({
        home: "A4",
        away: "B4",
        marketType: "over25",
        market: "Over 2.5 Goals",
        odds: 1.9,
        bookOdds: 1.9,
        corroborationCount: 4,
      }),
      row({
        home: "A5",
        away: "B5",
        marketType: "dc_1x",
        market: "Double Chance 1X",
        odds: 1.4,
        bookOdds: 1.4,
        corroborationCount: 3,
      }),
      row({
        home: "A6",
        away: "B6",
        marketType: "over25",
        market: "Over 2.5 Goals",
        odds: 2.4,
        bookOdds: 2.4,
        corroborationCount: 3,
      }),
      row({
        home: "A7",
        away: "B7",
        marketType: "btts_yes",
        market: "BTTS Yes",
        odds: 1.8,
        bookOdds: 1.8,
        corroborationCount: 2,
      }),
    ];
    const s = buildShadowSlip(rows);
    expect(s.refused).toBeUndefined();
    expect(s.singles).toHaveLength(2);
    expect(s.builders.length).toBeGreaterThanOrEqual(1);
    for (const bl of s.builders) {
      expect(bl.length).toBeGreaterThanOrEqual(2);
      expect(bl.length).toBeLessThanOrEqual(4);
    }
    const fxs = [...s.singles.map((l) => l.fixture), ...s.builders.flat().map((l) => l.fixture)];
    expect(new Set(fxs).size).toBe(fxs.length);
    expect(s.flatFractionPct).toBe(2);
  });

  it("never slips an Under, a kicked-off row, or a tail-guarded row", () => {
    const rows = [
      row({ home: "S1", away: "T1", corroborationCount: 6 }),
      row({ home: "S2", away: "T2", corroborationCount: 5 }),
      row({
        home: "U1",
        away: "V1",
        marketType: "under25",
        market: "Under 2.5 Goals",
        odds: 1.9,
        bookOdds: 1.9,
        corroborationCount: 9,
      }),
      row({
        home: "K1",
        away: "L1",
        marketType: "over25",
        market: "Over 2.5 Goals",
        odds: 2.0,
        bookOdds: 2.0,
        corroborationCount: 9,
        stillToPlay: false,
      }),
      row({
        home: "G1",
        away: "H1",
        marketType: "over25",
        market: "Over 2.5 Goals",
        odds: 2.0,
        bookOdds: 2.0,
        corroborationCount: 9,
        tailGuarded: true,
      }),
    ];
    const s = buildShadowSlip(rows);
    const fxs = [...s.singles.map((l) => l.fixture), ...s.builders.flat().map((l) => l.fixture)];
    expect(fxs.some((f) => f.startsWith("U1"))).toBe(false);
    expect(fxs.some((f) => f.startsWith("K1"))).toBe(false);
    expect(fxs.some((f) => f.startsWith("G1"))).toBe(false);
  });

  it("refuses with a stated reason when fewer than 2 singles qualify", () => {
    const s = buildShadowSlip([row({ home: "Lone", away: "Wolf" })]);
    expect(s.singles).toEqual([]);
    expect(s.builders).toEqual([]);
    expect(s.refused).toContain("only 1 qualifying");
  });

  it("is deterministic: same rows ⇒ same slip", () => {
    const rows = [row({ home: "D1", away: "E1" }), row({ home: "D2", away: "E2" })];
    expect(buildShadowSlip(rows)).toEqual(buildShadowSlip(rows));
  });

  it("carries the arbitrated flat fraction (D4 — montecarlo 2026-09-29 ⇒ flat 2%)", () => {
    const s = buildShadowSlip([row({ home: "F1", away: "G1" }), row({ home: "F2", away: "G2" })]);
    expect(s.flatFractionPct).toBe(2);
    const refused = buildShadowSlip([row({ home: "Lone", away: "Wolf" })]);
    expect(refused.flatFractionPct).toBe(2);
  });

  it("legs carry league/kickoff/modelProb for ticket booking", () => {
    const s = buildShadowSlip([
      row({ home: "L1", away: "M1", league: "Premier League", kickoffUtc: "2026-09-28T15:00:00Z" }),
      row({ home: "L2", away: "M2", league: "La Liga" }),
    ]);
    expect(s.singles[0]?.league).toBe("Premier League");
    expect(s.singles[0]?.kickoffUtc).toBe("2026-09-28T15:00:00Z");
    expect(s.singles[0]?.modelProb).toBe(0.85);
  });

  it("buildSlipTicketPicks: singles ride flat, builders ride engine stake, banned never books", () => {
    const s = buildShadowSlip([
      row({ home: "T1", away: "U1", league: "Premier League", stakePct: 1.5 }),
      row({ home: "T2", away: "U2", league: "La Liga", stakePct: 0.75 }),
    ]);
    const byKey = new Map<string, string>([
      ["t1|u1", "ev-ban"],
      ["t2|u2", "ev-ok"],
    ]);
    const banned = (id: string): boolean => id === "ev-ban";
    const singles = buildSlipTicketPicks(s.singles, byKey, banned, 2, true);
    // T1 resolves to a banned event ⇒ unmatched, never booked.
    expect(singles.picks).toHaveLength(1);
    expect(singles.picks[0]?.home).toBe("T2");
    expect(singles.picks[0]?.stakePct).toBe(2);
    expect(singles.picks[0]?.eventId).toBe("ev-ok");
    expect(singles.unmatchedLegs).toBe(1);
    const builders = buildSlipTicketPicks(s.singles.slice(1), byKey, banned, 2, false);
    expect(builders.picks[0]?.stakePct).toBe(0.75);
    expect(builders.picks[0]?.confidence).toBe(0.85);
  });

  it("buildExtraTickets: full board covers every bookable row; mega = singles + builders, no dupes", () => {
    const rows = [
      row({ home: "A1", away: "B1", corroborationCount: 6 }),
      row({ home: "A2", away: "B2", corroborationCount: 5 }),
      row({
        home: "A3",
        away: "B3",
        marketType: "over25",
        market: "Over 2.5 Goals",
        odds: 2.1,
        bookOdds: 2.1,
        corroborationCount: 5,
      }),
      row({
        home: "A4",
        away: "B4",
        marketType: "over25",
        market: "Over 2.5 Goals",
        odds: 1.9,
        bookOdds: 1.9,
        corroborationCount: 4,
      }),
      row({
        home: "A5",
        away: "B5",
        marketType: "dc_1x",
        market: "Double Chance 1X",
        odds: 1.4,
        bookOdds: 1.4,
        corroborationCount: 3,
      }),
      row({
        home: "A6",
        away: "B6",
        marketType: "over25",
        market: "Over 2.5 Goals",
        odds: 2.4,
        bookOdds: 2.4,
        corroborationCount: 3,
      }),
    ];
    const s = buildShadowSlip(rows);
    expect(s.refused).toBeUndefined();
    const extras = buildExtraTickets(rows, s);
    expect(extras).toHaveLength(2);
    const [full, mega] = extras;
    expect(full?.legs).toHaveLength(6);
    expect(full?.label).toContain("Full board (6 legs,");
    expect(full?.combinedOdds).toBeGreaterThan(1);
    expect(mega?.legs).toHaveLength(s.singles.length + s.builders.flat().length);
    expect(mega?.label).toContain("Mega-combo");
    expect(mega?.label).toContain("not the policy ticket");
    const fxs = (mega?.legs ?? []).map((l) => l.fixture);
    expect(new Set(fxs).size).toBe(fxs.length);
  });

  it("buildExtraTickets: refused slip yields full-board-only honesty (no mega on nothing)", () => {
    const rows = [row({ home: "Lone", away: "Wolf" })];
    const s = buildShadowSlip(rows);
    expect(s.refused).toBeDefined();
    const extras = buildExtraTickets(rows, s);
    expect(extras).toHaveLength(1);
    expect(extras[0]?.label).toContain("Full board");
  });

  it("buildExtraTickets: empty board yields nothing, never an empty ticket", () => {
    const s = buildShadowSlip([]);
    expect(buildExtraTickets([], s)).toEqual([]);
  });
});
