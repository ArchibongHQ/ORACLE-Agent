"""Tests for the ORACLE goals directive engine (tools/goals_engine/).

Covers the three vendored directive modules: dynamic recommendation
thresholds (floors + three-part gate), the green/red flag inventory, and the
post-mortem floor recalibration loop. All tests are self-contained — they use
synthetic fixtures and never touch slate artifacts outside the repo.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "goals_engine"))

import oracle_goals_flags as gf  # noqa: E402
import oracle_goals_postmortem as pm  # noqa: E402
import oracle_goals_thresholds as thr  # noqa: E402


# ---------------------------------------------------------------- fixtures ---
def _row(**kw):
    base = {
        "fixture": "A v B", "competition": "League X",
        "o15": 85.0, "o25": 78.0, "ao3_win": 62.0, "ao3_push": 18.0, "ao3_loss": 20.0,
        "mk_o15": 80.0, "mk_o25": 70.0, "mk_win": 55.0,
        "p_mkt_o15": 0.0, "p_mkt_o25": 0.0,
        "ev_o15": 0.05, "ev_o25": 0.06, "ev_ao3": 0.10,
        "lam": 3.2, "move": "=core",
    }
    base.update(kw)
    return base


def _fx(**over):
    fx = {
        "slug": "fx", "teams": "A v B", "competition": "Test League",
        "stats": {
            "recentGoals": {"home": {"scored_avg": 1.8, "conceded_avg": 1.0, "n": 5},
                            "away": {"scored_avg": 1.2, "conceded_avg": 1.6, "n": 5}},
            "scoringConceding": {"home": {"btts_rate": 0.8}, "away": {"btts_rate": 0.7}},
            "overunder": {"home": {"over25_pct": 0.7, "over35_pct": 0.5},
                          "away": {"over25_pct": 0.6, "over35_pct": 0.5}},
            "h2h": {"matches": [{"home_goals": 2, "away_goals": 1}] * 5},
            "recentMatchDetails": {
                "home": [{"gf": 3, "ga": 1}] * 5,
                "away": [{"gf": 1, "ga": 2}] * 5,
            },
            "possessionValue": {"home": {"shots_on_target_avg": 4.0},
                                 "away": {"shots_on_target_avg": 4.0}},
            "standings": {},
        },
    }
    for k, v in over.items():
        fx["stats"][k] = v
    return fx


# ---------------------------------------------------------------- thresholds
def test_floors_default_when_rolling_thin() -> None:
    rows = [_row(), _row(), _row(), _row(), _row()]
    prof = {"League X": {"ou_samples": 3}}  # matches the rows' competition
    t = thr.compute_thresholds(rows, prof)
    assert t["global"] == {"o15": 80.0, "o25": 75.0, "ao3_win": 60.0}
    assert t["rolling_ok"] is False
    assert t["ci_widen"] == thr.CI_WIDEN
    assert t["defaults_src"] == "directive defaults"


def test_floor_updates_replace_defaults() -> None:
    rows = [_row() for _ in range(5)]
    t = thr.compute_thresholds(rows, {}, floor_updates={"o25": 68.7})
    assert t["defaults_src"] == "post-mortem recalibration"
    assert t["global"]["o25"] == 68.7
    assert t["global"]["o15"] == 80.0


def test_rolling_ok_uses_percentile() -> None:
    probs = [50.0, 55.0, 60.0, 65.0, 70.0, 75.0, 80.0, 90.0]
    rows = [_row(o25=p, competition="Hot League") for p in probs]
    prof = {"Hot League": {"ou_samples": 150}}
    t = thr.compute_thresholds(rows, prof)
    c = t["by_competition"]["Hot League"]
    assert c["rolling_ok"] is True
    assert c["o25"] == pytest.approx(67.5)  # p50 = (65+70)/2, numpy linear interpolation


def test_recommendation_gate_three_conditions() -> None:
    rows = [_row(), _row(), _row(), _row()]
    t = thr.compute_thresholds(rows, {})
    # edge 15pp over implied (80-65? mk_o25=70 -> edge 8), P 78 < floor 75? no, 78>=75 ok, EV>0
    hot = _row(fixture="Hot v Cold", o25=78.0, mk_o25=70.0, ev_o25=0.05)
    thr.apply_recommendations([hot], t)
    assert hot["rec"]["o25"] is True
    assert hot["rec"]["edges"]["o25"] == pytest.approx(8.0, abs=0.1)
    # floor failure: P below the floor kills the rec even with edge and EV
    low = _row(fixture="Low v Floor", o25=70.0, mk_o25=60.0, ev_o25=0.10)
    thr.apply_recommendations([low], t)
    assert low["rec"]["o25"] is False
    # EV failure: positive edge and P>=floor but negative EV
    noev = _row(fixture="No EV v Mkt", o25=80.0, mk_o25=70.0, ev_o25=-0.02)
    thr.apply_recommendations([noev], t)
    assert noev["rec"]["o25"] is False
    # edge failure: high P and EV but the market already prices it
    noedge = _row(fixture="Same v Market", o25=80.0, mk_o25=79.0, ev_o25=0.01)
    thr.apply_recommendations([noedge], t)
    assert noedge["rec"]["o25"] is False


def test_direct_implied_prob_used_when_present() -> None:
    rows = [_row() for _ in range(4)]
    t = thr.compute_thresholds(rows, {})
    r = _row(o25=78.0, p_mkt_o25=74.0, mk_o25=60.0, ev_o25=0.05)
    thr.apply_recommendations([r], t)
    # edge measured against the direct devig (74), not the NB proxy (60)
    assert r["rec"]["edges"]["o25"] == pytest.approx(4.0, abs=0.1)
    assert r["rec"]["o25"] is True


# --------------------------------------------------------------------- flags
PROF = {"ou25_obs": 0.62, "ou35_obs": 0.50, "btts_obs": 0.7}
SLATE = {"sot_median": 3.0, "att_p75": 1.4, "att_p90": 1.7,
         "def_p75": 1.4, "def_p90": 1.7, "n_teams": 8}


def test_green_flags_hot_fixture() -> None:
    fl = gf.directive_flags(_fx(), PROF, SLATE, 1.8, 1.0, 1.2, 1.6, 3.1,
                            {"relegation_battle": False})
    joined = " | ".join(fl["green"])
    assert "O1.5 combined 2.80>=2.5" in joined   # (1.8+1.0+1.2+1.6)/2
    assert "O2.5 combined 2.80>=3.0" not in joined
    assert "btts>=60% (0.80/0.70)" in joined
    assert "btts>=70% (0.80/0.70)" in joined
    assert "both concede>=1.0 (1.00/1.60)" in joined
    assert "league O2.5>=60% (62%)" in joined
    assert "O2.5 h2h 3+ 5/5" in joined
    assert "tempo SOT 1.33x slate" in joined
    assert "mkt line>=2.5 (3.10)" in joined


def test_quartile_flag_fires_for_mismatch_pair() -> None:
    # home top-quartile attack (1.8 >= 1.4), away bottom-quartile defence (1.6 >= 1.4)
    fl = gf.directive_flags(_fx(), PROF, SLATE, 1.8, 1.0, 1.2, 1.6, 3.0, {})
    assert "O2.5 topQ-att vs botQ-def" in fl["green"]


def test_red_flags_and_missing_inputs() -> None:
    fx = _fx(recentGoals={"home": {"scored_avg": 0.4, "conceded_avg": 0.6, "n": 5},
                           "away": {"scored_avg": 0.3, "conceded_avg": 0.5, "n": 5}},
              scoringConceding={"home": {"btts_rate": 0.2}, "away": {"btts_rate": 0.3}},
              recentMatchDetails={"home": [{"gf": 0, "ga": 1}] * 5,
                                   "away": [{"gf": 0, "ga": 1}] * 5},
              h2h={"matches": [{"home_goals": 0, "away_goals": 1}] * 5},
              overunder={"home": {"over25_pct": 0.3, "over35_pct": 0.1},
                          "away": {"over25_pct": 0.25, "over35_pct": 0.1}})
    prof = {"ou25_obs": 0.40, "ou35_obs": None, "btts_obs": None}
    fl = gf.directive_flags(fx, prof, {}, 0.4, 0.6, 0.3, 0.5, 1.9,
                            {"dead_rubber_risk": True})
    joined = " | ".join(fl["red"])
    assert "btts<=40% (0.20/0.30)" in joined
    assert "combined 0.90<=2.2" in joined
    assert "league O2.5<=45%" in joined
    assert "dead-rubber" in joined
    assert "h2h 0-1" in joined
    assert "last5 0-1 5/5" in joined
    assert fl["missing"] == ["xG", "injuries", "weather", "referee-tendency", "line-drift"]


def test_xg_and_keyplayer_flags() -> None:
    fl = gf.directive_flags(
        _fx(xg={"home": {"xgf": 1.9, "xga": 1.4}, "away": {"xgf": 1.6, "xga": 1.5}},
             availability={"home": {"keyPlayerPresent": 0}, "away": {"keyPlayerPresent": 1}}),
        PROF, {}, 1.8, 1.0, 1.2, 1.6, 3.0, {})
    assert "O2.5 xG xgf>=1.5/xga>=1.3" in " | ".join(fl["green"])
    assert "key-player-out" in fl["red"]
    assert "xG" not in fl["missing"] and "injuries" not in fl["missing"]


def test_slate_percentiles() -> None:
    fixtures = []
    for i in range(1, 9):  # 8 fixtures -> 16 teams, scored values 1..8 twice each
        fixtures.append({"stats": {"recentGoals": {
            "home": {"scored_avg": float(i), "conceded_avg": float(i), "n": 5},
            "away": {"scored_avg": float(9 - i), "conceded_avg": float(9 - i), "n": 5}}}})
    ctx = gf.slate_percentiles(fixtures)
    assert ctx["n_teams"] == 16
    assert ctx["att_p75"] == pytest.approx(6.25)  # numpy linear: 6 + 0.25*(7-6)
    assert ctx["att_p90"] == pytest.approx(7.5)
    assert ctx["def_p90"] == pytest.approx(7.5)


# ---------------------------------------------------------------- post-mortem
def _write(path: Path, obj) -> None:
    path.write_text(json.dumps(obj), encoding="utf-8")


def test_rec_str_joins_markets() -> None:
    r = _row()
    r["rec"] = {"o15": True, "o25": True, "ao3": False}
    assert thr.rec_str(r) == "O1.5+O2.5"
    r["rec"] = {}
    assert thr.rec_str(r) == "-"


def test_score_parser() -> None:
    assert pm._score({"home_goals": 2, "away_goals": 1}) == (2.0, 1.0)
    assert pm._score({"score": "2-1"}) == (2.0, 1.0)
    assert pm._score({"score": "0:1"}) == (0.0, 1.0)
    assert pm._score({}) == (None, None)
    assert pm._score({"score": "x-y"}) == (None, None)


def _postmortem_rows():
    rec_all = {"o15": True, "o25": True, "ao3": True,
               "edges": {"o15": 5.0, "o25": 8.0, "ao3_win": 4.0},
               "floors": {"o15": 80.0, "o25": 75.0, "ao3_win": 60.0}}
    rows = [_row(fixture="A v B", lam=3.0, o25=80.0, ao3_win=65.0,
                 rec={**rec_all, "o15": True}, flags_green=["g1", "g2"]),
            _row(fixture="C v D", lam=2.0, o25=76.0, ao3_win=61.0,
                 rec={**rec_all, "o15": False, "ao3": False},
                 flags_green=[])]
    rows += [_row(fixture=f"F{i} v G{i}", lam=3.0, o25=80.0, ao3_win=64.0,
                  rec=rec_all, flags_green=[]) for i in range(10)]
    return rows


def test_postmortem_scores_hits_errors_and_recalibrates(tmp_path, monkeypatch) -> None:
    rows = _postmortem_rows()
    results = [{"fixture": "A v B", "home_goals": 2, "away_goals": 2},   # total 4: WIN
               {"fixture": "C v D", "score": "0-1"}]                      # total 1: LOSS
    results += [{"fixture": f"F{i} v G{i}", "home_goals": 3, "away_goals": 1}
                for i in range(10)]                                       # total 4: WIN
    rp, rp_res = tmp_path / "rows.json", tmp_path / "res.json"
    rp_md, rp_fl = tmp_path / "pm.md", tmp_path / "floors.json"
    _write(rp, rows)
    _write(rp_res, results)
    # thresholds file supplies the floors the recalibration blends against
    _write(tmp_path / "oracle_thresholds_2026_09_22.json",
           {"global": {"o15": 80.0, "o25": 75.0, "ao3_win": 60.0}})
    monkeypatch.setattr(pm, "THRESH", str(tmp_path / "oracle_thresholds_2026_09_22.json"))
    monkeypatch.setenv("ORACLE_GOALS_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["pm", str(rp_res), str(rp),
                                      str(rp_md), str(rp_fl)])
    pm.main()
    floors = json.loads(rp_fl.read_text(encoding="utf-8"))
    # 11 winners each market: o15 probs all 85 -> (80+85)/2; o25 probs all 80 -> (75+80)/2;
    # ao3_win probs [65] + [64]*10 -> p50 64 -> (60+64)/2
    assert floors["o15"] == pytest.approx(82.5)
    assert floors["o25"] == pytest.approx(77.5)
    assert floors["ao3_win"] == pytest.approx(62.0)
    md = rp_md.read_text(encoding="utf-8")
    assert "| # | Fixture | Score | Total | O1.5? | O2.5? | AO3.0 W/P/L? | Error | Tag |" in md
    assert "A v B | 2-2 | 4 | HIT | HIT | WIN | -1.00" in md
    assert "C v D | 0-1 | 1 | MISS | MISS | LOSS | +1.00" in md
    assert "Threshold recalibration" in md
    assert "Market landed: O1.5 92%" in md  # 11/12


def test_postmortem_floor_held_when_winners_below_min(tmp_path, monkeypatch) -> None:
    rows = [_row(fixture="A v B", lam=3.0, o25=80.0, ao3_win=65.0,
                 rec={"o15": True, "o25": True, "ao3": True,
                      "edges": {"o15": 5.0, "o25": 8.0, "ao3_win": 5.0},
                      "floors": {"o15": 80.0, "o25": 75.0, "ao3_win": 60.0}})]
    results = [{"fixture": "A v B", "home_goals": 2, "away_goals": 1}]  # 3 goals: PUSH
    rp_res, rp_md, rp_fl = tmp_path / "res.json", tmp_path / "pm.md", tmp_path / "floors.json"
    rp = tmp_path / "rows.json"
    _write(rp, rows)
    _write(rp_res, results)
    _write(tmp_path / "oracle_thresholds_2026_09_22.json",
           {"global": {"o15": 80.0, "o25": 75.0, "ao3_win": 60.0}})
    monkeypatch.setattr(pm, "THRESH", str(tmp_path / "oracle_thresholds_2026_09_22.json"))
    monkeypatch.setenv("ORACLE_GOALS_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["pm", str(rp_res), str(rp), str(rp_md), str(rp_fl)])
    pm.main()
    floors = json.loads(rp_fl.read_text(encoding="utf-8"))
    assert floors == {"o15": 80.0, "o25": 75.0, "ao3_win": 60.0}  # held (1 winner < 8)
    md = rp_md.read_text(encoding="utf-8")
    assert "insufficient" in md


def test_postmortem_graceful_without_results(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(sys, "argv", ["pm", str(tmp_path / "missing.json")])
    pm.main()  # must not raise
    out = capsys.readouterr().out
    assert "post-mortem skipped" in out
    assert '"fixture"' in out  # schema hint printed