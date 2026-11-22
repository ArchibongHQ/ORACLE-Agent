"""Tests for tools.stats_clv: per-leg CLV, rolling per-story roll-up, alert below zero."""
import json
import math

import pytest

from tools import stats_clv as sc


def _leg(eid, tk, odds, story):
    return {"eventId": eid, "type_key": tk, "odds": odds, "stats": {"story": story}}


def _write(tmp_path, d, legs_by_kind, closes, layout="stats-v1"):
    eng = tmp_path / "oracle_engine"
    eng.mkdir(exist_ok=True)
    recs = [{"eventId": e, "kickoff_utc": f"{d}T15:00:00Z"} for k in legs_by_kind.values() for e in {l["eventId"] for l in k}]
    (eng / f"method_{d}.json").write_text(json.dumps({"slip_layout": layout, "slips": legs_by_kind, "records": recs}),
                                          encoding="utf-8")
    co = tmp_path / "closing_odds"
    co.mkdir(exist_ok=True)
    (co / f"{d}.jsonl").write_text("\n".join(json.dumps(
        {"eventId": e, "type_key": t, "odds_closing": o, "seen_at": f"{d}T14:40:00Z", "kickoff_utc": f"{d}T15:00:00Z"})
        for (e, t), o in closes.items()), encoding="utf-8")


def test_leg_rows_dedupe_skip_top39_and_missing_close(tmp_path):
    a, b, c = _leg("a", "T", 2.0, "GOALS"), _leg("b", "T", 1.5, "BTTS"), _leg("c", "T", 1.8, "GOALS")
    _write(tmp_path, "2026-11-22", {"STATS_BEST": [a, b], "STATS_GOALS": [dict(a)], "MORNING_KO": [dict(b)],
                                   "TOP39": [c, {"eventId": "d", "type_key": "T", "odds": 1.4}]},
           {("a", "T"): 1.6, ("b", "T"): 1.5})
    rows = sc.leg_rows(tmp_path, "2026-11-22")
    assert [(r["eventId"], r["story"]) for r in rows] == [("a", "GOALS"), ("b", "BTTS")]   # TOP39 legs are not stats legs
    assert rows[0]["clv_log"] == pytest.approx(math.log(2.0 / 1.6), abs=1e-6) and rows[1]["clv_log"] == 0.0


def test_leg_without_close_is_a_gap_not_zero(tmp_path):
    _write(tmp_path, "2026-11-22", {"STATS_BEST": [_leg("a", "T", 2.0, "GOALS")]}, {})
    r = sc.leg_rows(tmp_path, "2026-11-22")[0]
    assert r["clv_log"] is None and r["closing_odds"] is None
    res = sc.rollup([r], "2026-11-22")
    assert res["overall"]["measured"] == 0 and res["overall"]["all_time_mean"] is None and res["alerts"] == []


def test_non_stats_layout_and_later_dates_ignored(tmp_path):
    _write(tmp_path, "2026-11-20", {"STATS_BEST": [_leg("a", "T", 2.0, "GOALS")]}, {}, layout="evidence-v1")
    _write(tmp_path, "2026-11-23", {"STATS_BEST": [_leg("b", "T", 2.0, "GOALS")]}, {})
    assert sc.leg_rows(tmp_path, "2026-11-22") == []


def _rows(story, n, clv):
    return [{"date": "d", "eventId": f"{story}{i}", "type_key": "T", "story": story, "kickoff_utc": f"2026-11-{i % 28 + 1:02d}",
             "odds": 2.0, "closing_odds": 2.0, "clv_log": clv} for i in range(n)]


def test_rolling_window_alerts_only_full_negative_windows():
    rows = _rows("GOALS", 100, -0.02) + _rows("BTTS", 99, -0.05) + _rows("CARDS", 100, 0.03)
    res = sc.rollup(rows, "2026-11-22")
    assert res["by_story"]["GOALS"]["full"] and res["by_story"]["GOALS"]["mean"] == pytest.approx(-0.02)
    assert res["by_story"]["BTTS"]["full"] is False and res["by_story"]["BTTS"]["mean"] is None   # < 100 legs: no alert
    assert res["overall"]["measured"] == 299 and res["overall"]["window"] == 100
    names = " | ".join(res["alerts"])
    assert "GOALS" in names and "BTTS" not in names and "CARDS" not in names
    assert "Alert only" in res["alerts"][0]


def test_window_is_the_newest_100_legs():
    old, new = _rows("GOALS", 50, -0.5), _rows("GOALS", 100, 0.01)
    for i, r in enumerate(old):
        r["kickoff_utc"] = f"2026-10-{i % 28 + 1:02d}"
    res = sc.rollup(sorted(old + new, key=lambda r: r["kickoff_utc"]), "2026-11-22")
    assert res["overall"]["mean"] == pytest.approx(0.01) and res["alerts"] == []


def test_cli_writes_ledger_and_prints_alert(tmp_path, capsys):
    legs = [_leg(f"e{i}", "T", 2.0, "GOALS") for i in range(3)]
    _write(tmp_path, "2026-11-22", {"STATS_BEST": legs}, {(f"e{i}", "T"): 2.2 for i in range(3)})
    res = sc.main(["--data-root", str(tmp_path), "--as-of", "2026-11-22", "--roll", "3"])
    out = capsys.readouterr().out
    assert "ALERT:" in out and "GOALS" in out and res["overall"]["mean"] < 0
    led = json.loads((tmp_path / "learning" / "stats_clv.json").read_text(encoding="utf-8"))
    assert led["by_story"]["GOALS"]["measured"] == 3
    assert len((tmp_path / "learning" / "stats_clv_legs.jsonl").read_text(encoding="utf-8").splitlines()) == 3
