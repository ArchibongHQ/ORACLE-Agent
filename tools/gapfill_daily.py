"""Deterministic daily stats gap-fill orchestrator (v2 Phase 5).

ONE script covering xG, injuries, squad availability, referee, weather and
corners by invoking the existing deterministic fetchers — no new scraping
logic, no browser swarms, no Cline dependency. Reuses, never reinvents:

  xG          tools/fetch_xg.py (+ tools/fetch_xg_fallback.py for the residual)
  injuries    tools/fetch_live_injuries.py
  squad       tools/fetch_squad_availability.py
  referee     tools/fetch_referee_assignments.py
  weather     tools/fetch_weather.py
  corners     sidecar-covered (no fetch_corners.py exists; the main scrape
              already captures corners — recorded here, not fetched)

Contract:
  --date YYYY-MM-DD --out .tmp/stats [--dry-run]
  writes <out>/<date>_gapfill_summary.json (sorted keys, no timestamps inside
  the file — same inputs => byte-identical output) and prints a human line.
  Exit 0 with a named-missing report; exit non-zero only on a hard crash
  (arg parse, unwritable out dir). A missing/failed fetcher is a named gap,
  never a crash.

  --dry-run checks script presence only (no subprocess, no network) so the
  wiring is provable offline: run twice, diff — identical bytes.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# (label, script, args) — args are the fetchers' own stable CLIs.
STEPS: list[tuple[str, str, list[str]]] = [
    ("xg", "fetch_xg.py", []),
    ("xg-fallback", "fetch_xg_fallback.py", []),
    ("injuries", "fetch_live_injuries.py", []),
    ("squad-availability", "fetch_squad_availability.py", []),
    ("referee-assignments", "fetch_referee_assignments.py", []),
    ("weather", "fetch_weather.py", []),
]

FETCH_TIMEOUT_S = 300


def run_step(script: str, args: list[str], dry_run: bool) -> dict:
    path = ROOT / "tools" / script
    if not path.exists():
        return {"status": "missing", "detail": f"tools/{script} not present"}
    if dry_run:
        return {"status": "dry-run-ok", "detail": f"tools/{script} present, not executed"}
    try:
        proc = subprocess.run(
            [sys.executable, str(path), *args],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=FETCH_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "detail": f"exceeded {FETCH_TIMEOUT_S}s"}
    except OSError as exc:
        return {"status": "error", "detail": str(exc)}
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-500:]
        return {"status": "failed", "detail": f"rc={proc.returncode} {tail}"}
    return {"status": "ok", "detail": "rc=0"}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Deterministic daily stats gap-fill.")
    ap.add_argument("--date", required=True, help="Card date YYYY-MM-DD")
    ap.add_argument("--out", required=True, help="Stats dir (per-fixture JSONs live here)")
    ap.add_argument("--dry-run", action="store_true", help="Presence checks only, no subprocess")
    args = ap.parse_args(argv)

    try:
        out_dir = Path(args.out)
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"[gapfill] FATAL: cannot create out dir {args.out}: {exc}", file=sys.stderr)
        return 2

    steps: dict[str, dict] = {}
    for label, script, sargs in STEPS:
        steps[label] = run_step(script, sargs, args.dry_run)
    # Corners are sidecar-covered by the main scrape (no fetcher exists by
    # design — see statsGapFill.ts runCornerFetch); record, don't fetch.
    steps["corners"] = {"status": "sidecar", "detail": "captured by main scrape, no fetcher by design"}

    missing = sorted(k for k, v in steps.items() if v["status"] not in ("ok", "dry-run-ok", "sidecar"))
    summary = {
        "date": args.date,
        "dry_run": bool(args.dry_run),
        "partial": bool(missing),
        "missing": missing,
        "steps": steps,
    }
    dest = out_dir / f"{args.date}_gapfill_summary.json"
    try:
        dest.write_text(json.dumps(summary, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    except OSError as exc:
        print(f"[gapfill] FATAL: cannot write {dest}: {exc}", file=sys.stderr)
        return 2

    tag = "DRY-RUN " if args.dry_run else ""
    if missing:
        print(f"[gapfill] {tag}{args.date}: PARTIAL — gaps: {', '.join(missing)} (see {dest})")
    else:
        print(f"[gapfill] {tag}{args.date}: complete — {len(steps)} categories covered (see {dest})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
