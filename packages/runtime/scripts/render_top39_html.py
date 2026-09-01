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
import re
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
    # [2026-08-30 Issue 1] Distinct-fixture count from the engine slate;
    # fallback = unique home|away pairs (defensive — both read the same rows).
    fixture_count = data.get('fixtureCount')
    if not isinstance(fixture_count, int) or fixture_count <= 0:
        fixture_count = len({f"{c.get('home','')}|{c.get('away','')}" for c in top39})
    verdict_table = data.get('verdictTable') or []
    validation = data.get('validationChecks') or {}
    analysis_version = data.get('analysisVersion', 'deterministic')

    # [2026-08-29 D4 — pickGroup cross-links] Every pick row links to its
    # fixture's analysis block below. Anchors are slugs of the engine's
    # "Home v Away" fixture name; the same slug is derivable from any pick row.
    def fx_slug(name):
        return re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')

    fr_anchor_slugs = {
        fx_slug(fr.get('fixture', ''))
        for fr in (data.get('fixtureReports') or [])
        if fr.get('fixture')
    }

    # [BTB §8a/8b] AH quarter-line & Asian-totals settlement descriptions.
    SETTLEMENT = {
        'over175': '¼-line: ½×Over1.5 + ½×Over2.0 (push on exactly 2)',
        'under175': '¼-line: ½×Under1.5 + ½×Under2.0 (push on exactly 2)',
        'over225': '¼-line: ½×Over2.0 + ½×Over2.5 (half-loss on exactly 2)',
        'under225': '¼-line: ½×Under2.0 + ½×Under2.5 (half-win on exactly 2)',
        'over275': '¼-line: ½×Over2.5 + ½×Over3.0 (push on exactly 3)',
        'under275': '¼-line: ½×Under2.5 + ½×Under3.0 (push on exactly 3)',
        'over325': '¼-line: ½×Over3.0 + ½×Over3.5 (half-loss on exactly 3)',
        'under325': '¼-line: ½×Under3.0 + ½×Under3.5 (half-win on exactly 3)',
        'ah_home_minus025': 'AH ¼: ½×(0) + ½×(−0.5) — draw refunds half',
        'ah_away_plus025': 'AH ¼: ½×(0) + ½×(+0.5) — draw wins half',
        'ah_home_minus075': 'AH ¾: ½×(−0.5) + ½×(−1.0) — win-by-1 refunds half',
        'ah_away_plus075': 'AH ¾: ½×(+0.5) + ½×(+1.0) — lose-by-1 refunds half',
        'over20': 'Asian line: push on exactly 2 (stake refunded)',
        'under20': 'Asian line: push on exactly 2 (stake refunded)',
        'over30': 'Asian line: push on exactly 3 (stake refunded)',
        'under30': 'Asian line: push on exactly 3 (stake refunded)',
        'over40': 'Asian line: push on exactly 4 (stake refunded)',
        'under40': 'Asian line: push on exactly 4 (stake refunded)',
        'ah_home_minus2': 'AH −2.0: win by 3+; win-by-exactly-2 refunds stake',
        'ah_home_minus25': 'AH ¼: ½×(−2.0) + ½×(−2.5)',
        'ah_home_minus3': 'AH −3.0: win by 4+; win-by-exactly-3 refunds stake',
        'ah_home_minus35': 'AH ¾: ½×(−3.0) + ½×(−3.5)',
        'ah_away_plus2': 'AH +2.0: lose-by-exactly-2 refunds stake',
        'ah_away_plus25': 'AH ¼: ½×(+2.0) + ½×(+2.5)',
        'ah_away_plus3': 'AH +3.0: lose-by-exactly-3 refunds stake',
        'ah_away_plus35': 'AH ¾: ½×(+3.0) + ½×(+3.5)',
        'over10': 'Asian line: push on exactly 1 goal (stake refunded)',
        'under10': 'Asian line: push on exactly 1 goal (stake refunded)',
        'fh_over25': 'First-half line: need 3+ first-half goals to win fully',
        'fh_under25': 'First-half line: wins with ≤2 first-half goals; 3 refunds',
        'sh_over05': 'Second-half total: one goal after the break settles it',
        'sh_under05': 'Second-half scoreless — the pick needs no second-half goal',
        'sh_over15': 'Second-half line: need 2+ goals after the break',
        'sh_under15': 'Second-half line: wins with 0–1 second-half goals',
        'sh_over25': 'Second-half line: need 3+ goals after the break',
        'sh_under25': 'Second-half line: wins with ≤2 second-half goals',
    }

    rows = []
    # [owner 2026-08-26 #2] Picks are GROUPED BY FIXTURE: when several distinct
    # markets on the same match carry positive EV, all rows sit together and
    # the fixture cell spans them (no duplicated fixture text per row).
    # [owner 2026-08-26 #10] Column language follows ASD-STE100.
    order = []
    grouped = {}
    for c in top39:
        key = f"{c.get('home','')}|{c.get('away','')}"
        if key not in grouped:
            grouped[key] = []
            order.append(key)
        grouped[key].append(c)
    rows = []
    rank = 0
    for key in order:
        grp = sorted(grouped[key], key=lambda x: -(x.get('ev') or 0))
        first = grp[0]
        span = len(grp)
        for j, c in enumerate(grp):
            rank += 1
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
            # [BTB §8a/8b] Settlement mechanics note for quarter-line markets.
            settle_note = ''
            mt_key = str(c.get('marketType', ''))
            if mt_key in SETTLEMENT:
                settle_note = f'<div class="settle-note">⚖ {esc(SETTLEMENT[mt_key])}</div>'
            # [BTB §8c] Gate-12 base-rate anchoring chain (totals/BTTS picks).
            base_chain = c.get('baseRateChain')
            chain_note = f'<div class="chain-note">🔗 {esc(base_chain)}</div>' if base_chain else ''
            # [BTB §8d] Devil's Advocate counter-case per pick.
            da = c.get('devilsAdvocate')
            da_note = f'<div class="da-note">😈 <b>Devil’s Advocate:</b> {esc(da)}</div>' if da else ''
            score_cell = ''
            if overall_score is not None:
                score_cell = f'<td class="tp-score">{overall_score:.0f}</td>'
            if j == 0:
                multi = (
                    f'<span class="tp-multi">{span} markets</span>'
                    if span > 1
                    else ''
                )
                # [2026-08-29 D4] Cross-link to the fixture's analysis block
                # below (same slug both sides). Inert when the fixture has no
                # report block (defensive — never a dead link).
                _fx_slug = fx_slug(f'{first.get("home", "")} v {first.get("away", "")}')
                fx_link = (
                    f'<a class="fx-link" href="#fxr-{_fx_slug}">analysis ↓</a>'
                    if _fx_slug in fr_anchor_slugs
                    else ''
                )
                fx_cell = (
                    f'<td class="tp-fx" rowspan="{span}">'
                    f'{esc(first.get("home",""))} v {esc(first.get("away",""))}'
                    f'<span class="tp-lg">{esc(first.get("league",""))}</span>{multi}{fx_link}</td>'
                )
                rank_cell = f'<td class="tp-rank" rowspan="{span}">{rank}</td>'
            else:
                fx_cell = ''
                rank_cell = ''
            rows.append(f"""<tr>
      {rank_cell}
      {fx_cell}
      <td class="tp-mkt"><b>{esc(c.get('market',''))}</b>{tier_badge}{cls_badge}</td>
      <td class="tp-odds">{c.get('odds', 0):.2f}</td>
      <td class="tp-prob">{model_pct:.1f}% <span class="tp-vs">vs {book_pct:.1f}%</span></td>
      <td class="tp-edge">{c.get('edge', 0)*100:+.1f}pp</td>
      <td class="tp-ev {ev_cls}">{ev_sign}{ev*100:.1f}%</td>
      <td class="tp-flags">{chips}{gate_note}{occam_note}{settle_note}{chain_note}{da_note}</td>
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

    # ── [owner issue #1 + M6] All-scraped-fixtures section under the Top-39 ────
    # Every scraped fixture gets a collapsed <details> block (size budget —
    # the single HTML must stay within the 59MB Telegram cap) showing:
    #   green flags · absolute-selection verdict · model-vs-market panel ·
    #   news-intelligence coverage · data-gap-fill provenance.
    # Data comes from the single engine's slate (fixtureReports + gapManifest).
    fixture_reports = data.get('fixtureReports') or []
    gap_manifest = {g.get('key'): g for g in (data.get('gapManifest') or [])}

    # [2026-08-29 C3 — #40-just-outside reserves] Full-depth visibility: the
    # next ranked candidates that missed the Top-39 cut ship as a labeled
    # collapsed section, so the owner sees what missed and by how much.
    reserves = data.get('reserves') or []
    reserves_section = ''
    if reserves:
        rrows = []
        for i, r in enumerate(reserves):
            r_ev = r.get('ev', 0) or 0
            rrows.append(
                f'<tr><td class="tp-rank">#{len(top39) + i + 1}</td>'
                f'<td class="tp-fx">{esc(r.get("home", ""))} v {esc(r.get("away", ""))}'
                f'<span class="tp-lg">{esc(r.get("league", ""))}</span></td>'
                f'<td class="tp-mkt">{esc(r.get("market", ""))}</td>'
                f'<td class="tp-odds">{(r.get("odds", 0) or 0):.2f}</td>'
                f'<td class="tp-prob">{(r.get("modelProb", 0) or 0) * 100:.1f}%</td>'
                f'<td class="tp-ev {("pos" if r_ev > 0 else "neg")}">{"+" if r_ev >= 0 else ""}{r_ev * 100:.1f}%</td>'
                f'<td class="tp-dqs">{r.get("dqs", 0)}</td></tr>'
            )
        reserves_section = (
            f'<details class="fr-qc"><summary>🪑 Just outside the Top-39 — '
            f'{len(reserves)} reserve pick(s) (full-depth analysis ran on these)</summary>'
            f'<div class="tblwrap"><table>'
            f'<thead><tr><th>#</th><th>Fixture</th><th>Market</th><th>Odds</th>'
            f'<th>Model Prob</th><th>EV</th><th>DQS</th></tr></thead>'
            f'<tbody>{"".join(rrows)}</tbody></table></div></details>'
        )
    GAP_LABELS = {
        'xg': 'xG prior', 'form': 'last-5 form', 'h2h': 'head-to-head',
        'venueSplit': 'venue-split xG', 'newsIntel': 'news intelligence',
    }

    def render_fixture_report(fr):
        key = fr.get('key', '')
        gf = fr.get('greenFlags') or {}
        ab = fr.get('absoluteSelection') or {}
        panel = fr.get('panel') or {}
        gaps = (gap_manifest.get(key) or {}).get('missing') or []
        gap_chips = ''.join(
            f'<span class="fr-gap">{esc(GAP_LABELS.get(m, m))}</span>' for m in gaps
        ) or '<span class="fr-gap ok">complete — no gaps</span>'
        flag_chips = ''.join(
            f'<span class="fr-flag">{esc(f.get("label", ""))}</span>' for f in (gf.get('flags') or [])[:8]
        ) or '<span class="fr-flag muted">no green flags</span>'

        def sel_row(label, slot):
            if not slot:
                return ''
            return (
                f'<div class="fr-sel"><b>{esc(label)}:</b> {esc(slot.get("market", ""))} '
                f'@ {(slot.get("odds") or 0):.2f} — EV {(slot.get("ev") or 0) * 100:+.1f}%, '
                f'model {((slot.get("modelProb") or 0)) * 100:.1f}%</div>'
            )

        sel_html = ''.join(filter(None, [
            sel_row('BEST BET', ab.get('bestBet')),
            sel_row('BEST ALTERNATIVE', ab.get('bestAlternative')),
            sel_row('BEST ASIAN HANDICAP', ab.get('bestAsianHandicap')),
            sel_row('BEST ASIAN TOTAL', ab.get('bestAsianTotal')),
            sel_row('BEST GEM', ab.get('bestGem')),
            sel_row('AVOID', ab.get('avoid')),
        ])) or f'<div class="fr-sel muted">{esc(ab.get("verdict", "NO BET"))}</div>'

        p1x2 = panel.get('result1x2') or []
        p_btts = panel.get('btts') or []
        p_ou = panel.get('goalsOU') or []
        panel_html = ''
        if p1x2:
            ou_cells = ' '.join(
                f'O/U {g.get("line")}: {g.get("overPct", 0):.0f}/{g.get("underPct", 0):.0f}'
                for g in p_ou
            )
            prows = []
            for r in p1x2 + p_btts:
                mkt = r.get("marketPct")
                dlt = r.get("deltaPct")
                mkt_s = f"{mkt:.1f}%" if mkt is not None else "—"
                dlt_s = f"{dlt:+.1f}pp" if dlt is not None else "—"
                prows.append(
                    f'<tr><td>{esc(r.get("label"))}</td><td>{r.get("modelPct", 0):.1f}%</td>'
                    f'<td>{mkt_s}</td><td>{dlt_s}</td></tr>'
                )
            panel_html = (
                '<table class="fr-panel"><thead><tr><th>Market</th><th>Model</th>'
                '<th>De-vig market</th><th>Δ</th></tr></thead><tbody>'
                + ''.join(prows)
                + f'</tbody></table><div class="fr-ou">{ou_cells}</div>'
            )
        news = panel.get('newsIntel') or {}
        # [2026-08-29 W1 — ISSUES-4 #2] Render the ACTUAL news-intel rows the
        # engine consumed (source + date + summary), not just counts.
        ni = fr.get('newsIntel') or {}
        news_rows = []
        for side in ('home', 'away'):
            for r in (ni.get(side) or []):
                pol = str(r.get('polarity', '') or '')
                pol_badge = {'positive': '🟢', 'negative': '🔴'}.get(pol, '⚪')
                news_rows.append(
                    f'<div class="fr-news-row">{pol_badge} [{esc(side)}] '
                    f'<b>{esc(str(r.get("source", "")))}</b> '
                    f'{esc(str(r.get("date", ""))[:10])} — {esc(str(r.get("summary", ""))[:220])}</div>'
                )
        news_html = (
            f'<div class="fr-news">📰 News intelligence: home ×{news.get("home", 0)}, '
            f'away ×{news.get("away", 0)} — consumed by gating (DQS/tier/GEM/NO-BET)</div>'
            + ''.join(news_rows)
            if news_rows
            else f'<div class="fr-news">📰 News intelligence: none acquired for this fixture (gap-fill covers it)</div>'
        )
        # [2026-08-29 W1 — ISSUES-4 #1] The per-fixture SCRAPED STATS block the
        # engine has always emitted — form, goals, xG, standings, H2H, market
        # depth. Previously computed but never rendered.
        st = fr.get('stats') or {}

        def _n(v, fmt='{:.2f}'):
            return fmt.format(v) if isinstance(v, (int, float)) else '—'

        _sg = st.get('goals') or {}
        _sx = st.get('xg') or {}
        _sstd = st.get('standings') or {}
        _sfm = st.get('form') or {}
        _sh2h = st.get('h2h') or {}
        stats_pairs = [
            ('Form (last 5)', f"H {_sfm.get('home') or '—'} · A {_sfm.get('away') or '—'}"),
            (
                'Goals scored/conceded',
                f"H {_n(_sg.get('homeScored'))}/{_n(_sg.get('homeConceded'))} · "
                f"A {_n(_sg.get('awayScored'))}/{_n(_sg.get('awayConceded'))}",
            ),
            (
                'xG for/against',
                f"H {_n(_sx.get('homeXgf'))}/{_n(_sx.get('homeXga'))} · "
                f"A {_n(_sx.get('awayXgf'))}/{_n(_sx.get('awayXga'))}",
            ),
            (
                'Standings P/Pts',
                f"H {_n(_sstd.get('homePlayed'), '{:.0f}')}/{_n(_sstd.get('homePoints'), '{:.0f}')} · "
                f"A {_n(_sstd.get('awayPlayed'), '{:.0f}')}/{_n(_sstd.get('awayPoints'), '{:.0f}')}",
            ),
            ('H2H meetings', str(_sh2h.get('total') or 0)),
            ('Market depth', str(st.get('marketDepth') or 0)),
        ]
        stats_html = '<div class="fr-stats"><b>📊 Scraped fixture data</b>' + ''.join(
            f'<div class="fr-stats-row"><span>{esc(k)}:</span> {esc(v)}</div>' for k, v in stats_pairs
        ) + '</div>'
        # [Phase 3] Cross-market consistency prompts + movement/CLV honesty.
        cons = fr.get('consistency') or {}
        prompts = cons.get('prompts') or []
        cons_html = ''
        if prompts:
            cons_html = '<div class="fr-cons">🔍 Cross-market checks: ' + '; '.join(esc(p) for p in prompts[:4]) + '</div>'
        mv = fr.get('movement') or {}
        mv_html = ''
        if mv.get('opening') and mv.get('current'):
            d = mv.get('direction', 'flat')
            arrow = {'up': '↗ drifted', 'down': '↘ shortened', 'flat': '→ flat'}.get(d, d)
            mv_html = (
                f'<div class="fr-mv">📈 Line movement: {mv.get("opening"):.2f} → {mv.get("current"):.2f} ({arrow}). '
                f'{esc(fr.get("clvNote", ""))}</div>'
            )
        elif fr.get('clvNote'):
            mv_html = f'<div class="fr-mv muted">📈 {esc(fr["clvNote"])}</div>'

        h2h_html = f'<div class="fr-h2h">↔ {esc(panel.get("h2hSummary", "No H2H data"))}</div>' if panel else ''

        # [BTB §8e] Consensus Cross-Examination block (per fixture).
        ce = fr.get('consensusExam') or {}
        ce_html = ''
        if ce:
            mode = str(ce.get('mode', ''))
            badge = {'FULL': '✅ FULL', 'PARTIAL': '⚠️ PARTIAL — reduced confidence',
                     'UNAVAILABLE': '⛔ UNAVAILABLE'}.get(mode, esc(mode))
            ce_html = (
                f'<div class="fr-ce"><b>🗣 Consensus Cross-Examination</b> [{badge}] — '
                f'{ce.get("platforms", 0)} platform(s), {ce.get("aligned", 0)} aligned with our pick.<br>'
                f'<i>Distribution:</i> {esc(ce.get("distribution") or "—")}<br>'
                f'<i>Verdict:</i> {esc(ce.get("verdict") or "—")}</div>'
            )

        # [BTB §8f] Evidenced QC block — every check shows its proof value;
        # a ✅ without displayed evidence is invalid per doctrine.
        qc_rows = fr.get('qc') or []
        qc_html = ''
        if qc_rows:
            qcells = ''.join(
                f'<div class="fr-qc-row">{"✅" if q.get("ok") else "❌"} <b>{esc(q.get("check", ""))}</b>'
                + (f' — <span class="fr-qc-ev">{esc(q.get("evidence", ""))}</span>' if q.get('evidence') else '')
                + '</div>'
                for q in qc_rows
            )
            qc_html = f'<details class="fr-qc"><summary>🧪 Evidenced QC ({sum(1 for q in qc_rows if q.get("ok"))}/{len(qc_rows)} pass)</summary>{qcells}</details>'

        flags_block = f'<div class="fr-flags">{flag_chips}</div>' if flag_chips else ''
        # [2026-08-29 D4] Anchor id the pick-row cross-links target.
        anchor = fx_slug(fr.get('fixture', ''))
        return (
            f'<details class="fr" id="fxr-{anchor}"><summary>{esc(fr.get("fixture", ""))}'
            f'<span class="fr-tier">T{fr.get("tier", "?")}</span>'
            f'<span class="fr-status">{esc(str(fr.get("status", "")))}</span></summary>'
            f'{flags_block}{stats_html}{sel_html}{panel_html}{news_html}{cons_html}{mv_html}{h2h_html}{ce_html}{qc_html}'
            f'<div class="fr-gaps">Gap-fill provenance: {gap_chips}</div>'
            f'</details>'
        )

    fixtures_section = ''
    if fixture_reports:
        frs = [render_fixture_report(fr) for fr in fixture_reports]
        fixtures_section = (
            f'<details class="fr-all"><summary><b>All scraped fixtures ({len(frs)})</b> '
            f'— expand for per-fixture analysis, news intel &amp; gap-fill provenance</summary>'
            + ''.join(frs)
            + '</details>'
        )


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

    # [2026-08-31 RC5 fix — Veto Census + per-fixture topVetoes] The report must
    # answer "why is market X missing?" from the artifact itself.
    census = data.get('vetoCensus') or {}
    census_total = census.get('total') or 0
    census_rows = ''.join(
        f"<tr><td>{esc(cat)}</td><td>{cnt}</td></tr>"
        for cat, cnt in sorted((census.get('byCategory') or {}).items(), key=lambda kv: -kv[1])
    )
    census_samples = ''.join(
        f"<li><b>{esc(cat)}:</b> {esc(s)}</li>"
        for cat, samples in sorted((census.get('samples') or {}).items())
        for s in samples[:1]
    )
    veto_census_html = f"""<div class="summary">
  <h2>Veto Census — why markets are missing ({census_total} vetoes)</h2>
  <table><thead><tr><th>Category</th><th>Count</th></tr></thead><tbody>{census_rows}</tbody></table>
  <p><b>Representative vetoes (one per category):</b></p>
  <ul>{census_samples}</ul>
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
.fx-link{{display:block;color:var(--accent,#4a9eff);font-size:10px;margin-top:2px;text-decoration:none}}
.fx-link:hover{{text-decoration:underline}}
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
.tp-multi{{display:block;font-size:9.5px;color:var(--blue);margin-top:3px;font-weight:700}}
.tp-flag.muted{{color:var(--dim);font-style:italic}}
.gate-note{{font-size:10px;color:var(--red);margin-top:3px}}
.occam-note{{font-size:10px;color:var(--amber);margin-top:2px}}
.settle-note{{font-size:10px;color:var(--blue);margin-top:3px;font-family:ui-monospace,Consolas,monospace}}
.chain-note{{font-size:10px;color:#16a085;margin-top:3px}}
.da-note{{font-size:10.5px;color:var(--amber);margin-top:3px;line-height:1.35}}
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
/* ── [owner issue #1 + M6] all-scraped-fixtures section (collapsed, budgeted) */
.fr-all{{margin:16px 0;border:1px solid var(--border);border-radius:8px;padding:8px 12px}}
.fr-all>summary{{cursor:pointer;font-size:13px;color:var(--accent)}}
.fr{{border-top:1px solid var(--border);padding:6px 0;margin-left:10px}}
.fr:first-of-type{{border-top:none}}
.fr>summary{{cursor:pointer;font-weight:600;font-size:12.5px;padding:2px 0}}
.fr-tier,.fr-status{{margin-left:8px;font-size:10.5px;color:var(--dim);font-family:ui-monospace,Consolas,monospace}}
.fr-flags{{margin:6px 0}}
.fr-flag{{display:inline-block;background:rgba(46,204,113,.15);color:#27ae60;border-radius:4px;padding:1px 6px;margin:0 4px 3px 0;font-size:11px}}
.fr-flag.muted{{background:transparent;color:var(--dim)}}
.fr-sel{{font-size:12px;margin:3px 0}}
.fr-sel.muted{{color:var(--dim)}}
.fr-panel{{border-collapse:collapse;margin:6px 0;font-size:11.5px}}
.fr-panel th,.fr-panel td{{border:1px solid var(--border);padding:2px 8px;text-align:right;font-family:ui-monospace,Consolas,monospace}}
.fr-panel th:first-child,.fr-panel td:first-child{{text-align:left;font-family:inherit}}
.fr-ou{{color:var(--dim);font-size:11px;font-family:ui-monospace,Consolas,monospace}}
.fr-news,.fr-h2h{{font-size:11.5px;color:var(--dim);margin:4px 0}}
.fr-news-row{{font-size:11px;color:var(--dim);margin:2px 0 2px 10px;line-height:1.35}}
.fr-stats{{font-size:11.5px;margin:6px 0;border-left:3px solid var(--accent,#4a9eff);padding-left:8px}}
.fr-stats-row{{margin:2px 0}}.fr-stats-row span{{color:var(--dim);display:inline-block;min-width:150px}}
.fr-cons{{font-size:11.5px;color:#e67e22;margin:4px 0}}
.fr-ce{{font-size:11.5px;color:#8e44ad;margin:6px 0;line-height:1.4;border-left:3px solid #8e44ad;padding-left:8px}}
.fr-qc{{margin:6px 0;font-size:11px}}
.fr-qc>summary{{cursor:pointer;color:var(--accent)}}
.fr-qc-row{{margin:2px 0 2px 10px;line-height:1.35}}
.fr-qc-ev{{color:var(--dim);font-family:ui-monospace,Consolas,monospace}}
.fr-mv{{font-size:11.5px;color:var(--dim);margin:4px 0;font-family:ui-monospace,Consolas,monospace}}
.fr-mv.muted{{color:var(--dim)}}
.fr-gaps{{font-size:11.5px;margin-top:5px}}
.fr-gap{{display:inline-block;background:rgba(231,76,60,.15);color:#e74c3c;border-radius:4px;padding:1px 6px;margin:0 4px 2px 0;font-size:11px}}
.fr-gap.ok{{background:rgba(46,204,113,.15);color:#27ae60}}
</style></head><body><div class="wrap">
<h1>ORACLE — Top 39 Value Picks</h1>
<p class="sub">{date} · generated {now} · consensus ranking: flagCount + (DQS/100×3) + min(1, EV×3) · analysis v{esc(analysis_version)}</p>

<div class="summary">
  <h2>Exec Summary</h2>
  <p><b>{len(top39)} markets on {fixture_count} distinct fixtures</b> ranked best-to-worst from the {date} SportyBet slate. The "Top 39" guarantee is 39 FIXTURES (a fixture with several qualifying +EV markets counts once and ships them grouped); when fewer than 39 fixtures qualify, the engine delivers all of them. Model probabilities come from the ORACLE engine's market-blended analysis panel; the bookmaker price is the primary calibrator, and sidecar green flags corroborate (never override) the book.</p>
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
    {''.join(f'<li>{esc(h)}</li>' for h in highlights[:5]) or '<li>No qualifying candidates today — data-driven screening found no +EV insurance-structured market above threshold.</li>'}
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

{reserves_section}

{fixtures_section}

{validation_html}

{veto_census_html}

<p class="meta">Sources: SportyBet sidecar (.tmp/fixtures/sportybet_today.json) + the single ORACLE Bet Market &amp; Deterministic Engine (packages/engine/src/marketsV3/oracleBetMarketEngine.ts) — one deterministic pass produces the Top-39, per-fixture green flags, absolute-selection blocks, model-vs-market panels, news-intelligence gating and the data-gap manifest. Consensus methodology per the oracle-bet-candidates skill (v2 post-mortem 2026-08-07; engine-consolidation 2026-08-25).</p>
</div></body></html>"""

    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, 'w', encoding='utf-8') as f:
        f.write(html_doc)

    # ── [Phase 7 #7] Machine-readable QC assertion (BTB §34 / roadmap P1-4) ────
    # The rendered artifact must match the engine slate it was built from.
    # Writes .tmp/reports/oracle-top39-qc-{date}.json and fails loudly (exit 2)
    # on any mismatch so a silently-wrong report can never ship.
    import hashlib
    fixture_reports = data.get('fixtureReports') or []
    qc = {
        'date': date,
        'artifact': out,
        'artifactSha256': hashlib.sha256(html_doc.encode('utf-8')).hexdigest(),
        'artifactBytes': len(html_doc.encode('utf-8')),
        'assertions': {
            'top39CountMatchesSlate': len(top39) == len(data.get('selectedTop39') or []),
            'verdictTablePresent': bool(verdict_table) or len(top39) == 0,
            'validationChecksAllTrue': all(v is True for v in validation.values()) if validation else False,
            'fixtureReportsRendered': (len(fixture_reports) == 0) or ('All scraped fixtures' in html_doc),
            'gapManifestPresent': 'gapManifest' in data,
            'withinTelegramBudget': len(html_doc.encode('utf-8')) < 59_000_000,
        },
    }
    qc['qcPass'] = all(qc['assertions'].values())
    qc_path = f'.tmp/reports/oracle-top39-qc-{date}.json'
    with open(qc_path, 'w', encoding='utf-8') as f:
        json.dump(qc, f, indent=2)
    failed = [k for k, v in qc['assertions'].items() if not v]
    if failed:
        print(f"QC FAIL ({qc_path}): {', '.join(failed)}")
        sys.exit(2)
    print(f"QC pass ({qc_path})")

    print(f"Wrote {out} ({len(html_doc):,} bytes) — {len(top39)} candidates")

if __name__ == '__main__':
    main()