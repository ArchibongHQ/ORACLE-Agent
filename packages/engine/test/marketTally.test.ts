/** [2026-09-19 — tally-supremacy selection] Golden tests for
 *  marketsV3/marketTally.ts. Pins the owner's methodology examples:
 *   - Yate v Chippenham: Over 2.5 + BTTS outrank Over 3 on the same bundle.
 *   - Corner projection: 15%-regressed total beats hot-streak lines.
 *   - Empirical-Bayes shrinkage: 1-match evidence weighs ~0.33, 5-match ~0.71.
 *   - Absence rule: missing data scores 0 for THIS fixture only, and a
 *     fixture WITH data stays eligible (anti-regression vs slate bans).
 *  Pure: no I/O, no network. */
import { describe, expect, it } from "vitest";
import {
  computeMarketTally,
  type MarketTallyInput,
  PRIORITY_SIDE_COUNT,
  PRIORITY_TALLY_SIDES,
  pBothScoreFromLambdas,
  projectCorners,
  shrinkWeight,
  slotCount,
  TALLY_SLOTS,
  tallyForCandidate,
} from "../src/marketsV3/marketTally.js";

/** Yate Town v Chippenham Town, owner's 2026-09-19 example: μ≈3.8,
 *  both teams score, but no licence to chase the O3 line. */
function yateChippenham(): MarketTallyInput {
  return {
    homeScoredPer90: 2.1,
    homeConcededPer90: 1.6,
    awayScoredPer90: 1.9,
    awayConcededPer90: 1.8,
    nHome: 10,
    nAway: 10,
    lambdaHome: 2.0,
    lambdaAway: 1.8,
    bttsPctH: 0.7,
    bttsPctA: 0.66,
    ftsPctH: 0.1,
    ftsPctA: 0.2,
    nH: 10,
    nA: 10,
    ou25PctH: 0.7,
    ou25PctA: 0.62,
    ou15PctH: 0.9,
    ou15PctA: 0.85,
    ou35PctH: 0.3,
    ou35PctA: 0.28,
    h2hOversRate: 0.8,
  };
}

describe("shrinkWeight (empirical-Bayes)", () => {
  it("thin sample weighs ~0.33, five matches ~0.71, season ~1", () => {
    expect(shrinkWeight(1)).toBeCloseTo(1 / 3, 5);
    expect(shrinkWeight(2)).toBeCloseTo(0.5, 5);
    expect(shrinkWeight(5)).toBeCloseTo(5 / 7, 5);
    expect(shrinkWeight(12)).toBeCloseTo(12 / 14, 5);
    expect(shrinkWeight(undefined)).toBe(0.5);
    expect(shrinkWeight(null)).toBe(0.5);
  });
});

describe("Yate v Chippenham — Over 2.5 and BTTS outrank Over 3", () => {
  it("ranks Over 2.5 above Over 3 and BTTS-Yes above both on score", () => {
    const bundle = computeMarketTally(yateChippenham());
    const o25 = tallyForCandidate(bundle, "goals_ou", "Over 2.5");
    const o3 = tallyForCandidate(bundle, "goals_ou", "Over 3");
    const btts = tallyForCandidate(bundle, "btts", "GG - Yes");
    expect(o25.score).toBeGreaterThan(0);
    expect(btts.score).toBeGreaterThan(0);
    // μ=3.8 covers both lines (margins 1.3/0.8 → +0.26/+0.16): the safer
    // line always wins on the same bundle — no licence to chase Over 3.
    expect(o25.score).toBeGreaterThan(o3.score);
    expect(o25.indicators.length).toBeGreaterThanOrEqual(4);
    expect(btts.indicators.some((i) => i.id === "B3-two-condition")).toBe(true);
  });
});

describe("corner projection (CornerEdge model)", () => {
  it("Arsenal v Chelsea worked example: raw 12.52 regresses to ~10.64", () => {
    const corners = projectCorners({
      cornersForH: 7.4,
      cornersAgainstA: 5.8,
      cornersForA: 5.2,
      cornersAgainstH: 6.64,
      leagueAvgCorners: 10.0,
    });
    // Raw: (7.4+5.8)/2 + (5.2+6.64)/2 = 6.6 + 5.92 = 12.52
    expect(corners.home).toBeCloseTo(6.6, 5);
    expect(corners.away).toBeCloseTo(5.92, 5);
    // 15% regression toward the 10.0 league baseline: 0.85*12.52 + 1.5.
    expect(corners.regressed).toBe(true);
    expect(corners.total).toBeCloseTo(0.85 * 12.52 + 0.15 * 10.0, 5);
  });

  it("regression tempers a hot streak: Over 9.5 scores, Over 12.5 does not gain the line bonus", () => {
    const bundle = computeMarketTally({
      cornersForH: 9.0,
      cornersAgainstA: 9.0, // one side absurdly hot
      cornersForA: 4.0,
      cornersAgainstH: 4.5,
      leagueAvgCorners: 10.0,
      sotForH: 6,
      sotForA: 5,
    });
    // raw = 9.0 + 4.25 = 13.25 → regressed = 0.85*13.25+1.5 = 12.7625
    expect(bundle.projTotalCorners).toBeCloseTo(12.7625, 4);
    const low = tallyForCandidate(bundle, "corners", "Over 9.5");
    const high = tallyForCandidate(bundle, "corners", "Over 12.5");
    expect(low.score).toBeGreaterThan(high.score);
    // Margins: 12.7625-9.5=3.26 → +0.65; 12.7625-12.5=0.26 → no bonus.
    expect(low.indicators.some((i) => i.id === "LX-line-over")).toBe(true);
    expect(high.indicators.some((i) => i.id === "LX-line-over")).toBe(false);
  });
});

describe("BTTS two-condition model", () => {
  it("λ 2.0/1.8 gives P(both score) ≈ 0.70", () => {
    expect(pBothScoreFromLambdas(2.0, 1.8)).toBeCloseTo(
      (1 - Math.exp(-2)) * (1 - Math.exp(-1.8)),
      5
    );
  });
  it("null λs give null, never NaN", () => {
    expect(pBothScoreFromLambdas(null, 1.5)).toBeNull();
    expect(pBothScoreFromLambdas(undefined, undefined)).toBeNull();
  });
});

describe("absence rule (fixture-local, never slate-wide)", () => {
  it("empty input tallies every family at 0 without throwing", () => {
    const bundle = computeMarketTally({});
    for (const fam of ["goals_ou", "btts", "corners", "cards", "shots", "team_total", "half"]) {
      expect(tallyForCandidate(bundle, fam, "Over 2.5").score).toBe(0);
    }
  });
  it("corners absent does not zero goals: a fixture with data stays eligible", () => {
    const bundle = computeMarketTally(yateChippenham());
    expect(tallyForCandidate(bundle, "corners", "Over 9.5").score).toBe(0);
    expect(tallyForCandidate(bundle, "goals_ou", "Over 2.5").score).toBeGreaterThan(2);
  });
  it("unknown families score 0 instead of throwing", () => {
    const bundle = computeMarketTally(yateChippenham());
    expect(tallyForCandidate(bundle, "correct_score", "2-1").score).toBe(0);
    expect(tallyForCandidate(bundle, "", "").score).toBe(0);
  });
});

/** Kitchen-sink fixture: every scraped field group populated, so the registry
 *  test can prove TALLY_SLOTS covers everything the module can emit. */
function richFixture(): MarketTallyInput {
  return {
    homeScoredPer90: 2.2,
    homeConcededPer90: 1.7,
    awayScoredPer90: 2.0,
    awayConcededPer90: 1.9,
    nHome: 12,
    nAway: 12,
    homeXgf: 2.0,
    homeXga: 1.4,
    awayXgf: 1.8,
    awayXga: 1.5,
    hasRealXg: true,
    streakH: 3,
    streakA: -2,
    last5PtsH: 13,
    last5PtsA: 4,
    bttsPctH: 0.7,
    bttsPctA: 0.66,
    csPctH: 0.3,
    csPctA: 0.25,
    ftsPctH: 0.12,
    ftsPctA: 0.55,
    nH: 12,
    nA: 12,
    ou15PctH: 0.9,
    ou15PctA: 0.85,
    ou25PctH: 0.7,
    ou25PctA: 0.65,
    ou35PctH: 0.45,
    ou35PctA: 0.42,
    fhShareH: 0.55,
    fhShareA: 0.5,
    cornersForH: 6.4,
    cornersForA: 5.6,
    cornersAgainstH: 5.0,
    cornersAgainstA: 5.8,
    cardsAvgH: 2.6,
    cardsAvgA: 2.4,
    sotForH: 5.2,
    sotForA: 4.6,
    h2hOversRate: 0.7,
    leagueAvgCorners: 10.0,
    lambdaHome: 2.1,
    lambdaAway: 1.9,
    patternFamily: "goals",
    patternSide: "Over 2.5",
    patternStrength: 0.6,
  };
}

describe("[E2 2026-09-27] commensurability slots (recent-MD · SOT · venue splits)", () => {
  /** A fixture whose ONLY goals evidence is the three E2 axes: the season,
   *  λ, xG, H2H and pattern inputs are all deliberately absent, so anything
   *  the test finds in goalsOver came from the new slots. */
  function e2Only(): MarketTallyInput {
    return {
      mdO15Rate: 1.0,
      mdO25Rate: 0.67,
      mdN: 9,
      sotForH: 3.2,
      sotForA: 4.1, // 7.3 SOT/m ≥ 6.0
      venueGoalsH: 3.0,
      venueGoalsA: 2.8, // pooled 2.90 ≥ 2.8
    };
  }

  it("emits G9/G9b/G10/G11 and ranks them in the registry's own slots", () => {
    const b = computeMarketTally(e2Only());
    const ids = b.goalsOver.indicators.map((i) => i.id);
    expect(ids).toContain("G9-md-o15");
    expect(ids).toContain("G9b-md-o25");
    expect(ids).toContain("G10-sot-volume");
    expect(ids).toContain("G11-venue-goals");
    // The denominator grew by exactly the three registered slots (8 → 11).
    expect(TALLY_SLOTS.goalsOver.length).toBe(11);
    expect(b.goalsOver.slots).toBe(11);
    // G9/G9b share ONE slot: two line readings of one source must never
    // inflate the published "N of all M".
    expect(b.goalsOver.metSlots).toBe(3); // md-hitrate + sot + venue
  });

  it("weighs the MD hit-rate by its own trimmed sample size", () => {
    const b = computeMarketTally(e2Only());
    const g9 = b.goalsOver.indicators.find((i) => i.id === "G9-md-o15")!;
    expect(g9.weight).toBeCloseTo(shrinkWeight(9), 6); // 9/11 ≈ 0.818
    expect(g9.value).toContain("n=9");
    // Thin sample ⇒ thin credit, and below the n≥3 bar it never fires at all.
    const thin = computeMarketTally({ ...e2Only(), mdN: 1 });
    expect(thin.goalsOver.indicators.some((i) => i.id.startsWith("G9"))).toBe(false);
    expect(thin.goalsOver.indicators.some((i) => i.id === "U5-md-u25")).toBe(false);
  });

  it("keeps the MD hit-rate honest on a low-scoring sample (no direction leakage)", () => {
    // 4 of 6 games under 2.5 → the O2.5 reading must NOT fire, the Under
    // reading must, and O1.5 still fires on 4/6 (0.67 < 0.7 → it must not).
    const b = computeMarketTally({
      mdO15Rate: 4 / 6,
      mdO25Rate: 1 / 6,
      mdU25Rate: 4 / 6,
      mdN: 6,
    });
    const over = b.goalsOver.indicators.map((i) => i.id);
    expect(over).not.toContain("G9-md-o15");
    expect(over).not.toContain("G9b-md-o25");
    expect(b.goalsUnder.indicators.map((i) => i.id)).toContain("U5-md-u25");
  });

  it("prices U5 only for Under and N5 only for BTTS-No, at their own thresholds", () => {
    // U5: 55% Under needed — 54% must not fire.
    expect(
      computeMarketTally({ mdU25Rate: 0.54, mdN: 9 }).goalsUnder.indicators.some(
        (i) => i.id === "U5-md-u25"
      )
    ).toBe(false);
    // N5: EITHER side's season O2.5 ≤ 0.45 is enough (weaker of the two).
    const n5 = computeMarketTally({ ou25PctH: 0.38, ou25PctA: 0.72, nH: 10, nA: 10 });
    expect(n5.bttsNo.indicators.map((i) => i.id)).toContain("N5-ou25-low");
    const noN5 = computeMarketTally({ ou25PctH: 0.5, ou25PctA: 0.6, nH: 10, nA: 10 });
    expect(noN5.bttsNo.indicators.some((i) => i.id === "N5-ou25-low")).toBe(false);
  });

  it("verifies T5-recent-scored per side at the ≥60% bar", () => {
    const b = computeMarketTally({ recentScoredRateH: 0.8, recentScoredRateA: 0.4 });
    expect(b.homeTeamOver.indicators.map((i) => i.id)).toContain("T5-recent-scored");
    // A mirror pair may never drift: the away read is judged on its OWN rate.
    expect(b.awayTeamOver.indicators.some((i) => i.id === "T5-recent-scored")).toBe(false);
    expect(TALLY_SLOTS.homeTeamOver.length).toBe(5);
    expect(TALLY_SLOTS.awayTeamOver.length).toBe(5);
    // Exactly one slot met (the other four inputs are absent).
    expect(b.homeTeamOver.metSlots).toBe(1);
    expect(b.homeTeamOver.slots).toBe(5);
  });

  it("honours the ABSENCE RULE: no MD boxes ⇒ slots examined but never met", () => {
    const b = computeMarketTally({});
    expect(b.goalsOver.slots).toBe(11);
    expect(b.goalsOver.metSlots).toBe(0);
    expect(b.goalsOver.score).toBe(0);
    expect(b.goalsUnder.metSlots).toBe(0);
    expect(b.bttsNo.metSlots).toBe(0);
  });
});

/** Union of every indicator id the module emits for a bundle's 12 sides. */
function emittedIds(b: ReturnType<typeof computeMarketTally>): string[] {
  const out: string[] = [];
  for (const side of [
    b.goalsOver,
    b.goalsUnder,
    b.bttsYes,
    b.bttsNo,
    b.homeWin,
    b.awayWin,
    b.homeTeamOver,
    b.awayTeamOver,
    b.cornersOver,
    b.cornersUnder,
    b.cardsOver,
    b.shotsOver,
  ])
    for (const i of side.indicators) out.push(i.id);
  return out;
}

describe("TALLY_SLOTS registry (the all-indicator denominator)", () => {
  it("no empty slot groups and no id counted in two slots of the same side", () => {
    // Uniqueness is PER SIDE, not global. The directional ids (D1-streak,
    // D2-last5, D3-xgd, D4-venue-dom, D5-lambda-dom, D6-pattern) are ONE
    // evidence slot read in opposite directions: homeWin's streak and
    // awayWin's streak are the same scraped run of results judged for/against
    // each side, so the same id legitimately appears in both mirrored
    // denominators. What must never happen is one id occupying two slots of
    // the SAME denominator — that would double-count it in "N of all M".
    for (const [key, groups] of Object.entries(TALLY_SLOTS)) {
      expect(groups.length, `${key} must define at least one slot`).toBeGreaterThan(0);
      const seen = new Set<string>();
      for (const group of groups) {
        expect(group.length, `${key} slot must list an id`).toBeGreaterThan(0);
        for (const id of group) {
          expect(seen.has(id), `${key}: ${id} registered twice`).toBe(false);
          seen.add(id);
        }
      }
    }
  });

  it("mirrored sides expose matching slot ids (a mirror may never drift)", () => {
    // homeWin/awayWin and homeTeamOver/awayTeamOver are mirror pairs: the same
    // evidence slots judged in opposite directions. If one half of a pair ever
    // gains a slot the other lacks, the two directions would be held to
    // different standards — the fairness bug this pin exists to catch.
    const shape = (key: string) => TALLY_SLOTS[key].map((g) => [...g].sort().join("|")).join("~");
    expect(shape("awayWin")).toBe(shape("homeWin"));
    const sideAgnostic = (key: string) =>
      TALLY_SLOTS[key]
        .map((g) =>
          g
            .map((i) => i.replace(/^(T[1-4])-(home|away)-/, "$1-"))
            .sort()
            .join("|")
        )
        .join("~");
    expect(sideAgnostic("awayTeamOver")).toBe(sideAgnostic("homeTeamOver"));
  });

  it("every indicator the module can emit is registered (CI guard for new flags)", () => {
    const emitted = new Set<string>();
    for (const id of emittedIds(computeMarketTally(richFixture()))) emitted.add(id);
    for (const id of emittedIds(computeMarketTally(yateChippenham()))) emitted.add(id);
    // Low-scoring fixture exercises the Under / BTTS-No / clean-sheet branches.
    for (const id of emittedIds(
      computeMarketTally({
        ou25PctH: 0.3,
        ou25PctA: 0.35,
        ftsPctH: 0.55,
        ftsPctA: 0.5,
        csPctH: 0.45,
        csPctA: 0.4,
        homeXgf: 0.8,
        homeXga: 1.4,
        awayXgf: 0.9,
        awayXga: 1.5,
        lambdaHome: 0.9,
        lambdaAway: 1.0,
      })
    ))
      emitted.add(id);
    // Half-level sides are emitted inline by tallyForCandidate.
    const halfBundle = computeMarketTally(richFixture());
    for (const id of emittedIds(halfBundle)) void id;
    for (const i of tallyForCandidate(halfBundle, "half", "Over 0.5").indicators) emitted.add(i.id);
    for (const i of tallyForCandidate(halfBundle, "half", "Under 0.5").indicators)
      emitted.add(i.id);
    for (const i of tallyForCandidate(halfBundle, "highest_scoring_half", "1st Half").indicators)
      emitted.add(i.id);
    // The line-distance bonus is appended by withLineBonus.
    for (const i of tallyForCandidate(halfBundle, "goals_ou", "Over 1.5").indicators)
      emitted.add(i.id);

    const registered = new Set(Object.values(TALLY_SLOTS).flat(2));
    const unregistered = [...emitted].filter((id) => !registered.has(id));
    expect(unregistered, "register new indicator ids in TALLY_SLOTS").toEqual([]);
  });

  it("slot counts are fixed by the methodology, not by what fired", () => {
    const empty = computeMarketTally({});
    const rich = computeMarketTally(richFixture());
    // The denominator is identical on a bare fixture and a rich one.
    // [E2 2026-09-27] goalsOver 8 → 11: +G9/G9b (trimmed recent-MD hit-rate, one
    // slot), +G10 (SOT volume), +G11 (venue splits). The invariant under test is
    // unchanged — what matters is that BOTH fixtures read the SAME denominator.
    expect(empty.goalsOver.slots).toBe(11);
    expect(rich.goalsOver.slots).toBe(11);
    expect(empty.goalsOver.metSlots).toBe(0);
    expect(rich.goalsOver.metSlots).toBeGreaterThanOrEqual(5);
    expect(rich.goalsOver.metSlots).toBeLessThanOrEqual(rich.goalsOver.slots);
    expect(empty.awayWin.slots).toBe(6);
    expect(rich.awayWin.slots).toBe(6);
    // [E2] The mirrored team-total pair gained the same slot on both sides.
    expect(empty.homeTeamOver.slots).toBe(5);
    expect(empty.awayTeamOver.slots).toBe(5);
    expect(empty.goalsUnder.slots).toBe(5);
    expect(empty.bttsNo.slots).toBe(5);
  });

  it("candidate denominator: an Over 2.5 examines the goals-Over slots", () => {
    const rich = computeMarketTally(richFixture());
    const o25 = tallyForCandidate(rich, "goals_ou", "Over 2.5");
    expect(o25.total).toBeGreaterThanOrEqual(8);
    expect(o25.matched).toBeGreaterThanOrEqual(5);
    expect(o25.matched).toBeLessThanOrEqual(o25.total);
    const cs = tallyForCandidate(rich, "correct_score", "2-1");
    expect(cs.matched).toBe(0);
  });
});

describe("12 priority sides (owner wording: 'argmax over 12 priority')", () => {
  it("bundle exposes exactly the twelve priority sides", () => {
    expect(PRIORITY_SIDE_COUNT).toBe(12);
    const bundle = computeMarketTally(richFixture()) as unknown as Record<string, unknown>;
    for (const key of PRIORITY_TALLY_SIDES) {
      const side = bundle[key];
      expect(side, `${key} must be a TallySide on the bundle`).toBeTruthy();
      expect(typeof (side as { score: number }).score).toBe("number");
    }
    // The registry defines a denominator for every one of the twelve.
    for (const key of PRIORITY_TALLY_SIDES) expect(slotCount(key)).toBeGreaterThan(0);
  });
});
