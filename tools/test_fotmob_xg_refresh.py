"""Tests for run_live_xg_refresh (PR-7, §8.3): the standalone off-peak FotMob
xG refresh reads the SportyBet sidecar already on disk for its team list
instead of re-scraping (fetch_fotmob_xg.py's rolling team-xG prior only
benefits a team's NEXT scrape regardless of which day's fixtures supplied the
name — see the function's own docstring). These tests verify the sidecar-read
+ _maybe_fetch_live_xg handoff in isolation — no real Playwright/subprocess
calls.
"""
import json

try:
    import acquire_daily as ad
except ImportError:  # repo root on sys.path instead of tools/
    from tools import acquire_daily as ad


import pytest

_LISTING_REAL = ad._listing_events


@pytest.fixture(autouse=True)
def _no_live_listing(monkeypatch):
    """No network: the SportyBet listing is empty unless a test says otherwise,
    so these legacy tests keep exercising the sidecar fallback."""
    monkeypatch.setattr(ad, "_listing_events", lambda date_str: [])


def _stub_maybe_fetch_live_xg(monkeypatch, captured):
    def fake(events, quiet=False, date_str=None, tomorrow_events=None, other_teams=None):
        captured["tomorrow_events"] = tomorrow_events
        captured["other_teams"] = other_teams
        captured["events"] = events
        captured["quiet"] = quiet
        captured["date_str"] = date_str
    monkeypatch.setattr(ad, "_maybe_fetch_live_xg", fake)


def test_reads_events_from_the_sidecar_and_forwards_them(tmp_path, monkeypatch):
    sidecar = tmp_path / "sportybet_today.json"
    sidecar.write_text(
        json.dumps({"date": "2026-07-07", "events": [{"home": "Arsenal", "away": "Chelsea"}]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(ad.sf, "SPORTYBET_SIDECAR", sidecar)
    captured: dict = {}
    _stub_maybe_fetch_live_xg(monkeypatch, captured)

    ad.run_live_xg_refresh(quiet=True)

    assert captured["events"] == [{"home": "Arsenal", "away": "Chelsea"}]
    assert captured["quiet"] is True


def test_sidecar_card_date_is_forwarded_to_the_xg_refresh(tmp_path, monkeypatch):
    # [2026-09-10] The off-peak refresh may run at 00:30 WAT for a 09-09 card —
    # the card date must reach _maybe_fetch_live_xg so the FotMob tiered
    # team-id resolver pins THAT date, not the clock's "today".
    sidecar = tmp_path / "sportybet_today.json"
    sidecar.write_text(
        json.dumps({"date": "2026-09-09", "events": [{"home": "A", "away": "B"}]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(ad.sf, "SPORTYBET_SIDECAR", sidecar)
    captured: dict = {}
    _stub_maybe_fetch_live_xg(monkeypatch, captured)

    ad.run_live_xg_refresh(quiet=True)

    assert captured["date_str"] == "2026-09-09"


def test_missing_sidecar_degrades_to_an_empty_events_list(tmp_path, monkeypatch):
    monkeypatch.setattr(ad.sf, "SPORTYBET_SIDECAR", tmp_path / "nope.json")
    captured: dict = {}
    _stub_maybe_fetch_live_xg(monkeypatch, captured)

    ad.run_live_xg_refresh(quiet=True)

    assert captured["events"] == []


def test_corrupt_sidecar_degrades_to_an_empty_events_list(tmp_path, monkeypatch):
    sidecar = tmp_path / "sportybet_today.json"
    sidecar.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(ad.sf, "SPORTYBET_SIDECAR", sidecar)
    captured: dict = {}
    _stub_maybe_fetch_live_xg(monkeypatch, captured)

    ad.run_live_xg_refresh(quiet=True)

    assert captured["events"] == []


def test_non_list_events_field_degrades_to_empty(tmp_path, monkeypatch):
    sidecar = tmp_path / "sportybet_today.json"
    sidecar.write_text(json.dumps({"date": "2026-07-07", "events": "not-a-list"}), encoding="utf-8")
    monkeypatch.setattr(ad.sf, "SPORTYBET_SIDECAR", sidecar)
    captured: dict = {}
    _stub_maybe_fetch_live_xg(monkeypatch, captured)

    ad.run_live_xg_refresh(quiet=True)

    assert captured["events"] == []


# ── [2026-11-23 finding F] today's listing beats yesterday's sidecar ─────────

def test_todays_listing_replaces_yesterdays_sidecar_and_feeds_tomorrow(tmp_path, monkeypatch):
    sidecar = tmp_path / "sportybet_today.json"
    sidecar.write_text(
        json.dumps({"date": "2026-11-22", "events": [{"home": "Old A", "away": "Old B"}]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(ad.sf, "SPORTYBET_SIDECAR", sidecar)
    monkeypatch.setattr(ad.ds, "wat_today", lambda: "2026-11-23")
    listings = {
        "2026-11-23": [{"home": "Today A", "away": "Today B"}],
        "2026-11-24": [{"home": "Tom A", "away": "Tom B"}],
    }
    monkeypatch.setattr(ad, "_listing_events", lambda d: listings.get(d, []))
    captured: dict = {}
    _stub_maybe_fetch_live_xg(monkeypatch, captured)

    ad.run_live_xg_refresh(quiet=True)

    assert captured["events"] == [{"home": "Today A", "away": "Today B"}]
    assert captured["date_str"] == "2026-11-23"
    assert captured["tomorrow_events"] == [{"home": "Tom A", "away": "Tom B"}]
    assert captured["other_teams"] == ["Old A", "Old B"]


def test_empty_listing_falls_back_to_the_sidecar_legacy_call(tmp_path, monkeypatch):
    sidecar = tmp_path / "sportybet_today.json"
    sidecar.write_text(
        json.dumps({"date": "2026-11-22", "events": [{"home": "Old A", "away": "Old B"}]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(ad.sf, "SPORTYBET_SIDECAR", sidecar)
    captured: dict = {}
    _stub_maybe_fetch_live_xg(monkeypatch, captured)

    ad.run_live_xg_refresh(quiet=True)

    assert captured["events"] == [{"home": "Old A", "away": "Old B"}]
    assert captured["date_str"] == "2026-11-22"
    assert captured["tomorrow_events"] is None


# ── [2026-11-23 owner decision] no-network boot = NOT done (worker retries once) ──

def test_unreachable_listing_marks_the_refresh_not_done(tmp_path, monkeypatch):
    monkeypatch.setattr(ad.sf, "SPORTYBET_SIDECAR", tmp_path / "nope.json")
    monkeypatch.setattr(ad.ds, "wat_today", lambda: "2026-11-23")
    monkeypatch.setattr(
        ad.sf, "_sportybet_http_listing_events", lambda d, quiet=True: ([], 0, 0, 0)
    )
    monkeypatch.setattr(ad, "_listing_events", _LISTING_REAL)
    _stub_maybe_fetch_live_xg(monkeypatch, {})
    assert ad.run_live_xg_refresh(quiet=True) is False


def test_reachable_listing_with_events_is_done(tmp_path, monkeypatch):
    monkeypatch.setattr(ad.sf, "SPORTYBET_SIDECAR", tmp_path / "nope.json")
    monkeypatch.setattr(ad.ds, "wat_today", lambda: "2026-11-23")
    monkeypatch.setattr(
        ad.sf,
        "_sportybet_http_listing_events",
        lambda d, quiet=True: ([{"home": "A", "away": "B"}], 1, 1, 1),
    )
    monkeypatch.setattr(ad, "_listing_events", _LISTING_REAL)
    _stub_maybe_fetch_live_xg(monkeypatch, {})
    assert ad.run_live_xg_refresh(quiet=True) is True


def test_xg_fallback_network_failure_detector():
    assert ad.xg_fallback_network_failed(
        "fetch-xg-fallback: ok — fresh=0 added=0", "WARN: query failed: net::ERR_NAME_NOT_RESOLVED"
    )
    assert not ad.xg_fallback_network_failed("fresh=0 added=0", "")  # genuinely nothing found
    assert not ad.xg_fallback_network_failed("fresh=4 added=4", "getaddrinfo failed")