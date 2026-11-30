"""D6 (owner 2026-11-30): cards / congestion / injuries are logged in SHADOW with their would-be effect on the live
pick; a factor changes the pick only when its ORACLE_D6_* switch is on (default off).

Run: python -m pytest tools/test_d6_monitor.py -q --basetemp=.tmp/pt-d6
"""
import gzip
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import d6_monitor as D
from tools import hfpts_story_market as M
from tools.test_story_market_2026_11_29 import _ctx

T0 = datetime(2026, 11, 30, 8, 0, tzinfo=UTC)
ODDS = {"ou25": {"over": "2.05", "under": "1.78"}}
OVER25 = {"key": "18|O|2.5", "selection": "Over 2.5 Goals", "odds": 1.9, "story_name": "GOALS_HIGH",
          "book_as": {"market_name": "Over/Under", "specifier": "total=2.5", "selection_desc": "Over 2.5"}}
HOME_WIN = {"key": "1|1", "selection": "Home to win", "odds": 1.8, "story_name": "HOME_DOMINANT",
            "book_as": {"market_name": "1X2", "specifier": "", "selection_desc": "Home"}}


def _ev(**kw):
    e = {"eventId": "sr:match:9", "home": "Home", "away": "Away", "kickoff_utc": "2099-01-01T15:00:00Z",
         "odds": ODDS, "stats": {}}
    e.update(kw)
    return e


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("ORACLE_D6_STORE", str(tmp_path / "store"))
    for k in D.SWITCH.values():
        monkeypatch.delenv(k, raising=False)
    return tmp_path / "store"


# ------------------------------------------------------------------ flag rules
def test_cards_flag_boundaries():
    assert D.cards_flag(5.75, 5.0, 1.0)[0] is True             # exactly 1.15 x league
    assert D.cards_flag(5.70, 5.0, 1.0)[0] is False
    assert D.cards_flag(None, None, 1.15)[0] is True             # referee alone
    assert D.cards_flag(None, None, 1.14)[0] is False
    assert D.cards_flag(9.0, None, None)[0] is False             # no league average, no referee: no flag


def test_congestion_flag_rules():
    cg = lambda h, a: _ev(stats={"congestion": {"home": h, "away": a}})
    assert D.congestion_sides(cg({"rotation_risk": True}, {"rotation_risk": False})) == {"home": "rotation risk"}
    assert "away" in D.congestion_sides(cg({"rest_days": 4.0}, {"rest_days": 3.0}))
    assert D.congestion_sides(cg({"rest_days": 4.0}, {"rest_days": 3.5})) == {}
    assert "home" in D.congestion_sides(cg({"note": "Congested schedule"}, {}))
    assert D.congestion_sides(_ev()) == {}


def test_injury_flag_rules():
    out = lambda n: {"players": [{"name": f"P{i}", "type": "out"} for i in range(n)] + [{"name": "D", "type": "doubtful"}]}
    s = D.injury_sides(_ev(liveInjuries={"home": out(2), "away": out(1)}))
    assert set(s) == {"home"} and s["home"]["out"] == 2 and s["home"]["key"] == 2   # no starter data: listed out count
    s = D.injury_sides(_ev(stats={"availability": {"home": {"missing_usual_starters": 0},
                                                   "away": {"missing_usual_starters": 1}}}))
    assert set(s) == {"away"} and s["away"]["key"] == 1          # one key starter out is enough


# ------------------------------------------------------------------ would-be rules
def test_adjusted_mu_per_factor():
    assert D.adjusted_mu("cards", 2.0, 1.0, {"flagged": True}) == pytest.approx((1.9, 0.95))
    assert D.adjusted_mu("congestion", 2.0, 1.0, {"flagged": True, "sides": {"away": "x"}}) == pytest.approx((2.0, 0.9))
    inj = {"flagged": True, "sides": {"home": {"key": 1}, "away": {"key": 4}}}
    assert D.adjusted_mu("injuries", 2.0, 1.0, inj) == pytest.approx((1.8, 0.75))   # 0.10 each, cap 0.25
    assert D.adjusted_mu("injuries", 2.0, 1.0, {"flagged": False}) == (2.0, 1.0)


def test_p_win_matches_poisson():
    p = D.p_win(OVER25["book_as"], 1.9, 1.5, 1.5)
    assert p == pytest.approx(1 - sum(__import__("math").exp(-3) * 3 ** k / __import__("math").factorial(k)
                                      for k in range(3)), abs=1e-4)
    assert D.p_win({"market_name": "Corners - Over/Under", "specifier": "total=9.5", "selection_desc": "Over 9.5"},
                   1.9, 1.5, 1.5) is None


def test_would_be_flip_drop_same():
    wb = D.would_be(dict(OVER25), 1.5, 1.4, 1.5 * 0.75, 1.4 * 0.75, event=_ev())
    assert wb["action"] == "flip" and wb["pick"]["key"] == "18|U|2.5" and wb["pick"]["odds"] == 1.78
    assert wb["p_after"] <= wb["p_before"] - D.CHANGE_PTS
    wb = D.would_be(dict(HOME_WIN), 1.6, 1.0, 1.6 * 0.75, 1.0, event=_ev())
    assert wb["action"] == "drop" and wb["pick"] is None
    assert D.would_be(dict(OVER25), 1.5, 1.4, 1.5 * 0.99, 1.4, event=_ev())["action"] == "same"
    assert D.would_be(dict(OVER25), 1.5, 1.4, 1.5, 1.4)["action"] == "same"


# ------------------------------------------------------------------ live hook: shadow, fail-open, switches
def _an():
    rows = [dict(OVER25, fam="Goals O/U"), {"key": "18|U|2.5", "fam": "Goals O/U", "selection": "Under 2.5 Goals",
            "odds": 1.75, "book_as": {"market_name": "Over/Under", "specifier": "total=2.5", "selection_desc": "Under 2.5"}}]
    return {"legs": rows, "chosen": None}


INJ_EVENT = _ev(liveInjuries={"home": {"players": [{"name": f"P{i}", "type": "out"} for i in range(3)]},
                              "away": {"players": [{"name": f"Q{i}", "type": "out"} for i in range(3)]}})


def test_live_pick_unchanged_and_logged_by_default(store):
    an = _an()
    M.apply_to_analysis(INJ_EVENT, an, lambda e: _ctx(2.0, 1.6), lambda l: True)
    assert an["chosen"]["key"] == "18|O|2.5"                     # live pick: Over, D6 off
    lines = [json.loads(x) for f in store.glob("d6_log_*.jsonl") for x in f.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 1 and lines[0]["live"]["key"] == "18|O|2.5"
    inj = lines[0]["factors"]["injuries"]
    assert inj["flagged"] and inj["would"]["action"] == "flip" and inj["would"]["pick"]["key"] == "18|U|2.5"
    assert "applied" not in lines[0]


def test_switch_on_applies_the_would_be_pick(store, monkeypatch):
    monkeypatch.setenv("ORACLE_D6_INJURIES", "on")
    an = _an()
    M.apply_to_analysis(INJ_EVENT, an, lambda e: _ctx(2.0, 1.6), lambda l: True)
    assert an["chosen"]["key"] == "18|U|2.5" and an["chosen"]["d6_from"] == "Over 2.5 Goals"
    assert "D6 (ORACLE_D6_INJURIES)" in an["chosen"]["rationale"]
    monkeypatch.setenv("ORACLE_D6_INJURIES", "off")
    an = _an()
    M.apply_to_analysis(INJ_EVENT, an, lambda e: _ctx(2.0, 1.6), lambda l: True)
    assert an["chosen"]["key"] == "18|O|2.5"


def test_switches_default_off():
    assert not any(D.switch_on(f) for f in D.FACTORS)


def test_hook_failure_never_blocks_the_board(store, monkeypatch, capsys):
    def boom(*a, **k):
        raise RuntimeError("monitor broke")
    monkeypatch.setattr(D, "on_fixture", boom)
    an = _an()
    M.apply_to_analysis(INJ_EVENT, an, lambda e: _ctx(2.0, 1.6), lambda l: True)
    assert an["chosen"]["key"] == "18|O|2.5"
    assert "[d6-monitor] warn" in capsys.readouterr().err


def test_kicked_off_fixture_is_not_logged(store):
    an = _an()
    M.apply_to_analysis(dict(INJ_EVENT, kickoff_utc="2020-01-01T15:00:00Z"), an, lambda e: _ctx(2.0, 1.6),
                        lambda l: True)
    assert not list(store.glob("d6_log_*.jsonl")) if store.exists() else True


# ------------------------------------------------------------------ backfill
def test_backfill_from_board_sidecar_and_method(tmp_path, store):
    root = tmp_path / "data"
    (root / "oracle_engine").mkdir(parents=True)
    (root / "fixtures" / "archive").mkdir(parents=True)
    entry = {"eventId": "sr:match:9", "home": "Home", "away": "Away", "league": "L",
             "kickoff_utc": "2026-11-29T15:00:00Z", "market": "Over/Under", "selection": "Over 2.5 Goals",
             "odds": 1.9, "key": "18|O|2.5", "story": "GOALS_HIGH", "key_data": {"Expected goals": "1.50 + 1.40 = 2.90"}}
    board = {"date": "2026-11-29", "generated_at": "2026-11-29T14:35:54Z",
             "families": [{"family": "GOALS", "fixtures": [entry]}]}
    (root / "oracle_engine" / "story_board_2026-11-29.json").write_text(json.dumps(board), encoding="utf-8")
    (root / "oracle_engine" / "method_2026-11-29.json").write_text(
        json.dumps({"records": [{"eventId": "sr:match:9", "candidates": [dict(OVER25)]}]}), encoding="utf-8")
    with gzip.open(root / "fixtures" / "archive" / "sportybet_2026-11-29.json.gz", "wt", encoding="utf-8") as f:
        json.dump({"events": [dict(INJ_EVENT, kickoff_utc="2026-11-29T15:00:00Z")]}, f)
    r = D.backfill(["2026-11-29", "2026-11-28"], root, store)
    assert r["2026-11-29"]["fixtures"] == 1 and r["2026-11-29"]["flagged"]["injuries"] == 1
    assert r["2026-11-29"]["changed"]["injuries"] == 1 and r["2026-11-28"]["fixtures"] == 0
    row = next(iter(D.load_log(store).values()))
    assert row["source"] == "backfill" and row["date"] == "2026-11-29" and row["mu_total"] == pytest.approx(2.9)
    assert row["live"]["book_as"]["selection_desc"] == "Over 2.5"


# ------------------------------------------------------------------ grading and verdicts
def _cmp(fh, uh, n=30, differ=1, lr=-0.5, wr=0.0):
    a = lambda n_, h: {"n": n_, "hit": h, "roi": 0.0}
    return {"flagged": a(n, fh), "unflagged": a(100, uh), "differ_n": differ, "live_differ": {"n": differ, "hit": 0, "roi": lr},
            "would_differ": {"n": differ, "hit": None, "roi": wr, "dropped": differ}}


ALL = set(D.REQUIRED_DATES)


def test_verdict_boundaries():
    assert D.decide(_cmp(0.50, 0.60), {"2026-11-29", "2026-11-30"})[0] == "insufficient"
    assert D.decide(_cmp(0.50, 0.60, n=29), ALL)[0] == "insufficient"
    assert D.decide(_cmp(0.55, 0.60), ALL)[0] == "shows-effect"           # exactly 5 points
    assert D.decide(_cmp(0.551, 0.60), ALL)[0] == "no-effect"
    assert D.decide(_cmp(0.50, 0.60, lr=0.1, wr=0.0), ALL)[0] == "no-effect"   # would-be worse
    assert D.decide(_cmp(0.50, 0.60, differ=0), ALL)[0] == "no-effect"         # rule changes nothing


def test_evaluate_grades_and_writes_report(tmp_path, store):
    rows = []
    for i, d in enumerate(D.REQUIRED_DATES):
        ev = dict(INJ_EVENT, eventId=f"sr:match:{i}")
        rows.append(D.record(ev, 1.5, 1.4, {}, dict(OVER25), date=d, source="backfill", now=T0))
    D.append(rows, store)
    rd = tmp_path / "results"
    rd.mkdir()
    res = [{"event_id": f"sr:match:{i}", "home_goals": 1, "away_goals": 0} for i in range(3)]
    (rd / "results_2026-11-29.json").write_text(json.dumps({"results": res}), encoding="utf-8")
    out = D.evaluate(T0, store, rd)
    c = out["compare"]["injuries"]
    assert c["flagged"]["n"] == 3 and c["flagged"]["hit"] == 0.0 and c["differ_n"] == 3
    assert c["would_differ"]["hit"] == 1.0                      # the flipped Under 2.5 won 1-0
    assert c["goals_err"]["flagged"][0] == pytest.approx(1 - 2.9)
    assert out["verdicts"]["injuries"][0] == "insufficient"     # 3 < 30 flagged
    rep = (store / "d6_report.md").read_text(encoding="utf-8")
    assert "ORACLE_D6_INJURIES" in rep and "No factor has shown an effect yet" in rep
    assert json.loads((store / "d6_state.json").read_text(encoding="utf-8"))["verdicts"]["cards"]["switch_on"] is False
