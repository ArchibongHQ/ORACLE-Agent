"""§23.14 (2026-10-19.1, WS10) — the selection-score backtest writer.

The engine flips ``selection.mode`` from ``shadow`` to ``two_objective`` only
when ``method_state.selection_backtest`` says the replay cleared the contract
floors (``selection.auto_flip_min_{n,logloss_gain,roi}``).  This module is the
writer of that block: it replays every settled fixture in
``.tmp/learning/outcomes.jsonl`` under BOTH choices, on the same eligible pool:

* baseline — the market ``rank_R`` picks today;
* challenger — the market ``selection_score.best_fixture`` picks (weighted
  support, ``p_sel``, ``G × r_m``).

Only settled (outcome 1/0) fixtures where the challenger has a pick are scored.
The paired sample is the same fixtures for both arms; a fixture where the
challenger declines is a NO_BET and is not charged to the model.  ``n`` is the
number of paired, decisive fixtures with a usable price on both sides.
``logloss_gain`` is baseline log-loss minus challenger log-loss (positive is
better); ``roi`` is the flat 1-unit P&L of the challenger leg over the rows with
a price.  Pushes are settled but excluded from both probability scores, exactly
as ``promotion_report.py`` / ``panel.py`` do.

The module never changes a weight or a threshold.  It returns a dict that
``fit_method_state`` writes into ``contract/method_state.json``; the engine's
``selection_score.mode()`` re-checks every floor at read time, so a block that
loses a floor cannot flip the live mode even if it was once approved.

Row schemas
-----------
Current learning rows stamp ``green_groups`` / ``opposing_groups``; the WS2d
staging rows predate that and carry ``groups = {name: "green" | "opposing" |
"neutral"}``.  Both are normalised here, and ``market_id`` falls back to
``type_key`` because the early rows did not carry a market id.  The fallback is
only an identity for diagnostics; eligibility is decided by the same
``is_strong`` / ``is_supported`` gates the engine uses.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.oracle_engine import directive_select as D  # noqa: E402
from tools.oracle_engine import selection_score as SS  # noqa: E402
from tools.settlement import grading, learning  # noqa: E402

PARAMS_PATH = ROOT / "contract" / "method_params.json"

_WORD = {1: "win", 0: "loss", "push": "push", "half_win": "half-win",
         "half_loss": "half-loss"}


def _f(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _outcome_word(o: Any) -> Optional[str]:
    if isinstance(o, bool):
        return None
    if isinstance(o, int) and o in (1, 0):
        return _WORD[o]
    return _WORD.get(str(o).strip().lower()) if isinstance(o, str) else _WORD.get(o)


def _decisive(o: Any) -> Optional[int]:
    """1/0 for a decisive outcome, else None (push, half result, ungraded)."""
    if isinstance(o, bool):
        return None
    if isinstance(o, int) and o in (1, 0):
        return o
    if isinstance(o, str) and o.strip() in ("1", "0"):
        return int(o.strip())
    return None


def _norm_groups(row: dict) -> tuple[dict[str, str], list[str], list[str]]:
    raw = row.get("groups")
    groups: dict[str, str] = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            val = str(v).strip().lower()
            if val in ("green", "opposing"):
                groups[str(k)] = val
            elif val in ("neutral", "na", "none"):
                groups[str(k)] = "neutral"
    green = [k for k, v in groups.items() if v == "green"]
    opposing = [k for k, v in groups.items() if v == "opposing"]
    # Newer rows carry the two lists without the mapping.
    for k in row.get("green_groups") or []:
        if k not in groups:
            groups[str(k)] = "green"
            green.append(str(k))
    for k in row.get("opposing_groups") or []:
        if k not in groups:
            groups[str(k)] = "opposing"
            opposing.append(str(k))
    return groups, green, opposing


def candidate(row: dict) -> dict:
    """One learning row as a selection-score candidate (no mutation of the row)."""
    groups, green, opposing = _norm_groups(row)
    p = _f(row.get("p"))
    fair = _f(row.get("fair"))
    odds = _f(row.get("odds"))
    edge = (p - fair) if p is not None and fair is not None else _f(row.get("edge"))
    push = max(0.0, _f(row.get("push")) or 0.0)
    ev = _f(row.get("ev"))
    if ev is None and p is not None and odds is not None:
        ev = p * (odds - 1.0) - max(0.0, 1.0 - p - push)
    n = len(groups)
    return {
        "market_id": row.get("market_id") or row.get("type_key"),
        "type_key": row.get("type_key"),
        "odds": odds,
        "fair": fair,
        "p": p,
        "p_vote": p if p is not None else _f(row.get("p_vote")),
        "edge": edge,
        "edge_vote": edge,
        "ev": ev,
        "ev_gate": _f(row.get("ev_gate")),
        "ev_gate_applies": row.get("ev_gate_applies"),
        "push": push,
        "groups": groups,
        "green_groups": green,
        "opposing_groups": opposing,
        "applicable": list(groups),
        "group_share": (len(green) / n) if n else 0.0,
        "share": (len(green) / n) if n else 0.0,
        "selectable": row.get("selectable"),
        "restricted": bool(row.get("restricted")),
        "cls": row.get("cls"),
        "tier": row.get("tier"),
    }

def eligible(c: dict) -> bool:
    """The same gate the live ``_choose_seven`` pool uses, minus market liveness.

    Historical rows predate ``market_id``/the current live-market table, so a
    market-table lookup would silently drop rows the engine actually analysed.
    Every other §7.1 condition is applied by ``is_strong`` / ``is_supported``
    and the explicit checks below.
    """
    if c.get("selectable") is False or c.get("restricted"):
        return False
    if not ((c.get("odds") or 0.0) > 1.0 and (c.get("fair") or 0.0) > 0.0):
        return False
    if c.get("p") is None or c.get("edge") is None:
        return False
    return bool(D.is_strong(c) or D.is_supported(c))


def _logloss(p: float, y: int) -> float:
    p = min(1.0 - 1e-6, max(1e-6, p))
    return -(y * math.log(p) + (1 - y) * math.log(1.0 - p))


def fixtures(rows: list[dict]) -> dict[tuple[str, str], list[dict]]:
    """Group rows by ``(date, eventId)``; the fixture is the selection unit."""
    out: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in rows:
        if not isinstance(r, dict):
            continue
        date, event = r.get("date"), r.get("eventId")
        if date and event:
            out[(str(date), str(event))].append(r)
    return dict(out)


def _write_bars(sel: dict, stay_on: bool) -> dict:
    """The bars the writer applies, with the contract hysteresis while already on.

    The stamped block carries THESE values, so the engine's read-time
    consistency check can re-derive ``approved`` from the block alone.
    """
    b = sel.get("auto_flip_bars") if isinstance(sel.get("auto_flip_bars"), dict) else {}
    h = b.get("hysteresis") if isinstance(b.get("hysteresis"), dict) else {}

    def num(src, key, default=0.0):
        try:
            return float(src.get(key, default))
        except (TypeError, ValueError):
            return float(default)

    on = bool(stay_on)
    return {
        "min_days": max(0, int(num(b, "min_days", 14)) - (int(num(h, "min_days")) if on else 0)),
        "min_rows": max(0, int(num(b, "min_rows", 1500)) - (int(num(h, "min_rows")) if on else 0)),
        "min_logloss_gain": round(num(b, "min_logloss_gain") - (num(h, "min_logloss_gain") if on else 0.0), 9),
        "min_roi": round(num(b, "min_roi") - (num(h, "min_roi") if on else 0.0), 9),
        "require_held_out": bool(b.get("require_held_out", True)),
        "require_hash": bool(b.get("require_hash", True)),
        "stay_on": on,
    }


def _summarise(pairs: list[dict]) -> Optional[dict]:
    """``{n, logloss_*, roi*, ...}`` for one set of paired decisive fixtures."""
    n = len(pairs)
    if n == 0:
        return None
    ll_base = sum(p["ll_base"] for p in pairs)
    ll_two = sum(p["ll_two"] for p in pairs)
    pnl_two = sum(p["pnl_two"] for p in pairs)
    pnl_base = sum(p["pnl_base"] for p in pairs)
    return {
        "n": n,
        "logloss_baseline": round(ll_base / n, 6),
        "logloss_two_objective": round(ll_two / n, 6),
        "logloss_gain": round((ll_base - ll_two) / n, 6),
        "roi": round(pnl_two / n, 6),
        "roi_baseline": round(pnl_base / n, 6),
        "n_picks_differ": sum(1 for p in pairs if p["differ"]),
        "n_baseline_is_pick": sum(1 for p in pairs if p["baseline_pick"]),
    }


def rows_sha256(rows: list[dict]) -> str:
    """Deterministic sha256 of the outcome rows (the stamped data hash)."""
    h = hashlib.sha256()
    for r in rows:
        h.update(json.dumps(r, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()


def backtest(rows: list[dict], params: dict, state: Optional[dict] = None,
             source_sha256: Optional[str] = None) -> Optional[dict]:
    """Paired rank_R-vs-two-objective replay; None when no fixture is scorable.

    §23.14 close-out WP-1.4 (2026-10-19.3): the block also carries the
    chronologically held-out tail (newest 30% of graded days), the data window,
    the outcomes-file sha256 and the exact bars it used. The engine re-checks
    all of them; ``approved`` is false whenever a required number is missing.
    """
    if not isinstance(params, dict):
        return None
    sel = params.get("selection") or {}
    prev = (state or {}).get("selection_backtest") if isinstance(state, dict) else None
    stay_on = bool(isinstance(prev, dict) and prev.get("approved") is True)
    bars = _write_bars(sel, stay_on)

    n_pool = n_two_none = 0
    dates: set[str] = set()
    pairs: list[dict] = []
    for (date, event), group in sorted(fixtures(rows).items()):
        pool = []
        for row in group:
            c = candidate(row)
            c["_row"] = row
            if eligible(c):
                pool.append(c)
        if not pool:
            continue
        n_pool += 1
        rec = {"eventId": event, "labels": {"senior": True}}
        base = min((c for c in pool), key=lambda c: D.rank_R(rec, c, pool.index(c)))
        two = SS.best_fixture(pool, rec, state=state)
        if two is None:
            n_two_none += 1
            continue
        row = two.get("_row") or {}
        y = _decisive(row.get("outcome"))
        if y is None:
            continue
        p_base, p_two = _f(base.get("p")), SS.p_sel(two)
        if p_base is None or p_two is None:
            continue
        out = _outcome_word(row.get("outcome"))
        a = grading.pnl_units(out, two.get("odds")) if out else None
        b = grading.pnl_units(out, base.get("odds")) if out else None
        if a is None or b is None:
            continue
        dates.add(date)
        pairs.append(dict(date=date, ll_base=_logloss(p_base, y), ll_two=_logloss(p_two, y),
                          pnl_base=b, pnl_two=a,
                          differ=(base.get("market_id"), base.get("type_key")) !=
                                 (two.get("market_id"), two.get("type_key")),
                          baseline_pick=bool(row.get("is_pick"))))

    overall = _summarise(pairs)
    if overall is None:
        return None
    rounds = sorted(dates)
    held = None
    if len(rounds) >= 2:
        k = max(1, int(math.ceil(len(rounds) * 0.3)))
        held_dates = set(rounds[-k:])
        held = _summarise([p for p in pairs if p["date"] in held_dates])
    approved = (overall["n"] >= bars["min_rows"] and len(rounds) >= bars["min_days"]
                and overall["logloss_gain"] >= bars["min_logloss_gain"]
                and overall["roi"] >= bars["min_roi"])
    if bars["require_held_out"]:
        approved = bool(approved and held is not None
                        and held["logloss_gain"] >= bars["min_logloss_gain"]
                        and held["roi"] >= bars["min_roi"])
    if bars["require_hash"]:
        approved = bool(approved and str(source_sha256 or "").strip())
    return {
        "approved": bool(approved),
        "n": overall["n"],
        "logloss_gain": overall["logloss_gain"],
        "roi": overall["roi"],
        "logloss_baseline": overall["logloss_baseline"],
        "logloss_two_objective": overall["logloss_two_objective"],
        "roi_baseline": overall["roi_baseline"],
        "n_roi": overall["n"],
        "n_fixtures_with_pool": n_pool,
        "n_two_objective_declined": n_two_none,
        "n_picks_differ": overall["n_picks_differ"],
        "n_baseline_is_pick": overall["n_baseline_is_pick"],
        "dates": rounds,
        "data_window": {"start": rounds[0], "end": rounds[-1]},
        "data_sha256": source_sha256,
        "held_out": held,
        "thresholds": bars,
        "version": params.get("METHOD_VERSION"),
    }


def write_block(path: Path | str, block: dict, params: dict) -> bool:
    """Merge ONLY ``selection_backtest`` into a state file (atomic, no other key changes)."""
    from datetime import datetime, timezone

    from tools.settlement import fit_method_state as F  # lazy: avoids an import cycle

    p = Path(path)
    if p.exists():
        try:
            state = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = None
    else:
        state = None
    if not isinstance(state, dict):
        state = {}
    state.setdefault("version", params.get("METHOD_VERSION"))
    state.setdefault("fitted_at", datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    state["selection_backtest"] = block
    return F.write_state(state, p)


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Write the WS10 selection_backtest block")
    ap.add_argument("--outcomes", default=str(learning.OUTCOMES_PATH))
    ap.add_argument("--params", default=str(PARAMS_PATH))
    ap.add_argument("--state", default=None, help="merge the block into this method_state.json")
    ap.add_argument("--write", action="store_true", help="write --state (default: print only)")
    ap.add_argument("--json", action="store_true", help="print the block as JSON")
    args = ap.parse_args(argv)

    params = json.loads(Path(args.params).read_text(encoding="utf-8"))
    outcomes_path = Path(args.outcomes)
    try:
        source_sha = hashlib.sha256(outcomes_path.read_bytes()).hexdigest()
    except OSError:
        source_sha = None
    prev_state = None
    if args.state and Path(args.state).exists():
        try:
            prev_state = json.loads(Path(args.state).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            prev_state = None
    rows = learning.load_outcomes(outcomes_path)
    block = backtest(rows, params, state=prev_state, source_sha256=source_sha)
    if block is None:
        print(f"[selection-backtest] {len(rows)} rows, no paired decisive fixtures - nothing written")
        return 0
    print(json.dumps(block, indent=2) if args.json
          else ("[selection-backtest] " + json.dumps(block, ensure_ascii=False)))
    if args.write:
        if not args.state:
            print("[selection-backtest] --write needs --state", file=sys.stderr)
            return 2
        wrote = write_block(args.state, block, params)
        print(f"[selection-backtest] {'wrote' if wrote else 'unchanged'} {args.state}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

