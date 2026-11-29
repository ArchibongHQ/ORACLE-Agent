"""Owner 2026-11-29: "analyse all the acquired combined data (team form, GF/GA, xG, H2H,
splits, corners), map the fixture to the story the data tells, then select the market that
matches the story" - and per slip, "select bet market -> the market that matches the story".

Each test below is one of the owner's own worked examples, so the rule is pinned to real
fixtures rather than to invented thresholds.
"""

from tools.hfpts_reference.sfpt_reference import Model
from tools import hfpts_story_market as M


def _ctx(lh, la, *, home_rows=None, away_rows=None, over25=None, league_o25=None,
         h2h=None, corners=None, s1=0.45, xg=True, home="Home", away="Away"):
    """A fixture context in the shape build_ctx produces, from the combined data."""
    models = [Model("xG model", lh, la, s1, 1.0, 20)] if xg else []
    return {
        "e": {"home": home, "away": away},
        "models": models,
        "rows_home": home_rows or [],
        "rows_away": away_rows or [],
        "lg": {"over": {"2.5": league_o25}} if league_o25 is not None else {},
        "h2h": h2h or [],
        "long": {sd: corners.get(sd) or [] for sd in ("home", "away")} if corners else {},
        "s1": s1,
        "tier": "A",
    }


def _rows(goals_for, goals_against):
    """Last-N rows as (gf, ga, htGf, htGa)."""
    return [(gf, ga, None, None) for gf, ga in zip(goals_for, goals_against)]


# ------------------------------------------------------------------ central estimate
def test_central_estimate_combines_every_available_model():
    ctx = _ctx(2.54, 0.90)
    ctx["models"].append(Model("form-goals model", 2.20, 1.10, 0.45, 0.8, 5))
    c = M.central(ctx)
    # weighted mean of the two models: (2.54*1.0 + 2.20*0.8) / 1.8
    assert abs(c["mu_home"] - (2.54 + 2.20 * 0.8) / 1.8) < 1e-9
    assert abs(c["mu_total"] - (c["mu_home"] + c["mu_away"])) < 1e-9
    assert c["sources"] == ["xG model", "form-goals model"]


def test_central_estimate_reports_missing_data_instead_of_inventing_it():
    ctx = _ctx(0, 0, xg=False)
    c = M.central(ctx)
    assert c["mu_total"] is None
    assert c["sources"] == []
    story, why = M.story_of(ctx)
    assert story is None and "no goals model" in why


# ------------------------------------------------------------------ goals stories
def test_real_madrid_v_alaves_is_an_over_2_5_story_not_over_0_5_and_not_over_3_5():
    """Owner: "Madrid 2.54 GF/game and 2.35 xG, Alaves 18/18 ... Over 2.5 KEEP"."""
    ctx = _ctx(2.54, 0.90, league_o25=0.52, home="Real Madrid", away="Alaves",
               home_rows=_rows([3, 2, 3, 1, 4], [0, 1, 0, 1, 1]))
    rows = [{"fam": "Goals O/U", "key": f"18|O|{l}", "selection": f"Over {l:g} Goals", "odds": 1.3}
            for l in (1, 2, 3)]
    row, story, why = M.match_for_slip("GOALS_ONLY", ctx, rows)
    assert story == "GOALS_HIGH"
    assert "Expected goals" in why
    assert row["selection"] == "Over 2 Goals", why


def test_a_fixture_the_data_says_is_high_scoring_still_never_goes_to_over_1_5():
    ctx = _ctx(3.10, 0.80, league_o25=0.55)
    rows = [{"fam": "Goals O/U", "key": f"18|O|{l}", "selection": f"Over {l:g} Goals", "odds": 1.3}
            for l in (1, 2, 3)]
    row, _, why = M.match_for_slip("GOALS_ONLY", ctx, rows)
    # 3.10 + 0.80 = 3.90 expected: the line it clears is Over 3, never Over 1
    assert row["selection"] == "Over 3 Goals", why


def test_a_very_high_estimate_moves_up_to_the_3_5_line():
    """PSV: "model expectation is 4.4 total goals"."""
    ctx = _ctx(3.10, 1.30, league_o25=0.60, home="PSV", away="Go Ahead")
    rows = [{"fam": "Goals O/U", "key": f"18|O|{l}", "selection": f"Over {l:g} Goals", "odds": 1.3}
            for l in (1, 2, 3, 4)]
    row, _, why = M.match_for_slip("GOALS_ONLY", ctx, rows)
    assert row["selection"] == "Over 3 Goals", why


def test_psg_v_lorient_is_an_under_3_5_story():
    """Owner: "Lorient ... six straight unders ... -> Under 3.5 goals"."""
    ctx = _ctx(1.60, 0.60, league_o25=0.30, home="PSG", away="Lorient",
               home_rows=_rows([2, 1, 1, 0, 2], [0, 0, 1, 0, 0]))
    rows = [{"fam": "Goals O/U", "key": f"18|U|{l}", "selection": f"Under {l:g} Goals", "odds": 1.3}
            for l in (1, 2, 3, 4)]
    row, story, why = M.match_for_slip("GOALS_ONLY", ctx, rows)
    assert story == "GOALS_LOW"
    assert row["selection"] == "Under 3 Goals", why


def test_a_tight_fixture_is_never_expressed_as_under_1_5():
    ctx = _ctx(0.90, 0.40, league_o25=0.25)
    rows = [{"fam": "Goals O/U", "key": f"18|U|{l}", "selection": f"Under {l:g} Goals", "odds": 1.3}
            for l in (1, 2, 3)]
    row, _, why = M.match_for_slip("GOALS_ONLY", ctx, rows)
    assert row["selection"] != "Under 1 Goals", why


# ------------------------------------------------------------------ dominance stories
def test_inter_v_genoa_selects_the_clean_sheet_win_not_the_over():
    """Owner: "Inter dominant at home ... Genoa's away attack one of the weakest -> Inter Win to Nil"."""
    ctx = _ctx(2.30, 0.55, league_o25=0.50, home="Inter", away="Genoa",
               h2h=[(2, 0), (2, 0), (1, 0), (3, 1)])
    story, ev = M.story_of(ctx)
    assert story == "HOME_TO_NIL"
    assert any("Head to head" in e for e in ev)
    rows = [{"fam": "Clean Sheet / Win to Nil", "key": "77|Y", "selection": "Inter win to nil - Yes", "odds": 2.00},
            {"fam": "Goals O/U", "key": "18|O|3", "selection": "Over 3 Goals", "odds": 1.74}]
    row, why = M.match_market(story, M.central(ctx), rows, ctx)
    assert row["key"] == "77|Y", why


def test_al_hilal_away_dominance_selects_the_handicap():
    """Owner: "Al Hilal -1.0 AH KEEP (strongest Asian handicap on card)"."""
    ctx = _ctx(0.60, 2.60, league_o25=0.55, home="Al-Ettifaq", away="Al Hilal")
    story, _ = M.story_of(ctx)
    assert story == "AWAY_DOMINANT"
    rows = [{"fam": "Asian Handicap", "key": "9001|A|-1", "selection": "Al Hilal -1", "odds": 1.31},
            {"fam": "1X2", "key": "1|2", "selection": "Al Hilal to win", "odds": 1.25}]
    row, why = M.match_market(story, M.central(ctx), rows, ctx)
    assert row["key"] == "9001|A|-1", why


def test_a_dominant_side_with_a_leaky_opponent_gets_the_1x2_not_the_nil():
    # total 2.6: below the goals-story floor, so the dominance is the story
    ctx = _ctx(1.90, 0.70, league_o25=0.45, home="Zamalek", away="Africain")
    story, _ = M.story_of(ctx)
    assert story == "HOME_DOMINANT"
    rows = [{"fam": "1X2", "key": "1|1", "selection": "Zamalek to win", "odds": 1.86}]
    row, _ = M.match_market(story, M.central(ctx), rows, ctx)
    assert row["selection"] == "Zamalek to win"


# ------------------------------------------------------------------ corners
def test_stuttgart_corners_use_the_weaker_side_split_and_land_on_8_5():
    """Owner: "Stuttgart 7.2 won + 4.0 conceded (11.2); Frankfurt 4.4 + 6.0 (10.4) -> Over 8.5"."""
    ctx = _ctx(1.80, 1.30, corners={"home": [(7.2, 4.0)] * 5, "away": [(4.4, 6.0)] * 5},
               home="Stuttgart", away="Frankfurt")
    c = M.central(ctx)
    rows = [{"fam": "Corners Total", "key": f"88|O|{l}", "selection": f"Corners Over {l:g}", "odds": 1.34}
            for l in (7.5, 8.5, 9.5, 10.5)]
    row, story, why = M.match_for_slip("CORNERS_OVER", ctx, rows, c)
    assert story == "CORNERS_HIGH"
    assert "Corner data" in why
    assert abs(c["corners_mu"] - 10.8) < 0.05
    assert abs(c["corners_min"] - 10.4) < 0.05
    assert row["selection"] == "Corners Over 8.5", why


def test_a_fixture_without_corner_data_never_gets_a_corners_story():
    ctx = _ctx(1.60, 1.40, league_o25=0.50)
    ctx["long"] = {}
    story, _ = M.story_of(ctx)
    assert story != "CORNERS_HIGH"


# ------------------------------------------------------------------ verdicts
def test_verdict_keeps_the_listed_market_when_it_is_the_one_the_data_selects():
    listed = {"key": "18|O|2.5", "selection": "Over 2.5", "odds": 1.31}
    assert M.verdict(listed, dict(listed))[0] == "KEEP"


def test_verdict_modifies_when_the_data_selects_a_different_market():
    listed = {"key": "18|O|3.0", "selection": "Over 3", "odds": 1.74}
    chosen = {"key": "77|Y", "selection": "Inter Win to Nil", "odds": 2.00}
    v, why = M.verdict(listed, chosen)
    assert v == "MODIFY"
    assert "Inter Win to Nil" in why and "Over 3" in why


def test_verdict_removes_when_the_data_supports_nothing():
    listed = {"key": "18|O|3.0", "selection": "Over 3", "odds": 1.90}
    v, why = M.verdict(listed, None)
    assert v == "REMOVE" and "supports no market" in why


# ------------------------------------------------------------------ the deprecated rules
def test_the_old_line_pick_rules_are_gone_from_this_path():
    """Neither the shortest line nor the biggest price disagreement may decide the market."""
    import inspect
    # the selection functions only; explain() / the board data print our chance and the price's chance as information
    src = "".join(inspect.getsource(f) for f in (M.match_market, M._match_extra, M._pick_line, M.stories_of, M.match_for_slip))
    assert "delta_p" not in src, "the absolute-gap rule must not drive selection"
    assert "p_stats" not in src, "the highest-probability rule must not drive selection"
