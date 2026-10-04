"""The STE inventory must agree with the artefacts it describes.

`docs/evidence/STE_INVENTORY.md` is generated, so it only stays true if the
generator is re-run AND the things it quotes have not moved underneath it. The
second half is what this file checks, because the failure mode is specific: the
document kept saying "144,572 visible text nodes, 20.4 MB" and "Not yet done:
renderer tagging and conversion" long after both were false. Nobody read it as
stale, because it was a generated file with a fresh timestamp.

So each claim the document makes about an artefact is compared with the artefact:

  * the node count, the finding count and the rule breakdown it prints must equal
    tools/testdata/ste_golden/baseline.json;
  * the fixture size and the removed-payload size must equal the provenance
    record;
  * regenerating must produce this exact file, so the committed copy is never
    older than the source it was built from;
  * it must not carry a "Not yet done" section, because that list is how the
    document lied in the first place.

The regeneration check is the expensive one, so it runs only when the source
files are newer than the document - the same trick a Makefile uses, and it keeps
this inside the pytest budget.
"""

from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import re
import subprocess
import sys

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

INVENTORY = REPO / "docs" / "evidence" / "STE_INVENTORY.md"
GENERATOR = REPO / "tools" / "build_ste_inventory.py"
BASELINE = REPO / "tools" / "testdata" / "ste_golden" / "baseline.json"
PROVENANCE = REPO / "tools" / "testdata" / "ste_golden" / "ste-fixture-provenance.json"


def _doc() -> str:
    assert INVENTORY.is_file(), f"missing {INVENTORY}; run tools/build_ste_inventory.py"
    return INVENTORY.read_text(encoding="utf-8")


def test_the_node_and_finding_counts_match_the_baseline():
    """The numbers in the "measured report" table must be the ratchet's numbers."""
    base = json.loads(BASELINE.read_text(encoding="utf-8-sig"))
    doc = _doc()

    m = re.search(r"\| Visible text nodes linted \| \*\*([\d,]+)\*\* \|", doc)
    assert m, "the inventory no longer prints a node count"
    assert int(m.group(1).replace(",", "")) == base["nodes_linted"], (
        f"the inventory says {m.group(1)} nodes and the ratchet baseline says "
        f"{base['nodes_linted']:,}; regenerate the inventory"
    )

    m = re.search(r"\| Untagged nodes \| \*\*(\d+)\*\* \|", doc)
    assert m, "the inventory no longer prints an untagged count"
    assert int(m.group(1)) == base["nodes_untagged"]

    m = re.search(r"\| Findings against the ratchet \| \*\*(\d+)\*\* across", doc)
    assert m, "the inventory no longer prints a finding count"
    assert int(m.group(1)) == base["total_errors"], (
        f"the inventory says {m.group(1)} findings and the baseline says "
        f"{base['total_errors']}; regenerate the inventory"
    )

    # Every rule the baseline gates on is named in the findings table.
    section = doc.split("### The findings still on the report")[-1]
    for rule in base["errors_by_rule"]:
        assert f"| {rule} |" in section, (
            f"the baseline gates on rule {rule} but the inventory's findings table "
            "does not mention it"
        )


def test_the_sizes_match_the_fixture_provenance():
    """The MB figures must come from the fixture record, not from memory."""
    prov = json.loads(PROVENANCE.read_text(encoding="utf-8"))
    doc = _doc()

    assert f"`{prov['date']}`" in doc, "the inventory names a different fixture date"
    m = re.search(r"\| Rendered size \| ([\d.]+) MB \|", doc)
    assert m, "the inventory no longer prints the rendered size"
    assert abs(float(m.group(1)) - prov["raw_bytes"] / 1e6) < 0.05, (
        f"the inventory says {m.group(1)} MB and the provenance record says "
        f"{prov['raw_bytes'] / 1e6:.1f} MB"
    )
    m = re.search(r"\| Committed fixture \| ([\d.]+) MB, after removing ([\d.]+) MB", doc)
    assert m, "the inventory no longer prints the fixture size"
    assert abs(float(m.group(1)) - prov["fixture_bytes"] / 1e6) < 0.02
    assert abs(float(m.group(2)) - prov["script_bytes_removed"] / 1e6) < 0.05


def test_it_does_not_still_claim_work_that_shipped():
    """The "Not yet done" list is how this document lied. It must not come back.

    Every item on the old list shipped: the reason-code fields, the renderer
    tagging, the commentary parser, the Glossary panel, the render-time gate and
    the golden render test. A regenerated document that reintroduces the heading
    is asserting work that is done, which is the exact failure a reviewer cannot
    see.
    """
    doc = _doc()
    assert "## Not yet done" not in doc, (
        "the inventory still has a 'Not yet done' section; the shipped items "
        "belong in the table that replaced it"
    )

    # The completed rows DO name the work, so the wording has to be checked as it
    # appeared in the open list: a bare bullet under the heading. Looking for the
    # phrase anywhere in the document would fail on the shipped table, which
    # mentions the same work on purpose.
    open_list = doc.split("## Shipped, and what is still open")[0]
    for shipped in (
        "Engine reason-code fields",
        "Renderer tagging and conversion",
        "Commentary parser, Glossary panel, render-time gate",
        "The golden render test, which waits on the replay harness",
    ):
        assert shipped not in open_list, (
            f"the inventory still lists as open, above the shipped table: {shipped}"
        )


def test_the_renderer_blocks_are_not_all_todo():
    """A status column where every row reads `todo` tells a reviewer nothing.

    The blocks were converted on 2026-10-03 and 2026-10-04. If the table ever
    goes back to uniformly `todo`, either the generator was reverted or the
    conversions were, and both need a human.
    """
    doc = _doc()
    section = doc.split("## Renderer blocks")[1].split("##")[0]
    rows = [
        line
        for line in section.splitlines()
        if line.startswith("| ") and "---" not in line and not line.startswith("| Block")
    ]
    assert rows, "the renderer block table is empty"
    statuses = [row.rsplit("|", 2)[1].strip() for row in rows]
    assert statuses.count("todo") <= 1, (
        f"{statuses.count('todo')} of {len(statuses)} renderer blocks read `todo`; "
        "the conversions are recorded in the renderer"
    )
    assert statuses.count("wired") >= len(statuses) - 2


def test_regenerating_reproduces_the_committed_file():
    """The committed copy is never older than the source it was built from.

    Skipped when the generator and its inputs are all older than the document,
    so this costs nothing on a quiet tree and catches the case that matters: a
    new prose site added to the engine with the inventory left behind.
    """
    doc_mtime = INVENTORY.stat().st_mtime
    inputs = [GENERATOR, REPO / "packages/engine/src/report/ste/phrasebook.json"]
    for rel in (
        "tools/build_ste_inventory.py",
        "packages/engine/src/marketsV3/oracleBetMarketEngine.ts",
        "packages/engine/src/marketsV3/familyLadder.ts",
        "packages/runtime/src/reportPatterns.ts",
    ):
        inputs.append(REPO / rel)
    newest = max(p.stat().st_mtime for p in inputs if p.is_file())
    if newest <= doc_mtime:
        return  # the document is already current

    before = INVENTORY.read_bytes()
    subprocess.run(
        [sys.executable, str(GENERATOR)], cwd=REPO, check=True, capture_output=True
    )
    after = INVENTORY.read_bytes()
    assert after == before, (
        "docs/evidence/STE_INVENTORY.md is out of date with respect to the source. "
        "Run: python tools/build_ste_inventory.py"
    )