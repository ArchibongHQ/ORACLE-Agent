/** [2026-10-02 E5 + overhaul Phase 4 T1] The scoreline grid and the market
 *  blend - the two pieces of the shared probability core that sit DOWNSTREAM of
 *  margin removal.
 *
 *  Mirrored by `tools/oracle_engine/core.py` (`dixon_coles_grid`,
 *  `model_probability`, `blend_probability`). One λ in, one model probability
 *  out, identically on both engines - the parity contract in
 *  `docs/evidence/golden/2026-10-02/parity_cases.json` fixes λ as an INPUT and
 *  holds everything below it identical, because the two λ ENSEMBLES are meant
 *  to differ (that is what makes engine #2 an independent second opinion) while
 *  the arithmetic below them must not.
 *
 *  THE GRID is Dixon & Coles (1997), *Modelling Association Football Scores and
 *  Inefficiency in the Football Betting Market*,
 *  https://doi.org/10.1111/1467-9876.00065: independent Poisson per side with
 *  the four low-score cells (0-0, 0-1, 1-0, 1-1) corrected by `rho`, then
 *  renormalised over the truncated range.
 *
 *  THE BLEND is the 2026-10-02 E5 fix: `p_s = q + alpha*(p - q)`, shrink toward
 *  the MARKET. It replaced the Python engine's `0.5 + (p - 0.5)*0.40`, which
 *  shrank toward a coin flip, turned a true 0.80 into 0.62, capped every
 *  reachable shrunk probability at 0.70, and therefore made any price below
 *  1.57 structurally unshippable for engine #2. `alpha` is an UNCALIBRATED
 *  midpoint; it moves to whatever isotonic calibration proves on >=200 settled
 *  picks (plan §4), never by hand-tuning. The blend is monotone in the edge and
 *  moves p only toward q, so it cannot inflate a price the model merely likes -
 *  the direction the deleted x1.10 card multiplier moved in.
 *
 *  PURE: arithmetic only. No env, no clock, no I/O. */

import { DevigInputError } from "./devig.js";

/** Dixon-Coles low-score correlation when no league fit is available. Matches
 *  `RHO` in `oracle_indep_model.py` and the engine default. */
export const DC_RHO_DEFAULT = -0.13;
/** Grid truncation: goals 0..GRID_KMAX per side. 8 covers every line the
 *  bookmaker lists on these markets with a negligible tail (< 1e-4 of the mass). */
export const GRID_KMAX = 8;
/** The blend weight `alpha`. UNCALIBRATED midpoint - see the header. */
export const MIRROR_ALPHA = 0.5;

/** Poisson pmf, computed by recurrence so a lambda near 0.15 or 4.6 does not
 *  lose its mass to `lam ** k` overflow/underflow. */
export function poissonPmf(k: number, lam: number): number {
  if (k < 0) return 0;
  if (lam <= 0) return k === 0 ? 1 : 0;
  let term = Math.exp(-lam);
  for (let i = 1; i <= k; i++) term *= lam / i;
  return term;
}

/** Dixon-Coles' low-score correction tau(i, j). 1 everywhere except the four
 *  cells the paper corrects. */
function dcTau(i: number, j: number, lh: number, la: number, rho: number): number {
  if (i === 0 && j === 0) return 1 - lh * la * rho;
  if (i === 0 && j === 1) return 1 + lh * rho;
  if (i === 1 && j === 0) return 1 + la * rho;
  if (i === 1 && j === 1) return 1 - rho;
  return 1;
}

/** The scoreline distribution keyed `"home,away"` (a Map key cannot be a tuple,
 *  so the string key is the shared wire form both engines agree on — see
 *  `gridKey`). */
export type Grid = Map<string, number>;

/** `"<home>,<away>"` - the canonical key. Part of the parity contract. */
export function gridKey(home: number, away: number): string {
  return `${home},${away}`;
}

/** The full-time joint scoreline distribution, summing to 1 over the truncated
 *  range. `lh`/`la` are the blended expected goals (plan §4: market ladder fit ⊕
 *  data ensemble, sample-weighted, clamped to market ±35%). */
export function dixonColesGrid(
  lh: number,
  la: number,
  rho: number = DC_RHO_DEFAULT,
  kmax: number = GRID_KMAX
): Grid {
  if (!Number.isFinite(lh) || !Number.isFinite(la) || lh <= 0 || la <= 0) {
    throw new DevigInputError(`dixonColesGrid: lambda must be positive and finite (${lh}, ${la})`, {
      lh,
      la,
    });
  }
  const ph: number[] = [];
  const pa: number[] = [];
  for (let i = 0; i <= kmax; i++) {
    ph.push(poissonPmf(i, lh));
    pa.push(poissonPmf(i, la));
  }
  const grid: Grid = new Map();
  let total = 0;
  for (let i = 0; i <= kmax; i++) {
    if (ph[i]! <= 0) continue;
    for (let j = 0; j <= kmax; j++) {
      if (pa[j]! <= 0) continue;
      const v = dcTau(i, j, lh, la, rho) * ph[i]! * pa[j]!;
      if (!(v > 0)) continue;
      grid.set(gridKey(i, j), v);
      total += v;
    }
  }
  if (!(total > 0)) throw new DevigInputError("dixonColesGrid: degenerate grid", { lh, la, rho });
  // Renormalise over the truncated range: the tail beyond kmax is discarded,
  // never redistributed into a wrong shape.
  const out: Grid = new Map();
  for (const [k, v] of grid) out.set(k, v / total);
  return out;
}

/** The shared market vocabulary. Both engines speak exactly these keys; the
 *  parity case carries them verbatim. */
export type ModelMarket =
  | { kind: "total"; line: number; side: "over" | "under" }
  | { kind: "team_total"; team: "home" | "away"; line: number; side: "over" | "under" }
  | { kind: "result"; side: "home" | "draw" | "away" }
  | { kind: "double_chance"; side: "home_or_draw" | "home_or_away" | "draw_or_away" }
  | { kind: "draw_no_bet"; side: "home" | "away" }
  | { kind: "asian_handicap"; team: "home" | "away"; line: number }
  | { kind: "btts"; side: "yes" | "no" };

export interface ModelProbability {
  pWin: number;
  pPush: number;
  pLose: number;
}

const DC_LEGS: Record<string, Set<string>> = {
  home_or_draw: new Set(["home", "draw"]),
  home_or_away: new Set(["home", "away"]),
  draw_or_away: new Set(["draw", "away"]),
};

/** The MODEL probability of one quoted outcome, straight off the grid.
 *  Integer lines push; both engines record `pPush` and the caller decides
 *  whether to price the win leg alone or to condition on the non-push. */
export function modelProbability(grid: Grid, market: ModelMarket): ModelProbability {
  let pWin = 0;
  let pPush = 0;
  for (const [k, p] of grid) {
    const parts = k.split(",");
    const i = Number(parts[0]);
    const j = Number(parts[1]);
    let hit = false;
    let push = false;
    switch (market.kind) {
      case "total": {
        const t = i + j;
        hit = market.side === "over" ? t > market.line : t < market.line;
        push = t === market.line;
        break;
      }
      case "team_total": {
        const g = market.team === "home" ? i : j;
        hit = market.side === "over" ? g > market.line : g < market.line;
        push = g === market.line;
        break;
      }
      case "result": {
        hit = (i > j ? "home" : i === j ? "draw" : "away") === market.side;
        break;
      }
      case "double_chance": {
        const legs = DC_LEGS[market.side];
        if (!legs) throw new DevigInputError(`modelProbability: bad double_chance side`, market);
        hit = legs.has(i > j ? "home" : i === j ? "draw" : "away");
        break;
      }
      case "draw_no_bet": {
        hit = market.side === "home" ? i > j : i < j;
        push = i === j;
        break;
      }
      case "asian_handicap": {
        const hcp = market.line;
        const [h, a] = market.team === "home" ? [i + hcp, j] : [i, j - hcp];
        hit = h > a;
        push = h === a;
        break;
      }
      case "btts": {
        const both = i >= 1 && j >= 1;
        hit = market.side === "yes" ? both : !both;
        break;
      }
      default: {
        throw new DevigInputError(`modelProbability: unknown market kind`, market);
      }
    }
    if (hit) pWin += p;
    else if (push) pPush += p;
  }
  let total = 0;
  for (const p of grid.values()) total += p;
  return { pWin, pPush, pLose: Math.max(0, total - pWin - pPush) };
}

/** `p_s = q + alpha*(p - q)` - shrink toward the MARKET, never a coin flip.
 *
 *  Properties that make this the right shape, and the E5 regression value:
 *  `p == q` ⇒ `p_s == q`; `alpha === 0` ⇒ the market itself; `alpha === 1` ⇒
 *  the raw model; the map is monotone in `p` and moves `p` only toward `q`, so
 *  it can never inflate a price the model merely likes.
 *
 *  Throws `DevigInputError` on a non-finite input or an `alpha` outside [0,1] —
 *  the same refusal `devig.ts` makes, because a silent clamp of a nonsense
 *  weight would hide the very misconfiguration this module exists to prevent. */
export function blendProbability(
  fair: number,
  model: number,
  alpha: number = MIRROR_ALPHA
): number {
  if (!Number.isFinite(fair) || !Number.isFinite(model) || !Number.isFinite(alpha)) {
    throw new DevigInputError("blendProbability: fair, model and alpha must all be finite", {
      fair,
      model,
      alpha,
    });
  }
  if (alpha < 0 || alpha > 1) {
    throw new DevigInputError(`blendProbability: alpha must be within [0,1], got ${alpha}`, alpha);
  }
  return Math.min(1, Math.max(0, fair + alpha * (model - fair)));
}
