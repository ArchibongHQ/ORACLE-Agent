import io, re, json
from collections import Counter

SRC = r"C:\Users\HP PC\Downloads\oracle-top39-bets-2026-09-22.html"
s = io.open(SRC, encoding="utf-8", errors="replace").read()
blocks = re.split(r'<details class="fr" id="fxr-', s)
print("blocks", len(blocks))

names = Counter()
subs = Counter()
first_names = []
n_json = 0
for i in range(2, len(blocks), 2):
    m = re.search(r'<script type="application/json" class="fr-rawjson-compact">(.*?)</script>', blocks[i], re.S)
    if not m:
        continue
    n_json += 1
    obj = json.loads(m.group(1))
    am = (obj.get("odds") or {}).get("allMarkets") or []
    for mk in am:
        nm = mk.get("name") or ""
        names[nm] += 1
        sp = mk.get("specifier")
        if sp:
            subs[sp] += 1
print("json blocks parsed:", n_json)
print("\n--- MARKET NAMES ---")
for nm, c in sorted(names.items()):
    print(f"{c:5d}  {nm}")
