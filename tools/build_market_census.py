"""tools/build_market_census.py -- every scraped outcome vs the engine's vocabulary.

WHY THIS FILE EXISTS (plan §1b fix #1, ``docs/plans/FINAL_CLOSEOUT_PLAN_2026_10_24.md``)

    The 2026-10-24 coverage audit found that the book's own surface is
    244,729 outcomes, of which the engine can name 20,112 (8.2 %). That number
    was produced by a throwaway probe and lived in a markdown report, so nothing
    in the build noticed when it moved. §1b's fix is not "type 244 market names by
    hand": it is to *publish the comparison daily* and make the build fail when it
    changes silently. This module is that comparison. It walks the scraped sidecar,
    pushes every outcome through the real mappers, and writes one row per outcome
    so the blind 8.2 % becomes a tracked number an owner can watch fall.

WHAT "named" MEANS (read this before reading a row)

    ``status == "named"`` is the VOCABULARY gate only: ``market_map.map_market``
    resolved (market id, specifier, outcome desc) to a type that
    ``contract.load_market_types()`` actually carries. That is the definition the
    plan's 20,112 / 244,729 (8.2 %) uses, so ``totals.named`` is comparable to it
    line for line. Everything the row cannot do *after* it is named is reported
    separately, on the same row, as three further gates:

      ``modelled``   ``claims.uncomputable_reason(type) is None`` -- the claim
                     table (the model's own statement of what it can vote on) has
                     an entry. A named-but-unmodelled row is the ``shots_*`` class:
                     the vocabulary has a word, no model can use it.
      ``gradeable``  ``claims.settle_gate_reason(type) is None`` -- some result
                     source could settle it.
      ``shippable``  modelled AND gradeable (plan §1b item 4's parity rule:
                     shippable ⊆ gradeable and shippable ⊆ modelled).

    So a row can be named and still dead at the model gate; that is the point of
    having four gates instead of one boolean. Nothing here decides *policy* -- it
    reports what the existing functions already say.

THE FOUR PER-TYPE SETS (``gates``)

    Aggregated over the types the census actually named, plus:

      ``dead``       contract types that NO walked outcome produced. A word with
                     no price behind it -- the vocabulary is wider than the book.
      ``violations`` the parity rule measured, not assumed:
                     ``notGradeable`` / ``notModelled`` (a shippable type its own
                     grader/model refuses) and ``aliasCollisions`` (see below).

ALIAS COLLISIONS -- the SOT defect class, generically

    §1b's headline defect: SportyBet id 900393 "Shots on Target Over/Under" is
    mapped to ``shots_over_9_5`` / ``shots_under_9_5``, whose contract spelling is a
    *goals-total* spelling while ``claims.py`` says the claim is about shots on
    target (``_refusal_reason`` -> ``"shots_on_target"``). SOT therefore has three
    names and two quantities, and it was invisible for three weeks because nobody
    ever compared the feed to the vocabulary.

    The detector here does NOT know about 900393. It asks the two authorities that
    already exist for a type's *underlying quantity identity*:

      * ``claims.claim_for_directive`` -- claims.py's own doctrine is "two markets
        that mean the same thing share a claim, and one market never carries two",
        so an equal claim dict IS the same underlying quantity; and for a type the
        claim table refuses, the refusal reason names the quantity
        (``shots_on_target``, ``goal_bounds``, ...) and the mapper's own
        ``side``/``line`` says which side of the book it is.

    A (quantity, scope, line, side, claim) identity claimed by **two different
    market ids** is reported, unless ``market_map.MARKET_ID_PRECEDENCE`` already
    declares those ids to be the same economic bet (Draw No Bet as market 11 and as
    the 0 rung of market 16). That is the class the plan's CI invariant forbids: "a
    (market id, line, side) triple may map to exactly one type and one quantity".


THE COMMITTED ARTEFACT -- ``contract/market_gates.json``

    Until this file learned ``--emit-gates``, the four sets above existed only in
    memory: the census document that carries them is written to gitignored
    ``.tmp/``, so a clean checkout had nothing to check and drift was unobservable.
    The plan's acceptance criterion -- the gate sets must become GENERATED CONTRACT
    DATA, not test assertions -- therefore needs a committed artefact, and
    ``contract/market_gates.json`` is it.

    WHY A SIBLING OF ``contract/market_types.json`` AND NOT A FIELD INSIDE IT.
    ``market_types.json`` is generated from
    ``packages/engine/src/marketsV3/marketTypes.ts`` by
    ``packages/engine/test/marketTypesContract.test.ts`` and says ``Do not
    hand-edit``. The gate sets cannot be generated there: they are the opinions of
    PYTHON authorities (``claims.uncomputable_reason``, ``claims.settle_gate_reason``
    and the census walk itself), and TypeScript cannot run the census. So the
    vocabulary stays TS-generated and the gates become a second, Python-generated
    contract file beside it -- each generated by the side that can actually know it,
    neither hand-edited. Two writers of one file would be the defect; two files, one
    writer each, is the fix.

    The artefact is always folded from the CHECKED-IN census sample
    (``tools/oracle_engine/fixtures/market_census_sample.json``) and never from the
    75 MB ``.tmp/`` scrape, because a drift check that needs the scrape cannot run
    in a clean checkout. ``provenance.liveReference`` records the live 2026-10-23
    figures as reference numbers only -- they are not part of the comparison, so a
    green check never depends on a file that git ignores.

    ``--check-gates`` re-folds and exits nonzero with a per-type diff. That is what
    turns "someone edited claims.py or grew market_types.json" from a silent change
    of what can ship into a red build on the PR that did it.


HONESTY RULES

    * ``quantity`` / ``scope`` are ``null`` when the engine cannot state them --
      never parsed off a type's spelling. A refused type has no claim, so its
      scope is null even when a human would guess it.
    * ``label`` is the BOOK's own market name for the row, because that is the
      string that would become a contract label for an unnamed market. A named
      row's contract label is one lookup away (``type`` -> market_types.json).
    * An unnamed row's ``refusal`` is ``no_contract_type``: the engine refuses at
      the vocabulary gate first, so a row cannot reach the model or grader gates
      without a name. The other two codes are emitted by the same classifier when
      a row does have a type and a later gate refuses it, so the enum in the frozen
      schema is complete rather than aspirational.

CLI
    python tools/build_market_census.py --date 2026-10-23
        [--sidecar .tmp/fixtures/sportybet_today.json]
        [--out .tmp/market_census_2026-10-23.json]

    python tools/build_market_census.py --emit-gates contract/market_gates.json
    python tools/build_market_census.py --check-gates contract/market_gates.json
        [--sample tools/oracle_engine/fixtures/market_census_sample.json]

    The live walk writes exactly one JSON file. The gate modes write (or compare)
    the committed artefact, which is folded from ``--sample`` and never from the
    scrape. Exit codes: 0 fresh, 1 drift (or an empty census), 2 bad input.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:                       # importable as a module too
    sys.path.insert(0, str(ROOT))

from tools.oracle_engine import claims, contract, market_map  # noqa: E402

DEFAULT_SIDECAR = Path(".tmp") / "fixtures" / "sportybet_today.json"

#: The committed census slice the gate artefact is folded from. In ``tools/``
#: because it is test/data material for the Python side, and committed because a
#: drift check that needs the 75 MB scrape could never run in a clean checkout.
DEFAULT_SAMPLE = Path("tools") / "oracle_engine" / "fixtures" / "market_census_sample.json"

#: The artefact's own schema and the census walk that produced it, versioned
#: separately: a change to the walk that moves a set must bump ``GENERATOR_VERSION``
#: so ``--check-gates`` reports provenance drift even when the sets happen to agree.
GATES_CONTRACT_VERSION = "1.0.0"
GENERATOR_VERSION = "1.0.0"

#: The four sets, in the order the gates are met, plus the two supporting keys.
GATES_SETS = ("named", "modelled", "gradeable", "shippable")
GATES_TOP_KEYS = GATES_SETS + ("dead",)

#: The violations block, in the order the artefact writes it.
GATES_VIOLATIONS = ("notGradeable", "notModelled", "aliasCollisions")

#: Recorded, NOT recomputed: the live 2026-10-23 walk of the real scrape. It cannot
#: be part of the comparison -- ``.tmp/`` is gitignored, so CI has no sidecar -- but
#: a reader needs to know how far the committed sample is from the real book, or the
#: sample's small counts read as a coverage catastrophe instead of a fixture.
LIVE_REFERENCE: dict[str, Any] = {
    "date": "2026-10-23",
    "sidecar": ".tmp/fixtures/sportybet_today.json (75 MB, gitignored -- not committed)",
    "outcomes": 244_729,
    "named": 136,
    "modelled": 97,
    "gradeable": 131,
    "shippable": 92,
    "dead": 55,
    "note": "Measured on the 2026-10-23 live slate and recorded here for scale only. "
            "THE SETS ABOVE ARE REPRODUCIBLE FROM THE COMMITTED SAMPLE ALONE -- "
            "they are not these figures and never will be: the sample carries 24 "
            "sampled outcomes, the live book carried 244,729. A drift check must "
            "never depend on a file git ignores.",
}

#: Stated inside the artefact, because a generated file that does not say who
#: generates it and why it is not a field of ``market_types.json`` invites exactly
#: the hand-edit the sibling files forbid.
GATES_NOTE = (
    "Generated by tools/build_market_census.py --emit-gates. Do not hand-edit. "
    "WHY THIS IS A SIBLING OF market_types.json AND NOT A FIELD INSIDE IT: "
    "market_types.json is generated from packages/engine/src/marketsV3/marketTypes.ts "
    "by packages/engine/test/marketTypesContract.test.ts, and the four gate sets "
    "depend on the Python census and on claims.py (uncomputable_reason / "
    "settle_gate_reason), which TypeScript cannot compute. One writer per file, each "
    "the side that can actually know the answer. Folded from "
    "tools/oracle_engine/fixtures/market_census_sample.json only -- never from the "
    "gitignored .tmp/ scrape -- so `python tools/build_market_census.py "
    "--check-gates contract/market_gates.json` can prove these sets in a clean "
    "checkout and fail the build when they move."
)

#: The three refusal codes of the frozen schema, in the order a row meets them.
REFUSAL_NO_TYPE = "no_contract_type"
REFUSAL_NO_MODEL = "no_model"
REFUSAL_NO_GRADER = "no_grader"

#: claim kind -> the one quantity axis the plan names (§1b item 2). A kind absent
#: from this table has no single quantity (``union`` is result OR goals) and is
#: reported as null rather than forced into a bucket.
QUANTITY_BY_CLAIM_KIND: dict[str, str | None] = {
    "goals": "goals",
    "team_goals": "goals",
    "half_goals": "goals",
    "btts": "goals",          # "both teams score" is a statement about goals
    "corners": "corners",
    "cards": "cards",
    "result": "result",
    "no_draw": "result",
    "either_half": "result",
    "htft": "result",
    "union": None,            # a disjunction of result OR goals
}

#: claims.py refusal reason -> the quantity the refusal itself names. ``None``
#: entries are compound or genuinely unknown, so the census states null.
QUANTITY_BY_REFUSAL: dict[str, str | None] = {
    "shots_on_target": "sot",
    "goal_bounds": "goals",
    "both_halves": "goals",
    "sh_double_chance": "result",
    "to_qualify": "result",
    "dc_and_total": None,     # result AND goals -- no single quantity
    "unknown_market_type": None,
}

#: Contract stems whose quantity is stated by the word itself, so a refusal reason
#: must not be allowed to overrule it. ``claims.py`` refuses ``shots_*`` and
#: ``sot_*`` with ONE reason (``shots_on_target``) because neither has a claim yet.
#: That reason is right about the missing claim and wrong about the quantity for
#: ``shots_*``, whose ladder is total shots (id 900394) and not shots on target
#: (id 900393): reading the quantity off the shared refusal would file every
#: true-Shots outcome as ``quantity: "sot"``, i.e. the ledger would restate the
#: alias it exists to break. Stems rather than types because the whole ladder is
#: in play, and a new rung must not need a table edit to land on the right axis.
QUANTITY_BY_STEM: tuple[tuple[str, str], ...] = (
    ("sot_", "sot"),
    ("shots_", "shots"),
)

#: claim ``half`` spelling -> the plan's scope vocabulary.
SCOPE_BY_HALF = {"fh": "1h", "sh": "2h"}


# --------------------------------------------------------------------------- #
# the gates, one authority each
# --------------------------------------------------------------------------- #

@lru_cache(maxsize=None)
def gates_for_type(market_type: str) -> tuple[bool, bool, bool, bool]:
    """``(named, modelled, gradeable, shippable)`` for one contract type.

    Each element is a different module's opinion, not a local guess: the claim
    table says whether the model can use the type, the settle gate says whether a
    result source could grade it, and shippable is the plan's parity rule over the
    two. Cached because the sidecar carries ~245k outcomes over ~90 types.
    """
    modelled = claims.uncomputable_reason(market_type) is None
    gradeable = claims.settle_gate_reason(market_type) is None
    return True, modelled, gradeable, modelled and gradeable


def refusal_for(market_type: str | None, types: dict[str, dict[str, Any]]) -> str:
    """Why this row cannot be used, as the frozen schema's three codes.

    The gates are met in order, so the first failure is the honest answer. A row
    with no type has no contract word at all; a named row that claims.py refuses is
    ``no_model``; a named, modelable row that no result source can grade is
    ``no_grader``. Today ``map_market`` only ever returns contract words, so every
    *unnamed* row is ``no_contract_type`` -- the deeper codes are reachable on a
    named-but-unusable row and on any future mapper that names a type the claim
    table lacks.
    """
    if not market_type or market_type not in types:
        return REFUSAL_NO_TYPE
    if claims.uncomputable_reason(market_type) is not None:
        return REFUSAL_NO_MODEL
    if claims.settle_gate_reason(market_type) is not None:
        return REFUSAL_NO_GRADER
    return REFUSAL_NO_TYPE


@lru_cache(maxsize=None)
def quantity_scope(market_type: str, side: str | None,
                   line: float | None) -> tuple[str | None, str | None]:
    """``(quantity, scope)`` for one type, from claims.py and nothing else.

    A claim is claims.py's own statement of *what the bet is about*, so the
    quantity axis and the scope are read off the claim rather than off the type's
    spelling: ``team_goals`` carries its team, ``half_goals`` its half, everything
    else is match-scoped. A type with no claim falls back to the quantity its
    refusal reason names (``shots_on_target`` -> ``sot``) and gets ``scope=None``:
    the engine cannot state the scope of a market it cannot model, and guessing it
    off the name is exactly the habit §1b is trying to break.

    One exception, added 2026-10-24: when the type's own stem names a quantity
    (``QUANTITY_BY_STEM``), the stem wins over the refusal reason. ``claims.py``
    answers ``shots_on_target`` for both ``sot_*`` and ``shots_*`` because one
    reason covers two unclaimed ladders, so the reason alone cannot say which
    quantity a ``shots_*`` row is about -- and the census labelled the total-shots
    ladder ``sot`` until this exception existed. ``scope`` stays ``None``: the
    stem names a quantity, never a scope.
    """
    claim, reason = claims.claim_for_directive(market_type, side, line)
    if claim is None:
        for stem, quantity in QUANTITY_BY_STEM:
            if market_type.startswith(stem):
                return quantity, None
        return QUANTITY_BY_REFUSAL.get(reason or ""), None

    kind = str(claim.get("kind") or "")
    quantity = QUANTITY_BY_CLAIM_KIND.get(kind)
    if kind == "team_goals" or kind in ("either_half", "union"):
        scope = claim.get("team")
    elif kind == "half_goals":
        scope = SCOPE_BY_HALF.get(str(claim.get("half") or ""))
    else:
        scope = "match"
    return quantity, scope


def alias_identity(market_type: str, side: str | None,
                   line: float | None) -> tuple | None:
    """The key under which two rows are the SAME underlying quantity.

    Built from claims.py: an equal claim is claims.py's own statement that two
    markets mean the same thing ("two markets that mean the same thing share a
    claim"), so the whole claim dict -- kind, side, line, cover, and the HT side of
    an ``htft`` claim -- goes into the key, never just the side. A refused type is
    keyed on the quantity and reason its refusal states, plus the ``side``/``line``
    the mapper itself reported, so ``gb_home_1_3`` and ``gb_away_1_3`` never land
    in one bucket merely because both were refused for the same reason.

    ``None`` when neither authority can place the type, so an unknown type is never
    lumped in with a neighbour just because both are unknown.
    """
    claim, reason = claims.claim_for_directive(market_type, side, line)
    quantity, scope = quantity_scope(market_type, side, line)
    if quantity is None:
        return None
    if claim is None:
        return (quantity, scope, line, side, "refused",
                f"refused:{reason or 'unknown_market_type'}")
    canonical = ",".join(f"{k}={v}" for k, v in sorted(claim.items()))
    return (quantity, scope, claim.get("line"), claim.get("side"),
            claim.get("cover"), f"claim:{canonical}")



def declared_duplicate(ids_by_type: dict[str, set[str]]) -> bool:
    """True when ``market_map`` already declares these ids to be one bet.

    ``MARKET_ID_PRECEDENCE`` is the mapper's own record of economic duplicates
    (Draw No Bet quoted as market 11 and as the 0 rung of market 16). A group that
    is exactly one type reached from ids that tuple already lists is not a
    collision -- the mapper said so first.
    """
    if len(ids_by_type) != 1:
        return False
    ((market_type, ids),) = ids_by_type.items()
    declared = {str(i) for i in market_map.MARKET_ID_PRECEDENCE.get(market_type, ())}
    return bool(declared) and set(ids) <= declared


def alias_collisions(index: dict[tuple, dict[str, set[str]]],
                     counts: dict[tuple, int]) -> list[dict[str, Any]]:
    """Quantity identities reachable from 2+ market ids, undeclared by the mapper.

    ``index`` maps an :func:`alias_identity` key to ``{market id: {types}}``. A key
    with one id is a single market; a key with two ids is either a legitimate
    duplicate (``declared_duplicate``) or the class §1b calls a mislabelled price:
    two different feed markets the engine treats as the same underlying quantity.
    """
    out: list[dict[str, Any]] = []
    for key, ids_by_type in index.items():
        if len(ids_by_type) < 2:
            continue
        by_type: dict[str, set[str]] = defaultdict(set)
        for mid, market_types in ids_by_type.items():
            for market_type in market_types:
                by_type[market_type].add(mid)
        if declared_duplicate(by_type):
            continue
        quantity, scope, line, side, cover, statement = key
        out.append({
            "quantity": quantity,
            "scope": scope,
            "line": line,
            "side": side,
            "cover": cover,
            "statement": statement,
            "ids": sorted(ids_by_type),
            "types": sorted(by_type),
            "outcomes": int(counts.get(key, 0)),
        })

    out.sort(key=lambda row: (-row["outcomes"], str(row["quantity"]),
                              str(row["line"]), row["ids"]))
    return out


# --------------------------------------------------------------------------- #
# reading the sidecar
# --------------------------------------------------------------------------- #

def load_sidecar(path: Path) -> dict[str, Any]:
    """The scraped document. Refuses a shape it does not understand."""
    with Path(path).open(encoding="utf-8") as fh:
        doc = json.load(fh)
    if not isinstance(doc, dict):
        raise ValueError(f"{path}: a sidecar is an object with 'events', got {type(doc).__name__}")
    return doc


def events_for(doc: dict[str, Any], date: str) -> tuple[list[dict[str, Any]], str | None]:
    """Events to walk, plus a warning note when the file answers a different date.

    The scraped sidecar is a *file*, not a clock: it stamps its own ``date`` and
    its events carry no date of their own. So the honest behaviour is to filter on
    the per-event date when every event has one, and otherwise walk the file and
    say out loud that the file disagrees with ``--date`` instead of silently
    reporting an empty census.
    """
    events = [ev for ev in (doc.get("events") or []) if isinstance(ev, dict)]

    def _dated(ev: dict[str, Any]) -> Any:
        return ev.get("date") or ev.get("eventDate")

    if events and all(_dated(ev) for ev in events):
        kept = [ev for ev in events if str(_dated(ev)) == date]
        return kept, None
    file_date = str(doc.get("date") or "")
    if file_date and file_date != date:
        return events, (f"sidecar is dated {file_date!r}, census requested {date!r}; "
                        f"walking all {len(events)} events in the file")
    return events, None


# --------------------------------------------------------------------------- #
# the census
# --------------------------------------------------------------------------- #

def fold_row(market_id: str, market_type: str | None, side: str | None,
             line: float | None, group: str, *,
             named_types: set[str],
             alias_index: dict[tuple, dict[str, set[str]]],
             alias_counts: dict[tuple, int],
             by_group: dict[str, dict[str, int]],
             totals: dict[str, int]) -> None:
    """Book one walked outcome into the running aggregates.

    Factored out of :func:`build_census` because the gate artefact is folded from
    the committed sample by the SAME rule (``census_from_sample``). Two folds of one
    row must never disagree, so there is one fold: the artefact is then literally
    what the live walk would have said about the sampled rows.
    """
    if market_type:
        identity = alias_identity(market_type, side, line)
        if identity is not None:
            alias_index[identity][market_id].add(market_type)
            alias_counts[identity] += 1
        named_types.add(market_type)

    bucket = by_group.setdefault(group, {"outcomes": 0, "named": 0})
    bucket["outcomes"] += 1
    totals["outcomes"] += 1
    if market_type:
        bucket["named"] += 1
        totals["named"] += 1
    else:
        totals["unnamed"] += 1


def build_census(sidecar: Path, date: str, *,
                 generated_at: str | None = None) -> dict[str, Any]:
    """Walk every outcome in ``sidecar`` and return the frozen census document.

    One row per outcome: ``len(doc["markets"]) == doc["totals"]["outcomes"]``, so
    the file can be re-counted by a reader instead of being taken on trust.
    """
    doc = load_sidecar(sidecar)
    events, note = events_for(doc, date)
    if note:                                       # loud, not silent
        print(f"warning: {note}", file=sys.stderr)

    types = contract.load_market_types()
    rows: list[dict[str, Any]] = []
    by_group: dict[str, dict[str, int]] = {}
    named_types: set[str] = set()
    alias_index: dict[tuple, dict[str, set[str]]] = defaultdict(
        lambda: defaultdict(set))
    alias_counts: dict[tuple, int] = defaultdict(int)
    totals = {"outcomes": 0, "named": 0, "unnamed": 0}

    for event in events:
        home, away = event.get("home"), event.get("away")
        odds = event.get("odds") or {}
        if not isinstance(odds, dict):
            continue
        for market in odds.get("allMarkets") or []:
            if not isinstance(market, dict):
                continue
            market_id = str(market.get("id") or "").strip()
            specifier = market.get("specifier")
            group = str(market.get("group") or "?")
            name = str(market.get("name") or market.get("desc") or "")
            for outcome in market.get("outcomes") or []:
                if not isinstance(outcome, dict):
                    continue
                desc = outcome.get("desc") or ""
                try:
                    mapped = market_map.map_market(
                        market_id, specifier, desc,
                        market_name=name, home=home, away=away,
                    )
                except Exception as exc:            # noqa: BLE001 - the walk must not die
                    mapped = market_map.MarketMap(
                        None, None, None,
                        f"map_error:{market_id}:{type(exc).__name__}")
                market_type = (mapped.market_type
                               if mapped.market_type in types else None)
                gates = gates_for_type(market_type) if market_type else None
                if market_type:
                    quantity, scope = quantity_scope(
                        market_type, mapped.side, mapped.line)
                else:
                    quantity = scope = None
                fold_row(market_id, market_type, mapped.side, mapped.line, group,
                         named_types=named_types, alias_index=alias_index,
                         alias_counts=alias_counts, by_group=by_group,
                         totals=totals)

                rows.append({
                    "group": group,
                    "marketId": market_id,
                    "specifier": specifier,
                    "outcome": desc,
                    "label": name,
                    "type": market_type,
                    "quantity": quantity,
                    "scope": scope,
                    "line": mapped.line,
                    "side": mapped.side,
                    "status": "named" if market_type else "unnamed",
                    "refusal": None if market_type else refusal_for(
                        mapped.market_type, types),
                    "gates": {
                        "named": bool(market_type),
                        "modelled": bool(gates and gates[1]),
                        "gradeable": bool(gates and gates[2]),
                        "shippable": bool(gates and gates[3]),
                    },
                })

    return assemble(date=date, sidecar=sidecar, events=events, rows=rows,
                    by_group=by_group, totals=totals, types=types,
                    named_types=named_types, alias_index=alias_index,
                    alias_counts=alias_counts, generated_at=generated_at)


def assemble(*, date: str, sidecar: Path, events: list[dict[str, Any]],
             rows: list[dict[str, Any]], by_group: dict[str, dict[str, int]],
             totals: dict[str, int], types: dict[str, dict[str, Any]],
             named_types: set[str], alias_index: dict[tuple, dict[str, set[str]]],
             alias_counts: dict[tuple, int],
             generated_at: str | None = None) -> dict[str, Any]:
    """Fold the walk into the frozen document (schema frozen 2026-10-24)."""
    outcomes = totals["outcomes"]
    named = totals["named"]
    shippable = sorted(t for t in named_types if gates_for_type(t)[3])

    groups = {
        group: {
            "outcomes": counts["outcomes"],
            "named": counts["named"],
            "namedPct": round(100.0 * counts["named"] / counts["outcomes"], 1)
            if counts["outcomes"] else 0.0,
        }
        for group, counts in sorted(by_group.items(),
                                    key=lambda kv: (-kv[1]["outcomes"], kv[0]))
    }

    return {
        "date": date,
        "generatedAt": (generated_at
                        or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")),
        "source": {
            "sidecar": str(sidecar).replace("\\", "/"),
            "fixtures": len(events),
        },
        "totals": {
            "outcomes": outcomes,
            "named": named,
            "unnamed": totals["unnamed"],
            "namedPct": round(100.0 * named / outcomes, 1) if outcomes else 0.0,
        },
        "byGroup": groups,
        "markets": rows,
        "gates": {
            "named": sorted(named_types),
            "modelled": sorted(t for t in named_types if gates_for_type(t)[1]),
            "gradeable": sorted(t for t in named_types if gates_for_type(t)[2]),
            "shippable": shippable,
            "dead": sorted(set(types) - named_types),
            "violations": {
                # §1b item 4's parity rule, re-asked of the real functions rather
                # than assumed from the sets above: a non-empty list here means a
                # gate disagrees with the set it was supposed to produce.
                "notGradeable": [t for t in shippable
                                 if claims.settle_gate_reason(t) is not None],
                "notModelled": [t for t in shippable
                                if claims.uncomputable_reason(t) is not None],
                "aliasCollisions": alias_collisions(alias_index, alias_counts),
            },
        },
    }


# --------------------------------------------------------------------------- #
# the generated gate artefact: contract/market_gates.json
# --------------------------------------------------------------------------- #

def sha256_of(path: Path) -> str:
    """Digest of the file a provenance claim is about, over its content bytes.

    Line endings are the one thing here that is not content. ``.gitattributes``
    pins ``eol=lf``, but a fixture written by a generator on Windows -- or
    checked out before that rule existed -- carries CRLF, and then the same
    document folds to two different digests depending on who folded it. That is
    exactly how this artefact went stale: the committed ``sourceSha256`` was the
    CRLF digest, so ``--check-gates`` reported drift on the Linux runner and the
    four gate tests failed there while passing on a Windows box. Normalising
    CRLF to LF makes the digest a statement about the document, which is what
    ``provenance.sourceSha256`` claims to be. ``write_gates`` already writes the
    artefact LF-only for the same reason; this is the other half of that rule.
    """
    raw = Path(path).read_bytes()
    return hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest()


def display_path(path: Path) -> str:
    """Repo-relative POSIX path when the file is in the repo, absolute otherwise.

    Provenance is written into a committed file, so it must not carry a drive
    letter or a user name: the CI machine and this one would then never agree that
    the artefact is fresh.
    """
    resolved = Path(path).resolve()
    try:
        return resolved.relative_to(ROOT).as_posix()
    except ValueError:
        return resolved.as_posix()


def census_from_sample(sample: Path) -> dict[str, Any]:
    """Re-assemble a census document from a committed census sample.

    WHY NOT RE-WALK: the sample is a frozen *census* slice (rows, totals and the
    stamp of a live run), not a sidecar -- it carries no events to map. But the gate
    sets are folded from each named row's ``(marketId, type, side, line)``, which the
    sample carries verbatim, so re-folding it through the same :func:`fold_row` and
    :func:`assemble` the live walk uses reproduces the four sets from a clean
    checkout with no scrape and no second code path.

    ``generatedAt`` is the sample's own stamp, never the clock: a wall-clock value
    would make the artefact impossible to byte-compare in CI.

    The sample's rows are re-typed through the contract, exactly as
    :func:`build_census` does, so a row naming a type the contract has dropped is
    counted as unnamed here too rather than quietly entering the sets.
    """
    doc = load_sidecar(sample)
    rows: list[dict[str, Any]] = [row for row in (doc.get("markets") or [])
                                  if isinstance(row, dict)]
    types = contract.load_market_types()
    named_types: set[str] = set()
    alias_index: dict[tuple, dict[str, set[str]]] = defaultdict(
        lambda: defaultdict(set))
    alias_counts: dict[tuple, int] = defaultdict(int)
    by_group: dict[str, dict[str, int]] = {}
    totals = {"outcomes": 0, "named": 0, "unnamed": 0}

    for row in rows:
        market_type = row.get("type")
        fold_row(str(row.get("marketId") or ""),
                 market_type if market_type in types else None,
                 row.get("side"), row.get("line"),
                 str(row.get("group") or "?"),
                 named_types=named_types, alias_index=alias_index,
                 alias_counts=alias_counts, by_group=by_group, totals=totals)

    return assemble(date=str(doc.get("date") or ""), sidecar=sample, events=[],
                    rows=rows, by_group=by_group, totals=totals, types=types,
                    named_types=named_types, alias_index=alias_index,
                    alias_counts=alias_counts,
                    generated_at=str(doc.get("generatedAt") or ""))


def gates_document(census_doc: dict[str, Any], *, source: str,
                   source_sha256: str) -> dict[str, Any]:
    """The generated artefact: four sets, dead, violations, provenance.

    The sets and the violations block are taken verbatim from :func:`assemble`'s
    ``gates`` block, so the artefact cannot state something the census did not --
    this function adds provenance and nothing else. Key order is fixed here rather
    than left to ``sort_keys`` so the file reads in gate order (the order a row
    meets the gates) and stays byte-stable between runs.
    """
    gates = census_doc["gates"]
    counts: dict[str, int] = {key: len(gates[key]) for key in GATES_SETS}
    counts["dead"] = len(gates["dead"])
    # dead is "contract types - named types", so the two sizes add up to the
    # vocabulary without loading market_types.json a second time.
    counts["contractTypes"] = counts["dead"] + counts["named"]
    counts["aliasCollisions"] = len(gates["violations"]["aliasCollisions"])
    counts["sampledOutcomes"] = int(census_doc["totals"]["outcomes"])

    return {
        "contractVersion": GATES_CONTRACT_VERSION,
        "generatedFrom": "tools/build_market_census.py",
        "note": GATES_NOTE,
        "provenance": {
            "date": str(census_doc["date"]),
            "source": source,
            "sourceSha256": source_sha256,
            "generatorVersion": GENERATOR_VERSION,
            "counts": counts,
            "liveReference": LIVE_REFERENCE,
        },
        "named": list(gates["named"]),
        "modelled": list(gates["modelled"]),
        "gradeable": list(gates["gradeable"]),
        "shippable": list(gates["shippable"]),
        "dead": list(gates["dead"]),
        "violations": {key: gates["violations"][key] for key in GATES_VIOLATIONS},
    }


def sample_gates_document(sample: Path = DEFAULT_SAMPLE) -> dict[str, Any]:
    """The artefact, folded from a committed census sample.

    One function for ``--emit-gates`` and ``--check-gates`` both, so the writer and
    the checker can never disagree about what the artefact is supposed to contain --
    the usual way a drift check rots is that it recomputes something else.
    """
    path = Path(sample)
    if not path.is_absolute():
        path = ROOT / path
    if not path.exists():
        raise FileNotFoundError(f"no census sample at {path}")
    return gates_document(census_from_sample(path), source=display_path(path),
                          source_sha256=sha256_of(path))


def write_gates(doc: dict[str, Any], path: Path) -> Path:
    """Write the artefact deterministically: sorted sets, 2-space indent, LF only.

    The explicit ``newline`` keeps a Windows checkout from stamping CRLF into a file
    that CI compares byte for byte, and the trailing newline keeps a POSIX editor
    from adding one on the next open.
    """
    target = Path(path)
    if not target.is_absolute():
        target = ROOT / target
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(doc, indent=2) + "\n")
    return target


class EmptyCensus(ValueError):
    """A census document that carries no coverage to state.

    WHY AN EXCEPTION AND NOT AN "unavailable" STRING (review D5): "unavailable" is
    the CALLER's decision, not this module's. The one reader,
    ``tools.oracle_engine.run.market_coverage``, builds its ``(line, block)`` pair
    from the result of :func:`coverage_line` and returns ``(line, None)`` from its
    own ``except Exception`` arm, rendering the failure as
    ``coverage: census unavailable (<file>: <ExceptionClass>)`` -- the same shape it
    already uses for a missing, unreadable or half-written census. Returning a
    string instead would print correctly and still hand a zero-shaped ``block``
    back as if it were a measurement, so every caller would need a special case to
    tell "we measured 0" from "we measured nothing"; raising means the reader needs
    none, and the invariant the coverage-line tests already state -- an unavailable
    line comes with no block -- keeps holding.

    The class NAME is what reaches the board (that caller prints the class, not the
    message), so it states the reason: the census is empty.
    """


def states_nothing(doc: dict[str, Any]) -> str | None:
    """Why this census has no coverage to report, or ``None`` when it has.

    TWO SHAPES, one reason. ``outcomes == 0`` means the walk saw nothing, so every
    rate on the line would be ``0/0`` -- a percentage with no denominator. An empty
    ``named`` AND an empty ``dead`` means the gates block exists but describes no
    vocabulary at all (``dead types 0/0``), which is a document written by
    something other than this module's walk.

    DELIBERATELY NOT GUARDED: outcomes over zero with ``named == 0``. That is a
    real measurement -- the engine can name nothing on this slate -- and it is the
    most alarming line the board can print; turning it into "unavailable" would be
    the flattering zero this whole module exists to prevent, one level up.

    The reason is returned rather than raised so the caller can word the failure
    and :func:`coverage_line` can stay a pure formatter of documents that do state
    something.
    """
    outcomes = int(doc["totals"]["outcomes"])
    gates = doc["gates"]
    if not outcomes:
        return "walked 0 outcomes, so every rate in it is 0/0"
    if not gates["named"] and not gates["dead"]:
        return "carries no gate sets, so it cannot say what the vocabulary is"
    return None


def coverage_line(doc: dict[str, Any]) -> str:
    """One line, in the shape plan §1b item 7 asks to print on every board.

    EVERY COUNT IS TAKEN OVER THE ``named`` SET, and each is a set difference
    rather than the subtraction of two sizes: a size difference silently goes
    negative the day a gate's set stops being a subset of the one before it, and
    the board would then print ``-3`` as a count. The census MEASURES that parity
    in ``gates.violations`` instead of assuming it, so the line must not assume it
    either -- the committed sample already has ``gradeable`` wider than
    ``modelled``, because three named types are gradeable and unmodelled.

      ``unmodelled``    named types no claim table prices (the ``shots_*`` class).
      ``ungradeable``   named types no result source could settle.
      ``unshippable``   named types that cannot ship at all: the union of the two
                        above, which is exactly ``named - shippable`` because
                        ``shippable = modelled ∩ gradeable``.
      ``gradeable``     the real gradeable count, printed rather than implied.

    [review D7] Until 2026-10-24 the third field was computed as
    ``len(modelled) - len(shippable)``: that is neither the ungradeable count nor
    the unshippable count. It cannot see an ungradeable type the model gate already
    dropped -- those are outside ``modelled``, so subtracting two ``modelled``-side
    sizes can never reach them -- and what makes it move is a gradeable but
    unmodelled type (the ``shots_*`` class), which it then reports as ungradeable.
    ``market_coverage`` returns the gradeable set in its block and never rendered
    it; the line does now. The committed sample cannot tell the two formulas apart
    (both answer 0 there), so the difference is pinned on a synthetic document by
    ``test_coverage_line`` --
    ``test_ungradeable_is_counted_over_named_types_not_over_modelled_ones``.

    FIELD ORDER IS PART OF THE CONTRACT -- evidence docs and the owner's board
    quote this string, so ``named a/b (p %)`` stays first, ``ungradeable`` keeps
    its old slot (with the right number), and ``dead types`` / ``alias collisions``
    stay the last two. The two added fields sit between them, shortfalls first.

    A census that states nothing is REFUSED with a stated reason rather than
    rendered as a flattering zero ([review D5], :func:`states_nothing`). The CLI's
    own ``print`` therefore raises on a zero-outcome walk instead of printing
    ``named 0/0 (0.0 %)``: the exit code is unchanged (``main`` already returned 1
    for a walk that saw nothing), and the refusal is louder than the zero it
    replaced.
    """
    totals, gates = doc["totals"], doc["gates"]
    reason = states_nothing(doc)
    if reason is not None:
        raise EmptyCensus(f"census for {doc.get('date') or 'an unknown date'} "
                          f"{reason}")
    named = set(gates["named"])
    unmodelled = len(named - set(gates["modelled"]))
    ungradeable = len(named - set(gates["gradeable"]))
    unshippable = len(named - set(gates["shippable"]))
    return (f"named {totals['named']:,}/{totals['outcomes']:,} "
            f"({totals['namedPct']} %) · unmodelled types {unmodelled} · "
            f"ungradeable types {ungradeable} · unshippable types {unshippable} · "
            f"gradeable types {len(gates['gradeable'])} · dead types "
            f"{len(gates['dead'])}/{len(gates['dead']) + len(named)} · "
            f"alias collisions {len(gates['violations']['aliasCollisions'])}")


def _collision_shape(entries: list[dict[str, Any]]) -> list[list[Any]]:
    """``[quantity, side, ids]`` per reported collision -- one log line's worth."""
    return [[entry.get("quantity"), entry.get("side"), list(entry.get("ids") or ())]
            for entry in entries if isinstance(entry, dict)]


def gates_drift(committed: dict[str, Any], fresh: dict[str, Any]) -> list[str]:
    """Readable drift lines between the committed artefact and a fresh fold.

    Every line names the offending TYPE (or the offending provenance field), because
    "the gate artefact is stale" is useless in a CI log: the reader has to be able to
    tell a type that started shipping from one that stopped, and both of those from a
    contract type that appeared with no coverage behind it.

    Sets are compared as sets, so a hand-sorted file is not drift, and key by key, so
    one stale section cannot hide another.
    """
    lines: list[str] = []
    for key in ("contractVersion", "generatedFrom", "note"):
        if committed.get(key) != fresh[key]:
            lines.append(f"{key}: committed {committed.get(key)!r} != "
                         f"recomputed {fresh[key]!r}")

    old_prov = committed.get("provenance") or {}
    new_prov = fresh["provenance"]
    for key in ("date", "source", "sourceSha256", "generatorVersion"):
        if old_prov.get(key) != new_prov[key]:
            lines.append(f"provenance.{key}: committed {old_prov.get(key)!r} != "
                         f"recomputed {new_prov[key]!r}")

    for key in GATES_TOP_KEYS:
        old = set(committed.get(key) or ())
        new = set(fresh[key])
        if old - new:
            lines.append(f"{key}: {sorted(old - new)} holds in the committed file "
                         f"but not in a fresh fold")
        if new - old:
            lines.append(f"{key}: {sorted(new - old)} holds in a fresh fold but is "
                         f"missing from the committed file")

    old_violations = committed.get("violations") or {}
    for key in GATES_VIOLATIONS:
        old, new = old_violations.get(key) or [], fresh["violations"][key]
        if old == new:
            continue
        line = f"violations.{key}: {len(old)} committed vs {len(new)} recomputed"
        if key == "aliasCollisions":
            line += f" -- {_collision_shape(old)} vs {_collision_shape(new)}"
        lines.append(line)
    return lines


def emit_gates(sample: Path, path: Path) -> int:
    """Write the artefact folded from ``sample`` to ``path``."""
    doc = sample_gates_document(sample)
    written = write_gates(doc, path)
    counts = doc["provenance"]["counts"]
    print(f"wrote {display_path(written)} -- "
          f"{counts['named']} named / {counts['modelled']} modelled / "
          f"{counts['gradeable']} gradeable / {counts['shippable']} shippable types "
          f"folded from {doc['provenance']['source']}")
    return 0


def check_gates(path: Path, sample: Path = DEFAULT_SAMPLE) -> int:
    """Fail when the committed artefact disagrees with a fresh fold.

    Exit codes: 0 fresh, 1 drift, 2 the artefact is missing or unreadable -- a check
    that cannot run must say so, never pass by default.
    """
    target = Path(path)
    if not target.is_absolute():
        target = ROOT / target
    if not target.exists():
        print(f"error: no gate artefact at {display_path(target)} -- "
              f"run --emit-gates {display_path(target)} first", file=sys.stderr)
        return 2
    try:
        committed = json.loads(target.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"error: {display_path(target)} is not JSON: {exc}", file=sys.stderr)
        return 2
    if not isinstance(committed, dict):
        print(f"error: {display_path(target)} is not a JSON object", file=sys.stderr)
        return 2

    fresh = sample_gates_document(sample)
    drift = gates_drift(committed, fresh)
    if drift:
        print(f"drift: {display_path(target)} is stale -- {len(drift)} difference(s) "
              f"from a fresh fold of {fresh['provenance']['source']}:", file=sys.stderr)
        for line in drift:
            print(f"  {line}", file=sys.stderr)
        print(f"fix: python tools/build_market_census.py --emit-gates "
              f"{display_path(target)}", file=sys.stderr)
        return 1

    counts = fresh["provenance"]["counts"]
    print(f"gates: {display_path(target)} is fresh -- {counts['named']} named / "
          f"{counts['modelled']} modelled / {counts['gradeable']} gradeable / "
          f"{counts['shippable']} shippable / {counts['dead']} dead of "
          f"{counts['contractTypes']} contract types")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Walk the scraped sidecar and census every outcome against "
                    "the engine's market vocabulary (plan §1b fix #1).")
    parser.add_argument("--date", default=None,
                        help="slate date, YYYY-MM-DD (required for a live walk)")
    parser.add_argument("--sidecar", default=str(DEFAULT_SIDECAR),
                        help=f"scraped sidecar (default: {DEFAULT_SIDECAR.as_posix()})")
    parser.add_argument("--out", default=None,
                        help="output JSON (default: .tmp/market_census_<date>.json)")
    parser.add_argument("--emit-gates", default=None, metavar="PATH",
                        help="write the gate artefact (contract/market_gates.json)")
    parser.add_argument("--check-gates", default=None, metavar="PATH",
                        help="re-fold and exit nonzero when PATH is stale")
    parser.add_argument("--sample", default=str(DEFAULT_SAMPLE),
                        help="census sample the gate artefact is folded from "
                             f"(default: {DEFAULT_SAMPLE.as_posix()})")
    args = parser.parse_args(argv)

    gates_mode = bool(args.emit_gates or args.check_gates)
    if not args.date and not gates_mode:
        print("error: --date is required unless --emit-gates/--check-gates is given",
              file=sys.stderr)
        return 2

    status = 0
    if args.date:
        sidecar = Path(args.sidecar)
        if not sidecar.is_absolute() and not sidecar.exists():
            sidecar = ROOT / sidecar
        if not sidecar.exists():
            print(f"error: no sidecar at {sidecar}", file=sys.stderr)
            return 2
        out = (Path(args.out) if args.out
               else Path(".tmp") / f"market_census_{args.date}.json")
        if not out.is_absolute():
            out = ROOT / out

        doc = build_census(sidecar, args.date)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(doc, separators=(",", ":")), encoding="utf-8")

        print(f"wrote {out}")
        print(coverage_line(doc))
        status = 0 if doc["totals"]["outcomes"] else 1

    # The gate artefact is folded from --sample, never from the sidecar just walked:
    # a committed contract file has to be reproducible in a clean checkout, so both
    # verbs below read the same committed sample and nothing else.
    if args.emit_gates:
        status = emit_gates(Path(args.sample), Path(args.emit_gates)) or status
    if args.check_gates:
        status = check_gates(Path(args.check_gates), Path(args.sample)) or status
    return status


if __name__ == "__main__":                          # pragma: no cover
    raise SystemExit(main())




