"""Field-coverage inventory for one sidecar file.

Walks a single sidecar path (argv) and writes
docs/evidence/field_coverage_<date>.json: per event, which of the TRACKED
engine-consumed fields are present vs missing, plus summary counts. This is an
inventory, not a gate — no thresholds, no verdicts.

Tracked (10) and where each lives on the sidecar event:
  standings        stats.standings
  overunder        stats.overunder
  form             stats.form
  recentDetails    stats.recentMatchDetails
  h2h              stats.h2h
  congestion       stats.congestion
  availability     event.availability (top level)
  xg               event.xg (top level)
  corners          stats.recentCorners
  possessionValue  stats.possessionValue

Ignored (documented, never counted): lineup, liveInjuries, injuries, referee,
weather, squad, discipline, scoringConceding, market_count. These are
display-only, booking-side, or non-engine inputs — out of scope for this
inventory by design, not by omission.

"Present" means the value exists and carries at least one non-null entry: a
dict counts when any of its values is non-null/non-empty (so
{"home": None, "away": {...}} is present while {"home": None, "away": None}
and {} are missing); a list counts when non-empty; any other non-None scalar
counts.

CLI: python tools/field_coverage.py [--sidecar PATH] [--out-dir DIR]
Writes docs/evidence/field_coverage_<sidecar-date>.json (atomic write).
Exit 0 on success; 2 when the sidecar is unreadable (nothing is written).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SIDECAR = ROOT / ".tmp" / "fixtures" / "sportybet_today.json"
DEFAULT_OUT_DIR = ROOT / "docs" / "evidence"

TRACKED: list[str] = [
    "standings", "overunder", "form", "recentDetails", "h2h",
    "congestion", "availability", "xg", "corners", "possessionValue",
]

IGNORED: list[str] = [
    "lineup", "liveInjuries", "injuries", "referee", "weather",
    "squad", "discipline", "scoringConceding", "market_count",
]


def _stats_getter(key: str) -> Callable[[dict], Any]:
    def get(ev: dict) -> Any:
        stats = ev.get("stats")
        return stats.get(key) if isinstance(stats, dict) else None

    return get


_FIELD_GETTERS: dict[str, Callable[[dict], Any]] = {
    "standings": _stats_getter("standings"),
    "overunder": _stats_getter("overunder"),
    "form": _stats_getter("form"),
    "recentDetails": _stats_getter("recentMatchDetails"),
    "h2h": _stats_getter("h2h"),
    "congestion": _stats_getter("congestion"),
    "availability": lambda ev: ev.get("availability"),
    "xg": lambda ev: ev.get("xg"),
    "corners": _stats_getter("recentCorners"),
    "possessionValue": _stats_getter("possessionValue"),
}

assert set(_FIELD_GETTERS) == set(TRACKED)  # every tracked field has an accessor


def field_present(value: Any) -> bool:
    """True when a tracked field's value carries at least one real entry."""
    if value is None:
        return False
    if isinstance(value, dict):
        if not value:
            return False
        return any(v is not None and v != {} and v != [] for v in value.values())
    if isinstance(value, (list, tuple)):
        return len(value) > 0
    return True


def event_coverage(event: dict) -> dict[str, bool]:
    """{tracked field: present?} for one sidecar event. Never raises."""
    out: dict[str, bool] = {}
    for field in TRACKED:
        try:
            out[field] = field_present(_FIELD_GETTERS[field](event))
        except Exception:  # noqa: BLE001 - a malformed event counts as missing, never fatal
            out[field] = False
    return out


def build_report(sidecar_path: Path) -> dict:
    """Read one sidecar and return the coverage report dict. Raises on unreadable input."""
    payload = json.loads(sidecar_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("sidecar payload is not an object")
    events = payload.get("events")
    if not isinstance(events, list):
        raise ValueError("sidecar has no events list")
    date = payload.get("date")
    if not isinstance(date, str) or not date:
        date = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")

    rows: list[dict] = []
    present_counts: dict[str, int] = {f: 0 for f in TRACKED}
    for ev in events:
        if not isinstance(ev, dict):
            continue
        present = event_coverage(ev)
        missing = [f for f in TRACKED if not present[f]]
        for f, ok in present.items():
            if ok:
                present_counts[f] += 1
        rows.append({
            "eventId": ev.get("eventId"),
            "home": ev.get("home"),
            "away": ev.get("away"),
            "league": ev.get("league"),
            "present": present,
            "missing": missing,
        })
    return {
        "date": date,
        "sidecar": str(sidecar_path),
        "generatedAt": datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "tracked": list(TRACKED),
        "ignored": list(IGNORED),
        "events": rows,
        "summary": {
            "n_events": len(rows),
            "present_counts": present_counts,
            "missing_counts": {f: len(rows) - present_counts[f] for f in TRACKED},
        },
    }


def write_report(report: dict, out_dir: Path) -> Path:
    """Atomic write of the report; returns the output path."""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"field_coverage_{report['date']}.json"
    tmp = path.with_name(f"{path.name}.tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    json.loads(tmp.read_text(encoding="utf-8"))  # must stay valid JSON
    tmp.replace(path)
    return path


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Inventory of tracked-field coverage for one sidecar.")
    ap.add_argument("--sidecar", default=str(DEFAULT_SIDECAR), help="Sidecar JSON path")
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR), help="Report output directory")
    args = ap.parse_args(argv)
    try:
        report = build_report(Path(args.sidecar))
    except (OSError, ValueError) as exc:
        print(f"[field-coverage] unreadable sidecar ({type(exc).__name__}: {exc})", file=sys.stderr)
        return 2
    path = write_report(report, Path(args.out_dir))
    n = report["summary"]["n_events"]
    print(f"[field-coverage] {report['date']}: {n} events -> {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
