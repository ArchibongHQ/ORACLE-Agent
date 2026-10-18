/**
 * [X12 follow-up] The S17 branch in `familyPenaltyMultiplier` —
 * "calibFactor < 0.7 ⇒ stake ×0.25" — is a SEVERE-MISCALIBRATION SAFETY
 * DOWNGRADE, not a third application of the calibration bias correction.
 *
 * It reads like a third bias correction because it reads the same number that
 * `optimizedKelly` already multiplies the stake by. It is not, and this file is
 * the proof of both halves of that claim.
 *
 * ── Why it is NOT a bias correction ────────────────────────────────────────
 *
 *   1. A bias correction is PROPORTIONAL to the measured bias. This is a
 *      constant step function: 0.699 and 0.01 both yield exactly ×0.25. It
 *      responds to a SEVERITY CLASSIFICATION ("below the 0.7 line"), not to
 *      the size of the divergence. It carries no trace of the factor's value
 *      beyond the boolean that crossed the threshold — the signature of a
 *      threshold, never of a correction. (Pinned below.)
 *   2. It cannot compound. The X12 bug was two sites multiplying the SAME
 *      number, so the delivered correction was the factor SQUARED. Here the
 *      multiplier is a literal `0.25` — the factor is read only to answer
 *      "is it below 0.7?", and that boolean is discarded. Change the factor
 *      from 0.5 to 0.2 and the stake response does not move.
 *   3. It sits behind the drift bound, not in front of it. `calibFactor`
 *      reaches the stake exactly once, in `optimizedKelly` (math/index.ts).
 *      This branch is downstream of that and keyed off a fixed constant.
 *
 * ── Reachability: unreachable TODAY, but only because of the drift guard ────
 *
 *   The branch is currently DEAD on the production path, and this file proves
 *   it empirically rather than by assertion:
 *     - the only production input to S17 is `resData.ledger.metrics.calibFactor`
 *       (safety/index.ts) — `ledger` is stamped from `loadLedgerState()` →
 *       `CalibrationEngine.calculate()`, whose published `calibFactor` has
 *       passed through `boundCalibFactor` and therefore lies in
 *       [CALIB_FACTOR_DRIFT_MIN, CALIB_FACTOR_DRIFT_MAX] = [0.85, 1.15];
 *     - 0.85 > 0.7, so the condition can never be true;
 *     - and the second read, the bare `resData.calibFactor` field, has NO
 *       production writer anywhere in the monorepo — it survives only as
 *       duck-typed legacy from the JSX archive, and today only tests set it.
 *
 *   The important part is WHY it is unreachable. The legacy per-level domain
 *   clamp on the raw win-rate ratio is [0.5, 1.2] — a floor of 0.5, which IS
 *   below 0.7. So when P0-3 wrote this branch (2026-07-10) the condition was
 *   genuinely LIVE. The [Phase 5 drift guard] (2026-10-03) moved the reachable
 *   floor from 0.5 to 0.85 and, in doing so, parked this branch behind a
 *   different guard. `git merge-base --is-ancestor e5bd9d9 7ff440e` → yes.
 *
 *   That makes this a RETAINED FAIL-SAFE, not dead-by-neglect: it is the
 *   penalty-mode counterpart of S17's own legacy-mode hard reject, which is
 *   unreachable for exactly the same reason. Both come back together the moment
 *   the clamp floor moves. It is therefore NOT removed here — deleting it would
 *   strip `penalty` mode (the DEFAULT) of its only severe-miscalibration
 *   response while leaving the legacy-mode veto in place, i.e. it would trade a
 *   currently-unreachable safety control for a real asymmetry.
 *
 * Nothing here tunes a threshold or a constant. The 0.7 boundary and the
 * [0.85, 1.15] clamp are read from their owning modules and asserted against,
 * never re-stated as new numbers.
 */

import { CalibrationEngine, familyPenaltyMultiplier, MLSafetyFilter } from "@oracle/engine";
import { MemoryAdapter } from "@oracle/storage";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { BetRecord, CalibrationMetrics } from "../src/calibration/index.js";
import {
  CALIB_FACTOR_DRIFT_MAX,
  CALIB_FACTOR_DRIFT_MIN,
  resetCalibClampLog,
} from "../src/calibration/index.js";

const engine = new CalibrationEngine(new MemoryAdapter());

/** A family in neither GOALS_FAMILY_LABELS nor RESULT_FAMILY_LABELS, so
 *  `familyPenaltyMultiplier`'s ONLY possible downgrade is the S17 branch —
 *  which makes it a clean probe for "did the miscalibration branch fire?". */
const NEUTRAL_FAMILY = "Cards";

// A league in neither HIGH_UPSET nor HIGH_RELIABILITY, so S13's own penalty
// cannot be mistaken for the S17 one.
const NEUTRAL_LEAGUE = "Reachability Test League";

/** Odds band S1 is happy with, so the run reaches the S17 section at all. */
const SAFE_FETCHED = { odds: { home: 1.5, away: 3.2, draw: 4.0 }, stats: {} };
const SAFE_TELEMETRY = { restH: 6, restA: 5, motivationScore: 0.95 };

/** `resolvedCount` must clear the estimator's MIN_CALIB floor for a factor to
 *  be published at all; below it `calibFactor` is hard-pinned to 1.0. */
const N = 60;

/** The most hostile ledger the estimator can be handed for this question:
 *  modelled at 0.95 and lost every single time. `wins / pSum` = 0 / 57 = 0,
 *  which the LEGACY domain clamp lifts to its own floor of 0.5. 0.5 is BELOW
 *  the 0.7 branch threshold — so on the pre-drift-guard engine this branch
 *  fired. Proving it no longer does is the whole point of this file. */
function losingLedger(): BetRecord[] {
  return Array.from({ length: N }, () => ({
    status: "resolved" as const,
    outcome: "loss" as const,
    mp: 0.95,
    odds: 2.0,
    stakeAmt: 50,
    league: NEUTRAL_LEAGUE,
    homeGoals: 0,
    awayGoals: 2,
  }));
}

/** The mirror image — modelled at 0.05 and won every time, a raw ratio of 20.
 *  Proves the CEILING holds too, so the reachable domain is genuinely the
 *  closed interval and not something that could dip below the floor. */
function winningLedger(): BetRecord[] {
  return Array.from({ length: N }, () => ({
    status: "resolved" as const,
    outcome: "win" as const,
    mp: 0.05,
    odds: 2.0,
    stakeAmt: 50,
    league: NEUTRAL_LEAGUE,
    homeGoals: 2,
    awayGoals: 0,
  }));
}

/** Balanced ledger — modelled 0.5, realised 0.5 → ratio exactly 1.0. */
function balancedLedger(): BetRecord[] {
  return Array.from({ length: N }, (_, i) => ({
    status: "resolved" as const,
    outcome: i % 2 === 0 ? ("win" as const) : ("loss" as const),
    mp: 0.5,
    odds: 2.0,
    stakeAmt: 50,
    league: NEUTRAL_LEAGUE,
    homeGoals: 2,
    awayGoals: 1,
  }));
}

function metricsFor(bets: BetRecord[]): CalibrationMetrics {
  return engine.calculate(bets);
}

// ── 1. The estimator's own floor is what makes the branch unreachable ─────────

describe("[S17] reachability: the drift guard holds the published factor above 0.7", () => {
  beforeEach(() => resetCalibClampLog());

  it("the floor of the drift guard sits ABOVE the 0.7 branch threshold", () => {
    // The structural fact the rest of this file rests on, asserted against the
    // owning module's exported constant rather than a copy of the number.
    expect(CALIB_FACTOR_DRIFT_MIN).toBeGreaterThan(0.7);
  });

  it("a ledger that loses EVERY bet at mp=0.95 publishes the drift floor, not 0.5", () => {
    const errSpy = vi.spyOn(process.stderr, "write").mockImplementation(() => true);
    try {
      const metrics = metricsFor(losingLedger());

      // Without the drift guard this would publish 0.5 (the legacy [0.5, 1.2]
      // domain clamp's floor) — below the 0.7 threshold, so the ×0.25 branch
      // would have fired. This is the assertion that proves the branch is
      // parked behind the guard rather than merely believed to be.
      expect(metrics.calibFactor).toBe(CALIB_FACTOR_DRIFT_MIN);
      expect(metrics.calibFactor).toBeGreaterThan(0.7);

      // The clamp event records what the ledger actually claimed (a raw ratio
      // of 0) and what was published instead.
      const global = metrics.calibFactorClamps.find((c) => c.scope === "global");
      expect(global?.raw).toBe(0);
      expect(global?.bounded).toBe(CALIB_FACTOR_DRIFT_MIN);
    } finally {
      errSpy.mockRestore();
    }
  });

  it("holds the factor at the drift ceiling for a ledger that wins every bet at mp=0.05", () => {
    const errSpy = vi.spyOn(process.stderr, "write").mockImplementation(() => true);
    try {
      const metrics = metricsFor(winningLedger());
      expect(metrics.calibFactor).toBe(CALIB_FACTOR_DRIFT_MAX);
    } finally {
      errSpy.mockRestore();
    }
  });

  it("leaves an exactly-calibrated slate at identity 1.0", () => {
    const metrics = metricsFor(balancedLedger());
    expect(metrics.calibFactor).toBe(1.0);
    expect(metrics.calibFactorClampCount).toBe(0);
  });

  it("no reachable ledger — losing, winning or balanced — publishes below the drift floor", () => {
    const errSpy = vi.spyOn(process.stderr, "write").mockImplementation(() => true);
    try {
      for (const bets of [losingLedger(), winningLedger(), balancedLedger()]) {
        const { calibFactor } = metricsFor(bets);
        expect(calibFactor).toBeGreaterThanOrEqual(CALIB_FACTOR_DRIFT_MIN);
        expect(calibFactor).toBeLessThanOrEqual(CALIB_FACTOR_DRIFT_MAX);
        // The specific fact familyPenaltyMultiplier's branch turns on.
        expect(calibFactor < 0.7).toBe(false);
      }
    } finally {
      errSpy.mockRestore();
    }
  });
});

// ── 2. End-to-end through the real filter, with a REAL metrics object ─────────

describe("[S17] reachability: the real filter never surfaces a sub-0.7 factor", () => {
  beforeEach(() => resetCalibClampLog());

  it("stamping a genuinely-worst-case ledger onto resData.ledger cannot reach the branch", () => {
    const errSpy = vi.spyOn(process.stderr, "write").mockImplementation(() => true);
    try {
      // Build the metrics with the real estimator, then stamp them exactly the
      // way analyze.ts → RunState.ledger → rawRes.ledger → resData.ledger does.
      const metrics = metricsFor(losingLedger());
      const r = new MLSafetyFilter().evaluate(
        SAFE_FETCHED,
        {
          bayesian_lH: 1.6,
          bayesian_lA: 1.0,
          league: NEUTRAL_LEAGUE,
          ledger: { metrics },
        },
        SAFE_TELEMETRY,
        { mode: "penalty" }
      );

      // S17 still evaluated and still published its reading. The drift floor
      // lands EXACTLY on S17's own pass line (`pass: calibFactor >= 0.85`), so
      // a maximally-drifted ledger sits precisely on the boundary rather than
      // under it — and never near the 0.7 hard-reject line below.
      const s17 = r.filters.find((x) => x.id === "S17");
      expect(s17).toBeDefined();
      expect(s17?.pass).toBe(true);
      expect(s17?.hardRejected).toBe(false);
      expect(s17?.reason).toContain(`CF:${CALIB_FACTOR_DRIFT_MIN.toFixed(3)}`);
      expect(r.killCounts.S17).toBeUndefined();
      expect(r.confidence).not.toBe("HARD_REJECT");

      // And the factor handed to the multiplier is the bounded one, which can
      // never satisfy the branch's condition.
      expect(r.penaltySignals.calibFactor).toBe(CALIB_FACTOR_DRIFT_MIN);
      expect(r.penaltySignals.calibFactor).toBeGreaterThan(0.7);
      expect(familyPenaltyMultiplier(NEUTRAL_FAMILY, r.penaltySignals)).toBe(1);
    } finally {
      errSpy.mockRestore();
    }
  });

  it("a maximally-UPWARD drift also stays out of the branch's reach", () => {
    const errSpy = vi.spyOn(process.stderr, "write").mockImplementation(() => true);
    try {
      const metrics = metricsFor(winningLedger());
      const r = new MLSafetyFilter().evaluate(
        SAFE_FETCHED,
        { bayesian_lH: 1.6, bayesian_lA: 1.0, league: NEUTRAL_LEAGUE, ledger: { metrics } },
        SAFE_TELEMETRY,
        { mode: "penalty" }
      );
      expect(r.penaltySignals.calibFactor).toBe(CALIB_FACTOR_DRIFT_MAX);
      expect(familyPenaltyMultiplier(NEUTRAL_FAMILY, r.penaltySignals)).toBe(1);
    } finally {
      errSpy.mockRestore();
    }
  });
});

// ── 3. Exhaustive over the reachable domain ──────────────────────────────────

describe("[S17] the ×0.25 branch cannot fire anywhere in the reachable domain", () => {
  it("familyPenaltyMultiplier ignores calibFactor across all of [0.85, 1.15]", () => {
    const signals = {
      totalXG: 3.0, // clear of the S7 xG dead zone (<= 2.1)
      drawRiskScore: 10, // clear of the drawRisk bands (>= 61)
      redFlag: false,
      highUpsetLeague: false,
      sharpFade: false,
      calibFactor: undefined as number | undefined,
    };

    // Both endpoints, both strict approaches to the endpoints, and a fine
    // sweep across the interior.
    const probes = [
      CALIB_FACTOR_DRIFT_MIN,
      0.8500001,
      0.86,
      0.9,
      0.95,
      1.0,
      1.05,
      1.1,
      1.14,
      1.1499999,
      CALIB_FACTOR_DRIFT_MAX,
    ];
    for (let i = 0; i <= 100; i++) {
      probes.push(
        CALIB_FACTOR_DRIFT_MIN + ((CALIB_FACTOR_DRIFT_MAX - CALIB_FACTOR_DRIFT_MIN) * i) / 100
      );
    }

    for (const calibFactor of probes) {
      expect(familyPenaltyMultiplier(NEUTRAL_FAMILY, { ...signals, calibFactor })).toBe(1);
    }
  });

  it("an absent calibFactor (no ledger, 'off' mode) is also a no-op", () => {
    expect(
      familyPenaltyMultiplier(NEUTRAL_FAMILY, {
        totalXG: 3.0,
        drawRiskScore: 10,
        redFlag: false,
        highUpsetLeague: false,
        sharpFade: false,
        calibFactor: undefined,
      })
    ).toBe(1);
  });
});

// ── 4. Not structurally dead — the guard is retained, and it is a THRESHOLD ──

describe("[S17] the branch is a retained fail-safe, not dead code", () => {
  it("still fires on a factor below 0.7 arriving out-of-band on the legacy field", () => {
    // `resData.calibFactor` is the duck-typed legacy fallback (inherited from
    // the JSX archive). No production writer exists for it — only tests set it.
    // Proving the branch still responds proves it was RETAINED deliberately and
    // is not dead-by-neglect, and that nothing has quietly broken it.
    const r = new MLSafetyFilter().evaluate(
      SAFE_FETCHED,
      {
        bayesian_lH: 1.6,
        bayesian_lA: 1.0,
        league: NEUTRAL_LEAGUE,
        calibFactor: 0.5,
      },
      SAFE_TELEMETRY,
      { mode: "penalty" }
    );
    expect(r.penaltySignals.calibFactor).toBe(0.5);
    expect(familyPenaltyMultiplier(NEUTRAL_FAMILY, r.penaltySignals)).toBe(0.25);
  });

  it("stacks with the other fixture-wide penalties via Math.min, worst-wins", () => {
    // S17's 0.25 is the strongest non-zero downgrade here; a co-firing S11/S13/
    // S16 0.5 must not compound with it into 0.125.
    const base = {
      totalXG: 3.0,
      drawRiskScore: 10,
      redFlag: false,
      highUpsetLeague: false,
      sharpFade: false,
      calibFactor: 0.5,
    };
    expect(familyPenaltyMultiplier(NEUTRAL_FAMILY, base)).toBe(0.25);
    expect(familyPenaltyMultiplier(NEUTRAL_FAMILY, { ...base, redFlag: true })).toBe(0.25);
    expect(familyPenaltyMultiplier(NEUTRAL_FAMILY, { ...base, sharpFade: true })).toBe(0.25);
    expect(
      familyPenaltyMultiplier(NEUTRAL_FAMILY, {
        ...base,
        redFlag: true,
        highUpsetLeague: true,
        sharpFade: true,
      })
    ).toBe(0.25);
  });

  it("responds to the THRESHOLD, not the magnitude — 0.5 and 0.01 respond identically", () => {
    // This is the property that separates a severity downgrade from a bias
    // correction. A correction would scale with the measured divergence; a
    // fixed downgrade returns the same literal for every value past the line.
    const at = (calibFactor: number) =>
      familyPenaltyMultiplier(NEUTRAL_FAMILY, {
        totalXG: 3.0,
        drawRiskScore: 10,
        redFlag: false,
        highUpsetLeague: false,
        sharpFade: false,
        calibFactor,
      });
    expect(at(0.5)).toBe(0.25);
    expect(at(0.1)).toBe(0.25);
    expect(at(0.01)).toBe(0.25);
    // Just over the line it is inert — a hard step, with no taper.
    expect(at(0.7)).toBe(1);
  });

  it("the legacy-mode hard reject below 0.7 is retained in lockstep with the ×0.25", () => {
    // The two are the same condition read through the two safety postures.
    // If this one ever changes, the penalty-mode counterpart must change with
    // it — that is why they are pinned in the same test.
    const hard = new MLSafetyFilter().evaluate(
      SAFE_FETCHED,
      { bayesian_lH: 1.6, bayesian_lA: 1.0, league: NEUTRAL_LEAGUE, calibFactor: 0.5 },
      SAFE_TELEMETRY,
      { mode: "legacy" }
    );
    expect(hard.confidence).toBe("HARD_REJECT");
    expect(hard.killCounts.S17).toBe(1);
  });
});
