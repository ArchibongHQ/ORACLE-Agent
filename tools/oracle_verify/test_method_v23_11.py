"""§23.12 (2026-10-17.1, PR C WS7) in the independent verifier.

Hand-built inputs only (no engine imports, rule D20). Expected values are
HAND-COMPUTED literals that mirror ``tools/oracle_engine/test_wp_data_wiring.py``
(contract: season_shrink_k 4, season_hfa (1.08, 0.93), table_ppg_coef 0.55,
table_home_const 0.25, venue_min_played 3).
"""
from __future__ import annotations

import copy
import json

import pytest

from tools.oracle_verify import method as mt
from tools.oracle_verify import sop
from tools.oracle_verify.data import parse_iso

NOW_TS = parse_iso("2026-10-17T12:00:00Z").timestamp()


def _ev(**stats):
    return {"stats": stats}


def _fam(ev, P, mu=1.3, wiring=True):
    return mt.build_families(ev, mu, P, NOW_TS, wiring=wiring)


def _venue_ev(nh=20, gfh=30, gah=24, na=20, gfa=24, gaa=30):
    return _ev(standings={"home": {"venue": {"home": {"played": nh, "gf": gfh, "ga": gah, "points": 30}}},
                          "away": {"venue": {"away": {"played": na, "gf": gfa, "ga": gaa, "points": 20}}}})


# ── E1 SeasonVenue ───────────────────────────────────────────────────────────

def test_season_venue_absent_without_block(P):
    assert "SeasonVenue" not in _fam(_ev(), P)[0]


def test_season_venue_below_min_played(P):
    assert "SeasonVenue" not in _fam(_venue_ev(nh=2), P)[0]


def test_season_venue_does_not_double_count_home_advantage(P):
    sv = _fam(_venue_ev(), P, 1.35)[0]["SeasonVenue"]
    assert sv["lh"] == pytest.approx(1.528840, abs=1e-6) and sv["la"] == pytest.approx(1.164704, abs=1e-6)
    assert sv["w"] == pytest.approx(0.45) and sv["n"] == 20


def test_season_venue_large_sample_recovers_the_truth(P):
    sv = _fam(_venue_ev(10000, 15000, 12000, 10000, 12000, 15000), P, 1.35)[0]["SeasonVenue"]
    assert sv["lh"] == pytest.approx(1.5432, abs=2e-3) and sv["la"] == pytest.approx(1.1470, abs=2e-3)


@pytest.mark.parametrize("n", [3, 8])
def test_season_venue_keeps_home_advantage_on_small_samples(P, n):
    # League-average sides with the home edge (1.458 / 1.2555 per game at mu
    # 1.35): each rate equals its mu*hfa prior, so lh = 1.458 > la = 1.2555.
    ev = _venue_ev(n, 1.458 * n, 1.2555 * n, n, 1.2555 * n, 1.458 * n)
    sv = _fam(ev, P, 1.35)[0]["SeasonVenue"]
    assert sv["lh"] == pytest.approx(1.458, abs=1e-9) and sv["la"] == pytest.approx(1.2555, abs=1e-9)


# ── E1 Table venue PPG ───────────────────────────────────────────────────────

def _table_ev(vp):
    return _ev(standings={
        "home": {"played": 6, "gf": 6, "ga": 8, "points": 6, "venue": {"home": {"played": vp, "points": 2.5 * vp}}},
        "away": {"played": 6, "gf": 10, "ga": 10, "points": 12, "venue": {"away": {"played": vp, "points": 0.5 * vp}}},
    })


def test_table_venue_ppg_without_home_const(P):
    t = _fam(_table_ev(4), P)[0]["Table"]
    assert t["lh"] == pytest.approx(1.974825, abs=1e-6) and t["la"] == pytest.approx(0.874825, abs=1e-6)


def test_table_venue_below_min_played_falls_back(P):
    t = _fam(_table_ev(2), P)[0]["Table"]
    assert t["lh"] == pytest.approx(1.274825, abs=1e-6) and t["la"] == pytest.approx(1.574825, abs=1e-6)


def test_table_reference_wiring_off_uses_overall(P):
    t = _fam(_table_ev(4), P, wiring=False)[0]["Table"]
    assert t["lh"] == pytest.approx(1.274825, abs=1e-6)


# ── E3 direct league baseline + rate prior ───────────────────────────────────

def test_direct_league_mu_used(P):
    gmu, mus = mt.league_mu([{"leagueId": "L1", "stats": {"league": {"matches": 40, "goals_ft_avg": 3.0}}}],
                            P, "leagueId")
    assert mus["L1"] == 1.5 and gmu == 1.5


def test_direct_league_mu_below_threshold_and_wiring_off(P):
    _, mus = mt.league_mu([{"leagueId": "L1", "stats": {"league": {"matches": 5, "goals_ft_avg": 3.0}}}],
                          P, "leagueId")
    assert "L1" not in mus
    _, mus = mt.league_mu([{"leagueId": "L1", "stats": {"league": {"matches": 40, "goals_ft_avg": 3.0}}}],
                          P, "leagueId", wiring=False)
    assert "L1" not in mus


def test_direct_league_mu_overrides_slate(P):
    events = [
        {"leagueId": "L1", "stats": {"league": {"matches": 40, "goals_ft_avg": 3.0}}},
        {"leagueId": "L1", "stats": {"standings": {"home": {"played": 10, "gf": 30, "ga": 30},
                                                    "away": {"played": 10, "gf": 30, "ga": 30}}}},
    ]
    assert mt.league_mu(events, P, "leagueId")[1]["L1"] == 1.5


def test_league_rate_prior(P):
    ev = _ev(standings={"home": {"played": 20, "gf": 40, "ga": 30}, "away": {"played": 20, "gf": 30, "ga": 40}},
             overunder={"home": {"over25_pct": 0.6}, "away": {"over25_pct": 0.4}},
             league={"matches": 40, "over": {"2.5": 0.7}})
    assert _fam(ev, P)[1]["rates"][2.5] == pytest.approx(0.533333, abs=1e-6)
    assert _fam(ev, P, wiring=False)[1]["rates"][2.5] == pytest.approx(0.5)


# ── E6 ShotsProxy ────────────────────────────────────────────────────────────

def _shots_ev(gca_h=0.6, gca_a=2.4):
    return _ev(league={"conversion": 0.3},
               possessionValue={"home": {"shots_on_target_avg": 4.0, "goals_conceded_avg": gca_h, "matches": 10},
                                "away": {"shots_on_target_avg": 4.0, "goals_conceded_avg": gca_a, "matches": 10}})


def test_shots_proxy_opponent_defence_and_hfa(P):
    sp = _fam(_shots_ev(), P, 1.35)[0]["ShotsProxy"]
    assert sp["lh"] == pytest.approx(2.062286, abs=1e-6) and sp["la"] == pytest.approx(0.713, abs=1e-9)
    assert sp["w"] == P["families"]["shots_proxy_weight"] and sp["n"] == 10


def test_shots_proxy_absent_without_conversion_or_with_real_xg(P):
    ev = _shots_ev()
    del ev["stats"]["league"]
    assert "ShotsProxy" not in _fam(ev, P)[0]
    ev = _shots_ev()
    ev["xg"] = {"home": {"src": "understat", "xgf": 1.4, "xga": 1.1},
                "away": {"src": "understat", "xgf": 1.2, "xga": 1.3}}
    assert "ShotsProxy" not in _fam(ev, P)[0]
    assert "ShotsProxy" not in _fam(_shots_ev(), P, wiring=False)[0]


# ── E11 npxG preference ──────────────────────────────────────────────────────

def test_xg_prefers_npxg_when_both_halves_exist(P):
    ev = _ev()
    ev["xg"] = {"home": {"src": "understat", "xgf": 9.0, "xga": 9.0, "npxgf": 1.5, "npxga": 1.0},
                "away": {"src": "understat", "xgf": 9.0, "xga": 9.0, "npxgf": 1.2, "npxga": 1.4}}
    xg = _fam(ev, P)[0]["xG(real)"]
    assert xg["lh"] == pytest.approx(1.744615, abs=1e-6) and xg["la"] == pytest.approx(0.858462, abs=1e-6)


def test_xg_npxgf_alone_keeps_xgf(P):
    ev = _ev()
    ev["xg"] = {"home": {"src": "fbref", "xgf": 1.5, "xga": 1.0, "npxgf": 0.1},
                "away": {"src": "fbref", "xgf": 1.2, "xga": 1.4, "npxgf": 0.1}}
    assert _fam(ev, P)[0]["xG(real)"]["lh"] == pytest.approx(1.744615, abs=1e-6)


def test_xg_rejects_proxy(P):
    ev = _ev()
    ev["xg"] = {"home": {"src": "gismo-proxy", "npxgf": 1.5, "npxga": 1.0},
                "away": {"src": "Gismo-Proxy", "npxgf": 1.2, "npxga": 1.4}}
    assert "xG(real)" not in _fam(ev, P)[0]


# ── E2 season first-half share ───────────────────────────────────────────────

def test_season_fh_share(P):
    ev = _ev(seasonHalves={"home": {"goals_p1": 5, "goals_p2": 7, "matches": 10},
                           "away": {"goals_p1": 4, "goals_p2": 4, "matches": 10}})
    assert mt.season_fh_share(ev, P) == pytest.approx(0.45)
    assert _fam(ev, P)[1]["fh"] == pytest.approx(0.45)
    assert _fam(ev, P, wiring=False)[1]["fh"] == pytest.approx(0.44)


def test_season_fh_share_ignores_league_block(P):
    assert mt.season_fh_share(_ev(league={"matches": 40, "goals_p1_avg": 1.2, "goals_p2_avg": 1.8}), P) is None


# ── E2 season SOP evidence ───────────────────────────────────────────────────

def _rows(gf, ga, venue, n=5):
    return [{"venue": venue, "gf": gf, "ga": ga} for _ in range(n)]


def _season_ev(fts, cs, matches, gf=1, ga=1, n=5):
    return _ev(recentMatchDetails={"home": _rows(gf, ga, "home", n), "away": _rows(gf, ga, "away", n)},
               scoringConceding={"home": {"home": {"failed_to_score_rate": fts, "clean_sheet_rate": cs,
                                                   "matches": matches}},
                                 "away": {"away": {"failed_to_score_rate": fts, "clean_sheet_rate": cs,
                                                   "matches": matches}}})


def _reasons(P, mid, ev):
    return sop.screen({"market_id": mid, "fair": 0.5}, ev, P, NOW_TS)["reasons"]


def test_sop_season_rates(P):
    ev = _ev(scoringConceding={"home": {"home": {"failed_to_score_rate": 0.2, "clean_sheet_rate": 0.4,
                                                 "matches": 10}}})
    assert sop.season_rates(ev, "home", P) == pytest.approx((0.8, 0.6, 10))


def test_sop_flat_shape_ignored(P):
    flat = {"failed_to_score_rate": 0.9, "clean_sheet_rate": 0.9, "matches": 10}
    ev = _ev(scoringConceding={"home": flat, "away": flat},
             recentMatchDetails={"home": _rows(1, 1, "home"), "away": _rows(1, 1, "away")})
    plain = _ev(recentMatchDetails={"home": _rows(1, 1, "home"), "away": _rows(1, 1, "away")})
    assert sop.season_rates(ev, "home", P) is None
    for mid in ("btts_yes", "tth_o05", "tta_o05"):
        assert sop.screen({"market_id": mid, "fair": 0.5}, ev, P, NOW_TS) == \
            sop.screen({"market_id": mid, "fair": 0.5}, plain, P, NOW_TS)


def test_sop_disabled(P):
    Q = copy.deepcopy(P)
    Q["sop"]["season_rates"] = False
    assert sop.season_rates(_season_ev(0.2, 0.4, 10), "home", Q) is None


def test_btts_season_tightens_only(P):
    assert "BTTS_FORM" not in _reasons(P, "btts_yes", _season_ev(0.0, 0.0, 15))
    assert "BTTS_FORM" in _reasons(P, "btts_yes", _season_ev(0.9, 0.9, 15))
    assert "BTTS_FORM" not in _reasons(P, "btts_yes", _season_ev(0.9, 0.9, 5))   # no matches beyond the rows
    assert "BTTS_FORM" in _reasons(P, "btts_yes", _season_ev(0.0, 0.0, 50, gf=0))


def test_team_over05_window_bar(P):
    assert "TEAM_BLANKS" not in _reasons(P, "tth_o05", _season_ev(0.25, 0.5, 10, n=4))
    assert "TEAM_BLANKS" in _reasons(P, "tth_o05", _season_ev(0.6, 0.5, 15))


def test_conditions_recorded_never_change_verdict(P):
    ev = _ev(recentMatchDetails={"home": _rows(2, 1, "home"), "away": _rows(2, 1, "away")})
    calm = sop.screen({"market_id": "ou_u35", "fair": 0.5}, ev, P, NOW_TS)
    ev["stats"]["conditions"] = {"wind_kmh": 70}
    windy = sop.screen({"market_id": "ou_u35", "fair": 0.5}, ev, P, NOW_TS)
    assert windy["reasons"] == calm["reasons"] and windy["detail"]["conditions_under_vote"] is True
    assert mt.conditions_under_vote(_ev(conditions={"weather_code": "Snow"}), P) is True
    assert mt.conditions_under_vote(_ev(), P) is False


# ── Context signals ──────────────────────────────────────────────────────────

def _fav(ev, P):
    fam = mt.context_family(ev, {"lh": 1.4, "la": 1.1}, P)
    return None if fam is None else fam["signals"]


@pytest.mark.parametrize("ev,side", [
    (_ev(positionHistory={"home": {"trend_last5": 6}, "away": {"trend_last5": 1}}), "home"),
    (_ev(form={"home": {"streak": 4}, "away": {"streak": -1}}), "home"),
    (_ev(conditions={"travel_km": 2000}), "home"),
    (_ev(conditions={"altitude_m": 1800, "away_home_altitude_m": 100}), "home"),
    (_ev(possessionValue={"home": {"possession_pct_avg": 45.0}, "away": {"possession_pct_avg": 60.0}}), "away"),
    (_ev(congestion={"home": {"rotation_risk": True}}), "away"),
    (_ev(teamProfiles={"away": {"manager_days": 10}}), "home"),
    (_ev(teamInfo={"home": {"manager_days": 5}}), "away"),
    (_ev(availability={"home": {"missing_usual_starters": 0}, "away": {"missing_usual_starters": 3}}), "home"),
])
def test_context_signal(P, ev, side):
    assert _fav(ev, P) == [side]


def test_context_press(P):
    ev = _ev()
    ev["xg"] = {"home": {"ppda": 6.0}, "away": {"ppda": 3.5}}
    assert _fav(ev, P) == ["away"]


def test_context_no_fire(P):
    assert _fav(_ev(conditions={"altitude_m": 1800, "away_home_altitude_m": 900}), P) is None
    assert _fav(_ev(teamProfiles={"away": {"manager_days": 31}}), P) is None


def test_context_disagreement(P):
    ev = _ev(positionHistory={"home": {"trend_last5": 6}, "away": {"trend_last5": 0}},
             congestion={"home": {"rotation_risk": True}})
    assert _fav(ev, P) is None


def test_context_agreement_tilt(P):
    fam = mt.context_family(_ev(conditions={"travel_km": 2000}, teamProfiles={"away": {"manager_days": 3}}),
                            {"lh": 1.4, "la": 1.1}, P)
    assert fam["lh"] == pytest.approx(1.54) and fam["la"] == pytest.approx(1.0) and fam["w"] == 0.0


# ── reference profile: byte-identical whatever new keys exist ────────────────

def _inject(sidecar):
    out = copy.deepcopy(sidecar)
    for ev in out.get("events") or []:
        st = ev.get("stats") or {}
        ev["stats"] = st
        for side in ("home", "away"):
            row = (st.get("standings") or {}).get(side)
            if isinstance(row, dict):
                row["venue"] = {side: {"played": 5, "gf": 9, "ga": 3, "points": 13}}
            pv = st.setdefault("possessionValue", {}).setdefault(side, {})
            pv.update(matches=12, shots_on_target_avg=5.0, goals_conceded_avg=1.1)
        st["league"] = {"matches": 99, "goals_ft_avg": 3.4, "conversion": 0.33, "corners_avg": 11.0,
                        "over": {"1.5": 0.9, "2.5": 0.7, "3.5": 0.4}}
        st["seasonHalves"] = {s: {"goals_p1": 3, "goals_p2": 9, "matches": 10} for s in ("home", "away")}
        st["availability"] = {"home": {"keyPlayerPresent": 0, "missing_usual_starters": 4}}
        st["conditions"] = {"wind_kmh": 60, "travel_km": 3000}
        st["scoringConceding"] = {s: {s: {"failed_to_score_rate": 0.9, "clean_sheet_rate": 0.9, "matches": 10}}
                                  for s in ("home", "away")}
        # [WS8 2026-10-17] the Recent10 rows and the statscoverage "league lacks X" flags are new keys too.
        st["recentMatchDetails_long"] = {s: [{"cf": 9.0, "ca": 9.0, "date": "01/10/26"} for _ in range(12)]
                                         for s in ("home", "away")}
        ev["statscoverage"] = {**(ev.get("statscoverage") or {}), "leaguetable": False, "formtable": False,
                               "headtohead": False, "complexstat": False}
    return out


def test_reference_replay_byte_identical_with_new_keys(sidecar, P):
    now = "2026-10-09T14:25:00Z"
    base = mt.to_output(mt.derive(copy.deepcopy(sidecar), P, "reference", now), P, include_candidates=True)
    inj = mt.to_output(mt.derive(_inject(sidecar), P, "reference", now), P, include_candidates=True)
    assert json.dumps(base, sort_keys=True, default=str) == json.dumps(inj, sort_keys=True, default=str)


# ── WS8 statscoverage flags -> data-quality reasons (verifier mirror) ────────

def test_na_reasons_from_false_statscoverage_flags(P):
    ev = _ev()
    ev["statscoverage"] = {"leaguetable": False, "formtable": False, "headtohead": False,
                           "complexstat": False, "halftimetable": False}
    aux = _fam(ev, P)[1]
    assert aux["na_reasons"] == {
        "Season": "league has no league table", "SeasonVenue": "league has no league table",
        "Table": "league has no league table; league has no form table",
        "H2H": "league has no head-to-head data",
        "ShotsProxy": "league has no detailed team statistics"}


def test_na_reasons_absent_for_true_flags_missing_flags_and_reference(P):
    ev = _ev()
    assert _fam(ev, P)[1]["na_reasons"] == {}
    ev["statscoverage"] = {"leaguetable": True, "formtable": True}
    assert _fam(ev, P)[1]["na_reasons"] == {}
    ev["statscoverage"] = {"leaguetable": False}
    assert "na_reasons" not in _fam(ev, P, wiring=False)[1]


def test_na_reasons_skip_applicable_families(P):
    ev = _venue_ev()
    ev["statscoverage"] = {"leaguetable": False}
    assert "SeasonVenue" in _fam(ev, P)[0] and "SeasonVenue" not in _fam(ev, P)[1]["na_reasons"]


# ── WS8 Recent10 corner group (verifier mirror, hand-computed) ───────────────

def _lrows(cf, ca, n=12, date="10/10/26"):
    return [{"cf": cf, "ca": ca, "date": date} for _ in range(n)]


def _cev(home, away):
    return {"stats": {"recentMatchDetails_long": {"home": home, "away": away}}}


def test_recent10_group_lambdas_and_weight(P):
    from tools.oracle_verify import slips20 as s20
    assert s20.GROUPS == ("Recent5", "Recent10", "SeasonTable")
    assert P["corners"]["slip"]["recent10_weight"] == P["families"]["recent_weight"] == 0.7
    # home won 6 / conceded 4, away won 5 / conceded 3: lh = (6+3)/2, la = (5+4)/2
    g = s20.corner_groups(_cev(_lrows(6, 4), _lrows(5, 3)), P)["Recent10"]
    assert (g["lh"], g["la"], g["lt"], g["w"], g["n_home"], g["n_away"]) == (4.5, 4.5, 9.0, 0.7, 10, 10)
    # only the first ten rows count (matches 6-15); clamp [1.5, 12] applies
    g = s20.corner_groups(_cev(_lrows(6, 4, 10) + _lrows(100, 100, 2), _lrows(5, 3)), P)["Recent10"]
    assert (g["lh"], g["la"]) == (4.5, 4.5)
    g = s20.corner_groups(_cev(_lrows(40, 40), _lrows(40, 40)), P)["Recent10"]
    assert (g["lh"], g["la"]) == (12, 12)


def test_recent10_absent_when_a_side_is_short_or_rows_have_no_numbers(P):
    from tools.oracle_verify import slips20 as s20
    assert "Recent10" not in s20.corner_groups(_cev(_lrows(6, 4), _lrows(5, 3, 9)), P)
    assert "Recent10" not in s20.corner_groups(_cev(_lrows(6, 4, 9) + [{"cf": None, "ca": 3}], _lrows(5, 3)), P)
    assert s20.corner_groups({"stats": {}}, P) == {}


def test_hygiene_event_ages_out_long_rows_without_counting_them(P):
    from datetime import date
    ev = _cev(_lrows(6, 4, 4) + _lrows(9, 9, 8, "01/01/26"), _lrows(5, 3))
    ev["stats"]["recentMatchDetails"] = {"home": [{"venue": "home", "date": "10/10/26"}]}
    ev2, stale, undated = mt.hygiene_event(ev, date(2026, 10, 17), 120)
    assert (stale, undated) == (0, 0)
    assert len(ev2["stats"]["recentMatchDetails_long"]["home"]) == 4
    assert len(ev["stats"]["recentMatchDetails_long"]["home"]) == 12      # input not mutated
    from tools.oracle_verify import slips20 as s20
    assert "Recent10" not in s20.corner_groups(ev2, P)


def test_recent10_is_the_second_independent_group_beside_recent5(P):
    from tools.oracle_verify import slips20 as s20
    st = {"recentCorners": {"home": 6.0, "away": 5.0}, "recentCornersAgainst": {"home": 5.0, "away": 6.0},
          "recentGoals": {"home": {"n": 5}, "away": {"n": 5}}}
    assert list(s20.corner_groups({"stats": dict(st)}, P)) == ["Recent5"]       # one group: incomplete
    ev = {"stats": dict(st, recentMatchDetails_long={"home": _lrows(7, 5), "away": _lrows(6, 4)})}
    g = s20.corner_groups(ev, P)
    assert list(g) == ["Recent5", "Recent10"] and g["Recent10"]["lt"] == 11.0   # (7+4)/2 + (6+5)/2
