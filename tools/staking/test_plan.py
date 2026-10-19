"""Tests for tools/staking/plan.py.

Run: python -m pytest tools/staking -q --basetemp=.tmp/pytest_tmp_sh -p no:cacheprovider
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.staking import plan as sp

PARAMS = {
    "METHOD_VERSION": "t",
    "gates": {"ev_min": 0.0},
    "benter": {"outcomes_min_n": 1500},
    "staking": {
        "default_bankroll": 100, "flat_pct": 0.005, "kelly_fraction": 0.25, "kelly_cap_pct": 0.01,
        "max_daily_pct": 0.08, "min_stake_pct": 0.001, "same_league_full_max": 3,
        "same_league_extra_factor": 0.5, "kelly_min_settled_picks": 300, "kelly_min_brier_skill": 0.0,
    },
}


def params(**staking):
    p = json.loads(json.dumps(PARAMS))
    p["staking"].update(staking)
    return sp.load_params(_write(p))


_TMP: list[Path] = []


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


# ── helpers for the Kelly gate ────────────────────────────────────────────────

def outcome_rows(n, *, good=True, picks=True):
    """n settled rows. good: model p near truth, market fair flat 0.5 (so skill > 0)."""
    rows = []
    for i in range(n):
        win = 1 if i % 2 == 0 else 0
        p = (0.8 if win else 0.2) if good else (0.2 if win else 0.8)   # bad = confidently wrong
        rows.append({"date": "2026-10-01", "is_pick": picks, "outcome": win, "p": p, "fair": 0.5})
    return rows


STATE_OK = {"benter": {"alpha": 0.5, "beta": 0.5, "n": 1500}}


# ── flat mode ─────────────────────────────────────────────────────────────────

def test_flat_stake_is_half_percent_of_bankroll():
    pl = sp.build_plan(method(rec(1), rec(2, league="L2")), params(), 200.0)
    assert pl["mode"] == "flat"
    assert [s["stake_units"] for s in pl["stakes"]] == [1.0, 1.0]
    assert pl["totals"]["total_stake_units"] == 2.0
    assert pl["totals"]["total_stake_pct"] == pytest.approx(0.01)


def test_supported_gets_zero_and_is_listed_as_skipped():
    pl = sp.build_plan(method(rec(1), rec(2, tier="SUPPORTED", league="L2")), params(), 100.0)
    assert [s["eventId"] for s in pl["stakes"]] == ["sr:match:1"]
    assert pl["skipped"][0]["reason"] == "NOT_STRONG"


def test_negative_or_missing_ev_gate_is_skipped():
    pl = sp.build_plan(method(rec(1, ev_gate=-0.01), rec(2, ev_gate=0.0, league="B"), rec(3, ev_gate=None, league="C")),
                       params(), 100.0)
    assert [s["eventId"] for s in pl["stakes"]] == ["sr:match:2"]  # ev_gate == 0 passes (>= ev_min)
    assert {s["reason"] for s in pl["skipped"]} == {"EV_GATE_NEGATIVE", "NO_EV_GATE"}


def test_pick_gate_ev_decides_the_stake_not_the_calibrated_ev():
    """§23.11 (D1): a leg that passed the gate on p_vote (`ev_pick` > 0) is staked even
    when its calibrated `ev_gate` is negative — the 10-15 board's all-zero stakes."""
    pl = sp.build_plan(method(rec(1, ev_gate=-0.03, ev_pick=0.05, p_gate=0.7)), params(), 100.0)
    assert [s["eventId"] for s in pl["stakes"]] == ["sr:match:1"]
    assert pl["skipped"] == []
    s = pl["stakes"][0]
    assert s["stake_pct"] == pytest.approx(0.005)          # flat 0.5%, not skipped
    assert s["ev_gate"] == pytest.approx(0.05)             # the gate value the stake used
    assert s["ev_gate_calibrated"] == pytest.approx(-0.03)  # kept for traceability
    assert s["ev_gate_source"] == "p_vote" and s["p_gate"] == pytest.approx(0.7)
    assert s["expected_value_units"] == pytest.approx(0.5 * 0.05)
    # A negative pick-gate EV still skips, even with a positive calibrated one.
    pl2 = sp.build_plan(method(rec(2, ev_gate=0.05, ev_pick=-0.01, p_gate=0.5)), params(), 100.0)
    assert pl2["stakes"] == [] and pl2["skipped"][0]["reason"] == "EV_GATE_NEGATIVE"


def test_no_bet_records_and_empty_slate():
    nb = {"eventId": "x", "status": "NO_BET", "pick": None}
    pl = sp.build_plan(method(nb), params(), 100.0)
    assert pl["stakes"] == [] and pl["totals"]["total_stake_units"] == 0
    assert sp.summary_text(pl)  # no crash on an empty day


def test_rank_order_decides_who_is_staked():
    recs = [rec(i, league=f"L{i}", pos=10 - i) for i in range(1, 4)]
    pl = sp.build_plan(method(*recs), params(), 100.0)
    assert [s["rank"] for s in pl["stakes"]] == [7, 8, 9]


# ── correlation guard + daily cap ─────────────────────────────────────────────

def test_same_league_extras_are_halved():
    recs = [rec(i, league="Same") for i in range(1, 6)]
    pl = sp.build_plan(method(*recs), params(), 100.0)
    assert [s["factor"] for s in pl["stakes"]] == [1.0, 1.0, 1.0, 0.5, 0.5]
    assert [s["stake_units"] for s in pl["stakes"]] == [0.5, 0.5, 0.5, 0.25, 0.25]
    assert pl["totals"]["n_halved"] == 2 and pl["totals"]["n_full_size"] == 3
    assert pl["stakes"][3]["factor_reason"] == "SAME_LEAGUE_EXTRA"


def test_daily_cap_keeps_best_ranked_and_reports_the_rest():
    recs = [rec(i, league=f"L{i}") for i in range(1, 31)]  # 30 x 0.5% = 15%
    pl = sp.build_plan(method(*recs), params(), 100.0)
    assert len(pl["stakes"]) == 16  # 16 x 0.5% = 8%
    assert pl["totals"]["total_stake_pct"] == pytest.approx(0.08)
    assert pl["totals"]["n_skipped_daily_cap"] == 14
    assert pl["totals"]["uncapped_stake_units"] == pytest.approx(15.0)
    assert [s["rank"] for s in pl["stakes"]] == list(range(1, 17))


def test_cap_stops_at_first_stake_that_does_not_fit():
    # remaining room 0.4% < next 0.5% stake: later (smaller) stakes must not jump the queue
    recs = [rec(i, league=f"L{i}") for i in range(1, 16)] + [rec(16, league="L1", pos=16), rec(17, league="L1", pos=17)]
    pl = sp.build_plan(method(*recs), params(max_daily_pct=0.0775), 100.0)
    assert len(pl["stakes"]) == 15
    assert {s["reason"] for s in pl["skipped"]} == {"DAILY_CAP"}


def test_min_stake_drops_tiny_stakes():
    pl = sp.build_plan(method(rec(1)), params(flat_pct=0.0005), 100.0)
    assert pl["stakes"] == [] and pl["skipped"][0]["reason"] == "BELOW_MIN_STAKE"


# ── Kelly maths ───────────────────────────────────────────────────────────────

def test_kelly_full_formula():
    assert sp.kelly_full(0.6, 2.0) == pytest.approx(0.2)           # (1.2-1)/1
    assert sp.kelly_full(0.5, 2.0) == 0.0                           # no edge
    assert sp.kelly_full(0.4, 2.0) == 0.0                           # negative edge floors at 0
    assert sp.kelly_full(0.6, 1.0) == 0.0 and sp.kelly_full(None, 2.0) == 0.0


def test_kelly_push_aware_matches_numerical_optimum():
    """Exact optimum of w ln(1+f(o-1)) + l ln(1-f) with a returned stake on a push."""
    import math

    c, o, q = 0.62, 1.8, 0.2
    w, l = c * (1 - q), (1 - c) * (1 - q)
    best = max((i / 100000 for i in range(0, 99000)),
               key=lambda f: w * math.log(1 + f * (o - 1)) + l * math.log(1 - f))
    assert sp.kelly_full(c, o) == pytest.approx(best, abs=2e-5)


def test_kelly_stake_is_quarter_kelly_capped_and_min_dropped():
    recs = [
        rec(1, league="A", c=0.60, odds=2.0),   # f*=0.20 -> quarter 0.05 -> capped at 1%
        rec(2, league="B", c=0.52, odds=2.0),   # f*=0.04 -> quarter 1%  (== cap)
        rec(3, league="C", c=0.505, odds=2.0),  # f*=0.01 -> quarter 0.25%
        rec(4, league="D", c=0.5004, odds=2.0),  # f*=0.0008 -> 0.02% < min -> dropped
    ]
    pl = sp.build_plan(method(*recs), params(), 100.0, state=STATE_OK, outcome_rows=outcome_rows(300))
    assert pl["mode"] == "kelly"
    assert [s["stake_pct"] for s in pl["stakes"]] == [0.01, 0.01, pytest.approx(0.0025)]
    assert [s["stake_units"] for s in pl["stakes"]] == [1.0, 1.0, 0.25]
    assert pl["skipped"][0]["reason"] == "BELOW_MIN_STAKE"


def test_kelly_uses_p_gate_when_present_and_falls_back_to_c():
    """Kelly runs on `p_gate` (the probability the gate used), else on the calibrated `c`.
    Cap and daily cap are lifted so the raw quarter-Kelly shows through."""
    wide = params(kelly_cap_pct=1.0, max_daily_pct=1.0)
    pl = sp.build_plan(
        method(rec(1, league="A", c=0.5, odds=2.0, p_gate=0.7),    # c alone has no edge (f*=0)
               rec(2, league="B", c=0.6, odds=2.0)),               # no p_gate -> falls back to c
        wide, 100.0, state=STATE_OK, outcome_rows=outcome_rows(300))
    assert pl["mode"] == "kelly"
    gated, fallback = pl["stakes"]
    assert gated["kelly_full"] == pytest.approx(sp.kelly_full(0.7, 2.0)) == pytest.approx(0.4)
    assert gated["stake_pct"] == pytest.approx(0.25 * 0.4)
    assert fallback["p_gate"] is None
    assert fallback["kelly_full"] == pytest.approx(sp.kelly_full(0.6, 2.0)) == pytest.approx(0.2)
    assert fallback["stake_pct"] == pytest.approx(0.25 * 0.2)


def test_kelly_expected_value_uses_ev_gate_so_push_counts():
    pl = sp.build_plan(method(rec(1, c=0.52, odds=2.0, ev_gate=0.0312, push=0.2)), params(), 100.0,
                       state=STATE_OK, outcome_rows=outcome_rows(300))
    s = pl["stakes"][0]
    assert s["expected_value_units"] == pytest.approx(1.0 * 0.0312)
    assert s["push"] == 0.2


def test_kelly_daily_cap_and_league_guard_still_apply():
    recs = [rec(i, league="Same", c=0.6) for i in range(1, 12)]
    pl = sp.build_plan(method(*recs), params(), 100.0, state=STATE_OK, outcome_rows=outcome_rows(300))
    # 3 x 1% + 8 x 0.5% = 7% (inside the 8% cap)
    assert pl["totals"]["total_stake_pct"] <= 0.08 + 1e-9
    assert [s["factor"] for s in pl["stakes"][:4]] == [1.0, 1.0, 1.0, 0.5]


# ── Kelly auto-enable gate ────────────────────────────────────────────────────

def test_kelly_enabled_only_when_both_conditions_hold():
    ks = sp.kelly_status(STATE_OK, outcome_rows(300), sp.load_params(_write(PARAMS)))
    assert ks["enabled"] and ks["brier_skill"] > 0 and ks["settled_picks"] == 300 and ks["reasons"] == []


@pytest.mark.parametrize("state,rows,needle", [
    (None, outcome_rows(300), "no Benter fit"),
    ({"benter": {"n": 1499}}, outcome_rows(300), "needs 1500"),
    (STATE_OK, outcome_rows(299), "299 settled picks"),
    (STATE_OK, outcome_rows(400, good=False), "not above"),
    (STATE_OK, [], "no Brier skill"),
    (STATE_OK, outcome_rows(400, picks=False), "0 settled picks"),   # non-pick rows do not count
])
def test_kelly_stays_off(state, rows, needle):
    ks = sp.kelly_status(state, rows, sp.load_params(_write(PARAMS)))
    assert not ks["enabled"]
    assert any(needle in r for r in ks["reasons"]), ks["reasons"]


def test_pushes_and_half_results_do_not_count_as_settled_picks():
    rows = outcome_rows(300) + [{"is_pick": True, "outcome": "push", "p": 0.7, "fair": 0.5}] * 50
    assert sp.pick_panel(rows)["n"] == 300


def test_flat_mode_forced_even_when_kelly_proven():
    pl = sp.build_plan(method(rec(1)), params(), 100.0, state=STATE_OK, outcome_rows=outcome_rows(300), mode="flat")
    assert pl["mode"] == "flat" and pl["stakes"][0]["stake_units"] == 0.5


def test_absent_files_mean_flat():
    pl = sp.build_plan(method(rec(1)), params(), 100.0, state=None, outcome_rows=[])
    assert pl["mode"] == "flat" and pl["kelly"]["enabled"] is False


# ── params + CLI ──────────────────────────────────────────────────────────────

def test_real_params_file_has_staking_group():
    p = sp.load_params()
    st = p["staking"]
    assert st["flat_pct"] == 0.005 and st["kelly_fraction"] == 0.25 and st["kelly_cap_pct"] == 0.01
    assert st["max_daily_pct"] == 0.08 and st["min_stake_pct"] == 0.001
    assert st["kelly_min_settled_picks"] == 300 and p["benter_min_n"] >= 1


def test_cli_writes_stakes_file_and_honours_env_bankroll(tmp_path, monkeypatch, capsys):
    mp = tmp_path / "method_2026-10-11.json"
    mp.write_text(json.dumps(method(rec(1))), encoding="utf-8")
    out = tmp_path / "staking" / "stakes_2026-10-11.json"
    monkeypatch.setenv("ORACLE_BANKROLL", "1000")
    rc = sp.main(["--method", str(mp), "--out", str(out), "--state", str(tmp_path / "no.json"),
                  "--outcomes", str(tmp_path / "no.jsonl")])
    assert rc == 0
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["date"] == "2026-10-11" and doc["bankroll"] == 1000.0
    assert doc["stakes"][0]["stake_units"] == 5.0
    assert "Staking plan 2026-10-11" in capsys.readouterr().out


def test_cli_bad_method_file_exits_2(tmp_path):
    assert sp.main(["--method", str(tmp_path / "missing.json"), "--out", str(tmp_path / "o.json")]) == 2
