"""Anti-drift lock (audit F-E): the six merged engine files must match
SOURCE_MANIFEST.md. Update the manifest (and record why) when intentionally
changing them — never silently. Hashes are computed over LF-normalized
content so Windows (CRLF) and Linux (LF) checkouts agree."""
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
