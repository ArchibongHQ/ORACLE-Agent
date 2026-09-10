"""Tests for xg_extract.best_team_xg's live-verified FotMob cumulative-xG
normalisation (2026-09-09). Locks:
  1. the preferred /api/data/teamseasonstats source (fires only after the
     "Team stats" tab click in fetch_fotmob.py) with cumulative
     ExpectedGoals(/Conceded) divided by the TopStats match count,
  2. honest fail-open: a cumulative hit with NO computable match count must
     NOT be injected as if it were per-match,
  3. the generic wildcard walker still covers Sofascore-shaped payloads.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from xg_extract import best_team_xg, find_xg_candidates

# Arsenal's live 2026-09-09 PL teamseasonstats shape (real values: 7 actual
# goals, ExpectedGoals 6.5856 cumulative; top-scorer rows carry MatchesPlayed).
ARSENAL_TSS = {
    "https://www.fotmob.com/api/data/teamseasonstats?teamId=8456&tournamentId=36781&isTeamSubTab=true": {
        "tournamentStats": {
            "TeamName": "Arsenal",
            "Goals": {
                "Total": 7,
                "OpenPlayGoals": 6,
                "ExpectedGoals": 6.585600137710571,
                "ExpectedGoalsConceded": 2.677500069141388,
            },
            "GoalsAgainst": {"ExpectedGoals": 2.677500069141388},
            "TopStats": [
                {
                    "StatName": "goals",
                    "StatList": [
                        {"ParticipantName": "A", "MatchesPlayed": 2},
                        {"ParticipantName": "B", "MatchesPlayed": 3},
                    ],
                }
            ],
        }
    }
}


def test_teamseasonstats_cumulative_is_normalised_by_match_count():
    out = best_team_xg(ARSENAL_TSS)
    assert out is not None
    # 6.5856 / 3 (max MatchesPlayed) → ~2.195, not the raw cumulative 6.59
    assert abs(out["xgf"] - 6.585600137710571 / 3) < 1e-9
    assert abs(out["xga"] - 2.677500069141388 / 3) < 1e-9
    # and the raw value would have failed the per-match sanity window
    assert not (0.3 <= 6.5856 <= 4.5)


def test_cumulative_without_match_count_returns_none_not_wrong_scale():
    no_count = {
        url: {
            "tournamentStats": {
                "Goals": {"ExpectedGoals": 6.5856, "ExpectedGoalsConceded": 2.6775},
                "TopStats": [],
            }
        }
        for url in ARSENAL_TSS
    }
    # wildcard walker finds ExpectedGoals=6.59 but the tightened [0.3,4.5]
    # per-match window rejects it — never fabricate a denominator.
    assert best_team_xg(no_count) is None


def test_generic_walker_still_serves_per_match_shaped_payloads():
    # Sofascore/Understat-style payload with a plausible per-match figure
    payload = {
        "https://www.sofascore.com/api/v1/team/1": {
            "stats": {"xgFor": 1.7, "xgAgainst": 0.9}
        }
    }
    out = best_team_xg(payload)
    assert out is not None
    assert abs(out["xgf"] - 1.7) < 1e-9
    assert abs(out["xga"] - 0.9) < 1e-9


def test_empty_and_implausible_payloads_return_none():
    assert best_team_xg({}) is None
    assert best_team_xg({"u": {"nested": {"something": 3}}}) is None
    # way-above-window hit is refused, not emitted
    big = {"u": {"stats": {"xgFor": 99.0}}}
    assert best_team_xg(big) is None


def test_find_xg_candidates_still_walks_nested_keys():
    hits = find_xg_candidates({"a": {"b": {"expectedGoals": 1.5}}})
    assert any(abs(v - 1.5) < 1e-9 for _, v in hits)


def test_wrong_id_guard_rejects_another_teams_capture():
    """[2026-09-09] Consent-wall wrong-id fallback: the search page collapsed
    Arsenal/Manchester City/Real Madrid ALL to teamId 8456, so a capture for
    'Manchester City' carried Arsenal's teamseasonstats. The guard must drop
    it instead of poisoning the prior."""
    ars_tss = {
        "https://www.fotmob.com/api/data/teamseasonstats?teamId=8456": {
            "tournamentStats": {"TeamName": "Arsenal", "Goals": {"ExpectedGoals": 6.5}}
        }
    }
    from fetch_fotmob_xg import _payload_names_team

    assert _payload_names_team(ars_tss, "Arsenal") is True
    assert _payload_names_team(ars_tss, "Arsenal FC") is True  # shared normaliser strips suffix
    assert _payload_names_team(ars_tss, "Manchester City") is False
    assert _payload_names_team({}, "Arsenal") is False