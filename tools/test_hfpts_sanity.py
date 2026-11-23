"""Slate sanity gates + verdict summary (tools/hfpts_sanity.py) and the contract registration of the sfpt_* tokens."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_sanity as S  # noqa: E402
from tools import hfpts_selection_engine as H  # noqa: E402
from tools.test_hfpts_stats_engine import _env, _run  # noqa: E402,F401  (autouse env fixture + pipeline runner)

# Every family build_selections()/cs() can emit (hfpts_selection_engine.py add(...) / cs(...) / the fam loops).
# _fam_token() turns each into 'sfpt_' + slug(fam), the marketType fallback when no exact contract type exists.
FAMILIES = ['1X2', 'Double Chance', 'DNB / No Bet', 'Asian Handicap', 'BTTS', 'Clean Sheet / Win to Nil',
            'Excluded Goals', 'FH/SH Goals', 'FH/SH Result & BTTS', 'FH/SH Team Goals', 'First Goal', 'Goal Bounds',
            'Goals O/U', 'Halves Specials', 'Multigoals', 'Result/Goals Combos', 'Team Goals', 'Win Either Half',
            '1UP', 'Corners Total', 'Team Corners', 'Corner Handicap']
SFPT_TYPES = ['sfpt_' + H.slug(f) for f in FAMILIES]


def _row(i, market='Over 2.5 Goals', family='Goals O/U', mtype='over25', p=0.7, fair=0.6, tier='B'):
    return {'home': f'H{i}', 'away': f'A{i}', 'market': market, 'marketType': mtype, 'family': family,
            'modelProb': p, 'pVote': p, 'marketFair': fair, 'dataTier': tier}


def test_cap_rate_trips_at_26_percent():
    rows = [_row(i, family='Big') for i in range(31)] + [_row(100 + i, family=f'F{i // 5}') for i in range(69)]
    assert S.cap_rate(rows, 5) == 0.26
    g = S.sanity_gates(rows)
    assert g['capRateTripped'] and 'cap-rate 26%' in g['note']


def test_cap_rate_below_threshold_is_clean():
    rows = [_row(i, family=f'F{i // 5}') for i in range(100)]
    assert S.cap_rate(rows, 5) == 0 and not S.sanity_gates(rows)['capRateTripped']


def test_direction_skew_trips_at_71_percent():
    rows = [_row(i) for i in range(71)] + [_row(100 + i, market='Under 3.5 Goals') for i in range(29)]
    assert S.direction_skew(rows) == 0.71
    g = S.sanity_gates(rows)
    assert g['directionSkewTripped'] and 'direction skew 71%' in g['note']


def test_direction_skew_counts_the_minority_side_too():
    rows = [_row(i, market='Under 2.5 Goals') for i in range(8)] + [_row(50 + i) for i in range(2)]
    assert S.direction_skew(rows) == 0.8


def test_direction_reads_the_selection_not_the_market_name():
    under = ['Corners - Over/Under Under 10.5', 'Both Halves Over 1.5 No', 'Over/Under Under 2.5', 'GG/NG No']
    over = ['Over/Under Over 2.5', 'Home O/U Over 0.5', 'GG/NG Yes', 'Over 2.5 Goals']
    assert not any(S._is_over({'market': m}) for m in under)
    assert all(S._is_over({'market': m}) for m in over)


def test_side_skew_trips_on_8_away_vs_2_home():
    rows = ([_row(i, market='Away -0.5', mtype='ah_away_minus05') for i in range(8)]
            + [_row(20 + i, market='Home -0.5', mtype='ah_home_minus05') for i in range(2)])
    assert S._side_of('ah_away_minus05') == 'away'
    skew, home, away = S.side_skew(rows)
    assert (skew, home, away) == (0.8, 2, 8)
    g = S.sanity_gates(rows)
    assert g['sideSkewTripped'] and g['sideAwayCount'] == 8 and g['sideHomeCount'] == 2


def test_side_skew_needs_eight_side_rows():
    rows = [_row(i, market='Away -0.5', mtype='ah_away_minus05') for i in range(7)]
    assert S.side_skew(rows)[0] == 0 and not S.sanity_gates(rows)['sideSkewTripped']


def test_clean_board_note_and_empty_board():
    rows = [_row(i, family=f'F{i}', market='Over 1.5' if i % 2 else 'Under 3.5') for i in range(10)]
    assert S.sanity_gates(rows)['note'] == 'clean'
    assert S.sanity_gates([])['note'] == 'clean'


def test_verdict_confidence_thresholds_and_degraded_inputs():
    rows = lambda p: [_row(i, p=p) for i in range(5)]
    assert S.verdict_summary(rows(0.76))['confidence'] == 'High'
    assert S.verdict_summary(rows(0.76), degraded=True)['confidence'] == 'Medium'
    assert S.verdict_summary(rows(0.76) + [_row(9, p=0.76, tier='C')])['confidence'] == 'Medium'
    assert S.verdict_summary(rows(0.65))['confidence'] == 'Medium'
    assert S.verdict_summary(rows(0.64))['confidence'] == 'Low'
    assert S.verdict_summary(rows(0.9), p={'confidence_high': 0.95, 'confidence_medium': 0.92})['confidence'] == 'Low'


def test_verdict_fields():
    rows = [_row(1), _row(2, p=0.9, fair=0.5), _row(3, tier='C')]
    v = S.verdict_summary(rows)
    assert v['bestSupported'] == 'H1 v A1 | Over 2.5 Goals' and v['userSelected'] == ''
    assert v['biggestRisk'].startswith('H2 v A2 | Over 2.5 Goals') and '90%' in v['biggestRisk']
    flat = [_row(1, fair=0.8), _row(2, fair=0.8, tier='C')]
    assert 'thinnest data tier' in S.verdict_summary(flat)['biggestRisk']
    assert S.verdict_summary([])['confidence'] == 'Low' and S.verdict_summary([])['bestSupported'] == 'N/A'


def test_config_block_matches_the_code_defaults():
    cfg = json.loads((Path(__file__).resolve().parents[1] / 'contract' / 'method_params.json').read_text(encoding='utf-8'))
    blk = cfg['slate_sanity']
    assert '_doc' in blk and {k: v for k, v in blk.items() if k != '_doc'} == S.DEFAULTS == S.load_params()


def test_sfpt_types_are_registered_in_the_contract():
    types = {t['type'] for t in json.loads((H.CONTRACT_DIR / 'market_types.json').read_text(encoding='utf-8'))['marketTypes']}
    assert set(SFPT_TYPES) <= types
    doc = json.loads((H.CONTRACT_DIR / 'market_types.json').read_text(encoding='utf-8'))
    assert doc['count'] == len(doc['marketTypes'])


def test_golden_slate_validates_and_carries_real_gates_and_verdict(tmp_path):
    _, slate, m = _run(tmp_path)
    assert H.validate_slate(slate) == []
    g, v = slate['sanityGates'], slate['verdictSummary']
    assert 'not computed' not in g['note'] and set(g) >= {'capRate', 'capRateTripped', 'directionSkew', 'sideSkew', 'note'}
    assert v['bestSupported'] not in ('', 'N/A') and v['userSelected'] == '' and v['confidence'] in ('High', 'Medium', 'Low')
    contract = {t['type'] for t in json.loads((H.CONTRACT_DIR / 'market_types.json').read_text(encoding='utf-8'))['marketTypes']}
    for r in slate['top39']:
        assert r['marketType'] in contract or not r['marketType'].startswith('sfpt_')
