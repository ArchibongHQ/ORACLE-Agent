"""§23.14a (2026-10-19.1 amendment, 2026-10-18) — the automatic p_vote -> c EV-gate flip.

Plain English: the EV pick gate tests each leg on ``p_vote`` until the Benter
calibration ``c`` is fitted. Flipping it to ``c`` used to need a manual owner
flag, because an earlier replay showed EV-on-c emptying the board. The nightly
fitter (``tools/settlement/ev_gate_flip.py``) now measures, out of sample, on
the same graded outcomes:

* does ``c`` predict better than ``p_vote`` (log-loss)?
* would enough of today's p_vote-gated picks still pass on ``c`` (board not
  emptied)?
* is the c-gated ROI no worse than the p_vote-gated ROI (minus a tolerance)?

and stamps ``method_state.ev_gate_flip = {approved, reasons, thresholds, ...}``.
This module holds the pure criterion (shared by the fitter and the engine read)
and the read-time decision. The verifier has its own twin
(``tools/oracle_verify/ev_gate_flip.py``). No I/O, no clock.

Read-time decision (``decide``), first match wins:

1. ``benter.ev_gate_flip_mode == "off"`` (or an unknown mode) -> p_vote (emergency stop);
2. the Benter fit is not live (n < outcomes_min_n) -> p_vote;
3. mode ``"on"`` or the legacy ``benter.ev_gate_flip_approved: true`` -> c (manual force);
4. ``ev_gate_flip_auto.enabled`` and the stamped block is approved, internally
   consistent and still clears the CURRENT contract thresholds -> c;
5. otherwise p_vote.
"""
from __future__ import annotations

import math
from typing import Any

MODES = ("auto", "off", "on")
# Criterion keys, in the order the reasons list them.
_CHECKS = ("n", "n_eval", "n_p_vote_picks", "logloss_gain", "pass_fraction", "roi_delta")
_TOL = 1e-9


def _f(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def fitted(state: dict | None, outcomes_min_n: Any) -> bool:
    """The Benter fit is live: alpha, beta present and n >= outcomes_min_n (= benter_params source 'outcomes')."""
    b = (state or {}).get("benter") if isinstance(state, dict) else None
    if not isinstance(b, dict) or b.get("alpha") is None or b.get("beta") is None:
        return False
    n, m = _f(b.get("n")), _f(outcomes_min_n)
    return n is not None and m is not None and n >= m


def thresholds(auto: dict | None, outcomes_min_n: Any, prev_approved: bool) -> dict:
    """The bars in force: the switch-ON bars, relaxed by ``hysteresis`` while already ON."""
    a = auto if isinstance(auto, dict) else {}
    h = a.get("hysteresis") if isinstance(a.get("hysteresis"), dict) else {}
    on = bool(prev_approved)

    def relax(key: str, hkey: str) -> float:
        base = _f(a.get(key))
        base = 0.0 if base is None else base
        return round(base - ((_f(h.get(hkey)) or 0.0) if on else 0.0), 9)

    return {
        "stay_on": on,
        "min_n": int(_f(outcomes_min_n) or 0),
        "min_eval_rows": int(_f(a.get("min_eval_rows")) or 0),
        "min_eval_picks": int(_f(a.get("min_eval_picks")) or 0),
        "min_logloss_gain": relax("min_logloss_gain", "logloss_gain"),
        "min_pass_fraction": relax("min_pass_fraction", "pass_fraction"),
        "min_roi_delta": relax("min_roi_delta", "roi_delta"),
    }


def criterion(nums: dict, th: dict) -> tuple[bool, list[str]]:
    """``(approved, reasons)`` from the stamped numbers and the bars. A missing
    number fails its check (fail safe). One plain-English reason per check."""
    reasons: list[str] = []
    ok = True

    def check(passed: bool, text: str) -> None:
        nonlocal ok
        ok = ok and passed
        reasons.append(("PASS: " if passed else "FAIL: ") + text)

    n, ne, npv = _f(nums.get("n")), _f(nums.get("n_eval")), _f(nums.get("n_p_vote_picks"))
    gain, pf, rd = _f(nums.get("logloss_gain")), _f(nums.get("pass_fraction")), _f(nums.get("roi_delta"))
    check(n is not None and n >= th["min_n"],
          f"{0 if n is None else int(n)} settled rows (need >= {th['min_n']} for a fitted calibration)")
    check(ne is not None and ne >= th["min_eval_rows"],
          f"{0 if ne is None else int(ne)} out-of-sample rows to judge c on (need >= {th['min_eval_rows']})")
    check(npv is not None and npv >= th["min_eval_picks"],
          f"{0 if npv is None else int(npv)} out-of-sample p_vote-gated picks to judge the board on "
          f"(need >= {th['min_eval_picks']})")
    check(gain is not None and gain >= th["min_logloss_gain"] - _TOL,
          ("c's out-of-sample log-loss is unknown" if gain is None else
           f"c beats p_vote on out-of-sample log-loss by {gain:+.6f} per row")
          + f" (need >= {th['min_logloss_gain']:+.6f})")
    check(pf is not None and pf >= th["min_pass_fraction"] - _TOL,
          ("no p_vote-gated picks, so the board-size check cannot pass" if pf is None else
           f"{pf:.1%} as many picks pass EV>=0 on c as on p_vote")
          + f" (need >= {th['min_pass_fraction']:.1%}; below it the flip would empty the board)")
    check(rd is not None and rd >= th["min_roi_delta"] - _TOL,
          ("no c-gated picks, so c-gated ROI cannot be compared" if rd is None else
           f"c-gated ROI minus p_vote-gated ROI is {rd:+.4f} per unit")
          + f" (need >= {th['min_roi_delta']:+.4f})")
    return ok, reasons


def block_numbers(blk: dict) -> dict:
    """The criterion inputs, read from a stamped block."""
    picks = blk.get("picks") if isinstance(blk.get("picks"), dict) else {}
    roi = blk.get("roi") if isinstance(blk.get("roi"), dict) else {}
    return {"n": blk.get("n"), "n_eval": blk.get("n_eval"), "n_p_vote_picks": picks.get("p_vote"),
            "logloss_gain": blk.get("logloss_gain"), "pass_fraction": picks.get("pass_fraction"),
            "roi_delta": roi.get("delta")}


def evidence(benter_cfg: dict, state: dict | None) -> tuple[bool, list[str]]:
    """Is the stamped ``ev_gate_flip`` block an approval the engine may act on?"""
    blk = (state or {}).get("ev_gate_flip") if isinstance(state, dict) else None
    if not isinstance(blk, dict):
        return False, ["no ev_gate_flip block in method_state.json (the nightly fit has not judged c yet)"]
    try:
        stamped = blk.get("thresholds") if isinstance(blk.get("thresholds"), dict) else None
        nums = block_numbers(blk)
        if stamped is None:
            return False, ["ev_gate_flip block has no thresholds - unreadable, gate stays on p_vote"]
        ok_stamped, _ = criterion(nums, stamped)
        if bool(blk.get("approved")) != ok_stamped:
            return False, ["ev_gate_flip block is inconsistent: its 'approved' does not follow from its own "
                           "numbers and thresholds - gate stays on p_vote"]
        cur = thresholds(benter_cfg.get("ev_gate_flip_auto"), benter_cfg.get("outcomes_min_n"),
                         bool(stamped.get("stay_on")))
        ok_now, why = criterion(nums, cur)
    except (AttributeError, KeyError, TypeError, ValueError):
        return False, ["ev_gate_flip block is unreadable - gate stays on p_vote"]
    return bool(blk.get("approved")) and ok_now, why


def decide(benter_cfg: dict, is_fitted: bool, state: dict | None) -> tuple[str, list[str]]:
    """``(source, reasons)`` for the EV pick gate under ``ev_gate_source = "auto"``."""
    mode = str(benter_cfg.get("ev_gate_flip_mode") or "auto").strip().lower()
    if mode not in MODES:
        return "p_vote", [f"benter.ev_gate_flip_mode {mode!r} is not auto/off/on - treated as off"]
    if mode == "off":
        return "p_vote", ["benter.ev_gate_flip_mode = off (manual emergency stop)"]
    if not is_fitted:
        return "p_vote", ["the Benter calibration is not fitted (fewer than benter.outcomes_min_n settled rows)"]
    if mode == "on" or benter_cfg.get("ev_gate_flip_approved") is True:
        return "c", ["manual override: benter.ev_gate_flip_mode = on / ev_gate_flip_approved = true"]
    auto = benter_cfg.get("ev_gate_flip_auto")
    if not (isinstance(auto, dict) and auto.get("enabled")):
        return "p_vote", ["automatic flip disabled (benter.ev_gate_flip_auto.enabled = false) and no manual approval"]
    ok, why = evidence(benter_cfg, state)
    return ("c" if ok else "p_vote"), why


__all__ = ["MODES", "fitted", "thresholds", "criterion", "block_numbers", "evidence", "decide"]
