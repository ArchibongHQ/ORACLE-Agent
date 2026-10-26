"""Fixture Intelligence — the ONE reader of the `intel` sidecar block.

Plan: `docs/plans/FIXTURE_INTELLIGENCE_ENGINE_PLAN_2026_10_25.md` §4.2 (the contract) and
§4.3 (the one new number). Frozen interface:
`docs/plans/FIXTURE_INTEL_INTERFACE_FREEZE.md` § `intel_contract.py`.

**WHY THIS MODULE EXISTS.** Three consumers in two languages read the same fixture block.
If each re-derived "does this fixture have intelligence, and what does it say", the answers
would drift, and a drift in a *veto* input is a board change nobody measured. So there is
exactly one reader, and it makes two different failures into the same answer.

**THE RULE THIS MODULE ENFORCES: `None`, never `50`** (§4.3). When no matrix row or no
source speaks to a market, `support_of` returns `None` and the market is labelled
`intel: n/a`; it is never imputed a neutral 50, because an imputed mid-point is how a
fabricated number enters a board and then a rank key.

**WHY NOTHING HERE RAISES.** A raise turns a data outage into a board outage (§5.5, §9.2).
A missing, truncated, half-merged or foreign-shaped `intel` block must degrade to the
pre-feature behaviour — no support, no veto, no note — not to a failed run. That is also
why ``IntelError`` exists but is never raised by the readers below: the *writer* may refuse
to emit a block; the *reader* may only shrug.

**Pure.** No I/O, no network, no `datetime.now()`: ``now`` is always a parameter (§5.2 —
the clock belongs to the run, not to this function).

Consumers: `candidates.py` (attach), `report.py` / `analyst.py` (visibility),
`directive_select.py` (tie-break, gate, verdict). All of them must be a no-op while
``method_params.intel.enabled`` is false — `parse_intel` returns ``None`` for
``{"enabled": false}`` so that the flag and the data always agree.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

# §4.2. "unavailable" is a *stated* absence; a missing block is a different thing (None).
INTEL_STATUSES = ("complete", "partial", "unavailable")
# §4.2. A block missing any of these is not a record, it is a rumour.
REQUIRED_KEYS = (
    "version",
    "status",
    "generatedAtUtc",
    "ttlMinutes",
    "matrix",
    "sources",
    "alignment",
)
# §4.4: `na` is not `fail` — it passes through and can never veto.
_ALIGNMENT_STATUSES = ("complete", "partial", "na")
_SUPPORT_MIN = 0.0
_SUPPORT_MAX = 100.0


class IntelError(ValueError):
    """The named failure of the intel *writer* side (agent / merge).

    Deliberately never raised by the readers in this module — see the module
    docstring: a reader that raises converts a data outage into a board outage.
    It exists so a caller can catch one exception type around code that *may*
    refuse to produce a block (`tools/fixture_intel/merge.py`), while the
    readers below stay total.
    """


# ── small tolerant casts ──────────────────────────────────────────────────────
def _as_dict(value: Any) -> dict[str, Any]:
    """A deep copy of ``value`` when it is a dict, else ``{}``. Never raises."""
    return copy.deepcopy(value) if isinstance(value, dict) else {}


def _as_int(value: Any) -> int | None:
    """An int, or None. ``True`` / ``1.0`` / ``"360"`` are NOT ints here (§4.3 honesty)."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _as_str(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _parse_ts(value: Any) -> datetime | None:
    """ISO-8601 (``Z`` or ``+00:00``) -> aware UTC datetime; None when unreadable.

    A NAIVE timestamp is read as UTC: the sidecar contract is UTC everywhere, so
    a stamp without a zone is a writer bug and never a local time. Never raises.
    """
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _ru_lang(source: Any) -> bool:
    return isinstance(source, dict) and str(source.get("lang") or "").strip().lower() == "ru"


# ── the block ─────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class IntelBlock:
    """One fixture's intelligence block, immutable and auditable (§4.2).

    ``raw`` is kept as the audit trail and is NOT copied, so a caller that mutates
    it afterwards must never move a number that was already read out of it: every
    derived field (``matrix``, ``sources``, ``alignment``, ``blocked``) is a
    private deep copy made at construction. That is why the copies live in
    ``__post_init__`` rather than only in ``parse_intel`` — a block built by hand
    (tests, the writer, a future caller) gets the same guarantee.
    """

    raw: dict[str, Any]
    sha256: str
    status: str
    generated_at: str | None
    ttl_minutes: int | None
    matrix: dict[str, Any]
    sources: tuple[Any, ...]
    alignment: dict[str, Any]
    blocked: tuple[Any, ...]
    coverage_line: str

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "matrix", copy.deepcopy(self.matrix) if isinstance(self.matrix, dict) else {}
        )
        object.__setattr__(
            self,
            "sources",
            tuple(copy.deepcopy(self.sources))
            if isinstance(self.sources, (list, tuple))
            else (),
        )
        object.__setattr__(
            self,
            "alignment",
            copy.deepcopy(self.alignment) if isinstance(self.alignment, dict) else {},
        )
        object.__setattr__(
            self,
            "blocked",
            tuple(copy.deepcopy(self.blocked))
            if isinstance(self.blocked, (list, tuple))
            else (),
        )

    @property
    def is_complete(self) -> bool:
        return self.status == "complete"

    @property
    def coverage_n(self) -> int:
        value = _as_int((self.matrix or {}).get("coverageN"))
        return value if value is not None else 0

    @property
    def source_count(self) -> int:
        return len(self.sources)

    @property
    def ru_source_count(self) -> int:
        return sum(1 for source in self.sources if _ru_lang(source))


# ── parse ─────────────────────────────────────────────────────────────────────
def parse_intel(ev: dict, *, now: str | None = None) -> IntelBlock | None:
    """The fixture's intel block, or ``None``. This function NEVER raises (§4.2).

    ``None`` is returned for exactly the cases that must be indistinguishable to a
    consumer (freeze § `intel_contract.py`):

    * the key is absent (or explicitly null);
    * the value is not a dict (a list, a string, a number, a half-merged stub);
    * ``{"enabled": False}`` — the licence for the whole feature;
    * ``status`` is not one of ``INTEL_STATUSES`` (no valid status ⇒ no block).

    Every *other* malformation (a matrix that is a string, sources given as a
    dict, alignment null) is normalised to an empty container and the block IS
    returned: the damage then stays visible in ``validate_intel``, and every
    consumer already reads an empty matrix as ``support_of(...) is None``.
    Returning ``None`` there would erase the reason.

    ``now`` is accepted for signature symmetry with the family and is unused here:
    staleness is ``is_stale(block, now)``, called by whoever holds the run clock
    (§5.2). It is never defaulted to ``datetime.now()``.
    """
    if not isinstance(ev, dict):
        return None
    raw = ev.get("intel")
    if raw is None or not isinstance(raw, dict):
        return None
    if raw.get("enabled") is False:
        return None
    status = raw.get("status")
    if status not in INTEL_STATUSES:
        return None

    matrix = _as_dict(raw.get("matrix"))
    if not isinstance(matrix.get("rows"), list):
        matrix["rows"] = []
    if not isinstance(matrix.get("missing"), list):
        matrix["missing"] = []

    sources_raw = raw.get("sources")
    blocked_raw = raw.get("blocked")
    return IntelBlock(
        raw=raw,
        sha256=intel_sha(raw),
        status=status,
        generated_at=_as_str(raw.get("generatedAtUtc")),
        ttl_minutes=_as_int(raw.get("ttlMinutes")),
        matrix=matrix,
        sources=tuple(sources_raw) if isinstance(sources_raw, list) else (),
        alignment=_as_dict(raw.get("alignment")),
        blocked=tuple(blocked_raw) if isinstance(blocked_raw, list) else (),
        coverage_line=_as_str(raw.get("coverageLine")) or "",
    )


# ── validate ──────────────────────────────────────────────────────────────────
def validate_intel(obj: Any) -> tuple[list[str], list[str]]:
    """``(errors, warnings)`` for an intel block. NEVER raises.

    An *error* means the thing is not a usable record; a *warning* means the
    record is usable but holds a fact the reviewer must see (a panel with no RU
    source, a blocked source, a TTL that has already run out, a coverage count
    that does not match its own rows). Separate lists because a warning must
    never stop a board and an error must never be silent.

    Deliberately disjoint from ``parse_intel``: parse answers "can I use this",
    validate answers "what is wrong with it". A block with errors is still
    *parsed*, so the error gets reported instead of swallowed.
    """
    errors: list[str] = []
    warnings: list[str] = []
    try:
        if not isinstance(obj, dict):
            errors.append(f"intel:not a dict ({type(obj).__name__})")
            return errors, warnings

        for key in REQUIRED_KEYS:
            if key not in obj:
                errors.append(f"missing:{key}")

        status = obj.get("status")
        if status not in INTEL_STATUSES:
            errors.append(f"status:{status!r} not one of {INTEL_STATUSES}")

        matrix = obj.get("matrix")
        if not isinstance(matrix, dict):
            errors.append(f"matrix:not a dict ({type(matrix).__name__})")
            matrix = {}
        rows = matrix.get("rows")
        if not isinstance(rows, list):
            errors.append(f"matrix.rows:not a list ({type(rows).__name__})")
            rows = []
        coverage_n = matrix.get("coverageN")
        if _as_int(coverage_n) is None:
            errors.append(f"matrix.coverageN:not an int ({coverage_n!r})")
        elif coverage_n != len(rows):
            warnings.append(f"matrix.coverageN:{coverage_n} != rows {len(rows)}")

        sources = obj.get("sources")
        if not isinstance(sources, list):
            errors.append(f"sources:not a list ({type(sources).__name__})")
            sources = []
        if not any(_ru_lang(source) for source in sources):
            warnings.append("sources:0 ru-language sources (require_ru_source is on)")

        alignment = obj.get("alignment")
        if not isinstance(alignment, dict):
            errors.append(f"alignment:not a dict ({type(alignment).__name__})")
            alignment = {}
        # sorted(key=str): the error list must be deterministic whatever order the
        # writer emitted, and an exotic key must not raise.
        for market_id in sorted(alignment, key=str):
            entry = alignment[market_id]
            if not isinstance(entry, dict):
                errors.append(f"alignment[{market_id}]:not a dict ({type(entry).__name__})")
                continue
            support = entry.get("support")
            if support is None:
                continue  # legal: a(m) or b(m) undefined ⇒ support is None (§4.3)
            if isinstance(support, bool) or not isinstance(support, (int, float)):
                errors.append(f"alignment[{market_id}].support:not a number ({support!r})")
                continue
            value = float(support)
            if not (_SUPPORT_MIN <= value <= _SUPPORT_MAX):
                errors.append(
                    f"alignment[{market_id}].support:{support} outside "
                    f"{_SUPPORT_MIN:.0f}..{_SUPPORT_MAX:.0f}"
                )

        blocked = obj.get("blocked")
        if isinstance(blocked, list) and blocked:
            warnings.append(f"blocked:{len(blocked)} source(s) could not be read")

        ttl = obj.get("ttlMinutes")
        ttl_int = _as_int(ttl)
        if ttl_int is None:
            warnings.append(f"ttlMinutes:not an int ({ttl!r})")
        elif ttl_int <= 0:
            warnings.append(f"ttlMinutes:{ttl_int} is not positive (the block is born stale)")
    except Exception as exc:  # noqa: BLE001 — a validator that raises is useless (§4.2)
        errors.append(f"validate:error:{type(exc).__name__}")
    return errors, warnings


# ── identity ──────────────────────────────────────────────────────────────────
def intel_sha(obj: Any) -> str:
    """16 lowercase hex chars: sha256 over canonical JSON. Never raises.

    Canonical here = ``sort_keys=True`` + the tightest separators + no ASCII
    escaping, the convention the engine already uses for its memo keys
    (`run.py:528-532`). Two consequences, both pinned by tests:

    * **dict key order does NOT matter** — the same content is the same block,
      whatever order the writer emitted its keys in;
    * **list order DOES matter** — a matrix's ``rows`` and a panel's ``sources``
      are ordered records, so lists are never sorted. A re-ordered panel is a
      different artefact and must re-key the cache.

    A block holding something JSON cannot express degrades to ``str`` and then to
    ``repr`` instead of raising: an unhashable block must still not stop a board.
    """
    try:
        payload = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        try:
            payload = json.dumps(
                obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str
            )
        except (TypeError, ValueError):
            payload = repr(obj)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


# ── per-market readers ────────────────────────────────────────────────────────
def _entry(block: IntelBlock | None, market_id: str | None) -> dict[str, Any] | None:
    if block is None or not isinstance(market_id, str):
        return None
    alignment = block.alignment if isinstance(block.alignment, dict) else {}
    entry = alignment.get(market_id)
    return entry if isinstance(entry, dict) else None


def support_of(block: IntelBlock | None, market_id: str | None) -> float | None:
    """§4.3 support for ``market_id``, or ``None``. **Never 50, never 0.**

    ``None`` when there is no block, the market is unknown to the alignment, or
    the stored value is not a real finite number (a bool, a string, NaN). An
    imputed mid-point is a fabricated number and a fallback 0 reads as total
    disagreement; both are refused here rather than three modules downstream.
    """
    entry = _entry(block, market_id)
    if entry is None:
        return None
    value = entry.get("support")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def contradicted_of(block: IntelBlock | None, market_id: str | None) -> bool:
    """§4.3/§4.5 the stored ``contradicted`` flag; ``False`` when unknown.

    Fail-open by design: a missing block can never make a market ineligible, and
    the writer stores ``contradicted=False`` for a ``partial`` alignment (§4.4) —
    so this reader never has to know about ``partial``.
    """
    entry = _entry(block, market_id)
    return bool(entry.get("contradicted")) if entry is not None else False


def alignment_status(block: IntelBlock | None, market_id: str | None) -> str:
    """``complete | partial | na`` for the market — those three and no others.

    ``na`` means "not measured", which is not a failure (§4.4, `market_sop.py:3-9`):
    it must never veto. A stored value outside the allowed set is itself
    untrustworthy, so it collapses to ``na`` rather than being echoed to a caller
    that switches on it.
    """
    entry = _entry(block, market_id)
    if entry is None:
        return "na"
    stored = entry.get("status")
    return stored if stored in _ALIGNMENT_STATUSES else "na"


# ── clock ─────────────────────────────────────────────────────────────────────
def is_stale(block: IntelBlock | None, now: str | None) -> bool:
    """True only when the block's own clock has run out (§5.2).

    ``generated_at + ttl_minutes < now``. ``False`` when any ingredient is missing
    or unreadable: no block, no ``now``, an unparseable ``now``, no
    ``generatedAtUtc``, or no TTL. An unmeasurable age is not evidence of decay —
    treating it as decayed would drop a complete block for the wrong reason.

    ``now`` and ``generatedAtUtc`` are accepted as ISO-8601 with ``Z`` or with
    ``+00:00``; a NAIVE timestamp is read as UTC (the sidecar is UTC by contract,
    so a stamp without a zone is a writer bug, never a local time). A ``datetime``
    is accepted too, for callers that already parsed one.
    """
    if block is None:
        return False
    generated = _parse_ts(block.generated_at)
    current = _parse_ts(now)
    if generated is None or current is None:
        return False
    ttl = _as_int(block.ttl_minutes)
    if ttl is None:
        return False
    return generated + timedelta(minutes=ttl) < current


# ── summary ───────────────────────────────────────────────────────────────────
def intel_summary(block: IntelBlock | None, *, now: str | None = None) -> dict[str, Any]:
    """The reviewer-facing row for a fixture (freeze keys, §4.2).

    Keys, exactly: ``status, sha256, coverageN, sources, ruSources, blocked,
    coverageLine, ageMinutes, stale``.

    ``now`` is an additive optional keyword: the frozen call
    ``intel_summary(block)`` still works and then reports ``ageMinutes = None``
    and ``stale = False`` — the same "unmeasurable is not decayed" rule as
    ``is_stale``. A caller holding the run clock passes it to get a real age.

    An absent block summarises as ``status="unavailable"`` with zero counts and
    ``None`` age: "unavailable" is one of the three stated statuses, so a reviewer
    reads one vocabulary whether the block is missing or self-declared dead. Those
    zeros are counts of an empty record, not an imputed score (§4.3).
    """
    if block is None:
        return {
            "status": "unavailable",
            "sha256": None,
            "coverageN": 0,
            "sources": 0,
            "ruSources": 0,
            "blocked": [],
            "coverageLine": "",
            "ageMinutes": None,
            "stale": False,
        }
    current = _parse_ts(now)
    generated = _parse_ts(block.generated_at)
    age: int | None = None
    if current is not None and generated is not None:
        age = int((current - generated).total_seconds() // 60)
    return {
        "status": block.status,
        "sha256": block.sha256,
        "coverageN": block.coverage_n,
        "sources": block.source_count,
        "ruSources": block.ru_source_count,
        "blocked": copy.deepcopy(list(block.blocked)),
        "coverageLine": block.coverage_line,
        "ageMinutes": age,
        "stale": is_stale(block, now),
    }
