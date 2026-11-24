"""fetch_fotmob_xg.py — per-team xG via FotMob (reuses fetch_fotmob.py's
Playwright interception; FotMob covers 1000+ competitions, the primary
gap-filler for leagues outside Understat's top-5).

Runs fetch_fotmob_batch() (ONE shared browser, bounded concurrency — same
GPU-safety contract as fetch_fotmob.py: never fan out concurrently with
another browser-page swarm on local Windows) over a team list, then applies
xg_extract.best_team_xg() to each team's captured payload (see xg_extract.py's
docstring for why this is a best-effort key-walk rather than a fixed schema —
no live FotMob session was available to verify the exact JSON shape while
writing this).

Output: .tmp/xg/fotmob_xg.json
  { "<normalised team>": {"xgf": float, "xga": float|None, "n": null,
                          "div": "", "src": "fotmob"} }
Venue split [2026-09-30 correction]: FotMob team-overview payloads DO carry
home/away tables (league-level tableFilterTypes ["all","home","away","xg"]).
The tier-0 plain-HTTP path (fetch_fotmob_api) populates home/away when found;
the Playwright/browser path still writes season-aggregate only.

Two xG granularities, two jobs: matchDetails xG is POST-MATCH only
(pre-match stat blocks are empty — verified live 2026-09-30) so it feeds the
rolling prior/training, never today's card; teams?id= season aggregate feeds
today's card.

[2026-09-24] The write PRESERVES previously-fetched records by default (see
xg_funnel.write_tier_table): a run that matches nothing is a failed run, not a
deletion signal. Before this, one 0-match pass overwrote the artifact with `{}`
and the merged prior silently regressed (live: 181 fotmob records -> 0
fotmob-added on the next build). `--no-preserve` keeps the old destructive
behaviour as an explicit opt-in.

Merge priority in build_xg_table.py: Understat > FotMob > Sofascore > FBref —
FotMob only fills teams Understat's top-5-league coverage misses.

Usage:
    python tools/fetch_fotmob_xg.py --teams "Arsenal,Botafogo,Al Hilal"
    python tools/fetch_fotmob_xg.py --teams-file .tmp/xg/teams_today.txt
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import date as _date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fetch_fotmob import fetch_fotmob_batch, HAS_PLAYWRIGHT  # noqa: E402
from xg_extract import best_team_xg  # noqa: E402

try:
    from xg_funnel import format_tier_write, write_tier_table  # noqa: E402
except ImportError:  # repo root on sys.path instead of tools/
    from tools.xg_funnel import format_tier_write, write_tier_table  # noqa: E402

try:
    from scrape_fixtures import normalise
except ImportError:  # repo root on sys.path instead of tools/
    from tools.scrape_fixtures import normalise

ROOT = Path(__file__).resolve().parent.parent
OUTPUT_PATH = ROOT / ".tmp" / "xg" / "fotmob_xg.json"


def _warn(msg: str) -> None:
    print(f"[fetch-fotmob-xg] WARN: {msg}", file=sys.stderr)


def _payload_names_team(captured: dict, team: str) -> bool:
    """[2026-09-09 — wrong-id guard] Team-id resolution on this box's living
    consent wall collapses every search to ONE featured team id (live probe:
    Arsenal/Manchester City/Real Madrid all resolved to 8456, and every
    capture carried Arsenal's season xG). Feeding that capture to, say,
    "Manchester City" would poison the engine prior with another club's
    number. Accept a capture ONLY when the payload itself names the requested
    team (teamseasonstats.TeamName / teams table TeamName), so a wrong-id
    capture is dropped with a loud WARN instead of being emitted as data."""
    needle = normalise(team)
    if not needle:
        return False
    for parsed in captured.values():
        if not isinstance(parsed, dict):
            continue
        ts = parsed.get("tournamentStats")
        if isinstance(ts, dict):
            name = ts.get("TeamName")
            if isinstance(name, str) and normalise(name) == needle:
                return True
        # teams?id=… payload: league table rows carry {'TeamName': …} too
        table = parsed.get("table")
        if isinstance(table, list):
            for row in table:
                if not isinstance(row, dict):
                    continue
                inner = row.get("data") if isinstance(row.get("data"), dict) else None
                tbl = inner.get("table") if inner and isinstance(inner.get("table"), dict) else None
                if isinstance(tbl, dict):
                    for entry in tbl.values():
                        if not isinstance(entry, dict):
                            continue
                        name = entry.get("TeamName") or (
                            entry.get("team") if isinstance(entry.get("team"), dict) else None
                        )
                        if isinstance(name, str) and normalise(name) == needle:
                            return True
                        if isinstance(entry.get("team"), dict):
                            inner_name = entry["team"].get("TeamName") or entry["team"].get("name")
                            if isinstance(inner_name, str) and normalise(inner_name) == needle:
                                return True
    return False


async def fetch_fotmob_xg_table(
    teams: list[str],
    max_workers: int | None = None,
    date: str | None = None,
    team_leagues: dict[str, str] | None = None,
) -> dict[str, dict]:
    """Fetch + extract xG for every team in `teams`. Teams FotMob has no data
    for, or whose captured payload has no xG-shaped key, are simply absent
    from the result — never fatal, matches every other tier in this pipeline.
    [2026-09-09] A capture whose payload does NOT name the requested team
    (consent-wall wrong-id fallback) is dropped via _payload_names_team.
    [2026-09-10] `date` (YYYYMMDD or ISO) pins the tier-1 matches-payload
    team-id resolver to the fixture card's date; `team_leagues` (team →
    ORACLE league name) fuels the tier-2 league-table resolver — see
    fetch_fotmob.fetch_fotmob_batch.
    [2026-09-30] Tier-0 FIRST: plain-HTTP /api/data/ (fetch_fotmob_api —
    no browser; ids come free from matches?date=). Any transport failure
    falls back to the Playwright path below. Disable with
    ORACLE_FOTMOB_API=off (live-flip confirmation is D1-ONLINE)."""
    import os as _os

    if _os.environ.get("ORACLE_FOTMOB_API", "on").lower() != "off":
        try:
            from fetch_fotmob_api import fetch_fotmob_api_table  # noqa: E402
        except ImportError:
            try:
                from tools.fetch_fotmob_api import fetch_fotmob_api_table  # noqa: E402
            except ImportError:
                fetch_fotmob_api_table = None  # type: ignore[assignment]
        if fetch_fotmob_api_table is not None:
            try:
                ymd = (date or "").replace("-", "")
                if len(ymd) != 8 or not ymd.isdigit():
                    from datetime import datetime as _dt

                    ymd = _dt.now().strftime("%Y%m%d")
                api_table = fetch_fotmob_api_table(teams, ymd)
                if api_table:
                    print(
                        f"[fetch-fotmob-xg] tier-0 plain-HTTP: {len(api_table)}/{len(teams)} teams",
                    )
                    return api_table
            except Exception as exc:  # transport/shape failure — Playwright fallback
                _warn(f"tier-0 plain-HTTP failed ({exc}) — falling back to Playwright")
    if not HAS_PLAYWRIGHT:
        _warn("Playwright not installed — skipping FotMob xG")
        return {}
    if not teams:
        return {}

    raw = await fetch_fotmob_batch(
        teams, max_workers=max_workers, date=date, team_leagues=team_leagues
    )
    table: dict[str, dict] = {}
    for team, captured in raw.items():
        if not isinstance(captured, dict) or not captured:
            continue
        if not _payload_names_team(captured, team):
            _warn(f"capture for {team!r} did not name the team — dropped (wrong-id guard)")
            continue
        xg = best_team_xg(captured)
        if not xg:
            continue
        key = normalise(team)
        if not key:
            continue
        table[key] = {"xgf": xg["xgf"], "xga": xg["xga"], "n": None, "div": "", "src": "fotmob",
                      "fetched_at": _date.today().isoformat()}  # [2026-11-23] staleness stamp
    return table


def main() -> int:
    ap = argparse.ArgumentParser(description="Per-team xG via FotMob (best-effort key-walk).")
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--teams", help="Comma-separated team names")
    group.add_argument("--teams-file", help="Path to a newline-delimited team-name file")
    ap.add_argument("--max-workers", type=int, default=None)
    ap.add_argument(
        "--date",
        default=None,
        help="YYYY-MM-DD fixture-card date — pins the matches-payload team-id "
        "resolver to that day's fixtures (default: FotMob's 'today')",
    )
    ap.add_argument("--out", default=str(OUTPUT_PATH))
    ap.add_argument(
        "--no-preserve",
        action="store_true",
        help="Overwrite the tier artifact with ONLY this run's records. The "
        "default (preserve) unions this run into whatever the file already "
        "holds, because a run that matches nothing is a failed run, not a "
        "deletion signal — unconditional writes here previously wiped 181 "
        "teams' worth of priors with a single 0-match pass (see xg_funnel.py).",
    )
    args = ap.parse_args()

    if args.teams:
        teams = [t.strip() for t in args.teams.split(",") if t.strip()]
        team_leagues: dict[str, str] = {}
    else:
        # TSV form: "team\tleague" per line (written by _maybe_fetch_live_xg
        # since 2026-09-10 so the FotMob tier-2 resolver can harvest league
        # tables). Plain team-per-line files still parse (league "").
        teams, team_leagues = [], {}
        for line in Path(args.teams_file).read_text(encoding="utf-8").splitlines():
            parts = line.split("\t", 1)
            team = parts[0].strip()
            if not team:
                continue
            teams.append(team)
            team_leagues[team] = parts[1].strip() if len(parts) > 1 else ""

    table = asyncio.run(
        fetch_fotmob_xg_table(
            teams,
            max_workers=args.max_workers,
            date=args.date,
            team_leagues=team_leagues,
        )
    )

    out_path = Path(args.out)
    stats = write_tier_table(
        out_path, table, preserve=not args.no_preserve, label="fetch-fotmob-xg"
    )
    print(f"[fetch-fotmob-xg] {len(table)}/{len(teams)} teams matched -> {out_path}")
    print(f"[fetch-fotmob-xg] {format_tier_write(stats)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
