"""Tests for tools.scoreboard using small synthetic inputs (plus one optional real-data gate check)."""
import json
import math
from pathlib import Path

import pytest

from tools import scoreboard as sb


def row(date, eid, tk, outcome, odds=2.0, **kw):
    r = {"date": date, "eventId": eid, "type_key": tk, "market_type": "m", "method_version": "2026-10-20.1",
         "is_pick": False, "p": 0.5, "fair": 0.5, "odds": odds, "push": 0, "closing_odds": None, "outcome": outcome}
    r.update(kw)
    return r


def write_store(tmp_path, rows):
    p = tmp_path / "learning" / "outcomes.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    return p


def test_conditional_normalisation():
    h = row("2026-11-01", "a", "t", 1, method_version=sb.HFPTS1, p=0.4, fair=0.3, push=0.5)
    assert sb.cond(h, "p") == pytest.approx(0.8)
    assert sb.cond(h, "fair") == pytest.approx(0.6)
    o = dict(h, method_version="2026-10-20.1")
    assert sb.cond(o, "p") == 0.4


def test_stats_flat_profit_and_push():
    rs = [row("d", "a", "t", 1, odds=2.0), row("d", "b", "t", 0), row("d", "c", "t", "push"), row("d", "d", "t", None)]
    s = sb.stats(rs)
    assert s["n"] == 3 and s["hit"] == 0.5 and s["return"] == 0.0
    assert len(s["return_ci95"]) == 2


def test_dedup_keeps_later_date():
    rs = [row("2026-11-01", "a", "t", 0), row("2026-11-02", "a", "t", 1), row("2026-11-02", "b", "t", 1)]
    assert sorted((r["date"], r["eventId"]) for r in sb.dedup(rs)) == [("2026-11-02", "a"), ("2026-11-02", "b")]


def test_end_to_end(tmp_path):
    d = "2026-11-01"
    rows = [row(d, "a", "T1", 1, is_pick=True, method_version=sb.HFPTS1, odds=1.5, closing_odds=1.4),
            row(d, "b", "T1", 0, is_pick=True, method_version=sb.HFPTS1, odds=1.5, closing_odds=1.5),
            row(d, "b", "T2", 1, odds=1.8),
            row(d, "c", "T1", 0, market_type="sfpt_1up", method_version=sb.HFPTS1),
            row(d, "z", "T1", None, method_version=sb.HFPTS1),
            row("2026-11-02", "a", "T1", 0, is_pick=True, method_version=sb.HFPTS1)]
    store = write_store(tmp_path, rows)
    eng = tmp_path / "oracle_engine"
    eng.mkdir()
    leg = lambda e, t: {"eventId": e, "type_key": t, "odds": 1.5, "p": 0.6}
    (eng / f"method_{d}.json").write_text(json.dumps({
        "METHOD_VERSION": sb.HFPTS1,
        "slips": {"TOP39": [leg("a", "T1"), leg("b", "T1")], "X": [leg("a", "T1"), leg("z", "T1")]},
        "slips_meta": {"TOP39": {"p_joint": 0.36, "total_odds": 2.25}},
        "analyst": {"verdicts": {"a|T1": {"verdict": "KEEP", "source": "llm"},
                                 "b|T1": {"verdict": "MODIFY", "source": "llm", "to": "T2"},
                                 "z|T1": {"verdict": "REMOVE", "source": "llm"}}}}), encoding="utf-8")
    (eng / "method_2026-11-02.json").write_text(json.dumps({"METHOD_VERSION": "old", "slips": {"TOP39": []}}), encoding="utf-8")
    res = sb.build(tmp_path, store, None, None)
    assert res["meta"]["duplicates_dropped"] == 1
    assert res["flat"]["all"]["all"]["n"] == 4  # a(11-01) dropped, a(11-02), b T1, b T2, c
    assert res["flat"]["all"]["excluding_1up"]["n"] == 3
    v = res["verifier"]["all"]
    assert v["KEEP/llm"]["n"] == 1 and v["KEEP/llm"]["hit"] == 1.0
    assert v["REMOVE/llm"]["n"] == 0 and v["REMOVE/llm"]["n_ungraded"] == 1
    assert v["modify_replacements"]["n"] == 1 and v["modify_replacements"]["return"] == 0.8
    t = res["slips"]["by_date"][d]
    assert t["TOP39"]["all_won"] is False and t["X"]["all_won"] is None
    assert res["slips"]["totals"]["TOP39"]["lost_slips"] == 1
    assert res["price_vs_close"]["all"]["picks"]["n"] == 1
    assert "2026-11-02" not in res["slips"]["by_date"]
    out = tmp_path / "o.json"
    sb.main(["--data-root", str(tmp_path), "--out", str(out)])
    assert json.loads(out.read_text(encoding="utf-8"))["meta"]["rows_read"] == 6


def test_refunded_hfpts_row_is_normalised_in_calibration_and_by_market():
    # unconditional 0.63 with a 0.25 refund chance -> conditional 0.63 / 0.75 = 0.84; row was graded 1
    h = row("2026-11-01", "a", "t", 1, method_version=sb.HFPTS1, p=0.63, fair=0.45, push=0.25)
    b = sb.calib([h])["hfpts"]
    assert b["[0.8,0.9)"]["n"] == 1 and b["[0.8,0.9)"]["mean_engine_p"] == pytest.approx(0.84)
    assert b["[0.8,0.9)"]["mean_market_p"] == pytest.approx(0.6)
    assert b["[0.6,0.7)"]["n"] == 0  # not binned on the unnormalised 0.63
    rows = [dict(h, eventId=f"e{i}") for i in range(400)]
    m = sb.by_market(rows)["m"]
    assert m["mean_engine_p"] == pytest.approx(0.84) and m["mean_market_p"] == pytest.approx(0.6)


def test_power_formula_hand_computed():
    # profits +1, -1, -1: mean -1/3, sample sd = 2/sqrt(3) = 1.1547, se = 0.6667,
    # n = ceil(((1.96 + 0.8416) * 1.1547 / 0.05) ** 2) = ceil(4186.4) = 4187
    rows = [row("d", "a", "t", 1, is_pick=True, method_version=sb.HFPTS1),
            row("d", "b", "t", 0, is_pick=True, method_version=sb.HFPTS1),
            row("d", "c", "t", 0, is_pick=True, method_version=sb.HFPTS1)]
    p = sb.power(rows)
    assert p == {"n": 3, "sd": 1.1547, "se": 0.6667, "n_needed_80pct_power_5pt": 4187}


def test_bootstrap_deterministic_and_resamples_by_fixture():
    # two fixtures of 50 identical rows each (+1 / -1). Resampling whole fixtures gives
    # means of exactly -1, 0 or 1 (interval [-1, 1]); resampling rows would give ~[-0.2, 0.2].
    pairs = [("a", 1.0)] * 50 + [("b", -1.0)] * 50
    assert sb.boot_ci(pairs) == sb.boot_ci(pairs)
    assert sb.boot_ci(pairs) == [-1.0, 1.0]


def _method_file(tmp_path, d, verdicts):
    eng = tmp_path / "oracle_engine"
    eng.mkdir(exist_ok=True)
    (eng / f"method_{d}.json").write_text(json.dumps(
        {"METHOD_VERSION": sb.HFPTS1, "slips": {}, "analyst": {"verdicts": verdicts}}), encoding="utf-8")


def test_1up_verdict_excluded_from_excluding_1up_table(tmp_path):
    d = "2026-11-01"
    store = write_store(tmp_path, [row(d, "a", "T1", 1, market_type="sfpt_1up", method_version=sb.HFPTS1),
                                   row(d, "b", "T1", 0, method_version=sb.HFPTS1)])
    _method_file(tmp_path, d, {"a|T1": {"verdict": "KEEP", "source": "llm"},
                               "b|T1": {"verdict": "KEEP", "source": "llm"}})
    v = sb.build(tmp_path, store, None, None)["verifier"]
    assert v["all"]["KEEP/llm"]["n"] == 2
    assert v["excluding_1up"]["KEEP/llm"]["n"] == 1 and v["excluding_1up"]["KEEP/llm"]["hit"] == 0.0


def test_malformed_store_line_is_skipped_and_counted(tmp_path):
    store = write_store(tmp_path, [row("2026-11-01", "a", "t", 1), row("2026-11-01", "b", "t", 0)])
    with open(store, "a", encoding="utf-8") as f:
        f.write('\n{"date": "2026-11-01", "eventId": \n')
    res = sb.build(tmp_path, store, None, None)
    assert res["meta"]["rows_read"] == 2 and res["meta"]["malformed_lines_skipped"] == 1


REAL = Path(__file__).resolve().parent.parent / ".tmp" / "frozen" / "outcomes_2026-11-10.jsonl"


def test_gate_numbers_flat():
    if not REAL.exists():
        pytest.skip("frozen store not present")
    rows = sb.read_store(REAL, None, "2026-11-08")
    gr = sb.groups(rows)
    assert sb.stats(gr["all"], boot=False)["return"] == pytest.approx(-0.0826, abs=0.005)
    assert sb.stats(gr["picks"], boot=False)["return"] == pytest.approx(-0.0565, abs=0.005)
    assert sb.stats(gr["hfpts_picks"], boot=False)["return"] == pytest.approx(-0.0425, abs=0.005)


def _shadow(i, **kw):
    r = {"date": "2026-11-01", "eventId": f"e{i}", "type_key": "t", "family": "1x2", "odds": 2.0, "p_mkt": 0.5,
         "p_hat": 0.6, "p_power": 0.55, "p_shin": 0.5, "outcome": 1, "close_fair": 0.55, "clv": 0.1,
         "slips": ["TOP39"], "x12": "home",
         "fd": {"elo": [0.6, 0.2, 0.2], "h": {"gf": 1.0 + i, "shots_for": 10, "sot_for": 4, "corners_for": 5, "xg_for": 1.2},
                "a": {"gf": 1.0, "shots_for": 9, "sot_for": 3, "corners_for": 4, "xg_for": 1.0}}}
    r.update(kw)
    return r


def test_shadow_sections_absent_file_are_empty(tmp_path):
    s = sb.shadow_sections(tmp_path, None, None)
    assert s["fd"]["n"] == 0 and s["devig"]["n"] == 0 and s["clv"]["n"] == 0
    assert s["fd"]["elo_vs_market_1x2"]["n"] == 0


def test_shadow_sections_values_and_determinism(tmp_path):
    rows = [_shadow(i, outcome=1 if i % 2 else 0) for i in range(6)]
    p = tmp_path / "learning" / "v6_shadow.jsonl"
    p.parent.mkdir()
    p.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    a, b = sb.shadow_sections(tmp_path, None, None), sb.shadow_sections(tmp_path, None, None)
    assert a == b
    assert a["clv"]["by_slip_kind"]["TOP39"]["n"] == 6 and a["clv"]["all"]["mean_clv"] == 0.1
    assert a["fd"]["elo_vs_market_1x2"]["n"] == 6
    assert sum(t["n"] for t in a["fd"]["residual_by_tercile"]["gf"].values()) == 6
    assert a["devig"]["by_family"]["1x2"]["p_shin"]["mean_ll_diff_minus_market"] == 0.0



# ---------------------------------------------------------------- booked legs graded from book_as (v7 phase 0)
def _leg(eid, market, spec, sel, odds, p=None, **kw):
    return dict({"eventId": eid, "home": "H", "away": "A", "odds": odds, "p": p,
                 "book_as": {"market_name": market, "specifier": spec, "selection_desc": sel}}, **kw)


def _results(tmp_path, date, rows):
    p = tmp_path / "results" / f"results_{date}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"results": rows}), encoding="utf-8")


def _score(eid, hg, ag):
    return {"event_id": eid, "home_goals": hg, "away_goals": ag, "home_goals_ht": 0, "away_goals_ht": 0}


def test_slips_report_grades_distinct_legs_and_lists_unsettled(tmp_path):
    _results(tmp_path, "2026-11-15", [_score("a", 2, 1), _score("b", 0, 0)])
    _results(tmp_path, "2026-11-16", [_score("c", 1, 1), _score("a", 9, 9)])     # next day: late kick-off only
    res = sb.load_results(tmp_path, "2026-11-15")
    assert set(res) == {"a", "b", "c"} and res["a"]["home_goals"] == 2           # the earliest file wins
    over_a = _leg("a", "Over/Under", "total=2.5", "Over 2.5", 1.5, 0.7, tier="A")
    slips = {"one": [over_a, _leg("b", "Over/Under", "total=2.5", "Over 2.5", 2.0, 0.5, tier="B")],
             "two": [dict(over_a), _leg("c", "GG/NG", "", "Yes", 1.8, 0.6),
                     _leg("zz", "GG/NG", "", "Yes", 1.8, 0.6), _leg("a", "No Such Market", "", "Yes", 1.8)]}
    rep = sb.slips_report(slips, res)
    d = rep["distinct_legs"]
    assert d["legs"] == 5 and d["settled"] == 3 and d["unsettled"] == 2 and d["won"] == 2 and d["decided"] == 3
    assert d["win_rate"] == pytest.approx(0.6667) and d["claimed"] == pytest.approx(0.6)
    assert d["return"] == pytest.approx((0.5 - 1 + 0.8) / 3, abs=1e-4)
    assert d["price_needs"] == pytest.approx((1 / 1.5 + 1 / 2 + 1 / 1.8) / 3, abs=1e-4)
    assert rep["slips"]["one"]["all_won"] is False and rep["slips"]["one"]["won"] == 1
    assert rep["slips"]["two"]["all_won"] is None and rep["slips"]["two"]["unsettled"] == 2
    why = {u["eventId"]: u["why"] for u in rep["unsettled"]}
    assert why["zz"] == "no final score in the results files" and why["a"]
    assert rep["by_tier"]["A"]["won"] == 1 and rep["by_tier"]["B"]["won"] == 0
    assert rep["by_price_band"]["[1.5,2)"]["legs"] == 4 and rep["by_market"]["Over/Under"]["legs"] == 2


def test_slip_file_and_booked_cli(tmp_path, capsys):
    _results(tmp_path, "2026-11-15", [_score("a", 2, 1)])
    f = tmp_path / "slips.json"
    f.write_text(json.dumps({"date": "2026-11-15", "slips": {"s": [
        {"eventId": "a", "odds": 1.5, "p": 0.7,
         "bookAs": {"market_name": "Over/Under", "specifier": "total=2.5", "selection_desc": "Over 2.5"}}]}}),
        encoding="utf-8")
    out = tmp_path / "o.json"
    rep = sb.main(["--data-root", str(tmp_path), "--slip-file", str(f), "--out", str(out)])
    assert rep["slips"]["s"]["all_won"] is True and rep["distinct_legs"]["return"] == 0.5
    assert json.loads(out.read_text(encoding="utf-8"))["meta"]["date"] == "2026-11-15"
    assert "slip s:" in capsys.readouterr().out
    m = tmp_path / "oracle_engine" / "method_2026-11-15.json"
    m.parent.mkdir()
    m.write_text(json.dumps({"slip_layout": "ladder-v1", "slips": {"TOP39": [
        _leg("a", "Over/Under", "total=2.5", "Over 2.5", 1.5, 0.7, v6={"family": "totals", "p_win": 0.65})]}}),
        encoding="utf-8")
    b = sb.main(["--data-root", str(tmp_path), "--booked", "--from", "2026-11-15", "--to", "2026-11-15"])
    assert b["meta"]["method_files_used"] == ["2026-11-15"]
    assert b["all_days"]["by_family"]["totals"]["claimed_p_win"] == 0.65
    assert b["by_date"]["2026-11-15"]["slip_layout"] == "ladder-v1" and "_rows" not in b["by_date"]["2026-11-15"]


def test_claim_is_compared_given_no_refund_and_half_results_are_counted():
    """Review finding: p includes the refund chance, the decided win rate does not."""
    res = {"a": _score("a", 1, 1), "b": _score("b", 2, 1), "c": _score("c", 3, 0), "d": _score("d", 2, 0)}

    def over2(e):
        return _leg(e, "Over/Under", "total=2", "Over 2", 1.25, 0.6, push=0.25)
    quarter = _leg("d", "Over/Under", "total=1.75", "Over 1.75", 1.5, 0.7)             # 2 goals: half-win
    rep = sb.slips_report({"s": [over2("a"), over2("b"), over2("c"), quarter]}, res)
    d = rep["distinct_legs"]
    assert d["refunded"] == 1 and d["half_results"] == 1 and d["decided"] == 2 and d["won"] == 2
    assert d["claimed"] == pytest.approx(0.8) and d["actual_minus_claimed"] == pytest.approx(0.2)
    assert d["return"] == pytest.approx((0 + 0.25 + 0.25 + 0.25) / 4)
    assert rep["slips"]["s"]["all_won"] is True                 # refund + half-win, no loss, all settled
    older = sb.slips_report({"s": [over2("b")]}, res, claim_has_refund=False)
    assert older["distinct_legs"]["claimed"] == pytest.approx(0.6)


def test_legs_without_book_as_or_price_are_never_merged_or_fatal():
    res = {"a": _score("a", 2, 1)}
    slips = {"s": [{"eventId": "a", "type_key": "x", "odds": 1.5}, {"eventId": "a", "type_key": "y", "odds": 3.0},
                   _leg("a", "Over/Under", "total=2.5", "Over 2.5", None), "not a leg"],
             "t": [_leg("a", "Over/Under", "total=2.5", "Over 2.5", 1.5, 0.7),
                   _leg("a", "Over/Under", "total=2.5", "Over 2.5", 1.6, 0.7)],
             "note": "free text"}
    rep = sb.slips_report(slips, res)
    assert rep["distinct_legs"]["legs"] == 5 and rep["distinct_legs"]["settled"] == 2     # two prices = two bets
    assert rep["slips"]["s"]["unsettled"] == 3 and "note" not in rep["slips"]
    assert rep["distinct_legs"]["unsettled_why"]["no usable price on the leg"] == 1
    assert rep["slips"]["t"]["return"] == pytest.approx(0.55)


def test_session_slips_fixture_reproduces_the_recorded_grades():
    """The 15 Nov 2026 session's own slips, graded formally (plan v7 section 1): 26 of 39 at -9.0%, top tier
    0 of 2, and the live Best 40 29 of 38 at +5.9%."""
    from tools.test_backtest_v6 import REAL_ROOT
    if not Path(REAL_ROOT, "results", "results_2026-11-15.json").exists():
        pytest.skip("real data folder not present")
    f = Path(__file__).parent / "fixtures" / "session_slips_2026-11-15.json"
    s = sb.slip_file_report(REAL_ROOT, f)["slips"]
    a = s["Independent Top 40 - All 40"]
    assert (a["won"], a["decided"], a["return"]) == (26, 39, -0.0903)
    assert (s["Independent Top 40 - Tier A"]["won"], s["Independent Top 40 - Tier A"]["decided"]) == (0, 2)
    # two Best 40 fixtures had no final score when this was written (29 of 38, +5.9%): pin only what a late
    # score cannot change - the nine legs already lost
    b = s["Best 40 live"]
    assert b["decided"] - b["won"] == 9 and b["decided"] >= 38 and b["all_won"] is False


# ---------------------------------------------------------------- stats-v1: by story and badge, TOP39 beside (PR 5)
def _stats_leg(eid, tk, sel, odds, p, story, **badge):
    over = "Over" in sel
    return _leg(eid, "Over/Under" if over else "GG/NG", "total=2.5" if over else "", sel, odds, p,
                type_key=tk, stats=dict(story=story, **badge))


def _stats_day(tmp_path, layout="stats-v1"):
    d = "2026-11-22"
    _results(tmp_path, d, [_score("a", 2, 1), _score("b", 0, 0), _score("c", 1, 1)])
    co = tmp_path / "closing_odds"
    co.mkdir()
    (co / f"{d}.jsonl").write_text("\n".join(json.dumps(
        {"eventId": e, "type_key": t, "odds_closing": o, "seen_at": f"{d}T14:40:00Z", "kickoff_utc": f"{d}T15:00:00Z"})
        for e, t, o in (("a", "ta", 1.2), ("b", "tb", 2.0))), encoding="utf-8")
    a = _stats_leg("a", "ta", "Over 2.5", 1.5, 0.7, "GOALS", badge_ev=True, badge_value=True)
    b = _stats_leg("b", "tb", "Over 2.5", 2.0, 0.5, "GOALS", badge_value=True)
    c = _stats_leg("c", "tc", "Yes", 1.8, 0.6, "BTTS")
    top_c = _leg("c", "Over/Under", "total=2.5", "Over 2.5", 1.4, 0.8, type_key="tc2")
    m = tmp_path / "oracle_engine" / f"method_{d}.json"
    m.parent.mkdir()
    m.write_text(json.dumps({"slip_layout": layout, "slips": {
        "STATS_BEST": [a, b], "STATS_GOALS": [dict(a), dict(b)], "STATS_BTTS": [c], "TOP39": [dict(a), top_c]}}),
        encoding="utf-8")
    return d


def test_stats_v1_booked_breakdown_by_story_badge_with_top39(tmp_path):
    d = _stats_day(tmp_path)
    s = sb.main(["--data-root", str(tmp_path), "--booked", "--from", d, "--to", d])["all_days"]["stats"]
    g = s["by_story"]["GOALS"]
    assert g["legs"] == 2 and g["won"] == 1 and g["win_rate"] == 0.5 and g["claimed"] == 0.6 and g["return"] == -0.25
    assert g["mean_clv"] == pytest.approx((math.log(1.5 / 1.2) + 0.0) / 2, abs=1e-4) and g["clv_n"] == 2
    assert s["by_story"]["BTTS"]["won"] == 1 and s["by_story"]["BTTS"]["mean_clv"] is None
    assert [s["by_badge"][k]["legs"] for k in ("+EV", "+VALUE", "none")] == [1, 1, 1]   # both badges: counted once, +EV
    assert s["by_badge"]["+EV"]["won"] == 1 and s["by_badge"]["+VALUE"]["won"] == 0
    assert s["all_stats"]["legs"] == 3 and s["top39"]["legs"] == 2 and s["top39"]["won"] == 1
    assert s["top39"]["return"] == -0.25
    assert s["top39"]["mean_clv"] == pytest.approx(math.log(1.5 / 1.2), abs=1e-4)


def test_stats_breakdown_printed_and_absent_for_other_layouts(tmp_path, capsys):
    d = _stats_day(tmp_path)
    sb.main(["--data-root", str(tmp_path), "--booked", "--from", d, "--to", d])
    out = capsys.readouterr().out
    assert "TOP39 (price-only benchmark)" in out and "story GOALS" in out and "badge +EV" in out
    (tmp_path / "oracle_engine" / f"method_{d}.json").write_text(
        json.dumps({"slip_layout": "ladder-v1", "slips": {"TOP39": []}}), encoding="utf-8")
    rep = sb.main(["--data-root", str(tmp_path), "--booked", "--from", d, "--to", d])
    assert "stats" not in rep["all_days"] and "TOP39 (price" not in capsys.readouterr().out
