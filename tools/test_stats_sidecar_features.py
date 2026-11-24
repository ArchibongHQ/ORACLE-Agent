"""stats-v1 features from each fixture's own sidecar stats (primary) with the football-data.co.uk row blended in.

Run: python -m pytest tools/test_stats_sidecar_features.py -q -p no:cacheprovider
"""
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import stats_sidecar_features as F  # noqa: E402

NOW = dt.datetime(2026, 11, 22, 12, tzinfo=dt.timezone.utc)


def _rows(venue_seq, gf=2, ga=1, start="20/11/26", step_days=7):
    d0 = dt.datetime.strptime(start, "%d/%m/%y")
    return [{"venue": v, "gf": gf, "ga": ga, "htGf": 1, "htGa": 0,
             "date": (d0 - dt.timedelta(days=i * step_days)).strftime("%d/%m/%y")} for i, v in enumerate(venue_seq)]


def event(**kw):
    rmd = {"home": _rows(["home", "away"] * 2 + ["home"]), "away": _rows(["away", "home"] * 2 + ["away"], gf=1, ga=1)}
    gl = {"home": _rows(["home", "away"] * 8, start="20/10/26"), "away": _rows(["away", "home"] * 8, gf=1, ga=2, start="20/10/26")}
    e = {"eventId": "sr:match:1", "home": "A", "away": "B", "leagueId": "sr:tournament:9", "kickoff_utc": "2026-11-22T15:00:00Z",
         "xg": {"home": {"xgf": 1.6, "xga": 1.0, "src": "understat"}, "away": {"xgf": 1.1, "xga": 1.4, "src": "fotmob"}},
         "stats": {"recentMatchDetails": rmd, "recentMatchDetails_goals_long": gl,
                   "specialsRecent": {"home": {"n": 10, "for": {"corners": 6.0, "shots": 14.0, "sot": 5.0, "fouls": 11.0,
                                                                "yellow": 2.0, "red": 0.1},
                                               "against": {"corners": 4.0, "shots": 10.0, "sot": 3.5, "fouls": 12.0,
                                                           "yellow": 1.8, "red": 0.0}}},
                   "possessionValue": {"away": {"shots_on_target_avg": 4.0, "shots_off_target_avg": 5.0,
                                                "shots_blocked_avg": 2.0}},
                   "recentCorners": {"away": 4.4}, "recentCornersAgainst": {"away": 5.1},
                   "disciplinary": {"away": {"yellow_avg": 2.4, "red_avg": 0.2}},
                   "congestion": {"home": {"rest_days": 4.0}, "away": {"rest_days": 7.0}},
                   "league": {"goals_ft_avg": 2.9, "goals_p1_avg": 1.2, "corners_avg": 10.0, "shots_avg": 25.0,
                              "sot_avg": 8.6, "fouls_avg": 23.0, "yellow_avg": 4.0, "red_avg": 0.2},
                   "standings": {"home": {"played": 10, "points": 22}, "away": {"played": 10, "points": 11}},
                   "h2h": {"matches": [{"uts": (NOW - dt.timedelta(days=200 * i)).timestamp(), "home_goals": 2,
                                        "away_goals": i % 2} for i in range(1, 6)]}}}
    e.update(kw)
    return e


def test_sidecar_row_venue_split_from_25_rows_and_no_age_cut():
    r = F.sidecar_row(event(), "2026-11-22T05:00:00Z", NOW)
    h = r["venue_home"]
    assert h["venue_split"] is True and h["n"] == 10            # 3 + 8 home rows within 120 days -> last 10 at home
    assert h["last10"]["gf"] == 2.0 and h["src"] == "sidecar"
    old = event()
    for side in ("home", "away"):
        for m in old["stats"]["recentMatchDetails_goals_long"][side]:
            m["date"] = "01/01/25"                                # old rows are still used (owner 22 Nov: no age cut)
    assert F.sidecar_row(old, None, NOW)["venue_home"]["n"] == 10
    short = event()
    short["stats"].pop("recentMatchDetails_goals_long")
    h2 = F.sidecar_row(short, None, NOW)["venue_home"]
    assert h2["n"] == 5 and h2["venue_split"] is False          # 3 home rows < 5 -> last 5 of any venue


def test_team_season_figures_when_there_are_no_match_rows():
    e = event()
    e["stats"].pop("recentMatchDetails"); e["stats"].pop("recentMatchDetails_goals_long")
    e["stats"]["scoringConceding"] = {"home": {"matches": 4, "scored_avg": 1.75, "conceded_avg": 0.5}}
    e["stats"]["standings"] = {"away": {"played": 8, "gf": 6, "ga": 12, "points": 7}}
    r = F.sidecar_row(e, None, NOW)
    h, a = r["venue_home"], r["venue_away"]
    assert (h["n"], h["last10"]["gf"], h["goals_src"]) == (4, 1.75, "season scoringConceding")
    assert (a["n"], a["last10"]["ga"], a["goals_src"]) == (8, 1.5, "season standings")


def test_counts_prefer_specials_then_fallbacks():
    r = F.sidecar_row(event(), None, NOW)
    h, a = r["venue_home"]["last10"], r["venue_away"]["last10"]
    assert h["corners_for"] == 6.0 and h["corners_for_n"] == 10 and h["fouls_drawn"] == 12.0
    assert a["shots_for"] == 11.0 and a["sot_for"] == 4.0          # possessionValue on + off + blocked
    assert a["corners_against"] == 5.1 and a["yellow_for"] == 2.4
    assert a["shots_against"] is None and a["fouls_committed"] is None


def test_xg_provenance_weights_and_mirrored_proxy():
    r = F.sidecar_row(event(), None, NOW)
    assert r["venue_home"]["last10"]["xg_w"] == 0.5 and r["venue_home"]["last10"]["xg_src"] == "real"
    mir = event(xg={"home": {"xgf": 1.2, "xga": 1.3, "src": "gismo-proxy"},
                    "away": {"xgf": 1.3, "xga": 1.2, "src": "gismo-proxy"}})
    lt = F.sidecar_row(mir, None, NOW)["venue_home"]["last10"]
    assert lt["xg_kind"] == "mirrored" and lt["xg_w"] == 0.0 and lt["xg_src"] == "proxy_shots"   # fix plan issue 5
    px = event(xg={"home": {"xgf": 1.2, "xga": 1.0, "src": "gismo-proxy"},
                   "away": {"xgf": 1.3, "xga": 1.6, "src": "gismo-proxy"}})
    assert F.sidecar_row(px, None, NOW)["venue_home"]["last10"]["xg_w"] == 0.25


def test_per_number_copy_from_the_opponent_gets_zero_weight():
    """Finding A (23 Nov): a gismo-proxy side whose xga equals the opponent's real xgf is a copy, not a measure."""
    half = event(xg={"home": {"xgf": 2.5, "xga": 0.9, "src": "google_ai"},
                     "away": {"xgf": 1.1, "xga": 2.5, "src": "gismo-proxy"}})
    r = F.sidecar_row(half, None, NOW)
    a, h = r["venue_away"]["last10"], r["venue_home"]["last10"]
    assert a["xg_kind"] == "copied" and a["xg_w"] == 0.0 and a["xg_src"] == "proxy_shots"
    assert h["xg_kind"] == "proxy_shots" and h["xg_w"] == 0.25      # real side, opponent not real: unchanged rule
    real = event(xg={"home": {"xgf": 1.4, "xga": 0.9, "src": "understat"},
                     "away": {"xgf": 0.9, "xga": 1.4, "src": "understat"}})     # equal by chance, both measured
    assert F.sidecar_row(real, None, NOW)["venue_home"]["last10"]["xg_w"] == 0.5


def test_merge_never_brings_a_derived_pair_back_with_weight():
    sc = {"last10": {"xg_for": 1.0, "xg_for_n": 5, "xg_against": 1.0, "xg_against_n": 5, "xg_src": "none",
                     "xg_kind": "none", "xg_w": 0.0}, "consistency": {}, "n": 5}
    fd = {"last10": {"xg_for": 1.3, "xg_for_n": 8, "xg_against": 1.2, "xg_against_n": 8, "xg_src": "mirrored"},
          "consistency": {}, "n": 8}
    out = F._merge_block(sc, fd)["last10"]
    assert out["xg_kind"] == "mirrored" and out["xg_w"] == 0.0


def test_league_averages_h1_share_h2h_and_table():
    r = F.sidecar_row(event(), None, NOW)
    la = r["league_avg"]
    assert round(la["goals_home"] + la["goals_away"], 4) == 2.9 and la["corners"] == 5.0 and la["cards"] == 2.2
    assert r["h1_share"] == round(min(0.5, max(0.38, 1.2 / 2.9)), 4)
    x = F.extras(event(), NOW)
    assert x["h2h"]["n"] == 5 and 0 <= x["h2h"]["share"]["over_2_5"] <= 1
    assert x["ppg"] == {"home": 2.2, "away": 1.1, "diff": 1.1}
    far = event()
    far["stats"]["h2h"]["matches"] = [{"uts": (NOW - dt.timedelta(days=365 * 8)).timestamp(), "home_goals": 1,
                                       "away_goals": 1}] * 5      # E11: older than 6 years
    assert F.extras(far, NOW)["h2h"] == {}


def _fd(gf=1.0, n=10, xg_src="proxy_shots"):
    blk = lambda g: {"n": n, "last10": {"gf": g, "gf_n": n, "ga": 1.0, "ga_n": n, "xg_for": 1.0, "xg_for_n": n,
                                        "xg_against": 1.0, "xg_against_n": n, "xg_src": xg_src, "hf": None,
                                        "fouls_committed": 12.0, "fouls_committed_n": n},
                     "consistency": {"share": {"over_2_5": 0.2}, "share_n": {"over_2_5": n}},
                     "rest": {"days_since_last": 3.0}}
    return {"div": "E0", "venue_home": blk(gf), "venue_away": blk(gf), "data_version": "abc@2026-11-15",
            "referee": {"factor": 1.2, "ref_src": "empirical"}, "match_how": "map"}


def test_sidecar_is_primary_and_football_data_is_blended_in():
    row, src = F.pick_row(_fd(gf=1.0), event(), 5, "2026-11-22T05:00:00Z", NOW)
    assert src == "sidecar+football-data" and row["div"] == "E0"
    h = row["venue_home"]
    assert h["last10"]["gf"] == 1.5 and h["last10"]["gf_n"] == 10    # (2.0 x 10 + 1.0 x 10) / 20
    assert h["last10"]["fouls_committed"] == round((11.0 * 10 + 12.0 * 10) / 20, 4)
    assert h["last10"]["xg_src"] == "real" and h["last10"]["xg_for"] == 1.6   # sidecar real xG beats FD proxy
    assert row["referee"]["factor"] == 1.2 and h["rest"]["days_since_last"] == 4.0
    assert row["data_version"].startswith("sidecar:") and "+fd:abc@" in row["data_version"]
    px = event(xg={})
    row2, _ = F.pick_row(_fd(xg_src="real"), px, 5, None, NOW)
    assert row2["venue_home"]["last10"]["xg_src"] == "real" and row2["venue_home"]["last10"]["xg_w"] == 0.5


def test_sidecar_alone_football_data_alone_and_no_stats():
    row, src = F.pick_row(None, event(), 5, None, NOW)
    assert src == "sidecar" and row["stats_src"] == "sidecar"
    empty = event(stats={}, xg={})
    row, src = F.pick_row(_fd(), empty, 5, None, NOW)
    assert src == "football-data" and row["venue_home"]["last10"]["gf"] == 1.0
    assert F.pick_row(None, empty, 5, None, NOW) == (None, "none")


def test_entity_mismatch_refuses_the_sidecar_stats():
    bad = event()
    bad["stats"].update(entityMismatch=True, entityMismatchSides=["home"],
                        teamProfiles={"home": {"name": "Completely Other FC Women"}})
    bad["home"] = "Real Club"
    if F.entity_mismatch(bad):
        row, src = F.pick_row(None, bad, 5, None, NOW)
        assert src == "entity_mismatch" and "E12" in row["no_stats_reason"]
        row, src = F.pick_row(_fd(), bad, 5, None, NOW)
        assert src == "football-data"


def test_h2h_of_survives_junk_uts():
    """A meeting with an out-of-range uts (ms epoch) must fall back to its date, not raise OSError (replay 2026-11-14)."""
    now = dt.datetime(2026, 11, 14, tzinfo=dt.timezone.utc)
    ms = [{"home_goals": 2, "away_goals": 1, "uts": 1.7e12, "date": "2026-05-01"} for _ in range(3)]
    assert F.h2h_of({"stats": {"h2h": {"matches": ms}}}, now).get("n") == 3


def test_h2h_of_negative_uts_is_old_not_recent():
    """Live 2026-11-14 data: Austria v Ireland carried uts=-196239600 (13/10/1963). Windows fromtimestamp raises OSError on
    negative values; the meeting must be read as 1963 (older than H2H_YEARS, dropped), never as 'now'."""
    now = dt.datetime(2026, 11, 14, tzinfo=dt.timezone.utc)
    old = {"home_goals": 9, "away_goals": 9, "uts": -196239600, "date": "13/10/63"}
    recent = [{"home_goals": 2, "away_goals": 1, "uts": 1.76e9, "date": "2025-11-01"} for _ in range(3)]
    h = F.h2h_of({"stats": {"h2h": {"matches": [old] + recent}}}, now)
    assert h.get("n") == 3 and h["share"]["over_2_5"] == 1.0   # the 18-goal 1963 game would have made n=4 / skewed shares
