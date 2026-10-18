"""BTTS-No SOP screen (audit 2026-10-18): the mirror of the BTTS-Yes screen.

Before the fix ``btts_no`` reused the Yes rule, so a 2-2 history passed and a
0-0 history failed. The mirror passes when EITHER side blanks: its
failed-to-score rate >= ``sop.btts.scored_rate_min`` (0.6) AND the opponent's
clean-sheet rate >= ``sop.btts.conceded_rate_min`` (0.6). Engine and verifier
(``tools/oracle_verify/sop.py``) must agree on every case.
"""
from __future__ import annotations

import pytest

from tools.oracle_verify import sop as VS
from tools.oracle_verify.data import load_params

from . import market_sop as MS

P = load_params()


def _ev(home, away, season=False):
    """``home`` / ``away`` = lists of (gf, ga) per recent row, newest first."""
    rm = {"home": [{"gf": f, "ga": a, "venue": "home"} for f, a in home],
          "away": [{"gf": f, "ga": a, "venue": "away"} for f, a in away]}
    st = {"recentMatchDetails": rm}
    if season:   # a D3 block saying both sides always score/concede (Yes-pooling bait)
        blk = {"matches": 10, "failed_to_score_rate": 0.0, "clean_sheet_rate": 0.0}
        st["scoringConceding"] = {"home": {"home": blk}, "away": {"away": blk}}
    return {"stats": st}


CASES = {
    # name: (home rows, away rows, expected ok)
    "all_2_2": ([(2, 2)] * 5, [(2, 2)] * 5, False),
    "all_0_0": ([(0, 0)] * 5, [(0, 0)] * 5, True),
    # home side blanks 3/5 (fts 0.6) and the away side keeps 3/5 clean sheets.
    "home_blank_route": ([(0, 1)] * 3 + [(1, 1)] * 2, [(1, 0)] * 3 + [(2, 1)] * 2, True),
    # home fts 0.6 but the away side concedes in 3/5 (cs 0.4): no blank route.
    "blank_without_clean_sheets": ([(0, 1)] * 3 + [(1, 1)] * 2, [(1, 1)] * 3 + [(1, 0)] * 2, False),
    # away route: away fts 0.8, home cs 0.6.
    "away_blank_route": ([(2, 0)] * 3 + [(1, 1)] * 2, [(0, 2)] * 4 + [(1, 1)], True),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_btts_no_mirror_engine_and_verifier(name):
    home, away, want = CASES[name]
    ev = _ev(home, away)
    e = MS.screen({"market_id": "btts_no"}, ev, None)
    v = VS.screen({"market_id": "btts_no", "fair": 0.5}, ev, P)
    assert e["ok"] is want, e
    assert v["ok"] is want, v
    assert ("BTTS_FORM" in e["reasons"]) == (not want)
    assert ("BTTS_FORM" in v["reasons"]) == (not want)


def test_btts_no_ignores_season_block_like_the_verifier():
    # §23.12 E2 pools the season block into BTTS-Yes / team Over 0.5 only.
    ev = _ev([(0, 0)] * 5, [(0, 0)] * 5, season=True)
    assert MS.screen({"market_id": "btts_no"}, ev, None)["ok"] is True
    assert VS.screen({"market_id": "btts_no", "fair": 0.5}, ev, P)["ok"] is True


def test_btts_no_short_data_is_na():
    ev = _ev([(0, 0)] * 3, [(0, 0)] * 3)
    e = MS.screen({"market_id": "btts_no"}, ev, None)
    assert e["ok"] is True and e["detail"]["verdicts"]["BTTS_FORM"] == "na"
    assert VS.screen({"market_id": "btts_no", "fair": 0.5}, ev, P)["ok"] is True


def test_btts_yes_unchanged():
    assert MS.screen({"market_id": "btts_yes"}, _ev([(2, 2)] * 5, [(2, 2)] * 5), None)["detail"][
        "verdicts"]["BTTS_FORM"] == "pass"
    assert MS.screen({"market_id": "btts_yes"}, _ev([(0, 0)] * 5, [(0, 0)] * 5), None)["detail"][
        "verdicts"]["BTTS_FORM"] == "fail"


@pytest.mark.parametrize("mid", ["cor_1h_t_u95", "points_ou_o45"])
def test_specials_prefixes_match_between_engine_and_verifier(mid):
    # Both sides gate cor_1h / points_ on specialsRecent.n (short here -> na, never a fail).
    ev = _ev([(1, 1)] * 5, [(1, 1)] * 5)
    e = MS.screen({"market_id": mid}, ev, None)
    v = VS.screen({"market_id": mid, "fair": 0.5}, ev, P)
    assert e["detail"].get("specials_short") is True
    assert v["detail"].get("na") == "specials_short"
    assert e["ok"] is True and v["ok"] is True
