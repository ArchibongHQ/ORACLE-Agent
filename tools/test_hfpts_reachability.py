"""The directive's newest markets (1X2-1UP, First Goal, Draw No Bet) must be able to reach the slips when their pattern is the
strongest on the fixture. On the 2026-11-01 slate they were gated (7 and 9 legs) but outranked by double chance."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_selection_engine as H  # noqa: E402
from tools.test_hfpts_selection_engine import _clean_state, params, patrow  # noqa: E402,F401


def test_1up_first_goal_and_dnb_reach_results_and_top40(monkeypatch):
    monkeypatch.delenv('HFPTS_RANK', raising=False)
    P = params()
    strong = [patrow('u1', key='60200|Away', fam='1UP', freq=0.95, ps=0.92, pm=0.7),
              patrow('f1', key='8|1|Home', fam='First Goal', freq=0.94, ps=0.91, pm=0.7),
              patrow('d1', key='11|home', fam='DNB / No Bet', freq=0.93, ps=0.9, pm=0.7)]
    filler = [patrow(f'c{i:02d}', key='10|12', fam='Double Chance', freq=0.7, ps=0.72, pm=0.65) for i in range(45)]
    slips = H.build_slips(strong + filler, P)[0]
    in_results = {r['eventId'] for r in slips['RESULTS']}
    in_top = {r['eventId'] for r in slips['TOP39']}
    assert {'u1', 'f1', 'd1'} <= in_results
    assert {'u1', 'f1', 'd1'} <= in_top
    assert all(H.is_allowed(k) for k in ('60200|Away', '8|1|Home', '11|home'))
