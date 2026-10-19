"""§23.13 verifier twin of ``tools/oracle_engine/market_promotion.py`` (mirrors it op for op).

Reads the contract ``P`` and the run's ``method_state``; fail SAFE (any doubt -> no
promotion; ``ORACLE_MARKET_AUTO_PROMOTE=off`` -> no promotion).
"""
from __future__ import annotations

import math
import os

_OFF = frozenset(("off", "0", "false", "no", "shadow", "disabled"))
_STATE: dict = {}


def configure(state):
    global _STATE
    _STATE = state if isinstance(state, dict) else {}


def killed():
    try:
        return os.environ.get("ORACLE_MARKET_AUTO_PROMOTE", "").strip().lower() in _OFF
    except Exception:  # noqa: BLE001 - fail SAFE
        return True


def _num(v):
    if isinstance(v, bool) or v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _bar_ok(entry, bar):
    if not isinstance(entry, dict):
        return False
    bar = bar if isinstance(bar, dict) else {}
    n, roi = _num(entry.get("n")), _num(entry.get("roi"))
    if n is None or roi is None:
        return False
    min_n, min_roi = _num(bar.get("min_n")), _num(bar.get("min_roi"))
    if n < (min_n if min_n is not None else 150.0):
        return False
    if roi < (min_roi if min_roi is not None else 0.0):
        return False
    if bar.get("require_logloss_beats_market", True):
        lm, lk = _num(entry.get("logloss_model")), _num(entry.get("logloss_market"))
        if lm is None or lk is None or not lm < lk:
            return False
    return True


def promoted(P):
    try:
        markets = (P or {}).get("markets")
        if killed() or not isinstance(markets, dict):
            return frozenset()
        fam = (_STATE.get("market_promotion") or {}).get("families")
        if not isinstance(fam, dict):
            return frozenset()
        bar = (P or {}).get("markets_promotion")
        return frozenset(k for k, e in fam.items()
                         if isinstance(markets.get(k), dict) and markets[k].get("status") == "shadow"
                         and _bar_ok(e, bar))
    except Exception:  # noqa: BLE001 - fail SAFE
        return frozenset()


def apply(P, blk):
    """``blk`` with promoted families shown as ``live``."""
    pr = promoted(P)
    if not pr or not isinstance(blk, dict):
        return blk
    return {k: ({**v, "status": "live"} if k in pr and isinstance(v, dict) else v)
            for k, v in blk.items()}
