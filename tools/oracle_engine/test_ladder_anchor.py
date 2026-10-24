"""The anchor: a ladder's shares become probabilities, or the call is refused.

Plan §3 Phase 5 / Q8-A. ``fair_cumulative`` returns ``q_i = P(>=n_i) / T_i`` with
``T_i = sum_{j>=i} P(>=n_j)`` -- a conditional share, not a probability. It is
the right number for comparing rungs and the wrong number for settling a card
bet, which is why every card leg carries ``margin_source: "ratio-only"``.

``ladder_levels`` fixes the scale from a two-way book on the same count. This
module tests that claim the only way it can honestly be tested: by building a
ladder from a KNOWN distribution plus a known margin, handing it to the function,
and requiring the distribution back to 1e-9. If the algebra in
``ladder_levels``'s docstring is wrong, the round-trip cannot pass.

THE REFUSAL CASES MATTER AS MUCH AS THE ROUND TRIP. No anchor, an anchor on a
level the ladder does not carry, and an anchor that contradicts the ladder's own
ratios must all return None. A number that looks plausible and means the wrong
thing is worse than no number.

MEASURED LIMIT (2026-10-23 archive, 347 events): the card ladders (800054,
800063, 800064, 800065) are ONE-SIDED ``N+`` books -- no Over/Under complement
anywhere in the feed -- so this module's capability does not by itself unblock
card settlement. Corners (id 166) is a genuine two-way book, but per line, so it
never forms a ladder: it de-vigs on the existing partitioning path already. The
anchor path therefore fires for a FUTURE two-way card book, and the count of
rungs it can serve today is zero. That is recorded here rather than implied.
"""
from __future__ import annotations

import pytest

from .market_ladder import (LADDER_ANCHORED_MARGIN_SOURCE, LADDER_MARGIN_SOURCE,
                            ladder_fair, ladder_levels)

#: A distribution over ``X >= n`` for n = 3..6. Non-increasing by construction.
LEVELS = [3, 4, 5, 6]
P = [0.42, 0.25, 0.13, 0.05]
#: A proportional margin on every rung (10 %) and on the two-way anchor (5 %).
LADDER_MARGIN = 1.10
ANCHOR_MARGIN = 1.05
ANCHOR_LEVEL = 4


def _ladder_odds() -> list[float]:
    """Rung prices consistent with ``P`` under a proportional margin."""
    return [1.0 / (LADDER_MARGIN * p) for p in P]


def _outcomes(*, anchor_level=ANCHOR_LEVEL, anchor_p=None,
              with_anchor=True) -> list[dict]:
    """The card book: an ``N+`` ladder, optionally with a two-way anchor."""
    odds = _ladder_odds()
    out = [{"marketId": "800063", "desc": f"{n}+", "odds": o}
           for n, o in zip(LEVELS, odds)]
    if with_anchor:
        p = P[LEVELS.index(anchor_level)] if anchor_p is None else anchor_p
        line = anchor_level - 0.5          # "Over 3.5" means "4 or more"
        out += [
            {"marketId": "800063x", "specifier": f"total={line:g}",
             "desc": f"Over {line:g}", "odds": 1.0 / (ANCHOR_MARGIN * p)},
            {"marketId": "800063x", "specifier": f"total={line:g}",
             "desc": f"Under {line:g}", "odds": 1.0 / (ANCHOR_MARGIN * (1.0 - p))},
        ]
    return out


def test_an_anchored_ladder_returns_the_distribution_it_was_built_from():
    res = ladder_levels(_outcomes(), "3+")
    assert res is not None, "an anchored ladder must normalise"
    assert res["levels"] == LEVELS
    for got, want in zip(res["q"], P):
        assert abs(got - want) < 1e-9, (got, want)
    assert res["marginSource"] == LADDER_ANCHORED_MARGIN_SOURCE
    assert res["anchor"]["level"] == ANCHOR_LEVEL
    assert abs(res["anchor"]["p"] - 0.25) < 1e-12


def test_the_anchor_does_not_have_to_be_the_first_rung():
    """Anchoring at the deepest rung must walk the same numbers upward."""
    res = ladder_levels(_outcomes(anchor_level=6), "3+")
    assert res is not None
    for got, want in zip(res["q"], P):
        assert abs(got - want) < 1e-9, (got, want)


def test_no_anchor_means_no_probability():
    assert ladder_levels(_outcomes(with_anchor=False), "3+") is None


def test_an_anchor_on_a_level_the_ladder_does_not_carry_is_not_usable():
    """A two-way book at 9.5 says nothing about a 3+..6+ ladder's scale."""
    out = [o for o in _outcomes(with_anchor=False)]
    out += [{"marketId": "800063y", "specifier": "total=8.5",
             "desc": "Over 8.5", "odds": 2.0},
            {"marketId": "800063y", "specifier": "total=8.5",
             "desc": "Under 8.5", "odds": 1.9}]
    assert ladder_levels(out, "3+") is None


def test_an_anchor_that_contradicts_the_ladder_is_refused():
    """P(>=4) = 0.95 cannot coexist with rungs that price 5+ at nearly the same
    odds: the recovered numbers would break monotonicity or exceed 1."""
    assert ladder_levels(_outcomes(anchor_p=0.95), "3+") is None


def test_ladder_fair_marks_the_difference_between_a_share_and_a_probability():
    anchored = ladder_fair(_outcomes(), "3+")
    assert anchored["marginSource"] == LADDER_ANCHORED_MARGIN_SOURCE
    assert abs(anchored["q"] - 0.42) < 1e-9

    plain = ladder_fair(_outcomes(with_anchor=False), "3+")
    assert plain["marginSource"] == LADDER_MARGIN_SOURCE
    q = plain["q"]
    assert abs(q - P[0] / sum(P)) < 1e-12, "the unanchored number is P/T, not P"


def test_the_deepest_rung_is_a_probability_only_when_anchored():
    """The 1.0-by-construction refusal is lifted by an anchor and only by one."""
    assert ladder_fair(_outcomes(with_anchor=False), "6+") is None
    got = ladder_fair(_outcomes(), "6+")
    assert got is not None and got["marginSource"] == LADDER_ANCHORED_MARGIN_SOURCE
    assert abs(got["q"] - 0.05) < 1e-9


@pytest.mark.parametrize("desc", ["3+", "4+", "5+", "6+"])
def test_every_rung_agrees_with_the_distribution(desc):
    res = ladder_levels(_outcomes(), "3+")
    assert abs(res["q"][LEVELS.index(int(desc[0]))] - P[LEVELS.index(int(desc[0]))]) < 1e-9
