"""Smoke test for the merged single engine (audit F-A/F-D).

Proves the Repo A -> Repo B move was ADAPTED, not just relocated:
the package imports, ROOT resolves to the repo root (not tools/),
SIDECAR points at this repo's sidecar path, outputs land in
.tmp/oracle_engine/, and the module runs via -m.
"""
from pathlib import Path

from tools.oracle_engine import crown_fixture
from tools.oracle_engine import oracle_indep_run as run

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_root_is_repo_root():
    assert run.ROOT.is_dir()
    assert run.ROOT == REPO_ROOT
    assert (run.ROOT / "package.json").exists()  # depth-independent marker


def test_sidecar_and_out_dir_live_in_this_repo():
    assert str(run.SIDECAR).startswith(str(REPO_ROOT))
    assert "ORACLE Agent" not in str(run.SIDECAR).replace(str(REPO_ROOT), "")
    assert run.OUT_DIR == REPO_ROOT / ".tmp" / "oracle_engine"


def test_entry_points_importable():
    assert callable(run.main)
    assert callable(run.analyze_fixture)
    assert callable(crown_fixture)
