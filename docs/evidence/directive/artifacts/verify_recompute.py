"""Independent re-computation of every pick from raw payload, to adjudicate the
directive_reanalysis slate. Does NOT reuse reanalyze.py internals."""
import json, math, sys, datetime, collections
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
BASE = r'C:\Users\HP PC\AppData\Local\Temp\opencode'

a = json.load(open(BASE + r'\analysis.json', encoding='utf-8'))
fx = json.load(open(BASE + r'\fixtures.json', encoding='utf-8'))
items = fx if isinstance(fx, list) else fx.get('fixtures', [])
fix = json.load(open(BASE + r'\analysis_fixed.json', encoding='utf-8'))
res = json.load(open(BASE + r'\directive_reanalysis.json', encoding='utf-8'))

league_of = [fix[i].get('html_league') for i in range(len(a))]

def payload(i):
    p = items[i].get('payload')
    if isinstance(p, str):
        try: p = json.loads(p)
        except Exception: return None
    return p

# ---------- rebuild league averages from raw payload (independent of analysis.json rg) ----------
tot_by_i = {}
for i in range(len(a)):
    p = payload(i); st = (p or {}).get('stats', {})
    rg = st.get('recentGoals') or {}
    h, aw = rg.get('home') or {}, rg.get('away') or {}
    if all(k in h for k in ('scored_avg','conceded_avg')) and all(k in aw for k in ('scored_avg','conceded_avg')):
        tot_by_i[i] = ((h['scored_avg']+h['conceded_avg'])+(aw['scored_avg']+aw['conceded_avg']))/2
groups = collections.defaultdict(list)
for i in range(len(a)):
    if league_of[i] and i in tot_by_i:
        groups[league_of[i]].append(i)
lg_of = {}
for i in range(len(a)):
    g = groups.get(league_of[i], [])
    lg_of[i] = (sum(tot_by_i[j] for j in g)/len(g), len(g)) if len(g) >= 2 else (None, len(g))

# ---------- independent lambda + matrix ----------
def pois(i, lam): return math.exp(-lam)*lam**i/math.factorial(i)

def matrix(lh, la, rho=-0.05, nmax=10):
    m = [[pois(i,lh)*pois(j,la) for j in range(nmax+1)] for i in range(nmax+1)]
    m[0][0] *= 1 - lh*la*rho
    m[0][1] *= 1 + lh*rho
    m[1][0] *= 1 + la*rho
    m[1][1] *= 1 - rho
    s = sum(sum(r) for r in m)
    return [[x/s for x in r] for r in m]

def venue_splits(i):
    p = payload(i); st = (p or {}).get('stats', {})
    rmd = st.get('recentMatchDetails') or {}
    rh, ra = rmd.get('home') or [], rmd.get('away') or []
    hh = [r for r in rh if r.get('venue') == 'home']
    aa = [r for r in ra if r.get('venue') == 'away']
    if not hh or not aa: return None
    return (sum((r.get('gf') or 0) for r in hh)/len(hh), sum((r.get('ga') or 0) for r in hh)/len(hh), len(hh),
            sum((r.get('gf') or 0) for r in aa)/len(aa), sum((r.get('ga') or 0) for r in aa)/len(aa), len(aa))

def lams(i):
    lg, nlg = lg_of[i]
    vs = venue_splits(i)
    p = payload(i); st = (p or {}).get('stats', {})
    xg = st.get('xg') or {}
    hx, ax = xg.get('home') or {}, xg.get('away') or {}
    if lg is None or vs is None: return None, None, lg, nlg, vs, (hx.get('xgf'), ax.get('xgf'))
    vhg, vha, vn, vag, vaa, van = vs
    lph = vhg*vaa/lg
    lpa = vag*vha/lg
    if hx.get('xgf') is None or ax.get('xgf') is None:
        return lph, lpa, lg, nlg, vs, None
    return 0.6*lph+0.4*hx['xgf'], 0.6*lpa+0.4*ax['xgf'], lg, nlg, vs, (hx['xgf'], ax['xgf'])

def prob_for(key, idx, m, line=None):
    n = len(m)-1
    T = lambda op: sum(m[x][y] for x in range(n+1) for y in range(n+1) if op(x,y))
    if key == '1x2':
        ph = T(lambda x,y: x>y); pd = sum(m[x][x] for x in range(n+1)); return [ph, pd, 1-ph-pd]
    if key == 'dc':  return [T(lambda x,y: x>=y), T(lambda x,y: x!=y), T(lambda x,y: x<=y)]
    if key == 'dnb': return [T(lambda x,y: x>y), T(lambda x,y: x<y)]
    if key == 'btts':
        y = T(lambda x,y: x>0 and y>0); return [y, 1-y]
    if key.startswith('ou'):
        ov = T(lambda x,y: x+y > float(key[2:])); return [ov, 1-ov]
    if key == 'ah':
        L = line
        return [T(lambda x,y: x+L>y)+0.5*T(lambda x,y: x+L==y),
                T(lambda x,y: y-L>x)+0.5*T(lambda x,y: y-L==x)]
    if key == 'tt_h05':
        p = T(lambda x,y: x>=1); return [p, 1-p]
    if key == 'tt_a05':
        p = T(lambda x,y: y>=1); return [p, 1-p]
    return None

def key_of(market, selection):
    if market == 'Match Result':
        return '1x2', {'Home':0,'Draw':1,'Away':2}[selection]
    if market == 'Both Teams To Score':
        return 'btts', 0 if selection == 'Yes' else 1
    if market == 'Team Total':
        return ('tt_h05', 0 if selection.startswith('Home') else 1) if selection.startswith('Home') else ('tt_a05', 0 if selection.startswith('Away') else 1)
    if market == 'Asian Handicap':
        side = 0 if selection.startswith('Home') else 1
        L = float(selection.split()[1])
        return 'ah', (side, -L if side else L)
    if market.startswith('Over/Under'):
        return 'ou'+str(market.split()[1]).replace('.',''), 0 if selection=='Over' else 1
    return None, None

# ---------- verify every qualifying pick ----------
picks = [e for e in res if e.get('pick')]
report = []
for e in picks:
    fix_i = None
    for i in range(len(a)):
        nm = (a[i].get('name','')+' '+a[i].get('league',''))
        if e['fixture'].split(' vs ')[0][:18].lower() in nm.lower():
            fix_i = i; break
    lh, la, lg, nlg, vs, xgv = (None,)*6
    if fix_i is not None:
        lh, la, lg, nlg, vs, xgv = lams(fix_i)
    mk = (a[fix_i].get('mkts') or {}) if fix_i is not None else {}
    p = e['pick']
    key, sel = key_of(p['market'], p['selection'])
    recomp = None
    if lh is not None and key is not None:
        m = matrix(lh, la)
        line = None
        if key == 'ah':
            _, L = sel
            probs = prob_for('ah', 0, m, L)
            recomp = probs[0] if sel[0] == 0 else probs[1]
        else:
            probs = prob_for(key, sel, m)
            recomp = probs[sel] if probs else None
    report.append((e, fix_i, lh, la, lg, nlg, vs, xgv, key, recomp, mk))

print('=== INDEPENDENT RECOMPUTATION vs REPORTED ===')
print(f'{"fixture":44s} {"reported":>8s} {"recomp":>8s} {"d":>7s} {"lam_h":>6s} {"lam_a":>6s} {"lg":>5s} {"nlg":>4s}')
bad = []
for e, i, lh, la, lg, nlg, vs, xgv, key, recomp, mk in report:
    rep = e['pick']['model_probability']
    d = (recomp - rep) if recomp is not None else None
    flag = ''
    if recomp is None:
        flag = ' N/A'
    elif abs(d) > 0.02:
        flag = ' <<< MISMATCH'; bad.append((e['fixture'], rep, recomp))
    print(f'{e["fixture"][:44]:44s} {rep:8.3f} {(recomp if recomp is not None else float("nan")):8.3f} '
          f'{(d if d is not None else float("nan")):+7.3f} {(lh if lh else 0):6.2f} {(la if la else 0):6.2f} '
          f'{(lg if lg else 0):5.2f} {nlg:4d} {flag}')
print('\nmismatches >2pp:', len(bad))
for b in bad[:20]: print('  ', b)

# ---------- lambda detail for a few ----------
print('\n=== LAMBDA DETAIL (top 12 by families) ===')
picks_sorted = sorted(report, key=lambda t: (-len(t[0]['signal_families']), -t[0]['pick']['edge']))
for e, i, lh, la, lg, nlg, vs, xgv, key, recomp, mk in picks_sorted[:12]:
    print(f'\n{e["fixture"][:60]}  | {e["pick"]["market"]} {e["pick"]["selection"]} @{e["pick"]["decimal_odds"]}')
    print(f'  league={league_of[i] if i is not None else "?"} lg={lg} (n={nlg})')
    print(f'  venue home gf/ga/n = {vs[:3] if vs else None} | away gf/ga/n = {vs[3:] if vs else None}')
    print(f'  xG h/a = {xgv}')
    print(f'  lambda_h = 0.6*({vs[0]:.2f}*{vs[4]:.2f}/{lg:.2f}) + 0.4*{xgv[0]} = {lh:.3f}' if vs and lg and xgv and xgv[0] else '  lambda_h n/a')
    print(f'  lambda_a = 0.6*({vs[3]:.2f}*{vs[1]:.2f}/{lg:.2f}) + 0.4*{xgv[1]} = {la:.3f}' if vs and lg and xgv and xgv[1] else '  lambda_a n/a')
    print(f'  reported lambda in JSON: h={e.get("lambda_home")} a={e.get("lambda_away")}')
    for sf in e['signal_families']:
        print(f'    {sf["family"]}: {sf["evidence"]}')