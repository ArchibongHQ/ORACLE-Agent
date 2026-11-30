"""Tests for tools/hfpts_push.py (synthetic, offline).

Run: python -m pytest tools/test_hfpts_push.py -q -p no:cacheprovider --basetemp=.tmp/pt_s6
"""
import math
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_market_model as MM  # noqa: E402
from tools import hfpts_push as P  # noqa: E402
from tools.settlement import grading as GR  # noqa: E402

ALL = P.ALL_FAMILIES


def _fit(lh=1.6, la=1.1, rho=None):
    return MM.FixtureFit(lh=lh, la=la, rho=rho, h1_share=0.45, fit_rmse=0.0, inconsistent=False, n_groups=3,
                         devig_1x2=None, shin_1x2=None)


def _grid(lh=1.6, la=1.1):
    return np.asarray(MM._ft_grid(lh, la, None)).reshape(MM.M_FT + 1, MM.M_FT + 1)


def _pp(key, fit=None, **kw):
    return P.push_probs({}, [dict(key=key, **kw)], enabled=ALL, fit=fit or _fit())[key]


def _event_corners(mid, quotes):
    ms = [{'id': mid, 'specifier': f'total={L}', 'outcomes': [{'desc': f'Over {L}', 'odds': o}, {'desc': f'Under {L}', 'odds': u}]}
          for L, o, u in quotes]
    return {'odds': {'allMarkets': ms}}


# ---------------------------------------------------------------- grammar
@pytest.mark.parametrize('key,ok', [('11|home', True), ('12|Draw', True), ('16|home|-1', True), ('16|away|0.75', True),
                                    ('16|home|-0.5', False), ('18|O|2', True), ('18|U|2.5', False), ('18|O|2.25', True),
                                    ('19|O|1', True), ('68|U|1', True), ('166|O|10', True), ('900300|U|5', True),
                                    ('166|O|9.5', False), ('1|1', False), ('29|Yes', False), ('', False)])
def test_push_capable(key, ok):
    assert P.push_capable({'key': key}) is ok


# ---------------------------------------------------------------- goals grid
def test_whole_ah_refund_equals_diff_prob():
    G = _grid()
    H, A = np.indices(G.shape)
    for x in (-2, -1, 0, 1, 2):
        r = _pp(f'16|home|{x}')
        assert r['p_push'] == pytest.approx(G[(H - A) == -x].sum(), abs=1e-12)
        assert r['p_win'] == pytest.approx(G[(H - A + x) > 0].sum(), abs=1e-12)
        assert r['source'] == 'grid'


def test_whole_total_refund_equals_total_prob():
    G = _grid()
    H, A = np.indices(G.shape)
    for n in (1, 2, 3, 4):
        o, u = _pp(f'18|O|{n}'), _pp(f'18|U|{n}')
        assert o['p_push'] == pytest.approx(G[(H + A) == n].sum(), abs=1e-12)
        assert o['p_push'] == pytest.approx(u['p_push'])
        assert o['p_win'] + u['p_win'] + o['p_push'] == pytest.approx(1.0, abs=1e-12)


def test_team_whole_line():
    G = _grid()
    H, _ = np.indices(G.shape)
    assert _pp('19|O|1')['p_push'] == pytest.approx(G[H == 1].sum(), abs=1e-12)


def test_dnb_push_is_draw():
    G = _grid()
    H, A = np.indices(G.shape)
    r = _pp('11|home')
    assert r['p_push'] == pytest.approx(G[H == A].sum(), abs=1e-12)
    assert r['p_win'] == pytest.approx(G[H > A].sum(), abs=1e-12)


def test_matches_market_model_price_on_engine_preds():
    from tools import hfpts_selection_engine as H
    fit = _fit()
    for key, pred in (('16|home|-1', H.ah_pred('home', -1)), ('18|O|3', H.ou_pred(3, True)), ('11|away', H.ah_pred('away', 0))):
        assert MM.price(fit, dict(key=key + 'x', fam='t', pred=pred, needs_half=False)) == pytest.approx(
            tuple(_pp(key, fit)[k] for k in ('p_win', 'p_push')), abs=1e-12)


def test_quarter_line_decomposition_and_settlement():
    fit = _fit()
    for key, a, b in (('16|home|-0.75', '16|home|-0.5', '16|home|-1'), ('18|O|2.25', '18|O|2', '18|O|2.5'),
                      ('16|away|0.25', '16|away|0', '16|away|0.5')):
        q = _pp(key, fit)
        x, y = (P.grid_wp(fit, dict(P._parse({'key': k.rsplit('|', 1)[0] + '|0'}), x=float(k.rsplit('|', 1)[1]), lk='whole'))
                for k in (a, b))                                     # each neighbour priced as a single line
        assert q['p_win'] == pytest.approx((x[0] + y[0]) / 2, abs=1e-12)
        assert q['p_push'] == pytest.approx((x[1] + y[1]) / 2, abs=1e-12)
    # stake-fraction mapping reproduces settlement P&L on every score: odds*w + p - 1 == grading pnl
    odds = 1.9
    for h in range(5):
        for a_ in range(5):
            for line in (-0.75, -0.25, 0.25, 1.25):
                w, p = P.outcome_wp(P._parse({'key': f'16|home|{line}'}), h, a_)
                pnl = GR.pnl_units(GR.grade_asian_handicap(h, a_, line), odds)
                assert odds * float(w) + float(p) - 1 == pytest.approx(pnl, abs=1e-12)
            for line in (1.75, 2.25):
                w, p = P.outcome_wp(P._parse({'key': f'18|U|{line}'}), h, a_)
                pnl = GR.pnl_units(GR.grade_asian_total(h + a_, line, 'under'), odds)
                assert odds * float(w) + float(p) - 1 == pytest.approx(pnl, abs=1e-12)


def test_half_time_total_uses_half_tensor():
    fit = _fit()
    t = np.asarray(MM._half_tensor(fit.lh, fit.la, fit.h1_share))
    idx = np.array(MM._HALF_IDX)
    assert _pp('68|O|1', fit)['p_push'] == pytest.approx(t[(idx[:, 0] + idx[:, 1]) == 1].sum(), abs=1e-12)


# ---------------------------------------------------------------- corners
def test_nb_pmf_sums_to_one_and_matches_scipy():
    st = pytest.importorskip('scipy.stats')
    for mu, phi in ((10.2, 1.19), (4.5, 1.4), (6.0, 1.0)):
        f = P.nb_pmf(mu, phi)
        assert f.sum() == pytest.approx(1.0, abs=1e-12)
        k = np.arange(len(f))
        ref = st.poisson.pmf(k, mu) if phi == 1.0 else st.nbinom.pmf(k, mu / (phi - 1), 1 / phi)
        assert np.allclose(f, ref / ref.sum(), atol=1e-12)
        assert (k * f).sum() == pytest.approx(mu, rel=1e-6)


def test_corner_mean_solve_recovers_known_mean():
    mu, phi = 9.7, 1.2
    f = P.nb_pmf(mu, phi)
    k = np.arange(len(f))
    quotes = []
    for L in (7.5, 8.5, 9.5, 10.5, 11.5):
        over = f[k > L].sum()
        quotes.append((L, 1 / (over * 1.05), 1 / ((1 - over) * 1.05)))       # 5% margin, proportional
    ev = _event_corners('166', quotes)
    fitted = P.fit_corner_mean(P.corner_quotes(ev, 't'), phi)
    assert fitted[0] == pytest.approx(mu, abs=1e-3) and fitted[1] < 1e-6
    r = P.push_probs(ev, [{'key': '166|O|10'}, {'key': '166|U|10'}], enabled=ALL, corner_phi={'total': phi, 'team': 1.1})
    assert r['166|O|10']['p_push'] == pytest.approx(P.nb_pmf(fitted[0], phi)[10], abs=1e-9)
    assert r['166|O|10']['source'] == 'corners_nb'
    assert r['166|O|10']['p_win'] + r['166|U|10']['p_win'] + r['166|O|10']['p_push'] == pytest.approx(1.0, abs=1e-9)


# ---------------------------------------------------------------- omission, clamp, devig fallback, determinism
def test_omitted_when_unpriceable():
    assert P.push_probs({}, [{'key': '166|O|10'}], enabled=ALL) == {}                    # no corner prices
    assert P.push_probs({}, [{'key': '16|home|-1'}], enabled=ALL) == {}                  # no grid, no partner
    assert P.push_probs({}, [{'key': '18|O|2.5'}], enabled=ALL, fit=_fit()) == {}       # not push-capable
    assert P.push_probs({}, [{'key': '16|home|-1'}], enabled=frozenset(), fit=_fit()) == {}   # family disabled
    bad = MM.FixtureFit(1.5, 1.1, None, 0.45, 0.2, True, 3, None, None)
    assert P.push_probs({}, [{'key': '16|home|-1'}], enabled=ALL, fit=bad) == {}         # inconsistent fit, no partner


def test_devig_fallback_uses_the_grids_own_refund_chance():
    # owner 2026-11-29: no measured push-rate table; the (inconsistent) grid's own refund chance is the rate
    assert not hasattr(P, 'PUSH_RATE_TABLE')
    bad = MM.FixtureFit(1.5, 1.1, None, 0.45, 0.2, True, 3, None, None)
    sels = [dict(key='16|home|-1', group='g', odds=1.9), dict(key='16|away|1', group='g', odds=1.9)]
    r = P.push_probs({}, sels, enabled=ALL, fit=bad)
    rate = P.grid_wp(bad, P._parse({'key': '16|home|-1'}))[1]
    s = 2 / 1.9
    assert 0 < rate < 1
    assert r['16|home|-1'] == {'p_win': pytest.approx(0.5 * (1 - rate)), 'p_push': pytest.approx(rate), 'source': 'devig'}
    assert 1.9 * r['16|home|-1']['p_win'] + r['16|home|-1']['p_push'] <= s + 1e-12


def test_every_refund_family_is_priced_by_default():
    # owner directive 2026-11-29: the 2026-11-12 validation gates nothing; whole-line AH and DNB price with a refund chance
    assert P.ENABLED_FAMILIES == P.ALL_FAMILIES
    assert P.CORNER_PHI == {'total': 1.0, 'team': 1.0}
    sels = [dict(key=k, group=g, odds=o) for k, g, o in (('16|home|-1', 'ah1', 2.1), ('16|away|1', 'ah1', 1.75),
                                                          ('16|home|1', 'ah2', 1.3), ('16|away|-1', 'ah2', 3.4),
                                                          ('11|home', '11', 1.5), ('11|away', '11', 2.6),
                                                          ('16|home|-0.75', 'ah3', 1.9), ('16|away|0.75', 'ah3', 1.95))]
    r = P.push_probs({}, sels, fit=_fit())                   # default enabled: no family argument
    for k in ('16|home|-1', '16|away|1', '16|home|1', '16|away|-1', '11|home', '11|away', '16|home|-0.75'):
        assert k in r and r[k]['p_push'] > 0 and r[k]['source'] == 'grid', k
    assert P.family_of({'key': '16|home|-1'}) == 'ah_whole' and P.family_of({'key': '11|home'}) == 'dnb'


def test_no_manufactured_value_clamp():
    # a long price the grid likes: odds * p_win + p_push is capped at the market overround
    sels = [dict(key='16|home|-1', group='g', odds=5.0), dict(key='16|away|1', group='g', odds=1.25)]
    r = P.push_probs({}, sels, enabled=ALL, fit=_fit(2.5, 0.6))
    s = 1 / 5.0 + 1 / 1.25
    for k, o in (('16|home|-1', 5.0), ('16|away|1', 1.25)):
        v = r[k]
        assert v['p_win'] + v['p_push'] <= 1 + 1e-12
        assert o * v['p_win'] + v['p_push'] <= s + 1e-12


def test_deterministic():
    f = P.nb_pmf(4.6, P.CORNER_PHI['team'])
    k = np.arange(len(f))
    ev = _event_corners('900300', [(L, 1 / (f[k > L].sum() * 1.06), 1 / (f[k < L].sum() * 1.06)) for L in (3.5, 4.5, 5.5)])
    sels = [{'key': k} for k in ('11|home', '16|home|-0.75', '18|O|3', '900300|O|4', '900300|U|5')]
    a = P.push_probs(ev, sels, enabled=ALL, fit=_fit())
    b = P.push_probs(ev, sels, enabled=ALL, fit=_fit())
    assert a == b and len(a) == 5
    assert all(0 <= v['p_win'] and 0 <= v['p_push'] and v['p_win'] + v['p_push'] <= 1 + 1e-12 for v in a.values())
    assert all(math.isfinite(v['p_win']) for v in a.values())
