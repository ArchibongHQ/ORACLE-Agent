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


def test_real_gate_numbers():
    if not os.path.isdir(os.path.join(REAL_ROOT, "fixtures", "archive")):
        pytest.skip("real data folder not present")
    r = bt.run(REAL_ROOT, "2026-10-19", "2026-11-08", floors=(1.0,), sizes=(10,))
    assert r["meta"]["days"] == 19
    # 163514 before load_days skipped fixtures already counted on an earlier date
    # (sr:match:73215802 on 10-22/10-23, sr:match:74735324 on 11-07/11-08): -88 legs
    assert r["meta"]["candidates"] == 163426
