"""§23.14a (2026-10-18) — engine == verifier on the automatic EV-gate flip, in every
combination of (Benter fitted or not) x (stamped block state) x (override mode),
plus the fail-safe on a corrupt state file. The verifier never re-fits: it reads
the stamped block and recomputes ``approved`` from it."""
from __future__ import annotations

import copy
import itertools

import pytest

from tools.oracle_engine import directive_select as D
from tools.oracle_engine import ev_gate_flip as EF
from tools.oracle_engine import selection_score as ES
from tools.oracle_verify import ev_gate_flip as EFV
from tools.oracle_verify import method as mt
from tools.oracle_verify import selection_score as VS
from tools.oracle_verify.data import load_method_state, load_params, resolve_profile

P0 = load_params()
AUTO = P0["benter"]["ev_gate_flip_auto"]
MIN_N = P0["benter"]["outcomes_min_n"]


def _block(prev=False, **over):
    th = EF.thresholds(AUTO, MIN_N, prev)
    blk = {"n": 5000, "n_eval": 1500, "logloss_gain": 0.004,
           "picks": {"p_vote": 100, "c": 50, "pass_fraction": 0.5},
           "roi": {"p_vote": 0.01, "c": 0.01, "delta": 0.0}, "thresholds": th}
    blk.update(over)
    ok, why = EF.criterion(EF.block_numbers(blk), th)
    blk.setdefault("approved", ok)
    blk.setdefault("reasons", why)
    return blk


BLOCKS = {
    "approved": _block(),
    "not_approved": _block(picks={"p_vote": 26, "c": 0, "pass_fraction": 0.0},
                           roi={"p_vote": -0.17, "c": None, "delta": None}),
    "inconsistent": _block(approved=True, logloss_gain=-0.01),           # says yes, numbers say no
    "stale_bars": dict(_block(), thresholds=dict(_block()["thresholds"], min_pass_fraction=0.1),
                       picks={"p_vote": 100, "c": 20, "pass_fraction": 0.2}, approved=True),
    "stay_on": _block(prev=True, logloss_gain=0.001, picks={"p_vote": 100, "c": 30, "pass_fraction": 0.3},
                      roi={"p_vote": 0.0, "c": -0.03, "delta": -0.03}),
    "no_thresholds": {k: v for k, v in _block().items() if k != "thresholds"},
    "garbage": "not a block",
    "bad_numbers": dict(_block(), n="lots"),
    "absent": None,
}
MODES = ("auto", "off", "on", "legacy_true", "bogus")


def _state(fitted, block):
    st = {"benter": {"alpha": 0.4, "beta": 0.7, "n": MIN_N if fitted else MIN_N - 1}}
    if block is not None:
        st["ev_gate_flip"] = copy.deepcopy(block)
    return st


def _overrides(mode, enabled):
    return dict(ev_gate_flip_mode="auto" if mode == "legacy_true" else mode,
                ev_gate_flip_approved=mode == "legacy_true",
                ev_gate_flip_auto=dict(AUTO, enabled=enabled))


def _engine(state, ov):
    cfg = dict(D._profile_cfg("normative"), **ov)
    return D.ev_gate_source_used(cfg, D.benter_params(state), state)


def _verifier(state, ov):
    P = copy.deepcopy(P0)
    P["benter"].update(ov)
    prof = dict(resolve_profile(P, "normative"), **ov)
    prof["ev_gate_flip_evidence"] = EFV.check_block(P, state)["ok"]
    return "p_vote" if mt.ev_gate_on_vote(prof, mt.benter_params(P, prof, state)) else "c"


@pytest.mark.parametrize("fitted,bname,mode,enabled",
                         list(itertools.product((True, False), BLOCKS, MODES, (True, False))))
def test_engine_equals_verifier(fitted, bname, mode, enabled, monkeypatch):
    state, ov = _state(fitted, BLOCKS[bname]), _overrides(mode, enabled)
    src = _engine(state, ov)
    assert src == _verifier(state, ov)
    # selection_score.calibration_approved follows the gate, engine == verifier.
    for k, v in ov.items():
        monkeypatch.setitem(ES.METHOD_PARAMS["benter"], k, v)
    P = copy.deepcopy(P0)
    P["benter"].update(ov)
    ES.configure(state)
    VS.configure(state)
    try:
        assert ES.calibration_approved() is (src == "c")
        assert VS.calibration_approved(P) is (src == "c")
    finally:
        ES.configure(None)
        VS.configure(None)
    # Expected source, spelled out.
    want_c = fitted and mode not in ("off", "bogus") and (
        mode in ("on", "legacy_true") or (enabled and bname in ("approved", "stay_on")))
    assert src == ("c" if want_c else "p_vote")


def test_default_contract_is_automatic():
    assert P0["benter"]["ev_gate_flip_mode"] == "auto" and AUTO["enabled"] is True
    assert P0["benter"]["ev_gate_flip_approved"] is False
    live = D._profile_cfg("normative")
    st = _state(True, BLOCKS["approved"])
    assert D.ev_gate_source_used(live, D.benter_params(st), st) == "c"
    st = _state(True, BLOCKS["not_approved"])
    src, why = D.ev_gate_decision(live, D.benter_params(st), st)
    assert src == "p_vote" and any(r.startswith("FAIL: ") for r in why)


def test_verifier_flags_an_inconsistent_block():
    chk = EFV.check_block(P0, _state(True, BLOCKS["inconsistent"]))
    assert chk["approved_stamped"] is True and chk["approved_recomputed"] is False
    assert chk["consistent"] is False and chk["ok"] is False
    assert chk["reasons"][0].startswith("MISMATCH")
    chk = EFV.check_block(P0, _state(True, BLOCKS["stale_bars"]))
    assert chk["consistent"] and not chk["thresholds_match"] and not chk["ok"]
    src, why = D.ev_gate_decision(D._profile_cfg("normative"), D.benter_params(_state(True, BLOCKS["inconsistent"])),
                                  _state(True, BLOCKS["inconsistent"]))
    assert src == "p_vote" and "inconsistent" in why[0]


def test_corrupt_state_file_fails_safe(tmp_path):
    bad = tmp_path / "method_state.json"
    bad.write_text("{not json", encoding="utf-8")
    st_e, sha_e = D.load_method_state(bad)
    st_v, sha_v = load_method_state(P0, bad)
    assert st_e is None and st_v is None and sha_e == sha_v
    src, why = D.ev_gate_decision(D._profile_cfg("normative"), D.benter_params(st_e), st_e)
    assert src == "p_vote" and "not fitted" in why[0]
    prof = dict(resolve_profile(P0, "normative"), ev_gate_flip_evidence=EFV.check_block(P0, st_v)["ok"])
    assert mt.ev_gate_on_vote(prof, mt.benter_params(P0, prof, st_v)) is True


def test_reference_profile_untouched():
    ref = D._profile_cfg("reference")
    st = _state(True, BLOCKS["approved"])
    assert D.ev_gate_decision(ref, None, st) == (None, [])
    assert resolve_profile(P0, "reference")["ev_gate_flip_mode"] == "off"
