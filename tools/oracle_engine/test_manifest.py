"""Anti-drift lock (audit F-E): the merged engine files must match
SOURCE_MANIFEST.md. Update the manifest (and record why) when intentionally
changing them — never silently. Hashes are computed over LF-normalized
content so Windows (CRLF) and Linux (LF) checkouts agree.

SCOPE (widened at P1, 2026-10-03): the lock originally covered the eight files
merged from Repo A. It now ALSO covers the two modules ported out of the TS
engine in P1 (`rank_market.py`, `manual_method_layer.py`). Those are ports of
specific TS functions, so "someone tweaked a weight and did not say so" is the
exact failure the lock exists to catch — for a port, drift from the TS it
mirrors is a defect, not a local preference.
"""
import hashlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
MANIFEST = (HERE / "SOURCE_MANIFEST.md").read_text(encoding="utf-8")

NAMES = [
    "oracle_indep_hygiene.py",
    "oracle_indep_markets.py",
    "oracle_indep_model.py",
    "oracle_indep_run.py",
    "oracle_indep_selftest.py",
    "oracle_indep_signals.py",
    "golden.py",
    "core.py",
    # P1 ports from packages/engine/src (TS -> Python).
    "rank_market.py",
    "manual_method_layer.py",
    # P2 (new, evidence + anchor).
    "anchor.py",
    "evidence.py",
    # P3/P4/P5 new modules.
    "gates_protocol.py",
    "gates_policy.py",
    "pivot.py",
    "selection.py",
    "staking.py",
    "report.py",
    "doctrine.py",
    "shadow_fields.py",
    # P6/P7 new modules.
    "audit.py",
    "market_map.py",
    "candidates.py",
    "run.py",
    "analyst.py",
]


def digest_of(name: str) -> str:
    raw = (HERE / name).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(raw).hexdigest()[:16]


def test_manifest_matches_files():
    for name in NAMES:
        digest = digest_of(name)
        assert digest in MANIFEST, f"{name} changed without SOURCE_MANIFEST.md update"


def test_manifest_names_all_files():
    for name in NAMES:
        short = name.replace("oracle_indep_", "").replace(".py", "")
        assert f"- {short}:" in MANIFEST


def test_golden_sidecar_is_committed():
    """The frozen 2026-10-02 capture is the measurement instrument for every
    promotion gate; a missing/empty one would silently turn acceptance into a
    no-op."""
    from .golden import GOLDEN_DATE, GOLDEN_SIDECAR_PATH

    assert GOLDEN_DATE == "2026-10-02"
    assert GOLDEN_SIDECAR_PATH.exists(), f"missing golden sidecar {GOLDEN_SIDECAR_PATH}"
    assert GOLDEN_SIDECAR_PATH.stat().st_size > 100_000
