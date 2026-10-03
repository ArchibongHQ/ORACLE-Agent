/** [2026-10-03 audit] Regression pins for four confirmed engine defects:
 *  B4 proxy xG treated as real xG, B5 recency tilt reading the wrong side's
 *  defence, B6 Win-Either-Half exempt from the side-consistency gate, and B7
 *  protocol bans / NO BET fixtures leaking onto the board pool. Each test was
 *  written red against the pre-fix engine first. */
import { describe, expect, it } from "vitest";
import {
  analyzeFixture,
  boardPoolOf,
  buildEnsembleLambda,
  computeDqs,
  type FixtureAnalysis,
  gate5FamilyOf,
  isProtocolBannedFamily,
  type OracleBetCandidate,
  type OracleEngineFixture,
  RECENCY_TILT_MAX,
  RECENCY_TILT_MIN,
} from "../src/marketsV3/oracleBetMarketEngine.js";

const NOW = new Date("2026-10-02T08:00:00Z");

// ── B4 ──────────────────────────────────────────────────────────────────────
function xgFixture(src: string | undefined): OracleEngineFixture {
  return {
    home: "Proxy Home",
    away: "Proxy Away",
    league: "Test League",
    kickoffUtc: "2026-10-02T18:00:00Z",
    odds: { "1x2": { home: 2.1, draw: 3.4, away: 3.4 } },
    stats: {
      goals: {
        home: { avg_scored: 1.6, avg_conceded: 1.1 },
        away: { avg_scored: 1.2, avg_conceded: 1.4 },
      },
      ...(src === "none"
        ? {}
        : {
            xg: {
              home: { xgf: 2.083, xga: 1.421, ...(src ? { src } : {}) },
              away: { xgf: 0.9, xga: 1.7, ...(src ? { src } : {}) },
            },
          }),
    },
    nHome: 8,
    nAway: 8,
  };
}

describe("[2026-10-03 B4] proxy xG is not real xG", () => {
  it("gismo-proxy xG ⇒ hasRealXg false and λ identical to the no-xG fixture", () => {
    const none = buildEnsembleLambda(xgFixture("none"));
    for (const src of ["gismo-proxy", "gismo-proxy-recent5"]) {
      const proxy = buildEnsembleLambda(xgFixture(src));
      expect(proxy.info.hasRealXg).toBe(false);
      expect(proxy.info.lambdaBasis).toBe("scoring-rates");
      expect(proxy.lH).toBe(none.lH);
      expect(proxy.lA).toBe(none.lA);
    }
  });

  it("real-sourced xG ⇒ hasRealXg true and the 40% blend moves λ", () => {
    const none = buildEnsembleLambda(xgFixture("none"));
    const real = buildEnsembleLambda(xgFixture("understat"));
    expect(real.info.hasRealXg).toBe(true);
    expect(real.info.lambdaBasis).toBe("xg-ensemble");
    expect(real.lH).not.toBe(none.lH);
  });

  it("DQS xG credit is earned by real xG only", () => {
    expect(computeDqs(xgFixture("gismo-proxy"))).toBe(computeDqs(xgFixture("none")));
    expect(computeDqs(xgFixture("understat"))).toBe(computeDqs(xgFixture("none")) + 10);
  });

  it("proxy fixtures never carry the 'real xG' corroboration on candidates", () => {
    const a = analyzeFixture(xgFixture("gismo-proxy"), NOW);
    expect(a.ensemble.hasRealXg).toBe(false);
    for (const c of a.candidates) {
      expect(c.flags.join("|")).not.toMatch(/real xG/);
      expect(c.rationale).not.toMatch(/; real xG/);
    }
  });
});

// ── B5 ──────────────────────────────────────────────────────────────────────
const m = (gf: number, ga: number) => ({ venue: "home" as const, gf, ga });
function denBosch(withRecency: boolean): OracleEngineFixture {
  return {
    home: "FC Den Bosch",
    away: "FC Dordrecht",
    league: "Eerste Divisie",
    kickoffUtc: "2026-10-02T18:00:00Z",
    odds: { "1x2": { home: 1.93, draw: 4.1, away: 3.33 } },
    stats: {
      goals: {
        home: { avg_scored: 1.5, avg_conceded: 2.125 },
        away: { avg_scored: 1.5, avg_conceded: 2.875 },
      },
      ...(withRecency
        ? {
            recentMatches: {
              home: [m(0, 1), m(2, 1), m(0, 2), m(1, 3), m(1, 4)],
              away: [m(3, 2), m(0, 3), m(1, 2), m(3, 6), m(1, 6)],
            },
          }
        : {}),
    },
    nHome: 8,
    nAway: 8,
  };
}

describe("[2026-10-03 B5] recency tilt uses the OPPONENT's defence, bounded ±15%", () => {
  it("named bounds are 0.85–1.15", () => {
    expect(RECENCY_TILT_MIN).toBe(0.85);
    expect(RECENCY_TILT_MAX).toBe(1.15);
  });

  it("Den Bosch shape: the book favourite stays the λ favourite", () => {
    const base = buildEnsembleLambda(denBosch(false));
    const rec = buildEnsembleLambda(denBosch(true));
    expect(base.lH).toBeGreaterThan(base.lA);
    expect(rec.lH).toBeGreaterThan(rec.lA);
    for (const [r, b] of [
      [rec.lH, base.lH],
      [rec.lA, base.lA],
    ] as const) {
      expect(r / b).toBeGreaterThanOrEqual(0.85 - 1e-9);
      expect(r / b).toBeLessThanOrEqual(1.15 + 1e-9);
    }
  });

  it("a leaky AWAY defence lifts the HOME λ (not the home side's own leak)", () => {
    // Home recency neutral; away concedes far more recently than its season.
    const fx = denBosch(true);
    fx.stats!.goals = {
      home: { avg_scored: 1.5, avg_conceded: 1.5 },
      away: { avg_scored: 1.5, avg_conceded: 1.0 },
    };
    fx.stats!.recentMatches = {
      home: [m(1.5, 1.5), m(1.5, 1.5), m(1.5, 1.5), m(1.5, 1.5), m(1.5, 1.5)],
      away: [m(1.5, 3), m(1.5, 3), m(1.5, 3), m(1.5, 3), m(1.5, 3)],
    };
    const base = buildEnsembleLambda({ ...fx, stats: { ...fx.stats, recentMatches: undefined } });
    const rec = buildEnsembleLambda(fx);
    expect(rec.lH).toBeGreaterThan(base.lH);
    expect(rec.lA).toBeCloseTo(base.lA, 9);
  });
});

// ── B6 ──────────────────────────────────────────────────────────────────────
function ehFixture(modelAgrees: boolean): OracleEngineFixture {
  return {
    home: "Book Fav",
    away: "Book Dog",
    league: "Test League",
    kickoffUtc: "2026-10-02T18:00:00Z",
    odds: {
      "1x2": { home: 1.93, draw: 4.1, away: 3.33 },
      half: { win_either_half: { home: { yes: 1.5 }, away: { yes: 2.4 } } },
    },
    stats: {
      goals: modelAgrees
        ? {
            home: { avg_scored: 2.2, avg_conceded: 0.8 },
            away: { avg_scored: 0.9, avg_conceded: 2.0 },
          }
        : {
            // Model flips the favourite: away much the stronger side.
            home: { avg_scored: 0.7, avg_conceded: 2.4 },
            away: { avg_scored: 2.6, avg_conceded: 0.6 },
          },
    },
    nHome: 12,
    nAway: 12,
  };
}

describe("[2026-10-03 B6] Win Either Half faces the side-consistency gate", () => {
  it("either-half markets classify as SIDE", () => {
    expect(gate5FamilyOf("home_either_half")).toBe("side");
    expect(gate5FamilyOf("away_either_half")).toBe("side");
  });

  it("underdog either-half is vetoed when the model flips the book favourite", () => {
    const a = analyzeFixture(ehFixture(false), NOW);
    expect(a.pAway).toBeGreaterThan(a.pHome); // precondition: model flipped
    expect(a.vetoedBy.some((v) => /Away Win Either Half: side-consistency/.test(v))).toBe(true);
    expect(a.candidates.some((c) => c.marketType === "away_either_half")).toBe(false);
  });

  it("favourite either-half with an agreeing model is not vetoed by it", () => {
    const a = analyzeFixture(ehFixture(true), NOW);
    expect(a.pHome).toBeGreaterThan(a.pAway);
    expect(a.vetoedBy.some((v) => /Either Half: side-consistency/.test(v))).toBe(false);
  });
});

// ── B7 ──────────────────────────────────────────────────────────────────────
function cand(marketType: string, over: Partial<OracleBetCandidate> = {}): OracleBetCandidate {
  return {
    home: "Haverfordwest",
    away: "Flint",
    league: "Cymru Premier",
    kickoffUtc: "2026-10-02T18:45:00Z",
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
function analysis(
  candidates: OracleBetCandidate[],
  protocol: { bttsBanned: boolean; combosBanned: boolean }
): FixtureAnalysis {
  return { status: "ANALYZED", candidates, protocol } as unknown as FixtureAnalysis;
}

describe("[2026-10-03 B7] protocol bans and NO BET reach the board pool", () => {
  it("isProtocolBannedFamily mirrors the per-fixture VL-7 / VL-1 bans", () => {
    const p = { bttsBanned: true, combosBanned: false };
    expect(isProtocolBannedFamily(p, "btts_no")).toBe(true);
    expect(isProtocolBannedFamily(p, "btts_yes")).toBe(true);
    expect(isProtocolBannedFamily(p, "over25")).toBe(false);
    const c = { bttsBanned: false, combosBanned: true };
    expect(isProtocolBannedFamily(c, "dc1x_and_over25")).toBe(true);
    expect(isProtocolBannedFamily(c, "btts_no")).toBe(false);
    expect(isProtocolBannedFamily(undefined, "btts_no")).toBe(false);
  });

  it("a bttsBanned fixture's btts_no never enters the board pool", () => {
    const pool = boardPoolOf([
      analysis([cand("btts_no"), cand("over15")], { bttsBanned: true, combosBanned: false }),
    ]);
    expect(pool.map((c) => c.marketType)).toEqual(["over15"]);
  });

  it("a NO BET fixture (no gate-passing +EV row) contributes nothing", () => {
    const pool = boardPoolOf([
      analysis([cand("dnb_away", { ev: -0.1 })], { bttsBanned: false, combosBanned: false }),
      analysis([cand("over25")], { bttsBanned: false, combosBanned: false }),
    ]);
    expect(pool.map((c) => c.marketType)).toEqual(["over25"]);
  });

  it("NO BET is judged after the ban: a banned-only +EV fixture contributes nothing", () => {
    const pool = boardPoolOf([
      analysis([cand("btts_no"), cand("dnb_home", { ev: -0.02 })], {
        bttsBanned: true,
        combosBanned: false,
      }),
    ]);
    expect(pool).toEqual([]);
  });
});
