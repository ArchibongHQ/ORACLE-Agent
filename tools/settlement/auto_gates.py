"""[2026-10-18] Nightly auto-gates: WS10 selection mode and WS9 market-family promotion.

Plain English: two switches used to need the owner (selection score `shadow` -> live; a
`shadow` market family -> `live`). Both are now DATA-DRIVEN and recomputed from scratch on
every nightly fit, so they flip on when the evidence clears the contract bar and flip back
off the night it stops clearing it. Nothing here edits a tracked contract file:

* selection mode  - `selection_backtest` (written by `selection_backtest.py`) is read by
  `tools/oracle_engine/selection_score.py` (`decide()` / `mode()`), which re-checks the floors.
* market promotion - `build_block()` below writes `method_state.market_promotion.families`
  (shadow CONTRACT FAMILIES whose settled record clears `markets_promotion`); the engine's
  `market_promotion.py` overlays them as `live` after re-checking the same bar. A line-level
  `type_key` (e.g. an Asian Handicap line) is not a contract family: it is logged as
  evidence and never promoted.

Every evaluation - flip or not - appends ONE JSON line per gate to
`.tmp/learning/auto_gates.jsonl` with the decision, the reason and the numbers. A repeat of
the same evaluation on the same date adds nothing (idempotent).

KILL SWITCHES (environment, read by the engine, the verifier and this module):
    ORACLE_SELECTION_AUTO_FLIP=off   forces selection mode `shadow`
    ORACLE_MARKET_AUTO_PROMOTE=off   forces every promoted family back to its contract status
(`off`, `0`, `false`, `no`, `shadow`, `disabled`; case-insensitive.)
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.oracle_engine import market_promotion as MP  # noqa: E402
from tools.oracle_engine import selection_score as SS  # noqa: E402
from tools.settlement import promotion_report as PR  # noqa: E402

AUDIT_PATH = ROOT / ".tmp" / "learning" / "auto_gates.jsonl"
_NUM_KEYS = ("n", "logloss_gain", "roi")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ── WS10: selection mode ─────────────────────────────────────────────────────

def selection_decision(state: Any, params: dict) -> tuple[str, str]:
    """`(mode, reason)` the engine would run with for this state (kill switch included)."""
    if SS.killed():
        return "shadow", f"kill switch {SS.KILL_SWITCH_ENV} is off"
    return SS.decide((params or {}).get("selection"), state)


def selection_record(old_state: Any, new_state: Any, params: dict, *, ts: str) -> dict:
    prev, _ = selection_decision(old_state, params)
    mode, reason = selection_decision(new_state, params)
    blk = (new_state or {}).get("selection_backtest") if isinstance(new_state, dict) else None
    blk = blk if isinstance(blk, dict) else {}
    sel = (params or {}).get("selection") or {}
    return {
        "ts": ts, "date": ts[:10], "gate": "selection_mode",
        "decision": mode, "previous": prev, "transition": mode != prev,
        "reason": reason,
        "numbers": {"approved": blk.get("approved"), **{k: blk.get(k) for k in _NUM_KEYS},
                    "floors": {"n": sel.get("auto_flip_min_n"),
                               "logloss_gain": sel.get("auto_flip_min_logloss_gain"),
                               "roi": sel.get("auto_flip_min_roi")}},
        "kill_switch": SS.killed(),
    }


# ── WS9: market-family promotion ─────────────────────────────────────────────

def _entry(b: dict) -> dict:
    return {k: b.get(k) for k in ("n", "n_decisive", "roi", "logloss_model", "logloss_market", "brier_skill")}


def build_block(rows: list[dict], params: dict) -> Optional[dict]:
    """`{families: {id: stats}, bar}` for shadow CONTRACT families whose verdict qualifies,
    else None. Pure; reuses `promotion_report.build_report` / `promotion_verdict`."""
    rep = PR.build_report(rows, params)
    states = PR.market_status(params)
    fams = {b["market"]: _entry(b) for b in rep["blocks"]
            if b["qualifies"] and b["market"] in states and states[b["market"]]["status"] == "shadow"}
    return {"families": dict(sorted(fams.items())), "bar": rep["promotion"]} if fams else None


def promotion_record(old_state: Any, new_state: Any, rows: list[dict], params: dict, *, ts: str) -> dict:
    markets = (params or {}).get("markets")
    bar = (params or {}).get("markets_promotion")
    rep = PR.build_report(rows, params)
    states = PR.market_status(params)
    prev = set(MP.promoted_families(old_state, markets, bar))
    now_set = set(MP.promoted_families(new_state, markets, bar))
    shadow = [b for b in rep["blocks"] if b["market"] in states and states[b["market"]]["status"] == "shadow"]
    evidence_only = sorted(b["market"] for b in rep["blocks"]
                           if b["qualifies"] and b["market"] not in states)
    max_n = max((b["n"] for b in shadow), default=0)
    if now_set:
        reason = "promoted: " + ", ".join(sorted(now_set))
    elif MP.killed():
        reason = f"kill switch {MP.KILL_SWITCH_ENV} is off"
    else:
        reason = (f"no shadow family clears n>={rep['promotion']['min_n']} AND log-loss<market "
                  f"AND ROI>={rep['promotion']['min_roi']:+.2f} (max settled n={max_n} over "
                  f"{len(shadow)} shadow families)")
    return {
        "ts": ts, "date": ts[:10], "gate": "market_promotion",
        "decision": sorted(now_set), "previous": sorted(prev),
        "transition": now_set != prev,
        "promoted": sorted(now_set - prev), "demoted": sorted(prev - now_set),
        "reason": reason,
        "numbers": {"shadow_families": len(shadow),
                    "shadow_with_rows": sum(1 for b in shadow if b["n"] > 0),
                    "max_shadow_n": max_n, "bar": rep["promotion"],
                    "families": {b["market"]: _entry(b) for b in shadow if b["market"] in now_set | prev},
                    "evidence_only_type_keys": evidence_only},
        "kill_switch": MP.killed(),
    }


# ── audit log ────────────────────────────────────────────────────────────────

def _same(a: dict, b: dict) -> bool:
    strip = lambda d: {k: v for k, v in d.items() if k != "ts"}  # noqa: E731
    return strip(a) == strip(b)


def append_audit(records: list[dict], path: Path = AUDIT_PATH) -> int:
    """Append each record unless the last line of the same gate is identical (ignoring `ts`).
    Returns how many lines were written."""
    path = Path(path)
    last: dict[str, dict] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict) and r.get("gate"):
                last[r["gate"]] = r
    fresh = [r for r in records if not (r["gate"] in last and _same(last[r["gate"]], r))]
    if fresh:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            for r in fresh:
                fh.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
    return len(fresh)


def evaluate(old_state: Any, new_state: Any, rows: list[dict], params: dict, *,
             path: Path = AUDIT_PATH, ts: Optional[str] = None) -> list[dict]:
    """Build both records, append them to the audit log, return them (never raises)."""
    ts = ts or _now()
    try:
        recs = [selection_record(old_state, new_state, params, ts=ts),
                promotion_record(old_state, new_state, rows, params, ts=ts)]
        append_audit(recs, path)
        return recs
    except Exception as e:  # noqa: BLE001 - the audit must never fail the nightly fit
        print(f"[auto-gates] audit FAILED - {type(e).__name__}: {e}", file=sys.stderr)
        return []
