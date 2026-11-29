"""Stats-story engine (plan PR 3): story mapping, pricing, arbitration, line pick, band, NO BET, coverage, badges,
and an integration run on the 12 Nov snapshot with synthetic features rows. No network, no files written.

Run: python -m pytest tools/test_hfpts_stats_story.py -q -p no:cacheprovider
"""
import gzip
import json
import sys
from pathlib import Path

import numpy as np
import pytest
from scipy.stats import poisson

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_cs_model as C
from tools import hfpts_pool_v6 as P
from tools import hfpts_stats_story as S

SNAP = Path(__file__).resolve().parent / "testdata" / "v6_engine_2026-11-12.json.gz"
CONTRACT = json.loads((Path(__file__).resolve().parents[1] / "contract" / "method_params.json").read_text(encoding="utf-8"))
SHARES = {"over_2_5": 0.8, "btts": 0.6, "team_scored": 0.9, "clean_sheet": 0.1, "win": 0.7,
          "first_half_goals_over_0_5": 0.7, "match_corners_over_9_5": 0.6, "team_corners_over_4_5": 0.7,
          "match_cards_over_3_5": 0.5, "match_cards_over_4_5": 0.3}


def block(gf=1.6, ga=1.0, n=10, xg_src="proxy_shots", shares=None):
    lt = {"gf": gf, "ga": ga, "xg_for": gf * 0.95, "xg_against": ga * 1.05, "xg_src": xg_src, "shots_for": 13.0,
          "shots_against": 11.0, "sot_for": 4.5, "sot_against": 4.0, "corners_for": 5.5, "corners_against": 4.2,
          "fouls_committed": 11.0, "fouls_drawn": 12.0, "yellow_for": 2.0, "yellow_against": 1.8, "red_for": 0.1,
          "red_against": 0.1}
    lt.update({k + "_n": n for k in list(lt) if k != "xg_src"})
    sh = shares or SHARES
    return {"n": n, "last10": lt, "consistency": {"n": n, "share": dict(sh), "share_n": {k: n for k in sh}},
            "rest": {"days_since_last": 6, "matches_prev_14d": 2}}


def row(nh=10, na=10, **kw):
    return {"div": "E0", "venue_home": block(1.8, 0.9, nh), "venue_away": block(1.1, 1.5, na),
            "referee": {"factor": 1.1, "ref_src": "empirical", "referee": "A Ref"}, "data_version": "abc123@2026-11-10",
            **kw}


@pytest.fixture(scope="module")
def snapshot():
    mp = pytest.MonkeyPatch()
    mp.setenv("ORACLE_V7_MARKETS", "on")            # stats-v1 pool = every registry-gradeable market (plan PR 3.1)
    with gzip.open(SNAP, "rt", encoding="utf-8") as f:
        events = json.load(f)["events"]
    out = [(e, P.price_event_v6(e, routing=False)) for e in events]
    mp.undo()
    return out


def _ba(mn, sel, sp=""):
    return {"market_name": mn, "specifier": sp, "selection_desc": sel}


# ------------------------------------------------------------------ story mapping
@pytest.mark.parametrize("mn,fam,story", [
    ("Over/Under", "goals_totals", "GOALS"), ("Exact Goals", "goal_count", "GOALS"), ("Odd/Even", "odd_even", "GOALS"),
    ("GG/NG", "btts_halves", "BTTS"), ("1st Half - GG/NG", "btts_halves", "BTTS"),
    ("Home O/U", "goals_totals", "TEAM_GOALS"), ("Home Team Clean Sheet", "clean_sheet", "TEAM_GOALS"),
    ("Which Team To Score", "unknown", "TEAM_GOALS"), ("1X2", "result", "RESULT_HANDICAP"),
    ("Handicap", "handicap", "RESULT_HANDICAP"), ("Home Team Win To Nil", "clean_sheet", "RESULT_HANDICAP"),
    ("Home To Win Either Half", "halves", "RESULT_HANDICAP"), ("1st Half - Over/Under", "goals_totals", "HALVES"),
    ("Halftime/Fulltime", "htft", "HALVES"), ("2nd Half - Double Chance", "result", "HALVES"),
    ("Correct Score", "correct_score", "CORRECT_SCORE"), ("Multiscores", "unknown", "CORRECT_SCORE"),
    ("Corners - Over/Under", "corners", "CORNERS"), ("Odd/Even Corners", "odd_even", "CORNERS"),
    ("Total Booking Points", "booking_points", "CARDS"), ("Shots on Target Over/Under", "shots_on_target", "SHOTS"),
    ("Fouls Over/Under", "fouls", "FOULS"), ("Offsides Over/Under", "offsides", "OFFSIDES"),
    ("Player shots", "player_prop", "PLAYER_SHOTS"), ("Player shots", "player_shots", "PLAYER_SHOTS"),
])
def test_story_of_maps_markets_to_the_twelve_stories(mn, fam, story):
    assert S.story_of({"book_as": _ba(mn, "x"), "registry_family": fam}) == (story, None)


@pytest.mark.parametrize("mn,fam", [("1X2 & GG/NG", "combo"), ("Home Team Or Over X.5", "result"),
                                    ("Double Chance & Total", "combo"), ("Next Goal", "goal_order"),
                                    ("Anytime Goalscorer", "player_prop")])
def test_combos_order_and_player_markets_are_logged_only(mn, fam):
    story, why = S.story_of({"book_as": _ba(mn, "x"), "registry_family": fam})
    assert story is None and why


# ------------------------------------------------------------------ pricing
def _ctx(mu=None, G=None):
    m = {"corners": (5.2, 4.1), "cards": (2.0, 1.5), "booking_points": (2.0, 1.5), "shots": (13.0, 10.0),
         "shots_on_target": (4.5, 3.5), "fouls": (11.0, 12.0), "offsides": None,
         "reasons": {"offsides": "no offsides stats in the sidecar event"}}
    m.update(mu or {})
    return {"grid": G if G is not None else C.di_grid(1.5, 1.1, -0.1), "s1": 0.45, "metrics": m, "disp": {}}


def test_count_markets_match_closed_form_poisson():
    ctx = _ctx()
    (w, q), _ = S.price_leg({"book_as": _ba("Corners - Over/Under", "Over 9.5", "total=9.5")}, ctx)
    assert q == 0 and w == pytest.approx(poisson.sf(9, 9.3), abs=1e-6)
    (w, q), _ = S.price_leg({"book_as": _ba("Home Team Total Corners", "Over 10", "total=10")}, ctx)
    assert w == pytest.approx(poisson.sf(10, 5.2), abs=1e-6) and q == pytest.approx(poisson.pmf(10, 5.2), abs=1e-6)
    (w, q), _ = S.price_leg({"book_as": _ba("Total Booking Points", "Over 35.5", "total=35.5")}, ctx)
    assert w == pytest.approx(poisson.sf(3, 3.5), abs=1e-6)              # booking points = 10 x bookings
    (w, _), _ = S.price_leg({"book_as": _ba("1st Half - Total Corners", "Under 4.5", "total=4.5")}, ctx)
    assert w == pytest.approx(poisson.cdf(4, 0.45 * 9.3), abs=1e-6)
    (w, _), _ = S.price_leg({"book_as": _ba("Odd/Even Corners", "Odd")}, ctx)
    k = np.arange(0, 51)
    assert w == pytest.approx(float(poisson.pmf(k[k % 2 == 1], 9.3).sum()), abs=1e-4)


def test_push_aware_count_handicap_and_missing_stat_reason():
    ctx = _ctx()
    (w, q), _ = S.price_leg({"book_as": _ba("Corner Handicap", "Home (-1)", "hcp=-1")}, ctx)
    ph, pa = poisson.pmf(np.arange(26), 5.2), poisson.pmf(np.arange(26), 4.1)
    G = np.outer(ph / ph.sum(), pa / pa.sum())
    D = np.subtract.outer(np.arange(26), np.arange(26))
    assert w == pytest.approx(G[D > 1].sum(), abs=1e-9) and q == pytest.approx(G[D == 1].sum(), abs=1e-9)
    pr, why = S.price_leg({"book_as": _ba("Offsides Over/Under", "Over 3.5", "total=3.5")}, ctx)
    assert pr is None and "offsides" in why


def test_goal_legs_price_from_the_grid():
    G = C.di_grid(1.5, 1.1, -0.1, 0.05, (0.4, 0.4, 0.2))
    I, J = np.meshgrid(np.arange(11), np.arange(11), indexing="ij")
    (w, q), _ = S.price_leg({"book_as": _ba("Over/Under", "Under 2.5", "total=2.5")}, _ctx(G=G))
    assert w == pytest.approx(G[I + J < 2.5].sum()) and q == 0


def test_p_fair_uses_the_same_market_partners():
    idx = {("1", ""): {"outcomes": [{"desc": "Home", "odds": 2.0}, {"desc": "Draw", "odds": 3.4},
                                    {"desc": "Away", "odds": 4.0}]},
           ("18", "total=2.5"): {"outcomes": [{"desc": "Over 2.5", "odds": 1.9}, {"desc": "Under 2.5", "odds": 1.9}]}}
    p, m = S.p_fair_of({"mid": "1", "book_as": _ba("1X2", "Home")}, idx)
    assert m == "shin" and 0.45 < p < 1 / 2.0
    p, m = S.p_fair_of({"mid": "18", "book_as": _ba("Over/Under", "Over 2.5", "total=2.5")}, idx)
    assert m == "proportional" and p == pytest.approx(0.5)


# ------------------------------------------------------------------ line pick and arbitration
def test_best_line_takes_highest_chance_then_delta_p_within_three_points():
    c = [{"p_stats": 0.80, "delta_p": 0.01}, {"p_stats": 0.78, "delta_p": 0.06}, {"p_stats": 0.70, "delta_p": 0.20}]
    assert S.best_line(c, 0.03) is c[1]
    assert S.best_line(c, 0.0) is c[0] and S.best_line([], 0.03) is None


def test_arbitration_clear_lead_vs_close_call():
    lines = {"GOALS": {"delta_p": 0.01}, "CORNERS": {"delta_p": 0.08}}
    assert S.arbitrate(["GOALS", "CORNERS"], 0.15, lines, 0.10) == ["GOALS", "CORNERS"]     # lead >= 0.10 wins
    assert S.arbitrate(["GOALS", "CORNERS"], 0.05, lines, 0.10) == ["CORNERS", "GOALS"]     # close: bigger delta_p
    lines["GOALS"]["delta_p"] = 0.09
    assert S.arbitrate(["GOALS", "CORNERS"], 0.05, lines, 0.10) == ["GOALS", "CORNERS"]
    assert S.arbitrate(["GOALS", "CORNERS"], 0.05, {"CORNERS": {"delta_p": 0.0}}, 0.10)[0] == "CORNERS"


def test_band_and_correct_score_band():
    band = S._cfg(CONTRACT)[1]
    # owner 2026-11-28: the floor no longer filters the story pick (1.01 = any bookable price),
    # the cap is 10.00; Correct Score keeps its own 15.00 cap.
    assert S.band_of({"mid": "18"}, band) == (1.01, 5.00)
    assert S.band_of({"mid": "551"}, band) == (1.01, 15.00)
    assert S.band_of({"mid": "45", "story": "CORRECT_SCORE"}, band) == (1.01, 15.00)
    assert S.band_of({"mid": "x", "story": "HALVES", "book_as": _ba("1st Half - Correct Score", "1:0")}, band) == (1.01, 15.00)
    assert not S.in_band({"mid": "18", "odds": 1.00}, band) and S.in_band({"mid": "18", "odds": 1.01}, band)
    # the two 1.25 legs on the owner's 2026-11-28 board: refused by the old 1.26 floor, admitted now
    assert S.in_band({"mid": "18", "odds": 1.25}, band) and S.in_band({"mid": "18", "odds": 5.0}, band)
    assert not S.in_band({"mid": "18", "odds": 5.01}, band)


def test_market_floors_still_resolve_by_id_family_and_no_longer_raise_the_floor():
    # owner 2026-11-23 (fix plan issue 14): by market id family + specifier + side, never by name text.
    # owner 2026-11-28: those floors now sit at the base (1.01), so no market is special-cased above it.
    band = S._cfg(CONTRACT)[1]
    o15 = {"mid": "18", "book_as": _ba("Over/Under", "Over 1.5", "total=1.5")}
    assert S.floor_key(o15) == "goals_over_1_5" and S.band_of(o15, band) == (1.01, 5.00)
    assert S.in_band(dict(o15, odds=1.01), band) and not S.in_band(dict(o15, odds=1.00), band)
    for mid, mn in (("19", "Home O/U"), ("20", "Away O/U")):
        t05 = {"mid": mid, "book_as": _ba(mn, "Over 0.5", "total=0.5"), "odds": 1.01}
        assert S.floor_key(t05) == "team_over_0_5" and S.in_band(t05, band)
    o25 = {"mid": "18", "book_as": _ba("Over/Under", "Over 2.5", "total=2.5"), "odds": 1.22}
    u15 = {"mid": "18", "book_as": _ba("Over/Under", "Under 1.5", "total=1.5"), "odds": 1.22}
    h1 = {"mid": "68", "book_as": _ba("1st Half - Over/Under", "Over 1.5", "total=1.5"), "odds": 1.22}
    named = {"mid": "999", "book_as": _ba("Over/Under", "Over 1.5", "total=1.5"), "odds": 1.22}   # name alone: no
    assert not any(S.floor_key(x) for x in (o25, u15, h1, named))
    assert all(S.in_band(x, band) for x in (o25, u15, h1, named))
    # the 2026-11-23 per-market floor still works when a contract sets one
    assert S.band_of(o15, dict(band, market_floors={"goals_over_1_5": 1.20})) == (1.20, 5.00)


def test_story_scores_are_between_zero_and_one_and_weights_apply():
    r = row()
    sig = S.story_signals(r, dict(C.LEAGUE_DEFAULTS), 0.11, 0.45)
    scores, unscored = S.story_scores(sig, r, {}, {})
    assert all(0 <= v <= 1 for v in scores.values()) and "PLAYER_SHOTS" in unscored and "OFFSIDES" in unscored
    w = {"GOALS": {"combined_xg": 1.0, "xga_weakness": 0.0, "shot_pace": 0.0}}
    only = S.story_scores(sig, r, {}, w)[0]["GOALS"]
    assert only == pytest.approx(max(S.percentile(sig["GOALS"]["combined_xg"]), 1 - S.percentile(
        sig["GOALS"]["combined_xg"])) * S.consistency(r, "GOALS"), abs=1e-4)
    assert S.percentile(1.0) == pytest.approx(0.5) and S.percentile(1.2, [0.8, 1.0, 1.2, 1.4]) == pytest.approx(2 / 3)


# ------------------------------------------------------------------ analyse_fixture
def test_insufficient_stats_is_no_bet_only_without_any_team_data(snapshot):
    e, legs = snapshot[2]
    out = S.analyse_fixture(e, legs, row(nh=0), CONTRACT)
    assert out["chosen"] is None and out["no_bet_reason"].startswith("insufficient stats")
    few = S.analyse_fixture(e, legs, row(nh=3, na=2), CONTRACT)      # owner 22 Nov: a small sample is still analysed
    assert not (few["no_bet_reason"] or "").startswith("insufficient stats")
    assert all(l.get("stats_skip_reason") for l in out["legs"])
    out = S.analyse_fixture(e, legs, None, CONTRACT)
    assert out["chosen"] is None and "insufficient stats" in out["no_bet_reason"]


def test_none_event_and_unusable_odds_do_not_crash(snapshot):
    e, legs = snapshot[2]
    out = S.analyse_fixture(None, [], row(), CONTRACT)
    assert out["chosen"] is None and out["no_bet_reason"]
    bad = [dict(l, odds=o) for l, o in zip(legs[:3], (None, "-", 1.0))]
    out = S.analyse_fixture(e, bad, row(), CONTRACT)
    assert all(l.get("stats_skip_reason") for l in out["legs"])


def test_fixture_with_only_combo_legs_is_no_bet(snapshot):
    """Owner 2026-11-28: combos are selectable. The old behaviour (never picked) is still reachable
    by turning pick_combos off, and that is what this fixture pins."""
    e, legs = snapshot[2]
    combos = [l for l in legs if S.story_of(l)[0] is None and S.story_of(l, True)[0] is not None]
    assert combos
    off = dict(CONTRACT, slips=dict(CONTRACT["slips"],
                                    stats=dict(CONTRACT["slips"]["stats"], pick_combos=False)))
    out = S.analyse_fixture(e, combos, row(), off)
    assert out["chosen"] is None
    assert all("never picked" in (l.get("stats_skip_reason") or "") for l in out["legs"])
    # with combos on, the same legs carry a story and are no longer refused for being combos
    live = S.analyse_fixture(e, combos, row(), CONTRACT)
    assert all("never picked" not in (l.get("stats_skip_reason") or "") for l in live["legs"])
    assert any(l.get("story") in S.STORIES for l in live["legs"])


def test_leg_fields_badges_and_coverage(snapshot):
    e, legs = max(snapshot, key=lambda x: len(x[1]))
    out = S.analyse_fixture(e, legs, row(), CONTRACT)
    priced = [l for l in out["legs"] if l.get("p_stats") is not None]
    assert priced and out["chosen"]
    bars = {"main": 0.03, "niche": 0.04, "player": 0.07}
    for l in priced:
        assert 0 <= l["p_stats"] <= 1 and l["data_version"] == "abc123@2026-11-10" and l["xg_src"]["home"]
        assert l["ev"] == pytest.approx(l["odds"] * l["p_stats_win"] + l["p_stats_push"] - 1, abs=1e-5 * l["odds"])
        if l.get("delta_p") is not None:
            raw_edge = l["p_stats_raw"] - l["p_fair"] if l.get("p_fair") is not None else l["delta_p"]
            assert l["badge_value"] == (raw_edge >= 0.04)
        assert l["badge_ev"] == (l["ev"] >= bars[S.TIER_OF.get(l["story"], "niche")])
        assert l["story_scores"] == out["story_scores"] and isinstance(l["evidence_lines"], list)
    ch = out["chosen"]
    assert ch["evidence_lines"] and all(isinstance(x, str) for x in ch["evidence_lines"])
    cov = out["coverage"]
    ids = {str(m["id"]) for m in e["odds"]["allMarkets"]}
    assert cov["total"] == len(ids) == cov["n_scored"] + cov["n_logged_only"]
    assert set(cov["scored"]) | set(cov["logged_only"]) == ids and not set(cov["scored"]) & set(cov["logged_only"])
    assert all(v in S.STORIES for v in cov["scored"].values())


def test_integration_every_fixture_has_a_pick_or_a_reason_and_band_holds(snapshot):
    band = S._cfg(CONTRACT)[1]
    n_chosen = 0
    for k, (e, legs) in enumerate(snapshot):
        r = row(nh=0 if k == 0 else 10)
        out = S.analyse_fixture(e, legs, r, CONTRACT)
        assert (out["chosen"] is None) != (out["no_bet_reason"] is None)
        if k == 0:
            assert out["no_bet_reason"].startswith("insufficient stats")
        ch = out["chosen"]
        if ch:
            n_chosen += 1
            lo, hi = S.band_of(ch, band)
            assert lo <= ch["odds"] <= hi and ch["odds"] > 1.0   # owner 2026-11-28: the floor is the band itself
            assert ch["odds"] <= 5.0 or ch["story"] == "CORRECT_SCORE" or str(ch["mid"]) == "551"
            assert S.story_of(ch)[0] == ch["story"] and ch["story"] not in (None, "PLAYER_SHOTS")
            assert not ch.get("stats_skip_reason") and ch["p_stats"] is not None
            assert "&" not in ch["book_as"]["market_name"]
        cov = out["coverage"]
        assert cov["total"] == len({str(m["id"]) for m in e["odds"]["allMarkets"]}) == cov["n_scored"] + cov["n_logged_only"]
    assert n_chosen >= len(snapshot) - 1


def test_fitted_params_file_changes_the_grid(snapshot):
    e, legs = snapshot[3]
    prm = {"leagues": {"E0": {"M2": dict(C.M0, p=0.12, theta=[0.6, 0.3, 0.1]), "h1_share": 0.42,
                              "avg": dict(C.LEAGUE_DEFAULTS, goals_home=1.6)}}, "pooled": {}, "count_disp": {"corners": 0.05}}
    a = S.analyse_fixture(e, legs, row(), CONTRACT)
    b = S.analyse_fixture(e, legs, row(), CONTRACT, cs_params=prm)
    assert a["metrics"]["h1_share"] == 0.45 and b["metrics"]["h1_share"] == 0.42
    pa = {l["key"]: l["p_stats"] for l in a["legs"] if l.get("p_stats") is not None}
    pb = {l["key"]: l["p_stats"] for l in b["legs"] if l.get("p_stats") is not None}
    assert pa.keys() == pb.keys() and any(abs(pa[k] - pb[k]) > 1e-4 for k in pa)
