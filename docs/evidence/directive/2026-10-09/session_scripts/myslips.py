import json,sys,subprocess
SP=sys.argv[1]
D=json.load(open(SP+'/myindep.json'))
rk=lambda x:(len(x['best']['sup']),len(x['best']['sup'])/len(x['best']['app']),x['best']['edge'],x['best']['p'])
strong=sorted([x for x in D['out'] if x['tier']=='STRONG'],key=rk,reverse=True)
def leg(x,c=None):
    c=c or x['best']
    return dict(eid=x['eid'],home=x['home'],away=x['away'],league=x['league'],ko=x['ko'],cat=c['cat'],side=c['side'],odds=c['odds'],p=c['p'],fair=c['fair'],sup=c['sup'],app=c['app'],opp=c['opp'],per=c['per'],gr=x['goalrich'],thin=x['thin'],fams=x['fams'])
GOALCATS={'Over/Under','Home Team Or Over','Away Team Or Over','Both Halves Under 1.5'}
goals=[]
for x in D['out']:
    gc=[c for c in x['allc'] if 'off' in c and c['cat'] in GOALCATS and len(c['sup'])>=3 and not c['opp'] and c['edge']>=0.03 and abs(c['edge'])<=0.15 and c['p']>=0.5]
    if gc: goals.append(leg(x,max(gc,key=lambda c:(len(c['sup']),c['edge'],c['p']))))
goals.sort(key=lambda l:(len(l['sup']),l['p']-l['fair']),reverse=True)
pool=[leg(x) for x in strong]
EXP={'Over/Under':'Over/Under','Home Team Or Over':'Home Team or Over','Away Team Or Over':'Away or Over','Home To Win Either Half':'Win Either Half','Away To Win Either Half':'Win Either Half','Both Halves Under 1.5':'Both Halves','Draw No Bet':'Draw No Bet','1X2':'1X2','Double Chance':'Double Chance','2nd Half - 1X2':'2nd Half - 1X2','2nd Half - Double Chance':'2nd Half - Double Chance'}
def book(name,ranked,cap=None):
    bl=set()
    for it in range(8):
        cur=[l for l in ranked if l['eid'] not in bl]
        if cap: cur=cur[:cap]
        json.dump(cur,open(f'{SP}/legs_my_{name}.json','w'))
        subprocess.run(['node',SP+'/bookC.mjs',SP,f'legs_my_{name}.json',f'book_my_{name}.json'],capture_output=True,text=True)
        r=json.load(open(f'{SP}/book_my_{name}.json'))
        bk={(b['pick']['home'],b['pick']['away']):b for b in r['res']['bookedLegs']}
        bad=[]
        for l in cur:
            b=bk.get((l['home'],l['away']))
            if not b: bad.append((l,'unbookable')); continue
            lo=float(b['odds']); l['live']=lo; l['bound']=f"{b['sportyMarket']} / {b['selectionLabel']}"
            if lo<1.25 or lo<0.96*l['odds']: bad.append((l,f'price moved {l["odds"]}->{lo}'))
            elif not b['sportyMarket'].startswith(EXP[l['cat']]): bad.append((l,'WRONG MARKET BOUND '+l['bound']))
        if not bad:
            return dict(code=r['res']['code'],odds=r['res']['totalOdds'],legs=cur)
        for l,why in bad: print(f'  [{name}] drop {l["home"]} {l["cat"]} {l["side"]}: {why}')
        bl|={l['eid'] for l,_ in bad}
res={}
res['ALL']=book('ALL',pool)
res['ACCA39']=book('ACCA39',pool,39)
bank=[l for l in pool if l['p']>=0.70 and len(l['sup'])==len(l['app']) and not l['thin'] and l['odds']<=1.65]
bank.sort(key=lambda l:(len(l['sup']),l['p']),reverse=True)
res['BANKERS']=book('BANKERS',bank,6)
res['GOALS']=book('GOALS',goals)
res['GOALRICH']=book('GOALRICH',[l for l in pool if l['gr']])
for k,v in res.items(): print(k, v and (v['code'],len(v['legs']),round(v['odds'],2)))
json.dump(res,open(SP+'/my_codes.json','w'),default=float)
