import json,sys,subprocess,unicodedata,re
SP=sys.argv[1]
F=json.load(open(SP+'/support_full.json'))
tier={x['eid']:x['tier'] for x in json.load(open(SP+'/indep.json'))['all']}
board=json.load(open(SP+'/board.json'))
def n(s): return unicodedata.normalize('NFKD',s).encode('ascii','ignore').decode().lower()
GOALS={'Over/Under','Home Team Or Over','Away Team Or Over','Home To Win Either Half','Away To Win Either Half'}
def userlist(r):
    c,s=r['cat'],r['side']
    if c=='Asian Handicap': return s in('Away (+1)','Home (+1)')
    if c=='Over/Under': return s!='Over 3.5'
    if c=='1X2': return s in('Home','Draw')
    return True
def elig(r): return r['app']>=10 and r['agr']>=0.80 and r['odds']>=1.20 and userlist(r)
def key(r): return (-r['agr'],-r['w'],-r['odds'])
def leg(f,r,src,**k):
    return dict(eid=f['eid'],home=f['home'],away=f['away'],league=f['league'],ko=f['ko'],cat=r['cat'],side=r['side'],odds=r['odds'],sup=r['sup'],app=r['app'],agr=r['agr'],w=r['w'],opp=r['opp'],why=r['why'],against=r['against'],src=src,tier=tier.get(f['eid'],0),**k)
best={}
for f in F:
    e=[r for r in f['rows'] if elig(r)]
    if e: best[f['eid']]=(f,min(e,key=key))
# top39 (agr>=0.85)
cand=[leg(f,r,'T39') for f,r in best.values() if r['agr']>=0.85]
cand.sort(key=lambda l:(-l['agr'],-l['w'],-l['tier'],-l['odds']))
json.dump(cand,open(SP+'/pool_t39.json','w'))
# adjudicated board
Fi={}
for f in F:
    Fi[(n(f['home']),n(f['away']))]=f
def find(h,a):
    for (fh,fa),f in Fi.items():
        if n(h) in fh and n(a) in fa: return f
adj=[];verdicts=[]
for h,a,lg,m,s,o in board:
    f=find(h,a)
    if not f: verdicts.append(dict(h=h,a=a,m=m,s=s,o=o,v='GONE (kicked off / untradable)')); continue
    cat,side={'OU':('Over/Under',s),'1X2':('1X2',s),'DNB':('Draw No Bet',s),'AH':('Asian Handicap',re.sub(r'\.0\)',')',s))}[m]
    orig=next((r for r in f['rows'] if r['cat']==cat and r['side']==side),None)
    b=best.get(f['eid'])
    bestr=b[1] if b else None
    if orig and bestr and orig['app']>=10 and orig['agr']>=0.80 and orig['agr']>=bestr['agr']-0.05 and orig['odds']>=1.2:
        v='KEEP'; r=orig
    elif bestr: v='MODIFY'; r=bestr
    else: v='DROP'; r=None
    verdicts.append(dict(h=f['home'],a=f['away'],lg=f['league'],m=m,s=s,o=o,v=v,orig=(f"{orig['sup']}/{orig['app']} {orig['agr']:.0%}" if orig else 'n/a'),to=(f"{r['cat']} {r['side']} @{r['odds']} {r['sup']}/{r['app']} {r['agr']:.0%}" if r and v=='MODIFY' else '')))
    if r: adj.append(leg(f,r,v))
core=adj
t39ids={l['eid'] for l in cand[:39]}
adjfull=adj+[l for l in cand[:39] if l['eid'] not in {x['eid'] for x in adj}]
rich=[l for l in adjfull if l['tier']>=1]
goals=[leg(f,min([r for r in f['rows'] if elig(r) and r['cat'] in GOALS],key=key),'GOALS') for f in F if any(elig(r) and r['cat'] in GOALS and r['agr']>=0.85 for r in f['rows'])]
goals.sort(key=lambda l:(-l['agr'],-l['w'],-l['odds']))
union={}
for l in cand+adjfull+goals:
    if l['agr']>=0.90 and l['app']>=11 and l['odds']>=1.25 and l['eid'] not in union: union[l['eid']]=l
rank=sorted(union.values(),key=lambda l:(-l['agr'],-l['w'],-l['odds']))
must=rank[:8]; mustp=rank[:15]
sets=dict(T39=cand[:39],ADJ=adjfull,CORE=core,RICH=rich,GOALS=goals,MUST=must,MUSTP=mustp)
json.dump(dict(sets=sets,verdicts=verdicts),open(SP+'/slips_support.json','w'))
for k,v in sets.items(): print(k,len(v))
