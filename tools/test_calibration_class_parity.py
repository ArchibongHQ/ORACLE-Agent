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

`test_the_engine_and_the_verifier_agree_on_every_half_market_they_share` was the
tripwire while the engine was behind: `xfail(strict=True)`, so the day the id
landed the test XPASSED, the strict marker failed the gate, and the marker came
off with the fix — the same shape as the universe xfail in
`test_ci_lock_20261009.py`. **It landed on 2026-10-23** (gate evidence §8, with
`docs/PROMOTION_CHECKLIST.md`): `fh_o05` is in the engine's set, the sets are
equal, and the equality is now asserted outright. Both halves stay, because the
two failures they catch are different: a shared id that disagrees (silent
re-pricing) and a set that shrank (a WP1 row quietly reverting).
"""
from __future__ import annotations

from tools.oracle_engine import market_scorer as MS
from tools.oracle_verify import method as mt

ENGINE_HALF_IDS = frozenset(MS.HALF_MARKET_IDS)
VERIFIER_HALF_IDS = frozenset(mt.HALF_ROW_IDS)

#: Why the sets were not equal until 2026-10-23 (§8 of the gate evidence) — kept
#: as the reason the equality is asserted at all, not as a skip.
WP1_NOTE = (
    "WP1 (METHOD_VERSION 2026-10-13.1, §4.8 row 33) made `fh_o05` (1st Half - "
    "Over/Under Over 0.5) class H on the verifier while the engine kept the G curve, "
    "which moved p_vote/edge on 106 candidates of the frozen 2026-10-09 slate."
)


def test_the_engine_and_the_verifier_agree_on_every_half_market_they_share():
    """Every id the engine classes H must be class H on the verifier too.

    This half passed even during the drift (it was one-directional: the verifier
    moved a row the engine never had), so a shared id may never disagree — that
    is silent re-pricing, not a decision.
    """
    shared = ENGINE_HALF_IDS & VERIFIER_HALF_IDS
    assert shared == ENGINE_HALF_IDS, (
        "an id the engine treats as a half market is not class H on the verifier: "
        f"{sorted(ENGINE_HALF_IDS - VERIFIER_HALF_IDS)}"
    )
    assert len(shared) >= 8, f"the shared half-market set shrank to {sorted(shared)}"


def test_the_engine_takes_every_half_market_the_verifier_does():
    """The sets must be identical.

    Landed 2026-10-23 (gate evidence §8, via `docs/PROMOTION_CHECKLIST.md`): the
    engine took `fh_o05`. If this fails, the two sides are recalibrating the same
    row with different curves and `p_vote` — hence `edge`, hence the gate on that
    market — is decided by which file you read.
    """
    missing = sorted(VERIFIER_HALF_IDS - ENGINE_HALF_IDS)
    extra = sorted(ENGINE_HALF_IDS - VERIFIER_HALF_IDS)
    assert not missing and not extra, (
        "recalibration class H disagrees between the engine and the verifier — "
        f"the engine is missing {missing}, the verifier is missing {extra}. "
        f"{WP1_NOTE} One line of drift here is enough to move p_vote and edge on a "
        "whole market (docs/evidence/2026-10-23-gate.md §8)."
    )

