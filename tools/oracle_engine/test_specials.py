"""§23.13 (2026-10-18.1, PR D WS9-C): the specials NB pricers.

Engine/verifier parity (D20): every case runs the engine fn and the verifier
mirror on the same inputs and asserts equality, plus hand-computed values.
"""
from __future__ import annotations

import math

import pytest

from tools.oracle_engine import count_slip as C
from tools.oracle_engine import directive_select as SEL
from tools.oracle_engine import directive_slips as DS
from tools.oracle_engine import market_scorer as MS
from tools.oracle_engine import specials as SP
from tools.oracle_verify import specials as VS


def _phi_nb_pmf(k, lam, phi):
    # Independent NB reference: r = lam/(phi-1), p = 1/phi,
    # P(X=k) = C(k+r-1, k) p^r (1-p)^k.
    r, p = lam / (phi - 1), 1 / phi
    return math.exp(math.lgamma(k + r) - math.lgamma(r) - math.lgamma(k + 1)
                    + r * math.log(p) + k * math.log(1 - p))


def test_nb_pmf_matches_reference_and_mirror():
    for lam, phi in ((3.35, 1.3), (9.65, 1.2), (1.75, 1.25)):
        for k in range(0, 12):
            assert SP.nb_pmf(k, lam, phi) == pytest.approx(_phi_nb_pmf(k, lam, phi), abs=1e-12)
            assert VS.nb_pmf(k, lam, phi) == pytest.approx(SP.nb_pmf(k, lam, phi), abs=1e-12)


def test_nb_falls_back_to_poisson_at_phi_one():
    lam = 3.35
    for k in (0, 1, 3, 7):
        pois = math.exp(-lam + k * math.log(lam) - math.lgamma(k + 1))
        assert SP.nb_pmf(k, lam, 1.0) == pytest.approx(pois, abs=1e-12)
        assert VS.nb_pmf(k, lam, 1.0) == pytest.approx(pois, abs=1e-12)


def test_nb_over_under_push_split_and_mirror():
    lam_h, lam_a, phi = 1.75, 1.60, 1.3
    lam = lam_h + lam_a
    over, push = SP.price_count_market("total", 3.5, "over", lam_h, lam_a, phi)
    under, push2 = SP.price_count_market("total", 3.5, "under", lam_h, lam_a, phi)
    assert push == push2 == 0.0  # half line never pushes
    assert over + under == pytest.approx(1.0, abs=1e-12)
    assert over == pytest.approx(1 - sum(SP.nb_pmf(c, lam, phi) for c in range(4)), abs=1e-12)
    vo, vp = VS.price_count_market("total", 3.5, "over", lam_h, lam_a, phi)
    assert (vo, vp) == pytest.approx((over, push))
    # whole line: over + under + push == 1
    over3, push3 = SP.price_count_market("total", 3.0, "over", lam_h, lam_a, phi)
    under3, _ = SP.price_count_market("total", 3.0, "under", lam_h, lam_a, phi)
    assert over3 + under3 + push3 == pytest.approx(1.0, abs=1e-12)
    assert push3 == pytest.approx(SP.nb_pmf(3, lam, phi), abs=1e-12)


def test_count_lambda_shrink_and_mirror():
    # raw = 2.0 * 1.5 / 1.325 = 2.264...; shrink (10*raw + 4*1.325)/14
    got = SP.count_lambda(2.0, 1.5, 1.325, 10)
    assert got == pytest.approx((10 * (2.0 * 1.5 / 1.325) + 4 * 1.325) / 14, abs=1e-12)
    assert VS.count_lambda(2.0, 1.5, 1.325, 10) == pytest.approx(got, abs=1e-12)
    # missing input -> the league mean (posterior IS the prior)
    assert SP.count_lambda(None, 1.5, 1.325, 10) == pytest.approx(1.325)
    assert VS.count_lambda(2.0, None, 1.325, 10) == pytest.approx(1.325)



# ── the shadow count pool (WS9-C/D) ─────────────────────────────────────────
def _mk(name, line, over=1.9, under=1.9):
    ls = f"{line:g}"
    return dict(name=name, specifier=f"total={ls}",
                outcomes=[dict(desc=f"Over {ls}", odds=str(over)),
                          dict(desc=f"Under {ls}", odds=str(under))])


def _vals(**kw):
    base = dict(corners=5.0, cards=2.0, yellow=2.0, red=0.0, offsides=2.0,
                fouls=11.0, shots=13.0, sot=4.0, corners_1h=2.5, cards_1h=1.0)
    base.update(kw)
    return base


def _season(**kw):
    base = dict(corners_avg=6.0, yellow_cards_avg=2.0, red_cards_avg=0.1,
                offsides_avg=2.0, shots_on_target_avg=4.0,
                shots_off_target_avg=5.0, shots_blocked_avg=2.0, matches=10)
    base.update(kw)
    return base


def _ev(markets, *, n=10, home_season=None, away_season=None):
    """A fixture with corner groups + WS9-A recent history + a count book."""
    return dict(
        eventId="sr:match:ws9c", home="H", away="A", league="Test League",
        kickoff_utc="2026-10-18T18:00:00Z",
        stats=dict(
            recentCorners=dict(home=6.0, away=5.0),
            recentCornersAgainst=dict(home=5.0, away=6.0),
            recentGoals=dict(home=dict(n=5), away=dict(n=5)),
            standings=dict(home=dict(played=10), away=dict(played=10)),
            possessionValue=dict(home=home_season or _season(),
                                 away=away_season or _season(yellow_cards_avg=3.0)),
            league=dict(corners_avg=10.0, cards_avg=4.0, offsides_avg=4.0, fouls_avg=22.0,
                        shots_avg=24.0, sot_avg=8.0, yellow_avg=4.0, red_avg=0.4),
            specialsRecent=dict(
                home=dict(n=n, **{"for": _vals(), "against": _vals()}),
                away=dict(n=n, **{"for": _vals(), "against": _vals()})),
        ),
        odds=dict(allMarkets=list(markets)))



def test_whole_line_under_excludes_the_push_mass():
    """A whole-line Under must not count the exact hit as a win.

    ``price_count_market`` (specials) and the count-slip path must agree; the
    first draft's ``1 - over`` counted the push as an Under win.
    """
    lam, phi = 3.3, 1.3
    over, push = C._nb_ou(lam, 3.0, "over", phi)
    under, push_u = C._nb_ou(lam, 3.0, "under", phi)
    assert push_u == push
    assert over + under + push == pytest.approx(1.0, abs=1e-12)
    p_over, p_push = SP.price_count_market("total", 3.0, "over", lam, 0.0, phi)
    p_under, _ = SP.price_count_market("total", 3.0, "under", lam, 0.0, phi)
    assert (over, under, push) == pytest.approx((p_over, p_under, p_push))


def test_count_candidate_ev_is_push_aware():
    """``ev`` = p_win (o-1) - p_loss, with the push refunded (P.pivot)."""
    c = C._assemble("cards_ou_o35", "Bookings - Over/Under", "total=3.5", "Over 3.5",
                    1.9, 0.5, 0.5, {"Season": dict(p_raw=0.6, p_vote=0.6, vote="green")},
                    0.2, 3.0, "over", (0.0, 1.0), None, {}, None)
    assert c["ev"] == pytest.approx(c["p"] * (1.9 - 1) - (1 - c["p"] - 0.2))

    assert SP.phi_for("cards", {"specials_phi": {"cards": {"phi": 1.9, "n": 49}}}) == \
        pytest.approx(1.3)
    assert SP.phi_for("cards", {"specials_phi": {"cards": {"phi": 1.9, "n": 50}}}) == 1.9


def test_league_mean_is_per_team():
    ev = _ev(MARKETS)
    assert C._league_mean(ev, "cards") == pytest.approx(2.0)       # 4.0 per match / 2
    assert C._league_mean(ev, "cards_1h") == pytest.approx(1.0)    # 4.0 per match / 4
    assert C._league_mean(ev, "corners") == pytest.approx(5.0)     # 10.0 per match / 2
    assert C._league_mean(ev, "corners_1h") == pytest.approx(2.5)  # / 4
    assert C._league_mean(ev, "fouls") == pytest.approx(11.0)      # 22.0 per match / 2
    # Close-out WP-3.5: no league key -> not-applicable, never a team-average fallback.
    assert C._league_mean(ev, "corners") == pytest.approx(5.0)
    ev["stats"]["league"].pop("fouls_avg")
    assert C._league_mean(ev, "fouls") is None
    assert "stats.league.fouls_avg" in (C.league_reason(ev, "fouls") or "")


def test_missing_league_baseline_is_not_applicable_not_a_fallback():
    ev = _ev(MARKETS)
    ev["stats"]["league"].pop("offsides_avg")
    blk = C.score_counts(ev, "shin", None, None)
    na = {row["stat"]: row["reason"] for row in blk["not_applicable"]}
    assert "offsides" in na and "stats.league.offsides_avg" in na["offsides"]
    assert not any(c["market_id"].startswith("offsides") for c in blk["candidates"])


def test_stat_groups_use_the_opponents_against_rate():
    ev = _ev(MARKETS,
             home_season=_season(yellow_cards_avg=2.0, red_cards_avg=0.1),
             away_season=_season(yellow_cards_avg=3.0, red_cards_avg=0.0))
    g = C._stat_groups(ev, "cards")["Season"]
    mu = 2.0                                             # league.cards_avg / 2
    assert g["home"] == pytest.approx(SP.count_lambda(2.1, 3.0, mu, 10))
    assert g["away"] == pytest.approx(SP.count_lambda(3.0, 2.1, mu, 10))
    assert g["total"] == pytest.approx(g["home"] + g["away"])


def test_corner_extras_are_unders_only_and_live():
    blk = C.score_counts(_ev(MARKETS), "shin", None, None)
    ids = set(_by_id(blk))
    assert {"cor_t_u85", "cor_h_u45", "cor_1h_t_o45", "cor_1h_t_u45",
            "cor_1h_h_o25", "cor_1h_h_u25"} <= ids
    assert not any(i.startswith(("cor_t_o", "cor_h_o", "cor_a_o")) for i in ids)
    for c in blk["candidates"]:
        assert c["track"] == "live" and c["cls"] == "N"
        assert c["book_as"]["odds"] == c["odds"]
        m = SEL._corner_as_candidate({"eventId": "e1"}, c, True, cls="N")
        assert m["track"] == "live" and m["cls"] == "N"


def test_specials_need_n5_both_sides():
    ids4 = set(_by_id(C.score_counts(_ev(MARKETS, n=4), "shin", None, None)))
    assert not any(i.startswith(("cards", "offsides", "fouls", "shots", "sot", "points"))
                   for i in ids4)
    ids5 = set(_by_id(C.score_counts(_ev(MARKETS, n=5), "shin", None, None)))
    assert {"cards_ou_o35", "cards_ou_u35", "cards_team_h_o15", "offsides_ou_o35",
            "fouls_ou_o215", "shots_ou_o225", "sot_ou_o85"} <= ids5


def test_specials_sample_reads_the_block_the_records_actually_carry():
    """[2026-10-22 owner audit] The slip printed "no qualifying legs today".

    `directive_slips.qualifies("SPECIALS", ...)` read `rec["stats"]["specialsRecent"]`,
    a key no method record has ever carried (0 of 116 on the 2026-10-22 slate), so
    every specials candidate failed a bar it could not reach while 97 live specials
    candidates sat in the pool. The sample the records DO carry is the count
    block's recent window.
    """
    rec = {"corners": {"groups": {"Recent5": {"n_home": 5.0, "n_away": 5.0}}}}
    assert DS.specials_sample(rec) == {"home": 5.0, "away": 5.0, "source": "corners.Recent5"}
    assert DS.specials_sample({"corners": {"groups": {"Recent5": {"n_home": 4.0, "n_away": 5.0}}}})["home"] == 4.0
    legacy = {"stats": {"specialsRecent": {"home": {"n": 7}, "away": {"n": 6}}}}
    assert DS.specials_sample(legacy) == {"home": 7.0, "away": 6.0, "source": "stats.specialsRecent"}
    assert DS.specials_sample({}) == {}
    assert DS.specials_sample({"corners": {"groups": {}}}) == {}


def test_specials_leg_needs_the_sample_and_a_member_market():
    """A live member market with the sample on both sides qualifies; 4 matches does not."""
    rec = {"eventId": "e1", "corners": {"groups": {"Recent5": {"n_home": 5.0, "n_away": 5.0}}}}
    c = {"market_id": "cards_ou_o25", "cat": "Cards", "side": "Over 2.5",
         "type_key": "Cards Over 2.5", "cap_type": "Cards|total=2.5", "odds": 1.9,
         "fair": 0.5, "p": 0.58, "edge": 0.08, "floor_ok": True, "sop_ok": True,
         "direction_ok": True, "ev": 0.05,
         "groups": {"Season": "green", "Recent5": "green"}, "green_groups": ["Season", "Recent5"],
         "opposing_groups": [], "group_share": 1.0, "group_n": {"Recent5": 5.0}}
    assert DS.qualifies("SPECIALS", c, rec) is True
    thin = {"corners": {"groups": {"Recent5": {"n_home": 4.0, "n_away": 5.0}}}}
    assert DS.qualifies("SPECIALS", c, thin) is False
    outside = dict(c, market_id="ou_o25")
    assert DS.qualifies("SPECIALS", outside, rec) is False
    m = list(MARKETS) + [
        dict(name="1st Half - Corner Handicap", specifier="hcp=-0.5",
             outcomes=[dict(desc=MS.hcp_label("home", -0.5), odds="1.9"),
                       dict(desc=MS.hcp_label("away", 0.5), odds="1.9")]),
        dict(name="1st Half - Corner 1X2", specifier="",
             outcomes=[dict(desc="Home", odds="2.1"), dict(desc="Draw", odds="3.4"),
                       dict(desc="Away", odds="2.6")]),
    ]
    ids = set(_by_id(C.score_counts(_ev(m), "shin", None, None)))
    assert {"cor_1h_hcp_m05", "cor_1h_1x2_h", "cor_1h_1x2_a"} <= ids


def test_market_status_longest_prefix_and_live_rollout():
    assert MS.market_is_live("cor_t_o95") and MS.market_track("cor_t_o95") == "live"
    assert MS.market_is_live("ou_o25") and MS.market_track("ou_o25") == "live"
    for mid in ("cor_t_u95", "cor_hcp_m05", "cor_1x2_h", "cor_1h_t_o35", "cards_ou_o25",
                "cards_team_h_o25", "cards_1h_ou_o15", "points_ou_o25", "fouls_ou_o215",
                "shots_ou_o225", "sot_ou_o85", "offsides_ou_o35", "x12_h", "ou_o05"):
        assert MS.market_is_live(mid) is True, mid
        assert MS.market_track(mid) == "live", mid
        assert DS.market_is_live(mid) is True, mid
    # Owner activation 2026-10-21: `count_1x2` prices the count 1X2 books (the
    # `_WS9_SHADOW_ROWS` rungs are gone), so the five families ship live —
    # contract/method_params.json is 98 live / 0 shadow.
    for mid in ("cards_1x2_a", "offsides_1x2_h", "fouls_1x2_a", "shots_1x2_h", "sot_1x2_a"):
        assert MS.market_is_live(mid) is True, mid
        assert MS.market_track(mid) == "live", mid
        assert DS.market_is_live(mid) is True, mid
    assert DS.market_is_live("cor_t_o95") is True and DS.market_is_live("ou_o25") is True


def test_shadow_candidate_cannot_join_the_specials_slip():
    blk = C.score_counts(_ev(MARKETS), "shin", None, None)
    c = next(c for c in blk["candidates"] if c["market_id"].startswith("cards_"))
    ev = _ev(MARKETS)
    rec = {"eventId": ev["eventId"], "ev": ev, "stats": ev["stats"]}
    assert DS.qualifies("SPECIALS", rec, c) is False


MARKETS = [
    _mk("Corners - Over/Under", 8.5), _mk("Home Team Total Corners", 4.5),
    _mk("1st Half Corners - Over/Under", 4.5), _mk("1st Half - Home Team Total Corners", 2.5),
    _mk("Bookings - Over/Under", 3.5), _mk("Home Team Total Bookings", 1.5),
    _mk("Fouls Over/Under", 21.5), _mk("Shots Over/Under", 22.5),
    _mk("Shots on Target Over/Under", 8.5), _mk("Offsides Over/Under", 3.5),
]


def _by_id(blk):
    return {c["market_id"]: c for c in blk["candidates"]}


def test_cards_lambda_referee_blend_and_gate():
    base = SP.count_lambda(2.0, 2.0, 3.4, 10)
    # referee with >= 8 matches blends at 0.35 on the per-team share
    got = SP.cards_lambda(2.0, 2.0, 3.4, 10, referee_rate=4.0, referee_n=10)
    assert got == pytest.approx(0.65 * base + 0.35 * 2.0, abs=1e-12)
    # under the match bar -> team-only
    assert SP.cards_lambda(2.0, 2.0, 3.4, 10, referee_rate=4.0, referee_n=7) == pytest.approx(base)
    assert VS.cards_lambda(None, 2.0, 2.0, 3.4, 10, referee_rate=4.0, referee_n=10) == pytest.approx(got, abs=1e-12)


def test_phi_defaults_from_contract():
    from tools.oracle_engine.directive import METHOD_PARAMS as P
    assert SP.phi_for("cards", None) == pytest.approx(1.3)
    assert SP.phi_for("fouls", None) == pytest.approx(1.15)
    assert VS.phi_for(P, "sot", None) == pytest.approx(1.1)
    assert VS.phi_for(P, "shots", None) == pytest.approx(1.1)
