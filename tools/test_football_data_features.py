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
            bad.write_text("{not json" if bad.name == "bad.json" else "[1, 2]", encoding="utf-8")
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
    slate.write_text(json.dumps({"events": events}), encoding="utf-8")
    assert F.main(["--data-root", str(tmp_path), "--slate", str(slate), "--as-of", "2026-10-10"]) == 0
    line = capsys.readouterr().out
    assert "fixtures=2 matched=1 unmatched=1 covered_leagues=1 match_rate_covered=100.0%" in line
    out = json.loads((root / "features_2026-10-10.json").read_text(encoding="utf-8"))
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
    slate.write_text(json.dumps({"events": events}), encoding="utf-8")
    assert F.main(["--data-root", str(tmp_path), "--slate", str(slate), "--as-of", "2026-10-10"]) == 0
    out = json.loads((root / "features_2026-10-10.json").read_text(encoding="utf-8"))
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


# ---------------------------------------------------------------- venue-split layer (PR 2)
def mv(date, time, home, away, hg, ag, **kw):
    """Full-detail synthetic match (UK local time)."""
    row = m(date, home, away, hg, ag)
    row.update(time=time, season="2627", hthg=kw.pop("hthg", None), htag=kw.pop("htag", None))
    row.update({k: kw.get(k) for k in ("hy", "ay", "hr", "ar", "hf", "af", "hs", "as_", "hst", "ast", "hc", "ac", "hxg", "axg")})
    return row


def fx(matches, kickoff, home="A", away="B", extra=None):
    ctx = F.build_context(matches, "2026-12-31", None)
    return F.build_fixture_features(ctx, {"div": "E0", "team": home}, {"div": "E0", "team": away}, kickoff, extra)


def test_cut_is_kickoff_datetime_not_date():
    ms = [mv("2026-11-01", "15:00", "A", "X", 1, 0), mv("2026-11-08", "12:30", "A", "Y", 2, 0),  # earlier same day: in
          mv("2026-11-08", "15:00", "A", "Z", 3, 0),  # exactly at kickoff (UTC 15:00 = London 15:00 in Nov): out
          mv("2026-11-08", "17:30", "A", "W", 4, 0), mv("2026-11-08", None, "A", "V", 5, 0),  # later / no time: out
          mv("2026-11-09", "15:00", "A", "U", 6, 0)]
    v = fx(ms, "2026-11-08T15:00:00Z")["venue_home"]
    assert v["n"] == 2 and v["last10"]["gf"] == 1.5 and v["last_match_date"] == "2026-11-08"
    assert v["rest"]["days_since_last"] == pytest.approx(2.5 / 24, abs=1e-2)  # 12:30 -> 15:00
    assert v["rest"]["matches_prev_14d"] == 2
    # a kickoff one minute later admits the 15:00 match; summer time shifts London 15:00 to 14:00 UTC
    assert fx(ms, "2026-11-08T15:01:00Z")["venue_home"]["n"] == 3
    summer = [mv("2026-07-08", "15:00", "A", "Z", 3, 0)]
    assert fx(summer, "2026-07-08T14:00:00Z")["venue_home"]["n"] == 0
    assert fx(summer, "2026-07-08T14:01:00Z")["venue_home"]["n"] == 1
    assert fx(ms, "garbage") == {}


def test_venue_split_arithmetic_by_hand():
    ms = [  # A at home x2, A away x1 (must not enter A's home split); B away x2
        mv("2026-10-01", "15:00", "A", "X", 2, 1, hs=10, as_=6, hst=5, ast=2, hc=7, ac=3, hy=1, ay=2, hr=0, ar=1,
           hf=11, af=9, hthg=1, htag=0, hxg=1.8, axg=0.9),
        mv("2026-10-08", "15:00", "A", "Y", 0, 0, hs=8, as_=8, hst=2, ast=4, hc=5, ac=5, hy=3, ay=1, hr=1, ar=0,
           hf=13, af=10, hthg=0, htag=0, hxg=0.5, axg=0.6),
        mv("2026-10-15", "15:00", "Z", "A", 5, 5, hs=1, as_=1, hst=1, ast=1, hc=1, ac=1),
        mv("2026-10-02", "15:00", "X", "B", 1, 3, hs=9, as_=12, hst=3, ast=6, hc=4, ac=8, hy=2, ay=0, hr=0, ar=0,
           hf=12, af=8),
        mv("2026-10-09", "15:00", "Y", "B", 2, 2, hs=7, as_=9, hst=3, ast=4, hc=6, ac=6, hy=0, ay=2, hr=0, ar=0,
           hf=14, af=6)]
    f = fx(ms, "2026-10-20T15:00:00Z")
    h = f["venue_home"]["last10"]
    assert (h["gf"], h["ga"]) == (1.0, 0.5) and h["gf_n"] == 2
    assert (h["shots_for"], h["shots_against"], h["sot_for"], h["sot_against"]) == (9.0, 7.0, 3.5, 3.0)
    assert (h["corners_for"], h["corners_against"]) == (6.0, 4.0)
    assert (h["fouls_committed"], h["fouls_drawn"]) == (12.0, 9.5)
    assert (h["yellow_for"], h["yellow_against"], h["red_for"], h["red_against"]) == (2.0, 1.5, 0.5, 0.5)
    # booking points: match 1 own 1*10+0*25=10, match 2 own 3*10+1*25=55 -> 32.5 ; opp 2*10+25=45, 10 -> 27.5
    assert (h["bp_for"], h["bp_against"]) == (32.5, 27.5)
    assert (h["xg_for"], h["xg_against"], h["xg_src"]) == (1.15, 0.75, "real")
    a = f["venue_away"]["last10"]  # B's AWAY matches only
    assert (a["gf"], a["ga"], a["gf_n"]) == (2.5, 1.5, 2) and a["corners_for"] == 7.0
    assert f["venue_home"]["season"]["n"] == 2 and f["venue_away"]["rest"]["days_since_last"] == pytest.approx(11.04, abs=0.01)  # 09 Oct 15:00 BST = 14:00 UTC


def test_consistency_shares_and_n():
    ms = [mv(f"2026-09-{d:02d}", "15:00", "A", f"O{d}", hg, ag, hc=5, ac=5 if d % 2 else 6, hy=2, ay=1 + d % 3, hr=0, ar=0,
             hthg=1 if hg else 0, htag=0)
          for d, (hg, ag) in zip(range(1, 11), [(0, 0), (1, 0), (2, 1), (3, 0), (1, 1), (0, 2), (4, 1), (2, 2), (1, 0), (0, 1)])]
    c = fx(ms, "2026-10-20T15:00:00Z")["venue_home"]["consistency"]
    s = c["share"]
    assert c["n"] == 10 and c["share_n"]["over_2_5"] == 10
    # totals 0,1,3,3,2,2,5,4,1,1 -> over1.5: 6, over2.5: 4, over3.5: 2
    assert (s["over_1_5"], s["over_2_5"], s["over_3_5"]) == (0.6, 0.4, 0.2)
    assert s["btts"] == 0.4 and s["clean_sheet"] == 0.4 and s["win"] == 0.5 and s["team_scored"] == 0.7
    assert s["first_half_goals_over_0_5"] == 0.7
    assert s["match_corners_over_10_5"] == 0.5 and s["match_corners_over_9_5"] == 1.0 and s["team_corners_over_4_5"] == 1.0
    # cards = 2 + (1 + d%3): d=1..10 -> 4,5,3,4,5,3,4,5,3,4 -> >3.5: 7 of 10 ; >4.5: 3 of 10
    assert (s["match_cards_over_3_5"], s["match_cards_over_4_5"]) == (0.7, 0.3)
    few = fx(ms[:5], "2026-10-20T15:00:00Z")["venue_home"]["consistency"]
    assert few["n"] == 5 and few["share"]["over_2_5"] is None and few["share_n"]["over_2_5"] == 5  # < min_n -> not trusted


def test_watermark_present_and_changes_with_data(tmp_path):
    ms = [mv("2026-10-01", "15:00", "A", "B", 1, 0)]
    f1 = fx(ms, "2026-10-20T15:00:00Z")
    assert f1["data_version"] == f"{f1['data_sha']}@2026-10-01" and len(f1["data_sha"]) == 12
    f2 = fx(ms + [mv("2026-10-10", "15:00", "B", "A", 1, 0)], "2026-10-20T15:00:00Z")
    assert f2["data_sha"] != f1["data_sha"] and f2["latest_match_date"] == "2026-10-10"
    root = tmp_path / "football_data_uk"  # the manifest wins when present and is what the hash follows
    root.mkdir()
    (root / "manifest.json").write_text('{"files": {"a": 1}}', encoding="utf-8")
    s1 = F.data_sha(ms, tmp_path)
    (root / "manifest.json").write_text('{"files": {"a": 2}}', encoding="utf-8")
    assert F.data_sha(ms, tmp_path) != s1 and F.data_sha(ms, tmp_path / "nowhere") == F.data_sha(ms)


def test_proxy_fit_recovers_known_coefficients_and_tags():
    import random
    rnd = random.Random(7)
    ms = []
    for i in range(80):  # real xG = 0.25*SoT + 0.05*(shots-SoT) exactly
        st, off, ast = rnd.randint(1, 8), rnd.randint(0, 10), rnd.randint(1, 8)
        ms.append(mv("2026-08-%02d" % (1 + i % 28), "15:00", f"T{i}", f"U{i}", 1, 0, hs=st + off, hst=st, as_=ast + 3, ast=ast,
                     hxg=0.25 * st + 0.05 * off, axg=0.25 * ast + 0.05 * 3))
    a, b, n = F.fit_xg_proxy(ms, "2026-12-01")["E0"]
    assert a == pytest.approx(0.25, abs=1e-6) and b == pytest.approx(0.05, abs=1e-6) and n == 160
    assert "E0" not in F.fit_xg_proxy(ms, "2026-08-01")  # nothing before the as-of date: no fit, no leakage
    assert F.fit_xg_proxy(ms[:10], "2026-12-01")["E0"][:2] == F.PROXY_DEFAULT  # < 50 overlap rows -> defaults
    games = [mv("2026-09-01", "15:00", "A", "B", 1, 0, hxg=1.5, axg=0.5, hs=10, hst=4, as_=5, ast=1),
             mv("2026-09-08", "15:00", "A", "C", 1, 0, hs=10, hst=4, as_=5, ast=1),
             mv("2026-09-15", "15:00", "A", "D", 1, 0)]
    recs = F.build_context(games, "2026-12-01")["hist"][("E0", "A")]
    assert [r["xg_src"] for r in recs] == [("real", "real"), ("proxy_shots", "proxy_shots"), ("none", "none")]
    assert recs[1]["xg_for"] == pytest.approx(0.30 * 4 + 0.03 * 6) and recs[2]["xg_for"] is None
    blk = fx(games, "2026-10-20T15:00:00Z")["venue_home"]["last10"]
    assert blk["xg_src"] == "proxy_shots" and blk["xg_src_counts"] == {"real": 2, "proxy_shots": 2, "none": 2}
    assert fx(games[:1], "2026-10-20T15:00:00Z")["venue_home"]["last10"]["xg_src"] == "real"
    assert fx(games[2:], "2026-10-20T15:00:00Z")["venue_home"]["last10"]["xg_src"] == "none"


def test_referee_factor_from_table_and_fail_open():
    tables = ({"Premier League|a.taylor": {"shrunkRate": 4.5, "n": 40}}, {"Premier League": 4.0})
    r = F.referee_factor("Anthony Taylor", "E0", tables)
    assert r["ref_src"] == "empirical" and r["factor"] == 1.125 and r["n"] == 40
    for args in ((None, "E0", tables), ("Nobody Known", "E0", tables), ("Anthony Taylor", "E0", ({}, {})),
                 ("Anthony Taylor", "XX", tables)):
        assert F.referee_factor(*args)["factor"] == 1.0 and F.referee_factor(*args)["ref_src"] == "none"


def test_features_file_carries_new_keys_and_old_keys_intact(tmp_path):
    rows = [mv("2026-10-01", "15:00", "Arsenal", "Chelsea", 2, 0), mv("2026-10-08", "15:00", "Chelsea", "Arsenal", 1, 1)]
    root = tmp_path / "football_data_uk"
    root.mkdir()
    with gzip.open(root / "matches.jsonl.gz", "wt", encoding="utf-8") as f:
        f.writelines(json.dumps(r) + "\n" for r in rows)
    ev = {"eventId": "e1", "home": "Arsenal", "away": "Chelsea", "leagueId": "17", "kickoff_utc": "2026-10-10T14:00:00Z",
          "referee": {"name": "Anthony Taylor"}}
    slate = tmp_path / "s.json"
    slate.write_text(json.dumps({"events": [ev]}), encoding="utf-8")
    assert F.main(["--data-root", str(tmp_path), "--slate", str(slate), "--as-of", "2026-10-10"]) == 0
    feat = json.loads((root / "features_2026-10-10.json").read_text(encoding="utf-8"))["features"]["e1"]
    assert feat["venue_home"]["n"] == 1 and feat["venue_away"]["n"] == 1 and feat["fd_home"]["elo_n"] == 2
    assert feat["referee"]["ref_src"] == "none" and feat["data_version"].endswith("@2026-10-08")
