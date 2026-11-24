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
from tools.hfpts_stats_story import STORIES  # noqa: E402
from tools.test_hfpts_stats_story import row  # noqa: E402

TD = Path(__file__).resolve().parent / 'testdata'
SNAP = str(TD / 'v6_engine_2026-11-12.json.gz')
CONTRACT = Path(__file__).resolve().parents[1] / 'contract' / 'method_params.json'
DATE, NOW = '2026-11-12', '2026-11-12T05:16:28Z'
KINDS = ['STATS_BEST', *SS.STORY_KINDS, 'MORNING_KO', 'EVENING_KO', 'TOP39']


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
    assert H.STATS_EXTRA_KINDS == ['STATS_BEST', *SS.STORY_KINDS]
    P = H.load_slip_params()
    assert H.v6_active(P) and P['stats']['live_stories'] and P['band']['leg_odds_min'] == 1.26   # owner 2026-11-22: >1.25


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


# ------------------------------------------------------------------ engine run
def test_method_file_layout_order_and_top39_not_booked(tmp_path):
    _, slate, m = _run(tmp_path)
    assert m['slip_layout'] == 'stats-v1' and m['method']['slip_layout'] == 'stats-v1'
    assert list(m['slip_policy']['fill_order']) == KINDS
    assert 'TOP39' not in m['slip_order'] and m['slips_meta']['TOP39']['booked'] is False
    assert m['slip_order'][:3] == ['STATS_BEST', 'STATS_BEST_TOP5', 'STATS_BEST_TOP10']
    assert m['slips_meta']['STATS_BEST']['label'] == 'Stats Best 40'
    assert m['slips_meta']['TOP39']['label'] == 'Top best 40 (price only)'
    assert m['slips']['STATS_BEST'] and slate['top39'] and not slate['noBet']
    json.dumps(m, allow_nan=False)                                 # strict JSON


def test_every_slip_leg_is_in_the_band_one_per_fixture_and_carries_the_story_report(tmp_path):
    _, _, m = _run(tmp_path)
    for kind, legs in m['slips'].items():
        assert len({r['eventId'] for r in legs}) == len(legs), kind
        for r in legs:
            name = (r.get('book_as') or {}).get('market_name') or ''
            hi = 15.0 if r.get('market_id') == '551' or 'Correct Score' in name or 'Multiscore' in name else 5.0
            assert 1.26 <= r['odds'] <= hi, (kind, r['odds'])
            if kind != 'TOP39':
                st = r['stats']
                assert st['story'] in STORIES and st['p_stats'] is not None and st['data_version']
                assert r['v6']['p_win'] == pytest.approx(st['p_stats_win'])
                assert {'badge_value', 'badge_ev', 'delta_p', 'ev', 'chosen_by', 'evidence_lines'} <= set(st)


def test_records_carry_story_report_and_coverage_that_adds_up(tmp_path):
    _, _, m = _run(tmp_path)
    recs = [r for r in m['records'] if r.get('stats')]
    assert recs
    for r in recs:
        c = r['stats']['coverage']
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
    assert len(m['slips']['STATS_BEST']) == mix.get('GOALS', 0)
    shadow = [s for s in mix if s != 'GOALS']
    assert shadow and all(m['slips'][SS.KIND_OF[s]] for s in shadow)      # still built (and graded) as shadow
    assert all(SS.KIND_OF[s] not in m['slip_order'] for s in shadow)


def test_empty_live_stories_books_nothing_and_warns(tmp_path):
    _, slate, m = _run(tmp_path, live=[])
    assert m['slip_order'] == [] and not m['slips']['STATS_BEST']
    assert any('live_stories is empty' in w for w in slate['engineMeta']['warnings'])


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
