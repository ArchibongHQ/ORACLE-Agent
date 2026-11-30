"""PR 9 (fix plan 2026-11-23 issue 15): the budgeted extra gismo pass in scrape_fixtures.py.

Budget / ordering / fail-open tests use a fake fetcher (no network). The parser tests
read the live captures saved under tools/fixtures/gismo/ (one per endpoint, probed
2026-11-24 on the no-auth host).
"""
import json
import time
from pathlib import Path

import pytest

try:
    import scrape_fixtures as sf
except ImportError:  # repo root on sys.path instead of tools/
    from tools import scrape_fixtures as sf

GISMO = Path(__file__).resolve().parent / "fixtures" / "gismo"


def _cap(name):
    return json.loads((GISMO / name).read_text(encoding="utf-8"))


IDS = [
    {"mid": "1", "season": 10, "home_uid": 100, "away_uid": 101, "home_id": 1000, "away_id": 1001, "referee_id": 5},
    {"mid": "2", "season": 10, "home_uid": 102, "away_uid": 103, "home_id": 1002, "away_id": 1003, "referee_id": None},
    {"mid": "3", "season": 20, "home_uid": 104, "away_uid": 105, "home_id": 1004, "away_id": 1005, "referee_id": 6},
]


# ------------------------------------------------------------------ budget env
@pytest.mark.parametrize("raw,want", [(None, 150), ("0", 0), ("-3", 0), ("40", 40), ("junk", 150)])
def test_budget_env(monkeypatch, raw, want):
    if raw is None:
        monkeypatch.delenv("ORACLE_GISMO_EXTRA_BUDGET", raising=False)
    else:
        monkeypatch.setenv("ORACLE_GISMO_EXTRA_BUDGET", raw)
    assert sf._gismo_extra_budget() == want


# ------------------------------------------------------------------ plan order
def test_plan_puts_each_season_doc_once_and_first():
    q = sf._gismo_extra_plan(IDS)
    season = [x for x in q if x.split("/")[0] in {f for f, _ in sf.GISMO_EXTRA_SEASON}]
    assert len(season) == 5 * 2                       # 5 season endpoints x 2 distinct seasons, no duplicates
    assert q[: len(season)] == season                 # every season doc before any per-match / per-team doc
    assert q[0] == "stats_season_referees/10" and q[1] == "stats_season_referees/20"   # hooked endpoints first
    assert q[2] == "stats_formtable/10/2"            # the first-half table (tabletype 2)
    rest = q[len(season):]
    assert rest[:2] == ["match_insights/1", "stats_match_get/1"]
    assert rest[-1] == "stats_team_transfers/105"     # per-team docs last
    assert len(q) == len(set(q))


# ------------------------------------------------------------------ budget exhausted
def test_budget_exhausted_skips_later_queries_without_raising():
    calls = []

    def fake(q):
        calls.append(q)
        if q.startswith("stats_formtable"):
            raise RuntimeError("boom")              # a failing endpoint never breaks the pass
        return {"q": q}

    q = sf._gismo_extra_plan(IDS)
    docs, tel = sf._gismo_extra_fetch(q, budget=4, fetch=fake)
    assert sorted(calls) == sorted(q[:4])            # only the first 4 are ever requested
    assert tel["requests"] == 4 and tel["skipped"] == len(q) - 4
    assert docs["stats_formtable/10/2"] is None and docs["stats_season_referees/10"] == {"q": "stats_season_referees/10"}
    assert not any(k.startswith("stats_team_transfers") for k in docs)


def test_budget_zero_fetches_nothing():
    docs, tel = sf._gismo_extra_fetch(["a/1", "b/2"], budget=0, fetch=lambda q: pytest.fail("fetched"))
    assert docs == {} and tel["requests"] == 0 and tel["skipped"] == 2


def test_wall_clock_cap_returns_without_waiting(monkeypatch):
    monkeypatch.setattr(sf, "_SB_PACE", 0.0)

    def slow(q):
        time.sleep(2.0)
        return {"q": q}

    t0 = time.perf_counter()
    docs, tel = sf._gismo_extra_fetch([f"x/{i}" for i in range(8)], budget=8, max_sec=0.3, fetch=slow)
    assert time.perf_counter() - t0 < 1.5
    assert tel["timed_out"] == 8 and docs == {}


def test_run_pass_off_at_budget_zero(monkeypatch):
    monkeypatch.setenv("ORACLE_GISMO_EXTRA_BUDGET", "0")
    rows = [{"eventId": "sr:match:1", "stats": {"form": {}}}]
    before = json.dumps(rows, sort_keys=True)
    assert sf._run_gismo_extra(rows) is None
    assert json.dumps(rows, sort_keys=True) == before   # flag off = byte-identical rows


def test_run_pass_attaches_and_never_touches_rows_without_stats(monkeypatch):
    monkeypatch.setenv("ORACLE_GISMO_EXTRA_BUDGET", "150")
    monkeypatch.setattr(sf, "_GISMO_EXTRA_IDS", {"sr:match:1": IDS[0], "sr:match:2": IDS[1]})
    seen = []
    monkeypatch.setattr(sf, "_gismo_doc", lambda q: seen.append(q) or None)
    rows = [{"eventId": "sr:match:1", "stats": {"form": {}}}, {"eventId": "sr:match:2", "stats": None}]
    tel = sf._run_gismo_extra(rows)
    assert tel is not None and tel["blocks"] == 0
    assert rows[1]["stats"] is None
    assert not any(q in ("match_insights/2", "stats_match_get/2") or "/102" in q or "/103" in q for q in seen)  # unenriched row: no requests


# ------------------------------------------------------------------ parsers (live captures, 2026-11-24)
# Real Madrid (uid 2829, _id 6494) v PSV (uid 2952, _id 6868), UCL season 140786, match 74166028, referee 92295.
RM_PSV = {"home_uid": 2829, "home_id": 6494, "away_uid": 2952, "away_id": 6868}


def test_referees_roster_record_has_no_card_counts():
    out = sf._parse_season_referees(_cap("stats_season_referees_140786.json"), 92295)
    assert out == {"referee_id": 92295, "on_roster": True, "roster_size": 5,
                   "referee_name": "Eskas, Espen", "referee_country": "Norway"}
    assert sf._parse_season_referees(_cap("stats_season_referees_140786.json"), 1) == \
        {"referee_id": 1, "on_roster": False, "roster_size": 5}
    assert sf._parse_season_referees(_cap("stats_season_referees_140786.json"), None) is None
    assert sf._parse_season_referees({}, 92295) is None


def test_formtable_is_the_first_half_table():
    out = sf._parse_formtable(_cap("stats_formtable_140786_2.json"), RM_PSV)
    assert out["home"] == {"fh_played": 4, "fh_won": 2, "fh_drawn": 2, "fh_lost": 0, "fh_gf": 5, "fh_ga": 2, "fh_pos": 6}
    assert out["away"]["fh_gf"] == 0 and out["away"]["fh_pos"] == 31
    assert out["league_fh_goals_pm"] == pytest.approx(1.625)
    # matched by _id alone too (the row carries both ids)
    assert sf._parse_formtable(_cap("stats_formtable_140786_2.json"), {"home_id": 6494})["home"]["fh_gf"] == 5
    assert sf._parse_formtable(_cap("stats_formtable_140786_2.json"), {"home_uid": 1}) is None


def test_league_summary_rates_are_0_to_1():
    out = sf._parse_league_summary(_cap("stats_season_leaguesummary_140786.json"))
    assert out["matches"] == 162 and out["over25_rate"] == pytest.approx(0.642)
    assert out["btts_rate"] == pytest.approx(0.5802) and out["yellow_pm"] == pytest.approx(627 / 162, abs=1e-4)
    assert sf._parse_league_summary({"matches": {"played": 0}}) is None


def test_top_cards_is_uid_keyed():
    out = sf._parse_top_cards(_cap("stats_season_topcards_140786.json"), RM_PSV)
    assert out == {"home": {"carded_players": 3, "yellow_total": 4, "red_total": 0},
                   "away": {"carded_players": 5, "yellow_total": 7, "red_total": 0}}
    # the team _id finds nothing: the uid is the key
    assert sf._parse_top_cards(_cap("stats_season_topcards_140786.json"), {"home_uid": 6494}) is None


def test_season_meta():
    out = sf._parse_season_meta(_cap("stats_season_meta_140786.json"))
    assert out["season_name"] == "UEFA Champions League 26/27" and out["cup"] is True
    assert "halftimetable" in out["coverage_true"] and "referee" in out["coverage_true"]


def test_match_insights_sorted_and_untagged():
    out = sf._parse_match_insights(_cap("match_insights_74166028.json"))
    assert 1 <= len(out) <= 10
    assert [x["relevancy"] for x in out] == sorted((x["relevancy"] for x in out), reverse=True)
    assert out[0]["insight"] == "t_ins_soc_pm_form_12_a_v2" and "[h1]" not in out[0]["text"]


def test_match_get():
    assert sf._parse_match_get(_cap("stats_match_get_74166028.json")) == {
        "neutralground": False, "round": 5, "week": 48, "manager_home": "Mourinho, Jose", "manager_away": "Bosz, Peter"}


def test_team_transfers_counts_recent_window():
    out = sf._parse_team_transfers(_cap("stats_team_transfers_2829.json"), 1795990000)
    assert out == {"in_total": 10, "in_recent": 1, "out_total": 10, "out_recent": 1}
    assert sf._parse_team_transfers({"transfers": {"in": [], "out": []}}) is None


# ------------------------------------------------------------------ p_sb
def test_p_sb_carried_on_each_outcome():
    d = json.loads((Path(__file__).resolve().parent / "fixtures" / "factscenter_event_74166028_trim.json")
                   .read_text(encoding="utf-8"))
    mk = sf._parse_all_markets(d["data"])
    one = mk[0]["outcomes"]
    assert [o["p_sb"] for o in one] == [0.859398, 0.08467, 0.055938]
    assert sum(o["p_sb"] for o in one) == pytest.approx(1.0, abs=1e-5)


def test_p_sb_absent_keeps_old_outcome_shape():
    old = {"markets": [{"id": 1, "name": "1X2", "outcomes": [{"id": "1", "desc": "Home", "odds": "1.5"}]}]}
    assert sf._parse_all_markets(old)[0]["outcomes"] == [{"id": "1", "desc": "Home", "odds": "1.5"}]
    for bad in ("x", None, "0", "1.5"):
        assert sf._p_sb({"probability": bad}) == {}


def test_attach_sets_only_non_empty_blocks(monkeypatch):
    ids = dict(RM_PSV, mid="74166028", season=140786, referee_id=92295)
    docs = {"stats_season_referees/140786": _cap("stats_season_referees_140786.json"),
            "stats_formtable/140786/2": _cap("stats_formtable_140786_2.json"),
            "stats_season_leaguesummary/140786": _cap("stats_season_leaguesummary_140786.json"),
            "stats_season_topcards/140786": _cap("stats_season_topcards_140786.json"),
            "stats_season_meta/140786": _cap("stats_season_meta_140786.json"),
            "match_insights/74166028": _cap("match_insights_74166028.json"),
            "stats_match_get/74166028": None,
            "stats_team_transfers/2829": _cap("stats_team_transfers_2829.json")}
    row = {"eventId": "sr:match:74166028", "kickoff_utc": "2026-11-24T20:00:00Z", "stats": {"form": {}}}
    n = sf._attach_gismo_extra([row], docs, {"sr:match:74166028": ids})
    assert n == 7
    st = row["stats"]
    assert {"referees", "formtable", "leagueSummary", "topCards", "seasonMeta", "matchInsights", "teamTransfers"} <= set(st)
    assert "matchGet" not in st and set(st["teamTransfers"]) == {"home"}


# ------------------------------------------------------------------ feature exposure + flagged hooks
def _hooks():
    try:
        from tools import hfpts_stats_story as story, stats_sidecar_features as feats
    except ImportError:
        import hfpts_stats_story as story, stats_sidecar_features as feats
    return story, feats


def test_referee_shrink(monkeypatch):
    story, _ = _hooks()
    row = {"referee": {"factor": 1.0, "ref_src": "none"},
           "sb_referee": {"games": 10, "cards_avg": 6.0, "league_cards_pm": 4.0}}
    monkeypatch.delenv("ORACLE_STATS_REFEREES", raising=False)
    assert story.referee_factor(row) == 1.0                                  # flag off: unchanged
    monkeypatch.setenv("ORACLE_STATS_REFEREES", "on")
    assert story.referee_factor(row) == pytest.approx(1 + 10 / 20 * 0.5)    # half-way to 1.5 after 10 games
    few = dict(row, sb_referee=dict(row["sb_referee"], games=1))
    assert 1.0 < story.referee_factor(few) < story.referee_factor(row)      # fewer games -> closer to the league
    wild = dict(row, sb_referee={"games": 400, "cards_avg": 40.0, "league_cards_pm": 4.0})
    assert story.referee_factor(wild) == story.REF_FACTOR_CLAMP[1]
    fd = dict(row, referee={"factor": 1.1, "ref_src": "football-data"})
    assert story.referee_factor(fd) == 1.1                                   # an empirical FD factor wins
    assert story.referee_factor({"referee": {}, "sb_referee": {"games": None}}) == 1.0   # today's feed: no counts


def test_fh_table_signal(monkeypatch):
    story, _ = _hooks()
    row = {"fh_table": {"league_fh_goals_pm": 1.625, "home": {"fh_played": 4, "fh_gf": 5, "fh_ga": 2},
                        "away": {"fh_played": 4, "fh_gf": 0, "fh_ga": 2}}}
    monkeypatch.delenv("ORACLE_STATS_FH_TABLE", raising=False)
    assert story.fh_table_signal(row) is None
    monkeypatch.setenv("ORACLE_STATS_FH_TABLE", "on")
    assert story.fh_table_signal(row) == pytest.approx((7 / 4 + 2 / 4) / (2 * 1.625))
    thin = {"fh_table": dict(row["fh_table"], away={"fh_played": 2, "fh_gf": 0, "fh_ga": 0})}
    assert story.fh_table_signal(thin) is None


def _event_with_extras():
    ids = dict(RM_PSV, mid="74166028", season=140786, referee_id=92295)
    docs = {"stats_season_referees/140786": _cap("stats_season_referees_140786.json"),
            "stats_formtable/140786/2": _cap("stats_formtable_140786_2.json"),
            "stats_season_leaguesummary/140786": _cap("stats_season_leaguesummary_140786.json")}
    ev = {"eventId": "sr:match:74166028", "home": "Real Madrid", "away": "PSV", "kickoff_utc": "2026-11-24T20:00:00Z",
          "stats": {"recentMatchDetails": {s: [{"venue": s, "gf": 1, "ga": 1, "date": "2026-11-01"}] * 6
                                           for s in ("home", "away")}}}
    sf._attach_gismo_extra([ev], docs, {"sr:match:74166028": ids})
    return ev


def test_sidecar_row_exposes_blocks_and_flag_off_signals_identical(monkeypatch):
    story, feats = _hooks()
    ev = _event_with_extras()
    row = feats.sidecar_row(ev)
    assert row["sb_referee"]["on_roster"] is True and row["sb_referee"]["games"] is None
    assert row["fh_table"]["home"]["fh_gf"] == 5 and row["sb_league_summary"]["matches"] == 162
    plain = feats.sidecar_row({**ev, "stats": {"recentMatchDetails": ev["stats"]["recentMatchDetails"]}})
    assert not {"sb_referee", "fh_table", "sb_league_summary"} & set(plain)   # no blocks -> the old row shape
    avg = {"goals_home": 1.4, "goals_away": 1.1, "shots": 12, "fouls": 11, "cards": 2, "corners": 5,
           "shots_on_target": 4, "offsides": 2}
    monkeypatch.delenv("ORACLE_STATS_FH_TABLE", raising=False)
    monkeypatch.delenv("ORACLE_STATS_REFEREES", raising=False)
    off = json.dumps(story.story_signals(row, avg, 0.1, 0.45), sort_keys=True, default=str)
    assert off == json.dumps(story.story_signals(plain, avg, 0.1, 0.45), sort_keys=True, default=str)
    monkeypatch.setenv("ORACLE_STATS_FH_TABLE", "on")
    assert "fh_table" in story.story_signals(row, avg, 0.1, 0.45)["HALVES"]
