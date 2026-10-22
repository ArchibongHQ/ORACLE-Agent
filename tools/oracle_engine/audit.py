"""Pre-ship audit stage: ROW-LEVEL FAIL-CLOSED, INFRASTRUCTURE FAIL-OPEN (plan §2 `audit.py`, P6).

**Plain English:** the last check before the board ships. It looks at every pick one at
a time and pulls out (quarantines) the ones that must not go out -- a stale price, a game
that already kicked off, a market nobody can trace, an Under that slipped through, a second
bet on the same match -- and lists each with the reason. One bad pick never empties a good
board. If the checker itself breaks, the board goes out UNTOUCHED with a warning, because a
broken audit must never be worse than no audit.

Ported (logic, not imports) from (all three sources deleted in P10):
  * the audit fork's ``board_gate.py``  -- the five row rules + the fail-open contract;
  * the audit fork's ``divergence.py``  -- read for the "evidence about the book, never the
    fixture" stance: nothing here feeds the tally or the seat (the audit only withholds);
  * the runtime's ``auditGate.ts`` -- the semantics: fail CLOSED per row, fail OPEN on
    infrastructure, a quarantined row never empties the rest of the board.
Nothing was ever imported from the fork.

Quarantine rules (a row can hit several; ``reason`` is the first by this priority and
``detail`` lists them all):
  1. ``under_leak``          an Under-**goals** leg (``gates_policy.is_under_goals`` on the
                             marketType, or an ``under <n>`` label) reached the board. [2026-10-22
                             WP-1b] The ban is family-aware: a corner / shots / shots-on-target /
                             cards / fouls / offsides / booking-points Under is its own family with
                             its own pivot rule and never raises this finding.
  2. ``unmapped_market``     ``marketType`` missing, not in ``contract/market_types.json`` and not a
                             count / specials type the engine DERIVES from ``allowed_markets.prefixes``
                             (``directive_select.is_count_contract_type``, WP-1b).
  3. ``kickoff_passed``      less than ``KO_BUFFER_MIN`` (10) minutes of lead at ``now_utc``
                             (board_gate / auditGate.ts constant: the leg is no longer bettable);
                             ``kickoff_unreadable`` when missing/unparseable (an unreadable
                             kickoff is not evidence the leg is bettable; selection's S5 also
                             excludes it).
  4. ``no_catalogue_price``  no catalogue entry for ``(fixture_id, market_type)`` (or the row
                             carries no usable odds): the price cannot be traced to a real quote.
                             Ids are compared as strings. A catalogue that traces NONE of a
                             board of >= 2 rows is treated as infrastructure (warning, rules 4-5
                             skipped), never as a mass quarantine.
  5. ``price_drift``         drift > 5pp (``MAX_PRICE_DRIFT_PP``, strict, as in board_gate /
                             auditGate.ts ``AUDIT_MAX_PRICE_DRIFT_PP``).
  6. ``duplicate_fixture``   a second MONEY row for a fixture already on the money board
                             (first surviving row in board order wins).
  7. ``supported_on_money_fixture``  a Supported row on a fixture that keeps a money row.
Supported rows are audited with rules 1-5 plus 7 (not 6: the Supported tier is audited
row-by-row, it is not subject to the money board's one-per-fixture rule among themselves).

DRIFT DEFINITION. board_gate.py defines drift as ``|row marketFair - catalogue de-vigged
fair|`` (nearest catalogue leg to the row's own fair), in probability units. This module's
catalogue is an injectable ``{(fixture_id, market_type): odds}`` mapping, i.e. ONE price per
market, which cannot be de-vigged. So:
  * catalogue value is a number (decimal odds): drift = ``|1/row_odds - 1/catalogue_odds|``
    (raw implied probability on both sides; the book margin cancels because both prices
    come from the same book);
  * catalogue value is ``{"odds": x, "outcomes": [o1, o2, ...]}`` (full book) AND the row
    carries ``marketFair``: board_gate's definition (power de-vig of ``outcomes`` vs
    ``marketFair``), compared against the leg whose price matches ``odds`` (nearest leg only
    when no outcome matches); without ``marketFair`` it falls back to the raw-implied form on
    ``odds``.

Row keys read (slate rows from ``report.rows_from_selection`` / ``contract/slate.schema.json``,
with the selection snake_case aliases accepted): fixture id ``eventId`` | ``fixture_id``;
fixture pair ``home`` + ``away`` (order-insensitive, used for duplicate detection when ids
differ or are absent); ``marketType`` | ``market_type``; ``bookOdds`` | ``odds``;
``kickoffUtc`` | ``kickoff_utc`` | ``kickoff``; ``marketFair``; ``market`` | ``label``;
``pickId`` | ``id``; ``track`` (``supported`` marks a Supported row).

Missing inputs are "no opinion", not a verdict: ``catalogue`` None/empty skips rules 4-5
(board_gate: an absent sidecar is an infrastructure fail-open) and ``now_utc`` None skips
rule 3; each skip adds a warning and never quarantines.

Boundaries: the TS ``auditGate.ts`` (never wired) and the 09:45 post-ship report-only job
(worker ``auditSlot.ts`` -> the fork's ``audit_run.py``) were both retired in P10; this module
is the only audit stage.

Pure: no I/O, no clock, inputs never mutated (copies returned), output order deterministic.
"""

from __future__ import annotations

import copy
import math
import re
from datetime import datetime
from typing import Any, Mapping, Sequence

from .contract import load_market_types
from .core import devig_power
from .gates_policy import _BH_UNDER_NO_LABEL, _parse_utc, is_under_goals

#: Price drift vs the catalogue, in probability units (0.05 = 5pp). Strict ``>``.
MAX_PRICE_DRIFT_PP = 0.05
#: Minutes of lead a shipped row must still have (board_gate ``KO_BUFFER_MIN`` /
#: auditGate.ts ``AUDIT_MIN_KO_LEAD_MINUTES``; board_gate's code only applied it to
#: kickoffs already in the past, which made it inert -- applied here as documented).
KO_BUFFER_MIN = 10
#: Catalogue leg identification tolerance (board_gate ``PRICE_TICK``).
PRICE_TICK = 0.005
_EPS = 1e-12

_UNDER_LABEL = re.compile(r"\bunder\s*-?\d", re.IGNORECASE)  # safety/underBan.ts:52
_NORM = re.compile(r"[^a-z0-9]+")

#: [2026-10-22 WP-1b] The Under ban is a GOALS ban (owner rule 2 / §8.1: an
#: Under-goals leg never ships, it pivots to the handicap ladder). A corner,
#: shots, shots-on-target, cards, fouls, offsides or booking-points Under is its
#: own family with its own pivot rule, so it is not a goals Under and must never
#: raise ``under_leak``. Naming the families is what stops ``_UNDER_LABEL``
#: reading "Corners - Over/Under Under 9.5" as a goals Under -- the second of the
#: two false quarantines on the 2026-10-22 board (.tmp/audit/a5-selfaudit.md
#: §4.3). The market type answers first (machine-readable); the label is the
#: fallback for a row whose type is absent, which is the state that corner Under
#: reached the gate in.
_COUNT_FAMILY_LABEL = re.compile(
    r"\b(corners?|shots?(?:\s+on\s+target)?|bookings?|cards?|fouls?|offsides?|booking\s+points?)\b",
    re.IGNORECASE)

#: Reason priority for the single ``reason`` field (``detail`` carries every hit).
_PRIORITY = (
    "under_leak",
    "unmapped_market",
    "kickoff_passed",
    "kickoff_unreadable",
    "no_catalogue_price",
    "price_drift",
    "duplicate_fixture",
    "supported_on_money_fixture",
)


# ── row accessors ───────────────────────────────────────────────────────────
def _pick(row: Mapping, *keys: str) -> Any:
    for k in keys:
        v = row.get(k)
        if v is not None and v != "":
            return v
    return None


def _norm_team(v: Any) -> str:
    return _NORM.sub(" ", str(v or "").lower()).strip()


def _is_count_family_under(mtype: Any, label: Any) -> bool:
    """True when the row is a count-family Under, i.e. never a goals Under (§23.13, WP-1b).

    The market type answers first; the label is the fallback for a row whose type
    is absent or unknown, so the "Corners - Over/Under Under 9.5" label alone
    still marks the family.
    """
    if mtype is not None and str(mtype):
        from .directive_select import is_count_contract_type   # noqa: PLC0415 - one grammar
        if is_count_contract_type(str(mtype)):
            return True
    return bool(label is not None and _COUNT_FAMILY_LABEL.search(str(label)))


def _is_mapped_market(mtype: Any, market_types: Mapping) -> bool:
    """Whether the row's ``marketType`` traces to the contract vocabulary (WP-1b).

    Two accepted spellings, both closed: a key of ``market_types`` (the contract
    table, ``contract/market_types.json``) or a count / specials type the engine
    derives from ``allowed_markets.prefixes`` via
    ``directive_select.is_count_contract_type``. Anything else -- including a
    missing type -- is unmapped.
    """
    if not mtype:
        return False
    s = str(mtype)
    if s in market_types:
        return True
    from .directive_select import is_derived_contract_type    # noqa: PLC0415 - one grammar
    return is_derived_contract_type(s)


def _odds(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) and f > 1.0 else None


def _fixture_id(row: Mapping) -> str | None:
    v = _pick(row, "eventId", "fixture_id")
    return None if v is None else str(v)


def _fixture_keys(row: Mapping) -> set[str]:
    """Identity keys of the fixture: its id and its (order-insensitive) team pair. Two rows
    are the same fixture when ANY key matches."""
    keys: set[str] = set()
    fid = _fixture_id(row)
    if fid:
        keys.add(f"id:{fid}")
    h, a = _norm_team(row.get("home")), _norm_team(row.get("away"))
    if h and a:
        keys.add("pair:" + "|".join(sorted((h, a))))
    return keys


def _pick_id(row: Mapping) -> str:
    pid = _pick(row, "pickId", "id")
    if pid is not None:
        return str(pid)
    # auditGate.ts `auditRowId` / the pipeline's rowIdOf: "home|away::market".
    return f"{row.get('home')}|{row.get('away')}::{_pick(row, 'market', 'label', 'marketType', 'market_type') or ''}"


def _fixture_name(row: Mapping) -> str:
    if row.get("home") and row.get("away"):
        return f"{row['home']} v {row['away']}"
    return _fixture_id(row) or ""


# ── drift ───────────────────────────────────────────────────────────────────
def _drift(row: Mapping, entry: Any) -> tuple[float | None, str]:
    """(drift in probability units, how it was measured). None = no usable catalogue price."""
    row_odds = _odds(_pick(row, "bookOdds", "odds"))
    if row_odds is None:
        return None, "row carries no usable odds"
    cat_odds: Any = entry
    outcomes: list[float] = []
    if isinstance(entry, Mapping):
        cat_odds = entry.get("odds")
        outcomes = [o for o in (_odds(x) for x in entry.get("outcomes") or []) if o is not None]
    fair = row.get("marketFair")
    if len(outcomes) >= 2 and isinstance(fair, (int, float)) and not isinstance(fair, bool):
        try:  # board_gate definition: de-vigged catalogue leg vs the row's own fair
            legs = devig_power(outcomes)
            # The entry names its own leg price, so compare against THAT leg; "nearest leg"
            # (board_gate, which had only a price to go on) lets a fair computed for the
            # wrong side pass. Nearest is kept only when the leg cannot be identified.
            own = _odds(cat_odds) or row_odds
            idx = [i for i, o in enumerate(outcomes) if abs(o - own) <= PRICE_TICK]
            near = legs[idx[0]] if idx else min(legs, key=lambda v: abs(v - float(fair)))
            return abs(near - float(fair)), "de-vigged fair vs catalogue book"
        except ValueError:
            pass
    c = _odds(cat_odds)
    if c is None:
        return None, "catalogue entry carries no usable odds"
    return abs(1.0 / row_odds - 1.0 / c), f"implied {1 / row_odds:.4f} vs catalogue {1 / c:.4f}"


# ── row rules 1-5 ───────────────────────────────────────────────────────────
def _cat_index(catalogue: Mapping) -> dict[tuple, Any]:
    """Normalised ``(str fixture id, str market type)`` -> the catalogue's own key, so a
    catalogue keyed by int ids still matches the slate's string ``eventId`` (a type mismatch
    must not read as 'no price' for every row)."""
    out: dict[tuple, Any] = {}
    for k in catalogue:
        if isinstance(k, tuple) and len(k) == 2:
            out.setdefault((None if k[0] is None else str(k[0]), None if k[1] is None else str(k[1])), k)
    return out


def _row_findings(
    row: Mapping, market_types: Mapping, catalogue: Mapping | None, now: datetime | None,
    cat_index: Mapping | None = None,
) -> list[tuple[str, str]]:
    if catalogue and cat_index is None:
        cat_index = _cat_index(catalogue)
    out: list[tuple[str, str]] = []
    mtype = _pick(row, "marketType", "market_type")
    label = _pick(row, "market", "label")

    # "Both Halves Under 1.5 - No" is an Over-type claim (owner market list), not an Under.
    # §23 (2026-10-15.1, B12): Under 3.5 / Under 4.5 are allowed markets — exempt from the Under ban.
    # [2026-10-22 WP-1b] ... and the ban is a GOALS ban only: a count-family Under
    # (corners / shots / shots-on-target / cards / fouls / offsides / booking
    # points) is its own family and never a goals Under, by type or by label.
    if not _is_count_family_under(mtype, label) and (
            (is_under_goals(mtype) and str(mtype) not in ("under35", "under45")) or (
                label is not None and _UNDER_LABEL.search(str(label))
                and not _BH_UNDER_NO_LABEL.search(str(label))
                and "Under 3.5" not in str(label) and "Under 4.5" not in str(label))):
        out.append(("under_leak", f"Under-goals leg on the board ({mtype or label!r}); Unders pivot to AH"))
    if not _is_mapped_market(mtype, market_types):
        out.append(("unmapped_market", f"marketType {mtype!r} is not in contract/market_types.json"))

    if now is not None:
        raw_ko = _pick(row, "kickoffUtc", "kickoff_utc", "kickoff")
        ko = _parse_utc(raw_ko) if raw_ko is not None else None
        if ko is None:
            out.append(("kickoff_unreadable", f"kickoff missing or unparseable ({raw_ko!r})"))
        elif (ko - now).total_seconds() / 60.0 < KO_BUFFER_MIN:
            out.append((
                "kickoff_passed",
                f"kickoff {ko.isoformat()} vs now {now.isoformat()}: under the {KO_BUFFER_MIN}min lead",
            ))

    if catalogue:
        fid = _fixture_id(row)
        key = cat_index.get((fid, str(mtype) if mtype else None))
        try:
            entry = None if key is None else catalogue[key]
        except KeyError:
            entry = None
        if entry is None:
            out.append(("no_catalogue_price", f"no catalogue price for fixture {fid!r} market {mtype!r}"))
        else:
            drift, how = _drift(row, entry)
            if drift is None:
                out.append(("no_catalogue_price", how))
            elif drift > MAX_PRICE_DRIFT_PP + _EPS:
                out.append((
                    "price_drift",
                    f"price drift {drift * 100:.1f}pp vs catalogue ({how}; limit {MAX_PRICE_DRIFT_PP * 100:.0f}pp)",
                ))
    return out


def _quarantine_record(row: Mapping, findings: list[tuple[str, str]]) -> dict[str, Any]:
    codes = [c for c, _ in findings]
    primary = next(p for p in _PRIORITY if p in codes)
    return {
        "pickId": _pick_id(row),
        "fixture": _fixture_name(row),
        "market": str(_pick(row, "market", "label", "marketType", "market_type") or ""),
        "reason": primary,
        "detail": "; ".join(f"{c}: {d}" for c, d in sorted(findings, key=lambda f: _PRIORITY.index(f[0]))),
    }


# ── public API ──────────────────────────────────────────────────────────────
def audit_board(
    money_rows: Sequence[dict],
    supported_rows: Sequence[dict] | None = None,
    *,
    catalogue: Mapping[tuple, Any] | None = None,
    now_utc: str | datetime | None = None,
    market_types: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Audit a board; never raises, never mutates its inputs.

    ``catalogue`` maps ``(fixture_id, market_type)`` -> decimal odds (or
    ``{"odds":..., "outcomes":[...]}``, see module docstring). ``now_utc`` is an ISO-8601 UTC
    string or datetime. ``market_types`` defaults to ``contract.load_market_types()``.

    Returns ``{"status": "OK" | "QUARANTINED" | "infrastructure_error", "money_rows",
    "supported_rows", "quarantined": [{pickId, fixture, market, reason, detail}], "warnings",
    "checked"}``. Row-level findings fail CLOSED (the row is removed and listed); any exception
    in the audit machinery fails OPEN (board returned unchanged, ``infrastructure_error``).
    """
    try:  # materialise first: a one-shot iterable consumed by a crashed audit must not
        money_rows = list(money_rows or [])  # come back EMPTY on the fail-open path
        supported_rows = list(supported_rows or [])
    except Exception:  # noqa: BLE001 - handled by the fail-open path below
        pass
    try:
        return _audit(money_rows, supported_rows, catalogue, now_utc, market_types)
    except Exception as err:  # noqa: BLE001 - infrastructure failure is fail-OPEN by contract
        try:
            money = copy.deepcopy(list(money_rows or []))
            supp = copy.deepcopy(list(supported_rows or []))
        except Exception:  # noqa: BLE001
            money = list(money_rows) if isinstance(money_rows, (list, tuple)) else []
            supp = []
        return {
            "status": "infrastructure_error",
            "money_rows": money,
            "supported_rows": supp,
            "quarantined": [],
            "warnings": [f"audit infrastructure error, board shipped unchanged: {type(err).__name__}: {err}"],
            "checked": 0,
        }


def _audit(
    money_rows: Sequence[dict],
    supported_rows: Sequence[dict] | None,
    catalogue: Mapping | None,
    now_utc: str | datetime | None,
    market_types: Mapping[str, Any] | None,
) -> dict[str, Any]:
    money_in = list(money_rows or [])
    supp_in = list(supported_rows or [])
    types = load_market_types() if market_types is None else market_types
    now = None if now_utc is None else _parse_utc(now_utc)
    if now_utc is not None and now is None:
        raise ValueError(f"now_utc is not an ISO-8601 timestamp: {now_utc!r}")

    warnings: list[str] = []
    cat_index: dict[tuple, Any] = {}
    if not catalogue:
        warnings.append("catalogue unavailable or empty: price/traceability checks skipped (no opinion, not a verdict)")
        catalogue = None
    else:
        cat_index = _cat_index(catalogue)
        rows_all = money_in + supp_in
        traced = sum(
            1 for r in rows_all
            if (_fixture_id(r), str(m) if (m := _pick(r, "marketType", "market_type")) else None) in cat_index
        )
        if len(rows_all) >= 2 and traced == 0:
            # A catalogue that traces NONE of a multi-row board is a key-scheme / wrong-day
            # infrastructure fault, not N row verdicts: fail OPEN on rules 4-5 (board_gate /
            # auditGate.ts: a partial audit must never become a mass deletion).
            warnings.append(
                f"catalogue traces 0 of {len(rows_all)} rows (key mismatch or wrong day?): "
                "price/traceability checks skipped (no opinion, not a verdict)"
            )
            catalogue = None
    if now is None:
        warnings.append("now_utc not supplied: kickoff check skipped")

    quarantined: list[dict[str, Any]] = []
    keep_money: list[dict] = []
    money_fixture_keys: set[str] = set()

    for row in money_in:
        findings = _row_findings(row, types, catalogue, now, cat_index)
        keys = _fixture_keys(row)
        if not findings and keys & money_fixture_keys:
            findings.append(("duplicate_fixture", f"{_fixture_name(row)} already has a row on the money board"))
        if findings:
            quarantined.append(_quarantine_record(row, findings))
        else:
            keep_money.append(copy.deepcopy(row))
            money_fixture_keys |= keys

    keep_supp: list[dict] = []
    for row in supp_in:
        findings = _row_findings(row, types, catalogue, now, cat_index)
        if not findings and _fixture_keys(row) & money_fixture_keys:
            findings.append((
                "supported_on_money_fixture",
                f"{_fixture_name(row)} already has a money row; Supported must not share a fixture",
            ))
        if findings:
            quarantined.append(_quarantine_record(row, findings))
        else:
            keep_supp.append(copy.deepcopy(row))

    return {
        "status": "QUARANTINED" if quarantined else "OK",
        "money_rows": keep_money,
        "supported_rows": keep_supp,
        "quarantined": quarantined,
        "warnings": warnings,
        "checked": len(money_in) + len(supp_in),
    }


def audit_slate(slate: dict[str, Any], **kw: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """Apply :func:`audit_board` to a built slate; returns ``(new_slate, audit_result)``.

    ``contract/slate.schema.json`` is closed at the top (``additionalProperties: false``) and
    declares no ``auditCensus`` key, so the census is returned SEPARATELY (``audit_result``:
    status / quarantined / warnings / checked) rather than injected into the slate. The new slate
    has the quarantined rows removed from BOTH ``selectedTop39`` and ``top39`` (each list is
    audited independently with the same rules, so identical lists stay identical; money rows =
    ``track != 'supported'``, supported rows = ``track == 'supported'``, recombined money-first
    like ``report.assemble_slate``). ``boardCounts.selectedRows`` / ``quarantinedRows`` (declared
    in the schema), ``fixtureCount`` and ``noBet`` / ``noBetCause`` are refreshed; report-only
    blobs (verdictTable, censuses) are left as the engine wrote them. On
    ``infrastructure_error`` the slate comes back as an unchanged copy. Never raises, never
    mutates ``slate``.
    """
    try:
        out = copy.deepcopy(slate)
        census: dict[str, Any] | None = None
        for key in ("selectedTop39", "top39"):  # selectedTop39 first: it supplies the census
            rows = out.get(key)
            if not isinstance(rows, list):
                continue
            res = audit_board(
                [r for r in rows if r.get("track") != "supported"],
                [r for r in rows if r.get("track") == "supported"],
                **kw,
            )
            if res["status"] == "infrastructure_error":
                return copy.deepcopy(slate), res
            out[key] = res["money_rows"] + res["supported_rows"]
            census = census or res
        if census is None:
            return out, audit_board([], [], **kw)
        board = out.get("selectedTop39", out.get("top39")) or []
        counts = out.setdefault("boardCounts", {})
        counts["selectedRows"] = len(board)
        counts["quarantinedRows"] = len(census["quarantined"])
        if "moneyRows" in counts:
            counts["moneyRows"] = sum(1 for r in board if r.get("track") != "supported")
        if "supportedRows" in counts:
            counts["supportedRows"] = sum(1 for r in board if r.get("track") == "supported")
        out["fixtureCount"] = len({(r.get("home"), r.get("away")) for r in board})
        if not any(r.get("track") != "supported" for r in board):
            out["noBet"] = True
            out.setdefault("noBetCause", "audit quarantined every money-track row")
        return out, census
    except Exception as err:  # noqa: BLE001 - fail-OPEN: return the slate untouched
        try:
            safe = copy.deepcopy(slate)
        except Exception:  # noqa: BLE001
            safe = slate
        return safe, {
            "status": "infrastructure_error",
            "money_rows": [],
            "supported_rows": [],
            "quarantined": [],
            "warnings": [f"audit infrastructure error, slate shipped unchanged: {type(err).__name__}: {err}"],
            "checked": 0,
        }
