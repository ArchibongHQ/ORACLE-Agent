"""De-vig + grid parity against the TS golden parity contract (docs/evidence/golden/2026-10-02/parity_cases.json).

Mapped onto this package's functions:
  fair (power / shin)        -> devig.devig_power / devig.devig_shin   (golden values are 6 dp)
  fairProportional (2-way)   -> devig.fair_two_way  (spec §5.1)
  fairProportional (3-way)   -> devig.fair_three_way (spec §5.2)
  Double Chance              -> devig.fair_sum2 == 2 x fairProportional (spec §5.3)
  pModel / pPush             -> grid.dc_grid + the §4.3/§4.4 event functions, at the golden tolerance (probPp)
"""

from __future__ import annotations

import json

import pytest

from tools.oracle_verify import grid as gr
from tools.oracle_verify.conftest import PARITY
from tools.oracle_verify.devig import (
    devig_power, devig_proportional, devig_shin, fair_sum2, fair_three_way, fair_two_way, margin_of,
)

with open(PARITY, encoding="utf-8") as _fh:
    _DOC = json.load(_fh)
MARKETS = [(c, m) for c in _DOC["cases"] for m in c["markets"] if m.get("present")]
DP6 = 5e-7 + 1e-12
PROB_TOL = _DOC["tolerances"]["probPp"]


def _ids():
    return [f"{c['eventId']}:{m['key']}" for c, m in MARKETS]


def test_parity_file_has_cases():
    assert len(MARKETS) == 360


@pytest.mark.parametrize("case,mk", MARKETS, ids=_ids())
def test_fair_power_or_shin(case, mk):
    fair = devig_shin(mk["odds"]) if mk["method"] == "shin" else devig_power(mk["odds"])
    for a, b in zip(fair, mk["fair"]):
        assert abs(a - b) <= DP6


@pytest.mark.parametrize("case,mk", MARKETS, ids=_ids())
def test_fair_proportional(case, mk):
    odds = mk["odds"]
    assert abs(margin_of(odds) - mk["margin"]) <= DP6
    exp = mk["fairProportional"]
    for a, b in zip(devig_proportional(odds), exp):
        assert abs(a - b) <= DP6
    if mk["marketName"] == "Double Chance":
        for i in range(3):
            assert abs(fair_sum2(odds[i], odds) - 2 * exp[i]) <= 2 * DP6
    elif len(odds) == 2:
        assert abs(fair_two_way(odds[0], odds[1]) - exp[0]) <= DP6
        assert abs(fair_two_way(odds[1], odds[0]) - exp[1]) <= DP6
    else:
        for i in range(3):
            assert abs(fair_three_way(odds[i], odds) - exp[i]) <= DP6


def _model(G, m):
    k = m["kind"]
    if k == "result":
        return {"home": gr.Ph, "draw": gr.Px, "away": gr.Pa}[m["side"]](G), 0.0
    if k == "draw_no_bet":
        return (gr.Ph(G) if m["side"] == "home" else gr.Pa(G)), gr.Px(G)
    if k == "total":
        return gr.total_over(G, m["line"]) if m["side"] == "over" else gr.total_under(G, m["line"])
    if k == "team_total":
        return gr.team_over(G, m["team"], m["line"]) if m["side"] == "over" else gr.team_under(G, m["team"], m["line"])
    if k == "btts":
        y = gr.btts_yes(G)
        return (y if m["side"] == "yes" else 1 - y), 0.0
    if k == "asian_handicap":
        # The golden pModel/pPush for an AH case are the HOME side of the rung at key = `line`
        # (ah_hcpn05_away: pModel 0.3749 = P(home) although the quoted side is 'Away (+0.5)',
        # whose W is 1 - 0.3749). Our sign convention is checked on the home side here and the
        # away side is asserted as its complement below.
        return gr.ah_event(G, "home", m["line"])
    raise AssertionError(k)


@pytest.mark.parametrize("case,mk", [x for x in MARKETS if x[1].get("model")],
                         ids=[f"{c['eventId']}:{m['key']}" for c, m in MARKETS if m.get("model")])
def test_grid_model_probabilities(case, mk):
    G = gr.dc_grid(case["lambda"]["lh"], case["lambda"]["la"], case["rho"], 10)
    W, Q = _model(G, mk["model"])
    assert abs(W - mk["pModel"]) <= PROB_TOL
    assert abs(Q - mk["pPush"]) <= PROB_TOL
    m = mk["model"]
    if m["kind"] == "asian_handicap" and m["team"] == "away":
        Wa, Qa = gr.ah_event(G, "away", m["line"])
        assert abs(Wa - (1 - W - Q)) <= 1e-12 and abs(Qa - Q) <= 1e-12
