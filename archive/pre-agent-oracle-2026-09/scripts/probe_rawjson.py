import io, re, json

SRC = r"C:\Users\HP PC\Downloads\oracle-top39-bets-2026-09-22.html"
s = io.open(SRC, encoding="utf-8", errors="replace").read()

# isolate fixture blocks
blocks = re.split(r'<details class="fr" id="fxr-', s)
print("blocks", len(blocks))

# find the raw json script inside the 1st fixture block
b = blocks[1]
m = re.search(r'<script type="application/json" class="fr-rawjson-compact">(.*?)</script>', b, re.S)
print("has rawjson:", bool(m))
if m:
    raw = m.group(1)
    print("rawjson chars:", len(raw))
    obj = json.loads(raw)
    print("TOP KEYS:", list(obj.keys()))
    for k, v in obj.items():
        if isinstance(v, dict):
            print(f"  {k}: dict keys={list(v.keys())[:25]}")
        elif isinstance(v, list):
            print(f"  {k}: list len={len(v)} first={json.dumps(v[0])[:200] if v else None}")
        else:
            print(f"  {k}: {json.dumps(v)[:200]}")
    io.open(r"C:\Users\HP PC\Documents\ORACLE\tmp_raw1.json", "w", encoding="utf-8").write(json.dumps(obj, indent=1)[:60000])
