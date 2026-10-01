#!/usr/bin/env python3
"""compute_league_comparison_averages.py — lake-computed league-wide comparison
averages (10-category SportyBet data-coverage audit, final open item, 2026-07-21).

In SportyBet's own H2H(New) view, every fixture's goals/BTTS%/Over-Under%/cards/
corners numbers are shown next to a grey reference bar: the LEAGUE-WIDE season
average for that stat, so a user can see "is this fixture above or below the
league norm." This is REPORT-LEVEL comparison context for a human reading the
report — NOT a new pricing input to the engine (unlike the corners-height/
motivation-trend coefficients activated the same day in 062b3e9).

Zero new scraping needed: this reads the SAME `.tmp/backfill/{season}_{fdco}.csv`
lake (football-data.co.uk format) that compute_league_baselines.py and
compute_referee_cards.py already read — the goals-per-game number here is
REUSED verbatim from compute_league_baselines.compute_baselines() (imported,
not recomputed) so the two JSON artifacts can never silently drift apart on
the same underlying figure. BTTS%/Over2.5%/cards/corners are new per-match
aggregates over the same CSVs (FTHG/FTAG for BTTS/O2.5, HY/AY/HR/AR for cards
— the same columns compute_referee_cards.py already reads — and HC/AC for
corners, verified present in every league/season file in the current lake).

Recency-weighted like compute_league_baselines.py (linear weights, oldest=1..
newest=len), NOT flat like compute_referee_cards.py: BTTS%/O2.5%/cards/corners
are league-wide competitive/tactical trends that drift season-to-season the
same way scoring does (rule changes, VAR-era refereeing shifts, etc.) — a
different kind of quantity than compute_referee_cards.py's individual referee
trait, which that tool's design note 2 argues is more stable and deliberately
NOT recency-weighted. Revisit only with ledger evidence this drifts differently.

Each metric is tolerant-skipped INDEPENDENTLY per season: a season whose CSV is
missing HC/AC (thinner corners coverage, rare in the current lake but not
guaranteed to stay that way) still contributes its goals/BTTS/Over2.5 rates,
sitting out only the corners average for that season, rather than the whole
season being discarded for one missing column.

Output: .tmp/oracle-store/league_comparison_averages.json
  {
    "computedAt": ISO8601,
    "source": ".tmp/backfill",
    "seasonsUsed": ["2021", ..., "2425"],
    "byName": {
      "Premier League": {
        "goalsPerGame": 3.08,
        "bttsPct": 0.542,
        "over25Pct": 0.581,
        "cardsPerGame": 3.64,
        "cornersPerGame": 10.21
      }, ...
    },
    "detail": {"Premier League": {"2425": {"btts_n": 380, "over25_n": 380,
                                            "cards_n": 380, "corners_n": 380}, ...}}
  }

Usage:
    python tools/compute_league_comparison_averages.py            # write JSON
    python tools/compute_league_comparison_averages.py --report   # write + print summary
    python tools/compute_league_comparison_averages.py --dry-run  # print, don't write
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

try:
    import compute_league_baselines as clb
except ImportError:  # repo root on sys.path instead of tools/
    from tools import compute_league_baselines as clb

ROOT = Path(__file__).resolve().parent.parent
BACKFILL_DIR = ROOT / ".tmp" / "backfill"
OUT_PATH = ROOT / ".tmp" / "oracle-store" / "league_comparison_averages.json"

# Metric key -> (csv columns needed, `dict` key stored in the per-league entry).
METRICS = ("btts", "over25", "cards", "corners")


def _read_season_extra(path: Path) -> dict[str, tuple[float, int]]:
    """Return {"btts": (successes, n), "over25": (successes, n),
    "cards": (cards_sum, n), "corners": (corners_sum, n)} for one season CSV.

    BTTS/Over2.5 are derived from FTHG/FTAG (already required to be numeric to
    count a row at all — same tolerant-skip as compute_league_baselines._read_season).
    Cards (HY/AY/HR/AR) and corners (HC/AC) are counted independently — a row
    with valid goals but a blank/non-numeric cards or corners column still
    counts toward BTTS/O2.5 but sits out that specific metric's sum, so one
    thin column never zeroes out an otherwise-usable season."""
    btts_sum = 0.0
    btts_n = 0
    over25_sum = 0.0
    over25_n = 0
    cards_sum = 0.0
    cards_n = 0
    corners_sum = 0.0
    corners_n = 0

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

            btts_sum += 1.0 if (h > 0 and a > 0) else 0.0
            btts_n += 1
            over25_sum += 1.0 if (h + a) > 2.5 else 0.0
            over25_n += 1

            try:
                hy = float((row.get("HY") or "").strip())
                ay = float((row.get("AY") or "").strip())
                hr = float((row.get("HR") or "0").strip() or "0")
                ar = float((row.get("AR") or "0").strip() or "0")
                cards_sum += hy + ay + hr + ar
                cards_n += 1
            except ValueError:
                pass

            try:
                hc = float((row.get("HC") or "").strip())
                ac = float((row.get("AC") or "").strip())
                corners_sum += hc + ac
                corners_n += 1
            except ValueError:
                pass

    return {
        "btts": (btts_sum, btts_n),
        "over25": (over25_sum, over25_n),
        "cards": (cards_sum, cards_n),
        "corners": (corners_sum, corners_n),
    }


def compute_comparison_averages(
    backfill_dir: Path, seasons: int = 5
) -> tuple[dict[str, dict], dict[str, dict], list[str]]:
    """Compute recency-weighted league-wide BTTS%/Over2.5%/cards-per-game/
    corners-per-game, plus goalsPerGame reused verbatim from
    compute_league_baselines.compute_baselines(). Returns
    (by_name, detail, seasons_used_global)."""
    goals_by_name, _hfa, _goals_detail, _goals_seasons = clb.compute_baselines(
        backfill_dir, seasons
    )

    if not backfill_dir.is_dir():
        return {}, {}, []

    per_season: dict[str, dict[str, Path]] = defaultdict(dict)
    for path in sorted(backfill_dir.glob("*.csv")):
        fdco = clb._fdco_from_filename(path.name)
        season = clb._season_from_filename(path.name)
        if fdco not in clb.FDCO_TO_NAME or not season:
            continue
        per_season[fdco][season] = path

    by_name: dict[str, dict] = {}
    detail: dict[str, dict] = {}
    seasons_used_global: set[str] = set()

    for fdco, season_map in per_season.items():
        league = clb.FDCO_TO_NAME[fdco]
        recent = sorted(season_map.keys())[-seasons:]
        seasons_used_global.update(recent)
        weights = list(range(1, len(recent) + 1))

        season_stats = {s: _read_season_extra(season_map[s]) for s in recent}

        def weighted_rate(metric: str) -> Optional[float]:
            num = 0.0
            den = 0.0
            for s, w in zip(recent, weights):
                total, n = season_stats[s][metric]
                if n <= 0:
                    continue
                num += (total / n) * w
                den += w
            return round(num / den, 3) if den > 0 else None

        entry: dict[str, float] = {}
        if league in goals_by_name:
            entry["goalsPerGame"] = goals_by_name[league]
        btts = weighted_rate("btts")
        if btts is not None:
            entry["bttsPct"] = btts
        over25 = weighted_rate("over25")
        if over25 is not None:
            entry["over25Pct"] = over25
        cards = weighted_rate("cards")
        if cards is not None:
            entry["cardsPerGame"] = cards
        corners = weighted_rate("corners")
        if corners is not None:
            entry["cornersPerGame"] = corners

        if entry:
            by_name[league] = entry

        detail[league] = {
            s: {f"{metric}_n": season_stats[s][metric][1] for metric in METRICS}
            for s in recent
        }

    return by_name, detail, sorted(seasons_used_global)


def build_report(by_name: dict[str, dict]) -> list[str]:
    lines = ["[league-comparison] season-average reference bars per league:"]
    for league in sorted(by_name):
        e = by_name[league]
        goals = e.get("goalsPerGame")
        btts = e.get("bttsPct")
        over25 = e.get("over25Pct")
        cards = e.get("cardsPerGame")
        corners = e.get("cornersPerGame")
        lines.append(
            f"  {league:<24} "
            f"goals={goals if goals is not None else '?':<6} "
            f"btts={f'{btts:.1%}' if btts is not None else '?':<7} "
            f"o2.5={f'{over25:.1%}' if over25 is not None else '?':<7} "
            f"cards={cards if cards is not None else '?':<6} "
            f"corners={corners if corners is not None else '?'}"
        )
    return lines


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Compute lake league-wide BTTS/O2.5/cards/corners comparison averages"
    )
    parser.add_argument(
        "--seasons", type=int, default=5, help="most-recent N seasons per league (default 5)"
    )
    parser.add_argument(
        "--report", action="store_true", help="print the per-league summary"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="print without writing the JSON"
    )
    args = parser.parse_args()

    by_name, detail, seasons_used = compute_comparison_averages(BACKFILL_DIR, args.seasons)
    if not by_name:
        print(f"[league-comparison] ERROR: no usable CSVs in {BACKFILL_DIR}", file=sys.stderr)
        sys.exit(1)

    print(f"[league-comparison] {len(by_name)} leagues, seasons={seasons_used}")
    if args.report:
        for line in build_report(by_name):
            print(line)

    if args.dry_run:
        print("[league-comparison] Dry run — nothing written.")
        return

    payload = {
        "computedAt": datetime.now(tz=timezone.utc).isoformat(),
        "source": str(BACKFILL_DIR.relative_to(ROOT)),
        "seasonsUsed": seasons_used,
        "byName": by_name,
        "detail": detail,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"[league-comparison] -> {OUT_PATH}  ({len(by_name)} leagues)")


if __name__ == "__main__":
    main()
