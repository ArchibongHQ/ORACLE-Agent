"""Dark-theme HTML writer for the ORACLE goals report."""
import html as H
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from oracle_goals_report import HT, money, pct, signals
from oracle_goals_report2 import emp, ev_str, rationale

CSS = """body{margin:0;background:#0f1512;color:#e8efe9;font-family:-apple-system,"Segoe UI",Roboto,sans-serif;font-size:13px;line-height:1.45}
.wrap{max-width:1500px;margin:0 auto;padding:18px 14px 60px}
h1{font-size:22px;margin:0 0 4px;letter-spacing:-.01em}h2{font-size:16px;color:#57d8b4;margin:22px 0 6px}
h3{font-size:14px;color:#f0a94e;margin:16px 0 4px}
.sub{color:#8ea69c;font-family:ui-monospace,Consolas,monospace;font-size:12px;margin:0 0 14px}
table{border-collapse:collapse;width:100%;font-size:12px;font-variant-numeric:tabular-nums;margin:0 0 6px}
th{text-align:left;background:#1c2620;color:#8ea69c;font-family:ui-monospace,Consolas,monospace;font-size:10px;text-transform:uppercase;padding:7px 8px;border-bottom:1px solid #26332c}
td{padding:6px 8px;border-bottom:1px solid #26332c;vertical-align:top}
tr:nth-child(even){background:#161f1b}
.lg{color:#8ea69c;font-size:10.5px}
.mv{font-family:ui-monospace,Consolas,monospace;font-weight:700;color:#5aa9e6}
.ev{font-family:ui-monospace,Consolas,monospace}
.pill{display:inline-block;font-size:10px;padding:1px 6px;border-radius:999px;border:1px solid #26332c;background:#1c2620;margin:1px}
.sig{color:#8ea69c;font-size:11px}
.rat{max-width:430px}
.note{border-left:3px solid #f0a94e;background:#1c2620;border-radius:0 8px 8px 0;padding:9px 12px;margin:12px 0;font-size:12px;color:#c9d6cf}
.avoid{border-left-color:#c2453a}
.fg{display:inline-block;font-size:9px;padding:0 4px;border-radius:999px;background:#1d3a2a;color:#57d8b4;margin-right:3px;font-weight:700}
.fr{display:inline-block;font-size:9px;padding:0 4px;border-radius:999px;background:#3a1d1d;color:#e08a80;margin-right:3px;font-weight:700}"""


def rows_html(items, start=1):
    out = []
    for i, r in enumerate(items, start):
        ng, nr = len(r.get("flags_green") or []), len(r.get("flags_red") or [])
        pills = ""
        if ng:
            pills += f"<span class='fg' title='{H.escape(' | '.join(r['flags_green']))}'>+{ng}G</span>"
        if nr:
            pills += f"<span class='fr' title='{H.escape(' | '.join(r['flags_red']))}'>-{nr}R</span>"
        sig = (pills + " " if pills else "") + H.escape(signals(r))
        out.append(
            "<tr><td>{i}</td><td><b>{fx}</b><br><span class='lg'>{lg}</span></td><td>{ko}</td>"
            "<td>{lam:.2f}</td><td>{o15}</td><td>{o25}</td>"
            "<td>{w} / {p} / {l}</td><td class='sig'>{sig}</td>"
            "<td class='mv'>{mv}</td><td class='ev'>{ev}</td><td class='rat'>{rat}</td></tr>".format(
                i=i, fx=H.escape(r["fixture"]), lg=H.escape(r["competition"]),
                ko=(r["kickoff"] or "")[-5:], lam=r["lam"], o15=pct(r["o15"]), o25=pct(r["o25"]),
                w=pct(r["ao3_win"]), p=pct(r["ao3_push"]), l=pct(r["ao3_loss"]),
                sig=sig, mv=r["move"], ev=ev_str(r),
                rat=H.escape(rationale(r))))
    return "\n".join(out)


TBL = ("<table><thead><tr><th>#</th><th>Fixture &amp; League</th><th>KO</th><th>\u03bb</th><th>P(O1.5)</th>"
       "<th>P(O2.5)</th><th>AO3.0 W/P/L</th><th>Signals</th><th>Move</th>"
       "<th>EV</th><th>Rationale</th></tr></thead><tbody>{}</tbody></table>")
