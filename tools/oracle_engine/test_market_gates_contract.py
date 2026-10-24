"""The generated gate artefact must equal the census it claims to be (plan §1b).

``contract/market_gates.json`` is GENERATED CONTRACT DATA, not a test fixture: the
four gate sets, ``dead`` and the violations block are folded out of the committed
census sample by ``tools/build_market_census.py``, the same
``fold_row``/``assemble`` path the live walk uses. This module owns the question
the artefact exists to answer, and it answers it from the committed side only --
no ``.tmp/`` file, no clock, so a clean checkout is enough:

A. the committed sets ARE what ``assemble`` produces from the sample;
B. the parity rule holds on real data -- ``shippable`` is a subset of both
   ``gradeable`` and ``modelled``, and neither violation list has an entry;
C. every set is sorted and de-duplicated (determinism, so the CI diff is stable);
D. ``--check-gates`` says fresh on the committed file -- the exact command the
   workflow runs;
E. and it FAILS, naming the offending type, when the file drifts;
F. the union types that ship with a null quantity are pinned by name, so the
   exemption cannot quietly grow into "some types just have no quantity".

WHY E IS THE POINT. A generator with no checker is a file that rots between the
two PRs that touch it: the day ``claims.py`` starts refusing a type, or
``market_types.json`` grows a type nothing maps, the artefact silently describes
an engine that no longer exists. E is what turns that into a red build.

Every negative case writes its copy of the artefact into ``tmp_path``; there is
exactly one checked-in copy in this repo and it is a correct one.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:                       # `python tools/...`-style runs
    sys.path.insert(0, str(ROOT))

import tools.build_market_census as census  # noqa: E402
from tools.oracle_engine import claims, contract  # noqa: E402

#: The committed artefact and the sample it must be reproducible from.
ARTEFACT = ROOT / "contract" / "market_gates.json"
SAMPLE = ROOT / census.DEFAULT_SAMPLE

#: The artefact's frozen top-level schema, in the order the generator writes it.
TOP_KEYS = ["contractVersion", "generatedFrom", "note", "provenance",
            *census.GATES_TOP_KEYS, "violations"]

#: Types whose claim is a disjunction ("result OR goals"), so ``claims.py``
#: legitimately states no single quantity axis for them. Pinned by name: if a type
#: starts shipping without a quantity, F fails on that type instead of shrugging.
UNION_TYPES = frozenset({
    "home_or_over25", "home_or_under25", "away_or_over25", "away_or_under25",
})


# --------------------------------------------------------------------------- #
# the two documents under comparison
# --------------------------------------------------------------------------- #

@pytest.fixture(scope="module")
def committed() -> dict[str, Any]:
    """The artefact as it is committed -- read from disk, never regenerated here."""
    assert ARTEFACT.exists(), f"missing generated artefact {ARTEFACT}"
    return json.loads(ARTEFACT.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def sample_census() -> dict[str, Any]:
    """The census ``assemble`` folds from the sample, in memory (the oracle)."""
    return census.census_from_sample(SAMPLE)


# --------------------------------------------------------------------------- #
# A -- the committed sets are the assembled sets
# --------------------------------------------------------------------------- #

def test_committed_sets_are_what_assemble_folds_from_the_sample(
        committed: dict[str, Any], sample_census: dict[str, Any]) -> None:
    """A. No hand-editing: every set equals ``assemble``'s own output."""
    gates = sample_census["gates"]
    for key in census.GATES_TOP_KEYS:
        assert committed[key] == gates[key], (
            f"{key} in {ARTEFACT.name} differs from the census fold of "
            f"{SAMPLE.name}; regenerate with --emit-gates")
    assert committed["violations"] == gates["violations"], (
        "the violations block must be the census's own, not a hand-written summary")


def test_the_artefact_carries_its_frozen_schema(committed: dict[str, Any]) -> None:
    """A. A rename here breaks every consumer, so the keys are pinned in order."""
    assert list(committed) == TOP_KEYS, (
        f"artefact top-level keys drifted: {list(committed)}")
    assert set(committed["violations"]) == set(census.GATES_VIOLATIONS)
    assert committed["generatedFrom"] == "tools/build_market_census.py"
    assert committed["contractVersion"] == census.GATES_CONTRACT_VERSION


def test_provenance_names_the_sample_it_was_folded_from(
        committed: dict[str, Any]) -> None:
    """A. Without true provenance the artefact is an assertion, not a measurement."""
    provenance = committed["provenance"]
    assert provenance["source"] == SAMPLE.relative_to(ROOT).as_posix()
    assert provenance["sourceSha256"] == census.sha256_of(SAMPLE), (
        "the sample changed since the artefact was generated; regenerate")
    assert provenance["generatorVersion"] == census.GENERATOR_VERSION
    counts = provenance["counts"]
    for key in census.GATES_TOP_KEYS:
        assert counts[key] == len(committed[key]), f"provenance.counts.{key} is stale"
    assert counts["contractTypes"] == counts["dead"] + counts["named"]
    assert counts["sampledOutcomes"] == sample_census_outcomes()


def sample_census_outcomes() -> int:
    """The sampled outcome count, re-derived from the sample rather than trusted."""
    doc = json.loads(SAMPLE.read_text(encoding="utf-8"))
    return len(doc.get("markets") or [])


# --------------------------------------------------------------------------- #
# B -- the parity rule, measured on real data
# --------------------------------------------------------------------------- #

def test_shippable_is_a_subset_of_the_two_gates_it_needs(
        committed: dict[str, Any]) -> None:
    """B. Plan §1b item 4: shippable ⊆ gradeable and shippable ⊆ modelled."""
    shippable = set(committed["shippable"])
    assert shippable <= set(committed["gradeable"]), (
        f"shipping but not gradeable: {sorted(shippable - set(committed['gradeable']))}")
    assert shippable <= set(committed["modelled"]), (
        f"shipping but not modelled: {sorted(shippable - set(committed['modelled']))}")
    # Plus the weaker containment the four gates imply: every gated set is a subset
    # of what the vocabulary could name in the first place.
    named = set(committed["named"])
    for key in ("modelled", "gradeable", "shippable"):
        assert set(committed[key]) <= named, (
            f"{key} names types outside `named`: {sorted(set(committed[key]) - named)}")


def test_both_violation_lists_are_empty_on_the_sample(
        committed: dict[str, Any]) -> None:
    """B. A non-empty list means a gate disagrees with the set it produced."""
    assert committed["violations"]["notGradeable"] == [], (
        "shippable types the settle gate refuses: "
        f"{committed['violations']['notGradeable']}")
    assert committed["violations"]["notModelled"] == [], (
        "shippable types the claim table refuses: "
        f"{committed['violations']['notModelled']}")


# --------------------------------------------------------------------------- #
# C -- determinism of the data itself
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("key", census.GATES_TOP_KEYS)
def test_every_set_is_sorted_and_de_duplicated(committed: dict[str, Any],
                                               key: str) -> None:
    """C. Sorted, so the CI diff of a real change is one line and not a reshuffle."""
    values = committed[key]
    assert values == sorted(values), f"{key} is not sorted"
    assert len(values) == len(set(values)), f"{key} carries duplicates"


@pytest.mark.parametrize("key", ("notGradeable", "notModelled"))
def test_the_name_lists_among_the_violations_are_sorted(committed: dict[str, Any],
                                                        key: str) -> None:
    """C. The two name lists are sorted; collisions are ordered by the builder."""
    entries = committed["violations"][key]
    assert entries == sorted(entries), f"violations.{key} is not sorted"


def test_the_file_is_byte_identical_to_a_fresh_generation() -> None:
    """C. LF, 2-space indent, trailing newline.

    ``--check-gates`` compares data, so a hand-reformatted file would still pass it.
    This is the test that notices.
    """
    fresh = (json.dumps(census.sample_gates_document(), indent=2) + "\n").encode("utf-8")
    assert ARTEFACT.read_bytes() == fresh, (
        "contract/market_gates.json is not byte-identical to --emit-gates output "
        "(formatting, key order or content drifted)")


# --------------------------------------------------------------------------- #
# D -- the committed file checks fresh
# --------------------------------------------------------------------------- #

def test_check_gates_is_fresh_on_the_committed_file(
        capsys: pytest.CaptureFixture[str]) -> None:
    """D. The exact command the workflow runs, relative path and all."""
    code = census.main(["--check-gates", "contract/market_gates.json"])
    captured = capsys.readouterr()

    assert code == 0, captured.err
    assert "is fresh" in captured.out
    assert "contract/market_gates.json" in captured.out.replace("\\", "/")


def test_check_gates_refuses_to_pass_when_the_file_is_absent(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """D. A check that cannot run must say so -- never exit 0 by default."""
    code = census.main(["--check-gates", str(tmp_path / "nope.json")])

    assert code == 2, "a missing artefact is not a pass"
    assert "no gate artefact" in capsys.readouterr().err


# --------------------------------------------------------------------------- #
# E -- drift is caught, and names the offender
# --------------------------------------------------------------------------- #

def mutate(tmp_path: Path, committed: dict[str, Any], key: str, *,
           drop: str | None = None, add: str | None = None) -> Path:
    """Write a deliberately stale copy of the artefact into ``tmp_path``."""
    doc = json.loads(json.dumps(committed))         # deep copy via a JSON round trip
    values = [v for v in doc[key] if v != drop]
    if add:
        values.append(add)
        values.sort()
    doc[key] = values
    doc["provenance"]["counts"][key] = len(values)
    path = tmp_path / "market_gates_stale.json"
    path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return path


def test_check_gates_fails_on_drift_and_names_the_offending_type(
        tmp_path: Path, committed: dict[str, Any],
        capsys: pytest.CaptureFixture[str]) -> None:
    """E. The whole point of the artefact: a stale set is a red build with names."""
    dropped = committed["shippable"][0]
    path = mutate(tmp_path, committed, "shippable", drop=dropped)

    code = census.main(["--check-gates", str(path)])
    err = capsys.readouterr().err

    assert code == 1, "a stale artefact must not pass"
    assert dropped in err, f"the diff must name the moved type ({dropped}), got: {err}"
    assert "shippable" in err
    assert "drift" in err.lower()
    assert "missing from the committed file" in err


def test_check_gates_fails_in_the_other_direction_too(
        tmp_path: Path, committed: dict[str, Any],
        capsys: pytest.CaptureFixture[str]) -> None:
    """E. A type that started shipping is as much drift as one that stopped."""
    path = mutate(tmp_path, committed, "modelled", add="made_up_market_type")

    code = census.main(["--check-gates", str(path)])
    err = capsys.readouterr().err

    assert code == 1
    assert "made_up_market_type" in err
    assert "holds in the committed file" in err


def test_a_reshuffled_but_equal_file_is_not_drift(
        tmp_path: Path, committed: dict[str, Any]) -> None:
    """E. Sets are compared as sets: order alone is no reason to redden CI."""
    doc = json.loads(json.dumps(committed))
    doc["named"] = list(reversed(doc["named"]))
    path = tmp_path / "market_gates_reordered.json"
    path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")

    assert census.main(["--check-gates", str(path)]) == 0


# --------------------------------------------------------------------------- #
# F -- the null-quantity exemption is named, not open-ended
# --------------------------------------------------------------------------- #

def test_the_union_types_that_ship_without_a_quantity_are_pinned() -> None:
    """F. ``union`` claims have no single quantity axis; only these four may say so."""
    declared = {
        market_type
        for market_type in contract.load_market_types()
        if (claims.claim_for_directive(market_type, None, None)[0] or {}).get("kind")
        == "union"
    }
    assert declared == UNION_TYPES, (
        f"the union-claim types changed: new {sorted(declared - UNION_TYPES)}, "
        f"gone {sorted(UNION_TYPES - declared)} -- widen the exemption deliberately "
        f"and say why, or fix the type")
    assert census.QUANTITY_BY_CLAIM_KIND["union"] is None, (
        "an or market settles on result OR goals, so it has no single quantity axis; "
        "giving it one would be a guess wearing a contract field")


@pytest.mark.parametrize("market_type", sorted(UNION_TYPES))
def test_a_union_type_states_a_scope_but_no_quantity(market_type: str) -> None:
    """F. The exemption is narrow: no quantity, but the scope is still stated."""
    quantity, scope = census.quantity_scope(market_type, None, None)

    assert quantity is None, f"{market_type} must not be forced onto a quantity axis"
    assert scope in {"home", "away"}, f"{market_type} must still state its scope"
