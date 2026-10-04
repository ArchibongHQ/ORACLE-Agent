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

from scrape_fixtures import (
    _derive_goals_from_standings,
    _parse_goals,
    _season_goals_league_gpm,
    merge_goals,
    repair_event_goals,
    repair_goals_block,
)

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


def test_merge_prefers_the_table_row_and_keeps_season_goals_only_where_the_table_is_silent() -> None:
    # [2026-10-03 A1] Precedence INVERTED. This test used to assert the
    # season_goals row beat the table. stats_season_goals sums a goals-by-MINUTE
    # breakdown (only goals Sportradar timed), so on low-coverage leagues it
    # undercounts massively (Cymru 143528: Connah's Quay 4 scored vs table gf 27).
    # The league table is the authoritative results tally and now wins per side.
    real = {
        "home": {"avg_scored": 0.364, "avg_conceded": 0.273, "n": 11, "src": "season_goals"},
        "away": {"avg_scored": 1.1, "avg_conceded": 0.9, "n": 12, "src": "season_goals"},
    }
    standings = {"home": {"played": 11, "gf": 27, "ga": 8}}
    merged = merge_goals(real, standings)
    assert merged["home"] == {"avg_scored": 2.455, "avg_conceded": 0.727, "n": 11, "src": "standings"}
    assert merged["away"]["src"] == "season_goals", "no table row for this side -> season_goals kept"
    assert merged["away"]["n"] == 12


def test_connahs_quay_shape_gets_table_values() -> None:
    doc = _goals_doc([(1, 1, 4, 3, 11), (2, 2, 0, 5, 11)])
    standings = {"home": {"played": 11, "gf": 27, "ga": 8}, "away": {"played": 11, "gf": 7, "ga": 14}}
    got = merge_goals(_parse_goals(doc, 1, 2), standings)
    assert got["home"]["avg_scored"] == round(27 / 11, 3)
    assert got["home"]["avg_conceded"] == round(8 / 11, 3)
    assert got["away"]["avg_scored"] == 0.636


def test_implausible_league_gpm_drops_season_goals_when_there_is_no_table() -> None:
    # Cymru Premier 143528 live: totals {"scoredsum": 124, "matches": 88} = 1.41/match.
    doc = _goals_doc([(1, 1, 4, 3, 11)])
    doc["totals"] = {"scoredsum": 124, "matches": 88}
    gpm = _season_goals_league_gpm(doc)
    assert gpm == pytest.approx(1.409, abs=1e-3)
    assert merge_goals(_parse_goals(doc, 1, None), None, league_gpm=gpm) is None


def test_plausible_league_gpm_keeps_season_goals_without_a_table() -> None:
    doc = _goals_doc([(1, 1, 14, 7, 7)])
    doc["totals"] = {"scoredsum": 240, "matches": 88}  # 2.73
    merged = merge_goals(_parse_goals(doc, 1, None), None, league_gpm=_season_goals_league_gpm(doc))
    assert merged["home"]["src"] == "season_goals"


def test_league_gpm_absent_when_totals_missing() -> None:
    assert _season_goals_league_gpm({"teams": {}}) is None
    assert _season_goals_league_gpm(None) is None


def _row(src: str, xgf: float) -> dict:
    return {"xgf": xgf, "xga": None, "src": src, "n": 5}


def test_repair_goals_block_is_table_first_and_does_not_mutate_input() -> None:
    stats = {
        "goals": {"home": {"avg_scored": 0.364, "avg_conceded": 0.273, "n": 11, "src": "season_goals"}},
        "standings": {"home": {"played": 11, "gf": 27, "ga": 8}, "away": {"played": 11, "gf": 7, "ga": 14}},
    }
    out = repair_goals_block(stats)
    assert out["goals"]["home"]["avg_scored"] == 2.455
    assert out["goals"]["away"]["src"] == "standings"
    assert stats["goals"]["home"]["src"] == "season_goals"


def test_repair_event_goals_regenerates_proxy_xg_and_keeps_real_xg() -> None:
    event = {
        "stats": {
            "goals": {
                "home": {"avg_scored": 0.364, "avg_conceded": 0.273, "n": 11, "src": "season_goals"},
                "away": {"avg_scored": 1.0, "avg_conceded": 1.0, "n": 11, "src": "season_goals"},
            },
            "standings": {"home": {"played": 11, "gf": 27, "ga": 8}, "away": {"played": 11, "gf": 7, "ga": 14}},
        },
        "xg": {"home": _row("gismo-proxy", 0.1), "away": _row("understat", 1.9)},
    }
    out = repair_event_goals(event)
    assert out["stats"]["goals"]["home"]["src"] == "standings"
    assert out["xg"]["home"]["src"].startswith("gismo-proxy")
    assert out["xg"]["home"]["xgf"] != 0.1, "stale proxy xG must be regenerated from the table rates"
    assert (out["xg"]["away"]["src"], out["xg"]["away"]["xgf"]) == ("understat", 1.9), "real xG is never overwritten"


def test_repair_clears_real_side_xga_copied_from_the_old_proxy() -> None:
    # [2026-10-03 review F6] real away xga 0.1 was copied from the OLD home proxy
    # xgf (0.1); after regeneration it must follow the NEW home proxy xgf.
    event = {
        "stats": {
            "goals": {"home": {"avg_scored": 0.364, "avg_conceded": 0.273, "n": 11, "src": "season_goals"}},
            "standings": {"home": {"played": 11, "gf": 27, "ga": 8}, "away": {"played": 11, "gf": 7, "ga": 14}},
        },
        "xg": {
            "home": _row("gismo-proxy", 0.1),
            "away": {"xgf": 1.9, "xga": 0.1, "src": "understat", "n": 5},
        },
    }
    out = repair_event_goals(event)
    assert out["xg"]["home"]["xgf"] != 0.1
    assert out["xg"]["away"]["xga"] == out["xg"]["home"]["xgf"]


def test_repair_keeps_a_real_xga_that_was_never_copied() -> None:
    event = {
        "stats": {
            "standings": {"home": {"played": 11, "gf": 27, "ga": 8}, "away": {"played": 11, "gf": 7, "ga": 14}},
        },
        "xg": {
            "home": _row("gismo-proxy", 0.1),
            "away": {"xgf": 1.9, "xga": 0.7, "src": "understat", "n": 5},
        },
    }
    out = repair_event_goals(event)
    assert out["xg"]["away"]["xga"] == 0.7


def test_split_phase_league_big_season_sample_beats_tiny_table_row() -> None:
    # [2026-10-03 review F7] Apertura/Clausura: table restarted (played 2), season n 30.
    real = {"home": {"avg_scored": 1.5, "avg_conceded": 1.1, "n": 30, "src": "season_goals"}}
    standings = {"home": {"played": 2, "gf": 2, "ga": 3}}
    assert merge_goals(real, standings, league_gpm=2.6)["home"]["src"] == "season_goals"
    assert merge_goals(real, standings)["home"]["src"] == "season_goals"


def test_split_phase_season_row_loses_on_floor_or_undercount_or_equal_n() -> None:
    standings = {"home": {"played": 2, "gf": 6, "ga": 3}}  # table avg_scored 3.0
    big = {"home": {"avg_scored": 1.5, "avg_conceded": 1.1, "n": 30, "src": "season_goals"}}
    assert merge_goals(big, standings, league_gpm=2.6)["home"]["src"] == "standings", "season < table avg = undercount"
    ok = {"home": {"avg_scored": 3.5, "avg_conceded": 1.1, "n": 30, "src": "season_goals"}}
    assert merge_goals(ok, standings, league_gpm=1.41)["home"]["src"] == "standings", "league gpm below floor"
    equal = {"home": {"avg_scored": 3.5, "avg_conceded": 1.1, "n": 2, "src": "season_goals"}}
    assert merge_goals(equal, standings, league_gpm=2.6)["home"]["src"] == "standings", "equal n -> table"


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
