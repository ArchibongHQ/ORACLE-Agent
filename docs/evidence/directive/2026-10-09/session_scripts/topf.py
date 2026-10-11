import json,sys,subprocess,os
SP=sys.argv[1]
good=[o for o in json.load(open(SP+'/support_all.json')) if o['agr']>=0.85]
TIER=lambda o: 1 if any(t in o['league'].lower() for t in ('eerste divisie','eliteserien','ligue 2','bundesliga','eredivisie','challenge league','pro league')) else 0
good.sort(key=lambda o:(-o['agr'],-o['w'],-TIER(o),-o['odds']))
bl=set()
for it in range(6):
    legs=[o for o in good if o['eid'] not in bl][:39]
    json.dump(legs,open(SP+'/legs_f.json','w'))
    out=subprocess.run(['node',SP+'/bookC.mjs',SP,'legs_f.json','bookF_result.json'],capture_output=True,text=True).stdout.strip().splitlines()[-1]
    r=json.load(open(SP+'/bookF_result.json'))
    live={b['pick']['home']:float(b['odds']) for b in r['res']['bookedLegs']}
    bad=[l for l in legs if l['home'] not in live or live[l['home']]<1.20]
    print(it,out[:120],'bad',[(l['home'],live.get(l['home'])) for l in bad])
    if not bad: break
    bl|={l['eid'] for l in bad}
