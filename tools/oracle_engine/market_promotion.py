"""§23.13 auto-promotion reader — shadow market FAMILIES that earned ``live``.

Plain English: ``contract/method_params.json`` says which markets are ``shadow``
(stake 0, never in a real slip). Instead of an owner editing that file, the nightly
fit writes ``method_state.market_promotion.families`` = the shadow families whose
settled record clears ``markets_promotion`` (n, log-loss vs the market, ROI). This
module turns that block into an overlay on the contract's market statuses.

Fail SAFE: the overlay applies only to a family that is a contract key with status
``shadow`` (never ``excluded``, never a line-level ``type_key``), only when its stored
numbers STILL clear the bar read from the contract, and never when the
``ORACLE_MARKET_AUTO_PROMOTE`` kill switch is off or anything is malformed. The verifier
mirrors this file (``tools/oracle_verify/market_promotion.py``).
"""
from __future__ import annotations

import math
import os
from typing import Any

KILL_SWITCH_ENV = "ORACLE_MARKET_AUTO_PROMOTE"
_OFF = frozenset(("off", "0", "false", "no", "shadow", "disabled"))
_PROMOTED: frozenset = frozenset()


def killed() -> bool:
    try:
        return os.environ.get(KILL_SWITCH_ENV, "").strip().lower() in _OFF
    except Exception:  # noqa: BLE001 - fail SAFE
        return True


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def bar_ok(entry: Any, bar: Any) -> bool:
    """True when one stored family record clears the contract's ``markets_promotion`` bar."""
    if not isinstance(entry, dict):
        return False
    bar = bar if isinstance(bar, dict) else {}
    n, roi = _num(entry.get("n")), _num(entry.get("roi"))
    if n is None or roi is None:
        return False
    if n < (_num(bar.get("min_n")) if _num(bar.get("min_n")) is not None else 150.0):
        return False
    if roi < (_num(bar.get("min_roi")) if _num(bar.get("min_roi")) is not None else 0.0):
        return False
    if bar.get("require_logloss_beats_market", True):
        lm, lk = _num(entry.get("logloss_model")), _num(entry.get("logloss_market"))
        if lm is None or lk is None or not lm < lk:
            return False
    return True


def promoted_families(state: Any, markets: Any, bar: Any) -> frozenset:
    """The shadow families whose stored record clears the bar (empty on any doubt)."""
    try:
        if killed() or not isinstance(state, dict) or not isinstance(markets, dict):
            return frozenset()
        fam = (state.get("market_promotion") or {}).get("families")
        if not isinstance(fam, dict):
            return frozenset()
        return frozenset(
            k for k, e in fam.items()
            if isinstance(markets.get(k), dict) and markets[k].get("status") == "shadow"
            and bar_ok(e, bar))
    except Exception:  # noqa: BLE001 - fail SAFE
        return frozenset()


def configure(state: Any, params: Any) -> None:
    """Bind the run's ``method_state`` (``None`` = reference profile / no overlay)."""
    global _PROMOTED
    p = params if isinstance(params, dict) else {}
    _PROMOTED = promoted_families(state, p.get("markets"), p.get("markets_promotion"))


def promoted() -> frozenset:
    return _PROMOTED


def apply(blk: Any) -> Any:
    """``blk`` (the contract ``markets`` block) with promoted families shown as ``live``."""
    if not _PROMOTED or not isinstance(blk, dict):
        return blk
    return {k: ({**v, "status": "live"} if k in _PROMOTED and isinstance(v, dict) else v)
            for k, v in blk.items()}
