/** CalibrationEngine — ported from ORACLE_v2026_8_0.jsx §5, lines 1377-1572.
 *  Rewrite #1: _safeStorage → StoragePort. MathEngine imported for safeNum/clamp/rps. */
import type { StoragePort } from "@oracle/storage";
import { STORAGE_KEYS, withKeyLock } from "@oracle/storage";
import type { MarketFamily } from "../markets/index.js";
import { clamp, estimateDynamicRho, rankedProbabilityScore, safeNum } from "../math/index.js";
import type { ClvSourceQuality, LiquidityTag } from "../types.js";

/** One (league, family) segment's resolved calibFactor, keyed by
 *  `segmentKey(league, family)`. Declared once and shared by
 *  `CalibrationMetrics.segmentCalibFactors` and `calculate()`'s accumulator so
 *  the two can't drift apart. */
export interface SegmentCalibFactor {
  calibFactor: number;
  shrinkage: number;
  n: number;
  accepted: boolean;
  /** [Phase 5 drift guard] The partially-estimated factor that was DISCARDED
   *  because `accepted` is false (n < SIGNIFICANCE_MIN_N). `calibFactor` above
   *  is exactly 1.0 in that case — see `calculate()`'s segment loop.
   *  REPORTING ONLY: never feed this to pricing; `makeCalibFactorResolver`
   *  never reads it. Kept so an operator can see how far off a thin segment
   *  actually was instead of losing the number entirely. */
  belowFloorEstimate?: number;
}

export interface CalibrationMetrics {
  brier: number;
  recentBrier: number;
  rps: number | null;
  recentRPS: number | null;
  logLoss: number | null;
  ece: number | null;
  clv: number;
  roi: number;
  calibFactor: number;
  leagueData: Record<string, unknown>;
  /** [Wave 2, WS2-A] Per-(league,family)-segment calibFactor — two-level
   *  hierarchical shrinkage: a segment's own {wins,pSum} (post-epoch bets only,
   *  see BetRecord.epoch) shrinks toward the league's already-shrunk factor
   *  (leagueData._leagueCalibFactors, itself shrunk toward the global
   *  `calibFactor` above) — segment leans on league which leans on global.
   *  `accepted` gates whether a caller may trust this segment's own factor —
   *  false when the segment has fewer than SIGNIFICANCE_MIN_N resolved bets;
   *  `makeCalibFactorResolver` falls back to league/global when false. Keyed
   *  by `segmentKey(league, family)`. */
  segmentCalibFactors: Record<string, SegmentCalibFactor>;
  /** [Wave 3, WS3-D] CLV headline — per-(league,family)-segment mean sharp-reference
   *  CLV (BetRecord.sharpClv; see that field's doc comment for why it's distinct
   *  from the older global `clv` above), keyed by the same `segmentKey(league,
   *  family)` as `segmentCalibFactors`, over the SAME post-epoch population
   *  (`epoch >= epochStart`) so the two aggregates describe the same underlying bet
   *  set. `coverage` is the fraction of that segment's resolved, post-epoch bets
   *  that actually carry a `sharpClv` value (not undefined/null) — WS2-C's own
   *  un-zero-weight criterion for S02–S05 is "≥95% coverage over 7 consecutive
   *  slates," so this is the metric that criterion reads. `clv` is the mean over
   *  only the covered bets (null when coverage is 0 — never divide by zero, never
   *  silently report 0 as if it were a real zero-CLV result). `n` is the segment's
   *  total resolved post-epoch bet count (covered + uncovered), matching
   *  `segmentCalibFactors[key].n` — so a caller can always recover
   *  `covered = round(n * coverage)`. */
  segmentClv: Record<string, { clv: number | null; n: number; coverage: number }>;
  /** §8.3 hierarchical bbnParams: each entry carries shrinkage weight and sample count
   *  so callers know how much data backs the estimate. */
  bbnParams: Record<string, { homeAvg: number; awayAvg: number; shrinkage: number; n: number }>;
  driftAlert: boolean;
  resolvedCount: number;
  /** [Phase 5 drift guard] Every clamp this `calculate()` pass applied, at any
   *  level of the hierarchy — the slate's own record of "the ledger tried to move
   *  a factor past [CALIB_FACTOR_DRIFT_MIN, CALIB_FACTOR_DRIFT_MAX] and was held
   *  at the bound". A weekly report counts `calibFactorClampCount`; a non-zero
   *  count on consecutive days is the tripwire to revert to shadow (see
   *  workflows/settlement.md). Empty whenever nothing needed holding. */
  calibFactorClamps: CalibFactorClampEvent[];
  /** `calibFactorClamps.length`, kept as its own field so a report can read one
   *  scalar off the ledger instead of materialising the array. */
  calibFactorClampCount: number;
  winRate: number;
  totalPnl: number;
  totalStaked: number;
  dynamicRhoParams: Record<string, number>;
  clvDecayCalibration: Record<string, unknown>;
  ruinProb: number;
  ahAccuracy: Record<string, Record<string, number>>;
  zipCoeffs: null;
}

export interface BetRecord {
  id?: string;
  status?: "pending" | "resolved";
  /** [S2 pilot] False on counterfactual-ledger rows (graded but discarded —
   *  never shipped). Absent/true on shipped calibration rows. */
  shipped?: boolean;
  home?: string;
  away?: string;
  league?: string;
  /** Model's raw/uncalibrated win probability at pick time. NOTE: this field IS
   *  `raw_p` for this ledger — `mp` has always been the pre-calibration model
   *  probability settlement/Brier/log-loss compute against (see `calculate()`'s
   *  `wins/pSum` and `((b.mp ?? 0) - a) ** 2` uses below). A separate `raw_p`
   *  field would be a pure duplicate; don't add one. */
  mp?: number;
  odds?: number;
  stakeAmt?: number;
  /** [Wave 2, WS2-A] Probability actually used for staking after calibration
   *  (post per-segment/per-league/global adjustment via
   *  `makeCalibFactorResolver`). Distinct from `mp` (the pre-calibration
   *  model probability) — optional/advisory, not yet read by `calculate()`. */
  calib_p?: number;
  /** [Wave 2, WS2-A] `segmentKey(league, family)` computed at settlement time
   *  (calibrationFeed.ts's toBetRecord) — lets `calculate()` accumulate
   *  per-segment {n, wins, pSum} without recomputing the key from
   *  league+family on every read. */
  segmentKey?: string;
  /** [Wave 2, WS2-A] ISO date (YYYY-MM-DD) the pick was DECIDED (not resolved)
   *  — stamped from the source AnalysisRecord's `analysedAt`. Segment
   *  accumulation only counts bets with `epoch >= epochStart` (calculate()'s
   *  param); pre-epoch records reflect the OLD pre-P0-2/P0-3 pricing and would
   *  poison segment factors if mixed in. See OracleConfig.calibrationEpochStart. */
  epoch?: string;
  outcome?: string | null;
  clv?: number | null;
  qScore?: number;
  homeGoals?: number;
  awayGoals?: number;
  closingOdds?: number;
  expHomeG?: number;
  expAwayG?: number;
  fp?: Record<string, number>;
  marketType?: string;
  /** Canonical market family (settlePick's dispatch key) — lets the read side
   *  break metrics/skip-rate out per family, surfacing whether the ledger is
   *  a representative sample or silently biased toward 1x2-derivable
   *  families (calibrationFeed.ts only settles a subset; see its docstring). */
  family?: MarketFamily;
  /** [2026-09-05 Phase 4] Method tag for the calibration Breakdown grouping —
   *  the deterministic methodology that priced this pick (goals-family /
   *  insurance / result / half). Mirrors ALPHA's methodTag taxonomy. Optional
   *  so legacy ledger rows stay valid. */
  methodTag?: string;
  /** [BTB §4.8 pivot] The Under market label this shipped AH pick was pivoted
   *  from (see `EVMarket.pivotedFrom`). The S6 pivot gate counts settled rows
   *  carrying this field (`readLedgerN`), so pivots stay at 0.25% until 50
   *  real pivots have settled. Absent on non-pivots and legacy rows. */
  pivotedFrom?: string;
  /** [2026-09-05 Phase 4] Override tags O1-O5 that fired on this pick
   *  (ownerOverrides/manualMethodLayer), e.g. ["O2"] for a derby-deflator
   *  pivot. Lets compute_calibration.py group factor accumulation by override
   *  class. Absent when none fired. */
  overrides?: string[];
  predictedClv?: number;
  loggedAt?: string;
  resolvedAt?: string;
  liquidityTag?: LiquidityTag;
  clvSourceQuality?: ClvSourceQuality;
  /** [Wave 3, WS3-D] Sharp-reference CLV — `computeSharpReferenceClv(sharpFairAtPick,
   *  sharpFairAtClose)` (runtime/resolveFixtures.ts), i.e. `EnrichedResolutionRecord
   *  .realisedSharpClv` (1/close − 1/pick implied-probability delta; positive =
   *  favorable line move), NOT the same signal as the `clv` field above (that one is
   *  the older odds/closingOdds-ratio CLV, PR-8b-era, computed from the T-30m
   *  snapshot rather than the Wave-2 sharp-reference feed — the two coexist by
   *  design, see EnrichedResolutionRecord's own doc comment). Optional/additive:
   *  populated only once the settlement call site (runtime/calibrationFeed.ts's
   *  toBetRecord) threads `EnrichedResolutionRecord.realisedSharpClv` through — that
   *  wiring is a separate file, outside this workstream's ownership this wave, so
   *  this stays undefined on every existing/未-wired record until that lands. Null
   *  (as opposed to undefined) means "the sharp feed was checked for this pick and
   *  had no CLV to report" (missing pick/close endpoint); undefined means "this
   *  record predates the wiring or the feed was never consulted." `segmentClv`
   *  below distinguishes the two only via `coverage` (undefined and null both count
   *  as "no CLV data" for coverage purposes — the distinction matters for future
   *  debugging, not for this aggregate). */
  sharpClv?: number | null;
  /** [2026-09-05 Phase 9 - SS12.4] Resolve-failure tag (S1-S11, see
   *  marketsV3/protocolConstants.ts FAILURE_TAGS) stamped by the resolve path
   *  when the pick could not be resolved for an observable reason. Absent =
   *  resolved normally / predates the taxonomy. */
  failureTag?: string;
}

export interface CalibrationRecord {
  fixtureId: string;
  rps: number;
  clv: number | null;
  clvSourceQuality?: ClvSourceQuality;
  liquidityTag: LiquidityTag;
  drawCalibrationGap?: number;
  schemaVersion?: number;
}

const LEAGUE_PARAMS: Record<
  string,
  {
    homeAvg: number;
    awayAvg: number;
    baseRho: number;
    kFactor: number;
    avgGA: number;
    drawRate: number;
  }
> = {
  "Premier League": {
    baseRho: -0.13,
    homeAvg: 1.48,
    awayAvg: 1.22,
    kFactor: 15,
    avgGA: 1.35,
    drawRate: 0.245,
  },
  "La Liga": {
    baseRho: -0.16,
    homeAvg: 1.52,
    awayAvg: 1.18,
    kFactor: 12,
    avgGA: 1.28,
    drawRate: 0.28,
  },
  "Serie A": {
    baseRho: -0.18,
    homeAvg: 1.42,
    awayAvg: 1.1,
    kFactor: 12,
    avgGA: 1.25,
    drawRate: 0.295,
  },
  Bundesliga: {
    baseRho: -0.14,
    homeAvg: 1.62,
    awayAvg: 1.35,
    kFactor: 10,
    avgGA: 1.45,
    drawRate: 0.22,
  },
  "Ligue 1": {
    baseRho: -0.15,
    homeAvg: 1.44,
    awayAvg: 1.15,
    kFactor: 10,
    avgGA: 1.3,
    drawRate: 0.26,
  },
  "Champions League": {
    baseRho: -0.1,
    homeAvg: 1.55,
    awayAvg: 1.25,
    kFactor: 18,
    avgGA: 1.4,
    drawRate: 0.235,
  },
  "Europa League": {
    baseRho: -0.12,
    homeAvg: 1.5,
    awayAvg: 1.2,
    kFactor: 15,
    avgGA: 1.35,
    drawRate: 0.24,
  },
  Eredivisie: {
    baseRho: -0.12,
    homeAvg: 1.72,
    awayAvg: 1.38,
    kFactor: 10,
    avgGA: 1.52,
    drawRate: 0.21,
  },
  Championship: {
    baseRho: -0.13,
    homeAvg: 1.5,
    awayAvg: 1.2,
    kFactor: 8,
    avgGA: 1.35,
    drawRate: 0.265,
  },
  Default: { baseRho: -0.13, homeAvg: 1.45, awayAvg: 1.15, kFactor: 8, avgGA: 1.3, drawRate: 0.25 },
};

// §8.3 Hierarchical calibration — Tier 1 = highest data reliability, Tier 3 = thin markets.
// Unknown leagues default to Tier 2 (medium-confidence prior).
const LEAGUE_TIER: Record<string, 1 | 2 | 3> = {
  "Premier League": 1,
  Bundesliga: 1,
  "Champions League": 1,
  "Europa League": 1,
  Eredivisie: 1,
  "La Liga": 2,
  "Serie A": 2,
  "Ligue 1": 2,
  Championship: 3,
};

type Tier = 1 | 2 | 3;

function _buildTierPrior(tier: Tier): { homeAvg: number; awayAvg: number } {
  const entries = Object.entries(LEAGUE_TIER)
    .filter(([, t]) => t === tier)
    .map(([l]) => LEAGUE_PARAMS[l])
    .filter((p): p is NonNullable<typeof p> => p !== undefined);
  if (entries.length === 0) return LEAGUE_PARAMS.Default!;
  return {
    homeAvg: entries.reduce((s, p) => s + p.homeAvg, 0) / entries.length,
    awayAvg: entries.reduce((s, p) => s + p.awayAvg, 0) / entries.length,
  };
}

const TIER_PRIOR: Record<Tier, { homeAvg: number; awayAvg: number }> = {
  1: _buildTierPrior(1),
  2: _buildTierPrior(2),
  3: _buildTierPrior(3),
};

// Pooling constant for calibFactor shrinkage (tuned via walk-forward per §8.4; never auto-optimized)
const K_CALIB_FACTOR = 20;
// [Wave 2, WS2-A] Segment (league×family) shrinkage reuses the same pooling
// constant as league-level shrinkage — no evidence yet that segment-level
// pooling needs different tuning, and diverging without data would just be a
// second hand-picked number to justify. Revisit only with a walk-forward result.
const K_SEGMENT = K_CALIB_FACTOR;

/** Minimum resolved-bet sample size below which a candidate/segment is never
 *  trusted — shared floor for `significanceAcceptGate`'s default `minN` and
 *  the per-segment calibFactor accept gate below. [PR-16 audit item] Never
 *  lowered for a core-param change. */
export const SIGNIFICANCE_MIN_N = 300;

// ── [Phase 5 drift guard] fail-safe bound on any RESOLVED calibFactor ──────────
// The owner flip-on (2026-10-01) made ORACLE_CALIBRATION_LEDGER default to "on",
// which means `makeCalibFactorResolver` now hands `metrics.calibFactor` to EVERY
// staking call site by default (execution/index.ts, batch/index.ts,
// decision/marketExecutor.ts). Before this guard the only envelope a factor
// could escape into was the legacy per-level domain clamp — [0.5, 1.2] on the
// global ratio (calculate() below) and [0.5, 1.5] on the league/segment raw
// ratios — reached from as few as MIN_CALIB=10 resolved bets.
//
// [X12, 2026-10-03] `calibFactor` is a STAKE MULTIPLIER, and it is applied as a
// multiplier in exactly ONE place: `optimizedKelly` folds it in linearly
// (`fraction = base * safeDQS * penaltyMod * varMultiplier * drawdownPenalty *
// calibFactor`, math/index.ts), which is the corrected design — the calibrated
// probability is what gets staked, once.
//
// It used to be applied a SECOND time, on the Elo/ensemble-weight path:
// `calibDeficit = clamp(1 - calibFactor, 0, 0.3)` → `eloBoost = 0.03 +
// calibDeficit * 0.2` (execution/index.ts) moved probability mass out of the
// model layer and into the Elo layer, so a factor of 0.5 halved every stake on
// the board AND nearly tripled the Elo weight at the same time — a compounded
// correction nobody reasoned about. That second use is RETIRED. The Elo weight
// is now pinned to `ELO_BASELINE_WEIGHT` and the factor's divergence is read as
// a pure ALARM by `calibDriftGuard()` below — same signal, zero multiplication.
// The bound still matters for exactly the same reason: at 0.5 the single
// remaining stake multiplier still halves the whole board.
//
// [0.85, 1.15] is taken from the codebase's own calibration domain, not invented:
//   - `math/index.ts` `formAdjustFactor` — the closest analogue, a learned
//     multiplicative correction to a model output — clamps to EXACTLY
//     [0.85, 1.15].
//   - `math/index.ts` `drawCalibrationFactor`, the other learned correction —
//     clamps to [0.85, 1.2]. 0.85 is the house floor for "how far may a learned
//     correction move a number".
//   - Sampling-noise cross-check against this file's own estimator: the factor
//     is the win-rate ratio `wins / pSum`, whose standard error is ~1/(2√n) —
//     ~2.9% at the SIGNIFICANCE_MIN_N=300 floor (≈5σ, so ±15% there is real
//     drift, not noise) but ~15.8% at the global MIN_CALIB=10 floor (≈1σ, so at
//     that sample size ±15% is indistinguishable from losing a few bets). The
//     second case is precisely what the bound exists to stop: a small or
//     mixed-source ledger must never reprice the whole board.
// Never widen this on the basis of a single ledger's excursion — widen it with a
// walk-forward result, the same bar `K_CALIB_FACTOR` was tuned under.
export const CALIB_FACTOR_DRIFT_MIN = 0.85;
export const CALIB_FACTOR_DRIFT_MAX = 1.15;

/** Report key for the slate-wide (non-league) factor. */
const CALIB_FACTOR_GLOBAL_KEY = "_global";

/** Which level of the hierarchy produced a resolved factor. */
export type CalibFactorScope = "global" | "league" | "segment";

export interface CalibFactorClampEvent {
  scope: CalibFactorScope;
  /** Stable key a weekly report groups on: `_global`, the league name, or
   *  `segmentKey(league, family)`. */
  key: string;
  /** "" for global scope. */
  league: string;
  /** "" for global and league scope. */
  family: string;
  /** Resolved-bet count behind the estimate (0 when unknown). */
  n: number;
  /** The REJECTED value — this file's own estimator output before the drift
   *  bound, i.e. the number an operator recomputes by hand as `wins / pSum` from
   *  the ledger. What landed outside [CALIB_FACTOR_DRIFT_MIN,
   *  CALIB_FACTOR_DRIFT_MAX]. */
  raw: number;
  /** What was actually published instead — the nearest bound, or exactly 1.0 for
   *  a non-finite input (see `boundCalibFactor`). */
  bounded: number;
}

export interface CalibFactorClampContext {
  scope: CalibFactorScope;
  key: string;
  league?: string;
  family?: string;
  n?: number;
}

export interface CalibFactorBound {
  /** The value to publish. */
  value: number;
  /** null when nothing was clamped. */
  event: CalibFactorClampEvent | null;
}

/** Once-per-process memo so a clamp that persists across repeated
 *  `calculate()` calls (every addBet / resolveBet / getMetrics re-runs it, plus
 *  once per slate load) emits ONE line instead of one per call. Same house
 *  pattern as marketsV3/priceIntegrity.ts's `logOnce`. Keyed on the raw value so
 *  a factor that keeps drifting logs again as it moves. */
const CALIB_CLAMP_LOGGED = new Set<string>();

/** Clears the clamp-log memo. Call at the start of a slate/report if you want
 *  per-run lines rather than once-per-process; tests call it too so log
 *  assertions don't depend on execution order. */
export function resetCalibClampLog(): void {
  CALIB_CLAMP_LOGGED.clear();
}

function logCalibClampOnce(ev: CalibFactorClampEvent): void {
  const memo = `${ev.scope}|${ev.key}|${ev.raw}|${ev.bounded}|${ev.n}`;
  if (CALIB_CLAMP_LOGGED.has(memo)) return;
  CALIB_CLAMP_LOGGED.add(memo);
  const named =
    ev.scope === "segment"
      ? `league=${ev.league || "?"} family=${ev.family || "?"} segment=${ev.key}`
      : ev.scope === "league"
        ? `league=${ev.league || "?"} family=? segment=-`
        : `league=? family=? segment=${ev.key}`;
  process.stderr.write(
    `[calibration] calibFactor drift clamp ${named} raw=${ev.raw} -> bounded=${ev.bounded} ` +
      `n=${ev.n > 0 ? ev.n : "n/a"} bound=[${CALIB_FACTOR_DRIFT_MIN}, ${CALIB_FACTOR_DRIFT_MAX}] ` +
      `— held at the bound, delivery unaffected; revert with ORACLE_CALIBRATION_LEDGER=shadow\n`
  );
}

/** Applies the [CALIB_FACTOR_DRIFT_MIN, CALIB_FACTOR_DRIFT_MAX] drift bound to
 *  ONE resolved calibFactor (global, per-league, or per-segment).
 *
 *  Total by construction: it never throws, never rejects, never blocks delivery —
 *  the worst case is a clamped number and a log line. A non-finite input
 *  (`NaN` from a corrupt `mp` poisoning `pSum`, `undefined` from a hand-built
 *  metrics literal) resolves to EXACTLY 1.0 rather than propagating: publishing
 *  `NaN` into `optimizedKelly` would turn every stake on the board into `NaN`,
 *  which is a strictly worse failure than publishing no correction at all.
 *
 *  Returns the value to publish plus the clamp event so callers can COUNT clamps
 *  for a weekly report instead of only reading the log.
 *
 *  @param raw what to report as the rejected value — defaults to `value`; pass
 *  the pre-legacy-clamp `wins / pSum` ratio when one exists so the log shows
 *  what the ledger actually said rather than an already-bounded number. */
export function boundCalibFactor(
  value: number,
  ctx: CalibFactorClampContext,
  raw: number = value
): CalibFactorBound {
  const finite = typeof value === "number" && Number.isFinite(value);
  if (finite && value >= CALIB_FACTOR_DRIFT_MIN && value <= CALIB_FACTOR_DRIFT_MAX) {
    return { value, event: null };
  }
  const bounded = finite ? clamp(value, CALIB_FACTOR_DRIFT_MIN, CALIB_FACTOR_DRIFT_MAX) : 1.0;
  const event: CalibFactorClampEvent = {
    scope: ctx.scope,
    key: ctx.key,
    league: ctx.league ?? "",
    family: ctx.family ?? "",
    n: ctx.n ?? 0,
    raw,
    bounded,
  };
  logCalibClampOnce(event);
  return { value: bounded, event };
}

// ── [X12] calibDriftGuard — the drift guard, DETACHED from the weights ────────
// The retired second use of `calibFactor` (the Elo/ensemble-weight boost) was
// load-bearing as a DETECTOR even though it was wrong as a MULTIPLIER: it was
// the only place the size of the calibration's divergence off identity was
// visible per fixture. Deleting it outright would have thrown that away, and
// "the calibration has quietly gone stale" is exactly the failure nobody would
// otherwise notice — the factor stays inside its drift bound and simply keeps
// scaling every stake by an amount nobody chose.
//
// So the signal is KEPT and the multiplication is DROPPED. `calibDriftGuard` is
// a pure function of the resolved factor: it reads the factor, reports how far
// it sits from identity, and reports how many weight points the retired
// multiplier WOULD have moved. It returns no number that feeds any other
// number. `execution/index.ts` pins the Elo layer to `ELO_BASELINE_WEIGHT` and
// attaches the guard to the run result as a census value.
//
// The alarm band is this file's own [CALIB_FACTOR_DRIFT_MIN, CALIB_FACTOR_DRIFT_MAX]
// — deliberately NOT a new number. `alarmed` fires exactly when the factor
// escaped the fail-safe bound, i.e. when `boundCalibFactor` had to clamp it.
// That is the sharpest question the guard can ask and it needs no fresh tuning
// to be worth asking: inside the band the drift is bounded and expected; outside
// it the ledger is claiming something the estimator's own sampling noise cannot
// support at MIN_CALIB=10.

/** The Elo layer's fusion weight, pinned to the identity value (calibFactor=1.0
 *  → calibDeficit 0 → 0.03). This is the value the retired multiplier degraded
 *  to at factor 1.0, so pinning here is byte-identical for an uncalibrated
 *  slate and changes nothing else. */
export const ELO_BASELINE_WEIGHT = 0.03;

/** Weight points per unit of `calibDeficit` that the retired Elo multiplier
 *  applied. Retained ONLY so `calibDriftGuard` can report the size of what it
 *  used to do — it must never be multiplied into a weight. Do not "reuse" this
 *  as a live coefficient; that is the X12 bug in a new coat of paint. */
export const ELO_WEIGHT_DRIFT_SENSITIVITY = 0.2;

export interface CalibDriftGuard {
  /** The resolved factor, read from the ledger metrics the same way the retired
   *  Elo multiplier read it — the GLOBAL factor, so the alarm is
   *  fixture-wide rather than per-segment. Non-finite/absent reads as EXACTLY
   *  1.0 (identity), the same fail-open the rest of this file uses. */
  calibFactor: number;
  /** `|1 - calibFactor|` — distance from identity, the portable form for a
   *  weekly histogram. 0 when uncalibrated. */
  drift: number;
  /** `clamp(1 - calibFactor, 0, 0.3)` — the deficit the retired Elo multiplier
   *  was computed from. Reported so a reader can reproduce the old numbers. */
  calibDeficit: number;
  /** Weight points the RETIRED multiplier would have shifted the Elo layer by
   *  (`calibDeficit * ELO_WEIGHT_DRIFT_SENSITIVITY`). Reported, never applied —
   * this is the number X12 removed, kept visible so the removal is auditable
   * and so a stale calibration is still legible. */
  eloWeightShift: number;
  /** True when the factor fell outside
   *  [CALIB_FACTOR_DRIFT_MIN, CALIB_FACTOR_DRIFT_MAX] — i.e. when the drift
   *  bound had to clamp it, or when the input was non-finite. The ALARM. */
  alarmed: boolean;
}

/** Pure detector for calibration drift. See the block comment above: this
 *  REPLACES a multiplier, it is not a second one. Never feed any returned field
 *  into `optimizedKelly`, an ensemble weight, or a probability. */
export function calibDriftGuard(calibFactor: number | undefined): CalibDriftGuard {
  const factor =
    typeof calibFactor === "number" && Number.isFinite(calibFactor) ? calibFactor : 1.0;
  const drift = Math.abs(1 - factor);
  const calibDeficit = clamp(1 - factor, 0, 0.3);
  return {
    calibFactor: factor,
    drift,
    calibDeficit,
    eloWeightShift: calibDeficit * ELO_WEIGHT_DRIFT_SENSITIVITY,
    alarmed: factor < CALIB_FACTOR_DRIFT_MIN || factor > CALIB_FACTOR_DRIFT_MAX,
  };
}

/** [Wave 2, WS2-A] Deterministic key for a (league, market-family) segment —
 *  shared by `calculate()`'s segment accumulation, `makeCalibFactorResolver`,
 *  and calibrationFeed.ts's settlement stamp (BetRecord.segmentKey). */
export function segmentKey(league: string, family: MarketFamily): string {
  return `${league}::${family}`;
}

export class CalibrationEngine {
  constructor(private _storage: StoragePort) {}

  private async _load(): Promise<BetRecord[]> {
    return (await this._storage.get<BetRecord[]>(STORAGE_KEYS.calibrationLedger)) ?? [];
  }
  private async _save(bets: BetRecord[]): Promise<void> {
    await this._storage.set(STORAGE_KEYS.calibrationLedger, bets);
  }

  private _defaultMetrics(): CalibrationMetrics {
    return {
      brier: 0,
      recentBrier: 0,
      rps: null,
      recentRPS: null,
      logLoss: null,
      ece: null,
      clv: 0,
      roi: 0,
      calibFactor: 1.0,
      leagueData: {},
      segmentCalibFactors: {},
      segmentClv: {},
      bbnParams: {},
      driftAlert: false,
      resolvedCount: 0,
      calibFactorClamps: [],
      calibFactorClampCount: 0,
      winRate: 0,
      totalPnl: 0,
      totalStaked: 0,
      dynamicRhoParams: {},
      clvDecayCalibration: {},
      ruinProb: 0,
      ahAccuracy: {},
      zipCoeffs: null,
    } as CalibrationMetrics;
  }

  async addBet(bet: BetRecord): Promise<{ bets: BetRecord[]; metrics: CalibrationMetrics }> {
    // Serialized read-modify-write — safe if ever called under concurrent fixtures.
    return withKeyLock(STORAGE_KEYS.calibrationLedger, async () => {
      const bets = await this._load();
      bets.push({
        ...bet,
        id: Date.now().toString() + Math.random().toString(36).slice(2, 9),
        status: "pending",
        clv: null,
        outcome: null,
        loggedAt: new Date().toISOString(),
      });
      await this._save(bets);
      return { bets, metrics: this.calculate(bets) };
    });
  }

  async resolveBet(
    id: string,
    outcome: string,
    homeG: number,
    awayG: number,
    closeOdds: number
  ): Promise<{ bets: BetRecord[]; metrics: CalibrationMetrics }> {
    const bets = await this._load();
    const bet = bets.find((b) => b.id === id);
    if (!bet) return { bets, metrics: this.calculate(bets) };
    bet.status = "resolved";
    bet.outcome = outcome;
    bet.homeGoals = safeNum(homeG);
    bet.awayGoals = safeNum(awayG);
    bet.closingOdds = safeNum(closeOdds);
    bet.resolvedAt = new Date().toISOString();
    if (bet.closingOdds > 1 && bet.odds) bet.clv = bet.odds / bet.closingOdds - 1;
    const outcomeBinary =
      outcome === "win"
        ? 1
        : outcome === "half-win"
          ? 0.5
          : outcome === "loss"
            ? -1
            : outcome === "half-loss"
              ? -0.5
              : 0;
    const rawClv = bet.closingOdds! > 1 && bet.odds ? bet.odds / bet.closingOdds! - 1 : 0;
    const clvScore = clamp(rawClv, -1, 1);
    bet.qScore = clamp(0.6 * outcomeBinary + 0.4 * clvScore, -1, 1);
    await this._save(bets);
    return { bets, metrics: this.calculate(bets) };
  }

  async deleteBet(id: string): Promise<{ bets: BetRecord[]; metrics: CalibrationMetrics }> {
    const bets = (await this._load()).filter((b) => b.id !== id);
    await this._save(bets);
    return { bets, metrics: this.calculate(bets) };
  }

  /** `epochStart` [Wave 2, WS2-A]: ISO date (YYYY-MM-DD) gating per-segment
   *  calibFactor accumulation — bets with no `epoch` stamp, or an `epoch`
   *  before this date, are excluded from `segmentCalibFactors` (they never
   *  poison the global/per-league calcs either, which don't read `epoch` at
   *  all). Defaults to the Wave-1 deploy date ("2026-07-10", same default as
   *  OracleConfig.calibrationEpochStart) but callers should thread the real
   *  configured value through — see calibrationFeed.ts/analyze.ts. */
  calculate(bets: BetRecord[], epochStart = "2026-07-10"): CalibrationMetrics {
    const res = bets.filter((b) => b.status === "resolved");
    if (res.length === 0) return this._defaultMetrics();
    const MIN_CALIB = 10;
    let bSum = 0,
      cSum = 0,
      pnl = 0,
      stk = 0,
      wins = 0,
      pSum = 0;
    const lData: Record<
      string,
      { pnl: number; stk: number; n: number; bSum: number; wins: number; pSum: number }
    > = {};
    const goalData: Record<
      string,
      {
        hG: number;
        aG: number;
        n: number;
        zeroZero: number;
        oneZero: number;
        zeroOne: number;
        oneOne: number;
      }
    > = {};

    res.forEach((b) => {
      const isWin =
        b.outcome === "win"
          ? 1
          : b.outcome === "half-win"
            ? 0.5
            : b.outcome === "loss"
              ? 0
              : b.outcome === "half-loss"
                ? 0
                : 0.5;
      if (b.outcome !== "push") {
        bSum += ((b.mp ?? 0.5) - isWin) ** 2;
        stk += b.stakeAmt ?? 0;
        const odds = b.odds ?? 1,
          sa = b.stakeAmt ?? 0;
        const winAmt =
          b.outcome === "win"
            ? sa * odds - sa
            : b.outcome === "half-win"
              ? (sa / 2) * odds - sa / 2
              : b.outcome === "loss"
                ? -sa
                : b.outcome === "half-loss"
                  ? -(sa / 2)
                  : 0;
        pnl += winAmt;
        pSum += b.mp ?? 0;
        wins += isWin;
      }
      if (b.clv !== null && b.clv !== undefined && !Number.isNaN(b.clv)) cSum += b.clv;
      if (b.league) {
        if (!lData[b.league]) lData[b.league] = { pnl: 0, stk: 0, n: 0, bSum: 0, wins: 0, pSum: 0 };
        const iw = b.outcome === "win" ? 1 : b.outcome === "half-win" ? 0.5 : 0;
        const ld = lData[b.league]!;
        ld.pnl += iw * (b.odds ?? 1) * (b.stakeAmt ?? 0) - (b.stakeAmt ?? 0);
        ld.stk += b.stakeAmt ?? 0;
        ld.n++;
        ld.bSum += ((b.mp ?? 0) - iw) ** 2;
        ld.wins += iw;
        ld.pSum += b.mp ?? 0;
      }
      if (typeof b.homeGoals === "number" && typeof b.awayGoals === "number" && b.league) {
        if (!goalData[b.league])
          goalData[b.league] = {
            hG: 0,
            aG: 0,
            n: 0,
            zeroZero: 0,
            oneZero: 0,
            zeroOne: 0,
            oneOne: 0,
          };
        const gd = goalData[b.league]!;
        gd.hG += b.homeGoals;
        gd.aG += b.awayGoals;
        gd.n++;
        if (b.homeGoals === 0 && b.awayGoals === 0) gd.zeroZero++;
        if (b.homeGoals === 1 && b.awayGoals === 0) gd.oneZero++;
        if (b.homeGoals === 0 && b.awayGoals === 1) gd.zeroOne++;
        if (b.homeGoals === 1 && b.awayGoals === 1) gd.oneOne++;
      }
    });

    const nonPush = res.filter((b) => b.outcome !== "push");
    const recentBrier =
      nonPush.slice(-15).reduce((acc, b) => {
        const a = b.outcome === "win" ? 1 : b.outcome === "half-win" ? 0.5 : 0;
        return acc + ((b.mp ?? 0) - a) ** 2;
      }, 0) / Math.max(1, Math.min(15, nonPush.length));
    const overallBrier = nonPush.length > 0 ? bSum / nonPush.length : 0;

    const rpsBets = res.filter(
      (b) => b.fp && typeof b.homeGoals === "number" && typeof b.awayGoals === "number"
    );
    let rpsSum = 0,
      rpsRecentSum = 0,
      rpsN = 0;
    rpsBets.forEach((b) => {
      const actual =
        b.homeGoals! > b.awayGoals! ? "home" : b.homeGoals! < b.awayGoals! ? "away" : "draw";
      rpsSum += rankedProbabilityScore(b.fp!, actual);
      rpsN++;
    });
    rpsBets.slice(-15).forEach((b) => {
      const actual =
        b.homeGoals! > b.awayGoals! ? "home" : b.homeGoals! < b.awayGoals! ? "away" : "draw";
      rpsRecentSum += rankedProbabilityScore(b.fp!, actual);
    });
    const overallRPS = rpsN > 0 ? rpsSum / rpsN : null;
    const recentRPS = rpsBets.length > 0 ? rpsRecentSum / Math.min(15, rpsBets.length) : null;

    // §8.4+ log-loss and ECE over resolved bets that have mp (predicted win prob) + binary outcome
    const llBets = nonPush.filter(
      (b) => typeof b.mp === "number" && (b.outcome === "win" || b.outcome === "loss")
    );
    const llProbs = llBets.map((b) => b.mp!);
    const llLabels = llBets.map((b) => (b.outcome === "win" ? 1 : 0));
    const overallLogLoss = llBets.length >= 10 ? logLoss(llProbs, llLabels) : null;
    const overallEce = llBets.length >= 10 ? expectedCalibrationError(llProbs, llLabels) : null;

    // [Phase 5 drift guard] Every clamp applied while resolving factors this
    // pass, collected into `calibFactorClamps` on the returned metrics so a
    // weekly report can COUNT holds instead of grepping the log.
    const calibClamps: CalibFactorClampEvent[] = [];
    const recordBound = (bound: CalibFactorBound): number => {
      if (bound.event) calibClamps.push(bound.event);
      return bound.value;
    };

    // The ledger's realised-vs-modelled win-rate ratio, BEFORE any guard. Kept
    // so `boundCalibFactor`'s log line reports what the ledger actually said
    // (`wins / pSum`, recomputable by hand) rather than an already-bounded
    // number.
    const rawGlobalRatio = wins / Math.max(0.001, pSum);
    // Legacy domain guard, unchanged: a win-rate ratio outside [0.5, 1.2] is not
    // a calibration statement. This is NOT the safety net — the drift bound
    // below is; this only stops a nonsense ratio from reaching it.
    const legacyGlobalCalibFactor =
      nonPush.length >= MIN_CALIB ? Math.max(0.5, Math.min(1.2, rawGlobalRatio)) : 1.0;
    // THIS is the board-wide factor: the "on" default (owner flip-on
    // 2026-10-01) routes every non-"segment" staking call through
    // `metrics.calibFactor`, so the drift bound is what actually protects the
    // book. See CALIB_FACTOR_DRIFT_MIN for why ±15%.
    const calibFactor = recordBound(
      boundCalibFactor(
        legacyGlobalCalibFactor,
        { scope: "global", key: CALIB_FACTOR_GLOBAL_KEY, n: nonPush.length },
        rawGlobalRatio
      )
    );

    // §8.3 Hierarchical bbnParams: shrink each league's observed rates toward its tier prior.
    // w = n/(n+k) — when n is small, estimate leans on the tier; as n grows it trusts its own data.
    const bbnParams: Record<
      string,
      { homeAvg: number; awayAvg: number; shrinkage: number; n: number }
    > = {};
    // §8.1/NEW-07: per-league dynamic rho via NR-MLE over the same four-cell
    // scoreline frequencies goalData already collects (was computed and
    // discarded every time — the {} literal this replaced never called
    // estimateDynamicRho on real data, so execution/index.ts's
    // `ledger?.metrics?.dynamicRhoParams?.[league]` consumer always read an
    // empty table). estimateDynamicRho falls back to baseRho when n < 30, so
    // thin-data leagues are unaffected. Folded into this same loop rather than
    // a second Object.keys(goalData).forEach — no need to walk the key set twice.
    const dynamicRhoParams: Record<string, number> = {};
    Object.keys(goalData).forEach((lg) => {
      const tier = (LEAGUE_TIER[lg] ?? 2) as Tier;
      const tierP = TIER_PRIOR[tier];
      const k = LEAGUE_PARAMS[lg]?.kFactor ?? 8;
      const d = goalData[lg]!;
      const n = d.n;
      const w = n > 0 ? n / (n + k) : 0;
      const obsH = n > 0 ? d.hG / n : tierP.homeAvg;
      const obsA = n > 0 ? d.aG / n : tierP.awayAvg;
      bbnParams[lg] = {
        homeAvg: parseFloat((obsH * w + tierP.homeAvg * (1 - w)).toFixed(4)),
        awayAvg: parseFloat((obsA * w + tierP.awayAvg * (1 - w)).toFixed(4)),
        shrinkage: parseFloat(w.toFixed(4)),
        n,
      };
      const baseRho = LEAGUE_PARAMS[lg]?.baseRho ?? LEAGUE_PARAMS.Default!.baseRho;
      dynamicRhoParams[lg] = estimateDynamicRho(d, baseRho);
    });

    // Per-league calibFactor with hierarchical shrinkage toward global calibFactor (§8.3).
    const leagueCalibFactors: Record<
      string,
      { calibFactor: number; shrinkage: number; n: number }
    > = {};
    Object.entries(lData).forEach(([lg, ld]) => {
      if (ld.n < 1) return;
      const rawLeagueRatio = ld.pSum > 0 ? ld.wins / ld.pSum : 1.0;
      const rawCF = ld.pSum > 0 ? Math.max(0.5, Math.min(1.5, rawLeagueRatio)) : 1.0;
      const w = ld.n / (ld.n + K_CALIB_FACTOR);
      // [Phase 5 drift guard] Shrinkage pulls the raw ratio toward the (already
      // bounded) global factor, so the shrunk value is bounded by the raw side —
      // which is why the league level needed its own bound rather than inheriting
      // the global one. Unguarded, a league with a few dozen lopsided bets could
      // publish up to 1.5 and a segment inheriting it would shrink toward that.
      const shrunk = rawCF * w + calibFactor * (1 - w);
      leagueCalibFactors[lg] = {
        calibFactor: parseFloat(
          recordBound(
            boundCalibFactor(
              shrunk,
              { scope: "league", key: lg, league: lg, n: ld.n },
              rawLeagueRatio
            )
          ).toFixed(4)
        ),
        shrinkage: parseFloat(w.toFixed(4)),
        n: ld.n,
      };
    });

    // [Wave 2, WS2-A] Per-(league,family)-segment calibFactor — two-level
    // hierarchical shrinkage: segment's own {wins,pSum} shrinks toward the
    // LEAGUE's already-globally-shrunk factor (leagueCalibFactors above, not
    // straight to global) — segment leans on league which leans on global.
    // Only bets stamped with an `epoch` on/after `epochStart` accumulate here;
    // a missing `epoch` is treated as "not provably post-epoch" and excluded
    // (fail-safe — never assume a record is safe to mix in).
    const segData: Record<
      string,
      {
        wins: number;
        pSum: number;
        n: number;
        league: string;
        family: MarketFamily;
        clvSum: number;
        clvN: number;
      }
    > = {};
    res.forEach((b) => {
      if (b.outcome === "push" || !b.league || !b.family) return;
      if (!b.epoch || b.epoch < epochStart) return;
      const key = segmentKey(b.league, b.family);
      const iw = b.outcome === "win" ? 1 : b.outcome === "half-win" ? 0.5 : 0;
      segData[key] ??= {
        wins: 0,
        pSum: 0,
        n: 0,
        league: b.league,
        family: b.family,
        clvSum: 0,
        clvN: 0,
      };
      const sd = segData[key]!;
      sd.wins += iw;
      sd.pSum += b.mp ?? 0;
      sd.n++;
      // [Wave 3, WS3-D] Same post-epoch segment population as the calibFactor
      // accumulation above — sharpClv is undefined/null until
      // calibrationFeed.ts's toBetRecord threads it through (see BetRecord.sharpClv's
      // doc comment); both undefined and null mean "not covered" here.
      if (b.sharpClv !== undefined && b.sharpClv !== null && !Number.isNaN(b.sharpClv)) {
        sd.clvSum += b.sharpClv;
        sd.clvN++;
      }
    });
    const segmentCalibFactors: Record<string, SegmentCalibFactor> = {};
    Object.entries(segData).forEach(([key, sd]) => {
      const rawSegRatio = sd.pSum > 0 ? sd.wins / sd.pSum : 1.0;
      const rawSegCF = sd.pSum > 0 ? Math.max(0.5, Math.min(1.5, rawSegRatio)) : 1.0;
      const leagueTarget = leagueCalibFactors[sd.league]?.calibFactor ?? calibFactor;
      const w = sd.n / (sd.n + K_SEGMENT);
      // Significance gate: a thin segment must never be trusted, full stop.
      // Gated directly on sample size rather than routed through
      // significanceAcceptGate — that gate's accept criterion (the ENTIRE
      // bootstrap CI on the improvement side, i.e. one-directional) is built
      // to compare two candidate models' scores, not to test whether a single
      // segment's win-rate is distinguishable from its predicted
      // probabilities, which is inherently two-sided (a segment can be
      // significantly OVER- or UNDER-confident, and both matter equally
      // here). SIGNIFICANCE_MIN_N is the exact same 300 floor
      // significanceAcceptGate defaults to — one shared constant, never
      // independently lowered.
      const accepted = sd.n >= SIGNIFICANCE_MIN_N;
      const shrunk = parseFloat((rawSegCF * w + leagueTarget * (1 - w)).toFixed(4));
      if (!accepted) {
        // [Phase 5 drift guard] Below the floor the shrunk value above is a
        // BLEND of a handful of bets with the league prior — a partially
        // estimated value, not a factor. It used to be published verbatim in
        // `calibFactor` (only the separate `accepted` boolean kept callers
        // honest), which meant any consumer reading `.calibFactor` without
        // checking `accepted` — the obvious field to reach for — got a
        // half-estimate dressed up as a real factor. Publish EXACTLY 1.0
        // instead: identity is the only defensible factor for a segment with
        // too few resolved bets to say anything. The discarded number is kept
        // in `belowFloorEstimate` for reporting only.
        segmentCalibFactors[key] = {
          calibFactor: 1.0,
          shrinkage: parseFloat(w.toFixed(4)),
          n: sd.n,
          accepted,
          belowFloorEstimate: shrunk,
        };
        return;
      }
      segmentCalibFactors[key] = {
        // [Phase 5 drift guard] Drift-bounded. `leagueTarget` is already
        // bounded (own league guard, else the bounded global), so the only way
        // a shrunk value can escape is the raw side — a genuinely over- or
        // under-confident segment past the bound, which is drift, not signal.
        calibFactor: recordBound(
          boundCalibFactor(
            shrunk,
            { scope: "segment", key, league: sd.league, family: sd.family, n: sd.n },
            rawSegRatio
          )
        ),
        shrinkage: parseFloat(w.toFixed(4)),
        n: sd.n,
        accepted,
      };
    });

    // [Wave 3, WS3-D] CLV headline — per-segment mean sharp-reference CLV +
    // coverage %, over the exact same segData population as segmentCalibFactors
    // above (see CalibrationMetrics.segmentClv's doc comment). Deliberately no
    // significance gate here (unlike segmentCalibFactors' `accepted`) — CLV
    // coverage/mean is a reporting metric surfaced to a human via the daily
    // report headline, not something a caller stakes real money on directly, so
    // a thin segment's number is still worth showing (with its low `n` visible
    // right alongside it) rather than hidden.
    const segmentClv: Record<string, { clv: number | null; n: number; coverage: number }> = {};
    Object.entries(segData).forEach(([key, sd]) => {
      segmentClv[key] = {
        clv: sd.clvN > 0 ? parseFloat((sd.clvSum / sd.clvN).toFixed(5)) : null,
        n: sd.n,
        coverage: sd.n > 0 ? parseFloat((sd.clvN / sd.n).toFixed(4)) : 0,
      };
    });

    const winRateCalc = nonPush.length > 0 ? wins / nonPush.length : 0.5;
    const avgBetSize = res.length > 0 ? stk / Math.max(1, res.length) : 0;
    const currentBankroll = 1000; // injected externally in production; default for calculation
    let ruinProb = 0;
    if (winRateCalc > 0 && winRateCalc < 1 && avgBetSize > 0 && currentBankroll > 0) {
      const meanEdge = stk > 0 ? pnl / res.length / (stk / res.length) : 0;
      const f = avgBetSize / Math.max(1, currentBankroll);
      const e = Math.max(0, meanEdge);
      const sigma2 = f * f * (winRateCalc * (1 - f) ** 2 + (1 - winRateCalc) * f ** 2);
      const cdeRuin = sigma2 > 0 && f > 0 && e > 0 ? Math.exp((-2 * f * e) / sigma2) : 1.0;
      const classicRatio = (1 - winRateCalc) / winRateCalc;
      const classicRuin = Math.min(1, classicRatio ** (currentBankroll / avgBetSize));
      const blendWeight = Math.min(1, res.length / 30);
      ruinProb = clamp(cdeRuin * blendWeight + classicRuin * (1 - blendWeight), 0, 1);
      if (!Number.isFinite(ruinProb) || Number.isNaN(ruinProb)) ruinProb = 0;
    }

    const ahAccuracyFlat: Record<string, Record<string, number>> = {};
    const ahRaw: Record<string, Record<string, { wins: number; n: number; hitRate: number }>> = {};
    res.forEach((b) => {
      if (!b.marketType || !/\bAH\b|Asian|handicap/i.test(String(b.marketType ?? ""))) return;
      const lg = b.league ?? "_global";
      const mm = String(b.marketType ?? "").match(/([+-]?\d+(?:\.\d+)?)\s*(home|away)/i);
      if (!mm) return;
      const key = `${mm[2]?.toLowerCase()}_${parseFloat(mm[1]!)}`;
      ahRaw[lg] = ahRaw[lg] ?? {};
      const rec = ahRaw[lg]?.[key] ?? { wins: 0, n: 0, hitRate: 0 };
      const score =
        b.outcome === "win"
          ? 1
          : b.outcome === "half-win"
            ? 0.5
            : b.outcome === "half-loss"
              ? 0
              : b.outcome === "loss"
                ? 0
                : null;
      if (score === null) return;
      rec.wins += score;
      rec.n += 1;
      rec.hitRate = rec.wins / rec.n;
      ahRaw[lg]![key] = rec;
    });
    Object.entries(ahRaw).forEach(([lg, keys]) => {
      ahAccuracyFlat[lg] = {};
      Object.entries(keys).forEach(([k, v]) => {
        if (v.n >= 8) ahAccuracyFlat[lg]![k] = v.hitRate;
      });
    });

    return {
      brier: overallBrier,
      recentBrier: recentBrier ?? 0,
      rps: overallRPS,
      recentRPS,
      logLoss: overallLogLoss,
      ece: overallEce,
      clv: res.length > 0 ? cSum / res.length : 0,
      roi: stk > 0 ? pnl / stk : 0,
      calibFactor,
      resolvedCount: res.length,
      leagueData: { ...lData, _leagueCalibFactors: leagueCalibFactors },
      segmentCalibFactors,
      segmentClv,
      bbnParams,
      calibFactorClamps: calibClamps,
      calibFactorClampCount: calibClamps.length,
      driftAlert:
        (overallEce != null && overallEce > 0.05) ||
        (overallRPS != null && recentRPS != null
          ? recentRPS > overallRPS + 0.02
          : recentBrier > overallBrier + 0.05),
      winRate: winRateCalc,
      totalPnl: pnl,
      totalStaked: stk,
      dynamicRhoParams,
      clvDecayCalibration: this.backtestCLV(res),
      ruinProb,
      ahAccuracy: ahAccuracyFlat,
      zipCoeffs: null,
    };
  }

  backtestCLV(resolvedBets: BetRecord[]): Record<string, unknown> {
    if (!resolvedBets || resolvedBets.length < 5) return {};
    const byMarket: Record<string, { predicted: number[]; actual: number[]; count: number }> = {};
    resolvedBets.forEach((b) => {
      if (b.clv === null || b.clv === undefined || !b.marketType) return;
      const mt = b.marketType;
      if (!byMarket[mt]) byMarket[mt] = { predicted: [], actual: [], count: 0 };
      byMarket[mt]?.predicted.push(b.predictedClv ?? 0);
      byMarket[mt]?.actual.push(b.clv);
      byMarket[mt]!.count++;
    });
    const calibration: Record<string, unknown> = {};
    Object.keys(byMarket).forEach((mt) => {
      const d = byMarket[mt]!;
      if (d.count < 3) return;
      const avgPred = d.predicted.reduce((s, v) => s + v, 0) / d.count;
      const avgActual = d.actual.reduce((s, v) => s + v, 0) / d.count;
      calibration[mt] = {
        correctionFactor: avgPred > 0 ? clamp(avgActual / avgPred, 0.3, 2.0) : 1.0,
        avgPredicted: avgPred,
        avgActual,
        sampleSize: d.count,
      };
    });
    return calibration;
  }

  async getBets(): Promise<BetRecord[]> {
    return this._load();
  }
  async getPendingBets(): Promise<BetRecord[]> {
    return (await this._load()).filter((b) => b.status === "pending");
  }
  async getResolvedBets(): Promise<BetRecord[]> {
    return (await this._load()).filter((b) => b.status === "resolved");
  }
  async getMetrics(): Promise<CalibrationMetrics> {
    return this.calculate(await this._load());
  }
}

// ── §8.3/§8.5 Significance accept-gate ───────────────────────────────────────

export interface SignificanceGateResult {
  accept: boolean;
  delta: number; // mean(candidate) − mean(baseline); negative = improvement for RPS
  ciLower: number; // 2.5th-pct bootstrap delta
  ciUpper: number; // 97.5th-pct bootstrap delta
  n: number;
  effectSize: number; // |delta|
  reason: string;
}

export interface SignificanceGateOptions {
  // [PR-16] Raised 30->300 (audit item): n=30 is barely enough for the CLT to
  // apply at all, nowhere near enough to reliably resolve a delta as small as
  // effectSizeFloor=0.002 against RPS's noise floor via bootstrap CI — a
  // "significant" result at n=30 is far more likely to be sampling luck than
  // a real model improvement. Never lower this for a core-param change.
  minN?: number; // minimum sample count floor (default 300)
  effectSizeFloor?: number; // minimum |delta| to accept (default 0.002; RPS frontier ≈ 0.21)
  alpha?: number; // two-sided confidence level (default 0.95)
  nBootstrap?: number; // resamples (default 1000; use 100–200 in tests)
}

/** §8.3/§8.5 significance accept-gate — bootstrap CI on the metric delta.
 *
 *  Input: paired arrays of per-fixture scores (e.g. RPS) for baseline and candidate models.
 *  For RPS, lower is better, so improvement means delta < 0.
 *
 *  Accepts if and only if:
 *    1. n ≥ minN  (sufficient sample)
 *    2. |delta| ≥ effectSizeFloor  (non-trivially small)
 *    3. 97.5th-pct of bootstrap delta < 0  (the entire 95% CI is on the improvement side)
 *
 *  For metrics where higher = better (e.g. accuracy), negate both arrays before calling.
 *  This gate is intentionally conservative — it stops noise from masquerading as signal. */
export function significanceAcceptGate(
  baseline: number[],
  candidate: number[],
  options: SignificanceGateOptions = {}
): SignificanceGateResult {
  const minN = options.minN ?? SIGNIFICANCE_MIN_N;
  const effectSizeFloor = options.effectSizeFloor ?? 0.002;
  const alpha = options.alpha ?? 0.95;
  const nBoot = options.nBootstrap ?? 1000;

  const n = Math.min(baseline.length, candidate.length);

  if (n < minN) {
    return {
      accept: false,
      delta: 0,
      ciLower: NaN,
      ciUpper: NaN,
      n,
      effectSize: 0,
      reason: `INSUFFICIENT_SAMPLES (n=${n} < minN=${minN})`,
    };
  }

  let baseSum = 0,
    candSum = 0;
  for (let i = 0; i < n; i++) {
    baseSum += baseline[i]!;
    candSum += candidate[i]!;
  }
  const delta = (candSum - baseSum) / n;
  const effectSize = Math.abs(delta);

  if (effectSize < effectSizeFloor) {
    return {
      accept: false,
      delta,
      ciLower: NaN,
      ciUpper: NaN,
      n,
      effectSize,
      reason: `BELOW_EFFECT_SIZE_FLOOR (|Δ|=${effectSize.toFixed(5)} < floor=${effectSizeFloor})`,
    };
  }

  // Per-observation deltas for resampling
  const diffs = Array.from({ length: n }, (_, i) => candidate[i]! - baseline[i]!);

  const bootDeltas: number[] = new Array(nBoot);
  for (let b = 0; b < nBoot; b++) {
    let sum = 0;
    for (let j = 0; j < n; j++) sum += diffs[Math.floor(Math.random() * n)]!;
    bootDeltas[b] = sum / n;
  }
  bootDeltas.sort((a, c) => a - c);

  const tail = (1 - alpha) / 2;
  const ciLower = bootDeltas[Math.floor(nBoot * tail)]!;
  const ciUpper = bootDeltas[Math.min(Math.floor(nBoot * (1 - tail)), nBoot - 1)]!;

  // Gate: entire 95% CI must be on the improvement side (ciUpper < 0 for RPS)
  const accept = ciUpper < 0;
  const reason = accept
    ? `ACCEPTED: Δ=${delta.toFixed(5)}, 95% CI=[${ciLower.toFixed(5)}, ${ciUpper.toFixed(5)}], n=${n}`
    : `REJECTED: CI upper ${ciUpper.toFixed(5)} ≥ 0 — delta not reliably negative at ${(alpha * 100).toFixed(0)}% confidence`;

  return { accept, delta, ciLower, ciUpper, n, effectSize, reason };
}

/** [Wave 2, WS2-A] THE public API every calibFactor consumer wires to.
 *  Returns a closure `(league, family) => calibFactor` a caller reads once
 *  per staking decision.
 *
 *  - `config.calibrationLedger !== "segment"` (i.e. "off"/"shadow"/"on"/
 *    unset): returns `metrics.calibFactor` unconditionally — byte-identical
 *    to every pre-Wave-2 call site, which read `ledger?.metrics?.calibFactor
 *    ?? 1.0` directly and never consumed `leagueCalibFactors` at all (verified
 *    via grep across execution/index.ts, marketExecutor.ts, batch/index.ts
 *    before this change — league-level shrinkage was computed but dead code).
 *  - `"segment"`: returns the segment's own factor when
 *    `segmentCalibFactors[segmentKey(league,family)].accepted` is true;
 *    otherwise falls back to the per-league factor
 *    (`leagueData._leagueCalibFactors[league]`, which itself already leans on
 *    global); otherwise falls back to the global `metrics.calibFactor`.
 *
 *  [Phase 5 drift guard] EVERY value this returns — global, league, or segment —
 *  passes through `boundCalibFactor` on the way out, so the drift bound holds
 *  even when `metrics` did not come from `calculate()` (a hand-built fixture, a
 *  consumer that assembled a partial literal, a stale object). `calculate()`
 *  already bounds its own output, so on the production path this is a no-op;
 *  it exists so the single choke point every consumer wires to can never hand an
 *  unbounded factor to `optimizedKelly`. An unaccepted segment's `.calibFactor`
 *  is never read (it is exactly 1.0 anyway) — the fallback chain below is the
 *  whole mechanism for thin segments. */
export function makeCalibFactorResolver(
  metrics: CalibrationMetrics,
  config: { calibrationLedger?: string }
): (league: string, family: MarketFamily) => number {
  const mode = config.calibrationLedger ?? "on";
  // Read lazily AND optionally. `metrics` reaches this function as a partial
  // literal from several callers (batch/index.ts falls back to
  // `{ calibFactor: 1.0, segmentCalibFactors: {}, leagueData: {} }`, but a
  // ledger carried in from disk may carry ONLY the fields its writer knew
  // about, e.g. `dynamicRhoParams`), so `leagueData` can legitimately be
  // absent. Dereferencing it unguarded threw at RESOLVER CONSTRUCTION — i.e.
  // before any market was priced and outside the drift guard's remit — which
  // failed the whole fixture with a TypeError instead of degrading to the
  // global factor. Optional chaining keeps the "no league data => global
  // factor" behaviour that a missing field has always meant.
  const leagueFactors = (
    metrics.leagueData as
      | { _leagueCalibFactors?: Record<string, { calibFactor: number; n?: number }> }
      | undefined
  )?._leagueCalibFactors;
  return (league: string, family: MarketFamily): number => {
    const globalFactor = (): number =>
      boundCalibFactor(metrics.calibFactor, {
        scope: "global",
        key: CALIB_FACTOR_GLOBAL_KEY,
        n: metrics.resolvedCount,
      }).value;
    if (mode !== "segment") return globalFactor();
    const key = segmentKey(league, family);
    const seg = metrics.segmentCalibFactors?.[key];
    if (seg?.accepted) {
      return boundCalibFactor(seg.calibFactor, {
        scope: "segment",
        key,
        league,
        family,
        n: seg.n,
      }).value;
    }
    const lg = leagueFactors?.[league];
    if (lg) {
      return boundCalibFactor(lg.calibFactor, {
        scope: "league",
        key: league,
        league,
        n: lg.n,
      }).value;
    }
    return globalFactor();
  };
}

// ── §8.4 Isotonic regression calibration (PAVA) ──────────────────────────────

/** Pool-Adjacent-Violators Algorithm — fits a monotone non-decreasing function
 *  through (predicted, actual) pairs. Returns calibrated values at each predicted input. */
function pava(predicted: number[], actual: number[]): number[] {
  const n = predicted.length;
  // Sort by predicted probability
  const idx = Array.from({ length: n }, (_, i) => i).sort((a, b) => predicted[a]! - predicted[b]!);
  const g: Array<{ sum: number; count: number }> = idx.map((i) => ({
    sum: actual[i]!,
    count: 1,
  }));
  // Merge violating adjacent blocks (isotonic constraint: non-decreasing)
  let i = 0;
  while (i < g.length - 1) {
    if (g[i]!.sum / g[i]!.count > g[i + 1]!.sum / g[i + 1]!.count) {
      g[i]!.sum += g[i + 1]!.sum;
      g[i]!.count += g[i + 1]!.count;
      g.splice(i + 1, 1);
      if (i > 0) i--;
    } else {
      i++;
    }
  }
  // Expand blocks back to per-sample values in original order
  const calibrated = new Array<number>(n);
  let gi = 0,
    remaining = g[0]!.count;
  for (const sortedPos of idx) {
    calibrated[sortedPos] = g[gi]!.sum / g[gi]!.count;
    remaining--;
    if (remaining === 0 && gi < g.length - 1) {
      gi++;
      remaining = g[gi]!.count;
    }
  }
  return calibrated;
}

/** §8.4 Post-hoc isotonic calibration of 1x2 probabilities against the resolution ledger.
 *
 *  Fits separate PAVA curves for home/draw/away using resolved bets that have both
 *  `fp` (predicted) and `homeGoals`/`awayGoals` (actual outcome). Renormalises after fit.
 *
 *  Returns the calibrated fp, or the original fp if < minSamples resolved records exist.
 *  Safe to call with an empty or partial ledger — falls back silently.
 *  [PR-16] minSamples raised 30->300 (audit item) — same reasoning as
 *  significanceAcceptGate's minN: 30 resolved bets is too thin a sample to
 *  fit a trustworthy PAVA isotonic curve without overfitting to noise. */
export function isotonicCalibrateFp(
  fp: { home: number; draw: number; away: number },
  resolvedBets: BetRecord[],
  minSamples = 300
): { home: number; draw: number; away: number } {
  const eligible = resolvedBets.filter(
    (b) =>
      b.fp &&
      typeof b.fp.home === "number" &&
      typeof b.fp.draw === "number" &&
      typeof b.fp.away === "number" &&
      typeof b.homeGoals === "number" &&
      typeof b.awayGoals === "number"
  );
  if (eligible.length < minSamples) return fp;

  const predHome = eligible.map((b) => b.fp!.home!);
  const predDraw = eligible.map((b) => b.fp!.draw!);
  const predAway = eligible.map((b) => b.fp!.away!);
  const actHome = eligible.map((b) => (b.homeGoals! > b.awayGoals! ? 1 : 0));
  const actDraw = eligible.map((b) => (b.homeGoals! === b.awayGoals! ? 1 : 0));
  const actAway = eligible.map((b) => (b.homeGoals! < b.awayGoals! ? 1 : 0));

  const calHome = pava(predHome, actHome);
  const calDraw = pava(predDraw, actDraw);
  const calAway = pava(predAway, actAway);

  // Interpolate calibrated value for the incoming fp using nearest-neighbour in predicted space
  function interpolate(pred: number[], cal: number[], query: number): number {
    let best = 0,
      bestDist = Infinity;
    for (let i = 0; i < pred.length; i++) {
      const d = Math.abs(pred[i]! - query);
      if (d < bestDist) {
        bestDist = d;
        best = cal[i]!;
      }
    }
    return best;
  }

  const rawH = interpolate(predHome, calHome, fp.home);
  const rawD = interpolate(predDraw, calDraw, fp.draw);
  const rawA = interpolate(predAway, calAway, fp.away);
  const total = rawH + rawD + rawA;
  if (total <= 0) return fp;
  return { home: rawH / total, draw: rawD / total, away: rawA / total };
}

// ── §8.4+ Platt scaling + ECE + log-loss ─────────────────────────────────────

/** Log-loss (binary cross-entropy) over a set of probability/label pairs.
 *  probs[i] = P(label=1); labels[i] ∈ {0, 1}.
 *  eps clamp prevents log(0). */
export function logLoss(probs: number[], labels: number[], eps = 1e-7): number {
  if (probs.length === 0 || probs.length !== labels.length) return NaN;
  let sum = 0;
  for (let i = 0; i < probs.length; i++) {
    const p = clamp(probs[i]!, eps, 1 - eps);
    sum += -(labels[i]! * Math.log(p) + (1 - labels[i]!) * Math.log(1 - p));
  }
  return sum / probs.length;
}

/** Expected Calibration Error — bucket-based reliability diagram metric.
 *  Splits [0,1] into `bins` equal-width buckets, returns weighted mean
 *  |mean(predicted) − mean(actual)| across occupied buckets.
 *  Lower is better; 0 = perfectly calibrated; > 0.05 triggers the drift alert. */
export function expectedCalibrationError(probs: number[], labels: number[], bins = 10): number {
  if (probs.length === 0 || probs.length !== labels.length) return NaN;
  const n = probs.length;
  const buckets: Array<{ sumP: number; sumL: number; count: number }> = Array.from(
    { length: bins },
    () => ({ sumP: 0, sumL: 0, count: 0 })
  );
  for (let i = 0; i < n; i++) {
    const p = clamp(probs[i]!, 0, 1);
    const b = Math.min(Math.floor(p * bins), bins - 1);
    buckets[b]!.sumP += p;
    buckets[b]!.sumL += labels[i]!;
    buckets[b]!.count++;
  }
  let ece = 0;
  for (const bk of buckets) {
    if (bk.count === 0) continue;
    const avgP = bk.sumP / bk.count;
    const avgL = bk.sumL / bk.count;
    ece += (bk.count / n) * Math.abs(avgP - avgL);
  }
  return ece;
}

export interface PlattParams {
  a: number;
  b: number;
}

/** Platt scaling — fits a logistic sigmoid f(x) = 1/(1+exp(a·x+b)) to
 *  (raw_score, label) pairs via 20 steps of gradient descent (lr=0.01).
 *  Initialises a=−1, b=0 (identity logit). Returns {a, b}.
 *
 *  Usage: calibratedP = 1/(1+exp(a*rawScore + b))
 *
 *  Convergence is fast for typical n<500 football datasets; 20 steps keeps
 *  this synchronous and sub-millisecond. Caller should verify loss decreases. */
export function plattScale(scores: number[], labels: number[], steps = 20, lr = 0.01): PlattParams {
  if (scores.length === 0 || scores.length !== labels.length) return { a: -1, b: 0 };
  let a = -1,
    b = 0;
  const n = scores.length;
  for (let step = 0; step < steps; step++) {
    let dA = 0,
      dB = 0;
    for (let i = 0; i < n; i++) {
      const p = 1 / (1 + Math.exp(a * scores[i]! + b));
      const err = p - labels[i]!;
      dA += err * scores[i]!;
      dB += err;
    }
    a -= (lr * dA) / n;
    b -= (lr * dB) / n;
  }
  return { a, b };
}

/** Apply Platt calibration to a raw score using fitted {a, b}. */
export function applyPlatt(rawScore: number, params: PlattParams): number {
  return clamp(1 / (1 + Math.exp(params.a * rawScore + params.b)), 0, 1);
}
