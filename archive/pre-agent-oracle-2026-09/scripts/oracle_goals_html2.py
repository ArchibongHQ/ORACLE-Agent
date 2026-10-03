"""HTML report body for the ORACLE goals scan."""
import html as H
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from oracle_goals_report import HT
from oracle_goals_html import CSS, TBL, rows_html
from oracle_goals_report2 import ev_str



def write_html(ordered, t1, t2, core, avoid, push, traps, steam, var, thr, data_note):
    g = thr["global"]
    p = []
    p.append("<!doctype html><html lang='en'><head><meta charset='utf-8'>"
             "<meta name='viewport' content='width=device-width,initial-scale=1'>"
             "<title>ORACLE Goals Scan</title><style>" + CSS + "</style></head><body><div class='wrap'>")
    p.append("<h1>ORACLE Goals Scan</h1>")
    p.append("<p class='sub'>" + H.escape(data_note) + " · independent venue-split attack/defence model · "
             "negative-binomial goal distribution · level-calibrated to each competition's de-vigged total ladder</p>")
    p.append("<div class='note'><b>Method.</b> λ comes from team scoring and conceding rates in the correct venue "
             "context (season rows, last-5 logs, shot tempo, head-to-head, rest days, competition type), blended with "
             "the market's own de-vigged total ladder. Asian Over 3.0 is always split into win / push / loss. "
             "Recommendation gate: P(model) &gt; P(implied) + 3pp AND P &gt;= floor AND EV &gt; 0. "
             "Confidence is reduced where payload blocks are absent.</div>")
    p.append("<div class='note'><b>Dynamic thresholds.</b> Defaults (" + H.escape(thr["defaults_src"]) + "): "
             f"O1.5 {thr['defaults']['o15']}% · O2.5 {thr['defaults']['o25']}% · AO3.0 win {thr['defaults']['ao3_win']}% - "
             f"blended floors: O1.5 {g['o15']}% · O2.5 {g['o25']}% · AO3.0 win {g['ao3_win']}%. "
             f"Rolling window ok: {thr['rolling_ok']} · CI widen: {thr['ci_widen']}.</div>")
    p.append("<h2>Qualifying sets</h2>")
    rec = lambda k: sum(1 for r in ordered if (r.get("rec") or {}).get(k))
    p.append("<p><span class='pill'>P(O1.5) &gt;= floor {0}%: {1}</span>"
             "<span class='pill'>P(O2.5) &gt;= floor {2}%: {3}</span>"
             "<span class='pill'>AO3.0 W+P &gt;= 75%: {4}</span></p>".format(
                 g["o15"], sum(1 for r in ordered if r["o15"] >= g["o15"]),
                 g["o25"], sum(1 for r in ordered if r["o25"] >= g["o25"]),
                 sum(1 for r in ordered if r["ao3_win"] + r["ao3_push"] >= 75)))
    p.append("<p><span class='pill'>Directive recs O1.5: {}</span><span class='pill'>O2.5: {}</span>"
             "<span class='pill'>AO3.0 win: {}</span><span class='pill'>All three: {}</span></p>".format(
                 rec("o15"), rec("o25"), rec("ao3"), len(t1)))
    p.append("<h2>Main table - all fixtures, goals-first</h2>")
    p.append(TBL.format(rows_html(ordered)))
    p.append("<h2>Table 1 - all three goals markets recommended</h2>")
    p.append(TBL.format(rows_html(t1)))
    p.append("<h2>Table 2 - at least one goals market recommended</h2>")
    p.append(TBL.format(rows_html(t2, len(t1) + 1)))
    p.append("<h2>Summary</h2>")
    p.append("<h3>Top 3 core selections</h3><ul>" + "".join(
        "<li><b>%s</b> (%s) - lambda %.2f vs market %.2f; EV %s</li>" % (
            H.escape(r["fixture"]), H.escape(r["competition"]), r["lam"], r["lam_mkt"], ev_str(r))
        for r in core[:3]) + "</ul>")
    p.append("<h3>Top 3 avoid selections</h3><ul>" + "".join(
        "<li><b>%s</b> (%s) - lambda %.2f vs market %.2f; O2.5 %.1f%% vs %.1f%%</li>" % (
            H.escape(r["fixture"]), H.escape(r["competition"]), r["lam"], r["lam_mkt"], r["o25"], r["mk_o25"])
        for r in avoid[:3]) + "</ul>")
    p.append("<h3>Push-risk warnings (%d)</h3><p class='sig'>%s</p>" % (
        len(push), H.escape(", ".join(f"{r['fixture']} (lambda {r['lam']:.2f})" for r in push))))
    p.append("<h3>Trap moves (%d)</h3><p class='sig'>%s</p>" % (
        len(traps), H.escape(", ".join(f"{r['fixture']} ({r['o25']-r['mk_o25']:+.0f}pp)" for r in traps))))
    p.append("<h3>Steam moves (%d)</h3><p class='sig'>%s</p>" % (
        len(steam), H.escape(", ".join(f"{r['fixture']} (lambda {r['lam']:.2f})" for r in steam))))
    p.append("<h3>Variance-adjusted (%d)</h3><p class='sig'>%s</p>" % (
        len(var), H.escape(", ".join(
            f"{r['fixture']} ({'youth' if r['ctype']['youth'] else 'women'})" for r in var))))
    p.append("</div></body></html>")
    io.open(HT, "w", encoding="utf-8").write("\n".join(p))
    print("wrote", HT)
