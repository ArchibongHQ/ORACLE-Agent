import io, json, re

SRC = r"C:\Users\HP PC\Downloads\oracle-top39-bets-2026-09-22.html"
s = io.open(SRC, encoding="utf-8", errors="replace").read()
blocks = re.split(r'<details class="fr" id="fxr-', s)

played_ok = 0
ah_ok = 0
goals_ok = 0
comm_ok = 0
sample_played = None
sample_ah = None
for i in range(2, len(blocks), 2):
    m = re.search(r'<script type="application/json" class="fr-rawjson-compact">(.*?)</script>', blocks[i], re.S)
    if not m:
        continue
    o = json.loads(m.group(1))
    st = o.get("stats") or {}
    sd = st.get("standings") or {}
    if isinstance(sd, dict):
        h = sd.get("home") or {}
        a = sd.get("away") or {}
        if (h.get("played") or 0) > 0 and (a.get("played") or 0) > 0:
            played_ok += 1
            if sample_played is None:
                sample_played = sd
    ah = (o.get("odds") or {}).get("ah")
    if ah:
        ah_ok += 1
        if sample_ah is None:
            sample_ah = ah
    if st.get("goals"):
        goals_ok += 1
    if st.get("commentary"):
        comm_ok += 1

print("standings played>0:", played_ok)
print("ah non-null:", ah_ok)
print("goals block:", goals_ok)
print("commentary:", comm_ok)
print("\nstandings sample:", json.dumps(sample_played))
print("\nah sample:", json.dumps(sample_ah)[:900])
