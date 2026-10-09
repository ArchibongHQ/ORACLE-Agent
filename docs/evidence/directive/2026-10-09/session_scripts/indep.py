import json, sys, math, os, unicodedata
import numpy as np
sys.argv = [sys.argv[0], sys.argv[1]]
sys.path.insert(0, sys.argv[1])
import adj
from adj import *

SP = sys.argv[1]
GOALS = {'O/U', 'Team or Over', 'Win Either Half', 'Both Halves U1.5 No', 'Goal Bounds'}
ALL = os.environ.get('ALL') == '1'
OUTF = '/indep_all.json' if ALL else '/indep.json'


def shrink(r):
    dev = r['pw'] - r['pm']
    p = r['pm'] + 0.5 * dev
    r['veto'] = abs(dev) > 0.15
    return p, max(0.0, 1 - p - r['pp'])


def n(s):
    return unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().lower()


# pass 1: stats-only lambdas + level calibration (one scalar per side, not per fixture)
pre = []
for ev in adj.EV_:
    ko = datetime.fromisoformat(ev['kickoff_utc'].replace('Z', '+00:00'))
    if ko <= NOW + timedelta(minutes=15):
        continue
    am = mk(ev)
    mf = fit_market(ev, am)
    sl = stats_lambda(ev)
    if not mf or not sl:
        continue
    pre.append((ev, am, mf, sl))
cal = [float(np.mean([math.log(m[i]) - math.log(max(s[i], .15)) for _, _, m, s in pre])) for i in (0, 1)]
EXC = set(tuple(x) for x in json.load(open(SP + '/exclude_c.json'))) if os.path.exists(SP + '/exclude_c.json') else set()

# league goal environment (stats-only: mean of the two sides' scored+conceded)
lg_env = {}
for ev, am, m, s in pre:
    lg_env.setdefault(ev['league'], []).append(s[0] + s[1])
lg_env = {k: sum(v) / len(v) for k, v in lg_env.items()}
TIER1 = ['eerste divisie', 'eliteserien', 'obos', 'ligue 2', 'bundesliga', 'eredivisie', 'challenge league', 'pro league',
         'challenger pro league', 'u21 pro league', 'a-league', 'mls', 'besta', 'superliga']


def tier(lg, k):
    l = n(lg)
    if l != 'premier league' and any(t == l or (len(t) > 6 and t in l) for t in TIER1):
        return 1
    return 2 if len([1 for e in pre if e[0]['league'] == lg]) >= 2 and lg_env.get(lg, 0) >= 3.0 else 0


out = []
for ev, am, (lmh, lma), (sh_, sa_, hasxg, q) in pre:
    lh, la = max(sh_, .15) * math.exp(cal[0]), max(sa_, .15) * math.exp(cal[1])
    sh = fh_share(ev)
    lad = ev['odds'].get('ahLadder') if ALL else None
    rows = [r for r in cand_rows(am, lad, lh, la, sh) if ALL or r['group'] in GOALS]
    mm = {(r['market'], r['sel']): r['pw'] for r in cand_rows(am, lad, lmh, lma, sh)}
    dn = {(r['market'], r['sel']): r for r in cand_rows(am, lad, lh * .92, la * .92, sh)}
    up = {(r['market'], r['sel']): r for r in cand_rows(am, lad, lh * 1.08, la * 1.08, sh)}
    for r in rows:
        k = (r['market'], r['sel'])
        r['pm'] = float(mm.get(k, r['pw']))
        p, pl = shrink(r)
        r['p'] = float(p); r['dev'] = float(r['pw'] - r['pm'])
        r['ev'] = float(p * (r['odds'] - 1) - pl)
        evs = [r['ev']]
        for d in (dn, up):
            if k in d:
                rr = dict(d[k]); rr['pm'] = r['pm']
                p2, pl2 = shrink(rr)
                evs.append(p2 * (rr['odds'] - 1) - pl2)
        r['ev_lo'] = float(min(evs))
        r['eid'] = ev['eventId']
    t = tier(ev['league'], 0)
    out.append(dict(eid=ev['eventId'], home=ev['home'], away=ev['away'], league=ev['league'], ko=ev['kickoff_utc'],
                    tier=t, lam=[lh, la], lam_mkt=[lmh, lma], T=lh + la, Tm=lmh + lma, q=q, xg=bool(hasxg), rows=rows))


def gate(r):
    return (not r['veto'] and r['odds'] >= 1.20 and r['ev'] >= 0.03 and r['ev_lo'] >= -0.02 and r['p'] >= 0.45
            and (r['eid'], r['market'], r['sel']) not in EXC and (r['eid'], '*', '*') not in EXC)


def score(r, t):
    return r['ev'] + 0.5 * min(r['ev_lo'], r['ev']) + (0.01 if t == 1 else 0.005 if t == 2 else 0)


legs = []
for x in out:
    ok = [r for r in x['rows'] if gate(r)]
    x['best'] = max(ok, key=lambda r: score(r, x['tier'])) if ok else None
    x['top'] = sorted(x['rows'], key=lambda r: -r['ev'])[:3]
    if x['best'] and (x['q'] >= 5 or x['xg']):
        b = x['best']
        legs.append(dict(eid=x['eid'], home=x['home'], away=x['away'], league=x['league'], ko=x['ko'], tier=x['tier'],
                         cat=b['market'], side=b['sel'], odds=b['odds'], pw=b['p'], pl=1 - b['p'] - b['pp'], ev=b['ev'], ev_lo=b['ev_lo'],
                         group=b['group'], T=x['T'], Tm=x['Tm']))
json.dump(dict(legs=legs, all=out, cal=cal), open(SP + OUTF, 'w'), default=float)
if not ALL: json.dump(legs, open(SP + '/legs_c.json', 'w'), default=float)
print('fixtures', len(out), 'cal', cal, 'goals legs passing', len(legs))
import collections
print(collections.Counter(l['group'] for l in legs), collections.Counter(l['tier'] for l in legs))
for l in sorted(legs, key=lambda l: -l['ev'])[:80]:
    print(f"T{l['tier']} {l['league'][:20]:20} {l['home'][:18]:18} {l['cat'][:22]} {l['side']} @{l['odds']} p{l['pw']:.2f} EV{l['ev']:+.3f} lo{l['ev_lo']:+.3f} T{l['T']:.2f}/mkt{l['Tm']:.2f}")
