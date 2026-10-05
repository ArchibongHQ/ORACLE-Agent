/** Shin (1993) de-vig with the 1/booksum term — TS half of the parity pin.
 *
 *    p_i(z) = ( √(z² + 4(1−z)·q_i²/B) − z ) / ( 2(1−z) ),  q_i = 1/o_i, B = Σq
 *
 *  (Štrumbelj 2014; R `implied::shin_func`; penaltyblog `_shin_func`.) The
 *  fixture is shared with `tools/oracle_engine/test_shin_devig.py`, so both
 *  engines are pinned to the same numbers. Its `external` cases are the
 *  mberk/shin README outputs (independent Rust, Jullien–Salanié iteration). */
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { devigShin } from "../src/core/index.js";
import { SHIN_Z_MAX, shinDevig3, shinSolve } from "../src/marketsV3/oracleBetMarketEngine.js";

const REF = JSON.parse(
  readFileSync(
    join(dirname(fileURLToPath(import.meta.url)), "fixtures", "shin_reference.json"),
    "utf8"
  )
) as {
  tolerances: { prob: number; z: number };
  cases: Array<{ name: string; odds: number[]; z: number; probs: number[] }>;
};

const proportional = (odds: number[]): number[] => {
  const inv = odds.map((o) => 1 / o);
  const s = inv.reduce((a, b) => a + b, 0);
  return inv.map((v) => v / s);
};
const book = (p: number[], margin: number): number[] => p.map((v) => 1 / (v * (1 + margin)));

describe("Shin de-vig matches the shared reference fixture", () => {
  for (const c of REF.cases) {
    it(c.name, () => {
      const r = shinSolve(c.odds);
      expect(r).not.toBeNull();
      expect(Math.abs(r!.z - c.z)).toBeLessThanOrEqual(REF.tolerances.z);
      r!.probs.forEach((p, i) => {
        expect(Math.abs(p - c.probs[i]!)).toBeLessThanOrEqual(REF.tolerances.prob);
      });
      expect(Math.abs(r!.probs.reduce((a, b) => a + b, 0) - 1)).toBeLessThanOrEqual(1e-12);
      expect(r!.z).toBeGreaterThanOrEqual(0);
      expect(r!.z).toBeLessThan(1);
      if (c.odds.length === 3) {
        const [a, b, d] = c.odds as [number, number, number];
        expect(shinDevig3(a, b, d)).toEqual(r!.probs);
        expect(devigShin(c.odds)).toEqual(r!.probs);
      }
    });
  }
});

describe("Shin de-vig properties", () => {
  it("booksum ≈ 1 → z ≈ 0 and probabilities ≈ normalised implied", () => {
    const odds = book([0.5, 0.3, 0.2], 1e-6);
    const r = shinSolve(odds)!;
    expect(r.z).toBeLessThan(1e-5);
    proportional(odds).forEach((p, i) => {
      expect(Math.abs(r.probs[i]! - p)).toBeLessThanOrEqual(1e-6);
    });
  });

  it("z is strictly increasing in the margin; the longshot is shaded below proportional", () => {
    const truth = [0.55, 0.27, 0.18];
    const zs = [0.01, 0.03, 0.05, 0.08, 0.12].map((m) => {
      const odds = book(truth, m);
      const r = shinSolve(odds)!;
      expect(r.probs[2]!).toBeLessThan(proportional(odds)[2]!);
      return r.z;
    });
    for (let i = 1; i < zs.length; i++) expect(zs[i]!).toBeGreaterThan(zs[i - 1]!);
    expect(zs[zs.length - 1]!).toBeLessThan(SHIN_Z_MAX);
  });

  it("carries the /booksum term (1.2/6/12 no longer solves to the z=0.10252 pin)", () => {
    const r = shinSolve([1.2, 6.0, 12.0])!;
    expect(Math.abs(r.probs[0]! - 0.8244)).toBeGreaterThan(0.02);
    expect(r.z).toBeCloseTo(0.04468815169314835, 9);
  });

  it("refuses vig-free and malformed books", () => {
    expect(shinSolve([4, 4, 4])).toBeNull();
    expect(shinSolve([2, 2])).toBeNull();
    expect(shinSolve([1.5, 1.0, 3.0])).toBeNull();
    expect(shinSolve([2])).toBeNull();
  });
});
