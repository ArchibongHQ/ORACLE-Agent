import json, math, sys
import numpy as np
from datetime import datetime, timezone, timedelta

SP = sys.argv[1]
EV_ = json.load(open('.tmp/fixtures/sportybet_today.json', encoding='utf-8'))['events']
NOW = datetime.now(timezone.utc)
N = 11
RHO = -0.05
ks = np.arange(N)
LG = np.array([math.lgamma(k + 1) for k in ks])


def pois(l):
    l = max(l, 1e-6)
    return np.exp(-l + ks * math.log(l) - LG)


def grid(lh, la, rho=RHO):
    g = np.outer(pois(lh), pois(la))
    g[0, 0] *= 1 - lh * la * rho
    g[0, 1] *= 1 + lh * rho
    g[1, 0] *= 1 + la * rho
    g[1, 1] *= 1 - rho
    return g / g.sum()


def f(x):
    try:
        return float(x)
    except Exception:
        return None


def devign(odds):
    inv = [1 / o for o in odds]
    s = sum(inv)
    return [i / s for i in inv], s - 1


def mk(ev):
    return {(m['name'], str(m.get('specifier') or '')): {o['desc']: f(o['odds']) for o in m['outcomes']}
            for m in ev['odds'].get('allMarkets') or []}


def pois_total_over(T, L):
    return pois(T)[ks > L].sum()


def fit_market(ev, am):
    o = am.get(('1X2', ''))
    if not o or not all(o.get(k) for k in ('Home', 'Draw', 'Away')):
        return None
    x12 = devign([o['Home'], o['Draw'], o['Away']])[0]
    tl = []
    for L in (1.5, 2.5, 3.5):
        oo = am.get(('Over/Under', f'total={L}'))
        if oo and oo.get(f'Over {L}') and oo.get(f'Under {L}'):
            po = devign([oo[f'Over {L}'], oo[f'Under {L}']])[0][0]
            tl.append((L, po))
    if len(tl) < 1:
        return None
    best = None
    for T in np.arange(1.0, 6.5, 0.05):
        err = sum((pois_total_over(T, L) - po) ** 2 for L, po in tl)
        if best is None or err < best[0]:
            best = (err, T)
    T = best[1]
    lo, hi = 0.02, 0.98
    for _ in range(30):
        s = (lo + hi) / 2
        g = grid(T * s, T * (1 - s))
        if np.tril(g, -1).sum() - np.triu(g, 1).sum() < x12[0] - x12[2]:
            lo = s
        else:
            hi = s
    s = (lo + hi) / 2
    return T * s, T * (1 - s)


def sget(d, *keys):
    for k in keys:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def team_rates(ev, side):
    st = ev['stats'] or {}
    xg = ev.get('xg') or {}
    g = sget(st, 'goals', side) or {}
    rg = sget(st, 'recentGoals', side) or {}
    x = xg.get(side) or {}
    det = [m for m in (sget(st, 'recentMatchDetails', side) or []) if m.get('venue') == side]
    return dict(sc=g.get('avg_scored'), co=g.get('avg_conceded'), n=g.get('n') or 0,
                r5s=rg.get('scored_avg'), r5c=rg.get('conceded_avg'), xf=x.get('xgf'), xa=x.get('xga'),
                vs=float(np.mean([m['gf'] for m in det])) if det else None,
                vc=float(np.mean([m['ga'] for m in det])) if det else None, vn=len(det))


def blend(parts):
    num = den = 0
    for v, w in parts:
        if v is not None:
            num += v * w
            den += w
    return num / den if den > 0 else None


def stats_lambda(ev):
    h, a = team_rates(ev, 'home'), team_rates(ev, 'away')

    def att(t):
        b = blend([(t['sc'], .5), (t['r5s'], .2), (t['xf'], .3)])
        if b is None:
            return None
        if t['vs'] is not None:
            k = t['vn'] / (t['vn'] + 3)
            b = (1 - .4 * k) * b + .4 * k * t['vs']
        return b

    def dfn(t):
        b = blend([(t['co'], .5), (t['r5c'], .2), (t['xa'], .3)])
        if b is None:
            return None
        if t['vc'] is not None:
            k = t['vn'] / (t['vn'] + 3)
            b = (1 - .4 * k) * b + .4 * k * t['vc']
        return b

    ah, dh, aa, da = att(h), dfn(h), att(a), dfn(a)
    if None in (ah, dh, aa, da):
        return None
    return 0.5 * (ah + da), 0.5 * (aa + dh), (h['xf'] is not None and a['xf'] is not None), min(h['n'], a['n'])


def fh_share(ev):
    st = ev['stats'] or {}
    ft = fh = 0
    for s in ('home', 'away'):
        for m in sget(st, 'recentMatchDetails', s) or []:
            if m.get('htGf') is not None and m.get('htGa') is not None:
                fh += m['htGf'] + m['htGa']
                ft += m['gf'] + m['ga']
    return min(0.50, max(0.40, (0.44 * 25 + fh) / (25 + ft)))


def ah_wpl(g, line, side):
    if abs(line * 4 - round(line * 4)) < 1e-9 and abs(line * 2 - round(line * 2)) > 1e-9:
        a = ah_wpl(g, line - 0.25, side)
        b = ah_wpl(g, line + 0.25, side)
        return tuple((x + y) / 2 for x, y in zip(a, b))
    d = np.subtract.outer(ks, ks)
    adj = (d + line) if side == 'home' else (-d + line)
    return g[adj > 1e-9].sum(), g[abs(adj) <= 1e-9].sum(), g[adj < -1e-9].sum()


def cand_rows(am, ladder, lh, la, sh):
    g = grid(lh, la)
    gF = grid(lh * sh, la * sh)
    gS = grid(lh * (1 - sh), la * (1 - sh))
    tot = np.add.outer(ks, ks)
    d = np.subtract.outer(ks, ks)
    rows = []

    def add(group, market, sel, pw, pp, pl, odds):
        if not odds or odds < 1.2:
            return
        rows.append(dict(group=group, market=market, sel=sel, pw=float(pw), pp=float(pp), pl=float(pl), odds=odds,
                         ev=float(pw * (odds - 1) - pl)))

    ph, pa, pd = np.tril(g, -1).sum(), np.triu(g, 1).sum(), np.trace(g)
    o = am.get(('1X2', ''), {})
    add('FT 1X2', '1X2', 'Home', ph, 0, 1 - ph, o.get('Home'))
    add('FT 1X2', '1X2', 'Away', pa, 0, 1 - pa, o.get('Away'))
    add('FT Draw', '1X2', 'Draw', pd, 0, 1 - pd, o.get('Draw'))
    o = am.get(('Double Chance', ''), {})
    add('DC', 'Double Chance', 'Home or Draw', ph + pd, 0, pa, o.get('Home or Draw'))
    add('DC', 'Double Chance', 'Draw or Away', pa + pd, 0, ph, o.get('Draw or Away'))
    add('DC 12', 'Double Chance', 'Home or Away', ph + pa, 0, pd, o.get('Home or Away'))
    o = am.get(('Draw No Bet', ''), {})
    add('DNB', 'Draw No Bet', 'Home', ph, pd, pa, o.get('Home'))
    add('DNB', 'Draw No Bet', 'Away', pa, pd, ph, o.get('Away'))
    for L in (1.5, 2.0, 2.5, 3.0, 3.5):
        ls = f'{L:g}'
        o = am.get(('Over/Under', f'total={ls}')) or {}
        pw = g[tot > L].sum()
        pp = g[tot == L].sum() if L == int(L) else 0
        add('O/U', 'Over/Under', f'Over {ls}', pw, pp, 1 - pw - pp, o.get(f'Over {ls}'))
    for k, v in (ladder or {}).items():
        L = float(k)
        for side, hl in (('home', L), ('away', -L)):
            w, p, l = ah_wpl(g, hl, side)
            add('AH', 'Asian Handicap', f'{side.title()} ({hl:+g})', w, p, l, f(v.get(side)))
    for L in (1.5, 2.5, 3.5):
        o = am.get(('Home Team Or Over X.5', f'total={L}'))
        if o:
            p = ph + g[(tot > L) & (d <= 0)].sum()
            add('Team or Over', 'Home Team Or Over', f'Home or Over {L}', p, 0, 1 - p, o.get('Yes'))
        o = am.get(('Away Team Or Over X.5', f'total={L}'))
        if o:
            p = pa + g[(tot > L) & (d >= 0)].sum()
            add('Team or Over', 'Away Team Or Over', f'Away or Over {L}', p, 0, 1 - p, o.get('Yes'))
    for side, nm in (('home', 'Home To Win Either Half'), ('away', 'Away To Win Either Half')):
        o = am.get((nm, ''))
        if o:
            wf = (np.tril(gF, -1).sum() if side == 'home' else np.triu(gF, 1).sum())
            ws = (np.tril(gS, -1).sum() if side == 'home' else np.triu(gS, 1).sum())
            p = 1 - (1 - wf) * (1 - ws)
            add('Win Either Half', nm, 'Yes', p, 0, 1 - p, o.get('Yes'))
    o = am.get(('Both Halves Under X.5', 'total=1.5'))
    if o:
        pu = gF[tot <= 1].sum() * gS[tot <= 1].sum()
        add('Both Halves U1.5 No', 'Both Halves Under 1.5', 'No', 1 - pu, 0, pu, o.get('No'))
    o = am.get(('Goal Bounds', ''))
    if o:
        for lab, lo in (('3-5+', 3), ('2-5+', 2)):
            p = g[tot >= lo].sum()
            add('Goal Bounds', 'Goal Bounds', lab, p, 0, 1 - p, o.get(lab))
    hg, ag = g.sum(axis=1), g.sum(axis=0)
    for nm, dist in (('Goal Bounds - Home', hg), ('Goal Bounds - Away', ag)):
        o = am.get((nm, ''))
        if o:
            p = dist[1:].sum()
            add('Goal Bounds', nm, '1-3+', p, 0, 1 - p, o.get('1-3+'))
    o = am.get(('2nd Half - 1X2', ''))
    if o:
        sph, spa, spd = np.tril(gS, -1).sum(), np.triu(gS, 1).sum(), np.trace(gS)
        add('SH 1X2', '2nd Half - 1X2', 'Home', sph, 0, 1 - sph, o.get('Home'))
        add('SH 1X2', '2nd Half - 1X2', 'Away', spa, 0, 1 - spa, o.get('Away'))
        add('SH Draw', '2nd Half - 1X2', 'Draw', spd, 0, 1 - spd, o.get('Draw'))
        o2 = am.get(('2nd Half - Double Chance', ''), {})
        add('SH DC', '2nd Half - Double Chance', 'Home or Away', sph + spa, 0, spd, o2.get('Home or Away'))
        add('SH DC', '2nd Half - Double Chance', 'Home or Draw', sph + spd, 0, spa, o2.get('Home or Draw'))
        add('SH DC', '2nd Half - Double Chance', 'Draw or Away', spa + spd, 0, sph, o2.get('Draw or Away'))
        o3 = am.get(('2nd Half - Draw No Bet', ''), {})
        add('SH DNB', '2nd Half - Draw No Bet', 'Home', sph, spd, spa, o3.get('Home'))
        add('SH DNB', '2nd Half - Draw No Bet', 'Away', spa, spd, sph, o3.get('Away'))
    return rows


def run():
    pre = []
    for ev in EV_:
        ko = datetime.fromisoformat(ev['kickoff_utc'].replace('Z', '+00:00'))
        if ko <= NOW + timedelta(minutes=15):
            continue
        am = mk(ev)
        mf = fit_market(ev, am)
        if not mf:
            continue
        pre.append((ev, am, mf, stats_lambda(ev)))
    # de-bias: regress ln(stats) on ln(market) per side; only the RESIDUAL is information the market lacks
    coef = []
    for i in (0, 1):
        pts = [(math.log(mf[i]), math.log(max(sl[i], .15))) for ev, am, mf, sl in pre if sl]
        xs = np.array([p[0] for p in pts]); ys = np.array([p[1] for p in pts])
        b, a = np.polyfit(xs, ys, 1)
        coef.append((a, b))
    res = []
    for ev, am, mf, sl in pre:
        lmh, lma = mf
        if sl:
            sh_, sa_, hasxg, q = sl
            w = 0.35 if (hasxg and q >= 8) else 0.25 if q >= 5 else 0.15
            eh = math.log(max(sh_, .15)) - (coef[0][0] + coef[0][1] * math.log(lmh))
            ea = math.log(max(sa_, .15)) - (coef[1][0] + coef[1][1] * math.log(lma))
            lh = lmh * math.exp(w * eh)
            la = lma * math.exp(w * ea)
        else:
            lh, la, w, sh_, sa_ = lmh, lma, 0, None, None
        sh = fh_share(ev)
        ladder = ev['odds'].get('ahLadder')
        rows = cand_rows(am, ladder, lh, la, sh)
        dn = {(r['market'], r['sel']): r['ev'] for r in cand_rows(am, ladder, lh * .92, la * .92, sh)}
        up = {(r['market'], r['sel']): r['ev'] for r in cand_rows(am, ladder, lh * 1.08, la * 1.08, sh)}
        mm = {(r['market'], r['sel']): r['pw'] for r in cand_rows(am, ladder, lmh, lma, sh)}
        for r in rows:
            k = (r['market'], r['sel'])
            r['pm'] = float(mm.get(k, r['pw']))
            r['ev_lo'] = min(dn.get(k, r['ev']), up.get(k, r['ev']), r['ev'])
        res.append(dict(eventId=ev['eventId'], home=ev['home'], away=ev['away'], league=ev['league'],
                        ko=ev['kickoff_utc'], lam_mkt=[lmh, lma], lam_stats=[sh_, sa_], lam=[lh, la], w=w, fh=sh,
                        T=lh + la, Tm=lmh + lma, rows=rows))
    return res


if __name__ == '__main__':
    r = run()
    json.dump(r, open(SP + '/adj_all.json', 'w'), default=float)
    print(len(r), 'fixtures modelled', sum(len(x['rows']) for x in r), 'rows')
