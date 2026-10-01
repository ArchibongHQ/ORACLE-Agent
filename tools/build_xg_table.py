"""build_xg_table.py — aggregate Understat per-match xG CSVs into a rolling
team-strength prior, keyed by normalised team name.

Reads the .tmp/xg/{div}_{season}.csv files written by fetch_xg.py and, for each
team, averages xG-for / xG-against over its most recent N matches (current season
first, prior seasons as fallback). The result is a forward-looking *strength
prior* — NOT a per-fixture xG projection — consumed at fixture-selection time by
packages/runtime/src/selectFixtures.ts (via the SportyBet sidecar xg block).

Primary coverage = Understat's top-5 leagues (EPL, La Liga, Bundesliga, Serie A,
Ligue 1) at per-match granularity with a true xG-against. FBref season-aggregate
xG (.tmp/fbref/team_season_stats.csv, written by fetch_fbref.py) is merged in as a
medium-confidence fallback to extend coverage to the World Cup, Brazilian Série
A/B and any other FBref-xG league. Understat wins on key collisions (per-match >
season mean). Teams in neither source are absent; the TS scorer then falls back to
the sidecar goals-average proxy.

Output: .tmp/xg/team_xg_table.json
  { "<normalised team>": { "xgf": float, "xga": float, "n": int,
                           "div": str, "src": "understat"|"fbref",
                           "xga_src": "estimated" | absent (real team xGA),
                           "home": {"xgf": float, "xga": float, "n": int} | absent,
                           "away": {"xgf": float, "xga": float, "n": int} | absent } }

Sources without a team-conceded figure (FBref player aggregate, some FotMob/
Sofascore records) get a league-mean estimated xga tagged "xga_src":
"estimated" (all-markets-analysis-prompt-v3 §0.3) — consumers downgrade
confidence on the tag instead of treating the pair as fully empirical.

goals-market-analysis-prompt-v3 gap-closure: "home"/"away" are the SAME team's
xG conditioned on playing at that venue only (Understat per-match rows already
carry venue; this was previously discarded when folding into the season
aggregate above). A fixture consumer should read the home team's "home" block
and the away team's "away" block — a strictly better prior than the season
aggregate when the team has enough venue-tagged matches. Absent when a team has
zero matches at that venue in the cached window (never a discard signal on its
own — the season aggregate above still applies). FBref-sourced records never
carry a venue split (season aggregate only).

Fail-open: if no .tmp/xg/*.csv exist, writes an empty table and exits 0.

Usage:
    python tools/build_xg_table.py             # default N=8, all cached CSVs
    python tools/build_xg_table.py --window 10 # last 10 matches per team
    python tools/build_xg_table.py --dry-run   # print counts without writing
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Optional

# Reuse the shared team-name normaliser (do not add a second one).
try:
    from scrape_fixtures import normalise
except ImportError:  # repo root on sys.path instead of tools/
    from tools.scrape_fixtures import normalise

XG_DIR = Path(".tmp/xg")
FBREF_CSV = Path(".tmp/fbref/team_season_stats.csv")
OUTPUT_PATH = XG_DIR / "team_xg_table.json"
DEFAULT_WINDOW = 8

# football-data.co.uk div code → display league (matches fetch_xg.LEAGUE_MAP values)
_DIV_CODES = {"E0", "SP1", "D1", "I1", "F1"}


def _load_rows(csv_path: Path) -> list[dict]:
    """Read one fetch_xg.py CSV. Malformed rows are skipped, never fatal."""
    rows: list[dict] = []
    try:
        with csv_path.open(encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                try:
                    rows.append(
                        {
                            "date": r["date"],
                            "home": r["home"],
                            "away": r["away"],
                            "xg_home": float(r["xg_home"]),
                            "xg_away": float(r["xg_away"]),
                        }
                    )
                except (KeyError, ValueError, TypeError):
                    continue
    except OSError as exc:
        print(f"[xg-table] WARN: cannot read {csv_path.name}: {exc}", file=sys.stderr)
    return rows


def _div_of(csv_path: Path) -> str:
    """E0_2324.csv → 'E0' (the div code prefix), else '' if unrecognised."""
    code = csv_path.stem.split("_", 1)[0]
    return code if code in _DIV_CODES else ""


def build_table(window: int) -> dict[str, dict]:
    """Aggregate all cached CSVs into a per-team rolling xGF/xGA table.

    Each team's matches are collected across every CSV, sorted most-recent-first
    by date, and the latest `window` matches averaged. Team venue (home/away)
    selects which xG column is "for" vs "against".
    """
    csv_paths = sorted(XG_DIR.glob("*.csv"))
    if not csv_paths:
        return {}

    # team key → { "div": str, "matches": [(date, xgf, xga)],
    #              "home_matches": [...], "away_matches": [...] }
    acc: dict[str, dict] = {}

    def _record(team_raw: str, div: str, date: str, xgf: float, xga: float, venue: str) -> None:
        key = normalise(team_raw)
        if not key:
            return
        slot = acc.setdefault(
            key, {"div": div, "matches": [], "home_matches": [], "away_matches": []}
        )
        slot["matches"].append((date, xgf, xga))
        slot[f"{venue}_matches"].append((date, xgf, xga))

    for path in csv_paths:
        div = _div_of(path)
        if not div:
            continue
        for m in _load_rows(path):
            # Home perspective: xg_home for, xg_away against; away is the mirror.
            _record(m["home"], div, m["date"], m["xg_home"], m["xg_away"], "home")
            _record(m["away"], div, m["date"], m["xg_away"], m["xg_home"], "away")

    def _avg(matches: list[tuple[str, float, float]]) -> Optional[dict]:
        if not matches:
            return None
        recent = sorted(matches, key=lambda t: t[0], reverse=True)[:window]
        n = len(recent)
        return {
            "xgf": round(sum(t[1] for t in recent) / n, 4),
            "xga": round(sum(t[2] for t in recent) / n, 4),
            "n": n,
        }

    table: dict[str, dict] = {}
    for key, slot in acc.items():
        season = _avg(slot["matches"])
        if not season:
            continue
        rec = {**season, "div": slot["div"], "src": "understat"}
        home_split = _avg(slot["home_matches"])
        away_split = _avg(slot["away_matches"])
        if home_split:
            rec["home"] = home_split
        if away_split:
            rec["away"] = away_split
        table[key] = rec
    return table


def _load_fbref_xg() -> dict[str, dict]:
    """Season-aggregate FBref xG as a medium-confidence fallback prior.

    fetch_fbref.py emits per-team-season totals including team xG (StatsBomb model)
    where FBref publishes it. We derive a per-match xGF = xg / matches-played
    (approximated as minutes/990 ≈ 11 players × 90 min). The player aggregate has
    no team-conceded figure, so xga is left None — the TS override then uses xGF
    only at medium confidence. Most-recent season per team wins.

    PR-25 item 4: fetch_fbref.py's aggregate CSV also carries npxg (non-penalty
    xG — a truer open-play scoring-threat signal, since penalties are a discrete,
    taker-dependent event npxG deliberately strips out) and xag (expected-assisted-
    goals — a team creativity signal, independent of finishing quality) per
    team-season. Both are DISTINCT from xgf, not a replacement for it, so they're
    surfaced as their own optional per-match rate fields (npxgf/xagf) rather than
    folded into xgf. Same matches-played denominator as xgf; absent (not zero)
    when the source row has no xG coverage at all (fetch_fbref.py leaves npxg/xag
    blank in that case too).

    Returns: { "<normalised team>": {"xgf": float, "xga": None, "n": int,
                                     "div": str, "src": "fbref",
                                     "npxgf": float | absent, "xagf": float | absent} }
    """
    if not FBREF_CSV.exists():
        return {}
    # team key → (season, record); keep the latest season seen per team
    best: dict[str, tuple[str, dict]] = {}
    try:
        with FBREF_CSV.open(encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                xg_raw = (r.get("xg") or "").strip()
                if not xg_raw:
                    continue  # league without StatsBomb xG coverage
                try:
                    xg = float(xg_raw)
                    minutes = float(r.get("minutes") or "0")
                except (ValueError, TypeError):
                    continue
                matches = minutes / 990.0  # 11 outfield-equivalent × 90
                if matches < 1.0:
                    continue
                key = normalise(r.get("squad") or "")
                if not key:
                    continue
                season = (r.get("season") or "").strip()
                rec = {
                    "xgf": round(xg / matches, 4),
                    "xga": None,
                    "n": int(round(matches)),
                    "div": (r.get("fdco_league") or "").strip(),
                    "src": "fbref",
                }
                npxg_raw = (r.get("npxg") or "").strip()
                if npxg_raw:
                    try:
                        rec["npxgf"] = round(float(npxg_raw) / matches, 4)
                    except (ValueError, TypeError):
                        pass
                xag_raw = (r.get("xag") or "").strip()
                if xag_raw:
                    try:
                        rec["xagf"] = round(float(xag_raw) / matches, 4)
                    except (ValueError, TypeError):
                        pass
                prev = best.get(key)
                if prev is None or season > prev[0]:
                    best[key] = (season, rec)
    except OSError as exc:
        print(f"[xg-table] WARN: cannot read {FBREF_CSV}: {exc}", file=sys.stderr)
        return {}
    return {k: rec for k, (_, rec) in best.items()}


def _estimate_missing_xga(table: dict[str, dict]) -> int:
    """all-markets-analysis-prompt-v3 §0.3 gap-closure: fill a missing team-
    conceded figure (FBref player-aggregate and some FotMob/Sofascore records
    carry xgf only) with a league-scaled estimate, so the TS override sees a
    full xGF/xGA pair at reduced confidence instead of degrading to the raw
    goals-average path and eating the harsher no-xG penalty.

    Estimator, in preference order: (1) mean real xga across same-div teams in
    this table; (2) global mean real xga; (3) 1.30 absolute fallback (cross-
    league mean goals conceded per team-match). Records are tagged
    "xga_src": "estimated" — the TS consumer (buildStatsOverride) and the v3
    completeness scorer downgrade confidence on that tag; real-xga records
    carry no tag. Returns the number of records filled."""
    div_sums: dict[str, list[float]] = {}
    global_vals: list[float] = []
    for rec in table.values():
        xga = rec.get("xga")
        if isinstance(xga, (int, float)):
            global_vals.append(float(xga))
            div = rec.get("div") or ""
            if div:
                div_sums.setdefault(div, []).append(float(xga))

    global_mean = round(sum(global_vals) / len(global_vals), 4) if global_vals else 1.30
    filled = 0
    for rec in table.values():
        if rec.get("xga") is not None:
            continue
        div_vals = div_sums.get(rec.get("div") or "")
        rec["xga"] = round(sum(div_vals) / len(div_vals), 4) if div_vals else global_mean
        rec["xga_src"] = "estimated"
        filled += 1
    return filled


def _load_json_xg_table(path: Path) -> dict[str, dict]:
    """Load a fetch_fotmob_xg.py / fetch_sofascore.py --xg-teams output file
    (same per-team {xgf, xga, n, div, src} shape). Missing/corrupt file →
    empty dict, never fatal — these tiers are optional gap-fillers."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build rolling team-xG prior table (Understat > FotMob > Sofascore > FBref)"
    )
    parser.add_argument("--window", type=int, default=DEFAULT_WINDOW,
                        help=f"matches per team to average (default {DEFAULT_WINDOW})")
    parser.add_argument("--dry-run", action="store_true",
                        help="print counts without writing the table")
    parser.add_argument("--proxy-stats", default=None,
                        help="optional JSON list of {team, venue, gf, ga, opp_gf, opp_ga} "
                        "per-match goals averages feeding the goals_proxy final tier")
    parser.add_argument("--proxy-r2-floor", type=float, default=0.30,
                        help="min coeffs R² (both venues) for the goals_proxy tier to run; "
                        "below the floor the tier is skipped so a weak proxy can never "
                        "silently influence pricing (audit F-H)")
    args = parser.parse_args()

    table = build_table(max(1, args.window))
    understat_n = len(table)

    # goals-market-analysis-prompt-v3 gap-closure merge order: Understat (best —
    # per-match, true xGA, venue split) > FotMob (1000+ competitions) > Sofascore
    # > FBref (stale since the Jan 2026 Opta licence loss, season-aggregate only).
    # Each tier only fills teams the tiers above it don't already cover.
    fotmob_added = 0
    for key, rec in _load_json_xg_table(XG_DIR / "fotmob_xg.json").items():
        if key not in table:
            table[key] = rec
            fotmob_added += 1

    sofascore_added = 0
    for key, rec in _load_json_xg_table(XG_DIR / "sofascore_xg.json").items():
        if key not in table:
            table[key] = rec
            sofascore_added += 1

    fbref_added = 0
    for key, rec in _load_fbref_xg().items():
        if key not in table:
            table[key] = rec
            fbref_added += 1

    # PR-19: Google-AI-Mode fallback — last-resort, lowest-confidence tier.
    # Same fill-only-if-absent semantics as every tier above: a team already
    # covered by a real source is NEVER overwritten by an ai_mode row, so a
    # team gaining Understat/FotMob coverage later automatically shadows its
    # google_ai entry on the next rebuild.
    ai_mode_added = 0
    for key, rec in _load_json_xg_table(XG_DIR / "ai_mode_xg.json").items():
        if key not in table:
            table[key] = rec
            ai_mode_added += 1

    # [v2-P6] goals_proxy — FINAL tier, lowest confidence, distinctly tagged.
    # Reads an optional --proxy-stats JSON (list of {team, venue, gf, ga,
    # opp_gf, opp_ga} per-match goals averages, e.g. from sidecar
    # recentGoals); absent input => tier skipped with a log line, never fatal.
    # Output rows carry src "gismo-proxy" so the funnel reports them
    # separately, and NEVER plain xG. Wiring the sidecar feed into
    # --proxy-stats is a live follow-up (D1-ONLINE-adjacent).
    proxy_added = 0
    if args.proxy_stats:
        try:
            from xg_proxy import load_coeffs as _proxy_coeffs
            from xg_proxy import predict as _proxy_predict
        except ImportError:
            from tools.xg_proxy import load_coeffs as _proxy_coeffs
            from tools.xg_proxy import predict as _proxy_predict
        try:
            _pc = _proxy_coeffs()
            _pr2 = min(float(_pc.get("r2_home", 0)), float(_pc.get("r2_away", 0)))
            if _pr2 < args.proxy_r2_floor:
                print(f"[xg-table] goals_proxy R² {_pr2} < floor {args.proxy_r2_floor} — "
                      f"tier skipped (weak proxy must never price; audit F-H)")
                _pr2_blocked = True
            else:
                _pr2_blocked = False
        except (OSError, ValueError, KeyError) as exc:
            print(f"[xg-table] proxy coeffs unreadable ({exc}) — proxy tier skipped")
            _pr2_blocked = True
        if not _pr2_blocked:
            try:
                requested = json.loads(Path(args.proxy_stats).read_text(encoding="utf-8"))
                entries = requested if isinstance(requested, list) else requested.get("teams", [])
                for e in entries:
                    if not isinstance(e, dict) or not e.get("team"):
                        continue
                    try:
                        from scrape_fixtures import normalise as _norm
                    except ImportError:
                        from tools.scrape_fixtures import normalise as _norm
                    key = _norm(str(e["team"]))
                    if not key or key in table:
                        continue
                    venue = str(e.get("venue", "home"))
                    xgf, xga = _proxy_predict(
                        float(e.get("gf", 1.3)), float(e.get("ga", 1.3)),
                        float(e.get("opp_gf", 1.3)), float(e.get("opp_ga", 1.3)),
                        venue if venue in ("home", "away") else "home",
                    )
                    table[key] = {
                        "xgf": xgf, "xga": xga, "n": None, "div": "",
                        "src": "gismo-proxy", "proxy": "goals_proxy",
                    }
                    proxy_added += 1
            except (OSError, ValueError, KeyError) as exc:
                print(f"[xg-table] proxy-stats unreadable ({exc}) — proxy tier skipped")
    else:
        print("[xg-table] no --proxy-stats — goals_proxy tier skipped (no sidecar feed wired yet)")

    xga_filled = _estimate_missing_xga(table)

    if not table:
        print("[xg-table] no Understat/FotMob/Sofascore/FBref/AI-mode data found — writing empty table (fail-open)")
    else:
        # Every tier prints its count even at zero — a silent 0 (e.g. the
        # FotMob extractor breaking against a live payload shape change) must
        # be a visible daily symptom, not silence.
        print(
            f"[xg-table] understat={understat_n} teams, fotmob-added={fotmob_added}, "
            f"sofascore-added={sofascore_added}, fbref-added={fbref_added} teams, "
            f"ai-mode-added={ai_mode_added} teams, proxy-added={proxy_added} teams, "
            f"xga-estimated={xga_filled}"
        )

    if args.dry_run:
        print(f"[xg-table] {len(table)} teams (dry-run, not written)")
        return

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUTPUT_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(table, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(OUTPUT_PATH)
    print(f"[xg-table] {len(table)} teams -> {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
