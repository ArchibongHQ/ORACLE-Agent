"""[2026-10-03 P0 - engine-merge contract] The Python side of the TS<->Python seam.

The Python engine is becoming the single decider (plan §2). It writes a slate to
`.tmp/oracle_engine/slate_{date}.json`; the TS runtime validates that file against
`contract/slate.schema.json` before the board ships and falls back to its own on
any violation.

**Plain English:** this is the agreement book. Both programs read the SAME two
files -- the list of markets and the shape of the board -- so they cannot quietly
disagree about what a market is called or what a valid pick looks like.

**WHY THIS MODULE IS TINY ON PURPOSE.** P0 owns the contract, not the mapping.
The SportyBet market-id -> MarketType mapping (plan §4.5) is P1 work, once the
pricing modules exist to hang it off. What P0 must prove is the harder thing:
that the two languages agree on a contract TODAY, before either engine is
rewritten. A green contract test in P0 is what makes every later phase's
divergence attributable to the phase rather than to the handover.

**LAW: the schema version is checked, never assumed.** An unknown
`contractVersion` raises rather than proceeding -- reading a contract you do not
understand is how a Python run ships a board TS silently mis-reads.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
CONTRACT_DIR = ROOT / "contract"
SLATE_SCHEMA_PATH = CONTRACT_DIR / "slate.schema.json"
MARKET_TYPES_PATH = CONTRACT_DIR / "market_types.json"


def _load(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def load_slate_schema() -> dict[str, Any]:
    """The board contract. Cached at module scope: it is read on every run and
    is immutable for the life of the process."""
    global _SLATE_SCHEMA
    if _SLATE_SCHEMA is None:
        _SLATE_SCHEMA = _load(SLATE_SCHEMA_PATH)
    return _SLATE_SCHEMA


def load_market_types() -> dict[str, dict[str, Any]]:
    """{marketType: {label, side, bucket, varianceBand, underLeg}}.

    Keys are the contract vocabulary, so a lookup either resolves to a market
    both engines know or raises -- never to a plausible-looking default.
    """
    global _MARKET_TYPES
    if _MARKET_TYPES is None:
        doc = _load(MARKET_TYPES_PATH)
        _MARKET_TYPES = {row["type"]: row for row in doc["marketTypes"]}
    return _MARKET_TYPES


def contract_version() -> str:
    """The contract artifact version. Bumped by TS on any contract change; the
    Python side states it in every slate so TS can refuse a board written
    against a vocabulary it does not have."""
    global _MARKET_TYPES_DOC
    if _MARKET_TYPES_DOC is None:
        _MARKET_TYPES_DOC = _load(MARKET_TYPES_PATH)
    return str(_MARKET_TYPES_DOC["contractVersion"])


class ContractError(ValueError):
    """The slate does not satisfy the shared contract. The TS runtime treats this
    (like any spawn failure) as a reason to fall back to its own board."""


def validate_slate(slate: dict[str, Any]) -> None:
    """Raise ContractError unless `slate` satisfies `contract/slate.schema.json`.

    Uses `jsonschema` when available and degrades to a stated refusal when it is
    not: an unvalidated slate is never acceptable, and neither is pretending a
    missing dependency is a pass.
    """
    try:
        import jsonschema
    except ImportError as err:  # pragma: no cover - dependency is in requirements
        raise ContractError(
            "jsonschema is not installed; refusing to ship an unvalidated slate "
            "(pip install -r requirements.txt)"
        ) from err

    try:
        jsonschema.validate(instance=slate, schema=load_slate_schema())
    except jsonschema.ValidationError as err:
        path = "/".join(str(p) for p in err.absolute_path)
        raise ContractError(f"slate contract violation at /{path}: {err.message}") from err


def market_label(market_type: str) -> str:
    """Human label for a market type, straight from the TS-owned table.

    Never hand-written here: a Python-side label table would be a second source
    of truth for the same 150 strings, which is precisely the drift the P0
    contract exists to eliminate.
    """
    try:
        return str(load_market_types()[market_type]["label"])
    except KeyError as err:
        raise ContractError(f"unknown market type: {market_type!r}") from err


def is_under_market(market_type: str) -> bool:
    """Whether the market carries an Under leg (owner rule 2: no Under goals row
    ever ships). Derived from the TS table, which derives it from the same
    `isUnderDesc` regex the TS Under ban enforces."""
    try:
        return bool(load_market_types()[market_type]["underLeg"])
    except KeyError as err:
        raise ContractError(f"unknown market type: {market_type!r}") from err


_SLATE_SCHEMA: dict[str, Any] | None = None
_MARKET_TYPES: dict[str, dict[str, Any]] | None = None
_MARKET_TYPES_DOC: dict[str, Any] | None = None
