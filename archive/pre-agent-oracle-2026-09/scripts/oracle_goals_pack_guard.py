"""Guard: every fixture named in the must-bet pack must exist in the extracted slate.
Fails loudly on any mismatch. Run after oracle_goals_mustbet_write.py."""
import io, json, os, re, sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MD = os.path.join(BASE, "oracle_mustbets_2026_09_22.md")
FX = os.path.join(BASE, "oracle_fixtures_2026_09_22.json")

slate = {f["slug"]: f for f in json.load(open(FX, encoding="utf-8"))}
teams = set()
for f in slate.values():
    if f["teams"]:
        teams.add(f["teams"].strip().lower())
        for side in f["teams"].split(" v "):
            if side.strip():
                teams.add(side.strip().lower())

def on_slate(name):
    n = name.strip().lower()
    return n in teams

text = io.open(MD, encoding="utf-8").read()
# capture fixture names from table rows: | n | <fixture> | ...
named = re.findall(r"^\|\s*\d+\s*\|\s*([^|]+?)\s*\|", text, re.M)
named += re.findall(r"^- \*\*(.+?)\*\* \(", text, re.M)  # rationale bullets
named = [n for n in named if "Fixture" not in n]

bad = []
for n in named:
    if not on_slate(n):
        bad.append(n)

print(f"pack rows checked: {len(set(named))}")
if bad:
    print("FAIL - not in today's slate:")
    for b in sorted(set(bad)):
        print("  -", b)
    sys.exit(1)
print("PASS - every fixture in the pack is on today's 143-fixture slate")
