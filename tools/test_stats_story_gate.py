"""PR 4b: the stats-v1 per-story gate (tools/stats_story_gate), its recalibration maps (applied in
tools/hfpts_stats_story.analyse_fixture) and the engine subtracting suspended stories. No network, no Claude.

Run: python -m pytest tools/test_stats_story_gate.py -q -p no:cacheprovider
"""
import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_stats_story as S  # noqa: E402
from tools import stats_story_gate as G  # noqa: E402
from tools import test_hfpts_stats_engine as TE  # noqa: E402
# shared fixtures: the priced 12 Nov snapshot, and the engine tests' env isolation (autouse here too)
from tools.test_hfpts_stats_engine import _env  # noqa: E402,F401
from tools.test_hfpts_stats_story import CONTRACT, row, snapshot  # noqa: E402,F401

OU = {"market_name": "Over/Under", "specifier": "total=2.5", "selection_desc": "Over 2.5"}


def _rows(spec, date="2026-11-10", p_fair=None, three=False):
    """[(p_stats, won)] -> decided gate rows (one fixture each)."""
    out = []
    for i, (p, won) in enumerate(spec):
        out.append({"date": date, "eventId": f"{date}-{i}", "rank": i + 1, "outcome": "win" if won else "loss",
                    "odds": 1.8, "ret": 0.8 if won else -1.0, "p_stats": p, "p_raw": p, "p_win": p, "p_push": 0.0,
                    "p_fair": p_fair, "three_way": three})
    return out


def _n(p, n, wins):
    return [(p, i < wins) for i in range(n)]


# ------------------------------------------------------------------ metrics
def test_ece_hit_claimed_and_log_loss_on_hand_built_legs():
    # bin 0.3: 10 legs, 4 won (|0.4-0.3| = 0.1); bin 0.8: 10 legs, 7 won (|0.7-0.8| = 0.1) -> ECE 0.1
    rows = _rows(_n(0.3, 10, 4) + _n(0.8, 10, 7), p_fair=0.5)
    m = G.chance_metrics(rows)
    assert m["n"] == 20 and m["hit"] == pytest.approx(0.55) and m["claimed"] == pytest.approx(0.55)
    assert m["ece"] == pytest.approx(0.1)
    want = (4 * -math.log(0.3) + 6 * -math.log(0.7) + 7 * -math.log(0.8) + 3 * -math.log(0.2)) / 20
    assert m["log_loss"] == pytest.approx(want) and m["log_loss_book"] == pytest.approx(math.log(2))
    assert m["log_loss_minus_book"] == pytest.approx(want - math.log(2))
    # refunds and half results are settled but never enter the chance metrics
    push = dict(rows[0], outcome="push", eventId="x")
    assert G.chance_metrics(rows + [push])["n"] == 20
    assert G.ece([0.95, 1.0], [1, 1]) == pytest.approx(0.025)       # p = 1.0 falls in the top bin


def test_return_vs_top39_uses_the_same_days_and_a_day_bootstrap():
    days = [f"2026-11-{d:02d}" for d in range(1, 11)]
    story = [r for d in days for r in _rows([(0.6, True), (0.6, False)], d)]          # +0.8 - 1 -> -0.1 per leg
    top = [dict(r, q=0.9) for d in days + ["2026-11-20"] for r in _rows([(0.9, True)], d)]   # +0.8 per leg
    rv = G.return_vs_top(story, top, n_boot=200)
    assert rv["days"] == 10 and rv["return"] == pytest.approx(-0.1) and rv["return_top39"] == pytest.approx(0.8)
    assert rv["diff"] == pytest.approx(-0.9) and rv["ci95"][0] == pytest.approx(-0.9)
    assert G.return_vs_top(story, [], n_boot=50)["diff"] is None


# ------------------------------------------------------------------ suspension
def test_fewer_than_100_decided_legs_never_suspends():
    status, why, w = G.gate(_rows(_n(0.9, 99, 0)))                 # every leg lost, still not evaluated
    assert status == "LIVE" and w is None and "needs 100" in why


def test_hit_rate_gap_threshold_is_strict():
    assert G.gate(_rows(_n(0.70, 100, 65)))[0] == "LIVE"          # exactly 5 pts below: not more than 5
    status, why, w = G.gate(_rows(_n(0.70, 100, 64)))
    assert status == "SUSPENDED" and "pts below claimed" in why and w["n"] == 100


def test_ece_threshold_is_strict_and_independent_of_the_hit_gap():
    # hit = claimed overall (no gap); ECE 0.06 exactly -> live; 0.08 -> suspended
    at = _rows(_n(0.3, 50, 18) + _n(0.8, 50, 37))
    assert G.chance_metrics(at)["ece"] == pytest.approx(0.06) and G.gate(at)[0] == "LIVE"
    over = _rows(_n(0.3, 50, 19) + _n(0.8, 50, 36))
    status, why, _ = G.gate(over)
    assert status == "SUSPENDED" and "ECE 0.080 > 0.06" in why and "pts below" not in why


def test_only_the_last_100_decided_legs_are_judged():
    old_bad = _rows(_n(0.9, 60, 0), date="2026-10-01")
    recent_ok = _rows(_n(0.7, 100, 70), date="2026-11-01")
    assert G.gate(old_bad + recent_ok)[0] == "LIVE"
    assert G.gate(recent_ok + _rows(_n(0.9, 60, 0), date="2026-11-15"))[0] == "SUSPENDED"


# ------------------------------------------------------------------ recalibration maps
def test_isotonic_fit_is_monotone_and_pools_violators():
    m = G.fit_isotonic([0.1, 0.2, 0.3, 0.4], [0, 1, 0, 1])
    x, y = m["knots"]
    assert m["kind"] == "isotonic" and x == sorted(x) and y == sorted(y)
    assert y == pytest.approx([0.0, 0.5, 0.5, 1.0])
    assert G.fit_isotonic([0.5, 0.6], [1, 1]) == {"kind": "identity"}


def test_temperature_fit_recovers_an_overconfident_model():
    rng = np.random.default_rng(3)
    z = rng.normal(0, 1.5, 6000)
    y = rng.random(6000) < 1 / (1 + np.exp(-z / 2.0))            # the truth is twice as unsure as the claim
    m = G.fit_temperature(1 / (1 + np.exp(-z)), y)
    assert m["kind"] == "temperature" and m["T"] == pytest.approx(2.0, rel=0.12)


def test_three_way_legs_are_the_1x2_markets():
    leg = lambda mn: {"book_as": {"market_name": mn}}
    assert S.three_way(leg("1X2")) and S.three_way(leg("1st Half - 1X2")) and S.three_way(leg("Corners 1X2"))
    assert not S.three_way(leg("1X2 & GG/NG")) and not S.three_way(leg("Over/Under")) and not S.three_way({})


def test_fit_story_map_splits_two_way_and_three_way():
    rows = _rows(_n(0.6, 30, 18)) + _rows(_n(0.5, 20, 6), date="2026-11-11", three=True)
    m = G.fit_story_map(rows)
    assert m["n"] == 50 and m["two_way"]["n"] == 30 and m["three_way"]["n"] == 20
    assert m["three_way"]["kind"] == "temperature" and m["two_way"]["kind"] in ("isotonic", "identity")


@pytest.mark.parametrize("val", [None, "", "off", "0", "true", "yes"])
def test_calibration_is_off_unless_the_flag_is_exactly_on(monkeypatch, val):
    if val is None:
        monkeypatch.delenv("ORACLE_STATS_CALIBRATION", raising=False)
    else:
        monkeypatch.setenv("ORACLE_STATS_CALIBRATION", val)
    iso = {"kind": "isotonic", "knots": [[0.0, 1.0], [0.0, 0.5]]}
    two = {"book_as": {"market_name": "Over/Under"}}
    assert S.calibrate(0.8, two, {"two_way": dict(iso, n=5000)}) is None


def test_analyse_fixture_ignores_a_full_map_when_the_flag_is_off(snapshot, monkeypatch):  # noqa: F811 (fixture)
    monkeypatch.delenv("ORACLE_STATS_CALIBRATION", raising=False)
    monkeypatch.setenv("ORACLE_STATS_BLEND", "off")        # the 23 Nov blend also keeps p_stats_raw; isolate the story map
    e, legs = max(snapshot, key=lambda x: len(x[1]))
    base = S.analyse_fixture(e, legs, row(), CONTRACT)
    big = {s: {"n": 900, "two_way": {"kind": "isotonic", "knots": [[0.0, 1.0], [0.0, 0.5]], "n": 900},
               "three_way": {"kind": "temperature", "T": 2, "n": 900}} for s in S.STORIES}
    out = S.analyse_fixture(e, legs, row(), CONTRACT, calib=big)
    assert [l.get("p_stats") for l in out["legs"]] == [l.get("p_stats") for l in base["legs"]]
    assert not any("p_stats_raw" in l for l in out["legs"] if not l.get("cap"))   # cap: 23 Nov corner cap


def test_calibration_is_applied_only_from_300_settled_legs(monkeypatch):
    monkeypatch.setenv("ORACLE_STATS_CALIBRATION", "on")
    iso = {"kind": "isotonic", "knots": [[0.0, 1.0], [0.0, 0.5]]}        # halves every chance
    two = {"book_as": {"market_name": "Over/Under"}}
    assert S.calibrate(0.8, two, {"two_way": dict(iso, n=299)}) is None
    q, kind = S.calibrate(0.8, two, {"two_way": dict(iso, n=300)})
    assert kind == "isotonic" and q == pytest.approx(0.4, abs=1e-3)
    three = {"book_as": {"market_name": "1X2"}}
    assert S.calibrate(0.8, three, {"two_way": dict(iso, n=900)}) is None     # 1X2 reads its own component
    q, kind = S.calibrate(0.8, three, {"three_way": {"kind": "temperature", "T": 2.0, "n": 300}})
    assert kind == "temperature" and q == pytest.approx(1 / (1 + math.exp(-math.log(4) / 2)))
    assert S.calibrate(0.8, two, None) is None and S.calibrate(0.8, two, {"two_way": {"kind": "x", "n": 999}}) is None


def test_analyse_fixture_applies_the_map_and_keeps_the_raw_chance(snapshot, monkeypatch):
    monkeypatch.setenv("ORACLE_STATS_CALIBRATION", "on")
    monkeypatch.setenv("ORACLE_STATS_BLEND", "off")        # the 23 Nov blend also keeps p_stats_raw; isolate the story map
    e, legs = max(snapshot, key=lambda x: len(x[1]))
    base = S.analyse_fixture(e, legs, row(), CONTRACT)
    shrink = {"kind": "isotonic", "knots": [[0.0, 1.0], [0.0, 0.9]]}
    small = {s: {"n": 299, "two_way": dict(shrink, n=299), "three_way": {"kind": "temperature", "T": 2, "n": 299}}
             for s in S.STORIES}
    same = S.analyse_fixture(e, legs, row(), CONTRACT, calib=small)
    assert [l.get("p_stats") for l in same["legs"]] == [l.get("p_stats") for l in base["legs"]]
    assert not any("p_stats_raw" in l for l in same["legs"] if not l.get("cap"))   # cap: 23 Nov corner cap
    big = {s: {"n": 300, "two_way": dict(shrink, n=300), "three_way": {"kind": "temperature", "T": 2, "n": 300}}
           for s in S.STORIES}
    out = S.analyse_fixture(e, legs, row(), CONTRACT, calib=big)
    by_key = {l["key"]: l for l in base["legs"]}
    cal = [l for l in out["legs"] if l.get("p_stats_raw") is not None]
    assert cal
    for l in cal:
        base_p = by_key[l["key"]].get("p_stats_raw") or by_key[l["key"]]["p_stats"]   # base may be corner-capped
        assert l["p_stats_raw"] == base_p and l["calibration"] in ("isotonic", "temperature")
        assert l["p_stats_win"] == pytest.approx(l["p_stats"] * (1 - l["p_stats_push"]), abs=2e-6)
        assert l["ev"] == pytest.approx(l["odds"] * l["p_stats_win"] + l["p_stats_push"] - 1, abs=1e-5 * l["odds"])
        if l["calibration"] == "isotonic":
            assert l["p_stats"] < l["p_stats_raw"]


# ------------------------------------------------------------------ loaders
def test_loaders_reject_missing_stale_and_future_files(tmp_path):
    p = tmp_path / "cal.json"
    assert G.load_calibration(p, today="2026-11-22") is None
    p.write_text(json.dumps({"version": 1, "as_of": "2026-11-20", "stories": {"GOALS": {"n": 1}}}), encoding="utf-8")
    assert G.load_calibration(p, today="2026-11-22") == {"GOALS": {"n": 1}}
    assert G.load_calibration(p, today="2026-11-24") is None                 # 4 days old: stale
    assert G.load_calibration(p, today="2026-11-19") is None                 # fitted after the board date
    p.write_text("{not json", encoding="utf-8")
    assert G.load_calibration(p, today="2026-11-22") is None
    s = tmp_path / "state.json"
    s.write_text(json.dumps({"version": 1, "as_of": "2026-11-22", "suspended": {"CARDS": {}}}), encoding="utf-8")
    assert G.load_state(s, today="2026-11-22")["suspended"] == {"CARDS": {}}
    assert G.load_state(s, today="2026-11-21") is None                       # a replay never reads a later state
    assert G.load_state(tmp_path / "none.json") is None


# ------------------------------------------------------------------ the nightly run, end to end
def _write_day(root, date, n, wins, p=0.8, story="GOALS"):
    legs, res, top = [], [], []
    for i in range(n):
        eid = f"{date}-{i}"
        won = i < wins
        legs.append({"eventId": eid, "odds": 1.5, "book_as": OU,
                     "stats": {"story": story, "p_stats": p, "p_stats_win": p, "p_stats_push": 0.0, "p_fair": 0.6}})
        top.append({"eventId": eid, "odds": 1.2, "book_as": OU, "v6": {"q": 0.7, "p_push": 0.0}})
        res.append({"event_id": eid, "home_goals": 2 if won else 0, "away_goals": 1 if won else 0})
    (root / "oracle_engine").mkdir(parents=True, exist_ok=True)
    (root / "results").mkdir(parents=True, exist_ok=True)
    (root / "oracle_engine" / f"method_{date}.json").write_text(
        json.dumps({"slips": {f"STATS_{story}": legs, "TOP39": top}}), encoding="utf-8")
    (root / "results" / f"results_{date}.json").write_text(json.dumps({"results": res}), encoding="utf-8")


def test_run_writes_state_and_maps_and_a_line_per_story(tmp_path):
    for d in range(1, 11):                                      # 10 days x 12 legs, claimed 80%, won 50%
        _write_day(tmp_path, f"2026-11-{d:02d}", 12, 6)
    _write_day(tmp_path, "2026-11-22", 12, 0)                    # the as-of day itself is never read
    state, calib = G.run(str(tmp_path), "2026-11-22", n_boot=200)
    g = state["stories"]["GOALS"]
    assert g["status"] == "SUSPENDED" and g["metrics"]["n"] == 120 and g["metrics"]["hit"] == pytest.approx(0.5)
    assert set(state["suspended"]) == {"GOALS"} and state["stories"]["BTTS"]["status"] == "LIVE"
    assert g["return_vs_top39"]["days"] == 10
    assert g["return_vs_top39"]["diff"] == pytest.approx((0.5 * 0.5 - 0.5) - (0.5 * 0.2 - 0.5))
    assert calib["stories"]["GOALS"]["two_way"]["n"] == 120 and calib["min_n"] == 300
    on_disk = G.load_state(tmp_path / "stats_story_state.json", today="2026-11-22")
    assert on_disk["suspended"]["GOALS"]["reason"].startswith("last 100 legs")
    assert G.load_calibration(tmp_path / "stats_calibration.json", today="2026-11-22")["GOALS"]["n"] == 120
    text = G.summary_text(state).splitlines()
    assert len(text) == 1 + len(S.STORIES) and "1 suspended (GOALS)" in text[0]
    assert text[1].startswith("GOALS SUSPENDED n=120 | hit 50.0% vs claimed 80.0%") and "ret vs TOP39" in text[1]
    assert any(t.startswith("BTTS LIVE n=0") for t in text)


# ------------------------------------------------------------------ the engine subtracts suspended stories
def test_engine_subtracts_suspended_stories_from_live(tmp_path, monkeypatch):
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"version": 1, "as_of": TE.DATE, "suspended": {
        "GOALS": {"reason": "last 100 legs: ECE 0.080 > 0.06"}, "NOT_A_STORY": {"reason": "x"}}}), encoding="utf-8")
    monkeypatch.setenv("HFPTS_STATS_STATE", str(state))
    monkeypatch.delenv("ORACLE_STATS_CALIBRATION", raising=False)
    # the gate drives selection only on the old line picker (ORACLE_STORY_MARKET=off, the rollback); the story selector
    # ignores it by owner decision 2026-11-29 - see test_story_selector_ignores_the_nightly_suspension below
    monkeypatch.setenv("ORACLE_STORY_MARKET", "off")
    _, slate, m = TE._run(tmp_path, live=["GOALS", "BTTS", "CORNERS"])
    assert m["stats"]["live_stories"] == ["BTTS", "CORNERS"]
    assert m["stats"]["gate"]["suspended"] == {"GOALS": "last 100 legs: ECE 0.080 > 0.06"}
    assert m["stats"]["gate"]["calibration_enabled"] is False
    assert m["stats"]["gate"]["calibration_loaded"] is False and m["stats"]["gate"]["state_as_of"] == TE.DATE
    assert m["slips_meta"]["STATS_GOALS"]["booked"] is False and "STATS_GOALS" not in m["slip_order"]
    assert all((r.get("stats") or {}).get("story") != "GOALS" for r in m["slips"]["STATS_BEST"])
    assert any("suspended by the PR 4b gate" in w and "GOALS" in w for w in slate["engineMeta"]["warnings"])


def test_story_selector_ignores_the_nightly_suspension(tmp_path, monkeypatch):
    """Owner 2026-11-29: the story selector picks the market the data supports; a calibration suspension is reported,
    never used to drop a story."""
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"version": 1, "as_of": TE.DATE, "suspended": {
        "GOALS": {"reason": "last 100 legs: ECE 0.080 > 0.06"}}}), encoding="utf-8")
    monkeypatch.setenv("HFPTS_STATS_STATE", str(state))
    monkeypatch.delenv("ORACLE_STATS_CALIBRATION", raising=False)
    monkeypatch.delenv("ORACLE_STORY_MARKET", raising=False)
    _, slate, m = TE._run(tmp_path, live=["GOALS", "BTTS", "CORNERS"])
    assert m["stats"]["live_stories"] == ["GOALS", "BTTS", "CORNERS"] and m["stats"]["gate"]["suspended"] == {}
