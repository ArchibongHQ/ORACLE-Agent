"""
football_data_team_map.py - evidence-backed map from SportyBet teams/leagues to football-data.co.uk.

Idea: a result is proof.  A saved SportyBet fixture and a football-data match are the
SAME match when the division is consistent, the kickoff dates agree within +-1 day, the
full-time score is equal, the half-time score is equal when both sides have one, and the
team names are at least loosely similar (or one side is already a confirmed mapping).

From those matched fixtures this tool builds <data-root>/football_data_uk/team_map.json:
  leagues  - Sportradar tournament id -> division.  The hard-coded ids of
             tools.football_data_features.SR_TOURNAMENT are listed with how="hard-coded";
             an unknown id is "discovered" when >= 5 fixtures on >= 2 dates are confirmed
             against ONE division and none against another (both team names must be similar).
  teams    - "<div>|uid:<sportradar team uid>" (or "<div>|lg:<tournament>|<name>" when a
             fixture carries no uid) -> football-data team.  Confirmed only with >= 2
             independent matched fixtures and no contradiction (one key -> two teams, or two
             keys -> one team, in the same division).  Contradictions and one-off evidence
             whose names the strict matcher could not resolve go to `review`, never the map.
  evidence - every observation the decisions were made from, so a re-run with more slates
             unions old and new evidence (entries only grow or strengthen; a contradicted
             entry moves to review).

Women/youth/reserve/B sides (name markers, Sportradar sex "f") never join a senior team.

CLI: python -m tools.football_data_team_map --data-root DIR --slates-root DIR
         --results-root DIR --as-of YYYY-MM-DD [--out FILE]
"""
import argparse
import gzip
import hashlib
import json
import os
from collections import Counter, defaultdict
from datetime import date, timedelta
from difflib import SequenceMatcher
from pathlib import Path

from tools import football_data_features as F
from tools.lib.team_names import normalise_team

VERSION = 1
MIN_TEAM_FIXTURES, MIN_LEAGUE_FIXTURES, MIN_LEAGUE_DATES = 2, 5, 2


# ---------- loading ----------

def load_fd(data_root):
    """Slim football-data rows: (div, date, home, away, fthg, ftag, hthg, htag)."""
    out = []
    with gzip.open(Path(data_root) / "football_data_uk" / "matches.jsonl.gz", "rt", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            m = json.loads(line)
            if m.get("played") and m.get("date") and m.get("fthg") is not None and m.get("ftag") is not None:
                out.append((m["div"], m["date"], m["home"], m["away"], m["fthg"], m["ftag"],
                            m.get("hthg"), m.get("htag")))
    return out


def _side_profile(e, side):
    tp = ((e.get("stats") or {}).get("teamProfiles") or {}).get(side) or {}
    return (str(tp["uid"]) if tp.get("uid") is not None else None), tp.get("sex")


def slim_event(e, slate_date):
    """The few fields the map needs from one SportyBet event."""
    hid, hsex = _side_profile(e, "home")
    aid, asex = _side_profile(e, "away")
    ko = str(e.get("kickoff_utc") or "")[:10] or slate_date
    return {"event": e.get("eventId"), "home": e.get("home"), "away": e.get("away"),
            "league": e.get("league"), "lg": str(e.get("leagueId") or "").rsplit(":", 1)[-1],
            "date": ko, "home_id": hid, "away_id": aid, "women": "f" in (hsex, asex)}


def read_slates(slates_root):
    """Stream every sportybet_*.json(.gz) under slates_root (byte-identical copies skipped).

    Returns (events by eventId - first sighting wins, files read, sorted slate dates).
    """
    files = sorted(p for p in Path(slates_root).rglob("sportybet_*")
                   if p.is_file() and (p.name.endswith(".json") or p.name.endswith(".json.gz")))
    events, seen, dates, n = {}, set(), set(), 0
    for p in files:
        digest = hashlib.sha256(p.read_bytes()).hexdigest()
        if digest in seen:
            continue
        seen.add(digest)
        try:
            slate = F._load_json(p)
        except (OSError, ValueError, EOFError):
            continue
        n += 1
        evs = slate.get("events", []) if isinstance(slate, dict) else slate
        sdate = str(slate.get("date") or "") if isinstance(slate, dict) else ""
        for e in evs if isinstance(evs, list) else []:
            if isinstance(e, dict) and e.get("eventId") and e.get("home") and e.get("away"):
                s = slim_event(e, sdate)
                dates.add(s["date"])
                events.setdefault(s["event"], s)
        del slate, evs
    return events, n, sorted(d for d in dates if d)


def read_results(results_root):
    """{event_id: (hg, ag, hg_ht, ag_ht)} from results_<date>.json files."""
    out = {}
    for p in sorted(Path(results_root).glob("results_*.json")):
        try:
            rows = json.loads(p.read_text(encoding="utf-8")).get("results") or []
        except (OSError, ValueError, AttributeError):
            continue
        for r in rows:
            if r.get("event_id") and r.get("home_goals") is not None and r.get("away_goals") is not None:
                out.setdefault(r["event_id"], (r["home_goals"], r["away_goals"],
                                               r.get("home_goals_ht"), r.get("away_goals_ht")))
    return out


# ---------- name helpers ----------

def similar(a, b):
    """Loose name similarity: shared strong core word, core containment, or a near-spelling."""
    ca, cb = F._core(a), F._core(b)
    if F._strong(ca & cb):
        return True
    if (ca <= cb or cb <= ca) and F._strong(ca if ca <= cb else cb):
        return True
    sa, sb = F._strong(ca), F._strong(cb)
    if any(len(x) >= 5 and len(y) >= 5 and SequenceMatcher(None, x, y).ratio() >= 0.8 for x in sa for y in sb):
        return True
    return SequenceMatcher(None, normalise_team(a), normalise_team(b)).ratio() >= 0.85


def team_key(div, ev, side):
    tid = ev[side + "_id"]
    return f"{div}|uid:{tid}" if tid else f"{div}|lg:{ev['lg']}|{normalise_team(ev[side])}"


# ---------- evidence ----------

def _shift(d, k):
    return (date.fromisoformat(d) + timedelta(days=k)).isoformat()


def collect_evidence(events, results, fd, leagues, anchors):
    """Match each resulted fixture to at most one football-data match.

    leagues: {tournament id: div} known so far; anchors: {team key: fd team} confirmed so far.
    Returns (observations, unmatched reasons {event: reason} for fixtures in known leagues).
    """
    by_date = defaultdict(list)
    for m in fd:
        by_date[m[1]].append(m)
    obs, why, claims = [], {}, defaultdict(set)
    for eid in sorted(events):
        ev = events[eid]
        div = leagues.get(ev["lg"])
        res = results.get(eid)
        if res is None:
            if div:
                why[eid] = "no result saved"
            continue
        if ev["women"] or F.non_senior_tags(ev["home"]) or F.non_senior_tags(ev["away"]):
            if div:
                why[eid] = "women/youth/reserve side"
            continue
        hg, ag, hh, ah = res
        try:
            days = [_shift(ev["date"], k) for k in (-1, 0, 1)]
        except ValueError:
            continue
        cands = [m for d in days for m in by_date.get(d, ())
                 if m[4] == hg and m[5] == ag and (div is None or m[0] == div)
                 and (hh is None or ah is None or m[6] is None or m[7] is None or (m[6], m[7]) == (hh, ah))]
        good = []
        for m in cands:
            ok = []
            for side, fd_team in (("home", m[2]), ("away", m[3])):
                anchor = anchors.get(team_key(m[0], ev, side))
                if anchor is not None and anchor != fd_team:
                    ok = None
                    break
                ok.append(anchor == fd_team or similar(ev[side], fd_team))
            if ok is None or F.non_senior_tags(m[2]) or F.non_senior_tags(m[3]):
                continue
            if all(ok) or (div is not None and any(ok)):
                good.append(m)
        if len(good) != 1:
            if div:
                why[eid] = (f"ambiguous: {len(good)} football-data matches" if good else
                            "score+date match but names unlike" if cands else
                            "no football-data match with that date and score")
            continue
        m = good[0]
        fid = f"{m[0]}|{m[1]}|{m[2]}|{m[3]}"
        claims[fid].add((ev["home_id"] or ev["home"], ev["away_id"] or ev["away"]))
        obs.append({"event": eid, "lg": ev["lg"], "league": ev["league"], "div": m[0], "fd_match": fid,
                    "date": ev["date"], "sides": [[team_key(m[0], ev, "home"), ev["home"], m[2]],
                                                  [team_key(m[0], ev, "away"), ev["away"], m[3]]]})
    # one football-data match claimed by two different SportyBet pairings: trust neither
    obs = [o for o in obs if len(claims[o["fd_match"]]) == 1]
    return obs, why


def _merge(old, new):
    seen = {}
    for o in list(old) + list(new):
        seen.setdefault((o["event"], o["fd_match"]), o)
    return [seen[k] for k in sorted(seen)]


def _div_teams(fd):
    """{div: [{"team", "key", "last_date"}]} for the strict matcher's 'how' label."""
    last = {}
    for m in fd:
        for t in (m[2], m[3]):
            if m[1] > last.get((m[0], t), ""):
                last[(m[0], t)] = m[1]
    out = defaultdict(list)
    for (div, t), d in sorted(last.items()):
        out[div].append({"team": t, "key": normalise_team(t), "last_date": d})
    return out


def _how(name, fd_team, rows, on):
    cutoff = _shift(on, -F.RECENT_DAYS)
    row, how = F._find(name, [r for r in rows if r["last_date"] >= cutoff])
    return how if row is not None and row["team"] == fd_team else "score-confirmed"


def decide(obs, fd, as_of):
    """Turn observations into the map (leagues, teams, review)."""
    review = []
    # leagues
    lg_div = defaultdict(lambda: defaultdict(list))
    for o in obs:
        lg_div[o["lg"]][o["div"]].append(o)
    leagues = {}
    for lg in sorted(lg_div, key=lambda x: (len(x), x)):
        per = lg_div[lg]
        hard = F.SR_TOURNAMENT.get(lg)
        name = sorted({o["league"] or "" for os_ in per.values() for o in os_})
        if hard:
            mine = per.get(hard, [])
            if mine:
                leagues[lg] = {"div": hard, "how": "hard-coded", "n_confirmed": len(mine),
                               "first_seen": min(o["date"] for o in mine), "last_seen": max(o["date"] for o in mine)}
            other = {d: len(v) for d, v in per.items() if d != hard}
            if other:
                review.append({"kind": "league-confirmed-elsewhere", "league": lg, "names": name,
                               "div": hard, "other_divs": other})
            continue
        if len(per) == 1:
            div, os_ = next(iter(per.items()))
            dates = {o["date"] for o in os_}
            youth = any(F.non_senior_tags(n) for n in name)
            if len(os_) >= MIN_LEAGUE_FIXTURES and len(dates) >= MIN_LEAGUE_DATES and not youth:
                leagues[lg] = {"div": div, "how": "discovered", "n_confirmed": len(os_),
                               "first_seen": min(dates), "last_seen": max(dates)}
                continue
        review.append({"kind": "league-not-confirmed", "league": lg, "names": name,
                       "divs": {d: len(v) for d, v in sorted(per.items())}})
    for lg, div in F.SR_TOURNAMENT.items():
        leagues.setdefault(lg, {"div": div, "how": "hard-coded", "n_confirmed": 0, "first_seen": None, "last_seen": None})
    # teams: only from fixtures in a league mapped to the same division
    ev_by_key = defaultdict(lambda: defaultdict(set))
    names, dates = defaultdict(set), defaultdict(set)
    for o in obs:
        if leagues.get(o["lg"], {}).get("div") != o["div"]:
            continue
        for key, sname, fd_team in o["sides"]:
            ev_by_key[key][fd_team].add(o["fd_match"])
            names[key].add(sname)
            dates[key].add(o["date"])
    owners = defaultdict(set)
    for key, per in ev_by_key.items():
        for fd_team in per:
            owners[(key.split("|", 1)[0], fd_team)].add(key)
    div_rows, teams = _div_teams(fd), {}
    for key in sorted(ev_by_key):
        per, div = ev_by_key[key], key.split("|", 1)[0]
        base = {"key": key, "sporty_names": sorted(names[key])}
        if len(per) > 1:
            review.append({"kind": "team-maps-to-several", **base, "fd_teams": {t: len(v) for t, v in sorted(per.items())}})
            continue
        fd_team, fids = next(iter(per.items()))
        if len(owners[(div, fd_team)]) > 1:
            review.append({"kind": "several-teams-map-here", **base, "fd_team": fd_team, "div": div,
                           "rivals": sorted(owners[(div, fd_team)] - {key})})
            continue
        how = sorted({_how(n, fd_team, div_rows[div], max(dates[key])) for n in names[key]},
                     key=["score-confirmed", "core", "exact"].index)[0]
        if len(fids) < MIN_TEAM_FIXTURES:
            if how == "score-confirmed":
                review.append({"kind": "one-fixture-only", **base, "fd_team": fd_team, "div": div,
                               "fd_match": sorted(fids)[0]})
            continue
        teams[key] = {"fd_team": fd_team, "div": div, "sporty_names": sorted(names[key]), "n_confirmed": len(fids),
                      "first_seen": min(dates[key]), "last_seen": max(dates[key]), "how": how}
    # name index: lets a slate without team uids (older scrapes) reach a uid-keyed entry
    idx = defaultdict(set)
    for o in obs:
        for key, sname, _ in o["sides"]:
            if key in teams and leagues.get(o["lg"], {}).get("div") == o["div"]:
                idx[f"{o['div']}|lg:{o['lg']}|{normalise_team(sname)}"].add(key)
    name_idx = {k: next(iter(v)) for k, v in sorted(idx.items()) if len(v) == 1 and k not in teams}
    return {"version": VERSION, "built_at_date": str(as_of),
            "leagues": {k: leagues[k] for k in sorted(leagues, key=lambda x: (len(x), x))},
            "teams": teams, "names": name_idx, "review": review, "evidence": obs}


def fill_missing_ids(events):
    """Older slates carry no team uid: borrow it from another fixture with the same league+name
    (only when that name has exactly one uid), so one club never gets two keys."""
    seen = defaultdict(set)
    for e in events.values():
        for side in ("home", "away"):
            if e[side + "_id"]:
                seen[(e["lg"], normalise_team(e[side]))].add(e[side + "_id"])
    out = {}
    for k, e in events.items():
        e = dict(e)
        for side in ("home", "away"):
            ids = seen.get((e["lg"], normalise_team(e[side])), ())
            if not e[side + "_id"] and len(ids) == 1:
                e[side + "_id"] = next(iter(ids))
        out[k] = e
    return out


def build_map(events, results, fd, as_of, previous=None):
    """Two passes: similarity (+ previous confirmed teams) first, then the pass-1 map as anchors."""
    events = fill_missing_ids(events)
    prev_obs = (previous or {}).get("evidence") or []
    anchors = {k: v["fd_team"] for k, v in ((previous or {}).get("teams") or {}).items()}
    leagues = dict(F.SR_TOURNAMENT)
    for _ in range(2):
        known = {**leagues, **{lg: v["div"] for lg, v in ((previous or {}).get("leagues") or {}).items()
                               if v.get("how") == "discovered"}}
        obs_known, why = collect_evidence(events, results, fd, known, anchors)
        unknown = {k: e for k, e in events.items() if e["lg"] not in known}
        obs_disc, _ = collect_evidence(unknown, results, fd, {}, anchors)
        out = decide(_merge(prev_obs, obs_known + obs_disc), fd, as_of)
        anchors = {k: v["fd_team"] for k, v in out["teams"].items()}
        leagues = {lg: v["div"] for lg, v in out["leagues"].items()}
    return out, why


def write_atomic(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build the SportyBet -> football-data team/league map.")
    ap.add_argument("--data-root", required=True)
    ap.add_argument("--slates-root", required=True)
    ap.add_argument("--results-root", required=True)
    ap.add_argument("--as-of", required=True, help="YYYY-MM-DD written as built_at_date")
    ap.add_argument("--out", help="default <data-root>/football_data_uk/team_map.json")
    a = ap.parse_args(argv)
    date.fromisoformat(a.as_of)
    out = Path(a.out or Path(a.data_root) / "football_data_uk" / "team_map.json")
    previous = F.load_team_map_file(out)
    events, n_files, dates = read_slates(a.slates_root)
    payload, _ = build_map(events, read_results(a.results_root), load_fd(a.data_root), a.as_of, previous)
    write_atomic(out, payload)
    covered = sum(1 for e in events.values() if e["lg"] in payload["leagues"])
    disc = sum(1 for v in payload["leagues"].values() if v["how"] == "discovered")
    span = f"{dates[0]}..{dates[-1]}" if dates else "none"
    print(f"slates_read={n_files} dates={len(dates)} ({span}) fixtures_seen={len(events)} "
          f"in_covered_leagues={covered} confirmed_team_aliases={len(payload['teams'])} "
          f"discovered_leagues={disc} review_items={len(payload['review'])} -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
