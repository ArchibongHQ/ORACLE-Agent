"""Sonnet verifier v5 wiring in tools/hfpts_selection_engine.py (plan docs/plans/2026-11-08_sonnet_verifier_v5_plan.md):
evidence rules for the new packet blocks, cache-key stability, the chat-only CLI transport and its fallback order, and the
market-model / live re-check wiring through run_pipeline. Offline: an injected call_fn never triggers live or web fetching."""
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_selection_engine as H  # noqa: E402
from tools.test_hfpts_selection_engine import NOW, synthetic_snapshot, write_snap  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith(('ORACLE_VERIFIER', 'HFPTS_', 'ANTHROPIC_API_KEY', 'CLAUDE_API_KEY')):
            monkeypatch.delenv(k, raising=False)


def _picks(prompt):
    return json.loads(H.split_prompt(prompt)[1][len('PICKS\n'):])


def _packet():
    return {'leg': {'legId': 'e1|Over 1.5', 'eventId': 'e1', 'type_key': 'Over 1.5', 'odds': 1.4, 'snapshot_age_h': 1.2},
            'model': {'p_comb': 0.77, 'p_stats': 0.8, 'p_mkt': 0.71, 'sd': 0.05},
            'alternatives': [], 'deterministic': {'verdict': 'KEEP', 'note': 'x', 'flags': ['ev_mm_negative']},
            'context': {'news': {'a': 1}, 'rotation': {'b': 2}},
            'market_model': {'p_mm': 0.70, 'ev_mm': -0.02, 'fit_rmse': 0.01},
            'live': {'odds_now': 1.33, 'drift_pct': -5.0, 'fetched_at': '2026-11-08T05:00:00Z', 'minutes_to_ko': 300.0},
            'web': {'confirmed': {'last5_home': {'value': 'WWLDW', 'fetched_at': 'A'}},
                    'unconfirmed': {'injuries_home': {'value': ['X'], 'fetched_at': 'A'}, 'last5_away': {'value': 'LL', 'fetched_at': 'A'}},
                    'sources': ['u'], 'as_of': '2026-11-08T05:00:00Z'}}


@pytest.mark.parametrize('key', ['market_model.ev_mm', 'live.drift_pct', 'web.confirmed.last5_home.value'])
def test_hard_v5_evidence_licenses_a_remove(key):
    v = H.validate_verdict({'verdict': 'REMOVE', 'evidence': [key], 'note': 'n'}, _packet())
    assert v['verdict'] == 'REMOVE' and v['evidence'] == [key]


@pytest.mark.parametrize('keys', [['web.unconfirmed.injuries_home.value'], ['deterministic.flags.0'], ['web.sources.0'],
                                  ['web.unconfirmed.injuries_home', 'context.news']])
def test_soft_v5_evidence_alone_is_coerced_to_keep(keys):
    v = H.validate_verdict({'verdict': 'REMOVE', 'evidence': keys, 'note': 'n'}, _packet())
    assert v['verdict'] == 'KEEP' and v.get('coerced')


def test_two_soft_topics_remove_only_with_context_remove_flag(monkeypatch):
    raw = {'verdict': 'REMOVE', 'evidence': ['web.unconfirmed.injuries_home', 'web.unconfirmed.last5_away'], 'note': 'n'}
    assert H.validate_verdict(raw, _packet())['verdict'] == 'KEEP'
    monkeypatch.setenv('ORACLE_VERIFIER_CONTEXT_REMOVE', 'on')
    assert H.validate_verdict(raw, _packet())['verdict'] == 'REMOVE'
    assert H.validate_verdict(dict(raw, verdict='MODIFY', to='x'), _packet())['verdict'] == 'KEEP'    # never a MODIFY


def test_bare_v5_containers_are_not_evidence():
    v = H.validate_verdict({'verdict': 'REMOVE', 'evidence': ['market_model', 'live', 'web.confirmed'], 'note': 'n'}, _packet())
    assert v['verdict'] == 'KEEP' and v.get('coerced')


def test_batch_key_ignores_live_and_web_clock_fields_but_not_prices():
    a = {'p1': _packet()}
    b = {'p1': _packet()}
    b['p1']['live'].update(fetched_at='2026-11-08T09:00:00Z', minutes_to_ko=60.0)
    b['p1']['web']['as_of'] = 'later'
    b['p1']['web']['confirmed']['last5_home']['fetched_at'] = 'B'
    b['p1']['leg']['snapshot_age_h'] = 7.0
    k = lambda pk: H._batch_key(pk, 'm', H.build_prompt(pk))      # noqa: E731
    assert k(a) == k(b)
    b['p1']['live']['odds_now'] = 1.20
    assert k(a) != k(b)


def test_cli_args_chat_only():
    args = H.cli_args('claude-sonnet-5-5', Path('C:/x/sys.txt'), H.VERDICT_SCHEMA)
    assert args[:1] == ['-p'] and args[args.index('--tools') + 1] == '' and args[args.index('--max-turns') + 1] == '2'
    assert args[args.index('--system-prompt-file') + 1] == str(Path('C:/x/sys.txt'))
    assert json.loads(args[args.index('--json-schema') + 1]) == H.VERDICT_SCHEMA
    assert '--dangerously-skip-permissions' not in args and '--exclude-dynamic-system-prompt-sections' not in args
    bare = H.cli_args('m')
    assert '--exclude-dynamic-system-prompt-sections' in bare and '--json-schema' not in bare
    assert bare[bare.index('--max-turns') + 1] == '1'
    web = H.cli_args('m', None, None, web_tool=True)
    assert web[web.index('--tools') + 1] == 'WebSearch,WebFetch' and web[web.index('--max-turns') + 1] == '4'


def test_split_prompt_puts_rules_in_system_and_data_on_stdin():
    pk = {'p1': _packet()}
    system, user = H.split_prompt(H.build_prompt(pk))
    assert 'YOUR RULES' in system and '\nPICKS\n' not in system and '"leg"' not in system
    assert user.startswith('PICKS\n') and json.loads(user[6:]) == json.loads(json.dumps(pk, sort_keys=True))
    assert H.schema_for(system) is H.VERDICT_SCHEMA
    adj_sys, _ = H.split_prompt(H.build_adjudication_prompt({'candidates_to_add': [], 'on_slip': []}, 5))
    assert H.schema_for(adj_sys) is H.ADJ_SCHEMA


def test_envelope_prefers_structured_output():
    out = json.dumps({'is_error': False, 'result': 'prose', 'structured_output': {'verdicts': []}})
    assert H._envelope(out) == ('{"verdicts": []}', None)


@pytest.mark.parametrize('mode,cli_ok,expect,calls', [
    ('auto', True, 'cli', ['cli']), ('auto', False, 'sdk', ['cli', 'sdk']), (None, False, 'sdk', ['cli', 'sdk']),
    ('cli_chat', False, None, ['cli']), ('sdk', True, 'sdk', ['sdk']), ('bogus', True, 'cli', ['cli'])])
def test_transport_order(monkeypatch, mode, cli_ok, expect, calls):
    if mode:
        monkeypatch.setenv('ORACLE_VERIFIER_TRANSPORT', mode)
    seen = []
    cli = lambda p, t: (seen.append('cli'), 'cli' if cli_ok else None)[1]     # noqa: E731
    sdk = lambda p, t: (seen.append('sdk'), 'sdk')[1]                         # noqa: E731
    assert H.default_call_fn('x', 30, cli=cli, sdk=sdk) == expect and seen == calls


def test_v5_flags_thresholds():
    assert (H.CFG['mm_gap_max'], H.CFG['mm_ev_floor']) == (0.06, -0.03)        # owner-accepted 2026-11-08 after the backtest
    mm = {'gap_stats_mm': 0.07, 'fit_rmse': 0.031, 'ev_mm': -0.031}
    assert H.v5_flags({'market_model': mm}) == ['edge_unconfirmed_by_market', 'market_inconsistent', 'ev_mm_negative']
    assert 'edge_unconfirmed_by_market' not in H.v5_flags({'market_model': mm, 'web': {'confirmed': {'x': {}}}})
    assert H.v5_flags({'market_model': {'gap_stats_mm': 0.06, 'fit_rmse': 0.03, 'ev_mm': -0.03}}) == []
    assert H.v5_flags({}) == []


def test_v5_rules_switch(monkeypatch):
    assert '13. When' in H.v5_rules_text() and '12. THREE' in H.v5_rules_text()
    monkeypatch.setenv('ORACLE_VERIFIER_V5_RULES', 'off')
    assert '13. When' not in H.v5_rules_text() and '12. THREE' in H.v5_rules_text()


def test_pipeline_packets_carry_market_model_and_slips_carry_p_mm(tmp_path):
    p = write_snap(tmp_path / 's.json.gz', synthetic_snapshot(10))
    seen = []

    def fake(prompt, timeout):
        if 'FIXTURE ADJUDICATION' in prompt:
            return json.dumps({'adds': [], 'remove_fixtures': []})
        pk = _picks(prompt)
        seen.extend(pk.values())
        return json.dumps({'verdicts': [{'pickId': pid, 'verdict': 'KEEP', 'evidence': [], 'note': 'ok'} for pid in pk]})
    _, slate, method = H.run_pipeline('2026-10-28', None, [p], NOW, tmp_path / 'o', 'on', call_fn=fake)
    with_mm = [pk for pk in seen if 'market_model' in pk]
    assert with_mm, 'no packet carried a market_model block'
    mm = with_mm[0]['market_model']
    assert {'p_mm', 'ev_mm', 'fit_rmse', 'gap_stats_mm', 'source'} <= set(mm) and mm['source'] == 'snapshot'
    assert all('live' not in pk and 'web' not in pk for pk in seen)          # injected call_fn: offline
    assert any('p_mm' in a for pk in with_mm for a in pk['alternatives'])
    legs = [l for v in method['slips'].values() for l in v]
    assert any('p_mm' in l['sfpt'] for l in legs)
    assert method['audit']['n_legs_with_mm'] > 0 and isinstance(method['audit']['alert'], bool)
    a = method['analyst']
    assert a['prompt_version'] == 'sfpt-verifier-v5' and a['transport'] == {'mode': 'injected'}
    assert H.validate_slate(slate) == []


def test_live_rule_failure_is_a_hard_remove_sonnet_cannot_overturn(tmp_path, monkeypatch):
    p = write_snap(tmp_path / 's.json.gz', synthetic_snapshot(6))
    monkeypatch.setattr(H.V5Inputs, 'hard_failures', lambda self, lid, lo, hi: ['MARKET_SUSPENDED'])

    def fake(prompt, timeout):
        if 'FIXTURE ADJUDICATION' in prompt:
            return json.dumps({'adds': [], 'remove_fixtures': []})
        return json.dumps({'verdicts': [{'pickId': pid, 'verdict': 'KEEP', 'evidence': [], 'note': 'ok'} for pid in _picks(prompt)]})
    _, _, method = H.run_pipeline('2026-10-28', None, [p], NOW, tmp_path / 'o', 'on', call_fn=fake)
    a = method['analyst']
    assert a['live_hard_removes'] > 0
    vs = [v for v in a['verdicts'].values() if v['source'] == 'deterministic' and v['verdict'] == 'REMOVE']
    assert vs and all('live re-check' in v['note'] for v in vs)


def test_missing_market_model_module_degrades_to_v4(tmp_path, monkeypatch):
    p = write_snap(tmp_path / 's.json.gz', synthetic_snapshot(6))
    monkeypatch.setattr(H, '_tool_mod', lambda name: None)
    seen = []

    def fake(prompt, timeout):
        if 'FIXTURE ADJUDICATION' in prompt:
            return json.dumps({'adds': [], 'remove_fixtures': []})
        pk = _picks(prompt)
        seen.extend(pk.values())
        return json.dumps({'verdicts': [{'pickId': pid, 'verdict': 'KEEP', 'evidence': [], 'note': 'ok'} for pid in pk]})
    _, slate, method = H.run_pipeline('2026-10-28', None, [p], NOW, tmp_path / 'o', 'on', call_fn=fake)
    assert seen and all('market_model' not in pk for pk in seen)
    assert method['analyst']['status'] == 'on' and 'audit' not in method
    assert H.validate_slate(slate) == []


# ---- owner 2026-11-08: replace, never just remove (ORACLE_VERIFIER_SWAP_ONLY, default on)
def _with_alts(*gated):
    pk = _packet()
    pk['alternatives'] = [{'type_key': f'alt{i}', 'key': f'k{i}', 'gated': g} for i, g in enumerate(gated)]
    return pk


def test_remove_becomes_swap_to_first_gated_alternative():
    v = H.validate_verdict({'verdict': 'REMOVE', 'evidence': ['market_model.ev_mm'], 'note': 'n'}, _with_alts(False, True, True))
    assert v['verdict'] == 'MODIFY' and v['to'] == 'alt1' and v['note'].startswith('swap, not a removal')


def test_remove_without_gated_alternative_stays_remove(monkeypatch):
    assert H.validate_verdict({'verdict': 'REMOVE', 'evidence': ['model.sd'], 'note': 'n'}, _with_alts(False))['verdict'] == 'REMOVE'
    monkeypatch.setenv('ORACLE_VERIFIER_SWAP_ONLY', 'off')
    assert H.validate_verdict({'verdict': 'REMOVE', 'evidence': ['model.sd'], 'note': 'n'}, _with_alts(True))['verdict'] == 'REMOVE'


def test_modify_to_ungated_target_is_retargeted():
    v = H.validate_verdict({'verdict': 'MODIFY', 'to': 'alt0', 'evidence': ['model.sd'], 'note': 'n'}, _with_alts(False, True))
    assert v['verdict'] == 'MODIFY' and v['to'] == 'alt1'
    v = H.validate_verdict({'verdict': 'MODIFY', 'to': 'alt0', 'evidence': ['model.sd'], 'note': 'n'}, _with_alts(False))
    assert v['to'] == 'alt0'                       # nothing gated to retarget to: the slot is refilled from another fixture


def test_swap_only_prompt_rules(monkeypatch):
    assert '16. REPLACE, NEVER JUST REMOVE' in H.v5_rules_text()
    idx = {'candidates_to_add': [], 'on_slip': []}
    assert 'Removing a whole fixture is switched off' in H.build_adjudication_prompt(idx, 5)
    monkeypatch.setenv('ORACLE_VERIFIER_SWAP_ONLY', 'off')
    assert '16.' not in H.v5_rules_text() and 'REMOVE a whole fixture' in H.build_adjudication_prompt(idx, 5)


def test_adjudication_ignores_fixture_removals_under_swap_only(monkeypatch):
    idx = {'candidates_to_add': [], 'on_slip': [{'eventId': 'e1', 'fixture': 'A v B', 'league': 'L', 'on_slips': ['TOP39']}]}
    text = json.dumps({'adds': [], 'remove_fixtures': [{'eventId': 'e1', 'evidence': ['on_slip.0.fixture'], 'note': 'x'}]})
    assert H.parse_adjudication(text, idx, {}, set(), set(), 5) == ({}, [])
    monkeypatch.setenv('ORACLE_VERIFIER_SWAP_ONLY', 'off')
    assert len(H.parse_adjudication(text, idx, {}, set(), set(), 5)[1]) == 1


def test_adjudication_never_re_adds_a_leg_the_review_vetoed():
    """11-09 isolated run: the review REMOVEd 72053696|Goal Bounds - Away 1-3+ (ev_mm -5.4%), then adjudication, which never
    sees review verdicts, added the same leg back to TOP39."""
    lid = 'e9|Goal Bounds - Away 1-3+'
    idx = {'candidates_to_add': [{'eventId': 'e9', 'best_gated': [{'type_key': 'Goal Bounds - Away 1-3+', 'ev': -0.01}]}], 'on_slip': []}
    text = json.dumps({'adds': [{'eventId': 'e9', 'type_key': 'Goal Bounds - Away 1-3+', 'evidence': ['candidates_to_add.0.best_gated.0.ev'], 'note': 'x'}],
                       'remove_fixtures': []})
    pool = {lid: {'eventId': 'e9'}}
    assert lid in H.parse_adjudication(text, idx, pool, set(), set(), 5)[0]                      # allowed when nobody vetoed it
    assert H.parse_adjudication(text, idx, pool, set(), set(), 5, vetoed={lid})[0] == {}         # refused once the review vetoed it


def test_envelope_names_the_cause_when_the_cli_leaves_result_empty():
    out = json.dumps({'is_error': True, 'result': '', 'subtype': 'error_max_structured_output_retries', 'terminal_reason': 'max_turns'})
    text, why = H._envelope(out)
    assert text is None and 'error_max_structured_output_retries' in why and 'max_turns' in why
    assert H._envelope(json.dumps({'is_error': True}))[1] == 'is_error: no message'
    assert H._envelope(json.dumps({'is_error': True, 'result': 'Credit balance is too low'}))[1] == 'Credit balance is too low'


def test_live_failure_swaps_to_bookable_sibling_but_kickoff_drops():
    d = H.live_hard_verdict(['MARKET_SUSPENDED'], {'market_suspended': True}, to='Over 1.5')
    assert d['verdict'] == 'MODIFY' and d['to'] == 'Over 1.5' and d['hard'] and d['action'] == 'SWITCH'
    assert H.live_hard_verdict(['KICKOFF_TOO_CLOSE'], {'minutes_to_ko': 10})['verdict'] == 'REMOVE'


def test_legs_refilled_on_the_last_pass_are_still_reviewed(tmp_path, monkeypatch):
    """Telegram 2026-11-08 'analyst partial: 1 refilled leg(s) shipped without a Sonnet review': the last refill pass rebuilt
    the slips and stopped. Now every rebuild is followed by a review of what it added."""
    monkeypatch.setenv('ORACLE_VERIFIER_SWAP_ONLY', 'off')       # plain REMOVEs make the slips refill
    monkeypatch.setattr(H, 'REFILL_PASSES', 1)
    p = write_snap(tmp_path / 's.json.gz', synthetic_snapshot(14))
    rounds = {'n': 0}
    real = H.run_verifier

    def counted(*a, **k):
        rounds['n'] += 1
        return real(*a, **k)
    monkeypatch.setattr(H, 'run_verifier', counted)

    def fake(prompt, timeout):
        if 'FIXTURE ADJUDICATION' in prompt:
            return json.dumps({'adds': [], 'remove_fixtures': []})
        pk = _picks(prompt)
        rm = rounds['n'] <= 2                                     # rounds 1-2 remove a leg per batch, later rounds keep
        return json.dumps({'verdicts': [{'pickId': pid, 'verdict': 'REMOVE' if rm and i == 0 else 'KEEP',
                                         'evidence': ['model.sd'] if rm and i == 0 else [], 'note': 'n'}
                                        for i, pid in enumerate(pk)]})
    _, slate, method = H.run_pipeline('2026-10-28', None, [p], NOW, tmp_path / 'o', 'on', call_fn=fake)
    a = method['analyst']
    assert rounds['n'] >= 3 and a['unreviewed_refills'] == 0
    assert not any('shipped without a Sonnet review' in w for w in slate['engineMeta']['warnings'])
    shipped = {f"{l['eventId']}|{l['type_key']}" for k, v in method['slips'].items() if k != 'LOWCONF' for l in v}
    assert all(a['verdicts'][lid]['source'] == 'llm' or a['verdicts'][lid].get('verdict') for lid in shipped)
