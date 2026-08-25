/** Unit tests for packages/engine/src/marketsV3/oracleBetMarketEngine.ts — the BTB §26
 *  Absolute Selection Rule builder. Pure math: no engine runs, no network, no storage.
 *
 *  Pins:
 *  - BEST BET ranks by risk-adjusted EV (never model probability — BTB §27).
 *  - BEST ALTERNATIVE comes from a DIFFERENT market family than BEST BET.
 *  - AH / Asian-total slots resolve only from qualifying rows in that family; null otherwise
 *    (never fabricated — BTB §24).
 *  - Gated rows (gatePass=false) are never selectable anywhere.
 *  - AVOID is the highest-model-probability row that FAILED the value test (BTB §27/§32-H).
 *  - NO BET when nothing qualifies (BTB §31); deterministic tie-breaks (EV → DQS → mp).
 */
import { describe, expect, it } from "vitest";
import {
  type AbsoluteSelectionRow,
  buildAbsoluteSelection,
  familyOfMarketType,
  toAbsoluteSelectionRows,
} from "../src/marketsV3/oracleBetMarketEngine.js";

function row(over: Partial<AbsoluteSelectionRow>): AbsoluteSelectionRow {
  return {
    id: "H|A|market",
    label: "Under 2.5",
    family: "goals-ou",
    modelProb: 0.6,
    odds: 2.0,
    ev: 0.05,
    dqs: 80,
    ...over,
  };
}

describe("familyOfMarketType", () => {
  it("maps v3 MarketType strings to canonical families", () => {
    expect(familyOfMarketType("ah_away_plus05")).toBe("asian-handicap");
    expect(familyOfMarketType("ah_home_minus1")).toBe("asian-handicap");
    expect(familyOfMarketType("under25")).toBe("goals-ou");
    expect(familyOfMarketType("over35")).toBe("goals-ou");
    expect(familyOfMarketType("btts_no")).toBe("btts");
    expect(familyOfMarketType("team_home_over15")).toBe("team-total");
    expect(familyOfMarketType("htft_draw_home")).toBe("derivative");
    expect(familyOfMarketType("home_or_over25")).toBe("derivative");
    expect(familyOfMarketType("dc_1x")).toBe("double-chance");
    expect(familyOfMarketType("dnb_home")).toBe("dnb");
    expect(familyOfMarketType("match_result")).toBe("result");
    expect(familyOfMarketType("1x2")).toBe("result");
    expect(familyOfMarketType("asian_total_under_30")).toBe("asian-total");
  });
});

describe("toAbsoluteSelectionRows", () => {
  it("adapts OracleBetCandidate-shaped rows with stable ids and mapped families", () => {
    const rows = toAbsoluteSelectionRows([
      {
        home: "Arsenal",
        away: "Chelsea",
        market: "AH Arsenal -0.5",
        marketType: "ah_home_minus05",
        modelProb: 0.55,
        bookOdds: 1.95,
        ev: 0.07,
        dqs: 85,
        gem: false,
        gatePass: true,
      },
    ]);
    expect(rows[0]!.id).toBe("Arsenal|Chelsea|AH Arsenal -0.5");
    expect(rows[0]!.family).toBe("asian-handicap");
    expect(rows[0]!.ev).toBeCloseTo(0.07);
  });
});

describe("buildAbsoluteSelection", () => {
  it("ranks BEST BET by risk-adjusted EV, not by probability (BTB §27)", () => {
    const highProbNoValue = row({
      id: "r1",
      label: "Home Win",
      family: "result",
      modelProb: 0.75,
      odds: 1.3,
      ev: -0.025,
    });
    const lowerProbRealValue = row({
      id: "r2",
      label: "Away +0.5",
      family: "asian-handicap",
      modelProb: 0.58,
      odds: 1.9,
      ev: 0.102,
    });
    const sel = buildAbsoluteSelection([highProbNoValue, lowerProbRealValue]);
    expect(sel.bestBet!.row.id).toBe("r2");
    expect(sel.noBet).toBe(false);
    expect(sel.verdict).toMatch(/BEST BET: Away \+0\.5 @ 1\.90/);
  });

  it("picks BEST ALTERNATIVE from a different family than BEST BET", () => {
    const best = row({ id: "a", label: "Under 2.5", family: "goals-ou", ev: 0.09 });
    const sameFamily = row({ id: "b", label: "Under 3.0", family: "goals-ou", ev: 0.08 });
    const otherFamily = row({
      id: "c",
      label: "BTTS No",
      family: "btts",
      ev: 0.06,
    });
    const sel = buildAbsoluteSelection([best, sameFamily, otherFamily]);
    expect(sel.bestBet!.row.id).toBe("a");
    expect(sel.bestAlternative!.row.id).toBe("c");
  });

  it("resolves AH and Asian-total slots only when such qualifying rows exist (never fabricated)", () => {
    const goalsOnly = [
      row({ id: "g1", label: "Over 2.5", family: "goals-ou", ev: 0.04 }),
      row({ id: "g2", label: "Over 1.5", family: "goals-ou", ev: 0.03 }),
    ];
    const sel = buildAbsoluteSelection(goalsOnly);
    expect(sel.bestBet!.row.id).toBe("g1");
    expect(sel.bestAsianHandicap).toBeNull();
    expect(sel.bestAsianTotal).toBeNull();
    expect(sel.bestGem).toBeNull();
  });

  it("surfaces the best qualifying AH and Asian-total rows when present", () => {
    const sel = buildAbsoluteSelection([
      row({
        id: "ah1",
        label: "Home -0.25",
        family: "asian-handicap",
        ev: 0.05,
      }),
      row({
        id: "ah2",
        label: "Home 0",
        family: "asian-handicap",
        ev: 0.07,
      }),
      row({
        id: "at1",
        label: "Asian Total Under 3.0",
        family: "asian-total",
        ev: 0.06,
      }),
    ]);
    expect(sel.bestBet!.row.id).toBe("ah2");
    expect(sel.bestAsianHandicap!.row.id).toBe("ah2");
    expect(sel.bestAsianTotal!.row.id).toBe("at1");
  });

  it("never selects a gate-failed row into any slot", () => {
    const gated = row({
      id: "bad",
      label: "Over 3.5",
      ev: 0.5,
      gatePass: false,
    });
    const ok = row({ id: "good", label: "Under 2.5", ev: 0.04 });
    const sel = buildAbsoluteSelection([gated, ok]);
    expect(sel.bestBet!.row.id).toBe("good");
    // The gated row is rejected, so it can only ever appear as AVOID material.
    expect(sel.avoid!.row.id).toBe("bad");
  });

  it("AVOID is the highest-probability row that fails the value test (BTB §32-H)", () => {
    const tempting = row({
      id: "trap",
      label: "Home Win",
      family: "result",
      modelProb: 0.8,
      odds: 1.2,
      ev: -0.04,
    });
    const boring = row({
      id: "meh",
      label: "Over 4.5",
      family: "goals-ou",
      modelProb: 0.15,
      odds: 9,
      ev: -0.3,
    });
    const sel = buildAbsoluteSelection([tempting, boring]);
    expect(sel.avoid!.row.id).toBe("trap");
    expect(sel.avoid!.reason).toMatch(/fails the value test/);
  });

  it("returns NO BET when nothing qualifies (BTB §31)", () => {
    const sel = buildAbsoluteSelection([row({ id: "n1", ev: -0.02 }), row({ id: "n2", ev: 0 })]);
    expect(sel.noBet).toBe(true);
    expect(sel.bestBet).toBeNull();
    expect(sel.bestAlternative).toBeNull();
    expect(sel.verdict).toMatch(/NO BET/);
  });

  it("honours minEv and minDqs floors", () => {
    const thin = row({ id: "thin", ev: 0.03, dqs: 40 });
    const solid = row({ id: "solid", ev: 0.02, dqs: 90 });
    const sel = buildAbsoluteSelection([thin, solid], { minDqs: 60 });
    expect(sel.bestBet!.row.id).toBe("solid");
    expect(sel.avoid!.row.id).toBe("thin");
    const strict = buildAbsoluteSelection([thin], { minEv: 0.05 });
    expect(strict.noBet).toBe(true);
  });

  it("breaks EV ties deterministically by DQS then model probability", () => {
    const a = row({ id: "tieA", ev: 0.05, dqs: 70, modelProb: 0.6 });
    const b = row({ id: "tieB", ev: 0.05, dqs: 85, modelProb: 0.55 });
    const selA = buildAbsoluteSelection([a, b]);
    const selB = buildAbsoluteSelection([b, a]); // order must not matter
    expect(selA.bestBet!.row.id).toBe("tieB");
    expect(selB.bestBet!.row.id).toBe("tieB");
  });

  it("flags detector-approved gems in BEST GEM only", () => {
    const gem = row({
      id: "gem",
      label: "Team Under 1.5",
      family: "team-total",
      ev: 0.06,
      gem: true,
    });
    const plain = row({ id: "plain", ev: 0.08 });
    const sel = buildAbsoluteSelection([plain, gem]);
    expect(sel.bestBet!.row.id).toBe("plain");
    expect(sel.bestGem!.row.id).toBe("gem");
  });
});
