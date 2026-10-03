"""[2026-10-02 - ORACLE overhaul D2 + D4] Season goals.

D2: `stats.goals` was present on only 51/224 golden fixtures while the league
table already carried goals-for/against for 126 of them - the expected-goals
inputs were missing on a third of the slate for arithmetic-only reasons.
D4: three Danish fixtures shipped `goals = {0, 0, 0, 0}` with 9 matches played,
a placeholder the engine's `?? leagueGpg/2` fallback cannot see (0 is not null),
so a fake 0.0 scoring rate reached λ.

Both are pure functions of the endpoints, so both are tested against synthetic
payloads shaped like the live gismo docs plus a replay over the frozen golden.
"""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from scrape_fixtures import _derive_goals_from_standings, _parse_goals, merge_goals

ROOT = Path(__file__).resolve().parents[1]
SIDECAR = ROOT / "docs" / "evidence" / "golden" / "2026-10-02" / "sportybet_sidecar_2026-10-02.trimmed.json.gz"


# ── D2 tier 1: the _id / uid lookup trap ─────────────────────────────────────


def _goals_doc(rows: list[tuple[int, int, int, int, int]]) -> dict:
    """rows: (id, uid, scoredsum, concededsum, matches)"""
    return {
        "teams": {
            str(i): {"team": {"_id": i, "uid": u}, "scoredsum": s, "concededsum": c, "matches": m}
            for i, (i, u, s, c, m) in enumerate(rows)
        }
    }


def test_matches_by_id_when_the_row_carries_the_id() -> None:
    doc = _goals_doc([(11, 901, 14, 7, 7), (12, 902, 4, 9, 7)])
    got = _parse_goals(doc, 11, 12)
    assert got == {
        "home": {"avg_scored": 2.0, "avg_conceded": 1.0, "n": 7, "src": "season_goals"},
        "away": {"avg_scored": 0.571, "avg_conceded": 1.286, "n": 7, "src": "season_goals"},
    }


def test_matches_by_uid_when_only_the_uid_lines_up() -> None:
    """The documented stats_season_goals trap: the row carries _id 9509 but the
    fixture's home id is 4714 - only uid matches."""
    doc = _goals_doc([(9509, 4714, 10, 5, 5), (311459, 4723, 6, 8, 5)])
    got = _parse_goals(doc, 4714, 4723, home_uid=9509, away_uid=311459)
    assert got is not None
    assert got["home"] == {"avg_scored": 2.0, "avg_conceded": 1.0, "n": 5, "src": "season_goals"}
    assert got["away"] == {"avg_scored": 1.2, "avg_conceded": 1.6, "n": 5, "src": "season_goals"}


def test_no_ids_means_no_goals_never_a_false_zero() -> None:
    doc = _goals_doc([(9509, 4714, 10, 5, 5)])
    assert _parse_goals(doc, None, None) is None


def test_zero_matches_is_absent_not_a_division_by_zero() -> None:
    doc = _goals_doc([(11, 11, 0, 0, 0)])
    assert _parse_goals(doc, 11, None) is None


# ── D4: zero-as-missing ──────────────────────────────────────────────────────


def test_zero_placeholder_goals_are_dropped_with_a_warning(capsys) -> None:
    doc = _goals_doc([(11, 11, 0, 0, 9), (12, 12, 8, 4, 9)])
    got = _parse_goals(doc, 11, 12)
    assert got is not None
    assert "home" not in got, "a 0/0-over-9-matches row is a placeholder, not a scoring rate"
    assert got["away"]["avg_scored"] == 0.889
    assert "zero-placeholder" in capsys.readouterr().out


def test_a_genuine_zero_scoring_rate_still_survives() -> None:
    """0 scored in 2 matches is real data; only a ≥3-match 0/0 pair is a
    placeholder. Guard against over-correcting D4."""
    doc = _goals_doc([(11, 11, 0, 0, 2)])
    got = _parse_goals(doc, 11, None)
    assert got is not None
    assert got["home"] == {"avg_scored": 0.0, "avg_conceded": 0.0, "n": 2, "src": "season_goals"}


# ── D2 tier 2: standings-derived ─────────────────────────────────────────────


def test_standings_derivation_matches_the_golden_example() -> None:
    standings = {"home": {"played": 8, "gf": 14, "ga": 14}, "away": {"played": 5, "gf": 3, "ga": 12}}
    got = _derive_goals_from_standings(standings)
    assert got == {
        "home": {"avg_scored": 1.75, "avg_conceded": 1.75, "n": 8, "src": "standings"},
        "away": {"avg_scored": 0.6, "avg_conceded": 2.4, "n": 5, "src": "standings"},
    }


def test_standings_derivation_needs_played_gf_and_ga() -> None:
    assert _derive_goals_from_standings({"home": {"played": 0, "gf": 0, "ga": 0}}) is None
    assert _derive_goals_from_standings({"home": {"played": 5, "gf": 4}}) is None
    assert _derive_goals_from_standings(None) is None


def test_standings_zero_placeholder_is_also_dropped() -> None:
    assert _derive_goals_from_standings({"home": {"played": 9, "gf": 0, "ga": 0}}) is None


def test_merge_prefers_the_real_row_and_fills_the_gap_from_standings() -> None:
    real = {"away": {"avg_scored": 1.1, "avg_conceded": 0.9, "n": 12, "src": "season_goals"}}
    standings = {"home": {"played": 8, "gf": 14, "ga": 14}, "away": {"played": 3, "gf": 3, "ga": 6}}
    merged = merge_goals(real, standings)
    assert merged["away"]["src"] == "season_goals"
    assert merged["away"]["n"] == 12, "a derived row must never overwrite the real one"
    assert merged["home"] == {
        "avg_scored": 1.75,
        "avg_conceded": 1.75,
        "n": 8,
        "src": "standings",
    }


def test_merge_returns_none_when_there_is_nothing() -> None:
    assert merge_goals(None, None) is None


# ── coverage on the frozen golden ────────────────────────────────────────────


@pytest.fixture(scope="module")
def events() -> list[dict]:
    with gzip.open(SIDECAR, "rt", encoding="utf-8") as fh:
        return json.load(fh)["events"]


def test_golden_coverage_rises_from_51(events: list[dict]) -> None:
    """Before D2: 51/224 fixtures carried a `stats.goals` block (50 of them with
    BOTH sides complete). The standings tier is arithmetic on data already
    fetched, so it can only add."""
    with_block = complete_before = complete_after = any_after = 0
    for e in events:
        st = e.get("stats") or {}
        goals, standings = st.get("goals"), st.get("standings")
        if goals:
            with_block += 1
        if goals and goals.get("home") and goals.get("away"):
            complete_before += 1
        merged = merge_goals(goals, standings)
        if merged and merged.get("home") and merged.get("away"):
            complete_after += 1
        if merged and (merged.get("home") or merged.get("away")):
            any_after += 1
    assert with_block == 51, f"golden baseline shifted: {with_block} goals blocks (expected 51)"
    assert complete_before == 50, f"golden baseline shifted: {complete_before} complete (expected 50)"
    assert complete_after > complete_before, "the standings tier added nothing"
    assert any_after >= 144, (
        f"season goals present on {any_after}/224 after D2; the plan targets >= 144. "
        f"Gap is a DATA limit on the frozen capture (182 fixtures are flagged "
        f"statscoverage.leaguetable=true but only 126 carry a parsed standings "
        f"block) - re-measure on a fresh scrape before chasing it."
    )
