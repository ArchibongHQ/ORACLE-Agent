import json,sys
from collections import defaultdict
C=json.load(open('cands.json')); FX={f['fixture']:f for f in json.load(open('fx.json'))}
COUNT={'corners','corners_under','team_corners','team_corners_under','sot','sot_under'}
def support(c):
    E=[e for e in c['emp'] if e[1] is not None and (e[2]>=5 or e[0].startswith('season'))]
    ref=c['fair'] if c['fair'] is not None else c['p']-0.05
    good=[e for e in E if e[1]>=ref-0.02]; bad=[e for e in E if e[1]<ref-0.10]
    return len(good),len(bad),len(E)
out=[]
for c in C:
    f=FX[c['fixture']]
    if c['ko']<'2026-10-02 15:15' or c['status']=='SKIPPED_STARTED': continue
    if not f.get('lam_data') or 'recent5' not in f['data_src'] or min(f['boxes'])<4: continue
    if c['p']<0.68 or c['odds']<1.15 or c['ev']<0.03: continue
    edge=(c['p']-c['fair']) if c['fair'] is not None else None
    if edge is not None and edge<0.03: continue
    g,b,n=support(c)
    if c['family'] in COUNT: continue   # counted separately below (weak single-source data)
    if b>0 or g<2: continue
    if edge is not None and edge>0.12 and g<3: continue
    c.update(edge=edge,good=g,n=n,score=c['ev']*(0.7+0.1*g)*c['p'])
    out.append(c)
best={}
for c in out:
    if c['fixture'] not in best or c['score']>best[c['fixture']]['score']: best[c['fixture']]=c
sel=sorted(best.values(),key=lambda c:-c['score'])
json.dump(sel,open('mysel.json','w'))
for c in sel:
    f=FX[c['fixture']]
    print(f"{c['ko'][11:]} {c['fixture'][:58]:58} | {c['market']:22} @{c['odds']:.2f} p={c['p']:.3f} fair={c['fair'] if c['fair'] is None else round(c['fair'],3)} EV={c['ev']:+.3f} sup={c['good']}/{c['n']} λ{f['lam']} mkt{f['lam_mkt']} [{f['status']}] {c['note']}")
    print('      ',c['emp'])
# corners / SOT watchlist
print('\n--- corners/SOT watchlist (single-source data, lower confidence)')
W=[c for c in C if c['family'] in COUNT and c['ko']>='2026-10-02 15:15' and c['p']>=0.72 and c['ev']>=0.05 and c['fair'] and c['p']-c['fair']>=0.05 and c['odds']>=1.2]
for c in sorted(W,key=lambda c:-c['ev'])[:14]:
    print(f"{c['ko'][11:]} {c['fixture'][:50]:50} | {c['market']:24} @{c['odds']:.2f} p={c['p']:.3f} fair={c['fair']:.3f} EV={c['ev']:+.3f} {c['note']}")
