"""§23.10 (METHOD_VERSION 2026-10-15.2) in the independent verifier: owner decisions D1-D4.

Hand-built inputs only (no engine imports, rule D20). D1 season table needs 5 games and is
optional live; D2 SUPPORTED = >= 2 green groups, 0 opposing, neutral allowed; D3 EV on the
Benter gate probability c is a pick gate (code `EV`); D4 stale recent rows (> 120 calendar
days before NOW) are dropped before the last-5 cut and `entityMismatch` fixtures are NO BET
`DATA_ENTITY_MISMATCH`. The reference profile is untouched by all four.
"""

from __future__ import annotations

import copy
from datetime import date, timedelta

import pytest

from tools.oracle_verify import VERIFIER_METHOD_VERSION, checks
from tools.oracle_verify import method as mt
from tools.oracle_verify.data import parse_iso, resolve_profile

NOW_ISO = "2026-10-15T10:29:06Z"
NOW_DATE = date(2026, 10, 15)
HOME, AWAY = "Redtown", "Bluetown"


def ddmmyy(d: date) -> str:
    return d.strftime("%d/%m/%y")


def rw(gf, ga, venue="home", days_ago=7, dated=True):
    r = {"venue": venue, "gf": gf, "ga": ga, "htGf": 0, "htGa": 0}
    if dated:
        r["date"] = ddmmyy(NOW_DATE - timedelta(days=days_ago))
    return r


def five(venue="home", days_ago=7):
    return [rw(2, 1, venue, days_ago + i) for i in range(5)]


def ev_of(home_rows, away_rows, standings=None, eid="sr:1", entity=None, ko="2026-10-15T18:00:00Z"):
    stats = {"recentMatchDetails": {"home": list(home_rows), "away": list(away_rows)}}
    if standings is not None:
        stats["standings"] = standings
    if entity is not None:
        stats["entityMismatch"] = entity
    return {"eventId": eid, "home": HOME, "away": AWAY, "league": "Test League", "leagueId": "L1",
            "kickoff_utc": ko, "stats": stats, "odds": {"allMarkets": []}}


def table(ph, pa):
    return {"home": {"played": ph, "gf": 1.5 * ph, "ga": 1.0 * ph, "points": 2 * ph},
            "away": {"played": pa, "gf": 1.2 * pa, "ga": 1.3 * pa, "points": 1 * pa}}


def status_of(P, events, profile="normative"):
    d = mt.derive({"events": events}, P, profile, NOW_ISO)
    return {r["eventId"]: r["status"] for r in d["fixtures"]}, d


# --- version / contract -----------------------------------------------------------------------

def test_version_and_new_contract_keys(P):
    assert VERIFIER_METHOD_VERSION == P["METHOD_VERSION"] == "2026-10-19.3"
    assert P["minimums"]["season_games_min"] == 5 and P["minimums"]["season_required"] is False
    assert P["gates"]["supported_min_green"] == 2 and P["benter"]["ev_gate_picks"] is True
    assert P["data_hygiene"]["recent_max_age_days"] == 120 and P["data_hygiene"]["block_entity_mismatch"] is True
    n, r = resolve_profile(P, "normative"), resolve_profile(P, "reference")
    assert (n["season_games_min"], n["season_required"], n["recent_max_age_days"], n["block_entity_mismatch"]) == (
        5, False, 120, True)
    # the reference profile pins its own values and has no hygiene
    assert (r["season_games_min"], r["season_required"], r["recent_max_age_days"], r["block_entity_mismatch"]) == (
        5, True, None, False)


# --- D1 season table needs 5 games and is optional ---------------------------------------------

@pytest.mark.parametrize("ph,pa,has_season", [(5, 5, True), (4, 9, False), (9, 4, False), (0, 0, False), (12, 5, True)])
def test_d1_season_and_table_need_both_teams_five(P, ph, pa, has_season):
    ev = ev_of(five(), five("away"), standings=table(ph, pa))
    ev["stats"]["form"] = {"home": {"last5": "WWWWW", "w": 5, "d": 0}, "away": {"last5": "LLLLL", "w": 0, "d": 0}}
    fams, _ = mt.build_families(ev, 1.3, P, parse_iso(NOW_ISO).timestamp(), True, season_min=5)
    assert ("Season" in fams) is has_season and ("Table" in fams) is has_season
    assert "Recent5" in fams


def test_d1_no_seasontable_group_when_not_applicable(P):
    gv = mt.group_votes(["Recent5", "H2H"], ["Recent5", "H2H"], [], P)
    assert [g["group"] for g in gv] == ["Recent5", "H2H"]  # no SeasonTable vote at all


def test_d1_missing_or_thin_table_is_analysed_live_insufficient_in_reference(P):
    events = [ev_of(five(), five("away"), standings=None, eid="no_table"),
              ev_of(five(), five("away"), standings=table(3, 3), eid="thin_table"),
              ev_of(five(), five("away"), standings={}, eid="empty_table"),
              ev_of(five()[:3], five("away"), standings=table(10, 10), eid="short_recent")]
    st, d = status_of(P, events)
    assert st == {"no_table": "ANALYSED", "thin_table": "ANALYSED", "empty_table": "ANALYSED",
                  "short_recent": "INSUFFICIENT_DATA"}  # Recent5 (4 rows) is still required
    for r in d["fixtures"]:
        if r["status"] == "ANALYSED":
            assert "Season" not in r["fams"] and "Table" not in r["fams"] and "Context" not in r["fams"]
    # reference profile: Season still required
    st_ref, _ = status_of(P, events, "reference")
    assert set(st_ref.values()) == {"INSUFFICIENT_DATA"}


def test_d1_null_stats_insufficient(P):
    ev = ev_of([], [], eid="null")
    ev["stats"] = None
    st, _ = status_of(P, [ev])
    assert st == {"null": "INSUFFICIENT_DATA"}


# --- D2 SUPPORTED reachable --------------------------------------------------------------------

@pytest.mark.parametrize("vg,vo,va,strong,supp", [
    (2, 0, 3, False, True),   # 2 green + 1 neutral -> SUPPORTED (was neither)
    (2, 0, 4, False, True),   # 2 green + 2 neutral
    (2, 1, 3, False, False),  # any opposing group -> nothing
    (1, 0, 2, False, False),  # 1 green group < supported_min_green
    (2, 0, 2, True, True),    # all green 2 of 2 -> STRONG (alt rule) and ranks first
    (3, 0, 4, True, True),    # 3 green -> STRONG
])
def test_d2_flag_tiers_live(P, vg, vo, va, strong, supp):
    assert mt.flag_tiers(vg, vo, va, P, True) == (strong, supp)


def test_d2_pre_seven_and_family_level_unchanged(P):
    Q = copy.deepcopy(P)
    Q["seven"] = False
    assert mt.flag_tiers(2, 0, 3, Q, True) == (False, False)  # all-applicable-green rule
    assert mt.flag_tiers(2, 0, 3, P, False)[1] is False  # family level (reference) unchanged


def test_d2_finish_candidate_supported_with_neutral_group(P):
    c = _cand(per={"Season": 0.70, "Table": 0.70, "Recent5": 0.70, "H2H": 0.50})  # neutral: fair 0.5, inside both margins
    mt.finish_candidate(c, P, _prof(P), recal=lambda x: x, bent={"alpha": 1.0, "beta": 0.0})
    assert c["green_groups"] == ["SeasonTable", "Recent5"] and c["opposing_groups"] == []
    assert c["applicable_groups"] == ["SeasonTable", "Recent5", "H2H"]
    assert not c["strong"] and c["supported"] and c["why_rejected"] == []


def test_d2_tier_checks_accept_supported_with_neutral(P):
    p = {"market_id": "ou_o25", "cat": "Over/Under", "tier": "SUPPORTED",
         "applicable": ["Season", "Table", "Recent5", "H2H"], "green": ["Season", "Table", "Recent5"], "opposing": []}
    assert checks.group_tier_check(p, P, resolve_profile(P, "normative")) == []
    p_bad = dict(p, opposing=["H2H"])
    assert any(x.startswith("TIER_GROUPS(SUPPORTED") for x in checks.group_tier_check(p_bad, P, None))


# --- D3 EV gate on every pick --------------------------------------------------------------------

def _prof(P):
    return dict(resolve_profile(P, "normative"))


def _cand(per, fair=0.5, odds=2.1, push=0.0):
    app = list(per)
    p_raw = sum(per.values()) / len(per)
    return {"market_id": "ou_o25", "cat": "Over/Under", "side": "Over 2.5", "type_key": "Over/Under Over 2.5",
            "cls": "G", "fair": fair, "odds": odds, "book_as": {"odds": odds}, "push": push, "p_raw": p_raw,
            "per": dict(per), "applicable": app, "offset": None}


def test_d3_ev_gate_formula_and_code(P):
    # alpha=1, beta=0 -> c = p (identity), so EV_gate = p(1-Q)odds + Q - 1 is hand-computable
    per = {"Season": 0.62, "Table": 0.62, "Recent5": 0.62}
    bent = {"alpha": 1.0, "beta": 0.0}
    c = _cand(per, odds=1.50)  # 0.62 * 1.5 - 1 = -0.07 -> fails
    mt.finish_candidate(c, P, _prof(P), recal=lambda x: x, bent=bent)
    assert c["c"] == pytest.approx(0.62, abs=1e-12)
    assert c["ev_pick"] == pytest.approx(0.62 * 1.50 - 1, abs=1e-12)
    assert c["p_gate"] == pytest.approx(0.62, abs=1e-12)          # §23.11 (D1)
    assert not c["strong"] and not c["supported"] and c["why_rejected"] == ["EV"]
    c = _cand(per, odds=1.70)  # 0.62 * 1.7 - 1 = +0.054 -> passes
    mt.finish_candidate(c, P, _prof(P), recal=lambda x: x, bent=bent)
    assert c["gate_ev"] and c["strong"] and c["why_rejected"] == []


def test_d3_ev_gate_asian_push(P):
    per = {"Season": 0.60, "Table": 0.60, "Recent5": 0.60}
    c = _cand(per, odds=1.60, push=0.25)
    mt.finish_candidate(c, P, _prof(P), recal=lambda x: x, bent={"alpha": 1.0, "beta": 0.0})
    assert c["ev_pick"] == pytest.approx(0.60 * 0.75 * 1.60 + 0.25 - 1, abs=1e-12)  # -0.03
    assert "EV" in c["why_rejected"] and not c["supported"]


def test_d3_ev_gate_boundary_passes(P):
    per = {"Season": 0.625, "Table": 0.625, "Recent5": 0.625}
    c = _cand(per, odds=1.6)  # 0.625 * 1.6 - 1 = 0 exactly in binary floating point
    mt.finish_candidate(c, P, _prof(P), recal=lambda x: x, bent={"alpha": 1.0, "beta": 0.0})
    assert c["ev_pick"] == 0.0 and c["gate_ev"] and c["strong"]


def test_d3_ev_gate_reads_book_as_odds(P):
    per = {"Season": 0.62, "Table": 0.62, "Recent5": 0.62}
    c = _cand(per, odds=1.50)
    c["book_as"] = {"odds": 1.70}  # Goal Bounds twin pays more: the booked price is gated
    mt.finish_candidate(c, P, _prof(P), recal=lambda x: x, bent={"alpha": 1.0, "beta": 0.0})
    assert c["ev_pick"] == pytest.approx(0.62 * 1.70 - 1, abs=1e-12) and c["gate_ev"]


def test_d3_check_drops_negative_ev_pick(P):
    prof = _prof(P)  # live "auto", Benter unfitted -> the gate reads the pick's p_vote
    p = {"book_as": {"odds": 1.50}, "push": 0.0, "p_vote": 0.62}
    assert checks.ev_gate_check(dict(p, ev_pick=0.0), P, prof, {"alpha": 0.5, "beta": 0.5, "source": "default"},
                                0.5, 0.55, 1.50)[0].startswith("EV_PICK_ARITH")
    assert any(x.startswith("EV_GATE_SOURCE") for x in checks.ev_gate_check(
        dict(p, ev_gate_source="c"), P, prof, {"alpha": 0.5, "beta": 0.5, "source": "default"}, 0.5, 0.55, 1.50))
    out = checks.ev_gate_check(p, P, prof, {"alpha": 0.5, "beta": 0.5, "source": "default"}, 0.5, 0.55, 1.50)
    assert any(x.startswith("EV_GATE(") for x in out)
    # §23.11 (D1): p_gate must be the probability the gate source names
    assert any(x.startswith("P_GATE_ARITH") for x in checks.ev_gate_check(
        dict(p, p_gate=0.50), P, prof, {"alpha": 0.5, "beta": 0.5, "source": "default"}, 0.5, 0.55, 1.50))
    assert not any(x.startswith("P_GATE_ARITH") for x in checks.ev_gate_check(
        dict(p, p_gate=0.62), P, prof, {"alpha": 0.5, "beta": 0.5, "source": "default"}, 0.5, 0.55, 1.50))
    p2 = {"book_as": {"odds": 1.70}, "push": 0.0, "p_vote": 0.62}
    assert checks.ev_gate_check(p2, P, prof, {"alpha": 0.5, "beta": 0.5, "source": "default"}, 0.5, 0.55, 1.70) == []
    assert checks.ev_gate_check({"book_as": {"odds": 1.7}, "push": 0.0}, P, prof,
                                {"alpha": 0.5, "beta": 0.5, "source": "default"}, 0.5, 0.55, 1.7) == [
        "EV_GATE_INPUT_MISSING(p_vote)"]


# --- D3 amendment (owner 2026-10-15): ev_gate_source "auto" ----------------------------------------

def test_d3_source_auto_contract_and_profiles(P):
    assert P["benter"]["ev_gate_source"] == "auto"
    assert resolve_profile(P, "normative")["ev_gate_source"] == "auto"
    assert resolve_profile(P, "reference")["ev_gate_source"] == "c"


@pytest.mark.parametrize("src,bent,on_vote", [
    ("auto", {"source": "default", "n": None}, True),     # unfitted interim -> p_vote
    ("auto", None, True),
    ("auto", {"source": "outcomes", "n": 1500}, True),   # fitted but flip not approved (§23.11 D2) -> p_vote
    ("c", {"source": "default"}, False),
    ("p_vote", {"source": "outcomes", "n": 5000}, True),
])
def test_d3_ev_gate_on_vote(src, bent, on_vote):
    assert mt.ev_gate_on_vote({"ev_gate_source": src}, bent) is on_vote


@pytest.mark.parametrize("bent,approved,on_vote", [
    ({"source": "outcomes", "n": 1500}, False, True),    # fitted + unapproved -> p_vote
    ({"source": "outcomes", "n": 1500}, True, False),    # fitted + approved   -> c
    ({"source": "default", "n": None}, True, True),      # unfitted + approved -> p_vote
])
def test_d2_flip_needs_owner_approval(bent, approved, on_vote):
    prof = {"ev_gate_source": "auto", "ev_gate_flip_approved": approved}
    assert mt.ev_gate_on_vote(prof, bent) is on_vote


def test_d2_flip_flag_in_profiles(P):
    assert resolve_profile(P, "normative")["ev_gate_flip_approved"] is False
    assert resolve_profile(P, "reference")["ev_gate_flip_approved"] is False


def test_d3_auto_unfitted_gates_on_p_vote_not_c(P):
    # alpha = beta = 0.5 default: c sits between p and fair, so EV on c < EV on p_vote
    per = {"Season": 0.62, "Table": 0.62, "Recent5": 0.62}
    bent = mt.benter_params(P, _prof(P), None)
    assert bent["source"] == "default"
    c = _cand(per, fair=0.5, odds=1.70)
    mt.finish_candidate(c, P, _prof(P), recal=lambda x: x, bent=bent)
    assert c["ev_gate_source"] == "p_vote"
    assert c["ev_pick"] == pytest.approx(0.62 * 1.70 - 1, abs=1e-12)  # +0.054 -> passes
    assert c["p_gate"] == pytest.approx(0.62, abs=1e-12)             # §23.11 (D1): p_vote
    assert c["ev_gate"] == pytest.approx(c["c"] * 1.70 - 1, abs=1e-12)  # display: EV on c
    assert c["ev_gate"] < 0 and c["ev_gate_source"] == "p_vote"  # the c gate would have failed it
    assert c["gate_ev"] and c["strong"]


def test_d3_auto_fitted_gates_on_c(P):
    per = {"Season": 0.62, "Table": 0.62, "Recent5": 0.62}
    state = {"benter": {"alpha": 0.5, "beta": 0.5, "n": P["benter"]["outcomes_min_n"]}}
    bent = mt.benter_params(P, _prof(P), state)
    assert bent["source"] == "outcomes"
    c = _cand(per, fair=0.5, odds=1.70)
    c0 = _cand(per, fair=0.5, odds=1.70)   # §23.11 D2: fitted but unapproved still gates on p_vote
    mt.finish_candidate(c0, P, _prof(P), recal=lambda x: x, bent=bent)
    assert c0["ev_gate_source"] == "p_vote"
    approved = dict(_prof(P), ev_gate_flip_approved=True)
    mt.finish_candidate(c, P, approved, recal=lambda x: x, bent=bent)
    assert c["ev_gate_source"] == "c"
    assert c["ev_pick"] == pytest.approx(c["c"] * 1.70 - 1, abs=1e-12) and c["ev_pick"] < 0
    assert c["p_gate"] == pytest.approx(c["c"], abs=1e-12)           # §23.11 (D1): c when fitted
    assert not c["strong"] and not c["supported"] and c["why_rejected"] == ["EV"]
    # one below the fit minimum -> still the interim p_vote gate
    state["benter"]["n"] = P["benter"]["outcomes_min_n"] - 1
    assert mt.benter_params(P, _prof(P), state)["source"] == "default"


def test_d3_auto_push_formula_on_p_vote(P):
    per = {"Season": 0.60, "Table": 0.60, "Recent5": 0.60}
    c = _cand(per, odds=1.60, push=0.25)
    mt.finish_candidate(c, P, _prof(P), recal=lambda x: x, bent=mt.benter_params(P, _prof(P), None))
    assert c["ev_pick"] == pytest.approx(0.60 * 0.75 * 1.60 + 0.25 - 1, abs=1e-12)


# --- D4 data hygiene ----------------------------------------------------------------------------

@pytest.mark.parametrize("s,exp", [("10/10/26", date(2026, 10, 10)), ("17/06/26", date(2026, 6, 17)),
                                   ("2026-06-16", date(2026, 6, 16)), ("01/02/2025", date(2025, 2, 1)),
                                   ("", None), ("garbage", None)])
def test_d4_row_date_parse(s, exp):
    assert mt.recent_row_date({"date": s}) == exp


def test_d4_age_boundary_120_kept_121_dropped_undated_kept():
    ev = ev_of([rw(1, 0, days_ago=120), rw(2, 0, days_ago=121), rw(3, 0, dated=False)], [rw(0, 0, "away", 5)])
    ev2, stale, undated = mt.hygiene_event(ev, NOW_DATE, 120)
    assert [r["gf"] for r in ev2["stats"]["recentMatchDetails"]["home"]] == [1, 3]
    assert (stale, undated) == (1, 1)
    assert len(ev["stats"]["recentMatchDetails"]["home"]) == 3  # input never mutated


def test_d4_filter_before_last5_cut():
    rows = [rw(1, 0, days_ago=3), rw(9, 9, days_ago=200)] + [rw(i + 2, 0, days_ago=10 + i) for i in range(5)]
    ev2, stale, _ = mt.hygiene_event(ev_of(rows, five("away")), NOW_DATE, 120)
    assert stale == 1
    assert [r["gf"] for r in mt.recent_rows(ev2, "home", 5)] == [1, 2, 3, 4, 5]  # first 5 SURVIVING rows


def test_d4_stale_rows_can_make_recent5_insufficient_live_only(P):
    stale_home = [rw(2, 1, days_ago=150 + i) for i in range(5)]
    events = [ev_of(stale_home, five("away"), standings=table(10, 10), eid="stale")]
    st, d = status_of(P, events)
    assert st == {"stale": "INSUFFICIENT_DATA"} and d["census"]["recent_stale"] == 5
    st_ref, _ = status_of(P, events, "reference")
    assert st_ref == {"stale": "ANALYSED"}  # reference profile: no hygiene


def test_d4_sop_and_families_read_filtered_rows(P):
    # 4 fresh + 2 stale home rows: live Recent5 sees 4 rows (n=4), not 5
    home = [rw(1, 1, days_ago=3 + i) for i in range(4)] + [rw(5, 5, days_ago=300), rw(5, 5, days_ago=301)]
    st, d = status_of(P, [ev_of(home, five("away"), standings=table(10, 10), eid="mix")])
    r = d["fixtures"][0]
    assert r["status"] == "ANALYSED" and r["fams_raw"]["Recent5"]["n"] == 4
    assert all(x["gf"] == 1 for x in r["ev"]["stats"]["recentMatchDetails"]["home"])


@pytest.mark.parametrize("flag,blocked", [(True, True), (1, True), ("yes", True), (False, False), (0, False), (None, False)])
def test_d4_entity_mismatch_no_bet(P, flag, blocked):
    # a REAL mismatch (reserve listed, first team in the stats profile) behind the flag
    ev = ev_of(five(), five("away"), standings=table(10, 10), eid="em", entity=flag)
    ev["away"] = "Racing Club Reserve"
    ev["stats"]["teamProfiles"] = {"home": {"name": HOME}, "away": {"name": "Racing Club Avellaneda"}}
    events = [ev]
    st, d = status_of(P, events)
    assert (st["em"] == "DATA_ENTITY_MISMATCH") is blocked
    out = mt.to_output(d, P, include_candidates=False)
    rec = out["records"][0]
    if blocked:
        assert d["census"]["DATA_ENTITY_MISMATCH"] == 1
        assert rec["no_bet"] == {"reason": "DATA_ENTITY_MISMATCH", "detail": None, "closest_candidate": None}
        assert rec["pick"] is None
    st_ref, _ = status_of(P, events, "reference")
    assert st_ref["em"] != "DATA_ENTITY_MISMATCH"  # live only


def test_d4_closed_fixture_stays_betting_closed(P):
    events = [ev_of(five(), five("away"), eid="early", entity=True, ko="2026-10-15T10:40:00Z")]
    st, _ = status_of(P, events)
    assert st == {"early": "BETTING_CLOSED"}


# --- D4 amendment (owner 2026-10-15): entity_mismatch_rule "level_or_no_overlap" -------------------

#: every flagged side (stats.entityMismatchSides) on the 2026-10-15 sidecar: listed name, profile name,
#: real mismatch? Only the reserve-vs-first-team and U21-vs-senior pairs are real.
PAIRS_1015 = [
    ("Hapoel Be`er Sheva FC", "Be`er Sheva", False),
    ("Ferencvarosi Budapest", "Ferencvarosi", False),
    ("Jagiellonia Bialystok", "Jagiellonia", False),
    ("FK Borac Banja Luka", "Banja Luka", False),
    ("SK Brann", "Brann", False),
    ("FC Torpedo Belaz Zhodino", "Belaz Zhodino", False),
    ("San Lorenzo de Almagro Res.", "S. L. de Almagro R.", False),
    ("Racing Club Reserve", "Racing Club Avellaneda", True),
    ("CA Belgrano", "Belgrano", False),
    ("Tartu JK Tammeka U21", "Tartu Tammeka", True),
    ("FK Berane", "Berane", False),
    ("FK Jedinstvo Bijelo Polje", "FK Jedinstvo", False),
]


def test_d4_rule_in_contract_and_profiles(P):
    assert P["data_hygiene"]["entity_mismatch_rule"] == "level_or_no_overlap"
    assert resolve_profile(P, "normative")["entity_mismatch_rule"] == "level_or_no_overlap"
    assert resolve_profile(P, "reference")["entity_mismatch_rule"] is None


@pytest.mark.parametrize("listed,profile,real", PAIRS_1015)
def test_d4_entity_pairs_2026_10_15(listed, profile, real):
    assert mt.entity_pair_real(listed, profile) is real


@pytest.mark.parametrize("name,level", [
    ("Racing Club Reserve", {"reserve"}), ("San Lorenzo de Almagro Res.", {"reserve"}),
    ("S. L. de Almagro R.", {"reserve"}), ("Tartu JK Tammeka U21", {"youth"}), ("Team U-19", {"youth"}),
    ("Club Youth", {"youth"}), ("Arsenal Women", {"women"}), ("Racing Club Avellaneda", set()),
    ("Real Madrid", set()), ("R. Charleroi", set()),  # leading R. = initial, not a reserve suffix
])
def test_d4_entity_level_markers(name, level):
    assert mt.entity_level(name) == frozenset(level)


@pytest.mark.parametrize("a,b,real", [
    ("Odds BK", "Odd", False),              # containment ("odd" inside "odds bk")
    ("New York Red Bulls", "New York", False),
    ("Alpha Town", "Beta City", True),      # no shared token >= 3, no containment
    ("FC Ab", "Ab United", False),          # containment after affixes drop ("ab")
    ("Como 1907 U20", "Como 1907", True),   # level differs
    ("Dinamo Moscow Res.", "Dinamo Moscow R.", False),
    ("Atletico Mineiro", "Atlético Mineiro", False),  # accents stripped
])
def test_d4_entity_rule_general(a, b, real):
    assert mt.entity_pair_real(a, b) is real


def _em_ev(home, away, prof_home, prof_away, sides, eid="em"):
    ev = ev_of(five(), five("away"), standings=table(10, 10), eid=eid, entity=True)
    ev["home"], ev["away"] = home, away
    ev["stats"]["teamProfiles"] = {"home": {"name": prof_home}, "away": {"name": prof_away}}
    if sides is not None:
        ev["stats"]["entityMismatchSides"] = sides
    return ev


def test_d4_entity_mismatch_real_only_checks_flagged_sides():
    # the unflagged home side differs wildly but only the flagged away side is compared
    ev = _em_ev("Alpha Town", "SK Brann", "Beta City", "Brann", ["away"])
    assert mt.entity_mismatch_real(ev, "level_or_no_overlap") is False
    ev = _em_ev("Alpha Town", "SK Brann", "Beta City", "Brann", None)  # no sides -> both compared
    assert mt.entity_mismatch_real(ev, "level_or_no_overlap") is True
    ev = _em_ev("Velez Sarsfield Reserve", "Racing Club Reserve", "Velez Sarsfield Reserve",
                "Racing Club Avellaneda", ["away"])
    assert mt.entity_mismatch_real(ev, "level_or_no_overlap") is True
    ev = _em_ev("X", "SK Brann", "X", None, ["away"])  # missing profile name -> no evidence -> not blocked
    assert mt.entity_mismatch_real(ev, "level_or_no_overlap") is False
    ev = _em_ev("X", "SK Brann", "X", "Brann", ["away"])
    assert mt.entity_mismatch_real(ev, None) is True  # no rule -> every truthy flag blocks
    ev["stats"]["entityMismatch"] = False
    assert mt.entity_mismatch_real(ev, "level_or_no_overlap") is False


def test_d4_entity_rule_in_derive(P):
    events = [_em_ev("FK Berane", "SK Brann", "Berane", "Brann", ["home", "away"], eid="cosmetic"),
              _em_ev("FC Phoenix Johvi", "Tartu JK Tammeka U21", "Phoenix Johvi", "Tartu Tammeka", ["away"], eid="real")]
    st, d = status_of(P, events)
    assert st == {"cosmetic": "ANALYSED", "real": "DATA_ENTITY_MISMATCH"}
    assert d["census"]["DATA_ENTITY_MISMATCH"] == 1
