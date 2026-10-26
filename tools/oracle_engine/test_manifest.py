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
import re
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
    # intel (plan FIXTURE_INTELLIGENCE_ENGINE_PLAN_2026_10_25): the two new engine
    # modules are guarded from the day they land. They hold the alignment formula and
    # the block contract — the two pieces a silent tweak could move a `support` value
    # through, which is exactly what this lock is for.
    "intel_contract.py",
    "intel_alignment.py",
    # `directive_select.py` joins the lock with the intel work: it now owns the §4.5
    # rule (the `support_min` comparison, the `switch_delta` test, the tier downgrade,
    # the `k_f` tie-break). A silent edit to any of those moves a support-driven
    # decision, which is precisely what a digest lock is for.
    "directive_select.py",
]


def digest_of(name: str) -> str:
    raw = (HERE / name).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(raw).hexdigest()[:16]


#: Explicit labels where the derived one collides.
#:
#: `oracle_indep_run.py` and `run.py` both derive to ``run``, so the manifest carried two
#: ``- run:`` lines and the pair-set below could not tell them apart: a digest recorded for
#: one file satisfied the assertion for the other. On 2026-10-26 that cost a manual fix — a
#: script updating "the first ``- run:`` line" wrote the wrong digest and this test failed
#: with a message naming neither file. The override goes on `oracle_indep_run.py` rather
#: than on `run.py`, because `run` is the name the rest of the repo uses for the engine
#: entry point.
SHORT = {"oracle_indep_run.py": "oracle_indep_run"}


def short_name(name: str) -> str:
    """The manifest label for ``name``: explicit where it collides, derived otherwise."""
    return SHORT.get(name, name.replace("oracle_indep_", "").replace(".py", ""))


def digest_lines() -> set[tuple[str, str]]:
    """The canonical ``- <short>: <digest>`` pairs, parsed.

    Parsed rather than substring-matched: the old assertion (`digest in MANIFEST`) was
    satisfied by a hash pasted anywhere in the prose — including the changelog — so a file
    could show a stale digest on its canonical line while a fresh copy of the same hash sat
    in a sentence.

    Membership stays pair-wise even though the labels are now unique (`SHORT`): a store that
    maps name -> digest would let a repeated label silently overwrite, which is exactly the
    failure `test_short_names_are_unique` now prevents.
    """
    pairs: set[tuple[str, str]] = set()
    for line in MANIFEST.splitlines():
        m = re.match(r"^- ([A-Za-z][A-Za-z0-9_]*):\s+([0-9a-f]{16})\s*$", line)
        if m:
            pairs.add((m.group(1), m.group(2)))
    return pairs


def test_manifest_matches_files():
    recorded = digest_lines()
    for name in NAMES:
        short = short_name(name)
        digest = digest_of(name)
        assert (short, digest) in recorded, (
            f"{name} changed without SOURCE_MANIFEST.md update "
            f"(expected a canonical `- {short}: {digest}` line)")


def test_manifest_names_all_files():
    for name in NAMES:
        assert f"- {short_name(name)}:" in MANIFEST


def test_short_names_are_unique():
    """One file, one label — the collision that made a digest ambiguous."""
    stray = sorted(set(SHORT) - set(NAMES))
    assert not stray, f"SHORT names files that are not in NAMES: {stray}"
    labels = [short_name(name) for name in NAMES]
    dupes = sorted({lab for lab in labels if labels.count(lab) > 1})
    assert not dupes, (
        f"{dupes} is the short name of more than one file in NAMES; add an explicit "
        "SHORT override so each file gets its own manifest line")


def test_manifest_has_no_duplicate_labels():
    """The document itself must not repeat a label, whatever the mapping says."""
    labels = [m.group(1) for line in MANIFEST.splitlines()
              if (m := re.match(r"^- ([A-Za-z][A-Za-z0-9_]*):\s+[0-9a-f]{16}\s*$", line))]
    dupes = sorted({lab for lab in labels if labels.count(lab) > 1})
    assert not dupes, f"SOURCE_MANIFEST.md lists {dupes} more than once"


def test_golden_sidecar_is_committed():
    """The frozen 2026-10-02 capture is the measurement instrument for every
    promotion gate; a missing/empty one would silently turn acceptance into a
    no-op."""
    from .golden import GOLDEN_DATE, GOLDEN_SIDECAR_PATH

    assert GOLDEN_DATE == "2026-10-02"
    assert GOLDEN_SIDECAR_PATH.exists(), f"missing golden sidecar {GOLDEN_SIDECAR_PATH}"
    assert GOLDEN_SIDECAR_PATH.stat().st_size > 100_000
