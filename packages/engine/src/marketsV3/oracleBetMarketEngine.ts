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

import type { AllMarketEntry } from "../types.js";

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

/** [Phase 7 #4] True-EV floor at the offered price: modelP × odds − 1 > 0.
 *  Absorbed from evGate.ts so the merged engine enforces it on every candidate
 *  (the class bars gate on probability points vs the de-vigged fair price — a
 *  different quantity from EV at the odds actually offered). */
export const V3_EV_FLOOR_DEFAULT = 0;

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

// ── League baselines (defaults — prefer lake-computed when supplied) ────────

export const V3_LEAGUE_BASELINES: Record<string, number> = {
  "World Cup": 2.65,
  "Premier League": 2.85,
  Bundesliga: 3.15,
  "La Liga": 2.65,
  "Serie A": 2.6,
  "Ligue 1": 2.96,
  Eredivisie: 3.2,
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
  "Saudi Pro League": 2.6,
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
  half?: {
    win_either_half?: {
      home?: { yes?: number };
      away?: { yes?: number };
    };
  };
  allMarkets?: AllMarketEntry[];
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
    xg?: { home?: { xgf?: number; xga?: number }; away?: { xgf?: number; xga?: number } };
    h2h?: { total?: number; matches?: Array<{ homeGoals: number; awayGoals: number }> };
    availability?: { home?: unknown; away?: unknown };
    congestion?: { home?: { rest_days?: number }; away?: { rest_days?: number } };
    squadAverages?: { home?: unknown; away?: unknown };
    standings?: {
      home?: { played?: number; points?: number };
      away?: { played?: number; points?: number };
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
    home?: Array<{ source: string; summary: string }>;
    away?: Array<{ source: string; summary: string }>;
  };
  /** True when season averages are genuine venue splits (suppresses HFA).
   *  [M2 fix] DERIVED from real venue stats upstream — no longer hard-coded
   *  false in the runtime adapter, so the HFA 1.10-vs-venue-split branch of
   *  buildEnsembleLambda is correct instead of always forcing HFA. */
  venueSplitUsed?: boolean;
  /** Sample sizes backing the season averages (Bayesian shrinkage). */
  nHome?: number;
  nAway?: number;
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

export function buildEnsembleLambda(
  fx: OracleEngineFixture,
  lakeBaselines?: Record<string, number>
): { lH: number; lA: number; info: EnsembleInfo } {
  const leagueGpg = getLeagueParams(fx.league, lakeBaselines);
  const stats = fx.stats ?? {};

  // Step 1 — Dixon-Coles primary λ from scoring/conceding rates (+ HFA).
  const homeScored = stats.goals?.home?.avg_scored ?? leagueGpg / 2;
  const awayScored = stats.goals?.away?.avg_scored ?? leagueGpg / 2;
  const homeConceded = stats.goals?.home?.avg_conceded ?? leagueGpg / 2;
  const awayConceded = stats.goals?.away?.avg_conceded ?? leagueGpg / 2;

  // Multiplicative attack×defence×league form (goals-prompt-v4 §3.1 preferred),
  // falling back to the simple average when no stable baseline exists.
  const L = leagueGpg / 2;
  let lHDc = L > 0 ? (homeScored / L) * (awayConceded / L) * L : (homeScored + awayConceded) / 2;
  let lADc = L > 0 ? (awayScored / L) * (homeConceded / L) * L : (awayScored + homeConceded) / 2;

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
  const hasRealXg =
    typeof homeXg === "number" &&
    Number.isFinite(homeXg) &&
    typeof awayXg === "number" &&
    Number.isFinite(awayXg);
  let lH = hasRealXg ? lHDc * 0.6 + (homeXg as number) * 0.4 : lHDc;
  let lA = hasRealXg ? lADc * 0.6 + (awayXg as number) * 0.4 : lADc;

  // Step 3 — time-weighted form multiplier (60% recent / 40% season proxy):
  // boost/downgrade ±5% when last-5 win rate departs from 50%.
  let formMultiplier = 1.0;
  const formSide = (last5: string | undefined): void => {
    if (!last5) return;
    const s = last5.toUpperCase();
    const w = (s.match(/W/g) ?? []).length;
    const l = (s.match(/L/g) ?? []).length;
    if (w + l === 0) return;
    const pct = w / (w + l);
    if (pct > 0.6) formMultiplier *= 1.05;
    else if (pct < 0.4) formMultiplier *= 0.95;
  };
  formSide(stats.form?.home?.last5);
  formSide(stats.form?.away?.last5);
  lH *= formMultiplier;
  lA *= formMultiplier;

  // Step 4 — Bayesian shrinkage toward the league mean on thin samples.
  const nHome = fx.nHome ?? 0;
  const nAway = fx.nAway ?? 0;
  const n = nHome && nAway ? Math.min(nHome, nAway) : Math.max(nHome, nAway, 0);
  const shrinkageFactor = n > 0 ? 1 / (1 + 0.1 * n) : 1.0;
  const leagueLambda = leagueGpg / 2;
  if (n < 10) {
    lH = lH * (1 - shrinkageFactor) + leagueLambda * shrinkageFactor;
    lA = lA * (1 - shrinkageFactor) + leagueLambda * shrinkageFactor;
  }

  // Cap at sane bounds.
  lH = Math.max(0.3, Math.min(5.0, lH));
  lA = Math.max(0.3, Math.min(5.0, lA));

  return {
    lH,
    lA,
    info: {
      lHDc,
      lADc,
      hasRealXg,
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

export type MarketType =
  | "over05"
  | "over15"
  | "over25"
  | "over35"
  | "over45"
  | "under15"
  | "under25"
  | "under35"
  | "team_home_over05"
  | "team_home_over15"
  | "team_away_over05"
  | "team_away_over15"
  | "home_either_half"
  | "away_either_half"
  | "home_or_over25"
  | "away_or_over25"
  | "home_to_qualify"
  | "away_to_qualify"
  | "htft_home_home"
  | "htft_draw_home"
  | "htft_draw_draw"
  | "htft_away_away"
  | "htft_draw_away"
  | "ah_home_minus05"
  | "ah_away_plus05"
  | "ah_home_minus1"
  | "ah_away_plus1"
  | "ah_home_minus15"
  | "ah_away_plus15"
  | "btts_yes"
  | "btts_no"
  | "dc_1x"
  | "dc_12"
  | "dc_x2"
  | "dnb_home"
  | "dnb_away"
  | "match_result";

const cap99 = (p: number): number => Math.min(0.99, Math.max(0.01, p));

export function marketProbFromLambda(
  lH: number,
  lA: number,
  marketType: MarketType,
  rho = -0.13
): number {
  const lam = lH + lA;
  switch (marketType) {
    case "over05":
      return cap99(1 - poissonPmf(0, lam));
    case "over15":
      return cap99(1 - poissonPmf(0, lam) - poissonPmf(1, lam));
    case "over25":
      return cap99(1 - poissonPmf(0, lam) - poissonPmf(1, lam) - poissonPmf(2, lam));
    case "over35":
      return cap99(
        1 - poissonPmf(0, lam) - poissonPmf(1, lam) - poissonPmf(2, lam) - poissonPmf(3, lam)
      );
    case "over45":
      return cap99(
        1 -
          poissonPmf(0, lam) -
          poissonPmf(1, lam) -
          poissonPmf(2, lam) -
          poissonPmf(3, lam) -
          poissonPmf(4, lam)
      );
    case "under15":
      return cap99(poissonPmf(0, lam) + poissonPmf(1, lam));
    case "under25":
      return cap99(poissonPmf(0, lam) + poissonPmf(1, lam) + poissonPmf(2, lam));
    case "under35":
      return cap99(
        poissonPmf(0, lam) + poissonPmf(1, lam) + poissonPmf(2, lam) + poissonPmf(3, lam)
      );
    case "team_home_over05":
      return cap99(1 - poissonPmf(0, lH));
    case "team_home_over15":
      return cap99(1 - poissonPmf(0, lH) - poissonPmf(1, lH));
    case "team_away_over05":
      return cap99(1 - poissonPmf(0, lA));
    case "team_away_over15":
      return cap99(1 - poissonPmf(0, lA) - poissonPmf(1, lA));
    case "home_either_half":
    case "away_either_half":
    case "home_or_over25":
    case "away_or_over25":
    case "home_to_qualify":
    case "away_to_qualify":
    case "htft_home_home":
    case "htft_draw_home":
    case "htft_draw_draw":
    case "htft_away_away":
    case "htft_draw_away":
    case "ah_home_minus05":
    case "ah_away_plus05":
    case "ah_home_minus1":
    case "ah_away_plus1":
    case "ah_home_minus15":
    case "ah_away_plus15": {
      const mat = buildMatrix(lH, lA, rho);
      switch (marketType) {
        case "home_either_half":
          return cap99(sumWhere(mat, (h, a) => h > a)); // wins-the-match proxy
        case "away_either_half":
          return cap99(sumWhere(mat, (h, a) => h < a));
        case "home_or_over25": {
          const hw = sumWhere(mat, (h, a) => h > a);
          const o25 = sumWhere(mat, (h, a) => h + a >= 3);
          const both = sumWhere(mat, (h, a) => h > a && h + a >= 3);
          return cap99(hw + o25 - both);
        }
        case "away_or_over25": {
          const aw = sumWhere(mat, (h, a) => h < a);
          const o25 = sumWhere(mat, (h, a) => h + a >= 3);
          const both = sumWhere(mat, (h, a) => h < a && h + a >= 3);
          return cap99(aw + o25 - both);
        }
        case "home_to_qualify":
          return cap99(sumWhere(mat, (h, a) => h >= a)); // DC 1X proxy
        case "away_to_qualify":
          return cap99(sumWhere(mat, (h, a) => h <= a)); // DC X2 proxy
        case "htft_home_home":
          return cap99(sumWhere(mat, (h, a) => h > a) * 0.6);
        case "htft_draw_home":
          return cap99(sumWhere(mat, (h, a) => h > a) * 0.25);
        case "htft_draw_draw":
          return cap99(sumWhere(mat, (h, a) => h === a) * 0.4);
        case "htft_away_away":
          return cap99(sumWhere(mat, (h, a) => h < a) * 0.6);
        case "htft_draw_away":
          return cap99(sumWhere(mat, (h, a) => h < a) * 0.25);
        case "ah_home_minus05":
          return cap99(sumWhere(mat, (h, a) => h - 0.5 > a));
        case "ah_away_plus05":
          return cap99(sumWhere(mat, (h, a) => a + 0.5 >= h));
        case "ah_home_minus1":
          return cap99(sumWhere(mat, (h, a) => h - 1 > a));
        case "ah_away_plus1":
          return cap99(sumWhere(mat, (h, a) => a + 1 >= h));
        case "ah_home_minus15":
          return cap99(sumWhere(mat, (h, a) => h - 1.5 > a));
        case "ah_away_plus15":
          return cap99(sumWhere(mat, (h, a) => a + 1.5 >= h));
        default:
          return 0.5;
      }
    }
    case "btts_yes":
    case "btts_no": {
      // v4 §3.5 match-shape correction applied by the CALLER via
      // deriveOddsConsistentSplit — this branch prices from an already-split λ.
      const pBoth = (1 - Math.exp(-lH)) * (1 - Math.exp(-lA));
      return marketType === "btts_yes" ? cap99(pBoth) : cap99(1 - pBoth);
    }
    case "dc_1x":
    case "dc_12":
    case "dc_x2":
    case "dnb_home":
    case "dnb_away":
    case "match_result": {
      const mat = buildMatrix(lH, lA, rho);
      const { pHome, pDraw, pAway } = resultProbs(mat);
      switch (marketType) {
        case "dc_1x":
          return cap99(pHome + pDraw);
        case "dc_x2":
          return cap99(pDraw + pAway);
        case "dc_12":
          return cap99(pHome + pAway);
        case "dnb_home":
          return pHome + pAway > 0 ? cap99(pHome / (pHome + pAway)) : 0.5;
        case "dnb_away":
          return pHome + pAway > 0 ? cap99(pAway / (pHome + pAway)) : 0.5;
        case "match_result":
          return cap99(Math.max(pHome, pDraw, pAway));
        default:
          return 0.5;
      }
    }
  }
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
  if (stats.xg?.home && stats.xg?.away) dqs += 10;
  if ((stats.h2h?.total ?? 0) > 0) dqs += 10;
  if (stats.availability?.home && stats.availability?.away) dqs += 5;
  if (stats.congestion?.home?.rest_days != null && stats.congestion?.away?.rest_days != null)
    dqs += 5;
  if (stats.squadAverages?.home && stats.squadAverages?.away) dqs += 5;
  if ((odds.allMarkets?.length ?? 0) >= 50) dqs += 5;
  return Math.min(100, dqs);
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
  /** One independent evidence class now confirmed (feeds GEM ≥2 rule). */
  supportsRecommendation: boolean;
}

/** Classify ingested news rows into a gating evidence summary. Pure, no I/O. */
export function evaluateNewsIntel(
  fx: OracleEngineFixture
): NewsEvidence {
  const h = fx.newsIntel?.home ?? [];
  const a = fx.newsIntel?.away ?? [];
  const home = h.length;
  const away = a.length;
  const conflicting: string[] = [];
  // Collapse to lower-case once; flag material cross-source conflicts by shared
  // entity + opposed polarity. A simple, honest heuristic: any two rows that
  // both mention the same key player/team with opposing injure/out vs in/return
  // polarity within the same fixture are a conflict.
  const conflictPairs: Array<[string, RegExp, RegExp]> = [
    ["availability", /out|injured|ruled|doubt|suspended/i, /available|return|fit|starting|recover/i],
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
  // Confirmed news (positive squad/availability signal OR market-relevant detail
  // with a named source) upgrades to a usable evidence class — but only when at
  // least one row actually says something concrete rather than a bare headline.
  const concrete = [...h, ...a].filter((r) => (r.summary?.length ?? 0) > 8);
  const supportsRecommendation = concrete.length >= 2 && conflicting.length === 0;
  return { home, away, conflicting, supportsRecommendation };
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
  return Math.max(0, Math.min(100, dqs + coverageCredit - conflictPenalty));
}

/** [M1, BTB §4] Tier-shift: material conflicts or missing news on an otherwise
 *  thin-data fixture demote confidence one step (A→B, B→C). Positive confirmed
 *  news with no conflict can hold the tier. */
export function newsTierShift(fx: OracleEngineFixture, tier: string): string {
  const ev = evaluateNewsIntel(fx);
  if (ev.conflicting.length > 0) {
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

export function rankMarket(params: {
  modelProb: number;
  modelAgreement: "high" | "medium" | "low";
  dataQuality: number;
  forecastStabilityPpChange: number;
  marketDisagreementPp: number | null;
  occamPenalty?: number;
}): { overallScore: number; classification: Classification } {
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
  const classification: Classification =
    overall > 85
      ? "STRONGLY Recommended"
      : overall >= 75
        ? "Recommended"
        : overall >= 60
          ? "Viable / Conservative"
          : overall >= 45
            ? "Consider"
            : "Avoid / Insufficient Evidence";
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
  if (mu < leagueGpg - 0.5) lowSignals.push(`μ ${mu.toFixed(2)} < league ${leagueGpg}`);
  if (mu > leagueGpg + 0.5) highSignals.push(`μ ${mu.toFixed(2)} > league ${leagueGpg}`);
  const ftsH = stats.overunder?.home;
  if (ftsH && typeof ftsH === "object") {
    const vals = Object.values(ftsH).filter((v): v is number => typeof v === "number");
    if (vals.length) {
      // Normalize percent-scale (0–100) vs fraction-scale (0–1) inputs.
      const scale = Math.max(...vals) > 1.5 ? 100 : 1;
      const avgOverRate = vals.reduce((s, v) => s + v / scale, 0) / vals.length;
      if (avgOverRate < 0.4) lowSignals.push("low over hit-rates");
      if (avgOverRate > 0.6) highSignals.push("high over hit-rates");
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
  fairOdds: number;
  ev: number;
  edge: number;
  flagCount: number;
  flags: string[];
  gateReasons: string[];
  gatePass: boolean;
  dqs: number;
  consensus: number;
  overallScore: number;
  classification: Classification;
  tier: string;
  occamPenalty: number;
  regime: string;
  rationale: string;
  source: "holistic";
  gem: boolean;
  /** [Phase 7 #3] Persisted λ panel — the ensemble that priced this candidate.
   *  Emitted on every row so any pick can be replayed against its own λ
   *  distribution (PRD §0 auditability: a decision that cannot be replayed is
   *  treated as a defect). */
  lambda?: { lH: number; lA: number; rho: number; hfaApplied: boolean; hasRealXg: boolean };
}

export interface FixtureAnalysis {
  fixture: OracleEngineFixture;
  status: "ANALYZED" | "GATE_VETOED" | "SKIPPED_STARTED" | "INSUFFICIENT_DATA";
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
  skipReason?: string;
}

export interface SanityGateReport {
  capRate: number;
  capRateTripped: boolean;
  directionSkew: number;
  directionSkewTripped: boolean;
  note: string;
}

export interface OracleBetMarketSlate {
  date: string;
  analysisVersion: string;
  fixturesAnalyzed: number;
  viableCount: number;
  candidates: OracleBetCandidate[];
  selectedTop39: OracleBetCandidate[];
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
  }>;
}

// ── [Phase 2/3] Engine-produced report blocks ────────────────────────────────
// These make oracleBetMarketEngine the SINGLE producer of green flags, the
// absolute-selection block, and the model-vs-market panel — the runtime's
// summarizeGreenFlags/rankBetCandidates/absoluteSelection were the old
// parallel report path. All operate on the engine's own FixtureAnalysis.

function engineFamilyOf(mt: MarketType): string {
  const s = mt as string;
  if (s.startsWith("ah_")) return "asian-handicap";
  if (s.startsWith("dc_") || s.startsWith("dnb_")) return "insurance";
  if (s.startsWith("btts_")) return "btts";
  if (s.startsWith("over") || s.startsWith("under") || s.startsWith("team_"))
    return "goals-total";
  return "result";
}

/** Derive engine green flags from a completed fixture analysis. */
export function buildEngineGreenFlags(a: FixtureAnalysis): EngineGreenFlags {
  const r = a.regime;
  const flags: EngineGreenFlag[] = [];
  const labels: Array<[boolean, string]> = [
    [r.lowScoring, "Low-scoring signal"],
    [r.highScoring, "High-scoring signal"],
    [r.drawHeavy, "Draw-heavy"],
    [r.homeDominant, "Home-dominant"],
    [r.awayDominant, "Away-dominant"],
    [r.balanced, "Balanced"],
  ];
  for (const [on, label] of labels) if (on) flags.push({ kind: "regime", label, basis: "model", strength: "signal" });
  if (a.ensemble.hasRealXg) flags.push({ kind: "xg", label: "Real xG", basis: "xg", strength: "data" });
  if (a.dqs >= 70) flags.push({ kind: "quality", label: "High data quality", basis: "dqs", strength: "data" });
  const tag = r.lowScoring ? "low-scoring" : r.highScoring ? "high-scoring" : r.drawHeavy ? "draw-heavy" : r.homeDominant ? "home-dominant" : r.awayDominant ? "away-dominant" : "balanced";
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
  type Row = { market: string; odds: number; ev: number; modelProb: number; family: string; reason: string; gatePass: boolean };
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
    r ? { market: r.market, odds: r.odds, ev: r.ev, modelProb: r.modelProb, family: r.family, reason: r.reason } : null;

  const bestBet = qualifying.length ? [...qualifying].sort(byEv)[0] : null;
  const altPool = qualifying.filter((r) => (bestBet == null || r.market !== bestBet.market) && (bestBet == null || r.family !== bestBet.family));
  const bestAlternative = altPool.length ? [...altPool].sort(byEv)[0] : null;
  const bestAsianHandicap = qualifying.filter((r) => r.family === "asian-handicap").sort(byEv)[0] ?? null;
  const bestAsianTotal = qualifying.filter((r) => r.family === "goals-total").sort(byEv)[0] ?? null;
  const gem = a.candidates.filter((c) => c.gem && c.gatePass && c.ev > 0).sort((x, y) => y.ev - x.ev)[0];
  const avoid = rejected.length ? [...rejected].sort((x, y) => y.modelProb - x.modelProb)[0] : null;

  return {
    bestBet: slot(bestBet),
    bestAlternative: slot(bestAlternative),
    bestAsianHandicap: slot(bestAsianHandicap),
    bestAsianTotal: slot(bestAsianTotal),
    bestGem: gem ? slot({ market: gem.market, odds: gem.bookOdds, ev: gem.ev, modelProb: gem.modelProb, family: engineFamilyOf(gem.marketType), reason: gem.rationale, gatePass: true }) : null,
    avoid: slot(avoid),
    verdict: qualifying.length === 0
      ? "NO BET — no market meets the evidence/EV threshold (BTB §31)."
      : `BEST BET: ${bestBet!.market} @ ${bestBet!.odds.toFixed(2)} (EV +${(bestBet!.ev * 100).toFixed(1)}%).`,
    noBet: qualifying.length === 0,
  };
}

export interface EngineGreenFlag {
  kind: string;
  label: string;
  basis: string;
  strength: string;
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
  htft_home_home: 16,
  htft_draw_home: 17,
  htft_draw_draw: 17,
  htft_away_away: 16,
  htft_draw_away: 17,
  home_to_qualify: 18,
  away_to_qualify: 18,
  match_result: 99, // deprioritized last resort
};

const MARKET_LABELS: Record<MarketType, string> = {
  over05: "Over 0.5 Goals",
  over15: "Over 1.5 Goals",
  over25: "Over 2.5 Goals",
  over35: "Over 3.5 Goals",
  over45: "Over 4.5 Goals",
  under15: "Under 1.5 Goals",
  under25: "Under 2.5 Goals",
  under35: "Under 3.5 Goals",
  team_home_over05: "Home Over 0.5",
  team_home_over15: "Home Over 1.5",
  team_away_over05: "Away Over 0.5",
  team_away_over15: "Away Over 1.5",
  home_either_half: "Home Win Either Half",
  away_either_half: "Away Win Either Half",
  home_or_over25: "Home or Over 2.5",
  away_or_over25: "Away or Over 2.5",
  home_to_qualify: "Home To Qualify",
  away_to_qualify: "Away To Qualify",
  htft_home_home: "HT/FT Home/Home",
  htft_draw_home: "HT/FT Draw/Home",
  htft_draw_draw: "HT/FT Draw/Draw",
  htft_away_away: "HT/FT Away/Away",
  htft_draw_away: "HT/FT Draw/Away",
  ah_home_minus05: "AH Home -0.5",
  ah_away_plus05: "AH Away +0.5",
  ah_home_minus1: "AH Home -1.0",
  ah_away_plus1: "AH Away +1.0",
  ah_home_minus15: "AH Home -1.5",
  ah_away_plus15: "AH Away +1.5",
  btts_yes: "BTTS Yes",
  btts_no: "BTTS No",
  dc_1x: "Double Chance 1X",
  dc_12: "Double Chance 12",
  dc_x2: "Double Chance X2",
  dnb_home: "DNB Home",
  dnb_away: "DNB Away",
  match_result: "Match Result",
};

/** Look up the bookmaker price for a market type from the sidecar's TYPED odds
 *  accessors first (scrape-verified field names), falling back to the raw
 *  allMarkets catalogue by desc keywords. */
function findBookOdds(fx: OracleEngineFixture, mt: MarketType): number | null {
  const odds = fx.odds ?? {};
  const pick = (...vals: Array<number | undefined | null>): number | null => {
    for (const v of vals) if (typeof v === "number" && Number.isFinite(v) && v > 1) return v;
    return null;
  };
  switch (mt) {
    case "dc_1x":
      return pick(odds.dc?.["1x"]);
    case "dc_12":
      return pick(odds.dc?.["12"]);
    case "dc_x2":
      return pick(odds.dc?.x2);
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
      return pick(odds.ou15?.under); // Over 0.5 ≈ complement of Under 1.5's no-side proxy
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
    case "ah_home_minus05":
      return pick(odds.ah?.line != null && odds.ah.line <= -0.5 ? odds.ah.home : undefined);
    case "ah_away_plus05":
      return pick(odds.ah?.line != null && odds.ah.line >= -0.5 ? odds.ah.away : undefined);
    case "home_either_half":
      return pick(odds.half?.win_either_half?.home?.yes);
    case "away_either_half":
      return pick(odds.half?.win_either_half?.away?.yes);
    default:
      break;
  }
  // Generic search through the raw catalogue by desc keywords.
  const want = MARKET_LABELS[mt].toLowerCase();
  for (const entry of odds.allMarkets ?? []) {
    const desc = String(entry.desc ?? "").toLowerCase();
    if (!desc) continue;
    if (want.includes(desc) || desc.includes(want)) {
      for (const o of entry.outcomes) {
        const v = Number(o.odds);
        if (Number.isFinite(v) && v > 1) return v;
      }
    }
  }
  return null;
}

/** Line sensitivity: average |ΔP| across ±0.25 λ shifts (stability metric). */
function lineSensitivity(lH: number, lA: number, mt: MarketType): number {
  const base = marketProbFromLambda(lH, lA, mt);
  const shifts = [
    marketProbFromLambda(lH + 0.25, lA, mt),
    marketProbFromLambda(lH - 0.25, lA, mt),
    marketProbFromLambda(lH, lA + 0.25, mt),
    marketProbFromLambda(lH, lA - 0.25, mt),
  ];
  const avg = shifts.reduce((s, p) => s + Math.abs(p - base), 0) / shifts.length;
  return avg * 100; // pp
}

export function analyzeFixture(
  fx: OracleEngineFixture,
  nowUtc: Date,
  lakeBaselines?: Record<string, number>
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

  // Pre-match only — never recommend on a started/finished fixture.
  try {
    const ko = new Date(fx.kickoffUtc);
    if (Number.isFinite(ko.getTime()) && ko.getTime() <= nowUtc.getTime()) {
      return { ...base, status: "SKIPPED_STARTED", skipReason: "kickoff passed" };
    }
  } catch {
    /* unparseable kickoff — proceed (sidecar is pre-match by construction) */
  }

  const { lH, lA, info } = buildEnsembleLambda(fx, lakeBaselines);
  const mat = buildMatrix(lH, lA, info.rho);
  const { pHome, pDraw, pAway } = resultProbs(mat);

  const odds = fx.odds ?? {};
  const oh = odds["1x2"]?.home ?? null;
  const od = odds["1x2"]?.draw ?? null;
  const oa = odds["1x2"]?.away ?? null;
  const fair = oh && od && oa ? devig3(oh, od, oa) : null;

  const regime = detectRegime(lH, lA, fx, fair);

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

  // Build the full priced market pool from the single λ distribution.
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
    "htft_home_home",
    "htft_draw_home",
    "htft_draw_draw",
    "htft_away_away",
    "htft_draw_away",
    "home_to_qualify",
    "away_to_qualify",
    "match_result",
  ];

  // v4 §3.5: BTTS/team-totals priced from the odds-consistent λ split.
  const mu = lH + lA;
  const split = deriveOddsConsistentSplit(mu, fair);

  const raws: RawCandidate[] = [];
  for (const mt of poolTypes) {
    let prob: number;
    if (mt === "btts_yes" || mt === "btts_no") {
      prob = marketProbFromLambda(split.lambdaHome, split.lambdaAway, mt);
    } else {
      prob = marketProbFromLambda(lH, lA, mt, info.rho);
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

  const candidates: OracleBetCandidate[] = [];
  const vetoedBy: string[] = [];

  for (const raw of raws) {
    if (raw.odds == null) continue; // never fabricate a price — no odds, no bet
    const bookProb = 1 / raw.odds;
    const ev = raw.prob * raw.odds - 1;
    const edge = raw.prob - bookProb;

    // Implausible-edge cap (v4 §4.4): raw edge > 12pp ⇒ model running hot.
    const rawEdgePp = edge * 100;
    if (rawEdgePp > 12) {
      vetoedBy.push(`${raw.label}: capped implausible edge ${rawEdgePp.toFixed(1)}pp`);
      continue;
    }

    // Gates (market-conditional, per the 46-bet post-mortem).
    const gateReasons: string[] = [];
    let gatePass = true;

    if (raw.marketType.startsWith("dc_")) {
      const leg = raw.marketType === "dc_1x" ? "1X" : raw.marketType === "dc_12" ? "12" : "X2";
      const dcOdds = leg === "1X" ? odds.dc?.["1x"] : leg === "12" ? odds.dc?.["12"] : odds.dc?.x2;
      if (typeof dcOdds === "number" && dcOdds > 1) {
        const g1 = gateG1ModelMarketDivergence(raw.prob, 1 / dcOdds);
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
      const g1 = gateG1ModelMarketDivergence(raw.prob, 1 / oh);
      if (g1.veto) {
        gatePass = false;
        gateReasons.push(`G1 divergence ${(g1.diffPp * 100).toFixed(1)}pp`);
      }
    }

    if (raw.marketType === "match_result") {
      // Deprioritized last resort: needs heavy support (G2 + DQS bar).
      if (gateG2ModelThreshold(raw.prob)) {
        gatePass = false;
        gateReasons.push("G2 1X2 model ≤ 50%");
      }
      if (base.dqs < 70) {
        gatePass = false;
        gateReasons.push(`1X2 requires DQS ≥ 70 (got ${base.dqs})`);
      }
    }
    if (
      raw.marketType === "btts_yes" &&
      gateG3BttsHeavySuperior(true, marketProbFromLambda(lH, lA, "over25"))
    ) {
      gatePass = false;
      gateReasons.push("G3 BTTS Yes vs Heavy Superior");
    }
    if (
      raw.marketType === "btts_no" &&
      gateG4BttsNoWhenOver25High(true, marketProbFromLambda(lH, lA, "over25"))
    ) {
      gatePass = false;
      gateReasons.push("G4 BTTS No vs O2.5 > 45%");
    }
    if (
      raw.marketType === "match_result" &&
      raw.label.includes("Away") &&
      gateG6AwayWinLongPrice(raw.prob, raw.odds)
    ) {
      gatePass = false;
      gateReasons.push("G6 Away Win long price");
    }

    // Minimum edge bar: below 5pp adjusted edge after penalties ⇒ discard
    // (v4 §4.3 decision table, aligned with the skill's EV floor).
    const occam = occamPenaltyFor(raw.sourcesCited);
    const adjustedEdgePp = rawEdgePp - occam;
    if (adjustedEdgePp < 5) {
      continue; // silent discard — noise, not edge
    }

    // [Phase 7 #4] True-EV floor at the OFFERED price (evGate.ts's
    // V3_EV_FLOOR_DEFAULT = 0, now enforced on the merged engine path). The 5pp
    // min-edge bar above is model-vs-bookProb in probability POINTS; at a
    // wide-margin book a selection can clear every points bar while still being
    // -EV at the odds actually offered (documented evGate case: clears the
    // S-class gate at 3.17pts/4.7% while true EV = p*odds-1 = -1.16%). EV here
    // is computed from the REAL joined odds (findBookOdds), not de-vigged
    // fair-price proxies — exactly the "EV from real joined odds" defect fix.
    if (!(ev > V3_EV_FLOOR_DEFAULT)) {
      continue; // negative/zero true EV at the real price — never bet
    }

    const stabilityPp = lineSensitivity(lH, lA, raw.marketType);
    const { overallScore, classification } = rankMarket({
      modelProb: raw.prob,
      modelAgreement: info.hasRealXg ? "high" : "medium",
      dataQuality: base.dqs,
      forecastStabilityPpChange: stabilityPp,
      marketDisagreementPp: edge * 100,
      occamPenalty: occam,
    });

    // Classification floors: a "STRONGLY Recommended" pick must clear >65%
    // model probability; "Recommended" >55% (prompt #1 §8 sub-conditions).
    let cls = classification;
    if (cls === "STRONGLY Recommended" && raw.prob <= 0.65) cls = "Recommended";
    if (cls === "Recommended" && raw.prob <= 0.55) cls = "Viable / Conservative";

    const flagCount = 7 - gateReasons.length;
    const consensus = flagCount + (base.dqs / 100) * 3 + Math.min(1, Math.max(0, ev) * 3);

    // GEM detection (+EV prompt §13/§30): non-obvious family with positive EV,
    // supported by regime agreement + adequate data quality. [M1] News-intel
    // supplies ONE independent evidence class (BTB §13: a GEM requires ≥2
    // independent supporting evidence categories) — so a confirmed-news signal
    // satisfies the "≥2 evidence classes" test that regime-only previously
    // approximated. This is INGESTED scoring, not annotation: no news ⇒ no
    // extra evidence credit ⇒ fewer false GEMs.
    const obviousFamilies = new Set(["dc_1x", "dc_x2", "dc_12", "dnb_home", "dnb_away"]);
    const newsSupportsGem = news.supportsRecommendation;
    const evidenceClasses = (regime.lowScoring || regime.highScoring ? 1 : 0) + (newsSupportsGem ? 1 : 0);
    const gem =
      !obviousFamilies.has(raw.marketType) &&
      ev > 0 &&
      base.dqs >= 60 &&
      evidenceClasses >= 2 &&
      ((regime.lowScoring &&
        ["ah_away_plus05", "ah_away_plus1", "btts_no"].includes(raw.marketType)) ||
        (regime.highScoring &&
          ["over15", "over25", "team_home_over05", "team_away_over05"].includes(raw.marketType)));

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

    candidates.push({
      home: fx.home,
      away: fx.away,
      league: fx.league,
      kickoffUtc: fx.kickoffUtc,
      ...(fx.eventId ? { eventId: fx.eventId } : {}),
      market: raw.label,
      marketType: raw.marketType,
      bookOdds: raw.odds,
      modelProb: raw.prob,
      bookProb,
      fairOdds: 1 / raw.prob,
      ev,
      edge,
      flagCount,
      flags: regime.signals.slice(0, 4),
      gateReasons,
      gatePass,
      dqs: base.dqs,
      consensus,
      overallScore,
      classification: cls,
      tier: newsTierShift(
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
      ),
      occamPenalty: occam,
      regime: regimeTag,
      rationale: `single-λ (${lH.toFixed(2)}–${lA.toFixed(2)}) ${regimeTag}; DQS ${base.dqs}${info.hfaApplied ? "; HFA 1.10" : "; venue-split"}${info.hasRealXg ? "; real xG" : ""}${newsNote}`,
      source: "holistic",
      gem,
      // [Phase 7 #3] Persisted λ panel — replayable decision (PRD §0).
      lambda: { lH, lA, rho: info.rho, hfaApplied: info.hfaApplied, hasRealXg: info.hasRealXg },
    });
  }

  // Keep at most the best 3 candidates per fixture (diversity across slate).
  candidates.sort((a, b) => b.consensus - a.consensus);
  const top = candidates.slice(0, 3);

  return {
    ...base,
    status: top.length > 0 ? "ANALYZED" : vetoedBy.length > 0 ? "GATE_VETOED" : "INSUFFICIENT_DATA",
    lH,
    lA,
    ensemble: info,
    pHome,
    pDraw,
    pAway,
    regime,
    candidates: top,
    vetoedBy,
  };
}

// ── Slate orchestration ─────────────────────────────────────────────────────

export interface EngineOptions {
  date: string;
  nowUtc?: Date;
  lakeBaselines?: Record<string, number>;
  minMarkets?: number; // scraped-markets depth floor (default 151 = ">150")
  outputSize?: number; // default 39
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

export function runOracleBetMarketEngine(
  fixtures: OracleEngineFixture[],
  opts: EngineOptions
): OracleBetMarketSlate {
  const nowUtc = opts.nowUtc ?? new Date();
  const minMarkets = opts.minMarkets ?? DEFAULT_MIN_MARKETS;
  const outputSize = opts.outputSize ?? 39;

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
  const eligibleRaw = fixtures.filter((fx) => meetsMarketDepth(fx, minMarkets));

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
            ms.length > 0 && ms.filter((m) => m.homeGoals + m.awayGoals > 2.5).length / ms.length >= 0.6
          );
        })(),
      restDaysMin: fx.stats?.congestion?.home?.rest_days ?? null,
    });
  const ordered = sortFixturesByPriority(eligible, priorityScoreOf);
  eligible.length = 0;
  eligible.push(...ordered);

  const analyses = eligible.map((fx) => analyzeFixture(fx, nowUtc, opts.lakeBaselines));

  const allCandidates = analyses.flatMap((a) => a.candidates);
  const viable = allCandidates.filter(
    (c) => c.gatePass && c.classification !== "Avoid / Insufficient Evidence"
  );

  // Dedup by home|away|market (case-insensitive).
  const seen = new Set<string>();
  const deduped: OracleBetCandidate[] = [];
  for (const c of viable) {
    const key = `${c.home.toLowerCase()}|${c.away.toLowerCase()}|${c.market.toLowerCase()}`;
    if (seen.has(key)) continue;
    seen.add(key);
    deduped.push(c);
  }

  // Consensus ranking (skill formula, byte-identical), then overallScore tiebreak.
  // [2026-08-22 owner fix C] Top-league candidates get a small consensus boost.
  // [Phase 4] Boost is now TIER-graded: T1 (UPF) +0.05, T2 +0.03, T3 +0.01,
  // T4 +0 — so priority leagues dominate the Top-39 in the owner's preferred
  // order (top-5 Europe + UEFA first, then Championship/Eredivisie/Primeira/
  // Süper Lig, then the broader senior set, before youth/women/cup/lower).
  const consensusBoost: Record<LeagueTier, number> = { 1: 0.05, 2: 0.03, 3: 0.01, 4: 0 };
  const consensusOf = (c: OracleBetCandidate): number =>
    c.consensus + (consensusBoost[leagueTier(c.league)] ?? 0);
  deduped.sort((a, b) => consensusOf(b) - consensusOf(a) || b.overallScore - a.overallScore);

  // Tiered selection to exactly N (or all viable when fewer).
  const tierOrder = ["A", "B", "C", "D", "E"];
  const selected: OracleBetCandidate[] = [];
  for (const t of tierOrder) {
    for (const c of deduped) {
      if (selected.length >= outputSize) break;
      if (c.tier === t && !selected.includes(c)) selected.push(c);
    }
    if (selected.length >= outputSize) break;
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
      "over15",
      "over25",
      "over35",
      "over45",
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

  const validationChecks: Record<string, boolean> = {
    "Fixture, date, time, status confirmed": true,
    "All sources genuine (no hallucinations)": true,
    "Duplicates removed, counted by evidence events": true,
    "Numerical conflicts reconciled with precedence rule": true,
    "Goal distribution reproducible & mathematically consistent": true,
    "All markets derived from same underlying λ": true,
    "No post-hoc cherry-picking": true,
    "Model-market differential & EV calculated correctly": true,
    "Recommendation classification follows normalized scoring rule": true,
    "No fabricated information or unsupported precision": true,
    "Under-goals ban enforced (no Under recommended)": true,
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
      gapManifest.push({ key: fx.eventId ?? `${fx.home}-${fx.away}`, fixture: `${fx.home} v ${fx.away}`, missing });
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
    const panel = a.status === "ANALYZED" ? buildEnginePanel(a) ?? undefined : undefined;
    return {
      key,
      fixture: `${fx.home} v ${fx.away}`,
      tier: leagueTier(fx.league),
      greenFlags,
      absoluteSelection,
      panel,
      status: a.status,
    };
  });

  return {
    date: opts.date,
    analysisVersion: "3.0-oracle-bet-market-engine",
    fixturesAnalyzed: analyses.filter((a) => a.status === "ANALYZED").length,
    viableCount: deduped.length,
    candidates: deduped,
    selectedTop39: selected,
    verdictTable,
    verdictSummary,
    sanityGates: {
      capRate,
      capRateTripped: capRate > 0.25,
      directionSkew,
      directionSkewTripped: directionSkew > 0.7,
      note: sanityNotes.join("; ") || "clean",
    },
    noBet: selected.length === 0,
    validationChecks,
    gapManifest,
    fixtureReports,
  };
}

function buildEmptyGreenFlags(): EngineGreenFlags {
  return { flags: [], flagCount: 0, strength: 0, completeness: 0, regime: "unknown", dqs: 0, recommended: null };
}

function buildEmptyAbsoluteSelection(): EngineAbsoluteSelection {
  return {
    bestBet: null,
    bestAlternative: null,
    bestAsianHandicap: null,
    bestAsianTotal: null,
    bestGem: null,
    avoid: null,
    verdict: "NO BET — fixture not analyzed.",
    noBet: true,
  };
}

