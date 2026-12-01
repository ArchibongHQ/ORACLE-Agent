"""Fixture classes (owner 2026-12-01): no fixture is excluded by category. Each fixture is 'senior', 'development'
(U21 / U23 / youth / reserve) or 'women_senior', read from its competition; an unplaceable fixture is listed in the
board's review_queue and still analysed.

Replay data: tools/testdata/sportybet_2026-11-30_slim.json.gz = the 30 Nov SportyBet scrape (122 fixtures) with the
long allMarkets list cut to the main markets and the availability / injuries / weather blocks dropped (size).
Run: python -m pytest tools/test_fixture_class_2026_12_01.py -q -p no:cacheprovider
"""
import gzip
import json
from pathlib import Path

from tools import hfpts_engine_v6 as E
from tools import hfpts_story_board as SB
from tools import non_senior_rules as NSR
from tools.test_hfpts_stats_engine import CONTRACT, _env  # noqa: F401  (_env: the autouse env fixture)

SNAP30 = Path(__file__).resolve().parent / 'testdata' / 'sportybet_2026-11-30_slim.json.gz'


def _c(home, away, league):
    return NSR.classify({'home': home, 'away': away, 'league': league})


def test_womens_senior_international_friendly_is_women_senior():
    assert _c('Algeria', 'Nigeria', 'Int. Friendly Games W') == ('women_senior', None)
    assert _c('Fluminense FC RJ', 'CR Flamengo RJ', 'Carioca, Women') == ('women_senior', None)


def test_u23_womens_friendly_is_development():
    # the league string names an age grade (U23) as well as women: the age grade decides, so development
    assert _c('Germany', 'USA', 'U23 Friendly Games, Women') == ('development', None)
    assert _c('Wales', 'Israel', 'U19 European Championship, Women, Qualification') == ('development', None)


def test_b_team_in_a_senior_league_is_senior():
    assert _c('Real Oviedo', 'RC Celta Fortuna', 'LaLiga 2') == ('senior', None)
    assert _c('Agrobiznes Volochisk', 'FC Kolos Kovalivka 2', 'Persha Liga') == ('senior', None)
    assert _c('Foolad Khuzestan B FC', 'SaiPa FC', 'Azadegan League') == ('senior', None)


def test_pl2_saudi_u21_and_reserve_leagues_are_development():
    assert _c('Blackburn Rovers U21', 'Arsenal U21', 'U21 Premier League 2') == ('development', None)
    assert _c('AL Hilal (Ksa)', 'Al-Wehda', 'U21 Elite League') == ('development', None)
    assert _c('Jeugd Royal Francs Borains ', 'RFC Liege', 'U21 Pro League') == ('development', None)
    assert _c('Libertad Asuncion', 'Sportivo 2 de Mayo', 'Primera Division Reserve, Clausura') == ('development', None)
    # a competition with no marker where both sides are reserve teams (Singapore Premier League 2)
    assert _c('Young Lions Reserve', 'BG Tampines Rovers II', 'Premier League 2') == ('development', None)


def test_unplaceable_fixtures_go_to_review_with_a_provisional_class():
    cls, why = _c('Foo', 'Bar', '')
    assert cls == 'senior' and why == 'no competition name on the fixture'
    cls, why = _c('Peterborough United Lfc', 'Rugby Borough Women', 'FA Cup')
    assert cls == 'women_senior' and "one women's side" in why


def test_board_lists_review_queue_and_counts_by_class():
    ev = [{'eventId': 'a', 'home': 'Foo', 'away': 'Bar', 'league': '', 'kickoff_utc': '2026-12-01T15:00:00Z'},
          {'eventId': 'b', 'home': 'Arsenal U21', 'away': 'Spurs U21', 'league': 'U21 Premier League 2',
           'kickoff_utc': '2026-12-01T15:00:00Z'}]
    an = {'a': {'chosen': None, 'no_bet_reason': 'insufficient stats: venue matches home 0, away 0 (need 1)'},
          'b': {'chosen': None, 'no_bet_reason': 'insufficient stats: venue matches home 2, away 0 (need 1)'}}
    b = SB.build('2026-12-01', '2026-12-01T05:00:00Z', ev, an, {}, {}, 'm1', ['GOALS'])
    assert [r['eventId'] for r in b['review_queue']] == ['a'] and b['counts']['review_queue'] == 1
    assert b['counts']['counts_by_class'] == {'senior': 1, 'development': 1}
    assert b['counts']['no_selection_by_class'] == {'senior': {'Too little data': 1}, 'development': {'Too little data': 1}}
    assert b['counts']['no_selection_by_group'] == {'Too little data': 2}


def _replay(tmp_path):
    with gzip.open(SNAP30, 'rt', encoding='utf-8') as f:
        doc = json.load(f)
    blank = next(e for e in doc['events'] if e['home'] == 'Espanyol')
    blank['league'] = ''                                       # a synthetic unplaceable fixture
    snap = tmp_path / 'snap30.json'
    snap.write_text(json.dumps(doc), encoding='utf-8')
    p = json.loads(CONTRACT.read_text(encoding='utf-8'))
    p['slips']['layout'] = 'stats-v1'
    mp = tmp_path / 'mp.json'
    mp.write_text(json.dumps(p), encoding='utf-8')
    _, _, m = E.run_pipeline_v6('2026-11-30', None, [str(snap)], '2026-11-30T05:16:00Z', tmp_path / 'out', 'off',
                                slip_params_path=str(mp), fd_path=str(tmp_path / 'no_fd.json'),
                                maps_path=str(tmp_path / 'no_maps.json'), cs_path=str(tmp_path / 'no_cs.json'))
    board = json.loads((tmp_path / 'out' / 'story_board_2026-11-30.json').read_text(encoding='utf-8'))
    return doc['events'], blank, m, board


def test_30_nov_replay_every_fixture_has_a_selection_or_a_specific_reason(tmp_path):
    events, blank, m, b = _replay(tmp_path)
    c = b['counts']
    assert len(events) == c['fixtures'] == 122
    assert c['selected'] + c['nonsenior'] + c['no_selection'] == 122
    assert sum(c['counts_by_class'].values()) == 122
    assert c['counts_by_class'] == {'senior': 84, 'development': 34, 'women_senior': 4}
    for n in b['no_selection']:          # the reason names the missing data, never a category
        assert n['reason'] and n['group'] != 'Other' and 'senior' not in n['reason'], n
    assert sum(sum(g.values()) for g in c['no_selection_by_class'].values()) == c['no_selection']
    # the unplaceable fixture is queued for review and still analysed
    assert [r['eventId'] for r in b['review_queue']] == [blank['eventId']]
    rec = next(r for r in m['records'] if r['eventId'] == blank['eventId'])
    assert 'stats' in rec
    # every development / women_senior pick carries the data-quality caveat and sits off the senior ranking
    assert b['nonsenior'] and all(x['fixture_class'] in NSR.NONSENIOR_CLASSES for x in b['nonsenior'])
    for x in b['nonsenior']:
        assert NSR.CLASS_CAVEAT[x['fixture_class']] in x['caveats']
    senior = {x['eventId']: x for f in b['families'] for x in f['fixtures']}
    oviedo = next(e for e in events if e['home'] == 'Real Oviedo')
    assert senior[str(oviedo['eventId'])]['fixture_class'] == 'senior'
    ns_ids = {x['eventId'] for x in b['nonsenior']}
    assert {r['eventId'] for r in m['slips']['NONSENIOR']} <= ns_ids


def test_no_story_is_told_text_is_gone():
    root = Path(__file__).resolve().parents[1]
    needle = 'no story ' + 'is told'
    for p in [*root.glob('tools/**/*.py'), *root.glob('packages/*/src/**/*.ts'), *root.glob('contract/*.json')]:
        assert needle not in p.read_text(encoding='utf-8', errors='ignore'), p
