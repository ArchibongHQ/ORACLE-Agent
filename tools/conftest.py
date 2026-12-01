"""Test-session guard (D1, 2026-11-30): the price-blend shadow monitor writes picks and its state under
$ORACLE_D1_STORE; tests point it at a temporary folder so no test run can log picks into, or promote, the real store.
ORACLE_D1_BLEND (the promote switch) is cleared too, so a developer's .env cannot turn the blend on inside tests."""
import os

import pytest


@pytest.fixture(autouse=True, scope="session")
def _d1_store(tmp_path_factory):
    old = os.environ.get("ORACLE_D1_STORE")
    old_blend = os.environ.pop("ORACLE_D1_BLEND", None)
    for k in ("ORACLE_D6_CARDS", "ORACLE_D6_CONGESTION", "ORACLE_D6_INJURIES", "ORACLE_D6_STORE"):
        os.environ.pop(k, None)     # D6 switches default off in tests; the D6 log follows $ORACLE_D1_STORE
    os.environ["ORACLE_D1_STORE"] = str(tmp_path_factory.mktemp("d1store"))
    yield
    if old is None:
        os.environ.pop("ORACLE_D1_STORE", None)
    else:
        os.environ["ORACLE_D1_STORE"] = old
    if old_blend is not None:
        os.environ["ORACLE_D1_BLEND"] = old_blend
