"""evidence-v1 engine integration (Phase 4): the layout runs through run_pipeline_v6 on the 12 Nov snapshot
with model fields injected on the priced legs (Phase 3 is not wired yet), and degrades to empty evidence slips
(never a price fallback) when the fields are absent. No network, no Claude.

Run: python -m pytest tools/test_hfpts_v7_engine.py -q --basetemp=.tmp/pt_v7e
"""
import json
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_engine_v6 as E  # noqa: E402
from tools import hfpts_selection_engine as H  # noqa: E402

TD = Path(__file__).resolve().parent / 'testdata'
SNAP = str(TD / 'v6_engine_2026-11-12.json.gz')
CONTRACT = Path(__file__).resolve().parents[1] / 'contract' / 'method_params.json'
DATE, NOW = '2026-11-12', '2026-11-12T05:16:28Z'
EVIDENCE = ['EVIDENCE40', 'TOP39', 'GOALS_ONLY', 'BTTS_GG', 'RESULTS', 'CORNERS_OVER', 'HALVES', 'ODDS3', 'MORNING_KO',
            'EVENING_KO', 'NONSENIOR', 'MULTISCORE']


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    saved = dict(H.FIXES)
    monkeypatch.setenv('HFPTS_ENRICH', 'off')
    monkeypatch.setenv('HFPTS_ALLOWLIST', 'off')
    monkeypatch.setenv('HFPTS_EDGE_CEIL', 'off')
    monkeypatch.setenv('HFPTS_RANK', 'v6')
    monkeypatch.delenv('HFPTS_FD_FEATURES', raising=False)
    monkeypatch.setattr(E, '_F', types.SimpleNamespace(
        flags_for_leg=lambda e, leg, fd=None: {'d': None, 'r': 0.0, 'flags': [], 'n_agree': 0, 'n_red': 0}, BLEND=(20, 10)))
    # the v7 model is stubbed out here (the tests below inject its fields themselves); the real one has its own tests
    monkeypatch.setattr(E, 'M', types.SimpleNamespace(load_model=lambda *a, **k: None,
                                                      annotate_legs=lambda e, legs, model: legs))
    yield
    H.FIXES.clear(); H.FIXES.update(saved)


def _params(tmp_path, layout, v7=None):
    p = json.loads(CONTRACT.read_text(encoding='utf-8'))
    p['slips']['layout'] = layout
    for k, v in (v7 or {}).items():
        p['slips']['v7'][k] = v
    path = tmp_path / f'mp_{layout}.json'
    path.write_text(json.dumps(p), encoding='utf-8')
    return str(path)


def _inject(monkeypatch, bump=0.04, weight=None):
    """Wrap the v6 pool so every leg carries the Phase 3 model fields (a chance a little above the price)."""
    real = E.pool.price_event_v6

    def wrapped(*a, **kw):
        legs = real(*a, **kw)
        for i, r in enumerate(legs):
            fc = min(0.97, float(r['p_hat']) + bump)
            r.update(fair_chance=fc, fair_source='grid', edge=fc * r['odds'] - 1, uncertainty=0.01,
                     evidence_weight=weight(r) if weight else 1.0 + (i % 7) * 0.1, evidence_n=20.0,
                     evidence_lines=[{'label': 'Last 10', 'text': 'scored in 8 of 10', 'weight': 1.0, 'n': 10}],
                     reliability={'won': 0.71, 'n': 412, 'flagged': False}, input_moves=[{'input': 'form', 'pts': 1.2}],
                     n_searched=len(legs))
        return legs
    monkeypatch.setattr(E.pool, 'price_event_v6', wrapped)


def _run(tmp_path, layout='evidence-v1', v7=None):
    return E.run_pipeline_v6(DATE, None, [SNAP], NOW, tmp_path / 'out', 'off', slip_params_path=_params(tmp_path, layout, v7),
                             fd_path=str(tmp_path / 'no_fd.json'), maps_path=str(tmp_path / 'no_maps.json'))


def test_dispatch_accepts_evidence_layout(tmp_path):
    assert H.v6_active(H.load_slip_params(_params(tmp_path, 'evidence-v1')))
    assert H.v6_active(H.load_slip_params(_params(tmp_path, 'ladder-v1')))
    assert not H.v6_active(H.load_slip_params(_params(tmp_path, 'core-v1')))
    assert H.v6_mismatch_warnings(H.load_slip_params(_params(tmp_path, 'evidence-v1'))) == []


def test_evidence_layout_is_the_rollback_in_the_contract():
    # evidence-v1 was live 2026-11-18..21; stats-v1 replaced it on 2026-11-22 (owner) and evidence-v1 is the rollback
    sl = json.loads(CONTRACT.read_text(encoding='utf-8'))['slips']
    assert sl['layout'] == 'stats-v1' and sl['kinds_by_layout']['evidence-v1'] == EVIDENCE


def test_evidence_method_file_layout_keys_and_rungs(tmp_path, monkeypatch):
    _inject(monkeypatch)
    _, slate, m = _run(tmp_path)
    assert m['slip_layout'] == 'evidence-v1' and m['method']['slip_layout'] == 'evidence-v1'
    assert set(EVIDENCE) <= set(m['slips']) and 'PATTERN40' not in m['slips'] and 'LOTTERY' not in m['slips']
    ev = m['slips']['EVIDENCE40']
    assert ev and len({l['eventId'] for l in ev}) == len(ev) <= 40
    n = len(ev)
    for rung, first in (('EVIDENCE40_TOP10', 10), ('EVIDENCE40_TOP5', 5)):
        if n > first:
            assert m['slips'][rung] == ev[:first] and m['slips_meta'][rung]['derived_of'] == 'EVIDENCE40'
    assert m['slips_meta']['EVIDENCE40']['label'] == 'Evidence Top 40'
    assert m['slips_meta']['TOP39']['label'] == 'Top best 40 (price only)' and m['slips']['TOP39']
    assert m['slips_meta']['MULTISCORE']['book_by_default'] is False
    assert 'MULTISCORE' not in m['slip_order'] and 'EVIDENCE40' in m['slip_order']
    assert m['slip_order'].index('EVIDENCE40') < m['slip_order'].index('TOP39')
    assert slate['top39'] and all(r['stakePct'] == 0 for r in slate['top39'])      # the slate stays the price-only list


def _band():
    """The contract's slips.band, whatever it is today (owner 2026-11-28: floor 1.01, cap 5.00, Correct Score 15.00)."""
    return json.loads(CONTRACT.read_text(encoding='utf-8'))['slips']['band']


def test_no_slip_leg_outside_the_owner_price_band(tmp_path, monkeypatch):
    """Owner directive 2026-11-21: no slip leg is priced outside the contract's slips.band, with the value gate off
    (the live setting) and on. The band follows the contract: owner 2026-11-28 lowered the floor to 1.01 (any bookable
    price; the 1.26 floor of 2026-11-22 and the 1.20 market floors of 2026-11-23 are rollbacks), cap 5.00, Correct
    Score up to 15.00. The engine's warning names the contract band."""
    band = _band()
    lo, hi = E.STY.band_of({'mid': None, 'book_as': {}}, band)
    _inject(monkeypatch, weight=lambda r: 10.0 * float(r['p_win']))      # strongest evidence = the shortest price
    for v7 in ({}, {'value_gate': True}):
        _, slate, m = _run(tmp_path, v7=v7)
        legs = [l for k, sl in m['slips'].items() for l in sl]
        bad = [l for l in legs if not E.STY.in_band(l, band)]
        assert legs and not bad, sorted({float(l['odds']) for l in bad})
        assert any(f'price band {lo:.2f}-{hi:.2f}' in w for w in slate['engineMeta']['warnings'])


def test_band_filter_unit():
    legs = [{'odds': o} for o in (1.01, 1.29, 1.30, 2.5, 5.0, 5.01, None, 'x')]
    band = {'leg_odds_min': 1.30, 'leg_odds_max': 5.00, 'cs_mids': ['551'], 'cs_leg_odds_max': 15.0}
    keep, out = E.band_filter(legs, band)
    assert [r['odds'] for r in keep] == [1.30, 2.5, 5.0] and out['dropped'] == 5
    assert E.band_filter(legs, None) == (legs, None)
    cs = [{'odds': o, 'mid': '551'} for o in (1.20, 9.0, 16.0)]
    assert [r['odds'] for r in E.band_filter(cs, band)[0]] == [9.0]                # Correct Score cap 15.00
    assert len(E.band_filter(cs, band, whole_market_mids=('551',))[0]) == 3       # whole market kept for the builder
    h1 = [{'odds': o, 'mid': '999', 'book_as': {'market_name': '1st Half - Correct Score'}} for o in (6.0, 16.0)]
    assert [r['odds'] for r in E.band_filter(h1, band)[0]] == [6.0]                 # any correct-score market by name


def test_every_evidence_leg_carries_the_report_and_the_model_chance(tmp_path, monkeypatch):
    _inject(monkeypatch)
    _, _, m = _run(tmp_path)
    for leg in m['slips']['EVIDENCE40']:
        v7 = leg['v6']['v7']
        assert v7['fair_source'] == 'grid' and v7['reliability']['n'] == 412 and v7['input_moves'][0]['input'] == 'form'
        assert v7['edge'] >= v7['required_edge'] > 0 and v7['n_searched']
        assert abs(leg['v6']['p_win'] - v7['fair_chance']) < 1e-9 or leg['v6']['p_push'] > 0
    chances = [l['v6']['p_win'] for l in m['slips']['EVIDENCE40']]
    r3 = [round(c, 3) for c in chances]                  # ties at 3 dp go to the higher price
    assert r3 == sorted(r3, reverse=True)
    assert all('v7' not in l['v6'] for l in m['slips']['TOP39'])                 # the price-only list is untouched
    c = m['v7']['counts']
    assert m['v7']['layout'] == 'evidence-v1' and c['with_model_chance'] == c['priced'] > 0


def test_no_model_fields_means_empty_evidence_slips_never_the_price(tmp_path):
    _, slate, m = _run(tmp_path)
    assert m['slips']['EVIDENCE40'] == [] and 'never filled from the price' in m['slips_meta']['EVIDENCE40']['reason']
    assert m['slips']['GOALS_ONLY'] == [] and m['slips']['TOP39']            # price-only Top 40 still books
    assert m['v7']['counts']['with_model_chance'] == 0
    assert any('evidence-v1: no leg carries the v7 model fields' in w for w in slate['engineMeta']['warnings'])


def test_report_reaches_the_renderer_and_top39_records_stay_price_only(tmp_path, monkeypatch):
    """Regressions: the renderer reads the per-leg report at slip-leg level (leg['v7']), and a leg in both
    EVIDENCE40 and TOP39 must keep its price-only chance in records[].pick (the slate row's modelProb)."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'packages' / 'runtime' / 'scripts'))
    import render_directive as rd
    # strongest evidence = the likeliest favourite leg inside the price-only list's own floor (contract slips.v6.top,
    # 1.26; the pool floor is 1.01 since owner 2026-11-28), so EVIDENCE40 and TOP39 share legs
    top_lo = float(json.loads(CONTRACT.read_text(encoding='utf-8'))['slips']['v6']['top']['leg_odds_min'])
    _inject(monkeypatch, weight=lambda r: (top_lo <= r['odds'] <= 3.0 and not r.get('dog_or_draw')) + float(r['p_win']))
    _, slate, m = _run(tmp_path)
    ev = m['slips']['EVIDENCE40']
    assert ev and all(l['v7'] == l['v6']['v7'] for l in ev)
    assert all(rd.v7_leg_block(l) for l in ev) and all('v7' not in l for l in m['slips']['TOP39'])
    both = {(l['eventId'], l['type_key']) for l in ev} & {(l['eventId'], l['type_key']) for l in m['slips']['TOP39']}
    assert both                                     # the overlap the regression needs
    rec = {r['eventId']: r for r in m['records']}
    for row in slate['top39']:
        pick = rec[row['eventId']]['pick']
        assert abs(pick['p'] - row['modelProb']) < 1e-12 and 'v7' not in pick['v6']


def test_unbooked_multiscore_keeps_its_rung_and_odds3_max_follows_v7(tmp_path, monkeypatch):
    """Regressions: a Multiscore list of 3 or fewer still books its Top 3 rung (the full list never books), and
    slips_meta max_legs for ODDS3 comes from slips.v7.odds3, the block the v7 builder reads."""
    _inject(monkeypatch)
    real = E.S7.build_multiscore
    monkeypatch.setattr(E.S7, 'build_multiscore', lambda legs, cfg=None: (real(legs, cfg)[0][:2], 'short'))
    _, _, m = _run(tmp_path, v7={'odds3': dict(json.loads(CONTRACT.read_text(encoding='utf-8'))['slips']['v7']['odds3'],
                                                max_legs=4)})
    assert len(m['slips']['MULTISCORE']) == 2 and m['slips']['MULTISCORE_TOP3'] == m['slips']['MULTISCORE']
    assert 'MULTISCORE_TOP3' in m['slip_order'] and 'MULTISCORE' not in m['slip_order']
    assert m['slips_meta']['MULTISCORE']['rungs_dropped'] == []
    assert m['slips_meta']['ODDS3']['max_legs'] == 4 and len(m['slips']['ODDS3']) <= 4


def test_ladder_v1_method_file_is_unchanged(tmp_path):
    _, _, m = _run(tmp_path, 'ladder-v1')
    assert m['slip_layout'] == 'ladder-v1' and 'v7' not in m and 'EVIDENCE40' not in m['slips']


# ---------------------------------------------------------------- the real Phase 3 model wired in (close-out)
def _real_model(monkeypatch):
    from tools import hfpts_model_v7 as real
    monkeypatch.setattr(E, 'M', real)
    return real


def test_real_model_annotates_evidence_legs_and_the_method_is_strict_json(tmp_path, monkeypatch):
    real = _real_model(monkeypatch)
    calls = []
    orig = real.annotate_legs
    monkeypatch.setattr(real, 'annotate_legs', lambda e, legs, model: calls.append(model) or orig(e, legs, model))
    _, slate, m = E.run_pipeline_v6(DATE, None, [SNAP], NOW, tmp_path / 'out', 'off',
                                    slip_params_path=_params(tmp_path, 'evidence-v1'),
                                    fd_path=str(tmp_path / 'no_fd.json'), maps_path=str(tmp_path / 'no_maps.json'),
                                    model_path=str(tmp_path / 'no_model.json'))
    assert calls and all(c is None for c in calls)                       # no model file: priors only
    mv = m['v7']['model']
    assert mv['module'] is True and mv['loaded'] is False and mv['path'].endswith('no_model.json')
    assert mv['modelled_legs'] > 0 and m['v7']['counts']['with_model_chance'] == mv['modelled_legs']
    json.dumps(m, allow_nan=False)                                          # the method writer rejects NaN
    meta = m['slips_meta'].get('EVIDENCE40') or {}
    assert meta.get('selection_k', 1.0) == 1.0                              # the shrink lives in fair_chance only


def test_ladder_v1_never_calls_the_model(tmp_path, monkeypatch):
    real = _real_model(monkeypatch)
    monkeypatch.setattr(real, 'annotate_legs', lambda *a, **k: (_ for _ in ()).throw(AssertionError('called')))
    monkeypatch.setattr(real, 'load_model', lambda *a, **k: (_ for _ in ()).throw(AssertionError('called')))
    _, _, m = _run(tmp_path, layout='ladder-v1')
    assert m['slip_layout'] == 'ladder-v1' and 'v7' not in m
