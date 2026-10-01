"""Anti-drift lock (audit F-E): the six merged engine files must match
SOURCE_MANIFEST.md. Update the manifest (and record why) when intentionally
changing them — never silently."""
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
]


def test_manifest_matches_files():
    for name in NAMES:
        digest = hashlib.sha256((HERE / name).read_bytes()).hexdigest()[:16]
        assert digest in MANIFEST, f"{name} changed without SOURCE_MANIFEST.md update"


def test_manifest_names_all_files():
    for name in NAMES:
        short = name.replace("oracle_indep_", "").replace(".py", "")
        assert f"- {short}:" in MANIFEST
