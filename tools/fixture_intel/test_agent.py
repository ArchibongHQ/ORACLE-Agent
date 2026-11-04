"""[intel §7 Phase 1] The agent must be runnable, bounded, and honest about what it lost.

Phase 1's acceptance is exactly this file: a full slate produces ``intel`` blocks with a
status in ``{complete, partial, unavailable}``, a ``blocked[]`` census, one coverage line,
and no exception anywhere — including with no API key and no network.
"""
from __future__ import annotations

import json
import os
import time

from tools.fixture_intel import agent as A

RICH = {
    "eventId": "e1", "home": "A", "away": "B", "league": "L",
    "kickoff_utc": "2026-10-25T14:00:00Z",
    "stats": {
        "goals": {"home": {"avg_scored": 2.1, "avg_conceded": 0.8},
                  "away": {"avg_scored": 1.3, "avg_conceded": 1.4}},
        "recentGoals": {"home": {"scored_avg": 2.4, "conceded_avg": 0.6},
                        "away": {"scored_avg": 1.0, "conceded_avg": 1.6}},
        "scoringConceding": {
            "home": {"scored_avg": 2.5, "conceded_avg": 0.5, "btts_rate": 0.25,
                     "clean_sheet_rate": 0.5, "failed_to_score_rate": 0.0},
            "away": {"scored_avg": 1.5, "conceded_avg": 1.5, "btts_rate": 0.75,
                     "clean_sheet_rate": 0.25, "failed_to_score_rate": 0.25}},
        "overunder": {"home": {"over15_pct": 0.75, "over25_pct": 0.5, "over35_pct": 0.25},
                      "away": {"over15_pct": 0.5, "over25_pct": 0.5, "over35_pct": 0.25}},
        "recentCorners": {"home": 5.2, "away": 4.4},
        "recentCornersAgainst": {"home": 4.0, "away": 5.0},
        "specialsRecent": {"home": {"for": {"corners": 5.8}, "against": {"corners": 4.1}},
                           "away": {"for": {"corners": 4.6}, "against": {"corners": 5.3}}},
        "seasonHalves": {"home": {"goals_p1": 8, "goals_p2": 9, "matches": 8},
                         "away": {"goals_p1": 5, "goals_p2": 6, "matches": 8}},
        "recentMatchDetails": {"home": [{"venue": "home", "gf": 2, "ga": 1},
                                        {"venue": "away", "gf": 1, "ga": 1}],
                               "away": [{"venue": "away", "gf": 0, "ga": 2},
                                        {"venue": "home", "gf": 1, "ga": 3}]},
        "form": {"home": {"w": 4, "d": 1, "l": 0}, "away": {"w": 1, "d": 1, "l": 3}},
        "standings": {"home": {"pos": 2}, "away": {"pos": 11}},
    },
    "xg": {"home": {"xgf": 2.0, "xga": 1.0, "src": "fotmob"},
           "away": {"xgf": 1.2, "xga": 1.9, "src": "fotmob"}},
    "odds": {"allMarkets": [{"id": "ou_o25"}, {"id": "btts_yes"}, {"id": "cor_a_o45"}]},
}

PANEL = {"sources": [
    {"name": f"site{i}", "url": f"https://site{i}.example/p", "lang": "en" if i else "ru",
     "market": "ou_o25", "side": "for", "quote": f"Over 2.5 looks likely {i}",
     "facts": ["3.1 goals/game"]} for i in range(12)]}


def _sidecar(tmp_path, events):
    p = tmp_path / "sidecar.json"
    p.write_text(json.dumps({"events": events}), encoding="utf-8")
    return p


def test_a_keyless_run_is_partial_not_fatal(tmp_path):
    p = _sidecar(tmp_path, [RICH, {"eventId": "e2", "stats": {}}])
    out = A.run_date("2026-10-25", sidecar=p, dry_run=True,
                     now="2026-10-25T07:00:00Z", audit_dir=tmp_path)
    assert out["exitCode"] == 0
    assert out["blocks"] == 2
    assert out["status"] == {"partial": 1, "unavailable": 1}
    assert any(b["reason"] == "no_api_key" for b in out["blocked"])
    assert "intel" in out["coverageLine"]


def test_a_full_panel_reaches_complete(tmp_path):
    p = _sidecar(tmp_path, [RICH])
    out = A.run_date("2026-10-25", sidecar=p, dry_run=True, now="2026-10-25T07:00:00Z",
                     call_fn=lambda _p: json.dumps(PANEL), audit_dir=tmp_path)
    assert out["status"] == {"complete": 1}, out["blocked"]
    assert out["calls"] == 1


def test_no_llm_never_calls_the_panel(tmp_path):
    p = _sidecar(tmp_path, [RICH])
    out = A.run_date("2026-10-25", sidecar=p, dry_run=True, no_llm=True,
                     now="2026-10-25T07:00:00Z", audit_dir=tmp_path)
    assert out["calls"] == 0
    assert any(b["reason"] == "no_llm" for b in out["blocked"])


def test_dry_run_never_touches_the_sidecar(tmp_path):
    p = _sidecar(tmp_path, [RICH])
    before = p.read_bytes()
    A.run_date("2026-10-25", sidecar=p, dry_run=True, no_llm=True,
               now="2026-10-25T07:00:00Z", audit_dir=tmp_path)
    assert p.read_bytes() == before
    assert "intel" not in json.loads(before)["events"][0]


def test_a_real_run_merges_and_writes_one_audit_line(tmp_path):
    p = _sidecar(tmp_path, [RICH])
    out = A.run_date("2026-10-25", sidecar=p, no_llm=True,
                     now="2026-10-25T07:00:00Z", audit_dir=tmp_path)
    assert out["merged"] is True
    doc = json.loads(p.read_text(encoding="utf-8"))
    assert doc["events"][0]["intel"]["status"] in ("partial", "complete")
    log = (tmp_path / "audit_2026-10-25.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(log) == 1 and json.loads(log[0])["blocks"] == 1


def test_the_panel_budget_is_recorded_when_it_bites(tmp_path, monkeypatch):
    p = _sidecar(tmp_path, [RICH, dict(RICH, eventId="e2")])
    real = A._cfg()
    monkeypatch.setattr(A, "_cfg", lambda: {**real, "max_panel_calls_per_day": 1})
    out = A.run_date("2026-10-25", sidecar=p, dry_run=True, now="2026-10-25T07:00:00Z",
                     call_fn=lambda _p: json.dumps(PANEL), audit_dir=tmp_path)
    assert out["calls"] == 1
    assert any(b["reason"] == "budget_exhausted" for b in out["blocked"])


def test_a_second_concurrent_run_is_refused_by_the_lock(tmp_path):
    p = _sidecar(tmp_path, [RICH])
    lock = p.with_name(p.name + ".intel.lock")
    lock.write_text("999", encoding="utf-8")
    try:
        out = A.run_date("2026-10-25", sidecar=p, dry_run=True, no_llm=True,
                         now="2026-10-25T07:00:00Z", audit_dir=tmp_path)
        assert out["lock"] == "held" and out["blocks"] == 0
    finally:
        lock.unlink(missing_ok=True)


def test_a_stale_lock_is_taken_over(tmp_path):
    p = _sidecar(tmp_path, [RICH])
    lock = p.with_name(p.name + ".intel.lock")
    lock.write_text("999", encoding="utf-8")
    old = time.time() - (A.LOCK_STALE_SECONDS + 60)
    os.utime(lock, (old, old))
    out = A.run_date("2026-10-25", sidecar=p, dry_run=True, no_llm=True,
                     now="2026-10-25T07:00:00Z", audit_dir=tmp_path)
    assert out["lock"] is None and out["blocks"] == 1


def test_a_missing_sidecar_is_exit_2(tmp_path):
    out = A.run_date("2026-10-25", sidecar=tmp_path / "nope.json", dry_run=True)
    assert out["exitCode"] == 2 and "not found" in out["coverageLine"]

