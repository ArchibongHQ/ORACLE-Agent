"""[2026-10-17 WS8 / D9] ``run._stamp_odds_open``: the first daily scrape's price survives re-runs."""
from __future__ import annotations

import json

from .run import _stamp_odds_open


def _res(**odds):
    return {"records": [{"eventId": "e1", "candidates": [
        {"type_key": k, "odds": v} for k, v in odds.items()]}, {"eventId": "e2", "candidates": [
            {"type_key": "X", "odds": 3.0}]}]}


def _prior(path, rec):
    path.write_text(json.dumps({"records": rec}), encoding="utf-8")


def test_first_run_stamps_nothing(tmp_path):
    res = _res(A=1.70)
    assert _stamp_odds_open(res, tmp_path / "method_2026-10-17.json") == 0
    assert "odds_open" not in res["records"][0]["candidates"][0]


def test_rerun_stamps_the_earlier_price_and_never_overwrites(tmp_path):
    p = tmp_path / "method_2026-10-17.json"
    _prior(p, [{"eventId": "e1", "candidates": [
        {"type_key": "A", "odds": 1.80},                      # first scrape: 1.80 -> becomes odds_open
        {"type_key": "B", "odds": 2.00, "odds_open": 2.20},   # already stamped: 2.20 wins over 2.00
    ]}])
    res = _res(A=1.70, B=1.90, C=2.5)                         # C is new in this run
    assert _stamp_odds_open(res, p) == 2
    a, b, c = res["records"][0]["candidates"]
    assert a["odds_open"] == 1.80 and a["odds"] == 1.70
    assert b["odds_open"] == 2.20 and b["odds"] == 1.90
    assert "odds_open" not in c                               # no earlier price for a new candidate
    assert "odds_open" not in res["records"][1]["candidates"][0]   # other event absent from the prior file


def test_third_run_keeps_the_original_open(tmp_path):
    p = tmp_path / "method_2026-10-17.json"
    _prior(p, [{"eventId": "e1", "candidates": [{"type_key": "A", "odds": 1.70, "odds_open": 1.80}]}])
    res = _res(A=1.60)
    _stamp_odds_open(res, p)
    assert res["records"][0]["candidates"][0]["odds_open"] == 1.80


def test_unreadable_prior_file_stamps_nothing(tmp_path):
    p = tmp_path / "method_2026-10-17.json"
    p.write_text("{not json", encoding="utf-8")
    assert _stamp_odds_open(_res(A=1.7), p) == 0
    p.write_text("[]", encoding="utf-8")
    assert _stamp_odds_open(_res(A=1.7), p) == 0
