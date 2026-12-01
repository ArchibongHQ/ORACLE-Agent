"""
football_data_features.py - per-team numbers from football-data.co.uk, joined to a SportyBet slate.

What it does: reads <data-root>/football_data_uk/matches.jsonl.gz (written by
tools.fetch_football_data_uk), builds a per-(division, team) table from matches played
strictly BEFORE an as-of date (Elo rating + last-10-match averages), and attaches those
numbers to slate fixtures it can identify with confidence.  It decides nothing itself; the
engine counts what it builds (owner 2026-11-29, superseding the older "unproven statistics
get zero ranking weight" rule): the venue blocks feed the goals / count rates
(tools.stats_sidecar_features.merge_rows), the Elo-implied 1X2 is pooled into the result /
handicap chances and the story selector's side strength (tools.hfpts_stats_story.elo_of,
tools.hfpts_story_market.central), and the fd_* flags count in tools.hfpts_flags.

Elo (standard "World Football Elo" form, per division, every team starts at 1500):
    expected home score  E = 1 / (1 + 10 ** (-(R_home + 60 - R_away) / 400))
    goal multiplier      G = 1 (margin <= 1), 1.5 (margin 2), (11 + margin) / 8 (margin >= 3)
    change               d = 20 * G * (S - E), S = 1 / 0.5 / 0; home += d, away -= d
Elo-implied 1X2 (ordered logit with a draw margin D = 92 Elo points, chosen so two equal
teams on neutral terms get about 26% draw, the usual top-league draw rate):
    p_home = 1 / (1 + 10 ** ((D - x) / 400)), p_away = 1 / (1 + 10 ** ((D + x) / 400)),
    p_draw = 1 - p_home - p_away, where x = R_home + 60 - R_away.

Matching (a wrong join is worse than no join): the fixture's SportyBet tournament id must
map to a covered division (SR_TOURNAMENT, each entry checked against real slates on
2026-11-11 by team-name overlap), and each team must be either an exact normalised name
(tools.lib.team_names.normalise_team) or the ONLY recent team in that division whose core
name (filler words like FC/AFC/CF dropped) contains, or is contained in, the slate name.
A confirmed entry of <data-root>/football_data_uk/team_map.json (tools.football_data_team_map,
proven by matching past scores) is tried first; a missing or corrupt map changes nothing.
Women/youth/reserve/B sides never join a team without the same marker.

CLI: python -m tools.football_data_features --data-root DIR --slate FILE --as-of YYYY-MM-DD
"""
import argparse
import gzip
import hashlib
import json
import os
import re
from collections import deque
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

try:                                    # run as a script from tools/ (lib on the path) or imported as tools.x
    from lib.team_names import normalise_team
except ImportError:
    from tools.lib.team_names import normalise_team

START, K, HOME_ADV, DRAW_MARGIN, WINDOW, RECENT_DAYS = 1500.0, 20.0, 60.0, 92.0, 10, 400
# SportyBet (Sportradar) tournament id -> football-data division. Senior leagues only:
# women/youth/cup tournaments are deliberately absent so they never join.
SR_TOURNAMENT = {
    "17": "E0", "18": "E1", "24": "E2", "25": "E3", "173": "EC", "36": "SC0", "206": "SC1",
    "35": "D1", "44": "D2", "23": "I1", "53": "I2", "8": "SP1", "54": "SP2", "34": "F1",
    "207": "SC2", "209": "SC3", "182": "F2", "37": "N1", "38": "B1", "238": "P1", "52": "T1", "185": "G1",
    "155": "ARG", "45": "AUT", "325": "BRA", "649": "CHN", "39": "DNK", "41": "FIN",
    "192": "IRL", "196": "JPN", "27464": "MEX", "20": "NOR", "202": "POL", "152": "ROU",
    "203": "RUS", "40": "SWE", "215": "SWZ", "242": "USA"}
FILLER = {"fc", "afc", "cf", "sc", "ac", "cd", "ca", "fk", "sk", "bk", "if", "club", "de",
          "da", "do", "del", "the", "and", "calcio", "sv", "as", "ssc", "kv", "cfc", "sfc"}
SYNONYM = {"utd": "united", "rvs": "rovers", "weds": "wednesday"}
GENERIC = {"real", "sporting", "united", "city", "town", "athletic", "rovers", "inter",
           "atletico", "racing", "dynamo", "dinamo", "new", "san", "saint", "st", "union",
           "national", "nacional", "deportivo", "sport", "county", "wanderers", "albion",
           "fortuna", "olympic", "young", "boys", "red", "star"}
# Non-senior markers (w = women, y = youth, r = reserve/B).  "w", "b", "ii", "iii" count only
# as the last word ("Willem II" is a senior club; "Juniors" is not a marker: Boca Juniors).  A side may only join a football-data team carrying the same markers.
NON_SENIOR = {"women": "w", "womens": "w", "w": "w", "ladies": "w", "femenino": "w", "feminino": "w",
              "feminine": "w", "frauen": "w", "dames": "w", "damen": "w", "youth": "y", "juvenil": "y", "primavera": "y", "academy": "y", "jong": "y",
              "reserve": "r", "reserves": "r", "b": "r", "ii": "r", "iii": "r"}
STATS = (("gf", "fthg", "ftag"), ("shots", "hs", "as_"), ("sot", "hst", "ast"),
         ("corners", "hc", "ac"), ("xg", "hxg", "axg"))


def _multiplier(margin):
    margin = abs(margin)
    return 1.0 if margin <= 1 else 1.5 if margin == 2 else (11.0 + margin) / 8.0


def elo_update(r_home, r_away, home_goals, away_goals):
    """One Elo step; returns the new (home, away) ratings."""
    expected = 1.0 / (1.0 + 10 ** (-(r_home + HOME_ADV - r_away) / 400.0))
    score = 1.0 if home_goals > away_goals else 0.5 if home_goals == away_goals else 0.0
    d = K * _multiplier(home_goals - away_goals) * (score - expected)
    return r_home + d, r_away - d


def elo_1x2(r_home, r_away):
    """Elo-implied (home, draw, away) chances; see the module docstring for the formula."""
    x = r_home + HOME_ADV - r_away
    ph = 1.0 / (1.0 + 10 ** ((DRAW_MARGIN - x) / 400.0))
    pa = 1.0 / (1.0 + 10 ** ((DRAW_MARGIN + x) / 400.0))
    return ph, 1.0 - ph - pa, pa


def _mean(vals):
    vals = [v for v in vals if v is not None]
    return (round(sum(vals) / len(vals), 3) if vals else None), len(vals)


def build_team_table(matches, as_of):
    """Per (division, team): Elo and last-10 averages from played matches dated before as_of.

    Returns {"as_of": "YYYY-MM-DD", "teams": {"<div>|<team>": row}, "skipped_rows": {"no_date": n, "no_score": n}}.  Each row has elo,
    elo_n (matches rated), last_date, and for gf/ga, shots_for/against, sot_for/against,
    corners_for/against, xg_for/against a mean (None when no data) plus its _n count.
    Missing statistics stay None; nothing is filled in.
    """
    as_of = date.fromisoformat(str(as_of)).isoformat()  # "20261108" -> "2026-11-08" before comparing
    skipped = {"no_date": 0, "no_score": 0}  # unusable rows are counted, never silently dropped
    played = []
    for m in matches:
        if not m.get("date"):
            skipped["no_date"] += 1
        elif m.get("played") and (m.get("fthg") is None or m.get("ftag") is None):
            skipped["no_score"] += 1
        elif m.get("played") and m["date"] < as_of:
            played.append(m)
    played.sort(key=lambda m: (m["date"], m.get("time") or "", m.get("div") or ""))
    elo, n, last, hist, meta = {}, {}, {}, {}, {}
    for m in played:
        h, a = (m["div"], m["home"]), (m["div"], m["away"])
        elo[h], elo[a] = elo_update(elo.get(h, START), elo.get(a, START), m["fthg"], m["ftag"])
        for key, side in ((h, 0), (a, 1)):
            n[key], last[key] = n.get(key, 0) + 1, m["date"]
            meta[key] = m.get("country")
            rec = {}
            for name, hc, ac in STATS:
                own, opp = (m.get(hc), m.get(ac)) if side == 0 else (m.get(ac), m.get(hc))
                rec[name] = (own, opp)
            hist.setdefault(key, deque(maxlen=WINDOW)).append(rec)
    teams = {}
    for key, recs in hist.items():
        row = {"div": key[0], "team": key[1], "country": meta[key], "key": normalise_team(key[1]),
               "elo": round(elo[key], 1), "elo_n": n[key], "last_date": last[key]}
        for name, _, _ in STATS:
            f_name, a_name = ("gf", "ga") if name == "gf" else (name + "_for", name + "_against")
            row[f_name], row[f_name + "_n"] = _mean([r[name][0] for r in recs])
            row[a_name], row[a_name + "_n"] = _mean([r[name][1] for r in recs])
        teams[f"{key[0]}|{key[1]}"] = row
    return {"as_of": as_of, "teams": teams, "skipped_rows": skipped}


def _tok(t):
    """Fold common spelling variants of one name token (Nordic oe/aa, plural -s)."""
    t = SYNONYM.get(t, t).replace("oe", "o").replace("aa", "a")
    return t[:-1] if len(t) >= 6 and t.endswith("s") else t


def _core(name):
    """Name tokens without filler words (FC, AFC, CF ...); '-', '/', '.' split words."""
    key = normalise_team(re.sub(r"[-/.]", " ", str(name)))
    return frozenset(_tok(t) for t in key.split() if t not in FILLER)


def _strong(tokens):
    return [t for t in tokens if len(t) >= 3 and t not in GENERIC and not t.isdigit()]


def _find(name, div_rows):
    """Return (row, how) for one team inside one division, or (None, reason).

    "exact": same normalised name.  "core": one core name contains the other, it is the
    only such team in the division, and no OTHER team in the division shares any of the
    extra words (so "Independiente Rivadavia" never joins "Independiente" while
    "Ind. Rivadavia" exists).
    """
    key = normalise_team(name)
    exact = [r for r in div_rows if r["key"] == key]
    if len(exact) == 1:
        return exact[0], "exact"
    if exact:
        return None, f"ambiguous exact '{name}'"
    core, hits = _core(name), []
    for r in div_rows:
        other = _core(r["team"])
        small, big = (core, other) if core <= other else (other, core) if other <= core else (None, None)
        if small and _strong(small):
            hits.append((r, big - small))
    if len(hits) != 1:
        return None, (f"ambiguous '{name}'" if hits else f"no team '{name}'")
    row, extra = hits[0]
    if extra and all(t in GENERIC for t in extra):  # "Dundee United" is not "Dundee"
        return None, f"'{name}' differs only by generic word(s) {sorted(extra)}"
    others = set().union(*[_core(r["team"]) for r in div_rows if r is not row] or [set()])
    clash = [t for t in _strong(extra) if any(o == t or (len(o) >= 3 and t.startswith(o)) for o in others)]
    return (None, f"'{name}' extra word {clash[0]!r} names another team") if clash else (row, "core")


def non_senior_tags(name):
    toks = re.sub(r"[^a-z0-9]+", " ", str(name or "").lower()).replace("willem ii", "willem").split()
    tags = {NON_SENIOR[t] for t in toks if t in NON_SENIOR and (t not in ("w", "b", "ii", "iii") or t == toks[-1])}
    return frozenset(tags | {"y" for t in toks if re.fullmatch(r"u\d\d", t)})


def load_team_map_file(path):
    """tools.football_data_team_map output, or None when missing/corrupt (then strict rules only)."""
    try:
        m = _load_json(path)
    except (OSError, ValueError, EOFError):
        return None
    return m if isinstance(m, dict) and isinstance(m.get("teams"), dict) and isinstance(m.get("leagues"), dict) else None


def _div_for(hint, team_map=None):
    lg = ((team_map or {}).get("leagues") or {}).get(hint)
    found = lg.get("div") if isinstance(lg, dict) and lg.get("how") == "discovered" else None
    return SR_TOURNAMENT.get(hint) or (hint if hint in SR_TOURNAMENT.values() else None) or found


def _from_map(team_map, div, team_id, hint, name, rows):
    """A confirmed map entry -> its recent table row (keyed on Sportradar uid, else league+name)."""
    key = f"{div}|uid:{team_id}" if team_id else f"{div}|lg:{hint}|{normalise_team(name)}"
    if not team_id and isinstance((team_map or {}).get("names"), dict):
        key = team_map["names"].get(key, key)  # name seen on a uid-keyed entry
    ent = ((team_map or {}).get("teams") or {}).get(key)
    if isinstance(ent, dict) and ent.get("div") == div:
        return next((r for r in rows if r["team"] == ent.get("fd_team")), None)
    return None


def match_fixture(home, away, league_hint, table, team_map=None, home_id=None, away_id=None):
    """Find both teams of one fixture; returns (home_row, away_row, how) or (None, None, reason).

    league_hint: a SportyBet tournament id ("sr:tournament:17" or "17") or a division code.
    team_map (optional, tools.football_data_team_map) is consulted first, with the sides'
    Sportradar team uids; the strict name rules are the fallback.
    """
    hint = str(league_hint or "").rsplit(":", 1)[-1]
    div = _div_for(hint, team_map)
    if not div:
        return None, None, "league not covered"
    cutoff = date.fromordinal(date.fromisoformat(table["as_of"]).toordinal() - RECENT_DAYS).isoformat()
    rows = [r for r in table["teams"].values() if r["div"] == div and r["last_date"] >= cutoff]
    h = _from_map(team_map, div, home_id, hint, home, rows)
    h, how_h = (h, "map") if h else _find(home, rows)
    a = _from_map(team_map, div, away_id, hint, away, rows)
    a, how_a = (a, "map") if a else _find(away, rows)
    if h is None or a is None:
        why = []
        for nm, r, how in ((home, h, how_h), (away, a, how_a)):
            if r is None:  # found only among teams past the recency cutoff = stale, not unknown
                old = _find(nm, [r2 for r2 in table["teams"].values() if r2["div"] == div])[0]
                why.append(f"stale team '{nm}' (last match before {cutoff})" if old else how)
        return None, None, "; ".join(why)
    if h is a:
        return None, None, "both sides matched the same team"
    if non_senior_tags(home) != non_senior_tags(h["team"]) or non_senior_tags(away) != non_senior_tags(a["team"]):
        return None, None, "women/youth/reserve side vs senior team"
    return h, a, f"{div}:{how_h}+{how_a}"


def refusal_category(reason):
    """Collapse a refusal reason to one of a few stable labels for counting."""
    r = str(reason or "")
    for needle, label in (("league not covered", "league not covered"), ("women", "women/youth/reserve"),
                          ("stale team", "stale team"), ("no team", "no team"), ("ambiguous", "ambiguous team"),
                          ("same team", "same team"), ("generic word", "generic-word-only match"),
                          ("names another team", "name clash")):
        if needle in r:
            return label
    return "other: " + r[:40]


def refusal_summary(refusals, table=None, load_note=None):
    """{"by_reason": {label: n}, "skipped_rows": {...}, "load": note or None} for logs and the features file."""
    by = {}
    for why in refusals.values():
        k = refusal_category(why)
        by[k] = by.get(k, 0) + 1
    return {"by_reason": dict(sorted(by.items())), "skipped_rows": dict((table or {}).get("skipped_rows") or {}),
            "load": load_note}


def format_refusals(summary):
    """One log line: 'refused 12: no team 7, league not covered 5; rows skipped no_date=0 no_score=0'."""
    by = summary.get("by_reason") or {}
    sk = summary.get("skipped_rows") or {}
    txt = f"refused {sum(by.values())}: " + (", ".join(f"{k} {v}" for k, v in by.items()) or "none")
    if sk:
        txt += "; rows skipped " + " ".join(f"{k}={v}" for k, v in sk.items())
    return txt + (f"; {summary['load']}" if summary.get("load") else "")


# ---------------------------------------------------------------- venue-split layer (PR 2, logged only)
# Leakage-safe per-fixture features.  Cut = kickoff DATETIME: a historical match counts only when its
# kickoff instant is strictly before the fixture's.  football-data "Time" is UK local time (Europe/London)
# and is converted to UTC; a match with no Time counts as the END of its day (so a same-day match of
# unknown time is excluded, never leaked).  Without tzdata the London offset falls back to UTC, which can
# only make a match look later, i.e. more likely excluded.  The DB holds league matches only: cup and
# European fixtures are missing, so rest/congestion understate the real load (see COVERAGE_NOTE).
try:
    from zoneinfo import ZoneInfo
    _LONDON = ZoneInfo("Europe/London")
except Exception:  # pragma: no cover - tzdata missing
    _LONDON = timezone.utc
VENUE_WINDOW, SHARE_MIN_N, CONGESTION_DAYS = 10, 8, 14
PROXY_MIN_ROWS, PROXY_DEFAULT = 50, (0.30, 0.03)  # (a, b): xG = a*SoT + b*(Shots-SoT)
YELLOW_PTS, RED_PTS = 10, 25  # same booking-points weights as tools/settlement/grading.py
COVERAGE_NOTE = "league matches only: cup and European matches are not in the football-data DB"
_REFEREE_CARDS = Path(__file__).resolve().parent.parent / ".tmp" / "oracle-store" / "referee_cards.json"
MEANS = ("gf", "ga", "xg_for", "xg_against", "shots_for", "shots_against", "sot_for", "sot_against",
         "corners_for", "corners_against", "fouls_committed", "fouls_drawn", "yellow_for", "yellow_against",
         "red_for", "red_against", "bp_for", "bp_against")


def _gt(x, y, line):
    return None if x is None or y is None else float(x + y > line)


def _two(r, f):
    return None if r["gf"] is None or r["ga"] is None else float(f(r["gf"], r["ga"]))


# share name -> 1.0 / 0.0 / None (unknown) for one match record
SHARES = {"over_1_5": lambda r: _gt(r["gf"], r["ga"], 1.5), "over_2_5": lambda r: _gt(r["gf"], r["ga"], 2.5),
          "over_3_5": lambda r: _gt(r["gf"], r["ga"], 3.5),
          "btts": lambda r: _two(r, lambda f, a: f > 0 and a > 0),
          "clean_sheet": lambda r: None if r["ga"] is None else float(r["ga"] == 0),
          "win": lambda r: _two(r, lambda f, a: f > a),
          "team_scored": lambda r: None if r["gf"] is None else float(r["gf"] > 0),
          "match_corners_over_8_5": lambda r: _gt(r["corners_for"], r["corners_against"], 8.5),
          "match_corners_over_9_5": lambda r: _gt(r["corners_for"], r["corners_against"], 9.5),
          "match_corners_over_10_5": lambda r: _gt(r["corners_for"], r["corners_against"], 10.5),
          "team_corners_over_4_5": lambda r: None if r["corners_for"] is None else float(r["corners_for"] > 4.5),
          "match_cards_over_3_5": lambda r: None if r["cards"] is None else float(r["cards"] > 3.5),
          "match_cards_over_4_5": lambda r: None if r["cards"] is None else float(r["cards"] > 4.5),
          "first_half_goals_over_0_5": lambda r: None if r["ht_goals"] is None else float(r["ht_goals"] > 0.5)}


def _utc(value):
    """'2026-06-07T15:00:00Z' (or a datetime) -> aware UTC datetime; None when unusable."""
    try:
        d = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def match_datetime(m):
    """Kickoff instant (UTC) of a football-data row; end of day when it has no usable Time."""
    d = date.fromisoformat(m["date"])
    try:
        hh, mm = (int(x) for x in str(m.get("time")).split(":")[:2])
        naive = datetime(d.year, d.month, d.day, hh, mm)
    except (TypeError, ValueError):
        naive = datetime(d.year, d.month, d.day, 23, 59, 59)
    return naive.replace(tzinfo=_LONDON).astimezone(timezone.utc)


def _pts(y, r):
    return None if y is None or r is None else y * YELLOW_PTS + r * RED_PTS


def fit_xg_proxy(matches, as_of):
    """{div: (a, b, n_rows), "*": (a, b, 0)}: per-division least squares of real xG on SoT and (Shots-SoT),
    no intercept, over team-sides dated before as_of that have real xG, shots and SoT.  A division with
    fewer than PROXY_MIN_ROWS such rows, or a fit with a negative coefficient, uses PROXY_DEFAULT."""
    import numpy as np
    as_of, rows = date.fromisoformat(str(as_of)).isoformat(), {}
    for m in matches:
        if not (m.get("played") and m.get("date") and m["date"] < as_of):
            continue
        for xg, sh, st in ((m.get("hxg"), m.get("hs"), m.get("hst")), (m.get("axg"), m.get("as_"), m.get("ast"))):
            if None not in (xg, sh, st) and sh >= st:
                rows.setdefault(m["div"], []).append((st, sh - st, xg))
    out = {"*": (*PROXY_DEFAULT, 0)}
    for div, rs in rows.items():
        coef = PROXY_DEFAULT
        if len(rs) >= PROXY_MIN_ROWS:
            arr = np.asarray(rs, dtype=float)
            sol = np.linalg.lstsq(arr[:, :2], arr[:, 2], rcond=None)[0]
            if (sol >= 0).all():
                coef = (float(sol[0]), float(sol[1]))
        out[div] = (*coef, len(rs))
    return out


def _xg(real, shots, sot, coef):
    """(value, src): real xG when present, else the shot proxy, else (None, "none")."""
    if real is not None:
        return real, "real"
    if shots is not None and sot is not None and shots >= sot:
        return round(coef[0] * sot + coef[1] * (shots - sot), 3), "proxy_shots"
    return None, "none"


def _record(m, side, coef):
    """One team-side view of a match (own = the team, opp = its opponent)."""
    o, p = ("h", "a") if side == 0 else ("a", "h")
    sh = {"h": m.get("hs"), "a": m.get("as_")}
    st = {"h": m.get("hst"), "a": m.get("ast")}
    gf, ga = (m.get("fthg"), m.get("ftag")) if side == 0 else (m.get("ftag"), m.get("fthg"))
    xf, sf = _xg(m.get(o + "xg"), sh[o], st[o], coef)
    xa, sa = _xg(m.get(p + "xg"), sh[p], st[p], coef)
    yf, ya, rf, ra = m.get(o + "y"), m.get(p + "y"), m.get(o + "r"), m.get(p + "r")
    ht = None if m.get("hthg") is None or m.get("htag") is None else m["hthg"] + m["htag"]
    return {"dt": match_datetime(m), "date": m["date"], "season": m.get("season"),
            "venue": "home" if side == 0 else "away", "gf": gf, "ga": ga,
            "xg_for": xf, "xg_against": xa, "xg_src": (sf, sa),
            "shots_for": sh[o], "shots_against": sh[p], "sot_for": st[o], "sot_against": st[p],
            "corners_for": m.get(o + "c"), "corners_against": m.get(p + "c"),
            "fouls_committed": m.get(o + "f"), "fouls_drawn": m.get(p + "f"),
            "yellow_for": yf, "yellow_against": ya, "red_for": rf, "red_against": ra,
            "bp_for": _pts(yf, rf), "bp_against": _pts(ya, ra),
            "cards": None if None in (yf, ya, rf, ra) else yf + ya + rf + ra, "ht_goals": ht}


def data_sha(matches, data_root=None):
    """Short sha256 of manifest.json when present (it records every raw file's sha256), else of the matches file,
    else of the matches themselves."""
    if data_root is not None:
        for name in ("manifest.json", "matches.jsonl.gz"):
            try:
                return hashlib.sha256((Path(data_root) / "football_data_uk" / name).read_bytes()).hexdigest()[:12]
            except OSError:
                continue
    return hashlib.sha256(json.dumps(matches, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:12]


def load_referee_cards(path=None):
    """(byKey, leagueMeans) from tools.compute_referee_cards output; ({}, {}) when missing/corrupt."""
    try:
        d = _load_json(path or _REFEREE_CARDS)
        return (d.get("byKey") or {}), (d.get("leagueMeans") or {})
    except (OSError, ValueError, EOFError, AttributeError):
        return {}, {}


def build_context(matches, as_of, data_root=None, referee_cards_path=None):
    """Index played matches per (div, team) in kickoff order for build_fixture_features.

    data_root: folder holding football_data_uk/ (manifest.json), used for the watermark hash.
    The xG proxy is fitted once, on matches dated before as_of only.
    """
    coefs = fit_xg_proxy(matches, as_of)
    hist = {}
    for m in matches:
        if not (m.get("played") and m.get("date") and m.get("fthg") is not None and m.get("ftag") is not None):
            continue
        coef = coefs.get(m["div"], coefs["*"])[:2]
        for side, team in ((0, m["home"]), (1, m["away"])):
            hist.setdefault((m["div"], team), []).append(_record(m, side, coef))
    for recs in hist.values():
        recs.sort(key=lambda r: r["dt"])
    return {"hist": hist, "proxy": coefs, "data_sha": data_sha(matches, data_root),
            "referee": load_referee_cards(referee_cards_path)}


def referee_factor(name, div, ref_tables):
    """Shrunk card-rate factor vs the league mean (1.0 = average), reusing tools.compute_referee_cards'
    name key and shrinkage; {"factor": 1.0, "ref_src": "none"} when no name or no table row."""
    none = {"referee": name or None, "factor": 1.0, "ref_src": "none"}
    try:
        from tools import compute_league_baselines as clb
        from tools.compute_referee_cards import normalise_referee
    except ImportError:
        return none
    by_key, means = ref_tables
    league = clb.FDCO_TO_NAME.get(div)
    mean = means.get(league)
    if not name or not league or not isinstance(mean, (int, float)) or mean <= 0:
        return none
    ent = by_key.get(f"{league}|{normalise_referee(name)}")
    if isinstance(ent, dict) and isinstance(ent.get("shrunkRate"), (int, float)):
        return {"referee": name, "factor": round(ent["shrunkRate"] / mean, 4), "ref_src": "empirical",
                "shrunk_rate": ent["shrunkRate"], "league_mean": mean, "n": ent.get("n")}
    return none


#: Sportradar tournament id (SportyBet event.leagueId) -> football-data.co.uk division, for the leagues the referee
#: cards table (tools/compute_referee_cards, FDCO_TO_NAME) covers
SR_TOURNAMENT_FDCO = {"sr:tournament:17": "E0", "sr:tournament:18": "E1", "sr:tournament:8": "SP1",
                      "sr:tournament:35": "D1", "sr:tournament:23": "I1", "sr:tournament:34": "F1",
                      "sr:tournament:37": "N1", "sr:tournament:238": "P1", "sr:tournament:36": "SC0",
                      "sr:tournament:38": "B1"}
#: bounded weight of the referee on expected cards (wire-scraped-data 2026-11-29): the table's shrunk rate / league
#: mean is already pulled toward 1.0 by k=10 games; the clamp keeps one official from moving cards by more than 15%
REF_FACTOR_CLAMP = (0.85, 1.15)
_REF_TABLES = []


def event_referee_factor(event, ref_tables=None):
    """The referee row of a SportyBet event: {"referee", "factor", "ref_src", ...}; factor 1.0 / ref_src "none" when
    the referee, the league or the table row is unknown. The name is read with stats_sidecar_features.referee_of
    (event.referee, else stats.conditions.referee where the scrape stores it)."""
    from tools.stats_sidecar_features import referee_of
    e = event if isinstance(event, dict) else {}
    name = referee_of(e).get("name")
    if ref_tables is None:
        if not _REF_TABLES:
            _REF_TABLES.append(load_referee_cards())
        ref_tables = _REF_TABLES[0]
    out = referee_factor(name, SR_TOURNAMENT_FDCO.get(str(e.get("leagueId") or "")), ref_tables)
    if out.get("ref_src") == "empirical":
        out["factor"] = round(min(REF_FACTOR_CLAMP[1], max(REF_FACTOR_CLAMP[0], out["factor"])), 4)
    return out


def _agg(recs):
    """{stat: mean, stat_n: n, ..., xg_src, xg_src_counts} over match records (None when no value)."""
    out = {}
    for k in MEANS:
        out[k], out[k + "_n"] = _mean([r[k] for r in recs])
    counts = {"real": 0, "proxy_shots": 0, "none": 0}
    for r in recs:
        for src in r["xg_src"]:
            counts[src] += 1
    out["xg_src_counts"] = counts
    # any proxied match makes the average a proxy; "none" only when no match had xG or shots
    out["xg_src"] = ("none" if not (counts["real"] or counts["proxy_shots"])
                     else "proxy_shots" if counts["proxy_shots"] else "real")
    return out


def _consistency(recs):
    share, ns = {}, {}
    for name, fn in SHARES.items():
        vals = [v for v in (fn(r) for r in recs) if v is not None]
        ns[name] = len(vals)
        share[name] = round(sum(vals) / len(vals), 3) if len(vals) >= SHARE_MIN_N else None
    return {"n": len(recs), "min_n": SHARE_MIN_N, "share": share, "share_n": ns}


def _team_block(ctx, div, team, venue, kickoff):
    """Venue-split numbers for one team from matches strictly before kickoff."""
    prior = [r for r in ctx["hist"].get((div, team), []) if r["dt"] < kickoff]
    at_venue = [r for r in prior if r["venue"] == venue]
    last10 = at_venue[-VENUE_WINDOW:]
    season = [r for r in at_venue if r["season"] == prior[-1]["season"]]
    rest = {"days_since_last": round((kickoff - prior[-1]["dt"]).total_seconds() / 86400.0, 2) if prior else None,
            "matches_prev_14d": sum(1 for r in prior if r["dt"] >= kickoff - timedelta(days=CONGESTION_DAYS)),
            "note": COVERAGE_NOTE}
    return {"venue": venue, "n": len(last10), "last10": _agg(last10),
            "season": {"n": len(season), **_agg(season)}, "consistency": _consistency(last10), "rest": rest,
            "last_match_date": prior[-1]["date"] if prior else None}


def build_fixture_features(ctx, h_row, a_row, kickoff, event=None):
    """New per-fixture keys (venue splits, consistency, rest, referee, watermark), all strictly pre-kickoff.

    kickoff: aware datetime or ISO string.  Returns {} when it cannot be read, so a fixture without a
    trustworthy cut gets no venue features rather than leaky ones.
    """
    ko = _utc(kickoff)
    if ko is None:
        return {}
    home = _team_block(ctx, h_row["div"], h_row["team"], "home", ko)
    away = _team_block(ctx, a_row["div"], a_row["team"], "away", ko)
    dates = [d for d in (home["last_match_date"], away["last_match_date"]) if d]
    latest = max(dates) if dates else None
    ev = event or {}
    from tools.stats_sidecar_features import referee_of     # event.referee, else stats.conditions.referee
    name = referee_of(ev).get("name")
    return {"venue_home": home, "venue_away": away, "kickoff_cutoff_utc": ko.isoformat(),
            "referee": referee_factor(name if isinstance(name, str) else None, h_row["div"], ctx["referee"]),
            "data_sha": ctx["data_sha"], "latest_match_date": latest,
            "data_version": f"{ctx['data_sha']}@{latest}"}


def _side(row, as_of):
    out = {k: v for k, v in row.items() if k not in ("div", "key", "country")}
    out["days_since_last"] = (date.fromisoformat(as_of) - date.fromisoformat(row["last_date"])).days
    return out


def features_for_slate(events, table, refusals=None, team_map=None, ctx=None):
    """{eventId: features} for fixtures matched with confidence; others are left out.

    Pass a dict as refusals to collect {eventId: reason} for the fixtures left out.  Pass ctx (build_context)
    to add the venue-split / consistency / rest / referee / watermark keys (see build_fixture_features).
    """
    out = {}
    for e in events:
        prof = (e.get("stats") or {}).get("teamProfiles") or {}
        hp, ap = prof.get("home") or {}, prof.get("away") or {}
        if "f" in (hp.get("sex"), ap.get("sex")):
            h, a, how = None, None, "women's fixture"
        else:
            h, a, how = match_fixture(e.get("home"), e.get("away"), e.get("leagueId"), table, team_map,
                                      hp.get("uid"), ap.get("uid"))
        if h is None:
            if refusals is not None:
                refusals[e.get("eventId")] = how
            continue
        ph, pd, pa = elo_1x2(h["elo"], a["elo"])
        out[e["eventId"]] = {
            "home": e.get("home"), "away": e.get("away"), "match_how": how, "div": h["div"],
            "elo_home": h["elo"], "elo_away": a["elo"], "elo_p_home": round(ph, 4),
            "elo_p_draw": round(pd, 4), "elo_p_away": round(pa, 4),
            "fd_home": _side(h, table["as_of"]), "fd_away": _side(a, table["as_of"])}
        if ctx is not None:
            out[e["eventId"]].update(build_fixture_features(ctx, h, a, e.get("kickoff_utc") or table["as_of"], e))
    return out


def _load_json(path):
    path = str(path)
    with (gzip.open(path, "rt", encoding="utf-8") if path.endswith(".gz") else open(path, encoding="utf-8")) as f:
        return json.load(f)


def load_matches(data_root):
    with gzip.open(Path(data_root) / "football_data_uk" / "matches.jsonl.gz", "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def load_matches_safe(data_root):
    """(matches, note): ([], reason) when the file is missing/corrupt; never raises."""
    try:
        return load_matches(data_root), None
    except (OSError, ValueError, EOFError) as err:
        return [], f"matches file unusable ({type(err).__name__}: {str(err)[:60]})"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Join football-data.co.uk team numbers to a slate.")
    ap.add_argument("--data-root", required=True)
    ap.add_argument("--slate", required=True, help="SportyBet slate .json or .json.gz")
    ap.add_argument("--as-of", required=True, help="YYYY-MM-DD; only matches before this date count")
    ap.add_argument("--out", help="default <data-root>/football_data_uk/features_<as-of>.json")
    a = ap.parse_args(argv)
    a.as_of = date.fromisoformat(a.as_of).isoformat()
    slate = _load_json(a.slate)
    events = slate.get("events", []) if isinstance(slate, dict) else slate
    matches, note = load_matches_safe(a.data_root)
    table = build_team_table(matches, a.as_of)
    refusals = {}
    team_map = load_team_map_file(Path(a.data_root) / "football_data_uk" / "team_map.json")
    ctx = build_context(matches, a.as_of, a.data_root)
    feats = features_for_slate(events, table, refusals, team_map, ctx)
    covered = sum(1 for e in events if _div_for(str(e.get("leagueId") or "").rsplit(":", 1)[-1], team_map))
    out = Path(a.out or Path(a.data_root) / "football_data_uk" / f"features_{a.as_of}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = {"as_of": a.as_of, "slate": str(a.slate), "fixtures": len(events), "covered": covered,
               "matched": len(feats), "features": feats,
               "refused_covered": {k: v for k, v in refusals.items() if v != "league not covered"},
               "refusals": refusal_summary(refusals, table, note)}
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_text(json.dumps(payload, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, out)
    rate = f"{len(feats) / covered:.1%}" if covered else "n/a"
    print(format_refusals(payload["refusals"]))
    print(f"fixtures={len(events)} matched={len(feats)} unmatched={len(events) - len(feats)} "
          f"covered_leagues={covered} match_rate_covered={rate} -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
