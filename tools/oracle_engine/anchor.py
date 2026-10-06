"""Market anchor — the de-vigged price is the prior, the model only nudges it.

Port of the TS blend at ``oracleBetMarketEngine.ts`` ~6185-6314 (Benter
framework F2, owner rule 5: model weight <= 0.40) plus the continuous
lambda-anchor weight introduced by PR-A (``buildEnsembleLambda`` ~1665-1680).

Pure functions, no I/O. The lambda *split* itself (``deriveOddsConsistentSplit``)
belongs to ``lambda_model`` (P1); this module owns only the weights and the
probability blend so both can be tested in isolation.
"""
from __future__ import annotations

MODEL_W_FLOOR = 0.15
#: OWNER CEILING. The outer guard on the blend, enforced in BOTH `model_weight`
#: and `blend` so neither can be bypassed by a caller passing a larger weight.
#: Do not raise. The caps below are STRICTER INNER limits that sit under it.
MODEL_W_CAP = 0.40
#: INNER CAPS (Phase 4). These are not a second ceiling competing with
#: `MODEL_W_CAP` — they are the tighter bound that applies once we know WHERE
#: the lambdas came from, and `MODEL_W_CAP` remains the outer guard for any
#: caller (or future `lambdaBase`) these do not cover.
#:
#: `market`: the lambda prior IS the de-vigged price, so the model has already
#:   been pulled toward the market before `blend` runs. Blending a further 0.40
#:   of the SAME information back in double-counts it. 0.25 keeps the model as a
#:   correction without letting it restate the prior.
#: `stats`: a thin-book fallback where the market anchor could not be fitted and
#:   the lambdas are pure granular statistics. The least anchored case, so the
#:   least model weight.
MODEL_W_CAP_MARKET_BASE = 0.25
MODEL_W_CAP_STATS_BASE = 0.15

RATING_SHRINK_K = 6.0
LAMBDA_ANCHOR_BASE = 0.5  # VL_CONSTS.marketAnchorWeight

# families where the lambda DIFFERENCE drives the estimate (noisy on thin n)
_SIDE_PREFIXES = ("match_result", "dc_", "dnb_", "ah_")
#: [Phase 4] Families whose estimate is driven by a goals SUM. Previously these
#: were exempt from `sample_damp` entirely, on the reasoning that "a goals SUM is
#: far more stable than a goals DIFFERENCE". That reasoning was true of the DATA
#: and false of the MODEL: the same `min_n` (a count of recent-match rows from
#: the venue split) gates BOTH, because a sum and a difference are estimated from
#: the same thin sample by the same ensemble. Once the model is thin everywhere —
#: which is what Phase 2's `lambdaBase` and the settled evidence both say — the
#: exemption lets a totals leg on 2 games of history carry a HIGHER model weight
#: than a handicap leg on 8. The bands are unchanged (0.4 / 0.6 / 1.0); only the
#: set of families they apply to grows.
_DAMPED_PREFIXES = _SIDE_PREFIXES + ("over", "under", "btts", "gg", "team_home_",
                                     "team_away_", "home_or_over", "away_or_over")


def is_side_family(market_type: str) -> bool:
    """A STRICT SUBSET of `is_damped_family` — the original side/handicap set.

    Not on any live path: `model_weight` calls `is_damped_family`, which since
    Phase 4 also covers the goals-SUM families. Kept because it names the
    side-only rule in isolation and `_SIDE_PREFIXES` (its basis, and the head of
    `_DAMPED_PREFIXES`) reads as a subset declaration. Do NOT wire it back in
    as the gate — that is the Phase 4 regression it predates.
    """
    return market_type.startswith(_SIDE_PREFIXES)


def is_damped_family(market_type: str) -> bool:
    """True for every family whose `min_n` should cut the model weight.

    Side/handicap families (the original set) plus the goals-SUM families added
    in Phase 4. NOT every family: `corners`/`sot`/`gb_*` are excluded because the
    engine prices them off the same `ft` goal grid with no separate sample
    dependency, so a `min_n` band would be a guess about a sample they do not
    read.
    """
    return (market_type or "").lower().startswith(_DAMPED_PREFIXES)


def sample_damp(min_n: int | None, damped_family: bool) -> float:
    """Thin samples can't see class gaps the market already prices, so the model
    weight is cut. Bands unchanged from the original side-only rule.

    `damped_family` is a BOOLEAN, not a market type — the caller (`model_weight`)
    owns the classification. `min_n is None` means "no sample count was
    available", which returns 1.0: an absent count is unknown, not zero, and
    treating unknown as thin would silently halve the weight on every fixture
    whose sidecar omits the venue split (see the P1 bug-5 notes on `shrunk`,
    which make the same call for the same reason).
    """
    if not damped_family or min_n is None:
        return 1.0
    if min_n < 3:
        return 0.4
    if min_n < 6:
        return 0.6
    return 1.0


def inner_cap(lambda_base: str | None) -> float:
    """The cap that applies for a given `lambdaBase`, or `MODEL_W_CAP` if unknown.

    ASSUMPTION, STATED BECAUSE IT IS CROSS-PHASE: Phase 2 introduces a
    `lambdaBase` diagnostic on the lambda estimate with the values `"market"`
    (lambdas anchored on the de-vigged book) and `"stats"` (the granular-statistics
    fallback when the book could not be fitted). This module reads that key
    through `.get()` and treats an absent, `None` or unrecognised value as
    "unknown" → no inner cap, i.e. exactly the pre-Phase-4 behaviour. So if
    Phase 2 names the values differently, the caps simply do not engage: the
    failure mode is a missing improvement, not a wrong probability. An
    unrecognised value is deliberately NOT guessed at — mapping an unknown base
    onto the stricter `stats` cap would silently move every probability toward the
    price on the strength of a typo.

    Both caps sit UNDER `MODEL_W_CAP`, which stays the outer ceiling.
    """
    base = str(lambda_base or "").strip().lower()
    if base == "market":
        return MODEL_W_CAP_MARKET_BASE
    if base == "stats":
        return MODEL_W_CAP_STATS_BASE
    return MODEL_W_CAP


def model_weight(dqs: float, has_real_xg: bool, min_n: int | None = None,
                 market_type: str = "", *, lambda_base: str | None = None) -> float:
    """w = min(cap, 0.15 + 0.15*completeness + 0.10*realXg) * sampleDamp.

    `cap` is `MODEL_W_CAP` unless `lambda_base` names a known Phase-2 anchor, in
    which case the stricter inner cap applies. `lambda_base` is KEYWORD-ONLY and
    defaults to `None`, so every existing caller and every existing test keeps
    its current result: the parameter is additive and the default is the old
    behaviour.
    """
    completeness = max(0.0, min(1.0, dqs / 100.0))
    cap = min(MODEL_W_CAP, inner_cap(lambda_base))
    w = min(cap, MODEL_W_FLOOR + 0.15 * completeness + (0.10 if has_real_xg else 0.0))
    return w * sample_damp(min_n, is_damped_family(market_type))


def blend(q_fair: float, p_model: float, w: float) -> float:
    """pBlend = (1-w)*q_fair + w*p_model, clamped to [0.01, 0.99].
    w is itself clamped to [0, MODEL_W_CAP] so a caller can never exceed the
    owner's 0.40 ceiling by passing a larger weight."""
    w = max(0.0, min(MODEL_W_CAP, w))
    return max(0.01, min(0.99, (1.0 - w) * q_fair + w * p_model))


def lambda_anchor_weight(n: float, k: float = RATING_SHRINK_K,
                         base: float = LAMBDA_ANCHOR_BASE) -> float:
    """Weight on the market-implied lambda split: base * K/(n+K).
    Continuous in n — replaces the old ``n < 6`` cliff (n=6..9 got no anchor
    while being the most-shrunk band)."""
    n = max(0.0, float(n))
    return base * (k / (n + k))


def anchor_lambdas(lh: float, la: float, split: tuple[float, float] | None,
                   n: float) -> tuple[float, float, bool]:
    """Blend model lambdas toward the market-implied (home, away) split.
    Returns (lh, la, anchored). No full 1X2 book (split None) -> unchanged.

    TODO(P9): DEAD CODE until Phase 9. Not called from any production path and
    not called from any test - `deriveOddsConsistentSplit` (the (home, away)
    split it wants) does not exist in Python. Its replacement already shipped:
    plan Phase 2's `core.fit_market_lambdas` reads the market's own lambda
    directly off the book, per team, instead of inverting the 1X2 into a split
    and mixing it back in. Do not wire this up in the meantime: `split` here is
    a DIFFERENT quantity from a fitted lambda pair, and blending toward a
    market-implied ratio rather than a market-implied level is the bug that
    produced the France v Belgium "edge" (Belgium +0.57 goals against a market
    -1.24) that the ±10% tilt cap in Phase 2 exists to make impossible. Kept,
    not deleted: it documents the shape the TS side used, so a reader comparing
    the two engines can see what was replaced.
    """
    w = lambda_anchor_weight(n)
    if split is None or w <= 0:
        return lh, la, False
    return lh * (1 - w) + split[0] * w, la * (1 - w) + split[1] * w, True
