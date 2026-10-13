"""WP6: team-corner Overs ship only for non-favorites; favorites take the total line.

Normative-only selection rule (spec §20, ``P.corners.fav_fair_max`` = 0.60):
a home/away team-total corner candidate ships only when that team's 1X2 Shin
fair is below the max (i.e. the backed team is not a strong favorite likely to
lead early and slow down). A favorite-backed team line reroutes to the
fixture's qualifying total-line Over (same line when offered, else nearest);
a favorite with no qualifying total yields no corner leg (reason GAME_STATE,
reported on the record's corners block). A missing 1X2 book means the rule is
na and the team line stands as before. The reference profile has no CORNERS
slip, so it is unaffected.
"""
from __future__ import annotations

from . import corners_slip as CS
from .directive import METHOD_PARAMS

MAXF = 0.60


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


def test_params_carry_fav_fair_max():
    assert METHOD_PARAMS["corners"]["fav_fair_max"] == MAXF


def test_favorite_team_line_reroutes_to_total():
    # Home is a strong favorite (Shin fair ~0.67 >= 0.60); the best candidate by
    # K_c is the home team line (lowest odds), but the slip must take total 8.5.
    mkts = [_mk("Home Team Total Corners", 4.5, 1.40, 2.9),
            _mk("Corners - Over/Under", 8.5, 1.55, 2.5),
            _x12(1.45, 5.2, 5.9)]
    rec = _rec(_ev(mkts))
    qs = [c for c in rec["corners"]["candidates"] if c["qualifies"]]
    assert {c["market_id"] for c in qs} == {"cor_h_o45", "cor_t_o85"}
    assert max(qs, key=CS.k_c)["market_id"] == "cor_h_o45"  # team line wins pre-rule
    assert rec["corners"]["fav_fair_home"] >= MAXF
    legs = CS.build_corners_slip([rec])
    assert len(legs) == 1 and legs[0]["market_id"] == "cor_t_o85"
    assert legs[0]["type_key"] == "Corners - Over/Under Over 8.5"


def test_underdog_team_line_ships():
    # Same corner prices, but the backed home team is the underdog (fair ~0.15).
    mkts = [_mk("Home Team Total Corners", 4.5, 1.40, 2.9),
            _mk("Corners - Over/Under", 8.5, 1.55, 2.5),
            _x12(5.9, 5.2, 1.45)]
    rec = _rec(_ev(mkts))
    assert rec["corners"]["fav_fair_home"] < MAXF
    legs = CS.build_corners_slip([rec])
    assert len(legs) == 1 and legs[0]["market_id"] == "cor_h_o45"


def test_missing_book_passes_through():
    # No 1X2 book at all: rule na, the winning team line stands as before.
    mkts = [_mk("Home Team Total Corners", 4.5, 1.40, 2.9),
            _mk("Corners - Over/Under", 8.5, 1.55, 2.5)]
    rec = _rec(_ev(mkts))
    assert rec["corners"]["fav_fair_home"] is None and rec["corners"]["fav_fair_away"] is None
    legs = CS.build_corners_slip([rec])
    assert len(legs) == 1 and legs[0]["market_id"] == "cor_h_o45"


def test_favorite_without_qualifying_total_yields_game_state():
    # Favorite-backed team line qualifies, but the only total offered fails the
    # odds floor: no leg, reason GAME_STATE reported on the block.
    mkts = [_mk("Home Team Total Corners", 4.5, 1.40, 2.9),
            _mk("Corners - Over/Under", 8.5, 1.10, 5.0),
            _x12(1.45, 5.2, 5.9)]
    rec = _rec(_ev(mkts))
    assert any(c["market_id"] == "cor_h_o45" and c["qualifies"] for c in rec["corners"]["candidates"])
    assert not any(c.get("subject") == "T" and c["qualifies"] for c in rec["corners"]["candidates"])
    assert CS.build_corners_slip([rec]) == []
    assert (rec["corners"].get("team_vs_total") or {}).get("reason") == "GAME_STATE"


def test_verifier_parity():
    from tools.oracle_verify import slips20 as s20
    from tools.oracle_verify.data import market_index

    P = METHOD_PARAMS
    for books, want in (("[fav]", "cor_t_o85"), ("[dog]", "cor_h_o45"), ("[nobook]", "cor_h_o45")):
        if books == "[fav]":
            book = [_x12(1.45, 5.2, 5.9)]
        elif books == "[dog]":
            book = [_x12(5.9, 5.2, 1.45)]
        else:
            book = []
        mkts = ([_mk("Home Team Total Corners", 4.5, 1.40, 2.9),
                 _mk("Corners - Over/Under", 8.5, 1.55, 2.5)] + book)
        ev = _ev(mkts)
        rec = _rec(ev)
        legs_e = CS.build_corners_slip([rec])
        r = {"eventId": ev["eventId"], "ev": ev, "mk": market_index(ev)}
        r["corners"] = s20.score_fixture(r, P, "shin", lambda p: p, None)
        legs_v, _meta = s20.build_slip([r], P)
        assert [x["market_id"] for x in legs_e] == [want]
        assert [(x["eventId"], x["type_key"]) for x in legs_v] == [
            (x["eventId"], x["type_key"]) for x in legs_e]
