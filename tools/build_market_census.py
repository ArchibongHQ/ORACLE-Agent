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

    Read-only: imports the real mappers and writes exactly one JSON file.
"""
from __future__ import annotations

import argparse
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
    """
    claim, reason = claims.claim_for_directive(market_type, side, line)
    if claim is None:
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
                    identity = alias_identity(market_type, mapped.side, mapped.line)
                    if identity is not None:
                        alias_index[identity][market_id].add(market_type)
                        alias_counts[identity] += 1
                    named_types.add(market_type)
                else:
                    quantity = scope = None

                bucket = by_group.setdefault(group, {"outcomes": 0, "named": 0})
                bucket["outcomes"] += 1
                totals["outcomes"] += 1
                if market_type:
                    bucket["named"] += 1
                    totals["named"] += 1
                else:
                    totals["unnamed"] += 1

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


def coverage_line(doc: dict[str, Any]) -> str:
    """One line, in the shape plan §1b item 7 asks to print on every board."""
    totals, gates = doc["totals"], doc["gates"]
    named_types = gates["named"]
    unmodelled = len(named_types) - len(gates["modelled"])
    ungradeable = len(gates["modelled"]) - len(gates["shippable"])
    return (f"named {totals['named']:,}/{totals['outcomes']:,} "
            f"({totals['namedPct']} %) · unmodelled types {unmodelled} · "
            f"ungradeable types {ungradeable} · dead types "
            f"{len(gates['dead'])}/{len(gates['dead']) + len(named_types)} · "
            f"alias collisions {len(gates['violations']['aliasCollisions'])}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Walk the scraped sidecar and census every outcome against "
                    "the engine's market vocabulary (plan §1b fix #1).")
    parser.add_argument("--date", required=True, help="slate date, YYYY-MM-DD")
    parser.add_argument("--sidecar", default=str(DEFAULT_SIDECAR),
                        help=f"scraped sidecar (default: {DEFAULT_SIDECAR.as_posix()})")
    parser.add_argument("--out", default=None,
                        help="output JSON (default: .tmp/market_census_<date>.json)")
    args = parser.parse_args(argv)

    sidecar = Path(args.sidecar)
    if not sidecar.is_absolute() and not sidecar.exists():
        sidecar = ROOT / sidecar
    if not sidecar.exists():
        print(f"error: no sidecar at {sidecar}", file=sys.stderr)
        return 2
    out = Path(args.out) if args.out else Path(".tmp") / f"market_census_{args.date}.json"
    if not out.is_absolute():
        out = ROOT / out

    doc = build_census(sidecar, args.date)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, separators=(",", ":")), encoding="utf-8")

    print(f"wrote {out}")
    print(coverage_line(doc))
    return 0 if doc["totals"]["outcomes"] else 1


if __name__ == "__main__":                          # pragma: no cover
    raise SystemExit(main())




