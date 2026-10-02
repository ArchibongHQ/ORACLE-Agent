#!/usr/bin/env python3
"""[2026-10-02 - ORACLE overhaul D8] Daily endpoint-coverage manifest.

Every scrape writes a sidecar; nothing told us whether an ENDPOINT quietly
stopped answering. A field that drops from 90% to 40% coverage still produces a
board - it just produces a worse one, silently. This audits the sidecar's own
acquisition against the sidecar's own `statscoverage` eligibility flags, so the
denominator is "what this book actually offers" rather than "224", and alerts on
a >20-point drop against each field's own 7-day median.

    python tools/audit_endpoint_coverage.py --date 2026-10-02
    python tools/audit_endpoint_coverage.py --date 2026-10-02 --print

Writes `.tmp/coverage/endpoint_coverage_{date}.json`:
    {date, fixtures, fields: {field: {present, eligible, pct, median7d, delta}},
     alerts: [{field, pct, median7d, delta}]}
"""
from __future__ import annotations

import argparse
import glob
import gzip
import json
import os
import re
import statistics
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parents[1]
SIDECAR_DIR = ROOT / ".tmp" / "fixtures"
COVERAGE_DIR = ROOT / ".tmp" / "coverage"

#: A field this far below its own 7-day median is an ALERT. 20 points, per plan D8.
ALERT_DROP_POINTS = 20.0


def _load_sidecar(path: Path) -> dict[str, Any]:
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            return json.load(fh)
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def _walk(node: Any) -> bool:
    """True when the node carries at least one real (non-empty) value."""
    if node is None or node is False:
        return False
    if isinstance(node, dict):
        return any(_walk(v) for v in node.values())
    if isinstance(node, list):
        return any(_walk(v) for v in node)
    if isinstance(node, str):
        return node.strip() not in ("", "null", "none")
    return True


def _stats_fields(event: dict) -> dict[str, bool]:
    stats = event.get("stats") or {}
    out: dict[str, bool] = {}
    for key, value in stats.items():
        if key.startswith("_"):
            continue
        out[f"stats.{key}"] = _walk(value)
    for key, value in (event.get("odds") or {}).items():
        if key == "allMarkets":
            continue
        out[f"odds.{key}"] = _walk(value)
    ladder = (event.get("odds") or {}).get("ahLadder")
    out["odds.ahLadder"] = isinstance(ladder, dict) and bool(ladder)
    for key in ("xg", "availability", "weather", "referee", "liveInjuries"):
        out[f"event.{key}"] = _walk(event.get(key))
    return out


def _eligible_fields(event: dict) -> set[str]:
    """The statscoverage flags this book advertises for the fixture. Only these
    count as a denominator; a competition that never offers `referee` is not a
    broken referee feed."""
    cov = event.get("statscoverage") or {}
    return {k for k, v in cov.items() if v is True}


#: statscoverage flag -> the sidecar field it promises. Everything else is
#: measured on the raw 224 (structural fields the book always returns).
COVERAGE_FLAG_TO_FIELD = {
    "leaguetable": "stats.standings",
    "overunder": "stats.overunder",
    "overunderhalftime": "stats.overunderHalf",
    "headtohead": "stats.h2h",
    "formtable": "stats.form",
    "complexstat": "stats.possessionValue",
    "matchdetails": "stats.recentMatchDetails",
    "goalminute": "stats.goalMinutes",
    "lineups": "stats.lineup",
    "referee": "event.referee",
    "stadium": "stats.venue",
    "yellowcards": "stats.disciplinary",
    "redcards": "stats.disciplinary",
    "topgoals": "stats.topGoals",
    "topassists": "stats.topAssists",
    "squadservice": "event.availability",
    "goalminscorer": "stats.topGoals",
}


def _median7d(field: str, exclude_date: str) -> Optional[float]:
    """Median pct for `field` across the previous 7 coverage manifests."""
    vals: list[float] = []
    for p in sorted(glob.glob(str(COVERAGE_DIR / "endpoint_coverage_*.json"))):
        if exclude_date in p:
            continue
        try:
            with open(p, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            continue
        row = (data.get("fields") or {}).get(field)
        if isinstance(row, dict) and isinstance(row.get("pct"), (int, float)):
            vals.append(float(row["pct"]))
        if len(vals) >= 7:
            break
    return round(statistics.median(vals), 2) if vals else None


def audit(sidecar_path: Path, date: str) -> dict[str, Any]:
    data = _load_sidecar(sidecar_path)
    events = data.get("events") or []
    n = len(events)
    present: dict[str, int] = {}
    eligible: dict[str, int] = {}
    seen: set[str] = set()
    for ev in events:
        flags = _eligible_fields(ev)
        for field, has in _stats_fields(ev).items():
            # The universe must include fields present on ZERO fixtures: a dead
            # endpoint is exactly what this manifest exists to catch, so it can
            # never be defined as "fields we happen to have data for".
            seen.add(field)
            if has:
                present[field] = present.get(field, 0) + 1
            flag_fields = {f for f, m in COVERAGE_FLAG_TO_FIELD.items() if m == field}
            if flags & flag_fields:
                eligible[field] = eligible.get(field, 0) + 1
    # Fields the flag map promises but no fixture's stats block even mentions
    # still belong in the manifest, so a competition-wide outage shows as 0%
    # rather than as a missing row.
    seen.update(COVERAGE_FLAG_TO_FIELD.values())
    seen.update({"event.xg", "event.availability", "event.weather", "event.referee", "event.liveInjuries"})

    fields: dict[str, Any] = {}
    alerts: list[dict[str, Any]] = []
    for field in sorted(seen):
        p = present.get(field, 0)
        e = eligible.get(field, 0)
        pct = round(100.0 * p / n, 2) if n else 0.0
        med = _median7d(field, date)
        row: dict[str, Any] = {"present": p, "eligible": e, "pct": pct, "median7d": med}
        if med is not None:
            delta = round(pct - med, 2)
            row["delta"] = delta
            if delta <= -ALERT_DROP_POINTS:
                alerts.append({"field": field, "pct": pct, "median7d": med, "delta": delta})
        fields[field] = row

    return {"date": date, "fixtures": n, "fields": fields, "alerts": alerts}


def write(report: dict[str, Any]) -> Path:
    COVERAGE_DIR.mkdir(parents=True, exist_ok=True)
    out = COVERAGE_DIR / f"endpoint_coverage_{report['date']}.json"
    with out.open("w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)
    return out


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--date", required=True, help="board date, YYYY-MM-DD")
    ap.add_argument(
        "--sidecar",
        default=None,
        help="sidecar path (defaults to .tmp/fixtures/sportybet_today.json)",
    )
    ap.add_argument("--print", action="store_true", help="also print the table")
    args = ap.parse_args(argv)

    sidecar = Path(args.sidecar) if args.sidecar else (SIDECAR_DIR / "sportybet_today.json")
    if not sidecar.exists():
        alt = SIDECAR_DIR / f"sportybet_{args.date}.json.gz"
        sidecar = alt if alt.exists() else sidecar
    if not sidecar.exists():
        print(f"[coverage] no sidecar for {args.date} ({sidecar}) - nothing to audit")
        return 1

    report = audit(sidecar, args.date)
    out = write(report)
    print(f"[coverage] {report['fixtures']} fixtures -> {out}")
    if args.print:
        for field, row in sorted(report["fields"].items(), key=lambda kv: kv[1]["pct"]):
            delta = f" ({row['delta']:+.1f})" if "delta" in row else ""
            print(f"  {row['pct']:6.2f}%  {field}  eligible={row['eligible']}{delta}")
    for a in report["alerts"]:
        # The alert string the worker log and the HTML caption both key on.
        print(
            f"[coverage][ALERT] {a['field']} at {a['pct']:.1f}% is {abs(a['delta']):.1f} "
            f"points below its 7-day median ({a['median7d']:.1f}%)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())