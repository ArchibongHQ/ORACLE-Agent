"""Thorough search for all 39 bet fixtures in today's sidecar with name variants."""
import json

d = json.load(open(".tmp/fixtures/sportybet_today.json", encoding="utf-8"))
evs = d["events"]

fixtures = [
    ("Maritimo", "Casa Pia", "maritimo", "casa pia"),
    ("Estrela", "Sporting", "estrela", "sporting"),
    ("PSV", "Fortuna Sittard", "psv", "fortuna"),
    ("AZ", "ADO Den Haag", "alkmaar", "ado"),
    ("Morocco", "South Africa", "morocco", "south africa"),
    ("New England", "Houston", "new england", "houston"),
    ("Orlando City", "Club Leon", "orlando", "leon"),
    ("St. Polten", "Sporting Cp", "polten", "sporting"),
    ("Juventus W", "Hammarby", "juventus", "hammarby"),
    ("Gillingham", "Luton", "gillingham", "luton"),
    ("Leyton Orient", "Oxford", "leyton", "oxford"),
    ("Stockport", "Doncaster", "stockport", "doncaster"),
    ("Frankfurt", "Malmo", "frankfurt", "malmo"),
    ("Salford", "Shrewsbury", "salford", "shrewsbury"),
    ("Swansea", "Birmingham", "swansea", "birmingham"),
    ("Rudes", "Osijek", "rudes", "osijek"),
    ("Hobro", "Gladsaxe", "hobro", "gladsaxe"),
    ("Njardvik", "Vestri", "njardvik", "vestri"),
    ("Wexford", "Athlone", "wexford", "athlon"),
    ("Dungannon", "Coleraine", "dungannon", "coleraine"),
    ("Viking", "Sarpsborg", "viking", "sarpsborg"),
    ("Pogon", "Motor Lublin", "pogon", "lublin"),
    ("Korona", "Legia", "korona", "legia"),
    ("Dundee", "Aberdeen", "dundee", "aberdeen"),
    ("Lausanne", "Young Boys", "lausanne", "young boys"),
    ("Montevideo", "Penarol", "montevideo", "penarol"),
    ("Metz", "Guingamp", "metz", "guingamp"),
    ("Montpellier", "Dijon", "montpellier", "dijon"),
    ("Rodez", "Laval", "rodez", "laval"),
    ("Buxton", "Hereford", "buxton", "hereford"),
    ("Kings Lynn", "Harborough", "kings lynn", "harborough"),
    ("Marine", "Macclesfield", "marine", "macclesfield"),
    ("Billericay", "Dover", "billericay", "dover"),
    ("Ashton", "Lancaster", "ashton", "lancaster"),
    ("Berkhamsted", "Havant", "berkhamsted", "havant"),
    ("Sholing", "Bath City", "sholing", "bath"),
    ("Uxbridge", "Chippenham", "uxbridge", "chippenham"),
    ("Ivory Coast", "Algeria", "ivory coast", "algeria"),
    ("Standard Liege", "Cercle Brugge", "standard", "cercle"),
]

for home, away, h_v, a_v in fixtures:
    matches = []
    for e in evs:
        eh = (e.get("home") or "").lower()
        ea = (e.get("away") or "").lower()
        if h_v in eh and a_v in ea:
            matches.append(f"{e.get('home')} v {e.get('away')} [{e.get('league')}]")
        if h_v in ea and a_v in eh:
            matches.append(f"{e.get('home')} v {e.get('away')} [{e.get('league')}] (REV)")
    if matches:
        print(f"{home} v {away}: {matches[:3]}")
    else:
        print(f"{home} v {away}: NOT FOUND")