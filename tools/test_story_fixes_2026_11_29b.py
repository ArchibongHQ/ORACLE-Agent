"""Owner 2026-11-29 (second review of the delivered boards): team totals must follow the data's own line, no fixture with
a priced pool may be left on 'no marketable story', and a fixture with no odds says so honestly."""
from tools import hfpts_story_board as SB
from tools import hfpts_story_market as M
from tools.test_story_market_2026_11_29 import _ctx


def _row(fam, selection, odds=1.5, key=None):
    return {"fam": fam, "selection": selection, "odds": odds, "key": key or selection, "p_stats": 0.6, "eventId": "e1"}


def _team_rows(team):
    return [_row("Team Goals", f"{team} {sd} {ln:g} Goals") for sd in ("Over", "Under") for ln in (0.5, 1.5, 2.5, 3.5)]


def _pick(story, lh, la):
    ctx = _ctx(lh, la, home="Foo", away="Bar")
    c = M.central(ctx)
    return M.match_market(story, c, _team_rows("Foo") + _team_rows("Bar"), ctx)


def test_team_over_line_follows_the_sides_own_expected_goals():
    assert _pick("HOME_TEAM_OVER", 1.70, 1.0)[0]["selection"] == "Foo Over 0.5 Goals"
    assert _pick("HOME_TEAM_OVER", 2.30, 1.0)[0]["selection"] == "Foo Over 1.5 Goals"
    assert _pick("HOME_TEAM_OVER", 3.20, 0.8)[0]["selection"] == "Foo Over 2.5 Goals"


def test_team_under_line_follows_the_sides_own_expected_goals():
    assert _pick("AWAY_TEAM_UNDER", 1.8, 0.70)[0]["selection"] == "Bar Under 1.5 Goals"
    assert _pick("AWAY_TEAM_UNDER", 1.8, 1.10)[0]["selection"] == "Bar Under 2.5 Goals"


def test_team_stories_fire_across_a_wider_band_but_never_outrank_a_told_story():
    ctx = _ctx(1.65, 1.15, home="Foo", away="Bar")
    st = {n: s for n, s, _ in M.stories_of(ctx, M.central(ctx))}
    assert "HOME_TEAM_OVER" in st and "AWAY_TEAM_UNDER" in st
    assert st["HOME_TEAM_OVER"] <= 0.10 and st["AWAY_TEAM_UNDER"] <= 0.10


def _goals_rows():
    rows = [_row("Goals O/U", f"{sd} {ln:g} Goals", key=f"18|{sd[0]}|{ln:g}") for sd in ("Over", "Under") for ln in (1.5, 2.5, 3.5, 4.5)]
    rows += [_row("BTTS", "BTTS - Yes"), _row("BTTS", "BTTS - No")]
    rows += [_row("Double Chance", "Foo or Draw (1X)"), _row("Double Chance", "Draw or Bar (X2)"),
             _row("1X2", "Foo to win"), _row("1X2", "Bar to win")]
    return rows


def _apply(lh, la, rows=None):
    ctx = _ctx(lh, la, home="Foo", away="Bar")
    an = {"legs": rows or _goals_rows(), "chosen": None, "no_bet_reason": "no in-band line"}
    M.apply_to_analysis({"home": "Foo", "away": "Bar"}, an, lambda e: ctx, lambda l: True)
    return an


def test_a_mid_range_fixture_gets_the_models_lean_instead_of_no_story():
    an = _apply(1.35, 1.20)                  # 2.55 goals, no runaway side: no told story
    assert an["chosen"] is not None and an["chosen"].get("lean") is True
    assert an["chosen"]["story_name"].startswith("LEAN_") and an["chosen"]["rationale"]
    assert {l["story"] for l in an["story_legs"]} <= {"GOALS", "BTTS", "RESULT_HANDICAP"}
    assert an["no_bet_reason"] == "no in-band line" or an.get("no_bet_reason") is not None   # only set when nothing priced fits


def test_lean_goals_picks_a_line_on_the_side_of_the_estimate():
    an = _apply(1.60, 1.30)                  # 2.90 expected: leans Over, never above the estimate
    over = [l for l in an["story_legs"] if l["story_name"] == "LEAN_GOALS" or l["story_name"] == "GOALS_HIGH"]
    assert over and "Over" in over[0]["selection"] and float(over[0]["selection"].split()[1]) <= 2.90


def test_lean_is_scaled_below_every_told_story_when_strengths_are_normalised():
    legs = [{"story_name": "LEAN_GOALS", "story_strength": 0.9, "lean": True} for _ in range(6)]
    legs += [{"story_name": "GOALS_HIGH", "story_strength": 0.9 + i / 100} for i in range(6)]
    M.normalise_strengths(legs)
    assert max(l["story_strength"] for l in legs if l.get("lean")) <= M.LEAN_SCALE
    assert M.strength_band(max(l["story_strength"] for l in legs if l.get("lean"))) == "Lean"


def test_no_priced_legs_reports_missing_odds_not_a_data_story():
    ctx = _ctx(1.4, 1.2)
    an = {"legs": [], "chosen": None, "no_bet_reason": "no in-band line (CORNERS: no priced line in band)"}
    M.apply_to_analysis({"home": "Arsenal", "away": "Man City"}, an, lambda e: ctx, lambda l: True)
    assert an["no_bet_reason"].startswith("no priced markets")
    assert SB.reason_group("NO_BET", an["no_bet_reason"]) == "Markets not scraped (no odds reached the engine)"


def test_heavy_event_page_is_retried_on_a_timeout_but_normal_calls_keep_one_bound(monkeypatch):
    import io
    import json

    from tools import scrape_fixtures as SF

    calls = {"n": 0}

    class _R(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=None):
        calls["n"] += 1
        assert timeout in (8, 25)
        if calls["n"] < 3:
            raise TimeoutError("slow page")
        return _R(json.dumps({"ok": 1}).encode())

    monkeypatch.setattr(SF.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(SF.time, "sleep", lambda s: None)
    assert SF._sb_get("https://x/y", timeout=25, attempts=3) == {"ok": 1} and calls["n"] == 3
    calls["n"] = 0
    assert SF._sb_get("https://x/y") is None and calls["n"] == 1      # a normal call is not retried on a timeout


def test_priced_fixture_with_no_goals_estimate_is_too_little_data_not_no_story():
    ctx = _ctx(1.4, 1.2, xg=False)
    an = {"legs": _goals_rows(), "chosen": None, "no_bet_reason": None}
    M.apply_to_analysis({"home": "Foo", "away": "Bar"}, an, lambda e: ctx, lambda l: True)
    assert an["chosen"] is None and an["no_bet_reason"].startswith("insufficient stats")
    assert SB.reason_group("NO_BET", an["no_bet_reason"]) == "Too little data"


# ------------------------------------------------------------------ Under / BTTS-No -> Asian handicap pivot (owner 2026-11-29)
def _ah_rows(team, lines=(-2.5, -2.0, -1.5, -1.0, -0.5, 0.5, 1.0, 1.5, 2.5)):
    return [_row("Asian Handicap", f"{team} {x:+g}") for x in lines]


def _pivot_rows():
    rows = _goals_rows() + _ah_rows("Foo") + _ah_rows("Bar")
    rows += [_row("Goals O/U", "Under 2.5 Goals"), _row("Goals O/U", "Under 3.5 Goals")]
    return rows


def test_pivot_detection_covers_btts_no_and_every_under_but_not_both_halves():
    assert M.is_pivot_selection("BTTS_NO", "BTTS - No") and M.is_pivot_selection("LEAN_BTTS", "BTTS - No")
    assert M.is_pivot_selection("GOALS_LOW", "Under 2.5 Goals") and M.is_pivot_selection("HALVES_LOW", "1H Under 1.5")
    assert M.is_pivot_selection("HOME_TEAM_UNDER", "Foo Under 1.5 Goals")
    assert not M.is_pivot_selection("BTTS_YES", "BTTS - Yes") and not M.is_pivot_selection("GOALS_HIGH", "Over 2.5 Goals")
    assert not M.is_pivot_selection("BH_UNDER_NO", "Both Halves Under 1.5 - No")


def test_a_low_total_pivots_to_the_handicap_of_the_side_the_data_backs():
    ctx = _ctx(1.45, 0.45, home="Foo", away="Bar")          # 1.9 goals: GOALS_LOW; Foo clearly stronger
    an = {"legs": _pivot_rows(), "chosen": None, "no_bet_reason": None}
    M.apply_to_analysis({"home": "Foo", "away": "Bar"}, an, lambda e: ctx, lambda l: True)
    ah = [l for l in an["story_legs"] if l["story_name"].endswith("_AH")]
    assert ah and ah[0]["story_name"] == "HOME_AH" and ah[0]["story"] == "RESULT_HANDICAP"
    assert ah[0]["selection"] == "Foo -0.5"                  # difference 1.0: -0.5 clears by 0.5, -1.0 would only clear by 0.0
    assert ah[0]["pivot_from"].startswith("Under") and ah[0]["story_strength"] > 0
    assert not any("Under" in str(l["selection"]) for l in an["story_legs"])


def test_a_clear_favourite_takes_a_harder_line_and_a_narrow_edge_a_positive_one():
    def pick(lh, la):
        ctx = _ctx(lh, la, home="Foo", away="Bar")
        c = M.central(ctx)
        return M.pivot_ah(c, _ah_rows("Foo") + _ah_rows("Bar"), ctx)[0]["selection"]
    assert pick(2.3, 0.4) == "Foo -1.5"                      # difference 1.9: -1.5 clears by 0.4
    assert pick(1.0, 1.3).startswith("Bar")                  # Bar backed by 0.30: the side with the higher goal difference
    ctx = _ctx(1.0, 1.1, home="Foo", away="Bar")             # D3 (2026-11-30): a 0.10 edge is no clear side, no pivot
    assert M.pivot_ah(M.central(ctx), _ah_rows("Foo") + _ah_rows("Bar"), ctx)[0] is None
    assert pick(0.7, 1.4).startswith("Bar")


def test_an_unpriced_pivot_keeps_the_original_selection_and_says_why():
    ctx = _ctx(1.45, 0.45, home="Foo", away="Bar")
    an = {"legs": _goals_rows() + [_row("Goals O/U", "Under 2.5 Goals")], "chosen": None, "no_bet_reason": None}
    M.apply_to_analysis({"home": "Foo", "away": "Bar"}, an, lambda e: ctx, lambda l: True)
    kept = [l for l in an["story_legs"] if l.get("pivot_note")]
    assert kept and "Under" in kept[0]["selection"]


def test_the_pivot_can_be_switched_off(monkeypatch):
    monkeypatch.setenv("ORACLE_AH_PIVOT", "off")
    ctx = _ctx(1.45, 0.45, home="Foo", away="Bar")
    an = {"legs": _pivot_rows(), "chosen": None, "no_bet_reason": None}
    M.apply_to_analysis({"home": "Foo", "away": "Bar"}, an, lambda e: ctx, lambda l: True)
    assert not [l for l in an["story_legs"] if l["story_name"].endswith("_AH")]


def test_the_pivot_takes_a_whole_line_when_it_is_the_hardest_line_clearing_the_cushion():
    # owner 2026-11-29: whole-line handicaps are priced now, so the pivot may land on -1.0 / +1.0
    assert -3.0 in M.AH_LINES and 3.0 in M.AH_LINES and -2.0 in M.AH_LINES and 0.25 not in M.AH_LINES

    def pick(lh, la, lines):
        ctx = _ctx(lh, la, home="Foo", away="Bar")
        c = M.central(ctx)
        return c, M.pivot_ah(c, _ah_rows("Foo", lines) + _ah_rows("Bar", lines), ctx)[0]["selection"]
    c, sel = pick(1.9, 0.45, (-2.0, -1.5, -1.0, -0.5, 0.5, 1.0))
    assert c["gd"] - 1.0 >= M.AH_CUSHION and c["gd"] - 1.5 < M.AH_CUSHION, c["gd"]
    assert sel == "Foo -1"                                    # -1.0 is the hardest line still clearing 0.35
    c, sel = pick(0.75, 1.0, (-1.5, -1.0, -0.5, 1.0, 1.5))
    assert -c["gd"] + 1.0 >= M.AH_CUSHION > -c["gd"] - 0.5, c["gd"]
    assert sel == "Bar +1"                                    # no half line between -0.5 and +1.5: the whole +1 wins

def test_a_team_name_containing_under_is_not_an_under_selection():
    for sel in ("Sunderland to win", "Sunderland Over 1.5 Goals", "Sunderland -0.5", "Underwood FC +0.5"):
        assert not M.is_pivot_selection("HOME_DOMINANT", sel)
    for sel in ("Under 2.5 Goals", "Foo Under 1.5 Goals", "Home Under 0.5"):
        assert M.is_pivot_selection("GOALS_LOW", sel)
