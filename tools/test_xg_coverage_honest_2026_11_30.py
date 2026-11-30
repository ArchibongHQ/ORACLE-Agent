"""[2026-11-30] The 05:06 live-xG refresh printed "xG coverage: 0/122 ...
suspect the sidecar enrichment step" while the shipping sidecar carried xG on
115/122 fixtures. Cause: since the 2026-11-23 finding-F change the refresh
takes today's team list from the browserless SportyBet LISTING, whose events
never carry xg blocks, and then measured coverage on those listing events.

These tests pin the honest replacement: listing cards are labelled as a
pre-scrape table-readiness check, today's scraped sidecar is measured when it
is on disk, and uncovered fixtures are split into "no xG source" vs
"enrichment gap".
"""
import json

try:
    import acquire_daily as ad
    import xg_funnel as xf
except ImportError:  # repo root on sys.path instead of tools/
    from tools import acquire_daily as ad
    from tools import xg_funnel as xf

import pytest

TABLE = {
    "arsenal": {"xgf": 1.9, "xga": 0.9, "src": "understat"},
    "chelsea": {"xgf": 1.6, "xga": 1.1, "src": "understat"},
}


def _xg(h, a):
    return {"home": {"xgf": h, "src": "understat"}, "away": {"xgf": a, "src": "understat"}}


@pytest.fixture(autouse=True)
def _no_side_effects(monkeypatch):
    monkeypatch.setattr(ad, "_maybe_fetch_live_xg", lambda *a, **k: None)
    monkeypatch.setattr(ad.ds, "wat_today", lambda: "2026-11-30")


def _sidecar(tmp_path, date, events):
    path = tmp_path / "sportybet_today.json"
    path.write_text(json.dumps({"date": date, "events": events}), encoding="utf-8")
    return path


def test_listing_card_is_not_reported_as_an_enrichment_failure(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ad.sf, "SPORTYBET_SIDECAR", _sidecar(tmp_path, "2026-11-29", []))
    listing = [{"home": "Arsenal", "away": "Chelsea"}]
    monkeypatch.setattr(ad, "_listing_events", lambda d: listing if d == "2026-11-30" else [])

    ad.run_live_xg_refresh(quiet=False)
    out = capsys.readouterr().out

    assert "pre-scrape listing" in out
    assert "suspect the sidecar enrichment" not in out
    assert "no shipping pick has a model xG prior" not in out


def test_todays_scraped_sidecar_is_measured_instead_of_the_listing(tmp_path, monkeypatch, capsys):
    events = [{"home": "Arsenal", "away": "Chelsea", "xg": _xg(1.9, 1.6)}]
    monkeypatch.setattr(ad.sf, "SPORTYBET_SIDECAR", _sidecar(tmp_path, "2026-11-30", events))
    listing = [{"home": "Arsenal", "away": "Chelsea"}]
    monkeypatch.setattr(ad, "_listing_events", lambda d: listing if d == "2026-11-30" else [])

    ad.run_live_xg_refresh(quiet=False)
    out = capsys.readouterr().out

    assert "xG coverage: 1/1 fixtures" in out
    assert "pre-scrape listing" not in out


def test_uncovered_fixtures_split_into_source_gap_and_enrichment_gap():
    events = [
        {"home": "Arsenal", "away": "Chelsea", "xg": _xg(1.9, 1.6)},  # covered
        {"home": "Arsenal", "away": "Chelsea", "xg": {"home": {}, "away": {}}},  # join gap
        {"home": "Tiny FC", "away": "Arsenal", "xg": {"home": {}, "away": {}}},  # source gap
    ]
    cov = xf.compute_slate_coverage(events, TABLE)
    assert (cov["covered"], cov["joinGap"], cov["sourceGap"], cov["withBlock"]) == (1, 1, 1, 3)
    note = xf.format_coverage_note(cov)
    assert "no-xG-source 1, enrichment-gap 1" in note


def test_sidecar_without_any_xg_block_is_named_an_enrichment_failure():
    cov = xf.compute_slate_coverage([{"home": "Arsenal", "away": "Chelsea"}], TABLE)
    warnings = xf.coverage_warnings(cov, table_size=len(TABLE))
    assert any("enrichment FAILED" in w for w in warnings)


def test_pre_enrichment_flag_suppresses_the_false_alarm():
    cov = xf.compute_slate_coverage([{"home": "Arsenal", "away": "Chelsea"}], TABLE)
    warnings = xf.coverage_warnings(cov, table_size=len(TABLE), pre_enrichment=True)
    assert len(warnings) == 1 and "table readiness only: 2/2" in warnings[0]
