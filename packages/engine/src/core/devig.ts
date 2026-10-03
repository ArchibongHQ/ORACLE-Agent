/** [2026-10-02 E2 — ORACLE overhaul Phase 2] Margin removal for the shared
 *  probability core. Every de-vig in the product funnels through this module so
 *  the TS pricer and the Python engine price the SAME book the SAME way (the
 *  parity contract is Phase 4 / T1).
 *
 *  WHAT A DE-VIG IS. A decimal price `o` implies `1/o`. Summed over a mutually
 *  exhaustive market those implied probabilities exceed 1 by the bookmaker's
 *  overround (`marginOf`). Removing it means choosing HOW the margin was
 *  distributed across the outcomes — every method below is one such choice.
 *
 *  METHOD SELECTION (researched, not assumed):
 *
 *  - `devigPower` — the POWER method for TWO-WAY (and n-way) markets: solve
 *    `Σ pᵢᵏ = 1` for the exponent `k`, i.e. treat the book's implied prices as
 *    the `k`-th power of the true probabilities. `k > 1` whenever the book is
 *    over-rounded, so the favourite's share rises and the longshot's falls —
 *    the same direction as the empirically documented favourite–longshot bias
 *    (betters systematically overpay on longshots). It outperforms the
 *    multiplicative method and matches or beats Shin across bookmakers:
 *    [Clarke et al. 2017, *Adjusting bookmaker's odds to allow for overround*](https://outlier.bet/wp-content/uploads/2023/08/2017-clarke-adjusting_bookmakers_odds.pdf)
 *    and the 2025 review at
 *    [pena.lt](https://pena.lt/y/2025/09/14/from-biased-odds-to-fair-probabilities/).
 *  - `devigShin` — Shin (1991/1993) for 1X2. It models the margin as partly
 *    INSIDER TRADING, which is the right story for a three-way market where the
 *    draw leg sits far from the other two and the insiders are concentrated in
 *    one outcome; it stays the 1X2 default.
 *  - `devigProportional` — the classic multiplicative normalisation. It is the
 *    WEAKEST of the three against real books (it spreads the margin in
 *    proportion to implied probability, which assumes an evenly proportional
 *    margin rather than one concentrated against longshots), but it is kept
 *    exported because other modules still depend on that behaviour and because
 *    it is the honest baseline the other methods are measured against.
 *
 *  UNITS WARNING — the legacy helpers in this repo are NOT the same family as
 *  some of the names below. `devig2` / `devig3` / `devigThreeWay` subtract an
 *  EQUAL SHARE of the margin in probability space (the ADDITIVE method, which
 *  the repo's own notes call Shin-equivalent for two-way books);
 *  `devigProportional` here normalises by the booksum (MULTIPLICATIVE). Both
 *  are legitimate de-vigs; they are not interchangeable, and the legacy
 *  null-returning helpers are left untouched for their existing call sites.
 *
 *  CONTRACT (identical for every exported function in this module — chosen so
 *  a bad book is loud rather than silently normalised):
 *  - `odds` must be a NON-EMPTY array of FINITE numbers STRICTLY GREATER THAN 1.
 *    Anything else (NaN, ±Infinity, 0, 1, 1.0 exactly, negatives, an empty
 *    book) throws `DevigInputError`. An odds entry ≤ 1 is not a "slightly wrong
 *    price", it is an impossibility (you would be paid ≤ 1× to win), and
 *    normalising it would manufacture a distribution out of garbage.
 *  - The returned vector has the SAME LENGTH and ORDER as the input and sums to
 *    1 (to solver tolerance; the solvers normalise their output defensively).
 *  - Every function is pure: no I/O, no clock, no env, deterministic.
 */

import { shinDevig3 } from "../marketsV3/oracleBetMarketEngine.js";

/** Thrown on a book this module refuses to normalise (see the CONTRACT above).
 *  Deliberately distinct from the legacy `devig2`/`devig3` helpers, which
 *  return `null` on degenerate input — callers migrating onto this module must
 *  handle the throw explicitly rather than inherit a silent null. */
export class DevigInputError extends Error {
  readonly detail?: unknown;

  constructor(message: string, detail?: unknown) {
    super(message);
    this.name = "DevigInputError";
    if (detail !== undefined) this.detail = detail;
  }
}

/** Bisection interval and residual tolerances for `devigPower`. The plan
 *  specifies 1e-10; the residual target is tighter so the returned vector is
 *  reproducible at that interval width across platforms. */
const POWER_BISECT_TOL = 1e-10;
const POWER_RESIDUAL_TOL = 1e-12;
/** Upper bound on the exponent search. `k` is ~1.0x–1.1x for any real book, so
 *  this only ever trips on a pathological quote; it exists so the bracket loop
 *  terminates. */
const POWER_K_MAX = 1024;

/** Validate a book and return its implied probabilities, or throw. Exported for
 *  the parity harness (Python mirror asserts the same rejection set). */
export function impliedProbabilities(odds: readonly number[]): number[] {
  if (!Array.isArray(odds) || odds.length === 0) {
    throw new DevigInputError("devig: empty book — nothing to remove a margin from", odds);
  }
  return odds.map((o, i) => {
    if (typeof o !== "number" || !Number.isFinite(o) || o <= 1) {
      throw new DevigInputError(
        `devig: odds[${i}] = ${String(o)} is not a finite price strictly above 1`,
        o
      );
    }
    return 1 / o;
  });
}

/** The overround: `Σ(1/oᵢ) − 1`. Zero (or below) means the book is a fair-or-better
 *  bet, which is why `devigPower` fast-paths it instead of "correcting" it. */
export function marginOf(odds: readonly number[]): number {
  const p = impliedProbabilities(odds);
  return p.reduce((s, v) => s + v, 0) - 1;
}

/** Multiplicative ("proportional") de-vig: `pᵢ / Σp`. The book's assumed
 *  proportional margin; strictly weaker than power/Shin against real books,
 *  kept as the exported baseline (see the header). */
export function devigProportional(odds: readonly number[]): number[] {
  const p = impliedProbabilities(odds);
  const total = p.reduce((s, v) => s + v, 0);
  return p.map((v) => v / total);
}

/** POWER method de-vig — the two-way (and n-way) default of the probability core.
 *
 *  Solves `g(k) = Σ pᵢᵏ − 1 = 0` by bisection. `g` is strictly decreasing in `k`
 *  (every `pᵢ < 1`), `g(0) = n − 1 > 0` and `g → −1`, so the bracket is
 *  [0, kMax] for any book of two or more finite prices above 1 — including an
 *  arb book (`Σp < 1`), where the root sits just BELOW 1 and the method still
 *  returns a well-defined distribution.
 *
 *  A book whose implied probabilities already sum to 1 has `k = 1` exactly and
 *  is fast-pathed (no iteration, no chance of a bracket bug changing the answer).
 *  A single-outcome book is a certainty and returns `[1]`.
 */
export function devigPower(odds: readonly number[]): number[] {
  const p = impliedProbabilities(odds);
  if (p.length === 1) return [1];
  const bookSum = p.reduce((s, v) => s + v, 0);
  if (Math.abs(bookSum - 1) <= 1e-12) {
    return p.map((v) => v / bookSum); // k = 1 exactly: the book is already fair
  }

  const g = (k: number): number => {
    let s = 0;
    for (const v of p) s += v ** k;
    return s - 1;
  };

  let lo = 0;
  let hi = 1;
  while (g(hi) > 0) {
    lo = hi;
    hi *= 2;
    if (hi > POWER_K_MAX) {
      throw new DevigInputError(
        `devigPower: no exponent solves Σpᵢᵏ = 1 within k ≤ ${POWER_K_MAX}`,
        odds
      );
    }
  }

  for (let i = 0; i < 200; i++) {
    const mid = (lo + hi) / 2;
    const f = g(mid);
    if (Math.abs(f) < POWER_RESIDUAL_TOL || hi - lo < POWER_BISECT_TOL) break;
    if (f > 0)
      lo = mid; // g decreasing: still left of the root
    else hi = mid;
  }

  const k = (lo + hi) / 2;
  const powered = p.map((v) => v ** k);
  const total = powered.reduce((s, v) => s + v, 0);
  return powered.map((v) => v / total);
}

/** SHIN de-vig — the 1X2 (three-way) default, a thin wrapper over the engine's
 *  existing `shinDevig3` so there is exactly ONE Shin solver in the product
 *  (the 2026-09-26 fix that corrected its bracket polarity and its pre-
 *  normalised π lives there, and this module must not fork it).
 *
 *  Three-way only, by design: Shin's insider-trading formulation is the
 *  1X2 story, and every two-way market goes through `devigPower`. A vig-free
 *  three-way book has no Shin root (the solver returns null) and is an error
 *  here rather than a silent fallback — the caller must decide, not this module. */
export function devigShin(odds: readonly number[]): number[] {
  if (odds.length !== 3) {
    throw new DevigInputError(
      `devigShin: Shin is the 1X2 method and needs exactly 3 outcomes, got ${odds.length} — use devigPower`,
      odds
    );
  }
  // Validate here so the rejection set is identical across the module; the
  // legacy solver's own guard only covers `<= 1`.
  impliedProbabilities(odds);
  const solved = shinDevig3(odds[0] as number, odds[1] as number, odds[2] as number);
  if (!solved) {
    throw new DevigInputError(
      "devigShin: no interior Shin root (vig-free or degenerate book) — a failed solve is never rescaled",
      odds
    );
  }
  return [...solved];
}
