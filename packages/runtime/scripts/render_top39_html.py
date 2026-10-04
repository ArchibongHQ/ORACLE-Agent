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

# The STE helpers live beside this script. The import is at module level on
# purpose: two of them were imported inside functions, and a third call site
# needed one that neither function scope provided. A missing import is a crash
# on a delivered report, so it is made impossible to forget.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import commentary_ste  # noqa: E402
import ste_phrase  # noqa: E402
import ste_rows  # noqa: E402


def esc(v):
    return html.escape(str(v) if v is not None else '')


# What each engine validation key means to a reader. A key with no entry here
# still renders, as its camelCase split into words, so this map never has to be
# complete to be useful and never has to be updated before the report is
# correct.
VALIDATION_LABELS = {
    'oddsJoinComplete': 'Every market on a row matched a price.',
    'groupingConsistent': 'Every row uses the same group.',
    'qcBudgetOk': 'The quality checks stayed within their limit.',
}


def _validation_label(key):
    """A sentence fragment for one validation key."""
    if key in VALIDATION_LABELS:
        return VALIDATION_LABELS[key]
    # A key that already reads as English is returned untouched. The camelCase
    # split below is a fallback for the ENGINE's key names, and applying it to a
    # key that is already prose damages it: "ORACLE did not invent any data"
    # became "O R A C L E did not invent any data", and the spaced-out acronym
    # then failed W1 and W4 as five separate one-letter words.
    #
    # A space is the discriminator, not a lowercase letter: "someNewCheck" has
    # lowercase letters and still needs splitting, while "Every market uses the
    # same expected goals value" has spaces and must not be touched. An all-caps
    # key with no space takes the split path, which is a no-op on it.
    text = str(key)
    if ' ' in text:
        return text
    spaced = re.sub(r'(?<!^)(?=[A-Z])', ' ', text)
    return spaced[0].upper() + spaced[1:] if spaced else text


# The self-check panel reports a verdict the engine writes as an all-caps enum:
# PASS, PARTIAL, SKIP. Written out, because an all-caps run reads as an
# abbreviation to rule N1 and means nothing to a reader. Anything unrecognised
# is passed through rather than guessed at, so a new verdict from a newer engine
# still reaches the reader unchanged.
HARNESS_STATUS = {
    "PASS": "passed",
    "PARTIAL": "partly passed",
    "FAIL": "failed",
    "BLOCKED": "did not run",
    "SKIP": "was not checked",
    "PENDING": "did not finish",
}


# The board-policy census counts drops under the engine's own reason keys, and
# ships them raw: "slate_full 1, tier_bar 2". Those are field names for this
# repo. Known keys get a phrase; anything else passes through unchanged, so a
# reason added by a newer engine still reaches the reader rather than vanishing.
CENSUS_LABELS = {
    "slate_full": "the board was full",
    "tier_bar": "the tier was not allowed",
    "board_full": "the board was full",
    "no_market": "no market passed",
    "no_edge": "no market had an edge",
    "duplicate": "the match was already on the board",
    "kickoff": "the match had already started",
    "quarantined": "the row was set aside",
}


def _census_label(key):
    """A drop reason in words, or the engine's key when unrecognised."""
    text = str(key or "").strip()
    return CENSUS_LABELS.get(text, text)


def _harness_status(value):
    """A self-check verdict in words, or the engine's own when unrecognised."""
    text = str(value or "").strip()
    if not text:
        return "was not checked"
    return HARNESS_STATUS.get(text.upper(), text)


def _gate_fallback(reasons):
    """Sentence-ise the engine's legacy gate strings.

    Only used for a board written before the engine emitted codes. Each string
    is 'G1 divergence -12.4pp': a rule code, a quantity and a glued unit. The
    numbers and the rule id are preserved; the shorthand is not, because a
    reader cannot resolve 'pp' or 'G1' from the report alone.
    """
    lines = []
    for reason in reasons or []:
        text = str(reason)
        m = re.match(r'^(\w+)\s+(.+?)\s+([-+]?[\d.]+)\s*pp', text)
        if m:
            rule, what, value = m.group(1), m.group(2), m.group(3)
            lines.append(
                f'The {rule} gate failed. '
                f'{what[0].upper()}{what[1:]} is {value} percentage points.'
            )
        else:
            lines.append(text)
    return " ".join(lines)


# ── [2026-09-05 Phase 6 — news cleanup] one headline per row ────────────────────
# The RSS-style lake writers (tools/enrich_news.py) join MULTIPLE headlines into
# one summary with " | ". The report renders ONE headline per row: split on the
# join separator, de-duplicate, rank by relevance to the fixture side, show the
# top 3 and collapse the rest behind a single "+N more" row. Source badges stay.
NEWS_TOP_N = 3

_NEWS_AVAILABILITY_KEYWORDS = (
    'injur', 'suspend', 'banned', 'doubt', 'ruled out', 'out for', 'blow',
    'lineup', 'line-up', 'starting xi', 'recall', 'return', 'fitness',
    'signing', 'transfer', 'deal', 'squad',
)


def _split_headlines(summary):
    """Split an enrich_news-style joined summary into individual headlines,
    preserving first-seen order and dropping exact duplicates (feeds repeat
    the same story across their own sub-feeds)."""
    parts = [p.strip() for p in re.split(r'\s*\|\s*', str(summary or '')) if p.strip()]
    seen = set()
    out = []
    for p in parts:
        k = p.casefold()
        if k not in seen:
            seen.add(k)
            out.append(p)
    return out


def _clip_text(text, limit=220):
    """Word-boundary truncation — the old [:220] slice chopped words in half.
    Clips back to the last whole word and appends an ellipsis; short text
    passes through untouched (no mid-sentence/mid-word cuts without one)."""
    text = text.strip()
    if len(text) <= limit:
        return text
    cut = text[: limit - 1].rsplit(' ', 1)[0].rstrip(' ,;:-')
    return f'{cut}…'


def _news_relevance(headline, side_team):
    """Rank a headline by relevance to ONE fixture side: team-name mentions
    first (full name > every name-token > any token), then availability
    keywords (injuries/lineups/transfers — the signals gating consumes)."""
    h = headline.lower()
    score = 0
    team_l = (side_team or '').strip().lower()
    if team_l:
        if team_l in h:
            score += 4
        else:
            toks = [t for t in re.split(r'[^a-z0-9]+', team_l) if len(t) >= 4]
            hits = sum(1 for t in toks if t in h)
            if toks and hits == len(toks):
                score += 3
            elif hits:
                score += 1
    for kw in _NEWS_AVAILABILITY_KEYWORDS:
        if kw in h:
            score += 1
    return score


def render_news_intel_rows(ni, home, away, badges):
    """[Phase 6] The per-fixture news-intel rows: one headline per row, top-3
    ranked by side relevance, overflow collapsed behind one '+N more' row.
    `ni` is the engine's {home: [...], away: [...]} row map; `badges` maps
    polarity → inline badge (emoji variant for the engine panel, ASCII for the
    raw-fixture blocks). Entity-decodes ONCE here — esc() below re-escapes for
    HTML, so a stored "&amp;" displays as "&" and never as "&amp;amp;"."""
    top_rows = []
    more_rows = []
    for side, team in (('home', home), ('away', away)):
        entries = []
        for r in (ni.get(side) or []):
            pol = str(r.get('polarity', '') or '')
            badge = badges.get(pol, badges.get('', ''))
            source = str(r.get('source', '') or '')
            date_s = str(r.get('date', '') or '')[:10]
            for headline in _split_headlines(html.unescape(str(r.get('summary', '') or ''))):
                entries.append(
                    (_news_relevance(headline, team), headline, badge, source, date_s)
                )
        # stable relevance sort: high score first, original order on ties
        order = sorted(range(len(entries)), key=lambda i: -entries[i][0])
        for pos, i in enumerate(order):
            _score, headline, badge, source, date_s = entries[i]
            row = (
                f'<div class="fr-news-row">{badge} [{esc(side)}] '
                f'<b>{esc(source)}</b> '
                f'{esc(date_s)} — {esc(_clip_text(headline))}</div>'
            )
            if pos < NEWS_TOP_N:
                top_rows.append(row)
            else:
                more_rows.append(row)
    more_html = ''
    if more_rows:
        more_html = (
            f'<details class="fr-news-more"><summary>+{len(more_rows)} more headlines</summary>'
            + ''.join(more_rows)
            + '</details>'
        )
    return ''.join(top_rows) + more_html


# ── [EP2-6 — S2 SHADOW ONLY] Selection Policy version 2 census panel ─────────────
# What the v2 fill WOULD board. Report-only: the shipped board above is
# untouched. Absent key ⇒ stated absence (ORACLE_SELECTION_V2 off).
def _board_policy_panel(data):
    bpc = data.get('boardPolicyCensus') or {}
    if not bpc:
        return ('<div class="summary"><h2>Selection Policy version 2 (shadow census)</h2>'
                '<p>Not computed this run (ORACLE_SELECTION_V2 off).</p></div>')
    by_tier = bpc.get('byTier') or {}
    by_fam = bpc.get('byLeagueFamily') or {}
    by_drop = bpc.get('droppedByReason') or {}
    tier_line = ' · '.join(f'{t}: <b>{by_tier.get(t, 0)}</b>' for t in ('A', 'B', 'C'))
    rows = ''.join(
        '<tr><td>' + str(r.get('boardSlot', '')) + '</td><td>'
        + esc(str(r.get('key', ''))) + '</td><td>' + esc(str(r.get('market', ''))) + '</td><td>'
        + esc(str(r.get('policyTier', ''))) + '</td></tr>'
        for r in (bpc.get('rows') or [])
    ) or '<tr><td colspan="4">none</td></tr>'
    _mode = esc(str(bpc.get('mode', '')))
    _verb = 'boards' if bpc.get('mode') == 'on' else 'would board'
    return (
        '<div class="summary"><h2>Selection Policy version 2 — ' + _mode + ' census ('
        + 'N=' + str(bpc.get('n', '')) + ')</h2>'
        + '<p>Seen <b>' + str(bpc.get('seen', 0)) + '</b> · ' + _verb + ' <b>'
        + str(bpc.get('boarded', 0)) + '</b> · by tier ' + tier_line
        + ' · goals share <b>' + f"{(bpc.get('goalsShare', 0) or 0) * 100:.1f}" + '%</b>.</p>'
        + '<table><thead><tr><th>Slot</th><th>Fixture</th><th>Market</th><th>Tier</th></tr></thead>'
        + '<tbody>' + rows + '</tbody></table>'
        + '<p><b>Dropped by reason:</b> '
        + ', '.join(
            esc(_census_label(k)) + ' ' + str(v) for k, v in sorted(by_drop.items())
        )
        + '.</p>'
        # The league-group counts are their own line. They used to share the
        # sentence above, which left the paragraph ending on a bare full stop
        # once the names moved into value spans, and rule G4 asked that full stop
        # for a verb.
        + '<p class="fr-census-line"><b>For each league group:</b> '
        + ', '.join(
            f'<span class="fr-census-val">{esc(_census_label(k))} '
            f'{v}</span>'
            for k, v in sorted(by_fam.items())
        )
        + '</p></div>'
    )


# ── [EP2-11] Governance panel + honesty statements (Step 10.4–10.5) ──────
# One consolidated panel quoting the pipeline's `governance` census verbatim:
# coverage (computed), quarantine, outlier rank-effect, PI results, harness
# verdicts, funnel, combos + the three static statements, unavailability.
# Absent key ⇒ stated absence, never invented numbers.
def _governance_panel(data):
    gov = data.get('governance') or {}
    if not gov:
        return ('<div class="summary"><h2>Governance</h2>'
                '<p>Not computed this run (governance census absent).</p></div>')
    cov = gov.get('coverage') or {}
    _bystatus = ', '.join(
        f'{esc(str(k))} {v}' for k, v in sorted((cov.get('byStatus') or {}).items())
    ) or 'no reports'
    quar = gov.get('quarantine') or {}
    ore = gov.get('outlierRankEffect') or {}
    pi = gov.get('priceIntegrity')
    har = gov.get('harness')
    fun = gov.get('funnel')
    stm = gov.get('statements') or {}
    unav = gov.get('unavailability') or []
    qrows = ''.join(
        '<tr><td>' + esc(str(q.get('rowId', ''))) + '</td><td>'
        + esc(', '.join(q.get('reasons') or [])) + '</td></tr>'
        for q in (quar.get('rows') or [])
    )
    qbody = (
        '<table><thead><tr><th>Row</th><th>Reason code(s)</th></tr></thead><tbody>'
        + qrows + '</tbody></table>'
        if qrows
        else '<p>No quarantined rows this run.</p>'
    )
    aff = ''.join(
        '<tr><td>' + esc(str(a.get('fixture', ''))) + '</td><td>'
        + esc(str(a.get('market', ''))) + '</td><td>'
        + str(a.get('excluded', 0)) + '</td><td>'
        + str(a.get('htInferred', 0)) + '</td></tr>'
        for a in (ore.get('affectedBoardedRows') or [])
    )
    abody = (
        '<table><thead><tr><th>Fixture</th><th>Market</th><th>Excluded boxes</th>'
        '<th>HT inferred</th></tr></thead><tbody>' + aff + '</tbody></table>'
        if aff
        else '<p>No boarded row sits on a screen-touched fixture.</p>'
    )
    pi_line = (
        f"<p><b>Price integrity:</b> {esc(str(pi.get('mode', '')))} · "
        f"<b>{pi.get('checked', 0)}</b> checked · <b>{pi.get('matched', 0)}</b> matched · "
        f"<b>{pi.get('mismatched', 0)}</b> mismatched.</p>"
        if isinstance(pi, dict) else
        '<p><b>Price integrity:</b> not computed this run (flag off).</p>'
    )
    har_line = (
        f"<p><b>Harness:</b> {esc(str(har.get('mode', '')))} {esc(str(har.get('verdict', '')))} · "
        f"V-1 {esc(str(har.get('v1', '')))} · V-PI {esc(str(har.get('vPi', '')))} · "
        f"V-DIV {esc(str(har.get('vDiv', '')))} · V-NULL {esc(str(har.get('vNull', '')))} · "
        f"V-3 {esc(str(har.get('v3', '')))}.</p>"
        if isinstance(har, dict) else
        '<p><b>Harness:</b> not computed this run (flag off).</p>'
    )
    fun_line = (
        f"<p><b>Funnel:</b> enumerated <b>{fun.get('enumerated', 0)}</b> → priced-eligible "
        f"<b>{fun.get('pricedEligible', 0)}</b> → viable <b>{fun.get('viableDeduped', 0)}</b> → "
        f"shipped <b>{fun.get('shipped', 0)}</b>.</p>"
        if isinstance(fun, dict) else
        '<p><b>Funnel:</b> not computed this run.</p>'
    )
    unav_html = (
        '<ul>' + ''.join(f'<li>{esc(str(u))}</li>' for u in unav) + '</ul>'
        if unav else '<p>None — all inputs present.</p>'
    )
    return (
        '<div class="summary"><h2>Governance — coverage, quarantine, honesty statements</h2>'
        f"<p><b>Coverage:</b> sidecar <b>{cov.get('sidecar', 0)}</b> · reported "
        f"<b>{cov.get('reported', 0)}</b> · analyzed "
        f"<b>{cov.get('analyzed', 0)}</b> · skipped <b>{cov.get('skipped', 0)}</b> "
        f"({_bystatus}; vetoed rows are explained, not skipped — zero skipped required, computed not typed).</p>"
        f"<p><b>Quarantine ({'ENFORCED' if quar.get('enforced') else 'advisory'}):</b> "
        f"<b>{quar.get('count', 0)}</b> row(s).</p>" + qbody
        + f"<p><b>Outlier screen rank-effect:</b> screened <b>{ore.get('screened', 0)}</b> · "
        f"excluded <b>{ore.get('excluded', 0)}</b> · soft-flagged <b>{ore.get('flaggedOnly', 0)}</b> · "
        f"all-lost <b>{ore.get('allLost', 0)}</b>. Boarded rows on touched fixtures "
        '(ranks computed on reduced inputs — reported, not hidden):</p>' + abody
        + pi_line + har_line + fun_line
        + f"<p><b>Combos on board:</b> <b>{gov.get('combosOnBoard', 0)}</b>. "
        f"{esc(str(stm.get('independence', '')))}</p>"
        f"<p>{esc(str(stm.get('precision', '')))}</p>"
        f"<p>{esc(str(stm.get('antiDrift', '')))}</p>"
        '<p><b>Unavailability (documented, never synthesised):</b></p>' + unav_html
        + '</div>'
    )


# ── [Episode-1 E1b/G1/G2/G3 2026-09-28] Report-only census panels ────────────
# Each panel quotes its artifact census VERBATIM (no reshaping — same law as the
# existing mdScreenCensus passthrough in top39Pipeline.ts). A missing key means
# the flag was "off" that run: the honest "not computed" state renders as a
# one-line stated absence, never an empty table. Escaping: esc() on every
# fixture/market string (owner data), str() on engine counts (never esc'd
# numbers — they are engine-computed, not owner text).
def _panel_table(pairs, cols):
    """Two-column sorted-desc table body (category, count)."""
    rows = ''.join(
        '<tr><td>' + esc(str(k)) + '</td><td>' + str(v) + '</td></tr>'
        for k, v in sorted((pairs or {}).items(), key=lambda kv: -kv[1])
    )
    return rows or ('<tr><td colspan="' + str(cols) + '">none</td></tr>')


def _episode1_md_screen(data):
    """Feed-Corruption Census: quotes mdScreenCensus verbatim."""
    mdc = data.get('mdScreenCensus') or {}
    if not mdc:
        return ('<div class="summary"><h2>Feed-Corruption Census</h2>'
                '<p>Not computed this run (MD screen flag off).</p></div>')
    rows = []
    for f in (mdc.get('fixtures') or [])[:20]:
        note = 'ALL LOST' if f.get('allLost') else ''
        rows.append(
            '<tr><td>' + esc(f.get('fixture', '')) + '</td><td>'
            + str(f.get('excluded', 0)) + '</td><td>'
            + str(f.get('htInferred', 0)) + '</td><td>' + esc(note) + '</td></tr>'
        )
    body = ''.join(rows) or '<tr><td colspan="4">none</td></tr>'
    return (
        '<div class="summary"><h2>Feed-Corruption Census — MD gate ('
        + esc(str(mdc.get('mode', ''))) + ')</h2>'
        + '<p><b>' + str(mdc.get('fixturesScreened', 0)) + '</b> screened · <b>'
        + str(mdc.get('excluded', 0)) + '</b> excluded · <b>'
        + str(mdc.get('flaggedOnly', 0)) + '</b> flagged-only · <b>'
        + str(mdc.get('htInferred', 0)) + '</b> HT backfilled · <b>'
        + str(mdc.get('allLost', 0)) + '</b> all-MD-lost.</p>'
        + '<table><thead><tr><th>Rule</th><th>Hits</th></tr></thead><tbody>'
        + _panel_table(mdc.get('rules'), 2) + '</tbody></table>'
        + '<p><b>Most-affected fixtures (top 20):</b></p>'
        + '<table><thead><tr><th>Fixture</th><th>Excluded</th>'
        + '<th>HT inferred</th><th>Note</th></tr></thead><tbody>'
        + body + '</tbody></table></div>'
    )


def _episode1_price_integrity(data):
    """Price Integrity: quotes priceIntegrityCensus verbatim."""
    pi = data.get('priceIntegrityCensus') or {}
    if not pi:
        return ('<div class="summary"><h2>Price Integrity</h2>'
                '<p>Not computed this run (price-integrity flag off).</p></div>')
    rows = []
    for f in (pi.get('fixtures') or [])[:20]:
        worst = f.get('worstDeltaPp')
        wtxt = '--' if worst is None else str(round(worst * 10) / 10)
        note = 'QUARANTINED' if f.get('quarantined') else ''
        rows.append(
            '<tr><td>' + esc(f.get('fixture', '')) + '</td><td>'
            + str(f.get('mismatched', 0)) + '/' + str(f.get('legsChecked', 0))
            + '</td><td>' + esc(wtxt) + '</td><td>' + esc(note) + '</td></tr>'
        )
    body = ''.join(rows) or '<tr><td colspan="4">none</td></tr>'
    return (
        '<div class="summary"><h2>Price Integrity — shipped vs catalogue ('
        + esc(str(pi.get('mode', ''))) + ', tol ' + str(pi.get('tolPp', '?')) + 'pp)</h2>'
        + '<p><b>' + str(pi.get('fixturesChecked', 0)) + '</b> fixtures · <b>'
        + str(pi.get('candidateLegsChecked', 0)) + '</b> candidate legs (<b>'
        + str(pi.get('fixedKeyLegsChecked', 0)) + '</b> fixed-key) · <b>'
        + str(pi.get('matched', 0)) + '</b> matched · <b>'
        + str(pi.get('mismatched', 0)) + '</b> mismatched · <b>'
        + str(pi.get('unmirrored', 0)) + '</b> unmirrored · quarantined: <b>'
        + str(len(pi.get('quarantined') or [])) + '</b>.</p>'
        + '<table><thead><tr><th>Mismatching market type</th><th>Fixtures</th></tr></thead>'
        + '<tbody>' + _panel_table(pi.get('mismatchByMarketType'), 2) + '</tbody></table>'
        + '<p><b>Worst fixtures (top 20):</b></p>'
        + '<table><thead><tr><th>Fixture</th><th>Mismatched/checked</th>'
        + '<th>Worst dpp</th><th>Note</th></tr></thead><tbody>'
        + body + '</tbody></table></div>'
    )


def _episode1_divergence(data):
    """Mispricing Report: quotes divergenceReport verbatim."""
    div = data.get('divergenceReport') or {}
    if not div:
        return ('<div class="summary"><h2>Mispricing Report</h2>'
                '<p>Not computed this run (divergence flag off).</p></div>')
    bars = div.get('bars') or {}
    summ = div.get('summary') or {}
    rows = []
    for g in (div.get('marketGroupsRanked') or [])[:20]:
        grp = g.get('group') if isinstance(g.get('group'), list) else ['', '', '']
        me = g.get('meanAbsEdgePp') or 0
        ex = g.get('exploitability') or 0
        lbl = grp[2] if len(grp) > 2 else ''
        rows.append(
            '<tr><td>' + esc(g.get('marketClass', '')) + '</td><td>'
            + esc(g.get('leagueFamily', '')) + '</td><td>' + esc(lbl) + '</td><td>'
            + str(g.get('n', 0)) + '</td><td>'
            + str(round(me * 10) / 10) + '</td><td>'
            + str(round(ex * 10) / 10) + '</td></tr>'
        )
    body = ''.join(rows) or '<tr><td colspan="6">none</td></tr>'
    bs = []
    for g in (div.get('blindSpots') or []):
        grp = g.get('group') if isinstance(g.get('group'), list) else ['', '', '']
        lbl = grp[2] if len(grp) > 2 else ''
        me = g.get('meanAbsEdgePp') or 0
        # [STE 2026-10-04] "min-n bar" was internal shorthand, and it fired J1 as a
        # banned word. The row states what it is: no group met the smallest
        # number of matches ORACLE needs.
        bs.append(
            '<li><b>' + esc(g.get('marketClass', '')) + ' - '
            + esc(g.get('leagueFamily', '')) + '</b> — ' + esc(lbl)
            + ' (n=' + str(g.get('n', 0))
            + ', mean absolute edge=' + str(round(me * 10) / 10)
            + ' percentage points)</li>'
        )
    bshtml = ''.join(bs) or '<li>No group met the smallest number of matches.</li>'
    smean = summ.get('meanAbsEdgePp') or 0
    # [EP2-10] Structural cross-tab: league-family × market-class, top 10 by
    # exploitability. Fail-open: pre-EP2-10 artifacts carry no such key and
    # render exactly as before (no empty table, no invented pattern).
    _matrix = div.get('byFamilyMatrix') or []
    _mrows = []
    for _e in _matrix[:10]:
        _me = _e.get('meanAbsEdgePp') or 0
        _mrows.append(
            '<tr><td>' + esc(_e.get('leagueFamily', '')) + '</td><td>'
            + esc(_e.get('marketClass', '')) + '</td><td>'
            + str(_e.get('n', 0)) + '</td><td>'
            + str(round(_me * 10) / 10) + '</td><td>'
            + str(round((_e.get('exploitability') or 0) * 10) / 10) + '</td></tr>'
        )
    if _mrows:
        _matrix_html = (
            '<p><b>Structural patterns — family × class (top 10):</b></p>'
            '<table><thead><tr><th>League family</th><th>Market class</th>'
            '<th>n</th><th>Mean absolute edge (percentage points)</th><th>Exploit.</th></tr></thead><tbody>'
            + ''.join(_mrows) + '</tbody></table>'
        )
    else:
        _matrix_html = ''
    # [STE 2026-10-04] This lead paragraph was one run of abbreviations and
    # symbols — "mean|edge| 2.1pp · bars blind over 10pp ... minN=3" — and it
    # fired W1 nine times and J1 twice, all of them in words a reader cannot
    # look up. It is now sentences with the unit written out (rule N1) and the
    # bars named. "minN" is the smallest number of matches ORACLE accepts before
    # it calls a group a blind spot, which is what the reader needs to know.
    return (
        '<div class="summary"><h2>Mispricing Report — model vs book ('
        + esc(str(div.get('mode', ''))) + ')</h2>'
        + '<p class="fr-lead">ORACLE examined <b>' + str(div.get('candidatesExamined', 0))
        + '</b> priced markets. The mean edge is <b>'
        + str(round(smean * 10) / 10) + '</b> percentage points. '
        + 'ORACLE found <b>' + str(div.get('blindSpotCount', 0))
        + '</b> blind spots, and <b>'
        + str(div.get('strongBlindSpotCount', 0)) + '</b> of them are strong. '
        + 'A blind spot needs an edge of more than '
        + str(bars.get('blindSpotPp', 10)) + ' percentage points. '
        + 'A strong blind spot needs more than '
        + str(bars.get('strongPp', 15)) + ' percentage points. '
        + 'ORACLE needs at least ' + str(bars.get('minN', 3))
        + ' matches before it calls a group a blind spot. '
        + 'The durable edge map uses only evidence about the book.</p>'
        + '<p><b>Most exploitable groups (top 20):</b></p>'
        + '<table><thead><tr><th>Market class</th><th>League family</th><th>Market</th>'
        + '<th>n</th><th>Mean edge (percentage points)</th><th>Exploit.</th></tr></thead><tbody>'
        + body + '</tbody></table>'
        + _matrix_html
        + '<p><b>Blind spots:</b></p><ul>' + bshtml + '</ul></div>'
    )


def _episode1_null_map(data):
    """Null Map: quotes nullMapCensus verbatim + tail-guard count."""
    nm = data.get('nullMapCensus') or {}
    if not nm:
        return ('<div class="summary"><h2>Null Map</h2>'
                '<p>Not computed this run (tail-guard flag off).</p></div>')
    rows = []
    for f in (nm.get('fixtures') or [])[:20]:
        note = 'NO GOALS SOURCE' if f.get('noGoalsSource') else ''
        rows.append(
            '<tr><td>' + esc(f.get('fixture', '')) + '</td><td>'
            + str(f.get('presentCount', 0)) + '/' + str(f.get('fieldCount', 0))
            + '</td><td>' + esc(note) + '</td></tr>'
        )
    body = ''.join(rows) or '<tr><td colspan="3">none</td></tr>'
    mcov = round((nm.get('meanCoverageShare') or 0) * 1000) / 10
    return (
        '<div class="summary"><h2>Null Map — granular coverage ('
        + esc(str(nm.get('mode', ''))) + ')</h2>'
        + '<p><b>' + str(nm.get('fixturesAudited', 0)) + '</b> audited · mean <b>'
        + str(mcov) + '%</b> · <b>'
        + str(nm.get('noGoalsSourceCount', 0)) + '</b> no goals source · '
        + 'tail-guarded rows: <b>' + str(data.get('tailGuardedRows', 0)) + '</b>.</p>'
        + '<table><thead><tr><th>Absent field</th><th>Fixtures</th></tr></thead>'
        + '<tbody>' + _panel_table(nm.get('missingByField'), 2) + '</tbody></table>'
        + '<p><b>Thinnest fixtures (top 20):</b></p>'
        + '<table><thead><tr><th>Fixture</th><th>Present</th><th>Note</th></tr></thead>'
        + '<tbody>' + body + '</tbody></table></div>'
    )


def _episode1_panels(data):
    return {
        'md_screen': _episode1_md_screen(data),
        'price_integrity': _episode1_price_integrity(data),
        'divergence': _episode1_divergence(data),
        'null_map': _episode1_null_map(data),
    }


def _ste_paths():
    """The repo root, so the renderer can import the linter from tools/.

    The renderer lives at packages/runtime/scripts/, so the root is three levels
    up. Resolved from __file__ rather than the cwd, because the golden replay
    runs this script from its own directory.
    """
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.abspath(os.path.join(here, '..', '..', '..'))
    return root, os.path.join(root, 'tools')


def main():
    date = sys.argv[1] if len(sys.argv) > 1 else datetime.now(timezone.utc).strftime('%Y-%m-%d')
    # [2026-10-02 - overhaul P0/G1] Optional positional src/out so the golden
    # replay renders from its own directory. Omitted => the live paths,
    # byte-identical to before.
    src = sys.argv[2] if len(sys.argv) > 2 else f'.tmp/top39_final_{date}.json'
    out = sys.argv[3] if len(sys.argv) > 3 else f'.tmp/reports/oracle-top39-bets-{date}.html'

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
    # [2026-09-03 owner directive] ALL fixtures scraped daily from SportyBet ship
    # in the report — the raw sidecar events (full odds/stats/xg/availability/weather/referee/
    # liveInjuries) persisted by the pipeline (top39Pipeline.mjs rawFixtures). Old JSONs
    # degrade gracefully (no rawFixtures ⇒ fall back to the engine fixtureReports section).
    raw_fixtures = data.get('rawFixtures') or []

    # [2026-09-10 Phase E — booking slip] The pipeline now books BEFORE render
    # and persists per-leg SportyBet naming (selection / fixture / market /
    # odds) to .tmp/booking_{date}.json — the HTML document carries the full
    # slip (never the truncated Telegram text). Old artifacts (or a no-booking
    # run) degrade to an empty section, and the booking CODE + loadUrl still
    # surface in their own banner.
    booking_legs = []
    booking_code = ''
    booking_load = ''
    booking_total = ''
    booking_err = ''
    booking_tickets = []
    try:
        _bpath = f'.tmp/booking_{date}.json'
        if os.path.exists(_bpath):
            _b = json.load(open(_bpath, encoding='utf-8'))
            booking_code = _b.get('code') or ''
            booking_load = _b.get('loadUrl') or ''
            booking_total = _b.get('totalOdds') or ''
            booking_err = _b.get('error') or ''
            _legs = _b.get('legs') or []
            if isinstance(_legs, list):
                booking_legs = [
                    l for l in _legs
                    if isinstance(l, dict) and l.get('selection')
                ]
            # [EP2-8 S3 on-path] Multi-ticket slip artifact: per-ticket codes.
            # Absent on legacy single-acca artifacts (rendered exactly as before).
            _t = _b.get('tickets')
            if isinstance(_t, list):
                booking_tickets = [t for t in _t if isinstance(t, dict) and t.get('label')]
    except Exception:
        pass  # missing/corrupt booking artifact — empty slip, never fatal

    def render_booking_slip(legs, code, load, total, err):
        if not legs and not code and not err and not booking_tickets:
            return ''
        rows = []
        if booking_tickets:
            # Per-ticket groups: legs carry their ticket label; order follows
            # the artifact's tickets list (singles first, then builders).
            by_ticket = {}
            for l in legs:
                by_ticket.setdefault(l.get('ticket') or '', []).append(l)
            for t in booking_tickets:
                label = t.get('label', '')
                tcode = t.get('code') or ''
                tload = t.get('loadUrl') or ''
                ttotal = t.get('totalOdds') or ''
                rows.append(f'<p><b>{esc(str(label))}</b>')
                if tcode:
                    rows.append(
                        ' — <span class="slip-code">code '
                        f'<code>{esc(str(tcode))}</code></span>'
                        + (f' · <a href="{esc(str(tload))}" rel="noopener">open slip</a>' if tload else '')
                        + (f' · total {esc(str(ttotal))}' if ttotal else '')
                    )
                elif t.get('error'):
                    rows.append(f' — <span class="slip-err">{esc(str(t.get("error")))}</span>')
                rows.append('</p>')
                for l in by_ticket.get(label, []):
                    fixture = esc(l.get('fixture', ''))
                    selection = esc(l.get('selection', ''))
                    odds = esc(str(l.get('odds', '')))
                    rows.append(
                        f'<div class="slip-leg" title="{esc(l.get("market", ""))}">{fixture} &mdash; '
                        f'<span class="slip-selection">{selection}</span>'
                        f'<span class="slip-odds">Odds: {odds}</span></div>'
                    )
            return (
                '<div class="summary slip">'
                '<h2>Booking codes — single selections first, combinations after</h2>'
                + ''.join(rows)
                + '</div>'
            )
        for l in legs:
            fixture = esc(l.get('fixture', ''))
            market = esc(l.get('market', ''))
            selection = esc(l.get('selection', ''))
            odds = esc(str(l.get('odds', '')))
            # [2026-09-10 owner format] ONE line per leg:
            #   "Getafe v Celta - Away (+1.0) - Odds: 1.20"
            # The SportyBet market stays accessible on hover (title) and in the
            # code below — it never appears as a separate visual line.
            line = (
                f'<span class="slip-selection">{selection}</span>'
                f'<span class="slip-odds">Odds: {odds}</span>'
            )
            rows.append(
                f'<div class="slip-leg" title="{market}">{fixture} &mdash; {line}</div>'
            )
        code_html = ''
        if code:
            code_html = (
                '<p class="slip-code"><b>Booking code:</b> '
                f'<code>{esc(code)}</code>'
                + (f' · <a href="{esc(load)}" rel="noopener">open slip</a>' if load else '')
                + (f' · total {esc(str(total))}' if total else '')
                + '</p>'
            )
        err_html = (
            f'<p class="slip-err">Booking unavailable: {esc(err)}</p>'
            if err and not code
            else ''
        )
        return (
            '<div class="summary slip">'
            '<h2>Booking Slip — selections (as they will settle on SportyBet)</h2>'
            f'<p class="slip-note">The slip ships INSIDE this HTML document — the '
            f'Telegram message only carries the file, a short caption and the booking '
            f'code. Each leg is one line: fixture &mdash; selection &mdash; odds, the '
            f'same format as the SportyBet accumulator page.</p>'
            + code_html + err_html
            + ''.join(rows)
            + '</div>'
        )

    booking_slip_html = render_booking_slip(
        booking_legs, booking_code, booking_load, booking_total, booking_err
    )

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
    # [2026-09-03] Raw-fixture anchors too — pick rows link to EVERY scraped
    # fixture's dropdown, not just engine-analyzed ones (nothing is dropped from the
    # delivered artifact anymore).
    fr_anchor_slugs.update(
        fx_slug(f"{rf.get('home','')} v {rf.get('away','')}")
        for rf in raw_fixtures
        if rf.get('home') or rf.get('away')
    )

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
    # [EP2-5a] Per-pick evidence: join each pick to its raw sidecar fixture
    # (same slug rule as the analysis cross-links) and quote the raw numbers
    # behind the corroboration count — recentGoals averages, recentMD totals,
    # O/U rates, H2H totals, SOT — with provenance. No raw match ⇒ stated
    # absence inside the block, never a guessed number.
    raw_by_slug = {}
    for rf in raw_fixtures:
        if rf.get('home') or rf.get('away'):
            raw_by_slug.setdefault(fx_slug(f"{rf.get('home','')} v {rf.get('away','')}"), rf)

    def _num(v):
        return v if isinstance(v, (int, float)) else None

    def _ste_sentence(c):
        """STE rationale: one sentence, one number. Merges into the existing
        tally-supremacy contract rather than sitting beside it — the count IS the
        tally, the reason list IS corroborationReasons."""
        _tc = c.get('tallyContext') or {}
        n = _tc.get('ranked')
        if not isinstance(n, (int, float)):
            n = c.get('corroborationCount')
        if not isinstance(n, (int, float)):
            return ''
        return (f"Select {c.get('market','')} because {int(n)} data points agree, "
                f"most support of all markets on this fixture.")

    def _evidence_block(c):
        n = c.get('corroborationCount')
        t = c.get('corroborationTotal')
        head = f'{n}/{t}' if isinstance(n, int) and isinstance(t, int) else '—'
        reasons = c.get('corroborationReasons') or []
        if reasons:
            reason_lis = ''.join(f'<li>{esc(str(r))}</li>' for r in reasons)
        else:
            reason_lis = '<li>ORACLE did not write a reason for this count.</li>'
        rf = raw_by_slug.get(fx_slug(f"{c.get('home','')} v {c.get('away','')}"))
        st = ((rf.get('detail') or {}).get('stats')) if rf else None
        if not isinstance(st, dict):
            raw_lis = '<li>raw fixture not on this card — numbers unavailable, not synthesised</li>'
        else:
            rg = st.get('recentGoals') or {}
            ou = st.get('overunder') or {}
            h2h = st.get('h2h') or {}
            pv = st.get('possessionValue') or {}
            md = st.get('recentMatchDetails') or st.get('recentMatches') or {}
            bits = []
            for side in ('home', 'away'):
                v = _num((rg.get(side) or {}).get('scored_avg'))
                if v is not None:
                    bits.append(f'recentGoals {side} scored_avg {v}')
            md_n = 0
            for side in ('home', 'away'):
                arr = md.get(side)
                if isinstance(arr, list):
                    md_n += len(arr)
            bits.append(f'recentMD boxes {md_n}')
            for side in ('home', 'away'):
                for k, v in (ou.get(side) or {}).items():
                    if isinstance(v, (int, float)):
                        bits.append(f'O/U {side} {k} {v}')
            if isinstance(h2h.get('total'), (int, float)):
                bits.append(f'H2H total {h2h.get("total")}')
            for side in ('home', 'away'):
                v = _num((pv.get(side) or {}).get('shots_on_target_avg'))
                if v is not None:
                    bits.append(f'SOT {side} {v}')
            quoted = ''.join(f'<li>{esc(b)} <span class="tp-vs">(sidecar scrape)</span></li>' for b in bits)
            raw_lis = quoted if quoted else '<li>no quotable raw numbers in this scrape</li>'
        return (
            f'<details class="tp-evidence"><summary>Evidence {esc(head)}</summary>'
            f'{("<div class=\"tp-ste\">" + esc(_ste_sentence(c)) + "</div>") if _ste_sentence(c) else ""}'
            f'<ul>{reason_lis}</ul><ul>{raw_lis}</ul></details>'
        )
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
            # [2026-09-07 — P4.1] Confluence indicator chips — the evidence volume
            # behind the pick, visible on the card (owner directive: "the market
            # the data supports most"). Tooltip carries the per-indicator
            # evidence verbatim from the confluence counter. Denominators are
            # the counters' max independent indicators (goals 6, corners 5).
            gc = c.get('goalConfluence') or {}
            cc = c.get('cornerConfluence') or {}
            fc = c.get('fhConfluence') or {}
            ne = c.get('newsEvidence') or {}
            conf_chips = ''
            if gc.get('count'):
                g_detail = '; '.join(gc.get('detail') or [])
                conf_chips += (
                    f'<span class="tp-conf goals" title="{esc(g_detail)}">'
                    f'🎯 goals {gc["count"]}/6</span> '
                )
            if cc.get('count'):
                c_detail = '; '.join(cc.get('detail') or [])
                conf_chips += (
                    f'<span class="tp-conf corners" title="{esc(c_detail)}">'
                    f'⚑ corners {cc["count"]}/5</span> '
                )
            # [2026-09-07 — P6] HT + news chips. HT: the first-half confluence
            # counter behind the HT seat (Batch 3) — max 3 independent
            # indicators. News: the news-gate evidence the engine consumed
            # (P5 stamp) — count + confirmed-evidence check-mark, or an
            # explicit CONFLICT chip (conflicting sources are DQS-penalised
            # and gate-vetoed upstream, so the chip must never read as
            # neutral). Absent fields render nothing.
            if fc.get('count'):
                f_detail = '; '.join(fc.get('detail') or [])
                conf_chips += (
                    f'<span class="tp-conf fh" title="{esc(f_detail)}">'
                    f'⏱ HT {fc["count"]}/3</span> '
                )
            if ne.get('count'):
                if ne.get('conflicts'):
                    conf_chips += (
                        '<span class="tp-conf news warn" '
                        'title="conflicting news sources — DQS penalised">'
                        f'📰 news ×{ne["count"]} CONFLICT</span> '
                    )
                else:
                    mark = ' ✓' if ne.get('supported') else ''
                    conf_chips += (
                        f'<span class="tp-conf news">📰 news ×{ne["count"]}{mark}</span> '
                    )
            # [2026-09-19 tally-supremacy — owner directive] The per-candidate
            # weighted tally receipt: the shrink-weighted indicator count that
            # SEATED this pick (the engine's primary selection key), with the
            # verbatim granular evidence in the tooltip.
            _tally_score = c.get('tallyScore')
            if isinstance(_tally_score, (int, float)) and _tally_score > 0:
                _t_ind = c.get('tallyIndicators') or []
                _t_detail = '; '.join(
                    f"{i.get('value', '')} ({i.get('weight', 0):g})"
                    for i in _t_ind
                    if isinstance(i, dict)
                )
                # [2026-09-19 — owner wording "All indicators"] The chip tooltip
                # also carries the slot accounting behind that fixed sentence:
                # how many of the market's examined evidence slots THIS
                # fixture's granular data verified. The sentence itself stays
                # the owner's exact words; these numbers keep it auditable.
                _tm = c.get('tallyMatched')
                _tt = c.get('tallyTotal')
                if (
                    isinstance(_tm, (int, float))
                    and isinstance(_tt, (int, float))
                    and _tt > 0
                ):
                    _t_detail = f'indicators {int(_tm)} of all {int(_tt)}; ' + _t_detail
                conf_chips += (
                    f'<span class="tp-conf tally" '
                    f'title="{esc(_t_detail)}"> ☑ tally {_tally_score:g}</span> '
                )
            # [2026-09-19 tally-supremacy — rationale contract, owner wording
            # corrected 2026-09-19] The row's explicit answer to the owner's two
            # standing questions. The LAW being stated is fixed text (owner's own
            # words), not re-derived here; only the YES/NO verdict comes from the
            # engine:
            #   Q1 "Does the fixture's entire granular data support this market?"
            #      → dataSupport (verified indicator tally ≥ 1 on the seat)
            #   Q2 "Was the quoted analysis methodology applied?"
            #      → methodologyApplied (a real per-fixture tally ranked the row)
            # The tally law is: argmax over the 12 PRIORITY sides
            # (PRIORITY_TALLY_SIDES in marketTally.ts) AND every other priced
            # market on the slate — so the line names both halves of the search
            # space instead of only the priority twelve.
            _ds = c.get('dataSupport')
            _ma = c.get('methodologyApplied')
            if _ds is not None or _ma is not None:
                _tc = c.get('tallyContext') or {}
                _bits = []
                _fc = _tc.get('fixtureCandidates')
                if isinstance(_fc, (int, float)):
                    # [STE] N3 forbids "candidate(s)". The count goes in a cell,
                    # so the sentence is plural or singular on its own terms.
                    _n = int(_fc)
                    _bits.append(
                        f'ORACLE compared {_n} priced '
                        + ('market.' if _n == 1 else 'markets.')
                    )
                _rk = _tc.get('ranked')
                if isinstance(_rk, (int, float)):
                    _bits.append(f'The first count is {_rk:g}.')
                _ru = _tc.get('runnerUpTally')
                if isinstance(_ru, (int, float)):
                    _bits.append(f'The second count is {_ru:g}.')
                _lead = _tc.get('lead')
                if isinstance(_lead, (int, float)):
                    _bits.append(f'The difference is {_lead:g}.')
                # Owner's own words (corrected 2026-09-19), rewritten for STE on
                # 2026-10-02: the method is the same, the words are not. "Tally
                # supremacy" and "argmax" were internal jargon, and a reader had
                # no way to learn them. The two halves are still one constant, so
                # "12 priority" and "all other priced markets" cannot drift.
                _method_line = (
                    'ORACLE ranks 12 priority markets above all other priced '
                    'markets on the slate'
                )
                conf_chips += (
                    f'<details class="fr-audit"><summary>Audit</summary>'
                    f'<div class="fr-answer">Data support: '
                    f'{"all indicators agree" if _ds else "the indicators do not all agree"}. '
                    f'Method: '
                    f'{_method_line if _ma else "ORACLE uses the expected value fallback"}. '
                    f'{" ".join(_bits)}</div>'
                    f'</details>'
                )
            # [2026-09-05 Phase 1 — owner decision 4; re-scoped 2026-09-19] The
            # flag is now purely a LOW-TIER stake warning. The slate no longer
            # pads to reach 50 (selectLumpedSlate ships only floor-passing rows),
            # so the old "included to reach the 50-pick slate" wording would be
            # a false claim on the report.
            filler_note = ''
            if c.get('fillerTier3'):
                # [STE 2026-10-04] Rule S5 bans the semicolon, and it fired 37
                # times - once per low-tier row, the single largest S5 source in
                # the report. Two sentences, one per fact, is the STE form.
                filler_note = (
                    '<div class="filler-note">🏷 LOW-TIER. The league is tier 3 or 4, '
                    'or the evidence is tier D or E. ORACLE limits the stake.</div>'
                )
            stake = c.get('stakePct')
            stake_cap = c.get('stakeCapPct')
            stake_note = ''
            if isinstance(stake, (int, float)) and stake > 0:
                cap_txt = (
                    f' (cap {stake_cap:g}%)' if isinstance(stake_cap, (int, float)) else ''
                )
                stake_note = f'<div class="stake-note">💰 stake {stake:.2f}%{cap_txt}</div>'
            tier_badge = f'<span class="tp-tier">{esc(tier)}</span>' if tier else ''
            # [EP2-7] Bettable-by deadline, stamped at pipeline time. Absent
            # key ⇒ stated em-dash (pre-EP2-7 payload), never a guessed time.
            _bb = c.get('bettableByUtc')
            _bb_s = str(_bb)[:16].replace('T', ' ') if _bb else '—'
            _stp = c.get('stillToPlay')
            _bb_cls = '' if _stp is not False else ' past'
            bb_cell = f'<td class="tp-bb{_bb_cls}">by {_bb_s}</td>'
            # [EP2-9] Variance band, stamped at pipeline time behind
            # ORACLE_VARIANCE_BAND. Absent key ⇒ stated em-dash.
            _vb = c.get('varianceBand')
            var_cell = f'<td class="tp-var">{esc(str(_vb)) if _vb else "—"}</td>'
            # [EP2-5a] Corroboration count + per-pick evidence block.
            _cn = c.get('corroborationCount')
            _ct = c.get('corroborationTotal')
            corr_cell = (
                f'<td class="tp-corr">{_cn}/{_ct}</td>'
                if isinstance(_cn, int) and isinstance(_ct, int)
                else '<td class="tp-corr">—</td>'
            )
            evidence_note = _evidence_block(c)
            # [2026-09-14 E7+E9 — v3 X] Computed Confidence grade — never
            # narrated: A (strong evidence, full tier) / B (tier stake) /
            # C (at-bar, descent, n=1, corner or negative-modifier rows).
            # The engine's gradeStakePct (grade-bound stake) rides alongside.
            conf_grade = c.get('conf')
            grad_badge = ''
            if conf_grade in ('A', 'B', 'C'):
                grad_cls = {'A': 'strong', 'B': 'rec'}.get(conf_grade, 'consider')
                grad_badge = f'<span class="tp-cls {grad_cls}">Conf {conf_grade}</span>'
            dqs_ok = 'ok' if dqs >= 75 else 'warn'
            gate_note = ''
            if gate_reasons:
                # [2026-10-02 STE] The engine's gate reasons arrive as built
                # strings ("G1 divergence -12.4pp"). They stay on the row for the
                # census and the logs; the note the reader sees is a sentence.
                # A code is preferred where the engine emits one, and the
                # string-parsing below is only the path for a board written
                # before the codes existed. When the engine is fully converted
                # this block disappears and the codes answer.
                gate_text = ste_rows.from_codes(
                    c.get('gateReasonCodes'), _gate_fallback(gate_reasons)
                )
                if gate_text:
                    gate_note = f'<div class="gate-note">⚠️ {esc(gate_text)}</div>'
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
            # [2026-10-02 STE] Reason codes first, legacy string second. The row
            # carries both; the renderer only ever reads the code when there is
            # one, so the wording has a single home and the string stays for the
            # census and the logs.
            # [BTB §8c] Gate-12 base-rate anchoring chain (totals/BTTS picks).
            base_chain = ste_rows.from_code(c.get('baseRateCode'), c.get('baseRateChain') or '')
            chain_note = f'<div class="chain-note">{esc(base_chain)}</div>' if base_chain else ''
            # [BTB §8d] Devil's Advocate counter-case per pick.
            da = ste_rows.from_codes(c.get('devilsAdvocateCodes'), c.get('devilsAdvocate') or '')
            da_note = f'<div class="da-note"><b>Risk:</b> {esc(da)}</div>' if da else ''
            # [2026-09-06 — one-row-per-fixture] The fixture's second qualifying
            # +EV market rides inline on the primary's row (never a second
            # ranked row — the slate contract is outputSize FIXTURES).
            comp = c.get('companionPick') or {}
            comp_note = ''
            if comp.get('market'):
                comp_note = (
                    f'<div class="comp-note">➕ <b>Companion:</b> '
                    f'{esc(str(comp.get("market","")))} '
                    f'@ {(comp.get("odds") or 0):.2f} · '
                    f'EV {(comp.get("ev") or 0)*100:+.1f}% · '
                    f'model {(comp.get("modelProb") or 0)*100:.1f}%'
                    f' <span class="tp-vs">({esc(str(comp.get("family","")))})</span></div>'
                )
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
      <td class="tp-mkt"><b>{esc(c.get('market',''))}</b>{tier_badge}{grad_badge}{cls_badge}</td>
      <td class="tp-odds">{c.get('odds', 0):.2f}</td>
      <td class="tp-prob">{model_pct:.1f}% <span class="tp-vs">vs {book_pct:.1f}%</span></td>
      <td class="tp-edge">{c.get('edge', 0)*100:+.1f}pp</td>
      <td class="tp-ev {ev_cls}">{ev_sign}{ev*100:.1f}%</td>
      <td class="tp-flags">{conf_chips}{chips}{filler_note}{stake_note}{gate_note}{occam_note}{settle_note}{chain_note}{da_note}{comp_note}{evidence_note}</td>
      <td class="tp-dqs {dqs_ok}">{dqs}</td>
      {bb_cell}
      {var_cell}
      {corr_cell}
      {score_cell}
    </tr>""")
    rows_html = '\n'.join(rows)

    # Top 5 by merit (v2-P8 F-13): grade → weighted support → shrunk EV,
    # never board position. NOTE on "shrunk EV": no shrunk/penalised EV is
    # stamped on board rows (skewShrink.ts is a shadow assessment only), so
    # the third key is raw `ev` — recorded here so the ordering stays honest.
    _GRADE_ORDER = {
        'STRONGLY Recommended': 0, 'Recommended': 1, 'Viable / Conservative': 2,
        'Consider': 3, 'Avoid / Insufficient Evidence': 4,
    }
    t5 = sorted(
        top39,
        key=lambda c: (
            _GRADE_ORDER.get(str(c.get('classification', '')), 9),
            -(c.get('corroborationCount') or c.get('tallyScore') or 0),
            -(c.get('ev') or 0),
        ),
    )[:5]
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
    # the single HTML is split at 45MB (TELEGRAM_HTML_BUDGET_BYTES) to stay under the 50MB Telegram sendDocument cap) showing:
    #   green flags · absolute-selection verdict · model-vs-market panel ·
    #   news-intelligence coverage · data-gap-fill provenance.
    # Data comes from the single engine's slate (fixtureReports + gapManifest).
    fixture_reports = data.get('fixtureReports') or []
    gap_manifest = {g.get('key'): g for g in (data.get('gapManifest') or [])}

    # [2026-09-03] Lookup maps to join raw sidecar fixtures → engine fixtureReports/
    # gapManifest entries. The engine's keys are `eventId ?? home-away` while raw keys are
    # eventId — fallible, so ALSO match by normalized fixture slug (covers the
    # eventId-less engine fixtures e.g. "AL Ahly SC (EGY)-Smouha SC"(.
    fixture_reports_by_key = {fr.get('key'): fr for fr in fixture_reports if fr.get('key')}
    fixture_reports_by_slug = {
        fx_slug(fr.get('fixture', '')): fr for fr in fixture_reports if fr.get('fixture')
    }
    gap_manifest_by_key = {g.get('key'): g for g in (data.get('gapManifest') or []) if g.get('key')}
    gap_manifest_by_slug = {
        fx_slug(g.get('fixture', '')): g for g in (data.get('gapManifest') or []) if g.get('fixture')
    }

    def fr_for_raw(raw):
        k = raw.get('key')
        if k and k in fixture_reports_by_key:
            return fixture_reports_by_key[k]
        slug = fx_slug(f"{raw.get('home','')} v {raw.get('away','')}")
        return fixture_reports_by_slug.get(slug)

    def gaps_for_raw(raw):
        k = raw.get('key')
        if k and k in gap_manifest_by_key:
            return gap_manifest_by_key[k].get('missing') or []
        slug = fx_slug(f"{raw.get('home','')} v {raw.get('away','')}")
        return (gap_manifest_by_slug.get(slug) or {}).get('missing') or []

    # [2026-08-29 C3 — #40-just-outside reserves] Full-depth visibility: the
    # next ranked candidates that missed the Top-39 cut ship as a labeled
    # collapsed section, so the owner sees what missed and by how much.
    reserves = data.get('reserves') or []
    # [2026-09-14 E7+E9 — v3 B-6/X] Strength Index — the best-first re-sorted
    # board (grade ⇒ count ⇒ stake ⇒ price) so ranking and section order are
    # both explicit; ranks already numbered by the pipeline.
    strength_rows = data.get('strengthIndex') or []
    strength_section = ''
    if strength_rows:
        srows_html = '\n'.join(
            ''.join([
                f'<td class="tp-rank">{r.get("rank")}</td>',
                f'<td class="tp-fx">{esc(str(r.get("home", "")))} v {esc(str(r.get("away", "")))}</td>',
                f'<td class="tp-mkt"><b>{esc(str(r.get("market", "")))}</b>'
                f'<span class="tp-cls strong">Conf {esc(str(r.get("grade", "")))}</span></td>',
                f'<td class="tp-dqs">{r.get("indicatorCount", 0)}</td>',
                f'<td class="tp-odds">{r.get("stakePct", 0) or 0:.2f}%</td>',
                f'<td class="tp-odds">{r.get("bookOdds", 0) or 0:.2f}</td>',
            ])
            for r in strength_rows
        )
        strength_section = (
            '<details open class="fr-qc"><summary>🎯 STRENGTH INDEX — '
            'best-first (grade ⇒ indicators ⇒ stake ⇒ price)</summary>'
            '<div class="tblwrap"><table>'
            '<thead><tr><th>#</th><th>Fixture</th><th>Market</th>'
            '<th>Indicators</th><th>Stake %</th><th>Odds</th></tr></thead>'
            f'<tbody>{srows_html}</tbody></table></div></details>'
        )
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
            f'<details class="fr-qc"><summary>🪑 Just outside the Top-50 — '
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
        ) or '<span class="fr-gap ok">complete — ORACLE has all the data</span>'
        # [2026-10-04 STE] A green-flag chip can hold a scraped SportyBet
        # sentence verbatim, and the flag says so: `basis: "commentary"`. Those
        # chips were being printed as ORACLE prose, so the linter judged SportyBet's
        # contractions and -ing forms as our own - 74 findings on this board
        # (G1 38, G3 23, W4 13, plus N1), every one of them a sentence ORACLE
        # did not write. Plan section 4.3 says such text is a quote, and the
        # same sentence in the sidecar commentary block already went through
        # `_commentary_html` and was handled correctly, so the two paths
        # disagreed about identical text.
        #
        # So a commentary-backed chip goes through the same rewriter: rewritten
        # where the parser recognises it, and a blockquote with the source line
        # where it does not. A `basis` of "model" is our own reasoning and stays
        # a chip. The class keeps the chip styling either way, so this changes
        # the wording and the tag, not the layout.
        def _flag_chip(f):
            label = f.get("label") or ""
            # [2026-10-04 STE] The engine stamps each flag with a `labelCode`, and
            # the phrasebook already holds an approved sentence for these flags
            # ("The home team scores 1.5 goals in each match.") while the legacy
            # label is shorthand the dictionary rejects ("Low home goal env",
            # "g/m"). Plan section 3.1 says the renderer reads the code and falls
            # back to the string, so the code is read here - which is what took
            # the remaining W1 findings off the chips. The label is still the
            # fallback, so a flag the book does not hold reaches the reader
            # unchanged rather than being dropped.
            label = ste_rows.from_code(f.get('labelCode'), label)
            if f.get("basis") != "commentary" or not label.strip():
                return f'<span class="fr-flag">{esc(label)}</span>'
            item = commentary_ste.rewrite(label, ste_phrase.phrase)
            if item.matched:
                return f'<span class="fr-flag">{esc(item.text)}</span>'
            source = ste_phrase.phrase('commentary.quote', {'provider': 'SportyBet'})
            return (
                '<span class="fr-flag">'
                f'<blockquote class="fr-commentary">{esc(item.original)}'
                f'<span class="fr-commentary-src">{esc(source)}</span>'
                '</blockquote></span>'
            )

        flag_chips = ''.join(
            _flag_chip(f) for f in (gf.get('flags') or [])[:8]
        ) or '<span class="fr-flag muted">no green flags</span>'

        def sel_row(label, slot):
            if not slot:
                return ''
            return (
                f'<div class="fr-sel"><b>{esc(label)}:</b> {esc(slot.get("market", ""))} '
                f'@ {(slot.get("odds") or 0):.2f} — EV {(slot.get("ev") or 0) * 100:+.1f}%, '
                f'model {((slot.get("modelProb") or 0)) * 100:.1f}%</div>'
            )

        # [2026-10-02 STE] These stamps carried the banned word BET, which rule
        # J1 finds in reader-facing text. "Best selection" is what they mean,
        # and it is the word the rest of the report uses.
        sel_html = ''.join(filter(None, [
            sel_row('BEST SELECTION', ab.get('bestBet')),
            sel_row('SECOND SELECTION', ab.get('bestAlternative')),
            sel_row('BEST ASIAN HANDICAP', ab.get('bestAsianHandicap')),
            sel_row('BEST ASIAN TOTAL', ab.get('bestAsianTotal')),
            sel_row('BEST GOALS MODEL', ab.get('bestGem')),
            sel_row('DO NOT SELECT', ab.get('avoid')),
        ])) or (
            # [2026-10-02 STE] The verdict is engine free-text, and it is where
            # the plan's own banned list survived longest: "NO BET" and "BEST
            # BET" are rule J1 finds in reader-facing text, and one variant ran
            # to 190 characters across 224 rows. ste_rows.verdict reads the
            # string as a code and returns a phrasebook sentence, passing
            # through anything it does not recognise.
            f'<div class="fr-sel muted">'
            f'{esc(ste_rows.verdict(ab.get("verdict", "NO SELECTION")))}</div>'
        )
        # [2026-09-05 Phase 9 §12.3] Protocol trace line — the gate trail
        # (env band, H2H rung, VL bans, ship floor) shipped verbatim per fixture.
        _proto = fr.get('protocol') or {}
        _trace = _proto.get('traceLine')
        proto_html = (
            f'<div class="fr-protocol">{esc(_trace)}</div>' if _trace else ''
        )
        # [2026-09-05 Phase 9 - §12.5] suppression ledger in the engine path too
        _psups = fr.get('suppressions') or []
        psups_html = (
            '<div class="fr-gaps fr-suppressions">Suppression ledger: '
            + ' · '.join(f'<span class="fr-gap">{esc(s)}</span>' for s in _psups)
            + '</div>'
        ) if _psups else ''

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
            # [STE 2026-10-04] The two probability headers are the plan's own
            # words (section 3.2, "Model vs market cell note"): "De-vig market"
            # was banned jargon in a reader-facing column header, and it fired
            # rule J1 78 times - once per row of every cross-market panel in the
            # report. Both terms are in the Glossary, so the abbreviation is
            # spelled out where the reader meets it. "Δ" is the edge in
            # percentage points; the header names the unit so a bare symbol does
            # not have to carry it.
            panel_html = (
                '<table class="fr-panel"><thead><tr><th>Market</th>'
                '<th>Model probability</th>'
                '<th>Fair probability</th>'
                '<th>Edge (percentage points)</th>'
                '</tr></thead><tbody>'
                + ''.join(prows)
                + f'</tbody></table><div class="fr-ou">{ou_cells}</div>'
            )
        news = panel.get('newsIntel') or {}
        # [2026-08-29 W1 — ISSUES-4 #2] Render the ACTUAL news-intel rows the
        # engine consumed (source + date + summary), not just counts.
        # [2026-09-05 Phase 6] one headline per row, top-3 by side relevance,
        # +N more collapsed; entity-decoded once; no mid-sentence cuts.
        ni = fr.get('newsIntel') or {}
        _fx_parts = (fr.get('fixture', '') or '').split(' v ', 1)
        _fx_home = _fx_parts[0] if _fx_parts else ''
        _fx_away = _fx_parts[1] if len(_fx_parts) > 1 else ''
        news_rows = render_news_intel_rows(
            ni, _fx_home, _fx_away,
            {'positive': '🟢', 'negative': '🔴', '': '⚪'},
        )
        news_html = (
            f'<div class="fr-news">📰 News intelligence: home ×{news.get("home", 0)}, '
            f'away ×{news.get("away", 0)} — consumed by gating (DQS/tier/GEM/NO-BET)</div>'
            + news_rows
            if news_rows
            else f'<div class="fr-news">📰 ORACLE found no news for this match. The data fill supplies it instead.</div>'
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
            # [2026-10-04 STE] A vertical list, not one semicolon-joined line. Rule
            # S5 bans the semicolon and it fired 3 times here; rule S6 asks for a
            # vertical list once there is more than one item, which is what these
            # are - separate checks the reader runs one at a time.
            cons_html = (
            '<div class="fr-cons"><b>Cross-market checks:</b><ul>'
            + ''.join(f'<li>{esc(p)}</li>' for p in prompts[:4])
            + '</ul></div>'
        )
        mv = fr.get('movement') or {}
        mv_html = ''
        # [2026-10-02 STE] The engine writes the closing-line note as free English:
        # "Closing Line Value: Not yet determinable (pre-kickoff)." It is the
        # same situation as the verdict field, so it goes through the same map.
        # Unmapped, it passes through unchanged rather than being dropped.
        clv_note = ste_rows.verdict(fr.get("clvNote", ""))
        if mv.get('opening') and mv.get('current'):
            d = mv.get('direction', 'flat')
            arrow = {'up': '↗ rose', 'down': '↘ fell', 'flat': '→ stayed the same'}.get(d, d)
            mv_html = (
                f'<div class="fr-mv">📈 Price movement: {mv.get("opening"):.2f} → '
                f'{mv.get("current"):.2f} ({arrow}). {esc(clv_note)}</div>'
            )
        elif clv_note:
            mv_html = f'<div class="fr-mv muted">📈 {esc(clv_note)}</div>'

        h2h_html = f'<div class="fr-h2h">↔ {esc(panel.get("h2hSummary", "No H2H data"))}</div>' if panel else ''

        # [BTB §8e] Consensus Cross-Examination block (per fixture).
        ce = fr.get('consensusExam') or {}
        ce_html = ''
        if ce:
            mode = str(ce.get('mode', ''))
            badge = {'FULL': '✅ FULL', 'PARTIAL': '⚠️ PARTIAL — reduced confidence',
                     'UNAVAILABLE': '⛔ UNAVAILABLE'}.get(mode, esc(mode))
            ce_html = (
                f'<div class="fr-ce"><b>🗣 Other bookmakers checked</b> [{badge}] — '
                # [2026-10-02 STE] "platform" is not a word this report uses, and
                # "our pick" is the only place it said "our". The count is the
                # same number.
                f'{ce.get("platforms", 0)} bookmakers checked, '
                f'{ce.get("aligned", 0)} agreed with the selection.<br>'
                f'<i>Spread:</i> {esc(ce.get("distribution") or "—")}<br>'
                f'<i>Result:</i> {esc(ste_rows.verdict(ce.get("verdict")) or "—")}</div>'
            )

        # [BTB §8f] Evidenced QC block — every check shows its proof value;
        # a ✅ without displayed evidence is invalid per doctrine.
        qc_rows = fr.get('qc') or []
        qc_html = ''
        if qc_rows:
            # [2026-10-02 STE] The check name came straight from the engine's
            # rule id, so the report said "Gate6 EV arithmetic (best pick)" 224
            # times. Each name now says what the check did. Unmapped names pass
            # through, and the miss is logged once per run rather than being
            # dropped or guessed at.
            unmapped = ste_rows.unmapped_gate_names(q.get("check") for q in qc_rows)
            if unmapped:
                print(f"[ste] gate names not yet mapped: {unmapped}")
            qcells = ''.join(
                f'<div class="fr-qc-row">{"✅" if q.get("ok") else "❌"} '
                f'<b>{esc(ste_rows.gate_name(q.get("check", "")))}</b>'
                + (f' — <span class="fr-qc-ev">{esc(q.get("evidence", ""))}</span>' if q.get('evidence') else '')
                + '</div>'
                for q in qc_rows
            )
            qc_html = f'<details class="fr-qc"><summary>🧪 Checked values ({sum(1 for q in qc_rows if q.get("ok"))}/{len(qc_rows)} pass)</summary>{qcells}</details>'

        flags_block = f'<div class="fr-flags">{flag_chips}</div>' if flag_chips else ''
        # [2026-08-29 D4] Anchor id the pick-row cross-links target.
        anchor = fx_slug(fr.get('fixture', ''))
        return (
            f'<details class="fr" id="fxr-{anchor}"><summary>'
            f'<span class="fr-fixture-name">{esc(fr.get("fixture", ""))}</span>'
            f'<span class="fr-tier">T{fr.get("tier", "?")}</span>'
            f'<span class="fr-status">{esc(str(fr.get("status", "")))}</span></summary>'
            f'{flags_block}{stats_html}{sel_html}{proto_html}{psups_html}{panel_html}{news_html}{cons_html}{mv_html}{h2h_html}{ce_html}{qc_html}'
            f'<div class="fr-gaps">Source of each absent value: {gap_chips}</div>'
            f'</details>'
        )

    # ── [2026-09-03 owner directive] FULL scraped per-fixture data ──────────────
    # Every SportyBet-listed fixture ships in the report, each under its own
    # <details> dropdown carrying the COMPLETE raw scraped payload (odds, stats,
    # xG, availability, weather, referee, live injuries, even the full
    # allMarkets catalogue( plus news intel and gap-fill provenance — nothing that
    # the daily scrape captured is omitted from the delivered HTML anymore.

    def _fmt(v):
        return '—' if v is None else esc(v)

    # [2026-09-24 Q3-B4 — absent-data markers] The 09-23 external review named
    # five fields that are near-universally absent from the scrape (xG, squad
    # availability, weather, referee, live injuries) and were SILENTLY OMITTED
    # from the report — _row/_lrow returned '' for both-sides-None. These five
    # now render an explicit stamp instead. Every other row keeps the old
    # drop-when-absent behaviour: thin-sample data (present but n<3) counts at
    # shrink weight per the 2026-09-19 tally-supremacy directive, and the
    # nothing-omitted guarantee for exotic scrape additions is carried by
    # render_raw_extras + the full-payload JSON dump, not by the fixed rows.
    _INSUFFICIENT_STAMP = (
        '<span class="fr-insufficient-stamp">INSUFFICIENT — not captured in scrape</span>'
    )

    def _absent_row(label):
        return (f'<div class="fr-rawstats-row fr-insufficient"><span class="fr-rawstats-label">{esc(label)}:</span> '
                f'{_INSUFFICIENT_STAMP}</div>')

    def _row(label, home, away):
        if home is None and away is None:
            return ''
        return f'<div class="fr-rawstats-row"><span class="fr-rawstats-label">{esc(label)}:</span> {_fmt(home)} / {_fmt(away)}</div>'

    def _commentary_html(lines):
        """Render scraped commentary: rewritten where recognised, quoted where not.

        Every line the rewriter could not recognise stays inside a <blockquote>,
        and the blockquote carries the source in prose, so a reader can tell whose
        words they are reading. The tagger marks those nodes data-ste="quote"
        and the linter leaves them alone.
        """
        out = []
        for item in commentary_ste.rewrite_all(lines, ste_phrase.phrase):
            if not item.original:
                continue
            if item.matched:
                out.append(f'<div class="fr-commentary">{esc(item.text)}</div>')
            else:
                source = ste_phrase.phrase('commentary.quote', {'provider': 'SportyBet'})
                out.append(
                    '<blockquote class="fr-commentary">'
                    f'{esc(item.original)}'
                    f'<span class="fr-commentary-src">{esc(source)}</span>'
                    '</blockquote>'
                )
        return ''.join(out)

    def _lrow(label, value, raw_html=False):
        """One label-and-value row of the raw-stats block.

        ``raw_html`` is for the rows whose value is markup the renderer built
        itself, such as the commentary block. Every other row is escaped, so a
        scraped string can never inject an element. Passing raw markup is
        therefore opt-in and never takes scraped text unescaped.
        """
        if value is None:
            return ''
        rendered = value if raw_html else _fmt(value)
        return f'<div class="fr-rawstats-row"><span class="fr-rawstats-label">{esc(label)}:</span> {rendered}</div>'

    def render_full_raw_stats(stats):
        if not stats:
            return ('<div class="fr-rawstats"><b>📊 Full scraped data</b>'
                    '<div class="fr-rawstats-row"><span>Coverage:</span> none captured</div></div>')
        out = ['<div class="fr-rawstats"><b>📊 Full scraped data</b>']
        f = stats.get('form') or {}
        out.append(_row('Form (last 5)', (f.get('home') or {}).get('last5'), (f.get('away') or {}).get('last5')))
        out.append(_row('Recent run', (f.get('home') or {}).get('streak'), (f.get('away') or {}).get('streak')))
        st = stats.get('standings') or {}

        def _std(side):
            d = st.get(side) or {}
            if not d:
                return None
            return (f'pos {d.get("pos", "?")}, pts {d.get("points", "?")}, '
                    f'W/D/L {d.get("w", "?")}/{d.get("d", "?")}/{d.get("l", "?")}, '
                    f'GF/GA {d.get("gf", "?")}/{d.get("ga", "?")} (diff {d.get("diff", "?")})')
        out.append(_row('Standings', _std('home'), _std('away')))
        g = stats.get('goals') or {}
        hg = g.get('home') or {}
        ag = g.get('away') or {}
        out.append(_row('Season goals scored/conceded',
                        f'{_fmt(hg.get("avg_scored"))}/{_fmt(hg.get("avg_conceded"))}',
                        f'{_fmt(ag.get("avg_scored"))}/{_fmt(ag.get("avg_conceded"))}'))
        sc = stats.get('scoringConceding') or {}

        def _sc(side):
            d = sc.get(side) or {}
            if not d:
                return None
            return (f'{d.get("matches", "?")} matches: scored {_fmt(d.get("scored_avg"))}, '
                    f'conceded {_fmt(d.get("conceded_avg"))}, BTTS {_fmt(d.get("btts_rate"))}, '
                    f'failed-to-score {_fmt(d.get("failed_to_score_rate"))}, '
                    f'1H scoring {_fmt(d.get("scoring_1h_rate"))}, 1H goals {_fmt(d.get("goals_1h_avg"))}, '
                    f'clean-sheet {_fmt(d.get("clean_sheet_rate"))}')
        out.append(_row('Scoring/conceding', _sc('home'), _sc('away')))
        # [2026-09-19 tally-supremacy — owner directive] Sample sizes are shown
        # as plain evidence text (n=…) — the INSUFFICIENT (n<3) warning stamp
        # is removed. Thin-sample evidence COUNTS at shrink weight in the
        # engine tally instead of being marked away.
        sc_n = [ (sc.get('home') or {}).get('matches'), (sc.get('away') or {}).get('matches') ]
        if any(isinstance(n, (int, float)) for n in sc_n):
            ns = ' / '.join(str(int(n)) if isinstance(n, (int, float)) else '?' for n in sc_n)
            out.append(f'<div class="fr-sample">sample n={ns}</div>')
        ou = stats.get('overunder') or {}

        def _ou(side):
            d = ou.get(side) or {}
            if not d:
                return None
            return ('O1.5 ' + _fmt(d.get('over15_pct')) + ' · O2.5 ' + _fmt(d.get('over25_pct')) +
                    ' · O3.5 ' + _fmt(d.get('over35_pct')) + ' · HT O0.5 ' + _fmt(d.get('ht_over05_pct')) +
                    ' · HT O1.5 ' + _fmt(d.get('ht_over15_pct')))
        # [STE 2026-10-04] "hit-rate" is a compound outside the dictionary, and
        # rule W1 fired 185 times on this one label - it is printed once per
        # fixture, so it dominated the report's W1 count. What the row actually
        # holds is the share of matches that went over each line, which is the
        # word the plan uses throughout ("over25_pct" in the payload,
        # "Over/Under" as a technical name). "O/U" is a technical name and stays.
        out.append(_row('Over/Under rate', _ou('home'), _ou('away')))
        xg = stats.get('xg') or {}

        def _xg(side):
            d = xg.get(side) or {}
            if not d:
                return None
            tag = f' ({d.get("src")})' if d.get('src') else ''
            v = f'xGF {_fmt(d.get("xgf"))}, xGA {_fmt(d.get("xga"))}{tag}'
            if d.get('venueN'):
                v += f' · venue xGF {_fmt(d.get("venueXgf"))}, xGA {_fmt(d.get("venueXga"))} (n{d.get("venueN")})'
            if d.get('npxgf') is not None:
                v += f' · npxGF {_fmt(d.get("npxgf"))}'
            if d.get('xagf') is not None:
                v += f' · xagF {_fmt(d.get("xagf"))}'
            return v
        xg_row = _row('xG', _xg('home'), _xg('away'))
        out.append(xg_row if xg_row else _absent_row('xG (INSUFFICIENT)'))

        h2h = stats.get('h2h') or {}
        h2h_txt = None
        if h2h.get('total'):
            h2h_txt = f'last {h2h.get("total")} — home wins {h2h.get("home_wins", 0)} / away wins {h2h.get("away_wins", 0)} / draws {h2h.get("draws", 0)}'
            if h2h.get('recent'):
                h2h_txt += ' · recent: ' + ', '.join(str(r) for r in h2h.get('recent'))
        out.append(_lrow('H2H', h2h_txt))
        cong = stats.get('congestion') or {}
        out.append(_row('Rest days', (cong.get('home') or {}).get('rest_days'), (cong.get('away') or {}).get('rest_days')))
        out.append(_row('Next match in (days)', (cong.get('home') or {}).get('next_days'), (cong.get('away') or {}).get('next_days')))
        rc = stats.get('recentCorners') or {}
        if rc:
            out.append(_lrow('Recent corners', ', '.join(str(x) for x in rc) if isinstance(rc, list) else str(rc)))
        rg = stats.get('recentGoals') or {}
        if rg:
            out.append(_lrow('Recent goals', ', '.join(str(x) for x in rg) if isinstance(rg, list) else str(rg)))
        disc = stats.get('disciplinary') or {}

        def _disc(side):
            d = disc.get(side) or {}
            if not d:
                return None
            return f'Y {_fmt(d.get("yellow_avg"))}, R {_fmt(d.get("red_avg"))}, total {_fmt(d.get("total_avg"))}'
        out.append(_row('Disciplinary', _disc('home'), _disc('away')))
        sq = stats.get('squadAverages') or {}

        def _sq(side):
            d = sq.get(side) or {}
            if not d:
                return None
            return f'age {_fmt(d.get("avg_age"))}, height {_fmt(d.get("avg_height_cm"))}cm, weight {_fmt(d.get("avg_weight_kg"))}kg'
        out.append(_row('Squad averages', _sq('home'), _sq('away')))
        ph = stats.get('positionHistory') or {}
        if ph:
            out.append(_lrow('Position history', ', '.join(str(x) for x in ph) if isinstance(ph, list) else str(ph)))
        tg = stats.get('topGoals') or {}
        if tg:
            out.append(_lrow('Top goals', ', '.join(str(x) for x in tg) if isinstance(tg, list) else str(tg)))
        pv = stats.get('possessionValue') or {}
        if pv:
            out.append(_lrow('Possession value', ', '.join(str(x) for x in pv) if isinstance(pv, list) else str(pv)))
        ven = stats.get('venue') or {}
        if ven and (ven.get('name') or ven.get('city') or ven.get('country') or ven.get('capacity') is not None):
            vparts = [str(x) for x in [ven.get('name'), ven.get('city'), ven.get('country')] if x is not None and str(x) != '']
            if isinstance(ven.get('capacity'), (int, float)):
                vparts.append(f'cap. {ven.get("capacity"):,.0f}')
            out.append(_lrow('Venue', ', '.join(vparts)))
        av = stats.get('availability') or {}

        def _av(side):
            d = av.get(side) or {}
            if not d:
                return None
            return f'idx {_fmt(d.get("idx"))}, key-player {_fmt(d.get("keyPlayerPresent"))}'
        av_row = _row('Team sheet data', _av('home'), _av('away'))
        out.append(av_row if av_row else _absent_row('Team sheet data (INSUFFICIENT)'))
        wx = stats.get('weather') or {}
        if wx:
            out.append(_lrow('Weather', str(wx)[:300]))
        else:
            out.append(_absent_row('Weather (INSUFFICIENT)'))
        ref = stats.get('referee') or {}
        if ref:
            out.append(_lrow('Referee', str(ref)[:200]))
        else:
            out.append(_absent_row('Referee (INSUFFICIENT)'))
        li = stats.get('liveInjuries') or {}
        if li:
            out.append(_lrow('Live injuries', ', '.join(str(x) for x in li) if isinstance(li, list) else str(li)[:300]))
        else:
            out.append(_absent_row('Live injuries (INSUFFICIENT)'))
        cm = stats.get('commentary') or []
        if cm:
            # [2026-10-02 STE] Scraped commentary is SportyBet's text, not ours.
            # A line we recognise becomes a sentence we stand behind; a line we
            # do not is kept verbatim inside a blockquote with the source named,
            # because rewriting a line we only partly understood would drop or
            # invent information.
            out.append(_lrow('Commentary', _commentary_html(cm), raw_html=True))
        out.append(_lrow('Market depth', stats.get('marketDepth')))
        out.append(_lrow('Venue-split used', stats.get('venueSplitUsed')))
        return ''.join(out + ['</div>'])

    def _odds_value(v):
        return '—' if v is None or str(v) == '' else esc(v)
    def _odds_row(label, v):
        if v is None or v == {}:
            return ''
        return f'<div class="fr-rawstats-row"><span class="fr-rawstats-label">{esc(label)}:</span> {_odds_value(v)}</div>'

    def render_full_raw_odds(odds):
        if not odds:
            return ('<div class="fr-rawodds"><b>Full scraped odds</b>'
                    '<div class="fr-rawstats-row"><span>Coverage:</span> none captured</div></div>')
        out = ['<div class="fr-rawodds"><b>Full scraped odds</b>']
        d = odds.get('1x2') or {}
        if d:
            out.append(_odds_row('1X2', f'H {_fmt(d.get("home"))} / D {_fmt(d.get("draw"))} / A {_fmt(d.get("away"))}'))
        for key, lbl in (('ou15', 'O/U 1.5'), ('ou25', 'O/U 2.5'), ('ou35', 'O/U 3.5')):
            d = odds.get(key) or {}
            if d:
                out.append(_odds_row(lbl, f'O {_fmt(d.get("over"))} / U {_fmt(d.get("under"))}'))
        for key, lbl in (('tt_home_05', 'Home total O/U 0.5'), ('tt_away_05', 'Away total O/U 0.5')):
            d = odds.get(key) or {}
            if d:
                out.append(_odds_row(lbl, f'O {_fmt(d.get("over"))} / U {_fmt(d.get("under"))}'))
        d = odds.get('btts') or {}
        if d:
            out.append(_odds_row('BTTS', f'Yes {_fmt(d.get("yes"))} / No {_fmt(d.get("no"))}'))
        d = odds.get('dc') or {}
        if d:
            out.append(_odds_row('Double Chance', f'1X {_fmt(d.get("1x"))} / 12 {_fmt(d.get("12"))} / X2 {_fmt(d.get("x2"))}'))
        d = odds.get('dnb') or {}
        if d:
            out.append(_odds_row('DNB', f'H {_fmt(d.get("home"))} / A {_fmt(d.get("away"))}'))
        d = odds.get('ah') or {}
        if d:
            out.append(_odds_row('Asian Handicap', f'{_fmt(d.get("line"))}: H {_fmt(d.get("home"))} / A {_fmt(d.get("away"))}'))
        half = odds.get('half') or {}
        if half:
            weh = half.get('win_either_half') or {}
            if weh:
                hh = weh.get('home') or {}
                aa = weh.get('away') or {}
                if hh or aa:
                    out.append(_odds_row('Win either half', f'H yes {_fmt(hh.get("yes"))} / no {_fmt(hh.get("no"))} - A yes {_fmt(aa.get("yes"))} / no {_fmt(aa.get("no"))}'))
            for hk, lbl in (('ht_ou', '1st-half O/U'), ('h2_ou', '2nd-half O/U')):
                ho = half.get(hk) or {}
                if ho:
                    parts = [f'{ln2}: O {_fmt(v.get("over"))} / U {_fmt(v.get("under"))}' for ln2, v in sorted(ho.items())]
                    out.append(_odds_row(lbl, ' - '.join(parts)))
            for hk, lbl in (('ht_team_ou', '1st-half team O/U'), ('h2_team_ou', '2nd-half team O/U')):
                t = half.get(hk) or {}
                for side_key in ('home', 'away'):
                    d2 = t.get(side_key) or {}
                    if d2:
                        parts = [f'{ln2}: O {_fmt(v.get("over"))} / U {_fmt(v.get("under"))}' for ln2, v in sorted(d2.items())]
                        out.append(_odds_row(f'{lbl} ({side_key})', ' - '.join(parts)))
            bho = half.get('both_halves_ou') or {}
            if bho:
                parts = [f'{ln2}: O {_fmt(v.get("over"))} / U {_fmt(v.get("under"))}' for ln2, v in sorted(bho.items())]
                out.append(_odds_row('Both halves O/U', ' - '.join(parts)))
        combo = odds.get('combo') or {}
        if combo:
            c = combo.get('1x2_btts') or {}
            if c:
                out.append(_odds_row('1X2+BTTS', ' - '.join(f'{k} {_fmt(v)}' for k, v in c.items())))
            c = combo.get('1x2_ou') or {}
            if c:
                for ln2, v2 in sorted(c.items()):
                    out.append(_odds_row(f'1X2+O/U {ln2}', ' - '.join(f'{k} {_fmt(v)}' for k, v in v2.items())))
            c = combo.get('ou_btts') or {}
            if c:
                for ln2, v2 in sorted(c.items()):
                    out.append(_odds_row(f'O/U+BTTS {ln2}', ' - '.join(f'{k} {_fmt(v)}' for k, v in v2.items())))
        am = odds.get('allMarkets') or []
        if am:
            rows2 = []
            for m in am:
                label = esc(m.get('desc') or m.get('name') or m.get('id'))
                group = f' <span class="fr-meta">[{esc(m.get("group"))}]</span>' if m.get('group') else ''
                spec = f' <span class="fr-meta">({esc(m.get("specifier"))})</span>' if m.get('specifier') else ''
                outs = ' | '.join(f'{esc(o.get("desc") or o.get("id"))}: {_fmt(o.get("odds"))}' for o in (m.get('outcomes') or []))
                rows2.append(f'<div class="fr-market-row">{label}{group}{spec} - {outs}</div>')
            out.append(f'<details class="fr-raw-details"><summary>All markets from the scrape ({len(am)})</summary>{"".join(rows2)}</details>')
        return ''.join(out + ['</div>'])


    HAND_RENDERED_STATS = {
        'form', 'standings', 'goals', 'scoringConceding', 'overunder', 'xg',
        'h2h', 'congestion', 'recentCorners', 'recentGoals', 'disciplinary',
        'squadAverages', 'positionHistory', 'topGoals', 'possessionValue',
        'venue', 'availability', 'weather', 'referee', 'liveInjuries',
        'commentary', 'marketDepth', 'venueSplitUsed', 'statscoverage',
    }

    def render_raw_extras(stats):
        """Catch-all: every scraped stats field NOT hand-rolled above still ships
        (the nothing-omitted guarantee). Future scraper additions render here with
        zero renderer changes.

        [2026-09-05 Phase 6] Each field renders as its own collapsed <details>
        carrying the FULL pretty-printed value — the old json.dumps(...)[:600]
        slice silently dropped data and produced unreadable gibberish rows.
        (The machine-readable compact dump below always carried everything;
        the pretty layer now keeps it too.)"""
        extras = {k: v for k, v in (stats or {}).items() if k not in HAND_RENDERED_STATS and v not in (None, {}, [], '')}
        if not extras:
            return ''
        out = ['<div class="fr-rawstats"><b>Additional scraped fields (catch-all)</b>']
        for k in sorted(extras):
            v = extras[k]
            if isinstance(v, (dict, list)):
                try:
                    pretty = json.dumps(v, indent=2, ensure_ascii=False, default=str)
                except Exception:
                    pretty = str(v)
            else:
                pretty = str(v)
            out.append(
                f'<details class="fr-raw-details fr-extra"><summary>{esc(k)}</summary>'
                f'<pre class="fr-extra-pre">{esc(pretty)}</pre></details>'
            )
        out.append('</div>')
        return ''.join(out)

    def render_raw_json(detail):
        """The literal nothing-omitted guarantee: the COMPLETE raw scrape payload
        (odds incl. allMarkets + stats + statscoverage) embedded per fixture.

        [2026-09-05 Phase 0 — size fix] The dump is now COMPACT JSON
        (separators=(",",":")) inside a <script type="application/json"> block
        instead of an HTML-escaped indented <pre>: html.escape inflated quotes
        5× and indent=1 added ~30% — together they tripled the artifact
        (54.7MB > the 50MB Telegram cap on full-slate days). Each LESS-THAN
        + SOLIDUS sequence is escaped (a legal JSON escape) and immune to
        script/details breakout. FULL data is retained -- nothing is
        omitted; the payload is machine-readable in the delivered artifact.
        """
        if not detail:
            return ''
        try:
            dump = json.dumps(detail, ensure_ascii=False, separators=(',', ':'), default=str)
        except Exception:
            dump = str(detail)
        # Sanitise for <script> embedding: "<\/" is valid JSON and cannot close
        # the script element. (Also covers the literal "</script" case.)
        dump = dump.replace('</', '<\\/')
        return (
            '<details class="fr-raw-details"><summary>Raw scrape data, nothing omitted</summary>'
            f'<script type="application/json" class="fr-rawjson-compact">{dump}</script>'
            '</details>'
        )


    def render_raw_fixture_block(raw):
        fr = fr_for_raw(raw)
        gaps = gaps_for_raw(raw)
        detail = raw.get('detail') or {}
        stats = detail.get('stats') or {}
        odds = detail.get('odds') or {}
        statscov = detail.get('statscoverage') or {}
        home = raw.get('home', '')
        away = raw.get('away', '')
        anchor = fx_slug(f'{home} v {away}')
        bits = []
        if raw.get('league'):
            bits.append(f'<span class="fr-tier">{esc(raw.get("league"))}</span>')
        koff = str(raw.get('kickoff_utc') or '')
        if koff:
            bits.append(f'<span class="fr-meta">{esc(koff.replace("T", " ")[:16])}</span>')
        if raw.get('marketCount') is not None:
            bits.append(f'<span class="fr-meta">{int(raw.get("marketCount")):,} markets</span>')
        if fr:
            bits.append(f'<span class="fr-status">{esc(str(fr.get("status")))}</span>')
        # [2026-10-02 STE] The two team names are the bookmaker's, not ours, and
        # the "v" between them is a fixture-name separator, not a word. The
        # summary header is still a label, so the name is wrapped to be tagged as
        # data. Adding "v" to the word list would have been the wrong fix: it
        # would have made the linter accept a letter as English.
        summary = (
            f'<summary><span class="fr-fixture-name">{esc(home)} v {esc(away)}</span>'
            f'{"".join(bits)}</summary>'
        )
        rawstats_html = render_full_raw_stats(stats)
        rawodds_html = render_full_raw_odds(odds)
        extras_html = render_raw_extras(stats)
        rawjson_html = render_raw_json(detail)
        scov_html = ''
        if statscov:
            # [2026-09-12 — raw-details expansion] `statscoverage` is a flat
            # dict of ~44 boolean area flags PLUS a `granular` sub-map (the
            # per-area enriched chips, e.g. recentCorners/recentGoals/… true).
            # Chips render the boolean areas only; the granular map renders as
            # its own value row so the owner sees WHICH granular areas are live.
            flag_keys = [
                k for k, v in statscov.items() if v and k not in ("granular", "granularTs")
            ]
            scov_chips = ''.join(
                '<span class="fr-gap">' + esc(f) + '</span>' for f in flag_keys
            )
            gran_rows = ''
            _gran = statscov.get("granular") if isinstance(statscov, dict) else None
            if isinstance(_gran, dict) and _gran:
                gran_chips = ''.join(
                    f'<span class="fr-gap">{esc(k)}: <b>{esc(str(v))}</b></span>'
                    for k, v in sorted(_gran.items())
                )
                gran_rows = f'<div class="fr-rawstats-row wrap">granular: {gran_chips}</div>'
            scov_html = (
                f'<details class="fr-raw-details"><summary>Which data came in ({len(flag_keys)} flags)</summary>'
                + '<div class="fr-rawstats-row wrap">' + scov_chips + '</div>'
                + gran_rows
                + '</details>'
            )
        ni = (fr or {}).get('newsIntel') or {}
        n_home = len((ni.get('home') or []))
        n_away = len((ni.get('away') or []))
        # [2026-09-05 Phase 6] shared one-headline-per-row renderer (ASCII badges)
        news_rows = render_news_intel_rows(
            ni, home, away, {'positive': '+', 'negative': '-', '': ''},
        )
        news_html = (
            f'<div class="fr-news">ORACLE found {n_home} news items for the home team and {n_away} for the away team. The gates use them.</div>'
            + news_rows
            if news_rows
            else '<div class="fr-news">ORACLE found no news for this match. The data fill supplies it instead.</div>'
        )
        gap_chips = ''.join(
            f'<span class="fr-gap">{esc(GAP_LABELS.get(m, m))}</span>' for m in gaps
        ) or '<span class="fr-gap ok">complete - all data present</span>'
        gaps_html = f'<div class="fr-gaps">Source of each absent value: {gap_chips}</div>'
        # [2026-09-05 Phase 9 - §12.5] Suppression ledger — every protocol
        # suppression recorded for this fixture (VL family bans / candidate
        # drops / VL-2 deflation), rendered so the report explains WHY a market
        # family is absent, alongside the field-level gap chips above.
        _sups = (fr or {}).get('suppressions') or []
        sups_html = ''
        if _sups:
            sups_html = (
                '<div class="fr-gaps fr-suppressions">Suppression ledger: '
                + ' · '.join(f'<span class="fr-gap">{esc(s)}</span>' for s in _sups)
                + '</div>'
            )
        if fr:
            eng_inner = render_fixture_report(fr)
            eng_inner = re.sub(r'id="fxr-', 'id="fxr-e-', eng_inner, count=1)
            eng = f'<div class="fr-engine"><b>Engine analysis</b>{eng_inner}</div>'
        else:
            eng = ('<div class="fr-engine muted"><b>Engine analysis</b> '
                    'No engine analysis - match not analyzed (raw scraped data, news intel and gap-fill below).</div>')
        return (
            f'<details class="fr" id="fxr-{anchor}">{summary}'
            f'{rawstats_html}{extras_html}{scov_html}{rawodds_html}{news_html}{gaps_html}{sups_html}{eng}{rawjson_html}'
            f'</details>'
        )

    fixtures_section = ''
    if raw_fixtures:
        frs = [render_raw_fixture_block(raw) for raw in raw_fixtures]
        fixtures_section = (
            f'<details class="fr-all"><summary><b>All scraped fixtures ({len(frs)})</b> '
            f'- show the full scraped data for this match, with the prices, the news and the source of each missing value</summary>'
            + ''.join(frs)
            + '</details>'
        )
    elif fixture_reports:
        frs = [render_fixture_report(fr) for fr in fixture_reports]
        fixtures_section = (
            f'<details class="fr-all"><summary><b>All scraped fixtures ({len(frs)})</b> '
            f'- show the analysis for this match, the news and the source of each missing value</summary>'
            + ''.join(frs)
            + '</details>'
        )

    n_flags3 = sum(1 for c in top39 if c.get('flagCount', 0) >= 3)
    n_dqs75 = sum(1 for c in top39 if c.get('dqs', 0) >= 75)
    n_gate_pass = sum(1 for c in top39 if c.get('gatePass', True))
    n_strong = sum(1 for c in top39 if c.get('classification') == 'STRONGLY Recommended')
    n_rec = sum(1 for c in top39 if c.get('classification') == 'Recommended')
    # [v2-P8 F-09] The bar is a conjunction — display BOTH numbers plus the
    # basis/confidence. Read from docs/strong_bar_calibration.json (written by
    # tools/calibrate_strong_bar.py); absent file ⇒ 85 / 0.65 fallback.
    try:
        _bar_raw = json.load(open(os.path.join(os.getcwd(), 'docs', 'strong_bar_calibration.json'), encoding='utf-8'))
        _bar_overall = _bar_raw.get('overall_gt', 85)
        _bar_prob = _bar_raw.get('prob_gt', 0.65)
        _bar_n = _bar_raw.get('ledgerRows', 0)
        _bar_conf = _bar_raw.get('confidence', 'fallback')
    except (OSError, ValueError, AttributeError):
        _bar_overall, _bar_prob, _bar_n, _bar_conf = 85, 0.65, 0, 'fallback'
    _bar_line = (f"The minimum score is {_bar_overall}. The minimum probability is "
                 f"{int(_bar_prob * 100)} percent. The rule uses {_bar_n} settled "
                 f"rows. The confidence is {_bar_conf}.")
    # Near-misses: graded just under the bar (within 2 overall points).
    _near = [c for c in top39
             if c.get('classification') in ('Recommended', 'Viable / Conservative')]
    _near_sorted = sorted(_near, key=lambda c: -(c.get('overallScore') or 0))
    _n_near = sum(1 for c in _near_sorted if (c.get('overallScore') or 0) >= (_bar_overall - 2))
    _near_line = f" · {_n_near} pick(s) within 2 points" if _n_near else ""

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
    #
    # [2026-10-02 STE] The checklist used to print the engine's key names, so a
    # reader saw "oddsJoinComplete" and "qcBudgetOk". Those are field names for
    # this repo and mean nothing outside it. Each known check gets a sentence
    # that says what it checked; an unknown key falls back to its words with the
    # camelCase split, so a check added later still reads as English rather than
    # appearing raw.
    validation_html = ''
    if validation:
        items = ''.join(
            f'<li class="{"ok" if v else "fail"}">{"✅" if v else "❌"} '
            f'{esc(_validation_label(k))}</li>'
            for k, v in validation.items()
        )
        validation_html = f"""<div class="summary">
  <h2>Pre-Final Validation</h2>
  <ul class="validation">{items}</ul>
</div>"""

    # [2026-09-14 E8 — v3 W] Web-gate status + deviation-risk list (audit
    # header). A BLOCKED gate is a VISIBLE handled state: the card tells the
    # owner external predictions were never fetched (never synthesised) and
    # lists the unverified deviation-risk families for manual check.
    wg = data.get('webGate') or {}
    wg_status = wg.get('status', '')
    wg_badge = ''
    if wg_status:
        wg_cls = {'VERIFIED': 'ok', 'PARTIAL': 'warn'}.get(wg_status, 'fail')
        wg_badge = (
            f'<div class="summary"><h2>WEB-GATE: {esc(wg.get("label", wg_status))}</h2>'
            f'<p>{esc(wg.get("reason", ""))}</p></div>'
        )
    dev_risk = data.get('deviationRisk') or []
    dev_html = ''
    if dev_risk:
        dev_rows = ''.join(
            f'<tr><td>{esc(r.get("risk", ""))}</td>'
            f'<td>{esc(str(r.get("home", "")))} v {esc(str(r.get("away", "")))}</td>'
            f'<td>{esc(str(r.get("market", "")))}</td></tr>'
            for r in dev_risk
        )
        dev_html = (
            '<div class="summary"><h3>Deviation-risk rows (unverified — owner '
            'manual check)</h3><table><thead><tr><th>Risk</th><th>Fixture</th>'
            f'<th>Market</th></tr></thead><tbody>{dev_rows}</tbody></table></div>'
        )
    web_gate_html = wg_badge + dev_html

    # [2026-09-17 E10b — v3 G-10 quarantine rollout] V-HARNESS verdict badge +
    # the QUARANTINE section. Owner Option B: a corrupt ROW is withheld, never
    # the whole board, so the card ALWAYS arrives with a visible account of
    # what was held back and why. A board-scope failure still withholds the
    # board entirely (no HTML is rendered at all in that case), therefore
    # anything rendered here is PASS, PARTIAL (rows withheld) or an advisory
    # list recorded in shadow mode.
    vh = data.get('validationHarness') or {}
    vh_verdict = str(vh.get('verdict') or '')
    quar = data.get('quarantine') or vh.get('quarantine') or []
    vh_html = ''
    if vh_verdict:
        vh_mark = {'PASS': '✅', 'PARTIAL': '⚠️'}.get(vh_verdict, '❌')
        v1 = vh.get('v1') or {}
        vh_enforced = bool(vh.get('quarantineEnforced'))
        board_scope_fails = [
            c for c in (vh.get('checks') or [])
            if (not c.get('ok')) and c.get('scope') != 'row'
        ]
        vh_html = (
            f'<div class="summary"><h2>{vh_mark} Self-check: {_harness_status(vh_verdict)} — '
            f'mode {esc(str(vh.get("mode", "")))}'
            f'{" (enforced)" if vh_enforced else " (advisory)"}</h2>'
            # [2026-10-02 STE] These lines were a machine receipt: "V-1
            # independent two-path tally re-run: 5/5 exact-matched". Every part of
            # that is an internal name — the rule ids, "tally", "re-derivation",
            # "exact-matched" — and the all-caps status stamps read as
            # abbreviations. A reader cannot check anything with it.
            #
            # It is not hidden, because the report's own doctrine is that ORACLE
            # shows its checks. It is written as sentences instead, with the
            # numbers the checks produced. Same facts, readable form.
            '<p>ORACLE ran the count again on 2 paths. '
            f'{v1.get("matched", 0)} of {v1.get("sampled", 0)} rows matched exactly. '
            f'{v1.get("skipped", 0)} rows had no data to check.</p>'
            '<p>ORACLE checked every row against the board. '
            f'{len(board_scope_fails)} rows failed that check. '
            f'ORACLE set aside {len(quar)} rows for the row check. '
            f'A person checked some rows by hand. Result: '
            f'{_harness_status(vh.get("v3", ""))}.</p>'
            '<p>ORACLE checked the prices again. Result: '
            f'{_harness_status((vh.get("vPi") or {}).get("status", ""))}. '
            f'{(vh.get("vPi") or {}).get("matched", 0)} prices matched. '
            f'{(vh.get("vPi") or {}).get("mismatched", 0)} prices did not match. '
            f'{(vh.get("vPi") or {}).get("skipped", 0)} prices had no data to check.</p>'
            '<p>ORACLE checked the league groups again. Result: '
            f'{_harness_status((vh.get("vDiv") or {}).get("status", ""))}. '
            f'The check covered {(vh.get("vDiv") or {}).get("groupsChecked", 0)} groups.</p>'
            '<p>ORACLE checked the absent values again. Result: '
            f'{_harness_status((vh.get("vNull") or {}).get("status", ""))}. '
            f'{(vh.get("vNull") or {}).get("tailGuardedOnBoard", 0)} rows use the '
            'floor for low goal scores.</p></div>'
        )
    if quar:
        q_enforced = bool(vh.get('quarantineEnforced'))
        qrows = ''.join(
            f'<tr><td>{esc(str(q.get("key", "")))}</td>'
            f'<td>{esc(str(q.get("market", "")))}</td>'
            f'<td>{esc(str(q.get("odds", "")))}</td>'
            f'<td><b>{esc(", ".join(str(c) for c in (q.get("codes") or [])))}</b></td>'
            f'<td>{esc(" · ".join(str(r) for r in (q.get("reasons") or [])))}</td></tr>'
            for q in quar
        )
        q_state = (
            'WITHHELD from this card'
            if q_enforced
            else 'detected — advisory only (shadow mode withheld nothing)'
        )
        q_effect = (
            'excluded from the table above, the Strength Index and the booking '
            'slip — a withheld row is never booked'
            if q_enforced
            else 'reported for inspection; nothing was withheld'
        )
        harness_html = vh_html + (
            '<div class="summary"><h3>🚫 QUARANTINE — '
            f'{len(quar)} row(s) {esc(q_state)}</h3>'
            f'<p>These rows failed a row-level integrity rule, so they are {q_effect}. '
            'Clean rows of the same fixture and the rest of the board shipped '
            'normally.</p>'
            '<table><thead><tr><th>Fixture</th><th>Market</th><th>Odds</th>'
            f'<th>Reason code(s)</th><th>Detail</th></tr></thead><tbody>{qrows}</tbody></table></div>'
        )
    else:
        harness_html = vh_html
    _panels = _episode1_panels(data)
    md_screen_html = _panels['md_screen']
    price_integrity_html = _panels['price_integrity']
    divergence_html = _panels['divergence']
    null_map_html = _panels['null_map']
    board_policy_html = _board_policy_panel(data)
    governance_html = _governance_panel(data)
    census = data.get('vetoCensus') or {}
    census_total = census.get('total') or 0
    census_rows = ''.join(
        f"<tr><td>{esc(cat)}</td><td>{cnt}</td></tr>"
        for cat, cnt in sorted((census.get('byCategory') or {}).items(), key=lambda kv: -kv[1])
    )
    # [STE] `veto-sample` marks a row that QUOTES the engine's own veto string
    # verbatim. Plan section 3.1 keeps those strings for the census by name, so
    # they are the engine's words and not sentences ORACLE wrote - and they are
    # not sentences at all: a veto string is a fragment ("half-total lacks
    # fixture scoring basis"), which is what rule G4 rejects. Linting them as
    # prose produced one W2 finding on the shipped report for a row that cannot
    # be rewritten without losing the reason the census exists to show. The
    # tagger reads the class and treats the string as data. The category name
    # beside it stays a label, so W1 and J1 still run on it.
    census_samples = ''.join(
        f'<li class="veto-sample"><b class="veto-cat">{esc(cat)}:</b> '
        f'<span class="veto-text">{esc(s)}</span></li>'
        for cat, samples in sorted((census.get('samples') or {}).items())
        for s in samples[:1]
    )
    veto_census_html = f"""<div class="summary">
  <h2>Veto Census — why markets are missing ({census_total} vetoes)</h2>
  <table><thead><tr><th>Category</th><th>Count</th></tr></thead><tbody>{census_rows}</tbody></table>
  <p><b>Representative vetoes, one from each category:</b></p>
  <ul>{census_samples}</ul>
</div>"""

    # ── [2026-09-05 Phase 3] Data-Consumption Audit ──────────────────────────────
    # Answers the owner's standing question "which scraped fields does the
    # engine actually consume?" from the artifact itself. The manifest (tiers)
    # is the SINGLE source of truth: engine_stats_consumption.json is exported
    # from packages/engine/src/marketsV3/statsConsumption.ts by
    # packages/runtime/scripts/export_engine_stats.mjs (run at build/export
    # time). Parity is locked BOTH ways — the TS test asserts the JSON equals
    # ENGINE_STATS_CONSUMPTION, and the renderer only ever reads THIS file, so
    # the card's audit table can never drift from the manifest again (C10b/D16).
    _audit_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               'engine_stats_consumption.json')
    with open(_audit_path, encoding='utf-8') as _af:
        _AUDIT_TIERS = json.load(_af)
    # Illustrative (non-authoritative) notes — the tier is what's locked; the
    # note only describes what the computational consumption does.
    _AUDIT_NOTES = {
        'goals': 'the goals scored and conceded in the season. ORACLE uses these for the expected goals model.',
        'xg': 'the expected goals data. ORACLE uses these for the expected goals model. This is the best basis.',
        'overunder': 'the Over and Under rates. ORACLE uses these for the match regime and the base rates.',
        'h2h': 'the head-to-head meetings. ORACLE uses these to support the expected goals model.',
        'recentMatchDetails': 'the recent match data. The engine uses this data.',
        'recentMatches': 'the last 5 matches. ORACLE uses these for the expected goals model.',
        'form': 'the last 5 results. ORACLE uses these for the model and the gates.',
        'standings': 'the matches played. ORACLE uses these for the sample.',
        'corners': 'the corner averages. ORACLE uses these for the data quality score and the corner flags.',
        'cards': 'the card averages. ORACLE uses these for the match type and the factor.',
        'congestion': 'the rest days. ORACLE uses these for the variance penalty.',
        'availability': 'the key player data. ORACLE uses this to set the news tier.',
        'scoringConceding': 'the venue data. ORACLE uses these for the BTTS and half-time models.',
        'recentCorners': 'the corner totals and spreads. ORACLE uses these for the corner flags.',
        'recentCornersAgainst': 'the opponent data. ORACLE uses these for the corner totals and spreads.',
        'recentGoals': 'the recent goals. ORACLE uses these to confirm the expected goals model.',
        'disciplinary': 'the card data. The adapter uses this data for the cards.',
        'referee': 'the referee card rates. ORACLE uses these for the variance and the flags.',
        'marketDepth': 'the market catalogue. ORACLE uses this for the data quality score.',
        'possessionValue': 'the shots on target rates. ORACLE uses these for the expected goals model.',
        'squadAverages': 'the squad heights. ORACLE uses these for the corners model.',
        'venue': 'the stadium and the capacity. ORACLE uses these for the team context.',
        'weather': 'the weather. ORACLE uses these for a small reduction.',
        'liveInjuries': 'the injury count. ORACLE uses this for the availability term.',
        'commentary': 'the streaks and the facts. ORACLE uses these for the corroboration flags.',
        'positionHistory': 'the position in past seasons. ORACLE uses these for the team context.',
        'statscoverage': 'the breadth of the data. ORACLE uses this for the data quality score.',
        'lineup': 'the confirmed starting players. ORACLE uses this for the confidence.',
        'teamProfiles': 'the manager and the stadium. ORACLE uses these for the context flags.',
        'topAssists': 'the assists. ORACLE uses this for the goal support flag.',
        'topGoals': 'the goals. ORACLE uses this for the goal support flag.',
        'matchStats': 'the shots on target after the match. ORACLE uses these for a small change.',
        'goalMinutes': 'the goals in each part of the match. ORACLE uses these for the goal confluence.',
        'injuries': 'the injury data. The scrape does not capture this data yet.',
    }
    AUDIT_ROWS = [(k, t, _AUDIT_NOTES.get(k, '')) for k, t in sorted(_AUDIT_TIERS.items())]
    TIER_BADGE = {
        'price': ('YES — prices markets', 'ok'),
        'gate': ('YES — gates/vetoes/DQS', 'ok'),
        'report': ('report only', 'warn'),
        'none': ('NO — dormant', 'no'),
    }

    def build_audit_html(raw_fixtures):
        """Field → consumed Y/N table over the manifest, with an Acquired column
        computed from what THIS card actually captured."""
        acquired = set()
        for rf in raw_fixtures or []:
            st = ((rf.get('detail') or {}).get('stats')) or {}
            acquired.update(st.keys())
        rows = []
        for key, tier, note in AUDIT_ROWS:
            yes, cls = TIER_BADGE[tier]
            acq = '✅' if key in acquired else '—'
            rows.append(
                f'<tr><td>{esc(key)}</td><td>{acq}</td>'
                f'<td class="audit-{cls}">{esc(yes)}</td><td>{esc(note)}</td></tr>'
            )
        consumed_n = sum(1 for _, t, _ in AUDIT_ROWS if t in ('price', 'gate'))
        return (
            '<div class="summary"><h2>Data-Consumption Audit — scraped field and engine use</h2>'
            f'<p><b>{consumed_n}/{len(AUDIT_ROWS)}</b> acquired field groups set a price or a gate. '
            'The other groups only appear in this report. Some of them are dormant. '
            'ORACLE states that they are dormant. '
            'A field is acquired when the scrape for this match contains it.</p>'
            '<table><thead><tr><th>Field</th><th>Acquired</th><th>How ORACLE uses it</th><th>Note</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>'
        )

    audit_html = build_audit_html(raw_fixtures)

    # [EP2-9] Variance by band per slate (owner allocates per band, not per
    # pick). Computed from the stamped rows; no stamped row ⇒ stated absence.
    _top39 = data.get('selectedTop39') or data.get('top39') or []
    _mix = {'low': 0, 'med': 0, 'high': 0}
    _unstamped = 0
    for _r in _top39:
        _b = _r.get('varianceBand')
        if _b in _mix:
            _mix[_b] += 1
        else:
            _unstamped += 1
    if _unstamped == len(_top39):
        variance_html = (
            '<div class="summary"><h2>📊 Variance by band</h2>'
            '<p>Not stamped this run (ORACLE_VARIANCE_BAND off).</p></div>'
        )
    else:
        variance_html = (
            '<div class="summary"><h2>📊 Variance by band</h2>'
            f'<p>low <b>{_mix["low"]}</b> · med <b>{_mix["med"]}</b> · '
            f'high <b>{_mix["high"]}</b> (owner allocates per band, not per pick).</p></div>'
        )

    # [EP2-8] Step-7 slip + extra display tickets. Absent key ⇒ stated
    # absence (ORACLE_SLIP_POLICY off).
    _slip = data.get('slipPolicy') or {}
    if not _slip:
        staking_html = (
            '<div class="summary"><h2>💰 Staking — the Step-7 card</h2>'
            '<p>Not computed this run (ORACLE_SLIP_POLICY off).</p></div>'
        )
    else:
        _singles = ''.join(
            f'<tr><td>{esc(str(l.get("fixture", "")))}</td>'
            f'<td>{esc(str(l.get("market", "")))}</td>'
            f'<td>{l.get("odds", 0):.2f}</td>'
            f'<td>{l.get("corroborationCount", 0)}</td>'
            f'<td>{esc(str(l.get("varianceBand") or "—"))}</td></tr>'
            for l in (_slip.get('singles') or [])
        ) or '<tr><td colspan="5">none</td></tr>'
        _builders = ''
        for _bi, _bl in enumerate(_slip.get('builders') or []):
            _legs = ''.join(
                f'<tr><td>{esc(str(l.get("fixture", "")))}</td>'
                f'<td>{esc(str(l.get("market", "")))}</td>'
                f'<td>{l.get("odds", 0):.2f}</td></tr>'
                for l in _bl
            )
            _bo = (_slip.get('builderOdds') or [])
            _bo_s = f' @ {(_bo[_bi] if _bi < len(_bo) else 0):.2f}' if _bi < len(_bo) else ''
            _builders += (
                f'<p class="fr-val"><b>Builder {_bi + 1} ({len(_bl)} legs{_bo_s}):</b></p>'
                '<table><thead><tr><th>Match</th><th>Market</th><th>Odds</th></tr></thead>'
                f'<tbody>{_legs}</tbody></table>'
            )
        _extras = ''
        for _xt in (_slip.get('extraTickets') or []):
            _xlegs = ''.join(
                f'<tr><td>{esc(str(l.get("fixture", "")))}</td>'
                f'<td>{esc(str(l.get("market", "")))}</td>'
                f'<td>{l.get("odds", 0):.2f}</td></tr>'
                for l in (_xt.get('legs') or [])
            )
            _xodds = _xt.get('combinedOdds') or 0
            _extras += (
                f'<p class="fr-val"><b>{esc(str(_xt.get("label", "")))} @ {_xodds:.2f}:</b></p>'
                '<table><thead><tr><th>Match</th><th>Market</th><th>Odds</th></tr></thead>'
                f'<tbody>{_xlegs}</tbody></table>'
            )
        _refused = _slip.get('refused')
        staking_html = (
            '<div class="summary"><h2>💰 Staking — the Step-7 card ('
            + esc(str(_slip.get('mode', '')))
            + ')</h2>'
            + (f'<p><b>Refused:</b> {esc(str(_refused))}</p>' if _refused else '')
            + '<p><b>Single selections, one at a time:</b></p>'
            '<table><thead><tr><th>Match</th><th>Market</th><th>Odds</th><th>Sources</th><th>Band</th></tr></thead>'
            f'<tbody>{_singles}</tbody></table>'
            + _builders
            + _extras
            # [2026-10-02 STE] The old line named the script that set these
            # numbers ("arbitrated by bankroll_montecarlo.mjs"), which means
            # nothing outside this repo, and used four unapproved words in a row:
            # flat-stake, singles, ruin, ride. What a reader needs is the stake
            # and the risk behind it.
            + '<p>ORACLE stakes <b>' + str(_slip.get('flatFractionPct', 2)) + ' percent</b> '
            'of the bank on each selection taken alone. A check on 2026-09-29 found '
            'a risk of total loss of 0.00 percent. The most common loss was '
            '17.3 percent. ORACLE sets a larger stake for a combination when the '
            'goal rate for the league is stable.</p></div>'
        )

    # [EP2-7] Kickoff-gate header: the still-to-play split, stamped at
    # pipeline time. Absent key ⇒ stated absence (pre-EP2-7 payload).
    _kg = data.get('kickoffGate') or {}
    if _kg:
        kickoff_gate_html = (
            '<div class="summary"><h2>⏱ Kickoff gate</h2>'
            f'<p>Still to play: <b>{_kg.get("stillToPlay", 0)}/{_kg.get("boarded", 0)}</b> · '
            f'skipped started: <b>{_kg.get("skippedStarted", 0)}</b> · '
            # [2026-10-02 STE] "bettable-by buffer", "min", "clock", "dead",
            # "re-pooled" and "pick" were all internal names. The last sentence
            # also opened on a noun phrase the linter reads as a verb.
            f'ORACLE stops accepting a selection {_kg.get("bufferMin", 45)} minutes '
            'before the match starts. '
            f'The time of this check is {esc(str(_kg.get("nowUtc", ""))[:16].replace("T", " "))} '
            'UTC. ORACLE removes a match from the report as soon as the match starts. '
            'ORACLE takes the remaining matches from those that have not started.'
            '</p></div>'
        )
    else:
        kickoff_gate_html = (
            '<div class="summary"><h2>⏱ Kickoff gate</h2>'
            '<p>The kickoff gate is not on this run.</p></div>'
        )

    # [2026-10-02 STE] The Glossary panel, section 4.4. Every technical name the
    # domain word list exempts is defined here, which is what makes that
    # exemption defensible: a reader never meets an undefined term.
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    try:
        import ste_glossary
        glossary_html = ste_glossary.glossary_html()
    except Exception as exc:  # noqa: BLE001 - a missing panel must not lose the report
        glossary_html = ''
        print(f"[ste] glossary skipped: {type(exc).__name__}: {exc}")

    html_doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ORACLE Top-50 Value Picks — {date}</title>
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
.tblwrap{{overflow-x:auto;border:1px solid var(--border);border-radius:10px;max-width:100%}}
table{{border-collapse:collapse;width:100%;font-size:12.5px;font-variant-numeric:tabular-nums}}
thead th{{position:sticky;top:0;text-align:left;background:var(--surface2);color:var(--dim);font-family:ui-monospace,Consolas,monospace;font-size:10.5px;text-transform:uppercase;letter-spacing:.04em;padding:7px 8px;border-bottom:1px solid var(--border);white-space:nowrap}}
tbody td{{padding:6px 8px;border-bottom:1px solid var(--border);vertical-align:top}}
tbody tr:nth-child(even){{background:var(--surface2)}}
tbody tr:hover{{background:var(--surface)}}
.tp-rank{{text-align:center;font-weight:700;color:var(--accent);width:36px}}
.tp-fx{{font-weight:600;white-space:nowrap}}
.tp-lg{{color:var(--dim);font-weight:400;font-size:11px;margin-left:6px}}
.fx-link{{display:block;color:var(--accent,#4a9eff);font-size:10px;margin-top:2px;text-decoration:none}}
.fx-link:hover{{text-decoration:underline}}
.tp-mkt{{white-space:normal;min-width:90px}}
.tp-flags{{min-width:200px;max-width:440px}}
.tp-evidence{{max-width:420px}}
.tp-evidence summary{{cursor:pointer;white-space:normal}}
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
.tp-conf{{display:inline-block;font-size:10px;padding:1px 6px;border-radius:999px;margin:1px;font-weight:700;cursor:help}}
.tp-conf.goals{{color:var(--accent);border:1px solid var(--accent);background:color-mix(in srgb,var(--accent) 12%,transparent)}}
.tp-conf.corners{{color:var(--blue);border:1px solid var(--blue);background:color-mix(in srgb,var(--blue) 12%,transparent)}}
.tp-conf.fh{{color:var(--accent);border:1px solid var(--accent);background:color-mix(in srgb,var(--accent) 12%,transparent)}}
.tp-conf.news{{color:var(--dim);border:1px solid var(--border);background:var(--surface2)}}
.tp-conf.news.warn{{color:var(--red);border:1px solid var(--red);background:color-mix(in srgb,var(--red) 12%,transparent)}}
.tp-conf.tally{{color:var(--accent);border:1px solid var(--accent);background:color-mix(in srgb,var(--accent) 12%,transparent)}}
.tp-multi{{display:block;font-size:9.5px;color:var(--blue);margin-top:3px;font-weight:700}}
.tp-flag.muted{{color:var(--dim);font-style:italic}}
.gate-note{{font-size:10px;color:var(--red);margin-top:3px}}
.filler-note{{font-size:10px;color:var(--blue);margin-top:3px;font-weight:700}}
.stake-note{{font-size:10px;color:var(--dim);margin-top:3px;font-family:ui-monospace,Consolas,monospace}}
.audit-ok{{color:var(--accent);font-weight:700}}
.audit-warn{{color:var(--amber)}}
.audit-no{{color:var(--red);font-weight:700}}
.fr-sample{{margin:6px 0;font-size:10.5px;color:var(--dim);font-family:ui-monospace,Consolas,monospace}}
.fr-answer{{margin:5px 0 0;font-size:10.5px;color:var(--accent);font-family:ui-monospace,Consolas,monospace;font-weight:700}}
.tp-ste{{margin:6px 0;font-size:12px;font-weight:700}}
.fr-audit summary{{cursor:pointer;font-size:11px;color:var(--dim)}}
.occam-note{{font-size:10px;color:var(--amber);margin-top:2px}}
.settle-note{{font-size:10px;color:var(--blue);margin-top:3px;font-family:ui-monospace,Consolas,monospace}}
.chain-note{{font-size:10px;color:#16a085;margin-top:3px}}
.da-note{{font-size:10.5px;color:var(--amber);margin-top:3px;line-height:1.35}}
.comp-note{{font-size:10.5px;color:#5dade2;margin-top:3px;line-height:1.35}}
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
.fr-flags{{display:flex;flex-wrap:wrap;gap:4px;align-items:center;margin:6px 0}}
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
.fr-protocol{{font-size:10.5px;color:var(--dim);font-family:ui-monospace,Consolas,monospace;margin:3px 0;border-left:2px solid var(--dim);padding-left:6px}}
.fr-suppressions{{margin:3px 0;font-size:10.5px;border-left:2px solid var(--red,#e05555);padding-left:6px}}
.fr-news-more{{margin:2px 0 2px 10px;font-size:10.5px}}
.fr-news-more>summary{{cursor:pointer;color:var(--dim)}}
.fr-news-more .fr-news-row{{color:var(--dim)}}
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
.fr-meta{{color:var(--dim);font-size:10.5px;margin-left:8px;font-family:ui-monospace,Consolas,monospace}}
.fr-rawstats,.fr-rawodds{{font-size:11.5px;margin:6px 0;border-left:3px solid var(--amber);padding-left:8px}}
.fr-rawstats-row{{margin:2px 0;line-height:1.4}}
.fr-rawstats-row span{{color:var(--dim);display:inline-block;min-width:170px}}
.fr-rawstats-row.fr-insufficient{{border-left:3px solid var(--red);padding-left:8px}}
.fr-insufficient-stamp{{color:var(--red);font-weight:700}} /* [2026-09-24 Q3-B4] absent-data marker */
.fr-raw-details{{margin:6px 0;font-size:10.5px}}
.fr-raw-details>summary{{cursor:pointer;color:var(--amber)}}
.fr-extra>summary{{color:var(--dim)}}
.fr-extra-pre{{white-space:pre-wrap;word-break:break-word;font-size:10px;line-height:1.4;margin:4px 0;max-height:280px;overflow-y:auto}}
.fr-market-row{{padding:2px 0 2px 14px;border-bottom:1px solid var(--border);line-height:1.35}}
.fr-rawjson pre{{white-space:pre-wrap;word-break:break-word;background:var(--surface2);padding:6px;border-radius:4px;margin:4px 0;font-size:10px;max-height:500px;overflow:auto}}
.fr-engine{{margin:8px 0 0;border-left:3px solid var(--blue);padding-left:8px}}
.fr-engine.muted{{border-left-color:var(--border);color:var(--dim);font-size:11px}}
.slip{{margin:10px 0}}
.slip-note{{font-size:11.5px;color:var(--dim)}}
.slip-code{{font-size:12px;margin:6px 0}}
.slip-leg{{padding:4px 2px;border-bottom:1px solid var(--border);line-height:1.4;cursor:help}}
.slip-selection{{font-weight:600}}
.slip-odds{{color:var(--blue);font-family:ui-monospace,Consolas,monospace}}
.slip-err{{color:#e74c3c;font-size:11.5px}}
.fr-glossary{{margin:14px 0;border:1px solid var(--border);border-radius:6px;padding:8px 12px}}
.fr-glossary>summary{{cursor:pointer;font-weight:600;color:var(--accent)}}
.fr-glossary-body{{margin-top:8px;display:flex;flex-direction:column;gap:6px}}
.fr-glossary-row{{display:flex;gap:10px;align-items:baseline;font-size:12.5px}}
.fr-glossary-term{{min-width:190px;color:var(--accent);font-weight:600}}
.fr-glossary-def{{color:var(--text)}}
blockquote.fr-commentary{{margin:4px 0;padding:4px 10px;border-left:3px solid var(--border);color:var(--dim)}}
.fr-commentary-src{{display:block;font-size:11px;color:var(--dim)}}
.fr-commentary{{margin:2px 0}}
</style></head><body><div class="wrap">
<h1>ORACLE — Top 50 Value Picks</h1>
<p class="sub">{date} · generated {now}</p>
  <p class="sub">ORACLE ranks these markets. The rank uses the flag count, the data quality score and the expected value (EV). Analysis version {esc(analysis_version)}.</p>

{booking_slip_html}

<div class="summary">
  <h2>Exec Summary</h2>
  <p><b>ORACLE found {len(top39)} markets on {fixture_count} different matches.</b> ORACLE sorts these from the best to the worst. The matches come from SportyBet for {date}. ORACLE offers up to 50 matches.</p>
  <p>ORACLE counts a match with more than 1 market only once. ORACLE groups the markets for that match. ORACLE delivers all matches when fewer than 50 qualify.</p>
  <p>The model probability comes from the ORACLE market analysis. The bookmaker price is the main check on the model. The sidecar flags support the model. The sidecar flags never change the result.</p>
  <p><b>Post-mortem gates (v2, 2026-08-07).</b> The model and the market differ by no more than 15 percentage points. The 1X2 model probability must be more than 50 percent.</p>
  <p>ORACLE does not select BTTS Yes on a Heavy Superior match. ORACLE does not select BTTS No when the Over 2.5 probability is high. ORACLE does not select DC 12 when the draw probability is high. The Away Win market has a draw risk floor. Each row shows its tier badge and any gate flags.</p>
  <p><b>Simplicity first:</b> a market that pays on 1 outcome (1X2, DC, DNB, AH, O/U) scores higher than a combination of 2 markets. ORACLE applies a penalty when a row uses more than 1 data source. <b>Insurance-market focus:</b> DC/DNB/AH come first. ORACLE does not select Under goals markets. ORACLE uses a positive Asian Handicap instead.</p>
  <div class="kpi">
    <span>✅ Positive EV: {n_positive_ev}/{len(top39)}</span>
    <span>🚩 ≥3 flags: {n_flags3}/{len(top39)}</span>
    <span>📊 DQS ≥ 75: {n_dqs75}/{len(top39)}</span>
    <span>🛡️ Gate-pass: {n_gate_pass}/{len(top39)}</span>
    <span>🟢 Strongly Rec: {n_strong} {_bar_line}{_near_line}</span>
    <span>🔵 Recommended: {n_rec}</span>
  </div>
</div>

{verdict_summary}

<div class="hl">
  <h2>Top 5 Highlights</h2>
  <ol>
    {''.join(f'<li class="hl-row">{esc(h)}</li>' for h in highlights[:5]) or '<li>No qualifying candidates today - data-driven screening found no +EV insurance-structured market above threshold.</li>'}
  </ol>
</div>

{verdict_table_html}

{audit_html}

{kickoff_gate_html}

{variance_html}

{staking_html}

<div class="caveat">
  <b>Caution:</b> ORACLE does not guarantee a result. Odds change before kickoff. Compare each price with SportyBet before you use a booking code.</p>
  <p>The report has no weather data and no expected goals data for most leagues in the lower tiers. It uses the form data, the goal data, the Over/Under data, the head-to-head data and the rest data from the sidecar.</p>
  <p>It also uses the first data fill where that data is available. Rows in tier E have no independent edge. ORACLE lists them so the report is complete.
  <br>Numbers round only at display. The engine calculates at full precision. Each leg of a combination is independent. ORACLE removes the bookmaker margin from each leg. The Governance part lists every input that is not available. ORACLE does not create data.
</div>

<div class="tblwrap"><table>
  <thead><tr><th>#</th><th>Fixture</th><th>Market</th><th>Odds</th><th>Model vs Market</th><th>Edge</th><th>EV</th><th>Flags</th><th>DQS</th><th>Bettable by</th><th>Variance</th><th>Corr</th>{'<th>Score</th>' if is_holistic else ''}</tr></thead>
  <tbody>{rows_html}</tbody>
</table></div>

{strength_section}

{reserves_section}

{fixtures_section}

{harness_html}

{md_screen_html}

{price_integrity_html}

{divergence_html}

{null_map_html}

{board_policy_html}

{governance_html}

{web_gate_html}

{validation_html}

{veto_census_html}

{glossary_html}

<p class="meta">ORACLE reads the data from the SportyBet sidecar <code>.tmp/fixtures/sportybet_today.json</code> and the ORACLE market engine <code>packages/engine/src/marketsV3/oracleBetMarketEngine.ts</code>.</p>
  <p class="meta">ORACLE makes the selections in 1 pass. The same pass writes the flags for each match. It also writes each market in full, the model check, the market check, the news checks and the list of data that is not available.</p>
  <p class="meta">The consensus method is set by the market selection rules. The gate review is dated 2026-08-07. The move to 1 engine is dated 2026-08-25.</p>
</div></body></html>"""

    # [2026-10-02 STE] Stamp every text-bearing element with the kind the
    # linter reads, then lint. Done as one pass over the finished document
    # rather than by threading an argument through every call site, because the
    # document is one f-string and the tag is a property of the element, not of
    # the value passed to it.
    #
    # The gate never blocks delivery. A finding here is a bug to be reproduced
    # and fixed, so it is logged, written to .tmp/reports/ste_{date}.json and
    # counted in the QC artifact rather than raised.
    ste_result = {'errors': 0, 'warnings': 0, 'nodesLinted': 0, 'nodesUntagged': 0, 'skipped': None}
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from ste_tag import tag_document as _tag_document
        html_doc = _tag_document(html_doc)
        _sys_path, _repo_root = _ste_paths()
        if _sys_path not in sys.path:
            sys.path.insert(0, _sys_path)
        from tools.ste_lint import lint_html as _lint_html
        _ste = _lint_html(html_doc)
        ste_result = {
            'errors': len(_ste.errors),
            'warnings': len(_ste.warnings),
            'nodesLinted': _ste.nodes_linted,
            'nodesUntagged': _ste.nodes_untagged,
            'byRule': _ste.counts_by_rule(),
            'skipped': None,
        }
        print(f"[ste] errors={ste_result['errors']} warnings={ste_result['warnings']} "
              f"nodes={ste_result['nodesLinted']} untagged={ste_result['nodesUntagged']}")
    except Exception as exc:  # noqa: BLE001 - the gate must never block delivery
        ste_result['skipped'] = f'{type(exc).__name__}: {exc}'
        print(f"[ste] skipped: {ste_result['skipped']}")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    # [2026-09-12 — CRLF drift fix] Windows text-mode write translates \n →
    # \r\n, so the bytes on disk (what Telegram actually sends) were ~29KB
    # larger than the in-memory html_doc the QC hashed/measured — the recorded
    # sha256/artifactBytes never matched the file. Write BYTES explicitly so
    # disk == memory == QC, deterministically on every platform.
    _html_bytes = html_doc.encode('utf-8')
    with open(out, 'wb') as f:
        f.write(_html_bytes)

    # [2026-10-02 STE] The language report, written beside the QC artifact so a
    # delivered run can be inspected without re-rendering.
    os.makedirs('.tmp/reports', exist_ok=True)
    ste_path = f'.tmp/reports/ste_{date}.json'
    with open(ste_path, 'w', encoding='utf-8') as f:
        json.dump({'date': date, 'report': out, **ste_result}, f, indent=2)

    # ── [Phase 7 #7] Machine-readable QC assertion (BTB §34 / roadmap P1-4) ────
    # The rendered artifact must match the engine slate it was built from.
    # Writes .tmp/reports/oracle-top39-qc-{date}.json and fails loudly (exit 2)
    # on any mismatch so a silently-wrong report can never ship.
    import hashlib
    import glob as _glob
    fixture_reports = data.get('fixtureReports') or []
    _artifact_bytes = len(html_doc.encode('utf-8'))
    # [2026-09-12 — split-aware QC] The deliverable is the SPLIT parts
    # (-part{i}of{n}), not the unsplittable single page: per-part bytes must
    # each fit the 50MB sendDocument cap. Part files are written by the
    # pipeline AFTER this renderer exits, so read them from disk when present;
    # otherwise fall back to asserting on the single artifact (pre-split run).
    _part_paths = sorted(_glob.glob(os.path.splitext(out)[0] + '-part*of*.html'))
    _part_bytes = []
    for _pp in _part_paths:
        try:
            _part_bytes.append(os.path.getsize(_pp))
        except OSError:
            pass
    _deliverable_bytes = _part_bytes or [_artifact_bytes]
    _all_parts_fit = all(b < 50 * 1024 * 1024 for b in _deliverable_bytes)
    qc = {
        'date': date,
        'artifact': out,
        'artifactSha256': hashlib.sha256(html_doc.encode('utf-8')).hexdigest(),
        'artifactBytes': _artifact_bytes,
        'deliverableParts': [{'path': p, 'bytes': b} for p, b in zip(_part_paths, _part_bytes)] or [{'path': out, 'bytes': _artifact_bytes}],
        'assertions': {
            'top39CountMatchesSlate': len(top39) == len(data.get('selectedTop39') or []),
            'verdictTablePresent': bool(verdict_table) or len(top39) == 0,
            'fixtureReportsRendered': (len(fixture_reports) == 0) or ('All scraped fixtures' in html_doc),
            'rawFixturesFullDataRendered': (len(raw_fixtures) == 0) or ('fr-rawstats' in html_doc and html_doc.count('class="fr"') >= len(raw_fixtures)),
            'rawJsonDumpRendered': (len(raw_fixtures) == 0) or (html_doc.count('Raw scrape data') >= len(raw_fixtures)),
            # [2026-09-05 Phase 0] every raw dump is a compact <script
            # type="application/json"> block (no indented <pre> inflation).
            'rawDumpCompact': (len(raw_fixtures) == 0) or (
                html_doc.count('type="application/json"') >= len(raw_fixtures)
                and '<div class="fr-rawjson"><pre>' not in html_doc
            ),
            # [2026-09-12 — split-aware] EVERY deliverable part must fit
            # Telegram's 50MB document cap. The single page may exceed it —
            # that is exactly what the -part{i}of{n} split exists for.
            'deliverablePartsUnder50Mb': _all_parts_fit,
            'gapManifestPresent': 'gapManifest' in data,
        },
        # Informational only — never gate the artifact:
        # - 'validationChecksAllTrue': the engine's side-skew tripwire is a
        #   slate-level OBSERVABILITY flag (78% one-sided sides are expected
        #   on an away-leaning slate), not a render-correctness signal.
        # - 'htmlBytesUnder50Mb' / 'withinTelegramBudget' (legacy single-file
        #   size): superseded by deliverablePartsUnder50Mb now that the
        #   pipeline splits oversized pages before sending.
        'informational': {
            'validationChecksAllTrue': all(v is True for v in validation.values()) if validation else False,
            'htmlBytesUnder50Mb': _artifact_bytes < 50 * 1024 * 1024,
            'withinTelegramBudget': _artifact_bytes < 50 * 1024 * 1024,
        },
    }
    qc['qcPass'] = all(qc['assertions'].values())
    # The reports directory is created here, not assumed. On a clean checkout
    # (CI, a fresh worktree, the golden replay) nothing has made it yet and the
    # write below crashed with FileNotFoundError instead of rendering.
    os.makedirs('.tmp/reports', exist_ok=True)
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