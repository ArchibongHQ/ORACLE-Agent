"""Agreement shadow grading as a read-only report (owner 2026-11-29: no arm switch; the story selector books every slip).

Run: python -m pytest tools/test_agreement_compare.py -q -p no:cacheprovider
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import agreement_compare as AC  # noqa: E402

O15 = {'market_name': 'Over/Under', 'specifier': 'total=1.5', 'selection_desc': 'Over 1.5'}


def _leg(eid, p=0.8):
    return {'eventId': eid, 'key': f'{eid}|o15', 'odds': 1.4, 'book_as': O15, 'p_stats': p, 'p_stats_win': p}


def _cum(won, n):
    return {'settled': n, 'won': won, 'hit': won / n if n else None}


# ------------------------------------------------------------------ grading
def _day(tmp_path, date, eng, agr, results):
    root = tmp_path / 'data'
    (root / 'learning' / 'agreement_shadow').mkdir(parents=True, exist_ok=True)
    (root / 'results').mkdir(exist_ok=True)
    AC.write_shadow(root / 'learning' / 'agreement_shadow' / f'{date}.json', date, eng, agr, 'engine', 'test')
    (root / 'results' / f'results_{date}.json').write_text(json.dumps({'results': results}), encoding='utf-8')
    return root


def test_grading_tally_counts_only_decided_legs():
    res = {'a': {'event_id': 'a', 'home_goals': 2, 'away_goals': 1},     # Over 1.5 wins
           'b': {'event_id': 'b', 'home_goals': 0, 'away_goals': 1}}     # Over 1.5 loses; c has no score
    c, pairs = AC.grade_arm([_leg('a'), _leg('b'), _leg('c')], res, '2026-11-20')
    assert (c['won'], c['lost'], c['unsettled'], c['settled']) == (1, 1, 1, 2) and c['hit'] == 0.5
    assert pairs == [('2026-11-20|a', 1), ('2026-11-20|b', 0)] and c['expected'] == 2.4
    c0, p0 = AC.grade_arm([_leg('a')], {}, '2026-11-20')
    assert c0['unsettled'] == 1 and c0['settled'] == 0 and p0 == []


def test_run_writes_json_jsonl_no_arm_state_and_appends_once(tmp_path):
    res = [{'event_id': e, 'home_goals': 2, 'away_goals': 0} for e in 'abc']
    root = _day(tmp_path, '2026-11-20', [_leg('a'), _leg('b')], [_leg('b'), _leg('c')], res)
    s = AC.run(root, '2026-11-21')
    assert s['engine'] == _cum(2, 2) and s['agreement'] == _cum(2, 2) and s['arm'] == 'engine'
    assert s['text'].startswith('AGREEMENT vs ENGINE d1: 2/2 100.0% vs 2/2 100.0%, diff +0.0')
    assert s['text'].endswith('(read-only report; the story selector books every slip)')
    AC.run(root, '2026-11-21')
    rows = (root / 'learning' / 'agreement_compare.jsonl').read_text(encoding='utf-8').splitlines()
    assert len(rows) == 1 and json.loads(rows[0])['as_of'] == '2026-11-21'
    assert not (root / 'learning' / 'arm_state.json').exists()                 # never writes a switch state
    assert json.loads((root / 'learning' / 'agreement_compare.json').read_text(encoding='utf-8'))['per_day'][0]['overlap'] == 1


def test_no_arm_switch_exists():
    # owner 2026-11-29: nothing can flip selection to the agreement arm
    for name in ('resolve_arm', 'decide', 'load_state', 'ask_text', 'STATE_NAME'):
        assert not hasattr(AC, name), name


def test_bootstrap_by_fixture_separates_a_real_gap_from_noise():
    eng = [(f'f{i}', 1 if i % 2 else 0) for i in range(300)]               # 50%
    agr = [(f'f{i}', 1 if i % 10 else 0) for i in range(300)]              # 90%
    lo, hi = AC.boot_diff(eng, agr)
    assert 0.3 < lo < 0.4 < hi < 0.5
    lo2, hi2 = AC.boot_diff(eng, eng)
    assert lo2 < 0 < hi2 or lo2 == hi2 == 0.0
    assert AC.boot_diff([], agr) is None
    assert AC.boot_diff(eng, agr) == AC.boot_diff(eng, agr)                  # seeded: reproducible


def test_corrupt_shadow_day_is_recorded_not_fatal(tmp_path):
    root = tmp_path / 'data'
    d = root / 'learning' / 'agreement_shadow'
    d.mkdir(parents=True)
    (d / '2026-11-20.json').write_text('{bad', encoding='utf-8')
    s = AC.run(root, '2026-11-21')
    assert s['per_day'][0]['error'] and s['text'].startswith('AGREEMENT vs ENGINE d0: no settled legs yet')
