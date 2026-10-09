"""Independent analysis from the raw sidecar. Own signals, own model; market = veto only."""
import json, math, sys, re, unicodedata, collections
import numpy as np
from datetime import datetime, timezone, timedelta

SP = sys.argv[1]
EVS = json.load(open('.tmp/fixtures/sportybet_today.json', encoding='utf-8'))['events']
NOW = datetime.now(timezone.utc)
N = 11
ks = np.arange(N)
LGF = np.array([math.lgamma(k + 1) for k in ks])
TOT = np.add.outer(ks, ks)
DIF = np.subtract.outer(ks, ks)


def pois(l):
    l = max(l, 1e-6)
    return np.exp(-l + ks * math.log(l) - LGF)


def grid(lh, la, rho=-0.05):
    g = np.outer(pois(lh), pois(la))
    g[0, 0] *= 1 - lh * la * rho; g[0, 1] *= 1 + lh * rho; g[1, 0] *= 1 + la * rho; g[1, 1] *= 1 - rho
    return g / g.sum()


def f(x):
    try:
        return float(x)
    except Exception:
        return None


def norm(s):
    return re.sub(r'[^a-z0-9 ]', ' ', unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower())


def same_team(a, b):
    ta = {t for t in norm(a).split() if len(t) > 2 and t not in ('club', 'sport', 'fc', 'afc', 'united')}
    tb = {t for t in norm(b).split() if len(t) > 2 and t not in ('club', 'sport', 'fc', 'afc', 'united')}
    return bool(ta & tb)


# ---------- league scoring environment (goals per team per game), from season standings
lg = collections.defaultdict(list)
for e in EVS:
    st = (e['stats'] or {}).get('standings') or {}
    for s in ('home', 'away'):
        t = st.get(s) or {}
        if (t.get('played') or 0) >= 4:
            lg[e['league']].append((t['gf'] + t['ga']) / (2 * t['played']))
allmu = [v for vs in lg.values() for v in vs]
GMU = float(np.mean(allmu))
MU = {k: (np.mean(v) * len(v) + GMU * 4) / (len(v) + 4) for k, v in lg.items()}


def shrink(r, n, mu, k):
    return (r * n + mu * k) / (n + k)


def lam_mult(ah, dh, aa, da, mu, hfa=(1.0, 1.0)):
    return max(0.12, ah * da / mu * hfa[0]), max(0.12, aa * dh / mu * hfa[1])


# ---------- families -> (lh, la, weight, meta)
def fam_season(e, mu):
    st = (e['stats'] or {}).get('standings') or {}
    h, a = st.get('home') or {}, st.get('away') or {}
    nh, na = h.get('played') or 0, a.get('played') or 0
    if nh < 5 or na < 5:
        return None
    ah, dh = shrink(h['gf'] / nh, nh, mu, 4), shrink(h['ga'] / nh, nh, mu, 4)
    aa, da = shrink(a['gf'] / na, na, mu, 4), shrink(a['ga'] / na, na, mu, 4)
    lh, la = lam_mult(ah, dh, aa, da, mu, (1.08, 0.93))
    ou = (e['stats'] or {}).get('overunder') or {}
    rates = {}
    for L, k in ((1.5, 'over15_pct'), (2.5, 'over25_pct'), (3.5, 'over35_pct')):
        vs = [(ou.get(s) or {}).get(k) for s in ('home', 'away')]
        if all(v is not None for v in vs):
            rates[L] = sum(vs) / 2
    w = min(nh, na, 15) / 15
    return dict(lh=lh, la=la, w=w, rates=rates, n=min(nh, na),
                ppg=((h['points'] / nh) if h.get('points') is not None else None, (a['points'] / na) if a.get('points') is not None else None))


def fam_recent(e, mu):
    rm = (e['stats'] or {}).get('recentMatchDetails') or {}
    H, A = rm.get('home') or [], rm.get('away') or []
    if len(H) < 4 or len(A) < 4:
        return None

    def wavg(ms, side, key):
        ws = [2.0 if m.get('venue') == side else 1.0 for m in ms]
        return sum(m[key] * w for m, w in zip(ms, ws)) / sum(ws)

    ah, dh = shrink(wavg(H, 'home', 'gf'), len(H), mu, 3), shrink(wavg(H, 'home', 'ga'), len(H), mu, 3)
    aa, da = shrink(wavg(A, 'away', 'gf'), len(A), mu, 3), shrink(wavg(A, 'away', 'ga'), len(A), mu, 3)
    lh, la = lam_mult(ah, dh, aa, da, mu, (1.04, 0.965))
    return dict(lh=lh, la=la, w=0.7, n=min(len(H), len(A)))


def fam_xg(e, mu):
    x = e.get('xg') or {}
    h, a = x.get('home') or {}, x.get('away') or {}
    real = lambda t: t.get('src') and 'proxy' not in str(t['src']) and t.get('xgf') is not None and t.get('xga') is not None
    if not (real(h) and real(a)):
        return None
    lh, la = lam_mult(h['xgf'], h['xga'], a['xgf'], a['xga'], mu, (1.08, 0.93))
    return dict(lh=lh, la=la, w=0.8, n=8)


def fam_h2h(e, mu):
    h = (e['stats'] or {}).get('h2h') or {}
    gh = ga = n = 0
    for m in h.get('matches') or []:
        uts = m.get('uts')
        if not uts or (NOW.timestamp() - uts) > 6 * 365 * 86400:
            continue
        if same_team(m['home_team'], e['home']) and not same_team(m['home_team'], e['away']):
            gh += m['home_goals']; ga += m['away_goals']; n += 1
        elif same_team(m['away_team'], e['home']) and not same_team(m['away_team'], e['away']):
            gh += m['away_goals']; ga += m['home_goals']; n += 1
    if n < 3:
        return None
    lh = shrink(gh / n, n, mu * 1.08, 3)
    la = shrink(ga / n, n, mu * 0.93, 3)
    return dict(lh=lh, la=la, w=0.35 * min(n, 6) / 6, n=n)


def fam_table(e, season):
    """Results-only family: league points per game + last-5 form points (outcomes, not goals)."""
    if not season or None in season['ppg']:
        return None
    fm = (e['stats'] or {}).get('form') or {}
    fp = []
    for s in ('home', 'away'):
        t = fm.get(s) or {}
        fp.append(((t.get('w') or 0) * 3 + (t.get('d') or 0)) / 5 if t.get('last5') else None)
    sup = 0.55 * (season['ppg'][0] - season['ppg'][1]) + (0.35 * (fp[0] - fp[1]) if None not in fp else 0) + 0.25
    T = season['lh'] + season['la']
    lh, la = max(0.15, (T + sup) / 2), max(0.15, (T - sup) / 2)
    return dict(lh=lh, la=la, w=0.6, n=season['n'], results_only=True)


def fh_share(e):
    rm = (e['stats'] or {}).get('recentMatchDetails') or {}
    fh = ft = 0
    for s in ('home', 'away'):
        for m in rm.get(s) or []:
            if m.get('htGf') is not None and m.get('htGa') is not None:
                fh += m['htGf'] + m['htGa']; ft += m['gf'] + m['ga']
    return min(0.50, max(0.40, (0.44 * 25 + fh) / (25 + ft)))


# ---------- markets: (cat, side) -> event prob function(g, gF, gS) returning (win, push); goals flag; fair key
def p_side(g, side):
    return np.tril(g, -1).sum() if side == 'home' else np.triu(g, 1).sum()


MKTS = []
for L in (1.5, 2.0, 2.5, 3.0):
    ls = f'{L:g}'
    MKTS.append((('Over/Under', f'Over {ls}'), True,
                 (lambda L: lambda g, F, S: (g[TOT > L].sum(), g[TOT == L].sum() if L == int(L) else 0.0))(L),
                 ('Over/Under', f'total={ls}', f'Over {ls}', f'Under {ls}')))
MKTS += [
    (('Home Team Or Over', 'Home or Over 2.5'), True, lambda g, F, S: (p_side(g, 'home') + g[(TOT > 2.5) & (DIF <= 0)].sum(), 0), ('Home Team Or Over X.5', 'total=2.5', 'Yes', 'No')),
    (('Away Team Or Over', 'Away or Over 2.5'), True, lambda g, F, S: (p_side(g, 'away') + g[(TOT > 2.5) & (DIF >= 0)].sum(), 0), ('Away Team Or Over X.5', 'total=2.5', 'Yes', 'No')),
    (('Home To Win Either Half', 'Yes'), False, lambda g, F, S: (1 - (1 - p_side(F, 'home')) * (1 - p_side(S, 'home')), 0), ('Home To Win Either Half', '', 'Yes', 'No')),
    (('Away To Win Either Half', 'Yes'), False, lambda g, F, S: (1 - (1 - p_side(F, 'away')) * (1 - p_side(S, 'away')), 0), ('Away To Win Either Half', '', 'Yes', 'No')),
    (('Both Halves Under 1.5', 'No'), True, lambda g, F, S: (1 - F[TOT <= 1].sum() * S[TOT <= 1].sum(), 0), ('Both Halves Under X.5', 'total=1.5', 'No', 'Yes')),
    (('Draw No Bet', 'Home'), False, lambda g, F, S: (p_side(g, 'home'), np.trace(g)), ('Draw No Bet', '', 'Home', 'Away')),
    (('Draw No Bet', 'Away'), False, lambda g, F, S: (p_side(g, 'away'), np.trace(g)), ('Draw No Bet', '', 'Away', 'Home')),
    (('1X2', 'Home'), False, lambda g, F, S: (p_side(g, 'home'), 0), ('1X2', '', 'Home', None)),
    (('1X2', 'Draw'), False, lambda g, F, S: (np.trace(g), 0), ('1X2', '', 'Draw', None)),
    (('Double Chance', 'Home or Draw'), False, lambda g, F, S: (1 - p_side(g, 'away'), 0), ('Double Chance', '', 'Home or Draw', 'DC')),
    (('Double Chance', 'Draw or Away'), False, lambda g, F, S: (1 - p_side(g, 'home'), 0), ('Double Chance', '', 'Draw or Away', 'DC')),
    (('Double Chance', 'Home or Away'), False, lambda g, F, S: (1 - np.trace(g), 0), ('Double Chance', '', 'Home or Away', 'DC')),
    (('2nd Half - 1X2', 'Draw'), False, lambda g, F, S: (np.trace(S), 0), ('2nd Half - 1X2', '', 'Draw', None)),
    (('2nd Half - Double Chance', 'Home or Away'), False, lambda g, F, S: (1 - np.trace(S), 0), ('2nd Half - Double Chance', '', 'Home or Away', 'DC')),
]
AH = [(('Asian Handicap', 'Home (+1)'), 'home', 1.0), (('Asian Handicap', 'Away (+1)'), 'away', 1.0)]


def ah_wp(g, side, line):
    adj = (DIF + line) if side == 'home' else (-DIF + line)
    return g[adj > 1e-9].sum(), g[abs(adj) <= 1e-9].sum()


def fair_of(am, key):
    name, spec, sel, partner = key
    o = am.get((name, spec))
    if not o or not o.get(sel):
        return None, None
    if partner == 'DC' or partner is None:
        vals = [v for v in o.values() if v]
        if len(vals) < 3:
            return None, o[sel]
        inv = sum(1 / v for v in vals)
        return ((2 if partner == 'DC' else 1) * (1 / o[sel]) / inv), o[sel]
    if not o.get(partner):
        return None, o[sel]
    a, b = 1 / o[sel], 1 / o[partner]
    return a / (a + b), o[sel]


GOALRICH = ['eerste divisie', 'eliteserien', 'obos', 'ligue 2', 'bundesliga', 'eredivisie', 'challenge league', 'super league',
            'pro league', 'a league', 'mls', 'besta', 'singapore', 'malaysia', 'new zealand']
THIN = re.compile(r'women|\bw\b|u1[0-9]|u2[0-3]|reserve|youth|olympic', re.I)

# ---------- pass 1: families per fixture
PRE = []
census = collections.Counter()
for e in EVS:
    ko = datetime.fromisoformat(e['kickoff_utc'].replace('Z', '+00:00'))
    if ko <= NOW + timedelta(minutes=25):
        census['started_or_<25min'] += 1; continue
    mu = MU.get(e['league'], GMU)
    am = {(m['name'], str(m.get('specifier') or '')): {x['desc']: f(x['odds']) for x in m['outcomes']} for m in e['odds'].get('allMarkets') or []}
    se = fam_season(e, mu)
    fams = {'Season': se, 'Recent5': fam_recent(e, mu), 'xG(real)': fam_xg(e, mu), 'H2H': fam_h2h(e, mu)}
    fams['Table'] = fam_table(e, se)
    fams = {k: v for k, v in fams.items() if v}
    if 'Season' not in fams or 'Recent5' not in fams:
        census['insufficient_data(season<5 or recent<4)'] += 1; continue
    PRE.append((e, mu, am, fams))

# ---------- global calibration (3 slate-wide constants; no per-fixture anchoring)
def comb(fams, P, fn):
    num = den = 0
    for k, v in fams.items():
        g = grid(v['lh'] * P[2] * P[0], v['la'] * P[2] / P[0], P[1])
        num += fn(g) * v['w']; den += v['w']
    return num / den
tgt = []
for e, mu, am, fams in PRE:
    o = am.get(('1X2', '')) or {}; u = am.get(('Over/Under', 'total=2.5')) or {}
    if all(o.get(k) for k in ('Home', 'Draw', 'Away')) and u.get('Over 2.5') and u.get('Under 2.5'):
        inv = [1 / o['Home'], 1 / o['Draw'], 1 / o['Away']]; s = sum(inv)
        a, b = 1 / u['Over 2.5'], 1 / u['Under 2.5']
        tgt.append((fams, inv[0] / s, inv[1] / s, a / (a + b)))
mh = np.mean([x[1] for x in tgt]); md = np.mean([x[2] for x in tgt]); mo = np.mean([x[3] for x in tgt])
best = None
for H in (1.0, 1.04, 1.08, 1.12, 1.16, 1.2):
    for rho in (-0.05, -0.1, -0.15, -0.2):
        for S in (0.9, 0.95, 1.0, 1.05, 1.1):
            P = (H, rho, S)
            ph = np.mean([comb(x[0], P, lambda g: p_side(g, 'home')) for x in tgt])
            pd = np.mean([comb(x[0], P, lambda g: np.trace(g)) for x in tgt])
            po = np.mean([comb(x[0], P, lambda g: g[TOT > 2.5].sum()) for x in tgt])
            err = (ph - mh) ** 2 + (pd - md) ** 2 + (po - mo) ** 2
            if best is None or err < best[0]:
                best = (err, P, ph, pd, po)
CAL = best[1]
print('market slate means H/D/O2.5', round(mh, 3), round(md, 3), round(mo, 3), '| calibrated model', [round(x, 3) for x in best[2:]], 'params H,rho,S', CAL, 'n', len(tgt))
for e, mu, am, fams in PRE:
    for v in fams.values():
        v['lh'] *= CAL[2] * CAL[0]; v['la'] *= CAL[2] / CAL[0]
RHO_CAL = CAL[1]

out = []
for e, mu, am, fams in PRE:
    sh = fh_share(e)
    grids = {k: (grid(v['lh'], v['la'], RHO_CAL), grid(v['lh'] * sh, v['la'] * sh, RHO_CAL), grid(v['lh'] * (1 - sh), v['la'] * (1 - sh), RHO_CAL)) for k, v in fams.items()}
    lad = e['odds'].get('ahLadder') or {}
    cands = []
    specs = [(m[0], m[1], m[2], m[3]) for m in MKTS]
    for (cs, side, line) in AH:
        key = '-1' if side == 'away' else '1'
        v = lad.get(key) or lad.get(key + '.0') or {}
        o = f(v.get(side)); oo = f(v.get('home' if side == 'away' else 'away'))
        specs.append((cs, False, (lambda side, line: lambda g, F, S: ah_wp(g, side, line))(side, line), ('AHL', o, oo)))
    for cs, goals, fn, fk in specs:
        if fk[0] == 'AHL':
            o, oo = fk[1], fk[2]
            if not o or not oo:
                continue
            fair = (1 / o) / (1 / o + 1 / oo)
        else:
            fair, o = fair_of(am, fk)
        if not fair or not o or o < 1.25 or o > 3.2:
            continue
        per = {}
        for k, (g, F, S) in grids.items():
            if fams[k].get('results_only') and goals:
                continue
            w, p = fn(g, F, S)
            pc = w / (1 - p) if p < 0.999 else 0
            if k == 'Season' and cs[0] == 'Over/Under' and float(cs[1].split()[1]) in fams['Season']['rates']:
                pc = 0.5 * pc + 0.5 * fams['Season']['rates'][float(cs[1].split()[1])]
            per[k] = (pc, w, p)
        if len(per) < 2:
            continue
        wsum = sum(fams[k]['w'] for k in per)
        pcomb = sum(per[k][0] * fams[k]['w'] for k in per) / wsum
        push = sum(per[k][2] * fams[k]['w'] for k in per) / wsum
        sup = [k for k in per if per[k][0] >= fair + 0.02]
        opp = [k for k in per if per[k][0] <= fair - 0.02]
        cands.append(dict(cat=cs[0], side=cs[1], goals=goals, odds=o, fair=fair, p=pcomb, push=push, edge=pcomb - fair,
                          sup=sup, opp=opp, app=list(per), per={k: round(v[0], 3) for k, v in per.items()}))
    ok = [c for c in cands if len(c['sup']) >= 3 and not c['opp'] and c['edge'] >= 0.03 and abs(c['edge']) <= 0.15 and c['p'] >= 0.5]
    ok2 = [c for c in cands if len(c['sup']) >= 2 and not c['opp'] and len(c['app']) == len(c['sup']) and c['edge'] >= 0.03 and abs(c['edge']) <= 0.15 and c['p'] >= 0.5]
    rk = lambda c: (len(c['sup']), len(c['sup']) / len(c['app']), c['edge'], c['p'])
    best = max(ok, key=rk) if ok else (max(ok2, key=rk) if ok2 else None)
    tier = 'STRONG' if ok else ('SUPPORTED' if ok2 else None)
    if not best:
        census['no_market_strongly_supported'] += 1
    else:
        census[tier] += 1
    out.append(dict(eid=e['eventId'], home=e['home'], away=e['away'], league=e['league'], ko=e['kickoff_utc'], mu=round(mu, 2),
                    fams={k: dict(lh=round(v['lh'], 2), la=round(v['la'], 2), n=v['n']) for k, v in fams.items()}, fh=round(sh, 3),
                    goalrich=any(t in norm(e['league']) for t in GOALRICH), thin=bool(THIN.search(e['league'])),
                    best=best, tier=tier, ncands=len(cands), allc=cands))

# per-market bias diagnostic: mean(p - fair) over ALL candidates
bias = collections.defaultdict(list)
for x in out:
    for c in x.get('allc', []):
        bias[c['cat'] + ' ' + c['side']].append(c['p'] - c['fair'])
print('raw bias', {k: (round(float(np.mean(v)), 3), len(v)) for k, v in sorted(bias.items())})
OFF = {k: float(np.mean(v)) if len(v) >= 15 else None for k, v in bias.items()}
census = collections.Counter(k for k in census.elements() if k.startswith(('started', 'insufficient')))
for x in out:
    keep = []
    for c in x['allc']:
        off = OFF.get(c['cat'] + ' ' + c['side'])
        if off is None:
            continue  # too few market observations to de-bias -> not selectable
        c['off'] = off
        c['p'] -= off; c['edge'] = c['p'] - c['fair']
        c['per'] = {k: v - off for k, v in c['per'].items()}
        c['sup'] = [k for k, v in c['per'].items() if v >= c['fair'] + 0.02]
        c['opp'] = [k for k, v in c['per'].items() if v <= c['fair'] - 0.02]
        keep.append(c)
    ok = [c for c in keep if len(c['sup']) >= 3 and not c['opp'] and c['edge'] >= 0.03 and abs(c['edge']) <= 0.15 and c['p'] >= 0.5]
    ok2 = [c for c in keep if len(c['sup']) >= 2 and not c['opp'] and len(c['app']) == len(c['sup']) and c['edge'] >= 0.03 and abs(c['edge']) <= 0.15 and c['p'] >= 0.5]
    rk = lambda c: (len(c['sup']), len(c['sup']) / len(c['app']), c['edge'], c['p'])
    x['best'] = max(ok, key=rk) if ok else (max(ok2, key=rk) if ok2 else None)
    x['tier'] = 'STRONG' if ok else ('SUPPORTED' if ok2 else None)
    census[x['tier'] or 'no_market_strongly_supported'] += 1
bias2 = collections.defaultdict(list)
for x in out:
    for c in x['allc']:
        if 'off' in c: bias2[c['cat'] + ' ' + c['side']].append(c['p'] - c['fair'])
print('post-debias max |bias|', round(max(abs(float(np.mean(v))) for v in bias2.values()), 4))
json.dump(dict(out=out, census=census, cal=CAL), open(SP + '/myindep.json', 'w'), default=float)
print('census', dict(census))
picks = [x for x in out if x['best']]
picks.sort(key=lambda x: ({'STRONG': 1, 'SUPPORTED': 0}[x['tier']], len(x['best']['sup']), x['best']['edge'], x['best']['p']), reverse=True)
print(collections.Counter(x['best']['cat'] + ' ' + x['best']['side'] for x in picks))
for x in picks[:70]:
    b = x['best']
    print(f"{x['tier'][:6]} {len(b['sup'])}/{len(b['app'])} {x['ko'][11:16]} {x['league'][:18]:18} {x['home'][:18]:18} {b['cat']} {b['side']} @{b['odds']} p{b['p']:.2f} fair{b['fair']:.2f} {'GR' if x['goalrich'] else ''}{'thin' if x['thin'] else ''} {b['per']}")
