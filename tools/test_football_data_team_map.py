"""Offline tests for tools.football_data_team_map (synthetic data only)."""
import gzip
import json

from tools import football_data_team_map as M

G1 = "185"  # hard-coded Sportradar id for football-data G1


def fd(div, d, home, away, hg, ag, hthg=None, htag=None):
    return (div, d, home, away, hg, ag, hthg, htag)


def ev(eid, home, away, lg, d, hid=None, aid=None, league="L", women=False):
    return {"event": eid, "home": home, "away": away, "league": league, "lg": lg, "date": d,
            "home_id": hid, "away_id": aid, "women": women}


def greek():
    rows = [fd("G1", "2026-10-01", "Olympiakos", "PAOK", 2, 1, 1, 0),
            fd("G1", "2026-10-08", "Aris", "Olympiakos", 0, 0, 0, 0),
            fd("G1", "2026-10-08", "Volos", "Lamia", 1, 0, 0, 0)]
    events = {"e1": ev("e1", "Olympiacos Piraeus", "PAOK Thessaloniki", G1, "2026-10-02", "1", "2"),  # +1 day
              "e2": ev("e2", "Aris Thessaloniki", "Olympiacos Piraeus", G1, "2026-10-07", "3", "1")}   # -1 day
    results = {"e1": (2, 1, 1, 0), "e2": (0, 0, 0, 0)}
    return rows, events, results


def test_score_and_date_confirmation_with_one_day_tolerance():
    rows, events, results = greek()
    out, _ = M.build_map(events, results, rows, "2026-10-10")
    t = out["teams"]["G1|uid:1"]
    assert (t["fd_team"], t["n_confirmed"], t["how"]) == ("Olympiakos", 2, "score-confirmed")
    assert t["sporty_names"] == ["Olympiacos Piraeus"] and (t["first_seen"], t["last_seen"]) == ("2026-10-02", "2026-10-07")
    # PAOK / Aris have one fixture each: not confirmed, and not review-worthy (strict rules already resolve them)
    assert set(out["teams"]) == {"G1|uid:1"}
    assert out["names"] == {"G1|lg:185|olympiacos piraeus": "G1|uid:1"}
    assert not [r for r in out["review"] if r["kind"] == "one-fixture-only"]


def test_two_days_apart_or_wrong_score_never_matches():
    rows, events, results = greek()
    events["e1"]["date"] = "2026-10-03"  # two days after the football-data date
    out, why = M.build_map(events, results, rows, "2026-10-10")
    assert out["teams"] == {} and why["e1"] == "no football-data match with that date and score"
    rows, events, results = greek()
    results["e2"] = (0, 0, 1, 0)  # half-time disagrees
    assert M.build_map(events, results, rows, "2026-10-10")[0]["teams"] == {}


def test_single_fixture_goes_to_review_not_map():
    rows, events, results = greek()
    del events["e2"]
    out, _ = M.build_map(events, results, rows, "2026-10-10")
    assert out["teams"] == {}
    [r] = [r for r in out["review"] if r["kind"] == "one-fixture-only"]
    assert (r["key"], r["fd_team"]) == ("G1|uid:1", "Olympiakos")


def test_contradictions_go_to_review():
    rows = [fd("G1", "2026-10-01", "Asteras Tripolis", "Lamia", 1, 0), fd("G1", "2026-10-08", "Asteras Tripolis", "Volos", 2, 0),
            fd("G1", "2026-10-15", "Asteras Aktor", "Lamia", 3, 0), fd("G1", "2026-10-22", "Asteras Aktor", "Volos", 4, 0)]
    events = {f"e{i}": ev(f"e{i}", "Asteras", r[3], G1, r[1], "9", None) for i, r in enumerate(rows)}
    results = {f"e{i}": (r[4], r[5], None, None) for i, r in enumerate(rows)}
    out, _ = M.build_map(events, results, rows, "2026-11-01")
    assert "G1|uid:9" not in out["teams"]
    assert any(r["kind"] == "team-maps-to-several" and r["key"] == "G1|uid:9" for r in out["review"])
    # two SportyBet ids on one football-data team
    rows = [fd("G1", "2026-10-01", "Volos", "Lamia", 1, 0), fd("G1", "2026-10-08", "Volos", "Aris", 2, 0),
            fd("G1", "2026-10-15", "Volos", "PAOK", 3, 0), fd("G1", "2026-10-22", "Volos", "OFI", 4, 0)]
    events = {f"e{i}": ev(f"e{i}", "Volos NFC", r[3], G1, r[1], "7" if i < 2 else "8", None) for i, r in enumerate(rows)}
    results = {f"e{i}": (r[4], r[5], None, None) for i, r in enumerate(rows)}
    out, _ = M.build_map(events, results, rows, "2026-11-01")
    assert not [k for k in out["teams"] if k.startswith("G1|uid:")]
    assert {r["key"] for r in out["review"] if r["kind"] == "several-teams-map-here"} == {"G1|uid:7", "G1|uid:8"}


def scot(n_fix, n_dates=2, other=0):
    rows, events, results = [], {}, {}
    pairs = [("Stenhousemuir", "Peterhead"), ("Kelty Hearts", "Montrose"), ("Alloa", "Cove Rangers"),
             ("Inverness", "Queen of Sth"), ("East Fife", "Annan"), ("Stranraer", "Elgin")]
    for i in range(n_fix):
        d = f"2026-10-{1 + 7 * (i % n_dates):02d}"
        h, a = pairs[i]
        rows.append(fd("SC2", d, h, a, i, 0))
        events[f"s{i}"] = ev(f"s{i}", h + " FC", a, "999", d, league="League One")
        results[f"s{i}"] = (i, 0, None, None)
    for j in range(other):
        rows.append(fd("SC3", "2026-10-02", "Spartans", "Clyde", 9, 9))
        events[f"o{j}"] = ev(f"o{j}", "Spartans", "Clyde", "999", "2026-10-02")
        results[f"o{j}"] = (9, 9, None, None)
    return events, results, rows


def test_league_discovery_thresholds():
    out, _ = M.build_map(*scot(5), "2026-11-01")
    assert out["leagues"]["999"] == {"div": "SC2", "how": "discovered", "n_confirmed": 5,
                                     "first_seen": "2026-10-01", "last_seen": "2026-10-08"}
    out, _ = M.build_map(*scot(4), "2026-11-01")  # too few fixtures
    assert "999" not in out["leagues"] and any(r["league"] == "999" for r in out["review"] if "league" in r)
    out, _ = M.build_map(*scot(5, n_dates=1), "2026-11-01")  # one date only
    assert "999" not in out["leagues"]
    out, _ = M.build_map(*scot(5, other=1), "2026-11-01")  # one fixture confirmed in another division
    assert "999" not in out["leagues"]


def test_deterministic_and_incremental():
    rows, events, results = greek()
    a = M.build_map(events, results, rows, "2026-10-10")[0]
    b = M.build_map(dict(reversed(list(events.items()))), results, list(reversed(rows)), "2026-10-10")[0]
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    # re-run with only the first slate kept on disk: the old evidence keeps the entry alive
    again = M.build_map({"e1": events["e1"]}, results, rows, "2026-10-11", previous=a)[0]
    assert again["teams"]["G1|uid:1"]["n_confirmed"] == 2
    # new evidence contradicting it moves the entry to review
    rows2 = rows + [fd("G1", "2026-10-20", "Olympiakos Volou", "Lamia", 5, 0), fd("G1", "2026-10-27", "Olympiakos Volou", "Aris", 6, 0)]
    events2 = {"e3": ev("e3", "Olympiacos Piraeus", "Lamia", G1, "2026-10-20", "1"),
               "e4": ev("e4", "Olympiacos Piraeus", "Aris", G1, "2026-10-27", "1")}
    res2 = {"e3": (5, 0, None, None), "e4": (6, 0, None, None)}
    later = M.build_map(events2, res2, rows2, "2026-11-01", previous=a)[0]
    # the earlier anchor rejects the conflicting matches outright, so the map keeps its proven entry
    assert later["teams"]["G1|uid:1"]["fd_team"] == "Olympiakos"
    later = M.build_map(events2, res2, rows2, "2026-11-01", previous={"evidence": a["evidence"]})[0]
    assert "G1|uid:1" not in later["teams"]
    assert any(r["key"] == "G1|uid:1" and r["kind"] == "team-maps-to-several" for r in later["review"] if "key" in r)


def test_women_and_youth_events_never_used():
    rows, events, results = greek()
    events["e1"]["women"] = True
    events["e2"]["home"] = "Aris U21"
    out, why = M.build_map(events, results, rows, "2026-10-10")
    assert out["teams"] == {} and set(why.values()) == {"women/youth/reserve side"}


def test_cli_round_trip(tmp_path, capsys):
    root = tmp_path / "football_data_uk"
    root.mkdir()
    full = [{"div": r[0], "date": r[1], "home": r[2], "away": r[3], "played": True, "fthg": r[4], "ftag": r[5],
             "hthg": r[6], "htag": r[7]} for r in greek()[0]]
    with gzip.open(root / "matches.jsonl.gz", "wt", encoding="utf-8") as f:
        f.writelines(json.dumps(r) + "\n" for r in full)
    slates, res = tmp_path / "fixtures" / "archive", tmp_path / "results"
    slates.mkdir(parents=True)
    res.mkdir()
    def raw(eid, h, a, ko, hid, aid):
        return {"eventId": eid, "home": h, "away": a, "league": "Super League", "leagueId": f"sr:tournament:{G1}",
                "kickoff_utc": ko + "T18:00:00Z", "stats": {"teamProfiles": {"home": {"uid": hid, "sex": "m"},
                                                                             "away": {"uid": aid, "sex": "m"}}}}
    s1 = {"date": "2026-10-02", "events": [raw("e1", "Olympiacos Piraeus", "PAOK Thessaloniki", "2026-10-02", 1, 2)]}
    s2 = {"date": "2026-10-07", "events": [raw("e2", "Aris Thessaloniki", "Olympiacos Piraeus", "2026-10-07", 3, 1)]}
    for name, s in (("sportybet_2026-10-02.json.gz", s1), ("sportybet_2026-10-07.json.gz", s2),
                    ("sportybet_2026-10-07_copy.json.gz", s2)):
        (slates / name).write_bytes(gzip.compress(json.dumps(s).encode(), mtime=0))  # copy = same bytes
    (res / "results_2026-10-02.json").write_text(json.dumps({"results": [
        {"event_id": "e1", "home_goals": 2, "away_goals": 1, "home_goals_ht": 1, "away_goals_ht": 0},
        {"event_id": "e2", "home_goals": 0, "away_goals": 0, "home_goals_ht": None, "away_goals_ht": None}]}), encoding="utf-8")
    args = ["--data-root", str(tmp_path), "--slates-root", str(tmp_path / "fixtures"), "--results-root", str(res),
            "--as-of", "2026-10-10"]
    assert M.main(args) == 0
    line = capsys.readouterr().out
    assert "slates_read=2 dates=2 (2026-10-02..2026-10-07) fixtures_seen=2" in line
    assert "confirmed_team_aliases=1 discovered_leagues=0" in line
    first = (root / "team_map.json").read_text(encoding="utf-8")
    assert json.loads(first)["teams"]["G1|uid:1"]["fd_team"] == "Olympiakos"
    assert M.main(args) == 0 and (root / "team_map.json").read_text(encoding="utf-8") == first
    assert not list(root.glob("*.tmp"))
