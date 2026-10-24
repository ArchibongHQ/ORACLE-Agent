"""[2026-10-24 plan §1b fix #5] Ladder-aware de-vig on the shared fair path.

A de-vig assumes the quoted outcomes split the outcome space. A nested ladder
does not: ``3+ 4+ 5+`` are cumulative, so ``sum(1/o)`` on the real 2026-10-23
cards book is 2.29-3.28, and normalising that to 1 hands back a number that is
not P(cards >= N) for any N -- while looking exactly as confident as one that
is. ``market_ladder`` classifies the book and normalises in ratio-to-cumulative
form; ``candidates.market_fair`` refuses instead of falling back.

The tests below pin three things:
  * the ratio guard -- every book that already partitions keeps its exact
    previous answer, including the 3-way 1X2 (Shin) and the DC trio paths, which
    are asserted here again (they are also pinned by test_devig_sum2.py /
    test_shin_devig.py);
  * the ladder arithmetic on a three-rung card ladder whose booksum is 2.900,
    every quantity hand-computed in the comment beside it;
  * the refusals -- non-monotone ladder, missing rung, anchor rung -- each of
    which used to return a confident two-way number.
"""
from __future__ import annotations

import math
from pathlib import Path

import pytest

from tools.oracle_engine import candidates, market_ladder
from tools.oracle_engine.core import devig_power, devig_shin
from tools.oracle_engine.market_ladder import (
    PARTITION_BOOKSUM_MAX,
    detect_ladder,
    fair_cumulative,
    ladder_fair,
)


def _book(descs, odds, mid: str = "800063") -> dict:
    return {"id": mid, "outcomes": [{"desc": d, "odds": str(o)} for d, o in zip(descs, odds)]}


#: Three-rung match-cards ladder, ``3+ / 4+ / 5+``. The prices are compressed
#: onto three rungs so that ``sum(1/o)`` sits at the measured shape of the real
#: 10-23 book (2.29-3.28 spread over six rungs); here it is 2.900062.
CARD_DESCS = ("3+", "4+", "5+")
CARD_ODDS = ("1.0204", "1.0309", "1.0526")
CARD_BOOKSUM = sum(1 / float(o) for o in CARD_ODDS)  # 2.9000625


def test_card_ladder_is_detected_as_cumulative():
    verdict = detect_ladder(_book(CARD_DESCS, CARD_ODDS)["outcomes"])
    assert verdict["kind"] == "cumulative"
    assert "2.900" in verdict["reason"] and "3+/4+/5+" in verdict["reason"]


def test_the_ratio_guard_keeps_a_tight_book_on_the_partition_path():
    """Σ1/o ≤ 1.15 is a partition whatever the labels look like, so a book that
    already de-vigs correctly is not touched -- even a nested-looking one."""
    book = _book(("Over 2.5", "Over 3.5"), (3.00, 5.00), mid="17")
    assert sum(1 / float(o["odds"]) for o in book["outcomes"]) < PARTITION_BOOKSUM_MAX
    assert detect_ladder(book["outcomes"])["kind"] == "partition"
    odds = [3.00, 5.00]
    assert candidates.market_fair(book, "Over 2.5") == {
        "q": devig_power(odds)[0],
        "margin": sum(1 / o for o in odds) - 1.0,
        "marginSource": "de-vig",
    }


def test_three_rung_card_ladder_q_is_non_decreasing():
    """Hand-computed, odds 1.0204 / 1.0309 / 1.0526:

        inv = 0.980008, 0.970026, 0.950028   (Σ = 2.900062)
        q0  = 0.980008 / 2.900062 = 0.337926     (tail = all three rungs)
        q1  = 0.970026 / 1.920054 = 0.505208     (tail = 4+, 5+)
        q2  = 0.950028 / 0.950028 = 1.0          (tail = itself: the ANCHOR)
    """
    got = fair_cumulative(CARD_ODDS)
    assert got["marginSource"] == "ladder-cumulative"
    q = got["q"]
    assert q[0] == pytest.approx(0.337926, abs=1e-6)
    assert q[1] == pytest.approx(0.505208, abs=1e-6)
    assert q == sorted(q), "a survival share must not fall as the count rises"
    assert 0.0 < q[0] < 1.0 and 0.0 < q[1] < 1.0
    # q for the deepest rung is 1.0 BY CONSTRUCTION (its tail is itself), which
    # is why ``ladder_fair``/``market_fair`` refuse that rung rather than ship a
    # certainty -- see test_the_anchor_rung_is_refused.
    assert q[2] == 1.0


def test_card_ladder_margin_is_the_booksum_excess_not_a_margin():
    got = fair_cumulative(CARD_ODDS)
    assert got["margin"] == pytest.approx(1.900062, abs=1e-6)
    assert got["margin"] == pytest.approx(CARD_BOOKSUM - 1.0, abs=1e-12)


def test_two_outcome_partition_returns_the_same_dict_as_before():
    """The regression the whole change is judged on: a plain two-way book."""
    book = _book(("Home", "Away"), (1.38, 3.10), mid="11")
    odds = [1.38, 3.10]
    want = {"q": devig_power(odds)[0], "margin": sum(1 / o for o in odds) - 1.0,
            "marginSource": "de-vig"}
    assert candidates.market_fair(book, "Home") == want
    other = candidates.market_fair(book, "Away")
    assert want["q"] + other["q"] == pytest.approx(1.0, abs=1e-12)


def test_dc_trio_is_untouched_even_though_its_booksum_is_two(monkeypatch):
    monkeypatch.setattr(candidates, "_MODE", ("directive",))
    book = _book(("Home or Draw", "Home or Away", "Draw or Away"), (1.22, 1.34, 1.83), mid="10")
    inv = [1 / 1.22, 1 / 1.34, 1 / 1.83]
    assert candidates.market_fair(book, "Home or Draw") == {
        "q": 2.0 * inv[0] / sum(inv),
        "margin": sum(inv) / 2.0 - 1.0,
        "marginSource": "dc-trio",
    }
    # Three outcomes whose labels carry no threshold are never a ladder.
    assert detect_ladder(book["outcomes"])["kind"] == "unknown"


def test_high_vig_three_way_1x2_still_takes_shin():
    """Σ1/o = 1.181 > 1.15, so the ladder guard RUNS on this book and must
    still leave it to Shin: Home/Draw/Away carry no threshold."""
    book = _book(("Home", "Draw", "Away"), (1.80, 3.10, 3.30), mid="1")
    assert sum(1 / float(o["odds"]) for o in book["outcomes"]) > PARTITION_BOOKSUM_MAX
    assert detect_ladder(book["outcomes"])["kind"] == "unknown"
    f = candidates.market_fair(book, "Home")
    assert f["marginSource"] == "de-vig"
    assert f["q"] == devig_shin([1.80, 3.10, 3.30])[0]


# ── refusals: None, never a confident two-way number ─────────────────────────
def test_non_monotone_ladder_returns_none():
    """3+ 2.20 / 4+ 1.80: the deeper rung is priced SHORTER, i.e. the book says
    P(4+) > P(3+), which is impossible. Σ1/o = 1.343, so the guard admits the
    book and the ladder must be refused rather than normalised."""
    descs, odds = ("3+", "4+", "5+"), (2.20, 1.80, 3.00)
    assert fair_cumulative(odds) is None
    assert fair_cumulative(odds, thresholds=(3, 4, 5)) is None
    assert candidates.market_fair(_book(descs, odds), "3+") is None
    # ... and the number it used to return was not None, it was this:
    assert 0.0 < devig_power(list(odds))[0] < 1.0


def test_missing_rung_returns_none():
    """3+ / 4+ / 6+: the 5+ level is absent, so every tail above the gap is
    short by one rung. Σ1/o = 1.379 > 1.15."""
    descs, odds = ("3+", "4+", "6+"), (1.60, 2.10, 3.60)
    assert fair_cumulative(odds) is not None                    # prices alone look fine
    assert fair_cumulative(odds, thresholds=(3, 4, 6)) is None  # the gap is the refusal
    assert candidates.market_fair(_book(descs, odds), "3+") is None


def test_the_anchor_rung_is_refused():
    """The deepest rung's conditional share is 1.0 by construction. A certainty
    is not a probability estimate, so it is dropped, not shipped."""
    book = _book(CARD_DESCS, CARD_ODDS)
    assert ladder_fair(book["outcomes"], "5+") is None
    assert candidates.market_fair(book, "5+") is None


def test_a_ladder_rung_gets_the_ladder_fair_not_the_power_number():
    book = _book(CARD_DESCS, CARD_ODDS)
    f = candidates.market_fair(book, "3+")
    assert f is not None and f["marginSource"] == "ladder-cumulative"
    assert f["q"] == pytest.approx(fair_cumulative(CARD_ODDS)["q"][0], abs=1e-12)
    assert f["margin"] == pytest.approx(CARD_BOOKSUM - 1.0, abs=1e-12)


def test_six_rung_ladder_differs_from_the_two_way_number_it_replaced():
    """A plausible six-rung cards shape (Σ1/o = 1.840). The power method called
    3+ a 0.572 shot; the ladder's conditional share is 0.403. They are different
    numbers, which is the point: neither was ever P(3+)."""
    odds = [1.35, 2.00, 3.40, 6.00, 11.0, 21.0]
    descs = ("3+", "4+", "5+", "6+", "7+", "8+")
    book = _book(descs, odds)
    assert detect_ladder(book["outcomes"])["kind"] == "cumulative"
    assert math.fsum(1 / o for o in odds) == pytest.approx(1.840053, abs=1e-6)
    got = fair_cumulative(odds, thresholds=(3, 4, 5, 6, 7, 8))["q"]
    inv = [1 / o for o in odds]
    assert got == pytest.approx([inv[i] / math.fsum(inv[i:]) for i in range(len(inv))], abs=1e-12)
    assert got == sorted(got)
    assert candidates.market_fair(book, "3+")["q"] == pytest.approx(0.402565, abs=1e-6)
    assert devig_power(odds)[0] == pytest.approx(0.571915, abs=1e-6)
    assert candidates.market_fair(book, "8+") is None  # the anchor


def test_two_team_card_ladders_in_one_market_stay_two_ladders():
    """800060 carries both teams' card ladders; each rung is normalised inside
    its own side's ladder (which ``market_map`` has canonicalised to
    ``home``/``away``), not across all four outcomes."""
    outcomes = [
        {"desc": "home 3+", "odds": "1.90"},
        {"desc": "home 4+", "odds": "3.10"},
        {"desc": "away 3+", "odds": "1.80"},
        {"desc": "away 4+", "odds": "2.90"},
    ]
    book = {"id": "800060", "outcomes": outcomes}
    assert detect_ladder(outcomes)["kind"] == "cumulative"
    home = candidates.market_fair(book, "home 3+")
    away = candidates.market_fair(book, "away 3+")
    assert home["q"] == pytest.approx((1 / 1.90) / ((1 / 1.90) + (1 / 3.10)), abs=1e-12)
    assert away["q"] == pytest.approx((1 / 1.80) / ((1 / 1.80) + (1 / 2.90)), abs=1e-12)
    # Both 4+ rungs are the anchors of their own ladder.
    assert candidates.market_fair(book, "home 4+") is None
    assert candidates.market_fair(book, "away 4+") is None


def test_the_same_market_id_at_rising_lines_is_a_ladder():
    """The second detection shape: one side quoted at increasing lines, which
    nests exactly like ``4+ / 5+``. Here the thresholds come from the specifier
    rather than the label, so the label carries no number at all."""
    outcomes = [
        {"marketId": "800063", "specifier": "total=3.5", "side": "over",
         "desc": "Three or more", "odds": "1.30"},
        {"marketId": "800063", "specifier": "total=4.5", "side": "over",
         "desc": "Four or more", "odds": "1.60"},
    ]
    assert detect_ladder(outcomes)["kind"] == "cumulative"
    rungs = market_ladder.ladder_rungs(outcomes)
    assert [r.threshold for r in rungs] == [3.5, 4.5]
    fair = fair_cumulative([r.odds for r in rungs], [r.threshold for r in rungs])
    assert fair["q"][0] == pytest.approx((1 / 1.30) / ((1 / 1.30) + (1 / 1.60)), abs=1e-12)


def test_the_single_candidates_caller_treats_a_refusal_as_a_dropped_leg():
    """``market_fair`` can now return None for a book it used to price. Its one
    caller must already treat that as "no usable fair" instead of assuming a
    dict -- this pins that the None path there is explicit."""
    src = Path(candidates.__file__).read_text(encoding="utf-8")
    assert src.count("fair = market_fair(") == 1
    window = src[src.index("fair = market_fair("):][:200]
    assert "if fair is None:" in window and "continue" in window
