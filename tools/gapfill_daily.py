"""Deterministic daily stats gap-fill orchestrator (v2 Phase 5).

ONE script covering xG, injuries, squad availability, referee, weather and
corners by invoking the existing deterministic fetchers — no new scraping
logic, no browser swarms, no Cline dependency. Reuses, never reinvents:

  xG          tools/fetch_xg.py (+ tools/fetch_xg_fallback.py for the residual,
              then tools/build_xg_table.py to merge the new tier)
  injuries    tools/fetch_live_injuries.py (API-Football, needs a key) then
              tools/fetch_injuries_aimode.py (Google AI Mode via Playwright,
              keyless fallback - CLAUDE.md section 6, "data is never a blocker")
  squad       tools/fetch_squad_availability.py
  referee     tools/fetch_referee_assignments.py (EPL-only article scrape) then
              tools/fetch_referee_aimode.py (Google AI Mode, any league)
  weather     tools/fetch_weather.py
  corners     sidecar-covered (no fetch_corners.py exists; the main scrape
              already captures corners — recorded here, not fetched)

Contract:
  --date YYYY-MM-DD --out .tmp/stats [--dry-run]
  writes <out>/<date>_gapfill_summary.json (sorted keys, no timestamps inside
  the file) and prints one human line per step plus a total.
  Exit 0 with a named-missing report; exit non-zero only on a hard crash
  (arg parse, unwritable out dir). A missing/failed fetcher is a named gap,
  never a crash.

  Per-step status is honest: "ok" | "skipped:<reason>" | "failed:<error>",
  plus rows_total / rows_added / output_updated measured from the step's own
  output artifact — so "rc=0 but wrote nothing" (injuries, referee, weather)
  is "skipped:no rows written", never "ok". `missing` lists every gap
  (failed + skipped; statsGapFill.ts reads it), `failed` / `skipped` split them.

  xg-fallback builds its own --teams-file from today's sidecar teams that still
  lack xG, capped at ORACLE_GAPFILL_XG_MAX_TEAMS (default 40) Google AI-Mode
  page loads per run.

  injuries-aimode / referee-aimode share ONE per-fixture Google AI-Mode query
  (cached in .tmp/aimode/raw_<date>.json), capped at ORACLE_GAPFILL_AIMODE_MAX_QUERIES
  (default 40) live queries per RUN - the cap is spent entirely by injuries-aimode;
  referee-aimode always runs --offline on that cache (cached answers are not counted
  against a fetcher's cap, so a live second step would double it). Both are skipped with
  "skipped:sidecar date X != card date Y" when the sidecar on disk is another day's file
  (the 07:00 run precedes the day's scrape). Off switch ORACLE_FETCH_AIMODE_GAPS=off.
  See workflows/gapfill_injuries_referee.md.

  sidecar-remerge (tools/remerge_sidecar_gaps.py) runs after both aimode steps and
  fills `liveInjuries` / `referee` in the existing sidecar from the store files
  (fill-only, idempotent, atomic); rows = sidecar events carrying either block.
  Failure/skip never fails the job. Picks do not consume these blocks yet.

  --dry-run checks script presence only (no subprocess, no network) so the
  wiring is provable offline: run twice, diff — identical bytes.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

#: Steps that read TODAY's sidecar, so they skip when the daily chain runs the gap-fill before the scrape.
SIDECAR_STEPS = ("injuries-aimode", "referee-aimode", "sidecar-remerge")

# (label, script, args) — args are the fetchers' own stable CLIs.
STEPS: list[tuple[str, str, list[str]]] = [
    ("xg", "fetch_xg.py", []),
    ("xg-fallback", "fetch_xg_fallback.py", []),  # args built by _prep_xg_fallback
    ("xg-table-rebuild", "build_xg_table.py", []),
    ("injuries", "fetch_live_injuries.py", []),
    ("injuries-aimode", "fetch_injuries_aimode.py", []),  # args built by _prep_aimode
    ("squad-availability", "fetch_squad_availability.py", []),
    ("referee-assignments", "fetch_referee_assignments.py", []),
    ("referee-aimode", "fetch_referee_aimode.py", []),  # args built by _prep_aimode
    # Re-applies the injuries/referee store files to TODAY's sidecar (the scrape
    # only merges them at scrape time). Runs AFTER both aimode steps.
    ("sidecar-remerge", "remerge_sidecar_gaps.py", []),  # args built by _prep_remerge
    ("weather", "fetch_weather.py", []),
]

FETCH_TIMEOUT_S = 300
XG_FALLBACK_TIMEOUT_S = 900  # one Google AI-Mode page per team, capped below
DEFAULT_XG_FALLBACK_MAX_TEAMS = 60  # [2026-11-23] 40 -> 60, still <=4 browser pages
AIMODE_TIMEOUT_S = 1500  # ~40 Google AI-Mode page loads + polite sleeps; cache survives a kill
AIMODE_DEADLINE_S = AIMODE_TIMEOUT_S - 120  # injuries stops starting queries by itself before the kill
REFEREE_AIMODE_TIMEOUT_S = 120  # --offline: parses the cache only, no browser
DEFAULT_AIMODE_MAX_QUERIES = 40
KAGGLE_PLAYER_SCORES = Path(".tmp") / "kaggle" / "player-scores"
KAGGLE_REQUIRED = ("games.csv", "game_lineups.csv", "player_valuations.csv", "clubs.csv")

# prep(steps_so_far) -> (extra_args, skip_reason | None)
Prep = Callable[[dict], "tuple[list[str], Optional[str]]"]


# ── Output measurement (rows written per step) ───────────────────────────────

def _count_lines(path: Path) -> int:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            return max(0, sum(1 for _ in fh) - 1)  # minus header
    except OSError:
        return 0


def _count_json(path: Path, key: Optional[str] = None) -> int:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    if key is not None:
        data = data.get(key) if isinstance(data, dict) else None
    return len(data) if isinstance(data, (dict, list)) else 0


def _count_sidecar_gap_blocks(path: Path) -> int:
    """Sidecar events that carry a named referee or a non-empty liveInjuries block."""
    try:
        events = json.loads(path.read_text(encoding="utf-8")).get("events")
    except (OSError, ValueError, AttributeError):
        return 0
    n = 0
    for ev in events if isinstance(events, list) else []:
        if not isinstance(ev, dict):
            continue
        ref, inj = ev.get("referee"), ev.get("liveInjuries")
        has_inj = isinstance(inj, dict) and any(
            isinstance(inj.get(s), dict) and (inj[s].get("count") or inj[s].get("players"))
            for s in ("home", "away")
        )
        if (isinstance(ref, dict) and ref.get("name")) or has_inj:
            n += 1
    return n


def _output_files(label: str) -> list[Path]:
    t = ROOT / ".tmp"
    if label == "xg":
        return sorted((t / "xg").glob("*.csv"))
    if label == "xg-fallback":
        return [t / "xg" / "ai_mode_xg.json"]
    if label == "xg-table-rebuild":
        return [t / "xg" / "team_xg_table.json"]
    if label in ("injuries", "injuries-aimode"):
        return [t / "oracle-store" / "injuries.json"]
    if label == "squad-availability":
        return [t / "squad-availability" / "availability_features.csv"]
    if label in ("referee-assignments", "referee-aimode"):
        return [t / "oracle-store" / "referee_assignments.json"]
    if label == "weather":
        return [t / "weather" / "weather_features.csv"]
    if label == "sidecar-remerge":
        return [t / "fixtures" / "sportybet_today.json"]
    return []


def measure_output(label: str) -> tuple[int, int]:
    """(rows currently in the step's output artifact, newest mtime_ns)."""
    rows, newest = 0, 0
    for p in _output_files(label):
        if not p.exists():
            continue
        newest = max(newest, p.stat().st_mtime_ns)
        if label == "sidecar-remerge":
            rows += _count_sidecar_gap_blocks(p)
        elif p.suffix == ".csv":
            rows += _count_lines(p)
        elif label in ("injuries", "injuries-aimode"):
            rows += _count_json(p, "injuries")
        elif label in ("referee-assignments", "referee-aimode"):
            rows += _count_json(p, "assignments")
        else:
            rows += _count_json(p)
    return rows, newest


# ── Per-step preparation (dynamic args / graceful skips) ─────────────────────

def _prep_xg_fallback(_steps: dict) -> tuple[list[str], Optional[str]]:
    """Build --teams-file from today's sidecar teams that still lack xG in the
    merged table, capped (ORACLE_GAPFILL_XG_MAX_TEAMS, default 40) because each
    team is a real Google AI-Mode page load."""
    if os.environ.get("ORACLE_FETCH_XG_FALLBACK", "on").strip().lower() == "off":
        return [], "skipped:ORACLE_FETCH_XG_FALLBACK=off"
    sidecar = ROOT / ".tmp" / "fixtures" / "sportybet_today.json"
    try:
        payload = json.loads(sidecar.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], f"skipped:no readable sidecar at {sidecar.name}"
    events = payload.get("events") if isinstance(payload, dict) else None
    if not isinstance(events, list) or not events:
        return [], "skipped:sidecar has no events"
    names: set[str] = set()
    for ev in events:
        if not isinstance(ev, dict):
            continue
        for side in ("home", "away"):
            v = ev.get(side)
            if isinstance(v, str) and v.strip():
                names.add(v.strip())
    teams = sorted(names)
    try:
        from acquire_daily import _SRL_VIRTUAL_RE as srl
    except Exception:  # noqa: BLE001 — heavy import; degrade to no virtual filter
        srl = None
    table_path = ROOT / ".tmp" / "xg" / "team_xg_table.json"
    try:
        covered = json.loads(table_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        covered = {}
    if not isinstance(covered, dict):
        covered = {}
    # [2026-11-23 findings E/F] Owner-approved slot order instead of A->Z:
    # today's slate missing -> today's slate stale (>14 d / undated AI-Mode or
    # FotMob row) -> the rest. The sidecar is today's slate only when its date
    # is the card date; otherwise every team falls into the A->Z rest bucket.
    try:
        from acquire_daily import _YOUTH_RESERVE_WOMEN_RE as junior
    except Exception:  # noqa: BLE001 — heavy import; degrade to no senior-first
        junior = None
    try:
        from xg_funnel import order_xg_fallback_slots
    except ImportError as exc:
        return [], f"skipped:xg_funnel import failed ({exc})"
    want = _CARD_DATE or datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")
    is_today = payload.get("date") in (None, want) if isinstance(payload, dict) else False
    today_events = [e for e in events if isinstance(e, dict)] if is_today else []
    if not is_today:
        # [review P2, 23 Nov] At 06:00 the sidecar is still yesterday's card, so take today's
        # slate from the browserless SportyBet listing (as run_live_xg_refresh does);
        # yesterday's teams stay in the rest bucket.
        try:
            from acquire_daily import _listing_events
            today_events = _listing_events(want)
        except Exception:  # noqa: BLE001 — no listing: the rest bucket still runs
            today_events = []
    residual, _counts = order_xg_fallback_slots(
        covered,
        want,
        today_events,
        [],
        [] if is_today else teams,
        skip=srl.search if srl is not None else None,
        junior=junior.search if junior is not None else None,
    )
    if not residual:
        return [], "skipped:no residual teams (all sidecar teams already have xG)"
    try:
        cap = int(os.environ.get("ORACLE_GAPFILL_XG_MAX_TEAMS", DEFAULT_XG_FALLBACK_MAX_TEAMS))
    except ValueError:
        cap = DEFAULT_XG_FALLBACK_MAX_TEAMS
    if cap <= 0:
        return [], "skipped:ORACLE_GAPFILL_XG_MAX_TEAMS<=0"
    residual = residual[:cap]
    teams_file = ROOT / ".tmp" / "xg" / "teams_gapfill_today.txt"
    try:
        teams_file.parent.mkdir(parents=True, exist_ok=True)
        teams_file.write_text("\n".join(residual), encoding="utf-8")
    except OSError as exc:
        return [], f"failed:cannot write teams file ({exc})"
    # No --residual-from: it would drop the stale-but-present teams ordered above.
    return ["--teams-file", str(teams_file)], None


_CARD_DATE: Optional[str] = None  # set by main() from --date; None -> today (UTC)


def _prep_aimode(_steps: dict, offline: bool = False) -> tuple[list[str], Optional[str]]:
    """Google AI-Mode injuries/referee fallback: needs today's sidecar (the
    fixture list) and a live-query cap, because every query is a real Google
    page load. `offline=True` (the referee step) adds --offline: it reads the
    answers the injuries step cached and never opens a browser or spends budget.
    Off switch: ORACLE_FETCH_AIMODE_GAPS=off."""
    if os.environ.get("ORACLE_FETCH_AIMODE_GAPS", "on").strip().lower() == "off":
        return [], "skipped:ORACLE_FETCH_AIMODE_GAPS=off"
    sidecar = ROOT / ".tmp" / "fixtures" / "sportybet_today.json"
    try:
        payload = json.loads(sidecar.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], f"skipped:no readable sidecar at {sidecar.name}"
    events = payload.get("events") if isinstance(payload, dict) else None
    if not isinstance(events, list) or not events:
        return [], "skipped:sidecar has no events"
    sc_date = payload.get("date") if isinstance(payload, dict) else None
    if isinstance(sc_date, str) and sc_date:
        want = _CARD_DATE or datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")
        if sc_date != want:
            return [], f"skipped:sidecar date {sc_date} != card date {want} (sidecar not yet scraped for this day)"
    try:
        cap = int(os.environ.get("ORACLE_GAPFILL_AIMODE_MAX_QUERIES", DEFAULT_AIMODE_MAX_QUERIES))
    except ValueError:
        cap = DEFAULT_AIMODE_MAX_QUERIES
    if cap <= 0:
        return [], "skipped:ORACLE_GAPFILL_AIMODE_MAX_QUERIES<=0"
    args = ["--max-queries", str(cap), "--sidecar", str(sidecar)]
    if _CARD_DATE:
        args += ["--date", _CARD_DATE]
    args += ["--offline"] if offline else ["--deadline-s", str(AIMODE_DEADLINE_S)]
    return args, None


def _prep_remerge(_steps: dict) -> tuple[list[str], Optional[str]]:
    sidecar = ROOT / ".tmp" / "fixtures" / "sportybet_today.json"
    if not sidecar.exists():
        return [], f"skipped:no sidecar at {sidecar.name}"
    return ["--sidecar", str(sidecar)], None


def _prep_xg_rebuild(steps: dict) -> tuple[list[str], Optional[str]]:
    fb = steps.get("xg-fallback", {})
    if not (fb.get("status") == "ok" and fb.get("rows_added", 0) > 0):
        return [], "skipped:xg-fallback added no new rows, nothing to merge"
    return [], None


def _prep_squad(_steps: dict) -> tuple[list[str], Optional[str]]:
    """The squad-availability tool is a Kaggle Transfermarkt BACKFILL; without
    the downloaded dataset it exits 1. No equivalent live source exists in
    tools/ (scrape_transfermarkt_live.py gives squad market VALUE only, not
    match-day lineups), so degrade to a named skip instead of a daily failure."""
    kdir = ROOT / KAGGLE_PLAYER_SCORES
    missing = [f for f in KAGGLE_REQUIRED if not (kdir / f).exists()]
    if missing:
        return [], (
            f"skipped:Kaggle player-scores not downloaded (missing {', '.join(missing)} in "
            f"{KAGGLE_PLAYER_SCORES.as_posix()}); fetch with `kaggle datasets download -d "
            "davidcariboo/player-scores` (see workflows/kaggle_datasets.md)"
        )
    # the source is a weekly Kaggle dump with its own weekly job; rebuilding it daily only times out a busy box (2026-11-29)
    out = ROOT / ".tmp" / "squad-availability" / "availability_features.csv"
    if out.exists() and datetime.now().timestamp() - out.stat().st_mtime < 8 * 86400:
        return [], "skipped:availability_features.csv is fresh (<8 days; weekly source refreshed by its own job)"
    return [], None


PREPS: dict[str, Prep] = {
    "xg-fallback": _prep_xg_fallback,
    "xg-table-rebuild": _prep_xg_rebuild,
    "injuries-aimode": _prep_aimode,
    "referee-aimode": lambda steps: _prep_aimode(steps, offline=True),
    "sidecar-remerge": _prep_remerge,
    "squad-availability": _prep_squad,
}
TIMEOUTS: dict[str, int] = {
    "xg-fallback": XG_FALLBACK_TIMEOUT_S,
    "injuries-aimode": AIMODE_TIMEOUT_S,
    "referee-aimode": REFEREE_AIMODE_TIMEOUT_S,
}


def run_step(
    label: str,
    script: str,
    args: list[str],
    dry_run: bool,
    steps_so_far: Optional[dict] = None,
) -> dict:
    path = ROOT / "tools" / script
    if not path.exists():
        return {"status": f"failed:tools/{script} not present"}
    if dry_run:
        return {"status": "skipped:dry-run", "detail": f"tools/{script} present, not executed"}
    prep = PREPS.get(label)
    if prep is not None:
        extra, reason = prep(steps_so_far or {})
        if reason is not None:
            return {"status": reason}
        args = [*args, *extra]
    timeout = TIMEOUTS.get(label, FETCH_TIMEOUT_S)
    rows_before, mtime_before = measure_output(label)
    try:
        # [2026-10-13 encoding fix] Pin the pipe codec: the default locale codec
        # on this host cannot round-trip non-ASCII child output (observed live:
        # a Cyrillic API error message crashed the injuries step's own stderr
        # write AND would garble capture here). UTF-8 + replace keeps every
        # step's real error text readable and can never crash the runner.
        proc = subprocess.run(
            [sys.executable, str(path), *args],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return {"status": f"failed:timeout after {timeout}s"}
    except OSError as exc:
        return {"status": f"failed:{exc}"}
    rows_after, mtime_after = measure_output(label)
    measured = {
        "rows_total": rows_after,
        "rows_added": max(0, rows_after - rows_before),
        "output_updated": mtime_after > mtime_before,
    }
    if proc.returncode != 0:
        tail = " ".join((proc.stderr or proc.stdout or "").split())[-300:]
        return {"status": f"failed:rc={proc.returncode} {tail}".rstrip(), **measured}
    if rows_after == 0:
        return {"status": "skipped:no rows written (rc=0, output empty)", **measured}
    return {"status": "ok", **measured}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Deterministic daily stats gap-fill.")
    ap.add_argument("--date", required=True, help="Card date YYYY-MM-DD")
    ap.add_argument("--out", required=True, help="Stats dir (per-fixture JSONs live here)")
    ap.add_argument("--dry-run", action="store_true", help="Presence checks only, no subprocess")
    ap.add_argument(
        "--pass", dest="which_pass", choices=("all", "sidecar"), default="all",
        help="'sidecar' = the second pass, run AFTER the scrape wrote today's sidecar: only the steps that "
             "need it (injuries-aimode, referee-aimode, sidecar-remerge). Merges into the existing summary.",
    )
    args = ap.parse_args(argv)

    try:
        out_dir = Path(args.out)
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"[gapfill] FATAL: cannot create out dir {args.out}: {exc}", file=sys.stderr)
        return 2

    global _CARD_DATE
    _CARD_DATE = args.date
    steps: dict[str, dict] = {}
    dest = out_dir / f"{args.date}_gapfill_summary.json"
    if args.which_pass == "sidecar":
        # Second pass: keep every first-pass result, re-run only the sidecar-dependent steps.
        try:
            steps = dict(json.loads(dest.read_text(encoding="utf-8")).get("steps") or {})
        except (OSError, ValueError):
            steps = {}
    for label, script, sargs in STEPS:
        if args.which_pass == "sidecar" and label not in SIDECAR_STEPS:
            continue
        steps[label] = run_step(label, script, sargs, args.dry_run, steps)
    # referee-assignments needs an article URL (automated discovery is not implemented, by design);
    # referee-aimode covers every league, so an empty assignments list is covered, not a gap.
    ra = steps.get("referee-assignments") or {}
    if str(ra.get("status", "")).startswith("skipped:no rows written") and str(
        (steps.get("referee-aimode") or {}).get("status", "")
    ) == "ok":
        steps["referee-assignments"] = dict(ra, status="ok", detail="no article URL configured; covered by referee-aimode")
    # Corners are sidecar-covered by the main scrape (no fetcher exists by
    # design — see statsGapFill.ts runCornerFetch); record, don't fetch.
    steps["corners"] = {"status": "ok", "detail": "sidecar-covered: captured by main scrape, no fetcher by design"}

    failed = sorted(k for k, v in steps.items() if v["status"].startswith("failed:"))
    skipped = sorted(k for k, v in steps.items() if v["status"].startswith("skipped:"))
    # Every gap (failed + skipped) stays in `missing` (statsGapFill.ts reads it);
    # a dry run only proves wiring, so it reports no gaps.
    missing = [] if args.dry_run else sorted(set(failed) | set(skipped))
    summary = {
        "date": args.date,
        "dry_run": bool(args.dry_run),
        "partial": bool(missing),
        "missing": missing,
        "failed": [] if args.dry_run else failed,
        "skipped": [] if args.dry_run else skipped,
        "steps": steps,
    }
    try:
        dest.write_text(json.dumps(summary, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    except OSError as exc:
        print(f"[gapfill] FATAL: cannot write {dest}: {exc}", file=sys.stderr)
        return 2

    tag = "DRY-RUN " if args.dry_run else ""
    for label, st in steps.items():
        rows = f" rows={st['rows_total']} (+{st['rows_added']})" if "rows_total" in st else ""
        print(f"[gapfill] step {label}: {st['status']}{rows}")
    if missing:
        print(f"[gapfill] {tag}{args.date}: PARTIAL — failed: {', '.join(failed) or 'none'}; "
              f"skipped: {', '.join(skipped) or 'none'} (see {dest})")
    else:
        print(f"[gapfill] {tag}{args.date}: complete — {len(steps)} categories covered (see {dest})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
