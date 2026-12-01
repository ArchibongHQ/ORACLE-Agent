"""HTML 2 board (owner 2026-11-29): data builder, ranking by data conviction, renderer."""
import json

from tools import hfpts_story_board as SB
from tools import render_story_board as R


def _leg(key, story="GOALS_HIGH", fam="GOALS", pct=0.9, p=0.6, tier=0, sel="Over 2.5 Goals", odds=1.6):
    return {"key": key, "story": fam, "story_name": story, "story_label": "High-scoring game", "story_strength": pct,
            "story_strength_raw": 1.2, "p_stats": p, "p_fair": 0.55, "odds": odds, "data_tier": tier, "selection": sel,
            "book_as": {"market_name": "Over/Under", "selection_desc": "Over 2.5", "specifier": "total=2.5"},
            "rationale": f"Plain English about {key}.", "key_data": {"Expected goals": "1.5 + 1.2 = 2.7"},
            "caveats": ["2 Foo player(s) listed out"]}


def _data():
    ev = [{"eventId": f"e{i}", "home": f"H{i}", "away": f"A{i}", "league": "Premier League",
           "kickoff_utc": "2026-11-29T12:00:00Z"} for i in range(5)]
    an = {
        "e0": {"chosen": _leg("18|O|2.5", pct=0.50), "story_legs": []},
        "e1": {"chosen": _leg("18|O|3", pct=0.95), "story_legs": []},
        "e2": {"chosen": _leg("29|Yes", "BTTS_YES", "BTTS", pct=0.70, sel="BTTS - Yes"), "story_legs": []},
        "e3": {"chosen": None, "no_bet_reason": "story: the combined data tells no marketable story on this fixture"},
        "e4": {"chosen": None, "no_bet_reason": "insufficient stats"},
    }
    an["e1"]["story_legs"] = [an["e1"]["chosen"], _leg("29|Yes", "BTTS_YES", "BTTS", sel="BTTS - Yes")]
    status = {"e3": ("NO_BET", None, ""), "e4": ("NO_BET", None, "")}
    slips = {"STATS_BEST": [{"eventId": "e1", "sfpt": {"key": "18|O|3"}}, {"eventId": "e2", "sfpt": {"key": "29|Yes"}}],
             "STATS_GOALS": [{"eventId": "e0", "sfpt": {"key": "18|O|2.5"}}]}    # a pick must sit in a slip to count (2026-12-01)
    return ev, an, status, slips


def test_board_ranks_by_conviction_and_numbers_each_family():
    b = SB.build("2026-11-29", "2026-11-29T11:00:00Z", *_data(), "m1")
    fam = {f["family"]: f for f in b["families"]}
    goals = fam["GOALS"]["fixtures"]
    assert [x["eventId"] for x in goals] == ["e1", "e0"]                 # 0.95 before 0.50
    assert [x["rank_family"] for x in goals] == [1, 2]
    assert b["counts"]["selected"] == 3 and b["counts"]["no_selection"] == 2 and b["rank_rule"] == "data conviction"
    assert b["counts"]["by_family"] == {"Goals": 2, "Both teams to score": 1}


def test_top_40_follows_the_stats_best_slip_order_and_tags_slips():
    b = SB.build("2026-11-29", "2026-11-29T11:00:00Z", *_data(), "m1")
    assert [t["eventId"] for t in b["top"]] == ["e1", "e2"] and [t["top_rank"] for t in b["top"]] == [1, 2]
    assert "STATS_BEST" in b["top"][0]["slips"]


def test_runner_up_is_the_next_story_and_band_follows_the_percentile():
    b = SB.build("2026-11-29", "2026-11-29T11:00:00Z", *_data(), "m1")
    e1 = next(t for t in b["top"] if t["eventId"] == "e1")
    assert e1["runner_up"]["selection"] == "BTTS - Yes" and e1["band"] == "Strong"
    e0 = next(f for f in b["families"][0]["fixtures"] if f["eventId"] == "e0")
    assert e0["band"] == "Medium"


def test_no_selection_fixtures_carry_a_reason_group():
    b = SB.build("2026-11-29", "2026-11-29T11:00:00Z", *_data(), "m1")
    groups = {n["eventId"]: n["group"] for n in b["no_selection"]}
    assert groups == {"e3": "No marketable story in the combined data", "e4": "Too little data"}


def test_render_has_sections_kickoff_in_wat_and_escapes_html():
    ev, an, status, slips = _data()
    an["e1"]["chosen"]["rationale"] = "<script>alert(1)</script> plain"
    b = SB.build("2026-11-29", "2026-11-29T11:00:00Z", ev, an, status, slips, "m1")
    page = R.render(b)
    assert "<script>" not in page and "&lt;script&gt;" in page
    assert "Top 40" in page and "Sun 29 Nov 13:00 WAT (12:00 UTC)" in page and "No selection (2)" in page
    assert "id='f-GOALS'" in page and "Strong" in page and "Price check" in page


def test_empty_board_renders_nothing(tmp_path):
    p = tmp_path / "b.json"
    p.write_text(json.dumps({"counts": {"selected": 0}}), encoding="utf-8")
    assert R.main(["--board", str(p), "--out", str(tmp_path / "o.html")]) == 2
    assert not (tmp_path / "o.html").exists()


def test_cli_writes_the_html(tmp_path):
    b = SB.build("2026-11-29", "2026-11-29T11:00:00Z", *_data(), "m1")
    p = tmp_path / "b.json"
    p.write_text(json.dumps(b), encoding="utf-8")
    assert R.main(["--board", str(p), "--out", str(tmp_path / "o.html")]) == 0
    assert "ORACLE Board 2" in (tmp_path / "o.html").read_text(encoding="utf-8")
