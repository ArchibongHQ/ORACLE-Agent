"""Offline tests for tools/fetch_results.py (WS2a). The two network wrappers are monkeypatched.

Run: py -3 -m pytest tools/test_fetch_results.py -q
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import fetch_results as fr  # noqa: E402
from tools import settle_daily as sd  # noqa: E402

NOW = datetime(2026, 10, 16, 12, 0, tzinfo=timezone.utc)


def _method(*eids: str) -> dict:
    return {"records": [
        {"eventId": e, "home": f"H{i}", "away": f"A{i}", "kickoff_utc": "2026-10-15T16:45:00Z"}
        for i, e in enumerate(eids)
    ]}


def _m(mid, hg=2, ag=1, hth=1, ath=0, corners=(6, 4), result=True):
    m = {"_id": mid, "teams": {"home": {"_id": 1}, "away": {"_id": 2}}}
    if result:
        m["result"] = {"home": hg, "away": ag}
        m["periods"] = {"ft": {"home": hg, "away": ag}, "p1": {"home": hth, "away": ath}}
        m["corners"] = {"home": corners[0], "away": corners[1]}
    return m


def _patch(monkeypatch, docs: dict[int, dict]):
    """uid i -> doc; home uid = 10, away uid = 20 for every fixture."""
    monkeypatch.setattr(fr, "_match_info_ids",
                        lambda n: {"home": {"uid": 10, "id": 1}, "away": {"uid": 20, "id": 2}})
    monkeypatch.setattr(fr, "_lastx", lambda uid, tid: docs.get(uid))


def test_a_match_found_by_id_gives_ft_ht_corners(monkeypatch):
    _patch(monkeypatch, {10: {"matches": [_m(111, 3, 1, 2, 0, (7, 2))]}})
    blob, c = fr.fetch_results(_method("sr:match:111"), "2026-10-15", NOW)
    assert c == {"fixtures": 1, "resolved": 1, "unplayed": 0, "errors": 0}
    r = blob["results"][0]
    assert (r["event_id"], r["home_goals"], r["away_goals"]) == ("sr:match:111", 3, 1)
    assert (r["home_goals_ht"], r["away_goals_ht"]) == (2, 0)
    assert r["corners"] == {"home": 7, "away": 2}
    assert blob["header"]["recorded"] is True and blob["header"]["synthetic"] is False


def test_b_same_teams_different_id_is_ignored(monkeypatch):
    _patch(monkeypatch, {10: {"matches": [_m(999, 5, 5)]}, 20: {"matches": [_m(998, 4, 4)]}})
    blob, c = fr.fetch_results(_method("sr:match:111"), "2026-10-15", NOW)
    assert blob["results"] == [] and c["resolved"] == 0 and c["unplayed"] == 1


def test_c_match_without_result_is_unplayed_not_emitted(monkeypatch):
    _patch(monkeypatch, {10: {"matches": [_m(111, result=False)]}})
    blob, c = fr.fetch_results(_method("sr:match:111"), "2026-10-15", NOW)
    assert blob["results"] == [] and c["unplayed"] == 1 and c["resolved"] == 0 and c["errors"] == 0


def test_d_home_doc_misses_away_doc_hits(monkeypatch):
    _patch(monkeypatch, {10: {"matches": [_m(5)]}, 20: {"matches": [_m(111, 0, 2, 0, 1, (3, 9))]}})
    blob, c = fr.fetch_results(_method("sr:match:111"), "2026-10-15", NOW)
    assert c["resolved"] == 1
    assert (blob["results"][0]["home_goals"], blob["results"][0]["away_goals"]) == (0, 2)
    assert blob["results"][0]["corners"] == {"home": 3, "away": 9}


def test_e_round_trips_through_read_recorded_results(monkeypatch):
    _patch(monkeypatch, {10: {"matches": [_m(111, 2, 2, 1, 1, (5, 5)), _m(222, 1, 0, 0, 0, (8, 1))]}})
    blob, _ = fr.fetch_results(_method("sr:match:111", "sr:match:222"), "2026-10-15", NOW)
    blob = json.loads(json.dumps(blob))
    got = {r.event_id: r for r in sd.read_recorded_results(blob)}
    assert set(got) == {"sr:match:111", "sr:match:222"}
    r = got["sr:match:222"]
    assert (r.home_goals, r.away_goals, r.home_goals_ht, r.away_goals_ht) == (1, 0, 0, 0)
    assert tuple(r.corners) == (8, 1) and r.source == "gismo-lastx"


def test_unreachable_gismo_counts_errors_and_future_kickoff_is_unplayed(monkeypatch):
    monkeypatch.setattr(fr, "_match_info_ids", lambda n: None)
    blob, c = fr.fetch_results(_method("sr:match:1"), "2026-10-15", NOW)
    assert c["errors"] == 1 and blob["results"] == []
    early = datetime(2026, 10, 15, 8, 0, tzinfo=timezone.utc)
    blob, c = fr.fetch_results(_method("sr:match:1"), "2026-10-15", early)
    assert c["unplayed"] == 1 and c["errors"] == 0


def test_extra_time_result_without_ft_is_not_used(monkeypatch):
    m = {"_id": 111, "result": {"home": 3, "away": 2, "period": "ot"}, "teams": {}}
    _patch(monkeypatch, {10: {"matches": [m]}})
    blob, c = fr.fetch_results(_method("sr:match:111"), "2026-10-15", NOW)
    assert blob["results"] == [] and c["unplayed"] == 1
    m["result"]["period"] = "nt"                       # normal time: a valid fallback when ft is absent
    blob, c = fr.fetch_results(_method("sr:match:111"), "2026-10-15", NOW)
    assert c["resolved"] == 1 and blob["results"][0]["home_goals"] == 3


def test_gismo_down_stops_after_consecutive_fetch_failures(monkeypatch):
    def boom(n):
        raise OSError("down")
    monkeypatch.setattr(fr, "_match_info_ids", boom)
    eids = [f"sr:match:{i}" for i in range(100, 100 + fr.MAX_CONSECUTIVE_ERRORS + 5)]
    calls = []
    monkeypatch.setattr(fr, "_match_info_ids", lambda n: (calls.append(n), boom(n)))
    blob, c = fr.fetch_results(_method(*eids), "2026-10-15", NOW)
    assert len(calls) == fr.MAX_CONSECUTIVE_ERRORS and c["errors"] == len(eids) and blob["results"] == []


def test_unknown_synthetic_id_is_not_counted_as_outage(monkeypatch):
    seen = []
    monkeypatch.setattr(fr, "_match_info_ids", lambda n: (seen.append(n), None)[1])
    eids = [f"sr:match:{1000 + i}" for i in range(fr.MAX_CONSECUTIVE_ERRORS + 3)]
    fr.fetch_results(_method(*eids), "2026-10-15", NOW)
    assert len(seen) == len(eids)                      # every one still tried


def test_main_keeps_earlier_resolved_results(monkeypatch, tmp_path):
    out = tmp_path / "r.json"
    mp = tmp_path / "m.json"
    mp.write_text(json.dumps(_method("sr:match:111", "sr:match:222")), encoding="utf-8")
    _patch(monkeypatch, {10: {"matches": [_m(111, 1, 0), _m(222, 2, 2)]}})
    assert fr.main(["--date", "2026-10-15", "--method", str(mp), "--out", str(out)]) == 0
    assert len(json.loads(out.read_text(encoding="utf-8"))["results"]) == 2
    _patch(monkeypatch, {10: {"matches": [_m(111, 1, 0)]}})        # a throttled later run resolves only one
    assert fr.main(["--date", "2026-10-15", "--method", str(mp), "--out", str(out)]) == 0
    ids = {r["event_id"] for r in json.loads(out.read_text(encoding="utf-8"))["results"]}
    assert ids == {"sr:match:111", "sr:match:222"}
