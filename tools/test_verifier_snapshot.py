"""Tests for tools/verifier_snapshot.py (no network).

Run: python -m pytest tools/test_verifier_snapshot.py -q
Real-snapshot tests use the read-only archived 2026-11-08 snapshot and skip when it is absent.
"""
import copy
import datetime as dt
import gzip
import inspect
import json
import re
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_selection_engine as H  # noqa: E402
from tools import verifier_snapshot as V  # noqa: E402
from tools.test_hfpts_selection_engine import make_event  # noqa: E402

REAL = Path(r'C:\Users\HP PC\Documents\ORACLE\ORACLE Agent\.tmp\fixtures\archive\sportybet_2026-11-08.json.gz')
NOW = dt.datetime(2026, 11, 8, 10, 0, tzinfo=dt.timezone.utc)


@pytest.fixture(autouse=True)
def _engine_state(monkeypatch):
    saved_fixes, saved_state = dict(H.FIXES), dict(H.ENRICH_STATE)
    monkeypatch.setenv('HFPTS_ALLOWLIST', 'off')
    monkeypatch.setenv('HFPTS_EDGE_CEIL', 'off')
    yield
    H.FIXES.clear(); H.FIXES.update(saved_fixes)
    H.ENRICH_STATE.clear(); H.ENRICH_STATE.update(saved_state)


# =====================================================================  slimming
def _rows(events, enrich):
    """price_fixture rows for a slate; enrichment (slate-wide state) prepared on the same events."""
    import os
    os.environ['HFPTS_ENRICH'] = 'on' if enrich else 'off'
    if enrich:
        H.prepare_enrichment(events, NOW)
    return [[(r['key'], r['odds'], r['p_mkt'], r['p_stats'], r['p_comb']) for r in H.price_fixture(H.build_ctx(e))] for e in events]


def _synthetic():
    e = make_event('sr:match:1', 'Alpha FC', 'Beta FC', '2026-11-08T15:00:00Z', seed=3)
    e['odds']['allMarkets'].append({'id': '999', 'name': 'Noise', 'desc': 'Noise', 'group': 'X', 'specifier': None,
                                    'outcomes': [{'id': '1', 'desc': 'A', 'odds': '2.00'}]})
    e['odds']['ahLadder'] = {'0': {'home': '1.5'}}
    e['stats']['goals'] = {'n': 1}
    e['intel'] = {'x': 1}
    return e


@pytest.mark.parametrize('enrich', [False, True])
def test_slim_parity_synthetic(enrich, monkeypatch):
    full = [make_event(f'sr:match:{i}', f'H{i} FC', f'A{i} FC', '2026-11-08T15:00:00Z', seed=i) for i in range(4)] + [_synthetic()]
    slim = [V.slim_event(e) for e in full]
    a = _rows(full, enrich)
    b = _rows(slim, enrich)
    assert a == b and sum(len(x) for x in a) > 50
    assert not any(m['id'] == '999' for m in slim[-1]['odds']['allMarkets'])
    assert 'intel' not in slim[-1] and 'ahLadder' not in slim[-1]['odds'] and 'goals' not in slim[-1]['stats']


def test_slim_does_not_mutate():
    e = _synthetic()
    before = copy.deepcopy(e)
    V.slim_event(e)
    assert e == before


def test_slim_kept_markets_cover_engine_source():
    src = inspect.getsource(H.build_selections) + inspect.getsource(H.corner_selections)
    ids = set(re.findall(r"'(\d+)'", src)) - {'2'}          # '2' is a 1X2 label key, not a market id
    assert ids <= V.KEEP_MARKETS, sorted(ids - V.KEEP_MARKETS)


@pytest.mark.skipif(not REAL.exists(), reason='archived 2026-11-08 snapshot absent')
@pytest.mark.parametrize('enrich', [False, True])
def test_slim_parity_real(enrich):
    with gzip.open(REAL, 'rt', encoding='utf-8') as f:
        evs = [e for e in json.load(f)['events'] if e.get('stats') and (e.get('odds') or {}).get('allMarkets')]
    full = evs[::max(1, len(evs) // 8)][:8]
    assert len(full) >= 5
    assert _rows(full, enrich) == _rows([V.slim_event(e) for e in full], enrich)


def test_write_slim_snapshot_roundtrip(tmp_path):
    snap = {'date': '2026-11-08', 'scraped_at': '2026-11-08T05:00:00Z', 'coverage': {'a': 1},
            'events': [_synthetic(), make_event('sr:match:2', 'C FC', 'D FC', '2026-11-08T16:00:00Z')]}
    src = tmp_path / 's.json.gz'
    with gzip.open(src, 'wt', encoding='utf-8') as f:
        json.dump(snap, f)
    out = tmp_path / 'sub' / 'slim.json'
    r = V.write_slim_snapshot(src, out)
    assert r['events'] == 2 and r['bytes_in'] == src.stat().st_size and r['bytes_out'] == out.stat().st_size
    assert not list(out.parent.glob('*.tmp'))
    evs, meta = H.load_snapshots([out])                      # the engine reads it unchanged
    assert len(evs) == 2 and meta[0][1] == '2026-11-08T05:00:00Z'
    assert json.loads(out.read_text(encoding='utf-8'))['coverage'] == {'a': 1}


@pytest.mark.skipif(not REAL.exists(), reason='archived 2026-11-08 snapshot absent')
def test_slim_size_real(tmp_path, capsys):
    r = V.write_slim_snapshot(REAL, tmp_path / 'slim.json')
    z = V.write_slim_snapshot(REAL, tmp_path / 'slim.json.gz')
    with capsys.disabled():
        print(f"\nSLIM SIZE: {r['events']} events, source gz {r['bytes_in'] / 1e6:.1f} MB -> slim json {r['bytes_out'] / 1e6:.1f} MB, slim gz {z['bytes_out'] / 1e6:.1f} MB")
    assert z['bytes_out'] < 5e6 and r['bytes_out'] < 30e6
    assert len(H.load_snapshots([tmp_path / 'slim.json.gz'])[0]) > 0


# =====================================================================  live re-check
def _leg(i, eid='sr:match:1', odds=1.50, ko='2026-11-08T14:00:00Z', desc='Over 1.5'):
    return {'legId': f'L{i}', 'eventId': eid, 'kickoff': ko, 'odds': odds,
            'book_as': {'market_name': 'Over/Under', 'specifier': 'total=1.5', 'selection_desc': desc}}


def _raw(odds='1.65', ko_ms=None, status=0, active=1, markets=True):
    ko_ms = ko_ms if ko_ms is not None else int(dt.datetime(2026, 11, 8, 14, 0, tzinfo=dt.timezone.utc).timestamp() * 1000)
    ms = [{'id': '18', 'name': 'Over/Under', 'desc': 'Over/Under', 'status': status, 'specifier': 'total=1.5', 'group': 'Goals',
           'outcomes': [{'id': '12', 'desc': 'Over 1.5', 'odds': odds, 'isActive': active},
                        {'id': '13', 'desc': 'Under 1.5', 'odds': '2.40', 'isActive': 1}]}]
    return {'bizCode': 10000, 'data': {'estimateStartTime': ko_ms, 'markets': ms if markets else []}}


def test_live_drift_and_shape():
    r = V.live_recheck([_leg(1)], NOW, fetch=lambda eid, t: _raw('1.65'))
    b = r['by_leg']['L1']
    assert (r['fetched'], r['failed'], r['skipped']) == (1, 0, 0)
    assert b['odds_now'] == 1.65 and b['drift_pct'] == 10.0
    assert b['kickoff_moved'] is False and b['market_suspended'] is False and b['minutes_to_ko'] == 240.0
    assert b['kickoff_now'] == '2026-11-08T14:00:00Z' and b['fetched_at'].endswith('Z')
    m = r['events_now']['sr:match:1'][0]
    assert set(m) == {'id', 'name', 'desc', 'group', 'specifier', 'outcomes'} and m['outcomes'][0]['odds'] == '1.65'


def test_live_kickoff_moved():
    later = int(dt.datetime(2026, 11, 8, 14, 30, tzinfo=dt.timezone.utc).timestamp() * 1000)
    b = V.live_recheck([_leg(1)], NOW, fetch=lambda e, t: _raw(ko_ms=later))['by_leg']['L1']
    assert b['kickoff_moved'] and b['kickoff_now'] == '2026-11-08T14:30:00Z' and b['minutes_to_ko'] == 270.0
    near = int(dt.datetime(2026, 11, 8, 14, 5, tzinfo=dt.timezone.utc).timestamp() * 1000)
    assert not V.live_recheck([_leg(1)], NOW, fetch=lambda e, t: _raw(ko_ms=near))['by_leg']['L1']['kickoff_moved']


@pytest.mark.parametrize('kw', [dict(status=1), dict(active=0), dict(markets=False)])
def test_live_suspended_or_gone(kw):
    r = V.live_recheck([_leg(1)], NOW, fetch=lambda e, t: _raw(**kw))
    b = r['by_leg']['L1']
    assert b['market_suspended'] is True and b['odds_now'] is None and b['drift_pct'] is None


def test_live_odds_at_or_below_one_is_suspended():
    assert V.live_recheck([_leg(1)], NOW, fetch=lambda e, t: _raw('1.00'))['by_leg']['L1']['market_suspended']


def test_live_two_legs_share_one_fetch():
    calls = []
    def fetch(eid, t):
        calls.append(eid); return _raw()
    r = V.live_recheck([_leg(1), _leg(2, desc='Under 1.5', odds=2.0)], NOW, fetch=fetch)
    assert calls == ['sr:match:1'] and r['by_leg']['L2']['odds_now'] == 2.4


def test_live_cap_skips_latest_kickoffs():
    legs = [_leg(i, eid=f'e{i}', ko=f'2026-11-08T{12 + i:02d}:00:00Z') for i in range(5)]
    seen = []
    def fetch(eid, t):
        seen.append(eid); return _raw()
    r = V.live_recheck(legs, NOW, max_events=3, fetch=fetch, workers=1)
    assert r['skipped'] == 2 and sorted(seen) == ['e0', 'e1', 'e2'] and set(r['by_leg']) == {'L0', 'L1', 'L2'}


def test_live_failed_fetch_has_no_block():
    def fetch(eid, t):
        if eid == 'bad':
            return None
        if eid == 'boom':
            raise RuntimeError('x')
        return _raw()
    legs = [_leg(1, eid='ok'), _leg(2, eid='bad'), _leg(3, eid='boom')]
    r = V.live_recheck(legs, NOW, fetch=fetch)
    assert set(r['by_leg']) == {'L1'} and (r['fetched'], r['failed']) == (1, 2)


def test_live_total_timeout_honoured():
    def slow(eid, t):
        time.sleep(0.6); return _raw()
    t0 = time.monotonic()
    r = V.live_recheck([_leg(1, eid='a'), _leg(2, eid='b')], NOW, fetch=slow, total_timeout_s=0.15)
    assert time.monotonic() - t0 < 0.5
    assert r['by_leg'] == {} and r['failed'] == 2 and r['fetched'] == 0


def test_live_per_request_timeout_is_capped():
    got = []
    V.live_recheck([_leg(1)], NOW, fetch=lambda e, t: got.append(t) or _raw(), total_timeout_s=45.0)
    V.live_recheck([_leg(1)], NOW, fetch=lambda e, t: got.append(t) or _raw(), total_timeout_s=3.0)
    assert got[0] == 8.0 and 0 < got[1] <= 3.0


def test_live_env_switches(monkeypatch):
    monkeypatch.setenv('ORACLE_VERIFIER_LIVE', 'off')
    r = V.live_recheck([_leg(1)], NOW, fetch=lambda e, t: _raw())
    assert r == {'by_leg': {}, 'events_now': {}, 'fetched': 0, 'failed': 0, 'skipped': 0}
    monkeypatch.setenv('ORACLE_VERIFIER_LIVE', 'on')
    monkeypatch.setenv('ORACLE_VERIFIER_LIVE_MAX', '1')
    r = V.live_recheck([_leg(1, eid='a'), _leg(2, eid='b')], NOW, fetch=lambda e, t: _raw())
    assert r['fetched'] == 1 and r['skipped'] == 1


def test_live_never_raises_on_bad_input():
    assert V.live_recheck([{'legId': 'x'}], NOW)['by_leg'] == {}
    assert V.live_recheck(None, NOW)['fetched'] == 0


def test_live_leg_without_book_as():
    leg = dict(_leg(1), book_as=None)
    b = V.live_recheck([leg], NOW, fetch=lambda e, t: _raw())['by_leg']['L1']
    assert b['odds_now'] is None and b['market_suspended'] is False and b['minutes_to_ko'] == 240.0


# =====================================================================  hard rules
def test_hard_failures_codes_and_order():
    blk = dict(minutes_to_ko=10.0, market_suspended=True, odds_now=3.0)
    assert V.hard_failures(blk) == ['KICKOFF_TOO_CLOSE', 'MARKET_SUSPENDED', 'ODDS_OUT_OF_BAND']
    assert V.hard_failures(dict(minutes_to_ko=25.0, market_suspended=False, odds_now=1.25)) == ['KICKOFF_TOO_CLOSE']
    assert V.hard_failures(dict(minutes_to_ko=-5.0, odds_now=2.5)) == ['KICKOFF_TOO_CLOSE']
    assert V.hard_failures(dict(minutes_to_ko=25.1, odds_now=1.24)) == ['ODDS_OUT_OF_BAND']
    assert V.hard_failures(dict(minutes_to_ko=90, odds_now=1.8)) == []
    assert V.hard_failures(dict(minutes_to_ko=90, odds_now=1.1), min_odds=1.0) == []
    assert V.hard_failures(dict(minutes_to_ko=90, odds_now=2.6), max_odds=3.0, min_minutes=100) == ['KICKOFF_TOO_CLOSE']


def test_hard_failures_absent_block():
    assert V.hard_failures(None) == [] and V.hard_failures({}) == []
    assert V.hard_failures(dict(odds_now=None, minutes_to_ko=None, market_suspended=False)) == []
