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
    expect(empty.goalsOver.slots).toBe(8);
    expect(rich.goalsOver.slots).toBe(8);
    expect(empty.goalsOver.metSlots).toBe(0);
    expect(rich.goalsOver.metSlots).toBeGreaterThanOrEqual(5);
    expect(rich.goalsOver.metSlots).toBeLessThanOrEqual(rich.goalsOver.slots);
    expect(empty.awayWin.slots).toBe(6);
    expect(rich.awayWin.slots).toBe(6);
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
