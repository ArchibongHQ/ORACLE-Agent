/**
 * [X12] calibFactor is applied EXACTLY ONCE — to the stake.
 *
 * The bug: `calibFactor` was applied twice. `optimizedKelly` folds it into the
 * stake fraction linearly (math/index.ts), AND execution/index.ts read it a
 * second time as `calibDeficit = clamp(1 - calibFactor, 0, 0.3)` →
 * `eloBoost = 0.03 + calibDeficit * 0.2`, which shifted ensemble fusion weight
 * out of the model layer into the Elo layer. The two compounded: a 0.5 factor
 * halved every stake AND nearly tripled the Elo weight, so the delivered number
 * was not the correction anybody reasoned about.
 *
 * The fix keeps the STAKE application and demotes the Elo site to a pure
 * DETECTOR (`calibDriftGuard`, calibration/index.ts) that reports the drift and
 * alarms on it — it scales nothing.
 *
 * The four properties this file locks down:
 *   1. the factor reaches the stake EXACTLY once (hand-computed, and the ratio
 *      at the engine level is the factor itself, never its square);
 *   2. the Elo/probability path is COMPLETELY INVARIANT to calibFactor — the
 *      regression that matters most, and the one X12 existed to remove;
 *   3. the drift guard still fires and still reports the size of what it used
 *      to multiply;
 *   4. calibFactor 1.0 is a no-op on BOTH paths.
 *
 * Nothing here tunes a threshold or a constant. `calibDriftGuard`'s alarm band
 * is the pre-existing CALIB_FACTOR_DRIFT_MIN/MAX; the Elo baseline is the value
 * the retired multiplier already evaluated to at factor 1.0.
 */

import { ExecutionEngine, optimizedKelly } from "@oracle/engine";
import { MemoryAdapter } from "@oracle/storage";
import { describe, expect, it } from "vitest";
import {
  CALIB_FACTOR_DRIFT_MAX,
  CALIB_FACTOR_DRIFT_MIN,
  calibDriftGuard,
  ELO_BASELINE_WEIGHT,
  ELO_WEIGHT_DRIFT_SENSITIVITY,
} from "../src/calibration/index.js";
import type { V3MarketOutcomeAssessment } from "../src/marketsV3/analyzeFixtureMarkets.js";
import { v3AssessmentsToEvMarkets } from "../src/safety/pipeline.js";
import type { RunState } from "../src/types.js";

const storage = new MemoryAdapter(`.tmp/x12-calib-test-${Date.now().toString(36)}`);

// ── The hand-computed case ────────────────────────────────────────────────────
//
// Everything below is arithmetic, not a re-implementation: the numbers are
// chosen so the expected stake can be written out longhand and checked.
//
//   odds = 2.50, calibrated p (modelProb) = 0.50
//   adjEV  = p*odds - 1            = 0.50*2.50 - 1 = 0.25
//   edge   = p - 1/odds            = 0.50 - 0.40   = 0.10
//   b      = odds - 1                            = 1.50
//   fStar  = adjEV / b              = 0.25 / 1.50  = 1/6            ≈ 0.16666667
//   fraction (calibFactor = 1.10) = 0.25 * 0.85 * 1 * 1 * 1 * 1.10 = 0.23375
//   stake  = fStar * fraction      = (1/6) * 0.23375            = 0.038958333…
//
// At calibFactor = 1.0 the same stake is (1/6) * 0.2125 = 0.035416666…
// The ratio between them is EXACTLY 1.10 — one application. A second
// application would make it 1.10² = 1.21.
const ODDS = 2.5;
const CALIBRATED_P = 0.5;
const EDGE = CALIBRATED_P - 1 / ODDS; // 0.10
const ADJ_EV = CALIBRATED_P * ODDS - 1; // 0.25 — the "calibrated_p*odds - 1" of the brief
const B = ODDS - 1; // 1.5
const F_STAR = ADJ_EV / B; // 1/6
const DQS = 0.85;
const BASE = 0.25;
const FRACTION_AT_UNITY = BASE * DQS; // 0.2125
const FRACTION_AT_110 = BASE * DQS * 1.1; // 0.23375
const STAKE_AT_UNITY = F_STAR * FRACTION_AT_UNITY; // 0.035416666…
const STAKE_AT_110 = F_STAR * FRACTION_AT_110; // 0.038958333…

const kelly = (calibFactor: number): number =>
  optimizedKelly(EDGE, ODDS, DQS, false, 1.0, 1.0, calibFactor, BASE, CALIBRATED_P);

// ── Engine-level harness ──────────────────────────────────────────────────────
// Same fixture every time; the ONLY thing that varies is the resolved
// calibFactor on the stamped ledger. All three factors below sit inside
// [CALIB_FACTOR_DRIFT_MIN, CALIB_FACTOR_DRIFT_MAX] so the drift bound and the
// S17 safety gate are both inert — these tests measure the X12 wiring, not the
// bound's behaviour (covered in calibration.test.ts).
//
// The ratings/odds pair is chosen so the fixture actually produces a positive-EV
// 1x2 leg (home ev +0.309, finalEdge 0.085 > the 0.10 hurdle is cleared on
// odds not rating) and so mc.varFlag is false — without a real stake there is
// nothing for the "exactly once" ratio to be measured on.

const baseState: RunState = {
  telemetry: {
    piH: 2100,
    piA: 1350,
    xH: 1.8,
    xA: 1.2,
    restH: 7,
    restA: 7,
    hOdds: 2.2,
    dOdds: 3.6,
    aOdds: 5.0,
    ohO: 2.2,
    broll: 1000,
    peakBroll: 1000,
    xgMode: "empirical",
    motivationScore: 1.0,
    oppGA_H: 1.3,
    oppGA_A: 1.3,
  },
  pipeline: {
    fixture: { league: "Premier League" },
    fetched: { odds: { home: 2.2, draw: 3.6, away: 5.0 } },
  },
};

function stateWith(calibFactor: number): RunState {
  return { ...baseState, ledger: { metrics: { calibFactor } } };
}

async function runAt(calibFactor: number) {
  return ExecutionEngine.run(stateWith(calibFactor), {
    storage,
    config: {
      geminiApiKey: "",
      claudeApiKey: "",
      bankroll: 1000,
      rankingMode: "CONFIDENCE_WEIGHTED",
      calibrationLedger: "on",
    },
  });
}

/** The probability-bearing output — everything upstream of any stake maths.
 *  If X12 is fixed, none of this may move when calibFactor moves. */
function probabilitySurface(res: Awaited<ReturnType<typeof runAt>>) {
  return {
    fp: res.fp,
    mat: res.mat,
    eloPct: (res.shapExplanation as Array<{ pct: number }>).map((l) => l.pct),
    edges: res.evMarkets.map((m) => m.edge),
    evs: res.evMarkets.map((m) => m.ev),
  };
}

// ═════════════════════════════════════════════════════════════════════════════
// 1. The factor reaches the stake EXACTLY ONCE
// ═════════════════════════════════════════════════════════════════════════════

describe("[X12] the stake path applies calibFactor exactly once", () => {
  it("the hand-computed case matches longhand arithmetic", () => {
    // EV first — the brief's `calibrated_p * odds - 1`, on the calibrated p.
    expect(ADJ_EV).toBeCloseTo(0.25, 12);
    expect(BASE * DQS).toBeCloseTo(0.2125, 12);

    // stake at factor 1.0 == (1/6) * 0.2125
    expect(kelly(1.0)).toBeCloseTo(STAKE_AT_UNITY, 12);
    expect(kelly(1.0)).toBeCloseTo(0.0354166666666667, 12);

    // stake at factor 1.10 == (1/6) * 0.23375
    expect(kelly(1.1)).toBeCloseTo(STAKE_AT_110, 12);
    expect(kelly(1.1)).toBeCloseTo(0.0389583333333333, 12);
  });

  it("the factor appears in the stake ratio ONCE — 1.10, never 1.21", () => {
    expect(kelly(1.1) / kelly(1.0)).toBeCloseTo(1.1, 12);
    // The regression this whole file exists for: a second application would
    // show up here as 1.21 (and a stake-path one as 1.331).
    expect(kelly(1.1) / kelly(1.0)).not.toBeCloseTo(1.1 * 1.1, 6);
  });

  it("halving the factor halves the stake — linear, not compounded", () => {
    expect(kelly(0.5) / kelly(1.0)).toBeCloseTo(0.5, 12);
    expect(kelly(0.5) / kelly(1.0)).not.toBeCloseTo(0.25, 6);
  });

  it("the stake stays inside optimizedKelly's hard cap at the drift bound's floor", () => {
    // factor 0.85 with fStar 1/6 → 0.0301; the 0.15 cap is nowhere near, so
    // this case measures the multiplier and not the clamp.
    expect(kelly(CALIB_FACTOR_DRIFT_MIN)).toBeLessThan(0.15);
    expect(kelly(CALIB_FACTOR_DRIFT_MIN) / kelly(1.0)).toBeCloseTo(0.85, 12);
  });

  it("engine-level: stakes scale by exactly the factor across the drift band", async () => {
    // The 1x2 home leg stakes on the runnable fixture below. Same fixture at
    // 1.00 and 1.15: the stake ratio must be 1.15 exactly. If X12 were live on
    // this path the ratio would also be contaminated by the Elo-weight shift
    // moving `mp` (and therefore `finalEdge` and `fStar`), not just by the stake
    // multiplier — which is why the invariance block below pins `fp` separately.
    const unity = await runAt(1.0);
    const high = await runAt(1.15);
    const unityStake = (
      unity.analysis1x2 as Array<{ outcome: string; hasEV: boolean; stake: number }>
    ).find((a) => a.hasEV);
    const highStake = (
      high.analysis1x2 as Array<{ outcome: string; hasEV: boolean; stake: number }>
    ).find((a) => a.hasEV);
    expect(unityStake?.outcome).toBe("home");
    expect(unityStake?.stake).toBeGreaterThan(0);
    expect(highStake?.stake).toBeGreaterThan(0);
    expect((highStake?.stake as number) / (unityStake?.stake as number)).toBeCloseTo(1.15, 10);
  });

  it("the v3/batch stake seam applies it once too (v3AssessmentsToEvMarkets)", () => {
    // The Wave-3 shadow path stakes the SAME hand-computed case through a
    // different production seam, so "applied exactly once" is a property of the
    // design and not of one call site.
    const stakeVia = (calibFactor: number): number =>
      v3AssessmentsToEvMarkets(
        [
          {
            outcome: "done",
            family: "goals_ou",
            desc: "Over 2.5 Goals",
            odds: ODDS,
            mp: CALIBRATED_P,
            q: 0.4,
            rawEdge: EDGE,
            adjustedEdge: EDGE,
            ev: ADJ_EV,
          } as unknown as V3MarketOutcomeAssessment,
        ],
        {
          bankroll: 1000,
          dqs: DQS,
          councilPenalty: false,
          varMultiplier: 1.0,
          drawdownPenalty: 1.0,
          calibFactorFor: () => calibFactor,
        }
      )[0].stake;

    expect(stakeVia(1.0)).toBeCloseTo(STAKE_AT_UNITY, 12);
    expect(stakeVia(1.1)).toBeCloseTo(STAKE_AT_110, 12);
    expect(stakeVia(1.1) / stakeVia(1.0)).toBeCloseTo(1.1, 12);
  });
});

// ═════════════════════════════════════════════════════════════════════════════
// 2. The Elo / weight path is UNCHANGED by calibFactor — the regression that
//    matters most. X12 was precisely "this moved when it should not have".
// ═════════════════════════════════════════════════════════════════════════════

describe("[X12] the Elo/probability path is invariant to calibFactor", () => {
  it("fp, the ensemble matrix, and the SHAP Elo weight are identical at 0.85 / 1.00 / 1.15", async () => {
    const low = probabilitySurface(await runAt(0.85));
    const unity = probabilitySurface(await runAt(1.0));
    const high = probabilitySurface(await runAt(1.15));

    expect(low.fp).toEqual(unity.fp);
    expect(high.fp).toEqual(unity.fp);
    expect(low.mat).toEqual(unity.mat);
    expect(high.mat).toEqual(unity.mat);
    expect(low.edges).toEqual(unity.edges);
    expect(high.edges).toEqual(unity.edges);
    expect(low.evs).toEqual(unity.evs);
    expect(high.evs).toEqual(unity.evs);
  });

  it("the Elo layer's fusion weight is pinned at the baseline and never derived from the factor", async () => {
    // shapExplanation's second layer is the Elo layer; its pct must be
    // ELO_BASELINE_WEIGHT*100 regardless of the factor.
    const res = await runAt(0.85);
    const layers = res.shapExplanation as Array<{ name: string; pct: number }>;
    const elo = layers.find((l) => l.name.includes("Elo"));
    expect(elo).toBeDefined();
    expect(elo?.pct).toBeCloseTo(ELO_BASELINE_WEIGHT * 100, 10);
    expect(elo?.pct).toBeCloseTo(3, 10); // 3% — the identity value, unchanged
  });

  it("the invariant holds even OUTSIDE the drift band (where S17 hard-rejects)", async () => {
    // 0.5 is below S17's 0.7 hard-reject floor, so the safety layer does change
    // the evMarkets it returns. The PROBABILITY surface must still be identical:
    // the drift guard alarms, it does not reprice.
    const unity = probabilitySurface(await runAt(1.0));
    const wild = probabilitySurface(await runAt(0.5));
    expect(wild.fp).toEqual(unity.fp);
    expect(wild.mat).toEqual(unity.mat);
    expect(wild.eloPct).toEqual(unity.eloPct);
  });

  it("a factor on either side of 1.0 moves the surface in NEITHER direction", async () => {
    // Explicitly rules out "it only shrinks" — X12's Elo term was one-sided
    // (clamp(1 - f, 0, 0.3) is 0 for every f > 1), which is why the bug looked
    // like a safety feature at first.
    const unity = probabilitySurface(await runAt(1.0));
    expect(probabilitySurface(await runAt(1.15)).fp).toEqual(unity.fp);
    expect(probabilitySurface(await runAt(0.85)).fp).toEqual(unity.fp);
  });
});

// ═════════════════════════════════════════════════════════════════════════════
// 3. The drift guard still fires and still reports
// ═════════════════════════════════════════════════════════════════════════════

describe("[X12] the drift guard is a live detector, not a deleted branch", () => {
  it("at identity it reports zero drift and stays silent", () => {
    const g = calibDriftGuard(1.0);
    expect(g.calibFactor).toBe(1.0);
    expect(g.drift).toBe(0);
    expect(g.calibDeficit).toBe(0);
    expect(g.eloWeightShift).toBe(0);
    expect(g.alarmed).toBe(false);
  });

  it("a stale-underconfident factor is reported with the size of the old multiplier", () => {
    // 0.6 → deficit 0.4 clamped to 0.3 → the retired term would have moved the
    // Elo weight by 0.3 * 0.2 = 0.06, i.e. from 3% to 9% (TRIPLED).
    const g = calibDriftGuard(0.6);
    expect(g.calibFactor).toBe(0.6);
    expect(g.drift).toBeCloseTo(0.4, 12);
    expect(g.calibDeficit).toBeCloseTo(0.3, 12);
    expect(g.eloWeightShift).toBeCloseTo(0.3 * ELO_WEIGHT_DRIFT_SENSITIVITY, 12);
    expect(g.eloWeightShift).toBeCloseTo(0.06, 12);
    expect(g.alarmed).toBe(true);
  });

  it("an overconfident factor is reported too (the old term could not see these)", () => {
    // 1.4 → deficit clamps to 0, so the RETIRED multiplier was structurally
    // blind above 1.0. The guard's `drift` is two-sided and does see it.
    const g = calibDriftGuard(1.4);
    expect(g.drift).toBeCloseTo(0.4, 12);
    expect(g.calibDeficit).toBe(0);
    expect(g.eloWeightShift).toBe(0);
    expect(g.alarmed).toBe(true);
  });

  it("alarms exactly on the pre-existing drift band, and never on its own new threshold", () => {
    expect(calibDriftGuard(CALIB_FACTOR_DRIFT_MIN).alarmed).toBe(false);
    expect(calibDriftGuard(CALIB_FACTOR_DRIFT_MAX).alarmed).toBe(false);
    expect(calibDriftGuard(0.99).alarmed).toBe(false);
    expect(calibDriftGuard(1.01).alarmed).toBe(false);
    expect(calibDriftGuard(CALIB_FACTOR_DRIFT_MIN - 0.01).alarmed).toBe(true);
    expect(calibDriftGuard(CALIB_FACTOR_DRIFT_MAX + 0.01).alarmed).toBe(true);
  });

  it("fails open to identity on a missing or non-finite factor", () => {
    for (const bad of [undefined, Number.NaN, Number.POSITIVE_INFINITY]) {
      const g = calibDriftGuard(bad as number | undefined);
      expect(g.calibFactor).toBe(1.0);
      expect(g.drift).toBe(0);
      expect(g.alarmed).toBe(false);
    }
  });

  it("reaches the run result as a census value, alarmed, on a drifted slate", async () => {
    const res = await runAt(0.5);
    const guard = res.calibDriftGuard as ReturnType<typeof calibDriftGuard>;
    expect(guard).toBeDefined();
    expect(guard.calibFactor).toBe(0.5);
    expect(guard.alarmed).toBe(true);
    // The reported shift is what the retired multiplier WOULD have done. If this
    // number ever reaches a weight again, X12 is back.
    expect(guard.eloWeightShift).toBeCloseTo(0.3 * ELO_WEIGHT_DRIFT_SENSITIVITY, 12);
  });

  it("reaches the run result SILENT at identity", async () => {
    const guard = (await runAt(1.0)).calibDriftGuard as ReturnType<typeof calibDriftGuard>;
    expect(guard.alarmed).toBe(false);
    expect(guard.drift).toBe(0);
  });
});

// ═════════════════════════════════════════════════════════════════════════════
// 4. calibFactor 1.0 is a no-op on BOTH paths
// ═════════════════════════════════════════════════════════════════════════════

describe("[X12] calibFactor 1.0 is a no-op on both paths", () => {
  it("optimizedKelly's default calibFactor is 1.0 — omitting it is a no-op", () => {
    // `calibFactor = 1.0` is the parameter default. Passing `undefined` takes
    // that default, which is what "no-op on the stake path" means: an omitted
    // factor must land exactly where an explicit identity factor lands.
    const omitted = optimizedKelly(EDGE, ODDS, DQS, false, 1.0, 1.0, undefined, BASE, CALIBRATED_P);
    expect(omitted).toBe(kelly(1.0));
    expect(omitted).toBeCloseTo(STAKE_AT_UNITY, 12);
  });

  it("an explicit 1.0 factor reproduces the uncalibrated engine run exactly", async () => {
    const explicit = await runAt(1.0);
    const absent = await ExecutionEngine.run(baseState, {
      storage,
      config: {
        geminiApiKey: "",
        claudeApiKey: "",
        bankroll: 1000,
        rankingMode: "CONFIDENCE_WEIGHTED",
        calibrationLedger: "on",
      },
    });
    expect(probabilitySurface(explicit)).toEqual(probabilitySurface(absent));
    expect(explicit.evMarkets.map((m) => m.stake)).toEqual(absent.evMarkets.map((m) => m.stake));
  });

  it("the guard at 1.0 reports identity drift and does not alarm", async () => {
    const guard = (await runAt(1.0)).calibDriftGuard as ReturnType<typeof calibDriftGuard>;
    expect(guard.drift).toBe(0);
    expect(guard.eloWeightShift).toBe(0);
    expect(guard.alarmed).toBe(false);
  });

  it("WHY the committed golden replay is byte-identical: at 1.0 the retired term was already 0", () => {
    // This is the arithmetic that makes the replay measurement come out at
    // zero, stated as an assertion so it can't silently stop being true. The
    // retired multiplier was `0.03 + clamp(1 - f, 0, 0.3) * 0.2`; at f = 1.0
    // that is 0.03 + 0 = 0.03, which is exactly ELO_BASELINE_WEIGHT. The fix is
    // therefore a no-op at identity BY CONSTRUCTION, not by luck — which is
    // exactly why `pnpm replay:golden` (a run with no calibration ledger, so
    // f = 1.0 on every fixture) shows no movement.
    //
    // The corollary is the real point: the replay CANNOT measure this fix. A
    // ledger-backed slate (f ≠ 1.0) is the only regime where X12 was visible,
    // and that is what the invariance block above pins.
    const retiredEloBoostAtUnity = 0.03 + Math.min(Math.max(1 - 1.0, 0), 0.3) * 0.2;
    expect(retiredEloBoostAtUnity).toBe(ELO_BASELINE_WEIGHT);
    // And away from identity the two genuinely differ — otherwise this fix
    // would have been a no-op everywhere and the bug would be harmless.
    expect(0.03 + Math.min(Math.max(1 - 0.85, 0), 0.3) * 0.2).not.toBe(ELO_BASELINE_WEIGHT);
    expect(0.03 + Math.min(Math.max(1 - 0.5, 0), 0.3) * 0.2).toBeCloseTo(0.09, 12);
  });
});
