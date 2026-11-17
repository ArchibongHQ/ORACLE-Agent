"""
football_data_features.py - per-team numbers from football-data.co.uk, joined to a SportyBet slate.

What it does: reads <data-root>/football_data_uk/matches.jsonl.gz (written by
tools.fetch_football_data_uk), builds a per-(division, team) table from matches played
strictly BEFORE an as-of date (Elo rating + last-10-match averages), and attaches those
numbers to slate fixtures it can identify with confidence.  It decides nothing: the
owner's rule is that unproven statistics get zero ranking weight and are only logged so
they can be scored nightly.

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
import json
import os
import re
from collections import deque
from datetime import date
from pathlib import Path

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


def _side(row, as_of):
    out = {k: v for k, v in row.items() if k not in ("div", "key", "country")}
    out["days_since_last"] = (date.fromisoformat(as_of) - date.fromisoformat(row["last_date"])).days
    return out


def features_for_slate(events, table, refusals=None, team_map=None):
    """{eventId: features} for fixtures matched with confidence; others are left out.

    Pass a dict as refusals to collect {eventId: reason} for the fixtures left out.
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
    feats = features_for_slate(events, table, refusals, team_map)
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
