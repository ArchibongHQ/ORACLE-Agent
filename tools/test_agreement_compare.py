"""Fix plan issue 8: agreement shadow grading, the 200-leg guard, the bootstrap gate, one-way switch, ask-once.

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


def test_run_writes_json_jsonl_state_and_appends_once(tmp_path):
    res = [{'event_id': e, 'home_goals': 2, 'away_goals': 0} for e in 'abc']
    root = _day(tmp_path, '2026-11-20', [_leg('a'), _leg('b')], [_leg('b'), _leg('c')], res)
    s = AC.run(root, '2026-11-21', env={})
    assert s['engine'] == _cum(2, 2) and s['agreement'] == _cum(2, 2) and s['arm'] == 'engine'
    assert s['text'].startswith('AGREEMENT vs ENGINE d1: 2/2 100.0% vs 2/2 100.0%, diff +0.0')
    AC.run(root, '2026-11-21', env={})
    rows = (root / 'learning' / 'agreement_compare.jsonl').read_text(encoding='utf-8').splitlines()
    assert len(rows) == 1 and json.loads(rows[0])['as_of'] == '2026-11-21'
    assert json.loads((root / 'learning' / 'arm_state.json').read_text())['arm'] == 'engine'
    assert json.loads((root / 'learning' / 'agreement_compare.json').read_text())['per_day'][0]['overlap'] == 1


# ------------------------------------------------------------------ guard and gate
def test_min_settled_default_env_and_bad_values():
    assert AC.min_settled({}) == 200
    assert AC.min_settled({'ORACLE_AGREEMENT_MIN_SETTLED': '60'}) == 60
    assert AC.min_settled({'ORACLE_AGREEMENT_MIN_SETTLED': 'x'}) == 200
    assert AC.min_settled({'ORACLE_AGREEMENT_MIN_SETTLED': '0'}) == 200


def test_199_vs_200_settled_leg_guard():
    st = AC.default_state()
    ci = (0.01, 0.10)
    _, sw, _ = AC.decide(st, _cum(140, 199), _cum(170, 200), ci, 5, '2026-11-25', 200)
    assert not sw
    new, sw, _ = AC.decide(st, _cum(140, 200), _cum(170, 200), ci, 5, '2026-11-25', 200)
    assert sw and new['arm'] == 'agreement' and new['since'] == '2026-11-25' and 'lower bound > 0' in new['reason']


def test_ci_lower_bound_gate_and_tie():
    st = AC.default_state()
    assert not AC.decide(st, _cum(140, 200), _cum(160, 200), (-0.01, 0.12), 5, 'd', 200)[1]   # leads, CI crosses 0
    assert not AC.decide(st, _cum(150, 200), _cum(150, 200), (0.0, 0.0), 5, 'd', 200)[1]      # tie: lb 0 is not > 0
    assert not AC.decide(st, _cum(150, 200), _cum(160, 200), None, 5, 'd', 200)[1]


def test_bootstrap_by_fixture_separates_a_real_gap_from_noise():
    eng = [(f'f{i}', 1 if i % 2 else 0) for i in range(300)]               # 50%
    agr = [(f'f{i}', 1 if i % 10 else 0) for i in range(300)]              # 90%
    lo, hi = AC.boot_diff(eng, agr)
    assert 0.3 < lo < 0.4 < hi < 0.5
    lo2, hi2 = AC.boot_diff(eng, eng)
    assert lo2 < 0 < hi2 or lo2 == hi2 == 0.0
    assert AC.boot_diff([], agr) is None
    assert AC.boot_diff(eng, agr) == AC.boot_diff(eng, agr)                  # seeded: reproducible


def test_no_switch_back():
    st = dict(AC.default_state(), arm='agreement', since='2026-11-25')
    new, sw, ask = AC.decide(st, _cum(190, 300), _cum(100, 300), (-0.4, -0.2), 20, '2026-12-01', 200)
    assert new['arm'] == 'agreement' and new['since'] == '2026-11-25' and not sw and not ask


def test_corrupt_or_missing_state_is_engine(tmp_path, monkeypatch):
    p = tmp_path / 'arm_state.json'
    assert AC.resolve_arm(p, {}) == ('engine', 'auto (no state file)')
    p.write_text('{not json', encoding='utf-8')
    assert AC.resolve_arm(p, {})[0] == 'engine'
    p.write_text(json.dumps({'arm': 'banana'}), encoding='utf-8')
    assert AC.resolve_arm(p, {})[0] == 'engine'
    p.write_text(json.dumps({'arm': 'agreement'}), encoding='utf-8')
    assert AC.resolve_arm(p, {})[0] == 'agreement'
    assert AC.resolve_arm(p, {'ORACLE_SELECTION_ARM': 'engine'}) == ('engine', 'env ORACLE_SELECTION_ARM')
    assert AC.resolve_arm(tmp_path / 'none.json', {'ORACLE_SELECTION_ARM': 'agreement'})[0] == 'agreement'
    assert AC.resolve_arm(p, {'ORACLE_SELECTION_ARM': 'weird'})[0] == 'agreement'     # unknown -> auto


def test_seven_day_ask_is_sent_once_with_a_reply_instruction():
    st = AC.default_state()
    _, _, ask6 = AC.decide(st, _cum(100, 150), _cum(110, 150), (-0.02, 0.15), 6, 'd6', 200)
    assert not ask6
    new, sw, ask = AC.decide(st, _cum(100, 150), _cum(110, 150), (-0.02, 0.15), 7, 'd7', 200)
    assert ask and not sw and new['owner_asked'] == 'd7'
    assert not AC.decide(new, _cum(100, 160), _cum(110, 160), (-0.02, 0.15), 8, 'd8', 200)[2]
    txt = AC.ask_text(_cum(100, 150), _cum(110, 150), (-0.02, 0.15), 7, 200)
    assert 'reply with ONE word: SWITCH' in txt and 'KEEP' in txt and 'STOP' in txt


def test_run_forced_engine_still_shows_the_forced_arm(tmp_path):
    root = _day(tmp_path, '2026-11-20', [_leg('a')], [_leg('a')],
                [{'event_id': 'a', 'home_goals': 1, 'away_goals': 1}])
    s = AC.run(root, '2026-11-21', env={'ORACLE_SELECTION_ARM': 'engine'})
    assert s['arm'] == 'engine' and '[forced engine by ORACLE_SELECTION_ARM]' in s['text']


def test_corrupt_shadow_day_is_recorded_not_fatal(tmp_path):
    root = tmp_path / 'data'
    d = root / 'learning' / 'agreement_shadow'
    d.mkdir(parents=True)
    (d / '2026-11-20.json').write_text('{bad', encoding='utf-8')
    s = AC.run(root, '2026-11-21', env={})
    assert s['per_day'][0]['error'] and s['text'].startswith('AGREEMENT vs ENGINE d0: no settled legs yet')
