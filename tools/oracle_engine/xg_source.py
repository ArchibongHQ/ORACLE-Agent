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
    import cycle no matter who imports it. That matters because the call sites
    sit at five different depths:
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
    ``packages/engine/src/marketsV3/doctrineLayer.ts`` ``isProxyXgSide`` /
    ``isRealXgSide``. Those were moved out of ``oracleBetMarketEngine.ts``
    for the same reason.

    THE PARITY GAP IS CLOSED. TS used to match ``gismo-proxy`` only and without
    case folding, so ``"Gismo-Proxy"`` — the same scraper row — was credited as
    REAL xG by the TS engine (+0.10 blend bonus, DQS, corroboration) while this
    module correctly treated it as a proxy. Two engines reading one row two ways
    is the double-count this layer exists to prevent. ``doctrineLayer.ts`` now
    folds case and matches the ``proxy*`` family, and
    ``test_proxy_xg.py::test_ts_mirror_shares_the_python_proxy_prefixes`` reads
    the TS source and pins the two prefix lists together.
"""
from __future__ import annotations

from typing import Any

__all__ = ["PROXY_XG_SRC_PREFIXES", "is_proxy_xg_side", "is_real_xg_side"]

#: ``src`` prefixes that mean "this xG row was derived from the goals data".
PROXY_XG_SRC_PREFIXES = ("gismo-proxy", "proxy")


def _finite(value: Any) -> float | None:
    """A finite float, or None. Shared here so the xG predicate needs no
    import from any other engine module.

    NUMBERS ONLY — a string is not a number. The TS mirror
    (``doctrineLayer.isRealXgSide``) requires ``typeof xgf === 'number'`` and
    this used to ``float()`` a numeric string straight through, so an xG value
    that arrived quoted was REAL here and not-real there. Two engines disagreeing
    about one row is the double-count this module exists to stop, and on the
    trust side the stricter reading is the right one: a quoted xG is not an
    observation. No golden fixture carries a string ``xgf`` (checked), so this
    closes the gap rather than changing any measured behaviour.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    f = float(value)
    return f if f == f and f not in (float("inf"), float("-inf")) else None


def is_proxy_xg_side(side: Any) -> bool:
    """True when this xG side is the scraper's goals proxy (TS ``isProxyXgSide``).

    Case-insensitive on purpose: ``gates_protocol.py`` used a bare
    ``startswith("gismo-proxy")``, so a ``"Gismo-Proxy"`` src slipped past the
    DQS proxy penalty. A predicate that can be defeated by capitalisation is
    not a predicate. The ``proxy*`` family and the case fold are mirrored by
    ``packages/engine/src/marketsV3/doctrineLayer.ts`` and pinned by
    ``test_proxy_xg.py::test_ts_mirror_shares_the_python_proxy_prefixes``.
    """
    src = side.get("src") if isinstance(side, dict) else None
    return str(src or "").lower().startswith(PROXY_XG_SRC_PREFIXES)


def is_real_xg_side(side: Any) -> bool:
    """True when this xG side is real xG: a finite NUMBER ``xgf`` and not a
    proxy row (TS ``isRealXgSide``). Absent ``src`` counts as real."""
    if not isinstance(side, dict) or _finite(side.get("xgf")) is None:
        return False
    return not is_proxy_xg_side(side)