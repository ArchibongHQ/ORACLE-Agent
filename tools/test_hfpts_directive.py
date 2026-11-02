"""Tests for the 2026-11-02 directive features of tools/hfpts_selection_engine.py (allow-list, new markets, edge ceiling,
goals-first ranking, derived slips). No network, no Claude. Run: python -m pytest tools/test_hfpts_directive.py -q"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_selection_engine as H  # noqa: E402
from tools.test_hfpts_selection_engine import _clean_state, params, patrow  # noqa: E402,F401  (autouse fixture + helpers)

OK_KEYS = ['11|home', '11|away', '60200|Home', '8|1|Away', '854|2.5|Yes', '858|2.5|Yes', '68|O|0.5', '90|O|1.5', '18|O|1.5',
           '18|O|2', '18|O|2.5', '18|O|3', '450001|3-5+', '450001|2-5+', '450002|1-3+', '450003|1-3+', '50|Yes', '51|Yes',
           '29|Yes', '166|O|6.5', '166|O|9.5', '900300|O|2.5', '900301|O|7.5', '59|1.5|No', '16|away|0.5', '16|home|1',
           '16|home|-1', '10|12', '10|1X', '10|X2', '450004|0', '450004|1']
BAD_KEYS = ['18|U|2.5', '18|O|3.5', '29|No', '59|1.5|Yes', '166|U|8.5', '166|O|10.5', '900300|O|8.5', '16|home|0.5',
            '16|home|-1.5', '10|1', '450004|2', '450004|5+', '450001|0-1', '450002|2-3+', '60200|Draw', '8|1|None', '12|Home',
            '548|2-3', '810002|0', '854|3.5|Yes', '854|2.5|No', '68|U|0.5', '1|1', '19|O|0.5']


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
    assert len(H.SLIP_KINDS) == 10
    assert P['max_legs']['GOALS_ONLY'] == 50 and P['max_legs']['RANDOM_25'] == 25 and P['max_legs']['TOP39'] == 40
    assert P['labels']['RESULTS'] == 'Defence & Results' and P['labels']['RANDOM_25'] == 'Random 25'
    assert H.CFG['buffer_min'] == 25.0 and H.CFG['max_odds'] == 2.5 and H.CFG['min_odds'] == 1.25
    goal = patrow('g1', ps=0.80, pm=0.70, xg=True)
    corner = patrow('g2', key='166|O|8.5', fam='Corners Total', ps=0.80, pm=0.70)
    assert H.goals_first(goal) and not H.goals_first(corner)
    assert H.pat_rank('TOP39', goal) > H.pat_rank('TOP39', corner) + 0.5
    lines = ('18|O|1.5', '18|O|2.5', '18|O|2', '18|O|3')              # one line may fill only 40% of a slip, so the pool spans several
    pool = [patrow(f'd{i:02d}', key=lines[i % 4], ps=0.9 - i * 0.002, pm=0.7, ko=f'2026-10-28T{8 + i % 12:02d}:00:00Z', xg=True) for i in range(60)]
    slips, _cores, _reasons = H.build_slips(pool, P)
    top = {r['eventId'] for r in slips['TOP39']}
    assert len(slips['TOP39']) == 40 and len(slips['RANDOM_25']) == 25
    for k in ('RANDOM_25', 'MORNING_KO', 'EVENING_KO'):
        assert {r['eventId'] for r in slips[k]} <= top
    assert slips['MORNING_KO'] and all(10 <= H.parse_ts(r['ko']).hour < 14 for r in slips['MORNING_KO'])
    assert slips['EVENING_KO'] and all(H.parse_ts(r['ko']).hour >= 14 for r in slips['EVENING_KO'])
    again = H.build_slips(pool, P)[0]['RANDOM_25']
    assert [r['eventId'] for r in again] == [r['eventId'] for r in slips['RANDOM_25']]        # seeded by the slate
    order = [r['eventId'] for r in slips['TOP39']]
    rnd = [r['eventId'] for r in slips['RANDOM_25']]
    assert rnd == [e for e in order if e in set(rnd)]                                         # keeps Top best order


def test_one_market_line_never_fills_more_than_40_percent_of_a_slip(monkeypatch):
    monkeypatch.delenv('HFPTS_RANK', raising=False)
    monkeypatch.delenv('HFPTS_LINE_CAP', raising=False)
    P = params()
    same = [patrow(f's{i:02d}', key='59|1.5|No', fam='Halves Specials', sel='Both Halves Under 1.5 - No', freq=0.95, ps=0.9, pm=0.7, xg=True) for i in range(50)]
    lines = (('68|O|0.5', 'FH/SH Goals'), ('90|O|1.5', 'FH/SH Goals'), ('50|Yes', 'Win Either Half'))
    other = [patrow(f'o{i:02d}', key=lines[i % 3][0], fam=lines[i % 3][1], freq=0.70, ps=0.75, pm=0.7, xg=True) for i in range(60)]
    slips = H.build_slips(same + other, P)[0]
    n_same = sum(1 for r in slips['HALVES'] if r['key'] == '59|1.5|No')
    assert len(slips['HALVES']) == 40 and n_same == 16                  # 40% of 40; the rest are the next-best lines
    assert sum(1 for r in slips['TOP39'] if r['key'] == '59|1.5|No') == 16
    monkeypatch.setenv('HFPTS_LINE_CAP', 'off')
    assert sum(1 for r in H.build_slips(same + other, P)[0]['HALVES'] if r['key'] == '59|1.5|No') == 40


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
