/** [2026-09-19 tally-supremacy selection]
 *  Locks the new slate contract: every candidate is ranked by its fixture's
 *  OWN verified indicator count FIRST (tallyScore), the old evidence keys win
 *  only among near-equal tallies, and a candidate with no verified indicators
 *  (tallyScore < 1) never boards — no filler padding. Synthetic rows WITHOUT
 *  a tally keep the old behaviour (fail-open), so every other suite stays
 *  green unchanged. */
import { describe, expect, it } from "vitest";
import { type OracleBetCandidate, selectLumpedSlate } from "../src/index.js";

function mk(overrides: Partial<OracleBetCandidate> = {}): OracleBetCandidate {
  return {
    home: "T1",
    away: "T2",
    league: "Premier League",
    kickoffUtc: "2026-09-19T19:00:00Z",
    market: "Over 2.5",
    marketType: "over25",
    bookOdds: 1.9,
    modelProb: 0.62,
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

describe("tally-supremacy slate rank", () => {
  it("a higher tallyScore outranks a higher-EV rival (EV is a tiebreak)", () => {
    const deduped = [
      mk({ home: "EV", away: "A", ev: 0.2, edge: 0.2, tallyScore: 1.0 }),
      mk({ home: "TL", away: "B", ev: 0.01, edge: 0.01, tallyScore: 4.5 }),
    ];
    const { selected } = selectLumpedSlate(deduped, 50);
    expect(selected[0]?.home).toBe("TL");
  });

  it("equal tallies fall back to the old evidence keys (higher edge wins)", () => {
    const deduped = [
      mk({ home: "LO", away: "A", ev: 0.01, edge: 0.01, tallyScore: 3.0 }),
      mk({ home: "HI", away: "B", ev: 0.2, edge: 0.2, tallyScore: 3.0 }),
    ];
    const { selected } = selectLumpedSlate(deduped, 50);
    expect(selected[0]?.home).toBe("HI");
  });

  it("primary tier boards first; a sub-1 tally only REFILLS, and zero tally never boards", () => {
    // [2026-09-22 N6 fix — owner call "flip everything"] AMENDED CONTRACT.
    // The tally bar (tallyScore >= 1) is still the PRIMARY law and its rows
    // always board first. What changed: a slate the primary tier cannot fill is
    // now refilled from rows that clear the VL floors AND
    // VL.slateComplementMinTally (0.5), so the owner's 50-fixture law is no
    // longer silently broken (the 2026-09-22 card shipped 5 of 81). A row with
    // no verified indicator at all (tally 0) still never boards.
    const deduped = [
      mk({ home: "ZERO", away: "A", tallyScore: 0 }),
      mk({ home: "THIN", away: "B", tallyScore: 0.9 }),
      mk({ home: "GOOD", away: "C", tallyScore: 1.0 }),
      mk({ home: "LEG", away: "D" /* no tally: legacy fail-open */ }),
    ];
    const { selected, selectedFixtures, funnel } = selectLumpedSlate(deduped, 50);
    const homes = selected.map((s) => s.home);
    expect(homes).not.toContain("ZERO");
    expect(homes).toEqual(expect.arrayContaining(["GOOD", "LEG"]));
    expect(homes).toContain("THIN");
    expect(homes[0]).toBe("GOOD"); // primary tier leads; refill rows trail
    const thin = selected.find((s) => s.home === "THIN");
    expect(thin?.slateComplement).toBe(true);
    expect(thin?.dataSupport).toBe(false); // honest: not every indicator fired
    expect(selected.find((s) => s.home === "GOOD")?.slateComplement).toBeUndefined();
    expect(funnel.complementEligible).toBe(1);
    expect(funnel.complementUsed).toBe(1);
    expect(funnel.filled).toBe(selected.length);
    expect(selectedFixtures.size).toBe(selected.length);
  });

  it("complementMinTally:1 restores the pre-fix slate (primary tier only, no refill)", () => {
    const deduped = [
      mk({ home: "ZERO", away: "A", tallyScore: 0 }),
      mk({ home: "THIN", away: "B", tallyScore: 0.9 }),
      mk({ home: "GOOD", away: "C", tallyScore: 1.0 }),
      mk({ home: "LEG", away: "D" /* no tally: legacy fail-open */ }),
    ];
    const { selected, funnel } = selectLumpedSlate(deduped, 50, { complementMinTally: 1 });
    const homes = selected.map((s) => s.home);
    expect(homes).not.toContain("ZERO");
    expect(homes).not.toContain("THIN");
    expect(homes).toEqual(expect.arrayContaining(["GOOD", "LEG"]));
    expect(funnel.complementEligible).toBe(0);
    expect(funnel.complementUsed).toBe(0);
  });
});
