import io, re, json

SRC = r"C:\Users\HP PC\Downloads\oracle-top39-bets-2026-09-22.html"
s = io.open(SRC, encoding="utf-8", errors="replace").read()
blocks = re.split(r'<details class="fr" id="fxr-', s)

b = blocks[2]
m = re.search(r'<script type="application/json" class="fr-rawjson-compact">(.*?)</script>', b, re.S)
obj = json.loads(m.group(1))
print("TOP KEYS:", list(obj.keys()))
for k, v in obj.items():
    if isinstance(v, dict):
        print(f"\n== {k} (dict, {len(v)} keys): {list(v.keys())[:40]}")
    elif isinstance(v, list):
        print(f"\n== {k} (list, {len(v)}): {json.dumps(v[:2])[:400]}")
    else:
        print(f"\n== {k}: {json.dumps(v)[:300]}")

od = obj.get("odds")
if isinstance(od, dict):
    ks = list(od.keys())
    print("\n\nODDS KEYS COUNT", len(ks))
    for k in ks:
        print("   ", k, "->", json.dumps(od[k])[:160])
io.open(r"C:\Users\HP PC\Documents\ORACLE\tmp_raw1.json", "w", encoding="utf-8").write(json.dumps(obj, indent=1))
