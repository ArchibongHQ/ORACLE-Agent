"""Tests for tools/hfpts_selection_engine.py (no network, no Claude).

Run: python -m pytest tools/test_hfpts_selection_engine.py -q
Frozen-snapshot tests use the read-only 2026-10-28 freeze and skip when it is absent.
"""
import collections
import copy
import datetime as dt
import gzip
import importlib.util
import json
import math
import os
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_selection_engine as H  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
REF_PATH = ROOT / 'tools' / 'hfpts_reference' / 'sfpt_reference.py'
FROZEN = Path(r'C:\Users\HP PC\Documents\ORACLE\ORACLE Agent\.tmp\frozen\2026-10-28')
FROZEN_SNAP = FROZEN / 'sportybet_2026-10-28_20261028T053700Z_ece9083baaa5.json.gz'
NOW = '2026-10-28T05:36:59.704Z'


def core_v1_params_path(d):
    """The live contract with slips.layout switched back to core-v1 (the documented rollback): for tests of core-v1
    behaviour (Full + _CORE slips) now that the contract runs ladder-v1."""
    p = json.loads((ROOT / 'contract' / 'method_params.json').read_text(encoding='utf-8'))
    p['slips']['layout'] = 'core-v1'
    out = Path(d) / 'method_params_core_v1.json'
    out.write_text(json.dumps(p), encoding='utf-8')
    return str(out)


def _ref():
    spec = importlib.util.spec_from_file_location('sfpt_reference', REF_PATH)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch):
    saved = dict(H.FIXES)
    monkeypatch.setenv('HFPTS_ENRICH', 'off')
    monkeypatch.setenv('HFPTS_ALLOWLIST', 'off')     # the directive's features have their own tests (directive_*); the rest pin the reference
    monkeypatch.setenv('HFPTS_EDGE_CEIL', 'off')
    monkeypatch.setenv('HFPTS_ALLOWLIST', 'off')     # directive features have their own tests (new_directive_*); these pin the reference
    monkeypatch.setenv('HFPTS_EDGE_CEIL', 'off')
    yield
    H.FIXES.clear(); H.FIXES.update(saved)


# =====================================================================  synthetic snapshot
def _mk(mid, name, outs, spec=None, desc=None):
    return {'id': mid, 'name': name, 'desc': desc or name, 'group': 'Main', 'specifier': spec,
            'outcomes': [{'id': str(i), 'desc': d, 'odds': f'{o:.2f}'} for i, (d, o) in enumerate(outs)]}


def make_event(eid, home, away, ko, seed=0, ah_reversed=False, corner_reversed=False, h2h_names=None, league='Premier Test'):
    rnd = random.Random(seed)
    def rows(side):
        out = []
        for i in range(5):
            gf, ga = rnd.choice([2, 3, 3, 4, 1]), rnd.choice([1, 1, 2, 0, 2])
            out.append({'venue': 'home' if (i + (side == 'away')) % 2 == 0 else 'away', 'gf': float(gf), 'ga': float(ga),
                        'htGf': min(gf, rnd.choice([0, 1, 1, 2])), 'htGa': min(ga, rnd.choice([0, 1])), 'date': f'{20 - i}/10/26'})
        return out
    long_ = {sd: [{'cf': rnd.choice([4, 5, 6, 7]), 'ca': rnd.choice([3, 4, 5]), 'date': 'x'} for _ in range(14)] for sd in ('home', 'away')}
    ah = [('Home (-0.5)', 1.85), ('Away (+0.5)', 1.95)]
    cor = [('Over 9.5', 1.85), ('Under 9.5', 1.85)]
    mk = [
        _mk('1', '1X2', [('Home', 1.80), ('Draw', 3.60), ('Away', 4.20)]),
        _mk('10', 'Double Chance', [('Home or Draw', 1.22), ('Home or Away', 1.30), ('Draw or Away', 2.00)]),
        _mk('18', 'Over/Under', [('Over 1.5', 1.28), ('Under 1.5', 3.40)], 'total=1.5'),
        _mk('18', 'Over/Under', [('Over 2', 1.45), ('Under 2', 2.60)], 'total=2'),
        _mk('18', 'Over/Under', [('Over 2.5', 1.75), ('Under 2.5', 2.00)], 'total=2.5'),
        _mk('18', 'Over/Under', [('Over 3.5', 2.80), ('Under 3.5', 1.40)], 'total=3.5'),
        _mk('29', 'GG/NG', [('Yes', 1.70), ('No', 2.05)]),
        _mk('16', 'Handicap', list(reversed(ah)) if ah_reversed else ah, 'hcp=-0.5', 'Asian Handicap -0.5'),
        _mk('16', 'Handicap', [('Home (-1)', 2.50), ('Away (+1)', 1.50)], 'hcp=-1', 'Asian Handicap -1'),
        _mk('68', '1st Half - Over/Under', [('Over 0.5', 1.33), ('Under 0.5', 3.10)], 'total=0.5'),
        _mk('19', 'Home O/U', [('Over 0.5', 1.15), ('Under 0.5', 4.50)], 'total=0.5', f'{home} Over/Under'),
        _mk('19', 'Home O/U', [('Over 1.5', 1.95), ('Under 1.5', 1.80)], 'total=1.5', f'{home} Over/Under'),
        _mk('50', 'Home To Win Either Half', [('Yes', 1.40), ('No', 2.75)]),
        _mk('59', 'Both Halves Under X.5', [('Yes', 3.20), ('No', 1.30)], 'total=1.5', 'Both Halves Under 1.5'),
        _mk('166', 'Corners - Over/Under', list(reversed(cor)) if corner_reversed else cor, 'total=9.5'),
        _mk('900300', 'Home Team Total Corners', [('Over 4.5', 1.70), ('Under 4.5', 2.00)], 'total=4.5'),
    ]
    hn, an = h2h_names or (home, away)
    sc = lambda: {'total': {'btts_rate': 0.6, 'failed_to_score_rate': 0.1, 'clean_sheet_rate': 0.2, 'goals_1h_avg': 0.9,
                            'goals_2h_avg': 1.2, 'conceded_1h_avg': 0.6, 'conceded_2h_avg': 0.7, 'scoring_1h_rate': 0.6,
                            'scored_avg': 2.1, 'conceded_avg': 1.3, 'matches': 10},
                  'home': {'btts_rate': 0.6, 'scored_avg': 2.3, 'conceded_avg': 1.1, 'matches': 5},
                  'away': {'btts_rate': 0.55, 'scored_avg': 1.9, 'conceded_avg': 1.5, 'matches': 5}}
    ou = lambda: {'total': {'over05_pct': 0.97, 'over15_pct': 0.85, 'over25_pct': 0.62, 'over35_pct': 0.35, 'played': 10},
                  'venue': {'over15_pct': 0.85, 'over25_pct': 0.6, 'played': 5}, 'ht_over05_pct': 0.78, 'sh_over05_pct': 0.85,
                  'matches': 10}
    return {
        'eventId': eid, 'home': home, 'away': away, 'league': league, 'leagueId': 'sr:tournament:1', 'kickoff_utc': ko,
        'odds': {'allMarkets': mk},
        'xg': {'home': {'xgf': 1.9, 'xga': 1.0, 'src': 'understat', 'n': 10}, 'away': {'xgf': 1.4, 'xga': 1.5, 'src': 'understat', 'n': 10}},
        'stats': {
            'form': {'home': {'name': hn, 'last5': 'WWDWL', 'w': 3, 'd': 1, 'l': 1, 'streak': 1},
                     'away': {'name': an, 'last5': 'LWDWL', 'w': 2, 'd': 1, 'l': 2, 'streak': -1}},
            'recentMatchDetails': {'home': rows('home'), 'away': rows('away')},
            'recentMatchDetails_long': long_,
            'overunder': {'home': ou(), 'away': ou()},
            'scoringConceding': {'home': sc(), 'away': sc()},
            'recentGoals': {'home': {'scored_avg': 2.2, 'conceded_avg': 1.2, 'n': 5}, 'away': {'scored_avg': 1.8, 'conceded_avg': 1.4, 'n': 5}},
            'h2h': {'matches': [{'home_team': hn, 'away_team': an, 'home_goals': 2, 'away_goals': 1, 'date': '2025'},
                                {'home_team': an, 'away_team': hn, 'home_goals': 1, 'away_goals': 3, 'date': '2024'},
                                {'home_team': hn, 'away_team': an, 'home_goals': 3, 'away_goals': 2, 'date': '2023'}]},
            'league': {'matches': 120, 'goals_ft_avg': 2.9, 'goals_p1_avg': 1.25, 'goals_p2_avg': 1.65,
                       'over': {'0.5': 0.95, '1.5': 0.8, '2.5': 0.58, '3.5': 0.32}, 'btts_rate': 0.55, 'btts_matches': 120, 'corners_avg': 10.1},
            'recentCorners': {'home': 6.0, 'away': 5.0}, 'recentCornersAgainst': {'home': 4.0, 'away': 4.5},
            'specialsRecent': {sd: {'n': 5, 'for': {'corners': 5.5}, 'against': {'corners': 4.2}} for sd in ('home', 'away')},
            'standings': {'home': {'pos': 3, 'points': 20, 'played': 10, 'gf': 21, 'ga': 11, 'w': 6, 'd': 2, 'l': 2}, 'tableSize': 20},
        },
        'availability': {'home': {'missing': 1, 'keyPlayerPresent': 1}},
    }


def synthetic_snapshot(n=14, extra=None):
    evs = []
    for i in range(n):
        h = 13 + (i % 9)
        evs.append(make_event(f'sr:match:{9000 + i}', f'Home{i} FC', f'Away{i} FC', f'2026-10-28T{h:02d}:{"30" if i % 2 else "00"}:00Z', seed=i))
    evs += extra or []
    return {'date': '2026-10-28', 'scraped_at': '2026-10-28T05:14:28Z', 'events': evs}


def write_snap(path, snap):
    with gzip.open(path, 'wt', encoding='utf-8') as f:
        json.dump(snap, f)
    return str(path)


def sig(r):
    return (r['eventId'], r['key'], r['odds'], round(r['p_comb'], 12), round(r['p_stats'], 12), round(r['p_mkt'], 12), round(r['sd'], 12), r['n_src'])


def _price_both(R, events_r, events_h, cut):
    rr, hh = [], []
    for e in events_r:
        if R.parse_ts(e['kickoff_utc']) > cut:
            rr += R.price_fixture(R.build_ctx(e), 1.25, 3.0)
    for e in events_h:
        if H.parse_ts(e['kickoff_utc']) > cut:
            hh += H.price_fixture(H.build_ctx(e), 1.25, 3.0)
    return rr, hh


def _select_sigs(mod, rows, mode):
    return [sig(r) for r in mod.select([r for r in rows if mod.passes(r, 1.25, 3.0)], mode, 40)]


# =====================================================================  parity
def test_parity_synthetic_all_fixes_off(tmp_path):
    R = _ref()
    for k in ('outcome_text', 'h2h_norm', 'dedup'):
        H.FIXES[k] = False
    snap = synthetic_snapshot(10, extra=[make_event('sr:match:1', 'Gamma', 'Delta', '2026-10-28T20:00:00Z', 99, ah_reversed=True,
                                                    corner_reversed=True, h2h_names=('GAMMA', 'delta'))])
    p = write_snap(tmp_path / 's.json.gz', snap)
    cut = H.parse_ts(NOW) + dt.timedelta(minutes=10)
    er, _ = R.load_snapshots([p]); eh, _ = H.load_snapshots([p])
    rr, hh = _price_both(R, er, eh, cut)
    assert [sig(r) for r in rr] == [sig(r) for r in hh] and len(rr) > 100
    for mode in ('candidates', 'acca'):
        assert _select_sigs(R, rr, mode) == _select_sigs(H, hh, mode)


def test_parity_synthetic_fixes_on_exact_differences(tmp_path):
    """With the fixes on, the ONLY priced rows that differ are those of the fixture planted with a
    reversed AH/corner order and differently-cased H2H names; the duplicate fixture is collapsed."""
    R = _ref()
    planted = make_event('sr:match:1', 'Gamma', 'Delta', '2026-10-28T20:00:00Z', 99, ah_reversed=True,
                         corner_reversed=True, h2h_names=('GAMMA', 'delta'))
    dup = make_event('sr:match:2', 'Home0 FC', 'Away0 FC', '2026-10-28T13:00:00Z', 0)      # same game as sr:match:9000
    snap = synthetic_snapshot(10, extra=[planted, dup])
    p = write_snap(tmp_path / 's.json.gz', snap)
    cut = H.parse_ts(NOW) + dt.timedelta(minutes=10)
    er, _ = R.load_snapshots([p]); eh, _ = H.load_snapshots([p])
    assert len(er) == 12 and len(eh) == 11                                      # fix 5
    assert 'sr:match:2' not in {e['eventId'] for e in eh}
    rr, hh = _price_both(R, er, eh, cut)
    a = {(r['eventId'], r['key']): sig(r) for r in rr if r['eventId'] != 'sr:match:2'}
    b = {(r['eventId'], r['key']): sig(r) for r in hh}
    differing = {k[0] for k in set(a) | set(b) if a.get(k) != b.get(k)}
    assert differing == {'sr:match:1'}
    # fix 3: the AH home price is the 'Home (-0.5)' outcome (1.85), not the first listed (Away, 1.95)
    ah_h = next(r for r in hh if r['eventId'] == 'sr:match:1' and r['key'] == '16|home|-0.5')
    ah_r = next(r for r in rr if r['eventId'] == 'sr:match:1' and r['key'] == '16|home|-0.5')
    assert ah_h['odds'] == 1.85 and ah_r['odds'] == 1.95
    assert ah_h['book_as']['selection_desc'] == 'Home (-0.5)'
    co = next(r for r in hh if r['eventId'] == 'sr:match:1' and r['key'] == '166|O|9.5')
    assert co['book_as']['selection_desc'] == 'Over 9.5'


@pytest.mark.skipif(not FROZEN_SNAP.is_file(), reason='frozen 10-28 snapshot absent')
def test_parity_frozen_snapshot_candidates_and_acca():
    """HFPTS_ENRICH=off on the frozen 10-28 snapshot: every priced row and the candidates/acca selections
    equal the reference. No documented fix changes anything on this slate (measured: no reversed two-way
    outcome lists, no H2H case/accent mismatches, no duplicate fixtures), so the expected difference is none."""
    R = _ref()
    cut = H.parse_ts(NOW) + dt.timedelta(minutes=10)
    er, _ = R.load_snapshots([str(FROZEN_SNAP)]); eh, _ = H.load_snapshots([str(FROZEN_SNAP)])
    assert len(er) == len(eh) == 399
    rr, hh = _price_both(R, er, eh, cut)
    assert len(rr) == len(hh) == 29813
    assert [sig(r) for r in rr] == [sig(r) for r in hh]
    for mode in ('candidates', 'acca'):
        assert _select_sigs(R, rr, mode) == _select_sigs(H, hh, mode)
    assert sum(1 for r in hh if H.passes(r, 1.25, 3.0)) == 4559


# =====================================================================  fixes
def test_fix1_utf8_open(tmp_path):
    p = tmp_path / 'p.json'
    p.write_bytes(json.dumps([{'home': 'São Paulo', 'away': 'Grêmio'}], ensure_ascii=False).encode('utf-8'))
    with H._open(p) as f:
        assert json.load(f)[0]['home'] == 'São Paulo'


def test_fix2_fixture_not_found_is_review():
    ctxs = [H.build_ctx(make_event('sr:match:5', 'Alpha', 'Beta', '2026-10-28T20:00:00Z'))]
    now = H.parse_ts(NOW)
    pick = {'home': 'Zzzz Qqqq', 'away': 'Wwww Xxxx', 'key': '18|O|2.5', 'odds': 1.8}
    assert H.adjudicate(ctxs, [pick], now, 1.25, 3.0)[0]['verdict'] == 'REVIEW'
    H.FIXES['review_not_found'] = False
    assert H.adjudicate(ctxs, [pick], now, 1.25, 3.0)[0]['verdict'] == 'REMOVE'


def test_fix3_two_way_by_text():
    oc = [('Under 9.5', 1.6), ('Over 9.5', 2.2)]
    assert H.two_way(oc, 'over', 'under') == (('Over 9.5', 2.2), ('Under 9.5', 1.6))
    assert H.two_way([('Foo', 1.5), ('Bar', 2.5)], 'over', 'under') is None
    H.FIXES['outcome_text'] = False
    assert H.two_way(oc, 'over', 'under') == (('Under 9.5', 1.6), ('Over 9.5', 2.2))


def test_fix4_h2h_normalised_names():
    e = make_event('sr:match:5', 'Alpha', 'Beta', '2026-10-28T20:00:00Z', h2h_names=('Alpha', 'Beta'))
    for m in e['stats']['h2h']['matches']:
        m['home_team'] = m['home_team'].upper(); m['away_team'] = ' ' + m['away_team'].lower() + ' '
    assert len(H.build_ctx(e)['h2h']) == 3
    assert H.build_ctx(e)['h2h'][1] == (3, 1, None, None)                 # oriented to today's home side
    H.FIXES['h2h_norm'] = False
    assert H.build_ctx(e)['h2h'] == []


def test_fix5_dedup_newest_wins(tmp_path):
    a = make_event('sr:match:10', 'Alpha', 'Beta', '2026-10-28T20:00:00Z')
    b = make_event('sr:match:11', 'ALPHA', 'Béta', '2026-10-28T20:00:00Z'); b['league'] = 'newer'
    p1 = write_snap(tmp_path / 'a.json.gz', {'scraped_at': '2026-10-28T05:00:00Z', 'events': [a]})
    p2 = write_snap(tmp_path / 'b.json.gz', {'scraped_at': '2026-10-28T06:00:00Z', 'events': [b]})
    dups = []
    evs, _ = H.load_snapshots([p1, p2], dups)
    assert [e['eventId'] for e in evs] == ['sr:match:11'] and dups[0][1] == 'sr:match:11'
    H.FIXES['dedup'] = False
    assert len(H.load_snapshots([p1, p2])[0]) == 2


def test_fix6_started_dropped_at_write(tmp_path):
    snap = synthetic_snapshot(6)
    snap['events'][0]['kickoff_utc'] = '2026-10-28T06:30:00Z'     # 53 min after --now
    p = write_snap(tmp_path / 's.json.gz', snap)
    ticks = iter([0.0] + [7200.0] * 100000)                           # the run "takes" two hours
    spath, slate, method = H.run_pipeline('2026-10-28', None, [p], NOW, tmp_path / 'o', 'off', clock=lambda: next(ticks))
    eid = snap['events'][0]['eventId']
    assert all(l['eventId'] != eid for k, v in method['slips'].items() for l in v)
    assert any('reached kick-off during the run' in w for w in slate['engineMeta']['warnings'])
    rep = next(r for r in slate['fixtureReports'] if r['key'] == eid)
    assert rep['status'] == 'SKIPPED_STARTED'


# =====================================================================  push / whole-line maths
def test_whole_line_push_maths():
    f = H.ou_pred(2, True)
    assert f(1, 1, None, None) == 'P' and f(2, 1, None, None) == 'W' and f(1, 0, None, None) == 'L'
    assert H.ah_pred('home', 0)(1, 1, 0, 0) == 'P'
    c = H.build_ctx(make_event('sr:match:5', 'Alpha', 'Beta', '2026-10-28T20:00:00Z'))
    rows = H.price_fixture(c, 1.0, 99.0)
    o2 = next(r for r in rows if r['key'] == '18|O|2')
    assert 0 < o2['push'] < 0.5
    assert math.isclose(o2['p_win'], o2['p_comb'] * (1 - o2['push']))
    assert math.isclose(o2['ev'], o2['p_win'] * o2['odds'] + o2['push'] - 1)
    # the score's base for a push line is the conditional hit rate (== p_comb)
    assert math.isclose(H.score(o2, 'candidates') + 0.5 * o2['sd'] - 0.15 * (o2['p_stats'] - o2['p_mkt']), o2['p_comb'])
    # whole lines carry no season-rate extras and push rows drop out of frequency denominators
    src_n = {s['name']: s['n'] for s in o2['srcs'] if s['kind'] == 'freq'}
    pushes_home = sum(1 for (h, a, _, _) in c['rows_home'] if h + a == 2)
    assert src_n.get('Alpha last games', 0) == len(c['rows_home']) - pushes_home


# =====================================================================  slip builder v2
def mkrow(eid, key='18|O|2.5', fam='Goals O/U', p=0.75, ps=0.80, pm=0.70, odds=1.4, sd=0.05, push=0.0, tier='A',
          volatile=False, ko='2026-10-28T18:00:00Z', xg=False, ev=None):
    r = {'eventId': eid, 'key': key, 'fam': fam, 'selection': key, 'odds': odds, 'p_comb': p, 'p_stats': ps, 'p_mkt': pm,
         'sd': sd, 'push': push, 'p_win': p * (1 - push), 'tier': tier, 'volatile': volatile, 'women': False, 'ko': ko,
         'home': f'H{eid}', 'away': f'A{eid}', 'league': 'L', 'n_src': 5, 'W': 2.5, 'synthetic': False,
         'book_as': {'market_name': f'M {key}', 'specifier': '', 'selection_desc': key, 'odds': odds}, 'gated': True,
         'srcs': [{'name': 'xG model' if xg else 'H2H', 'p': ps, 'raw': ps, 'n': 10, 'w': 1.0, 'kind': 'model'}]}
    if xg:
        r['xg_kind'] = 'real'
    r['ev'] = r['p_win'] * odds + push - 1 if ev is None else ev
    r['score_cand'] = H.score(r, 'candidates'); r['score_acca'] = H.score(r, 'acca')
    return r


P0 = None


def params():
    return H.load_slip_params()


@pytest.fixture
def likelihood(monkeypatch):
    """The slip-builder mechanics tests below were written for the old rank-by-win-probability builder; they run on it
    (HFPTS_RANK=likelihood, the documented rollback). Pattern-first behaviour has its own tests at the end of the file."""
    monkeypatch.setenv('HFPTS_RANK', 'likelihood')


def test_top_best_40_exactly_40_one_per_fixture_and_never_padded(likelihood, tmp_path):
    P = H.load_slip_params(core_v1_params_path(tmp_path))                     # core-v1 rollback: the Core slip is checked too
    pool = [mkrow(f'e{i:03d}', p=0.6 + i * 0.003) for i in range(50)] + \
           [mkrow(f'e{i:03d}', key='29|Yes', fam='BTTS', p=0.5) for i in range(50)]
    slips, cores, _ = H.build_slips(pool, P)
    top = slips['TOP39']
    assert len(top) == 40 and len({r['eventId'] for r in top}) == 40
    assert all(r['key'] == '18|O|2.5' for r in top)                           # each fixture's best leg
    assert [r['eventId'] for r in top] == [f'e{i:03d}' for i in range(49, 9, -1)]
    slips2, _, _ = H.build_slips(pool[:25], P)
    assert len(slips2['TOP39']) == 25                                          # never padded
    meta = H.slips_meta_of(slips, cores, {}, P)
    assert meta['TOP39']['max_legs'] == 40 and meta['TOP39']['cap_exempt'] and meta['TOP39']['label'] == 'Top best 40'
    assert len(cores['TOP39']) >= 2 and meta['TOP39_CORE']['core_of'] == 'TOP39'


def test_exposure_cap_counts_every_booked_slip_but_not_top40_or_xg(likelihood):
    P = params()
    pool = []
    for i in range(6):
        e = f'x{i}'
        pool += [mkrow(e, '18|O|2.5', 'Goals O/U', p=0.9, ps=0.95, pm=0.8, xg=True, ko='2026-10-28T11:00:00Z'),
                 mkrow(e, '29|Yes', 'BTTS', p=0.85, ps=0.9, pm=0.75, ko='2026-10-28T11:00:00Z'),
                 mkrow(e, '166|O|9.5', 'Corners Total', p=0.84, ps=0.9, pm=0.75, ko='2026-10-28T11:00:00Z'),
                 mkrow(e, '31|Yes', 'Clean Sheet / Win to Nil', p=0.83, ps=0.9, pm=0.75, ko='2026-10-28T11:00:00Z'),
                 mkrow(e, '1|1', '1X2', p=0.82, ps=0.9, pm=0.75, ko='2026-10-28T11:00:00Z')]
    slips, _, _ = H.build_slips(pool, P)
    for i in range(6):
        booked = [k for k in H.SLIP_KINDS if k not in H.CAP_EXEMPT and any(r['eventId'] == f'x{i}' for r in slips[k])]
        assert len(booked) <= 3, booked
    assert len(slips['TOP39']) == 6                         # exempt: still holds every fixture
    assert len(slips['ELITE_BANKERS']) > 0 and len(slips['GOALS_ONLY']) > 0
    assert {r['eventId'] for r in slips['MORNING_KO']} <= {r['eventId'] for r in slips['TOP39']}   # cut from Top best 40, cap-exempt


def test_family_cap_and_exemptions(likelihood):
    P = params()
    pool = [mkrow(f'f{i:02d}', p=0.9, ps=0.95, pm=0.8, ko='2026-10-28T16:00:00Z', xg=True) for i in range(30)]
    slips, _, _ = H.build_slips(pool, P)
    assert len(slips['ELITE_BANKERS']) == 3                  # 20% of 15
    assert len(slips['GOALS_ONLY']) == 30                    # single-theme slip: exempt
    assert len(slips['TOP39']) == 30                         # no family cap on Top best 40
    assert H.family_cap(39, P) == 5 and H.family_cap(15, P) == 3 and H.family_cap(12, P) == 2


def test_volatile_and_push_exclusions(likelihood):
    P = params()
    pool = [mkrow('v1', volatile=True, p=0.99), mkrow('p1', key='18|O|2', p=0.95, ps=0.97, pm=0.8, push=0.2, xg=True),
            mkrow('n1', p=0.9, ps=0.95, pm=0.8), mkrow('n2', p=0.88, ps=0.95, pm=0.8)]
    slips, cores, _ = H.build_slips(pool, P)
    assert all(r['eventId'] != 'v1' for k in slips for r in slips[k])
    assert all(r['eventId'] != 'p1' for r in slips['ELITE_BANKERS'])
    assert any(r['eventId'] == 'p1' for r in slips['GOALS_ONLY'])         # Full may carry a push line
    assert all(not r['push'] for k in cores for r in cores[k])           # no push line in any Core


def test_core_stop_rules():
    P = params()
    legs = [mkrow(f'c{i:02d}', p=0.8) for i in range(30)]
    assert len(H.core_of(legs, P)) == 13                     # 0.8^13 = 5.5% ; 0.8^14 = 4.4%
    assert len(H.core_of([mkrow(f'd{i:02d}', p=0.97) for i in range(30)], P)) == 15
    assert len(H.core_of([mkrow(f'g{i}', p=0.1) for i in range(5)], P)) == 2      # min 2
    assert H.core_of([mkrow('solo', p=0.9)], P) == []


def test_slips_deterministic_order():
    P = params()
    pool = [mkrow(f'z{i:02d}', key=k, fam=f, p=0.7 + (i % 7) * 0.01) for i in range(40)
            for k, f in (('18|O|2.5', 'Goals O/U'), ('29|Yes', 'BTTS'))]
    a = H.build_slips(pool, P)[0]
    rnd = random.Random(3); shuffled = pool[:]; rnd.shuffle(shuffled)
    b = H.build_slips(shuffled, P)[0]
    assert {k: [(r['eventId'], r['key']) for r in v] for k, v in a.items()} == {k: [(r['eventId'], r['key']) for r in v] for k, v in b.items()}


# =====================================================================  verifier (fake call_fn)
def _verifier_fixture():
    snap = synthetic_snapshot(6)
    ctx_by, rows_by, legs = {}, {}, []
    for e in snap['events']:
        c = H.build_ctx(e)
        rows = H.price_fixture(c, 1.25, 3.0)
        for r in rows:
            r['score_cand'] = H.score(r, 'candidates'); r['score_acca'] = H.score(r, 'acca')
        ctx_by[e['eventId']] = c; rows_by[e['eventId']] = rows
        legs += [r for r in rows if H.passes(r, 1.25, 3.0)][:3]
    return ctx_by, rows_by, legs


def _picks_of(prompt):
    return json.loads(prompt.split('\nPICKS\n', 1)[1])


def test_verifier_batching_cache_counts_and_mapping(tmp_path, monkeypatch):
    monkeypatch.setenv('ORACLE_VERIFIER_SWAP_ONLY', 'off')     # this test covers the REMOVE path (swap-only: tools/test_hfpts_verifier_v5.py)
    ctx_by, rows_by, legs = _verifier_fixture()
    calls = []
    def fake(prompt, timeout):
        pk = _picks_of(prompt); calls.append(list(pk))
        out = []
        for pid, p in pk.items():
            if not out:
                out.append({'pickId': pid, 'verdict': 'REMOVE', 'reason': 'STAT_CONTRADICTION', 'evidence': ['model.p_stats'], 'note': 'thin'})
            else:
                out.append({'pickId': pid, 'verdict': 'KEEP', 'evidence': [], 'note': 'fine'})
        return json.dumps({'verdicts': out})
    final, block, warns, det = H.run_verifier(legs + legs[:4], ctx_by, rows_by, 'on', tmp_path, call_fn=fake)
    n = len({H.leg_id(r) for r in legs})
    assert block['shortlisted'] == n and block['reviewed'] == n and block['status'] == 'on' and warns == []
    assert all(len(c) <= 8 for c in calls)
    for c in calls:                                           # grouped by fixture: a fixture never splits
        evs = [pid.split('|')[0] for pid in c]
        assert len(set(evs)) * 3 >= len(evs)
    assert sum(len(c) for c in calls) == n
    removed = [v for v in final.values() if v['verdict'] == 'REMOVE']
    assert removed and all(H.public_verdict(v)['action'] == 'VETO' for v in removed)
    assert all(H.public_verdict(v)['action'] in ('KEEP', 'SWITCH', 'VETO') for v in final.values())
    calls.clear()
    final2, block2, _, _ = H.run_verifier(legs, ctx_by, rows_by, 'on', tmp_path, call_fn=fake)
    assert calls == [] and block2['cache_hits'] == block2['batches'] and block2['reviewed'] == n


def test_verifier_partial_and_unavailable(tmp_path):
    ctx_by, rows_by, legs = _verifier_fixture()
    first = legs[0]['eventId']
    seen = []
    def half(prompt, timeout):
        pk = _picks_of(prompt); seen.append(list(pk))
        if any(pid.startswith(first + '|') for pid in pk):
            return 'not json at all'                          # this batch fails twice (call + one retry)
        return json.dumps({'verdicts': [{'pickId': pid, 'verdict': 'KEEP'} for pid in pk]})
    final, block, warns, _ = H.run_verifier(legs, ctx_by, rows_by, 'on', tmp_path / 'a', call_fn=half)
    assert block['status'] == 'partial' and block['failed_batches'] == 1
    assert sum(1 for c in seen if any(p.startswith(first + '|') for p in c)) == 2       # exactly one retry
    assert len(warns) == 1 and warns[0].startswith('analyst partial: reviewed ')
    assert block['reviewed'] < block['shortlisted'] and len(block['unreviewed']) == block['shortlisted'] - block['reviewed']
    assert {v['source'] for pid, v in final.items() if pid.startswith(first + '|')} == {'deterministic'}
    final, block, warns, _ = H.run_verifier(legs, ctx_by, rows_by, 'on', tmp_path / 'b', call_fn=lambda p, t: None)
    assert block['status'] == 'unavailable' and block['reviewed'] == 0
    assert len(warns) == 1 and warns[0].startswith('analyst unavailable: ')
    assert all(v['source'] == 'deterministic' for v in final.values())
    final, block, warns, _ = H.run_verifier(legs, ctx_by, rows_by, 'off', tmp_path / 'c')
    assert block['status'] == 'off' and warns == [] and block['reviewed'] == 0


def test_verifier_asymmetric_hard_remove_and_modify_targets(tmp_path):
    ctx_by, rows_by, legs = _verifier_fixture()
    bad = dict(legs[0], odds=1.30, p_comb=0.55, p_win=0.55)          # EV = -28.5%: a deterministic HARD remove
    rows_by[bad['eventId']] = [bad if r['key'] == bad['key'] else r for r in rows_by[bad['eventId']]]
    target = {}
    def fake(prompt, timeout):
        pk = _picks_of(prompt)
        out = []
        for pid, p in pk.items():
            if pid == H.leg_id(bad):
                out.append({'pickId': pid, 'verdict': 'KEEP', 'note': 'looks fine'})
            elif p['alternatives'] and len(target) % 2 == 0 and not any(o.get('to') == 'Not A Market' for o in out[-1:]) and len(out) % 2 == 0:
                target[pid] = p['alternatives'][0]['type_key']
                out.append({'pickId': pid, 'verdict': 'MODIFY', 'to': target[pid], 'evidence': ['model.sd'], 'note': 'switch'})
            else:
                out.append({'pickId': pid, 'verdict': 'MODIFY', 'to': 'Not A Market', 'evidence': ['model.sd']})
        return json.dumps({'verdicts': out})
    final, block, _, det = H.run_verifier([bad] + legs[1:], ctx_by, rows_by, 'on', tmp_path, call_fn=fake)
    assert det[H.leg_id(bad)]['hard'] and final[H.leg_id(bad)]['verdict'] == 'REMOVE'
    assert final[H.leg_id(bad)]['source'] == 'deterministic'
    for pid, t in target.items():
        assert final[pid]['verdict'] == 'MODIFY' and final[pid]['to'] == t and final[pid]['source'] == 'llm'
    # an invalid MODIFY target is NOT a review: the leg keeps its deterministic verdict (review finding 4)
    rest = [pid for pid in final if pid not in target and pid != H.leg_id(bad)]
    assert rest and all(final[pid]['source'] == 'deterministic' and final[pid]['verdict'] == det[pid]['verdict'] for pid in rest)


def test_validate_verdict_rules():
    pk = {'model': {'p_stats': 0.7}, 'context': {'x': 1}, 'alternatives': [{'type_key': 'Over/Under Over 1.5', 'key': '18|O|1.5'}]}
    assert H.validate_verdict({'verdict': 'REMOVE', 'evidence': ['model.p_stats']}, pk)['verdict'] == 'REMOVE'
    assert H.validate_verdict({'verdict': 'REMOVE', 'evidence': ['model.nope']}, pk)['verdict'] == 'KEEP'
    assert H.validate_verdict({'verdict': 'REMOVE', 'evidence': ['context.x']}, pk)['verdict'] == 'KEEP'
    assert H.validate_verdict({'verdict': 'REMOVE', 'evidence': ['model']}, pk)['verdict'] == 'KEEP'
    assert H.validate_verdict({'verdict': 'MODIFY', 'to': '18|O|1.5', 'evidence': ['model.p_stats']}, pk)['to'] == 'Over/Under Over 1.5'
    assert H.validate_verdict({'verdict': 'BANANA'}, pk)['verdict'] == 'KEEP'
    assert H.validate_verdict({'action': 'VETO', 'evidence': ['model.p_stats']}, pk)['verdict'] == 'REMOVE'


# =====================================================================  run pipeline, writers, CLI
@pytest.fixture
def syn_run(tmp_path):
    p = write_snap(tmp_path / 's.json.gz', synthetic_snapshot(14))
    inp = tmp_path / 'inputs.json'
    inp.write_text(json.dumps({'contractVersion': '1.0.0', 'date': '2026-10-28', 'nowUtc': NOW, 'bannedEventIds': ['sr:match:9013'],
                               'newsByTeam': {}, 'sidecarSha256': 'abc'}), encoding='utf-8')
    spath, slate, method = H.run_pipeline('2026-10-28', str(inp), [p], NOW, tmp_path / 'out', 'off',
                                          slip_params_path=core_v1_params_path(tmp_path))     # this engine's own layout (rollback)
    return tmp_path, p, inp, spath, slate, method


def test_writers_schema_valid_and_contract_shape(syn_run):
    tmp_path, p, inp, spath, slate, method = syn_run
    assert H.validate_slate(slate) == []
    assert json.loads(Path(spath).read_text(encoding='utf-8')) == slate
    assert H.parse_ts(slate['nowUtc']) == H.parse_ts(NOW) == H.parse_ts(method['NOW'])
    assert slate['engine'] == 'python' and slate['engineMeta']['engineId'] == 'hfpts' and slate['engineMeta']['engineVersion'] == 'hfpts-1'
    assert method['METHOD_VERSION'] == '2026-10-29.hfpts1' and method['seven'] is True
    assert slate['engineMeta']['census']['selectionMode'] == 'directive' and slate['engineMeta']['method']['METHOD_VERSION']
    assert slate['engineMeta']['analystStatus'] == 'off' and slate['engineMeta']['inputsHash']
    for k in H.SLIP_KINDS:
        assert isinstance(method['slips'][k], list) and k in method['slips_meta']
        if k not in H.DISPLAY_ONLY:
            assert isinstance(method['slips'][k + '_CORE'], list) and method['slips_meta'][k + '_CORE']['core_of'] == k
    assert method['slips_meta']['TOP39']['max_legs'] == 40 and method['slips_meta']['GOALS_ONLY']['book_by_default'] is True
    assert isinstance(method['analyst']['verdicts'], dict)
    assert all(v['action'] in ('KEEP', 'SWITCH', 'VETO') for v in method['analyst']['verdicts'].values())
    assert len(method['records']) == len(slate['fixtureReports']) == 14
    assert next(r for r in method['records'] if r['eventId'] == 'sr:match:9013')['status'] == 'BETTING_CLOSED'   # banned
    idx = {}
    for r in method['records']:
        for c in ([r['pick']] if r.get('pick') else []) + r['candidates']:
            idx.setdefault(f"{c['eventId']}|{c['type_key']}", c)
    for k, legs in method['slips'].items():
        for l in legs:
            assert f"{l['eventId']}|{l['type_key']}" in idx                      # every slip leg resolves to a record
            assert l['book_as']['market_name'] and l['book_as']['selection_desc']
            for f in ('eventId', 'type_key', 'market_id', 'cap_type', 'tier', 'odds', 'fair', 'p', 'p_sel', 'p_vote', 'g',
                      'kickoff_utc', 'book_as', 'green_groups', 'opposing_groups', 'applicable_groups', 'analyst', 'sfpt'):
                assert f in l
    assert slate['selectedTop39'] == slate['top39'] and len(slate['top39']) == len(method['slips']['TOP39'])
    assert all(r['market'] == l['type_key'] for r, l in zip(slate['top39'], method['slips']['TOP39']))
    assert method['calibration']['market_means'] and method['calibration']['model_means']


def test_v1_hfpts_recomputation_on_written_slate(syn_run):
    _, _, _, _, slate, method = syn_run
    rows = slate['top39'] + [l for v in method['slips'].values() for l in v]
    assert rows
    for r in rows:
        s = r['sfpt']
        assert s['gated'] is True
        W = sum(x['w'] * x['n'] / (x['n'] + 8.0) for x in s['srcs'])
        assert abs(W - s['W']) < 1e-9
        ps = sum(x['w'] * x['n'] / (x['n'] + 8.0) * x['p'] for x in s['srcs']) / W
        assert abs(ps - s['p_stats']) < 1e-9
        assert abs((3 * s['p_mkt'] + W * s['p_stats']) / (3 + W) - s['p_comb']) < 0.005
        assert s['p_stats'] >= s['p_mkt'] + 0.02 - 1e-12
        assert s['shadow_screens'] == []                                         # D13: empty until enrichment
        assert s['uncapped'] == {'p_comb': s['p_comb'], 'p_stats': s['p_stats'], 'W': s['W'], 'passes_gate': True}
    for r in slate['top39']:
        t = r['tally']
        assert r['cPrime'] == t['c'] == sum(1 for b in t['blocks'] if b['vote'] > 0)
        assert r['xPrime'] == t['x'] == sum(1 for b in t['blocks'] if b['vote'] < 0)
        assert len({b['block'] for b in t['blocks']}) == len(t['blocks'])


def test_method_archive_supersedes(tmp_path):
    p = tmp_path / 'method_2026-10-28.json'
    assert H.write_method(p, {'NOW': 'a', 'x': 1})
    assert not H.write_method(p, {'NOW': 'a', 'x': 1})                          # identical content: nothing written
    assert H.write_method(p, {'NOW': 'b', 'x': 2})
    d = json.loads(p.read_text(encoding='utf-8'))
    assert d['supersedes']['archivedNow'] == 'a' and (tmp_path / d['supersedes']['archivedAs']).is_file()


def test_cli_exit_codes(tmp_path, capsys, monkeypatch):
    p = write_snap(tmp_path / 's.json.gz', synthetic_snapshot(5))
    base = ['--date', '2026-10-28', '--sidecar', p, '--now', NOW, '--out', str(tmp_path / 'o'), '--analyst', 'off']
    assert H.main(['run', *base]) == 0
    assert capsys.readouterr().out.strip().splitlines()[-1].startswith('wrote ')
    assert H.main(['run', '--date', '28/10/2026', '--sidecar', p, '--now', NOW, '--out', str(tmp_path)]) == 2
    assert H.main(['run', '--date', '2026-10-28', '--sidecar', str(tmp_path / 'missing.gz'), '--now', NOW, '--out', str(tmp_path)]) == 2
    assert H.main(['run', '--date', '2026-10-28']) == 2
    assert H.main(['run', *base[:-2], '--analyst', 'maybe']) == 2
    monkeypatch.setattr(H, 'validate_slate', lambda s: ['top39: too long'])
    assert H.main(['run', *base]) == 3
    def boom(*a, **k): raise RuntimeError('boom')
    monkeypatch.setattr(H, 'run_pipeline', boom)
    assert H.main(['run', *base]) == 4
    assert H.main(['nonsense']) == 2


def test_skill_modes_cli(tmp_path, capsys):
    p = write_snap(tmp_path / 's.json.gz', synthetic_snapshot(8))
    assert H.main(['acca', p, '--out', str(tmp_path / 'a'), '--now', NOW, '--n', '5']) == 0
    rows = json.loads((tmp_path / 'a' / 'acca.json').read_text(encoding='utf-8'))
    assert rows and all('book_as' in r and 'eventId' in r and 'cum_p' in r and 'cum_odds' in r for r in rows)
    assert H.main(['candidates', p, '--out', str(tmp_path / 'c'), '--now', NOW]) == 0
    picks = tmp_path / 'picks.json'
    picks.write_text(json.dumps([{'home': 'Home1 FC', 'away': 'Away1 FC', 'key': '18|O|2.5', 'odds': 1.75},
                                 {'home': 'Nobody', 'away': 'Nowhere', 'key': '18|O|2.5', 'odds': 1.75}]), encoding='utf-8')
    assert H.main(['adjudicate', p, '--picks', str(picks), '--out', str(tmp_path / 'j'), '--now', NOW]) == 0
    adj = json.loads((tmp_path / 'j' / 'adjudication.json').read_text(encoding='utf-8'))
    assert adj[0]['verdict'] in ('KEEP', 'MODIFY', 'REMOVE') and adj[1]['verdict'] == 'REVIEW'
    capsys.readouterr()
    assert H.main(['keys', p, '--fixture', 'Home1 FC v Away1 FC', '--now', NOW]) == 0
    assert '18|O|2.5' in capsys.readouterr().out


def test_compare_mode(syn_run, capsys):
    tmp_path, _, _, spath, _, method = syn_run
    mp = Path(spath).parent / 'method_2026-10-28.json'
    assert H.main(['compare', '--new', str(mp), '--old', str(mp), '--out', str(tmp_path / 'cmp')]) == 0
    rep = json.loads((tmp_path / 'cmp' / 'compare.json').read_text(encoding='utf-8'))
    assert rep['board']['fixture_overlap'] == rep['board']['new'] == len(method['slips']['TOP39'])
    assert 'BOARD new' in capsys.readouterr().out


def test_analyst_on_with_fake_call_fn_in_pipeline(tmp_path, monkeypatch):
    monkeypatch.setenv('ORACLE_VERIFIER_SWAP_ONLY', 'off')     # this test covers the REMOVE path (swap-only: tools/test_hfpts_verifier_v5.py)
    p = write_snap(tmp_path / 's.json.gz', synthetic_snapshot(10))
    def fake(prompt, timeout):
        pk = _picks_of(prompt)
        return json.dumps({'verdicts': [{'pickId': pid, 'verdict': 'REMOVE' if i == 0 else 'KEEP',
                                         'evidence': ['model.sd'] if i == 0 else [], 'reason': 'THIN_SAMPLE'} for i, pid in enumerate(pk)]})
    spath, slate, method = H.run_pipeline('2026-10-28', None, [p], NOW, tmp_path / 'o', 'on', call_fn=fake,
                                          slip_params_path=core_v1_params_path(tmp_path))     # core-v1: no v6-mismatch warning
    a = method['analyst']
    assert a['status'] == 'on' and a['reviewed'] == a['shortlisted'] > 0 and slate['engineMeta']['warnings'] == []
    removed = {k for k, v in a['verdicts'].items() if v['verdict'] == 'REMOVE'}
    assert removed
    shipped = {f"{l['eventId']}|{l['type_key']}" for v in method['slips'].values() for l in v}
    assert not (removed & shipped)                                                # REMOVE drops the leg everywhere
    assert H.validate_slate(slate) == []


# =====================================================================  enrichment hooks
def test_enrichment_hooks_capped_and_off_is_pure(monkeypatch):
    e = make_event('sr:match:5', 'Alpha', 'Beta', '2026-10-28T20:00:00Z')
    base = H.price_fixture(H.build_ctx(e), 1.25, 3.0)
    monkeypatch.setattr(H, 'enrichment_sources', lambda c, s: [{'name': 'boost', 'p': 0.99, 'n': 100, 'w': 5.0, 'kind': 'model'}])
    monkeypatch.setattr(H, 'enrichment_lambda_adjust', lambda c: (2.0, 0.5))
    monkeypatch.setattr(H, 'enrichment_gates', lambda c, r: [{'gate': 'TEST_GATE', 'action': 'exclude'}] if r['key'] == '18|O|2.5' else [])
    off = H.price_fixture(H.build_ctx(e), 1.25, 3.0)                              # HFPTS_ENRICH=off (autouse)
    assert [sig(r) for r in off] == [sig(r) for r in base]
    monkeypatch.setenv('HFPTS_ENRICH', 'on')
    c = H.build_ctx(e)
    assert c['lambda_adjust'] == (1.10, 0.90)                                    # clamped
    on = H.price_fixture(c, 1.25, 3.0)
    for r in on:
        es = [s for s in r['srcs'] if s.get('enrich')]
        assert len(es) == 1 and es[0]['name'] == 'E:boost'
        assert sum(s['w'] * H.rel(s['n']) for s in es) <= H.ENRICH_W_CAP + 1e-9
        assert r['core_n_src'] == r['n_src'] - 1
    o25 = next(r for r in on if r['key'] == '18|O|2.5')
    assert o25['gates'][0]['gate'] == 'TEST_GATE' and not H.passes(o25, 1.25, 3.0)
    assert H.sfpt_obj(o25)['gates'][0]['gate'] == 'TEST_GATE'
    monkeypatch.setattr(H, 'enrichment_xg_weight', lambda c: 0.0)
    assert 'xG model' not in [m.name for m in H.build_ctx(e)['models']]


def test_d13_hooks_entity_gate_and_clean_inputs(tmp_path, monkeypatch):
    snap = synthetic_snapshot(5)
    p = write_snap(tmp_path / 's.json.gz', snap)
    bad = snap['events'][1]['eventId']
    seen = []
    monkeypatch.setattr(H, 'entity_gate', lambda ev: 'stats are another team' if ev['eventId'] == bad else None)
    monkeypatch.setattr(H, 'clean_inputs', lambda ev: seen.append(ev['eventId']) or ev)
    _, slate, method = H.run_pipeline('2026-10-28', None, [p], NOW, tmp_path / 'off', 'off')     # HFPTS_ENRICH=off: inert
    assert not seen and next(r for r in method['records'] if r['eventId'] == bad)['status'] != 'DATA_ENTITY_MISMATCH'
    monkeypatch.setenv('HFPTS_ENRICH', 'on')
    _, slate, method = H.run_pipeline('2026-10-28', None, [p], NOW, tmp_path / 'on', 'off')
    assert seen
    rec = next(r for r in method['records'] if r['eventId'] == bad)
    assert rec['status'] == 'DATA_ENTITY_MISMATCH' and rec['no_bet']['reason'] == 'DATA_ENTITY_MISMATCH'
    assert all(l['eventId'] != bad for v in method['slips'].values() for l in v)
    assert H.validate_slate(slate) == []


def test_build_context_uses_wdl_keys():
    c = H.build_ctx(make_event('sr:match:5', 'Alpha', 'Beta', '2026-10-28T20:00:00Z'))
    ctx = H.build_context(c)
    assert ctx['standings']['home']['w'] == 6 and 'won' not in ctx['standings']['home']
    assert ctx['form']['home']['last5'] == 'WWDWL' and len(ctx['recent']['home']) == 5


# =====================================================================  enrichment components (E1-E19)
NOWT = H.parse_ts(NOW)


@pytest.fixture
def enr(monkeypatch):
    monkeypatch.setenv('HFPTS_ENRICH', 'on')
    saved = dict(H.ENRICH_STATE)
    H.ENRICH_STATE.update(now=NOWT, slate_mu={}, gmu=None, lake={}, news={})
    yield
    H.ENRICH_STATE.clear(); H.ENRICH_STATE.update(saved)


def ev_rich(**kw):
    e = make_event('sr:match:77', 'Alpha FC', 'Beta FC', '2026-10-28T20:00:00Z', 7)
    st = e['stats']
    st['standings'] = {'home': {'pos': 2, 'points': 50, 'played': 24, 'gf': 40, 'ga': 20, 'w': 15, 'd': 5, 'l': 4,
                                'venue': {'home': {'played': 12, 'gf': 25, 'ga': 8, 'points': 30}}},
                       'away': {'pos': 10, 'points': 30, 'played': 24, 'gf': 28, 'ga': 30, 'w': 8, 'd': 6, 'l': 10,
                                'venue': {'away': {'played': 12, 'gf': 12, 'ga': 18, 'points': 12}}}, 'tableSize': 20}
    st['scoringConceding']['home']['home']['matches'] = 2         # SFPT venue-split model absent -> E2 allowed
    st['possessionValue'] = {'home': {'shots_on_target_avg': 5.0, 'goals_conceded_avg': 0.9, 'corners_avg': 6.0, 'matches': 8},
                             'away': {'shots_on_target_avg': 3.5, 'goals_conceded_avg': 1.4, 'corners_avg': 4.0, 'matches': 8}}
    st['league']['conversion'] = 0.30
    st['seasonHalves'] = {'home': {'goals_p1': 20, 'goals_p2': 30, 'matches': 10}, 'away': {'goals_p1': 10, 'goals_p2': 10, 'matches': 10}}
    st['congestion'] = {'home': {'rest_days': 10.0}, 'away': {'rest_days': 2.0}}
    for k, v in kw.items():
        e[k] = v
    return e


def test_e9_xg_provenance(enr, monkeypatch):
    monkeypatch.setenv('HFPTS_PROXY_XG', 'drop')
    e = ev_rich()
    c = H.build_ctx(e)
    assert c['xg_info']['kind'] == 'real' and 'xG model' in [m.name for m in c['models']] and c['tier'] == 'A'
    e['xg'] = {'home': {'xgf': 1.5, 'xga': 1.1, 'src': 'gismo-proxy'}, 'away': {'xgf': 1.2, 'xga': 1.4, 'src': 'gismo-proxy-recent5'}}
    c = H.build_ctx(e)
    assert c['xg_info']['kind'] == 'proxy' and 'xG model' not in [m.name for m in c['models']] and c['tier'] != 'A'
    assert H.build_context(c)['xg']['home']['kind'] == 'proxy'                      # packet keeps the numbers, tagged
    e['xg'] = {'home': {'xgf': 1.5, 'xga': 1.1, 'src': 'understat'}, 'away': {'xgf': 1.1, 'xga': 1.5, 'src': 'understat'}}
    assert H.build_ctx(e)['xg_info']['kind'] == 'mirrored'
    e['xg'] = {'home': {'xgf': 1.5, 'xga': 1.1, 'src': 'google_ai'}, 'away': {'xgf': 1.2, 'xga': 1.4, 'src': 'google_ai'}}
    assert H.build_ctx(e)['xg_info']['kind'] == 'other_src'
    e['xg'] = {'home': {'xgf': 1.5, 'xga': 1.1, 'npxg': 1.3, 'npxga': 1.0, 'src': 'understat'}, 'away': {'xgf': 1.2, 'xga': 1.4, 'src': 'understat'}}
    c = H.build_ctx(e)
    m = next(m for m in c['models'] if m.name == 'xG model')
    fh, fa = c['lambda_adjust']                                                     # E8 factors apply to every model
    assert math.isclose(m.lh, min(4.6, max(0.15, (1.3 + 1.4) / 2 * fh))) and math.isclose(m.la, min(4.6, max(0.15, (1.2 + 1.0) / 2 * fa)))


def test_proxy_xg_modes(enr, monkeypatch):
    proxy = {'home': {'xgf': 1.5, 'xga': 1.1, 'src': 'gismo-proxy', 'n': 8}, 'away': {'xgf': 1.2, 'xga': 1.4, 'src': 'gismo-proxy-recent5', 'n': 5}}
    mirror = {'home': {'xgf': 1.5, 'xga': 1.1, 'src': 'gismo-proxy', 'n': 8}, 'away': {'xgf': 1.1, 'xga': 1.5, 'src': 'gismo-proxy', 'n': 8}}
    def xgm(xg):
        e = ev_rich(); e['xg'] = copy.deepcopy(xg)
        c = H.build_ctx(e)
        return next((m for m in c['models'] if m.name == 'xG model'), None), c
    monkeypatch.delenv('HFPTS_PROXY_XG', raising=False)
    assert H.proxy_xg_mode() == 'reduce' and xgm(proxy)[0].w == 0.5                 # default = reduce (owner 2026-10-28)
    monkeypatch.setenv('HFPTS_PROXY_XG', 'nonsense')
    assert H.proxy_xg_mode() == 'reduce'
    monkeypatch.setenv('HFPTS_PROXY_XG', 'drop')
    assert xgm(proxy)[0] is None and xgm(ev_rich()['xg'])[0].w == 1.0              # ledger E9 literally
    monkeypatch.setenv('HFPTS_PROXY_XG', 'reduce')
    m, c = xgm(proxy)
    assert m.w == 0.5 and c['tier'] != 'A' and c['enrich']['xg_weight'] == 0.5      # baseline source, not tier A
    m, c = xgm(mirror)
    assert c['xg_info']['mirrored'] and m.w == 0.25
    m, c = xgm(ev_rich()['xg'])                                                     # real understat, n missing
    assert c['xg_info']['kind'] == 'real' and m.w == 1.0
    rows = H.price_fixture(xgm(proxy)[1], 1.25, 3.0)
    assert all(not s.get('enrich') for r in rows for s in r['srcs'] if s['name'] == 'xG model')
    assert any(s['name'] == 'xG model' for r in rows for s in r['srcs'])            # counts toward min_src / min_W
    monkeypatch.setenv('HFPTS_PROXY_XG', 'full')
    m_full, c_full = xgm(proxy)
    monkeypatch.setenv('HFPTS_ENRICH', 'off')
    monkeypatch.setenv('HFPTS_ALLOWLIST', 'off')     # directive features have their own tests (new_directive_*); these pin the reference
    monkeypatch.setenv('HFPTS_EDGE_CEIL', 'off')
    e = ev_rich(); e['xg'] = copy.deepcopy(proxy)
    m_ref = next(m for m in H.build_ctx(e)['models'] if m.name == 'xG model')
    assert m_full.w == m_ref.w == 1.0 and m_full.n == m_ref.n
    fh, fa = c_full['lambda_adjust']
    assert math.isclose(m_full.lh, min(4.6, max(0.15, m_ref.lh * fh))) and math.isclose(m_full.la, min(4.6, max(0.15, m_ref.la * fa)))


def test_e10_e11_input_hygiene(enr):
    e = ev_rich()
    rows = e['stats']['recentMatchDetails']['home']
    rows[0]['date'] = '01/01/26'; rows[1]['date'] = '02/02/2026'; rows[2]['date'] = None   # 2 stale, 1 undated (kept)
    e['stats']['h2h']['matches'][0]['uts'] = int(dt.datetime(2018, 1, 1, tzinfo=dt.timezone.utc).timestamp())
    c = H.build_ctx(e)
    hy = c['e']['_hygiene']
    assert hy['stale_rows'] == 2 and hy['h2h_removed'] == 1 and hy['sides_disabled'] == ['home']   # 3 rows left < 4
    assert c['rows_home'] == [] and len(c['rows_away']) == 5 and len(c['h2h']) == 2
    assert len(e['stats']['recentMatchDetails']['home']) == 5                                    # input not mutated
    off = os.environ.pop('HFPTS_ENRICH'); os.environ['HFPTS_ENRICH'] = 'off'
    assert len(H.build_ctx(e)['rows_home']) == 5


def test_e12_real_entity_mismatch():
    assert H.real_entity_mismatch('Everton FC Women', 'Everton')
    assert H.real_entity_mismatch('Atalanta BC U23', 'Atalanta')
    assert H.real_entity_mismatch('Serik Belediyespor', 'Serikspor')
    assert not H.real_entity_mismatch('Man City', 'Manchester City')
    assert not H.real_entity_mismatch('Brighton', None)
    e = make_event('sr:match:5', 'Alpha', 'Everton FC Women', '2026-10-28T20:00:00Z')
    e['stats'].update(entityMismatch=True, entityMismatchSides=['away'], teamProfiles={'away': {'name': 'Everton'}})
    assert 'Everton FC Women' in H.entity_gate(e)
    e['stats']['entityMismatch'] = False
    assert H.entity_gate(e) is None


def test_e1_e2_e3_e19_standings_models(enr):
    c = H.build_ctx(ev_rich())
    mu, src = H.league_mu(c)
    assert src == 'league' and math.isclose(mu, 2.9 / 2)
    em = {m.name: m for m in c['enrich_models']}
    K = 4
    ah, dh = (40 + K * mu) / (24 + K), (20 + K * mu) / (24 + K)
    aa, da = (28 + K * mu) / (24 + K), (30 + K * mu) / (24 + K)
    e1 = em['E:season-table model']
    lam_adj = c['lambda_adjust']
    assert math.isclose(e1.lh, max(0.15, min(4.6, max(0.12, ah * da / mu * 1.08) * lam_adj[0])))
    assert math.isclose(e1.la, max(0.15, min(4.6, max(0.12, aa * dh / mu * 0.93) * lam_adj[1])))
    assert 'E:season-venue model' in em and em['E:table-form model'].results_only
    # E3 feeds results families only
    sel_btts = next(s for s in H.build_selections(c) if s['key'] == '29|Yes')
    names = [s['name'] for s in H.enrichment_sources(c, sel_btts)]
    assert 'E:season-table model' in names and 'E:table-form model' not in names
    sel_1x2 = next(s for s in H.build_selections(c) if s['key'] == '1|1')
    assert 'E:table-form model' in [s['name'] for s in H.enrichment_sources(c, sel_1x2)]
    # E19 order: league (matches >= 20) -> lakeBaselines (id) -> slate estimator -> none
    e = ev_rich(); e['stats']['league']['matches'] = 5
    H.ENRICH_STATE['lake'] = {'sr:tournament:1': 3.2}
    assert H.league_mu(H.build_ctx(e)) == (1.6, 'lakeBaselines')
    H.ENRICH_STATE['lake'] = {}; H.ENRICH_STATE['slate_mu'] = {'sr:tournament:1': 1.4}
    assert H.league_mu(H.build_ctx(e)) == (1.4, 'slate')
    H.ENRICH_STATE['slate_mu'] = {}
    c = H.build_ctx(e)
    assert H.league_mu(c) == (None, None) and not [m for m in c['enrich_models'] if m.name.startswith('E:season')]


def test_e4_e5_e6_e7_e8(enr):
    e = ev_rich()
    c = H.build_ctx(e)
    assert 'E:shots-proxy model' not in [m.name for m in c['enrich_models']]          # real xG pair -> no E4
    e['xg'] = {'home': {'xgf': 1.5, 'xga': 1.1, 'src': 'gismo-proxy'}, 'away': {'xgf': 1.2, 'xga': 1.4, 'src': 'gismo-proxy'}}
    c = H.build_ctx(e)
    m4 = next(m for m in c['enrich_models'] if m.name == 'E:shots-proxy model')
    mu, K = 1.45, 4
    exp = max(0.12, (5.0 * 0.30 * (1.4 / mu) * 1.08 * 8 + 1.08 * mu * K) / (8 + K))
    assert math.isclose(m4.lh, max(0.15, min(4.6, exp * c['lambda_adjust'][0])))
    e['stats']['possessionValue']['home']['shots_on_target_avg'] = 9.0
    assert 'E:shots-proxy model' not in [m.name for m in H.build_ctx(e)['enrich_models']]   # implausible SoT
    e5 = ev_rich(); e5['xg']['home'].update(venueXgf=2.0, venueXga=0.8, venueN=6); e5['xg']['away'].update(venueXgf=1.0, venueXga=1.6, venueN=6)
    m5 = next(m for m in H.build_ctx(e5)['enrich_models'] if m.name == 'E:venue-xG model')
    assert m5.w == 0.8 and m5.n == 6
    cs = H.corner_season(c)
    assert cs == ('E:season corners', 6.0, 4.0, 8, 0.8)
    e['stats']['possessionValue']['home']['matches'] = 3
    nm, mh, ma, n, w = H.corner_season(H.build_ctx(e))
    assert n == 3 and math.isclose(w, 0.8 * 3 / 5) and math.isclose(mh, (6.0 * 3 + 10.1 / 2 * 4) / 7)
    assert math.isclose(c['s1'], 30 / 70) and c['enrich']['s1_league'] != c['s1']             # E7: season halves 30 of 70
    e7 = ev_rich(); e7['stats']['seasonHalves']['home'].update(goals_p1=5, goals_p2=45)
    assert H.build_ctx(e7)['s1'] == 0.40                                                       # clamped
    e7['stats']['seasonHalves']['home']['matches'] = 4
    assert 's1_league' not in H.build_ctx(e7)['enrich']                                        # < 5 matches: SFPT league ratio
    assert c['lambda_adjust'] == (pytest.approx(1.03 * 1.03), pytest.approx(0.97 * 0.97))       # rest gap + short rest + title race
    assert any('E8 rest' in a for a in c['enrich']['adjustments'])
    st = c['e']['stats']['standings']['home']; assert st['pos'] == 2


def test_lambda_clamp_and_weight_cap(enr, monkeypatch):
    monkeypatch.setattr(H, 'enrichment_lambda_adjust', lambda c: (5.0, 0.01))
    c = H.build_ctx(ev_rich())
    assert c['lambda_adjust'] == (1.10, 0.90)
    assert all(H.LAMBDA_RANGE[0] <= m.lh <= H.LAMBDA_RANGE[1] and H.LAMBDA_RANGE[0] <= m.la <= H.LAMBDA_RANGE[1] for m in c['models'])
    rows = H.price_fixture(H.build_ctx(ev_rich()), 1.25, 3.0)
    capped = [r for r in rows if sum(s['w'] * H.rel(s['n']) for s in r['srcs'] if s.get('enrich')) > 0]
    assert capped
    for r in capped:
        assert sum(s['w'] * H.rel(s['n']) for s in r['srcs'] if s.get('enrich')) <= H.ENRICH_W_CAP + 1e-9
        u = r['uncapped']
        assert set(u) == {'p_comb', 'p_stats', 'W', 'passes_gate'} and u['W'] >= r['W'] - 1e-12
        assert r['core_n_src'] < r['n_src']                                         # gates read baseline sources
    assert any(r['uncapped']['W'] > r['W'] + 1e-6 for r in capped)                 # the cap really bit somewhere


def test_shadow_screens_named_and_never_select(enr, monkeypatch, tmp_path):
    c = H.build_ctx(ev_rich())
    r = {'key': '29|Yes', 'fam': 'BTTS', 'p_stats': 0.9, 'p_mkt': 0.6, 'srcs': []}
    c['r'] = {'home': [{'gf': 0, 'ga': 0}] * 5, 'away': [{'gf': 2, 'ga': 1}] * 5}
    assert 'BTTS_FORM' in H.shadow_screens(c, r) and 'DATA_DISAGREEMENT' in H.shadow_screens(c, r)
    r2 = dict(r, key='18|O|0.5', fam='Goals O/U', p_stats=0.7)
    assert 'LOW_SCORING' in H.shadow_screens(c, r2) and 'DATA_DISAGREEMENT' not in H.shadow_screens(c, r2)
    p = write_snap(tmp_path / 's.json.gz', synthetic_snapshot(10))
    _, _, m1 = H.run_pipeline('2026-10-28', None, [p], NOW, tmp_path / 'a', 'off')
    monkeypatch.setattr(H, 'shadow_screens', lambda ctx, row: ['EVERYTHING_FAILS'])
    _, _, m2 = H.run_pipeline('2026-10-28', None, [p], NOW, tmp_path / 'b', 'off')
    key = lambda m: {k: [(l['eventId'], l['type_key']) for l in v] for k, v in m['slips'].items()}   # noqa: E731
    assert key(m1) == key(m2) and m1['census']['gated'] == m2['census']['gated']
    assert all(l['sfpt']['shadow_screens'] == ['EVERYTHING_FAILS'] for v in m2['slips'].values() for l in v)


def test_e16_e17_labels_and_dq(enr):
    c = H.build_ctx(make_event('sr:match:5', 'FK Pribram B', 'Beta', '2026-10-28T20:00:00Z'))
    assert c['volatile']
    c = H.build_ctx(make_event('sr:match:6', 'Alpha W', 'Beta W', '2026-10-28T20:00:00Z', league='Super League Women'))
    assert c['women'] and not c['volatile']
    e = ev_rich(); e['availability'] = {'home': {'keyPlayerPresent': 0}}
    dq = H.data_quality(H.build_ctx(e))
    assert [d['code'] for d in dq['deductions']] == ['KEY_PLAYER_OUT'] and dq['score'] == 0.95


def test_build_context_packet_contents(enr):
    H.ENRICH_STATE['news'] = {'alpha_fc': [{'source': 'google_ai', 'summary': 'Our systems have detected unusual traffic'},
                                           {'source': 'rss_news', 'summary': 'Alpha striker injured', 'category': 'injury'}]}
    e = ev_rich(); e['stats'].update(entityMismatch=True, disciplinary={'home': {'yellow_avg': 2.1}},
                                     commentary=['fact one', 'fact two', 'fact three'])
    ctx = H.build_context(H.build_ctx(e))
    assert ctx['standings']['home']['w'] == 15 and ctx['standings']['tableSize'] == 20
    assert ctx['news']['home'] == [{'category': 'injury', 'summary': 'Alpha striker injured', 'source': 'rss_news'}]
    assert ctx['data']['entity_mismatch_flag'] and ctx['dq']['score'] <= 1 and ctx['xg']['home']['kind'] == 'real'
    assert ctx['h2h']['n'] == 3 and ctx['h2h_meetings'] and 'venue' in ctx and ctx['form']['home']['last5']
    soft = ctx['_soft']
    assert len(json.dumps(soft)) <= 700 and soft['facts'] == ['fact one', 'fact two'] and 'next_match' in soft


@pytest.mark.skipif(not FROZEN_SNAP.is_file(), reason='frozen 10-28 snapshot absent')
def test_frozen_enrichment_spot_checks(monkeypatch):
    monkeypatch.setenv('HFPTS_ENRICH', 'on')
    evs, _ = H.load_snapshots([str(FROZEN_SNAP)])
    H.prepare_enrichment(evs, NOWT, {})
    try:
        bad = sorted(e['eventId'] for e in evs if e.get('stats') and H.entity_gate(e))
        assert bad == ['sr:match:73607344', 'sr:match:73607346', 'sr:match:73607430', 'sr:match:74931492',
                       'sr:match:75133544', 'sr:match:75444712']
        kinds = collections.Counter(H.enrichment_xg({'e': e})['kind'] for e in evs if e.get('stats'))
        assert kinds['real'] == 15
        hy = collections.Counter()
        for e in evs:
            for k, v in (H.clean_inputs(e).get('_hygiene') or {}).items():
                if isinstance(v, int): hy[k] += v
        assert hy['stale_rows'] > 0 and hy['h2h_removed'] > 0
        mc = next(e for e in evs if e['home'] == 'Man City')
        c = H.build_ctx(mc)
        assert H.league_mu(c)[1] == 'league' and c['xg_info']['kind'] == 'real'
    finally:
        H.ENRICH_STATE.update(now=None, slate_mu={}, gmu=None, lake={}, news={})


# =====================================================================  data ledger (D12)
def _census_groups():
    paths = ROOT / '.tmp' / 'census' / 'paths.txt'
    groups = set()
    if paths.is_file():
        for line in paths.read_text(encoding='utf-8').splitlines()[1:]:
            parts = line.split()
            if len(parts) < 3 or not parts[2].startswith('e.'):
                continue
            seg = parts[2][2:].split('.')
            seg0 = seg[0].split('[')[0]
            if seg0 in ('stats', 'odds') and len(seg) > 1:
                groups.add(f"{seg0}.{seg[1].split('[')[0]}")
            elif seg0 == 'xg' and len(seg) > 2:
                groups.add(f"xg.{seg[2].split('[')[0]}")
            groups.add(seg0)
        return groups
    if FROZEN_SNAP.is_file():
        with gzip.open(FROZEN_SNAP, 'rt', encoding='utf-8') as f:
            d = json.load(f)
        for e in d['events']:
            groups |= set(e)
            groups |= {f'stats.{k}' for k in (e.get('stats') or {})}
            groups |= {f'odds.{k}' for k in (e.get('odds') or {})}
            groups |= {f'xg.{k}' for sd in ('home', 'away') for k in ((e.get('xg') or {}).get(sd) or {})}
        return groups
    return None


def test_data_ledger_covers_every_census_group():
    groups = _census_groups()
    if groups is None:
        pytest.skip('no census paths and no frozen snapshot')
    missing = sorted(g for g in groups if g not in H.DATA_LEDGER)
    assert not missing, missing
    for name, d in H.DATA_LEDGER.items():
        assert d['use'] in ('consumed', 'context', 'unused'), name
        assert d['status'] in ('core', 'enrichment'), name
        if d['use'] == 'unused':
            assert len(d['reason']) >= 20, name
        else:
            assert d['where'], name
    if FROZEN.joinpath('inputs_2026-10-28.json').is_file():
        inp = json.loads(FROZEN.joinpath('inputs_2026-10-28.json').read_text(encoding='utf-8'))
        assert not [k for k in inp if f'inputs.{k}' not in H.DATA_LEDGER]


# =====================================================================  frozen acceptance run
@pytest.mark.skipif(not FROZEN_SNAP.is_file(), reason='frozen 10-28 snapshot absent')
def test_frozen_run_analyst_off(tmp_path, monkeypatch):
    inp = FROZEN / 'inputs_2026-10-28.json'
    monkeypatch.setitem(H.CFG, 'max_odds', 3.0)          # the frozen baseline (4,559 gated legs) is the old 1.25-3.00 band
    monkeypatch.setitem(H.CFG, 'min_odds', 1.25)         # ... and the policy before the owner's 2026-11-09 decisions
    for k in ('HFPTS_FAV_MARKETS', 'HFPTS_UNDERDOG_GUARD', 'HFPTS_LOWCONF_NONSENIOR'):
        monkeypatch.setenv(k, 'off')
    spath, slate, method = H.run_pipeline('2026-10-28', str(inp) if inp.is_file() else None, [str(FROZEN_SNAP)], NOW, tmp_path, 'off')
    assert H.validate_slate(slate) == []
    assert len(slate['top39']) == 40 and slate['boardCounts']['selectedRows'] == 40
    assert len(method['records']) == len(slate['fixtureReports']) == 399
    assert method['census']['exposure']['violations'] == []
    assert method['census']['gated'] == 4559
    for k, legs in method['slips'].items():
        assert len({l['eventId'] for l in legs}) == len(legs)                    # one leg per fixture per slip
        assert len(legs) <= method['slips_meta'][k]['max_legs']
    old = FROZEN / 'method_2026-10-28.json'
    if old.is_file():
        rep = H.compare_docs(method, json.loads(old.read_text(encoding='utf-8')))
        assert rep['board']['new'] == 40 and rep['board']['old'] == 39


def test_verifier_prompt_forbids_cross_slip_one_per_fixture_removals():
    """[2026-10-29] The first real-model run on the frozen 10-28 slate: Sonnet issued ~40 REMOVEs citing 'same game as another
    leg, one market per fixture', because a batch holds every slip's legs of a fixture. The engine enforces one-per-fixture per
    slip, so the prompt must say that duplicates across slips are normal and a REMOVE drops the leg from every slip."""
    p = H.build_prompt([{'leg': {'legId': 'x|y'}}])
    assert 'ONE-PER-FIXTURE IS THE ENGINE' in p
    assert 'NEVER REMOVE or MODIFY a leg because another leg of the same fixture' in p
    assert 'EVERY slip' in p
    assert H.PROMPT_VERSION == 'sfpt-verifier-v5'


def test_parse_ts_naive_is_utc_and_comparable():
    assert H.parse_ts('2026-11-01T10:00:00').tzinfo is not None
    assert H.parse_ts('2026-11-01T10:00:00') == H.parse_ts('2026-11-01T10:00:00Z')


def test_coerced_verdict_is_not_a_review():
    pk = {'pickId': 'x', 'alternatives': []}
    assert H.validate_verdict({'verdict': 'REMOVE'}, pk).get('coerced') is True
    assert H.parse_verdicts(json.dumps({'verdicts': [{'pickId': 'x', 'verdict': 'REMOVE'}]}), {'x': pk}) == {}
    assert H.parse_verdicts(json.dumps({'verdicts': []}), {'x': pk}) == {}


def test_calibration_shrinks_edge_and_is_off_for_the_pure_skill(monkeypatch):
    r = {'p_mkt': 0.70, 'p_comb': 0.80, 'p_stats': 0.85, 'W': 3.0, 'sd': 0.05, 'push': 0.0, 'tier': 'A', 'fam': 'Goals O/U'}
    monkeypatch.delenv('HFPTS_ENRICH', raising=False)
    monkeypatch.delenv('HFPTS_CALIB', raising=False)
    assert H.cal_p(r) == pytest.approx(0.70 + H.CFG['calib_lambda'] * 0.10)
    assert H.calib_penalty(r) == 0.0
    assert H.calib_penalty(dict(r, fam='BTTS')) == H.CFG['calib_btts_pen']
    assert H.calib_penalty(dict(r, W=4.5)) == H.CFG['calib_bigW_pen']
    monkeypatch.setenv('HFPTS_CALIB', 'off')
    assert H.cal_p(r) == 0.80 and H.calib_penalty(dict(r, fam='BTTS')) == 0.0
    monkeypatch.delenv('HFPTS_CALIB')
    monkeypatch.setenv('HFPTS_ENRICH', 'off')          # pure skill: parity with the reference, never calibrated
    assert H.cal_p(r) == 0.80



# =====================================================================  pattern-first ranking (2026-11-01)
def patrow(eid, key='18|O|2.5', fam='Goals O/U', odds=1.4, freq=0.85, ps=0.8, pm=0.7, sd=0.04, sel=None, **kw):
    """A row whose sources carry real team-form frequencies, so it passes the pattern qualifier."""
    r = mkrow(eid, key=key, fam=fam, odds=odds, ps=ps, pm=pm, sd=sd, p=(ps + pm) / 2, **kw)
    if sel:
        r['selection'] = sel
    r['srcs'] = [{'name': 'home last games', 'p': freq, 'raw': freq, 'n': 5, 'w': 1.0, 'kind': 'freq'},
                 {'name': 'away last games', 'p': freq, 'raw': freq, 'n': 5, 'w': 1.0, 'kind': 'freq'},
                 {'name': 'form-goals model', 'p': ps, 'raw': ps, 'n': 5, 'w': 0.8, 'kind': 'model'}]
    if kw.get('xg'):
        r['srcs'].append({'name': 'xG model', 'p': ps, 'raw': ps, 'n': 10, 'w': 1.0, 'kind': 'model'})
    r['score_cand'] = H.score(r, 'candidates'); r['score_acca'] = H.score(r, 'acca')
    return r


def test_source_weight_floor_is_lower_for_half_markets_and_whole_lines_only_with_enrichment(monkeypatch):
    monkeypatch.setenv('HFPTS_ENRICH', 'on')
    base = dict(n_src=5, core_n_src=5, W=1.5, core_W=1.5, p_stats=0.8, p_mkt=0.7, odds=1.4, push=0.0, ev=0.0, synthetic=False)
    weh = dict(base, fam='Win Either Half', key='50|Yes')
    over25 = dict(base, fam='Goals O/U', key='18|O|2.5')
    over3 = dict(base, fam='Goals O/U', key='18|O|3')
    assert H.passes(weh, 1.25, 3.0) and H.passes(over3, 1.25, 3.0)             # 1.4 / 1.5 floors
    assert H.passes(over25, 1.25, 3.0)                                           # owner 2026-11-04: general floor 1.8 -> 1.5
    assert not H.passes(dict(over25, W=1.45, core_W=1.45), 1.25, 3.0)
    monkeypatch.setenv('HFPTS_MIN_W', '1.8')                                    # HFPTS_MIN_W restores the skill's 1.8 for half lines
    assert not H.passes(over25, 1.25, 3.0) and H.passes(weh, 1.25, 3.0)
    monkeypatch.delenv('HFPTS_MIN_W')
    assert not H.passes(dict(weh, W=1.3, core_W=1.3), 1.25, 3.0)
    monkeypatch.setenv('HFPTS_ENRICH', 'off')                                   # the pure skill keeps 1.8 everywhere
    assert not H.passes(weh, 1.25, 3.0) and not H.passes(over3, 1.25, 3.0)


def test_both_halves_under_15_no_is_an_over_direction_market():
    assert H.bh_over_direction({'selection': 'Both Halves Under 1.5 - No'})       # at least one half with 2+ goals
    assert H.bh_over_direction({'selection': 'Both Halves Over 1.5 - Yes'})
    assert not H.bh_over_direction({'selection': 'Both Halves Under 1.5 - Yes'})
    assert not H.bh_over_direction({'selection': 'Both Halves Over 1.5 - No'})
    r = {'fam': 'Halves Specials', 'selection': 'Both Halves Under 1.5 - No', 'key': '59|1.5|No',
         'xg_kind': 'real', 'srcs': [{'name': 'xG model'}]}
    assert H.pat_class('GOALS_ONLY', r) == 'bothhalves'
    assert H.SLIP_FAMILIES['GOALS_ONLY'](r)                                       # eligible for the Goals slip (real xG), not Defence & Results
    assert not H.SLIP_FAMILIES['RESULTS'](r)


def test_pattern_qualifier_applies_sonnets_rules():
    assert H.pat_ok(patrow('q1'))
    assert not H.pat_ok(patrow('q2', ps=0.55))                   # stats hit < 60%
    assert not H.pat_ok(patrow('q3', sd=0.10))                   # sources split
    assert not H.pat_ok(patrow('q4', ev=-0.1))                   # EV < -6%
    thin = patrow('q5'); thin['srcs'] = thin['srcs'][:1]
    assert not H.pat_ok(thin)                                    # fewer than 2 team-form sources


def test_pattern_ranking_ignores_price_and_books_whole_set(monkeypatch):
    monkeypatch.delenv('HFPTS_RANK', raising=False)
    P = params()
    assert P['max_legs']['GOALS_ONLY'] == 50 and P['max_legs']['BTTS_GG'] == 40 and P['max_legs']['ELITE_BANKERS'] == 15
    # same pattern strength, very different prices: price must not decide the order
    pool = [patrow('a1', odds=1.25, freq=0.80, ev=0.0, xg=True), patrow('a2', odds=2.40, freq=0.90, ev=0.0, xg=True),
            patrow('a3', odds=1.60, freq=0.85, ev=0.0, xg=True)]
    slips, cores, _ = H.build_slips(pool, P)
    assert [r['eventId'] for r in slips['GOALS_ONLY']] == ['a2', 'a3', 'a1']       # by frequency strength, not by price
    assert [r['eventId'] for r in slips['TOP39']] == ['a2', 'a3', 'a1']
    # a weak pattern is not padded in
    pool.append(patrow('a4', freq=0.55, ps=0.58, ev=0.0, xg=True))
    assert 'a4' not in {r['eventId'] for r in H.build_slips(pool, P)[0]['GOALS_ONLY']}


def test_line_relative_z_lets_a_strong_over_25_compete_with_an_easy_line(monkeypatch):
    monkeypatch.delenv('HFPTS_RANK', raising=False)
    easy = [patrow(f'z{i}', key='1|O|0.5', fam='Team Goals', freq=0.90 - i * 0.002, ps=0.85) for i in range(9)]
    hard = [patrow(f'h{i}', key='18|O|2.5', freq=0.62 + i * 0.01, ps=0.66) for i in range(8)] + [patrow('hx', key='18|O|2.5', freq=0.92, ps=0.90)]
    H.annotate_pattern_z(easy + hard)
    hx = next(r for r in hard if r['eventId'] == 'hx')
    assert hx['pat_z'] > 2 and max(r['pat_z'] for r in easy) < hx['pat_z']
    assert H.pat_rank('GOALS_ONLY', hx) > H.pat_score(hx)


def test_goals_slip_holds_real_xg_fixtures_only_and_books_its_own_code(monkeypatch, tmp_path):
    monkeypatch.delenv('HFPTS_RANK', raising=False)
    P = H.load_slip_params(core_v1_params_path(tmp_path))                     # core-v1 rollback: Goals keeps its own Core code
    real = patrow('xr', xg=True); real['xg_kind'] = 'real'
    proxy = patrow('xp', xg=True); proxy['xg_kind'] = 'proxy'
    for r in (real, proxy):
        r['srcs'].append({'name': 'xG model', 'p': 0.8, 'raw': 0.8, 'n': 10, 'w': 0.5, 'kind': 'model'})
    assert H.slip_eligible('GOALS_ONLY', real, P) and not H.slip_eligible('GOALS_ONLY', proxy, P)
    slips, cores, reasons = H.build_slips([real, proxy], P)
    assert [r['eventId'] for r in slips['GOALS_ONLY']] == ['xr']
    meta = H.slips_meta_of(slips, cores, reasons, P)
    assert meta['GOALS_ONLY']['book_by_default'] and not meta['GOALS_ONLY']['display_only'] and 'GOALS_ONLY_CORE' in meta
    assert 'XG_BACKED' not in meta and 'DEFENCE' not in meta and 'SPECIALS' not in meta


def test_modify_goes_to_any_family_by_pattern_strength_and_the_swap_keeps_the_rank(monkeypatch):
    monkeypatch.setenv('HFPTS_ENRICH', 'on')
    monkeypatch.delenv('HFPTS_RANK', raising=False)
    weak = patrow('m1', key='29|No', fam='BTTS', freq=0.62, ps=0.64, pm=0.60, ev=0.0)
    strong_other_family = patrow('m1', key='18|U|3.5', fam='Goals O/U', freq=0.90, ps=0.86, pm=0.70, ev=0.0)
    mid_same_family = patrow('m1', key='29|Yes', fam='BTTS', freq=0.66, ps=0.66, pm=0.60, ev=0.0)
    for r in (weak, strong_other_family, mid_same_family):
        r.update(n_src=5, core_n_src=5, W=2.5, core_W=2.5, gate_penalty=0)
    priced = [weak, strong_other_family, mid_same_family]
    tgt = H.pattern_target(weak, priced, 1.25, 3.0)
    assert tgt is strong_other_family                        # best pattern across ALL families, not the same-family sibling
    alts = H.alternatives_of(weak, priced, 1.25, 3.0)
    assert alts[0]['key'] == '18|U|3.5' and {a['market'] for a in alts} == {'Goals O/U', 'BTTS'}
    strong_other_family['pat_inherit'] = 0.99                # a Sonnet-approved swap takes the original's place
    assert H.pat_rank('GOALS_ONLY', strong_other_family) >= 0.99
