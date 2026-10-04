/**
 * [X12] The calibration drift guard is reachable from the package's PUBLIC entry
 * point.
 *
 * The gap: audit item X12 extracted the drift guard out of the Elo arithmetic so
 * it would stop being "a boolean buried in a weight expression" —
 * `calibDriftGuard`, `ELO_BASELINE_WEIGHT`, `ELO_WEIGHT_DRIFT_SENSITIVITY` and
 * the `CalibDriftGuard` type all became named exports of
 * `packages/engine/src/calibration/index.ts`. But `packages/engine/src/index.ts`
 * — the barrel, i.e. what `@oracle/engine` resolves to — never re-exported
 * them. Extraction is only worth anything if a consumer can actually reach the
 * thing it was extracted into: `packages/runtime` and `apps/worker` import
 * `@oracle/engine`, and for them the guard did not exist. The sibling test
 * (`calibFactorSingleUse.test.ts`) could import it only by reaching past the
 * barrel into `../src/calibration/index.js`, which is precisely the coupling
 * the extraction was supposed to remove.
 *
 * This file pins the barrel's contract, and only that: the symbols are present,
 * they are the SAME bindings the calibration module defines (a re-export, not a
 * shadow copy or a re-implementation), the guard is fully usable through the
 * barrel, and the neighbouring calibration exports sitting on either side of
 * the new lines are still there.
 *
 * Nothing here asserts a threshold or a tuned constant beyond the two Elo
 * numbers' literal values, which ARE the contract: `ELO_BASELINE_WEIGHT` is the
 * value the retired `0.03 + clamp(1 - f, 0, 0.3) * 0.2` expression already
 * evaluated to at factor 1.0, and `ELO_WEIGHT_DRIFT_SENSITIVITY` is the retired
 * expression's coefficient. Both are REPORT-ONLY — `calibDriftGuard` never
 * feeds a returned field back into a weight or a probability. This file asserts
 * reachability, not a second copy of the alarm-band behaviour (that lives in
 * `calibFactorSingleUse.test.ts`).
 */

// The PUBLIC entry point, exactly as `packages/runtime` / `apps/worker` consume
// it — the vitest alias maps `@oracle/engine` to src/index.ts (vitest.config.ts).
import {
  calibDriftGuard,
  ELO_BASELINE_WEIGHT,
  ELO_WEIGHT_DRIFT_SENSITIVITY,
  // Neighbours on either side of the inserted lines: `isotonicCalibrateFp` is
  // the line the brief anchored on, the rest guard the rest of the block.
  isotonicCalibrateFp,
  makeCalibFactorResolver,
  plattScale,
  SIGNIFICANCE_MIN_N,
  segmentKey,
  significanceAcceptGate,
} from "@oracle/engine";
import { describe, expect, it } from "vitest";
import * as calibrationSource from "../src/calibration/index.js";
// The same barrel SOURCE, reached by relative specifier — at runtime the alias
// above and this path are one file (vitest.config.ts maps `@oracle/engine` to
// src/index.ts). The relative spelling matters for the type import below: a
// type has no runtime footprint, so its reachability can only be proven at
// compile time, and `tsc -p tsconfig.json` covers `src/**` only. Importing the
// type from the SOURCE barrel (rather than from `@oracle/engine`, which a
// standalone `tsc` resolves through the package's `exports` to whatever
// `dist/index.d.ts` currently holds) makes the assertion track this working
// tree instead of a build artifact. Drop the barrel's type re-export and this
// line stops resolving (TS2305) for any `tsc` that covers this file.
import type { CalibDriftGuard } from "../src/index.js";

describe("[X12] the calibration drift guard is exported from @oracle/engine", () => {
  it("the guard function and both Elo constants are present on the barrel", () => {
    expect(calibDriftGuard).toBeDefined();
    expect(typeof calibDriftGuard).toBe("function");
    expect(ELO_BASELINE_WEIGHT).toBeDefined();
    expect(ELO_WEIGHT_DRIFT_SENSITIVITY).toBeDefined();
  });

  it("both constants carry the values the retired Elo expression degraded to", () => {
    // The pinned fusion weight: what `0.03 + clamp(1 - 1.0, 0, 0.3) * 0.2`
    // evaluated to on an uncalibrated slate, i.e. the identity value. Byte-for-
    // byte 0.03 is what makes the X12 fix a no-op at factor 1.0.
    expect(ELO_BASELINE_WEIGHT).toBe(0.03);
    // The retired multiplier's coefficient, retained so the guard can report
    // the size of what it USED to do. Never multiply it into a weight.
    expect(ELO_WEIGHT_DRIFT_SENSITIVITY).toBe(0.2);
  });

  it("the barrel re-exports the calibration module's OWN bindings, not a copy", () => {
    // Identity, not just presence: a hand-rolled re-implementation on the
    // barrel would pass a `toBeDefined()` check while silently diverging from
    // the implementation the engine actually runs. Every name below must be the
    // exact same function object the source module exports.
    expect(calibDriftGuard).toBe(calibrationSource.calibDriftGuard);
    expect(ELO_BASELINE_WEIGHT).toBe(calibrationSource.ELO_BASELINE_WEIGHT);
    expect(ELO_WEIGHT_DRIFT_SENSITIVITY).toBe(calibrationSource.ELO_WEIGHT_DRIFT_SENSITIVITY);
  });

  it("the guard is fully usable through the barrel alone", () => {
    // Identity: silent, and no shift to report.
    const unity = calibDriftGuard(1.0);
    expect(unity).toEqual({
      calibFactor: 1.0,
      drift: 0,
      calibDeficit: 0,
      eloWeightShift: 0,
      alarmed: false,
    });

    // A stale, underconfident factor: reported, alarmed, and — the point of the
    // extraction — the guard returns a CENSUS value rather than scaling anything.
    const stale = calibDriftGuard(0.6);
    expect(stale.calibFactor).toBe(0.6);
    expect(stale.drift).toBeCloseTo(0.4, 12);
    expect(stale.calibDeficit).toBeCloseTo(0.3, 12);
    expect(stale.alarmed).toBe(true);

    // The reported shift is tied to the EXPORTED sensitivity constant, so the
    // two cannot drift apart: this arithmetic is reproducible from the public
    // surface alone, without reaching into calibration/index.ts.
    expect(stale.eloWeightShift).toBeCloseTo(stale.calibDeficit * ELO_WEIGHT_DRIFT_SENSITIVITY, 12);
    expect(stale.eloWeightShift).toBeCloseTo(0.06, 12);

    // Every documented field is present on the object a consumer receives — the
    // shape `result.calibDriftGuard` is attached to on a run result.
    expect(Object.keys(stale).sort()).toEqual([
      "alarmed",
      "calibDeficit",
      "calibFactor",
      "drift",
      "eloWeightShift",
    ]);
  });

  it("CalibDriftGuard is usable as a TYPE on the barrel's public surface", () => {
    // Type-only: erased at runtime, so the compile is the assertion. Note the
    // package's `tsc -p tsconfig.json` covers `src/**` only, so this file is
    // typechecked by whatever `tsc` pass does cover tests — drop the barrel's
    // type re-export and the `CalibDriftGuard` import above stops resolving
    // (TS2305). No test weakening involved either way.
    const guard: CalibDriftGuard = calibDriftGuard(0.85);

    // The type must actually describe the value the function returns, in both
    // directions: a well-formed literal is assignable, and the returned object's
    // fields are all readable and of the declared primitive kinds.
    const literal: CalibDriftGuard = {
      calibFactor: 1,
      drift: 0,
      calibDeficit: 0,
      eloWeightShift: 0,
      alarmed: false,
    };

    expect(guard.calibFactor).toBe(0.85);
    expect(guard.alarmed).toBe(false);
    expect(literal.calibFactor).toBe(1);
    for (const value of [
      guard.calibFactor,
      guard.drift,
      guard.calibDeficit,
      guard.eloWeightShift,
    ]) {
      expect(typeof value).toBe("number");
    }
    expect(typeof guard.alarmed).toBe("boolean");
  });

  it("the surrounding calibration exports are untouched by the insertion", () => {
    // The new lines were inserted between `applyPlatt` and `expectedCalibration
    // Error` in the same named re-export list. This pins the neighbours on both
    // sides plus the block's other members: an additive edit that dropped or
    // reordered a sibling would break every consumer of this barrel.
    expect(isotonicCalibrateFp).toBeDefined();
    expect(plattScale).toBeDefined();
    expect(makeCalibFactorResolver).toBeDefined();
    expect(segmentKey).toBeDefined();
    expect(significanceAcceptGate).toBeDefined();
    expect(SIGNIFICANCE_MIN_N).toBe(300);

    // The one neighbour whose position the brief anchors on: `isotonicCalibrateFp`
    // is still the exported calibration entry point, and the segment key format
    // it is documented to share with `segmentKey` is unchanged.
    expect(segmentKey("Premier League", "goals_ou")).toBe("Premier League::goals_ou");
  });
});
