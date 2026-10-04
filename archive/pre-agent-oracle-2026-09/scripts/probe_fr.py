import io, re
from collections import Counter

SRC = r"C:\Users\HP PC\Downloads\oracle-top39-bets-2026-09-22.html"
s = io.open(SRC, encoding="utf-8", errors="replace").read()

tags = re.findall(r"<details[^>]*>", s)
c = Counter(tags)
for t, n in c.most_common(30):
    print(n, "|", t[:170])
print("---- summaries sample ----")
sums = re.findall(r"<summary[^>]*>(.{0,160})", s)
print("count", len(sums))
for x in sums[:20]:
    print("|", x.replace("\n", " ")[:160])
