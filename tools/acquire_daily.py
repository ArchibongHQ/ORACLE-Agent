"""acquire_daily.py — Phase A daily acquisition entry point.

Runs the existing fixture + SportyBet sidecar scrape (imported from
scrape_fixtures.py, not forked), then converts the enriched event list into the
Parquet lake (tools/daily_store.py) so the worker/analysis path can read today's
slate without re-scraping live. The legacy JSON sidecar
(.tmp/fixtures/sportybet_today.json) is still written by run_acquisition() —
this script is purely additive on top of it; deleting the lake degrades the
read path back to today's exact existing behavior (fail-open, see
packages/runtime/src/dailyStore.ts).

Usage:
    python tools/acquire_daily.py                 # acquire today (UTC)
    python tools/acquire_daily.py --date 2026-06-21
    python tools/acquire_daily.py --no-playwright # ESPN+Sky+BBC via browser off;
    # the SportyBet sidecar still comes from the browserless listing net
    python tools/acquire_daily.py --purge         # also run the 24h lake retention sweep after
    python tools/acquire_daily.py --live-xg-refresh  # standalone FotMob xG refresh only (PR-7 off-peak cron)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

import daily_store as ds
import scrape_fixtures as sf
from lib.artifact_health import check_all, format_health_line

try:  # `python tools/acquire_daily.py` (sys.path[0] = tools/)
    from oracle_engine import recommendations as RC
except ImportError:  # `python -m tools.acquire_daily` / pytest from the repo root
    from tools.oracle_engine import recommendations as RC


def _maybe_fetch_injuries(quiet: bool = False) -> None:
    """PR-8: refresh per-team season injury features (fetch_injuries.py) when
    ORACLE_FETCH_INJURIES=on. This is distinct from fetch_squad_availability.py —
    that derives a match-day squad-value availability ratio from Transfermarkt,
    whereas this aggregates historical injury burden (days/count) from the Kaggle
    injuries dataset; both are real, non-overlapping signals. Best-effort: a
    missing dataset or non-zero exit must never break daily acquisition."""
    if os.environ.get("ORACLE_FETCH_INJURIES", "").strip().lower() != "on":
        return
    script = Path(__file__).resolve().parent / "fetch_injuries.py"
    try:
        proc = subprocess.run(
            [sys.executable, str(script)],
            capture_output=True, text=True, timeout=180, check=False,
        )
        if not quiet:
            status = "ok" if proc.returncode == 0 else f"exit={proc.returncode}"
            print(f"[acquire_daily] fetch_injuries {status}", flush=True)
    except Exception as exc:  # noqa: BLE001 — best-effort, never fatal
        if not quiet:
            print(f"[acquire_daily] fetch_injuries skipped: {exc}", flush=True)


# The hook runs INSIDE the 09:30 acquire, in front of the 09:35 analysis, so it is
# hard-bounded: ONE shared query budget (injuries asks; referee reads the same cache
# OFFLINE) of at most AIMODE_HOOK_MAX_QUERIES, and a wall-clock budget across all three
# scripts. The injuries fetcher gets --deadline-s so it stops by itself (browser closed
# cleanly); the subprocess timeout is only the backstop.
AIMODE_HOOK_MAX_QUERIES = 15
AIMODE_HOOK_BUDGET_S = 300.0
AIMODE_HOOK_DEADLINE_S = 200  # injuries: stop starting new queries after this
AIMODE_HOOK_TIMEOUTS = {
    "fetch_injuries_aimode.py": 240.0,
    "fetch_referee_aimode.py": 30.0,
    "remerge_sidecar_gaps.py": 30.0,
}


def _maybe_fetch_aimode_gaps(quiet: bool = False, date_str: Optional[str] = None) -> None:
    """Default ON (ORACLE_ACQUIRE_AIMODE_GAPS=off disables; switched on 2026-10-12):
    Google AI-Mode injuries + referee fallback (CLAUDE.md section 6, "data is
    never a blocker") right after the sidecar is written. Each query is a real
    Google page load, so the cache (.tmp/aimode/raw_<date>.json) makes reruns and
    the later gap-fill nearly free. Results land in .tmp/oracle-store/ and
    are re-merged into today's sidecar by tools/remerge_sidecar_gaps.py (run as
    the last step here).

    Bounded because it blocks the 09:30 acquire: ONE query budget for both
    fetchers (ORACLE_ACQUIRE_AIMODE_MAX_QUERIES, default and hard max 15 - the
    single per-fixture question serves injuries AND referee, so the referee step
    runs --offline on the answers the injuries step just cached) and a 300 s
    wall-clock budget over the three scripts. Best-effort: never fatal to daily
    acquisition."""
    if os.environ.get("ORACLE_ACQUIRE_AIMODE_GAPS", "on").strip().lower() in ("off", "0", "false", "no"):
        return
    try:
        cap = int(os.environ.get("ORACLE_ACQUIRE_AIMODE_MAX_QUERIES", str(AIMODE_HOOK_MAX_QUERIES)))
    except ValueError:
        cap = AIMODE_HOOK_MAX_QUERIES
    cap = min(cap, AIMODE_HOOK_MAX_QUERIES)
    if cap <= 0:
        return
    t_end = time.monotonic() + AIMODE_HOOK_BUDGET_S
    for name in ("fetch_injuries_aimode.py", "fetch_referee_aimode.py", "remerge_sidecar_gaps.py"):
        remaining = t_end - time.monotonic()
        if remaining <= 1.0:
            if not quiet:
                print(f"[acquire_daily] {name} skipped: aimode hook wall-clock budget "
                      f"({AIMODE_HOOK_BUDGET_S:.0f}s) used up", flush=True)
            continue
        script = Path(__file__).resolve().parent / name
        if name == "remerge_sidecar_gaps.py":
            extra: list[str] = []
        else:
            extra = ["--max-queries", str(cap)]
            if date_str:
                extra += ["--date", date_str]
            if name == "fetch_injuries_aimode.py":
                extra += ["--deadline-s", str(AIMODE_HOOK_DEADLINE_S)]
            else:
                extra += ["--offline"]  # same cache, same question: no second query budget
        timeout = min(AIMODE_HOOK_TIMEOUTS[name], remaining)
        try:
            proc = subprocess.run(
                [sys.executable, str(script), *extra],
                capture_output=True, text=True, timeout=timeout, check=False,
            )
            if not quiet:
                status = "ok" if proc.returncode == 0 else f"exit={proc.returncode}"
                print(f"[acquire_daily] {name} {status}", flush=True)
        except Exception as exc:  # noqa: BLE001 - best-effort, never fatal
            if not quiet:
                print(f"[acquire_daily] {name} skipped: {exc}", flush=True)


# [2026-11-09] Recent-results fallback for events with NO stats block (synthetic sr:match:1111111... ids,
# INSUFFICIENT_DATA in the engine). Runs BEFORE _maybe_fetch_aimode_gaps so that hook's remerge (its last
# step) merges the cache into the sidecar. Own small slot, outside the 300 s injuries/referee budget (the
# 30-min acquire kill timer has ~10 min headroom over the scraper's 20-min budget): the tool stops starting
# queries once its --budget-s cannot fit another --timeout-s query, so the subprocess timeout is a backstop.
STATS_AIMODE_HOOK_BUDGET_S = 120
STATS_AIMODE_HOOK_TIMEOUT_S = 150.0


def _maybe_fetch_stats_aimode(quiet: bool = False, date_str: Optional[str] = None) -> None:
    """Default ON (ORACLE_STATS_AIMODE=off disables): tools/fetch_stats_aimode.py for today's events with
    no stats. ONE browser page at a time; cached per event, so reruns re-ask nothing. When the injuries/
    referee hook is switched off its remerge does not run, so this hook runs the remerge itself.
    Best-effort: never fatal to daily acquisition."""
    if os.environ.get("ORACLE_STATS_AIMODE", "on").strip().lower() in ("off", "0", "false", "no"):
        return
    tools = Path(__file__).resolve().parent
    extra = ["--budget-s", str(STATS_AIMODE_HOOK_BUDGET_S)] + (["--date", date_str] if date_str else [])
    steps = [("fetch_stats_aimode.py", extra, STATS_AIMODE_HOOK_TIMEOUT_S)]
    if os.environ.get("ORACLE_ACQUIRE_AIMODE_GAPS", "on").strip().lower() in ("off", "0", "false", "no"):
        steps.append(("remerge_sidecar_gaps.py", [], AIMODE_HOOK_TIMEOUTS["remerge_sidecar_gaps.py"]))
    for name, args, timeout in steps:
        try:
            proc = subprocess.run([sys.executable, str(tools / name), *args],
                                  capture_output=True, text=True, timeout=timeout, check=False)
            if not quiet:
                print(f"[acquire_daily] {name} {'ok' if proc.returncode == 0 else f'exit={proc.returncode}'}", flush=True)
        except Exception as exc:  # noqa: BLE001 - best-effort, never fatal
            if not quiet:
                print(f"[acquire_daily] {name} skipped: {exc}", flush=True)


def _maybe_fetch_squad_availability(quiet: bool = False) -> None:
    """Refresh the match-day squad availability feature CSV (fetch_squad_
    availability.py) when ORACLE_FETCH_SQUAD_AVAILABILITY=on. This is a Kaggle
    Transfermarkt BACKFILL over top-5-league historical matches, not a live
    per-fixture fetch — refreshing it here keeps availability_features.csv
    current with whatever Kaggle player-scores snapshot is on disk so
    scrape_fixtures.py's _load_availability_table() picks up new rows as the
    underlying dataset is updated. Requires .tmp/kaggle/player-scores/ to
    already be downloaded (see workflows/kaggle_integration.md) — a missing
    dataset exits non-zero and is logged, never fatal to daily acquisition."""
    if os.environ.get("ORACLE_FETCH_SQUAD_AVAILABILITY", "").strip().lower() != "on":
        return
    script = Path(__file__).resolve().parent / "fetch_squad_availability.py"
    try:
        proc = subprocess.run(
            [sys.executable, str(script)],
            capture_output=True, text=True, timeout=300, check=False,
        )
        if not quiet:
            status = "ok" if proc.returncode == 0 else f"exit={proc.returncode}"
            print(f"[acquire_daily] fetch_squad_availability {status}", flush=True)
    except Exception as exc:  # noqa: BLE001 — best-effort, never fatal
        if not quiet:
            print(f"[acquire_daily] fetch_squad_availability skipped: {exc}", flush=True)


def _maybe_fetch_live_xg(
    events: list[dict],
    quiet: bool = False,
    date_str: str | None = None,
    tomorrow_events: Optional[list[dict]] = None,
    other_teams: Optional[list[str]] = None,
) -> None:
    """Refresh the rolling team-xG prior from live FotMob xG when
    ORACLE_FETCH_LIVE_XG=on (default ON as of PR-7 — see run_live_xg_refresh's
    docstring for why the swarm-collision risk this was originally gated
    against no longer applies). Closes the gap where build_xg_table.py already
    merges .tmp/xg/fotmob_xg.json but nothing in production ever writes it — so
    obscure-league teams (outside Understat's top-5 + FBref's coverage) get no
    xG. FotMob covers 1000+ competitions and runs HEADLESS (unlike Sofascore,
    which needs a real display the LocalSystem service lacks), making it the
    service-viable live tier.

    Feeds `events`'s team names to fetch_fotmob_xg.py, then rebuilds the merged
    prior (build_xg_table.py). The updated prior is a rolling strength prior
    keyed by team — same semantics as the weekly Understat/FBref table — so it
    enriches each team's NEXT scrape, not retroactively the fixtures `events`
    came from (irrelevant whether those are today's live-acquired events or a
    prior day's sidecar read back from disk, per run_live_xg_refresh).

    [2026-09-10] `date_str` (YYYY-MM-DD, the sidecar's fixture-card date) pins
    fetch_fotmob_xg.py's matches-payload team-id resolver to that day's
    fixtures — the consent-walled search-page resolver it replaces matched
    only 77/389 teams against the UN-pinned (today) matches payload, live
    probe 2026-09-10 00:21. Absent/unknown → FotMob's own "today".

    After the FotMob+rebuild pass, PR-19 additionally runs the Google-AI-Mode
    xG fallback (tools/fetch_xg_fallback.py) over whatever teams are STILL
    missing xG (the residual gap left by Understat/FotMob/Sofascore/FBref) —
    see _maybe_fetch_xg_fallback below. Gated separately
    (ORACLE_FETCH_XG_FALLBACK) since it's a materially lower-confidence,
    LLM-prose-extraction tier; always runs inside this same off-peak window,
    never inline in the 09:30 acquisition path.

    Best-effort: any failure or timeout must never break the caller."""
    if os.environ.get("ORACLE_FETCH_LIVE_XG", "on").strip().lower() != "on":
        return
    teams = sorted({
        (ev.get(side) or "").strip()
        for ev in events
        for side in ("home", "away")
        if (ev.get(side) or "").strip()
    })
    if not teams:
        return
    tools_dir = Path(__file__).resolve().parent
    teams_file = tools_dir.parent / ".tmp" / "xg" / "teams_today.txt"
    # [2026-09-10] TSV "team\tleague" — the league column fuels fetch_fotmob_xg's
    # tier-2 league-table id resolver (one page per league instead of per team).
    # fetch_xg_fallback's --teams-file reader is tab-tolerant.
    team_league: dict[str, str] = {}
    for ev in events:
        lg = (ev.get("league") or "").strip()
        for side in ("home", "away"):
            t = (ev.get(side) or "").strip()
            if t and lg:
                team_league.setdefault(t, lg)
    lines = [
        f"{t}\t{team_league[t]}" if team_league.get(t) else t
        for t in teams
    ]
    try:
        teams_file.parent.mkdir(parents=True, exist_ok=True)
        teams_file.write_text("\n".join(lines), encoding="utf-8")
    except OSError as exc:
        if not quiet:
            print(f"[acquire_daily] live-xg skipped (teams-file write): {exc}", flush=True)
        return
    # 1. FotMob live xG for the slate (headless, own browser-page cap). Bounded
    #    timeout so a hung browser can never stall the caller.
    #    [2026-09-10] --date pins the matches-payload team-id resolver to the
    #    sidecar card's date (covers the slate's own fixtures in ONE page load
    #    instead of per-team consent-walled search pages).
    xg_args = ["--teams-file", str(teams_file)]
    if date_str:
        xg_args.extend(["--date", date_str])
    for label, script, args, timeout in (
        # [2026-09-10] 1200→1500s: the tiered id resolver (matches page + up to
        # 40 league-table pages) plus bounded-parallel captures on a ~400-team
        # slate measured ~13 min end-to-end live; 1200s left too little headroom.
        ("fetch_fotmob_xg", "fetch_fotmob_xg.py", xg_args, 1500),
        # 2. Re-merge Understat/FBref CSVs + the fresh fotmob_xg.json into the prior.
        ("build_xg_table", "build_xg_table.py", [], 180),
    ):
        try:
            proc = subprocess.run(
                [sys.executable, str(tools_dir / script), *args],
                capture_output=True, text=True, timeout=timeout, check=False,
            )
            if not quiet:
                status = "ok" if proc.returncode == 0 else f"exit={proc.returncode}"
                tail = (proc.stdout or proc.stderr or "").strip().splitlines()
                note = tail[-1] if tail else ""
                print(f"[acquire_daily] {label} {status} {note}".rstrip(), flush=True)
            if label == "fetch_fotmob_xg" and proc.returncode == 0 and not _fotmob_xg_has_teams(tools_dir):
                # The historical silent-zero bug (fotmob_xg.json parses to {})
                # must be observable even when the subprocess itself exits 0.
                print("[acquire_daily] WARN fetch_fotmob_xg yielded 0 teams", flush=True)
        except Exception as exc:  # noqa: BLE001 — best-effort, never fatal
            if not quiet:
                print(f"[acquire_daily] {label} skipped: {exc}", flush=True)

    # 3. Google-AI-Mode xG fallback (PR-19) — only for the RESIDUAL gap left
    #    after the real tiers above, and only when explicitly not disabled.
    #    [2026-11-23 E/F] `events` is today's slate when the caller says so
    #    (tomorrow_events passed); the leftover sidecar teams are the A->Z rest.
    if tomorrow_events is None:
        _maybe_fetch_xg_fallback(teams, tools_dir, quiet=quiet)
    else:
        _maybe_fetch_xg_fallback(
            teams + list(other_teams or []),
            tools_dir,
            quiet=quiet,
            today_events=events,
            tomorrow_events=tomorrow_events,
        )


def _fotmob_xg_has_teams(tools_dir: Path) -> bool:
    """True when .tmp/xg/fotmob_xg.json parses to a non-empty team table.
    Missing/corrupt file counts as "no teams" (same fail-open read as
    build_xg_table.py's _load_json_xg_table) — used only to decide whether to
    print the WARN above, never fatal itself."""
    path = tools_dir.parent / ".tmp" / "xg" / "fotmob_xg.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and len(data) > 0


def _print_xg_coverage(
    events: list[dict], quiet: bool = False, pre_enrichment: bool = False
) -> None:
    """Print the per-card xG coverage line plus its cause warnings.

    [2026-09-24, Q4/B5] The PR-24 gate ("do not flip the per-match xG harvest
    until coverage is measured") and the 2026-09-23 external review both needed
    the one number the acquisition log never printed: how many of the CARD's
    fixtures carry an xG pair. `[xg-table] fotmob-added=N` is table-internal and
    reads like slate coverage, which is how a measured 1/122 card went unnoticed
    while xG was reported as "null" with no explanation.

    Called from BOTH funnel-observable points — the 09:30 acquire (the shipping
    card) and the off-peak refresh (the card it enriched) — because the live
    refresh reads whatever sidecar is on disk when it runs, so the two cards can
    legitimately differ; coverage_warnings says which case you are looking at.
    Never raises: telemetry must never be able to break acquisition.
    """
    if quiet:
        return
    try:
        try:
            from xg_funnel import (
                compute_slate_coverage,
                coverage_warnings,
                format_coverage_note,
            )
        except ImportError:  # repo root on sys.path instead of tools/
            from tools.xg_funnel import (
                compute_slate_coverage,
                coverage_warnings,
                format_coverage_note,
            )
        table_path = (
            Path(__file__).resolve().parent.parent / ".tmp" / "xg" / "team_xg_table.json"
        )
        try:
            table = json.loads(table_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            table = {}
        table = table if isinstance(table, dict) else {}
        coverage = compute_slate_coverage(events, table)
        prefix = "pre-scrape listing — " if pre_enrichment else ""
        print(f"[xg-coverage] {prefix}{format_coverage_note(coverage)}", flush=True)
        for warning in coverage_warnings(
            coverage, table_size=len(table), pre_enrichment=pre_enrichment
        ):
            print(f"[xg-coverage] WARN {warning}", flush=True)
    except Exception as exc:  # noqa: BLE001 — telemetry never breaks acquisition
        print(f"[xg-coverage] WARN telemetry failed: {exc}", flush=True)



# [refactor P1-3] Source of truth: packages/runtime/src/srlPatterns.ts's
# SRL_VIRTUAL_RE. Reimplemented here in Python rather than parsed/imported
# from the TS source (no TS runtime in this process) — the two MUST be kept
# byte-for-byte equivalent (mirror any future change to SRL_VIRTUAL_RE here
# too). packages/runtime/test/srlPatterns.test.ts cross-checks the two
# source files' regex literals for parity on every test run.
_SRL_VIRTUAL_RE = re.compile(
    r"simulated\s*reality|\bsrl\b|\be-?soccer\b|\besports?\b|virtual\s*(football|soccer|sport)?",
    re.IGNORECASE,
)

# [2026-09-05 Phase 8] Youth/reserve/women detection — REAL football but outside
# the daily senior-football slate (thin SportyBet markets). Token-anchored so
# "ground"/"Penn State"/"Oulu" never false-positive. Must stay byte-equivalent
# to packages/runtime/src/srlPatterns.ts's YOUTH_RESERVE_WOMEN_RE.
_YOUTH_RESERVE_WOMEN_RE = re.compile(
    r"\b(u\d{1,2}|u-\d{1,2}|youth|junior|juniors|reserves?|reservas?|reservisten?\b|b[\s-]?team|women|womens|wom[ae]n|ladies|femenino|feminino|da[mv]s|sa[mv]\b)",
    re.IGNORECASE,
)


def _residual_teams_for_fallback(teams: list[str], tools_dir: Path) -> list[str]:
    """Teams from today's slate NOT already covered by the merged xG table
    (.tmp/xg/team_xg_table.json, rebuilt just before this is called) AND not
    SRL/virtual — those fixtures are hard-discarded by eligibility anyway, so
    spending a fallback browser page on them is wasted quota.

    Membership must use the SAME normaliser that built team_xg_table.json's
    keys (scrape_fixtures.normalise — see build_xg_table.py's own "reuse the
    shared team-name normaliser, do not add a second one" convention and
    fetch_xg_fallback.py's identical _residual_teams helper). tools/lib/
    team_names.normalise_team is a DIFFERENT function with a different alias
    table; using it here would silently misclassify already-covered teams as
    residual (or vice versa) since the two normalisers don't agree on the
    same input. `sf` (scrape_fixtures, already imported at module level) is
    the same module build_xg_table.py and fetch_xg_fallback.py both import
    `normalise` from — reuse it directly rather than re-importing."""
    table_path = tools_dir.parent / ".tmp" / "xg" / "team_xg_table.json"
    try:
        covered = json.loads(table_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        covered = {}
    if not isinstance(covered, dict):
        covered = {}

    try:
        from xg_funnel import find_record
    except ImportError:  # repo root on sys.path instead of tools/
        from tools.xg_funnel import find_record

    residual: list[str] = []
    for team in teams:
        if _SRL_VIRTUAL_RE.search(team):
            continue
        if find_record(covered, team) is not None:
            continue
        residual.append(team)
    return residual


def _ordered_fallback_teams(
    teams: list[str],
    tools_dir: Path,
    today_events: Optional[list[dict]],
    tomorrow_events: Optional[list[dict]],
) -> list[str]:
    """[2026-11-23 findings E/F] Owner-approved slot order (xg_funnel.
    order_xg_fallback_slots): today's slate missing -> today's slate stale
    (>14 d or undated AI-Mode/FotMob row) -> tomorrow's slate -> the rest A->Z.
    `teams` not on today's/tomorrow's slate are the "rest"."""
    table_path = tools_dir.parent / ".tmp" / "xg" / "team_xg_table.json"
    try:
        table = json.loads(table_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        table = {}
    table = table if isinstance(table, dict) else {}
    try:
        from xg_funnel import order_xg_fallback_slots
    except ImportError:  # repo root on sys.path instead of tools/
        from tools.xg_funnel import order_xg_fallback_slots
    ordered, counts = order_xg_fallback_slots(
        table,
        ds.wat_today(),
        today_events or [],
        tomorrow_events or [],
        teams,
        skip=_SRL_VIRTUAL_RE.search,
        junior=_YOUTH_RESERVE_WOMEN_RE.search,
    )
    print(
        "[acquire_daily] xg-fallback slots: "
        + " ".join(f"{k}={v}" for k, v in counts.items()),
        flush=True,
    )
    return ordered


def _maybe_fetch_xg_fallback(
    teams: list[str],
    tools_dir: Path,
    quiet: bool = False,
    today_events: Optional[list[dict]] = None,
    tomorrow_events: Optional[list[dict]] = None,
) -> None:
    """PR-19: run the Google-AI-Mode xG fallback (fetch_xg_fallback.py) over
    the RESIDUAL team list — those still missing xG after the Understat/
    FotMob/Sofascore/FBref merge above — then re-run build_xg_table.py so the
    new google_ai tier merges in as the last, lowest-confidence fill. Gated by
    ORACLE_FETCH_XG_FALLBACK (default on); capped by
    ORACLE_XG_FALLBACK_MAX_TEAMS (default 25) since each team is a real
    Playwright page load against Google AI-Mode. Best-effort: any failure or
    timeout must never break the caller, same convention as every other stage
    in _maybe_fetch_live_xg."""
    if os.environ.get("ORACLE_FETCH_XG_FALLBACK", "on").strip().lower() == "off":
        if not quiet:
            print("[acquire_daily] xg-fallback skipped (ORACLE_FETCH_XG_FALLBACK=off)", flush=True)
        return

    residual = _ordered_fallback_teams(teams, tools_dir, today_events, tomorrow_events)
    if not residual:
        if not quiet:
            print("[acquire_daily] xg-fallback skipped (no residual teams)", flush=True)
        return

    # [2026-11-23] 25 -> 40: modest raise, still one shared browser at <=4 pages.
    try:
        max_teams = int(os.environ.get("ORACLE_XG_FALLBACK_MAX_TEAMS", "40"))
    except ValueError:
        max_teams = 40
    residual = residual[: max(0, max_teams)]
    if not residual:
        return

    fallback_teams_file = tools_dir.parent / ".tmp" / "xg" / "teams_fallback_today.txt"
    try:
        fallback_teams_file.parent.mkdir(parents=True, exist_ok=True)
        fallback_teams_file.write_text("\n".join(residual), encoding="utf-8")
    except OSError as exc:
        if not quiet:
            print(f"[acquire_daily] xg-fallback skipped (teams-file write): {exc}", flush=True)
        return

    try:
        proc = subprocess.run(
            [
                sys.executable, str(tools_dir / "fetch_xg_fallback.py"),
                "--teams-file", str(fallback_teams_file),
            ],
            capture_output=True, text=True, timeout=900, check=False,
        )
        if not quiet:
            status = "ok" if proc.returncode == 0 else f"exit={proc.returncode}"
            tail = (proc.stdout or proc.stderr or "").strip().splitlines()
            note = tail[-1] if tail else ""
            print(f"[acquire_daily] fetch_xg_fallback {status} {note}".rstrip(), flush=True)
        if xg_fallback_network_failed(proc.stdout, proc.stderr):
            _NETWORK_FAILURES.append("xg-fallback fetched 0 fresh rows on network errors")
    except Exception as exc:  # noqa: BLE001 — best-effort, never fatal
        if not quiet:
            print(f"[acquire_daily] fetch_xg_fallback skipped: {exc}", flush=True)
        return

    # Re-merge so the new google_ai tier is reflected in team_xg_table.json.
    try:
        proc = subprocess.run(
            [sys.executable, str(tools_dir / "build_xg_table.py")],
            capture_output=True, text=True, timeout=180, check=False,
        )
        if not quiet:
            status = "ok" if proc.returncode == 0 else f"exit={proc.returncode}"
            tail = (proc.stdout or proc.stderr or "").strip().splitlines()
            note = tail[-1] if tail else ""
            print(f"[acquire_daily] build_xg_table (post-fallback) {status} {note}".rstrip(), flush=True)
    except Exception as exc:  # noqa: BLE001 — best-effort, never fatal
        if not quiet:
            print(f"[acquire_daily] build_xg_table (post-fallback) skipped: {exc}", flush=True)


def _listing_events(date_str: str) -> list[dict]:
    """Today's/tomorrow's fixture list from the browserless SportyBet listing
    (scrape_fixtures._sportybet_http_listing_events: plain HTTP, 180 s cache the
    06:00 scrape reuses). Never raises; [] on any failure. Records in
    _LISTING_REACHED whether any listing page answered (pages_reached > 0), the
    one signal that separates "empty day" from "no network"."""
    try:
        records, _total, _pages, reached = sf._sportybet_http_listing_events(date_str, quiet=True)
    except Exception:  # noqa: BLE001 — best-effort, the sidecar is the fallback
        _LISTING_REACHED[date_str] = False
        return []
    _LISTING_REACHED[date_str] = bool(reached)
    return [r for r in records if isinstance(r, dict)] if isinstance(records, list) else []


#: [2026-11-23 owner decision] No-network boot: date -> did the listing answer.
_LISTING_REACHED: dict[str, bool] = {}
#: Reasons this live-xG run must count as NOT done (the worker retries once).
_NETWORK_FAILURES: list[str] = []
_NETWORK_ERR_RE = re.compile(
    r"getaddrinfo|ERR_NAME_NOT_RESOLVED|ERR_INTERNET_DISCONNECTED|ERR_NETWORK_CHANGED|"
    r"ERR_CONNECTION_(?:REFUSED|RESET|TIMED_OUT)|Temporary failure in name resolution",
    re.IGNORECASE,
)


def xg_fallback_network_failed(stdout: str, stderr: str) -> bool:
    """fetch_xg_fallback fetched 0 fresh rows AND its log shows network errors."""
    return bool(re.search(r"\bfresh=0\b", stdout or "")) and bool(_NETWORK_ERR_RE.search(stderr or ""))


def run_live_xg_refresh(quiet: bool = False) -> bool:
    """PR-7: standalone, off-peak entry point for the FotMob live-xG refresh —
    decouples it from acquire()'s 09:30 critical path. Previously
    _maybe_fetch_live_xg ran INLINE inside acquire(), sequentially after that
    run's own SportyBet/BBC/Flashscore Playwright fixture-discovery swarm —
    never concurrent, but still stacked back-to-back in the same 09:30 window,
    extending how long the process holds multiple browser-page swarms' memory
    (the actual pressure class behind the 2026-07-05 BSOD/OOM crisis, see
    oracle_machine_crash_2026_07_05 memory). Intended to run from its own
    off-peak worker cron slot (e.g. 02:00 WAT, apps/worker/src/index.ts) —
    nothing else is scraping then, so the collision risk this was gated
    against is gone and ORACLE_FETCH_LIVE_XG can default on.

    Reads the SportyBet sidecar already on disk (written by the most recent
    acquire() run, whichever day that was) for its team list rather than
    re-running the Playwright fixture-discovery swarm just to get names —
    fetch_fotmob_xg.py's rolling team-xG prior only ever benefits a team's
    NEXT scrape regardless of which day's fixtures supplied the name (see
    _maybe_fetch_live_xg's docstring), so a live re-scrape here would just be
    redundant Playwright usage for no benefit. Missing/corrupt sidecar (e.g.
    first run ever) degrades to a no-op, never fatal."""
    try:
        import json
        payload = json.loads(sf.SPORTYBET_SIDECAR.read_text(encoding="utf-8"))
        events = payload.get("events") if isinstance(payload, dict) else None
        events = events if isinstance(events, list) else []
    except (OSError, ValueError):
        payload = None
        events = []
    # [2026-09-10] Forward the sidecar's own card date so the FotMob
    # matches-payload id resolver pins THIS slate's fixtures — an off-peak
    # refresh running at 00:30 WAT must resolve 09-09's teams, not 09-10's
    # (live probe: un-pinned matched only 77/389 of the card's teams).
    card_date = payload.get("date") if isinstance(payload, dict) else None
    card_date = card_date if isinstance(card_date, str) and card_date.strip() else None
    # [2026-11-23 finding F] The sidecar on disk at ~05:54 WAT is the PREVIOUS
    # day's card, so the xG budget went to yesterday's teams. Take today's (and
    # tomorrow's) team list from the browserless SportyBet listing first; the
    # sidecar is only the fallback and the A->Z "rest" bucket.
    sidecar_events, sidecar_date = events, card_date
    today = ds.wat_today()
    _NETWORK_FAILURES.clear()
    today_events = _listing_events(today)
    if not today_events and not _LISTING_REACHED.get(today, False):
        _NETWORK_FAILURES.append("today's SportyBet listing returned 0 events (no page answered)")
    tomorrow_events: list[dict] = []
    other_teams: list[str] = []
    if today_events:
        tomorrow = (datetime.strptime(today, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
        tomorrow_events = _listing_events(tomorrow)
        if card_date != today:
            other_teams = [
                (ev.get(side) or "").strip()
                for ev in events if isinstance(ev, dict)
                for side in ("home", "away")
                if (ev.get(side) or "").strip()
            ]
        events, card_date = today_events, today
    if not quiet:
        print(
            f"[acquire_daily] live-xg-refresh: team list from "
            f"{'listing ' + today if today_events else 'sidecar ' + str(card_date)} "
            f"({len(events)} events, tomorrow {len(tomorrow_events)})",
            flush=True,
        )
    if not events and not quiet:
        print("[acquire_daily] live-xg-refresh: no sidecar on disk yet — skipping", flush=True)
    if today_events:
        _maybe_fetch_live_xg(
            events, quiet=quiet, date_str=card_date,
            tomorrow_events=tomorrow_events, other_teams=other_teams,
        )
    else:
        _maybe_fetch_live_xg(events, quiet=quiet, date_str=card_date)
    # [2026-09-24] The card THIS refresh enriched. It can legitimately differ
    # from the one that ships later (the refresh reads whatever sidecar is on
    # disk when its off-peak slot fires), so printing coverage here as well —
    # with coverage_warnings naming which case it is — turns "why is xG null on
    # the card?" into a one-line answer.
    # [2026-11-30] When the team list came from today's browserless listing,
    # those events carry no xg blocks (the scrape has not run), so measuring
    # them printed a false "0/122 — suspect enrichment". Measure today's scraped
    # sidecar if it is already on disk; otherwise label the listing check.
    if today_events and sidecar_date == today:
        _print_xg_coverage(sidecar_events, quiet=quiet)
    else:
        _print_xg_coverage(events, quiet=quiet, pre_enrichment=bool(today_events))
    # [2026-11-23 owner decision] No-network boot: report NOT done so the worker
    # retries once later that day (apps/worker/src/liveXgRefresh.ts, bounded).
    if _NETWORK_FAILURES:
        print(
            "[acquire_daily] live-xg-refresh: NOT DONE — " + "; ".join(_NETWORK_FAILURES),
            flush=True,
        )
        return False
    return True


def _flatten_odds(event_id: str, date_str: str, odds: Optional[dict], scraped_at: str) -> list[dict]:
    """Tidy/long-format odds rows: one row per (market, side).

    [2026-09-21 nested-odds completeness] Families whose bodies are NESTED
    (combo's per-combo sub-objects, half's win_either_half/both_halves/ht_ou
    tree, any future dict-of-dict body) have no flattenable float sides — the
    old code silently dropped them (68 half + 28 combo payloads on 2026-09-21
    alone). Such a family is now written as ONE JSON-payload row
    (market=<family>, side="payload", price=null, payload_json=<body JSON>)
    so unflattenOdds can restore it verbatim. Flat families are unchanged.
    """
    import json as _json
    if not odds:
        return []
    rows: list[dict] = []
    for market, body in odds.items():
        if not isinstance(body, dict):
            continue
        # The Asian Handicap block carries a `line` alongside home/away prices —
        # fold it into overround so the schema stays {market,side,price,overround}
        # without adding a column only AH ever populates.
        line = body.get("line")
        flat_written = False
        for side, price in body.items():
            if side == "line" or price is None:
                continue
            try:
                price_f = float(price)
            except (TypeError, ValueError):
                continue
            rows.append({
                "dt": date_str, "event_id": event_id, "market": market, "side": side,
                "price": price_f, "overround": float(line) if isinstance(line, (int, float)) else None,
                "payload_json": None, "scraped_at": scraped_at,
            })
            flat_written = True
        if not flat_written and len(body) > 0:
            # No flattenable sides but a non-empty body: nested family —
            # persist the whole body as JSON so the round-trip is lossless.
            try:
                payload = _json.dumps(body, ensure_ascii=False)
            except (TypeError, ValueError):
                continue
            rows.append({
                "dt": date_str, "event_id": event_id, "market": market, "side": "payload",
                "price": None, "overround": None, "payload_json": payload, "scraped_at": scraped_at,
            })
    return rows


def _stats_rows(event_id: str, date_str: str, stats: Optional[dict],
                 statscoverage: Optional[dict], xg: Optional[dict],
                 availability: Optional[dict], scraped_at: str) -> list[dict]:
    """One row per stats subtab; variable-shape bodies go in as a JSON string
    (payload_json) so the Parquet schema stays stable across days."""
    import json as _json
    rows: list[dict] = []
    for subtab, body in (stats or {}).items():
        rows.append({
            "dt": date_str, "event_id": event_id, "subtab": subtab,
            "payload_json": _json.dumps(body, ensure_ascii=False), "scraped_at": scraped_at,
        })
    if statscoverage:
        rows.append({
            "dt": date_str, "event_id": event_id, "subtab": "statscoverage",
            "payload_json": _json.dumps(statscoverage, ensure_ascii=False), "scraped_at": scraped_at,
        })
    if xg and (xg.get("home") or xg.get("away")):
        rows.append({
            "dt": date_str, "event_id": event_id, "subtab": "xg",
            "payload_json": _json.dumps(xg, ensure_ascii=False), "scraped_at": scraped_at,
        })
    if availability and (availability.get("home") or availability.get("away")):
        rows.append({
            "dt": date_str, "event_id": event_id, "subtab": "availability",
            "payload_json": _json.dumps(availability, ensure_ascii=False), "scraped_at": scraped_at,
        })
    return rows


def events_to_lake_rows(events: list[dict], date_str: str, scraped_at: str) -> dict[str, list[dict]]:
    """Convert sidecar-shaped events into the fixtures/odds/stats row lists."""
    fixtures: list[dict] = []
    odds: list[dict] = []
    stats: list[dict] = []
    for ev in events:
        eid = ev.get("eventId") or ""
        if not eid:
            continue
        fixtures.append({
            "dt": date_str, "event_id": eid, "home": ev.get("home"), "away": ev.get("away"),
            "league": ev.get("league"), "league_id": ev.get("leagueId") or "",
            "kickoff_utc": ev.get("kickoff_utc"),
            "market_count": ev.get("marketCount"), "scraped_at": scraped_at,
        })
        odds.extend(_flatten_odds(eid, date_str, ev.get("odds"), scraped_at))
        stats.extend(_stats_rows(
            eid, date_str, ev.get("stats"), ev.get("statscoverage"),
            ev.get("xg"), ev.get("availability"), scraped_at,
        ))
    return {"fixtures": fixtures, "odds": odds, "stats": stats}


def normalise_event_ids(events: list[dict], quiet: bool = False) -> list[dict]:
    """[2026-10-22 audit R7] Repair or reject non-``sr:match:<digits>`` ids here,
    at the scrape boundary, so a placeholder id can never reach the engine,
    the settlement ledger or the learning loop.

    The 2026-10-22 card carried ``sр:match:111111114530623`` (a Cyrillic "р"):
    an id that can never settle and therefore can never teach anything. Ids
    that cannot be repaired are dropped and COUNTED — the count is the alarm,
    because a scraper inventing ids must be visible, not silent.
    """
    kept: list[dict] = []
    repaired = rejected = 0
    for ev in events:
        eid, note = RC.normalise_event_id(ev.get("eventId"))
        if note == "rejected":
            rejected += 1
            continue
        if note == "repaired":
            repaired += 1
            ev = {**ev, "eventId": eid}
        kept.append(ev)
    if not quiet and (repaired or rejected):
        print(f"[acquire_daily] event-id boundary — repaired:{repaired} rejected:{rejected} "
              f"(kept:{len(kept)}/{len(events)})", flush=True)
    return kept


def acquire(date_str: str, quiet: bool = False, no_playwright: bool = False) -> int:
    """Run acquisition + lake write. Returns the count of fixtures acquired."""
    _merged_cache, events = sf.run_acquisition(date_str, quiet=quiet, no_playwright=no_playwright)
    events = normalise_event_ids(events, quiet=quiet)
    scraped_at = ds.utc_now_stamp()
    rows = events_to_lake_rows(events, date_str, scraped_at)
    ds.write_table("fixtures", date_str, rows["fixtures"])
    ds.write_table("odds", date_str, rows["odds"])
    ds.write_table("stats", date_str, rows["stats"])
    _maybe_fetch_injuries(quiet=quiet)
    _maybe_fetch_squad_availability(quiet=quiet)
    _maybe_fetch_stats_aimode(quiet=quiet, date_str=date_str)   # before the remerge inside the next hook
    _maybe_fetch_aimode_gaps(quiet=quiet, date_str=date_str)
    # Live-xG refresh is NOT called here (PR-7 decoupling) — see
    # run_live_xg_refresh()'s docstring for why it now runs from its own
    # off-peak worker cron slot instead of inline in the 09:30 critical path.
    if not quiet:
        print(
            f"[acquire_daily] lake write — fixtures:{len(rows['fixtures'])} "
            f"odds:{len(rows['odds'])} stats:{len(rows['stats'])}",
            flush=True,
        )
    # [2026-09-24] Coverage telemetry for the card that is about to SHIP — this
    # is the number the PR-24 gate and the 2026-09-23 external review both asked
    # for ("xG null in 125/125" was never measured or explained by our own logs).
    _print_xg_coverage(events, quiet=quiet)
    return len(rows["fixtures"])


def main() -> None:
    parser = argparse.ArgumentParser(description="ORACLE daily acquisition -> Parquet lake")
    parser.add_argument("--date", default=None, help="YYYY-MM-DD (default: WAT today, not UTC today)")
    parser.add_argument("--quiet", action="store_true", help="Suppress progress output")
    parser.add_argument("--no-playwright", action="store_true",
                        help="Skip Playwright scrapers (no SportyBet sidecar from the browser; "
                             "the browserless listing net still writes it)")
    parser.add_argument("--purge", action="store_true", help="Run the 24h lake retention sweep after acquiring")
    parser.add_argument("--live-xg-refresh", action="store_true",
                        help="Run ONLY the standalone off-peak FotMob live-xG refresh (PR-7) and exit — "
                             "no acquisition, no lake write. Intended for its own off-peak cron slot.")
    parser.add_argument("--health", action="store_true",
                        help="PR-26: print the one-line acquisition-artifact freshness/yield summary "
                             "(tools/lib/artifact_health.py) and exit — no acquisition, no lake write, "
                             "no network calls. Reads whatever's already on disk. Intended for the "
                             "worker's daily Telegram report and manual/cron log inspection.")
    args = parser.parse_args()

    if args.health:
        print(format_health_line(check_all()), flush=True)
        return

    if args.live_xg_refresh:
        # Exit 3 = network-starved run, not done for today (worker retries once).
        if run_live_xg_refresh(quiet=args.quiet) is False:
            sys.exit(3)
        return

    # [2026-10-22] The WAT business day — NOT `ds.utc_today()`. This explicit
    # `--date` is what the 00:05 WAT chain actually scraped with, so fixing only
    # scrape_fixtures.py's default would have changed nothing here.
    date_str = args.date or ds.wat_today()
    n = acquire(date_str, quiet=args.quiet, no_playwright=args.no_playwright)

    if args.purge:
        result = ds.purge_old()
        if not args.quiet:
            print(f"[acquire_daily] purge deleted:{result['deleted']} archived:{result['archived']}", flush=True)

    print(f"acquired:{n}", flush=True)


if __name__ == "__main__":
    main()
