"""Offline tests for tools/fetch_results.py (WS2a/WS9-E). Every network wrapper is monkeypatched.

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
