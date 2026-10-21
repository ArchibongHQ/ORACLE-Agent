"""Tests for the first-class evidence-only engine (2026-10-21).

The integration test replays the 2026-10-20 archive with the fixed clock from
the corrected card.  It is the regression pin for the nine-leg evidence-only
slip and the eight-leg no-Unders slip, not a loose "about nine legs" check.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from . import evidence_engine as EE


def _row(kind: str = "home_o05", **over):
    label = EE.LABEL[kind]
    base = {
        "kind": kind,
        "label": label,
        "market": label,
        "side": label,
        "p": 0.80,
        "modelProb": 0.80,
        "price": 1.30,
        "odds": 1.30,
        "fair": 0.72,
        "edge": 0.08,
        "ev": 0.04,
        "gap": 0.50,
        "noiseFloor": 0.22,
        "red_fams": [],
        "n_fam": 1,
        "support": "1/1",
        "raw_support": "2/2",
        "xg": {"independent": True, "mirrored": False, "modelUsed": False},
        "bookAs": {"market_name": "Home O/U", "specifier": "total=0.5",
                   "selection_desc": "Over 0.5", "odds": 1.30},
    }
    base.update(over)
    return base


# --------------------------------------------------------------------------- #
# admission rules
# --------------------------------------------------------------------------- #
def test_short_over_is_admitted_without_a_125_floor():
    row = _row(kind="over15", price=1.23, p=0.85, fair=0.80, edge=0.05, ev=0.85 * 1.23 - 1)
    verdict = EE.admission(row)
    assert verdict["admitted"] is True
    assert verdict["bookable"] is True
    assert "price_below_min" not in verdict["reasons"]


def test_no_edge_ceiling_or_15pp_band():
    row = _row(kind="over15", price=2.00, p=0.80, fair=0.50, edge=0.30, ev=0.60,
               gap=0.60, noiseFloor=0.45, n_fam=2)
    verdict = EE.admission(row)
    assert verdict["admitted"] is True
    assert verdict["bookable"] is True
    assert "non_positive_edge" not in verdict["reasons"]


def test_three_point_floor_is_not_required():
    row = _row(kind="over15", price=2.00, p=0.505, fair=0.500, edge=0.005, ev=0.01,
               gap=0.60, noiseFloor=0.45, n_fam=2)
    verdict = EE.admission(row)
    assert verdict["admitted"] is True
    assert "non_positive_edge" not in verdict["reasons"]


def test_inside_model_noise_is_rejected():
    match = _row(kind="over15", gap=0.44, noiseFloor=0.45, edge=0.05, ev=0.05)
    team = _row(kind="home_o05", gap=0.21, noiseFloor=0.22, edge=0.05, ev=0.05)
    assert EE.admission(match)["admitted"] is False
    assert "inside_model_noise" in EE.admission(match)["reasons"]
    assert EE.admission(team)["admitted"] is False
    assert "inside_model_noise" in EE.admission(team)["reasons"]


def test_under_45_requires_strong_low_scoring_evidence_but_bhu_no_is_allowed():
    # Owner override: U4.5 is allowed, but only with independent two-sided xG
    # and a low-scoring context.  A weak row stays visible but is not bookable.
    weak = _row(
        kind="under45",
        p=0.82,
        price=1.30,
        fair=0.76,
        edge=0.06,
        ev=0.066,
        xg={"independent": False, "mirrored": False, "modelUsed": False},
        expectedGoals=2.2,
        under45Context=True,
    )
    weak_verdict = EE.admission(weak)
    assert weak_verdict["admitted"] is True
    assert weak_verdict["bookable"] is False
    assert "under45_requires_independent_xg" in weak_verdict["reasons"]

    # A high-scoring projection is a hard no, even with real xG.
    high = _row(
        kind="under45",
        p=0.82,
        price=1.30,
        fair=0.76,
        edge=0.06,
        ev=0.066,
        expectedGoals=3.2,
        under45Context=False,
    )
    high_verdict = EE.admission(high)
    assert high_verdict["bookable"] is False
    assert "under45_not_low_scoring" in high_verdict["reasons"]

    # Strong, low-scoring, two-sided xG: the owner override allows it.
    strong = _row(
        kind="under45",
        p=0.82,
        price=1.30,
        fair=0.76,
        edge=0.06,
        ev=0.066,
        expectedGoals=2.2,
        under45Context=True,
    )
    strong_verdict = EE.admission(strong)
    assert strong_verdict["admitted"] is True
    assert strong_verdict["bookable"] is True

    # Cup-final context can lift the 2.5 match threshold, but the 3.0 hard cap
    # still applies.
    cup_final = _row(
        kind="under45",
        p=0.82,
        price=1.30,
        fair=0.76,
        edge=0.06,
        ev=0.066,
        expectedGoals=2.9,
        under45Context=True,
        cupContext=True,
    )
    cup_verdict = EE.admission(cup_final)
    assert cup_verdict["bookable"] is True

    bhu = _row(kind="bhu15_no", p=0.62, price=1.90, fair=0.57, edge=0.05, ev=0.178,
               gap=None, noiseFloor=None, n_fam=2)
    assert EE.is_under_kind("bhu15_no") is False
    bhu_verdict = EE.admission(bhu)
    assert bhu_verdict["admitted"] is True
    assert bhu_verdict["bookable"] is True


def test_under_45_context_is_derived_from_expected_goals_and_cup_final():
    def fixture(expected, *, cup_final=False, fkind="league", tournament="sr:tournament:955"):
        row = _row(
            kind="under45",
            p=0.85,
            price=1.25,
            fair=0.78,
            edge=0.07,
            ev=0.0625,
            gap=0.60,
            noiseFloor=0.45,
            n_fam=1,
            xg={"independent": True, "mirrored": False, "modelUsed": False},
        )
        return {
            "home": "A",
            "away": "B",
            "league": "Saudi Pro League" if tournament == "sr:tournament:955" else "Cup",
            "kickoff": "2026-10-20T18:00:00Z",
            "eventId": f"e-{expected}-{cup_final}",
            "tournamentId": tournament,
            "fkind": fkind,
            "cupFinal": cup_final,
            "lm": 1.25,
            "expectedGoals": expected,
            "xg": {"independent": True, "mirrored": False, "modelUsed": False},
            "rows": [row],
        }

    # A goal-rich league is not a veto when the match itself is low-scoring.
    low = fixture(2.2)
    EE._annotate([low], EE.DEFAULT_PARAMS)
    assert low["goalRich"] is True
    assert low["under45Context"] is True
    assert low["rows"][0]["bookable"] is True

    # A cup final can lift the 2.5 match threshold, but not the 3.0 hard cap.
    final = fixture(2.9, cup_final=True, fkind="cup", tournament="sr:tournament:999")
    EE._annotate([final], EE.DEFAULT_PARAMS)
    assert final["under45Context"] is True
    assert final["rows"][0]["bookable"] is True

    too_high = fixture(3.2, cup_final=True, fkind="cup", tournament="sr:tournament:999")
    EE._annotate([too_high], EE.DEFAULT_PARAMS)
    assert too_high["under45Context"] is False
    assert too_high["rows"][0]["bookable"] is False
    assert "under45_not_low_scoring" in too_high["rows"][0]["reasons"]


def test_no_independent_evidence_is_not_bookable():
    row = _row(kind="home_o05", n_fam=1, xg={"independent": False, "mirrored": False,
                                            "modelUsed": False})
    verdict = EE.admission(row)
    assert verdict["admitted"] is True
    assert verdict["bookable"] is False
    assert "insufficient_independent_evidence" in verdict["reasons"]


# --------------------------------------------------------------------------- #
# xG independence
# --------------------------------------------------------------------------- #
def _event(xg):
    return {"home": "H", "away": "A", "league": "L", "xg": xg}


def test_proxy_xg_is_not_independent():
    xg = {
        "home": {"xgf": 1.4, "xga": 1.1, "src": "gismo-proxy", "n": 8},
        "away": {"xgf": 1.1, "xga": 1.4, "src": "gismo-proxy", "n": 8},
    }
    q = EE.xg_quality(_event(xg))
    assert q["independent"] is False
    assert q["modelUsed"] is False


def test_mirrored_real_xg_is_not_independent():
    xg = {
        "home": {"xgf": 1.4, "xga": 1.1, "src": "understat", "n": 8},
        "away": {"xgf": 1.1, "xga": 1.4, "src": "understat", "n": 8},
    }
    q = EE.xg_quality(_event(xg))
    assert q["mirrored"] is True
    assert q["independent"] is False


def test_two_sided_real_xg_without_n_is_evidence_but_not_lambda_input():
    xg = {
        "home": {"xgf": 1.4, "xga": 1.1, "src": "fotmob"},
        "away": {"xgf": 1.6, "xga": 1.2, "src": "fotmob"},
    }
    q = EE.xg_quality(_event(xg))
    assert q["independent"] is True
    assert q["modelUsed"] is False
    assert "not in lambda" in q["modelNote"]


# --------------------------------------------------------------------------- #
# support dedupe + correlation
# --------------------------------------------------------------------------- #
def test_support_is_deduped_by_family():
    votes = [
        {"name": "season", "p": 0.7, "support": True, "oppose": False,
         "family": "team_sample", "source": "season"},
        {"name": "sc", "p": 0.72, "support": True, "oppose": False,
         "family": "team_sample", "source": "scoringConceding"},
        {"name": "xg", "p": 0.68, "support": True, "oppose": False,
         "family": "xg", "source": "xg"},
    ]
    s = EE.EvidenceModel.support_summary(votes)
    assert s["n_fam"] == 2
    assert s["green"] == 2
    assert s["raw_green"] == 3
    assert s["support"] == "2/2"
    assert s["raw_support"] == "3/3"
    assert s["duplicate_support"] is True


def test_league_two_team_to_score_correlation_is_1_5():
    legs = [
        {"market": "Home Over 0.5", "league": "League Two"} for _ in range(6)
    ] + [
        {"market": "Under 3.5", "league": "Championship"},
        {"market": "BTTS Yes", "league": "League One"},
        {"market": "Both Halves Under 1.5 - No", "league": "League Two"},
    ]
    c = EE.correlation_report(legs)
    cluster = next(x for x in c["clusters"] if x["league"] == "League Two")
    assert cluster["legs"] == 6
    assert cluster["effectiveIndependentBets"] == pytest.approx(1.5)
    assert "~1.5 independent bets" in cluster["warning"]
    assert c["effectiveIndependentBets"] == pytest.approx(4.5)


def test_no_padding_two_legs_stays_two_legs():
    def fixture(home):
        row = _row(kind="home_o05", p=0.80, price=1.40, fair=0.72,
                   edge=0.08, ev=0.12, n_fam=1,
                   xg={"independent": True, "mirrored": False, "modelUsed": False})
        return {
            "home": home,
            "away": "B",
            "league": "L",
            "kickoff": "2026-10-20T18:00:00Z",
            "eventId": home,
            "tournamentId": None,
            "fkind": "league",
            "xg": {"independent": True, "mirrored": False, "modelUsed": False},
            "rows": [row],
        }

    result = EE.select([fixture("A"), fixture("C")], {"maxBoard": 39})
    assert result["counts"]["evidenceOnly"] == 2
    assert result["counts"]["evidenceNoUnders"] == 2
    assert len(result["evidenceOnly"]) == 2


# --------------------------------------------------------------------------- #
# UCL model helpers
# --------------------------------------------------------------------------- #
def test_ucl_grid_has_1x2_and_derivative_probabilities():
    p = EE.ucl_probs(EE.ucl_grid(1.4, 1.2), 1.4, 1.2)
    assert p["H"] + p["D"] + p["A"] == pytest.approx(1.0, abs=1e-9)
    assert 0.0 < p["under35"] < 1.0
    assert 0.0 < p["bhu15_no"] < 1.0


def test_ucl_market_lambda_fit_uses_home_away_keys():
    lh, la, err = EE.fit_market_lambdas(0.50, 0.30)
    assert 0.3 <= lh <= 4.05
    assert 0.3 <= la <= 4.05
    assert err < 0.05


# --------------------------------------------------------------------------- #
# 2026-10-20 reference replay
# --------------------------------------------------------------------------- #
ARCHIVE = Path(__file__).resolve().parents[2] / ".tmp/fixtures/archive/sportybet_2026-10-20.json.gz"
NOW = datetime(2026, 10, 20, 9, 53, 35, 322000, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def reference_result():
    if not ARCHIVE.exists():
        pytest.skip(f"reference archive missing: {ARCHIVE}")
    events = EE.load_events(ARCHIVE)
    model = EE.EvidenceModel(events, now=NOW)
    fixtures = model.analyze()
    return fixtures, EE.select(fixtures)


def test_reference_evidence_only_is_nine_legs(reference_result):
    _fixtures, result = reference_result
    assert result["counts"]["evidenceOnly"] == 9
    assert result["counts"]["evidenceNoUnders"] == 8
    got = {(leg["home"], leg["away"], leg["market"]) for leg in result["evidenceOnly"]}
    want = {
        ("Gillingham FC", "Port Vale", "Home Over 0.5"),
        ("Rotherham United", "Newport County", "Away Over 0.5"),
        ("Cheltenham Town", "Fleetwood Town", "Home Over 0.5"),
        ("York City FC", "Accrington Stanley", "Away Over 0.5"),
        ("Chesterfield FC", "Colchester United", "Away Over 0.5"),
        ("Rochdale AFC", "Grimsby Town", "Home Over 0.5"),
        ("Stuttgart", "Atletico Madrid", "Under 3.5"),
        ("Liverpool", "Villarreal", "BTTS Yes"),
        ("Luton", "Barnsley FC", "BTTS Yes"),
    }
    assert got == want
    assert result["slips"]["evidence_only"]["totalOdds"] == pytest.approx(
        30.499923957991484, rel=1e-12
    )
    assert result["slips"]["evidence_no_unders"]["totalOdds"] == pytest.approx(
        17.3295022488588, rel=1e-12
    )


def test_reference_every_leg_is_positive_ev_and_has_xg(reference_result):
    _fixtures, result = reference_result
    for leg in result["evidenceOnly"]:
        assert leg["ev"] > 0
        assert leg["edge"] > 0
        assert leg["xg"]["independent"] is True
        assert "Under 4.5" not in leg["market"]


def test_reference_correlation_is_reported(reference_result):
    _fixtures, result = reference_result
    corr = result["slips"]["evidence_only"]["correlation"]
    assert corr["teamToScoreLegs"] == 6
    assert corr["effectiveTeamToScoreBets"] == pytest.approx(1.5)
    assert corr["effectiveIndependentBets"] == pytest.approx(4.5)


def test_reference_support_is_deduped(reference_result):
    _fixtures, result = reference_result
    by_home = {leg["home"]: leg for leg in result["evidenceOnly"]}
    assert by_home["Gillingham FC"]["support"] == "1/1"
    assert by_home["Gillingham FC"]["rawSupport"] == "2/2"
    assert by_home["Luton"]["support"] == "2/2"


def test_reference_al_nassr_under45_and_psg_stuttgart_over25_do_not_ship(reference_result):
    fixtures, result = reference_result
    for slip in ("evidenceOnly", "evidenceNoUnders", "valueBoard"):
        for leg in result[slip]:
            assert not (leg["home"] == "Al Nassr Club" and leg["market"] == "Under 4.5")
            assert not (leg["home"] in ("PSG", "Stuttgart") and leg["market"] == "Over 2.5")
    # Al Nassr U3.5/4.5 may appear in analysis, but never as a bookable slip.
    assert all(leg["market"] != "Under 4.5" for leg in result["evidenceOnly"])

    # The fixture is not removed from the analysis: U4.5 is rejected, and the
    # best remaining goals candidate is U3.5.  It is still not booked because
    # Al Nassr's xG is one-sided/proxy (one independent family only).
    al = next(f for f in fixtures if f["home"] == "Al Nassr Club")
    assert al["classification"] == "GOALS_CANDIDATE_NO_VALUE"
    assert al["bestGoalsCandidate"]["label"] == "Under 3.5"
    u45 = next(r for r in al["rows"] if r["kind"] == "under45")
    assert u45["bookable"] is False
    assert "under45_requires_independent_xg" in u45["reasons"]
    assert "under45_not_low_scoring" in u45["reasons"]


def test_reference_booked_drift_matches_quoted_products(reference_result):
    _fixtures, result = reference_result
    drift = {
        ("Gillingham FC", "Home Over 0.5"): 1.44,
        ("Chesterfield FC", "Away Over 0.5"): 1.52,
        ("Rochdale AFC", "Home Over 0.5"): 1.32,
        ("Luton", "BTTS Yes"): 1.59,
    }
    product = 1.0
    for leg in result["evidenceOnly"]:
        product *= drift.get((leg["home"], leg["market"]), leg["odds"])
    assert product == pytest.approx(34.4219604793984, rel=1e-12)
    no_under = 1.0
    for leg in result["evidenceNoUnders"]:
        no_under *= drift.get((leg["home"], leg["market"]), leg["odds"])
    assert no_under == pytest.approx(19.55793209056727, rel=1e-12)


def test_reference_psg_is_a_goals_candidate_not_a_bare_no_bet(reference_result):
    fixtures, _result = reference_result
    psg = next(f for f in fixtures if f["home"] == "PSG")
    assert psg["classification"] == "GOALS_CANDIDATE_NO_VALUE"
    assert psg["goalRich"] is True
    assert psg["bestGoalsCandidate"] is not None
