"""[v6 phase 1] Slip-key grammar and layout marker in tools/hfpts_selection_engine.py (no network, no Claude).

core-v1 (the rollback layout; the contract runs ladder-v1 since 2026-11-15) must write exactly today's slips / slips_meta plus the new fields; a ladder-v1 parameter set
(passed in the test, never written to the contract) yields <KIND>_TOP3/5/10/20 rungs that are rank-order prefixes.

Run: python -m pytest tools/test_hfpts_slip_layout.py -q
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_selection_engine as H  # noqa: E402
from tools.test_hfpts_selection_engine import NOW, core_v1_params_path, synthetic_snapshot, write_snap  # noqa: E402

CONTRACT = Path(__file__).resolve().parents[1] / 'contract' / 'method_params.json'
LADDER = [('TOP3', {'first': 3}), ('TOP5', {'first': 5}), ('TOP10', {'first': 10}), ('TOP20', {'first': 20})]


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    saved = dict(H.FIXES)
    monkeypatch.setenv('HFPTS_ENRICH', 'off')
    monkeypatch.setenv('HFPTS_ALLOWLIST', 'off')
    monkeypatch.setenv('HFPTS_EDGE_CEIL', 'off')
    yield
    H.FIXES.clear(); H.FIXES.update(saved)


def _contract_slips():
    return json.loads(CONTRACT.read_text(encoding='utf-8'))['slips']


def test_contract_layout_and_delivery_order():
    sl = _contract_slips()
    assert sl['layout'] == 'stats-v1'                           # live since 2026-11-22 (owner); evidence-v1 / ladder-v1 / core-v1 stay the rollbacks
    assert sl['derived']['core-v1'] == {'default': {'CORE': {'rule': 'core_of'}}}
    assert H.DELIVERY_ORDER == sl['kinds'] and sorted(H.DELIVERY_ORDER) == sorted(H.SLIP_KINDS)
    P = H.load_slip_params()
    assert P['layout'] == 'stats-v1'
    P = dict(P, layout='ladder-v1')                             # the ladder rollback table still resolves every kind
    assert P['derived'] == sl['derived'] and P['extra_kinds'] == H.STATS_EXTRA_KINDS   # stats-v1 adds STATS_BEST + the story kinds
    assert all(H.derived_keys(k, P) == LADDER for k in ('TOP39', 'BTTS_GG', 'GOALS_ONLY', 'CORNERS_OVER'))
    core = dict(P, layout='core-v1')                            # the rollback table still resolves every kind to its Core
    assert all(H.derived_keys(k, core) == [('CORE', 'core_of')] for k in H.SLIP_KINDS)


def test_unknown_layout_falls_back_to_core():
    P = dict(H.load_slip_params(), layout='no-such-layout')
    assert H.derived_keys('TOP39', P) == [('CORE', 'core_of')]


def test_ladder_table_resolves_multiscore_per_kind():
    P = dict(H.load_slip_params(), layout='ladder-v1')
    assert H.derived_keys('TOP39', P) == LADDER
    assert H.derived_keys('MULTISCORE', P) == [('TOP2', {'first': 2}), ('TOP3', {'first': 3}), ('TOP5', {'first': 5})]


def test_core_v1_run_keeps_todays_keys_and_adds_only_the_new_fields(tmp_path):
    p = write_snap(tmp_path / 's.json.gz', synthetic_snapshot(14))
    _, slate, method = H.run_pipeline('2026-10-28', None, [p], NOW, tmp_path / 'o', 'off',
                                      slip_params_path=core_v1_params_path(tmp_path))      # pinned: the contract now runs ladder-v1
    today =[k for kind in H.SLIP_KINDS for k in (kind, kind + '_CORE')]
    assert sorted(method['slips']) == sorted(today) and sorted(method['slips_meta']) == sorted(today)
    assert method['slip_layout'] == 'core-v1' and method['method']['slip_layout'] == 'core-v1'
    assert method['slip_order'] == [k for kind in H.DELIVERY_ORDER for k in (kind, kind + '_CORE')]
    assert method['slip_policy']['derived'] == _contract_slips()['derived']
    for key, m in method['slips_meta'].items():
        assert 'label' in m and 'max_legs' in m and m['maths_source'] == 'engine'
        assert m['avg_return'] == (None if m['p_joint'] is None else m['p_joint'] * m['total_odds'])
        if key.endswith('_CORE'):
            base = key[:-5]
            assert m['derived_of'] == m['core_of'] == base and m['derived_rule'] == 'core_of'
            assert m['label'] == f"{method['slips_meta'][base]['label']} (Core)"
        else:
            assert 'derived_of' not in m and m['core_of'] is None
    em = slate['engineMeta']['method']
    assert em['slip_order'] == method['slip_order'] and em['slip_layout'] == 'core-v1'


def test_ladder_v1_rungs_are_rank_order_prefixes(tmp_path):
    params = json.loads(CONTRACT.read_text(encoding='utf-8'))
    params['slips']['layout'] = 'ladder-v1'                    # a test copy; the contract itself stays core-v1
    pp = tmp_path / 'method_params.json'
    pp.write_text(json.dumps(params), encoding='utf-8')
    p = write_snap(tmp_path / 's.json.gz', synthetic_snapshot(45))
    _, _, method = H.run_pipeline('2026-10-28', None, [p], NOW, tmp_path / 'o', 'off', slip_params_path=str(pp))
    slips, meta = method['slips'], method['slips_meta']
    assert len(slips['TOP39']) > 20                             # every TOP39 rung is a strict prefix on this slate
    assert method['slip_layout'] == 'ladder-v1' and not any(k.endswith('_CORE') for k in slips)
    assert method['slip_order'] == [k for kind in H.DELIVERY_ORDER for k in [kind] + [f'{kind}_{s}' for s, _ in LADDER]]
    assert set(method['slip_order']) == set(slips) == set(meta)
    for kind in H.SLIP_KINDS:
        for sfx, rule in LADDER:
            key, n = f'{kind}_{sfx}', rule['first']
            assert slips[key] == slips[kind][:n]
            m = meta[key]
            assert m['derived_of'] == kind and m['derived_rule'] == rule and m['max_legs'] == n
            assert m['label'] == f"{meta[kind]['label']} (Top {n})" and m['n_legs'] == len(slips[key])
    assert meta['TOP39_TOP3']['label'] == 'Top best 40 (Top 3)'
