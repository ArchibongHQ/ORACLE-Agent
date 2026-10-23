"""[2026-10-23 gate] The recalibration-class mirror: one id, one drift, one tripwire.

Both sides pick a §16.4 recalibration class per market row, and both carry the
"half market -> class H" rule as a set of row ids:

    engine   `tools/oracle_engine/market_scorer.py  HALF_MARKET_IDS`
    verifier `tools/oracle_verify/method.py        HALF_ROW_IDS`

The sets were allowed to drift, and did: WP1 (METHOD_VERSION 2026-10-13.1, §4.8
row 33) moved `fh_o05` (1st Half - Over/Under Over 0.5) into class H on the
verifier only, with the amendment comment right above the set and the
verifier-side mirror test (`tools/oracle_verify/test_method_wp1.py:42`) pinning
it there. The engine kept the row as class G, so on that one line the engine
recalibrates with the G curve (b=0.906587) where the verifier uses H
(identity): `p_vote` differs, and with it the reported `edge = p_vote - fair` —
measured on the frozen 2026-10-09 artifacts as **106 candidates, and only those**
(`docs/evidence/2026-10-23-gate.md` §8). Nothing else in 5246 shared rows differs.

`test_the_engine_takes_every_half_market_the_verifier_does` is the tripwire:
`xfail(strict=True)` while the engine has not taken WP1, so the day the id lands
the test XPASSES, the strict marker fails the gate, and the marker comes off with
the fix — the same shape as the universe xfail in `test_ci_lock_20261009.py`.

The pricing change itself is deliberately NOT here: moving `fh_o05` to class H
zeroes the recalibration on a shipped line and moves `gate_edge`/`gate_veto` on
~106 candidates a slate, so it belongs in `docs/PROMOTION_CHECKLIST.md`.
"""
from __future__ import annotations

import pytest

from tools.oracle_engine import market_scorer as MS
from tools.oracle_verify import method as mt

ENGINE_HALF_IDS = frozenset(MS.HALF_MARKET_IDS)
VERIFIER_HALF_IDS = frozenset(mt.HALF_ROW_IDS)

#: Why the sets are not equal yet (§8 of the gate evidence).
WP1_XFAIL = (
    "the engine has not taken WP1 (METHOD_VERSION 2026-10-13.1, §4.8 row 33): "
    "`fh_o05` (1st Half - Over/Under Over 0.5) is class H on the verifier and class G "
    "on the engine, which moves p_vote/edge on 106 candidates of the frozen 2026-10-09 "
    "slate. Adding the id changes what ships, so it goes through "
    "docs/PROMOTION_CHECKLIST.md; this xfail is the tripwire that fails when it lands."
)


def test_the_engine_and_the_verifier_agree_on_every_half_market_they_share():
    """Every id the engine classes H must be class H on the verifier too.

    This half passes today: the drift is one-directional (the verifier moved a row
    the engine never had), so a shared id may never disagree.
    """
    shared = ENGINE_HALF_IDS & VERIFIER_HALF_IDS
    assert shared == ENGINE_HALF_IDS, (
        "an id the engine treats as a half market is not class H on the verifier: "
        f"{sorted(ENGINE_HALF_IDS - VERIFIER_HALF_IDS)}"
    )
    assert len(shared) >= 7, f"the shared half-market set shrank to {sorted(shared)}"


@pytest.mark.xfail(strict=True, reason=WP1_XFAIL)
def test_the_engine_takes_every_half_market_the_verifier_does():
    """The sets must be identical; today the engine is one id behind (§8)."""
    missing = sorted(VERIFIER_HALF_IDS - ENGINE_HALF_IDS)
    extra = sorted(ENGINE_HALF_IDS - VERIFIER_HALF_IDS)
    assert not missing and not extra, (
        "recalibration class H disagrees between the engine and the verifier — "
        f"the engine is missing {missing}, the verifier is missing {extra}. "
        "One line of drift here is enough to move p_vote and edge on a whole market "
        "(docs/evidence/2026-10-23-gate.md §8)."
    )
