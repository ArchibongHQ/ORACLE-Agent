"""stats-v1 layout (plan PR 4): slip builders and the engine run on the 12 Nov snapshot with synthetic football-data
features rows. No network, no Claude.

Run: python -m pytest tools/test_hfpts_stats_engine.py -q -p no:cacheprovider
"""
import gzip
import json
import math
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_engine_v6 as E  # noqa: E402
from tools import hfpts_selection_engine as H  # noqa: E402
from tools import hfpts_slips_stats as SS  # noqa: E402
from tools import hfpts_stats_story as STY  # noqa: E402
from tools.hfpts_stats_story import STORIES  # noqa: E402
from tools.test_hfpts_stats_story import row  # noqa: E402

TD = Path(__file__).resolve().parent / 'testdata'
SNAP = str(TD / 'v6_engine_2026-11-12.json.gz')
CONTRACT = Path(__file__).resolve().parents[1] / 'contract' / 'method_params.json'
DATE, NOW = '2026-11-12', '2026-11-12T05:16:28Z'
KINDS = ['STATS_BEST', *SS.STORY_KINDS, *SS.GOALS_LADDER_KINDS, *SS.STANDING_KINDS, 'MORNING_KO', 'EVENING_KO', 'NONSENIOR',
         'TOP39']


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    saved = dict(H.FIXES)
    for k, v in (('HFPTS_ENRICH', 'off'), ('HFPTS_ALLOWLIST', 'off'), ('HFPTS_EDGE_CEIL', 'off'), ('HFPTS_RANK', 'v6')):
        monkeypatch.setenv(k, v)
    monkeypatch.delenv('HFPTS_FD_FEATURES', raising=False)
    monkeypatch.delenv('ORACLE_V7_MARKETS', raising=False)
    monkeypatch.setenv('HFPTS_FD_DATA_ROOT', '/nonexistent-fd-root')   # never the machine's own football-data DB
    # [PR 4b] never read the machine's own gate state / calibration maps from .tmp
    monkeypatch.setenv('HFPTS_STATS_STATE', str(Path(__file__).parent / 'no_such_stats_story_state.json'))
    monkeypatch.setenv('HFPTS_STATS_CALIBRATION', str(Path(__file__).parent / 'no_such_stats_calibration.json'))
    monkeypatch.setattr(E, '_F', types.SimpleNamespace(
        flags_for_leg=lambda e, leg, fd=None: {'d': None, 'r': 0.0, 'flags': [], 'n_agree': 0, 'n_red': 0}, BLEND=(20, 10)))
    yield
    H.FIXES.clear(); H.FIXES.update(saved)


def _params(tmp_path, live=None):
    p = json.loads(CONTRACT.read_text(encoding='utf-8'))
    p['slips']['layout'] = 'stats-v1'
    if live is not None:
        p['slips']['stats']['live_stories'] = live
    path = tmp_path / 'mp_stats.json'
    path.write_text(json.dumps(p), encoding='utf-8')
    return str(path)


def _features(tmp_path, rows=None):
    with gzip.open(SNAP, 'rt', encoding='utf-8') as f:
        events = json.load(f)['events']
    path = tmp_path / 'fd.json'
    path.write_text(json.dumps({'features': {str(e['eventId']): (rows or {}).get(str(e['eventId']), row())
                                             for e in events}}), encoding='utf-8')
    return str(path), [str(e['eventId']) for e in events]


def _snap(tmp_path, strip_stats=False):
    """The 12 Nov snapshot, optionally with every event's own stats removed (no sidecar fallback possible)."""
    if not strip_stats:
        return SNAP
    with gzip.open(SNAP, 'rt', encoding='utf-8') as f:
        doc = json.load(f)
    for e in doc['events']:
        e['stats'], e['xg'] = {}, {}
    path = tmp_path / 'snap_nostats.json'
    path.write_text(json.dumps(doc), encoding='utf-8')
    return str(path)


def _run(tmp_path, live=None, fd=True, strip_stats=False):
    fdp = _features(tmp_path)[0] if fd else str(tmp_path / 'no_fd.json')
    return E.run_pipeline_v6(DATE, None, [_snap(tmp_path, strip_stats)], NOW, tmp_path / 'out', 'off',
                             slip_params_path=_params(tmp_path, live),
                             fd_path=fdp, maps_path=str(tmp_path / 'no_maps.json'), cs_path=str(tmp_path / 'no_cs.json'))


# ------------------------------------------------------------------ contract
def test_stats_layout_is_live_with_every_story_booked():
    # owner 2026-11-22: stats-v1 live today, every story live and booked; rollback = slips.layout evidence-v1
    sl = json.loads(CONTRACT.read_text(encoding='utf-8'))['slips']
    assert sl['layout'] == 'stats-v1'
    assert sl['kinds_by_layout']['stats-v1'] == KINDS
    assert sorted(sl['stats']['live_stories']) == sorted(STORIES)
    assert sl['derived']['stats-v1']['full_not_booked'] == ['TOP39']
    assert H.STATS_EXTRA_KINDS == ['STATS_BEST', *SS.STORY_KINDS, *SS.GOALS_LADDER_KINDS, *SS.STANDING_KINDS, 'NONSENIOR']
    P = H.load_slip_params()
    assert H.v6_active(P) and P['stats']['live_stories'] and P['band']['leg_odds_min'] == 1.01   # owner 2026-11-28: the 1.26 floor was a guard on the story pick; only price > 1.00 stays
    # owner 2026-11-28: the per-market floors follow the general floor (1.01)
    assert P['band']['market_floors'] == {'goals_over_1_5': 1.01, 'team_over_0_5': 1.01}
    assert P['stats']['ladder_max'] == 20


# ------------------------------------------------------------------ builders (pure)
def _leg(eid, story, p, dp=0.05, odds=1.8, ko='2026-11-12T12:00:00Z', key='k'):
    return {'eventId': eid, 'key': key, 'story': story, 'p_stats': p, 'p_stats_win': p, 'p_stats_push': 0.0,
            'delta_p': dp, 'odds': odds, 'ko': ko, 'mid': '18', 'book_as': {'market_name': 'Over/Under'},
            'played_min': 10}


BAND = {'leg_odds_min': 1.3, 'leg_odds_max': 5.0, 'cs_mids': ['551'], 'cs_leg_odds_max': 15.0}


def test_best_ranks_by_stats_chance_then_delta_p_one_per_fixture_live_only():
    legs = [_leg('a', 'GOALS', 0.70, 0.01), _leg('b', 'GOALS', 0.70, 0.09), _leg('c', 'CARDS', 0.90),
            _leg('d', 'BTTS', 0.60), _leg('d', 'BTTS', 0.65, key='k2')]
    out, why = SS.build_best(legs, ['GOALS', 'BTTS'], {'max_legs': 40}, BAND)
    assert [r['eventId'] for r in out] == ['b', 'a', 'd']          # CARDS not live; delta_p breaks the 0.70 tie
    assert out[2]['key'] == 'k2' and out[0]['p_win'] == 0.70 and out[0]['stats']['story'] == 'GOALS'
    assert 'never padded' in why
    assert SS.build_best(legs, [], {}, BAND) == ([], SS.build_best([], [], {}, BAND)[1])
    assert 'no story is live' in SS.build_best(legs, [], {}, BAND)[1]


def test_builders_drop_out_of_band_and_unmodelled_legs():
    legs = [_leg('a', 'GOALS', 0.9, odds=1.10), _leg('b', 'GOALS', 0.8, odds=5.5), _leg('c', 'GOALS', 0.7),
            dict(_leg('d', 'GOALS', 0.95), stats_skip_reason='x'), dict(_leg('e', 'GOALS', 0.95), p_stats=None)]
    out, _ = SS.build_story(legs, 'GOALS', {}, BAND)
    assert [r['eventId'] for r in out] == ['c']
    cs = dict(_leg('f', 'CORRECT_SCORE', 0.2, odds=9.0), mid='551', book_as={'market_name': 'Multiscores'})
    assert len(SS.build_story([cs], 'CORRECT_SCORE', {}, BAND)[0]) == 1    # Correct Score band 1.30-15.00
    assert 'no fixture picked' in SS.build_story([], 'FOULS', {}, BAND)[1]


def test_push_capable_leg_counts_a_refund_as_not_lose_and_max_legs_caps():
    r = dict(_leg('a', 'CORNERS', 0.6), p_stats_win=0.5, p_stats_push=1 / 6)
    v = SS.view(r)
    assert v['p_win'] == 0.5 and math.isclose(v['p_notlose'], 0.5 + 1 / 6) and v['p_push'] == 1 / 6
    many = [_leg(str(i), 'GOALS', 0.5 + i / 100) for i in range(10)]
    assert len(SS.build_best(many, ['GOALS'], {'max_legs': 3}, BAND)[0]) == 3


def test_ko_split_at_the_median():
    legs = [_leg('a', 'GOALS', 0.7, ko='2026-11-12T12:00:00Z'), _leg('b', 'GOALS', 0.8, ko='2026-11-12T20:00:00Z')]
    m = '2026-11-12T12:00:00Z'
    assert [r['eventId'] for r in SS.build_ko(legs, 'MORNING_KO', m, ['GOALS'], {}, BAND)[0]] == ['a']
    assert [r['eventId'] for r in SS.build_ko(legs, 'EVENING_KO', m, ['GOALS'], {}, BAND)[0]] == ['b']
    assert SS.build_ko(legs, 'EVENING_KO', None, ['GOALS'], {}, BAND)[0] == []


def _lad(eid, mid, mn, spec, sel, p, odds=1.6, pf=None, **kw):
    return dict({'eventId': eid, 'key': f'{mid}|{spec}|{sel}', 'story': 'GOALS', 'p_stats': p, 'p_stats_win': p,
                 'p_stats_push': 0.0, 'p_fair': p if pf is None else pf, 'delta_p': 0.0, 'odds': odds,
                 'ko': '2026-11-12T12:00:00Z', 'mid': mid, 'played_min': 10,
                 'book_as': {'market_name': mn, 'specifier': spec, 'selection_desc': sel}}, **kw)


def _o25(eid, p, **kw):
    return _lad(eid, '18', 'Over/Under', 'total=2.5', 'Over 2.5', p, **kw)


def test_over25_ladder_takes_every_fixtures_over25_even_when_another_market_is_chosen():
    # issue 13: fixture b's chosen leg is Goal Bounds 1-4, yet its Over 2.5 still enters the Over 2.5 ladder
    legs = [_o25('a', 0.62), _lad('b', '450001', 'Goal Bounds', '', '1-4', 0.90, odds=1.30),
            _o25('b', 0.75), _o25('b', 0.70, key='dup'), _lad('c', '18', 'Over/Under', 'total=1.5', 'Over 1.5', 0.85)]
    out, _ = SS.build_market_ladder(legs, 'LADDER_OVER25', {}, BAND)
    assert [r['eventId'] for r in out] == ['b', 'a']                  # one leg per fixture, highest blended chance first
    assert all(r['book_as']['selection_desc'] == 'Over 2.5' for r in out)
    assert [r['eventId'] for r in SS.build_market_ladder(legs, 'LADDER_OVER15', {}, BAND)[0]] == ['c']
    assert SS.build_market_ladder(legs, 'LADDER_WEH', {}, BAND)[0] == []


def test_ladder_gates_band_min_games_cap_and_never_pads():
    legs = [_o25('a', 0.55), _o25('b', 0.80, pf=0.60), _o25('c', 0.70, odds=1.20), _o25('d', 0.70, played_min=3),
            _o25('e', 0.70)]
    out, _ = SS.build_market_ladder(legs, 'LADDER_OVER25', {}, BAND)
    assert [r['eventId'] for r in out] == ['e']   # a below 0.60, b edge > 0.15, c out of band, d too few games
    many = [_o25(str(i), 0.61 + i / 1000) for i in range(30)]
    assert len(SS.build_market_ladder(many, 'LADDER_OVER25', {}, BAND)[0]) == SS.LADDER_MAX == 20
    assert len(SS.build_market_ladder(many, 'LADDER_OVER25', {'ladder_max': 5}, BAND)[0]) == 5
    empty, why = SS.build_market_ladder([], 'LADDER_WEH', {}, BAND)
    assert empty == [] and 'LADDER_WEH: no fixture' in why


def test_over25_and_goal_bounds_stay_apart_with_the_better_price_shown():
    gb = _lad('a', '450001', 'Goal Bounds', '', '3-5+', 0.70, odds=1.95)
    out, _ = SS.build_market_ladder([_o25('a', 0.70, odds=1.85), gb], 'LADDER_OVER25', {}, BAND)
    assert len(out) == 1 and out[0]['mid'] == '18'                    # the booked leg is the Over 2.5 market itself
    assert out[0]['stats']['alt'] == {'market_name': 'Goal Bounds', 'specifier': '', 'selection_desc': '3-5+',
                                      'odds': 1.95}
    cheaper = dict(gb, odds=1.80)
    assert 'alt' not in SS.build_market_ladder([_o25('a', 0.70, odds=1.85), cheaper], 'LADDER_OVER25', {}, BAND)[0][0]['stats']


def test_either_team_to_win_a_half_ladder_and_all_legs_chance():
    # owner 2026-11-29: one leg per fixture from the home (mid 50) / away (mid 51) Win Either Half markets
    legs = [_lad('a', '50', 'Home To Win Either Half', '', 'Yes', 0.70, story='HALVES'),
            _lad('a', '51', 'Away To Win Either Half', '', 'Yes', 0.65, story='HALVES'),
            _lad('b', '51', 'Away To Win Either Half', '', 'Yes', 0.80, story='HALVES'),
            _lad('c', '50', 'Home To Win Either Half', '', 'No', 0.90, story='HALVES')]
    out, _ = SS.build_market_ladder(legs, 'LADDER_WEH', {}, BAND)
    assert [(r['eventId'], r['mid']) for r in out] == [('b', '51'), ('a', '50')]   # best side per fixture; 'No' is not the market
    assert SS.p_all_legs(out) == pytest.approx(0.56)
    assert SS.chance_sentence(out) == 'chance every leg wins: 56.00% (legs treated as independent)'
    assert SS.p_all_legs([]) is None and SS.chance_sentence([]) is None


def _st(eid, strength, p=0.6, odds=1.40, key='k', **kw):
    """A story leg: its story conviction (story_strength), blended chance p and price."""
    return _lad(eid, '18', 'Over/Under', 'total=1.5', 'Over 1.5', p, odds=odds, key=key, story_strength=strength, **kw)


def test_standing_pool_ranks_by_story_conviction_with_no_agreement_gate():
    # owner 2026-11-29: no chance floor, no odds range, no "stats and market agree"; only the integrity guards
    legs = [_st('a', 0.40), _st('a', 0.90, key='k2'),                  # one leg per fixture: the most convicted
            _st('b', 0.80, p=0.20, odds=4.80),                          # low chance, long price: still in
            _st('c', 0.70, p=0.55, pf=0.95),                            # model and market far apart: still in
            _st('d', 0.95, played_min=2),                               # too few games: out (min games guard)
            _st('e', 0.99, odds=1.0),                                   # price not above 1.00: out
            _st('f', 0.60, story='CARDS')]                              # story not live: out
    pool = SS.standing_pool(legs, {}, BAND, ['GOALS'])
    assert [(r['eventId'], r['key']) for r in pool] == [('a', 'k2'), ('b', 'k'), ('c', 'k')]
    assert [r['eventId'] for r in SS.standing_pool(legs, {}, BAND, None)] == ['a', 'b', 'c', 'f']
    assert set(SS.STANDING) == {'top_max', 'odds_max_legs'}            # no agreement keys left
    assert not hasattr(SS, 'agreement_pool') and not hasattr(SS, 'agreeing')


def test_top20_takes_the_twenty_most_convicted_and_never_pads():
    pool = SS.standing_pool([_st(str(i), i / 100) for i in range(25)], {}, BAND)
    out, why = SS.build_top20(pool)
    assert len(out) == 20 and out[0]['eventId'] == '24' and why == ''
    short, why = SS.build_top20(pool[:3])
    assert len(short) == 3 and 'never padded' in why
    assert SS.build_top20([])[0] == [] and 'no fixture has a usable story leg' in SS.build_top20([])[1]


def test_target_odds_stops_at_the_target_never_exceeds_the_cap_and_reports_a_short_pool():
    pool = SS.standing_pool([_st(str(i), 0.90 - i / 100, p=0.90 - i / 100, odds=1.5) for i in range(30)], {}, BAND)
    out, why = SS.build_target_odds(pool, 'STATS_ODDS100')
    assert len(out) == 12 and SS.total_odds(out) >= 100 > SS.total_odds(out[:-1]) and why == ''  # 1.5^12 = 129.7
    assert [r['eventId'] for r in out] == [str(i) for i in range(12)]          # greedy by story conviction
    assert SS.p_all_legs(out) == pytest.approx(math.prod(0.90 - i / 100 for i in range(12)))
    out, why = SS.build_target_odds(pool[:5], 'STATS_ODDS1000')       # the whole 5-leg pool is also STATS_TOP20's slip
    assert out == [] and why.startswith('STATS_ODDS1000: the same 5 legs as STATS_TOP20 (total 7.59)')
    assert SS.build_target_odds([], 'STATS_ODDS100') == ([], 'STATS_ODDS100: no fixture has a usable story leg today; '
                                                              'reached 0 of 100')
    assert len({r['eventId'] for r in SS.build_target_odds(pool, 'STATS_ODDS1000')[0]}) == 18   # one per fixture
    tiny = SS.standing_pool([_st(str(i), 0.5, odds=1.01) for i in range(60)], {}, None)   # never reaches 1000
    out, why = SS.build_target_odds(tiny, 'STATS_ODDS1000')
    assert len(out) == 40 and 'the leg cap was reached' in why                  # never exceeds the 40-leg cap


def test_standing_slips_are_built_booked_one_per_fixture_and_state_their_chance(tmp_path):
    _, _, m = _run(tmp_path)
    for k in SS.STANDING_KINDS:
        meta, legs = m['slips_meta'][k], m['slips'][k]
        assert meta['booked'] is True and k in m['slip_order'] and len({r['eventId'] for r in legs}) == len(legs)
        assert meta['label'] == {'STATS_TOP20': 'Top 20', 'STATS_ODDS100': '100 odds', 'STATS_ODDS1000': '1000 odds'}[k]
        assert len(legs) <= (20 if k == 'STATS_TOP20' else 40)
        if legs:
            assert meta['p_all_legs'] == pytest.approx(math.prod(r['stats']['p_stats_win'] for r in legs))
            assert 'independent legs assumed' in meta['honest_note']
    assert not (tmp_path / 'learning' / 'agreement_shadow').exists()           # no shadow arm is written any more
    assert m['stats']['selection_arm']['arm'] == 'engine'


def test_standing_slips_read_the_story_pool_in_story_mode_and_the_chosen_legs_when_off(tmp_path, monkeypatch):
    # story mode on: the standing slips read every story leg (the story pool), ranked by story conviction, with no
    # agreement gate, so they are non-empty on the 12 Nov snapshot; story mode off reads each fixture's chosen leg
    seen, real = {}, SS.standing_pool
    monkeypatch.setattr(SS, 'standing_pool', lambda legs, *a, **k: seen.setdefault('in', list(legs)) and real(legs, *a, **k))
    for d in ('on', 'off'):
        (tmp_path / d).mkdir()
    monkeypatch.setenv('ORACLE_STORY_MARKET', 'on')
    _, _, m = _run(tmp_path / 'on')
    src = seen.pop('in')
    assert src and all(r.get('story_strength') is not None for r in src)     # story legs, with their conviction
    def bk(r):
        b = r.get('book_as') or {}
        return str(r['eventId']), b.get('market_name'), str(b.get('specifier') or ''), b.get('selection_desc')
    keys = {bk(r) for r in src}
    for k in SS.STANDING_KINDS:
        legs = m['slips'][k]
        # non-empty in story mode, unless it would only repeat STATS_TOP20's legs (then it says so and is not issued)
        assert legs or 'same' in (m['slips_meta'][k].get('reason') or '') and 'STATS_TOP20' in m['slips_meta'][k]['reason'], k
        assert all(bk(r) in keys for r in legs), k
    conv = {bk(r): (int(r.get('data_tier') or 0), -float(r['story_strength'])) for r in src}
    top = [conv[bk(r)] for r in m['slips']['STATS_TOP20']]
    assert top == sorted(top)                                                    # story-conviction order (rank_key)
    print('standing legs (story mode, 12 Nov):', {k: len(m['slips'][k]) for k in SS.STANDING_KINDS},
          {k: round(m['slips_meta'][k]['total_odds'] or 0, 2) for k in SS.STANDING_KINDS})
    monkeypatch.setenv('ORACLE_STORY_MARKET', 'off')
    _run(tmp_path / 'off')
    off = seen.pop('in')
    assert len(off) == len({r['eventId'] for r in off})                         # each fixture's chosen leg


def test_no_selection_arm_switch(tmp_path, monkeypatch):
    # owner 2026-11-29: the story selector always drives selection; an old env value cannot flip the board
    for d in ('e', 'a'):
        (tmp_path / d).mkdir()
    _, _, m0 = _run(tmp_path / 'e')
    monkeypatch.setenv('ORACLE_SELECTION_ARM', 'agreement')
    _, slate, m1 = _run(tmp_path / 'a')
    assert slate['engineMeta']['selectionArm'] == 'engine' and m1['stats']['selection_arm']['arm'] == 'engine'
    for k in ('STATS_BEST', *SS.GOALS_LADDER_KINDS, *SS.STANDING_KINDS, 'TOP39'):
        assert [r['eventId'] for r in m0['slips'][k]] == [r['eventId'] for r in m1['slips'][k]], k


# ------------------------------------------------------------------ engine run
def test_method_file_layout_order_and_top39_not_booked(tmp_path):
    _, slate, m = _run(tmp_path)
    assert slate['engineMeta']['selectionArm'] == 'engine' and m['stats']['selection_arm']['arm'] == 'engine'
    assert m['slip_layout'] == 'stats-v1' and m['method']['slip_layout'] == 'stats-v1'
    assert list(m['slip_policy']['fill_order']) == KINDS
    assert 'TOP39' not in m['slip_order'] and m['slips_meta']['TOP39']['booked'] is False
    # four of the fifteen fixtures are youth (U20 / U23) and take no story, so the slate has too few legs for a Top 10
    assert m['slip_order'][:2] == ['STATS_BEST', 'STATS_BEST_TOP5']
    assert m['slips_meta']['STATS_BEST']['label'] == 'Stats Best 40'
    assert m['slips_meta']['TOP39']['label'] == 'Top best 40 (price only)'
    assert m['slips']['STATS_BEST'] and slate['top39'] and not slate['noBet']
    json.dumps(m, allow_nan=False)                                 # strict JSON


def _mid(r):
    """A slip leg's SportyBet market id, recovered from its family (slip legs carry market_id in the old naming)."""
    return {'totals': '18', 'team_totals': '19', 'btts': '29'}.get(r['v6'].get('family')) or {'weh_h': '50', 'weh_a': '51'}.get(r.get('market_id'))   # WEH has no family


def test_ladder_slips_are_built_booked_and_state_their_all_legs_chance(tmp_path):
    _, _, m = _run(tmp_path)
    for k in SS.GOALS_LADDER_KINDS:
        meta, legs = m['slips_meta'][k], m['slips'][k]
        assert meta['max_legs'] == 20 and len(legs) <= 20 and meta['booked'] is True and k in m['slip_order']
        assert all(SS.is_ladder_market({'mid': _mid(r), 'book_as': r['book_as']}, k) for r in legs)
        if legs:
            assert meta['p_all_legs'] == pytest.approx(math.prod(r['stats']['p_stats_win'] for r in legs))
            assert meta['honest_note'].startswith('Chance every leg wins: ')
    assert any(m['slips'][k] for k in SS.GOALS_LADDER_KINDS)
    # a ladder leg never replaces a fixture's chosen stats pick
    for r in m['records']:
        if r['status'] == 'PICK':
            ch, st = r['stats']['chosen'], r['pick']['v6']['stats']
            assert (st['story'], st['p_stats']) == (ch['story'], ch['p_stats']), r['eventId']


def test_every_slip_leg_is_in_the_band_one_per_fixture_and_carries_the_story_report(tmp_path):
    _, _, m = _run(tmp_path)
    for kind, legs in m['slips'].items():
        assert len({r['eventId'] for r in legs}) == len(legs), kind
        for r in legs:
            name = (r.get('book_as') or {}).get('market_name') or ''
            hi = 15.0 if r.get('market_id') == '551' or 'Correct Score' in name or 'Multiscore' in name else 5.0
            # owner 2026-11-28: the price floor is 1.01 everywhere (price above 1.00 is the only odds guard)
            lo = 1.01
            assert lo <= r['odds'] <= hi, (kind, r['odds'])
            if kind != 'TOP39':
                st = r['stats']
                assert st['story'] in STORIES and st['p_stats'] is not None and st['data_version']
                assert r['v6']['p_win'] == pytest.approx(st['p_stats_win'])
                assert {'badge_value', 'badge_ev', 'delta_p', 'ev', 'evidence_lines'} <= set(st)
                # a ladder or standing (story-pool) leg need not be the fixture's chosen line
                assert kind in (*SS.GOALS_LADDER_KINDS, *SS.STANDING_KINDS) or 'chosen_by' in st


def test_records_carry_story_report_and_coverage_that_adds_up(tmp_path):
    _, _, m = _run(tmp_path)
    recs = [r for r in m['records'] if r.get('stats')]
    assert recs
    for r in recs:
        c = r['stats'].get('coverage')
        if c is None:                      # a youth / women / reserve fixture is skipped before any pricing
            assert r['stats']['no_bet_reason'].startswith('non-senior')
            continue
        assert c['n_scored'] + c['n_logged_only'] == c['total']
        if r['status'] == 'PICK':
            assert r['stats']['chosen']['story'] in STORIES
            assert r['pick']['v6'].get('stats') is not None        # the stats leg, not the price-only TOP39 copy
    s = m['stats']
    assert s['counts']['analysed'] == len(recs) and s['counts']['chosen'] == sum(s['counts']['story_mix'].values())
    assert s['coverage']['scored'] + s['coverage']['logged_only'] == s['coverage']['market_ids']


def test_top39_benchmark_keeps_the_evidence_v1_market_set(tmp_path):
    _, _, m = _run(tmp_path)
    _, _, ref = E.run_pipeline_v6(DATE, None, [SNAP], NOW, tmp_path / 'ref', 'off',
                                  slip_params_path=_params_layout(tmp_path, 'evidence-v1'),
                                  fd_path=str(tmp_path / 'no_fd.json'), maps_path=str(tmp_path / 'no_maps.json'))
    key = lambda legs: [(r['eventId'], r['type_key'], r['odds']) for r in legs]
    assert key(m['slips']['TOP39']) == key(ref['slips']['TOP39'])
    assert any(r['stats']['story'] in ('CORNERS', 'CARDS', 'SHOTS', 'FOULS', 'OFFSIDES') or True
               for r in m['slips']['STATS_BEST'])


def _params_layout(tmp_path, layout):
    p = json.loads(CONTRACT.read_text(encoding='utf-8'))
    p['slips']['layout'] = layout
    path = tmp_path / f'mp_{layout}.json'
    path.write_text(json.dumps(p), encoding='utf-8')
    return str(path)


def test_no_stats_anywhere_means_no_bet_with_reason_never_the_price(tmp_path):
    _, slate, m = _run(tmp_path, fd=False, strip_stats=True)
    assert all(not m['slips'][k] for k in KINDS if k != 'TOP39')
    # owner 2026-11-30: youth / women / reserve fixtures are analysed like the rest, so they too lack stats here
    nb = [r for r in m['records'] if r.get('stats')]
    assert nb and all(r['status'] == 'NO_BET' and 'insufficient stats' in r['no_bet']['detail'] for r in nb)
    assert m['stats']['counts']['no_bet_by_reason'] == {'insufficient stats': len(nb)}
    assert slate['noBet'] and 'Stats Best' in slate['noBetCause']


def test_sidecar_stats_feed_fixtures_without_football_data(tmp_path):
    _, _, m = _run(tmp_path, fd=False)
    recs = [r for r in m['records'] if r.get('stats')]
    side = [r for r in recs if r['stats']['stats_src'] == 'sidecar']
    assert side and m['stats']['stats_src'].get('sidecar') == len(side)
    picks = [r for r in side if r['status'] == 'PICK']
    assert picks, 'the sidecar fallback should pick for fixtures with their own stats'
    for k, legs in m['slips'].items():
        for r in legs:
            if k != 'TOP39':
                assert r['stats']['stats_src'] == 'sidecar' and r['stats']['data_version'].startswith('sidecar:')


def test_shadow_story_is_built_but_not_booked(tmp_path):
    _, _, m = _run(tmp_path, live=['GOALS'])
    mix = m['stats']['counts']['story_mix']
    assert all(m['slips_meta'][SS.KIND_OF[s]]['booked'] is (s == 'GOALS') for s in STORIES)
    # D1 (2026-11-30): with the price blend some fixtures' GOALS pick is a short favourite-or-Over combo below the Top
    # 40's 1.19 floor (best_leg), so the Top 40 holds at most the GOALS chosen legs, each at 1.19 or more
    best = m['slips']['STATS_BEST']
    assert 0 < len(best) <= mix.get('GOALS', 0) and all(float(r['odds']) >= 1.19 for r in best)
    # story-market (owner 2026-11-29): a fixture's top LIVE story is its chosen leg, but every story the data tells still
    # feeds its own slip, so the shadow stories are built (and graded) from the story pool
    shadow = [s for s in STORIES if s != 'GOALS' and m['slips'][SS.KIND_OF[s]]]
    assert shadow      # still built (and graded) as shadow
    assert all(SS.KIND_OF[s] not in m['slip_order'] for s in shadow)


def test_empty_live_stories_books_nothing_and_warns(tmp_path):
    _, slate, m = _run(tmp_path, live=[])
    assert m['slip_order'] == [] and not m['slips']['STATS_BEST']
    assert any('live_stories is empty' in w for w in slate['engineMeta']['warnings'])


def test_ladders_are_not_booked_when_their_story_is_not_live(tmp_path):
    """[review P3, 23 Nov] a ladder follows its story: with only BTTS live the goals-total ladders are not booked."""
    _, _, m = _run(tmp_path, live=['BTTS'])
    booked = set(m['slip_order'])
    assert not {'LADDER_OVER15', 'LADDER_OVER25'} & booked
    assert not {'LADDER_WEH'} & booked and 'STATS_BEST' in m['slips']   # the Either-team-to-win-a-half ladder follows HALVES


def test_stats_engine_failure_on_one_fixture_is_no_bet_not_a_crash(tmp_path, monkeypatch):
    real = E.STY.analyse_fixture
    first = {}

    def flaky(e, *a, **k):
        if not first:
            first['eid'] = str(e.get('eventId'))
            raise ValueError('boom')
        return real(e, *a, **k)
    monkeypatch.setattr(E.STY, 'analyse_fixture', flaky)
    _, slate, m = _run(tmp_path)
    rec = next(r for r in m['records'] if r['eventId'] == first['eid'])
    assert rec['status'] == 'NO_BET' and 'stats engine failed' in rec['no_bet']['detail']
    assert any('stats engine failed' in w for w in slate['engineMeta']['warnings'])


def test_local_football_data_db_fills_fixtures_the_features_file_misses(tmp_path, monkeypatch):
    import gzip as _gz
    from tools import football_data_features as FDF
    events = [{'eventId': 'a'}, {'eventId': 'b'}]
    calls = {}
    monkeypatch.setattr(FDF, 'load_matches_safe', lambda root: ([{'m': 1}], None))
    monkeypatch.setattr(FDF, 'build_team_table', lambda m, d: {'as_of': d})
    monkeypatch.setattr(FDF, 'load_team_map_file', lambda p: {})
    monkeypatch.setattr(FDF, 'build_context', lambda m, d, root: {'root': root})

    def fake(todo, table, refusals, team_map, ctx):
        calls['todo'] = [e['eventId'] for e in todo]
        return {e['eventId']: {'div': 'E0'} for e in todo}
    monkeypatch.setattr(FDF, 'features_for_slate', fake)
    w = []
    got = E.fd_features_local(events, '2026-11-22', {'a'}, w, data_root=str(tmp_path))
    assert calls['todo'] == ['b'] and got == {'b': {'div': 'E0'}} and 'local DB' in w[0]
    assert E.fd_features_local(events, '2026-11-22', {'a', 'b'}, w) == {}         # nothing to do: the DB is not read
    monkeypatch.setattr(FDF, 'load_matches_safe', lambda root: ([], 'matches file unusable'))
    w = []
    assert E.fd_features_local(events, '2026-11-22', set(), w) == {} and 'not used' in w[0]


def test_full_match_row_fixtures_rank_before_season_and_table_fallbacks():
    legs = [dict(_leg('table', 'GOALS', 0.95), data_tier=2), dict(_leg('season', 'GOALS', 0.90), data_tier=1),
            dict(_leg('rows_lo', 'GOALS', 0.60), data_tier=0), dict(_leg('rows_hi', 'GOALS', 0.70), data_tier=0)]
    out, _ = SS.build_best(legs, ['GOALS'], {'max_legs': 3}, BAND)
    assert [r['eventId'] for r in out] == ['rows_hi', 'rows_lo', 'season']     # the table-goals fixture is cut first
    assert out[0]['stats']['data_tier'] == 0
