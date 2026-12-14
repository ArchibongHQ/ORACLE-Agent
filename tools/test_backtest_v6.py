"""Tests for tools/backtest_v6.py on small synthetic snapshots (no live data needed)."""
import gzip
import json
import os

import pytest

from tools import backtest_v6 as bt

REAL_ROOT = os.environ.get("ORACLE_DATA_ROOT", r"C:\Users\HP PC\Documents\ORACLE\ORACLE Agent\.tmp")


def _mk(mid, spec, outs):
    return {"id": mid, "name": "m", "specifier": spec,
            "outcomes": [{"id": str(i), "desc": d, "odds": str(o)} for i, (d, o) in enumerate(outs)]}


def _event(eid, league="Liga", home="A", away="B", extra=()):
    ms = [_mk("1", None, [("Home", 1.5), ("Draw", 4.0), ("Away", 7.0)]),
          _mk("10", None, [("Home or Draw", 1.15), ("Home or Away", 1.2), ("Draw or Away", 2.0)]),
          _mk("18", "total=2.5", [("Over 2.5", 1.9), ("Under 2.5", 1.9)]),
          _mk("18", "total=2.0", [("Over 2.0", 1.9), ("Under 2.0", 1.9)]),
          _mk("29", None, [("Yes", 1.8), ("No", 1.9)]),
          _mk("166", "total=9.5", [("Over 9.5", 1.9), ("Under 9.5", 1.9)])]
    return {"eventId": eid, "home": home, "away": away, "league": league,
            "odds": {"allMarkets": ms + list(extra)}}


def _res(eid, hg=2, ag=1, hht=1, aht=0, corners=(6, 5)):
    return {"event_id": eid, "home_goals": hg, "away_goals": ag, "home_goals_ht": hht,
            "away_goals_ht": aht, "corners": {"home": corners[0], "away": corners[1]}}


def _write(root, date, events, results, name=None):
    arch = os.path.join(root, "fixtures", "archive")
    os.makedirs(arch, exist_ok=True)
    with gzip.open(os.path.join(arch, name or f"sportybet_{date}.json.gz"), "wt", encoding="utf-8") as f:
        json.dump({"events": events}, f)
    os.makedirs(os.path.join(root, "results"), exist_ok=True)
    with open(os.path.join(root, "results", f"results_{date}.json"), "w", encoding="utf-8") as f:
        json.dump({"header": {}, "results": results}, f)


def test_grading_and_devig():
    legs = {(g["mid"], g["spec"], g["desc"]): g for g in bt.event_legs(_event("e1"), _res("e1"))}
    assert legs[("1", None, "Home")]["won"] and not legs[("1", None, "Draw")]["won"]
    assert legs[("10", None, "Draw or Away")]["won"] is False
    assert legs[("18", "total=2.5", "Over 2.5")]["won"]
    assert ("18", "total=2.0", "Over 2.0") not in legs  # whole line skipped
    assert legs[("29", None, "Yes")]["won"]
    assert legs[("166", "total=9.5", "Over 9.5")]["won"]  # 11 corners
    dc = [g["p"] for g in legs.values() if g["mid"] == "10"]
    assert sum(dc) == pytest.approx(2.0)
    assert legs[("18", "total=2.5", "Over 2.5")]["p"] == pytest.approx(0.5)


def test_skips_and_ungradeable():
    bad = _mk("18", "total=1.5", [("Over 1.5", 1.0), ("Under 1.5", 5.0)])  # odds <= 1.0
    thin = _mk("18", "total=3.5", [("Over 3.5", 2.0), ("Under 3.5", 2.0)])  # sum 1.0 not > 1.0
    ht = _mk("68", "total=0.5", [("Over 0.5", 1.4), ("Under 0.5", 2.8)])
    ev = _event("e1", extra=[bad, thin, ht])
    res = _res("e1", hht=None, aht=None, corners=(None, None))
    keys = {(g["mid"], g["spec"]) for g in bt.event_legs(ev, res)}
    assert ("18", "total=1.5") not in keys and ("18", "total=3.5") not in keys
    assert ("68", "total=0.5") not in keys and ("166", "total=9.5") not in keys


def _ou(mid, line):
    return _mk(mid, f"total={line}", [(f"Over {line}", 1.9), (f"Under {line}", 1.9)])


def _won(legs_list):
    return {(g["mid"], g["spec"], g["desc"]): g["won"] for g in legs_list}


def test_clean_sheet_markets_and_no_sides():
    # 0-1: home conceded (31 Yes = home clean sheet loses), away kept a clean sheet (32 Yes wins)
    ev = _event("e1", extra=[_mk("31", None, [("Yes", 2.5), ("No", 1.5)]),
                             _mk("32", None, [("Yes", 2.5), ("No", 1.5)])])
    w = _won(bt.event_legs(ev, _res("e1", hg=0, ag=1, hht=0, aht=1)))
    assert w[("31", None, "Yes")] is False and w[("31", None, "No")] is True
    assert w[("32", None, "Yes")] is True and w[("32", None, "No")] is False


def test_half_goal_and_corner_and_team_total_markets():
    ev = _event("e1", extra=[_ou("68", 0.5), _ou("68", 1.5), _ou("90", 1.5), _ou("90", 2.5),
                             _ou("900300", 5.5), _ou("900300", 6.5), _ou("900301", 4.5),
                             _ou("900301", 5.5), _ou("19", 1.5), _ou("20", 1.5)])
    # FT 2-1, HT 1-0 (second half 2 goals), corners home 6 / away 5
    w = _won(bt.event_legs(ev, _res("e1", hg=2, ag=1, hht=1, aht=0, corners=(6, 5))))
    assert w[("68", "total=0.5", "Over 0.5")] is True
    assert w[("68", "total=1.5", "Over 1.5")] is False  # graded on HT goals (1), not FT (3)
    assert w[("90", "total=1.5", "Over 1.5")] is True  # 2nd half = FT - HT = 2
    assert w[("90", "total=2.5", "Over 2.5")] is False
    assert w[("900300", "total=5.5", "Over 5.5")] is True
    assert w[("900300", "total=6.5", "Over 6.5")] is False
    assert w[("900301", "total=4.5", "Over 4.5")] is True
    assert w[("900301", "total=5.5", "Over 5.5")] is False
    assert w[("19", "total=1.5", "Over 1.5")] is True and w[("19", "total=1.5", "Under 1.5")] is False
    assert w[("20", "total=1.5", "Over 1.5")] is False and w[("20", "total=1.5", "Under 1.5")] is True


def test_market_with_one_missing_price_is_skipped_whole():
    bad = _mk("1", None, [("Home", 1.5), ("Draw", 4.0), ("Away", None)])
    ev = _event("e1")
    ev["odds"]["allMarkets"][0] = bad
    keys = {g["mid"] for g in bt.event_legs(ev, _res("e1"))}
    assert "1" not in keys and "10" in keys  # not de-vigged on the two remaining prices


def test_calibration_bins_on_selected_probability_function(monkeypatch):
    monkeypatch.setitem(bt.PROB_FNS, "const", lambda g: 0.85)
    legs = bt.event_legs(_event("e1"), _res("e1"))
    assert len(legs) > 3
    cal = bt.calibration(legs, bt.PROB_FNS["const"])["bands"]
    assert cal["[0.8,0.9)"]["n"] == len(legs)
    assert cal["[0.8,0.9)"]["mean_implied"] == pytest.approx(0.85)
    assert all(b["n"] == 0 for k, b in cal.items() if k != "[0.8,0.9)")


def test_senior_filter_and_min_fixtures(tmp_path):
    evs = [_event(f"e{i}") for i in range(60)]
    evs.append(_event("w", league="Liga Women"))
    evs.append(_event("u", home="Ajax U21"))
    _write(str(tmp_path), "2026-01-01", evs, [_res(e["eventId"]) for e in evs])
    _write(str(tmp_path), "2026-01-02", evs[:59], [_res(e["eventId"]) for e in evs[:59]])
    days, counts = bt.load_days(str(tmp_path))
    assert list(days) == ["2026-01-01"] and counts["2026-01-01"] == 60
    assert not any(g["eid"] in ("w", "u") for g in days["2026-01-01"])


def test_first_file_per_date(tmp_path):
    evs = [_event(f"e{i}") for i in range(60)]
    _write(str(tmp_path), "2026-01-01", evs, [_res(e["eventId"]) for e in evs], "sportybet_2026-01-01_b.json.gz")
    _write(str(tmp_path), "2026-01-01", evs[:5], [_res(e["eventId"]) for e in evs], "sportybet_2026-01-01.json.gz")
    days, _ = bt.load_days(str(tmp_path))
    assert days == {}  # first by name has only 5 fixtures


def test_run_top_n_deterministic(tmp_path):
    evs = [_event(f"e{i:02d}") for i in range(60)]
    for d in ("2026-01-01", "2026-01-02"):
        evs = [_event(f"{d}-e{i:02d}") for i in range(60)]  # distinct fixtures per day
        _write(str(tmp_path), d, evs, [_res(e["eventId"]) for e in evs])
    r1 = bt.run(str(tmp_path), sizes=(5, 40, 100), floors=(1.0, 1.5))
    r2 = bt.run(str(tmp_path), sizes=(5, 40, 100), floors=(1.0, 1.5))
    assert json.dumps(r1, sort_keys=True) == json.dumps(r2, sort_keys=True)
    assert r1["meta"]["days"] == 2 and r1["meta"]["median_graded_fixtures"] == 60
    row = r1["top_n"]["1.0|5"]
    # best leg per fixture is Double Chance "Home or Draw" (highest p)
    assert row["days"] == 2 and row["slips_won"] == "2/2"
    assert row["return"] == pytest.approx(1.15 ** 5 - 1)  # ties -> lowest eventIds, all win
    assert r1["top_n"]["1.0|100"]["days"] == 0
    assert "most_picked" not in row
    mp = r1["top_n"]["1.0|40"]["most_picked"]
    assert mp[0] == {"market": "10", "specifier": None, "desc": "Home or Draw", "count": 80}
    assert "most_picked" not in r1["top_n"]["1.5|40"]  # only floors 1.0 and 1.20
    cal = r1["calibration"]["bands"]
    assert sum(b["n"] for b in cal.values()) <= r1["meta"]["candidates"]
    assert set(r1["calibration"]["by_market"]) >= {"1", "10", "18", "29"}


def _ko(ev, ko):
    return dict(ev, kickoff_utc=ko)


def _write_snap(root, date, events, results, scraped):
    _write(root, date, events, results)
    path = os.path.join(root, "fixtures", "archive", f"sportybet_{date}.json.gz")
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump({"date": date, "scraped_at": scraped, "events": events}, f)


def test_load_days_skips_other_date_and_already_started_kickoffs(tmp_path):
    evs = [_ko(_event(f"e{i}"), "2026-01-01T15:00:00Z") for i in range(60)]
    bad = [_ko(_event("moved"), "2026-01-02T15:00:00Z"), _ko(_event("live"), "2026-01-01T05:00:00Z"),
           _ko(_event("at"), "2026-01-01T08:00:00Z")]
    allev = evs + bad
    _write_snap(str(tmp_path), "2026-01-01", allev, [_res(e["eventId"]) for e in allev], "2026-01-01T08:00:00Z")
    days, counts = bt.load_days(str(tmp_path))
    assert counts["2026-01-01"] == 60
    assert not {g["eid"] for g in days["2026-01-01"]} & {"moved", "live", "at"}


def test_load_days_counts_a_fixture_on_its_first_date_only(tmp_path):
    base = [_event(f"e{i}") for i in range(60)]
    dup = _event("resched")
    _write(str(tmp_path), "2026-01-01", base + [dup], [_res(e["eventId"]) for e in base + [dup]])
    day2 = [_event(f"g{i}") for i in range(60)] + [dup]
    _write(str(tmp_path), "2026-01-02", day2, [_res(e["eventId"]) for e in day2])
    days, counts = bt.load_days(str(tmp_path))
    assert "resched" in {g["eid"] for g in days["2026-01-01"]}
    assert "resched" not in {g["eid"] for g in days["2026-01-02"]}


def test_cli_writes_json(tmp_path):
    evs = [_event(f"e{i}") for i in range(60)]
    _write(str(tmp_path), "2026-01-01", evs, [_res(e["eventId"]) for e in evs])
    out = tmp_path / "o" / "r.json"
    bt.main(["--data-root", str(tmp_path), "--sizes", "3", "--floors", "1.0", "--out", str(out)])
    assert json.loads(out.read_text(encoding="utf-8"))["meta"]["days"] == 1


def test_legs_carry_group_and_family_and_devig_prob_fns():
    legs = {(g["mid"], g["spec"], g["desc"]): g for g in bt.event_legs(_event("e1"), _res("e1"))}
    home = legs[("1", None, "Home")]
    assert home["grp"] == (1.5, 4.0, 7.0) and home["i"] == 0 and home["k"] == 1
    assert home["fam"] == "1x2" and legs[("10", None, "Home or Draw")]["k"] == 2
    assert bt.PROB_FNS["power"](home) > home["p"] and bt.PROB_FNS["shin"](home) > home["p"]
    dc = legs[("10", None, "Home or Draw")]
    assert bt.PROB_FNS["shin"](dc) == dc["p"]  # Shin undefined for k=2 -> proportional
    assert bt.PROB_FNS["power"](dc) != dc["p"]


def _sym_days():
    evs = [_event(f"e{i:02d}") for i in range(30)]
    days = {}
    for d in ("2026-01-01", "2026-01-02"):
        legs = []
        for j, e in enumerate(evs):
            legs += [g for g in bt.event_legs(e, _res(e["eventId"], hg=j % 3, ag=1))
                     if g["mid"] in ("18", "29", "1")]
        days[d] = legs
    return days


def test_compare_devig_deterministic_and_selects_proportional_when_equal():
    days = _sym_days()
    r1 = bt.compare_devig(days, n_boot=300, seed=3)
    assert json.dumps(r1, sort_keys=True) == json.dumps(bt.compare_devig(days, n_boot=300, seed=3),
                                                        sort_keys=True)
    tot = r1["totals"]  # symmetric 1.9/1.9 market: every method gives 0.5
    assert tot["n_fixtures"] == 30 and tot["power"]["diff"] == pytest.approx(0, abs=1e-12)
    assert tot["shin"]["ci95"] == pytest.approx([0, 0], abs=1e-12)
    assert tot["selected"] == "proportional"
    assert r1["overall"]["n_legs"] == sum(len(v) for v in days.values())
    assert set(r1) == {"1x2", "totals", "btts", "overall"}


def _power_days(n_fix=4000, seed=11):
    """Outcomes drawn from the power-devigged probabilities of a skewed 3-way market."""
    import random
    rng = random.Random(seed)
    grp = (1.15, 6.0, 12.0)
    pw = bt.devig(grp, "power")
    s = sum(1 / x for x in grp)
    legs = []
    for j in range(n_fix):
        win = rng.choices(range(3), weights=pw)[0]
        for i, x in enumerate(grp):
            legs.append({"eid": f"f{j}", "mid": "1", "spec": None, "desc": "x", "odds": x,
                         "p": (1 / x) / s, "won": i == win, "grp": grp, "i": i, "k": 1, "fam": "1x2"})
    return {"2026-01-01": legs}


def test_compare_devig_selects_power_when_outcomes_follow_power():
    r = bt.compare_devig(_power_days(), n_boot=500, seed=5)["1x2"]
    assert r["power"]["diff"] < 0 and r["power"]["ci95"][1] < 0
    assert r["selected"] == "power"


def test_compare_devig_bootstrap_resamples_fixtures():
    days = _power_days(n_fix=60, seed=2)
    one = bt.compare_devig(days, n_boot=800, seed=5)["1x2"]
    legs = days["2026-01-01"]
    # tripling every leg of one fixture must not behave like 3 independent fixtures' worth of data
    first = [g for g in legs if g["eid"] == "f0"]
    tripled = bt.compare_devig({"d": legs + [dict(g) for g in first] * 2}, n_boot=800, seed=5)["1x2"]
    assert tripled["n_fixtures"] == one["n_fixtures"] == 60
    # per-fixture resampling: widths stay comparable (an iid-leg bootstrap would shrink them ~ by n_legs)
    w1 = one["power"]["ci95"][1] - one["power"]["ci95"][0]
    w2 = tripled["power"]["ci95"][1] - tripled["power"]["ci95"][0]
    assert w2 > 0.8 * w1


def test_cli_compare_devig_writes_json(tmp_path):
    evs = [_event(f"e{i}") for i in range(60)]
    _write(str(tmp_path), "2026-01-01", evs, [_res(e["eventId"]) for e in evs])
    out = tmp_path / "c.json"
    bt.main(["--data-root", str(tmp_path), "--compare-devig", "--out", str(out)])
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["overall"]["n_fixtures"] == 60 and "selected" in rep["1x2"]


def _gate_days_present(root):
    """Gate-window days with both snapshot and results under root (2026-10-19
    has results only, so 20 is the max; the gate needs >=19)."""
    import datetime
    import glob
    present = 0
    for k in range(21):
        d = (datetime.date(2026, 10, 19) + datetime.timedelta(days=k)).isoformat()
        snap = glob.glob(os.path.join(root, "fixtures", "archive", f"sportybet_{d}*.json.gz"))
        if snap and os.path.isfile(os.path.join(root, "results", f"results_{d}.json")):
            present += 1
    return present


def test_gate_days_present_counts_pairs(tmp_path):
    _write(str(tmp_path), "2026-10-20", [_event("e1")], [_res("e1")])
    os.makedirs(tmp_path / "results", exist_ok=True)
    (tmp_path / "results" / "results_2026-10-19.json").write_text("[]", encoding="utf-8")
    assert _gate_days_present(str(tmp_path)) == 1  # results-only day does not count


def test_real_gate_numbers():
    present = _gate_days_present(REAL_ROOT)
    if present < 19:
        pytest.skip(
            f"real gate data absent: {present}/21 snapshot+results days under "
            f"{REAL_ROOT} (need >=19, window 2026-10-19..2026-11-08); "
            "restore fixtures/archive + results there to re-enable this gate")
    r = bt.run(REAL_ROOT, "2026-10-19", "2026-11-08", floors=(1.0,), sizes=(10,))
    assert r["meta"]["days"] == 19
    # 163514 before load_days skipped fixtures already counted on an earlier date
    # (sr:match:73215802 on 10-22/10-23, sr:match:74735324 on 11-07/11-08): -88 legs
    assert r["meta"]["candidates"] == 163426


# ---------------------------------------------------------------- v6 pool replay (--prob v6)
from tools import hfpts_calibration as hc  # noqa: E402
from tools.settlement.grading import MatchResult  # noqa: E402

_ROWS6 = [{"gf": 1, "ga": 1}] * 6
_STATS6 = {"standings": {"home": {"played": 10}, "away": {"played": 10}},
           "recentMatchDetails": {"home": _ROWS6, "away": _ROWS6}}


def _nm(mid, name, spec, outs):
    return {"id": mid, "name": name, "specifier": spec,
            "outcomes": [{"id": str(i), "desc": d, "odds": str(o)} for i, (d, o) in enumerate(outs)]}


def _ev6(eid, league="Liga"):
    ms = [_nm("1", "1X2", None, [("Home", 1.5), ("Draw", 4.0), ("Away", 7.0)]),
          _nm("18", "Over/Under", "total=2.5", [("Over 2.5", 1.9), ("Under 2.5", 1.9)]),
          _nm("18", "Over/Under", "total=2", [("Over 2", 1.6), ("Under 2", 2.3)]),
          _nm("19", "Home O/U", "total=0.5", [("Over 0.5", 1.25), ("Under 0.5", 3.6)]),
          _nm("32", "Away Team Clean Sheet", None, [("Yes", 3.5), ("No", 1.28)]),
          _nm("450002", "Goal Bounds - Home", None, [("1-3+", 1.30), ("0", 3.5)]),
          _nm("29", "GG/NG", None, [("Yes", 1.8), ("No", 1.9)])]
    return {"eventId": eid, "home": "A", "away": "B", "league": league, "leagueId": "sr:tournament:9",
            "stats": _STATS6, "odds": {"allMarkets": ms}}


def _write_v6(root, n_days, n_fix=60):
    for k in range(n_days):
        d = f"2026-01-{k + 1:02d}"
        evs = [_ev6(f"{d}-e{i:02d}") for i in range(n_fix)]
        res = [_res(e["eventId"], hg=i % 3, ag=(i // 3) % 2, hht=0, aht=0) for i, e in enumerate(evs)]
        _write(root, d, evs, res)


def test_grade_v6_refund_is_return_zero():
    leg = {"book_as": {"market_name": "Over/Under", "specifier": "total=2", "selection_desc": "Over 2"}, "odds": 1.6}
    mr = MatchResult(home_goals=1, away_goals=1, home_goals_ht=0, away_goals_ht=0)
    assert bt.grade_v6(leg, mr) == "push" and bt.leg_mult("push", 1.6) == 1.0
    assert bt.grade_v6(dict(leg, book_as=dict(leg["book_as"], selection_desc="Under 2")),
                       MatchResult(home_goals=0, away_goals=1)) == "win"
    assert bt.leg_mult("half-win", 2.0) == 1.5 and bt.leg_mult("half-loss", 2.0) == 0.5 and bt.leg_mult(None, 2) is None
    assert bt.grade_v6({"book_as": {"market_name": "Nope", "selection_desc": "x"}, "odds": 2}, mr) is None


def test_load_days_v6_grades_every_pool_market(tmp_path):
    _write_v6(str(tmp_path), 1)
    days = bt.load_days_v6(str(tmp_path))
    legs = days["2026-01-01"]
    mids = {g["mid"] for g in legs}
    assert {"1", "18", "19", "32", "29"} <= mids and "450002" not in mids     # Goal Bounds: routing member only
    # a refunded whole-line leg (priced only when tools.hfpts_push enables its family) has won None and ret 0
    assert all(g["ret"] is not None and (g["won"] in (True, False) or g["ret"] == 0) for g in legs)
    g = next(g for g in legs if g["mid"] == "19")
    assert g["family"] == "team_totals" and 0 < g["p"] < 1


def test_run_v6_walk_forward_routing_and_slips_hook(tmp_path):
    _write_v6(str(tmp_path), 9)
    r1 = bt.run_v6(str(tmp_path), routing=True, slips=True, n_boot=50)
    r2 = bt.run_v6(str(tmp_path), routing=True, slips=True, n_boot=50)
    assert json.dumps(r1, sort_keys=True) == json.dumps(r2, sort_keys=True)
    assert r1["meta"]["days"] == 9 and r1["meta"]["test_days"] == 2
    pd = r1["pool_per_day"]["2026-01-09"]
    assert pd["test_day"] and pd["fixtures"] == 60 and pd["legs_final"] < pd["legs_pool"]
    assert not r1["pool_per_day"]["2026-01-07"]["test_day"]
    cal = r1["calibration"]
    assert {"overall", "totals", "team_totals", "btts"} <= set(cal)
    assert cal["btts"]["log_loss"]["p_hat"] == pytest.approx(cal["btts"]["log_loss"]["proportional"])
    d = cal["totals"]["paired_p_hat_minus_proportional"]
    assert d["lo"] <= d["mean"] <= d["hi"]
    ro = r1["routing"]
    assert ro["class_legs"] > 0 and ro["routed"] == 120                 # Goal Bounds 1.30 > 1.28 > 1.25, 60 x 2 days
    assert ro["mean_odds_gain_routed"] == pytest.approx(1.30 / 1.25 - 1)
    assert r1["top40"]["n_days"] == 2 and r1["top40"]["ci95"][0] <= r1["top40"]["won_minus_pred"]
    assert r1["slips"]["status"] in ("ok", "tools.hfpts_slips_v6 not importable")
    r3 = bt.run_v6(str(tmp_path), routing=False, n_boot=50)
    assert r3["routing"]["class_legs"] == 0 and r3["slips"] == {"status": "not requested"}


def test_cli_prob_v6_writes_json_and_market_default_untouched(tmp_path):
    _write_v6(str(tmp_path), 8)
    out = tmp_path / "v6.json"
    bt.main(["--data-root", str(tmp_path), "--prob", "v6", "--routing", "--slips", "v6", "--out", str(out)])
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["meta"]["prob"] == "v6" and rep["meta"]["test_days"] == 1
    m = bt.main(["--data-root", str(tmp_path), "--sizes", "3", "--floors", "1.0"])
    assert m["meta"]["prob"] == "market" and "pool_per_day" not in m


def test_fit_costs_own_pooled_and_window():
    days = {"2026-01-01": [{"mid": "18", "odds": 1.9, "ret": 0.9}] * 3 + [{"mid": "29", "odds": 1.9, "won": False}],
            "2026-01-02": [{"mid": "18", "odds": 1.25, "won": True}],
            "2026-01-03": [{"mid": "18", "odds": 1.9, "ret": -1.0}]}
    c = hc.fit_costs(days, "2026-01-03", min_n=3)
    assert c["families"]["totals"]["[1.8,2.2)"] == {"n": 3, "ret": pytest.approx(0.9), "source": "own"}
    assert c["families"]["btts"]["[1.8,2.2)"]["source"] == "pooled"
    assert c["pooled"]["[1.8,2.2)"] == {"n": 4, "ret": pytest.approx((2.7 - 1) / 4)}
    assert c["families"]["totals"]["[1.2,1.3)"]["ret"] == pytest.approx(0.25)
    from tools.hfpts_pool_v6 import cost_of
    assert cost_of(c, "totals", 1.95)["source"] == "own" and cost_of(c, "btts", 1.95)["source"] == "pooled"


def test_calibration_cli_min_days_and_costs(tmp_path):
    _write_v6(str(tmp_path), 3)
    out = tmp_path / "maps.json"
    assert hc.main(["fit", "--data-root", str(tmp_path), "--as-of", "2026-01-04", "--min-days", "7",
                    "--out", str(out)]) == 0
    assert not out.exists()
    hc.main(["fit", "--data-root", str(tmp_path), "--as-of", "2026-01-04", "--min-days", "3", "--out", str(out)])
    m = json.loads(out.read_text(encoding="utf-8"))
    assert m["n_days"] == 3 and "totals" in m["costs"]["families"] and m["costs"]["pooled"]
    assert hc.load_maps(str(out), today="2026-01-04") is not None          # extra key ignored by the reader


def test_load_days_v6_cache_reuse_and_rebuild(tmp_path, monkeypatch):
    _write_v6(str(tmp_path), 2)
    cache = str(tmp_path / "cache")
    a = bt.load_days_v6(str(tmp_path), cache_dir=cache)
    assert sorted(os.listdir(cache)) == ["2026-01-01.json.gz", "2026-01-02.json.gz"]
    real = bt._day_entry

    def boom(*_a, **_k):
        raise AssertionError("graded again although cached")

    monkeypatch.setattr(bt, "_day_entry", boom)
    assert bt.load_days_v6(str(tmp_path), cache_dir=cache) == a                # warm: no grading
    calls = []
    monkeypatch.setattr(bt, "_day_entry", lambda *x: calls.append(x[0]) or real(*x))
    rp = os.path.join(str(tmp_path), "results", "results_2026-01-02.json")
    with open(rp, "a", encoding="utf-8") as f:
        f.write(" ")                                                       # results file changed -> that day only
    assert bt.load_days_v6(str(tmp_path), cache_dir=cache) == a and calls == ["2026-01-02"]
    monkeypatch.setattr(bt, "cache_version", lambda: "other")
    calls.clear()
    bt.load_days_v6(str(tmp_path), cache_dir=cache)
    assert calls == ["2026-01-01", "2026-01-02"]                             # code version changed -> rebuilt


def test_load_days_v6_without_cache_matches_cached(tmp_path):
    _write_v6(str(tmp_path), 2)
    assert bt.load_days_v6(str(tmp_path)) == bt.load_days_v6(str(tmp_path), cache_dir=str(tmp_path / "c"))
    assert list(bt.load_days_v6(str(tmp_path), d_from="2026-01-02")) == ["2026-01-02"]


def test_calibration_cli_fits_only_the_window(tmp_path):
    _write_v6(str(tmp_path), 4)
    out = tmp_path / "maps.json"
    hc.main(["fit", "--data-root", str(tmp_path), "--as-of", "2026-01-04", "--window-days", "2", "--out", str(out),
             "--cache-dir", str(tmp_path / "c")])
    m = json.loads(out.read_text(encoding="utf-8"))
    assert m["n_days"] == 2 and sorted(os.listdir(tmp_path / "c")) == ["2026-01-02.json.gz", "2026-01-03.json.gz"]


def test_top_legs_use_the_top_best_band():
    def leg(e, odds, p):
        return {"eventId": e, "key": "k", "odds": odds, "p_hat": p, "p_notlose": p, "senior": True,
                "dog_or_draw": False, "outcome": "win"}
    got = bt._top_legs([leg("a", 1.10, 0.95), leg("a", 1.30, 0.80), leg("b", 3.50, 0.30), leg("c", 3.00, 0.35)])
    assert [(g["eventId"], g["odds"]) for g in got] == [("a", 1.30), ("c", 3.00)]


def test_slips_hook_maps_top39_to_price_only_and_pattern40_to_build_top():
    class Mod:
        build_top_price_only = staticmethod(lambda legs: (["price"], ""))
        build_top = staticmethod(lambda legs: (["pattern"], ""))

        @staticmethod
        def build_lottery(legs):
            raise RuntimeError("not ready")
    out = bt._slips_hook(Mod, [])
    assert out["TOP39"] == (["price"], "") and out["PATTERN40"] == (["pattern"], "")
    assert out["LOTTERY"][0] == [] and out["LOTTERY"][1].startswith("error RuntimeError")
    assert out["ODDS3"][1].startswith("error AttributeError")


def test_v6_cli_prints_push_caveat(tmp_path, capsys):
    _write_v6(str(tmp_path), 8)
    rep = bt.main(["--data-root", str(tmp_path), "--prob", "v6"])
    assert bt.PUSH_LEAK_NOTE in capsys.readouterr().out and rep["meta"]["caveats"] == [bt.PUSH_LEAK_NOTE]
    assert rep["meta"]["top_band"] == [1.2, 3.0]


def test_top_legs_rank_by_p_win_not_p_notlose():
    """Decision 44: a refund leg with a higher not-lose chance but a lower win chance ranks below."""
    push = {"eventId": "a", "key": "11|home", "odds": 1.5, "p_hat": 0.8, "p_win": 0.6, "p_notlose": 0.9,
            "senior": True, "dog_or_draw": False, "outcome": "push"}
    plain = {"eventId": "a", "key": "1|1", "odds": 1.4, "p_hat": 0.7, "p_win": 0.7, "p_notlose": 0.7,
             "senior": True, "dog_or_draw": False, "outcome": "win"}
    assert [g["key"] for g in bt._top_legs([push, plain])] == ["1|1"]


def test_slip_audit_predicted_vs_realised():
    import math
    from collections import defaultdict
    class Mod:
        MATHS_P_FIELD = {"PATTERN40": "p"}

        @staticmethod
        def slip_maths_v6(legs, p_field="p_notlose"):
            pj = math.prod(r["p"] if p_field == "p" else r["p_win"] for r in legs)
            return {"p_joint": pj, "avg_return": 1.1, "avg_return_with_bonus": 1.2, "bonus_multiplier": 1.5}
    audit = {"legs": defaultdict(list), "slips": defaultdict(list), "band": [("d1", 1.6, 1, 2), ("d2", 0.8, 1, 1)]}
    legs = [{"eventId": "a", "p_win": 0.9, "p": 0.8, "odds": 1.25, "outcome": "win", "p_hat": 0.9},
            {"eventId": "b", "p_win": 0.8, "p": 0.7, "odds": 1.5, "outcome": "loss", "p_hat": 0.8}]
    bt._audit_slip(audit, Mod, "TOP39", "d1", legs, 0.0)
    bt._audit_slip(audit, Mod, "PATTERN40", "d1", legs, 0.0)
    rep = bt._audit_report(audit, 50, 1)
    t = rep["TOP39"]["legs"]
    assert t["mean_pred_win"] == pytest.approx(0.85) and t["win_rate"] == 0.5
    assert t["mean_pred_leg_return"] == pytest.approx((0.9 * 1.25 + 0.8 * 1.5) / 2 - 1)
    assert t["realised_leg_return"] == pytest.approx((0.25 - 1) / 2)
    assert t["loss_rate_ratio_actual_over_pred"] == pytest.approx(1 / 0.3)
    assert rep["PATTERN40"]["legs"]["mean_pred_win"] == pytest.approx(0.75)        # the blended p
    s = rep["TOP39"]["slips"]
    assert s["mean_pred_avg_return"] == pytest.approx(0.1) and s["realised_return"] == -1.0 and s["slips_won"] == 0
    assert rep["band_baseline"]["legs"] == 3 and rep["band_baseline"]["win_rate"] == pytest.approx(2 / 3)


def test_cache_carries_routed_band_legs_for_selection(tmp_path):
    _write_v6(str(tmp_path), 1)
    sel = {}
    bt.load_days_v6(str(tmp_path), cache_dir=str(tmp_path / "c"), sel=sel)
    legs = sel["2026-01-01"]
    assert legs and all(1.2 <= x["odds"] <= 3.0 and x["outcome"] is not None for x in legs)
    routed = [x for x in legs if x["route"]]
    assert routed and all(x["key"] != "32|No" for x in legs)                 # class members collapsed
    assert set(bt.SEL_FIELDS) - {"rep_key"} <= set(legs[0])


class _FakeSlips:
    MATHS_P_FIELD = {"PATTERN40": "p"}

    @staticmethod
    def build_top_price_only(legs):
        best = {}
        for r in legs:
            if r["senior"] and (r["eventId"] not in best or r["p_win"] > best[r["eventId"]]["p_win"]):
                best[r["eventId"]] = r
        return sorted(best.values(), key=lambda r: -r["p_win"])[:40], ""

    @staticmethod
    def build_top(legs):
        return [dict(r, p=r["p_win"]) for r in _FakeSlips.build_top_price_only(legs)[0][:5]], ""

    @staticmethod
    def build_theme(legs, kind):
        return ([r for r in legs if r["fam"] == "BTTS"][:3], "") if kind == "BTTS_GG" else ([], "")


def test_fit_selection_k_walk_forward_shrunk_and_theme_minimum(tmp_path):
    _write_v6(str(tmp_path), 9)
    sel = {}
    days = bt.load_days_v6(str(tmp_path), cache_dir=str(tmp_path / "c"), sel=sel)
    out = hc.fit_selection_k(days, sel, "2026-01-10", n_boot=50, smod=_FakeSlips)
    t = out["TOP39"]
    assert t["n_days"] == 2 and t["n"] == 80            # 01-08, 01-09 have 7 earlier days; 40 a day
    assert t["k"] == pytest.approx(1 + (t["k_raw"] - 1) * 80 / 280)
    lost = (1 - t["win_rate"]) * t["n"]
    assert t["k_raw"] == pytest.approx(lost / ((1 - t["mean_pred_win"]) * t["n"]))
    assert t["ci95_raw"][0] - 1e-9 <= t["k_raw"] <= t["ci95_raw"][1] + 1e-9
    assert out["PATTERN40"]["n"] == 10 and "BTTS_GG" not in out               # theme below 200 legs: omitted
    assert out["prior_n"] == 200


def test_calibration_cli_writes_selection_k(tmp_path):
    _write_v6(str(tmp_path), 9)
    out = tmp_path / "maps.json"
    hc.main(["fit", "--data-root", str(tmp_path), "--as-of", "2026-01-10", "--out", str(out),
             "--cache-dir", str(tmp_path / "c")])
    m = json.loads(out.read_text(encoding="utf-8"))
    assert "selection_k" in m and m["selection_k"]["as_of"] == "2026-01-10"
    assert "TOP39" in m["selection_k"] and m["selection_k"]["TOP39"]["n"] > 0


def test_walk_forward_k_uses_earlier_days_only():
    from collections import defaultdict
    audit = {"legs": defaultdict(list), "slips": defaultdict(list), "band": []}

    class M:
        @staticmethod
        def slip_maths_v6(legs, p_field="p_notlose", selection_k=1.0):
            return {"p_joint": 0.5, "avg_return": 1.0, "avg_return_with_bonus": 1.0, "bonus_multiplier": 1.0,
                    "selection_k": selection_k}
    lose = [{"eventId": f"e{i}", "p_win": 0.9, "odds": 1.2, "outcome": "loss", "p_hat": 0.9} for i in range(10)]
    bt._audit_slip(audit, M, "TOP39", "d1", lose, 0.0)
    assert audit["slips"]["TOP39"][0][7] == 1.0                    # no earlier day: k = 1
    bt._audit_slip(audit, M, "TOP39", "d2", lose[:1], 0.0)
    k = 1 + (10 - 1) * 10 / 210                                   # raw = 10 lost / (10 x 0.1 predicted)
    assert audit["slips"]["TOP39"][1][7] == pytest.approx(k)
    assert audit["legs"]["TOP39"][-1][7] == pytest.approx(max(0.0, 1 - k * 0.1))
    rep = bt._audit_report(audit, 20, 1)["TOP39"]
    assert "corrected" in rep["legs"] and rep["slips"]["walk_forward_k"][0] == 1.0



# ---------------------------------------------------------------- arm comparison and skipped days (v7 phase 0)
def _audit_two_arms():
    """Two days. TOP39: 4 legs at 1.25, 3 win. PATTERN40: 4 legs at 2.00, 1 win a day."""
    from collections import defaultdict
    audit = {"legs": defaultdict(list), "slips": defaultdict(list), "band": []}
    for d in ("2026-11-01", "2026-11-20"):
        for i, o in enumerate(("win", "win", "win", "loss")):
            audit["legs"]["TOP39"].append((d, f"t{i}", i + 1, 0.8, 0.0, 1.25, o, 0.8))
        for i, o in enumerate(("win", "loss", "loss", "loss")):
            audit["legs"]["PATTERN40"].append((d, f"p{i}", i + 1, 0.5, 0.0, 2.0, o, 0.5))
    return audit


def test_paired_report_arm_minus_price_only(monkeypatch):
    monkeypatch.setattr(bt, "_fit_last_day", lambda: "2026-11-10")
    rep = bt._paired_report(_audit_two_arms(), n_boot=50, seed=1)
    assert rep["base"] == "TOP39" and "TOP39" not in {k for k, v in rep.items() if isinstance(v, dict)}
    r = rep["PATTERN40"]
    assert r["days"] == 2 and r["days_after_fit"] == 1 and r["after_fit_only"]["days"] == 1
    b = r["bands"]["all"]
    assert b["arm"]["win_rate"] == 0.25 and b["base"]["win_rate"] == 0.75
    assert b["arm"]["legs_lost_per_day"] == 3 and b["base"]["legs_lost_per_day"] == 1
    d = b["arm_minus_base"]
    assert d["won_minus_q"]["diff"] == pytest.approx((0.25 - 0.5) - (0.75 - 0.8))
    assert d["won_minus_price_needs"]["diff"] == pytest.approx((0.25 - 0.5) - (0.75 - 0.8))
    assert d["return_per_leg"]["diff"] == pytest.approx((0.25 * 2 - 1) - (0.75 * 1.25 - 1))
    lo, hi = d["return_per_leg"]["ci95_by_day"]
    assert lo == pytest.approx(d["return_per_leg"]["diff"]) and hi == pytest.approx(lo)   # the two days are identical
    # a price band holds only the legs priced inside it: neither band has legs of BOTH arms here
    assert r["bands"]["1.20-1.50"] is None and r["bands"]["1.50-3.00"] is None
    # PATTERN40 uses the fitted flag rule: only the one day after the fit counts toward the gate
    g = r["d1_archived_gate"]
    assert g["passes"] is False and g["countable_days"] == 1 and g["in_sample_days_excluded"] == 1
    assert g["reasons"][0] == "1 countable paired days, needs 20" and len(g["reasons"]) == 3
    assert r["uses_fitted_flag_rule"] is True and r["arm_days_without_a_graded_leg"] == []


def _audit_days(n_days, arm_outcomes, base_outcomes=("win", "win", "loss", "loss"), odds=1.5):
    from collections import defaultdict
    audit = {"legs": defaultdict(list), "slips": defaultdict(list), "band": []}
    for n in range(n_days):
        d = f"2026-12-{n + 1:02d}"
        for i, o in enumerate(base_outcomes):
            audit["legs"]["TOP39"].append((d, f"t{i}", i + 1, 0.5, 0.0, odds, o, 0.5))
        for i, o in enumerate(arm_outcomes):
            audit["legs"]["PATTERN40"].append((d, f"p{i}", i + 1, 0.5, 0.0, odds, o, 0.5))
    return audit


def test_paired_report_gate_needs_twenty_out_of_sample_days_and_a_clear_gain(monkeypatch):
    win3 = ("win", "win", "win", "loss")
    # fit date unknown: an arm that uses the fitted flag rule can never pass
    monkeypatch.setattr(bt, "_fit_last_day", lambda: None)
    g = bt._paired_report(_audit_days(20, win3), n_boot=200, seed=1)["PATTERN40"]["d1_archived_gate"]
    assert g["passes"] is False and g["countable_days"] == 0 and "fit date is unknown" in g["reasons"][0]
    # every day is on or before the fit: still nothing countable
    monkeypatch.setattr(bt, "_fit_last_day", lambda: "2026-12-31")
    g = bt._paired_report(_audit_days(20, win3), n_boot=200, seed=1)["PATTERN40"]["d1_archived_gate"]
    assert g["passes"] is False and g["in_sample_days_excluded"] == 20
    # 20 days after the fit and a clear gain: passes
    monkeypatch.setattr(bt, "_fit_last_day", lambda: "2026-11-30")
    r = bt._paired_report(_audit_days(20, win3), n_boot=200, seed=1)["PATTERN40"]
    assert r["d1_archived_gate"] == {"passes": True, "reasons": [], "countable_days": 20, "in_sample_days_excluded": 0}
    assert r["bands"]["1.50-3.00"]["arm"]["legs"] == 80 and r["bands"]["1.50-3.00"]["usable_resamples"] == 200
    # 19 days: one short
    g = bt._paired_report(_audit_days(19, win3), n_boot=200, seed=1)["PATTERN40"]["d1_archived_gate"]
    assert g["passes"] is False and g["reasons"] == ["19 countable paired days, needs 20"]
    # an arm not listed as flag-fitted counts every day
    monkeypatch.setattr(bt, "FLAG_FITTED_ARMS", frozenset())
    monkeypatch.setattr(bt, "_fit_last_day", lambda: None)
    assert bt._paired_report(_audit_days(20, win3), n_boot=200, seed=1)["PATTERN40"]["d1_archived_gate"]["passes"]
    # same results as price-only: no gain, fails on the return test only
    g = bt._paired_report(_audit_days(20, ("win", "loss", "win", "loss")), n_boot=200, seed=1)["PATTERN40"]
    assert g["d1_archived_gate"]["reasons"] == ["return per leg is not higher with the interval excluding 'worse'"]


def test_paired_report_interval_has_width_and_blocks_a_noisy_gain(monkeypatch):
    """The arm is better on average but loses badly on some days: the day-resampled interval reaches below 0."""
    from collections import defaultdict
    monkeypatch.setattr(bt, "FLAG_FITTED_ARMS", frozenset())
    audit = {"legs": defaultdict(list), "slips": defaultdict(list), "band": []}
    for n in range(20):
        d = f"2026-12-{n + 1:02d}"
        for i, o in enumerate(("win", "loss")):
            audit["legs"]["TOP39"].append((d, f"t{i}", i + 1, 0.5, 0.0, 2.0, o, 0.5))
        outs = ("loss", "loss") if n % 3 == 0 else ("win", "win")
        for i, o in enumerate(outs):
            audit["legs"]["PATTERN40"].append((d, f"p{i}", i + 1, 0.5, 0.0, 2.0, o, 0.5))
    r = bt._paired_report(audit, n_boot=400, seed=1)["PATTERN40"]
    d = r["bands"]["all"]["arm_minus_base"]["return_per_leg"]
    assert d["diff"] > 0 and d["ci95_by_day"][0] < 0 < d["ci95_by_day"][1]
    assert r["d1_archived_gate"]["passes"] is False


def test_paired_report_refunds_do_not_count_against_the_price(monkeypatch):
    """Review finding: a refund is not a miss against 1/odds. Same return, same decided win rate -> no gap."""
    monkeypatch.setattr(bt, "FLAG_FITTED_ARMS", frozenset())
    audit = _audit_days(20, ("win", "push", "push", "loss"), base_outcomes=("win", "loss"), odds=2.0)
    b = bt._paired_report(audit, n_boot=100, seed=1)["PATTERN40"]["bands"]["all"]
    assert b["arm"]["decided"] == 40 and b["arm"]["legs"] == 80 and b["arm"]["win_rate"] == 0.5
    assert b["arm_minus_base"]["won_minus_price_needs"]["diff"] == pytest.approx(0.0)
    assert b["arm_minus_base"]["return_per_leg"]["diff"] == pytest.approx(0.0)


def test_paired_report_counts_days_the_arm_built_nothing(monkeypatch):
    from collections import defaultdict
    monkeypatch.setattr(bt, "FLAG_FITTED_ARMS", frozenset())

    class Mod:
        MATHS_P_FIELD = {}

    def leg(e, o):
        return {"eventId": e, "p_win": 0.6, "p_hat": 0.6, "odds": 2.0, "outcome": o}
    audit = {"legs": defaultdict(list), "slips": defaultdict(list), "band": []}
    for d in ("d1", "d2"):
        bt._cmp_rows(audit, Mod, "TOP39", d, [leg("a", "win"), leg("b", "loss")])
    bt._cmp_rows(audit, Mod, "PATTERN40", "d1", [leg("a", "loss"), leg("c", None)])
    bt._cmp_rows(audit, Mod, "PATTERN40", "d2", [])
    r = bt._paired_report(audit, n_boot=50, seed=1)["PATTERN40"]
    assert r["days"] == 2 and r["arm_days_without_a_graded_leg"] == ["d2"]
    assert r["ungraded_legs"] == {"arm": 1, "base": 0}
    assert r["bands"]["all"]["arm"]["legs"] == 1 and r["bands"]["all"]["arm"]["legs_lost_per_day"] == 0.5
    assert r["bands"]["all"]["arm_minus_base"]["return_per_leg"]["ci95_by_day"] == [None, None]   # thin: no interval


def test_run_v6_reports_skipped_days_and_the_arm_comparison(tmp_path):
    _write_v6(str(tmp_path), 9)
    os.remove(os.path.join(str(tmp_path), "results", "results_2026-01-03.json"))
    rep = bt.run_v6(str(tmp_path), routing=True, slips=True, n_boot=50)
    assert rep["meta"]["skipped_days"] == {"2026-01-03": "no results file"}
    assert rep["meta"]["days"] == 8 and rep["meta"]["test_days"] == 1
    assert rep["meta"]["warmup_days"] == [d for d in sorted(rep["pool_per_day"]) if d != "2026-01-09"]
    cmp_ = rep["arm_comparison"]
    assert cmp_["base"] == "TOP39" and cmp_["PATTERN40"]["days"] == 1
    assert cmp_["PATTERN40"]["d1_archived_gate"]["passes"] is False
    assert sum(1 for x in rep["slips"]["TOP39"].values() if x) > 0
    assert "arm_comparison" not in bt.run_v6(str(tmp_path), n_boot=50)


def test_v6_days_reports_a_thin_day(tmp_path):
    evs = [_event(f"e{i}") for i in range(5)]
    _write(str(tmp_path), "2026-01-01", evs, [_res(e["eventId"]) for e in evs])
    skipped = {}
    assert list(bt._v6_days(str(tmp_path), skipped=skipped)) == []
    assert skipped == {"2026-01-01": "only 5 graded senior fixtures (needs 60)"}


def test_arms_are_one_list_and_every_audited_arm_is_in_it():
    kinds = [k for k, _ in bt.ARMS]
    assert bt.BASE_ARM in kinds and set(bt.AUDIT_KINDS) <= set(kinds) and len(kinds) == len(set(kinds))



# ---------------------------------------------------------------- v7 arm: Evidence Top 40 on model legs
class _FakeV7:
    """Stands in for _V7: every leg gets a model chance equal to its price chance plus 0.01 (so every leg passes a
    zero-edge value test); the builder takes the 5 likeliest senior legs, one per fixture."""
    instances = []

    def __init__(self, data_root, cache_dir, window_days=60, log=None):
        self.cfg, self.calls = {"max_legs": 5}, []
        _FakeV7.instances.append(self)

    def model_for(self, d):
        return {"as_of": d}

    def annotate(self, pairs, legs, model):
        self.calls.append(model["as_of"])
        for l in legs:
            l["fair_chance"] = min(0.99, l["p_win"] + 0.01)
        return len(legs)

    def hook(self, legs):
        best = {}
        for r in legs:
            if r["senior"] and r["outcome"] is not None and (r["eventId"] not in best
                                                                or r["fair_chance"] > best[r["eventId"]]["fair_chance"]):
                best[r["eventId"]] = r
        return {"EVIDENCE40": (sorted(best.values(), key=lambda r: -r["fair_chance"])[:5], "")}


def test_run_v6_v7_arm_is_audited_against_price_only(tmp_path, monkeypatch):
    _write_v6(str(tmp_path), 9)
    _FakeV7.instances.clear()
    monkeypatch.setattr(bt, "_V7", _FakeV7)
    rep = bt.run_v6(str(tmp_path), routing=True, slips=True, n_boot=50, v7=True)
    fake = _FakeV7.instances[0]
    assert fake.calls == ["2026-01-08", "2026-01-09"]                 # test days only, each with its own date's model
    assert rep["meta"]["v7"]["days"]["2026-01-09"]["model"] is True and bt.V7_CAVEAT in rep["meta"]["caveats"]
    ev = rep["arm_comparison"]["EVIDENCE40"]
    assert ev["days"] == 2 and ev["uses_fitted_flag_rule"] is False
    assert ev["bands"]["all"]["arm"]["legs"] == 10                    # 5 a day, every one graded
    g = ev["d1_archived_gate"]
    assert g["passes"] is False and g["countable_days"] == 2 and g["in_sample_days_excluded"] == 0
    assert rep["slips"]["EVIDENCE40"]["built"] == 2
    assert "EVIDENCE40" in rep["slip_audit"]
    # without v7 nothing changes
    plain = bt.run_v6(str(tmp_path), routing=True, slips=True, n_boot=50)
    assert "EVIDENCE40" not in plain["arm_comparison"] and "v7" not in plain["meta"]


def test_contract_v7_cfg_drops_the_doc():
    cfg = bt._contract_v7_cfg()
    assert "_doc" not in cfg and isinstance(cfg, dict)


def test_run_v6_v7_real_modules_smoke(tmp_path):
    """The real v7 model and builder run end to end on the synthetic archive (no assumption about how many legs the
    model can price there): the arm is reported and the gate fails on 2 days."""
    pytest.importorskip("tools.hfpts_model_v7")
    pytest.importorskip("tools.hfpts_slips_v7")
    _write_v6(str(tmp_path), 9)
    rep = bt.run_v6(str(tmp_path), routing=True, slips=True, n_boot=50, v7=True, v7_cache_dir=str(tmp_path / "v7c"))
    assert set(rep["meta"]["v7"]["days"]) == {"2026-01-08", "2026-01-09"}
    assert "EVIDENCE40" in rep["slips"] and rep["arm_comparison"]["EVIDENCE40"]["d1_archived_gate"]["passes"] is False
    json.dumps(rep, allow_nan=False)
