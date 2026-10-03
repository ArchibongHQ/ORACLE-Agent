import io, re, json
from collections import Counter

SRC = r"C:\Users\HP PC\Downloads\oracle-top39-bets-2026-09-22.html"
s = io.open(SRC, encoding="utf-8", errors="replace").read()
blocks = re.split(r'<details class="fr" id="fxr-', s)

out_specs = Counter()
team_specs = Counter()
sample = []
for i in range(2, len(blocks), 2):
    m = re.search(r'<script type="application/json" class="fr-rawjson-compact">(.*?)</script>', blocks[i], re.S)
    if not m:
        continue
    obj = json.loads(m.group(1))
    for mk in (obj.get("odds") or {}).get("allMarkets") or []:
        nm = mk.get("name") or ""
        sp = mk.get("specifier") or ""
        if nm == "Over/Under":
            out_specs[sp] += 1
            if len(sample) < 6:
                sample.append(mk)
        elif nm in ("Home O/U", "Away O/U", "1st Half - Over/Under", "2nd Half - Total"):
            team_specs[f"{nm} :: {sp}"] += 1

print("=== Over/Under specifiers ===")
for k, v in sorted(out_specs.items()):
    print(f"{v:5d}  {k}")
print("\n=== team/half total specifiers (top 40) ===")
for k, v in team_specs.most_common(40):
    print(f"{v:5d}  {k}")
print("\n=== sample Over/Under markets ===")
for mk in sample:
    print(json.dumps(mk)[:600])
    print()
