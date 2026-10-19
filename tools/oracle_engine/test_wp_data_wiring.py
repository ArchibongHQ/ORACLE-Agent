"""§23.12 (2026-10-17.1, PR C WS7/WS8) wiring the new scraped data into selection.

Expected values are HAND-COMPUTED literals (contract values: season_shrink_k 4,
season_hfa (1.08, 0.93), lambda_floor 0.12, table_ppg_coef 0.55,
table_home_const 0.25, venue_min_played 3), never recomputed with the helper
under test. The verifier mirror is ``tools/oracle_verify/test_method_v23_11.py``.
"""
from __future__ import annotations

import copy
import gzip
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from . import analyst as AN
from . import directive_select as D
from . import market_sop as MS
from . import source_families as SF
from .directive import METHOD_PARAMS

NOW = datetime(2026, 10, 17, 12, 0, tzinfo=timezone.utc)
FAM = METHOD_PARAMS["families"]
ROOT = Path(__file__).resolve().parents[2]
SIDECAR_1009 = ROOT / "docs" / "evidence" / "directive" / "2026-10-09" / "sportybet_sidecar_2026-10-09.json.gz"


def _ev(**stats):
    return {"stats": stats}


def _venue_ev(nh=20, gfh=30, gah=24, na=20, gfa=24, gaa=30):
    return _ev(standings={"home": {"venue": {"home": {"played": nh, "gf": gfh, "ga": gah, "points": 30}}},
                          "away": {"venue": {"away": {"played": na, "gf": gfa, "ga": gaa, "points": 20}}}})


# ── E1 SeasonVenue ───────────────────────────────────────────────────────────

def test_season_venue_not_applicable_without_venue_block():
    fams, why = SF.build_families(_ev(), 1.3, NOW)
    assert SF.SEASON_VENUE not in fams
    assert "venue" in why[SF.SEASON_VENUE]


def test_season_venue_below_min_played_is_absent():
    fams, why = SF.build_families(_venue_ev(nh=2), 1.3, NOW)
    assert SF.SEASON_VENUE not in fams and why[SF.SEASON_VENUE].startswith("venue played <")


def test_season_venue_does_not_double_count_home_advantage():
    # Average teams: home side scores 1.5 / concedes 1.2 at home, away side
    # scores 1.2 / concedes 1.5 away, mu 1.35 (mu*hfa = 1.458 / 1.2555).
    # Home-team goals shrink to 1.458: (1.5*20 + 1.458*4)/24 = 1.493; away-team
    # goals to 1.2555: (1.2*20 + 1.2555*4)/24 = 1.20925. lh = 1.493^2/1.458 =
    # 1.528840, la = 1.20925^2/1.2555 = 1.164704. (Applying hfa again would give 1.7405.)
    sv = SF.build_families(_venue_ev(), 1.35, NOW)[0][SF.SEASON_VENUE]
    assert sv["lh"] == pytest.approx(1.528840, abs=1e-6)
    assert sv["la"] == pytest.approx(1.164704, abs=1e-6)
    assert sv["w"] == pytest.approx(0.45)          # venue_weight * min(20, 20, 7.5)/7.5
    assert sv["n"] == 20


def test_season_venue_large_sample_recovers_the_truth():
    # n = 10000 (shrink ~ none): 1.5*1.5/(1.35*1.08) = 1.543210, 1.2*1.2/(1.35*0.93) = 1.146953
    sv = SF.build_families(_venue_ev(10000, 15000, 12000, 10000, 12000, 15000), 1.35, NOW)[0][SF.SEASON_VENUE]
    assert sv["lh"] == pytest.approx(1.5432, abs=2e-3) and sv["la"] == pytest.approx(1.1470, abs=2e-3)
    assert "rates" not in sv                        # no unused venue rates (fix 10)


def _avg_venue_ev(n, mu=1.35):
    # League-average sides WITH the contract home edge: the home side's home
    # GF and the away side's away GA = mu*1.08 = 1.458 per game; the away
    # side's away GF and the home side's home GA = mu*0.93 = 1.2555 per game.
    return _venue_ev(n, 1.458 * n, 1.2555 * n, n, 1.2555 * n, 1.458 * n)


@pytest.mark.parametrize("n", [3, 8])
def test_season_venue_keeps_home_advantage_on_small_samples(n):
    # Audit 2026-10-18: shrinking to mu then dividing by mu*hfa gave
    # lh 1.337 < la 1.366 at n=3 (and 1.387 / 1.319 at n=8). Each rate already
    # equals its venue-adjusted prior, so shrink leaves it unchanged:
    # lh = 1.458*1.458/1.458 = 1.458, la = 1.2555*1.2555/1.2555 = 1.2555.
    sv = SF.fam_season_venue(_avg_venue_ev(n), 1.35)
    assert sv["lh"] == pytest.approx(1.458, abs=1e-9)
    assert sv["la"] == pytest.approx(1.2555, abs=1e-9)
    assert sv["lh"] > sv["la"]


@pytest.mark.parametrize("n", [3, 8, 20])
def test_season_venue_engine_matches_verifier(n):
    from tools.oracle_verify import method as VM
    from tools.oracle_verify.data import load_params
    for ev in (_avg_venue_ev(n), _venue_ev(n, 2 * n, n, n, n, 2 * n)):
        e = SF.fam_season_venue(ev, 1.35)
        v = VM.build_families(ev, 1.35, load_params(), NOW.timestamp(), wiring=True)[0]["SeasonVenue"]
        assert (e["lh"], e["la"], e["w"], e["n"]) == pytest.approx((v["lh"], v["la"], v["w"], v["n"]), abs=1e-12)


def test_season_venue_counts_as_one_source_with_season():
    assert SF.independent_sources([SF.SEASON, SF.SEASON_VENUE]) == 1
    assert SF.independent_sources([SF.SEASON_VENUE, SF.RECENT]) == 2
    assert SF.independent_sources([SF.SEASON, SF.SEASON_VENUE, SF.RECENT]) == 2


# ── E1 Table venue PPG ───────────────────────────────────────────────────────

def _table_ev(venue_played):
    return _ev(standings={
        "home": {"played": 6, "gf": 6, "ga": 8, "points": 6,
                 "venue": {"home": {"played": venue_played, "points": 2.5 * venue_played}}},
        "away": {"played": 6, "gf": 10, "ga": 10, "points": 12,
                 "venue": {"away": {"played": venue_played, "points": 0.5 * venue_played}}},
    })


def test_table_uses_venue_ppg_without_home_const():
    # Season (mu 1.3): T = 2.849649. Venue PPG 2.5 v 0.5 -> sup = 0.55*2.0 = 1.1 (no 0.25 home const):
    # lh = (T+1.1)/2 = 1.974825, la = (T-1.1)/2 = 0.874825.
    t = SF.build_families(_table_ev(4), 1.3, NOW)[0][SF.TABLE]
    assert t["lh"] == pytest.approx(1.974825, abs=1e-6) and t["la"] == pytest.approx(0.874825, abs=1e-6)


def test_table_venue_ppg_below_min_played_falls_back_to_overall():
    # venue played 2 < 3 -> overall PPG 1.0 v 2.0: sup = 0.55*(-1.0) + 0.25 = -0.3
    # lh = (2.849649-0.3)/2 = 1.274825, la = 1.574825.
    t = SF.build_families(_table_ev(2), 1.3, NOW)[0][SF.TABLE]
    assert t["lh"] == pytest.approx(1.274825, abs=1e-6) and t["la"] == pytest.approx(1.574825, abs=1e-6)


def test_table_venue_ppg_zero_is_used_not_falsy():
    ev = _table_ev(4)
    ev["stats"]["standings"]["away"]["venue"]["away"]["points"] = 0
    # sup = 0.55*(2.5 - 0.0) = 1.375 -> lh = (2.849649+1.375)/2 = 2.112325
    t = SF.build_families(ev, 1.3, NOW)[0][SF.TABLE]
    assert t["lh"] == pytest.approx(2.112325, abs=1e-6)


# ── profile gating (fix 4) ───────────────────────────────────────────────────

def _full_new_keys_ev():
    ev = _venue_ev()
    st = ev["stats"]
    st["standings"]["home"].update(played=20, gf=40, ga=30, points=30)
    st["standings"]["away"].update(played=20, gf=30, ga=40, points=20)
    st["league"] = {"matches": 40, "goals_ft_avg": 3.0, "conversion": 0.3, "over": {"2.5": 0.7}}
    st["possessionValue"] = {"home": {"shots_on_target_avg": 4, "goals_conceded_avg": 0.6, "matches": 10},
                             "away": {"shots_on_target_avg": 4, "goals_conceded_avg": 2.4, "matches": 10}}
    st["seasonHalves"] = {"home": {"goals_p1": 9, "goals_p2": 11, "matches": 10},
                          "away": {"goals_p1": 9, "goals_p2": 11, "matches": 10}}
    st["overunder"] = {"home": {"over25_pct": 0.6}, "away": {"over25_pct": 0.4}}
    return ev


def test_wiring_off_builds_none_of_the_new_hooks():
    ev = _full_new_keys_ev()
    fams, why = SF.build_families(ev, 1.35, NOW, wiring=False)
    assert SF.SEASON_VENUE not in fams and SF.SHOTS_PROXY not in fams
    assert SF.SEASON_VENUE not in why and SF.SHOTS_PROXY not in why
    assert fams[SF.SEASON]["rates"][2.5] == pytest.approx(0.5)     # no league prior
    assert SF.fh_share(ev, wiring=False) == pytest.approx(0.44)      # prior only (no rows)
    # slate estimate (40+30)/(2*20) = 1.75 on both rows, never the direct 3.0/2 = 1.5
    assert SF.league_mu([dict(ev, leagueId="L")], "leagueId", wiring=False)[0]["L"] == pytest.approx(1.75)
    assert SF.league_mu([dict(ev, leagueId="L")], "leagueId")[0]["L"] == pytest.approx(1.5)


def test_league_rate_prior_on_season_rates():
    # team mean 0.5 shrunk on n = 20 toward league 0.7 with k = 4: (0.5*20 + 0.7*4)/24 = 0.533333
    fams, _ = SF.build_families(_full_new_keys_ev(), 1.35, NOW)
    assert fams[SF.SEASON]["rates"][2.5] == pytest.approx(0.533333, abs=1e-6)


def _sidecar_events():
    with gzip.open(SIDECAR_1009, "rt", encoding="utf-8") as fh:
        doc = json.load(fh)
    return doc["events"] if isinstance(doc, dict) else doc


def _inject(events):
    """Every new PR C key on every event (what a re-scraped sidecar would carry)."""
    out = copy.deepcopy(events)
    for ev in out:
        st = ev.setdefault("stats", None) or {}
        ev["stats"] = st
        for side, venue in (("home", "home"), ("away", "away")):
            row = (st.get("standings") or {}).get(side)
            if isinstance(row, dict):
                row["venue"] = {venue: {"played": 5, "gf": 9, "ga": 3, "points": 13}}
        st["league"] = {"matches": 99, "goals_ft_avg": 3.4, "conversion": 0.33, "corners_avg": 11.0,
                        "over": {"1.5": 0.9, "2.5": 0.7, "3.5": 0.4}}
        st["seasonHalves"] = {s: {"goals_p1": 3, "goals_p2": 9, "matches": 10} for s in ("home", "away")}
        st["availability"] = {"home": {"keyPlayerPresent": 0, "missing_usual_starters": 4}}
        st["conditions"] = {"wind_kmh": 60, "travel_km": 3000}
        st["teamProfiles"] = {"away": {"manager_days": 3}}
        # [WS8 2026-10-17] the Recent10 rows and the statscoverage "league lacks X" flags are new keys too.
        st["recentMatchDetails_long"] = {s: [{"cf": 9.0, "ca": 9.0, "date": "01/10/26"} for _ in range(12)]
                                         for s in ("home", "away")}
        ev["statscoverage"] = {**(ev.get("statscoverage") or {}), "leaguetable": False, "formtable": False,
                               "headtohead": False, "complexstat": False}
        st["scoringConceding"] = {s: {s: {"failed_to_score_rate": 0.9, "clean_sheet_rate": 0.9, "matches": 10}}
                                  for s in ("home", "away")}
        for side in ("home", "away"):
            pv = (st.setdefault("possessionValue", {}) or {}).setdefault(side, {})
            pv.update(matches=12, shots_on_target_avg=5.0, goals_conceded_avg=1.1)
        for side in ("home", "away"):
            x = (ev.get("xg") or {}).get(side)
            if isinstance(x, dict):
                x.update(npxgf=0.1, npxga=3.0)
    return out


@pytest.mark.skipif(not SIDECAR_1009.is_file(), reason="frozen 10-09 sidecar not present")
def test_reference_replay_is_byte_identical_whatever_new_keys_exist():
    events = _sidecar_events()
    now = datetime(2026, 10, 9, 14, 25, tzinfo=timezone.utc)
    base = D.run_method(copy.deepcopy(events), now, profile="reference")
    injected = D.run_method(_inject(events), now, profile="reference")
    assert json.dumps(base, sort_keys=True, default=str) == json.dumps(injected, sort_keys=True, default=str)


# ── E3 direct league baseline ────────────────────────────────────────────────

def test_direct_league_mu_used_when_matches_clear_threshold():
    mus, gmu, _ = SF.league_mu([{"leagueId": "L1", "stats": {"league": {"matches": 40, "goals_ft_avg": 3.0}}}],
                               "leagueId")
    assert mus["L1"] == 1.5 and gmu == 1.5


def test_direct_league_mu_below_threshold_is_ignored():
    mus, _, _ = SF.league_mu([{"leagueId": "L1", "stats": {"league": {"matches": 5, "goals_ft_avg": 3.0}}}],
                             "leagueId")
    assert "L1" not in mus


def test_direct_league_mu_overrides_slate_estimate():
    events = [
        {"leagueId": "L1", "stats": {"league": {"matches": 40, "goals_ft_avg": 3.0}}},
        {"leagueId": "L1", "stats": {"standings": {
            "home": {"played": 10, "gf": 30, "ga": 30}, "away": {"played": 10, "gf": 30, "ga": 30}}}},
    ]
    assert SF.league_mu(events, "leagueId")[0]["L1"] == 1.5


# ── E6 ShotsProxy ────────────────────────────────────────────────────────────

def _shots_ev(gca_h=0.6, gca_a=2.4):
    return _ev(league={"conversion": 0.3},
               possessionValue={"home": {"shots_on_target_avg": 4.0, "goals_conceded_avg": gca_h, "matches": 10},
                                "away": {"shots_on_target_avg": 4.0, "goals_conceded_avg": gca_a, "matches": 10}})


def test_shots_proxy_uses_opponent_defence_and_home_advantage():
    # Equal SoT 4.0, conv 0.3, mu 1.35. raw_h = 4*0.3*(2.4/1.35)*1.08 = 2.304,
    # raw_a = 4*0.3*(0.6/1.35)*0.93 = 0.496; shrink n=10, k=4 to mu*hfa
    # (1.458 / 1.2555): lh = (23.04+5.832)/14 = 2.062286, la = (4.96+5.022)/14 = 0.713.
    sp = SF.build_families(_shots_ev(), 1.35, NOW)[0][SF.SHOTS_PROXY]
    assert sp["lh"] == pytest.approx(2.062286, abs=1e-6) and sp["la"] == pytest.approx(0.713, abs=1e-9)
    assert sp["w"] == FAM["shots_proxy_weight"] and sp["n"] == 10


def test_shots_proxy_is_asymmetric_on_equal_shots():
    sp = SF.fam_shots_proxy(_shots_ev(), 1.35)
    assert sp["lh"] > 2 * sp["la"]
    flipped = SF.fam_shots_proxy(_shots_ev(gca_h=2.4, gca_a=0.6), 1.35)
    assert flipped["la"] > flipped["lh"] * 0.95      # the away side now faces the leaky defence


def test_shots_proxy_keeps_home_advantage_for_average_sides():
    # League-average sides: SoT 4.5 x conv 0.3 = 1.35 = mu, GCA = mu. raw_h =
    # 1.35*1.08 = 1.458 and raw_a = 1.35*0.93 = 1.2555 already equal their
    # mu*hfa priors, so the shrink (n = 5) leaves them unchanged (the old mu
    # target squashed them to 1.4211 / 1.2896).
    ev = _ev(league={"conversion": 0.3},
             possessionValue={s: {"shots_on_target_avg": 4.5, "goals_conceded_avg": 1.35, "matches": 5}
                              for s in ("home", "away")})
    sp = SF.fam_shots_proxy(ev, 1.35)
    assert sp["lh"] == pytest.approx(1.458, abs=1e-9) and sp["la"] == pytest.approx(1.2555, abs=1e-9)
    from tools.oracle_verify import method as VM
    from tools.oracle_verify.data import load_params
    v = VM.build_families(ev, 1.35, load_params(), NOW.timestamp(), wiring=True)[0]["ShotsProxy"]
    assert (sp["lh"], sp["la"]) == pytest.approx((v["lh"], v["la"]), abs=1e-12)


def test_shots_proxy_not_applicable_without_league_conversion():
    ev = _shots_ev()
    del ev["stats"]["league"]
    fams, why = SF.build_families(ev, 1.3, NOW)
    assert SF.SHOTS_PROXY not in fams and "conversion" in why[SF.SHOTS_PROXY]


def test_shots_proxy_not_applicable_with_real_xg():
    ev = _shots_ev()
    ev["xg"] = {"home": {"src": "understat", "xgf": 1.4, "xga": 1.1},
                "away": {"src": "understat", "xgf": 1.2, "xga": 1.3}}
    assert SF.SHOTS_PROXY not in SF.build_families(ev, 1.3, NOW)[0]


def test_shots_proxy_below_min_matches_is_absent():
    ev = _shots_ev()
    ev["stats"]["possessionValue"]["home"]["matches"] = 3
    assert SF.SHOTS_PROXY not in SF.build_families(ev, 1.3, NOW)[0]


# ── E11 npxG preference ──────────────────────────────────────────────────────

def test_xg_prefers_npxg_when_both_halves_exist():
    ev = _ev()
    ev["xg"] = {"home": {"src": "understat", "xgf": 9.0, "xga": 9.0, "npxgf": 1.5, "npxga": 1.0},
                "away": {"src": "understat", "xgf": 9.0, "xga": 9.0, "npxgf": 1.2, "npxga": 1.4}}
    # lh = 1.5*1.4/1.3*1.08 = 1.744615, la = 1.2*1.0/1.3*0.93 = 0.858462
    xg = SF.build_families(ev, 1.3, NOW)[0][SF.XG]
    assert xg["lh"] == pytest.approx(1.744615, abs=1e-6) and xg["la"] == pytest.approx(0.858462, abs=1e-6)


def test_xg_npxgf_without_npxga_keeps_xgf_xga():
    ev = _ev()
    ev["xg"] = {"home": {"src": "fbref", "xgf": 1.5, "xga": 1.0, "npxgf": 0.1},
                "away": {"src": "fbref", "xgf": 1.2, "xga": 1.4, "npxgf": 0.1}}
    assert SF.build_families(ev, 1.3, NOW)[0][SF.XG]["lh"] == pytest.approx(1.744615, abs=1e-6)


def test_xg_rejects_proxy_src_even_with_npxg():
    ev = _ev()
    ev["xg"] = {"home": {"src": "gismo-proxy", "npxgf": 1.5, "npxga": 1.0},
                "away": {"src": "Gismo-Proxy", "npxgf": 1.2, "npxga": 1.4}}
    assert SF.XG not in SF.build_families(ev, 1.3, NOW)[0]


# ── E2 season first-half share ───────────────────────────────────────────────

def test_fh_share_prefers_season_halves():
    ev = _ev(seasonHalves={"home": {"goals_p1": 5, "goals_p2": 7, "matches": 10},
                           "away": {"goals_p1": 4, "goals_p2": 4, "matches": 10}})
    assert SF.season_fh_share(ev) == pytest.approx(9 / 20)
    assert SF.fh_share(ev) == pytest.approx(0.45)


def test_fh_share_falls_back_when_season_halves_thin():
    ev = _ev(seasonHalves={"home": {"goals_p1": 6, "goals_p2": 6, "matches": 2},
                           "away": {"goals_p1": 4, "goals_p2": 4, "matches": 10}})
    assert SF.season_fh_share(ev) is None
    assert SF.fh_share(ev) == pytest.approx(0.44)          # the prior: no rows


def test_fh_share_does_not_use_the_league_block():
    assert SF.season_fh_share(_ev(league={"matches": 40, "goals_p1_avg": 1.2, "goals_p2_avg": 1.8})) is None


# ── Context signals (display/votes-only, w = 0) ──────────────────────────────

def _sig(ev):
    return dict(SF.context_signals(ev))


def test_context_no_signals_on_empty_event():
    assert SF.context_signals(_ev()) == []


@pytest.mark.parametrize("ev,name,side", [
    (_ev(positionHistory={"home": {"trend_last5": 6}, "away": {"trend_last5": 1}}), "trend", "home"),
    (_ev(form={"home": {"streak": 4}, "away": {"streak": -1}}), "streak", "home"),
    (_ev(conditions={"travel_km": 2000}), "travel", "home"),
    (_ev(conditions={"altitude_m": 1800, "away_home_altitude_m": 100}), "altitude", "home"),
    (_ev(possessionValue={"home": {"possession_pct_avg": 45.0}, "away": {"possession_pct_avg": 60.0}}),
     "dominance", "away"),
    (_ev(congestion={"home": {"rotation_risk": True}}), "rotation", "away"),
    (_ev(teamProfiles={"away": {"manager_days": 10}}), "new_manager", "home"),
    (_ev(teamInfo={"home": {"manager_days": 5}}), "new_manager", "away"),
    (_ev(availability={"home": {"missing_usual_starters": 0}, "away": {"missing_usual_starters": 3}}),
     "missing_starters", "home"),
    (_ev(availability={"home": {"keyPlayerPresent": 0}, "away": {"keyPlayerPresent": 1}}), "key_player", "away"),
])
def test_context_signal_fires(ev, name, side):
    assert _sig(ev).get(name) == side


@pytest.mark.parametrize("ev,name", [
    (_ev(positionHistory={"home": {"trend_last5": 3}, "away": {"trend_last5": 1}}), "trend"),
    (_ev(conditions={"altitude_m": 1800, "away_home_altitude_m": 900}), "altitude"),
    (_ev(teamProfiles={"away": {"manager_days": 31}}), "new_manager"),
    (_ev(form={"home": {"streak": 2}, "away": {"streak": -1}}), "streak"),
])
def test_context_signal_does_not_fire(ev, name):
    assert name not in _sig(ev)


def test_context_press_fires_to_lower_ppda():
    ev = _ev()
    ev["xg"] = {"home": {"ppda": 6.0}, "away": {"ppda": 3.5}}
    assert _sig(ev).get("press") == "away"


def test_stats_availability_is_primary_over_event_block():
    ev = _ev(availability={"home": {"keyPlayerPresent": 1}})
    ev["availability"] = {"home": {"keyPlayerPresent": 0, "idx": 3}}
    assert SF.availability_side(ev, "home") == {"keyPlayerPresent": 1, "idx": 3}


def test_fam_context_new_signals_disagree_is_not_applicable():
    ev = _ev(positionHistory={"home": {"trend_last5": 6}, "away": {"trend_last5": 0}},
             congestion={"home": {"rotation_risk": True}})            # trend->home, rotation->away
    assert SF.fam_context(ev, {"lh": 1.4, "la": 1.1}) is None


def test_fam_context_agreeing_new_signals_tilt():
    ev = _ev(conditions={"travel_km": 2000}, teamProfiles={"away": {"manager_days": 3}})
    fam = SF.fam_context(ev, {"lh": 1.4, "la": 1.1})
    # two signals -> t = 1 + 0.05*2 = 1.1: lh = 1.54, la = 1.0
    assert fam["lh"] == pytest.approx(1.54) and fam["la"] == pytest.approx(1.0)
    assert fam["w"] == 0.0


# ── E9 conditions vote (detail only) ─────────────────────────────────────────

def test_conditions_under_vote_inputs():
    assert SF.conditions_under_vote(_ev(conditions={"wind_kmh": 55})) is True
    assert SF.conditions_under_vote(_ev(conditions={"weather_code": "Heavy Rain"})) is True
    assert SF.conditions_under_vote(_ev()) is False
    assert SF.conditions_under_vote(_ev(conditions={"wind_kmh": 10})) is False


def _rows(gf, ga, venue="home", n=5):
    return [{"venue": venue, "gf": gf, "ga": ga} for _ in range(n)]


def test_conditions_never_change_the_under_verdict():
    ev = _ev(recentMatchDetails={"home": _rows(2, 1), "away": _rows(2, 1, "away")})   # no season gap -> na
    calm = MS.screen({"market_id": "ou_u35", "fair": None}, ev, None)
    ev["stats"]["conditions"] = {"wind_kmh": 70}
    windy = MS.screen({"market_id": "ou_u35", "fair": None}, ev, None)
    assert MS._rule_under(ev) == "na"
    assert windy["ok"] == calm["ok"] and windy["detail"]["verdicts"] == calm["detail"]["verdicts"]
    assert windy["detail"]["conditions_under_vote"] is True and "conditions_under_vote" not in calm["detail"]


# ── E2 SOP season evidence ───────────────────────────────────────────────────

def test_sop_season_rates_from_d3_sub_block():
    ev = _ev(scoringConceding={"home": {"home": {"failed_to_score_rate": 0.2, "clean_sheet_rate": 0.4,
                                                 "matches": 10}}})
    assert MS.season_rates(ev, "home") == pytest.approx((0.8, 0.6, 10))


def test_sop_flat_legacy_shape_is_ignored():
    flat = {"failed_to_score_rate": 0.9, "clean_sheet_rate": 0.9, "matches": 10}
    ev = _ev(scoringConceding={"home": flat, "away": flat},
             recentMatchDetails={"home": _rows(1, 1), "away": _rows(1, 1, "away")})
    assert MS.season_rates(ev, "home") is None
    plain = _ev(recentMatchDetails={"home": _rows(1, 1), "away": _rows(1, 1, "away")})
    for mid in ("btts_yes", "tth_o05", "tta_o05"):
        c = {"market_id": mid, "fair": None}
        assert MS.screen(c, ev, None) == MS.screen(c, plain, None)


def _season_ev(fts, cs, matches, gf=1, ga=1, n=5):
    return _ev(recentMatchDetails={"home": _rows(gf, ga, "home", n), "away": _rows(gf, ga, "away", n)},
               scoringConceding={"home": {"home": {"failed_to_score_rate": fts, "clean_sheet_rate": cs,
                                                   "matches": matches}},
                                 "away": {"away": {"failed_to_score_rate": fts, "clean_sheet_rate": cs,
                                                   "matches": matches}}})


def test_rule_btts_season_evidence_tightens():
    # rows: score 1.0 / concede 1.0 (pass). Season fts 0.9 -> scored 0.1 on 15 matches,
    # extra = 15-5 = 10: pooled = (1.0*5 + 0.1*10)/15 = 0.4 < 0.6 -> fail.
    assert MS._rule_btts(_season_ev(0.0, 0.0, 15)) == "pass"
    assert MS._rule_btts(_season_ev(0.9, 0.9, 15)) == "fail"


def test_rule_btts_season_never_rescues_a_recent_fail():
    assert MS._rule_btts(_season_ev(0.0, 0.0, 50, gf=0)) == "fail"


def test_season_pool_skips_the_rows_already_in_the_window():
    # matches 5 = exactly the 5 recent rows inside the /10 window -> no extra evidence.
    assert MS._rule_btts(_season_ev(0.9, 0.9, 5)) == "pass"


def test_team_over05_four_rows_use_the_window_rate_bar():
    # 4 rows each: backed scored 4/4, opp clean 0/4. Season scored 0.75 on 10 matches,
    # extra 6: pooled = (1.0*4 + 0.75*6)/10 = 0.85 >= 4/5 = 0.8 -> pass (a 4/4 = 1.0 bar would fail).
    ev = _season_ev(0.25, 0.5, 10, gf=1, ga=1, n=4)
    assert MS._rule_team_over05(ev, "tth_o05") == "pass"


def test_team_over05_season_evidence_can_fail():
    # pooled scored = (1.0*5 + 0.4*10)/15 = 0.6 < 0.8 -> fail
    assert MS._rule_team_over05(_season_ev(0.6, 0.5, 15), "tth_o05") == "fail"


# ── WS8 analyst soft context ─────────────────────────────────────────────────

def _rich_ev():
    return {"eventId": "e1", "home": "A", "away": "B", "referee": {"name": "R. Ext", "cardsRate": 4.1},
            "stats": {
                "possessionValue": {"home": {"yellow_cards_avg": 2.1, "offsides_avg": 1.5, "freekicks_avg": 12.0},
                                    "away": {"yellow_cards_avg": 1.4}},
                "disciplinary": {"home": {"penalties_against_avg": 0.4, "yellowred_avg": 0.0}},
                "conditions": {"referee": {"name": "J. Doe", "id": 7}, "wind_kmh": 22.0},
                "teamProfiles": {"home": {"manager": "M. One", "manager_days": 12}},
                "venue": {"capacity": 12500, "pitchsize": {"x": 105, "y": 68}},
                "squadAverages": {"home": {"avg_age": 26.1, "avg_height_cm": 181.0}},
                "commentary": ["A have won 5 in a row at home.", "B have not kept a clean sheet away."],
            }}


def test_soft_context_carries_the_fields_and_respects_the_cap():
    ctx = AN.soft_context(_rich_ev())
    assert ctx["referee"]["name"] == "J. Doe"
    assert ctx["managers"]["home"] == {"manager": "M. One", "manager_days": 12}
    assert ctx["venue"] == {"capacity": 12500.0, "pitch": "105x68"}
    assert ctx["cards"]["home"]["yellow_cards_avg"] == 2.1 and ctx["discipline"]["home"] == {"penalties_against_avg": 0.4, "yellowred_avg": 0.0}
    assert len(json.dumps(ctx, sort_keys=True, ensure_ascii=False, separators=(",", ":"))) <= AN.CONTEXT_MAX_CHARS
    many = _rich_ev()
    many["stats"]["commentary"] = ["x" * 400] * 5
    assert len(json.dumps(AN.soft_context(many), separators=(",", ":"))) <= AN.CONTEXT_MAX_CHARS


def test_soft_context_passes_availability_booleans_through():
    # Audit 2026-10-18: both booleans were dropped (only {"missing": 2} came back).
    ev = {"stats": {"availability": {"home": {"missing": 2, "confirmed_xi": True, "missing_top_scorer": False},
                                     "away": {"confirmed_xi": False, "missing_top_scorer": True}}}}
    ctx = AN.soft_context(ev)
    assert ctx["availability"] == {"home": {"missing": 2, "confirmed_xi": True, "missing_top_scorer": False},
                                   "away": {"confirmed_xi": False, "missing_top_scorer": True}}
    blob = json.dumps(ctx, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    assert '"confirmed_xi":true' in blob and '"missing_top_scorer":false' in blob
    assert len(blob) <= AN.CONTEXT_MAX_CHARS
    pkt = AN.build_leg_packet({"eventId": "e1"}, {"type_key": "Over/Under Over 2.5"}, ev)
    assert "context.availability.home.confirmed_xi" in AN.flatten_keys(pkt)


def test_leg_prompt_contains_the_context_block():
    pkt = AN.build_leg_packet({"eventId": "e1"}, {"type_key": "Over/Under Over 2.5"}, _rich_ev())
    assert pkt["context"]["referee"]["name"] == "J. Doe"
    prompt = AN.build_prompt({"e1|Over/Under Over 2.5": pkt})
    assert '"context":' in prompt and "J. Doe" in prompt
    assert "context.managers.home.manager_days" in AN.flatten_keys(pkt)


def test_absent_context_is_harmless(tmp_path):
    assert AN.soft_context({"stats": {}}) == {} and AN.soft_context({}) == {}
    pkt = AN.build_leg_packet({"eventId": "e2"}, {"type_key": "x"}, {"eventId": "e2"})
    assert "context" not in pkt
    res = {"records": [{"eventId": "e2", "candidates": [{"type_key": "x"}]}],
           "slips": {"TOP39": [{"eventId": "e2", "type_key": "x"}]}}
    out = AN.review_method_legs(res, [{"eventId": "e2"}], mode="on",
                                call_fn=lambda p, t: '{"verdicts":[]}', cache_dir=tmp_path)
    assert out["status"] in ("on", "partial", "unavailable")


# ── WS8 census: which data reached which consumer ────────────────────────────

def test_data_reach_lists_consumers():
    ev = _full_new_keys_ev()
    ev["stats"]["conditions"] = {"travel_km": 2500, "wind_kmh": 50}
    fams, _ = SF.build_families(ev, 1.35, NOW)
    reach = D.data_reach(ev, fams, True)
    labels = D.reach_labels(reach)
    for want in ("family:SeasonVenue", "family:ShotsProxy", "context:travel", "family:fh_share",
                 "family:league_mu_direct", "screen:conditions_under_vote", "analyst:conditions"):
        assert want in labels, want


def test_soft_context_league_block_carries_the_btts_sample_size():
    ev = _rich_ev()
    ev["stats"]["league"] = {"btts_rate": 0.55, "btts_matches": 120, "cards_avg": 4.2}
    assert AN.soft_context(ev)["league"] == {"cards_avg": 4.2, "btts_rate": 0.55, "btts_matches": 120.0}


# ── WS8 statscoverage flags as data-quality not-applicable reasons ───────────

def _cov_ev(**flags):
    ev = _ev()
    ev["statscoverage"] = flags
    return ev


def test_statscoverage_false_flags_extend_the_not_applicable_reasons():
    ev = _cov_ev(leaguetable=False, formtable=False, headtohead=False, complexstat=False,
                 halftimetable=False, secondhalftables=False)
    fams, why = SF.build_families(ev, 1.35, NOW)
    assert not fams
    assert why[SF.SEASON].endswith("; data quality: league has no league table")
    assert why[SF.SEASON_VENUE].endswith("; data quality: league has no league table")
    assert why[SF.TABLE] == ("Season not applicable or points missing; data quality: "
                             "league has no league table; league has no form table")
    assert why[SF.H2H].endswith("; data quality: league has no head-to-head data")
    assert why[SF.SHOTS_PROXY].endswith("; data quality: league has no detailed team statistics")
    assert "data quality" not in why[SF.RECENT] and "data quality" not in why[SF.XG]


def test_statscoverage_true_missing_or_null_adds_nothing():
    base = SF.build_families(_ev(), 1.35, NOW)[1]
    assert SF.build_families(_cov_ev(leaguetable=True, formtable=True), 1.35, NOW)[1] == base
    assert SF.build_families(_cov_ev(), 1.35, NOW)[1] == base
    ev = _ev()
    ev["statscoverage"] = None
    assert SF.build_families(ev, 1.35, NOW)[1] == base


def test_statscoverage_reason_never_on_an_applicable_family_or_the_reference_profile():
    ev = _full_new_keys_ev()
    ev["statscoverage"] = {"leaguetable": False, "formtable": False, "headtohead": False}
    fams, why = SF.build_families(ev, 1.35, NOW)
    assert SF.SEASON in fams and SF.SEASON not in why          # applicable: no reason at all
    assert "data quality" in why[SF.H2H]                       # H2H has no meetings here
    _, ref_why = SF.build_families(ev, 1.35, NOW, wiring=False)
    assert all("data quality" not in v for v in ref_why.values())


def test_statscoverage_reason_reaches_the_method_census_view():
    from tools.oracle_engine import directive_select as DS
    fams, why = SF.build_families(_cov_ev(headtohead=False), 1.35, NOW)
    view = DS._fam_view(fams, why)
    assert view[SF.H2H]["applicable"] is False
    assert "league has no head-to-head data" in view[SF.H2H]["reason_if_not"]
