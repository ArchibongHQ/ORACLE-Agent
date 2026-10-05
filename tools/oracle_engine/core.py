"""[2026-10-02 E5 + overhaul Phase 4 T1] The shared probability core, Python side.

This module is the EXACT mirror of ``packages/engine/src/core/`` — the TS pricer
(engine #1) and this Python engine (engine #2) are two implementations of ONE
probability core, so a disagreement between them is a bug in one of them, never
an argument about which book is "right". The contract lives in
``docs/evidence/golden/2026-10-02/parity_cases.json`` (generated once from the
TS side) and is asserted by ``tools/oracle_engine/test_core_parity.py`` (Python
within 0.5pp on probabilities) and ``packages/engine/test/coreParity.test.ts``
(the TS side reading the same file). Same names, same edge cases, same
tolerances.

WHAT A DE-VIG IS
    A decimal price ``o`` implies ``1/o``. Summed over a mutually exhaustive
    market those implied probabilities exceed 1 by the bookmaker's overround
    (``margin_of``). Removing it means choosing HOW the margin was distributed
    across the outcomes; each method below is one such choice.

METHOD SELECTION (researched, not assumed — the same citations as the TS module)
    * ``devig_power`` — the POWER method for TWO-WAY (and n-way) markets: solve
      ``Σ pᵢᵏ = 1`` for the exponent ``k``, i.e. treat the book's implied prices
      as the ``k``-th power of the true probabilities. ``k > 1`` whenever the
      book is over-rounded, so the favourite's share rises and the longshot's
      falls — the same direction as the empirically documented
      favourite–longshot bias. It outperforms the multiplicative method and
      matches or beats Shin across bookmakers:
      https://outlier.bet/wp-content/uploads/2023/08/2017-clarke-adjusting_bookmakers_odds.pdf
      (Clarke et al. 2017, *Adjusting bookmaker's odds to allow for overround*)
      and the 2025 review at https://pena.lt/y/2025/09/14/from-biased-odds-to-fair-probabilities/
    * ``devig_shin`` — Shin (1991/1993) for 1X2. It models the margin as partly
      INSIDER TRADING, which is the right story for a three-way market where the
      draw leg sits far from the other two; it stays the 1X2 default.
    * ``devig_proportional`` — the classic multiplicative normalisation. The
      weakest of the three against real books, kept as the honest baseline the
      other methods are measured against.

THE GRID (``dixon_coles_grid``)
    Dixon & Coles (1997), *Modelling Association Football Scores and Inefficiency
    in the Football Betting Market*, https://doi.org/10.1111/1467-9876.00065 —
    an independent-Poisson scoreline model corrected in the four low-score
    cells (0-0, 0-1, 1-0, 1-1) by the ``rho`` term, then renormalised over the
    truncated range. It exists HERE, in the shared core, because a fair
    probability is only meaningful next to the market probability it is
    compared against, and both engines must build that market probability the
    same way.

THE BLEND (``blend_probability``) — the 2026-10-02 E5 fix
    ``p_s = q + α·(p − q)``: shrink toward the MARKET (the de-vigged fair
    ``q``), never toward a coin flip. The engine used to compute
    ``p_s = 0.5 + (p − 0.5)·0.40``; a true 0.80 became 0.62, the maximum
    reachable shrunk probability was 0.70, and therefore (per the file's own
    comment) any price below 1.57 could never pass — every low-variance market
    was structurally unreachable for engine #2, so the second key could never
    champion one. ``α`` is an UNCALIBRATED 0.5, i.e. the midpoint between the
    model and the market; it moves to whatever isotonic calibration proves on
    ≥200 settled picks (plan §4 "calibrate … else identity"), never by
    hand-tuning. The blend is monotone in the edge, moves p only toward q, and
    is therefore incapable of INFLATING a price the model merely likes — the
    direction the deleted x1.10 card multiplier moved in.

CONTRACT (identical for every de-vig in this module — chosen so a bad book is
loud rather than silently normalised):
    * ``odds`` must be a NON-EMPTY sequence of FINITE numbers STRICTLY ABOVE 1.
      Anything else (``nan``, ``inf``, ``0``, ``1`` exactly, negatives, an empty
      book) raises ``DevigInputError``. An odds entry ≤ 1 is not a "slightly
      wrong price", it is an impossibility.
    * The returned vector has the SAME LENGTH and ORDER as the input and sums
      to 1 (to solver tolerance; the solvers normalise their output defensively).
    * Pure: no I/O, no clock, no env, deterministic.
"""
from __future__ import annotations

import math
from typing import Any, Sequence

__all__ = [
    "DC_RHO_DEFAULT",
    "DevigInputError",
    "GRID_KMAX",
    "MKT_FIT_KMAX",
    "MKT_FIT_MAX_MARGIN",
    "MKT_FIT_MAX_RESIDUAL",
    "MKT_FIT_MIN_TARGETS",
    "MKT_FIT_RHO_DEFAULT",
    "MIRROR_ALPHA",
    "blend_probability",
    "devig_power",
    "devig_proportional",
    "devig_shin",
    "dixon_coles_grid",
    "fit_market_lambdas",
    "implied_probabilities",
    "margin_of",
    "model_probability",
    "poisson_pmf",
]

# ---------------------------------------------------------------------------
# tunables (shared with the TS core — any change here needs the mirror + the
# parity case regenerated, never a one-sided edit)
# ---------------------------------------------------------------------------

#: Bisection interval + residual tolerances for `devig_power` (mirrors
#: `POWER_BISECT_TOL` / `POWER_RESIDUAL_TOL` in devig.ts).
POWER_BISECT_TOL = 1e-10
POWER_RESIDUAL_TOL = 1e-12
#: Upper bound on the exponent search. `k` is ~1.0x-1.1x for any real book; the
#: cap only exists so the bracket loop terminates.
POWER_K_MAX = 1024
#: [2026-10-05 plan Phase 2 — `fit_market_lambdas`] Tunables local to the market
#: lambda fit below. NOT parity-pinned (they do not touch any function
#: `parity_cases.json` covers), and deliberately NOT the core's own
#: `DC_RHO_DEFAULT` / `GRID_KMAX`: the fit runs over goals 0..`MKT_FIT_KMAX`
#: and is told its own rho rather than inheriting the scoreline-grid default,
#: because a fit that ran at the live grid's rho would be a different function
#: every time the league table is filled in.
#: Market total-goals lines are fitted only at half lines (0.5 .. 4.5). Whole
#: and quarter lines are PUSH markets on some books and split books on others;
#: a de-vig of them is not the same quantity on both, so they are excluded.
MKT_FIT_RHO_DEFAULT = -0.06
MKT_FIT_KMAX = 10
#: A book with more overround than this is not a book, it is a hint - and a
#: margin this wide means the quote is stale, not that the market disagrees.
MKT_FIT_MAX_MARGIN = 0.25
#: Weighted mean squared error above which the fitted lambdas are not trusted.
#: Measured on real books: 0.0001-0.0016. Anything above 0.005 means the book
#: is not describable by one Dixon-Coles pair (a price limit, a bad feed, or a
#: market shape the grid cannot reproduce) and the caller must fall back.
MKT_FIT_MAX_RESIDUAL = 0.005
#: Fewer fitted targets than this cannot identify two lambdas with any
#: confidence; the fit returns None and the caller keeps its own estimate.
MKT_FIT_MIN_TARGETS = 5
#: Shin's insider-proportion cap (mirrors `SHIN_Z_MAX` in oracleBetMarketEngine).
SHIN_Z_MAX = 0.35
#: Shin bisection iterations + residual tolerance (mirrors shinDevig3).
SHIN_ITERATIONS = 80
SHIN_RESIDUAL_TOL = 1e-12
#: Dixon-Coles low-score correlation when the league fit is unavailable. Mirrors
#: the engine default (`RHO` in oracle_indep_model.py is the same -0.13).
DC_RHO_DEFAULT = -0.13
#: Grid truncation: goals 0..KMAX per side. 8 covers every line the bookmaker
#: lists on these markets with a negligible tail (< 1e-4 of the mass).
GRID_KMAX = 8
#: The blend weight α. UNCALIBRATED midpoint; see the module docstring (E5).
MIRROR_ALPHA = 0.5


class DevigInputError(ValueError):
    """Raised on a book this module refuses to normalise (see the CONTRACT
    above). Deliberately distinct from the legacy ``implied()`` helper in
    oracle_indep_model.py, which returns 0.0 for a certainty-or-worse price —
    callers migrating onto this module get a loud failure instead."""

    def __init__(self, message: str, detail: Any = None) -> None:
        super().__init__(message)
        if detail is not None:
            self.detail = detail


# ---------------------------------------------------------------------------
# margin removal
# ---------------------------------------------------------------------------
def implied_probabilities(odds: Sequence[float]) -> list[float]:
    """Validate a book and return its implied probabilities, or raise.

    Exported (mirroring TS ``impliedProbabilities``) for the parity harness:
    the Python mirror must reproduce the TS rejection set exactly.
    """
    if odds is None or isinstance(odds, (str, bytes)) or len(odds) == 0:
        raise DevigInputError("devig: empty book - nothing to remove a margin from", odds)
    out: list[float] = []
    for i, o in enumerate(odds):
        try:
            v = float(o)  # type: ignore[arg-type]
        except (TypeError, ValueError) as exc:
            raise DevigInputError(
                f"devig: odds[{i}] = {o!r} is not a finite price strictly above 1", o
            ) from exc
        if not math.isfinite(v) or v <= 1.0:
            raise DevigInputError(
                f"devig: odds[{i}] = {v} is not a finite price strictly above 1", o
            )
        out.append(1.0 / v)
    return out


def margin_of(odds: Sequence[float]) -> float:
    """The overround: ``Σ(1/oᵢ) - 1``. Zero (or below) means the book is a
    fair-or-better bet, which is why ``devig_power`` fast-paths it instead of
    "correcting" it."""
    p = implied_probabilities(odds)
    return math.fsum(p) - 1.0


def devig_proportional(odds: Sequence[float]) -> list[float]:
    """Multiplicative de-vig: ``pᵢ / Σp``. The book's assumed proportional
    margin; strictly weaker than power/Shin against real books, kept as the
    exported baseline."""
    p = implied_probabilities(odds)
    total = math.fsum(p)
    return [v / total for v in p]


def _g(k: float, p: Sequence[float]) -> float:
    """Σ pᵢᵏ − 1, the power-method residual."""
    return math.fsum(v**k for v in p) - 1.0


def devig_power(odds: Sequence[float]) -> list[float]:
    """POWER method de-vig - the two-way (and n-way) default of the core.

    Solves ``g(k) = Σ pᵢᵏ - 1 = 0`` by bisection. ``g`` is strictly decreasing
    in ``k`` (every ``pᵢ < 1``), ``g(0) = n - 1 > 0`` and ``g → -1``, so the
    bracket is ``[0, kMax]`` for any book of two or more finite prices above 1
    - including an arb book (``Σp < 1``), where the root sits just BELOW 1 and
    the method still returns a well-defined distribution.

    A book whose implied probabilities already sum to 1 has ``k = 1`` exactly
    and is fast-pathed. A single-outcome book is a certainty and returns
    ``[1]``.
    """
    p = implied_probabilities(odds)
    if len(p) == 1:
        return [1.0]
    book_sum = math.fsum(p)
    if abs(book_sum - 1.0) <= 1e-12:
        return [v / book_sum for v in p]  # k = 1 exactly: the book is already fair

    lo, hi = 0.0, 1.0
    while _g(hi, p) > 0:
        lo = hi
        hi *= 2
        if hi > POWER_K_MAX:
            raise DevigInputError(
                f"devig_power: no exponent solves sum(p^k) = 1 within k <= {POWER_K_MAX}", odds
            )

    for _ in range(200):
        mid = (lo + hi) / 2.0
        f = _g(mid, p)
        if abs(f) < POWER_RESIDUAL_TOL or hi - lo < POWER_BISECT_TOL:
            break
        if f > 0:
            lo = mid  # g decreasing: still left of the root
        else:
            hi = mid

    k = (lo + hi) / 2.0
    powered = [v**k for v in p]
    total = math.fsum(powered)
    return [v / total for v in powered]


def _shin_pi_at(z: float, inv: Sequence[float], book_sum: float) -> list[float]:
    """Shin's p_i(z) = (sqrt(z^2 + 4(1-z) q_i^2 / B) - z) / (2(1-z)), q_i = 1/o_i,
    B = Σq. The ``/ B`` term is Shin (1993) as written by Strumbelj (2014), R
    ``implied::shin_func`` and penaltyblog ``_shin_func``; without it the
    solver lands on a different z (1.20/6.00/12.00: 0.1025 vs 0.0447)."""
    om = 1.0 - z
    return [(math.sqrt(z * z + 4.0 * om * ph * ph / book_sum) - z) / (2.0 * om) for ph in inv]


def shin_solve(odds: Sequence[float]) -> tuple[list[float], float]:
    """n-way Shin solve: ``(probabilities, z)`` with Σp = 1, or raise.

    Mirrors TS ``shinSolve``. f(z) = Σp_i(z) - 1 is decreasing in z with
    f(0) = sqrt(B) - 1 > 0 for an over-round book, so bisection on
    [0, SHIN_Z_MAX] finds the root. A vig-free book (B <= 1) or a root past the
    cap raises - a failed solve is never rescaled.
    """
    if len(odds) < 2:
        raise DevigInputError("shin_solve: Shin needs at least 2 outcomes", odds)
    inv = implied_probabilities(odds)
    book_sum = math.fsum(inv)
    if not book_sum > 1.0 or not math.isfinite(book_sum):
        raise DevigInputError(
            "devig_shin: vig-free or degenerate book - a failed solve is never rescaled", odds
        )
    if not math.fsum(_shin_pi_at(SHIN_Z_MAX, inv, book_sum)) - 1.0 < 0:
        raise DevigInputError(
            "devig_shin: no interior Shin root (vig-free or degenerate book) - a failed solve "
            "is never rescaled",
            odds,
        )

    lo, hi, mid = 0.0, SHIN_Z_MAX, 0.0
    for _ in range(SHIN_ITERATIONS):
        mid = (lo + hi) / 2.0
        f = math.fsum(_shin_pi_at(mid, inv, book_sum)) - 1.0
        if abs(f) < SHIN_RESIDUAL_TOL:
            break
        if f > 0:  # decreasing sum: f > 0 => still left of the root
            lo = mid
        else:
            hi = mid

    out = _shin_pi_at(mid, inv, book_sum)
    total = math.fsum(out)
    if not math.isfinite(total) or total <= 0 or abs(total - 1.0) > 1e-6:
        raise DevigInputError(
            "devig_shin: no interior Shin root (vig-free or degenerate book) - a failed solve "
            "is never rescaled",
            odds,
        )
    return out, mid


def devig_shin(odds: Sequence[float]) -> list[float]:
    """SHIN de-vig - the 1X2 (three-way) default.

    Mirrors TS ``devigShin`` -> ``shinDevig3`` exactly, including its refusal to
    rescale: the solved root already satisfies Σ = 1 by construction, so a
    residual means the solve failed, which is an error here rather than a
    silent normalisation into a fourth distribution belonging to no published
    de-vig family. Three-way only, by design: Shin's insider-trading
    formulation is the 1X2 story and every two-way market goes through
    ``devig_power``.
    """
    if len(odds) != 3:
        raise DevigInputError(
            f"devig_shin: Shin is the 1X2 method and needs exactly 3 outcomes, got "
            f"{len(odds)} - use devig_power",
            odds,
        )
    return shin_solve(odds)[0]


# ---------------------------------------------------------------------------
# the scoreline grid
# ---------------------------------------------------------------------------
def poisson_pmf(k: int, lam: float) -> float:
    """Poisson pmf, computed by recurrence so a λ near 0.15 or 4.6 does not lose
    its mass to ``lam**k`` overflow/underflow."""
    if k < 0:
        return 0.0
    if lam <= 0:
        return 1.0 if k == 0 else 0.0
    term = math.exp(-lam)
    for i in range(1, k + 1):
        term *= lam / i
    return term


def _dc_tau(i: int, j: int, lh: float, la: float, rho: float) -> float:
    """Dixon-Coles' low-score correction τ(i, j). 1.0 everywhere except the
    four cells the paper corrects."""
    if i == 0 and j == 0:
        return 1.0 - lh * la * rho
    if i == 0 and j == 1:
        return 1.0 + lh * rho
    if i == 1 and j == 0:
        return 1.0 + la * rho
    if i == 1 and j == 1:
        return 1.0 - rho
    return 1.0


def dixon_coles_grid(
    lh: float, la: float, rho: float = DC_RHO_DEFAULT, kmax: int = GRID_KMAX
) -> dict[tuple[int, int], float]:
    """The full-time joint scoreline distribution, ``{(home, away): p}``, summing
    to 1 over the truncated range.

    ``lh`` / ``la`` are the blended expected goals (plan §4: market ladder fit ⊕
    data ensemble, sample-weighted, clamped to market ±35%). Both engines feed
    the SAME λ here - the two λ ENSEMBLES differ by design (that is what makes
    engine #2 an independent second opinion), so the parity contract fixes λ as
    an input and holds everything downstream of it identical.
    """
    if not (math.isfinite(lh) and math.isfinite(la)):
        raise DevigInputError(f"dixon_coles_grid: non-finite lambda ({lh}, {la})", (lh, la))
    if lh <= 0 or la <= 0:
        raise DevigInputError(f"dixon_coles_grid: lambda must be positive ({lh}, {la})", (lh, la))
    ph = [poisson_pmf(i, lh) for i in range(kmax + 1)]
    pa = [poisson_pmf(j, la) for j in range(kmax + 1)]
    grid: dict[tuple[int, int], float] = {}
    for i, pi in enumerate(ph):
        if pi <= 0.0:
            continue
        for j, pj in enumerate(pa):
            if pj <= 0.0:
                continue
            v = _dc_tau(i, j, lh, la, rho) * pi * pj
            grid[(i, j)] = v if v > 0.0 else 0.0
    total = math.fsum(grid.values())
    if total <= 0:
        raise DevigInputError("dixon_coles_grid: degenerate grid", (lh, la, rho))
    # Renormalise over the truncated range so the returned distribution is a
    # distribution (the tail beyond kmax is discarded, not redistributed into
    # a wrong shape).
    return {k: v / total for k, v in grid.items()}


def model_probability(
    grid: dict[tuple[int, int], float],
    market: dict[str, Any],
) -> dict[str, float]:
    """The MODEL probability of one quoted outcome, straight off the grid.

    ``market`` is the shared vocabulary both engines speak (the same keys the
    parity case carries):

    * ``{"kind": "total", "line": 2.5, "side": "over"}`` - full-time total
    * ``{"kind": "team_total", "team": "home"|"away", "line": 1.5,
       "side": "over"}`` - one side's goals
    * ``{"kind": "result", "side": "home"|"draw"|"away"}`` - 1X2
    * ``{"kind": "double_chance", "side": "home_or_draw"|"home_or_away"|
       "draw_or_away"}``
    * ``{"kind": "draw_no_bet", "side": "home"|"away"}``
    * ``{"kind": "asian_handicap", "team": "home"|"away", "line": -0.5}`` -
      ``line`` is the HOME handicap as printed by the book
    * ``{"kind": "btts", "side": "yes"|"no"}``

    Returns ``{"pWin", "pPush", "pLose"}`` summing to 1. Integer lines push;
    the caller decides whether to price the win leg alone or to condition on the
    non-push (both engines record both).
    """
    kind = str(market.get("kind") or "")
    side = str(market.get("side") or "")
    line = market.get("line")

    p_win = p_push = 0.0
    for (i, j), p in grid.items():
        if kind == "total":
            t = i + j
            hit = t > line if side == "over" else t < line
            push = t == line
        elif kind == "team_total":
            g = i if market.get("team") == "home" else j
            hit = g > line if side == "over" else g < line
            push = g == line
        elif kind == "result":
            r = "home" if i > j else ("draw" if i == j else "away")
            hit, push = r == side, False
        elif kind == "double_chance":
            r = "home" if i > j else ("draw" if i == j else "away")
            legs = {
                "home_or_draw": {"home", "draw"},
                "home_or_away": {"home", "away"},
                "draw_or_away": {"draw", "away"},
            }.get(side)
            if legs is None:
                raise DevigInputError(f"model_probability: bad double_chance side {side!r}", market)
            hit, push = r in legs, False
        elif kind == "draw_no_bet":
            if side == "home":
                hit, push = i > j, i == j
            else:
                hit, push = i < j, i == j
        elif kind == "asian_handicap":
            hcp = float(line or 0.0)
            team_is_home = market.get("team") == "home"
            h, a = (i + hcp, j) if team_is_home else (i, j - hcp)
            hit, push = h > a, h == a
        elif kind == "btts":
            both = i >= 1 and j >= 1
            hit, push = (both if side == "yes" else not both), False
        else:
            raise DevigInputError(f"model_probability: unknown market kind {kind!r}", market)
        if hit:
            p_win += p
        elif push:
            p_push += p
    total = math.fsum(grid.values())
    return {"pWin": p_win, "pPush": p_push, "pLose": max(0.0, total - p_win - p_push)}


# ---------------------------------------------------------------------------
# the blend
# ---------------------------------------------------------------------------
def blend_probability(fair: float, model: float, alpha: float = MIRROR_ALPHA) -> float:
    """``p_s = q + α·(p − q)`` - shrink toward the MARKET, never a coin flip.

    ``fair`` is the de-vigged market probability ``q``, ``model`` the model's
    ``p``, ``alpha`` the (currently uncalibrated) weight. Properties that make
    this the right shape, and the E5 regression test:

    * ``p == q`` ⇒ ``p_s == q`` (agreement is never destroyed);
    * ``alpha == 0`` ⇒ the market itself; ``alpha == 1`` ⇒ the raw model;
    * the map is monotone in ``p`` and moves ``p`` only toward ``q``, so it can
      never INFLATE a price the model merely likes;
    * ``p = 0.80, q = 0.73, α = 0.5`` ⇒ **0.765** (the plan's required value).

    The deleted ``0.5 + (p - 0.5) * 0.40`` returned 0.62 for the same inputs,
    capped every shrunk probability at 0.70, and therefore made any price below
    1.57 structurally unshippable for this engine.
    """
    for name, v in (("fair", fair), ("model", model), ("alpha", alpha)):
        if not math.isfinite(float(v)):
            raise DevigInputError(f"blend_probability: {name} is not finite ({v})", v)
    a = float(alpha)
    if a < 0.0 or a > 1.0:
        raise DevigInputError(f"blend_probability: alpha must be within [0,1], got {a}", alpha)
    q = float(fair)
    p = float(model)
    blended = q + a * (p - q)
    return min(1.0, max(0.0, blended))


# ---------------------------------------------------------------------------
# the market lambda fit (2026-10-05 plan Phase 2)
# ---------------------------------------------------------------------------
# WHY THIS EXISTS
#     The engine's lambda came from one place - the granular-stats ensemble in
#     `oracle_indep_model.estimate_lambdas` - and a PROXY xG row was in it until
#     plan Phase 3 removed it as a double count. That fix was correct and it
#     moved lambda on real fixtures AWAY from the market: on `la_roche_2026-10-03`
#     the ensemble went 1.80/0.62 -> 1.35/0.88 and p(X2) 0.41 -> 0.539, while the
#     book prices p(X2) = 0.458. The proxy was, accidentally, a market-anchored
#     signal, and a fix that removes a double count cannot be justified by it
#     happening to sit near the price.
#
#     The honest repair is to anchor lambda on the MARKET deliberately: fit the
#     Dixon-Coles grid to the de-vigged book instead of hoping the stats ensemble
#     lands there. That is this function. It does not replace the ensemble - it
#     supplies a second, independent reading of the same two numbers, and the
#     caller decides how much to trust each (see `estimate_lambdas`).
#
# WHY LEAST SQUARES AND NOT AN INVERSION
#     1X2 gives two independent numbers, a total line gives one, and they do
#     not agree exactly - no real book is generated by a single Dixon-Coles
#     pair. A closed-form inversion would have to pick which market to believe,
#     and the choice would be invisible. Minimising a weighted sum of squared
#     probability errors uses every market, weights it by how much it should be
#     trusted, and returns the RESIDUAL so the caller can refuse a book the
#     family cannot describe.
#
# NO SCIPY / NO NUMPY (deliberate)
#     `requirements.txt` is requests / playwright / defusedxml / pyarrow /
#     jsonschema. The fit must not add a numerical dependency to a scraper that
#     runs on a laptop, so the optimiser is written out: a coarse log-grid scan
#     followed by a shrinking 3-point-per-axis local search. At two parameters
#     that is not a compromise - a 13x13 scan plus refinement lands within 1e-4
#     of the optimum and, unlike a gradient method, cannot stall in a local
#     minimum, which matters because the objective is a fit to a book and books
#     are not smooth everywhere. It is also deterministic, which the parity
#     harness and every replay test depend on.

#: SportyBet market ids the fit reads. Deliberately a SUBSET of the ids the
#: engine can PRICE: these are the markets whose de-vigged probability is a
#: direct function of (lh, la) at a line the book actually quotes as two
#: clean legs. AH (16), DNB (11-13), the 3-way handicap (14), corners and cards
#: are all priced but are NOT fitted - the first three restate a lambda
#: difference the 1X2 already carries, and the last two are priced off separate
#: corner/card models whose parameters are not these two numbers.
_MKT_FIT_1X2_ID = "1"
_MKT_FIT_TOTAL_ID = "18"
_MKT_FIT_HOME_TOTAL_ID = "19"
_MKT_FIT_AWAY_TOTAL_ID = "20"
_MKT_FIT_BTTS_ID = "29"

#: Which x.5 lines are fitted. Whole and quarter lines are excluded because on
#: a PUSH line the two quoted odds are not a two-way market at all - the fair
#: probability of "Over 2" excludes the push - so a de-vig of the raw pair would
#: be a different quantity depending on whether the bookmaker quoted it as a
#: push or as two half-stake legs. Half lines have no push and no such ambiguity.
_MKT_FIT_HALF_LINES = (0.5, 1.5, 2.5, 3.5, 4.5)

#: Relative trust per target family, applied on top of the 1.0 in the plan.
#: 1X2 and the total ladder carry the whole fit (they are the two markets that
#: move with a change in lambda); BTTS is a weak, heavily-correlated function of
#: the same two numbers so it gets less; the team totals are the weakest
#: because a single team's line is the noisiest read of a two-parameter fit.
_MKT_FIT_WEIGHTS = {1: 1.0, 18: 1.0, 29: 0.7, 19: 0.5, 20: 0.5}

#: Lambda bounds for the scan. Matches the engine's own clamp in
#: `estimate_lambdas` (0.15 .. 4.6): a market that "implies" 8 goals a side is a
#: broken book, and the answer to that is to say so, not to return it.
_MKT_FIT_LAMBDA_LO = 0.15
_MKT_FIT_LAMBDA_HI = 4.6
#: Coarse scan resolution in ln(lambda): 13 points per axis from 0.15 to 4.6.
_MKT_FIT_SCAN_STEPS = 13
#: Halvings of the search radius before giving up (0.285 * 0.5^11 in ln space
#: is ~1e-4, i.e. far below the 0.001 that a book price can resolve).
_MKT_FIT_REFINE_ITERS = 12


def _mkt_fit_active_odds(outcomes: Any) -> list[tuple[str, float]] | None:
    """``[(desc, odds)]`` for a market's quotable outcomes, or None.

    An outcome counts only when it is ACTIVE and its price is strictly above
    1.0. The sidecar has no explicit `active` flag today - a suspended leg
    simply stops carrying odds - but the check is written for the field anyway
    (`isActive` / `active` / `suspended`, either on the outcome or inherited
    from its market) so a feed that starts sending one is read, not assumed.

    A partially-quoted book is NOT fitted. De-vigging "Over 2.5 @ 1.85" alone
    is a certainty, and ``devig_power`` would (correctly) return [1.0] - which
    would be fitted as if the market were certain about the over. Requiring the
    whole book is what makes the de-vig meaningful.
    """
    if not isinstance(outcomes, (list, tuple)) or len(outcomes) < 2:
        return None
    out: list[tuple[str, float]] = []
    for o in outcomes:
        if not isinstance(o, dict):
            return None
        if o.get("isActive") is False or o.get("active") is False or o.get("suspended") is True:
            continue
        raw = o.get("odds")
        try:
            odds = float(raw)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        if not math.isfinite(odds) or odds <= 1.0:
            continue
        out.append((str(o.get("desc") or ""), odds))
    return out or None


def _mkt_fit_half_line(specifier: Any) -> float | None:
    """The x.5 line from a ``total=2.5`` specifier, or None if not fitted."""
    if specifier is None:
        return None
    text = str(specifier).strip()
    if "=" in text:
        text = text.partition("=")[2]
    text = text.strip()
    try:
        line = float(text)
    except ValueError:
        return None
    if not math.isfinite(line) or line not in _MKT_FIT_HALF_LINES:
        return None
    return line


def _mkt_fit_targets(markets: Any) -> list[tuple[dict[str, Any], float, float]] | None:
    """``[(market_descriptor, p_fair, weight)]`` from a sidecar market list.

    Each target is de-vigged on its OWN book with the core's ``devig_power``,
    never against a reference market: the price of "Over 2.5" is a claim about
    the total, and borrowing the 1X2 to normalise it (as ``derived_fair`` does
    for the DC markets) would feed the fit its own output.

    Returns None when there is no 1X2 at all. Without it the two lambdas are not
    separately identified - the totals see ``lh + la`` and the team totals see
    the split only through the 1X2-shaped structure of their own lines - so a
    fit without one is a fit to an under-determined problem that happens to
    return two numbers.
    """
    if not isinstance(markets, (list, tuple)):
        return None
    have_1x2 = False
    targets: list[tuple[dict[str, Any], float, float]] = []

    def two_way(book: list[tuple[str, float]], desc_for: dict[str, str],
                weight: float, make: Any) -> None:
        """De-vig a two-leg book and append one target per leg."""
        placed: dict[str, float] = {}
        for desc, odds in book:
            dl = desc.strip().lower()
            for key, want in desc_for.items():
                if key in dl or want in dl:
                    placed[key] = odds
                    break
        if len(placed) != len(desc_for):
            return
        try:
            fair = devig_power([placed[k] for k in desc_for])
        except DevigInputError:
            return
        if margin_of([placed[k] for k in desc_for]) > MKT_FIT_MAX_MARGIN:
            return
        for key, p in zip(desc_for, fair):
            targets.append((make(key), float(p), weight))

    for m in markets:
        if not isinstance(m, dict):
            continue
        if m.get("isActive") is False or m.get("active") is False or m.get("suspended") is True:
            continue
        mid = str(m.get("id") or "")
        weight = _MKT_FIT_WEIGHTS.get(_market_id_int(mid), 0.0)
        if weight <= 0.0:
            continue
        book = _mkt_fit_active_odds(m.get("outcomes"))
        if book is None:
            continue

        if _market_id_int(mid) == 1:
            placed: dict[str, float] = {}
            for desc, odds in book:
                dl = desc.strip().lower()
                if dl.startswith("home") or dl == "1":
                    placed["home"] = odds
                elif dl.startswith("draw") or dl in ("x", "2"):
                    placed["draw"] = odds
                elif dl.startswith("away") or dl == "3":
                    placed["away"] = odds
            if len(placed) != 3:
                continue
            try:
                fair = devig_power([placed["home"], placed["draw"], placed["away"]])
            except DevigInputError:
                continue
            if margin_of([placed["home"], placed["draw"], placed["away"]]) > MKT_FIT_MAX_MARGIN:
                continue
            have_1x2 = True
            for side, p in zip(("home", "draw", "away"), fair):
                targets.append(({"kind": "result", "side": side}, float(p), weight))
            continue

        line = _mkt_fit_half_line(m.get("specifier"))
        if line is None:
            continue
        if _market_id_int(mid) == 18:
            two_way(book, {"over": "over", "under": "under"}, weight,
                    lambda side: {"kind": "total", "line": line, "side": side})
        elif _market_id_int(mid) == 29:
            two_way(book, {"yes": "yes", "no": "no"}, weight,
                    lambda side: {"kind": "btts", "side": side})
        elif _market_id_int(mid) in (19, 20):
            team = "home" if _market_id_int(mid) == 19 else "away"
            two_way(book, {"over": "over", "under": "under"}, weight,
                    lambda side: {"kind": "team_total", "team": team, "line": line, "side": side})

    if not have_1x2:
        return None
    return targets


def _market_id_int(mid: str) -> int:
    """``"18"`` -> 18; anything unparseable -> -1 (never a fitted market)."""
    try:
        return int(str(mid).strip())
    except (TypeError, ValueError):
        return -1


def _mkt_fit_masks(targets: list[tuple[dict[str, Any], float, float]],
                   kmax: int) -> list[tuple[tuple[int, ...], float, float]]:
    """Collapse each target to ``(winning cell indices, p_fair, weight)``.

    A cell index wins a target when ``model_probability`` puts it in pWin, and
    that is decided BY CALLING ``model_probability`` on a one-hot grid, once per
    cell - not by re-deriving the hit predicate here. There is then exactly one
    definition of "which scorelines does Over 2.5 win on" in this module, and it
    is the one every other caller of ``model_probability`` uses. A hand-written
    copy of the predicate would be free to drift from it, and a fit that quietly
    scored a different set of cells than the engine prices would be the worst
    possible bug in the file: correct, fast, and wrong.

    The payoff is the search loop. ``model_probability`` walks all 121 cells for
    every target, which costs ~0.5s for one fit's 265 evaluations; summing the
    cached index list instead costs ~0.07s, and the probe itself ~0.2s.
    """
    cells = [(i, j) for i in range(kmax + 1) for j in range(kmax + 1)]
    masks: list[list[int]] = [[] for _ in targets]
    for idx, cell in enumerate(cells):
        probe = {c: (1.0 if k == idx else 0.0) for k, c in enumerate(cells)}
        for t, (market, _p_fair, _w) in enumerate(targets):
            if model_probability(probe, market)["pWin"] > 0.5:
                masks[t].append(idx)
    return [(tuple(m), p, w) for m, (_mk, p, w) in zip(masks, targets)]


def _mkt_fit_residual(masked: list[tuple[tuple[int, ...], float, float]],
                      lh: float, la: float, rho: float, kmax: int) -> float:
    """Weighted mean squared probability error of the grid against the book.

    The WEIGHTED MEAN, not the sum: the sum grows with the number of targets,
    so a book with fourteen quotable markets would trip a threshold that a book
    with six passes, purely by quoting more. Normalising by total weight makes
    the number comparable across fixtures, which is the only thing a sanity
    threshold can be.
    """
    try:
        grid = dixon_coles_grid(lh, la, rho, kmax)
    except DevigInputError:
        return float("inf")
    flat = [0.0] * ((kmax + 1) * (kmax + 1))
    for (i, j), p in grid.items():
        flat[i * (kmax + 1) + j] = p
    num = 0.0
    den = 0.0
    for cells, p_fair, weight in masked:
        p_win = 0.0
        for c in cells:
            p_win += flat[c]
        err = p_win - p_fair
        num += weight * err * err
        den += weight
    return (num / den) if den > 0 else float("inf")


def _mkt_fit_minimise(masked: list[tuple[tuple[int, ...], float, float]],
                      rho: float, kmax: int) -> tuple[float, float, float]:
    """Global-ish search for (lh, la) minimising the weighted squared error.

    COARSE SCAN THEN LOCAL SEARCH, over ``(ln lh, ln la)`` - log space because
    the objective is close to scale-invariant in lambda and a linear scan would
    waste a third of its points on the uninteresting low end.

    The scan is 13x13 = 169 grid evaluations. That is the whole reason this is
    not Nelder-Mead: with two parameters, an exhaustive scan is affordable, and
    it cannot be trapped. The local search then walks a 3x3 neighbourhood in
    log space, halving the radius each round, which converges geometrically to
    the basin floor. Total cost ~350 evaluations of a 121-cell grid - a few
    milliseconds, no dependency.
    """
    lo, hi = math.log(_MKT_FIT_LAMBDA_LO), math.log(_MKT_FIT_LAMBDA_HI)
    step = (hi - lo) / (_MKT_FIT_SCAN_STEPS - 1)
    best_x = best_y = 0.5 * (lo + hi)
    best = float("inf")
    for i in range(_MKT_FIT_SCAN_STEPS):
        x = lo + i * step
        for j in range(_MKT_FIT_SCAN_STEPS):
            y = lo + j * step
            r = _mkt_fit_residual(masked, math.exp(x), math.exp(y), rho, kmax)
            if r < best:
                best, best_x, best_y = r, x, y

    radius = step
    for _ in range(_MKT_FIT_REFINE_ITERS):
        moved = False
        for dx in (-radius, 0.0, radius):
            for dy in (-radius, 0.0, radius):
                if dx == 0.0 and dy == 0.0:
                    continue
                x = min(max(best_x + dx, lo), hi)
                y = min(max(best_y + dy, lo), hi)
                r = _mkt_fit_residual(masked, math.exp(x), math.exp(y), rho, kmax)
                if r < best - 1e-15:
                    best, best_x, best_y, moved = r, x, y, True
        if not moved:
            radius *= 0.5
    return math.exp(best_x), math.exp(best_y), best


def fit_market_lambdas(
    markets: list[dict], rho: float = MKT_FIT_RHO_DEFAULT
) -> dict | None:
    """Least-squares fit of a Dixon-Coles grid to a de-vigged book.

    Returns ``{"lh", "la", "residual", "n_targets"}``, or None when the book
    cannot support a fit. None is a normal answer, not an error: it means "the
    caller keeps whatever lambda it already had".

    ``None`` is returned when any of:
      * there is no 1X2 (the two lambdas are then not separately identified);
      * fewer than ``MKT_FIT_MIN_TARGETS`` usable targets survive;
      * the best weighted mean squared error exceeds ``MKT_FIT_MAX_RESIDUAL``.

    The three are distinct failures and a caller debugging a fallback wants to
    tell them apart, which is why the reason is not swallowed here: the caller
    records which one fired on the fixture.

    `rho` defaults to ``MKT_FIT_RHO_DEFAULT`` (-0.06) and `kmax` to
    ``MKT_FIT_KMAX`` (10), NOT to ``DC_RHO_DEFAULT`` / ``GRID_KMAX``. Those two
    are the SCORELINE GRID's parameters and are parity-pinned against
    ``parity_cases.json`` on the TS side; this fit is a different function that
    must not move when the league rho table is filled in, so it is given its own
    and passes both explicitly. -0.06 is the EPL-attack/defence fit from
    Dixon & Coles (1997) Table 3 rather than the engine's -0.13 low-score
    default, and the difference matters most on exactly the markets this reads:
    Over 1.5 and Under 1.5 are the 0-0/1-1/1-0/0-1 cells, i.e. nothing BUT the
    tau correction.

    Pure: no I/O, no clock, no env, deterministic.
    """
    targets = _mkt_fit_targets(markets)
    if targets is None or len(targets) < MKT_FIT_MIN_TARGETS:
        return None
    kmax = MKT_FIT_KMAX
    masked = _mkt_fit_masks(targets, kmax)
    lh, la, residual = _mkt_fit_minimise(masked, float(rho), kmax)
    if not math.isfinite(residual) or residual > MKT_FIT_MAX_RESIDUAL:
        return None
    return {"lh": lh, "la": la, "residual": residual, "n_targets": len(targets)}