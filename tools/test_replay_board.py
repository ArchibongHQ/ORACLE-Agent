"""[2026-10-17 L1b] replay_board: archived-sidecar identity guard + the two arms, on the REAL
2026-10-02 golden sidecar (same fixture tools/oracle_engine/test_run.py uses)."""
from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path

import pytest

from tools import replay_board as RB
from tools.oracle_engine import contract, directive_select, golden

DATE = golden.GOLDEN_DATE
NOW = golden.GOLDEN_NOW_UTC


def _stage(tmp_path: Path, *, sha: str | None = "auto", archive: bool = True) -> Path:
    raw = Path(golden.GOLDEN_SIDECAR_PATH).read_bytes()
    root = tmp_path / "root"
    (root / ".tmp" / "oracle_engine").mkdir(parents=True)
    if archive:
        arch = root / ".tmp" / "fixtures" / "archive"
        arch.mkdir(parents=True)
        (arch / f"sportybet_{DATE}.json.gz").write_bytes(gzip.compress(raw))
        (arch / f"sportybet_{DATE}.sha256").write_text(hashlib.sha256(raw).hexdigest() + "\n", encoding="utf-8")
    doc = {"contractVersion": contract.contract_version(), "date": DATE, "nowUtc": NOW,
           "webGateBlocked": False}
    if sha == "auto":
        doc["sidecarSha256"] = hashlib.sha256(raw).hexdigest()
    elif sha:
        doc["sidecarSha256"] = sha
    (root / ".tmp" / "oracle_engine" / f"inputs_{DATE}.json").write_text(json.dumps(doc), encoding="utf-8")
    return root


def test_refuses_when_nothing_archived(tmp_path):
    root = _stage(tmp_path, archive=False)
    with pytest.raises(RB.ReplayError, match="no archived sidecar"):
        RB.run_arm(root, DATE, "A", None, tmp_path / "o", False)


def test_refuses_a_sidecar_that_is_not_the_one_the_engine_read(tmp_path):
    root = _stage(tmp_path, sha="0" * 64)
    with pytest.raises(RB.ReplayError, match="sidecarSha256"):
        RB.run_arm(root, DATE, "A", None, tmp_path / "o", False)


def test_arm_b_needs_a_staged_state(tmp_path):
    root = _stage(tmp_path)
    with pytest.raises(RB.ReplayError, match="--state"):
        RB.run_arm(root, DATE, "B", None, tmp_path / "o", False)


def test_arms_run_and_never_leak_the_override(tmp_path):
    root = _stage(tmp_path)
    before_path = directive_select.METHOD_STATE_PATH
    before_flag = directive_select._BENTER.get("ev_gate_flip_approved")
    a = RB.run_arm(root, DATE, "A", None, tmp_path / "o", False)
    assert a["arm"] == "A" and a["picks"] > 0 and a["legs"]
    assert a["ev_gate_source_used"] == "p_vote"           # flag ships false
    assert a["parity"] == "exact", a["parity"]
    # arm B: a state with no fitted Benter must STILL give p_vote (flag alone is not enough)
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"benter": {"alpha": 0.5, "beta": 0.5, "source": "default", "n": 0}}), encoding="utf-8")
    b = RB.run_arm(root, DATE, "B", state, tmp_path / "o", False)
    assert b["arm"] == "B" and b["ev_gate_source_used"] == "p_vote"
    assert directive_select.METHOD_STATE_PATH == before_path
    assert directive_select._BENTER.get("ev_gate_flip_approved") == before_flag
    assert "| A |" in RB.to_markdown(a)
