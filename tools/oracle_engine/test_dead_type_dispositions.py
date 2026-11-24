"""Every dead contract type must carry a written disposition (plan §1b item 6).

The criterion is "deleted or justified in writing". This module is the "in
writing" half: it pins the committed artefact, and it fails when a dead type has
no entry, when an entry has no evidence, or when a type that is NOT dead acquires
a disposition (which would mean the artefact describes an engine that no longer
exists).

WHAT CHANGED AFTER REVIEW D13. Until 2026-10-24 the only cross-check was the walk
comparison at the bottom of this file, and that one SKIPS without the gitignored
75 MB census -- so CI proved self-consistency and nothing else, while the sibling
artefact (``contract/market_gates.json``) had a real drift gate. The fold gate
below is that gate for this file. It folds ``contract/market_types.json`` against
the COMMITTED census sample in exactly the way ``python tools/build_market_census.py
--check-gates`` folds it (both call ``build_market_census.sample_gates_document``),
and it fails when a contract type is neither sample-named nor dispositioned nor
recorded as a pending deletion.

WHAT THE FOLD GATE CANNOT PROVE, said out loud. The committed sample is a
24-outcome slice: it names 21 of the contract's types, so its fold calls every
other type dead (196 of 217 when this was written). It therefore cannot decide the
live dead set -- most of those 196 are simply never sampled, not unquoted by the
feed. So this gate pins the artefact's arithmetic and its vocabulary boundaries
(``named + dead`` is the whole vocabulary; no death certificate for a word the
sample names; none for a word the contract does not carry; the 20 pending
deletions are all-or-nothing) instead of pretending a fixture measured 37 dead
types. Only the walk comparison at the bottom measures, and that one cannot run in
CI. A green run here means "the artefact agrees with every committed artefact",
never "the artefact matches the feed".
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tools.build_dead_type_dispositions as B  # noqa: E402
import tools.build_market_census as census  # noqa: E402
from tools.oracle_engine.contract import load_market_types  # noqa: E402

ARTEFACT = ROOT / "tools" / "oracle_engine" / "dead_type_dispositions.json"
#: The walk the artefact was folded from. Gitignored, so the comparison below is
#: an extra for the machine that holds it, never a CI gate.
LIVE_CENSUS = ROOT / ".tmp" / "market_census_2026-10-23_followup.json"
#: The pre-split ``shots_*`` ladder review D3 found orphaned: 10 lines x 2 sides.
RETIRED_SHOTS_LINES = [4.5, 5.5, 6.5, 7.5, 8.5, 9.5, 10.5, 11.5, 12.5, 13.5]
RETIRED_SHOTS_TYPES = sorted(
    f"shots_{side}_{int(x)}_{int(round((x % 1) * 10))}"
    for side in ("over", "under") for x in RETIRED_SHOTS_LINES)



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


def test_the_retired_superseded_block_is_pending_deletion_not_dispositioned(doc):
    """[review D3] The 20 ``shots_*`` 4.5-13.5 types were DELETED, not dispositioned.

    They were this artefact's only ``superseded`` family: 20 words nothing could
    emit, labelled byte for byte like the new ``sot_*`` words. D3's remedy was
    deletion from the TypeScript vocabulary, which has landed
    (``contract/market_types.json`` carries 217 types and none of these names), so
    they are no longer dispositions -- a disposition justifies a word the engine
    ships -- and they are named once, in ``pendingDeletion``, so the block's
    disappearance is explained in writing instead of inferred from a diff.
    """
    assert not [e for e in doc["dispositions"] if e["cause"] == "superseded"]
    pending = doc["pendingDeletion"]["types"]
    assert pending == sorted(pending), "regeneration must not reorder the file"
    # The retirement is all-or-nothing: the whole block is still pending, or it has
    # landed and the list is empty. A SUBSET is the one state where neither the
    # contract nor this artefact tells the truth.
    assert pending in (RETIRED_SHOTS_TYPES, []), pending
    dispositioned = {e["type"] for e in doc["dispositions"]}
    # No certificate for a retired word. A live ``shots_*`` line (19.5+) may still
    # be dead and dispositioned -- that is the surviving ladder, not this block.
    assert not dispositioned & set(RETIRED_SHOTS_TYPES), sorted(
        dispositioned & set(RETIRED_SHOTS_TYPES))
    assert not set(pending) & dispositioned



def test_every_contract_type_has_a_rule_or_is_deliberately_unruled():
    """A new dead family must be added to RULES, never silently skipped."""
    for e in json.loads(ARTEFACT.read_text(encoding="utf-8"))["dispositions"]:
        assert B.family_of(e["type"]), f"{e['type']} matches no rule"


# --- the fold gate: committed artefacts only, the same fold --check-gates makes ---
def test_the_fold_gate_accounts_for_the_whole_vocabulary(doc):
    """[review D13] Fold the contract against the COMMITTED sample, then account for
    every type: named by the sample, dispositioned here, or a pending deletion.

    The fold is ``build_market_census.sample_gates_document(DEFAULT_SAMPLE)`` -- the
    identical call ``--check-gates`` compares against ``contract/market_gates.json``
    -- so this gate needs no scrape and no 75 MB file. What it can and cannot prove
    is spelled out in the module docstring; the one thing it never does is skip.
    """
    fold = census.sample_gates_document(census.DEFAULT_SAMPLE)
    named_fold, dead_fold = set(fold["named"]), set(fold["dead"])
    contract = set(load_market_types())
    assert contract, "contract/market_types.json is empty or unreadable"

    # 1. The fold is a PARTITION of the committed vocabulary -- the census's own
    #    definition of dead is "contract types minus the types the walk named".
    assert not named_fold & dead_fold, sorted(named_fold & dead_fold)
    assert named_fold | dead_fold == contract, sorted(
        contract ^ (named_fold | dead_fold))

    # 2. The 20 types being retired are either all still in the vocabulary or all
    #    gone. Half-applied is the state where this file and the contract disagree.
    pending = set(doc["pendingDeletion"]["types"])
    still_there = pending & contract
    assert still_there in (pending, set()), sorted(still_there)

    # 3. The artefact's vocabulary claim is the committed contract minus whatever
    #    part of the retirement has landed, so a regenerated contract that adds or
    #    drops types makes this file stale instead of silently right.
    assert doc["contractTypes"] == len(contract) - len(still_there), (
        f"artefact says {doc['contractTypes']} contract types; the committed "
        f"contract less {len(still_there)} pending deletions is "
        f"{len(contract) - len(still_there)} -- regenerate the artefact")


def test_the_fold_gate_issues_death_certificates_only_for_unnamed_words(doc):
    """A disposition is a death certificate: only for a word the vocabulary carries
    and the fold does NOT name. Both directions have bitten (review D3: 20
    certificates for words nothing could emit)."""
    fold = census.sample_gates_document(census.DEFAULT_SAMPLE)
    named_fold, dead_fold = set(fold["named"]), set(fold["dead"])
    contract = set(load_market_types())
    dispositioned = {e["type"] for e in doc["dispositions"]}
    assert not dispositioned & named_fold, sorted(dispositioned & named_fold)
    assert dispositioned <= dead_fold, sorted(dispositioned - dead_fold)
    assert dispositioned <= contract, sorted(dispositioned - contract)
    # dead = vocabulary - named, so the recorded walk numbers must add up. This is
    # the line that catches an entry removed without the count being re-derived.
    assert doc["walkNamed"] + doc["count"] == doc["contractTypes"], (
        f"walkNamed {doc['walkNamed']} + count {doc['count']} != contractTypes "
        f"{doc['contractTypes']}: the artefact no longer adds up")
    assert doc["count"] == len(doc["dispositions"]) == len(dispositioned)


def test_the_fold_gate_states_the_sample_it_is_blind_to(doc):
    """A green fold gate is not a measurement -- pinned so nobody forgets it.

    The committed sample names 21 types; the artefact records 180 named by the live
    walk. Both numbers live in committed files, so the gap between "what CI can
    see" and "what the walk measured" is a fact here, not a claim in a commit
    message. ``len(fold["named"])`` is pinned rather than the dead count: the sample
    is the 21-name fixture, while dead follows whatever the contract carries today.
    """
    fold = census.sample_gates_document(census.DEFAULT_SAMPLE)
    assert len(fold["named"]) == 21, (
        "the committed sample changed shape: this gate, its docstring and the "
        "residual it describes all assume a 24-outcome slice naming 21 types")
    assert len(fold["dead"]) == len(load_market_types()) - 21
    assert doc["walkNamed"] > len(fold["named"]), (
        "the live walk must name more types than a 24-outcome slice can")



@pytest.mark.skipif(not LIVE_CENSUS.is_file(),
                    reason="no post-fix walk in .tmp/ (gitignored): THIS TEST PROVES "
                           "NOTHING IN CI WHEN IT SKIPS -- a green build means the "
                           "live comparison did NOT run. The fold gate above is the "
                           "only dead-set gate CI has")
def test_the_artefact_covers_exactly_the_live_dead_set(doc):
    """Optional extra for a machine that holds the walk. Skipped everywhere else.

    The walk was taken over ``walk.contractTypesAtWalk`` types; the artefact
    describes ``contractTypes``. The only difference between the two vocabularies
    is ``pendingDeletion``, so the walk's dead set minus those names is what the
    artefact must list. Subtracting them is a no-op once a walk is taken AFTER the
    retirement, which is why this reads the same in both states.
    """
    raw = LIVE_CENSUS.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    assert digest == doc["walk"]["sha256"], (
        f"{LIVE_CENSUS.name} is not the walk this artefact was folded from: "
        f"sha256 {digest} != recorded {doc['walk']['sha256']}")
    live = json.loads(raw.decode("utf-8"))
    pending = set(doc["pendingDeletion"]["types"])
    # sfpt_* words (HFPTS engine, PR 5) were registered after the walk: it never saw them.
    expected = {t for t in set(live["gates"]["dead"]) - pending if not t.startswith("sfpt_")}
    got = [e["type"] for e in doc["dispositions"] if not e["type"].startswith("sfpt_")]
    assert sorted(got) == sorted(expected)


