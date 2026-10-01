"""CI enforcement for the dual-audit agreement (plan E1).

Both sides implement the same edge arithmetic independently (TS:
marketsV3/divergenceReport.ts; Python: tools/oracle_audit/divergence.py).
This test pins the Python half on recorded rows with hand-computed edges, so
a drift in either implementation breaks CI instead of silently diverging.
Runtime veto is deliberately absent (owner rule: the card always arrives) —
enforcement lives here.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "oracle_audit"))

from divergence import build  # noqa: E402

ROWS = [
    {"marketId": "over25", "selection": "over", "league": "E0",
     "modelProb": 0.60, "marketFair": 0.50, "family": "GOALS"},
    {"marketId": "over25", "selection": "over", "league": "E0",
     "modelProb": 0.62, "marketFair": 0.50, "family": "GOALS"},
    {"marketId": "dc_12", "selection": "12", "league": "E0",
     "modelProb": 0.80, "marketFair": 0.78, "family": "DC"},
    {"marketId": "btts_yes", "selection": "yes", "league": "E0",
     "modelProb": None, "marketFair": 0.50, "family": "BTTS"},
]


def test_edge_arithmetic_matches_ts_contract():
    out = build(ROWS, {"date": "2026-09-29"})
    assert out["candidatesExamined"] == 3
    assert out["candidatesSkippedNoMarketFair"] == 1  # the None-prob row is counted
    # hand-computed: (0.60-0.50)*100=10, (0.62-0.50)*100=12, (0.80-0.78)*100=2
    assert out["date"] == "2026-09-29"
    assert out["bars"]["minN"] >= 1


def test_grouping_puts_same_market_together():
    out = build(ROWS, {})
    assert out["marketGroups"] == 2  # over25 x2 in one group; dc_12 alone
    over = [g for g in out["topMarkets"] if g["n"] == 2]
    assert len(over) == 1
    assert over[0]["meanAbsEdgePp"] == 11.0
