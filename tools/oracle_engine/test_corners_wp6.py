"""WP6 -> 2026-10-15.1 (plan §6.4, §23): the corner game-state flag.

Spec §20.8 / §23 (``P.corners.fav_fair_max`` = 0.60): a home/away team-total corner candidate is
ineligible (``game_state_ok`` False, reason GAME_STATE) when that team's 1X2 Shin fair is at or above
the max (a strong favourite leads early and slows the game down). Total lines are always ok; a missing
1X2 book is na (ok). The old "favourite reroutes to the total line" slip builder belonged to the retired
CORNERS slip (2026-10-14.2) and is not asserted here: in the seven-slip method the flag only removes the
team line, and the fixture's total line then wins on ``K_c`` (no odds term, plan A3). Corner Overs are
priced with the negative binomial (B10), so these fixtures assert the flag on every candidate rather than
on which rows happen to clear the green-group bar.
"""
from __future__ import annotations

import pytest

from . import corners_slip as CS
from .directive import METHOD_PARAMS

MAXF = 0.60
CSP = METHOD_PARAMS["corners"]["slip"]


def _mk(name, line, over, under):
    ls = f"{line:g}"
    return dict(name=name, specifier=f"total={ls}",
                outcomes=[dict(desc=f"Over {ls}", odds=str(over)), dict(desc=f"Under {ls}", odds=str(under))])


def _x12(h, d, a):
    return dict(name="1X2", specifier="",
                outcomes=[dict(desc="Home", odds=str(h)), dict(desc="Draw", odds=str(d)),
                          dict(desc="Away", odds=str(a))])


def _ev(markets):
    # Corners-rich: both groups (lh, la) = (6, 5), E = 11 >= 10.
    st = dict(recentCorners=dict(home=6.0, away=5.0), recentCornersAgainst=dict(home=5.0, away=6.0),
               recentGoals=dict(home=dict(n=5), away=dict(n=5)),
               possessionValue=dict(home=dict(corners_avg=6.0), away=dict(corners_avg=5.0)),
               standings=dict(home=dict(played=8), away=dict(played=8)))
    return dict(eventId="sr:match:wp6", home="Fav FC", away="Dog FC", stats=st,
                kickoff_utc="2026-10-09T18:00:00Z", odds=dict(allMarkets=list(markets)))


def _rec(ev):
    blk = CS.score_corners(ev, "shin", None, None)
    return dict(eventId=ev["eventId"], kickoff_utc=ev.get("kickoff_utc"), corners=blk)


FAV = (1.45, 5.2, 5.9)      # home Shin fair ~0.67 >= MAXF
DOG = (5.9, 5.2, 1.45)      # home fair ~0.15


def _by_id(rec):
    return {c["market_id"]: c for c in rec["corners"]["candidates"]}


def test_params_carry_fav_fair_max():
    assert METHOD_PARAMS["corners"]["fav_fair_max"] == MAXF


def test_favorite_team_line_is_flagged_game_state():
    mkts = [_mk("Home Team Total Corners", 4.5, 1.40, 2.9),
            _mk("Away Team Total Corners", 3.5, 1.50, 2.6),
            _mk("Corners - Over/Under", 8.5, 1.55, 2.5), _x12(*FAV)]
    rec = _rec(_ev(mkts))
    c = _by_id(rec)
    assert rec["corners"]["fav_fair_home"] >= MAXF
    assert c["cor_h_o45"]["game_state_ok"] is False and c["cor_h_o45"]["game_state_reason"] == CS.GAME_STATE
    assert c["cor_t_o85"]["game_state_ok"] is True and c["cor_t_o85"]["game_state_reason"] is None
    assert c["cor_a_o35"]["game_state_ok"] is True            # the underdog's own line is fine


def test_underdog_team_line_is_ok_and_away_favorite_flags_away():
    mkts = [_mk("Home Team Total Corners", 4.5, 1.40, 2.9),
            _mk("Away Team Total Corners", 3.5, 1.50, 2.6), _x12(*DOG)]
    rec = _rec(_ev(mkts))
    c = _by_id(rec)
    assert rec["corners"]["fav_fair_home"] < MAXF
    assert c["cor_h_o45"]["game_state_ok"] is True
    assert rec["corners"]["fav_fair_away"] >= MAXF
    assert c["cor_a_o35"]["game_state_ok"] is False


def test_missing_book_passes_through():
    # No 1X2 book at all: the rule is na and the team line stands.
    mkts = [_mk("Home Team Total Corners", 4.5, 1.40, 2.9), _mk("Corners - Over/Under", 8.5, 1.55, 2.5)]
    rec = _rec(_ev(mkts))
    assert rec["corners"]["fav_fair_home"] is None and rec["corners"]["fav_fair_away"] is None
    assert all(c["game_state_ok"] is True for c in rec["corners"]["candidates"])


def test_every_corner_candidate_carries_the_live_pool_fields():
    rec = _rec(_ev([_mk("Home Team Total Corners", 4.5, 1.40, 2.9), _mk("Corners - Over/Under", 8.5, 1.55, 2.5),
                    _x12(*FAV)]))
    assert rec["corners"]["candidates"]
    for c in rec["corners"]["candidates"]:
        for k in ("floor_ok", "sop_ok", "sop_reasons", "sop_detail", "direction_ok", "game_state_ok", "analyst",
                  "ev_gate_applies", "push", "cls"):
            assert k in c, (c["market_id"], k)
        assert c["floor_ok"] is True and c["direction_ok"] is True and c["cls"] == "C"


def test_k_c_has_no_odds_term():
    base = dict(green_groups=["Recent5", "SeasonTable"], group_share=1.0, g=0.05, p_vote=0.6)
    assert CS.k_c(dict(base, odds=1.3)) == CS.k_c(dict(base, odds=3.0))
    assert CS.k_c(dict(base, g=0.08)) > CS.k_c(dict(base, g=0.05, odds=1.1))     # bigger edge beats lower odds


def test_corner_phi_parity_with_the_verifier():
    """[2026-10-23 owner ruling: one shared core] The engine's `corner_phi` and
    the verifier's `slips20.corner_phi` are two implementations of one rule, and
    the rule is the only thing standing between them: the engine used to read
    `contract/method_state.json` off disk by itself while the verifier took the
    state as an argument, so the same fixture priced 0.033 apart when one side
    was handed `None`. This test pins the rule against the verifier for every
    state shape the contract allows, so a future edit to either side fails here
    instead of on a board.
    """
    from tools.oracle_verify import slips20 as s20

    P = METHOD_PARAMS
    cases = [None, {},
             {"corners_var_ratio": {"phi": 1.45, "n": 199}},   # below the fit floor
             {"corners_var_ratio": {"phi": 1.45, "n": 200}},   # at the fit floor
             {"corners_var_ratio": {"phi": 9.0, "n": 500}},    # clamped high
             {"corners_var_ratio": {"phi": 0.4, "n": 500}},    # clamped low
             {"corners_var_ratio": {"phi": 1.541213, "n": 246}}]
    for state in cases:
        mine, theirs = CS.corner_phi(state), s20.corner_phi(P, state)
        assert mine == pytest.approx(theirs, abs=1e-12), state
    assert CS.corner_phi(None) == CSP["var_ratio"] == 1.2
    assert CS.phi_source(None) == "default"
    assert CS.phi_source(cases[-1]) == "fit"


def test_score_corners_prices_the_state_it_is_given_not_the_file_on_disk():
    """The regression: `contract/method_state.json` carries a fitted phi
    (1.541213, n=246), so a state-less call used to price at 1.541213 while the
    verifier priced at 1.2. A run's numbers must not depend on a file nobody
    handed it — the fit arrives through `method_state` only."""
    ev = _ev([_mk("Home Team Total Corners", 4.5, 1.40, 2.9),
              _mk("Away Team Total Corners", 3.5, 1.50, 2.6),
              _mk("Corners - Over/Under", 8.5, 1.55, 2.5)])
    without = CS.score_corners(ev, "shin", None, None)
    assert without["phi"] == CSP["var_ratio"] == 1.2 and without["phi_source"] == "default"
    st = {"corners_var_ratio": {"phi": 1.541213, "n": 246}}
    with_fit = CS.score_corners(ev, "shin", None, None, method_state=st)
    assert with_fit["phi"] == pytest.approx(1.541213) and with_fit["phi_source"] == "fit"
    a = {c["market_id"]: c["p_raw"] for c in without["candidates"]}
    b = {c["market_id"]: c["p_raw"] for c in with_fit["candidates"]}
    assert a and set(a) == set(b) and all(a[k] != b[k] for k in a)   # phi reaches the price


def test_verifier_parity():
    from tools.oracle_verify import slips20 as s20
    from tools.oracle_verify.data import market_index

    P = METHOD_PARAMS
    for book in ([_x12(*FAV)], [_x12(*DOG)], []):
        mkts = [_mk("Home Team Total Corners", 4.5, 1.40, 2.9),
                _mk("Away Team Total Corners", 3.5, 1.50, 2.6),
                _mk("Corners - Over/Under", 8.5, 1.55, 2.5)] + book
        ev = _ev(mkts)
        rec = _rec(ev)
        r = {"eventId": ev["eventId"], "ev": ev, "mk": market_index(ev)}
        blk = s20.score_fixture(r, P, "shin", lambda p: p, None, seven=True)
        mine, theirs = _by_id(rec), {c["market_id"]: c for c in blk["candidates"]}
        assert mine and set(mine) == set(theirs)
        for mid, c in mine.items():
            v = theirs[mid]
            assert c["game_state_ok"] == v["game_state_ok"], mid
            assert c["qualifies"] == v["qualifies"] and c["why_not"] == v["why_not"], mid
            assert abs(c["p_raw"] - v["p_raw"]) < 1e-9 and abs(c["g"] - v["g"]) < 1e-9, mid
