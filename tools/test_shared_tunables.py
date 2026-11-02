"""Shared-policy cross-check (plan 1.6/G8): the few policy numbers that MUST
agree across the TS pricer and the Python engine, or the two boards
contradict each other. Text-level (different languages, different gate
architectures — this pins the owner policies, not the math)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY_RUN = (ROOT / "tools" / "oracle_engine" / "oracle_indep_run.py").read_text(encoding="utf-8")
TS_SLIP = (ROOT / "packages" / "runtime" / "src" / "slipPolicy.ts").read_text(encoding="utf-8")
TS_SLATE_TEST = (ROOT / "packages" / "engine" / "test" / "slateUnification.test.ts").read_text(
    encoding="utf-8"
)
TS_UNDERBAN = (ROOT / "packages" / "engine" / "src" / "safety" / "underBan.ts").read_text(
    encoding="utf-8"
)


def _const(pattern: str, src: str) -> str:
    m = re.search(pattern, src)
    assert m, pattern
    return m.group(1)


def test_39_cap_agrees_across_engines():
    # [2026-11-02] The HFPTS directive allows up to 50 legs (SportyBet's own limit), so the TS booking ceiling is now 50. The
    # deprecated fallback engine still builds 39-leg slips; the invariant is that the TS ceiling never sits BELOW it.
    assert _const(r"MAX_PICKS\s*=\s*(\d+)", PY_RUN) == "39"
    assert int(_const(r"BOOKING_CODE_MAX_LEGS\s*=\s*(\d+)", TS_SLIP)) >= 39


def test_one_pick_per_fixture_both_sides():
    assert _const(r"MAX_PER_FIXTURE\s*=\s*(\d+)", PY_RUN) == "1"
    assert "one ranked row per fixture" in TS_SLATE_TEST


def test_no_under_rule_both_sides():
    assert "BANNED_FAMILIES" in PY_RUN
    assert "isUnderDesc" in TS_UNDERBAN


def test_min_prob_floor_documented():
    assert _const(r"MIN_PROB\s*=\s*([\d.]+)", PY_RUN) == "0.55"
