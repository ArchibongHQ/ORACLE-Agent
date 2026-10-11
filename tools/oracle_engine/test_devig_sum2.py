"""[2026-10-09 W8 / D8 remainder] Overlapping-cover (sum-2) de-vig on the shared fair path.

Double Chance and the 1st-/2nd-half Double Chance books quote three outcomes that
each win on TWO of the three results, so their true probabilities sum to 2.
Normalising them to 1 (the power method) roughly halves every fair and makes the
2nd-half DC leg look like a huge edge. ``candidates.market_fair`` now applies
``fair_i = 2 * (1/odds_i) / sum_j (1/odds_j)`` to ids 10, 63, 85.

63 / 85 are fixed in DIRECTIVE mode only: legacy must stay byte-for-byte.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.oracle_engine import candidates
from tools.oracle_engine.core import devig_power

ODDS = (1.25, 1.30, 2.10)
DESCS = ("Home or Draw", "Home or Away", "Draw or Away")
#: hand-computed: inv = 0.8, 0.769231, 0.476190 ; sum = 2.045421 ; fair_i = 2*inv_i/sum
HAND_FAIR = (0.782235, 0.752149, 0.465616)
HAND_MARGIN = 0.022711          # sum/2 - 1
OLD_POWER_FAIR_1X = 0.484149    # what the power method returned for the same book


def _book(mid: str) -> dict:
    return {"id": mid, "outcomes": [{"desc": d, "odds": str(o)} for d, o in zip(DESCS, ODDS)]}


@pytest.mark.parametrize("mid", ["10", "63", "85"])
def test_sum2_hand_computed(mid, monkeypatch):
    monkeypatch.setattr(candidates, "_MODE", ("directive",))
    got = [candidates.market_fair(_book(mid), d) for d in DESCS]
    for g, want in zip(got, HAND_FAIR):
        assert g["q"] == pytest.approx(want, abs=1e-6)
        assert g["marginSource"] == "dc-trio"
        assert g["margin"] == pytest.approx(HAND_MARGIN, abs=1e-6)
    assert sum(g["q"] for g in got) == pytest.approx(2.0, abs=1e-9)


def test_half_dc_was_normalised_to_one_before_the_fix(monkeypatch):
    """Documents the bug: the old path gave Home-or-Draw 0.484 instead of 0.782."""
    assert devig_power(list(ODDS))[0] == pytest.approx(OLD_POWER_FAIR_1X, abs=1e-6)
    monkeypatch.setattr(candidates, "_MODE", ("directive",))
    assert candidates.market_fair(_book("85"), DESCS[0])["q"] > 1.6 * OLD_POWER_FAIR_1X


@pytest.mark.parametrize("mid", ["63", "85"])
def test_legacy_mode_keeps_half_dc_on_the_old_path(mid, monkeypatch):
    monkeypatch.setattr(candidates, "_MODE", ("legacy",))
    f = candidates.market_fair(_book(mid), DESCS[0])
    assert f["marginSource"] == "de-vig"
    assert f["q"] == pytest.approx(OLD_POWER_FAIR_1X, abs=1e-6)


def test_full_time_dc_is_sum2_in_both_modes(monkeypatch):
    for mode in ("legacy", "directive"):
        monkeypatch.setattr(candidates, "_MODE", (mode,))
        assert candidates.market_fair(_book("10"), DESCS[0])["q"] == pytest.approx(HAND_FAIR[0], abs=1e-6)


def test_two_way_markets_are_unaffected(monkeypatch):
    monkeypatch.setattr(candidates, "_MODE", ("directive",))
    m = {"id": "11", "outcomes": [{"desc": "Home", "odds": "1.38"}, {"desc": "Away", "odds": "3.10"}]}
    f, g = candidates.market_fair(m, "Home"), candidates.market_fair(m, "Away")
    assert f["marginSource"] == "de-vig" and f["q"] + g["q"] == pytest.approx(1.0, abs=1e-9)


GOLDEN = Path(__file__).resolve().parents[2] / "docs/evidence/golden/2026-10-02/parity_cases.json"


@pytest.mark.skipif(not GOLDEN.exists(), reason="golden parity cases not present")
def test_golden_dc_cases_are_twice_the_proportional_fair():
    """The golden ``dc_1x2`` rows carry ``fairProportional`` (inv_i/sum, sums to 1);
    the sum-2 fair must be exactly 2x it. (The golden ``fair`` field is the TS power
    method normalised to 1 -- the very behaviour this fix replaces on the Python
    side -- so it is deliberately NOT the parity target.)"""
    cases = json.loads(GOLDEN.read_text(encoding="utf-8"))["cases"]
    n = 0
    for c in cases:
        for m in c["markets"]:
            if m.get("key") != "dc_1x2" or not m.get("present"):
                continue
            book = {"id": "10", "outcomes": [{"desc": d, "odds": str(o)} for d, o in zip(DESCS, m["odds"])]}
            for d, prop in zip(DESCS, m["fairProportional"]):
                assert candidates.market_fair(book, d)["q"] == pytest.approx(2 * prop, abs=1e-5)
            n += 1
    assert n > 0
