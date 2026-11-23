#!/usr/bin/env python3
"""
SFPT engine - Highest Frequency, Patterns & Trends Signals (v2)

Fixture-agnostic pre-match analyser for football odds + stats snapshots.

Modes
  candidates : best N bet candidates, one market per fixture, family quotas/caps
  acca       : best N accumulator legs ranked by hit-probability, cumulative maths
  adjudicate : KEEP / MODIFY / REMOVE verdicts for a user-supplied pick list
  keys       : list every selection key the engine can price for one fixture

Usage
  python3 -I sfpt_engine.py candidates <snapshot.json[.gz]> [more snapshots] --out DIR [--n 40]
  python3 -I sfpt_engine.py acca       <snapshot...> --out DIR [--n 40]
  python3 -I sfpt_engine.py adjudicate <snapshot...> --picks picks.json --out DIR
  python3 -I sfpt_engine.py keys       <snapshot...> --fixture "Home v Away"
Common options
  --now ISO_UTC        override "now" (default: system UTC clock)
  --buffer-min 10      only fixtures kicking off at least this many minutes after now
  --min-odds 1.25 --max-odds 3.0
  --tz-offset 1        hours added to UTC when printing kick-off times (e.g. 1 = WAT)
  --include-volatile   keep youth / reserve leagues in acca mode
"""
import argparse, collections, csv, datetime as dt, difflib, gzip, json, math, os, re, sys

# =====================================================================  CONFIG
CFG = {
    'A_market': 3.0,        # weight of the de-vigged market probability in the blend
    'rel_k': 8.0,           # reliability r = n/(n+rel_k)
    'shrink_k': 2.0,        # pseudo-obs pulling small-sample frequencies toward market
    'min_src': 4,           # minimum independent sources
    'min_W': 1.8,           # minimum summed reliability weight of stats sources
    'min_gap': 0.02,        # stats must beat market-implied by >= this
    'sd_pen_cand': 0.5, 'gap_bonus_cand': 0.15,
    'sd_pen_acca': 0.6, 'gap_bonus_acca': 0.10,
    'h2h_max': 8, 'long_max': 14,
    'quota': {'Win Either Half': 3, 'Double Chance': 3, 'Asian Handicap': 4, 'Team Goals': 4,
              'FH/SH Goals': 4, 'FH/SH Team Goals': 2, 'Corners Total': 3, 'Team Corners': 3,
              'Corner Handicap': 1, 'Goals O/U': 4, 'BTTS': 3},
    'cap_cand': 5, 'cap_acca': 8,
    'stale_hours': 3.0,
}
VOLATILE_RX = re.compile(r'\bU-?(15|16|17|18|19|20|21|23)\b|Reserves?|Juvenil|Primavera|Youth|Academy|\bII\b|\bB team\b', re.I)
WOMEN_RX = re.compile(r'\bWomen|Womens|Femenin|Feminine|Frauen|\bW\b|Lionesses|Ladies', re.I)


# =====================================================================  helpers
def g(o, *path, default=None):
    for p in path:
        if isinstance(o, dict) and p in o and o[p] is not None:
            o = o[p]
        else:
            return default
    return o


def fl(x):
    try:
        return float(x)
    except Exception:
        return None


def pois_pmf(l, n=11):
    l = max(l, 1e-6)
    p = [math.exp(-l)]
    for k in range(1, n):
        p.append(p[-1] * l / k)
    return p


def norm_cdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def rel(n):
    return n / (n + CFG['rel_k'])


def is_half(x):           # x.5 line
    return abs(x * 2 - round(x * 2)) < 1e-9 and abs(x - round(x)) > 1e-9


def is_whole(x):
    return abs(x - round(x)) < 1e-9


def is_quarter(x):
    return abs(x * 4 - round(x * 4)) < 1e-9 and not is_half(x) and not is_whole(x)


def load_snapshots(paths):
    """Merge one or more snapshot files; newest scrape wins per eventId."""
    best, meta = {}, []
    for p in paths:
        op = gzip.open if p.endswith('.gz') else open
        with op(p, 'rt', encoding='utf-8') as f:
            d = json.load(f)
        meta.append((p, d.get('scraped_at'), len(d.get('events') or [])))
        for e in d.get('events') or []:
            k = e.get('eventId') or (e.get('home'), e.get('away'), e.get('kickoff_utc'))
            prev = best.get(k)
            if prev is None or (d.get('scraped_at') or '') >= prev[0]:
                best[k] = (d.get('scraped_at') or '', e)
    return [v[1] for v in best.values()], meta


def parse_ts(s):
    return dt.datetime.fromisoformat(s.replace('Z', '+00:00'))


# =====================================================================  goal models
class Model:
    """Independent Poisson goals with a first-half share s1 (2H = 1 - s1)."""

    def __init__(self, name, lh, la, s1, w, n):
        self.name, self.lh, self.la, self.s1, self.w, self.n = name, max(lh, 0.05), max(la, 0.05), s1, w, n
        self._ft = self._half = None

    def ft(self):
        if self._ft is None:
            ph, pa = pois_pmf(self.lh), pois_pmf(self.la)
            self._ft = [(i, j, a * b) for i, a in enumerate(ph) for j, b in enumerate(pa) if a * b > 1e-8]
        return self._ft

    def half(self):
        if self._half is None:
            s1, s2 = self.s1, 1 - self.s1
            h1, a1 = pois_pmf(self.lh * s1, 7), pois_pmf(self.la * s1, 7)
            h2, a2 = pois_pmf(self.lh * s2, 7), pois_pmf(self.la * s2, 7)
            first = [(i, j, x * y) for i, x in enumerate(h1) for j, y in enumerate(a1) if x * y > 1e-6]
            second = [(i, j, x * y) for i, x in enumerate(h2) for j, y in enumerate(a2) if x * y > 1e-6]
            self._half = [(i1 + i2, j1 + j2, i1, j1, p1 * p2) for i1, j1, p1 in first for i2, j2, p2 in second if p1 * p2 > 1e-7]
        return self._half

    def prob(self, pred, needs_half):
        """returns (P(win), P(push)) for a settle-predicate returning 'W','P','L'."""
        w = pu = 0.0
        if needs_half:
            for H, A, h1, a1, p in self.half():
                r = pred(H, A, h1, a1)
                if r == 'W': w += p
                elif r == 'P': pu += p
        else:
            for H, A, p in self.ft():
                r = pred(H, A, None, None)
                if r == 'W': w += p
                elif r == 'P': pu += p
        return w, pu


# =====================================================================  per-fixture context
def build_ctx(e):
    s = e.get('stats') or {}
    c = {'e': e, 's': s, 'lg': s.get('league') or {}}
    lg = c['lg']
    p1, ftg = fl(lg.get('goals_p1_avg')), fl(lg.get('goals_ft_avg'))
    s1 = min(0.5, max(0.38, p1 / ftg)) if p1 and ftg else 0.45
    c['s1'] = s1
    rmd = s.get('recentMatchDetails') or {}
    rows = {}
    for side in ('home', 'away'):
        rows[side] = [m for m in (rmd.get(side) or []) if m.get('gf') is not None and m.get('ga') is not None]
    c['r'] = rows
    # fixture-oriented rows (H, A, h1, a1): home team as-is, away team flipped
    c['rows_home'] = [(m['gf'], m['ga'], m.get('htGf'), m.get('htGa')) for m in rows['home']]
    c['rows_away'] = [(m['ga'], m['gf'], m.get('htGa'), m.get('htGf')) for m in rows['away']]
    long_ = s.get('recentMatchDetails_long') or {}
    c['long'] = {sd: [(m['cf'], m['ca']) for m in (long_.get(sd) or []) if m.get('cf') is not None and m.get('ca') is not None][:CFG['long_max']]
                 for sd in ('home', 'away')}
    c['sc'], c['ou'] = s.get('scoringConceding') or {}, s.get('overunder') or {}
    form = s.get('form') or {}
    hn, an = g(form, 'home', 'name') or e['home'], g(form, 'away', 'name') or e['away']
    h2 = []
    for m in (g(s, 'h2h', 'matches') or [])[:CFG['h2h_max']]:
        try:
            if m['home_team'] == hn and m['away_team'] == an:
                h2.append((m['home_goals'], m['away_goals'], None, None))
            elif m['home_team'] == an and m['away_team'] == hn:
                h2.append((m['away_goals'], m['home_goals'], None, None))
        except Exception:
            pass
    c['h2h'] = h2
    models = []
    xh, xa = g(e, 'xg', 'home') or {}, g(e, 'xg', 'away') or {}
    if all(fl(xh.get(k)) is not None and fl(xa.get(k)) is not None for k in ('xgf', 'xga')):
        models.append(Model('xG model', (xh['xgf'] + xa['xga']) / 2, (xa['xgf'] + xh['xga']) / 2, s1, 1.0, min(30, xh.get('n') or 20)))
    rg = s.get('recentGoals') or {}
    if all(g(rg, sd, k) is not None for sd in ('home', 'away') for k in ('scored_avg', 'conceded_avg')):
        n = min(g(rg, 'home', 'n', default=5), g(rg, 'away', 'n', default=5))
        models.append(Model('form-goals model', (rg['home']['scored_avg'] + rg['away']['conceded_avg']) / 2,
                            (rg['away']['scored_avg'] + rg['home']['conceded_avg']) / 2, s1, 0.8, n))
    hv, av = g(c['sc'], 'home', 'home') or {}, g(c['sc'], 'away', 'away') or {}
    if all(fl(x.get(k)) is not None for x in (hv, av) for k in ('scored_avg', 'conceded_avg')):
        n = min(hv.get('matches') or 0, av.get('matches') or 0)
        if n >= 3:
            models.append(Model('venue-split model', (hv['scored_avg'] + av['conceded_avg']) / 2,
                                (av['scored_avg'] + hv['conceded_avg']) / 2, s1, 0.8, n))
    c['models'] = models
    league = e.get('league') or ''
    names = f"{e.get('home', '')} {e.get('away', '')}"
    c['volatile'] = bool(VOLATILE_RX.search(league) or VOLATILE_RX.search(names))
    c['women'] = bool(WOMEN_RX.search(league) or WOMEN_RX.search(names))
    # data tier: A = xG + rows + season O/U + H2H; B = rows + one of the others; C = thin
    have = sum([bool(models), bool(rows['home'] and rows['away']), bool(c['ou']), bool(h2)])
    c['tier'] = 'A' if have >= 4 else 'B' if have >= 2 else 'C'
    return c


# =====================================================================  generic predicate sources
def row_sources(c, pred, needs_half, label):
    """frequency of a settle-predicate over recent rows (home team, away team flipped) and H2H.
    Push outcomes are removed from the denominator (conditional hit rate)."""
    out = []
    e = c['e']
    for nm, rows, w in ((f"{e['home']} last games", c['rows_home'], 1.0), (f"{e['away']} last games", c['rows_away'], 1.0), ('H2H', c['h2h'], 0.6)):
        k = n = 0
        for H, A, h1, a1 in rows:
            if needs_half and (h1 is None or a1 is None):
                continue
            r = pred(H, A, h1, a1)
            if r == 'P':
                continue
            n += 1
            k += r == 'W'
        if n:
            out.append({'name': f'{nm}{label}', 'p': k / n, 'n': n, 'w': w, 'kind': 'freq', 'k': k})
    return out


def model_sources(c, pred, needs_half):
    out, pushes = [], []
    for m in c['models']:
        w, pu = m.prob(pred, needs_half)
        denom = 1 - pu
        if denom <= 1e-9:
            continue
        out.append({'name': m.name, 'p': w / denom, 'n': m.n, 'w': m.w, 'kind': 'model'})
        pushes.append(pu)
    return out, (sum(pushes) / len(pushes) if pushes else 0.0)


def flip(x, name):
    """complement of a binary source (Over -> Under etc.), keeping the hit count consistent."""
    y = dict(x, p=1 - x['p'], name=name)
    if 'k' in y:
        y['k'] = y['n'] - y['k']
    return y


def S(name, p, n, w=1.0, kind='freq'):
    return {'name': name, 'p': p, 'n': n, 'w': w, 'kind': kind}


# ---- market-specific season/rate sources (all binary, oriented so p = P(selection wins))
OU_KEY = {0.5: '05', 1.5: '15', 2.5: '25', 3.5: '35', 4.5: '45', 5.5: '55'}


def ou_extra(c, L, over=True):
    out, key = [], OU_KEY.get(L)
    if key:
        for sd in ('home', 'away'):
            for scope in ('total', 'venue'):
                v, n = g(c['ou'], sd, scope, f'over{key}_pct'), g(c['ou'], sd, scope, 'played')
                if v is not None and n:
                    out.append(S(f'{sd} {scope} O{L}', v, n))
        lv = g(c['lg'], 'over', str(L))
        if lv is not None and c['lg'].get('matches'):
            out.append(S('league O-rate', lv, c['lg']['matches'], 0.6))
    return out if over else [flip(x, x['name'].replace(' O', ' U')) for x in out]


def btts_extra(c, yes=True):
    out, sc = [], c['sc']
    for sd in ('home', 'away'):
        for scope in ('total', sd):
            v, n = g(sc, sd, scope, 'btts_rate'), g(sc, sd, scope, 'matches')
            if v is not None and n:
                out.append(S(f'{sd} {"season" if scope == "total" else "venue"} BTTS', v, n))
    if g(c['lg'], 'btts_rate') is not None and c['lg'].get('btts_matches'):
        out.append(S('league BTTS', c['lg']['btts_rate'], c['lg']['btts_matches'], 0.6))
    fh, fa = g(sc, 'home', 'total', 'failed_to_score_rate'), g(sc, 'away', 'total', 'failed_to_score_rate')
    ch, ca = g(sc, 'home', 'total', 'clean_sheet_rate'), g(sc, 'away', 'total', 'clean_sheet_rate')
    if None not in (fh, fa, ch, ca):
        n = min(g(sc, 'home', 'total', 'matches', default=0), g(sc, 'away', 'total', 'matches', default=0))
        out.append(S('score/concede pattern', (1 - (fh + ca) / 2) * (1 - (fa + ch) / 2), n))
    return out if yes else [flip(x, 'no-' + x['name']) for x in out]


def team_score_extra(c, side, scores=True):
    """P(side scores >=1): own failed-to-score and opponent clean-sheet rates."""
    opp = 'away' if side == 'home' else 'home'
    out = []
    f, n = g(c['sc'], side, 'total', 'failed_to_score_rate'), g(c['sc'], side, 'total', 'matches')
    if f is not None and n:
        out.append(S(f'{side} scores (season form)', 1 - f, n))
    cs, n = g(c['sc'], opp, 'total', 'clean_sheet_rate'), g(c['sc'], opp, 'total', 'matches')
    if cs is not None and n:
        out.append(S(f'{opp} concedes (season form)', 1 - cs, n))
    return out if scores else [flip(x, 'not ' + x['name']) for x in out]


def half_extra(c, half, L, over=True):
    out, key = [], OU_KEY.get(L)
    pre = 'ht_over' if half == 1 else 'sh_over'
    if key and L <= 2.5:
        for sd in ('home', 'away'):
            v, n = g(c['ou'], sd, f'{pre}{key}_pct'), g(c['ou'], sd, 'matches')
            if v is not None and n:
                out.append(S(f'{sd} {half}H O{L} rate', v, n))
    sc = c['sc']
    k, ck = ('goals_1h_avg', 'conceded_1h_avg') if half == 1 else ('goals_2h_avg', 'conceded_2h_avg')
    vals = [g(sc, 'home', 'total', k), g(sc, 'home', 'total', ck), g(sc, 'away', 'total', k), g(sc, 'away', 'total', ck)]
    if None not in vals:
        hg, hc, ag, ac = vals
        lam = (hg + ac) / 2 + (ag + hc) / 2
        n = min(g(sc, 'home', 'total', 'matches', default=0), g(sc, 'away', 'total', 'matches', default=0))
        out.append(S(f'{half}H goal averages', sum(v for i, v in enumerate(pois_pmf(lam)) if i > L), n, 0.9))
    lam = fl(c['lg'].get('goals_p1_avg' if half == 1 else 'goals_p2_avg'))
    if lam:
        out.append(S(f'league {half}H avg', sum(v for i, v in enumerate(pois_pmf(lam)) if i > L), c['lg'].get('matches') or 0, 0.5))
    return out if over else [flip(x, x['name'] + ' (under)') for x in out]


def half_team_extra(c, half, side, L, over=True):
    opp = 'away' if side == 'home' else 'home'
    sc, out = c['sc'], []
    k, ck = ('goals_1h_avg', 'conceded_1h_avg') if half == 1 else ('goals_2h_avg', 'conceded_2h_avg')
    og, oc = g(sc, side, 'total', k), g(sc, opp, 'total', ck)
    if og is not None and oc is not None:
        n = min(g(sc, side, 'total', 'matches', default=0), g(sc, opp, 'total', 'matches', default=0))
        out.append(S(f'{side} {half}H scoring avg', sum(v for i, v in enumerate(pois_pmf((og + oc) / 2)) if i > L), n))
    if half == 1 and L == 0.5:
        v, n = g(sc, side, 'total', 'scoring_1h_rate'), g(sc, side, 'total', 'matches')
        if v is not None and n:
            out.append(S(f'{side} scores-1H rate', v, n))
    return out if over else [flip(x, x['name'] + ' (under)') for x in out]


# =====================================================================  corners
def cnorm_over(mu, L, k=1.15):
    sd = max(1.5, k * math.sqrt(max(mu, 0.5)))
    return 1 - norm_cdf((L - mu) / sd)


def corner_mu(c):
    res, L, s = [], c['long'], c['s']
    if len(L['home']) >= 5 and len(L['away']) >= 5:
        hcf = sum(a for a, b in L['home']) / len(L['home']); hca = sum(b for a, b in L['home']) / len(L['home'])
        acf = sum(a for a, b in L['away']) / len(L['away']); aca = sum(b for a, b in L['away']) / len(L['away'])
        res.append(('long-run corner avgs', (hcf + aca) / 2, (acf + hca) / 2, min(len(L['home']), len(L['away'])), 1.0))
    rc, rca = s.get('recentCorners') or {}, s.get('recentCornersAgainst') or {}
    if all(fl(x) is not None for x in (rc.get('home'), rc.get('away'), rca.get('home'), rca.get('away'))):
        res.append(('L5 corner avgs', (rc['home'] + rca['away']) / 2, (rc['away'] + rca['home']) / 2, 5, 0.8))
    sp = s.get('specialsRecent') or {}
    if all(g(sp, sd, bk, 'corners') is not None for sd in ('home', 'away') for bk in ('for', 'against')):
        n = min(g(sp, 'home', 'n', default=0), g(sp, 'away', 'n', default=0))
        res.append(('specials corner avgs', (sp['home']['for']['corners'] + sp['away']['against']['corners']) / 2,
                    (sp['away']['for']['corners'] + sp['home']['against']['corners']) / 2, n, 0.8))
    return res


def freq_src(name, vals, pred, w=1.0, min_n=5):
    vals = [v for v in vals if v is not None]
    if len(vals) < min_n:
        return []
    k = sum(1 for v in vals if pred(v))
    return [{'name': name, 'p': k / len(vals), 'n': len(vals), 'w': w, 'kind': 'freq', 'k': k}]


def corners_total_sources(c, L, over=True):
    out = []
    for sd in ('home', 'away'):
        out += freq_src(f'{sd} games corners>{L}', [a + b for a, b in c['long'][sd]], lambda t: t > L)
    for nm, mh, ma, n, w in corner_mu(c):
        out.append(S(nm, cnorm_over(mh + ma, L), n, w, 'model'))
    lc = fl(c['lg'].get('corners_avg'))
    if lc:
        out.append(S('league corner avg', cnorm_over(lc, L), c['lg'].get('matches') or 0, 0.5, 'model'))
    return out if over else [flip(x, x['name'].replace('>', '<=') + ('' if '>' in x['name'] else ' (under)')) for x in out]


def corners_team_sources(c, side, L, over=True):
    opp = 'away' if side == 'home' else 'home'
    out = freq_src(f'{side} corners won>{L}', [a for a, b in c['long'][side]], lambda t: t > L)
    out += freq_src(f'{opp} corners conceded>{L}', [b for a, b in c['long'][opp]], lambda t: t > L)
    for nm, mh, ma, n, w in corner_mu(c):
        out.append(S(nm, cnorm_over(mh if side == 'home' else ma, L, 1.25), n, w, 'model'))
    return out if over else [flip(x, x['name'].replace('>', '<=') + ('' if '>' in x['name'] else ' (under)')) for x in out]


def corner_hcp_sources(c, side, h):
    opp = 'away' if side == 'home' else 'home'
    out = freq_src(f'{side} corner margin{h:+g}', [a - b for a, b in c['long'][side]], lambda t: t + h > 0)
    out += freq_src(f'{opp} corner margin reversed{h:+g}', [b - a for a, b in c['long'][opp]], lambda t: t + h > 0)
    for nm, mh, ma, n, w in corner_mu(c):
        mu = (mh - ma) if side == 'home' else (ma - mh)
        sd = max(2.0, 1.2 * math.sqrt(max(mh + ma, 1)))
        out.append(S(nm, 1 - norm_cdf(-(mu + h) / sd), n, w, 'model'))
    return out


# =====================================================================  combination
def combine(p_mkt, sources):
    srcs = []
    for s in sources:
        if s.get('p') is None or not s.get('n'):
            continue
        p = s['p']
        if s['kind'] == 'freq':       # shrink small samples toward the market
            p = (p * s['n'] + CFG['shrink_k'] * p_mkt) / (s['n'] + CFG['shrink_k'])
        srcs.append(dict(s, p=min(max(p, 0.001), 0.999), raw=s['p']))
    if not srcs:
        return None
    ws = [s['w'] * rel(s['n']) for s in srcs]
    W = sum(ws)
    p_stats = sum(w * s['p'] for w, s in zip(ws, srcs)) / W
    A = CFG['A_market']
    p_comb = (A * p_mkt + W * p_stats) / (A + W)
    allp = [(A, p_mkt)] + [(w, s['p']) for w, s in zip(ws, srcs)]
    mu = sum(w * p for w, p in allp) / sum(w for w, _ in allp)
    sd = math.sqrt(sum(w * (p - mu) ** 2 for w, p in allp) / sum(w for w, _ in allp))
    return {'p_comb': p_comb, 'p_stats': p_stats, 'p_mkt': p_mkt, 'sd': sd, 'n_src': len(srcs), 'W': W, 'srcs': srcs}


# =====================================================================  market catalogue
def mk_index(e):
    idx = collections.defaultdict(dict)
    for m in g(e, 'odds', 'allMarkets', default=[]) or []:
        idx[m['id']][m.get('specifier')] = m
    return idx


def spec_val(sp, key):
    if not sp:
        return None
    for part in sp.split('|'):
        if part.startswith(key + '='):
            return fl(part.split('=', 1)[1])
    return None


def outcomes(m):
    return [(o['desc'], fl(o['odds'])) for o in m.get('outcomes') or [] if fl(o.get('odds')) and fl(o['odds']) > 1.0]


def W_(b):
    return 'W' if b else 'L'


def ou_pred(L, over):
    def f(H, A, h1, a1):
        t = H + A
        if is_whole(L) and t == L: return 'P'
        return W_(t > L if over else t < L)
    return f


def ah_pred(side, h):   # side gets +h
    def f(H, A, h1, a1):
        m = (H - A) if side == 'home' else (A - H)
        v = m + h
        return 'P' if abs(v) < 1e-9 else W_(v > 0)
    return f


def res_parse(tok):
    """'Home' 'Draw' 'Away' 'Home or Draw' 'Home/Away' ... -> set of outcomes {'1','X','2'}"""
    t = tok.lower()
    s = set()
    if 'home' in t: s.add('1')
    if 'draw' in t: s.add('X')
    if 'away' in t: s.add('2')
    return s


def res_of(H, A):
    return '1' if H > A else '2' if A > H else 'X'


def build_selections(c):
    """Yield dicts: fam, key, label, odds, pred, needs_half, group (market instance id), push(bool),
    extra (list of binary sources) - for every priceable outcome in the snapshot."""
    e = c['e']; H, A = e['home'], e['away']
    mk = mk_index(e)
    sels = []

    def add(fam, key, label, odds, pred, needs_half, group, extra=None, push=False, synthetic=False):
        if odds and odds > 1.0:
            sels.append(dict(fam=fam, key=key, label=label, odds=odds, pred=pred, needs_half=needs_half,
                             group=group, extra=extra or [], push=push, synthetic=synthetic))

    # 1X2 (id 1) / Double chance (id 10) / DNB (id 11) / No Bet (12,13)
    for mid, fam in (('1', '1X2'), ('10', 'Double Chance')):
        for sp, m in mk.get(mid, {}).items():
            for desc, o in outcomes(m):
                want = res_parse(desc)
                if not want: continue
                lab = {'1': H, 'X': 'Draw', '2': A}
                name = ' or '.join(lab[x] for x in ('1', 'X', '2') if x in want)
                code = ''.join(x for x in ('1', 'X', '2') if x in want)
                add(fam, f'{mid}|{code}', f'{name} ({code})' if fam == 'Double Chance' else f'{name} to win',
                    o, (lambda w: lambda H_, A_, a, b: W_(res_of(H_, A_) in w))(want), False, mid)
    if not mk.get('10') and mk.get('1'):
        oc = dict(outcomes(next(iter(mk['1'].values()))))
        if all(k in oc for k in ('Home', 'Draw', 'Away')):
            inv = {k: 1 / v for k, v in oc.items()}; ov = sum(inv.values())
            for code, pair, nm in (('1X', ('Home', 'Draw'), f'{H} or Draw'), ('12', ('Home', 'Away'), f'{H} or {A}'), ('X2', ('Draw', 'Away'), f'Draw or {A}')):
                fair = 1 / ((inv[pair[0]] + inv[pair[1]]) / ov)
                want = set(code)
                add('Double Chance', f'10|{code}', f'{nm} ({code}) [derived from 1X2]', round(fair, 2),
                    (lambda w: lambda H_, A_, a, b: W_(res_of(H_, A_) in w))(want), False, '10syn', synthetic=True)
    for sp, m in mk.get('11', {}).items():
        for desc, o in outcomes(m):
            side = 'home' if desc.lower().startswith('home') else 'away'
            add('DNB / No Bet', f'11|{side}', f'{H if side == "home" else A} Draw No Bet', o, ah_pred(side, 0), False, '11', push=True)
    for mid, voidres in (('12', '1'), ('13', '2')):
        for sp, m in mk.get(mid, {}).items():
            for desc, o in outcomes(m):
                tgt = res_parse(desc)
                def f(H_, A_, a, b, tgt=tgt, voidres=voidres):
                    r = res_of(H_, A_)
                    return 'P' if r == voidres else W_(r in tgt)
                add('DNB / No Bet', f'{mid}|{desc}', f'{"Home" if mid == "12" else "Away"} No Bet: {desc}', o, f, False, mid, push=True)

    # Asian handicap (id 16), all lines incl. whole (push) - quarter lines are skipped by design
    for sp, m in mk.get('16', {}).items():
        h = spec_val(sp, 'hcp')
        if h is None or is_quarter(h): continue
        oc = outcomes(m)
        if len(oc) != 2: continue
        add('Asian Handicap', f'16|home|{h:g}', f'{H} {h:+g}', oc[0][1], ah_pred('home', h), False, f'16|{sp}', push=is_whole(h))
        ha = -h if h else 0.0
        add('Asian Handicap', f'16|away|{ha:g}', f'{A} {ha:+g}', oc[1][1], ah_pred('away', ha), False, f'16|{sp}', push=is_whole(h))

    # Totals (id 18) incl. whole lines (push)
    for sp, m in mk.get('18', {}).items():
        L = spec_val(sp, 'total')
        if L is None or is_quarter(L): continue
        for desc, o in outcomes(m):
            over = desc.lower().startswith('over')
            add('Goals O/U', f'18|{"O" if over else "U"}|{L:g}', f'{"Over" if over else "Under"} {L:g} Goals', o, ou_pred(L, over), False,
                f'18|{sp}', extra=ou_extra(c, L, over) if is_half(L) else [], push=is_whole(L))

    # Team totals (19 home, 20 away)
    for mid, side in (('19', 'home'), ('20', 'away')):
        nm = H if side == 'home' else A
        for sp, m in mk.get(mid, {}).items():
            L = spec_val(sp, 'total')
            if L is None or not is_half(L): continue
            for desc, o in outcomes(m):
                over = desc.lower().startswith('over')
                def f(H_, A_, a, b, L=L, over=over, side=side):
                    t = H_ if side == 'home' else A_
                    return W_(t > L if over else t < L)
                ex = team_score_extra(c, side, over) if L == 0.5 else []
                add('Team Goals', f'{mid}|{"O" if over else "U"}|{L:g}', f'{nm} {"Over" if over else "Under"} {L:g} Goals', o, f, False, f'{mid}|{sp}', ex)

    # BTTS (29), clean sheet (31/32), win to nil (33/34)
    for sp, m in mk.get('29', {}).items():
        for desc, o in outcomes(m):
            yes = desc.lower() == 'yes'
            add('BTTS', f'29|{desc}', f'BTTS - {desc}', o, (lambda y: lambda H_, A_, a, b: W_((H_ > 0 and A_ > 0) == y))(yes), False, '29', btts_extra(c, yes))
    for mid, side in (('31', 'home'), ('32', 'away')):
        for sp, m in mk.get(mid, {}).items():
            for desc, o in outcomes(m):
                yes = desc.lower() == 'yes'
                def f(H_, A_, a, b, side=side, yes=yes):
                    conc = A_ if side == 'home' else H_
                    return W_((conc == 0) == yes)
                opp = 'away' if side == 'home' else 'home'
                add('Clean Sheet / Win to Nil', f'{mid}|{desc}', f'{H if side == "home" else A} clean sheet - {desc}', o, f, False, mid,
                    team_score_extra(c, opp, not yes))
    for mid, side in (('33', 'home'), ('34', 'away')):
        for sp, m in mk.get(mid, {}).items():
            for desc, o in outcomes(m):
                yes = desc.lower() == 'yes'
                def f(H_, A_, a, b, side=side, yes=yes):
                    win = (H_ > A_ and A_ == 0) if side == 'home' else (A_ > H_ and H_ == 0)
                    return W_(win == yes)
                add('Clean Sheet / Win to Nil', f'{mid}|{desc}', f'{H if side == "home" else A} win to nil - {desc}', o, f, False, mid)

    # Halves: WEH (50/51), win both halves (48/49), score in both halves (56/57)
    for mid, side, kind in (('50', 'home', 'either'), ('51', 'away', 'either'), ('48', 'home', 'both'), ('49', 'away', 'both'),
                            ('56', 'home', 'score_both'), ('57', 'away', 'score_both')):
        nm = H if side == 'home' else A
        for sp, m in mk.get(mid, {}).items():
            for desc, o in outcomes(m):
                yes = desc.lower() == 'yes'
                def f(H_, A_, h1, a1, side=side, kind=kind, yes=yes):
                    h2, a2 = H_ - h1, A_ - a1
                    if side == 'away': h1, a1, h2, a2 = a1, h1, a2, h2
                    if kind == 'either': v = h1 > a1 or h2 > a2
                    elif kind == 'both': v = h1 > a1 and h2 > a2
                    else: v = h1 > 0 and h2 > 0
                    return W_(v == yes)
                fam = 'Win Either Half' if kind == 'either' else 'Halves Specials'
                lab = {'either': 'to Win Either Half', 'both': 'to Win Both Halves', 'score_both': 'to Score in Both Halves'}[kind]
                add(fam, f'{mid}|{desc}', f'{nm} {lab} - {desc}', o, f, True, mid)
    # fallback WEH from structured odds when allMarkets lacks it
    weh = g(e, 'odds', 'half', 'win_either_half') or {}
    if not mk.get('50') and not mk.get('51'):
        for side in ('home', 'away'):
            y = fl(g(weh, side, 'yes'))
            if y:
                def f(H_, A_, h1, a1, side=side):
                    h2, a2 = H_ - h1, A_ - a1
                    if side == 'away': h1, a1, h2, a2 = a1, h1, a2, h2
                    return W_(h1 > a1 or h2 > a2)
                add('Win Either Half', f'{"50" if side == "home" else "51"}|Yes', f'{H if side == "home" else A} to Win Either Half - Yes', y, f, True, f'weh{side}')

    # Both halves over/under X.5 (58/59)
    for mid, kind in (('58', 'over'), ('59', 'under')):
        for sp, m in mk.get(mid, {}).items():
            L = spec_val(sp, 'total')
            if L is None: continue
            for desc, o in outcomes(m):
                yes = desc.lower() == 'yes'
                def f(H_, A_, h1, a1, L=L, kind=kind, yes=yes):
                    t1, t2 = h1 + a1, (H_ - h1) + (A_ - a1)
                    v = (t1 > L and t2 > L) if kind == 'over' else (t1 < L and t2 < L)
                    return W_(v == yes)
                add('Halves Specials', f'{mid}|{L:g}|{desc}', f'Both Halves {kind.title()} {L:g} - {desc}', o, f, True, f'{mid}|{sp}')

    # 1H / 2H totals (68 / 90) and team half totals (69,70 / 91,92)
    for mid, half in (('68', 1), ('90', 2)):
        for sp, m in mk.get(mid, {}).items():
            L = spec_val(sp, 'total')
            if L is None or is_quarter(L): continue
            for desc, o in outcomes(m):
                over = desc.lower().startswith('over')
                def f(H_, A_, h1, a1, L=L, over=over, half=half):
                    t = h1 + a1 if half == 1 else (H_ - h1) + (A_ - a1)
                    if is_whole(L) and t == L: return 'P'
                    return W_(t > L if over else t < L)
                tag = '1st Half' if half == 1 else '2nd Half'
                add('FH/SH Goals', f'{mid}|{"O" if over else "U"}|{L:g}', f'{tag} {"Over" if over else "Under"} {L:g}', o, f, True, f'{mid}|{sp}',
                    half_extra(c, half, L, over) if is_half(L) else [], push=is_whole(L))
    for mid, half, side in (('69', 1, 'home'), ('70', 1, 'away'), ('91', 2, 'home'), ('92', 2, 'away')):
        nm = H if side == 'home' else A
        for sp, m in mk.get(mid, {}).items():
            L = spec_val(sp, 'total')
            if L is None or not is_half(L): continue
            for desc, o in outcomes(m):
                over = desc.lower().startswith('over')
                def f(H_, A_, h1, a1, L=L, over=over, half=half, side=side):
                    if half == 1: t = h1 if side == 'home' else a1
                    else: t = (H_ - h1) if side == 'home' else (A_ - a1)
                    return W_(t > L if over else t < L)
                add('FH/SH Team Goals', f'{mid}|{"O" if over else "U"}|{L:g}', f'{nm} {half}H {"Over" if over else "Under"} {L:g}', o, f, True,
                    f'{mid}|{sp}', half_team_extra(c, half, side, L, over))

    # half BTTS (75 / 95), half DC (63 / 85), half 1X2 (60 / 83), highest scoring half (52)
    for mid, half in (('75', 1), ('95', 2)):
        for sp, m in mk.get(mid, {}).items():
            for desc, o in outcomes(m):
                yes = desc.lower() == 'yes'
                def f(H_, A_, h1, a1, half=half, yes=yes):
                    x, y = (h1, a1) if half == 1 else (H_ - h1, A_ - a1)
                    return W_((x > 0 and y > 0) == yes)
                add('FH/SH Result & BTTS', f'{mid}|{desc}', f'{half}H BTTS - {desc}', o, f, True, mid)
    for mid, half, fam in (('63', 1, 'FH/SH Result & BTTS'), ('85', 2, 'FH/SH Result & BTTS'), ('60', 1, 'FH/SH Result & BTTS'), ('83', 2, 'FH/SH Result & BTTS')):
        for sp, m in mk.get(mid, {}).items():
            for desc, o in outcomes(m):
                want = res_parse(desc)
                if not want: continue
                def f(H_, A_, h1, a1, half=half, want=want):
                    x, y = (h1, a1) if half == 1 else (H_ - h1, A_ - a1)
                    return W_(res_of(x, y) in want)
                code = ''.join(x for x in ('1', 'X', '2') if x in want)
                add(fam, f'{mid}|{code}', f'{half}H {"Double Chance" if mid in ("63", "85") else "1X2"} {code}', o, f, True, mid)
    for sp, m in mk.get('52', {}).items():
        for desc, o in outcomes(m):
            d = desc.lower()
            def f(H_, A_, h1, a1, d=d):
                t1, t2 = h1 + a1, (H_ - h1) + (A_ - a1)
                return W_((t1 > t2) if d.startswith('1st') else (t2 > t1) if d.startswith('2nd') else (t1 == t2))
            add('Halves Specials', f'52|{desc}', f'Highest Scoring Half: {desc}', o, f, True, '52')

    # Result-or-goals combos: 854-859 (team/draw or over/under X.5), 860-862 (team/draw or GG)
    for mid, who, kind in (('854', '1', 'O'), ('855', '1', 'U'), ('856', 'X', 'O'), ('857', 'X', 'U'), ('858', '2', 'O'), ('859', '2', 'U')):
        for sp, m in mk.get(mid, {}).items():
            L = spec_val(sp, 'total')
            if L is None: continue
            for desc, o in outcomes(m):
                yes = desc.lower() == 'yes'
                def f(H_, A_, a, b, who=who, kind=kind, L=L, yes=yes):
                    t = H_ + A_
                    v = res_of(H_, A_) == who or (t > L if kind == 'O' else t < L)
                    return W_(v == yes)
                nm = {'1': H, 'X': 'Draw', '2': A}[who]
                add('Result/Goals Combos', f'{mid}|{L:g}|{desc}', f'{nm} or {"Over" if kind == "O" else "Under"} {L:g} - {desc}', o, f, False, f'{mid}|{sp}')
    for mid, who in (('860', '1'), ('861', 'X'), ('862', '2')):
        for sp, m in mk.get(mid, {}).items():
            for desc, o in outcomes(m):
                yes = desc.lower() == 'yes'
                def f(H_, A_, a, b, who=who, yes=yes):
                    return W_((res_of(H_, A_) == who or (H_ > 0 and A_ > 0)) == yes)
                nm = {'1': H, 'X': 'Draw', '2': A}[who]
                add('Result/Goals Combos', f'{mid}|{desc}', f'{nm} or GG - {desc}', o, f, False, mid)

    # AND-combos: 1X2&GG (35), O/U&GG (36), 1X2&O/U (37), DC&GG (546), DC&Total (547)
    for mid in ('35', '36', '37', '546', '547'):
        for sp, m in mk.get(mid, {}).items():
            L = spec_val(sp, 'total')
            for desc, o in outcomes(m):
                parts = [p.strip() for p in desc.split('&')]
                if len(parts) != 2: continue
                left, right = parts[0].lower(), parts[1].lower()
                def f(H_, A_, a, b, left=left, right=right, L=L, mid=mid):
                    def cond(tok):
                        if tok.startswith('over') or tok.startswith('under'):
                            LL = fl(tok.split()[1]) if len(tok.split()) > 1 else L
                            return (H_ + A_ > LL) if tok.startswith('over') else (H_ + A_ < LL)
                        if tok in ('yes', 'gg'): return H_ > 0 and A_ > 0
                        if tok in ('no', 'ng'): return not (H_ > 0 and A_ > 0)
                        return res_of(H_, A_) in res_parse(tok.replace('/', ' or '))
                    return W_(cond(left) and cond(right))
                add('Result/Goals Combos', f'{mid}|{desc}', f'{desc}', o, f, False, f'{mid}|{sp}')

    # Excluded goals FT (450004) / 1H (810002), Multigoals (548)
    for mid, half in (('450004', 0), ('810002', 1)):
        for sp, m in mk.get(mid, {}).items():
            for desc, o in outcomes(m):
                plus = desc.endswith('+')
                x = int(desc.rstrip('+'))
                def f(H_, A_, h1, a1, x=x, plus=plus, half=half):
                    t = (h1 + a1) if half else (H_ + A_)
                    hit = t >= x if plus else t == x
                    return W_(not hit)
                add('Excluded Goals', f'{mid}|{desc}', f'{"1H " if half else ""}Total goals NOT {desc}', o, f, bool(half), mid)
    for sp, m in mk.get('548', {}).items():
        for desc, o in outcomes(m):
            d = desc.lower()
            if d == 'no goal': lo, hi = 0, 0
            elif d.endswith('+'): lo, hi = int(d[:-1]), 99
            elif '-' in d: lo, hi = map(int, d.split('-'))
            else: continue
            add('Multigoals', f'548|{desc}', f'Multigoals {desc}', o, (lambda lo, hi: lambda H_, A_, a, b: W_(lo <= H_ + A_ <= hi))(lo, hi), False, '548')
    return sels


def corner_selections(c):
    e = c['e']; H, A = e['home'], e['away']; mk = mk_index(e); out = []
    if not (c['long']['home'] and c['long']['away']):
        return out
    for sp, m in mk.get('166', {}).items():
        L = spec_val(sp, 'total'); oc = outcomes(m)
        if L is None or not is_half(L) or len(oc) != 2: continue
        out.append(dict(fam='Corners Total', key=f'166|O|{L:g}', label=f'Corners Over {L:g}', odds=oc[0][1], two=oc, idx=0, src=corners_total_sources(c, L, True)))
        out.append(dict(fam='Corners Total', key=f'166|U|{L:g}', label=f'Corners Under {L:g}', odds=oc[1][1], two=oc, idx=1, src=corners_total_sources(c, L, False)))
    for mid, side in (('900300', 'home'), ('900301', 'away')):
        nm = H if side == 'home' else A
        for sp, m in mk.get(mid, {}).items():
            L = spec_val(sp, 'total'); oc = outcomes(m)
            if L is None or not is_half(L) or len(oc) != 2: continue
            out.append(dict(fam='Team Corners', key=f'{mid}|O|{L:g}', label=f'{nm} Corners Over {L:g}', odds=oc[0][1], two=oc, idx=0, src=corners_team_sources(c, side, L, True)))
            out.append(dict(fam='Team Corners', key=f'{mid}|U|{L:g}', label=f'{nm} Corners Under {L:g}', odds=oc[1][1], two=oc, idx=1, src=corners_team_sources(c, side, L, False)))
    for sp, m in mk.get('165', {}).items():
        h = spec_val(sp, 'hcp'); oc = outcomes(m)
        if h is None or not is_half(h) or len(oc) != 2: continue
        out.append(dict(fam='Corner Handicap', key=f'165|home|{h:g}', label=f'{H} corners {h:+g}', odds=oc[0][1], two=oc, idx=0, src=corner_hcp_sources(c, 'home', h)))
        ha = -h if h else 0.0
        out.append(dict(fam='Corner Handicap', key=f'165|away|{ha:g}', label=f'{A} corners {ha:+g}', odds=oc[1][1], two=oc, idx=1, src=corner_hcp_sources(c, 'away', ha)))
    return out


# =====================================================================  pricing
def price_fixture(c, min_odds=1.0, max_odds=99.0):
    e = c['e']
    res = []
    if not e.get('stats'):
        return res
    sels = build_selections(c)
    # model probabilities (conditional win, push) per selection; also needed for de-vig coverage
    for s in sels:
        msrc, push = model_sources(c, s['pred'], s['needs_half'])
        s['msrc'], s['push_model'] = msrc, push
        s['p_model_uncond'] = (sum(x['p'] for x in msrc) / len(msrc)) * (1 - push) if msrc else None
    groups = collections.defaultdict(list)
    for s in sels:
        groups[s['group']].append(s)
    for grp, ss in groups.items():
        inv = [1 / s['odds'] for s in ss]
        if ss[0].get('synthetic'):
            for s in ss:
                s['p_mkt'] = min(0.995, 1 / s['odds'])
            continue
        if any(s['push'] for s in ss) and len(ss) == 2:
            # push market: de-vig the two prices -> conditional (no-push) probability
            tot = sum(inv)
            for s, i in zip(ss, inv):
                s['p_mkt'] = i / tot
        else:
            mp = [s['p_model_uncond'] for s in ss]
            if len(ss) == 2 and all(x is not None for x in mp) and abs(sum(mp) - 1) < 0.05:
                cover = 1.0
            elif all(x is not None for x in mp):
                cover = max(0.5, sum(mp))          # coverage of overlapping markets (DC=2, excluded K-1 ...)
            else:
                cover = 1.0
            tot = sum(inv)
            for s, i in zip(ss, inv):
                s['p_mkt'] = min(0.995, i * cover / tot)
    for s in sels:
        if not (min_odds <= s['odds'] <= max_odds):
            continue
        rs = row_sources(c, s['pred'], s['needs_half'], '')
        r = combine(s['p_mkt'], rs + s['msrc'] + s['extra'])
        if not r: continue
        push = s['push_model'] if s['push'] else 0.0
        r.update(fam=s['fam'], key=s['key'], selection=s['label'], odds=s['odds'], push=push, synthetic=s['synthetic'])
        r['p_win'] = r['p_comb'] * (1 - push)
        r['ev'] = r['p_win'] * s['odds'] + push - 1
        res.append(r)
    for s in corner_selections(c):
        if not (min_odds <= s['odds'] <= max_odds):
            continue
        a, b = s['two']
        pm = (1 / a[1]) / (1 / a[1] + 1 / b[1])
        pm = pm if s['idx'] == 0 else 1 - pm
        r = combine(pm, s['src'])
        if not r: continue
        r.update(fam=s['fam'], key=s['key'], selection=s['label'], odds=s['odds'], push=0.0, p_win=r['p_comb'])
        r['ev'] = r['p_comb'] * s['odds'] - 1
        res.append(r)
    for r in res:
        r.update(eventId=e.get('eventId'), home=e['home'], away=e['away'], league=e.get('league'), ko=e['kickoff_utc'],
                 tier=c['tier'], volatile=c['volatile'], women=c['women'])
    return res


# =====================================================================  gates & scoring
TRIVIAL = [
    (lambda r: r['fam'] == 'Goals O/U' and r['key'].startswith('18|U|') and float(r['key'].split('|')[2]) >= 4.5),
    (lambda r: r['fam'] == 'Team Goals' and '|U|' in r['key'] and float(r['key'].split('|')[2]) >= 2.5),
    (lambda r: r['fam'] == 'FH/SH Goals' and '|U|' in r['key'] and float(r['key'].split('|')[2]) >= 2.5),
    (lambda r: r['fam'] == 'Asian Handicap' and abs(float(r['key'].split('|')[2])) > 1.5),
    (lambda r: r['fam'] == 'Multigoals'),                      # overlapping wide ranges - kept for adjudication only
    (lambda r: r['fam'] == 'Excluded Goals' and r['key'].startswith('450004')),
]


def passes(r, min_odds, max_odds, relaxed=False):
    if r.get('synthetic'): return False                       # no bettable price in the feed
    if not (min_odds <= r['odds'] <= max_odds): return False
    if relaxed:                                               # used for MODIFY suggestions within the same family
        return r['n_src'] >= CFG['min_src'] and r['W'] >= CFG['min_W'] and r['p_stats'] >= r['p_mkt'] and not any(t(r) for t in TRIVIAL)
    if r['n_src'] < CFG['min_src'] or r['W'] < CFG['min_W']: return False
    if r['p_stats'] < r['p_mkt'] + CFG['min_gap']: return False
    if r.get('push', 0) > 0 and r['ev'] < -0.02: return False
    if any(t(r) for t in TRIVIAL): return False
    return True


def score(r, mode):
    pen = CFG['sd_pen_acca'] if mode == 'acca' else CFG['sd_pen_cand']
    bon = CFG['gap_bonus_acca'] if mode == 'acca' else CFG['gap_bonus_cand']
    base = r['p_win'] / (1 - r['push']) if r.get('push') else r['p_comb']
    return base - pen * r['sd'] + bon * (r['p_stats'] - r['p_mkt']) - (0.03 if r['tier'] == 'C' else 0)


def select(rows, mode, n, include_volatile=False):
    pool = []
    for r in rows:
        if mode == 'acca' and r['volatile'] and not include_volatile: continue
        if mode == 'acca' and r.get('push'): continue          # keep acca legs clean win/lose
        r['score'] = score(r, mode)
        pool.append(r)
    pool.sort(key=lambda r: -r['score'])
    used, fam, out = set(), collections.Counter(), []
    if mode == 'candidates':
        for f, q in CFG['quota'].items():
            for r in pool:
                if fam[f] >= q: break
                if r['fam'] != f or r['eventId'] in used: continue
                used.add(r['eventId']); fam[f] += 1; out.append(r)
        cap = CFG['cap_cand']
    else:
        cap = CFG['cap_acca']
    for r in pool:
        if len(out) >= n: break
        if r['eventId'] in used or fam[r['fam']] >= max(cap, CFG['quota'].get(r['fam'], 0)): continue
        used.add(r['eventId']); fam[r['fam']] += 1; out.append(r)
    out.sort(key=lambda r: -r['score'])
    return out[:n]


# =====================================================================  output
def evidence(r, k=3):
    srcs = sorted(r['srcs'], key=lambda s: -s['w'] * rel(s['n']))
    bits = []
    for s in srcs[:k]:
        if s['kind'] == 'freq' and 'k' in s:
            bits.append(f"{s['name'].strip()} {s['k']}/{s['n']}")
        else:
            bits.append(f"{s['name'].strip()} {round(s.get('raw', s['p']) * 100)}%")
    return '; '.join(bits)


def ko_local(ko, tz):
    t = parse_ts(ko) + dt.timedelta(hours=tz)
    return t.strftime('%a %H:%M')


def write_outputs(rows, outdir, stem, tz, extra_lines=None):
    os.makedirs(outdir, exist_ok=True)
    lines = list(extra_lines or [])
    for i, r in enumerate(rows, 1):
        push_txt = f" | refund {r['push'] * 100:.0f}%" if r.get('push') else ''
        flags = ''.join([' [low edge]' if r['ev'] < -0.05 else '', ' [youth/reserve]' if r['volatile'] else '', ' [women]' if r['women'] else '', f" [data {r['tier']}]" if r['tier'] != 'A' else ''])
        lines.append(f"{i}. {ko_local(r['ko'], tz)} | {r['home']} v {r['away']} ({r['league']}) | {r['selection']} @ {r['odds']:.2f} | "
                     f"hit {r['p_comb'] * 100:.0f}% (stats {r['p_stats'] * 100:.0f}% v odds {r['p_mkt'] * 100:.0f}%){push_txt} | EV {r['ev'] * 100:+.1f}% | "
                     f"{evidence(r)}{flags}")
    with open(os.path.join(outdir, stem + '.txt'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    with open(os.path.join(outdir, stem + '.csv'), 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['rank', 'ko_local', 'home', 'away', 'league', 'family', 'key', 'selection', 'odds', 'hit_pct', 'stats_pct', 'odds_implied_pct',
                    'refund_pct', 'ev_pct', 'n_sources', 'sd', 'tier', 'evidence'])
        for i, r in enumerate(rows, 1):
            w.writerow([i, ko_local(r['ko'], tz), r['home'], r['away'], r['league'], r['fam'], r['key'], r['selection'], r['odds'],
                        round(r['p_comb'] * 100, 1), round(r['p_stats'] * 100, 1), round(r['p_mkt'] * 100, 1), round(r.get('push', 0) * 100, 1),
                        round(r['ev'] * 100, 1), r['n_src'], round(r['sd'], 3), r['tier'], evidence(r, 4)])
    slim = [{k: v for k, v in r.items() if k != 'srcs'} | {'evidence': evidence(r, 5)} for r in rows]
    with open(os.path.join(outdir, stem + '.json'), 'w', encoding='utf-8') as f:
        json.dump(slim, f, indent=1)
    return lines


# =====================================================================  adjudication
def find_fixture(ctxs, home, away):
    keys = {(c['e']['home'], c['e']['away']): c for c in ctxs}
    if (home, away) in keys: return keys[(home, away)]
    best, bs = None, 0
    for (h, a), c in keys.items():
        sc = difflib.SequenceMatcher(None, (home + ' v ' + away).lower(), (h + ' v ' + a).lower()).ratio()
        if sc > bs: best, bs = c, sc
    return best if bs >= 0.6 else None


def adjudicate(ctxs, picks, now, min_odds, max_odds):
    """picks: list of {home, away, key, odds}. key = engine selection key (see `keys` mode)."""
    out = []
    for p in picks:
        c = find_fixture(ctxs, p['home'], p['away'])
        if not c:
            out.append(dict(p, verdict='REMOVE', reason='fixture not found in snapshot')); continue
        if parse_ts(c['e']['kickoff_utc']) <= now:
            out.append(dict(p, verdict='REMOVE', reason='already kicked off')); continue
        priced = price_fixture(c, 1.0, 99.0)
        me = next((r for r in priced if r['key'] == p['key']), None)
        if not me:
            out.append(dict(p, verdict='REVIEW', reason='market not priceable from snapshot - map the key with `keys` mode')); continue
        uo = float(p.get('odds') or me['odds'])
        p_win = me['p_comb'] * (1 - me['push'])
        ev = p_win * uo + me['push'] - 1
        gap = me['p_stats'] - me['p_mkt']
        for r in priced: r['score'] = score(r, 'candidates')
        alts = [r for r in priced if r['key'] != p['key'] and passes(r, min_odds, max_odds)]
        same = [r for r in priced if r['key'] != p['key'] and r['fam'] == me['fam'] and passes(r, min_odds, max_odds, relaxed=True)]
        best_same = max(same, key=lambda r: r['score']) if same else None
        best_any = max(alts, key=lambda r: r['score']) if alts else None
        me['score'] = score(me, 'candidates')
        thin = me['n_src'] < CFG['min_src'] or me['W'] < CFG['min_W']
        if gap >= 0 and ev >= -0.06 and me['p_comb'] >= 0.60 and not thin:
            verdict, alt = 'KEEP', None
        elif best_same and best_same['score'] > me['score'] + 0.04:
            verdict, alt = 'MODIFY', best_same
        elif gap < -0.03 or ev < -0.08:
            verdict, alt = 'REMOVE', best_any
        elif best_any and best_any['score'] > me['score'] + 0.06:
            verdict, alt = 'MODIFY', best_any
        else:
            verdict, alt = ('KEEP' if gap >= 0 else 'REMOVE'), None
        fair = (1 - me['push']) / p_win if p_win > 0 else None
        out.append(dict(p, verdict=verdict, hit=me['p_comb'], refund=me['push'], stats=me['p_stats'], implied=me['p_mkt'], ev=ev,
                        feed_odds=me['odds'], fair_odds=fair, evidence=evidence(me, 4),
                        alt=(f"{alt['selection']} @{alt['odds']:.2f} (hit {alt['p_comb'] * 100:.0f}%, stats {alt['p_stats'] * 100:.0f}% v odds {alt['p_mkt'] * 100:.0f}%; {evidence(alt, 2)})" if alt else None)))
    return out


# =====================================================================  main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['candidates', 'acca', 'adjudicate', 'keys'])
    ap.add_argument('snapshots', nargs='+')
    ap.add_argument('--out', default='sfpt_out')
    ap.add_argument('--n', type=int, default=40)
    ap.add_argument('--now')
    ap.add_argument('--buffer-min', type=float, default=10)
    ap.add_argument('--min-odds', type=float, default=1.25)
    ap.add_argument('--max-odds', type=float, default=3.0)
    ap.add_argument('--tz-offset', type=float, default=0)
    ap.add_argument('--picks')
    ap.add_argument('--fixture')
    ap.add_argument('--include-volatile', action='store_true')
    a = ap.parse_args()

    now = parse_ts(a.now) if a.now else dt.datetime.now(dt.timezone.utc)
    cutoff = now + dt.timedelta(minutes=a.buffer_min)
    events, meta = load_snapshots(a.snapshots)
    notes = []
    for path, scraped, n in meta:
        if scraped:
            age = (now - parse_ts(scraped)).total_seconds() / 3600
            notes.append(f'# snapshot {os.path.basename(path)} scraped {scraped} ({age:.1f}h old, {n} events)')
            if age > CFG['stale_hours']:
                notes.append(f'# WARNING odds are {age:.1f}h old - re-check live prices before staking')
    upcoming = [e for e in events if e.get('kickoff_utc') and parse_ts(e['kickoff_utc']) > cutoff]
    notes.append(f'# now {now:%Y-%m-%d %H:%M}Z | fixtures in snapshot {len(events)} | still to kick off (>{a.buffer_min:g} min) {len(upcoming)}')
    ctxs = [build_ctx(e) for e in (upcoming if a.mode != 'adjudicate' else events)]

    if a.mode == 'keys':
        c = find_fixture(ctxs, *[x.strip() for x in a.fixture.split(' v ')])
        if not c: sys.exit('fixture not found')
        for r in sorted(price_fixture(c), key=lambda r: (r['fam'], r['key'])):
            print(f"{r['key']:<28} {r['selection']:<45} @{r['odds']:<6} hit {r['p_comb'] * 100:5.1f}%  stats {r['p_stats'] * 100:5.1f}%  odds {r['p_mkt'] * 100:5.1f}%")
        return

    if a.mode == 'adjudicate':
        picks = json.load(open(a.picks, encoding="utf-8"))
        res = adjudicate(ctxs, picks, cutoff, a.min_odds, a.max_odds)
        os.makedirs(a.out, exist_ok=True)
        json.dump(res, open(os.path.join(a.out, 'adjudication.json'), 'w', encoding="utf-8"), indent=1, default=str)
        for r in res:
            line = f"{r['verdict']:<7} {r['home']} v {r['away']} | {r['key']} @{r.get('odds')}"
            if 'hit' in r:
                line += (f" | hit {r['hit'] * 100:.0f}% refund {r['refund'] * 100:.0f}% | stats {r['stats'] * 100:.0f}% v odds {r['implied'] * 100:.0f}% | "
                         f"EV {r['ev'] * 100:+.1f}% | fair {r['fair_odds']:.2f} | {r['evidence']}")
            if r.get('alt'): line += f" | ALT: {r['alt']}"
            if r.get('reason'): line += f" | {r['reason']}"
            print(line)
        return

    rows = []
    for c in ctxs:
        rows += [r for r in price_fixture(c, a.min_odds, a.max_odds) if passes(r, a.min_odds, a.max_odds)]
    picks = select(rows, a.mode, a.n, a.include_volatile)
    extra = notes[:]
    if a.mode == 'acca':
        cum_p = cum_o = 1.0
        for i, r in enumerate(picks, 1):
            cum_p *= r['p_comb']; cum_o *= r['odds']
            r['cum_p'], r['cum_odds'] = cum_p, cum_o
            if i in (5, 10, 15, 20, 30, 40) or i == len(picks):
                extra.append(f'# first {i} legs: P(all win) {cum_p * 100:.3f}% | combined odds {cum_o:,.1f}')
    lines = write_outputs(picks, a.out, a.mode, a.tz_offset, extra)
    print('\n'.join(lines))
    fam = collections.Counter(r['fam'] for r in picks)
    print(f'# families: {dict(fam)} | qualifying pool {len(rows)}')


if __name__ == '__main__':
    main()
