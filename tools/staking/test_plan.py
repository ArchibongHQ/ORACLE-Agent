"""Tests for tools/staking/plan.py.

Run: python -m pytest tools/staking -q --basetemp=.tmp/pytest_tmp_sh -p no:cacheprovider

2026-10-22 (WP-5, owner ruling): the plan is money, not units. A STRONG single is staked a
flat N1,000; the league guardrail drops it to N500 after the third pick in one league; the
daily guardrail counts 16 stakes and stops. Every stake assertion here reads `stake_naira`.
The Kelly tests are deleted with the Kelly block (its auto-enable gate never fired: it needed
a Benter fit with n >= 1500 and 300 settled picks).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.staking import plan as sp

ROOT = Path(__file__).resolve().parents[2]

PARAMS = {
    "METHOD_VERSION": "t",
    "gates": {"ev_min": 0.0},
    "staking": {
        "flat_naira": 1000,
        "max_daily_stakes": 16,
        "same_league_full_max": 3,
        "same_league_extra_naira": 500,
    },
}


def params(**staking):
    p = json.loads(json.dumps(PARAMS))
    p["staking"].update(staking)
    return sp.load_params(_write(p))


def _write(obj) -> Path:
    import tempfile

    d = Path(tempfile.mkdtemp(prefix="stk_"))
    f = d / "p.json"
    f.write_text(json.dumps(obj), encoding="utf-8")
    return f


def rec(i, *, league="L1", tier="STRONG", c=0.6, odds=2.0, ev_gate=0.2, push=0.0, status="PICK", pos=None,
        ev_pick=None, p_gate=None):
    pick = {
        "tier": tier, "cat": "Over/Under", "side": "Over 2.5", "type_key": f"Over/Under Over 2.5 {i}",
        "odds": odds, "book_as": {"odds": odds}, "c": c, "p": c, "fair": 0.45, "push": push,
        "ev_gate": ev_gate, "rank": {"position": pos if pos is not None else i},
    }
    if ev_pick is not None:                # §23.11 (D1): the pick-gate EV / probability
        pick["ev_pick"] = ev_pick
        pick["ev_gate_source"] = "p_vote"
    if p_gate is not None:
        pick["p_gate"] = p_gate
    return {
        "eventId": f"sr:match:{i}", "home": f"H{i}", "away": f"A{i}", "league": league,
        "leagueId": f"sr:t:{league}", "kickoff_utc": "2026-10-11T15:00:00Z", "status": status,
        "pick": pick,
    }


def method(*recs):
    return {"METHOD_VERSION": "t", "NOW": "2026-10-11T08:00:00Z", "records": list(recs)}


# ── naira stakes (WP-5, 2026-10-22) ──────────────────────────────────────────

def test_flat_naira_stake_per_selection():
    """Five STRONG picks over three leagues are all exactly N1,000, in whole naira."""
    recs = [rec(1, ev_pick=0.05), rec(2, league="L2", ev_pick=0.04),
            rec(3, league="L3", ev_pick=0.03), rec(4, ev_pick=0.02), rec(5, league="L2", ev_pick=0.01)]
    pl = sp.build_plan(method(*recs), params())
    assert [s["stake_naira"] for s in pl["stakes"]] == [1000] * 5
    assert pl["totals"]["total_stake_naira"] == 5000
    for s in pl["stakes"]:
        assert isinstance(s["stake_naira"], int)
        assert s["stake_naira"] % 1 == 0


def test_expected_gain_is_naira_and_summed():
    """N1,000 x sum(ev_pick), on today's five: 1000 x 0.7082558 = N708.26 (old board: +0.35 units)."""
    # The five ev_pick values from .tmp/oracle_engine/method_2026-10-22.json, each pick in its
    # own league so nothing is halved and the pin isolates the arithmetic.
    today = [0.22581793174624387, 0.13044719115796366, 0.09789590589593011,
             0.20917976439574315, 0.04491501358921379]
    recs = [rec(i + 1, league=f"L{i + 1}", ev_pick=ev) for i, ev in enumerate(today)]
    pl = sp.build_plan(method(*recs), params())
    assert sum(s["stake_naira"] for s in pl["stakes"]) == 5000
    assert pl["totals"]["expected_gain_naira"] == pytest.approx(round(1000 * sum(today), 2))
    assert pl["totals"]["expected_gain_naira"] == 708.26


def test_league_cap_in_naira():
    """The 4th and 5th pick in one league are staked N500 - a naira amount, not a 0.5 factor
    on a percent of a balance that no longer exists."""
    recs = [rec(i, league="Same") for i in range(1, 6)]
    pl = sp.build_plan(method(*recs), params())
    assert [s["stake_naira"] for s in pl["stakes"]] == [1000, 1000, 1000, 500, 500]
    assert pl["totals"]["n_full_size"] == 3 and pl["totals"]["n_halved"] == 2
    assert pl["totals"]["total_stake_naira"] == 4000
    assert pl["stakes"][3]["factor_reason"] == "SAME_LEAGUE_EXTRA"


def test_daily_cap_counts_stakes():
    """16 stakes is the guardrail, whatever they cost: 30 qualifying picks -> 16 staked."""
    recs = [rec(i, league=f"L{i}") for i in range(1, 31)]
    pl = sp.build_plan(method(*recs), params())
    assert pl["totals"]["n_staked"] == 16
    assert pl["totals"]["n_skipped_daily_cap"] == 14
    assert pl["totals"]["total_stake_naira"] == 16000
    assert pl["totals"]["uncapped_stake_naira"] == 30000
    assert [s["rank"] for s in pl["stakes"]] == list(range(1, 17))
    assert {s["reason"] for s in pl["skipped"]} == {"DAILY_CAP"}


def test_no_units_or_balance_in_the_plan():
    """Anti-regression (2026-10-22): neither the balance nor a unit/percent key may come back."""
    pl = sp.build_plan(method(rec(1), rec(2, league="L2")), params())
    assert "bankroll" not in pl
    assert "stake_pct" not in pl["stakes"][0]
    assert "stake_units" not in pl["stakes"][0]
    assert [k for k in pl["totals"] if k.endswith(("_pct", "_units"))] == []
    assert [k for k in pl["stakes"][0] if k.endswith(("_pct", "_units"))] == []
    blob = json.dumps(pl)
    assert "_pct" not in blob and "_units" not in blob and "bankroll" not in blob


def test_params_have_no_flat_pct():
    """The shipped contract carries naira and counts only: no percent, no Kelly."""
    doc = json.loads((ROOT / "contract" / "method_params.json").read_text(encoding="utf-8"))
    st = doc["staking"]
    assert st["flat_naira"] == 1000
    assert st["max_daily_stakes"] == 16
    banned = {"flat_pct", "max_daily_pct", "min_stake_pct", "default_bankroll"}
    assert [k for k in st if k in banned or k.startswith("kelly_")] == []


# ── which picks get a stake ──────────────────────────────────────────────────

def test_supported_gets_zero_and_is_listed_as_skipped():
    pl = sp.build_plan(method(rec(1), rec(2, tier="SUPPORTED", league="L2")), params())
    assert [s["eventId"] for s in pl["stakes"]] == ["sr:match:1"]
    assert pl["skipped"][0]["reason"] == "NOT_STRONG"


def test_negative_or_missing_ev_gate_is_skipped():
    pl = sp.build_plan(method(rec(1, ev_gate=-0.01), rec(2, ev_gate=0.0, league="B"),
                              rec(3, ev_gate=None, league="C")), params())
    assert [s["eventId"] for s in pl["stakes"]] == ["sr:match:2"]
    assert {s["reason"] for s in pl["skipped"]} == {"EV_GATE_NEGATIVE", "NO_EV_GATE"}


def test_pick_gate_ev_decides_the_stake_not_the_calibrated_ev():
    # §23.11 (D1): `ev_pick` wins over the calibrated `ev_gate` (here negative)
    pl = sp.build_plan(method(rec(1, ev_gate=-0.03, ev_pick=0.05, p_gate=0.7)), params())
    assert [s["eventId"] for s in pl["stakes"]] == ["sr:match:1"]
    assert pl["stakes"][0]["expected_gain_naira"] == pytest.approx(50.0)   # 1000 x 0.05
    assert pl["stakes"][0]["ev_gate_calibrated"] == pytest.approx(-0.03)
    # ... and a negative `ev_pick` skips even when the calibrated EV is positive
    pl2 = sp.build_plan(method(rec(2, ev_gate=0.05, ev_pick=-0.01, p_gate=0.5)), params())
    assert pl2["stakes"] == [] and pl2["skipped"][0]["reason"] == "EV_GATE_NEGATIVE"


def test_no_bet_records_and_empty_slate():
    pl = sp.build_plan({"METHOD_VERSION": "t", "records": [{"eventId": "x", "status": "NO_BET"}]}, params())
    assert pl["stakes"] == [] and pl["totals"]["total_stake_naira"] == 0
    assert pl["totals"]["expected_gain_naira"] == 0


def test_rank_order_decides_who_holds_the_stake_places():
    """The counted daily cap keeps the best-ranked picks, not the file order."""
    recs = [rec(1, pos=3), rec(2, pos=1), rec(3, pos=2)]
    pl = sp.build_plan(method(*recs), params(max_daily_stakes=2))
    assert [s["eventId"] for s in pl["stakes"]] == ["sr:match:2", "sr:match:3"]
    assert [s["eventId"] for s in pl["skipped"]] == ["sr:match:1"]


# ── CLI ──────────────────────────────────────────────────────────────────────

def test_cli_writes_stakes_file_with_naira(tmp_path, capsys):
    mp = tmp_path / "method_2026-10-11.json"
    mp.write_text(json.dumps(method(rec(1))), encoding="utf-8")
    out = tmp_path / "staking" / "stakes_2026-10-11.json"
    assert sp.main(["--method", str(mp), "--out", str(out)]) == 0
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["date"] == "2026-10-11"
    assert "bankroll" not in doc
    assert doc["stakes"][0]["stake_naira"] == 1000
    text = capsys.readouterr().out
    assert "Staking plan 2026-10-11" in text and "N1,000" in text and "N1,000 in all" in text


def test_cli_bad_method_file_exits_2(tmp_path):
    assert sp.main(["--method", str(tmp_path / "missing.json"), "--out", str(tmp_path / "o.json")]) == 2
