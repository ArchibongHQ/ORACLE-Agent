"""Render the ORACLE Top-39 value-picks dashboard HTML from the runner's JSON.

Usage (PowerShell, from repo root):
    python packages/runtime/scripts/render_top39_html.py 2026-08-07

Reads .tmp/top39_final_{date}.json and writes
.tmp/reports/oracle-top39-bets-{date}.html.

Supports BOTH the deterministic TS runner output (top39 array) and the
holistic analyze_bets.py output (selectedTop39 + verdictTable + classification +
overallScore + occamPenalty + insurance-market focus). The renderer detects the
shape and renders the appropriate columns.
"""
import json
import html
import os
import sys
from datetime import datetime, timezone

def esc(v):
    return html.escape(str(v) if v is not None else '')

def main():
    date = sys.argv[1] if len(sys.argv) > 1 else datetime.now(timezone.utc).strftime('%Y-%m-%d')
    src = f'.tmp/top39_final_{date}.json'
    out = f'.tmp/reports/oracle-top39-bets-{date}.html'

    if not os.path.exists(src):
        print(f"ERROR: {src} not found. Run scripts/top39_runner.mjs {date} first.")
        sys.exit(1)

    data = json.load(open(src, encoding='utf-8'))

    # Detect shape: holistic (analyze_bets.py) vs deterministic (top39_runner.mjs)
    is_holistic = 'selectedTop39' in data or 'verdictTable' in data
    top39 = data.get('selectedTop39') or data.get('top39') or []
    verdict_table = data.get('verdictTable') or []
    validation = data.get('validationChecks') or {}
    analysis_version = data.get('analysisVersion', 'deterministic')

    rows = []
    for i, c in enumerate(top39, 1):
        # Holistic candidates carry overallScore/classification/occamPenalty;
        # deterministic candidates carry ev/edge/flagCount/dqs.
        ev = c.get('ev', c.get('evValues', {}).get('home_ev', 0) if isinstance(c.get('evValues'), dict) else 0)
        ev = ev if isinstance(ev, (int, float)) else 0
        model_pct = c.get('modelProb', c.get('pHome', 0)) * 100
        book_pct = c.get('bookProb', 0) * 100
        flag_count = c.get('flagCount', 0)
        dqs = c.get('dqs', 0)
        flags = c.get('flags', []) or []
        tier = c.get('tier', '')
        gate_reasons = c.get('gateReasons', []) or []
        classification = c.get('classification', '')
        overall_score = c.get('overallScore', None)
        occam_penalty = c.get('occamPenalty', 0)
        ev_cls = 'pos' if ev > 0 else 'neg'
        ev_sign = '+' if ev >= 0 else ''
        chips = ''.join(f'<span class="tp-flag">{esc(f)}</span>' for f in flags[:6])
        if not chips:
            chips = '<span class="tp-flag muted">no corroborating flags</span>'
        tier_badge = f'<span class="tp-tier">{esc(tier)}</span>' if tier else ''
        dqs_ok = 'ok' if dqs >= 75 else 'warn'
        gate_note = ''
        if gate_reasons:
            gate_note = f'<div class="gate-note">⚠️ {esc("; ".join(gate_reasons))}</div>'
        # Classification badge (holistic) + Occam penalty note
        cls_badge = ''
        if classification:
            cls_map = {
                'STRONGLY Recommended': 'strong',
                'Recommended': 'rec',
                'Viable / Conservative': 'viable',
                'Consider': 'consider',
                'Avoid / Insufficient Evidence': 'avoid',
            }
            cls_cls = cls_map.get(classification, 'viable')
            cls_badge = f'<span class="tp-cls {cls_cls}">{esc(classification)}</span>'
        occam_note = ''
        if occam_penalty:
            occam_note = f'<div class="occam-note">Occam −{occam_penalty}pp (variable-count)</div>'
        score_cell = ''
        if overall_score is not None:
            score_cell = f'<td class="tp-score">{overall_score:.0f}</td>'
        rows.append(f"""<tr>
      <td class="tp-rank">{i}</td>
      <td class="tp-fx">{esc(c.get('home',''))} v {esc(c.get('away',''))}<span class="tp-lg">{esc(c.get('league',''))}</span></td>
      <td class="tp-mkt"><b>{esc(c.get('market',''))}</b>{tier_badge}{cls_badge}</td>
      <td class="tp-odds">{c.get('odds', 0):.2f}</td>
      <td class="tp-prob">{model_pct:.1f}% <span class="tp-vs">vs {book_pct:.1f}%</span></td>
      <td class="tp-edge">{c.get('edge', 0)*100:+.1f}pp</td>
      <td class="tp-ev {ev_cls}">{ev_sign}{ev*100:.1f}%</td>
      <td class="tp-flags">{chips}{gate_note}{occam_note}</td>
      <td class="tp-dqs {dqs_ok}">{dqs}</td>
      {score_cell}
    </tr>""")
    rows_html = '\n'.join(rows)

    # Top 5 highlights
    t5 = top39[:5]
    highlights = []
    for c in t5:
        ev = c.get('ev', 0)
        highlights.append(
            f"{c.get('home','')} vs {c.get('away','')} — {c.get('market','')} @ {c.get('odds',0):.2f} "
            f"(EV {'+' if ev>=0 else ''}{ev*100:.1f}%, "
            f"{c.get('flagCount',0)} flags, DQS {c.get('dqs',0)})"
        )

    n_positive_ev = sum(1 for c in top39 if c.get('ev', 0) > 0)
    n_flags3 = sum(1 for c in top39 if c.get('flagCount', 0) >= 3)
    n_dqs75 = sum(1 for c in top39 if c.get('dqs', 0) >= 75)
    n_gate_pass = sum(1 for c in top39 if c.get('gatePass', True))
    n_strong = sum(1 for c in top39 if c.get('classification') == 'STRONGLY Recommended')
    n_rec = sum(1 for c in top39 if c.get('classification') == 'Recommended')

    # Verdict table rows (holistic)
    verdict_table_html = ''
    if verdict_table:
        vrows = []
        for vt in verdict_table:
            vrows.append(f"""<tr>
          <td class="vt-rank">{vt.get('rank','')}</td>
          <td class="vt-mkt">{esc(vt.get('market',''))}</td>
          <td class="vt-prob">{esc(vt.get('probabilityScore',''))}</td>
          <td class="vt-cls">{esc(vt.get('classification',''))}</td>
          <td class="vt-diff">{vt.get('modelMarketDiff', 0):+.1f}%</td>
          <td class="vt-why">{esc(vt.get('why',''))}</td>
        </tr>""")
        verdict_table_html = f"""<div class="tblwrap"><table>
  <thead><tr><th>Rank</th><th>Market</th><th>Prob Score</th><th>Classification</th><th>Model-Mkt Diff</th><th>Why This Market?</th></tr></thead>
  <tbody>{''.join(vrows)}</tbody>
</table></div>"""

    now = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')

    # Verdict summary (holistic)
    verdict_summary = ''
    if data.get('bestSupported') or data.get('userSelected'):
        verdict_summary = f"""<div class="summary">
  <h2>Verdict Summary</h2>
  <p><b>Best-supported market:</b> {esc(data.get('bestSupported','N/A'))}</p>
  <p><b>User-selected market:</b> {esc(data.get('userSelected','N/A'))}</p>
  <p><b>Biggest risk:</b> {esc(data.get('biggestRisk','N/A'))}</p>
  <p><b>Confidence:</b> {esc(data.get('confidence','Medium'))} (Overall Score reflects the A–E ranking framework 0–100)</p>
</div>"""

    # Validation checklist (holistic)
    validation_html = ''
    if validation:
        items = ''.join(
            f'<li class="{"ok" if v else "fail"}">{"✅" if v else "❌"} {esc(k)}</li>'
            for k, v in validation.items()
        )
        validation_html = f"""<div class="summary">
  <h2>Pre-Final Validation</h2>
  <ul class="validation">{items}</ul>
</div>"""

    html_doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ORACLE Top-39 Value Picks — {date}</title>
<style>
:root{{--bg:#0f1512;--surface:#161f1b;--surface2:#1c2620;--border:#26332c;--text:#e8efe9;--dim:#8ea69c;--accent:#57d8b4;--amber:#f0a94e;--red:#c2453a;--blue:#5aa9e6}}
@media(prefers-color-scheme:light){{:root{{--bg:#eef1ef;--surface:#fff;--surface2:#e3e9e6;--border:#c7d1cc;--text:#132420;--dim:#51655d;--accent:#0b7f68;--amber:#a8650c;--red:#b23a30;--blue:#1a6fb5}}}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--text);font-family:-apple-system,"Segoe UI",Roboto,sans-serif;line-height:1.45;font-size:14px}}
.wrap{{max-width:1180px;margin:0 auto;padding:20px 16px 64px}}
h1{{font-size:24px;margin:0 0 2px;letter-spacing:-.01em}}
.sub{{color:var(--dim);font-size:13px;margin:0 0 18px;font-family:ui-monospace,Consolas,monospace}}
.summary{{border:1px solid var(--border);border-radius:10px;background:var(--surface);padding:14px 16px;margin:0 0 20px}}
.summary h2{{margin:0 0 8px;font-size:16px;color:var(--accent)}}
.summary p{{margin:4px 0;font-size:13px}}
.summary .kpi{{display:flex;gap:16px;flex-wrap:wrap;margin:10px 0 0;font-family:ui-monospace,Consolas,monospace;font-size:12px}}
.summary .kpi span{{padding:4px 12px;border-radius:999px;border:1px solid var(--border);background:var(--surface2)}}
.hl{{margin:0 0 20px}}
.hl h2{{margin:0 0 8px;font-size:16px;color:var(--amber)}}
.hl ol{{margin:0;padding-left:20px;font-size:13px}}
.hl li{{margin:4px 0}}
.caveat{{border-left:3px solid var(--amber);background:var(--surface2);border-radius:0 8px 8px 0;padding:10px 14px;margin:0 0 20px;font-size:12.5px;color:var(--dim)}}
.tblwrap{{overflow-x:auto;border:1px solid var(--border);border-radius:10px}}
table{{border-collapse:collapse;width:100%;font-size:12.5px;font-variant-numeric:tabular-nums}}
thead th{{position:sticky;top:0;text-align:left;background:var(--surface2);color:var(--dim);font-family:ui-monospace,Consolas,monospace;font-size:11px;text-transform:uppercase;letter-spacing:.05em;padding:8px 10px;border-bottom:1px solid var(--border)}}
tbody td{{padding:7px 10px;border-bottom:1px solid var(--border);vertical-align:top}}
tbody tr:nth-child(even){{background:var(--surface2)}}
tbody tr:hover{{background:var(--surface)}}
.tp-rank{{text-align:center;font-weight:700;color:var(--accent);width:36px}}
.tp-fx{{font-weight:600;white-space:nowrap}}
.tp-lg{{color:var(--dim);font-weight:400;font-size:11px;margin-left:6px}}
.tp-mkt{{white-space:nowrap}}
.tp-tier{{display:inline-block;font-size:9px;padding:1px 6px;border-radius:999px;border:1px solid var(--border);color:var(--dim);margin-left:5px;vertical-align:middle;white-space:nowrap}}
.tp-cls{{display:inline-block;font-size:9px;padding:1px 6px;border-radius:999px;margin-left:5px;vertical-align:middle;white-space:nowrap;font-weight:700}}
.tp-cls.strong{{background:var(--accent);color:#06281f}}
.tp-cls.rec{{background:var(--blue);color:#06202e}}
.tp-cls.viable{{background:var(--amber);color:#2a1c05}}
.tp-cls.consider{{background:var(--surface2);color:var(--dim);border:1px solid var(--border)}}
.tp-cls.avoid{{background:var(--red);color:#fff}}
.tp-odds{{text-align:right;font-family:ui-monospace,Consolas,monospace;color:var(--amber);white-space:nowrap}}
.tp-prob{{font-family:ui-monospace,Consolas,monospace;font-size:11.5px;white-space:nowrap}}
.tp-vs{{color:var(--dim)}}
.tp-edge{{text-align:right;font-family:ui-monospace,Consolas,monospace;font-size:11.5px;color:var(--dim);white-space:nowrap}}
.tp-ev{{text-align:right;font-family:ui-monospace,Consolas,monospace;font-weight:700;white-space:nowrap}}
.tp-ev.pos{{color:var(--accent)}}
.tp-ev.neg{{color:var(--red)}}
.tp-flags{{max-width:230px}}
.tp-flag{{display:inline-block;font-size:10px;padding:1px 6px;border-radius:999px;border:1px solid var(--border);background:var(--surface2);margin:1px}}
.tp-flag.muted{{color:var(--dim);font-style:italic}}
.gate-note{{font-size:10px;color:var(--red);margin-top:3px}}
.occam-note{{font-size:10px;color:var(--amber);margin-top:2px}}
.tp-dqs{{text-align:center;font-family:ui-monospace,Consolas,monospace;font-weight:600}}
.tp-dqs.ok{{color:var(--accent)}}
.tp-dqs.warn{{color:var(--amber)}}
.tp-score{{text-align:center;font-family:ui-monospace,Consolas,monospace;font-weight:700;color:var(--blue)}}
.validation{{list-style:none;padding:0;margin:8px 0 0;font-size:12.5px}}
.validation li{{margin:3px 0}}
.validation li.ok{{color:var(--accent)}}
.validation li.fail{{color:var(--red)}}
.vt-rank{{text-align:center;font-weight:700;color:var(--accent);width:36px}}
.vt-mkt{{font-weight:600}}
.vt-prob{{font-family:ui-monospace,Consolas,monospace}}
.vt-cls{{font-size:11px}}
.vt-diff{{text-align:right;font-family:ui-monospace,Consolas,monospace}}
.vt-why{{color:var(--dim);font-size:11.5px}}
.meta{{color:var(--dim);font-size:11.5px;margin:14px 0 0;font-family:ui-monospace,Consolas,monospace}}
</style></head><body><div class="wrap">
<h1>ORACLE — Top 39 Value Picks</h1>
<p class="sub">{date} · generated {now} · consensus ranking: flagCount + (DQS/100×3) + min(1, EV×3) · analysis v{esc(analysis_version)}</p>

<div class="summary">
  <h2>Exec Summary</h2>
  <p><b>{len(top39)} candidates</b> ranked best-to-worst from the {date} SportyBet slate. Model probabilities come from the ORACLE engine's market-blended analysis panel; the bookmaker price is the primary calibrator, and sidecar green flags corroborate (never override) the book.</p>
  <p>Post-mortem gates (v2, 2026-08-07) applied: model-market divergence ≤15pp, 1X2 model >50%, BTTS-Yes vetoed on Heavy Superior, BTTS-No vetoed on high Over 2.5, DC-12 vetoed on high draw, Away-Win draw-risk floor. Each row shows its tier badge and any gate flags.</p>
  <p><b>Occam's razor:</b> single-λ markets (1X2, DC, DNB, AH, O/U) outrank multi-leg combos — a variable-count penalty is applied to candidates citing >1 independent data source. <b>Insurance-market focus:</b> DC/DNB/AH priority; Under goals structurally excluded (pivot to positive Asian Handicap).</p>
  <div class="kpi">
    <span>✅ Positive EV: {n_positive_ev}/{len(top39)}</span>
    <span>🚩 ≥3 flags: {n_flags3}/{len(top39)}</span>
    <span>📊 DQS ≥ 75: {n_dqs75}/{len(top39)}</span>
    <span>🛡️ Gate-pass: {n_gate_pass}/{len(top39)}</span>
    <span>🟢 Strongly Rec: {n_strong}</span>
    <span>🔵 Recommended: {n_rec}</span>
  </div>
</div>

{verdict_summary}

<div class="hl">
  <h2>Top 5 Highlights</h2>
  <ol>
    <li>{esc(highlights[0])} — consensus leader</li>
    <li>{esc(highlights[1])}</li>
    <li>{esc(highlights[2])}</li>
    <li>{esc(highlights[3])}</li>
    <li>{esc(highlights[4])}</li>
  </ol>
</div>

{verdict_table_html}

<div class="caveat">
  ⚠️ <b>Caveat:</b> this is a data-driven screening tool, not a guarantee. Odds move in real time — verify current prices on SportyBet before acting. Weather and xG coverage for lower-tier slates is often 0/39; the analysis relies on the sidecar's rich form / scoring-conceding / over-under / H2H / congestion stats, plus the 07:00 stats gap-fill (Deepseek/Cline chain) where available. Near-fair Tier E rows carry no independent edge and are listed for completeness, not as value.
</div>

<div class="tblwrap"><table>
  <thead><tr><th>#</th><th>Fixture</th><th>Market</th><th>Odds</th><th>Model vs Market</th><th>Edge</th><th>EV</th><th>Flags</th><th>DQS</th>{'<th>Score</th>' if is_holistic else ''}</tr></thead>
  <tbody>{rows_html}</tbody>
</table></div>

{validation_html}

<p class="meta">Sources: SportyBet sidecar (.tmp/fixtures/sportybet_today.json) + ORACLE engine fixtureAnalysisPanel + summarizeGreenFlags + rankBetCandidates + scripts/analyze_bets.py (holistic insurance-adjusted +EV analysis). Bet-candidate consensus methodology per the oracle-bet-candidates skill (v2, post-mortem 2026-08-07).</p>
</div></body></html>"""

    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, 'w', encoding='utf-8') as f:
        f.write(html_doc)
    print(f"Wrote {out} ({len(html_doc):,} bytes) — {len(top39)} candidates")

if __name__ == '__main__':
    main()