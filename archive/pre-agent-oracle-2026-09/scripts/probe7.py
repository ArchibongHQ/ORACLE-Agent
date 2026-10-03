import io, json, re
from collections import Counter

F = r"C:\Users\HP PC\Documents\ORACLE\oracle_fixtures_2026_09_22.json"
fx = json.load(io.open(F, encoding="utf-8"))
print("fixtures:", len(fx))

stats_keys = Counter()
sc_keys = Counter()
sc_vals = Counter()
for f in fx:
    for k, v in (f["stats"] or {}).items():
        if v not in (None, [], {}, "None"):
            stats_keys[k] += 1
    for k, v in (f["statscoverage"] or {}).items():
        sc_keys[k] += 1
        sc_vals[f"{k}={json.dumps(v)[:40]}"] += 1

print("\n-- non-empty stats keys --")
for k, c in stats_keys.most_common():
    print(f"{c:5d}  {k}")

print("\n-- statscoverage counts --")
for k, c in sc_keys.most_common():
    print(f"{c:5d}  {k}")

print("\n-- statscoverage values (top 40) --")
for k, c in sc_vals.most_common(40):
    print(f"{c:5d}  {k}")

print("\n-- competitions --")
comps = Counter(f["competition"] for f in fx)
for k, c in comps.most_common():
    print(f"{c:5d}  {k}")

print("\n-- statuses --")
print(Counter(f["status"] for f in fx))
print("\n-- engine statuses --")
print(Counter(f["engine"]["engine_status"] for f in fx))
print("\n-- engine tiers --")
print(Counter(f["engine"]["engine_tier"] for f in fx))
