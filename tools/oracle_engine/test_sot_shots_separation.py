"""Two SportyBet shots ids, two contract words -- pinned (plan §1b, P8a).

THE DEFECT THIS FILE EXISTS TO STOP COMING BACK. SportyBet quotes two different
shots markets:

* id ``900393`` "Shots on Target Over/Under" -- prices 3.5..13.5;
* id ``900394`` "Shots Over/Under"          -- prices 19.5..32.5.

Both used to land on the single word ``shots_*`` (900394 was simply unmapped).
Since 2026-10-24 ``900393`` maps to ``sot_*`` and ``900394`` to ``shots_*``.

WHAT THIS SPLIT IS **NOT** [review D8 -- an earlier draft of this docstring said
the shared shots word "is what the 2026-10-23 coverage audit counted as four
``aliasCollisions``". That was false, and it is the kind of false that makes a
reader believe the slope is covered]. The four entries in
``contract/market_gates.json`` are ``ah_home_minus05`` / ``dnb_home`` /
``match_result`` (ids 1 + 11 + 16), ``ah_away_minus05`` / ``dnb_away`` /
``match_result`` (1 + 11 + 16), ``ah_home_plus05`` / ``dc_1x`` (10 + 16) and
``ah_away_plus05`` / ``dc_x2`` (10 + 16): handicap, draw-no-bet and
double-chance against the match result. Handicap-vs-result, nothing to do with
shots.

The gate could not have caught this defect anyway. It keys on (quantity, side,
line) and only reports an identity claimed by TWO market ids; before the split
exactly one id produced a ``shots_*`` word (900394 had no branch at all), and the
two ids' line sets are disjoint regardless (3.5-13.5 vs 19.5-32.5). That
disjointness is also why the split cannot make the collision count worse.

WHAT IS PINNED, AND WHY EACH PIN EARNS ITS PLACE:

A. the two ids never produce the same type, at any line either one prices;
B. every type the mapping emits exists in ``contract/market_types.json`` -- an
   emitted type outside the contract is coverage the ledger cannot see;
C. the mapped line sets equal the contract's own ``sot_*``/``shots_*`` line
   sets. This is the drift that matters: regenerate the contract with a new line
   and the mapping must be widened in the same commit, or this fails;
D. lines the feed prices but the contract does not carry (``900394`` at 31.5 and
   32.5) come back as STATED refusals naming the id, not as a widened contract
   and not as a silent None;
E. ``claims.py`` refuses both prefixes, with the same reason. Neither has a claim
   entry yet, so neither may borrow the other's meaning: the alias kill is a
   naming fix, and saying so here keeps it from being read as a grading fix;
F. no ``shots_*`` word below 19.5 has a producer at all [review D3]. The retired
   4.5-13.5 block is pinned on the MAPPING rather than on the contract, so this
   file stays honest both before and after those 20 types left
   ``market_types.json``.

The archive that measured the line sets is ``.tmp/fixtures/archive/
sportybet_2026-10-23.json.gz`` -- gitignored, so C is pinned against the contract
instead, which is the committed artefact the measurement produced.
"""
from __future__ import annotations

import pytest

from . import claims, market_map
from .contract import load_market_types

TYPES = load_market_types()
SOT_ID = "900393"
SHOTS_ID = "900394"

#: The ladder id 900393 quoted before the split: the ``shots_*`` block review D3
#: found orphaned. Spelled once here so the pins below survive its retirement --
#: while the contract still carries it the mapping must not emit it, and once it is
#: gone nothing in this file needs rewriting.
_PRE_SPLIT_SHOTS_LINES = {4.5, 5.5, 6.5, 7.5, 8.5, 9.5, 10.5, 11.5, 12.5, 13.5}


def _contract_lines(prefix: str) -> set[float]:
    """The Over lines the contract carries for ``prefix`` (``sot_`` / ``shots_``)."""
    out: set[float] = set()
    for mt in TYPES:
        if mt.startswith(prefix) and "_over_" in mt:
            _, _, whole, frac = mt.split("_")
            out.add(float(f"{whole}.{frac}"))
    return out


def _rows(prefix: str, market_id: str):
    """(market_id, specifier, desc, expected prefix) for each Over/Under line."""
    lines = market_map._SOT_LINES if prefix == "sot_" else market_map._SHOTS_LINES
    for line in sorted(lines):
        for side in ("Over", "Under"):
            yield market_id, f"total={line:g}", f"{side} {line:g}", prefix


def test_the_mapping_covers_exactly_the_contracts_vocabulary():
    """C: the SOT set is exactly the contract's; the shots set is a subset of it."""
    assert set(market_map._SOT_LINES) == _contract_lines("sot_")
    assert set(market_map._SHOTS_LINES) <= _contract_lines("shots_")
    # [review D3, 2026-10-24] The LEGACY shots_* 4.5..13.5 members are GONE from
    # the contract, so `legacy` below is empty today and this block now pins their
    # ABSENCE instead of their tolerability: the old single-word shots ladder
    # belonged to 900393 (SOT) and has no producer left on either side.
    # ``<=`` rather than ``==`` on `legacy` is the guard, not a formality: if the
    # contract ever carries a shots_* line this mapping does not price, it must be
    # one of the retired names -- a known, loud set -- and never a silently new
    # one. The second assertion is what stops the retired ladder being re-mapped
    # onto the total-shots id.
    legacy = _contract_lines("shots_") - set(market_map._SHOTS_LINES)
    assert legacy <= _PRE_SPLIT_SHOTS_LINES, legacy
    assert not (set(market_map._SHOTS_LINES) & _PRE_SPLIT_SHOTS_LINES)
    # [task_0010, 2026-10-24] 900394 quotes 31.5 and 32.5 as well, so the ladder
    # now ends there. The pin moved 30.5 -> 32.5 because those rungs were added to
    # the contract and to this mapping TOGETHER: a rung the feed really quotes and
    # the ladder did not carry was 11 markets and 22 outcome instances per slate
    # going quietly unshippable. What is still out of range is refused by name in
    # `test_out_of_set_lines_are_stated_refusals`.
    assert max(market_map._SHOTS_LINES) == 32.5
    assert min(market_map._SOT_LINES) == 3.5


def test_no_branch_can_emit_a_pre_split_shots_name():
    """F [review D3]: the retired 4.5-13.5 shots ladder has no producer left.

    Read from the code: the ONLY branches consuming the two shots ids are 900393
    (``_SOT_LINES`` -> ``sot_*``) and 900394 (``_SHOTS_LINES`` -> ``shots_*``), so
    every ``shots_*`` word this module can return has a line of 19.5 or more. The
    pin is on the MAPPING, not on the contract, which is what makes it survive the
    retirement: a stored pre-split name is answered with a named refusal rather
    than the nearest live word.
    """
    for line in sorted(_PRE_SPLIT_SHOTS_LINES):
        for side in ("Over", "Under"):
            mm = market_map.map_market(SHOTS_ID, f"total={line:g}", f"{side} {line:g}")
            assert mm.market_type is None, mm
            assert mm.unshippable_reason and mm.unshippable_reason.startswith(
                f"no_contract_type:{SHOTS_ID}"), mm
    # ...and the same 900393 line now names the OTHER quantity, never the old word
    for line in sorted(_PRE_SPLIT_SHOTS_LINES):
        mm = market_map.map_market(SOT_ID, f"total={line:g}", f"Over {line:g}")
        if mm.market_type is not None:            # 3.5 is the only SOT line below 4.5
            assert mm.market_type.startswith("sot_"), mm
    # No ``shots_*`` word this module emits may sit on a pre-split line.
    emitted = {market_map.map_market(SHOTS_ID, f"total={x:g}", f"{s} {x:g}").market_type
               for x in market_map._SHOTS_LINES for s in ("Over", "Under")}
    assert emitted and all(t and t.startswith("shots_") for t in emitted), emitted



def test_the_two_ids_never_share_a_word():
    """A: no line of either id yields a type belonging to the other id."""
    sot_lines = market_map._SOT_LINES
    shots_lines = market_map._SHOTS_LINES
    for line in sorted(set(sot_lines) | set(shots_lines)):
        for side in ("Over", "Under"):
            desc = f"{side} {line:g}"
            spec = f"total={line:g}"
            a = market_map.map_market(SOT_ID, spec, desc)
            b = market_map.map_market(SHOTS_ID, spec, desc)
            if a.market_type and b.market_type:
                assert a.market_type != b.market_type, (
                    f"line {line} desc {desc!r}: both ids mapped to "
                    f"{a.market_type!r} -- the alias is back")
            for mm, want in ((a, "sot_"), (b, "shots_")):
                if mm.market_type:
                    assert mm.market_type.startswith(want), (
                        f"id {SOT_ID if want == 'sot_' else SHOTS_ID} line {line}: "
                        f"got {mm.market_type!r}, expected the {want}* family")


def test_every_emitted_type_is_in_the_contract():
    """B: nothing the mapping emits may be invisible to the coverage ledger."""
    for prefix, mid in (("sot_", SOT_ID), ("shots_", SHOTS_ID)):
        for _mid, spec, desc, _p in _rows(prefix, mid):
            mm = market_map.map_market(mid, spec, desc)
            assert mm.unshippable_reason is None, mm
            assert mm.market_type in TYPES, (
                f"{mid} {spec} {desc!r} -> {mm.market_type!r} is not in "
                "contract/market_types.json")


@pytest.mark.parametrize("mid,line", [(SOT_ID, 14.5), (SOT_ID, 2.5),
                                      (SHOTS_ID, 18.5), (SHOTS_ID, 33.5)])
def test_out_of_set_lines_are_stated_refusals(mid, line):
    """D: a line the scheme does not carry is refused BY NAME, never widened."""
    mm = market_map.map_market(mid, f"total={line:g}", f"Over {line:g}")
    assert mm.market_type is None
    assert mm.unshippable_reason and mm.unshippable_reason.startswith(
        f"no_contract_type:{mid}"), mm


def test_both_prefixes_are_refused_without_a_borrowed_meaning():
    """E: one refusal reason for two words -- a missing claim, not a missing stat."""
    for mt in ("sot_over_4_5", "sot_under_9_5", "shots_over_21_5",
               "shots_under_19_5"):
        assert mt in TYPES
        assert claims.uncomputable_reason(mt) == "shots_on_target"
        assert claims.claim_for(mt, None, None) is None


def test_the_old_shared_word_is_gone():
    """The single ``_SHOT_LINES`` constant is what made one word of two ids."""
    assert not hasattr(market_map, "_SHOT_LINES"), (
        "market_map still exposes the shared _SHOT_LINES constant: the two shots "
        "ids must not share a line set or a prefix")
