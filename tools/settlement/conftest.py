"""Shared fixtures: the contract STATE a settlement rule is allowed to assume.

[2026-10-23, gate re-green] The same hermeticity bug ``tools/oracle_verify/conftest.py``
fixed on the verifier side (``_no_learned_method_state``), on the settlement side: a test
that reads ``contract/method_params.json`` is testing the day's shipping statuses, not the
rule. By 2026-10-22 the nightly auto-gates had promoted every market family
(``markets`` = 98 live / 0 shadow) and booked every themed slip, so fourteen
``test_auto_gates`` tests and three ``test_slip_promotion`` tests went red **without a rule
changing** - and they would have gone green again, with no new evidence, the day a family
was demoted. The cron fits write ``contract/method_state.json``; the *statuses* they earn
are what drifted, and statuses are exactly what those suites assert on.

So the fixture declares the world the rule needs, and puts it back afterwards:

* ``shadow_family``   - ``ou_o35`` (promotable) and ``ou_o05`` (its untouched neighbour)
  are back to ``status: shadow``: the pre-promotion world the promotion gate describes.
* ``unbooked_slips``  - ``slips.booked`` back to the two legacy slips, so the slip stamp
  has something left to promote.

The mutation is IN PLACE on ``directive.METHOD_PARAMS`` - the object ``market_scorer`` and
``selection_score`` imported by reference (``MS.METHOD_PARAMS is D.METHOD_PARAMS``), so a
rebind would not be seen by ``market_is_live`` / ``booked_by_default``. Every value is
restored in teardown; the autouse ``_clean`` fixtures of the suites then re-bind the
promotion overlay against the restored contract.
"""
from __future__ import annotations

import contextlib
import copy

import pytest

from tools.oracle_engine.directive import METHOD_PARAMS

#: The two families the promotion suite reasons about: one promotable, one neighbour.
SHADOW_FAMILIES: tuple[str, ...] = ("ou_o35", "ou_o05")

#: `slips.booked` as the themed-slip suite assumes it - only the two legacy slips booked.
LEGACY_BOOKED: dict[str, bool] = {
    "ELITE_BANKERS": True, "TOP39": True, "HALVES": False,
    "DEFENCE": False, "RESULTS": False, "SPECIALS": False,
}


@contextlib.contextmanager
def _patched(block: dict, key: str, value):
    """Set ``block[key]`` for the duration, then put back what was there (deep copy)."""
    absent = key not in block
    saved = copy.deepcopy(block.get(key))
    block[key] = copy.deepcopy(value)
    try:
        yield block
    finally:
        if absent:
            block.pop(key, None)
        else:
            block[key] = saved


@pytest.fixture
def shadow_family():
    """The contract with the promotion suite's families still SHADOW (restored after)."""
    markets = METHOD_PARAMS["markets"]
    values = {mid: {**copy.deepcopy(markets.get(mid) or {}), "status": "shadow"}
              for mid in SHADOW_FAMILIES}
    saved = {mid: copy.deepcopy(markets.get(mid)) for mid in SHADOW_FAMILIES}
    try:
        for mid, entry in values.items():
            markets[mid] = entry
        assert all(markets[mid]["status"] == "shadow" for mid in SHADOW_FAMILIES)
        yield METHOD_PARAMS
    finally:
        for mid, entry in saved.items():
            if entry is None:
                markets.pop(mid, None)
            else:
                markets[mid] = entry


@pytest.fixture
def unbooked_slips():
    """The contract with every themed slip still unbooked (restored after)."""
    booked = METHOD_PARAMS["slips"]["booked"]
    values = {**copy.deepcopy(booked), **LEGACY_BOOKED}
    with _patched(METHOD_PARAMS["slips"], "booked", values) as block:
        assert all(block["booked"][k] is v for k, v in LEGACY_BOOKED.items())
        yield METHOD_PARAMS
