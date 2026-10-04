"""ORACLE hygiene monolith (v4.1 Phase 1).

Single place for MD outlier trimming, null census, and feed-anomaly flags.
Every consumer (lambda ensemble, venue splits, recent rates, half splits,
signals) must go through here so freak games cannot leak back in via one
code path.

Rules (from 2026-09-29 exercise + settlement 21W/15L):
- Exclude >=12-total MD games from ALL MD-derived rates (only that game).
- Flag >=8-total games, and >=8 within 3 days of TODAY (recent-cluster).
- Outlier-affected fixture = any >=12, or any >=8 within 3 days.
  Affected fixtures require corr >= 6 to ship (was >=4; settlement showed
  7/12 flagged lost at >=4).
- Null census reported per fixture; pooled rates need n>=2 per side.
- Anomaly flags: season avg_scored > 5.0 (total-not-average), SOT avg > 8.0
  per team (implausible sustained average), pooled n==1 (thin).
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

EXCLUDE_TOTAL = 12
FLAG_TOTAL = 8

SEASON_AVG_FLAG = 5.0
SOT_FLAG = 8.0


def game_total(g: dict) -> float | None:
    try:
        gf = float(g.get("gf"))
        ga = float(g.get("ga"))
        return gf + ga
    except (TypeError, ValueError):
        return None


def _parse_md_date(s: str | None) -> datetime | None:
    if not s:
        return None
    for fmt in ("%d/%m/%y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(s).strip(), fmt)
        except ValueError:
            continue
    return None


def split_md(games: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    """Return (retained, excluded_ge12, flagged_ge8)."""
    retained, excluded, flagged = [], [], []
    for g in games or []:
        t = game_total(g)
        if t is None:
            retained.append(g)
            continue
        if t >= EXCLUDE_TOTAL:
            excluded.append(g)
        else:
            retained.append(g)
            if t >= FLAG_TOTAL:
                flagged.append(g)
    return retained, excluded, flagged


def fixture_trim(recent_md: dict) -> dict:
    """Trim both sides; return retained/excluded/flagged per side + fixture flag."""
    out: dict[str, Any] = {"home": [], "away": [], "excluded": [], "flagged": [],
                           "affected": False, "affected_reason": None}
    for side in ("home", "away"):
        ret, exc, flag = split_md((recent_md or {}).get(side) or [])
        out[side] = ret
        out["excluded"].extend({"side": side, **g} for g in exc)
        out["flagged"].extend({"side": side, **g} for g in flag)
    # recent-cluster: >=2 flagged games with the latest within 3 days of
    # another (a lone >=8 game is flagged, not cluster-affecting — otherwise
    # a single-game self-comparison always clusters).
    dates = sorted(d for d in
                   (_parse_md_date(g.get("date")) for g in out["flagged"]) if d)
    recent_cluster = any((b - a).days <= 3 for a, b in zip(dates, dates[1:]))
    if out["excluded"]:
        out["affected"] = True
        out["affected_reason"] = f"{len(out['excluded'])} game(s) >= {EXCLUDE_TOTAL} excluded"
    elif recent_cluster:
        out["affected"] = True
        out["affected_reason"] = f"{len(out['flagged'])} game(s) >= {FLAG_TOTAL} in 3-day cluster"
    elif out["flagged"]:
        out["affected"] = False
        out["affected_reason"] = f"{len(out['flagged'])} game(s) >= {FLAG_TOTAL} (no cluster)"
    return out


def null_census(ev: dict) -> dict:
    """Per-fixture null inventory. Never synthesized; reported, not filled."""
    stats = ev.get("stats") or {}
    xg = ev.get("xg") or stats.get("xg") or {}
    avail = ev.get("availability") or stats.get("availability") or {}
    lineup = stats.get("lineup") or {}
    rmd = stats.get("recentMatchDetails") or {}
    ht_null, ht_total = 0, 0
    for side in ("home", "away"):
        for g in rmd.get(side) or []:
            ht_total += 1
            if g.get("htGf") is None or g.get("htGa") is None:
                ht_null += 1
    try:
        lineup_n = int((lineup.get("home") or {}).get("count") or 0) + int(
            (lineup.get("away") or {}).get("count") or 0)
    except (TypeError, ValueError):
        lineup_n = 0
    ou = stats.get("overunder") or {}
    return {
        "xg_null": (xg.get("home") is None and xg.get("away") is None),
        "availability_null": (avail.get("home") is None and avail.get("away") is None),
        "lineup_empty": lineup_n == 0,
        "ht_null_games": ht_null,
        "ht_total_games": ht_total,
        "ou_empty": not bool(ou.get("home") or ou.get("away")),
        "md_empty": not bool(rmd.get("home") or rmd.get("away")),
    }


def anomaly_flags(ev: dict) -> list[str]:
    """Feed-plausibility flags. Flags cap evidence; they never invent data."""
    stats = ev.get("stats") or {}
    flags: list[str] = []
    gb = stats.get("goals") or {}
    for side in ("home", "away"):
        v = gb.get(side) or {}
        try:
            if v.get("avg_scored") is not None and float(v["avg_scored"]) > SEASON_AVG_FLAG:
                flags.append(f"season-{side}-avg_scored={v['avg_scored']} implausible (likely total)")
        except (TypeError, ValueError):
            pass
    pv = stats.get("possessionValue") or {}
    for side in ("home", "away"):
        try:
            s = (pv.get(side) or {}).get("shots_on_target_avg")
            if s is not None and float(s) > SOT_FLAG:
                flags.append(f"SOT-{side}={s} implausible sustained average (half-credit only)")
        except (TypeError, ValueError):
            pass
    sc = stats.get("scoringConceding") or {}
    for side in ("home", "away"):
        m = (sc.get(side) or {}).get("matches")
        try:
            if m is not None and int(m) <= 1 and sc.get(side):
                flags.append(f"venue-{side}-n={m} thin (pooled rate not countable)")
        except (TypeError, ValueError):
            pass
    return flags


def min_corr_for_fixture(trim: dict, xg_null: bool, market: str) -> int:
    """v4.1 shipping floor per fixture/market (settlement-hardened).

    Base Tier A = 5. Outlier-affected = 6. Null-xG tails are blocked
    outright (not surcharged).
    """
    if xg_null and market in ("Over 3.5", "Over 4.5", "TOTAL GOALS OVER 3.5",
                              "TOTAL GOALS OVER 4.5"):
        return 99  # blocked
    if trim.get("affected"):
        return 6
    return 5
