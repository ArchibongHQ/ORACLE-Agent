"""Verifier v5 backtest (plan docs/plans/2026-11-08_sonnet_verifier_v5_plan.md, section R.2).

PLAIN ENGLISH
-------------
For every graded slip leg of past HFPTS boards, rebuild the market-model probability ``p_mm`` (the bookmaker's own prices
fitted to one goals model, ``tools/hfpts_market_model.py``) from that day's ARCHIVED snapshot, then ask two questions:

1. Which probability predicted the results best: the blend ``p_comb``, the stats ``p_stats``, the de-vigged price ``p_mkt``
   or the market model ``p_mm``? (Brier score and log loss; lower is better.)
2. The v5 rule "REMOVE a leg whose stats beat the market model by more than G points while its expected value at the
   market-model probability is below F" - for which (G, F) does the REMOVE set hit clearly less often than the KEEP set?
   Acceptance (plan R.2): REMOVE hit rate at least 5 points below KEEP hit rate, and the kept (shipped) legs hit at least as
   often as all legs (the v4 board, which shipped all of them). The web block is absent historically, so no leg here has a
   confirmed web fact: this tests the deterministic core of rule 13, not Sonnet's judgement.

Only the archive whose sha256 matches ``inputs_<date>.json`` ``sidecarSha256`` is used (the board's own prices); a date
without one is skipped and listed. Nothing is written outside ``--out``.

    python -m tools.verifier_v5_backtest --from 2026-10-28 --to 2026-11-07 --out <dir>
"""
from __future__ import annotations

import argparse
import gzip
import itertools
import json
import math
import sys
from datetime import date as _date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import hfpts_market_model as MM  # noqa: E402
from tools import hfpts_selection_engine as H  # noqa: E402
from tools.settlement import sharp_baseline as SB  # noqa: E402

GAPS = (0.02, 0.04, 0.06, 0.08, 0.10)
FLOORS = (-0.10, -0.08, -0.05, -0.03, 0.0)
MIN_REMOVE_N = 20         # a REMOVE set smaller than this cannot pass: its hit rate is noise


def _dates(a, b):
    d, e = _date.fromisoformat(a), _date.fromisoformat(b)
    while d <= e:
        yield d.isoformat()
        d += timedelta(days=1)


def _archive_for(data_root, day, sha):
    arch = data_root / 'fixtures' / 'archive'
    for p in sorted(arch.glob(f'sportybet_{day}*.json.gz')):
        s = p.with_suffix('').with_suffix('.sha256')
        try:
            if s.is_file() and s.read_text(encoding='utf-8').split()[0] == sha:
                return p
        except (OSError, IndexError):
            continue
    return None


def p_mm_for_day(day, legs, data_root):
    """{(eventId, sfpt key): leg_block} for one board date; (None, reason) when the day cannot be rebuilt."""
    inp_p = data_root / 'oracle_engine' / f'inputs_{day}.json'
    try:
        inputs = json.loads(inp_p.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None, 'no inputs file'
    arch = _archive_for(data_root, day, inputs.get('sidecarSha256'))
    if arch is None:
        return None, 'no archive matching sidecarSha256'
    with gzip.open(arch, 'rt', encoding='utf-8') as f:
        doc = json.load(f)
    events = doc.get('events') if isinstance(doc, dict) else doc
    want = {str(l['eventId']) for l in legs}
    events = [e for e in events or [] if str(e.get('eventId')) in want]
    H.prepare_enrichment(events, H.parse_ts(inputs['nowUtc']), inputs)
    out = {}
    for e in events:
        try:
            c = H.build_ctx(e)
            sels = H.build_selections(c)
            fit = MM.fit_fixture(sels, rho=MM.rho_for_league(e.get('leagueId'), e.get('league')), h1_share=c.get('s1'))
        except Exception:
            continue
        if fit is None:
            continue
        by_key = {s['key']: s for s in sels}
        for l in legs:
            if str(l['eventId']) != str(e.get('eventId')) or l['key'] not in by_key:
                continue
            b = MM.leg_block(fit, by_key[l['key']], l['odds'], l['p_stats'], l['p_mkt'])
            if b:
                out[(str(l['eventId']), l['key'])] = b
    return out, None


def _score(rows, name):
    pairs = [(min(1 - 1e-4, max(1e-4, r[name])), r['hit']) for r in rows if r.get(name) is not None]
    if not pairs:
        return None
    n = len(pairs)
    return {'n': n, 'brier': round(sum((p - y) ** 2 for p, y in pairs) / n, 4),
            'logloss': round(-sum(y * math.log(p) + (1 - y) * math.log(1 - p) for p, y in pairs) / n, 4),
            'mean_p': round(sum(p for p, _ in pairs) / n, 4), 'hit': round(sum(y for _, y in pairs) / n, 4)}


def _set(rows):
    n = len(rows)
    if not n:
        return {'n': 0, 'hit': None, 'roi': None}
    prof = sum((r['odds'] - 1) if r['hit'] else -1 for r in rows)
    return {'n': n, 'hit': round(sum(r['hit'] for r in rows) / n, 4), 'roi': round(prof / n, 4)}


def sweep(rows):
    """Every (gap, floor) pair: REMOVE = gap_stats_mm > gap and ev_mm < floor; KEEP = the rest."""
    base = _set(rows)
    out = []
    for g, f in itertools.product(GAPS, FLOORS):
        rm = [r for r in rows if r['gap_stats_mm'] > g and r['ev_mm'] < f]
        kp = [r for r in rows if not (r['gap_stats_mm'] > g and r['ev_mm'] < f)]
        R, K = _set(rm), _set(kp)
        sep = None if R['hit'] is None or K['hit'] is None else round(100 * (K['hit'] - R['hit']), 1)
        ok = bool(R['n'] >= MIN_REMOVE_N and sep is not None and sep >= 5.0 and K['hit'] >= base['hit'])
        out.append({'gap': g, 'floor': f, 'remove': R, 'keep': K, 'separation_pts': sep, 'passes': ok})
    return base, out


def best_pair(grid):
    """The passing pair with the largest separation, ties broken by the larger REMOVE set; None when nothing passes."""
    ok = [x for x in grid if x['passes']]
    return max(ok, key=lambda x: (x['separation_pts'], x['remove']['n'])) if ok else None


def run(date_from, date_to, data_root):
    oc = SB.outcome_index(SB.co.read_rows(data_root / 'learning' / 'outcomes.jsonl'))     # the same reader sharp_baseline uses
    rows, skipped = [], {}
    for day in _dates(date_from, date_to):
        m = SB.load_method(data_root / 'oracle_engine' / f'method_{day}.json')
        if not m:
            skipped[day] = 'no method file'
            continue
        legs, seen = [], set()
        for slip, ls in (m.get('slips') or {}).items():
            for l in ls if isinstance(ls, list) else []:
                sf = l.get('sfpt') if isinstance(l, dict) else None
                if not isinstance(sf, dict) or (l['eventId'], l['type_key']) in seen:
                    continue
                orow = oc.get((day, str(l['eventId']), str(l['type_key']))) or {}
                hit, _ = SB._hit(orow.get('outcome'))
                if hit is None:
                    continue
                seen.add((l['eventId'], l['type_key']))
                legs.append({'eventId': l['eventId'], 'type_key': l['type_key'], 'key': sf.get('key'), 'odds': float(l['odds']),
                             'p_comb': sf.get('p_comb'), 'p_stats': sf.get('p_stats'), 'p_mkt': sf.get('p_mkt'),
                             'fam': sf.get('fam'), 'hit': hit, 'date': day})
        if not legs:
            skipped[day] = 'no graded slip legs'
            continue
        mm, why = p_mm_for_day(day, legs, data_root)
        if mm is None:
            skipped[day] = why
            continue
        for l in legs:
            b = mm.get((str(l['eventId']), l['key']))
            rows.append(dict(l, **({'p_mm': b['p_mm'], 'ev_mm': b['ev_mm'], 'gap_stats_mm': b['gap_stats_mm'],
                                    'fit_rmse': b['fit_rmse']} if b else {'p_mm': None})))
    with_mm = [r for r in rows if r.get('p_mm') is not None]
    scores = {n: _score(with_mm, n) for n in ('p_comb', 'p_stats', 'p_mkt', 'p_mm')}
    fams = {}
    for fam in sorted({r['fam'] for r in with_mm}, key=lambda f: -sum(1 for r in with_mm if r['fam'] == f))[:8]:
        sub = [r for r in with_mm if r['fam'] == fam]
        fams[fam] = {n: _score(sub, n) for n in ('p_comb', 'p_mm')}
    base, grid = sweep(with_mm)
    start = next(x for x in grid if x['gap'] == 0.06 and x['floor'] == -0.05)
    uplift = round(100 * sum(r['p_comb'] - r['p_mm'] for r in with_mm) / len(with_mm), 2) if with_mm else None
    return {'from': date_from, 'to': date_to, 'graded_legs': len(rows), 'legs_with_p_mm': len(with_mm), 'skipped_days': skipped,
            'mean_uplift_p_comb_vs_p_mm_pts': uplift, 'scores': scores, 'by_family': fams, 'all_legs': base,
            'starting_thresholds': start, 'best_passing': best_pair(grid), 'grid': grid}


def main(argv=None):
    ap = argparse.ArgumentParser(prog='python -m tools.verifier_v5_backtest')
    ap.add_argument('--from', dest='date_from', required=True)
    ap.add_argument('--to', dest='date_to', required=True)
    ap.add_argument('--data-root', default=str(ROOT / '.tmp'), help='folder holding oracle_engine/, fixtures/archive/, learning/')
    ap.add_argument('--out', required=True)
    a = ap.parse_args(argv)
    rep = run(a.date_from, a.date_to, Path(a.data_root))
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / 'verifier_v5_backtest.json').write_text(json.dumps(rep, indent=1), encoding='utf-8')
    print(json.dumps({k: rep[k] for k in ('graded_legs', 'legs_with_p_mm', 'mean_uplift_p_comb_vs_p_mm_pts', 'scores', 'all_legs',
                                          'starting_thresholds', 'best_passing', 'skipped_days')}, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
