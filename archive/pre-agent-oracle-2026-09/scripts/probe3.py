import io, re, json

SRC = r"C:\Users\HP PC\Downloads\oracle-top39-bets-2026-09-22.html"
s = io.open(SRC, encoding="utf-8", errors="replace").read()

blocks = re.split(r'<details class="fr" id="fxr-', s)
for i in (1, 2, 3, 4):
    b = blocks[i]
    m = re.search(r'<script type="application/json" class="fr-rawjson-compact">(.*?)</script>', b, re.S)
    head = re.sub(r"\s+", " ", b[:200])
    print(f"--- block {i}: len={len(b)} rawjson={bool(m)}")
    print("    head:", head)

print("total rawjson blocks:", len(re.findall(r'class="fr-rawjson-compact"', s)))
print("total extra-pre:", len(re.findall(r'class="fr-extra-pre"', s)))
print("total market-row:", len(re.findall(r'class="fr-market-row"', s)))
