"""§23.14 (2026-10-19.1, PR E WS10) — the two-objective selection score.

Plain English: the old key (`rank_R`) ranks a market by how many evidence
groups are green and then by the size of the vote edge; odds appear nowhere.
On 10-15 that made the biggest gap win 19 of 20 fixtures, and the chosen price
was usually worse than the alternative. This module scores a candidate on what
actually matters:

1. **Weighted support** — each applicable group votes +1/0/-1, weighted by
   ``quality[group] × n/(n + n_k)``. Three green groups built on 3 matches no
   longer beat two green groups built on 30, and corners can compete.
2. **``p_sel``** — a market-anchored probability, ``fair + alpha × (p_vote −
   fair)`` until the owner approves the Benter calibration, then ``c``.
3. **Growth ``G``** — expected log-growth of a quarter-Kelly stake at the
   booked odds. ``p`` is P(win | no refund) (market_scorer divides by 1−push),
   so ``p_win = p(1−push)``, ``p_loss = (1−p)(1−push)``, a push returns the
   stake: ``G = p_win·ln(1+f(o−1)) + p_loss·ln(1−f)``, ``EV = p_win(o−1) −
   p_loss`` (== directive_select's ``p(1−push)o + push − 1``).
4. **Reliability ``r_m``** — the market's settled Brier skill once
   ``method_state.market_reliability`` exists. Nothing writes that block yet,
   so every live call (no ``state`` passed) uses ``r_m = 1.0``.

Singles and the board take the maximum ``G × r_m``; accumulator legs take the
highest ``p_sel × r_m`` among legs with ``EV(p_sel) ≥ 0``.

Pure functions, no I/O, no clock. The verifier mirrors this file op for op
(D20).
"""
from __future__ import annotations

import math
import os
from typing import Any

from .directive import METHOD_PARAMS
from .staking import push_aware_kelly

_SEL: dict = METHOD_PARAMS.get("selection") or {}
_SLIPS: dict = METHOD_PARAMS.get("slips") or {}
_STATE: dict = {}
_BENTER: dict = {}


def configure(state: dict | None, benter: dict | None = None) -> None:
    """Bind the run's ``method_state`` (the auto-flip reads its backtest block)
    and the slate's Benter fit (``directive_select.benter_params``; the
    calibration gate needs ``source == "outcomes"``)."""
    global _STATE, _BENTER
    _STATE = state if isinstance(state, dict) else {}
    _BENTER = benter if isinstance(benter, dict) else {}


def _f(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


#: Kill switch (§23.14): any of these in ``ORACLE_SELECTION_AUTO_FLIP`` forces ``shadow``.
KILL_SWITCH_ENV = "ORACLE_SELECTION_AUTO_FLIP"
_OFF = frozenset(("off", "0", "false", "no", "shadow", "disabled"))


def killed() -> bool:
    """True when the owner's kill switch forces ``shadow`` (an unreadable env also forces it)."""
    try:
        return os.environ.get(KILL_SWITCH_ENV, "").strip().lower() in _OFF
    except Exception:  # noqa: BLE001 - fail SAFE
        return True


def _num(v: Any) -> float | None:
    """A finite float, else None (bool / junk / NaN never count as a number)."""
    if isinstance(v, bool) or v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def decide(sel: Any, state: Any) -> tuple[str, str]:
    """``(mode, reason)`` — the single source of truth for the auto-flip.

    Recomputed from the stored backtest every call (no memory), so it flips AND
    reverts from data alone. Anything missing, non-numeric or not exactly
    ``approved is True`` resolves to ``shadow`` with the reason.
    """
    try:
        sel = sel if isinstance(sel, dict) else {}
        m = str(sel.get("mode") or "shadow").strip().lower()
        if m == "two_objective":
            return "two_objective", "contract mode is two_objective (owner-set)"
        if m != "shadow" or not sel.get("auto_flip"):
            return "shadow", "contract auto_flip is off"
        blk = state.get("selection_backtest") if isinstance(state, dict) else None
        if not isinstance(blk, dict):
            return "shadow", "no selection_backtest block in method_state"
        if blk.get("approved") is not True:
            return "shadow", "backtest not approved"
        n, gain, roi = _num(blk.get("n")), _num(blk.get("logloss_gain")), _num(blk.get("roi"))
        if n is None or gain is None or roi is None:
            return "shadow", "backtest block has a missing or non-numeric n / logloss_gain / roi"
        min_n = _f(sel.get("auto_flip_min_n"), 150.0)
        min_gain = _f(sel.get("auto_flip_min_logloss_gain"), 0.0)
        min_roi = _f(sel.get("auto_flip_min_roi"), 0.0)
        if n < min_n:
            return "shadow", f"n={n:g} < {min_n:g} paired decisive fixtures"
        if gain < min_gain:
            return "shadow", f"logloss_gain={gain:+.6f} < {min_gain:+.6f}"
        if roi < min_roi:
            return "shadow", f"roi={roi:+.6f} < {min_roi:+.6f}"
        return "two_objective", f"approved: n={n:g}, logloss_gain={gain:+.6f}, roi={roi:+.6f}"
    except Exception as e:  # noqa: BLE001 - fail SAFE
        return "shadow", f"error {type(e).__name__}"


def mode() -> str:
    """``rank_R`` | ``two_objective`` | ``shadow`` (the contract's current mode).

    §23.14 owner decision 2026-10-19: keep ``shadow`` but AUTO-FLIP once the
    backtest clears its thresholds. ``method_state.selection_backtest`` =
    ``{approved, n, logloss_gain, roi}``; ``approved`` is written only by the
    backtest run, and all three numbers must clear the contract floors. The
    ``ORACLE_SELECTION_AUTO_FLIP=off`` kill switch and any error force ``shadow``.
    """
    if killed():
        return "shadow"
    return decide(_SEL, _STATE)[0]


def two_objective() -> bool:
    """True when the score drives the real picks and slips."""
    return mode() == "two_objective"


def quality(group: str) -> float:
    """Contract quality weight of one evidence group (unknown groups = 1.0)."""
    q = _SEL.get("quality") or {}
    return _f(q.get(group), 1.0)


def group_n(cand: dict, group: str) -> float:
    """Sample size behind one group's vote (candidate-stamped, else default_n)."""
    gn = cand.get("group_n") or {}
    try:
        if group in gn and gn[group] is not None:
            return max(0.0, _f(gn[group]))
    except (AttributeError, TypeError):
        pass
    return max(0.0, _f(_SEL.get("default_n"), 10.0))


def weighted_support(cand: dict) -> float:
    """``Σ w·vote / Σ w`` with ``w = quality × n/(n+n_k)``; 0 when no group."""
    groups = cand.get("groups") or {}
    if not isinstance(groups, dict) or not groups:
        return 0.0
    green = set(cand.get("green_groups") or [])
    opposing = set(cand.get("opposing_groups") or [])
    nk = max(0.0, _f(_SEL.get("n_k"), 4.0))
    num = den = 0.0
    for g in groups:
        n = group_n(cand, g)
        w = quality(g) * (n / (n + nk) if (n + nk) > 0 else 0.0)
        if w <= 0:
            continue
        vote = 1.0 if g in green else (-1.0 if g in opposing else 0.0)
        num += w * vote
        den += w
    return (num / den) if den > 0 else 0.0


def support_ok(cand: dict) -> bool:
    """The evidence gate: no opposing group and support >= selection.min_support."""
    if cand.get("opposing_groups"):
        return False
    return weighted_support(cand) >= _f(_SEL.get("min_support"), 0.6)


def calibration_approved(benter: dict | None = None) -> bool:
    """True only when the EV pick gate itself reads c (§23.14a ``ev_gate_flip.decide``:
    a fitted calibration AND the flip approved by evidence or manual override).
    ``benter`` (``directive_select.benter_params``) overrides the fit read from the
    bound ``method_state``."""
    from . import ev_gate_flip as EF  # noqa: PLC0415 - leaf module, keeps the import graph flat

    try:
        bt = METHOD_PARAMS.get("benter") or {}
        is_fitted = ((benter or {}).get("source") == "outcomes" if benter is not None
                     else EF.fitted(_STATE, bt.get("outcomes_min_n")))
        if str(bt.get("ev_gate_source") or "c") != "auto":       # pre-§23.14a rule
            return is_fitted and bool(bt.get("ev_gate_flip_approved"))
        return EF.decide(bt, is_fitted, _STATE)[0] == "c"
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


def p_sel(cand: dict, approved: bool | None = None) -> float:
    """Market-anchored probability: ``q + α(p_vote − q)``, or ``c`` once approved."""
    if approved is None:
        approved = calibration_approved()
    c = cand.get("c")
    if approved and c is not None:
        p = _f(c)
    else:
        q = _f(cand.get("fair"))
        pv = cand.get("p_vote") if cand.get("p_vote") is not None else cand.get("p")
        p = q + _f(_SEL.get("anchor_alpha"), 0.5) * (_f(pv) - q)
    return min(0.999, max(0.001, p))

def kelly(p: float, push: float = 0.0, odds: float | None = None) -> float:
    """Full push-aware Kelly fraction (0 when there is no edge).

    ``p`` is P(win | no push); the same call as directive_select's stake:
    ``push_aware_kelly(p(1−push), push, odds)``.
    """
    o = _f(odds)
    if o <= 1.0:
        return 0.0
    q = min(1.0, max(0.0, _f(push)))
    return push_aware_kelly(p * (1.0 - q), q, o)


def stake_fraction(p: float, push: float = 0.0, odds: float | None = None) -> float:
    """Quarter-Kelly, capped at ``selection.kelly_cap`` (the growth test's f)."""
    f = _f(_SEL.get("kelly_fraction"), 0.25) * kelly(p, push, odds)
    return min(_f(_SEL.get("kelly_cap"), 0.05), max(0.0, f))


def growth(p: float, push: float = 0.0, odds: float | None = None,
           f: float | None = None) -> float:
    """Expected log-growth of one stake at the booked odds (0 when f = 0)."""
    o = _f(odds)
    if o <= 1.0:
        return 0.0
    if f is None:
        f = stake_fraction(p, push, o)
    if f <= 0.0:
        return 0.0
    if f >= 1.0:
        return float("-inf")
    q = min(1.0, max(0.0, _f(push)))
    p_win, p_loss = p * (1.0 - q), (1.0 - p) * (1.0 - q)   # push: stake back, log term 0
    return p_win * math.log(1.0 + f * (o - 1.0)) + p_loss * math.log(1.0 - f)


def ev(p: float, push: float = 0.0, odds: float | None = None) -> float:
    """EV per unit stake: win pays odds-1, push refunds, loss costs 1.

    ``p`` is P(win | no push): ``p_win(o−1) − p_loss`` with ``p_win = p(1−push)``.
    """
    o = _f(odds)
    q = min(1.0, max(0.0, _f(push)))
    return p * (1.0 - q) * (o - 1.0) - (1.0 - p) * (1.0 - q)


def reliability(market_id: str | None, state: dict | None = None) -> float:
    """``clip(1 + brier_skill, 0.5, 1.0)`` once n >= min_n, else 1.0.

    ``method_state.market_reliability.<family> = {n, brier_skill}`` is written by
    ``promotion_report.py``; a missing block leaves the market at 1.0.
    """
    from . import market_scorer as MS  # noqa: PLC0415 - keeps import graph acyclic

    fam = MS.market_family(market_id) or str(market_id or "")
    st = state if state is not None else _STATE
    blk = ((st or {}).get("market_reliability") or {}).get(fam)
    if not isinstance(blk, dict):
        return 1.0
    try:
        if _f(blk.get("n"), 0.0) < _f(_SEL.get("reliability_min_n"), 150.0):
            return 1.0
    except (TypeError, ValueError):
        return 1.0
    lo, hi = (_SEL.get("reliability_clip") or [0.5, 1.0])[:2]
    return min(_f(hi, 1.0), max(_f(lo, 0.5), 1.0 + _f(blk.get("brier_skill"), 0.0)))


def _tail(rec: dict, cand: dict, idx: int) -> tuple:
    """Today's deterministic rank tail: priority, DQ, eventId, canonical index."""
    from .directive_select import rank_R  # noqa: PLC0415 - import cycle

    return rank_R(rec or {}, cand, idx)[5:]


def _score(rec: dict, cand: dict, idx: int, state: dict | None,
           approved: bool | None) -> dict:
    p = p_sel(cand, approved)
    push = max(0.0, _f(cand.get("push")))
    g = growth(p, push, cand.get("odds"))
    r = reliability(cand.get("market_id"), state)
    return dict(p=p, push=push, growth=g, support=weighted_support(cand),
                r_m=r, ev=ev(p, push, cand.get("odds")))


def fixture_key(rec: dict, cand: dict, idx: int = 0, state: dict | None = None,
                approved: bool | None = None) -> tuple:
    """Ascending key for the per-fixture / board / singles choice.

    ``(0/1, -G·r_m, -support, -p_sel, rank_R tail)``; a candidate with ``G <= 0``
    or failed support sorts after every viable one.
    """
    s = _score(rec, cand, idx, state, approved)
    viable = s["growth"] > 0 and support_ok(cand)
    return (0 if viable else 1, -s["growth"] * s["r_m"], -s["support"], -s["p"],
            *_tail(rec, cand, idx))


def slip_key(rec: dict, cand: dict, idx: int = 0, state: dict | None = None,
             approved: bool | None = None) -> tuple:
    """Ascending key for an accumulator leg: ``p_sel × r_m``, then growth."""
    s = _score(rec, cand, idx, state, approved)
    return (-s["p"] * s["r_m"], -s["growth"], -s["support"], *_tail(rec, cand, idx))


def slip_leg(cands: list[dict], rec: dict, state: dict | None = None,
             approved: bool | None = None, p_min: float | None = None) -> dict | None:
    """Best accumulator leg: max ``p_sel × r_m`` with ``EV(p_sel) >= 0``."""
    viable = []
    for i, c in enumerate(cands):
        if not support_ok(c):
            continue
        s = _score(rec or {}, c, i, state, approved)
        if p_min is not None and s["p"] < p_min:
            continue
        if s["ev"] < 0:
            continue
        viable.append((slip_key(rec or {}, c, i, state, approved), c))
    if not viable:
        return None
    viable.sort(key=lambda t: t[0])
    return viable[0][1]


def best_fixture(cands: list[dict], rec: dict, state: dict | None = None,
                 approved: bool | None = None) -> dict | None:
    """Best candidate for the per-fixture / board / singles choice (None when no leg)."""
    scored = []
    for i, c in enumerate(cands):
        if not support_ok(c):
            continue
        k = fixture_key(rec or {}, c, i, state, approved)
        if k[0] != 0:                     # G <= 0
            continue
        scored.append((k, c))
    if not scored:
        return None
    scored.sort(key=lambda t: t[0])
    return scored[0][1]


def describe(rec: dict, cand: dict, idx: int = 0, state: dict | None = None,
             approved: bool | None = None) -> dict:
    """The selection block written on a pick (census + HTML)."""
    s = _score(rec or {}, cand, idx, state, approved)
    return dict(mode=mode(), p_sel=round(s["p"], 6), support=round(s["support"], 6),
                growth=round(s["growth"], 6), r_m=round(s["r_m"], 6),
                ev=round(s["ev"], 6), market_id=cand.get("market_id"),
                type_key=cand.get("type_key"))


def max_slips_per_fixture() -> int:
    """Owner decision 2026-10-16: at most 3 booked slips may share a fixture."""
    try:
        return max(1, int(_SLIPS.get("max_slips_per_fixture", 3)))
    except (TypeError, ValueError):
        return 3


def fill_priority() -> list[str]:
    """Contract ``slips.fill_priority`` (falls back to the declared kind order)."""
    order = _SLIPS.get("fill_priority")
    if isinstance(order, list) and order:
        return [str(k) for k in order]
    return [str(k) for k in (_SLIPS.get("kinds") or [])]


__all__ = ["configure", "mode", "two_objective", "quality", "group_n", "weighted_support", "support_ok",
           "calibration_approved", "p_sel", "kelly", "stake_fraction", "growth", "ev",
           "reliability", "fixture_key", "slip_key", "slip_leg", "best_fixture", "describe",
           "max_slips_per_fixture", "fill_priority"]
