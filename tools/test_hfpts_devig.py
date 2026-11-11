"""Tests for tools/hfpts_devig.py."""
import pytest

from tools import hfpts_devig as dv

THREE_WAY = [1.30, 5.5, 9.0]
DC = [1.15, 1.2, 2.0]


@pytest.mark.parametrize("method", dv.METHODS)
def test_sums_to_one_and_keeps_price_order(method):
    p = dv.devig(THREE_WAY, method)
    assert sum(p) == pytest.approx(1.0)
    assert p[0] > p[1] > p[2] and all(0 < x < 1 for x in p)


@pytest.mark.parametrize("method", dv.METHODS)
def test_symmetric_two_way_is_half_half(method):
    assert dv.devig([1.9, 1.9], method) == pytest.approx([0.5, 0.5])


@pytest.mark.parametrize("method", ["power", "shin"])
def test_moves_chance_towards_favourite(method):
    prop = dv.devig(THREE_WAY, "proportional")
    p = dv.devig(THREE_WAY, method)
    assert p[0] > prop[0] and p[2] < prop[2]


def test_shin_two_way_closed_form_hand_checked():
    # odds 1.5 / 2.6: q = 0.666667, 0.384615, S = 1.051282, D^2 = 0.079553
    # z = (S-1)(D^2-S) / (S(D^2-1)) = 0.051498; for two outcomes Shin = q - (S-1)/2
    p = dv.devig([1.5, 2.6], "shin")
    assert p == pytest.approx([0.641026, 0.358974], abs=1e-6)


@pytest.mark.parametrize("method", ["proportional", "power"])
def test_double_chance_k2(method):
    p = dv.devig(DC, method, k=2)
    assert sum(p) == pytest.approx(2.0)
    assert p[0] > p[1] > p[2] and all(0 < x < 1 for x in p)


def test_power_k2_favours_favourite_and_shin_k2_undefined():
    assert dv.devig(DC, "power", k=2)[0] > dv.devig(DC, "proportional", k=2)[0]
    assert dv.devig(DC, "shin", k=2) is None


@pytest.mark.parametrize("odds", [[2.0], [1.0, 3.0], [0.9, 3.0], [float("inf"), 1.5],
                                  [float("nan"), 1.5], ["x", 2.0], [2.0, 2.0], [2.1, 2.1]])
def test_bad_inputs_return_none(odds):
    for m in dv.METHODS:
        assert dv.devig(odds, m) is None


def test_unknown_method_is_none():
    assert dv.devig([1.9, 1.9], "nope") is None


def test_devig_market_lookup_and_fallback():
    p, used = dv.devig_market(THREE_WAY, "1x2", {"1x2": "shin"})
    assert used == "shin" and p == pytest.approx(dv.devig(THREE_WAY, "shin"))
    p, used = dv.devig_market(THREE_WAY, "totals", {"1x2": "shin"})
    assert used == "proportional"
    p, used = dv.devig_market(DC, "double_chance", {"double_chance": "shin"}, k=2)
    assert used == "proportional" and sum(p) == pytest.approx(2.0)
    assert dv.devig_market([2.1, 2.1], "totals", {"totals": "power"}) == (None, None)
