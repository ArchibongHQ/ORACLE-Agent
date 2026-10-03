"""Assemble and write the ORACLE goals report (Markdown, HTML, CSV)."""
import csv, io, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from oracle_goals_report import CSV, HT, MD, fx, rows
from oracle_goals_report2 import HEAD, ev_str, rationale, row_md, signals
from oracle_goals_html2 import write_html
from oracle_goals_thresholds import THRESH


def n_rec(r):
    rec = r.get("rec") or {}
    return sum(1 for k in ("o15", "o25", "ao3") if rec.get(k))


def goals_first_key(r):
    """Goals candidates first: recommendations, then best EV, then edge, then lambda."""
    evs = [v for v in (r["ev_o15"], r["ev_o25"], r["ev_ao3"]) if v is not None]
    return (-n_rec(r), -(max(evs) if evs else -9.0),
            -(r["o25"] - r["mk_o25"]), -r["lam"])


def main():
    thr = json.load(io.open(THRESH, encoding="utf-8"))
    g = thr["global"]
    ordered = sorted(rows, key=goals_first_key)
    t1 = [r for r in ordered if n_rec(r) == 3]
    t2 = [r for r in ordered if 0 < n_rec(r) < 3]

    core = sorted([r for r in rows if r["move"].startswith("=core")],
                  key=lambda r: -(max(r["ev_o25"] or -9, r["ev_ao3"] or -9)))
    avoid = sorted([r for r in rows if r["move"].startswith("trap")],
                   key=lambda r: (r["o25"] - r["mk_o25"]))[:5]
    push = [r for r in rows if "push-risk" in r["move"]]
    traps = [r for r in rows if "trap" in r["move"]]
    steam = [r for r in rows if "steam" in r["move"]]
    var = [r for r in rows if r["var_mult"] > 1.0]

    out = []
    w = out.append
    w("# ORACLE Goals Scan - 2026-09-22")
    w("")
    w(f"Fixtures analysed: **{len(rows)}**. Model: independent venue-split attack/defence ratings, "
      f"negative-binomial goal distribution, level-calibrated to each competition's own de-vigged total ladder.")
    w("")
    rec_o15 = sum(1 for r in rows if (r.get("rec") or {}).get("o15"))
    rec_o25 = sum(1 for r in rows if (r.get("rec") or {}).get("o25"))
    rec_ao = sum(1 for r in rows if (r.get("rec") or {}).get("ao3"))
    w("## Qualifying sets")
    w(f"- P(O1.5) >= floor {g['o15']}%: **{sum(1 for r in rows if r['o15'] >= g['o15'])} fixtures**")
    w(f"- P(O2.5) >= floor {g['o25']}%: **{sum(1 for r in rows if r['o25'] >= g['o25'])} fixtures**")
    w(f"- Asian Over 3.0 win-or-push >= 75%: **{sum(1 for r in rows if r['ao3_win'] + r['ao3_push'] >= 75)} fixtures**")
    w(f"- Directive recommendations (edge > 3pp AND P >= floor AND EV > 0): "
      f"O1.5 **{rec_o15}** · O2.5 **{rec_o25}** · AO3.0 win **{rec_ao}**")
    w(f"- All three goals markets recommended: **{len(t1)} fixtures**")
    w("")
    w("## Dynamic thresholds (calibrated, not fixed)")
    w("")
    w(f"- Defaults ({thr['defaults_src']}): O1.5 {thr['defaults']['o15']} / O2.5 {thr['defaults']['o25']} / "
      f"AO3.0 win {thr['defaults']['ao3_win']} -> blended floors: O1.5 {g['o15']} / O2.5 {g['o25']} / "
      f"AO3.0 win {g['ao3_win']}")
    w(f"- Rolling window ok: {thr['rolling_ok']} · CI widen: {thr['ci_widen']}")
    w(f"- {thr['note']}")
    for comp, c in sorted(thr["by_competition"].items(), key=lambda kv: -kv[1]["n"])[:8]:
        w(f"- {comp}: n={c['n']} rolling_n={c['rolling_n']} -> floors O1.5 {c['o15']} / "
          f"O2.5 {c['o25']} / AO3win {c['ao3_win']}")
    w("")
    w("## Main table - all fixtures, goals-first")
    w("")
    w(HEAD + "\n".join(row_md(r, i + 1) for i, r in enumerate(ordered)))
    w("")
    w(f"## Table 1 - all three goals markets recommended ({len(t1)} fixtures)")
    w("")
    w(HEAD + "\n".join(row_md(r, i + 1) for i, r in enumerate(t1)))
    w("")
    w(f"## Table 2 - at least one goals market recommended ({len(t2)} fixtures)")
    w("")
    w(HEAD + "\n".join(row_md(r, i + 1 + len(t1)) for i, r in enumerate(t2)))
    w("")
    w("## Summary")
    w("")
    w("### Top 3 core selections")
    for r in core[:3]:
        w(f"- **{r['fixture']}** ({r['competition']}) - λ {r['lam']:.2f} vs market {r['lam_mkt']:.2f}; "
          f"O2.5 {r['o25']:.1f}%; AO3.0 {r['ao3_win']:.1f}/{r['ao3_push']:.1f}/{r['ao3_loss']:.1f}; "
          f"EV {ev_str(r)}")
    w("")
    w("### Top 3 avoid selections")
    for r in avoid[:3]:
        w(f"- **{r['fixture']}** ({r['competition']}) - λ {r['lam']:.2f} vs market {r['lam_mkt']:.2f}; "
          f"O2.5 {r['o25']:.1f}% vs market {r['mk_o25']:.1f}%")
    w("")
    w(f"### Push-risk warnings ({len(push)} fixtures, |λ - 3.0| <= 0.30)")
    w(", ".join(f"{r['fixture']} (λ {r['lam']:.2f})" for r in push) or "none")
    w("")
    w(f"### Trap moves ({len(traps)})")
    w(", ".join(f"{r['fixture']} ({r['o25']-r['mk_o25']:+.0f}pp)" for r in traps) or "none")
    w("")
    w(f"### Steam moves ({len(steam)})")
    w(", ".join(f"{r['fixture']} (λ {r['lam']:.2f})" for r in steam) or "none")
    w("")
    w(f"### Variance-adjusted picks ({len(var)} fixtures)")
    w(", ".join(f"{r['fixture']} ({'youth ±8%' if r['ctype']['youth'] else 'women ±5%'}"
                f"{' + women ±5%' if r['ctype']['youth'] and r['ctype']['women'] else ''})" for r in var) or "none")
    w("")

    io.open(MD, "w", encoding="utf-8").write("\n".join(out))
    n_xg = sum(1 for f_ in fx.values() if (f_["stats"].get("xg") or {}).get("home"))
    n_av = sum(1 for f_ in fx.values() if (f_["stats"].get("availability") or {}).get("home"))
    n_ref = sum(1 for f_ in fx.values() if "referee" in (f_.get("statscoverage") or {}))
    data_note = (f"{len(rows)} fixtures scanned · xG present in {n_xg} · availability in {n_av} · "
                 f"referee flag in {n_ref} · weather and opening-line history absent slate-wide")
    write_html(ordered, t1, t2, core, avoid, push, traps, steam, var, thr, data_note)

    with io.open(CSV, "w", encoding="utf-8", newline="") as fh:
        wr = csv.writer(fh)
        wr.writerow(["fixture", "competition", "kickoff", "status", "lambda", "lambda_market", "lambda_team",
                     "P_O15", "P_O25", "AO3_win", "AO3_push", "AO3_loss", "mk_O15", "mk_O25", "mk_AO3_win",
                     "mk_AO3_push", "mk_AO3_loss", "price_O15", "price_O25", "price_AO3", "EV_O15", "EV_O25",
                     "EV_AO3", "move", "delta_pp", "emp_n", "emp_O25_hits", "emp_O30_hits", "quality", "w_model",
                     "var_mult", "clamp", "hist_gap", "signals", "rationale"])
        for r in ordered:
            o = r["observed"] or {}
            wr.writerow([r["fixture"], r["competition"], r["kickoff"], r["status"], r["lam"], r["lam_mkt"],
                         r["lam_model"], r["o15"], r["o25"], r["ao3_win"], r["ao3_push"], r["ao3_loss"],
                         r["mk_o15"], r["mk_o25"], r["mk_win"], r["mk_push"], r["mk_loss"], r["price_o15"],
                         r["price_o25"], r["price_ao3"], r["ev_o15"], r["ev_o25"], r["ev_ao3"], r["move"],
                         round(r["delta"], 2), o.get("n"), o.get("hits3"), o.get("hits4"), r["quality"],
                         r["w_model"], r["var_mult"], r["clamp"], r["hist_gap"], signals(r), rationale(r)])
    print("wrote", MD)
    print("wrote", CSV)
    print("T1:", len(t1), "T2:", len(t2), "core:", len(core), "avoid:", len(avoid),
          "push:", len(push), "trap:", len(traps), "steam:", len(steam), "var:", len(var),
          f"| recs: O1.5 {rec_o15} O2.5 {rec_o25} AO3 {rec_ao}")


if __name__ == "__main__":
    main()
