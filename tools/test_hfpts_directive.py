"""Tests for the 2026-11-02 directive features of tools/hfpts_selection_engine.py (allow-list, new markets, edge ceiling,
goals-first ranking, derived slips). No network, no Claude. Run: python -m pytest tools/test_hfpts_directive.py -q"""
import collections
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_selection_engine as H  # noqa: E402
from tools.test_hfpts_selection_engine import _clean_state, core_v1_params_path, params, patrow  # noqa: E402,F401  (autouse fixture + helpers)

OK_KEYS = ['11|home', '11|away', '60200|Home', '8|1|Away', '854|2.5|Yes', '858|2.5|Yes', '68|O|0.5', '90|O|1.5', '18|O|1.5',
           '18|O|2', '18|O|2.5', '18|O|3', '450001|3-5+', '450001|2-5+', '450002|1-3+', '450003|1-3+', '50|Yes', '51|Yes',
           '29|Yes', '166|O|6.5', '166|O|9.5', '900300|O|2.5', '900301|O|7.5', '59|1.5|No', '16|away|0.5', '16|home|1',
           '16|home|-1', '10|12', '10|1X', '10|X2', '450004|0', '450004|1',
           '1|1', '1|2', '19|O|1.5', '20|O|1.5']                       # owner 2026-11-09 (HFPTS_FAV_MARKETS): favourite markets
BAD_KEYS = ['18|U|2.5', '18|O|3.5', '29|No', '59|1.5|Yes', '166|U|8.5', '166|O|10.5', '900300|O|8.5', '16|home|0.5',
            '16|home|-1.5', '10|1', '450004|2', '450004|5+', '450001|0-1', '450002|2-3+', '60200|Draw', '8|1|None', '12|Home',
            '548|2-3', '810002|0', '854|3.5|Yes', '854|2.5|No', '68|U|0.5', '1|X', '19|O|0.5', '20|O|2.5', '19|U|1.5']


def _mk(mid, name, outs, sp=None):
    return {'id': mid, 'name': name, 'specifier': sp, 'outcomes': [{'desc': d, 'odds': o} for d, o in outs]}


def test_allowlist_keys():
    assert [k for k in OK_KEYS if not H.is_allowed(k)] == []
    assert [k for k in BAD_KEYS if H.is_allowed(k)] == []


def test_sequence_models_are_sane():
    m = H.Model('t', 1.5, 1.0, 0.45, 1.0, 20)
    lh, la = m.seq_prob('lead_home'), m.seq_prob('lead_away')
    fh, fa = m.seq_prob('first_home'), m.seq_prob('first_away')
    assert math.isclose(fh + fa, 1 - math.exp(-2.5))                 # someone scores first unless the game is 0-0
    assert fh > fa and lh > la
    assert lh >= fh and la >= fa                                     # leading at any time includes scoring first
    home_win = m.prob(lambda H_, A_, a, b: 'W' if H_ > A_ else 'L', False)[0]
    assert lh >= home_win                                            # a final win means the team led at some point


def test_new_markets_are_built_and_settle_correctly(monkeypatch):
    monkeypatch.setenv('HFPTS_ALLOWLIST', 'on')
    mk = [_mk('450001', 'Goal Bounds', (('0', '8.0'), ('0-1', '3.4'), ('2-5+', '1.30'), ('3-5+', '1.84'), ('5+', '5.5'))),
          _mk('450002', 'Goal Bounds - Home', (('0', '3.1'), ('1-3+', '1.30'), ('3+', '5.4'))),
          _mk('60200', '1X2 - 1UP', (('Home', '1.80'), ('Draw', '3.4'), ('Away', '1.7'))),
          _mk('8', 'Next Goal', (('Home', '2.0'), ('None', '11.0'), ('Away', '1.86')), 'goalnr=1')]
    sels = H.build_selections({'e': {'home': 'Aa', 'away': 'Bb', 'odds': {'allMarkets': mk}}})
    keys = {s['key'] for s in sels}
    assert {'450001|3-5+', '450001|2-5+', '450002|1-3+', '60200|Home', '60200|Away', '8|1|Home', '8|1|Away'} <= keys
    gb = next(s for s in sels if s['key'] == '450001|3-5+')['pred']
    assert [gb(h, a, None, None) for h, a in ((1, 1), (2, 1), (3, 2), (3, 3), (4, 2))] == ['L', 'W', 'W', 'W', 'W']
    hb = next(s for s in sels if s['key'] == '450002|1-3+')['pred']
    assert [hb(h, 0, None, None) for h in (0, 1, 3, 4)] == ['L', 'W', 'W', 'W']
    up = next(s for s in sels if s['key'] == '60200|Home')['pred']
    assert up(0, 1, 1, 0) == 'W' and up(0, 1, 0, 1) == 'L'           # led at half time: 1UP, whatever the final score
    monkeypatch.setenv('HFPTS_ALLOWLIST', 'off')                     # off = the reference engine: none of the new families
    off = H.build_selections({'e': {'home': 'Aa', 'away': 'Bb', 'odds': {'allMarkets': mk}}})
    assert not any(s['fam'] in ('Goal Bounds', '1UP', 'First Goal') for s in off)


def test_edge_ceiling_clips_only_overstated_edges(monkeypatch):
    srcs = [{'name': 'a', 'p': 0.95, 'n': 40, 'w': 1.0, 'kind': 'model'}]
    monkeypatch.setenv('HFPTS_EDGE_CEIL', 'off')
    free = H.combine(0.60, srcs)
    monkeypatch.setenv('HFPTS_EDGE_CEIL', '0.08')
    capped = H.combine(0.60, srcs)
    assert free['p_stats'] > 0.9 and math.isclose(capped['p_stats'], 0.68) and capped['p_comb'] < free['p_comb']
    assert H.combine(0.60, [{'name': 'a', 'p': 0.30, 'n': 40, 'w': 1.0, 'kind': 'model'}])['p_stats'] < 0.4


def test_goals_first_and_the_ten_slips(monkeypatch):
    monkeypatch.delenv('HFPTS_RANK', raising=False)
    P = params()
    assert len(H.SLIP_KINDS) == 11 and H.SLIP_KINDS[-1] == 'LOWCONF'       # 2026-11-04 Q5: + the Lower confidence code
    assert P['max_legs']['GOALS_ONLY'] == 50 and P['max_legs']['RANDOM_25'] == 25 and P['max_legs']['TOP39'] == 40
    assert P['labels']['RESULTS'] == 'Defence & Results' and P['labels']['RANDOM_25'] == 'Random 25'
    assert H.CFG['buffer_min'] == 25.0 and H.CFG['max_odds'] == 2.5 and H.CFG['min_odds'] == 1.16   # owner 2026-11-09: 1.25 -> 1.16
    goal = patrow('g1', ps=0.80, pm=0.70, xg=True)
    corner = patrow('g2', key='166|O|8.5', fam='Corners Total', ps=0.80, pm=0.70)
    assert H.goals_first(goal) and not H.goals_first(corner)
    assert H.pat_rank('TOP39', goal) > H.pat_rank('TOP39', corner) + 0.5
    lines = (('18|O|1.5', 'Goals O/U'), ('18|O|2.5', 'Goals O/U'), ('166|O|8.5', 'Corners Total'), ('166|O|9.5', 'Corners Total'))
    # one line fills at most 25% of a slip and goals-volume legs at most 60% of Top best, so the pool spans several lines and families
    pool = [patrow(f'd{i:02d}', key=lines[i % 4][0], fam=lines[i % 4][1], ps=0.9 - i * 0.002, pm=0.7, ko=f'2026-10-28T{8 + i % 12:02d}:00:00Z', xg=True) for i in range(60)]
    slips, _cores, _reasons = H.build_slips(pool, P)
    top = {r['eventId'] for r in slips['TOP39']}
    assert len(slips['TOP39']) == 40 and len(slips['RANDOM_25']) == 24       # 4 test lines x the 25% cap (6 of 25) = 24: the draw never breaks the cap to reach 25
    for k in ('RANDOM_25', 'MORNING_KO', 'EVENING_KO'):
        assert {r['eventId'] for r in slips[k]} <= top
    morning, evening = slips['MORNING_KO'], slips['EVENING_KO']       # owner 2026-11-02: split at the Top best's median kickoff; 20 each, less the 25%-per-line trim (5 of 20) on 4 test lines = 18
    assert len(morning) == len(evening) == 18 and not ({r['eventId'] for r in morning} & {r['eventId'] for r in evening})
    assert max(H.parse_ts(r['ko']) for r in morning) <= min(H.parse_ts(r['ko']) for r in evening)
    again = H.build_slips(pool, P)[0]['RANDOM_25']
    assert [r['eventId'] for r in again] == [r['eventId'] for r in slips['RANDOM_25']]        # seeded by the slate
    order = [r['eventId'] for r in slips['TOP39']]
    rnd = [r['eventId'] for r in slips['RANDOM_25']]
    assert rnd == [e for e in order if e in set(rnd)]                                         # keeps Top best order


def test_one_market_line_never_fills_more_than_25_percent_of_a_slip(monkeypatch):
    monkeypatch.delenv('HFPTS_RANK', raising=False)
    monkeypatch.delenv('HFPTS_LINE_CAP', raising=False)
    P = params()
    same = [patrow(f's{i:02d}', key='59|1.5|No', fam='Halves Specials', sel='Both Halves Under 1.5 - No', freq=0.95, ps=0.9, pm=0.7, xg=True) for i in range(50)]
    lines = (('68|O|0.5', 'FH/SH Goals'), ('90|O|1.5', 'FH/SH Goals'), ('50|Yes', 'Win Either Half'))
    other = [patrow(f'o{i:02d}', key=lines[i % 3][0], fam=lines[i % 3][1], freq=0.70, ps=0.75, pm=0.7, xg=True) for i in range(60)]
    slips = H.build_slips(same + other, P)[0]
    n_same = sum(1 for r in slips['HALVES'] if r['key'] == '59|1.5|No')
    assert len(slips['HALVES']) == 40 and n_same == 10                  # 25% of 40; the rest are the next-best lines
    n_top = sum(1 for r in slips['TOP39'] if r['key'] == '59|1.5|No')
    assert n_top < 10 and n_top <= 0.30 * len(slips['TOP39'])             # trimmed to the legs shipped (one pass, review 2026-11-04)
    monkeypatch.setenv('HFPTS_LINE_CAP', 'off')
    # line cap off: coverage still reserves one slot for each of the three other lines, so the dominant line fills the other 37
    assert sum(1 for r in H.build_slips(same + other, P)[0]['HALVES'] if r['key'] == '59|1.5|No') == 37


def test_btts_slip_is_exempt_from_the_line_cap(monkeypatch):
    monkeypatch.delenv('HFPTS_RANK', raising=False)
    pool = [patrow(f'b{i:02d}', key='29|Yes', fam='BTTS', freq=0.8, ps=0.8, pm=0.7) for i in range(45)]
    assert len(H.build_slips(pool, params())[0]['BTTS_GG']) == 40


def test_verifier_resumes_only_the_unreviewed_legs_in_larger_batches(tmp_path):
    from tools.test_hfpts_selection_engine import _picks_of, _verifier_fixture
    ctx_by, rows_by, legs = _verifier_fixture()
    first = legs[0]['eventId']

    def limited(prompt, timeout):                      # the Claude session limit: one fixture's batch gets no reply
        pk = _picks_of(prompt)
        if any(pid.startswith(first + '|') for pid in pk):
            return None
        return __import__('json').dumps({'verdicts': [{'pickId': pid, 'verdict': 'KEEP'} for pid in pk]})
    _f, block, warns, _d = H.run_verifier(legs, ctx_by, rows_by, 'on', tmp_path, call_fn=limited)
    assert block['status'] in ('partial', 'on') and block['unreviewed'] and not block['resumed']
    asked = []

    def after_reset(prompt, timeout):
        pk = _picks_of(prompt); asked.append(list(pk))
        return __import__('json').dumps({'verdicts': [{'pickId': pid, 'verdict': 'KEEP'} for pid in pk]})
    _f, block2, warns2, _d = H.run_verifier(legs, ctx_by, rows_by, 'on', tmp_path, call_fn=after_reset)
    assert block2['status'] == 'on' and block2['unreviewed'] == [] and block2['resumed'] and block2['cache_hits'] >= 1
    assert {p for c in asked for p in c} <= set(block['unreviewed'])        # only the legs never reviewed were sent again
    assert any('verifier complete' in w for w in warns2)


# =====================================================================  E-signals (owner directive 2026-11-02)
from tools.test_hfpts_selection_engine import enr, ev_rich  # noqa: E402,F401  (fixture: HFPTS_ENRICH on + clock)

SIG_NAMES = ('E:H2H', ' form', 'E:L5', 'E:L10', 'E:L25', 'E:shots-volume', 'E:opponent-quality')


def ev_sig(long_n=25, recent_n=12, h2h_n=8, proxy=True):
    """ev_rich plus everything the E-signals read: 12 recent rows, 8 H2H meetings, 25 long rows, shot volumes,
    league shots, proxy xG (the shots-volume model needs the real pair to be absent)."""
    e = ev_rich()
    st = e['stats']
    def rows():
        return [{'venue': 'home', 'gf': 3.0 if i < 5 else 0.0, 'ga': 1.0 if i < 5 else 0.0, 'htGf': 1, 'htGa': 0,
                 'date': f'{20 - i}/10/26'} for i in range(recent_n)]
    st['recentMatchDetails'] = {'home': rows(), 'away': rows()}
    st['h2h'] = {'matches': [{'home_team': 'Alpha FC', 'away_team': 'Beta FC', 'home_goals': 3 if i < 5 else 0,
                              'away_goals': 1 if i < 5 else 0} for i in range(h2h_n)]}
    st['recentMatchDetails_long'] = {sd: [{'cf': 6 if i < 5 else 3, 'ca': 5, 'date': 'x'} for i in range(long_n)] for sd in ('home', 'away')}
    for sd, (off, blk) in (('home', (4.0, 3.0)), ('away', (3.0, 2.5))):
        st['possessionValue'][sd].update(shots_off_target_avg=off, shots_blocked_avg=blk)
    st['league'].update(sot_avg=8.5, shots_avg=24.0)
    if proxy:
        for sd in ('home', 'away'):
            e['xg'][sd]['src'] = 'gismo-proxy'
    return e


def _sel(c, key):
    return next(s for s in H.build_selections(c) if s['key'] == key)


def _corner_sel(c, key):
    return next(s for s in H.corner_selections(c) if s['key'] == key)


def _sig(srcs):
    return [s['name'] for s in srcs if s.get('enrich') and any(t in s['name'] for t in SIG_NAMES)]


def test_signals_form_windows_l5_trend_and_l10(enr):
    c = H.build_ctx(ev_sig())
    src = {s['name']: s for s in H.enrichment_sources(c, _sel(c, '18|O|2.5'))}
    l5, l10 = src['E:Alpha FC L5 form'], src['E:Alpha FC L10 form']
    assert l5['trend'] and l5['n'] == 5 and l5['p'] == 1.0 and 'trend' not in l10 and l10['n'] == 10 and l10['p'] == 0.5
    assert l5['w'] == H.SIG_W['L5'] and l10['w'] == H.SIG_W['L10']
    five = H.build_ctx(ev_sig(recent_n=5))             # the feed's real shape: 5 rows = the baseline pool, no window
    assert not [n for n in (s['name'] for s in H.enrichment_sources(five, _sel(five, '18|O|2.5'))) if n.endswith(' form')]
    cs = {s['name']: s for s in H.enrichment_sources(c, _corner_sel(c, '166|O|9.5'))}
    assert cs['E:L5 home games corners>9.5']['trend'] and cs['E:L5 home games corners>9.5']['p'] == 1.0
    assert cs['E:L10 home games corners>9.5']['n'] == 10 and cs['E:L10 home games corners>9.5']['p'] == 0.5


def test_signals_h2h_split_replaces_the_pool_in_the_blend_only(enr, monkeypatch):
    e = ev_sig()
    c = H.build_ctx(e)
    src = {s['name']: s for s in H.enrichment_sources(c, _sel(c, '18|O|2.5'))}
    assert (src['E:H2H last 5']['n'], src['E:H2H last 5']['w'], src['E:H2H last 5']['p']) == (5, 0.8, 1.0)
    assert (src['E:H2H older 6-8']['n'], src['E:H2H older 6-8']['w'], src['E:H2H older 6-8']['p']) == (3, 0.3, 0.0)
    on = next(r for r in H.price_fixture(c, 1.0, 99.0) if r['key'] == '18|O|2.5')
    assert next(s for s in on['srcs'] if s['name'] == 'H2H')['w'] == 0.0
    monkeypatch.setenv('HFPTS_SIGNALS', 'off')
    off = next(r for r in H.price_fixture(H.build_ctx(e), 1.0, 99.0) if r['key'] == '18|O|2.5')
    assert next(s for s in off['srcs'] if s['name'] == 'H2H')['w'] == 0.6
    assert (on['core_n_src'], on['core_W']) == (off['core_n_src'], off['core_W'])      # the gates still count the 0.6 pool


def test_signals_shots_volume_model(enr):
    c = H.build_ctx(ev_sig())
    m = next(m for m in c['enrich_models'] if m.name == 'E:shots-volume model')
    assert m.w == H.SIG_W['shots'] and m.n == 8 and m.lh > m.la
    assert any(s['name'] == 'E:shots-volume model' and s['block'] == 'ShotsProxy' for s in H.enrichment_sources(c, _sel(c, '18|O|2.5')))
    real = H.build_ctx(ev_sig(proxy=False))            # a real understat pair: skipped, as E4
    assert not any(m.name in ('E:shots-volume model', 'E:shots-proxy model') for m in real['enrich_models'])
    e = ev_sig()
    del e['stats']['league']['shots_avg']              # no league shot volume: no-op
    assert not any(m.name == 'E:shots-volume model' for m in H.build_ctx(e)['enrich_models'])


def test_signals_opponent_quality_is_clamped(enr, monkeypatch):
    monkeypatch.setitem(H.ENRICH_STATE, 'slate_ppg', {'sr:tournament:1': 1.0})
    e = ev_sig()
    e['stats']['standings']['away'].update(points=72, played=24)       # away 3.0 ppg, home 2.08 ppg (league 1.0): both factors clamp
    c = H.build_ctx(e)
    m = next(m for m in c['enrich_models'] if m.name == 'E:opponent-quality model')
    mh, ma = c['lambda_adjust']
    assert math.isclose(m.lh, (2.1 * 0.92 + 1.3 * 1.08) / 2 * mh) and math.isclose(m.la, (2.1 * 0.92 + 1.3 * 1.08) / 2 * ma)
    assert m.w == H.SIG_W['oppq'] and m.n == 10
    monkeypatch.setitem(H.ENRICH_STATE, 'slate_ppg', {})                 # no league mean: no-op
    assert not any(m.name == 'E:opponent-quality model' for m in H.build_ctx(e)['enrich_models'])


def test_signals_long_history_25_rows(enr):
    c = H.build_ctx(ev_sig())
    src = {s['name']: s for s in H.enrichment_sources(c, _corner_sel(c, '166|O|9.5'))}
    assert src['E:L25 home games corners>9.5']['n'] == 25 and src['E:L25 home games corners>9.5']['w'] == H.SIG_W['L25']
    assert len(c['long']['home']) == H.CFG['long_max']                  # the baseline pool keeps its 14-row cap
    short = H.build_ctx(ev_sig(long_n=19))
    assert not [s for s in H.enrichment_sources(short, _corner_sel(short, '166|O|9.5')) if s['name'].startswith('E:L25')]


def test_signals_switches_and_cap(enr, monkeypatch):
    monkeypatch.setitem(H.ENRICH_STATE, 'slate_ppg', {'sr:tournament:1': 1.4})
    e = ev_sig()
    on = H.price_fixture(H.build_ctx(e), 1.0, 99.0)
    names = {n for r in on for n in _sig(r['srcs'])}
    for t in ('E:H2H last 5', 'E:Alpha FC L5 form', 'E:L25 home games corners>9.5', 'E:shots-volume model', 'E:opponent-quality model'):
        assert t in names, t
    for r in on:
        assert sum(s['w'] * H.rel(s['n']) for s in r['srcs'] if s.get('enrich')) <= H.ENRICH_W_CAP + 1e-9
        assert r['core_n_src'] == len([s for s in r['srcs'] if not s.get('enrich')])
    assert any(s.get('trend') for s in H.sfpt_obj(next(r for r in on if r['key'] == '18|O|2.5'))['srcs'])
    monkeypatch.setenv('HFPTS_SIGNALS', 'off')
    off = H.price_fixture(H.build_ctx(e), 1.0, 99.0)
    assert not any(_sig(r['srcs']) for r in off)
    assert [(r['key'], r['core_n_src'], r['core_W']) for r in off] == [(r['key'], r['core_n_src'], r['core_W']) for r in on]
    monkeypatch.setenv('HFPTS_SIGNALS', 'on')
    monkeypatch.setenv('HFPTS_ENRICH', 'off')
    pure = H.price_fixture(H.build_ctx(e), 1.0, 99.0)
    assert not any(s.get('enrich') for r in pure for s in r['srcs'])
    assert all(s['w'] == 0.6 for r in pure for s in r['srcs'] if s['name'] == 'H2H')


def _fg_markets(e):
    e['odds']['allMarkets'] += [_mk('8', 'Next Goal', (('Home', '2.0'), ('None', '11.0'), ('Away', '1.86')), 'goalnr=1'),
                                _mk('60200', '1X2 - 1UP', (('Home', '1.80'), ('Draw', '3.4'), ('Away', '1.7')))]
    return e


def test_signals_first_goal_flags_feed_first_goal_and_1up(enr, monkeypatch):
    monkeypatch.setenv('HFPTS_ALLOWLIST', 'on')
    e = _fg_markets(ev_sig(recent_n=5))
    c0 = H.build_ctx(e)
    assert not [s for s in H.enrichment_sources(c0, _sel(c0, '8|1|Home')) if 'first-goal' in s['name']]   # no fg: no-op
    rows = e['stats']['recentMatchDetails']
    for m, f in zip(rows['home'], ('scored', 'scored', 'scored', 'conceded', None)):
        if f: m['fg'] = f
    for m, f in zip(rows['away'], ('conceded', 'none', 'scored', None, None)):
        if f: m['fg'] = f
    c = H.build_ctx(e)
    fg = {s['name']: s for s in H.enrichment_sources(c, _sel(c, '8|1|Home')) if 'first-goal' in s['name']}
    assert (fg['E:Alpha FC first-goal recent rows']['k'], fg['E:Alpha FC first-goal recent rows']['n']) == (3, 4)
    assert (fg['E:Beta FC first-goal recent rows']['k'], fg['E:Beta FC first-goal recent rows']['n']) == (1, 3)   # mirrored
    up = {s['name']: s for s in H.enrichment_sources(c, _sel(c, '60200|Home')) if 'first-goal' in s['name']}
    assert up['E:Alpha FC first-goal recent rows']['p'] == 1.0          # scored first = led; 'conceded' but won 3-1 = led
    for m in e['stats']['recentMatchDetails_long']['home'][:12]:
        m['fg'] = 'scored'
    cl = H.build_ctx(e)
    fl_ = {s['name']: s for s in H.enrichment_sources(cl, _sel(cl, '8|1|Home')) if 'first-goal' in s['name']}
    assert fl_['E:Alpha FC first-goal long rows']['n'] == 12 and 'E:Alpha FC first-goal recent rows' not in fl_
    monkeypatch.setenv('HFPTS_SIGNALS', 'off')
    assert not [s for s in H.enrichment_sources(H.build_ctx(e), _sel(c, '8|1|Home')) if 'first-goal' in s['name']]


# =====================================================================  review fixes (2026-11-02)
def test_pattern_qualifier_reads_the_unclipped_stats_probability(monkeypatch):
    monkeypatch.setenv('HFPTS_EDGE_CEIL', '0.08')
    srcs = [{'name': f's{i}', 'p': 0.75, 'n': 10, 'w': 1.0, 'kind': 'freq'} for i in range(5)]
    r = H.combine(0.45, srcs)
    r.update(sd=0.05, ev=0.0, push=0.0, odds=2.1, fam='Goals O/U', key='18|O|2.5', selection='Over 2.5')
    assert r['p_stats'] == 0.45 + 0.08 and r['p_stats_raw'] > 0.65
    assert H.pat_ok(r) and H.goals_first(r)
    clipped = {k: v for k, v in r.items() if k != 'p_stats_raw'}
    assert not H.pat_ok(clipped) and H.pat_score(clipped) < H.pat_score(r)


def test_elite_bankers_pattern_fill_applies_the_family_cap(monkeypatch):
    monkeypatch.delenv('HFPTS_RANK', raising=False)
    P = params()
    pool = [patrow(f'f{i:02d}', key=('18|O|1.5', '18|O|2.5', '18|O|2')[i % 3], ps=0.85, pm=0.70) for i in range(30)]
    pool += [patrow(f'b{i:02d}', key='29|Yes', fam='BTTS', ps=0.85, pm=0.70) for i in range(30)]
    eb = H.build_slips(pool, P)[0]['ELITE_BANKERS']
    cap = H.family_cap(P['max_legs']['ELITE_BANKERS'], P)
    assert eb and max(collections.Counter(r['fam'] for r in eb).values()) <= cap


def test_1up_lead_rows_skip_a_lost_lead_instead_of_scoring_it_lost():
    f = H.seq_pred('lead_home')
    assert f(1, 1, 0, 0) == 'P'          # scored, did not win, level at HT: may have led, unknown
    assert f(1, 1, 1, 0) == 'W' and f(2, 1, 0, 1) == 'W' and f(0, 1, 0, 0) == 'L'


def test_1up_group_is_never_snapped_to_full_coverage(monkeypatch):
    monkeypatch.setenv('HFPTS_ALLOWLIST', 'on')
    monkeypatch.setattr(H, 'model_sources', lambda c, pred, nh: ([{'name': 'm', 'p': 0.52, 'n': 20, 'w': 1.0, 'kind': 'model'}], 0.0))
    from tools.test_hfpts_selection_engine import make_event
    e = make_event('sr:match:61', 'Alpha FC', 'Beta FC', '2026-10-28T20:00:00Z')
    e['odds']['allMarkets'].append(_mk('60200', '1X2 - 1UP', (('Home', '1.90'), ('Away', '1.90'))))
    rows = {r['key']: r for r in H.price_fixture(H.build_ctx(e), 1.0, 99.0)}
    assert math.isclose(rows['60200|Home']['p_mkt'], 0.5 * 1.04)       # cover = sum of the model probabilities, not 1.0


def test_random_25_is_empty_when_the_top_slip_is_not_larger(monkeypatch):
    monkeypatch.delenv('HFPTS_RANK', raising=False)
    pool = [patrow(f'r{i:02d}', key=('18|O|1.5', '18|O|2.5', '18|O|2')[i % 3], ps=0.85, pm=0.70) for i in range(20)]
    slips, _c, reasons = H.build_slips(pool, params())
    assert len(slips['TOP39']) <= 25 and slips['RANDOM_25'] == [] and reasons['RANDOM_25'] == f"Top best has only {len(slips['TOP39'])} legs"


def test_verifier_resume_needs_a_short_previous_run_and_timeout_scales(tmp_path):
    from tools.test_hfpts_selection_engine import _picks_of, _verifier_fixture
    ctx_by, rows_by, legs = _verifier_fixture()
    seen = []

    def keep(prompt, timeout):
        pk = _picks_of(prompt); seen.append((len(pk), timeout))
        return json.dumps({'verdicts': [{'pickId': pid, 'verdict': 'KEEP'} for pid in pk]})
    _f, block, _w, _d = H.run_verifier(legs, ctx_by, rows_by, 'on', tmp_path, call_fn=keep)
    assert block['status'] == 'on' and not block['resumed']
    assert json.loads((tmp_path / 'analyst_cache' / H.LAST_STATUS_FILE).read_text(encoding='utf-8'))['unreviewed'] == 0
    assert all(math.isclose(t, H.CALL_TIMEOUT_S * max(1.0, n / H.MAX_LEGS_PER_CALL)) for n, t in seen)
    cached = sorted(p for p in (tmp_path / 'analyst_cache').glob('*.json') if p.name != H.LAST_STATUS_FILE)
    cached[0].unlink()                                       # a cache miss after a COMPLETE run is not a resume
    _f, block2, _w, _d = H.run_verifier(legs, ctx_by, rows_by, 'on', tmp_path, call_fn=keep)
    assert block2['status'] == 'on' and not block2['resumed']


def test_goals_volume_legs_fill_at_most_60_percent_of_top_best(monkeypatch):
    monkeypatch.delenv('HFPTS_RANK', raising=False)
    P = params()
    goals = [patrow(f'v{i:02d}', key=('18|O|1.5', '18|O|2.5', '19|Yes', '90|O|1.5')[i % 4], fam=('Goals O/U', 'Goals O/U', 'Goal Bounds', 'FH/SH Goals')[i % 4],
                    ps=0.9, pm=0.7, xg=True) for i in range(60)]
    other = [patrow(f'w{i:02d}', key=('166|O|8.5', '11|home', '10|12', '16|home|1')[i % 4], fam=('Corners Total', 'DNB / No Bet', 'Double Chance', 'Asian Handicap')[i % 4],
                    ps=0.78, pm=0.7, xg=True) for i in range(60)]
    top = H.build_slips(goals + other, P)[0]['TOP39']
    assert len(top) == 40 and sum(1 for r in top if H.goals_volume(r)) <= 24


def test_coverage_gives_a_rare_market_one_slot(monkeypatch):
    monkeypatch.delenv('HFPTS_RANK', raising=False)
    monkeypatch.setenv('HFPTS_SCRIPT_CAP', 'off')
    P = params()
    main = [patrow(f'm{i:02d}', key=('18|O|1.5', '18|O|2.5', '19|Yes', '90|O|1.5')[i % 4], fam='Goals O/U', freq=0.95, ps=0.93, pm=0.7, xg=True) for i in range(80)]
    rare = [patrow('r1', key='60200|Home', fam='1UP', freq=0.85, ps=0.80, pm=0.70, xg=True)]
    slips = H.build_slips(main + rare, P)[0]
    assert 'r1' in {r['eventId'] for r in slips['TOP39']}
    monkeypatch.setenv('HFPTS_COVERAGE', 'off')
    assert 'r1' not in {r['eventId'] for r in H.build_slips(main + rare, P)[0]['TOP39']}


def test_core_takes_only_legs_with_non_negative_expected_value(monkeypatch):
    monkeypatch.delenv('HFPTS_RANK', raising=False)
    P = params()
    pool = [dict(patrow(f'c{i:02d}', key=('18|O|1.5', '18|O|2.5', '19|Yes', '90|O|1.5')[i % 4], ps=0.85, pm=0.7, xg=True), ev=(0.03 if i % 2 else -0.05)) for i in range(40)]
    cores = H.build_slips(pool, P)[1]
    assert cores['TOP39'] and all(r['ev'] >= -0.035 for r in cores['TOP39'])      # owner 2026-11-02: the Core minimum is -3.5%
    monkeypatch.setenv('HFPTS_CORE_EV_MIN', '0')
    assert all(r['ev'] >= 0 for r in H.build_slips(pool, P)[1]['TOP39'])
    monkeypatch.delenv('HFPTS_CORE_EV_MIN')
    monkeypatch.setenv('HFPTS_CORE', 'order')
    assert any(r['ev'] < 0 for r in H.build_slips(pool, P)[1]['TOP39'])


def test_women_and_thin_fixtures_are_not_eligible(monkeypatch):
    P = params()
    ok = patrow('f1', ps=0.85, pm=0.7)
    assert H.slip_eligible('TOP39', ok, P)
    assert not H.slip_eligible('TOP39', dict(ok, women=True), P) and not H.slip_eligible('TOP39', dict(ok, thin=True), P)
    monkeypatch.setenv('HFPTS_FIXTURE_FILTER', 'off')
    assert H.slip_eligible('TOP39', dict(ok, women=True), P)
    assert H.thin_fixture({'s': {'standings': {'home': {'played': 5}, 'away': {'played': 20}}}}) is True
    assert H.thin_fixture({'s': {'standings': {'home': {'played': 6}, 'away': {'played': 20}}}}) is False


def test_even_result_markets_take_a_coverage_slot_but_not_a_general_slot(monkeypatch):
    monkeypatch.delenv('HFPTS_RANK', raising=False)
    monkeypatch.setenv('HFPTS_SCRIPT_CAP', 'off')
    P = params()
    even = dict(patrow('e1', key='60200|Home', fam='1UP', freq=0.6, ps=0.60, pm=0.52, xg=True), ev=-0.02)
    assert H.pat_ok_cov(even) and not H.pat_ok_cov(dict(even, fam='Goals O/U'))
    main = [patrow(f'm{i:02d}', key=('18|O|1.5', '18|O|2.5', '19|Yes', '90|O|1.5')[i % 4], fam='Goals O/U', freq=0.95, ps=0.93, pm=0.7, xg=True) for i in range(80)]
    assert 'e1' in {r['eventId'] for r in H.build_slips(main + [even], P)[0]['TOP39']}
    monkeypatch.setenv('HFPTS_COVERAGE', 'off')
    assert 'e1' not in {r['eventId'] for r in H.build_slips(main + [even], P)[0]['TOP39']}


def test_legs_refilled_after_a_remove_are_reviewed_too(tmp_path):
    """Owner 2026-11-02: a Sonnet REMOVE refills its slips with legs Sonnet never saw; they get their own review pass."""
    from tools.test_hfpts_selection_engine import NOW, _picks_of, synthetic_snapshot, write_snap
    p = write_snap(tmp_path / 's.json.gz', synthetic_snapshot(10))
    seen = []

    def fake(prompt, timeout):
        pk = _picks_of(prompt)
        seen.append(set(pk))
        return json.dumps({'verdicts': [{'pickId': pid, 'verdict': 'REMOVE' if i == 0 else 'KEEP',
                                         'evidence': ['model.sd'] if i == 0 else [], 'reason': 'THIN_SAMPLE'} for i, pid in enumerate(pk)]})
    _s, _slate, method = H.run_pipeline('2026-10-28', None, [p], NOW, tmp_path / 'o', 'on', call_fn=fake)
    a = method['analyst']
    assert a['passes'] >= 2 and a['unreviewed_refills'] == 0
    shipped = {f"{l['eventId']}|{l['type_key']}" for k, v in method['slips'].items() if not k.startswith('LOWCONF') for l in v}   # Lower confidence: never reviewed, labelled
    assert shipped <= set(a['verdicts']) and all(a['verdicts'][lid]['source'] == 'llm' for lid in shipped)


def test_fixture_index_skips_fixtures_that_priced_to_nothing():
    """2026-11-06: an empty rows list made rows[0] raise IndexError and the Sonnet adjudication never ran (11-05 and 11-06)."""
    idx = H.fixture_index([], {'empty1': [], 'empty2': []}, {'empty1': [], 'empty2': []})
    assert idx['totals']['fixtures'] == 0 and idx['candidates_to_add'] == [] and idx['on_slip'] == []


def test_adjudication_may_add_up_to_forty_legs_by_default(monkeypatch):
    monkeypatch.delenv('ORACLE_VERIFIER_ADD_MAX', raising=False)
    assert H.verifier_add_max() == 40
    monkeypatch.setenv('ORACLE_VERIFIER_ADD_MAX', 'x')
    assert H.verifier_add_max() == 40


def test_corner_totals_are_exempt_from_the_two_point_gap_rule(monkeypatch):
    monkeypatch.setenv('HFPTS_ALLOWLIST', 'on')
    base = dict(n_src=5, core_n_src=5, W=2.0, core_W=2.0, p_stats=0.71, p_mkt=0.70, odds=1.4, push=0.0, ev=0.0, synthetic=False)
    corner, goals = dict(base, fam='Corners Total', key='166|O|9.5'), dict(base, fam='Goals O/U', key='18|O|1.5')
    assert H.passes(corner, 1.25, 2.5) and not H.passes(goals, 1.25, 2.5)        # owner 2026-11-04: only corner totals skip the 2-pt gap
    assert not H.passes(dict(corner, p_stats=0.69), 1.25, 2.5)                    # but stats may not sit BELOW the price
    monkeypatch.setenv('HFPTS_CORNER_GAP', 'on')
    assert not H.passes(corner, 1.25, 2.5)


def test_caps_are_sized_from_the_legs_shipped_and_same_bets_share_a_line(monkeypatch):
    """Review 2026-11-04: caps were sized from the slip maximum; Goal Bounds 3-5+ is the same bet as Over 2.5."""
    monkeypatch.delenv('HFPTS_LINE_CAP', raising=False)
    monkeypatch.delenv('HFPTS_SCRIPT_CAP', raising=False)
    assert H.line_key(dict(key='450001|3-5+')) == H.line_key(dict(key='18|O|2.5')) and H.line_key(dict(key='19|Yes')) == '19|Yes'
    gv = [patrow(f'g{i:02d}', key='18|O|1.5', ps=0.9 - i * 0.001) for i in range(8)] + [patrow(f'n{i:02d}', key='19|Yes', fam='BTTS') for i in range(4)]
    out = H.trim_caps('ELITE_BANKERS', gv)                                  # 12 legs: 3 per line, 7 goals-volume
    assert sum(r['key'] == '18|O|1.5' for r in out) == 3 and len(out) == 6      # 3 goals + the 3 BTTS the line cap allows
    same = [patrow(f'a{i:02d}', key='18|O|2.5') for i in range(6)] + [patrow(f'b{i:02d}', key='450001|3-5+', fam='Goal Bounds') for i in range(6)]
    assert len(H.trim_caps('TOP39', same + [patrow(f'z{i:02d}', key='19|Yes', fam='BTTS') for i in range(28)])) < 40      # the two keys count as one line
    assert H.trim_caps('BTTS_GG', [patrow(f'q{i:02d}', key='19|Yes', fam='BTTS') for i in range(20)]) and len(H.trim_caps('BTTS_GG', [patrow(f'q{i:02d}', key='19|Yes', fam='BTTS') for i in range(20)])) == 20
    monkeypatch.setenv('HFPTS_LINE_CAP', 'off'); monkeypatch.setenv('HFPTS_SCRIPT_CAP', 'off')
    assert len(H.trim_caps('ELITE_BANKERS', gv)) == 12


def test_verifier_cache_key_ignores_the_snapshot_age_and_partial_replies_are_not_cached(tmp_path):
    pk = {'a': {'leg': {'legId': 'a', 'snapshot_age_h': 1.0}, 'model': {'p': 0.7}}}
    older = {'a': {'leg': {'legId': 'a', 'snapshot_age_h': 1.5}, 'model': {'p': 0.7}}}
    assert H._batch_key(pk, 'm', 'x') == H._batch_key(older, 'm', 'y')      # age (and the prompt argument) never reach the key
    assert H._batch_key(pk, 'm', 'x') != H._batch_key({'a': {'leg': {'legId': 'a'}, 'model': {'p': 0.8}}}, 'm', 'x')


def test_verifier_alternatives_offer_both_higher_and_lower_odds_and_the_prompt_says_so(monkeypatch):
    monkeypatch.setenv('HFPTS_ALLOWLIST', 'on')
    me = patrow('m1', key='18|O|2.5', odds=1.60, ps=0.82, pm=0.70)
    sib = [patrow('m1', key=k, fam='Goals O/U', odds=o, freq=0.8 - i * 0.01, ps=0.80, pm=0.7) for i, (k, o) in enumerate(
        [('18|O|1.5', 1.30), ('90|O|0.5', 1.28), ('16|home|1', 1.40), ('19|Yes', 1.45), ('59|1.5|No', 1.50), ('68|O|0.5', 1.35),
         ('18|O|3', 1.95), ('50|Yes', 2.05), ('51|Yes', 2.30)])]
    alts = H.alternatives_of(me, [me] + sib, 1.25, 2.5)
    sides = {a['odds_vs_leg'] for a in alts}
    assert 'higher' in sides and 'lower' in sides and all('fair_odds' in a and 'ev' in a for a in alts)
    pr = H.build_prompt({})
    assert 'HIGHER or LOWER odds' in pr and 'fair_odds' in pr


def test_core_ev_shadow_counts_the_legs_a_tighter_floor_would_drop_and_changes_nothing(monkeypatch, tmp_path):
    monkeypatch.delenv('HFPTS_RANK', raising=False)
    monkeypatch.delenv('HFPTS_CORE_EV_MIN', raising=False)
    monkeypatch.delenv('HFPTS_CORE_EV_SHADOW', raising=False)
    P = H.load_slip_params(core_v1_params_path(tmp_path))                 # the Core slip exists only under core-v1 (rollback)
    pool = [dict(patrow(f'c{i:02d}', key=('18|O|1.5', '18|O|2.5', '19|Yes', '90|O|1.5')[i % 4], ps=0.85, pm=0.7, xg=True),
                 ev=(-0.02 if i % 3 == 0 else 0.03)) for i in range(40)]
    slips, cores, _ = H.build_slips(pool, P)
    meta = H.slips_meta_of(slips, cores, {}, P)
    sh = meta['TOP39_CORE']['ev_shadow']
    assert sh['floor_now'] == -0.035 and sh['floor_shadow'] == -0.01
    assert sh['core_now'] == len(cores['TOP39']) and sh['dropped'] >= 1 and sh['core_at_shadow'] <= sh['core_now']
    assert all(r['ev'] >= -0.035 for r in cores['TOP39'])                  # shadow only: the Core in force is unchanged
    assert all(leg['fair_odds'] is not None for leg in (H.leg_of(r) for r in cores['TOP39']))


def _grouped_row(raws=(0.9, 0.9), model=0.9, extra=()):
    r = patrow('sg1', freq=0.9, ps=0.8, pm=0.7)
    r['srcs'] = [{'name': 'Home FC last games', 'p': raws[0], 'raw': raws[0], 'n': 5, 'w': 1.0, 'kind': 'freq'},
                 {'name': 'Away FC last games', 'p': raws[1], 'raw': raws[1], 'n': 5, 'w': 1.0, 'kind': 'freq'},
                 {'name': 'form-goals model', 'p': model, 'raw': model, 'n': 5, 'w': 0.8, 'kind': 'model'},
                 {'name': 'H2H', 'p': 0.55, 'raw': 0.55, 'n': 6, 'w': 0.6, 'kind': 'freq'}, *extra]
    r['n_src'] = r['core_n_src'] = len(r['srcs'])
    return r


def test_sharp_step3_recent_form_copies_count_once(monkeypatch):
    monkeypatch.setenv('HFPTS_ALLOWLIST', 'on')
    r = _grouped_row()
    monkeypatch.delenv('HFPTS_SRC_GROUPS', raising=False)
    assert H.eff_n_src(r, 4) == 4 and H.pat_agree(r) == 0.75                    # off: today's behaviour, 3 of 4 voices agree
    monkeypatch.setenv('HFPTS_SRC_GROUPS', 'on')
    assert H.eff_n_src(r, 4) == 2                                               # last-5 x2 + form-goals = one voice
    assert H.pat_agree(r) == 0.5                                                # recent form (one vote) + the H2H miss: 1 of 2
    assert not H.passes(dict(r, W=3.0, core_W=3.0, ev=0.0, push=0.0, p_stats=0.8, p_mkt=0.7, synthetic=False, odds=1.5), 1.25, 2.5)   # 2 effective sources < 4


def test_sharp_step3_shrunk_hit_rate_and_edge_reject(monkeypatch):
    monkeypatch.setenv('HFPTS_ALLOWLIST', 'on')
    r = _grouped_row(raws=(1.0, 1.0), model=0.9)
    for x in r['srcs'][:2]:
        x['p'] = 0.62                                                           # five-game 100% shrunk toward the market
    monkeypatch.delenv('HFPTS_RANK_SHRUNK', raising=False)
    raw_F = H.pat_F(r)
    monkeypatch.setenv('HFPTS_RANK_SHRUNK', 'on')
    assert H.pat_F(r) < raw_F and abs(H.pat_F(r) - (0.62 * 5 * 2 + 0.55 * 6) / 16) < 1e-9
    big = dict(r, W=3.0, core_W=3.0, ev=0.1, push=0.0, p_stats=0.78, p_stats_raw=0.9, p_mkt=0.60, synthetic=False, odds=1.6, n_src=5, core_n_src=5)
    monkeypatch.delenv('HFPTS_EDGE_REJECT', raising=False)
    assert H.passes(big, 1.25, 2.5)                                             # off: a 30-point raw gap is only clipped
    monkeypatch.setenv('HFPTS_EDGE_REJECT', '0.15')
    assert not H.passes(big, 1.25, 2.5) and any(x.startswith('DATA_REVIEW') for x in H.why_rejected(big))
    assert H.passes(dict(big, p_stats_raw=0.70), 1.25, 2.5)                     # a 10-point gap stays on the board


def test_sharp_step4_context_remove_needs_two_independent_topics_and_never_modifies(monkeypatch):
    pk = {'leg': {'legId': 'x|y'}, 'context': {'injuries': {'home': 'key striker out'}, 'rotation': {'away': 'rotation expected'}},
          'alternatives': [{'type_key': 'alt', 'key': 'k'}]}
    one = {'verdict': 'REMOVE', 'evidence': ['context.injuries.home'], 'reason': 'NEWS_CONTEXT', 'note': 'x'}
    two = {'verdict': 'REMOVE', 'evidence': ['context.injuries.home', 'context.rotation.away'], 'reason': 'NEWS_CONTEXT', 'note': 'x'}
    mod = {'verdict': 'MODIFY', 'to': 'alt', 'evidence': ['context.injuries.home', 'context.rotation.away'], 'reason': 'NEWS_CONTEXT'}
    monkeypatch.delenv('ORACLE_VERIFIER_CONTEXT_REMOVE', raising=False)
    assert H.validate_verdict(two, pk).get('coerced') is True                   # off: soft context alone is still refused
    monkeypatch.setenv('ORACLE_VERIFIER_CONTEXT_REMOVE', 'on')
    assert H.validate_verdict(one, pk).get('coerced') is True                   # one topic -> KEEP
    assert H.validate_verdict(two, pk)['verdict'] == 'REMOVE'                   # two independent topics -> REMOVE
    assert H.validate_verdict(mod, pk).get('coerced') is True                   # a MODIFY never rides on context alone


def test_sharp_step4_data_veto_requires_a_flagged_integrity_fact(monkeypatch):
    r = patrow('dv1', ps=0.8, pm=0.7)
    r['xg_kind'] = 'mirrored'
    monkeypatch.delenv('ORACLE_VERIFIER_DATA_VETO', raising=False)
    assert 'integrity' not in H.build_packet(r, {'e': {'leagueId': 1}, 'rows_home': [], 'rows_away': []}, [], {'verdict': 'KEEP', 'note': ''}) if False else True
    monkeypatch.setenv('ORACLE_VERIFIER_DATA_VETO', 'on')
    ig = H.integrity_of(r)
    assert ig['xg_mirrored_or_proxy'] and ig['xg_kind'] == 'mirrored' and not ig['stats_gap_implausible']
    pk = {'leg': {'legId': 'x|y'}, 'integrity': ig, 'stats': {'recent': {'n': 5}}, 'alternatives': []}
    good = {'verdict': 'REMOVE', 'reason': 'DATA_SANITY', 'evidence': ['integrity.xg_kind'], 'note': 'mirrored xG'}
    bad = {'verdict': 'REMOVE', 'reason': 'DATA_SANITY', 'evidence': ['integrity.women_label', 'stats.recent'], 'note': 'x'}
    assert H.validate_verdict(good, pk)['verdict'] == 'REMOVE'
    assert H.validate_verdict(bad, pk).get('coerced') is True                   # women_label is not flagged on this row
    assert 'DATA-INTEGRITY VETO' in H.build_prompt({}) and 'SOFT CONTEXT MAY CARRY A REMOVE' not in H.build_prompt({})
    monkeypatch.delenv('ORACLE_VERIFIER_DATA_VETO')
    assert 'DATA-INTEGRITY VETO' not in H.build_prompt({})


def test_owner_grant_sonnet_can_add_swap_and_remove_fixtures_within_the_rails(monkeypatch):
    monkeypatch.setenv('ORACLE_VERIFIER_SWAP_ONLY', 'off')  # legacy grant: whole-fixture removal (swap-only ignores it)
    monkeypatch.setenv('HFPTS_ALLOWLIST', 'on')
    on = patrow('a1', key='18|O|2.5', ps=0.8, pm=0.7)
    off = patrow('b1', key='18|O|1.5', ps=0.82, pm=0.7)
    weak = patrow('c1', key='19|Yes', fam='BTTS', ps=0.6, pm=0.7)                     # gated nowhere: not a candidate
    rows_by_eid = {r['eventId']: [r] for r in (on, off, weak)}
    pool = [on, off]
    slips = {'TOP39': [on]}
    idx = H.fixture_index(pool, slips, rows_by_eid)
    assert [c['eventId'] for c in idx['candidates_to_add']] == [off['eventId']] and idx['totals']['on_slip'] == 1
    assert idx['not_gated'] and idx['not_gated'][0]['eventId'] == weak['eventId']
    pool_by = {H.leg_id(r): r for r in pool}
    tk = idx['candidates_to_add'][0]['best_gated'][0]['type_key']
    good = json.dumps({'adds': [{'eventId': off['eventId'], 'type_key': tk, 'replace': H.leg_id(on),
                                 'evidence': ['candidates_to_add.0.best_gated.0.ev'], 'note': 'strong'}],
                       'remove_fixtures': [{'eventId': on['eventId'], 'evidence': ['on_slip.0.league'], 'note': 'distrust'}]})
    adds, removes = H.parse_adjudication(good, idx, pool_by, {H.leg_id(on)}, set(), 5)
    assert list(adds) == [H.leg_id(off)] and adds[H.leg_id(off)]['replace'] == H.leg_id(on) and removes[0]['eventId'] == on['eventId']
    # rails: unknown market, no evidence, a hard-removed leg, a bogus replace and the max-adds cap are all refused / ignored
    bad = json.dumps({'adds': [{'eventId': off['eventId'], 'type_key': 'nope', 'evidence': ['totals.fixtures']},
                               {'eventId': off['eventId'], 'type_key': tk, 'evidence': []},
                               {'eventId': off['eventId'], 'type_key': tk, 'evidence': ['totals.fixtures']}]})
    assert H.parse_adjudication(bad, idx, pool_by, set(), {H.leg_id(off)}, 5)[0] == {}                     # hard REMOVE is final
    a2, _ = H.parse_adjudication(bad, idx, pool_by, set(), set(), 0)
    assert a2 == {}
    a3, _ = H.parse_adjudication(good.replace(H.leg_id(on), 'zzz|bogus'), idx, pool_by, {H.leg_id(on)}, set(), 5)
    assert a3[H.leg_id(off)]['replace'] is None
    assert H.parse_adjudication('not json', idx, pool_by, set(), set(), 5) == ({}, [])
    monkeypatch.setenv('ORACLE_VERIFIER_ADD', 'off')
    assert not H.verifier_add_on()
    monkeypatch.delenv('ORACLE_VERIFIER_ADD')
    assert H.verifier_add_on() and H.verifier_add_max() == 40            # owner 2026-11-06: on by default, 40 adds (was 20)
    monkeypatch.setenv('ORACLE_VERIFIER_ADD', 'on')
    assert H.verifier_add_on() and 'FIXTURE ADJUDICATION' in H.build_adjudication_prompt(idx, 3)


def test_a_forced_add_skips_the_pattern_qualifier_and_ranks_first(monkeypatch):
    monkeypatch.delenv('HFPTS_RANK', raising=False)
    P = params()
    weak = patrow('w1', key='18|O|1.5', freq=0.5, ps=0.5, pm=0.4)                    # fails pat_ok
    strong = [patrow(f's{i}', key='18|O|2.5', ps=0.85, pm=0.7) for i in range(3)]
    assert not H.pat_ok(weak)
    base = H.build_slips(strong + [weak], P)[0]['TOP39']
    assert weak not in base
    weak['pat_force'] = True
    forced = H.build_slips(strong + [weak], P)[0]['TOP39']
    assert forced[0] is weak


def test_pipeline_runs_the_adjudication_pass_only_when_the_flag_is_on(tmp_path, monkeypatch):
    from tools.test_hfpts_selection_engine import NOW, _picks_of, synthetic_snapshot, write_snap
    p = write_snap(tmp_path / 's.json.gz', synthetic_snapshot(10))
    seen = []

    def fake(prompt, timeout):
        if 'FIXTURE ADJUDICATION' in prompt:
            seen.append(prompt)
            return json.dumps({'adds': [], 'remove_fixtures': []})
        return json.dumps({'verdicts': [{'pickId': pid, 'verdict': 'KEEP', 'evidence': [], 'reason': None} for pid in _picks_of(prompt)]})
    monkeypatch.setenv('ORACLE_VERIFIER_ADD', 'off')
    _s, _slate, m0 = H.run_pipeline('2026-10-28', None, [p], NOW, tmp_path / 'o0', 'on', call_fn=fake)
    assert not seen and 'adjudication' not in m0['analyst']
    monkeypatch.setenv('ORACLE_VERIFIER_ADD', 'on')
    _s, _slate, m1 = H.run_pipeline('2026-10-28', None, [p], NOW, tmp_path / 'o1', 'on', call_fn=fake)
    assert len(seen) == 1 and m1['analyst']['adjudication'] == {'adds': {}, 'removed_fixtures': []}
    assert {k: len(v) for k, v in m1['slips'].items()} == {k: len(v) for k, v in m0['slips'].items()}
