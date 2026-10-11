"""[2026-10-06 Phase 5] Calibration REPORT-ONLY panel (owner rule 8).

Plain English: compare what the engine CLAIMED (mean ``p_ship``) against what
happened (realised hit-rate) per family, without touching a single stake.

``run.py`` stamps ``engineMeta.calibrationFactor = {appliedToStakes: False}``
and threads ``ledgerN`` onto every slate row; this module reads SETTLED rows
and reports — it never prices, never selects, never stakes.

FUTURE PROMOTION BAR (do NOT multiply stakes until ALL hold):
  1. >= 30 settled rows per family (``min_rows``, default 30),
  2. ECE (expected calibration error) improvement demonstrated on the same
     slice (not just hit-rate proximity),
  3. explicit owner sign-off.
Until then ``shadow_multiplier`` is a shadow number for the report only and
``appliedToStakes`` is always False.
"""

from __future__ import annotations

import math
from typing import Any, Iterable, Optional

#: Families the board actually ships. Anything else is carried verbatim under
#: its own key (unknown families are never dropped, never merged into "other").
KNOWN_FAMILIES = ("value", "banker", "supported")

#: Row keys consulted, in order, for the family bucket.
_FAMILY_KEYS = ("family", "track", "tier")

#: Row keys consulted, in order, for the shipped probability.
_P_KEYS = ("p_ship", "pShip", "p")

#: Row keys consulted, in order, for the market bucket.
_MARKET_KEYS = ("marketType", "market_type", "market")


def _fnum(v: Any) -> Optional[float]:
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _family_of(row: dict) -> str:
    for k in _FAMILY_KEYS:
        v = row.get(k)
        if v is None:
            continue
        s = str(v).strip().lower()
        if s:
            return s
    return "unknown"


def _market_of(row: dict) -> Optional[str]:
    for k in _MARKET_KEYS:
        v = row.get(k)
        if v is None:
            continue
        s = str(v).strip().lower()
        if s:
            return f"market:{s}"
    return None


def _p_ship_of(row: dict) -> Optional[float]:
    for k in _P_KEYS:
        if k in row:
            f = _fnum(row.get(k))
            if f is not None:
                return f
    return None


def _outcome_of(row: dict) -> Optional[float]:
    """1.0 = win, 0.0 = loss, None = push/ungraded (excluded from n).

    Accepts ``won`` / ``hit`` booleans (or 0/1 numerics) and ledger result
    letters (``W``/``V`` win, ``L``/``U`` loss, ``P`` push). Anything else is
    ungraded and skipped — missing is null, never zero.
    """
    for k in ("won", "hit", "win"):
        if k in row and row.get(k) is not None:
            v = row.get(k)
            if isinstance(v, bool):
                return 1.0 if v else 0.0
            f = _fnum(v)
            if f is not None and f in (0.0, 1.0):
                return f
    for k in ("result", "outcome", "grade"):
        if k in row and row.get(k) is not None:
            letter = str(row.get(k)).strip().upper()
            if letter in ("W", "V"):
                return 1.0
            if letter in ("L", "U"):
                return 0.0
            if letter in ("P", "PUSH", "VOID"):
                return None
            if letter in ("1", "TRUE", "WIN", "WON"):
                return 1.0
            if letter in ("0", "FALSE", "LOSS", "LOST"):
                return 0.0
    return None


def build_calibration_panel(
    settled_rows: Iterable[dict] | None, min_rows: int = 30
) -> dict[str, dict[str, Any]]:
    """Per-family claimed-vs-realised panel. Pure; report-only.

    * ``claimed`` = mean ``p_ship`` over decided rows that carry a finite
      ``p_ship`` (None when no row in the cell has one).
    * ``realised`` = win share over decided rows (``W``/``V`` = 1, ``L``/``U``
      = 0; pushes and ungraded rows excluded from ``n``).
    * ``n`` = number of decided rows in the cell.
    * ``verdict`` = ``sufficient`` iff ``n >= min_rows`` else ``insufficient``.
    * ``shadow_multiplier`` = ``realised / claimed`` when sufficient and both
      are positive finite numbers, else None. NEVER applied to a stake —
      ``appliedToStakes`` is always False (owner rule 8).

    Each decided row contributes to its family bucket plus, when the row
    carries a market field, to a ``market:<type>`` bucket. Unknown families
    are carried under their own key, never dropped or merged.
    """
    if settled_rows is None:
        return {}
    buckets: dict[str, list[dict]] = {}
    for row in settled_rows:
        if not isinstance(row, dict):
            continue
        y = _outcome_of(row)
        if y is None:
            continue  # push / ungraded: carries no win/loss information
        buckets.setdefault(_family_of(row), []).append(row)
        mkt = _market_of(row)
        if mkt is not None:
            buckets.setdefault(mkt, []).append(row)
    panel: dict[str, dict[str, Any]] = {}
    for key in sorted(buckets):
        rows = buckets[key]
        n = len(rows)
        p_vals = [_p_ship_of(r) for r in rows]
        p_vals = [p for p in p_vals if p is not None]
        claimed = math.fsum(p_vals) / len(p_vals) if p_vals else None
        realised = math.fsum(_outcome_of(r) for r in rows) / n if n else None
        sufficient = n >= min_rows
        mult: Optional[float] = None
        if (
            sufficient
            and claimed is not None
            and realised is not None
            and claimed > 0
            and math.isfinite(claimed)
            and math.isfinite(realised)
        ):
            mult = realised / claimed
        panel[key] = {
            "claimed": claimed,
            "realised": realised,
            "n": n,
            "verdict": "sufficient" if sufficient else "insufficient",
            "shadow_multiplier": mult,
            "appliedToStakes": False,
        }
    return panel
