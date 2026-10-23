"""[2026-10-03 A3] enrich_missing_only: a top-up pass over the events the main
pass left un-enriched. Offline - HTTP and every table loader are mocked.

The hazard it exists to avoid: enrich_sportybet_events checkpoints by calling
write_sportybet_sidecar(date, [subset]), which REPLACES the live sidecar with
only the list it was given. Run on a leftover subset that would delete every
already-enriched event.
"""
from __future__ import annotations

import json

import pytest

import scrape_fixtures as sf

TODAY = "2026-10-03"


def _ev(i: int, enriched: bool) -> dict:
    ev = {"eventId": f"sr:match:{i}", "home": f"H{i}", "away": f"A{i}", "kickoff_utc": f"2026-10-03T{10 + i % 10}:00:00Z"}
    ev["odds"] = {"1x2": {"home": 2.0}} if enriched else None
    ev["stats"] = {"form": {}} if enriched else None
    return ev


@pytest.fixture
def sidecar(tmp_path, monkeypatch):
    path = tmp_path / "sportybet_today.json"
    monkeypatch.setattr(sf, "SPORTYBET_SIDECAR", path)
    # [2026-10-23] `_utc_today` is the UTC-keyed helper; the pipeline's day is the WAT one
    # (`_wat_today`, the 2026-10-22 00:05 incident), and `enrich_missing_only` / the
    # past-date guards key off it. Pinning only the UTC helper left "today" as the real
    # clock date, so every sidecar this fixture wrote was refused as a past-date re-enrich.
    monkeypatch.setattr(sf, "_utc_today", lambda: TODAY)
    monkeypatch.setattr(sf, "_wat_today", lambda *a, **k: TODAY)

    for name in ("_load_xg_table", "_load_availability_table", "_load_referee_assignments_table",
                 "_load_injuries_table"):
        monkeypatch.setattr(sf, name, lambda *a, **k: {})
    monkeypatch.setattr(sf, "_load_weather_table", lambda events: {})
    monkeypatch.setattr(sf, "_load_referee_cards_table", lambda: ({}, {}))
    monkeypatch.setattr(sf.dns_bootstrap, "ensure", lambda hosts: None)
    monkeypatch.setattr(sf, "apply_xg_proxy", lambda row: None)

    def write(events, coverage=None):
        doc = {"date": TODAY, "events": events}
        if coverage is not None:
            doc["coverage"] = coverage
        path.write_text(json.dumps(doc), encoding="utf-8")

    return path, write


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_subset_enrich_keeps_all_events_merges_and_updates_coverage(sidecar, monkeypatch):
    path, write = sidecar
    events = [_ev(i, enriched=i < 3) for i in range(8)]  # 3 done, 5 missing
    write(events, coverage={"apiTotalNum": 8, "enriched": 3, "enrichedPct": 37.5, "eventsForDate": 8})
    seen: list[str] = []

    def fake_detail(eid, ko, home, away, **kw):
        seen.append(eid)
        return {"odds": {"1x2": {"home": 1.5}}, "stats": {"form": {}}, "statscoverage": None}

    monkeypatch.setattr(sf, "_fetch_fixture_detail", fake_detail)
    res = sf.enrich_missing_only()
    doc = _read(path)
    assert sorted(seen) == sorted(e["eventId"] for e in events[3:]), "only the un-enriched events are fetched"
    assert [e["eventId"] for e in doc["events"]] == [e["eventId"] for e in events], "order + length preserved"
    assert all(e["odds"] is not None for e in doc["events"])
    assert doc["events"][0]["odds"] == {"1x2": {"home": 2.0}}, "already-enriched events untouched"
    assert doc["coverage"]["apiTotalNum"] == 8, "coverage block preserved"
    assert doc["coverage"]["enriched"] == 8 and doc["coverage"]["enrichedPct"] == 100.0
    assert res["attempted"] == 5 and res["enriched"] == 5


def test_checkpoint_never_writes_a_shorter_list(sidecar, monkeypatch):
    path, write = sidecar
    events = [_ev(i, enriched=i < 10) for i in range(110)]  # 100 missing -> 2 checkpoints
    write(events, coverage={"enriched": 10})
    lengths: list[int] = []
    real_write = sf.write_sportybet_sidecar

    def spy(date_str, evs, coverage=None):
        lengths.append(len(evs))
        return real_write(date_str, evs, coverage)

    monkeypatch.setattr(sf, "write_sportybet_sidecar", spy)
    monkeypatch.setattr(
        sf, "_fetch_fixture_detail",
        lambda *a, **kw: {"odds": {"1x2": {}}, "stats": {"form": {}}, "statscoverage": None},
    )
    sf.enrich_missing_only()
    assert len(lengths) >= 3, lengths  # 2 checkpoints + final
    assert all(n == 110 for n in lengths), lengths


def test_failed_fetch_leaves_event_unenriched_but_present(sidecar, monkeypatch):
    path, write = sidecar
    events = [_ev(0, True), _ev(1, False)]
    write(events, coverage={})
    monkeypatch.setattr(sf, "_fetch_fixture_detail", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    res = sf.enrich_missing_only()
    doc = _read(path)
    assert len(doc["events"]) == 2
    assert doc["coverage"]["enriched"] == 1 and res["enriched"] == 0


def test_nothing_missing_is_a_noop_and_wrong_date_is_skipped(sidecar, monkeypatch):
    path, write = sidecar
    write([_ev(0, True)], coverage={})
    monkeypatch.setattr(sf, "_fetch_fixture_detail", lambda *a, **k: pytest.fail("must not fetch"))
    assert sf.enrich_missing_only()["attempted"] == 0
    assert sf.enrich_missing_only(date="2026-10-02")["attempted"] == 0


def test_on_checkpoint_default_behaviour_unchanged(monkeypatch):
    """Without a callback the checkpoint still goes through write_sportybet_sidecar."""
    for name in ("_load_xg_table", "_load_availability_table", "_load_referee_assignments_table",
                 "_load_injuries_table"):
        monkeypatch.setattr(sf, name, lambda *a, **k: {})
    monkeypatch.setattr(sf, "_load_weather_table", lambda events: {})
    monkeypatch.setattr(sf, "_load_referee_cards_table", lambda: ({}, {}))
    monkeypatch.setattr(sf.dns_bootstrap, "ensure", lambda hosts: None)
    monkeypatch.setattr(sf, "apply_xg_proxy", lambda row: None)
    monkeypatch.setattr(sf, "_utc_today", lambda: TODAY)
    # [2026-10-23] the checkpoint's past-date guard compares against `_wat_today()`
    monkeypatch.setattr(sf, "_wat_today", lambda *a, **k: TODAY)
    monkeypatch.setattr(sf, "_fetch_fixture_detail", lambda *a, **k: {"odds": None, "stats": None, "statscoverage": None})
    writes: list[int] = []
    monkeypatch.setattr(sf, "write_sportybet_sidecar", lambda d, evs, coverage=None: writes.append(len(evs)))
    sf.enrich_sportybet_events([_ev(i, False) for i in range(50)], date=TODAY)
    assert writes == [50]


def test_concurrent_full_scrape_is_never_overwritten(sidecar, monkeypatch, capsys):
    """[2026-10-03 review F8] scraped_at changes mid-run -> no write at all."""
    path, write = sidecar
    events = [_ev(i, enriched=i < 1) for i in range(5)]
    write(events, coverage={"enriched": 1})
    doc = _read(path)
    doc["scraped_at"] = "2026-10-03T01:00:00Z"
    path.write_text(json.dumps(doc), encoding="utf-8")
    fresh = {"date": TODAY, "scraped_at": "2026-10-03T02:00:00Z", "events": [_ev(99, True)]}

    def fake_detail(eid, ko, home, away, **kw):
        path.write_text(json.dumps(fresh), encoding="utf-8")  # another process replaced it
        return {"odds": {"1x2": {}}, "stats": {"form": {}}, "statscoverage": None}

    monkeypatch.setattr(sf, "_fetch_fixture_detail", fake_detail)
    sf.enrich_missing_only()
    assert _read(path) == fresh
    assert "sidecar replaced mid-run" in capsys.readouterr().out
