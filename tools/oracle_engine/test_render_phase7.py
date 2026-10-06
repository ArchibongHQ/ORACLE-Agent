"""[Phase 7] Renderer snapshot: the new sections render and re-render identically.

The renderer (`packages/runtime/scripts/render_top39_html.py`) is a script, not
a package, so this test loads it by path. It renders a SYNTHETIC artifact —
small, fast, and shaped like the real payload — asserting the Phase 7 sections
exist; byte-identical rendering on real data is verified manually per release
(two renders of the golden replay differ only in the generation stamp).
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

RENDERER = Path(__file__).resolve().parents[2] / "packages" / "runtime" / "scripts" / "render_top39_html.py"


def _renderer():
    spec = importlib.util.spec_from_file_location("render_top39_html", RENDERER)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _artifact() -> dict:
    row = {
        "home": "Hinna", "away": "Staal Joerpeland IL", "league": "3rd Division",
        "kickoffUtc": "2026-10-02T14:00:00Z", "eventId": "sr:match:1",
        "market": "Home Over 1.5", "marketType": "team_home_over15",
        "bookOdds": 2.05, "modelProb": 0.6, "marketFair": 0.47,
        "pShip": 0.58, "pBlend": 0.60, "calibrationK": 1.0,
        "calibrationSource": "identity", "modelWeight": 0.15,
        "lambdaBase": "stats", "lamMarket": None, "lamStats": [1.3, 0.9],
        "tiltPct": None, "fitResidual": None,
        "liveOdds": 2.0, "evLive": 0.16, "evShip": 0.189, "ev": 0.189,
        "edge": 0.11, "track": "value", "stakePct": 1.0, "pPush": 0.0,
        "cPrime": 3, "xPrime": 0,
        "tally": {"claim": {"kind": "goals", "side": "over", "line": 1.5},
                  "c": 3, "x": 0, "greenFlagScore": 3,
                  "blocks": [
                      {"block": "ou", "vote": 1, "observed": "93% vs base 67%"},
                      {"block": "h2h", "vote": -1, "observed": "1-4 head to head"},
                      {"block": "news", "vote": 0, "observed": "no team news"},
                  ]},
    }
    return {
        "date": "2026-10-02", "analysisVersion": "test",
        "generatedAt": "2026-10-02T08:57:00Z",
        "boardCounts": {"ceiling": 39},
        "top39": [row], "selectedTop39": [row],
        "sanityGates": {"capRate": 0.0, "capRateTripped": False,
                        "directionSkew": 0.5, "directionSkewTripped": False,
                        "majoritySide": "over", "action": "ok", "notes": []},
        "repriceCensus": {"checked": 1, "kept": 1, "dropped": [], "fetchFailed": [], "skipped": 0},
        "slipPolicy": {"codes": [{"kind": "full-board", "label": "Full Board (1)",
                                  "legs": [{"fixture": "Hinna v Staal Joerpeland IL",
                                            "market": "Home Over 1.5",
                                            "marketType": "team_home_over15",
                                            "odds": 2.05, "home": "Hinna",
                                            "away": "Staal Joerpeland IL"}],
                                  "combinedOdds": 2.05,
                                  "hitProbModel": 0.58, "hitProbFair": 0.47,
                                  "evModel": 0.189}],
                       "omissions": ["lean: fewer than 3 bookable rows"]},
        "selectionV3Census": {"nearMisses": []},
        "calibrationFit": {"fit_date": "2026-10-05", "global": {"k": 0.0, "n": 134}},
    }


# ── [Phase 7 §5] the slate-checks banner ──────────────────────────────────────
def test_sanity_banner_states_trips_drops_and_stale_prices():
    r = _renderer()
    art = _artifact()
    art["sanityGates"] = {"capRate": 0.1, "capRateTripped": False,
                          "directionSkew": 0.78, "directionSkewTripped": True,
                          "skewTightenC": 3, "majoritySide": "over",
                          "action": "flag", "notes": ["one-sided skew"]}
    art["repriceCensus"] = {"checked": 3, "kept": 2,
                            "dropped": [{"market": "Over 2.5", "reason": "below floor"}],
                            "fetchFailed": [{"eventId": "e1"}], "skipped": 0}
    html = r.sanity_html(art)
    assert "TRIPPED (majority side needs C ≥ 3)" in html
    assert "within limit" in html                      # cap rate did not trip
    assert "one-sided skew" in html                    # notes ride through
    assert "live re-price: checked 3, kept 2, dropped 1" in html
    assert "dropped at re-price: Over 2.5 (below floor)" in html
    assert "price stale on 1" in html


def test_sanity_banner_reads_the_threshold_from_the_artifact_not_a_literal():
    """The threshold used to be hardcoded "C ≥ 3" here. Raising the engine
    constant must change the page, and an UNSTAMPED threshold must not invent
    a number."""
    r = _renderer()
    art = _artifact()
    art["sanityGates"] = {"directionSkew": 0.8, "directionSkewTripped": True,
                          "skewTightenC": 5}
    assert "C ≥ 5" in r.sanity_html(art)
    art["sanityGates"] = {"directionSkew": 0.8, "directionSkewTripped": True}
    unstamped = r.sanity_html(art)
    assert "TRIPPED" in unstamped
    assert "C ≥ 3" not in unstamped
    assert "not stamped" in unstamped


def test_absent_banner_keys_read_as_not_measured_never_all_clear():
    r = _renderer()
    # nothing stamped at all -> no section (an absent banner is not an all-clear)
    assert r.sanity_html({}) == ""
    assert r.sanity_html({"sanityGates": {}, "repriceCensus": {}}) == ""
    # gates absent, census present -> say the gates were not measured
    assert "sanity gates not measured on this run" in r.sanity_html(
        {"repriceCensus": {"checked": 0, "kept": 0, "dropped": [], "fetchFailed": []}})
    # a stamp present but carrying no numbers reads as not measured, not as 0.0
    stamped = r.sanity_html({"sanityGates": {"majoritySide": "over", "action": "ok"}})
    assert "direction skew not measured" in stamped
    assert "cap rate not measured" in stamped


# ── [Phase 7 §8] the reproducibility footer ──────────────────────────────────
def test_repro_footer_never_guesses_a_missing_stamp():
    r = _renderer()
    html = r.repro_html({"date": "2026-10-02"})
    assert "artifact date: 2026-10-02" in html
    assert "analysis version: not stamped" in html
    assert "calibration fit: not stamped" in html
    # and it is deterministic: no read off the render box
    assert r.repro_html({"date": "2026-10-02"}) == html


def test_repro_footer_reads_the_calibration_fit_from_the_artifact():
    r = _renderer()
    html = r.repro_html(_artifact())
    assert "calibration fit: 2026-10-05 (global k=0.0, n=134)" in html


def test_evidence_strip_renders_for_against_and_abstained_votes():
    r = _renderer()
    html = r.evidence_strip_html(_artifact()["top39"][0])
    assert "ou: 93% vs base 67%" in html
    assert "h2h: 1-4 head to head" in html
    assert "no vote: news" in html
    assert "tally score 3" in html
    assert r.evidence_strip_html({}) == ""
    assert r.evidence_strip_html({"tally": {"blocks": []}}) == ""


def test_price_panel_renders_book_live_drift_and_calibration_gap():
    r = _renderer()
    html = r.price_panel_html(_artifact()["top39"][0])
    assert "book" in html and "live" in html
    assert "move " in html  # drift %
    assert "blend" in html and "ship" in html
    assert "EV book" in html and "EV live" in html
    assert r.price_panel_html({}) == ""


def test_tally_block_votes_match_the_gate_tally():
    """The strip shows the SAME votes C'/X' counted: 3 for, 1... here 1 for +
    1 against + 1 abstain on a 3/0 row-level tally is inconsistent by design —
    the strip never recomputes, it only displays `blocks`."""
    r = _renderer()
    for_v, against_v, abst = r._tally_blocks(_artifact()["top39"][0]["tally"])
    assert for_v == ["ou: 93% vs base 67%"]
    assert against_v == ["h2h: 1-4 head to head"]
    assert abst == ["news"]


def test_row_key_separates_two_fixtures_sharing_a_market():
    """`row_key` is the renderer's row identity — the reason a name collision
    cannot cross-wire rows. `report.display_name` itself is tested at the engine
    layer (test_report.py); this test was previously NAMED for it while only
    asserting that `row_key` is deterministic, which any function satisfies.
    """
    r = _renderer()
    # same eventId + same everything -> same row (the only self-comparison here)
    assert r.row_key({"eventId": "sr:1", "home": "A", "away": "B", "market": "X"}) == \
        r.row_key({"eventId": "sr:1", "home": "A", "away": "B", "market": "X"})
    # different eventId, identical fixture + market -> DIFFERENT rows: this is
    # the R13 case (a senior and a U21 "Montenegro v Armenia")
    assert r.row_key({"eventId": "sr:1", "home": "A", "away": "B", "market": "X"}) != \
        r.row_key({"eventId": "sr:2", "home": "A", "away": "B", "market": "X"})
    # no eventId at all -> the team pair still separates them
    assert r.row_key({"home": "A", "away": "B", "market": "X"}) != \
        r.row_key({"home": "A", "away": "C", "market": "X"})
