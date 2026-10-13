#!/usr/bin/env python3
"""Gap-manifest enrichment invariant (Phase 4 of the 2026-10-13 fix plan).

Plain English: every board ships with a per-fixture gap manifest — which
inputs the engine could NOT use for each fixture (xg, form, h2h, venueSplit,
newsIntel). A field missing for some fixtures is normal. A field missing for
EVERY fixture is the bug class the 2026-10-13 venueSplit defect lived in: the
engine hardcoded venueSplitUsed=None, so all 239 fixtures reported the venue
split absent while the data was there. Nothing tracked the tally over time, so
a 100%-systematic absence looked like an ordinary bad-coverage day.

This tool closes that hole:
  * tallies the day's gap manifest (count + % of analysed fixtures per field),
  * upserts the tally into .tmp/gap_tally_history.jsonl (date-keyed, last 30
    days kept) so drift is visible across days,
  * EXITS 2 with an ALERT when a field goes from not-systematically-missing
    (previous recorded day) to 100% missing today, or when the board analysed
    zero fixtures — the silent-outage class,
  * fail-open: a missing/unreadable board exits non-zero only on real
    corruption; a not-yet-delivered card exits 0 with a note.

Usage:
    python tools/gap_manifest_watch.py [--root PATH] [--date YYYY-MM-DD]

Exit codes: 0 = OK / nothing to see; 1 = tool error (unreadable board);
2 = new systematic absence or zero analysed fixtures (watchdog ALERT).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

DEFAULT_ROOT = Path(r"C:\Users\HP PC\Documents\ORACLE\ORACLE Agent")
TRACKED = ("venueSplit", "h2h", "newsIntel", "xg", "form")
HISTORY_CAP = 30


def tally_gap_manifest(gap_manifest: list, analysed: int) -> dict:
    """{field: {missing, pct}} over the fixtures the engine actually analysed."""
    counts: dict = {}
    for entry in gap_manifest or []:
        for field in entry.get("missing", []):
            counts[field] = counts.get(field, 0) + 1
    denom = max(int(analysed or 0), 1)
    return {
        field: {"missing": counts.get(field, 0),
                "pct": round(100.0 * counts.get(field, 0) / denom, 2)}
        for field in TRACKED
    }


def load_history(path: Path) -> list:
    """One JSON object per line; a corrupt line is skipped, never fatal."""
    rows: list = []
    if not path.exists():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("date"):
            rows.append(row)
    return rows


def upsert_history(rows: list, row: dict) -> list:
    """Replace any earlier entry for the same date; cap the retained depth."""
    kept = [r for r in rows if r.get("date") != row.get("date")]
    kept.append(row)
    return sorted(kept, key=lambda r: r["date"])[-HISTORY_CAP:]


def new_systematic_absences(prev: Optional[dict], cur: dict) -> list:
    """Fields that were NOT 100%-missing on the previous day but are today."""
    if not prev:
        return []
    prev_tally = prev.get("tally") or {}
    out = []
    for field, cell in cur.items():
        prev_pct = (prev_tally.get(field) or {}).get("pct")
        if cell["pct"] >= 100.0 and prev_pct is not None and prev_pct < 100.0:
            out.append(field)
    return out


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description="Daily gap-manifest enrichment invariant.")
    ap.add_argument("--root", default=str(DEFAULT_ROOT))
    ap.add_argument("--date", default=None, help="board date YYYY-MM-DD (default: UTC today)")
    args = ap.parse_args(argv)

    root = Path(args.root)
    date = args.date or datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")
    board = root / ".tmp" / f"top39_final_{date}.json"
    hist_path = root / ".tmp" / "gap_tally_history.jsonl"

    if not board.exists():
        print(f"[gap-watch] {date}: no board at {board.name} - nothing to check yet")
        return 0
    try:
        doc: dict[str, Any] = json.loads(board.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"[gap-watch] {date}: board unreadable ({exc}) - fail-open, not an alert")
        return 1

    analysed = int(doc.get("fixturesAnalyzed") or 0)
    tally = tally_gap_manifest(doc.get("gapManifest") or [], analysed)
    summary = ", ".join(f"{k} {v['pct']}%" for k, v in tally.items())
    print(f"[gap-watch] {date}: analysed={analysed} {summary}")

    if analysed <= 0:
        print(f"[gap-watch] ALERT {date}: the board analysed ZERO fixtures - silent-outage class")
        return 2

    rows = load_history(hist_path)
    previous = None
    for row in sorted(rows, key=lambda r: r["date"]):
        if row["date"] < date:
            previous = row
    alert = new_systematic_absences(previous, tally)
    if alert:
        prev_s = previous["date"] if previous else "?"
        print(f"[gap-watch] ALERT {date}: NEW 100%-systematic absence vs {prev_s}: {', '.join(alert)}")

    row = {"date": date, "analysed": analysed, "tally": tally}
    try:
        hist_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = hist_path.with_suffix(".jsonl.tmp")
        tmp.write_text(
            "\n".join(json.dumps(r, sort_keys=True) for r in upsert_history(rows, row)) + "\n",
            encoding="utf-8")
        tmp.replace(hist_path)
    except OSError as exc:
        print(f"[gap-watch] WARN history write failed ({exc}) - tally still reported")
    return 2 if alert else 0


if __name__ == "__main__":
    raise SystemExit(main())

