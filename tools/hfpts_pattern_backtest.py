"""Backtest of the pattern signals v2 (tools/hfpts_pattern_signals.py) on archived slates with recorded results.

PLAIN ENGLISH
-------------
For every date with an archived morning snapshot (`.tmp/fixtures/archive/sportybet_<date>.json.gz`) and a recorded-results
file (`.tmp/results/results_<date>.json`) the CURRENT engine code re-prices the slate exactly as the daily run does (production
defaults, analyst off, clock = the snapshot's scrape time, so only pre-match data is used). Every gated leg is then graded
from the recorded final / half-time score and corner counts with the leg's own settle rule, and the slips are rebuilt once
per configuration (baseline, each HFPTS_PS_* flag, combinations). Pricing runs once per day; the flags only act after
pricing (ranking / Core probability), so one priced pool serves every configuration.

Measures (pushes and ungradable legs are excluded, never guessed):
* hit rate and the market's expected hit rate (mean de-vigged p_mkt) of the shipped legs; excess = hit - p_mkt, the only
  number that shows selection skill (positive = the slips pick legs that beat their price);
* Brier score of the reported probability (cal_p) vs the market's, Brier skill = 1 - Brier(model) / Brier(market);
* calibration by decile (predicted vs realised) on every graded gated leg;
* a fixture-clustered bootstrap interval on the excess, because legs of one fixture are not independent.

Approximation (stated in the report): the analyst-off verifier is replayed as "every deterministic non-KEEP verdict is
excluded"; deterministic MODIFY swaps are not re-inserted.

    python -m tools.hfpts_pattern_backtest --from 2026-10-23 --to 2026-11-03 --out .tmp/ps_bt
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import math
import os
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import hfpts_pattern_signals as PS  # noqa: E402
from tools import hfpts_selection_engine as H  # noqa: E402

LIVE = Path(r'C:\Users\HP PC\Documents\ORACLE\ORACLE Agent\.tmp')
CORNER_IDS = ('166', '900300', '900301', '165')

#: configurations: name -> env overrides (every HFPTS_PS_* not named is off)
CONFIGS = {
    'base': {},
    'EB': {'HFPTS_PS_EB': 'on'},
    'EB_m4': {'HFPTS_PS_EB': 'on', 'HFPTS_PS_M': '4'},
    'EB_m16': {'HFPTS_PS_EB': 'on', 'HFPTS_PS_M': '16'},
    'STABLE': {'HFPTS_PS_STABLE': 'on'},
    'TREND+': {'HFPTS_PS_TREND': 'on', 'HFPTS_PS_TREND_W': '0.10'},
    'TREND-': {'HFPTS_PS_TREND': 'on', 'HFPTS_PS_TREND_W': '-0.10'},
    'CAL': {'HFPTS_PS_CAL': 'on'},
    'EB+STABLE': {'HFPTS_PS_EB': 'on', 'HFPTS_PS_STABLE': 'on'},
    'EB+STABLE+CAL': {'HFPTS_PS_EB': 'on', 'HFPTS_PS_STABLE': 'on', 'HFPTS_PS_CAL': 'on'},
    'RANK_SHRUNK(step3b)': {'HFPTS_RANK_SHRUNK': 'on'},       # the existing sharp-plan comparator (shrink_k 2 toward the market)
}
PS_ENV = ('HFPTS_PS_EB', 'HFPTS_PS_STABLE', 'HFPTS_PS_TREND', 'HFPTS_PS_CAL', 'HFPTS_PS_M', 'HFPTS_PS_TREND_W', 'HFPTS_PS_CAL_AB',
          'HFPTS_RANK_SHRUNK')


def set_env(over):
    for k in PS_ENV:
        os.environ.pop(k, None)
    os.environ.update(over)


# ---------------------------------------------------------------------------------------------- grading
def _res_index(doc):
    rs = doc.get('results') if isinstance(doc, dict) else doc
    return {str(r.get('event_id')): r for r in rs or [] if isinstance(r, dict)}


def orient(res, e):
    """Result oriented to the event's home/away (swapped when the result lists the teams the other way round)."""
    if res is None:
        return None
    hn, an = H.norm_name(e.get('home')), H.norm_name(e.get('away'))
    rh, ra = H.norm_name(res.get('home')), H.norm_name(res.get('away'))
    if rh == an and ra == hn and rh != hn:
        c = res.get('corners') or {}
        return dict(res, home=res.get('away'), away=res.get('home'), home_goals=res.get('away_goals'),
                    away_goals=res.get('home_goals'), home_goals_ht=res.get('away_goals_ht'),
                    away_goals_ht=res.get('home_goals_ht'), corners={'home': c.get('away'), 'away': c.get('home')})
    return res


def grade(r, sel_map, res):
    """1 / 0 / None (push, half result, no data, goal-order market)."""
    if res is None or res.get('home_goals') is None or res.get('away_goals') is None:
        return None
    p = str(r['key']).split('|')
    if p[0] in CORNER_IDS:
        c = res.get('corners') or {}
        ch, ca = c.get('home'), c.get('away')
        if ch is None or ca is None:
            return None
        L = float(p[2])
        if p[0] == '165':
            m = (ch - ca) if p[1] == 'home' else (ca - ch)
            v = m + L
            return None if v == 0 else int(v > 0)
        x = ch + ca if p[0] == '166' else (ch if p[0] == '900300' else ca)
        if x == L:
            return None
        return int((x > L) == (p[1] == 'O'))
    sel = sel_map.get(r['key'])
    if sel is None or getattr(sel['pred'], 'seq', None):
        return None
    h1, a1 = res.get('home_goals_ht'), res.get('away_goals_ht')
    if sel['needs_half'] and (h1 is None or a1 is None):
        return None
    out = sel['pred'](res['home_goals'], res['away_goals'], h1, a1)
    return 1 if out == 'W' else 0 if out == 'L' else None


# ---------------------------------------------------------------------------------------------- one day
def price_day(date, snap, results_doc, inputs=None):
    events, meta = H.load_snapshots([str(snap)])
    scraped = max((s for _, s, _ in meta if s), default=None)
    now = H.parse_ts(scraped) if scraped else H.parse_ts(f'{date}T06:00:00Z')
    cutoff = now + dt.timedelta(minutes=H.CFG['buffer_min'])
    H.prepare_enrichment(events, now, inputs)
    ridx = _res_index(results_doc)
    pool, rows_by_eid, ctx_by_eid = [], {}, {}
    for e in events:
        try:
            if H.parse_ts(e['kickoff_utc']) <= cutoff or not e.get('stats'):
                continue
        except Exception:
            continue
        if H.enrich_on() and H.entity_gate(e):
            continue
        try:
            c = H.build_ctx(e)
            rows = H.price_fixture(c, H.CFG['min_odds'], H.CFG['max_odds'])
        except Exception:
            continue
        eid = str(e.get('eventId'))
        ctx_by_eid[eid] = c
        rows_by_eid[eid] = rows
        sel_map = {}
        for s in H.build_selections(c):
            sel_map.setdefault(s['key'], s)
        res = orient(ridx.get(eid), e)
        for r in rows:
            r['xg_real'] = c.get('xg_real')
            r['xg_kind'] = (c.get('xg_info') or {}).get('kind')
            r['score_cand'] = H.score(r, 'candidates'); r['score_acca'] = H.score(r, 'acca')
            r['gated'] = H.passes(r, H.CFG['min_odds'], H.CFG['max_odds'])
            if r['gated']:
                r['hit'] = grade(r, sel_map, res)
                r['date'] = date
                pool.append(r)
    excluded = set()
    for r in pool:
        d = H.det_verdict(r, rows_by_eid.get(str(r['eventId']), [r]), H.CFG['min_odds'], H.CFG['max_odds'])
        if d['verdict'] != 'KEEP':
            excluded.add(H.leg_id(r))
    return pool, excluded, {'events': len(events), 'priced_fixtures': len(rows_by_eid), 'now': H.iso_z(now) if hasattr(H, 'iso_z') else str(now)}


def build_for(pool, excluded, P):
    for r in pool:
        for k in ('pat_z', '_ps_key', '_ps_win', 'pat_inherit'):
            r.pop(k, None)
        r['score_cand'] = H.score(r, 'candidates'); r['score_acca'] = H.score(r, 'acca')
    slips, cores, _ = H.build_slips(pool, P, frozenset(excluded))
    return slips, cores


# ---------------------------------------------------------------------------------------------- stats
def _brier(pairs):
    return sum((p - y) ** 2 for p, y in pairs) / len(pairs) if pairs else None


def summarise(legs, pkey='p_rep'):
    g = [r for r in legs if r.get('hit') in (0, 1)]
    n = len(g)
    if not n:
        return {'legs': len(legs), 'graded': 0}
    hit = sum(r['hit'] for r in g) / n
    pm = sum(r['p_mkt'] for r in g) / n
    pr = sum(r[pkey] for r in g) / n
    bm = _brier([(r[pkey], r['hit']) for r in g]); bk = _brier([(r['p_mkt'], r['hit']) for r in g])
    return {'legs': len(legs), 'graded': n, 'fixtures': len({(r['date'], r['eventId']) for r in g}), 'hit': hit,
            'p_mkt': pm, 'p_rep': pr, 'p_comb': sum(r['p_comb'] for r in g) / n, 'excess': hit - pm,
            'brier_model': bm, 'brier_market': bk, 'skill': (1 - bm / bk) if bk else None,
            'odds': sum(r['odds'] for r in g) / n,
            'roi': sum((r['odds'] - 1) if r['hit'] else -1 for r in g) / n}


def boot_excess(legs, n_boot=1000, seed=7):
    """Fixture-clustered bootstrap 90% interval of hit - p_mkt."""
    g = [r for r in legs if r.get('hit') in (0, 1)]
    by = collections.defaultdict(list)
    for r in g:
        by[(r['date'], r['eventId'])].append(r['hit'] - r['p_mkt'])
    cl = list(by.values())
    if len(cl) < 5:
        return None
    rnd = random.Random(seed)
    vals = []
    for _ in range(n_boot):
        s = c = 0
        for _ in range(len(cl)):
            x = cl[rnd.randrange(len(cl))]
            s += sum(x); c += len(x)
        vals.append(s / c)
    vals.sort()
    return vals[int(0.05 * n_boot)], vals[int(0.95 * n_boot)]


def paired_delta(a_legs, b_legs, n_boot=1000, seed=11):
    """Bootstrap (by day) 90% interval of excess(b) - excess(a) over the union of fixtures; days are the clusters here
    because the two arms ship different legs."""
    days = sorted({r['date'] for r in a_legs + b_legs})
    def ex(legs):
        g = [r for r in legs if r.get('hit') in (0, 1)]
        return (sum(r['hit'] - r['p_mkt'] for r in g), len(g))
    per = {d: (ex([r for r in a_legs if r['date'] == d]), ex([r for r in b_legs if r['date'] == d])) for d in days}
    rnd = random.Random(seed)
    vals = []
    for _ in range(n_boot):
        sa = ca = sb = cb = 0
        for _ in days:
            (x, y), (u, v) = per[days[rnd.randrange(len(days))]]
            sa += x; ca += y; sb += u; cb += v
        if ca and cb:
            vals.append(sb / cb - sa / ca)
    vals.sort()
    return (vals[int(0.05 * len(vals))], vals[int(0.95 * len(vals))]) if vals else None


def deciles(rows, key):
    g = sorted((r for r in rows if r.get('hit') in (0, 1)), key=lambda r: r[key])
    out = []
    if not g:
        return out
    k = 10
    for i in range(k):
        b = g[i * len(g) // k:(i + 1) * len(g) // k]
        if b:
            out.append({'n': len(b), 'pred': sum(r[key] for r in b) / len(b), 'real': sum(r['hit'] for r in b) / len(b),
                        'p_mkt': sum(r['p_mkt'] for r in b) / len(b)})
    return out


def corr(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs)); sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sx * sy) if sx and sy else None


# ---------------------------------------------------------------------------------------------- run
def dates(a, b):
    d0, d1 = dt.date.fromisoformat(a), dt.date.fromisoformat(b)
    return [(d0 + dt.timedelta(days=i)).isoformat() for i in range((d1 - d0).days + 1)]


def run(date_from, date_to, out_dir, snap_dir, results_dir, inputs_dir, configs=None, log=print, reuse=False):
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    configs = configs or CONFIGS
    P = H.load_slip_params()
    days = []
    set_env({})
    for d in dates(date_from, date_to):
        snap = Path(snap_dir) / f'sportybet_{d}.json.gz'
        rf = Path(results_dir) / f'results_{d}.json'
        if not snap.is_file() or not rf.is_file():
            log(f'{d}: skipped (snapshot {snap.is_file()}, results {rf.is_file()})')
            continue
        inp = Path(inputs_dir) / f'inputs_{d}.json'
        inputs = None
        if inp.is_file():
            try:
                inputs = json.loads(inp.read_text(encoding='utf-8'))
            except ValueError:
                inputs = None
        t0 = time.time()
        pk = out / f'pool_{d}.json'                    # priced pool cache (re-scoring configs needs no re-pricing); JSON, not pickle
        if reuse and pk.is_file():
            pool, excl, info = json.loads(pk.read_text(encoding='utf-8'))
            excl = set(excl)
        else:
            pool, excl, info = price_day(d, snap, json.loads(rf.read_text(encoding='utf-8')), inputs)
            pk.write_text(json.dumps([pool, sorted(excl), info], default=str), encoding='utf-8')
        info.update(date=d, gated=len(pool), graded=sum(1 for r in pool if r.get('hit') in (0, 1)), excluded=len(excl),
                    secs=round(time.time() - t0, 1))
        log(f"{d}: {info}")
        days.append((d, pool, excl, info))
    # ---- calibration fit, leave-one-day-out (each day's map is fitted on the OTHER days only)
    allg = [(r['p_comb'], r['p_mkt'], r['hit'], d) for d, pool, _, _ in days for r in pool if r.get('hit') in (0, 1)]
    cal_lodo = {d: PS.fit_cal([(a, b, y) for a, b, y, dd in allg if dd != d]) for d, _, _, _ in days}
    cal_all = PS.fit_cal([(a, b, y) for a, b, y, _ in allg])
    # ---- per-row signals (flags on only to compute them; the ranking flags do not change pricing)
    rows_out = []
    set_env({'HFPTS_PS_EB': 'on'})
    for d, pool, _, _ in days:
        for r in pool:
            for k in ('_ps_key', '_ps_win'):
                r.pop(k, None)
            r['_sig'] = {'f_raw': None, 'f_eb': PS.f_eb(r), 'stab': PS.stability(r), 'trend': PS.trend(r),
                         'deepest': PS.deepest(r), 'cal_v1': r['p_mkt'] + H.CFG['calib_lambda'] * (r['p_comb'] - r['p_mkt']),
                         'cal_ps': PS.cal_map(r['p_comb'], r['p_mkt'], cal_lodo[d])}
    set_env({})
    for d, pool, _, _ in days:
        for r in pool:
            r['_sig']['f_raw'] = H.pat_F(r)
            r['_sig']['pat_ok'] = H.pat_ok(r)
            r['_sig']['pat_score'] = H.pat_score(r)
            rows_out.append({'date': d, 'eventId': r['eventId'], 'key': r['key'], 'fam': r['fam'], 'odds': r['odds'],
                             'p_mkt': r['p_mkt'], 'p_comb': r['p_comb'], 'p_stats_raw': r.get('p_stats_raw', r['p_stats']),
                             'push': r.get('push', 0), 'hit': r.get('hit'), **r['_sig']})
    with (out / 'rows.jsonl').open('w', encoding='utf-8') as fh:
        for x in rows_out:
            fh.write(json.dumps(x) + '\n')
    # ---- slips per configuration
    res = {'days': [i for _, _, _, i in days], 'cal_all': cal_all, 'cal_lodo': cal_lodo, 'configs': {}}
    legs_by_cfg = {}
    for name, over in configs.items():
        all_legs, per_slip, counts = [], collections.defaultdict(list), {}
        for d, pool, excl, _ in days:
            env = dict(over)
            if over.get('HFPTS_PS_CAL') == 'on':
                env['HFPTS_PS_CAL_AB'] = '%r,%r' % cal_lodo[d]
            set_env(env)
            slips, cores = build_for(pool, excl, P)
            seen = set()
            cnt = {}
            for kind, legs in list(slips.items()) + [(k + '_CORE', v) for k, v in cores.items()]:
                cnt[kind] = len(legs)
                for r in legs:
                    x = {'date': d, 'eventId': r['eventId'], 'key': r['key'], 'fam': r['fam'], 'odds': r['odds'],
                         'p_mkt': r['p_mkt'], 'p_comb': r['p_comb'], 'p_rep': H.cal_p(r), 'hit': r.get('hit')}
                    per_slip[kind].append(x)
                    if (r['eventId'], r['key']) not in seen:
                        seen.add((r['eventId'], r['key'])); all_legs.append(x)
            counts[d] = cnt
        set_env({})
        legs_by_cfg[name] = all_legs
        res['configs'][name] = {'env': over, 'unique': summarise(all_legs), 'ci_excess': boot_excess(all_legs),
                                'slips': {k: summarise(v) for k, v in sorted(per_slip.items())}, 'counts': counts}
        log(f"config {name}: {res['configs'][name]['unique']}")
    for name in configs:
        if name != 'base':
            res['configs'][name]['delta_vs_base_ci'] = paired_delta(legs_by_cfg['base'], legs_by_cfg[name])
    # ---- row-level: calibration and signal information on every graded gated leg
    g = [x for x in rows_out if x['hit'] in (0, 1)]
    pk = [x for x in g if x['pat_ok']]
    res['rows'] = {'graded_gated': len(g), 'fixtures': len({(x['date'], x['eventId']) for x in g}), 'pat_ok': len(pk)}
    res['calibration'] = {k: deciles(g, k) for k in ('p_comb', 'p_mkt', 'cal_v1', 'cal_ps')}
    res['brier_rows'] = {k: _brier([(x[k], x['hit']) for x in g]) for k in ('p_comb', 'p_mkt', 'cal_v1', 'cal_ps')}
    res['signal_info'] = {}
    for k in ('f_raw', 'f_eb', 'stab', 'trend', 'pat_score', 'p_stats_raw'):
        for lab, sub in (('gated', g), ('pat_ok', pk)):
            res['signal_info'][f'{k}|{lab}'] = {
                'n': len(sub), 'corr_with_hit_minus_pmkt': corr([x[k] for x in sub], [x['hit'] - x['p_mkt'] for x in sub]),
                'deciles': [{'n': b['n'], 'sig': b['pred'], 'real': b['real'], 'p_mkt': b['p_mkt']} for b in deciles(sub, k)]}
    (out / 'results.json').write_text(json.dumps(res, indent=1, default=str), encoding='utf-8')
    (out / 'report.md').write_text(render(res), encoding='utf-8')
    return res


def _p(x, nd=1, sign=False):
    if x is None:
        return 'n/a'
    return f'{x * 100:+.{nd}f}' if sign else f'{x * 100:.{nd}f}'


def render(res):
    L = ['# Pattern signals v2 backtest', '', '**n is small: every number below is a direction, not a verdict.** '
         'Legs within a fixture are correlated; intervals are bootstrap 90%.', '']
    L += ['## Days', '', '| date | events | priced fixtures | gated legs | graded | det-excluded | secs |', '|---|---|---|---|---|---|---|']
    for i in res['days']:
        L.append(f"| {i['date']} | {i['events']} | {i['priced_fixtures']} | {i['gated']} | {i['graded']} | {i['excluded']} | {i['secs']} |")
    L += ['', f"Calibration map fitted on all graded gated legs: a={res['cal_all'][0]:+.3f}, b={res['cal_all'][1]:.3f} "
          '(slip runs use the leave-one-day-out fit).', '']
    L += ['## Shipped legs (all slips + Cores, each physical leg once)', '',
          '| config | legs | graded | fixtures | hit % | market p % | reported p % | excess (pts) | 90% CI excess | delta vs base CI | Brier skill | ROI % |',
          '|---|---|---|---|---|---|---|---|---|---|---|---|']
    for name, c in res['configs'].items():
        u = c['unique']
        ci = c.get('ci_excess'); dl = c.get('delta_vs_base_ci')
        L.append(f"| {name} | {u['legs']} | {u['graded']} | {u.get('fixtures', 0)} | {_p(u.get('hit'))} | {_p(u.get('p_mkt'))} | "
                 f"{_p(u.get('p_rep'))} | {_p(u.get('excess'), 1, True)} | "
                 f"{('[' + _p(ci[0], 1, True) + ', ' + _p(ci[1], 1, True) + ']') if ci else 'n/a'} | "
                 f"{('[' + _p(dl[0], 1, True) + ', ' + _p(dl[1], 1, True) + ']') if dl else '-'} | "
                 f"{(u['skill'] if u.get('skill') is not None else float('nan')):+.4f} | {_p(u.get('roi'), 1, True)} |")
    L += ['', '## Per slip (graded legs / hit % / excess pts)', '']
    names = list(res['configs'])
    kinds = sorted({k for c in res['configs'].values() for k in c['slips']})
    L += ['| slip | ' + ' | '.join(names) + ' |', '|---|' + '---|' * len(names)]
    for k in kinds:
        cells = []
        for nme in names:
            s = res['configs'][nme]['slips'].get(k) or {}
            cells.append(f"{s.get('graded', 0)} / {_p(s.get('hit'), 0)} / {_p(s.get('excess'), 1, True)}" if s.get('graded') else '0')
        L.append(f'| {k} | ' + ' | '.join(cells) + ' |')
    L += ['', f"## Every graded gated leg (n={res['rows']['graded_gated']}, fixtures {res['rows']['fixtures']}, pattern-qualified {res['rows']['pat_ok']})", '',
          '| probability | Brier |', '|---|---|']
    for k, v in res['brier_rows'].items():
        L.append(f'| {k} | {v:.4f} |')
    L += ['', '### Calibration by decile (predicted % -> realised %)', '']
    for k, rows in res['calibration'].items():
        L.append(f'- **{k}**: ' + '; '.join(f"{_p(b['pred'], 0)}->{_p(b['real'], 0)} (n {b['n']})" for b in rows))
    L += ['', '### Signal information beyond the price', '',
          'corr = correlation of the signal with (hit - p_mkt): above zero means the signal finds legs that beat their price.', '',
          '| signal | pool | n | corr | top decile real - p_mkt | bottom decile real - p_mkt |', '|---|---|---|---|---|---|']
    for k, v in res['signal_info'].items():
        s, pool = k.split('|')
        dd = v['deciles']
        top = (dd[-1]['real'] - dd[-1]['p_mkt']) if dd else None
        bot = (dd[0]['real'] - dd[0]['p_mkt']) if dd else None
        cr = v['corr_with_hit_minus_pmkt']
        L.append(f"| {s} | {pool} | {v['n']} | {cr:+.3f} | {_p(top, 1, True)} | {_p(bot, 1, True)} |" if cr is not None else
                 f"| {s} | {pool} | {v['n']} | n/a | | |")
    return '\n'.join(L) + '\n'


def main(argv=None):
    ap = argparse.ArgumentParser(description='Pattern signals v2 backtest')
    ap.add_argument('--from', dest='date_from', required=True)
    ap.add_argument('--to', dest='date_to', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--snap-dir', default=str(LIVE / 'fixtures' / 'archive'))
    ap.add_argument('--results-dir', default=str(LIVE / 'results'))
    ap.add_argument('--inputs-dir', default=str(LIVE / 'oracle_engine'))
    ap.add_argument('--reuse', action='store_true', help='reuse the priced pools cached in --out (pool_<date>.json)')
    ap.add_argument('--configs', default='', help='comma list of CONFIGS names (default: all)')
    a = ap.parse_args(argv)
    cfg = {k: CONFIGS[k] for k in a.configs.split(',') if k} if a.configs else None
    run(a.date_from, a.date_to, a.out, a.snap_dir, a.results_dir, a.inputs_dir, configs=cfg,
        log=lambda s: print(s, flush=True), reuse=a.reuse)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
