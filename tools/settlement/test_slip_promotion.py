"""D3 (2026-10-19.4): the themed-slip promotion switch.

Issue: ``slips.booked`` was a hand-edited contract flag with no writer, so the
four themed slips could never promote on their own evidence. This suite pins the
whole loop - report -> stamp -> engine -> verifier - including every fail-safe.
"""
from __future__ import annotations

import copy
import json

from tools.oracle_engine import selection_score as SS
from tools.oracle_engine.directive import METHOD_PARAMS
from tools.oracle_verify import selection_score as VS
from tools.oracle_verify import slip_promotion as SPV
from tools.settlement import promotion_report as PR


def _P():
    return {
        "METHOD_VERSION": "test",
        "slips": {
            "kinds": ["ELITE_BANKERS", "TOP39", "HALVES", "DEFENCE", "RESULTS", "SPECIALS"],
            "booked": {"ELITE_BANKERS": True, "TOP39": True, "HALVES": False,
                       "DEFENCE": False, "RESULTS": False, "SPECIALS": False, "_doc": "x"},
            "book_all_by_default": True,
        },
        "markets_promotion": {"min_n": 150, "require_logloss_beats_market": True, "min_roi": 0.0},
        "markets": {
            "m_halves_a": {"status": "shadow", "slip_eligible": ["HALVES"]},
            "m_halves_b": {"status": "shadow", "slip_eligible": ["HALVES"]},
            "m_defence": {"status": "shadow", "slip_eligible": ["DEFENCE"]},
            "m_results": {"status": "shadow", "slip_eligible": ["RESULTS"]},
            "m_specials": {"status": "shadow", "slip_eligible": ["SPECIALS"],
                           "promotion_hold": "rule text unconfirmed"},
        },
    }


def _block(mid, ok=True, why=("settled n=10 < min_n=150",)):
    return {"market": mid, "qualifies": ok, "reasons": [] if ok else list(why),
            "verdict": "qualifies" if ok else "does not qualify: " + "; ".join(why)}


def _rep(*blocks):
    return {"rows": 200, "dates": ["2026-10-17", "2026-10-18", "2026-10-19"],
            "blocks": list(blocks)}


def _all_ok():
    return _rep(_block("m_halves_a"), _block("m_halves_b"), _block("m_defence"),
                _block("m_results"), _block("m_specials"))


def test_only_the_unbooked_slips_are_decided():
    out = PR.slip_promotion(_all_ok(), _P())
    assert set(out) == {"HALVES", "DEFENCE", "RESULTS", "SPECIALS"}


def test_every_member_ready_promotes_only_that_slip():
    out = PR.slip_promotion(_all_ok(), _P())
    assert out["HALVES"]["ready"] is True
    assert out["HALVES"]["n_members"] == out["HALVES"]["n_ready"] == 2
    assert out["DEFENCE"]["ready"] and out["RESULTS"]["ready"]


def test_one_failing_member_blocks_the_slip_with_a_named_reason():
    rep = _rep(_block("m_halves_a"), _block("m_halves_b", ok=False), _block("m_defence"),
               _block("m_results"), _block("m_specials"))
    out = PR.slip_promotion(rep, _P())
    assert out["HALVES"]["ready"] is False
    assert out["HALVES"]["n_ready"] == 1 and out["HALVES"]["n_members"] == 2
    assert any(r.startswith("m_halves_b:") for r in out["HALVES"]["reasons"])


def test_a_promotion_hold_blocks_the_slip():
    rep = _rep(_block("m_halves_a"), _block("m_halves_b"), _block("m_defence"),
               _block("m_results"),
               _block("m_specials", ok=False, why=("promotion hold: rule text unconfirmed",)))
    out = PR.slip_promotion(rep, _P())
    assert out["SPECIALS"]["ready"] is False
    assert any("promotion hold" in r for r in out["SPECIALS"]["reasons"])


def test_a_slip_with_no_declared_members_is_never_ready():
    P = _P()
    P["markets"] = {"m_halves_a": {"status": "shadow", "slip_eligible": ["HALVES"]}}
    out = PR.slip_promotion(_rep(_block("m_halves_a")), P)
    assert out["HALVES"]["ready"] is True          # its one member qualifies
    assert out["DEFENCE"]["ready"] is False        # zero members is not evidence
    assert any("no market" in r for r in out["DEFENCE"]["reasons"])


def test_stamp_round_trip_then_engine_reads_it(tmp_path, unbooked_slips):
    # [2026-10-23] `unbooked_slips` puts the contract back to "no themed slip booked yet".
    # The engine reads the LIVE `METHOD_PARAMS` (not this suite's `_P()`), so without it the
    # test would be pinning whatever the nightly auto-gates had already booked.
    P = _P()

    slips = PR.slip_promotion(_all_ok(), P)
    state_path = tmp_path / "method_state.json"
    assert PR.write_slip_promotion(state_path, slips, P, _rep()) is True
    state = json.loads(state_path.read_text(encoding="utf-8"))
    assert state["slip_promotion"]["sha256"]
    assert state["slip_promotion"]["data_window"] == {"from": "2026-10-17", "to": "2026-10-19"}

    SS.configure(state)
    try:
        assert METHOD_PARAMS["slips"]["booked"]["HALVES"] is False   # contract still says no
        assert SS.booked_by_default("HALVES") is True                # the stamp promotes it
        assert SS.booked_by_default("ELITE_BANKERS") is True         # contract true stays true
    finally:
        SS.configure(None)
    assert SS.booked_by_default("HALVES") is False


def test_engine_fails_safe_on_a_broken_stamp(unbooked_slips):
    good = {"sha256": "abc", "data_window": {"from": "a", "to": "b"},
            "slips": {"HALVES": {"ready": True, "n_members": 2, "n_ready": 2}}}
    for bad in (
        {},                                                   # no block
        {**good, "sha256": ""},                               # no hash
        {**good, "data_window": None},                        # no window
        {**good, "slips": {"HALVES": {"ready": True, "n_members": 2, "n_ready": 1}}},
        {**good, "slips": {"HALVES": {"ready": True, "n_members": 0, "n_ready": 0}}},
        {**good, "slips": {}},                                # slip absent
    ):
        SS.configure({"slip_promotion": bad})
        assert SS.booked_by_default("HALVES") is False
    SS.configure({"slip_promotion": good})
    assert SS.booked_by_default("HALVES") is True
    SS.configure(None)


def test_verifier_accepts_only_a_consistent_stamp():
    P = _P()
    ok = {"sha256": "abc", "data_window": {"from": "a", "to": "b"},
          "slips": {"HALVES": {"ready": True, "n_members": 2, "n_ready": 2},
                    "DEFENCE": {"ready": False, "n_members": 1, "n_ready": 0},
                    "RESULTS": {"ready": False, "n_members": 1, "n_ready": 0},
                    "SPECIALS": {"ready": False, "n_members": 1, "n_ready": 0}}}
    assert SPV.check_block(P, {"slip_promotion": ok})["ok"] is True

    assert SPV.check_block(P, {})["ok"] is False
    assert SPV.check_block(P, {"slip_promotion": {**ok, "sha256": ""}})["ok"] is False
    assert SPV.check_block(P, {"slip_promotion": {**ok, "data_window": {}}})["ok"] is False
    inconsistent = copy.deepcopy(ok)
    inconsistent["slips"]["HALVES"]["n_ready"] = 1
    res = SPV.check_block(P, {"slip_promotion": inconsistent})
    assert res["ok"] is False and any("inconsistent" in r for r in res["reasons"])


def test_verifier_and_engine_agree_on_the_same_stamp(unbooked_slips):
    # The engine reads the live contract, the verifier is handed `P`: they only agree if
    # the contract this box would run on is the one the fixture describes.
    P = _P()
    state = {"slip_promotion": {"sha256": "abc", "data_window": {"from": "a", "to": "b"},
                                "slips": {"HALVES": {"ready": True, "n_members": 2, "n_ready": 2}}}}
    SS.configure(state)
    VS.configure(state)
    try:
        for kind in ("HALVES", "DEFENCE", "ELITE_BANKERS"):
            assert SS.booked_by_default(kind) is VS.booked_by_default(P, kind), kind
    finally:
        SS.configure(None)
        VS.configure(None)


def test_nothing_is_written_when_no_slip_is_unbooked(tmp_path):
    P = _P()
    P["slips"]["booked"] = {k: True for k in P["slips"]["booked"] if not k.startswith("_")}
    assert PR.slip_promotion(_all_ok(), P) == {}
    assert PR.write_slip_promotion(tmp_path / "s.json", {}, P, _rep()) is False
    assert not (tmp_path / "s.json").exists()
