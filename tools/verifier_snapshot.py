#!/usr/bin/env python3
"""verifier_snapshot.py - Sonnet verifier v5, workstream S.

Three jobs, all deterministic:
  1. slim_event / write_slim_snapshot - a copy of the SportyBet snapshot that keeps only what the HFPTS
     engine reads (the ledger in hfpts_selection_engine.DATA_LEDGER + the market ids build_selections and
     corner_selections look up). Same top-level shape, so load_snapshots() reads it unchanged.
  2. live_recheck - re-fetch the odds/kickoff of the events behind the legs about to be reviewed, from the
     same no-auth endpoint the scraper uses (factsCenter/event, productId=3).
  3. hard_failures - rule-based verdict codes from one live block (kickoff too close, suspended, out of band).

CLI: python -m tools.verifier_snapshot slim --src <snapshot> --out <path>
"""
import argparse
import concurrent.futures as cf
import datetime as dt
import gzip
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# ---- slimming ------------------------------------------------------------------------------------------
# Event-level keys the engine reads (DATA_LEDGER 'consumed'/'context'); 'intel' is unused and absent.
EVENT_KEYS = ('eventId', 'home', 'away', 'league', 'leagueId', 'kickoff_utc', 'marketCount', 'xg', 'availability',
              'weather', 'referee', 'liveInjuries', 'statscoverage')
# stats.* keys the engine reads; stats.goals is 'unused' in the ledger, anything else is not read at all.
STATS_KEYS = ('recentMatchDetails', 'recentMatchDetails_goals_long', 'recentMatchDetails_long', 'overunder',
              'scoringConceding', 'recentGoals', 'h2h', 'league', 'recentCorners', 'recentCornersAgainst',
              'specialsRecent', 'form', 'standings', 'possessionValue', 'seasonHalves', 'congestion',
              'entityMismatch', 'entityMismatchSides', 'teamProfiles', 'availability', 'commentary', 'conditions',
              'disciplinary', 'lineup', 'positionHistory', 'squadAverages', 'teamInfo', 'topAssists', 'topGoals',
              'venue')
# allMarkets ids looked up by build_selections / corner_selections / build_context / the 1X2 helpers.
# A test scans the engine source so a newly priced id cannot be forgotten here.
KEEP_MARKETS = frozenset((
    '1', '8', '10', '11', '12', '13', '16', '18', '19', '20', '29', '31', '32', '33', '34', '35', '36', '37',
    '48', '49', '50', '51', '52', '56', '57', '58', '59', '60', '63', '68', '69', '70', '75', '83', '85', '90',
    '91', '92', '95', '165', '166', '546', '547', '548', '854', '855', '856', '857', '858', '859', '860', '861',
    '862', '60200', '450001', '450002', '450003', '450004', '810002', '900300', '900301'))


def _slim_market(m):
    """Keep what the engine reads from one market: id, name, desc, specifier, outcome desc + odds."""
    return {'id': m.get('id'), 'name': m.get('name'), 'desc': m.get('desc'), 'specifier': m.get('specifier'),
            'outcomes': [{'desc': o.get('desc'), 'odds': o.get('odds')} for o in m.get('outcomes') or []]}


def slim_event(e):
    """Only the keys the engine reads, nested structure identical (input is never mutated)."""
    out = {k: e[k] for k in EVENT_KEYS if k in e}
    st = e.get('stats')
    if isinstance(st, dict):
        out['stats'] = {k: st[k] for k in STATS_KEYS if k in st}
    elif 'stats' in e:
        out['stats'] = st
    od = e.get('odds')
    if isinstance(od, dict):
        so = {}
        if 'allMarkets' in od:
            so['allMarkets'] = [_slim_market(m) for m in od['allMarkets'] or [] if str(m.get('id')) in KEEP_MARKETS]
        weh = (od.get('half') or {}).get('win_either_half') if isinstance(od.get('half'), dict) else None
        if weh is not None:
            so['half'] = {'win_either_half': weh}     # the only odds.half key the engine reads (fallback WEH)
        out['odds'] = so
    elif 'odds' in e:
        out['odds'] = od
    return out


def _read_json(p):
    op = gzip.open if str(p).endswith('.gz') else open
    with op(p, 'rt', encoding='utf-8') as f:
        return json.load(f)


def write_slim_snapshot(src_path, out_path):
    """Write the slim copy (atomic: temp file + rename). Returns {'events', 'bytes_in', 'bytes_out'}."""
    d = _read_json(src_path)
    slim = {k: v for k, v in d.items() if k != 'events'}
    slim['events'] = [slim_event(e) for e in d.get('events') or []]
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + f'.{os.getpid()}.tmp')
    with (gzip.open if out.name.endswith('.gz') else open)(tmp, 'wt', encoding='utf-8') as f:     # '.gz' out = gzip
        json.dump(slim, f, separators=(',', ':'), ensure_ascii=False)
    os.replace(tmp, out)
    return {'events': len(slim['events']), 'bytes_in': os.path.getsize(src_path), 'bytes_out': os.path.getsize(out)}


# ---- live re-check -------------------------------------------------------------------------------------
EVENT_URL = 'https://www.sportybet.com/api/ng/factsCenter/event?eventId={eid}&productId=3'   # same as scrape_fixtures._SB_EVENT_URL
_HDR = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/125.0.0.0'}          # same as scrape_fixtures._SB_HDR
MOVED_MIN = 10.0


def _iso(t):
    return t.astimezone(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _ts(s):
    try:
        t = dt.datetime.fromisoformat(str(s).replace('Z', '+00:00'))
        return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)
    except (TypeError, ValueError):
        return None


def _fetch_event(event_id, timeout_s):
    """Real HTTP: raw factsCenter/event JSON, or None on any failure. One attempt, no retries."""
    try:
        url = EVENT_URL.format(eid=urllib.parse.quote(str(event_id)))
        with urllib.request.urlopen(urllib.request.Request(url, headers=_HDR), timeout=max(0.1, timeout_s)) as r:
            return json.load(r)
    except Exception:
        return None


def _parse_live(raw):
    """raw API JSON -> (open markets in the snapshot shape, kickoff datetime|None), or None if unusable.
    Market shape follows scrape_fixtures._parse_all_markets; markets with status != 0 and outcomes with
    isActive == 0 are dropped, so 'not in the list' means 'not bettable now'."""
    if not isinstance(raw, dict):
        return None
    data = raw.get('data', raw)
    if not isinstance(data, dict) or not isinstance(data.get('markets'), list):
        return None
    mk = []
    for m in data['markets']:
        if not isinstance(m, dict) or m.get('status', 0) != 0:
            continue
        oc = [{'id': str(o.get('id', '')), 'desc': o.get('desc'), 'odds': o.get('odds')}
              for o in m.get('outcomes') or [] if o.get('odds') and o.get('isActive', 1) != 0]
        if oc:
            mk.append({'id': str(m.get('id', '')), 'name': m.get('name'), 'desc': m.get('desc'),
                       'group': m.get('group'), 'specifier': m.get('specifier'), 'outcomes': oc})
    ko = None
    try:
        ko = dt.datetime.fromtimestamp(float(data['estimateStartTime']) / 1000.0, dt.timezone.utc)
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        pass
    return mk, ko


def _live_odds(markets, book_as):
    """Odds of the booked market/selection in the live list, or None when it is gone."""
    for m in markets:
        if (m.get('name') or '') == (book_as.get('market_name') or '') and (m.get('specifier') or '') == (book_as.get('specifier') or ''):
            for o in m['outcomes']:
                if o.get('desc') == book_as.get('selection_desc'):
                    try:
                        return float(o['odds'])
                    except (TypeError, ValueError):
                        return None
    return None


def _block(leg, markets, ko_now, now, fetched_at):
    ba = leg.get('book_as')
    odds_now = _live_odds(markets, ba) if ba else None
    gone = bool(ba) and (odds_now is None or odds_now <= 1.0)
    try:
        odds = float(leg.get('odds'))
    except (TypeError, ValueError):
        odds = None
    drift = round((odds_now / odds - 1) * 100, 2) if odds_now and odds else None
    ko_leg = _ts(leg.get('kickoff'))
    ko = ko_now or ko_leg
    return {'odds_now': odds_now, 'drift_pct': drift,
            'kickoff_now': _iso(ko_now) if ko_now else None,
            'kickoff_moved': bool(ko_now and ko_leg and abs((ko_now - ko_leg).total_seconds()) >= MOVED_MIN * 60),
            'market_suspended': gone,
            'minutes_to_ko': round((ko - now).total_seconds() / 60, 1) if ko else None,
            'fetched_at': fetched_at}


def live_recheck(legs, now_utc, *, max_events=120, total_timeout_s=45.0, workers=8, fetch=None):
    """Re-check live odds / kickoff for ``legs`` (see module docstring). Never raises."""
    res = {'by_leg': {}, 'events_now': {}, 'fetched': 0, 'failed': 0, 'skipped': 0}
    try:
        if (os.environ.get('ORACLE_VERIFIER_LIVE') or 'on').strip().lower() in ('off', '0', 'false', 'no'):
            return res
        try:
            max_events = int(os.environ.get('ORACLE_VERIFIER_LIVE_MAX') or max_events)
        except ValueError:
            pass
        now = _ts(now_utc) if isinstance(now_utc, str) else (now_utc if now_utc.tzinfo else now_utc.replace(tzinfo=dt.timezone.utc))
        fetch = fetch or _fetch_event
        by_event = {}
        for leg in legs or []:
            by_event.setdefault(str(leg['eventId']), []).append(leg)
        far = dt.datetime.max.replace(tzinfo=dt.timezone.utc)
        order = sorted(by_event, key=lambda k: min((_ts(x.get('kickoff')) or far) for x in by_event[k]))
        res['skipped'] = max(0, len(order) - max_events)
        order = order[:max(0, max_events)]
        deadline = time.monotonic() + total_timeout_s

        def work(eid):
            left = deadline - time.monotonic()
            return _parse_live(fetch(eid, min(8.0, left))) if left > 0 else None

        pool = cf.ThreadPoolExecutor(max_workers=max(1, workers))
        futs = {pool.submit(work, eid): eid for eid in order}
        done = set()
        try:
            for f in cf.as_completed(futs, timeout=max(0.0, deadline - time.monotonic())):
                done.add(f)
                eid = futs[f]
                try:
                    parsed = f.result()
                except Exception:
                    parsed = None
                if parsed is None:
                    res['failed'] += 1
                    continue
                markets, ko_now = parsed
                stamp = _iso(dt.datetime.now(dt.timezone.utc))
                res['events_now'][eid] = markets
                for leg in by_event[eid]:
                    res['by_leg'][leg['legId']] = _block(leg, markets, ko_now, now, stamp)
                res['fetched'] += 1
        except cf.TimeoutError:
            pass
        res['failed'] += sum(1 for f in futs if f not in done)       # stragglers past the wall clock
        pool.shutdown(wait=False, cancel_futures=True)
    except Exception:
        pass
    return res


def hard_failures(live_block, *, min_odds=1.25, max_odds=2.50, min_minutes=25.0):
    """Deterministic verdict codes from one live block: KICKOFF_TOO_CLOSE, MARKET_SUSPENDED, ODDS_OUT_OF_BAND."""
    b = live_block or {}
    out = []
    if b.get('minutes_to_ko') is not None and b['minutes_to_ko'] <= min_minutes:
        out.append('KICKOFF_TOO_CLOSE')
    if b.get('market_suspended'):
        out.append('MARKET_SUSPENDED')
    o = b.get('odds_now')
    if o is not None and not (min_odds <= o <= max_odds):
        out.append('ODDS_OUT_OF_BAND')
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('slim', help='write a slim copy of a snapshot')
    s.add_argument('--src', required=True)
    s.add_argument('--out')
    a = ap.parse_args(argv)
    out = a.out or str(ROOT / '.tmp' / 'fixtures' / f'snapshot_slim_{dt.date.today().isoformat()}.json')
    r = write_slim_snapshot(a.src, out)
    print(f"{r['events']} events  {r['bytes_in'] / 1e6:.1f} MB -> {r['bytes_out'] / 1e6:.1f} MB  ({out})")
    return 0


if __name__ == '__main__':
    sys.exit(main())
