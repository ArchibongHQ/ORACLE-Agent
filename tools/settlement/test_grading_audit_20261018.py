"""2026-10-18 audit: shadow-market grading fixes (half splits, count 1X2, booking
points fallback, team highest-scoring-half tie). Production calls grade_leg with
the candidate's numeric line (None for these), so every case passes line=None.
"""
from __future__ import annotations

from tools.settlement.grading import MatchResult, grade_leg, unsettled_reason


def _o(mt, r, line=None):
    g = grade_leg(mt, r, line=line)
    return None if g is None else g.outcome


# ── finding 1: WBH / HSH / team-scores-both-halves settle from the HT score ──

def test_wbh_settles_from_result_halves():
    assert _o("wbh_home", MatchResult(3, 0, 2, 0)) == "win"      # 2-0, 1-0
    assert _o("wbh_home", MatchResult(2, 1, 1, 0)) == "loss"     # 2H 1-1 drawn
    assert _o("wbh_home", MatchResult(1, 0, 0, 0)) == "loss"     # 1H 0-0 drawn
    assert _o("wbh_away", MatchResult(0, 2, 0, 1)) == "win"
    assert _o("wbh_away", MatchResult(0, 0, 0, 0)) == "loss"     # draw both halves


def test_hsh_settles_from_result_halves():
    assert _o("hsh_1h", MatchResult(3, 1, 2, 1)) == "win"        # 3 v 1
    assert _o("hsh_2h", MatchResult(3, 1, 2, 1)) == "loss"
    assert _o("hsh_equal", MatchResult(3, 1, 2, 1)) == "loss"
    # equal halves (1 v 1): 1H/2H lose, Equal wins
    assert _o("hsh_1h", MatchResult(2, 0, 1, 0)) == "loss"
    assert _o("hsh_2h", MatchResult(2, 0, 1, 0)) == "loss"
    assert _o("hsh_equal", MatchResult(2, 0, 1, 0)) == "win"
    assert _o("hsh_equal", MatchResult(0, 0, 0, 0)) == "win"     # 0 v 0 is equal


def test_team_scores_both_halves_settles_from_result_halves():
    assert _o("team_scores_both_halves_home", MatchResult(2, 0, 1, 0)) == "win"
    assert _o("team_scores_both_halves_home", MatchResult(2, 0, 2, 0)) == "loss"  # 2H blank
    assert _o("team_scores_both_halves_away", MatchResult(1, 1, 0, 1)) == "loss"
    assert _o("team_scores_both_halves_away", MatchResult(1, 2, 0, 1)) == "win"


def test_half_markets_without_ht_are_unsettleable_with_reason():
    r = MatchResult(3, 0)
    for mt in ("wbh_home", "hsh_1h", "hsh_equal", "team_scores_both_halves_home"):
        assert grade_leg(mt, r) is None
        assert "half-time score absent" in str(unsettled_reason(mt, r))


# ── finding 2: cards / offsides / fouls 1X2 (mirrors corners_1x2) ───────────

def test_count_1x2_settle_like_corners_1x2():
    r = MatchResult(2, 1, 1, 0, corners=(5, 5), cards=(3, 1), yellow=(3, 1), red=(0, 0), offsides=(2, 2),
                    fouls=(10, 12))
    for stat, src in (("cards", (3, 1)), ("offsides", (2, 2)), ("fouls", (10, 12))):
        assert unsettled_reason(f"{stat}_1x2_home", r) is None
        want = "home" if src[0] > src[1] else ("away" if src[1] > src[0] else "draw")
        for side in ("home", "away", "draw"):
            assert _o(f"{stat}_1x2_{side}", r) == ("win" if side == want else "loss")
    # equal counts: same rule as corners_1x2 (draw wins, sides lose)
    assert _o("corners_1x2_draw", r) == "win" and _o("offsides_1x2_draw", r) == "win"
    assert _o("corners_1x2_home", r) == "loss" and _o("offsides_1x2_home", r) == "loss"


def test_count_1x2_missing_count_is_unsettleable():
    r = MatchResult(2, 1, 1, 0)
    for mt in ("cards_1x2_home", "offsides_1x2_away", "fouls_1x2_home"):
        assert grade_leg(mt, r) is None
        assert "count absent" in str(unsettled_reason(mt, r))


# ── finding 3: booking points never guessed from a colour-blind card total ──

def test_booking_points_without_colour_split_is_unsettleable():
    r = MatchResult(2, 1, 1, 0, cards=(3, 2))          # no yellow/red split
    assert grade_leg("booking_points_over_15_5", r, line=15.5) is None
    assert "split absent" in str(unsettled_reason("booking_points_over_15_5", r, 15.5))
    ok = MatchResult(2, 1, 1, 0, cards=(3, 2), yellow=(3, 1), red=(0, 1))  # 30 + 10 + 25 = 65
    assert _o("booking_points_over_60_5", ok, 60.5) == "win"
    assert _o("booking_points_over_65_5", ok, 65.5) == "loss"


# ── finding 4: team highest-scoring-half tie is a loss, not a push ──────────

def test_team_hsh_equal_split_loses():
    r = MatchResult(2, 0, 1, 0)                          # home 1 in each half
    assert _o("hsh_home_1h", r) == "loss"
    assert _o("hsh_home_2h", r) == "loss"
    assert _o("hsh_home_1h", MatchResult(3, 0, 2, 0)) == "win"
    assert _o("hsh_away_2h", MatchResult(0, 3, 0, 1)) == "win"
