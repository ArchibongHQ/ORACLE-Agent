"""WS10 selection auto-flip + WS9 market-family auto-promotion (data-driven, audited, fail safe)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.oracle_engine import directive as D
from tools.oracle_engine import market_promotion as MP
from tools.oracle_engine import market_scorer as MS
from tools.oracle_engine import selection_score as SS
from tools.oracle_verify import market_promotion as VMP
from tools.oracle_verify import selection_score as VSS
from tools.oracle_verify import slips7
from tools.settlement import auto_gates as AG
from tools.settlement import fit_method_state as F

# [2026-10-23] The contract the ENGINE reads, not a private copy of the file. The
# statuses these rules turn on (``markets[*].status``, ``slips.booked``) are mutated in
# place by the ``shadow_family`` fixture, and a private ``json.loads`` copy would have
# silently kept the day's promoted statuses - which is how this module went red on
# 2026-10-22 the night the auto-gates finished promoting every family.
PARAMS = D.METHOD_PARAMS
SEL = PARAMS["selection"]
TS1, TS2, TS3 = "2026-10-18T10:20:00Z", "2026-10-19T10:20:00Z", "2026-10-20T10:20:00Z"

#: Every test here describes a promotion rule, so it needs a family left to promote.
pytestmark = pytest.mark.usefixtures("shadow_family")


def _blk(**over):
    """A stamped block that clears every 2026-10-19.3 bar unless overridden."""
    blk = {"approved": True, "n": 1600, "logloss_gain": 0.004, "roi": 0.011,
           "dates": [f"2026-10-{d:02d}" for d in range(1, 15)],
           "data_window": {"start": "2026-10-01", "end": "2026-10-14"},
           "data_sha256": "abc123",
           "held_out": {"logloss_gain": 0.004, "roi": 0.011},
           "thresholds": {"min_days": 14, "min_rows": 1500, "min_logloss_gain": 0.0,
                          "min_roi": 0.0, "require_held_out": True, "require_hash": True,
                          "stay_on": False}}
    blk.update(over)
    return {"selection_backtest": blk}


#: The 2026-10-18 WS2d replay (docs/evidence/ws2d_backfill_2026-10-18.md): must NOT flip.
TODAY = _blk(approved=False, n=101, logloss_gain=0.007379, roi=-0.022574,
             dates=[f"2026-10-{d:02d}" for d in range(11, 16)],
             held_out={"logloss_gain": 0.007379, "roi": -0.022574})
GOOD = _blk()


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.delenv(SS.KILL_SWITCH_ENV, raising=False)
    monkeypatch.delenv(MP.KILL_SWITCH_ENV, raising=False)
    SS.configure(None)
    MP.configure(None, PARAMS)
    VSS.configure(None)
    VMP.configure(None)
    yield
    SS.configure(None)
    MP.configure(None, PARAMS)
    VSS.configure(None)
    VMP.configure(None)


def _lines(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()]


# ── T1: selection mode ───────────────────────────────────────────────────────

def test_contract_is_shadow_with_auto_flip_on():
    assert SEL["mode"] == "shadow" and SEL["auto_flip"] is True


def test_today_n101_negative_roi_does_not_flip(tmp_path):
    mode, reason = AG.selection_decision(TODAY, PARAMS)
    assert mode == "shadow" and "not approved" in reason
    # even a (wrongly) approved block with today's numbers cannot flip: floors re-checked
    forged = {"selection_backtest": {**TODAY["selection_backtest"], "approved": True}}
    mode, reason = AG.selection_decision(forged, PARAMS)
    # A forged approved flag is caught by the block's own numbers (fail safe).
    assert mode == "shadow" and ("n=101" in reason or "inconsistent" in reason)
    log = tmp_path / "a.jsonl"
    rec = AG.evaluate(None, TODAY, [], PARAMS, path=log, ts=TS1)[0]
    assert rec["decision"] == "shadow" and rec["transition"] is False
    assert rec["numbers"]["n"] == 101 and rec["numbers"]["roi"] == -0.022574
    assert _lines(log)[0]["gate"] == "selection_mode"        # a non-flip is logged with its numbers


def test_synthetic_n150_roi_ok_flips_then_reverts(tmp_path):
    log = tmp_path / "a.jsonl"
    r1 = AG.evaluate(TODAY, GOOD, [], PARAMS, path=log, ts=TS1)[0]
    assert (r1["decision"], r1["previous"], r1["transition"]) == ("two_objective", "shadow", True)
    SS.configure(GOOD)
    assert SS.mode() == "two_objective"
    bad = {"selection_backtest": {**GOOD["selection_backtest"], "approved": False, "roi": -0.01}}
    r2 = AG.evaluate(GOOD, bad, [], PARAMS, path=log, ts=TS2)[0]
    assert (r2["decision"], r2["previous"], r2["transition"]) == ("shadow", "two_objective", True)
    SS.configure(bad)
    assert SS.mode() == "shadow"
    assert [r["decision"] for r in _lines(log) if r["gate"] == "selection_mode"] == ["two_objective", "shadow"]


def test_exact_floor_flips_and_one_below_does_not():
    ok = _blk(n=1500, logloss_gain=0.0, roi=0.0,
              held_out={"logloss_gain": 0.0, "roi": 0.0})
    assert AG.selection_decision(ok, PARAMS)[0] == "two_objective"
    for k, v in (("n", 1499), ("logloss_gain", -1e-9), ("roi", -1e-9),
                 ("dates", [f"2026-10-{d:02d}" for d in range(1, 14)])):
        blk = {"selection_backtest": {**ok["selection_backtest"], k: v}}
        assert AG.selection_decision(blk, PARAMS)[0] == "shadow", k


@pytest.mark.parametrize("state", [
    None, {}, "junk", [], {"selection_backtest": None}, {"selection_backtest": "x"},
    {"selection_backtest": {"approved": "false", "n": 500, "logloss_gain": 1, "roi": 1}},
    {"selection_backtest": {"approved": "true", "n": 500, "logloss_gain": 1, "roi": 1}},
    {"selection_backtest": {"approved": True, "n": "lots", "logloss_gain": 1, "roi": 1}},
    {"selection_backtest": {"approved": True, "n": 500, "logloss_gain": 1, "roi": "abc"}},
    {"selection_backtest": {"approved": True, "n": 500, "logloss_gain": 1}},
    {"selection_backtest": {"approved": True, "n": 500, "logloss_gain": float("nan"), "roi": 1}},
])
def test_missing_or_garbled_state_stays_shadow(state):
    SS.configure(state)
    VSS.configure(state)
    assert SS.mode() == "shadow" and VSS.mode(PARAMS) == "shadow"
    assert AG.selection_decision(state, PARAMS)[0] == "shadow"


def test_kill_switch_forces_shadow_even_when_approved(monkeypatch):
    SS.configure(GOOD)
    VSS.configure(GOOD)
    assert SS.mode() == "two_objective" and VSS.mode(PARAMS) == "two_objective"
    monkeypatch.setenv(SS.KILL_SWITCH_ENV, "off")
    assert SS.mode() == "shadow" and VSS.mode(PARAMS) == "shadow"
    mode, reason = AG.selection_decision(GOOD, PARAMS)
    assert mode == "shadow" and "kill switch" in reason


def test_engine_and_verifier_agree_on_every_case():
    for st in (None, TODAY, GOOD, _blk(n=1500, logloss_gain=0, roi=0,
                                       held_out={"logloss_gain": 0, "roi": 0})):
        SS.configure(st)
        VSS.configure(st)
        assert SS.mode() == VSS.mode(PARAMS)


def test_audit_log_is_idempotent_per_day(tmp_path):
    log = tmp_path / "a.jsonl"
    AG.evaluate(None, TODAY, [], PARAMS, path=log, ts=TS1)
    AG.evaluate(None, TODAY, [], PARAMS, path=log, ts="2026-10-18T22:00:00Z")   # same day, same facts
    assert len(_lines(log)) == 2                      # one line per gate
    AG.evaluate(None, TODAY, [], PARAMS, path=log, ts=TS2)                      # next day: heartbeat
    assert len(_lines(log)) == 4


# ── T2: market-family promotion ──────────────────────────────────────────────

def _rows(market_id, n, win_rate, *, key="market_id", p=0.7, fair=0.5, odds=2.2):
    wins = round(n * win_rate)
    return [{key: market_id, "outcome": 1 if i < wins else 0, "p": p, "fair": fair, "odds": odds,
             "date": "2026-10-10", "eventId": f"e{i}"} for i in range(n)]


def test_zero_n_families_are_not_promoted(tmp_path):
    assert AG.build_block([], PARAMS) is None
    rec = AG.evaluate(None, None, [], PARAMS, path=tmp_path / "a.jsonl", ts=TS1)[1]
    assert rec["decision"] == [] and rec["transition"] is False
    # [2026-10-23] The census (50+ shadow families) is DATA and moves with promotion; the
    # rule is what is pinned: not one shadow family has settled rows, so nothing qualifies.
    assert "max settled n=0" in rec["reason"]
    assert rec["numbers"]["shadow_families"] >= 1
    assert rec["numbers"]["shadow_with_rows"] == 0



def test_qualifying_shadow_family_is_promoted_and_goes_live(tmp_path):
    assert PARAMS["markets"]["ou_o35"]["status"] == "shadow"
    rows = _rows("ou_o35", 150, 0.7)
    blk = AG.build_block(rows, PARAMS)
    assert list(blk["families"]) == ["ou_o35"] and blk["families"]["ou_o35"]["n"] == 150
    state = {"market_promotion": blk}
    rec = AG.evaluate(None, state, rows, PARAMS, path=tmp_path / "a.jsonl", ts=TS1)[1]
    assert rec["decision"] == ["ou_o35"] and rec["promoted"] == ["ou_o35"] and rec["transition"] is True
    # engine overlay
    assert MS.market_is_live("ou_o35") is False
    MP.configure(state, PARAMS)
    VMP.configure(state)
    assert MS.market_is_live("ou_o35") is True and MS.market_track("ou_o35") == "live"
    assert "ou_o35" not in MS._shadow_ids()
    assert slips7._market_status(PARAMS, "ou_o35") == "live"
    assert MS.market_is_live("ou_o05") is False                   # neighbours untouched
    MP.configure(None, PARAMS)
    assert MS.market_is_live("ou_o35") is False                   # reverts with the state


def test_149_rows_or_negative_roi_or_worse_than_market_not_promoted():
    assert AG.build_block(_rows("ou_o35", 149, 0.7), PARAMS) is None
    assert AG.build_block(_rows("ou_o35", 150, 0.3, odds=1.5), PARAMS) is None        # ROI < 0
    assert AG.build_block(_rows("ou_o35", 150, 0.7, p=0.4, fair=0.5), PARAMS) is None  # loses to market


def test_type_key_is_evidence_only_never_a_family(tmp_path):
    rows = _rows("Asian Handicap -1.5", 166, 0.7, key="type_key")
    assert AG.build_block(rows, PARAMS) is None
    rec = AG.evaluate(None, None, rows, PARAMS, path=tmp_path / "a.jsonl", ts=TS1)[1]
    assert rec["decision"] == [] and rec["numbers"]["evidence_only_type_keys"] == ["Asian Handicap -1.5"]
    # a forged state naming it (or an excluded / already-live family) is ignored by the reader
    entry = {"n": 999, "roi": 0.5, "logloss_model": 0.4, "logloss_market": 0.7}
    forged = {"market_promotion": {"families": {"Asian Handicap -1.5": entry, "correct_score": entry,
                                                "ou_o25": entry}}}
    assert MP.promoted_families(forged, PARAMS["markets"], PARAMS["markets_promotion"]) == frozenset()


def test_later_failing_verdict_demotes(tmp_path):
    log = tmp_path / "a.jsonl"
    good_rows = _rows("ou_o35", 150, 0.7)
    s1 = {"market_promotion": AG.build_block(good_rows, PARAMS)}
    AG.evaluate(None, s1, good_rows, PARAMS, path=log, ts=TS1)
    bad_rows = good_rows + _rows("ou_o35", 400, 0.2)             # record collapses
    assert AG.build_block(bad_rows, PARAMS) is None
    r = AG.evaluate(s1, None, bad_rows, PARAMS, path=log, ts=TS2)[1]
    assert r["demoted"] == ["ou_o35"] and r["decision"] == [] and r["transition"] is True
    MP.configure(None, PARAMS)
    assert MS.market_is_live("ou_o35") is False


def test_stale_block_is_rechecked_at_read_time():
    entry = {"n": 150, "roi": 0.2, "logloss_model": 0.5, "logloss_market": 0.69}
    ok = {"market_promotion": {"families": {"ou_o35": entry}}}
    args = (PARAMS["markets"], PARAMS["markets_promotion"])
    assert MP.promoted_families(ok, *args) == frozenset({"ou_o35"})
    for k, v in (("n", 149), ("roi", -0.01), ("logloss_model", 0.8), ("roi", "x"), ("n", None)):
        st = {"market_promotion": {"families": {"ou_o35": {**entry, k: v}}}}
        assert MP.promoted_families(st, *args) == frozenset(), k


@pytest.mark.parametrize("state", [
    None, {}, "junk", {"market_promotion": "x"}, {"market_promotion": {"families": "x"}},
    {"market_promotion": {"families": ["ou_o35"]}}, {"market_promotion": {"families": {"ou_o35": "x"}}},
    {"market_promotion": {"families": {"ou_o35": {"n": "many"}}}},
])
def test_garbled_state_promotes_nothing(state):
    assert MP.promoted_families(state, PARAMS["markets"], PARAMS["markets_promotion"]) == frozenset()
    MP.configure(state, PARAMS)
    VMP.configure(state)
    assert MP.promoted() == frozenset() and VMP.promoted(PARAMS) == frozenset()
    assert MP.apply(PARAMS["markets"]) == PARAMS["markets"]
    assert MS.market_is_live("ou_o35") is False


def test_kill_switch_demotes_everything(monkeypatch):
    state = {"market_promotion": AG.build_block(_rows("ou_o35", 150, 0.7), PARAMS)}
    MP.configure(state, PARAMS)
    VMP.configure(state)
    assert MS.market_is_live("ou_o35") and VMP.promoted(PARAMS) == frozenset({"ou_o35"})
    monkeypatch.setenv(MP.KILL_SWITCH_ENV, "off")
    MP.configure(state, PARAMS)
    assert not MS.market_is_live("ou_o35") and VMP.promoted(PARAMS) == frozenset()


def test_nightly_fit_writes_the_block_and_is_idempotent(tmp_path):
    rows = _rows("ou_o35", 150, 0.7)
    s = F.fit_state(rows, PARAMS, fitted_at="t")
    assert s["market_promotion"]["families"]["ou_o35"]["n"] == 150
    out = tmp_path / "state.json"
    assert F.write_state(s, out) is True
    assert F.write_state(F.fit_state(rows, PARAMS, fitted_at="later"), out) is False
