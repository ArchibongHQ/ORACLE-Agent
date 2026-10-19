"""§23.14a (2026-10-18) — writer of ``method_state.ev_gate_flip`` (automatic p_vote -> c EV-gate flip).

Plain English: before the EV pick gate may switch from ``p_vote`` to the Benter
calibration ``c``, this replay checks, on the SAME graded outcomes the nightly
fit uses and strictly out of sample, that the switch is safe:

1. **Chronological split.** Usable rows (outcome settled, not restricted, p and
   fair present) are sorted by kickoff; the earliest ``1 - eval_fraction`` are the
   fit part, the rest the evaluation part. The cut moves forward to the next new
   kickoff time, so no kickoff (and no fixture) straddles the two parts.
2. **Calibration fitted on the fit part only** (``fit_method_state.fit_benter``),
   then applied to the evaluation part: ``c = benter_c(p, fair, alpha, beta)``.
3. **Probability scores on the evaluation part** (decisive rows only, pushes and
   half results excluded): log-loss and Brier of ``p_vote``, ``c`` and the
   de-vigged ``fair``. ``logloss_gain = logloss(p_vote) - logloss(c)``.
4. **Board check.** Every evaluation row that would be an eligible leg with the
   EV test removed (``selection_backtest.eligible``) is gated twice, EV >= ev_min
   at the booked odds on ``p_vote`` and on ``c``. ``pass_fraction = picks(c) /
   picks(p_vote)``: below the bar the flip would (nearly) empty the board.
5. **ROI** at the booked odds (``grading.pnl_units``; push 0, half results half)
   of each gated set, ``delta = roi(c) - roi(p_vote)``.

``approved`` comes from ``tools.oracle_engine.ev_gate_flip.criterion`` on the
ROUNDED stamped numbers, so anyone can recompute it from the block. Learning
rows older than 2026-10-18 carry no ``p_vote`` field; for those the row's ``p``
(the value probability) stands in and ``n_p_vote_proxy`` counts them.
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.oracle_engine import directive_select as D  # noqa: E402
from tools.oracle_engine import ev_gate_flip as EF  # noqa: E402
from tools.settlement import grading, selection_backtest as SB  # noqa: E402

_SETTLED = (1, 0, "push", "half_win", "half_loss")
_WORD = {1: "win", 0: "loss", "push": "push", "half_win": "half-win", "half_loss": "half-loss"}


def _f(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _r(x: Optional[float], nd: int = 6) -> Optional[float]:
    return None if x is None else round(x, nd)


def usable(rows: list[dict]) -> list[dict]:
    """Settled, non-restricted rows with p and fair, sorted chronologically (kickoff, date, eventId)."""
    out = []
    for r in rows:
        if not isinstance(r, dict) or r.get("restricted"):
            continue
        o = r.get("outcome")
        if isinstance(o, bool) or o not in _SETTLED:
            continue
        if _f(r.get("p")) is None or _f(r.get("fair")) is None:
            continue
        out.append(r)
    out.sort(key=lambda r: (str(r.get("kickoff_utc") or ""), str(r.get("date") or ""),
                            str(r.get("eventId") or ""), str(r.get("type_key") or "")))
    return out


def split(rows: list[dict], eval_fraction: float) -> tuple[list[dict], list[dict]]:
    """``(fit, eval)``: the cut sits at ``1 - eval_fraction`` and moves forward to a new kickoff."""
    if not rows:
        return [], []
    k = int(round(len(rows) * (1.0 - float(eval_fraction))))
    k = min(max(k, 1), len(rows))
    key = lambda r: str(r.get("kickoff_utc") or "") + "|" + str(r.get("date") or "")  # noqa: E731
    while 0 < k < len(rows) and key(rows[k]) == key(rows[k - 1]):
        k += 1
    return rows[:k], rows[k:]


def _p_vote(r: dict) -> tuple[float, bool]:
    pv = _f(r.get("p_vote"))
    return (pv, False) if pv is not None else (float(r["p"]), True)


def _ll(p: float, y: int, lo: float, hi: float) -> float:
    p = min(hi, max(lo, p))
    return -(y * math.log(p) + (1 - y) * math.log(1.0 - p))


def _digest(rows: list[dict]) -> str:
    keys = ("date", "eventId", "type_key", "kickoff_utc", "p", "p_vote", "fair", "odds", "push", "outcome")
    h = hashlib.sha256()
    for r in rows:
        h.update(json.dumps([r.get(k) for k in keys], sort_keys=True, default=str).encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()[:16]


def backtest(rows: list[dict], params: dict, prev_approved: bool = False) -> Optional[dict]:
    """The ``ev_gate_flip`` block, or None below ``benter.outcomes_min_n`` usable decisive rows."""
    from tools.settlement import fit_method_state as F  # noqa: PLC0415 - fit_method_state imports this module

    bt = params["benter"]
    auto = bt.get("ev_gate_flip_auto") or {}
    clip = params["recalibration"]["p_clip"]
    lo, hi = float(clip[0]), float(clip[1])
    ev_min = float((params.get("gates") or {}).get("ev_min", 0.0))
    use = usable(rows)
    decisive = F.fit_rows(use)
    # Like every fitted component: written only once its sample reaches the threshold (below
    # it the Benter fit is not live, so the gate cannot flip and the engines say so).
    if not decisive or len(decisive) < int(bt["outcomes_min_n"]):
        return None
    fit_part, eval_part = split(use, float(auto.get("eval_fraction", 0.3)))
    tfit = F.fit_benter(F.fit_rows(fit_part), clip, 1)

    ll = {"p_vote": 0.0, "c": 0.0, "fair": 0.0}
    br = {"p_vote": 0.0, "c": 0.0, "fair": 0.0}
    n_eval = n_proxy = 0
    picks = {"eligible": 0, "p_vote": 0, "c": 0, "both": 0}
    pnl = {"p_vote": [0.0, 0], "c": [0.0, 0]}
    if tfit is not None:
        a, b = tfit["alpha"], tfit["beta"]
        for r in eval_part:
            p, f = float(r["p"]), float(r["fair"])
            pv, proxy = _p_vote(r)
            n_proxy += int(proxy)
            cc = D.benter_c(min(hi, max(lo, p)), min(hi, max(lo, f)), a, b)
            y = r.get("outcome")
            if y in (1, 0) and not isinstance(y, bool):
                n_eval += 1
                for k, q in (("p_vote", pv), ("c", cc), ("fair", f)):
                    ll[k] += _ll(q, y, lo, hi)
                    br[k] += (q - y) ** 2
            cand = SB.candidate(r)
            cand["ev_gate"] = None                    # the EV test is what is being judged
            cand["p_vote"] = pv
            if not SB.eligible(cand):
                continue
            o, q_push = cand["odds"], cand["push"]
            picks["eligible"] += 1
            pass_pv = pv * (1 - q_push) * o + q_push - 1 >= ev_min
            pass_c = cc * (1 - q_push) * o + q_push - 1 >= ev_min
            units = grading.pnl_units(_WORD[y], o)
            for k, passed in (("p_vote", pass_pv), ("c", pass_c)):
                if passed:
                    picks[k] += 1
                    if units is not None:
                        pnl[k][0] += units
                        pnl[k][1] += 1
            picks["both"] += int(pass_pv and pass_c)

    def mean(tot: float) -> Optional[float]:
        return _r(tot / n_eval) if n_eval else None

    logloss = {k: mean(v) for k, v in ll.items()}
    brier = {k: mean(v) for k, v in br.items()}
    gain = (_r(logloss["p_vote"] - logloss["c"])
            if logloss["p_vote"] is not None and logloss["c"] is not None else None)
    roi = {k: (_r(v[0] / v[1]) if v[1] else None) for k, v in pnl.items()}
    roi.update(n_p_vote=pnl["p_vote"][1], n_c=pnl["c"][1],
               delta=(_r(roi["c"] - roi["p_vote"]) if roi["c"] is not None and roi["p_vote"] is not None
                      else None))
    picks["pass_fraction"] = _r(picks["c"] / picks["p_vote"]) if picks["p_vote"] else None
    th = EF.thresholds(auto, bt["outcomes_min_n"], prev_approved)
    blk = {
        "n": len(decisive),
        "n_eval": n_eval,
        "n_p_vote_proxy": n_proxy,
        "logloss": logloss,
        "brier": brier,
        "logloss_gain": gain,
        "picks": picks,
        "roi": roi,
        "train_fit": tfit,
    }
    approved, reasons = EF.criterion(EF.block_numbers(blk), th)
    blk = {"approved": approved, "reasons": reasons, **blk, "thresholds": th,
           "data": {
               "rows_usable": len(use),
               "rows_fit": len(fit_part), "rows_eval": len(eval_part),
               "fit_window": [fit_part[0].get("kickoff_utc"), fit_part[-1].get("kickoff_utc")] if fit_part else None,
               "eval_window": ([eval_part[0].get("kickoff_utc"), eval_part[-1].get("kickoff_utc")]
                               if eval_part else None),
               "dates": sorted({str(r.get("date")) for r in use if r.get("date")}),
               "rows_sha256_16": _digest(use),
               "eval_fraction": float(auto.get("eval_fraction", 0.3)),
               "ev_min": ev_min,
           },
           "version": params.get("METHOD_VERSION")}
    return blk


def summary_line(blk: Optional[dict]) -> str:
    """The one nightly log line (the worker prints fit stdout verbatim)."""
    if not blk:
        return "[fit] ev_gate_flip: no settled rows - gate stays on p_vote"
    fails = [r[6:] for r in blk.get("reasons") or [] if r.startswith("FAIL: ")]
    return (f"[fit] ev_gate_flip approved={str(bool(blk.get('approved'))).lower()} "
            f"({'the EV gate reads c while the Benter fit is live' if blk.get('approved') else 'the EV gate stays on p_vote'})"
            + ("" if not fails else " - " + "; ".join(fails)))


__all__ = ["usable", "split", "backtest", "summary_line"]
