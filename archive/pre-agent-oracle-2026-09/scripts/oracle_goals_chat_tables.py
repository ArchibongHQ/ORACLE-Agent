"""Emit the chat-ready tables for the response."""
import io, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from oracle_goals_report import fx, money, ou_sample, pct, signals
from oracle_goals_report2 import emp, ev_str

P = r"C:\Users\HP PC\Documents\ORACLE\oracle_goals_2026_09_22.json"
rows = json.load(io.open(P, encoding="utf-8"))
sh = {r["fixture"]: r for r in rows}
full = {f["teams"]: f for f in json.load(io.open(r"C:\Users\HP PC\Documents\ORACLE\oracle_fixtures_2026_09_22.json", encoding="utf-8"))}

ordered = sorted(rows, key=lambda r: -r["lam"])
t1 = [r for r in ordered if r["o15"] >= 75 and r["o25"] >= 75 and (r["ao3_win"] + r["ao3_push"]) >= 75]
t2 = [r for r in ordered if r["o15"] >= 75 and r not in t1]

print("### TABLE 1 (full columns) ###")
out1 = []
for i, r in enumerate(t1, 1):
    out1.append(f"| {i} | {r['fixture']} — {r['competition']} | {(r['kickoff'] or '')[-5:]} | {r['lam']:.2f} | "
                f"{r['o15']:.0f}% | {r['o25']:.0f}% | {r['ao3_win']:.1f}/{r['ao3_push']:.1f}/{r['ao3_loss']:.1f} | "
                f"{emp(r)} | `{r['move']}` | {ev_str(r)} |")

out2 = []
for i, r in enumerate(t2, 1):
    ev = f"{(r['ev_o25']*100):+.1f}%" if r["ev_o25"] is not None else "n/a"
    eva = f"{(r['ev_ao3']*100):+.1f}%" if r["ev_ao3"] is not None else "n/a"
    out2.append(f"| {i} | {r['fixture']} — {r['competition']} | {(r['kickoff'] or '')[-5:]} | {r['lam']:.2f} | "
                f"{r['o15']:.0f}% | {r['o25']:.0f}% | {r['ao3_win']:.1f}/{r['ao3_push']:.1f}/{r['ao3_loss']:.1f} | "
                f"{emp(r)} | `{r['move']}` | {ev} / {eva} |")

io.open(r"C:\Users\HP PC\Documents\ORACLE\tmp_chat_tables.txt", "w", encoding="utf-8").write(
    ("### TABLE 1 (full columns) ###\n" + "\n".join(out1) +
     "\n\n### TABLE 2 (compact) ###\n" + "\n".join(out2) +
     f"\n\n### TOTALS ###\nt1 {len(t1)} t2 {len(t2)} all_O15_ge75 {sum(1 for r in rows if r['o15'] >= 75)}\n"))
print("wrote tmp_chat_tables.txt", len(t1), len(t2))
