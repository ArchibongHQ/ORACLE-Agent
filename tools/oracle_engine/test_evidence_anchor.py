"""P2 tests: market anchor + direction-aware C'/X' tally (plan §4.6 P2)."""
from __future__ import annotations

import pytest

from . import anchor, evidence as E


def _rows(venue, pairs):
    return [{"venue": venue, "gf": g, "ga": c} for g, c in pairs]


def la_roche() -> dict:
    """La Roche (1st, 5W3D0L) v Aubagne (16th, 5 scored in 8) — 2026-10-03."""
    return {
        "home": "La Roche", "away": "Aubagne",
        "stats": {
            "standings": {"home": {"played": 8, "points": 18, "gf": 12, "ga": 7, "diff": 5},
                          "away": {"played": 8, "points": 7, "gf": 5, "ga": 9, "diff": -4}},
            "form": {"home": {"last5": "WWDWW"}, "away": {"last5": "LDLLD"}},
            "recentMatchDetails": {
                "home": _rows("home", [(2, 0), (1, 0), (2, 1), (1, 1)]),
                "away": _rows("away", [(0, 2), (0, 1), (1, 1), (0, 2)]),
            },
            "h2h": {"matches": [
                {"home_team": "La Roche", "away_team": "Aubagne", "home_goals": 2, "away_goals": 0},
                {"home_team": "Aubagne", "away_team": "La Roche", "home_goals": 0, "away_goals": 1},
                {"home_team": "La Roche", "away_team": "Aubagne", "home_goals": 1, "away_goals": 1},
            ]},
        },
        "xg": {"home": {"xgf": 1.8, "xga": 0.8, "src": "fotmob"},
               "away": {"xgf": 0.7, "xga": 1.6, "src": "fotmob"}},
    }


def test_la_roche_away_plus_half_has_two_plus_contradictions():
    t = E.score_candidate(la_roche(), E.result_claim("away", "not_lose"))
    assert t["x"] >= 2
    assert E.contradiction_veto(t["c"], t["x"])


def test_la_roche_home_side_is_corroborated_and_not_vetoed():
    t = E.score_candidate(la_roche(), E.result_claim("home", "win"))
    assert E.meets_corroboration("value", t["c"])
    assert t["x"] == 0 and not E.contradiction_veto(t["c"], t["x"])


def test_one_vote_per_block_no_double_counting():
    t = E.score_candidate(la_roche(), E.result_claim("home"))
    assert [b["block"] for b in t["blocks"]] == list(E.BLOCKS)
    assert t["c"] + t["x"] <= len(E.BLOCKS)


def test_green_flag_score_is_set_with_the_tally():
    t = E.score_candidate(la_roche(), E.result_claim("home"))
    assert t["greenFlagScore"] == t["c"] - t["x"] != 0


def test_h2h_unders_do_not_support_an_over():
    ev = {"home": "A", "away": "B", "stats": {"h2h": {"matches": [
        {"home_team": "A", "away_team": "B", "home_goals": 0, "away_goals": 0},
        {"home_team": "B", "away_team": "A", "home_goals": 1, "away_goals": 0},
        {"home_team": "A", "away_team": "B", "home_goals": 0, "away_goals": 1}]}}}
    over = E.score_candidate(ev, E.goals_claim("over", 2.5))
    under = E.score_candidate(ev, E.goals_claim("under", 2.5))
    assert next(b for b in over["blocks"] if b["block"] == "h2h")["vote"] == -1
    assert next(b for b in under["blocks"] if b["block"] == "h2h")["vote"] == 1


def test_h2h_oriented_by_per_meeting_home_team():
    # B won both meetings, once at home once away; positional orientation would
    # credit the "home_goals" column to A in the first row.
    ev = {"home": "A", "away": "B", "stats": {"h2h": {"matches": [
        {"home_team": "B", "away_team": "A", "home_goals": 2, "away_goals": 0},
        {"home_team": "A", "away_team": "B", "home_goals": 0, "away_goals": 1},
        {"home_team": "B", "away_team": "A", "home_goals": 3, "away_goals": 1}]}}}
    t = E.score_candidate(ev, E.result_claim("away"))
    assert next(b for b in t["blocks"] if b["block"] == "h2h")["vote"] == 1


def test_proxy_xg_never_votes():
    ev = {"home": "A", "away": "B",
          "xg": {"home": {"xgf": 2.5, "xga": 0.5, "src": "gismo-proxy-ols"},
                 "away": {"xgf": 0.5, "xga": 2.5, "src": "gismo-proxy-ols"}}}
    t = E.score_candidate(ev, E.result_claim("home"))
    assert next(b for b in t["blocks"] if b["block"] == "xg")["vote"] == 0


def test_thin_samples_are_neutral():
    t = E.score_candidate({"home": "A", "away": "B", "stats": {
        "recentMatchDetails": {"home": _rows("home", [(3, 0)]), "away": _rows("away", [(0, 3)])}}},
        E.result_claim("home"))
    assert t["c"] == 0 and t["x"] == 0


def test_news_votes_on_net_fresh_negative_availability():
    ev = {"home": "A", "away": "B", "newsIntel": {
        "home": [{"category": "injury", "polarity": "negative"}] * 2, "away": []}}
    assert next(b for b in E.score_candidate(ev, E.result_claim("home"))["blocks"]
                if b["block"] == "news")["vote"] == -1


def test_gates_and_rank_helpers():
    assert E.meets_corroboration("value", 2) and not E.meets_corroboration("banker", 2)
    assert E.contradiction_veto(2, 2) and E.contradiction_veto(1, 2) and E.contradiction_veto(0, 1)
    assert not E.contradiction_veto(3, 1)
    assert E.rank_multiplier(3, 1) == pytest.approx(1.10)
    assert E.supported_tier_eligible(5, 0) and not E.supported_tier_eligible(5, 1)


@pytest.mark.parametrize("bad", [("side", "up"), ("btts", "maybe")])
def test_bad_claims_rejected(bad):
    with pytest.raises(ValueError):
        (E.result_claim if bad[0] == "side" else E.btts_claim)(bad[1])


# ---- anchor ------------------------------------------------------------------
def test_model_weight_capped_at_040_and_floor_015():
    assert anchor.model_weight(100, True, 20, "over25") == pytest.approx(0.40)
    assert anchor.model_weight(0, False, 20, "over25") == pytest.approx(0.15)


def test_thin_samples_damp_side_and_totals_families():
    """[Phase 4] Totals are now damped too.

    The old rule exempted goals-SUM families from `sample_damp` on the
    reasoning that a sum is stabler than a difference. That was true of the
    data and false of the model: `min_n` counts recent-match rows, and the SAME
    thin sample feeds both a sum and a difference through the same ensemble.
    Left undamped, a totals leg on 2 games carried a HIGHER model weight than a
    handicap leg on 8. Bands are unchanged (0.4 / 0.6 / 1.0); only the family
    set grew.
    """
    assert anchor.model_weight(100, True, 2, "ah_away") == pytest.approx(0.40 * 0.4)
    assert anchor.model_weight(100, True, 5, "dc_x2") == pytest.approx(0.40 * 0.6)
    # previously the un-damped 0.40
    assert anchor.model_weight(100, True, 2, "over25") == pytest.approx(0.40 * 0.4)
    assert anchor.model_weight(100, True, 5, "under35") == pytest.approx(0.40 * 0.6)
    # n >= 6 is undamped, so a deep-sample totals leg still gets the full weight
    assert anchor.model_weight(100, True, 8, "over25") == pytest.approx(0.40)
    # a family with no separate sample dependency is NOT damped
    assert anchor.is_damped_family("over25") is True
    assert anchor.is_damped_family("ah_away") is True
    assert anchor.is_damped_family("corners_over85") is False


def test_inner_cap_tightens_the_blend_once_the_lambda_base_is_known():
    """[Phase 4] With `lambdaBase == "market"` the price is already inside the
    lambdas, so blending a further 0.40 of model restates the prior. The cap
    drops to 0.25; a stats fallback (the least anchored case) drops to 0.15.

    `lambda_base` is keyword-only and defaults to None, which is the pre-Phase-4
    behaviour — so every caller that has not been threaded yet is unchanged.
    """
    assert anchor.inner_cap("market") == 0.25
    assert anchor.inner_cap("stats") == 0.15
    assert anchor.inner_cap(None) == anchor.MODEL_W_CAP
    assert anchor.inner_cap("nonsense") == anchor.MODEL_W_CAP

    # deep sample, no damping, so the cap is the only thing acting
    assert anchor.model_weight(100, True, 20, "over25", lambda_base="market") == pytest.approx(0.25)
    assert anchor.model_weight(100, True, 20, "over25", lambda_base="stats") == pytest.approx(0.15)
    # an unknown base must not silently fall back to the stricter cap
    assert anchor.model_weight(100, True, 20, "over25", lambda_base="") == pytest.approx(0.40)
    # the inner caps never exceed the owner ceiling
    assert anchor.inner_cap("market") <= anchor.MODEL_W_CAP
    assert anchor.inner_cap("stats") <= anchor.MODEL_W_CAP


def test_blend_never_exceeds_cap_even_if_caller_asks():
    assert anchor.blend(0.5, 0.9, 5.0) == pytest.approx(0.5 * 0.6 + 0.9 * 0.4)
    assert anchor.blend(0.5, 0.9, 0.0) == 0.5
    assert 0.01 <= anchor.blend(0.0, 0.0, 0.3) <= 0.99


def test_lambda_anchor_weight_is_continuous_across_n9_n10():
    assert abs(anchor.lambda_anchor_weight(9) - anchor.lambda_anchor_weight(10)) < 0.02
    assert anchor.lambda_anchor_weight(0) == pytest.approx(0.5)
    assert anchor.lambda_anchor_weight(6) == pytest.approx(0.25)


def test_anchor_lambdas_noop_without_a_full_book():
    assert anchor.anchor_lambdas(1.4, 0.4, None, 8) == (1.4, 0.4, False)
    lh, la, ok = anchor.anchor_lambdas(1.4, 0.4, (1.2, 0.8), 6)
    assert ok and 1.2 < lh < 1.4 and 0.4 < la < 0.8


def test_standings_with_too_few_games_is_neutral():
    ev = la_roche()
    ev["stats"]["standings"]["home"]["played"] = 2
    t = E.score_candidate(ev, E.result_claim("home"))
    assert next(b for b in t["blocks"] if b["block"] == "standings")["vote"] == 0
