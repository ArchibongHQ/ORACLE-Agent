"""[2026-10-08 WS4 §6] Tests for the ten independent signal families.

The arithmetic is written out in the tests, not recorded from a previous run:
a golden-value test proves the code still does what it did, not what plan §6
says. Each expectation below is the plan's formula evaluated by hand.

Coverage map (plan WS4): every family x every claim kind on hand-built
events; P2 (two correlated metrics -> ONE vote); the k=4 small-sample shrink;
the union / no_draw / htft compositions; missing data -> 0; F7's exposed vote
(G5's tie-breaker subtraction is WS5's, the visibility is WS4's); numeric
evidence on every non-abstain row.
"""
from __future__ import annotations

import math

import pytest

from . import signal_families as SF
from .claims import (
    btts_claim, cards_claim, corners_claim, either_half_claim, goals_claim,
    half_goals_claim, htft_claim, no_draw_claim, result_claim,
    team_goals_claim, union_claim,
)
from .directive import FAMILY_CONTRA_P, FAMILY_SUPPORT_P, SMALL_SAMPLE_K
from .evidence import base_over_rate


# --------------------------------------------------------------------------- #
# fixtures — hand-built sidecars, one per scenario
# --------------------------------------------------------------------------- #
def _row(venue: str, gf: float, ga: float, date: str, ht=None) -> dict:
    r = {"venue": venue, "gf": gf, "ga": ga, "date": date}
    if ht is not None:
        r["htGf"], r["htGa"] = ht
    return r


def rich() -> dict:
    """A fully-populated fixture: every block the families read is present,
    biased toward home (strong attack, tight defence, better form, dominant
    H2H, better venue record)."""
    return {
        "home": "Alpha", "away": "Beta", "league": "Test Cup",
        "leagueId": "sr:tournament:9", "leagueGoalsMu": 2.9,
        "stats": {
            "scoringConceding": {
                "home": {"matches": 10, "scored_avg": 1.8, "conceded_avg": 0.9,
                         "goals_1h_avg": 0.8, "scoring_1h_rate": 0.7,
                         "clean_sheet_rate": 0.4, "failed_to_score_rate": 0.1},
                "away": {"matches": 10, "scored_avg": 1.0, "conceded_avg": 1.5,
                         "goals_1h_avg": 0.5, "scoring_1h_rate": 0.5,
                         "clean_sheet_rate": 0.2, "failed_to_score_rate": 0.3}},
            "overunder": {
                "home": {"over15_pct": 0.8, "over25_pct": 0.6, "over35_pct": 0.3,
                         "ht_over05_pct": 0.7, "ht_over15_pct": 0.3},
                "away": {"over15_pct": 0.6, "over25_pct": 0.4, "over35_pct": 0.2,
                         "ht_over05_pct": 0.5, "ht_over15_pct": 0.2}},
            "recentMatchDetails": {
                "home": [_row("home", 2, 0, "2026-09-01", (1, 0)),
                         _row("home", 1, 0, "2026-09-08", (0, 0)),
                         _row("home", 3, 1, "2026-09-15", (2, 0)),
                         _row("home", 2, 1, "2026-09-22", (1, 1)),
                         _row("home", 1, 1, "2026-09-29", (0, 1)),
                         _row("home", 2, 0, "2026-10-06", (1, 0))],
                "away": [_row("away", 0, 2, "2026-09-02", (0, 1)),
                         _row("away", 1, 1, "2026-09-09", (1, 0)),
                         _row("away", 0, 1, "2026-09-16", (0, 0)),
                         _row("away", 1, 2, "2026-09-23", (1, 1)),
                         _row("away", 2, 2, "2026-09-30", (1, 1)),
                         _row("away", 0, 3, "2026-10-07", (0, 2))]},
            "form": {"home": {"last5": "WWDWW"}, "away": {"last5": "LDLLD"}},
            "h2h": {"matches": [
                {"home_team": "Alpha", "away_team": "Beta", "home_goals": 2, "away_goals": 0},
                {"home_team": "Beta", "away_team": "Alpha", "home_goals": 0, "away_goals": 1},
                {"home_team": "Alpha", "away_team": "Beta", "home_goals": 3, "away_goals": 1}]},
            "possessionValue": {"home": {"corners_avg": 6.0, "shots_on_target_avg": 5.2},
                                "away": {"corners_avg": 4.0, "shots_on_target_avg": 2.5}},
            "recentCorners": {"home": 6.2, "away": 4.1},
            "recentCornersAgainst": {"home": 3.5, "away": 5.4},
            "disciplinary": {"home": {"total_avg": 2.1}, "away": {"total_avg": 1.8}},
            "congestion": {"home": {"rest_days": 6}, "away": {"rest_days": 2}},
            "standings": {"home": {"played": 10, "pos": 1, "points": 24},
                          "away": {"played": 10, "pos": 14, "points": 8}},
        },
        "xg": {"home": {"xgf": 1.9, "xga": 0.8, "src": "fotmob"},
               "away": {"xgf": 0.9, "xga": 1.6, "src": "fotmob"}},
        "newsIntel": {"home": [],
                      "away": [{"category": "injury", "polarity": "negative"},
                               {"category": "injury", "polarity": "negative"}]},
        "referee": {"cards_per_game": 5.0},
        "weather": {"desc": "heavy rain expected"},
    }



def bare() -> dict:
    """An event with no stats at all: every family must abstain visibly."""
    return {"home": "A", "away": "B", "stats": {}}


MU, LC = 1.45, 9.5
LAM = {"lam_h": 1.7, "lam_a": 1.1}


def score(ev: dict, claim: dict, **over) -> dict:
    kw = {**LAM, "mu_team": MU, "league_corners_mu": LC, **over}
    return SF.score_families(ev, claim, **kw)


def fam(tally: dict, fid: str) -> dict:
    return next(r for r in tally["families"] if r["family"] == fid)


ALL_CLAIMS = [
    goals_claim("over", 2.5), goals_claim("under", 3.5),
    result_claim("home", "win"), result_claim("away", "not_lose"),
    result_claim("draw", "win"), btts_claim("yes"), btts_claim("no"),
    team_goals_claim("home", "over", 1.5), team_goals_claim("away", "under", 0.5),
    half_goals_claim("fh", "over", 0.5), half_goals_claim("sh", "under", 1.5),
    corners_claim("over", 9.5), cards_claim("under", 4.5),
    no_draw_claim(), either_half_claim("home"),
    union_claim("home", 2.5), htft_claim("home", "away"),
]


# --------------------------------------------------------------------------- #
# shape: ten families, one vote each, numeric evidence
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("claim", ALL_CLAIMS, ids=lambda c: c["kind"])
def test_every_claim_gets_exactly_the_ten_families_in_order(claim):
    t = score(rich(), claim)
    assert [r["family"] for r in t["families"]] == list(SF.FAMILIES)
    assert t["c"] + t["x"] <= len(SF.FAMILIES)
    for r in t["families"]:
        assert r["name"] == SF.FAMILY_NAMES[r["family"]]
        assert r["vote"] in (-1, 0, 1)
        assert r["p"] is None or 0.0 <= r["p"] <= 1.0
        if r["vote"] == 1:
            assert r["p"] >= FAMILY_SUPPORT_P
        if r["vote"] == -1:
            assert r["p"] <= FAMILY_CONTRA_P


@pytest.mark.parametrize("claim", ALL_CLAIMS, ids=lambda c: c["kind"])
def test_c_and_x_count_the_votes(claim):
    t = score(rich(), claim)
    assert t["c"] == sum(1 for r in t["families"] if r["vote"] == 1)
    assert t["x"] == sum(1 for r in t["families"] if r["vote"] == -1)
    assert t["greenFlagScore"] == t["c"] - t["x"]


@pytest.mark.parametrize("claim", ALL_CLAIMS, ids=lambda c: c["kind"])
def test_non_abstain_evidence_carries_the_numbers_used(claim):
    """§6 anti-hallucination: a report must re-derive the vote from the string
    alone. Every row that produced a p cites a digit; abstain rows say why."""
    t = score(rich(), claim)
    for r in t["families"]:
        if r["p"] is not None:
            assert any(ch.isdigit() for ch in r["evidence"]), \
                f"{r['family']} voted without numbers: {r['evidence']!r}"
            assert f"{r['p']:.2f}" in r["evidence"], r["evidence"]
        else:
            assert "abstain" in r["evidence"] or "no data" in r["evidence"], \
                r["evidence"]


def test_blocks_alias_is_the_report_shape():
    t = score(rich(), goals_claim("over", 2.5))
    assert t["blocks"] == [{"block": r["family"], "vote": r["vote"],
                            "observed": r["evidence"]} for r in t["families"]]

# --------------------------------------------------------------------------- #
# missing data -> 0, never silent
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("claim", ALL_CLAIMS, ids=lambda c: c["kind"])
def test_missing_data_abstains_everywhere(claim):
    """A stats-less event silences every family that reads fixture data —
    and the model lambdas are zeroed as well (they too are inputs: F1's
    half-goals cell reads lam_h and would vote on a bare event otherwise).
    F6 is the designed exception: the league base never has missing data —
    it falls back to the global prior (2 * mu_team) by construction, and its
    evidence says which number it used. Everything else abstains visibly."""
    t = score(bare(), claim, lam_h=None, lam_a=None)
    for r in t["families"]:
        if r["family"] == "F6":
            continue
        assert r["vote"] == 0, f"{r['family']} voted on no data: {r['evidence']}"
        assert r["evidence"], "abstention must be visible, not blank"
    nonzero = [r for r in t["families"] if r["vote"] != 0]
    assert all(r["family"] == "F6" for r in nonzero)
    if nonzero:
        assert "league" in nonzero[0]["evidence"]


def test_none_claim_is_neutral_and_empty():
    t = SF.score_families(bare(), None, lam_h=None, lam_a=None,
                          mu_team=MU, league_corners_mu=LC)
    assert t == {"claim": None, "c": 0, "x": 0, "greenFlagScore": 0,
                 "families": [], "blocks": []}


# --------------------------------------------------------------------------- #
# P2 - independence
# --------------------------------------------------------------------------- #
def test_p2_two_metrics_in_one_family_still_yield_one_vote():
    """F1's goals cell averages the Poisson leg AND the season over-pct (two
    correlated metrics of the SAME home-attack lens) - but F1 appears ONCE."""
    t = score(rich(), goals_claim("over", 2.5))
    assert [r["family"] for r in t["families"]].count("F1") == 1
    assert t["c"] + t["x"] <= 10


def test_p2_f1_and_f2_never_emit_the_same_p_on_a_goals_claim():
    """The load-bearing negative of the section 10.4 P2 note: the attack
    families read different columns (home's vs away's), so an asymmetric
    fixture can never make them agree by accident."""
    t = score(rich(), goals_claim("over", 2.5))
    p1, p2 = fam(t, "F1")["p"], fam(t, "F2")["p"]
    assert p1 is not None and p2 is not None
    assert p1 != pytest.approx(p2, abs=1e-9), \
        "F1/F2 emitted the same p - the families share a column somewhere"


def test_p2_f3_and_f4_read_their_own_leak_columns():
    t = score(rich(), goals_claim("over", 2.5))
    p3, p4 = fam(t, "F3")["p"], fam(t, "F4")["p"]
    assert p3 is not None and p4 is not None
    assert p3 != pytest.approx(p4, abs=1e-9)


def test_p2_one_family_one_entry_even_for_union_and_htft():
    for claim in (union_claim("home", 2.5), htft_claim("home", "away"),
                  no_draw_claim()):
        t = score(rich(), claim)
        ids = [r["family"] for r in t["families"]]
        assert ids == list(SF.FAMILIES), claim


# --------------------------------------------------------------------------- #
# S1 shrink - k = SMALL_SAMPLE_K = 4
# --------------------------------------------------------------------------- #
def test_shrink_constant_is_four():
    assert SMALL_SAMPLE_K == 4


def test_small_sample_rate_alone_does_not_reach_support():
    """matches=1 at 100%: (1*1.0 + 4*base)/5 with the O2.5 base 0.5759 is
    0.656 - BUT F1 averages it with its Poisson leg (0.30 here), so the family
    p stays below 0.60 and the vote is NOT +1. The raw 100% would have voted."""
    ev = {
        "home": "A", "away": "B", "stats": {
            "scoringConceding": {"home": {"matches": 1, "scored_avg": 0.4,
                                          "conceded_avg": 3.0},
                                 "away": {"matches": 10, "scored_avg": 1.0,
                                          "conceded_avg": 1.4}},
            "overunder": {"home": {"over25_pct": 1.0}, "away": {}},
        }}
    t = score(ev, goals_claim("over", 2.5))
    shrunk = (1 * 1.0 + SMALL_SAMPLE_K * base_over_rate(2.5)) / (1 + SMALL_SAMPLE_K)
    assert shrunk == pytest.approx((1.0 + 4 * 0.5759) / 5, abs=1e-3)
    f1 = fam(t, "F1")
    assert f1["vote"] == 0, f1["evidence"]


def test_large_sample_rate_survives_the_shrink():
    """n=10 at 100%: (10 + 4*0.5759)/14 = 12.3036/14 = 0.8788 - the
    observation leads and the vote survives."""
    shrunk = (10 * 1.0 + SMALL_SAMPLE_K * 0.5759) / (10 + SMALL_SAMPLE_K)
    assert shrunk == pytest.approx(12.3036 / 14, abs=1e-9)
    assert shrunk >= FAMILY_SUPPORT_P


def test_attack_rate_is_shrunk_before_the_gap_is_taken():
    """scored 2.6 with n=1 at mu 1.45: shrunk = (2.6 + 4*1.45)/5 = 8.4/5 =
    1.68, so the gap is +0.23 - below the +-0.35 bar. The raw 2.6 would read
    +1.15 and vote."""
    ev = {"home": "A", "away": "B", "stats": {
        "scoringConceding": {"home": {"matches": 1, "scored_avg": 2.6,
                                      "conceded_avg": 1.0},
                             "away": {"matches": 10, "scored_avg": 1.0,
                                      "conceded_avg": 1.4}}}}
    t = score(ev, result_claim("home", "win"))
    f1 = fam(t, "F1")
    assert f1["p"] is not None and f1["vote"] == 0, f1["evidence"]
    shrunk = (1 * 2.6 + SMALL_SAMPLE_K * MU) / (1 + SMALL_SAMPLE_K)
    assert shrunk == pytest.approx(8.4 / 5, abs=1e-9)
    assert shrunk - MU == pytest.approx(0.23, abs=1e-9)
    assert shrunk - MU < 0.35


def test_clean_sheet_rate_shrinks_toward_e_minus_mu():
    """A clean-sheet base is P(concede nothing) = e^(-mu), NOT 1-e^(-mu).
    A 1-match 100% shutout shrinks to (1 + 4*0.235)/5 = 0.428; F3's
    P(other scores) = 1 - cs follows from it."""
    ev = {"home": "A", "away": "B", "stats": {
        "scoringConceding": {"home": {"matches": 1, "scored_avg": 1.0,
                                      "conceded_avg": 0.0,
                                      "clean_sheet_rate": 1.0},
                             "away": {"matches": 10, "scored_avg": 1.0,
                                      "conceded_avg": 1.4}}}}
    t = score(ev, btts_claim("yes"))
    f3 = fam(t, "F3")
    cs = (1 * 1.0 + SMALL_SAMPLE_K * math.exp(-MU)) / (1 + SMALL_SAMPLE_K)
    expected_p = 1.0 - cs
    assert f3["p"] == pytest.approx(expected_p, abs=1e-6)
    assert f"{expected_p:.2f}" in f3["evidence"]

# --------------------------------------------------------------------------- #
# per-family, per-claim behaviour (the plan section 6 table, cell by cell)
# --------------------------------------------------------------------------- #
def test_f1_goals_reads_attack_and_season_pct():
    t = score(rich(), goals_claim("over", 2.5))
    f1 = fam(t, "F1")
    assert f1["vote"] == 1
    assert "attack" in f1["evidence"] and "shrunk" in f1["evidence"]


def test_f1_sot_adjustment_is_cited():
    # home SOT 5.2 > 4.5 -> +0.03, appears in the string
    t = score(rich(), goals_claim("over", 2.5))
    assert "+0.03" in fam(t, "F1")["evidence"]
    # away SOT 2.5 < 3.0 -> -0.03
    t2 = score(rich(), goals_claim("under", 2.5))
    assert "-0.03" in fam(t2, "F2")["evidence"]


def test_f1_abstains_on_the_opponent_side_of_a_team_goal():
    t = score(rich(), team_goals_claim("away", "over", 1.5))
    assert fam(t, "F1")["vote"] == 0
    assert "abstain" in fam(t, "F1")["evidence"]
    # ...and F2 covers it
    assert fam(t, "F2")["p"] is not None


def test_f3_defence_gap_orients_away():
    """Home concedes 0.90 (shrunk ~1.02) vs mu 1.45 -> gap -0.43: home is
    tight, which supports a home win. The evidence names the raw direction
    (favours away when positive) so the orientation is checkable."""
    t = score(rich(), result_claim("home", "win"))
    f3 = fam(t, "F3")
    assert f3["vote"] == 1
    assert "favours away" in f3["evidence"]


def test_f5_needs_four_pooled_venue_rows():
    ev = rich()
    ev["stats"]["recentMatchDetails"] = {
        "home": [_row("home", 3, 0, "2026-09-01")],
        "away": [_row("away", 0, 3, "2026-09-02")]}
    t = score(ev, goals_claim("over", 2.5))
    f5 = fam(t, "F5")
    assert f5["vote"] == 0 and f5["p"] is None
    assert "no data" in f5["evidence"]


def test_f5_result_needs_two_rows_per_side():
    t = score(rich(), result_claim("home", "win"))
    f5 = fam(t, "F5")
    assert f5["vote"] == 1
    assert "n=6" in f5["evidence"]


def test_f6_never_votes_on_a_result_claim():
    """HFA is not a fixture signal (plan section 6)."""
    for claim in (result_claim("home", "win"), result_claim("draw", "win"),
                  no_draw_claim()):
        t = score(rich(), claim)
        f6 = fam(t, "F6")
        assert f6["vote"] == 0 and f6["p"] is None, claim
        assert "no fixture signal" in f6["evidence"]


def test_f6_leagues_the_goals_and_count_markets():
    t = score(rich(), goals_claim("over", 2.5))
    p = SF._p_over(2.5, 2.9)
    assert fam(t, "F6")["p"] == pytest.approx(p, abs=1e-9)
    t2 = score(rich(), corners_claim("over", 9.5))
    assert fam(t2, "F6")["p"] is not None
    t3 = score(rich(), cards_claim("over", 4.5))
    assert fam(t3, "F6")["p"] is not None


def test_f7_oriented_by_per_meeting_home_team():
    """B won both meetings, once as listed home once away - positional
    orientation would credit the wrong column (the evidence.py P2)."""
    ev = {"home": "A", "away": "B", "stats": {"h2h": {"matches": [
        {"home_team": "B", "away_team": "A", "home_goals": 2, "away_goals": 0},
        {"home_team": "A", "away_team": "B", "home_goals": 0, "away_goals": 1},
        {"home_team": "B", "away_team": "A", "home_goals": 3, "away_goals": 1}]}}}
    t = score(ev, result_claim("away", "win"))
    f7 = fam(t, "F7")
    assert f7["vote"] == 1
    # the string shows the ORIENTED record (home team's perspective: A lost
    # all three -> W 0-3) and the away-favoured gap
    assert "W 0-3" in f7["evidence"] or "0-3" in f7["evidence"]


def test_f7_votes_but_is_exposed_for_g5_subtraction():
    """F7 is a tie-breaker: it votes honestly here, and the families list
    carries that vote so WS5's G5 can compute c - [F7 voted +1]. Nothing in
    this module special-cases F7 - the visibility IS the contract."""
    t = score(rich(), result_claim("home", "win"))
    f7 = fam(t, "F7")
    assert f7["vote"] == 1
    c_ex_f7 = t["c"] - (1 if f7["vote"] == 1 else 0)
    assert c_ex_f7 == t["c"] - 1
    # ...and the rich fixture still has corroboration WITHOUT F7 (G5 floor 2)
    assert c_ex_f7 >= 2


def test_f8_points_gap_uses_the_last5_strings():
    t = score(rich(), result_claim("home", "win"))
    f8 = fam(t, "F8")
    assert f8["vote"] == 1
    # WWDWW = 13, LDLLD = 2 (hand: 3+3+1+3+3, 0+1+0+0+1)
    assert "13" in f8["evidence"] and "2" in f8["evidence"]


def test_f8_needs_six_recent_rows_for_a_goals_rate():
    ev = rich()
    ev["stats"]["recentMatchDetails"] = {
        "home": [_row("home", 3, 0, "2026-09-01")],
        "away": [_row("away", 0, 3, "2026-09-02")]}
    t = score(ev, goals_claim("over", 2.5))
    f8 = fam(t, "F8")
    assert f8["vote"] == 0 and "no data" in f8["evidence"]


def test_f9_abstains_on_ft_claims_but_votes_halves():
    t = score(rich(), goals_claim("over", 2.5))
    f9 = fam(t, "F9")
    assert f9["vote"] == 0 and "half markets" in f9["evidence"]
    t2 = score(rich(), half_goals_claim("fh", "over", 0.5))
    f9b = fam(t2, "F9")
    assert f9b["vote"] == 1
    assert "ht_over05" in f9b["evidence"]


def test_f9_votes_either_half_on_the_claimed_team_rate():
    t = score(rich(), either_half_claim("home"))
    f9 = fam(t, "F9")
    assert f9["vote"] == 1
    assert "won a half" in f9["evidence"]


def test_f10_weather_stamps_goals_against_and_flips_for_under():
    over = score(rich(), goals_claim("over", 2.5))
    assert fam(over, "F10")["vote"] == -1
    under = score(rich(), goals_claim("under", 2.5))
    assert fam(under, "F10")["vote"] == 1
    assert "rain" in fam(over, "F10")["evidence"]


def test_f10_weather_abstains_when_absent_or_benign():
    ev = rich()
    ev["weather"] = {"desc": "clear skies"}
    t = score(ev, goals_claim("over", 2.5))
    f10 = fam(t, "F10")
    assert f10["vote"] == 0 and f10["p"] is None
    assert "no adverse-weather" in f10["evidence"]
    ev2 = rich()
    del ev2["weather"]
    t2 = score(ev2, goals_claim("over", 2.5))
    assert fam(t2, "F10")["p"] is None


def test_f10_news_and_rest_average_into_one_result_vote():
    t = score(rich(), result_claim("home", "win"))
    f10 = fam(t, "F10")
    assert f10["vote"] == 1
    assert "news neg H0/A2" in f10["evidence"]
    assert "rest" in f10["evidence"]


def test_f10_referee_cards_band():
    t = score(rich(), cards_claim("over", 4.5))
    f10 = fam(t, "F10")
    assert f10["vote"] == 1 and "ref 5.0" in f10["evidence"]
    ev = rich()
    ev["referee"] = {"cards_per_game": 4.0}   # neutral band
    t2 = score(ev, cards_claim("over", 4.5))
    f10b = fam(t2, "F10")
    assert f10b["vote"] == 0
    assert "neutral band" in f10b["evidence"]


def test_f10_abstains_on_btts():
    t = score(rich(), btts_claim("yes"))
    f10 = fam(t, "F10")
    assert f10["vote"] == 0 and "cut both ways" in f10["evidence"]


def test_draw_claims_use_levelness_not_direction():
    """A level fixture (both attacks at mu) supports the draw; a lopsided
    one contradicts it."""
    level = {"home": "A", "away": "B", "stats": {
        "scoringConceding": {"home": {"matches": 10, "scored_avg": 1.45,
                                      "conceded_avg": 1.45},
                             "away": {"matches": 10, "scored_avg": 1.45,
                                      "conceded_avg": 1.45}},
        "recentMatchDetails": {
            "home": [_row("home", 1, 1, d) for d in
                     ("a", "b", "c", "d", "e", "f")],
            "away": [_row("away", 1, 1, d) for d in
                     ("g", "h", "i", "j", "k", "l")]}}}
    t = score(level, result_claim("draw", "win"))
    assert fam(t, "F1")["p"] is not None
    # gap = 0 -> |gap| <= thr/2 -> support band
    assert fam(t, "F1")["p"] >= FAMILY_SUPPORT_P
    # lopsided: rich() venue nets +2.5 -> deep in the contra band
    t2 = score(rich(), result_claim("draw", "win"))
    assert fam(t2, "F5")["p"] <= FAMILY_CONTRA_P


# --------------------------------------------------------------------------- #
# compositions - no_draw / union / htft (plan section 6 special claims)
# --------------------------------------------------------------------------- #
def test_no_draw_votes_are_the_negation_of_the_draw_votes():
    t_draw = score(rich(), result_claim("draw", "win"))
    t_nd = score(rich(), no_draw_claim())
    for rd, rn in zip(t_draw["families"], t_nd["families"]):
        assert rd["family"] == rn["family"]
        if rd["p"] is None:
            assert rn["p"] is None
        else:
            assert rn["p"] == pytest.approx(1.0 - rd["p"], abs=1e-9)
            assert rn["vote"] == -rd["vote"]
        assert rn["evidence"].startswith("negated draw")


def test_no_draw_evidence_shows_the_negated_p():
    t = score(rich(), no_draw_claim())
    for r in t["families"]:
        if r["p"] is not None:
            assert f"negated p_f {r['p']:.2f}" in r["evidence"], r["evidence"]


def test_union_supports_on_either_leg():
    t = score(rich(), union_claim("home", 2.5))
    w = score(rich(), result_claim("home", "win"))
    g = score(rich(), goals_claim("over", 2.5))
    # F7: +1 on the win leg, abstains on the goals leg -> union supports
    assert fam(w, "F7")["vote"] == 1 and fam(g, "F7")["vote"] == 0
    assert fam(t, "F7")["vote"] == 1
    # the evidence string names both legs and the merge
    assert "win:" in fam(t, "F7")["evidence"]
    assert "merged p_f" in fam(t, "F7")["evidence"]


def test_union_contradicts_only_when_both_legs_contradict():
    """Plan: supports if +1 on EITHER and -1 on NEITHER; -1 on one side is
    neither support (forbidden) nor contradiction (needs both) -> abstain."""
    ev = {"home": "Alpha", "away": "Beta", "stats": {
        "scoringConceding": {"home": {"matches": 10, "scored_avg": 0.6,
                                      "conceded_avg": 2.4},
                             "away": {"matches": 10, "scored_avg": 2.2,
                                      "conceded_avg": 0.7}},
        "recentMatchDetails": {
            "home": [_row("home", 0, 3, f"d{i}") for i in range(6)],
            "away": [_row("away", 3, 0, f"e{i}") for i in range(6)]}}}
    w = score(ev, result_claim("home", "win"))
    g = score(ev, goals_claim("over", 2.5))
    u = score(ev, union_claim("home", 2.5))
    saw_split = saw_both = False
    for fid in SF.FAMILIES:
        vw, vg, vu = fam(w, fid)["vote"], fam(g, fid)["vote"], fam(u, fid)["vote"]
        if vw == -1 or vg == -1:
            assert vu != 1, f"{fid}: union supported despite a contradicting leg"
            if vw != -1 or vg != -1:
                saw_split = True
        if vw == -1 and vg == -1:
            assert vu == -1, f"{fid}: both legs contradict -> union must"
            saw_both = True
    # the fixture must actually exercise both branches or the test is hollow
    assert saw_split or saw_both, "fixture produced no contradicting leg"


def test_htft_f9_votes_the_ht_side_and_the_rest_the_ft_side():
    t = score(rich(), htft_claim("home", "away"))
    f9 = fam(t, "F9")
    assert f9["p"] is not None
    assert f9["evidence"].startswith("HT home:")
    for fid in SF.FAMILIES:
        if fid != "F9":
            assert fam(t, fid)["evidence"].startswith("FT away:"), fid
    # F9's own htft branch: home led at HT in 3/6 (rows: 1-0 y, 0-0 n, 2-0 y,
    # 1-1 n, 0-1 n, 1-0 y)
    assert "led at HT in 3/6" in f9["evidence"], f9["evidence"]


def test_htft_f9_draw_side_uses_the_ht_draw_rate():
    t = score(rich(), htft_claim("draw", "away"))
    assert "HT draw" in fam(t, "F9")["evidence"]


# --------------------------------------------------------------------------- #
# empirical_rate (section 4.7 D1 agreement check)
# --------------------------------------------------------------------------- #
def test_empirical_rate_pools_venue_and_recent_rows_for_goals():
    # pooled 12 rows (6+6), O2.5 hits: home totals 2,1,4,3,2,2 -> 2 over
    # (4,3); away totals 2,2,1,3,4,3 -> 3 over; 5/12
    rate = SF.empirical_rate(rich(), goals_claim("over", 2.5))
    assert rate == pytest.approx(5 / 12, abs=1e-9)


def test_empirical_rate_none_below_six_pooled_rows():
    ev = rich()
    ev["stats"]["recentMatchDetails"] = {
        "home": [_row("home", 3, 0, "d1")],
        "away": [_row("away", 3, 0, "d2")]}
    assert SF.empirical_rate(ev, goals_claim("over", 2.5)) is None


def test_empirical_rate_result_is_the_claimed_sides_win_rate():
    # Alpha's own rows: W W W W D W (2-0,1-0,3-1,2-1,1-1,2-0) -> 5 wins / 6;
    # not_lose adds the draw -> 6/6
    rate = SF.empirical_rate(rich(), result_claim("home", "win"))
    assert rate == pytest.approx(5 / 6, abs=1e-9)
    rate_nl = SF.empirical_rate(rich(), result_claim("home", "not_lose"))
    assert rate_nl == pytest.approx(1.0, abs=1e-9)


def test_empirical_rate_btts_is_the_pooled_both_score_rate():
    # home rows both>=1: (3,1),(2,1),(1,1) -> 3; away: (1,1),(1,2),(2,2) -> 3;
    # pooled 6/12
    assert SF.empirical_rate(rich(), btts_claim("yes")) == pytest.approx(6 / 12)
    assert SF.empirical_rate(rich(), btts_claim("no")) == pytest.approx(6 / 12)


def test_empirical_rate_is_none_for_corners_and_cards():
    assert SF.empirical_rate(rich(), corners_claim("over", 9.5)) is None
    assert SF.empirical_rate(rich(), cards_claim("over", 4.5)) is None


def test_empirical_rate_half_goals_counts_ht_and_derived_sh():
    # FH totals (htGf+htGa): home 1,0,2,1,1,1 -> 5 over 0.5; away 1,1,0,2,2,2
    # -> 5; pooled 10/12
    assert SF.empirical_rate(rich(), half_goals_claim("fh", "over", 0.5)) \
        == pytest.approx(10 / 12)
    # SH totals = (gf-htGf)+(ga-htGa): every row >= 1 -> 12/12
    assert SF.empirical_rate(rich(), half_goals_claim("sh", "over", 0.5)) \
        == pytest.approx(1.0)


def test_empirical_rate_team_goals_uses_that_teams_rows():
    # Alpha home rows gf: 2,1,3,2,1,2 -> >1.5: 4/6
    assert SF.empirical_rate(rich(), team_goals_claim("home", "over", 1.5)) \
        == pytest.approx(4 / 6)


# --------------------------------------------------------------------------- #
# score_tally - the mode dispatcher
# --------------------------------------------------------------------------- #
def test_score_tally_directive_runs_the_families(monkeypatch):
    monkeypatch.delenv("ORACLE_SELECTION_MODE", raising=False)
    t = SF.score_tally(rich(), goals_claim("over", 2.5), **LAM)
    assert "families" in t
    assert [r["family"] for r in t["families"]] == list(SF.FAMILIES)


def test_score_tally_legacy_runs_the_eight_blocks(monkeypatch):
    monkeypatch.setenv("ORACLE_SELECTION_MODE", "legacy")
    from . import evidence as E
    t = SF.score_tally(rich(), goals_claim("over", 2.5), **LAM)
    assert "families" not in t
    assert t == E.score_candidate(rich(), goals_claim("over", 2.5), **LAM)


def test_score_tally_legacy_keeps_the_uncomputable_interlock(monkeypatch):
    """Defensive parity: a claim kind the legacy scorer cannot handle still
    gets the neutral interlock + UNCOMPUTABLE_SIGNALS (the WS3 stamp the
    directive path retired)."""
    monkeypatch.setenv("ORACLE_SELECTION_MODE", "legacy")
    t = SF.score_tally(rich(), corners_claim("over", 9.5))
    assert t["c"] == 0 and t["x"] == 0
    assert t["uncomputable"] == "UNCOMPUTABLE_SIGNALS"


def test_score_tally_none_claim_is_neutral():
    t = SF.score_tally(rich(), None)
    assert t["c"] == 0 and t["x"] == 0 and t["families"] == []


def test_score_tally_mu_team_defaults_from_league_goals_mu(monkeypatch):
    monkeypatch.delenv("ORACLE_SELECTION_MODE", raising=False)
    ev = rich()
    ev["leagueGoalsMu"] = 3.4
    t = SF.score_tally(ev, goals_claim("over", 2.5))
    # F6's Poisson uses league gpg = 3.4 (not 2*mu fallback)
    assert f"{SF._p_over(2.5, 3.4):.2f}" in fam(t, "F6")["evidence"]


def test_score_tally_mu_team_falls_back_to_the_global_prior(monkeypatch):
    monkeypatch.delenv("ORACLE_SELECTION_MODE", raising=False)
    t = SF.score_tally(bare(), goals_claim("over", 2.5))
    from .directive import MU_TEAM_FALLBACK
    assert f"{SF._p_over(2.5, 2 * MU_TEAM_FALLBACK):.2f}" in \
        fam(t, "F6")["evidence"]
