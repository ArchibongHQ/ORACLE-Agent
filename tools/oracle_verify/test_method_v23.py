"""Â§23 (METHOD_VERSION 2026-10-15.1) in the independent verifier: unit tests built from the plan/spec text.

Hand-built inputs only (no engine imports, rule D20). Covers the per-market SOP screens
(pass / fail / na for every rule), the empirical maths, the totals-direction rule, analyst
verdict application, the live-only NOT_ALLOWED_MARKET / PICK_FLOOR drops, the seven slips
(kinds, Elite exclusions, kickoff windows, no padding) and the negative-binomial corner maths.

Contract shape used: `P["slips"]` is the seven-slip block (kinds, labels, max_legs, elite, goals,
btts_gg, morning, evening); the pre-2026-10-15 slip settings live at `P["reference_profile"]["slips"]`.
"""

from __future__ import annotations

import copy
import math

import pytest

from tools.oracle_verify import VERIFIER_METHOD_VERSION, checks, checks7, slips7, sop
from tools.oracle_verify import selection_score as SSel
from tools.oracle_verify import grid as gr
from tools.oracle_verify import method as mt
from tools.oracle_verify import slips20 as s20
from tools.oracle_verify.conftest import NOW
from tools.oracle_verify.data import market_index, parse_iso, resolve_profile
from tools.oracle_verify.devig import shin_book, shin_two_way

HOME, AWAY = "Redtown", "Bluetown"
NOW_TS = parse_iso("2026-10-15T08:30:00Z").timestamp()
NOW_ISO = "2026-10-15T08:30:00Z"
DAY = 86400.0

OLD_KINDS = ("ELITE", "GOALS_RICH", "OVER15", "AH", "INSURANCE", "MORNING", "EVENING", "LONGSHOTS", "RANDOM",
             "GOALS_FAV", "DC12", "CORNERS", "BHU15_NO", "BANKERS", "GOALS", "GOALRICH", "ACCA39", "FULL")


# --- builders -----------------------------------------------------------------------------------

def rw(gf, ga, venue="home", ht=None):
    r = {"venue": venue, "gf": gf, "ga": ga}
    if ht is not None:
        r["htGf"], r["htGa"] = ht
    return r


def rows(pairs, venue="home"):
    return [rw(f, c, venue) for f, c in pairs]


def meeting(home_team, away_team, hg, ag, days_ago=100, dated=True):
    m = {"home_team": home_team, "away_team": away_team, "home_goals": hg, "away_goals": ag}
    if dated:
        m["uts"] = NOW_TS - days_ago * DAY
    return m


def mkt(name, spec, pairs):
    return {"name": name, "specifier": spec, "outcomes": [{"desc": d, "odds": o} for d, o in pairs]}


def mk_ev(home_rows, away_rows, h2h=None, markets=None, standings=None, league="Test League",
          ko="2026-10-15T15:00:00Z", eid="sr:1"):
    stats = {"recentMatchDetails": {"home": list(home_rows), "away": list(away_rows)}}
    if h2h is not None:
        stats["h2h"] = {"matches": h2h}
    if standings is not None:
        stats["standings"] = standings
    return {"eventId": eid, "home": HOME, "away": AWAY, "league": league, "kickoff_utc": ko, "stats": stats,
            "odds": {"allMarkets": list(markets or [])}}


def cd(mid, fair=0.5, edge_vote=0.10):
    return {"market_id": mid, "fair": fair, "edge_vote": edge_vote}


def reasons_of(mid, ev, P, fair=0.6, edge_vote=0.10):
    return sop.screen(cd(mid, fair, edge_vote), ev, P, NOW_TS)["reasons"]


FIVE_PASS = rows([(2, 1)] * 5)
FIVE_AWAY = rows([(1, 2)] * 5, "away")


# --- version / contract shape --------------------------------------------------------------------

def test_version_and_contract_shape(P):
    assert VERIFIER_METHOD_VERSION == P["METHOD_VERSION"] == "2026-10-19.3"
    assert "slips7" not in P  # renamed to `slips` in the contract
    # [2026-10-21] The contract declares twelve kinds: the owner added slip 12
    # `XG_BACKED`. The verifier ranks the eleven it models and reports the
    # twelfth as unmodelled (§23 twelve-slip reality, PIPELINE_MAP §3b R2).
    assert P["slips"]["kinds"] == ["ELITE_BANKERS", "TOP39", "BTTS_GG", "GOALS_ONLY", "CORNERS_OVER",
                                   "MORNING_KO", "EVENING_KO", "HALVES", "DEFENCE", "RESULTS", "SPECIALS",
                                   "XG_BACKED"]
    assert slips7.ORDER == tuple(k for k in P["slips"]["kinds"] if k in slips7.MODELLED_KINDS)
    assert slips7.kinds(P) == tuple(P["slips"]["kinds"])
    assert P["slips"]["goals"]["exclude_cup"] is True  # B5: Goals excludes cup fixtures
    assert resolve_profile(P, "normative")["seven"] is True
    assert resolve_profile(P, "reference")["seven"] is False
    assert "odds_min" not in P["gates"] and "odds_max" not in P["gates"]
    rp = P["reference_profile"]
    assert (rp["odds_min"], rp["odds_max"]) == (1.25, 3.2) and "slips" in rp


def test_seven_goal_rows_only_allowed_and_unknown_id_raises(P):
    rows_ = mt.seven_goal_rows(P)
    ids = [r["id"] for r in rows_]
    assert sorted(ids) == sorted(P["allowed_markets"]["ids"]) and "btts_yes" in ids
    # Owner activation 2026-10-21: the formerly shadow/restricted goal rows are
    # now in the verifier universe too; AH rungs stay dynamic (prefix-admitted).
    for mid in ("x12_a", "dnb_h", "ou_u15", "ou_u2", "ou_u3",
                "tth_u15", "hsh_1h", "cs_1h_h", "wtn_h", "btts_no", "orh25_no"):
        assert mid in ids, mid
    assert not any(i.startswith("ah_") for i in ids)
    Q = copy.deepcopy(P)
    Q["allowed_markets"]["ids"] = Q["allowed_markets"]["ids"] + ["not_a_market"]
    with pytest.raises((ValueError, KeyError)):  # V7: unknown ids must not be dropped silently
        mt.seven_goal_rows(Q)


def test_is_allowed_id(P):
    assert mt.is_allowed_id("ou_o25", P) and mt.is_allowed_id("btts_yes", P)
    assert mt.is_allowed_id("cor_t_o95", P) and mt.is_allowed_id("cor_h_o35", P) and mt.is_allowed_id("cor_a_o65", P)
    for good in ("dc_12", "x12_h", "ou_o05", "ou_o35", "dnb_h", "fh_o05",
                 "ah_h_-1", "ah_home_-1", "ah_a_1", "ou_u2", "tth_u15", "orh25_no",
                 "cards_ou_o25", "cor_1h_hcp_m05", "cards_1x2_h", "offsides_1x2_h"):
        assert mt.is_allowed_id(good, P), good
    for bad in ("cor75", "cards_unknown_1x2", "cards_unknown", "nonsense_1", None):
        assert not mt.is_allowed_id(bad, P), bad


# --- pick-time floor (A2) -------------------------------------------------------------------------

@pytest.mark.parametrize("mid", ["ou_o15", "tth_o05", "tta_o05"])
def test_floor_strict_for_named_ids(P, mid):
    assert sop.floor_ok(mid, 1.25, P) is False  # strictly greater
    assert sop.floor_ok(mid, 1.2499, P) is False
    assert sop.floor_ok(mid, 1.26, P) is True
    assert sop.floor_ok(mid, None, P) is False


def test_floor_none_for_every_other_id(P):
    for mid in ("ou_o25", "ou_u35", "tth_o15", "btts_yes", "cor_t_o95", "bhu15_no"):
        assert sop.floor_ok(mid, 1.01, P) is True and sop.floor_ok(mid, 9.0, P) is True


# --- SOP: helpers -------------------------------------------------------------------------------

def test_scored_and_conceded_rate_missing_counts_as_miss():
    r = [rw(1, 0), rw(None, 2), rw(0, 0), rw(2, None)]
    assert sop.scored_rate(r) == 0.5      # gf>=1: rows 1 and 4
    assert sop.conceded_rate(r) == 0.25   # ga>=1: row 2 only (None is a miss)
    assert sop.scored_rate([]) == 0.0 and sop.conceded_rate([]) == 0.0


# --- SOP: LOW_SCORING (ou_o15, ou_o2) --------------------------------------------------------------

@pytest.mark.parametrize("mid", ["ou_o15", "ou_o2"])
def test_low_scoring_pass_fail_na(P, mid):
    # pass: strong side 5/5 scored, other side 2/5 (0.4, boundary inclusive)
    other = rows([(1, 1), (1, 1), (0, 2), (0, 2), (0, 2)], "away")
    ev = mk_ev(FIVE_PASS, other)
    assert "LOW_SCORING" not in reasons_of(mid, ev, P)
    # boundary: strong side exactly 0.8, other exactly 0.4
    ev = mk_ev(rows([(1, 0)] * 4 + [(0, 1)]), other)
    assert "LOW_SCORING" not in reasons_of(mid, ev, P)
    # fail: other side below 0.4
    ev = mk_ev(FIVE_PASS, rows([(1, 1), (0, 2), (0, 2), (0, 2), (0, 2)], "away"))
    assert "LOW_SCORING" in reasons_of(mid, ev, P)
    # fail: neither side reaches 0.8 (both 0.6)
    six = rows([(1, 0)] * 3 + [(0, 1)] * 2)
    ev = mk_ev(six, rows([(1, 0)] * 3 + [(0, 1)] * 2, "away"))
    assert "LOW_SCORING" in reasons_of(mid, ev, P)
    # na: fewer than minimums.recent_records_min rows on one side -> pass-through
    ev = mk_ev(FIVE_PASS, rows([(0, 3)] * 3, "away"))
    s = sop.screen(cd(mid), ev, P, NOW_TS)
    assert s["ok"] and s["reasons"] == [] and s["detail"].get("na")


# --- SOP: CONSISTENCY (ou_o25, ou_o3, tth_o15) --------------------------------------------------------

@pytest.mark.parametrize("mid", ["ou_o25", "ou_o3"])
def test_consistency_match_overs_pass_fail_na(P, mid):
    ev = mk_ev(FIVE_PASS, FIVE_AWAY)
    assert "CONSISTENCY" not in reasons_of(mid, ev, P)
    # boundary: scored 3 of 5 on each side is still fine
    ev = mk_ev(rows([(1, 1)] * 3 + [(0, 1)] * 2), rows([(1, 1)] * 3 + [(0, 1)] * 2, "away"))
    assert "CONSISTENCY" not in reasons_of(mid, ev, P)
    # fail: a side scored in only 2 of 5
    ev = mk_ev(FIVE_PASS, rows([(0, 1)] * 3 + [(1, 1)] * 2, "away"))
    assert "CONSISTENCY" in reasons_of(mid, ev, P)
    # fail: miser veto - both sides score but neither concedes in 3 of 5
    ev = mk_ev(rows([(1, 0)] * 5), rows([(1, 0)] * 5, "away"))
    assert "CONSISTENCY" in reasons_of(mid, ev, P)
    # na: short data
    ev = mk_ev(rows([(0, 0)] * 5), rows([(0, 0)] * 3, "away"))
    assert "CONSISTENCY" not in reasons_of(mid, ev, P)


def test_consistency_home_team_over_15(P):
    venue = lambda gfs, v: [rw(g, 0, v) for g in gfs]  # noqa: E731
    ok = mk_ev(venue([2, 3, 2, 0, 0], "home"), FIVE_AWAY)
    assert "CONSISTENCY" not in reasons_of("tth_o15", ok, P)
    bad = mk_ev(venue([2, 2, 0, 0, 1], "home"), FIVE_AWAY)
    assert "CONSISTENCY" in reasons_of("tth_o15", bad, P)
    # na: no home-venue rows at all
    na = mk_ev(venue([0, 0, 0, 0, 0], "away"), FIVE_AWAY)
    assert "CONSISTENCY" not in reasons_of("tth_o15", na, P)
    # na: short data
    short = mk_ev(venue([0, 0, 0], "home"), FIVE_AWAY)
    assert "CONSISTENCY" not in reasons_of("tth_o15", short, P)


# --- SOP: SLUMP (ou_u35, ou_u45) ----------------------------------------------------------------------

SEASON_35 = {"home": {"played": 10, "gf": 20, "ga": 15}, "away": {"played": 10, "gf": 15, "ga": 20}}  # 3.5 gpg


@pytest.mark.parametrize("mid", ["ou_u35", "ou_u45"])
def test_slump_pass_fail_na(P, mid):
    low = rows([(0, 1)] * 5)  # recent 1.0 gpg: season 3.5 - 1.0 > 0.8 -> fires
    ev = mk_ev(low, rows([(0, 1)] * 5, "away"), standings=SEASON_35)
    assert "SLUMP" in reasons_of(mid, ev, P)
    ok = mk_ev(FIVE_PASS, FIVE_AWAY, standings=SEASON_35)  # recent 3.0 gpg: gap 0.5
    assert "SLUMP" not in reasons_of(mid, ok, P)
    # na: short data and missing standings never fail
    assert "SLUMP" not in reasons_of(mid, mk_ev(low[:3], rows([(0, 1)] * 5, "away"), standings=SEASON_35), P)
    assert "SLUMP" not in reasons_of(mid, mk_ev(low, rows([(0, 1)] * 5, "away")), P)


# --- SOP: TEAM_BLANKS (tth_o05 / tta_o05) -------------------------------------------------------------

def test_team_blanks_home(P):
    home = rows([(1, 0), (2, 0), (0, 0), (3, 0), (1, 0)])        # scored in 4 of 5
    away_ok = rows([(0, 0), (0, 0), (1, 1), (1, 1), (0, 2)], "away")  # 2 clean sheets (ga == 0)
    assert "TEAM_BLANKS" not in reasons_of("tth_o05", mk_ev(home, away_ok), P)
    # fail: backed side scored in only 3 of 5
    assert "TEAM_BLANKS" in reasons_of("tth_o05", mk_ev(rows([(1, 0), (2, 0), (0, 0), (0, 0), (1, 0)]), away_ok), P)
    # fail: opponent kept 3 clean sheets
    away_cs = rows([(0, 0), (0, 0), (1, 0), (1, 1), (0, 2)], "away")
    assert "TEAM_BLANKS" in reasons_of("tth_o05", mk_ev(home, away_cs), P)
    # na
    assert "TEAM_BLANKS" not in reasons_of("tth_o05", mk_ev(home[:3], away_cs), P)


def test_team_blanks_away_mirrors(P):
    away = rows([(1, 0), (2, 0), (0, 0), (3, 0), (1, 0)], "away")
    home_ok = rows([(0, 0), (0, 0), (1, 1), (1, 1), (0, 2)])
    assert "TEAM_BLANKS" not in reasons_of("tta_o05", mk_ev(home_ok, away), P)
    assert "TEAM_BLANKS" in reasons_of("tta_o05", mk_ev(home_ok, rows([(0, 0)] * 2 + [(1, 0)] * 3, "away")), P)
    home_cs = rows([(0, 0), (0, 0), (1, 0), (1, 1), (0, 2)])
    assert "TEAM_BLANKS" in reasons_of("tta_o05", mk_ev(home_cs, away), P)
    assert "TEAM_BLANKS" not in reasons_of("tta_o05", mk_ev(home_cs, away[:3]), P)


# --- SOP: AWAY_FORM (form only; the vote edge belongs to the team gate) ---------------------------------

def _away_ev(gfs, venue="away"):
    return mk_ev(FIVE_PASS, [rw(g, 0, venue) for g in gfs])


def test_away_form_pass_fail_na(P):
    assert "AWAY_FORM" not in reasons_of("tta_o15", _away_ev([2, 3, 2, 0, 1]), P)
    assert "AWAY_FORM" in reasons_of("tta_o15", _away_ev([2, 2, 0, 0, 1]), P)
    # na: no away-venue rows
    assert "AWAY_FORM" not in reasons_of("tta_o15", _away_ev([0, 0, 0, 0, 0], venue="home"), P)
    # na: short data
    assert "AWAY_FORM" not in reasons_of("tta_o15", mk_ev(FIVE_PASS, [rw(0, 0, "away")] * 3), P)


def test_away_form_screen_ignores_edge_but_team_gate_enforces_it(P):
    ev = _away_ev([2, 3, 2, 0, 1])
    # V2: the SOP rule is form only - a low vote edge must not produce AWAY_FORM from the screen ...
    assert "AWAY_FORM" not in reasons_of("tta_o15", ev, P, edge_vote=0.0)
    # ... the vote edge (>= 0.05) is the team gate's job, and the price bar is gone live.
    ok, why = mt.team_gate_ok(ev, "tta_o15", 0.01, 5.0, 0.5, False, P, use_price=False)
    assert (ok, why) == (False, "AWAY_FORM")
    assert mt.team_gate_ok(ev, "tta_o15", 0.05, 5.0, 0.5, False, P, use_price=False) == (True, None)
    # with bad form the team gate fails regardless of edge
    assert mt.team_gate_ok(_away_ev([2, 2, 0, 0, 1]), "tta_o15", 0.20, 1.5, 0.5, False, P, use_price=False)[0] is False


# --- SOP: ROUTE_WEAK (orh25 / ora25) ----------------------------------------------------------------

def _route_ev(x12, ou25, rows_h=FIVE_PASS, rows_a=FIVE_AWAY):
    ms = []
    if x12:
        ms.append(mkt("1X2", "", [("Home", x12[0]), ("Draw", x12[1]), ("Away", x12[2])]))
    if ou25:
        ms.append(mkt("Over/Under", "total=2.5", [("Over 2.5", ou25[0]), ("Under 2.5", ou25[1])]))
    return mk_ev(rows_h, rows_a, markets=ms)


def test_route_weak_pass_fail_na(P):
    book = shin_book([2.0, 3.4, 4.0], P["devig"]["z_tol"], P["devig"]["max_iter"])[0]
    assert book[0] >= 0.40 > book[2]
    # pass via the backed side's fair >= 0.40 (home strong; Over 2.5 weak)
    ev = _route_ev(("2.0", "3.4", "4.0"), ("2.5", "1.55"))
    assert "ROUTE_WEAK" not in reasons_of("orh25", ev, P)
    # the away mirror reads the AWAY fair (0.2x) -> that route is weak and so is Over 2.5
    assert "ROUTE_WEAK" in reasons_of("ora25", ev, P)
    # pass via Over 2.5 fair >= 0.50 although the side is weak
    ev = _route_ev(("3.2", "3.3", "2.3"), ("1.6", "2.3"))
    assert "ROUTE_WEAK" not in reasons_of("orh25", ev, P)
    # fail: side fair < 0.40 AND Over 2.5 fair < 0.50
    ev = _route_ev(("3.2", "3.3", "2.3"), ("2.2", "1.65"))
    assert "ROUTE_WEAK" in reasons_of("orh25", ev, P)
    assert "ROUTE_WEAK" not in reasons_of("ora25", ev, P)  # away fair ~0.4x
    # na: a book unpriced -> pass-through
    assert "ROUTE_WEAK" not in reasons_of("orh25", _route_ev(None, ("2.2", "1.65")), P)
    assert "ROUTE_WEAK" not in reasons_of("orh25", _route_ev(("3.2", "3.3", "2.3"), None), P)


# --- SOP: BTTS_FORM ------------------------------------------------------------------------------------

def test_btts_form_pass_fail_na(P):
    home = rows([(1, 1), (2, 1), (1, 0), (0, 1), (0, 0)])         # scored 3/5, conceded 3/5 (boundary)
    away = rows([(1, 2), (1, 1), (2, 1), (0, 0), (1, 0)], "away")  # scored 4/5, conceded 3/5
    assert "BTTS_FORM" not in reasons_of("btts_yes", mk_ev(home, away), P)
    weak_concede = rows([(1, 0), (1, 0), (1, 1), (1, 1), (0, 0)], "away")  # conceded 2/5
    assert "BTTS_FORM" in reasons_of("btts_yes", mk_ev(home, weak_concede), P)
    weak_score = rows([(0, 1), (0, 1), (1, 1), (1, 1), (0, 1)], "away")    # scored 2/5
    assert "BTTS_FORM" in reasons_of("btts_yes", mk_ev(home, weak_score), P)
    assert "BTTS_FORM" not in reasons_of("btts_yes", mk_ev(home, away[:3]), P)  # na


# --- SOP: EMPIRICAL (maths + per-market hit tests) -----------------------------------------------------

def _emp(ev, mid, fair, backed=None):
    return sop.empirical(ev, mid, fair, P_STATIC, backed, NOW_TS)


@pytest.fixture(autouse=True, scope="module")
def _bind_params(P):
    global P_STATIC
    P_STATIC = P


P_STATIC = None

TOTALS_H = [0, 1, 2, 3, 4]
TOTALS_A = [2, 3, 3, 4, 5]


def _totals_ev():
    return mk_ev([rw(t, 0) for t in TOTALS_H], [rw(t, 0, "away") for t in TOTALS_A])


@pytest.mark.parametrize("mid,hits,n", [
    ("ou_o15", 8, 10),   # T >= 2
    ("ou_o25", 6, 10),   # T >= 3
    ("ou_u35", 7, 10),   # T <= 3
    ("ou_u45", 9, 10),   # T <= 4
    ("ou_o2", 6, 8),     # Asian Over 2: T >= 3 hits, the two T == 2 rows are refunds -> excluded from n
    ("ou_o3", 3, 7),     # Asian Over 3: T >= 4 hits, the three T == 3 rows excluded
])
def test_empirical_match_totals_hit_tests(mid, hits, n):
    d = _emp(_totals_ev(), mid, 0.5)
    assert (d["hits"], d["n"]) == (hits, n)
    assert d["emp"] == pytest.approx((hits + 4 * 0.5) / (n + 4), abs=1e-12)


def test_empirical_formula_and_fail_boundary():
    ev = _totals_ev()
    # ou_o25: hits 6, n 10, k = 4. fail iff emp <= fair - 0.10.
    for fair, expect_fail in ((0.9, True), (0.8, True), (0.75, True), (0.7, False), (0.5, False)):
        d = _emp(ev, "ou_o25", fair)
        assert d["emp"] == pytest.approx((6 + 4 * fair) / 14, abs=1e-12)
        assert d["fail"] is expect_fail, (fair, d)
        assert d["fail"] == (d["n"] >= 6 and d["emp"] <= fair - 0.10)


def test_empirical_hand_calc_with_h2h_window_and_orientation():
    home = rows([(2, 1), (1, 0), (0, 0), (3, 2), (1, 1)])            # T 3,1,0,5,2
    away = rows([(1, 0), (2, 2), (0, 1), (1, 1), (2, 1)], "away")     # T 1,4,1,2,3
    h2h = [meeting(HOME, AWAY, 2, 1),                                  # T 3 -> hit
           meeting(AWAY, HOME, 0, 0),                                  # T 0
           meeting(HOME, AWAY, 5, 5, days_ago=7 * 365),                # older than h2h_max_years (6): excluded
           meeting(HOME, AWAY, 4, 4, dated=False)]                     # undated: skipped
    ev = mk_ev(home, away, h2h)
    d = _emp(ev, "ou_o25", 0.6)
    assert (d["hits"], d["n"]) == (5, 12)
    assert d["emp"] == pytest.approx((5 + 4 * 0.6) / 16) and d["emp"] == pytest.approx(0.4625)
    assert d["fail"] is True                                           # 0.4625 <= 0.6 - 0.10
    assert _emp(ev, "ou_o25", 0.45)["fail"] is False                   # 0.425 > 0.35


def test_empirical_needs_min_rows_and_missing_scores_are_misses():
    few = mk_ev(rows([(0, 0)] * 3), rows([(0, 0)] * 2, "away"))
    d = _emp(few, "ou_o15", 0.8)
    assert d["n"] == 5 and d["hits"] == 0 and d["fail"] is False       # n < min_rows (6)
    six = mk_ev(rows([(0, 0)] * 3), rows([(0, 0)] * 3, "away"))
    d = _emp(six, "ou_o15", 0.8)
    assert d["n"] == 6 and d["emp"] == pytest.approx(3.2 / 10) and d["fail"] is True
    missing = mk_ev([rw(None, None)] * 3, [rw(None, 1, "away")] * 3)
    d = _emp(missing, "ou_o15", 0.8)
    assert (d["hits"], d["n"]) == (0, 6) and d["fail"] is True         # missing scores counted, as misses


TEAM_H = [(2, 0), (0, 2), (1, 3), (0, 0), (3, 1)]
TEAM_A = [(1, 2), (2, 0), (0, 1), (2, 2), (0, 0)]


def test_empirical_team_totals_backed_and_opponent_rows():
    ev = mk_ev(rows(TEAM_H), rows(TEAM_A, "away"))
    # tth_o05 (L 0.5): home gf > 0.5 -> 3 (2,1,3); away rows' ga > 0.5 -> 3 (2,1,2)
    d = _emp(ev, "tth_o05", 0.5, "home")
    assert (d["hits"], d["n"]) == (6, 10)
    # tta_o15 (L 1.5): away gf > 1.5 -> 2; home rows' ga > 1.5 -> 2
    d = _emp(ev, "tta_o15", 0.5, "away")
    assert (d["hits"], d["n"]) == (4, 10)
    # H2H oriented: AWAY hosted and won 2-0 -> upcoming-away scored 2 > 1.5 (hit); a 1-1 draw is a miss
    ev = mk_ev(rows(TEAM_H), rows(TEAM_A, "away"), [meeting(AWAY, HOME, 2, 0), meeting(HOME, AWAY, 1, 1)])
    d = _emp(ev, "tta_o15", 0.5, "away")
    assert (d["hits"], d["n"]) == (5, 12)


def test_empirical_btts_yes():
    home = rows([(1, 1), (2, 0), (0, 0), (2, 2), (1, 3)])
    away = rows([(0, 1), (1, 1), (3, 0), (2, 1), (0, 0)], "away")
    d = _emp(mk_ev(home, away), "btts_yes", 0.5)
    assert (d["hits"], d["n"]) == (5, 10)
    d = _emp(mk_ev(home[:4] + [rw(None, 1)], away), "btts_yes", 0.5)   # missing score = a miss, still in n
    assert (d["hits"], d["n"]) == (4, 10)


def test_empirical_bhu15_no_half_time_rule():
    A = rw(1, 0, ht=(1, 0))        # first half 1, second 0 -> miss
    B = rw(1, 1, ht=(1, 1))        # first half 2 -> hit
    C = rw(2, 1, ht=(0, 0))        # second half 3 -> hit
    D = rw(3, 0)                    # no half-time scores -> excluded from n
    E = {"venue": "home", "htGf": 1, "htGa": 1}   # V3: HT-only row, first half 2+ -> hit (no FT needed)
    F = {"venue": "away", "htGf": 0, "htGa": 0}   # HT-only, first half < 2, second half unknown -> miss
    ev = mk_ev([A, B, C, D, E], [F, A, A, A, A])
    d = _emp(ev, "bhu15_no", 0.5)
    assert (d["hits"], d["n"]) == (3, 9)


ORH_H = [(2, 0), (0, 1), (1, 1), (2, 2), (0, 3)]
ORH_A = [(0, 2), (1, 0), (2, 1), (1, 1), (3, 0)]


def test_empirical_x_or_over_rows_and_orientation():
    h2h = [meeting(HOME, AWAY, 1, 0), meeting(AWAY, HOME, 1, 0)]   # (1,0): home won; (0,1): away won, T=1
    ev = mk_ev(rows(ORH_H), rows(ORH_A, "away"), h2h)
    d = _emp(ev, "orh25", 0.5)
    # home rows: gf>ga or T>=3 -> 3; away rows: ga>gf or T>=3 -> 3; H2H: home side won -> 1
    assert (d["hits"], d["n"]) == (7, 12)
    d = _emp(ev, "ora25", 0.5)
    # away rows: gf>ga or T>=3 -> 3; home rows: ga>gf or T>=3 -> 3; H2H: away side won -> 1
    assert (d["hits"], d["n"]) == (7, 12)
    # orientation really decides: swap the meetings' venues and the H2H hit moves to the other market
    flipped = mk_ev(rows(ORH_H), rows(ORH_A, "away"),
                    [meeting(AWAY, HOME, 0, 1), meeting(HOME, AWAY, 0, 1)])  # (1,0) home won; (0,1) away won
    assert _emp(flipped, "orh25", 0.5)["hits"] == _emp(flipped, "ora25", 0.5)["hits"] == 7


def test_screen_reports_empirical_detail_and_failure(P):
    ev = mk_ev(rows([(0, 0)] * 5), rows([(0, 0)] * 5, "away"))
    s = sop.screen(cd("btts_yes", fair=0.6), ev, P, NOW_TS)
    assert not s["ok"] and "EMPIRICAL" in s["reasons"] and "BTTS_FORM" in s["reasons"]
    assert s["detail"]["empirical"]["n"] == 10 and s["detail"]["empirical"]["fail"] is True
    # a non-goal id passes through (corners use the game-state flag instead)
    s = sop.screen(cd("cor_t_o95"), ev, P, NOW_TS)
    assert s["ok"] and s["detail"].get("na")


# --- direction rule (B9 / Â§6.3) ----------------------------------------------------------------------

def _dc(mid, order, g=0.10, pv=0.6, odds=1.8, strong=True, vg=3, va=3, elig=True):
    return {"market_id": mid, "type_key": mid, "order": order, "edge_vote": g, "p_vote": pv, "odds": odds,
            "strong": strong, "supported": not strong, "vg": vg, "va": va, "eligible_pre_direction": elig}


R0 = {"eventId": "sr:1", "priority": 1, "dq": None}


def _dir(cands, P=None):
    sop.apply_direction(cands, R0, P_STATIC if P is None else P)
    return {c["market_id"]: c["direction_ok"] for c in cands}


def test_direction_best_side_wins_by_edge_not_odds():
    over = _dc("ou_o25", 0, g=0.06, odds=1.40)
    under = _dc("ou_u35", 1, g=0.10, odds=2.10)
    res = _dir([over, under])
    assert res == {"ou_o25": False, "ou_u35": True}
    assert over["direction_reason"] == sop.DIRECTION and "direction_reason" not in under


def test_direction_overs_win_and_best_of_each_side_is_compared():
    cands = [_dc("ou_o15", 0, g=0.04), _dc("ou_o25", 1, g=0.09), _dc("ou_u35", 2, g=0.07), _dc("ou_u45", 3, g=0.05)]
    assert _dir(cands) == {"ou_o15": True, "ou_o25": True, "ou_u35": False, "ou_u45": False}


def test_direction_tier_beats_edge_and_ties_go_to_canonical_order():
    sup_over = _dc("ou_o25", 0, g=0.14, strong=False, vg=2, va=2)
    strong_under = _dc("ou_u35", 1, g=0.04, strong=True)
    assert _dir([sup_over, strong_under]) == {"ou_o25": False, "ou_u35": True}
    tie_o, tie_u = _dc("ou_o25", 0), _dc("ou_u35", 1)
    assert _dir([tie_o, tie_u]) == {"ou_o25": True, "ou_u35": False}      # identical R: earlier canonical row
    tie_o, tie_u = _dc("ou_o25", 5), _dc("ou_u35", 1)
    assert _dir([tie_o, tie_u]) == {"ou_o25": False, "ou_u35": True}


def test_direction_one_sided_ineligible_and_non_total_untouched():
    assert _dir([_dc("ou_o25", 0), _dc("ou_o15", 1)]) == {"ou_o25": True, "ou_o15": True}
    assert _dir([_dc("ou_u35", 0), _dc("ou_u45", 1)]) == {"ou_u35": True, "ou_u45": True}
    # an ineligible candidate never takes part (its huge edge must not demote the other side)
    cands = [_dc("ou_o25", 0, g=0.14, elig=False), _dc("ou_u35", 1, g=0.05)]
    assert _dir(cands) == {"ou_o25": True, "ou_u35": True}
    other = [_dc("btts_yes", 0, g=0.01), _dc("tth_o15", 1, g=0.01), _dc("ou_o25", 2), _dc("ou_u35", 3, g=0.02)]
    res = _dir(other)
    assert res["btts_yes"] and res["tth_o15"] and res["ou_o25"] and not res["ou_u35"]


def test_direction_rule_switch_off(P):
    Q = copy.deepcopy(P)
    Q["sop"]["direction_rule"] = False
    assert _dir([_dc("ou_o25", 0, g=0.05), _dc("ou_u35", 1, g=0.10)], Q) == {"ou_o25": True, "ou_u35": True}


# --- analyst verdict application (Â§7.6 step 8 / Â§23.7) -------------------------------------------------

def _rec_with(cands, eid="sr:1"):
    for c in cands:
        c.setdefault("prov_eligible", True)
    return {"eventId": eid, "cands": cands}


def test_apply_verdicts_veto_downgrade_keep_unknown(P):
    cs = [{"type_key": "A"}, {"type_key": "B"}, {"type_key": "C"}, {"type_key": "D"}, {"type_key": "E"}]
    analysed = [_rec_with(cs)]
    verdicts = {"sr:1|A": {"action": "VETO", "reason": "dead rubber"},
                "sr:1|B": {"action": "DOWNGRADE", "reason": "thin"},
                "sr:1|C": {"action": "KEEP"},
                "sr:1|D": {"action": "MAYBE"},       # unknown action ignored
                }
    shortlist = {"sr:1|A", "sr:1|B", "sr:1|C", "sr:1|D"}  # E unreviewed
    mt.apply_analyst_verdicts(analysed, shortlist, verdicts, P)
    a, b, c, d, e = cs
    assert a["analyst"]["action"] == "VETO" and a["eligible_pre_direction"] is False
    assert b["analyst"]["action"] == "DOWNGRADE" and b["eligible_pre_direction"] is True   # no ranking effect
    assert c["analyst"]["action"] == "KEEP" and c["eligible_pre_direction"] is True
    assert d["analyst"] is None and d["eligible_pre_direction"] is True
    assert e["analyst"] is None and e["eligible_pre_direction"] is True                    # unreviewed = KEEP


def test_verdict_on_ineligible_or_unshortlisted_leg_is_ignored(P):
    bad = {"type_key": "X", "prov_eligible": False}
    out_of_list = {"type_key": "Y", "prov_eligible": True}
    analysed = [_rec_with([bad, out_of_list])]
    verdicts = {"sr:1|X": {"action": "VETO"}, "sr:1|Y": {"action": "VETO"}}
    mt.apply_analyst_verdicts(analysed, set(), verdicts, P)   # nothing shortlisted
    assert bad["analyst"] is None and bad["eligible_pre_direction"] is False   # ineligible stays ineligible
    assert out_of_list["analyst"] is None and out_of_list["eligible_pre_direction"] is True
    mt.apply_analyst_verdicts(analysed, {"sr:1|Y"}, None, P)                  # non-dict verdicts: all KEEP
    assert out_of_list["analyst"] is None


# --- seven slips: hand-built candidates -----------------------------------------------------------------

def cand(mid, *, odds=1.8, fair=0.62, pv=0.72, vg=3, va=3, vo=0, order=0, strong=True, analyst=None, tk=None, **kw):
    tk = tk or {"ou_o25": "Over/Under Over 2.5", "ou_o15": "Over/Under Over 1.5", "ou_u35": "Over/Under Under 3.5",
                "btts_yes": "GG/NG Yes", "tth_o15": "Home O/U Over 1.5",
                "cor_t_o95": "Corners - Over/Under Over 9.5", "cor_h_o35": "Home Team Total Corners Over 3.5"}.get(mid, mid)
    c = {"market_id": mid, "type_key": tk, "cat": tk.rsplit(" ", 2)[0], "side": " ".join(tk.rsplit(" ", 2)[1:]),
         "cap_type": tk, "odds": odds, "fair": fair, "p": pv, "p_vote": pv, "edge_vote": pv - fair,
         "strong": strong, "supported": not strong, "vg": vg, "va": va, "vo": vo,
         "green_groups": ["g%d" % i for i in range(vg)], "applicable_groups": ["g%d" % i for i in range(va)],
         "opposing_groups": ["o%d" % i for i in range(vo)], "floor_ok": True, "sop_ok": True, "team_gate_ok": True,
         "game_state_ok": True, "corners_eligible": True, "direction_ok": True, "analyst": analyst, "order": order,
         "book_as": {"market_name": tk, "specifier": "", "selection_desc": "x", "odds": odds}}
    c.update(kw)
    return c


def fixture(eid, cands, ko="2026-10-15T15:00:00Z", league="Test League", thin=False, cup=False, priority=1):
    return {"eventId": eid, "ev": {"eventId": eid, "home": HOME, "away": AWAY, "league": league, "kickoff_utc": ko},
            "cands": cands, "priority": priority, "thin": thin, "cup": cup, "dq": None}


def ids_of(slips, kind):
    return [x["eventId"] for x in slips[kind]]


def test_rank_key_edge_beats_odds_and_tier_beats_edge():
    r = R0
    big_edge_high_odds = cand("ou_o25", odds=2.5, fair=0.55, pv=0.70)
    small_edge_low_odds = cand("ou_o15", odds=1.30, fair=0.62, pv=0.67, order=1)
    assert slips7.rank_key(r, big_edge_high_odds) < slips7.rank_key(r, small_edge_low_odds)
    supported_big = cand("ou_o25", fair=0.50, pv=0.64, strong=False, vg=2, va=2)
    strong_small = cand("ou_o15", fair=0.60, pv=0.64, order=1)
    assert slips7.rank_key(r, strong_small) < slips7.rank_key(r, supported_big)
    more_green = cand("ou_o25", fair=0.60, pv=0.64, vg=3, va=3)
    fewer_green_bigger_edge = cand("ou_o15", fair=0.50, pv=0.64, vg=2, va=2, order=1)
    assert slips7.rank_key(r, more_green) < slips7.rank_key(r, fewer_green_bigger_edge)
    first, second = cand("ou_o25", order=0), cand("ou_o15", order=1)
    assert slips7.rank_key(r, first) < slips7.rank_key(r, second)  # canonical index is the last tie-break


def test_is_eligible_rules(P):
    r = fixture("sr:1", [])
    ok = cand("ou_o25")
    assert slips7.is_eligible(ok, r, P)
    for name, mut in (
        ("not allowed", {"market_id": "nonsense_1"}),
        ("floor", {"floor_ok": False}),
        ("sop", {"sop_ok": False}),
        ("team gate", {"team_gate_ok": False}),
        ("direction", {"direction_ok": False}),
        ("odds 1.0", {"odds": 1.0}),
        ("edge below edge_min", {"edge_vote": 0.02}),
        ("veto gap", {"edge_vote": 0.16}),
        ("p below p_min", {"p_vote": 0.49}),
        ("neither tier", {"strong": False, "supported": False}),
        ("analyst veto", {"analyst": {"action": "VETO"}}),
        # [2026-10-21 parity] the three §7.1 clauses the mirror was missing
        # (directive_select.py:455 track, :462 restricted, :466 selectable).
        ("not selectable", {"selectable": False}),
        ("shadow track", {"track": "shadow"}),
        ("restricted", {"restricted": True}),
    ):
        assert not slips7.is_eligible(dict(ok, **mut), r, P), name
    assert slips7.is_eligible(dict(ok, analyst={"action": "DOWNGRADE"}), r, P)      # DOWNGRADE does not make ineligible
    corner = cand("cor_t_o95")
    assert slips7.is_eligible(dict(corner, sop_ok=False, team_gate_ok=False), r, P)  # goal-only screens do not apply
    assert not slips7.is_eligible(dict(corner, game_state_ok=False), r, P)
    assert not slips7.is_eligible(dict(corner, corners_eligible=False), r, P)


def test_seven_choose_honours_selectable_false_like_the_engine(P):
    """[2026-10-21 parity] §7.1 `selectable` False is a refusal, not a preference.

    The live case: on sr:match:74165966 `Home To Win Either Half Yes` carries the
    biggest edge of the fixture but the type's slate count is 14, below
    `calibration.debias_min_n` 15, so the engine stamps the candidate
    `selectable False` and refuses it (directive_select.py:466). The verifier
    computed the same flag and then ignored it, picked the market, and reported a
    phantom METHOD_DISAGREEMENT against the engine's Away O/U Under 1.5.
    """
    flagged = cand("ou_o25", fair=0.55, pv=0.66, selectable=False)   # better R, but refused
    plain = cand("ou_o15", fair=0.60, pv=0.68, order=1)
    r = fixture("sr:1", [flagged, plain])
    assert slips7.rank_key(r, flagged) < slips7.rank_key(r, plain)   # it would win on R
    mt.seven_choose(r, P)
    assert r["pick"]["market_id"] == "ou_o15"
    assert r["pick"]["type_key"] == "Over/Under Over 1.5"


def test_build_twelve_kinds_and_none_of_the_old(P):
    """[2026-10-21] Twelve declared kinds and the verifier now models ALL twelve:
    slip 12 `XG_BACKED` is ranked here too (parity with the engine's presence
    rule), so nothing is reported as unmodelled. The synthetic fixture carries no
    xG block, so the slip is legitimately empty for it."""
    skipped: list = []
    slips, meta = slips7.build_seven([fixture("sr:1", [cand("ou_o25")])], P, skipped)
    assert list(slips) == list(meta) == P["slips"]["kinds"] and len(slips) == 12
    assert skipped == []
    assert slips["XG_BACKED"] == []  # no xG on this fixture -> no leg, never padded
    assert set(P["slips"]["kinds"][-5:]) == {"HALVES", "DEFENCE", "RESULTS", "SPECIALS", "XG_BACKED"}
    assert not set(slips) & set(OLD_KINDS)
    assert {k: m["max_legs"] for k, m in meta.items()} == P["slips"]["max_legs"]
    assert {k: m["label"] for k, m in meta.items()} == P["slips"]["labels"]


def test_elite_cap_15_and_exclusions_and_no_padding(P):
    fx = []
    for i in range(20):  # g grows with i (fair falls), p_vote fixed 0.72
        fx.append(fixture(f"sr:{i}", [cand("ou_o25", fair=0.62 - 0.002 * i)]))
    # extra fixtures with the BIGGEST edges but excluded from Elite
    fx.append(fixture("thin", [cand("ou_o25", fair=0.60)], league="Women's Super League"))
    fx.append(fixture("cup", [cand("ou_o25", fair=0.60)], league="FA Cup"))
    fx.append(fixture("flag-thin", [cand("ou_o25", fair=0.60)], thin=True))
    fx.append(fixture("flag-cup", [cand("ou_o25", fair=0.60)], cup=True))
    fx.append(fixture("down", [cand("ou_o25", fair=0.60, analyst={"action": "DOWNGRADE", "reason": "x"})]))
    fx.append(fixture("keep", [cand("ou_o25", fair=0.6055, analyst={"action": "KEEP"})]))
    slips, _ = slips7.build_seven(fx, P)
    elite = ids_of(slips, "ELITE_BANKERS")
    assert len(elite) == 15
    assert not {"thin", "cup", "flag-thin", "flag-cup", "down"} & set(elite)
    # Membership is the 15 best by the live key, and the two keys disagree here:
    # in shadow the key grows with g = p_vote - fair (so the high-i fixtures win);
    # in two_objective p_sel = fair + 0.5*(p_vote - fair) falls with i, so the low-i
    # fixtures win. The ORDER is the live key's, so assert that rather than a list.
    want = ({f"sr:{i}" for i in range(14)} if SSel.two_objective(P)
            else {f"sr:{i}" for i in range(6, 20)}) | {"keep"}
    assert set(elite) == want
    by = {r["eventId"]: r for r in fx}
    leg_keys = []
    for x in slips["ELITE_BANKERS"]:
        r = by[x["eventId"]]
        c = next(c for c in r["cands"] if c["type_key"] == x["type_key"])
        leg_keys.append(slips7.rank_key(r, c, P))
    assert leg_keys == sorted(leg_keys)                      # ranked, cut at 15, never padded
    top39 = ids_of(slips, "TOP39")
    assert len(top39) == 26 and {"thin", "cup", "down", "flag-thin", "flag-cup"} <= set(top39)  # no padding to 39


@pytest.mark.parametrize("mut,reason", [
    ({"vg": 2, "va": 3}, "ELITE_FLAGS"),
    ({"vg": 1, "va": 1}, "ELITE_FLAGS"),            # fewer than min_applicable (2) groups
    ({"vo": 1}, "ELITE_FLAGS"),
    ({"pv": 0.69, "fair": 0.62}, "ELITE_P"),
    ({"pv": 0.72, "fair": 0.69}, "ELITE_EDGE"),
])
def test_elite_gate_reasons(P, mut, reason):
    r = fixture("sr:1", [])
    assert slips7.elite_exclusion(r, cand("ou_o25"), P) is None
    assert slips7.elite_exclusion(r, cand("ou_o25", **mut), P) == reason


def test_elite_exclusion_thin_cup_downgrade_use_widened_patterns(P):
    for lg, thin in (("Frauen Bundesliga", True), ("U19 League", True), ("Primavera 1", True), ("Premier League", False)):
        assert slips7.is_thin({"league": lg, "home": "A", "away": "B"}, P) is thin, lg
    for lg, cup in (("DFB Pokal", True), ("Coppa Italia", True), ("UEFA Champions League", True),
                    ("Copa Libertadores", True), ("Premier League", False)):
        assert slips7.is_cup(lg, P) is cup, lg
    r = fixture("sr:1", [], league="Frauen Bundesliga")
    assert slips7.elite_exclusion(r, cand("ou_o25"), P) == "THIN_FIXTURE"
    r = fixture("sr:1", [], league="DFB Pokal")
    assert slips7.elite_exclusion(r, cand("ou_o25"), P) == "CUP_FIXTURE"
    r = fixture("sr:1", [])
    assert slips7.elite_exclusion(r, cand("ou_o25", analyst={"action": "DOWNGRADE"}), P) == "ANALYST_DOWNGRADE"
    assert slips7.elite_exclusion(r, cand("ou_o25", analyst={"action": "KEEP"}), P) is None
    Q = copy.deepcopy(P)
    Q["slips"]["elite"]["exclude_cup"] = False
    assert slips7.elite_exclusion(fixture("sr:1", [], league="DFB Pokal"), cand("ou_o25"), Q) is None


def test_market_sets_cup_rules_and_one_leg_per_fixture_per_slip(P):
    both = fixture("both", [cand("ou_o25", fair=0.62, pv=0.66, order=0), cand("btts_yes", fair=0.60, pv=0.66, order=1)],
                   ko="2026-10-15T09:00:00Z")
    corner = fixture("cor", [cand("cor_t_o95", order=0), cand("cor_h_o35", fair=0.58, order=1)],
                     ko="2026-10-15T09:00:00Z")
    cup = fixture("cup", [cand("ou_o25"), ], league="FA Cup", cup=True, ko="2026-10-15T09:00:00Z")
    cup_btts = fixture("cup2", [cand("btts_yes")], league="FA Cup", cup=True, ko="2026-10-15T09:00:00Z")
    slips, _ = slips7.build_seven([both, corner, cup, cup_btts], P)
    assert sorted(ids_of(slips, "BTTS_GG")) == ["both", "cup2"]           # btts_yes only; cup NOT excluded (btts_gg false)
    assert ids_of(slips, "GOALS_ONLY") == ["both"]                      # goal_ids only (no btts, no corners); cup excluded
    assert ids_of(slips, "CORNERS_OVER") == ["cor"]
    assert slips["CORNERS_OVER"][0]["market_id"] == min(
        (c for c in corner["cands"] if slips7.is_eligible(c, corner, P)
         and slips7.qualifies("CORNERS_OVER", corner, c, P)),
        key=lambda c: SSel.slip_key(P, corner, c),
    )["market_id"]   # D1: best corner by p_sel x r_m - one leg per fixture
    assert slips["TOP39"][[x["eventId"] for x in slips["TOP39"]].index("both")]["market_id"] == min(
        (c for c in both["cands"] if slips7.is_eligible(c, both, P)
         and slips7.qualifies("TOP39", both, c, P)),
        key=lambda c: (SSel.slip_key(P, both, c) if SSel.two_objective(P)
                       else slips7.rank_key(both, c, P)),
    )["market_id"]   # the live key's winner: larger g in shadow, larger p_sel in two_objective
    assert len({x["eventId"] for x in slips["TOP39"]}) == len(slips["TOP39"])
    Q = copy.deepcopy(P)
    Q["slips"]["goals"]["exclude_cup"] = False
    Q["slips"]["btts_gg"]["exclude_cup"] = True
    s2, _ = slips7.build_seven([both, corner, cup, cup_btts], Q)
    assert sorted(ids_of(s2, "GOALS_ONLY")) == ["both", "cup"] and sorted(ids_of(s2, "BTTS_GG")) == ["both"]


@pytest.mark.parametrize("ko,morning,evening", [
    ("2026-10-15T09:59:00Z", False, False),   # before 10:00: in neither time slip
    ("2026-10-15T10:00:00Z", True, False),
    ("2026-10-15T13:59:00Z", True, False),
    ("2026-10-15T13:59:59Z", True, False),
    ("2026-10-15T14:00:00Z", False, True),
    ("2026-10-15T23:30:00Z", False, True),
])
def test_kickoff_windows_utc(P, ko, morning, evening):
    slips, _ = slips7.build_seven([fixture("sr:1", [cand("ou_o25")], ko=ko)], P)
    assert ids_of(slips, "TOP39") == ["sr:1"]                          # every kickoff still reaches the other slips
    assert (ids_of(slips, "MORNING_KO") == ["sr:1"]) is morning
    assert (ids_of(slips, "EVENING_KO") == ["sr:1"]) is evening


def test_kickoff_windows_come_from_params(P):
    Q = copy.deepcopy(P)
    Q["slips"]["morning"] = {"start_utc": "09:00", "end_utc": "13:00"}
    Q["slips"]["evening"] = {"start_utc": "13:00"}
    slips, _ = slips7.build_seven([fixture("a", [cand("ou_o25")], ko="2026-10-15T09:59:00Z"),
                                   fixture("b", [cand("ou_o25")], ko="2026-10-15T13:00:00Z")], Q)
    assert ids_of(slips, "MORNING_KO") == ["a"] and ids_of(slips, "EVENING_KO") == ["b"]


def test_analyst_veto_removes_leg_and_next_candidate_takes_the_slot(P):
    vetoed = cand("ou_o25", fair=0.60, analyst={"action": "VETO", "reason": "dead rubber"}, order=0)
    next_best = cand("ou_o15", fair=0.64, order=1)
    slips, _ = slips7.build_seven([fixture("sr:1", [vetoed, next_best], ko="2026-10-15T09:00:00Z")], P)
    for kind in ("TOP39", "GOALS_ONLY", "ELITE_BANKERS"):
        assert [x["type_key"] for x in slips[kind]] == [next_best["type_key"]]
    assert all(x["type_key"] != vetoed["type_key"] for legs in slips.values() for x in legs)
    only_vetoed, _ = slips7.build_seven([fixture("sr:2", [vetoed])], P)
    assert all(legs == [] for legs in only_vetoed.values())


def test_downgrade_is_elite_exclusion_only(P):
    down = cand("ou_o25", analyst={"action": "DOWNGRADE", "reason": "x"})
    slips, _ = slips7.build_seven([fixture("sr:1", [down])], P)
    assert ids_of(slips, "ELITE_BANKERS") == []
    for kind in ("TOP39", "GOALS_ONLY", "EVENING_KO"):
        assert ids_of(slips, kind) == ["sr:1"]
    assert slips["TOP39"][0]["analyst"]["action"] == "DOWNGRADE"


def test_slip_meta_arithmetic_and_empty_slip(P):
    fx = [fixture("a", [cand("ou_o25", odds=1.8, fair=0.6, pv=0.7)]), fixture("b", [cand("ou_o25", odds=2.0, fair=0.5, pv=0.6)])]
    slips, meta = slips7.build_seven(fx, P)
    m = meta["TOP39"]
    assert m["legs"] == 2 and m["total_odds"] == pytest.approx(3.6)
    # §23.14 WS10: p_joint is Π p_sel in two_objective mode, Π p otherwise
    want_p = (math.prod(x["p_sel"] for x in slips["TOP39"]) if SSel.two_objective(P)
              else 0.7 * 0.6)
    assert m["fair_joint"] == pytest.approx(0.30) and m["p_joint"] == pytest.approx(want_p)
    assert meta["CORNERS_OVER"]["legs"] == 0 and meta["CORNERS_OVER"]["total_odds"] is None


# --- structural checks (checks7) -----------------------------------------------------------------------

EV_STRUCT = mk_ev(FIVE_PASS, FIVE_AWAY, markets=[
    mkt("Over/Under", "total=2.5", [("Over 2.5", "1.35"), ("Under 2.5", "3.20")]),
    mkt("Over/Under", "total=1.5", [("Over 1.5", "1.25"), ("Under 1.5", "3.80")]),
    mkt("Over/Under", "total=3.5", [("Over 3.5", "2.60"), ("Under 3.5", "1.45")]),
], eid="sr:9")


def _struct_leg(P, ev, mid, odds_override=None, **kw):
    row = next(r for r in mt.seven_goal_rows(P) if r["id"] == mid)
    o, fair, _, book, _ = mt.price_row(row, market_index(ev), {}, "shin", P)
    if odds_override is not None:
        o = odds_override
        book = dict(book, odds=o)
    pv = fair + 0.08
    leg = {"eventId": ev["eventId"], "type_key": f"{row['cat']} {row['side']}", "market_id": mid, "cat": row["cat"],
           "side": row["side"], "odds": o, "fair": fair, "p": pv, "p_vote": pv, "g": pv - fair, "tier": "STRONG",
           "green_groups": ["a", "b", "c"], "applicable_groups": ["a", "b", "c"], "opposing_groups": [],
           "kickoff_utc": ev["kickoff_utc"], "book_as": book}
    leg.update(kw)
    return leg


def _slate(kind, legs):
    slips = {k: [] for k in slips7.ORDER}
    slips[kind] = legs
    return {"slips": slips, "slips_meta": {}}


def _struct(P, kind, legs, ev=EV_STRUCT):
    prof = resolve_profile(P, "normative")
    rows_, fails = checks7.structural(_slate(kind, legs), {ev["eventId"]: ev}, P, prof, parse_iso(NOW_ISO))
    return rows_, fails


def test_structural_clean_leg_passes_and_unexpected_kinds_fail(P):
    leg = _struct_leg(P, EV_STRUCT, "ou_o25")
    assert leg["p_vote"] >= 0.70
    rows_, fails = _struct(P, "TOP39", [leg])
    assert rows_[0]["reasons"] == [], rows_
    slate = _slate("TOP39", [leg])
    slate["slips"]["ELITE"] = []            # an old key
    del slate["slips"]["EVENING_KO"]
    _, fails = checks7.structural(slate, {"sr:9": EV_STRUCT}, P, resolve_profile(P, "normative"), parse_iso(NOW_ISO))
    assert "SLIP_KIND_UNEXPECTED(ELITE)" in fails and "SLIP_KIND_MISSING(EVENING_KO)" in fails


def test_structural_duplicate_and_over_limit(P):
    leg = _struct_leg(P, EV_STRUCT, "ou_o25")
    rows_, _ = _struct(P, "ELITE_BANKERS", [dict(leg) for _ in range(16)])
    assert any(r.startswith("SLIP_DUPLICATE_FIXTURE") for r in rows_[1]["reasons"])
    assert any(r.startswith("SLIP_OVER_LIMIT(ELITE_BANKERS > 15)") for r in rows_[15]["reasons"])
    assert not any(r.startswith("SLIP_OVER_LIMIT") for r in rows_[14]["reasons"])


def test_structural_pick_floor_only_for_named_ids_and_strict(P):
    at_floor = _struct_leg(P, EV_STRUCT, "ou_o15")                   # priced 1.25
    assert at_floor["odds"] == 1.25
    reasons = _struct(P, "TOP39", [at_floor])[0][0]["reasons"]
    assert any(r.startswith("PICK_FLOOR(ou_o15") for r in reasons)
    above = _struct_leg(P, dict(EV_STRUCT, odds={"allMarkets": [mkt("Over/Under", "total=1.5",
                                                                    [("Over 1.5", "1.26"), ("Under 1.5", "3.80")])]}),
                        "ou_o15")
    ev2 = dict(EV_STRUCT, odds={"allMarkets": [mkt("Over/Under", "total=1.5", [("Over 1.5", "1.26"), ("Under 1.5", "3.80")])]})
    assert not any(r.startswith("PICK_FLOOR") for r in _struct(P, "TOP39", [above], ev2)[0][0]["reasons"])
    # a low-priced Over 2.5 (no floor id) is NOT floored and has no odds window either
    cheap = dict(EV_STRUCT, odds={"allMarkets": [mkt("Over/Under", "total=2.5", [("Over 2.5", "1.04"), ("Under 2.5", "11.0")])]})
    leg = _struct_leg(P, cheap, "ou_o25")
    assert not any(r.startswith(("PICK_FLOOR", "ODDS_FLOOR", "ODDS_WINDOW")) for r in _struct(P, "TOP39", [leg], cheap)[0][0]["reasons"])
    rich = dict(EV_STRUCT, odds={"allMarkets": [mkt("Over/Under", "total=2.5", [("Over 2.5", "6.50"), ("Under 2.5", "1.12")])]})
    leg = _struct_leg(P, rich, "ou_o25")
    assert not any(r.startswith(("PICK_FLOOR", "ODDS_FLOOR", "ODDS_WINDOW")) for r in _struct(P, "TOP39", [leg], rich)[0][0]["reasons"])


def test_structural_slip_specific_rules(P):
    leg = _struct_leg(P, EV_STRUCT, "ou_o25")
    assert any(r.startswith("WRONG_MARKET_FOR_SLIP(BTTS_GG") for r in _struct(P, "BTTS_GG", [leg])[0][0]["reasons"])
    assert any(r.startswith("WRONG_MARKET_FOR_SLIP(CORNERS_OVER") for r in _struct(P, "CORNERS_OVER", [leg])[0][0]["reasons"])
    assert _struct(P, "GOALS_ONLY", [leg])[0][0]["reasons"] == []
    # kickoff windows: EV kickoff is 15:00 -> evening yes, morning no
    assert _struct(P, "EVENING_KO", [leg])[0][0]["reasons"] == []
    assert any(r.startswith("WRONG_KICKOFF_WINDOW(MORNING_KO") for r in _struct(P, "MORNING_KO", [leg])[0][0]["reasons"])
    cup = dict(EV_STRUCT, league="FA Cup")
    assert any(r.startswith("CUP_FIXTURE(GOALS_ONLY") for r in _struct(P, "GOALS_ONLY", [leg], cup)[0][0]["reasons"])
    assert not any(r.startswith("CUP_FIXTURE") for r in _struct(P, "TOP39", [leg], cup)[0][0]["reasons"])


def test_structural_elite_gates(P):
    leg = _struct_leg(P, EV_STRUCT, "ou_o25")
    assert _struct(P, "ELITE_BANKERS", [leg])[0][0]["reasons"] == []
    thin = dict(EV_STRUCT, league="Frauen Bundesliga")
    assert any(r.startswith("THIN_FIXTURE") for r in _struct(P, "ELITE_BANKERS", [leg], thin)[0][0]["reasons"])
    cup = dict(EV_STRUCT, league="DFB Pokal")
    assert any(r.startswith("CUP_FIXTURE") for r in _struct(P, "ELITE_BANKERS", [leg], cup)[0][0]["reasons"])
    down = dict(leg, analyst={"action": "DOWNGRADE", "reason": "x"})
    assert any(r.startswith("ANALYST_DOWNGRADE") for r in _struct(P, "ELITE_BANKERS", [down])[0][0]["reasons"])
    assert not any(r.startswith("ANALYST_DOWNGRADE") for r in _struct(P, "TOP39", [down])[0][0]["reasons"])
    partial = dict(leg, green_groups=["a", "b"])
    assert any(r.startswith("ELITE_FLAGS") for r in _struct(P, "ELITE_BANKERS", [partial])[0][0]["reasons"])


def test_structural_drops_vetoed_leg_even_in_safety_only_mode(P):
    """V6: a leg carrying an analyst VETO is dropped; structural runs in SAFETY_ONLY too."""
    leg = _struct_leg(P, EV_STRUCT, "ou_o25")
    veto = dict(leg, analyst={"action": "VETO", "reason": "dead rubber"})
    assert _struct(P, "TOP39", [leg])[0][0]["reasons"] == []
    assert any("VETO" in r for r in _struct(P, "TOP39", [veto])[0][0]["reasons"])
    # through verify() with a version mismatch (SAFETY_ONLY): the vetoed leg is a DROP, the clean one is not
    sidecar = {"events": [EV_STRUCT]}
    for l_, expect in ((leg, "SAFETY_ONLY"), (veto, "DROP")):
        slate = {"METHOD_VERSION": "2026-10-14.2", "picks": [], "slips": _slate("TOP39", [l_])["slips"], "slips_meta": {}}
        v = checks.verify(slate, sidecar, P, NOW_ISO, "normative")
        assert v["mode"] == "SAFETY_ONLY"
        top = [x for x in v["slip_legs"] if x["slip"] == "TOP39"]
        assert top and top[0]["verdict"] == expect, top


# --- NOT_ALLOWED_MARKET / PICK_FLOOR in safety_checks: live only; reference window from reference_profile -----

EV_PICKS = mk_ev(FIVE_PASS, FIVE_AWAY, markets=[
    mkt("1X2", "", [("Home", "2.10"), ("Draw", "3.40"), ("Away", "3.60")]),
    mkt("Double Chance", "", [("Home or Draw", "1.30"), ("Home or Away", "1.35"), ("Draw or Away", "1.80")]),
    mkt("Over/Under", "total=1.5", [("Over 1.5", "1.25"), ("Under 1.5", "3.80")]),
    mkt("Over/Under", "total=2.5", [("Over 2.5", "1.90"), ("Under 2.5", "1.90")]),
    mkt("Home O/U", "total=0.5", [("Over 0.5", "1.25"), ("Under 0.5", "3.90")]),
    mkt("Away O/U", "total=0.5", [("Over 0.5", "1.40"), ("Under 0.5", "2.90")]),
    mkt("Corners - Over/Under", "total=9.5", [("Over 9.5", "1.90"), ("Under 9.5", "1.90")]),
], eid="sr:7")


def _pick(P, prof, cat, side, mname, spec, sel, odds):
    return {"eventId": "sr:7", "cat": cat, "side": side, "odds": odds, "kickoff_utc": EV_PICKS["kickoff_utc"],
            "book_as": {"market_name": mname, "specifier": spec, "selection_desc": sel, "odds": odds}}


def _safety(P, profile, pick):
    prof = resolve_profile(P, profile)
    return checks.safety_checks(pick, EV_PICKS, P, parse_iso(NOW_ISO), prof)


def test_not_allowed_market_drops_live_only(P):
    draw = _pick(P, None, "1X2", "Draw", "1X2", "", "Draw", 3.20)
    assert any(r.startswith("NOT_ALLOWED_MARKET") for r in _safety(P, "normative", draw))
    assert not any(r.startswith("NOT_ALLOWED_MARKET") for r in _safety(P, "reference", draw))
    sh_draw = _pick(P, None, "2nd Half - 1X2", "Draw", "2nd Half - 1X2", "", "Draw", 3.50)
    assert any(r.startswith("NOT_ALLOWED_MARKET") for r in _safety(P, "normative", sh_draw))
    assert not any(r.startswith("NOT_ALLOWED_MARKET") for r in _safety(P, "reference", sh_draw))
    allowed = _pick(P, None, "Over/Under", "Over 2.5", "Over/Under", "total=2.5", "Over 2.5", 1.90)
    assert not any(r.startswith(("NOT_ALLOWED_MARKET", "PICK_FLOOR")) for r in _safety(P, "normative", allowed))
    corner = _pick(P, None, "Corners - Over/Under", "Over 9.5", "Corners - Over/Under", "total=9.5", "Over 9.5", 1.90)
    assert not any(r.startswith("NOT_ALLOWED_MARKET") for r in _safety(P, "normative", corner))


@pytest.mark.parametrize("cat,side,mname,spec,odds_at_floor", [
    ("Over/Under", "Over 1.5", "Over/Under", "total=1.5", 1.25),
    ("Home O/U", "Over 0.5", "Home O/U", "total=0.5", 1.25),
])
def test_pick_floor_live_only_and_strict(P, cat, side, mname, spec, odds_at_floor):
    at = _pick(P, None, cat, side, mname, spec, side, odds_at_floor)
    assert any(r.startswith("PICK_FLOOR") for r in _safety(P, "normative", at))
    assert not any(r.startswith("PICK_FLOOR") for r in _safety(P, "reference", at))   # reference never emits it
    above_ev = dict(EV_PICKS, odds={"allMarkets": [
        mkt(mname, spec, [(side, "1.26"), ("Under " + side[5:], "3.80")])]})
    above = _pick(P, None, cat, side, mname, spec, side, 1.26)
    prof = resolve_profile(P, "normative")
    rs = checks.safety_checks(above, above_ev, P, parse_iso(NOW_ISO), prof)
    assert not any(r.startswith("PICK_FLOOR") for r in rs)


def test_pick_floor_does_not_touch_other_ids_and_live_has_no_odds_window(P):
    cheap_ev = dict(EV_PICKS, odds={"allMarkets": [mkt("Over/Under", "total=2.5", [("Over 2.5", "1.04"), ("Under 2.5", "11.0")])]})
    high_ev = dict(EV_PICKS, odds={"allMarkets": [mkt("Over/Under", "total=2.5", [("Over 2.5", "6.0"), ("Under 2.5", "1.14")])]})
    prof = resolve_profile(P, "normative")
    for ev, o in ((cheap_ev, 1.04), (high_ev, 6.0)):
        p = _pick(P, None, "Over/Under", "Over 2.5", "Over/Under", "total=2.5", "Over 2.5", o)
        rs = checks.safety_checks(p, ev, P, parse_iso(NOW_ISO), prof)
        assert not any(r.startswith(("PICK_FLOOR", "ODDS_FLOOR_MISUSE", "ODDS_WINDOW")) for r in rs), rs


def test_reference_window_comes_from_reference_profile(P):
    Q = copy.deepcopy(P)
    Q["reference_profile"]["odds_min"] = 1.50
    Q["reference_profile"]["odds_max"] = 2.00
    prof = resolve_profile(Q, "reference")
    for o, lo_fail, hi_fail in ((1.40, True, False), (1.60, False, False), (2.10, False, True)):
        ev = dict(EV_PICKS, odds={"allMarkets": [mkt("Over/Under", "total=2.5", [("Over 2.5", str(o)), ("Under 2.5", "2.0")])]})
        p = _pick(Q, None, "Over/Under", "Over 2.5", "Over/Under", "total=2.5", "Over 2.5", o)
        rs = checks.safety_checks(p, ev, Q, parse_iso(NOW_ISO), prof)
        assert any(r.startswith("ODDS_FLOOR_MISUSE") for r in rs) is lo_fail, (o, rs)
        assert any(r.startswith("ODDS_WINDOW") for r in rs) is hi_fail, (o, rs)
        assert not any(r.startswith(("NOT_ALLOWED_MARKET", "PICK_FLOOR")) for r in rs)


# --- corners: negative binomial, phi, game-state flag, no odds floor -------------------------------------

def test_nb_corners_hand_calculation_geometric_cases():
    # phi = lam + 1 -> r = lam/(phi-1) = 1 (geometric): P(X=c) = q (1-q)^c with q = 1/phi
    assert gr.nb_corners_over(1.0, 0.5, 2.0) == pytest.approx(0.5, abs=1e-12)          # 1 - P(0)
    assert gr.nb_corners_over(1.0, 2.5, 2.0) == pytest.approx(0.125, abs=1e-12)        # 1 - (.5+.25+.125)
    assert gr.nb_corners_over(3.0, 4.5, 4.0) == pytest.approx(0.75 ** 5, abs=1e-12)     # 0.2373046875
    # a non-integer r through the plan's gamma formula, evaluated independently of the library
    lam, phi, line = 9.0, 1.2, 8.5
    r, q = lam / (phi - 1), 1 / phi
    cdf = sum(math.exp(math.lgamma(c + r) - math.lgamma(r) - math.lgamma(c + 1) + r * math.log(q) + c * math.log(1 - q))
              for c in range(9))
    assert gr.nb_corners_over(lam, line, phi) == pytest.approx(1 - cdf, abs=1e-13)
    # the mean really is lam: sum c * pmf over a long support
    mean = sum(c * math.exp(math.lgamma(c + r) - math.lgamma(r) - math.lgamma(c + 1) + r * math.log(q) + c * math.log(1 - q))
               for c in range(400))
    assert mean == pytest.approx(lam, abs=1e-9)


@pytest.mark.parametrize("lam,line", [(9.0, 8.5), (3.2, 2.5), (11.0, 10.5), (1.5, 0.5), (6.0, 12.5)])
def test_nb_with_phi_one_equals_poisson(lam, line):
    assert gr.nb_corners_over(lam, line, 1.0) == gr.corners_over(lam, line)
    assert gr.nb_corners_over(lam, line, 1.0 + 1e-10) == gr.corners_over(lam, line)
    assert gr.nb_corners_over(lam, line, 0.8) == gr.corners_over(lam, line)           # phi <= 1 is Poisson
    assert gr.nb_corners_over(lam, line, 1.0001) == pytest.approx(gr.corners_over(lam, line), abs=1e-3)


def test_nb_is_overdispersed_relative_to_poisson():
    # same mean: heavier tails -> lower Over for a line below the mean, higher far above it
    assert gr.nb_corners_over(9.0, 5.5, 1.5) < gr.corners_over(9.0, 5.5)
    assert gr.nb_corners_over(9.0, 15.5, 1.5) > gr.corners_over(9.0, 15.5)


def test_corner_phi_and_default(P):
    assert s20.default_phi(P) == 1.2
    Q = copy.deepcopy(P)
    Q["corners"]["slip"]["var_ratio"] = 5.0
    assert s20.default_phi(Q) == 2.0                                                 # clamped to [1, 2]
    assert s20.corner_phi(P, {"corners_var_ratio": {"phi": 1.45, "n": 200}}) == 1.45  # fit used at n >= 200
    assert s20.corner_phi(P, {"corners_var_ratio": {"phi": 1.45, "n": 199}}) == 1.2   # too few settled legs
    assert s20.corner_phi(P, {"corners_var_ratio": {"phi": 9.0, "n": 500}}) == 2.0
    assert s20.corner_phi(P, {"corners_var_ratio": {"phi": 0.4, "n": 500}}) == 1.0
    assert s20.corner_phi(P, {}) == 1.2 and s20.corner_phi(P, None) == 1.2


def _corner_ev(x12=None, odds_total="1.10"):
    st = {"recentCorners": {"home": 6.0, "away": 5.0}, "recentCornersAgainst": {"home": 5.0, "away": 6.0},
          "recentGoals": {"home": {"n": 5}, "away": {"n": 5}},
          "possessionValue": {"home": {"corners_avg": 6.0}, "away": {"corners_avg": 5.5}},
          "standings": {"home": {"played": 10}, "away": {"played": 10}}}
    ms = [mkt("Corners - Over/Under", "total=6.5", [("Over 6.5", odds_total), ("Under 6.5", "6.50")]),
          mkt("Corners - Over/Under", "total=9.5", [("Over 9.5", "1.50"), ("Under 9.5", "2.50")]),
          mkt("Home Team Total Corners", "total=4.5", [("Over 4.5", "1.40"), ("Under 4.5", "2.80")]),
          mkt("Away Team Total Corners", "total=4.5", [("Over 4.5", "1.55"), ("Under 4.5", "2.35")])]
    if x12:
        ms.append(mkt("1X2", "", [("Home", x12[0]), ("Draw", x12[1]), ("Away", x12[2])]))
    return {"eventId": "sr:1", "kickoff_utc": "2026-10-15T18:00:00Z", "stats": st, "odds": {"allMarkets": ms}}


def _corners(P, ev, phi=None):
    return s20.score_fixture({"eventId": ev["eventId"], "ev": ev, "mk": market_index(ev)}, P, "shin",
                             lambda x: x, 0.15, phi=phi, seven=True)


def test_corner_candidates_use_negbin_and_no_odds_floor(P):
    ev = _corner_ev()
    cr = _corners(P, ev)
    by = {c["market_id"]: c for c in cr["candidates"]}
    grp = s20.corner_groups(ev, P)
    lt = grp["Recent5"]["lt"]
    assert by["cor_t_o95"]["per_group"]["Recent5"]["p_raw"] == pytest.approx(gr.nb_corners_over(lt, 9.5, 1.2), abs=1e-15)
    assert by["cor_t_o95"]["per_group"]["Recent5"]["p_raw"] != pytest.approx(gr.corners_over(lt, 9.5), abs=1e-6)
    phi1 = {c["market_id"]: c for c in _corners(P, ev, phi=1.0)["candidates"]}
    assert phi1["cor_t_o95"]["per_group"]["Recent5"]["p_raw"] == pytest.approx(gr.corners_over(lt, 9.5), abs=1e-15)
    # a 1.10 price is no longer excluded by an odds clause ((b) is gone live)
    assert by["cor_t_o65"]["odds"] == 1.10 and by["cor_t_o65"]["why_not"] != "b"
    assert all(c["why_not"] != "b" for c in cr["candidates"])


def test_corner_game_state_flag(P):
    # home heavy favourite (fair >= 0.60): the HOME team-corner line is flagged; total and away lines are not
    fav = _corners(P, _corner_ev(x12=("1.20", "6.50", "12.0")))
    flags = {c["market_id"]: c["game_state_ok"] for c in fav["candidates"]}
    assert fav["fav_fair_home"] >= 0.60
    assert flags["cor_h_o45"] is False and flags["cor_a_o45"] is True
    assert flags["cor_t_o65"] is True and flags["cor_t_o95"] is True
    assert next(c for c in fav["candidates"] if c["market_id"] == "cor_h_o45")["game_state_reason"] == "GAME_STATE"
    # away heavy favourite flags the away line
    aw = {c["market_id"]: c["game_state_ok"] for c in _corners(P, _corner_ev(x12=("12.0", "6.50", "1.20")))["candidates"]}
    assert aw["cor_a_o45"] is False and aw["cor_h_o45"] is True
    # balanced game -> all ok; no 1X2 book -> na (ok)
    assert all(c["game_state_ok"] for c in _corners(P, _corner_ev(x12=("2.40", "3.30", "2.90")))["candidates"])
    assert all(c["game_state_ok"] for c in _corners(P, _corner_ev())["candidates"])
    # boundary comes from corners.fav_fair_max
    Q = copy.deepcopy(P)
    Q["corners"]["fav_fair_max"] = 0.99
    assert all(c["game_state_ok"] for c in _corners(Q, _corner_ev(x12=("1.20", "6.50", "12.0")))["candidates"])


def test_corner_choice_key_has_no_odds(P):
    a = {"green_groups": ["R", "S"], "group_share": 1.0, "g": 0.06, "p_vote": 0.6, "odds": 1.30, "qualifies": True}
    b = {"green_groups": ["R", "S"], "group_share": 1.0, "g": 0.09, "p_vote": 0.6, "odds": 2.40, "qualifies": True}
    assert s20.k_c(b, True) > s20.k_c(a, True)                 # bigger edge beats lower odds
    assert s20.choose([dict(a, order=0), dict(b, order=1)], True)["g"] == 0.09


# --- the eleven slips re-derived on the frozen sidecar ----------------------------------------------------

def test_derive_twelve_slips_shape(norm_derived, P):
    d = norm_derived
    # [2026-10-21] Twelve declared kinds, twelve ranked: `XG_BACKED` is modelled
    # by the verifier now (presence rule, parity with the engine), so nothing is
    # unmodelled. Its legs follow the same one-per-fixture/39 ceiling as the rest.
    assert list(d["slips"]) == list(P["slips"]["kinds"]) and len(d["slips"]) == 12
    assert d["unmodelled_slips"] == []
    assert set(d["slips"]) >= {"HALVES", "DEFENCE", "RESULTS", "SPECIALS", "XG_BACKED"}
    assert not set(d["slips"]) & set(OLD_KINDS)
    fx = {r["eventId"]: r for r in d["fixtures"]}
    elite = d["slips"]["ELITE_BANKERS"]
    assert len(elite) <= 15
    for leg in elite:
        r = fx[leg["eventId"]]
        assert not r["thin"] and not slips7.is_cup(r["ev"].get("league"), P) and not slips7.is_thin(r["ev"], P)
        assert leg["p_vote"] >= 0.70 and leg["g"] >= 0.05 and len(leg["green_groups"]) == len(leg["applicable_groups"]) >= 2
    for kind, legs in d["slips"].items():
        assert len(legs) <= P["slips"]["max_legs"][kind]
        assert len({x["eventId"] for x in legs}) == len(legs)
        assert d["slips_meta"][kind]["legs"] == len(legs)
    for leg in d["slips"]["MORNING_KO"]:
        assert 10 * 60 <= slips7.kickoff_hm({"kickoff_utc": leg["kickoff_utc"]}) < 14 * 60
    for leg in d["slips"]["EVENING_KO"]:
        assert slips7.kickoff_hm({"kickoff_utc": leg["kickoff_utc"]}) >= 14 * 60
    assert all(x["market_id"] == "btts_yes" for x in d["slips"]["BTTS_GG"])
    assert all(x["market_id"] in P["allowed_markets"]["goal_ids"] for x in d["slips"]["GOALS_ONLY"])
    assert all(mt.is_allowed_id(x["market_id"], P) for legs in d["slips"].values() for x in legs)
    assert all(not slips7.is_cup(fx[x["eventId"]]["ev"].get("league"), P) for x in d["slips"]["GOALS_ONLY"])


def test_derive_top39_is_the_board(norm_w1_derived, P_w1):
    d = norm_w1_derived
    top39 = d["slips"]["TOP39"]
    picks = [r for r in d["fixtures"] if r.get("pick")]
    assert len(top39) == min(len(picks), P_w1["slips"]["max_legs"]["TOP39"])
    if not SSel.two_objective(P_w1):
        # shadow / rank_R: the per-fixture pick and the TOP39 leg are the same
        # candidate chosen on the same key, so the board IS the top-N picks.
        ranked = sorted(picks, key=lambda r: slips7.rank_key(r, r["pick"]))
        assert [(r["eventId"], r["pick"]["type_key"]) for r in ranked[: len(top39)]] == \
            [(x["eventId"], x["type_key"]) for x in top39]
        return
    # §23.14 two_objective: the single pick maximises growth (G x r_m) while an
    # ACCUMULATOR leg maximises p_sel (selection_score.slip_key), so board == picks
    # is a shadow-mode property, not a law. What must still hold is that every
    # board leg is its fixture's best p_sel leg and the board is in key order.
    by = {r["eventId"]: r for r in d["fixtures"]}
    keys = []
    for x in top39:
        r = by[x["eventId"]]
        c = next(c for c in r["cands"] if c["type_key"] == x["type_key"])
        keys.append(slips7.rank_key(r, c, P_w1))       # the board is ordered by rank_R
        want = min((a for a in r["cands"] if slips7.is_eligible(a, r, P_w1)
                    and slips7.qualifies("TOP39", r, a, P_w1)
                    and SSel.support_ok(P_w1, a)
                    and SSel.ev(SSel.p_sel(P_w1, a), max(0.0, float(a.get("push") or 0)),
                                a.get("odds")) >= 0),
                   key=lambda a: SSel.slip_key(P_w1, r, a))
        assert want["type_key"] == x["type_key"]
    assert keys == sorted(keys)


def test_derive_applies_analyst_veto_and_downgrade(norm_w1_derived, sidecar, P_w1):
    base = norm_w1_derived
    top39 = base["slips"]["TOP39"]
    assert top39, "needs at least one TOP39 leg on the frozen sidecar"
    victim = top39[0]
    key = f"{victim['eventId']}|{victim['type_key']}"
    d = mt.derive(sidecar, P_w1, "normative", NOW, analyst_verdicts={key: {"action": "VETO", "reason": "test"}})
    for kind, legs in d["slips"].items():
        assert key not in {f"{x['eventId']}|{x['type_key']}" for x in legs}, kind
    # a verdict for a leg that is not on the provisional shortlist is ignored
    ghost = {f"{victim['eventId']}|No Such Market": {"action": "VETO"}}
    d2 = mt.derive(sidecar, P_w1, "normative", NOW, analyst_verdicts=ghost)
    assert [(x["eventId"], x["type_key"]) for x in d2["slips"]["TOP39"]] == [(x["eventId"], x["type_key"]) for x in top39]
    elite = base["slips"]["ELITE_BANKERS"]
    if elite:
        e = elite[0]
        k2 = f"{e['eventId']}|{e['type_key']}"
        d3 = mt.derive(sidecar, P_w1, "normative", NOW, analyst_verdicts={k2: {"action": "DOWNGRADE", "reason": "t"}})
        assert k2 not in {f"{x['eventId']}|{x['type_key']}" for x in d3["slips"]["ELITE_BANKERS"]}
        # DOWNGRADE demotes, never removes: the leg stays in the candidate pool
        # even when the ranking change pushes it outside the 39-leg cap.
        candidate_keys = {f"{r['eventId']}|{c['type_key']}"
                          for r in d3["fixtures"] for c in r.get("cands") or []}
        assert k2 in candidate_keys


def test_slip_leg_numbers_are_compared_when_legs_match(P):
    """Â§23.7: same legs, but a self-consistent p_vote/g edit on one leg is still caught."""
    leg = {"eventId": "e1", "type_key": "ou_o25", "odds": 1.8, "fair": 0.52, "p": 0.6,
           "p_vote": 0.6, "g": 0.08, "tier": "STRONG", "green_groups": ["Recent5", "SeasonTable"]}
    d = {"slips": {k: [] for k in slips7.kinds(P)}, "slips_meta": {}}
    d["slips"]["TOP39"] = [dict(leg)]
    clean = {"slips": {k: [] for k in slips7.kinds(P)}}
    clean["slips"]["TOP39"] = [dict(leg)]
    fails, notes, per = checks7.method(clean, d, P)
    assert not fails and not per
    bad = copy.deepcopy(clean)
    bad["slips"]["TOP39"][0].update(p_vote=0.62, g=0.10)
    _, _, per = checks7.method(bad, d, P)
    reasons = per[("TOP39", 0)]
    assert any("TOP39.p_vote" in r for r in reasons) and any("TOP39.g" in r for r in reasons)

# --- [2026-10-21] a contract slip this verifier has no rule for ------------------------------

def test_slip_leg_choice_is_a_labelled_note_not_a_missing_leg(P_w1):
    """[2026-10-22 owner audit] One fixture, two eligible markets, two engines.

    The 2026-10-22 card printed "SLIPS_MISMATCH(... N verifier leg(s) missing
    from the engine slip ...)" while listing legs the ENGINE had, on the normal
    consequence of one-leg-per-fixture: two engines rank different eligible legs
    of the same match. That is a labelled choice, not a missing leg.
    """
    kinds = P_w1["slips"]["kinds"]
    slate = {"slips": {k: [] for k in kinds}}
    slate["slips"]["TOP39"] = [{"eventId": "e1", "type_key": "Over/Under Over 2.5"}]
    d = {"slips": {k: [] for k in kinds}, "slips_meta": {}}
    d["slips"]["TOP39"] = [{"eventId": "e1", "type_key": "Over/Under Over 1.5"}]
    fails, notes, per = checks7.method(slate, d, P_w1)
    assert fails == []
    assert per[("TOP39", 0)] == [
        "SLIP_LEG_CHOICE(TOP39: engine Over/Under Over 2.5, verifier Over/Under Over 1.5 "
        "— same match, different market)"]
    assert not any("missing" in n for n in notes)


def test_slip_order_is_not_a_failure(P_w1):
    """A slip is a set of legs: the same legs in another order are not a defect."""
    kinds = P_w1["slips"]["kinds"]
    legs = [{"eventId": "e1", "type_key": "Over/Under Over 2.5"},
            {"eventId": "e2", "type_key": "GG/NG Yes"}]
    slate = {"slips": {k: [] for k in kinds}}
    slate["slips"]["TOP39"] = list(legs)
    d = {"slips": {k: [] for k in kinds}, "slips_meta": {}}
    d["slips"]["TOP39"] = list(reversed(legs))
    fails, notes, per = checks7.method(slate, d, P_w1)
    assert fails == [] and per == {}
    assert any(n.startswith("SLIP_ORDER_INFO(TOP39") for n in notes)


def test_slip_fixture_difference_is_a_note_not_a_failure(P_w1):
    """Different fixtures is the same fact as METHOD_DISAGREEMENT, already labelled."""
    kinds = P_w1["slips"]["kinds"]
    slate = {"slips": {k: [] for k in kinds}}
    slate["slips"]["TOP39"] = [{"eventId": "e1", "type_key": "Over/Under Over 2.5"}]
    d = {"slips": {k: [] for k in kinds}, "slips_meta": {}}
    d["slips"]["TOP39"] = [{"eventId": "e2", "type_key": "Over/Under Over 2.5"}]
    fails, notes, per = checks7.method(slate, d, P_w1)
    assert fails == []
    assert any(n.startswith("SLIPS_FIXTURES_DIFFER(TOP39") for n in notes)


def test_a_slip_above_its_own_maximum_is_still_a_failure(P_w1):
    """The one structural rule kept hard: never more legs than the slip allows."""
    kinds = P_w1["slips"]["kinds"]
    cap = P_w1["slips"]["max_legs"]["RESULTS"]
    legs = [{"eventId": f"e{i}", "type_key": "1X2 Home"} for i in range(cap + 1)]
    slate = {"slips": {k: [] for k in kinds}}
    slate["slips"]["RESULTS"] = legs
    d = {"slips": {k: [] for k in kinds}, "slips_meta": {}}
    d["slips"]["RESULTS"] = legs
    fails, notes, per = checks7.method(slate, d, P_w1)
    assert any(f.startswith("SLIP_OVER_CAP(RESULTS") for f in fails)


def test_an_asian_handicap_rung_is_checked_through_its_money_line():
    """[2026-10-22 R3 close-out] AH 0 / +-0.5 are money lines under another name."""
    assert checks.ah_equivalent_type({"type_key": "Asian Handicap Home (+0.5)"}) == "Double Chance Home or Draw"
    assert checks.ah_equivalent_type({"type_key": "Asian Handicap Away (+0.5)"}) == "Double Chance Draw or Away"
    assert checks.ah_equivalent_type({"type_key": "Asian Handicap Home (0)"}) == "Draw No Bet Home"
    assert checks.ah_equivalent_type({"type_key": "Asian Handicap Away (0)"}) == "Draw No Bet Away"
    assert checks.ah_equivalent_type({"type_key": "Asian Handicap Home (-0.5)"}) == "1X2 Home"
    assert checks.ah_equivalent_type({"type_key": "Asian Handicap Away (-0.5)"}) == "1X2 Away"
    # no single money line equals +1.5: it stays honestly unmodelled
    assert checks.ah_equivalent_type({"type_key": "Asian Handicap Home (+1.5)"}) is None
    assert checks.ah_equivalent_type({"type_key": "Over/Under Over 2.5"}) is None


def test_unmodelled_slip_kind_is_reported_not_raised(P_w1):
    """A contract slip this verifier has no rule for must be skipped, never raise.

    [2026-10-21] `XG_BACKED` used to be the example; it is MODELLED now, so this
    case injects a synthetic future kind (`FUTURE_SLIP`) to keep the guard's
    contract pinned: a new slip in the contract can never crash `derive()` again.
    """
    P = copy.deepcopy(P_w1)
    P["slips"]["kinds"] = ["ELITE_BANKERS", "TOP39", "FUTURE_SLIP"]
    skipped: list = []
    slips, _ = slips7.build_seven([], P, skipped)
    assert skipped == ["FUTURE_SLIP"]
    assert slips["FUTURE_SLIP"] == []  # never given a leg by the verifier


def test_unmodelled_slip_legs_are_labelled_not_dropped(P_w1):
    """Unmodelled is a knowledge gap: the engine legs are labelled, never called a mismatch
    (an empty `ours` used to report every leg as SLIPS_MISMATCH). Uses a synthetic
    future kind — `XG_BACKED` is modelled now."""
    P = copy.deepcopy(P_w1)
    P["slips"]["kinds"] = ["ELITE_BANKERS", "TOP39", "FUTURE_SLIP"]
    slate = {"slips": {"FUTURE_SLIP": [{"eventId": "e1", "type_key": "Over/Under Over 2.5"}]}}
    d = {"slips": {}, "unmodelled_slips": ["FUTURE_SLIP"]}
    fails, notes, per = checks7.method(slate, d, P)
    assert not fails
    assert per[("FUTURE_SLIP", 0)] == ["SLIP_UNMODELLED(FUTURE_SLIP: verifier has no rule for this slip kind)"]