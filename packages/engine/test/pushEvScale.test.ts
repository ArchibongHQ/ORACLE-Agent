// [2026-10-05] Push-aware EV must read `prob` on the unit it is actually in.
//
// For DNB, whole-line AH and quarter-line AH the shipped probability is
// P(win | no push): the de-vigged two-way quote prices exactly that (a refund
// is not a bet), and the DNB model leg is pH/(pH+pA). The E9 caller treated it
// as P(win OR push) and split it by the push SHARE P/(W+P), so it priced
//   EV_old = p(1-f)·odds + p·f - 1,   f = P/(W+P)
// instead of the settlement EV
//   P(win) = p(1-π), P(lose) = (1-p)(1-π), π = unconditional refunded stake
//   EV     = P(win)(odds-1) - P(lose) = (1-π)(p·odds - 1).
// The old form books the whole (1-p) as a loss even though π of it is a refund.
//
// Expectations are DERIVED from a brute-force settlement over the pricer's own
// Dixon-Coles grid (independent of the code under test), never pinned.

import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { gunzipSync } from "node:zlib";
import { describe, expect, it } from "vitest";
import { toOracleEngineFixture } from "../../runtime/src/oracleBetMarketSlate.js";
import { parseSidecarEvent } from "../../runtime/src/selectFixtures.js";
import {
  analyzeFixture,
  buildMatrix,
  devig2,
  pushAwareEvOf,
} from "../src/marketsV3/oracleBetMarketEngine.js";

/** Expected (win, refunded, lost) STAKE of a bet on `side` receiving `line`.
 *  A quarter line is half the stake on each adjacent half/whole line. */
function settle(
  lH: number,
  lA: number,
  rho: number,
  side: "home" | "away",
  line: number
): { w: number; p: number; l: number } {
  const quarter = Math.abs(line * 2 - Math.round(line * 2)) > 1e-9;
  const legs = quarter
    ? [
        { line: Math.floor(line * 2) / 2, stake: 0.5 },
        { line: Math.floor(line * 2) / 2 + 0.5, stake: 0.5 },
      ]
    : [{ line, stake: 1 }];
  const mat = buildMatrix(lH, lA, rho);
  let w = 0;
  let p = 0;
  let l = 0;
  for (let h = 0; h < mat.length; h++) {
    for (let a = 0; a < mat[h]!.length; a++) {
      const cell = mat[h]![a]!;
      for (const leg of legs) {
        const m = (side === "home" ? h - a : a - h) + leg.line;
        if (Math.abs(m) < 1e-9) p += cell * leg.stake;
        else if (m > 0) w += cell * leg.stake;
        else l += cell * leg.stake;
      }
    }
  }
  return { w, p, l };
}

/** Settlement EV for a shipped p = P(win | no push). */
const settledEv = (s: { p: number }, prob: number, odds: number): number =>
  (1 - s.p) * (prob * odds - 1);

// Club Deportivo Eldense v Real Oviedo, golden 2026-10-02: the fixture's own λ
// and ρ as `analyzeFixture` computes them, and the real DNB prices 1.71 / 2.05.
const ELD_LH = 0.76373895016929;
const ELD_LA = 1.0483231980526544;
const ELD_RHO = -0.13;

describe("pushAwareEvOf — p is P(win | no push)", () => {
  it("DNB Away @2.05 (Eldense): EV is (1-P(draw))·(p·odds-1), not the push-share split", () => {
    const [, qAway] = devig2(1.71, 2.05) as [number, number];
    const s = settle(ELD_LH, ELD_LA, ELD_RHO, "away", 0);
    const expected = settledEv(s, qAway, 2.05);
    // A bet priced at the book's own de-vigged fair cannot lose more than the
    // two-way margin (7.3%) — the old split reported roughly -30% here.
    expect(expected).toBeGreaterThan(-(1 / 1.71 + 1 / 2.05 - 1));
    expect(pushAwareEvOf("dnb_away", qAway, 2.05, ELD_LH, ELD_LA, ELD_RHO)).toBeCloseTo(
      expected,
      10
    );
  });

  it("equals the brute-force settlement EV when p is the grid's own conditional", () => {
    // p = W/(W+L) makes (1-π)(p·odds-1) collapse to W(odds-1) - L exactly, so
    // this pins the formula to the settlement itself, line by line.
    const cases: Array<[string, "home" | "away", number, number]> = [
      ["dnb_home", "home", 0, 1.76],
      ["dnb_away", "away", 0, 2.05],
      ["ah_home_minus1", "home", -1, 1.49], // whole line, pushes on a 1-goal margin
      ["ah_away_plus1", "away", 1, 1.6],
      ["ah_home_minus025", "home", -0.25, 1.95], // quarter: half refunds on a draw
      ["ah_away_plus075", "away", 0.75, 1.8], // quarter: half refunds on a 1-goal loss
      ["ah_home_minus25", "home", -2.25, 2.4], // quarter: half refunds on a 2-goal win
    ];
    for (const [mt, side, line, odds] of cases) {
      const s = settle(ELD_LH, ELD_LA, ELD_RHO, side, line);
      expect(s.p, mt).toBeGreaterThan(0);
      const pCond = s.w / (s.w + s.l);
      const bruteEv = s.w * (odds - 1) - s.l;
      expect(pushAwareEvOf(mt, pCond, odds, ELD_LH, ELD_LA, ELD_RHO), mt).toBeCloseTo(bruteEv, 10);
    }
  });

  it("is plain p·odds-1 on a market that cannot push", () => {
    for (const mt of ["over25", "ah_home_minus05", "ah_away_plus15", "dc_1x"]) {
      expect(pushAwareEvOf(mt, 0.55, 1.9, ELD_LH, ELD_LA, ELD_RHO)).toBeCloseTo(0.55 * 1.9 - 1, 12);
    }
  });
});

/* ══ Wiring: the caller in analyzeFixture ═══════════════════════════════════ */

const GOLDEN_SIDECAR = join(
  dirname(fileURLToPath(import.meta.url)),
  "../../../docs/evidence/golden/2026-10-02/sportybet_sidecar_2026-10-02.reparsed.json.gz"
);
const GOLDEN_NOW = new Date("2026-10-02T08:57:00Z"); // runtime GOLDEN_NOW_UTC

describe("analyzeFixture ships the settlement EV on push-capable legs (golden 2026-10-02)", () => {
  const events = (
    JSON.parse(gunzipSync(readFileSync(GOLDEN_SIDECAR)).toString("utf8")) as {
      events: Array<Record<string, unknown>>;
    }
  ).events;

  // Real fixtures whose analysis carries a DNB or whole-line AH candidate.
  const cases: Array<[string, string]> = [
    ["Lilla Torg FF", "dnb_home"],
    ["Encarnacion FC", "dnb_away"],
    ["Al Wasl FC", "ah_home_minus1"],
  ];

  it.each(cases)("%s %s", (home, mt) => {
    const raw = events.find((e) => String(e.home) === home);
    if (raw == null) throw new Error(`${home} is not in the golden sidecar`);
    const parsed = parseSidecarEvent(raw);
    if (parsed == null) throw new Error(`parseSidecarEvent rejected ${home}`);
    const a = analyzeFixture(toOracleEngineFixture(parsed.event), GOLDEN_NOW);
    const c = a.candidates.find((x) => x.marketType === mt);
    if (c == null) throw new Error(`${home}: no ${mt} candidate`);
    const line = mt === "ah_home_minus1" ? -1 : 0;
    const side = mt.includes("home") ? "home" : "away";
    const s = settle(a.lH, a.lA, a.ensemble.rho, side, line);
    expect(c.ev).toBeCloseTo(settledEv(s, c.modelProb, c.bookOdds), 10);
  });

  // The Under→AH pivot prices its own legs (`buildUnderPivotCandidates`). Its
  // shipped `modelProb` is the same conditional blend, so the same EV applies.
  // [2026-10-05] Belgium's pivot row is displaced by its own DNB row once its
  // phantom AH -0.5 row (de-vigged against the AH 0 pair) is gone; Racing Club
  // is a DNB Home pivot on the same slate.
  it.each([
    ["Racing Club", "dnb_home"],
    ["CA San Lorenzo de Almagro", "dnb_home"],
  ])("pivot row: %s %s", (home, mt) => {
    const raw = events.find((e) => String(e.home) === home);
    if (raw == null) throw new Error(`${home} is not in the golden sidecar`);
    const parsed = parseSidecarEvent(raw);
    if (parsed == null) throw new Error(`parseSidecarEvent rejected ${home}`);
    const a = analyzeFixture(toOracleEngineFixture(parsed.event), GOLDEN_NOW);
    const c = a.candidates.find((x) => x.marketType === mt && x.regime === "pivot");
    if (c?.lambda == null) throw new Error(`${home}: no ${mt} pivot row`);
    const s = settle(c.lambda.lH, c.lambda.lA, c.lambda.rho, "home", 0);
    expect(c.ev).toBeCloseTo(settledEv(s, c.modelProb, c.bookOdds), 10);
  });
});
