"""2026-11-09 isolated-run fixes in tools/hfpts_selection_engine.py: web evidence call site + web_stats (1), Sonnet review of the
Lower confidence legs (2), LOWCONF swap targets (3), adjudication retry (4), bookable closest candidate (5), unread leg re-ask and
a plain 'partial' reason (6), p_mm / ev_mm never null (7). Offline: every Sonnet call is an injected fake, the web module is a fake.

Run: python -m pytest tools/test_hfpts_fix1109.py -q
"""
import json
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_selection_engine as H  # noqa: E402
from tools.test_hfpts_selection_engine import (NOW, NOWT, _clean_state, _mk, _picks_of, _verifier_fixture,  # noqa: E402,F401
                                               make_event, patrow, synthetic_snapshot, write_snap)


@pytest.fixture(autouse=True)
def _env(monkeypatch, _clean_state):
    """Production configuration (enrichment, allow-list, edge ceiling on), verifier flags at their defaults."""
    import os
    for k in list(os.environ):
        if k.startswith(('ORACLE_VERIFIER', 'ANTHROPIC_API_KEY', 'CLAUDE_API_KEY')):
            monkeypatch.delenv(k, raising=False)
    for k in ('HFPTS_ENRICH', 'HFPTS_ALLOWLIST', 'HFPTS_EDGE_CEIL', 'HFPTS_CLOSEST_BOOKABLE', 'HFPTS_COVERAGE_FLOOR'):
        monkeypatch.delenv(k, raising=False)
    saved = dict(H.ENRICH_STATE)
    H.ENRICH_STATE.update(now=NOWT, slate_mu={}, gmu=None, lake={}, news={})
    yield
    H.ENRICH_STATE.clear(); H.ENRICH_STATE.update(saved)


@pytest.fixture
def old_floor(monkeypatch):
    """The Lower confidence slate below was tuned on the 1.25 floor: at the 1.16 floor (owner 2026-11-09, HFPTS_MIN_ODDS) its last
    fixture keeps a main-slip Double Chance 12 @1.22 and the LOWCONF code is empty, so these tests pin the old floor."""
    monkeypatch.setitem(H.CFG, 'min_odds', 1.25)


def _lowconf_snap():
    """The coverage-floor slate (tools/test_hfpts_coverage_floor.py): half the fixtures a little shorter, so they lose their
    main-slip pick and land in the Lower confidence code."""
    snap = synthetic_snapshot(8)
    for e in snap['events'][:4]:
        for m in e['odds']['allMarkets']:
            for o in m['outcomes']:
                o['odds'] = f"{max(1.01, float(o['odds']) * 0.94):.2f}"
    return snap


def _is_adj(prompt):
    return 'FIXTURE ADJUDICATION' in prompt


def _lowconf_packets(pk):
    return {pid: p for pid, p in pk.items() if (p.get('leg') or {}).get('slip') == 'LOWCONF'}


def _keep_all(pk):
    return json.dumps({'verdicts': [{'pickId': pid, 'verdict': 'KEEP', 'evidence': [], 'note': 'ok'} for pid in pk]})


def _run(tmp_path, fake, snap=None, name='o'):
    p = write_snap(tmp_path / f'{name}.json.gz', snap or _lowconf_snap())
    return H.run_pipeline('2026-10-28', None, [p], NOW, tmp_path / name, 'on', call_fn=fake)


def _lids(legs):
    return [f"{l['eventId']}|{l['type_key']}" for l in legs]


# =====================================================================  2. Lower confidence legs are reviewed
@pytest.mark.usefixtures('old_floor')
def test_lowconf_keep_all_matches_the_unreviewed_code_and_every_leg_is_read(tmp_path, monkeypatch):
    monkeypatch.setenv('ORACLE_VERIFIER_LOWCONF', 'off')
    _s, _sl, base = _run(tmp_path, lambda p, t: json.dumps({'adds': []}) if _is_adj(p) else _keep_all(_picks_of(p)), name='off')
    assert base['slips']['LOWCONF'], 'the slate should hold Lower confidence legs'
    assert base['analyst']['lowconf_unreviewed'] == len(base['slips']['LOWCONF']) and 'lowconf' not in base['analyst']
    monkeypatch.delenv('ORACLE_VERIFIER_LOWCONF')
    seen, prompts = {}, []

    def fake(prompt, timeout):
        if _is_adj(prompt):
            return json.dumps({'adds': [], 'remove_fixtures': []})
        pk = _picks_of(prompt)
        low = _lowconf_packets(pk)
        if low:
            prompts.append(prompt)
        seen.update(low)
        return _keep_all(pk)
    _s, slate, method = _run(tmp_path, fake, name='on')
    a = method['analyst']
    assert _lids(method['slips']['LOWCONF']) == _lids(base['slips']['LOWCONF'])          # KEEP changes nothing
    assert set(seen) == set(_lids(base['slips']['LOWCONF']))
    assert all('17. LOWER CONFIDENCE' in p for p in prompts)
    assert all(a_['lowconf_ok'] for p in seen.values() for a_ in p['alternatives'])
    assert all(p['deterministic']['verdict'] == 'KEEP' and p['deterministic']['note'].startswith('lower confidence leg')
               for p in seen.values())
    assert a['lowconf_unreviewed'] == 0 and a['lowconf']['reviewed'] == a['lowconf']['shortlisted'] == len(seen)
    for lid in _lids(method['slips']['LOWCONF']):
        assert a['verdicts'][lid]['source'] == 'llm' and a['verdicts'][lid]['verdict'] == 'KEEP'
    recs = {r['eventId']: r for r in method['records']}
    assert all(recs[l['eventId']]['status'] == 'NO_BET' for l in method['slips']['LOWCONF'])    # never a PICK
    assert a['status'] == 'on' and H.validate_slate(slate) == []


@pytest.mark.usefixtures('old_floor')
def test_lowconf_remove_swaps_or_drops_and_refills_and_every_shipped_leg_is_read(tmp_path):
    hit = set()                     # Sonnet REMOVEs the first Lower confidence leg it sees of each fixture, KEEPs the rest

    def fake(prompt, timeout):
        if _is_adj(prompt):
            return json.dumps({'adds': [], 'remove_fixtures': []})
        pk = _picks_of(prompt)
        out = []
        for pid, p in pk.items():
            rm = (p.get('leg') or {}).get('slip') == 'LOWCONF' and pid.split('|')[0] not in hit
            if rm:
                hit.add(pid.split('|')[0])
            out.append({'pickId': pid, 'verdict': 'REMOVE' if rm else 'KEEP', 'evidence': ['model.sd'] if rm else [], 'note': 'n'})
        return json.dumps({'verdicts': out})
    _s, slate, method = _run(tmp_path, fake)
    a, lc = method['analyst'], method['slips']['LOWCONF']
    info = a['lowconf']
    assert info['shortlisted'] > 0 and info['swaps'] + info['removed'] > 0 and info['passes'] >= 2
    shipped = _lids(lc)
    assert len({l['eventId'] for l in lc}) == len(lc)                                     # still one leg per fixture
    for lid in shipped:                                                                   # nothing shipped on a REMOVE / MODIFY
        assert a['verdicts'].get(lid, {}).get('verdict', 'KEEP') == 'KEEP'
    rejected = {l for l, v in a['verdicts'].items() if v['verdict'] in ('REMOVE', 'MODIFY')}
    assert rejected and not (rejected & set(shipped))
    assert all(f'{l}' in a['verdicts'] for l in rejected)                                  # the LOWCONF verdicts are stored
    assert a['lowconf_unreviewed'] == len(info['unreviewed']) == sum(1 for l in shipped if a['verdicts'].get(l, {}).get('source') != 'llm')
    recs = {r['eventId']: r for r in method['records']}
    assert all(recs[l['eventId']]['status'] == 'NO_BET' for l in lc)
    assert H.validate_slate(slate) == []


def test_lowconf_off_sends_no_lowconf_packet(tmp_path, monkeypatch):
    monkeypatch.setenv('ORACLE_VERIFIER_LOWCONF', 'off')
    seen = []

    def fake(prompt, timeout):
        if _is_adj(prompt):
            return json.dumps({'adds': []})
        pk = _picks_of(prompt)
        seen.extend(_lowconf_packets(pk))
        return _keep_all(pk)
    _s, _sl, method = _run(tmp_path, fake)
    assert seen == [] and method['analyst']['lowconf_unreviewed'] == len(method['slips']['LOWCONF'])


# =====================================================================  3. LOWCONF swap target
def _pk(slip=None, alts=()):
    pk = {'leg': {'legId': 'e1|X', 'eventId': 'e1', 'type_key': 'X', 'odds': 1.5, **({'slip': slip} if slip else {})},
          'model': {'p_comb': 0.6, 'sd': 0.05}, 'alternatives': list(alts), 'deterministic': {'verdict': 'KEEP', 'note': 'x'}}
    return pk


def test_lowconf_remove_swaps_to_best_lowconf_alt_but_main_slips_keep_the_gated_rule(monkeypatch):
    alts = [{'type_key': 'a0', 'key': 'k0', 'gated': False, 'lowconf_ok': True},
            {'type_key': 'a1', 'key': 'k1', 'gated': False, 'lowconf_ok': True}]
    raw = {'verdict': 'REMOVE', 'evidence': ['model.sd'], 'note': 'n'}
    v = H.validate_verdict(raw, _pk('LOWCONF', alts))
    assert v['verdict'] == 'MODIFY' and v['to'] == 'a0' and v['note'].startswith('swap, not a removal')
    assert H.validate_verdict(raw, _pk(None, alts))['verdict'] == 'REMOVE'                # main slip: no gated alt -> REMOVE
    m = H.validate_verdict({'verdict': 'MODIFY', 'to': 'a1', 'evidence': ['model.sd']}, _pk('LOWCONF', alts))
    assert m['to'] == 'a1'                                                                 # never retargeted to a gated market
    assert H.validate_verdict(raw, _pk('LOWCONF', []))['verdict'] == 'REMOVE'              # nothing safe: dropped + refilled
    monkeypatch.setenv('ORACLE_VERIFIER_SWAP_ONLY', 'off')
    assert H.validate_verdict(raw, _pk('LOWCONF', alts))['verdict'] == 'REMOVE'


def test_lowconf_alternatives_rank_by_ev_mm_then_ev():
    r = patrow('e1', key='18|O|2.5', odds=1.6)
    x1, x2, x3 = (dict(patrow('e1', key=k, odds=o), ev=ev) for k, o, ev in
                  (('18|O|1.5', 1.3, 0.05), ('18|O|2', 1.45, -0.01), ('29|Yes', 1.7, 0.02)))
    alts = H.lowconf_alternatives(r, [r, x1, x2, x3], lambda x: True, 1.25, 2.5)
    assert [a['key'] for a in alts] == ['18|O|1.5', '29|Yes', '18|O|2'] and all(a['lowconf_ok'] for a in alts)
    v5 = types.SimpleNamespace(mm=object(), alt=lambda eid, key, odds: {'p_mm': 0.6, 'ev_mm': {'18|O|2': 0.04}.get(key, -0.02)})
    alts = H.lowconf_alternatives(r, [r, x1, x2, x3], lambda x: x['key'] != '29|Yes', 1.25, 2.5, v5=v5)
    assert [a['key'] for a in alts] == ['18|O|2', '18|O|1.5'] and alts[0]['ev_mm'] == 0.04


# =====================================================================  4. adjudication retry
@pytest.mark.parametrize('first,flag,calls', [(None, None, 2), ('not json', None, 2), (None, 'off', 1), ('{"adds": []}', None, 1)])
def test_adjudication_retries_once_on_no_reply_or_junk(tmp_path, monkeypatch, first, flag, calls):
    if flag:
        monkeypatch.setenv('ORACLE_VERIFIER_ADD_RETRY', flag)
    n = {'adj': 0}

    def fake(prompt, timeout):
        if _is_adj(prompt):
            n['adj'] += 1
            return first if n['adj'] == 1 else json.dumps({'adds': [], 'remove_fixtures': []})
        return _keep_all(_picks_of(prompt))
    _s, slate, method = _run(tmp_path, fake, snap=synthetic_snapshot(6))
    assert n['adj'] == calls and method['analyst']['adjudication'].get('attempts', 1) == calls
    if calls == 1 and first is None:
        assert any('returned no reply' in w for w in slate['engineMeta']['warnings'])
    else:
        assert not any('adjudication' in w for w in slate['engineMeta']['warnings'])


# =====================================================================  5. closest candidate is bookable
def _syn_dc_event():
    """SE Palmeiras v Santos (11-09): only 1X2 and an Over 1.5 at 1.10 priced; the in-band markets are Double Chance
    derived from 1X2 (synthetic, not bookable)."""
    e = make_event('sr:match:777', 'Palm FC', 'Sant FC', '2026-10-28T20:00:00Z', 3)
    e['odds']['allMarkets'] = [_mk('1', '1X2', [('Home', 1.80), ('Draw', 3.60), ('Away', 4.20)]),
                               _mk('18', 'Over/Under', [('Over 1.5', 1.10), ('Under 1.5', 6.50)], 'total=1.5')]
    return e


def test_floor_candidate_prefers_a_bookable_market(monkeypatch):
    monkeypatch.setenv('HFPTS_FAV_MARKETS', 'off')      # the 11-09 situation: 1X2 Home was not on the allow-list yet
    c = H.build_ctx(_syn_dc_event())
    rows = H.price_fixture(c, 1.0, 99.0)
    for r in rows:
        r['score_cand'], r['score_acca'] = H.score(r, 'candidates'), H.score(r, 'acca')
    best, st = H.floor_candidate(rows, H.load_slip_params(), c)
    assert H.bookable(best) and best['key'] == '18|O|1.5'
    assert 'bookable' not in H.floor_record(best, st)
    monkeypatch.setenv('HFPTS_CLOSEST_BOOKABLE', 'off')
    best, st = H.floor_candidate(rows, H.load_slip_params(), c)
    assert best['synthetic'] and 'bookable' not in H.floor_record(best, st)     # review P2-1: off = the old record, no new key
    monkeypatch.delenv('HFPTS_CLOSEST_BOOKABLE')
    assert H.floor_record(best, st)['bookable'] is False                            # on: an unbookable record says so


def test_pipeline_closest_candidate_is_bookable_when_one_exists(tmp_path, monkeypatch):
    monkeypatch.setenv('HFPTS_FAV_MARKETS', 'off')      # the 11-09 situation: 1X2 Home was not on the allow-list yet
    snap = synthetic_snapshot(3, extra=[_syn_dc_event()])
    p = write_snap(tmp_path / 's.json.gz', snap)
    _s, slate, method = H.run_pipeline('2026-10-28', None, [p], NOW, tmp_path / 'o', 'off')
    cc = next(r for r in method['records'] if r['eventId'] == 'sr:match:777')['no_bet']['closest_candidate']
    assert cc['type_key'] == 'Over/Under Over 1.5' and 'SYNTHETIC_PRICE' not in cc['why_rejected'] and 'bookable' not in cc
    monkeypatch.setenv('HFPTS_CLOSEST_BOOKABLE', 'off')
    _s, slate, method = H.run_pipeline('2026-10-28', None, [p], NOW, tmp_path / 'o2', 'off')
    cc = next(r for r in method['records'] if r['eventId'] == 'sr:match:777')['no_bet']['closest_candidate']
    assert 'derived from 1X2' in cc['type_key'] and 'bookable' not in cc           # review P2-1: off = the old record
    assert H.validate_slate(slate) == []


# =====================================================================  6. unread leg re-ask + plain 'partial' reason
def _skipper(target, skips):
    """Sonnet reply that leaves out one leg (``target['lid']``, the first leg it is ever sent) the first ``skips`` times."""
    def fake(prompt, timeout):
        if _is_adj(prompt):
            return json.dumps({'adds': [], 'remove_fixtures': []})
        pk = _picks_of(prompt)
        if target['lid'] is None:
            target['lid'] = next(iter(pk))
        out = [{'pickId': pid, 'verdict': 'KEEP', 'evidence': [], 'note': 'ok'} for pid in pk
               if not (pid == target['lid'] and target['n'] < skips)]
        if target['lid'] in pk:
            target['n'] += 1
        return json.dumps({'verdicts': out})
    return fake


def test_a_leg_left_unread_by_a_partial_reply_is_asked_again(tmp_path):
    """11-09 live board: '75661176|Away Team Or Over 2.5 Yes' got no usable verdict in a batch reply (twice), the batch kept
    its other verdicts (failed_batches 0) and no later pass re-read the leg: status partial, reason None."""
    target = {'lid': None, 'n': 0}
    _s, slate, method = _run(tmp_path, _skipper(target, 2), snap=synthetic_snapshot(4))
    a = method['analyst']
    assert target['n'] == 3                                    # call + retry in pass 1, then one re-ask
    assert a['verdicts'][target['lid']]['source'] == 'llm' and a['unreviewed'] == [] and a['status'] == 'on'
    assert a['reviewed'] == a['shortlisted']
    assert not any(w.startswith('analyst partial:') for w in slate['engineMeta']['warnings'])


def test_partial_always_carries_a_plain_reason(tmp_path, monkeypatch):
    monkeypatch.setenv('ORACLE_VERIFIER_REASK', 'off')
    target = {'lid': None, 'n': 0}
    _s, slate, method = _run(tmp_path, _skipper(target, 99), snap=synthetic_snapshot(4))
    a = method['analyst']
    assert target['n'] == 2 and a['unreviewed'] == [target['lid']]
    if a['status'] == 'partial':
        assert a['reason'] and 'no usable verdict' in a['reason']
    ctx_by, rows_by, legs = _verifier_fixture()
    target = {'lid': None, 'n': 0}
    _f, block, warns, _d = H.run_verifier(legs[:3], ctx_by, rows_by, 'on', tmp_path / 'rv', call_fn=_skipper(target, 99))
    assert block['status'] == 'partial' and block['failed_batches'] == 0
    assert block['reason'] and 'no usable verdict for 1 of' in block['reason'] and block['reason'] in warns[0]


# =====================================================================  1 + 7. web evidence call, web_stats, p_mm never null
def _fake_web(calls, with_stats=True):
    def gather(fx, *, date, now_utc, max_fixtures=60, per_fixture_timeout_s=45.0, total_budget_s=120.0, **kw):
        if not with_stats and 'stats' in kw:
            raise TypeError("gather() got an unexpected keyword argument 'stats'")
        calls.append({'fx': [f['eventId'] for f in fx], 'timeout': per_fixture_timeout_s, 'budget': total_budget_s})
        if isinstance(kw.get('stats'), dict):
            kw['stats'].update({'cached': 0, 'ok': len(fx), 'empty': 0, 'timeout': 0, 'error': 0, 'skipped_budget': 0,
                                'skipped_max': 0, 'elapsed_s': 1.5})
        return {f['eventId']: {'confirmed': {}, 'unconfirmed': {'note': {'value': 'x'}}, 'sources': [], 'as_of': NOW} for f in fx}
    return types.SimpleNamespace(gather=gather)


@pytest.mark.usefixtures('old_floor')
@pytest.mark.parametrize('with_stats', [True, False])
def test_web_gather_call_site_budget_timeout_stats_and_lowconf_extend(tmp_path, monkeypatch, with_stats):
    monkeypatch.setenv('ORACLE_VERIFIER_LIVE', 'off')
    calls, real = [], H._tool_mod
    monkeypatch.setattr(H, '_tool_mod', lambda name: _fake_web(calls, with_stats) if name == 'verifier_web_evidence' else real(name))

    def fake(prompt, timeout):
        if _is_adj(prompt):
            return json.dumps({'adds': [], 'remove_fixtures': []})
        return _keep_all(_picks_of(prompt))
    monkeypatch.setattr(H, 'default_call_fn', fake)            # call_fn=None: the real gather path runs, Sonnet stays a fake
    p = write_snap(tmp_path / 's.json.gz', _lowconf_snap())
    _s, slate, method = H.run_pipeline('2026-10-28', None, [p], NOW, tmp_path / 'o', 'on')
    assert len(calls) == 2                                     # the shortlist, then the Lower confidence fixtures
    assert all(c['timeout'] == 45 for c in calls) and calls[0]['budget'] == max(120, 12 * len(calls[0]['fx']))
    assert not (set(calls[0]['fx']) & set(calls[1]['fx']))
    assert set(calls[1]['fx']) <= {l['eventId'] for l in method['slips']['LOWCONF']}
    a = method['analyst']
    if with_stats:
        assert a['web_stats']['ok'] == sum(len(c['fx']) for c in calls) and a['web_stats']['elapsed_s'] == 3.0
    else:
        assert 'web_stats' not in a
    st = json.loads((tmp_path / 'o' / 'analyst_cache' / H.V5_STATE_FILE).read_text(encoding='utf-8'))
    assert set(st['web_tried']) == {e for c in calls for e in c['fx']} and ('web_stats' in st)
    monkeypatch.setenv('ORACLE_VERIFIER_WEB_BUDGET_CAP_S', '100')
    v5 = H.V5Inputs({}, NOWT, '2026-10-28', 'on', tmp_path / 'cap')
    legs = [dict(patrow(f'w{i}'), ko='2026-10-28T20:00:00Z') for i in range(20)]
    calls.clear()
    v5.gather(legs, 1.25, 2.5)
    assert calls[0]['budget'] == 100                           # 12 x 20 = 240, capped at ORACLE_VERIFIER_WEB_BUDGET_CAP_S


@pytest.mark.usefixtures('old_floor')
def test_slip_legs_and_closest_candidates_carry_p_mm_and_never_null(tmp_path):
    _s, slate, method = _run(tmp_path, lambda p, t: json.dumps({'adds': []}) if _is_adj(p) else _keep_all(_picks_of(p)))
    lc = method['slips']['LOWCONF']
    assert lc and any('p_mm' in l['sfpt'] for l in lc)
    for k, legs in method['slips'].items():
        for l in legs:
            assert all(l['sfpt'].get(f) is not None for f in ('p_mm', 'ev_mm', 'mm_fit_rmse') if f in l['sfpt'])
    ccs = [r['no_bet']['closest_candidate'] for r in method['records'] if (r.get('no_bet') or {}).get('closest_candidate')]
    assert ccs and any('p_mm' in c and 'ev_mm' in c for c in ccs)
    assert all(c.get(f) is not None for c in ccs for f in ('p_mm', 'ev_mm') if f in c)
    r = dict(patrow('e1'), _mm={'p_mm': 0.6, 'ev_mm': None, 'fit_rmse': 0.01})
    s = H.sfpt_obj(r)
    assert s['p_mm'] == 0.6 and 'ev_mm' not in s and s['mm_fit_rmse'] == 0.01
