"""§23.14 (2026-10-19.1, PR E WS10) — verifier twin of the selection score.

Mirrors ``tools/oracle_engine/selection_score.py`` op for op. It reads the
contract ``P`` passed by the verifier and the candidate fields the verifier
already derives (``groups``, ``group_n``, ``p_vote``, ``c``, ``fair``,
``push``, ``odds``). No I/O, no clock.
"""
from __future__ import annotations

import math
import os

_STATE: dict = {}


def configure(state):
    """Bind the verifier run's method_state (auto-flip backtest block)."""
    global _STATE
    _STATE = state if isinstance(state, dict) else {}


def _f(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _sel(P):
    return (P or {}).get("selection") or {}


_OFF = frozenset(("off", "0", "false", "no", "shadow", "disabled"))


def killed():
    """ORACLE_SELECTION_AUTO_FLIP kill switch (same rule as the engine)."""
    try:
        return os.environ.get("ORACLE_SELECTION_AUTO_FLIP", "").strip().lower() in _OFF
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


def mode(P):
    """Mirror of the engine's ``decide()``: flips only on an approved, floor-clearing block."""
    try:
        if killed():
            return "shadow"
        sel = _sel(P)
        m = str(sel.get("mode") or "shadow").strip().lower()
        if m == "two_objective":
            return m
        if m != "shadow" or not sel.get("auto_flip"):
            return "shadow"
        blk = _STATE.get("selection_backtest")
        if not isinstance(blk, dict) or blk.get("approved") is not True:
            return "shadow"
        n, gain, roi = _num(blk.get("n")), _num(blk.get("logloss_gain")), _num(blk.get("roi"))
        if n is None or gain is None or roi is None:
            return "shadow"
        if n < _f(sel.get("auto_flip_min_n"), 150.0):
            return "shadow"
        if gain < _f(sel.get("auto_flip_min_logloss_gain"), 0.0):
            return "shadow"
        if roi < _f(sel.get("auto_flip_min_roi"), 0.0):
            return "shadow"
    except Exception:  # noqa: BLE001 - fail SAFE
        return "shadow"
    return "two_objective"


def two_objective(P):
    return mode(P) == "two_objective"


def quality(P, group):
    return _f((_sel(P).get("quality") or {}).get(group), 1.0)


def group_n_for(P, fams, groups):
    """``{group: min member-family n}`` — the same rule as the engine."""
    members = {g["name"]: tuple(g["members"]) for g in
               ((P or {}).get("evidence_groups") or {}).get("groups") or []}
    names = groups.keys() if isinstance(groups, dict) else \
        [e.get("group") for e in (groups or []) if isinstance(e, dict)]
    out = {}
    for g in names:
        if not g:
            continue
        ns = []
        for m in members.get(g, ()):
            f = (fams or {}).get(m)
            if isinstance(f, dict) and f.get("n") is not None:
                try:
                    ns.append(float(f["n"]))
                except (TypeError, ValueError):
                    pass
        if ns:
            out[g] = min(ns)
    return out


def group_n(P, cand, group):
    gn = cand.get("group_n") or {}
    if isinstance(gn, dict) and group in gn and gn[group] is not None:
        return max(0.0, _f(gn[group]))
    return max(0.0, _f(_sel(P).get("default_n"), 10.0))


def weighted_support(P, cand):
    groups = cand.get("groups")
    if isinstance(groups, dict):
        votes = dict(groups)
    elif isinstance(groups, list):
        votes = {e.get("group"): e.get("vote") for e in groups if isinstance(e, dict)}
    else:
        green = set(cand.get("green_groups") or [])
        opp = set(cand.get("opposing_groups") or [])
        votes = {g: ("green" if g in green else ("opposing" if g in opp else "neutral"))
                 for g in (cand.get("applicable_groups") or [])}
    nk = max(0.0, _f(_sel(P).get("n_k"), 4.0))
    num = den = 0.0
    for g, vote in votes.items():
        n = group_n(P, cand, g)
        w = quality(P, g) * (n / (n + nk) if (n + nk) > 0 else 0.0)
        if w <= 0:
            continue
        num += w * (1.0 if vote == "green" else (-1.0 if vote == "opposing" else 0.0))
        den += w
    return (num / den) if den > 0 else 0.0


def support_ok(P, cand):
    if cand.get("opposing_groups"):
        return False
    return weighted_support(P, cand) >= _f(_sel(P).get("min_support"), 0.6)


def p_sel(P, cand, approved=None):
    if approved is None:
        approved = bool(((P or {}).get("benter") or {}).get("ev_gate_flip_approved"))
    c = cand.get("c")
    if approved and c is not None:
        p = _f(c)
    else:
        q = _f(cand.get("fair"))
        pv = cand.get("p_vote") if cand.get("p_vote") is not None else cand.get("p")
        p = q + _f(_sel(P).get("anchor_alpha"), 0.5) * (_f(pv) - q)
    return min(0.999, max(0.001, p))


def kelly(p, push=0.0, odds=None):
    o = _f(odds)
    if o <= 1.0:
        return 0.0
    return max(0.0, (p * o - 1.0 + max(0.0, push)) / (o - 1.0))


def growth(P, p, push=0.0, odds=None):
    o = _f(odds)
    if o <= 1.0:
        return 0.0
    f = min(_f(_sel(P).get("kelly_cap"), 0.05),
            max(0.0, _f(_sel(P).get("kelly_fraction"), 0.25) * kelly(p, push, o)))
    if f <= 0.0:
        return 0.0
    if f >= 1.0:
        return float("-inf")
    p_loss = max(0.0, 1.0 - p - max(0.0, push))
    return p * math.log(1.0 + f * (o - 1.0)) + p_loss * math.log(1.0 - f)


def ev(p, push=0.0, odds=None):
    return p * (_f(odds) - 1.0) - max(0.0, 1.0 - p - max(0.0, push))


def _tail(r, c):
    """The rank_R tail (priority, DQ, eventId, canonical index) — not rank_key,
    which in two_objective mode would call back into this module."""
    dq = r.get("dq") if isinstance(r.get("dq"), dict) else None
    dqv = (dq or {}).get("score", 0.0)
    try:
        dqv = float(dqv)
    except (TypeError, ValueError):
        dqv = 0.0
    return (-r.get("priority", 0), -dqv, str(r.get("eventId")), c.get("order", 0))


def fixture_key(P, r, c):
    p = p_sel(P, c)
    push = max(0.0, _f(c.get("push")))
    g = growth(P, p, push, c.get("odds"))
    viable = g > 0 and support_ok(P, c)
    return (0 if viable else 1, -g, -weighted_support(P, c), -p, *_tail(r, c))


def slip_key(P, r, c):
    p = p_sel(P, c)
    push = max(0.0, _f(c.get("push")))
    return (-p, -growth(P, p, push, c.get("odds")), -weighted_support(P, c), *_tail(r, c))


def slip_leg(P, cands, r, p_min=None):
    viable = []
    for c in cands:
        if not support_ok(P, c):
            continue
        p = p_sel(P, c)
        if p_min is not None and p < p_min:
            continue
        if ev(p, max(0.0, _f(c.get("push"))), c.get("odds")) < 0:
            continue
        viable.append((slip_key(P, r, c), c))
    return min(viable, key=lambda t: t[0])[1] if viable else None


def best_fixture(P, cands, r):
    viable = [(fixture_key(P, r, c), c) for c in cands if support_ok(P, c)]
    viable = [(k, c) for k, c in viable if k[0] == 0]
    return min(viable, key=lambda t: t[0])[1] if viable else None


def max_slips_per_fixture(P):
    try:
        return max(1, int(((P or {}).get("slips") or {}).get("max_slips_per_fixture", 3)))
    except (TypeError, ValueError):
        return 3


def fill_priority(P):
    order = ((P or {}).get("slips") or {}).get("fill_priority")
    if isinstance(order, list) and order:
        return [str(k) for k in order]
    return [str(k) for k in (((P or {}).get("slips") or {}).get("kinds") or [])]
