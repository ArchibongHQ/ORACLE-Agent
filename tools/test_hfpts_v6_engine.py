"""v6 engine integration (Set 3): dispatch, ladder-v1 method file, legacy byte-identity (no network, no Claude).

Snapshot: tools/testdata/v6_engine_2026-11-12.json.gz = 15 real fixtures of the 2026-11-12 SportyBet scrape.
Golden: tools/testdata/v6_engine_legacy_method_golden.json.gz = the legacy method file for that snapshot, captured
before the v6 edits with the pre-edit contract (tools/testdata/v6_engine_method_params_core.json).

Run: python -m pytest tools/test_hfpts_v6_engine.py -q
"""
import gzip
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
CORE_PARAMS = TD / 'v6_engine_method_params_core.json'
GOLDEN = TD / 'v6_engine_legacy_method_golden.json.gz'
CONTRACT = Path(__file__).resolve().parents[1] / 'contract' / 'method_params.json'
DATE, NOW = '2026-11-12', '2026-11-12T05:16:28Z'
LADDER = ['TOP39', 'BTTS_GG', 'GOALS_ONLY', 'CORNERS_OVER', 'MORNING_KO', 'EVENING_KO', 'HALVES', 'RESULTS',
          'MULTISCORE', 'LOTTERY', 'ODDS3', 'NONSENIOR']
LADDER_P40 = LADDER[:1] + ['PATTERN40'] + LADDER[1:]     # a contract copy with the retired Pattern 40 builder switched back on
RUNGS = ['TOP3', 'TOP5', 'TOP10', 'TOP20']
META_FIELDS = ('label', 'max_legs', 'legs', 'n_legs', 'p_joint', 'fair_joint', 'total_odds', 'avg_return', 'maths_source',
               'honest_note', 'description', 'reason', 'book_by_default', 'booked', 'bonus_rate', 'bonus_multiplier',
               'avg_return_with_bonus', 'p_field')


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    saved = dict(H.FIXES)
    monkeypatch.setenv('HFPTS_ENRICH', 'off')
    monkeypatch.setenv('HFPTS_ALLOWLIST', 'off')
    monkeypatch.setenv('HFPTS_EDGE_CEIL', 'off')
    monkeypatch.delenv('HFPTS_RANK', raising=False)
    monkeypatch.delenv('HFPTS_FD_FEATURES', raising=False)
    yield
    H.FIXES.clear(); H.FIXES.update(saved)


def _flags_stub(e, leg, fd=None):
    """Deterministic stand-in for tools.hfpts_flags: data chance a little above the price, 3 agreeing flags."""
    flags = [{'name': f'f{i}', 'value': 0.9, 'line_breakeven': 0.5, 'agrees': True, 'red': False} for i in range(3)]
    return {'d': min(0.99, leg['q'] + 0.03), 'r': 0.5, 'flags': flags, 'n_agree': 3, 'n_red': 0}


@pytest.fixture
def stub_flags(monkeypatch):
    monkeypatch.setattr(E, '_F', types.SimpleNamespace(flags_for_leg=_flags_stub, BLEND=(20, 10)))


def _params(tmp_path, layout, base=CONTRACT, p40=False):
    p = json.loads(Path(base).read_text(encoding='utf-8'))
    p['slips']['layout'] = layout
    if p40:
        p['slips']['kinds_by_layout']['ladder-v1'] = list(LADDER_P40)
    path = tmp_path / f'mp_{layout}{"_p40" if p40 else ""}.json'
    path.write_text(json.dumps(p), encoding='utf-8')
    return str(path)


def _run(tmp_path, params, name='o'):
    return H.run_pipeline(DATE, None, [SNAP], NOW, tmp_path / name, 'off', slip_params_path=params)


def _v6(tmp_path, monkeypatch, **kw):
    monkeypatch.setenv('HFPTS_RANK', 'v6')
    return E.run_pipeline_v6(DATE, None, [SNAP], NOW, tmp_path / 'v6', 'off',
                             slip_params_path=_params(tmp_path, 'ladder-v1', p40=kw.get('p40', False)),
                             fd_path=str(tmp_path / 'no_fd.json'),
                             maps_path=kw.get('maps_path', str(tmp_path / 'no_maps.json')))


# ------------------------------------------------------------------ dispatch matrix
@pytest.mark.parametrize('rank,layout,v6,warn', [
    (None, 'core-v1', False, False), ('pattern', 'core-v1', False, False), ('likelihood', 'core-v1', False, False),
    ('v6', 'ladder-v1', True, False), ('v6', 'core-v1', False, True), ('pattern', 'ladder-v1', False, True),
    (None, 'ladder-v1', False, True)])
def test_dispatch_matrix(tmp_path, monkeypatch, stub_flags, rank, layout, v6, warn):
    if rank:
        monkeypatch.setenv('HFPTS_RANK', rank)
    P = H.load_slip_params(_params(tmp_path, layout))
    assert H.v6_active(P) is v6
    assert bool(H.v6_mismatch_warnings(P)) is warn
    _, slate, method = _run(tmp_path, _params(tmp_path, layout))
    assert ('v6' in method) is v6 and method['slip_layout'] == layout
    assert method['engineVersion'] == (E.ENGINE_VERSION if v6 else H.ENGINE_VERSION)
    w = [x for x in slate['engineMeta']['warnings'] if x.startswith('v6 disabled:')]
    assert w == ([f"v6 disabled: HFPTS_RANK={rank or 'pattern'} slips.layout={layout}"] if warn else [])


def test_rank_mode_v6_runs_the_pattern_board(monkeypatch):
    monkeypatch.setenv('HFPTS_RANK', 'v6')
    assert H.rank_mode() == 'pattern'


@pytest.mark.parametrize('rank', [None, 'v6'])
def test_legacy_method_byte_identical_to_golden(tmp_path, monkeypatch, rank):
    """No-v6 run (and the v6/core-v1 mismatch) writes the exact pre-edit method file."""
    # Golden regenerated 2026-11-29: only diff was the new census.PRICE_ONLY key (0) from the earned-tier change (53d7da69).
    if rank:
        monkeypatch.setenv('HFPTS_RANK', rank)
    _run(tmp_path, str(CORE_PARAMS))
    got = (tmp_path / 'o' / f'method_{DATE}.json').read_bytes()
    assert got == gzip.decompress(GOLDEN.read_bytes())


# ------------------------------------------------------------------ engine-file edits
def test_derived_keys_empty_per_kind_has_no_rungs(tmp_path):
    P = H.load_slip_params(_params(tmp_path, 'ladder-v1'))
    assert H.derived_keys('LOTTERY', P) == [] and H.derived_keys('ODDS3', P) == []
    assert H.derived_keys('NONSENIOR', P) == [('TOP5', {'first': 5}), ('TOP10', {'first': 10})]
    assert H.derived_keys('GOALS_ONLY', P) == [(s, {'first': int(s[3:])}) for s in RUNGS]
    core = H.load_slip_params(_params(tmp_path, 'core-v1'))          # the rollback layout: every kind (even LOTTERY) -> Core
    assert all(H.derived_keys(k, core) == [('CORE', 'core_of')] for k in H.SLIP_KINDS + ['LOTTERY'])


def test_load_slip_params_copy_through(tmp_path):
    core = H.load_slip_params(_params(tmp_path, 'core-v1'))          # core-v1 (rollback) copies none of the v6 blocks through
    assert core['extra_kinds'] == [] and 'v6' not in core and 'kinds_by_layout' not in core
    P = H.load_slip_params(_params(tmp_path, 'ladder-v1'))
    assert P['extra_kinds'] == H.V6_EXTRA_KINDS and P['kinds_by_layout']['ladder-v1'] == LADDER
    band = json.loads(CONTRACT.read_text(encoding='utf-8'))['slips']['band']   # owner 2026-11-28: band floor 1.01
    assert P['v6']['top']['leg_odds_max'] == 5.0 and P['band']['leg_odds_min'] == band['leg_odds_min'] == 1.01
    assert P['labels']['MULTISCORE'] == 'Multiscore'
    assert P['max_legs']['ODDS3'] == 5


def test_cal_p_reads_p_hat_only_on_v6_rows():
    assert H.cal_p({'p_hat': 0.81, 'p_comb': 0.5, 'p_mkt': 0.4}) == 0.81


def test_contract_slips_block():
    sl = json.loads(CONTRACT.read_text(encoding='utf-8'))['slips']
    assert sl['layout'] == 'stats-v1' and sl['kinds'] == H.DELIVERY_ORDER   # stats-v1 live since 2026-11-22; kinds stays the core-v1 set
    assert sl['kinds_by_layout']['core-v1'] == sl['kinds'] and sl['kinds_by_layout']['ladder-v1'] == LADDER
    v6 = sl['v6']
    assert v6['top'] == {'leg_odds_min': 1.26, 'leg_odds_max': 5.0, 'max_legs': 40, 'N': 20, 'n': 10, 'min_agree': 3, 'max_red': 0,
                         'pattern_min_p_win': 0.6, 'value_check': True}
    assert v6['evidence']['rule'] == 'v6-interim-1' and v6['theme_max'] == 40 and v6['nonsenior_max'] == 40
    assert v6['theme'] == {'leg_odds_min': 1.26, 'leg_odds_max': 5.0}
    assert sl['band']['leg_odds_min'] == 1.01 and sl['band']['leg_odds_max'] == 5.0   # owner 2026-11-21 cap; floor 1.01 since owner 2026-11-28
    assert 'LOTTERY' not in sl['booked'] and sl['booked']['PATTERN40'] is True    # Lottery: meta book_by_default false only


# ------------------------------------------------------------------ v6 method file
def _expected_order(m=None, ladder=LADDER):
    """Every possible code (m=None), or the codes of method file m: a rung only when shorter than its full slip."""
    out = []
    for k in ladder:
        rungs = {'MULTISCORE': ['TOP2', 'TOP3', 'TOP5'], 'LOTTERY': [], 'ODDS3': [], 'NONSENIOR': ['TOP5', 'TOP10']}.get(k, RUNGS)
        n_full = None if m is None else len(m['slips'][k])
        out += ([] if k in ('MULTISCORE', 'LOTTERY') else [k]) + [
            f'{k}_{s}' for s in rungs if n_full is None or int(s[3:]) < n_full]
    return out


def test_v6_key_sets_order_and_meta(tmp_path, monkeypatch, stub_flags):
    _, slate, m = _v6(tmp_path, monkeypatch)
    assert len(_expected_order()) == 47          # decision 43 less Pattern 40 (retired 2026-11-17): 8 slips x 5 + Multiscore 3 + 3-odds 1 + women's 3, at most
    order = _expected_order(m)
    assert m['slip_order'] == order and 'CORNERS_OVER_TOP3' not in order       # 2 corners legs here: no duplicate rung
    for k in LADDER:                              # a dropped rung is listed on its base and appears nowhere else
        for key in m['slips_meta'][k]['rungs_dropped']:
            assert key not in m['slips'] and key not in m['slips_meta']
    assert set(m['slips']) == set(m['slips_meta']) == set(order) | {'MULTISCORE', 'LOTTERY'}
    assert m['slip_layout'] == 'ladder-v1' and m['analyst']['status'] == 'off'
    assert m['slip_policy']['extra_kinds'] == H.V6_EXTRA_KINDS
    for key, meta in m['slips_meta'].items():
        assert all(f in meta for f in META_FIELDS), key
        assert meta['maths_source'] == 'engine-v6' and meta['n_legs'] == len(m['slips'][key])
        base = meta.get('derived_of', key)
        assert meta['p_field'] == 'p_notlose'
        if 'derived_of' in meta:
            n = meta['derived_rule']['first']
            assert m['slips'][key] == m['slips'][base][:n] and meta['label'] == f"{m['slips_meta'][base]['label']} (Top {n})"
    assert m['slips_meta']['TOP39_TOP3']['p_field'] == 'p_notlose'
    assert not any(k.startswith('PATTERN40') for k in list(m['slips']) + list(m['slips_meta']) + order)   # retired from the live layout
    assert not m['slips_meta']['MULTISCORE']['book_by_default'] and not m['slips_meta']['LOTTERY']['book_by_default']
    assert m['slips_meta']['TOP39']['label'] == 'Top best 40' and m['slips']['TOP39']
    for k in ('calibration', 'fd', 'pool', 'routing', 'flags', 'evidence_rule', 'median_ko'):
        assert k in m['v6']
    assert slate['top39'] and all(r['stakePct'] == 0 for r in slate['top39'])


def test_every_slip_leg_is_a_record_candidate(tmp_path, monkeypatch, stub_flags):
    _, _, m = _v6(tmp_path, monkeypatch)
    cand = {(r['eventId'], c['type_key']): c for r in m['records'] for c in r['candidates']}
    for key, legs in m['slips'].items():
        for leg in legs:
            c = cand.get((leg['eventId'], leg['type_key']))
            assert c is not None, (key, leg['type_key'])
            assert c['book_as'] == leg['book_as'] and c['book_as']['market_name'] and c['book_as']['selection_desc']
    top = {(l['eventId'], l['type_key']) for l in m['slips']['TOP39']}
    for r in m['records']:
        if r['eventId'] in {e for e, _ in top}:
            assert r['status'] == 'PICK' and (r['eventId'], r['pick']['type_key']) in top
    _, _, m40 = _v6(tmp_path, monkeypatch, p40=True)       # the Pattern 40 builder, switched back on in a contract copy
    leg = m40['slips']['PATTERN40'][0]['v6']
    for f in ('q', 'd', 'r', 'p', 'value', 'n_agree', 'n_red', 'flags', 'fair_odds'):
        assert f in leg
    for l in m['slips']['TOP39']:                       # the price-ranked Top best shows the flags too (decision 43)
        assert 1.2 <= l['odds'] <= 3.0 and l['v6']['d'] is not None and l['v6']['flags']


def test_top_slips_rank_by_win_chance_and_carry_fd(tmp_path, monkeypatch, stub_flags):
    """Decision 44: TOP39 and PATTERN40 rank by the chance to win outright; legs show q = p_win and the fd features."""
    fdp = tmp_path / 'fd.json'
    snap = json.loads(gzip.decompress(Path(SNAP).read_bytes()))
    eids = [e['eventId'] for e in snap['events']]
    fdp.write_text(json.dumps({'features': {eid: {'div': 'X', 'elo_home': 1500} for eid in eids}}), encoding='utf-8')
    monkeypatch.setenv('HFPTS_RANK', 'v6')
    _, _, m = E.run_pipeline_v6(DATE, None, [SNAP], NOW, tmp_path / 'v6', 'off',
                                slip_params_path=_params(tmp_path, 'ladder-v1', p40=True), fd_path=str(fdp), maps_path=str(tmp_path / 'no_maps.json'))
    top = [l['v6'] for l in m['slips']['TOP39']]
    assert top and [round(v['p_win'], 3) for v in top] == sorted((round(v['p_win'], 3) for v in top), reverse=True)
    assert all(v['q'] == v['p_win'] for v in top)
    pat = [l['v6'] for l in m['slips']['PATTERN40']]
    assert pat and [v['p'] for v in pat] == sorted((v['p'] for v in pat), reverse=True)
    assert all(v['p_win'] == v['p'] and v['selection_k'] == 1.0 for v in pat)     # displayed = leg_chances(p_field 'p')
    legs = [l['v6'] for legs in m['slips'].values() for l in legs]
    assert all(v['fd'] == {'div': 'X', 'elo_home': 1500} and v['family'] for v in legs)
    assert m['v6']['fd']['matched'] == m['census']['analysed']


def _v6_with_maps(tmp_path, monkeypatch, maps, name):
    """A v6 run whose calibration maps are `maps` (p_hat kept at the de-vigged price, so only selection_k acts)."""
    from tools import hfpts_pool_v6 as pool
    monkeypatch.setattr(E, 'load_maps', lambda path, today=None: maps)
    monkeypatch.setattr(pool, 'p_hat_of', lambda maps_, family, p_mkt: (p_mkt, 'devig'))
    monkeypatch.setenv('HFPTS_RANK', 'v6')
    return E.run_pipeline_v6(DATE, None, [SNAP], NOW, tmp_path / name, 'off', slip_params_path=_params(tmp_path, 'ladder-v1', p40=True),
                             fd_path=str(tmp_path / 'no_fd.json'))[2]


def test_selection_k_missing_changes_nothing_present_lowers_the_joint(tmp_path, monkeypatch, stub_flags):
    """Decision 46: no maps["selection_k"] -> k = 1, slips and meta as without maps; k > 1 lowers p_joint and the
    displayed chance of that kind (and its rungs) only."""
    base = _v6_with_maps(tmp_path, monkeypatch, None, 'a')
    same = _v6_with_maps(tmp_path, monkeypatch, {'as_of': DATE}, 'b')
    assert same['slips'] == base['slips'] and same['slips_meta'] == base['slips_meta']
    assert all(m['selection_k'] == 1.0 for m in base['slips_meta'].values())
    k = _v6_with_maps(tmp_path, monkeypatch, {'as_of': DATE, 'selection_k': {'TOP39': 1.5, 'PATTERN40': 1.5}}, 'c')
    for key in ('TOP39', 'TOP39_TOP3', 'PATTERN40', 'PATTERN40_TOP3'):
        a, b = base['slips_meta'][key], k['slips_meta'][key]
        assert b['selection_k'] == 1.5
        if b['n_legs'] == a['n_legs']:      # Pattern 40's 0.60 chance floor can drop legs once k lowers their chance
            assert b['p_joint'] < a['p_joint'] and b['avg_return'] < a['avg_return']
        else:                               # (more often since the 1.30 floor, 2026-11-21): a shorter slip, never longer
            assert key.startswith('PATTERN40') and b['n_legs'] < a['n_legs']
        for leg in k['slips'][key]:
            v = leg['v6']
            assert v['selection_k'] == 1.5 and v['p_win'] < v['p_win_raw']
    for key in ('GOALS_ONLY', 'NONSENIOR', 'ODDS3'):
        assert k['slips_meta'][key] == base['slips_meta'][key] and k['slips'][key] == base['slips'][key]


def test_themed_slips_use_the_theme_band(tmp_path, monkeypatch, stub_flags):
    """Decision 45: themed, kickoff and non-senior slips take legs priced within slips.v6.theme (1.30-5.00 since the
    owner directive of 2026-11-21)."""
    _, _, m = _v6(tmp_path, monkeypatch)
    for k in ('GOALS_ONLY', 'BTTS_GG', 'CORNERS_OVER', 'HALVES', 'RESULTS', 'MORNING_KO', 'EVENING_KO', 'NONSENIOR'):
        assert all(1.26 <= l['odds'] <= 5.0 for l in m['slips'][k]), k


def test_stale_maps_still_build_every_slip(tmp_path, monkeypatch, stub_flags):
    stale = tmp_path / 'maps.json'
    stale.write_text(json.dumps({'version': 1, 'as_of': '2026-10-01', 'pooled': {}}), encoding='utf-8')
    _, slate, m = _v6(tmp_path, monkeypatch, maps_path=str(stale))
    assert m['v6']['calibration']['fresh'] is False
    assert any('calibration maps missing or stale' in w for w in slate['engineMeta']['warnings'])
    for k in LADDER:
        assert k in m['slips_meta']
    for k in ('TOP39', 'GOALS_ONLY', 'MORNING_KO', 'EVENING_KO', 'MULTISCORE', 'LOTTERY', 'ODDS3', 'NONSENIOR'):
        assert m['slips'][k], k                                # ODDS3 / LOTTERY are no longer skipped on stale maps
    legs = [l['v6'] for legs in m['slips'].values() for l in legs]
    assert all(l['p_hat_source'] in ('devig', 'identity_family') for l in legs)
    assert all(l['q'] is not None for l in legs)


def test_flags_module_missing_empties_only_pattern40(tmp_path, monkeypatch):
    monkeypatch.setattr(E, '_F', None)
    _, slate, m = _v6(tmp_path, monkeypatch, p40=True)
    assert m['v6']['flags']['status'] == 'module missing' and m['slips']['PATTERN40'] == []
    assert m['slips']['TOP39'] and m['slips']['GOALS_ONLY'] and m['slips']['NONSENIOR'] and slate['top39']
    assert m['slip_order'] == _expected_order(m, LADDER_P40) and 'PATTERN40' in m['slip_order']


def test_real_flags_module_scores_pattern40(tmp_path, monkeypatch):
    F = pytest.importorskip('tools.hfpts_flags')
    monkeypatch.setattr(E, '_F', F)
    _, _, m = _v6(tmp_path, monkeypatch, p40=True)
    assert m['v6']['flags']['status'] == 'on' and m['v6']['flags']['errors'] == 0 and m['v6']['flags']['scored'] > 0
    for leg in m['slips']['PATTERN40']:
        v = leg['v6']
        assert 1.2 <= leg['odds'] <= 3.0 and v['n_agree'] >= 3 and v['n_red'] == 0 and v['r'] > 0


def test_blend_weights_come_from_the_flags_module(tmp_path, monkeypatch):
    monkeypatch.setattr(E, '_F', types.SimpleNamespace(flags_for_leg=_flags_stub, BLEND={'N': 30, 'n': 5}))
    P = H.load_slip_params(_params(tmp_path, 'ladder-v1'))
    assert E.v6_cfg(P)['top']['N'] == 30.0 and E.v6_cfg(P)['top']['n'] == 5.0


def test_real_blend_constant_is_passed_through(tmp_path):
    F = pytest.importorskip('tools.hfpts_flags')
    cfg = E.v6_cfg(H.load_slip_params(_params(tmp_path, 'ladder-v1')))
    assert cfg['top']['N'] == float(F.BLEND['N']) and cfg['top']['n'] == float(F.BLEND['n'])


def test_value_check_switch(tmp_path, monkeypatch, stub_flags):
    """top.value_check false lifts the measured-cost floor; true keeps it (every leg here fails a +50% floor)."""
    from tools import hfpts_pool_v6 as pool
    monkeypatch.setattr(pool, 'cost_of', lambda costs, fam, odds: {'band': 'x', 'ret': 0.5, 'n': 999, 'source': 'own'})
    p = json.loads(CONTRACT.read_text(encoding='utf-8'))
    p['slips']['layout'] = 'ladder-v1'
    p['slips']['kinds_by_layout']['ladder-v1'] = list(LADDER_P40)
    monkeypatch.setenv('HFPTS_RANK', 'v6')
    for vc, empty in ((True, True), (False, False)):
        p['slips']['v6']['top']['value_check'] = vc
        pp = tmp_path / f'vc_{vc}.json'
        pp.write_text(json.dumps(p), encoding='utf-8')
        _, _, m = E.run_pipeline_v6(DATE, None, [SNAP], NOW, tmp_path / f'o{vc}', 'off', slip_params_path=str(pp),
                                    fd_path=str(tmp_path / 'x.json'), maps_path=str(tmp_path / 'y.json'))
        assert (m['slips']['PATTERN40'] == []) is empty and m['v6']['top']['value_check'] is vc


def test_live_ladder_v1_retires_pattern40_but_keeps_its_label():
    sl = json.loads(CONTRACT.read_text(encoding='utf-8'))['slips']
    assert 'PATTERN40' not in sl['kinds_by_layout']['ladder-v1']
    assert sl['labels']['PATTERN40'] == 'Pattern 40'       # older method files still render


def test_load_fd_features(tmp_path):
    w = []
    assert E.load_fd_features(DATE, w, str(tmp_path / 'missing.json')) == {} and w
    p = tmp_path / 'f.json'
    p.write_text(json.dumps({'features': {'sr:match:1': {'div': 'E0'}}}), encoding='utf-8')
    assert E.load_fd_features(DATE, None, str(p)) == {'sr:match:1': {'div': 'E0'}}


def test_v6_rows_tag_their_sfpt_and_p_comb_is_the_corrected_chance(tmp_path, monkeypatch, stub_flags):
    # the TS harness (V-1-HFPTS) re-derives the legacy blend for untagged rows; v6 rows must carry `v6: True`
    # and p_comb == p_cal, or the live board is withheld (2026-11-15 go-live)
    _, s, m = _v6(tmp_path, monkeypatch)
    rows = [x for k in ('top39', 'selectedTop39') for x in (s.get(k) or [])]
    assert rows
    for r in rows:
        sf = r['sfpt']
        assert sf.get('v6') is True
        assert abs(sf['p_comb'] - sf['p_cal']) <= 0.005
        assert sf['p_hat_source'] in ('identity_family', 'devig', 'map') and sf['family'] and sf['p_comb_check'] == 'ok'


def test_p_comb_defect_catches_a_corrupted_p_comb_the_old_self_check_passed(monkeypatch):
    from tools import hfpts_pool_v6 as pool
    monkeypatch.setattr(pool, 'apply_map', lambda maps, fam, p: p * 0.9)
    maps = {'as_of': DATE}
    leg = {'family': 'totals', 'p_mkt': 0.80}
    leg.update(odds=1.3)
    pool.set_probs(leg, 0.72, 'map')
    assert pool.p_comb_defect(leg, maps) is None
    # corrupt p_comb AND p_hat together: p_comb == p_hat == p_cal still holds, so the old self-comparison passes
    leg.update(p_comb=0.95, p_hat=0.95)
    assert abs(leg['p_comb'] - leg['p_hat']) == 0
    assert 'recomputed 0.720000' in pool.p_comb_defect(leg, maps)
    # source contradicting the maps loaded now fails; a source the recompute cannot model is counted, not passed
    leg.update(p_comb=0.72, p_hat=0.72, p_hat_source='devig')
    assert 'imply' in pool.p_comb_defect(leg, maps)
    leg.update(p_hat_source='something_else')
    assert pool.p_comb_defect(leg, maps) == 'unchecked'
    # identity family (btts) is checked against p_mkt itself
    b = {'family': 'btts', 'p_mkt': 0.55, 'odds': 1.8}
    pool.set_probs(b, 0.55, 'identity_family')
    assert pool.p_comb_defect(b, maps) is None
    b['p_comb'] = 0.6
    assert pool.p_comb_defect(b, maps)


def test_price_event_v6_drops_a_leg_whose_p_comb_fails_the_recompute(monkeypatch):
    from tools import hfpts_pool_v6 as pool
    from collections import Counter
    good = {'key': 'a', 'family': 'btts', 'p_mkt': 0.5, 'odds': 2.0}
    pool.set_probs(good, 0.5, 'identity_family')
    bad = {'key': 'b', 'family': 'btts', 'p_mkt': 0.5, 'odds': 2.0}
    pool.set_probs(bad, 0.5, 'identity_family')
    bad.update(p_comb=0.9, p_hat=0.9)
    odd = {'key': 'c', 'family': 'btts', 'p_mkt': 0.5, 'odds': 2.0}
    pool.set_probs(odd, 0.5, 'weird')
    monkeypatch.setattr(pool, 'pool_event_v6', lambda *a, **k: ([good, bad, odd], [], Counter()))
    exc = Counter()
    out = pool.price_event_v6({}, routing=False, excluded=exc)
    assert [x['key'] for x in out] == ['a', 'c'] and exc['p_comb_mismatch'] == 1 and exc['p_comb_unchecked'] == 1
    assert out[0]['p_comb_check'] == 'ok' and out[1]['p_comb_check'] == 'unchecked'
