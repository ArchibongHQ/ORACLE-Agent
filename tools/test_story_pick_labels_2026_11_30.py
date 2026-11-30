"""Owner 2026-11-30: a story-selector pick must not be labelled "PRICE ONLY, no evidence" or "negative value at
these odds". The story selector is the selector; only the data-integrity guards apply to its picks."""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "packages" / "runtime" / "scripts"))
sys.path.insert(0, str(REPO))

import render_directive as rd  # noqa: E402
from tools import hfpts_selection_engine as H  # noqa: E402


def _leg(**kw):
    r = {"eventId": "e1", "odds": 1.4, "p_mkt": 0.7, "p_stats": 0.65, "p_comb": 0.65, "p_win": 0.65, "push": 0.0,
         "ev": -0.09, "ko": "2026-11-30T16:00:00Z", "key": "k1", "fam": "dnb", "selection": "Foo Draw No Bet",
         "book_as": {"market_name": "Draw No Bet", "specifier": "", "selection_desc": "Home"},
         "home": "Foo", "away": "Bar", "league": "L"}
    r.update(kw)
    return r


def _stub(monkeypatch):
    monkeypatch.setattr(H, "market_names", lambda r: ("Draw No Bet", "Home", "Draw No Bet Home"))
    monkeypatch.setattr(H, "market_ids", lambda r: ("dnb_h", "dnb"))
    monkeypatch.setattr(H, "blocks_of", lambda r: ({}, [], [], []))
    monkeypatch.setattr(H, "sfpt_obj", lambda r: {})


STORY = dict(story_name="HOME_DNB", story_label="Home favourite, draw covered", story_strength=0.9,
             evidence_lines=["Foo win chance 55%"])


def test_story_leg_is_tier_story_and_not_value_gated(monkeypatch):
    _stub(monkeypatch)
    p = H.pick_of(_leg(**STORY))
    assert p["tier"] == "STORY" and p["ev_gate_applies"] is False
    assert p["story"]["band"] == "Strong" and p["story"]["label"] == "Home favourite, draw covered"
    leg = H.leg_of(_leg(**STORY))
    assert leg["tier"] == "STORY" and leg["ev_gate_applies"] is False


def test_non_story_leg_keeps_its_honest_price_only_tier(monkeypatch):
    _stub(monkeypatch)
    p = H.pick_of(_leg())
    assert p["tier"] == "PRICE_ONLY" and "story" not in p and "ev_gate_applies" not in p


def test_renderer_story_pick_has_no_price_only_or_negative_value_label(monkeypatch):
    _stub(monkeypatch)
    p = H.pick_of(_leg(**STORY))
    p.update(ev_pick=-0.09, fair=0.7, p=0.65, edge=-0.05)
    assert "PRICE ONLY" not in rd._tier_chip(p["tier"]) and "STORY" in rd._tier_chip(p["tier"])
    assert rd._neg_badge(p, 0.0) == ""
    reason = rd._plain_reason(p)
    assert "story selector" in reason and "No evidence source" not in reason
    assert rd._flag_text(p) == "story: Strong" and rd._flag_kind(p) == "good"


def test_renderer_price_only_leg_unchanged(monkeypatch):
    _stub(monkeypatch)
    p = H.pick_of(_leg())
    p.update(ev_pick=-0.09, fair=0.7, p=0.65, edge=-0.05)
    assert "PRICE ONLY, no evidence" in rd._tier_chip(p["tier"])
    assert "negative value" in rd._neg_badge(p, 0.0)
    assert rd._flag_text(p) == "not measured"


def test_story_slip_descriptions_name_the_story_ranking():
    from tools import hfpts_engine_v6 as E
    for k in ("STATS_BEST", "MORNING_KO", "EVENING_KO", "STATS_GOALS", "STATS_BTTS"):
        d = E.DESC_STORY[k]
        assert "story conviction" in d and "stats chance" not in d and "edge" not in d
    assert "1.19" in E.DESC_STORY["STATS_BEST"] and "1.26" not in E.DESC_STORY["STATS_BEST"]
