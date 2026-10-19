"""Â§23.14 (2026-10-19.1, PR E WS10) â€” verifier twin of the selection score.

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


def bars(P):
    """The auto-flip bars in force (contract ``selection.auto_flip_bars``)."""
    sel = _sel(P)
    b = sel.get("auto_flip_bars") if isinstance(sel.get("auto_flip_bars"), dict) else {}
    h = b.get("hysteresis") if isinstance(b.get("hysteresis"), dict) else {}

    def num(key, default):
        v = _num(b.get(key))
        return default if v is None else v

    return dict(min_days=int(num("min_days", 14.0)), min_rows=int(num("min_rows", 1500.0)),
                min_logloss_gain=num("min_logloss_gain", 0.0), min_roi=num("min_roi", 0.0),
                require_held_out=bool(b.get("require_held_out", True)),
                require_hash=bool(b.get("require_hash", True)),
                h_days=int(_num(h.get("min_days")) or 0.0),
                h_rows=int(_num(h.get("min_rows")) or 0.0),
                h_logloss=_num(h.get("min_logloss_gain")) or 0.0,
                h_roi=_num(h.get("min_roi")) or 0.0)


def _criterion(blk, bars, on=False):
    """``(ok, reasons)`` for a stamped block; fail safe on a missing number."""
    why = []
    rounds = len(blk.get("dates") or []) if isinstance(blk.get("dates"), list) else 0
    n, gain, roi = _num(blk.get("n")), _num(blk.get("logloss_gain")), _num(blk.get("roi"))
    min_days = max(0, bars["min_days"] - (bars["h_days"] if on else 0))
    min_rows = max(0, bars["min_rows"] - (bars["h_rows"] if on else 0))
    bar_gain = bars["min_logloss_gain"] - (bars["h_logloss"] if on else 0.0)
    bar_roi = bars["min_roi"] - (bars["h_roi"] if on else 0.0)
    if rounds < min_days:
        why.append(f"only {rounds} distinct graded days (need >= {min_days})")
    if n is None or n < min_rows:
        why.append(f"only {int(n) if n is not None and n >= 0 else 'no'} paired fixtures (need >= {min_rows})")
    if gain is None or gain < bar_gain:
        why.append(f"log-loss gain {gain} is below {bar_gain}")
    if roi is None or roi < bar_roi:
        why.append(f"ROI {roi} is below {bar_roi}")
    if bars["require_held_out"]:
        held = blk.get("held_out") if isinstance(blk.get("held_out"), dict) else {}
        hg, hr = _num(held.get("logloss_gain")), _num(held.get("roi"))
        if hg is None or hg < bar_gain:
            why.append(f"held-out log-loss gain {hg} is below {bar_gain}")
        if hr is None or hr < bar_roi:
            why.append(f"held-out ROI {hr} is below {bar_roi}")
    if bars["require_hash"] and not str(blk.get("data_sha256") or "").strip():
        why.append("the block carries no data hash")
    return (not why), why


def decide(P):
    """``(mode, reason)`` - the engine's rule, re-checked; never re-fits."""
    try:
        if killed():
            return "shadow", "kill switch ORACLE_SELECTION_AUTO_FLIP is off"
        sel = _sel(P)
        m = str(sel.get("mode") or "shadow").strip().lower()
        if m == "two_objective":
            return "two_objective", "contract mode is two_objective (owner-set)"
        if m == "rank_r":
            return "rank_R", "contract mode is rank_R (true off switch)"
        if m != "shadow" or not sel.get("auto_flip"):
            return "shadow", "contract auto_flip is off"
        blk = _STATE.get("selection_backtest")
        if not isinstance(blk, dict):
            return "shadow", "no selection_backtest block in method_state"
        if blk.get("approved") is not True:
            return "shadow", "backtest not approved"
        b = bars(P)
        stamped = blk.get("thresholds") if isinstance(blk.get("thresholds"), dict) else None
        if stamped is None:
            return "shadow", "backtest block has no thresholds - unreadable"
        ok_stamped, _ = _criterion(blk, {**b, **{k: stamped.get(k, b[k]) for k in
                                                ("min_days", "min_rows", "min_logloss_gain", "min_roi",
                                                 "require_held_out", "require_hash")}})
        if ok_stamped is not True:
            return "shadow", "backtest block is inconsistent with its own numbers"
        ok, why = _criterion(blk, b, on=bool(stamped.get("stay_on")))
        if not ok:
            return "shadow", "; ".join(why)
        return "two_objective", "approved: the stamped block clears every bar"
    except Exception:  # noqa: BLE001 - fail SAFE
        return "shadow", "unreadable backtest block"


def auto_flip_reasons(P):
    m, why = decide(P)
    return [] if m == "two_objective" else [why]


def mode(P):
    """``rank_R`` | ``two_objective`` | ``shadow`` (the engine's rule, re-checked)."""
    return decide(P)[0]


def two_objective(P):
    return mode(P) == "two_objective"


def quality(P, group):
    return _f((_sel(P).get("quality") or {}).get(group), 1.0)


def group_n_for(P, fams, groups):
    """``{group: min member-family n}`` â€” the same rule as the engine."""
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


def calibration_approved(P):
    """True only when the EV pick gate reads c (Â§23.14a, the same rule as ev_gate_on_vote)."""
    from . import ev_gate_flip as EFV  # noqa: PLC0415 - leaf module

    B = (P or {}).get("benter") or {}
    is_fitted = EFV.fitted(_STATE, B.get("outcomes_min_n"))
    if str(B.get("ev_gate_source") or "c") != "auto":       # pre-Â§23.14a rule
        return is_fitted and bool(B.get("ev_gate_flip_approved"))
    prof = {"ev_gate_flip_mode": B.get("ev_gate_flip_mode"), "ev_gate_flip_auto": B.get("ev_gate_flip_auto"),
            "ev_gate_flip_approved": bool(B.get("ev_gate_flip_approved"))}
    return EFV.flip_wanted(prof, is_fitted, EFV.check_block(P, _STATE)["ok"] if _STATE else False)


def p_sel(P, cand, approved=None):
    if approved is None:
        approved = calibration_approved(P)
    c = cand.get("c")
    if approved and c is not None:
        p = _f(c)
    else:
        q = _f(cand.get("fair"))
        pv = cand.get("p_vote") if cand.get("p_vote") is not None else cand.get("p")
        p = q + _f(_sel(P).get("anchor_alpha"), 0.5) * (_f(pv) - q)
    return min(0.999, max(0.001, p))


def _push(push):
    return min(1.0, max(0.0, _f(push)))


def kelly(p, push=0.0, odds=None):
    """Push-aware Kelly; p = P(win | no push): (p_win(o-1) - p_loss)/(o-1)."""
    o = _f(odds)
    if o <= 1.0:
        return 0.0
    q = _push(push)
    p_win, p_loss = p * (1.0 - q), (1.0 - p) * (1.0 - q)
    if p_win <= 0.0:
        return 0.0
    return max(0.0, (p_win * (o - 1.0) - p_loss) / (o - 1.0))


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
    q = _push(push)
    p_win, p_loss = p * (1.0 - q), (1.0 - p) * (1.0 - q)
    return p_win * math.log(1.0 + f * (o - 1.0)) + p_loss * math.log(1.0 - f)


def ev(p, push=0.0, odds=None):
    q = _push(push)
    return p * (1.0 - q) * (_f(odds) - 1.0) - (1.0 - p) * (1.0 - q)


def market_family(P, market_id):
    """Longest contract ``markets`` key that prefixes ``market_id`` (verifier twin)."""
    blk = (P or {}).get("markets") or {}
    mid = str(market_id or "")
    if not mid or not isinstance(blk, dict):
        return None
    if isinstance(blk.get(mid), dict):
        return mid
    best = None
    for key, cfg in blk.items():
        if str(key).startswith("_") or not isinstance(cfg, dict):
            continue
        if mid.startswith(str(key)) and (best is None or len(str(key)) > len(best)):
            best = str(key)
    return best


def reliability(P, market_id):
    """``clip(1 + brier_skill, 0.5, 1.0)`` once n >= min_n, else 1.0."""
    sel = _sel(P)
    fam = market_family(P, market_id) or str(market_id or "")
    blk = (_STATE.get("market_reliability") or {}).get(fam) if isinstance(_STATE, dict) else None
    if not isinstance(blk, dict):
        return 1.0
    if _f(blk.get("n"), 0.0) < _f(sel.get("reliability_min_n"), 150.0):
        return 1.0
    lo, hi = (sel.get("reliability_clip") or [0.5, 1.0])[:2]
    return min(_f(hi, 1.0), max(_f(lo, 0.5), 1.0 + _f(blk.get("brier_skill"), 0.0)))


def _rm(P, c):
    return reliability(P, c.get("market_id"))


#: Â§23.15 (2026-10-19.2): Under 3.5 / 4.5 legs get no goal-rich priority.
UNDER_RANK_IDS = frozenset(("ou_u35", "ou_u45"))


def leg_priority(r, c):
    """Fixture priority as seen by one leg: Â§9.6 (2 goal-rich, 1 senior, 0),
    except that a goal-rich fixture's Under 3.5 / 4.5 leg drops to the senior
    level (Â§23.15 rule 3)."""
    pr = r.get("priority", 0)
    if pr == 2 and (c or {}).get("market_id") in UNDER_RANK_IDS:
        return 1 if r.get("senior", True) else 0
    return pr


def _tail(r, c):
    """The rank_R tail (priority, DQ, eventId, canonical index) â€” not rank_key,
    which in two_objective mode would call back into this module."""
    dq = r.get("dq") if isinstance(r.get("dq"), dict) else None
    dqv = (dq or {}).get("score", 0.0)
    try:
        dqv = float(dqv)
    except (TypeError, ValueError):
        dqv = 0.0
    return (-leg_priority(r, c), -dqv, str(r.get("eventId")), c.get("order", 0))


def fixture_key(P, r, c):
    p = p_sel(P, c)
    push = max(0.0, _f(c.get("push")))
    g = growth(P, p, push, c.get("odds"))
    viable = g > 0 and support_ok(P, c)
    return (0 if viable else 1, -g * _rm(P, c), -weighted_support(P, c), -p, *_tail(r, c))


def slip_key(P, r, c):
    p = p_sel(P, c)
    push = max(0.0, _f(c.get("push")))
    return (-p * _rm(P, c), -growth(P, p, push, c.get("odds")), -weighted_support(P, c), *_tail(r, c))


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


def is_cap_exempt(P, kind):
    """D1: the goals/BTTS/corners slips are never counted or refused by the cap."""
    ex = ((P or {}).get("slips") or {}).get("cap_exempt")
    return isinstance(ex, list) and str(kind) in {str(k) for k in ex}


def slip_promotion_ready(P, kind):
    """D3 automation: true only when the nightly stamp says this slip is ready.

    Fail-safe: missing, unreadable or inconsistent blocks leave the slip unbooked.
    """
    blk = _STATE.get("slip_promotion") if isinstance(_STATE, dict) else None
    if not isinstance(blk, dict) or not blk.get("sha256") or not blk.get("data_window"):
        return False
    rows = blk.get("slips")
    row = rows.get(kind) if isinstance(rows, dict) else None
    if not isinstance(row, dict):
        return False
    try:
        n_members = int(row.get("n_members") or 0)
        n_ready = int(row.get("n_ready") or 0)
    except (TypeError, ValueError):
        return False
    return row.get("ready") is True and n_members > 0 and n_ready == n_members


def booked_by_default(P, kind):
    """D3: a contract ``true`` always books; a ``false`` may be promoted by the stamp."""
    S = (P or {}).get("slips") or {}
    flags = S.get("booked") if isinstance(S.get("booked"), dict) else {}
    declared = bool(flags[kind]) if kind in flags else bool(S.get("book_all_by_default", True))
    if declared:
        return True
    return slip_promotion_ready(P, kind)


def fill_priority(P):
    order = ((P or {}).get("slips") or {}).get("fill_priority")
    if isinstance(order, list) and order:
        return [str(k) for k in order]
    return [str(k) for k in (((P or {}).get("slips") or {}).get("kinds") or [])]
