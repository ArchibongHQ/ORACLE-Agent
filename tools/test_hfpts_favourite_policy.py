"""Owner decisions 2026-11-09 (favourite policy) in tools/hfpts_selection_engine.py: odds floor 1.16 (HFPTS_MIN_ODDS), the
favourite's markets on the allow-list (HFPTS_FAV_MARKETS: 1X2 Home / Away, team Over 1.5), the hard underdog guard
(HFPTS_UNDERDOG_GUARD), youth / reserve fixtures on Lower confidence only (HFPTS_LOWCONF_NONSENIOR) and the Sonnet packet /
prompt grounding (rule 18). Offline: every Sonnet call is an injected fake; no live / web fetch.

Run: python -m pytest tools/test_hfpts_favourite_policy.py -q
"""
import copy
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_selection_engine as H  # noqa: E402
from tools.test_hfpts_selection_engine import (NOW, NOWT, _clean_state, _mk, _picks_of, make_event,  # noqa: E402,F401
                                               synthetic_snapshot, write_snap)

NEW_FLAGS = ('HFPTS_FAV_MARKETS', 'HFPTS_UNDERDOG_GUARD', 'HFPTS_LOWCONF_NONSENIOR', 'HFPTS_FAV_GATE')


@pytest.fixture(autouse=True)
def _env(monkeypatch, _clean_state):
    """Production configuration (enrichment, allow-list, edge ceiling on); the new flags at their defaults (on)."""
    import os
    for k in list(os.environ):
        if k.startswith(('ORACLE_VERIFIER', 'ANTHROPIC_API_KEY', 'CLAUDE_API_KEY')):
            monkeypatch.delenv(k, raising=False)
    for k in ('HFPTS_ENRICH', 'HFPTS_ALLOWLIST', 'HFPTS_EDGE_CEIL', 'HFPTS_CLOSEST_BOOKABLE', 'HFPTS_COVERAGE_FLOOR') + NEW_FLAGS:
        monkeypatch.delenv(k, raising=False)
    saved = dict(H.ENRICH_STATE)
    H.ENRICH_STATE.clear()          # drop keys other test files leave behind (e.g. slate_ppg from test_hfpts_directive)
    H.ENRICH_STATE.update(now=NOWT, slate_mu={}, gmu=None, lake={}, news={})
    yield
    H.ENRICH_STATE.clear(); H.ENRICH_STATE.update(saved)


def _flags_off(monkeypatch):
    monkeypatch.setitem(H.CFG, 'min_odds', 1.25)
    for k in NEW_FLAGS:
        monkeypatch.setenv(k, 'off')


def fratria_event(eid='sr:match:5001', home='Fratria FC', away='Svoge FC', ko='2026-10-28T15:30:00Z', support=False):
    """A clear home favourite (1X2 1.32 / 4.75 / 7.60) whose away side scores in every recent game (all venues), so the venue-blind
    sources rate the away goal high while the venue-aware ones do not (11-09 Fratria Varna v Sportist Svoge). ``support`` = the
    away side is strong AWAY from home too, so every venue-aware source backs its goal."""
    e = make_event(eid, home, away, ko, seed=3)
    st = e['stats']
    st['recentMatchDetails'] = {
        'home': [{'venue': 'home' if i % 2 == 0 else 'away', 'gf': float(gf), 'ga': float(ga), 'htGf': min(gf, 1), 'htGa': 0,
                  'date': f'{20 - i}/10/26'} for i, (gf, ga) in enumerate([(3, 0), (2, 1), (3, 0), (2, 1), (4, 0)])],
        'away': [{'venue': 'away' if i % 2 == 0 else 'home', 'gf': float(gf), 'ga': float(ga), 'htGf': min(gf, 1), 'htGa': 1,
                  'date': f'{20 - i}/10/26'} for i, (gf, ga) in enumerate([(1, 2), (2, 3), (1, 2), (1, 2), (2, 3)])]}
    a_sc, h_con, cs = (1.9, 1.5, 0.1) if support else (0.6, 0.5, 0.6)
    st['scoringConceding'] = {
        'home': {'total': {'btts_rate': 0.4, 'failed_to_score_rate': 0.05, 'clean_sheet_rate': 0.5, 'scored_avg': 2.5,
                           'conceded_avg': 0.7, 'matches': 10, 'goals_1h_avg': 1.0, 'goals_2h_avg': 1.5, 'conceded_1h_avg': 0.3,
                           'conceded_2h_avg': 0.4},
                 'home': {'scored_avg': 2.4, 'conceded_avg': h_con, 'clean_sheet_rate': cs, 'failed_to_score_rate': 0.0, 'matches': 6}},
        'away': {'total': {'btts_rate': 0.5, 'failed_to_score_rate': 0.3, 'clean_sheet_rate': 0.1, 'scored_avg': 1.0,
                           'conceded_avg': 2.2, 'matches': 10, 'goals_1h_avg': 0.4, 'goals_2h_avg': 0.6, 'conceded_1h_avg': 1.0,
                           'conceded_2h_avg': 1.2},
                 'away': {'scored_avg': a_sc, 'conceded_avg': 2.2, 'clean_sheet_rate': 0.0, 'failed_to_score_rate': 0.5, 'matches': 6}}}
    st['recentGoals'] = {'home': {'scored_avg': 2.8, 'conceded_avg': 0.4, 'n': 5}, 'away': {'scored_avg': 1.4, 'conceded_avg': 2.4, 'n': 5}}
    st['standings'] = {'home': {'pos': 1, 'points': 26, 'played': 10, 'gf': 25, 'ga': 7 if not support else 15, 'w': 8, 'd': 2, 'l': 0},
                       'away': {'pos': 15, 'points': 8, 'played': 10, 'gf': 8 if not support else 20, 'ga': 22, 'w': 2, 'd': 2, 'l': 6},
                       'tableSize': 16}
    e['xg'] = {'home': {'xgf': 2.3, 'xga': 0.7 if not support else 1.6, 'src': 'understat', 'n': 10},
               'away': {'xgf': 0.7 if not support else 1.9, 'xga': 2.1, 'src': 'understat', 'n': 10}}
    e['odds']['allMarkets'] = [
        _mk('1', '1X2', [('Home', 1.32), ('Draw', 4.75), ('Away', 7.60)]),
        _mk('11', 'Draw No Bet', [('Home', 1.10), ('Away', 5.25)]),
        _mk('10', 'Double Chance', [('Home or Draw', 1.08), ('Home or Away', 1.14), ('Draw or Away', 2.65)]),
        _mk('18', 'Over/Under', [('Over 2.5', 1.73), ('Under 2.5', 1.95)], 'total=2.5'),
        _mk('19', 'Home O/U', [('Over 1.5', 1.90), ('Under 1.5', 1.90)], 'total=1.5', f'{home} Over/Under'),
        _mk('20', 'Away O/U', [('Over 0.5', 1.83), ('Under 0.5', 1.77)], 'total=0.5', f'{away} Over/Under'),
        _mk('29', 'GG/NG', [('Yes', 2.05), ('No', 1.61)]),
        _mk('450003', 'Goal Bounds - Away', [('0', 1.82), ('1-3+', 1.88)]),
    ]
    return e


def _rows(e):
    c = H.build_ctx(e)
    rows = H.price_fixture(c, H.CFG['min_odds'], H.CFG['max_odds'])
    for r in rows:
        r['score_cand'] = H.score(r, 'candidates'); r['score_acca'] = H.score(r, 'acca')
    return c, {r['key']: r for r in rows}


def _run(tmp_path, snap, name='o', analyst='off', fake=None):
    p = write_snap(tmp_path / f'{name}.json.gz', snap)
    return H.run_pipeline('2026-10-28', None, [p], NOW, tmp_path / name, analyst, call_fn=fake)


def _legs_of(method, eid, main_only=True):
    return {(k, l['type_key']) for k, legs in method['slips'].items() for l in legs
            if l['eventId'] == eid and not (main_only and k.startswith('LOWCONF'))}


def _keep_all(prompt, timeout):
    if 'FIXTURE ADJUDICATION' in prompt:
        return json.dumps({'adds': [], 'remove_fixtures': []})
    return json.dumps({'verdicts': [{'pickId': pid, 'verdict': 'KEEP', 'evidence': [], 'note': 'ok'} for pid in _picks_of(prompt)]})


# =====================================================================  1. odds floor 1.16
def test_floor_is_1_16_inclusive_with_the_upper_bound_unchanged():
    assert H.CFG['min_odds'] == 1.16 and H.CFG['max_odds'] == 2.5
    base = dict(n_src=6, core_n_src=6, W=3.0, core_W=3.0, p_stats=0.92, p_mkt=0.86, push=0.0, ev=0.02, synthetic=False,
                fam='Double Chance', key='10|12')
    assert H.passes(dict(base, odds=1.16), H.CFG['min_odds'], H.CFG['max_odds'])
    assert not H.passes(dict(base, odds=1.15), H.CFG['min_odds'], H.CFG['max_odds'])
    assert H.passes(dict(base, odds=2.5), H.CFG['min_odds'], H.CFG['max_odds'])
    assert H.why_rejected(dict(base, odds=1.15))[:1] == ['ODDS_BAND'] and 'ODDS_BAND' not in H.why_rejected(dict(base, odds=1.16))
    assert H.STAGE_PLAIN['ODDS_BAND'] == 'odds outside 1.16-2.50'


def test_rows_priced_between_1_16_and_1_25_now_reach_the_pool(tmp_path):
    e = fratria_event(support=True)
    e['odds']['allMarkets'].append(_mk('18', 'Over/Under', [('Over 1.5', 1.20), ('Under 1.5', 4.10)], 'total=1.5'))
    _c, rows = _rows(e)
    assert rows['18|O|1.5']['odds'] == 1.20                                # in the band now (was dropped under 1.25)
    assert '10|12' not in rows and '11|home' not in rows                   # 1.14 / 1.10: still under the floor
    _s, _sl, m = _run(tmp_path, {'date': '2026-10-28', 'scraped_at': '2026-10-28T05:14:28Z', 'events': [e]})
    assert m['method']['min_odds'] == 1.16
    assert all(1.16 <= l['odds'] <= 2.5 for k, legs in m['slips'].items() for l in legs)


# =====================================================================  2. favourite markets priced + allow-listed
def test_1x2_win_and_team_over_1_5_are_priced_from_the_stats_and_allow_listed():
    assert H.is_allowed('1|1') and H.is_allowed('1|2') and not H.is_allowed('1|X')
    assert H.is_allowed('19|O|1.5') and H.is_allowed('20|O|1.5') and not H.is_allowed('19|O|0.5') and not H.is_allowed('20|U|1.5')
    c, rows = _rows(fratria_event())
    for key, ba in (('1|1', ('1X2', '', 'Home')), ('19|O|1.5', ('Home O/U', 'total=1.5', 'Over 1.5'))):
        r = rows[key]
        assert (r['book_as']['market_name'], r['book_as']['specifier'], r['book_as']['selection_desc']) == ba
        names = {s['name'] for s in r['srcs']}
        assert {'Fratria FC last games', 'Svoge FC last games'} <= names                      # team-form frequencies
        assert {'venue-split model', 'xG model'} <= names and r['core_n_src'] >= 4           # goal models
        assert 0.0 < r['p_stats'] < 1.0 and r['p_mkt'] > 0
    assert H.market_ids(rows['1|1']) == ('x12_h', 'match_result')
    assert H.market_names(rows['19|O|1.5'])[2] == 'Home O/U Over 1.5'


def test_favourite_markets_flag_off_restores_the_old_list(monkeypatch):
    monkeypatch.setenv('HFPTS_FAV_MARKETS', 'off')
    assert not H.is_allowed('1|1') and not H.is_allowed('19|O|1.5') and not H.is_allowed('20|O|1.5')
    _c, rows = _rows(fratria_event())
    assert '1|1' not in rows and '19|O|1.5' not in rows


# =====================================================================  3. underdog guard
def test_fratria_like_fixture_blocks_the_underdog_goal_and_takes_a_favourite_side_leg(tmp_path, monkeypatch):
    e = fratria_event()
    c, rows = _rows(e)
    fav = H.favourite_of(c)
    assert fav[0] == 'home' and fav[1] == 'away' and fav[2] >= H.CFG['ud_fav_min']
    ud = rows['450003|1-3+']
    g = ud['ud_guard']
    assert g['underdog'] == 'away' and g['passed'] is False and ud['ud_block'] is True
    assert 'form-goals model' not in g['src'] and not any('last games' in k for k in g['src'])     # venue-blind never count
    assert {'venue-split model', 'E:season-table model', 'xG model'} <= set(g['src'])
    assert 'home team home clean-sheet rate' in g['src']
    assert abs(g['src']['venue-split model'] - (1 - __import__('math').exp(-(0.6 + 0.5) / 2))) < 1e-3
    assert not H.passes(ud, H.CFG['min_odds'], H.CFG['max_odds']) and not H.lowconf_ok(ud)
    assert 'UNDERDOG_GUARD' in H.why_rejected(ud)
    st = H.floor_stages(ud, H.load_slip_params(None), c)
    assert st[0][0] == 'UNDERDOG_GUARD' and 'venue-aware stats below 60%' in st[0][1]
    for k in ('29|Yes', '20|O|0.5'):                                        # BTTS Yes / underdog team scores: same question
        if k in rows:
            assert rows[k]['ud_guard']['question'] == 'underdog scores 1+'
    assert '19|O|1.5' in rows and 'ud_guard' not in rows['19|O|1.5']       # favourite side: never guarded
    snap = {'date': '2026-10-28', 'scraped_at': '2026-10-28T05:14:28Z', 'events': [e]}
    _s, _sl, on = _run(tmp_path, snap, 'on')
    legs_on = _legs_of(on, e['eventId'])
    assert legs_on and not any(t == 'Goal Bounds - Away 1-3+' for _k, t in legs_on)
    fav_types = {'1X2 Home', 'Draw No Bet Home', 'Double Chance Home or Away', 'Home O/U Over 1.5'}
    assert any(t in fav_types for _k, t in legs_on), legs_on
    _flags_off(monkeypatch)                                 # the old board: the underdog goal is gated, no favourite market exists
    _c, rows_off = _rows(e)
    assert H.passes(rows_off['450003|1-3+'], H.CFG['min_odds'], H.CFG['max_odds']) and '1|1' not in rows_off
    _s, _sl, off = _run(tmp_path, snap, 'off')
    assert not any(t in fav_types for _k, t in _legs_of(off, e['eventId'], main_only=False))


def test_underdog_leg_stays_when_every_venue_aware_source_backs_it():
    c, rows = _rows(fratria_event(support=True))
    ud = rows['450003|1-3+']
    g = ud['ud_guard']
    assert g['passed'] is True and not ud.get('ud_block') and all(p >= 0.60 for p in g['src'].values())
    assert 'UNDERDOG_GUARD' not in H.why_rejected(ud)


def test_guard_needs_a_clear_favourite_and_only_reads_underdog_side_legs():
    e = fratria_event()
    m1 = e['odds']['allMarkets'][0]
    m1['outcomes'] = [{'id': '0', 'desc': 'Home', 'odds': '1.95'}, {'id': '1', 'desc': 'Draw', 'odds': '3.40'},
                      {'id': '2', 'desc': 'Away', 'odds': '3.90'}]
    c, rows = _rows(e)
    assert H.favourite_of(c)[2] < H.CFG['ud_fav_min'] and not any(r.get('ud_guard') for r in rows.values())
    # which legs are underdog-side (away underdog)
    q = H._ud_question
    assert q('450003|1-3+', 'away') == ('scores', 1) and q('20|O|1.5', 'away') == ('scores', 2) and q('29|Yes', 'away')[0] == 'scores'
    assert q('10|X2', 'away')[0] == 'result' and q('10|1X', 'away') is None and q('10|12', 'away') is None
    assert q('11|away', 'away')[0] == 'result' and q('16|away|0.5', 'away')[0] == 'result' and q('16|home|-1', 'away') is None
    assert q('60200|Away', 'away')[0] == 'result' and q('8|1|Away', 'away')[0] == 'result' and q('1|2', 'away')[0] == 'result'
    assert q('10|1X', 'home')[0] == 'result' and q('450002|1-3+', 'home') == ('scores', 1) and q('19|O|1.5', 'away') is None


def test_guard_off_and_pure_skill_leave_rows_unmarked(monkeypatch):
    monkeypatch.setenv('HFPTS_UNDERDOG_GUARD', 'off')
    _c, rows = _rows(fratria_event())
    assert not any(r.get('ud_guard') or r.get('ud_block') or r.get('fav') for r in rows.values())
    monkeypatch.delenv('HFPTS_UNDERDOG_GUARD')
    monkeypatch.setenv('HFPTS_ENRICH', 'off')
    _c, rows = _rows(fratria_event())
    assert not any(r.get('ud_guard') or r.get('ud_block') for r in rows.values())


# =====================================================================  4. youth / reserve on Lower confidence only
def _youth_snap():
    snap = synthetic_snapshot(6)
    for e in snap['events'][:3]:
        e['home'] = e['home'] + ' U21'; e['away'] = e['away'] + ' U21'
        e['stats']['form']['home']['name'] = e['home']; e['stats']['form']['away']['name'] = e['away']
    return snap


def test_youth_fixture_reaches_lower_confidence_but_no_main_slip(tmp_path, monkeypatch):
    snap = _youth_snap()
    youth = {e['eventId'] for e in snap['events'][:3]}
    _s, _sl, on = _run(tmp_path, snap, 'on')
    main = {l['eventId'] for k, legs in on['slips'].items() if not k.startswith('LOWCONF') for l in legs}
    lc = on['slips']['LOWCONF']
    assert not (main & youth)
    got = [l for l in lc if l['eventId'] in youth]
    assert got and all(l['sfpt'].get('non_senior') is True for l in got)
    assert all(l['sfpt'].get('non_senior') is None for l in lc if l['eventId'] not in youth)
    recs = {r['eventId']: r for r in on['records']}
    assert all(recs[eid]['status'] == 'NO_BET' and not recs[eid].get('pick') for eid in youth)
    monkeypatch.setenv('HFPTS_LOWCONF_NONSENIOR', 'off')
    _s, _sl, off = _run(tmp_path, snap, 'off')
    assert not any(l['eventId'] in youth for k, legs in off['slips'].items() for l in legs)


# =====================================================================  5. Sonnet grounding
def test_packet_carries_the_combined_data_and_favourite_side_alternatives(tmp_path):
    e = fratria_event()
    c, rows = _rows(e)
    for r in rows.values():
        r['gated'] = H.passes(r, H.CFG['min_odds'], H.CFG['max_odds'])
    ud = rows['450003|1-3+']
    det = H.det_verdict(ud, list(rows.values()), H.CFG['min_odds'], H.CFG['max_odds'])
    alts = H.alternatives_of(ud, list(rows.values()), H.CFG['min_odds'], H.CFG['max_odds'], det)
    gated_fav = {k for k in H.fav_side_keys('home') if k in rows and H.passes(rows[k], H.CFG['min_odds'], H.CFG['max_odds'])}
    assert gated_fav and gated_fav <= {a['key'] for a in alts}
    pk = H.build_packet(ud, c, alts, det)
    assert pk['favourite']['side'] == 'home' and pk['favourite']['clear'] is True and abs(pk['favourite']['p_win'] - H.favourite_of(c)[2]) < 1e-4
    lam = pk['lambda']
    assert lam['venue-split model']['venue_aware'] is True and lam['form-goals model']['venue_aware'] is False
    assert 0 < lam['venue-split model']['p_away_scores'] < 0.6
    assert pk['venue_split']['home']['clean_sheet_rate'] == 0.6 and pk['venue_split']['away']['scored_avg'] == 0.6
    assert pk['ud_guard']['passed'] is False and 'venue-split model' in pk['ud_guard']['src']
    keys = H.flatten_keys(pk)
    assert 'lambda.venue-split model.p_away_scores' in keys and 'ud_guard.src.venue-split model' in keys
    prompt = H.build_prompt({H.leg_id(ud): pk})
    assert '18. FAVOURITE V UNDERDOG' in prompt and 'at least two different data families' in prompt


def test_prompt_and_packet_are_byte_stable_with_the_flags_off(monkeypatch):
    e = fratria_event()
    monkeypatch.setenv('HFPTS_UNDERDOG_GUARD', 'off')
    c, rows = _rows(e)
    r = rows['450003|1-3+']
    det = H.det_verdict(r, list(rows.values()), H.CFG['min_odds'], H.CFG['max_odds'])
    pk = H.build_packet(r, c, H.alternatives_of(r, list(rows.values()), H.CFG['min_odds'], H.CFG['max_odds'], det), det)
    assert not {'lambda', 'venue_split', 'favourite', 'ud_guard'} & set(pk)
    p_off = H.build_prompt({H.leg_id(r): pk})
    assert '18. FAVOURITE' not in p_off
    monkeypatch.delenv('HFPTS_UNDERDOG_GUARD')
    monkeypatch.setenv('ORACLE_VERIFIER_V5_RULES', 'off')
    assert H.underdog_rule_text() == ''


def test_a_sonnet_modify_lands_on_a_favourite_side_market(tmp_path):
    """A guard-passed underdog leg reaches Sonnet with the favourite's markets among its alternatives, so a MODIFY citing two
    data families (lambda.*, favourite.*) lands on one of them."""
    e = fratria_event(support=True)
    c, rows = _rows(e)
    ud = rows['450003|1-3+']
    assert ud['ud_guard']['passed'] and H.passes(ud, H.CFG['min_odds'], H.CFG['max_odds'])
    seen = {}

    def fake(prompt, timeout):
        out = []
        for pid, p in _picks_of(prompt).items():
            seen[pid] = (p, prompt)
            fav = next((a['type_key'] for a in p['alternatives'] if a['key'] in H.fav_side_keys('home') and a.get('gated')), None)
            out.append({'pickId': pid, 'verdict': 'MODIFY', 'to': fav, 'note': 'the favourite is the better read',
                        'evidence': ['lambda.venue-split model.p_away_scores', 'favourite.p_win']})
        return json.dumps({'verdicts': out})
    final, block, _w, _d = H.run_verifier([ud], {e['eventId']: c}, {e['eventId']: list(rows.values())}, 'on', tmp_path,
                                          call_fn=fake, min_odds=H.CFG['min_odds'], max_odds=H.CFG['max_odds'])
    (pk, prompt), = seen.values()
    assert pk['ud_guard']['passed'] is True and '18. FAVOURITE V UNDERDOG' in prompt
    v = final[H.leg_id(ud)]
    assert v['verdict'] == 'MODIFY' and v['source'] == 'llm' and v['to'] == 'Home O/U Over 1.5'


# =====================================================================  all flags off = the old behaviour
def test_all_flags_off_restores_the_old_board(tmp_path, monkeypatch):
    snap = _youth_snap()
    snap['events'] += [fratria_event(), fratria_event('sr:match:5002', 'Alpha Home', 'Beta Away', '2026-10-28T18:00:00Z', support=True)]
    _flags_off(monkeypatch)
    _s, slate, off = _run(tmp_path, copy.deepcopy(snap), 'off')
    legs = [l for k, v in off['slips'].items() for l in v]
    assert legs
    assert all(l['odds'] >= 1.25 for l in legs)
    assert not any(l['sfpt']['key'].split('|')[0] in ('1', '19', '20') for l in legs)
    assert not any('ud_guard' in l['sfpt'] or 'non_senior' in l['sfpt'] for l in legs)
    assert not any(l['eventId'] in {e['eventId'] for e in snap['events'][:3]} for l in legs)
    assert H.validate_slate(slate) == []
    monkeypatch.setitem(H.CFG, 'min_odds', 1.16)          # back to the defaults
    for k in NEW_FLAGS:
        monkeypatch.delenv(k, raising=False)
    _s, slate_on, on = _run(tmp_path, copy.deepcopy(snap), 'on')
    assert H.validate_slate(slate_on) == []


# =====================================================================  6. favourite market-model gate (HFPTS_FAV_GATE)
def fav_event():
    """A clear home favourite (1X2 1.55 / 4.60 / 7.00, a near-margin-free book) whose venue-aware models back its win while its
    venue-blind recent form does not: the stats do not beat the price, the market model and the venue-aware median do."""
    e = fratria_event('sr:match:6001', 'Kings FC', 'Pawns FC', '2026-10-28T16:00:00Z')
    st = e['stats']
    st['recentMatchDetails']['home'] = [{'venue': 'away' if i % 2 else 'home', 'gf': float(gf), 'ga': float(ga), 'htGf': 0, 'htGa': 0,
                                         'date': f'{20 - i}/10/26'} for i, (gf, ga) in enumerate([(1, 1), (0, 1), (2, 2), (1, 1), (3, 0)])]
    st['recentMatchDetails']['away'] = [{'venue': 'home' if i % 2 else 'away', 'gf': float(gf), 'ga': float(ga), 'htGf': 0, 'htGa': 0,
                                         'date': f'{20 - i}/10/26'} for i, (gf, ga) in enumerate([(2, 1), (1, 0), (2, 2), (1, 1), (0, 0)])]
    st['recentGoals'] = {'home': {'scored_avg': 1.4, 'conceded_avg': 1.0, 'n': 5}, 'away': {'scored_avg': 1.2, 'conceded_avg': 0.8, 'n': 5}}
    e['odds']['allMarkets'] = [
        _mk('1', '1X2', [('Home', 1.55), ('Draw', 4.60), ('Away', 7.00)]),
        _mk('11', 'Draw No Bet', [('Home', 1.12), ('Away', 6.00)]),
        _mk('10', 'Double Chance', [('Home or Draw', 1.10), ('Home or Away', 1.20), ('Draw or Away', 2.70)]),
        _mk('18', 'Over/Under', [('Over 2.5', 1.85), ('Under 2.5', 2.00)], 'total=2.5'),
        _mk('19', 'Home O/U', [('Over 1.5', 1.80), ('Under 1.5', 2.05)], 'total=1.5', 'Kings FC Over/Under'),
        _mk('20', 'Away O/U', [('Over 0.5', 1.80), ('Under 0.5', 2.00)], 'total=0.5', 'Pawns FC Over/Under'),
        _mk('29', 'GG/NG', [('Yes', 2.10), ('No', 1.70)]),
        _mk('450003', 'Goal Bounds - Away', [('0', 2.00), ('1-3+', 1.80)]),
    ]
    return e


def _snap1(e):
    return {'date': '2026-10-28', 'scraped_at': '2026-10-28T05:14:28Z', 'events': [e]}


def test_fav_gate_admits_a_favourite_win_the_stats_do_not_back(tmp_path, monkeypatch):
    # pinned to the original -3% EV floor: at the owner's -8% default the synthetic fixture also admits its DC 12 /
    # team Over 1.5, and the one-leg-per-fixture slot then goes to one of those instead of the 1X2 win this test tracks
    monkeypatch.setitem(H.CFG, 'fav_ev_min', -0.03)
    c, rows = _rows(fav_event())
    r = rows['1|1']
    gb = r['fav_gate']
    assert gb['passed'] is True and gb['reason'] == 'FAV_GATE' and 'fails' not in gb
    assert gb['p_mm'] >= 0.60 and gb['src_median'] >= 0.60 and gb['ev_mm'] >= -0.03
    assert set(gb['src']) <= set(H.UD_VENUE_MODELS) | {'xG model'} and 'form-goals model' not in gb['src']
    assert not H.gap_ok(r) and H.passes(r, H.CFG['min_odds'], H.CFG['max_odds'])        # admitted although stats < price + 2
    assert 'STATS_NOT_ABOVE_PRICE' not in H.why_rejected(r)
    assert H.cal_p(r) == pytest.approx(r['p_mkt'] + H.CFG['calib_lambda'] * (gb['p_mm'] - r['p_mkt']))   # ranks on p_mm
    d = H.det_verdict(r, list(rows.values()), H.CFG['min_odds'], H.CFG['max_odds'])
    assert d['verdict'] == 'KEEP' and not d['hard'] and d['note'].startswith('favourite gate')
    _s, slate, m = _run(tmp_path, _snap1(fav_event()), 'on')
    legs = [l for k, v in m['slips'].items() if not k.startswith('LOWCONF') for l in v if l['sfpt']['key'] == '1|1']
    assert legs and all(l['sfpt']['fav_gate']['reason'] == 'FAV_GATE' for l in legs)
    assert len({(k, l['eventId']) for k, v in m['slips'].items() for l in v}) == sum(len(v) for v in m['slips'].values())   # one per fixture
    assert H.validate_slate(slate) == []


@pytest.mark.parametrize('cfg,val,fail', [('fav_mm_min', 0.95, 'p_mm'), ('fav_src_min', 0.95, 'src_median'), ('fav_ev_min', 0.20, 'ev_mm'),
                                          ('max_odds', 1.50, 'odds_band')])
def test_each_fav_gate_test_can_fail_and_is_named(monkeypatch, cfg, val, fail):
    monkeypatch.setitem(H.CFG, cfg, val)
    _c, rows = _rows(fav_event())
    r = rows.get('1|1')
    if fail == 'odds_band':               # 1.55 is outside a 1.50 ceiling: the row is not even priced, so test the gate itself
        c = H.build_ctx(fav_event())
        sels = H.build_selections(c)
        r = dict(rows.get('10|12') or {}, key='1|1', odds=1.55, book_as={'market_name': '1X2', 'selection_desc': 'Home'})
        gb = H.fav_gate_of(c, r, next(s for s in sels if s['key'] == '1|1'), H.favourite_of(c), lambda: H._fixture_fit(c, sels))
        assert gb['passed'] is False and gb['fails'] == ['odds_band']
        return
    gb = r['fav_gate']
    assert gb['passed'] is False and gb['fails'] == [fail] and 'reason' not in gb
    assert not H.passes(r, H.CFG['min_odds'], H.CFG['max_odds'])
    why = H.why_rejected(r)
    assert 'STATS_NOT_ABOVE_PRICE' in why and f'FAV_GATE_FAIL({fail})' in why            # the original reason stays
    st = dict(H.floor_stages(r, H.load_slip_params(None)))
    assert 'favourite gate failed' in st['STATS_NOT_ABOVE_PRICE']


def test_fav_gate_off_is_identical(tmp_path, monkeypatch):
    monkeypatch.setenv('HFPTS_FAV_GATE', 'off')
    _c, rows = _rows(fav_event())
    assert not any('fav_gate' in r for r in rows.values())
    assert not H.passes(rows['1|1'], H.CFG['min_odds'], H.CFG['max_odds'])
    snap = _snap1(fav_event())
    snap['events'] += [fratria_event(), fratria_event('sr:match:5002', 'Alpha Home', 'Beta Away', '2026-10-28T18:00:00Z', support=True)]
    _s, _sl, off = _run(tmp_path, copy.deepcopy(snap), 'off')
    assert not any('fav_gate' in l['sfpt'] for v in off['slips'].values() for l in v)
    # gate on but unable to admit anything (impossible EV floor) = the same board as gate off
    monkeypatch.delenv('HFPTS_FAV_GATE')
    monkeypatch.setitem(H.CFG, 'fav_ev_min', 9.0)
    _s, _sl, on = _run(tmp_path, copy.deepcopy(snap), 'on')
    sig = lambda m: {k: [(l['eventId'], l['type_key'], l['odds']) for l in v] for k, v in m['slips'].items()}   # noqa: E731
    assert sig(on) == sig(off)


def test_underdog_legs_are_untouched_by_the_fav_gate(monkeypatch):
    on = _rows(fratria_event())[1]
    monkeypatch.setenv('HFPTS_FAV_GATE', 'off')
    off = _rows(fratria_event())[1]
    for k in ('450003|1-3+', '29|Yes'):
        assert 'fav_gate' not in on[k] and on[k]['ud_guard'] == off[k]['ud_guard'] and on[k].get('ud_block') == off[k].get('ud_block')
        assert H.passes(on[k], H.CFG['min_odds'], H.CFG['max_odds']) == H.passes(off[k], H.CFG['min_odds'], H.CFG['max_odds'])
    assert all(H._fav_question(k, 'home') is None for k in ('450003|1-3+', '29|Yes', '10|X2', '11|away', '16|away|0.5'))


def test_favourite_asian_handicap_minus_half_and_one(monkeypatch):
    """Owner 2026-11-09: when the favourite's 1X2 win price is too low, its AH -0.5 / -1.0 can be backed instead."""
    monkeypatch.delenv('HFPTS_FAV_MARKETS', raising=False)
    for k in ('16|home|-0.5', '16|away|-0.5', '16|home|-1', '16|away|-1'):
        assert H.is_allowed(k), k
    assert not H.is_allowed('16|home|-1.5') and not H.is_allowed('16|away|-1.5')
    assert {'16|home|-0.5', '16|home|-1'} <= set(H.fav_side_keys('home'))
    assert {'16|away|-0.5', '16|away|-1'} <= set(H.fav_side_keys('away'))
    assert H._ud_question('16|away|-0.5', 'away') is not None          # an underdog's negative line is an underdog result
    assert H._ud_question('16|home|-0.5', 'away') is None             # the favourite's own line is not
    monkeypatch.setenv('HFPTS_FAV_MARKETS', 'off')
    assert not H.is_allowed('16|home|-0.5') and not H.is_allowed('16|away|-1') and H.is_allowed('16|home|-1')


# =====================================================================  7. review fixes 2026-11-09 (owner decisions A / B, P1-2, P2-1/3/6/8)
def test_fav_gate_leg_has_a_wide_hard_floor():
    """Owner A: a favourite-gate leg stays admitted, but stats more than 20 points under the price (or EV at p_mm under
    fav_ev_min) is a deterministic HARD remove; otherwise the soft rule KEEP stands."""
    _c, rows = _rows(fav_event())
    r = rows['1|1']
    assert H.fav_admitted(r)
    d = H.det_verdict(r, list(rows.values()), H.CFG['min_odds'], H.CFG['max_odds'])
    assert d['verdict'] == 'KEEP' and d['hard'] is False
    far = dict(r, p_stats=r['p_mkt'] - 0.25)
    d = H.det_verdict(far, list(rows.values()), H.CFG['min_odds'], H.CFG['max_odds'])
    assert d['verdict'] == 'REMOVE' and d['hard'] is True and d['note'].startswith('favourite gate hard floor')
    low_ev = dict(r, fav_gate=dict(r['fav_gate'], ev_mm=H.CFG['fav_ev_min'] - 0.01))
    assert H.det_verdict(low_ev, list(rows.values()), H.CFG['min_odds'], H.CFG['max_odds'])['hard'] is True


def _ah_event(home_fav=True):
    e = fratria_event('sr:match:7001', 'Lions FC', 'Tigers FC', '2026-10-28T17:00:00Z')
    one = [('Home', 2.10), ('Draw', 3.40), ('Away', 2.20)] if home_fav else [('Home', 2.20), ('Draw', 3.40), ('Away', 2.10)]
    e['odds']['allMarkets'] = [
        _mk('1', '1X2', one),
        _mk('16', 'Handicap', [('Home (-0.5)', 2.10), ('Away (+0.5)', 1.75)], 'hcp=-0.5', 'Asian Handicap -0.5'),
        _mk('16', 'Handicap', [('Home (+0.5)', 1.70), ('Away (-0.5)', 2.15)], 'hcp=0.5', 'Asian Handicap 0.5'),
        _mk('16', 'Handicap', [('Home (-1)', 2.45), ('Away (+1)', 1.55)], 'hcp=-1', 'Asian Handicap -1'),
        _mk('16', 'Handicap', [('Home (+1)', 1.50), ('Away (-1)', 2.45)], 'hcp=1', 'Asian Handicap 1'),
        _mk('18', 'Over/Under', [('Over 2.5', 1.90), ('Under 2.5', 1.90)], 'total=2.5'),
    ]
    return e


@pytest.mark.parametrize('home_fav', [True, False])
def test_win_and_minus_handicaps_book_only_for_the_favourite(home_fav):
    """Owner B: 1X2 win and AH -0.5 / -1.0 are bookable only for the side the book makes favourite (any favourite, even a
    narrow one); 16|home|-1 is on the original list and stays allowed for home; team Over 1.5 stays allowed for both sides."""
    c, rows = _rows(_ah_event(home_fav))
    fav = H.favourite_of(c)[0]
    assert fav == ('home' if home_fav else 'away') and H.favourite_of(c)[2] < H.CFG['ud_fav_min']
    for key, side in H.FAV_SIDE_ONLY.items():
        if key in rows:
            assert bool(rows[key].get('not_fav_side')) is (side != fav), key
            if side != fav:
                assert not H.passes(rows[key], H.CFG['min_odds'], H.CFG['max_odds']) and not H.lowconf_ok(rows[key])
                assert 'NOT_FAVOURITE_SIDE' in H.why_rejected(rows[key])
                assert H.floor_stages(rows[key], H.load_slip_params(None), c)[0][0] in ('NOT_FAVOURITE_SIDE', 'ODDS_BAND')
    assert ('1|2' if home_fav else '1|1') in rows and rows['1|2' if home_fav else '1|1']['not_fav_side'] is True
    assert '16|home|-1' in rows and not rows['16|home|-1'].get('not_fav_side')          # original 11-02 key, either favourite
    assert H.is_allowed('19|O|1.5') and H.is_allowed('20|O|1.5')


def test_fav_side_only_is_off_with_the_favourite_markets_flag(monkeypatch):
    monkeypatch.setenv('HFPTS_FAV_MARKETS', 'off')
    _c, rows = _rows(_ah_event(True))
    assert not any(r.get('not_fav_side') for r in rows.values())


def test_lowconf_gather_cap_reserves_the_review_time():
    """P1-2: the extra Lower confidence gather keeps CALL_TIMEOUT_S + 30 s for the review and takes at most a third of the clock."""
    assert H.lowconf_gather_cap(750) == pytest.approx(250)
    assert H.lowconf_gather_cap(200) == pytest.approx(200 - H.CALL_TIMEOUT_S - 30)
    assert H.lowconf_gather_cap(H.CALL_TIMEOUT_S + 30 + 4) is None and H.lowconf_gather_cap(60) is None


def test_extend_gather_shares_one_cap_and_keeps_the_main_gather_facts(tmp_path, monkeypatch):
    """P1-2 / P2-8 with a fake clock: live + web share budget_cap_s; an extend gather never replaces the live prices or the
    market fit of a fixture the main gather already asked."""
    from tools.test_hfpts_selection_engine import patrow
    import types
    t = {'now': 0.0}
    clock = lambda: t['now']                 # noqa: E731
    seen = {}

    def live_recheck(items, now, max_events, total_timeout_s):
        seen['live_budget'] = total_timeout_s
        t['now'] += 40.0                     # the live re-check took 40 s
        return {'by_leg': {i['legId']: {'odds_now': i['odds']} for i in items},
                'events_now': {'eA': [{'id': '1'}], 'eB': [{'id': '1'}]}}

    def web_gather(fx, *, total_budget_s, **kw):
        seen['web_budget'] = total_budget_s
        return {}
    mods = {'verifier_snapshot': types.SimpleNamespace(live_recheck=live_recheck),
            'verifier_web_evidence': types.SimpleNamespace(gather=web_gather)}
    monkeypatch.setattr(H, '_tool_mod', lambda name: mods.get(name))
    v5 = H.V5Inputs({}, NOWT, '2026-10-28', 'on', tmp_path / 'g')
    v5.live_tried = {'eA|Over 2.5'}
    v5.fits = {'eA': 'main fit'}
    legs = [dict(patrow(e), eventId=e, ko='2026-10-28T20:00:00Z') for e in ('eA', 'eB')]
    v5.gather(legs, 1.16, 2.5, extend=True, budget_cap_s=50, clock=clock)
    assert seen['live_budget'] == 45 and seen['web_budget'] == pytest.approx(10)    # 50 - the 40 s the live check used
    assert 'eA' not in v5.live_markets and 'eB' in v5.live_markets and v5.fits.get('eA') == 'main fit'


def test_bad_min_odds_env_falls_back_with_a_warning(monkeypatch, capsys):
    monkeypatch.setenv('HFPTS_MIN_ODDS', 'abc')
    assert H._env_min_odds() == 1.16 and 'HFPTS_MIN_ODDS' in capsys.readouterr().err
    monkeypatch.setenv('HFPTS_MIN_ODDS', '1.20')
    assert H._env_min_odds() == 1.20
    monkeypatch.setenv('HFPTS_MIN_ODDS', '0.5')
    assert H._env_min_odds() == 1.16


def test_youth_lowconf_legs_rank_after_senior_ones():
    from tools.test_hfpts_selection_engine import patrow
    youth = dict(patrow('y1', odds=1.6, freq=0.95), core_n_src=5, women=False, volatile=True, ko='2026-10-28T20:00:00Z')
    senior = dict(patrow('s1', odds=1.6, freq=0.70), core_n_src=5, women=False, volatile=False, ko='2026-10-28T20:00:00Z')
    assert H.pat_score(youth) > H.pat_score(senior)
    P = H.load_slip_params(None)
    got = H.lowconf_legs({}, {'y1': [youth], 's1': [senior]}, {'y1': ('ANALYZED',), 's1': ('ANALYZED',)}, P, None, NOWT)
    assert [r['eventId'] for r in got] == ['s1', 'y1']


def test_reask_turns_an_unavailable_first_review_into_on(tmp_path):
    """P2-6: the first review got no verdict at all (status unavailable); the re-ask reads the shipped legs -> not 'unavailable'."""
    asked = {}

    def fake(prompt, timeout):
        if 'FIXTURE ADJUDICATION' in prompt:
            return json.dumps({'adds': [], 'remove_fixtures': []})
        pk = _picks_of(prompt)
        first = any(asked.get(pid, 0) < 2 for pid in pk)
        for pid in pk:
            asked[pid] = asked.get(pid, 0) + 1
        if first:
            return 'not json'
        return json.dumps({'verdicts': [{'pickId': pid, 'verdict': 'KEEP', 'evidence': [], 'note': 'ok'} for pid in pk]})
    _s, _sl, m = _run(tmp_path, synthetic_snapshot(6), 'ra', analyst='on', fake=fake)
    a = m['analyst']
    assert a['passes'] >= 2 and a['status'] in ('on', 'partial')
    assert a['status'] == ('on' if not a['unreviewed'] else 'partial')


def test_market_fit_is_cached_across_fresh_contexts(monkeypatch):
    """P1-3: re-pricing a fixture with a fresh ctx (the main process's wide closest-candidate re-price) fits the book once."""
    mm = H._tool_mod('hfpts_market_model')
    n = {'fits': 0}
    real = mm.fit_fixture

    def counting(*a, **k):
        n['fits'] += 1
        return real(*a, **k)
    monkeypatch.setattr(mm, 'fit_fixture', counting)
    H._FIT_CACHE.clear()
    e = fav_event()
    H.price_fixture(H.build_ctx(e), H.CFG['min_odds'], H.CFG['max_odds'])
    H.price_fixture(H.build_ctx(e), 1.0, 99.0)
    assert n['fits'] == 1


def test_last_lowconf_pass_never_ships_an_unread_swap_target(tmp_path, monkeypatch):
    """P2-5: with one Lower confidence pass (the first pass is the last), Sonnet MODIFYs one leg to a lowconf_ok sibling. No
    pass would read that target, so it is not shipped: the slot is dropped and every shipped LOWCONF leg carries a Sonnet verdict."""
    from tools.test_hfpts_fix1109 import _lowconf_snap
    monkeypatch.setitem(H.CFG, 'min_odds', 1.25)          # the slate is tuned on the 1.25 floor (see test_hfpts_fix1109.old_floor)
    monkeypatch.setattr(H, 'LOWCONF_PASSES', 1)
    hit = []

    def fake(prompt, timeout):
        if 'FIXTURE ADJUDICATION' in prompt:
            return json.dumps({'adds': [], 'remove_fixtures': []})
        out = []
        for pid, p in _picks_of(prompt).items():
            alt = next((a['type_key'] for a in p.get('alternatives') or [] if a.get('lowconf_ok')), None)
            if (p.get('leg') or {}).get('slip') == 'LOWCONF' and alt and not hit:
                hit.append(pid)
                out.append({'pickId': pid, 'verdict': 'MODIFY', 'to': alt, 'evidence': ['model.sd'], 'note': 'swap'})
            else:
                out.append({'pickId': pid, 'verdict': 'KEEP', 'evidence': [], 'note': 'ok'})
        return json.dumps({'verdicts': out})
    _s, _sl, m = _run(tmp_path, _lowconf_snap(), 'lc', analyst='on', fake=fake)
    info = m['analyst'].get('lowconf') or {}
    assert hit and info['passes'] == 1 and info['swaps'] == 0 and info['removed'] == 1 and not info['unreviewed']
    assert hit[0].split('|')[0] not in {l['eventId'] for l in m['slips']['LOWCONF']}
    vs = m['analyst']['verdicts']
    for l in m['slips']['LOWCONF']:
        assert vs[f"{l['eventId']}|{l['type_key']}"]['source'] == 'llm'
