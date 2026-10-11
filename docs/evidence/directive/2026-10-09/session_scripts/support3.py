import json,sys,unicodedata
from datetime import datetime,timezone
sys.path.insert(0,'.')
from tools.oracle_engine import oracle_indep_run as R
SP=sys.argv[1]
evs=json.load(open('.tmp/fixtures/sportybet_today.json',encoding='utf-8'))['events']
now=datetime.now(timezone.utc)
def conv(e):
    m,s,sp=e['marketName'],e['selection'],e.get('specifier') or ''
    if m=='Over/Under' and s.startswith('Over') and sp in('total=1.5','total=2','total=2.5','total=3','total=3.5'): return ('Over/Under',s)
    if m=='Home Team Or Over X.5' and s=='Yes': return ('Home Team Or Over','Home or Over 2.5')
    if m=='Away Team Or Over X.5' and s=='Yes': return ('Away Team Or Over','Away or Over 2.5')
    if m in('Home To Win Either Half','Away To Win Either Half') and s=='Yes': return (m,'Yes')
    if m=='Handicap' and (s in('Away (+1.0)','Home (+1.0)') or s in('Away (+0.5)','Home (+0.5)','Away (-0.5)','Home (-0.5)','Home (-1.5)','Away (+1.5)','Home (+1.5)','Away (-1.5)')): return ('Asian Handicap',s.replace('.0',''))
    if m=='Draw No Bet': return ('Draw No Bet',s)
    if m=='1X2' and s in('Home','Draw','Away'): return ('1X2',s)
    if m=='2nd Half - 1X2' and s=='Draw': return ('2nd Half - 1X2',s)
    if m=='2nd Half - Draw No Bet': return ('2nd Half - Draw No Bet',s)
    return None
res=[]
for ev in evs:
    a=R.analyze_fixture(ev,now,keep_vetoed=True)
    if not a or a.get('status')!='ANALYZED': continue
    rows=[]
    for e in a['candidates']+a['vetoed_entries']:
        c=conv(e)
        if not c or e['bookOdds'] is None or e['signalsApplicable']<8: continue
        sup=[s for s in e['signals'] if s.get('supports') is True]; opp=[s for s in e['signals'] if s.get('supports') is False]
        rows.append(dict(cat=c[0],side=c[1],odds=e['bookOdds'],sup=e['signalsSupported'],app=e['signalsApplicable'],agr=e['signalAgreement'],w=e['weightedSupport'],
            opp=len(opp),why=[f"{s['label']}={s['value']}" for s in sup[:6]],against=[f"{s['label']}={s['value']}" for s in opp[:3]],mname=e['marketName'],spec=e.get('specifier') or '',msel=e['selection']))
    res.append(dict(eid=ev['eventId'],home=ev['home'],away=ev['away'],league=ev['league'],ko=ev['kickoff_utc'],rows=rows))
json.dump(res,open(SP+'/support_full.json','w'),default=float)
print(len(res),'fixtures analysed;',sum(len(r['rows']) for r in res),'scored market rows')
