"""[2026-11-04 no-selection audit] Regression tests for the 110 'Analysed matches with no selection' fixes:
thin filter on team history, NB II as a senior league, goal rows 6-10, and the coverage floor (every analysed no-pick
fixture shows its best considered market with the numbers and one plain reason; never a '—' row, never NOT_SELECTED).

Run: python -m pytest tools/test_hfpts_coverage_floor.py -q
"""
import copy
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from tools import hfpts_selection_engine as H  # noqa: E402
from tools.test_hfpts_selection_engine import (NOW, NOWT, _clean_state, core_v1_params_path, make_event, mkrow,  # noqa: E402,F401
                                               patrow, synthetic_snapshot, write_snap)

SNAP_1104 = Path(__file__).resolve().parents[1] / '.tmp' / 'sportybet_2026-11-04_snapshot.json'


@pytest.fixture
def directive(monkeypatch):
    """The production configuration: enrichment, allow-list and edge ceiling on."""
    for k in ('HFPTS_ENRICH', 'HFPTS_ALLOWLIST', 'HFPTS_EDGE_CEIL'):
        monkeypatch.delenv(k, raising=False)
    saved = dict(H.ENRICH_STATE)
    H.ENRICH_STATE.update(now=NOWT, slate_mu={}, gmu=None, lake={}, news={})
    yield
    H.ENRICH_STATE.clear(); H.ENRICH_STATE.update(saved)


def _goal_rows(n, start_day=19, month=10):
    return [{'venue': 'home', 'gf': 2.0, 'ga': 1.0, 'htGf': 1, 'htGa': 0, 'date': f'{start_day - i:02d}/{month:02d}/26'} for i in range(n)]


# =====================================================================  thin fixture
def test_league_phase_table_with_rich_history_is_not_thin(directive):
    """UCL league phase: the table says 3 games, the source holds 25-30 matches per team (Fenerbahce v Liverpool 11-04)."""
    e = make_event('sr:match:1', 'Fenerbahce', 'Liverpool', '2026-10-28T20:00:00Z', 3)
    e['stats']['standings'] = {'home': {'played': 3, 'gf': 4, 'ga': 3}, 'away': {'played': 3, 'gf': 6, 'ga': 2}}
    c = H.build_ctx(e)
    assert H.games_of_data(c) == (5 + 14, 5 + 14)
    assert H.thin_fixture(c) is False


def test_thin_basis_table_restores_the_old_rule(directive, monkeypatch):
    monkeypatch.setenv('HFPTS_THIN_BASIS', 'table')
    e = make_event('sr:match:1', 'Fenerbahce', 'Liverpool', '2026-10-28T20:00:00Z', 3)
    e['stats']['standings'] = {'home': {'played': 3}, 'away': {'played': 3}}
    assert H.thin_fixture(H.build_ctx(e)) is True


def test_genuinely_thin_side_stays_thin(directive):
    """History can only clear the flag: a side with 1 table game and 3 history rows is still thin."""
    e = make_event('sr:match:1', 'Kaya', 'Melbourne City', '2026-10-28T20:00:00Z', 3)
    e['stats']['standings'] = {'home': {'played': 1}, 'away': {'played': 1}}
    e['stats']['recentMatchDetails']['home'] = e['stats']['recentMatchDetails']['home'][:3]
    e['stats']['recentMatchDetails_long']['home'] = []
    assert H.thin_fixture(H.build_ctx(e)) is True


def test_no_table_five_rows_not_thin_is_unchanged(directive):
    """No table + 5 recent rows was 'not thin' under the old rule; the history basis never turns it thin."""
    e = make_event('sr:match:1', 'Leningradets', 'Ska-Khabarovsk', '2026-10-28T20:00:00Z', 3)
    e['stats'].pop('standings', None)
    e['stats']['recentMatchDetails_long']['away'] = []
    assert H.thin_fixture(H.build_ctx(e)) is False


# =====================================================================  non-senior regex
def test_nb_ii_is_a_senior_league_but_lech_ii_is_a_reserve_team(directive):
    e = make_event('sr:match:2', 'Szeged-Csanad Grosics Akademia', 'Bvsc-Zuglo', '2026-10-28T20:00:00Z', 3, league='NB II')
    assert H.build_ctx(e)['volatile'] is False
    r = make_event('sr:match:3', 'Zks Kluczevia Stargard', 'Lech II Poznan', '2026-10-28T20:00:00Z', 3, league='III Liga, Group 2')
    assert H.build_ctx(r)['volatile'] is True
    y = make_event('sr:match:4', 'Fenerbahce', 'Liverpool', '2026-10-28T20:00:00Z', 3, league='UEFA Youth League')
    assert H.build_ctx(y)['volatile'] is True


def _ent(listed, prof):
    return {'home': 'FC Porto', 'away': listed,
            'stats': {'entityMismatch': True, 'entityMismatchSides': ['away'], 'teamProfiles': {'away': prof}}}


def test_entity_gate_needs_the_sportradar_id_to_clear_a_youth_warning():
    """FC Porto v SSC Napoli U20 (11-04): Sportradar's U20 entity (uid 1177127) is named 'SSC Napoli' with suffix 'U20';
    senior Napoli is uid 2714 with no suffix. No uid in the profile = no proof = still excluded."""
    assert H.entity_gate(_ent('SSC Napoli U20', {'name': 'SSC Napoli'}))
    assert H.entity_gate(_ent('SSC Napoli U20', {'name': 'SSC Napoli', 'uid': 1177127, 'suffix': 'U20', 'sex': 'm'})) is None


def test_entity_gate_never_admits_a_real_mismatch():
    # a U20 listing with the SENIOR club's doc (uid 2714, no suffix): still a different team
    assert H.entity_gate(_ent('SSC Napoli U20', {'name': 'Napoli', 'uid': 2714, 'sex': 'm'}))
    # (a senior listing whose stats doc is the U20 side has equal names, so the name gate never flagged it; out of scope)
    # a women's listing with the men's club doc, and another club's youth side
    assert H.entity_gate(_ent('Everton FC Women', {'name': 'Everton', 'uid': 48, 'sex': 'm'}))
    assert H.entity_gate(_ent('Lazio U20', {'name': 'SSC Napoli', 'uid': 1177127, 'suffix': 'U20'}))
    # the women's doc proves a women's listing
    assert H.entity_gate(_ent('Everton FC Women', {'name': 'Everton', 'uid': 300, 'sex': 'f'})) is None


def test_entity_gate_reserve_suffix_proves_a_u21_listing():
    """Fleetwood Town v Leeds United U21 (11-24 EFL Trophy): Sportradar's doc is 'Leeds' uid 217974 suffix 'Reserve'."""
    reserve = {'name': 'Leeds', 'uid': 217974, 'suffix': 'Reserve', 'sex': 'm'}
    assert H.entity_gate(_ent('Leeds United U21', reserve)) is None
    assert H.entity_gate(_ent('Leeds United U23', reserve)) is None
    # no uid = no proof; a U19 listing is not a reserve side; another club's reserves stay flagged
    assert H.entity_gate(_ent('Leeds United U21', {'name': 'Leeds', 'suffix': 'Reserve'}))
    assert H.entity_gate(_ent('Leeds United U19', reserve))
    assert H.entity_gate(_ent('Burnley U21', reserve))
    # the senior Leeds doc (no suffix) never proves a U21 listing
    assert H.entity_gate(_ent('Leeds United U21', {'name': 'Leeds', 'uid': 2981, 'sex': 'm'}))


def test_scraper_team_profile_carries_uid_suffix_sex():
    import scrape_fixtures as S
    p = S._parse_team_profile({'team': {'_id': 1177127, 'name': 'SSC Napoli', 'suffix': 'U20', 'sex': 'm'}})
    assert p['uid'] == 1177127 and p['suffix'] == 'U20' and p['sex'] == 'm'
    p2 = S._parse_team_profile({'team': {'_id': 2714, 'name': 'Napoli', 'suffix': None, 'sex': 'm'}})
    assert p2['uid'] == 2714 and 'suffix' not in p2


def test_min_w_floor_is_1_5_market_floors_kept_and_reference_keeps_1_8(directive, monkeypatch):
    r = mkrow('e1', key='10|12', fam='Double Chance')
    assert H.w_floor(r) == 1.5
    assert H.w_floor(dict(r, fam='Win Either Half')) == 1.4
    monkeypatch.setenv('HFPTS_MIN_W', '1.8')
    assert H.w_floor(r) == 1.8 and H.w_floor(dict(r, fam='Win Either Half')) == 1.4
    monkeypatch.setenv('HFPTS_ENRICH', 'off')
    assert H.w_floor(r) == 1.8
    monkeypatch.delenv('HFPTS_MIN_W')
    assert H.w_floor(r) == 1.8          # the pure skill keeps the reference floor whatever the directive floor is


def test_why_rejected_names_the_markets_own_floor(directive):
    r = mkrow('e1', key='50|Yes', fam='Win Either Half')
    r.update(W=1.2, core_W=1.2)
    assert 'RELIABILITY(W<1.4)' in H.why_rejected(r)


def test_pattern_agreement_bar_is_70(directive, monkeypatch):
    r = patrow('e1')
    r['srcs'] = [{'name': f's{i}', 'p': 0.7 if i < 7 else 0.5, 'raw': 0.7 if i < 7 else 0.5, 'n': 5, 'w': 1.0, 'kind': 'freq'} for i in range(10)]
    assert H.pat_agree(r) == pytest.approx(0.7) and H.pat_agree_min() == 0.70
    monkeypatch.setenv('HFPTS_PAT_AGREE', '0.8')
    assert H.pat_agree_min() == 0.8


def test_renderer_reads_the_engines_agreement_bar():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'packages' / 'runtime' / 'scripts'))
    import render_directive as rd
    assert rd.HFPTS_AGREE_MIN == 0.70
    assert rd.hfpts_agree_min({'method': {'cfg': {'pat_agree_min': 0.75}}}) == 0.75
    assert rd.hfpts_agree_min({'_agree_min': 0.8}) == 0.8 and rd.hfpts_agree_min({}) == 0.70


# =====================================================================  goal rows 6-10
def test_goal_rows_6_to_10_join_the_team_form_rows(directive, monkeypatch):
    e = make_event('sr:match:5', 'Alpha', 'Beta', '2026-10-28T20:00:00Z', 3)
    e['stats']['recentMatchDetails_goals_long'] = {'home': _goal_rows(20, 14), 'away': _goal_rows(20, 14)}
    c = H.build_ctx(e)
    assert len(c['rows_home']) == 10 and len(c['rows_away']) == 10
    monkeypatch.setenv('HFPTS_FORM_ROWS', '5')
    assert len(H.build_ctx(e)['rows_home']) == 5


def test_goal_rows_raise_the_reliability_weight(directive):
    e = make_event('sr:match:5', 'Alpha', 'Beta', '2026-10-28T20:00:00Z', 3)
    base = {r['key']: r for r in H.price_fixture(H.build_ctx(e), 1.25, 2.5)}
    e2 = copy.deepcopy(e)
    e2['stats']['recentMatchDetails_goals_long'] = {'home': _goal_rows(20, 14), 'away': _goal_rows(20, 14)}
    more = {r['key']: r for r in H.price_fixture(H.build_ctx(e2), 1.25, 2.5)}
    k = '10|12'                                         # Double Chance Home or Away: the market that hit W < 1.8 most on 11-04
    assert k in base and k in more and more[k]['core_W'] > base[k]['core_W'] + 0.3


def test_stale_goal_rows_are_dropped_and_enrich_off_keeps_five(directive, monkeypatch):
    e = make_event('sr:match:5', 'Alpha', 'Beta', '2026-10-28T20:00:00Z', 3)
    e['stats']['recentMatchDetails_goals_long'] = {'home': _goal_rows(5, 20, 5), 'away': _goal_rows(20, 14)}   # May: > 120 days
    c = H.build_ctx(e)
    assert len(c['rows_home']) == 5 and len(c['rows_away']) == 10
    monkeypatch.setenv('HFPTS_ENRICH', 'off')
    assert len(H.build_ctx(e)['rows_away']) == 5


def test_scraper_goal_rows_skip_the_newest_five():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import scrape_fixtures as S
    ms = [{'result': {'home': i, 'away': 0}, 'periods': {'p1': {'home': 0, 'away': 0}}, 'teams': {'home': {'_id': 7}, 'away': {'_id': 9}},
           'time': {'date': f'{28 - i:02d}/10/26'}} for i in range(12)]
    doc = {'team': {'_id': 7}, 'matches': ms}
    recent = S._parse_recent_match_details(doc)
    longer = S._parse_recent_match_details(doc, n=20, skip=5)
    assert [r['gf'] for r in recent] == [0, 1, 2, 3, 4]
    assert [r['gf'] for r in longer] == [5, 6, 7, 8, 9, 10, 11]


# =====================================================================  coverage floor
def test_floor_stage_names_the_exact_numbers(directive):
    r = patrow('e1', key='10|12', fam='Double Chance', odds=1.30, freq=0.8, ps=0.76, pm=0.73)
    r.update(core_n_src=5, core_W=1.17, n_src=5, W=1.17, thin=False, women=False)
    st = H.floor_stages(r, H.load_slip_params())
    assert st[0][0] == 'RELIABILITY' and '1.17' in st[0][1] and '1.5 needed' in st[0][1]
    rec = H.floor_record(r, st)
    for k in ('odds', 'p', 'p_stats', 'p_mkt', 'fair', 'edge', 'ev', 'n_src', 'W', 'W_floor', 'reason_plain', 'stage'):
        assert rec[k] is not None, k
    assert rec['why_rejected'][0] == 'RELIABILITY' and 'NOT_SELECTED' not in rec['why_rejected']


def test_floor_picks_the_furthest_reaching_market(directive):
    a = patrow('e1', key='10|12', fam='Double Chance', odds=1.30)
    a.update(core_W=1.0, W=1.0)                         # stops at reliability
    b = patrow('e1', key='18|O|1.5', odds=1.40)
    b.update(thin=True)                                 # passes every gate, stops at the thin filter
    best, st = H.floor_candidate([a, b], H.load_slip_params())
    assert best is b and st[0][0] == 'THIN_FIXTURE'


def test_pipeline_every_no_pick_fixture_has_a_numbered_closest_market(tmp_path, directive):
    snap = synthetic_snapshot(6)
    for e in snap['events']:                            # a slate where the stats never beat the price: every fixture is a NO_BET
        for m in e['odds']['allMarkets']:
            for o in m['outcomes']:
                o['odds'] = f"{max(1.01, float(o['odds']) * 0.80):.2f}"
    p = write_snap(tmp_path / 's.json.gz', snap)
    _s, slate, method = H.run_pipeline('2026-10-28', None, [p], NOW, tmp_path / 'o', 'off')
    nb = [r for r in method['records'] if r['status'] == 'NO_BET']
    assert nb
    for r in nb:
        cc = r['no_bet']['closest_candidate']
        if cc is None:                                  # no allowed market at all: the detail says so in words
            assert 'SportyBet' in r['no_bet']['detail'] or 'outside' in r['no_bet']['detail']
            continue
        assert isinstance(cc['odds'], float) and cc['reason_plain'] and 'NOT_SELECTED' not in cc['why_rejected']
        assert 'gated legs exist but none survived' not in r['no_bet']['detail']
    cf = method['coverage_floor']
    assert cf['mode'] == 'slip' and cf['fixtures'] == sum(1 for r in nb if r['no_bet']['closest_candidate'])   # Q5 default: slip
    assert set(cf['policy_shadow']) == set(H.FLOOR_OPTIONS)
    assert len(cf['tier']) == len(method['slips']['LOWCONF'])


def test_lowconf_slip_is_booked_lower_confidence_and_safe(tmp_path, directive, monkeypatch):
    """[2026-11-04 owner decision Q5] The tier is the LOWCONF slip (default HFPTS_COVERAGE_FLOOR=slip): one leg per fixture, only
    fixtures with no leg in any other slip, inside 1.25-2.50, allowed markets, >= 4 sources, EV >= -6%, no women / youth; ranked by
    pattern score; never padded; no Core; never a PICK record; flagged lower confidence in slips_meta."""
    monkeypatch.setitem(H.CFG, 'min_odds', 1.25)     # this slate was tuned on the 1.25 floor (at 1.16 every fixture keeps a main leg)
    snap = synthetic_snapshot(8)
    for e in snap['events'][:4]:                        # half the slate a little shorter: some fixtures lose their pick, EV stays above -6%
        for m in e['odds']['allMarkets']:
            for o in m['outcomes']:
                o['odds'] = f"{max(1.01, float(o['odds']) * 0.94):.2f}"
    p = write_snap(tmp_path / 's.json.gz', snap)
    _s, _slate, method = H.run_pipeline('2026-10-28', None, [p], NOW, tmp_path / 'o', 'off',
                                        slip_params_path=core_v1_params_path(tmp_path))   # core-v1 rollback: "no Core" is LOWCONF_CORE == []
    lc = method['slips']['LOWCONF']
    assert lc, 'the tier should hold the fixtures the other slips left out'
    other = {l['eventId'] for k, v in method['slips'].items() if k not in ('LOWCONF', 'LOWCONF_CORE') for l in v}
    eids = [l['eventId'] for l in lc]
    assert len(eids) == len(set(eids)) and not (set(eids) & other)
    recs = {r['eventId']: r for r in method['records']}
    for l in lc:
        assert 1.25 <= l['odds'] <= 2.5 and H.is_allowed(l['sfpt']['key'])
        assert recs[l['eventId']]['status'] == 'NO_BET'
        assert recs[l['eventId']]['no_bet']['closest_candidate']['lower_confidence'] is True
        assert 'Lower confidence' in recs[l['eventId']]['no_bet']['detail']
    assert method['slips']['LOWCONF_CORE'] == [] and method['slips_meta']['LOWCONF']['lower_confidence'] is True
    assert method['slips_meta']['LOWCONF']['label'] == 'Lower confidence'
    cf = method['coverage_floor']
    assert cf['tier_slip'] == 'LOWCONF' and [t['eventId'] for t in cf['tier']] == eids
    assert all(not (set(t['why_rejected']) & H.FLOOR_HARD) for t in cf['tier'])
    sc = [t['pat_score'] for t in cf['tier']]
    assert sc == sorted(sc, reverse=True)


def test_lowconf_ok_refuses_the_booking_safety_failures(directive, monkeypatch):
    base = patrow('e1', key='18|O|2.5', odds=1.6)
    base.update(core_n_src=5, women=False, volatile=False)
    assert H.lowconf_ok(base)
    # owner 2026-11-09: the floor is 1.16 (was 1.25: odds 1.20 used to fail here); an underdog-guard block always fails
    for bad in (dict(base, odds=1.15), dict(base, odds=2.6), dict(base, women=True), dict(base, ud_block=True),
                dict(base, core_n_src=3), dict(base, ev=-0.07), dict(base, synthetic=True), dict(base, key='18|O|4')):
        assert not H.lowconf_ok(bad)
    assert not H.lowconf_ok(base, {'verdict': 'REMOVE'})
    assert H.lowconf_ok(dict(base, odds=1.16)) and H.lowconf_ok(dict(base, volatile=True))   # youth / reserve: Lower confidence only
    monkeypatch.setenv('HFPTS_LOWCONF_NONSENIOR', 'off')
    assert not H.lowconf_ok(dict(base, volatile=True))


def test_lowconf_empty_when_the_floor_is_report_only(tmp_path, directive, monkeypatch):
    monkeypatch.setenv('HFPTS_COVERAGE_FLOOR', 'report')
    p = write_snap(tmp_path / 's.json.gz', synthetic_snapshot(6))
    _s, _slate, method = H.run_pipeline('2026-10-28', None, [p], NOW, tmp_path / 'o', 'off')
    assert method['slips']['LOWCONF'] == [] and method['coverage_floor']['tier'] == []
    assert 'off' in method['slips_meta']['LOWCONF']['reason']


def test_floor_off_restores_the_old_closest(tmp_path, directive, monkeypatch):
    monkeypatch.setenv('HFPTS_COVERAGE_FLOOR', 'off')
    p = write_snap(tmp_path / 's.json.gz', synthetic_snapshot(6))
    _s, _slate, method = H.run_pipeline('2026-10-28', None, [p], NOW, tmp_path / 'o', 'off')
    assert method['coverage_floor'] == {'mode': 'off'}
    for r in method['records']:
        cc = (r.get('no_bet') or {}).get('closest_candidate')
        assert cc is None or set(cc) == {'type_key', 'why_rejected'}


@pytest.mark.skipif(not SNAP_1104.is_file(), reason='11-04 snapshot absent (copy it to .tmp/ to run)')
def test_1104_snapshot_ucl_fixtures_reach_the_board(tmp_path, directive):
    """Acceptance on the 11-04 snapshot: the thin-filter fix alone lifts the board from 20 to 34 fixtures, and every no-pick
    fixture carries a numbered best market."""
    _s, _slate, method = H.run_pipeline('2026-11-04', None, [str(SNAP_1104)], '2026-11-04T05:34:31Z', tmp_path / 'o', 'off')
    st = {r['eventId']: r for r in method['records']}
    picks = {f"{r['home']} v {r['away']}" for r in st.values() if r['status'] == 'PICK'}
    assert {'Borussia Dortmund v Betis', 'RB Leipzig v Man City', 'Lens v Como 1907'} <= picks
    assert sum(r['status'] == 'PICK' for r in st.values()) >= 30
    for r in st.values():
        if r['status'] == 'NO_BET':
            assert (r['no_bet']['closest_candidate'] or {}).get('odds') or 'outside' in r['no_bet']['detail']


def test_renderer_never_prints_a_dash_candidate_row():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'packages' / 'runtime' / 'scripts'))
    import render_directive as rd
    old = {'type_key': 'Over/Under Over 2.5', 'why_rejected': ['NOT_SELECTED']}
    html = rd._closest_cell(old, {'seven': True, 'P': rd.load_params(), 'hfpts': True}, {})
    assert '@ —' not in html and 'p —' not in html
    new = {'type_key': 'x', 'label': 'Over/Under - Over 2.5', 'odds': 1.45, 'p': 0.64, 'p_stats': 0.61, 'p_mkt': 0.65, 'fair': 0.65,
           'fair_odds': 1.54, 'edge': -0.04, 'ev': -0.07, 'n_src': 8, 'W': 2.1, 'W_floor': 1.8, 'stage_plain': 'stats do not beat the price',
           'reason_plain': 'stats give 61%, the price says 65%', 'reasons_plain': ['stats give 61%, the price says 65%'], 'why_rejected': ['STATS_NOT_ABOVE_PRICE']}
    html = rd._closest_cell(new, {'seven': True, 'P': rd.load_params(), 'hfpts': True}, {})
    assert 'Over 2.5 @ 1.45' in html and '—' not in html and 'reliability 2.10 (needs 1.80)' in html
