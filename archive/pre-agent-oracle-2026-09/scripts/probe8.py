import io, json, re
from collections import Counter

SRC = r"C:\Users\HP PC\Downloads\oracle-top39-bets-2026-09-22.html"
s = io.open(SRC, encoding="utf-8", errors="replace").read()
blocks = re.split(r'<details class="fr" id="fxr-', s)

statkeys = Counter()
extrakeys = Counter()
oddskeys = Counter()
h2h_n = Counter()
for i in range(2, len(blocks), 2):
    m = re.search(r'<script type="application/json" class="fr-rawjson-compact">(.*?)</script>', blocks[i], re.S)
    if not m:
        continue
    o = json.loads(m.group(1))
    for k, v in (o.get("stats") or {}).items():
        if v not in (None, [], {}):
            statkeys[k] += 1
    for k in (o.get("odds") or {}).keys():
        oddskeys[k] += 1

# extra_pre keys from main blocks
for i in range(1, len(blocks), 2):
    for k in re.findall(r'<summary>([^<]*?)</summary><pre class="fr-extra-pre">', blocks[i]):
        extrakeys[k] += 1

print("-- raw stats keys (non-empty) --")
for k, c in statkeys.most_common():
    print(f"{c:5d}  {k}")
print("\n-- odds keys --")
for k, c in oddskeys.most_common():
    print(f"{c:5d}  {k}")
print("\n-- extra_pre keys --")
for k, c in extrakeys.most_common():
    print(f"{c:5d}  {k}")
