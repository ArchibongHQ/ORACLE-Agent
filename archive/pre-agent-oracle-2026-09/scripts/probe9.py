import io, json, re
from collections import Counter

SRC = r"C:\Users\HP PC\Downloads\oracle-top39-bets-2026-09-22.html"
s = io.open(SRC, encoding="utf-8", errors="replace").read()
blocks = re.split(r'<details class="fr" id="fxr-', s)

xg_real = 0
stand_sample = None
ah_sample = None
stand_n = 0
comm_sample = None
goals_sample = None
for i in range(2, len(blocks), 2):
    m = re.search(r'<script type="application/json" class="fr-rawjson-compact">(.*?)</script>', blocks[i], re.S)
    if not m:
        continue
    o = json.loads(m.group(1))
    st = o.get("stats") or {}
    xg = st.get("xg") or {}
    if isinstance(xg, dict) and (xg.get("home") or xg.get("away")):
        xg_real += 1
    sd = st.get("standings")
    if sd and stand_sample is None:
        stand_sample = sd
        stand_n = 1
    ah = (o.get("odds") or {}).get("ah")
    if ah and ah_sample is None:
        ah_sample = ah
    if st.get("commentary") and comm_sample is None:
        comm_sample = st["commentary"]
    if st.get("goals") and goals_sample is None:
        goals_sample = st["goals"]

print("fixtures with real xg:", xg_real)
print("\n-- STANDINGS sample --")
print(json.dumps(stand_sample, indent=1)[:2500])
print("\n-- AH sample --")
print(json.dumps(ah_sample, indent=1)[:1200])
print("\n-- commentary sample --")
print(json.dumps(comm_sample, indent=1)[:600])
print("\n-- goals sample --")
print(json.dumps(goals_sample, indent=1)[:600])
