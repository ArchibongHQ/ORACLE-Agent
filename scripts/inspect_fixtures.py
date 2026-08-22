"""Inspect odds + stats structure for the found fixtures."""
import json

d = json.load(open(".tmp/fixtures/sportybet_today.json", encoding="utf-8"))
evs = d["events"]

targets = [
    ("Maritimo Madeira", "Casa Pia Lisbon"),
    ("Estrela Amadora", "Sporting"),
    ("PSV Eindhoven", "Fortuna Sittard"),
    ("Alkmaar", "ADO Den Haag"),
    ("Morocco", "South Africa"),
    ("New England Revolution", "Houston Dynamo"),
    ("SKN St. Polten W", "Sporting Cp"),
    ("Juventus Turin W", "Hammarby IF"),
    ("Gillingham FC", "Luton"),
    ("Leyton Orient London", "Oxford United"),
    ("Stockport County FC", "Doncaster Rovers"),
    ("Eintracht Frankfurt", "Malmo FF"),
    ("Salford City", "Shrewsbury Town"),
    ("Swansea City", "Birmingham City"),
    ("Viking FK", "Sarpsborg 08"),
    ("Dundee FC", "Aberdeen"),
    ("Metz", "EA Guingamp"),
    ("Montpellier", "Dijon"),
    ("Rodez Aveyron Football", "Stade Lavallois MFC"),
    ("Ivory Coast", "Algeria"),
    ("Standard Liege", "Cercle Brugge"),
]


def find(home, away):
    for e in evs:
        eh, ea = (e.get("home") or "").lower(), (e.get("away") or "").lower()
        if home.lower() in eh and away.lower() in ea:
            return e
        if home.lower() in ea and away.lower() in eh:
            return e
    return None


for h, a in targets:
    e = find(h, a)
    if not e:
        print(f"--- {h} v {a}: NOT FOUND")
        continue
    odds = e.get("odds") or {}
    stats = e.get("stats") or {}
    print(f"=== {e.get('home')} v {e.get('away')} [{e.get('league')}] ===")
    print("  odds keys:", list(odds.keys()))
    print(f"  1x2: {odds.get('1x2')}")
    print(f"  ou15: {odds.get('ou15')}  ou25: {odds.get('ou25')}  ou35: {odds.get('ou35')}")
    print(f"  btts: {odds.get('btts')}")
    print(f"  dc: {odds.get('dc')}")
    print(f"  dnb: {odds.get('dnb')}")
    print(f"  ah: {odds.get('ah')}")
    half = odds.get("half") or {}
    if half:
        print(f"  half keys: {list(half.keys())}")
        weh = half.get("win_either_half")
        if weh:
            print(f"    win_either_half: {weh}")
    print(f"  stats keys: {list(stats.keys())}")
    sc = stats.get("scoringConceding")
    if sc:
        print(f"    scoringConceding home: {sc.get('home')}")
        print(f"    scoringConceding away: {sc.get('away')}")
    ou = stats.get("overunder")
    if ou:
        print(f"    overunder home: {ou.get('home')}")
        print(f"    overunder away: {ou.get('away')}")
    goals = stats.get("goals")
    if goals:
        print(f"    goals home: {goals.get('home')}")
        print(f"    goals away: {goals.get('away')}")
    form = stats.get("form")
    if form:
        print(f"    form home: {form.get('home')}")
        print(f"    form away: {form.get('away')}")
    h2h = stats.get("h2h")
    if h2h:
        print(f"    h2h total: {h2h.get('total')} matches: {len(h2h.get('matches') or [])}")
    xg = e.get("xg")
    if xg:
        print(f"    xg home: {xg.get('home')}")
        print(f"    xg away: {xg.get('away')}")
    print()