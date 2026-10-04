"""Tests for gates_protocol.py — ported from the TS tests:
protocolGates.test.ts, cornersDqs.test.ts, matchPlausibility.test.ts,
matchPlausibilitySeniorMenSoft.test.ts, nullMapGoldenCensus.test.ts (synthetic subset)."""

from __future__ import annotations

import math

import pytest

from tools.oracle_engine import gates_protocol as gp

ON = dict(gp.MD_SCREEN_DEFAULT)
SHADOW = {**ON, "mode": "shadow"}
OFF = {**ON, "mode": "off"}


def ev(home="Home", away="Away", league="Test League", **stats):
    return {"home": home, "away": away, "league": league, "stats": stats}


def goals(hs, hc, as_, ac):
    return {"home": {"avg_scored": hs, "avg_conceded": hc}, "away": {"avg_scored": as_, "avg_conceded": ac}}


def h2h(*rows):
    """rows of (home_goals, away_goals, winner)."""
    return {"matches": [{"home_goals": a, "away_goals": b, "winner": w} for a, b, w in rows]}


def stand(hp, hpts, ap, apts):
    return {"home": {"played": hp, "points": hpts}, "away": {"played": ap, "points": apts}}


def verdict(p, gate):
    return next(v for v in p["verdicts"] if v["gate"] == gate)


# ── frozen constants ──────────────────────────────────────────────────────────


def test_frozen_constants():
    assert gp.ENV_BAND == {"min": 1.2, "max": 4.5}
    assert gp.H2H_LADDER["minMeetings"] == 4 and gp.H2H_LADDER["r1DominantShare"] == 0.8
    assert gp.SHIP_FLOOR == 0.55
    assert gp.VL["v2EarlySeasonDeflator"] == 0.75 and gp.VL["v2SkewCap"] == 2.6
    assert gp.VL["v8AgreementMaxPp"] == 12 and gp.VL["v8AuditFlagPp"] == 30


# ── golden examples (protocolGates.test.ts) ──────────────────────────────────


def test_dinamo_minsk_env_in_band_r2_volatile_no_bans():
    e = ev(
        "Dinamo Minsk", "Vitebsk", "Vysshaya Liga",
        goals=goals(1.62, 1.25, 1.55, 1.32),
        h2h=h2h((2, 1, "Dinamo Minsk"), (1, 1, "draw"), (0, 2, "Vitebsk"),
                (3, 0, "Dinamo Minsk"), (1, 2, "Vitebsk"), (2, 2, "draw")),
        standings=stand(14, 30, 14, 22),
    )  # fmt: skip
    p = gp.evaluate_protocol_gates(e)
    assert p["envTotal"] == pytest.approx(2.87)
    assert p["envInBand"] and not p["step0Excluded"]
    assert p["h2hRung"] == "R2_VOLATILE"
    assert not p["bttsBanned"] and not p["combosBanned"]
    assert p["confCap"] == 1
    assert "h2h=R2_VOLATILE" in p["traceLine"]


def test_alpha_btts_banned_by_vl7_no_early_season():
    e = ev(
        "Alpha", "Beta",
        goals=goals(0.95, 1.05, 0.85, 1.4),
        h2h=h2h((0, 0, "draw"), (1, 1, "draw"), (0, 0, "draw"), (1, 0, "Alpha"), (0, 1, "Beta")),
        standings=stand(12, 20, 12, 18),
    )  # fmt: skip
    p = gp.evaluate_protocol_gates(e)
    assert p["bttsBanned"] is True
    assert p["earlySeasonDeflator"] == 1
    assert "VL-7=BTTS-banned" in p["traceLine"]
    assert verdict(p, "VL-7-btts")["action"] == "BAN"
    # the three scoreless draws also trip VL-1
    assert p["combosBanned"] is True and p["confCap"] == 0.6


def test_kilmarnock_vl2_early_season_skew_cap():
    e = ev("Kilmarnock", "St Mirren", "Premiership",
           goals=goals(1.9, 1.5, 1.5, 1.9), standings=stand(4, 6, 4, 5))  # fmt: skip
    p = gp.evaluate_protocol_gates(e)
    assert p["earlySeasonDeflator"] == 0.75
    assert p["skewCap"] == 2.6
    assert p["envTotal"] == pytest.approx(3.4)
    assert "VL-2=x0.75,skew<=2.6" in p["traceLine"]
    v2 = verdict(p, "VL-2-early-season")
    assert v2["action"] == "DEFLATE" and "skew capped 2.6 (raw 3.4)" in v2["detail"]


# ── step-0 env band ──────────────────────────────────────────────────────────


def test_step0_unknown_env_excluded():
    p = gp.evaluate_protocol_gates(ev())
    assert p["envTotal"] is None and p["step0Excluded"] and not p["envInBand"]
    assert "unknown" in p["step0Reason"]
    assert p["traceLine"].startswith("PROTOCOL env=? · band=OUT")


@pytest.mark.parametrize(
    "sc,excluded",
    [(0.6, False), (0.59, True), (0.62, False), (2.25, False), (2.26, True)],
)
def test_step0_band_boundaries(sc, excluded):
    # symmetric rates -> env == 2*sc ; band is [1.2, 4.5] inclusive
    p = gp.evaluate_protocol_gates(ev(goals=goals(sc, sc, sc, sc)))
    assert p["envTotal"] == pytest.approx(round(2 * sc, 2))
    assert p["step0Excluded"] is excluded


# ── H2H ladder ───────────────────────────────────────────────────────────────


def test_h2h_ladder_r0_r1_r2_boundary():
    e0 = ev(goals=goals(1.5, 1.5, 1.5, 1.5), h2h=h2h((1, 0, "Home"), (2, 1, "Home"), (3, 1, "Home")))
    assert gp.evaluate_protocol_gates(e0)["h2hRung"] == "R0_UNKNOWN"  # 3 < minMeetings 4
    # 4 meetings, home won 4/5 = 80% -> R1 (>=); 5 meetings
    r1 = ev(goals=goals(1.5, 1.5, 1.5, 1.5),
            h2h=h2h((1, 0, "Home"), (2, 1, "Home"), (3, 1, "Home"), (2, 0, "Home"), (1, 1, "draw")))  # fmt: skip
    p = gp.evaluate_protocol_gates(r1)
    assert p["h2hRung"] == "R1_DOMINANT"
    assert verdict(p, "h2h-ladder")["detail"] == "R1_DOMINANT: home won 4/5 (>= 80%)"
    # 3/5 = 60% -> R2
    r2 = ev(goals=goals(1.5, 1.5, 1.5, 1.5),
            h2h=h2h((1, 0, "Home"), (2, 1, "Home"), (3, 1, "Home"), (0, 2, "Away"), (1, 1, "draw")))  # fmt: skip
    assert gp.evaluate_protocol_gates(r2)["h2hRung"] == "R2_VOLATILE"


def test_h2h_all_drawn_is_r1_and_winner_fallback_to_goals():
    drawn = ev(goals=goals(1.5, 1.5, 1.5, 1.5), h2h=h2h(*[(1, 1, "draw")] * 4))
    p = gp.evaluate_protocol_gates(drawn)
    assert verdict(p, "h2h-ladder")["detail"] == "R1_DOMINANT: all meetings drawn"
    # winner string names neither side -> falls back to goals; missing winner -> goals too
    e = ev(goals=goals(1.5, 1.5, 1.5, 1.5), h2h={"matches": [
        {"home_goals": 2, "away_goals": 0, "winner": "Someone"},
        {"home_goals": 3, "away_goals": 1, "winner": None, "home_team": "Home", "away_team": "Away"},
        {"home_goals": 1, "away_goals": 0, "winner": "Home"},
        {"home_goals": 2, "away_goals": 1, "winner": "Home"},
    ]})  # fmt: skip
    assert verdict(gp.evaluate_protocol_gates(e), "h2h-ladder")["detail"] == "R1_DOMINANT: home won 4/4 (>= 80%)"


def test_h2h_toFixed_half_rounds_up_like_js():
    # top share 5/8 = 62.5% -> JS toFixed(0) = "63" (Python's '%.0f' would say 62)
    rows = [(1, 0, "Home")] * 5 + [(0, 1, "Away")] * 3
    p = gp.evaluate_protocol_gates(ev(goals=goals(1.5, 1.5, 1.5, 1.5), h2h=h2h(*rows)))
    assert verdict(p, "h2h-ladder")["detail"] == "R2_VOLATILE: no dominance (top share 63% over 8)"


# ── VL-1 ─────────────────────────────────────────────────────────────────────


def test_vl1_no_score_lock_bans_combos_and_caps_confidence():
    rows = [(1, 0, "Home"), (0, 1, "Away"), (2, 2, "draw"), (0, 0, "draw")]
    p = gp.evaluate_protocol_gates(ev(goals=goals(1.5, 1.5, 1.5, 1.5), h2h=h2h(*rows)))
    assert p["combosBanned"] and p["comboBanReason"] == "VL-1 no-score H2H lock"
    assert p["confCap"] == 0.6
    v = verdict(p, "VL-1-no-score-h2h-lock")
    assert v["action"] == "BAN" and not v["pass"]
    assert "VL-1=locked,conf<=0.6" in p["traceLine"]
    assert not any(x["gate"] == "VL-10-combo-discipline" for x in p["verdicts"])


def test_vl1_absent_when_no_scoreless_meeting_and_vl10_note_present():
    rows = [(1, 0, "Home"), (0, 1, "Away"), (2, 2, "draw"), (1, 1, "draw")]
    p = gp.evaluate_protocol_gates(ev(goals=goals(1.5, 1.5, 1.5, 1.5), h2h=h2h(*rows)))
    assert not p["combosBanned"] and p["comboBanReason"] is None and p["confCap"] == 1
    assert not any(x["gate"].startswith("VL-1-") for x in p["verdicts"])
    assert verdict(p, "VL-10-combo-discipline")["detail"].startswith("combo legs must each carry >= 0.75")


# ── VL-2 ─────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("played,early", [(5, True), (6, False), (None, False)])
def test_vl2_boundary_played_lt_6(played, early):
    st = {} if played is None else {"standings": stand(played, 5, 20, 30)}  # min() of the two sides
    p = gp.evaluate_protocol_gates(ev(goals=goals(1.5, 1.5, 1.5, 1.5), **st))
    assert (p["earlySeasonDeflator"] == 0.75) is early
    assert (p["skewCap"] == 2.6) if early else math.isinf(p["skewCap"])


# ── VL-3 / VL-4 ──────────────────────────────────────────────────────────────


def test_vl3_rivalry_pair_flags_derby_and_bans_btts():
    p = gp.evaluate_protocol_gates(ev("Celtic", "Rangers", goals=goals(2.0, 1.0, 2.0, 1.0)))
    assert "O2=derby" in p["traceLine"]
    assert "rivalry pair" in verdict(p, "VL-3-derby")["detail"]
    assert p["bttsBanned"] is True  # rates fine, derby alone bans
    assert gp.evaluate_protocol_gates(ev(goals=goals(2.0, 1.0, 2.0, 1.0)))["bttsBanned"] is False


def test_vl4_elite_cup_flagged_domestic_not():
    e = ev(league="UEFA Champions League", goals=goals(1.8, 1.0, 1.2, 1.6))
    assert gp.evaluate_protocol_gates(e)["eliteCup"] is True
    assert gp.evaluate_protocol_gates(ev(league="Premier League"))["eliteCup"] is False
    assert gp.is_elite_cup_league("FA Cup, Round 3") and gp.is_elite_cup_league("Copa Libertadores")
    assert not gp.is_elite_cup_league(None)
    assert not gp.is_elite_cup_league("Cuppa Liga")  # word-anchored: 'cup' inside a word is not a hit
    assert verdict(gp.evaluate_protocol_gates(e), "VL-4-elite-cup-ah-floor")["detail"].startswith("elite cup")


# ── VL-6 team totals ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "hs,as_,ok",
    [
        (2.0, 0.1, True),    # one side >= O1.5 bar (2.0) passes
        (1.99, 0.1, False),  # just under the bar, other side under 1.2
        (1.2, 1.2, True),    # both exactly at the O0.5 bar
        (1.19, 1.2, False),  # one just under
    ],
)
def test_vl6_team_totals_boundaries(hs, as_, ok):
    p = gp.evaluate_protocol_gates(ev(goals=goals(hs, 1.0, as_, 1.0)))
    v = verdict(p, "VL-6-team-totals")
    assert v["pass"] is ok
    assert v["action"] == ("NOTE" if ok else "BAN")


def test_vl6_unknown_rates_inert():
    v = verdict(gp.evaluate_protocol_gates(ev()), "VL-6-team-totals")
    assert v["pass"] and v["detail"] == "scoring rates unknown — inert"


# ── VL-7 BTTS ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("min_rate,banned", [(1.1, False), (1.09, True)])
def test_vl7_min_rate_boundary(min_rate, banned):
    p = gp.evaluate_protocol_gates(ev(goals=goals(2.0, 1.0, min_rate, 1.0)))  # no h2h -> unders unknown
    assert p["bttsBanned"] is banned
    if not banned:
        assert "h2h unders unknown" in verdict(p, "VL-7-btts")["detail"]


@pytest.mark.parametrize("draws,banned", [(2, False), (3, True)])
def test_vl7_h2h_drawish_boundary(draws, banned):
    # 5 meetings: draws/5 >= 0.6 bans (3/5), 2/5 does not. All meetings scored (no VL-1).
    rows = [(1, 1, "draw")] * draws + [(1, 0, "Home")] * (5 - draws)
    p = gp.evaluate_protocol_gates(ev(goals=goals(1.5, 1.0, 1.5, 1.0), h2h=h2h(*rows)))
    assert p["bttsBanned"] is banned


def test_vl7_inert_without_rates():
    p = gp.evaluate_protocol_gates(ev())
    assert p["bttsBanned"] is False
    assert verdict(p, "VL-7-btts")["detail"] == "scoring rates unknown — inert"


# ── VL-9 trace ───────────────────────────────────────────────────────────────


def test_vl9_internal_low_ceiling_trace_boundary():
    low = gp.evaluate_protocol_gates(ev(goals=goals(0.9, 0.8, 0.7, 1.1)))  # env ~1.75 < 2.0
    assert "VL-9=internal-LOW-CEILING" in low["traceLine"]
    at = gp.evaluate_protocol_gates(ev(goals=goals(1.0, 1.0, 1.0, 1.0)))  # env == 2.0, not < 2.0
    assert "VL-9" not in at["traceLine"]
    assert at["traceLine"].endswith("ship>=0.55")


# ── DQS ──────────────────────────────────────────────────────────────────────

BASE_ODDS = {"1x2": {"home": 2.0, "draw": 3.4, "away": 3.6}}


def dq(stats=None, **top):
    return gp.compute_dqs({"odds": BASE_ODDS, "stats": {"standings": stand(14, 1, 14, 1), **(stats or {})}, **top})


def test_dqs_odds_only_is_15():
    assert dq() == 15


def test_dqs_corners_cards_bonus_matches_ts():
    base = {"goals": goals(1.6, 1.1, 1.2, 1.4)}
    rich = {**base,
            "recentCorners": {"home": 6.2, "away": 4.1}, "recentCornersAgainst": {"home": 3.5, "away": 5.4},
            "disciplinary": {"home": {"yellow_avg": 2.2}, "away": {"yellow_avg": 2.6}}}  # fmt: skip
    assert dq(base) == 45
    assert dq(rich) - dq(base) == 7


def test_dqs_corner_only_is_19_and_needs_both_blocks():
    corners = {"recentCorners": {"home": 6.0, "away": 4.0}, "recentCornersAgainst": {"home": 3.0, "away": 5.0}}
    assert dq(corners) == 19
    assert dq({"recentCorners": corners["recentCorners"]}) == 15  # no 'against' block -> no credit


def test_dqs_component_weights_full_house_is_100():
    st = {
        "form": {"home": {"last5": "WWDLW"}, "away": {"last5": "LLDWW"}},
        "goals": goals(1.5, 1.2, 1.4, 1.1),
        "overunder": {"home": {"o25": 0.5}, "away": {"o25": 0.4}},
        "h2h": {"total": 5},
        "congestion": {"home": {"rest_days": 4}, "away": {"rest_days": 6}},
        "squadAverages": {"home": {"a": 1}, "away": {"a": 1}},
        "recentCorners": {"home": 5, "away": 5}, "recentCornersAgainst": {"home": 5, "away": 5},
        "disciplinary": {"home": {"yellow_avg": 2}, "away": {"yellow_avg": 2}},
    }  # fmt: skip
    top = {"xg": {"home": {"xgf": 1.4, "src": "event"}, "away": {"xgf": 1.1}},
           "availability": {"home": {"out": []}, "away": {"out": []}},
           "odds": {**BASE_ODDS, "allMarkets": [0] * 50}}  # fmt: skip
    assert gp.compute_dqs({"stats": {**st, "standings": stand(14, 1, 14, 1)}, **top}) == 100


def test_dqs_proxy_xg_earns_no_credit_and_availability_fallback_in_stats():
    proxy = {"home": {"xgf": 1.0, "src": "gismo-proxy-ols"}, "away": {"xgf": 1.0, "src": "gismo-proxy-ols"}}
    real = {"home": {"xgf": 1.0}, "away": {"xgf": 1.0}}
    assert dq(xg=proxy) == 15
    assert dq(xg=real) == 25
    assert dq({"xg": real}) == 25  # xg merged inside stats is read too
    assert dq({"availability": {"home": {"n": 1}, "away": {"n": 1}}}) == 20


def test_dqs_all_markets_boundary_50():
    assert gp.compute_dqs({"odds": {**BASE_ODDS, "allMarkets": [0] * 49}, "stats": {"standings": stand(14, 1, 14, 1)}}) == 15
    assert gp.compute_dqs({"odds": {**BASE_ODDS, "allMarkets": [0] * 50}, "stats": {"standings": stand(14, 1, 14, 1)}}) == 20


def test_dqs_small_sample_penalty_boundary_at_6():
    full = {"goals": goals(1.6, 1.1, 1.2, 1.4)}  # 30 season pts + 15 odds = 45
    at6 = gp.compute_dqs({"odds": BASE_ODDS, "stats": {**full, "standings": stand(6, 1, 6, 1)}})
    assert at6 == 45
    # n=5: season pts 50 scaled by 5/6 -> 45 - 50 + 41.67 = 36.67 -> 37
    assert gp.compute_dqs({"odds": BASE_ODDS, "stats": {**full, "standings": stand(5, 1, 9, 1)}}) == 37
    # n=1 floors the factor at 0.25: 45 - 50 + 12.5 = 7.5 -> JS Math.round -> 8
    assert gp.compute_dqs({"odds": BASE_ODDS, "stats": {**full, "standings": stand(1, 1, 9, 1)}}) == 8


def test_dqs_empty_and_clamped():
    assert gp.compute_dqs({}) == 0
    assert gp.compute_dqs({"stats": {"standings": stand(0, 0, 0, 0)}}) == 0  # 0 - 50 + 12.5 clamped at 0


# ── null map ─────────────────────────────────────────────────────────────────


def test_null_map_empty_event_all_missing_no_goals_source():
    r = gp.null_map({"home": "A", "away": "B", "league": "L", "eventId": "e1"})
    assert r["missing"] == gp.NULL_MAP_FIELDS and r["presentCount"] == 0
    assert r["noGoalsSource"] is True and r["key"] == "e1" and r["fixture"] == "A v B"
    assert r["coverageShare"] == 0


def test_null_map_reads_sidecar_blocks_in_stats_and_top_level():
    r = gp.null_map({
        "xg": {"home": {"xgf": 1.2}},
        "stats": {"goals": {"home": {"avg_scored": 1.4}}, "recentGoals": {"home": {"avg": 1.1}}},
    })  # fmt: skip
    assert "xg" not in r["missing"] and "goals" not in r["missing"] and "recentGoals" not in r["missing"]
    assert r["presentCount"] == 3 and r["noGoalsSource"] is False
    assert r["coverageShare"] == pytest.approx(3 / 14)


def test_null_map_empty_blocks_stay_absent_inner_stats_resolved():
    r = gp.null_map({
        "recentGoals": {}, "scoringConceding": None, "recentMatchDetails": [], "h2h": "",
        "stats": {"recentGoals": {"home": {"avg": 1.4}, "away": {}}},
    })  # fmt: skip
    for f in ("scoringConceding", "recentMatchDetails", "h2h"):
        assert f in r["missing"]
    assert "recentGoals" not in r["missing"] and r["presentCount"] == 1


def test_null_map_typed_aliases_resolve():
    r = gp.null_map({"stats": {
        "recentMatches": {"home": [{"gf": 1}]}, "corners": {"home": {"for": 5}}, "cards": {"home": {"yellowAvg": 2}},
    }})  # fmt: skip
    for f in ("recentMatchDetails", "recentCorners", "disciplinary"):
        assert f not in r["missing"]
    assert r["presentCount"] == 3


def test_null_map_zero_is_present_bool_is_not_and_goals_source_helper():
    assert "form" not in gp.null_map({"stats": {"form": {"home": {"x": 0}}}})["missing"]
    assert "form" in gp.null_map({"stats": {"form": {"home": True}}})["missing"]
    assert gp.has_granular_goals_source({"stats": {"recentMatchDetails": {"home": [{"gf": 1}]}}})
    assert not gp.has_granular_goals_source({"stats": {"standings": {"home": {"played": 3}}}})
    assert not gp.has_granular_goals_source({"stats": None})


# ── match plausibility: E1 ───────────────────────────────────────────────────


def test_md_excludes_41_goal_artifact_and_records_ledger():
    r = gp.screen_match_details({
        "home": [{"venue": "home", "gf": 20, "ga": 21, "htGf": 3, "htGa": 2, "date": "2026-08-23"},
                 {"venue": "home", "gf": 2, "ga": 1, "htGf": 1, "htGa": 0, "date": "2026-09-06"}],
        "away": [{"venue": "away", "gf": 22, "ga": 1, "htGf": 5, "htGa": 0, "date": "2026-08-23"}],
    }, ON)  # fmt: skip
    s = r["summary"]
    assert s["excluded"] == 2 and s["homeKept"] == 1 and s["awayKept"] == 0
    assert s["rules"] == ["MD-TOTAL-HARD"]
    first = s["ledger"][0]
    assert (first["side"], first["index"], first["gf"], first["ga"], first["excluded"]) == ("home", 0, 20, 21, True)
    assert r["home"][0]["gf"] == 2 and r["home"][0]["htGf"] == 1
    assert s["allLost"] is True


def test_md_hard_boundary_11_kept_12_excluded():
    kept = gp.screen_match_details({"home": [{"gf": 6, "ga": 5}]}, ON)
    assert kept["summary"]["excluded"] == 0 and kept["summary"]["rules"] == ["MD-TOTAL-SOFT"]
    gone = gp.screen_match_details({"home": [{"gf": 6, "ga": 6}]}, ON)
    assert gone["summary"]["excluded"] == 1 and gone["summary"]["rules"] == ["MD-TOTAL-HARD"]


def test_md_shadow_inert_and_off_verbatim():
    inp = {"home": [{"venue": "home", "gf": 20, "ga": 21, "htGf": 3, "htGa": 2, "date": "2026-08-23"}],
           "away": [{"venue": "away", "gf": 1, "ga": 1, "htGf": 0, "htGa": 1, "date": "2026-09-06"}]}  # fmt: skip
    sh = gp.screen_match_details(inp, SHADOW)
    assert sh["summary"]["excluded"] == 0 and sh["summary"]["flaggedOnly"] == 1
    assert sh["home"][0]["gf"] == 20 and sh["home"][0]["ga"] == 21
    off = gp.screen_match_details(inp, OFF)
    assert off["summary"]["ledger"] == [] and off["summary"]["rules"] == []
    assert off["home"][0] == {"venue": "home", "gf": 20, "ga": 21, "htGf": 3, "htGa": 2, "date": "2026-08-23"}


def test_md_soft_band_report_only_until_promoted_boundary_7_vs_8():
    below = gp.screen_match_details({"home": [{"gf": 4, "ga": 3}]}, ON)
    assert below["summary"]["rules"] == [] and below["summary"]["flaggedOnly"] == 0
    inp = {"home": [{"venue": "home", "gf": 5, "ga": 4, "htGf": 2, "htGa": 3, "date": "2026-09-09"}]}
    soft = gp.screen_match_details(inp, ON)
    assert soft["summary"]["rules"] == ["MD-TOTAL-SOFT"]
    assert soft["summary"]["excluded"] == 0 and soft["summary"]["flaggedOnly"] == 1
    assert soft["summary"]["reportedOnly"] == ["MD-TOTAL-SOFT"] and len(soft["home"]) == 1
    promoted = gp.screen_match_details(inp, {**ON, "softEnforce": True})
    assert promoted["summary"]["excluded"] == 1 and promoted["summary"]["homeKept"] == 0


def test_md_ht_order_and_shape_first_rule_wins():
    r = gp.screen_match_details({"home": [
        {"gf": 1, "ga": 0, "htGf": 3, "htGa": 0, "date": "2026-09-01"},   # HT > FT
        {"gf": -1, "ga": 2, "htGf": 0, "htGa": 1, "date": "2026-09-02"},  # negative
        {"gf": "x", "ga": 2, "date": "2026-09-03"},                       # unparseable
        {"gf": 2, "ga": 1, "htGf": 1, "htGa": 1, "date": "2026-09-04"},   # clean
    ]}, ON)  # fmt: skip
    s = r["summary"]
    assert s["excluded"] == 3 and s["homeKept"] == 1
    assert s["rules"] == ["MD-SHAPE", "MD-HT-ORDER"]
    assert r["home"][0]["gf"] == 2 and r["home"][0]["ga"] == 1
    # fractional goals are a shape violation too
    assert gp.screen_match_details({"home": [{"gf": 1.5, "ga": 0}]}, ON)["summary"]["rules"] == ["MD-SHAPE"]


def test_md_format_ledger_row():
    r = gp.screen_match_details({"home": [{"gf": 20, "ga": 21, "htGf": 3, "htGa": 2, "date": "2026-08-23"}]}, ON)
    line = gp.format_md_ledger_row(r["summary"]["ledger"][0])
    assert "home[0] 20-21" in line and "2026-08-23" in line and "MD-TOTAL-HARD" in line and "EXCLUDED" in line


def test_md_never_throws_on_absent_input():
    assert gp.screen_match_details(None, ON)["summary"]["excluded"] == 0
    assert gp.screen_match_details({"home": None, "away": None}, ON)["summary"]["homeScraped"] == 0
    assert gp.screen_match_details({}, ON)["home"] == []


def test_md_absent_cell_is_md_null_not_corruption():
    r = gp.screen_match_details({"home": [{"gf": 3, "htGf": 1}, {"gf": 2, "htGf": 1}, {"gf": 4, "htGf": 2}],
                                 "away": [{"gf": 1, "htGf": 1}]}, ON)  # fmt: skip
    s = r["summary"]
    assert s["excluded"] == 0 and s["homeKept"] == 3 and s["awayKept"] == 1
    assert s["rules"] == ["MD-NULL"] and s["reportedOnly"] == ["MD-NULL"]
    assert r["home"][0]["gf"] == 3 and r["home"][0]["ga"] == 0 and r["home"][0]["htGf"] == 1


# ── R4 backfill ──────────────────────────────────────────────────────────────


def test_backfill_pooled_share_clamped_up_and_scraped_box_untouched():
    r = gp.backfill_half_splits([
        {"venue": "home", "gf": 2, "ga": 1, "htGf": 1, "htGa": 0},
        {"venue": "home", "gf": 1, "ga": 1, "htGf": None, "htGa": None},
    ])  # fmt: skip
    assert r["share"] == 0.35 and r["inferred"] == 1
    assert r["boxes"][1]["htGf"] == 0 and r["boxes"][1]["htGa"] == 0 and r["boxes"][1]["htInferred"] is True
    assert "htInferred" not in r["boxes"][0]


def test_backfill_default_share_and_clamp_bounds():
    d = gp.backfill_half_splits([{"venue": "home", "gf": 2, "ga": 2, "htGf": None, "htGa": None}])
    assert d["share"] == 0.44 and d["boxes"][0]["htGf"] == 1 and d["boxes"][0]["htGa"] == 1
    hi = gp.backfill_half_splits([{"venue": "home", "gf": 10, "ga": 0, "htGf": None, "htGa": None}], 0.9)
    assert hi["share"] == 0.62 and hi["boxes"][0]["htGf"] <= 10 and hi["boxes"][0]["htGa"] <= 0
    lo = gp.backfill_half_splits([{"venue": "home", "gf": 3, "ga": 3, "htGf": None, "htGa": None}], 0.1)
    assert lo["share"] == 0.35 and lo["boxes"][0]["htGf"] == 1  # round(1.05) = 1


def test_backfill_js_round_half_up_not_bankers():
    # gf=5 * 0.5 = 2.5 -> JS Math.round = 3 (Python round() would give 2)
    r = gp.backfill_half_splits([{"venue": "home", "gf": 5, "ga": 0, "htGf": None, "htGa": None}], 0.5)
    assert r["share"] == 0.5 and r["boxes"][0]["htGf"] == 3


def test_backfill_keeps_scraped_htgf_when_only_htga_missing_and_per_field_provenance():
    r = gp.backfill_half_splits([{"venue": "home", "gf": 3, "ga": 2, "htGf": 2, "htGa": None}], 0.5)
    assert r["boxes"][0]["htGf"] == 2 and r["boxes"][0]["htGa"] == 1 and r["boxes"][0]["htInferred"] is True
    s = gp.screen_match_details({"home": [
        {"gf": 2, "ga": 1, "htGf": 1, "htGa": 0},
        {"gf": 4, "ga": 2},
        {"gf": 3, "ga": 1, "htGf": 2},
    ]}, ON)  # fmt: skip
    h = s["home"]
    assert "htInferred" not in h[0]
    assert h[1]["htGfInferred"] is True and h[1]["htGaInferred"] is True
    assert h[2]["htGf"] == 2 and "htGfInferred" not in h[2] and h[2]["htGaInferred"] is True
    assert s["summary"]["htInferred"] == 2


# ── R5 clusters ──────────────────────────────────────────────────────────────


def _row(gf, ga, date, rule="MD-TOTAL-HARD"):
    return {"side": "home", "index": 0, "gf": gf, "ga": ga, "htGf": None, "htGa": None,
            "date": date, "rule": rule, "detail": "", "excluded": True}  # fmt: skip


def test_clusters_same_shape_two_scopes():
    fx = [{"key": k, "league": "Tercera Federacion", "ledger": [_row(20, 21, "2026-08-23")]} for k in ("A|B", "C|D", "E|F")]
    cl = gp.detect_feed_corruption_clusters(fx, 3)
    assert len(cl) == 2
    narrow = next(c for c in cl if c["scope"] == "league-date")
    assert narrow["league"] == "Tercera Federacion" and narrow["modalShape"] == "20-21"
    assert narrow["fixtures"] == 3 and narrow["modalTotal"] == 41 and narrow["samples"] == ["A|B", "C|D", "E|F"]
    wide = next(c for c in cl if c["scope"] == "date")
    assert wide["league"] is None and wide["fixtures"] == 3


def test_clusters_key_is_date_when_shapes_differ():
    fx = [
        {"key": "A|B", "league": "Serie D, Group F", "ledger": [_row(8, 7, "2026-08-30")]},
        {"key": "C|D", "league": "Serie D, Group A", "ledger": [_row(7, 8, "2026-08-30")]},
        {"key": "E|F", "league": "Serie D, Group E", "ledger": [_row(7, 8, "2026-08-30")]},
    ]
    cl = gp.detect_feed_corruption_clusters(fx, 3)
    assert len(cl) == 1
    assert (cl[0]["scope"], cl[0]["modalShape"], cl[0]["modalTotal"], cl[0]["fixtures"]) == ("date", "7-8", 15, 3)


def test_clusters_boundary_two_fixtures_is_not_a_cluster_three_is():
    two = [{"key": k, "league": "Serie D", "ledger": [_row(12, 0, "2026-09-09")]} for k in ("A|B", "C|D")]
    assert gp.detect_feed_corruption_clusters(two, 3) == []
    three = two + [{"key": "E|F", "league": "Serie D", "ledger": [_row(12, 0, "2026-09-09")]}]
    assert len(gp.detect_feed_corruption_clusters(three, 3)) == 2


def test_clusters_ignore_soft_null_and_undated_rows():
    for rule in ("MD-TOTAL-SOFT", "MD-NULL"):
        fx = [{"key": k, "league": "L", "ledger": [_row(5, 4, "2026-09-09", rule)]} for k in ("A|B", "C|D", "E|F")]
        assert gp.detect_feed_corruption_clusters(fx, 3) == []
    undated = [{"key": k, "league": "L", "ledger": [_row(12, 3, None)]} for k in ("A|B", "C|D", "E|F")]
    assert gp.detect_feed_corruption_clusters(undated, 3) == []


# ── X15 senior-men's soft-band exclusion ─────────────────────────────────────


def test_x15_bound_constant_and_9_vs_10_boundary():
    assert gp.MD_SOFT_MAX_SENIOR_MEN_TOTAL == 9
    ten = gp.screen_match_details({"league": "3. Division, Group 2", "home": [{"venue": "home", "gf": 0, "ga": 10, "date": "14/09/26"}]}, ON)
    assert ten["home"] == [] and ten["summary"]["excluded"] == 1 and ten["summary"]["softExcluded"] == 1
    assert ten["summary"]["rules"] == ["MD-TOTAL-SOFT"] and ten["summary"]["reportedOnly"] == []
    nine = gp.screen_match_details({"league": "First Division", "home": [{"venue": "home", "gf": 5, "ga": 4, "date": "13/09/26"}]}, ON)
    assert len(nine["home"]) == 1 and nine["home"][0]["gf"] == 5
    assert nine["summary"]["excluded"] == 0 and nine["summary"]["softExcluded"] == 0
    assert nine["summary"]["reportedOnly"] == ["MD-TOTAL-SOFT"] and nine["summary"]["softOverSeniorBoundKept"] == 0


def test_x15_both_sides_independent():
    r = gp.screen_match_details({
        "league": "UEFA Nations League",
        "home": [{"venue": "home", "gf": 5, "ga": 6, "htGf": 2, "htGa": 3, "date": "06/09/26"}],
        "away": [{"venue": "away", "gf": 4, "ga": 6, "htGf": 2, "htGa": 3, "date": "06/09/26"},
                 {"venue": "away", "gf": 1, "ga": 1, "htGf": 0, "htGa": 1, "date": "02/09/26"}],
    }, ON)  # fmt: skip
    assert r["home"] == [] and len(r["away"]) == 1 and r["away"][0]["gf"] == 1
    assert r["summary"]["excluded"] == 2 and r["summary"]["softExcluded"] == 2


def test_x15_youth_women_flag_only_but_unknown_league_does_not_guess():
    for lg in ("Kansallinen Liiga, Women", "U21 Friendly Games", "Liga MX Femenino"):
        r = gp.screen_match_details({"league": lg, "home": [{"gf": 10, "ga": 0}]}, ON)
        assert len(r["home"]) == 1 and r["summary"]["excluded"] == 0
        assert r["summary"]["softOverSeniorBoundKept"] == 1 and r["summary"]["archetype"] == "YOUTH_WOMEN"
    r = gp.screen_match_details({"home": [{"gf": 10, "ga": 0}]}, ON)  # no league
    assert len(r["home"]) == 1 and r["summary"]["archetype"] == "UNKNOWN"
    assert r["summary"]["softOverSeniorBoundKept"] == 1


def test_x15_reason_text_and_ledger_marking():
    r = gp.screen_match_details({"league": "Kolmonen", "home": [{"gf": 2, "ga": 8, "date": "01/09/26"}]}, ON)
    row = r["summary"]["ledger"][0]
    assert row["excludedBy"] == "X15-SENIOR-MEN-SOFT" and row["excluded"] is True
    assert 'total 10 > 9 in senior men\'s league "Kolmonen"' in row["detail"]
    assert "EXCLUDED (X15)" in gp.format_md_ledger_row(row)


def test_x15_predicate_modes_and_rule_gate():
    row = {"gf": 0, "ga": 10, "rule": "MD-TOTAL-SOFT"}
    got = gp.is_feed_corruption_excluded(row, "Liga 3", ON)
    assert got["archetype"] == "SENIOR_MEN" and got["total"] == 10 and "senior men's league" in got["reason"]
    assert gp.is_feed_corruption_excluded(row, "Liga 3", SHADOW) is None
    assert gp.is_feed_corruption_excluded(row, "Liga 3", OFF) is None
    assert gp.is_feed_corruption_excluded({**row, "rule": "MD-TOTAL-HARD"}, "Liga 3", ON) is None
    assert gp.is_feed_corruption_excluded({"gf": 5, "ga": 4, "rule": "MD-TOTAL-SOFT"}, "Liga 3", ON) is None


def test_x15_shadow_records_nothing_dropped_and_off_verbatim():
    inp = {"league": "Liga 3", "home": [{"venue": "home", "gf": 0, "ga": 10, "date": "x"}]}
    sh = gp.screen_match_details(inp, SHADOW)
    assert len(sh["home"]) == 1 and sh["summary"]["excluded"] == 0 and sh["summary"]["softExcluded"] == 0
    off = gp.screen_match_details(inp, OFF)
    assert len(off["home"]) == 1 and off["summary"]["ledger"] == []


def test_archetype_classifier():
    assert gp.md_league_archetype("Liga Premier Serie B") == "SENIOR_MEN"  # bare 'b' is not youth
    assert gp.md_league_archetype("Brasileiro Serie B") == "SENIOR_MEN"
    assert gp.md_league_archetype("U21 UEFA European Championship, Qualification") == "YOUTH_WOMEN"
    assert gp.md_league_archetype("Super League, Women") == "YOUTH_WOMEN"
    assert gp.md_league_archetype("Club Friendly Games") == "SENIOR_MEN"
    assert gp.md_league_archetype(None) == "UNKNOWN" and gp.md_league_archetype("   ") == "UNKNOWN"


def test_x15_soft_enforce_excludes_youth_band_and_hard_unchanged():
    soft = gp.screen_match_details({"league": "U21 Friendly Games", "home": [{"gf": 6, "ga": 3}]}, {**ON, "softEnforce": True})
    assert soft["summary"]["excluded"] == 1 and soft["summary"]["softExcluded"] == 0  # not an X15 exclusion
    hard = gp.screen_match_details({"league": "U21 Friendly Games", "home": [{"gf": 12, "ga": 0}]}, ON)
    assert hard["summary"]["excluded"] == 1 and hard["summary"]["rules"] == ["MD-TOTAL-HARD"]
