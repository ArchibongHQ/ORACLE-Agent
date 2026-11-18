"""Tests for tools/hfpts_market_model.py (no network).

Run: python -m pytest tools/test_hfpts_market_model.py -q
Selections are built with the engine's own build_selections on small synthetic events, so the preds under test are
the engine's real preds. The speed test uses the read-only 2026-10-28 freeze and skips when it is absent.
"""
import json
import math
import shutil
import sys
import tempfile
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_market_model as M  # noqa: E402
from tools import hfpts_selection_engine as H  # noqa: E402
from tools.oracle_verify import devig as DV, grid as GR  # noqa: E402

FROZEN_SNAP = Path(r'C:\Users\HP PC\Documents\ORACLE\ORACLE Agent\.tmp\frozen\2026-10-28'
                   r'\sportybet_2026-10-28_20261028T053700Z_ece9083baaa5.json.gz')


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv('HFPTS_ALLOWLIST', 'on')      # Goal Bounds / First Goal / 1UP are built only with it on
    monkeypatch.setenv('HFPTS_ENRICH', 'off')
    monkeypatch.delenv('HFPTS_MM_DC', raising=False)


# =====================================================================  helpers
def _mk(mid, outs, spec=None):
    return {'id': mid, 'name': mid, 'desc': mid, 'group': 'Main', 'specifier': spec,
            'outcomes': [{'id': str(i), 'desc': d, 'odds': f'{o:.8f}'} for i, (d, o) in enumerate(outs)]}


def _sels(markets):
    e = {'eventId': 'sr:match:1', 'home': 'Home FC', 'away': 'Away FC', 'league': 'Test League',
         'kickoff_utc': '2026-11-08T15:00:00Z', 'odds': {'allMarkets': markets}, 'stats': {}}
    return H.build_selections(H.build_ctx(e))


def _by_key(sels, key):
    hit = [s for s in sels if s['key'] == key]
    assert len(hit) == 1, (key, [s['key'] for s in sels])
    return hit[0]


def _odds(ps, margin=1.05):
    """Prices with a proportional overround: o_i = 1 / (p_i * margin)."""
    return [1 / (p * margin) for p in ps]


def _book(lh, la, rho=0.0, margin=1.05):
    """A noiseless book from the grid helpers: 1X2, O/U 1.5/2.5/3.5, BTTS, team totals, AH -1 (whole line)."""
    G = GR.dc_grid(lh, la, rho, 10)
    ph, px, pa = GR.Ph(G), GR.Px(G), GR.Pa(G)
    mk = [_mk('1', list(zip(('Home', 'Draw', 'Away'), _odds([ph, px, pa], margin))))]
    for L in (1.5, 2.5, 3.5):
        o = GR.total_over(G, L)[0]
        mk.append(_mk('18', list(zip((f'Over {L:g}', f'Under {L:g}'), _odds([o, 1 - o], margin))), f'total={L:g}'))
    b = GR.btts_yes(G)
    mk.append(_mk('29', list(zip(('Yes', 'No'), _odds([b, 1 - b], margin)))))
    for mid, team in (('19', 'home'), ('20', 'away')):
        for L in (0.5, 1.5):
            o = GR.team_over(G, team, L)[0]
            mk.append(_mk(mid, list(zip((f'Over {L:g}', f'Under {L:g}'), _odds([o, 1 - o], margin))), f'total={L:g}'))
    w, q = GR.ah_event(G, 'home', -1.0)
    mk.append(_mk('16', list(zip(('Home (-1)', 'Away (+1)'), _odds([w / (1 - q), 1 - w / (1 - q)], margin))), 'hcp=-1'))
    return mk


def _pmf(k, lam):
    return math.exp(-lam + k * math.log(lam) - math.lgamma(k + 1))


def _brute_ft(fit, pred):
    """(W, P) by plain loops over the 0..10 full-time grid (independent Poisson, normalised)."""
    cells = [(h, a, _pmf(h, fit.lh) * _pmf(a, fit.la)) for h in range(11) for a in range(11)]
    z = sum(p for _, _, p in cells)
    w = sum(p for h, a, p in cells if pred(h, a, None, None) == 'W') / z
    q = sum(p for h, a, p in cells if pred(h, a, None, None) == 'P') / z
    return w, q


def _brute_half(fit, pred):
    s = fit.h1_share
    lams = (s * fit.lh, s * fit.la, (1 - s) * fit.lh, (1 - s) * fit.la)
    pm = []
    for lam in lams:
        v = [_pmf(k, lam) for k in range(8)]
        pm.append([x / sum(v) for x in v])
    w = q = 0.0
    for h1 in range(8):
        for a1 in range(8):
            for h2 in range(8):
                for a2 in range(8):
                    p = pm[0][h1] * pm[1][a1] * pm[2][h2] * pm[3][a2]
                    r = pred(h1 + h2, a1 + a2, h1, a1)
                    w += p if r == 'W' else 0.0
                    q += p if r == 'P' else 0.0
    return w, q


def _fit(lh=1.6, la=1.1, rho=None, s1=0.45):
    return M.FixtureFit(lh=lh, la=la, rho=rho, h1_share=s1, fit_rmse=0.0, inconsistent=False, n_groups=0,
                        devig_1x2=None, shin_1x2=None)


# =====================================================================  fitting
@pytest.mark.parametrize('lh,la', [(1.7, 1.1), (0.9, 1.4), (2.6, 0.6)])
def test_recovers_known_lambdas_from_noiseless_book(lh, la):
    f = M.fit_fixture(_sels(_book(lh, la)))
    assert f is not None
    assert abs(f.lh - lh) < 0.03 and abs(f.la - la) < 0.03
    assert f.fit_rmse < 0.002 and not f.inconsistent
    assert f.n_groups == 10                         # 1X2, 3 O/U, BTTS, 4 team totals, AH -1; DC is never fitted
    assert f.rho is None and f.h1_share == M.H1_SHARE_DEFAULT


def test_recovers_lambdas_with_dixon_coles_rho():
    f = M.fit_fixture(_sels(_book(1.4, 1.0, rho=-0.1)), rho=-0.1)
    assert abs(f.lh - 1.4) < 0.03 and abs(f.la - 1.0) < 0.03 and f.rho == -0.1


def test_devig_method_hook_default_unchanged_and_shin_shifts_toward_favourite():
    sels = _sels(_book(2.2, 0.7, margin=1.08))
    base = M.fit_fixture(sels)
    same = M.fit_fixture(sels, devig_method_of=lambda s: 'proportional')
    assert (same.lh, same.la) == (base.lh, base.la)
    shin = M.fit_fixture(sels, devig_method_of=lambda s: 'shin')
    assert shin.lh - shin.la > base.lh - base.la                     # Shin gives the favourite more of the margin
    before = dict(M.DEVIG_FALLBACKS)
    bad = M.fit_fixture(sels, devig_method_of=lambda s: 1 / 0)       # a failing chooser falls back, counted
    assert (bad.lh, bad.la) == (base.lh, base.la) and M.DEVIG_FALLBACKS['error'] > before['error']


def test_scipy_free_grid_search_fallback(monkeypatch):
    monkeypatch.setattr(M, '_minimize', None)
    f = M.fit_fixture(_sels(_book(1.7, 1.1)))
    assert abs(f.lh - 1.7) < 0.03 and abs(f.la - 1.1) < 0.03


def test_inconsistent_book_is_flagged():
    # 1X2 says a big home favourite (a 3+ goal game); every goals market says a 0-0 / 1-0 game
    mk = [_mk('1', [('Home', 1.22), ('Draw', 7.0), ('Away', 14.0)]),
          _mk('18', [('Over 0.5', 1.70), ('Under 0.5', 2.10)], 'total=0.5'),
          _mk('18', [('Over 1.5', 3.20), ('Under 1.5', 1.33)], 'total=1.5'),
          _mk('18', [('Over 2.5', 6.50), ('Under 2.5', 1.10)], 'total=2.5'),
          _mk('29', [('Yes', 6.0), ('No', 1.12)])]
    f = M.fit_fixture(_sels(mk))
    assert f is not None and f.fit_rmse > M.RMSE_MAX and f.inconsistent


def test_too_little_data_returns_none():
    one_x_two = _mk('1', [('Home', 2.0), ('Draw', 3.4), ('Away', 3.9)])
    btts = _mk('29', [('Yes', 1.8), ('No', 1.95)])
    tt = _mk('19', [('Over 0.5', 1.3), ('Under 0.5', 3.3)], 'total=0.5')
    dc = _mk('10', [('Home or Draw', 1.25), ('Home or Away', 1.30), ('Draw or Away', 1.75)])
    assert M.fit_fixture(_sels([one_x_two])) is None                  # 1 group (+ its synthetic DC, never fitted)
    assert M.fit_fixture(_sels([one_x_two, dc])) is None              # DC overlaps: excluded from the fit
    assert M.fit_fixture(_sels([btts, tt])) is None                   # 2 groups but no 1X2 and no total-goals line
    lone = _mk('18', [('Over 2.5', 1.9)], 'total=2.5')                # one priced outcome: not a group
    assert M.fit_fixture(_sels([btts, lone])) is None
    assert M.fit_fixture([]) is None and M.fit_fixture(None) is None
    assert M.fit_fixture(_sels([one_x_two, btts])) is not None


def test_fixture_models_never_raises_on_garbage(capsys):
    good = _sels(_book(1.5, 1.2))
    out = M.fixture_models({'a': None, 'b': [1, 2, 3], 'c': [{'odds': 'x', 'group': 'g', 'pred': 5}],
                            'd': ({'e': None}, 'junk'), 'e': 5, 'f': ({'e': {'league': 'X'}, 's1': 0.42}, good),
                            'g': good, 'h': [{'group': 'g', 'odds': 2.0, 'pred': lambda *a: 1 / 0, 'fam': 'Goals O/U'}] * 2},
                           rho_fn=None)
    assert set(out) == set('abcdefgh')
    assert all(out[k] is None for k in 'abcdeh')
    assert out['f'].h1_share == 0.42 and out['g'].h1_share == M.H1_SHARE_DEFAULT
    assert M.fixture_models(None) == {} and M.fixture_models([1, 2]) == {}

    def boom(eid):
        raise RuntimeError('rho source down')
    assert M.fixture_models({'x': good}, rho_fn=boom) == {'x': None}
    assert 'rho source down' in capsys.readouterr().err
    assert M.fixture_models({'x': good}, rho_fn=lambda eid: -0.05)['x'].rho == -0.05


# =====================================================================  de-vig
def test_devig_parity_with_oracle_verify():
    mk = [_mk('1', [('Home', 1.95), ('Draw', 3.40), ('Away', 4.10)]),
          _mk('18', [('Over 2.5', 1.83), ('Under 2.5', 1.97)], 'total=2.5')]
    f = M.fit_fixture(_sels(mk))
    trio = [1.95, 3.40, 4.10]
    for code, o in zip(('1', 'X', '2'), trio):
        assert f.devig_1x2[code] == pytest.approx(DV.fair_three_way(o, trio), abs=1e-12)
    assert list(f.shin_1x2.values()) == pytest.approx(DV.devig_shin(trio), abs=1e-12)
    # two-way: the fitted group's target is the oracle_verify proportional fair
    grp = [g for g in M._fit_groups(_sels(mk)) if g['fam'] == 'Goals O/U'][0]
    assert grp['target'][0] == pytest.approx(DV.fair_two_way(1.83, 1.97), abs=1e-12)
    assert grp['target'][1] == pytest.approx(DV.fair_two_way(1.97, 1.83), abs=1e-12)


# =====================================================================  pricing
def test_ah_whole_line_sums_to_one_and_quarter_line_splits():
    f = _fit(1.8, 1.0)
    s = _by_key(_sels(_book(1.8, 1.0)), '16|home|-1')
    w, q = M.price(f, s)
    lose = _brute_ft(f, lambda H_, A_, a, b: 'W' if s['pred'](H_, A_, a, b) == 'L' else 'L')[0]
    assert w + q + lose == pytest.approx(1.0, abs=1e-12)
    assert (w, q) == pytest.approx(_brute_ft(f, s['pred']), abs=1e-12) and q > 0.15
    # quarter lines (build_selections skips them; price() splits the stake over the two neighbours)
    for side, h in (('home', -0.75), ('away', 0.25), ('home', -1.25)):
        sq = {'fam': 'Asian Handicap', 'key': f'16|{side}|{h:g}', 'group': 'q', 'pred': H.ah_pred(side, h), 'needs_half': False}
        lo, hi = _brute_ft(f, H.ah_pred(side, h - 0.25)), _brute_ft(f, H.ah_pred(side, h + 0.25))
        assert M.price(f, sq) == pytest.approx(((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2), abs=1e-12)
    so = {'fam': 'Goals O/U', 'key': '18|O|2.25', 'group': 'q', 'pred': H.ou_pred(2.25, True), 'needs_half': False}
    lo, hi = _brute_ft(f, H.ou_pred(2.0, True)), _brute_ft(f, H.ou_pred(2.5, True))
    assert M.price(f, so) == pytest.approx(((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2), abs=1e-12)


def _special_markets():
    return [_mk('1', [('Home', 1.9), ('Draw', 3.5), ('Away', 4.2)]),
            _mk('18', [('Over 2.5', 1.85), ('Under 2.5', 1.95)], 'total=2.5'),
            _mk('50', [('Yes', 1.45), ('No', 2.6)]), _mk('51', [('Yes', 2.3), ('No', 1.6)]),
            _mk('58', [('Yes', 3.1), ('No', 1.35)], 'total=0.5'), _mk('59', [('Yes', 3.3), ('No', 1.3)], 'total=1.5'),
            _mk('450001', [('0-1', 4.0), ('2', 3.5), ('3-5+', 1.9)]),
            _mk('450002', [('0', 4.0), ('1-3+', 1.25)]), _mk('450003', [('0', 2.8), ('1-3+', 1.4)]),
            _mk('450004', [('0', 1.07), ('1', 1.25), ('2', 1.35), ('3+', 1.8)]),
            _mk('810002', [('0', 1.5), ('1', 1.6), ('2+', 1.3)]),
            _mk('68', [('Over 0.5', 1.35), ('Under 0.5', 3.0)], 'total=0.5'),
            _mk('52', [('1st Half', 3.2), ('2nd Half', 2.1), ('Equal', 3.4)]),
            _mk('8', [('Home', 1.9), ('Away', 2.5), ('None', 11.0)], 'goalnr=1'),
            _mk('60200', [('Home', 1.5), ('Away', 2.2)]),
            _mk('10', [('Home or Draw', 1.25), ('Home or Away', 1.30), ('Draw or Away', 1.75)]),
            _mk('166', [('Over 9.5', 1.85), ('Under 9.5', 1.85)], 'total=9.5')]


def test_half_and_band_families_match_brute_force():
    sels = _sels(_special_markets())
    f = _fit(1.55, 1.15, s1=0.44)
    fams = {'Win Either Half', 'Goal Bounds', 'Excluded Goals', 'Halves Specials', 'FH/SH Goals', 'Double Chance'}
    seen = set()
    for s in sels:
        if s['fam'] not in fams:
            continue
        seen.add(s['fam'])
        brute = _brute_half(f, s['pred']) if s['needs_half'] else _brute_ft(f, s['pred'])
        assert M.price(f, s) == pytest.approx(brute, abs=1e-10), s['key']
    assert seen == fams
    keys = {s['key'] for s in sels}
    assert {'50|Yes', '51|Yes', '58|0.5|Yes', '59|1.5|No', '450001|3-5+', '450004|0', '810002|2+'} <= keys


def test_full_time_from_halves_matches_full_time_grid():
    """The half model's full-time totals equal the full-time grid (Poisson splitting), a check on the 4-D grid."""
    f = _fit(1.55, 1.15)
    for L in (0.5, 1.5, 2.5, 3.5):
        ft = M.price(f, {'fam': 'Goals O/U', 'key': f'18|O|{L:g}', 'group': 'x', 'pred': H.ou_pred(L, True), 'needs_half': False})
        hf = M.price(f, {'fam': 'Goals O/U', 'key': f'zz|O|{L:g}', 'group': 'x', 'pred': H.ou_pred(L, True), 'needs_half': True})
        assert ft[0] == pytest.approx(hf[0], abs=2e-4)


def test_corners_cards_and_goal_order_return_none():
    sels = _sels(_special_markets())
    f = _fit()
    seq = [s for s in sels if hasattr(s['pred'], 'seq')]
    assert {s['fam'] for s in seq} == {'First Goal', '1UP'}
    assert all(M.price(f, s) is None for s in seq)
    assert M.price(f, _by_key(sels, '8|1|None')) is not None        # "no goal" is a plain full-time market
    for fam, key in (('Corners Total', '166|O|9.5'), ('Cards Total', 'x|O|4.5'), ('Bookings', 'y'), ('Team Corners', '900300|O|4.5')):
        s = {'fam': fam, 'key': key, 'group': 'c', 'pred': H.ou_pred(4.5, True), 'needs_half': False}
        assert M.price(f, s) is None and M.leg_block(f, s, 1.9, 0.6, 0.5) is None
    assert M.price(None, sels[0]) is None and M.price(f, None) is None


def test_full_time_preds_ignore_half_scores():
    """Every non-needs_half pred build_selections writes gives the same answer with or without h1/a1."""
    for s in _sels(_special_markets() + _book(1.5, 1.1)):
        if s['needs_half']:
            continue
        for h, a in ((0, 0), (1, 0), (2, 2), (3, 1), (0, 4)):
            for h1, a1 in ((0, 0), (min(h, 1), min(a, 1)), (h, a)):
                assert s['pred'](h, a, None, None) == s['pred'](h, a, h1, a1), s['key']


def test_leg_block_maths():
    f = _fit(1.8, 1.0)
    s = _by_key(_sels(_book(1.8, 1.0)), '16|home|-1')
    w, q = M.price(f, s)
    b = M.leg_block(f, s, 2.4, 0.70, 0.55, source='live')
    assert set(b) == {'lh', 'la', 'fit_rmse', 'inconsistent', 'source', 'p_mm', 'p_win_mm', 'push_mm', 'ev_mm',
                      'gap_stats_mm', 'gap_mkt_mm'}
    assert b['source'] == 'live' and b['inconsistent'] is False
    assert b['p_mm'] == round(w / (1 - q), 4) and b['p_win_mm'] == round(w, 4) and b['push_mm'] == round(q, 4)
    assert b['ev_mm'] == round(2.4 * w + q - 1, 4)
    assert b['gap_stats_mm'] == round(0.70 - w / (1 - q), 4) and b['gap_mkt_mm'] == round(0.55 - w / (1 - q), 4)
    nb = M.leg_block(f, s, 2.4, None, None)
    assert nb['gap_stats_mm'] is None and nb['gap_mkt_mm'] is None and nb['source'] == 'snapshot'


def test_fitted_model_reproduces_unfitted_markets():
    """DC is never fitted, but its p_mm from a consistent book must equal the de-vigged 1X2 sums."""
    sels = _sels(_book(1.6, 1.2))
    f = M.fit_fixture(sels)
    dc = M.leg_block(f, _by_key(sels, '10|1X'), 1.3, None, None)
    assert dc['p_mm'] == pytest.approx(f.devig_1x2['1'] + f.devig_1x2['X'], abs=0.005)


# =====================================================================  rho per league
def test_rho_for_league(monkeypatch):
    tmp_path = Path(tempfile.mkdtemp(prefix='hfpts_mm_'))     # not pytest's tmp_path: its base dir is ACL-locked on this box
    p = tmp_path / 'rho.json'
    p.write_text(json.dumps({'rhoByLeague': {'premier test': -0.07}}), encoding='utf-8')
    monkeypatch.setattr(M, 'RHO_FILE', p)
    assert M.rho_for_league('sr:tournament:1', 'Premier Test') is None          # HFPTS_MM_DC default off
    monkeypatch.setenv('HFPTS_MM_DC', 'on')
    assert M.rho_for_league('sr:tournament:1', ' Premier Test ') == -0.07
    assert M.rho_for_league('sr:tournament:1', 'Other') is None
    monkeypatch.setattr(M, 'RHO_FILE', tmp_path / 'missing.json')
    assert M.rho_for_league('sr:tournament:1', 'Premier Test') is None
    # fixture_models reads the league off the engine ctx when no rho_fn is given
    monkeypatch.setattr(M, 'RHO_FILE', p)
    out = M.fixture_models({'x': ({'e': {'league': 'Premier Test', 'leagueId': 'sr:tournament:1'}}, _sels(_book(1.4, 1.0)))})
    assert out['x'].rho == -0.07
    shutil.rmtree(tmp_path, ignore_errors=True)


# =====================================================================  speed
def _timed(data):
    t0 = time.perf_counter()
    fits = M.fixture_models(data)
    for eid, (_, ss) in data.items():
        for s in ss:
            M.price(fits[eid], s)
    return (time.perf_counter() - t0) * 1e3 / len(data)


def test_speed_synthetic():
    sels = _sels(_special_markets() + _book(1.5, 1.1))
    data = {f'e{i}': (None, sels) for i in range(20)}
    ms = min(_timed(data) for _ in range(2))
    sys.stderr.write(f'[market-model] synthetic: {ms:.1f} ms/fixture ({len(sels)} selections)\n')
    assert ms <= 60


@pytest.mark.skipif(not FROZEN_SNAP.is_file(), reason='frozen 10-28 snapshot absent')
def test_speed_real_fixtures():
    evs, _ = H.load_snapshots([str(FROZEN_SNAP)])
    data = {}
    for e in evs[:60]:
        c = H.build_ctx(e)
        data[e['eventId']] = (c, H.build_selections(c))
    n = sum(len(v[1]) for v in data.values()) / len(data)
    cold = _timed(data)
    warm = _timed(data)
    sys.stderr.write(f'[market-model] real: cold {cold:.1f} / warm {warm:.1f} ms/fixture ({n:.0f} selections avg)\n')
    assert min(cold, warm) <= 60
    fits = M.fixture_models(data)
    ok = [f for f in fits.values() if f]
    assert len(ok) >= 0.9 * len(data)
