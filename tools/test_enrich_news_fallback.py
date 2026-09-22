"""Tests for enrich_news.py's 2026-09-20 B1 fix — teams_for_date's sidecar
fallback. The 09-20 zero-match day: a back-online re-acquisition rewrote the
lake `fixtures` partition while enrichment was starting, so
ds.read_table("fixtures", date) returned [] and every source logged
teams_matched:0/0 (rows:0) despite a fully-populated sidecar. These tests pin:
lake-first precedence, sidecar fallback on empty/absent lake, date-consistency
gate on the sidecar, and malformed-row tolerance.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

try:
    import enrich_news as en
except ImportError:  # repo root on sys.path instead of tools/
    from tools import enrich_news as en  # type: ignore[no-redef]


def _write_sidecar(tmp_path: Path, date: str, events: list[dict]) -> Path:
    p = tmp_path / ".tmp" / "fixtures"
    p.mkdir(parents=True, exist_ok=True)
    p = p / "sportybet_today.json"
    p.write_text(json.dumps({"date": date, "events": events}), encoding="utf-8")
    return p


def _events() -> list[dict]:
    return [
        {"home": "Arsenal", "away": "Chelsea", "league": "Premier League", "marketCount": 1200},
        {"home": "Valencia", "away": "Real Sociedad", "league": "La Liga", "marketCount": 900},
    ]


class TestTeamsForDateSidecarFallback:
    def test_lake_rows_take_precedence(self, tmp_path, monkeypatch):
        monkeypatch.setattr(en, "ds", type("DS", (), {"read_table": staticmethod(lambda t, d: [{"home": "A", "away": "B", "league": "L", "market_count": 5}])})())
        monkeypatch.setattr(en, "_teams_from_sidecar", lambda d: pytest.fail("sidecar must not be consulted when the lake has rows"))
        teams = en.teams_for_date("2026-09-20")
        assert {t[0] for t in teams} == {"A", "B"}

    def test_empty_lake_falls_back_to_sidecar(self, tmp_path, monkeypatch):
        monkeypatch.setattr(en, "ds", type("DS", (), {"read_table": staticmethod(lambda t, d: [])})())
        monkeypatch.chdir(tmp_path)
        _write_sidecar(tmp_path, "2026-09-20", _events())
        teams = en.teams_for_date("2026-09-20")
        names = [t[0] for t in teams]
        assert set(names) == {"Arsenal", "Chelsea", "Valencia", "Real Sociedad"}
        assert all(t[1] is not None for t in teams)

    def test_sidecar_date_mismatch_is_ignored(self, tmp_path, monkeypatch):
        monkeypatch.setattr(en, "ds", type("DS", (), {"read_table": staticmethod(lambda t, d: [])})())
        monkeypatch.chdir(tmp_path)
        _write_sidecar(tmp_path, "2026-09-19", _events())  # yesterday's sidecar
        assert en.teams_for_date("2026-09-20") == []

    def test_missing_or_corrupt_sidecar_returns_empty_never_raises(self, tmp_path, monkeypatch):
        monkeypatch.setattr(en, "ds", type("DS", (), {"read_table": staticmethod(lambda t, d: [])})())
        monkeypatch.chdir(tmp_path)
        assert en.teams_for_date("2026-09-20") == []
        p = tmp_path / ".tmp" / "fixtures"
        p.mkdir(parents=True, exist_ok=True)
        (p / "sportybet_today.json").write_text("{not json", encoding="utf-8")
        assert en.teams_for_date("2026-09-20") == []

    def test_malformed_rows_are_skipped(self, tmp_path, monkeypatch):
        monkeypatch.setattr(en, "ds", type("DS", (), {"read_table": staticmethod(lambda t, d: [])})())
        monkeypatch.chdir(tmp_path)
        _write_sidecar(tmp_path, "2026-09-20", [
            {"home": "Good Home", "away": "Good Away", "league": "L", "marketCount": 10},
            {"home": "", "away": "NoHome", "league": "L", "marketCount": 10},
            {"home": 123, "away": "NumericHome", "league": "L", "marketCount": -5},
            {},
        ])
        teams = en.teams_for_date("2026-09-20")
        names = {t[0] for t in teams}
        # "" home is skipped, its valid away kept; non-string home skipped,
        # its away kept; empty dict contributes nothing.
        assert names == {"Good Home", "Good Away", "NoHome", "NumericHome"}
