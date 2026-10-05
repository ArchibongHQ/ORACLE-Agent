"""[2026-10-03 R2] ONE definition of "is this xG row real, or a goals proxy?".

WHY THIS EXISTS (the double-count)
    ``scrape_fixtures.py`` fits a ``gismo-proxy*`` xG row from the SAME season
    goals the Dixon-Coles lambda already uses. It is therefore not an
    independent signal -- it is the same goals data wearing an xG label. Two
    consequences, both silent:
      * blending it into lambda double-counts the goals signal, and
      * crediting it as "real xG" (the 0.40 blend weight, DQS +10, the
        corroboration credit) mislabels a derived row as an observed one.
    Historical damage is recorded at ``packages/engine/src/marketsV3/
    oracleBetMarketEngine.ts`` :1529 (672/683 fixtures on the 2026-10-03 card).

RULE
    A side is PROXY when its ``src`` starts with ``gismo-proxy`` or ``proxy``,
    compared CASE-INSENSITIVELY. Absent ``src`` stays REAL: legacy and test
    producers predate the tag, and "never fabricate" cuts both ways -- an
    untagged row is not assumed to be a proxy either.

WHY A NEW MODULE (import graph, not taste)
    This file imports NOTHING from the package, so it cannot take part in an
    import cycle no matter who imports it. That matters because the four
    call sites sit at four different depths:
      * ``doctrine.py`` :125 ``_is_real_xg_side``  -- trust layer
      * ``evidence.py`` :345 ``_real_xg``          -- B-evidence votes
      * ``analyst.py``  :108 ``_xg_flagged``       -- stats packet for the LLM
      * ``gates_protocol.py`` :114 ``_is_proxy_xg_side`` -- DQS
      * ``oracle_indep_model.py`` ``estimate_lambdas`` -- the lambda ensemble
    The lowest of these (``oracle_indep_model``) already imports upward only
    through a ``try/except ImportError`` fallback, and ``core.py`` is the exact
    mirror of ``packages/engine/src/core/`` (adding a non-mirrored helper there
    would break its own "same names" contract). So: a leaf module.

THE TS MIRROR
    ``packages/engine/src/marketsV3/doctrineLayer.ts`` :59 ``isProxyXgSide`` /
    :62 ``isRealXgSide``. Those were moved out of ``oracleBetMarketEngine.ts``
    for the same reason. NOTE the TS side still matches ``gismo-proxy`` only and
    without case folding, so ``"proxy*"``/``"Gismo-Proxy"`` are handled here and
    not there -- see the R2 handoff for the parity gap.
"""
from __future__ import annotations

from typing import Any

__all__ = ["PROXY_XG_SRC_PREFIXES", "is_proxy_xg_side", "is_real_xg_side"]

#: ``src`` prefixes that mean "this xG row was derived from the goals data".
PROXY_XG_SRC_PREFIXES = ("gismo-proxy", "proxy")


def _finite(value: Any) -> float | None:
    """A finite float, or None. Shared here so the xG predicate needs no
    import from any other engine module."""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if f == f and f not in (float("inf"), float("-inf")) else None


def is_proxy_xg_side(side: Any) -> bool:
    """True when this xG side is the scraper's goals proxy (TS ``isProxyXgSide``).

    Case-insensitive on purpose: ``gates_protocol.py`` used a bare
    ``startswith("gismo-proxy")``, so a ``"Gismo-Proxy"`` src slipped past the
    DQS proxy penalty. A predicate that can be defeated by capitalisation is
    not a predicate.
    """
    src = side.get("src") if isinstance(side, dict) else None
    return str(src or "").lower().startswith(PROXY_XG_SRC_PREFIXES)


def is_real_xg_side(side: Any) -> bool:
    """True when this xG side is real xG: a finite ``xgf`` and not a proxy row
    (TS ``isRealXgSide``). Absent ``src`` counts as real."""
    if not isinstance(side, dict) or _finite(side.get("xgf")) is None:
        return False
    return not is_proxy_xg_side(side)