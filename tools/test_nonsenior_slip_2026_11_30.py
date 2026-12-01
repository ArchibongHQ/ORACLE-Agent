"""Women's, youth & reserve slip (owner 2026-11-30): "make women's, youth or reserve have its own separate booked slip
with all fixtures properly analyzed and selected the way all other fixtures are analyzed and selected. slip 50 max,
not quota."

Engine run on the 12 Nov snapshot (four U20 / U23 fixtures), the NONSENIOR builder, and the Board 2 section.
Run: python -m pytest tools/test_nonsenior_slip_2026_11_30.py -q -p no:cacheprovider
"""
import json

from tools import hfpts_slips_stats as SS
from tools import hfpts_story_board as SB
from tools import hfpts_story_market as SM
from tools import non_senior_rules as NSR
from tools import render_story_board as R
from tools.test_hfpts_stats_engine import CONTRACT, _env, _run  # noqa: F401  (_env: the autouse env fixture)

SENIOR_KINDS = ('STATS_BEST', 'STATS_BEST_TOP5', 'STATS_BEST_TOP10', *SS.STORY_KINDS, *SS.GOALS_LADDER_KINDS,
                *SS.STANDING_KINDS, 'MORNING_KO', 'EVENING_KO')


def _ns_eids(m):     # owner 2026-12-01: the NONSENIOR slip is the development + women_senior classes
    return {r['eventId'] for r in m['records'] if SM.classify_fixture(r)[0] in NSR.NONSENIOR_CLASSES}


def test_contract_books_nonsenior_with_a_50_leg_cap():
    sl = json.loads(CONTRACT.read_text(encoding='utf-8'))['slips']
    assert 'NONSENIOR' in sl['kinds_by_layout']['stats-v1'] and sl['booked']['NONSENIOR'] is True
    assert sl['stats']['nonsenior_max'] == 50 and sl['stats']['labels']['NONSENIOR'] == "Women's, youth & reserve"
    assert SS.nonsenior_max({}) == 50 and SS.nonsenior_max({'nonsenior_max': 7}) == 7


def test_non_senior_fixtures_are_analysed_and_picked_onto_nonsenior_only(tmp_path):
    _, _, m = _run(tmp_path)
    ns = _ns_eids(m)
    assert len(ns) == 4                                     # the four U20 / U23 fixtures of 12 Nov
    legs = m['slips']['NONSENIOR']
    assert legs and {r['eventId'] for r in legs} <= ns
    assert len({r['eventId'] for r in legs}) == len(legs)   # one leg per fixture
    meta = m['slips_meta']['NONSENIOR']
    assert meta['max_legs'] == 50 and meta['booked'] is True and 'NONSENIOR' in m['slip_order']
    assert meta['label'] == "Women's, youth & reserve"
    for r in legs:                                          # same story leg shape and guards as every story slip
        st = r['stats']
        assert st['story'] and st['p_stats'] is not None and 'chosen_by' in st and 1.0 < r['odds'] <= 15.0
    picks = {r['eventId']: r for r in m['records'] if r['status'] == 'PICK'}
    for r in legs:                                          # the slip leg is the fixture's PICK
        assert r['eventId'] in picks and 'NONSENIOR' in picks[r['eventId']]['pick']['slips']
    assert m['stats']['counts']['nonsenior_chosen'] >= len(legs)


def test_senior_slips_never_carry_a_non_senior_fixture(tmp_path):
    _, _, m = _run(tmp_path)
    ns = _ns_eids(m)
    for k in SENIOR_KINDS:
        assert not ({r['eventId'] for r in m['slips'].get(k) or []} & ns), k


def test_no_story_live_means_nonsenior_is_not_booked(tmp_path):
    _, _, m = _run(tmp_path, live=[])
    assert m['slips']['NONSENIOR'] == [] and m['slips_meta']['NONSENIOR']['booked'] is False


def _leg(eid, strength, tier=0, played=10, story='GOALS', odds=1.8):
    return {'eventId': eid, 'key': f'18|O|2.5|{eid}', 'story': story, 'story_strength': strength, 'data_tier': tier,
            'p_stats': 0.6, 'p_stats_win': 0.6, 'p_stats_push': 0.0, 'odds': odds, 'played_min': played,
            'mid': '18', 'book_as': {'market_name': 'Over/Under', 'selection_desc': 'Over', 'specifier': 'total=2.5'}}


def test_builder_caps_at_50_ranks_by_conviction_and_never_pads():
    legs = [_leg(f'e{i}', i / 100) for i in range(60)]
    out, why = SS.build_nonsenior(legs, ['GOALS'], {})
    assert len(out) == 50 and why == ''
    assert [r['eventId'] for r in out[:3]] == ['e59', 'e58', 'e57']      # strongest story first
    short, why = SS.build_nonsenior(legs[:3] + [_leg('thin', 0.99, played=2), _leg('dead', 0.98, story='CARDS')],
                                    ['GOALS'], {})
    assert [r['eventId'] for r in short] == ['e2', 'e1', 'e0']           # min games 5 and live story still apply
    assert 'never padded' in why
    assert SS.build_nonsenior([], ['GOALS'], {})[0] == []


def _board():
    ev = [{'eventId': 's1', 'home': 'Arsenal', 'away': 'Spurs', 'league': 'Premier League', 'kickoff_utc': '2026-12-01T15:00:00Z'},
          {'eventId': 'w1', 'home': 'Arsenal Women', 'away': 'Chelsea Women', 'league': "Women's Super League",
           'kickoff_utc': '2026-12-01T12:00:00Z'}]

    def leg(key, eid):
        return {'key': key, 'story': 'GOALS', 'story_name': 'GOALS_HIGH', 'story_label': 'High-scoring game',
                'story_strength': 0.8, 'p_stats': 0.6, 'p_fair': 0.55, 'odds': 1.7, 'selection': 'Over 2.5',
                'book_as': {'market_name': 'Over/Under', 'selection_desc': 'Over', 'specifier': 'total=2.5'},
                'rationale': f'Both sides score freely ({eid}).', 'key_data': {}, 'caveats': []}
    an = {'s1': {'chosen': leg('k1', 's1'), 'story_legs': []},
          'w1': {'chosen': leg('k2', 'w1'), 'story_legs': [], 'non_senior': True}}
    slips = {'STATS_BEST': [{'eventId': 's1', 'key': 'k1'}], 'NONSENIOR': [{'eventId': 'w1', 'key': 'k2'}]}
    return SB.build('2026-12-01', '2026-12-01T05:00:00Z', ev, an, {}, slips, 'm1', ['GOALS'])


def test_board_2_shows_non_senior_picks_with_rationale_in_their_own_section():
    b = _board()
    assert [x['eventId'] for x in b['nonsenior']] == ['w1'] and b['counts']['nonsenior'] == 1
    w = b['nonsenior'][0]
    assert w['rationale'] and w['slips'] == ['NONSENIOR'] and w['rank_nonsenior'] == 1
    assert all(x['eventId'] != 'w1' for f in b['families'] for x in f['fixtures'])   # off the senior ranking
    assert b['counts']['selected'] == 1 and not b['no_selection']
    html = R.render(b)
    assert "id='nonsenior'>Women's, youth &amp; reserve (1)" in html and 'Both sides score freely (w1).' in html
    assert 'Rank 1 of the women' in html and 'Youth, women' not in html
