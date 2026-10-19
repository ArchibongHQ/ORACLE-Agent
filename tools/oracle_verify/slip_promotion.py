"""D3 (2026-10-19.4) — verifier check of the ``slip_promotion`` stamp.

The nightly ``promotion_report.py --write-slip-promotion`` decides which themed
slips may be booked. The verifier never re-fits that decision; it only proves the
stamp is present, complete and internally consistent, so a hand-edited or
half-written block cannot silently start booking a slip.
"""
from __future__ import annotations


def unbooked_slips(P) -> list[str]:
    """Slips the contract declares ``booked: false`` (the D3 themed set)."""
    S = (P or {}).get("slips") or {}
    flags = S.get("booked") if isinstance(S.get("booked"), dict) else {}
    return [str(k) for k, v in flags.items() if not str(k).startswith("_") and not bool(v)]


def check_block(P, state) -> dict:
    """``{present, ok, reasons, slips}`` for the stamped promotion decisions."""
    kinds = unbooked_slips(P)
    if not kinds:
        return {"present": False, "ok": True, "reasons": [], "slips": {}}
    blk = state.get("slip_promotion") if isinstance(state, dict) else None
    if not isinstance(blk, dict):
        return {"present": False, "ok": False,
                "reasons": ["no slip_promotion block in method_state.json"], "slips": {}}
    reasons: list[str] = []
    if not blk.get("sha256"):
        reasons.append("slip_promotion carries no sha256")
    win = blk.get("data_window")
    if not isinstance(win, dict) or not win.get("from") or not win.get("to"):
        reasons.append("slip_promotion carries no data_window")
    rows = blk.get("slips") if isinstance(blk.get("slips"), dict) else {}
    out: dict[str, dict] = {}
    for kind in kinds:
        row = rows.get(kind)
        if not isinstance(row, dict):
            reasons.append(f"{kind}: no stamped decision")
            out[kind] = {"ready": False, "n_members": 0, "n_ready": 0}
            continue
        try:
            n_members = int(row.get("n_members") or 0)
            n_ready = int(row.get("n_ready") or 0)
        except (TypeError, ValueError):
            reasons.append(f"{kind}: unreadable member counts")
            out[kind] = {"ready": False, "n_members": 0, "n_ready": 0}
            continue
        ready = row.get("ready") is True
        if ready and (n_members <= 0 or n_ready != n_members or row.get("reasons")):
            reasons.append(f"{kind}: stamped ready but inconsistent "
                           f"(n_ready={n_ready}, n_members={n_members})")
            ready = False
        out[kind] = {"ready": ready, "n_members": n_members, "n_ready": n_ready}
    return {"present": True, "ok": not reasons, "reasons": reasons, "slips": out}
