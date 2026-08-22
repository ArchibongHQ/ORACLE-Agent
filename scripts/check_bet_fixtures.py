"""Map the 39 user-specified bets to today's sidecar fixtures and check data coverage."""
import json

d = json.load(open(".tmp/fixtures/sportybet_today.json", encoding="utf-8"))
evs = d["events"]

bets = [
    ("Maritimo", "Casa Pia"),
    ("Estrela", "Sporting"),
    ("PSV", "Fortuna Sittard"),
    ("AZ", "ADO Den Haag"),
    ("Morocco", "South Africa"),
    ("New England", "Houston"),
    ("Orlando", "Leon"),
    ("St. Polten", "Sporting Cp"),
    ("Juventus", "Hammarby"),
    ("Gillingham", "Luton"),
    ("Leyton Orient", "Oxford"),
    ("Stockport", "Doncaster"),
    ("Frankfurt", "Malmo"),
    ("Salford", "Shrewsbury"),
    ("Swansea", "Birmingham"),
    ("Rudes", "Osijek"),
    ("Hobro", "Gladsaxe"),
    ("Njardvik", "Vestri"),
    ("Wexford", "Athlone"),
    ("Dungannon", "Coleraine"),
    ("Viking", "Sarpsborg"),
    ("Pogon", "Motor Lublin"),
    ("Korona", "Legia"),
    ("Dundee", "Aberdeen"),
    ("Lausanne", "Young Boys"),
    ("Montevideo", "Penarol"),
    ("Metz", "Guingamp"),
    ("Montpellier", "Dijon"),
    ("Rodez", "Laval"),
    ("Buxton", "Hereford"),
    ("Kings Lynn", "Harborough"),
    ("Marine", "Macclesfield"),
    ("Billericay", "Dover"),
    ("Ashton", "Lancaster"),
    ("Berkhamsted", "Havant"),
    ("Sholing", "Bath City"),
    ("Uxbridge", "Chippenham"),
    ("Ivory Coast", "Algeria"),
    ("Standard Liege", "Cercle Brugge"),
]


def norm(s):
    return s.lower().strip()


def find(home, away):
    nh, na = norm(home), norm(away)
    for e in evs:
        eh, ea = norm(e.get("home", "")), norm(e.get("away", ""))
        if (nh in eh or eh in nh) and (na in ea or ea in na):
            return e
        if (nh in ea or ea in nh) and (na in eh or eh in na):
            return e
    return None


found = 0
missing = []
for h, a in bets:
    e = find(h, a)
    if e:
        found += 1
        stats = e.get("stats") or {}
        odds = e.get("odds") or {}
        xg = e.get("xg")
        has_sc = bool(stats.get("scoringConceding"))
        has_ou = bool(stats.get("overunder"))
        has_h2h = bool(stats.get("h2h"))
        has_form = bool(stats.get("form"))
        has_goals = bool(stats.get("goals"))
        has_xg = bool(xg and (xg.get("home") or xg.get("away")))
        has_1x2 = bool(odds.get("1x2"))
        has_ou25 = bool(odds.get("ou25"))
        has_btts = bool(odds.get("btts"))
        has_dc = bool(odds.get("dc"))
        has_dnb = bool(odds.get("dnb"))
        print(
            f"{h} v {a} | {e.get('league')} | sc={has_sc} ou={has_ou} h2h={has_h2h} "
            f"form={has_form} goals={has_goals} xg={has_xg} | 1x2={has_1x2} ou25={has_ou25} "
            f"btts={has_btts} dc={has_dc} dnb={has_dnb}"
        )
    else:
        missing.append((h, a))

print(f"\nFound {found}/{len(bets)}")
print("Missing:", missing)