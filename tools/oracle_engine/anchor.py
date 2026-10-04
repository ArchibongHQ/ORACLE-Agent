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
MODEL_W_CAP = 0.40
RATING_SHRINK_K = 6.0
LAMBDA_ANCHOR_BASE = 0.5  # VL_CONSTS.marketAnchorWeight

# families where the lambda DIFFERENCE drives the estimate (noisy on thin n)
_SIDE_PREFIXES = ("match_result", "dc_", "dnb_", "ah_")


def is_side_family(market_type: str) -> bool:
    return market_type.startswith(_SIDE_PREFIXES)


def sample_damp(min_n: int | None, side_family: bool) -> float:
    """Thin samples can't see class gaps the market already prices, so the
    model weight is cut for side/handicap markets only (a goals SUM is far more
    stable than a goals DIFFERENCE, so totals/BTTS are never damped)."""
    if not side_family or min_n is None:
        return 1.0
    if min_n < 3:
        return 0.4
    if min_n < 6:
        return 0.6
    return 1.0


def model_weight(dqs: float, has_real_xg: bool, min_n: int | None = None,
                 market_type: str = "") -> float:
    """w = min(0.40, 0.15 + 0.15*completeness + 0.10*realXg) * sampleDamp."""
    completeness = max(0.0, min(1.0, dqs / 100.0))
    w = min(MODEL_W_CAP, MODEL_W_FLOOR + 0.15 * completeness + (0.10 if has_real_xg else 0.0))
    return w * sample_damp(min_n, is_side_family(market_type))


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
    Returns (lh, la, anchored). No full 1X2 book (split None) -> unchanged."""
    w = lambda_anchor_weight(n)
    if split is None or w <= 0:
        return lh, la, False
    return lh * (1 - w) + split[0] * w, la * (1 - w) + split[1] * w, True
