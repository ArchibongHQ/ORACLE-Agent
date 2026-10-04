"""Seed 09-29 settlement ledger from owner-graded results (official-source scores
as supplied by owner 2026-09-30; #21 conflict resolved to latest 1-3 Won;
#13/#19/#33 pending/void). Never backfilled from memory."""
import json
from pathlib import Path

rows = [
 # name, league, market, odds, model, devig, ev, corr, result, score
 ("Gateshead v Altrincham","National League","FH Over 0.5",1.28,0.893,0.726,0.143,7,"W","0-1 FH"),
 ("Hartlepool v Harrogate","National League","FH Over 0.5",1.31,0.830,0.710,0.088,7,"L","0-1 FH"),
 ("AFC Emley v Workington","Northern Premier Premier","DNB Away",1.61,0.856,0.570,0.378,6,"W","1-3"),
 ("Forest Green v Wealdstone","National League","Away Over 0.5",1.32,0.861,0.701,0.137,6,"W","1-1"),
 ("Saudi Arabia v Iraq","Gulf Cup","Home Over 0.5",1.30,0.856,0.711,0.113,6,"W","2-0"),
 ("Alfreton v Guiseley","Northern Premier Premier","Over 1.5",1.21,0.884,0.758,0.069,6,"L","1-0"),
 ("Iceland v Switzerland","U21 Euro Qual","FH Over 0.5",1.32,0.803,0.694,0.060,6,"W","5-1 FH"),
 ("Woking v Solihull","National League","Over 1.5",1.18,0.872,0.799,0.029,6,"W","2-4"),
 ("Gabon v Niger","AFCON Qual","Away Over 0.5",1.82,0.884,0.513,0.608,5,"L","2-0"),
 ("Czechia v England","UEFA Nations League","Home Over 0.5",1.89,0.843,0.504,0.593,5,"L","0-2"),
 ("Finland v Belarus","UEFA Nations League","SH Home Over 0.5",1.56,0.805,0.601,0.256,5,"L","0-0"),
 ("Liberia v Mali","AFCON Qual","FH Over 0.5",1.46,0.806,0.645,0.177,5,"L","0-1 FH"),
 ("Boston River v Albion","Tercera Reserves","Over 1.5",1.27,0.915,0.724,0.163,5,"U",None),
 ("Whitby v Lancaster","Northern Premier Premier","Over 1.5",1.23,0.915,0.745,0.126,5,"W","1-2"),
 ("Germany v Italy","U20 Friendly","Home Over 0.5",1.13,0.955,0.821,0.079,5,"W","3-0"),
 ("Halesowen v Rushall","Southern Prem Central","Over 1.5",1.20,0.893,0.765,0.071,5,"L","1-0"),
 ("Yeovil v Worthing","National League","Away Over 0.5",1.24,0.863,0.744,0.070,5,"W","1-1"),
 ("Ilkeston v Warrington","Northern Premier Premier","Over 1.5",1.21,0.874,0.758,0.058,5,"W","1-2"),
 ("Alvechurch v Stourbridge","Southern Prem Central","Over 1.5",1.22,0.853,0.752,0.041,5,"U",None),
 ("Huesca v Osasuna","Copa Reina","Over 1.5",1.17,0.876,0.782,0.025,5,"L","0-1"),
 ("Chertsey v Poole","Southern Prem South","Over 1.5",1.17,0.875,0.782,0.024,5,"W","1-3"),
 ("Odense Q v AGF","A Liga Women","Over 1.5",1.23,0.829,0.745,0.019,5,"L","1-0"),
 ("Sholing v Berkhamsted","Southern Prem South","Over 1.5",1.25,0.801,0.737,0.001,5,"W","2-0"),
 ("Serbia v Hungary","U19 Friendly","DNB Away",2.35,0.830,0.387,0.950,4,"W","0-4"),
 ("Uganda v Libya","AFCON Qual","Away Over 0.5",1.69,0.868,0.554,0.467,4,"L","1-0"),
 ("Jitex v Vittsjo","Svenska Cup Women","Home Over 0.5",1.60,0.865,0.562,0.383,4,"W","1-5"),
 ("Luxembourg v Iceland","UEFA Nations League","DC 1X",1.64,0.835,0.568,0.370,4,"L","0-3"),
 ("Maldon v Cray","Isthmian Prem","Over 2.5",1.52,0.837,0.602,0.273,4,"L","0-0"),
 ("Hanworth v Chichester","Southern Prem South","Over 2.5",1.51,0.837,0.609,0.264,4,"W","2-1"),
 ("Benin v Mauritania","AFCON Qual","Away Over 0.5",1.53,0.817,0.611,0.250,4,"W","2-1"),
 ("Dulwich v Aveley","Isthmian Prem","Over 2.5",1.51,0.826,0.609,0.248,4,"L","0-0"),
 ("Cape Verde v Rwanda","AFCON Qual","FH Over 0.5",1.47,0.833,0.643,0.225,4,"W","1-2 FH"),
 ("Wimborne v Yate","Southern Prem South","Over 1.5",1.28,0.915,0.717,0.172,4,"U",None),
 ("Bulgaria v Estonia","UEFA Nations League","SH Over 0.5",1.34,0.871,0.717,0.167,4,"L","0-0"),
 ("Linkopings v Norrkoping","Svenska Cup Women","Home Over 0.5",1.37,0.850,0.659,0.165,4,"W","2-3"),
 ("Moldova v Faroe","UEFA Nations League","DC X2",1.41,0.820,0.672,0.156,4,"W","1-1"),
 ("Oman v Kuwait","Gulf Cup","Over 1.5",1.34,0.834,0.698,0.117,4,"W","3-1"),
 ("Burundi v Algeria","AFCON Qual","SH Over 0.5",1.25,0.873,0.752,0.091,4,"W","2-2"),
 ("Poland v Czechia","U20 Friendly","Away Over 0.5",1.33,0.817,0.700,0.087,4,"L","2-0"),
]
out = []
for name, league, market, odds, model, devig, ev, corr, res, score in rows:
    profit = None
    if res == "W":
        profit = round(odds - 1, 3)
    elif res == "L":
        profit = -1.0
    out.append({"date": "2026-09-29", "fixture": name, "league": league,
                "market": market, "odds_publish": odds, "model_prob": model,
                "devig_prob": devig, "ev": ev, "corr": corr,
                "result": res, "score": score, "profit": profit,
                "source": "owner-graded 2026-09-30"})
Path("scripts/oracle_settlement_2026-09-29.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
w = sum(1 for r in out if r["result"] == "W")
l = sum(1 for r in out if r["result"] == "L")
net = round(sum(r["profit"] for r in out if r["profit"] is not None), 2)
print(f"W={w} L={l} U={sum(1 for r in out if r['result']=='U')} net={net} roi={net/(w+l):.3f}")
