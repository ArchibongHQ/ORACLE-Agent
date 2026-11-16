"""Offline tests for tools/fetch_results.py (WS2a/WS9-E). Every network wrapper is monkeypatched.

Run: py -3 -m pytest tools/test_fetch_results.py -q
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import fetch_results as fr  # noqa: E402
from tools import settle_daily as sd  # noqa: E402

NOW = datetime(2026, 10, 16, 12, 0, tzinfo=timezone.utc)


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _one_at_a_time(monkeypatch):
    """These tests pin the in-order path (fake clocks, exact stop counts). The parallel path has its own tests below."""
    monkeypatch.setenv("ORACLE_RESULTS_WORKERS", "1")


def _method(*eids: str) -> dict:
    return {"records": [
        {"eventId": e, "home": f"H{i}", "away": f"A{i}", "kickoff_utc": "2026-10-15T16:45:00Z",
         "candidates": [{"type_key": "x"}]}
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
    # Hermetic by default. The WS9-E `match_details` fetch is a THIRD network
    # call; it must never fire inside a test unless the test asks for it (see
    # `_match_details`, which overrides this).
    monkeypatch.setattr(fr, "_match_details_counts", lambda n: None)


def _md_doc(corners=(7, 3), corners_1h=(5, 1), cards=(3, 2), cards_1h=(1, 1),
            yellow=(2, 1), red=(1, 1)):
    """A canned gismo `match_details` document (the shape `test_scrape_specials.py` pins)."""
    return {
        "corners": {"total": {"home": corners[0], "away": corners[1]},
                    "p1": {"home": corners_1h[0], "away": corners_1h[1]}},
        "cards": {"total": {"home": cards[0], "away": cards[1]},
                  "p1": {"home": cards_1h[0], "away": cards_1h[1]},
                  "yellow": {"home": yellow[0], "away": yellow[1]},
                  "red": {"home": red[0], "away": red[1]}},
        "offsides": {"total": {"home": 1, "away": 0}},
        "fouls": {"total": {"home": 12, "away": 15}},
        "shots": {"total": {"home": 14, "away": 11}},
        "sot": {"total": {"home": 6, "away": 6}},
    }


def _match_details(monkeypatch, doc=None, raises=False):
    """Answer `_match_details_counts` from the scraper's OWN parser, offline.

    `_parse_match_details_counts` and `_fetch_match_details` stay the single
    definition of the feed (a new copy here would defeat the point), so the
    canned document goes through the real parser; only the network hop is
    replaced.
    """
    if raises:
        def boom(n):
            raise OSError("match_details down")
        monkeypatch.setattr(fr, "_match_details_counts", boom)
        return
    sf = fr._sf()
    monkeypatch.setattr(
        fr, "_match_details_counts",
        lambda n: sf._parse_match_details_counts(doc if doc is not None else _md_doc()),
    )


def test_match_details_counts_round_trip_into_the_recorded_shape(monkeypatch):
    _patch(monkeypatch, {10: {"matches": [_m(111, 3, 1, 2, 0, (7, 2))]}})
    _match_details(monkeypatch)
    blob, c = fr.fetch_results(_method("sr:match:111"), "2026-10-15", NOW)
    assert c == {"fixtures": 1, "resolved": 1, "unplayed": 0, "errors": 0}
    r = blob["results"][0]
    # Cards: yellow + red combined, plus the halves and the colour splits.
    assert r["cards"] == {"home": 3, "away": 2, "home_1h": 1, "away_1h": 1,
                          "yellow": {"home": 2, "away": 1}, "red": {"home": 1, "away": 1}}
    assert r["offsides"] == {"home": 1, "away": 0}
    assert r["fouls"] == {"home": 12, "away": 15}
    assert r["shots"] == {"home": 14, "away": 11}
    assert r["sot"] == {"home": 6, "away": 6}
    assert r["corners_1h"] == {"home": 5, "away": 1}
    # FT corners keep coming from the lastx document, not match_details.
    assert r["corners"] == {"home": 7, "away": 2}


def test_match_details_round_trips_into_the_fixture_result(monkeypatch):
    _patch(monkeypatch, {10: {"matches": [_m(111, 3, 1, 2, 0, (7, 2))]}})
    _match_details(monkeypatch)
    blob, _ = fr.fetch_results(_method("sr:match:111"), "2026-10-15", NOW)
    r = sd.read_recorded_results(json.loads(json.dumps(blob)))[0]
    assert r.cards == (3, 2) and r.cards_1h == (1, 1)
    assert r.yellow == (2, 1) and r.red == (1, 1)
    assert r.offsides == (1, 0) and r.fouls == (12, 15)
    assert r.shots == (14, 11) and r.sot == (6, 6)
    assert r.corners_1h == (5, 1)


def test_a_failing_match_details_fetch_leaves_the_fields_absent(monkeypatch, capsys):
    _patch(monkeypatch, {10: {"matches": [_m(111, 3, 1, 2, 0, (7, 2))]}})
    _match_details(monkeypatch, raises=True)
    blob, c = fr.fetch_results(_method("sr:match:111"), "2026-10-15", NOW)
    # The score is still written, the fixture is not an error, and nothing raised.
    assert c == {"fixtures": 1, "resolved": 1, "unplayed": 0, "errors": 0}
    r = blob["results"][0]
    assert r["home_goals"] == 3 and r["corners"] == {"home": 7, "away": 2}
    for key in ("cards", "offsides", "fouls", "shots", "sot", "corners_1h"):
        assert key not in r
    assert "match_details 111 failed" in capsys.readouterr().err


def test_counts_to_recorded_never_zero_fills():
    assert fr._counts_to_recorded(None) == {}
    assert fr._counts_to_recorded({}) == {}
    # FT corners are the lastx document's job; match_details never writes them here.
    assert fr._counts_to_recorded({"corners": (7, 3)}) == {}
    # A lone colour split is recorded as a split, not invented into a card count.
    assert fr._counts_to_recorded({"yellow": (2, 1)}) == {
        "cards": {"yellow": {"home": 2, "away": 1}}}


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


# --- 2026-10-18 audit fixes -------------------------------------------------------------------

def _real_ids(k: int, start: int = 74000000) -> list[str]:
    return [f"sr:match:{start + i}" for i in range(k)]


def test_records_without_candidates_are_skipped(monkeypatch):
    _patch(monkeypatch, {10: {"matches": [_m(111), _m(222)]}})
    method = _method("sr:match:111", "sr:match:222")
    del method["records"][1]["candidates"]
    blob, c = fr.fetch_results(method, "2026-10-15", NOW)
    assert [r["event_id"] for r in blob["results"]] == ["sr:match:111"] and c["fixtures"] == 1


def test_second_run_resolves_further_ids_instead_of_repeating(monkeypatch, tmp_path):
    ids = _real_ids(6)
    mp, out = tmp_path / "m.json", tmp_path / "r.json"
    mp.write_text(json.dumps(_method(*ids)), encoding="utf-8")
    all_docs = {10: {"matches": [_m(int(e.rsplit(":", 1)[-1])) for e in ids]}}
    fetched: list[str] = []
    _patch(monkeypatch, all_docs)
    monkeypatch.setattr(fr, "_match_info_ids", lambda n: (
        fetched.append(n), {"home": {"uid": 10, "id": 1}, "away": {"uid": 20, "id": 2}})[1])
    ticks = iter(range(10_000))
    monkeypatch.setattr(fr, "time", SimpleNamespace(monotonic=lambda: next(ticks), sleep=lambda s: None))
    monkeypatch.setattr(fr, "DEADLINE_SEC", 3.5)       # deadline allows 3 fixtures per run
    args = ["--date", "2026-10-15", "--method", str(mp), "--out", str(out)]
    assert fr.main(args) == 0
    first = json.loads(out.read_text(encoding="utf-8"))
    assert [r["event_id"] for r in first["results"]] == ids[:3]
    assert first["header"]["deferred"] == ids[3:]
    n_first = len(fetched)
    assert fr.main(args) == 0
    second = json.loads(out.read_text(encoding="utf-8"))
    assert {r["event_id"] for r in second["results"]} == set(ids)          # progress: 3 -> 6
    assert fetched[n_first:] == [e.rsplit(":", 1)[-1] for e in ids[3:]]    # no id re-fetched
    assert "deferred" not in second["header"]


def test_deferred_ids_are_tried_first(monkeypatch):
    ids = _real_ids(4)
    order: list[str] = []
    monkeypatch.setattr(fr, "_match_info_ids", lambda n: (order.append(n), None)[1])
    prior = {"header": {"deferred": [ids[3]]}, "results": []}
    fr.fetch_results(_method(*ids), "2026-10-15", NOW, prior=prior)
    assert order[0] == ids[3].rsplit(":", 1)[-1]


def test_none_from_match_info_counts_as_outage_via_gismo_doc(monkeypatch):
    """Production reality: `_sb_get` swallows errors, so `_gismo_doc` returns None, never raises."""
    monkeypatch.setattr(fr, "_sf", lambda: SimpleNamespace(_gismo_doc=lambda q: None, _SB_PACE=0))
    seen: list[str] = []
    real = fr._match_info_ids
    monkeypatch.setattr(fr, "_match_info_ids", lambda n: (seen.append(n), real(n))[1])
    eids = _real_ids(fr.MAX_CONSECUTIVE_ERRORS + 5)
    blob, c = fr.fetch_results(_method(*eids), "2026-10-15", NOW)
    assert len(seen) == fr.MAX_CONSECUTIVE_ERRORS                 # stopped at the threshold
    assert c["errors"] == len(eids) and blob["results"] == []
    assert blob["header"]["deferred"] == eids[fr.MAX_CONSECUTIVE_ERRORS:]


def test_synthetic_1111_ids_stay_exempt_from_the_outage_stop(monkeypatch):
    seen: list[str] = []
    monkeypatch.setattr(fr, "_match_info_ids", lambda n: (seen.append(n), None)[1])
    eids = [f"sr:match:1111{i:04d}" for i in range(fr.MAX_CONSECUTIVE_ERRORS + 3)]
    fr.fetch_results(_method(*eids), "2026-10-15", NOW)
    assert len(seen) == len(eids)


def _flagged(**flags):
    m = _m(111, 3, 0)
    m.update(flags)
    return m


def test_walkover_canceled_postponed_and_abandoned_are_not_graded(monkeypatch):
    for flags in ({"walkover": True}, {"canceled": True}, {"postponed": 1},
                  {"status": {"name": "Abandoned"}}, {"status": "cancelled"}):
        _patch(monkeypatch, {10: {"matches": [_flagged(**flags)]}})
        blob, c = fr.fetch_results(_method("sr:match:111"), "2026-10-15", NOW)
        assert blob["results"] == [] and c["unplayed"] == 1 and c["resolved"] == 0, flags
    _patch(monkeypatch, {10: {"matches": [_flagged(walkover=False, canceled=None)]}})
    blob, c = fr.fetch_results(_method("sr:match:111"), "2026-10-15", NOW)
    assert c["resolved"] == 1                                     # falsy flags: a normal result


def test_result_without_period_and_without_ft_is_not_used(monkeypatch):
    m = {"_id": 111, "result": {"home": 3, "away": 0}, "teams": {}}
    _patch(monkeypatch, {10: {"matches": [m]}})
    blob, c = fr.fetch_results(_method("sr:match:111"), "2026-10-15", NOW)
    assert blob["results"] == [] and c["unplayed"] == 1


# ---- 2026-11-08: parallel fetch (an 895-fixture slate deferred 736 fixtures at 480 s one at a time)
def test_parallel_fetch_resolves_every_fixture_in_record_order(monkeypatch):
    monkeypatch.setenv("ORACLE_RESULTS_WORKERS", "4")
    ids = [f"sr:match:{70000000 + i}" for i in range(40)]
    monkeypatch.setattr(fr, "_match_info_ids", lambda n: {"home": {"uid": int(n), "id": 1}, "away": {"uid": None, "id": None}})
    monkeypatch.setattr(fr, "_lastx", lambda uid, tid: {"matches": [_m(uid)]} if uid else None)
    monkeypatch.setattr(fr, "_find_match", lambda doc, n: next((m for m in doc["matches"] if str(m["_id"]) == n), None))
    monkeypatch.setattr(fr, "_match_details_counts", lambda n: None)
    blob, counts = fr.fetch_results(_method(*ids), "2026-10-15", now=NOW)
    assert counts["resolved"] == 40 and counts["errors"] == 0 and "deferred" not in blob["header"]
    assert [r["event_id"] for r in blob["results"]] == ids


def test_parallel_fetch_stops_on_outage_and_defers_in_record_order(monkeypatch):
    monkeypatch.setenv("ORACLE_RESULTS_WORKERS", "4")
    ids = [f"sr:match:{70000000 + i}" for i in range(60)]
    monkeypatch.setattr(fr, "_match_info_ids", lambda n: None)          # gismo down: every lookup empty
    blob, counts = fr.fetch_results(_method(*ids), "2026-10-15", now=NOW)
    d = blob["header"]["deferred"]
    assert counts["errors"] == 60 and d and len(d) <= 60 - fr.MAX_CONSECUTIVE_ERRORS
    assert d == sorted(d, key=ids.index)


def test_results_workers_env_is_clamped(monkeypatch):
    for raw, want in (("0", 1), ("3", 3), ("99", 8), ("x", 8)):
        monkeypatch.setenv("ORACLE_RESULTS_WORKERS", raw)
        assert fr.results_workers() == want


def test_snapshot_backfill_keeps_only_fixtures_kicking_off_that_date_after_the_scrape(tmp_path):
    """v7 Phase 1: --snapshot builds records for every gradeable fixture of the slate, not just analysed ones."""
    import gzip
    snap = {"scraped_at": "2026-11-13T05:14:49Z", "events": [
        {"eventId": "sr:match:1", "home": "A", "away": "B", "kickoff_utc": "2026-11-13T15:00:00Z"},
        {"eventId": "sr:match:2", "home": "C", "away": "D", "kickoff_utc": "2026-11-13T05:00:00Z"},  # already started
        {"eventId": "sr:match:3", "home": "E", "away": "F", "kickoff_utc": "2026-11-14T15:00:00Z"},  # next day
        {"home": "G", "away": "H", "kickoff_utc": "2026-11-13T18:00:00Z"},                         # no id
    ]}
    p = tmp_path / "sportybet_2026-11-13.json.gz"
    with gzip.open(p, "wt", encoding="utf-8") as f:
        json.dump(snap, f)
    recs = fr.method_from_snapshot(p, "2026-11-13")["records"]
    assert [r["eventId"] for r in recs] == ["sr:match:1"]
    assert recs[0]["candidates"] and recs[0]["home"] == "A"
