import json, sys, unicodedata, collections

SP = sys.argv[1]
R = json.load(open(SP + '/adj_all.json'))
B = json.load(open(SP + '/board.json'))


def n(s):
    return unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().lower()


TIER1 = ['eerste divisie', 'eliteserien', 'obos', 'ligue 2', 'bundesliga', 'eredivisie', 'challenge league', 'pro league',
         'challenger pro league', 'u21 pro league', 'a-league', 'mls', 'besta', 'premier league singapore', 'malaysia',
         'new zealand', 'norway', 'norwegian', 'superliga']
for x in R:
    for r in x['rows']:
        r['eid'] = x['eventId']
envs = collections.defaultdict(list)
for x in R:
    envs[x['league']].append(x['Tm'])
env = {k: sum(v) / len(v) for k, v in envs.items()}
cnt = {k: len(v) for k, v in envs.items()}


def tier(lg):
    l = n(lg)
    if l != 'premier league' and any(t == l or (len(t) > 6 and t in l) for t in TIER1):
        return 1
    if cnt.get(lg, 0) >= 2 and env[lg] >= 3.0:
        return 2
    return 0


import os
EXC = set(tuple(x) for x in json.load(open(SP + '/exclude.json'))) if os.path.exists(SP + '/exclude.json') else set()


def gate(r):
    if (r['eid'], r['market'], r['sel']) in EXC or (r['eid'], '*', '*') in EXC:
        return False
    return (r['odds'] >= 1.20 and r['ev'] >= 0.03 and r['ev_lo'] >= -0.02 and r['ev'] <= 0.35
            and (r['pw'] - r['pm']) <= 0.12 and r['pw'] >= 0.40)


def score(r, t):
    return r['ev'] + 0.5 * min(r['ev_lo'], r['ev']) + (0.01 if t == 1 else 0.005 if t == 2 else 0)


MAP = {('OU', 'Over 3.5'): ('Over/Under', 'Over 3.5'), ('1X2', 'Home'): ('1X2', 'Home'), ('1X2', 'Away'): ('1X2', 'Away'),
       ('DNB', 'Home'): ('Draw No Bet', 'Home'), ('DNB', 'Away'): ('Draw No Bet', 'Away')}
out = {'board': [], 'extra': [], 'env': {k: round(v, 2) for k, v in env.items() if cnt[k] >= 2}}
board_ids = set()
for h, a, lg, m, s, o in B:
    x = [r for r in R if n(h) in n(r['home']) and n(a) in n(r['away'])]
    if not x:
        out['board'].append(dict(h=h, a=a, m=m, s=s, o=o, status='NOT_MODELLED'))
        continue
    x = x[0]
    board_ids.add(x['eventId'])
    if m == 'AH':
        side, ln = s.split()[0], float(s.split('(')[1].rstrip(')'))
        key = ('Asian Handicap', f'{side} ({ln:+g})')
    else:
        key = MAP[(m, s)]
    orig = next((r for r in x['rows'] if (r['market'], r['sel']) == key), None)
    t = tier(x['league'])
    ok = [r for r in x['rows'] if gate(r)]
    best = max(ok, key=lambda r: score(r, t)) if ok else None
    out['board'].append(dict(eid=x['eventId'], home=x['home'], away=x['away'], league=x['league'], ko=x['ko'], tier=t,
                             Tm=round(x['Tm'], 2), T=round(x['T'], 2), w=x['w'], m=m, s=s, o=o, orig=orig, best=best,
                             orig_ok=bool(orig and gate(orig)), lam=x['lam'], lam_mkt=x['lam_mkt'], lam_stats=x['lam_stats'], fh=x['fh']))
for x in R:
    if x['eventId'] in board_ids:
        continue
    t = tier(x['league'])
    ok = [r for r in x['rows'] if gate(r)] if x['w'] >= 0.25 else []
    if ok:
        best = max(ok, key=lambda r: score(r, t))
        out['extra'].append(dict(eid=x['eventId'], home=x['home'], away=x['away'], league=x['league'], ko=x['ko'], tier=t,
                                 Tm=round(x['Tm'], 2), T=round(x['T'], 2), w=x['w'], best=best, score=score(best, t),
                                 lam=x['lam'], lam_mkt=x['lam_mkt'], lam_stats=x['lam_stats']))
json.dump(out, open(SP + '/sel.json', 'w'), default=float)
print('board', len(out['board']), 'extra candidates', len(out['extra']))
for b in out['board']:
    if b.get('status'):
        print('NOT MODELLED', b['h'])
        continue
    o, bs = b['orig'], b['best']
    v = 'KEEP' if (b['orig_ok'] and bs and score(o, b['tier']) >= score(bs, b['tier']) - 0.02) else ('MODIFY' if bs else 'DROP')
    print(f"{v:6} T{b['tier']} {b['home'][:20]:20} {b['m']} {b['s']}@{b['o']} EV{(o['ev'] if o else float('nan')):+.3f} -> ",
          (f"{bs['market']} {bs['sel']} @{bs['odds']} EV{bs['ev']:+.3f} lo{bs['ev_lo']:+.3f} p{bs['pw']:.2f}" if bs else '-'))
ex = sorted(out['extra'], key=lambda e: -e['score'])
print('--- extras by tier:', collections.Counter(e['tier'] for e in ex))
for e in ex[:70]:
    b = e['best']
    print(f"T{e['tier']} {e['league'][:18]:18} {e['home'][:20]:20} {b['market'][:20]} {b['sel']} @{b['odds']} EV{b['ev']:+.3f} lo{b['ev_lo']:+.3f} p{b['pw']:.2f} Tm{e['Tm']}")
