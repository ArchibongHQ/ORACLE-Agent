"""§23.13 (2026-10-18.1, PR D WS9-C) goal-grid shadow pricers.

These are the shadow rows ported onto the same Dixon–Coles grids and
``fh_share`` as the live markets. The tests pin the three events that the first
draft priced as a different market: clean sheet (the opponent must not score),
both-halves-under, and highest-scoring-half (which compares goal totals, not
"did each half score").
"""
from __future__ import annotations

import numpy as np
import pytest

from tools.oracle_engine import market_scorer as MS


def _fn(mid: str):
    for row in MS._WS9_SHADOW_ROWS:
        if row[0] == mid:
            return row[5]
    raise KeyError(mid)


def _grid(cells: dict[tuple[int, int], float]) -> np.ndarray:
    g = np.zeros((11, 11))
    for (h, a), p in cells.items():
        g[h, a] = p
    return g


def test_clean_sheet_is_the_opponent_scoring_zero():
    # Home 2, away 0 with 0.6; home 0, away 3 with 0.4.
    g = _grid({(2, 0): 0.6, (0, 3): 0.4})
    zero = np.zeros((11, 11))
    assert _fn("cs_h")(g, zero, zero)[0] == pytest.approx(0.6)   # away scores 0
    assert _fn("cs_a")(g, zero, zero)[0] == pytest.approx(0.4)   # home scores 0
    # not the mirror image of each other by accident: the two never sum to >1
    assert _fn("cs_h")(g, zero, zero)[0] + _fn("cs_a")(g, zero, zero)[0] == pytest.approx(1.0)


def test_highest_scoring_half_compares_goal_totals():
    # 1H: always exactly one goal. 2H: 0 goals (half the time) or 1 (half).
    F = _grid({(1, 0): 0.5, (0, 1): 0.5})
    S = _grid({(0, 0): 0.5, (1, 0): 0.5})
    zero = np.zeros((11, 11))
    p1 = _fn("hsh_1h")(F, F, S)[0]
    p2 = _fn("hsh_2h")(F, F, S)[0]
    pe = _fn("hsh_eq")(F, F, S)[0]
    assert (p1, p2, pe) == pytest.approx((0.5, 0.0, 0.5))
    assert p1 + p2 + pe == pytest.approx(1.0)
    # A 1-1 match (1H 1, 2H 1) is EQUAL, not 1st-half: the old "has goals"
    # shortcut returned 0 for equal and 0.25 for 1st.
    assert pe == pytest.approx(0.5)


def test_both_halves_under_is_the_product_of_unders():
    F = _grid({(2, 0): 0.3, (0, 0): 0.7})        # P(1H > 1.5) = 0.3
    S = _grid({(1, 1): 0.2, (0, 0): 0.8})        # P(2H > 1.5) = 0.2
    got = _fn("bh_u15")(F, F, S)[0]
    assert got == pytest.approx((1 - 0.3) * (1 - 0.2))
    # the old shortcut returned P(not both over) = 1 - 0.06, which is a
    # different (much larger) market.
    assert got != pytest.approx(1 - 0.3 * 0.2)


def test_shadow_goal_grid_ids_have_a_grader_type():
    """WS9-E/F: a shadow id with no grader type never accrues settled n.

    The promotion report reads outcomes per market family; if the engine does
    not stamp `contract_market_type`, `learning.build_rows` cannot grade the
    row and the WS9-F bar (n >= 150) can never be met.
    """
    from tools.oracle_engine import directive_select as SEL

    want = {
        "cs_h": "clean_sheet_home", "cs_a": "clean_sheet_away",
        "wtn_h": "win_to_nil_home", "wtn_a": "win_to_nil_away",
        "wbh_h": "wbh_home", "wbh_a": "wbh_away",
        "wtn_both_h": "team_scores_both_halves_home",
        "hsh_1h": "hsh_1h", "hsh_2h": "hsh_2h", "hsh_eq": "hsh_equal",
        "btts_1h": "fh_btts_yes", "btts_2h": "sh_btts_yes",
        "ou_1h_o15": "fh_over15", "ou_1h_u15": "fh_under15",
        "ou_2h_o15": "sh_over15", "ou_2h_u15": "sh_under15",
        "tth_1h_o05": "fh_team_home_over05", "tta_1h_o05": "fh_team_away_over05",
        "bh_o15": "bh_over15_yes", "bh_u15": "bh_under15_yes",
        "x12_a": "match_result",
    }
    for mid, ctype in want.items():
        assert SEL.CONTRACT_TYPE.get(mid) == ctype, mid
        assert SEL.contract_market_type({"market_id": mid, "cat": "x"}) == ctype, mid


def test_both_halves_over_stays_a_product():
    F = _grid({(2, 0): 0.3, (0, 0): 0.7})        # P(1H > 1.5) = 0.3
    S = _grid({(1, 1): 0.2, (0, 0): 0.8})        # P(2H > 1.5) = 0.2
    assert _fn("bh_o15")(F, F, S)[0] == pytest.approx(0.3 * 0.2)


# ── Close-out WP-3.2: the six newly priced markets ───────────────────────────
def test_second_half_team_total_reads_the_second_half_grid():
    F = _grid({(3, 0): 1.0})                     # 1H is irrelevant
    S = _grid({(2, 0): 0.4, (0, 0): 0.6})
    assert _fn("tth_2h_o15")(F, F, S)[0] == pytest.approx(0.4)
    assert _fn("tta_2h_o15")(F, F, S)[0] == pytest.approx(0.0)


def test_first_half_clean_sheet_is_the_opponent_first_half_zero():
    F = _grid({(1, 0): 0.5, (0, 1): 0.3, (0, 0): 0.2})
    S = _grid({(9, 9): 1.0})                     # 2H is irrelevant
    assert _fn("cs_1h_h")(F, F, S)[0] == pytest.approx(0.7)   # away 1H 0
    assert _fn("cs_1h_a")(F, F, S)[0] == pytest.approx(0.5)   # home 1H 0


def test_team_highest_half_compares_that_teams_own_halves():
    # Home scores 1 in 1H always; in 2H 0 (60%) or 1 (40%). Away scores 0 always.
    F = _grid({(1, 0): 1.0})
    S = _grid({(0, 0): 0.6, (1, 0): 0.4})
    assert _fn("hsh_home_1h")(F, F, S)[0] == pytest.approx(0.6)   # 1H 1 > 2H 0
    assert _fn("hsh_home_2h")(F, F, S)[0] == pytest.approx(0.0)   # 2H never > 1
    assert _fn("hsh_home_eq")(F, F, S)[0] == pytest.approx(0.4)   # 1 == 1
    assert _fn("hsh_away_eq")(F, F, S)[0] == pytest.approx(1.0)   # away 0 == 0


def test_new_ids_have_a_grader_vocabulary():
    from tools.oracle_engine import directive_select as SEL

    want = {
        "tth_2h_o15": "team_home_2h_over_1_5", "tta_2h_o15": "team_away_2h_over_1_5",
        "cs_1h_h": "cs_1h_h", "cs_1h_a": "cs_1h_a",
        "hsh_home_1h": "hsh_home_1h", "hsh_home_2h": "hsh_home_2h", "hsh_home_eq": "hsh_home_eq",
        "hsh_away_1h": "hsh_away_1h", "hsh_away_2h": "hsh_away_2h", "hsh_away_eq": "hsh_away_eq",
    }
    for mid, ctype in want.items():
        assert SEL.CONTRACT_TYPE.get(mid) == ctype, mid


def test_the_new_markets_grade_from_the_half_time_score():
    from tools.settlement import grading as G

    def mr(h, a, ht):
        return G.MatchResult(home_goals=h, away_goals=a,
                             home_goals_ht=None if ht is None else ht[0],
                             away_goals_ht=None if ht is None else ht[1])

    def outcome(mt, res):
        gr = G.grade_leg(mt, res)
        return None if gr is None else gr.outcome

    assert outcome("team_home_2h_over_1_5", mr(3, 1, (1, 0))) == "win"    # 2H 2 > 1.5
    assert outcome("team_away_2h_over_1_5", mr(3, 1, (1, 0))) == "loss"   # 2H away 1
    assert outcome("cs_1h_h", mr(2, 0, (0, 0))) == "win"
    assert outcome("cs_1h_h", mr(2, 1, (1, 1))) == "loss"
    assert outcome("hsh_home_2h", mr(2, 1, (0, 1))) == "win"              # 2H 2 > 1H 0
    assert outcome("hsh_home_eq", mr(2, 1, (1, 0))) == "win"              # 1 == 1
    assert outcome("hsh_away_1h", mr(0, 2, (0, 1))) == "loss"             # 1 == 1, not >
    assert outcome("hsh_away_2h", mr(0, 3, (0, 1))) == "win"              # 2H 2 > 1H 1
    # no HT score: the reason names the missing input, it is never guessed
    why = G.unsettled_reason("team_home_2h_over_1_5", mr(3, 1, None))
    assert why and "half-time score absent" in why
    why = G.unsettled_reason("cs_1h_h", mr(2, 0, None))
    assert why and "half-time score absent" in why
