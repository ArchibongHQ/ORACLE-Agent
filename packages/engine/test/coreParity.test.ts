/** [2026-10-02 — ORACLE overhaul Phase 4 / T1] The TS≡Python parity contract,
 *  engine-#1 side.
 *
 *  Engine #1 is this TypeScript pricer (`packages/engine/src/core`), engine #2 is
 *  `tools/oracle_engine/core.py`. They are two implementations of ONE
 *  probability core, so a disagreement is a bug in one of them rather than an
 *  argument about which book is right. The contract is
 *  `docs/evidence/golden/2026-10-02/parity_cases.json`, generated once from the
 *  TS side; `tools/oracle_engine/test_core_parity.py` is the half that matters
 *  — it recomputes every number in Python and fails on drift.
 *
 *  DIRECTION: **TS ⇒ Python.** This file therefore does the OTHER half of the
 *  job: it proves the frozen contract still faithfully records the TS core, so
 *  a hand-edited, stale or accidentally-regenerated-with-different-constants
 *  file cannot quietly turn the Python check into a no-op. If these tests fail
 *  on a core change, regenerate the contract FROM the TS side and read the diff
 *  before accepting it — never edit the numbers to make them pass.
 *
 *  TOLERANCES (plan T1): 0.5pp on probabilities, 0.02 on λ. λ is a CONTRACT
 *  INPUT here (see the Python twin's docstring for why it cannot be an
 *  estimator claim: the two λ ensembles differ by design and by up to 0.58
 *  goals on the frozen board). Everything DOWNSTREAM of a fixed λ is asserted.
 */
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import {
  blendProbability,
  DC_RHO_DEFAULT,
  DevigInputError,
  devigPower,
  devigProportional,
  devigShin,
  dixonColesGrid,
  type Grid,
  MIRROR_ALPHA,
  type ModelMarket,
  marginOf,
  modelProbability,
} from "../src/core/index.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const PARITY_PATH = join(
  HERE,
  "..",
  "..",
  "..",
  "docs",
  "evidence",
  "golden",
  "2026-10-02",
  "parity_cases.json"
);

/** Plan T1 tolerances, read FROM the contract so the two sides cannot drift
 *  apart on the threshold either. */
const CONTRACT = JSON.parse(readFileSync(PARITY_PATH, "utf8")) as {
  schema: string;
  fixtureCount: number;
  marketsPerFixture: string[];
  tolerances: { probPp: number; lambdaAbs: number };
  mirrorAlpha: number;
  cases: Array<{
    eventId: string;
    home: string | null;
    away: string | null;
    rho: number;
    lambda: { lh: number; la: number; total: number };
    markets: Array<{
      key: string;
      method: "power" | "shin";
      present: boolean;
      odds?: number[] | null;
      margin?: number | null;
      fair?: number[] | null;
      fairProportional?: number[] | null;
      quotedSide?: number | null;
      model?: ModelMarket | null;
      pModel?: number | null;
      pPush?: number | null;
      pBlend?: number | null;
    }>;
  }>;
};

const TOL = CONTRACT.tolerances.probPp;
const CASES = CONTRACT.cases;

/** Worst absolute probability gap the TS core shows against the contract, in
 *  probability units — surfaced in the report so a near-miss is visible rather
 *  than only "passed"/"failed". */
function maxAbsGap(compare: (caseIndex: number, marketIndex: number) => number): number {
  let worst = 0;
  CASES.forEach((c, ci) => {
    c.markets.forEach((_m, mi) => {
      const d = Math.abs(compare(ci, mi));
      if (d > worst) worst = d;
    });
  });
  return worst;
}

const gridFor = (caseIndex: number): Grid => {
  const c = CASES[caseIndex]!;
  return dixonColesGrid(c.lambda.lh, c.lambda.la, c.rho);
};

describe("T1 — the contract file is a faithful record of the TS core", () => {
  it("is shaped as promised: 30 fixtures x 12 markets, plan tolerances", () => {
    expect(CONTRACT.schema).toBe("oracle-core-parity/1");
    expect(CONTRACT.fixtureCount).toBe(30);
    expect(CASES).toHaveLength(30);
    expect(CONTRACT.marketsPerFixture).toHaveLength(12);
    expect(CONTRACT.tolerances.probPp).toBe(0.005); // 0.5pp
    expect(CONTRACT.tolerances.lambdaAbs).toBe(0.02);
    expect(CONTRACT.mirrorAlpha).toBe(MIRROR_ALPHA);
    for (const c of CASES) {
      expect(c.markets).toHaveLength(12);
      expect(c.lambda.lh).toBeGreaterThan(0);
      expect(c.lambda.la).toBeGreaterThan(0);
      expect(c.rho).toBe(DC_RHO_DEFAULT);
    }
  });

  it("reproduces every de-vigged fair vector (power for n-way, shin for 1X2)", () => {
    let checked = 0;
    let worst = 0;
    for (const c of CASES) {
      for (const m of c.markets) {
        if (!m.present || !m.odds || !m.fair) continue;
        const got = m.method === "shin" ? devigShin(m.odds) : devigPower(m.odds);
        expect(got).toHaveLength(m.fair.length);
        got.forEach((v, i) => {
          worst = Math.max(worst, Math.abs(v - m.fair![i]!));
          expect(Math.abs(v - m.fair![i]!)).toBeLessThanOrEqual(TOL);
        });
        // every de-vig is a distribution, on both sides
        expect(Math.abs(got.reduce((s, v) => s + v, 0) - 1)).toBeLessThanOrEqual(1e-9);
        expect(Math.abs(marginOf(m.odds) - m.margin!)).toBeLessThanOrEqual(1e-6);
        checked++;
      }
    }
    expect(checked).toBe(360);
    // The realised gap, asserted so a future drift cannot creep in silently
    // inside the tolerance band without anyone noticing how close it got.
    expect(worst).toBeLessThanOrEqual(1e-6);
  });

  it("reproduces the proportional baseline on every book", () => {
    let checked = 0;
    for (const c of CASES) {
      for (const m of c.markets) {
        if (!m.present || !m.odds || !m.fairProportional) continue;
        const got = devigProportional(m.odds);
        got.forEach((v, i) => {
          expect(Math.abs(v - m.fairProportional![i]!)).toBeLessThanOrEqual(TOL);
        });
        checked++;
      }
    }
    expect(checked).toBe(360);
  });

  it("reproduces every grid model probability and push split", () => {
    let checked = 0;
    for (let ci = 0; ci < CASES.length; ci++) {
      const c = CASES[ci]!;
      const grid = gridFor(ci);
      for (const m of c.markets) {
        if (!m.present || !m.model || m.pModel === null) continue;
        const mp = modelProbability(grid, m.model);
        expect(Math.abs(mp.pWin - m.pModel)).toBeLessThanOrEqual(TOL);
        expect(Math.abs(mp.pPush - m.pPush!)).toBeLessThanOrEqual(TOL);
        expect(Math.abs(mp.pWin + mp.pPush + mp.pLose - 1)).toBeLessThanOrEqual(1e-9);
        checked++;
      }
    }
    expect(checked).toBe(330);
  });

  it("reproduces every blend, and the blend only ever moves p TOWARD q", () => {
    let checked = 0;
    for (const c of CASES) {
      for (const m of c.markets) {
        if (!m.present || m.pBlend === null || m.pModel === null) continue;
        const q = m.fair![m.quotedSide!]!;
        const got = blendProbability(q, m.pModel, CONTRACT.mirrorAlpha);
        expect(Math.abs(got - m.pBlend)).toBeLessThanOrEqual(TOL);
        if (m.pModel > q) expect(got).toBeLessThanOrEqual(m.pModel + 1e-12);
        else if (m.pModel < q) expect(got).toBeGreaterThanOrEqual(m.pModel - 1e-12);
        else expect(got).toBeCloseTo(q, 12);
        checked++;
      }
    }
    expect(checked).toBe(330);
  });

  it("is internally consistent (so a hand-edited file fails here first)", () => {
    for (const c of CASES) {
      for (const m of c.markets) {
        if (!m.present || !m.fair || !m.fairProportional) continue;
        // a de-vig is a distribution (the file stores 6dp per leg, so n legs
        // carry up to n x 5e-7 of rounding — 5e-6 covers a three-way book)
        expect(Math.abs(m.fair.reduce((s, v) => s + v, 0) - 1)).toBeLessThanOrEqual(5e-6);
        expect(Math.abs(m.fairProportional.reduce((s, v) => s + v, 0) - 1)).toBeLessThanOrEqual(
          5e-6
        );
        // pBlend is exactly the documented blend of its own inputs (the file
        // stores 6dp, so 1e-5 of slack is the rounding, not a tolerance fudge)
        if (m.pBlend !== null && m.pModel !== null) {
          const q = m.fair[m.quotedSide!]!;
          expect(m.pBlend).toBeCloseTo(blendProbability(q, m.pModel, CONTRACT.mirrorAlpha), 5);
        }
      }
    }
  });

  it("exercises both methods and both degenerate shapes (a green run means work)", () => {
    const methods = new Set(
      CASES.flatMap((c) => c.markets.filter((m) => m.present).map((m) => m.method))
    );
    expect(methods).toEqual(new Set(["power", "shin"]));
    // pushes really occur (AH hcp=0, DNB) — push handling is not untested
    const pushes = CASES.flatMap((c) => c.markets).filter((m) => (m.pPush ?? 0) > 0);
    expect(pushes.length).toBeGreaterThan(50);
  });

  it("keeps the realised parity gap far inside the tolerance", () => {
    const worstFair = maxAbsGap((ci, mi) => {
      const m = CASES[ci]!.markets[mi]!;
      if (!m.present || !m.odds || !m.fair) return 0;
      const got = m.method === "shin" ? devigShin(m.odds) : devigPower(m.odds);
      return Math.max(...got.map((v, i) => Math.abs(v - m.fair![i]!)));
    });
    expect(worstFair).toBeLessThanOrEqual(TOL);
  });
});

describe("T1 — E5: the shrink is toward the MARKET, not a coin flip", () => {
  it("reproduces the plan's required value p=0.80, q=0.73 ⇒ 0.765", () => {
    expect(blendProbability(0.73, 0.8, 0.5)).toBe(0.765);
    // the deleted `0.5 + (p - 0.5) * 0.40` gave 0.62 and capped every shrunk
    // probability at 0.70, so no price below 1.57 could ever pass
    const deleted = 0.5 + (0.8 - 0.5) * 0.4;
    expect(deleted).toBeCloseTo(0.62, 10);
    expect(blendProbability(0.73, 0.8, 0.5)).not.toBeCloseTo(deleted, 2);
  });

  it("is the identity on agreement, the market at alpha 0, the model at alpha 1", () => {
    expect(blendProbability(0.5, 0.5, 0.5)).toBe(0.5);
    expect(blendProbability(0.73, 0.8, 0)).toBe(0.73);
    expect(blendProbability(0.73, 0.8, 1)).toBe(0.8);
  });

  it("is monotone in p and clamps its output to [0,1]", () => {
    const seq = [0.4, 0.5, 0.6, 0.7].map((p) => blendProbability(0.5, p, 0.5));
    expect(seq).toEqual([...seq].sort((a, b) => a - b));
    expect(blendProbability(0.95, 1.5, 0.5)).toBeLessThanOrEqual(1);
    expect(blendProbability(0.05, -0.5, 0.5)).toBeGreaterThanOrEqual(0);
  });

  it("refuses a nonsense weight rather than silently clamping it", () => {
    expect(() => blendProbability(0.5, 0.6, -0.01)).toThrow(DevigInputError);
    expect(() => blendProbability(0.5, 0.6, 1.01)).toThrow(DevigInputError);
    expect(() => blendProbability(Number.NaN, 0.6, 0.5)).toThrow(DevigInputError);
  });
});

describe("T1 — the grid is a distribution and refuses a bad lambda", () => {
  it("normalises to 1 and stays non-negative on every contract lambda", () => {
    for (const c of CASES) {
      const grid = dixonColesGrid(c.lambda.lh, c.lambda.la, c.rho);
      let total = 0;
      for (const v of grid.values()) {
        expect(v).toBeGreaterThanOrEqual(0);
        total += v;
      }
      expect(Math.abs(total - 1)).toBeLessThanOrEqual(1e-9);
    }
  });

  it("throws on a lambda that is not positive and finite", () => {
    for (const bad of [
      [0, 1.2],
      [1.2, -1],
      [Number.NaN, 1.2],
      [1.2, Number.POSITIVE_INFINITY],
    ]) {
      expect(() => dixonColesGrid(bad[0]!, bad[1]!)).toThrow(DevigInputError);
    }
  });

  it("is monotone in lambda — more expected goals, more goals", () => {
    const low = modelProbability(dixonColesGrid(1.0, 1.0), {
      kind: "total",
      line: 2.5,
      side: "over",
    });
    const high = modelProbability(dixonColesGrid(1.8, 1.8), {
      kind: "total",
      line: 2.5,
      side: "over",
    });
    expect(high.pWin).toBeGreaterThan(low.pWin);
  });
});
