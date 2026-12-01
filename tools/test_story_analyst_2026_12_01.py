"""Owner 2026-12-01: the second-engine verifier (the Sonnet review, hfpts_selection_engine.run_verifier) runs on the
story-mode board. Every model call is a fake (call_fn) - no CLI, no API, no network.

Run: python -m pytest tools/test_story_analyst_2026_12_01.py -q -p no:cacheprovider
"""
import json
import re
from pathlib import Path

import pytest

from tools import hfpts_engine_v6 as E
from tools import hfpts_selection_engine as H
from tools import test_hfpts_stats_engine as T
from tools.test_hfpts_stats_engine import _env  # noqa: F401  (autouse: v6 on, no machine state, flags stub)

ROOT = Path(__file__).resolve().parents[1]
_MARK = '\n\nPICKS\n'


def _picks(prompt):
    return json.loads(prompt[prompt.rfind(_MARK) + len(_MARK):])


def _keep_all(prompt):
    return json.dumps({'verdicts': [{'pickId': k, 'verdict': 'KEEP', 'reason': None, 'evidence': [], 'note': 'fine'}
                                    for k in _picks(prompt)]})


@pytest.fixture(autouse=True)
def _no_real_model(monkeypatch):
    """Belt and braces: the real transports raise, so a missed call_fn can never reach the CLI or the API."""
    def boom(*a, **k):
        raise AssertionError('real model call attempted')
    monkeypatch.setattr(H, 'call_claude_cli', boom)
    monkeypatch.setattr(H, 'call_anthropic_sdk', boom)
    monkeypatch.delenv('ORACLE_ANALYST', raising=False)
    monkeypatch.delenv('ORACLE_STORY_MARKET', raising=False)


def _run(tmp_path, mode, call_fn, name='out'):
    return E.run_pipeline_v6(T.DATE, None, [T.SNAP], T.NOW, tmp_path / name, mode, call_fn=call_fn,
                             slip_params_path=T._params(tmp_path), fd_path=T._features(tmp_path)[0],
                             maps_path=str(tmp_path / 'no_maps.json'), cs_path=str(tmp_path / 'no_cs.json'))


def test_story_verifier_on_with_a_fake_pass(tmp_path):
    seen = []

    def fake(prompt, timeout):
        seen.append(prompt)
        return _keep_all(prompt)
    _, slate, m = _run(tmp_path, 'on', fake)
    a = m['analyst']
    assert slate['engineMeta']['analystStatus'] == 'on' == a['status']
    assert a['shortlisted'] > 0 and a['reviewed'] == a['shortlisted'] and slate['engineMeta']['analystUnreviewed'] == 0
    assert seen and all('19. STORY LEGS' in p for p in seen)
    # every booked story leg was sent, and every board row carries its (advisory) verdict
    booked = {H.leg_id(l) for k in m['slip_order'] for l in m['slips'][k]}
    assert booked <= set(a['verdicts'])
    assert slate['top39'] and all(r['analystVerdict']['action'] == 'KEEP' for r in slate['top39'])
    assert all(l['analyst'].get('verdict') == 'KEEP' for l in m['slips']['STATS_BEST'])
    assert not H.validate_slate(slate)


def test_story_verifier_timeout_degrades_to_unavailable_and_keeps_the_board(tmp_path):
    _, off_slate, _ = _run(tmp_path, 'off', None, 'off')
    calls = []

    def timeout(prompt, t):
        calls.append(t)
        raise TimeoutError('claude CLI timed out after 150s')
    _, slate, m = _run(tmp_path, 'on', timeout, 'on')
    assert calls
    assert slate['engineMeta']['analystStatus'] == 'unavailable' == m['analyst']['status']
    assert 'TimeoutError' in (m['analyst']['reason'] or '')
    assert any(w.startswith('analyst unavailable') for w in slate['engineMeta']['warnings'])
    assert [r['pickId'] for r in slate['top39']] == [r['pickId'] for r in off_slate['top39']]   # the board ships as built


def test_story_verifier_crash_degrades_to_unavailable(tmp_path, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError('verifier exploded')
    monkeypatch.setattr(H, 'run_verifier', broken)
    _, slate, m = _run(tmp_path, 'on', lambda p, t: _keep_all(p))
    assert slate['engineMeta']['analystStatus'] == 'unavailable'
    assert 'verifier exploded' in m['analyst']['reason'] and slate['top39']
    assert slate['engineMeta']['analystUnreviewed'] == m['analyst']['shortlisted'] > 0


def test_oracle_analyst_off_switches_it_off(tmp_path, monkeypatch):
    monkeypatch.setenv('ORACLE_ANALYST', 'off')
    calls = []
    _, slate, m = _run(tmp_path, 'on', lambda p, t: calls.append(p) or _keep_all(p))
    assert calls == [] and slate['engineMeta']['analystStatus'] == 'off' == m['analyst']['status']
    assert all('analystVerdict' not in r for r in slate['top39'])


def test_default_mode_is_on():
    import inspect
    assert inspect.signature(E.run_pipeline_v6).parameters['analyst_mode'].default == 'on'
    assert E.analyst_mode_of('on') == 'on' and E.analyst_mode_of('replay') == 'replay' and E.analyst_mode_of('x') == 'off'


def test_verifier_sees_pivot_from_and_p_fair_ev_of_a_pivoted_pick(tmp_path, monkeypatch):
    got = {}
    real = H.run_verifier

    def capture(legs, ctx, rows, *a, **k):
        got.update(legs=legs, ctx=ctx)
        return real(legs, ctx, rows, *a, **k)
    monkeypatch.setattr(H, 'run_verifier', capture)
    _run(tmp_path, 'on', lambda p, t: _keep_all(p))
    story = next(r for r in got['legs'] if r.get('story_name') and r.get('p_fair') is not None)
    pivoted = dict(story, pivot_from='Over/Under Under 2.5', story_name='HOME_AH',
                   chosen_by='story-market: HOME_AH - pivot from Over/Under Under 2.5 - data backs the home side')
    det = H.det_verdict(pivoted, [pivoted], 1.0, 99.0)
    assert det['verdict'] == 'KEEP' and not det['hard']          # a v6 leg never gets an SFPT hard rule verdict
    pk = H.build_packet(pivoted, got['ctx'][pivoted['eventId']], [], det)
    s = pk['story']
    assert s['pivot_from'] == 'Over/Under Under 2.5' and s['story_name'] == 'HOME_AH'
    assert s['p_fair'] == pivoted['p_fair'] and s['ev'] == pivoted['ev'] and s['delta_p'] == pivoted['delta_p']
    assert s['p_stats'] == pivoted['p_stats'] and 'data_tier' in s and 'played_min' in s
    prompt = H.build_prompt({H.leg_id(pivoted): pk})
    assert 'story.pivot_from' in prompt and '"pivot_from": "Over/Under Under 2.5"' in prompt
    # a MODIFY / REMOVE citing a story key is real evidence; the bare block name is not
    v = H.validate_verdict({'verdict': 'REMOVE', 'evidence': ['story.p_fair'], 'note': 'x'}, pk)
    assert v['verdict'] == 'REMOVE'
    assert H.validate_verdict({'verdict': 'REMOVE', 'evidence': ['story'], 'note': 'x'}, pk).get('coerced')


def test_story_leg_fav_as_bare_side_string_gets_favourite_alternatives(monkeypatch):
    """Live 2026-12-01 06:00 crash: story legs carry fav = 'home' / 'away' (hfpts_pool_v6.fav_side), legacy rows carry
    {'side': .., 'p': ..}. With the underdog guard on (HFPTS_ENRICH on, as live) alternatives_of indexed fav['side']."""
    monkeypatch.setenv('HFPTS_ENRICH', 'on')
    assert H.ud_guard_on()
    base = {'eventId': 'sr:match:1', 'push': 0.0, 'p_win': 0.6, 'p_comb': 0.6, 'p_stats': 0.62, 'p_mkt': 0.58, 'ev': 0.02,
            'fam': 'x', 'selection': 'x', 'srcs': []}
    leg = dict(base, key='59|1.5|No', odds=1.6, fav='home')
    dnb = dict(base, key='11|home', odds=1.5)
    monkeypatch.setattr(H, 'pattern_modify', lambda r: None)
    # the DNB fails the relaxed list gate, so only the favourite-side path (which reads fav) can offer it
    monkeypatch.setattr(H, 'passes', lambda x, lo, hi, relaxed=False: x is dnb and not relaxed)
    monkeypatch.setattr(H, 'market_names', lambda x: ('c', 's', x['key']))
    monkeypatch.setattr(H, 'score', lambda x, k: 0.0)
    for fav in ('home', {'side': 'home', 'p': 0.55}):            # the story shape and the legacy shape
        alts = H.alternatives_of(dict(leg, fav=fav), [leg, dnb], 1.25, 2.5)
        assert [a['key'] for a in alts] == ['11|home']


def test_story_verifier_on_with_the_underdog_guard_on(tmp_path, monkeypatch):
    """The same live shape end to end: enrichment on (the underdog guard reads fav) and every story leg is reviewed."""
    monkeypatch.setenv('HFPTS_ENRICH', 'on')
    _, slate, m = _run(tmp_path, 'on', lambda p, t: _keep_all(p))
    a = m['analyst']
    assert slate['engineMeta']['analystStatus'] == 'on' == a['status'], a.get('reason')
    assert a['shortlisted'] > 0 and a['reviewed'] == a['shortlisted']


def test_legacy_packets_and_prompt_unchanged():
    leg = {'p_comb': 0.6, 'srcs': []}
    assert H.story_packet_block(leg) == {}
    assert '19. STORY LEGS' not in H.build_prompt({'a|b': {'leg': {'legId': 'a|b'}}})


def _ts_set(src, name):
    body = re.search(rf'export const {name}: ReadonlySet<string> = new Set\(\[(.*?)\]\);', src, re.S).group(1)
    return set(re.findall(r'"([^"]+)"', body)), re.findall(r'\.\.\.(\w+)', body)


def test_vote_name_whitelist_accepts_every_name_the_story_path_can_emit(tmp_path):
    """The 2026-10-18 outage: a Python vote name the TS harness whitelist lacked withheld the board. Every block name
    src_block can produce, and every tally block on a story-mode slate row, must be in PYTHON_TALLY_BLOCKS."""
    src = (ROOT / 'packages' / 'runtime' / 'src' / 'validationHarness.ts').read_text(encoding='utf-8')

    def expand(name):
        names, spreads = _ts_set(src, name)
        for s in spreads:
            names |= expand(s)
        return names
    allowed = expand('PYTHON_TALLY_BLOCKS')
    emitted = {H.src_block({'name': n, **extra}, xr) for n, extra, xr in (
        ('home last games', {}, None), ('form-goals model', {}, None), ('H2H', {}, None), ('xG model', {}, True),
        ('xG model', {}, None), ('venue-split model', {}, None), ('league corner avg', {}, None), ('league goals', {}, None),
        ('team corner rate', {}, None), ('season model', {}, None), ('E:x', {'enrich': True}, None),
        ('E:x', {'enrich': True, 'block': 'SeasonVenue'}, None))}
    assert emitted <= allowed, emitted - allowed
    _, slate, _ = _run(tmp_path, 'on', lambda p, t: _keep_all(p))
    rows = slate['top39']
    assert rows and {b['block'] for r in rows for b in r['tally']['blocks']} <= allowed
