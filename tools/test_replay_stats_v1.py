"""replay_stats_v1: engine replay + grading + report on the 12 Nov snapshot (no network, no Claude).

Run: python -m pytest tools/test_replay_stats_v1.py -q -p no:cacheprovider
"""
import json
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_engine_v6 as E  # noqa: E402
from tools import hfpts_selection_engine as H  # noqa: E402
from tools import replay_stats_v1 as R  # noqa: E402

SNAP = str(Path(__file__).resolve().parent / 'testdata' / 'v6_engine_2026-11-12.json.gz')
DATE = '2026-11-12'


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    saved = dict(H.FIXES)
    for k, v in (('HFPTS_ENRICH', 'off'), ('HFPTS_ALLOWLIST', 'off'), ('HFPTS_EDGE_CEIL', 'off')):
        monkeypatch.setenv(k, v)
    monkeypatch.delenv('HFPTS_FD_FEATURES', raising=False)
    monkeypatch.setenv('HFPTS_FD_DATA_ROOT', '/nonexistent-fd-root')
    monkeypatch.setenv('HFPTS_STATS_STATE', str(Path(__file__).parent / 'no_such_stats_story_state.json'))
    monkeypatch.setenv('HFPTS_STATS_CALIBRATION', str(Path(__file__).parent / 'no_such_stats_calibration.json'))
    monkeypatch.setattr(E, '_F', types.SimpleNamespace(
        flags_for_leg=lambda e, leg, fd=None: {'d': None, 'r': 0.0, 'flags': [], 'n_agree': 0, 'n_red': 0}, BLEND=(20, 10)))
    yield
    H.FIXES.clear(); H.FIXES.update(saved)


def _replay(tmp_path, results=None, days=None):
    rd = tmp_path / 'res'
    rd.mkdir(exist_ok=True)
    if results is not None:
        (rd / f'results_{DATE}.json').write_text(json.dumps({'results': results}), encoding='utf-8')
    return R.replay(days or {DATE: SNAP}, str(rd), {}, tmp_path / 'out', DATE)


def test_replay_without_results_has_every_section_and_no_grades(tmp_path):
    days, agg, rep = _replay(tmp_path)
    d = days[0]
    # 10 senior picks (owner 2026-11-29): the one fixture whose data cleared no story bar carries the model's lean;
    # owner 2026-11-30: the four U20 / U23 fixtures are analysed too (3 picks on NONSENIOR, 1 lacks stats)
    assert d['error'] is None and d['analysed'] == 15 and d['picked'] == 10 and d['booked_slips'] >= 3
    assert d['no_bet_by_reason'] == {'insufficient stats': 2}
    assert d['graded'] is False and agg['days_graded'] == 0
    for h in ('## 1. Per-day engine output', '## 2. Graded results', '## 3. Totals', '## 4. Detail day 2026-11-12',
              '## 5. Caveats', 'STATS_BEST_TOP5', 'No results file'):
        assert h in rep
    assert (tmp_path / 'out' / 'report.md').exists() and json.loads((tmp_path / 'out' / 'report.json').read_text(encoding="utf-8"))['days']


def test_results_grade_legs_and_top39_benchmark(tmp_path):
    days, _, _ = _replay(tmp_path)
    eids = sorted({l['eventId'] for l in days[0]['slips']['STATS_BEST']['legs']})
    rows = [{'event_id': e, 'home_goals': 5, 'away_goals': 5, 'home_goals_ht': 2, 'away_goals_ht': 3} for e in eids[:4]]
    days, agg, rep = _replay(tmp_path, rows)
    d = days[0]
    assert d['graded'] and d['results_rows'] == 4
    sb = agg['per_slip']['STATS_BEST']
    # 9 (audit 2026-12-01): Both Halves now needs a measured two-goal-half rate (this 5-row snapshot is thin), and one
    # fixture is left with no story leg priced at the Top floor (1.19), so the Top slip carries 9 of the 10 picks
    assert sb['legs'] == 9 and sb['unsettled'] < 10 and sb['won'] + sb['lost'] + sb['void'] + sb['half'] > 0
    assert 'TOP39' in agg['per_slip'] and agg['acc']['STATS_BEST']['slips'] == 1
    assert agg['per_story'] and agg['per_badge']
    assert 'Result: **' in rep and 'accumulators won' in rep
    assert any(l['outcome'] for l in d['slips']['STATS_BEST']['legs'])


def test_bad_day_is_recorded_not_raised(tmp_path):
    bad = tmp_path / 'bad.json.gz'
    bad.write_bytes(b'not a gzip')
    days, agg, rep = _replay(tmp_path, days={'2026-11-11': str(bad), DATE: SNAP})
    assert days[0]['error'] and days[1]['error'] is None
    assert 'Days that failed' in rep and '2026-11-11' in rep


def test_discover_days_glob_and_explicit(tmp_path):
    for d in ('2026-11-01', '2026-11-05', '2026-12-01'):
        (tmp_path / f'sportybet_{d}.json.gz').write_bytes(b'')
    got = R.discover_days(str(tmp_path), '2026-11-01', '2026-11-30', explicit={'2026-11-12': SNAP})
    assert list(got) == ['2026-11-01', '2026-11-05', '2026-11-12']
    assert list(R.discover_days(None, None, None, sidecar_glob=str(tmp_path / '*2026-12*'))) == ['2026-12-01']
