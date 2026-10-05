// [2026-10-05] Asian-handicap legs: the model probability, the pivot's EV, the
// push-capable predicate and the de-vig reference must all be on the SAME unit
// the push-aware EV reads — P(win | no push) — and priced against the rung's
// OWN two-way market.
//
// 1. `marketProbFromLambda` priced whole/quarter AH as W + ½P. `pushAwareEvOf`
//    (#166) reads its `prob` as W/(W+L), so a whole line with a fat push mass
//    (ah_away_minus1 @2.30, λ 1.0/1.6, ρ −0.13) shipped −8.98% for a −15.03% bet.
// 2. `planUnderPivot` ranked and logged on the old share split (p − pPush),
//    contradicting the row it shipped (Belgium DNB: log −11.27%, row ≈ −3.7%).
// 3. `isPushCapableMarket` decoded "025"/"075"/"25" arithmetically, so every
//    quarter rung (0.25, 0.75, 2.25) was treated as outright by S1.
// 4. Every ah_ rung de-vigged against the TYPED main-line pair (`odds.ah`),
//    whatever line the rung was: Belgium AH Home −0.5 @1.57 was referenced to
//    the AH 0 pair (0.769) instead of its own −0.5 pair (0.610).
//
// Expectations are DERIVED from a brute-force settlement over the pricer's own
// Dixon-Coles grid and from the catalogue's own prices, never pinned.

import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { gunzipSync } from "node:zlib";
import { describe, expect, it } from "vitest";
import { toOracleEngineFixture } from "../../runtime/src/oracleBetMarketSlate.js";
import { parseSidecarEvent } from "../../runtime/src/selectFixtures.js";
import type { MarketType } from "../src/marketsV3/marketTypes.js";
import {
  AH_LADDER,
  analyzeFixture,
  buildMatrix,
  CATALOGUE_COMPLEMENT,
  devig2,
  MARKET_LABELS,
  marketProbFromLambda,
  type OracleEngineFixture,
  pushAwareEvOf,
  pushFractionOf,
  scanCataloguePrices,
} from "../src/marketsV3/oracleBetMarketEngine.js";
import { isPushCapableMarket, planUnderPivot } from "../src/marketsV3/selectionV3.js";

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

const cap99 = (p: number): number => Math.min(0.99, Math.max(0.01, p));

/** (side, line received) of an AH type, read off `AH_LADDER` (the routing table). */
function sideLineOf(mt: string): { side: "home" | "away"; line: number } {
  const e = AH_LADDER.find(([, hG, hR, aR, aG]) => [hG, hR, aR, aG].includes(mt as MarketType));
  if (e == null) throw new Error(`${mt} not in AH_LADDER`);
  const [abs, hG, hR, aR] = e;
  if (mt === hG) return { side: "home", line: -abs };
  if (mt === hR) return { side: "home", line: abs };
  if (mt === aR) return { side: "away", line: abs };
  return { side: "away", line: -abs };
}

const ALL_AH = AH_LADDER.flatMap(([, a, b, c, d]) => [a, b, c, d]);

/* ══ 1. Model unit ══════════════════════════════════════════════════════════ */

describe("marketProbFromLambda — AH is P(win | no push)", () => {
  it("ah_away_minus1 @2.30 (λ 1.0/1.6, ρ −0.13): the EV it feeds is the settlement EV", () => {
    const s = settle(1.0, 1.6, -0.13, "away", -1);
    const bruteEv = s.w * (2.3 - 1) - s.l;
    expect(bruteEv).toBeCloseTo(-0.1503, 4);
    const p = marketProbFromLambda(1.0, 1.6, "ah_away_minus1", -0.13) as number;
    expect(p).toBeCloseTo(s.w / (s.w + s.l), 10);
    expect(pushAwareEvOf("ah_away_minus1", p, 2.3, 1.0, 1.6, -0.13)).toBeCloseTo(bruteEv, 10);
  });

  it.each(ALL_AH)("%s equals the stake-weighted W/(W+L) off the grid", (mt) => {
    for (const [lH, lA] of [
      [1.9, 1.1],
      [0.8, 1.7],
    ] as const) {
      const { side, line } = sideLineOf(mt);
      const s = settle(lH, lA, -0.13, side, line);
      expect(marketProbFromLambda(lH, lA, mt, -0.13), `${mt} @ ${lH}/${lA}`).toBeCloseTo(
        cap99(s.w / (s.w + s.l)),
        10
      );
    }
  });
});

/* ══ 3. Push-capable predicate ══════════════════════════════════════════════ */

describe("isPushCapableMarket — reads the AH digit table, not arithmetic", () => {
  it("quarter rungs (0.25 / 0.75 / 2.25) can refund", () => {
    for (const mt of ["ah_home_minus025", "ah_away_plus075", "ah_home_minus25", "ah_away_plus25"])
      expect(isPushCapableMarket(mt), mt).toBe(true);
  });
  it("half rungs (0.5 / 1.5 / 3.5) cannot", () => {
    for (const mt of ["ah_home_minus05", "ah_away_plus15", "ah_home_minus35", "ah_away_plus35"])
      expect(isPushCapableMarket(mt), mt).toBe(false);
  });
  it.each(ALL_AH)("%s agrees with the grid's own push fraction", (mt) => {
    expect(isPushCapableMarket(mt)).toBe(pushFractionOf(mt, 1.4, 1.2, -0.13) > 0);
  });
});

/* ══ 2. Pivot ranks on the settlement EV ════════════════════════════════════ */

describe("planUnderPivot ranks on the caller's settlement EV", () => {
  it("a leg carrying `ev` is ranked and gated on that ev, not the share split", () => {
    const base = {
      side: "home" as const,
      fair: 0.5,
      margin: 0.05,
      corroborationCount: 3,
      contradictingCount: 0,
      dataWeightPositive: true,
      dataSources: 3,
    };
    // Anchor + 3 others, all favouring home (S clears the side bar).
    const comps = [
      "market-1x2-logit",
      "xg-goal-difference",
      "season-goal-diff",
      "recent5-goal-diff",
    ].map((id) => ({ id, weight: 0.1, raw: 1.5, note: "" }));
    const decision = planUnderPivot(
      { underLabel: "Under 2.5", pUnder25: 0.7, mu: 2, underPassesS1: false },
      comps,
      [
        // Share split says ≈ −21%, settlement says +4%.
        {
          ...base,
          marketType: "ah_home_plus1",
          label: "AH Home +1",
          line: 1,
          odds: 1.5,
          pWin: 0.4,
          pPush: 0.3,
          ev: 0.04,
        },
      ]
    );
    expect(decision?.rankedLegs[0]?.pushAwareEv).toBeCloseTo(0.04, 12);
  });
});

/* ══ Wiring through analyzeFixture (golden 2026-10-02) ══════════════════════ */

const GOLDEN_SIDECAR = join(
  dirname(fileURLToPath(import.meta.url)),
  "../../../docs/evidence/golden/2026-10-02/sportybet_sidecar_2026-10-02.reparsed.json.gz"
);
const GOLDEN_NOW = new Date("2026-10-02T08:57:00Z");
const events = (
  JSON.parse(gunzipSync(readFileSync(GOLDEN_SIDECAR)).toString("utf8")) as {
    events: Array<Record<string, unknown>>;
  }
).events;

function fixtureOf(home: string): OracleEngineFixture {
  const raw = events.find((e) => String(e.home) === home);
  if (raw == null) throw new Error(`${home} is not in the golden sidecar`);
  const parsed = parseSidecarEvent(raw);
  if (parsed == null) throw new Error(`parseSidecarEvent rejected ${home}`);
  return toOracleEngineFixture(parsed.event);
}

/** Silence + capture the engine's stdout reports while `fn` runs. */
function captureStdout<T>(fn: () => T): { out: string; value: T } {
  const orig = process.stdout.write.bind(process.stdout);
  let out = "";
  process.stdout.write = ((s: string | Uint8Array) => {
    out += String(s);
    return true;
  }) as typeof process.stdout.write;
  try {
    const value = fn();
    return { out, value };
  } finally {
    process.stdout.write = orig;
  }
}

describe("analyzeFixture ships the conditional AH model (W≠L legs)", () => {
  // Real whole-line rows: a 1-goal margin refunds, so W+½P ≠ W/(W+L).
  it.each([
    ["Al Wasl FC", "ah_home_minus1"],
    ["Atletico FC Cali", "ah_away_minus1"],
  ])("%s %s", (home, mt) => {
    const fx = fixtureOf(home);
    const a = captureStdout(() => analyzeFixture(fx, GOLDEN_NOW)).value;
    const c = a.candidates.find((x) => x.marketType === mt && x.regime !== "pivot");
    if (c == null || c.marketFair == null) throw new Error(`${home}: no ${mt} row`);
    const { side, line } = sideLineOf(mt);
    const s = settle(a.lH, a.lA, a.ensemble.rho, side, line);
    expect(s.p).toBeGreaterThan(0.1); // the push mass that separates the two units
    // Reconstruct the shipped probability from the engine's documented blend
    // (wModel, σ damping, card factor) on the CONDITIONAL model leg.
    const pModel = s.w / (s.w + s.l);
    const q = c.marketFair;
    const minN = Math.min(fx.nHome ?? 99, fx.nAway ?? 99);
    const damp = minN < 3 ? 0.4 : minN < 6 ? 0.6 : 1;
    const w =
      Math.min(0.4, 0.15 + 0.15 * Math.min(1, c.dqs / 100) + (c.lambda?.hasRealXg ? 0.1 : 0)) *
      damp;
    const blended = Math.max(0.01, Math.min(0.99, (1 - w) * q + w * pModel));
    const cards = fx.stats?.cards;
    const C =
      cards?.home?.yellowAvg != null && cards?.away?.yellowAvg != null
        ? cards.home.yellowAvg +
          cards.away.yellowAvg +
          (cards.home.redAvg ?? 0) +
          (cards.away.redAvg ?? 0)
        : null;
    const cf = C != null && C > 0 ? Math.min(1, Math.max(0.85, 1 - (C - 4) / 10)) : 1;
    const sigma = Math.min(0.2, 0.5 * Math.abs(pModel - q));
    const pAdj = cap99(q + (blended - q) * (1 - sigma) * cf);
    expect(c.modelProb).toBeCloseTo(pAdj, 9);
    expect(c.ev).toBeCloseTo((1 - s.p) * (c.modelProb * c.bookOdds - 1), 10);
  });

  // Was Belgium DNB Home (log -11.27%, row -3.70%); after the AH de-vig fix
  // Belgium's own DNB row displaces its pivot duplicate, so Racing Club (a DNB
  // pivot that fails S1 on EV, hence logs it) carries the check.
  it("the pivot's logged EV is the EV of the row it ships (Racing Club DNB Home)", () => {
    const { out, value: a } = captureStdout(() =>
      analyzeFixture(fixtureOf("Racing Club"), GOLDEN_NOW)
    );
    const c = a.candidates.find((x) => x.regime === "pivot");
    if (c == null) throw new Error("Racing Club: no pivot row");
    const line = out.split("\n").find((l) => l.includes("Racing Club") && l.includes("pivoted to"));
    const m = line ? /EV (-?\d+\.\d+)%/.exec(line) : null;
    if (m == null) throw new Error(`no pivot EV in the log: ${line}`);
    expect(Number(m[1])).toBeCloseTo(c.ev * 100, 2);
  });
});

/* ══ 4. Each rung is referenced to its OWN two-way market ═══════════════════ */

describe("analyzeFixture de-vigs each AH rung against its own pair", () => {
  // The typed block quotes ONE line (Al Wasl: home -0.5); the shipped rung is
  // another (-1, +1, -1 away). Each must be referenced to its own pair.
  it.each([["Al Wasl FC"], ["Ranheim"], ["Atletico FC Cali"], ["Poland"]])("%s", (home) => {
    const fx = fixtureOf(home);
    const a = captureStdout(() => analyzeFixture(fx, GOLDEN_NOW)).value;
    const cat = scanCataloguePrices(fx);
    const rows = a.candidates.filter((x) => x.marketType.startsWith("ah_") && x.regime !== "pivot");
    expect(rows.length).toBeGreaterThan(0);
    for (const c of rows) {
      const mt = c.marketType as MarketType;
      const self = cat[mt];
      const other = cat[CATALOGUE_COMPLEMENT[mt] as MarketType];
      if (self == null || other == null) throw new Error(`${home} ${mt}: no catalogue pair`);
      expect(c.bookOdds, `${home} ${mt} price`).toBe(self);
      expect(c.marketFair, `${home} ${mt} fair`).toBeCloseTo(devig2(self, other)![0], 10);
    }
  });

  it("a rung the typed block does not quote is never priced off it (FC Aarau)", () => {
    // typed line +0.5 is home +0.5 / away −0.5; ah_away_plus05 is a different bet.
    const fx = fixtureOf("FC Aarau");
    const a = captureStdout(() => analyzeFixture(fx, GOLDEN_NOW)).value;
    const cat = scanCataloguePrices(fx);
    for (const c of a.candidates.filter((x) => x.marketType.startsWith("ah_"))) {
      const { side, line } = sideLineOf(c.marketType);
      const typedLine = fx.odds?.ah?.line;
      const onTyped =
        typedLine != null && (side === "home" ? line === typedLine : line === -typedLine);
      expect(
        onTyped || cat[c.marketType as MarketType] != null,
        `${c.marketType} ${MARKET_LABELS[c.marketType as MarketType]}`
      ).toBe(true);
    }
  });
});
