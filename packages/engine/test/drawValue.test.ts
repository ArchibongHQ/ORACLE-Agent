/** Phase 4.1 draw-value promotion (2026-10-01 owner flip-on): ORACLE_DRAW_VALUE
 *  tri-state, the Python-parity drawValueAssess/drawRegime pure functions, the
 *  G2-bypass admission rule, and the live match_result_draw selection wiring.
 *
 *  NOTE on env: like devigMethod.test.ts, this suite assumes ORACLE_DRAW_VALUE
 *  is unset in the runner (module-init snapshot ⇒ live default "on").
 */
import { describe, expect, it } from "vitest";
import {
  analyzeFixture,
  drawAdmitsG2Bypass,
  drawRegime,
  drawValueAssess,
  ENGINE_POLICY,
  LEAGUE_DRAW_BASE,
  ORACLE_DEVIG_METHOD,
  ORACLE_DRAW_VALUE,
  type OracleEngineFixture,
  parseDrawValueMode,
} from "../src/marketsV3/oracleBetMarketEngine.js";

describe("parseDrawValueMode", () => {
  it("defaults to on (flip-on live default), unknown values fall back to on", () => {
    expect(parseDrawValueMode(undefined)).toBe("on");
    expect(parseDrawValueMode("")).toBe("on");
    expect(parseDrawValueMode("banana")).toBe("on");
    expect(parseDrawValueMode("ON")).toBe("on");
  });

  it("respects explicit shadow/off", () => {
    expect(parseDrawValueMode("shadow")).toBe("shadow");
    expect(parseDrawValueMode("OFF")).toBe("off");
  });
});

describe("policy snapshot defaults (module loaded with env unset)", () => {
  it("ORACLE_DRAW_VALUE defaults to on", () => {
    expect(ORACLE_DRAW_VALUE).toBe("on");
    expect(ENGINE_POLICY.drawValue).toBe("on");
  });

  it("ORACLE_DEVIG_METHOD defaults to explicit shin", () => {
    expect(ORACLE_DEVIG_METHOD).toBe("shin");
    expect(ENGINE_POLICY.devigMethod).toBe("shin");
  });
});

describe("drawValueAssess (Python parity)", () => {
  it("shares the 25.9% league base with the Python engine", () => {
    expect(LEAGUE_DRAW_BASE).toBe(0.259);
  });

  it("qualifies on agreement: edge vs base AND vs market", () => {
    const q = drawValueAssess(0.3, 0.24);
    expect(q.qualifies).toBe(true);
    expect(q.edgePp).toBeCloseTo(6, 8); // market edge reported when available
    expect(q.reasons).toContain("draw value: edge vs base and market agree");
  });

  it("rejects thin edges either way", () => {
    expect(drawValueAssess(0.27, 0.26).qualifies).toBe(false);
  });

  it("rejects model draws outside the livable band", () => {
    expect(drawValueAssess(0.1, 0.05).qualifies).toBe(false);
    expect(drawValueAssess(0.36, 0.2).qualifies).toBe(false);
  });

  it("league-base edge alone suffices when no fair reference exists", () => {
    const q = drawValueAssess(0.3, null);
    expect(q.qualifies).toBe(true);
    expect(q.edgePp).toBeCloseTo((0.3 - 0.259) * 100, 8);
  });

  it("never throws on degenerate inputs", () => {
    expect(drawValueAssess(null, null).qualifies).toBe(false);
    expect(drawValueAssess(NaN, Infinity).qualifies).toBe(false);
  });
});

describe("drawRegime (Python parity)", () => {
  it("reads decisive vs draw-prone like the Python draw_regime", () => {
    const decisive = drawRegime("WWDWL", "WWWWW", 0, 4, 0.2);
    expect(decisive.formDraws10).toBe(1);
    expect(decisive.h2hN).toBe(4);
    expect(decisive.decisive).toBe(true);
    expect(decisive.lowDraw).toBe(true);
    const drawy = drawRegime("DDDWD", "WDDDW", 3, 4, 0.2);
    expect(drawy.decisive).toBe(false); // same draw_p, draw-prone history
    expect(drawRegime(null, null, null, null, null).lowDraw).toBe(false);
  });

  it("ignores thin H2H samples (n<3 ⇒ no rate)", () => {
    const r = drawRegime("WWWWW", "WWWWW", 2, 2, 0.3);
    expect(r.h2hDrawRate).toBe(0);
    expect(r.decisive).toBe(true); // fd=0, hn<3
  });
});

describe("drawAdmitsG2Bypass", () => {
  it("admits only when live + qualified + non-decisive", () => {
    const base = { mode: "on" as const, qualifies: true, decisiveRegime: false };
    expect(drawAdmitsG2Bypass(base)).toBe(true);
    expect(drawAdmitsG2Bypass({ ...base, mode: "shadow" })).toBe(false);
    expect(drawAdmitsG2Bypass({ ...base, mode: "off" })).toBe(false);
    expect(drawAdmitsG2Bypass({ ...base, qualifies: false })).toBe(false);
    expect(drawAdmitsG2Bypass({ ...base, decisiveRegime: true })).toBe(false);
  });
});

function drawFixture(overrides: Partial<OracleEngineFixture> = {}): OracleEngineFixture {
  return {
    home: "Even FC",
    away: "Level United",
    league: "Test League",
    kickoffUtc: "2026-10-02T20:00:00Z",
    odds: {
      // Drawish book: long home price (G1-safe) + a draw quote the model beats.
      "1x2": { home: 2.55, draw: 3.7, away: 3.0 },
      allMarkets: [],
    },
    stats: {
      form: { home: { last5: "DDWDL" }, away: { last5: "WDDLD" } },
      goals: {
        home: { avg_scored: 1.15, avg_conceded: 1.05 },
        away: { avg_scored: 1.1, avg_conceded: 1.1 },
      },
      overunder: { home: { o25: 0.4 }, away: { o25: 0.4 } },
      xg: { home: { xgf: 1.15, xga: 1.05 }, away: { xgf: 1.1, xga: 1.1 } },
      h2h: {
        total: 4,
        matches: [
          { homeGoals: 1, awayGoals: 1 },
          { homeGoals: 0, awayGoals: 0 },
          { homeGoals: 2, awayGoals: 1 },
          { homeGoals: 1, awayGoals: 2 },
        ],
      },
      availability: { home: { idx: 0.9 }, away: { idx: 0.9 } },
      congestion: { home: { rest_days: 5 }, away: { rest_days: 6 } },
      squadAverages: { home: {}, away: {} },
      corners: { home: { for: 5 }, away: { for: 5 } },
      cards: { home: { yellowAvg: 2 }, away: { yellowAvg: 2 } },
    },
    nHome: 10,
    nAway: 10,
    ...overrides,
  };
}

describe("match_result_draw live selection", () => {
  it("admits a qualifying Draw past G2 with the provenance stamped", () => {
    const a = analyzeFixture(drawFixture(), new Date("2026-10-01T12:00:00Z"));
    const draw = a.candidates.find((c) => c.marketType === "match_result_draw");
    expect(draw).toBeDefined();
    // Full pass, not just pooled: no G2 veto, positive EV, stamped admit.
    expect(draw!.gatePass).toBe(true);
    expect(draw!.ev).toBeGreaterThan(0);
    expect(draw!.drawValueAdmit).toBeDefined();
    expect(draw!.drawValueAdmit!.edgePp).toBeGreaterThan(4);
    expect(draw!.gateReasons.some((r) => r.includes("G2"))).toBe(false);
  });

  it("a non-qualifying draw is vetoed with the draw-specific reason", () => {
    // A LOPSIDED model (dominant home favourite) ⇒ the model draw sits below
    // the 0.20 livable-band floor, so the Draw leg pools (flag not off) yet
    // cannot select.
    // [2026-10-03 lambda hotfix PR-A] Prior to the rating-shrinkage rewrite this
    // case used a cold 1.0/1.0 profile, which the pre-fix engine priced at
    // lambda ~0.81/0.67 (a ~0.37 draw, outside the band). Under the corrected
    // shrinkage those same rates are a legitimate ~0.33 draw INSIDE the band,
    // so the out-of-band case is now expressed with a genuinely lopsided model.
    const a = analyzeFixture(
      drawFixture({
        stats: {
          ...drawFixture().stats,
          goals: {
            home: { avg_scored: 2.3, avg_conceded: 0.6 },
            away: { avg_scored: 0.6, avg_conceded: 2.1 },
          },
          xg: { home: { xgf: 2.2, xga: 0.7 }, away: { xgf: 0.7, xga: 2.0 } },
        },
      }),
      new Date("2026-10-01T12:00:00Z")
    );
    const draw = a.candidates.find((c) => c.marketType === "match_result_draw");
    expect(draw).toBeDefined();
    expect(draw!.gatePass).toBe(false);
    expect(
      draw!.gateReasons.some((r) => r.includes("draw-value") || r.includes("Draw needs"))
    ).toBe(true);
    expect(draw!.drawValueAdmit).toBeUndefined();
  });

  it("explicit off pools no Draw leg (byte-identical to pre-draw)", () => {
    const a = analyzeFixture(
      drawFixture(),
      new Date("2026-10-01T12:00:00Z"),
      undefined,
      undefined,
      undefined,
      { drawValueMode: "off" }
    );
    expect(a.candidates.find((c) => c.marketType === "match_result_draw")).toBeUndefined();
    expect(a.candidates.some((c) => c.drawValueAdmit != null)).toBe(false);
  });

  it("explicit shadow pools the leg but never selects it", () => {
    const a = analyzeFixture(
      drawFixture(),
      new Date("2026-10-01T12:00:00Z"),
      undefined,
      undefined,
      undefined,
      { drawValueMode: "shadow" }
    );
    const draw = a.candidates.find((c) => c.marketType === "match_result_draw");
    expect(draw).toBeDefined();
    expect(draw!.gatePass).toBe(false);
    expect(draw!.gateReasons.some((r) => r.includes("shadow"))).toBe(true);
    expect(draw!.drawValueAdmit).toBeUndefined();
  });
});
