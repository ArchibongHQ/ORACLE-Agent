"""D1 (owner 2026-11-30): the de-vigged price blended into the story selector's expected goals runs in SHADOW - live
picks use the unblended estimate, the blended pick is logged beside it every run, and the monitor recommends
promotion (never applies it) when the blend beats the live picks on both hit rate and return.

Run: python -m pytest tools/test_d1_price_blend_2026_11_30.py -q -p no:cacheprovider
"""
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import d1_monitor as D
from tools import hfpts_story_market as M
from tools.test_story_market_2026_11_29 import _ctx

#: price: home clear favourite, about 2.4 goals
ODDS = {"1x2": {"home": "1.60", "draw": "3.90", "away": "5.80"}, "ou15": {"over": "1.30", "under": "3.40"},
        "ou25": {"over": "2.05", "under": "1.78"}, "ou35": {"over": "3.60", "under": "1.28"}}
EVENT = {"eventId": "sr:match:1", "home": "Home", "away": "Away", "odds": ODDS, "kickoff_utc": "2099-11-30T15:00:00Z"}
T0 = datetime(2026, 11, 30, 8, 0, tzinfo=UTC)
ROWS = [{"fam": "Goals O/U", "key": "o3", "selection": "Over 3", "odds": 1.9, "p_stats": 0.5,
         "book_as": {"market_name": "Over/Under", "specifier": "total=3", "selection_desc": "Over 3"}},
        {"fam": "Goals O/U", "key": "u35", "selection": "Under 3.5", "odds": 1.5, "p_stats": 0.5,
         "book_as": {"market_name": "Over/Under", "specifier": "total=3.5", "selection_desc": "Under 3.5"}}]


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("ORACLE_D1_STORE", str(tmp_path / "store"))
    monkeypatch.delenv("ORACLE_D1_BLEND", raising=False)
    monkeypatch.setattr(M, "_BLEND_ON", None)
    return tmp_path / "store"


def _logged(store):
    return [json.loads(x) for f in store.glob("d1_picks_*.jsonl") for x in f.read_text(encoding="utf-8").splitlines()]


# ------------------------------------------------------------------ the blend
def test_price_of_reads_the_main_line_and_the_1x2():
    p = M.price_of(EVENT)
    assert p["line"] == 2.5 and 2.2 < p["total"] < 2.8          # the line nearest evens is the main line
    assert p["gd"] > 0.5 and abs(p["p_home"] + p["p_draw"] + p["p_away"] - 1) < 1e-9
    assert M.price_of({"odds": {"1x2": ODDS["1x2"]}}) is None and M.price_of({}) is None


def test_blend_moves_expected_goals_toward_the_price(store):
    ctx = _ctx(2.10, 1.90)                                       # engine: 4.0 goals, level game
    p = M.price_of(EVENT)
    off = M.central(ctx, EVENT, price_blend=False)
    on = M.central(ctx, EVENT, price_blend=True)
    assert off["mu_total"] == pytest.approx(4.0) and off["price_blend"] is None
    assert on["mu_total"] == pytest.approx((1 - M.W_PRICE) * 4.0 + M.W_PRICE * p["total"])
    assert on["gd"] == pytest.approx((1 - M.W_PRICE) * 0.2 + M.W_PRICE * p["gd"])
    assert p["total"] < on["mu_total"] < off["mu_total"] and off["gd"] < on["gd"] < p["gd"]
    assert on["p_home"] > off["p_home"]
    assert any(a.startswith("Price blend:") for a in on["adjustments"])
    assert "Price blend" in M.key_data(on, None)["Adjusted for"]


def test_blend_is_a_no_op_without_prices(store):
    ctx = _ctx(2.10, 1.90)
    for ev in (None, {"home": "Home", "away": "Away"}, dict(EVENT, odds={"1x2": ODDS["1x2"]})):
        c = M.central(ctx, ev, price_blend=True)
        assert c["mu_total"] == pytest.approx(4.0) and c["gd"] == pytest.approx(0.2) and c["price_blend"] is None
        assert not any("Price blend" in a for a in c["adjustments"])


# ------------------------------------------------------------------ shadow by default
def test_default_is_shadow_no_blend_in_live_output(store):
    assert D.blend_enabled(store) is False
    c = M.central(_ctx(2.10, 1.90), EVENT)                       # price_blend=None follows the switch: off
    assert c["price_blend"] is None and c["mu_total"] == pytest.approx(4.0) and c["price"]
    assert not any("Price blend" in a for a in c["adjustments"])
    assert "Price blend" not in str(M.key_data(c, None))


def test_apply_to_analysis_live_is_unblended_and_logs_the_blended_shadow(store):
    an = {"legs": ROWS, "chosen": None}
    M.apply_to_analysis(EVENT, an, lambda e: _ctx(1.60, 1.40), lambda l: True)
    assert an["chosen"]["key"] == "o3"                           # live: 3.0 goals unblended, Over 3
    assert "Price blend" not in str(an["chosen"].get("key_data")) and "Price blend" not in an["chosen"]["rationale"]
    assert an["chosen_blended"] is None                          # shadow: ~2.7 blended, no goals story fits
    st = D.read_state(store)
    assert st["activated_at"] and st.get("promoted") is None
    lines = _logged(store)
    assert len(lines) == 1 and lines[0]["eventId"] == "sr:match:1" and lines[0]["live"] == "unblended"
    assert lines[0]["unblended"]["key"] == "o3" and lines[0]["blended"] is None and lines[0]["differ"] is True


def test_promoted_by_env_or_state_makes_the_blend_live(store, monkeypatch):
    D.set_promoted(True, store)
    assert D.blend_enabled(store) is True
    monkeypatch.setenv("ORACLE_D1_BLEND", "off")                 # env wins over the state file
    assert D.blend_enabled(store) is False
    monkeypatch.setenv("ORACLE_D1_BLEND", "on")
    D.set_promoted(False, store)
    assert D.blend_enabled(store) is True
    an = {"legs": ROWS, "chosen": None}
    M.apply_to_analysis(EVENT, an, lambda e: _ctx(1.60, 1.40), lambda l: True)
    assert an["chosen"] is None and an["chosen_unblended"]["key"] == "o3"     # blended pick live
    line = _logged(store)[0]
    assert line["live"] == "blended" and line["unblended"]["key"] == "o3" and line["blended"] is None


def test_main_promote_and_demote(store):
    assert D.main(["--store", str(store), "--promote"]) == 0 and D.read_state(store)["promoted"] is True
    assert D.main(["--store", str(store), "--demote"]) == 0 and D.blend_enabled(store) is False


# ------------------------------------------------------------------ the monitor
def _res(tmp_path, results):
    d = tmp_path / "results"
    d.mkdir(exist_ok=True)
    with open(d / "results_2026-11-30.json", "w", encoding="utf-8", newline="") as f:
        json.dump({"results": results}, f)
    return d


def _leg(key, desc, odds):
    return {"key": key, "selection": desc, "odds": odds,
            "book_as": {"market_name": "Over/Under", "specifier": "total=2.5", "selection_desc": desc, "odds": odds}}


def _log(store, n, blended_wins, start=T0):
    """n differing fixtures: blended (shadow) = Over 2.5, unblended (live) = Under 2.5 (both @1.90). Fixtures below
    `blended_wins` end 2-1 (Over wins), the rest 1-0 (Under wins)."""
    results = []
    for i in range(n):
        ev = {"eventId": f"e{i}", "home": "H", "away": "A", "kickoff_utc": "2026-12-05T15:00:00Z"}
        D.log_pick(ev, _leg("u", "Under 2.5", 1.9), _leg("o", "Over 2.5", 1.9), store, now=start + timedelta(hours=i % 30))
        hg, ag = (2, 1) if i < blended_wins else (1, 0)
        results.append({"event_id": f"e{i}", "home_goals": hg, "away_goals": ag})
    return results


def test_shadow_better_on_both_is_validated_with_a_recommendation_not_enabled(store, tmp_path):
    rd = _res(tmp_path, _log(store, 40, blended_wins=28))
    assert D.evaluate(now=T0 + timedelta(days=1), store=store, results_dir=rd)["status"] == "collecting"
    r = D.evaluate(now=T0 + timedelta(days=2, hours=1), store=store, results_dir=rd)
    d = r["compare"]["differ"]
    assert d["blended"]["n"] == 40 and d["blended"]["hit"] == pytest.approx(0.7) and d["unblended"]["hit"] == pytest.approx(0.3)
    assert r["status"] == "shadow-validated" and D.blend_enabled(store) is False     # never auto-enabled
    rep = (store / "d1_report.md").read_text(encoding="utf-8")
    assert "Recommendation: promote" in rep and "ORACLE_D1_BLEND=on" in rep and "SHADOW" in rep


def test_shadow_worse_on_both_is_rejected_and_final(store, tmp_path):
    rd = _res(tmp_path, _log(store, 40, blended_wins=10))
    r = D.evaluate(now=T0 + timedelta(days=2, hours=1), store=store, results_dir=rd)
    st = D.read_state(store)
    assert r["status"] == "shadow-rejected" and st["decided_at"] and st["reason"] and D.blend_enabled(store) is False
    assert "leave the blend off" in (store / "d1_report.md").read_text(encoding="utf-8")
    rd2 = _res(tmp_path, _log(store, 40, blended_wins=40))
    assert D.evaluate(now=T0 + timedelta(days=3), store=store, results_dir=rd2)["status"] == "shadow-rejected"


def test_shadow_mixed_when_one_measure_better(store, tmp_path):
    # blended Over 2.5 @3.0 v live Under 2.5 @1.2: blended hits 40% (worse) but returns +20% (better)
    results = []
    for i in range(40):
        ev = {"eventId": f"m{i}", "home": "H", "away": "A", "kickoff_utc": "2026-12-05T15:00:00Z"}
        D.log_pick(ev, _leg("u", "Under 2.5", 1.2), _leg("o", "Over 2.5", 3.0), store, now=T0)
        results.append({"event_id": f"m{i}", "home_goals": 2 if i < 16 else 1, "away_goals": 1 if i < 16 else 0})
    r = D.evaluate(now=T0 + timedelta(days=2, hours=1), store=store, results_dir=_res(tmp_path, results))
    assert r["status"] == "mixed"


def test_monitor_insufficient_then_hands_to_owner_at_14_days(store, tmp_path):
    rd = _res(tmp_path, _log(store, 12, blended_wins=0))
    r = D.evaluate(now=T0 + timedelta(days=3), store=store, results_dir=rd)
    assert r["status"] == "insufficient"
    r = D.evaluate(now=T0 + timedelta(days=15), store=store, results_dir=rd)
    assert r["status"] == "insufficient-14d" and D.blend_enabled(store) is False


def test_identical_picks_count_overall_not_as_differing(store, tmp_path):
    ev = {"eventId": "s1", "home": "H", "away": "A"}
    D.log_pick(ev, _leg("o", "Over 2.5", 1.9), _leg("o", "Over 2.5", 1.9), store, now=T0)
    rd = _res(tmp_path, [{"event_id": "s1", "home_goals": 3, "away_goals": 0}])
    r = D.evaluate(now=T0 + timedelta(hours=5), store=store, results_dir=rd)
    assert r["compare"]["differ"]["blended"]["n"] == 0 and r["compare"]["overall"]["blended"]["n"] == 1


def test_a_kicked_off_fixture_is_not_logged(store):
    ev = {"eventId": "old", "home": "H", "away": "A", "kickoff_utc": "2026-11-29T15:00:00Z"}
    D.log_pick(ev, _leg("u", "Under 2.5", 1.9), _leg("o", "Over 2.5", 1.9), store, now=T0)
    assert not list(store.glob("d1_picks_*.jsonl")) if store.exists() else True
    assert not D.read_state(store).get("activated_at")


def test_missing_or_broken_state_means_shadow(store):
    assert D.blend_enabled(store) is False
    store.mkdir(parents=True, exist_ok=True)
    (store / "d1_state.json").write_text("{not json", encoding="utf-8")
    assert D.blend_enabled(store) is False
    (store / "d1_state.json").write_text('{"enabled": true}', encoding="utf-8")   # the #281 key no longer promotes
    assert D.blend_enabled(store) is False
