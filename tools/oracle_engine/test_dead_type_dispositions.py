"""Every dead contract type must carry a written disposition (plan §1b item 6).

The criterion is "deleted or justified in writing". This module is the "in
writing" half: it pins the committed artefact, and it fails when a dead type has
no entry, when an entry has no evidence, or when a type that is NOT dead acquires
a disposition (which would mean the artefact describes an engine that no longer
exists).

The wide check -- exact equality with a live walk's dead set -- runs only when the
post-fix walk is present, because ``.tmp/`` is gitignored and a clean checkout has
no 244,729-outcome census. The narrow checks always run, so the file cannot rot
away from its own schema in CI.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tools.build_dead_type_dispositions as B  # noqa: E402

ARTEFACT = ROOT / "tools" / "oracle_engine" / "dead_type_dispositions.json"
LIVE_CENSUS = ROOT / ".tmp" / "market_census_2026-10-23_postfix.json"


@pytest.fixture(scope="module")
def doc():
    return json.loads(ARTEFACT.read_text(encoding="utf-8"))


def test_the_count_matches_the_entries(doc):
    assert doc["count"] == len(doc["dispositions"])
    assert doc["count"] > 0


def test_the_entries_are_sorted_and_unique(doc):
    types = [e["type"] for e in doc["dispositions"]]
    assert types == sorted(types), "regeneration must not reorder the file"
    assert len(set(types)) == len(types), "a type appears twice"


def test_every_entry_carries_evidence_and_a_legal_cause(doc):
    for e in doc["dispositions"]:
        assert e["cause"] in B.CAUSES, e
        assert e["disposition"] in B.DISPOSITIONS, e
        assert isinstance(e["evidence"], str) and len(e["evidence"]) > 20, e
        assert e["ids"] and all(str(i).strip() for i in e["ids"]), e
        assert B.family_of(e["type"]) == e["family"], e


def test_the_declared_tallies_match_the_entries(doc):
    from collections import Counter
    assert doc["byCause"] == dict(sorted(Counter(e["cause"] for e in doc["dispositions"]).items()))
    assert doc["byDisposition"] == dict(sorted(
        Counter(e["disposition"] for e in doc["dispositions"]).items()))
    assert doc["recoverableCount"] == sum(
        1 for e in doc["dispositions"]
        if e["cause"] in ("id_unmapped", "line_excluded")
        and e["disposition"] in ("map", "widen")), (
        "recoverable means a type a mapping branch or a wider line set could "
        "actually rescue; a family refused wholesale (gb_*) is not recoverable")


def test_the_superseded_block_is_exactly_the_legacy_shots_ladder(doc):
    """The 20 superseded members are the shots_* 4.5-13.5 types, nothing else."""
    got = sorted(e["type"] for e in doc["dispositions"] if e["cause"] == "superseded")
    lines = [4.5, 5.5, 6.5, 7.5, 8.5, 9.5, 10.5, 11.5, 12.5, 13.5]
    want = sorted(f"shots_{side}_{int(x)}_{int(round((x % 1) * 10))}"
                  for side in ("over", "under") for x in lines)
    assert got == want


def test_every_contract_type_has_a_rule_or_is_deliberately_unruled():
    """A new dead family must be added to RULES, never silently skipped."""
    for e in json.loads(ARTEFACT.read_text(encoding="utf-8"))["dispositions"]:
        assert B.family_of(e["type"]), f"{e['type']} matches no rule"


@pytest.mark.skipif(not LIVE_CENSUS.is_file(),
                    reason="no post-fix walk in .tmp/ (gitignored)")
def test_the_artefact_covers_exactly_the_live_dead_set(doc):
    live = json.loads(LIVE_CENSUS.read_text(encoding="utf-8"))
    assert sorted(e["type"] for e in doc["dispositions"]) == sorted(live["gates"]["dead"])
