"""WP1 (METHOD_VERSION 2026-10-13.1) checker-side mirror tests (spec §4.8 rows 32–35, §8.1
Under narrowing + draw bans, §18.6 BHU15_NO slip, banker gates).

Fast unit tests use hand-built markets; frozen-sidecar tests reuse the session `derive`
fixtures. The in-engine audit (`tools.oracle_engine.directive_audit`) is exercised here
through hand-built events/rows only — test-only import, no shared implementation.
"""

from __future__ import annotations

import copy

import pytest

from tools.oracle_verify import checks
from tools.oracle_verify import method as mt
from tools.oracle_verify.conftest import NOW
from tools.oracle_verify.data import load_params, market_index, parse_iso, resolve_profile
from tools.oracle_verify.devig import fair_three_way, fair_two_way, shin_book, shin_two_way


def _row(i):
    return {r["id"]: r for r in mt.base_rows(True)}[i]


def _mk(*triples):
    """{(name, spec): {desc: odds}} from (name, spec, [(desc, odds), ...])."""
    return {(n, s): dict(o) for n, s, o in triples}


# --- §4.8 rows 32–35: universe shape -------------------------------------------------

def test_new_rows_exist_in_normative_only(P):
    extra = {r["id"] for r in mt.base_rows(True)}
    ref = {r["id"] for r in mt.base_rows(False)}
    for i in ("ou_o05", "fh_o05", "ou_u35", "ou_u45"):
        assert i in extra and i not in ref
    ou05, fh, u35, u45 = (_row(i) for i in ("ou_o05", "fh_o05", "ou_u35", "ou_u45"))
    assert (ou05["cat"], ou05["side"]) == ("Over/Under", "Over 0.5")
    assert ou05["price"]["gb"] == ("Goal Bounds", "", "1-5+", "0")
    assert (fh["cat"], fh["side"]) == ("1st Half - Over/Under", "Over 0.5")
    assert fh["id"] in mt.HALF_ROW_IDS  # recal class H, like the other half markets
    assert (u35["cat"], u35["side"]) == ("Over/Under", "Under 3.5")
    assert (u45["cat"], u45["side"]) == ("Over/Under", "Under 4.5")
    assert not u35["restricted"] and not u45["restricted"]


def test_team_over_rows_gain_goal_bounds_alts(P):
    rows = {r["id"]: r for r in mt.base_rows(True)}
    # The existing (open-ended) bands: `2-3+` = 2 or more, `3+` = 3 or more.
    assert rows["tth_o15"]["price"]["gb"] == ("Goal Bounds - Home", "", "2-3+", "0-1")
    assert rows["tta_o15"]["price"]["gb"] == ("Goal Bounds - Away", "", "2-3+", "0-1")
    assert rows["tth_o25"]["price"]["gb"] == ("Goal Bounds - Home", "", "3+", "0-2")
    assert rows["tta_o25"]["price"]["gb"] == ("Goal Bounds - Away", "", "3+", "0-2")
    assert rows["tth_o35"]["price"]["gb"] is None  # no 4+ team band: correctly no alt


def test_draw_rows_absent_in_normative_only(P):
    extra = {r["id"] for r in mt.base_rows(True)}
    ref = {r["id"] for r in mt.base_rows(False)}
    assert "x12_d" not in extra and "sh_d" not in extra
    assert "x12_d" in ref and "sh_d" in ref


def test_new_row_order_matches_canonical_order(P):
    ids = [r["id"] for r in mt.base_rows(True)]
    fh, ou05 = ids.index("fh_o05"), ids.index("ou_o05")
    assert fh < ou05 < ids.index("ou_u35") < ids.index("ou_u45")


def test_restricted_rows_stop_at_30_and_team_25(P):
    ids = {r["id"] for r in mt.restricted_rows()}
    assert "r_ou_u3.5" not in ids and "r_home_u3.5" not in ids and "r_away_u3.5" not in ids
    assert {"r_ou_u1.5", "r_ou_u2", "r_ou_u2.5", "r_ou_u3", "r_home_u0.5",
            "r_away_u2.5", "r_btts_no"} <= ids


# --- §5 fairs: FH O0.5 two-way, GB complements, Under 3.5/4.5 two-way ------------------

def test_fh_o05_two_way_fair(P):
    mk = _mk(("1st Half - Over/Under", "total=0.5", [("Over 0.5", 1.45), ("Under 0.5", 2.85)]))
    o, fair, method, book, prop = mt.price_row(_row("fh_o05"), mk, {}, "proportional", P)
    assert (o, method) == (1.45, "two_way")
    assert fair == prop == pytest.approx(fair_two_way(1.45, 2.85))
    o, fair, method, book, prop = mt.price_row(_row("fh_o05"), mk, {}, "shin", P)
    assert method == "two_way"
    assert fair == pytest.approx(shin_two_way(1.45, 2.85, P["devig"]["z_tol"], P["devig"]["max_iter"]))
    assert book == {"market_name": "1st Half - Over/Under", "specifier": "total=0.5",
                    "selection_desc": "Over 0.5", "odds": 1.45}


def test_under_35_45_two_way_fair(P):
    mk = _mk(("Over/Under", "total=3.5", [("Over 3.5", 3.5), ("Under 3.5", 1.32)]),
             ("Over/Under", "total=4.5", [("Over 4.5", 6.9), ("Under 4.5", 1.12)]))
    o, fair, method, _, _ = mt.price_row(_row("ou_u35"), mk, {}, "proportional", P)
    assert (o, method) == (1.32, "two_way") and fair == pytest.approx(fair_two_way(1.32, 3.5))
    o, fair, method, _, _ = mt.price_row(_row("ou_u45"), mk, {}, "proportional", P)
    assert (o, method) == (1.12, "two_way") and fair == pytest.approx(fair_two_way(1.12, 6.9))


def test_goal_bounds_complement_fair_and_better_price_booking(P):
    # No direct Total Over 0.5 price: the fair comes from the Goal Bounds 1-5+ / 0 pair.
    mk = _mk(("Goal Bounds", "", [("1-5+", 1.09), ("0", 9.0)]))
    o, fair, method, book, prop = mt.price_row(_row("ou_o05"), mk, {}, "proportional", P)
    assert method == "goal_bounds_complement"
    assert fair == prop == pytest.approx(fair_two_way(1.09, 9.0))
    assert book["market_name"] == "Goal Bounds" and book["selection_desc"] == "1-5+"
    # Direct 1.06 but a better Goal Bounds 1.09: books the Goal Bounds outcome.
    mk = _mk(("Over/Under", "total=0.5", [("Over 0.5", 1.06), ("Under 0.5", 10.0)]),
             ("Goal Bounds", "", [("1-5+", 1.09), ("0", 9.0)]))
    o, fair, method, book, _ = mt.price_row(_row("ou_o05"), mk, {}, "proportional", P)
    assert o == 1.09 and book["selection_desc"] == "1-5+" and fair == pytest.approx(fair_two_way(1.06, 10.0))


# --- §8.1 Under narrowing --------------------------------------------------------------

@pytest.mark.parametrize("cat,side,restricted", [
    ("Over/Under", "Under 1.5", True), ("Over/Under", "Under 2", True),
    ("Over/Under", "Under 2.5", True), ("Over/Under", "Under 3", True),
    ("Over/Under", "Under 3.0", True), ("Home O/U", "Under 1.5", True),
    ("Home O/U", "Under 2.5", True), ("GG/NG", "No", True),
    ("Over/Under", "Under 3.5", False), ("Over/Under", "Under 4.5", False),
    ("Over/Under", "Over 3.5", False), ("Both Halves Under 1.5", "No", False),
])
def test_under_narrowing_predicate(P, cat, side, restricted):
    assert mt.is_restricted_wp1(cat, side, P) is restricted


def test_team_under05_rows_stay_restricted_by_flag(P):
    """The params Under pattern does not spell `Under 0.5`, but the team Under 0.5 universe
    rows still carry `restricted=True`, so selection still pivots and safety still fails them."""
    rows = {r["id"]: r for r in mt.base_rows(True) + mt.restricted_rows()}
    assert rows["r_home_u0.5"]["restricted"] is True
    assert rows["r_away_u0.5"]["restricted"] is True


def test_under35_leg_is_not_restricted_but_under25_is(P, sidecar):
    prof, now = resolve_profile(P, "normative"), parse_iso(NOW)
    ev = dict(sidecar["events"][0])
    ev["kickoff_utc"] = "2026-10-09T18:00:00Z"
    mk = market_index(ev)

    def pick_for(side, spec, price):
        return {"eventId": ev["eventId"], "cat": "Over/Under", "side": side,
                "type_key": f"Over/Under {side}", "odds": price, "fair": 0.5,
                "p": 0.6, "p_vote": 0.6, "edge": 0.1, "edge_val": 0.1,
                "tier": "STRONG", "green": ["Season"], "opposing": [], "applicable": ["Season"],
                "per_family": {"Season": {"p_debiased": 0.9}},
                "book_as": {"market_name": "Over/Under", "specifier": spec,
                            "selection_desc": side, "odds": price}}

    u35 = (mk.get(("Over/Under", "total=3.5")) or {}).get("Under 3.5")
    assert u35, "frozen sidecar must offer Under 3.5 for this test"
    r35 = checks.safety_checks(pick_for("Under 3.5", "total=3.5", u35), ev, P, now, prof)
    assert not any(r.startswith("RESTRICTED_MARKET") for r in r35)
    u25 = (mk.get(("Over/Under", "total=2.5")) or {}).get("Under 2.5")
    r25 = checks.safety_checks(pick_for("Under 2.5", "total=2.5", u25), ev, P, now, prof)
    assert any(r.startswith("RESTRICTED_MARKET") for r in r25)


# --- §8.1 draw bans ---------------------------------------------------------------------

def _draw_pick(devig_fair):
    return {"eventId": "e-draw", "cat": "1X2", "side": "Draw", "type_key": "1X2 Draw",
            "odds": 2.5, "fair": devig_fair, "p": 0.52, "p_vote": 0.5,
            "edge": 0.5 - devig_fair, "edge_val": 0.52 - devig_fair,
            "tier": "STRONG", "green": ["Season", "Recent5", "H2H"], "opposing": [],
            "applicable": ["Season", "Recent5", "H2H"],
            "per_family": {n: {"p_debiased": v} for n, v in
                           (("Season", 0.62), ("Recent5", 0.60), ("H2H", 0.59))},
            "book_as": {"market_name": "1X2", "specifier": "", "selection_desc": "Draw", "odds": 2.5}}


def _draw_event():
    return {"eventId": "e-draw", "kickoff_utc": "2026-10-09T18:00:00Z",
            "odds": {"allMarkets": [{"name": "1X2", "specifier": "",
                                     "outcomes": [{"desc": "Home", "odds": "3.2"},
                                                  {"desc": "Draw", "odds": "2.5"},
                                                  {"desc": "Away", "odds": "3.2"}]}]}}


def test_banned_draw_pick_dropped_normative_only(P):
    fairs, _ = shin_book([3.2, 2.5, 3.2], P["devig"]["z_tol"], P["devig"]["max_iter"])
    ev, now = _draw_event(), parse_iso(NOW)
    normative = checks.safety_checks(_draw_pick(fairs[1]), ev, P, now, resolve_profile(P, "normative"))
    assert any(r.startswith("BANNED_MARKET") for r in normative)
    assert not any(r.startswith("RESTRICTED_MARKET") for r in normative)
    prop = fair_three_way(2.5, [3.2, 2.5, 3.2])
    ref_pick = dict(_draw_pick(prop), edge=0.52 - prop, edge_val=0.52 - prop)
    reference = checks.safety_checks(ref_pick, ev, P, now, resolve_profile(P, "reference"))
    assert reference == []


def test_normative_derive_never_picks_a_draw(norm_derived):
    banned = [r["eventId"] for r in norm_derived["fixtures"]
              if r.get("pick") and (r["pick"]["market_id"] in mt.BANNED_SINGLE_IDS
                                    or (r["pick"]["cat"], r["pick"]["side"]) in mt.BANNED_SINGLE_LABELS)]
    assert banned == []
    assert mt.wp1_applies(resolve_profile(load_params(), "normative"))
    assert not mt.wp1_applies(resolve_profile(load_params(), "reference"))


def test_reference_scope_note(ref_derived):
    """WP1 scope note: the reference profile keeps the 2026-10-09 behaviour (W9), so the
    frozen 2nd-half Draw pick still verifies there. The normative profile never picks draws."""
    assert any(r.get("pick") and r["pick"]["market_id"] == "sh_d" for r in ref_derived["fixtures"])


# --- banker gate (single-pick pools, normative) ------------------------------------------

def test_banker_eligible_unit(P):
    def q(mid, odds, pv, g, vo=0, rich=False):
        c = {"market_id": mid, "odds": odds, "p_vote": pv, "edge_vote": g, "vo": vo,
             "fair": pv - g}
        return mt.banker_eligible({"goal_rich": rich}, c, P)

    assert q("ou_o25", 1.40, 0.85, 0.05)
    assert not q("ou_o25", 1.20, 0.85, 0.05)            # below the 1.25 band floor
    assert not q("ou_o25", 1.66, 0.85, 0.05)            # above the 1.65 cap
    assert not q("ou_o25", 1.40, 0.79, 0.05)            # p_vote < 0.80
    assert not q("ou_o25", 1.40, 0.85, 0.029)           # g < 0.03
    assert not q("ou_o25", 1.40, 0.85, 0.05, vo=1)      # opposing votes veto bankers
    for mid in ("ou_o15", "tth_o05", "tta_o05", "ou_o05", "fh_o05"):
        assert q(mid, 1.15, 0.85, 0.05, rich=True)      # goal-rich Over exception floor
        assert not q(mid, 1.14, 0.85, 0.05, rich=True)
        assert not q(mid, 1.15, 0.85, 0.05, rich=False)  # exception needs goal-rich
    assert not q("ou_o25", 1.15, 0.85, 0.05, rich=True)  # exception is goal-rich Overs only
    assert mt.banker_reasons({"market_id": "ou_o25", "odds": 1.20, "p_vote": 0.79,
                              "edge_vote": 0.02}, {"goal_rich": False}, P) == [
        "BANKER_ODDS", "BANKER_P", "BANKER_EDGE"]


def test_all_normative_picks_are_banker_eligible(norm_derived, P):
    bad = []
    for r in norm_derived["fixtures"]:
        pk = r.get("pick")
        if pk and not mt.banker_eligible({"goal_rich": bool(r.get("goal_rich"))}, pk, P):
            bad.append((r["eventId"], pk["market_id"]))
    assert bad == []


def test_ah_tripwire_unit(P):
    base = {"fair": 0.45, "p_vote": 0.6, "edge_vote": 0.15, "groups": [{}, {}],
            "vg": 2, "va": 2, "green_groups": ["SeasonTable", "Recent5"]}
    assert mt.ah_tripwire_passes(dict(base), 0.44, P)                    # within 3pts of cover
    assert not mt.ah_tripwire_passes(dict(base), 0.40, P)                # cover too far
    assert not mt.ah_tripwire_passes(dict(base, edge_vote=0.04), 0.44, P)
    assert not mt.ah_tripwire_passes(dict(base, green_groups=["Recent5"]), 0.44, P)
    assert mt.ah_tripwire_passes(dict(base, fair=0.55), None, P)         # favourites pass
    assert mt.ah_tripwire_passes({"fair": 0.45}, None, P)                # unevaluable passes


# --- §18.6 BHU15_NO slip -------------------------------------------------------------------

def test_bhu_slip_shape(norm_derived, P):
    legs = norm_derived["slips"]["BHU15_NO"]
    assert legs, "expected BHU15_NO legs on the normative derive"
    assert len(legs) <= P["slips"]["bhu15_no"]["max_legs"] <= P["caps"]["max_picks"]
    assert len(legs) <= P["caps"]["max_same_market_per_slip"]  # BHU counts toward the type cap
    assert len({l["eventId"] for l in legs}) == len(legs)       # one leg per fixture
    for leg in legs:
        assert leg["market_id"] == "bhu15_no"
        assert leg["g"] >= P["slips"]["bhu15_no"]["g_min"]


def test_bhu_cap_treatment(P):
    """BHU legs stay goal markets for the generic cap walk (exempt elsewhere) but the
    BHU15_NO slip itself always counts the per-type cap (mirrors the engine)."""
    from tools.oracle_verify import slips18 as s18
    norm = resolve_profile(P, "normative")
    cmax = P["caps"]["max_same_market_per_slip"]
    bhu = [({"eventId": i}, {"cat": "Both Halves Under 1.5", "side": "No", "market_id": "bhu15_no",
                             "cap_type": "Both Halves Under X.5|total=1.5",
                             "book_as": {"market_name": "Both Halves Under X.5"}}) for i in range(cmax + 2)]
    assert len(mt.cap_walk(bhu, 39, True, cmax, mt.goal_cap_exempt(P, norm))) == cmax + 2
    one = {"cat": "Both Halves Under 1.5", "side": "No", "market_id": "bhu15_no"}
    assert s18.cap_exempt("BHU15_NO", one, P) is False
    assert s18.cap_exempt("INSURANCE", one, P) is True  # goal market elsewhere


def test_low_goal_rich_overs_join_goals_rich_and_over15(P):
    from tools.oracle_verify import slips18 as s18
    r = {"goal_rich": True}
    ctx = {"lam": (2.5, 1.0)}
    for mid in ("ou_o05", "fh_o05"):
        c = {"market_id": mid, "cat": "X", "side": "Over 0.5", "odds": 1.30, "edge_vote": 0.04}
        assert s18.qualifies("GOALS_RICH", r, c, P, ctx)
        # WP1 narrow window: OVER15 is ou_o15/ou_o2 at 1.20-1.50 only; sub-1.20
        # goal legs belong to GOALS_FAV, so ou_o05/fh_o05 never qualify OVER15.
        assert not s18.qualifies("OVER15", r, c, P, ctx)
        lo = dict(c, odds=1.15)
        if mid == "ou_o05":
            assert s18.qualifies("GOALS_FAV", r, lo, P, ctx)
        # fh_o05 is a half-market: GOALS_FAV takes full-time lines only.
    for mid in ("ou_o15", "ou_o2"):
        c = {"market_id": mid, "cat": "Over/Under", "side": "Over 1.5", "odds": 1.30, "edge_vote": 0.04}
        assert s18.qualifies("OVER15", r, c, P, ctx)
    c = {"market_id": "ou_o25", "cat": "Over/Under", "side": "Over 2.5",
         "odds": 1.30, "edge_vote": 0.04}
    assert not s18.qualifies("OVER15", r, c, P, ctx)


def test_single_window_floors(P):
    G_ = P["gates"]
    lo_gr = G_.get("goalrich_low_floor", G_.get("odds_min_goalrich_over"))
    assert lo_gr == 1.15
    gro = set(mt.goalrich_over_ids(P))
    row = {"id": "ou_o15"}
    assert mt.single_window({"goal_rich": True}, row, P, lo_gr, gro) == (1.15, G_["odds_max"], True)
    assert mt.single_window({"goal_rich": False}, row, P, lo_gr, gro) == (
        G_["odds_min"], G_["odds_max"], True)
    low = {"id": "fh_o05"}
    assert mt.single_window({"goal_rich": False}, low, P, lo_gr, gro) is None
    assert mt.single_window({"goal_rich": True}, low, P, lo_gr, gro) == (1.15, G_["odds_max"], True)


# --- in-engine audit mirror ------------------------------------------------------------------

def _audit_pick(**kw):
    per = {k: dict(p_raw=v, p_q3=v, p_debiased=v, vote="green")
           for k, v in (("Season", 0.58), ("Recent5", 0.57), ("H2H", 0.56))}
    d = dict(eventId="e1", market_id="ou_o25", cat="Over/Under", side="Over 2.5",
             type_key="Over/Under Over 2.5", cap_type="Over/Under|total=2.5",
             market_name="Over/Under", specifier="total=2.5", selection_desc="Over 2.5",
             book_as=dict(market_name="Over/Under", specifier="total=2.5",
                          selection_desc="Over 2.5", odds=1.9),
             odds=1.9, fair=(1 / 1.9) / (1 / 1.9 + 1 / 1.95), fair_method="two_way",
             p=0.56, per_family=per, green=list(per), opposing=[], applicable=list(per),
             tier="STRONG", pivot=None)
    d["edge"] = d["p"] - d["fair"]
    d.update(kw)
    return d


def _audit_event():
    return {"eventId": "e1", "odds": {"allMarkets": [
        {"name": "Over/Under", "specifier": "total=2.5",
         "outcomes": [{"desc": "Over 2.5", "odds": "1.9"}, {"desc": "Under 2.5", "odds": "1.95"}]},
        {"name": "1X2", "specifier": "",
         "outcomes": [{"desc": "Home", "odds": "3.2"}, {"desc": "Draw", "odds": "2.5"},
                      {"desc": "Away", "odds": "3.2"}]},
        {"name": "Over/Under", "specifier": "total=3.5",
         "outcomes": [{"desc": "Over 3.5", "odds": "3.5"}, {"desc": "Under 3.5", "odds": "1.32"}]},
        {"name": "1st Half - Over/Under", "specifier": "total=0.5",
         "outcomes": [{"desc": "Over 0.5", "odds": "1.45"}, {"desc": "Under 0.5", "odds": "2.85"}]},
        {"name": "Both Halves Under X.5", "specifier": "total=1.5",
         "outcomes": [{"desc": "No", "odds": "1.61"}, {"desc": "Yes", "odds": "2.35"}]},
    ], "ahLadder": {"1": {"home": "1.9", "away": "1.95"}}}} | {"home": "A", "away": "B"} | {
        "kickoff_utc": "2026-10-09T18:00:00Z"}


def _audit_rows():
    return {
        "ou_o25": {"id": "ou_o25", "src": ("Over/Under", "total=2.5", "Over 2.5", "Under 2.5"), "gb": None},
        "x12_d": {"id": "x12_d", "src": ("1X2", "", "Draw", "3WAY"), "gb": None},
        "ou_u35": {"id": "ou_u35", "src": ("Over/Under", "total=3.5", "Under 3.5", "Over 3.5"), "gb": None},
        "fh_o05": {"id": "fh_o05", "src": ("1st Half - Over/Under", "total=0.5", "Over 0.5", "Under 0.5"),
                   "gb": None},
        "ah_h_1": {"id": "ah_h_1", "src": ("ahLadder", "1", "home", "away"), "gb": None},
    }


def test_audit_clean_pick_passes_and_draw_is_banned():
    from tools.oracle_engine import directive_audit as DA
    ev, rows = _audit_event(), _audit_rows()
    assert DA.check_pick(_audit_pick(), ev, rows) == []
    draw = _audit_pick(market_id="x12_d", cat="1X2", side="Draw", type_key="1X2 Draw",
                       cap_type="1X2|", market_name="1X2", specifier="", selection_desc="Draw",
                       book_as=dict(market_name="1X2", specifier="", selection_desc="Draw", odds=2.5),
                       odds=2.5, fair=(1 / 2.5) / (1 / 3.2 + 1 / 2.5 + 1 / 3.2),
                       fair_method="three_way", p=0.5)
    draw["edge"] = draw["p"] - draw["fair"]
    assert DA.check_pick(draw, ev, rows) == ["BANNED"]
    assert DA.check_pick(draw, ev, rows, ban_draws=False) == []


def test_audit_under35_not_restricted_and_fh_fair_checked():
    from tools.oracle_engine import directive_audit as DA
    ev, rows = _audit_event(), _audit_rows()
    fair_u35 = (1 / 1.32) / (1 / 1.32 + 1 / 3.5)
    under = _audit_pick(market_id="ou_u35", cat="Over/Under", side="Under 3.5",
                        type_key="Over/Under Under 3.5", cap_type="Over/Under|total=3.5",
                        market_name="Over/Under", specifier="total=3.5", selection_desc="Under 3.5",
                        book_as=dict(market_name="Over/Under", specifier="total=3.5",
                                     selection_desc="Under 3.5", odds=1.32),
                        odds=1.32, fair=fair_u35, fair_method="two_way", p=0.56)
    under["edge"] = under["p"] - under["fair"]
    assert "RESTRICTED" not in DA.check_pick(under, ev, rows)
    fair_fh = (1 / 1.45) / (1 / 1.45 + 1 / 2.85)
    fh = _audit_pick(market_id="fh_o05", cat="1st Half - Over/Under", side="Over 0.5",
                     type_key="1st Half - Over/Under Over 0.5",
                     cap_type="1st Half - Over/Under|total=0.5",
                     market_name="1st Half - Over/Under", specifier="total=0.5",
                     selection_desc="Over 0.5",
                     book_as=dict(market_name="1st Half - Over/Under", specifier="total=0.5",
                                  selection_desc="Over 0.5", odds=1.45),
                     odds=1.45, fair=fair_fh + 0.01, fair_method="two_way", p=0.56)
    fh["edge"] = fh["p"] - fh["fair"]
    assert "FAIR" in DA.check_pick(fh, ev, rows)


def test_audit_ah_sign_tripwire():
    from tools.oracle_engine import directive_audit as DA
    ev, rows = _audit_event(), _audit_rows()
    fair_ah = (1 / 1.9) / (1 / 1.9 + 1 / 1.95)
    ah = _audit_pick(market_id="ah_h_1", cat="Asian Handicap", side="Home (+1.0)",
                     type_key="Asian Handicap Home (+1.0)", cap_type="Asian Handicap",
                     book_as=dict(market_name="Handicap", specifier="hcp=1",
                                  selection_desc="Home (+1.0)", odds=1.9),
                     odds=1.9, fair=fair_ah, fair_method="ah_ladder", p=0.56)
    ah["edge"] = ah["p"] - ah["fair"]
    assert DA.check_pick(ah, ev, rows) == []
    flipped = copy.deepcopy(ah)
    flipped["book_as"] = dict(market_name="Handicap", specifier="hcp=1",
                              selection_desc="Away (-1.0)", odds=1.9)
    assert "AH_SIGN" in DA.check_pick(flipped, ev, rows)


def test_audit_bhu_slip_cap_walk():
    """WP1 §18.6: the BHU15_NO slip holds ≤ 39 legs and BHU legs count toward the type cap."""
    from tools.oracle_engine import directive_audit as DA
    fair_bhu = (1 / 1.61) / (1 / 1.61 + 1 / 2.35)
    picks = []
    for i in range(14):
        p = _audit_pick(eventId=f"e{i}")
        p.update(market_id="bhu15_no", cat="Both Halves Under 1.5", side="No",
                 type_key="Both Halves Under 1.5 No", cap_type="Both Halves Under X.5|total=1.5",
                 market_name="Both Halves Under X.5", specifier="total=1.5", selection_desc="No",
                 book_as=dict(market_name="Both Halves Under X.5", specifier="total=1.5",
                              selection_desc="No", odds=1.61),
                 odds=1.61, fair=fair_bhu, fair_method="two_way", p=0.65,
                 per_family={k: dict(p_raw=v, p_q3=v, p_debiased=v, vote="green")
                             for k, v in (("Season", 0.66), ("Recent5", 0.65), ("H2H", 0.64))})
        p["edge"] = p["p"] - p["fair"]
        picks.append(p)
    recs = [dict(eventId=p["eventId"], home="A", away="B", league="L", kickoff_utc="k",
                 status="PICK", pick=p, no_bet=None) for p in picks]
    legs = [dict(eventId=p["eventId"], type_key=p["type_key"]) for p in picks]
    res = dict(method=dict(devig="proportional"), benter=None, records=recs,
               slips={"BHU15_NO": list(legs)},
               census=dict(STRONG=14, SUPPORTED=0, NO_BET=0, pivots=0, no_bet_reasons={}))
    events = [dict(_audit_event(), eventId=f"e{i}") for i in range(14)]
    aud = DA.audit_method(res, events, profile="reference")
    assert not aud["failed"]
    assert len(res["slips"]["BHU15_NO"]) == 12  # the 12-per-type cap walks the tail off
    assert sum(1 for t in aud["slipTrims"] if t["slip"] == "BHU15_NO" and t["check"] == "CAP") == 2
