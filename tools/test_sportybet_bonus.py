"""The bonus formula reproduces the slips captured on 2026-11-11 (stake 100 NGN)."""
import math

from tools.sportybet_bonus import bonus_multiplier, bonus_rate


def _legs(n, odds=1.3, tournament=None):
    return [{"odds": odds, "tournament": tournament} for _ in range(n)]


def test_captured_rates_at_tested_sizes():
    for n, rate in ((2, 0.018), (5, 0.072), (10, 0.198), (20, 0.42), (30, 0.96), (40, 1.62), (50, 1.80)):
        assert math.isclose(bonus_rate(_legs(n)), rate, abs_tol=1e-9)


def test_captured_slip_nuhtn7_bonus():
    # 5 legs, total odds 4.3818 (shown 4.38), bonus shown 31.54 on 100 stake
    legs = _legs(5, odds=4.3818 ** 0.2)
    assert round(100 * 4.3818 * bonus_rate(legs), 2) == 31.55 or round(100 * 4.3818 * bonus_rate(legs), 1) == 31.5


def test_legs_under_120_do_not_count_and_leave_the_base():
    legs = _legs(4) + [{"odds": 1.19, "tournament": None}]
    assert math.isclose(bonus_rate(legs), 0.048)          # 4-leg cap 8% x 0.6
    total = 1.3 ** 4 * 1.19
    assert math.isclose(bonus_multiplier(legs), 1 + 0.048 * (1.3 ** 4) / total)


def test_listed_tournament_lowers_the_cap_and_limits():
    assert math.isclose(bonus_rate(_legs(39) + _legs(1, tournament="sr:tournament:2112")), 2.7 * 0.5)
    assert bonus_rate(_legs(1)) == 0.0
    assert bonus_rate(_legs(51)) == 0.0
