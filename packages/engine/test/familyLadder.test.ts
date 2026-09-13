/** [2026-09-13 E3 — v3 F-7] Family-fallback ladder tests.
 *
 * Table-driven per the E3 spec, bars taken verbatim from the frozen v3 prompt
 * (F-7 + H + CORNERS bullet 4 + J.5): GOALS G≥4 (T1/T2) or G≥3+corr (T3,
 * min-stake); SUPPRESSION any-two + priced line/pivot; HT all-three (INEL
 * never seats); CORNERS all-three + priced rows (Niger Tornadoes precedent);
 * DIRECTIONAL half-stake; PASS below-bar-never-ships. The trail grammar is
 * pinned exactly — it is the B2 oracle's inline provenance format.
 */
import { describe, expect, it } from "vitest";
import { familyLadder, LADDER_ORDER } from "../src/marketsV3/familyLadder.js";

describe("[E3 / v3 F-7] familyLadder — descent + trail", () => {
  it.each([
    {
      name: "(G6, T1) → GOALS at full stake",
      input: {
        goals: 6,
        ht: 1,
        corners: 3,
        suppression: 0,
        tier: 1,
        corroboration: false,
        pricedRows: 5,
      },
      family: "GOALS",
      trail: "G6→goals",
      stake: "full",
    },
    {
      name: "(G3.5 fail, H1, C3+priced) → CORNERS + trail records the descent",
      input: {
        goals: 3.5,
        ht: 1,
        corners: 3,
        suppression: 0,
        tier: 1,
        corroboration: false,
        pricedRows: 2,
      },
      family: "CORNERS",
      trail: "G3.5↓H1↓C3+priced→corners",
      stake: "min",
    },
    {
      name: "(G2, H1, C1, supp2+priced) → SUPPRESSION",
      input: {
        goals: 2,
        ht: 1,
        corners: 1,
        suppression: 2,
        tier: 2,
        corroboration: false,
        pricedRows: 3,
      },
      family: "SUPPRESSION",
      trail: "G2↓S2+priced→suppression",
      stake: "full",
    },
    {
      name: "(all fail, zero evidence) → PASS — never a below-bar pick",
      input: {
        goals: 0,
        ht: 0,
        corners: 0,
        suppression: 0,
        tier: 4,
        corroboration: false,
        pricedRows: 0,
      },
      family: "PASS",
      trail: "→pass",
      stake: "min",
    },
    {
      name: "Niger Tornadoes precedent: C3 + zero priced rows ⇒ descended past CORNERS → PASS",
      input: {
        goals: 0,
        ht: 0,
        corners: 3,
        suppression: 2,
        tier: 3,
        corroboration: false,
        pricedRows: 0,
        htIneligible: true,
      },
      family: "PASS",
      trail: "S2!priced↓H-INEL↓C3!priced→pass",
      stake: "min",
    },
    {
      name: "fractional G3.5 satisfies the ≥3 arm at T3 WITH corroboration (min-stake)",
      input: {
        goals: 3.5,
        ht: 0,
        corners: 0,
        suppression: 0,
        tier: 3,
        corroboration: true,
        pricedRows: 0,
      },
      family: "GOALS",
      trail: "G3.5→goals",
      stake: "min",
    },
    {
      name: "G4 at T3 WITHOUT corroboration does NOT seat goals (≥4 arm is T1/T2 only)",
      input: {
        goals: 4,
        ht: 2,
        corners: 2,
        suppression: 0,
        tier: 3,
        corroboration: false,
        pricedRows: 5,
      },
      family: "PASS",
      trail: "G4↓H2↓C2→pass",
      stake: "min",
    },
    {
      name: "H3 seats HT once goals and suppression miss",
      input: {
        goals: 2,
        ht: 3,
        corners: 1,
        suppression: 1,
        tier: 2,
        corroboration: false,
        pricedRows: 0,
      },
      family: "HT",
      trail: "G2↓S1↓H3→ht",
      stake: "full",
    },
    {
      name: "H-INEL overrides a numeric H3 — HT can never seat on ineligible rates",
      input: {
        goals: 0,
        ht: 3,
        corners: 0,
        suppression: 0,
        tier: 2,
        corroboration: false,
        pricedRows: 0,
        htIneligible: true,
      },
      family: "PASS",
      trail: "H-INEL→pass",
      stake: "min",
    },
    {
      name: "directional evidence seats the half-stake fallback rung (J.5)",
      input: {
        goals: 2,
        ht: 1,
        corners: 1,
        suppression: 0,
        tier: 2,
        corroboration: false,
        pricedRows: 0,
        directional: 2,
      },
      family: "DIRECTIONAL",
      trail: "G2↓H1↓C1↓D2→directional(half)",
      stake: "half",
    },
  ])("$name", ({ input, family, trail, stake }) => {
    const r = familyLadder(input);
    expect(r.family).toBe(family);
    expect(r.descentTrail).toBe(trail);
    expect(r.stakeTier).toBe(stake);
    // Full audit: evaluation stops at the FIRST passing rung (that IS tally
    // supremacy), so the evaluated families are a prefix of the frozen
    // descent order, every rung carries a reason, and the seated rung is the
    // final one evaluated (PASS is appended as the terminal rung).
    const evaluated = r.rungs.map((rung) => rung.family);
    const last = evaluated[evaluated.length - 1]!;
    expect(last).toBe(r.family === "PASS" ? "PASS" : r.family);
    expect(r.rungs.every((rung) => rung.reason.length > 0)).toBe(true);
    const walk = evaluated.filter((f) => f !== "PASS");
    for (let i = 1; i < walk.length; i++) {
      expect(LADDER_ORDER.indexOf(walk[i]!)).toBeGreaterThan(LADDER_ORDER.indexOf(walk[i - 1]!));
    }
  });

  it("LADDER_ORDER is the exact frozen F-7 descent", () => {
    expect(LADDER_ORDER).toEqual(["GOALS", "SUPPRESSION", "HT", "CORNERS", "DIRECTIONAL"]);
  });

  it("never throws on hostile inputs (NaN counts degrade to 0, tier to 5)", () => {
    const r = familyLadder({
      goals: Number.NaN,
      ht: Number.POSITIVE_INFINITY,
      corners: -1,
      suppression: "2" as unknown as number,
      tier: Number.NaN,
      corroboration: false,
      pricedRows: Number.NaN,
    });
    expect(r.family).toBe("PASS");
    expect(r.descentTrail).toBe("→pass");
  });
});
