"""[2026-10-17 WS8 / D9] ``run._stamp_odds_open``: the first scrape's price survives every later run."""
from __future__ import annotations

import json

from .run import _stamp_odds_open


def _res(**odds):
    return {"records": [{"eventId": "e1", "candidates": [
        {"type_key": k, "odds": v} for k, v in odds.items()]}, {"eventId": "e2", "candidates": [
            {"type_key": "X", "odds": 3.0}]}]}


def _store(tmp_path):
    return tmp_path / "odds_open_2026-10-17.json"


def _read(p):
    return json.loads(p.read_text(encoding="utf-8"))["odds"]


def test_first_run_records_the_prices_and_stamps_nothing(tmp_path):
    res = _res(A=1.70)
    assert _stamp_odds_open(res, _store(tmp_path)) == 0
    assert "odds_open" not in res["records"][0]["candidates"][0]
    assert _read(_store(tmp_path)) == {"e1|A": 1.70, "e2|X": 3.0}


def test_rerun_stamps_the_first_price_and_first_write_wins(tmp_path):
    p = _store(tmp_path)
    _stamp_odds_open(_res(A=1.80, B=2.00), p)                  # run 1
    r2 = _res(A=1.70, B=1.90, C=2.5)                           # run 2: C is new
    assert _stamp_odds_open(r2, p) == 3                        # A, B and e2|X
    a, b, c = r2["records"][0]["candidates"]
    assert (a["odds_open"], a["odds"]) == (1.80, 1.70) and (b["odds_open"], b["odds"]) == (2.00, 1.90)
    assert "odds_open" not in c                                # first sighting of C: nothing to compare
    r3 = _res(A=1.60, B=1.85, C=2.4)
    assert _stamp_odds_open(r3, p) == 4
    a, b, c = r3["records"][0]["candidates"]
    assert (a["odds_open"], b["odds_open"], c["odds_open"]) == (1.80, 2.00, 2.5)     # never overwritten
    assert _read(p) == {"e1|A": 1.80, "e1|B": 2.00, "e1|C": 2.5, "e2|X": 3.0}


def test_a_candidate_absent_from_run_2_keeps_run_1s_price_in_run_3(tmp_path):
    p = _store(tmp_path)
    _stamp_odds_open(_res(X=2.2), p)                           # run 1 prices X at 2.2
    _stamp_odds_open(_res(Y=1.5), p)                           # run 2 does not carry X
    r3 = _res(X=1.9, Y=1.4)                                    # run 3 reprices X
    _stamp_odds_open(r3, p)
    x, y = r3["records"][0]["candidates"]
    assert x["odds_open"] == 2.2 and x["odds"] == 1.9          # NOT 1.5-run's file, NOT its own price
    assert y["odds_open"] == 1.5


def test_store_is_seeded_from_an_existing_method_file_once(tmp_path):
    m = tmp_path / "method_2026-10-17.json"
    m.write_text(json.dumps({"records": [{"eventId": "e1", "candidates": [
        {"type_key": "A", "odds": 1.80}, {"type_key": "B", "odds": 2.0, "odds_open": 2.2}]}]}), encoding="utf-8")
    p = _store(tmp_path)
    res = _res(A=1.70, B=1.90)
    assert _stamp_odds_open(res, p, m) == 2
    assert [c["odds_open"] for c in res["records"][0]["candidates"]] == [1.80, 2.2]
    m.unlink()                                                 # the store alone carries it from here on
    r2 = _res(A=1.60)
    _stamp_odds_open(r2, p, m)
    assert r2["records"][0]["candidates"][0]["odds_open"] == 1.80


def test_unreadable_store_starts_empty_and_is_rewritten(tmp_path):
    p = _store(tmp_path)
    p.write_text("{not json", encoding="utf-8")
    assert _stamp_odds_open(_res(A=1.7), p) == 0
    assert _read(p) == {"e1|A": 1.7, "e2|X": 3.0}
    p.write_text("[]", encoding="utf-8")
    assert _stamp_odds_open(_res(A=1.7), p) == 0
