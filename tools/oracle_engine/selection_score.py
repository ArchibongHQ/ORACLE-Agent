"""Â§23.14 (2026-10-19.1, PR E WS10) â€” the two-objective selection score.

Plain English: the old key (`rank_R`) ranks a market by how many evidence
groups are green and then by the size of the vote edge; odds appear nowhere.
On 10-15 that made the biggest gap win 19 of 20 fixtures, and the chosen price
was usually worse than the alternative. This module scores a candidate on what
actually matters:

1. **Weighted support** â€” each applicable group votes +1/0/-1, weighted by
   ``quality[group] Ã— n/(n + n_k)``. Three green groups built on 3 matches no
   longer beat two green groups built on 30, and corners can compete.
2. **``p_sel``** â€” a market-anchored probability, ``fair + alpha Ã— (p_vote âˆ’
   fair)`` until the owner approves the Benter calibration, then ``c``.
3. **Growth ``G``** â€” expected log-growth of a quarter-Kelly stake at the
   booked odds. ``p`` is P(win | no refund) (market_scorer divides by 1âˆ’push),
   so ``p_win = p(1âˆ’push)``, ``p_loss = (1âˆ’p)(1âˆ’push)``, a push returns the
   stake: ``G = p_winÂ·ln(1+f(oâˆ’1)) + p_lossÂ·ln(1âˆ’f)``, ``EV = p_win(oâˆ’1) âˆ’
   p_loss`` (== directive_select's ``p(1âˆ’push)o + push âˆ’ 1``).
4. **Reliability ``r_m``** â€” the market's settled Brier skill once
   ``method_state.market_reliability`` exists. Nothing writes that block yet,
   so every live call (no ``state`` passed) uses ``r_m = 1.0``.

Singles and the board take the maximum ``G Ã— r_m``; accumulator legs take the
highest ``p_sel Ã— r_m`` among legs with ``EV(p_sel) â‰¥ 0``.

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


#: Kill switch (S23.14): any of these in ``ORACLE_SELECTION_AUTO_FLIP`` forces ``shadow``.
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


def bars(sel: dict | None = None) -> dict:
    """The auto-flip bars in force, from ``selection.auto_flip_bars``."""
    src = sel if isinstance(sel, dict) else _SEL
    b = src.get("auto_flip_bars") if isinstance(src.get("auto_flip_bars"), dict) else {}

    def num(key: str, default: float) -> float:
        v = _num(b.get(key))
        return default if v is None else v

    h = b.get("hysteresis") if isinstance(b.get("hysteresis"), dict) else {}
    return dict(min_days=int(num("min_days", 14.0)), min_rows=int(num("min_rows", 1500.0)),
                min_logloss_gain=num("min_logloss_gain", 0.0), min_roi=num("min_roi", 0.0),
                require_held_out=bool(b.get("require_held_out", True)),
                require_hash=bool(b.get("require_hash", True)),
                h_days=int(_num(h.get("min_days")) or 0.0),
                h_rows=int(_num(h.get("min_rows")) or 0.0),
                h_logloss=_num(h.get("min_logloss_gain")) or 0.0,
                h_roi=_num(h.get("min_roi")) or 0.0)


def _criterion(blk: dict, bars: dict, on: bool = False) -> tuple[bool, list[str]]:
    """``(ok, reasons)`` for one stamped block against one set of bars.

    Fail safe: a missing or unreadable number fails its check. ``on`` relaxes
    the continuous bars by the contract hysteresis (the flip already stands).
    """
    why: list[str] = []
    rounds = len(blk.get("dates") or []) if isinstance(blk.get("dates"), list) else 0
    n = _num(blk.get("n"))
    gain = _num(blk.get("logloss_gain"))
    roi = _num(blk.get("roi"))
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


def decide(sel: Any, state: Any) -> tuple[str, str]:
    """``(mode, reason)`` - the single source of truth for the auto-flip.

    Recomputed from the stamped block every call (no memory), so it flips AND
    reverts from data alone. The caller must honour ``killed()``; ``mode()``
    does. ``rank_R`` is a true off switch; anything missing, inconsistent or
    not exactly ``approved is True`` resolves to ``shadow`` with the reason.
    """
    try:
        sel = sel if isinstance(sel, dict) else {}
        m = str(sel.get("mode") or "shadow").strip().lower()
        if m == "two_objective":
            return "two_objective", "contract mode is two_objective (owner-set)"
        if m == "rank_r":
            return "rank_R", "contract mode is rank_R (true off switch)"
        if m != "shadow" or not sel.get("auto_flip"):
            return "shadow", "contract auto_flip is off"
        blk = state.get("selection_backtest") if isinstance(state, dict) else None
        if not isinstance(blk, dict):
            return "shadow", "no selection_backtest block in method_state"
        if blk.get("approved") is not True:
            return "shadow", "backtest not approved"
        b = bars(sel)
        stamped = blk.get("thresholds") if isinstance(blk.get("thresholds"), dict) else None
        if stamped is None:
            return "shadow", "backtest block has no thresholds - unreadable, staying on rank_R"
        ok_stamped, _ = _criterion(blk, {**b, **{k: stamped.get(k, b[k]) for k in
                                                ("min_days", "min_rows", "min_logloss_gain", "min_roi",
                                                 "require_held_out", "require_hash")}})
        if ok_stamped is not True:
            return "shadow", ("backtest block is inconsistent: its 'approved' does not follow from "
                              "its own numbers and thresholds")
        ok, why = _criterion(blk, b, on=bool(stamped.get("stay_on")))
        if not ok:
            return "shadow", "; ".join(why)
        n, gain, roi = _num(blk.get("n")), _num(blk.get("logloss_gain")), _num(blk.get("roi"))
        return "two_objective", (f"approved: n={n:g}, logloss_gain={gain:+.6f}, roi={roi:+.6f}, "
                                  f"days={len(blk.get('dates') or [])}")
    except Exception as e:  # noqa: BLE001 - fail SAFE
        return "shadow", f"error {type(e).__name__}"


def mode() -> str:
    """``rank_R`` | ``two_objective`` | ``shadow`` (the contract's current mode).

    The ``ORACLE_SELECTION_AUTO_FLIP=off`` kill switch and any error force
    ``shadow``. ``rank_R`` is a true off switch (no auto-flip, no shadow
    choice); ``shadow`` keeps rank_R driving picks and auto-flips only on a
    stamped block that clears every ``selection.auto_flip_bars`` bar.
    """
    if killed():
        return "shadow"
    return decide(_SEL, _STATE)[0]


def auto_flip_reasons() -> list[str]:
    """Why the selection auto-flip is off (empty when it is on or manual)."""
    if killed():
        return [f"kill switch {KILL_SWITCH_ENV} is off"]
    m, why = decide(_SEL, _STATE)
    return [] if m == "two_objective" else [why]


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
    """``Î£ wÂ·vote / Î£ w`` with ``w = quality Ã— n/(n+n_k)``; 0 when no group."""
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
    """True only when the EV pick gate itself reads c (Â§23.14a ``ev_gate_flip.decide``:
    a fitted calibration AND the flip approved by evidence or manual override).
    ``benter`` (``directive_select.benter_params``) overrides the fit read from the
    bound ``method_state``."""
    from . import ev_gate_flip as EF  # noqa: PLC0415 - leaf module, keeps the import graph flat

    try:
        bt = METHOD_PARAMS.get("benter") or {}
        is_fitted = ((benter or {}).get("source") == "outcomes" if benter is not None
                     else EF.fitted(_STATE, bt.get("outcomes_min_n")))
        if str(bt.get("ev_gate_source") or "c") != "auto":       # pre-Â§23.14a rule
            return is_fitted and bool(bt.get("ev_gate_flip_approved"))
        return EF.decide(bt, is_fitted, _STATE)[0] == "c"
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


def p_sel(cand: dict, approved: bool | None = None) -> float:
    """Market-anchored probability: ``q + Î±(p_vote âˆ’ q)``, or ``c`` once approved."""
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
    ``push_aware_kelly(p(1âˆ’push), push, odds)``.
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

    ``p`` is P(win | no push): ``p_win(oâˆ’1) âˆ’ p_loss`` with ``p_win = p(1âˆ’push)``.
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
    # Â§23.14 close-out WP-2.2: the run's method_state is bound by configure();
    # an explicit state still wins (the backtest passes the staged state).
    r = reliability(cand.get("market_id"), state if state is not None else _STATE)
    return dict(p=p, push=push, growth=g, support=weighted_support(cand),
                r_m=r, ev=ev(p, push, cand.get("odds")))


def fixture_key(rec: dict, cand: dict, idx: int = 0, state: dict | None = None,
                approved: bool | None = None) -> tuple:
    """Ascending key for the per-fixture / board / singles choice.

    ``(0/1, -GÂ·r_m, -support, -p_sel, rank_R tail)``; a candidate with ``G <= 0``
    or failed support sorts after every viable one.
    """
    s = _score(rec, cand, idx, state, approved)
    viable = s["growth"] > 0 and support_ok(cand)
    return (0 if viable else 1, -s["growth"] * s["r_m"], -s["support"], -s["p"],
            *_tail(rec, cand, idx))


def slip_key(rec: dict, cand: dict, idx: int = 0, state: dict | None = None,
             approved: bool | None = None) -> tuple:
    """Ascending key for an accumulator leg: ``p_sel Ã— r_m``, then growth."""
    s = _score(rec, cand, idx, state, approved)
    return (-s["p"] * s["r_m"], -s["growth"], -s["support"], *_tail(rec, cand, idx))


def slip_leg(cands: list[dict], rec: dict, state: dict | None = None,
             approved: bool | None = None, p_min: float | None = None) -> dict | None:
    """Best accumulator leg: max ``p_sel Ã— r_m`` with ``EV(p_sel) >= 0``."""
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


def is_cap_exempt(kind: str) -> bool:
    """Owner decision 2026-10-19 (D1): these slips neither count toward the
    3-slip fixture cap nor are refused by it."""
    ex = _SLIPS.get("cap_exempt")
    return isinstance(ex, list) and str(kind) in {str(k) for k in ex}


def slip_promotion_ready(kind: str) -> bool:
    """D3 automation: true only when the nightly stamp says this slip is ready.

    Fail-safe: a missing, unreadable or internally inconsistent block leaves the
    slip unbooked. The stamp is written by ``tools/settlement/promotion_report.py``
    (``--write-slip-promotion``) and carries a data window and a sha256; the
    verifier re-checks the same shape.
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


def booked_by_default(kind: str) -> bool:
    """Owner decision 2026-10-19 (D3): themed slips book only while ``slips.booked`` says so.

    A contract ``true`` is the owner's standing choice. A contract ``false`` is the
    declared default; the nightly ``method_state.slip_promotion`` stamp may then
    promote the slip on its own evidence (D9: every human flag is automated).
    """
    flags = _SLIPS.get("booked") if isinstance(_SLIPS.get("booked"), dict) else {}
    declared = bool(flags[kind]) if kind in flags else bool(_SLIPS.get("book_all_by_default", True))
    if declared:
        return True
    return slip_promotion_ready(kind)


def fill_priority() -> list[str]:
    """Contract ``slips.fill_priority`` (falls back to the declared kind order)."""
    order = _SLIPS.get("fill_priority")
    if isinstance(order, list) and order:
        return [str(k) for k in order]
    return [str(k) for k in (_SLIPS.get("kinds") or [])]


__all__ = ["configure", "mode", "two_objective", "quality", "group_n", "weighted_support", "support_ok",
           "calibration_approved", "p_sel", "kelly", "stake_fraction", "growth", "ev",
           "reliability", "fixture_key", "slip_key", "slip_leg", "best_fixture", "describe",
           "auto_flip_reasons", "max_slips_per_fixture", "is_cap_exempt", "booked_by_default",
           "fill_priority"]
