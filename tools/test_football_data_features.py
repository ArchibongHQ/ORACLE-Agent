"""Offline tests for tools.football_data_features (synthetic data only)."""
import gzip
import json

import pytest

from tools import football_data_features as F


def m(date, home, away, hg, ag, div="E0", **stats):
    row = {"div": div, "country": "England", "date": date, "time": None, "home": home, "away": away,
           "played": hg is not None, "fthg": hg, "ftag": ag}
    for k in ("hs", "as_", "hst", "ast", "hc", "ac", "hxg", "axg"):
        row[k] = stats.get(k)
    return row


def test_elo_update_by_hand():
    # E = 1/(1+10^(-60/400)) = 0.5854988; margin 2 -> G = 1.5; d = 20*1.5*(1-0.5854988) = 12.435036
    h, a = F.elo_update(1500, 1500, 2, 0)
    assert h == pytest.approx(1512.435036, abs=1e-5) and a == pytest.approx(1487.564964, abs=1e-5)
    # draw: d = 20*1*(0.5-0.5854988) = -1.709976 ; margin 3 -> G = 14/8
    assert F.elo_update(1500, 1500, 1, 1)[0] == pytest.approx(1498.290024, abs=1e-5)
    h3, _ = F.elo_update(1500, 1500, 0, 3)
    assert h3 == pytest.approx(1500 - 20 * 1.75 * 0.5854988, abs=1e-4)


def test_elo_1x2_level_teams_and_sum():
    ph, pd, pa = F.elo_1x2(1440, 1500)  # home edge cancels: level contest
    assert ph == pytest.approx(pa) and pd == pytest.approx(0.2588, abs=1e-3)
    ph, pd, pa = F.elo_1x2(1700, 1400)
    assert ph + pd + pa == pytest.approx(1.0) and ph > 0.7 and pd > 0


def test_no_look_ahead():
    base = [m("2026-01-01", "A", "B", 1, 0), m("2026-01-08", "B", "A", 2, 2)]
    t1 = F.build_team_table(base, "2026-01-10")
    later = base + [m("2026-01-10", "A", "B", 5, 0, hs=9), m("2026-02-01", "B", "A", 0, 4)]
    assert F.build_team_table(later, "2026-01-10") == t1
    assert t1["teams"]["E0|A"]["elo_n"] == 2 and t1["teams"]["E0|A"]["last_date"] == "2026-01-08"


def test_rolling_window_of_ten():
    rows = [m(f"2026-01-{d:02d}", "A", "B", d, 0) for d in range(1, 13)]  # A scores 1..12
    a = F.build_team_table(rows, "2026-02-01")["teams"]["E0|A"]
    assert a["gf"] == pytest.approx(sum(range(3, 13)) / 10) and a["gf_n"] == 10 and a["elo_n"] == 12
    assert F.build_team_table(rows, "2026-02-01")["teams"]["E0|B"]["ga"] == a["gf"]


def test_null_stats_stay_null():
    rows = [m("2026-01-01", "A", "B", 1, 0, hs=10, as_=4), m("2026-01-05", "B", "A", 0, 0),
            m("2026-01-09", "A", "B", None, None, hs=99)]  # unplayed row ignored
    a = F.build_team_table(rows, "2026-02-01")["teams"]["E0|A"]
    assert (a["shots_for"], a["shots_for_n"], a["shots_against"]) == (10.0, 1, 4.0)
    assert a["corners_for"] is None and a["corners_for_n"] == 0 and a["xg_for"] is None
    assert a["gf_n"] == 2


def table(names, div="E0", last="2026-10-01"):
    rows = [m(last, names[i], names[(i + 1) % len(names)], 1, 1, div=div) for i in range(len(names))]
    return F.build_team_table(rows, "2026-11-01")


def test_matcher_exact_core_and_refusals():
    t = table(["Middlesbrough", "Sheffield Utd", "Sheffield Weds", "Arsenal", "Man United"])
    h, a, how = F.match_fixture("Arsenal", "Manchester United", "sr:tournament:17", t)
    assert (h["team"], a["team"], how) == ("Arsenal", "Man United", "E0:exact+exact")
    h, _, how = F.match_fixture("Middlesbrough FC", "Arsenal", "17", t)
    assert h["team"] == "Middlesbrough" and how == "E0:core+exact"
    assert F.match_fixture("Sheffield", "Arsenal", "sr:tournament:17", t)[2].startswith("ambiguous")
    assert F.match_fixture("Arsenal", "Man United", "sr:tournament:999", t)[:2] == (None, None)
    # cross-country lookalike: an Argentine "Arsenal" fixture never joins the English club
    assert F.match_fixture("Arsenal", "Man United", "sr:tournament:155", t)[0] is None
    assert F.match_fixture("Arsenal", "Arsenal FC", "17", t)[2] == "both sides matched the same team"


def test_matcher_extra_word_naming_another_team_is_refused():
    t = table(["Independiente", "Ind. Rivadavia", "Lanus", "Galatasaray"], div="ARG")
    assert F.match_fixture("Independiente Rivadavia", "CA Lanus", "sr:tournament:155", t)[0] is None
    h, a, _ = F.match_fixture("CA Independiente", "CA Lanus", "sr:tournament:155", t)
    assert (h["team"], a["team"]) == ("Independiente", "Lanus")


def test_compact_as_of_is_normalised_no_look_ahead():
    rows = [m("2026-11-01", "A", "B", 1, 0), m("2026-11-08", "A", "B", 5, 0), m("2026-11-09", "B", "A", 3, 0)]
    t = F.build_team_table(rows, "20261108")
    assert t["as_of"] == "2026-11-08" and t == F.build_team_table(rows, "2026-11-08")
    assert t["teams"]["E0|A"]["elo_n"] == 1 and t["teams"]["E0|A"]["last_date"] == "2026-11-01"


def test_core_join_refused_when_only_generic_words_differ():
    t = table(["Dundee", "Celtic", "Hibernian"], div="SC0")
    h, _, how = F.match_fixture("Dundee United", "Celtic", "36", t)
    assert h is None and "generic" in how
    assert F.match_fixture("Dundee FC", "Celtic", "36", t)[0]["team"] == "Dundee"  # filler words still fine


def test_stale_teams_not_matchable():
    t = table(["Old Club", "Arsenal"], last="2025-01-01")
    assert F.match_fixture("Old Club", "Arsenal", "17", t)[0] is None


GREEK_MAP = {"leagues": {"999": {"div": "G1", "how": "discovered"}},
             "teams": {"G1|uid:1": {"fd_team": "Olympiakos", "div": "G1"},
                       "G1|lg:185|olympiakos b": {"fd_team": "Olympiakos", "div": "G1"}}}


def test_matcher_uses_map_first_and_fails_open(tmp_path):
    t = table(["Olympiakos", "Olympiakos Volou", "PAOK"], div="G1")
    assert F.match_fixture("Olympiacos Piraeus", "PAOK", "185", t)[0] is None  # strict rules refuse
    h, a, how = F.match_fixture("Olympiacos Piraeus", "PAOK", "185", t, GREEK_MAP, home_id=1)
    assert (h["team"], a["team"], how) == ("Olympiakos", "PAOK", "G1:map+exact")
    assert F.match_fixture("Olympiacos Piraeus", "PAOK", "185", t, GREEK_MAP, home_id=2)[0] is None  # other uid
    assert F.match_fixture("Olympiacos Piraeus", "PAOK", "999", t, GREEK_MAP, home_id=1)[2] == "G1:map+exact"
    # an older slate without uids reaches the uid entry through the name index
    named = {**GREEK_MAP, "names": {"G1|lg:185|olympiacos piraeus": "G1|uid:1"}}
    assert F.match_fixture("Olympiacos Piraeus", "PAOK", "185", t, named)[2] == "G1:map+exact"
    assert F.match_fixture("Olympiacos Piraeus", "PAOK", "185", t, GREEK_MAP)[0] is None
    for bad in (tmp_path / "missing.json", tmp_path / "bad.json", tmp_path / "list.json"):
        if bad.name != "missing.json":
            bad.write_text("{not json" if bad.name == "bad.json" else "[1, 2]")
        m = F.load_team_map_file(bad)
        assert m is None
        assert F.match_fixture("Olympiacos Piraeus", "PAOK", "185", t, m, home_id=1)[0] is None
        assert F.match_fixture("Olympiakos", "PAOK", "185", t, m)[2] == "G1:exact+exact"


def test_non_senior_side_never_joins_senior_team():
    t = table(["Arsenal", "Chelsea", "Villarreal B", "Olympiakos", "PAOK"])
    for name in ("Arsenal Women", "Arsenal (W)", "Arsenal U21", "Arsenal II", "Arsenal B", "Arsenal Reserves"):
        assert F.match_fixture(name, "Chelsea", "17", t)[0] is None, name
    # even when the map's uid points at the senior team, and for a name-keyed map entry
    m = {"leagues": {}, "teams": {"E0|uid:5": {"fd_team": "Arsenal", "div": "E0"},
                                  "E0|lg:17|olympiakos b": {"fd_team": "Olympiakos", "div": "E0"}}}
    assert F.match_fixture("Arsenal U21", "Chelsea", "17", t, m, home_id=5)[0] is None
    assert F.match_fixture("Olympiakos B", "PAOK", "17", t, m)[0] is None
    assert F.match_fixture("Villarreal CF B", "Chelsea", "17", t)[0]["team"] == "Villarreal B"  # same marker: fine
    assert F.non_senior_tags("Bodo/Glimt") == frozenset() and F.non_senior_tags("Jong Ajax") == {"y"}
    assert F.non_senior_tags("Willem II") == F.non_senior_tags("Boca Juniors") == frozenset()
    ev = {"eventId": "w1", "home": "Arsenal", "away": "Chelsea", "leagueId": "sr:tournament:17",
          "stats": {"teamProfiles": {"home": {"uid": 5, "sex": "f"}, "away": {"uid": 6, "sex": "f"}}}}
    refusals = {}
    assert F.features_for_slate([ev], t, refusals, m) == {} and refusals == {"w1": "women's fixture"}


def test_features_for_slate_and_cli_round_trip(tmp_path, capsys):
    rows = [m("2026-10-01", "Arsenal", "Chelsea", 2, 0, hs=12, as_=5), m("2026-10-08", "Chelsea", "Arsenal", 1, 1)]
    root = tmp_path / "football_data_uk"
    root.mkdir()
    with gzip.open(root / "matches.jsonl.gz", "wt", encoding="utf-8") as f:
        f.writelines(json.dumps(r) + "\n" for r in rows)
    events = [{"eventId": "e1", "home": "Arsenal FC", "away": "Chelsea", "leagueId": "sr:tournament:17"},
              {"eventId": "e2", "home": "Arsenal", "away": "Chelsea", "leagueId": "sr:tournament:2270"}]
    slate = tmp_path / "slate.json"
    slate.write_text(json.dumps({"events": events}))
    assert F.main(["--data-root", str(tmp_path), "--slate", str(slate), "--as-of", "2026-10-10"]) == 0
    line = capsys.readouterr().out
    assert "fixtures=2 matched=1 unmatched=1 covered_leagues=1 match_rate_covered=100.0%" in line
    out = json.loads((root / "features_2026-10-10.json").read_text())
    e1 = out["features"]["e1"]
    assert list(out["features"]) == ["e1"] and e1["match_how"] == "E0:core+exact"
    assert e1["fd_home"]["days_since_last"] == 2 and e1["fd_home"]["shots_for"] == 12.0
    assert e1["elo_p_home"] + e1["elo_p_draw"] + e1["elo_p_away"] == pytest.approx(1.0, abs=1e-3)
    assert not list(root.glob("*.tmp"))


def test_refusals_are_counted_by_reason_in_the_features_file(tmp_path, capsys):
    rows = [m("2026-10-01", "Arsenal", "Chelsea", 2, 0), m("2024-01-01", "Old Club", "Arsenal", 1, 0),
            {**m("2026-10-02", "Ghost", "Arsenal", None, None), "played": True},
            {**m("", "NoDate", "Arsenal", 1, 1), "date": None}]
    root = tmp_path / "football_data_uk"
    root.mkdir()
    with gzip.open(root / "matches.jsonl.gz", "wt", encoding="utf-8") as f:
        f.writelines(json.dumps(r) + "\n" for r in rows)
    ev = lambda i, h, a, lg: {"eventId": i, "home": h, "away": a, "leagueId": lg}  # noqa: E731
    events = [ev("a", "Arsenal", "Chelsea", "17"), ev("b", "Nobody", "Chelsea", "17"),
              ev("c", "Old Club", "Chelsea", "17"), ev("d", "Arsenal", "Chelsea", "999")]
    slate = tmp_path / "s.json"
    slate.write_text(json.dumps({"events": events}))
    assert F.main(["--data-root", str(tmp_path), "--slate", str(slate), "--as-of", "2026-10-10"]) == 0
    out = json.loads((root / "features_2026-10-10.json").read_text())
    assert out["refusals"]["by_reason"] == {"league not covered": 1, "no team": 1, "stale team": 1}
    assert out["refusals"]["skipped_rows"] == {"no_date": 1, "no_score": 1}
    assert "refused 3:" in capsys.readouterr().out


def test_load_matches_safe_never_raises(tmp_path):
    assert F.load_matches_safe(tmp_path)[0] == [] and "unusable" in F.load_matches_safe(tmp_path)[1]
    (tmp_path / "football_data_uk").mkdir()
    (tmp_path / "football_data_uk" / "matches.jsonl.gz").write_bytes(b"not gzip")
    assert F.load_matches_safe(tmp_path)[0] == []



def test_scottish_lower_tiers_are_mapped():
    assert F.SR_TOURNAMENT["207"] == "SC2" and F.SR_TOURNAMENT["209"] == "SC3"
