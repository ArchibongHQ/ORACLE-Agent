"""§11.2 / WP-2.1 (2026-10-19.3) — the verifier's independent re-derivation of a displayed stake.

Plain English: the engine shows a stake percentage on every row (Supported 0%,
pivot 0.25%, banker 0.5%, Value half-Kelly capped at 2%). Until now the verifier
read that number as data. This module recomputes it from the pick-gate
probability and EV the engine stamped on the row, so a tampered or mis-computed
stake is a check failure, not a fact.

The constants mirror the documented display-only staking convention
(``directive.display_stake``; the method has no staking rule and gates nothing
on it). Pure, no I/O, no clock.
"""
from __future__ import annotations

VALUE_KELLY_FRACTION = 0.5       # half Kelly
VALUE_KELLY_CAP = 0.05           # 5% of bankroll
VALUE_STAKE_CAP_PCT = 2.0        # shown at most 2%
PIVOT_STAKE_PCT = 0.25
BANKER_STAKE_PCT = 0.5


def _f(v, default=0.0):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    return x


def push_aware_kelly(p_win, p_push, odds):
    """Kelly fraction on P(win | no push): (p_win(o-1) - p_loss)/(o-1)."""
    o = _f(odds)
    p = _f(p_win)
    q = max(0.0, min(1.0, _f(p_push)))
    if o <= 1.0 or p <= 0.0:
        return 0.0
    p_loss = 1.0 - p - q
    f = (p * (o - 1.0) - p_loss) / (o - 1.0)
    return max(0.0, f)


def display_stake(p_gate, push, odds, track, is_pivot, ev_pick, ev_min):
    """The stake percentage the engine's row must carry, or None when the row
    lacks the pick-gate numbers (then the check is ``na``, never a pass)."""
    if p_gate is None:
        return None
    if track == "supported" or (ev_pick is not None and _f(ev_pick) < _f(ev_min)):
        return 0.0
    if is_pivot:
        return PIVOT_STAKE_PCT
    if track == "banker":
        return BANKER_STAKE_PCT
    p = _f(p_gate)
    q = max(0.0, min(1.0, _f(push)))
    kelly = push_aware_kelly(p * (1.0 - q), q, odds)
    return min(VALUE_STAKE_CAP_PCT,
               100.0 * min(VALUE_KELLY_CAP, VALUE_KELLY_FRACTION * kelly))


def check_row(pick, ev_min):
    """``(want, got)`` for one slate row; ``(None, got)`` when it cannot be checked."""
    method = pick.get("method") if isinstance(pick.get("method"), dict) else {}
    got = pick.get("stake_pct")
    if not isinstance(got, (int, float)) or isinstance(got, bool):
        return None, got
    if pick.get("odds") is None or pick.get("p_push") is None:
        return None, got
    want = display_stake(method.get("p_gate"), pick.get("p_push"), pick.get("odds"),
                         pick.get("track"), bool(pick.get("is_pivot")),
                         method.get("ev_pick"), ev_min)
    return want, got


__all__ = ["VALUE_KELLY_FRACTION", "VALUE_KELLY_CAP", "VALUE_STAKE_CAP_PCT",
           "PIVOT_STAKE_PCT", "BANKER_STAKE_PCT", "push_aware_kelly",
           "display_stake", "check_row"]
