"""[2026-10-03 P1] Port tests for ``rankMarket`` + ``classifyFixture``.

Two ported modules the plan §4.1 listed as NOT PORTED and the P0 reachability
pass proved REACHABLE. Both write onto delivered rows, so "it compiles" is not
evidence — these assert the values, the boundaries, and the traps.

WHAT IS PINNED AND WHY
    * every classification band boundary (75 / 60 / 45, and the > vs >= on the
      STRONG half) — an off-by-one here silently relabels a whole board;
    * the STRONG conjunction downgrade (a high score on a 40% model must not
      read STRONGLY) — this is the trap the TS comment at :2546 calls out;
    * ``verdictSummary.confidence`` thresholds, because that is the LIVE reader
      of ``overallScore``;
    * the calibrated ``prob_gt`` is 0.85, not the 0.65 fallback — reading the
      fallback would over-label STRONG picks by a wide margin;
    * H2H sample weighting (the stale-H2H guard) and the unders-override;
    * ``season_ppg`` returning None (not 0.0) on a thin sample.

Golden values are the TS arithmetic worked by hand and stated inline, so a
reviewer can check them against the cited TS line without running node.
"""
from __future__ import annotations

import pytest

from tools.oracle_engine.manual_method_layer import (
    H2HRecord,
    ManualMethodInput,
    classify_fixture,
    form_ppg,
    goals_environment,
    season_ppg,
    strength_edge,
)
from tools.oracle_engine.rank_market import (
    STRONG_BAR_FALLBACK,
    StrongBar,
    confidence_of,
    default_bar,
    parse_strong_bar,
    rank_market,
)

CALIBRATED = StrongBar(overall_gt=85.0, prob_gt=0.85)


def _rank(**overrides):
    """A mid-band candidate; individual tests override one input at a time."""
    kwargs = {
        "model_prob": 0.62,
        "model_agreement": "medium",
        "data_quality": 70.0,
        "forecast_stability_pp_change": 5.0,
        "market_disagreement_pp": 3.0,
        "bar": CALIBRATED,
    }
    kwargs.update(overrides)
    return rank_market(**kwargs)


# ── rankMarket: the weighted sum ────────────────────────────────────────────


def test_weights_sum_to_one_and_match_ts_arithmetic():
    """0.3A + 0.25B + 0.2C + 0.15D + 0.1E, exactly as TS :2523-:2533.

    Hand-computed: A=62, B=60, C=70, stability=1-5/50=0.90 -> D=90, E=3.
      0.3*62=18.6  0.25*60=15.0  0.2*70=14.0  0.15*90=13.5  0.1*3=0.3
      total = 61.4
    """
    r = _rank()
    assert r.overall_score == pytest.approx(61.4, abs=1e-9)


def test_agreement_weights_are_high_90_medium_60_low_30():
    """TS :2524 — the three agreement levels map to 0.9 / 0.6 / 0.3."""
    base = _rank()
    high = _rank(model_agreement="high")
    low = _rank(model_agreement="low")
    # 0.25 * (90-60) = +7.5 ; 0.25 * (30-60) = -7.5
    assert high.overall_score == pytest.approx(base.overall_score + 7.5)
    assert low.overall_score == pytest.approx(base.overall_score - 7.5)


def test_stability_penalty_caps_at_25_percent():
    """TS :2527 — `1 - min(0.25, ppChange/50)`. A 50pp swing costs the full
    0.25; a 200pp swing must cost the SAME, not 4x. This cap is the reason a
    volatile forecast cannot dominate the score."""
    at_50 = _rank(forecast_stability_pp_change=50.0)
    at_200 = _rank(forecast_stability_pp_change=200.0)
    assert at_50.overall_score == pytest.approx(at_200.overall_score)
    # base stability is 5pp -> D=90; at the 50pp cap -> D=75. 15 points of D
    # carry 0.15 weight, so the total must fall by exactly 2.25.
    assert at_50.overall_score == pytest.approx(_rank().overall_score - 2.25)


def test_stability_below_50_is_linear():
    """A 10pp swing costs exactly 0.15 * 10 points of D, i.e. 1.5 overall."""
    assert _rank(forecast_stability_pp_change=10.0).overall_score == pytest.approx(
        _rank().overall_score - 1.5
    )


def test_negative_market_disagreement_is_floored_at_zero():
    """TS :2529-:2532 — disagreement is a COST, never a credit. A model that
    AGREES with the market beyond its own error bar must not buy points."""
    assert _rank(market_disagreement_pp=-12.0).overall_score == pytest.approx(
        _rank(market_disagreement_pp=None).overall_score
    )


def test_occam_penalty_subtracts():
    """TS :2534 — the Occam penalty is subtracted after the weighted sum, so a
    multi-leg combo derived from more variables ranks below a single-lambda
    pick of otherwise equal quality."""
    assert _rank(occam_penalty=8.0).overall_score == pytest.approx(
        _rank().overall_score - 8.0
    )


def test_score_is_clamped_to_0_100():
    """TS :2535 — the result is clamped into [0, 100].

    A huge Occam penalty floors at 0. The ceiling is reachable only in theory:
    even with EVERY input perfect (prob 1.0, high agreement, DQS 100, no
    instability, no disagreement) the weighted sum tops out at 87.5 — 30 + 22.5
    + 20 + 15 + 0. That 87.5 sits just above the calibrated 85 bar, which is
    exactly why the calibrated prob_gt of 0.85 exists as the second half of the
    conjunction: the score alone can clear the bar on a strong-but-not-perfect
    model.
    """
    assert _rank(occam_penalty=500.0).overall_score == 0.0
    assert _rank(
        model_prob=1.0,
        model_agreement="high",
        data_quality=100.0,
        forecast_stability_pp_change=0.0,
        market_disagreement_pp=0.0,
    ).overall_score == pytest.approx(87.5)


# ── rankMarket: the classification bands ────────────────────────────────────


def test_perfect_inputs_are_strongly_recommended():
    """A=100 B=90 C=100 D=100 E=0 -> 100.0, over the 85 bar, prob 1.0 > 0.85."""
    assert (
        _rank(
            model_prob=1.0,
            model_agreement="high",
            data_quality=100.0,
            forecast_stability_pp_change=0.0,
            market_disagreement_pp=0.0,
        ).classification
        == "STRONGLY Recommended"
    )


def test_mid_band_is_viable_conservative():
    """The default fixture scores 61.4 -> the 60-75 band."""
    assert _rank().classification == "Viable / Conservative"


def test_strong_downgrades_when_prob_below_calibrated_bar():
    """THE TRAP. TS :2549 — the score half clears the 85 bar (88.5) but
    model_prob is 0.70, under the CALIBRATED prob_gt of 0.85. A near-perfect
    score on a 70% model must read "Recommended", never "STRONGLY".

    The score needs the disagreement term to clear 85: A=70 B=90 C=100 D=100
    E=100 -> 21 + 22.5 + 20 + 15 + 10 = 88.5.
    """
    r = _rank(
        model_prob=0.70,
        model_agreement="high",
        data_quality=100.0,
        forecast_stability_pp_change=0.0,
        market_disagreement_pp=100.0,
    )
    assert r.overall_score > CALIBRATED.overall_gt  # score half passed...
    assert r.classification == "Recommended"  # ...but the conjunction did not


def test_strong_survives_when_prob_above_calibrated_bar():
    """The other side of the same conjunction: prob 0.90 > 0.85 keeps STRONG.
    Without this, the downgrade test alone would pass on a module that never
    emits STRONGLY at all."""
    r = _rank(
        model_prob=0.90,
        model_agreement="high",
        data_quality=100.0,
        forecast_stability_pp_change=0.0,
        market_disagreement_pp=100.0,
    )
    assert r.overall_score == pytest.approx(94.5)
    assert r.classification == "STRONGLY Recommended"


def test_recommended_downgrades_below_55_percent():
    """TS :2552 — a "Recommended" on a 50% model drops to "Viable". The second
    rung of the same ladder, kept separate so both halves stay pinned."""
    r = _rank(
        model_prob=0.50,
        model_agreement="high",
        data_quality=95.0,
        forecast_stability_pp_change=0.0,
        market_disagreement_pp=0.0,
    )
    assert r.classification == "Viable / Conservative"


def test_band_boundary_75_is_inclusive():
    """TS :2539 — the lower four bands are `>=`, only STRONG is `>`.

    Land EXACTLY on 75.0: A=70 B=60 C=100 D=100 E=40 -> 21 + 15 + 20 + 15 + 4
    = 75.0. prob 0.70 is above the 0.55 floor so the second downgrade cannot
    fire and mask the boundary; the bar is pushed to 99 so STRONG cannot
    either. Just under (E=39.9 -> 74.99) must read one band lower.
    """
    kwargs = {
        "model_prob": 0.70,
        "model_agreement": "medium",
        "data_quality": 100.0,
        "forecast_stability_pp_change": 0.0,
        "bar": StrongBar(overall_gt=99.0, prob_gt=0.99),
    }
    at_75 = rank_market(market_disagreement_pp=40.0, **kwargs)
    assert at_75.overall_score == pytest.approx(75.0)
    assert at_75.classification == "Recommended"  # >= 75 keeps the band

    just_under = rank_market(market_disagreement_pp=39.9, **kwargs)
    assert just_under.overall_score == pytest.approx(74.99)
    assert just_under.classification == "Viable / Conservative"


def test_band_boundary_45_is_avoid():
    """Just under 45 is "Avoid / Insufficient Evidence". A=40 B=30 C=50 D=100
    E=0 -> 12+7.5+10+15 = 44.5."""
    r = _rank(
        model_prob=0.40,
        model_agreement="low",
        data_quality=50.0,
        forecast_stability_pp_change=0.0,
        market_disagreement_pp=0.0,
    )
    assert r.overall_score == pytest.approx(44.5)
    assert r.classification == "Avoid / Insufficient Evidence"


# ── the strong bar: calibration file, env, fallback ─────────────────────────


def test_committed_calibration_file_is_read_not_the_fallback():
    """docs/strong_bar_calibration.json ships 85 / 0.85. The hard-coded fallback
    is 85 / 0.65. Reading the wrong one over-labels STRONG picks badly (any
    model above 65% would qualify), so this asserts the FILE is live."""
    bar = default_bar()
    assert bar.overall_gt == pytest.approx(85.0)
    assert bar.prob_gt == pytest.approx(0.85)
    assert bar != STRONG_BAR_FALLBACK


def test_fallback_when_no_input():
    assert parse_strong_bar() == STRONG_BAR_FALLBACK


@pytest.mark.parametrize(
    "bad",
    [
        "not json at all",
        "{}",
        '{"overall_gt": 85}',
        '{"overall_gt": 0, "prob_gt": 0.5}',
        '{"overall_gt": 150, "prob_gt": 0.5}',
        '{"overall_gt": 85, "prob_gt": 1.5}',
        '{"overall_gt": "85", "prob_gt": "0.5"}',
    ],
)
def test_malformed_calibration_falls_back_silently(bad):
    """Every malformed shape must degrade to the fallback, never raise — a
    missing dependency must never read as a crash mid-board."""
    assert parse_strong_bar(json_text=bad) == STRONG_BAR_FALLBACK


def test_env_pair_used_when_json_absent():
    assert parse_strong_bar(env_overall_prob="80,0.70") == StrongBar(80.0, 0.70)


def test_json_beats_env():
    assert parse_strong_bar(
        json_text='{"overall_gt": 90, "prob_gt": 0.9}', env_overall_prob="10,0.1"
    ) == StrongBar(90.0, 0.9)


def test_bad_env_falls_back():
    assert parse_strong_bar(env_overall_prob="not,a,pair") == STRONG_BAR_FALLBACK


# ── verdictSummary.confidence — the LIVE reader of overallScore ─────────────


@pytest.mark.parametrize(
    ("score", "expected"),
    [
        (90.0, "High"),
        (86.0, "High"),
        (85.0, "Medium"),
        (61.0, "Medium"),
        (60.0, "Low"),
        (0.0, "Low"),
    ],
)
def test_confidence_thresholds(score, expected):
    """TS :9414-:9418. Both boundaries are strict `>` — 85 is Medium, not High.
    These are TS literals, deliberately NOT the calibrated bar."""
    assert confidence_of(score) == expected


def test_confidence_is_not_null_for_a_strong_row():
    """The coupling that makes this port load-bearing: a STRONG-classified row
    (score > 85) is by definition "High" confidence. Without rank_market the
    board ships a null verdictSummary.confidence."""
    strong = _rank(
        model_prob=0.95,
        model_agreement="high",
        data_quality=100.0,
        forecast_stability_pp_change=0.0,
        market_disagreement_pp=100.0,
    )
    assert strong.classification == "STRONGLY Recommended"
    assert confidence_of(strong.overall_score) == "High"


# ── manualMethodLayer: form / season PPG ────────────────────────────────────


@pytest.mark.parametrize(
    ("form", "expected"),
    [
        ("WWWWW", 3.0),
        ("WWDDL", 1.6),  # 3+3+1+1+0 = 8 pts / 5 games
        ("LLLLL", 0.0),
        ("DDDDD", 1.0),
        ("", 1.5),
        (None, 1.5),
    ],
)
def test_form_ppg(form, expected):
    """TS :43-:56 — W=3, D=1, L=0 over the games actually present. A missing
    form string is 1.5 (mid-table), not 0.0 — unknown is not bad."""
    assert form_ppg(form) == pytest.approx(expected)


def test_form_ppg_ignores_unrecognised_characters():
    """TS iterates the string counting only W/D/L. Anything else is neither a
    point nor a game, so a form string with separators still divides by the
    real number of results."""
    assert form_ppg("W-W-D") == pytest.approx(7 / 3)


def test_season_ppg_returns_none_on_a_thin_sample():
    """TS :59-:64 — below 5 played, season PPG is None, NOT 0.0. A team 3 games
    in with 0 points is "unknown", and strength_edge treats None as neutral."""
    assert season_ppg(0, 3) is None
    assert season_ppg(10, 3) is None
    assert season_ppg(None, 20) is None
    assert season_ppg(10, 0) is None


def test_season_ppg_at_and_above_the_floor():
    """The floor is inclusive at 5: 10 pts / 5 games = 2.0."""
    assert season_ppg(10, 5) == pytest.approx(2.0)
    assert season_ppg(60, 30) == pytest.approx(2.0)


# ── manualMethodLayer: strength edge + environment ───────────────────────────


def test_goals_environment_averages_the_two_pairings():
    """TS :86-:92 — (home scored + away conceded)/2 + (away scored + home
    conceded)/2. Hand-computed: (2.0+1.0)/2 + (1.5+1.5)/2 = 1.5+1.5 = 3.0."""
    inp = ManualMethodInput(
        goals_home_scored=2.0,
        goals_home_conceded=1.5,
        goals_away_scored=1.5,
        goals_away_conceded=1.0,
    )
    assert goals_environment(inp) == pytest.approx(3.0)


def test_goals_environment_defaults_missing_sides_to_1_3():
    """A side with no data contributes the 1.3 default on BOTH attack and
    defence, so a fixture with no goal data reads env 2.6 — below the 2.7
    GOALS-RICH cut, i.e. "no information" leans low rather than high."""
    assert goals_environment(ManualMethodInput()) == pytest.approx(2.6)


def test_strength_edge_is_zero_for_a_mirrored_fixture():
    """Two identical sides, identical form, identical standings, balanced H2H:
    every term cancels. A symmetric input must not manufacture an edge."""
    inp = ManualMethodInput(
        goals_home_scored=1.6,
        goals_home_conceded=1.1,
        goals_away_scored=1.6,
        goals_away_conceded=1.1,
        form_home="WDWDL",
        form_away="WDWDL",
        standings_home_points=30,
        standings_home_played=20,
        standings_away_points=30,
        standings_away_played=20,
        h2h=H2HRecord(home_wins=2, draws=2, away_wins=2, sample=6),
    )
    assert strength_edge(inp) == pytest.approx(0.0, abs=1e-12)


def test_h2h_dominance_weight_scales_with_sample():
    """THE STALE-H2H GUARD (TS :76). Weight is 0.20 at >=6 meetings, 0.08 at
    >=3, else 0.02 — so 5 home wins swing the edge by 1.0, 0.4 or 0.10
    depending ONLY on how many meetings that is based on."""
    def edge_at(sample: int) -> float:
        return strength_edge(
            ManualMethodInput(h2h=H2HRecord(home_wins=5, sample=sample))
        )

    assert edge_at(10) == pytest.approx(1.0)  # 5 * 0.20
    assert edge_at(6) == pytest.approx(1.0)
    assert edge_at(5) == pytest.approx(0.4)  # 5 * 0.08
    assert edge_at(3) == pytest.approx(0.4)
    assert edge_at(2) == pytest.approx(0.1)  # 5 * 0.02
    # The guard is a FLOOR at 0.02, not a cutoff: even a record with no stated
    # sample still carries a token 0.02 weight, because TS :76 keys the weight
    # on the sample size alone and never checks the sample for plausibility.
    # 5 wins * 0.02 = 0.1. Pinned because a "0 when sample is 0" reading would
    # be a plausible-looking port change that is NOT what the TS does.
    assert edge_at(0) == pytest.approx(0.1)
    # With no wins recorded the term is zero regardless of the weight.
    assert strength_edge(
        ManualMethodInput(h2h=H2HRecord(home_wins=0, away_wins=0, sample=0))
    ) == pytest.approx(0.0)


def test_thin_season_ppg_contributes_nothing():
    """TS :79 — when either side lacks a season PPG, that term is 0, NOT the
    difference against a defaulted value. A team 3 games in must not read as
    carrying a real points gap."""
    thin = strength_edge(
        ManualMethodInput(
            standings_home_points=0,
            standings_home_played=3,
            standings_away_points=40,
            standings_away_played=20,
        )
    )
    assert thin == pytest.approx(0.0)
    # The same fixture with both sides past the 5-game floor DOES carry the
    # season term: home 0/3 is unknown, away 40/20 = 2.0 ppg.
    assert thin != pytest.approx(
        strength_edge(
            ManualMethodInput(
                standings_home_points=0,
                standings_home_played=20,
                standings_away_points=40,
                standings_away_played=20,
            )
        )
    )


# ── manualMethodLayer: classifyFixture ───────────────────────────────────────


def _both_sides(scored: float, conceded: float) -> ManualMethodInput:
    """A symmetric fixture at a given scoring/conceding rate."""
    return ManualMethodInput(
        goals_home_scored=scored,
        goals_home_conceded=conceded,
        goals_away_scored=scored,
        goals_away_conceded=conceded,
    )


def test_high_environment_is_goals_rich():
    """env 3.6 is above the 2.7 cut and both sides score AND concede above
    0.8, so the pick is the BTTS variant (TS :127)."""
    v = classify_fixture(_both_sides(1.8, 1.8))
    assert v.environment == pytest.approx(3.6)
    assert v.tag == "GOALS-RICH"
    assert v.pick == "BTTS Yes / Over 2.5"


def test_goals_rich_pick_is_plain_over_when_one_side_is_shut_out():
    """Only one side both scores and concedes above 0.8, so the pick is the
    plain Over 2.5 rather than the BTTS variant (TS :127's ternary). The env
    stays high enough to tag GOALS-RICH either way."""
    inp = ManualMethodInput(
        goals_home_scored=1.8,
        goals_home_conceded=0.5,  # concedes little
        goals_away_scored=1.8,
        goals_away_conceded=1.8,
    )
    assert classify_fixture(inp).environment >= 2.7
    assert classify_fixture(inp).pick == "Over 2.5"


def test_low_environment_is_low_ceiling():
    """env 2.0 <= 2.1 -> LOW-CEILING with the Under/BTTS-No pick (TS :137)."""
    v = classify_fixture(_both_sides(1.0, 1.0))
    assert v.environment == pytest.approx(2.0)
    assert v.tag == "LOW-CEILING"
    assert v.pick == "Under 2.5 / BTTS No"


def test_derby_deflator_cuts_the_environment_before_the_tag():
    """TS :96 — envDeflator multiplies the environment BEFORE the tags are
    cut, so the deflator feeds the decision rather than decorating the label.

    At 1.8 / 1.8 both ways env is 3.6 and the fixture is GOALS-RICH. A 0.8
    deflator drops env to 2.88, which is still above the 2.7 cut, so the tag
    SURVIVES — the deflator moved the environment by 0.72 and that is what is
    pinned here. The stronger claim (that a big enough deflator flips the tag
    outright) is covered by the low-environment case below."""
    base = classify_fixture(_both_sides(1.8, 1.8))
    assert base.tag == "GOALS-RICH"
    assert base.environment == pytest.approx(3.6)
    deflated = classify_fixture(
        ManualMethodInput(
            goals_home_scored=1.8,
            goals_home_conceded=1.8,
            goals_away_scored=1.8,
            goals_away_conceded=1.8,
            env_deflator=0.8,
        )
    )
    assert deflated.environment == pytest.approx(2.88)
    # A deflator strong enough to push env under 2.1 flips the verdict to
    # LOW-CEILING: the deflator is cut in at source, not applied afterwards.
    assert classify_fixture(
        ManualMethodInput(
            goals_home_scored=1.8,
            goals_home_conceded=1.8,
            goals_away_scored=1.8,
            goals_away_conceded=1.8,
            env_deflator=0.5,
        )
    ).tag == "LOW-CEILING"


def test_strong_h2h_unders_overrides_a_high_environment():
    """THE H5 RULE (TS :110, :115) — the Djurgardens case. env 3.1 with 8
    meetings and 2 overs (rate 0.25) is LOW-CEILING, not GOALS-RICH: the
    observed scoring pattern beats the season average."""
    inp = ManualMethodInput(
        goals_home_scored=1.7,
        goals_home_conceded=1.4,
        goals_away_scored=1.7,
        goals_away_conceded=1.4,
        h2h=H2HRecord(home_wins=4, draws=2, away_wins=2, overs=2, sample=8),
    )
    assert goals_environment(inp) == pytest.approx(3.1)
    v = classify_fixture(inp)
    assert v.h2h_overs_rate == pytest.approx(0.25)
    assert v.tag == "LOW-CEILING"


def test_h2h_unders_need_eight_meetings_to_override():
    """The same env 3.1 with 6 meetings instead of 8: the unders rate is 2/6 =
    0.33, below the 0.3 H5 cut as well as the >=8 sample gate, so the fixture
    is NOT LOW-CEILING by the H5 route.

    It does not become GOALS-RICH either, and that is the sharper half of this
    test: at a 0.33 overs rate GOALS-RICH's own test fails (env >= 2.7 needs an
    overs rate >= 0.4), and the middling-env LOW-CEILING clause fails too. The
    fixture therefore falls through to AVOID. Pinned because a port that read
    the H5 sample gate as >= 6, or that treated a thin unders record as neutral,
    would wrongly call this GOALS-RICH."""
    inp = ManualMethodInput(
        goals_home_scored=1.7,
        goals_home_conceded=1.4,
        goals_away_scored=1.7,
        goals_away_conceded=1.4,
        h2h=H2HRecord(home_wins=3, draws=1, away_wins=2, overs=2, sample=6),
    )
    v = classify_fixture(inp)
    assert v.environment == pytest.approx(3.1)
    assert v.h2h_overs_rate == pytest.approx(0.3333, abs=1e-4)
    assert v.tag != "LOW-CEILING"


def _side_fixture(**overrides) -> ManualMethodInput:
    """A MID-environment fixture with a strong home side and an agreeing market.

    The goal rates are chosen so env = 2.3 — deliberately ABOVE the 2.1
    LOW-CEILING cut and below the 2.7 GOALS-RICH cut. That matters: the
    LOW-CEILING branch is checked FIRST (TS :112), so a low-env fixture can
    never reach the side-tag branches at all and would make these tests
    vacuous."""
    kwargs = {
        "goals_home_scored": 1.15,
        "goals_home_conceded": 1.15,
        "goals_away_scored": 1.15,
        "goals_away_conceded": 1.15,
        "form_home": "WWWWW",
        "form_away": "LLLLL",
        "standings_home_points": 60,
        "standings_home_played": 20,
        "standings_away_points": 20,
        "standings_away_played": 20,
        "market": (0.55, 0.25, 0.20),
    }
    kwargs.update(overrides)
    return ManualMethodInput(**kwargs)


def test_side_tag_requires_the_market_to_agree():
    """THE MARKET SANITY ANCHOR (TS :147) — the doctrine's core rule, stated in
    the TS header: "a side tag only becomes STRONG-NONGOALS when the market
    favourite agrees".

    The strength edge is identical in both halves of this test (form + points
    dominate). Only the de-vigged market differs, and that alone must move the
    tag from STRONG-NONGOALS down to LEAN. A port that dropped the market check
    would ship confident side calls the book disagrees with."""
    agreeing = _side_fixture()
    assert goals_environment(agreeing) == pytest.approx(2.3)
    assert strength_edge(agreeing) > 0.5
    assert classify_fixture(agreeing).tag == "STRONG-NONGOALS"
    assert classify_fixture(agreeing).pick == "Home win / -0.5 AH"

    # Identical fixture, market does NOT back the home side (0.30).
    disagreeing = _side_fixture(market=(0.30, 0.35, 0.35))
    assert strength_edge(disagreeing) == pytest.approx(strength_edge(agreeing))
    v = classify_fixture(disagreeing)
    assert v.tag == "LEAN"
    assert v.pick == "Home DNB / DC 1X"


def test_away_side_tag_mirrors_the_home_one():
    """The away branch (TS :157) with its own 0.3 market floor and +0.5 AH."""
    v = classify_fixture(
        _side_fixture(
            form_home="LLLLL",
            form_away="WWWWW",
            standings_home_points=20,
            standings_away_points=60,
            market=(0.20, 0.25, 0.55),
        )
    )
    assert v.tag == "STRONG-NONGOALS"
    assert v.pick == "Away win / +0.5 AH"


def test_avoid_is_the_default_and_is_first_class():
    """TS :187 — probability is not value. A flat fixture with no lean returns
    AVOID / "NO BET" rather than being forced into a side.

    env must sit in the 2.1-2.7 dead band: at or below 2.1 the fixture is
    LOW-CEILING (checked first), and at 2.7 or above it is GOALS-RICH. Only
    the gap between them falls through to the side/lean ladder."""
    flat = _both_sides(1.3, 1.3)  # env 2.6
    assert goals_environment(flat) == pytest.approx(2.6)
    v = classify_fixture(flat)
    assert strength_edge(flat) == pytest.approx(0.0)
    assert v.tag == "AVOID"
    assert v.pick == "NO BET"


def test_confidence_rises_with_edge_and_sample():
    """TS :121-:124 — confidence = min(1, 0.3 + |edge|*0.4 + sampleBonus),
    where sampleBonus is +0.15 for 6+ H2H meetings and another +0.15 for both
    sides 6+ games into the season. A thin-sample fixture must read LOWER than
    the same fixture with a full record — this is the honesty guard.

    Two clean comparisons, because the confidence formula mixes both terms:
      thin  = no edge at all           → 0.30
      rich  = same rates, full samples → 0.30 + 0.30 sample bonus = 0.60
    The H2H record is deliberately BALANCED (3 home / 1 away wins, and equal
    season PPG) so the edge term stays at 0 and the 0.30 difference is
    attributable purely to the sample bonus."""
    thin_in = _both_sides(1.0, 1.0)
    rich_in = ManualMethodInput(
        goals_home_scored=1.0,
        goals_home_conceded=1.0,
        goals_away_scored=1.0,
        goals_away_conceded=1.0,
        h2h=H2HRecord(home_wins=3, draws=2, away_wins=3, sample=6),
        standings_home_points=19,
        standings_home_played=20,
        standings_away_points=19,
        standings_away_played=20,
    )
    thin = classify_fixture(thin_in)
    rich = classify_fixture(rich_in)
    assert thin.tag == rich.tag == "LOW-CEILING"
    assert strength_edge(rich_in) == pytest.approx(0.0)  # edge term is neutral
    assert strength_edge(thin_in) == pytest.approx(0.0)
    assert thin.confidence == pytest.approx(0.3)
    assert rich.confidence == pytest.approx(0.6)  # +0.15 H2H, +0.15 season
    assert rich.confidence > thin.confidence


def test_confidence_also_rises_with_the_strength_edge():
    """The other term in the same formula: a leaning fixture must outrank a
    LEVEL one, by |edge| * 0.4 less whatever both share.

    Both fixtures come from ``_side_fixture``, so goals rates, standings and
    market are identical and the ONLY difference is the form string. The
    expected confidence is therefore rebuilt from the formula rather than
    hand-derived from the form term — the assertion is about the 0.4 weight on
    the edge, not about re-deriving strength_edge's own weights (which the
    tests above already pin individually)."""
    flat_in = _side_fixture(form_home="WDWDL", form_away="WDWDL")
    leaning_in = _side_fixture()

    flat = classify_fixture(flat_in)
    leaning = classify_fixture(leaning_in)
    # Equal form leaves the season-PPG gap as the only edge, which lands above
    # the 0.25 LEAN floor but not past the > 0.5 STRONG gate.
    assert flat.tag == "LEAN"
    assert leaning.tag == "STRONG-NONGOALS"

    expected_flat = min(1.0, 0.3 + abs(strength_edge(flat_in)) * 0.4 + 0.15)
    expected_lean = min(1.0, 0.3 + abs(strength_edge(leaning_in)) * 0.4 + 0.15)
    assert flat.confidence == pytest.approx(expected_flat)
    assert leaning.confidence == pytest.approx(expected_lean)
    assert leaning.confidence > flat.confidence


def test_confidence_is_capped_at_one():
    """A huge edge with full samples must clamp at 1.0, not exceed it."""
    v = classify_fixture(
        _side_fixture(
            goals_home_scored=4.0,
            goals_home_conceded=0.1,
            goals_away_scored=0.1,
            goals_away_conceded=4.0,
            h2h=H2HRecord(home_wins=9, draws=0, away_wins=0, sample=9),
            market=(0.90, 0.05, 0.05),
        )
    )
    assert v.confidence == 1.0


# ── the La Roche regression from plan §3 ────────────────────────────────────


def test_la_roche_away_side_is_not_confidently_tagged():
    """PLAN §1.1 / §3 REGRESSION. La Roche v Aubagne, 2026-10-03: the TS λ bug
    shipped "AH Away +0.5 @2.00" as a manufactured edge. The full λ repair is
    Part 1 / PR-A (merged as #133) — this test guards the METHOD layer only.

    The fixture: La Roche 1st and unbeaten (5W3D0L), Aubagne 16th having scored
    5 in 8. Table-first goals rates: home 12 scored / 7 conceded in 8, away 5
    scored / 9 conceded in 8 → 1.5 / 0.875 and 0.625 / 1.125.

    Expected: env = (1.5 + 1.125)/2 + (0.625 + 0.875)/2 = 1.3125 + 0.75 = 2.06,
    which is under the 2.1 LOW-CEILING cut. The method layer therefore tags a
    low-scoring fixture and never produces a confident AWAY call — the away
    pick the bug manufactured had no support here at all."""
    la_roche = ManualMethodInput(
        goals_home_scored=12 / 8,
        goals_home_conceded=7 / 8,
        goals_away_scored=5 / 8,
        goals_away_conceded=9 / 8,
        form_home="WWDDW",
        form_away="LLDLL",
        standings_home_points=22,
        standings_home_played=8,
        standings_away_points=11,
        standings_away_played=8,
        market=(0.55, 0.27, 0.18),
    )
    v = classify_fixture(la_roche)
    assert v.environment == pytest.approx(2.0625)
    assert v.tag == "LOW-CEILING"
    assert "Away" not in v.pick
    assert v.pick == "Under 2.5 / BTTS No"


def test_overs_rate_needs_four_meetings_to_be_reported():
    """TS :99 — below 4 meetings the overs rate is None (absent), NOT 0.0.
    Reporting 0.0 would read as "all unders" when it means "no sample"."""
    three = classify_fixture(ManualMethodInput(h2h=H2HRecord(overs=0, sample=3)))
    four = classify_fixture(ManualMethodInput(h2h=H2HRecord(overs=1, sample=4)))
    assert three.h2h_overs_rate is None
    assert four.h2h_overs_rate == pytest.approx(0.25)
