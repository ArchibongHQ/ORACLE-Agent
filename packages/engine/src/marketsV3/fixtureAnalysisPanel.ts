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

import { resolveRho } from "../goalsV3/lambda.js";
import { devigThreeWay, devigTwoWay } from "../markets/devig.js";
import { poissonPMF } from "../math/index.js";
import {
  CORNERS_R_DEFAULT,
  clampCornersDispersion,
  nbTailOver,
  nbTailUnder,
} from "./engines/corners.js";
import { V3_FIRST_HALF_SHARE_DEFAULT } from "./engines/half.js";
import { buildV3Grid, buildV3HalfGrid, resultProbs, sumWhere } from "./grid.js";
import type { PatternInput } from "./patterns.js";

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
function expectedGoals(input: PatternInput): { expHome: number; expAway: number } {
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

  const { expHome, expAway } = expectedGoals(input);
  const rho = resolveRho(league ?? input.league ?? "");
  const grid = buildV3Grid(expHome, expAway, rho);
  const halfGrid = buildV3HalfGrid(
    expHome * V3_FIRST_HALF_SHARE_DEFAULT,
    expAway * V3_FIRST_HALF_SHARE_DEFAULT
  );

  const rp = resultProbs(grid);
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

  const hfProbs = resultProbs(halfGrid);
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
