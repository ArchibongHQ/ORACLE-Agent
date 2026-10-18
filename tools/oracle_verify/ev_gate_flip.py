"""§23.14a (2026-10-18) — verifier twin of ``tools/oracle_engine/ev_gate_flip.py``.

Independent re-implementation (no engine import). It never re-fits: it reads the
``method_state.ev_gate_flip`` block the nightly fit stamped, recomputes
``approved`` from the block's own numbers and thresholds (flagging a mismatch),
recomputes the bars from the contract ``P`` and decides which probability the
EV pick gate reads. No I/O, no clock.
"""
from __future__ import annotations

import math

MODES = ("auto", "off", "on")
TOL = 1e-9


def _num(v):
    if isinstance(v, bool) or v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def fitted(state, min_n):
    b = state.get("benter") if isinstance(state, dict) else None
    if not isinstance(b, dict) or b.get("alpha") is None or b.get("beta") is None:
        return False
    n, m = _num(b.get("n")), _num(min_n)
    return n is not None and m is not None and n >= m


def bars(auto, min_n, stay_on):
    """Switch-ON bars, relaxed by hysteresis while already ON."""
    a = auto if isinstance(auto, dict) else {}
    h = a.get("hysteresis") if isinstance(a.get("hysteresis"), dict) else {}
    out = {"stay_on": bool(stay_on), "min_n": int(_num(min_n) or 0),
           "min_eval_rows": int(_num(a.get("min_eval_rows")) or 0),
           "min_eval_picks": int(_num(a.get("min_eval_picks")) or 0)}
    for key, hk in (("min_logloss_gain", "logloss_gain"), ("min_pass_fraction", "pass_fraction"),
                    ("min_roi_delta", "roi_delta")):
        base = _num(a.get(key)) or 0.0
        out[key] = round(base - ((_num(h.get(hk)) or 0.0) if stay_on else 0.0), 9)
    return out


def passes(blk, th):
    """Recompute ``approved`` from a block's numbers against bars ``th`` (missing number = fail)."""
    picks = blk.get("picks") if isinstance(blk.get("picks"), dict) else {}
    roi = blk.get("roi") if isinstance(blk.get("roi"), dict) else {}
    tests = (
        (blk.get("n"), th["min_n"]),
        (blk.get("n_eval"), th["min_eval_rows"]),
        (picks.get("p_vote"), th["min_eval_picks"]),
        (blk.get("logloss_gain"), th["min_logloss_gain"]),
        (picks.get("pass_fraction"), th["min_pass_fraction"]),
        (roi.get("delta"), th["min_roi_delta"]),
    )
    for v, bar in tests:
        x = _num(v)
        if x is None or x < float(bar) - TOL:
            return False
    return True


def check_block(P, state):
    """``{present, approved_stamped, approved_recomputed, consistent, thresholds_match,
    clears_contract, ok, reasons}`` for the stamped block (verifier report)."""
    blk = state.get("ev_gate_flip") if isinstance(state, dict) else None
    if not isinstance(blk, dict):
        return {"present": False, "ok": False,
                "reasons": ["no ev_gate_flip block in method_state.json"]}
    B = (P or {}).get("benter") or {}
    try:
        th = blk.get("thresholds")
        if not isinstance(th, dict):
            raise TypeError("no thresholds")
        stamped = bool(blk.get("approved"))
        recomputed = passes(blk, th)
        cur = bars(B.get("ev_gate_flip_auto"), B.get("outcomes_min_n"), bool(th.get("stay_on")))
        match = all(abs(float(cur[k]) - float(th.get(k))) <= TOL if k != "stay_on" else True for k in cur)
        clears = passes(blk, cur)
    except (AttributeError, KeyError, TypeError, ValueError):
        return {"present": True, "ok": False, "reasons": ["ev_gate_flip block is unreadable"]}
    reasons = list(blk.get("reasons") or []) if isinstance(blk.get("reasons"), list) else []
    if stamped != recomputed:
        reasons = ["MISMATCH: stamped approved does not follow from the block's own numbers"] + reasons
    if not match:
        reasons = ["NOTE: stamped thresholds differ from the current contract bars"] + reasons
    return {"present": True, "approved_stamped": stamped, "approved_recomputed": recomputed,
            "consistent": stamped == recomputed, "thresholds_match": match, "clears_contract": clears,
            "ok": stamped and recomputed and clears, "reasons": reasons}


def flip_wanted(prof, is_fitted, evidence_ok):
    """Does the gate read c (given ev_gate_source == "auto")?"""
    prof = prof or {}
    mode = str(prof.get("ev_gate_flip_mode") or "auto").strip().lower()
    if mode not in MODES or mode == "off" or not is_fitted:
        return False
    if mode == "on" or prof.get("ev_gate_flip_approved") is True:
        return True
    auto = prof.get("ev_gate_flip_auto")
    return bool(isinstance(auto, dict) and auto.get("enabled") and evidence_ok)
