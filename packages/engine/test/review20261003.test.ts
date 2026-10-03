/** [2026-10-03 review] Regression pins for the second-round review findings:
 *  banker-tolerance NO BET in boardPoolOf, the re-rank alternatives honouring
 *  the VL-7 BTTS ban, proxy xG earning no doctrine credit, Goal Bounds
 *  top-band ("3+") pricing, and push-aware Kelly staking. Each was written red
 *  against the pre-fix engine first. */
import { describe, expect, it } from "vitest";
import { forecastabilityScore } from "../src/marketsV3/doctrineLayer.js";
import {
  analyzeFixture,
  boardPoolOf,
  type FixtureAnalysis,
  MARKET_LABELS,
  type MarketType,
  marketProbFromLambda,
  type OracleBetCandidate,
  type OracleEngineFixture,
} from "../src/marketsV3/oracleBetMarketEngine.js";
import {
  OD1_BANKER_EV_TOLERANCE,
  pushAwareEv,
  pushAwareKelly,
  pushProbFromEv,
  stakePctV3,
} from "../src/marketsV3/selectionV3.js";

function cand(marketType: string, over: Partial<OracleBetCandidate> = {}): OracleBetCandidate {
  return {
    home: "Bank Home",
    away: "Bank Away",
    league: "Test League",
    kickoffUtc: "2026-10-03T18:00:00Z",
    market: marketType,
    marketType: marketType as OracleBetCandidate["marketType"],
    bookOdds: 1.8,
    modelProb: 0.6,
    bookProb: 0.55,
    fairOdds: 1.66,
    ev: 0.08,
    edge: 0.05,
    flagCount: 0,
    flags: [],
    gateReasons: [],
    gatePass: true,
    dqs: 70,
    consensus: 0,
    overallScore: 70,
    classification: "Value Play" as OracleBetCandidate["classification"],
    tier: "C",
    occamPenalty: 0,
    regime: "neutral",
    rationale: "",
    source: "holistic",
    gem: false,
    ...over,
  } as OracleBetCandidate;
}
function analysis(candidates: OracleBetCandidate[]): FixtureAnalysis {
  return {
    status: "ANALYZED",
    candidates,
    protocol: { bttsBanned: false, combosBanned: false },
  } as unknown as FixtureAnalysis;
}

/** A banker-shaped row: odds 1.25, p 0.798 ⇒ EV −0.25% (inside the −0.5%
 *  tolerance), fair 0.77 (edge +2.8pp, margin ≈3.9%), C=3, n≥5, two classes. */
function bankerRow(p: number): OracleBetCandidate {
  return cand("dc_1x", {
    bookOdds: 1.25,
    modelProb: p,
    ev: p * 1.25 - 1,
    marketFair: 0.77,
    marketMargin: 1 / (1.25 * 0.77) - 1,
    corroborationCount: 3,
    scoringN: { home: 8, away: 8 },
    lambdaBasis: "scoring-rates",
    flags: ["venue scoring rates", "h2h dominance"],
  } as Partial<OracleBetCandidate>);
}

describe("[2026-10-03 review] boardPoolOf keeps the banker EV tolerance", () => {
  it("a fixture whose only row is banker-eligible at EV within the tolerance is NOT NO BET", () => {
    const row = bankerRow(0.798);
    expect(row.ev).toBeLessThan(0);
    expect(row.ev).toBeGreaterThanOrEqual(OD1_BANKER_EV_TOLERANCE);
    expect(boardPoolOf([analysis([row])]).map((c) => c.marketType)).toEqual(["dc_1x"]);
  });

  it("a banker-shaped row BELOW the tolerance still makes the fixture NO BET", () => {
    const row = bankerRow(0.79); // EV −1.25% < −0.5%
    expect(row.ev).toBeLessThan(OD1_BANKER_EV_TOLERANCE);
    expect(boardPoolOf([analysis([row])])).toEqual([]);
  });

  it("a −EV row that is NOT banker-eligible (odds above the band) stays NO BET", () => {
    const row = cand("dnb_away", { bookOdds: 2.2, modelProb: 0.453, ev: -0.0034 });
    expect(boardPoolOf([analysis([row])])).toEqual([]);
  });
});

// ── R3: the or-side re-rank must not resurrect a VL-7-banned BTTS row ───────
const o = (desc: string, odds: number) => ({ desc, odds }) as never;
/** Engineered so that, pre-fix, analyzeFixture's or-side re-rank swaps a weak
 *  `away_or_over25` (side win ~16% < 25%) for a gate-passing +EV `btts_no`
 *  while VL-7 has banned BTTS (min scoring rate 0.8 < 1.10). Verified red with
 *  the `sideSupportedAlternatives` ban predicate removed: the re-rank vetoedBy
 *  line read "away_or_over25 … → btts_no" and btts_no shipped. */
function vl7Fixture(): OracleEngineFixture {
  return {
    home: "Weak Home",
    away: "Strong Away",
    league: "Test League",
    kickoffUtc: "2026-10-02T18:00:00Z",
    odds: {
      "1x2": { home: 1.75, draw: 3.0, away: 9.0 },
      btts: { yes: 2.1, no: 1.8 },
      allMarkets: [
        {
          id: "18",
          desc: "Over/Under",
          specifier: "total=2.5",
          outcomes: [o("Over", 3.6), o("Under", 1.25)],
        },
        { id: "x", desc: "Away or Over 2.5", outcomes: [o("Yes", 2.4), o("No", 1.5)] },
      ],
    },
    stats: {
      goals: {
        home: { avg_scored: 1.2, avg_conceded: 0.8 },
        away: { avg_scored: 0.8, avg_conceded: 1.3 },
      },
      overunder: { home: { over25: 0.45 }, away: { over25: 0.6 } },
      xg: {
        home: { xgf: 1.2, xga: 0.8, src: "understat" },
        away: { xgf: 0.8, xga: 1.3, src: "understat" },
      },
      h2h: {
        total: 3,
        matches: [
          { homeGoals: 1, awayGoals: 0, winner: "Weak Home" },
          { homeGoals: 1, awayGoals: 1, winner: "draw" },
          { homeGoals: 2, awayGoals: 1, winner: "Weak Home" },
        ],
      },
    },
    nHome: 10,
    nAway: 10,
  };
}

describe("[2026-10-03 review R3] re-rank alternatives honour the VL-7 BTTS ban", () => {
  it("a weak or-side pick is never swapped for a banned btts_no", () => {
    const a = analyzeFixture(vl7Fixture(), new Date("2026-10-02T08:00:00Z"));
    // Preconditions that make the assertion non-vacuous.
    expect(a.protocol?.bttsBanned).toBe(true);
    expect(a.pAway).toBeLessThan(0.25);
    // The ban holds through the re-rank.
    expect(a.candidates.filter((c) => /^btts_/.test(c.marketType))).toEqual([]);
    expect(a.vetoedBy.some((v) => /or-side re-rank: .*→ btts_/.test(v))).toBe(false);
    // With no admissible alternative, the weak or-side row stays put.
    expect(a.candidates.some((c) => c.marketType === "away_or_over25")).toBe(true);
  });
});

// ── R5: proxy xG earns no forecastability credit ───────────────────────────
describe("[2026-10-03 review R5] forecastabilityScore credits real xG only", () => {
  const fx = (src: string | undefined | "none") => ({
    nHome: 10,
    nAway: 10,
    stats:
      src === "none"
        ? {}
        : {
            xg: {
              home: { xgf: 1.6, ...(src ? { src } : {}) },
              away: { xgf: 1.2, ...(src ? { src } : {}) },
            },
          },
  });
  it("gismo-proxy xG ⇒ same dataCoverage/score as no xG", () => {
    const none = forecastabilityScore(fx("none"));
    for (const src of ["gismo-proxy", "gismo-proxy-recent5"]) {
      const proxy = forecastabilityScore(fx(src));
      expect(proxy.components.dataCoverage).toBe(none.components.dataCoverage);
      expect(proxy.score).toBe(none.score);
    }
  });
  it("real-sourced (or untagged legacy) xG keeps its 35% dataCoverage credit", () => {
    const none = forecastabilityScore(fx("none"));
    for (const src of ["understat", undefined]) {
      const real = forecastabilityScore(fx(src));
      expect(real.components.dataCoverage).toBeCloseTo(none.components.dataCoverage + 0.35, 9);
    }
  });
});

// ── GB: the Goal Bounds team top band is open-ended ("1-3+" = ≥1) ──────────
describe("[2026-10-03 review GB] Goal Bounds top band prices as P(≥ lo)", () => {
  const p = (lH: number, lA: number, mt: string) =>
    marketProbFromLambda(lH, lA, mt as MarketType) as number;

  it("gb_*_1_3 ('1-3+') equals P(team ≥ 1), not the bounded P(1..3)", () => {
    // λ 3.5 puts real mass on 4+ home goals, so bounded and open differ a lot.
    expect(p(3.5, 1.0, "gb_home_1_3")).toBeCloseTo(p(3.5, 1.0, "team_home_over05"), 9);
    expect(p(1.0, 3.5, "gb_away_1_3")).toBeCloseTo(p(1.0, 3.5, "team_away_over05"), 9);
    expect(p(3.5, 1.0, "gb_home_1_3") - 0.9).toBeGreaterThan(0); // P(≥1) at λ3.5 ≈ 0.97
  });

  it("a band below the top stays bounded (0-1 = P(≤1))", () => {
    expect(p(3.5, 1.0, "gb_home_0_1")).toBeCloseTo(p(3.5, 1.0, "team_home_under15"), 9);
  });

  it("labels (the booking string) are unchanged", () => {
    expect(MARKET_LABELS.gb_home_1_3).toBe("Goal Bounds - Home 1-3");
    expect(MARKET_LABELS.gb_away_1_3).toBe("Goal Bounds - Away 1-3");
  });
});

// ── STAKE: Kelly on the push-aware split, not p(win+push) ──────────────────
describe("[2026-10-03 review STAKE] push-capable legs size Kelly on (pWin, pPush)", () => {
  const value = (p: number, odds: number, pPush?: number) =>
    stakePctV3({
      track: "value",
      p,
      odds,
      isPivot: false,
      ledgerN: 0,
      ...(pPush != null ? { pPush } : {}),
    });

  it("pushAwareKelly = (pWin·(odds−1) − pLose)/(odds−1), floored at 0", () => {
    // pWin 0.40, pPush 0.20, pLose 0.40 @2.2 ⇒ (0.48 − 0.40)/1.2 = 0.0667
    expect(pushAwareKelly(0.4, 0.2, 2.2)).toBeCloseTo(0.08 / 1.2, 12);
    expect(pushAwareKelly(0.4, 0.2, 2.0)).toBeCloseTo(0, 12); // break-even
    expect(pushAwareKelly(0.4, 0.2, 1.9)).toBe(0);
    // No push ⇒ identical to the outright Kelly (p·odds − 1)/(odds − 1).
    expect(pushAwareKelly(0.55, 0, 2.0)).toBeCloseTo(0.1, 12);
  });

  it("a DNB at p(win+push) 0.60 / push 0.20 @2.2 stakes ¼·6.67% = 1.67%, not the 2% cap", () => {
    // Old: Kelly on p=0.60 ⇒ (1.32 − 1)/1.2 = 26.7% ⇒ ¼ = 6.67% ⇒ capped at 2%.
    expect(value(0.6, 2.2)).toBe(2);
    expect(value(0.6, 2.2, 0.2)).toBeCloseTo(25 * (0.08 / 1.2), 9);
  });

  it("a push-aware −EV leg stakes 0 even though p(win+push)·odds − 1 > 0", () => {
    // p 0.62 @1.7: outright EV +5.4%; push-aware pWin 0.42, pPush 0.20 ⇒ −8.6%.
    expect(value(0.62, 1.7)).toBeGreaterThan(1.5);
    expect(value(0.62, 1.7, 0.2)).toBe(0);
  });

  it("pushProbFromEv recovers pPush from the push-aware EV S1 stamped", () => {
    const ev = pushAwareEv(0.4, 0.2, 2.2);
    expect(pushProbFromEv("dnb_away", 0.6, 2.2, ev)).toBeCloseTo(0.2, 12);
    expect(pushProbFromEv("ah_home_minus1", 0.6, 2.2, ev)).toBeCloseTo(0.2, 12);
    // Not push-capable (half line / outright) ⇒ 0, whatever the ev says.
    expect(pushProbFromEv("ah_home_minus05", 0.6, 2.2, ev)).toBe(0);
    expect(pushProbFromEv("over25", 0.6, 2.2, ev)).toBe(0);
    // Outright ev on a push-capable leg (no push info) ⇒ 0.
    expect(pushProbFromEv("dnb_home", 0.6, 2.2, 0.6 * 2.2 - 1)).toBeCloseTo(0, 12);
  });
});
