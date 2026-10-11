import json,sys,collections
SP=sys.argv[1]
M={x['eventId']:{(r['market'],r['sel']):r for r in x['rows']} for x in json.load(open(SP+'/adj_all.json'))}
I={x['eid']:{(r['market'],r['sel']):r for r in x['rows']} for x in json.load(open(SP+'/indep_all.json'))['all']}
sel=json.load(open(SP+'/sel.json'))
pool={}
def live_of(res):
    return {(b['pick']['home'],b['pick']['away']):(float(b['odds']),b['pick']['kickoff']) for b in res['bookedLegs']}
# A
a=json.load(open(SP+'/bookA_result.json')); la=live_of(a)
MAP={('OU','Over 3.5'):('Over/Under','Over 3.5'),('1X2','Home'):('1X2','Home'),('1X2','Away'):('1X2','Away'),('DNB','Home'):('Draw No Bet','Home'),('DNB','Away'):('Draw No Bet','Away')}
for b in sel['board']:
    if b.get('status'): continue
    m,s=b['m'],b['s']
    key=('Asian Handicap',f"{s.split()[0]} ({float(s.split('(')[1].rstrip(')')):+g})") if m=='AH' else MAP[(m,s)]
    lo=la.get((b['home'],b['away']))
    pool.setdefault((b['eid'],)+key,dict(eid=b['eid'],home=b['home'],away=b['away'],league=b['league'],ko=b['ko'],key=key,src=set(),live=None))['src'].add('A'); 
    if lo: pool[(b['eid'],)+key]['live']=lo[0]
for f,tag in (('all','B'),):
    r=json.load(open(SP+f'/bookB_result_{f}.json')); lv=live_of(r['res'])
    for l in r['legs']:
        key=(l['r']['market'],l['r']['sel']); k=(l['eid'],)+key
        d=pool.setdefault(k,dict(eid=l['eid'],home=l['home'],away=l['away'],league=l['league'],ko=l['ko'],key=key,src=set(),live=None)); d['src'].add(tag)
        if (l['home'],l['away']) in lv: d['live']=lv[(l['home'],l['away'])][0]
r=json.load(open(SP+'/bookC_result.json')); lv=live_of(r['res'])
for l in r['legs']:
    key=(l['cat'],l['side']); k=(l['eid'],)+key
    d=pool.setdefault(k,dict(eid=l['eid'],home=l['home'],away=l['away'],league=l['league'],ko=l['ko'],key=key,src=set(),live=None)); d['src'].add('C')
    if (l['home'],l['away']) in lv: d['live']=lv[(l['home'],l['away'])][0]
rows=[]
for k,d in pool.items():
    m=M.get(d['eid'],{}).get(d['key']); i=I.get(d['eid'],{}).get(d['key'])
    if not m or not i or not d['live']: continue
    lo=d['live']
    pM=m['pw']; plM=m['pl']; evM=pM*(lo-1)-plM
    pI=i['p']; plI=1-pI-i['pp']; evI=pI*(lo-1)-plI
    rows.append(dict(d,pM=pM,pI=pI,evM=evM,evI=evI,odds=lo,veto=i['veto'],lo_M=m['ev_lo']+pM*(lo-m['odds']),lo_I=i['ev_lo']+pI*(lo-i['odds'])))
print('pool',len(pool),'scored',len(rows))
ok=[r for r in rows if not r['veto'] and 1.25<=r['odds']<=3.0 and r['evM']>=0.02 and r['evI']>=0.02 and min(r['pM'],r['pI'])>=0.45 and r['lo_M']>=-0.02 and r['lo_I']>=-0.02]
ok.sort(key=lambda r:-min(r['evM'],r['evI']))
print('pass both models:',len(ok))
for r in ok[:40]: print(''.join(sorted(r['src'])),r['ko'][11:16],r['league'][:18],'|',r['home'][:20],'|',r['key'],'@%.2f'%r['odds'],'pM %.2f pI %.2f evM %+.3f evI %+.3f'%(r['pM'],r['pI'],r['evM'],r['evI']))
json.dump(ok,open(SP+'/acca_pool.json','w'),default=list)
print('--- near-pass (both models >= +0.0, one >= +0.02)')
ids={r['eid'] for r in ok}
near=[r for r in rows if r['eid'] not in ids and not r['veto'] and 1.25<=r['odds']<=3.0 and r['evM']>=0 and r['evI']>=0 and max(r['evM'],r['evI'])>=0.02 and min(r['pM'],r['pI'])>=0.45]
near.sort(key=lambda r:-(r['evM']+r['evI']))
for r in near[:15]: print(''.join(sorted(r['src'])),r['ko'][11:16],r['league'][:18],'|',r['home'][:20],'|',r['key'],'@%.2f'%r['odds'],'pM %.2f pI %.2f evM %+.3f evI %+.3f'%(r['pM'],r['pI'],r['evM'],r['evI']))
json.dump(near,open(SP+'/acca_near.json','w'),default=list)
