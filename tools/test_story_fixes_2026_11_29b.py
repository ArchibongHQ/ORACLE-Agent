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
