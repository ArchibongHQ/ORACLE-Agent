#!/usr/bin/env python3
"""compute_league_baselines.py — lake-computed league goal baselines (audit P0-2).

Replaces the hand-verified static `V3_LEAGUE_BASELINES` table in
`packages/engine/src/goalsV3/lambda.ts` with values computed from the historical
results lake (`.tmp/backfill/{season}_{fdco}.csv`, football-data.co.uk format,
FTHG/FTAG columns). The static table drifts stale (the audit caught EPL at 2.85
static vs 3.28 in 23/24, 2.93 in 24/25); computing from the lake keeps `L`
current and, once wired, lets it refresh on a cron instead of by manual audit.

Output: .tmp/oracle-store/league_baselines.json
  {
    "computedAt": ISO8601,
    "source": ".tmp/backfill",
    "seasonsUsed": ["2021", ..., "2425"],   # most-recent `--seasons` per league
    "byName":   {"Premier League": 3.08, ...},   # recency-weighted goals/game
    "byLeagueId": {"sr:tournament:17": 2.98, ...},  # same figures, keyed by id
    "detail":   {"Premier League": {"2425": {"gpg": 3.03, "matches": 380}, ...}}
  }

This tool is pure data production — it does NOT change any live pricing. Wiring
its output into the engine (behind a default-off flag, static table as fallback)
is a separate step. Run with --report to see the staleness diff vs the current
static table.

Usage:
    python tools/compute_league_baselines.py            # write JSON
    python tools/compute_league_baselines.py --report   # write + print diff
    python tools/compute_league_baselines.py --dry-run   # print, don't write

WHY `byLeagueId` IS USUALLY EMPTY (read before "adding" a league to it)
    ``byName`` is keyed by DISPLAY NAME, and the sidecar reuses league names
    across countries. On the 2026-10-02 golden slate ``"Championship"`` resolves
    to two unrelated Sportradar tournament ids (Northern Ireland, Indonesia) and
    a name-keyed lookup therefore prices those fixtures with the English second
    tier's figure. `leagueId` is the correct key: 224/224 events carry it, 97
    distinct values, zero name collisions.

    Populating `byLeagueId` needs a mapping from a lake league (a
    football-data.co.uk div code: E0, SP1, B1, …) to a Sportradar tournament id.
    THE LAKE CSVs DO NOT CARRY THAT ID — they are 120-column football-data.co.uk
    result files keyed by filename — and the only name→id map in the repo is
    itself name-keyed (`.tmp/feeds/league_cache.json`, "first name wins"), i.e.
    built on exactly the ambiguity being fixed. So the tool emits an empty
    `byLeagueId` and says why, rather than shipping a table that looks verified
    and is not.

    To populate it honestly, supply a VERIFIED id map — one human-checked entry
    per league, e.g. ``{"E0": "sr:tournament:17"}`` — with ``--league-id-map``.
    The tool then keys that league's own computed figure by that id, and every
    entry it emits is traceable to one lake CSV and one verified id.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKFILL_DIR = ROOT / ".tmp" / "backfill"
OUT_PATH = ROOT / ".tmp" / "oracle-store" / "league_baselines.json"

# football-data.co.uk Div code -> the engine's canonical league name
# (must match V3_LEAGUE_BASELINES / LEAGUE_PARAMS keys in the TS engine).
FDCO_TO_NAME: dict[str, str] = {
    "E0":  "Premier League",
    "E1":  "Championship",
    "SP1": "La Liga",
    "D1":  "Bundesliga",
    "I1":  "Serie A",
    "F1":  "Ligue 1",
    "N1":  "Eredivisie",
    "P1":  "Primeira Liga",
    "SC0": "Scottish Premiership",
    "B1":  "Belgian Pro League",
}

# Mirror of goalsV3/lambda.ts V3_LEAGUE_BASELINES — for the --report diff ONLY;
# not authoritative. Keep loosely in sync; the report tolerates missing keys.
STATIC_REFERENCE: dict[str, float] = {
    "Premier League": 2.85,
    "Bundesliga": 3.15,
    "La Liga": 2.65,
    "Serie A": 2.6,
    "Ligue 1": 2.96,
    "Eredivisie": 3.2,
    "Championship": 2.55,
}


def _season_from_filename(name: str) -> str:
    """'2425_E0.csv' -> '2425'."""
    return name.split("_", 1)[0]


def _fdco_from_filename(name: str) -> str:
    """'2425_E0.csv' -> 'E0'."""
    stem = name.rsplit(".", 1)[0]
    return stem.split("_", 1)[1] if "_" in stem else ""


def _read_season(path: Path) -> tuple[float, float, int]:
    """Return (home_goals_per_game, away_goals_per_game, matches) for one season
    CSV, skipping rows with a blank/non-numeric FTHG or FTAG (postponed/void)."""
    home_goals = 0.0
    away_goals = 0.0
    matches = 0
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            fthg = (row.get("FTHG") or "").strip()
            ftag = (row.get("FTAG") or "").strip()
            if not fthg or not ftag:
                continue
            try:
                h = float(fthg)
                a = float(ftag)
            except ValueError:
                continue
            home_goals += h
            away_goals += a
            matches += 1
    if not matches:
        return 0.0, 0.0, 0
    return home_goals / matches, away_goals / matches, matches


def season_gpg(path: Path) -> tuple[float, int]:
    """Return (total_goals_per_game, matches) for one season CSV."""
    home, away, matches = _read_season(path)
    return (home + away), matches


# HFA is applied in lambda.ts as λH *= m, λA /= m from a symmetric baseline, so
# the observed home/away goal ratio ≈ m². Fit m = sqrt(home_gpg / away_gpg),
# clamped to a sane band (a data glitch or a tiny sample must not produce an
# absurd multiplier). 1.0 = no home edge; 1.30 is already an extreme HFA league.
HFA_MIN = 1.0
HFA_MAX = 1.30


def compute_baselines(
    backfill_dir: Path, seasons: int = 5
) -> tuple[dict[str, float], dict[str, float], dict[str, dict], list[str]]:
    """Compute recency-weighted goals-per-game AND per-league HFA from a backfill
    dir.

    For each league, uses the most-recent `seasons` seasons available and takes a
    linear recency-weighted mean (most recent season weighted highest). Baseline
    L = weighted total goals/game; HFA = sqrt(weighted home gpg / weighted away
    gpg), clamped to [HFA_MIN, HFA_MAX]. Returns
    (by_name, hfa_by_name, detail, seasons_used_global)."""
    # (fdco, season) -> (home_gpg, away_gpg, matches)
    per_season: dict[str, dict[str, tuple[float, float, int]]] = defaultdict(dict)
    if not backfill_dir.is_dir():
        return {}, {}, {}, []

    for path in sorted(backfill_dir.glob("*.csv")):
        fdco = _fdco_from_filename(path.name)
        season = _season_from_filename(path.name)
        if fdco not in FDCO_TO_NAME or not season:
            continue
        home, away, matches = _read_season(path)
        if matches:
            per_season[fdco][season] = (home, away, matches)

    by_name: dict[str, float] = {}
    hfa_by_name: dict[str, float] = {}
    detail: dict[str, dict] = {}
    seasons_used_global: set[str] = set()

    for fdco, season_map in per_season.items():
        name = FDCO_TO_NAME[fdco]
        recent = sorted(season_map.keys())[-seasons:]
        seasons_used_global.update(recent)
        # linear recency weights: oldest of the window = 1 ... newest = len
        weights = list(range(1, len(recent) + 1))
        wsum = sum(weights)
        home_w = sum(season_map[s][0] * w for s, w in zip(recent, weights)) / wsum
        away_w = sum(season_map[s][1] * w for s, w in zip(recent, weights)) / wsum
        by_name[name] = round(home_w + away_w, 3)
        hfa = (home_w / away_w) ** 0.5 if away_w > 0 else HFA_MIN
        hfa_by_name[name] = round(min(HFA_MAX, max(HFA_MIN, hfa)), 3)
        detail[name] = {
            s: {
                "gpg": round(season_map[s][0] + season_map[s][1], 3),
                "home_gpg": round(season_map[s][0], 3),
                "away_gpg": round(season_map[s][1], 3),
                "matches": season_map[s][2],
            }
            for s in recent
        }

    return by_name, hfa_by_name, detail, sorted(seasons_used_global)


def build_by_league_id(
    by_name: dict[str, float], league_id_map: dict[str, str]
) -> tuple[dict[str, float], list[str]]:
    """Key the computed figures by Sportradar tournament id. Returns
    ``(by_league_id, warnings)``.

    ``league_id_map`` maps a lake league's FDCO div code (``"E0"``) to a
    VERIFIED tournament id (``"sr:tournament:17"``). Only entries the caller has
    verified are used: this function never invents an id, never guesses one from a
    league NAME (that is the collision this table exists to remove), and never
    reuses an id already claimed by another league. An id claimed twice is a
    contradiction in the map and is dropped with a warning rather than resolved
    in favour of either league — a table with one league's figure filed under
    another league's id is worse than a missing entry, because it is wrong
    invisibly.

    Warnings are returned rather than printed so ``main`` decides where they go,
    and so a caller that only wants the table is not forced to have stdout.
    """
    # Duplicates are counted UP FRONT, not detected while emitting, because the
    # rule is that NEITHER league is emitted: detecting mid-loop would leave the
    # first claim standing, which is exactly the "filed under the wrong id"
    # outcome this function refuses to produce.
    claims: dict[str, list[str]] = {}
    for fdco in (league_id_map or {}):
        league_id = str((league_id_map or {}).get(fdco) or "").strip()
        if league_id:
            claims.setdefault(league_id, []).append(fdco)

    by_id: dict[str, float] = {}
    warnings: list[str] = []
    warned_ids: set[str] = set()
    for fdco, raw_id in (league_id_map or {}).items():
        league_id = str(raw_id or "").strip()
        if not league_id:
            warnings.append(f"{fdco}: empty tournament id, skipped")
            continue
        name = FDCO_TO_NAME.get(fdco)
        if name is None:
            warnings.append(f"{fdco}: not a lake league (no FDCO_TO_NAME entry), skipped")
            continue
        if name not in by_name:
            warnings.append(f"{fdco} ({name}): no lake CSV produced a baseline, skipped")
            continue
        if len(claims[league_id]) > 1:
            # One warning per contested id, not one per claim: the operator has to
            # fix ONE map entry, and a log that says the same thing twice reads
            # as two separate problems.
            if league_id not in warned_ids:
                warned_ids.add(league_id)
                warnings.append(
                    f"{league_id}: claimed by {', '.join(sorted(claims[league_id]))}; "
                    f"no entry emitted for any of them (an id cannot mean two leagues)"
                )
            continue
        by_id[league_id] = by_name[name]
    return by_id, warnings


def build_report(by_name: dict[str, float], hfa_by_name: dict[str, float]) -> list[str]:
    """Lines comparing computed baselines to the static reference table, plus the
    fitted per-league HFA multiplier (static global default is 1.10)."""
    lines = ["[baselines] computed vs static (goals/game) + fitted HFA:"]
    for name in sorted(by_name):
        computed = by_name[name]
        hfa = hfa_by_name.get(name, HFA_MIN)
        static = STATIC_REFERENCE.get(name)
        if static is None:
            lines.append(f"  {name:<24} {computed:>5.2f}  (no static entry)   hfa={hfa:.3f}")
        else:
            delta = computed - static
            flag = "  <-- STALE" if abs(delta) >= 0.10 else ""
            lines.append(
                f"  {name:<24} {computed:>5.2f}  static={static:>4.2f}  "
                f"d={delta:+.2f}   hfa={hfa:.3f}{flag}"
            )
    return lines


def main() -> None:
    parser = argparse.ArgumentParser(description="Compute lake league baselines")
    parser.add_argument("--seasons", type=int, default=5,
                        help="most-recent N seasons per league (default 5)")
    parser.add_argument("--report", action="store_true",
                        help="print the staleness diff vs the static table")
    parser.add_argument("--dry-run", action="store_true",
                        help="print without writing the JSON")
    parser.add_argument("--league-id-map", type=Path, default=None,
                        help="JSON file of VERIFIED lake-league -> tournament-id pairs, "
                             'e.g. {"E0": "sr:tournament:17"}. Populates byLeagueId. '
                             "Omitted, byLeagueId is emitted empty (see module docstring).")
    args = parser.parse_args()

    by_name, hfa_by_name, detail, seasons_used = compute_baselines(BACKFILL_DIR, args.seasons)
    if not by_name:
        print(f"[baselines] ERROR: no usable CSVs in {BACKFILL_DIR}", file=sys.stderr)
        sys.exit(1)

    league_id_map: dict[str, str] = {}
    if args.league_id_map:
        try:
            raw = json.loads(args.league_id_map.read_text(encoding="utf-8"))
        except (OSError, ValueError) as err:
            print(f"[baselines] ERROR: --league-id-map unreadable: {err}", file=sys.stderr)
            sys.exit(1)
        if not isinstance(raw, dict):
            print("[baselines] ERROR: --league-id-map must be a JSON object", file=sys.stderr)
            sys.exit(1)
        league_id_map = raw

    by_league_id, id_warnings = build_by_league_id(by_name, league_id_map)
    for line in id_warnings:
        print(f"[baselines] WARN {line}", file=sys.stderr)

    print(f"[baselines] {len(by_name)} leagues, seasons={seasons_used}")
    if by_league_id:
        print(f"[baselines] byLeagueId: {len(by_league_id)} verified tournament ids")
    else:
        # Said out loud, every run, because an empty table is a legitimate state
        # and a silent one is indistinguishable from "we looked and there was
        # nothing to find". The reason is in the module docstring.
        print("[baselines] byLeagueId: EMPTY — the lake CSVs carry no tournament id and "
              "no verified id map was supplied (--league-id-map). Consumers fall back "
              "to the global league prior rather than a name lookup.")
    if args.report:
        for line in build_report(by_name, hfa_by_name):
            print(line)

    if args.dry_run:
        print("[baselines] Dry run — nothing written.")
        return

    payload = {
        "computedAt": datetime.now(tz=timezone.utc).isoformat(),
        "source": str(BACKFILL_DIR.relative_to(ROOT)),
        "seasonsUsed": seasons_used,
        "byName": by_name,
        # Empty unless a verified id map was supplied; see the module docstring
        # for why it is never derived from league names.
        "byLeagueId": by_league_id,
        "hfaByName": hfa_by_name,
        "detail": detail,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"[baselines] -> {OUT_PATH}  ({len(by_name)} leagues, "
          f"{len(by_league_id)} keyed by leagueId)")


if __name__ == "__main__":
    main()
