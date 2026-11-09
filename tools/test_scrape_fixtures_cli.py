"""CLI/override + sweep-window tests for scrape_fixtures (2026-11-09)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import scrape_fixtures as sf

ROOT = Path(__file__).resolve().parent.parent


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True,
                          text=True, timeout=120)


def test_help_works_as_module():
    r = _run("-m", "tools.scrape_fixtures", "--help")
    assert r.returncode == 0, r.stderr
    assert "--out" in r.stdout


def test_help_works_as_script():
    r = _run("tools/scrape_fixtures.py", "--help")
    assert r.returncode == 0, r.stderr
    assert "--out" in r.stdout


def test_sidecar_override_moves_sidecar_and_today_txt(tmp_path, monkeypatch):
    monkeypatch.setattr(sf, "SPORTYBET_SIDECAR", sf.SPORTYBET_SIDECAR)
    monkeypatch.setattr(sf, "FIXTURE_CACHE", sf.FIXTURE_CACHE)
    monkeypatch.setenv(sf.SIDECAR_ENV, "restore-sentinel")
    out = tmp_path / "sub" / "side.json"
    sf.apply_sidecar_override(str(out))
    sf.write_sportybet_sidecar("2026-11-09", [{"eventId": "e1"}])
    assert out.exists() and not out.with_suffix(".json.tmp").exists()
    sf.write_cache(["A vs B, X, 2026-11-09T10:00:00Z"])
    assert (tmp_path / "sub" / "today.txt").exists()


def test_upcoming_sweep_is_24h_window():
    assert "timeline=24" in sf.SportyBetScraper.API_BASE_UPCOMING


def test_today_sweep_gap_warns_after_utc_rollover():
    ps = [{"sweep": "today-1.4", "pages": 1, "events": 0, "totalNum": 0},
          {"sweep": "upcoming-1d", "pages": 1, "events": 6, "totalNum": 6}]
    msg = sf.sportybet_today_sweep_gap(ps, "2026-11-09", 12)
    assert msg and "today-1.4" in msg and "upcoming-1d=6/6" in msg
    ps[0]["totalNum"] = 75
    assert sf.sportybet_today_sweep_gap(ps, "2026-11-09", 12) is None


def test_today_sweep_gap_lists_each_sweep_once():
    """per_sweep holds one cumulative entry per page: the WARN line names each sweep once, with its final count."""
    ps = [{"sweep": "today-1.4", "pages": 1, "events": 0, "totalNum": 0},
          {"sweep": "upcoming-1d", "pages": 1, "events": 50, "totalNum": 120},
          {"sweep": "upcoming-1d", "pages": 2, "events": 100, "totalNum": 120},
          {"sweep": "upcoming-1d", "pages": 3, "events": 120, "totalNum": 120}]
    msg = sf.sportybet_today_sweep_gap(ps, "2026-11-09", 120)
    assert msg.count("upcoming-1d=") == 1 and "upcoming-1d=120/120" in msg
