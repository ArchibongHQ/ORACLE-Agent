"""Market registry (v7 Phase 2): every SportyBet market id -> family, how it is graded, and whether it is gradeable.

The scrape carries ~270 distinct market ids per day; the engine prices about 60. This module is the single place
that says what each id is, so the report can state "priced / skipped because <reason>" for every one of them and
the totals add up to the scrape's own count. Nothing here changes live pricing: `tools/hfpts_families.py` still
owns the calibration grouping (`FAMILY_OF_MID`), and `registry_family` is a separate, finer name.

Entry fields: ``family`` (registry family), ``gradeable`` (a settlement rule exists in
`tools/settlement/book_as_grade.py`), ``kind`` (how the outcome text is graded), ``reason`` (why not gradeable).
Count markets (cards, shots, fouls, offsides, corners in halves) are table-driven by ``COUNT_MARKETS`` and graded by
the one generic rule in `book_as_grade`.

CLI: ``python -m tools.market_registry --day 2026-11-17`` prints the registry report for an archived scrape.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional

# mid -> (market name, family, stat, side, half, kind)
#   stat: MatchResult field family: corners | cards | booking_points | shots | shots_on_target | fouls | offsides
#   side: total | home | away     half: ft | 1h     kind: total (Over/Under N) | handicap ("Home -1.5" / "Away +1.5")
COUNT_MARKETS: dict[str, tuple] = {
    "166": ("Corners - Over/Under", "corners", "corners", "total", "ft", "total"),
    "900300": ("Home Team Total Corners", "team_corners", "corners", "home", "ft", "total"),
    "900301": ("Away Team Total Corners", "team_corners", "corners", "away", "ft", "total"),
    "165": ("Corner Handicap", "corners", "corners", "total", "ft", "handicap"),
    "177": ("1st Half - Total Corners", "half_corners", "corners", "total", "1h", "total"),
    "900302": ("1st Half - Home Total Corners", "half_corners", "corners", "home", "1h", "total"),
    "900303": ("1st Half - Away Total Corners", "half_corners", "corners", "away", "1h", "total"),
    "176": ("1st Half - Corner Handicap", "half_corners", "corners", "total", "1h", "handicap"),
    "139": ("Bookings - Over/Under", "cards", "cards", "total", "ft", "total"),
    "900304": ("Home Team Total Bookings", "cards", "cards", "home", "ft", "total"),
    "900305": ("Away Team Total Bookings", "cards", "cards", "away", "ft", "total"),
    "900312": ("Bookings Handicap", "cards", "cards", "total", "ft", "handicap"),
    "152": ("1st Half - Total Bookings", "cards", "cards", "total", "1h", "total"),
    "900306": ("1st Half - Home Total Bookings", "cards", "cards", "home", "1h", "total"),
    "900307": ("1st Half - Away Total Bookings", "cards", "cards", "away", "1h", "total"),
    "138": ("Total Booking Points", "booking_points", "booking_points", "total", "ft", "total"),
    "151": ("1st Half - Total Booking Points", "booking_points", "booking_points", "total", "1h", "total"),
    "900393": ("Shots on Target Over/Under", "shots_on_target", "shots_on_target", "total", "ft", "total"),
    "900546": ("Home Team Shots on Target O/U", "shots_on_target", "shots_on_target", "home", "ft", "total"),
    "900547": ("Away Team Shots on Target O/U", "shots_on_target", "shots_on_target", "away", "ft", "total"),
    "900394": ("Shots Over/Under", "shots", "shots", "total", "ft", "total"),
    "900552": ("Home Team Shots Over/Under", "shots", "shots", "home", "ft", "total"),
    "900553": ("Away Team Shots Over/Under", "shots", "shots", "away", "ft", "total"),
    "900342": ("Fouls Over/Under", "fouls", "fouls", "total", "ft", "total"),
    "900544": ("Home Team Fouls Over/Under", "fouls", "fouls", "home", "ft", "total"),
    "900545": ("Away Team Fouls Over/Under", "fouls", "fouls", "away", "ft", "total"),
    "900396": ("Offsides Over/Under", "offsides", "offsides", "total", "ft", "total"),
    "900568": ("Home Offsides Over/Under", "offsides", "offsides", "home", "ft", "total"),
    "900569": ("Away Offsides Over/Under", "offsides", "offsides", "away", "ft", "total"),
}
# Count markets that exist but cannot be settled from the results feed (reason is printed in the report).
COUNT_UNGRADEABLE: dict[str, tuple] = {}   # 151 (1st-half booking points) graded since 2026-11-17 when no red was shown

# Families whose counting rule on SportyBet is unconfirmed. The source of truth is contract/method_params.json
# (markets.<name>.promotion_hold): while that field holds text, the grader still settles the family but the v7 builder
# does not pool it. Clearing the field after the rule text has been read verbatim (and the grader matches it) lifts the
# hold with no code change. Read per call (cached by file mtime), never written here.
HELD_CONTRACT_KEYS = {
    "cards": ("cards", "cards_1h", "cards_1x2"),
    "booking_points": ("points",),
}
_CONTRACT = Path(__file__).resolve().parent.parent / "contract" / "method_params.json"
_hold_cache: dict = {}


def _contract_markets() -> dict:
    try:
        mt = _CONTRACT.stat().st_mtime_ns
        if _hold_cache.get("mt") != mt:
            _hold_cache.update(mt=mt, markets=(json.loads(_CONTRACT.read_text(encoding="utf-8")).get("markets") or {}))
        return _hold_cache["markets"]
    except (OSError, ValueError):
        return {}


def hold_of(family: str) -> Optional[str]:
    """Why this family is held out of the pool, or None. A missing/unreadable contract holds the families that have a
    known open question (fail closed): the rule is only lifted by an explicit contract edit."""
    keys = HELD_CONTRACT_KEYS.get(family)
    if not keys:
        return None
    mk = _contract_markets()
    if not mk:
        return "promotion_hold: contract/method_params.json unreadable, held (fail closed)"
    texts = [(mk.get(k) or {}).get("promotion_hold") for k in keys]
    texts = [t for t in texts if t]
    return ("promotion_hold: " + texts[0][:160]) if texts else None


COUNT_BY_NAME = {v[0]: dict(mid=k, family=v[1], stat=v[2], side=v[3], half=v[4], kind=v[5])
                 for k, v in COUNT_MARKETS.items()}

# Player shots markets the grader settles from per-player counts (tools/fetch_player_shots.py). Outcomes are
# "<Name> (<Team>) <N>+". id -> (SportyBet market name, count key in MatchResult.player_shots). The other player
# shot ids (800231 outside box, 800233/800234 foot, 800261/800285 half) need data no source carries: log-only.
PLAYER_SHOTS: dict[str, tuple] = {"776": ("Player shots", "shots"), "777": ("Player shots on goal", "sot")}
PLAYER_SHOTS_BY_NAME = {v[0]: dict(mid=k, stat=v[1]) for k, v in PLAYER_SHOTS.items()}

# Player / throw-in markets: priced and logged only (owner decision D3), never picked.
_PLAYER_RE = re.compile(
    r"player|goalscorer|to score|to be carded|sent off|assist|^h2h|first to score|any player|to be sent|"
    r"substitut|penalty scored", re.I)
# Order-of-events markets: need a goal/corner/card timeline the results feed does not carry.
_ORDER_RE = re.compile(
    r"next goal|last goal|xth |last corner|1up|2up|never down|lead by|early goals|from behind|"
    r"sending off|posts and crossbars", re.I)


def count_entry(name: str) -> Optional[dict]:
    return COUNT_BY_NAME.get(name)


def player_shots_entry(name: str) -> Optional[dict]:
    return PLAYER_SHOTS_BY_NAME.get(name)


def classify(mid: str, name: str, graded: Optional[bool] = None, priced: bool = False, stats_story: bool = False) -> dict:
    """Registry entry for one market id. ``graded`` is the result of a live `has_rule` probe over the market's
    own outcomes (None = not probed); it decides ``gradeable`` for non-count markets. ``stats_story`` lifts the
    player_shots hold (only the stats-v1 PLAYER_SHOTS story selects those markets)."""
    mid = str(mid)
    if mid in COUNT_MARKETS:
        v = COUNT_MARKETS[mid]
        return dict(mid=mid, family=v[1], gradeable=True, kind="count_" + v[5], reason=None, hold=hold_of(v[1]),
                    price="count_total" if v[5] == "total" else "count_handicap")
    if mid in COUNT_UNGRADEABLE:
        v = COUNT_UNGRADEABLE[mid]
        return dict(mid=mid, family=v[1], gradeable=False, kind="count_total", reason=v[2], price="none")
    if mid in PLAYER_SHOTS:     # graded; only the stats-v1 PLAYER_SHOTS story selects it, the hold keeps it out of every other pool
        return dict(mid=mid, family="player_shots", gradeable=True, kind="player_shots", reason=None, price="none",
                    hold=None if stats_story else "player_shots: graded, no selection story yet")
    nm = name or ""
    if _PLAYER_RE.search(nm) and not graded:   # a team market the grader settles (e.g. Home To Score In Both Halves) is not a player prop
        return dict(mid=mid, family="player_prop", gradeable=False, kind="player", price="log_only",
                    reason="player market: priced and logged only (D3)")
    if _ORDER_RE.search(nm) and not graded:
        return dict(mid=mid, family="goal_order", gradeable=False, kind="order", price="log_only",
                    reason="needs an event timeline the results feed does not carry")
    fam = _family_from_name(nm)
    if graded:
        return dict(mid=mid, family=fam, gradeable=True, kind="goal_rule", reason=None,
                    price="engine" if priced else "none")
    return dict(mid=mid, family=fam, gradeable=False, kind="goal_rule", price="none",
                reason="no settlement rule yet" if fam != "unknown" else "unrecognised market name")


_FAMILY_NAME_RULES = (
    (r"correct score|bg", "correct_score"), (r"exact goals|goal range|multigoals|goal bounds|excluded goals", "goal_count"),
    (r"halftime/fulltime|ht/ft", "htft"), (r"handicap", "handicap"), (r"odd/even", "odd_even"),
    (r"&|combo|\bor\b.*(over|under|gg)|dc and|and over", "combo"), (r"double chance|draw no bet|no bet|1x2|winning margin", "result"),
    (r"gg/ng|both teams|to score in both|both halves", "btts_halves"), (r"clean sheet|win to nil|to nil", "clean_sheet"),
    (r"o/u|over/under|total|over x|under x", "goals_totals"), (r"half|either half", "halves"), (r"pre-canned|smart combo", "combo"),
)


def _family_from_name(name: str) -> str:
    for pat, fam in _FAMILY_NAME_RULES:
        if re.search(pat, name, re.I):
            return fam
    return "unknown"


# ------------------------------------------------------------------ report
def registry_report(events: list, probe_graded=None, priced_mids: Optional[dict] = None) -> dict:
    """One row per distinct market id in the scrape. ``probe_graded(mid)`` -> bool; ``priced_mids`` -> {mid: n sels}.
    Every row is either ``priced`` or carries a ``skip_reason``; ``total`` equals the scrape's distinct-id count."""
    seen: dict[str, dict] = {}
    for e in events:
        for m in ((e.get("odds") or {}).get("allMarkets") or []):
            r = seen.setdefault(str(m["id"]), dict(name=m.get("name") or "", n=0))
            r["n"] += 1
    rows = []
    for mid, r in seen.items():
        n_sel = (priced_mids or {}).get(mid, 0)
        g = probe_graded(mid) if probe_graded else None
        ent = classify(mid, r["name"], graded=g, priced=bool(n_sel))
        ent.update(name=r["name"], markets=r["n"], selections=n_sel, priced=bool(n_sel))
        if not n_sel:
            ent["skip_reason"] = ent.get("hold") or ent["reason"] or "not built by the selection builder"
        rows.append(ent)
    rows.sort(key=lambda x: -x["markets"])
    return dict(total=len(rows), priced=sum(1 for x in rows if x["priced"]),
                gradeable=sum(1 for x in rows if x["gradeable"]), rows=rows)


def _main(argv=None) -> int:
    import argparse
    import collections
    import gzip
    import json
    from pathlib import Path

    ap = argparse.ArgumentParser(description="Market registry report for one archived SportyBet scrape.")
    ap.add_argument("--day", required=True, help="YYYY-MM-DD")
    ap.add_argument("--archive", default=".tmp/fixtures/archive")
    ap.add_argument("--rows", type=int, default=0, help="also print the N most common skipped markets")
    a = ap.parse_args(argv)
    from tools import hfpts_pool_v6 as P

    path = Path(a.archive) / f"sportybet_{a.day}.json.gz"
    events = json.load(gzip.open(path, "rt", encoding="utf-8"))["events"]
    n_sel: dict = collections.Counter()
    n_ok: dict = collections.Counter()
    for e in events:
        for s in P.selections_v6(e):
            n_sel[str(s["mid"])] += 1
            ba = s.get("book_as") or {}
            if ba.get("market_name") and P._has_rule(ba["market_name"], ba.get("specifier") or "", ba["selection_desc"]):
                n_ok[str(s["mid"])] += 1
    from tools.settlement.book_as_grade import has_rule

    own: dict = {}                      # mid -> every outcome of one example market has a settlement rule
    for e in events:
        for m in ((e.get("odds") or {}).get("allMarkets") or []):
            mid = str(m["id"])
            if mid in own or not m.get("outcomes"):
                continue
            own[mid] = all(has_rule({"market_name": m.get("name"), "specifier": m.get("specifier") or "",
                                     "selection_desc": o.get("desc")}) for o in m["outcomes"])
    rep = registry_report(events, probe_graded=lambda m: own.get(m, False) or n_ok[m] > 0, priced_mids=n_sel)
    by = collections.Counter()
    for r in rep["rows"]:
        by[(r["family"], "priced" if r["priced"] else "skipped")] += 1
    print(f"{a.day}: {rep['total']} market ids | priced {rep['priced']} | gradeable {rep['gradeable']} | "
          f"skipped {rep['total'] - rep['priced']}")
    for (fam, st), n in sorted(by.items()):
        print(f"  {fam:18s} {st:8s} {n}")
    reasons = collections.Counter(r.get("skip_reason") for r in rep["rows"] if not r["priced"])
    print("skip reasons:")
    for why, n in reasons.most_common():
        print(f"  {n:4d}  {why}")
    for r in [x for x in rep["rows"] if not x["priced"]][: a.rows]:
        print(f"  {r['mid']:>7s} {r['name'][:40]:40s} {r['family']:14s} {r['skip_reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
