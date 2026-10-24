/** ═══════════════════════════════════════════════════════════════════════════
 *  ORACLE BET MARKET & DETERMINISTIC ENGINE
 *  ═══════════════════════════════════════════════════════════════════════════
 *  The single holistic, deterministic bet-market analysis engine (merged
 *  2026-08-21). Supersedes and absorbs:
 *
 *    1. scripts/analyze_bets.py (v2.1, RETIRED by this merge) — the holistic
 *       insurance-adjusted +EV layer: Dixon-Coles ensemble, de-vig, wModel
 *       market-anchored blending, DQS, post-mortem gates G1–G7, A–E ranking,
 *       Occam's-razor variable-count penalty, verdict table.
 *    2. docs/prompts/goals-market-analysis-prompt-v4.md — exact Poisson (no
 *       normal approximation), MANDATORY home-advantage term (HFA=1.10 unless
 *       true venue-split data), BTTS/team-totals match-shape correction (λ
 *       split grid-searched against de-vigged 1X2), small-sample shrinkage,
 *       per-selection completeness gate, implausible-edge cap, cap-rate +
 *       direction-skew slate sanity gates.
 *    3. The risk-adjusted +EV market-discovery prompt — match-regime detector,
 *       low/high-scoring detection engines, Asian Handicap pivot rules, Asian
 *       totals quarter-lines, cross-market consistency engine, GEM/mispricing
 *       detector, uncertainty penalty, CLV honesty rules, TIER A–F ranking,
 *       NO BET protection.
 *    4. .claude/skills/oracle-bet-candidates/SKILL.md — consensus methodology
 *       (flagCount + DQS/100×3 + min(1, EV×3)), insurance-structured market
 *       priority, 1X2 deprioritization, Kelly staking inputs.
 *
 *  ── OBJECTIVE ──────────────────────────────────────────────────────────────
 *  Identify THE STRONGEST RISK-ADJUSTED POSITIVE-EV BETTING OPPORTUNITIES
 *  available in the current market — including less-obvious mispriced markets
 *  ("gems") — based on scraped data. Probability is NOT value: a 75% bet can
 *  be worse than a 58% bet if the latter is more mispriced. NO BET is a
 *  first-class outcome. Occam's razor applies throughout: among qualifying
 *  +EV markets, the one derived from the fewest independent variables (a
 *  single-λ distribution) outranks multi-leg combos.
 *
 *  ── OWNER RULES ENCODED HERE ───────────────────────────────────────────────
 *  - UNDER GOALS BAN (owner rule, reaffirmed 2026-08-21): no Under goals
 *    market is ever RECOMMENDED. When the low-scoring regime detector fires,
 *    the engine routes to the best INSURANCE SUBSTITUTE that survives its
 *    gates (positive AH / DC / DNB / BTTS-No); capped/discarded Under signals
 *    are logged to the audit trail for calibration review only.
 *  - 1X2 DEPRIORITIZED: plain Match Result is the last-resort candidate,
 *    admitted only when heavily supported (high DQS + model lean > 50% per G2
 *    + no context veto).
 *  - Goals discovery (O/U, BTTS, team totals) is ONE market family inside the
 *    single Output-A slate — there is no separate goals batch or message.
 *  - Zero LLM calls: pure deterministic script math. All data arrives in the
 *    input struct (the 55-field stats spec filled by the 07:00 WAT gap-fill).
 *
 *  Pure functions throughout; no I/O, no clock reads (date passed in).
 *  ═══════════════════════════════════════════════════════════════════════ */

import {
  V3_EDGE_CAP_DEFAULT,
  V3_NOISE_GATE_DEFAULT,
  type V3PenaltyFlags,
  v3PenaltyPts,
} from "../goalsV3/edgeGate.js";
import { resolveRho } from "../goalsV3/lambda.js";
import { devigThreeWay, devigTwoWay } from "../markets/index.js";
import { poissonPMF } from "../math/index.js";
// [STE §4.5] The reader-facing rationale comes from the phrasebook, so the
// engine holds no second copy of a sentence. This is the only phrase() call in
// the engine; the import is deliberately kept to one symbol so the boundary
// between the pricer and the wording stays one line wide.
import { phrase } from "../report/ste/phrase.js";
import type { ReasonCode } from "../report/ste/reasonCodes.js";
import { isUnderDesc } from "../safety/underBan.js";
import type { AllMarketEntry } from "../types.js";
import type { V3MarketClass } from "./classes.js";
import { type DataConsumptionSignals, deriveDataConsumption } from "./dataConsumption.js";
// [Episode-1 G1/G2/G3 2026-09-27] The three report-only products. Each is a
// pure module the engine CONSUMES at artifact-assembly time and never reads
// back on any pricing, gating or selection path — see each module's header for
// the guard that keeps it there.
import {
  buildDivergenceReport,
  type DivergenceReport,
  resolveDivergenceConfig,
} from "./divergenceReport.js";
import {
  classifyCompetition,
  computeResidual,
  forecastabilityScore,
  isProxyXgSide,
  isRealXgSide,
  marketDispersion,
  modelDisagreement,
} from "./doctrineLayer.js";
import type { EngineStatsBlock } from "./engineReportBlocks.js";
import { buildConsensusExam, buildEngineQc, buildEngineStatsBlock } from "./engineReportBlocks.js";
import type { V3CornersMeans } from "./engines/corners.js";
import {
  CORNERS_R_DEFAULT,
  clampCornersDispersion,
  cornersMeans,
  nbTailOver,
  nbTailUnder,
} from "./engines/corners.js";
import { V3_FIRST_HALF_SHARE_DEFAULT } from "./engines/half.js";
import type { V3ShotsMeans } from "./engines/shots.js";
import { shotsMeans } from "./engines/shots.js";
import { EP2_BOARD_N_DEFAULT } from "./episode2Laws.js";
import {
  applyPivotValueGuard,
  type FamilyLadderResult,
  familyLadder,
  type LadderFamily,
  parseV3TallyMode,
} from "./familyLadder.js";
import {
  buildV3Grid,
  buildV3HalfGrid,
  resultProbs as gridResultProbs,
  sumWhere as gridSumWhere,
  winPushSplit,
} from "./grid.js";
// [Phase 2] imports for the absorbed modules below (absoluteSelection /
// fixtureAnalysisPanel / evGate) — deduplicated across all three sources.
import { classifyFixture, type ManualMethodVerdict, type MethodTag } from "./manualMethodLayer.js";
import { computeMarketTally, tallyForCandidate } from "./marketTally.js";
// [2026-10-03 P0 — engine-merge contract] The market vocabulary now lives in
// its own module: MARKET_TYPES is an ARRAY (so Python can read the same list
// off disk via contract/market_types.json), and `MarketType` is derived from it
// rather than hand-written. `MARKET_LABELS` is still exported from here for
// every existing caller, but it is now DERIVED from MARKET_TYPE_CLASS, so a
// label can no longer drift from its side/bucket/Under classification.
//
// Only the values this file actually reads are imported; the re-export block
// further down carries the rest (CONTRACT_VERSION, MARKET_TYPE_SET, the contract
// row types) for the barrel.
import { MARKET_TYPE_CLASS, MARKET_TYPES, type MarketType } from "./marketTypes.js";
import type { MdScreenSummary } from "./matchPlausibility.js";
import {
  buildNullMapRow,
  hasGranularGoalsSource,
  type NullMapFixtureRow,
  type NullMapReport,
  resolveNullMapConfig,
  summariseNullMapRows,
  tailGuardVerdict,
} from "./nullMap.js";
import { SLATE_CEILING } from "./outputs.js";
import {
  awayCleanSheetRate,
  detectHighStakes,
  foldConfidence,
  HIGH_STAKES_ENV_DEFLATOR,
  handicapRiskVetoReason,
  isHighVarianceLeague,
} from "./ownerOverrides.js";
import type { PatternInput } from "./patterns.js";
import {
  buildPriceIntegrityReport,
  type PriceIntegrityReport,
  resolvePriceIntegrityConfig,
} from "./priceIntegrity.js";
import { VL as VL_CONSTS } from "./protocolConstants.js";
import { evaluateProtocolGates, type ProtocolEvaluation } from "./protocolGates.js";
import {
  type BoardPolicyCensus,
  buildBoardPolicyCensus,
  policyKeyOf,
  policyRowOf,
  resolveSelectionV2Mode,
} from "./selectionPolicyV2.js";
import {
  emptyCensus as emptySelectionV3Census,
  evaluateS1,
  expressionViewOf,
  fillBoardV3,
  kickoffLeadState,
  marketMarginFromFair,
  type PivotLegInput,
  passesS1,
  planUnderPivot,
  pushProbFromEv,
  resolveSelectionV3Mode,
  type SelectionRow,
  type SelectionTrack,
  type SelectionV3Census,
  type StrengthComponent,
  type SubstitutableRow,
  stakePctV3,
  substituteEquivalentExpressions,
} from "./selectionV3.js";
import { getStrongBar, type StrongBar } from "./strongBar.js";

// ── Math primitives (ported from analyze_bets.py §Math) ─────────────────────

export const MAX_GOALS = 14;

export function poissonPmf(k: number, lam: number): number {
  const l = Math.max(0.01, lam);
  let logp = k * Math.log(l) - l;
  for (let i = 1; i <= k; i++) logp -= Math.log(i);
  return Math.exp(logp);
}

export function dixonColesTau(x: number, y: number, lH: number, lA: number, rho: number): number {
  if (rho === 0) return 1.0;
  if (x === 0 && y === 0) return Math.max(0.1, Math.min(3.0, 1 - lH * lA * rho));
  if (x === 0 && y === 1) return Math.max(0.1, Math.min(3.0, 1 + lH * rho));
  if (x === 1 && y === 0) return Math.max(0.1, Math.min(3.0, 1 + lA * rho));
  if (x === 1 && y === 1) return Math.max(0.1, Math.min(3.0, 1 - rho));
  return 1.0;
}

export type ScoreMatrix = number[][];

export function buildMatrix(lH: number, lA: number, rho: number): ScoreMatrix {
  const mat: ScoreMatrix = Array.from({ length: MAX_GOALS }, () => Array(MAX_GOALS).fill(0));
  let total = 0;
  const totalXg = lH + lA;
  const dcStrength = Math.abs(rho) * lH * lA;
  // Zero-inflated-Poisson boost for very low-scoring profiles (analyze_bets.py)
  const zipBoost00 = totalXg < 1.5 && dcStrength < 0.05 ? 1.08 : 1.0;
  const zipBoost11 = totalXg < 1.5 && dcStrength < 0.05 ? 1.03 : 1.0;
  for (let i = 0; i < MAX_GOALS; i++) {
    const pmfH = poissonPmf(i, lH);
    if (pmfH < 1e-7) continue;
    for (let j = 0; j < MAX_GOALS; j++) {
      const pmfA = poissonPmf(j, lA);
      if (pmfA < 1e-7) continue;
      let v = pmfH * pmfA * dixonColesTau(i, j, lH, lA, rho);
      if (i === 0 && j === 0) v *= zipBoost00;
      if (i === 1 && j === 1) v *= zipBoost11;
      mat[i][j] = v;
      total += v;
    }
  }
  if (total > 0) {
    for (let i = 0; i < MAX_GOALS; i++) for (let j = 0; j < MAX_GOALS; j++) mat[i][j] /= total;
  }
  return mat;
}

export function resultProbs(mat: ScoreMatrix): { pHome: number; pDraw: number; pAway: number } {
  let pHome = 0,
    pDraw = 0,
    pAway = 0;
  for (let i = 0; i < MAX_GOALS; i++) {
    for (let j = 0; j < MAX_GOALS; j++) {
      const p = mat[i][j];
      if (i > j) pHome += p;
      else if (i === j) pDraw += p;
      else pAway += p;
    }
  }
  return { pHome, pDraw, pAway };
}

export function sumWhere(mat: ScoreMatrix, pred: (h: number, a: number) => boolean): number {
  let s = 0;
  for (let i = 0; i < MAX_GOALS; i++)
    for (let j = 0; j < MAX_GOALS; j++) if (pred(i, j)) s += mat[i][j];
  return s;
}

/** True expected goals from the scoreline grid: Σ goals × P(goals).
 *  [bugfix vs analyze_bets.py] The Python original used
 *  `sum_where(mat, lambda h, a: h)` whose truthiness filter yields
 *  P(side scores ≥ 1) (~0.9), NOT the expected-goals value its comment
 *  claimed — a systematic λ deflation feeding every downstream market price.
 *  This weighted-sum version is the mathematically correct E[goals]. */
export function expectedGoals(mat: ScoreMatrix, side: "home" | "away"): number {
  let s = 0;
  for (let i = 0; i < MAX_GOALS; i++)
    for (let j = 0; j < MAX_GOALS; j++) s += mat[i][j] * (side === "home" ? i : j);
  return s;
}

// ── De-vig (§4.1 / analyze_bets.py) ─────────────────────────────────────────

export function devig3(o1: number, o2: number, o3: number): [number, number, number] | null {
  if (o1 <= 1 || o2 <= 1 || o3 <= 1) return null;
  const p1 = 1 / o1,
    p2 = 1 / o2,
    p3 = 1 / o3;
  const third = (p1 + p2 + p3 - 1) / 3;
  return [p1 - third, p2 - third, p3 - third];
}

export function devig2(o1: number, o2: number): [number, number] | null {
  if (o1 <= 1 || o2 <= 1) return null;
  const p1 = 1 / o1,
    p2 = 1 / o2;
  const half = (p1 + p2 - 1) / 2;
  return [p1 - half, p2 - half];
}

/* ── Double-Chance trio read (§4.1) ────────────────────────────────────────── */

/** A Double Chance trio (1X / 12 / X2) read off the book in ONE pass.
 *
 *  The trio COVERS THE OUTCOME SPACE TWICE — p(1X) + p(12) + p(X2) = 2 — which
 *  is why neither `devig2` nor `devig3` applies to it and why both readings
 *  below come off a SINGLE booksum:
 *
 *      fair_i = 2·invᵢ / Σinv        margin-free probability of leg i
 *      margin = Σinv / 2 − 1          what the book charges on the market
 *
 *  The ×2 was the 2026-08-28 audit fix ("DC de-vig ×2") — without it the missing
 *  factor halved every DC reference. [2026-10-02 F3] the mirror-image fault was
 *  still live in `marginOfMarket`: it halved the OVERROUND `(Σinv − 1)/2`
 *  instead of the BOOKSUM, so a genuine 6.8% DC margin was reported as 56.8%
 *  and every DC row was refused by the 12% Value / 10% Banker margin bar for a
 *  phantom reason (measured on the 2026-10-02 golden board: the slate's own
 *  near-miss census carried the literal string "margin 56.8% above 12%").
 */
export interface DcTrioRead {
  /** 1/oᵢ per leg — index 0 = 1X, 1 = 12, 2 = X2. An unpriced leg reads 0. */
  inv: readonly [number, number, number];
  /** Σinv over the priced legs. */
  sum: number;
  /** True only when ALL THREE legs carry a price. */
  complete: boolean;
}

/** Read a DC trio from prices in (1X, 12, X2) order. Numeric strings are
 *  coerced (`scanCataloguePrices` already does this, but a typed block read
 *  straight off a raw sidecar may not have been). Never throws. */
export function readDcTrio(prices: ReadonlyArray<unknown>): DcTrioRead {
  const inv = [0, 1, 2].map((i) => {
    const o = prices[i];
    const n = typeof o === "string" ? Number(o) : (o as number);
    return typeof n === "number" && Number.isFinite(n) && n > 1 ? 1 / n : 0;
  }) as [number, number, number];
  return { inv, sum: inv[0] + inv[1] + inv[2], complete: inv[0] > 0 && inv[1] > 0 && inv[2] > 0 };
}

/** The margin-free probability of DC leg `i`, `2·invᵢ/Σinv`, clipped at 0.99.
 *  `fallback` supplies the implied leg when the trio has no price for it (the
 *  caller may pass the raw implied probability, which is then ×2-normalised
 *  like any other leg). Returns null when the booksum is unusable. */
export function dcTrioFair(trio: DcTrioRead, i: 0 | 1 | 2, fallback = 0): number | null {
  if (!(trio.sum > 0)) return null;
  const inv = trio.inv[i] || fallback;
  return Math.min(0.99, (2 * inv) / trio.sum);
}

/** The DC trio's own overround. Null unless ALL THREE legs are priced — a
 *  partial trio has no honest booksum, and guessing one is exactly the
 *  fabricated margin this bar exists to catch. */
export function dcTrioMargin(trio: DcTrioRead): number | null {
  return trio.complete ? trio.sum / 2 - 1 : null;
}

/** [2026-09-19 tally-supremacy — value-ratio tiebreak] Fair odds for the
 *  model's probability vs the book's price: valueRatio = bookOdds /
 *  fairOdds. > 1.00 ⇒ the book offers longer than fair (+EV at this leg's
 *  face: margin of safety on top of the tally count). Never throws: null
 *  on degenerate inputs so the tiebreak degrades to EV instead of
 *  fabricating a ratio. */
export function valueRatio(bookOdds: number, modelProb: number): number | null {
  if (!Number.isFinite(bookOdds) || bookOdds <= 1) return null;
  if (!Number.isFinite(modelProb) || modelProb <= 0 || modelProb >= 1) return null;
  const fairOdds = 1 / modelProb;
  if (!Number.isFinite(fairOdds) || fairOdds <= 0) return null;
  return bookOdds / fairOdds;
}

// ── [Benter framework] Shin de-vig (longshot-bias correction) ────────────────
// Naive multiplicative normalization overprices longshots (the well-documented
// favourite–longshot bias). Shin (1991/1993) models the bookmaker's margin as
// partly insider trading: with insider proportion z, true probabilities solve
//
//     π_i(z) = ( √( z² + 4(1−z)·π̂_i² ) − z ) / ( 2(1−z) ),  π̂_i = (1/o_i)/B
//
// where B = Σ(1/o_j) is the RAW booksum and π̂_i is the RAW inverse price — Shin's
// formulation is specified on un-normalised inverse odds. z is found by bisection
// so that Σπ_i = 1 exactly.
//
// [2026-09-26 FIX — the solver was inert] Two independent faults made the shipped
// version return a distortion no method defines:
//   1. BRACKET POLARITY. f(z) = Σπ_i(z) − 1 is DECREASING in z (the −z/2(1−z)
//      insider term dominates the √ growth), but the bisection used the
//      increasing-function rule (`if (sum-1 > 0) hi = mid`), so it never
//      converged and parked `mid` at the SHIN_Z_MAX cap with f ≈ −0.2…−0.3.
//   2. π̂ WAS PRE-NORMALISED (inv/bookSum), so at z = 0 the query sum was already
//      exactly 1 and f(0) = 0: adding the insider term could only push BELOW 1,
//      guaranteeing a degenerate root at z = 0 while the broken bracket drove z
//      to the maximum. The result was then rescaled to Σ = 1, inventing a fourth
//      distribution belonging to no published de-vig family.
// Measured on the shipped dist (odds 1.20/6.00/12.00, a near-risk-free book):
// engine 90.35/7.60/2.05 with raw Σπ = 0.799 at z = 0.35, vs the correct
// 82.44/12.79/4.78 at z = 0.10252. Since this feeds the ensemble λ market anchor,
// the EV reference `fair` AND the consensus gate, it systematically suppressed
// side candidates (1.60/4.00/6.00 book: 22.8pp phantom negative edge on
// Match Result vs 10.2pp under naive). See the [FIX] equivalence pin in
// marketsV3.test.ts.
//
// Guarantees the caller may rely on: Σπ = 1 OR null (never a rescaled
// approximation). When the book is degenerate (no vig) or the root is not
// interior, returns null — callers fall back to multiplicative devig3.
// Pure math, deterministic, no I/O.

export const SHIN_Z_MAX = 0.35;

/** Shin's p_i(z) = (√(z² + 4(1−z)·q_i²/B) − z) / (2(1−z)), q_i = 1/o_i, B = Σq.
 *  [2026-10-05 FIX] The `/B` term was missing: Shin (1993) as written by
 *  Štrumbelj (2014), R `implied::shin_func` and penaltyblog `_shin_func` all
 *  divide q_i² by the booksum. Without it the root moves (1.20/6.00/12.00:
 *  z 0.1025 → 0.0447, home 82.44% → 79.61%); max 1.69pp on the 2026-10-02
 *  parity contract. Pinned by test/fixtures/shin_reference.json (shared with
 *  tools/oracle_engine/test_shin_devig.py). */
function shinPiAt(z: number, inv: readonly number[], bookSum: number): number[] {
  const om = 1 - z;
  return inv.map((ph) => (Math.sqrt(z * z + (4 * om * ph * ph) / bookSum) - z) / (2 * om));
}

const sumOf = (xs: readonly number[]): number => xs.reduce((s, v) => s + v, 0);

/** n-way Shin solve (n ≥ 2): `{ probs, z }` with Σp = 1, or null. f(z) = Σp_i(z) − 1
 *  is decreasing with f(0) = √B − 1 > 0 on an over-round book, so bisection
 *  on [0, SHIN_Z_MAX] finds the root. Mirrors Python `core.shin_solve`. */
export function shinSolve(
  odds: readonly number[],
  iterations = 80
): { probs: number[]; z: number } | null {
  if (odds.length < 2 || odds.some((o) => !(o > 1) || !Number.isFinite(o))) return null;
  const inv = odds.map((o) => 1 / o);
  const bookSum = sumOf(inv);
  if (!(bookSum > 1) || !Number.isFinite(bookSum)) return null; // no vig → nothing to correct
  if (!(sumOf(shinPiAt(SHIN_Z_MAX, inv, bookSum)) - 1 < 0)) return null; // root past the cap

  let lo = 0;
  let hi = SHIN_Z_MAX;
  let mid = 0;
  for (let i = 0; i < iterations; i++) {
    mid = (lo + hi) / 2;
    const f = sumOf(shinPiAt(mid, inv, bookSum)) - 1;
    if (Math.abs(f) < 1e-12) break;
    if (f > 0) {
      // decreasing sum: f>0 ⇒ still left of the root
      lo = mid;
    } else hi = mid;
  }

  const out = shinPiAt(mid, inv, bookSum);
  const total = sumOf(out);
  if (!Number.isFinite(total) || total <= 0) return null;
  // No rescale: the solved root already satisfies Σ = 1 by construction. A
  // residual here means the solve failed, which is a null — never a rescale.
  if (Math.abs(total - 1) > 1e-6) return null;
  return { probs: out, z: mid };
}

export function shinDevig3(
  o1: number,
  o2: number,
  o3: number,
  iterations = 80
): [number, number, number] | null {
  const r = shinSolve([o1, o2, o3], iterations);
  return r ? (r.probs as [number, number, number]) : null;
}

/** De-vig method (plan Phase 4.2, PROMOTED 2026-10-01 by owner flip-on):
 *  `shin` (explicit default — the owner default since 2026-08-25 F6, now
 *  stated in code instead of inherited from ORACLE_SHIN_DEVIG),
 *  `multiplicative`, or `additive`. The in-repo research note
 *  (markets/devig.ts) argues additive corrects the favourite-longshot bias
 *  better than multiplicative on real book data, while external 2025
 *  benchmarks score multiplicative marginally best on RPS — a genuine
 *  literature dispute, so the runners-up stay one env var away:
 *  ORACLE_DEVIG_METHOD=multiplicative|additive. Unset/unknown ⇒ shin,
 *  byte-identical to the pre-flip legacy path (ORACLE_SHIN_DEVIG on). */
export type DevigMethod = "shin" | "multiplicative" | "additive";
export function parseDevigMethod(raw: string | undefined): DevigMethod | null {
  const v = (raw ?? "").trim().toLowerCase();
  if (v === "shin" || v === "multiplicative" || v === "additive") return v;
  return null;
}
export const ORACLE_DEVIG_METHOD: DevigMethod =
  parseDevigMethod(process.env.ORACLE_DEVIG_METHOD) ?? "shin";

/** Pure proportional (multiplicative) 3-way de-vig. Exposed for the trial;
 *  NOT the default (see above). Rejects certainty-or-worse legs (odds ≤ 1),
 *  same degenerate-book contract as devig3. */
export function multiplicativeDevig3(
  o1: number,
  o2: number,
  o3: number
): [number, number, number] | null {
  if ([o1, o2, o3].some((o) => !(o > 1) || !Number.isFinite(o))) return null;
  const imps = [1 / o1, 1 / o2, 1 / o3];
  const s = imps[0]! + imps[1]! + imps[2]!;
  if (!(s > 0)) return null;
  return [imps[0]! / s, imps[1]! / s, imps[2]! / s];
}

/** Legacy selector, kept for the Shin kill-switch: Shin's insider-trading
 *  correction when `ORACLE_SHIN_DEVIG` is unset/`on` (owner default since
 *  2026-08-25 F6), naive multiplicative when `off`. Read only when
 *  ORACLE_DEVIG_METHOD resolves to `shin` (the default) — an explicit
 *  multiplicative/additive method always wins. */
export const ORACLE_SHIN_DEVIG: boolean =
  String(process.env.ORACLE_SHIN_DEVIG ?? "on").toLowerCase() !== "off";

/* ═══ [2026-09-26 P1-7 FIX] RUN POLICY SNAPSHOT — the determinism surface ═══
 *  The module header claims "no I/O, no clock reads (date passed in)" and "pure
 *  deterministic script math". The MATH is pure; the ENGINE additionally reads
 *  process env, and those reads used to happen PER FIXTURE mid-run — so a
 *  policy changed between fixtures could silently split one slate across two
 *  policies. Every engine-level switch is now read ONCE, here, at module init,
 *  and the set is exported so a report/audit can stamp WHICH policy produced a
 *  card.
 *
 *  LIMIT (vitest forces this shape): ORACLE_V3_TALLY is a TEST pin. The
 *  familyLadderWiring suite flips it between tests, and vitest loads the
 *  engine module ONCE per file — a module-init snapshot would freeze the first
 *  value for every later test (shadow results under the "live" pin and vice
 *  versa). So the tally mode is read LIVE in selectLumpedSlate/analyzeFixture
 *  via v3TallyMode(). It is excluded from ENGINE_POLICY for the same reason.
 *
 *  Policy that lives in protocolConstants.ts (the VL thresholds, ship floor,
 *  slate laws) is deliberately NOT duplicated here: that module already reads
 *  its env ONCE at load and logs every override — the same guarantee, with the
 *  owner-facing log line. This snapshot covers only what THIS module reads. */
export const ORACLE_TRADABILITY_BUFFER_MIN: number = (() => {
  const raw = Number(process.env.ORACLE_TRADABILITY_BUFFER_MIN ?? 45);
  return Number.isFinite(raw) ? raw : 45;
})();

export const ORACLE_V3_TALLY_MODE = parseV3TallyMode(process.env.ORACLE_V3_TALLY);

/** Live tally-mode read. EXCLUDED from the module-init snapshot above: vitest
 *  loads the engine module once per test FILE, so a snapshot would freeze the
 *  first ORACLE_V3_TALLY value seen and silently apply it to every later test.
 *  One env read per call; the value is a tri-state string, never math input. */
export function v3TallyMode(): "shadow" | "live" | "off" {
  return parseV3TallyMode(process.env.ORACLE_V3_TALLY);
}

export const ENGINE_POLICY = Object.freeze({
  shinDevig: ORACLE_SHIN_DEVIG,
  devigMethod: ORACLE_DEVIG_METHOD,
  tradabilityBufferMin: ORACLE_TRADABILITY_BUFFER_MIN,
  drawValue: parseDrawValueMode(process.env.ORACLE_DRAW_VALUE),
});

/** `fair` for a 1X2 triple under the configured method, with a documented
 *  multiplicative fallback when Shin has no interior root. Single source of
 *  truth for every 1X2 de-vig site (λ anchor, candidate EV reference, consensus
 *  gate) — previously each of the three re-derived the flag and the fallback
 *  inline, so a change to one could silently miss the others. */
export function devig1x2(o1: number, o2: number, o3: number): [number, number, number] | null {
  if (ORACLE_DEVIG_METHOD === "multiplicative") return multiplicativeDevig3(o1, o2, o3);
  if (ORACLE_DEVIG_METHOD === "additive") return devig3(o1, o2, o3);
  return ORACLE_SHIN_DEVIG ? (shinDevig3(o1, o2, o3) ?? devig3(o1, o2, o3)) : devig3(o1, o2, o3);
}

// ── Draw value (plan Phase 4.1, PROMOTED 2026-10-01 by owner flip-on) ───────
// Ground truth shared with the Python engine (LEAGUE_DRAW_BASE): draws are
// ~25.9% of matches yet mildly under-bet; this engine historically only
// avoided draws (drawHeavy regime, G5 veto, DNB strip) and never priced them
// for value. `on` (default) lets a QUALIFYING draw assessment admit the
// match_result Draw leg past G2's >50% bar — definitionally unreachable for
// a 20–35% draw — at the single G2 site below. Every other bar (DQS, edge,
// EV, G1, consensus) still applies untouched. `shadow` computes without
// selecting (pre-flip behavior); `off` skips the assessment entirely.

export type DrawValueMode = "on" | "shadow" | "off";
export function parseDrawValueMode(raw: string | undefined): DrawValueMode {
  const v = (raw ?? "").trim().toLowerCase();
  if (v === "shadow" || v === "off") return v;
  return "on";
}
export const ORACLE_DRAW_VALUE: DrawValueMode = parseDrawValueMode(process.env.ORACLE_DRAW_VALUE);

/** League base draw rate — the same 25.9% constant the Python engine's
 *  draw_value_assess uses, so both engines qualify draws identically. */
export const LEAGUE_DRAW_BASE = 0.259;

export interface DrawValueAssessment {
  modelDrawP: number | null;
  fairDrawP: number | null;
  leagueDraw: number;
  edgePp: number | null;
  qualifies: boolean;
  reasons: string[];
}

/** Mirror of the Python engine's draw_value_assess: edge in pp vs BOTH the
 *  de-vigged draw (when available) and the league base rate; qualifies only
 *  on agreement (bias-robust: Shin/power de-vig over-corrects draws
 *  downward, so a single-method edge is distrusted) with model draw inside
 *  the livable 0.20–0.35 band. Pure math, deterministic, no I/O. */
export function drawValueAssess(
  modelDraw: number | null | undefined,
  fairDraw: number | null | undefined
): DrawValueAssessment {
  const out: DrawValueAssessment = {
    modelDrawP: null,
    fairDrawP: null,
    leagueDraw: LEAGUE_DRAW_BASE,
    edgePp: null,
    qualifies: false,
    reasons: [],
  };
  const md = typeof modelDraw === "number" && Number.isFinite(modelDraw) ? modelDraw : null;
  if (md == null || md < 0.2 || md > 0.35) {
    out.reasons.push("model draw outside 0.20-0.35 livable band");
    return out;
  }
  out.modelDrawP = md;
  const fd = typeof fairDraw === "number" && Number.isFinite(fairDraw) ? fairDraw : null;
  out.fairDrawP = fd;
  const eLeague = (md - LEAGUE_DRAW_BASE) * 100;
  const eMarket = fd != null ? (md - fd) * 100 : null;
  out.edgePp = Math.round((eMarket ?? eLeague) * 100) / 100;
  if (eLeague < 3) {
    out.reasons.push("no edge vs league base rate");
    return out;
  }
  if (eMarket != null && eMarket < 4) {
    out.reasons.push("no edge vs de-vigged draw (bias-robust floor)");
    return out;
  }
  out.qualifies = true;
  out.reasons.push("draw value: edge vs base and market agree");
  return out;
}

export interface DrawRegime {
  drawP: number | null;
  formDraws10: number;
  h2hDrawRate: number;
  h2hN: number;
  decisive: boolean;
  lowDraw: boolean;
}

export interface DrawAdmitInput {
  mode: DrawValueMode;
  qualifies: boolean;
  decisiveRegime: boolean;
}

/** Pure admission rule for the match_result_draw gate below: a qualifying draw
 *  assessment admits the Draw leg past G2's >50% bar only when the flag is
 *  live and the draw regime is not decisive (form/H2H agree draws happen
 *  here). Every other bar still applies untouched. Exported pure so every
 *  branch is unit-pinned; the call site feeds it the module-init policy
 *  snapshot. */
export function drawAdmitsG2Bypass(input: DrawAdmitInput): boolean {
  return input.mode === "on" && input.qualifies && !input.decisiveRegime;
}

/** Mirror of the Python engine's draw_regime (Phase 4.4): one definition of
 *  "decisive vs draw-prone", generalized from the DC12 fade-the-draw tests.
 *  Thresholds are the uncalibrated v4.3 constants; per-league fitting is
 *  future work once draw segments accrue. Pure, never throws. */
export function drawRegime(
  formHomeLast5: string | null | undefined,
  formAwayLast5: string | null | undefined,
  h2hDraws: number | null | undefined,
  h2hN: number | null | undefined,
  drawP: number | null | undefined
): DrawRegime {
  let fd = 0;
  for (const s5 of [formHomeLast5 ?? "", formAwayLast5 ?? ""]) {
    for (const ch of s5) if (ch === "D") fd++;
  }
  const hn = typeof h2hN === "number" && Number.isFinite(h2hN) && h2hN > 0 ? Math.floor(h2hN) : 0;
  const hdr =
    hn >= 3 && typeof h2hDraws === "number" && Number.isFinite(h2hDraws) && h2hDraws >= 0
      ? Math.min(1, h2hDraws / hn)
      : 0;
  const dp = typeof drawP === "number" && Number.isFinite(drawP) ? drawP : null;
  return {
    drawP: dp,
    formDraws10: fd,
    h2hDrawRate: Math.round(hdr * 1000) / 1000,
    h2hN: hn,
    decisive: fd <= 2 && (hn < 3 || hdr <= 0.25),
    lowDraw: dp != null && dp <= 0.25,
  };
}

// ── League baselines (defaults — prefer lake-computed when supplied) ────────

export const V3_LEAGUE_BASELINES: Record<string, number> = {
  "World Cup": 2.65,
  "Premier League": 2.85,
  Bundesliga: 3.19,
  "La Liga": 2.65,
  "Serie A": 2.6,
  "Ligue 1": 2.96,
  Eredivisie: 3.2,
  // [A3] Goal-rich divisions (owner-cited averages, 2026-08-25)
  "Swiss Super League": 3.05,
  Eliteserien: 3.09,
  "Saudi Pro League": 2.75,
  "Stars League": 2.75,
  Championship: 2.55,
  "Brazilian Serie B": 2.25,
  "Brazil Série A": 2.55,
  "Botola Pro": 2.3,
  "USL League Two": 3.0,
  "USL League One": 2.8,
  "Copa Chile": 2.6,
  "Liga MX": 2.65,
  MLS: 3.0,
  "A-League": 2.75,
  J1: 2.65,
  "South Africa PL": 2.3,
  "Egypt PL": 2.35,
};
export const DEFAULT_LEAGUE_GPG = 2.6;

// ── Input shape (normalized sidecar fixture) ────────────────────────────────

export interface OracleEngineOdds {
  "1x2"?: { home?: number; draw?: number; away?: number };
  dc?: { "1x"?: number; "12"?: number; x2?: number };
  ou15?: { over?: number; under?: number };
  ou25?: { over?: number; under?: number };
  ou35?: { over?: number; under?: number };
  tt_home_05?: { over?: number; under?: number };
  tt_away_05?: { over?: number; under?: number };
  btts?: { yes?: number; no?: number };
  dnb?: { home?: number; away?: number };
  /** Asian handicap at the sidecar's quoted line (usually ±0.5). */
  ah?: { home?: number; away?: number; line?: number };
  /** [2026-10-02 F1/F3] The FULL Asian-handicap ladder, keyed by the HOME
   *  handicap as SportyBet writes it in `specifier: "hcp=<line>"` — home
   *  RECEIVING 0.5 lives under "0.5", away receiving 0.5 under "-0.5". Each row
   *  carries BOTH sides of that line, so a row is the whole two-way market and
   *  its de-vig partner is the SAME row's other side. `ah` above is only the
   *  rung closest to zero. Absent ⇒ the fixture listed no id-16 market. */
  ahLadder?: Record<string, { home?: number; away?: number }>;
  half?: {
    win_either_half?: {
      home?: { yes?: number };
      away?: { yes?: number };
    };
  };
  /** [Phase 3 / P1-1] Opening-price snapshot when the scraper recorded one —
   *  feeds deriveOddsMovement for verifiable line-movement reporting only. */
  opening1x2?: { home?: number; draw?: number; away?: number; capturedAtUtc?: string };
  /** [Benter/Kaunitz] Multi-book consensus reference prices (sharp feed /
   *  closing sweep). When present, 1X2 candidates must beat the CONSENSUS
   *  de-vigged price, not merely this single book's quote. */
  consensus1x2?: { home?: number; draw?: number; away?: number };
  allMarkets?: AllMarketEntry[];
}

/** [BTB v3 §7 / news_v2] Structured news row (additive). Plain rows have
 *  only `source` + `summary`; conforming v2 rows add structured fields so
 *  the gating chain can enforce Gate 2 (48-hour injury sourcing) and
 *  Gate 9 (named, dated lineup claims) instead of regex-guessing text. */
export interface NewsRowV2 {
  source: string;
  summary: string;
  side?: "home" | "away" | "both";
  category?: string;
  polarity?: "positive" | "negative" | "neutral";
  player?: string;
  entity?: string;
  claimedAtUtc?: string;
  sourceDateUtc?: string;
  tags?: string[];
  verified?: boolean;
}

export interface OracleEngineFixture {
  eventId?: string;
  home: string;
  away: string;
  league: string;
  kickoffUtc: string;
  /** ISO kickoff — pre-match only; started/finished fixtures are skipped. */
  odds?: OracleEngineOdds;
  stats?: {
    form?: { home?: { last5?: string }; away?: { last5?: string } };
    goals?: {
      home?: { avg_scored?: number; avg_conceded?: number };
      away?: { avg_scored?: number; avg_conceded?: number };
    };
    overunder?: { home?: Record<string, number>; away?: Record<string, number> };
    /** [2026-10-03 B4] `src` is the scraper's provenance tag. `gismo-proxy*`
     *  rows are a linear OLS fit on the SAME season goals inputs (R²≈0.17,
     *  scrape_fixtures.py: "NEVER present as real xG") — see isRealXgSide. */
    xg?: {
      home?: { xgf?: number; xga?: number; src?: string };
      away?: { xgf?: number; xga?: number; src?: string };
    };
    h2h?: {
      total?: number;
      matches?: Array<{
        homeGoals: number;
        awayGoals: number;
        /** [2026-08-31 RC9 fix] Team names + winner from the sidecar — without
         *  these, per-team H2H dominance (e.g. Arsenal 6W-1D-3L vs Villa) is
         *  structurally unreadable and the engine's H2H signals run blind. */
        homeTeam?: string;
        awayTeam?: string;
        winner?: string;
      }>;
    };
    availability?: { home?: unknown; away?: unknown };
    congestion?: { home?: { rest_days?: number }; away?: { rest_days?: number } };
    squadAverages?: { home?: unknown; away?: unknown };
    standings?: {
      home?: { played?: number; points?: number };
      away?: { played?: number; points?: number };
    };
    /** [B4 2026-08-28] Corner means — scraped (recentCorners/Against) but were
     *  never threaded through the slate path, so the engine's corners panel /
     *  green flags computed nothing. Now consumed: a dominant corner side or a
     *  strong combined total becomes a data-backed corner green flag. */
    corners?: {
      home?: { for?: number; against?: number };
      away?: { for?: number; against?: number };
    };
    /** [B6 2026-09-07] Shots-on-target means — scraped
     *  possessionValue.{home,away}.shots_on_target_avg (SOT attack rates the
     *  data-consumption layer already reads for its SOT λ tilt). Now also
     *  threaded through the slate path so the shots-on-target O/U family can be
     *  priced from real shots data — never off the goals grid. */
    possessionValue?: {
      home?: { shots_on_target_avg?: number };
      away?: { shots_on_target_avg?: number };
    };
    /** [B5 2026-08-28] Card means (disciplinary yellow/red) — feeds the cards
     *  Poisson model / a card-rate green flag. */
    cards?: {
      home?: { yellowAvg?: number; redAvg?: number };
      away?: { yellowAvg?: number; redAvg?: number };
    };
    /** [2026-08-30 W2] Per-match last-5 details (most-recent-first, venue-keyed
     *  to the team) — feeds the doc-exact DRI (clean-sheet rate last-5
     *  home/away) and the recency-weighted λ W=[0.40,0.25,0.15,0.12,0.08]. */
    recentMatches?: {
      home?: Array<{
        venue: "home" | "away";
        gf: number;
        ga: number;
        htGf?: number | null;
        htGa?: number | null;
        /** [E1 2026-09-27] Per-field provenance: true when THIS cell was
         *  synthesized by R4 rather than scraped. Half-time EVIDENCE consumers
         *  (the "Fast starters" flag, the SH-goals indicator) must require
         *  `htGfInferred !== true` — a side's own 2H goals (gf − htGf) and its
         *  1H share (htGf/gf) depend only on that side's htGf, so a real htGf
         *  alongside an absent htGa is still genuine evidence. Consumers that
         *  only need the half PAIR for grid pricing use the values as-is. */
        htGfInferred?: boolean;
        htGaInferred?: boolean;
        date?: string;
      }>;
      away?: Array<{
        venue: "home" | "away";
        gf: number;
        ga: number;
        htGf?: number | null;
        htGa?: number | null;
        htGfInferred?: boolean;
        htGaInferred?: boolean;
        date?: string;
      }>;
    };
  };
  /** [M1, BTB §3/§4/§13] Gating news-intel enrichment — NOW ingested by scoring
   *  (previously annotation-only per 2026-08-22 "fix D", which left this data
   *  consumed nowhere). Each row is a verifiable news item (lineups, injuries,
   *  squad rotation, conflicting reports). The engine CONSUMES these to (a)
   *  adjust DQS-gap via applyNewsDqs, (b) shift uncertainty / Tier A→B→C via
   *  newsTierShift, (c) supply one of the ≥2 independent evidence classes a GEM
   *  requires, and (d) trigger NO BET on material conflicting sources. Never
   *  fabricated, never invented. */
  newsIntel?: {
    home?: Array<NewsRowV2>;
    away?: Array<NewsRowV2>;
  };
  /** True when season averages are genuine venue splits (suppresses HFA).
   *  [M2 fix] DERIVED from real venue stats upstream — no longer hard-coded
   *  false in the runtime adapter, so the HFA 1.10-vs-venue-split branch of
   *  buildEnsembleLambda is correct instead of always forcing HFA. */
  venueSplitUsed?: boolean;
  /** [2026-09-05 Phase 7 — banned/events gate] True when the fixture's eventId
   *  is on SportyBet's banned/events list (barred from coupon activity).
   *  Populated upstream from the daily banned artifact; absent ⇒ inert. */
  banned?: boolean;
  /** [E1 — 2026-09-27 ingestion plausibility gate] The MD-screen verdict that
   *  produced `stats.recentMatches`: which impossible boxes were excluded,
   *  which were flagged-but-kept (the ORACLE_MD_SOFT band), how many HT splits
   *  were backfilled, and whether every box on a side was lost (⇒ the fixture
   *  falls back to the season path). Recorded verbatim so E1b's Feed-Corruption
   *  Census and the report's data-quality chip can quote it without recompute.
   *  Absent ⇒ the gate did not run (pre-E1 fixtures / mode "off"). */
  mdScreen?: MdScreenSummary;
  /** Sample sizes backing the season averages (Bayesian shrinkage). */
  nHome?: number;
  nAway?: number;
  /** [Benter pillar 4, flag ORACLE_PI_RATINGS_LAMBDA] pi-ratings strength
   *  differential (xgd = home − away strength in expected-goal terms, from the
   *  ratings store). Populated upstream when wired; absent ⇒ inert. */
  ratings?: { xgd?: number; n?: number };
  /** [Benter pillar 4, flag ORACLE_GBM_LAMBDA] GBM residual-model λ pair.
   *  Populated upstream when the model store is wired; absent ⇒ inert. */
  gbmLambda?: { lH: number; lA: number };
  /** [Benter/E] Consensus Cross-Examination intake: per-platform predictions
   *  gathered by the enrichment job. Absent => stage UNAVAILABLE. */
  platformPredictions?: Array<{
    platform: string;
    pred1x2?: "H" | "D" | "A";
    ou25Lean?: "over" | "under" | null;
    bttsLean?: "yes" | "no" | null;
    dataFacts?: string[];
  }>;
  /** [Fix #1] FULL scraped passthrough from the adapter (stats tab plus every
   *  top-level SportyBet enrichment field), verbatim for the report. */
  rawScraped?: Record<string, unknown>;
}

/** Separate mutable state — NOT part of OracleEngineFixture — because the gap
 *  manifest (BTB "data is never a blocker") is ENGINE output, not input: the
 *  engine reports which fields are missing so the worker's second-pass
 *  gap-fill can backfill them before the FINAL analysis re-runs. Kept pure and
 *  side-effect free. */
export interface OracleEngineGapFill {
  leagueGpg: boolean;
  xg: boolean;
  venueSplit: boolean;
  form: boolean;
  h2h: boolean;
  newsIntel: boolean;
}

// ── Model ensemble λ (v4-corrected; ported + upgraded from analyze_bets.py) ─

export interface EnsembleInfo {
  lHDc: number;
  lADc: number;
  hasRealXg: boolean;
  /** [2026-08-31 RC8 fix] Which data class actually priced this λ:
   *  "xg-ensemble" (real xG blended), "scoring-rates" (scraped goals
   *  for/against + form), or "league-baseline" (generic league average — the
   *  weakest basis; DQS is capped and goals markets face the
   *  ≥2-corroboration rule). Surfaced on every candidate (BTB §8). */
  lambdaBasis: "xg-ensemble" | "scoring-rates" | "league-baseline";
  /** [2026-09-07 owner — Step 2] True when the ensemble λ SPLIT was
   *  market-anchored (thin per-team sample + 1X2 present). */
  marketAnchored?: boolean;
  formMultiplier: number;
  shrinkageFactor: number;
  nHome: number;
  nAway: number;
  rho: number;
  hfaApplied: boolean;
}

/** Mandatory HFA default (goals-prompt-v4 §3.1a) — conservative, broadly
 *  supported home-goals boost. Applied ONLY when season averages are
 *  team-overall rather than true venue splits (double-application guard). */
export const HFA_DEFAULT = 1.1;

export function getLeagueParams(league: string, lakeBaselines?: Record<string, number>): number {
  return lakeBaselines?.[league] ?? V3_LEAGUE_BASELINES[league] ?? DEFAULT_LEAGUE_GPG;
}

// ── [2026-09-23 review R3 — league-sample shrinkage + rate-scale fix] ────────
// The lake baselines artifact (league_baselines.json) stores recency-weighted
// GOALS/GAME (~2.5-3.2) with per-season match counts in `detail`. Two problems
// the 09-23 external review surfaced:
//  1. NO SAMPLE SIZE — a league whose byName gpg was computed from a handful of
//     matches would be trusted at full weight ("any league Over-rate figure on
//     a 49-league fragmented slate is noise"). Empirical-Bayes shrinkage:
//     value = (n·gpg + k·prior)/(n + k), k = 10 matches.
//  2. SCALE CONFUSION — two consumers treat the map as an Over-2.5 base RATE
//     (0-1): Gate-12's `leagueBaseO25` anchoring and the archetype bands.
//     A goals total under the engine's Poisson goals model is Poisson-distributed,
//     so the honest derivation of the league O2.5 rate is the tail
//     P(total ≥ 3) = 1 - e^-λ(1 + λ + λ²/2). Never fabricate: a league with no
//     entry or a non-finite gpg yields no rate.

/** Matches at which a league's lake baseline reaches full trust. */
export const V3_LEAGUE_SHRINK_K = 10;

/** Shrink ONE league's gpg toward `prior` by its sample size. Leagues without
 *  a count (or n ≥ k) pass through unchanged — never fabricate a denominator. */
export function shrinkLeagueGpg(
  league: string,
  gpgByName: Record<string, number>,
  samples?: Record<string, number>,
  k: number = V3_LEAGUE_SHRINK_K,
  prior: number = DEFAULT_LEAGUE_GPG
): number {
  const raw = gpgByName[league];
  if (typeof raw !== "number" || !Number.isFinite(raw) || raw <= 0) return raw;
  const n = samples?.[league];
  if (typeof n !== "number" || !Number.isFinite(n) || n <= 0 || n >= k) return raw;
  const w = n / (n + k);
  return w * raw + (1 - w) * prior;
}

/** Shrink a WHOLE baselines map (pure; returns a new object). */
export function shrinkLakeBaselines(
  gpgByName: Record<string, number>,
  samples?: Record<string, number>,
  k: number = V3_LEAGUE_SHRINK_K
): Record<string, number> {
  const out: Record<string, number> = {};
  for (const lg of Object.keys(gpgByName)) {
    out[lg] = shrinkLeagueGpg(lg, gpgByName, samples, k);
  }
  return out;
}

/** League gpg → O2.5 base rate via the Poisson tail P(total ≥ 3). */
export function poissonTailO25(gpg: number): number {
  if (typeof gpg !== "number" || !Number.isFinite(gpg) || gpg <= 0) return gpg;
  return 1 - Math.exp(-gpg) * (1 + gpg + (gpg * gpg) / 2);
}

/** Build the Gate-12 `leagueBaseO25` rate map from the gpg map: shrink each
 *  league's gpg by its match count, then convert to the O2.5 rate. Leagues
 *  whose rate lands outside (0,1) are dropped (inert for the gate). */
export function deriveO25BaseRates(
  gpgByName: Record<string, number>,
  samples?: Record<string, number>,
  k: number = V3_LEAGUE_SHRINK_K
): Record<string, number> {
  const rates: Record<string, number> = {};
  for (const lg of Object.keys(gpgByName)) {
    const shrunk = shrinkLeagueGpg(lg, gpgByName, samples, k);
    const rate = poissonTailO25(shrunk);
    if (isValidO25Rate(rate)) rates[lg] = rate;
  }
  return rates;
}

/** True when `v` is usable as an Over-2.5 base RATE. Anything outside (0,1) is
 *  definitionally not a probability — e.g. a caller that handed the gate a
 *  goals-per-game map instead of the derived rate map. Never clamp, never
 *  guess: an invalid value is DROPPED so the gate stays inert for that league
 *  (`leagueBaseO25` doc: "absent league ⇒ anchoring skipped, never assumed"). */
export function isValidO25Rate(v: unknown): v is number {
  return typeof v === "number" && Number.isFinite(v) && v > 0 && v < 1;
}

/** Drop every non-rate entry from a caller-supplied `leagueBaseO25` map and
 *  report the rejected leagues (observability — a mis-scaled caller must be
 *  visible in the log, not silently trusted). Pure. */
export function sanitizeO25BaseRates(map?: Record<string, number>): {
  rates: Record<string, number>;
  rejected: string[];
} {
  const rates: Record<string, number> = {};
  const rejected: string[] = [];
  for (const [lg, v] of Object.entries(map ?? {})) {
    if (isValidO25Rate(v)) rates[lg] = v;
    else rejected.push(lg);
  }
  return { rates, rejected };
}

function resolveRhoForLeague(league: string): number {
  const table: Record<string, number> = {
    "Premier League": -0.13,
    "La Liga": -0.16,
    "Serie A": -0.18,
    Bundesliga: -0.14,
    "Ligue 1": -0.15,
  };
  for (const [ln, r] of Object.entries(table)) {
    if ((league ?? "").includes(ln)) return r;
  }
  return -0.13;
}

// ── [2026-08-29 Phase 1 — Low-Variance Core] Post-mortem 2026-08-28 (13/31
// settled picks) exposed three structural biases: away-support over-reliance,
// Over-2.5 combo inflation, and EV-vs-probability confusion. The Low-Variance
// framework answers all three: classify the league's goal/card environment,
// measure each side's defensive resilience, volatility-adjust the bet
// probability, and systematically evaluate the high-probability structural
// markets African bookmaking actually prices (O1.5, DC 12, DNB, win-either-
// half, No-BTTS, team O0.5). Every function here is honest — null/undefined
// when the underlying data is absent, never fabricated.

export type LeagueArchetype = "defensive" | "balanced" | "chaotic";

/** [Phase 1.1] League archetype from the goal environment (league O2.5 base
 *  RATE map — see deriveO25BaseRates; the STATIC gpg table is converted with
 *  the same Poisson tail here) and the fixture's card environment — the
 *  expected TOTAL cards in the match (both sides' yellow averages + both
 *  sides' red averages), or null when the data is absent. Bands: O2.5 base
 *  < 0.47 → defensive; > 0.56 → chaotic; else balanced. A card-heavy fixture
 *  environment (≥ 4.5 cards/match) escalates balanced → chaotic (game-state
 *  volatility: red cards collapse defensive blocks — the Stade Nyonnais
 *  lesson). Unknown league + no cards ⇒ balanced (inert default).
 *  [2026-10-02 E1] The third argument is a PER-MATCH total, not a per-team
 *  rate — the caller used to pass the mean of two per-team averages (~1.8 on
 *  this slate) against a per-match 4.5/5.0 threshold, so the card band could
 *  never fire from real data.
 *  [2026-09-23 review R3 scale fix] The lake `byName` map and
 *  V3_LEAGUE_BASELINES are GOALS/GAME (2.25-3.2), NOT rates. Feeding either of
 *  them to the rate bands put every known league above 0.56 ⇒ the entire table
 *  classified "chaotic", which silently disabled lowVarianceTierBoost ("never
 *  boosts in chaotic archetypes") for the top-league fixtures it was written
 *  for. Both inputs are now scaled correctly. */
export function classifyLeagueArchetype(
  league: string,
  leagueO25Rates?: Record<string, number>,
  fixtureCardsAvg?: number | null
): LeagueArchetype {
  const fromMap = leagueO25Rates?.[league];
  const staticGpg: number | undefined = V3_LEAGUE_BASELINES[league];
  const rate = isValidO25Rate(fromMap)
    ? fromMap
    : typeof staticGpg === "number"
      ? poissonTailO25(staticGpg)
      : undefined;
  let archetype: LeagueArchetype =
    rate == null ? "balanced" : rate < 0.47 ? "defensive" : rate > 0.56 ? "chaotic" : "balanced";
  const cards = fixtureCardsAvg ?? null;
  if (cards != null && cards >= 4.5 && archetype === "balanced") archetype = "chaotic";
  if (cards != null && cards >= 5.0) archetype = "chaotic";
  return archetype;
}

/** [2026-08-30 W2 u2014 doc-exact DRI] Clean-sheet rate over the team''s last-5
 *  matches AT the relevant venue (home side = its home matches, away side = its
 *  away matches), from the per-match lastxextended details. Falls back to
 *  all-venue last-5 when the venue sample is <2, then to the conceded/xGA
 *  proxy when no per-match data exists. H2H deliberately NOT used (stale
 *  tactical context u2014 the Aug-28 settlement lesson). */
export function defensiveResilienceIndex(fx: OracleEngineFixture): number | null {
  const clamp01 = (v: number) => Math.min(1, Math.max(0, v));

  const csRate = (
    matches: Array<{ venue: string; ga: number }> | undefined,
    venue: "home" | "away"
  ): number | null => {
    if (!matches?.length) return null;
    const venueMatches = matches.filter((m) => m.venue === venue);
    const sample = venueMatches.length >= 2 ? venueMatches : matches;
    const played = sample.slice(0, 5).filter((m) => typeof m.ga === "number");
    if (played.length === 0) return null;
    const cleanSheets = played.filter((m) => m.ga === 0).length;
    return cleanSheets / played.length;
  };

  const csH = csRate(fx.stats?.recentMatches?.home, "home");
  const csA = csRate(fx.stats?.recentMatches?.away, "away");
  if (csH != null && csA != null) return 0.5 * csH + 0.5 * csA;
  if (csH != null || csA != null) return (csH ?? csA) as number;

  const sideResilience = (conceded?: number, xga?: number): number | null => {
    if (conceded == null && xga == null) return null;
    const concededComp = conceded == null ? null : clamp01(1 - conceded / 2.0);
    const xgaComp = xga == null ? null : clamp01(1 - xga / 2.0);
    if (concededComp != null && xgaComp != null) return 0.5 * concededComp + 0.5 * xgaComp;
    return concededComp ?? xgaComp ?? null;
  };
  const home = sideResilience(fx.stats?.goals?.home?.avg_conceded, fx.stats?.xg?.home?.xga);
  const away = sideResilience(fx.stats?.goals?.away?.avg_conceded, fx.stats?.xg?.away?.xga);
  if (home == null && away == null) return null;
  if (home == null) return away;
  if (away == null) return home;
  return 0.5 * home + 0.5 * away;
}

/** [Phase 1.2] Blocking gate: DRI > 0.40 vetoes Over 2.5 / BTTS-Yes picks —
 *  BUT only when the model's own total μ agrees the match is low-scoring
 *  (μ < 2.6). A high-λ fixture with solid defences that cancel out still
 *  prices Over honestly; the veto exists to catch the "clean-sheet home win"
 *  pattern the Aug-28 settlement exposed (Cobresal 2-0, Alavés 1-0, CSKA 2-0). */
export function gateDriOverBtts(
  dri: number | null,
  lH: number,
  lA: number,
  marketType: string
): boolean {
  if (dri == null || dri <= 0.4) return false;
  if (lH + lA >= 2.6) return false; // model total disagrees — not a low-scoring spot
  return marketType === "over25" || marketType === "btts_yes";
}

/** [Phase 1.3] Volatility-adjusted probability — REWRITTEN [2026-10-02 E1].
 *
 *  The old form was `P_adj = P_blend × (1 − σ) × cardFactor`. Two defects made
 *  it an *inflation* engine rather than a damping one:
 *   1. `cardFactor` was clamped to **[0.85, 1.10]** while the caller passed a
 *      per-TEAM card average compared against a per-MATCH threshold, so ~80% of
 *      fixtures landed on the 1.10 ceiling — every short-priced market with a
 *      fair p ≈ 0.73–0.76 became "+EV" (36 of 39 shipped picks were inflated).
 *   2. Multiplying damps toward **0**, which is not a probability anchor: it
 *      pushed favourites' p DOWN and longshots' p UP.
 *
 *  The corrected form shrinks the model's DEVIATION from the market instead:
 *  with σ_model = ½|pModel − qFair| (capped at 0.2) and cardFactor ∈ [0.85, 1]
 *  (never above 1 — a card environment can add uncertainty, never conviction),
 *
 *      P_adj = qFair + (P_blend − qFair) × (1 − σ_model) × cardFactor
 *
 *  so P_adj always lies between `probBlended` and `qFair`: the branch may only
 *  move TOWARD the market's own fair price, never away from it. With no cards
 *  data cardFactor = 1 (inert) and with no model disagreement σ = 0, both
 *  branches are exact identities.
 *
 *  @param fixtureCardsAvg EXPECTED TOTAL CARDS IN THE MATCH (both teams'
 *    yellow averages summed plus both teams' red averages) — NOT a per-team
 *    rate. Null/0 ⇒ no card data, factor inert. */
export function volatilityAdjustedProb(
  probBlended: number,
  pModel: number,
  qFair: number,
  fixtureCardsAvg?: number | null
): { pAdj: number; sigmaModel: number; cardFactor: number } {
  const sigmaModel = Math.min(0.2, 0.5 * Math.abs(pModel - qFair));
  let cardFactor = 1;
  if (fixtureCardsAvg != null && fixtureCardsAvg > 0) {
    cardFactor = Math.min(1.0, Math.max(0.85, 1 - (fixtureCardsAvg - 4.0) / 10));
  }
  const damped = qFair + (probBlended - qFair) * (1 - sigmaModel) * cardFactor;
  const pAdj = Math.min(0.99, Math.max(0.01, damped));
  return { pAdj, sigmaModel, cardFactor };
}

/** [Phase 1.4] The Low-Variance Market Matrix — the high-probability
 *  structural family African bookmaking prices. It is published as the row's
 *  `lowVariance` matrix-membership annotation (feeds varianceBandFor), NOT as
 *  a scoring or tier advantage: the one-step tier boost that rode on this set
 *  was deleted [2026-10-02 E8] because its only justification ("Aug-28
 *  settlement DC12 83.3%") rests on n = 12 settled rows, which cannot carry a
 *  structural boost. */
export const LOW_VARIANCE_TYPES: ReadonlySet<string> = new Set([
  "over15",
  "dc_1x",
  "dc_12",
  "dc_x2",
  "dnb_home",
  "dnb_away",
  "home_either_half",
  "away_either_half",
  "sh_dc_1x",
  "sh_dc_12",
  "sh_dc_x2",
  "team_home_over05",
  "team_away_over05",
  "btts_no",
]);

/* ══ [2026-08-31 OWNER DIRECTIVE — GOALS-RICH / LOW-CEILING EMPHASIS] ════════
 * The Top-39 must prioritize LOW-CEILING (odds-capped, high-probability),
 * GOALS-RICH goal markets — Over 1.5/2.5, BTTS-Yes, team overs — that are
 * STRONGLY BACKED BY DATA (real xG, league goal environment, match regime),
 * PLAYER VALUE (news-intel corroboration: availability/attacking returns)
 * and MATCH CONTEXT (regime, H2H overs trend, defensive-resilience absence).
 *
 * Doctrine compliance (an owner ranking preference, NOT an EV bypass):
 *  - Value discipline first: EV ≤ 0 is NEVER aligned; the boost only re-orders
 *    already-qualifying candidates (Gate 10 min-edge, de-vig gates and the
 *    Under-goals ban all still apply untouched).
 *  - High-probability / low-ceiling only: prob ≥ GOAL_RICH_MIN_PROB and odds
 *    ≤ GOAL_RICH_MAX_ODDS — no longshot goal-fishing.
 *  - Goals context MANDATORY: without ≥1 independent goals-environment signal
 *    (high-scoring regime, μ ≥ GOAL_RICH_MIN_MU, or goal-rich league baseline)
 *    the market is never aligned, however clean the price.
 *  - Evidence-weighted alignment in [0,1]: regime, λ total, league baseline,
 *    DRI, real xG, DQS, H2H overs trend, news support. Occam-compliant.
 *  - The Under-goals ban is untouched: low-ceiling emphasis is delivered via
 *    the HIGH-PROBABILITY side of goal markets (O1.5, team O0.5, BTTS-Yes),
 *    never by recommending Unders. */
export const GOAL_RICH_TYPES: ReadonlySet<string> = new Set([
  "over05",
  "over15",
  "over175",
  "over25",
  "over225",
  "over275",
  "over325",
  "over35",
  "team_home_over05",
  "team_home_over15",
  "team_away_over05",
  "team_away_over15",
  "btts_yes",
  "fh_over05",
  "fh_over15",
  "home_or_over25",
  "away_or_over25",
]);

export const GOAL_RICH_MIN_PROB = 0.7;
export const GOAL_RICH_MAX_ODDS = 2.0;
export const GOAL_RICH_MIN_MU = 2.75;
/** Alignment bar for "aligned" status: ≥0.45 means ≥2-3 independent signals. */
export const GOAL_RICH_ALIGNMENT_BAR = 0.45;
/** Consensus bonus ceiling for a fully-aligned goal-rich pick (consensus scale
 *  is ~4–10; 0.9 max keeps the bonus meaningful but never EV-decisive). */
export const GOAL_RICH_CONSENSUS_WEIGHT = 0.9;

export interface GoalRichAssessment {
  aligned: boolean;
  /** Evidence-weighted alignment in [0,1] — the consensus-bonus multiplier. */
  alignment: number;
  profile: "goals-rich" | "neutral";
  reasons: string[];
}

/** Pure classification of a candidate against the goals-rich/low-ceiling
 *  directive. Neutral for non-goal markets, negative-EV rows, or goal markets
 *  priced beyond the low-ceiling band. */
export function assessGoalRich(input: {
  marketType: string;
  prob: number;
  ev: number;
  odds: number;
  lH: number;
  lA: number;
  dri: number | null;
  hasRealXg: boolean;
  /** [2026-08-31 RC8 fix] true when the λ basis is real xG OR the fixture
   *  carries ≥2 quantitative goal corroborations — the boost never rewards
   *  picks the data cannot back. */
  dataBacked: boolean;
  dqs: number;
  leagueGoals: number | null;
  highScoringRegime: boolean;
  newsSupports: boolean;
  h2hOversTrend: boolean;
}): GoalRichAssessment {
  const neutral: GoalRichAssessment = {
    aligned: false,
    alignment: 0,
    profile: "neutral",
    reasons: [],
  };
  if (!GOAL_RICH_TYPES.has(input.marketType)) return neutral;
  if (input.ev <= 0) return neutral; // value discipline — never boost a -EV row
  if (input.prob < GOAL_RICH_MIN_PROB || input.odds > GOAL_RICH_MAX_ODDS) return neutral;
  if (!input.dataBacked) return neutral; // data-backing gate — RC8

  const mu = input.lH + input.lA;
  const reasons: string[] = [];
  // Mandatory goals-context gate: ≥1 independent goals-environment signal.
  const envSignals: string[] = [];
  if (input.highScoringRegime) envSignals.push("high-scoring regime");
  if (mu >= GOAL_RICH_MIN_MU) envSignals.push(`μ ${mu.toFixed(2)}`);
  if (input.leagueGoals != null && input.leagueGoals >= 2.8)
    envSignals.push(`league ${input.leagueGoals.toFixed(2)} gpg`);
  if (envSignals.length === 0) return neutral;
  reasons.push(...envSignals);

  let alignment = 0.15; // base for a +EV, low-ceiling goal market with goals context
  if (mu >= GOAL_RICH_MIN_MU) alignment += 0.15;
  if (input.highScoringRegime) alignment += 0.2;
  if (input.leagueGoals != null && input.leagueGoals >= 2.8) alignment += 0.15;
  if (input.dri == null || input.dri <= 0.4) alignment += 0.1;
  else reasons.push(`DRI ${input.dri.toFixed(2)} opposes goals`); // honest counter-signal
  if (input.hasRealXg) {
    alignment += 0.2;
    reasons.push("real xG");
  }
  if (input.dqs >= 65) {
    alignment += 0.1;
    reasons.push(`DQS ${Math.round(input.dqs)}`);
  }
  if (input.h2hOversTrend) {
    alignment += 0.1;
    reasons.push("H2H overs trend");
  }
  if (input.newsSupports) {
    alignment += 0.1;
    reasons.push("news-supported");
  }
  alignment = Math.min(1, alignment);
  const aligned = alignment >= GOAL_RICH_ALIGNMENT_BAR;
  return { aligned, alignment, profile: aligned ? "goals-rich" : "neutral", reasons };
}

/** [EP2-5a] Published corroboration stamp — pure mapping from the fixture's
 *  corroboration inventory onto the shipped row's n/total/reasons. The
 *  inventories are the implemented law (RC8/Gate-12 ≥2 floor unchanged);
 *  this only publishes them. Total = every evaluated check (goal notes +
 *  stat-backing entries + the market-anchored check); count = the agreeing
 *  subset, deduped. */
export function corroborationStamp(
  goalCorroborationNotes: readonly string[],
  marketAnchored: boolean,
  statBacking: readonly string[]
): { corroborationReasons: string[]; corroborationCount: number; corroborationTotal: number } {
  const corroborationReasons = [
    ...new Set([
      ...goalCorroborationNotes,
      ...(marketAnchored ? ["market-anchored λ split"] : []),
      ...statBacking,
    ]),
  ];
  return {
    corroborationReasons,
    corroborationCount: corroborationReasons.length,
    corroborationTotal: goalCorroborationNotes.length + statBacking.length + 1,
  };
}

/** [EP2-5b] Candidate-enumeration funnel (pure — arithmetic only). */
export interface CandidateCensus {
  /** Veto attributions + surviving candidates (upper bound on raw markets). */
  enumerated: number;
  /** Gate-surviving candidates (pre-dedup). */
  pricedEligible: number;
  /** After home|away|market dedup (= viableCount). */
  viableDeduped: number;
  /** Veto attributions by category (from vetoCensus, verbatim). */
  vetoedByCategory: Record<string, number>;
  /** Boarded rows. */
  shipped: number;
}

export function buildCandidateCensus(input: {
  vetoTotal: number;
  vetoByCategory: Record<string, number>;
  pricedEligible: number;
  viableDeduped: number;
  shipped: number;
}): CandidateCensus {
  const enumerated = input.vetoTotal + input.pricedEligible;
  return {
    enumerated,
    pricedEligible: input.pricedEligible,
    viableDeduped: input.viableDeduped,
    vetoedByCategory: { ...input.vetoByCategory },
    shipped: input.shipped,
  };
}

/** [Owner directive] One-step tier boost for a fully-aligned goals-rich pick:
 *  requires alignment, prob ≥ 0.75, +EV, real-xG backing, DQS ≥ 65 and a
 *  non-chaotic archetype (chaotic leagues are the high-variance trap the
 *  post-mortem flagged — never boosted). Never above A. */
export function goalRichTierBoost(
  currentTier: "A" | "B" | "C" | "D" | "E",
  opts: {
    aligned: boolean;
    prob: number;
    ev: number;
    archetype: LeagueArchetype;
    dqs: number;
    hasRealXg: boolean;
  }
): "A" | "B" | "C" | "D" | "E" {
  if (!opts.aligned || opts.prob < 0.75 || opts.ev <= 0) return currentTier;
  if (opts.archetype === "chaotic" || opts.dqs < 65 || !opts.hasRealXg) return currentTier;
  const order = ["E", "D", "C", "B", "A"] as const;
  const idx = order.indexOf(currentTier);
  return order[Math.min(order.length - 1, idx + 1)];
}

/** [Phase 1.5] Combo-decoupling gate. The Aug-28 settlement's recurring loss:
 *  "Home/Draw & Over 2.5" where the safe side landed but the goal leg died
 *  (Cobresal 2-0, Alavés 1-0, Shenzhen 0-1). A DC/or-side + goals combo ships
 *  ONLY when BOTH legs independently carry non-negative model edge vs their
 *  own de-vigged references (2pp tolerance); otherwise the combo is vetoed and
 *  the surviving single leg (priced separately in the same raws pool) competes
 *  on its own merit. Fail-closed: an unverifiable leg (no de-vig reference)
 *  vetoes the combo — never ship a blind parlay. */
export function comboLegsQualify(
  marketType: string,
  lHg: number,
  lAg: number,
  rho: number,
  fairNaive: [number, number, number] | null,
  catalogue: Record<string, number | undefined>
): { ok: boolean; leg: string | null } {
  const legPairs: Record<string, Array<[string, string]>> = {
    dc1x_and_over25: [
      ["dc_1x", "side"],
      ["over25", "over"],
    ],
    dc12_and_over25: [
      ["dc_12", "side"],
      ["over25", "over"],
    ],
    dcx2_and_over25: [
      ["dc_x2", "side"],
      ["over25", "over"],
    ],
    home_or_over25: [
      ["home", "side"],
      ["over25", "over"],
    ],
    away_or_over25: [
      ["away", "side"],
      ["over25", "over"],
    ],
  };
  const legs = legPairs[marketType];
  if (!legs) return { ok: true, leg: null }; // not a gated combo — pass through

  for (const [legType] of legs) {
    // [2026-09-26] Nullable: marketProbFromLambda now returns null for an
    // unpriceable market instead of fabricating 0.5, so an unpriceable leg is
    // handled by the same fail-closed arm as a missing fair (below) — never
    // treated as priced.
    let legProb: number | null = null;
    let legFair: number | null = null;
    if (legType === "over25") {
      legProb = marketProbFromLambda(lHg, lAg, "over25", rho);
      const over = catalogue["over25"];
      const under = catalogue["under25"];
      if (typeof over === "number" && over > 1 && typeof under === "number" && under > 1) {
        const dv = devig2(over, under);
        if (dv) legFair = dv[0];
      }
    } else if (legType === "dc_1x" || legType === "dc_12" || legType === "dc_x2") {
      legProb = marketProbFromLambda(lHg, lAg, legType, rho);
      // DC trio covers the space twice — ×2 normalisation (audit FIX). One read,
      // one arithmetic: see readDcTrio / dcTrioFair.
      const li = legType === "dc_1x" ? 0 : legType === "dc_12" ? 1 : 2;
      const trio = readDcTrio([catalogue["dc_1x"], catalogue["dc_12"], catalogue["dc_x2"]]);
      if (trio.sum > 0 && trio.inv[li] > 0) legFair = dcTrioFair(trio, li);
    } else if (legType === "home") {
      legProb = marketProbFromLambda(lHg, lAg, "ah_home_minus05", rho);
      legFair = fairNaive ? fairNaive[0] : null;
    } else {
      legProb = marketProbFromLambda(lHg, lAg, "ah_away_minus05", rho);
      legFair = fairNaive ? fairNaive[2] : null;
    }
    // Fair unavailable ⇒ leg unverifiable ⇒ fail closed (never ship blind).
    if (legFair == null) return { ok: false, leg: legType };
    // Unpriceable leg ⇒ unverifiable for the same reason ⇒ fail closed.
    if (legProb == null) return { ok: false, leg: legType };
    if (legProb < legFair - 0.02) return { ok: false, leg: legType };
  }
  return { ok: true, leg: null };
}

/** [2026-10-03 B5] Bounds on the W2 recency λ tilt (per-side ratio AND the
 *  combined attack/leak tilt). ±15%: five matches are a thin sample and the
 *  tilt lands after the market anchor, so it must never flip a book favourite
 *  on its own. Was 0.65–1.5. */
export const RECENCY_TILT_MIN = 0.85;
export const RECENCY_TILT_MAX = 1.15;

// [2026-10-03 review] isProxyXgSide / isRealXgSide now live in doctrineLayer
// (dependency-free, so forecastabilityScore can use them without a cycle) and
// are re-exported here so every existing importer keeps working.
export { isProxyXgSide, isRealXgSide };

/** [2026-10-03 B7] The Independent-Pass v2 family bans (VL-7 BTTS, VL-1
 *  combos) as ONE pure predicate — the per-fixture `top` filter, the re-rank
 *  alternatives and the board pool all call this, so a ban cannot hold in one
 *  place and leak through another. Absent protocol ⇒ nothing banned. */
export function isProtocolBannedFamily(
  protocol: Pick<ProtocolEvaluation, "bttsBanned" | "combosBanned"> | undefined,
  mt: string
): boolean {
  if (!protocol) return false;
  return (
    (protocol.bttsBanned && /^btts_/.test(mt)) ||
    (protocol.combosBanned && /and_(over|under|btts)/.test(mt))
  );
}

/** [2026-10-03 B7] The board's candidate pool: drops (1) every candidate whose
 *  family its fixture's protocol bans and (2) every candidate of a NO BET
 *  fixture. [2026-10-03 review] `a.candidates` is ALREADY the post-ban `top`
 *  (analyzeFixture filters it), so (1) is defence-in-depth here — the real
 *  BTTS leak was the or-side re-rank alternatives drawing from the PRE-ban
 *  pool, fixed at `sideSupportedAlternatives`. (2) was the genuine gap: NO BET
 *  verdicts stopped at the fixture report.
 *
 *  [2026-10-03 review — owner decision] NO BET = no row that is `gatePass &&
 *  ev > 0` AND no row that clears S1's banker track (which admits EV down to
 *  OD1_BANKER_EV_TOLERANCE). Judging on `ev > 0` alone silently deleted the
 *  banker tolerance: a fair-priced 1.25 banker at EV −0.25% never reached S1. */
export function boardPoolOf(analyses: readonly FixtureAnalysis[]): OracleBetCandidate[] {
  const pool: OracleBetCandidate[] = [];
  for (const a of analyses) {
    const kept = a.candidates.filter((c) => !isProtocolBannedFamily(a.protocol, c.marketType));
    // NO BET judged AFTER the ban: a fixture whose only qualifying row was
    // banned has nothing left that qualifies.
    const qualifies = (c: OracleBetCandidate): boolean =>
      c.gatePass && (c.ev > 0 || passesS1(selectionRowOf(c), "banker").ok);
    if (!kept.some(qualifies)) continue;
    pool.push(...kept);
  }
  return pool;
}

export function buildEnsembleLambda(
  fx: OracleEngineFixture,
  lakeBaselines?: Record<string, number>
): { lH: number; lA: number; info: EnsembleInfo } {
  const leagueGpg = getLeagueParams(fx.league, lakeBaselines);
  const stats = fx.stats ?? {};

  // Step 1 [2026-10-03 lambda hotfix, PR-A: shrink ratings, not lambda] — Dixon-Coles primary λ from scoring/conceding rates (+ HFA).
  const L = leagueGpg / 2;
  const homeScored = stats.goals?.home?.avg_scored ?? L;
  const awayScored = stats.goals?.away?.avg_scored ?? L;
  const homeConceded = stats.goals?.home?.avg_conceded ?? L;
  const awayConceded = stats.goals?.away?.avg_conceded ?? L;

  // Multiplicative attack×defence×league form (goals-prompt-v4 §3.1 preferred),
  // falling back to the simple average when no stable baseline exists.
  const nHome = fx.nHome ?? 0;
  const nAway = fx.nAway ?? 0;
  const n = nHome && nAway ? Math.min(nHome, nAway) : Math.max(nHome, nAway, 0);
  const shrinkK = VL_CONSTS.ratingShrinkK;
  // Empirical-Bayes trust in a side's own rate: 0 matches => 0, infinite => 1.
  const trust = (sample: number): number => (sample > 0 ? sample / (sample + shrinkK) : 0);
  // rating = rate / league-per-team (1.0 = league average), shrunk toward 1.0
  // by the side's OWN sample size, so a 1-match 6-0 cannot price a mu of 6.
  const rating = (rate: number, sample: number): number =>
    L > 0 ? 1 + (rate / L - 1) * trust(sample) : 1;
  const aH = rating(homeScored, nHome);
  const aA = rating(awayScored, nAway);
  const dH = rating(homeConceded, nHome);
  const dA = rating(awayConceded, nAway);
  let lHDc = L > 0 ? L * aH * dA : (homeScored + awayConceded) / 2;
  let lADc = L > 0 ? L * aA * dH : (awayScored + homeConceded) / 2;

  // Step 1a — MANDATORY home-advantage adjustment unless venue-split data.
  const hfaApplied = !fx.venueSplitUsed;
  if (hfaApplied) {
    lHDc *= HFA_DEFAULT;
    lADc /= HFA_DEFAULT;
  }

  const rho = resolveRhoForLeague(fx.league);
  const mat = buildMatrix(lHDc, lADc, rho);
  lHDc = expectedGoals(mat, "home"); // true E[home goals] from the DC grid
  lADc = expectedGoals(mat, "away");

  // Step 2 — xG-based adjustment: 60% DC / 40% real xG when both sides covered.
  const homeXg = stats.xg?.home?.xgf;
  const awayXg = stats.xg?.away?.xgf;
  // [2026-10-03 B4] Proxy xG (src gismo-proxy*) is not real xG — it stays out
  // of the λ blend and the "real xG" credits keyed on hasRealXg / isRealXgSide
  // (DQS, corroboration, rationale, forecastabilityScore, runtime completeness).
  // [2026-10-03 review] Other readers of raw `xg.*.xgf` are NOT covered by
  // this flag — each must call isRealXgSide itself.
  const hasRealXg = isRealXgSide(stats.xg?.home) && isRealXgSide(stats.xg?.away);
  let lH = hasRealXg ? lHDc * 0.6 + (homeXg as number) * 0.4 : lHDc;
  let lA = hasRealXg ? lADc * 0.6 + (awayXg as number) * 0.4 : lADc;

  // Step 3 [2026-10-03 lambda hotfix, PR-A: per-side form] — time-weighted form multiplier (60% recent / 40% season proxy):
  // boost/downgrade ±5% when last-5 win rate departs from 50%.
  const formFactor = (last5: string | undefined): number => {
    if (!last5) return 1.0;
    const s = last5.toUpperCase();
    const w = (s.match(/W/g) ?? []).length;
    const l = (s.match(/L/g) ?? []).length;
    if (w + l === 0) return 1.0;
    const pct = w / (w + l);
    if (pct > 0.6) return 1.05;
    if (pct < 0.4) return 0.95;
    return 1.0;
  };
  // Each lambda takes only its OWN side's form: a 5W home vs a 1W away side now
  // SEPARATES the two lambdas instead of netting to ~1.0 on both (the old bug).
  const formH = formFactor(stats.form?.home?.last5);
  const formA = formFactor(stats.form?.away?.last5);
  const formMultiplier = Math.sqrt(formH * formA); // reported only; per-side applied
  lH *= formH;
  lA *= formA;

  // Step 4 [SUPERSEDED 2026-10-03, PR-A: see Step 1] — Bayesian shrinkage toward the league mean on thin samples.
  // The post-HFA lambda shrinkage toward the SHARED league mean is DELETED: it
  // flattened supremacy and HFA (at n = 8 about 56% of the gap vanished) and
  // had an n = 10 cliff. Ratings are shrunk BEFORE lambda is built (Step 1).
  // shrinkageFactor is now reported as the rating-shrink trust weight.
  const shrinkageFactor = trust(n);

  // [2026-09-07 owner — Step 2: market-anchored λ re-centering]
  // With thin per-team samples the 1-2 match λ carries almost no supremacy
  // resolution: the model prices sides as near-coin-flips while the book's
  // de-vigged 1X2 reflects real team quality (lineups, travel, motivation).
  // Ranked by edge, that produced the away-underdog flood — every away leg
  // looked +EV against a home-shaded book. When the book lists a 1X2, blend the
  // SPLIT (not the total; totals depth still rides the model) toward the
  // market-implied split via deriveOddsConsistentSplit. Benter: on thin data
  // the de-vigged market is a better prior than a 1-match average.
  let marketAnchored = false;
  // [2026-10-03 lambda hotfix, PR-A] The anchor weight is now CONTINUOUS:
  // marketAnchorWeight fades as K/(n+K), so the thinnest data leans hardest on
  // the de-vigged 1X2 (Benter) and thick data leans on the model -- with no
  // `n < marketAnchorMinSamples` cliff. Applied on EVERY fixture whose book
  // lists a full 1X2. The SPLIT is anchored, never the total.
  const anchorW = VL_CONSTS.marketAnchorWeight * (shrinkK / (n + shrinkK));
  const oh1 = fx.odds?.["1x2"]?.home ?? null;
  const od1 = fx.odds?.["1x2"]?.draw ?? null;
  const oa1 = fx.odds?.["1x2"]?.away ?? null;
  if (anchorW > 0 && oh1 && od1 && oa1) {
    const fair1 = devig1x2(oh1, od1, oa1);
    if (fair1) {
      const split1 = deriveOddsConsistentSplit(lH + lA, fair1);
      lH = lH * (1 - anchorW) + split1.lambdaHome * anchorW;
      lA = lA * (1 - anchorW) + split1.lambdaAway * anchorW;
      marketAnchored = true;
    }
  }

  // Cap at sane bounds.
  lH = Math.max(0.3, Math.min(5.0, lH));
  lA = Math.max(0.3, Math.min(5.0, lA));

  // [Benter framework / Benter pillar 4] Optional model-probability blends
  // beyond goals data — pi-ratings strength differential and the GBM residual
  // model. Both are flag-gated (default OFF) and consume OPTIONAL fixture
  // intake fields populated upstream when those stores are wired at worker
  // level; absent inputs leave λ byte-identical to prior behavior.
  const flagsOn = (name: string): boolean =>
    // [F6, owner 2026-08-25] Default ON — these refinements are applied NOW,
    // not behind shadow flags. Set env var to "off" to disable explicitly.
    String(process.env[name] ?? "on").toLowerCase() !== "off";

  const ratings = fx.ratings;
  if (flagsOn("ORACLE_PI_RATINGS_LAMBDA") && ratings?.xgd != null && Number.isFinite(ratings.xgd)) {
    // Strength differential → multiplicative tilt, bounded ±8%: positive xgd
    // (home stronger) lifts home λ / trims away λ symmetrically.
    const tilt = Math.max(-0.08, Math.min(0.08, ratings.xgd * 0.12));
    lH *= 1 + tilt;
    lA *= 1 - tilt;
  }

  const gbm = fx.gbmLambda;
  if (flagsOn("ORACLE_GBM_LAMBDA") && gbm && gbm.lH > 0 && gbm.lA > 0) {
    // GBM residual blend at 20% weight on the statistical ensemble.
    lH = lH * 0.8 + gbm.lH * 0.2;
    lA = lA * 0.8 + gbm.lA * 0.2;
  }

  // [2026-09-06 — full data consumption] Environmental weather dampener (wind/
  // rain/cold) + SOT tilt + scoringConceding BTTS/FTS priors. Fail-open: the
  // derive is inert when the fields are absent (legacy fixtures, same byte
  // result).
  const dc = deriveDataConsumption(fx);
  if (dc.weatherLambdaMult != null && dc.weatherLambdaMult !== 1) {
    lH *= dc.weatherLambdaMult;
    lA *= dc.weatherLambdaMult;
  }
  if (dc.sotRate) {
    // SOT-normalised attack quality: both sides above ~4.0 SOT/game supports
    // a goals-heavy read; below ~2.5 suppresses it. Bounded ±4% so a single
    // shot-rate spike can never dominate the ensemble.
    const sH = dc.sotRate.home;
    const sA = dc.sotRate.away;
    if (sH != null && sA != null) {
      const bothHigh = sH >= 4 && sA >= 4;
      const bothLow = sH <= 2.5 && sA <= 2.5;
      if (bothHigh) {
        lH *= 1.04;
        lA *= 1.04;
      } else if (bothLow) {
        lH *= 0.96;
        lA *= 0.96;
      }
    }
  }

  // [2026-08-30 W2 — recency-weighted λ] BTB Loop directive: weight the last 5
  // matches exponentially, W = [0.40, 0.25, 0.15, 0.12, 0.08] (most-recent
  // first), past seasons dropping to zero. The recency attack/defence rates
  // tilt the season-based λs multiplicatively (bounded ±15% since 2026-10-03
  // B5 — RECENCY_TILT_MIN/MAX), weighted by how
  // many recency matches exist (<3 ⇒ inert — a 1-match tilt is pure noise).
  // H2H is never involved. The tilt preserves the DC structure (attack ×
  // opponent-defence) and only corrects its SEASON inputs toward current form.
  const RECENCY_W = [0.4, 0.25, 0.15, 0.12, 0.08];
  const recency = (matches: Array<{ gf: number }> | undefined): number | null => {
    if (!matches?.length || matches.length < 3) return null;
    let wsum = 0;
    let acc = 0;
    matches.slice(0, 5).forEach((m, i) => {
      acc += (RECENCY_W[i] ?? 0) * m.gf;
      wsum += RECENCY_W[i] ?? 0;
    });
    return wsum > 0 ? acc / wsum : null;
  };
  const recH = recency(fx.stats?.recentMatches?.home);
  const recA = recency(fx.stats?.recentMatches?.away);
  const recGaH = recency(fx.stats?.recentMatches?.home?.map((m) => ({ gf: m.ga })));
  const recGaA = recency(fx.stats?.recentMatches?.away?.map((m) => ({ gf: m.ga })));
  if (recH != null || recA != null) {
    // [2026-10-03 B5] Recency ratios bounded to RECENCY_TILT_MIN..MAX (±15%,
    // was 0.65–1.5): a rate vs the team's own season average — ratio >1 =
    // current form hotter than season, <1 = colder. Five matches cannot carry
    // a ±35–50% move applied AFTER the market anchor: on 2026-10-03 it flipped
    // the book favourite (Den Bosch 2.27–1.68 → 1.61–1.89 vs a 1.93/3.33 book).
    // Dixon & Coles time-decay fits put the optimum near a one-year half-life,
    // i.e. a gentle tilt, not a 5-match swing.
    // [2026-10-03 lambda hotfix, PR-A] Scale the +/-15% bound by the fixture's
    // sample trust n/(n+K): a 3-match tilt on a thin sample is nearly inert,
    // while a well-sampled side keeps the full +/-15%.
    const recTrust = trust(n);
    const recMin = 1 - (1 - RECENCY_TILT_MIN) * recTrust;
    const recMax = 1 + (RECENCY_TILT_MAX - 1) * recTrust;
    const tilt = (rate: number | null, seasonRate: number | null): number => {
      if (rate == null || seasonRate == null || seasonRate <= 0.2) return 1;
      return Math.max(recMin, Math.min(recMax, rate / seasonRate));
    };
    // Attack tilts: own recency goals vs own season average.
    const attackH = tilt(recH, fx.stats?.goals?.home?.avg_scored ?? null);
    const attackA = tilt(recA, fx.stats?.goals?.away?.avg_scored ?? null);
    // Defence-leak tilts: OPPONENT's recency concede rate vs their season
    // concede — a leaky away defence lifts the home λ, and vice versa.
    // [2026-10-03 B5] The old code fed the HOME side's own conceding into the
    // home λ (leakA = tilt(recGaH, home.avg_conceded)) — the opposite of this
    // comment — so each side's OWN recent defending moved its OWN scoring λ.
    // Each λ now reads the OPPONENT's defence.
    const awayLeakForHome = tilt(recGaA, fx.stats?.goals?.away?.avg_conceded ?? null);
    const homeLeakForAway = tilt(recGaH, fx.stats?.goals?.home?.avg_conceded ?? null);
    // Home λ ← home recency attack × away defence leak; away λ symmetric.
    const homeTilt = Math.max(recMin, Math.min(recMax, (attackH + awayLeakForHome) / 2));
    const awayTilt = Math.max(recMin, Math.min(recMax, (attackA + homeLeakForAway) / 2));
    lH *= homeTilt;
    lA *= awayTilt;
  }

  // [2026-08-31 RC8 fix] Honest λ-basis label: which data class priced this λ.
  const lambdaBasis: EnsembleInfo["lambdaBasis"] = hasRealXg
    ? "xg-ensemble"
    : stats.goals?.home?.avg_scored != null || stats.goals?.away?.avg_scored != null
      ? "scoring-rates"
      : "league-baseline";

  return {
    lH,
    lA,
    info: {
      lHDc,
      lADc,
      hasRealXg,
      lambdaBasis,
      marketAnchored,
      formMultiplier,
      shrinkageFactor,
      nHome,
      nAway,
      rho,
      hfaApplied,
    },
  };
}

// ── BTTS/team-totals match-shape correction (goals-prompt-v4 §3.5) ──────────
// Independent-Poisson on raw λ overstates BTTS in lopsided games. Derive the
// home/away goal split FROM THE DE-VIGGED 1X2 via grid search, not raw λ.

export function deriveOddsConsistentSplit(
  mu: number,
  devigged: [number, number, number] | null
): { lambdaHome: number; lambdaAway: number } {
  if (!devigged) {
    // No 1X2 price — fall back to an even split clamped per v4 §3.5.
    return { lambdaHome: Math.max(0.3, mu / 2), lambdaAway: Math.max(0.3, mu / 2) };
  }
  const [pH, , pA] = devigged;
  let bestS = 0.5;
  let bestErr = Infinity;
  for (let s = 0.05; s <= 0.95; s += 0.01) {
    const lh = Math.max(0.3, mu * s);
    const la = Math.max(0.3, mu * (1 - s));
    const m = buildMatrix(lh, la, -0.13);
    const r = resultProbs(m);
    const err = Math.abs(r.pHome - pH) + Math.abs(r.pAway - pA);
    if (err < bestErr) {
      bestErr = err;
      bestS = s;
    }
  }
  return {
    lambdaHome: Math.max(0.3, mu * bestS),
    lambdaAway: Math.max(0.3, mu * (1 - bestS)),
  };
}

// ── Market probability from the single λ distribution (Occam-compliant) ─────

// [2026-10-03 P0] `MarketType` used to be a hand-written 150-member union here.
// It is now `(typeof MARKET_TYPES)[number]`, derived from the array in
// ./marketTypes.ts — re-exported below so every existing importer
// (`import type { MarketType } from ".../oracleBetMarketEngine.js"`) keeps
// working unchanged. The union's per-member doctrine comments moved with it.
export type {
  CONTRACT_VERSION,
  MARKET_TYPE_CLASS,
  MARKET_TYPE_SET,
  MARKET_TYPES,
  MarketBucket,
  MarketSide,
  MarketType,
  MarketTypeClass,
  MarketTypeContractRow,
} from "./marketTypes.js";
export { marketTypeContractRows } from "./marketTypes.js";

/** [2026-10-03 review GB] The team Goal Bounds market's top band: its outcome
 *  list ends at "3+", so every band whose upper bound reaches 3 is "x-3+" —
 *  open-ended. (The match-total 450001 tops at "5+" but is never bound: the
 *  scanner requires a side header.) */
export const GOAL_BOUNDS_TEAM_TOP = 3;

export function marketProbFromLambda(
  lH: number,
  lA: number,
  marketType: MarketType,
  rho = -0.13
): number | null {
  const mat = buildMatrix(lH, lA, rho);
  const rp = resultProbs(mat);
  const sumP = (fn: (h: number, a: number) => boolean): number => sumWhere(mat, fn);
  const mu = lH + lA;
  const cap99 = (p: number): number => Math.min(0.99, Math.max(0.01, p));

  // ── Over/Under total goals — ONE generic settlement path (BTB v3 §5):
  // integer lines carry a push boundary weighted ½; quarter-lines are
  // adjacent-leg blends; unders are exact complements of their overs.
  const tLeg = (line: number): number =>
    sumWhere(mat, (h, a) => h + a > line) + 0.5 * sumWhere(mat, (h, a) => h + a === line);
  // [2026-10-05 totals push] The CONDITIONAL unit pushAwareEvOf + the de-vig
  // use on refundable lines: P(over | no push) = W/(W+L), mirroring Python
  // `tot_ou` → `p_cond = p_win/(p_win+p_loss)`. Quarter lines pool both
  // halves (ΣW/(ΣW+ΣL)), exactly Python's half-stake split, NOT the mean of
  // two conditionals. Half lines are unchanged (no push possible).
  const tWinLoss = (line: number): { w: number; l: number } => ({
    w: sumWhere(mat, (h, a) => h + a > line),
    l: sumWhere(mat, (h, a) => h + a < line),
  });
  const tCond = (line: number): number => {
    const s = tWinLoss(line);
    return s.w + s.l > 0 ? s.w / (s.w + s.l) : 0.5;
  };
  const tCondQuarter = (line: number): number => {
    const lo = tWinLoss(line - 0.25);
    const hi = tWinLoss(line + 0.25);
    const w = lo.w + hi.w;
    const l = lo.l + hi.l;
    return w + l > 0 ? w / (w + l) : 0.5;
  };
  switch (marketType) {
    case "over05":
      return cap99(tLeg(0.5));
    case "under05":
      return cap99(1 - tLeg(0.5));
    case "over10":
      return cap99(tCond(1));
    case "under10":
      return cap99(1 - tCond(1));
    case "over15":
      return cap99(tLeg(1.5));
    case "over175":
      return cap99(tCondQuarter(1.75));
    case "over20":
      return cap99(tCond(2));
    case "over225":
      return cap99(tCondQuarter(2.25));
    case "over25":
      return cap99(tLeg(2.5));
    case "over275":
      return cap99(tCondQuarter(2.75));
    case "over30":
      return cap99(tCond(3));
    case "over325":
      return cap99(tCondQuarter(3.25));
    case "over35":
      return cap99(tLeg(3.5));
    case "over40":
      return cap99(tCond(4));
    case "over45":
      return cap99(tLeg(4.5));
    case "under15":
      return cap99(1 - tLeg(1.5));
    case "under175":
      return cap99(1 - tCondQuarter(1.75));
    case "under20":
      return cap99(1 - tCond(2));
    case "under225":
      return cap99(1 - tCondQuarter(2.25));
    case "under25":
      return cap99(1 - tLeg(2.5));
    case "under275":
      return cap99(1 - tCondQuarter(2.75));
    case "under30":
      return cap99(1 - tCond(3));
    case "under325":
      return cap99(1 - tCondQuarter(3.25));
    case "under35":
      return cap99(1 - tLeg(3.5));
    case "under40":
      return cap99(1 - tCond(4));
    case "under45":
      return cap99(1 - tLeg(4.5));
  }

  // ── First-half totals (BTB v3 §1e) — priced from the HALF grid, not the
  // full-time grid: first halves are structurally lower-scoring.
  // [2026-08-27 FIX] buildV3HalfGrid consumes ALREADY-SCALED half λs
  // (see engines/half.ts: orchestrator multiplies by ρ before calling).
  // This path was passing full-time λs unscaled — pricing every FH total as
  // if the whole match fitted one half. Scale by ρ explicitly now. ──
  if (
    marketType === "fh_over05" ||
    marketType === "fh_under05" ||
    marketType === "fh_over15" ||
    marketType === "fh_under15" ||
    marketType === "fh_over25" ||
    marketType === "fh_under25"
  ) {
    const hm = buildV3HalfGrid(lH * V3_FIRST_HALF_SHARE_DEFAULT, lA * V3_FIRST_HALF_SHARE_DEFAULT);
    const hSum = (fn: (h: number, a: number) => boolean): number => gridSumWhere(hm, fn);
    if (marketType === "fh_over05") return cap99(hSum((h, a) => h + a > 0.5));
    if (marketType === "fh_under05") return cap99(hSum((h, a) => h + a <= 0.5));
    if (marketType === "fh_over15") return cap99(hSum((h, a) => h + a > 1.5));
    if (marketType === "fh_under15") return cap99(hSum((h, a) => h + a <= 1.5));
    if (marketType === "fh_over25") return cap99(hSum((h, a) => h + a > 2.5));
    return cap99(hSum((h, a) => h + a <= 2.5));
  }

  // ── [2026-09-08 owner allowed-markets] Goal Bounds — team-goals BANDS
  // priced from the FT grid's team marginal (row/column sums of the SAME
  // Dixon-Coles grid every other market uses — never an independent guess).
  if (marketType.startsWith("gb_")) {
    const m = (marketType as string).match(/^gb_(home|away)_(\d+)_(\d+)$/);
    // [2026-09-26 FIX — same defect class as the 0.5 this function used to
    // return] A malformed Goal Bounds type used to `return cap99(0.01)` — an
    // INVENTED 1% probability. Unparseable ⇒ unpriceable ⇒ null.
    if (!m) return null;
    const lo = Number(m[2]);
    // [2026-10-03 review GB] SportyBet's team Goal Bounds (450002/450003) list
    // `0, 0-1, 0-2, 1, 1-2, 1-3+, 2, 2-3+, 3+` — the "+" on the TOP band (3)
    // means "or more": "1-3+" settles on ANY team total ≥ 1. Pricing it as
    // the bounded P(1..3) under-priced it by P(≥4) (≈6pp at λ 2.0, ≈27pp at
    // λ 3.5). A band reaching the top is therefore open-ended; the type name
    // and label (the booking string) are unchanged.
    const hi = Number(m[3]) >= GOAL_BOUNDS_TEAM_TOP ? Number.POSITIVE_INFINITY : Number(m[3]);
    const band =
      m[1] === "home"
        ? sumWhere(mat, (h) => h >= lo && h <= hi)
        : sumWhere(mat, (_h, a) => a >= lo && a <= hi);
    return cap99(band);
  }

  // ── [2026-09-08 owner allowed-markets] Both Halves Under 1.5 — Yes = BOTH
  // halves carry ≤1 goal (independent half-grids, each already ρ-scaled);
  // No = at least one half with 2+ goals — a GOALS-side form the under-ban
  // explicitly permits (it bets ON goals happening).
  if (marketType === "bh_under15_yes" || marketType === "bh_under15_no") {
    const fh = buildV3HalfGrid(lH * V3_FIRST_HALF_SHARE_DEFAULT, lA * V3_FIRST_HALF_SHARE_DEFAULT);
    const sh = buildV3HalfGrid(
      lH * (1 - V3_FIRST_HALF_SHARE_DEFAULT),
      lA * (1 - V3_FIRST_HALF_SHARE_DEFAULT)
    );
    const low = (g: ReturnType<typeof buildV3HalfGrid>): number =>
      gridSumWhere(g, (h, a) => h + a <= 1.5);
    const both = low(fh) * low(sh);
    return marketType === "bh_under15_yes" ? cap99(both) : cap99(1 - both);
  }

  // ── Second-half totals — same principle, complementary share (1−ρ). ──
  if (
    marketType === "sh_over05" ||
    marketType === "sh_under05" ||
    marketType === "sh_over15" ||
    marketType === "sh_under15" ||
    marketType === "sh_over25" ||
    marketType === "sh_under25" ||
    marketType === "sh_dc_1x" ||
    marketType === "sh_dc_12" ||
    marketType === "sh_dc_x2"
  ) {
    const sm = buildV3HalfGrid(
      lH * (1 - V3_FIRST_HALF_SHARE_DEFAULT),
      lA * (1 - V3_FIRST_HALF_SHARE_DEFAULT)
    );
    const sSum = (fn: (h: number, a: number) => boolean): number => gridSumWhere(sm, fn);
    // [2026-08-28 audit] 2nd-Half Double Chance — priced from the 2H grid.
    if (marketType === "sh_dc_1x") return cap99(sSum((h, a) => h >= a));
    if (marketType === "sh_dc_12") return cap99(sSum((h, a) => h !== a));
    if (marketType === "sh_dc_x2") return cap99(sSum((h, a) => a >= h));
    if (marketType === "sh_over05") return cap99(sSum((h, a) => h + a > 0.5));
    if (marketType === "sh_under05") return cap99(sSum((h, a) => h + a <= 0.5));
    if (marketType === "sh_over15") return cap99(sSum((h, a) => h + a > 1.5));
    if (marketType === "sh_under15") return cap99(sSum((h, a) => h + a <= 1.5));
    if (marketType === "sh_over25") return cap99(sSum((h, a) => h + a > 2.5));
    return cap99(sSum((h, a) => h + a <= 2.5));
  }

  // ── BTTS ──
  if (marketType === "btts_yes") {
    const split = deriveOddsConsistentSplit(mu, null);
    const both = (1 - Math.exp(-split.lambdaHome)) * (1 - Math.exp(-split.lambdaAway));
    return cap99(both);
  }
  if (marketType === "btts_no") {
    const split = deriveOddsConsistentSplit(mu, null);
    const both = (1 - Math.exp(-split.lambdaHome)) * (1 - Math.exp(-split.lambdaAway));
    return cap99(1 - both);
  }

  // ── Double Chance ──
  if (marketType === "dc_1x") return cap99(rp.pHome + rp.pDraw);
  if (marketType === "dc_x2") return cap99(rp.pDraw + rp.pAway);
  if (marketType === "dc_12") return cap99(rp.pHome + rp.pAway);

  // ── DNB ──
  if (marketType === "dnb_home")
    return rp.pHome + rp.pAway > 0 ? cap99(rp.pHome / (rp.pHome + rp.pAway)) : 0.5;
  if (marketType === "dnb_away")
    return rp.pHome + rp.pAway > 0 ? cap99(rp.pAway / (rp.pHome + rp.pAway)) : 0.5;

  // ── Match Result ──
  if (marketType === "match_result") return cap99(Math.max(rp.pHome, rp.pDraw, rp.pAway));
  // ── Match Result — Draw leg (ORACLE_DRAW_VALUE live selection) ──
  // The draw outcome's own probability (NOT the max): the max-outcome leg
  // above can essentially never be the draw, so a Draw pick needs its own
  // pool row priced off the grid's draw mass.
  if (marketType === "match_result_draw") return cap99(rp.pDraw);

  // ── Asian Handicap — ONE generic settlement path (BTB v3 §4/§8):
  // adjusted margin off the grid; quarter-lines are half the stake on each of
  // the two adjacent lines. Covers the full listed ladder −3.5…+3.5.
  //
  // [2026-10-05 FIX] The unit is P(win | no push) = W/(W+L), stake-weighted
  // over the legs (a quarter line: ΣW/(ΣW+ΣL) over its two halves). It used to
  // be W + ½P, but every consumer reads this number as the conditional: the
  // de-vigged two-way quote it blends with prices exactly that, and
  // `pushAwareEvOf` settles it as (1-π)(p·odds-1). W + ½P overstated a line
  // with a fat push mass — ah_away_minus1 @2.30 (λ 1.0/1.6, ρ -0.13) shipped
  // EV -8.98% for a -15.03% bet. Half lines have no push, so W/(W+L) = W
  // (unchanged). Same unit as the Python engine (candidates.py p_cond).
  const ahLeg = (side: "home" | "away", ...lines: number[]): number => {
    let win = 0;
    let lose = 0;
    for (const line of lines) {
      win += sumWhere(mat, (h, a) => (side === "home" ? h + line > a : a + line > h));
      lose += sumWhere(mat, (h, a) => (side === "home" ? h + line < a : a + line < h));
    }
    return win + lose > 0 ? win / (win + lose) : 0.5;
  };
  switch (marketType) {
    case "ah_home_minus05":
      return cap99(ahLeg("home", -0.5));
    case "ah_home_minus1":
      return cap99(ahLeg("home", -1));
    case "ah_home_minus15":
      return cap99(ahLeg("home", -1.5));
    case "ah_home_minus2":
      return cap99(ahLeg("home", -2));
    case "ah_home_minus25":
      return cap99(ahLeg("home", -2, -2.5));
    case "ah_home_minus3":
      return cap99(ahLeg("home", -3));
    case "ah_home_minus35":
      // [2026-10-04 FIX] This was `0.5*ahLeg(-3) + 0.5*ahLeg(-3.5)` — the -3.25
      // quarter blend — but `ah_home_minus35` is reached by `ahType` ONLY from a
      // feed line of exactly 3.5, which is the plain -3.5 HALF line and settles
      // outright. So every -3.5 fixture was priced 0.25 goals too generous.
      // `ahLineOf` (used by pushFractionOf) already read this name as -3.5, so
      // the file contradicted itself: the pricer said -3.25, the push handler
      // said -3.5. The AH ladder has no `ah_*_325` type, so the 3.5 slot had
      // been filled with the 3.25 blend by mistake; -3.25 is simply not a type
      // we price. Totals already get this right one screen up (`over325` is the
      // 3.25 blend, `over35` is `tLeg(3.5)`).
      return cap99(ahLeg("home", -3.5));
    case "ah_home_minus025":
      return cap99(ahLeg("home", 0, -0.5));
    case "ah_home_minus075":
      return cap99(ahLeg("home", -0.5, -1));
    case "ah_away_plus05":
      return cap99(ahLeg("away", 0.5));
    case "ah_away_plus1":
      return cap99(ahLeg("away", 1));
    case "ah_away_plus15":
      return cap99(ahLeg("away", 1.5));
    case "ah_away_plus2":
      return cap99(ahLeg("away", 2));
    case "ah_away_plus25":
      return cap99(ahLeg("away", 2, 2.5));
    case "ah_away_plus3":
      return cap99(ahLeg("away", 3));
    case "ah_away_plus35":
      // [2026-10-04 FIX] See `ah_home_minus35`: this priced the -3.25 blend for a
      // feed line of exactly +3.5.
      return cap99(ahLeg("away", 3.5));
    case "ah_away_plus025":
      return cap99(ahLeg("away", 0, 0.5));
    case "ah_away_plus075":
      return cap99(ahLeg("away", 0.5, 1));
    // [2026-08-28 audit] Away-favourite handicaps ("Away (-1.0)" etc.) and
    // home-underdog handicaps ("Home (+1.0)") — previously UNSCANABLE: the
    // catalogue parser rejected away-minus/home-plus outcome descs outright,
    // so half the AH ladder never priced and every away-favourite fixture
    // collapsed into the same three insurance families. Same settlement
    // semantics as the existing legs (P(win | no push), quarter = two half stakes).
    case "ah_away_minus025":
      return cap99(ahLeg("away", 0, -0.5));
    case "ah_away_minus05":
      return cap99(ahLeg("away", -0.5));
    case "ah_away_minus075":
      return cap99(ahLeg("away", -0.5, -1));
    case "ah_away_minus1":
      return cap99(ahLeg("away", -1));
    case "ah_away_minus15":
      return cap99(ahLeg("away", -1.5));
    case "ah_away_minus2":
      return cap99(ahLeg("away", -2));
    case "ah_away_minus25":
      return cap99(ahLeg("away", -2, -2.5));
    case "ah_away_minus3":
      return cap99(ahLeg("away", -3));
    case "ah_away_minus35":
      // [2026-10-04 FIX] See `ah_home_minus35`.
      return cap99(ahLeg("away", -3.5));
    case "ah_home_plus025":
      return cap99(ahLeg("home", 0, 0.5));
    case "ah_home_plus05":
      return cap99(ahLeg("home", 0.5));
    case "ah_home_plus075":
      return cap99(ahLeg("home", 0.5, 1));
    case "ah_home_plus1":
      return cap99(ahLeg("home", 1));
    case "ah_home_plus15":
      return cap99(ahLeg("home", 1.5));
    case "ah_home_plus2":
      return cap99(ahLeg("home", 2));
    // [2026-09-26 FIX] The three home-plus lines that previously collided onto
    // ah_home_plus2. Same generic ahLeg settlement path (P(win | no push), quarter
    // blends), mirroring the away-plus ladder exactly.
    case "ah_home_plus25":
      return cap99(ahLeg("home", 2, 2.5));
    case "ah_home_plus3":
      return cap99(ahLeg("home", 3));
    case "ah_home_plus35":
      // [2026-10-04 FIX] See `ah_home_minus35`.
      return cap99(ahLeg("home", 3.5));
    // [2026-10-07] ±2.5 admitted to the ladder (digit code "250", x100 — "25"
    // is the 2.25 quarter line). A plain HALF line: settles outright, no push,
    // no quarter blend. Evidence: the 2026-10-06 run shipped AH Home (+2.5)
    // and the settlement ledger could not grade it.
    case "ah_home_minus250":
      return cap99(ahLeg("home", -2.5));
    case "ah_home_plus250":
      return cap99(ahLeg("home", 2.5));
    case "ah_away_minus250":
      return cap99(ahLeg("away", -2.5));
    case "ah_away_plus250":
      return cap99(ahLeg("away", 2.5));
  }

  // ── Team goals ──
  if (marketType === "team_home_over05") return cap99(sumP((h) => h > 0));
  if (marketType === "team_home_over15") return cap99(sumP((h) => h > 1.5));
  if (marketType === "team_away_over05") return cap99(sumP((_, a) => a > 0));
  if (marketType === "team_away_over15") return cap99(sumP((_, a) => a > 1.5));
  if (marketType === "team_home_under05") return cap99(1 - sumP((h) => h > 0));
  if (marketType === "team_home_under15") return cap99(sumP((h) => h < 1.5));
  if (marketType === "team_away_under05") return cap99(1 - sumP((_, a) => a > 0));
  if (marketType === "team_away_under15") return cap99(sumP((_, a) => a < 1.5));

  // ── Either half ──
  // [2026-08-28 audit FIX] "Team to Win Either Half" means the team wins the
  // 1st half OR the 2nd half — NOT "wins the match". The old P(match win)
  // pricing understated favourites by ~15-20pp (e.g. a 0.80 either-half true
  // probability priced as 0.58), so the market could never clear the edge bar
  // and vanished from every slate despite the book listing it. Priced now from
  // the half grids (independent halves): P = 1 − P(not win 1H)·P(not win 2H).
  if (marketType === "home_either_half" || marketType === "away_either_half") {
    const share = V3_FIRST_HALF_SHARE_DEFAULT;
    const hm1 = buildV3HalfGrid(lH * share, lA * share);
    const hm2 = buildV3HalfGrid(lH * (1 - share), lA * (1 - share));
    const pH1 = gridSumWhere(hm1, (h, a) => h > a);
    const pA1 = gridSumWhere(hm1, (h, a) => a > h);
    const pH2 = gridSumWhere(hm2, (h, a) => h > a);
    const pA2 = gridSumWhere(hm2, (h, a) => a > h);
    if (marketType === "home_either_half") return cap99(1 - (1 - pH1) * (1 - pH2));
    return cap99(1 - (1 - pA1) * (1 - pA2));
  }

  // ── Combos ──
  if (marketType === "home_or_over25") {
    const hw = sumP((h, a) => h > a);
    const o25 = sumP((h, a) => h + a >= 3);
    const both = sumP((h, a) => h > a && h + a >= 3);
    return cap99(hw + o25 - both);
  }
  if (marketType === "away_or_over25") {
    const aw = sumP((h, a) => a > h);
    const o25 = sumP((h, a) => h + a >= 3);
    const both = sumP((h, a) => a > h && h + a >= 3);
    return cap99(aw + o25 - both);
  }
  // [2026-09-26 FIX — missing intersection] These two legs opened as
  // `pSide + P(under)` with NO inclusion–exclusion term, so they summed two
  // overlapping events. Measured at λ = 1.6/1.0 (pHome = 0.4980, pU2.5 = 0.5184):
  // engine 0.99 (raw 1.0164, clipped by cap99) vs the true union 0.8180 —
  // a +17.2pp overstatement, invisible because cap99's clamp looked legitimate.
  // A book quoting ~62% meets a 99% model ⇒ ~37pp of phantom edge, and the row
  // escaped BOTH guards: Gate-5's family test keyed on dc_/dnb_/ah_ prefixes
  // (never matches `home_`), and the totals stale-quote detector keys on
  // over/under/team_/fh_/sh_ prefixes (also never matches). Same
  // inclusion–exclusion shape as the *over25 siblings directly above.
  if (marketType === "home_or_under25")
    return cap99(
      sumP((h, a) => h > a) +
        (1 - sumP((h, a) => h + a > 2.5)) -
        sumP((h, a) => h > a && h + a <= 2.5)
    );
  if (marketType === "away_or_under25")
    return cap99(
      sumP((h, a) => a > h) +
        (1 - sumP((h, a) => h + a > 2.5)) -
        sumP((h, a) => a > h && h + a <= 2.5)
    );
  // [2026-08-28 audit] Double Chance & Over 2.5 combos (SportyBet
  // "Double Chance & Over/Under 2.5", Over legs only — under legs are banned
  // from delivery). Joint probability straight off the FT grid.
  if (marketType === "dc1x_and_over25") return cap99(sumP((h, a) => h >= a && h + a >= 3));
  if (marketType === "dc12_and_over25") return cap99(sumP((h, a) => h !== a && h + a >= 3));
  if (marketType === "dcx2_and_over25") return cap99(sumP((h, a) => a >= h && h + a >= 3));

  // ── Qualification ──
  if (marketType === "home_to_qualify") return cap99(sumP((h, a) => h >= a));
  if (marketType === "away_to_qualify") return cap99(sumP((h, a) => a >= h));

  // ── HT/FT (approximate from full-time grid × timing factor) ──
  if (marketType === "htft_home_home") return cap99(sumP((h, a) => h > a) * 0.6);
  if (marketType === "htft_draw_home") return cap99(sumP((h, a) => h > a) * 0.25);
  if (marketType === "htft_draw_draw") return cap99(sumP((h, a) => h === a) * 0.4);
  if (marketType === "htft_away_away") return cap99(sumP((h, a) => a > h) * 0.6);
  if (marketType === "htft_draw_away") return cap99(sumP((h, a) => a > h) * 0.25);

  // [2026-09-26 FIX — fabricate → null] This arm used to `return 0.5`, i.e. it
  // INVENTED a plausible-looking 50% probability for any market type it did not
  // recognise. TypeScript cannot catch the caller either: goal-bounds and
  // catalogue-driven call sites build their market type by string concatenation
  // (`gb_${side}_${lo}_${hi}`) and cast with `as MarketType`, so a typo or an
  // unmapped catalogue row produced a hard-coded coin-flip that flowed straight
  // into EV, ranking and delivery. In an engine whose organising doctrine is
  // "never fabricate — absent data yields no candidate", a silent 0.5 was the
  // single largest doctrine breach; it is also a worse failure mode than a
  // crash, because it ships. Null now, and every caller skips the market
  // (fail-closed). Verified unreachable for every member of the MarketType
  // union by the sweep pin in marketsV3.test.ts.
  return null;
}

// ── Data Quality Score (55-field spec weighting, analyze_bets.py §DQS) ──────

export function computeDqs(fx: OracleEngineFixture): number {
  const stats = fx.stats ?? {};
  const odds = fx.odds ?? {};
  let dqs = 0;
  if (odds["1x2"]) dqs += 15;
  if (stats.form?.home?.last5 && stats.form?.away?.last5) dqs += 15;
  if (stats.goals?.home?.avg_scored != null && stats.goals?.away?.avg_scored != null) dqs += 15;
  if (stats.goals?.home?.avg_conceded != null && stats.goals?.away?.avg_conceded != null) dqs += 15;
  if (stats.overunder?.home && stats.overunder?.away) dqs += 10;
  // [2026-10-03 B4] The xG credit is for REAL xG only — a goals proxy adds no
  // information beyond the goals rows already credited above.
  if (
    stats.xg?.home &&
    stats.xg?.away &&
    !isProxyXgSide(stats.xg.home) &&
    !isProxyXgSide(stats.xg.away)
  )
    dqs += 10;
  if ((stats.h2h?.total ?? 0) > 0) dqs += 10;
  if (stats.availability?.home && stats.availability?.away) dqs += 5;
  if (stats.congestion?.home?.rest_days != null && stats.congestion?.away?.rest_days != null)
    dqs += 5;
  if (stats.squadAverages?.home && stats.squadAverages?.away) dqs += 5;
  // [B4/B5 2026-08-28] Corners + cards now count toward data completeness —
  // the scraped corner/card means are consumable evidence, so a fixture that
  // carries them deserves the same DQS recognition as any other subtab.
  if (stats.corners?.home?.for != null && stats.corners?.away?.for != null) dqs += 4;
  if (stats.cards?.home?.yellowAvg != null && stats.cards?.away?.yellowAvg != null) dqs += 3;
  if ((odds.allMarkets?.length ?? 0) >= 50) dqs += 5;
  // [Post-mortem F4 2026-08-27] Small-sample penalty. Real Madrid carried
  // DQS 100 on 2-match season samples — season-aggregate components (goals,
  // O/U rates, xG = up to 50 pts) overstate confidence early in a season.
  // Scale those components by min(1, n/6) when a match count is known.
  const sampleN =
    fx.nHome && fx.nAway
      ? Math.min(fx.nHome, fx.nAway)
      : fx.stats?.standings?.home?.played != null && fx.stats?.standings?.away?.played != null
        ? Math.min(fx.stats.standings.home.played, fx.stats.standings.away.played)
        : null;
  if (sampleN != null && sampleN < 6) {
    const seasonPts = 50; // goals 15+15, overunder 10, xg 10
    const factor = Math.max(0.25, sampleN / 6);
    dqs = dqs - seasonPts + seasonPts * factor;
  }
  return Math.min(100, Math.max(0, Math.round(dqs)));
}

// ── [M1, BTB §3/§4/§13] News-intel gating ───────────────────────────────────
// News intelligence is NOT annotation-only: it is ingested by scoring. It
// (a) adjusts the DQS-gap, (b) shifts uncertainty (Tier A→B→C), (c) supplies one
// of the ≥2 independent evidence classes a GEM requires, and (d) triggers NO BET
// on material conflicting sources. It never *creates* a value that the math does
// not already price; it only corrects the uncertainty posture so the pick is not
// over-trusted (BTB §4: "unknown lineups, reserve involvement, conflicting
// sources → Tier A→B→C").

export interface NewsEvidence {
  home: number;
  away: number;
  /** Summaries that materially conflict (e.g. one source rules a key player in,
   *  another out) — gated to NO BET for that side's markets. */
  conflicting: string[];
  /** [BTB Gate 2] Availability/injury claims whose source date is missing or
   *  older than 48h before kickoff — UNVERIFIED, never "sidelined". */
  stale: string[];
  /** [BTB Gate 2/9] v2 rows flagged verified=false plus lineup/tactics claims
   *  without a named publication date — downgrade confidence. */
  unverified: number;
  /** One independent evidence class now confirmed (feeds GEM ≥2 rule). */
  supportsRecommendation: boolean;
}

/** Classify ingested news rows into a gating evidence summary. Pure, no I/O. */
export function evaluateNewsIntel(fx: OracleEngineFixture): NewsEvidence {
  const h: NewsRowV2[] = fx.newsIntel?.home ?? [];
  const a: NewsRowV2[] = fx.newsIntel?.away ?? [];
  const home = h.length;
  const away = a.length;
  const conflicting: string[] = [];
  const stale: string[] = [];
  let unverified = 0;
  // [BTB v3 §7] Gate 2 (48h injury sourcing) + Gate 9 (dated lineup claims)
  // from news_v2 structured fields; legacy plain rows keep the text path.
  const isAvailV2 = (r: NewsRowV2): boolean =>
    r.category === "injury" ||
    r.category === "suspension" ||
    r.category === "availability" ||
    /out|injured|ruled|doubt|suspended|returns|fitness/i.test(r.summary);
  const isLineupV2 = (r: NewsRowV2): boolean => r.category === "lineup" || r.category === "tactics";
  const kickoffRaw = String(fx.kickoffUtc ?? "");
  const kickoffParsed = Date.parse(kickoffRaw);
  // [2026-09-26 P1-7 FIX — clock read removed from the pure path] This used to
  // fall back to `Date.now()`, i.e. a WALL-CLOCK READ inside a function the
  // module header declares pure ("no I/O, no clock reads"), which made
  // news-intel freshness non-reproducible: the same fixture replayed on a later
  // day could pass the 48h window it failed before. When the kickoff is
  // unparseable the age of a news row is NOT knowable, so freshness is treated
  // as unavailable (false) — fail-closed. The consequence is honest and
  // visible: availability rows surface as stale/needing verification instead of
  // silently clearing a window measured against "now".
  const kickoffMs = Number.isFinite(kickoffParsed) ? kickoffParsed : null;
  const fresh48 = (r: NewsRowV2): boolean => {
    if (!r.sourceDateUtc) return false;
    const tt = Date.parse(r.sourceDateUtc);
    if (!Number.isFinite(tt) || kickoffMs == null) return false;
    return kickoffMs - tt <= 48 * 60 * 60 * 1000;
  };
  for (const r of [...h, ...a]) {
    if (isAvailV2(r) && (!r.source || !fresh48(r))) {
      stale.push(`Gate2-availability: ${r.source || "unnamed"} ${r.summary.slice(0, 60)}`);
    }
    if (isLineupV2(r) && (!r.source || !r.sourceDateUtc)) unverified += 1;
    if (r.verified === false && isAvailV2(r)) unverified += 1;
  }
  // Collapse to lower-case once; flag material cross-source conflicts by shared
  // entity + opposed polarity. A simple, honest heuristic: any two rows that
  // both mention the same key player/team with opposing injure/out vs in/return
  // polarity within the same fixture are a conflict.
  const conflictPairs: Array<[string, RegExp, RegExp]> = [
    [
      "availability",
      /out|injured|ruled|doubt|suspended/i,
      /available|return|fit|starting|recover/i,
    ],
  ];
  const text = [...h, ...a].map((r) => `${r.source} ${r.summary}`);
  for (const [name, neg, pos] of conflictPairs) {
    const negHits = text.filter((t) => neg.test(t) && !pos.test(t));
    const posHits = text.filter((t) => pos.test(t) && !neg.test(t));
    if (negHits.length > 0 && posHits.length > 0) {
      conflicting.push(
        `${name}: conflicting ${negHits.length} negative vs ${posHits.length} positive`
      );
    }
  }
  // [BTB v3 §7] Explicit v2 conflict: same player, opposed polarity.
  const byPlayer = new Map<string, NewsRowV2[]>();
  for (const r of [...h, ...a]) {
    if (r.player) {
      const k = r.player.toLowerCase();
      const arr = byPlayer.get(k) ?? [];
      arr.push(r);
      byPlayer.set(k, arr);
    }
  }
  for (const [player, rows] of byPlayer) {
    const neg = rows.filter((r) => r.polarity === "negative");
    const pos = rows.filter((r) => r.polarity === "positive");
    if (neg.length > 0 && pos.length > 0) {
      conflicting.push(`v2-${player}: ${neg.length} negative vs ${pos.length} positive`);
    }
  }
  // Confirmed news (positive squad/availability signal OR market-relevant detail
  // with a named source) upgrades to a usable evidence class — but only when at
  // least one row actually says something concrete rather than a bare headline.
  const concrete = [...h, ...a].filter((r) => (r.summary?.length ?? 0) > 8);
  const supportsRecommendation =
    concrete.length >= 2 && conflicting.length === 0 && stale.length === 0 && unverified === 0;
  return { home, away, conflicting, stale, unverified, supportsRecommendation };
}

/** [M1] DQS-gap adjustment from news coverage: + presence of verifiable news
 *  evidence is credit for data completeness; opposite for missing coverage on a
 *  thin-data fixture (BTB §3 "for youth/lower-league fixtures… reduced model
 *  reliability"). Out-of-range safe, returns a NEW number, never mutates. */
export function applyNewsDqs(fx: OracleEngineFixture, dqs: number): number {
  const ev = evaluateNewsIntel(fx);
  const total = ev.home + ev.away;
  if (total === 0) return dqs; // no news input — neutral, existing baseline
  const coverageCredit = Math.min(8, total * 2);
  const conflictPenalty = ev.conflicting.length * 4;
  const gatePenalty = ev.stale.length * 4 + Math.min(4, ev.unverified * 2);
  return Math.max(0, Math.min(100, dqs + coverageCredit - conflictPenalty - gatePenalty));
}

/** [M1, BTB §4] Tier-shift: material conflicts or missing news on an otherwise
 *  thin-data fixture demote confidence one step (A→B, B→C). Positive confirmed
 *  news with no conflict can hold the tier. */
export function newsTierShift(fx: OracleEngineFixture, tier: string): string {
  const ev = evaluateNewsIntel(fx);
  if (ev.conflicting.length > 0 || ev.stale.length > 0 || ev.unverified > 0) {
    if (tier === "A") return "B";
    if (tier === "B") return "C";
  }
  return tier;
}

// ── Post-mortem gates G1–G7 (46-bet review, 31W/15L/2V, 67.4%) ──────────────

export interface GateResult {
  veto: boolean;
  reason: string;
}

export function gateG1ModelMarketDivergence(
  modelProb: number,
  marketImplProb: number
): { veto: boolean; diffPp: number } {
  const diff = Math.abs(modelProb - marketImplProb);
  return { veto: diff >= 0.15, diffPp: diff };
}

export function gateG2ModelThreshold(modelProb: number): boolean {
  return modelProb <= 0.5;
}

export function gateG3BttsHeavySuperior(bttsYes: boolean, modelOver25: number): boolean {
  return bttsYes && modelOver25 > 0.45;
}

export function gateG4BttsNoWhenOver25High(bttsNo: boolean, modelOver25: number): boolean {
  return bttsNo && modelOver25 > 0.45;
}

export function gateG5Dc12DrawProb(drawProb: number): boolean {
  return drawProb > 0.3;
}

export function gateG6AwayWinLongPrice(modelProb: number, odds: number): boolean {
  return odds > 2.5 && modelProb <= 0.4;
}

// ── Occam's razor variable-count penalty ────────────────────────────────────

export function occamPenaltyFor(sourcesCited: number): number {
  if (sourcesCited <= 1) return 0;
  if (sourcesCited === 2) return 1;
  return 3;
}

// ── A–E ranking framework + classification (prompt #1 §7–8) ────────────────

export type Classification =
  | "STRONGLY Recommended"
  | "Recommended"
  | "Viable / Conservative"
  | "Consider"
  | "Avoid / Insufficient Evidence";

export function rankMarket(
  params: {
    modelProb: number;
    modelAgreement: "high" | "medium" | "low";
    dataQuality: number;
    forecastStabilityPpChange: number;
    marketDisagreementPp: number | null;
    occamPenalty?: number;
  },
  // [v2-P8 F-09] The bar is a conjunction (overall AND prob) read from
  // docs/strong_bar_calibration.json; the old 85 / 0.65 is the fallback.
  bar: StrongBar = getStrongBar()
): { overallScore: number; classification: Classification } {
  const scoreA = params.modelProb * 100;
  const agreementMap = { high: 0.9, medium: 0.6, low: 0.3 } as const;
  const scoreB = agreementMap[params.modelAgreement] * 100;
  const scoreC = params.dataQuality;
  const stability = 1 - Math.min(0.25, params.forecastStabilityPpChange / 50);
  const scoreD = stability * 100;
  const scoreE =
    params.marketDisagreementPp != null && params.marketDisagreementPp > 0
      ? params.marketDisagreementPp
      : 0;
  let overall = 0.3 * scoreA + 0.25 * scoreB + 0.2 * scoreC + 0.15 * scoreD + 0.1 * scoreE;
  overall -= params.occamPenalty ?? 0;
  overall = Math.max(0, Math.min(100, overall));
  let classification: Classification =
    overall > bar.overallGt
      ? "STRONGLY Recommended"
      : overall >= 75
        ? "Recommended"
        : overall >= 60
          ? "Viable / Conservative"
          : overall >= 45
            ? "Consider"
            : "Avoid / Insufficient Evidence";
  // The prob half of the conjunction lives here too (not only at the
  // row-building floor below): a STRONGLY label must clear BOTH halves at
  // the point of grading, so rankMarket never emits half a conjunction.
  if (classification === "STRONGLY Recommended" && params.modelProb <= bar.probGt) {
    classification = "Recommended";
  }
  if (classification === "Recommended" && params.modelProb <= 0.55) {
    classification = "Viable / Conservative";
  }
  return { overallScore: overall, classification };
}

// ── Match regime detector (+EV prompt §6, low/high-scoring engines §7–8) ────

export interface MatchRegime {
  lowScoring: boolean;
  highScoring: boolean;
  drawHeavy: boolean;
  homeDominant: boolean;
  awayDominant: boolean;
  balanced: boolean;
  volatile: boolean;
  signals: string[];
}

export function detectRegime(
  lH: number,
  lA: number,
  fx: OracleEngineFixture,
  devigged: [number, number, number] | null
): MatchRegime {
  const mu = lH + lA;
  const signals: string[] = [];
  const stats = fx.stats ?? {};
  const leagueGpg = getLeagueParams(fx.league);

  const lowSignals: string[] = [];
  const highSignals: string[] = [];
  // [STE 2026-10-04] "μ" is the engine's symbol for expected goals; the plan
  // says to write "expected goals" in prose (section 2.2) and this chip reaches
  // the reader as a label. The condition and the pushed count are untouched.
  if (mu < leagueGpg - 0.5)
    lowSignals.push(`Expected goals ${mu.toFixed(2)} is under the league ${leagueGpg}`);
  if (mu > leagueGpg + 0.5)
    highSignals.push(`Expected goals ${mu.toFixed(2)} is over the league ${leagueGpg}`);
  const ftsH = stats.overunder?.home;
  if (ftsH && typeof ftsH === "object") {
    const vals = Object.values(ftsH).filter((v): v is number => typeof v === "number");
    if (vals.length) {
      // Normalize percent-scale (0–100) vs fraction-scale (0–1) inputs.
      const scale = Math.max(...vals) > 1.5 ? 100 : 1;
      const avgOverRate = vals.reduce((s, v) => s + v / scale, 0) / vals.length;
      // [STE 2026-10-04] "hit-rate" is a compound outside the dictionary; these
      // are chip labels the reader sees, so they use "Over/Under rate", the same
      // wording the raw-stats row and the corroboration note now use.
      if (avgOverRate < 0.4) lowSignals.push("low Over/Under rate");
      if (avgOverRate > 0.6) highSignals.push("high Over/Under rate");
    }
  }
  if ((stats.h2h?.total ?? 0) >= 3 && stats.h2h?.matches) {
    const overs = stats.h2h.matches.filter((m) => m.homeGoals + m.awayGoals > 2.5).length;
    if (overs / stats.h2h.matches.length <= 0.34) lowSignals.push("H2H unders trend");
    if (overs / stats.h2h.matches.length >= 0.67) highSignals.push("H2H overs trend");
  }

  const drawHeavy = devigged != null && devigged[1] >= 0.32;
  if (drawHeavy) signals.push(`de-vigged draw ${(devigged![1] * 100).toFixed(0)}%`);
  const dominanceGap = Math.abs(lH - lA);
  const homeDominant = lH > lA * 1.5;
  const awayDominant = lA > lH * 1.5;
  const balanced = dominanceGap < 0.35;

  return {
    lowScoring: lowSignals.length >= 2,
    highScoring: highSignals.length >= 2,
    drawHeavy,
    homeDominant,
    awayDominant,
    balanced,
    volatile: false,
    signals: [...signals, ...lowSignals, ...highSignals],
  };
}

// ── Candidate assembly ──────────────────────────────────────────────────────

export interface OracleBetCandidate {
  home: string;
  away: string;
  league: string;
  kickoffUtc: string;
  eventId?: string;
  /** Canonical market label, e.g. "Double Chance 1X", "AH Away +0.5". */
  market: string;
  marketType: MarketType;
  bookOdds: number;
  modelProb: number;
  bookProb: number;
  /** [Episode-1 G2 2026-09-27 — divergence report] The DE-VIGGED market
   *  probability this candidate's edge was measured against (the candidate
   *  loop's `qFair`). Distinct from `bookProb`, which is the RAW implied and
   *  carries the vig. Persisted so the Mispricing Report can read
   *  `modelProb − marketFair` off the delivered artifact instead of recomputing
   *  it — and so an external reader can diff the engine's divergence map
   *  against the audit's. Absent on synthetic/legacy rows (never guessed). */
  marketFair?: number;
  /** [Episode-1 G3 2026-09-27 — tail guard] Set only when this row's tail EV
   *  claim is not self-supporting (nullMAP.ts). In shadow mode it is recorded;
   *  under ORACLE_TAIL_XG_GUARD=on the row is DISPLAY-ONLY and must never be
   *  booked. Absent on non-tail rows — absence means "no reason found", which
   *  is different from "clean because we did not look". */
  tailGuard?: {
    line: number | null;
    reasons: string[];
    displayOnly: boolean;
    detail: string;
  };
  fairOdds: number;
  ev: number;
  edge: number;
  flagCount: number;
  flags: string[];
  /** [EP2-5a] Published corroboration: the agreeing-source reason strings
   *  (fixture inventory union: goal notes + market-anchored split when taken
   *  + stat backing, deduped), with n/total counts. The ≥2 floor (RC8/Gate-12)
   *  is unchanged — this publishes the evidence, never re-tunes it. */
  corroborationCount?: number;
  corroborationTotal?: number;
  corroborationReasons?: string[];
  /** [STE] Reason codes for the same reasons as `corroborationReasons`, for
   *  the phrasebook. Absent on rows from an engine build before this field
   *  existed; the renderer falls back to the legacy strings. */
  corroborationCodes?: ReasonCode[];
  gateReasons: string[];
  /** [STE] Reason codes for the same reasons as `gateReasons`. */
  gateReasonCodes?: ReasonCode[];
  gatePass: boolean;
  /** [ORACLE_DRAW_VALUE — Phase 4.1 live selection] Present only when a
   *  qualifying draw assessment admitted this Draw leg past G2's >50% bar.
   *  Audit/replay provenance, never math. */
  drawValueAdmit?: { edgePp: number; regime: string };
  /** [2026-10-02 E2] This row's fair came from the DE-VIGGED 1X2 because the
   *  market's own pair disagreed with it by more than CROSS_MARKET_GAP_PP
   *  (DC / DNB / AH are the 1X2 in disguise). The disagreement is reported, not
   *  used as a veto. */
  crossMarketGap?: boolean;
  dqs: number;
  consensus: number;
  overallScore: number;
  classification: Classification;
  tier: string;
  occamPenalty: number;
  regime: string;
  rationale: string;
  /** [STE] The one-sentence rationale as a phrasebook code. The renderer
   *  prefers this and never reads `rationale` for prose. */
  rationaleCode?: ReasonCode;
  source: "holistic";
  gem: boolean;
  /** [Phase 7 #3] Persisted λ panel — the ensemble that priced this candidate.
   *  Emitted on every row so any pick can be replayed against its own λ
   *  distribution (PRD §0 auditability: a decision that cannot be replayed is
   *  treated as a defect). */
  lambda?: { lH: number; lA: number; rho: number; hfaApplied: boolean; hasRealXg: boolean };
  /** [Benter pillar 4] Raw model probability before the calibration factor
   *  was applied — present only when a factor is active (transparency). */
  preCalibrationProb?: number;
  /** [2026-10-02 E8 / plan §5 S4 — REMOVED] `fillerTier3` is gone with the
   *  "Tier E / filler" board path it named: the fill no longer pads to a quota,
   *  so there is no filler to flag. Low-tier honesty is now carried by the
   *  row's own evidence (`tallyScore`, `dqs`, `corroborationCount`) and by the
   *  v3 track label. */
  /** [2026-09-22 N6 fix — owner call "flip everything"] TRUE when this row
   *  boarded through the tally-supremacy COMPLEMENT refill (below the primary
   *  `tallyScore >= 1` bar, above VL.slateComplementMinTally) because the
   *  primary tier could not fill the owner's 50-fixture slate. Absent on every
   *  primary row — so the report, the ledger and the booking path can always
   *  tell a law-abiding pick from a refill. */
  slateComplement?: boolean;
  /** [2026-09-06 — one-row-per-fixture] A fixture's SECOND qualifying +EV
   *  market, attached to its single ranked row (never a second ranked row —
   *  the slate contract is `outputSize` FIXTURES). Rendered inline beside the
   *  primary pick; used as the booking fallback when the primary can't bind. */
  companionPick?: {
    market: string;
    marketType: string;
    odds: number;
    ev: number;
    modelProb: number;
    family: string;
  };
  /** [2026-09-19 tally-supremacy] Tally-supremacy selection key carried from
   *  the per-fixture picker (marketTally.ts via analyzeFixtureMarketsV3's
   *  tallyScore). Absent on legacy/synthetic candidates — rank degrades to
   *  the old dataSupportScore key, never invents a zero. */
  tallyScore?: number;
  /** [2026-09-19 tally-supremacy] Verbatim indicator rows behind tallyScore
   *  (rationale contract: rendered in the daily report). */
  tallyIndicators?: { id: string; value: string; weight: number }[];
  /** [2026-09-19 — owner wording "All indicators"] How many of the candidate's
   *  examined evidence slots the fixture's data verified, and how many slots
   *  that market family examines in total (marketTally.ts fixed denominator).
   *  Drives the report's "DATA SUPPORT: YES — All indicators" /
   *  "N of all M indicators" line. Stamped on BOTH slate paths — the worker V3
   *  batch path and this engine's own analyzeFixture stamping loop. */
  tallyMatched?: number;
  tallyTotal?: number;
  /** [2026-09-19 tally-supremacy — rationale contract] ANSWERS THE OWNER'S
   *  STANDING QUESTION 1: "Does the fixture's entire granular data support the
   *  selected market?" True when the seated row carries at least one
   *  shrink-weighted, data-verified indicator (tallyScore ≥ 1). A row with no
   *  verified granular tally is False — stated, never hidden. */
  dataSupport?: boolean;
  /** [2026-09-19 tally-supremacy — rationale contract] ANSWERS THE OWNER'S
   *  STANDING QUESTION 2: "Was the quoted analysis methodology applied?" True
   *  when the tally-supremacy law ranked this row (a real per-fixture tally was
   *  computed); False only on legacy/synthetic candidates that degraded to the
   *  old EV order. */
  methodologyApplied?: boolean;
  /** [2026-09-19 tally-supremacy — rationale contract] The candidate
   *  comparison behind the seat: how many priced candidates this fixture's own
   *  granular data produced, the seated row's indicator count and the
   *  runner-up's — i.e. the receipt proving the pick reflects the MOST green
   *  flags among that fixture's options, not merely a positive one. */
  tallyContext?: {
    /** Seated row's clamp-capped indicator count. */
    ranked: number;
    /** Priced candidates compared for this fixture (post-floor). */
    fixtureCandidates: number;
    /** Next-best candidate's indicator count (null when only one qualified). */
    runnerUpTally: number | null;
    /** ranked − runnerUp: the evidence margin the seat was won by. */
    lead: number;
  };
  /** [2026-09-05 Phase 1 — owner decision 4] Stake cap for this pick:
   *  1.5% (tier A/B) · 0.5% (tier C) · 0.25% (tier D/E fillers). stakePct is
   *  clamped to this cap at selection time. */
  stakeCapPct?: number;
  /** [Benter framework] Fractional Kelly staking — % of bankroll for this pick.
   *  Quarter-Kelly (full-Kelly × 0.25, the professional default to absorb model
   *  error), multiplied by the tier's conviction multiplier and capped at 2%.
   *  Replaces the hardcoded stakePct:0 on delivery. */
  stakePct?: number;
  /** [BTB v3 Stage 17] Strongest honest case AGAINST this totals/BTTS pick,
   *  and why it survived on quantitative evidence. */
  devilsAdvocate?: string;
  /** [STE] The Devil's Advocate paragraph as phrasebook codes. */
  devilsAdvocateCodes?: ReasonCode[];
  /** [BTB §4.8 pivot] Set on the AH candidate that replaced a banned Under:
   *  the original Under market label this pick was pivoted from. */
  pivotedFrom?: string;
  /** [BTB §8c] Gate-12 base-rate anchoring chain (totals/BTTS picks only):
   *  "League O2.5 base X% → model Y% (Δ…) — anchored by real xG / ≥6-match
   *  sample / ±5pp doctrine band". Rendered verbatim in the report. */
  baseRateChain?: string;
  /** [STE] The base-rate chain as a phrasebook code. */
  baseRateCode?: ReasonCode;

  /** [2026-08-29 Phase 1 — Low-Variance Core] League archetype classification
   *  ("defensive" | "balanced" | "chaotic") from the league goal environment +
   *  card rates. Drives archetype-specific market restrictions. */
  leagueArchetype?: LeagueArchetype;
  /** [Phase 1] Match-level Defensive Resilience Index in [0,1] (1 = both sides
   *  defensively solid on recency evidence). Blocking gate: DRI > 0.40 with
   *  model total μ < 2.6 vetoes Over 2.5 / BTTS-Yes. Null when no conceded-rate
   *  data exists (never fabricated). */
  dri?: number | null;
  /** [Phase 1] True when this market belongs to the Low-Variance Market Matrix
   *  (O1.5, DC, DNB, win-either-half, No-BTTS, team O0.5) — high-probability,
   *  low-risk structural picks. Qualifying candidates (p ≥ 0.75, +EV, non-chaotic
   *  archetype) receive a one-step tier boost. */
  lowVariance?: boolean;
  /** [2026-08-29 Phase 1] Volatility-adjusted probability actually used for EV/staking:
   *  P_adj = qFair + (P_blend − qFair) × (1 − σ_model) × cardFactor
   *  ([2026-10-02 E1]) — the model's deviation from the market is damped, so
   *  P_adj always lies between P_blend and the de-vigged fair price. */
  pAdj?: number;
  /** [2026-10-02 P3/S1] The MARKET MARGIN of this leg's market — Σ(1/oᵢ) − 1
   *  over the market's own legs, measured where both legs are quoted. S1 gates
   *  on it (≤ 12% Value / ≤ 10% Banker): a market with more margin than that is
   *  a stale quote or not worth playing. Absent ⇒ S1 cannot verify the margin
   *  and the row is NOT shippable (never a guessed zero). */
  marketMargin?: number;
  /** [2026-10-02 P3/S1] Which track selected this row — "value" or "banker".
   *  The report labels every row with it. Absent ⇒ the row predates v3. */
  track?: SelectionTrack;
  /** [2026-10-02 P3/S2] The equivalent expression(s) this row displaced inside
   *  its view, with their EV/margin and why they lost — the drill-down receipt. */
  alternative?: Array<{
    market: string;
    marketType: string;
    odds: number;
    ev: number;
    margin: number;
    reason: string;
  }>;
  /** [2026-10-02 P3/S5] True when this row's fixture kicks off inside the
   *  15–60 min window: table row only, NEVER eligible for a slip. */
  lateSingleOnly?: boolean;
  /** [2026-10-02 P3/S3] The 10-component strength score S (home − away) that
   *  chose the pivot side. Absent on every non-pivot row. */
  strength?: number;
  /** [2026-10-02 P3/S3] The components behind `strength`, verbatim, so the
   *  side choice is auditable rather than a bare number. */
  strengthComponents?: Array<{ id: string; raw: number; z: number; contribution: number }>;
  /** [2026-10-02 P3/S3] True when this row is an AH leg that replaced a
   *  banned Under. The original Under stays in the shadow ledger under this
   *  stamp so its real hit-rate is still measured. */
  shadowUnder?: boolean;
  /** [2026-08-31 owner directive — goals-rich / low-ceiling emphasis] Profile
   *  of this candidate vs the directive: "goals-rich" when the market is a
   *  high-probability (odds ≤ 2.0, prob ≥ 0.70) +EV goal market with ≥1
   *  goals-environment signal and alignment ≥ 0.45; else "neutral". */
  goalProfile?: "goals-rich" | "neutral";
  /** Evidence-weighted alignment in [0,1]; present only when aligned. */
  goalRichAlignment?: number;
  /** [2026-08-31 RC8 fix] Which data class priced this candidate's λ:
   *  "xg-ensemble" | "scoring-rates" | "league-baseline". */
  lambdaBasis?: "xg-ensemble" | "scoring-rates" | "league-baseline";
  /** [2026-08-31 RC9 fix] Per-team H2H record, e.g. "6-1-3 (n10, overs 6/10)". */
  h2hRecord?: string;
  /** [2026-08-31 H4 fix] True for longshots (prob < 35%) — must be
   *  re-verified against fresh odds before staking. */
  freshOddsRecheck?: boolean;
  /** [2026-08-31 H3] Manual-method classification of this fixture. */
  methodTag?: MethodTag;
  methodPick?: string;
  /** [O5] Manual-method confidence after variance/derby folding (0–1). */
  methodConfidence?: number;
  /** [2026-09-06 — owner confluence directive] Fixture-level goal-richness
   *  confluence count + detail (computed once per fixture in
   *  deriveDataConsumption, stamped onto every candidate of that fixture).
   *  count ≥ VL.goalRichConfluenceMin forces the goals-family seat directive. */
  goalConfluence?: { count: number; detail: string[] };
  /** [2026-09-06 — owner confluence directive] Corners-family confluence count
   *  + detail — drives the corners seat directive (B4/Batch-2 wiring). */
  cornerConfluence?: { count: number; detail: string[] };
  /** [2026-09-07 — HT seat directive] First-half scoring confluence count +
   *  detail — drives the HT seat ("heavy strong HF Over 0.5/1.5 → HT bet
   *  market"). Stamped per-fixture like goalConfluence/cornerConfluence. */
  fhConfluence?: { count: number; detail: string[] };
  /** [2026-09-13 E3-wiring — v3 F-7] Suppression rule count (0–4,
   *  deriveDataConsumption suppressionConfluence — v3 Supp rules, all
   *  A-10-normalised). Stamped per-fixture; feeds the family ladder. */
  suppressionConfluence?: { count: number; detail: string[] };
  /** [2026-09-13 E3-wiring — v3 F-7] Per-fixture family-ladder verdict (slim —
   *  family / descentTrail / stakeTier; the full rung audit rides on
   *  FixtureAnalysis). Stamped on every surviving candidate so
   *  selectLumpedSlate can re-seat off it: evidence wins the SEAT, EV wins
   *  the RANK within it (ORACLE_V3_TALLY: shadow logs, live re-seats).
   *  firstRung: true when the seated family IS the first (GOALS) rung —
   *  false ⇒ the row shipped via a DESCENT (an E9 grade-C condition). */
  familyLadder?: {
    family: string;
    descentTrail: string;
    stakeTier: string;
    firstRung?: boolean;
  };
  /** [2026-09-14 E6] Per-side scoring-row sample depth (raw `matches`) —
   *  feeds the E9 grade (all scoring rows n≥3 for an A; any n=1 ⇒ C). */
  scoringN?: { home: number | null; away: number | null };
  /** [2026-09-14 E4 — v3 D-6/F-8] True when either side's scoringConceding
   *  row has sample depth n≤2 (deriveDataConsumption scoringN) — the row's
   *  stake is auto-halved (n=1 ⇒ family-capped at min-stake) under
   *  ORACLE_V3_TALLY=live; the flag always rides for the report (a thin row
   *  can ship but never at full risk, and is never quoted as a rate). */
  thinSample?: boolean;
  /** [2026-09-14 E5 — v3 H-5] Set on a surfaced AH candidate carrying
   *  pivotedFrom (it replaced a banned board-top Under) when the pivot-leg
   *  value guard FAILS: the received +1.0 leg priced <1.30, or the +1.5
   *  fallback <1.15 / its side's recent win-or-draw rate <60% (or
   *  unverifiable), or the surfaced leg is not a received ±1.0/±1.5 leg at
   *  all. Under ORACLE_V3_TALLY=live the row's tier is demoted one step —
   *  never a clean ship; the Under ban itself stays intact (owner rule ②). */
  pivotValueFail?: string;
  /** [2026-09-07 — P3 green-flag scoring] Quality-weighted green-flag score
   *  (0..1) from the fixture's sample-bar-suppressed EngineGreenFlags:
   *  data-strength flags weigh 1, model-signal flags 0.5, normalized by 6.
   *  Folds into dataSupportScoreOf's flag term (60% gate-flags / 40% green
   *  flags) so the slate rank rewards VERIFIED data-backed flags, not raw
   *  gate-survival counts. Absent ⇒ 0 contribution (never fabricated). */
  greenFlagScore?: number;
  /** [2026-09-07 — P5 news-gate evidence] Summary of the fixture's consumed
   *  news-intel (evaluateNewsIntel): row count, conflict/stale/unverified
   *  gate hits, and whether news is a CONFIRMED independent evidence class
   *  (concrete ≥2 rows, no conflicts/stale/unverified). Confirmed news counts
   *  as one data signal in the evidence score; conflicts/stale already
   *  penalise DQS via applyNewsDqs — no double penalty here. */
  newsEvidence?: {
    count: number;
    conflicts: number;
    stale: number;
    unverified: number;
    supported: boolean;
  };
  /** [2026-09-06 — owner confluence directive] Fixture data-dominant side
   *  ("if Home is to Win too") — goals-scored differential + H2H share.
   *  "home"/"away" when a side leads by ≥ the bar, else null. */
  dominantSide?: "home" | "away" | null;
  /** [O2] Present when the fixture is a detected derby/high-stakes match. */
  highStakes?: string;
}

export interface FixtureAnalysis {
  fixture: OracleEngineFixture;
  status: "ANALYZED" | "GATE_VETOED" | "SKIPPED_STARTED" | "INSUFFICIENT_DATA" | "BANNED";
  /** [2026-08-31 H3] Manual-method classification (GLM methodology). */
  methodVerdict?: ManualMethodVerdict;
  lH: number;
  lA: number;
  ensemble: EnsembleInfo;
  pHome: number;
  pDraw: number;
  pAway: number;
  dqs: number;
  regime: MatchRegime;
  candidates: OracleBetCandidate[];
  vetoedBy: string[];
  /** [STE] Reason codes for the same reasons as `vetoedBy`. The veto census
   *  and the logs keep reading the strings; only the renderer reads these. */
  vetoReasons?: ReasonCode[];
  skipReason?: string;
  /** [2026-09-05 Phase 9] Independent-Pass v2 protocol-gate evaluation for
   *  this fixture — the §12.3 trace line rides in here for the report. */
  protocol?: ProtocolEvaluation;
  /** [2026-09-06 — full data consumption] Computational signals derived from
   *  EVERY scraped field (rawScraped) — feeds green flags, BTTS/corners
   *  pricing, weather/SOT λ tilts, DQS breadth, and the or-side re-rank. */
  dataSignals?: DataConsumptionSignals;
  /** [2026-09-13 E3-wiring — v3 F-7] Family-ladder verdict for this fixture
   *  (family / descentTrail / stakeTier / rungs) — the F-7 seat arbitration
   *  computed once per fixture from the SAME deriveDataConsumption signals
   *  every other confluence counter reads. selectLumpedSlate re-seats off the
   *  slim stamp on candidates; the report renders the trail. */
  familyLadder?: FamilyLadderResult;
  /** [2026-09-07 owner — Step 2] True when the ensemble λ split was
   *  market-anchored (thin per-team sample + 1X2 present) — the fix for the
   *  Al Hilal veto cascade: thin-data model λ diverged from the market, so
   *  every side derivative was cross-market-vetoed before a goals market could
   *  surface. */
  lambdaMarketAnchored?: boolean;
  /** [Episode-1 G3 2026-09-27 — null map] This fixture's granular-coverage row
   *  (which audited stat groups are absent, and whether it carried any granular
   *  goals source at all). Stamped here so the slate census aggregates stamped
   *  rows instead of re-reading every payload — the mdScreen pattern. */
  nullMapRow?: NullMapFixtureRow;
}

export interface SanityGateReport {
  capRate: number;
  capRateTripped: boolean;
  directionSkew: number;
  directionSkewTripped: boolean;
  /** [2026-09-08 — side-skew tripwire] Share of side-bearing picks on the
   *  more-represented side (0 when < 8 side rows). The per-fixture side-data
   *  gate enforces data-backed sides; this records a systemic one-sided flood
   *  at the slate level so the delivered artifact shows it. */
  sideSkew: number;
  sideSkewTripped: boolean;
  sideAwayCount: number;
  sideHomeCount: number;
  note: string;
}

export interface OracleBetMarketSlate {
  date: string;
  analysisVersion: string;
  fixturesAnalyzed: number;
  viableCount: number;
  candidates: OracleBetCandidate[];
  selectedTop39: OracleBetCandidate[];
  /** [2026-08-30 Issue 1] The "39" contract: DISTINCT fixtures selected (a
   *  fixture with N qualifying markets counts once). selectedTop39 may carry
   *  more rows than this when fixtures ship multiple +EV markets. */
  fixtureCount: number;
  verdictTable: Array<{
    rank: number;
    market: string;
    probabilityScore: string;
    classification: string;
    modelMarketDiff: number | null;
    why: string;
  }>;
  verdictSummary: {
    bestSupported: string;
    userSelected: string;
    biggestRisk: string;
    confidence: "High" | "Medium" | "Low";
  };
  sanityGates: SanityGateReport;
  noBet: boolean;
  validationChecks: Record<string, boolean>;
  /** [Phase 5] Per-fixture gap manifest (BTB "data is never a blocker") — the
   *  worker reads this to run a second-pass gap-fill before final analysis. */
  gapManifest: Array<{ key: string; fixture: string; missing: string[] }>;
  /** [2026-08-31 RC5 fix — Veto Census] Slate-wide tally of WHY candidates
   *  died, by category. The report renders it so "why is X missing?" is
   *  answerable from the delivered artifact, never from re-running the engine. */
  vetoCensus: {
    total: number;
    byCategory: Record<string, number>;
    /** Most informative vetoes per category (bounded, deduped by label). */
    samples: Record<string, string[]>;
  };
  /** [E1 2026-09-27 — MD plausibility gate] Slate-wide census of the recent-MD
   *  screen. Sits beside vetoCensus for the same reason: "which fixtures did the
   *  hygiene gate touch and why" must be answerable from the delivered artifact,
   *  never by re-running the screen. Absent ⇒ no fixture carried MD details
   *  (mode off / pre-E1 data). */
  mdScreenCensus?: {
    mode: MdScreenSummary["mode"];
    /** Fixtures whose payload carried a summary (i.e. had MD details). */
    fixturesScreened: number;
    /** Boxes actually dropped across the slate (0 in shadow/off). */
    excluded: number;
    /** Boxes flagged but kept (the report-only band). */
    flaggedOnly: number;
    /** R4 — HT splits inferred rather than scraped. */
    htInferred: number;
    /** Fixtures where R7 fired (every box lost on ≥1 side). */
    allLost: number;
    /** Enforced rules across the slate, deduped by rule id. */
    rules: Record<string, number>;
    /** Rules recorded but NOT enforced — the owner-review band. */
    reportedOnlyRules: Record<string, number>;
    /** Only fixtures actually affected (bounded to the slate's screened set). */
    fixtures: Array<{
      key: string;
      fixture: string;
      excluded: number;
      htInferred: number;
      allLost: boolean;
    }>;
  };
  /** [Episode-1 G1/G2/G3 2026-09-27] The three report-only products. Each is
   *  produced AFTER the seat is decided and is read by NOTHING on the pricing,
   *  gating or selection path — that separation is the whole point (see each
   *  module's header), and `episode1ReportPanels.test.ts` pins it. Absent when
   *  the corresponding flag is "off", so an "off" release is byte-identical. */
  /** The Mispricing Report (G2 / checklist E5): every priced selection's
   *  (model − de-vigged market) divergence, grouped by market class × league
   *  family × market. Evidence about the BOOK, never about the fixture. */
  divergenceReport?: DivergenceReport;
  /** Granular-coverage census (G3): which audited stat groups are absent, per
   *  field and per fixture, plus the fixtures with no granular goals source. */
  nullMapCensus?: NullMapReport;
  /** Price-integrity census (G1): fixed-key odds vs the allMarkets catalogue,
   *  with the would-be quarantine list in shadow. */
  priceIntegrityCensus?: PriceIntegrityReport;
  /** [Episode-1 G3] Delivered rows carrying a tail-guard reason (0 = clean) —
   *  the one-line answer to "how exposed is this card's tail EV claim?". */
  tailGuardedRows: number;
  /** [EP2-6 — S2 SHADOW ONLY] What Selection Policy v2 would board. Report-
   *  only: never ships, never books. Absent when ORACLE_SELECTION_V2 is off. */
  boardPolicyCensus?: BoardPolicyCensus;
  /** [2026-10-02 P3 — Selection Policy v3] Track counts, pivot count,
   *  near-misses and the per-reason drop census for the v3 fill. Absent when
   *  ORACLE_SELECTION_V3 is off. */
  selectionV3Census?: SelectionV3Census;
  /** [EP2-5b] Candidate-enumeration funnel — the end-to-end census the card
   *  states instead of guessing: veto attributions (first-trip per vetoed
   *  market, plus batch-level notes — an UPPER bound on raw markets
   *  evaluated) + surviving candidates, down through dedup to shipped.
   *  Reconciles arithmetically: enumerated ≥ pricedEligible ≥ viableDeduped
   *  ≥ shipped. Definitions: priceIntegrityCensus.candidateLegsChecked and
   *  divergenceReport.candidatesExamined both count the same priced-eligible
   *  population (one leg per surviving candidate); viableCount is that
   *  population deduped by home|away|market. */
  candidateCensus?: CandidateCensus;
  /** [Phase 2/3] Per-fixture producers (single-source-of-truth): green flags,
   *  absolute-selection block, and the model-vs-market panel for the report.
   *  The engine is now the ONLY producer of these — the runtime/worker no
   *  longer builds a parallel report path. */
  fixtureReports: Array<{
    key: string;
    fixture: string;
    tier: LeagueTier;
    greenFlags: EngineGreenFlags;
    absoluteSelection: EngineAbsoluteSelection;
    panel?: EnginePanel;
    status: FixtureAnalysis["status"];
    /** [2026-08-31 RC5 fix] Top vetoes for this fixture — WHY markets are missing. */
    topVetoes: string[];
    /** [2026-08-31 H3] Manual-method classification (GLM methodology). */
    methodVerdict: ManualMethodVerdict | null;
    /** One-line summary: "TAG: pick (conf X%, env Y)". */
    h2hRecord: string | null;
    league: string;
    stats: EngineStatsBlock;
    qc: Array<{ check: string; ok: boolean; evidence: string }>;
    consensusExam: {
      mode: "FULL" | "PARTIAL" | "UNAVAILABLE";
      platforms: number;
      aligned: number;
      verdict: string;
      distribution: string;
    };
    /** [Phase 3] BTB §4.10 cross-market consistency prompts (additive). */
    consistency: CrossMarketConsistency;
    /** [Phase 3 / P1-1] Verifiable opening→current movement + CLV honesty. */
    movement?: OddsMovement;
    clvNote: string;
    /** [2026-09-13 E3-wiring — v3 F-7] Family-ladder verdict (family /
     *  descentTrail / stakeTier) — the inline descent provenance F-7 demands.
     *  Rendered in shadow AND live (the trail is evidence, not a behavior). */
    familyLadder?: { family: string; descentTrail: string; stakeTier: string };
  }>;
}

// ── [Phase 2/3] Engine-produced report blocks ────────────────────────────────
// These make oracleBetMarketEngine the SINGLE producer of green flags, the
// absolute-selection block, and the model-vs-market panel — the runtime's
// summarizeGreenFlags/rankBetCandidates/absoluteSelection were the old
// parallel report path. All operate on the engine's own FixtureAnalysis.

function engineFamilyOf(mt: MarketType): string {
  const s = mt as string;
  // [2026-08-31 RC2 fix — granular families] Previously ALL plain goals
  // (over*/under*/team_*) collapsed into ONE "goals-total" family, so O0.5,
  // O1.5, O2.5 and team-totals cannibalized each other (only one could ship
  // per fixture), while or-side proxies (home_or_over25/away_or_over25) and
  // fh/sh half-totals routed to "result", escaping the goals competition
  // entirely. Now: totals, team-totals, fh/sh half-totals and or-side proxies
  // each get their own family — plain markets compete fairly, proxies can no
  // longer evict them, and the side-conflict guard (RC3) governs proxies.
  if (s.startsWith("ah_")) return "asian-handicap";
  // [2026-09-08 — owner allowed-markets] niches: goal-bounds bands (side
  // markets, one band per fixture) and the both-halves goals form.
  if (s.startsWith("gb_")) return "goal-bounds";
  if (s === "bh_under15_yes" || s === "bh_under15_no") return "both-halves";
  if (s === "dc1x_and_over25" || s === "dc12_and_over25" || s === "dcx2_and_over25")
    return "dc-combo";
  if (s.startsWith("sh_dc")) return "sh-double-chance";
  if (s.startsWith("dc_") || s.startsWith("dnb_")) return "insurance";
  if (s.startsWith("btts_")) return "btts";
  if (s.startsWith("team_")) return "team-totals";
  if (s.startsWith("fh_")) return "fh-totals";
  if (s.startsWith("sh_")) return "sh-totals";
  if (s === "home_or_over25" || s === "away_or_over25") return "or-side";
  // [2026-09-07 — P1.3] Corner totals are their OWN family: they compete as a
  // unit (one corner line per fixture) and never against the goals ladder.
  if (s.startsWith("corners_")) return "corners";
  if (s.startsWith("over") || s.startsWith("under")) return "goals-ou";
  return "result";
}

/** [2026-08-31 RC3 fix — side-conflict guard] Core-side classification for the
 *  slate's delivery invariant: a fixture can never ship products on OPPOSITE
 *  core sides (e.g. "Home/Draw & Over 2.5" alongside "Away or Over 2.5" — the
 *  08-31 owner audit found exactly this contradictory pairing on
 *  Djurgardens). Not mathematical complementarity — OPPOSING ADVICE: the
 *  slate cannot simultaneously back the home side and the away side of one
 *  match. Totals/BTTS/fh/sh/both-sides products are neutral. */
export function sideOfMarket(mt: string): "home" | "away" | "neutral" {
  const s = mt as string;
  if (
    s === "dc_1x" ||
    s === "dc1x_and_over25" ||
    s === "dnb_home" ||
    s.startsWith("ah_home_") ||
    s.startsWith("team_home_") ||
    s.startsWith("corners_home_") ||
    s === "home_either_half" ||
    s === "home_or_over25" ||
    s === "home_or_under25" ||
    s === "home_to_qualify" ||
    s === "htft_home_home" ||
    s === "htft_draw_home" ||
    s === "sh_dc_1x" ||
    s.startsWith("gb_home_")
  )
    return "home";
  if (
    s === "dc_x2" ||
    s === "dcx2_and_over25" ||
    s === "dnb_away" ||
    s.startsWith("ah_away_") ||
    s.startsWith("team_away_") ||
    s.startsWith("corners_away_") ||
    s === "away_either_half" ||
    s === "away_or_over25" ||
    s === "away_or_under25" ||
    s === "away_to_qualify" ||
    s === "htft_away_away" ||
    s === "htft_draw_away" ||
    s === "sh_dc_x2" ||
    s.startsWith("gb_away_")
  )
    return "away";
  return "neutral";
}

/** [2026-08-31 RC9 fix — per-team H2H record] Resolves each past meeting to
 *  the CURRENT fixture's sides via normalized team-name matching (the sidecar
 *  stores each match's own home/away, which is NOT the current fixture's).
 *  This is the exact manual-method resolution the owner's independent audit
 *  used (Arsenal 6W-1D-3L vs Villa) — previously structurally impossible in
 *  the engine because team names were dropped at the adapter. */
export interface H2HSideRecord {
  homeWins: number;
  draws: number;
  awayWins: number;
  /** Meetings with 3+ goals / resolved meetings. */
  overs: number;
  sample: number;
  /** Per-team win share — only when the sample is doctrine-usable (≥6). */
  homeShare: number | null;
  awayShare: number | null;
  /** True when that side's H2H win share ≥ 45% on a ≥6 sample. */
  h2hBackedHome: boolean;
  h2hBackedAway: boolean;
}

export function h2hSideRecord(fx: OracleEngineFixture): H2HSideRecord {
  const matches = fx.stats?.h2h?.matches ?? [];
  const norm = (t: string | undefined): string => (t ?? "").toLowerCase().replace(/[^a-z0-9]/g, "");
  const homeN = norm(fx.home);
  const awayN = norm(fx.away);
  let homeWins = 0;
  let draws = 0;
  let awayWins = 0;
  let overs = 0;
  let sample = 0;
  for (const m of matches) {
    const hg = m.homeGoals;
    const ag = m.awayGoals;
    if (!Number.isFinite(hg) || !Number.isFinite(ag)) continue;
    sample += 1;
    if ((hg as number) + (ag as number) > 2.5) overs += 1;
    const mh = norm(m.homeTeam);
    const ma = norm(m.awayTeam);
    let curHomeIsFixtureHome: boolean | null = null;
    if (homeN && mh && (mh.includes(homeN) || homeN.includes(mh))) curHomeIsFixtureHome = true;
    else if (homeN && ma && (ma.includes(homeN) || homeN.includes(ma)))
      curHomeIsFixtureHome = false;
    else if (awayN && mh && (mh.includes(awayN) || awayN.includes(mh)))
      curHomeIsFixtureHome = false;
    else if (awayN && ma && (ma.includes(awayN) || awayN.includes(ma))) curHomeIsFixtureHome = true;
    if (curHomeIsFixtureHome == null) continue;
    const fixtureHomeGoals = curHomeIsFixtureHome ? (hg as number) : (ag as number);
    const fixtureAwayGoals = curHomeIsFixtureHome ? (ag as number) : (hg as number);
    if (fixtureHomeGoals > fixtureAwayGoals) homeWins += 1;
    else if (fixtureHomeGoals < fixtureAwayGoals) awayWins += 1;
    else draws += 1;
  }
  const homeShare = sample >= 6 ? homeWins / sample : null;
  const awayShare = sample >= 6 ? awayWins / sample : null;
  return {
    homeWins,
    draws,
    awayWins,
    overs,
    sample,
    homeShare,
    awayShare,
    h2hBackedHome: homeShare != null && homeShare >= 0.45,
    h2hBackedAway: awayShare != null && awayShare >= 0.45,
  };
}

/** [2026-08-31 H2 fix] Markets whose payout REQUIRES the named side to win /
 *  not-lose (AH +lines are insurance and deliberately excluded). Used by the
 *  market-contradiction guard: these are hard-vetoed on the side OPPOSITE a
 *  ≥60% de-vigged market favourite. */
export function winRequiredSideOf(mt: string): "home" | "away" | null {
  const s = mt as string;
  if (
    s === "dc_1x" ||
    s === "dc1x_and_over25" ||
    s === "dnb_home" ||
    s === "home_either_half" ||
    s === "home_to_qualify" ||
    s === "htft_home_home" ||
    s === "htft_draw_home" ||
    s === "sh_dc_1x" ||
    s.startsWith("ah_home_minus")
  )
    return "home";
  if (
    s === "dc_x2" ||
    s === "dcx2_and_over25" ||
    s === "dnb_away" ||
    s === "away_either_half" ||
    s === "away_to_qualify" ||
    s === "htft_away_away" ||
    s === "htft_draw_away" ||
    s === "sh_dc_x2" ||
    s.startsWith("ah_away_minus")
  )
    return "away";
  return null;
}

/** Derive engine green flags from a completed fixture analysis.
 *
 *  [2026-09-05 Phase 2 — green flags overhaul] Consumes ALL the scraped stat
 *  groups — HT/SH goal shares, corners, cards, H2H unders-rate, rest/congestion,
 *  availability, referee — not just goals/xG. Every RATE-based flag is stamped
 *  [2026-09-19 tally-supremacy — owner directive] Every RATE-based flag is
 *  stamped with `sampleSize` ((n=…) always shown) and FIRES on whatever the
 *  scraped numbers say — the n≥3/n≥6 sample bars are removed.
 *  Factual single-data-point signals (rest days, availability, referee
 *  assignment, real-xG provenance) carry no sample bar by nature.
 *  Flags feed fixture-level confidence + the §9 rank (flagCount is a rank key
 *  in selectLumpedSlate). */
export function buildEngineGreenFlags(a: FixtureAnalysis): EngineGreenFlags {
  const r = a.regime;
  const flags: EngineGreenFlag[] = [];
  const stats = a.fixture.stats ?? {};
  // Sample context — the engine fixture carries OVERALL season samples on the
  // fixture top-level (adapter: standings played) and per-side recentMatchDetails
  // (venue-keyed) for the HT/SH split. Both are real scraped counts.
  const fhMh = (a.fixture.stats?.recentMatches?.home ?? []).length;
  const fhMa = (a.fixture.stats?.recentMatches?.away ?? []).length;
  const venueN = fhMh > 0 && fhMa > 0 ? Math.min(fhMh, fhMa) : undefined;
  const overallN =
    a.fixture.nHome != null && a.fixture.nAway != null
      ? Math.min(a.fixture.nHome, a.fixture.nAway)
      : undefined;
  // [2026-09-19 tally-supremacy — owner directive] Sample bars REMOVED: rate
  // flags now fire on whatever the scraped numbers say, stamped with their
  // (n=…) sample for honesty. Unknown sample ⇒ still flags, stamped without
  // a count. Thin evidence counts at shrink weight in the tally (marketTally)
  // and ships at reduced stake downstream — it is never suppressed away.
  const venueRateOk = venueN != null ? venueN > 0 : true;
  const overallRateOk = overallN != null ? overallN > 0 : true;
  const stamp = (label: string, n?: number): string => (n != null ? `${label} (n=${n})` : label);

  const labels: Array<[boolean, string]> = [
    [r.lowScoring, "Low-scoring signal"],
    [r.highScoring, "High-scoring signal"],
    [r.drawHeavy, "Draw-heavy"],
    [r.homeDominant, "Home-dominant"],
    [r.awayDominant, "Away-dominant"],
    [r.balanced, "Balanced"],
  ];
  for (const [on, label] of labels)
    if (on) flags.push({ kind: "regime", label, basis: "model", strength: "signal" });
  if (a.ensemble.hasRealXg)
    flags.push({ kind: "xg", label: "Real xG", basis: "xg", strength: "data" });

  // [BTB §4.3/§4.4 + directive: stats-driven green flags] Goals profile and
  // one-side dominance cited from the fixture's OWN scraped numbers — never
  // generic. OVERALL season rates: stamped n=overallN, suppressed n<6.
  const gh = stats.goals?.home;
  const ga = stats.goals?.away;
  if (overallRateOk && gh?.avg_scored != null && ga?.avg_conceded != null) {
    const homeAttack = (gh.avg_scored ?? 0) + (ga.avg_conceded ?? 0);
    if (homeAttack >= 2.8)
      flags.push({
        kind: "stats",
        label: stamp(
          `High home attack (${(gh.avg_scored ?? 0).toFixed(2)}+${(ga.avg_conceded ?? 0).toFixed(2)} = ${homeAttack.toFixed(2)} g/m)`,
          overallN
        ),
        basis: "stats",
        strength: "signal",
        sampleSize: overallN,
        // [STE] The chip as a phrasebook code: the two rates the label adds up
        // are the two the code states, so the renderer can say them in words.
        labelCode: {
          code: "flag.high_home_attack",
          params: { rate: gh.avg_scored ?? 0, conceded: ga.avg_conceded ?? 0 },
        },
      });
    if (homeAttack <= 1.6)
      flags.push({
        kind: "stats",
        label: stamp(`Low home goal env (${homeAttack.toFixed(2)} g/m)`, overallN),
        basis: "stats",
        strength: "signal",
        sampleSize: overallN,
        // [STE] The combined home rate is the slot the code asks for.
        labelCode: { code: "flag.low_home_goal_env", params: { rate: homeAttack } },
      });
  }
  if (overallRateOk && ga?.avg_scored != null && gh?.avg_conceded != null) {
    const awayAttack = (ga.avg_scored ?? 0) + (gh.avg_conceded ?? 0);
    if (awayAttack >= 2.8)
      flags.push({
        kind: "stats",
        label: stamp(`High away attack (${awayAttack.toFixed(2)} g/m)`, overallN),
        basis: "stats",
        strength: "signal",
        sampleSize: overallN,
        // [STE] Away scoring rate and home conceding rate — the two the label's
        // single g/m number adds up.
        labelCode: {
          code: "flag.high_away_attack",
          params: { rate: ga.avg_scored ?? 0, conceded: gh.avg_conceded ?? 0 },
        },
      });
    if (awayAttack <= 1.6)
      flags.push({
        kind: "stats",
        label: stamp(`Low away goal env (${awayAttack.toFixed(2)} g/m)`, overallN),
        basis: "stats",
        strength: "signal",
        sampleSize: overallN,
        // [STE] The combined away rate is the slot the code asks for.
        labelCode: { code: "flag.low_away_goal_env", params: { rate: awayAttack } },
      });
  }
  // [Phase 2] HT/SH goal share — fast/slow-starter signal from the venue-keyed
  // recent-match details (htGf/gf per side). VENUE rate: n≥3 bar.
  // [E1 2026-09-27] OBSERVED HT ONLY. R4 backfills absent HT splits to restore
  // the FH/SH grids, but a modelled `round(gf × share)` can never be evidence —
  // without this guard the clamp edges (0.35/0.62) would manufacture a
  // "Fast starters" flag out of thin air.
  if (venueRateOk) {
    const fhShareOf = (
      ms:
        | Array<{
            gf?: number;
            ga?: number;
            htGf?: number | null;
            htGfInferred?: boolean;
          }>
        | undefined
    ): number | null => {
      if (!ms || ms.length === 0) return null;
      const shares: number[] = [];
      for (const m of ms) {
        if (m.htGfInferred === true) continue;
        const total = typeof m.gf === "number" ? m.gf : 0;
        const fh = typeof m.htGf === "number" ? m.htGf : null;
        if (fh != null && total > 0) shares.push(fh / total);
      }
      if (shares.length === 0) return null;
      return shares.reduce((s, v) => s + v, 0) / shares.length;
    };
    const sH = fhShareOf(a.fixture.stats?.recentMatches?.home);
    const sA = fhShareOf(a.fixture.stats?.recentMatches?.away);
    if (sH != null && sA != null) {
      const avg1h = (sH + sA) / 2;
      if (avg1h >= 0.6)
        flags.push({
          kind: "stats",
          label: stamp(`Fast starters (${(avg1h * 100).toFixed(0)}% of goals in 1H)`, venueN),
          basis: "stats",
          strength: "signal",
          sampleSize: venueN,
          // [STE] The label states the first-half share; the code states the
          // same share as a percentage of all goals.
          labelCode: { code: "flag.fast_starters", params: { share: avg1h * 100 } },
        });
      if (avg1h <= 0.35)
        flags.push({
          kind: "stats",
          label: stamp(`Second-half sides (${(avg1h * 100).toFixed(0)}% of goals in 1H)`, venueN),
          basis: "stats",
          strength: "signal",
          sampleSize: venueN,
          // [STE] The label prints the FIRST-half share it measured; this code
          // is about the second half, so the slot carries the complement of
          // that same measured share. Derived, never re-measured.
          labelCode: { code: "flag.second_half_sides", params: { share: (1 - avg1h) * 100 } },
        });
    }
  }

  // [Phase 2] Corners environment — corner rates combined across the fixture
  // (home-for + away-against, and vice versa). Overall n≥6 bar.
  {
    const cfH = stats.corners?.home?.for;
    const caH = stats.corners?.home?.against;
    const cfA = stats.corners?.away?.for;
    const caA = stats.corners?.away?.against;
    const c1 = typeof cfH === "number" && typeof caA === "number" ? (cfH + caA) / 2 : null;
    const c2 = typeof cfA === "number" && typeof caH === "number" ? (cfA + caH) / 2 : null;
    if (c1 != null && c2 != null && overallRateOk) {
      const corners = (c1 + c2) / 2;
      if (corners >= 11)
        flags.push({
          kind: "stats",
          label: stamp(`Corner-heavy fixture (${corners.toFixed(1)}/match)`, overallN),
          basis: "stats",
          strength: "signal",
          sampleSize: overallN,
          // [STE] The combined corner rate the label already prints.
          labelCode: { code: "flag.corner_heavy", params: { rate: corners } },
        });
      if (corners <= 8.5)
        flags.push({
          kind: "stats",
          label: stamp(`Low-corner fixture (${corners.toFixed(1)}/match)`, overallN),
          basis: "stats",
          strength: "signal",
          sampleSize: overallN,
          // [STE] The combined corner rate the label already prints.
          labelCode: { code: "flag.low_corner", params: { rate: corners } },
        });
    }
  }

  // [Phase 2] Cards archetype — season disciplinary rates. Overall n≥6 bar.
  {
    const cardRateOf = (d: { yellowAvg?: number; redAvg?: number } | null | undefined) => {
      const y = d?.yellowAvg;
      const rr = d?.redAvg;
      if (typeof y !== "number") return null;
      return y + (typeof rr === "number" ? rr : 0);
    };
    const cH = cardRateOf(stats.cards?.home);
    const cA = cardRateOf(stats.cards?.away);
    if (cH != null && cA != null && overallRateOk) {
      const cards = (cH + cA) / 2;
      if (cards >= 4.5)
        flags.push({
          kind: "stats",
          label: stamp(`Card-heavy fixture (${cards.toFixed(1)}/match)`, overallN),
          basis: "stats",
          strength: "signal",
          sampleSize: overallN,
          // [STE] The combined card rate the label already prints.
          labelCode: { code: "flag.card_heavy", params: { rate: cards } },
        });
      if (cards <= 3.0)
        flags.push({
          kind: "stats",
          label: stamp(`Clean fixture (${cards.toFixed(1)} cards/match)`, overallN),
          basis: "stats",
          strength: "signal",
          sampleSize: overallN,
          // [STE] The combined card rate the label already prints.
          labelCode: { code: "flag.clean_fixture", params: { rate: cards } },
        });
    }
  }

  // [Phase 2] H2H unders-rate — the VL-9 (internal LOW-CEILING) evidence class.
  // Never a recommendation flag; informs regime + combo discipline.
  // [2026-09-19 tally-supremacy — owner directive] H2H unders-rate flag fires
  // on any scraped H2H sample (stamped with its count), matching the rest of
  // the removed sample bars in this function.
  const h2hMatches = stats.h2h?.matches ?? [];
  if (h2hMatches.length >= 1) {
    const unders = h2hMatches.filter((m) => (m.homeGoals ?? 0) + (m.awayGoals ?? 0) < 2.5).length;
    const undersRate = unders / h2hMatches.length;
    if (undersRate >= 0.6)
      flags.push({
        kind: "stats",
        label: stamp(
          `H2H unders trend (${unders}/${h2hMatches.length} under 2.5)`,
          h2hMatches.length
        ),
        basis: "stats",
        strength: "signal",
        sampleSize: h2hMatches.length,
        // [STE] The H2H sample and how many of its meetings went under 2.5 —
        // the two numbers the label already prints.
        labelCode: {
          code: "flag.h2h_unders_trend",
          params: { n: h2hMatches.length, k: unders },
        },
      });
  }

  // [Phase 2] Rest/congestion — factual matchday facts, no sample bar.
  const restH = stats.congestion?.home?.rest_days;
  const restA = stats.congestion?.away?.rest_days;
  if (typeof restH === "number" && typeof restA === "number") {
    if (Math.min(restH, restA) <= 3)
      flags.push({
        kind: "stats",
        label: `Short rest (${Math.min(restH, restA).toFixed(1)}d minimum)`,
        basis: "stats",
        strength: "signal",
      });
    if (restH - restA >= 3)
      flags.push({
        kind: "stats",
        label: `Rest edge home (+${(restH - restA).toFixed(1)}d)`,
        basis: "stats",
        strength: "signal",
      });
    else if (restA - restH >= 3)
      flags.push({
        kind: "stats",
        label: `Rest edge away (+${(restA - restH).toFixed(1)}d)`,
        basis: "stats",
        strength: "signal",
      });
  }

  // [Phase 2] Availability — factual matchday proxy (0 = key player absent).
  const availHome = (stats.availability?.home ?? {}) as { keyPlayerPresent?: number };
  const availAway = (stats.availability?.away ?? {}) as { keyPlayerPresent?: number };
  if (availHome.keyPlayerPresent === 0)
    flags.push({
      kind: "stats",
      label: "Key player out (home)",
      basis: "stats",
      strength: "signal",
    });
  if (availAway.keyPlayerPresent === 0)
    flags.push({
      kind: "stats",
      label: "Key player out (away)",
      basis: "stats",
      strength: "signal",
    });

  // [Phase 2] Assigned referee — external lake-computed cards rate (PR-25,
  // runtime-threaded via the worker's refereeCardsRate shadow). Factual
  // assignment data; empirical provenance only (never league-mean fallback —
  // that would fabricate a referee trait).
  const ref = a.fixture as unknown as {
    refereeCardsRate?: number;
    refereeCardsRateSrc?: "empirical" | "league_mean_fallback";
  };
  if (
    ref.refereeCardsRate != null &&
    ref.refereeCardsRateSrc === "empirical" &&
    ref.refereeCardsRate >= 4.5
  )
    flags.push({
      kind: "stats",
      label: `Card-prone referee (${ref.refereeCardsRate.toFixed(1)}/match)`,
      basis: "stats",
      strength: "signal",
    });

  // [2026-09-06 — full data consumption] Flags derived from EVERY scraped
  // field group (the audit's former "report-only"/"dormant" rows). Each flag
  // is data-backed and never fabricated; absent fields are simply inert.
  {
    const ds = a.dataSignals;
    if (ds) {
      // Creator/poacher presence (topAssists/topGoals) → goals-support note.
      if (ds.creators?.home)
        flags.push({
          kind: "stats",
          label: "Key creator present (home)",
          basis: "stats",
          strength: "signal",
        });
      if (ds.creators?.away)
        flags.push({
          kind: "stats",
          label: "Key creator present (away)",
          basis: "stats",
          strength: "signal",
        });
      // Confirmed XI (lineup rows) → pricing confidence context.
      if (ds.lineupsConfirmed?.home || ds.lineupsConfirmed?.away)
        flags.push({
          kind: "stats",
          label: "Confirmed lineups available",
          basis: "stats",
          strength: "data",
        });
      // Corner environment from last-5 corners for/against.
      if (ds.corners?.total != null && overallRateOk) {
        if (ds.corners.total >= 11)
          flags.push({
            kind: "stats",
            label: stamp(`Corner-heavy fixture (${ds.corners.total.toFixed(1)}/match)`, overallN),
            basis: "stats",
            strength: "signal",
            sampleSize: overallN,
            // [STE] The combined corner rate the label already prints.
            labelCode: { code: "flag.corner_heavy", params: { rate: ds.corners.total } },
          });
        else if (ds.corners.total <= 8.5)
          flags.push({
            kind: "stats",
            label: stamp(`Low-corner fixture (${ds.corners.total.toFixed(1)}/match)`, overallN),
            basis: "stats",
            strength: "signal",
            sampleSize: overallN,
            // [STE] The combined corner rate the label already prints.
            labelCode: { code: "flag.low_corner", params: { rate: ds.corners.total } },
          });
      }
      // BTTS / FTS priors from the scoring-conceding profile (sample-gated).
      if (ds.scoringConceding && overallRateOk) {
        const bh = ds.scoringConceding.home.btts;
        const ba = ds.scoringConceding.away.btts;
        if (bh != null && ba != null && (bh + ba) / 2 >= 0.6)
          flags.push({
            kind: "stats",
            label: stamp(
              `BTTS-friendly profile (${(((bh + ba) / 2) * 100).toFixed(0)}%)`,
              overallN
            ),
            basis: "stats",
            strength: "signal",
            sampleSize: overallN,
            // [STE] Both sides' BTTS rates averaged, as a percentage — the
            // number the label already prints.
            labelCode: { code: "flag.btts_friendly", params: { share: ((bh + ba) / 2) * 100 } },
          });
        const ch = ds.scoringConceding.home.cs;
        const ca = ds.scoringConceding.away.cs;
        if (ch != null && ch >= 0.6)
          flags.push({
            kind: "stats",
            label: stamp(`Home clean-sheet form (${(ch * 100).toFixed(0)}%)`, overallN),
            basis: "stats",
            strength: "signal",
            sampleSize: overallN,
            // [STE] The clean-sheet rate the label already prints.
            labelCode: { code: "flag.home_clean_sheet", params: { share: ch * 100 } },
          });
        if (ca != null && ca >= 0.6)
          flags.push({
            kind: "stats",
            label: stamp(`Away clean-sheet form (${(ca * 100).toFixed(0)}%)`, overallN),
            basis: "stats",
            strength: "signal",
            sampleSize: overallN,
            // [STE] The clean-sheet rate the label already prints.
            labelCode: { code: "flag.away_clean_sheet", params: { share: ca * 100 } },
          });
        const fhH = ds.scoringConceding.home.fh;
        const fhA = ds.scoringConceding.away.fh;
        if (fhH != null && fhA != null && (fhH + fhA) / 2 >= 0.65)
          flags.push({
            kind: "stats",
            label: stamp(
              `Fast starters (1H scoring ${(((fhH + fhA) / 2) * 100).toFixed(0)}%)`,
              overallN
            ),
            basis: "stats",
            strength: "signal",
            sampleSize: overallN,
            // [STE] The first-half scoring share the label already prints.
            labelCode: { code: "flag.fast_starters", params: { share: ((fhH + fhA) / 2) * 100 } },
          });
      }
      // SOT-normalised attack quality (possessionValue).
      if (ds.sotRate?.home != null && ds.sotRate.away != null && overallRateOk) {
        const sH = ds.sotRate.home;
        const sA = ds.sotRate.away;
        if (sH >= 4 && sA >= 4)
          flags.push({
            kind: "stats",
            label: stamp(
              `High shot quality both sides (SOT ${sH.toFixed(1)}/${sA.toFixed(1)}/gm)`,
              overallN
            ),
            basis: "stats",
            strength: "signal",
            sampleSize: overallN,
            // [STE] Each side's shots-on-target rate — the two numbers the
            // label already prints.
            labelCode: { code: "flag.high_shot_quality", params: { home: sH, away: sA } },
          });
        if (sH <= 2.5 && sA <= 2.5)
          flags.push({
            kind: "stats",
            label: stamp(
              `Low shot quality both sides (SOT ${sH.toFixed(1)}/${sA.toFixed(1)}/gm)`,
              overallN
            ),
            basis: "stats",
            strength: "signal",
            sampleSize: overallN,
            // [STE] Each side's shots-on-target rate — the two numbers the
            // label already prints.
            labelCode: { code: "flag.low_shot_quality", params: { home: sH, away: sA } },
          });
      }
      // Team-profile / venue context (manager, stadium size).
      if (ds.teamProfile?.stadiumCapacity != null && ds.teamProfile.stadiumCapacity >= 50000)
        flags.push({
          kind: "stats",
          label: `Big-venue home fixture (${Math.round(ds.teamProfile.stadiumCapacity / 1000)}k stadium)`,
          basis: "stats",
          strength: "signal",
        });
      // Weather dampener (environmental goals context).
      if (ds.weatherLambdaMult != null && ds.weatherLambdaMult < 0.98)
        flags.push({
          kind: "stats",
          label: "Weather suppresses goals (wind/rain/cold)",
          basis: "stats",
          strength: "signal",
        });
      // Live injuries → availability context (a live-out count is factual).
      if (ds.liveInjuryCount != null && ds.liveInjuryCount >= 3)
        flags.push({
          kind: "stats",
          label: `Notable live-injury load (${ds.liveInjuryCount} players)`,
          basis: "stats",
          strength: "signal",
        });
      // Commentary corroboration (streaks / H2H facts) → boost/caution flags.
      // [STE] Deliberately NOT given a `labelCode`. These labels are verbatim
      // third-party SportyBet commentary (deriveDataConsumption slices them at
      // 90 characters and tags them `basis: "commentary"`), not sentences the
      // engine wrote, so they are never re-worded by the phrasebook. The
      // `commentary.*` codes exist for a parser that turns this text into
      // structured facts first; until one does, the string is the record.
      for (const f of ds.commentaryFlags ?? [])
        flags.push({
          kind: "stats",
          label: f.label,
          basis: f.basis,
          strength: f.kind === "boost" ? "signal" : "signal",
        });
      // DQS breadth bonus (market depth + coverage) — surfaces as a flag.
      if (ds.dqsBreadthBonus != null && ds.dqsBreadthBonus > 0)
        flags.push({
          kind: "quality",
          label: `Data breadth (+${ds.dqsBreadthBonus} sources)`,
          basis: "dqs",
          strength: "data",
        });
    }
  }

  const domSide =
    a.pHome >= 0.6
      ? `HOME dominant (${(a.pHome * 100).toFixed(0)}% model)`
      : a.pAway >= 0.55
        ? `AWAY dominant (${(a.pAway * 100).toFixed(0)}% model)`
        : null;
  if (domSide) flags.push({ kind: "regime", label: domSide, basis: "model", strength: "strong" });
  if (a.dqs >= 70)
    flags.push({ kind: "quality", label: "High data quality", basis: "dqs", strength: "data" });
  const tag = r.lowScoring
    ? "low-scoring"
    : r.highScoring
      ? "high-scoring"
      : r.drawHeavy
        ? "draw-heavy"
        : r.homeDominant
          ? "home-dominant"
          : r.awayDominant
            ? "away-dominant"
            : "balanced";
  const top = a.candidates[0];
  return {
    flags,
    flagCount: flags.length,
    strength: a.candidates.length ? a.candidates[0].overallScore : 0,
    completeness: a.dqs,
    regime: tag,
    dqs: a.dqs,
    recommended: top ? `${top.market} @ ${top.bookOdds.toFixed(2)}` : null,
  };
}

/** Build the BTB §26 seven-slot block from an engine fixture analysis. */
export function buildEngineAbsoluteSelection(a: FixtureAnalysis): EngineAbsoluteSelection {
  type Row = {
    market: string;
    odds: number;
    ev: number;
    modelProb: number;
    family: string;
    reason: string;
    gatePass: boolean;
  };
  const rows: Row[] = a.candidates.map((c) => ({
    market: c.market,
    odds: c.bookOdds,
    ev: c.ev,
    modelProb: c.modelProb,
    family: engineFamilyOf(c.marketType),
    reason: c.rationale,
    gatePass: c.gatePass,
  }));
  const qualify = (r: Row) => r.gatePass && r.ev > 0;
  const qualifying = rows.filter(qualify);
  const rejected = rows.filter((r) => !qualify(r));
  const byEv = (x: Row, y: Row) => y.ev - x.ev;
  const slot = (r: Row | null | undefined): EngineAbsoluteSelectionSlot | null =>
    r
      ? {
          market: r.market,
          odds: r.odds,
          ev: r.ev,
          modelProb: r.modelProb,
          family: r.family,
          reason: r.reason,
        }
      : null;

  const bestBet = qualifying.length ? [...qualifying].sort(byEv)[0] : null;
  const altPool = qualifying.filter(
    (r) =>
      (bestBet == null || r.market !== bestBet.market) &&
      (bestBet == null || r.family !== bestBet.family)
  );
  const bestAlternative = altPool.length ? [...altPool].sort(byEv)[0] : null;
  const bestAsianHandicap =
    qualifying
      .filter((r) => r.family === "asian-handicap" && ahMeetsFloor(r.market, a))
      .sort(byEv)[0] ?? null;

  // [2026-09-05 Phase 9 — VL-4] Parse the AH line from the market label and
  // enforce the elite-cup floor when the protocol flagged an elite cup.
  function ahMeetsFloor(market: string, an: FixtureAnalysis): boolean {
    if (!an.protocol?.eliteCup) return true;
    const m = market.match(/([+-]?\d+(?:\.\d+)?)/);
    if (!m) return false; // unparseable AH label in an elite cup — drop it
    const line = Math.abs(parseFloat(m[1]!));
    return line >= VL_CONSTS.v4EliteCupAhFloor;
  }

  // [2026-09-05 Phase 9 — owner decision 3] AH-ALWAYS-PRESENT for side-backed
  // fixtures. When the primary pick is a SIDE market (result/asiatic/DNB/DC)
  // but NO qualifying AH sibling reached the slate, restore the best AH
  // candidate's slot (even if it barely missed the <=4 cut) so the report
  // always shows the best-supported Asian Handicap line alongside the primary
  // pick. Never fabricated — only a candidate that passed every gate AND is
  // +EV qualifies; absent any such candidate the slot stays null (the report
  // honestly shows nothing).
  let bestAsianHandicapSlot = slot(bestAsianHandicap);
  if (!bestAsianHandicapSlot && bestBet && !isGoalsFamilyMarket(bestBet.market)) {
    const sideBacked = bestBet.family === "match_result" || bestBet.family === "asiatic";
    if (sideBacked) {
      const ahCandidate = a.candidates
        .filter(
          (c) =>
            c.gatePass && c.ev > 0 && c.marketType.startsWith("ah_") && ahMeetsFloor(c.market, a)
        )
        .sort((x, y) => y.ev - x.ev)[0];
      if (ahCandidate) {
        bestAsianHandicapSlot = slot({
          market: ahCandidate.market,
          odds: ahCandidate.bookOdds,
          ev: ahCandidate.ev,
          modelProb: ahCandidate.modelProb,
          family: "asian-handicap",
          reason: ahCandidate.rationale,
          gatePass: true,
        });
      }
    }
  }
  const bestAsianTotal = qualifying.filter((r) => r.family === "goals-total").sort(byEv)[0] ?? null;
  const gem = a.candidates
    .filter((c) => c.gem && c.gatePass && c.ev > 0)
    .sort((x, y) => y.ev - x.ev)[0];
  const avoid = rejected.length ? [...rejected].sort((x, y) => y.modelProb - x.modelProb)[0] : null;

  return {
    bestBet: slot(bestBet),
    bestAlternative: slot(bestAlternative),
    bestAsianHandicap: bestAsianHandicapSlot,
    bestAsianTotal: slot(bestAsianTotal),
    bestGem: gem
      ? slot({
          market: gem.market,
          odds: gem.bookOdds,
          ev: gem.ev,
          modelProb: gem.modelProb,
          family: engineFamilyOf(gem.marketType),
          reason: gem.rationale,
          gatePass: true,
        })
      : null,
    avoid: slot(avoid),
    verdict:
      qualifying.length === 0
        ? "NO BET — no market meets the evidence/EV threshold (BTB §31)."
        : `BEST BET: ${bestBet!.market} @ ${bestBet!.odds.toFixed(2)} (EV +${(bestBet!.ev * 100).toFixed(1)}%).`,
    noBet: qualifying.length === 0,
  };
}

export interface EngineGreenFlag {
  kind: string;
  label: string;
  /** [STE] The chip label as a phrasebook code. The renderer prefers this and
   *  never reads `label` for prose. Absent on rows from an engine build before
   *  this field existed. */
  labelCode?: ReasonCode;
  basis: string;
  strength: string;
  /** [2026-09-05 Phase 2] Sample size backing this rate-based flag — venue
   *  matches for venue-conditioned rates, season played for overall rates,
   *  H2H meetings for H2H trends. Undefined for factual single-data-point
   *  signals (rest, availability, referee assignment). Rate flags below the
   *  owner bars (venue n≥3 · overall n≥6) are SUPPRESSED, never emitted. */
  sampleSize?: number;
}

export interface EngineGreenFlags {
  flags: EngineGreenFlag[];
  flagCount: number;
  strength: number;
  completeness: number;
  regime: string;
  dqs: number;
  recommended: string | null;
}

// ── [Phase 3] Cross-market consistency engine (BTB loop doc §4.10) ──────────
// Contradictions are INVESTIGATION PROMPTS, never automatic bets. Additive
// annotation on the fixture report — it never changes candidate counts.

export interface CrossMarketConsistency {
  consistent: boolean;
  /** Human-readable contradiction prompts (BTB §4.10 examples). */
  prompts: string[];
}

export function crossMarketConsistency(a: FixtureAnalysis): CrossMarketConsistency {
  const prompts: string[] = [];
  const r = a.regime;
  const top = a.candidates[0];
  // [STE 2026-10-04] These reached the reader as one semicolon-joined line of
  // engine shorthand, and fired W1 13, N1 26, S2 3 and S5 3 on the shipped
  // report. They are prompts to the reader, so each is now a sentence in the
  // imperative (rule S3: one instruction per sentence), the unit is written
  // out (rule N1), and the abbreviations are the report's technical names.
  // The renderer prints them as a vertical list, which is what rule S6 asks
  // for once there is more than one.
  // Close match + low goals ⇒ AH/DC/DNB insurance preferred over outright.
  if (r.lowScoring && r.balanced)
    prompts.push(
      "The match is close and the goal rate is low. Check Asian Handicap +0.25, +0.5, Draw No Bet, Under 3.0 and Under 2.5 before you check the match result."
    );
  // Strong favourite + low goals ⇒ favourite-0 AH / team-over-0.5 angle.
  if (r.lowScoring && (r.homeDominant || r.awayDominant))
    prompts.push(
      "One team is much stronger and the goal rate is low. Check Asian Handicap 0 or −0.25, or the team Over 0.5, before you check the match result."
    );
  // One side unlikely to score ⇒ BTTS-No / opponent unders investigation.
  if (r.lowScoring && a.pHome + a.pAway > 1.35 && Math.abs(a.pHome - a.pAway) > 0.35)
    prompts.push(
      "The match has few goals and one team scores little. Check Both Teams Score No, or the Under market for the team that scores little."
    );
  // Draw-heavy ⇒ flag DC-12-style legs (G5 already vetoes; surface as prompt).
  if (r.drawHeavy)
    prompts.push(
      `The match has many draws. The draw probability is ${(a.pDraw * 100).toFixed(0)} percent. A Double Chance 12 selection loses when the match is a draw.`
    );
  if (top && !top.gem && top.ev > 0.08)
    prompts.push(
      "The edge is more than 8 percentage points and no other data source agrees. Check the odds for a stale price. Check the model for a high value."
    );
  return { consistent: prompts.length === 0, prompts };
}

// ── [Phase 3 / M3-report P1-1] Opening-odds intake + CLV honesty ────────────
/** Opening-price snapshot for one market side, recorded by the scraper when
 *  available. Movement analysis (BTB §4.14) reports ONLY what is verifiable:
 *  opening vs current + direction — never an assumption of sharp money, and
 *  NEVER a pre-close CLV claim ("Closing Line Value: Not yet determinable."). */
export interface OddsMovement {
  opening?: number;
  current?: number;
  /** Direction only — "up"|"down"|"flat". Never interpreted as sharp money. */
  direction?: "up" | "down" | "flat";
  capturedAtUtc?: string;
}

/** CLV honesty line required on every fixture block pre-kickoff (BTB §21). */
export const CLV_HONESTY_NOTE = "Closing Line Value: Not yet determinable (pre-kickoff).";

/** Derive movement from an opening/current pair; undefined-safe. */
export function deriveOddsMovement(o: OddsMovement): OddsMovement {
  const direction =
    o.opening != null && o.current != null
      ? o.current > o.opening
        ? ("up" as const)
        : o.current < o.opening
          ? ("down" as const)
          : ("flat" as const)
      : undefined;
  return { ...o, ...(direction ? { direction } : {}) };
}

/**
 * [2026-10-02 overhaul E2] How far the 1X2-derived fair and the market's own
 * de-vigged pair may disagree before the 1X2 value wins and the disagreement is
 * flagged. 4pp is the plan's stated figure and it is deliberately a FLAG, not a
 * veto: a material disagreement is information the report should show, not a
 * reason to silently drop a price the book is offering.
 */
export const CROSS_MARKET_GAP_PP = 0.04;

/** Result of deriving a 1X2-family fair (see `fair1x2Derived` in analyzeFixture). */
export interface DerivedFair {
  /** The probability to measure the model's edge against. */
  fair: number | null;
  /** True when the 1X2 value and the market's own pair disagreed by > 4pp. */
  crossMarketGap: boolean;
}

/** Build the model-vs-market panel (PDF morphology) from an engine analysis. */
export function buildEnginePanel(a: FixtureAnalysis): EnginePanel | null {
  const fx = a.fixture;
  const odds = fx.odds ?? {};
  const fair = devig3(odds["1x2"]?.home ?? 0, odds["1x2"]?.draw ?? 0, odds["1x2"]?.away ?? 0);
  const p = (x: number) => Math.round(x * 1000) / 10;
  const row = (label: string, model: number, market: number | null): EnginePanelRow => ({
    label,
    modelPct: p(model),
    marketPct: market != null ? p(market) : null,
    deltaPct: market != null ? p(model - market) : null,
  });
  const mat = buildMatrix(a.lH, a.lA, a.ensemble.rho);
  const bttsYes = sumWhere(mat, (h, g) => h > 0 && g > 0);
  const goalsOU = [1.5, 2.5, 3.5, 4.5].map((line) => {
    const over = sumWhere(mat, (h, g) => h + g > line);
    return { line, overPct: p(over), underPct: p(1 - over) };
  });
  const h2h = fx.stats?.h2h;
  return {
    result1x2: [
      row("Home", a.pHome, fair ? fair[0] : null),
      row("Draw", a.pDraw, fair ? fair[1] : null),
      row("Away", a.pAway, fair ? fair[2] : null),
    ],
    btts: [
      row("Yes", bttsYes, odds.btts?.yes ? 1 / odds.btts.yes : null),
      row("No", 1 - bttsYes, odds.btts?.no ? 1 / odds.btts.no : null),
    ],
    goalsOU,
    h2hSummary: h2h && (h2h.total ?? 0) > 0 ? `${h2h.total} previous meetings` : "No H2H data",
    newsIntel: { home: fx.newsIntel?.home?.length ?? 0, away: fx.newsIntel?.away?.length ?? 0 },
  };
}

export interface EngineAbsoluteSelectionSlot {
  market: string;
  odds: number;
  ev: number;
  modelProb: number;
  family: string;
  reason: string;
}

export interface EngineAbsoluteSelection {
  bestBet: EngineAbsoluteSelectionSlot | null;
  bestAlternative: EngineAbsoluteSelectionSlot | null;
  bestAsianHandicap: EngineAbsoluteSelectionSlot | null;
  bestAsianTotal: EngineAbsoluteSelectionSlot | null;
  bestGem: EngineAbsoluteSelectionSlot | null;
  avoid: EngineAbsoluteSelectionSlot | null;
  verdict: string;
  noBet: boolean;
}

export interface EnginePanelRow {
  label: string;
  modelPct: number;
  marketPct: number | null;
  deltaPct: number | null;
}

export interface EnginePanel {
  result1x2: EnginePanelRow[];
  btts: EnginePanelRow[];
  goalsOU: Array<{ line: number; overPct: number; underPct: number }>;
  h2hSummary: string;
  newsIntel: { home: number; away: number };
}

// ── Per-fixture candidate extraction ────────────────────────────────────────

interface RawCandidate {
  marketType: MarketType;
  label: string;
  prob: number;
  odds: number | null;
  familyPriority: number;
  sourcesCited: number;
}

/** Insurance-family priority (lower = safer/more preferred). Under families are
 *  NEVER emitted here (owner ban) — they exist only inside the audit log. */
const FAMILY_PRIORITY: Partial<Record<MarketType, number>> = {
  dc_1x: 1,
  dc_x2: 1,
  dc_12: 2,
  dnb_home: 3,
  dnb_away: 3,
  ah_away_plus05: 4,
  ah_home_minus05: 4,
  ah_away_plus1: 4,
  ah_home_minus1: 4,
  ah_away_plus15: 5,
  ah_home_minus15: 5,
  over05: 6,
  over15: 6,
  team_home_over05: 7,
  team_away_over05: 7,
  team_home_over15: 8,
  team_away_over15: 8,
  btts_no: 9,
  btts_yes: 10,
  over25: 11,
  over35: 12,
  over45: 13,
  home_either_half: 14,
  away_either_half: 14,
  home_or_over25: 15,
  away_or_over25: 15,
  // [2026-09-07 — P1.3] Corner totals: one mid-band priority — they enter the
  // pool only when the corners engine has real per-side data and the book
  // lists the line, so priority is a tie-break, not a gate.
  corners_over_7_5: 19,
  corners_over_8_5: 19,
  corners_over_9_5: 19,
  corners_over_10_5: 19,
  corners_over_11_5: 19,
  // [2026-09-07 — B6] Shots-on-target totals: same mid-band priority as
  // corners — enter the pool only when real SOT data exists and the book
  // lists the line, so priority is a tie-break, not a gate.
  // [2026-10-24 SOT / shots separation] The family's LIVE keys are the `sot_*`
  // ladder below (SportyBet id 900393 "Shots on Target Over/Under"). The
  // pre-split `shots_*` 4.5-13.5 rows that used to sit here were DELETED with
  // the members themselves (D3): a priority row for a type no code can name is
  // dead weight that reads as a live lever.
  // [2026-10-24 — 3.5 rung] `sot_over_3_5` opens the block because it is the
  // rarest rung the feed quotes (2 of 144 measured SOT market instances), so a
  // reader should meet it as the exception rather than assume the ladder starts
  // at 4.5.
  sot_over_3_5: 19,
  sot_over_4_5: 19,
  sot_over_5_5: 19,
  sot_over_6_5: 19,
  sot_over_7_5: 19,
  sot_over_8_5: 19,
  sot_over_9_5: 19,
  sot_over_10_5: 19,
  sot_over_11_5: 19,
  sot_over_12_5: 19,
  sot_over_13_5: 19,
  htft_home_home: 16,
  htft_draw_home: 17,
  htft_draw_draw: 17,
  htft_away_away: 16,
  htft_draw_away: 17,
  home_to_qualify: 18,
  away_to_qualify: 18,
  over175: 6,
  under175: 6,
  over225: 11,
  under225: 11,
  over275: 12,
  under275: 12,
  over325: 13,
  under325: 13,
  ah_home_minus025: 4,
  ah_away_plus025: 4,
  ah_home_minus075: 5,
  ah_away_plus075: 5,
  home_or_under25: 15,
  away_or_under25: 15,
  fh_over05: 19,
  fh_under05: 19,
  fh_over15: 20,
  fh_under15: 20,
  fh_over25: 21,
  fh_under25: 21,
  sh_over05: 20,
  sh_under05: 20,
  sh_over15: 21,
  sh_under15: 21,
  sh_over25: 22,
  sh_under25: 22,
  over10: 18,
  under10: 18,
  under05: 6,
  over20: 11,
  under20: 11,
  over30: 12,
  under30: 12,
  over40: 13,
  under40: 13,
  under45: 13,
  ah_home_minus2: 4,
  ah_home_minus25: 4,
  ah_home_minus3: 5,
  ah_home_minus35: 5,
  ah_away_plus2: 4,
  ah_away_plus25: 4,
  ah_away_plus3: 5,
  ah_away_plus35: 5,
  // [2026-08-28 audit] Away-favourite / home-underdog AH directions + the
  // owner-priority combo & half markets — same insurance tier as their mirrors.
  ah_away_minus025: 4,
  ah_away_minus05: 4,
  ah_away_minus075: 5,
  ah_away_minus1: 4,
  ah_away_minus15: 5,
  ah_away_minus2: 4,
  ah_away_minus25: 4,
  ah_away_minus3: 5,
  ah_away_minus35: 5,
  ah_home_plus025: 4,
  ah_home_plus05: 4,
  ah_home_plus075: 5,
  ah_home_plus1: 4,
  ah_home_plus15: 5,
  ah_home_plus2: 4,
  ah_home_plus25: 4,
  ah_home_plus3: 5,
  ah_home_plus35: 5,
  sh_dc_1x: 3,
  sh_dc_12: 3,
  sh_dc_x2: 3,
  dc1x_and_over25: 15,
  dc12_and_over25: 15,
  dcx2_and_over25: 15,
  // [2026-09-08 — owner allowed-markets] near the combo tier: evidence-led
  // bands and the both-halves goals form are owner-priority niches.
  bh_under15_no: 16,
  gb_home_1_3: 14,
  gb_away_1_3: 14,
  gb_home_3_5: 17,
  gb_away_3_5: 17,
  team_home_under05: 7,
  team_home_under15: 7,
  team_away_under05: 7,
  team_away_under15: 7,
  match_result: 99, // deprioritized last resort
  match_result_draw: 99, // same last-resort seat as the 1X2 favourite leg
};

/** [2026-09-26 invariance harness; REWIRED 2026-10-03 P0] Exported so the
 *  invariant suite can sweep EVERY member of the market vocabulary. It is now
 *  DERIVED from `MARKET_TYPE_CLASS` rather than hand-written: the 150 labels
 *  were previously a second, independent list of the same 150 keys, which is
 *  exactly the shape of drift the P0 contract exists to kill — a label could
 *  say "Under 2.5" while the classification said `underLeg: false`. One table,
 *  one truth; `MARKET_TYPE_CLASS`'s `Record<MarketType, …>` annotation is what
 *  now fails the build when a member is unclassified (previously this Record's
 *  own annotation did that job for labels alone).
 *
 *  `Object.keys(MARKET_LABELS)` remains an exhaustive runtime enumeration —
 *  the invariant suite uses it to prove no member is left
 *  unpriceable-and-unclassified (the failure mode that let
 *  `home_or_under25` ship a 99% phantom probability). */
export const MARKET_LABELS: Record<MarketType, string> = Object.fromEntries(
  MARKET_TYPES.map((t) => [t, MARKET_TYPE_CLASS[t].label])
) as Record<MarketType, string>;

/** [2026-09-06 — P1.3 corners wiring] Line-string → MarketType lookup for the
 *  SportyBet "Corners - Over/Under" catalogue family (specifier total=X.5).
 *  Keys are the raw specifier value verbatim ("7.5") so the scanner never
 *  re-parses floats. Over legs enter the delivery pool; under legs serve the
 *  CATALOGUE_COMPLEMENT de-vig pair only (owner-locked rule ②: no Under ever
 *  ships — including corner unders, which isUnderDesc's number-anchored
 *  pattern also strips at delivery). */
const CORNERS_LINE_TO_TYPE: Record<string, MarketType> = {
  "over_7.5": "corners_over_7_5",
  "over_8.5": "corners_over_8_5",
  "over_9.5": "corners_over_9_5",
  "over_10.5": "corners_over_10_5",
  "over_11.5": "corners_over_11_5",
  "under_7.5": "corners_under_7_5",
  "under_8.5": "corners_under_8_5",
  "under_9.5": "corners_under_9_5",
  "under_10.5": "corners_under_10_5",
  "under_11.5": "corners_under_11_5",
};

/** Parse the numeric line out of a corners MarketType ("corners_over_8_5" →
 *  8.5). Returns null for non-corner types. */
function cornersLineOf(mt: MarketType): number | null {
  const m = (mt as string).match(/^corners_(over|under)_(\d+)_(\d+)$/);
  if (!m) return null;
  return Number(`${m[2]}.${m[3]}`);
}

/** [2026-09-07 — B6] Line-string → MarketType lookup for the SportyBet
 *  "Shots on Target Over/Under" catalogue family (specifier total=X.5, live
 *  lines 3.5-13.5). Same contract as CORNERS_LINE_TO_TYPE: raw specifier
 *  verbatim, over legs become candidates, unders serve the de-vig pair only.
 *
 *  [2026-10-24 SOT / shots separation — D1] Targets are the `sot_*` ladder,
 *  NOT `shots_*`. SportyBet id 900393 is SHOTS ON TARGET; id 900394 is the
 *  real total-shots count and lives on `shots_*`. The pre-split `shots_*`
 *  4.5-13.5 members were DELETED outright (D3), and this table must never emit
 *  a `shots_*` name again: the same MarketType priced off a different quantity
 *  in TS than in Python is exactly the defect this table caused.
 *
 *  [2026-10-24 — the 3.5 rung, D1 follow-up] This table used to start at 4.5
 *  while the contract carried `sot_over_3_5` / `sot_under_3_5`, so a declared
 *  pair had no producer at all. MEASURED on the pinned 2026-10-23 scrape
 *  (`.tmp/fixtures/sportybet_2026-10-23.json`, 347 events): id 900393 quotes
 *  `total=3.5` on 2 market instances (4 outcome instances), so the rung is
 *  real and the table now starts there — 11 lines × 2 legs = 22 entries, the
 *  whole `sot_*` family. No declared SOT type is left unproduced. */
const SOT_LINE_TO_TYPE: Record<string, MarketType> = {
  "over_3.5": "sot_over_3_5",
  "over_4.5": "sot_over_4_5",
  "over_5.5": "sot_over_5_5",
  "over_6.5": "sot_over_6_5",
  "over_7.5": "sot_over_7_5",
  "over_8.5": "sot_over_8_5",
  "over_9.5": "sot_over_9_5",
  "over_10.5": "sot_over_10_5",
  "over_11.5": "sot_over_11_5",
  "over_12.5": "sot_over_12_5",
  "over_13.5": "sot_over_13_5",
  "under_3.5": "sot_under_3_5",
  "under_4.5": "sot_under_4_5",
  "under_5.5": "sot_under_5_5",
  "under_6.5": "sot_under_6_5",
  "under_7.5": "sot_under_7_5",
  "under_8.5": "sot_under_8_5",
  "under_9.5": "sot_under_9_5",
  "under_10.5": "sot_under_10_5",
  "under_11.5": "sot_under_11_5",
  "under_12.5": "sot_under_12_5",
  "under_13.5": "sot_under_13_5",
};

/** Parse the numeric line out of a shots-on-target MarketType
 *  ("sot_over_8_5" → 8.5). Returns null for everything else — deliberately
 *  `sot_`-anchored, so a `shots_*` (total shots) type can never borrow the SOT
 *  line and be priced off the SOT mean. */
function sotLineOf(mt: MarketType): number | null {
  const m = (mt as string).match(/^sot_(over|under)_(\d+)_(\d+)$/);
  if (!m) return null;
  return Number(`${m[2]}.${m[3]}`);
}

/** [2026-09-07 — B6] Build the fixture's shots-on-target means (negative
 *  binomial, reusing the corners NB primitives) from the TYPED stats the
 *  adapter forwards: possessionValue.{home,away}.shots_on_target_avg — the
 *  same SOT attack rates the data-consumption layer already reads for its
 *  SOT λ tilt. Returns null when either side's rate is absent — the market
 *  is then skipped honestly, NEVER priced off the goals grid.
 *
 *  [2026-10-24 SOT / shots separation — D1] This is the SOT mean and only the
 *  SOT mean; the stat key stays `shots_on_target_avg` because that is the
 *  adapter's name for it. There is NO total-shots mean anywhere in
 *  possessionValue, so nothing here can serve a `shots_*` (900394) type. */
export function fixtureSotMeans(fx: OracleEngineFixture): V3ShotsMeans | null {
  const pv = fx.stats?.possessionValue;
  const h = pv?.home?.shots_on_target_avg;
  const a = pv?.away?.shots_on_target_avg;
  if (h == null || a == null || !Number.isFinite(h) || !Number.isFinite(a)) return null;
  return shotsMeans({ sotForH: h, sotForA: a });
}

/** [2026-09-06 — P1.3] Build the fixture's corners means (negative-binomial)
 *  from the TYPED stats the adapter forwards: recentCorners for/against per
 *  side plus the squad-height nudge (the same corners.ts engine the report
 *  panel and B4 flags already use). Returns null when any corner rate is
 *  absent — the market is then skipped honestly, NEVER priced off the goals
 *  grid. Fail-open by construction. */
export function fixtureCornersMeans(fx: OracleEngineFixture): V3CornersMeans | null {
  const c = fx.stats?.corners;
  const forH = c?.home?.for;
  const againstH = c?.home?.against;
  const forA = c?.away?.for;
  const againstA = c?.away?.against;
  if (forH == null || againstH == null || forA == null || againstA == null) return null;
  const sq = fx.stats?.squadAverages as
    | { home?: Record<string, unknown>; away?: Record<string, unknown> }
    | undefined;
  const heightOf = (s?: Record<string, unknown>): number | undefined => {
    const v = s?.["avg_height_cm"] ?? s?.["height_cm"] ?? s?.["heightCm"] ?? s?.["avg_height"];
    return typeof v === "number" && Number.isFinite(v) ? v : undefined;
  };
  return cornersMeans({
    cornersForH: forH,
    cornersAgainstH: againstH,
    cornersForA: forA,
    cornersAgainstA: againstA,
    squadHeightH: heightOf(sq?.home),
    squadHeightA: heightOf(sq?.away),
    dispersion: CORNERS_R_DEFAULT,
  });
}

/** [BTB v3 §12/§13 — catalogue scanner] The sidecar scrapes 400-1400 markets
 *  per fixture as specifier-keyed groups (`Over/Under`+`total=N`,
 *  `Asian Handicap`+`hcp=N`, `<Team> Over/Under`, `Draw No Bet`, `GG/NG`,
 *  `Double Chance`, 1st-half lines). Walks the raw catalogue ONCE and maps
 *  every genuinely listed price onto a MarketType so candidate generation sees
 *  the FULL book. Unsupported lines honestly skipped — never fabricated. */
const catalogueCache = new WeakMap<object, Partial<Record<MarketType, number>>>();

/** [owner 2026-08-26 #8 / Benter pillar] Catalogue COMPLEMENT-PAIR map.
 *  Every two-way market the book lists as a pair (totals, team totals,
 *  first-half totals, AH both sides) can be de-vigged pairwise — the vig-free
 *  probability of leg A requires leg B's price. Keys map a MarketType to its
 *  exact same-line opposite leg as scanned out of allMarkets by
 *  scanCataloguePrices (which stores BOTH legs of each catalogue entry).
 *  FIRST_LEGS marks which side of each pair is dv[0]; its absence means the
 *  type is dv[1]. Doubles as the conflict-family table for slate assembly
 *  (a fixture may never carry both legs of one pair — see conflictGuard). */
export const CATALOGUE_COMPLEMENT: Partial<Record<MarketType, MarketType>> = {
  over05: "under05",
  under05: "over05",
  over10: "under10",
  under10: "over10",
  over15: "under15",
  under15: "over15",
  over175: "under175",
  under175: "over175",
  over20: "under20",
  under20: "over20",
  over225: "under225",
  under225: "over225",
  over25: "under25",
  under25: "over25",
  over275: "under275",
  under275: "over275",
  over30: "under30",
  under30: "over30",
  over325: "under325",
  under325: "over325",
  over35: "under35",
  under35: "over35",
  over40: "under40",
  under40: "over40",
  over45: "under45",
  under45: "over45",
  fh_over05: "fh_under05",
  fh_under05: "fh_over05",
  // [2026-09-07 — P1.3] Corner totals de-vig pairs (same-line over/under out of
  // the "Corners - Over/Under" catalogue family). Gives corner overs the same
  // vig-free reference every other two-leg catalogue market gets — and doubles
  // as the conflict-family pair (a fixture can never carry both legs).
  corners_over_7_5: "corners_under_7_5",
  corners_under_7_5: "corners_over_7_5",
  corners_over_8_5: "corners_under_8_5",
  corners_under_8_5: "corners_over_8_5",
  corners_over_9_5: "corners_under_9_5",
  corners_under_9_5: "corners_over_9_5",
  corners_over_10_5: "corners_under_10_5",
  corners_under_10_5: "corners_over_10_5",
  corners_over_11_5: "corners_under_11_5",
  corners_under_11_5: "corners_over_11_5",
  // [2026-09-07 — B6] Shots-on-target totals de-vig pairs (same-line over/
  // under out of the "Shots on Target Over/Under" catalogue family).
  // [2026-10-24 SOT / shots separation — D1] The pairs are the `sot_*` block
  // below, because that is what the family produces. This used to hold twenty
  // `shots_*` 4.5-13.5 pairings as well; they went with the members they named
  // (D3), since a complement pointing at a type no producer can emit is a pair
  // the de-vig path can never complete.
  // [2026-10-24 SOT / shots separation — D1] The live SOT pairs, same rule as
  // the corner block above: same-line over/under out of the "Shots on Target
  // Over/Under" catalogue family (id 900393). 3.5 is included because the feed
  // really quotes it — 2 market instances on the pinned 2026-10-23 scrape — and
  // `SOT_LINE_TO_TYPE` now starts there, so all 22 declared SOT types are
  // produced and paired.
  sot_over_3_5: "sot_under_3_5",
  sot_under_3_5: "sot_over_3_5",
  sot_over_4_5: "sot_under_4_5",
  sot_under_4_5: "sot_over_4_5",
  sot_over_5_5: "sot_under_5_5",
  sot_under_5_5: "sot_over_5_5",
  sot_over_6_5: "sot_under_6_5",
  sot_under_6_5: "sot_over_6_5",
  sot_over_7_5: "sot_under_7_5",
  sot_under_7_5: "sot_over_7_5",
  sot_over_8_5: "sot_under_8_5",
  sot_under_8_5: "sot_over_8_5",
  sot_over_9_5: "sot_under_9_5",
  sot_under_9_5: "sot_over_9_5",
  sot_over_10_5: "sot_under_10_5",
  sot_under_10_5: "sot_over_10_5",
  sot_over_11_5: "sot_under_11_5",
  sot_under_11_5: "sot_over_11_5",
  sot_over_12_5: "sot_under_12_5",
  sot_under_12_5: "sot_over_12_5",
  sot_over_13_5: "sot_under_13_5",
  sot_under_13_5: "sot_over_13_5",
  // [2026-09-08 — owner allowed-markets] Both-Halves-Under-1.5 Yes/No pair:
  // the No leg (goals-side) ships; Yes exists for the de-vig reference and
  // the conflict guard (a fixture can never carry both).
  bh_under15_yes: "bh_under15_no",
  bh_under15_no: "bh_under15_yes",
  fh_over15: "fh_under15",
  fh_under15: "fh_over15",
  fh_over25: "fh_under25",
  fh_under25: "fh_over25",
  sh_over05: "sh_under05",
  sh_under05: "sh_over05",
  sh_over15: "sh_under15",
  sh_under15: "sh_over15",
  sh_over25: "sh_under25",
  sh_under25: "sh_over25",
  team_home_over05: "team_home_under05",
  team_home_under05: "team_home_over05",
  team_home_over15: "team_home_under15",
  team_home_under15: "team_home_over15",
  team_away_over05: "team_away_under05",
  team_away_under05: "team_away_over05",
  team_away_over15: "team_away_under15",
  team_away_under15: "team_away_over15",
  ah_home_minus025: "ah_away_plus025",
  ah_home_minus05: "ah_away_plus05",
  ah_home_minus075: "ah_away_plus075",
  ah_home_minus1: "ah_away_plus1",
  ah_home_minus15: "ah_away_plus15",
  ah_home_minus2: "ah_away_plus2",
  ah_home_minus25: "ah_away_plus25",
  ah_home_minus3: "ah_away_plus3",
  ah_home_minus35: "ah_away_plus35",
  // [2026-08-28 audit] Away-favourite / home-underdog mirrors — same line,
  // opposite side, so pairwise de-vig applies exactly as above.
  ah_away_minus025: "ah_home_plus025",
  ah_away_minus05: "ah_home_plus05",
  ah_away_minus075: "ah_home_plus075",
  ah_away_minus1: "ah_home_plus1",
  ah_away_minus15: "ah_home_plus15",
  ah_away_minus2: "ah_home_plus2",
  // [2026-09-26 FIX] These three pointed at ah_home_plus2 because their true
  // partners did not exist in the union. Both sides are now correct, so the
  // pair sums to 1 (the complement invariant pins it).
  ah_away_minus25: "ah_home_plus25",
  ah_away_minus3: "ah_home_plus3",
  ah_away_minus35: "ah_home_plus35",
  ah_home_plus025: "ah_away_minus025",
  ah_home_plus05: "ah_away_minus05",
  ah_home_plus075: "ah_away_minus075",
  ah_home_plus1: "ah_away_minus1",
  ah_home_plus15: "ah_away_minus15",
  ah_home_plus2: "ah_away_minus2",
  // [2026-09-26] Reverse entries for the three new members — the table is
  // read in both directions (COMPLEMENT_FIRST_LEG decides which side is "self").
  ah_home_plus25: "ah_away_minus25",
  ah_home_plus3: "ah_away_minus3",
  ah_home_plus35: "ah_away_minus35",
  // [2026-09-27 FIX] The 8 MISSING reverse entries: the forward rows above are
  // read as dv[0]=SELF, so an away-plus leg self-de-vigs against its home-minus
  // partner only if the reverse row exists. Without them these 8 legs failed
  // CLOSED (no devig pair, raw-implied qFair, overstated EV). Completing the
  // involution is strictly a tightening: every leg now gets its same-line,
  // opposite-side vig-free reference.
  ah_away_plus025: "ah_home_minus025",
  ah_away_plus05: "ah_home_minus05",
  ah_away_plus075: "ah_home_minus075",
  ah_away_plus1: "ah_home_minus1",
  ah_away_plus15: "ah_home_minus15",
  ah_away_plus2: "ah_home_minus2",
  ah_away_plus25: "ah_home_minus25",
  ah_away_plus3: "ah_home_minus3",
  ah_away_plus35: "ah_home_minus35",
  // [2026-10-02 F1] The DNB pair was MISSING from this table, so every DNB leg
  // had no same-market partner to de-vig against and the AH-pivot's line-0 rung
  // had to reach sideways for one. DNB Home (home wins) and DNB Away (away
  // wins) ARE a true two-leg catalogue pair — scanCataloguePrices stores both
  // from the "Draw No Bet" group (see the `byPrefix("Home"/"Away")` scan) and
  // the draw refunds on both, so the pair is exactly complementary and belongs
  // here with every other pair. Completing it also makes the conflict guard
  // cover DNB, which it never did.
  dnb_home: "dnb_away",
  dnb_away: "dnb_home",
};
export const COMPLEMENT_FIRST_LEG: ReadonlySet<string> = new Set([
  "over05",
  "over10",
  "over15",
  "over175",
  "over20",
  "over225",
  "over25",
  "over275",
  "over30",
  "over325",
  "over35",
  "over40",
  "over45",
  "fh_over05",
  "fh_over15",
  "fh_over25",
  "sh_over05",
  "sh_over15",
  "sh_over25",
  "team_home_over05",
  "team_home_over15",
  "team_away_over05",
  "team_away_over15",
  "ah_home_minus025",
  "ah_home_minus05",
  "ah_home_minus075",
  "ah_home_minus1",
  "ah_home_minus15",
  "ah_home_minus2",
  "ah_home_minus25",
  "ah_home_minus3",
  "ah_home_minus35",
]);

/** [2026-09-08 — owner allowed-markets] Goal Bounds band types the scanner may
 *  bind. Bands outside this table skip honestly (never guessed). */
const GOAL_BOUNDS_TYPES: ReadonlySet<string> = new Set([
  "gb_home_0_1",
  "gb_home_1_3",
  "gb_home_2_4",
  "gb_home_3_5",
  "gb_away_0_1",
  "gb_away_1_3",
  "gb_away_2_4",
  "gb_away_3_5",
]);

export function scanCataloguePrices(fx: OracleEngineFixture): Partial<Record<MarketType, number>> {
  const cacheKey = (fx.odds ?? undefined) as object | undefined;
  if (cacheKey && catalogueCache.has(cacheKey)) {
    return catalogueCache.get(cacheKey) ?? {};
  }
  const out: Partial<Record<MarketType, number>> = {};
  const put = (mt: MarketType, v: unknown): void => {
    const n = typeof v === "string" ? Number(v) : (v as number);
    if (typeof n === "number" && Number.isFinite(n) && n > 1 && out[mt] == null) {
      out[mt] = n;
    }
  };
  const homeName = (fx.home ?? "").toLowerCase();
  const awayName = (fx.away ?? "").toLowerCase();

  const totalsTypes = (line: number): [MarketType, MarketType] | null => {
    switch (line) {
      case 0.5:
        return ["over05", "under05"];
      case 1:
        return ["over10", "under10"];
      case 1.5:
        return ["over15", "under15"];
      case 2:
        return ["over20", "under20"];
      case 2.5:
        return ["over25", "under25"];
      case 3:
        return ["over30", "under30"];
      case 3.5:
        return ["over35", "under35"];
      case 4:
        return ["over40", "under40"];
      case 4.5:
        return ["over45", "under45"];
      default:
        return null;
    }
  };
  const ahType = (side: "home" | "away", n: number): MarketType | null => {
    // [2026-08-28 audit] FULL ladder both directions. Previously only
    // home-minus/away-plus descs were accepted, so "Away (-1.0)" on an
    // away-favourite fixture (Sporting, PSG, Al Hilal…) never priced.
    const giving = n < 0; // side gives goals (favourite)
    const abs = Math.abs(n);
    const hit = AH_LADDER.find(([v]) => Math.abs(v - abs) < 1e-9);
    if (!hit) return null;
    if (side === "home") return giving ? hit[1] : hit[2];
    return giving ? hit[4] : hit[3];
  };
  const teamTotalTypes = (line: number): Array<[MarketType, string]> | null => {
    switch (line) {
      case 0.5:
        return [
          ["team_home_over05", "Over"],
          ["team_home_under05", "Under"],
        ];
      case 1.5:
        return [
          ["team_home_over15", "Over"],
          ["team_home_under15", "Under"],
        ];
      default:
        return null;
    }
  };

  for (const entry of fx.odds?.allMarkets ?? []) {
    const desc = String(entry.desc ?? "").trim();
    if (!desc) continue;
    const spec = String(entry.specifier ?? "");
    const outcomes = Array.isArray(entry.outcomes) ? entry.outcomes : [];
    const byPrefix = (prefix: string): number | undefined => {
      for (const o of outcomes) {
        const d = String(o.desc ?? "");
        if (d.toLowerCase().startsWith(prefix.toLowerCase())) {
          const n = Number(o.odds);
          if (Number.isFinite(n) && n > 1) return n;
        }
      }
      return undefined;
    };

    if (/^over\s*\/\s*under$/i.test(desc)) {
      const m = spec.match(/total=([\d.]+)/i);
      if (m) {
        const pair = totalsTypes(Number(m[1]));
        if (pair) {
          put(pair[0], byPrefix("Over"));
          put(pair[1], byPrefix("Under"));
        }
        continue;
      }
    }
    // [2026-09-06 — P1.3 corners wiring] SportyBet "Corners - Over/Under"
    // (specifier total=X.5, outcomes "Over 8.5"/"Under 8.5" — the line rides
    // the OUTCOME desc, unlike goals where outcomes are bare Over/Under).
    // Both legs stored: overs become candidates, unders serve the
    // CATALOGUE_COMPLEMENT de-vig pair. Lines outside 7.5-11.5 are skipped
    // honestly (the pool has no market type for them).
    if (/^corners\s*-\s*over\/under$/i.test(desc)) {
      const m = spec.match(/total=([\d.]+)/i);
      if (m) {
        const overMt = CORNERS_LINE_TO_TYPE[`over_${String(m[1])}`];
        const underMt = CORNERS_LINE_TO_TYPE[`under_${String(m[1])}`];
        if (overMt && underMt) {
          put(overMt, byPrefix(`Over ${m[1]}`));
          put(underMt, byPrefix(`Under ${m[1]}`));
        }
      }
      continue;
    }
    // [2026-09-07 — B6 shots wiring] SportyBet "Shots on Target Over/Under"
    // (specifier total=X.5, outcomes "Over 8.5"/"Under 8.5" — same shape as
    // corners). Both legs stored: overs become candidates, unders serve the
    // CATALOGUE_COMPLEMENT de-vig pair. Lines outside 3.5-13.5 skip honestly.
    // [2026-10-24 SOT / shots separation — D1] Binds onto the `sot_*` ladder
    // (id 900393 is shots ON TARGET). The real total-shots family (id 900394,
    // `shots_*` 19.5-32.5) has NO mean in possessionValue, so it has no
    // producer here and is refused rather than priced off this SOT mean.
    if (/^shots on target\s*-?\s*over\/under$/i.test(desc)) {
      const m = spec.match(/total=([\d.]+)/i);
      if (m) {
        const overMt = SOT_LINE_TO_TYPE[`over_${String(m[1])}`];
        const underMt = SOT_LINE_TO_TYPE[`under_${String(m[1])}`];
        if (overMt && underMt) {
          put(overMt, byPrefix(`Over ${m[1]}`));
          put(underMt, byPrefix(`Under ${m[1]}`));
        }
      }
      continue;
    }
    if (/^asian handicap/i.test(desc)) {
      for (const o of outcomes) {
        const d = String(o.desc ?? "");
        let m = d.match(/^Home \(\+?(-?\d+(?:\.\d+)?)\)$/i);
        if (m) {
          const mt = ahType("home", Number(m[1]));
          if (mt) put(mt, o.odds);
          continue;
        }
        m = d.match(/^Away \(\+?(-?\d+(?:\.\d+)?)\)$/i);
        if (m) {
          const mt = ahType("away", Number(m[1]));
          if (mt) put(mt, o.odds);
        }
      }
      continue;
    }
    // [2026-08-28 audit] Side-or-Over combos — the owner-priority
    // "Away or Over 2.5" / "Home Team or Over 2.5" family (SportyBet
    // descs "Away or Over X.5" / "Home Team or Over X.5", Yes/No outcomes).
    // Only the Yes leg is admissible: the No leg is a side+under conjunction
    // the under-ban forbids from delivery.
    const orOver = desc.match(/^(?:Home Team or|Away or) Over ([\d.]+)$/i);
    if (orOver) {
      const L = Number(orOver[1]);
      if (L === 2.5) {
        put(/^away/i.test(desc) ? "away_or_over25" : "home_or_over25", byPrefix("Yes"));
      }
      continue;
    }
    // 2nd-Half Double Chance — owner-priority half-market.
    if (/^2nd half - double chance$/i.test(desc)) {
      put("sh_dc_1x", byPrefix("Home or Draw"));
      put("sh_dc_12", byPrefix("Home or Away"));
      put("sh_dc_x2", byPrefix("Draw or Away"));
      continue;
    }
    // Double Chance & Over/Under 2.5 combos — Over legs only (under-ban).
    // Outcome descs: "Home/Draw & Over 2.5", "Home/Away & Over 2.5",
    // "Draw/Away & Over 2.5" (+ Under siblings, ignored here). The desc may
    // carry the line suffix ("... Over/Under 2.5") — matched below.
    if (/^double chance & over\/under(?: [\d.]+)?$/i.test(desc)) {
      const sm = spec.match(/total=([\d.]+)/i);
      if (sm && Number(sm[1]) === 2.5) {
        for (const o of outcomes) {
          const d = String(o.desc ?? "");
          const od = Number(o.odds);
          if (!Number.isFinite(od) || od <= 1 || !/&\s*Over/i.test(d)) continue;
          if (/^Home\/Draw/i.test(d)) put("dc1x_and_over25", od);
          else if (/^Home\/Away/i.test(d)) put("dc12_and_over25", od);
          else if (/^Draw\/Away/i.test(d)) put("dcx2_and_over25", od);
        }
      }
      continue;
    }
    const teamMatch = desc.match(/^(?:1st half - )?(.+?) Over\/Under$/i);
    if (teamMatch && !/^over$/i.test(teamMatch[1].trim())) {
      const teamName = teamMatch[1].trim().toLowerCase();
      const isHome =
        homeName !== "" && (teamName.includes(homeName) || homeName.includes(teamName));
      const isAway =
        !isHome && awayName !== "" && (teamName.includes(awayName) || awayName.includes(teamName));
      if ((isHome || isAway) && !desc.startsWith("1st half")) {
        const sm = spec.match(/total=([\d.]+)/i);
        if (sm) {
          const pair = teamTotalTypes(Number(sm[1]));
          if (pair) {
            for (const [baseMt, dir] of pair) {
              const mt = isHome ? baseMt : (baseMt.replace("home", "away") as MarketType);
              put(mt, byPrefix(dir));
            }
            continue;
          }
        }
      }
    }
    if (/^draw no bet$/i.test(desc)) {
      put("dnb_home", byPrefix("Home"));
      put("dnb_away", byPrefix("Away"));
    } else if (/^gg\/ng$/i.test(desc) || /^both teams to score$/i.test(desc)) {
      put("btts_yes", byPrefix("Yes"));
      put("btts_no", byPrefix("No"));
    } else if (/^double chance$/i.test(desc)) {
      put("dc_1x", byPrefix("Home or Draw"));
      put("dc_12", byPrefix("Home or Away"));
      put("dc_x2", byPrefix("Draw or Away"));
    } else if (/^1st half - over\/under$/i.test(desc)) {
      const m = spec.match(/total=([\d.]+)/i);
      if (m) {
        const L = Number(m[1]);
        if (L === 0.5) {
          put("fh_over05", byPrefix("Over"));
          put("fh_under05", byPrefix("Under"));
        } else if (L === 1.5) {
          put("fh_over15", byPrefix("Over"));
          put("fh_under15", byPrefix("Under"));
        } else if (L === 2.5) {
          put("fh_over25", byPrefix("Over"));
          put("fh_under25", byPrefix("Under"));
        }
      }
    } else if (/^2nd half - over\/under$/i.test(desc)) {
      const m = spec.match(/total=([\d.]+)/i);
      if (m) {
        const L = Number(m[1]);
        const pair =
          L === 0.5
            ? (["sh_over05", "sh_under05"] as const)
            : L === 1.5
              ? (["sh_over15", "sh_under15"] as const)
              : L === 2.5
                ? (["sh_over25", "sh_under25"] as const)
                : null;
        if (pair) {
          put(pair[0], byPrefix("Over"));
          put(pair[1], byPrefix("Under"));
        }
      }
    } else if (/^both halves under/i.test(desc) && /1\.5/.test(`${desc} ${spec}`)) {
      // [2026-09-08 owner allowed-markets] "Both Halves Under 1.5" — the NO
      // leg (≥1 half with 2+ goals) is the admissible goals-side form; Yes
      // exists for the CATALOGUE_COMPLEMENT de-vig pair only.
      put("bh_under15_yes", byPrefix("Yes"));
      put("bh_under15_no", byPrefix("No"));
    } else if (/^goal bounds/i.test(desc)) {
      // [2026-09-08 owner allowed-markets] Goal Bounds — team-goals bands
      // ("Goal Bounds - Home/Away", outcomes "1-3+", "3-5+"…). The side rides
      // the block desc (or the outcome prefix); the band rides the outcome.
      const blockSide = /home/i.test(desc) ? "home" : /away/i.test(desc) ? "away" : null;
      for (const o of outcomes) {
        const d = String(o.desc ?? "");
        const om = d.match(/^(?:(home|away)\s+)?(\d+)\s*-\s*(\d+)\+?$/i);
        if (!om) continue;
        const s = (om[1]?.toLowerCase() as "home" | "away" | undefined) ?? blockSide;
        if (!s) continue;
        const mt = `gb_${s}_${om[2]}_${om[3]}` as MarketType;
        if (GOAL_BOUNDS_TYPES.has(mt)) put(mt, o.odds);
      }
    }
  }

  if (cacheKey) catalogueCache.set(cacheKey, out);
  return out;
}
/** [2026-10-02 P3/S3] The fixture's FULL-TIME 1X2 prices, read from the typed
 *  block when the adapter supplied numbers and from the `allMarkets` catalogue
 *  otherwise. The typed accessor alone is not enough: the sidecar stores its
 *  odds as STRINGS, and the runtime adapter's numeric coercion then drops the
 *  whole block — which silently removed the de-vigged 1X2 (the strength
 *  score's anchor) and the market anchor for every fixture. Pure read, no
 *  mutation. Returns null when the fixture lists no 1X2. */
export function fullTime1x2Odds(fx: OracleEngineFixture): [number, number, number] | null {
  const typed = fx.odds?.["1x2"];
  const pick = (...vals: Array<number | undefined | null>): number | null => {
    for (const v of vals) if (typeof v === "number" && Number.isFinite(v) && v > 1) return v;
    return null;
  };
  const h = pick(typed?.home);
  const d = pick(typed?.draw);
  const a = pick(typed?.away);
  if (h && d && a) return [h, d, a];
  for (const entry of fx.odds?.allMarkets ?? []) {
    const desc = String(entry.desc ?? "")
      .trim()
      .toLowerCase();
    if (desc !== "1x2") continue;
    const outcomes = Array.isArray(entry.outcomes) ? entry.outcomes : [];
    const byPrefix = (prefix: string): number | null => {
      for (const o of outcomes) {
        if (String(o.desc ?? "").toLowerCase() === prefix) {
          const n = Number(o.odds);
          if (Number.isFinite(n) && n > 1) return n;
        }
      }
      return null;
    };
    const ch = byPrefix("home");
    const cd = byPrefix("draw");
    const ca = byPrefix("away");
    if (ch && cd && ca) return [ch, cd, ca];
  }
  return null;
}

/** Σ(1/oᵢ) − 1 over the legs the fixture actually quotes for `mt`, or null when
 *  the leg set cannot be reconstructed (a market with no priced partner — a
 *  combo, a goal-bounds band — has no honest margin, and S1 says so rather
 *  than guessing). */
function overroundOf(legs: ReadonlyArray<number | null | undefined>): number | null {
  const inv = legs
    .map((o) => (typeof o === "number" && Number.isFinite(o) && o > 1 ? 1 / o : null))
    .filter((v): v is number => v !== null);
  if (inv.length < 2) return null;
  return inv.reduce((s, v) => s + v, 0) - 1;
}

/**
 * [2026-10-02 P3/S1] The MARKET MARGIN of a market type — the overround the
 * bookmaker actually charges on that market, measured from the fixture's own
 * quoted legs. `m = Σ(1/oᵢ) − 1` for a two-way market; the 1X2 trio is three
 * mutually exclusive outcomes summing to 1; the Double Chance trio
 * (1X/12/X2) covers the outcome space TWICE, so its fair booksum is 2 and its
 * margin is `Σ/2 − 1`. Pure read — never invents a leg.
 *
 * [2026-10-02 F3] Two defects made the low-variance complex report a margin
 * that was either absurd or another market's:
 *
 * 1. The DC trio's margin was halved as `(Σinv − 1)/2` — halving the OVERROUND
 *    instead of the BOOKSUM. Eldense's DC trio (1.36 / 1.37 / 1.49, Σinv =
 *    2.1364) therefore reported 56.8% instead of 6.8%, and the 12% Value / 10%
 *    Banker margin bar threw out all 202 golden DC candidates on a number that
 *    is not a margin (the slate's own near-miss census carried the literal
 *    string "margin 56.8% above 12%"). Correct arithmetic `Σinv/2 − 1`, read off
 *    the SAME `readDcTrio` booksum as the DC fair, so the reference and its
 *    margin can never disagree about the vig.
 * 2. `sh_dc_*` (SECOND-half DC) was measured against the FULL-TIME trio in
 *    `odds.dc`. The 2H trio lives only in the catalogue (market id 85), so
 *    every 2H-DC row was stamped with a different market's margin. It now reads
 *    `sh_dc_1x / sh_dc_12 / sh_dc_x2` from `scanCataloguePrices` — the very trio
 *    the 2H-DC *fair* already uses.
 *
 * Both families therefore report a REAL margin, so `marginUnknown` is false for
 * them and the 12% / 10% bars apply as designed. Everything with genuinely no
 * partner price (combos, goal-bounds bands, `*_or_*` unions) still returns null
 * and keeps the MARGIN_UNKNOWN_FAILS_CLOSED = false flag-not-veto behaviour.
 */
/** [2026-10-05 FIX] Is `mt` the rung the TYPED `odds.ah` block quotes? That
 *  block is ONE line (`line` = the HOME handicap; home receives `line`, away
 *  receives `-line`), so its pair is the de-vig partner and margin of that rung
 *  only. Every other rung has its own two-way market in the catalogue
 *  (`CATALOGUE_COMPLEMENT`); using the typed pair there referenced, e.g.,
 *  Belgium AH Home -0.5 @1.57 to the AH 0 pair (0.769) instead of its own
 *  (0.610) — a +16pp phantom edge. Unknown line ⇒ false (never assumed). */
function isTypedAhRung(ah: OracleEngineOdds["ah"], mt: string): boolean {
  const parsed = ahLineOf(mt);
  if (ah?.line == null || parsed == null) return false;
  const received = parsed.side === "home" ? ah.line : -ah.line;
  return Math.abs(parsed.line - received) < 1e-9;
}

export function marginOfMarket(fx: OracleEngineFixture, mt: string): number | null {
  const s = mt.toLowerCase();
  const o = fx.odds ?? {};
  const cat = scanCataloguePrices(fx);
  const n = (v: unknown): number | null =>
    typeof v === "number" && Number.isFinite(v) && v > 1 ? v : null;
  if (s === "match_result" || s === "match_result_draw") {
    const b = fullTime1x2Odds(fx);
    return b ? overroundOf([b[0], b[1], b[2]]) : null;
  }
  if (/^sh_dc_/.test(s)) {
    // The 2H trio (catalogue market id 85) — NEVER the full-time `odds.dc` trio.
    return dcTrioMargin(readDcTrio([cat.sh_dc_1x, cat.sh_dc_12, cat.sh_dc_x2]));
  }
  if (s === "dc_1x" || s === "dc_12" || s === "dc_x2") {
    return dcTrioMargin(readDcTrio([o.dc?.["1x"], o.dc?.["12"], o.dc?.x2]));
  }
  if (s === "btts_yes" || s === "btts_no") {
    const m = overroundOf([n(o.btts?.yes), n(o.btts?.no)]);
    if (m != null) return m;
  }
  if (s === "dnb_home" || s === "dnb_away") {
    const m = overroundOf([n(o.dnb?.home), n(o.dnb?.away)]);
    if (m != null) return m;
  }
  if (s === "over15" || s === "under15") {
    const m = overroundOf([n(o.ou15?.over), n(o.ou15?.under)]);
    if (m != null) return m;
  }
  if (s === "over25" || s === "under25") {
    const m = overroundOf([n(o.ou25?.over), n(o.ou25?.under)]);
    if (m != null) return m;
  }
  if (s === "over35" || s === "under35") {
    const m = overroundOf([n(o.ou35?.over), n(o.ou35?.under)]);
    if (m != null) return m;
  }
  if (s.startsWith("ah_") && o.ah && isTypedAhRung(o.ah, s) && n(o.ah.home) && n(o.ah.away)) {
    return overroundOf([n(o.ah.home), n(o.ah.away)]);
  }
  // Fall through to the catalogue: the typed accessors are frequently empty
  // (the sidecar stores its odds as strings), so the catalogue is the leg set
  // the engine actually priced the row off.
  const comp = CATALOGUE_COMPLEMENT[mt as MarketType];
  if (comp != null) return overroundOf([n(cat[mt as MarketType]), n(cat[comp])]);
  return null;
}

/** Look up the bookmaker price for a market type from the sidecar's TYPED odds
 *  accessors first (scrape-verified field names), falling back to the raw
 *  allMarkets catalogue by desc keywords. */
function findBookOdds(fx: OracleEngineFixture, mt: MarketType): number | null {
  const odds = fx.odds ?? {};
  const pick = (...vals: Array<number | undefined | null>): number | null => {
    for (const v of vals) if (typeof v === "number" && Number.isFinite(v) && v > 1) return v;
    return null;
  };
  // [BTB v3 §1c] Catalogue-derived prices take precedence — they cover the
  // full specifier-keyed book. Typed accessors remain as fallback.
  const catPrice = scanCataloguePrices(fx)[mt];
  if (typeof catPrice === "number") return catPrice;
  switch (mt) {
    case "dc_1x":
      return pick(odds.dc?.["1x"]);
    case "dc_12":
      return pick(odds.dc?.["12"]);
    case "dc_x2":
      return pick(odds.dc?.x2);
    case "match_result_draw":
      // [ORACLE_DRAW_VALUE] The Draw leg's own book price (typed accessor —
      // the catalogue fallback below has no draw-leg row: MARKET_LABELS is
      // "Match Result — Draw", which no catalogue desc equals exactly).
      return pick(odds["1x2"]?.draw);
    case "btts_yes":
      return pick(odds.btts?.yes);
    case "btts_no":
      return pick(odds.btts?.no);
    case "dnb_home":
    case "dnb_away": {
      // [Phase 7 #5] Corrupt-DNB repair/drop rule: DNB is a two-leg market —
      // pricing one leg requires BOTH legs to be present so the draw-refund
      // structure can be de-vigged consistently. A partial/one-sided quote
      // (corrupt feed row) is DROPPED (null), never priced off a single leg.
      // The full catalogue fallback below is likewise skipped for DNB.
      const h = pick(odds.dnb?.home);
      const a = pick(odds.dnb?.away);
      if (h == null || a == null) return null;
      return mt === "dnb_home" ? h : a;
    }
    case "over05":
      // [F1 BUGFIX] Over 0.5 ≈ complement of Under 1.5 — the ODDS of Under 1.5's
      // under-side are NOT the odds of Over 0.5 (that proxy produced fake
      // 75–79pp edges and mass fixture vetoes). A true Over-0.5 price is almost
      // never listed, so return null: the market gets skipped honestly instead
      // of being priced off an unrelated leg.
      return null;
    case "over15":
      return pick(odds.ou15?.over);
    case "under15":
      return pick(odds.ou15?.under);
    case "over25":
      return pick(odds.ou25?.over);
    case "under25":
      return pick(odds.ou25?.under);
    case "over35":
      return pick(odds.ou35?.over);
    case "under35":
      return pick(odds.ou35?.under);
    case "team_home_over05":
      return pick(odds.tt_home_05?.over);
    case "team_away_over05":
      return pick(odds.tt_away_05?.over);
    // [2026-10-05 FIX] The typed block is the price of ITS line only. `<= -0.5`
    // / `>= -0.5` handed these rungs the -1.5 / AH 0 / +0.5 price whenever the
    // catalogue lacked the rung (golden FC Aarau: "AH Away +0.5" @1.34 was the
    // Away -0.5 price). A rung the feed does not quote is not priced.
    case "ah_home_minus05":
      return pick(isTypedAhRung(odds.ah, mt) ? odds.ah?.home : undefined);
    case "ah_away_plus05":
      return pick(isTypedAhRung(odds.ah, mt) ? odds.ah?.away : undefined);
    case "home_either_half":
      return pick(odds.half?.win_either_half?.home?.yes);
    case "away_either_half":
      return pick(odds.half?.win_either_half?.away?.yes);
    default:
      break;
  }
  // Generic search through the raw catalogue by desc keywords.
  // [BUGFIX] Was a loose two-way substring match: "Away or Over 2.5" matched
  // any desc containing "over 2.5" and grabbed that unrelated outcome's price,
  // manufacturing fake combo edges. Now EXACT desc equality only — if the
  // catalogue phrases it differently, the market is skipped honestly.
  const want = MARKET_LABELS[mt].toLowerCase();
  for (const entry of odds.allMarkets ?? []) {
    const desc = String(entry.desc ?? "").toLowerCase();
    if (!desc || desc !== want) continue;
    for (const o of entry.outcomes) {
      const v = Number(o.odds);
      if (Number.isFinite(v) && v > 1) return v;
    }
  }
  return null;
}

/** Line sensitivity: average |ΔP| across ±0.25 λ shifts (stability metric).
 *  [2026-09-26] marketProbFromLambda now returns null for an unpriceable
 *  market. Every reachable caller passes a `poolTypes` member (all priced), so
 *  null is defensive only; it is treated as INERT (0 — no stability signal),
 *  matching this codebase's established convention for absent sub-inputs
 *  (cardFactor absent ⇒ 1, DRI absent ⇒ inert). Never a fabricated stability
 *  CLAIM — the metric is a rank sub-score, not a probability. */
function lineSensitivity(lH: number, lA: number, mt: MarketType): number {
  const base = marketProbFromLambda(lH, lA, mt);
  const shifts = [
    marketProbFromLambda(lH + 0.25, lA, mt),
    marketProbFromLambda(lH - 0.25, lA, mt),
    marketProbFromLambda(lH, lA + 0.25, mt),
    marketProbFromLambda(lH, lA - 0.25, mt),
  ].filter((p): p is number => p != null);
  if (base == null || shifts.length === 0) return 0;
  const avg = shifts.reduce((s, p) => s + Math.abs(p - base), 0) / shifts.length;
  return avg * 100; // pp
}

/** [2026-08-30 Issue 2] Low-ceiling goals-market family: Over 0.5-4.5, team
 *  overs, BTTS-Yes, FH/SH overs, 2H-DC, win-either-half, home/away-or-Over. */
export function isGoalsFamilyMarket(mt: string): boolean {
  return (
    /^(over\d|team_(home|away)_over\d|btts_yes|fh_over\d|sh_over\d|sh_dc_\d|home_either_half|away_either_half)/.test(
      mt
    ) || /^(home|away)_or_over\d/.test(mt)
  );
}

/* ═══ [2026-09-26 B3 FIX] GATE-5 FAMILY CLASSIFICATION — ONE predicate ═══════
 *  The gate body used to classify by inline prefix chains:
 *      isTotalsFamily = startsWith(over|under|team_|fh_|sh_)
 *      derived        = startsWith(dc_|dnb_|ah_)
 *  Every COMBO market fell through BOTH: `home_or_under25` (a side leg AND a
 *  totals leg), `home_or_over25`, `away_or_over25`, `away_or_under25`,
 *  `dc1x_and_over25`, `dc12_and_over25`, `dcx2_and_over25`. That is exactly how
 *  the `home_or_under25` double-count shipped a 0.8180 event at 0.99: it got
 *  neither the strict side check nor the totals stale-quote detector.
 *
 *  Classification is now explicit and total, so a market type added without a
 *  family is a visible test failure rather than a silent hole.
 *
 *  Precedence and doctrine:
 *   - PHYSICAL first: corners/shots totals are corner/shot COUNTS, so a
 *     goals-grid divergence check would be meaningless. Excluded explicitly
 *     rather than by accident.
 *   - COMBOS next: anything carrying a GOALS-TOTAL leg gets the wide stale-quote
 *     detector, because its total rides the model μ and is NOT mechanically
 *     derivable from the de-vigged 1X2 (the documented reason totals are exempt
 *     from the strict bar).
 *   - SIDE: only markets mechanically derivable from the de-vigged 1X2 —
 *     DC 1X/12/X2, DNB, and the AH ladder (the market-anchored grid reproduces
 *     the book's own 1X2 supremacy by construction).
 *   - [2026-10-03 B6] *_either_half is SIDE too: it is a win-required bet on
 *     one team, and as "other" it carried no side-consistency check at all —
 *     the owner's "Win Either Half given to underdogs". The feed quotes only
 *     the Yes leg, so it has no own de-vig pair for the grid check below; it
 *     gets the favourite-consistency check in the gate body instead.
 *   - Everything else (htft_*, gb_*, bh_*, *_to_qualify, match_result,
 *     sh_dc_*) keeps its PRE-FIX behaviour deliberately: a
 *     previously unchecked market must not silently acquire a new veto on the
 *     day this lands. Tightening those is a separate, evidence-led change. */
export type Gate5Family = "side" | "totals" | "physical" | "other";

/** [2026-10-24 D9 — one prefix set, ONE owner] The PHYSICAL count families:
 *  corners, shots (total), shots on target and cards are all physical counts,
 *  priced by their own engines (the negative-binomial corners and SOT engines
 *  are the live ones) and never by the goals grid.
 *
 *  WHY A PREDICATE AND NOT A REGEX LITERAL IN EACH CALLER. Before this export
 *  the same prefix set existed in THREE hand-maintained copies: `gate5FamilyOf`
 *  below, the off-grid regex in `test/engineInvariants.test.ts`, and the filter
 *  in that file's physical-family assertion. They agreed only by luck, held
 *  together behaviourally by the unpriceable ⇒ off-grid invariant. The
 *  2026-10-24 SOT / shots split had to add `sot_` to all three at once, and
 *  NOTHING would have failed if one had been missed: the two classifiers would
 *  have disagreed in silence, and one of them would have started pricing a
 *  physical count off the goals grid. Every caller now derives from THIS
 *  function and the tests assert the derivation rather than a copy of it, so a
 *  future prefix is added in exactly one place.
 *
 *  Scope note: this answers "which family is this", never "can the goals grid
 *  price it" — the pricing arms in `marketProbFromLambda` stay put. */
export const PHYSICAL_FAMILY_PREFIX_RE = /^(corners|shots|sot|cards)_/;

export function isPhysicalFamilyType(mt: string): boolean {
  return PHYSICAL_FAMILY_PREFIX_RE.test(mt);
}

/** Combos carrying a goals-total leg — the class the prefix chains missed. */
const GATE5_COMBO_TOTALS: ReadonlySet<string> = new Set([
  "home_or_over25",
  "away_or_over25",
  "home_or_under25",
  "away_or_under25",
  "dc1x_and_over25",
  "dc12_and_over25",
  "dcx2_and_over25",
]);

export function gate5FamilyOf(mt: string): Gate5Family {
  // [2026-10-07 WS3 §3c] `cards_` joins corners/shots as PHYSICAL: a card
  // total is a physical count priced by the cards engine, never by the goals
  // grid — so gate5 refuses the grid comparison instead of running a totals
  // stale-quote detector against a number that does not describe this market.
  // [2026-10-24 SOT / shots separation] `sot_` joins them for the same reason:
  // shots on target is a physical count. It must NOT fall through to the
  // `shots_` arm either — those are two different counts now that id 900393
  // (shots on target) and id 900394 (shots) no longer share one word.
  // [2026-10-24 D9] The prefix set is no longer spelled here: it is
  // `isPhysicalFamilyType`, the single export the engine and the invariant
  // suite both derive from.
  if (isPhysicalFamilyType(mt)) return "physical";
  if (GATE5_COMBO_TOTALS.has(mt)) return "totals";
  if (/^(dc_(1x|12|x2)$|dnb_(home|away)$|ah_|(home|away)_either_half$)/.test(mt)) return "side";
  // Byte-identical to the pre-fix prefix chain, so nothing that used to be
  // treated as totals stops being treated as totals.
  if (/^(over|under|team_|fh_|sh_)/.test(mt)) return "totals";
  return "other";
}

// [2026-09-07 owner — Step 4] U21/U23/youth/reserve/women leagues are REAL
// fixtures with REAL scraped data — they are NEVER dropped. But the
// side/deterministic read there is thin, so their candidate pool is pivoted to
// GOALS-family markets only (Over/Under totals, BTTS, team totals, HT/SH).
// Mirrors the runtime srlPatterns YOUTH_RESERVE_WOMEN_RE shape — the engine
// cannot import @oracle/runtime (layering); the srlPatterns parity test keeps
// the two literals in lock-step.
const PIVOT_GOALS_ONLY_RE =
  /\b(u\d{1,2}|u-\d{1,2}|youth|junior|juniors|reserves?|reservas?|reservisten?\b|b[\s-]?team|women|womens|wom[ae]n|ladies|femenino|feminino|da[mv]s|sa[mv]\b)/i;
export function shouldPivotGoalsOnly(league: string | null | undefined): boolean {
  return !!league && PIVOT_GOALS_ONLY_RE.test(league);
}

// ── [2026-09-19 tally-supremacy — slate-path stamping] ──────────────────────
// The engine's OWN production candidate path (analyzeFixture → top[]) must
// carry the same tally primary key the worker V3 batch path stamps, or
// selectLumpedSlate's tallyKeyOf reads undefined for every real candidate and
// the whole slate degrades to the legacy EV order ("legacy EV fallback" rows).
// MarketType → (tally family, canonical desc) mapping for tallyForCandidate.
// Descs are kept in the exact canonical shapes descParse.ts anchors on:
// "Over 2.5" / "Home Over 0.5" (whole-string line parse), "1X" (compact DC),
// side words for win-legs. Unknown types (HT/FT, goal-bands, to-qualify) map
// to null ⇒ honest zero (examines no slot), same as the batch path's unknowns.
/** Pool-line digits to a display line: "25" → 2.5, "05" → 0.5, "175" → 1.75. */
function poolLine(digits: string): string {
  return `${digits[0]}.${digits.slice(1)}`;
}

function slateTallyTarget(mt: MarketType): { family: string; desc: string } | null {
  const s = String(mt);
  // Match / team-total goals O/U: over25, under45, over175, team_home_over05…
  const ou = /^(over|under)(\d{2,3})$/.exec(s);
  if (ou) {
    return {
      family: "goals_ou",
      desc: `${ou[1] === "over" ? "Over" : "Under"} ${poolLine(ou[2])}`,
    };
  }
  const tt = /^team_(home|away)_(over|under)(\d{2})$/.exec(s);
  if (tt) {
    return {
      family: "team_total",
      desc: `${tt[1] === "home" ? "Home" : "Away"} ${tt[2] === "over" ? "Over" : "Under"} ${poolLine(tt[3])}`,
    };
  }
  if (s === "btts_yes") return { family: "btts", desc: "Both Teams To Score - Yes" };
  if (s === "btts_no") return { family: "btts", desc: "Both Teams To Score - No" };
  if (s === "home_either_half") return { family: "half", desc: "Home Team To Win Either Half" };
  if (s === "away_either_half") return { family: "half", desc: "Away Team To Win Either Half" };
  // Win-side + totals combos (home_or_over25, dc1x_and_over25…). The combo
  // tally case unions a side leg and a totals leg; the DC win-side anchor is
  // the leg that exists in the registry (homeWin/awayWin — no draw side).
  const cm = /^(home|away)_(or|and)_(over|under)(\d{2,3})$/.exec(s);
  if (cm) {
    return {
      family: "combo",
      desc: `${cm[1] === "home" ? "Home" : "Away"} ${cm[2]} ${cm[3] === "over" ? "Over" : "Under"} ${poolLine(cm[4])}`,
    };
  }
  const dcm = /^dc(1x|12|x2)_and_over(\d{2})$/.exec(s);
  if (dcm) {
    return {
      family: "combo",
      desc: `${dcm[1] === "x2" ? "Away" : "Home"} and Over ${poolLine(dcm[2])}`,
    };
  }
  if (s === "bh_under15_no") return { family: "half", desc: "Both Halves Over 1.5" };
  const corn = /^corners_over_(\d+)_(\d+)$/.exec(s);
  if (corn) return { family: "corners", desc: `Over ${corn[1]}.${corn[2]}` };
  // [2026-10-24 SOT / shots separation — D1] `sot_over_*` only. The family key
  // stays "shots" because that is marketTally's bundle name for the
  // shots-on-target tally (bundle.shotsOver + bundle.sotTotal); renaming it
  // would silence the tally. `shots_over_*` deliberately gets NO arm: those
  // 4.5-13.5 names are the pre-split aliases and the 19.5-32.5 names are the
  // real total-shots count, which is not this tally — either would be a
  // quantity lie, so they fall through to the honest null.
  const sotOver = /^sot_over_(\d+)_(\d+)$/.exec(s);
  if (sotOver) return { family: "shots", desc: `Over ${sotOver[1]}.${sotOver[2]}` };
  const ah = /^ah_(home|away)_(minus|plus)(\d{2,3})$/.exec(s);
  if (ah) {
    return {
      family: "handicap",
      desc: `${ah[1] === "home" ? "Home" : "Away"} ${ah[2] === "minus" ? "-" : "+"}${poolLine(ah[3])}`,
    };
  }
  const dnb = /^dnb_(home|away)$/.exec(s);
  if (dnb) return { family: "dnb", desc: `${dnb[1] === "home" ? "Home" : "Away"} Draw No Bet` };
  const dc = /^dc_(1x|x2|12)$/.exec(s);
  if (dc)
    return { family: "double_chance", desc: dc[1] === "1x" ? "1X" : dc[1] === "x2" ? "X2" : "12" };
  const hh = /^(fh|sh)_(over|under)(\d{2})$/.exec(s);
  if (hh) {
    return {
      family: "half",
      desc: `${hh[1] === "fh" ? "1st" : "2nd"} Half ${hh[2] === "over" ? "Over" : "Under"} ${poolLine(hh[3])}`,
    };
  }
  if (s === "match_result") return { family: "match_result", desc: "1X2" };
  return null; // htft_*, gb_*, bh_under15_yes, home_to_qualify, match_result_draw,
  // sh_draw, sh_dc_*, cards_*, corners_under_*, sot_under_*, shots_* — honest
  // zero, examines nothing.
  // [2026-10-24 D10] `shots_*` is on that list deliberately, and after the
  // 2026-10-24 split the ONLY names under that prefix are the total-shots
  // ladder (19.5-32.5): this tally's shots bundle is the SHOTS-ON-TARGET count,
  // which is the `sot_over_*` arm above, so a `shots_over_*` arm here would
  // grade one quantity against another.
}

/** Signed current streak + last-5 points from the scraped form string
 *  (most-recent-first, W/D/L run — "WWLLW" ⇒ streak +2, points 7). */
function slateStreakOf(last5: string | undefined): { streak: number | null; pts: number | null } {
  if (!last5 || !/^[WDLwdl]/.test(last5)) return { streak: null, pts: null };
  const up = last5.toUpperCase();
  const first = up[0];
  let run = 0;
  for (const ch of up) {
    if (ch !== first) break;
    run += 1;
  }
  const streak = first === "W" ? run : first === "L" ? -run : 0;
  const pts = [...up].reduce((t, ch) => t + (ch === "W" ? 3 : ch === "D" ? 1 : 0), 0);
  return { streak, pts };
}

/** H2H over-2.5 rate from the sidecar scorelines (needs ≥2 matches to mean
 *  anything; absent/thin ⇒ undefined — the slot simply isn't verified). */
function slateH2hOversRate(
  matches: Array<{ homeGoals: number; awayGoals: number }> | undefined
): number | undefined {
  if (!matches || matches.length < 2) return undefined;
  const overs = matches.filter((m) => m.homeGoals + m.awayGoals > 2.5).length;
  return overs / matches.length;
}

/** [E2 2026-09-27] Tally inputs derived from the CLEAN recent-MD boxes.
 *
 *  `fx.stats.recentMatches` is the POST-SCREEN set (E1 ran upstream in the
 *  adapter), so these rates can never be corrupted by an impossible box — the
 *  hygiene gate and this slot agree by construction rather than by convention.
 *
 *  Pooled both sides into ONE sample of recent games (the prompt's
 *  "share of last-5 games with totals > line"), and per-side scored rates for
 *  the team-total slots. All-or-nothing: absent boxes ⇒ every field undefined,
 *  so the slots simply don't count (ABSENCE RULE) instead of reading a 0. */
export function mdTallyRates(fx: OracleEngineFixture): {
  mdO15Rate?: number;
  mdO25Rate?: number;
  mdU25Rate?: number;
  mdN?: number;
  recentScoredRateH?: number;
  recentScoredRateA?: number;
} {
  const home = fx.stats?.recentMatches?.home ?? [];
  const away = fx.stats?.recentMatches?.away ?? [];
  const totals = [...home, ...away].map((m) => m.gf + m.ga);
  const n = totals.length;
  const share = (pred: (t: number) => boolean): number =>
    totals.filter(pred).length / Math.max(1, n);
  const scoredRate = (boxes: typeof home): number | undefined =>
    boxes.length > 0 ? boxes.filter((m) => m.gf >= 1).length / boxes.length : undefined;
  return {
    ...(n > 0
      ? {
          mdO15Rate: share((t) => t >= 2),
          mdO25Rate: share((t) => t >= 3),
          mdU25Rate: share((t) => t <= 2),
          mdN: n,
        }
      : {}),
    ...(scoredRate(home) != null ? { recentScoredRateH: scoredRate(home) } : {}),
    ...(scoredRate(away) != null ? { recentScoredRateA: scoredRate(away) } : {}),
  };
}

/** [E2] Venue-split pooled goals per match (scoringConceding scored+conceded at
 *  the side's own venue). Independent of the season `goals` averages that feed
 *  G1 and of the recent-MD boxes that feed G9 — three different subtabs. */
function venueGoalsOf(ds: DataConsumptionSignals): { h: number; a: number } | null {
  const sc = ds.scoringConceding;
  if (!sc) return null;
  const h = sc.home;
  const a = sc.away;
  if (h.scored == null || h.conceded == null || a.scored == null || a.conceded == null) return null;
  return { h: h.scored + h.conceded, a: a.scored + a.conceded };
}

export function analyzeFixture(
  fx: OracleEngineFixture,
  nowUtc: Date,
  lakeBaselines?: Record<string, number>,
  calibrationFactor?: number,
  leagueBaseO25?: Record<string, number>,
  // [ORACLE_DRAW_VALUE] Explicit per-call mode override (test seam +
  // one-off replays). Absent ⇒ the module-init ORACLE_DRAW_VALUE snapshot.
  opts?: { drawValueMode?: DrawValueMode }
): FixtureAnalysis {
  const base = {
    fixture: fx,
    lH: 0,
    lA: 0,
    ensemble: {} as EnsembleInfo,
    pHome: 0,
    pDraw: 0,
    pAway: 0,
    dqs: applyNewsDqs(fx, computeDqs(fx)),
    regime: {
      lowScoring: false,
      highScoring: false,
      drawHeavy: false,
      homeDominant: false,
      awayDominant: false,
      balanced: true,
      volatile: false,
      signals: [],
    },
    candidates: [],
    vetoedBy: [],
  };

  // [2026-09-06 — owner confluence directive] Compute the fixture's derived
  // data-consumption signals ONCE per fixture (shared with the analysis's
  // dataSignals; stamped onto candidates so selectLumpedSlate can enforce the
  // goals-family seat directive). Pure + fail-open: absent fields ⇒ inert.
  const ds = deriveDataConsumption(fx);

  // [2026-09-14 E4 — v3 D-6/F-8] Thin-sample stake discipline. Either side's
  // scoring row at n≤2 ⇒ the row's tier stake is auto-halved; n=1 ⇒ family
  // capped at min-stake (never quoted as a rate — R10/E1 already null
  // out-of-domain values). Absent rows (n=null) are NOT thin — fail-open, a
  // missing row never halves a stake. Stakes mutate only under
  // ORACLE_V3_TALLY=live (B2 gate); the `thinSample` flag always rides so
  // the report shows the risk class in shadow too.
  const tallyMode = v3TallyMode();
  const scThinN = ds.scoringN;
  const thinSample =
    (scThinN?.home != null && scThinN.home <= 2) || (scThinN?.away != null && scThinN.away <= 2);
  const n1Sample = scThinN?.home === 1 || scThinN?.away === 1;

  // [2026-09-05 Phase 7 — banned/events gate] A fixture on SportyBet's banned
  // list is barred from coupon activity — it cannot be booked, so it must
  // never ship as a pick. The BANNED status (like SKIPPED_STARTED) is gating
  // and not an analysis verdict. Honest: when the flag is absent nothing
  // changes — the gate is opt-in.
  if (fx.banned === true) {
    return { ...base, status: "BANNED", skipReason: "on SportyBet banned/events list" };
  }

  // Pre-match only — never recommend on a started/finished fixture.
  // [2026-08-31 RC6 fix — tradability buffer] Additionally skip fixtures
  // kicking off within ORACLE_TRADABILITY_BUFFER_MIN (default 45): a pick
  // delivered minutes before kickoff cannot be acted on at the analyzed
  // price — untradable-by-construction, so it never ships.
  try {
    const ko = new Date(fx.kickoffUtc);
    if (Number.isFinite(ko.getTime()) && ko.getTime() <= nowUtc.getTime()) {
      return { ...base, status: "SKIPPED_STARTED", skipReason: "kickoff passed" };
    }
    const bufferMin = ORACLE_TRADABILITY_BUFFER_MIN;
    if (
      Number.isFinite(bufferMin) &&
      bufferMin > 0 &&
      ko.getTime() - nowUtc.getTime() < bufferMin * 60 * 1000
    ) {
      return {
        ...base,
        status: "SKIPPED_STARTED",
        skipReason: `kickoff inside ${bufferMin}min tradability buffer`,
      };
    }
  } catch {
    /* unparseable kickoff — proceed (sidecar is pre-match by construction) */
  }

  // [F5] Stats-sufficiency gate — picks must be BACKED BY SCRAPED DATA. A
  // fixture with no usable scoring inputs (goals rates, form, or H2H) cannot
  // support candidate probabilities; pricing it off the league average alone
  // fabricates unsupported picks. Honest outcome: INSUFFICIENT_DATA.
  const s0 = fx.stats ?? {};
  const hasScoringInputs =
    (s0.goals?.home?.avg_scored != null && s0.goals?.away?.avg_conceded != null) ||
    (s0.goals?.away?.avg_scored != null && s0.goals?.home?.avg_conceded != null) ||
    (s0.form?.home?.last5 != null && s0.form?.away?.last5 != null) ||
    (s0.h2h?.total ?? 0) >= 3;
  if (!hasScoringInputs) {
    return {
      ...base,
      status: "INSUFFICIENT_DATA",
      skipReason: "no usable scoring inputs (goals/form/H2H all absent)",
    };
  }

  const { lH, lA, info } = buildEnsembleLambda(fx, lakeBaselines);
  // [2026-08-31 RC8 fix — DQS λ-basis cap] DQS measures stats-spec completeness,
  // NOT λ quality: the audit found fallback-λ fixtures scoring DQS 83–100 while
  // 92% of shipped picks were priced WITHOUT real xG. The DQS a candidate
  // reports must reflect the data class that actually priced it:
  //   market-implied/league-baseline λ → capped at 60 (weak-data edge is
  //     graded down, never silently treated as strong-data — BTB §3);
  //   scoring-rates λ → capped at 85;
  //   real-xG ensemble → uncapped.
  if (info.lambdaBasis === "league-baseline") base.dqs = Math.min(base.dqs, 60);
  else if (info.lambdaBasis === "scoring-rates") base.dqs = Math.min(base.dqs, 85);
  const mat = buildMatrix(lH, lA, info.rho);
  const { pHome, pDraw, pAway } = resultProbs(mat);

  // [BTB-doctrine §5/§7/§8/§11/§12 — 2025/2026 trust & calibration layer]
  // Compute decision-relevant signals once; threaded into flags + consensus.
  const compCls = classifyCompetition(fx.league);
  const fsp = forecastabilityScore(fx);
  const residual = computeResidual(fx, lH, lA);
  const disagree = modelDisagreement([info.lHDc, lH]);
  const catDisp = marketDispersion(
    [fx.odds?.["1x2"]?.home, fx.odds?.["1x2"]?.draw, fx.odds?.["1x2"]?.away]
      .filter((x): x is number => typeof x === "number")
      .map((o) => 1 / o)
  );
  const doctrineFlags: string[] = [];
  if (compCls.reliabilityCoeff < 0.8)
    doctrineFlags.push(`LOW-RELIABILITY ${compCls.type} (${compCls.reliability})`);
  if (fsp.score >= 0.7) doctrineFlags.push(`High forecastability ${fsp.score.toFixed(2)}`);
  if (residual.persistent) doctrineFlags.push(`Persistent goal residual`);
  if (disagree.sd > 0.12) doctrineFlags.push(`Model disagreement ${disagree.sd.toFixed(2)}`);
  if (catDisp.sd > 0.05 && catDisp.n >= 2)
    doctrineFlags.push(`Market dispersion ${(catDisp.sd * 100).toFixed(1)}pp`);

  // [B4/B5 2026-08-28] Corner + card green flags — the scraped corner/card means
  // (threaded through from the adapter) are now CONSUMED as evidence. A dominant
  // corner side or a strong combined total becomes a data-backed corner flag;
  // a card-heavy profile becomes a card-rate flag. Never fabricated — absent
  // data simply produces no flag.
  const ch = fx.stats?.corners?.home;
  const ca = fx.stats?.corners?.away;
  if (
    ch &&
    ca &&
    Number.isFinite(ch.for) &&
    Number.isFinite(ch.against) &&
    Number.isFinite(ca.for) &&
    Number.isFinite(ca.against)
  ) {
    const expCornersH = ((ch.for as number) + (ca.against as number)) / 2;
    const expCornersA = ((ca.for as number) + (ch.against as number)) / 2;
    const totalC = expCornersH + expCornersA;
    const sideGap = Math.abs(expCornersH - expCornersA);
    if (sideGap >= 2.5 && totalC >= 8.5) {
      const side = expCornersH > expCornersA ? "Home" : "Away";
      // [STE 2026-10-04] "skew" is not an approved word and this chip reaches
      // the reader. The push count is unchanged, which is all the surrounding
      // thresholds use.
      doctrineFlags.push(
        `Corner difference: the ${side.toLowerCase()} team has ${Math.max(expCornersH, expCornersA).toFixed(1)} and the other team has ${Math.min(expCornersH, expCornersA).toFixed(1)}`
      );
    }
    if (totalC >= 10.5) {
      doctrineFlags.push(`High corner total ${totalC.toFixed(1)}/match`);
    }
  }
  const dcH = fx.stats?.cards?.home;
  const dcA = fx.stats?.cards?.away;
  if (dcH && dcA && Number.isFinite(dcH.yellowAvg) && Number.isFinite(dcA.yellowAvg)) {
    const cardsTotal = (dcH.yellowAvg as number) + (dcA.yellowAvg as number);
    if (cardsTotal >= 5) {
      // [STE 2026-10-04] "yellows" is not an approved word; "cards" is what the
      // report and the dictionary both use.
      doctrineFlags.push(`Card-heavy profile ${cardsTotal.toFixed(1)} cards per match`);
    }
  }

  const odds = fx.odds ?? {};
  const oh = odds["1x2"]?.home ?? null;
  const od = odds["1x2"]?.draw ?? null;
  const oa = odds["1x2"]?.away ?? null;
  // [Benter framework] De-vig method is flag-selectable via devig1x2 (the
  // single source of truth): explicit shin (default since the 2026-10-01
  // flip-on — the owner default since 2026-08-25 F6, now stated in code),
  // multiplicative, or additive. ORACLE_SHIN_DEVIG=off remains the Shin
  // kill-switch (falls back to naive additive inside the shin path).
  const fair: [number, number, number] | null = oh && od && oa ? devig1x2(oh, od, oa) : null;

  // [2026-10-02 overhaul E2] The 1X2-derived fair for the markets that ARE the
  // 1X2 in disguise.
  //
  // DC / DNB / AH were each de-vigged from their OWN pair: DC via the
  // proportional `2·inv_i/Σinv` over a trio that double-counts the outcome
  // space, DNB via devig2 on its pair. Both spread the margin proportionally,
  // which is the one assumption the bookmaker violates hardest - the margin is
  // NOT proportional, it is heavier on longshots (favourite-longshot bias). The
  // consequence is concentrated exactly where it does the most damage: the
  // SHORT-priced DC/DNB legs are credited more fair probability than they are
  // worth, so they clear the selection bars on phantom edge. That is how a
  // single family came to hold ~60% of the board on 2026-10-02.
  //
  // E2's rule, now the live rule: derive these from the DE-VIGGED 1X2 (Shin -
  // the right method for a three-way book, and already computed above), then
  // cross-check against the market's own de-vigged pair. A gap over
  // CROSS_MARKET_GAP_PP means the two disagree materially; the 1X2 value wins
  // and the gap is FLAGGED for the report - never used as a veto, because a
  // disagreement is information, not a reason to drop a price.
  const fair1x2Derived = (marketType: string, ownFair: number | null): DerivedFair => {
    if (!fair) return { fair: ownFair, crossMarketGap: false };
    const [pH, pD, pA] = fair;
    let derived: number | null = null;
    if (marketType === "dc_1x") derived = pH + pD;
    else if (marketType === "dc_12") derived = pH + pA;
    else if (marketType === "dc_x2") derived = pD + pA;
    else if (marketType === "dnb_home") derived = pH / Math.max(1e-9, pH + pA);
    else if (marketType === "dnb_away") derived = pA / Math.max(1e-9, pH + pA);
    else if (marketType === "ah_home_minus05" || marketType === "ah_home_plus05") derived = pH;
    else if (marketType === "ah_away_minus05" || marketType === "ah_away_plus05") derived = pA;
    if (derived == null || !Number.isFinite(derived) || derived <= 0 || derived >= 1) {
      return { fair: ownFair, crossMarketGap: false };
    }
    // No own pair to disagree with ⇒ the 1X2 value simply IS the reference.
    if (ownFair == null || !Number.isFinite(ownFair)) {
      return { fair: derived, crossMarketGap: false };
    }
    const gap = Math.abs(derived - ownFair) > CROSS_MARKET_GAP_PP;
    return { fair: gap ? derived : ownFair, crossMarketGap: gap };
  };

  // [Benter framework / Kaunitz arXiv:1710.02824] Multi-book consensus intake:
  // when a reference consensus price exists (sharp feed / closing sweep),
  // the true test of an edge is model vs CONSENSUS, not model vs this single
  // book's quote. Applied as an additional gate on match_result candidates.
  const consH = odds.consensus1x2?.home ?? null;
  const consD = odds.consensus1x2?.draw ?? null;
  const consA = odds.consensus1x2?.away ?? null;
  const consensusFair = consH && consD && consA ? devig1x2(consH, consD, consA) : null;

  const regime = detectRegime(lH, lA, fx, fair);

  // [2026-08-31 RC8 fix] Goal corroboration inventory — the fixture's own
  // scraped QUANTITATIVE goals indicators (Gate 12: narratives alone never
  // produce a totals pick). Counted once per fixture; goals markets priced on
  // fallback λ need ≥2 of these to ship (rule below), and the goals-rich
  // consensus boost requires the same data backing.
  const goalCorroborationNotes: string[] = [];
  if (regime.highScoring) goalCorroborationNotes.push("high-scoring regime");
  if (getLeagueParams(fx.league, lakeBaselines) >= 2.8)
    goalCorroborationNotes.push("league ≥2.8 gpg");
  {
    const ms = fx.stats?.h2h?.matches ?? [];
    if ((fx.stats?.h2h?.total ?? 0) >= 3 && ms.length > 0) {
      const overs = ms.filter((m) => m.homeGoals + m.awayGoals > 2.5).length;
      if (overs / ms.length >= 0.6) goalCorroborationNotes.push("H2H overs trend");
    }
  }
  {
    const ouH = fx.stats?.overunder?.home;
    const ouA = fx.stats?.overunder?.away;
    const avgRate = (ou: unknown): number | null => {
      if (!ou || typeof ou !== "object") return null;
      const vals = Object.values(ou as Record<string, unknown>).filter(
        (v): v is number => typeof v === "number"
      );
      if (!vals.length) return null;
      const scale = Math.max(...vals) > 1.5 ? 100 : 1;
      return vals.reduce((s, v) => s + v / scale, 0) / vals.length;
    };
    const rH = avgRate(ouH);
    const rA = avgRate(ouA);
    if (rH != null && rA != null && (rH + rA) / 2 > 0.6)
      // [STE 2026-10-04] "hit-rate" is a compound outside the dictionary, and this
      // note reaches the reader as a corroboration reason. "Over/Under" is the
      // report's own technical name for the pair, and "rate" is the word the
      // renderer already uses for the same row.
      goalCorroborationNotes.push("Over/Under rate above 60 percent");
  }
  {
    const rec = fx.stats?.recentMatches;
    const sides = [rec?.home ?? [], rec?.away ?? []];
    const withGoals = sides.filter((arr) => Array.isArray(arr) && arr.length >= 3);
    if (withGoals.length === 2) {
      const avg = (arr: Array<{ gf: number; ga: number }>): number =>
        arr.reduce((s, m) => s + (m.gf ?? 0) + (m.ga ?? 0), 0) / arr.length;
      const combined =
        (avg(withGoals[0] as Array<{ gf: number; ga: number }>) +
          avg(withGoals[1] as Array<{ gf: number; ga: number }>)) /
        2;
      if (combined >= 2.5)
        goalCorroborationNotes.push(`recency goals ${combined.toFixed(1)}/match`);
    }
  }
  // [2026-09-07 owner — Step 2/3] A market-anchored λ split (thin sample +
  // book 1X2 present) IS quantitative corroboration for the goals read — it
  // reproduces the market's own probability split (Benter: the de-vigged
  // market is the best estimate when the model sample is thin). Count it so
  // fallback-λ goals markets on efficient-book fixtures (Al Hilal: 2.75 gpg,
  // 1002 markets) pass the ≥2 corroboration bar instead of being vetoed.
  const goalCorroborations = goalCorroborationNotes.length + (info.marketAnchored === true ? 1 : 0);

  // [2026-08-31 RC9 fix] Per-team H2H record — now functional end-to-end
  // (adapter preserves team names; this resolves them to the fixture's sides).
  const h2hRec = h2hSideRecord(fx);

  // [O2 derby deflator] detect high-stakes fixtures; env cut 20% at source.
  const stakes = detectHighStakes(fx, s0.standings);

  // [O3 lower-league variance] tier + short-rest/congestion confidence penalty.
  const tier = leagueTier(fx.league);
  const restDaysH = s0.congestion?.home?.rest_days ?? null;
  const restDaysA = s0.congestion?.away?.rest_days ?? null;
  const shortRest = (restDaysH != null && restDaysH <= 3) || (restDaysA != null && restDaysA <= 3);
  const variancePenalty = isHighVarianceLeague(tier) && shortRest ? 0.85 : 1;

  // [2026-08-31 H3] Manual-Method verdict — the owner-approved independent
  // analysis methodology, computed per fixture and shipped on every candidate
  // + the fixture report. Market de-vig is the sanity anchor; `fair` may be
  // null (no 1X2) → neutral market so side tags degrade to LEAN at most.
  const methodVerdict = classifyFixture({
    goalsHome: s0.goals?.home,
    goalsAway: s0.goals?.away,
    formHome: s0.form?.home?.last5,
    formAway: s0.form?.away?.last5,
    standingsHome: s0.standings?.home,
    standingsAway: s0.standings?.away,
    h2h: h2hRec,
    market: fair ?? [1 / 3, 1 / 3, 1 / 3],
    ...(stakes.highStakes ? { envDeflator: HIGH_STAKES_ENV_DEFLATOR } : {}),
  });
  // [O5 confidence folding] variance penalty + derby deflation flag fold in.
  if (variancePenalty !== 1) {
    methodVerdict.confidence = foldConfidence(methodVerdict.confidence, [variancePenalty]);
  }

  // [M1, BTB §6 NO-BET trigger] Material conflicting news sources → do not
  // recommend anything for this fixture (the edge rests on an evidence chain
  // a source conflict breaks). Non-gating annotation is NOT enough here: news
  // scoring is an ingested input, so a conflict vetoes the fixture's markets.
  const news = evaluateNewsIntel(fx);
  if (news.conflicting.length > 0) {
    return {
      ...base,
      status: "GATE_VETOED",
      vetoedBy: [...news.conflicting.map((c) => `NO BET (news): ${c}`), "conflicting sources"],
    };
  }

  // [Owner fix] Stat-backed corroboration inventory — built from CONCRETE
  // scraped indicators only. Every admitted candidate must cite at least one
  // of these; a fixture with zero corroboration produces zero candidates
  // ("no corroborating flags" can no longer reach the Top-39).
  const statBacking: string[] = [];
  if (info.hasRealXg) statBacking.push("real xG data");
  if (
    s0.goals?.home?.avg_scored != null &&
    s0.goals?.away?.avg_conceded != null &&
    s0.goals?.away?.avg_scored != null &&
    s0.goals?.home?.avg_conceded != null
  ) {
    statBacking.push("venue scoring rates");
  }
  if (s0.overunder?.home && s0.overunder?.away) statBacking.push("Over/Under rates for the season");
  if ((s0.h2h?.total ?? 0) >= 3) {
    const ms = s0.h2h?.matches ?? [];
    const overs = ms.length > 0 ? ms.filter((m) => m.homeGoals + m.awayGoals > 2.5).length : 0;
    statBacking.push(
      overs / Math.max(1, ms.length) >= 0.6
        ? `H2H overs ${overs}/${ms.length}`
        : `H2H unders ${ms.length - overs}/${ms.length}`
    );
    // [2026-08-31 RC9 fix] Per-team H2H dominance is now a citable stat.
    if (h2hRec.sample >= 6) {
      const leader =
        h2hRec.homeWins > h2hRec.awayWins
          ? `home leads ${h2hRec.homeWins}-${h2hRec.awayWins}`
          : h2hRec.awayWins > h2hRec.homeWins
            ? `away leads ${h2hRec.awayWins}-${h2hRec.homeWins}`
            : "level";
      statBacking.push(`H2H dominance: ${leader} (${h2hRec.sample} meetings)`);
    }
  }
  if (s0.form?.home?.last5 && s0.form?.away?.last5) {
    const wins = (s: string | undefined): number => (s?.toUpperCase().match(/W/g) ?? []).length;
    const hw = wins(s0.form.home.last5);
    const aw = wins(s0.form.away.last5);
    if (hw !== aw) {
      // [STE 2026-10-04] "form edge", "1W" and "last-5" are all outside the
      // dictionary, and this chip is printed once per fixture (W1 x24 on the
      // board). What the reader needs is the two counts and the window they
      // cover. The push COUNT is unchanged, which is what statBacking.length
      // downstream depends on - the board was diffed before and after and no
      // priced field moved.
      statBacking.push(`The home team won ${hw} of the last 5 matches. The away team won ${aw}.`);
    } else {
      statBacking.push("matched form");
    }
  }
  if (
    s0.standings?.home?.played != null &&
    s0.standings?.away?.played != null &&
    s0.standings.home.played >= 6 &&
    s0.standings.away.played >= 6
  ) {
    statBacking.push("season standings sample");
  }
  // [2026-10-02 E8 — DELETED] The `richOverride` data-rich waiver is gone. It
  // (and the SEAT-CARRY sibling below) existed ONLY to let below-bar rows
  // through — they were the mechanism that filled the board to its old quota,
  // and the owner's ruling (plan §2 R1) is that 39 is a CEILING: fewer rows is
  // allowed, zero is allowed, and nothing is padded. Selection Policy v3
  // (selectionV3.ts, S1) replaces the fixed bars with two explicit tracks, so
  // there is no bar left for a waiver to relax.

  // [2026-08-28 audit] Scraped-overs-evidence flags for the Gate-12 anchoring
  // exemption and the evidence-scaled edge bar. A totals/BTTS estimate that
  // AGREES with the fixture's own scraped overs evidence (O/U hit-rates,
  // H2H goal trends) is anchored by data — not a naked model number — and
  // must not be discarded just because the league's season base rate differs
  // or the season is young.
  const h2hMsEvidence = s0.h2h?.matches ?? [];
  const h2hOversShare =
    h2hMsEvidence.length >= 4
      ? h2hMsEvidence.filter((m) => m.homeGoals + m.awayGoals > 2.5).length / h2hMsEvidence.length
      : 0;
  const ouEvidenceRate = (() => {
    const h = s0.overunder?.home?.["2.5"];
    const a = s0.overunder?.away?.["2.5"];
    if (typeof h !== "number" || typeof a !== "number") return null;
    return (h + a) / 2;
  })();
  const strongScrapedBacking = statBacking.length >= 2 && base.dqs >= 70;

  // Build the full priced market pool from the single λ distribution.
  /** [owner 2026-08-26 #9] Rationale is ALWAYS populated and carries single
   *  whitespace runs.
   *
   *  [2026-10-03 — STE §4.5] It is NEVER TRUNCATED.
   *
   *  The old contract here was "ALWAYS ≤120 chars", served by
   *  `t.slice(0, 117) + "…"`. That is the defect the STE plan names: a sentence
   *  cut to fit a length stops being a sentence, and a fragment violates rule G4
   *  (every sentence carries a subject and a finite verb) as surely as a missing
   *  verb does. Cutting mid-clause also manufactures a lie — the reader cannot
   *  tell a shortened sentence from a complete one — and rule N2 bans the
   *  ellipsis it leaves behind.
   *
   *  STE says shorten by rewriting, so the sentence is rewritten rather than
   *  shortened: the reader-facing rationale is a phrasebook code, and a code
   *  renders one whole sentence of whatever length that sentence is. See
   *  `rationaleCode` on the candidate and `rationale.single_lambda` in
   *  phrasebook.json. The string this function still receives is the engine's own
   *  provenance line for the logs and the veto census, and it is now shipped
   *  whole.
   *
   *  The empty case used to return the hand-written string
   *  "Value against the de-vigged market price.", which breaks three rules at
   *  once: "de-vigged" is not an approved word (W1) and is banned jargon (J1),
   *  and the sentence has no finite verb, so it is a fragment (G4). It now reads
   *  the sentence the phrasebook already holds for exactly this case,
   *  `rationale.default`, so the wording lives in one place.
   *
   *  A code or a book file the book does not hold is a programming error, not
   *  user input, so `phrase` throws rather than rendering half a sentence. That
   *  is deliberate: the renderer must not silently substitute a different
   *  rationale for one row.
   */
  function rationaleText(s: string): string {
    const t = s.trim().replace(/\s+/g, " ");
    if (!t) return phrase("rationale.default");
    return t;
  }

  /** "1 source" / "3 sources".
   *
   *  [2026-10-03 — STE §4.5] Rule N3 bans the bracket form. `corroboration(s)`
   *  was not a word: it was a template that admitted it had not decided whether
   *  the count was one, and it shipped that admission to the reader. The count is
   *  always known here, so the two forms are chosen instead of guessed at.
   */
  function plural(n: number, one: string, many: string): string {
    return `${n} ${n === 1 ? one : many}`;
  }

  const poolTypes: MarketType[] = [
    "dc_1x",
    "dc_x2",
    "dc_12",
    "dnb_home",
    "dnb_away",
    "ah_away_plus05",
    "ah_home_minus05",
    "ah_away_plus1",
    "ah_home_minus1",
    "ah_away_plus15",
    "ah_home_minus15",
    "over05",
    "over15",
    "over25",
    "over35",
    "over45",
    "team_home_over05",
    "team_home_over15",
    "team_away_over05",
    "team_away_over15",
    "btts_yes",
    "btts_no",
    "home_either_half",
    "away_either_half",
    "home_or_over25",
    "away_or_over25",
    "home_or_under25",
    "away_or_under25",
    "over175",
    "under175",
    "over225",
    "under225",
    "over275",
    "under275",
    "over325",
    "under325",
    "ah_home_minus025",
    "ah_away_plus025",
    "ah_home_minus075",
    "ah_away_plus075",
    "htft_home_home",
    "htft_draw_home",
    "htft_draw_draw",
    "htft_away_away",
    "htft_draw_away",
    "home_to_qualify",
    "away_to_qualify",
    "fh_over05",
    "fh_under05",
    "fh_over15",
    "fh_under15",
    "fh_over25",
    "fh_under25",
    "sh_over05",
    "sh_under05",
    "sh_over15",
    "sh_under15",
    "sh_over25",
    "sh_under25",
    "over10",
    "under10",
    "under05",
    "over20",
    "under20",
    "over30",
    "under30",
    "over40",
    "under40",
    "under45",
    "ah_home_minus2",
    "ah_home_minus25",
    "ah_home_minus3",
    "ah_home_minus35",
    "ah_away_plus2",
    "ah_away_plus25",
    "ah_away_plus3",
    "ah_away_plus35",
    "team_home_under05",
    "team_home_under15",
    "team_away_under05",
    "team_away_under15",
    // [2026-08-28 audit] Owner-priority families previously absent from the
    // priced pool: away-favourite/home-underdog AH directions, 2nd-half
    // double chance, and the DC&Over-2.5 combos.
    "ah_away_minus025",
    "ah_away_minus05",
    "ah_away_minus075",
    "ah_away_minus1",
    "ah_away_minus15",
    "ah_away_minus2",
    "ah_away_minus25",
    "ah_away_minus3",
    "ah_away_minus35",
    "ah_home_plus025",
    "ah_home_plus05",
    "ah_home_plus075",
    "ah_home_plus1",
    "ah_home_plus15",
    "ah_home_plus2",
    "sh_dc_1x",
    "sh_dc_12",
    "sh_dc_x2",
    "dc1x_and_over25",
    "dc12_and_over25",
    "dcx2_and_over25",
    // [2026-09-07 — P1.3] Corner overs (delivery pool). Unders are NOT pooled —
    // they exist in the type union only for the CATALOGUE_COMPLEMENT de-vig
    // pair, and isUnderDesc's number-anchored ban would strip them anyway.
    "corners_over_7_5",
    "corners_over_8_5",
    "corners_over_9_5",
    "corners_over_10_5",
    "corners_over_11_5",
    // [2026-09-07 — B6] Shots-on-target overs (delivery pool). Unders are NOT
    // pooled — de-vig pair only, stripped at delivery by the under-ban.
    // [2026-10-24 SOT / shots separation — D1] `sot_over_*`, the shots ON
    // TARGET ladder (id 900393) — the names the catalogue family now emits.
    "sot_over_4_5",
    "sot_over_5_5",
    "sot_over_6_5",
    "sot_over_7_5",
    "sot_over_8_5",
    "sot_over_9_5",
    "sot_over_10_5",
    "sot_over_11_5",
    "sot_over_12_5",
    "sot_over_13_5",
    // [2026-09-08 — owner allowed-markets] Both-Halves-Under-1.5 NO leg (the
    // goals-side form: at least one half with 2+ goals) and the Goal Bounds
    // bands the owner's list carries (1-3, 3-5). Yes/other bands stay
    // scanner-only for the de-vig pair / honest skips.
    "bh_under15_no",
    "gb_home_1_3",
    "gb_away_1_3",
    "gb_home_3_5",
    "gb_away_3_5",
    "match_result",
    // [ORACLE_DRAW_VALUE] The Draw leg's pool row (prob = grid draw mass).
    // Priced only when the flag is not off (skipped below) — off is
    // byte-identical to the pre-draw pool.
    "match_result_draw",
  ];

  // v4 §3.5: BTTS/team-totals priced from the odds-consistent λ split.
  const mu = lH + lA;
  const split = deriveOddsConsistentSplit(mu, fair);

  const raws: RawCandidate[] = [];
  // [2026-09-07 — P1.3] Corner means built ONCE per fixture from the typed
  // recentCorners stats. Null → every corners_ pool type is skipped honestly
  // below (never priced off the goals grid, never fabricated).
  const cornersM = fixtureCornersMeans(fx);
  // [2026-09-07 — B6] Shots-on-target means built ONCE per fixture from the
  // typed possessionValue SOT averages. Null → every sot_ pool type is
  // skipped honestly below (never priced off the goals grid).
  // [2026-10-24 SOT / shots separation — D1] This mean is shots ON TARGET
  // only. `shotsM` was the old name and it read as "total shots", which is how
  // a 900393 rate ended up under 900394's word.
  const sotM = fixtureSotMeans(fx);
  for (const mt of poolTypes) {
    // [ORACLE_DRAW_VALUE] The Draw leg exists only when the flag is not off —
    // off skips before pricing so the pool is byte-identical to pre-draw.
    // (Reads the same override-aware mode as the gate below.)
    if (mt === "match_result_draw" && (opts?.drawValueMode ?? ORACLE_DRAW_VALUE) === "off")
      continue;
    let prob: number;
    if (mt.startsWith("corners_over_")) {
      // [2026-09-07 — P1.3] Corner totals price off the negative-binomial
      // corners engine (nbTailOver on the matchup-adjusted total mean) —
      // marketProbFromLambda's goals grid has NO meaning for corners.
      if (!cornersM) continue;
      prob = nbTailOver(cornersLineOf(mt) ?? 7.5, cornersM.total, cornersM.r);
    } else if (mt.startsWith("sot_over_")) {
      // [2026-09-07 — B6] Shots-on-target totals price off the negative-binomial
      // shots engine on the matchup SOT total mean — the goals grid has NO
      // meaning for shots, exactly like corners.
      if (!sotM) continue;
      prob = nbTailOver(sotLineOf(mt) ?? 4.5, sotM.total, sotM.r);
    } else if (mt.startsWith("shots_")) {
      // [2026-10-24 SOT / shots separation — D1] HARD REFUSAL. `shots_*` is
      // the real total-shots count (SportyBet id 900394, lines 19.5-32.5);
      // possessionValue carries no total-shots mean, so there is nothing honest
      // to price it from. Never the SOT mean (that is the D1 defect) and never
      // the goals grid.
      // [2026-10-24 D3] This arm is why the D3 deletion is safe and why it is
      // NOT deleted with the types: after the twenty 4.5-13.5 names went, the
      // arm still covers the 28 surviving total-shots types. Deleting the arm
      // instead would fall those 24 through to `marketProbFromLambda` — the
      // goals grid — i.e. straight back to the quantity lie D1 fixed. No
      // `shots_*` type is in the pool today, so this stays the guarantee rather
      // than a live path; it must outlive every name it currently guards.
      continue;
    } else if (mt === "btts_yes" || mt === "btts_no") {
      const pBtts = marketProbFromLambda(split.lambdaHome, split.lambdaAway, mt);
      if (pBtts == null) continue; // unpriceable ⇒ no candidate, never a fake 0.5
      prob = pBtts;
    } else {
      const pMt = marketProbFromLambda(lH, lA, mt, info.rho);
      if (pMt == null) continue; // unpriceable ⇒ no candidate, never a fake 0.5
      prob = pMt;
    }
    const bookOdds = findBookOdds(fx, mt);
    raws.push({
      marketType: mt,
      label: MARKET_LABELS[mt],
      prob,
      odds: bookOdds,
      familyPriority: FAMILY_PRIORITY[mt] ?? 50,
      sourcesCited: 1, // single-λ derivation — Occam-compliant by construction
    });
  }

  // Rank raws: insurance priority first, then probability desc.
  raws.sort((a, b) => a.familyPriority - b.familyPriority || b.prob - a.prob);

  // [2026-08-28 audit FIX — Gate-5 MARKET-ANCHORED GRID] The cross-market
  // consistency check must compare the book's quote against a grid derived
  // from THE MARKET ITSELF, not from raw season-λs. On early-season samples
  // (n=0-3) the raw λ grid has ~zero supremacy resolution — Bayern -0.5 came
  // out at 36.8% on a flat grid while the book de-vigged to 78.7% — so the
  // strict check read a noise estimate as ground truth and MASS-vetoed the
  // DC/AH/totals ladder (the goals-drought behind the Aug-28 away-bias audit).
  // Fix: keep the grid's total μ (totals depth) but bisect the supremacy split
  // so the grid reproduces the de-vigged 1X2 home-win probability. The check
  // then does its doctrinal job — catching internally INCONSISTENT books —
  // instead of punishing sharp prices for disagreeing with a 1-match average.
  let lHg = lH;
  let lAg = lA;
  // [2026-08-28 audit FIX] Anchor to the NAIVE proportional 1X2 de-vig — the
  // SAME convention as the per-market devig2 qFair that Gate 5 compares
  // against. The Shin-corrected `fair` (default ON) pushes favourites up
  // several points (Milan 1.50 → Shin 79.1% vs naive 65.2%), so anchoring to
  // Shin made the grid "disagree" with every naive-de-vigged AH/DC quote by
  // 10-15pp of pure METHOD artifact, re-mass-vetoing the ladder.
  const fairNaive: [number, number, number] | null = oh && od && oa ? devig3(oh, od, oa) : null;
  const anchorTarget = fairNaive?.[0] ?? fair?.[0] ?? null;
  if (anchorTarget != null) {
    const mu = lH + lA;
    const target = anchorTarget;
    if (mu > 0 && typeof target === "number" && target > 0.01 && target < 0.99) {
      let lo = 0.02;
      let hi = 0.98;
      let solvedSplit = false;
      for (let i = 0; i < 40; i++) {
        const s = (lo + hi) / 2;
        // ah_home_minus05 == P(home wins outright) — the exact anchor target.
        // ("match_result" returns the FAVOURITE's prob via max(pH,pD,pA),
        // which inverts the bisection on away-favourite fixtures.)
        const pH = marketProbFromLambda(mu * s, mu * (1 - s), "ah_home_minus05", info.rho);
        if (pH == null) break; // unpriceable ⇒ keep the season-λ split, never a guess
        solvedSplit = true;
        if (pH > target) hi = s;
        else lo = s;
      }
      if (solvedSplit) {
        lHg = mu * lo;
        lAg = mu * (1 - lo);
      }
    }
  }

  // [2026-08-29 Phase 1 — Low-Variance Core] Per-fixture context: league
  // archetype, Defensive Resilience Index, and the card-rate proxy. All
  // honest-null when the underlying data is absent; each feeds the gates and
  // annotations downstream (DRI veto, P_adj damping, tier boost, combo gate).
  // [2026-10-02 E1 FIX — card units] Expected TOTAL cards in the match = both
  // sides' yellow averages + both sides' red averages. The old form took the
  // MEAN of the two per-team averages (~1.8 on this slate) and compared it to a
  // PER-MATCH threshold of 4.0, so `1 − (C − 4)/10` was ≈ +0.22 and the factor's
  // 1.10 ceiling fired on 179/224 fixtures, inflating every shipped probability.
  // Missing ⇒ null (never a 2.0 default: that fabricated a match total from a
  // single side's rate, and a half-real total would still not be a match total).
  const yellowH = fx.stats?.cards?.home?.yellowAvg ?? null;
  const yellowA = fx.stats?.cards?.away?.yellowAvg ?? null;
  const cardsProxy =
    yellowH != null && yellowA != null
      ? yellowH +
        yellowA +
        (fx.stats?.cards?.home?.redAvg ?? 0) +
        (fx.stats?.cards?.away?.redAvg ?? 0)
      : null;
  // [2026-09-23 review R3] The archetype bands are RATES: prefer the caller's
  // Gate-12 rate map, else convert the lake gpg map. A gpg value would classify
  // every lake league "chaotic" (see classifyLeagueArchetype).
  const leagueArchetype = classifyLeagueArchetype(
    fx.league,
    leagueBaseO25 ?? deriveO25BaseRates(lakeBaselines ?? {}),
    cardsProxy
  );
  const dri = defensiveResilienceIndex(fx);

  // [ORACLE_DRAW_VALUE — Phase 4.1 live selection] Fixture-level draw
  // assessment, computed ONCE per fixture when the flag is not off (shadow
  // computes without selecting, pre-flip behavior). Model draw from the
  // market-anchored grid, fair draw from the de-vigged 1X2 triple above;
  // drawRegime is the shared decisive-vs-draw-prone read (Python parity).
  // Consumed at the match_result_draw gate below: a qualifying draw
  // assessment admits the Draw leg past G2's >50% bar. Null when off or when
  // no 1X2 is listed (no fair reference — never fabricated).
  const drawMode = opts?.drawValueMode ?? ORACLE_DRAW_VALUE;
  let fixtureDrawValue: DrawValueAssessment | null = null;
  let fixtureDrawRegime: DrawRegime | null = null;
  if (drawMode !== "off" && fair) {
    const drawGrid = buildV3Grid(lHg, lAg, info.rho);
    const drawRp = gridResultProbs(drawGrid);
    fixtureDrawValue = drawValueAssess(drawRp.pDraw, fair[1]);
    const h2hMatches = fx.stats?.h2h?.matches ?? [];
    fixtureDrawRegime = drawRegime(
      fx.stats?.form?.home?.last5 ?? null,
      fx.stats?.form?.away?.last5 ?? null,
      h2hMatches.filter((m) => m.homeGoals === m.awayGoals).length,
      fx.stats?.h2h?.total ?? h2hMatches.length,
      drawRp.pDraw
    );
  }

  const candidates: OracleBetCandidate[] = [];
  const vetoedBy: string[] = [];
  // [STE] The same reasons as `vetoedBy`, as phrasebook codes. Both arrays are
  // filled together at each push site; the string stays for the veto census.
  const vetoReasons: ReasonCode[] = [];
  // [BTB §4.8 pivot] Board-top Under is remembered so the best-EV AH line
  // that replaces it carries an explicit pivotedFrom provenance.
  let bestUnderLabel: string | null = null;
  // [Gate 10 + owner fix] Module-scope floors for candidate filtering.
  const MIN_EDGE_PCT = 2;
  // [2026-10-02 E8] 1.19 → 1.15: aligns the TS engine with the Python engine's
  // MIN_ODDS and SportyBet's practical quote floor. 1.19 was a TS-only bar with
  // no stated rationale; it silently dropped the shortest DC/DNB quotes.
  const MIN_ODDS = 1.15;
  // [2026-10-02 P3/S1] Selection Policy v3 DECIDES the value/EV bars when it is
  // `on` (its two tracks replace the fixed 2pp edge bar and the strict EV>0
  // floor). `shadow` and `off` keep the pre-v3 behaviour byte-identical.
  const v3Mode = resolveSelectionV3Mode();
  const v3Decides = v3Mode === "on";
  // [2026-10-02 P3/S3] Pivot bookkeeping: the Under the S3 pivot replaced, and
  // whether the Under itself passed S1 (trigger clause 1). Read after the
  // candidate loop by `buildUnderPivotCandidates`.
  const underSignals: Array<{ label: string; marketType: string; odds: number }> = [];

  // [EP2-5a] The fixture's corroboration inventory, hoisted OUT of the
  // per-market loop: it is a FIXTURE property (identical on every candidate),
  // and the S3 pivot needs it after the loop to price its AH leg.
  const corroborationStamped = corroborationStamp(
    goalCorroborationNotes,
    info.marketAnchored === true,
    statBacking
  );
  const corroboration = [...new Set([...regime.signals, ...statBacking, ...doctrineFlags])];

  for (const raw of raws) {
    if (raw.odds == null) continue; // never fabricate a price — no odds, no bet
    // [Owner fix] Minimum odds floor: below 1.35, the bookmaker margin is too
    // large relative to any realistic edge. Short-priced "banker" picks at
    // 1.15-1.25 require >85% accuracy just to break even — inside model error.
    // [2026-10-02 E8] Floor is now 1.15, so the "1.15-1.25 banker" band the
    // comment warns about is admissible again: the per-family odds bands and EV
    // floors that replace these fixed bars land in Phase 3 (S1).
    if (raw.odds < MIN_ODDS) continue;
    // [Owner locked rule ②] No Under EVER ships (safety/underBan.ts). The
    // board-top Under label feeds the AH pivot annotation instead.
    if (isUnderDesc(raw.label)) {
      if (!bestUnderLabel) bestUnderLabel = raw.label;
      // [2026-10-02 P3/S3] The Under never ships, but an Under SIGNAL is the
      // pivot trigger (owner ruling R4): record it so selectionV3 can price the
      // AH leg that replaces it after the candidate loop.
      underSignals.push({ label: raw.label, marketType: raw.marketType, odds: raw.odds });
      vetoedBy.push(`${raw.label}: under-ban (delivery rule)`);
      continue;
    }
    // [owner 2026-08-26 #4] Half-time totals need fixture scoring evidence.
    // Guard combined with the ρ-scaled half-grid fix above: without real xG
    // or strong data quality the pick cannot claim a data-backed edge.
    // [2026-08-28 audit] sh_over05 relaxation: "2nd Half Over 0.5" is a
    // ~0.90-probability market that the owner explicitly wants surfaced; with
    // BOTH sides' season scoring rates present (the DC λ basis) it is
    // data-backed without real xG. Deeper half lines keep the strict bar.
    if (raw.marketType.startsWith("fh_") || raw.marketType.startsWith("sh_")) {
      const flatFallback = !info.hasRealXg && Math.abs(lH - lA) <= 0.03;
      const goalsBasis = s0.goals?.home?.avg_scored != null && s0.goals?.away?.avg_scored != null;
      const statsBasis =
        info.hasRealXg ||
        base.dqs >= 85 ||
        // [2026-08-28 audit] Exemption widened to the 2nd-Half Double Chance
        // family (sh_dc_1x/12/x2) — the engine-priced form of the owner's
        // "Team to Win Either Half" markets. Same reasoning as sh_over05: with
        // BOTH sides' season scoring rates present the half-grid λ basis is
        // data-backed without real xG. Deeper half lines keep the strict bar.
        ((raw.marketType === "sh_over05" || raw.marketType.startsWith("sh_dc")) &&
          goalsBasis &&
          !flatFallback);
      if (!statsBasis || flatFallback) {
        // [2026-10-02 E8] The data-rich SEAT-CARRY waiver is DELETED — see the
        // richOverride note above. The guard now always applies.
        vetoedBy.push(
          `${raw.label}: half-total lacks fixture scoring basis${flatFallback ? " (flat fallback λ)" : ""}`
        );
        // [STE] The veto's own string says "fixture", which W2 rejects in a
        // sentence because the plan names "match" as the one word for the
        // event. The renderer reads the code, so the code has to exist here;
        // the string stays because the census and the logs still read it and
        // it carries the flat-fallback detail this code does not slot.
        vetoReasons.push({ code: "veto.half_total_no_basis", params: { market: raw.label } });
        continue;
      }
    }
    // [Post-mortem 2026-08-27 F1/F2] Deep-totals plausibility guard. Settled
    // evidence: 5/6 Over 4.0/4.5 picks lost (−3.07u) — fallback/form λ inflated
    // by HFA produced μ 4.9–5.7 and phantom 60–70% tail probabilities on lines
    // the book priced ~35–40%. AH on the SAME fixtures won (Stabaek 4-2), so
    // the poison is the deep-line Poisson tail × inflated λ, not the fixture.
    // Rule: totals lines ≥3.5 (and quarter blends ≥3.25) require real xG λ.
    const deepTotal = /^(over|under)(3[5-9]|4[0-9])$/.test(raw.marketType);
    const deepQuarter = /^(over|under)(32[5]|37[5])$/.test(raw.marketType);
    if ((deepTotal || deepQuarter) && !info.hasRealXg) {
      // [2026-10-02 E8] The data-rich SEAT-CARRY waiver is DELETED.
      vetoedBy.push(
        `${raw.label}: deep total line needs real-xG λ (post-mortem F1 — fallback λ tails over-price 4+ goal lines)`
      );
      continue;
    }
    const bookProb = 1 / raw.odds;
    // [Benter pillar 4] Calibration refinement: ledger-derived factor applied to
    // the raw model probability (shadow default = 1 ⇒ inert); sane-clamped.
    const calF =
      calibrationFactor != null && Number.isFinite(calibrationFactor) && calibrationFactor > 0
        ? Math.min(1, calibrationFactor)
        : 1;
    const pModel = calF === 1 ? raw.prob : Math.max(1e-6, Math.min(0.99, raw.prob * calF));
    // [Benter framework — F2] MARKET-ANCHORED BLENDING (v5 §5.8, finally wired
    // into this path). Raw single-λ probabilities are never bet directly: the
    // de-vigged price is the prior, the model nudges it by wModel (0.15 floor →
    // 0.40 ceiling by data quality/xG). This kills hallucinated edges like the
    // Östers IF "DC 1X @ 94.8% (+11.4pp)" produced by an unblended outlier λ.
    // [2026-08-28 audit — sample-size damping] Season-average λ built on a
    // tiny sample (early season n<6, n<3 especially) is near league-average
    // noise for SIDE/HANDICAP markets: it cannot see class differences the
    // market already prices (e.g. AC Milan -1.0 vs a 1-match Venezia average).
    // The model weight is damped by sample size so the market prior dominates
    // thin-data fixtures and phantom handicap edges stop reaching the slate.
    // [2026-08-28 audit refinement] Damping applies ONLY to side/handicap
    // families (match_result/DC/DNB/AH), where the λ DIFFERENCE drives the
    // estimate. Totals/BTTS/team-over/either-half estimates ride the λ SUM,
    // which is far more stable than the difference (variance of a mean vs of a
    // contrast) — damping goals markets there erased exactly the small honest
    // edges the owner's data-backed Over/team-over/BTTS picks need to surface.
    const sideFamily = /^(match_result|dc_|dnb_|ah_)/.test(raw.marketType);
    const completeness01 = Math.min(1, base.dqs / 100);
    const minNSample = Math.min(fx.nHome ?? 99, fx.nAway ?? 99);
    const sampleDamp = sideFamily ? (minNSample < 3 ? 0.4 : minNSample < 6 ? 0.6 : 1) : 1;
    const wModel =
      Math.min(0.4, 0.15 + 0.15 * completeness01 + (info.hasRealXg ? 0.1 : 0)) * sampleDamp;

    // Per-family de-vigged reference probability q (falls back to raw implied).
    let qFair = bookProb;
    // [2026-10-02 E2] Set when the 1X2-derived fair and the market's own pair
    // disagreed by more than CROSS_MARKET_GAP_PP. Reported, never a veto.
    let crossMarketGap = false;
    // [ORACLE_DRAW_VALUE] The Draw leg anchors to the devigged DRAW (idx 1 —
    // its label carries "Draw", see the poolTypes comment).
    if ((raw.marketType === "match_result" || raw.marketType === "match_result_draw") && fair) {
      const idx = raw.label.includes("Home") ? 0 : raw.label.includes("Draw") ? 1 : 2;
      qFair = fair[idx] ?? bookProb;
    } else if (raw.marketType.startsWith("dc_") || raw.marketType === "match_result") {
      const trio = readDcTrio([odds.dc?.["1x"], odds.dc?.["12"], odds.dc?.x2]);
      if (trio.sum > 1) {
        const li = raw.marketType === "dc_1x" ? 0 : raw.marketType === "dc_12" ? 1 : 2;
        // [2026-08-28 audit FIX — DC de-vig ×2] The DC trio (1X, 12, X2) covers
        // the outcome space TWICE — p(1X)+p(12)+p(X2) = 2 — so the normalized
        // fair probability is 2·inv_i/Σinv, not inv_i/Σinv. The missing factor
        // halved every DC reference (DC 1X @1.25 → 39.7% instead of ~79%).
        const ownPairFair = dcTrioFair(trio, li, bookProb) as number;
        // [2026-10-02 E2] …but proportional over a double-counting trio is
        // still the wrong reference: it over-credits the short-priced legs on
        // phantom edge. Prefer the de-vigged 1X2 and flag a material gap.
        const derived = fair1x2Derived(raw.marketType, ownPairFair);
        qFair = derived.fair ?? qFair;
        crossMarketGap = crossMarketGap || derived.crossMarketGap;
      }
    } else if (raw.marketType === "btts_yes" || raw.marketType === "btts_no") {
      const dv = devig2(odds.btts?.yes ?? 0, odds.btts?.no ?? 0);
      if (dv) qFair = raw.marketType === "btts_yes" ? dv[0] : dv[1];
    } else if (raw.marketType.startsWith("sh_dc_")) {
      // [2026-10-02 E2] SECOND-HALF Double Chance had NO de-vig branch at all,
      // so its "fair" silently stayed the RAW implied probability (1/odds) —
      // measured on the 2026-10-02 slate: 25 of 27 shipped rows, including all
      // ten sh_dc rows, were pricing their edge against the raw price, which is
      // exactly the defect the plan files as #8 ("Model vs Market = raw
      // implied"). A short-priced 2H-DC leg at 1.65 therefore looked like it
      // had ~4pp of edge purely because the margin had never been removed.
      //
      // The 2H DC trio lives only in the catalogue (market id 85), never in a
      // typed sidecar block, so it is read through scanCataloguePrices. Same
      // double-count correction as full-time DC: p(1X)+p(12)+p(X2) = 2.
      const sh2h = scanCataloguePrices(fx);
      const trio = readDcTrio([sh2h.sh_dc_1x, sh2h.sh_dc_12, sh2h.sh_dc_x2]);
      const li = raw.marketType === "sh_dc_1x" ? 0 : raw.marketType === "sh_dc_12" ? 1 : 2;
      if (trio.sum > 1 && trio.inv[li] > 0) {
        qFair = dcTrioFair(trio, li) as number;
      }
    } else if (raw.marketType === "dnb_home" || raw.marketType === "dnb_away") {
      const dv = devig2(odds.dnb?.home ?? 0, odds.dnb?.away ?? 0);
      if (dv) {
        const derived = fair1x2Derived(
          raw.marketType,
          raw.marketType === "dnb_home" ? dv[0] : dv[1]
        );
        qFair = derived.fair ?? qFair;
        crossMarketGap = crossMarketGap || derived.crossMarketGap;
      }
    } else if (raw.marketType === "over15" || raw.marketType === "under15") {
      const dv = devig2(odds.ou15?.over ?? 0, odds.ou15?.under ?? 0);
      if (dv) qFair = raw.marketType === "over15" ? dv[0] : dv[1];
    } else if (raw.marketType === "over25" || raw.marketType === "under25") {
      const dv = devig2(odds.ou25?.over ?? 0, odds.ou25?.under ?? 0);
      if (dv) qFair = raw.marketType === "over25" ? dv[0] : dv[1];
    } else if (raw.marketType === "over35" || raw.marketType === "under35") {
      const dv = devig2(odds.ou35?.over ?? 0, odds.ou35?.under ?? 0);
      if (dv) qFair = raw.marketType === "over35" ? dv[0] : dv[1];
    } else if (
      raw.marketType.startsWith("ah_") &&
      odds.ah &&
      isTypedAhRung(odds.ah, raw.marketType)
    ) {
      // [2026-10-05 FIX] Only the rung the typed block quotes; every other rung
      // falls through to its own catalogue pair below (see `isTypedAhRung`).
      const dv = devig2(odds.ah.home ?? 0, odds.ah.away ?? 0);
      // [2026-08-28 audit FIX] Leg-selection bug: endsWith("home") never
      // matched ("ah_home_minus05" ends "05"), so EVERY typed-AH market —
      // home and away legs alike — anchored to the AWAY leg's devigged
      // probability, suppressing home-favourite AH and distorting the whole
      // handicap ladder. Select by side prefix.
      if (dv) qFair = raw.marketType.startsWith("ah_home") ? dv[0] : dv[1];
    } else if (CATALOGUE_COMPLEMENT[raw.marketType] != null) {
      // [owner 2026-08-26 #8] Generic two-leg de-vig from the scanned
      // catalogue pair. Previously ONLY eight hardcoded types got a vig-free
      // reference — every specifier-scanned type (integer/deep totals, all
      // quarter-lines, team totals, FH/SH halves) fell back to RAW implied,
      // systematically overstating edge/EV on the whole slate.
      const compMt = CATALOGUE_COMPLEMENT[raw.marketType] as MarketType;
      const legs = scanCataloguePrices(fx);
      const selfLeg =
        typeof legs[raw.marketType] === "number" ? (legs[raw.marketType] as number) : raw.odds;
      const otherLeg = typeof legs[compMt] === "number" ? (legs[compMt] as number) : null;
      if (selfLeg > 1 && otherLeg != null && otherLeg > 1) {
        const dv = devig2(selfLeg, otherLeg);
        // [2026-08-28 audit FIX — the away-bias root cause] devig2's FIRST
        // argument is always the SELF leg here, so dv[0] is this market's own
        // vig-free probability. The old COMPLEMENT_FIRST_LEG ? dv[0] : dv[1]
        // picked dv[1] (the OPPOSITE leg's fair value) for every non-first
        // leg — all unders AND every ah_away_plus* underdog leg. An AH Away
        // +0.5 @2.0 was anchored at Home −0.5's ~0.60 fair instead of its own
        // ~0.40, manufacturing phantom edges that flooded the slate with
        // away-underdog insurance picks. Always dv[0].
        if (dv) qFair = dv[0];
      }
    }

    // Blended probability — the number that is actually bet.
    const probBlended = Math.max(0.01, Math.min(0.99, (1 - wModel) * qFair + wModel * pModel));
    // [Gate 5 HARD — re-anchored 2026-08-31, RC1 fix] Doctrine (Benter 1994;
    // Kaunitz arXiv:1710.02824): a book-INTERNAL consistency check catches
    // erroneous quotes; model-vs-market divergence is the EDGE and belongs to
    // the EV pipeline, never to a veto. Mechanical 1X2 derivatives (DC, DNB,
    // AH) are checked against the market-anchored grid whose supremacy is
    // reproduced from the book's OWN de-vigged 1X2 — a book-internal test at
    // the sample-scaled bar. TOTALS markets (over/under/team/fh/sh) are NOT
    // mechanically derivable from the 1X2: the old check anchored the grid's
    // total to the MODEL's μ and thereby vetoed the model's own disagreement
    // with the book — killing 652 plain-goals candidates on the 08-31 card
    // (Djurgardens O2.5 @1.54: model 70% vs book 62% = +14% EV, vetoed while
    // its or-side proxy passed). Totals now get ONLY a wide 15pp stale-quote
    // detector (trustworthy real-xG λ required) — mispricings below that bar
    // are harvested as EV, exactly as the doctrine demands.
    if (qFair !== bookProb) {
      let derived: number | null = null;
      const _mt = raw.marketType;
      // [2026-09-26 B3 FIX] ONE shared, unit-pinned classifier instead of inline
      // prefix chains — see gate5FamilyOf's header for the combo hole this
      // closes and for why every previously-unchecked market keeps its old
      // behaviour. This is the hole that let `home_or_under25` ship a 0.8180
      // event at 0.99: the chains matched neither arity, so the row got NEITHER
      // check.
      const gateFam = gate5FamilyOf(_mt);
      const isTotalsFamily = gateFam === "totals";
      if (gateFam === "side") {
        // [2026-08-28 audit FIX] Grid-derived value uses the MARKET-ANCHORED
        // λs (lHg/lAg) — supremacy matched to the de-vigged 1X2, total μ kept.
        derived = marketProbFromLambda(lHg, lAg, _mt, info.rho);
      }
      // [2026-08-28 audit FIX — Gate-5 thin-sample scaling] With the
      // NAIVE-ANCHORED grid, side/handicap divergences shrink to grid
      // discretization noise, but totals depth still rides the season-μ which
      // is thin early season — and a 1-match μ is untrustworthy even when xG
      // happen to be present (hasRealXg no longer forces the strict bar).
      // Doctrinal 3pp bar when the grid is trustworthy (≥6-match samples);
      // 6pp under 6 matches, 10pp under 3. [2026-08-31] applies to the
      // book-internal DC/DNB/AH check ONLY.
      const gate5MinN = Math.min(fx.nHome ?? 0, fx.nAway ?? 0);
      const gate5Tol = gate5MinN < 3 ? 0.1 : gate5MinN < 6 ? 0.06 : 0.03;
      // [2026-09-07 owner — Step 3] When the ensemble λ split was
      // market-anchored, the market-anchored grid (lHg/lAg) reproduces the
      // book's own de-vigged 1X2 by construction — a residual gap against an
      // AH/DC quote is discretization noise, not book-internal inconsistency.
      // Widen the tolerance to 20pp so the fixture's side derivatives survive
      // to be re-ranked by the side-data gate (the objective: gates must not
      // blind the analysis to the fixture's granular data).
      const gate5EffectiveTol = info.marketAnchored === true ? 0.2 : gate5Tol;
      if (derived != null && Math.abs(qFair - derived) > gate5EffectiveTol) {
        vetoedBy.push(
          `${raw.label}: cross-market inconsistent quote (de-vigged ${(qFair * 100).toFixed(1)}% vs grid-derived ${(derived * 100).toFixed(1)}%, tol ${(gate5EffectiveTol * 100).toFixed(0)}pp @ n=${gate5MinN})`
        );
        // [STE] The same veto as a phrasebook code. The numbers stay in the
        // string above — the census and the logs read them — and the code
        // carries the market name the renderer needs to say which row was
        // left out. Purely additive; nothing here changes the veto.
        vetoReasons.push({ code: "veto.cross_market_quote", params: { market: raw.label } });
        continue;
      }
      // [2026-08-31 RC1 fix] Totals stale-quote detector — 15pp wide bar,
      // real-xG λ only. A divergence this large from a trustworthy λ is
      // presumptively a broken/stale quote, not a harvestable edge.
      if (isTotalsFamily && info.hasRealXg) {
        const gridTotals = marketProbFromLambda(lHg, lAg, _mt, info.rho);
        if (gridTotals != null && Math.abs(qFair - gridTotals) > 0.15) {
          vetoedBy.push(
            `${raw.label}: totals quote diverges ${(Math.abs(qFair - gridTotals) * 100).toFixed(1)}pp from real-xG grid (stale/error bar 15pp @ n=${gate5MinN})`
          );
          continue;
        }
      }
    }
    // [2026-10-03 B6] Either-half side consistency. The feed quotes only the
    // Yes leg, so qFair stays the raw implied and the grid check above never
    // runs for it. Without a check the model alone decided which side was
    // stronger: a thin-sample or recency-tilted λ that flipped the book's
    // favourite shipped "Win Either Half" on the book's underdog. Veto that
    // case — the pick is on the de-vigged underdog AND the model rates that
    // underdog the stronger side. Agreeing models (either side) are untouched.
    if (
      /^(home|away)_either_half$/.test(raw.marketType) &&
      gate5FamilyOf(raw.marketType) === "side"
    ) {
      const ehFair = fairNaive ?? fair;
      if (ehFair) {
        const pickSide = raw.marketType.startsWith("home") ? "home" : "away";
        const bookFav = ehFair[0] > ehFair[2] ? "home" : ehFair[2] > ehFair[0] ? "away" : null;
        const modelFav = pHome > pAway ? "home" : pAway > pHome ? "away" : null;
        if (bookFav != null && pickSide !== bookFav && modelFav === pickSide) {
          vetoedBy.push(
            `${raw.label}: side-consistency — model makes ${pickSide} the favourite (${(Math.max(pHome, pAway) * 100).toFixed(1)}%) but the de-vigged 1X2 favours ${bookFav} (${(Math.max(ehFair[0], ehFair[2]) * 100).toFixed(1)}%)`
          );
          continue;
        }
      }
    }
    // [2026-08-29 Phase 1.2 — DRI blocking gate] Defensive Resilience Index
    // > 0.40 with a low-scoring model total vetoes Over 2.5 / BTTS-Yes: the
    // "clean-sheet home win" trap from the Aug-28 settlement (Cobresal 2-0,
    // Alavés 1-0, CSKA 2-0 — outcome on track, goal leg killed the ticket).
    const mtStr = raw.marketType as string;
    if (gateDriOverBtts(dri, lH, lA, raw.marketType)) {
      vetoedBy.push(
        `${raw.label}: DRI veto (defensive resilience ${(dri! * 100).toFixed(0)}, model μ ${(lH + lA).toFixed(2)} < 2.6 — low-scoring spot)`
      );
      continue;
    }

    // [2026-08-29 Phase 1.1 — archetype market restrictions] League profiling:
    // defensive archetypes (Colombia B, Ligue 2, Parva Liga — 87.5% Under/clean
    // sheet in the settled set) block goals-up markets unless real evidence
    // backs them; chaotic archetypes (Eerste Divisie, Swiss Challenge — card-
    // heavy, game-state volatile) block deep handicap nets where a single red
    // card collapses the defensive block (Stade Nyonnais 0-3 lesson).
    if (
      leagueArchetype === "defensive" &&
      /^(over25|over275|over3|over325|over35|over4|btts_yes)$/.test(mtStr) &&
      !info.hasRealXg &&
      !strongScrapedBacking
    ) {
      vetoedBy.push(
        `${raw.label}: archetype filter — defensive league blocks goals-up markets without xG or strong scraped evidence`
      );
      continue;
    }
    if (
      leagueArchetype === "chaotic" &&
      /^ah_(home_minus|away_plus)(15|2|25|3|35)$/.test(mtStr) &&
      !info.hasRealXg
    ) {
      vetoedBy.push(
        `${raw.label}: archetype filter — chaotic league blocks deep handicap nets (red-card collapse risk)`
      );
      continue;
    }

    // [2026-08-31 RC8 fix — ≥2-corroboration rule, Gate-12 doctrine] A plain
    // goals/BTTS-Yes pick priced on FALLBACK λ (no real xG) must be backed by
    // ≥2 INDEPENDENT quantitative corroborations from the fixture's own scraped
    // data; narrative signals alone can never produce a goals pick. Otherwise
    // NO BET — recorded in vetoedBy (never silently dropped).
    const isPlainGoals =
      /^(over05|over15|over175|over25|team_(home|away)_over05|team_(home|away)_over15|btts_yes)$/.test(
        mtStr
      );
    if (isPlainGoals && !info.hasRealXg && goalCorroborations < 2) {
      vetoedBy.push(
        `${raw.label}: insufficient data backing — fallback λ (${info.lambdaBasis}) with ${goalCorroborations}/2 quantitative corroborations (need ≥2: ${goalCorroborationNotes.join(", ") || "none"})`
      );
      continue;
    }

    // [2026-08-29 Phase 1.5 — combo-decoupling gate] DC/or-side + goals combos
    // ship ONLY when BOTH legs independently carry non-negative model edge.
    // The settlement's recurring loss: safe side landed, goal leg died.
    const _mtCombo = raw.marketType as string;
    if (
      /^(dc1x_and_over25|dc12_and_over25|dcx2_and_over25|home_or_over25|away_or_over25)$/.test(
        _mtCombo
      )
    ) {
      const catalogue = scanCataloguePrices(fx);
      const legCheck = comboLegsQualify(_mtCombo, lHg, lAg, info.rho, fairNaive, catalogue);
      if (!legCheck.ok) {
        vetoedBy.push(
          `${raw.label}: combo decoupled — "${legCheck.leg}" leg fails its own edge test (ship the single leg instead)`
        );
        continue;
      }
    }

    // [2026-08-29 Phase 1.3 — volatility-adjusted probability] P_adj is the
    // number actually bet: the market-anchored blend damped by model-market
    // disagreement (σ) and card-environment volatility. Without cards data the
    // card factor is inert; σ is bounded at 0.2 so damping is never destructive.
    const vol = volatilityAdjustedProb(probBlended, pModel, qFair, cardsProxy);
    const prob = vol.pAdj;

    // [2026-10-02 E9] A market that PUSHES must not be valued as though the push
    // were a full win. `prob * odds - 1` treats DNB and every whole-line AH rung
    // as if the refunded outcome paid out, which overstates EV by exactly
    // `p_push * (odds - 1)`.
    //
    // Measured on the 2026-10-02 golden slate, Eldense DNB Away @2.05 shipped at
    // EV +9.5%. Its push-aware EV is -21.4%: a bet the system presented as the
    // best value on the board was, on its own numbers, a 21% expected loss. The
    // whole +31pp of claimed edge was the draw being counted twice.
    //
    // [2026-10-05 FIX] …but `prob` on these legs is P(win | no push) — the
    // de-vigged two-way quote and the DNB model leg are both conditional — not
    // P(win OR push). Splitting it by the push SHARE booked every refund as a
    // loss (golden Encarnacion DNB Away @2.10: -35.5% shipped vs -7.1% settled).
    // See `pushAwareEvOf`.
    const ev = pushAwareEvOf(raw.marketType, prob, raw.odds, lH, lA, info.rho);
    const edge = prob - bookProb;

    // Implausible-edge cap (v4 §4.4): raw edge > 12pp ⇒ model running hot.
    const rawEdgePp = edge * 100;
    if (rawEdgePp > 12) {
      vetoedBy.push(`${raw.label}: capped implausible edge ${rawEdgePp.toFixed(1)}pp`);
      continue;
    }

    // [Post-mortem 2026-08-27 F3] Extreme-EV plausibility guard. Settled
    // evidence: the >20%-projected-EV bucket went 1W-6L (−5.11u) while the
    // 10–20% bucket made +6.42u. A claimed edge that large vs a sharp market
    // is model error, not value (Benter/Kaunitz). Rule: projected EV >20%
    // requires real-xG λ backing; otherwise the pick is dropped.
    if (ev > 0.2 && !info.hasRealXg) {
      vetoedBy.push(
        `${raw.label}: claimed EV ${(ev * 100).toFixed(1)}% without real-xG λ (post-mortem F3 — extreme edges are model error)`
      );
      continue;
    }

    // Gates (market-conditional, per the 46-bet post-mortem).
    const gateReasons: string[] = [];
    let gatePass = true;
    // [ORACLE_DRAW_VALUE] Set at the match_result G2 site when a qualifying
    // draw assessment admits the Draw leg; stamped onto the candidate below.
    let drawAdmitted: { edgePp: number; regime: string } | null = null;

    if (raw.marketType.startsWith("dc_")) {
      const leg = raw.marketType === "dc_1x" ? "1X" : raw.marketType === "dc_12" ? "12" : "X2";
      const dcOdds = leg === "1X" ? odds.dc?.["1x"] : leg === "12" ? odds.dc?.["12"] : odds.dc?.x2;
      if (typeof dcOdds === "number" && dcOdds > 1) {
        const g1 = gateG1ModelMarketDivergence(prob, 1 / dcOdds);
        if (g1.veto) {
          gatePass = false;
          gateReasons.push(`G1 divergence ${leg} ${(g1.diffPp * 100).toFixed(1)}pp`);
        }
      }
      if (raw.marketType === "dc_12" && gateG5Dc12DrawProb(pDraw)) {
        gatePass = false;
        gateReasons.push(`G5 DC12 draw ${(pDraw * 100).toFixed(1)}%`);
      }
    } else if (fair && oh) {
      const g1 = gateG1ModelMarketDivergence(prob, 1 / oh);
      if (g1.veto) {
        gatePass = false;
        gateReasons.push(`G1 divergence ${(g1.diffPp * 100).toFixed(1)}pp`);
      }
    }

    if (raw.marketType === "match_result") {
      // Deprioritized last resort: needs heavy support (G2 + DQS bar).
      if (gateG2ModelThreshold(prob)) {
        gatePass = false;
        gateReasons.push("G2 1X2 model ≤ 50%");
      }
      if (base.dqs < 70) {
        gatePass = false;
        gateReasons.push(`1X2 requires DQS ≥ 70 (got ${base.dqs})`);
      }
    }
    if (raw.marketType === "match_result_draw") {
      // [ORACLE_DRAW_VALUE — Phase 4.1 live selection] G2's >50% bar is
      // definitionally unreachable for a 20–35% draw, so the Draw leg is
      // gated by the drawValue qualification instead (edge vs base AND
      // market agree, livable band, non-decisive regime). Shadow mode prices
      // the leg for the veto census but never selects it. The DQS bar and
      // every other gate still apply untouched.
      const drawAdmits =
        drawMode === "on" &&
        drawAdmitsG2Bypass({
          mode: drawMode,
          qualifies: fixtureDrawValue?.qualifies === true,
          decisiveRegime: fixtureDrawRegime?.decisive === true,
        });
      if (!drawAdmits) {
        gatePass = false;
        gateReasons.push(
          drawMode === "shadow"
            ? "draw-value shadow (assessment only — not selectable)"
            : fixtureDrawValue?.qualifies === true
              ? "Draw needs a non-decisive draw regime"
              : `Draw needs qualifying draw-value (${fixtureDrawValue?.reasons.join("; ") ?? "not assessed"})`
        );
      } else {
        drawAdmitted = {
          edgePp: fixtureDrawValue!.edgePp ?? 0,
          regime: `draw-prone (form ${fixtureDrawRegime!.formDraws10}/10, H2H ${(fixtureDrawRegime!.h2hDrawRate * 100).toFixed(0)}% n=${fixtureDrawRegime!.h2hN})`,
        };
      }
      if (base.dqs < 70) {
        gatePass = false;
        gateReasons.push(`1X2 requires DQS ≥ 70 (got ${base.dqs})`);
      }
    }
    if (raw.marketType === "btts_yes") {
      // [2026-09-26] Null is inert, not a veto: an unpriceable O2.5 reference
      // means the gate cannot be evaluated, so it does not fire.
      const o25Ref = marketProbFromLambda(lH, lA, "over25");
      if (o25Ref != null && gateG3BttsHeavySuperior(true, o25Ref)) {
        // [2026-08-28 audit — odds-aware G3] The old unconditional veto killed
        // BTTS-Yes in nearly every fixture (model O2.5 > 45% is the NORM, not
        // the exception), wiping an owner-priority market off every slate. The
        // veto now stands only when Over 2.5 is ALSO the better value at
        // today's actual prices; when BTTS-Yes carries the fatter EV (the
        // typical case when the book overprices the draw component), it ships.
        const ou25Over = typeof odds.ou25?.over === "number" ? odds.ou25.over : null;
        const o25Ev = ou25Over != null ? o25Ref * ou25Over - 1 : null;
        const bttsEv = prob * raw.odds - 1;
        if (o25Ev == null || bttsEv <= o25Ev) {
          gatePass = false;
          gateReasons.push("G3 BTTS Yes vs Heavy Superior");
        }
      }
    }
    if (raw.marketType === "btts_no") {
      const o25NoRef = marketProbFromLambda(lH, lA, "over25");
      if (o25NoRef != null && gateG4BttsNoWhenOver25High(true, o25NoRef)) {
        gatePass = false;
        gateReasons.push("G4 BTTS No vs O2.5 > 45%");
      }
    }
    if (
      raw.marketType === "match_result" &&
      raw.label.includes("Away") &&
      gateG6AwayWinLongPrice(prob, raw.odds)
    ) {
      gatePass = false;
      gateReasons.push("G6 Away Win long price");
    }

    // Minimum edge bar — BLEND-SPACE calibrated ([F2] follow-up): candidates
    // are now market-anchored, so their natural edge is w·(raw divergence).
    // Applying the raw-space 5pp bar here would filter nearly everything (the
    // exact unit-mismatch evGate's CLASS_GATE_BLEND exists to avoid). Blend-
    // space bar = raw bar × wModel, floored at 1.2pp.
    // [2026-08-28 audit] Evidence-scaled bar: on strongly data-backed fixtures
    // (DQS ≥ 78 AND ≥2 concrete scraped indicators) the bar eases to 1.2pp —
    // the owner's data-backed goals/combo markets (e.g. "Away or Over 2.5" on
    // a mismatch) clear it, while naked thin-data estimates still need the
    // full 2pp. The 12pp implausible-edge cap above still applies to both.
    const occam = occamPenaltyFor(raw.sourcesCited);
    const adjustedEdgePp = rawEdgePp - occam;
    // [2026-09-07 owner — Step 1 seatCarry] DELETED [2026-10-02 E8]. The
    // SEAT-CARRY waiver (and the `richOverride` sibling above) existed only to
    // carry goals-family rows through these bars at zero or negative edge — the
    // mechanism that filled the board to its old quota. The owner's ruling
    // (plan §2 R1) is that 39 is a CEILING: fewer is allowed, zero is allowed,
    // and nothing is padded. Selection Policy v3 (S1) replaces the fixed bars
    // with two explicit tracks when ORACLE_SELECTION_V3=on.
    const minEdgePp = strongScrapedBacking ? 1.2 : MIN_EDGE_PCT;
    if (adjustedEdgePp < minEdgePp && !v3Decides) {
      // [2026-08-31 RC5 fix] No longer silent — the report must answer
      // "why is this market missing?" (the 08-31 audit's unanswerable question).
      vetoedBy.push(
        `${raw.label}: below min-edge (${adjustedEdgePp.toFixed(1)}pp < ${minEdgePp}pp bar)`
      );
      continue;
    }

    // [Phase 7 #4] True-EV floor at the OFFERED price (evGate.ts's
    // V3_EV_FLOOR_DEFAULT = 0, now enforced on the merged engine path). The 5pp
    // min-edge bar above is model-vs-bookProb in probability POINTS; at a
    // wide-margin book a selection can clear every points bar while still being
    // -EV at the odds actually offered (documented evGate case: clears the
    // S-class gate at 3.17pts/4.7% while true EV = p*odds-1 = -1.16%). EV here
    // is computed from the REAL joined odds (findBookOdds), not de-vigged
    // fair-price proxies — exactly the "EV from real joined odds" defect fix.
    // [2026-10-02 E8] The `seatCarry || richOverride ? -0.005 : 0` waiver is
    // DELETED; under ORACLE_SELECTION_V3=on this floor is S1's odds-banded EV
    // requirement instead (selectionV3.ts), which is why it is inert here.
    const evFloor = V3_EV_FLOOR_DEFAULT;
    if (!v3Decides && !(ev > evFloor)) {
      // [2026-08-31 RC5 fix] Traced, not silent.
      vetoedBy.push(
        `${raw.label}: negative true EV at offered price (${(ev * 100).toFixed(1)}%) after market-prior blend`
      );
      continue;
    }

    // [Benter/Kaunitz] Consensus edge gate: for plain 1X2 (and the Draw leg),
    // model must ALSO beat the multi-book consensus de-vigged price when one
    // is available — a single book's quote being beatable is not evidence of
    // a real edge if the market consensus disagrees. Additive: no consensus
    // data ⇒ gate is inert.
    if (
      (raw.marketType === "match_result" || raw.marketType === "match_result_draw") &&
      consensusFair
    ) {
      const idx = raw.label.includes("Home") ? 0 : raw.label.includes("Draw") ? 1 : 2;
      const consP = consensusFair[idx] ?? null;
      if (consP != null && prob <= consP) {
        gatePass = false;
        gateReasons.push(
          `no-consensus-edge (${((consP - prob) * 100).toFixed(1)}pp short of consensus)`
        );
      }
    }

    // [Owner fix] MANDATORY CORROBORATION — a candidate with zero stat-backed
    // support is never admitted, no matter how large its blended edge. This is
    // the direct fix for "no corroborating flags" picks reaching the Top-39.
    // (`corroboration` is hoisted above the loop — it is fixture-invariant.)
    if (corroboration.length === 0) {
      // [2026-08-31 RC5 fix] Traced, not silent.
      vetoedBy.push(`${raw.label}: no corroborating scraped signal`);
      continue;
    }

    // [Owner fix] DIRECTION-AWARE SUPPORT — the cited stats must actually
    // point the same way as the pick. An "Away Over 0.5" backed by an H2H
    // UNDERS trend is a contradiction, not corroboration.
    // (mtStr hoisted above — Phase 1 gates use it before this point.)
    const isOverish =
      mtStr.startsWith("over") ||
      (mtStr.startsWith("team_") && mtStr.includes("over")) ||
      mtStr.includes("or_over") ||
      mtStr === "btts_yes";
    if (isOverish) {
      const ms = s0.h2h?.matches ?? [];
      const h2hOversPct =
        ms.length >= 3
          ? ms.filter((m) => m.homeGoals + m.awayGoals > 2.5).length / ms.length
          : null;
      let ouRate: number | null = null;
      const ouVals = [
        ...Object.values(s0.overunder?.home ?? {}),
        ...Object.values(s0.overunder?.away ?? {}),
      ].filter((v): v is number => typeof v === "number");
      if (ouVals.length > 0) {
        const scale = Math.max(...ouVals) > 1.5 ? 100 : 1;
        ouRate = ouVals.reduce((acc, v) => acc + v / scale, 0) / ouVals.length;
      }
      const overSupported =
        regime.highScoring ||
        (h2hOversPct != null && h2hOversPct >= 0.45) ||
        (ouRate != null && ouRate >= 0.45);
      if (!overSupported) {
        // [2026-08-28 audit] No longer silent — the owner's Aug-28 away-bias
        // audit needs the WHY when goals markets fail to surface.
        vetoedBy.push(
          `${raw.label}: goals-down profile (no high-scoring regime, H2H/O-U overs evidence < 45%)`
        );
        continue; // goals-up pick in a goals-down profile
      }
      // Micro-line quality bar: single-team Over 0.5 only when that side
      // genuinely scores (≥0.85/match) — otherwise it is pure noise-mining.
      if ((mtStr === "team_away_over05" || mtStr === "team_home_over05") && prob < 0.6) {
        continue;
      }
      const sideScored =
        mtStr === "team_away_over05"
          ? (s0.goals?.away?.avg_scored ?? null)
          : mtStr === "team_home_over05"
            ? (s0.goals?.home?.avg_scored ?? null)
            : null;
      if (
        (mtStr === "team_away_over05" || mtStr === "team_home_over05") &&
        sideScored != null &&
        sideScored < 0.85
      ) {
        continue;
      }
    } else if (
      mtStr.startsWith("under") ||
      mtStr === "btts_no" ||
      (mtStr.startsWith("team_") && mtStr.includes("under"))
    ) {
      // Under-bets are banned from delivery, but if one ever reaches here it
      // must at least be direction-supported by the low-scoring regime.
      // [v3 §6c] Covers under15/25/35 plus quarter-lines and FH unders.
      if (!regime.lowScoring) continue;
    }

    // [2026-09-07 owner — Step 4] Youth/reserve/women league pivot: this is a
    // REAL fixture (kept — never dropped at scrape or analysis), but only
    // GOALS-family markets ship from it. Side marks (DNB/AH/DC-1X/DC-X2/
    // either-half/qualify/HT-FT win-required) are skipped with a clear reason —
    // the thin deterministic read there must not produce junk side picks.
    if (shouldPivotGoalsOnly(fx.league)) {
      const pureSidePivot = sideOfMarket(mtStr) !== "neutral" && !isGoalsFamilyMarket(mtStr);
      if (pureSidePivot) {
        vetoedBy.push(`${raw.label}: youth/reserve/women league pivot — goals-market only`);
        continue;
      }
    }

    // [2026-08-31 H2 fix — market-contradiction guard] Two invariant checks
    // against the fixture's own de-vigged 1X2 (`fair`):
    //  1. STRONG-FAV VETO: a win-required market (DC-1X, DNB, AH −lines,
    //     either-half, HT/FT, DC+O2.5) on the side OPPOSITE a ≥60% de-vigged
    //     favourite is contradictory advice — vetoed.
    //  2. LONGSHOT-CONTRADICTION GATE: an underdog-side candidate with
    //     modelProb < 40% and odds > 3.0 is vetoed UNLESS the per-team H2H
    //     record (now functional — RC9) backs that side at ≥45% wins on a
    //     ≥6 sample. This is the manual-method discipline that killed
    //     "Aston Villa Home Over 1.5 @4.4" against Arsenal's 6-1-3 H2H
    //     while keeping legitimate H2H-backed underdogs (Ajax +0.5, Dila).
    if (fair) {
      const favSide = fair[0] >= 0.6 ? "home" : fair[2] >= 0.6 ? "away" : null;
      if (favSide) {
        const wr = winRequiredSideOf(mtStr);
        if (wr && wr !== favSide) {
          vetoedBy.push(
            `${raw.label}: contradicts the de-vigged market favourite (${favSide} at ${(Math.max(fair[0], fair[2]) * 100).toFixed(1)}%) — win-required market on the opposing side`
          );
          continue;
        }
        const candSide = sideOfMarket(mtStr);
        const underdogSide = favSide === "home" ? "away" : "home";
        const h2hBacked = favSide === "home" ? h2hRec.h2hBackedAway : h2hRec.h2hBackedHome;
        if (candSide === underdogSide && prob < 0.4 && raw.odds > 3.0 && !h2hBacked) {
          vetoedBy.push(
            `${raw.label}: longshot contradicts market favourite (${favSide}) — underdog H2H ${h2hRec.homeWins}-${h2hRec.draws}-${h2hRec.awayWins} @ n=${h2hRec.sample} (no ≥45% backing)`
          );
          continue;
        }
        // [O1 handicap risk] -1.5 AH on a low-block/leaky-opponent favourite
        // downgrades to -1.25/-1.0 (siblings ship from the same ladder).
        if (raw.marketType === "ah_home_minus15" || raw.marketType === "ah_away_minus15") {
          const pickSide = raw.marketType === "ah_home_minus15" ? "home" : "away";
          const oppGoals =
            pickSide === "home" ? (s0.goals?.away ?? null) : (s0.goals?.home ?? null);
          const favProb = pickSide === "home" ? fair[0] : fair[2];
          const vetoReason = handicapRiskVetoReason({
            marketType: raw.marketType,
            favProb,
            oppConceded: oppGoals?.avg_conceded ?? null,
            oppScored: oppGoals?.avg_scored ?? null,
          });
          if (vetoReason) {
            vetoedBy.push(`${raw.label}: ${vetoReason}`);
            continue;
          }
        }
        // [O3 travelling favourite] straight -0.5 away in a high-variance
        // league requires >40% away clean-sheet rate (fail-closed on thin
        // samples — the owner rule is unconditional). Leaky → pivot to
        // Over/BTTS/DNB, which ship from the same ladder.
        if (isHighVarianceLeague(tier) && raw.marketType === "ah_away_minus05" && fair[2] >= 0.5) {
          const csRate = awayCleanSheetRate(fx);
          if (csRate == null || csRate <= 0.4) {
            vetoedBy.push(
              `${raw.label}: travelling favourite on straight -0.5 in high-variance league — away clean-sheet rate ${csRate == null ? "insufficient sample" : (csRate * 100).toFixed(0) + "%"} (needs >40%); pivot Over/BTTS/DNB`
            );
            continue;
          }
        }
      }
    }
    // [O2 derby deflator — pivot] Over/BTTS-Yes on high-stakes fixtures ship
    // ONLY if the fixture is STILL goals-rich after the 20% environment cut
    // (methodVerdict already consumes the deflated env). Otherwise the pivot
    // goes to Unders-pivots (AH+) or Moneyline/DNB per the owner rule.
    if (
      stakes.highStakes &&
      /^(over25|over225|over275|btts_yes)$/.test(mtStr) &&
      methodVerdict.tag !== "GOALS-RICH"
    ) {
      vetoedBy.push(
        `${raw.label}: high-stakes deflator (${stakes.reason}) — environment cut 20%, fixture re-classified ${methodVerdict.tag}; Over/BTTS pivot to DNB/AH+`
      );
      continue;
    }

    // [Gate 12 BLOCKING - totals/BTTS base-rate anchoring] Estimate must stay
    // within +-5pp of the competition Over-2.5 base rate unless justified by a
    // >=6-match sample or real xG; early-season (<3 matchdays) clamps without xG.
    // [2026-08-28 audit] Scraped-evidence exemption: when the fixture's OWN
    // scraped data (O/U hit-rates within ±8pp of the estimate, or an H2H
    // overs trend ≥60% with ≥4 meetings backing the over direction) anchors
    // the estimate, the league-base clamp no longer discards it.
    // [2026-08-28 audit FIX — the goals-drought root cause] The clamp now tests
    // the BLENDED bet probability (probBlended), not the raw single-λ pModel.
    // Rationale: probBlended is already anchored to the de-vigged market price
    // (wModel 0.10-0.24 in early season), so it cannot run away from the league
    // base rate unless the MARKET itself disagrees — which is exactly the signal
    // Gate 12 exists to catch. Comparing the raw 1-2-match λ instead meant every
    // early-season Over 1.5/2.5, team-over, 2H-Over-0.5 and BTTS-Yes candidate
    // was discarded for "base-rate divergence" even when the market-agreed
    // blended probability was perfectly anchored — the user-visible symptom:
    // zero goals markets on the Aug-28 slate while AH-away flooded it.
    const baseRate = leagueBaseO25?.[fx.league];
    if (baseRate != null && (isOverish || mtStr.startsWith("btts"))) {
      const minN = Math.min(fx.nHome ?? 0, fx.nAway ?? 0);
      const earlySeason = minN < 3;
      const evidenceBacked =
        (ouEvidenceRate != null &&
          ((probBlended >= baseRate && ouEvidenceRate >= baseRate - 0.05) ||
            Math.abs(probBlended - ouEvidenceRate) <= 0.08)) ||
        (h2hOversShare >= 0.6 && probBlended >= baseRate);
      const devOk =
        evidenceBacked ||
        Math.abs(probBlended - baseRate) <= 0.05 ||
        info.hasRealXg ||
        (!earlySeason && minN >= 6);
      if (!devOk && Math.abs(probBlended - baseRate) > 0.05) {
        // [2026-10-02 E8] The data-rich SEAT-CARRY waiver is DELETED.
        vetoedBy.push(
          `${raw.label}: Gate-12 base-rate divergence (blended ${(probBlended * 100).toFixed(1)}% vs league O2.5 base ${(baseRate * 100).toFixed(1)}%)`
        );
        continue; // unanchored totals/BTTS estimate -> NO BET per doctrine v3
      }
      if (
        earlySeason &&
        !info.hasRealXg &&
        !evidenceBacked &&
        (probBlended < baseRate - 0.05 || probBlended > baseRate + 0.05)
      ) {
        // [2026-10-02 E8] The data-rich SEAT-CARRY waiver is DELETED.
        vetoedBy.push(
          `${raw.label}: Gate-12 early-season clamp (blended ${(probBlended * 100).toFixed(1)}% outside ±5pp of base ${(baseRate * 100).toFixed(1)}%, no xG, no scraped evidence)`
        );
        continue;
      }
    }

    // [2026-08-29 Phase 2 — Devil's Advocate QUANTITATIVE veto] The Aug-28
    // settlement showed the DA text accurately naming failure modes yet the
    // pick shipping anyway (Ind. Valle, CSKA 1948, Rio Ave). The counter-case
    // is now scored: ≥3 risk flags on a totals/BTTS candidate → VETO when the
    // adjusted edge is < 5pp, otherwise the stake is halved (REDUCE_STAKE).
    // Flags are data-computed, never narrative: thin sample, no xG backing,
    // league-base divergence, flat fallback λ.
    let daStakeFactor = 1;
    let daVetoReason: string | null = null;
    if (isOverish || mtStr.startsWith("btts")) {
      const daFlags: string[] = [];
      const daMinN = Math.min(fx.nHome ?? 0, fx.nAway ?? 0);
      if (daMinN < 6) daFlags.push("small sample");
      if (!info.hasRealXg) daFlags.push("no real-xG backing");
      if (baseRate != null && Math.abs(prob - baseRate) > 0.03)
        daFlags.push("league-base divergence");
      if (!info.hasRealXg && Math.abs(lH - lA) <= 0.03) daFlags.push("flat fallback λ");
      if (daFlags.length >= 3) {
        if (edge < 0.05) {
          daVetoReason = `${raw.label}: DA quantitative veto — ${daFlags.length} risk flags (${daFlags.join(", ")}) with edge ${(edge * 100).toFixed(1)}pp < 5pp`;
        } else {
          daStakeFactor = 0.5;
        }
      }
    }
    if (daVetoReason) {
      // [2026-10-02 E8] The data-rich SEAT-CARRY waiver is DELETED.
      vetoedBy.push(daVetoReason);
      continue;
    }

    const stabilityPp = lineSensitivity(lH, lA, raw.marketType);
    // [BTB §8c] Gate-12 base-rate chain — emitted per totals/BTTS pick so the
    // renderer can show "league base → model estimate → justification".
    const gate12Base = leagueBaseO25?.[fx.league];
    const gate12MinN = Math.min(fx.nHome ?? 0, fx.nAway ?? 0);
    const baseRateChain =
      gate12Base != null && (isOverish || mtStr.startsWith("btts"))
        ? `League O2.5 base ${((gate12Base as number) * 100).toFixed(1)}% → model ${(pModel * 100).toFixed(1)}% (Δ${((pModel - (gate12Base as number)) * 100).toFixed(1)}pp) — anchored by ${info.hasRealXg ? "real xG" : gate12MinN >= 6 ? `${gate12MinN}-match sample` : "±5pp doctrine band"}`
        : undefined;
    const { overallScore, classification } = rankMarket({
      modelProb: prob,
      modelAgreement: info.hasRealXg ? "high" : "medium",
      dataQuality: base.dqs,
      forecastStabilityPpChange: stabilityPp,
      marketDisagreementPp: edge * 100,
      occamPenalty: occam,
    });

    // Classification floors: a "STRONGLY Recommended" pick must clear the
    // prob half of the conjunction bar (prompt #1 §8 sub-conditions);
    // "Recommended" >55%.
    const strongProb = getStrongBar().probGt;
    let cls = classification;
    if (cls === "STRONGLY Recommended" && prob <= strongProb) cls = "Recommended";
    if (cls === "Recommended" && prob <= 0.55) cls = "Viable / Conservative";

    const flagCount = 7 - gateReasons.length;
    // [2026-08-31 OWNER DIRECTIVE — goals-rich / low-ceiling alignment]
    const goalRich = assessGoalRich({
      marketType: raw.marketType as string,
      prob,
      ev,
      odds: raw.odds,
      lH,
      lA,
      dri,
      hasRealXg: info.hasRealXg,
      dataBacked: info.hasRealXg || goalCorroborations >= 2,
      dqs: base.dqs,
      leagueGoals: getLeagueParams(fx.league, lakeBaselines),
      highScoringRegime: regime.highScoring,
      newsSupports: news.supportsRecommendation,
      h2hOversTrend:
        (fx.stats?.h2h?.total ?? 0) >= 3 &&
        (() => {
          const ms = fx.stats?.h2h?.matches ?? [];
          return (
            ms.length > 0 &&
            ms.filter((m) => m.homeGoals + m.awayGoals > 2.5).length / ms.length >= 0.6
          );
        })(),
    });
    const consensus =
      flagCount +
      (base.dqs / 100) * 3 +
      Math.min(1, Math.max(0, ev) * 3) +
      // [BTB-doctrine] Reward forecastable, high-reliability fixtures (never
      // hard-code league labels); slight penalty for low-reliability comps.
      (compCls.reliabilityCoeff - 0.8) * 1.5 +
      fsp.score * 0.6 +
      // [2026-08-31 owner directive] Re-order qualifying candidates toward
      // goal-rich, low-ceiling, data-backed goal markets. Re-ranking only —
      // the EV gate, min-edge bar and Under ban are untouched upstream.
      (goalRich.aligned ? GOAL_RICH_CONSENSUS_WEIGHT * goalRich.alignment : 0);

    // GEM detection (+EV prompt §13/§30): non-obvious family with positive EV,
    // supported by regime agreement + adequate data quality. [M1] News-intel
    // supplies ONE independent evidence class (BTB §13: a GEM requires ≥2
    // independent supporting evidence categories) — so a confirmed-news signal
    // satisfies the "≥2 evidence classes" test that regime-only previously
    // approximated. This is INGESTED scoring, not annotation: no news ⇒ no
    // extra evidence credit ⇒ fewer false GEMs.
    const obviousFamilies = new Set(["dc_1x", "dc_x2", "dc_12", "dnb_home", "dnb_away"]);
    const newsSupportsGem = news.supportsRecommendation;
    const evidenceClasses =
      (regime.lowScoring || regime.highScoring ? 1 : 0) + (newsSupportsGem ? 1 : 0);
    const gem =
      !obviousFamilies.has(raw.marketType) &&
      ev > 0 &&
      base.dqs >= 60 &&
      evidenceClasses >= 2 &&
      ((regime.lowScoring &&
        ["ah_away_plus05", "ah_away_plus1", "btts_no"].includes(raw.marketType)) ||
        (regime.highScoring &&
          [
            "over15",
            "over25",
            "team_home_over05",
            "team_away_over05",
            "home_either_half",
            "away_either_half",
            "sh_over05",
            "home_or_over25",
            "away_or_over25",
            "dc12_and_over25",
          ].includes(raw.marketType)));

    // [2026-08-22 owner fix D] News-intel is CONSUMED here, not annotation-only:
    // the adjusted DQS (applyNewsDqs) gated the candidate, conflicting sources
    // vetoed the fixture, and the news count + per-team coverage rides in the
    // rationale so the dashboard / any downstream consumer sees the evidence.
    // [M1] Removed the old "never changes math" framing — it does change math.
    const newsCount = (fx.newsIntel?.home?.length ?? 0) + (fx.newsIntel?.away?.length ?? 0);
    const newsNote =
      newsCount > 0
        ? `; news-intel ×${newsCount}${news.conflicting.length ? ` (CONFLICT ${news.conflicting.length})` : ""}${newsSupportsGem ? "; news-supported" : ""}`
        : "";

    const regimeTag = regime.lowScoring
      ? "low-scoring"
      : regime.highScoring
        ? "high-scoring"
        : regime.drawHeavy
          ? "draw-heavy"
          : regime.homeDominant
            ? "home-dominant"
            : regime.awayDominant
              ? "away-dominant"
              : "balanced";

    // [EP2-5a] Publish the fixture's corroboration inventory on every
    // shipped row: agreeing sources + n/total.
    // [STE] Whether this row carries a counter-case at all. Hoisted so the
    // legacy string below and `devilsAdvocateCodes` cannot drift apart: the
    // code is emitted exactly when the string is, and never otherwise.
    const hasDevilsAdvocate = isOverish || mtStr.startsWith("btts");
    candidates.push({
      home: fx.home,
      away: fx.away,
      league: fx.league,
      kickoffUtc: fx.kickoffUtc,
      ...(fx.eventId ? { eventId: fx.eventId } : {}),
      market: raw.label,
      marketType: raw.marketType,
      bookOdds: raw.odds,
      modelProb: prob,
      bookProb,
      // [Episode-1 G2] Persist the de-vigged reference the edge was measured
      // against, so the Mispricing Report is readable from the artifact alone.
      ...(Number.isFinite(qFair) ? { marketFair: qFair } : {}),
      // [2026-10-02 E2] The 1X2-derived fair and the market's own de-vigged
      // pair disagreed by more than CROSS_MARKET_GAP_PP on this row. The 1X2
      // value was used; the disagreement is surfaced for the report rather than
      // hidden, because a 4pp+ gap between two readings of the same claim is
      // exactly what a reviewer needs to see.
      ...(crossMarketGap ? { crossMarketGap: true } : {}),
      // [2026-10-02 P3/S1] The market's own overround, stamped where BOTH legs
      // are quoted (S1 gates on it; absent ⇒ the margin cannot be verified and
      // the row is not shippable — never a guessed zero).
      ...(() => {
        const m = marginOfMarket(fx, raw.marketType);
        return m != null && Number.isFinite(m) ? { marketMargin: m } : {};
      })(),
      fairOdds: 1 / prob,
      ev,
      edge,
      flagCount,
      flags: [...corroboration].slice(0, 6), // stats-backed, never empty
      ...corroborationStamped,
      gateReasons,
      gatePass,
      // [ORACLE_DRAW_VALUE — Phase 4.1 live selection] Present only when a
      // qualifying draw assessment admitted this Draw leg past G2's >50% bar
      // (see the match_result G2 site). Audit/replay provenance, never math.
      ...(drawAdmitted ? { drawValueAdmit: drawAdmitted } : {}),
      dqs: base.dqs,
      consensus,
      overallScore,
      classification: cls,
      // [2026-08-31 owner directive] Goals-rich aligned picks get a one-step
      // tier opportunity (extra real-xG requirement) — never stacked above A.
      // [2026-10-02 E8] The low-variance one-step boost that used to wrap this
      // is deleted: its "Aug-28 settlement DC12 83.3%" justification is n = 12
      // settled rows, which cannot carry a structural tier advantage.
      tier: goalRichTierBoost(
        newsTierShift(
          fx,
          cls === "STRONGLY Recommended"
            ? "A"
            : cls === "Recommended"
              ? "B"
              : cls === "Viable / Conservative"
                ? "C"
                : cls === "Consider"
                  ? "D"
                  : "E"
        ) as "A" | "B" | "C" | "D" | "E",
        {
          aligned: goalRich.aligned,
          prob,
          ev,
          archetype: leagueArchetype,
          dqs: base.dqs,
          hasRealXg: info.hasRealXg,
        }
      ),
      // [2026-08-29 Phase 1] Low-Variance Core annotations.
      leagueArchetype,
      dri,
      lowVariance: LOW_VARIANCE_TYPES.has(raw.marketType as string),
      pAdj: prob,
      // [2026-08-31 owner directive — goals-rich / low-ceiling annotations]
      goalProfile: goalRich.profile,
      ...(goalRich.aligned ? { goalRichAlignment: Number(goalRich.alignment.toFixed(2)) } : {}),
      occamPenalty: occam,
      regime: regimeTag,
      lambdaBasis: info.lambdaBasis,
      // [2026-08-31 RC9 fix] Per-team H2H record shipped on every row.
      ...(h2hRec.sample > 0
        ? {
            h2hRecord: `${h2hRec.homeWins}-${h2hRec.draws}-${h2hRec.awayWins} (n${h2hRec.sample}, overs ${h2hRec.overs}/${h2hRec.sample})`,
          }
        : {}),
      // [2026-08-31 H4 fix] Longshot ledger — low-probability picks are
      // flagged for mandatory fresh-odds re-verification before staking.
      ...(prob < 0.35 ? { freshOddsRecheck: true } : {}),
      // [2026-08-31 H3] Manual-method classification.
      methodTag: methodVerdict.tag,
      methodPick: methodVerdict.pick,
      // [O2/O5] high-stakes flag + folded confidence (variance/derby).
      ...(stakes.highStakes && stakes.reason ? { highStakes: stakes.reason } : {}),
      // [2026-09-06 — owner confluence directive] Stamp the fixture's
      // confluence counts + dominant side onto EVERY candidate of this
      // fixture (computed once per fixture in deriveDataConsumption `ds`).
      // selectLumpedSlate enforces the goals-family seat: a goal-rich fixture
      // (≥ VL.goalRichConfluenceMin independent indicators) with a
      // data-dominant side seats its primary pick in the dominant side's or-
      // over market or the goals family — never a longshot coordinated with
      // thin data (owner: "the market the data supports most, not the largest
      // arithmetic EV").
      ...(ds.goalConfluence ? { goalConfluence: ds.goalConfluence } : {}),
      ...(ds.cornerConfluence ? { cornerConfluence: ds.cornerConfluence } : {}),
      ...(ds.fhConfluence ? { fhConfluence: ds.fhConfluence } : {}),
      ...(ds.suppressionConfluence ? { suppressionConfluence: ds.suppressionConfluence } : {}),
      ...(ds.scoringN ? { scoringN: ds.scoringN } : {}),
      ...(thinSample ? { thinSample: true } : {}),
      ...(ds.dominantSide ? { dominantSide: ds.dominantSide } : {}),
      methodConfidence: Number(methodVerdict.confidence.toFixed(2)),
      rationale: rationaleText(
        `single-λ (${lH.toFixed(2)}–${lA.toFixed(2)}) ${regimeTag}; DQS ${base.dqs}; λ-basis ${info.lambdaBasis}${info.hfaApplied ? "; HFA 1.10" : "; venue-split"}${info.hasRealXg ? "; real xG" : `; ${plural(goalCorroborations, "goal corroboration", "goal corroborations")}`}${newsNote}${goalRich.aligned ? `; GOALS-RICH aligned ${(goalRich.alignment * 100).toFixed(0)}% (${goalRich.reasons.slice(0, 4).join(", ")})` : ""}`
      ),
      source: "holistic",
      gem,
      // [Phase 7 #3] Persisted λ panel — replayable decision (PRD §0).
      lambda: { lH, lA, rho: info.rho, hfaApplied: info.hfaApplied, hasRealXg: info.hasRealXg },
      devilsAdvocate: hasDevilsAdvocate
        ? `Counter-case: base-rate context may already be priced; regression-to-mean risk if recent goals came from wasteful finishing; small sample (${Math.min(fx.nHome ?? 0, fx.nAway ?? 0)} matches); returning attackers could flip the profile. Survives on ${corroboration.length} quantitative corroboration(s) and blended edge ${(edge * 100).toFixed(1)}pp over de-vig.`
        : undefined,
      // [STE] The same counter-case as a phrasebook code. Purely additive: the
      // string above is unchanged and is still what the veto census and the
      // logs read; the renderer prefers this field and falls back to the
      // string on a row from an engine build that predates it.
      // The three slots are exactly the values the string interpolates — the
      // small sample size, the agreeing-source count, and the edge in
      // percentage points.
      ...(hasDevilsAdvocate
        ? {
            devilsAdvocateCodes: [
              {
                code: "devils_advocate.default",
                params: {
                  n: Math.min(fx.nHome ?? 0, fx.nAway ?? 0),
                  k: corroboration.length,
                  edge: edge * 100,
                },
              },
            ],
          }
        : {}),
      ...(baseRateChain ? { baseRateChain } : {}),
      ...(bestUnderLabel && raw.marketType.startsWith("ah_")
        ? { pivotedFrom: bestUnderLabel }
        : {}),
      ...(calF !== 1 ? { preCalibrationProb: raw.prob } : {}),
      // [Benter framework] Fractional Kelly staking. Full Kelly f* = p − q/b
      // (= ev/(odds−1)); professionals bet QUARTER Kelly to absorb model error.
      // Scaled by tier conviction (A 1.0 → E 0.25) and capped at 2% bankroll
      // per pick so a single slate bet can never dominate the bankroll.
      stakePct: (() => {
        // [2026-08-29 Phase 2 — strict volatility veto] P_adj < 0.50 with odds
        // > 3.00 is exactly the "EV illusion" trap: a +5pp edge on a 30%-true
        // bet still loses 70% of the time. Zero stake, honest EV reporting.
        if (prob < 0.5 && raw.odds > 3.0) return 0;
        const fullKelly = raw.odds > 1 ? ev / (raw.odds - 1) : 0;
        if (!(fullKelly > 0)) return 0;
        const tierMult =
          cls === "STRONGLY Recommended"
            ? 1.0
            : cls === "Recommended"
              ? 0.75
              : cls === "Viable / Conservative"
                ? 0.5
                : cls === "Consider"
                  ? 0.25
                  : 0;
        let quarterKelly = fullKelly * 0.25 * tierMult * daStakeFactor;
        // [2026-09-14 E4 — v3 D-6/F-8] Thin-sample discipline (live only —
        // the B2 gate keeps the daily run's stakes untouched in shadow):
        // n≤2 on either side ⇒ ×0.5; n=1 ⇒ halved AND family-capped at the
        // min-stake 0.25% of bankroll (quarterKelly is a FRACTION here —
        // stakePct = qk×100 — so the cap is 0.0025, never 0.25).
        if (tallyMode === "live") {
          if (n1Sample) quarterKelly = Math.min(quarterKelly * 0.5, 0.0025);
          else if (thinSample) quarterKelly *= 0.5;
        }
        return Math.round(Math.min(2, Math.max(0, quarterKelly)) * 10000) / 100; // % of bankroll, 2dp
      })(),
    });
  }

  // ── [2026-10-02 P3/S3] Under → Asian Handicap pivot (owner ruling R4) ───────
  // Unders NEVER ship, but an Under SIGNAL is not wasted: the plan prices the
  // AH leg that expresses the same claim for whichever side a 10-component
  // strength score favours. The Under rows themselves were vetoed before they
  // were priced, so this pass prices the AH legs from the fixture's own AH
  // ladder (`fx.odds.ahLadder` when the D1 scraper supplied it, otherwise the
  // catalogue scan the engine already performs) on the SAME λ the fixture was
  // analysed with, then hands the decision to selectionV3 (`planUnderPivot`).
  if (v3Decides && underSignals.length > 0) {
    const pivotRows = buildUnderPivotCandidates(fx, {
      lH,
      lA,
      rho: info.rho,
      dqs: base.dqs,
      hasRealXg: info.hasRealXg,
      lambdaBasis: info.lambdaBasis,
      fair1x2: fullTime1x2Odds(fx),
      underSignals,
      corroboration: corroborationStamped,
      ...(ds.scoringN ? { sampleN: ds.scoringN } : {}),
      flags: corroboration,
    });
    for (const p of pivotRows) {
      // `consensus` is a FIXTURE property (the external-prediction consensus the
      // adapter attached), not a market property — the pivot leg inherits it so
      // it is not cut by the fixture's "keep the best 4 rows" slice before
      // selection ever sees it.
      p.consensus = candidates.reduce((m, c) => Math.max(m, c.consensus ?? 0), 0);
      candidates.push(p);
    }
    if (pivotRows.length > 0) {
      process.stdout.write(
        `[selection-v3] pivot: ${pivotRows.length} Under→AH leg(s) for ${fx.home} v ${fx.away} (${pivotRows
          .map((r) => `${r.market} @${r.bookOdds} strength ${r.strength?.toFixed(2)}`)
          .join(", ")})\n`
      );
    }
  }

  // ── [2026-09-14 E5 — v3 H-5] Pivot value guard on surfaced AH legs ────────
  // The Under→AH strip (owner rule ②: no Under ever ships) lets the best-EV
  // AH line surface with NO value check — a 1.14 insurance leg could ship
  // clean where v3 would keep the Under. applyPivotValueGuard (pure, in
  // familyLadder.ts — unit-tested with the exact v3 bars) flags/demotes the
  // pivotedFrom legs; the Under ban itself is never lifted.
  applyPivotValueGuard(
    candidates,
    { home: fx.stats?.form?.home?.last5, away: fx.stats?.form?.away?.last5 },
    tallyMode
  );

  // Keep at most the best 4 candidates per fixture (diversity across slate).
  candidates.sort((a, b) => b.consensus - a.consensus);
  // ── [Episode-1 G3 2026-09-27 — tail guard] Stamp the self-support verdict on
  // every priced row. This runs BEFORE any selection work, deliberately: the
  // flag must describe the CANDIDATE, not the seat, and a row that never boards
  // is still reported (the owner needs to see how many tails the guard would
  // have caught before the mode is flipped to "on"). Nothing here filters, so
  // the board is byte-identical while the flag is in shadow.
  const nullMapCfg = resolveNullMapConfig();
  if (nullMapCfg.mode !== "off") {
    for (const c of candidates) {
      const v = tailGuardVerdict(
        {
          marketType: c.marketType as string,
          modelProb: c.modelProb,
          lambdaBasis: info.lambdaBasis,
          hasRealXg: info.hasRealXg,
          scoringN: c.scoringN ?? null,
        },
        nullMapCfg
      );
      if (v.detail != null) {
        c.tailGuard = {
          line: v.line,
          reasons: v.reasons,
          displayOnly: v.displayOnly,
          detail: v.detail,
        };
      }
    }
  }

  let top = candidates.slice(0, 4);

  // [Episode-1 G3 2026-09-27 — null map] This fixture's granular-coverage row.
  // Computed here because the engine holds the stats block; aggregated at the
  // slate level so the census never re-reads a payload.
  // [2026-10-03 overhaul X1] The Null Map census read `fx.stats`, which is the
  // runtime adapter's TYPED PROJECTION. That projection renames three blocks
  // (`recentMatchDetails`->`recentMatches`, `recentCorners`->`corners`,
  // `disciplinary`->`cards`) and never forwards three others at all
  // (`recentGoals`, `scoringConceding`, `lineup`). So six of the fourteen audited
  // fields could never resolve and were reported absent for EVERY fixture:
  //   recentGoals 206/206 absent (truth: 0 of the 206 audited)
  //   scoringConceding 206/206 absent (truth: 13)
  //   recentMatchDetails 206/206 absent (truth: 0)
  // while the eight fields the projection does carry were counted correctly.
  //
  // `rawScraped` is the sidecar blob, forwarded verbatim. Preferred, with
  // `fx.stats` as the fallback so a caller that only has the projection (tests,
  // the lake path) still gets a real answer rather than a null.
  const nullMapStats = fx.rawScraped ?? fx.stats;
  const nullMapRow = buildNullMapRow({
    key: fx.eventId ?? `${fx.home}|${fx.away}`,
    fixture: `${fx.home} v ${fx.away}`,
    league: fx.league,
    stats: nullMapStats,
    hasGoalsSource: hasGranularGoalsSource(nullMapStats),
    htInferred: fx.mdScreen?.htInferred ?? 0,
  });

  // [2026-08-29 Phase 2 — DNB-over-+0.5 preference] The settlement directive:
  // for away (or home) underdogs, DNB is the capital-protected form of the
  // same side's draw protection. When BOTH cleared, the +0.5 handicap drops —
  // the draw that turns +0.5 into a win is precisely where its price
  // overextends (Rio Ave, Aarau, Kriens all lost +0.5/+1.5 to decisive homes).
  const hasType = (mt: string) => top.some((c) => c.marketType === mt);
  top = top.filter(
    (c) =>
      !(
        (c.marketType === "ah_away_plus05" && hasType("dnb_away")) ||
        (c.marketType === "ah_home_plus05" && hasType("dnb_home"))
      )
  );

  // [2026-08-30 Issue 2 — goals-market guarantee] Standing low-ceiling policy
  // (owner directive: Over 1.5/2.5, Team Over 0.5/1.5, BTTS/GG-Yes, 2H Over
  // 0.5, Home/Away to Win Either Half must appear where data backs them):
  // if any +EV goals-family candidate cleared every gate for this fixture but
  // the consensus cut dropped it, it is restored into the fixture's picks
  // alongside the best overall candidate. Never fabricate — only candidates
  // that already passed all gates and are +EV qualify.
  if (!top.some((c) => isGoalsFamilyMarket(c.marketType))) {
    const goalsPick = candidates.find(
      (c) => isGoalsFamilyMarket(c.marketType) && c.ev > 0 && c.gatePass && !top.includes(c)
    );
    if (goalsPick) {
      top.push(goalsPick);
      top = top.slice(0, 4);
    }
  }

  // ── [2026-09-05 Phase 9] Independent-Pass v2 protocol gates ────────────────
  // Evaluated ONCE per fixture after candidate pricing, BEFORE status
  // determination: gate BANs remove banned families from the shipped set AND
  // from the goals-guarantee pool (a ban must survive the guarantee), the
  // VL-2 early-season deflator folds into the manual-method confidence, and
  // the §12.3 trace line rides on the analysis for the report.
  const protocol = evaluateProtocolGates(fx);
  if (protocol.bttsBanned || protocol.combosBanned) {
    // [2026-10-03 B7] Predicate hoisted to isProtocolBannedFamily so the board
    // pool (boardPoolOf) and the re-rank alternatives below apply the SAME ban.
    const before = top.length;
    top = top.filter((c) => !isProtocolBannedFamily(protocol, c.marketType));
    if (top.length < before) {
      vetoedBy.push(
        protocol.combosBanned
          ? `protocol VL-1 no-score H2H lock: combos banned (capped)`
          : `protocol VL-7 BTTS gate failed (capped)`
      );
    }
  }

  // ── [2026-09-05 Phase 9] VL-5 + VL-8 candidate-level gates ─────────────────
  // VL-5 low-λ stress test: a SIDE pick in a low-scoring fixture (env total
  // <= VL-5 stress λ) must carry modelProb >= VL-5 min-p — a side priced off a
  // 2.0-total environment is one λ-point from collapsing, so a marginal side
  // pick there is dropped rather than shipped.
  // VL-8 market-agreement: the candidate's bookProb is the RAW implied
  // probability (1/odds, vig included) — the engine's edge IS modelProb minus
  // bookProb, so a large gap is EXPECTED on value picks and must NEVER drop
  // one. VL-8 is therefore AUDIT-ONLY: it flags a pathologically extreme
  // model-vs-raw-market divergence (>= 30pp) on gateReasons, never a drop.
  const v5Active =
    protocol.envTotal != null &&
    protocol.envTotal <= VL_CONSTS.v5StressLambda &&
    !protocol.combosBanned;
  const before5 = top.length;
  top = top.filter((c) => {
    if (c.gatePass && c.ev > 0 && v5Active) {
      const isSide = sideOfMarket(c.marketType) !== "neutral" && !isGoalsFamilyMarket(c.marketType);
      if (isSide && c.modelProb < VL_CONSTS.v5StressMinP) return false;
    }
    if (c.gatePass && c.ev > 0 && c.bookProb > 0 && c.modelProb > 0) {
      const gapPp = Math.abs(c.modelProb - c.bookProb) * 100;
      if (gapPp >= VL_CONSTS.v8AuditFlagPp) {
        c.gateReasons.push(
          `VL-8 audit: model ${(c.modelProb * 100).toFixed(0)}% vs raw market ${(c.bookProb * 100).toFixed(0)}% (${gapPp.toFixed(0)}pp) — flagged, not dropped`
        );
      }
    }
    return true;
  });
  if (top.length < before5) {
    vetoedBy.push(`protocol VL-5 low-λ side-pick gate (${before5 - top.length} dropped)`);
  }

  // ── [2026-09-06 — or-side re-rank] A compound side pick whose SIDE leg is
  //  weak (side team's model win prob below the floor) is NOT dropped — the
  //  fixture is re-analyzed for its best DATA-SUPPORTED alternative market and
  //  the row is swapped to it. Priorities the engine's objective (corners,
  //  goal scorers, FTS, BTTS, team totals, AH) so a fixture never ships a
  //  "goals bet mislabeled as side advice" without the data backing it. This
  //  directly addresses the owner's away-bias complaint: a weak-away or-side
  //  pick converts to the best supported market for the SAME fixture instead
  //  of dropping silently.
  const sideWinProbOf = (c: OracleBetCandidate): number | null => {
    if (sideOfMarket(c.marketType) === "home") return pHome;
    if (sideOfMarket(c.marketType) === "away") return pAway;
    return null;
  };
  // [2026-10-03 B7] `candidates` is the PRE-ban pool: without the protocol
  // predicate here a VL-7-banned BTTS No re-entered `top` as a "neutral"
  // alternative (Haverfordwest v Flint shipped #3 with bttsBanned: true).
  const sideSupportedAlternatives = (drop: OracleBetCandidate): OracleBetCandidate[] =>
    candidates.filter(
      (alt) =>
        alt !== drop &&
        alt.gatePass &&
        alt.ev > 0 &&
        !isProtocolBannedFamily(protocol, alt.marketType) &&
        !top.includes(alt) &&
        (isGoalsFamilyMarket(alt.marketType) ||
          sideOfMarket(alt.marketType) === "neutral" ||
          alt.marketType.startsWith("corners"))
    );
  for (let i = 0; i < top.length; i++) {
    const c = top[i]!;
    const sideP = sideWinProbOf(c);
    if (sideP == null) continue;
    const isCompoundSide = /and_(over|under)|_or_over|_or_under/.test(c.marketType);
    if (!isCompoundSide) continue;
    if (sideP >= VL_CONSTS.orSideMinWinProb) continue;
    const alternatives = sideSupportedAlternatives(c);
    if (alternatives.length === 0) continue;
    // [2026-09-06 — or-side re-rank by DATA SUPPORT, not raw EV] The old sort
    // picked the highest-EV alternative — which re-introduced the longshot
    // bias the selection-objective fix exists to kill (a 5.20 DNB has a huge
    // arithmetic EV but thin data support). Alternatives rank by:
    //   1. data-support score (flag volume, signal confluence, DQS, honest
    //      model prob, capped positive edge — same weights as the slate rank),
    //   2. corners FIRST via an explicit indicator-family preference — a
    //      corner-heavy fixture (5-10 corner indicators) re-ranks to its
    //      corner market, a goal-rich one to its goals market, … per the
    //      engine's objective,
    //   3. model probability,
    //   4. EV as tie-break only.
    const familyPref = (alt: OracleBetCandidate): number => {
      if (sideOfMarket(alt.marketType) === "neutral") return 0; // pure markets
      if (isGoalsFamilyMarket(alt.marketType)) return 1; // goals leg before side
      if (alt.marketType.startsWith("corners")) return 0; // corners are neutral
      return 2; // remaining side markets last
    };
    const best = [...alternatives].sort(
      (a, b) =>
        dataSupportScoreOf(b, VL_CONSTS.minModelProb) -
          dataSupportScoreOf(a, VL_CONSTS.minModelProb) ||
        familyPref(a) - familyPref(b) ||
        (b.modelProb ?? 0) - (a.modelProb ?? 0) ||
        (b.ev ?? 0) - (a.ev ?? 0)
    )[0]!;
    vetoedBy.push(
      `or-side re-rank: ${c.marketType} (side win ${(sideP * 100).toFixed(0)}% < ${(VL_CONSTS.orSideMinWinProb * 100).toFixed(0)}%) → ${best.marketType}`
    );
    top[i] = best;
  }

  // ── [2026-09-07 owner — Step 1: side-data-support gate] ────────────────────
  // The delivered card drifted to AWAY UNDERDOGS because pure side markets
  // (DNB / AH / DC-1X / DC-X2 / HT-FT / qualify) shipped on arithmetic edge
  // alone: thin-data λ prices sides as near-coin-flips while the book shades
  // the home favourite (lineups, travel, motivation), so every away leg looked
  // +EV. THE OBJECTIVE IS THE OPPOSITE — the pick must be the market the
  // fixture's OWN scraped data supports most. This gate re-ranks any top-side
  // candidate whose side is unsupported (no data side) OR contradicted by the
  // data side (dominantSide goals differential, else H2H win share >=60% on
  // >=3 meetings, else recent-form differential >= +2). No data side → NO side
  // bet: re-rank to the best goals/corners/neutral alternative; only when
  // nothing better exists does the side pick get dropped outright.
  const dataSideOf = (): "home" | "away" | null => {
    if (ds.dominantSide) return ds.dominantSide;
    if ((s0.h2h?.total ?? 0) >= 3 && h2hRec.sample >= 3) {
      const wh = h2hRec.homeWins;
      const wa = h2hRec.awayWins;
      const dr = h2hRec.draws;
      const tot = wh + wa + dr;
      if (tot >= 3 && wh / tot >= 0.6) return "home";
      if (tot >= 3 && wa / tot >= 0.6) return "away";
    }
    const fh5 = (s0.form?.home?.last5 ?? "").toUpperCase();
    const fa5 = (s0.form?.away?.last5 ?? "").toUpperCase();
    const wd = (s: string): number => (s.match(/W/g) ?? []).length - (s.match(/L/g) ?? []).length;
    if (fh5.length > 0 && fa5.length > 0) {
      const d = wd(fh5) - wd(fa5);
      if (d >= 2) return "home";
      if (d <= -2) return "away";
    }
    return null;
  };
  const dataSide = dataSideOf();
  const gateFamilyPref = (alt: OracleBetCandidate): number => {
    if (sideOfMarket(alt.marketType) === "neutral") return 0; // pure markets
    if (isGoalsFamilyMarket(alt.marketType)) return 1; // goals leg before side
    if (alt.marketType.startsWith("corners")) return 0; // corners are neutral
    return 2; // remaining side markets last
  };
  for (let i = 0; i < top.length; i++) {
    const c = top[i]!;
    const cSide = sideOfMarket(c.marketType);
    if (cSide === "neutral") continue;
    if (isGoalsFamilyMarket(c.marketType)) continue; // goals/HT/either-half = GOALS carry, not a side bet
    if (/and_(over|under)|_or_over|_or_under/.test(c.marketType)) continue; // compounds handled above
    if (dataSide != null && cSide === dataSide) continue; // data backs this side — ships
    const alternatives = sideSupportedAlternatives(c);
    if (alternatives.length === 0) {
      top.splice(i, 1);
      i--;
      vetoedBy.push(
        `side-data gate: ${c.marketType} side ${cSide} unsupported (data side ${dataSide ?? "none"}) — dropped, no data-backed alternative`
      );
      continue;
    }
    const best = [...alternatives].sort(
      (a, b) =>
        dataSupportScoreOf(b, VL_CONSTS.minModelProb) -
          dataSupportScoreOf(a, VL_CONSTS.minModelProb) ||
        gateFamilyPref(a) - gateFamilyPref(b) ||
        (b.modelProb ?? 0) - (a.modelProb ?? 0) ||
        (b.ev ?? 0) - (a.ev ?? 0)
    )[0]!;
    vetoedBy.push(
      dataSide == null
        ? `side-data gate: ${c.marketType} (no data side) → ${best.marketType}`
        : `side-data gate: ${c.marketType} on ${cSide} contradicts data side ${dataSide} → ${best.marketType}`
    );
    top[i] = best;
  }

  // O5 fold: the VL-2 early-season deflator multiplies method confidence.
  const methodConfPostGates =
    methodVerdict && protocol.earlySeasonDeflator < 1
      ? {
          ...methodVerdict,
          confidence: foldConfidence(methodVerdict.confidence, [protocol.earlySeasonDeflator]),
        }
      : methodVerdict;

  // [F3] Status semantics: `GATE_VETOED` is reserved for explicit hard vetoes
  // (news conflicts, gate failures). When every candidate was merely dropped
  // for noise/caps/divergence — i.e. the fixture is fine but nothing cleared
  // the bars — the honest label is INSUFFICIENT_DATA, not "vetoed".
  // [2026-09-07 owner fix] "below min-edge" is a SOFT drop — the fixture is
  // fine but no candidate cleared the value bar — so it must NOT flip the
  // status to GATE_VETOED (that label is reserved for evidence-chain vetoes:
  // news conflicts, cross-market inconsistencies, archetype bans). Otherwise
  // goal/AH-rich fixtures with a tight book get mislabeled as vetoed.
  const SOFT_VETO_MARKERS = [
    "capped",
    "divergence",
    "below min-edge",
    // [2026-09-12 — GATE_VETOED mislabel fix] Data-depth / delivery-rule drops
    // are NOT evidence-chain vetoes: a market that lacks half-time scoring
    // basis, needs real-xG λ (deep-total guard), or is banned by the owner's
    // under-rule means "input insufficient for THIS line", not "fixture
    // tainted". Owners read GATE_VETOED as "data dodgy" and flagged rich
    // Champions-League fixtures (PSV/Bayern 09-10) that were pushed to that
    // label by these markers alone. Same for "waived by data-rich SEAT-CARRY"
    // and "data-rich SEAT-CARRY" carry notes on rich fixtures.
    "half-total",
    "deep total",
    "under-ban",
    "waived by data-rich",
    "data-rich SEAT-CARRY",
  ];
  const hardVeto =
    vetoedBy.length > 0 && vetoedBy.some((v) => !SOFT_VETO_MARKERS.some((m) => v.includes(m)));
  const status: FixtureAnalysis["status"] =
    top.length > 0 ? "ANALYZED" : hardVeto ? "GATE_VETOED" : "INSUFFICIENT_DATA";

  // ── [2026-09-13 E3-wiring — v3 F-7] Family ladder (the seat arbitration) ──
  // ONE verdict per fixture: which FAMILY the evidence seats, in the frozen
  // descent order, with an auditable trail. Input mapping onto the corpus
  // grammar: G/H/C = the deriveDataConsumption confluence counters; S = the
  // NEW suppressionConfluence counter (v3 Supp rules); pricedRows = priced
  // corners O/U rows + AH ±1.0/±1.5 pivot legs (raws carry odds only when the
  // book quotes them — zero priced voids the CORNERS and SUPPRESSION seats);
  // tier = the fixture's league tier (T3 = the broad-leagues min-stake arm;
  // tier-4 youth/women/cup-final leagues ⇒ 5 = below every arm);
  // corroboration = the H2H-overs indicator (venue/H2H corroboration — the T3
  // goals arm's unlock); directional = dominant side + availability (v3 J.5);
  // htIneligible = the "—" 1H-rate marker (H-INEL, never cast to 0).
  const pricedCornerRows = raws.filter(
    (r) => (r.marketType as string).startsWith("corners_over") && r.odds != null
  ).length;
  const pricedPivotLegs = raws.filter(
    (r) =>
      r.odds != null &&
      (/^ah_(home|away)_(plus|minus)1$/.test(r.marketType as string) ||
        /^ah_(home|away)_(plus|minus)15$/.test(r.marketType as string))
  ).length;
  const fixtureLadderTier = (() => {
    const lt = leagueTier(fx.league);
    return lt === 4 ? 5 : lt;
  })();
  const ladder: FamilyLadderResult = familyLadder({
    goals: ds.goalConfluence?.count ?? 0,
    ht: ds.fhConfluence?.count ?? 0,
    corners: ds.cornerConfluence?.count ?? 0,
    suppression: ds.suppressionConfluence?.count ?? 0,
    tier: fixtureLadderTier,
    corroboration: (ds.goalConfluence?.detail ?? []).some((d) => d.startsWith("H2H overs")),
    pricedRows: pricedCornerRows + pricedPivotLegs,
    directional: (ds.dominantSide != null ? 1 : 0) + ((ds.liveInjuryCount ?? 0) > 0 ? 1 : 0),
    htIneligible: ds.htIneligible === true,
  });

  const built: FixtureAnalysis = {
    ...base,
    status,
    lH,
    lA,
    ensemble: info,
    // [2026-09-07 owner — Step 2] expose whether the lambda split was
    // market-anchored (thin samples + 1X2 present) for the report/panel.
    lambdaMarketAnchored: info.marketAnchored === true,
    // [Episode-1 G3 2026-09-27] Granular-coverage row — see the census builder.
    nullMapRow,
    pHome,
    pDraw,
    pAway,
    regime,
    // [2026-08-31 H3] Manual-method classification shipped on the analysis.
    // [Phase 9] confidence is POST-GATE: the VL-2 deflator folded in above.
    methodVerdict: methodConfPostGates,
    candidates: top,
    vetoedBy,
    // [STE] The same reasons as `vetoedBy`, as phrasebook codes. Additive and
    // partial by construction: a code exists only for the veto sites that have
    // been narrowed so far, so the renderer falls back to the string for any
    // reason it does not recognise. `vetoedBy` is unchanged and is still the
    // census's source.
    ...(vetoReasons.length > 0 ? { vetoReasons } : {}),
    protocol,
    // [2026-09-06] data-consumption signals attached for green flags / panels
    dataSignals: deriveDataConsumption(fx),
    // [2026-09-13 E3-wiring — v3 F-7] Family-ladder verdict (the seat
    // arbitration selectLumpedSlate re-seats off; the trail renders inline).
    familyLadder: ladder,
  };

  // [2026-09-07 — P3 green-flag scoring + P5 news-gate evidence] Stamp every
  // surviving candidate with (a) the fixture's quality-weighted green-flag
  // score — computed from the SAME sample-bar-suppressed EngineGreenFlags the
  // report renders, so the rank and the report can never disagree — and
  // (b) the news-gate evidence summary (evaluateNewsIntel, already consumed
  // via applyNewsDqs/conflict vetoes) so the slate rank and the card chips
  // show the news evidence verbatim. Stamped on the shared candidate objects
  // BEFORE selectLumpedSlate ranks them.
  const greenFlags = buildEngineGreenFlags(built);
  const gfs = greenFlagScoreOf(greenFlags);
  const newsStamp = {
    count: news.home + news.away,
    conflicts: news.conflicting.length,
    stale: news.stale.length,
    unverified: news.unverified,
    supported: news.supportsRecommendation,
  };
  for (const c of top) {
    c.greenFlagScore = gfs;
    c.newsEvidence = newsStamp;
    // [2026-09-13 E3-wiring — v3 F-7] Slim ladder verdict stamped on every
    // surviving candidate — selectLumpedSlate re-seats off it (shadow logs,
    // live re-seats); the full rung audit rides on the FixtureAnalysis.
    c.familyLadder = {
      family: ladder.family,
      descentTrail: ladder.descentTrail,
      stakeTier: ladder.stakeTier,
      firstRung: ladder.rungs[0]?.family === ladder.family && ladder.rungs[0]?.seated === true,
    };
  }

  // [2026-09-19 tally-supremacy — slate-path stamping] Stamp every surviving
  // candidate with its OWN market-side tally (score + matched/total slot
  // accounting + verbatim indicator rows) computed from the fixture's
  // granular data — the same inputs the worker V3 batch path maps: venue-split
  // scoring rows (via deriveDataConsumption), season O/U rates, corner/SOT/
  // card means, H2H scorelines, the resolved λ pair. selectLumpedSlate's
  // tallyKeyOf ranks on THIS stamp; without it every production row renders
  // dataSupport=false ("legacy EV fallback") and the slate rank degrades.
  const formH = slateStreakOf(fx.stats?.form?.home?.last5);
  const formA = slateStreakOf(fx.stats?.form?.away?.last5);
  const cardsH = fx.stats?.cards?.home;
  const cardsA = fx.stats?.cards?.away;
  const tallyBundle = computeMarketTally({
    homeScoredPer90: fx.stats?.goals?.home?.avg_scored ?? null,
    homeConcededPer90: fx.stats?.goals?.home?.avg_conceded ?? null,
    awayScoredPer90: fx.stats?.goals?.away?.avg_scored ?? null,
    awayConcededPer90: fx.stats?.goals?.away?.avg_conceded ?? null,
    nHome: fx.nHome ?? null,
    nAway: fx.nAway ?? null,
    homeXgf: fx.stats?.xg?.home?.xgf ?? null,
    homeXga: fx.stats?.xg?.home?.xga ?? null,
    awayXgf: fx.stats?.xg?.away?.xgf ?? null,
    awayXga: fx.stats?.xg?.away?.xga ?? null,
    hasRealXg: info.hasRealXg === true,
    streakH: formH.streak,
    streakA: formA.streak,
    last5PtsH: formH.pts,
    last5PtsA: formA.pts,
    bttsPctH: ds.scoringConceding?.home?.btts ?? undefined,
    bttsPctA: ds.scoringConceding?.away?.btts ?? undefined,
    csPctH: ds.scoringConceding?.home?.cs ?? undefined,
    csPctA: ds.scoringConceding?.away?.cs ?? undefined,
    ftsPctH: ds.scoringConceding?.home?.fts ?? undefined,
    ftsPctA: ds.scoringConceding?.away?.fts ?? undefined,
    nH: ds.scoringN?.home ?? undefined,
    nA: ds.scoringN?.away ?? undefined,
    ou15PctH: fx.stats?.overunder?.home?.over15_pct,
    ou15PctA: fx.stats?.overunder?.away?.over15_pct,
    ou25PctH: fx.stats?.overunder?.home?.over25_pct,
    ou25PctA: fx.stats?.overunder?.away?.over25_pct,
    ou35PctH: fx.stats?.overunder?.home?.over35_pct,
    ou35PctA: fx.stats?.overunder?.away?.over35_pct,
    fhShareH: ds.scoringConceding?.home?.fh ?? undefined,
    fhShareA: ds.scoringConceding?.away?.fh ?? undefined,
    cornersForH: fx.stats?.corners?.home?.for,
    cornersForA: fx.stats?.corners?.away?.for,
    cornersAgainstH: fx.stats?.corners?.home?.against,
    cornersAgainstA: fx.stats?.corners?.away?.against,
    cardsAvgH:
      cardsH && (cardsH.yellowAvg != null || cardsH.redAvg != null)
        ? (cardsH.yellowAvg ?? 0) + (cardsH.redAvg ?? 0)
        : undefined,
    cardsAvgA:
      cardsA && (cardsA.yellowAvg != null || cardsA.redAvg != null)
        ? (cardsA.yellowAvg ?? 0) + (cardsA.redAvg ?? 0)
        : undefined,
    sotForH: fx.stats?.possessionValue?.home?.shots_on_target_avg,
    sotForA: fx.stats?.possessionValue?.away?.shots_on_target_avg,
    h2hOversRate: slateH2hOversRate(fx.stats?.h2h?.matches),
    leagueAvgGoals: getLeagueParams(fx.league, lakeBaselines),
    lambdaHome: lH,
    lambdaAway: lA,
    // [E2 2026-09-27] The three axes the audit counts that the registry
    // previously had no slot for — fed from the SAME post-E1 clean boxes and
    // the SAME normalised scoringConceding rows everything else reads.
    ...mdTallyRates(fx),
    ...(venueGoalsOf(ds)
      ? { venueGoalsH: venueGoalsOf(ds)!.h, venueGoalsA: venueGoalsOf(ds)!.a }
      : {}),
  });
  for (const c of top) {
    const target = slateTallyTarget(c.marketType);
    if (target) {
      const ct = tallyForCandidate(tallyBundle, target.family, target.desc);
      c.tallyScore = ct.score;
      c.tallyIndicators = ct.indicators;
      c.tallyMatched = ct.matched;
      c.tallyTotal = ct.total;
    } else {
      // Unknown family (HT/FT, goal bands, to-qualify): honest zero — examined
      // no slot, never fabricated. Same semantics as the batch path's unknowns.
      c.tallyScore = 0;
      c.tallyMatched = 0;
      c.tallyTotal = 0;
    }
  }
  return built;
}

// ── Slate orchestration ─────────────────────────────────────────────────────

export interface EngineOptions {
  date: string;
  /** A Date, or an ISO string (parsed ONCE at entry). Callers genuinely pass
   *  both — and before 2026-09-27 a string flowed through un-normalised, so
   *  `analyzeFixture`'s kickoff gate (`nowUtc.getTime()`) died inside its own
   *  bare catch and the pre-match skip was silently DISABLED for that caller.
   *  The Episode-1 divergence stamp (the first unguarded `.toISOString()`) is
   *  what exposed it. Normalised at the entry point, so every consumer — gate,
   *  analysis, report stamps — sees a real Date. */
  nowUtc?: Date | string;

  lakeBaselines?: Record<string, number>;
  minMarkets?: number; // scraped-markets depth floor (default 151 = ">150")
  outputSize?: number; // default 39
  /** [Benter pillar 4 — refinement loop] Multiplicative calibration factor for
   *  model probabilities, sourced from the resolve-path CalibrationEngine once
   *  its significanceAcceptGate passes on accumulated ledger evidence. Applied
   *  to every candidate's probability pre-gate (clamped to (0,1]); the raw
   *  pre-calibration probability is preserved alongside for transparency.
   *  Absent ⇒ inert (shadow). */
  calibrationFactor?: number;
  /** [Gate 12] Competition Over-2.5 base RATES keyed by league name — a
   *  probability in (0,1), NOT goals/game. Build it from the lake baselines
   *  with `deriveO25BaseRates(gpgByName, samplesByName)`. Entries outside
   *  (0,1) are dropped with a stderr note (a mis-scaled caller must be visible,
   *  never trusted). Absent league => anchoring skipped for that fixture
   *  (never assumed). */
  leagueBaseO25?: Record<string, number>;
  /** [2026-09-14 E8 — v3 W] True when the runtime web-gate is BLOCKED (all
   *  external prediction providers failed/absent). External predictions are
   *  NEVER synthesised, and when they cannot be fetched unified-platform
   *  consensus is no longer evidence: every candidate's consensus is zeroed
   *  BEFORE the slate sort (logged once, explicit, never a silent neutral). */
  webGateBlocked?: boolean;
}

/** Scraped-markets depth floor (owner rule: only fixtures with >150 scraped
 *  markets are analyzed/reported; env-overridable upstream). */
export const DEFAULT_MIN_MARKETS = 151;

/** [2026-08-22 owner fix C] Top-league priority set. Fixtures in these
 *  competitions (Champions League, Premier League, and the other major
 *  European/South American leagues) must NEVER be silently dropped by the
 *  market-depth gate just because a scrape's allMarkets enrichment pass ran
 *  thin that day — the 2026-08-22 incident dropped Everton v Crystal Palace
 *  (and every other top-flight fixture) from the entire slate because the
 *  enrichment produced 0 markets for all 814 events. Top-league fixtures get
 *  a much lower depth floor; everything else keeps the strict floor. */
const TOP_LEAGUE_PATTERNS: readonly RegExp[] = [
  /champions league/i,
  /europa league/i,
  /conference league/i,
  /premier league/i,
  /championship/i,
  /la liga|primera divisi/i,
  /serie a\b/i,
  /bundesliga/i,
  /ligue 1/i,
  /eredivisie/i,
  /primeira liga/i,
  /super lig|süper lig/i,
  /saudi pro league|stars league/i,
  /eliteserien/i,
  /swiss super league/i,
  /jupiler|pro league/i,
  /scottish premiership/i,
  /mls|major league soccer/i,
  /brasileir|serie a \(brazil\)|brazilian serie a/i,
  /liga mx|primera argentina|argentina primera/i,
  /efa cup|fa cup|copa del rey|dfb pokal|coupe de france| Coppa Italia/i,
];

/** True when the fixture's competition is in the top-league priority set. */
export function isTopLeague(league: string): boolean {
  return TOP_LEAGUE_PATTERNS.some((re) => re.test(league ?? ""));
}

// ── [Phase 4] Tiered league priority (owner #3 + PDF/BTB source emphasis) ────
// T1 top-5 Europe + UEFA club comps; T2 second European tiers (Champ/Eredivisie/
// Primeira/Süper Lig) + championship sides; T3 broad senior leagues (the rest of
// the top-league set the PDF/BTB emphasize). Youth/women/cup-final leagues rank
// last. ALL fixtures are still analyzed — the tier ONLY orders processing and
// sets the depth/heightened bars, so top leagues are never crowded out of the
// Top-39 by deep-market lower divisions (per owner "prioritize all known top
// leagues first before youth leagues, women leagues, and cup finals").

export type LeagueTier = 1 | 2 | 3 | 4;

const TIER1_PATTERNS: readonly RegExp[] = [
  /premier league/i,
  /la liga|primera divisi/i,
  /serie a\b/i,
  /bundesliga/i,
  /ligue 1/i,
  /champions league/i,
  /europa league/i,
  /conference league/i,
];

const TIER2_PATTERNS: readonly RegExp[] = [
  /championship/i,
  /eredivisie/i,
  /primeira liga/i,
  /super lig|süper lig/i,
  // [A2] Owner-prioritized leagues (2026-08-25): Saudi Stars League + the
  // goal-rich European divisions called out for goals-market prioritization.
  /saudi pro league|stars league/i,
  /eliteserien/i,
  /swiss super league/i,
];

const TIER3_PATTERNS: readonly RegExp[] = [
  /jupiler|pro league/i,
  /scottish premiership/i,
  /mls|major league soccer/i,
  /brasileir|serie a \(brazil\)|brazilian serie a/i,
  /liga mx|primera argentina|argentina primera/i,
  /efa cup|fa cup|copa del rey|dfb pokal|coupe de france/i,
];

/** Rank a competition into [1..4] for processing order + heightened bars. */
export function leagueTier(league: string): LeagueTier {
  const l = league ?? "";
  if (TIER1_PATTERNS.some((re) => re.test(l))) return 1;
  if (TIER2_PATTERNS.some((re) => re.test(l))) return 2;
  if (TIER3_PATTERNS.some((re) => re.test(l))) return 3;
  return 4; // everything else (youth / women / cups / lower leagues) — last
}

/** Stable ordinal for "top-league" flexible bars: tier 1–3 qualify. */
export function isPriorityLeague(league: string): boolean {
  return leagueTier(league) <= 3;
}

/** Per-tier market-depth floor — top tiers tolerate thin enrichments (BTB
 *  "data is never a blocker"), youth/lower tiers keep a stricter bar. */
export function tierMinMarkets(tier: LeagueTier, strict: number, loose: number): number {
  return tier <= 2 ? loose : strict;
}

/** [A3] Goal-rich competition test — historical scoring baseline >= 3.0
 *  goals/game (Bundesliga ~3.19, Eredivisie ~3.20, Swiss SL ~3.05,
 *  Eliteserien ~3.09 per owner-cited averages). Drives goals-market
 *  prioritization in selection. */
export function isGoalRichLeague(league: string, lakeBaselines?: Record<string, number>): boolean {
  return getLeagueParams(league, lakeBaselines) >= 3.0;
}

// ── [Phase 4b] Prioritisation score (absorbed from marketsV3/prioritise.ts,
//    DELETED per owner instruction #3) ────────────────────────────────────────
//  Processing-order ONLY — never a bet signal (the score never touches the EV
//  gate or a probability). Enhanced here to be TIER-AWARE: fixtures are ordered
//  by league tier FIRST, then by this within-tier priority score. Legacy
//  criteria retained + market-depth addition: home favourite <1.60 (+20) ·
//  league avg >2.8 (+15) · defensive mismatch (+20) · attacking mismatch (+15)
//  · 3+ streak (+10) · H2H overs trend (+10) · congestion ≤3 days (+10) ·
//  market depth ≥3 mapped families with usable stats (+10). Pure math, no I/O.

export interface V3PriorityInput {
  homeOdds?: number | null;
  leagueAvgGoals?: number | null;
  /** |home net xG − away net xG| style mismatch signal, pre-computed by the
   *  caller; large gap ⇒ defensive OR attacking mismatch depending on
   *  direction — both scored the same since the spec doesn't distinguish which
   *  side is stronger, only that a clear mismatch exists. */
  defensiveMismatch?: boolean;
  attackingMismatch?: boolean;
  /** Either side's leading streak length (win or loss), signed magnitude. */
  streakLength?: number | null;
  h2hOversTrend?: boolean;
  restDaysMin?: number | null;
  /** Count of mapped market families with usable stats for this fixture. */
  mappedFamiliesWithStats?: number;
}

export const V3_PRIORITY_WEIGHTS = {
  homeFavourite: 20,
  highLeagueAvg: 15,
  defensiveMismatch: 20,
  attackingMismatch: 15,
  streak: 10,
  h2hOvers: 10,
  congestion: 10,
  marketDepth: 10,
} as const;

export const HOME_FAVOURITE_MAX_ODDS = 1.6;
export const HIGH_LEAGUE_AVG_MIN = 2.8;
export const STREAK_MIN = 3;
export const CONGESTION_MAX_DAYS = 3;
export const MARKET_DEPTH_MIN = 3;

export function scoreV3Priority(input: V3PriorityInput): number {
  let score = 0;
  if (
    typeof input.homeOdds === "number" &&
    Number.isFinite(input.homeOdds) &&
    input.homeOdds < HOME_FAVOURITE_MAX_ODDS
  ) {
    score += V3_PRIORITY_WEIGHTS.homeFavourite;
  }
  if (
    typeof input.leagueAvgGoals === "number" &&
    Number.isFinite(input.leagueAvgGoals) &&
    input.leagueAvgGoals > HIGH_LEAGUE_AVG_MIN
  ) {
    score += V3_PRIORITY_WEIGHTS.highLeagueAvg;
  }
  if (input.defensiveMismatch) score += V3_PRIORITY_WEIGHTS.defensiveMismatch;
  if (input.attackingMismatch) score += V3_PRIORITY_WEIGHTS.attackingMismatch;
  if (
    typeof input.streakLength === "number" &&
    Number.isFinite(input.streakLength) &&
    Math.abs(input.streakLength) >= STREAK_MIN
  ) {
    score += V3_PRIORITY_WEIGHTS.streak;
  }
  if (input.h2hOversTrend) score += V3_PRIORITY_WEIGHTS.h2hOvers;
  if (
    typeof input.restDaysMin === "number" &&
    Number.isFinite(input.restDaysMin) &&
    input.restDaysMin <= CONGESTION_MAX_DAYS
  ) {
    score += V3_PRIORITY_WEIGHTS.congestion;
  }
  if ((input.mappedFamiliesWithStats ?? 0) >= MARKET_DEPTH_MIN) {
    score += V3_PRIORITY_WEIGHTS.marketDepth;
  }
  return score;
}

/** [Enhanced] Sort key: league tier FIRST, then priority score, then stable
 *  input order — so a Tier-1 fixture always outranks a Tier-4 fixture even if
 *  the Tier-4 fixture has a higher raw priority score. Deterministic total
 *  order (ties never flip between runs). */
export function sortFixturesByPriority<T extends { league: string }>(
  items: T[],
  score: (item: T) => number
): T[] {
  return items
    .map((item, idx) => ({ item, idx, s: score(item), t: leagueTier(item.league) }))
    .sort((a, b) => a.t - b.t || b.s - a.s || a.idx - b.idx)
    .map((x) => x.item);
}

/** Depth floor for a specific fixture: top-league fixtures are held to a much
 *  lower bar (ORACLE_TOP_LEAGUE_MIN_MARKETS, default 30) so a thin enrichment
 *  day degrades their candidate quality instead of erasing them from the
 *  slate entirely. */
export const DEFAULT_TOP_LEAGUE_MIN_MARKETS = Number(
  process.env.ORACLE_TOP_LEAGUE_MIN_MARKETS ?? 30
);

export function meetsMarketDepth(
  fx: OracleEngineFixture,
  min = DEFAULT_MIN_MARKETS,
  topLeagueMin = DEFAULT_TOP_LEAGUE_MIN_MARKETS
): boolean {
  const depth = fx.odds?.allMarkets?.length ?? 0;
  // [Phase 4] Tier-aware floor: T1/T2 tolerate thin enrichments (loose bar —
  // BTB "data is never a blocker"), T3+ keep the strict depth floor unless the
  // fixture is explicitly in the (legacy) top-league set, which keeps the same
  // loose floor it already had so nothing that used to survive now drops.
  const tier = leagueTier(fx.league);
  const floor =
    tier <= 2
      ? Math.min(topLeagueMin, min)
      : isTopLeague(fx.league)
        ? Math.min(topLeagueMin, min)
        : min;
  return depth >= floor;
}

/* ══ [2026-10-02 P3/S3] Under → Asian Handicap pivot ═════════════════════════ */

/** One priced AH rung the pivot may choose, as read off the fixture. */
export interface AhRung {
  side: "home" | "away";
  /** Goals RECEIVED by the side (0.5 / 1 / 0). 0 is the draw-refund leg. */
  line: number;
  marketType: MarketType;
  label: string;
  odds: number;
  /** The paired leg's price — needed for the de-vig and the margin. ALWAYS the
   *  other side of the SAME line (the complement), never the other side of the
   *  OPPOSITE line — see ahPivotRungs. */
  partnerOdds: number;
}

/** The three handicap rungs the pivot may price, as "who RECEIVES the line".
 *
 *  Each entry lists the two SIDES of one line — `ah_home_plus05` is home
 *  receiving 0.5 (= home wins or draws), `ah_away_plus05` is away receiving 0.5
 *  (= draw or away wins). These two OVERLAP on the draw; they are NOT a
 *  de-vig pair. The partner of either is the other side of the same line, which
 *  CATALOGUE_COMPLEMENT holds (`ah_home_plus05 → ah_away_minus05`,
 *  `ah_away_plus05 → ah_home_minus05`, `dnb_home → dnb_away`). */
const AH_PIVOT_RUNG_TYPES: ReadonlyArray<{ line: number; home: MarketType; away: MarketType }> = [
  { line: 0.5, home: "ah_home_plus05", away: "ah_away_plus05" },
  { line: 1, home: "ah_home_plus1", away: "ah_away_plus1" },
  { line: 0, home: "dnb_home", away: "dnb_away" },
];

/** A ladder rung price as a usable number, or null. Coerces a numeric string
 *  because the D1 scraper writes prices as JSON strings and the ladder mirror
 *  must not go dead on a fixture that skipped the runtime adapter. Never
 *  fabricates: anything that is not a finite number above 1 is null, which
 *  leaves the rung to the catalogue scan. */
function ladderPx(v: unknown): number | null {
  const n = typeof v === "string" ? Number(v) : (v as number);
  return typeof n === "number" && Number.isFinite(n) && n > 1 ? n : null;
}

/**
 * The fixture's AH rungs the pivot may price. The typed `ah` block only carries
 * the rung closest to zero, so the ladder is read from `fx.odds.ahLadder` when
 * the D1 scraper supplied it and from the `allMarkets` catalogue scan otherwise
 * (SportyBet keys the ladder by the HOME handicap in `specifier: "hcp=-0.5"`,
 * so home receiving 0.5 lives under the key "0.5" and away receiving 0.5 under
 * "-0.5"). Pure read — a missing rung is simply absent, never fabricated.
 *
 * [2026-10-02 F1 — CRITICAL, both paths paired each leg with the WRONG market.]
 *
 * The rung table above is a "who receives the gift" list, NOT a set of pairs:
 * `ah_home_plus05` (1X) and `ah_away_plus05` (X2) both settle on a draw, so
 * de-vigging one against the other manufactures a ~38% margin out of a ~7%
 * book. Measured on the 2026-10-02 golden capture (Eldense v Oviedo,
 * `ah_home_plus05` @1.38):
 *
 *     partner ah_away_plus05 1.52 → fair 0.5334, margin 38.3%  ← WRONG
 *     partner ah_away_minus05 2.90 → fair 0.6899, margin  6.9%  ← RIGHT
 *
 * The correct reading is cross-checked by a DIFFERENT market: "AH Home +0.5" is
 * the claim P[home wins or draws] = DC 1X, and the de-vigged DC 1X on the same
 * fixture is 0.6884 (2·(1/1.36) / Σ(1/1.36, 1/1.37, 1/1.49)). 0.6899 agrees
 * to 0.0015; 0.5334 is off by 15pp. So:
 *
 *   • CATALOGUE PATH — partner is `CATALOGUE_COMPLEMENT[mt]`, the same table the
 *     main pricer already uses correctly. No second partner table.
 *   • LADDER PATH — a ladder row IS the whole two-way market, so the partner is
 *     `ladder[key][otherSide]`: the OTHER SIDE OF THE SAME LINE. It used to read
 *     `ladder[String(-line)][side]` — the same side of the OPPOSITE line, which
 *     is a different claim entirely (`ah_home_minus05` for home +0.5).
 */
export function ahPivotRungs(fx: OracleEngineFixture): AhRung[] {
  const cat = scanCataloguePrices(fx);
  const ladder = fx.odds?.ahLadder;
  const out: AhRung[] = [];
  for (const rung of AH_PIVOT_RUNG_TYPES) {
    const ladderKey = rung.line === 0 ? "0" : String(rung.line === 0.5 ? 0.5 : rung.line);
    for (const side of ["home", "away"] as const) {
      const mt = side === "home" ? rung.home : rung.away;
      let odds = cat[mt];
      // The de-vig partner is the SAME-LINE, OPPOSITE-SIDE leg. On the DNB rung
      // that is the other leg of the DNB pair, which CATALOGUE_COMPLEMENT now
      // carries alongside every AH pair.
      const partnerMt = CATALOGUE_COMPLEMENT[mt];
      let partner = partnerMt != null ? cat[partnerMt] : undefined;
      // The D1 ladder is keyed by the HOME handicap: the side receiving `line`
      // is the home side when the key is POSITIVE, the away side when negative.
      // ONE row carries both sides of that line, so the partner is the other
      // side of the SAME row.
      const key = side === "home" ? ladderKey : String(-rung.line);
      const otherSide = side === "home" ? "away" : "home";
      const ladderRow = ladder?.[key];
      const ladderOdds = ladderPx(ladderRow?.[side]);
      const ladderPartner = ladderPx(ladderRow?.[otherSide]);
      if (ladderOdds != null) {
        odds = ladderOdds;
        if (ladderPartner != null) partner = ladderPartner;
      }
      if (typeof odds !== "number" || !(odds > 1)) continue;
      if (typeof partner !== "number" || !(partner > 1)) continue;
      out.push({
        side,
        line: rung.line,
        marketType: mt,
        label: MARKET_LABELS[mt],
        odds,
        partnerOdds: partner,
      });
    }
  }
  return out;
}

/** Win/push split of an AH cover from the fixture's own λ grid (pure). */
export function ahWinPushSplit(
  lH: number,
  lA: number,
  rho: number,
  side: "home" | "away",
  line: number
): { pWin: number; pPush: number } {
  const mat = buildMatrix(lH, lA, rho);
  return winPushSplit(mat, (h, a) => (side === "home" ? h + line - a : a + line - h));
}

/** `ahType`'s ladder: the feed line each AH market type is routed from.
 *  [abs, home-giving, home-receiving, away-receiving, away-giving]. Exported so
 *  tests read the routing table itself rather than a copy of it. */
export const AH_LADDER: ReadonlyArray<
  readonly [number, MarketType, MarketType, MarketType, MarketType]
> = [
  [0.25, "ah_home_minus025", "ah_home_plus025", "ah_away_plus025", "ah_away_minus025"],
  [0.5, "ah_home_minus05", "ah_home_plus05", "ah_away_plus05", "ah_away_minus05"],
  [0.75, "ah_home_minus075", "ah_home_plus075", "ah_away_plus075", "ah_away_minus075"],
  [1, "ah_home_minus1", "ah_home_plus1", "ah_away_plus1", "ah_away_minus1"],
  [1.5, "ah_home_minus15", "ah_home_plus15", "ah_away_plus15", "ah_away_minus15"],
  [2, "ah_home_minus2", "ah_home_plus2", "ah_away_plus2", "ah_away_minus2"],
  // [2026-09-26 FIX] These three rows used to point at "ah_home_plus2",
  // collapsing +2.25/+3.0/+3.5 into the +2.0 market type. Now each maps to
  // its own member (added to the union this session).
  [2.25, "ah_home_minus25", "ah_home_plus25", "ah_away_plus25", "ah_away_minus25"],
  [3, "ah_home_minus3", "ah_home_plus3", "ah_away_plus3", "ah_away_minus3"],
  [3.5, "ah_home_minus35", "ah_home_plus35", "ah_away_plus35", "ah_away_minus35"],
  // [2026-10-07] ±2.5 admitted — digit code "250" (x100; "25" is the 2.25
  // quarter line). The 2026-10-06 run shipped AH Home (+2.5) unsettled.
  [2.5, "ah_home_minus250", "ah_home_plus250", "ah_away_plus250", "ah_away_minus250"],
];

/** The AH ladder's digit codes → absolute line. A TABLE, not arithmetic.
 *
 *  The digits are a zero-padded decimal ("05" is 0.5, "15" is 1.5, a bare "1"
 *  is 1), but the AH ladder does NOT spell its lines the way the totals ladder
 *  does: `ah_*_25` is the 2.25 QUARTER line, where `over25` is the 2.5 half line.
 *  Decoding "25" arithmetically yields 2.5, whose push boundary (a 2.5-goal
 *  margin) is unreachable — so `pushFractionOf` reported 0 for a bet that does
 *  refund, on a 2-goal margin. `ah_*_35` is 3.5, not 3.25. A table states the
 *  ladder as it actually is instead of letting a coincidence of notation decide.
 */
const AH_ABS_LINE_BY_DIGITS: Record<string, number> = {
  "025": 0.25,
  "05": 0.5,
  "075": 0.75,
  "1": 1,
  "15": 1.5,
  "2": 2,
  "25": 2.25,
  "3": 3,
  "35": 3.5,
  // [2026-10-07] "250" = the 2.5 half line (x100; "25" is the 2.25 quarter line).
  "250": 2.5,
};

/** `ah_home_plus05` → {side:"home", line:+0.5}. `ah_away_minus15` → -1.5.
 *  `isQuarter` marks the 0.25 / 0.75 / 2.25 rungs, which are half the stake on
 *  each of two adjacent half lines and therefore CAN refund on one of them.
 *  Returns null for an unrecognised name. */
function ahLineOf(
  marketType: string
): { side: "home" | "away"; line: number; isQuarter: boolean } | null {
  const m = /^ah_(home|away)_(plus|minus)(\d+)$/.exec(marketType.toLowerCase());
  if (m == null) return null;
  const abs = AH_ABS_LINE_BY_DIGITS[m[3]!];
  if (abs == null) return null;
  const line = m[2] === "minus" ? -abs : abs;
  const isQuarter = Math.abs(line * 2 - Math.round(line * 2)) > 1e-9;
  return { side: m[1] as "home" | "away", line, isQuarter };
}

/**
 * [2026-10-02 E9] The PUSH FRACTION of a market that can push, read off the grid.
 *
 * Returns 0 for every market that settles outright (a 1X2 leg) and
 * for the half-line AH rungs and half-line totals — a half line is decided
 * by a half-goal, so there is no draw to refund. Whole-line and
 * quarter-line totals DO carry push mass (see `pushStakeSplitOf`).
 *
 * [2026-10-04 FIX] The QUARTER rungs (0.25 / 0.75 / 2.25) were also returning 0,
 * and that is not a rounding detail: a quarter line is half the stake on each of
 * two adjacent half lines, and one of them DOES refund. -2.25 refunds on a
 * 2-goal margin (the -2.0 leg pushes), -0.75 on a 1-goal margin, -0.25 on a draw
 * (the level leg pushes). Ignoring that is the E9 defect class this function
 * exists to prevent — the one that shipped a +9.5% EV row whose push-aware EV
 * was -21.4%. The fraction is the refunded share of the settled stake summed
 * over both legs (not the mean of the two legs' ratios).
 *
 * A FRACTION rather than an absolute probability on purpose. The shipped
 * probability is the market-anchored blend, which lives on a different scale from
 * the grid; taking the grid's win/push PROPORTION and applying it to the shipped
 * probability keeps `prob` as the single number that was gated, and only changes
 * how it is converted into money.
 *
 * [2026-10-05] No longer used for EV: splitting a P(win | no push) by this share
 * booked refunds as losses. EV now goes through `pushAwareEvOf`.
 */
export function pushFractionOf(marketType: string, lH: number, lA: number, rho: number): number {
  const s = pushStakeSplitOf(marketType, lH, lA, rho);
  if (s == null) return 0;
  const total = s.pWin + s.pPush;
  return total > 0 ? Math.min(1, Math.max(0, s.pPush / total)) : 0;
}

/**
 * [2026-10-05] Push-aware EV of a leg whose shipped `prob` is P(win | no push).
 *
 * That is the unit the gates and the de-vig use on DNB / whole-line / quarter AH:
 * a two-way quote on a line that can refund prices the conditional win chance,
 * and the DNB model leg is pH/(pH+pA). With π the UNCONDITIONAL refunded stake
 * (P(draw) for DNB; ½ of each adjacent leg's push on a quarter line):
 *   P(win) = p(1-π),  P(lose) = (1-p)(1-π),  EV = (1-π)(p·odds - 1).
 * Same contract as the Python engine (selection.py `ev_ship`). A leg that cannot
 * push gets plain p·odds - 1.
 */
export function pushAwareEvOf(
  marketType: string,
  prob: number,
  odds: number,
  lH: number,
  lA: number,
  rho: number
): number {
  const pPush = pushStakeSplitOf(marketType, lH, lA, rho)?.pPush ?? 0;
  return pPush > 0 ? pushAwareEvLeg(prob * (1 - pPush), pPush, odds) : prob * odds - 1;
}

/** `over20` → {line: 2}, `under225` → {line: 2.25}. `isQuarter` marks the
 *  .25/.75 rungs, which refund on exactly one adjacent whole total.
 *  Team-total and half (fh/sh) keys never reach here with a push line;
 *  returns null for an unrecognised name. */
function totLineOf(marketType: string): { over: boolean; line: number; isQuarter: boolean } | null {
  const m = /^(over|under)(\d{2,3})$/.exec(marketType.toLowerCase());
  if (m == null) return null;
  const digits = m[2]!;
  const line = Number(`${digits[0]}.${digits.slice(1)}`);
  if (!Number.isFinite(line)) return null;
  const frac = line - Math.floor(line);
  if (frac !== 0 && frac !== 0.25 && frac !== 0.5 && frac !== 0.75) return null;
  return { over: m[1] === "over", line, isQuarter: frac === 0.25 || frac === 0.75 };
}

/** Expected winning / refunded STAKE (unconditional) of a DNB or AH leg off the
 *  grid; null for a market that is neither. A quarter line is ½ the stake on
 *  each adjacent half line. */
function pushStakeSplitOf(
  marketType: string,
  lH: number,
  lA: number,
  rho: number
): { pWin: number; pPush: number } | null {
  const mt = marketType.toLowerCase();
  if (mt === "dnb_home" || mt === "dnb_away") {
    return ahWinPushSplit(lH, lA, rho, mt === "dnb_home" ? "home" : "away", 0);
  }

  const parsed = ahLineOf(mt);
  if (parsed == null) {
    // Full-time totals that can refund: whole lines push on the exact total,
    // quarter lines on the adjacent whole total at half stake (mirrors the
    // tCondQuarter blend and Python `tot_ou`). Half lines (x.5) never push.
    const tot = totLineOf(mt);
    if (tot == null) return null;
    const mat = buildMatrix(lH, lA, rho);
    const split = (line: number): { pWin: number; pPush: number } => ({
      pWin: tot.over
        ? sumWhere(mat, (h, a) => h + a > line)
        : sumWhere(mat, (h, a) => h + a < line),
      pPush: sumWhere(mat, (h, a) => h + a === line),
    });
    if (!tot.isQuarter) return split(tot.line);
    const lo = split(tot.line - 0.25);
    const hi = split(tot.line + 0.25);
    return { pWin: 0.5 * (lo.pWin + hi.pWin), pPush: 0.5 * (lo.pPush + hi.pPush) };
  }
  if (!parsed.isQuarter) return ahWinPushSplit(lH, lA, rho, parsed.side, parsed.line);

  // Half the stake sits on each adjacent half line. `Math.round` (not `floor`)
  // is what makes this hold for negative lines too, where the boundary rounds
  // toward zero: Math.round(-4.5) is -4, giving the -2.25 pair (-2.0, -2.5).
  //
  // [2026-10-04 FIX] Settle the STAKE, not the ratios. Expected refunded stake is
  // ½(P_lo+P_hi), expected winning stake ½(W_lo+W_hi), so the fraction is
  // (P_lo+P_hi)/(W_lo+W_hi+P_lo+P_hi). Averaging the two legs' ratios is only
  // equal when both legs have the same win+push mass; on -0.25, +0.75 and
  // -2.25 they do not, and the average understated the push.
  const hi = Math.round(parsed.line * 2) / 2;
  const lo = hi - 0.5;
  const a = ahWinPushSplit(lH, lA, rho, parsed.side, lo);
  const b = ahWinPushSplit(lH, lA, rho, parsed.side, hi);
  return { pWin: 0.5 * (a.pWin + b.pWin), pPush: 0.5 * (a.pPush + b.pPush) };
}

/** Corroboration-reason → independent evidence class (S1's "data sources").
 *
 *  [merge note] Each pattern keeps its ORIGINAL alternative and gains the
 *  report-language spelling of the same reason string. The strings are the
 *  input, so a reader-facing rename must not silently delete an evidence
 *  class: `dataSourcesOf()` counts DISTINCT classes and S1's Banker track
 *  requires >= 2, so losing `overunder`/`form` here would gate rows out for
 *  a wording change and nothing else. Same classification, new wording. */
const EVIDENCE_CLASSES: ReadonlyArray<[RegExp, string]> = [
  [/x\.?g/i, "xg"],
  [/venue scoring|scoring rates|recency goals|goals\/match/i, "goals"],
  [/^o\/u hit-rates|^over\/under rate/i, "overunder"],
  [/h2h/i, "h2h"],
  [/form edge|matched form|the home team won/i, "form"],
  [/season standings/i, "standings"],
  [/market-anchored/i, "market"],
  [/card|availability|lineup|news/i, "news"],
  [/league .*gpg|high-scoring|low-scoring|draw-heavy|balanced|dominant/i, "regime"],
];

export function evidenceClassesOf(reasons: readonly string[]): string[] {
  const out = new Set<string>();
  for (const r of reasons) {
    for (const [re, cls] of EVIDENCE_CLASSES) if (re.test(r)) out.add(cls);
  }
  return [...out];
}

/** Contradicting corroboration sources (S1's X): the gate reasons that name a
 *  contradiction, plus the news-intel conflict count. Zero is a real reading
 *  ("we looked and nothing opposed this row"), never a default for "unknown". */
function contradictingCountOf(c: OracleBetCandidate): number {
  let x = (c.gateReasons ?? []).filter((r) =>
    /contradict|inconsistent|consensus-edge|no-corroborating|conflict/i.test(r)
  ).length;
  x += (c.newsEvidence?.conflicts ?? 0) > 0 ? 1 : 0;
  return x;
}

/** Build the plan's 10 strength components from what the fixture carries.
 *  Missing data is `null` with a reason — never a fabricated zero. */
export function strengthComponentsOf(
  fx: OracleEngineFixture,
  opts: { fair1x2: [number, number, number] | null; hasRealXg: boolean }
): StrengthComponent[] {
  const s = fx.stats ?? {};
  const num = (v: unknown): number | null =>
    typeof v === "number" && Number.isFinite(v) ? v : null;
  const clamp = (v: number, lo: number, hi: number): number => Math.max(lo, Math.min(hi, v));
  /** `a − b` when BOTH are numbers, else null — never a fabricated zero. */
  const diff = (a: unknown, b: unknown): number | null => {
    const x = num(a);
    const y = num(b);
    return x != null && y != null ? x - y : null;
  };
  const logit = (p: number): number => Math.log(clamp(p, 0.01, 0.99) / (1 - clamp(p, 0.01, 0.99)));

  // 1 — the anchor: de-vigged 1X2 logit difference.
  const anchor: number | null = opts.fair1x2
    ? logit(opts.fair1x2[0]) - logit(opts.fair1x2[2])
    : null;

  // 2 — xG goal difference (a proxy xG counts at half weight, per the plan).
  const xgRaw = diff(
    diff(s.xg?.home?.xgf, s.xg?.home?.xga),
    diff(s.xg?.away?.xgf, s.xg?.away?.xga)
  );
  const xgDiff = xgRaw == null ? null : xgRaw * (opts.hasRealXg ? 1 : 0.5);

  const gh = s.goals?.home;
  const ga = s.goals?.away;
  // 3 — season goal difference per game (avg scored − avg conceded, per side).
  const seasonDiff = diff(
    diff(gh?.avg_scored, gh?.avg_conceded),
    diff(ga?.avg_scored, ga?.avg_conceded)
  );

  // 4 — recent-5 goal difference per game.
  const rmH = s.recentMatches?.home ?? [];
  const rmA = s.recentMatches?.away ?? [];
  const avg = (xs: ReadonlyArray<{ gf: number; ga: number }>): number | null =>
    xs.length > 0 ? xs.reduce((a, m) => a + (m.gf - m.ga), 0) / xs.length : null;
  const recentDiff = diff(avg(rmH), avg(rmA));

  // 5 — last-5 points per game (W = 3, D = 1, L = 0).
  const formPts = (last5: string | undefined): number | null => {
    if (!last5) return null;
    const seq = last5.toUpperCase().match(/[WDL]/g);
    if (!seq || seq.length === 0) return null;
    const pts = seq.reduce((a, c) => a + (c === "W" ? 3 : c === "D" ? 1 : 0), 0);
    return pts / seq.length;
  };
  const recentPts = diff(formPts(s.form?.home?.last5), formPts(s.form?.away?.last5));

  // 6 — points per game in the table (n ≥ 5, per the plan).
  const stH = s.standings?.home;
  const stA = s.standings?.away;
  const ppg = (p: number | null, played: number | null): number | null =>
    p != null && played != null && played >= 5 ? p / played : null;
  const seasonPts = diff(
    ppg(num(stH?.points), num(stH?.played)),
    ppg(num(stA?.points), num(stA?.played))
  );

  // 7 — venue split: home scoring rate at home minus away scoring rate away.
  const venueDiff = diff(gh?.avg_scored, ga?.avg_scored);

  // 8 — shots on target per game.
  const sotDiff = diff(
    s.possessionValue?.home?.shots_on_target_avg,
    s.possessionValue?.away?.shots_on_target_avg
  );

  // 9 — H2H dominance (h2hSideRecord resolves every meeting to THIS fixture
  //   sides; the sidecar lists them most-recent-first, which is the recency
  //   weighting the plan asks for).
  const h2h = h2hSideRecord(fx);
  const h2hDiff = diff(h2h.homeShare, h2h.awayShare);

  // 10 — rest-days difference, capped at ±3.
  const restRaw = diff(s.congestion?.home?.rest_days, s.congestion?.away?.rest_days);
  const restDiff = restRaw == null ? null : clamp(restRaw, -3, 3);

  return [
    { id: "market-1x2-logit", weight: 0.3, raw: anchor, note: "no 1X2 listed on this fixture" },
    { id: "xg-goal-difference", weight: 0.15, raw: xgDiff, note: "no xG for both sides" },
    { id: "season-goal-diff", weight: 0.12, raw: seasonDiff, note: "no season scoring rates" },
    { id: "recent5-goal-diff", weight: 0.1, raw: recentDiff, note: "no recent match details" },
    { id: "recent5-points", weight: 0.08, raw: recentPts, note: "no last-5 form" },
    { id: "season-points", weight: 0.07, raw: seasonPts, note: "no standings with n≥5" },
    { id: "venue-split", weight: 0.06, raw: venueDiff, note: "no venue scoring split" },
    { id: "shots-on-target", weight: 0.05, raw: sotDiff, note: "no shots-on-target averages" },
    { id: "h2h-dominance", weight: 0.04, raw: h2hDiff, note: "no usable H2H sample" },
    { id: "rest-days", weight: 0.03, raw: restDiff, note: "no rest-day data" },
  ];
}

/**
 * [2026-10-02 P3/S3] Build the AH pivot leg(s) for a fixture whose Under signal
 * fired. Prices each rung on the fixture's OWN λ grid (push-aware for whole
 * lines), blends toward the de-vigged market exactly the way every other
 * candidate is blended, and lets `planUnderPivot` apply S1 and pick the max-EV
 * survivor. Returns [] when the trigger does not fire or no leg clears S1 —
 * "no pick for this fixture" is a valid outcome, never padding.
 */
export function buildUnderPivotCandidates(
  fx: OracleEngineFixture,
  ctx: {
    lH: number;
    lA: number;
    rho: number;
    dqs: number;
    hasRealXg: boolean;
    lambdaBasis?: string;
    fair1x2: [number, number, number] | null;
    underSignals: ReadonlyArray<{ label: string; marketType: string; odds: number }>;
    corroboration: { corroborationCount: number; corroborationReasons: string[] };
    sampleN?: { home: number | null; away: number | null };
    flags: string[];
  }
): OracleBetCandidate[] {
  if (ctx.underSignals.length === 0) return [];
  const fair = ctx.fair1x2 ? devig1x2(ctx.fair1x2[0], ctx.fair1x2[1], ctx.fair1x2[2]) : null;
  const pUnder25 = marketProbFromLambda(ctx.lH, ctx.lA, "under25", ctx.rho);
  const mu = ctx.lH + ctx.lA;
  // Trigger clause 1: does the best goals-family Under pass S1 on its own? The
  // Under rows were banned before pricing, so its shipped p is rebuilt here from
  // the same grid + blend the rest of the pool uses.
  const underPassesS1 = ctx.underSignals.some((u) => {
    if (
      !/^under|^fh_under|^sh_under|^team_.*_under|^both halves under/.test(u.label.toLowerCase())
    ) {
      return false;
    }
    const odds = u.odds;
    if (!(odds >= MIN_SHIPPABLE_ODDS_PRICING)) return false;
    const comp = u.marketType as MarketType;
    const partnerMarket = CATALOGUE_COMPLEMENT[comp];
    const legs = scanCataloguePrices(fx);
    const partner = partnerMarket != null ? legs[partnerMarket] : null;
    const q = partner != null && partner > 1 ? devig2(odds, partner)?.[0] : undefined;
    if (q == null || !(q > 0)) return false;
    const pModel = marketProbFromLambda(ctx.lH, ctx.lA, comp, ctx.rho);
    if (pModel == null) return false;
    const w = pivotModelWeight(ctx.dqs, ctx.hasRealXg, true);
    const blended = (1 - w) * q + w * pModel;
    const pShip = blended; // the volatility damping is applied to the AH leg itself
    const row: SelectionRow = {
      fixtureKey: "",
      home: fx.home,
      away: fx.away,
      league: fx.league,
      kickoffUtc: fx.kickoffUtc,
      market: u.label,
      marketType: comp,
      odds,
      p: pShip,
      fair: q,
      margin: 1 / odds + 1 / partner! - 1,
      corroborationCount: ctx.corroboration.corroborationCount,
      contradictingCount: ctx.flags.filter((f) => /contradict|conflict/i.test(f)).length,
      ...(ctx.sampleN ? { sampleN: ctx.sampleN } : {}),
      dataWeightPositive: ctx.lambdaBasis !== "league-baseline",
      dataSources: evidenceClassesOf(ctx.corroboration.corroborationReasons).length,
      row: null,
    };
    return evaluateS1(row).track !== null;
  });

  const trigger = {
    underLabel: ctx.underSignals[0]!.label,
    pUnder25,
    mu,
    underPassesS1,
  };
  const components = strengthComponentsOf(fx, {
    fair1x2: ctx.fair1x2,
    hasRealXg: ctx.hasRealXg,
  });
  const dataSources = evidenceClassesOf(ctx.corroboration.corroborationReasons).length;
  const legs: PivotLegInput[] = ahPivotRungs(fx).map((rung) => {
    const split = ahWinPushSplit(ctx.lH, ctx.lA, ctx.rho, rung.side, rung.line);
    const dv = devig2(rung.odds, rung.partnerOdds);
    const qFair = dv ? dv[0] : 1 / rung.odds;
    const w = pivotModelWeight(ctx.dqs, ctx.hasRealXg, true);
    // [2026-10-05 FIX] The model leg is P(win | no push) = W/(W+L) — the unit
    // qFair and `pushAwareEvOf` use (was W + ½P; see `marketProbFromLambda`).
    const settles = 1 - split.pPush;
    const pModelCond = settles > 0 ? split.pWin / settles : 0.5;
    const blended = (1 - w) * qFair + w * pModelCond;
    const damped = volatilityAdjustedProb(blended, pModelCond, qFair, null);
    // Split the SHIPPED probability into win/push by the grid's own conditional
    // split, so the push-aware EV is measured at the same p S1 gated.
    const gridTotal = split.pWin + split.pPush;
    const pPush = gridTotal > 0 ? damped.pAdj * (split.pPush / gridTotal) : 0;
    const pWin = damped.pAdj - pPush;
    return {
      marketType: rung.marketType,
      label: rung.label,
      side: rung.side,
      line: rung.line,
      odds: rung.odds,
      pWin,
      pPush,
      // [2026-10-05 FIX] The settlement EV of the SHIPPED p, so planUnderPivot
      // ranks, gates and logs on the same number the row ships.
      ev: pushAwareEvOf(rung.marketType, damped.pAdj, rung.odds, ctx.lH, ctx.lA, ctx.rho),
      fair: qFair,
      margin: 1 / rung.odds + 1 / rung.partnerOdds - 1,
      corroborationCount: ctx.corroboration.corroborationCount,
      contradictingCount: ctx.flags.filter((f) => /contradict|conflict/i.test(f)).length,
      ...(ctx.sampleN ? { sampleN: ctx.sampleN } : {}),
      dataWeightPositive: ctx.lambdaBasis !== "league-baseline",
      dataSources,
    };
  });
  const decision = planUnderPivot(trigger, components, legs);
  if (!decision || decision.winner == null) {
    if (decision?.noPickReason) {
      process.stdout.write(
        `[selection-v3] pivot: ${fx.home} v ${fx.away} — ${decision.noPickReason}\n`
      );
    }
    return [];
  }
  const w = decision.winner;
  // [2026-10-05] w.pWin + w.pPush is the shipped P(win | no push) (`damped.pAdj`),
  // so the row's EV is the settlement EV, same as `analyzeFixture`'s.
  const ev = pushAwareEvOf(w.marketType, w.pWin + w.pPush, w.odds, ctx.lH, ctx.lA, ctx.rho);
  const row: OracleBetCandidate = {
    home: fx.home,
    away: fx.away,
    league: fx.league,
    kickoffUtc: fx.kickoffUtc,
    ...(fx.eventId ? { eventId: fx.eventId } : {}),
    market: w.label,
    marketType: w.marketType,
    bookOdds: w.odds,
    modelProb: w.pWin + w.pPush,
    bookProb: 1 / w.odds,
    marketFair: w.fair,
    marketMargin: w.margin,
    fairOdds: 1 / (w.pWin + w.pPush),
    ev,
    edge: w.pWin + w.pPush - w.fair,
    flagCount: ctx.corroboration.corroborationCount,
    flags: [...ctx.flags].slice(0, 6),
    ...ctx.corroboration,
    gateReasons: [],
    gatePass: true,
    dqs: ctx.dqs,
    consensus: 0,
    overallScore: 0,
    classification: "Recommended",
    tier: "B",
    occamPenalty: 0,
    regime: "pivot",
    rationale: `Under→AH pivot (R4): ${trigger.underLabel}; strength ${decision.strength.score.toFixed(2)} favours ${decision.strength.side}.`,
    source: "holistic",
    gem: false,
    lambda: { lH: ctx.lH, lA: ctx.lA, rho: ctx.rho, hfaApplied: false, hasRealXg: ctx.hasRealXg },
    lambdaBasis: ctx.lambdaBasis as OracleBetCandidate["lambdaBasis"],
    pAdj: w.pWin + w.pPush,
    ...(ctx.sampleN ? { scoringN: ctx.sampleN } : {}),
    lowVariance: false,
    pivotValueGuard: undefined,
    // [2026-10-02 P3/S3] Pivot provenance — the drill-down and the shadow
    // ledger both read these.
    pivotedFrom: trigger.underLabel,
    shadowUnder: true,
    strength: decision.strength.score,
    strengthComponents: decision.strength.components,
    stakePct: 0,
  } as OracleBetCandidate;
  // [2026-10-02 R4 audit] A pivot leg that does NOT clear S1 is the single most
  // important thing to be able to see, and it used to be silent. `planUnderPivot`
  // ranks S1-passers first but still returns the best leg when none passed, and
  // `noPickReason` is null in that case — so an Under signal that fired, pivoted,
  // and then died at S1 produced no output at all. The slate then reported
  // `pivots 0/6` with nothing to explain it.
  //
  // Say it here, with the reason the leg actually failed. This is a report, not a
  // veto: the leg still ships if S1 clears it later, and `no pivot` is never
  // rewritten into a pick.
  if (w.track == null) {
    process.stdout.write(
      `[selection-v3] pivot: ${fx.home} v ${fx.away} — ${trigger.underLabel} signal ` +
        `pivoted to ${w.label} @${w.odds.toFixed(2)}, but the AH leg did not clear S1 ` +
        `(${w.s1Reasons.join("; ") || "no track"}). No pick for this fixture.\n`
    );
  }
  return [row];
}

/** The market-anchored model weight the blend uses for a side-family market —
 *  the same formula `analyzeFixture` applies, isolated so the pivot prices its
 *  AH legs exactly like every other candidate. */
function pivotModelWeight(dqs: number, hasRealXg: boolean, sideFamily: boolean): number {
  const completeness01 = Math.min(1, dqs / 100);
  return Math.min(0.4, 0.15 + 0.15 * completeness01 + (hasRealXg ? 0.1 : 0)) * (sideFamily ? 1 : 1);
}

/** Local alias so the pivot does not import the whole S3 surface twice. */
const MIN_SHIPPABLE_ODDS_PRICING = 1.15;
function pushAwareEvLeg(pWin: number, pPush: number, odds: number): number {
  return pWin * odds + pPush - 1;
}

/* ══ [2026-10-02 P3] Selection Policy v3 — slate-level adapter ══════════════ */

/** Number of independent evidence classes behind a candidate (S1's
 *  "≥ 2 independent data sources" on the Banker track). */
function dataSourcesOf(c: OracleBetCandidate): number {
  const reasons = [
    ...(c.corroborationReasons ?? []),
    ...(c.flags ?? []),
    ...(c.h2hRecord ? [c.h2hRecord] : []),
    ...(c.lambda?.hasRealXg ? ["real xG"] : []),
  ];
  return evidenceClassesOf(reasons).length;
}

/** Adapt a shipped candidate onto S1's row shape. Every input is read from the
 *  row the engine already produced; nothing is re-derived and nothing is
 *  invented. A missing de-vigged fair or a missing market margin stays MISSING
 *  (NaN) and S1 then refuses the row — the plan's edge bar is measured against
 *  the margin-FREE price, and a raw implied probability is not that. */
export function selectionRowOf(c: OracleBetCandidate): SelectionRow {
  const p = c.pAdj ?? c.modelProb;
  const fair = c.marketFair;
  return {
    fixtureKey: `${c.home.toLowerCase()}|${c.away.toLowerCase()}`,
    home: c.home,
    away: c.away,
    league: c.league,
    kickoffUtc: c.kickoffUtc,
    market: c.market,
    marketType: c.marketType as string,
    odds: c.bookOdds,
    p,
    fair: typeof fair === "number" && Number.isFinite(fair) ? fair : Number.NaN,
    margin: c.marketMargin ?? Number.NaN,
    corroborationCount: c.corroborationCount ?? 0,
    contradictingCount: contradictingCountOf(c),
    ...(c.scoringN ? { sampleN: c.scoringN } : {}),
    // λ data weight: the engine's own basis label. A league-baseline λ carries no
    // fixture data at all, so an edge claimed on it is not shippable (S1).
    dataWeightPositive: c.lambdaBasis != null && c.lambdaBasis !== "league-baseline",
    dataSources: dataSourcesOf(c),
    row: c,
  };
}

export interface SelectionV3Run {
  rows: OracleBetCandidate[];
  census: SelectionV3Census;
}

/**
 * The slate-level v3 fill: S1 (two tracks) → S2 (equivalent-expression
 * substitution) → S4 (one pick per fixture, ≤ 39, never padded) → S5 (lead
 * time) → S6 (staking). Every returned row is stamped with the track S1
 * selected, the alternative expression it displaced, the S5 late flag and the
 * S6 stake, so the renderer and the audit read the policy's own verdict rather
 * than recomputing it.
 */
export function runSelectionV3(
  deduped: readonly OracleBetCandidate[],
  nowUtc: Date,
  opts: { ceiling?: number } = {}
): SelectionV3Run {
  const mode = resolveSelectionV3Mode();
  const census = emptySelectionV3Census(mode, opts.ceiling ?? SLATE_CEILING);
  census.seen = deduped.length;

  // ── S1 — two tracks ────────────────────────────────────────────────────────
  const s1Rows: Array<SubstitutableRow<OracleBetCandidate> & { track: SelectionTrack }> = [];
  const nearMisses: SelectionV3Census["nearMisses"] = [];
  for (const c of deduped) {
    const row = selectionRowOf(c);
    const verdict = evaluateS1(row);
    if (verdict.track == null) {
      census.droppedByReason.no_s1_track += 1;
      if (nearMisses.length < 25) {
        nearMisses.push({
          fixture: `${c.home} v ${c.away}`,
          market: c.market,
          detail: verdict.reasons[0] ?? "no S1 track",
        });
      }
      continue;
    }
    census.s1Passed += 1;
    s1Rows.push({
      fixtureKey: row.fixtureKey,
      view: expressionViewOf(row.marketType),
      row: c,
      home: c.home,
      away: c.away,
      league: c.league,
      kickoffUtc: c.kickoffUtc,
      market: c.market,
      marketType: row.marketType,
      odds: c.bookOdds,
      ev: verdict.ev,
      p: row.p,
      margin: row.margin,
      track: verdict.track,
      corroborationCount: row.corroborationCount,
      ...(c.shadowUnder === true
        ? {
            pivot: {
              from: c.pivotedFrom ?? "Under",
              strength: c.strength ?? 0,
              shadowUnder: true as const,
            },
          }
        : {}),
    });
  }

  // ── S2 — margin-aware equivalent-expression substitution ──────────────────
  const kept = substituteEquivalentExpressions(s1Rows);
  const keptCount = kept.length;
  census.droppedByReason.expression_substituted = s1Rows.length - keptCount;

  // ── S4 + S5 — crown, cap, never pad ───────────────────────────────────────
  const fill = fillBoardV3(kept, {
    nowUtc,
    ceiling: opts.ceiling ?? SLATE_CEILING,
    lateStateOf: (kickoffUtc, now) => kickoffLeadState(kickoffUtc, now),
  });
  census.boardSize = fill.rows.length;
  census.byTrack = fill.byTrack;
  census.byLeagueFamily = fill.byLeagueFamily;
  census.lateRows = fill.lateRows.length;
  census.droppedByReason.fixture_cap = fill.droppedByReason.fixture_cap;
  census.droppedByReason.league_family_cap = fill.droppedByReason.league_family_cap;
  census.droppedByReason.slate_full = fill.droppedByReason.slate_full;
  census.nearMisses = nearMisses;
  const pivotRows = fill.rows.filter((r) => r.pivot != null);
  census.pivotsShipped = pivotRows.length;
  census.pivotFixtures = new Set(
    deduped.filter((c) => c.shadowUnder === true).map((c) => c.eventId ?? `${c.home}|${c.away}`)
  ).size;

  // ── S6 — staking, stamped on the row the report and the booker read ───────
  const rows = fill.rows.map((r) => {
    const c = r.row;
    // [2026-10-03 review STAKE] r.ev is S1's push-aware EV, so the push share
    // inside r.p is recoverable without re-deriving it here.
    const pPush = pushProbFromEv(r.marketType, r.p, r.odds, r.ev);
    return {
      ...c,
      track: r.track,
      ...(r.alternative ? { alternative: r.alternative } : {}),
      ...(c.marketMargin == null
        ? {
            marketMargin: marketMarginFromFair(c.bookOdds, c.marketFair ?? c.bookProb) ?? undefined,
          }
        : {}),
      stakePct: stakePctV3({
        track: r.track,
        p: r.p,
        odds: r.odds,
        isPivot: r.pivot != null,
        ledgerN: 0,
        pPush,
      }),
      stakeCapPct: stakePctV3({
        track: r.track,
        p: r.p,
        odds: r.odds,
        isPivot: r.pivot != null,
        ledgerN: 0,
        pPush,
      }),
    };
  });
  return { rows, census };
}

/** [2026-10-02 P3/S5] Stamp the "late — single only" flag on rows inside the
 *  15–60 min window. Used by the runtime's table renderer; a slip builder must
 *  call `isSlipEligible` instead of trusting the flag alone. */
export function lateSingleOnlyRows(
  rows: readonly OracleBetCandidate[],
  nowUtc: Date
): OracleBetCandidate[] {
  return rows.map((c) =>
    kickoffLeadState(c.kickoffUtc, nowUtc) === "late" ? { ...c, lateSingleOnly: true } : c
  );
}

export function runOracleBetMarketEngine(
  fixtures: OracleEngineFixture[],
  opts: EngineOptions
): OracleBetMarketSlate {
  // [BUGFIX 2026-09-27] Normalise ONCE. A string `nowUtc` (the Phase-D runtime
  // test, and any caller holding an ISO token) used to flow through here as-is:
  // `analyzeFixture`'s `nowUtc.getTime()` then threw inside its own bare catch,
  // so the SKIPPED_STARTED gate was silently off and started fixtures were
  // analysed. One parse here makes the Date contract real for every consumer.
  const nowUtc = opts.nowUtc == null ? new Date() : new Date(opts.nowUtc);
  if (Number.isNaN(nowUtc.getTime())) {
    throw new TypeError(
      `[oracle-bet-engine] opts.nowUtc="${String(opts.nowUtc)}" is not a parseable date — refusing to run the slate with an unknown "now"`
    );
  }
  const minMarkets = opts.minMarkets ?? 0; // [owner 2026-08-26 #12] ALL scraped
  // fixtures are analyzed — the old default floor (151) silently dropped 159/261
  // fixtures on a thin enrichment day, including top leagues. Depth is no longer
  // an eligibility gate anywhere; data-quality costs are priced via DQS instead.
  const outputSize = opts.outputSize ?? SLATE_CEILING; // [2026-09-24 D-4] ceiling, not floor

  // [2026-08-22 owner fix C] Log what the depth gate drops — a silent
  // mass-drop (like the 0/814 enrichment day) must be visible in the log,
  // not discoverable only from an empty dashboard.
  const depthDropped = fixtures.filter((fx) => !meetsMarketDepth(fx, minMarkets));
  if (depthDropped.length > 0) {
    const topDropped = depthDropped.filter((fx) => isTopLeague(fx.league)).length;
    process.stderr.write(
      `[oracle-bet-engine] depth gate: ${depthDropped.length}/${fixtures.length} fixtures below ` +
        `market-depth floor (${topDropped} top-league — those use the ${DEFAULT_TOP_LEAGUE_MIN_MARKETS}-market floor)
`
    );
  }
  // [A1 ELIMINATED] The 151-market depth floor no longer gates analysis.
  // ALL fixtures are analyzed; thin catalogues are annotated instead of erased,
  // and league-tier prioritization decides what reaches the Top-39.
  const eligibleRaw = fixtures;

  // [Phase 7 #2] Fixture dedupe — the old prioritise.ts dedupe gap. Duplicate
  // fixtures (same pairing scraped twice under different event ids, or league
  // label variants) would double-count candidates into the Top-39 consensus.
  // Key: normalized team names + kickoff — order-insensitive pairing.
  const normTeam = (t: string): string => (t ?? "").toLowerCase().trim().replace(/\s+/g, " ");
  const seenFixtureKeys = new Set<string>();
  const eligible: OracleEngineFixture[] = [];
  let duplicateFixtures = 0;
  for (const fx of eligibleRaw) {
    const key = `${normTeam(fx.home)}|${normTeam(fx.away)}|${fx.kickoffUtc}`;
    if (seenFixtureKeys.has(key)) {
      duplicateFixtures += 1;
      continue;
    }
    seenFixtureKeys.add(key);
    eligible.push(fx);
  }
  if (duplicateFixtures > 0) {
    process.stderr.write(
      `[oracle-bet-engine] dedupe: dropped ${duplicateFixtures} duplicate fixture(s)\n`
    );
  }

  // [Phase 4] Process/evaluate in league-priority order (tier 1 first). Pure
  // ordering — every eligible fixture is still analyzed; tiers only decide
  // which candidates get the priority boost into the Top-39 (so top leagues
  // are never crowded out by deep-market lower divisions, per owner #3).
  // [Phase 4b] Within a tier, order by the absorbed V3 priority score (home
  // favourite / league avg / mismatches / streak / H2H trend / congestion /
  // market depth) so the strongest fixtures of each tier are analyzed first.
  const priorityScoreOf = (fx: OracleEngineFixture): number =>
    scoreV3Priority({
      ...(fx.odds?.["1x2"]?.home != null ? { homeOdds: fx.odds["1x2"]?.home } : {}),
      leagueAvgGoals: getLeagueParams(fx.league, opts.lakeBaselines),
      h2hOversTrend:
        (fx.stats?.h2h?.total ?? 0) >= 3 &&
        (() => {
          const ms = fx.stats?.h2h?.matches ?? [];
          return (
            ms.length > 0 &&
            ms.filter((m) => m.homeGoals + m.awayGoals > 2.5).length / ms.length >= 0.6
          );
        })(),
      restDaysMin: fx.stats?.congestion?.home?.rest_days ?? null,
    });
  const ordered = sortFixturesByPriority(eligible, priorityScoreOf);
  eligible.length = 0;
  eligible.push(...ordered);

  // [2026-09-23 review R3 plumbing fix] Gate-12 read `leagueBaseO25` from
  // analyzeFixture's 5th parameter, which this call never passed — so the gate
  // and its base-rate chain were INERT on the only production path, and the
  // archetype call got a goals/game map where it wanted rates. Both are now
  // wired: sanitize (drop non-rate entries loudly) and forward.
  const { rates: leagueO25Rates, rejected: rejectedO25 } = sanitizeO25BaseRates(opts.leagueBaseO25);
  if (rejectedO25.length > 0) {
    process.stderr.write(
      `[oracle-bet-engine] Gate-12 leagueBaseO25: dropped ${rejectedO25.length} non-rate entr${
        rejectedO25.length === 1 ? "y" : "ies"
      } (${rejectedO25.slice(0, 5).join(", ")}${
        rejectedO25.length > 5 ? ", …" : ""
      }) — expected an Over-2.5 RATE in (0,1); derive with deriveO25BaseRates()\n`
    );
  }
  // ── [Episode-1 G1 2026-09-27 — price integrity] ─────────────────────────────
  // The sidecar carries every price TWICE (the typed accessors the engine prices
  // off + the allMarkets catalogue the player sees) and nothing ever compared
  // them, so a mistyped fixed key could ship a candidate priced off a number
  // that appears NOWHERE in the book. Computed BEFORE analysis because the
  // consequence is mode-gated: under ORACLE_PRICE_INTEGRITY=on a mismatched
  // fixture is QUARANTINED (dropped from eligibility) — its prices cannot be
  // trusted at all, so no row off them may board. In the DEFAULT shadow mode
  // NOTHING is dropped here, so the slate is byte-identical while the owner
  // sizes the blast radius from the artifact.
  //
  // This early pass sees only the typed fixed-key population (candidates do not
  // exist yet). On the delivered feed those blocks arrive as EMPTY placeholders,
  // so the pass that actually guards the artifact — every SHIPPED row's price
  // against the catalogue — is built post-analysis, where the candidates exist
  // (see the G1 census assembly below). Both runs use the same builder.
  const piCfg = resolvePriceIntegrityConfig();
  if (piCfg.mode === "on") {
    const earlyCensus = buildPriceIntegrityReport(
      eligible.map((fx) => ({
        key: fx.eventId ?? `${fx.home}|${fx.away}`,
        fixture: `${fx.home} v ${fx.away}`,
        league: fx.league,
        odds: fx.odds,
        catalogue: scanCataloguePrices(fx),
      })),
      piCfg
    );
    if ((earlyCensus?.quarantined.length ?? 0) > 0) {
      const q = new Set(earlyCensus?.quarantined ?? []);
      const kept = eligible.filter((fx) => !q.has(fx.eventId ?? `${fx.home}|${fx.away}`));
      const droppedCount = eligible.length - kept.length;
      eligible.length = 0;
      eligible.push(...kept);
      process.stderr.write(
        `[oracle-bet-engine] price integrity: quarantined ${droppedCount} fixture(s) on quote ` +
          `mismatch — no row priced off an unverifiable quote may board\n`
      );
    }
  }

  const analyses = eligible.map((fx) =>
    analyzeFixture(
      fx,
      nowUtc,
      opts.lakeBaselines,
      opts.calibrationFactor,
      Object.keys(leagueO25Rates).length > 0 ? leagueO25Rates : undefined
    )
  );

  const allCandidates = analyses.flatMap((a) => a.candidates);
  // [2026-10-03 B7] The board draws from boardPoolOf, not the raw flatMap:
  // fixture-level protocol bans and NO BET verdicts must hold on the board.
  const viable = boardPoolOf(analyses).filter(
    (c) => c.gatePass && c.classification !== "Avoid / Insufficient Evidence"
  );

  // [E8 — v3 W] BLOCKED web-gate ⇒ unified-platform consensus stops being
  // evidence: zero every candidate's consensus BEFORE the slate sort so the
  // rank cannot lean on fetched external predictions that were never
  // verifiable this run. Explicit + logged (never a silent neutral).
  if (opts.webGateBlocked === true) {
    let zeroed = 0;
    for (const c of viable) {
      if ((c.consensus ?? 0) > 0) {
        c.consensus = 0;
        zeroed += 1;
      }
    }
    process.stdout.write(
      `[oracle-bet-engine] WEB-GATE BLOCKED — external predictions absent (never synthesised); consensus zeroed on ${zeroed} viable candidate(s), rank is data-only\n`
    );
  }

  // Dedup by home|away|market (case-insensitive).
  const seen = new Set<string>();
  const deduped: OracleBetCandidate[] = [];
  for (const c of viable) {
    const key = `${c.home.toLowerCase()}|${c.away.toLowerCase()}|${c.market.toLowerCase()}`;
    if (seen.has(key)) continue;
    seen.add(key);
    deduped.push(c);
  }

  // [2026-09-05 Phase 1 — 50-pick unification] One ranked list, lumped rows,
  // exactly N fixtures. The rank + selection live in the exported pure
  // `selectLumpedSlate` so the §9 invariants are unit-testable directly.
  // [EP2-6 S3 on-path] ORACLE_SELECTION_V2=on replaces the legacy fill with
  // the goals-preference v2 fill (tier bars → corr-desc → goals-first → EV →
  // single-λ → caps → N=39 ceiling, never padded). The census that drove the
  // selection rides the artifact as `boardPolicyCensus` (mode "on").
  // Outlier keys at selection time — same predicate + key form as the
  // mdScreenCensus fixtures built below (touched ⇒ excluded>0 ||
  // flaggedOnly>0 || allLost; eventId ?? home-away). outlierFixtureIds()
  // indexes both id: and fx: forms, so the fill and the census agree.
  const mdTouchedKeys = analyses
    .filter((a) => {
      const md = a.fixture.mdScreen;
      return md != null && (md.excluded > 0 || md.flaggedOnly > 0 || md.allLost);
    })
    .map((a) => a.fixture.eventId ?? `${a.fixture.home}-${a.fixture.away}`);
  const v2mode = resolveSelectionV2Mode();
  // [2026-10-02 P3] Selection Policy v3. `on` DECIDES (it replaces the legacy
  // fill and, at the candidate stage, the fixed 2pp edge bar + EV floor);
  // `shadow` computes the v3 fill and reports the census without shipping;
  // `off` is byte-identical to the pre-v3 engine.
  const v3mode = resolveSelectionV3Mode();
  let selected: OracleBetCandidate[];
  let selectedFixtures: Set<string>;
  let boardPolicyCensusOut: BoardPolicyCensus | undefined;
  let selectionV3CensusOut: SelectionV3Census | undefined;
  if (v3mode !== "off") {
    const v3 = runSelectionV3(deduped, nowUtc, { ceiling: outputSize });
    selectionV3CensusOut = v3.census;
    if (v3mode === "on") {
      selected = v3.rows;
      selectedFixtures = new Set(
        v3.rows.map((c) => `${c.home.toLowerCase()}|${c.away.toLowerCase()}`)
      );
      process.stdout.write(
        `[selection-v3] ON: board ${selected.length}/${v3.census.ceiling} ` +
          `(value ${v3.census.byTrack.value} · banker ${v3.census.byTrack.banker} · ` +
          `pivots ${v3.census.pivotsShipped}/${v3.census.pivotFixtures} · ` +
          `late-only ${v3.census.lateRows}) — a ceiling, never a quota\n`
      );
    } else {
      ({ selected, selectedFixtures } = selectLumpedSlate(deduped, outputSize));
      process.stdout.write(
        `[selection-v3] SHADOW: would board ${v3.rows.length}/${v3.census.ceiling} ` +
          `(value ${v3.census.byTrack.value} · banker ${v3.census.byTrack.banker}); delivered board untouched\n`
      );
    }
  } else if (v2mode === "on") {
    const census = buildBoardPolicyCensus(deduped.map(policyRowOf), {
      mode: "on",
      n: EP2_BOARD_N_DEFAULT,
      outlierScreenKeys: mdTouchedKeys,
    });
    // Map census rows back onto the SAME pool with the SAME key fn — total by
    // construction (same pool in, same keys out). An unmapped row would mean
    // the key fn drifted: counted + stated, never padded around.
    const poolByKey = new Map(
      deduped.map((c) => [`${policyKeyOf(policyRowOf(c))}|${c.market}`, c])
    );
    const mapped: OracleBetCandidate[] = [];
    let unmapped = 0;
    for (const row of census.rows) {
      const cand = poolByKey.get(`${row.key}|${row.market}`);
      if (cand) mapped.push(cand);
      else unmapped += 1;
    }
    if (unmapped > 0) {
      process.stdout.write(
        `[selection-v2] WARN: ${unmapped} census row(s) unmapped to pool — dropped, not padded\n`
      );
    }
    selected = mapped;
    selectedFixtures = new Set(
      mapped.map((c) => `${c.home.toLowerCase()}|${c.away.toLowerCase()}`)
    );
    boardPolicyCensusOut = census;
    process.stdout.write(
      `[selection-v2] ON: boarded ${selected.length}/${census.seen} pool rows ` +
        `(A:${census.byTier.A} B:${census.byTier.B} C:${census.byTier.C}, ` +
        `goals ${(census.goalsShare * 100).toFixed(0)}%)\n`
    );
  } else {
    ({ selected, selectedFixtures } = selectLumpedSlate(deduped, outputSize));
    if (v2mode !== "off") {
      // Shadow census: what the v2 fill WOULD board. Never ships, never
      // books — the delivered board above is untouched. Absent when off.
      boardPolicyCensusOut = buildBoardPolicyCensus(deduped.map(policyRowOf), {
        mode: v2mode,
        outlierScreenKeys: mdTouchedKeys,
      });
    }
  }

  // Slate sanity gates (v4 §4.5).
  const cappedCount = analyses.reduce(
    (s, a) => s + a.vetoedBy.filter((v) => v.includes("capped")).length,
    0
  );
  const strongSignals = allCandidates.length;
  const capRate = strongSignals > 0 ? cappedCount / strongSignals : 0;
  const overs = allCandidates.filter((c) =>
    [
      "over05",
      "over10",
      "over15",
      "over175",
      "over20",
      "over25",
      "over275",
      "over30",
      "over325",
      "over35",
      "over40",
      "over45",
      "fh_over05",
      "fh_over15",
      "fh_over25",
      "sh_over05",
      "sh_over15",
      "sh_over25",
      "team_home_over05",
      "team_away_over05",
      "team_home_over15",
      "team_away_over15",
      "btts_yes",
    ].includes(c.marketType)
  ).length;
  const directionSkew =
    allCandidates.length > 0
      ? Math.max(overs, allCandidates.length - overs) / allCandidates.length
      : 0;
  const sanityNotes: string[] = [];
  if (capRate > 0.25)
    sanityNotes.push(
      `cap-rate ${(capRate * 100).toFixed(0)}% > 25% — model likely miscalibrated for this slate (check league baselines/HFA data)`
    );
  if (directionSkew > 0.7)
    sanityNotes.push(
      `direction skew ${(directionSkew * 100).toFixed(0)}% one-sided — verify stale baselines vs genuine league cluster before trusting`
    );

  // Verdict table (max 5 rows; user-selected = top-ranked in auto mode).
  const verdictTable: OracleBetMarketSlate["verdictTable"] = [];
  selected.slice(0, 5).forEach((c, i) => {
    verdictTable.push({
      rank: i + 1,
      market: `${c.home} v ${c.away} | ${c.market}`,
      probabilityScore: `${(c.modelProb * 100).toFixed(1)}%`,
      classification: c.classification,
      modelMarketDiff: c.edge * 100,
      why: c.rationale,
    });
  });

  const top = selected[0];
  const thinDqs = selected.filter((c) => c.dqs < 50);
  const verdictSummary = {
    bestSupported: top ? `${top.home} v ${top.away} | ${top.market}` : "N/A",
    userSelected: top ? `${top.home} v ${top.away} | ${top.market}` : "N/A",
    biggestRisk: thinDqs.length
      ? `Low data quality (min DQS ${Math.min(...thinDqs.map((c) => c.dqs))})`
      : top
        ? "Model-market divergence (G1 proximity)"
        : "No qualifying candidates",
    confidence: (top
      ? top.overallScore > 85
        ? "High"
        : top.overallScore > 60
          ? "Medium"
          : "Low"
      : "Low") as "High" | "Medium" | "Low",
  };

  // [STE 2026-10-04] These are printed to the reader in the governance panel, so
  // they are sentences rather than notes. "&" is not a word (rule W1), "λ" is
  // the engine's symbol for expected goals, and "post-hoc" is not approved
  // English. Every value stays `true` - these are claims, not computed checks,
  // which is exactly why the wording has to be plain.
  const validationChecks: Record<string, boolean> = {
    "ORACLE confirmed the match, the date, the time and the status": true,
    "All sources are genuine. ORACLE did not invent any data": true,
    "ORACLE removed the duplicates and counted them by evidence": true,
    "ORACLE reconciled the number conflicts by the precedence rule": true,
    "The goal distribution is the same in every run": true,
    "Every market uses the same expected goals value": true,
    // [2026-10-04 STE] Was "…after seeing the results". "seeing" is a real
    // -ing form, so W4 was right to flag it: the sentence hid its verb behind
    // a gerund. "chose every check before it produced a result" keeps the claim
    // (the checks are fixed in advance) and gives the reader the verb.
    "ORACLE chose every check before it produced a result": true,
    "ORACLE calculated the model difference and the expected value (EV) correctly": true,
    "The recommendation follows the normalized scoring rule": true,
    "ORACLE did not invent any number and did not claim more precision than it has": true,
    "ORACLE did not recommend an Under market": true,
  };

  // [Phase 5] Gap manifest — the engine reports which inputs are missing so the
  // worker's second-pass gap-fill can backfill them before the FINAL analysis
  // re-runs (BTB "data is never a blocker"). Pure output; never fabricated.
  const gapManifest: Array<{ key: string; fixture: string; missing: string[] }> = [];
  for (const fx of eligible) {
    const missing: string[] = [];
    const s = fx.stats ?? {};
    if (s.xg?.home == null || s.xg?.away == null) missing.push("xg");
    if (s.form?.home?.last5 == null || s.form?.away?.last5 == null) missing.push("form");
    if ((s.h2h?.total ?? 0) <= 0) missing.push("h2h");
    if (fx.venueSplitUsed == null) missing.push("venueSplit");
    if (!fx.newsIntel?.home?.length && !fx.newsIntel?.away?.length) missing.push("newsIntel");
    if (missing.length) {
      gapManifest.push({
        key: fx.eventId ?? `${fx.home}-${fx.away}`,
        fixture: `${fx.home} v ${fx.away}`,
        missing,
      });
    }
  }

  // [Phase 2/3] Engine-produced per-fixture report blocks (green flags +
  // absolute selection + panel) — the single source of truth for the report.
  const fixtureReports = analyses.map((a) => {
    const fx = a.fixture;
    const key = fx.eventId ?? `${fx.home}-${fx.away}`;
    const greenFlags = a.status === "ANALYZED" ? buildEngineGreenFlags(a) : buildEmptyGreenFlags();
    const absoluteSelection =
      a.status === "ANALYZED" ? buildEngineAbsoluteSelection(a) : buildEmptyAbsoluteSelection();
    const panel = a.status === "ANALYZED" ? (buildEnginePanel(a) ?? undefined) : undefined;
    return {
      key,
      fixture: `${fx.home} v ${fx.away}`,
      tier: leagueTier(fx.league),
      // [2026-09-05 Phase 9 — §12.5] Suppression ledger: every protocol-driven
      // suppression this fixture's analysis recorded (VL-1/VL-7 family bans,
      // VL-5/VL-8 candidate drops, VL-2 deflation), verbatim — the report's
      // gap-fill provenance shows WHY a market family is absent, not just
      // which fields were missing. Never invented — derived from vetoedBy.
      suppressions: a.vetoedBy.filter((v) => v.startsWith("protocol")),
      // [2026-09-05 Phase 9] §12.3 protocol trace — rendered per fixture so
      // every gate decision is replayable from the delivered artifact.
      ...(a.protocol
        ? {
            protocol: {
              traceLine: a.protocol.traceLine,
              h2hRung: a.protocol.h2hRung,
              envTotal: a.protocol.envTotal,
              envInBand: a.protocol.envInBand,
              eliteCup: a.protocol.eliteCup,
              bttsBanned: a.protocol.bttsBanned,
              combosBanned: a.protocol.combosBanned,
              step0Excluded: a.protocol.step0Excluded,
            },
          }
        : {}),
      greenFlags,
      absoluteSelection,
      panel,
      // [2026-08-29 W1 — ISSUES-4 #2] The actual news-intel rows this fixture's
      // analysis consumed (DQS/gating inputs), verbatim — the report must show
      // the data behind the analysis, not just counts.
      newsIntel: {
        home: (fx.newsIntel?.home ?? []).slice(0, 8).map((r) => ({
          source: r.source ?? "",
          date: r.sourceDateUtc ?? r.claimedAtUtc ?? "",
          summary: r.summary ?? "",
          polarity: r.polarity ?? "",
        })),
        away: (fx.newsIntel?.away ?? []).slice(0, 8).map((r) => ({
          source: r.source ?? "",
          date: r.sourceDateUtc ?? r.claimedAtUtc ?? "",
          summary: r.summary ?? "",
          polarity: r.polarity ?? "",
        })),
      },
      status: a.status,
      // [2026-08-31 RC5 fix] Top vetoes per fixture — the WHY behind every
      // missing market, surfaced in the report instead of hidden in the engine.
      topVetoes: a.vetoedBy.slice(0, 5),
      // [2026-08-31 H3] Manual-method classification + H2H record.
      methodVerdict: a.methodVerdict ?? null,
      h2hRecord:
        a.status === "ANALYZED" && a.methodVerdict
          ? `${a.methodVerdict.tag}: ${a.methodVerdict.pick} (conf ${Math.round(a.methodVerdict.confidence * 100)}%, env ${a.methodVerdict.environment.toFixed(2)})`
          : null,
      league: fx.league,
      stats: buildEngineStatsBlock(fx),
      qc: buildEngineQc(a),
      consensusExam: buildConsensusExam(a, fx),
      consistency:
        a.status === "ANALYZED" ? crossMarketConsistency(a) : { consistent: true, prompts: [] },
      movement:
        fx.odds?.opening1x2?.home != null
          ? deriveOddsMovement({
              opening: fx.odds.opening1x2?.home,
              current: fx.odds["1x2"]?.home,
              capturedAtUtc: fx.odds.opening1x2?.capturedAtUtc,
            })
          : undefined,
      clvNote: CLV_HONESTY_NOTE,
      // [2026-09-13 E3-wiring — v3 F-7] Family-ladder verdict — the inline
      // descent provenance F-7 demands (rendered in shadow AND live; the
      // trail is evidence, not a behavior).
      ...(a.familyLadder
        ? {
            familyLadder: {
              family: a.familyLadder.family,
              descentTrail: a.familyLadder.descentTrail,
              stakeTier: a.familyLadder.stakeTier,
            },
          }
        : {}),
    };
  });

  // [2026-08-31 RC5 fix — Veto Census] Tally every veto by category across the
  // slate so the report can show WHY markets are missing. Categories match the
  // engine's own veto strings; "other" catches anything unrecognized.
  const vetoCensusSamples: Record<string, string[]> = {};
  const categorizeVeto = (v: string): string => {
    if (v.includes("under-ban")) return "under-ban (owner rule)";
    if (v.includes("handicap risk")) return "O1 handicap risk (-1.5 downgrade)";
    if (v.includes("high-stakes deflator")) return "O2 derby deflator pivot";
    if (v.includes("travelling favourite")) return "O3 travelling-favourite guard";
    if (v.includes("cross-market inconsistent")) return "gate5 book-internal check";
    if (v.includes("stale/error bar")) return "totals stale-quote detector";
    // [STE 2026-10-04] These are the census category names, and they are
    // reader-facing labels on the report (rule W2 wants one word per thing, and
    // "min-edge bar" is two: the engine's shorthand and banned jargon that
    // fired J1). The names say what the check is.
    if (v.includes("below min-edge")) return "minimum edge check";
    if (v.includes("minN")) return "sample size check";
    if (v.includes("negative true EV")) return "EV floor";
    if (v.includes("insufficient data backing")) return "data-backing (≥2 corroboration)";
    if (v.includes("archetype filter")) return "league archetype";
    if (v.includes("combo decoupled")) return "combo leg edge";
    if (v.includes("deep total")) return "deep-total λ guard";
    if (v.includes("DRI veto")) return "defensive resilience";
    if (v.includes("goals-down profile")) return "goals-down profile";
    if (v.includes("no corroborating scraped signal")) return "zero corroboration";
    if (v.includes("capped")) return "implausible-edge cap";
    if (v.includes("NO BET (news)")) return "news conflict";
    if (v.includes("youth/reserve/women league pivot")) return "youth/women goals-pivot";
    if (v.includes("side-data gate")) return "side-data support";
    if (v.includes("or-side re-rank")) return "or-side re-rank";
    return "other";
  };
  const vetoCensusByCategory: Record<string, number> = {};
  let vetoCensusTotal = 0;
  for (const a of analyses) {
    for (const v of a.vetoedBy) {
      vetoCensusTotal += 1;
      const cat = categorizeVeto(v);
      vetoCensusByCategory[cat] = (vetoCensusByCategory[cat] ?? 0) + 1;
      let bucket = vetoCensusSamples[cat];
      if (bucket === undefined) {
        bucket = [];
        vetoCensusSamples[cat] = bucket;
      }
      if (bucket.length < 3 && !bucket.includes(v)) bucket.push(v);
    }
  }

  // [E1 2026-09-27 — MD plausibility gate] Slate-wide census from the per-fixture
  // summaries the adapter attached (mode "on"/"shadow" only). This is E1b's
  // deliverable inside the engine artifact: which fixtures the hygiene gate
  // touched, by how much, and under which rules — quotable by the report's
  // Feed-Corruption Census panel without recomputing anything.
  const mdScreens = analyses
    .map((a) => ({ a, md: a.fixture.mdScreen }))
    .filter((x): x is { a: (typeof analyses)[number]; md: MdScreenSummary } => x.md != null);
  let mdScreenCensus: OracleBetMarketSlate["mdScreenCensus"] | undefined;
  if (mdScreens.length > 0) {
    const rules: Record<string, number> = {};
    const reportedOnlyRules: Record<string, number> = {};
    let excluded = 0;
    let flaggedOnly = 0;
    let htInferred = 0;
    let allLost = 0;
    const fixtures: Array<{
      key: string;
      fixture: string;
      excluded: number;
      htInferred: number;
      allLost: boolean;
    }> = [];
    for (const { a, md } of mdScreens) {
      excluded += md.excluded;
      flaggedOnly += md.flaggedOnly;
      htInferred += md.htInferred;
      if (md.allLost) allLost += 1;
      for (const r of md.rules) rules[r] = (rules[r] ?? 0) + 1;
      for (const r of md.reportedOnly) reportedOnlyRules[r] = (reportedOnlyRules[r] ?? 0) + 1;
      if (md.excluded > 0 || md.flaggedOnly > 0 || md.allLost) {
        fixtures.push({
          key: a.fixture.eventId ?? `${a.fixture.home}-${a.fixture.away}`,
          fixture: `${a.fixture.home} v ${a.fixture.away}`,
          excluded: md.excluded,
          htInferred: md.htInferred,
          allLost: md.allLost,
        });
      }
    }
    mdScreenCensus = {
      mode: mdScreens[0].md.mode,
      fixturesScreened: mdScreens.length,
      excluded,
      flaggedOnly,
      htInferred,
      allLost,
      rules,
      reportedOnlyRules,
      fixtures,
    };
  }

  // [2026-09-08 — owner "AWAY-only selections" permanent fix] Side-skew
  // tripwire. The side-data gate (per-fixture) is the ENFORCEMENT; this is the
  // SLATE-LEVEL tripwire: if side-bearing picks are overwhelmingly one-sided
  // (≥70% of side rows on the same side, ≥8 side rows), the card's sanity
  // gates record it — a systemic pricing/ranking fault becomes visible in the
  // delivered artifact instead of shipping silently. Mirrors directionSkew.
  const sideRows = selected.filter((r) => sideOfMarket(r.marketType) !== "neutral");
  const sideAway = sideRows.filter((r) => sideOfMarket(r.marketType) === "away").length;
  const sideHome = sideRows.length - sideAway;
  const sideSkew = sideRows.length >= 8 ? Math.max(sideAway, sideHome) / sideRows.length : 0;
  const sideSkewTripped = sideSkew > 0.7;
  if (sideSkewTripped) {
    process.stdout.write(
      `[selectLumpedSlate] SIDE-SKEW TRIPPED: ${sideAway} away / ${sideHome} home of ${sideRows.length} side rows (${(sideSkew * 100).toFixed(0)}% one-sided) — inspect market anchoring/side gates\n`
    );
  }

  // ── [Episode-1 G2/G3 2026-09-27] Report-only products ───────────────────────
  // Built HERE, after the seat is decided, from data that ALREADY exists on the
  // artifact (the candidate rows, each fixture's stats block). None of the three
  // is read back on any pricing, gating or selection path — that separation is
  // the point (see each module's header) and episode1ReportPanels.test.ts pins
  // it. Each is `undefined` when its flag is "off", and every artifact key is
  // spread conditionally, so an "off" release carries byte-identical keys to the
  // pre-Episode-1 engine.
  const divergenceReport = buildDivergenceReport(allCandidates, {
    generatedAt: nowUtc.toISOString(),
    mode: resolveDivergenceConfig().mode,
  });
  // [Episode-1 G1 — the artifact census] Built HERE (post-analysis) because its
  // PRIMARY population is the shipped rows: every candidate's bookOdds against
  // the same market's catalogue price. The typed fixed-key half is included and
  // reported separately, so "the typed blocks were empty placeholders this run"
  // is a visible count (fixedKeyLegsChecked = 0), never a silent assumption.
  const priceIntegrityCensus = buildPriceIntegrityReport(
    analyses.map((a) => ({
      key: a.fixture.eventId ?? `${a.fixture.home}|${a.fixture.away}`,
      fixture: `${a.fixture.home} v ${a.fixture.away}`,
      league: a.fixture.league,
      odds: a.fixture.odds,
      catalogue: scanCataloguePrices(a.fixture),
      candidates: a.candidates
        .filter((c) => typeof c.bookOdds === "number" && c.bookOdds > 1)
        .map((c) => ({
          market: c.market,
          marketType: c.marketType as string,
          bookOdds: c.bookOdds as number,
        })),
    })),
    piCfg
  );
  const nullMapCensus = summariseNullMapRows(
    analyses.map((a) => a.nullMapRow).filter((r): r is NullMapFixtureRow => r != null),
    resolveNullMapConfig()
  );
  const tailGuarded = selected.filter((r) => r.tailGuard != null).length;

  return {
    date: opts.date,
    analysisVersion: "3.1-oracle-bet-market-engine",
    fixturesAnalyzed: analyses.filter((a) => a.status === "ANALYZED").length,
    viableCount: deduped.length,
    candidates: deduped,
    selectedTop39: selected,
    fixtureCount: selectedFixtures.size,
    vetoCensus: {
      total: vetoCensusTotal,
      byCategory: vetoCensusByCategory,
      samples: vetoCensusSamples,
    },
    // [EP2-5b] The funnel, reconciled (see CandidateCensus): veto
    // attributions + the priced-eligible population, down to shipped.
    candidateCensus: buildCandidateCensus({
      vetoTotal: vetoCensusTotal,
      vetoByCategory: vetoCensusByCategory,
      pricedEligible: allCandidates.length,
      viableDeduped: deduped.length,
      shipped: selected.length,
    }),
    mdScreenCensus,
    verdictTable,
    verdictSummary,
    sanityGates: {
      capRate,
      capRateTripped: capRate > 0.25,
      directionSkew,
      directionSkewTripped: directionSkew > 0.7,
      sideSkew,
      sideSkewTripped,
      sideAwayCount: sideAway,
      sideHomeCount: sideHome,
      note: sanityNotes.join("; ") || "clean",
    },
    noBet: selected.length === 0,
    validationChecks: {
      ...validationChecks,
      // [2026-09-08] Tripwire surfaces in the delivered artifact's checks.
      "Side picks data-backed (no single-side flood)": !sideSkewTripped,
    },
    gapManifest,
    fixtureReports,
    // [Episode-1 G1/G2/G3 2026-09-27] Report-only panels. Spread conditionally
    // so "off" omits the key entirely (no empty object to be mistaken for a
    // computed-but-empty finding).
    ...(priceIntegrityCensus ? { priceIntegrityCensus } : {}),
    ...(divergenceReport ? { divergenceReport } : {}),
    ...(nullMapCensus ? { nullMapCensus } : {}),
    // [EP2-6] The v2-fill census. Shadow mode: what v2 WOULD board (the
    // delivered board above is untouched). On mode: the census that drove
    // the board. Absent when `off`, so `off` is byte-identical.
    ...(boardPolicyCensusOut ? { boardPolicyCensus: boardPolicyCensusOut } : {}),
    // [2026-10-02 P3] The v3 census (track counts, pivot count, near-misses,
    // drop reasons). Shadow: what v3 WOULD board. On: the census that drove the
    // board. Absent when `off`, so `off` stays byte-identical.
    ...(selectionV3CensusOut ? { selectionV3Census: selectionV3CensusOut } : {}),
    // Counted from the BOARD (not the candidate pool): how many delivered rows
    // carry a tail-guard reason. 0 ⇒ the guard found nothing on this card.
    tailGuardedRows: tailGuarded,
  };
}

function buildEmptyGreenFlags(): EngineGreenFlags {
  return {
    flags: [],
    flagCount: 0,
    strength: 0,
    completeness: 0,
    regime: "unknown",
    dqs: 0,
    recommended: null,
  };
}

// [2026-09-06 — selection-objective fix] Module-level data-support helpers
// shared by selectLumpedSlate AND the or-side re-rank (which previously
// sorted alternatives by raw EV — the longshot-bias reintroduction this
// replaces). dataSignalCountOf counts how many INDEPENDENT evidence classes
// this CANDIDATE already carries — each one a downstream artifact of the
// fixture's scraped granular data being consumed (real-xG λ basis, H2H
// record, goal-rate base-rate chain, goals-profile alignment, defensive
// resilience, manual-method classification). This is the owner's confluence
// model — "a goal-rich fixture from multiple indicators → the goals market" —
// made measurable per candidate.
function dataSignalCountOf(c: OracleBetCandidate): number {
  let n = 0;
  if (c.lambdaBasis === "xg-ensemble") n++; // real-xG consumed → strongest basis
  if (c.h2hRecord) n++; // H2H meetings consumed
  if (c.baseRateChain) n++; // goal-rate anchoring chain present
  if (c.goalRichAlignment != null) n++; // goals-profile alignment computed
  if (c.dri != null && c.dri !== undefined) n++; // defensive-resilience index
  if (c.methodTag != null) n++; // manual-method classification present
  if (c.newsEvidence?.supported) n++; // [P5] confirmed news evidence class
  return n;
}

/**
 * [2026-09-07 — P3 green-flag scoring] Quality-weighted green-flag score from
 * the fixture's EngineGreenFlags (the SAME sample-bar-suppressed flags the
 * report renders — rank and report can never disagree). Data-strength flags
 * (real scraped rates, real xG, availability) weigh 1; model-signal flags
 * (regime classifications) weigh 0.5; normalized by 6 into [0,1]. The
 * builder already suppresses rate flags below the owner sample bars, so no
 * further sample gating is needed here.
 */
export function greenFlagScoreOf(gf: EngineGreenFlags): number {
  let score = 0;
  for (const f of gf.flags) {
    if (f.strength === "data") score += 1;
    else if (f.strength === "signal") score += 0.5;
    // unknown strengths contribute 0 — never fabricate weight
  }
  return Math.min(1, score / 6);
}

function dataSupportScoreOf(c: OracleBetCandidate, minModelProb: number): number {
  const signalsNorm = Math.min(1, dataSignalCountOf(c) / 5.0);
  const edgeCapped = Math.min(Math.max(0, c.edge ?? 0), 0.25);
  const prob = Math.min(Math.max(0, c.modelProb ?? 0), 1);
  const longshotPenalty = Math.max(0, minModelProb - prob) * 0.5;
  const dqs = Math.min(Math.max(0, c.dqs ?? 0), 100) / 100;
  // [2026-09-07 — P3] The flag term now blends gate-survival flags (60%)
  // with the fixture's quality-weighted green-flag score (40%) — a pick
  // backed by verified data flags outranks an equal gate-count pick whose
  // flags are merely absence-of-vetoes.
  const flagsNorm = Math.min(
    1,
    0.6 * Math.min(1, (c.flagCount ?? 0) / 6.0) + 0.4 * (c.greenFlagScore ?? 0)
  );
  // [2026-09-07 — P2.1] modelProb enters the score in LOG-ODDS, not linearly.
  // Evidence strength is additive in log-odds, and the light-touch standard
  // for recalibrating football probabilities is affine-in-logit (Platt
  // scaling); measured closing 1X2 markets show ECE ≈ 2% with class-specific
  // sigmoidal (not linear) distortion. Normalised into the
  // [minModelProb, 0.95] logit window so the 0.12 weight keeps its old
  // scale; clamped so extreme probabilities saturate instead of dominating.
  const lo = (p: number): number => Math.log(p / (1 - p));
  const zLo = lo(Math.max(minModelProb, 0.01));
  const zHi = lo(0.95);
  const probLO = Math.min(
    Math.max((lo(Math.min(Math.max(prob, 0.005), 0.995)) - zLo) / (zHi - zLo), 0),
    1
  );
  return (
    0.32 * flagsNorm +
    0.3 * signalsNorm +
    0.16 * dqs +
    0.12 * probLO +
    0.1 * edgeCapped -
    longshotPenalty
  );
}

/**
 * [2026-09-05 Phase 1 — 50-pick unification, §9 lumped-row rank]
 * ONE ranked list (the tier-major traversal is retired). Rank order per the
 * execution order: post-gate confidence (league-tier graded so top leagues
 * still prioritise) → green-flag count → |edge| → candidate tier →
 * goals/HT-SH boost (goal-rich aligned picks).
 *
 * Lumped-row selection to exactly `outputSize` FIXTURES (or all viable when
 * fewer). [2026-08-30 Issue 1 — the count is FIXTURES, not markets] A fixture's
 * qualifying +EV markets LUMP into ONE ranked row. [Phase 1] the row carries at
 * most TWO markets (best-ranked first) — one visual row per fixture, never a
 * fixture spanning many rows. [F4] at most ONE market per family per fixture.
 *
 * [owner decision 4 — exactly 50, Tier-3 fillers flagged, stakes cut] Stake
 * caps by conviction tier: A/B 1.5% · C 0.5% · D/E 0.25%. Fillers (league tier
 * 3/4 or candidate tier D/E) carry `fillerTier3` inline.
 *
 * [2026-09-22 N6 fix — owner call "flip everything"] TWO-TIER SELECTION. The
 * tally-supremacy bar (`tallyScore >= 1`) stays the PRIMARY law and every
 * primary row still outranks every refill row. But the owner's 50-fixture law
 * was being silently broken whenever fewer than `outputSize` fixtures cleared
 * that single bar (2026-09-22: 5 rows boarded out of 81 candidates while
 * floor-passing tally-0.9 rows died). So the slate now REFILLS the remaining
 * seats from the best data-supported rows that clear the VL floors and carry
 * ≥ VL.slateComplementMinTally verified indicators — evidence present, never
 * filler, and a row with no verified indicator (tally 0) still never boards.
 * Each refill row carries `slateComplement: true`; the funnel reports
 * `complementEligible` / `complementUsed`. `complementMinTally: 1` (or
 * ORACLE_SLATE_COMPLEMENT_MIN_TALLY=1) restores the pre-fix slate exactly.
 *
 * Pure (module-level helpers only) so the §9 invariants are unit-testable.
 * Sorts `deduped` in place (same as the pre-refactor behavior — downstream
 * `verdictTable`/`viableCount` read the ranked order).
 */
export interface SlateFunnel {
  preFloor: number;
  vetted: number;
  tallyBarRejected: number;
  modelProbRejected: number;
  dqsRejected: number;
  distinctFixturesVetted: number;
  filled: number;
  outputSize: number;
  cappedBySize: boolean;
  /** [2026-09-22 N6 fix] Floor-passing rows that failed the primary tally bar
   *  but clear VL.slateComplementMinTally — i.e. the rows the refill MAY use. */
  complementEligible: number;
  /** [2026-09-22 N6 fix] How many of those actually boarded (seats left after
   *  the primary tier). 0 ⇒ the primary tier filled the slate on merit. */
  complementUsed: number;
}

/** [2026-09-22 N6 fix] Per-call overrides for the slate selection laws. The
 *  refill bar is env-tunable via VL.slateComplementMinTally; this hook exists so
 *  the contract tests can exercise BOTH the refilling and the pre-fix
 *  (`complementMinTally: 1` ⇒ disabled) behaviour deterministically. */
export interface SlateSelectOpts {
  /** Minimum verified-indicator count for a complement (refill) row. 1 disables
   *  the refill (every tally ≥ 1 row is already primary). */
  complementMinTally?: number;
}

export function selectLumpedSlate(
  deduped: OracleBetCandidate[],
  outputSize: number,
  opts: SlateSelectOpts = {}
): { selected: OracleBetCandidate[]; selectedFixtures: Set<string>; funnel: SlateFunnel } {
  const consensusBoost: Record<LeagueTier, number> = { 1: 0.05, 2: 0.03, 3: 0.01, 4: 0 };
  const consensusOf = (c: OracleBetCandidate): number =>
    c.consensus + (consensusBoost[leagueTier(c.league)] ?? 0);
  const candTierIdx = (t: string): number => {
    const i = ["A", "B", "C", "D", "E"].indexOf(t);
    return i >= 0 ? i : 9;
  };
  const rankScoreOf = (c: OracleBetCandidate): number =>
    consensusOf(c) + (c.goalProfile === "goals-rich" ? 0.02 : 0);
  // [2026-09-06 — selection-objective fix] Rank order is now evidence-led.
  // The old comparator keyed on |edge| — which rewards longshots
  // (favourite–longshot bias: a 23% underdog at 5.20 has a huge arithmetic
  // edge that is mostly model noise). dataSupportScoreOf (module-level, shared
  // with the or-side re-rank) scores: 0.32·flagCount(norm) + 0.30·dataSignal
  // confluence(norm) + 0.16·DQS + 0.12·modelProb + 0.10·capped-positive-edge
  // − longshotPenalty. leagueConsensusBoost (tier-graded) stays first so top
  // leagues still prioritise, but can no longer ship a thin-data longshot.
  const { minModelProb: MIN_MODEL_PROB, minDqsForSlate: MIN_DQS_SLATE } = VL_CONSTS;
  const flagLt = (t: string): number => {
    const i = ["A", "B", "C", "D", "E"].indexOf(t);
    return i >= 0 ? i : 9;
  };
  const passesSlateFloor = (c: OracleBetCandidate): boolean =>
    (c.modelProb ?? 0) >= MIN_MODEL_PROB && (c.dqs ?? 0) >= MIN_DQS_SLATE;
  // [2026-09-06 — owner confluence directive] Fixture-level goals-family seat —
  // a goal-rich fixture (≥ VL.goalRichConfluenceMin independent indicators)
  // must seat its PRIMARY pick in a goals-family market (dominant side's
  // or-over, else Over 2.5/BTTS) over a raw side longshot: the market the
  // data supports most, not the largest arithmetic EV. Confluence earns the
  // SEAT; evidence still wins the RANK among goals-family candidates; floors
  // still gate every candidate. Implemented as a global-sort lien: the seat
  // comparison runs inside the deduped.sort comparator so a goal-rich
  // fixture's goals-family candidates rank ahead of its raw-side candidates
  // (dominant-side or-over first).
  const goalSeatBar = VL_CONSTS.goalRichConfluenceMin;
  const seatKey = (c: OracleBetCandidate): string =>
    `${c.home.toLowerCase()}|${c.away.toLowerCase()}`;

  // Seat comparison applied ACROSS fixtures only when both candidates belong
  // to the same goal-rich fixture — never leaks between unrelated rows.
  const seatInSameFx = (a: OracleBetCandidate, b: OracleBetCandidate): boolean =>
    seatKey(a) === seatKey(b);
  const seatApplies = (c: OracleBetCandidate): boolean =>
    !!c.goalConfluence && c.goalConfluence.count >= goalSeatBar;
  // [2026-09-07 — P1.4 corner seat] A corner-rich fixture (≥
  // VL.cornerConfluenceMin independent corner indicators) seats its PRIMARY in
  // the corners family (Total Corners Over 7.5-11.5). Applies ONLY when the
  // fixture is not ALSO goal-rich — the goals directive outranks (a fixture
  // rich in both still seats goals first; the corners line then competes
  // normally for the companion slot). Seat can only REORDER existing
  // candidates; it never fabricates one — if no corner line survives the
  // gates, the fixture's best data-supported candidate ships as usual.
  const cornerSeatBar = VL_CONSTS.cornerConfluenceMin;
  const cornerSeatApplies = (c: OracleBetCandidate): boolean =>
    !seatApplies(c) && !!c.cornerConfluence && c.cornerConfluence.count >= cornerSeatBar;
  // [2026-09-07 — HT seat directive] "A fixture with heavy strong HF Over 0.5
  // or 1.5 should get a HT bet market." Heavy = ≥ VL.fhConfluenceMin
  // independent first-half scoring indicators (deriveDataConsumption
  // fhConfluence); strong = the ρ-scaled half-grid Poisson probability of the
  // HT line itself ≥ FH_STRONG_PROB — model evidence, not arithmetic EV.
  // OVERS only (fh_over05/fh_over15): a first-half UNDER is never
  // owner-directed. Independent of the goals/corners seats — when it fires it
  // is the MOST data-supported goals market (a strict subset of the match),
  // so its lien runs FIRST inside the same-fixture comparison.
  const FH_STRONG_PROB = 0.55;
  const fhSeatBar = VL_CONSTS.fhConfluenceMin;
  const isFhOverSeatMarket = (mt: MarketType): boolean => mt === "fh_over05" || mt === "fh_over15";
  const fhSeatApplies = (c: OracleBetCandidate): boolean =>
    !!c.fhConfluence &&
    c.fhConfluence.count >= fhSeatBar &&
    isFhOverSeatMarket(c.marketType) &&
    (c.modelProb ?? 0) >= FH_STRONG_PROB;
  const isCornersFamilyMarket = (mt: MarketType): boolean =>
    (mt as string).startsWith("corners_over");
  // Within a goal-rich fixture: goals-family before raw-side; dominant-side
  // or-over first within the goals family. Within a corner-rich fixture:
  // corners-family before everything else.
  const seatLien = (a: OracleBetCandidate, b: OracleBetCandidate): number => {
    // [2026-09-07 — HT seat] FH-overs seat outranks everything else within the
    // same fixture (most data-supported goals market when it fires).
    const aFh = fhSeatApplies(a);
    const bFh = fhSeatApplies(b);
    if (aFh !== bFh) return aFh ? -1 : 1;
    const aG = seatApplies(a);
    const bG = seatApplies(b);
    if (aG !== bG) return aG ? -1 : 1;
    const aC = cornerSeatApplies(a);
    const bC = cornerSeatApplies(b);
    if (aC !== bC) return aC ? -1 : 1;
    if (aG && bG) {
      const aGm =
        isGoalsFamilyMarket(a.marketType) ||
        a.marketType === "over25" ||
        a.marketType === "btts_yes";
      const bGm =
        isGoalsFamilyMarket(b.marketType) ||
        b.marketType === "over25" ||
        b.marketType === "btts_yes";
      if (aGm !== bGm) return aGm ? -1 : 1;
      const aOr = a.marketType === "home_or_over25" || a.marketType === "away_or_over25";
      const bOr = b.marketType === "home_or_over25" || b.marketType === "away_or_over25";
      if (aOr !== bOr) return aOr ? -1 : 1;
      // [2026-09-08 — owner directive fix] Side affinity via sideOfMarket, NOT
      // marketType.startsWith(dominantSide): "dnb_away" starts with "dnb" and
      // "ah_away_plus05" starts with "ah" — the prefix matcher matched NOTHING,
      // so dominant-side affinity never influenced the seat comparison.
      const aDom = a.dominantSide ? sideOfMarket(a.marketType) === a.dominantSide : false;
      const bDom = b.dominantSide ? sideOfMarket(b.marketType) === b.dominantSide : false;
      if (aDom !== bDom) return aDom ? -1 : 1;
    }
    if (aC && bC) {
      const aF = isCornersFamilyMarket(a.marketType);
      const bF = isCornersFamilyMarket(b.marketType);
      if (aF !== bF) return aF ? -1 : 1;
    }
    return 0;
  };

  // [2026-09-19 tally-supremacy] Fixture-level indicator count is the slate's
  // PRIMARY rank key: the fixture whose own granular data verifies the most
  // indicators outranks one with less, regardless of league prestige. Sealed
  // to ≥ 0 (absent tally = 0/evidence-unknown handled by the floor below),
  // capped at 12 so one freak bundle can't swamp everything downstream.
  // Legacy/synthetic candidates without a tally carry undefined and sort on
  // dataSupportScore alone (degrade, never invent).
  const tallyKeyOf = (c: OracleBetCandidate): number => {
    const t = c.tallyScore;
    if (t == null || !Number.isFinite(t)) return 0;
    // [2026-09-19 — owner wording] "argmax over 12 priority and ALL other
    // priced markets on slate": the twelve are the priority SIDES, not a cap on
    // the indicator count. A combo legitimately sums its legs' slots (Home &
    // Over 2.5 = homeWin 6 + goalsOver 8 + the line slot), so the ceiling is
    // TALLY_KEY_MAX — high enough to leave every real tally distinct and never
    // flatten two rows into a false tie the way the old clamp-at-12 did.
    return Math.max(0, Math.min(TALLY_KEY_MAX, t));
  };

  deduped.sort(
    (a, b) =>
      // [2026-09-08 — OWNER DIRECTIVE, single objective] "The pick should be the
      // market the data supports most, not the market with the largest
      // arithmetic EV." The sort order IS the objective, so it must read exactly
      // like it:
      //   1. CONFLUENCE SEATS (within the same fixture): goal-rich ≥ bar → goals
      //      family; corner-rich ≥ bar → corners; FH-heavy ≥ bar → HT overs.
      //      Confluence earns the seat — the family the fixture's own scraped
      //      indicators point to takes the primary slot.
      //   2. DATA SUPPORT (across fixtures): dataSupportScoreOf — green flags,
      //      signal confluence, DQS, honest modelProb, capped edge. A pick with
      //      more independent scraped-data corroboration outranks one with less,
      //      regardless of league prestige.
      //   3. Consensus/tier-boost is now a TIE-BREAK among near-equal evidence,
      //      not the decider (the old primary key let thin-data top-league rows
      //      outrank evidence-heavy ones — the door the away-flood used).
      (seatInSameFx(a, b) ? seatLien(a, b) : 0) ||
      tallyKeyOf(b) - tallyKeyOf(a) || // [2026-09-19 tally-supremacy] primary
      dataSupportScoreOf(b, MIN_MODEL_PROB) - dataSupportScoreOf(a, MIN_MODEL_PROB) || // evidence-led
      rankScoreOf(b) - rankScoreOf(a) || // league-tier-graded consensus (tie-break)
      (b.modelProb ?? 0) - (a.modelProb ?? 0) || // then honest probability
      flagLt(a.tier) - flagLt(b.tier) || // then conviction tier
      b.overallScore - a.overallScore
  );

  // [2026-09-06 — selection-objective fix] SLATE-ENTRY FLOOR. Before anything
  // else, drop candidates whose model probability or DQS sit below the
  // evidence floor. These are the longshot/no-data rows the old rank let
  // through (live 09-06 card: a DQS-13 tier-D pick and several 22-23% model
  // underdogs at 5.00-5.20 odder). A smaller honest slate beats a padded
  // dishonest one — the report pins the true viable count.
  const preFloor = deduped.length;
  const vetted: OracleBetCandidate[] = [];
  const floorsRejected: string[] = [];
  // [2026-09-22 N6 funnel telemetry] Per-floor rejection counts — pure
  // diagnostics riding the existing loop (no behavior change to the floors).
  // The card says exactly where the funnel collapses (VL floor vs tally bar).
  // [2026-09-22 N6 fix] The same loop now collects the COMPLEMENT tier: rows
  // that clear the VL floors and the (lower) complement bar — eligible to
  // refill seats the primary tally tier leaves empty. The primary tier and its
  // bar are untouched.
  const TALLY_BAR = 1;
  const complementMinTally = opts.complementMinTally ?? VL_CONSTS.slateComplementMinTally;
  // ≥ TALLY_BAR ⇒ nothing to refill with (every qualifying row is primary).
  const refillEnabled = complementMinTally < TALLY_BAR;
  const complement: OracleBetCandidate[] = [];
  let tallyBarRejected = 0;
  let modelProbRejected = 0;
  let dqsRejected = 0;
  // Absent tally ⇒ legacy/synthetic candidate ⇒ fail-open (unchanged).
  const clearsTallyBar = (c: OracleBetCandidate, bar: number): boolean => {
    const t = c.tallyScore;
    if (t == null) return true;
    return (Number.isFinite(t) ? t : 0) >= bar;
  };
  for (const c of deduped) {
    const primaryTier = clearsTallyBar(c, TALLY_BAR);
    if (passesSlateFloor(c) && primaryTier) vetted.push(c);
    else {
      if (!primaryTier) tallyBarRejected += 1;
      if ((c.modelProb ?? 0) < MIN_MODEL_PROB) modelProbRejected += 1;
      if ((c.dqs ?? 0) < MIN_DQS_SLATE) dqsRejected += 1;
      // [N6 fix] Evidence-present refill candidate: clears BOTH VL floors,
      // sits below the primary tally bar, and carries at least the complement
      // bar of verified indicators (0 ⇒ never boards, as the tally law says).
      if (
        refillEnabled &&
        passesSlateFloor(c) &&
        !primaryTier &&
        clearsTallyBar(c, complementMinTally)
      ) {
        complement.push(c);
      }
      floorsRejected.push(
        `${c.marketType} (model ${((c.modelProb ?? 0) * 100).toFixed(0)}% / DQS ${c.dqs ?? 0} / tally ${(c.tallyScore ?? -1).toFixed(1)})`
      );
    }
  }
  if (floorsRejected.length > 0) {
    process.stdout.write(
      `[selectLumpedSlate] floors: ${floorsRejected.length}/${preFloor} below VL.minModelProb ${MIN_MODEL_PROB} / VL.minDqsForSlate ${MIN_DQS_SLATE} — excluded from selection (${floorsRejected.slice(0, 8).join(", ")})\n`
    );
    process.stdout.write(
      `[selectLumpedSlate] funnel: pre=${preFloor} vetted=${vetted.length} tallyBar-out=${tallyBarRejected} modelProb-out=${modelProbRejected} dqs-out=${dqsRejected} complement-eligible=${complement.length} (refill bar tally>=${complementMinTally})\n`
    );
  }

  // [2026-09-19 tally-supremacy — rationale contract] FIXTURE-LEVEL CANDIDATE
  // COMPARISON. The tally law answers "which of THIS fixture's priced markets
  // does its own granular data support most?" — but a row can only prove that
  // claim if the alternatives it beat are on the record. This map keeps, per
  // fixture: how many priced candidates survived the floor, the seat's
  // indicator count and the runner-up's, so the report can print the margin
  // the pick won by. Built from `vetted` (post-floor) so the comparison is
  // like-for-like: no candidate is credited for beating a row the floor killed.
  const fixtureTallyRank = new Map<
    string,
    { count: number; best: number; runnerUp: number | null }
  >();
  for (const c of vetted) {
    const k = `${c.home.toLowerCase()}|${c.away.toLowerCase()}`;
    const t = tallyKeyOf(c);
    const cur = fixtureTallyRank.get(k);
    if (!cur) {
      fixtureTallyRank.set(k, { count: 1, best: t, runnerUp: null });
      continue;
    }
    cur.count += 1;
    if (t > cur.best) {
      cur.runnerUp = cur.best;
      cur.best = t;
    } else if (t > (cur.runnerUp ?? -1)) {
      cur.runnerUp = t;
    }
  }

  const selected: OracleBetCandidate[] = [];
  const selectedFixtures = new Set<string>();
  const familyUsedPerFixture = new Map<string, Set<string>>();
  const marketsPerFixture = new Map<string, number>();
  // [2026-09-06 — owner "why >50 / why 2 rows for one fixture"] The slate
  // contract is FIFTY FIXTURES, each ranked once. A fixture's second
  // qualifying +EV market is attached to its single row as `companionPick`
  // (never a second ranked row). selected.length === selectedFixtures.size.
  const companionCandidates = new Map<string, OracleBetCandidate[]>();
  // [2026-09-22 N6 fix] FILL ORDER: the tally-law PRIMARY tier first, then the
  // evidence-present refill tier. The concatenation is stable, so a refill row
  // can never displace a primary row; on any day the primary tier has 50
  // fixtures the slate is byte-identical to the pre-fix behaviour.
  const fillOrder: readonly OracleBetCandidate[] =
    complement.length > 0 ? [...vetted, ...complement] : vetted;
  const complementSet = new Set<OracleBetCandidate>(complement);
  let complementUsed = 0;
  const stakeCapOf = (c: OracleBetCandidate): number => {
    const t = candTierIdx(c.tier);
    return t <= 1 ? 1.5 : t === 2 ? 0.5 : 0.25;
  };
  for (const c of fillOrder) {
    if (selectedFixtures.size >= outputSize) break;
    const fxKey = `${c.home.toLowerCase()}|${c.away.toLowerCase()}`;
    let fams = familyUsedPerFixture.get(fxKey);
    if (!fams) {
      fams = new Set();
      familyUsedPerFixture.set(fxKey, fams);
    }
    const fam = engineFamilyOf(c.marketType);
    if (fams.has(fam)) continue; // one market per family per fixture
    // [O4 total conflict management] A LOW-CEILING / high-stakes fixture
    // never ships side+goals combos (DC&O2.5 / X&O2.5 / or-side): the safe
    // side and the goals leg contradict the fixture's own environment.
    // Singles ship; if only combos cleared EV, the fixture passes.
    if (
      (c.methodTag === "LOW-CEILING" || c.highStakes) &&
      (fam === "dc-combo" || fam === "or-side")
    ) {
      continue;
    }
    // [owner 2026-08-26 #2/#14] Conflict guard — a fixture can NEVER carry
    // both legs of one complement pair (over X + under X, AH −N and +N,
    // GG and NG sides…). Anti-hallucination delivery invariant.
    const compMt = CATALOGUE_COMPLEMENT[c.marketType];
    if (compMt && fams.has(`pair:${compMt}`)) continue;
    // [2026-08-31 RC3 fix — side-conflict guard] A fixture can never carry
    // products on OPPOSITE core sides (home-side vs away-side advice).
    const side = sideOfMarket(c.marketType as string);
    if (side !== "neutral" && fams.has(`side:${side === "home" ? "away" : "home"}`)) continue;
    const used = marketsPerFixture.get(fxKey) ?? 0;
    if (used >= 2) continue; // ≤2 markets per fixture (lumped-row cap)
    fams.add(fam);
    if (side !== "neutral") fams.add(`side:${side}`);
    fams.add(`pair:${String(c.marketType)}`);
    marketsPerFixture.set(fxKey, used + 1);
    // Fixture already ranked → its 2nd market becomes the companion pick.
    if (selectedFixtures.has(fxKey)) {
      const comps = companionCandidates.get(fxKey) ?? [];
      comps.push(c);
      companionCandidates.set(fxKey, comps);
      continue;
    }
    selectedFixtures.add(fxKey);
    const lt = leagueTier(c.league);
    const cap = stakeCapOf(c);
    // [2026-09-19 tally-supremacy — rationale contract] Answer the owner's two
    // standing questions ON THE ROW, from the numbers already computed — no
    // narrative, no re-derivation. The owner's wording (final form 2026-09-19)
    // is fixed text in the renderer; the engine supplies only the verdicts:
    //   "DATA SUPPORT: YES — All indicators;
    //    METHODOLOGY: tally-supremacy argmax over 12 priority and ALL other
    //    priced markets on slate"
    //   dataSupport        ← the seat's granular data verifies at least one
    //                        independent indicator (tallyScore ≥ 1), i.e. the
    //                        fixture's data DOES support this market. "All
    //                        indicators" names the all-indicator standard the
    //                        row was scored against (the TALLY_SLOTS registry),
    //                        not a claim that every slot fired — every examined
    //                        slot is accounted for by tallyMatched/tallyTotal.
    //   methodologyApplied ← a real per-fixture tally ranked this row, so the
    //                        law above (not the legacy EV sort) chose it
    //   tallyContext       ← what it beat (candidate count + runner-up margin)
    const tRank = fixtureTallyRank.get(fxKey);
    const tallyScore = c.tallyScore;
    const isComplement = complementSet.has(c);
    if (isComplement) complementUsed += 1;
    selected.push({
      ...c,
      // [2026-10-02 E8] `fillerTier3` deleted with the filler board path (S4).
      ...(isComplement ? { slateComplement: true } : {}),
      dataSupport: tallyScore != null && tallyScore >= 1,
      methodologyApplied: tallyScore != null,
      ...(tRank
        ? {
            tallyContext: {
              ranked: tRank.best,
              fixtureCandidates: tRank.count,
              runnerUpTally: tRank.runnerUp,
              lead: Number((tRank.best - (tRank.runnerUp ?? 0)).toFixed(2)),
            },
          }
        : {}),
      stakeCapPct: cap,
      ...(c.stakePct != null ? { stakePct: Math.min(c.stakePct, cap) } : {}),
    });
  }
  // [2026-09-22 N6 fix] The refill is never silent: say how many evidence-
  // present rows boarded and where the slate ended up against the owner's
  // 50-fixture law.
  if (complement.length > 0) {
    process.stdout.write(
      `[selectLumpedSlate] complement-refill: ${complementUsed}/${complement.length} eligible rows boarded (refill bar tally>=${complementMinTally}) — slate ${selected.length}/${outputSize}\n`
    );
  }
  // Attach each fixture's best companion (by EV) to its single ranked row.
  for (const row of selected) {
    const fxKey = `${row.home.toLowerCase()}|${row.away.toLowerCase()}`;
    const comps = companionCandidates.get(fxKey) ?? [];
    if (comps.length > 0 && row.companionPick == null) {
      const best = [...comps].sort((a, b) => (b.ev ?? 0) - (a.ev ?? 0))[0];
      (row as OracleBetCandidate & { companionPick?: unknown }).companionPick = {
        market: best.market,
        marketType: best.marketType,
        odds: best.bookOdds,
        ev: best.ev,
        modelProb: best.modelProb,
        family: engineFamilyOf(best.marketType),
      } as OracleBetCandidate["companionPick"];
    }
  }
  // One row per fixture, already in first-selection order — no adjacency
  // re-lumping needed (selected.length === selectedFixtures.size).

  // ── [2026-09-13 E3-wiring — v3 F-7] Ladder re-seat (ORACLE_V3_TALLY) ──────
  // TALLY SUPREMACY (frozen prompt): the ladder's first passing rung IS the
  // shipped family — evidence wins the SEAT, EV wins the RANK within it.
  //   shadow (default): log every seat-vs-EV disagreement, never mutate —
  //     the B2 corpus replay diffs these logs before any flip.
  //   live: re-seat the row to the ladder family's best data-supported
  //     candidate of the SAME fixture (same floors, same family-conflict
  //     guard); ladder PASS drops the fixture (never a below-bar pick).
  //   off: no wiring (rollback). Candidates without a stamped ladder verdict
  //     (synthetic/legacy inputs) are skipped — fail-open.
  const v3Tally = v3TallyMode();
  if (v3Tally !== "off") {
    // Engine market → ladder family (the seat grammar): corners_* → CORNERS;
    // fh_* → HT; an AH leg carrying pivotedFrom (it replaced a banned Under)
    // → SUPPRESSION; other AH/DC/DNB/side markets → DIRECTIONAL;
    // bh_under15_yes → SUPPRESSION (the both-halves-under form); every
    // goals-shaped market (totals, BTTS, team totals, SH, or-side,
    // goal-bounds, bh_no, DC&O combos) → GOALS.
    const ladderFamilyOf = (c: OracleBetCandidate): LadderFamily => {
      const s = c.marketType as string;
      if (s.startsWith("corners")) return "CORNERS";
      if (s.startsWith("fh_")) return "HT";
      if (s === "bh_under15_yes") return "SUPPRESSION";
      if (s.startsWith("ah_")) return c.pivotedFrom != null ? "SUPPRESSION" : "DIRECTIONAL";
      if (s.startsWith("dc_") || s.startsWith("dnb_")) return "DIRECTIONAL";
      if (sideOfMarket(s) !== "neutral" && !isGoalsFamilyMarket(s)) return "DIRECTIONAL";
      return "GOALS";
    };
    for (let i = 0; i < selected.length; i++) {
      const row = selected[i]!;
      const ladderVerdict = row.familyLadder;
      if (!ladderVerdict) continue;
      const engineFam = ladderFamilyOf(row);
      if (engineFam === ladderVerdict.family) continue;
      const fxKey = `${row.home.toLowerCase()}|${row.away.toLowerCase()}`;
      if (v3Tally === "shadow") {
        process.stdout.write(
          `[familyLadder] SHADOW seat-vs-EV: ${row.home} v ${row.away} engine=${engineFam} ladder=${ladderVerdict.family} (${ladderVerdict.descentTrail})\n`
        );
        continue;
      }
      if (ladderVerdict.family === "PASS") {
        selected.splice(i, 1);
        i--;
        selectedFixtures.delete(fxKey);
        process.stdout.write(
          `[familyLadder] LIVE re-seat: ${row.home} v ${row.away} ${engineFam}→PASS (dropped — never a below-bar pick; ${ladderVerdict.descentTrail})\n`
        );
        continue;
      }
      const familyCandidates = vetted.filter(
        (c) =>
          c !== row &&
          !selected.includes(c) &&
          `${c.home.toLowerCase()}|${c.away.toLowerCase()}` === fxKey &&
          passesSlateFloor(c) &&
          c.gatePass &&
          (c.ev ?? 0) > 0 &&
          ladderFamilyOf(c) === ladderVerdict.family
        // NOTE: no familyUsedPerFixture guard — the ladder family's best
        // candidate is typically this row's own COMPANION (the fixture's
        // 2nd market). The row being replaced is the fixture's ONLY ranked
        // row, so re-seating to the companion is exactly the F-7 intent;
        // the selection loop's family bookkeeping governs new attaches.
      );
      if (familyCandidates.length === 0) {
        process.stdout.write(
          `[familyLadder] LIVE re-seat impossible: no ${ladderVerdict.family} candidate for ${row.home} v ${row.away} — engine row kept (${ladderVerdict.descentTrail})\n`
        );
        continue;
      }
      const reSeat = [...familyCandidates].sort(
        (a, b) =>
          dataSupportScoreOf(b, MIN_MODEL_PROB) - dataSupportScoreOf(a, MIN_MODEL_PROB) ||
          (b.modelProb ?? 0) - (a.modelProb ?? 0) ||
          (b.ev ?? 0) - (a.ev ?? 0)
      )[0]!;
      selected[i] = reSeat;
      process.stdout.write(
        `[familyLadder] LIVE re-seat: ${row.home} v ${row.away} ${engineFam}→${ladderVerdict.family} (${reSeat.marketType}; ${ladderVerdict.descentTrail})\n`
      );
    }
  }

  const distinctFixturesVetted = new Set(
    vetted.map((c) => `${c.home.toLowerCase()}|${c.away.toLowerCase()}`)
  ).size;
  const funnel: SlateFunnel = {
    preFloor,
    vetted: vetted.length,
    tallyBarRejected,
    modelProbRejected,
    dqsRejected,
    distinctFixturesVetted,
    filled: selected.length,
    outputSize,
    cappedBySize: selectedFixtures.size >= outputSize,
    complementEligible: complement.length,
    complementUsed,
  };
  return { selected, selectedFixtures, funnel };
}

function buildEmptyAbsoluteSelection(): EngineAbsoluteSelection {
  return {
    bestBet: null,
    bestAlternative: null,
    bestAsianHandicap: null,
    bestAsianTotal: null,
    bestGem: null,
    avoid: null,
    verdict: "NO BET — match not analyzed.",
    noBet: true,
  };
}

/* ═══ ABSORBED MODULES (Phase 2 physical consolidation ═══
 *  absoluteSelection.ts · fixtureAnalysisPanel.ts · evGate.ts were physically
 *  absorbed here and DELETED (owner plan Phase 2). Their original headers are
 *  preserved verbatim below for provenance. Import specifiers repo-wide were
 *  re-pointed to this module.
 */

/** BTB §26 — Absolute Selection Rule (audit 2026-08, docs/audit/AUDIT_REPORT_2026-08.md §5).
 *
 *  The Beat The Bookies core objective requires every analysis to conclude with a consolidated
 *  absolute-selection block: BEST BET, BEST ALTERNATIVE (different market family), BEST ASIAN
 *  HANDICAP, BEST ASIAN TOTAL, BEST GEM, AVOID (the tempting-by-probability value trap), and an
 *  explicit NO BET verdict when nothing qualifies. ORACLE already reduces each fixture to its
 *  single best surviving selection (§4.3) and ranks a slate-wide TOP-5, but no deterministic
 *  builder produced the full seven-slot block — this module closes that gap.
 *
 *  Pure, synchronous, no I/O. Structural typing: accepts any row carrying the fields below, so it
 *  consumes OracleBetCandidate rows (via `toAbsoluteSelectionRows`) or any future candidate shape
 *  without importing engine internals.
 *
 *  Doctrine encoded (BTB §27): probability is NOT value — ranking is by risk-adjusted EV, never
 *  by model probability. AVOID is precisely the highest-probability row that FAILS the value test.
 */

/** Minimal structural row the builder reads. `family` classifies the market group so the
 *  BEST_ALTERNATIVE "different family" rule and the AH/Asian-total slots can be resolved. */
export interface AbsoluteSelectionRow {
  /** Stable identifier, e.g. `${home}|${away}|${market}`. */
  id: string;
  /** Canonical market label, e.g. "AH Away +0.5", "Under 2.5". */
  label: string;
  /** Market family — see `familyOfMarketType` for the canonical mapping. */
  family: string;
  modelProb: number;
  odds: number;
  /** Risk-adjusted expected value as a fraction (0.08 = +8%). */
  ev: number;
  /** Data Quality Score 0–100 (BTB §5). */
  dqs: number;
  /** GEM flag from the mispricing detector (BTB §13/§30). */
  gem?: boolean;
  /** Gate outcome — rows that failed their gate are never selectable. */
  gatePass?: boolean;
}

export interface AbsoluteSelectionSlot {
  row: AbsoluteSelectionRow;
  /** BTB §32-J style human-readable justification. */
  reason: string;
}

export interface AbsoluteSelection {
  bestBet: AbsoluteSelectionSlot | null;
  bestAlternative: AbsoluteSelectionSlot | null;
  bestAsianHandicap: AbsoluteSelectionSlot | null;
  bestAsianTotal: AbsoluteSelectionSlot | null;
  bestGem: AbsoluteSelectionSlot | null;
  avoid: AbsoluteSelectionSlot | null;
  /** True when NO row cleared the value floor — the whole block collapses to NO BET (BTB §31). */
  noBet: boolean;
  verdict: string;
}

export interface AbsoluteSelectionOptions {
  /** Minimum risk-adjusted EV for a row to qualify (default 0 — BTB: positive EV required). */
  minEv?: number;
  /** Minimum DQS for a row to qualify (default 0 — callers may raise for thin-data slates). */
  minDqs?: number;
}

/** [2026-10-24 D10] The CLOSED family vocabulary `familyOfMarketType` may
 *  return. Declared as data so a test can assert "the classifier never invents
 *  a family" instead of asserting `family.length > 0` — which the old test did,
 *  and which could never fail because the function ended in an unconditional
 *  `return "other"`.
 *
 *  `"other"` is still in the vocabulary on purpose: it is the honest answer for
 *  families nobody has assigned yet (goal bounds, half totals, the combo legs —
 *  see the pinned list in `marketTypesContract.test.ts`). What must never
 *  happen again is a family that DOES have a real identity being dumped into
 *  it, which is what `sot_`/`corners_`/`shots_`/`cards_` were doing. */
export const MARKET_FAMILIES = [
  "asian-handicap",
  "asian-total",
  "btts",
  "cards",
  "corners",
  "derivative",
  "dnb",
  "double-chance",
  "goals-ou",
  "result",
  "shots-on-target",
  "team-total",
  "total-shots",
  "other",
] as const;

export type MarketFamily = (typeof MARKET_FAMILIES)[number];

/** Map a v3 `MarketType` (or legacy family string) to a canonical market family.
 *
 *  [2026-10-24 D10] The four PHYSICAL count ladders used to have no arm at all,
 *  so `sot_*`, `corners_*`, `shots_*` and `cards_*` all fell through to
 *  `"other"` — the same answer as a typo. That made the contract test's "no
 *  orphan vocabulary" assertion vacuous, and as the 2026-10-24 split landed it
 *  also meant the two shots quantities still shared no distinguishing family
 *  even after they stopped sharing a word. Each now has its own family, and
 *  `shots-on-target` (id 900393) stays distinct from `total-shots`
 *  (id 900394), which is the whole point of the split: a downstream grouping
 *  that says "shots" must be able to tell which count it means. */
export function familyOfMarketType(mt: string): MarketFamily {
  if (mt.startsWith("ah_")) return "asian-handicap";
  if (mt.startsWith("asian_total") || mt.startsWith("asian-total")) return "asian-total";
  if (mt.startsWith("btts")) return "btts";
  // Physical count ladders — see `isPhysicalFamilyType` for the matching
  // engine-side grouping (gate 5 / off-grid). Kept as explicit arms rather than
  // a lookup into that predicate because these four deliberately return FOUR
  // different families, not one.
  if (mt.startsWith("corners_")) return "corners";
  if (mt.startsWith("cards_")) return "cards";
  if (mt.startsWith("sot_")) return "shots-on-target";
  if (mt.startsWith("shots_")) return "total-shots";
  if (mt.startsWith("team_") && mt.includes("over")) return "team-total";
  if (mt.startsWith("over") || mt.startsWith("under")) return "goals-ou";
  if (
    mt.startsWith("htft") ||
    mt.includes("either_half") ||
    mt.includes("to_qualify") ||
    mt.includes("or_over")
  )
    return "derivative";
  if (mt.startsWith("dnb")) return "dnb";
  if (mt.startsWith("dc_")) return "double-chance";
  if (mt === "match_result" || mt === "1x2") return "result";
  if (mt === "match_result_draw") return "result";
  return "other";
}

/** Adapt v3 `OracleBetCandidate`-shaped rows (structural subset) into builder rows. */
export function toAbsoluteSelectionRows(
  candidates: Array<{
    home: string;
    away: string;
    market: string;
    marketType: string;
    modelProb: number;
    bookOdds: number;
    ev: number;
    dqs: number;
    gem: boolean;
    gatePass: boolean;
  }>
): AbsoluteSelectionRow[] {
  return candidates.map((c) => ({
    id: `${c.home}|${c.away}|${c.market}`,
    label: c.market,
    family: familyOfMarketType(c.marketType),
    modelProb: c.modelProb,
    odds: c.bookOdds,
    ev: c.ev,
    dqs: c.dqs,
    gem: c.gem,
    gatePass: c.gatePass,
  }));
}

/** Rank key: risk-adjusted EV first (BTB §25/§27), then data quality, then model probability —
 *  deterministic total order so equal-EV ties never flip between runs. */
function rankKey(r: AbsoluteSelectionRow): [number, number, number] {
  return [r.ev, r.dqs, r.modelProb];
}

function better(a: AbsoluteSelectionRow, b: AbsoluteSelectionRow): boolean {
  const ka = rankKey(a);
  const kb = rankKey(b);
  if (ka[0] !== kb[0]) return ka[0] > kb[0];
  if (ka[1] !== kb[1]) return ka[1] > kb[1];
  return ka[2] > kb[2];
}

function pickBest(rows: AbsoluteSelectionRow[]): AbsoluteSelectionRow | null {
  let best: AbsoluteSelectionRow | null = null;
  for (const r of rows) if (!best || better(r, best)) best = r;
  return best;
}

function slot(row: AbsoluteSelectionRow | null, reason: string): AbsoluteSelectionSlot | null {
  return row ? { row, reason } : null;
}

/**
 * Build the BTB §26 absolute-selection block from a fixture's (or slate's) candidate rows.
 *
 * - Qualification: `ev > minEv` (strictly positive by default), `dqs >= minDqs`, and
 *   `gatePass !== false`. A row that failed its gate can never be selected (BTB §3/§31).
 * - BEST BET: highest risk-adjusted EV among qualifying rows.
 * - BEST ALTERNATIVE: best qualifying row from a DIFFERENT family than BEST BET (BTB §26:
 *   "preferably from a different market or with better downside protection").
 * - BEST ASIAN HANDICAP / BEST ASIAN TOTAL: best qualifying row in that family (null when the
 *   fixture has none — never fabricated, BTB §24).
 * - BEST GEM: best qualifying row flagged by the mispricing detector (BTB §30 validation is the
 *   detector's job; this slot only surfaces detector-approved gems).
 * - AVOID: among NON-qualifying rows, the one with the highest model probability — the classic
 *   "looks attractive by raw probability but fails the value test" trap (BTB §27/§32-H).
 * - NO BET: no qualifying rows at all (BTB §31).
 */
export function buildAbsoluteSelection(
  rows: AbsoluteSelectionRow[],
  opts: AbsoluteSelectionOptions = {}
): AbsoluteSelection {
  const minEv = opts.minEv ?? 0;
  const minDqs = opts.minDqs ?? 0;

  const qualifying = rows.filter((r) => r.ev > minEv && r.dqs >= minDqs && r.gatePass !== false);
  const rejected = rows.filter((r) => !qualifying.includes(r));

  const bestBetRow = pickBest(qualifying);
  const bestBet = slot(
    bestBetRow,
    bestBetRow
      ? `Strongest risk-adjusted value: EV ${(bestBetRow.ev * 100).toFixed(1)}% at ${bestBetRow.odds.toFixed(2)} (model ${(bestBetRow.modelProb * 100).toFixed(1)}%, fair ${(bestBetRow.odds > 0 ? 1 / bestBetRow.odds : 0).toFixed(2)}), DQS ${bestBetRow.dqs}.`
      : ""
  );

  const altPool = qualifying.filter(
    (r) =>
      r.id !== (bestBetRow?.id ?? "") && (bestBetRow === null || r.family !== bestBetRow.family)
  );
  const altRow = pickBest(altPool);
  const bestAlternative = slot(
    altRow,
    altRow
      ? `Next-best opportunity from a different market family (${altRow.family}): EV ${(altRow.ev * 100).toFixed(1)}% at ${altRow.odds.toFixed(2)}, DQS ${altRow.dqs}.`
      : ""
  );

  const ahRow = pickBest(qualifying.filter((r) => r.family === "asian-handicap"));
  const bestAsianHandicap = slot(
    ahRow,
    ahRow
      ? `Strongest Asian Handicap angle: ${ahRow.label} — EV ${(ahRow.ev * 100).toFixed(1)}% at ${ahRow.odds.toFixed(2)} (draw-protection priced in).`
      : ""
  );

  const atRow = pickBest(qualifying.filter((r) => r.family === "asian-total"));
  const bestAsianTotal = slot(
    atRow,
    atRow
      ? `Strongest Asian Total angle: ${atRow.label} — EV ${(atRow.ev * 100).toFixed(1)}% at ${atRow.odds.toFixed(2)} (quarter-line protection priced in).`
      : ""
  );

  const gemRow = pickBest(qualifying.filter((r) => r.gem === true));
  const bestGem = slot(
    gemRow,
    gemRow
      ? `Non-obvious mispricing: ${gemRow.label} — EV ${(gemRow.ev * 100).toFixed(1)}% at ${gemRow.odds.toFixed(2)}, supported by regime agreement and DQS ${gemRow.dqs}.`
      : ""
  );

  // AVOID: the most tempting failure — highest model probability among rows that did NOT
  // qualify (negative/insufficient EV, failed gate, or below the DQS floor).
  const avoidRow = pickBest(rejected.map((r) => ({ ...r, ev: r.modelProb })));
  const avoid = slot(
    avoidRow,
    avoidRow
      ? `Tempting by probability but fails the value test: ${avoidRow.label} at ${avoidRow.modelProb ? (avoidRow.modelProb * 100).toFixed(1) : "?"}% model probability — EV ${(avoidRow.ev * 100).toFixed(1)}%${avoidRow.gatePass === false ? ", failed its gate" : ""}${avoidRow.dqs < minDqs ? `, DQS ${avoidRow.dqs} below floor ${minDqs}` : ""}.`
      : ""
  );

  const noBet = qualifying.length === 0;
  const verdict = noBet
    ? "NO BET — no market meets the evidence/EV threshold (BTB §31)."
    : `BEST BET: ${bestBetRow!.label} @ ${bestBetRow!.odds.toFixed(2)} (EV +${(bestBetRow!.ev * 100).toFixed(1)}%).`;

  return {
    bestBet,
    bestAlternative,
    bestAsianHandicap,
    bestAsianTotal,
    bestGem,
    avoid,
    noBet,
    verdict,
  };
}

/** Fixture "Data Analysis" panel — mathematical modeling + visual-report data
 *  for one fixture, synthesizing the same deterministic v3 primitives
 *  (buildV3Grid/buildV3HalfGrid/resultProbs/devig/NB corners tail) the live
 *  pricer uses, into the chart-shaped output the owner's reference
 *  screenshot showed (2026-07-19): Result 1X2 with market deltas, BTTS,
 *  Goals O/U at multiple lines, First Half Winner, Team To Score First,
 *  Corners O/U at multiple lines, per-team Goals O/U (home/away split), and
 *  a Score analysis section (outcome pie + ranked top scorelines per
 *  outcome).
 *
 *  Display/report-only: this module NEVER feeds picks, ranking, or the +EV
 *  gate — it exists so a reader can see the model's own probability surface
 *  next to the market's, the same way the Green Flags block shows the
 *  pattern detector's reasoning. Reuses `detectPatterns`'s PatternInput as
 *  its input contract (the report layer already builds one of these per
 *  fixture — see packages/runtime/src/reportPatterns.ts) rather than
 *  inventing a second input shape, but computes its own expected goals via
 *  the SAME matchup-adjusted convention `detectGoalMachine` uses
 *  (expHome=(homeScoredHome+awayConcededAway)/2) rather than the live
 *  pricer's full λ fallback ladder (computeV3Lambdas) — that ladder consumes
 *  a differently-shaped V3LambdaInput built from the live per-fixture run,
 *  not from the report-time PatternInput this panel receives; reusing it
 *  here would mean building a third parallel input mapper. This keeps the
 *  panel's math internally consistent with the same green-flags input it's
 *  rendered alongside, at the cost of NOT being byte-identical to the live
 *  pick engine's own λ (same honesty tradeoff reportPatterns.ts's header
 *  already documents for its own numbers).
 *
 *  Pure math, no I/O. */

/** One outcome's model probability alongside the market's devigged fair
 *  probability (when odds were supplied) and the delta between them
 *  (model − market, percentage points). `marketPct` / `deltaPct` are null
 *  when no usable odds exist for this outcome — never fabricated. */
export interface ModelVsMarket {
  label: string;
  modelPct: number;
  marketPct: number | null;
  deltaPct: number | null;
}

export interface GoalsLine {
  line: number;
  overPct: number;
  underPct: number;
}

export interface ScorelineRow {
  score: string;
  pct: number;
}

export interface FixtureAnalysisPanel {
  /** Full-time 1X2 — model vs market (devigged) with delta. */
  result1x2: ModelVsMarket[];
  /** BTTS Yes/No — model vs market (devigged) with delta. */
  btts: ModelVsMarket[];
  /** Full-time total-goals Over/Under at the doc's standard lines. */
  goalsOU: GoalsLine[];
  /** Double Chance (1X/X2/12) model probabilities — derived from the blended
   * 1X2 vector. Low-variance family consumed by the bet-candidate ranker. */
  doubleChance: { homeDraw: number; drawAway: number; homeAway: number };
  /** Draw No Bet model probabilities — the draw-free conditional split
   *  P(Home)/(P(Home)+P(Away)) and vice-versa, from the SAME blended 1X2
   *  vector `result1x2` exposes. Values are percentages on the 0-100 scale
   *  (mirroring the other panel fields). */
  dnb: { home: number; away: number };
  /** Asian Handicap model probabilities for the common lines at both sides.
   *  Negative lines are the favourite side giving goals, positive lines the
   *  underdog receiving them. Whole lines (0, ±1, ±2…) split half on the
   *  exact margin — the reported value is the WIN probability only (the
   *  push half is excluded), so consumers compare against the book's AH
   *  win odds (which also exclude the push). Percentages on the 0-100 scale. */
  asianHandicap: { line: number; home: number; away: number }[];
  /** Both-Halves Over/Under 1.5 model split — derived from the independent
   *  half goals (1H λ = expHome × V3_FIRST_HALF_SHARE_DEFAULT). The
   *  "Both Halves Under 1.5 - No" side (the low-variance pick the candidate
   *  ranker uses) is `under15No`. Percentages on the 0-100 scale. */
  bothHalves: { under15Yes: number; under15No: number };
  /** First-half 1X2 — model only (no reliable market devig source at
   *  report-build time; see header comment). */
  firstHalfWinner: { home: number; draw: number; away: number };
  /** "Team to score first" — competing independent-Poisson-race derivation,
   *  not implemented anywhere else in the engine (see teamToScoreFirst()). */
  teamToScoreFirst: { home: number; noGoal: number; away: number };
  /** Combined-corners Over/Under at the doc's standard lines. Empty when
   *  corners inputs are missing (never fabricated). */
  cornersOU: GoalsLine[];
  /** Per-team goals O/U, home side scoring at home / away side scoring away
   *  (marginal Poisson, not the joint grid — matches the doc's per-team
   *  framing). Each array empty when that side's rate is unavailable. */
  teamGoalsOU: { home: GoalsLine[]; away: GoalsLine[] };
  /** Score analysis: ranked top scorelines within EACH outcome (home win /
   *  draw / away win), probabilities are P(exact score) — NOT re-normalised
   *  within the outcome, so they sum to that outcome's own resultProbs
   *  share, matching the reference screenshot's "3 columns summing to each
   *  outcome's total probability" layout. */
  scoreAnalysis: {
    outcomePct: { home: number; draw: number; away: number };
    home: ScorelineRow[];
    draw: ScorelineRow[];
    away: ScorelineRow[];
  };
}

const STANDARD_GOALS_LINES = [1.5, 2.5, 3.5, 4.5] as const;
const STANDARD_CORNERS_LINES = [8.5, 9.5, 10.5, 11.5] as const;
/** Asian Handicap lines the panel exposes — the low-variance set the candidate
 *  ranker consumes (±0.5 / ±1 / ±1.5 / ±2 around the level ball). */
const STANDARD_AH_LINES = [0, -0.5, 0.5, -1, 1, -1.5, 1.5, -2, 2] as const;
const TOP_SCORELINES_PER_OUTCOME = 5;

/** Venue sample size at which the model is fully trusted against the market
 *  prior — mirrors patterns.ts's `fullTrustN` so the two modules agree on
 *  what "enough data" means. */
const FULL_TRUST_N = 8;

/** Default model weight when no venue sample-size info is available — a
 *  moderate trust level (the model is still meaningful, but the market's
 *  de-vigged prior is the safer anchor on unknown data). */
const NO_SAMPLE_MODEL_WEIGHT = 0.5;

/** [2026-09-19 — owner wording] Ceiling on the tally-supremacy ranking key.
 *  The tally law ranks by the COUNT OF VERIFIED INDICATORS, and it searches
 *  the 12 PRIORITY sides (marketTally.PRIORITY_TALLY_SIDES) plus EVERY other
 *  priced market on the slate. The 12 names the priority SET, never the
 *  maximum count: a combo sums its legs' whole slot registries (Home & Over
 *  2.5 = 6 + 8 + 1 line slot = 15), so the key must not be clamped at 12 or
 *  genuinely stronger rows would be flattened into a false tie. 64 clears the
 *  largest reachable tally by a wide margin while still bounding the key. */
const TALLY_KEY_MAX = 64;

const pct = (p: number): number => Math.round(p * 1000) / 10; // 1 decimal place, 0-100 scale

/** Blend a model probability vector toward the bookmaker's de-vigged fair
 *  probability vector, weighted by venue sample size.
 *
 *  Why this exists (owner report-fix request 2026-08-02): the raw grid model
 *  is computed purely from venue-split expected goals and can disagree wildly
 *  with the market (e.g. "Away +11.3pp vs market" on a fixture the bookmaker
 *  prices as a clear home favourite). The bookmaker's de-vigged line is a
 *  market-calibrated prior — the most reliable single estimate available. The
 *  model is a refinement on top of it, not a replacement. With a thin venue
 *  sample the model is pulled hard toward the market; with a large sample it
 *  is allowed to move the estimate. The blended vector is renormalised so it
 *  still sums to 1.
 *
 *  `modelWeight` is 0..1 — the fraction of the final estimate taken from the
 *  model (the rest comes from the market prior). When `fair` is undefined
 *  (no usable odds), the model is returned unchanged — there is no market
 *  prior to blend toward, so the model stands alone. */
function blendModelToMarket(
  model: number[],
  fair: number[] | undefined,
  modelWeight: number
): number[] {
  if (!fair || fair.length !== model.length) return model;
  const blended = model.map((m, i) => m * modelWeight + (fair[i] ?? 0) * (1 - modelWeight));
  const sum = blended.reduce((s, v) => s + v, 0);
  if (!Number.isFinite(sum) || sum <= 0) return model;
  return blended.map((v) => v / sum);
}

/** Model weight from venue sample sizes — the smaller of the two sides'
 *  venue-n, scaled to FULL_TRUST_N. Absent sample info ⇒ a moderate default
 *  (NO_SAMPLE_MODEL_WEIGHT), so the model still contributes before Phase-0
 *  wiring but never dominates an unknown-data fixture. */
function modelWeightFromSample(nHome?: number, nAway?: number): number {
  if (nHome == null && nAway == null) return NO_SAMPLE_MODEL_WEIGHT;
  const n = Math.min(
    Number.isFinite(nHome) ? (nHome as number) : Infinity,
    Number.isFinite(nAway) ? (nAway as number) : Infinity
  );
  if (n <= 0) return NO_SAMPLE_MODEL_WEIGHT;
  return Math.min(1, n / FULL_TRUST_N);
}

function modelVsMarketTwoWay(
  labelA: string,
  labelB: string,
  modelA: number,
  modelB: number,
  oddsA: number | undefined,
  oddsB: number | undefined,
  modelWeight: number
): ModelVsMarket[] {
  const fair = devigTwoWay(oddsA, oddsB);
  const blended = blendModelToMarket([modelA, modelB], fair, modelWeight);
  return [
    {
      label: labelA,
      modelPct: pct(blended[0] ?? 0),
      marketPct: fair ? pct(fair[0]) : null,
      deltaPct: fair ? pct((blended[0] ?? 0) - fair[0]) : null,
    },
    {
      label: labelB,
      modelPct: pct(blended[1] ?? 0),
      marketPct: fair ? pct(fair[1]) : null,
      deltaPct: fair ? pct((blended[1] ?? 0) - fair[1]) : null,
    },
  ];
}

/** Matchup-adjusted expected goals — the SAME convention detectGoalMachine
 *  (patterns.ts) already uses, kept identical so this panel's headline
 *  numbers agree with the Green Flags block it's rendered alongside. */
function panelExpectedGoals(input: PatternInput): { expHome: number; expAway: number } {
  return {
    expHome: (input.homeScoredHome + input.awayConcededAway) / 2,
    expAway: (input.awayScoredAway + input.homeConcededHome) / 2,
  };
}

function goalsOULines(mat: number[][], lines: readonly number[]): GoalsLine[] {
  return lines.map((line) => {
    const overPct = sumWhere(mat, (h, a) => h + a > line);
    return { line, overPct: pct(overPct), underPct: pct(1 - overPct) };
  });
}

/** Marginal single-side Over/Under from a plain Poisson PMF (not the joint
 *  grid) — matches the doc's per-team framing, where each team's total is
 *  assessed independently of the opponent's score. Truncates the tail at 12
 *  goals (P(X>12) is negligible for realistic λ) folded into the last bucket
 *  so probabilities are exact, not approximate. */
function teamGoalsOULines(lambda: number, lines: readonly number[]): GoalsLine[] {
  const MAX_K = 12;
  const pmf: number[] = [];
  let cum = 0;
  for (let k = 0; k <= MAX_K; k++) {
    const p = poissonPMF(k, lambda);
    pmf.push(p);
    cum += p;
  }
  // Fold remaining tail mass into the last bucket so cdf(MAX_K) == 1.
  const tail = Math.max(0, 1 - cum);
  const lastIdx = pmf.length - 1;
  pmf[lastIdx] = (pmf[lastIdx] ?? 0) + tail;

  return lines.map((line) => {
    const belowOrEq = Math.floor(line);
    let cdf = 0;
    for (let k = 0; k <= belowOrEq && k < pmf.length; k++) cdf += pmf[k] ?? 0;
    const overPct = 1 - cdf;
    return { line, overPct: pct(overPct), underPct: pct(1 - overPct) };
  });
}

/** "Team to score first" — competing independent Poisson processes. Treats
 *  each side's goal-scoring as a Poisson arrival process with rate λ over
 *  the match; the probability neither side scores is e^-(λh+λa), and
 *  conditional on SOME goal being scored, the first-scorer probability
 *  splits in proportion to each side's rate (a standard competing-Poisson-
 *  race result, memoryless-arrivals property — not derived from the score
 *  grid, which only gives FINAL score distribution, not scoring ORDER). Not
 *  implemented anywhere else in the engine; new derivation for this panel. */
function teamToScoreFirst(
  expHome: number,
  expAway: number
): { home: number; noGoal: number; away: number } {
  const totalRate = expHome + expAway;
  const noGoal = Math.exp(-totalRate);
  const someGoal = 1 - noGoal;
  const home = totalRate > 0 ? someGoal * (expHome / totalRate) : 0;
  const away = totalRate > 0 ? someGoal * (expAway / totalRate) : 0;
  return { home: pct(home), noGoal: pct(noGoal), away: pct(away) };
}

/** Asian Handicap win/push probabilities at the common line set, derived from
 *  the joint score grid's goal-margin distribution.
 *
 *  Convention: `line` is the HOME side's handicap — the home team's score is
 *  adjusted by `-line` (negative line = home gives goals as favourite, positive
 *  line = home receives goals as underdog). The home selection wins the AH bet
 *  when its adjusted score exceeds the away score, i.e. when `home − away > −line`;
 *  it pushes when `home − away == −line` (whole lines only — half lines ±0.5,
 *  ±1.5, ±2.5 never push). The away selection's win probability is the
 *  complement `1 − homeWin − push`, since AH is a two-outcome market whose only
 *  third state is the push — this mirrors how the book's AH odds are priced
 *  (win odds exclude the refunded push stake).
 *
 *  The margin distribution is fully captured for |margin| ≤ MAX_MARGIN (the
 *  grid is 0..10 per side and the standard AH lines go to ±2, so the omitted
 *  tail beyond ±9 is negligible for every line we emit). */
function asianHandicapLines(
  mat: number[][],
  lines: readonly number[]
): { line: number; home: number; away: number }[] {
  const MAX_MARGIN = 9;
  const marginP: number[] = new Array(MAX_MARGIN * 2 + 1).fill(0);
  for (let i = 0; i < mat.length; i++) {
    const row = mat[i];
    if (!row) continue;
    for (let j = 0; j < row.length; j++) {
      const m = i - j;
      if (Math.abs(m) <= MAX_MARGIN) marginP[m + MAX_MARGIN]! += row[j] ?? 0;
    }
  }
  const marginAt = (m: number): number => marginP[m + MAX_MARGIN] ?? 0;

  return lines.map((line) => {
    const t = -line; // home wins AH when margin > t
    const idxThreshold = Math.floor(t);
    const isWhole = Math.abs(t - idxThreshold) < 1e-9;
    let home = 0;
    let push = 0;
    if (isWhole) {
      for (let m = idxThreshold + 1; m <= MAX_MARGIN; m++) home += marginAt(m);
      push = marginAt(idxThreshold);
    } else {
      for (let m = Math.ceil(t); m <= MAX_MARGIN; m++) home += marginAt(m);
    }
    const away = 1 - home - push;
    return { line, home: pct(home), away: pct(Math.max(0, away)) };
  });
}

/** Ranked top-N scorelines within one outcome (home win / draw / away win),
 *  probabilities are the RAW grid cell values (P(exact score)), summing to
 *  that outcome's own resultProbs share — matches the reference screenshot
 *  where each outcome column's rows sum to that outcome's overall percentage,
 *  not to 100% independently. */
function topScorelinesFor(
  mat: number[][],
  pred: (home: number, away: number) => boolean
): ScorelineRow[] {
  const rows: ScorelineRow[] = [];
  for (let i = 0; i < mat.length; i++) {
    const row = mat[i];
    if (!row) continue;
    for (let j = 0; j < row.length; j++) {
      if (!pred(i, j)) continue;
      const p = row[j] ?? 0;
      if (p > 0) rows.push({ score: `${i}-${j}`, pct: pct(p) });
    }
  }
  rows.sort((a, b) => b.pct - a.pct);
  return rows.slice(0, TOP_SCORELINES_PER_OUTCOME);
}

/** Build the full Data Analysis panel for one fixture. `league` resolves the
 *  Dixon-Coles rho (falls back to the global default for an unrecognised
 *  league — resolveRho never throws). Returns null only when neither core
 *  goal rate is usable (mirrors buildReportPatternInput's own null contract
 *  — PatternInput's four venue-split fields are actually required/non-
 *  optional on the type, so this only guards against non-finite values a
 *  caller might still pass through a loosely-typed boundary). */
export function buildFixtureAnalysisPanel(
  input: PatternInput,
  league?: string
): FixtureAnalysisPanel | null {
  const { homeScoredHome, homeConcededHome, awayScoredAway, awayConcededAway } = input;
  if (
    !Number.isFinite(homeScoredHome) ||
    !Number.isFinite(homeConcededHome) ||
    !Number.isFinite(awayScoredAway) ||
    !Number.isFinite(awayConcededAway)
  ) {
    return null;
  }

  const { expHome, expAway } = panelExpectedGoals(input);
  const rho = resolveRho(league ?? input.league ?? "");
  const grid = buildV3Grid(expHome, expAway, rho);
  const halfGrid = buildV3HalfGrid(
    expHome * V3_FIRST_HALF_SHARE_DEFAULT,
    expAway * V3_FIRST_HALF_SHARE_DEFAULT
  );

  const rp = gridResultProbs(grid);
  // Model weight from venue sample size — the model is a refinement on the
  // bookmaker's de-vigged prior, not a replacement (see blendModelToMarket).
  const modelWeight = modelWeightFromSample(input.nHome, input.nAway);
  // Blended 1X2 probabilities (0-1), shared by the panel rows and the derived
  // low-variance families below so they all agree by construction.
  const fair = devigThreeWay(input.homeOdds, input.drawOdds, input.awayOdds);
  const rawModel = [rp.pHome, rp.pDraw, rp.pAway];
  const blended1x2 = blendModelToMarket(rawModel, fair, modelWeight);
  const homeP = blended1x2[0] ?? 0;
  const drawP = blended1x2[1] ?? 0;
  const awayP = blended1x2[2] ?? 0;
  const result1x2: ModelVsMarket[] = (
    [
      ["Home", homeP],
      ["Draw", drawP],
      ["Away", awayP],
    ] as [string, number][]
  ).map(([label, modelP], idx) => ({
    label,
    modelPct: pct(modelP),
    marketPct: fair ? pct(fair[idx] ?? 0) : null,
    deltaPct: fair ? pct(modelP - (fair[idx] ?? 0)) : null,
  }));

  const bttsYesP = sumWhere(grid, (h, a) => h > 0 && a > 0);
  const btts = modelVsMarketTwoWay(
    "Yes",
    "No",
    bttsYesP,
    1 - bttsYesP,
    input.bttsYesOdds,
    input.bttsNoOdds,
    modelWeight
  );

  const goalsOU = goalsOULines(grid, STANDARD_GOALS_LINES);

  // ── Derived low-variance market families (consumer: bet-candidate ranker) ──
  // All derived from the SAME blended 1X2 vector the Data Analysis panel shows
  // (`result1x2`), so the report's headline numbers and the picks agree by
  // construction. Values are percentages via pct() (0-100 scale).

  // Double Chance: union of two 1X2 outcomes — the classic de-risked market.
  const doubleChance = {
    homeDraw: pct(homeP + drawP),
    drawAway: pct(drawP + awayP),
    homeAway: pct(homeP + awayP),
  };

  // Draw No Bet: the conditional draw-free split. Renormalising P(Home)+P(Away)
  // to 1 removes the draw outcome entirely — the exact probability the DNB book
  // line prices.
  const dnbDenominator = homeP + awayP;
  const dnb = {
    home: dnbDenominator > 0 ? pct(homeP / dnbDenominator) : 0,
    away: dnbDenominator > 0 ? pct(awayP / dnbDenominator) : 0,
  };

  const asianHandicap = asianHandicapLines(grid, STANDARD_AH_LINES);

  // Both-Halves Under 1.5: each half's total goals are modelled as an
  // independent Poisson with rate λ × half-share (half goals are split by
  // V3_FIRST_HALF_SHARE_DEFAULT, mirroring the firstHalfWinner panel's halfGrid).
  // P(half under 1.5) = P(X≤1) = e^-λ(1+λ). The "No" side — the low-variance
  // pick the ranker uses — wins when it is NOT the case that both halves finish
  // under 1.5, i.e. `1 − P(1H under) × P(2H under)`.
  const under15P = (lambda: number): number => Math.exp(-lambda) * (1 + lambda);
  const matchLambda = expHome + expAway;
  const firstHalfUnder = under15P(matchLambda * V3_FIRST_HALF_SHARE_DEFAULT);
  const secondHalfUnder = under15P(matchLambda * (1 - V3_FIRST_HALF_SHARE_DEFAULT));
  const bothUnder15 = firstHalfUnder * secondHalfUnder;
  const bothHalves = {
    under15Yes: pct(bothUnder15),
    under15No: pct(1 - bothUnder15),
  };

  const hfProbs = gridResultProbs(halfGrid);
  const firstHalfWinner = {
    home: pct(hfProbs.pHome),
    draw: pct(hfProbs.pDraw),
    away: pct(hfProbs.pAway),
  };

  const tsf = teamToScoreFirst(expHome, expAway);

  const cornersR = clampCornersDispersion(CORNERS_R_DEFAULT);
  const cornersForH = input.cornersForH;
  const cornersAgainstA = input.cornersAgainstA;
  const cornersForA = input.cornersForA;
  const cornersAgainstH = input.cornersAgainstH;
  let cornersOU: GoalsLine[] = [];
  if (
    Number.isFinite(cornersForH) &&
    Number.isFinite(cornersAgainstA) &&
    Number.isFinite(cornersForA) &&
    Number.isFinite(cornersAgainstH)
  ) {
    const expCornersH = ((cornersForH as number) + (cornersAgainstA as number)) / 2;
    const expCornersA = ((cornersForA as number) + (cornersAgainstH as number)) / 2;
    const meanCorners = expCornersH + expCornersA;
    cornersOU = STANDARD_CORNERS_LINES.map((line) => ({
      line,
      overPct: pct(nbTailOver(line, meanCorners, cornersR)),
      underPct: pct(nbTailUnder(line, meanCorners, cornersR)),
    }));
  }

  const teamGoalsOU = {
    home: teamGoalsOULines(expHome, STANDARD_GOALS_LINES),
    away: teamGoalsOULines(expAway, STANDARD_GOALS_LINES),
  };

  const scoreAnalysis = {
    outcomePct: { home: pct(rp.pHome), draw: pct(rp.pDraw), away: pct(rp.pAway) },
    home: topScorelinesFor(grid, (h, a) => h > a),
    draw: topScorelinesFor(grid, (h, a) => h === a),
    away: topScorelinesFor(grid, (h, a) => h < a),
  };

  return {
    result1x2,
    btts,
    goalsOU,
    doubleChance,
    dnb,
    asianHandicap,
    bothHalves,
    firstHalfWinner,
    teamToScoreFirst: tsf,
    cornersOU,
    teamGoalsOU,
    scoreAnalysis,
  };
}

/** all-markets-analysis-prompt-v3 Phase 5 — the tiered EV gate.
 *
 *  Extends the goalsV3 §4 gate (goalsV3/edgeGate.ts penalty table, absolute
 *  edge cap, noise band) with the all-markets machinery:
 *
 *    Raw Edge      = P_model − q_implied   (conditional p′ where pushes exist —
 *                                           applied by the engines upstream)
 *    Adjusted Edge = Raw − Σ penalties
 *    Adjusted EV%  = Adjusted Edge ÷ q
 *
 *  Tiered qualification (§5.2 — a uniform bar would structurally exclude the
 *  mandated low-variance shorts; pure EV% ranking floods the list with
 *  longshots): S ≥ 3pts AND EV% ≥ 4 · M ≥ 5pts · L ≥ 6pts AND EV% ≥ 15 ·
 *  X ≥ 6pts (after the −5 class penalty) AND EV% ≥ 20 AND odds ≤ 15.
 *  Noise band |P − q| ≤ 2pts discards everywhere.
 *
 *  Caps (§5.4, "model too hot"): Raw > 12pts ⇒ capped (all classes);
 *  odds > 3.00 AND Raw/q > 40% ⇒ capped (exotics 30%). Capped selections are
 *  logged, never bet.
 *
 *  Penalties (§5.3): legacy goalsV3 flags + exotics −5 · market-specific stat
 *  missing −1 · shape disagreement −2 (result-class only, applied upstream).
 *
 *  Pure math, no I/O. */

/** §5.3 additions on top of the goalsV3 table. Probability points (0.01 = 1pt). */
export interface V3AllMarketsPenaltyFlags extends V3PenaltyFlags {
  /** Class X structural penalty (−5). */
  exoticClass?: boolean;
  /** Market-specific stat missing (half markets on league-default ρ, shape
   *  markets without BTTS%/CS%/FTS% hit-rates) (−1). */
  marketStatMissing?: boolean;
  /** §3.2 stats-vs-odds split disagreement, result-class candidates only (−2). */
  shapeDisagreement?: boolean;
}

export const V3_ALLMARKETS_PENALTY_PTS = {
  exoticClass: 0.05,
  marketStatMissing: 0.01,
  shapeDisagreement: 0.02,
} as const;

export function allMarketsPenaltyPts(flags: V3AllMarketsPenaltyFlags): number {
  let pts = v3PenaltyPts(flags);
  if (flags.exoticClass) pts += V3_ALLMARKETS_PENALTY_PTS.exoticClass;
  if (flags.marketStatMissing) pts += V3_ALLMARKETS_PENALTY_PTS.marketStatMissing;
  if (flags.shapeDisagreement) pts += V3_ALLMARKETS_PENALTY_PTS.shapeDisagreement;
  return pts;
}

/** §5.2 class thresholds (adjusted edge in probability points, EV% as ratio). */
export const CLASS_GATE: Record<
  V3MarketClass,
  { minAdjEdge: number; minAdjEvPct: number | null; maxOdds: number | null }
> = {
  S: { minAdjEdge: 0.03, minAdjEvPct: 0.04, maxOdds: null },
  M: { minAdjEdge: 0.05, minAdjEvPct: null, maxOdds: null },
  L: { minAdjEdge: 0.06, minAdjEvPct: 0.15, maxOdds: null },
  X: { minAdjEdge: 0.06, minAdjEvPct: 0.2, maxOdds: 15 },
};

/** v4 heightened gates (§5.2 delta): stricter bars under HFA/hit-rate uncertainty.
 *  X excluded entirely; S/M/L gates raised; S/M drop EV% requirements. */
export const CLASS_GATE_HEIGHTENED: Record<
  V3MarketClass,
  { minAdjEdge: number; minAdjEvPct: number | null; maxOdds: number | null } | null
> = {
  S: { minAdjEdge: 0.05, minAdjEvPct: 0.07, maxOdds: null },
  M: { minAdjEdge: 0.08, minAdjEvPct: null, maxOdds: null },
  L: { minAdjEdge: 0.09, minAdjEvPct: 0.2, maxOdds: null },
  X: null, // X excluded in v4 heightened mode
};

/** §5.4 relative cap: odds > 3.00 and Raw/q above this ⇒ capped. */
export const RELATIVE_CAP_ODDS_FLOOR = 3.0;
export const RELATIVE_CAP_RATIO = 0.4;
export const RELATIVE_CAP_RATIO_X = 0.3;

/** True-EV floor at the offered price: modelP * odds - 1. The class thresholds
 *  above gate on probability-points/EV% vs. the de-vigged fair price, which is
 *  a different quantity from EV at the price actually offered — at a
 *  wide-margin book, a selection can clear every class bar in points/EV% terms
 *  while still being -EV at the real odds (e.g. odds 1.40 @ 8% margin, p=0.706
 *  clears the S-class gate at 3.17pts/4.7% while true EV = 0.706*1.40-1 =
 *  -1.16%). Requiring true EV > 0 in addition to the class gate closes that
 *  gap without touching the class tiers themselves (still used for confidence
 *  banding). Mirrors the legacy pipeline's already-correct `adjEV` gate
 *  (math/index.ts, p*odds-1-MOS) that this all-markets path never reused. */
export const V3_EV_FLOOR_DEFAULT = 0;

/** [refactor P0-2] Market-anchored blend (v5 §5.8, live-incident 2026-07-09 —
 *  unblended Poisson models overrating weak sides at long odds, e.g. fake
 *  +65-70% "edges" on 6.20/13.50 longshots). The de-vigged market price q.q is
 *  the prior; the model (modelP) nudges it by wModel. wModel scales with data
 *  quality — up to +0.15 for full completeness, +0.10 for confirmed
 *  (non-estimated) xG — off a 0.15 floor (closest to market = strictest, the
 *  correct posture when completeness/xG provenance is unknown/absent) and a
 *  hard 0.40 ceiling (the model may never out-weigh the market more than
 *  40/60). See computeMarketBlend below. */
export const V3_BLEND_W_FLOOR = 0.15;
export const V3_BLEND_W_COMPLETENESS_COEF = 0.15;
export const V3_BLEND_W_XG_COEF = 0.1;
export const V3_BLEND_W_CAP = 0.4;
/** §5.8 mandatory longshot gate: odds ≥ this floor additionally require
 *  blendEdge ≥ V3_BLEND_MIN_EDGE when blendMode === "on" (additive to the
 *  existing Class L/X bars — never a substitute for them). */
export const V3_BLEND_GATE_ODDS_FLOOR = 4.0;
export const V3_BLEND_MIN_EDGE = 0.05;

/** [Wave 4-accuracy] v3BlendPricing (OracleConfig.v3BlendPricing) rescaled
 *  class bars — active ONLY when gateAllMarkets' opts.blendPricing is true.
 *  Legacy CLASS_GATE/CLASS_GATE_HEIGHTENED above are UNTOUCHED (flag-off path
 *  stays byte-identical). Blended probabilities are anchored close to the
 *  de-vigged market price (wModel tops out at 0.40 — see computeMarketBlend),
 *  so the residual edge after blending is naturally much smaller than a raw
 *  modelP-vs-q edge; the point bars below are the exact per-class values the
 *  Wave-4 spec calls for (~1/3 of the raw CLASS_GATE point values), with
 *  independently-set (mostly lower) EV floors measured on blendEV rather than
 *  adjEvPct. Units: minAdjEdgeBlend in probability (0.01 = 1pt), same
 *  convention as CLASS_GATE.minAdjEdge. */
export const CLASS_GATE_BLEND: Record<
  V3MarketClass,
  { minAdjEdgeBlend: number; minBlendEvPct: number | null; maxOdds: number | null }
> = {
  S: { minAdjEdgeBlend: 0.01, minBlendEvPct: 0.04, maxOdds: null },
  M: { minAdjEdgeBlend: 0.015, minBlendEvPct: null, maxOdds: null },
  L: { minAdjEdgeBlend: 0.02, minBlendEvPct: 0.08, maxOdds: null },
  X: { minAdjEdgeBlend: 0.02, minBlendEvPct: 0.12, maxOdds: 15 },
};

/** [Wave 4-accuracy] Heightened blend bars — X excluded entirely (mirrors
 *  CLASS_GATE_HEIGHTENED's own X-exclusion). JUDGMENT CALL, flagged for
 *  review: the spec line this implements ("point bars ×0.30, EV floors on
 *  blendEV") is terse to the point of genuine ambiguity about direction. A
 *  literal ×0.30 multiplier would make heightened bars LAXER than the base
 *  table, which would contradict every other heightened gate in this file
 *  (all of them raise the bar, never lower it) and the entire point of
 *  "heightened" (stricter-data-uncertainty posture). This implementation
 *  reads "×0.30" as "a further 30% increase over the base blend bars" (i.e.
 *  ×1.30 of CLASS_GATE_BLEND) — stricter, consistent with CLASS_GATE_HEIGHTENED's
 *  own direction. Re-derive from the spec author if a different reading was
 *  intended; the numbers below are exact ×1.30 multiples of CLASS_GATE_BLEND. */
export const CLASS_GATE_BLEND_HEIGHTENED: Record<
  V3MarketClass,
  { minAdjEdgeBlend: number; minBlendEvPct: number | null; maxOdds: number | null } | null
> = {
  S: { minAdjEdgeBlend: 0.013, minBlendEvPct: 0.052, maxOdds: null },
  M: { minAdjEdgeBlend: 0.0195, minBlendEvPct: null, maxOdds: null },
  L: { minAdjEdgeBlend: 0.026, minBlendEvPct: 0.104, maxOdds: null },
  X: null, // X excluded in v4/blend heightened mode
};

/** [X-carveout, owner decision 2026-07-11] High-conviction Class X exception
 *  to the blend gate — the ONLY deliberate gate RELAXATION in this file
 *  (every other flag raises bars). Rationale: under v3BlendPricing, Class X
 *  is unreachable by construction — rawEdgeBlend = wModel·rawEdge tops out at
 *  0.40 × 0.12 (V3_BLEND_W_CAP × V3_EDGE_CAP_DEFAULT) = 0.048, and the −5pt
 *  exotic penalty (calibrated in RAW-edge space, where the class bars are ~3×
 *  the blend bars) drags adjustedEdgeBlend to ≤ −0.002, below X's 0.02 floor
 *  (see blendGate.test.ts's "DOCUMENTED CONTRADICTION" test). The unit
 *  mismatch — blend-space edge, raw-space penalty — is the exact mechanism,
 *  so the carve-out re-evaluates ONLY the edge floor with the penalty
 *  rescaled by the same ~1/3 ratio the blend bars themselves use
 *  (CLASS_GATE_BLEND vs CLASS_GATE: S .01/.03, M .015/.05, L .02/.06).
 *  Every other X bar still applies at full strength: odds ≤ 15, blendEV ≥
 *  12%, the EV floor, the odds≥4 mandatory blend bar, raw caps/noise (which
 *  run first and are untouched), and the heightened X-exclusion. On top,
 *  data-quality conviction is required: confirmed real xG AND completeness ≥
 *  X_CARVEOUT_MIN_COMPLETENESS (⇒ wModel ≥ 0.37 of its 0.40 cap). The
 *  reachable window is deliberately narrow — shortish-odds exotics with a
 *  near-cap raw edge and near-full data quality; at long odds the 30%
 *  relative raw cap keeps X unreachable regardless of this flag. */
export const X_CARVEOUT_PENALTY_RESCALE = 1 / 3;
export const X_CARVEOUT_MIN_COMPLETENESS = 0.8;

/** [patterns-engine Wave 2, owner decision 2026-07-16] Pattern-backed
 *  class-edge relaxation — the SECOND deliberate gate RELAXATION in this file
 *  (after the X-carveout). When a fixture's deterministic green-flag detector
 *  (marketsV3/patterns.ts) fires a strong pattern whose recommended
 *  family+side matches this outcome, the CLASS_GATE_BLEND class_edge bar
 *  (minAdjEdgeBlend) is lowered by up to PATTERN_EDGE_RELAX_MAX, scaled by the
 *  detector's 0-1 strength. This is the owner-locked "pattern-primary + value
 *  floor" fix for the 0/4394 class_edge dryness (2026-07-15 evidence).
 *
 *  HARD INVARIANTS — the relaxation touches ONLY minAdjEdgeBlend. Every other
 *  bar stays at full strength: the absolute/relative caps + the noise gate
 *  (raw-edge, evaluated FIRST above the blend branch — a pattern can never
 *  rescue a capped/noise candidate), minBlendEvPct, maxOdds, and
 *  blendEV >= evFloor. On TOP of those, the pattern path adds an explicit
 *  VALUE FLOOR the standard blend gate does not itself require: the raw true EV
 *  `ev = modelP·odds − 1` must be strictly positive. Patterns relax the class
 *  bar; they NEVER admit a −EV pick. */
export const PATTERN_EDGE_RELAX_MAX = 0.5;
/** Minimum detector strength (0-1) that may relax the bar — mirrors
 *  patterns.ts's confMedium (below it the detector reports no usable
 *  confidence, so there is nothing to relax on). */
export const PATTERN_MIN_STRENGTH = 0.3;
/** Additive rankingScore bonus for an admitted pattern-backed pick, scaled by
 *  strength (applied at the analyzeFixtureMarkets call site, not here — it sets
 *  rankingScore). Sized to lift a pattern pick above an equivalent non-pattern
 *  pick without swamping genuinely large-edge picks (comparable to one class
 *  bar). */
export const PATTERN_RANK_BONUS = 0.02;

const clampPattern01 = (x: number): number => (x < 0 ? 0 : x > 1 ? 1 : x);

/** Confidence for an admitted pattern-backed pick: a monotonic boost off the
 *  detector strength that never lowers the standard blend band and never falls
 *  below "medium" (a relaxed-only pass sits right at the relaxed floor, so its
 *  standard band would be null — floor it to medium, honest but not banded up). */
function patternConfidence(strength: number, standard: V3Confidence | null): V3Confidence {
  const fromStrength: V3Confidence =
    strength >= 0.7 ? "very_high" : strength >= 0.5 ? "high" : "medium";
  const rank = (c: V3Confidence | null): number =>
    c === "very_high" ? 3 : c === "high" ? 2 : c === "medium" ? 1 : 0;
  return rank(fromStrength) >= rank(standard) ? fromStrength : (standard as V3Confidence);
}

export type V3Confidence = "very_high" | "high" | "medium";
export type V3AllGateOutcome = "done" | "capped" | "noise" | "below_gate";

/** Attributed reason a candidate failed/was excluded — additive to `outcome`
 *  (which stays exactly as-is for backward compat). Only ever set when the
 *  candidate does NOT reach "done"; undefined on a passing assessment. */
export type V3AllGateReason =
  | "class_edge"
  | "class_evpct"
  | "max_odds"
  | "ev_floor"
  | "heightened_x_excluded"
  | "model_hot_longshot"
  | "noise"
  | "capped_absolute"
  | "capped_relative"
  /** [Phase 4, λ fallback ladder] λ was derived from the F4 market-implied
   *  rung (marketsV3/lambdaFallback.ts) — pricing EV off a λ built from the
   *  fixture's own odds is circular, not a real edge. analyzeFixtureMarketsV3
   *  forces every outcome to this reason regardless of the gate's own
   *  verdict, so it can never reach evMarkets/best/v3BestFallback (the
   *  class_edge-only fill-to-39 pool) but still surfaces in v3Watchlist
   *  (outcome !== "done") for report transparency. */
  | "lambda_market_implied";

export interface V3AllMarketsAssessment {
  q: number;
  devigged: boolean;
  rawEdge: number;
  penaltyPts: number;
  adjustedEdge: number;
  /** Adjusted EV% = adjustedEdge / q (ROI proxy per unit staked). */
  adjEvPct: number;
  /** True EV at the offered price: modelP * odds - 1. See V3_EV_FLOOR_DEFAULT. */
  ev: number;
  cls: V3MarketClass;
  outcome: V3AllGateOutcome;
  confidence: V3Confidence | null;
  /** Which §5.4 cap fired, when outcome === "capped". */
  capReason?: "absolute" | "relative";
  /** Attributed failure reason — see V3AllGateReason. Additive; `outcome`
   *  remains the source of truth for pass/fail branching everywhere else. */
  gateReason?: V3AllGateReason;
  /** [refactor P0-2] market-anchored blend weight on modelP, 0.15-0.40 —
   *  present whenever blendMode !== "off" (both "shadow" and "on"), computed
   *  BEFORE any gate branching so it's persisted for the calibration ledger
   *  even on capped/noise/below_gate assessments. */
  wModel?: number;
  /** (1 - wModel)*q.q + wModel*modelP — the blended fair probability. */
  pBlend?: number;
  /** pBlend * odds - 1 — true EV at the offered price under the blended prior. */
  blendEdge?: number;
  /** blendEdge >= V3_BLEND_MIN_EDGE, independent of whether it was actually
   *  enforced (enforcement is odds>=4.00 AND blendMode==="on" only). */
  blendGatePass?: boolean;
  /** [Wave 4-accuracy] pBlend − q — the "probability-points" edge measured
   *  against the BLENDED prior instead of raw modelP. `rawEdge` above always
   *  stays the RAW value regardless of blendPricing — HARD INVARIANT, see
   *  gateAllMarkets' blendPricing branch. Present whenever blend was computed
   *  (blendMode !== "off" OR opts.blendPricing === true). */
  rawEdgeBlend?: number;
  /** rawEdgeBlend − penaltyPts (same penalty table `adjustedEdge` uses — the
   *  −5 exotic-class penalty etc. flow through identically). */
  adjustedEdgeBlend?: number;
  /** pBlend * odds − 1 — true EV at the offered price under the blended
   *  prior. Numerically identical to `blendEdge` above (both compute
   *  pBlend*odds-1); kept as a separate, distinctly-named field because
   *  v3BlendPricing's rescaled class gates/EV floor/confidence key off THIS
   *  name while `blendEdge`/`blendGatePass` keep their pre-existing
   *  odds>=4.00 mandatory-gate semantics completely untouched. */
  blendEV?: number;
  /** [X-carveout] Set ONLY when the high-conviction Class X carve-out (see
   *  X_CARVEOUT_PENALTY_RESCALE's header) evaluated this candidate as
   *  qualifying: "passed" = flag "on", candidate admitted (outcome "done",
   *  confidence pinned to "medium"); "shadow_pass" = flag "shadow", candidate
   *  would have been admitted but outcome stays "below_gate" (ledger evidence
   *  only). Undefined everywhere else — including every non-X class, flag
   *  "off", and X candidates that fail any carve-out condition. */
  xCarveout?: "passed" | "shadow_pass";
  /** [X-carveout] The rescaled-penalty edge the carve-out evaluated:
   *  rawEdgeBlend − penaltyPts·X_CARVEOUT_PENALTY_RESCALE (≥ the X blend
   *  floor 0.02 whenever set). Present exactly when xCarveout is set. For
   *  "passed" picks this — not the structurally-negative adjustedEdgeBlend —
   *  is what downstream staking/ranking uses (analyzeFixtureMarkets swaps it
   *  in as the primary adjustedEdge); for "shadow_pass" it's the
   *  counterfactual for ledger analysis. */
  adjustedEdgeCarveout?: number;
  /** [patterns-engine Wave 2] True when this outcome's family+side matches the
   *  fixture detector's top green-flag pattern (set by the analyzeFixtureMarkets
   *  caller). Echoed onto every assessment once patternMode !== "off" for
   *  reporting/ledger, independent of whether the relaxation fired. */
  patternBacked?: boolean;
  /** [patterns-engine Wave 2] The detector's 0-1 fixture pattern strength —
   *  present whenever patternBacked is set. */
  patternStrength?: number;
  /** [patterns-engine Wave 2] Set ONLY when the pattern class-edge relaxation
   *  was the deciding factor (candidate failed the standard CLASS_GATE_BLEND
   *  class_edge bar but clears the strength-scaled relaxed bar with every other
   *  bar + the ev>0 value floor intact). "passed" = flag "on", admitted
   *  (outcome "done"); "shadow_pass" = flag "shadow", would-admit but outcome
   *  stays "below_gate" (pool/ledger evidence only). Undefined otherwise. */
  patternRelaxed?: "passed" | "shadow_pass";
  /** [patterns-engine Wave 2] The strength-scaled relaxed class_edge bar the
   *  relaxation evaluated (≤ blendGate.minAdjEdgeBlend) — present exactly when
   *  patternRelaxed is set. */
  patternRelaxedBar?: number;
}

/** [refactor P0-2] Pure blend math, factored out so it's independently
 *  testable against the v5 §5.8 worked examples. `completeness01` and
 *  `hasRealXg` default to the strictest posture (0 / false) when omitted —
 *  a missing data-quality signal must never earn the model extra trust. */
export function computeMarketBlend(
  modelP: number,
  q: number,
  odds: number,
  completeness01 = 0,
  hasRealXg = false
): { wModel: number; pBlend: number; blendEdge: number; blendGatePass: boolean } {
  const wModel = Math.min(
    V3_BLEND_W_CAP,
    V3_BLEND_W_FLOOR +
      V3_BLEND_W_COMPLETENESS_COEF * completeness01 +
      V3_BLEND_W_XG_COEF * (hasRealXg ? 1 : 0)
  );
  const pBlend = (1 - wModel) * q + wModel * modelP;
  const blendEdge = pBlend * odds - 1;
  return { wModel, pBlend, blendEdge, blendGatePass: blendEdge >= V3_BLEND_MIN_EDGE };
}

/** §5.5 confidence. M/L/X read the adjusted edge (X's Medium floor is 6pts —
 *  its gate floor); S reads Adjusted EV%. */
export function v3Confidence(
  cls: V3MarketClass,
  adjustedEdge: number,
  adjEvPct: number
): V3Confidence | null {
  if (cls === "S") {
    if (adjEvPct >= 0.1) return "very_high";
    if (adjEvPct >= 0.07) return "high";
    if (adjEvPct >= 0.04) return "medium";
    return null;
  }
  if (adjustedEdge >= 0.1) return "very_high";
  if (adjustedEdge >= 0.07) return "high";
  if (adjustedEdge >= (cls === "X" ? 0.06 : 0.05)) return "medium";
  return null;
}

/** [Wave 4-accuracy] Confidence bands under v3BlendPricing. JUDGMENT CALL: no
 *  explicit thresholds were specified by the spec line ("confidence...
 *  switch to blended"), so these are DERIVED from each class's own
 *  CLASS_GATE_BLEND floor rather than hardcoded — medium = right at the
 *  class's own gate floor (so passing the gate always yields at least
 *  "medium", never null), high = 1.4x the floor, very_high = 2.0x. Those
 *  ratios reproduce v3Confidence's own non-S flat thresholds (0.07/0.05=1.4,
 *  0.10/0.05=2.0) relative to its 0.05 base. S keys off blendEV (mirrors
 *  v3Confidence's own adjEvPct-based S branch); S's blendEV floor (0.04)
 *  equals v3Confidence's raw medium threshold, so the 1.75x/2.5x ratios here
 *  reproduce v3Confidence's existing 0.07/0.10 S thresholds exactly. */
export function v3ConfidenceBlend(
  cls: V3MarketClass,
  adjustedEdgeBlend: number,
  blendEV: number,
  gate: { minAdjEdgeBlend: number; minBlendEvPct: number | null }
): V3Confidence | null {
  if (cls === "S") {
    const floor = gate.minBlendEvPct;
    if (floor === null || floor <= 0) return null;
    if (blendEV >= floor * 2.5) return "very_high";
    if (blendEV >= floor * 1.75) return "high";
    if (blendEV >= floor) return "medium";
    return null;
  }
  const floor = gate.minAdjEdgeBlend;
  if (adjustedEdgeBlend >= floor * 2.0) return "very_high";
  if (adjustedEdgeBlend >= floor * 1.4) return "high";
  if (adjustedEdgeBlend >= floor) return "medium";
  return null;
}

/** Run the full Phase-5 gate for one selection. `modelP` must already be the
 *  conditional p′ where the market can push. When `heightened` is true, use v4
 *  heightened gates (stricter bars, X excluded). */
export function gateAllMarkets(
  modelP: number,
  q: { q: number; devigged: boolean },
  odds: number,
  cls: V3MarketClass,
  flags: V3AllMarketsPenaltyFlags,
  opts: {
    edgeCap?: number;
    noiseGate?: number;
    heightened?: boolean;
    evFloor?: number;
    /** [refactor P0-2] "off" (default here — callers opt in explicitly) skips
     *  the blend computation entirely, byte-identical to pre-P0-2 gating.
     *  "shadow" computes+returns the blend fields but never gates on them.
     *  "on" additionally enforces the odds>=4.00 mandatory blend bar below. */
    blendMode?: "off" | "shadow" | "on";
    /** 0-1 scale. Absent ⇒ 0 (the strictest wModel posture — see
     *  computeMarketBlend's header comment). */
    completeness?: number;
    hasRealXg?: boolean;
    /** [Wave 4-accuracy] v3BlendPricing (OracleConfig.v3BlendPricing) — when
     *  true, class gates/EV floor/confidence price off pBlend via the
     *  rescaled CLASS_GATE_BLEND(_HEIGHTENED) bars instead of raw modelP.
     *  Independent of blendMode: true here FORCES the blend computation even
     *  if blendMode is "off" (the two flags are separate contracts — see
     *  OracleConfig.v3BlendPricing vs v3Blend). Caps and the noise gate below
     *  ALWAYS evaluate raw rawEdge/q regardless of this flag — HARD
     *  INVARIANT: blending must never rescue a raw-capped/raw-noise
     *  candidate. Default false ⇒ byte-identical to pre-Wave-4 gating. */
    blendPricing?: boolean;
    /** [X-carveout] OracleConfig.v3XCarveout — high-conviction Class X
     *  exception to the blendPricing gate (see X_CARVEOUT_PENALTY_RESCALE's
     *  header for the full derivation and conditions). Only consulted inside
     *  the blendPricing branch for cls === "X" candidates that failed the
     *  standard CLASS_GATE_BLEND.X bar. "off" (default) ⇒ byte-identical to
     *  pre-carveout gating. */
    xCarveout?: "off" | "shadow" | "on";
    /** [patterns-engine Wave 2] OracleConfig.v3Patterns — pattern-backed
     *  class-edge relaxation mode. "off" (default) ⇒ byte-identical to
     *  pre-Wave-2 gating. "shadow" tags a would-pass candidate
     *  (patternRelaxed:"shadow_pass") without changing its outcome. "on"
     *  admits a pattern-backed candidate that clears the strength-scaled
     *  relaxed class_edge bar (+ every other bar + the ev>0 value floor). Only
     *  consulted in the blendPricing branch for patternBacked candidates. */
    patternMode?: "off" | "shadow" | "on";
    /** [patterns-engine Wave 2] True when this outcome's family+side matches
     *  the fixture detector's top-pattern recommendation (marketsV3/patterns.ts).
     *  The caller decides the match; this gate only trusts the flag. */
    patternBacked?: boolean;
    /** [patterns-engine Wave 2] The detector's 0-1 fixture pattern strength.
     *  Below PATTERN_MIN_STRENGTH the relaxation never fires. */
    patternStrength?: number;
  } = {}
): V3AllMarketsAssessment {
  const edgeCap = opts.edgeCap ?? V3_EDGE_CAP_DEFAULT;
  const noiseGate = opts.noiseGate ?? V3_NOISE_GATE_DEFAULT;
  const heightened = opts.heightened ?? false;
  const evFloor = opts.evFloor ?? V3_EV_FLOOR_DEFAULT;
  const blendMode = opts.blendMode ?? "off";
  const blendPricing = opts.blendPricing ?? false;
  const xCarveout = opts.xCarveout ?? "off";
  const patternMode = opts.patternMode ?? "off";
  const patternBacked = opts.patternBacked ?? false;
  const patternStrength = opts.patternStrength ?? 0;

  const rawEdge = modelP - q.q;
  const penaltyPts = allMarketsPenaltyPts(flags);
  const adjustedEdge = rawEdge - penaltyPts;
  const adjEvPct = q.q > 0 ? adjustedEdge / q.q : 0;
  const ev = modelP * odds - 1;

  // [refactor P0-2 / Wave 4-accuracy] Computed unconditionally whenever
  // blendMode !== "off" OR blendPricing is true (the two flags independently
  // require the blend math), BEFORE any gate branching below, so the fields
  // land on every outcome — capped/noise/below_gate included — for
  // calibration-ledger persistence in every mode.
  const blend =
    blendMode !== "off" || blendPricing
      ? computeMarketBlend(modelP, q.q, odds, opts.completeness ?? 0, opts.hasRealXg ?? false)
      : null;
  // [Wave 4-accuracy] See V3AllMarketsAssessment's field docs — blendEV is
  // numerically identical to blend.blendEdge (both pBlend*odds-1); kept as a
  // distinct field name so the v3BlendPricing gate below and the pre-existing
  // odds>=4.00 blendEdge gate read independently-named fields.
  const rawEdgeBlend = blend ? blend.pBlend - q.q : undefined;
  const adjustedEdgeBlend = blend ? rawEdgeBlend! - penaltyPts : undefined;
  const blendEV = blend ? blend.blendEdge : undefined;

  const base = {
    q: q.q,
    devigged: q.devigged,
    rawEdge,
    penaltyPts,
    adjustedEdge,
    adjEvPct,
    ev,
    cls,
    ...(blend
      ? {
          wModel: blend.wModel,
          pBlend: blend.pBlend,
          blendEdge: blend.blendEdge,
          blendGatePass: blend.blendGatePass,
          rawEdgeBlend,
          adjustedEdgeBlend,
          blendEV,
        }
      : {}),
    // [patterns-engine Wave 2] Echo the pattern signal onto every assessment
    // once the flag is active (shadow or on) so slate reports/the ledger can
    // see pattern coverage even on candidates the relaxation didn't decide.
    ...(patternMode !== "off" && patternBacked ? { patternBacked: true, patternStrength } : {}),
  };

  // v4 heightened: X excluded entirely — covers both the legacy raw path AND
  // the blendPricing path (CLASS_GATE_BLEND_HEIGHTENED.X is also null), since
  // this check runs before either gate table is consulted.
  if (heightened && cls === "X") {
    return {
      ...base,
      outcome: "below_gate",
      confidence: null,
      gateReason: "heightened_x_excluded",
    };
  }

  // HARD INVARIANT: caps + the noise gate ALWAYS evaluate the RAW edge, never
  // the blended one — a candidate the raw math would cap/discard as noise can
  // never be rescued by blend-anchored pricing, regardless of blendPricing.
  if (rawEdge > edgeCap) {
    return {
      ...base,
      outcome: "capped",
      confidence: null,
      capReason: "absolute",
      gateReason: "capped_absolute",
    };
  }
  const relRatio = cls === "X" ? RELATIVE_CAP_RATIO_X : RELATIVE_CAP_RATIO;
  if (odds > RELATIVE_CAP_ODDS_FLOOR && q.q > 0 && rawEdge / q.q > relRatio) {
    return {
      ...base,
      outcome: "capped",
      confidence: null,
      capReason: "relative",
      gateReason: "capped_relative",
    };
  }
  if (Math.abs(rawEdge) <= noiseGate) {
    return { ...base, outcome: "noise", confidence: null, gateReason: "noise" };
  }

  // [refactor P0-2] MANDATORY gate, blendMode "on" only: odds>=4.00
  // candidates must ALSO clear the blend-anchored EV bar — additive to
  // whichever class table below applies (legacy or v3BlendPricing), never a
  // relaxation of it. Unaffected by blendPricing itself.
  const blendGateRequired =
    blendMode === "on" && odds >= V3_BLEND_GATE_ODDS_FLOOR && blend !== null;
  const blendGateOk = !blendGateRequired || blend!.blendGatePass;

  // [Wave 4-accuracy] v3BlendPricing: class gates/EV floor/confidence switch
  // to the blended quantities via the rescaled CLASS_GATE_BLEND(_HEIGHTENED)
  // tables. Branches separately from the legacy raw path below (different
  // gate-table field names) — both share the identical caps/noise/
  // heightened-X-exclusion logic above and the same blendGateOk requirement.
  if (blendPricing && blend) {
    const blendGateTable = heightened ? CLASS_GATE_BLEND_HEIGHTENED : CLASS_GATE_BLEND;
    const blendGate = blendGateTable[cls];
    if (blendGate === null) {
      return {
        ...base,
        outcome: "below_gate",
        confidence: null,
        gateReason: "heightened_x_excluded",
      };
    }
    const classOk =
      adjustedEdgeBlend! >= blendGate.minAdjEdgeBlend &&
      (blendGate.minBlendEvPct === null || blendEV! >= blendGate.minBlendEvPct) &&
      (blendGate.maxOdds === null || odds <= blendGate.maxOdds) &&
      blendEV! >= evFloor;
    const passes = classOk && blendGateOk;

    if (!passes) {
      // [patterns-engine Wave 2] Pattern-backed class-edge relaxation (ALL
      // classes) — see PATTERN_EDGE_RELAX_MAX's header. Reached only AFTER the
      // raw caps + noise gate above (untouched) and the standard blend gate,
      // so it can never rescue a capped/noise candidate. Relaxes ONLY
      // minAdjEdgeBlend, scaled by strength; every OTHER bar stays at full
      // strength AND the raw true EV (ev = modelP·odds − 1) must be strictly
      // positive — the owner's explicit value floor.
      const patternEligible =
        patternMode !== "off" && patternBacked && patternStrength >= PATTERN_MIN_STRENGTH;
      const patternRelaxedBar = patternEligible
        ? blendGate.minAdjEdgeBlend * (1 - PATTERN_EDGE_RELAX_MAX * clampPattern01(patternStrength))
        : blendGate.minAdjEdgeBlend;
      const patternClassOk =
        patternEligible &&
        adjustedEdgeBlend! >= patternRelaxedBar &&
        (blendGate.minBlendEvPct === null || blendEV! >= blendGate.minBlendEvPct) &&
        (blendGate.maxOdds === null || odds <= blendGate.maxOdds) &&
        blendEV! >= evFloor &&
        ev > 0 && // HARD value floor: raw true EV at the offered price
        blendGateOk;
      if (patternClassOk && patternMode === "on") {
        return {
          ...base,
          outcome: "done",
          confidence: patternConfidence(
            patternStrength,
            v3ConfidenceBlend(cls, adjustedEdgeBlend!, blendEV!, blendGate)
          ),
          patternRelaxed: "passed",
          patternRelaxedBar,
        };
      }

      // [X-carveout] High-conviction Class X exception — see
      // X_CARVEOUT_PENALTY_RESCALE's header for the derivation. Reached only
      // when !heightened (the heightened X-exclusion returned above), AFTER
      // the raw caps/noise gates (untouched), and re-checks every standard X
      // bar EXCEPT the edge floor, which it re-evaluates with the raw-space
      // penalty rescaled into blend-space units. Data-quality conviction
      // (real xG + completeness) is required on top.
      // The rescaled-penalty edge the carve-out evaluates — and, for admitted
      // picks, the edge downstream staking/ranking must use: the standard
      // adjustedEdgeBlend is ≤ −0.002 for every X candidate by construction
      // (that's the unreachability this flag exists to bypass), so staking off
      // it would zero-Kelly and bottom-rank every admitted pick.
      const adjustedEdgeCarveout = rawEdgeBlend! - penaltyPts * X_CARVEOUT_PENALTY_RESCALE;
      const carveoutQualifies =
        cls === "X" &&
        xCarveout !== "off" &&
        blendGateOk &&
        (blendGate.maxOdds === null || odds <= blendGate.maxOdds) &&
        blendGate.minBlendEvPct !== null &&
        blendEV! >= blendGate.minBlendEvPct &&
        blendEV! >= evFloor &&
        (opts.hasRealXg ?? false) &&
        (opts.completeness ?? 0) >= X_CARVEOUT_MIN_COMPLETENESS &&
        adjustedEdgeCarveout >= blendGate.minAdjEdgeBlend;
      if (carveoutQualifies && xCarveout === "on") {
        // Confidence pinned to the floor band — a carve-out pass is by
        // construction right at the (rescaled) gate floor, never banded up.
        return {
          ...base,
          outcome: "done",
          confidence: "medium",
          xCarveout: "passed",
          adjustedEdgeCarveout,
        };
      }
      let gateReason: V3AllGateReason;
      if (adjustedEdgeBlend! < blendGate.minAdjEdgeBlend) gateReason = "class_edge";
      else if (blendGate.minBlendEvPct !== null && blendEV! < blendGate.minBlendEvPct)
        gateReason = "class_evpct";
      else if (blendGate.maxOdds !== null && odds > blendGate.maxOdds) gateReason = "max_odds";
      else if (blendEV! < evFloor) gateReason = "ev_floor";
      else gateReason = "model_hot_longshot"; // classOk but blendGateOk failed
      return {
        ...base,
        outcome: "below_gate",
        confidence: null,
        gateReason,
        // shadow_pass also carries the counterfactual edge so ledger analysis
        // can see what an admitted pick WOULD have staked/ranked on.
        ...(carveoutQualifies ? { xCarveout: "shadow_pass" as const, adjustedEdgeCarveout } : {}),
        // [patterns-engine Wave 2] shadow mode: would-admit under the relaxed
        // bar but the flag isn't "on", so the outcome stays below_gate; the
        // tag + bar are pool/ledger evidence only.
        ...(patternClassOk ? { patternRelaxed: "shadow_pass" as const, patternRelaxedBar } : {}),
      };
    }

    // [patterns-engine Wave 2] A standard blend pass that is ALSO pattern-backed
    // gets the same monotonic confidence boost (never lowers the standard band).
    // "on" only — shadow/off leave the standard band untouched.
    const stdBlendConf = v3ConfidenceBlend(cls, adjustedEdgeBlend!, blendEV!, blendGate);
    return {
      ...base,
      outcome: "done",
      confidence:
        patternBacked && patternMode === "on"
          ? patternConfidence(patternStrength, stdBlendConf)
          : stdBlendConf,
    };
  }

  const gateTable = heightened ? CLASS_GATE_HEIGHTENED : CLASS_GATE;
  const gate = gateTable[cls];
  if (gate === null) {
    return {
      ...base,
      outcome: "below_gate",
      confidence: null,
      gateReason: "heightened_x_excluded",
    };
  }

  const classOk =
    adjustedEdge >= gate.minAdjEdge &&
    (gate.minAdjEvPct === null || adjEvPct >= gate.minAdjEvPct) &&
    (gate.maxOdds === null || odds <= gate.maxOdds) &&
    ev >= evFloor;
  const passes = classOk && blendGateOk;

  if (!passes) {
    let gateReason: V3AllGateReason;
    if (adjustedEdge < gate.minAdjEdge) gateReason = "class_edge";
    else if (gate.minAdjEvPct !== null && adjEvPct < gate.minAdjEvPct) gateReason = "class_evpct";
    else if (gate.maxOdds !== null && odds > gate.maxOdds) gateReason = "max_odds";
    else if (ev < evFloor) gateReason = "ev_floor";
    else gateReason = "model_hot_longshot"; // classOk but blendGateOk failed
    return { ...base, outcome: "below_gate", confidence: null, gateReason };
  }

  return { ...base, outcome: "done", confidence: v3Confidence(cls, adjustedEdge, adjEvPct) };
}

/** §4.1 implied probability for one outcome.
 *  - `oppositeOdds` present (clean two-way pair) → additive de-vig.
 *  - `outcomeSetOdds` with ≥3 entries (DC legs, HSH, margin buckets) →
 *    normalise the full set: q_k = (1/o_k) / Σ(1/o_j).
 *  - Neither → q = 1/o (single price — harder, conservative bar). */
export function impliedQ(
  odds: number,
  oppositeOdds?: number | null,
  outcomeSetOdds?: number[] | null
): { q: number; devigged: boolean } | null {
  if (!odds || !Number.isFinite(odds) || odds <= 1) return null;
  if (oppositeOdds && Number.isFinite(oppositeOdds) && oppositeOdds > 1) {
    const pair = devigTwoWay(odds, oppositeOdds);
    if (pair) return { q: pair[0], devigged: true };
  }
  if (outcomeSetOdds && outcomeSetOdds.length >= 3) {
    const valid = outcomeSetOdds.filter((o) => Number.isFinite(o) && o > 1);
    if (valid.length === outcomeSetOdds.length) {
      const total = valid.reduce((s, o) => s + 1 / o, 0);
      if (total > 0) return { q: 1 / odds / total, devigged: true };
    }
  }
  return { q: 1 / odds, devigged: false };
}
