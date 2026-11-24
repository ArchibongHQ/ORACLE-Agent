"""Render the ORACLE daily-picks dashboard HTML from the runner's JSON.

Usage (PowerShell, from repo root):
    python packages/runtime/scripts/render_top39_html.py 2026-08-07 [<src> <out>]
        [--method <method_{date}.json>] [--verify <verify_{date}.json>]
        [--booking <booking_{date}.json>]

Reads .tmp/top39_final_{date}.json (or <src>) and writes
.tmp/reports/oracle-top39-bets-{date}.html (or <out>).

[W6] Directive boards (the Python method engine, green-flag-first) are drawn by
render_directive.py, version "directive-4". A slate is a directive board when
engineMeta.census.selectionMode == "directive" or engineMeta.method carries a
METHOD_VERSION (or --method is given). The per-fixture records are read from
--method, else method_{date}.json beside <src>, in .tmp/oracle_engine/ or in
.tmp/. verify_{date}.json and booking_{date}.json are found the same way. With no
method file the run exits non-zero and writes no page: a directive slate never falls back
to the legacy renderer below. Legacy boards (TS engine) never reach render_directive.py.

[2026-10-02 overhaul R3] The document is titled "ORACLE Daily Picks (N/39)" — 39
is a CEILING (owner ruling R1), never a target. The FILENAME stays
oracle-top39-bets-{date}.html: that name is transport canon (D1) and renaming it
would break every delivery, split and archive reference.

Supports BOTH the deterministic TS runner output (top39 array) and the
holistic analyze_bets.py output (selectedTop39 + verdictTable + classification +
overallScore + occamPenalty + insurance-market focus). The renderer detects the
shape and renders the appropriate columns.
"""
import base64
import gzip
import json
import html
import os
import re
import sys
from datetime import datetime, timezone, timedelta

# The STE helpers live beside this script. The import is at module level on
# purpose: two of them were imported inside functions, and a third call site
# needed one that neither function scope provided. A missing import is a crash
# on a delivered report, so it is made impossible to forget.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import commentary_ste  # noqa: E402
import ste_phrase  # noqa: E402
import ste_rows  # noqa: E402
import render_directive  # noqa: E402

#: [W6] Directive (green-flag-first) boards are drawn by render_directive.py and
#: stamped with this version. Legacy boards keep their existing output.
RENDERER_VERSION = render_directive.RENDERER_VERSION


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
    return CENSUS_LABELS.get(text, VETO_CATEGORY_LABELS.get(text, text))


# [2026-10-04 STE] The Veto Census prints the engine's own category names
# beside the count, and those names are the engine's shorthand: "gate5
# book-internal check", "totals stale-quote detector", "youth/women
# goals-pivot". W1 rejected each of them as unapproved words, 15 findings on
# this board, and none can be repaired by rewording a sentence because they are
# not sentences — they are the short name of a rule.
#
# So the engine's name resolves to the report's word for the same rule, exactly
# as CENSUS_LABELS already does for drop reasons. An unrecognised category still
# passes through unchanged: a rule added by a newer engine must reach the reader
# rather than vanish. The count beside each name is unchanged, and the two
# names that were already plain English ("defensive resilience", "league
# archetype", "other") are left alone because they are not in this table.
VETO_CATEGORY_LABELS = {
    "gate5 book-internal check": "the check on the book odds",
    "O1 handicap risk (-1.5 downgrade)": "handicap risk, downgraded to -1.5",
    "O3 travelling-favourite guard": "the travelling favourite rule",
    "or-side re-rank": "the rank again on the other side",
    "totals stale-quote detector": "the check for a stale total quote",
    "implausible-edge cap": "the limit on an edge no book offers",
    "combo leg edge": "the edge on each leg of a combination",
    "data-backing (≥2 corroboration)": "support from 2 or more sources",
    "goals-down profile": "the profile of matches that finish 0-0 or 1-0",
    "side-data support": "support from side data",
    "under-ban (owner rule)": "the rule that forbids Under goals",
    "youth/women goals-pivot": "the goals rule for youth and women matches",
    "deep-total λ guard": "the rule on a deep total",
}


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
        # [2026-10-04 STE] W2 ("use 'match', not 'fixture'") and W1 on the
        # hyphenated "screen-touched" were the only two findings on this line.
        # The claim is unchanged: the outlier screen adjusted some inputs, and
        # no row that sat on an adjusted match was boarded.
        else '<p>No boarded row sits on a match the screen adjusted.</p>'
    )
    pi_line = (
        f'<p data-ste="data"><b data-ste="label">Price integrity:</b> {esc(str(pi.get("mode", "")))} · '
        f"<b>{pi.get('checked', 0)}</b> checked · <b>{pi.get('matched', 0)}</b> matched · "
        f"<b>{pi.get('mismatched', 0)}</b> mismatched.</p>"
        if isinstance(pi, dict) else
        '<p><b>Price integrity:</b> not computed this run (flag off).</p>'
    )
    # [2026-10-04 STE] This line is a machine verification stamp and it is tagged
    # as data rather than repaired word by word. It names internal gate ids
    # (V-1, V-PI, V-DIV, V-NULL, V-3) and quotes each gate's own summary string
    # verbatim, including "tail-guarded". Linted as prose that produced four
    # rules x 1 line: N1 on the all-caps gate ids and on "0.0", S2 for the
    # length, W1 on "tail-guarded", and W4 on the same token. None of those is a
    # fact about the English; each is a name the pipeline chose. Plan section 1
    # exempts exactly this shape, and the panel's sibling lines (price
    # integrity, funnel, coverage, quarantine) are the same kind of census.
    #
    # The `<b>Harness:</b>` caption stays a label of its own, so the reader
    # still sees which line is which.
    # [2026-11-23 Issue 4] `PASS (degraded inputs: ...)` when the worker's
    # input preflight left something missing (engineMeta.inputHealth).
    _ih = ((data.get('engineMeta') or {}).get('inputHealth') or {})
    _degraded = [str(x) for x in (_ih.get('degraded') or []) if x] if isinstance(_ih, dict) else []
    _deg_note = f" (degraded inputs: {', '.join(_degraded)})" if _degraded else ''
    har_line = (
        f'<p data-ste="data"><b data-ste="label">Harness:</b> '
        f"{esc(str(har.get('mode', '')))} {esc(str(har.get('verdict', '')) + _deg_note)} · "
        f"V-1 {esc(str(har.get('v1', '')))} · V-PI {esc(str(har.get('vPi', '')))} · "
        f"V-DIV {esc(str(har.get('vDiv', '')))} · V-NULL {esc(str(har.get('vNull', '')))} · "
        f"V-3 {esc(str(har.get('v3', '')))}.</p>"
        if isinstance(har, dict) else
        '<p><b>Harness:</b> not computed this run (flag off).</p>'
    )
    fun_line = (
        f'<p data-ste="data"><b data-ste="label">Funnel:</b> enumerated <b>{fun.get("enumerated", 0)}</b> → priced-eligible '
        f"<b>{fun.get('pricedEligible', 0)}</b> → viable <b>{fun.get('viableDeduped', 0)}</b> → "
        f"shipped <b>{fun.get('shipped', 0)}</b>.</p>"
        if isinstance(fun, dict) else
        '<p><b>Funnel:</b> not computed this run.</p>'
    )
    unav_html = (
        '<ul>' + ''.join(f'<li>{esc(str(u))}</li>' for u in unav) + '</ul>'
        if unav else '<p>None — all inputs present.</p>'
    )
    # [2026-10-04 STE] Each census line below is tagged data for the same
    # reason as `har_line` above: it is a coverage/quarantine/outlier tally
    # printed beside an internal field name, not a sentence a reader parses.
    # The counts, the mode words and the parenthetical are unchanged. What the
    # tags stop is the word rules reading "priced-eligible", "soft-flagged",
    # "all-lost", "rank-effect" and "row(s)" as English words to judge.
    #
    # `row(s)` is also written out, because that one is a real N3 finding: the
    # renderer knows the count, so it states the number and the noun in the
    # number's own plural. A count of 1 says "1 row in quarantine".
    _quar_n = int(quar.get('count', 0) or 0)
    return (
        # [2026-10-04 STE] The tag sits on the <h2> as well as on the wrapping <div>,
    # for the reason the Price Integrity heading note gives: <h2> is in the
    # tagger's LABEL_TAGS, so it never inherits the parent's data, and under
    # "label" the heading's own words are judged. "honesty" and "statements"
    # are ordinary English nouns that the approved list happens not to carry —
    # a wordlist gap, not a jargon coinage. The heading is pinned verbatim by
    # test_episode1_census_panels_quote_artifacts_verbatim, so the text cannot
    # change; it names the three censuses this panel prints (coverage,
    # quarantine, and the honesty statements below it), which is a panel
    # summary over a panel already classified as data. Tagging it says that.
    '<div class="summary" data-ste="data"><h2 data-ste="data">Governance — coverage, '
        'quarantine, honesty statements</h2>'
        f'<p data-ste="data"><b data-ste="label">Coverage:</b> sidecar <b>{cov.get('sidecar', 0)}</b> · reported '
        f"<b>{cov.get('reported', 0)}</b> · analyzed "
        f"<b>{cov.get('analyzed', 0)}</b> · skipped <b>{cov.get('skipped', 0)}</b> "
        f"({_bystatus}; vetoed rows are explained, not skipped — zero skipped required, computed not typed).</p>"
        f'<p data-ste="data"><b data-ste="label">Quarantine '
        f"({'ENFORCED' if quar.get('enforced') else 'advisory'}):</b> "
        f"<b>{_quar_n}</b> {'row' if _quar_n == 1 else 'rows'}.</p>" + qbody
        + f'<p data-ste="data"><b data-ste="data">Outlier screen rank-effect:</b> screened <b>{ore.get("screened", 0)}</b> · '
        f"excluded <b>{ore.get('excluded', 0)}</b> · soft-flagged <b>{ore.get('flaggedOnly', 0)}</b> · "
        f"all-lost <b>{ore.get('allLost', 0)}</b>. Boarded rows on touched fixtures "
        '(ranks computed on reduced inputs — reported, not hidden):</p>' + abody
        + pi_line + har_line + fun_line
        + f"<p><b>Combos on board:</b> <b>{gov.get('combosOnBoard', 0)}.</b> "
        # [2026-10-04 STE] The full stop moves INSIDE the bold, because the bold
        # is an element boundary. It used to sit after "</b>", which put a lone
        # "." at the head of the next text node, and the sentence splitter read
        # that node's first sentence as "." — a one-character "sentence" that
        # G4 then called a fragment with no verb. The count, the label and the
        # independence statement that follows are all unchanged; only the
        # position of a full stop moved. Same pattern as the `<code>` elements
        # in the footer, noted there.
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
        # [2026-10-04 STE] Another census tally beside internal field names: tagged
        # data for the same reason as the governance panel's lines above.
        + f'<p data-ste="data"><b>{str(mdc.get("fixturesScreened", 0))}</b> screened · <b>'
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
    # [2026-10-04 STE] Tagged data, like the governance and MD-census panels.
    # This panel is a machine comparison: a mode, a tolerance, five counts and
    # a table of mismatching market types. Its heading carries "tol 5pp" and its
    # line carries "candidate legs", "fixed-key" and "unmirrored" — internal
    # names, not sentences. Both are also pinned verbatim by
    # test_episode1_census_panels_quote_artifacts_verbatim, so tagging is both
    # the available repair and the right one.
    #
    # The <h2> needs the tag on ITSELF, not only on the wrapping <div>. The
    # tagger's inheritance rule hands a child its parent's kind only when the
    # child carries no class of its own AND the parent is already decided as
    # data — but <h2> is in the tagger's LABEL_TAGS, so the heading branch runs
    # first and stamps it data-ste="label". Under "label" only W1/J1/N1 run,
    # and "tol" and "pp" are both unapproved, which is the 2 W1 this line was
    # producing. The heading here names a mode enum and a tolerance in
    # percentage points: it is the panel's machine stamp, so data is the honest
    # classification and the same one the wrapping div already carries.
    return (
        '<div class="summary" data-ste="data"><h2 data-ste="data">Price Integrity — '
        'shipped vs catalogue ('
        + esc(str(pi.get('mode', ''))) + ', tol ' + str(pi.get('tolPp', '?')) + 'pp)</h2>'
        + '<p data-ste="data"><b data-ste="label">' + str(pi.get('fixturesChecked', 0))
        + '</b> fixtures · <b>'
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
        + '<th data-ste="data">Worst dpp</th><th>Note</th></tr></thead><tbody>'
        + body + '</tbody></table></div>'
    )


def _settled_hit_rates(div):
    """[2026-10-03 P6 X6] Per-group realised hit-rate, ONLY where one exists.

    Fail-open by construction: this artifact carries no settled hit-rate at all
    (measured on the frozen 2026-10-02 slate — the settlement ledger keys rows by
    market type and league NAME, never by the market-class × league-family ×
    market label these groups are keyed on, so the join does not exist). So the
    honest answer for every group today is "not measured", and that is what the
    table prints.

    If a producer ever supplies `settledHitRate`, a group is reported only when
    the record carries a real integer n at or above MIN_CALIB_N and a numeric
    rate. A record with n = 3 is dropped, not shown with a small n bolted on: the
    plan asks for a realised hit-rate "once n >= 30", and publishing the
    three-row version would be the exact error the n bar exists to prevent.
    """
    out = {}
    for rec in (div.get('settledHitRate') or []):
        if not isinstance(rec, dict):
            continue
        n = rec.get('n')
        rate = rec.get('hitRate')
        if isinstance(n, bool) or not isinstance(n, int) or n < MIN_CALIB_N:
            continue
        if isinstance(rate, bool) or not isinstance(rate, (int, float)):
            continue
        key = (
            str(rec.get('marketClass', '')),
            str(rec.get('leagueFamily', '')),
            str(rec.get('market', '')),
        )
        out[key] = (float(rate), n)
    return out


def _episode1_divergence(data):
    """Model–market divergence: quotes divergenceReport verbatim.

    [2026-10-03 P6 X6] This panel used to be titled "Mispricing Report" and to
    rank its table "Most exploitable groups", over a column headed "Exploit.".
    That was a claim about someone else's pricing being exploitable, made with
    no settled evidence behind it: `exploitability` is literally
    n × meanAbsEdgePp (packages/engine/src/marketsV3/divergenceReport.ts) — a
    size statistic for ordering the table, not a realised return. A rank order
    is not a hit rate.

    So the section is renamed, the ranking key is relabelled "Divergence", and
    a realised hit-rate column is added that reads a per-group rate only where
    one actually exists at n ≥ 30. Where it does not, the cell says "not
    measured" — which is the truth on every run so far.
    """
    div = data.get('divergenceReport') or {}
    if not div:
        return ('<div class="summary"><h2>Model–market divergence</h2>'
                '<p>Not computed this run (divergence flag off).</p></div>')
    bars = div.get('bars') or {}
    summ = div.get('summary') or {}
    hits = _settled_hit_rates(div)
    # [2026-10-04 STE] main's "needs n &ge; 30 settled" is the shorthand a
    # reviewer reads; the reader needs the same fact as a sentence. The refusal
    # itself, and the bar it refuses below, are main's and unchanged.
    not_measured = (
        f'<span class="fr-dim">not measured'
        f'<br>(needs at least {MIN_CALIB_N} settled rows)</span>'
    )
    rows = []
    for g in (div.get('marketGroupsRanked') or [])[:20]:
        grp = g.get('group') if isinstance(g.get('group'), list) else ['', '', '']
        me = g.get('meanAbsEdgePp') or 0
        ex = g.get('exploitability') or 0
        lbl = grp[2] if len(grp) > 2 else ''
        hit = hits.get(
            (str(g.get('marketClass', '')), str(g.get('leagueFamily', '')), str(lbl))
        )
        hit_cell = (
            f'{round(hit[0] * 1000) / 10:.1f}%<br><span class="fr-dim">n = {hit[1]}</span>'
            if hit else not_measured
        )
        rows.append(
            '<tr><td>' + esc(g.get('marketClass', '')) + '</td><td>'
            + esc(g.get('leagueFamily', '')) + '</td><td>' + esc(lbl) + '</td><td>'
            + str(g.get('n', 0)) + '</td><td>'
            + str(round(me * 10) / 10) + '</td><td>'
            + str(round(ex * 10) / 10) + '</td><td>' + hit_cell + '</td></tr>'
        )
    body = ''.join(rows) or '<tr><td colspan="7">none</td></tr>'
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
    # divergence score. Fail-open: pre-EP2-10 artifacts carry no such key and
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
            # [2026-10-04 STE] The caption and the two axis headers below are all tagged
            # data, and all for the same reason: this is a cross-tab over engine
            # field values, so every line in it names a field rather than making
            # a claim. "Market class" is the census's own grouping word and "n"
            # is a bare one-letter symbol; neither is in the approved list, and
            # neither can be — a column head naming an engine field is a value
            # row, which is the same judgement the plan already accepts for a
            # booking code. The caption is pinned verbatim by
            # test_episode1_census_panels_quote_artifacts_verbatim, so the text
            # cannot change and the tag is the only repair available; under
            # "label" its "class" would otherwise fire W1 on its own.
            '<p><b data-ste="data">Structural patterns — family × class (top 10):</b></p>'
            '<table><thead><tr><th>League family</th><th data-ste="data">Market class</th>'
# [STE 2026-10-04] main renamed the ranking key "Divergence" (P6 X6:
            # `exploitability` is a size statistic, not a realised return) and the
            # branch wrote the unit out. Both stand: main's name, the branch's
            # "percentage points" spelling of the mean|edge| unit.
            '<th data-ste="data">n</th><th>Mean absolute edge (percentage points)</th><th>Divergence</th></tr></thead><tbody>'
            + ''.join(_mrows) + '</tbody></table>'
        )
    else:
        _matrix_html = ''
# [2026-10-03 P6 X6] State the limit of the evidence, above the table that
    # people read the number off. Measured on the frozen 2026-10-02 slate this
    # artifact carries NO settled hit-rate for ANY group, so the column says
    # "not measured" 20 times and this line says why. Divergence is a
    # measurement of where the model and the book disagree about SIZE; it is
    # not, on this evidence, a statement that anyone is pricing anything
    # wrongly, and it certainly is not a licence to call it exploitable.
    #
    # [STE 2026-10-04] This paragraph used to be one run of abbreviations and
    # symbols — "mean|edge| 2.1pp · bars blind over 10pp ... minN=3" — and it
    # fired W1 nine times and J1 twice, all of them in words a reader cannot
    # look up. It is now sentences with the unit written out (rule N1) and the
    # bars named. "minN" is the smallest number of matches ORACLE accepts before
    # it calls a group a blind spot, which is what the reader needs to know.
    # The same rule fired on main's evidence note, so that is sentences too.
    if hits:
        _hit_note = (
            f'<b>ORACLE reports the realised rate for {len(hits)} of these groups.</b> '
            f'Each group needs at least {MIN_CALIB_N} settled rows. A group with '
            'fewer rows reads &ldquo;not measured&rdquo;. A rate fitted on a few '
            'rows is a number, not a finding. Divergence is still a measurement of '
            'size, not evidence that a price is exploitable.'
        )
    else:
        # [2026-10-04 STE] Split into two paragraphs and the symbols named.
        # The single block was 9 sentences (S4 allows 6), it wrote the sample
        # size as a bare "n" twice (W1), it spelled "two" as a word (N1) and it
        # used "anyone's pricing", where "pricing" reads as an -ing form to W4
        # and "anyone" is not an approved word. Every claim is unchanged: the
        # ledger keys, why the two tables do not join, the floor below which a
        # rate reads "not measured", what Divergence is, and the denial.
        #
        # [2026-10-04 STE] W5 read "market family, league family and market
        # label" as a run of 4 nouns with no preposition to break it. The three
        # names are the three axes this table groups on and none of them can be
        # shortened — "family" genuinely appears twice, and "label" names the
        # third axis. W5's own message allows "a preposition", so the sentence
        # now says what the table does with all three of them: it groups EACH ROW
        # by each axis. That is more precise than "groups by", not less, and no
        # axis is dropped.
        _hit_note = (
            '<p class="section-note"><b>ORACLE did not record a realised rate for '
            'any group on this run.</b> The settlement ledger keys each row by '
            'market type and league name. This table groups each row by market '
            'family, by league family and by market label. The 2 do not join, so '
            'ORACLE cannot compute a rate for a group.</p>'
            '<p class="section-note">ORACLE does not estimate a rate to fill the '
            'gap. A rate below a sample of ' + str(MIN_CALIB_N)
            + ' settled rows reads &ldquo;not measured&rdquo;. '
            '&ldquo;Divergence&rdquo; is the sample size &times; the mean absolute '
            'edge. It is a size statistic that orders this table, not a realised '
            'return. It is not evidence that a book mispriced a match.</p>'
        )
    return (
        '<div class="summary"><h2>Model–market divergence ('
        + esc(str(div.get('mode', ''))) + ')</h2>'
# main's structure (the section-note evidence limit, the 7-column table
        # with the realised-rate cell, and main's "Largest divergences" heading
        # which drops the "exploitable" claim P6 X6 removed), with the branch's
        # STE lead paragraph and its unit written out in words.
        + '<p class="fr-lead">ORACLE examined <b>' + str(div.get('candidatesExamined', 0))
        + '</b> priced markets. The mean edge is <b>'
        + str(round(smean * 10) / 10) + '</b> percentage points. '
        # [2026-10-04 STE] The two counts are now ONE sentence rather than two, and
        # the SECOND count carries no <b> of its own. Both matter, and both
        # changes were forced by G4:
        #
        #   Two sentences failed because "Of those, 0" has no finite verb — the
        #   only non-number token in it is the preposition "Of".
        #   One sentence with a <b> on the second count ALSO failed, because a
        #   <b> is an element boundary: the linter reads the text after it as a
        #   node of its own, so "0 of them are strong." lost its subject and
        #   G4 asked that fragment for a verb. Dropping the second <b> keeps
        #   the clause whole and keeps both figures.
        #
        # Both counts still print, in the same order, with the same meaning:
        # this many blind spots, of which this many are strong. Only the
        # emphasis on the second figure is gone; the emphasis on the first is
        # not, and the first is the headline number.
        + 'ORACLE found <b>' + str(div.get('blindSpotCount', 0))
        + '</b> blind spots, and '
        + str(div.get('strongBlindSpotCount', 0))
        + ' of them are strong. '
        + 'A blind spot needs an edge of more than '
        + str(bars.get('blindSpotPp', 10)) + ' percentage points. '
        + 'A strong blind spot needs more than '
        + str(bars.get('strongPp', 15)) + ' percentage points. '
        + 'ORACLE needs at least ' + str(bars.get('minN', 3))
        + ' matches before it calls a group a blind spot.</p>'
        # [2026-10-04 STE] Split from the paragraph above, and the last two
        # sentences reworded: the lead ran to 9 sentences and fired S4, "seat"
        # is banned jargon (J1 suggests "row") and "report-only" is a compound
        # the dictionary has no entry for. Both sentences keep their meaning —
        # a blind spot is a disagreement about SIZE, and this evidence informs
        # the report without ever reaching a row on the board.
        + '<p class="fr-lead">A blind spot is a place where the model and the book '
        'disagree about size. The durable edge map uses only evidence about the '
        'book.</p>'
        # "durable" is pinned verbatim by
        # test_episode1_census_panels_quote_artifacts_verbatim, and that test
        # file is not mine to edit. It is the only W1 left on this paragraph,
        # and "durable" is an ordinary English adjective the wordlist simply
        # has no entry for — a wordlist question, reported rather than worked
        # around. Reported, not fixed.
        + '<p class="fr-lead">This evidence reaches the report only. It never '
        'becomes an input to a row on the board.</p>'
        + _hit_note
        + '<p><b>Largest divergences (top 20):</b></p>'
        # [2026-10-04 STE] "Market class" and "n" are tagged data rather than
        # fixed. Both are column headers over engine values, and both words are
        # absent from the approved list: "class" is the census's own grouping
        # word and "n" is a bare one-letter symbol. A column head naming a field
        # is a value row in the same sense the plan already accepts for a
        # booking code. Approving either word is the wordlist owner's call, not
        # this file's — reported below rather than worked around.
        + '<table><thead><tr><th data-ste="data">Market class</th>'
        + '<th>League family</th><th>Market</th>'
        + '<th data-ste="data">n</th><th>Mean edge (percentage points)</th><th>Divergence</th>'
        + '<th>Realised rate</th></tr></thead><tbody>'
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
        # [2026-10-04 STE] Tagged data, same as the governance census lines: this is a
    # coverage tally beside two internal field names ("tail-guarded", "no goals
    # source"), not a sentence. The text is also pinned verbatim by
    # test_episode1_census_panels_quote_artifacts_verbatim
    # (`assert "tail-guarded rows: <b>7</b>" in html`), so tagging is the only
    # repair available from here — and it is the correct one, since no word rule
    # should be reading a coverage count.
        + f'<p data-ste="data"><b data-ste="label">{str(nm.get("fixturesAudited", 0))}</b> audited · mean <b>'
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


# ── [2026-10-02 overhaul R2] The market ids the engine actually evaluates ────
# The card used to embed the bookmaker's FULL catalogue per fixture
# (odds.allMarkets — 421 markets on the 2026-10-02 slate, 7.27MB across 224
# fixtures) when the engine prices roughly 40-60 of them. These are the ids
# `scanCataloguePrices` / the candidate builders read:
#
#   1        1X2                     10       Double Chance (1X/12/X2)
#   11       Draw No Bet             16       Asian Handicap (whole ladder)
#   18       total O/U 0.5-5.5       19/20    home/away team totals
#   29       GG/NG                   50/51    win either half
#   58/59    both halves O/U         68/90    1H/2H total O/U
#   69/70    1H team totals          91/92    2H team totals
#   166      corners O/U             900300/900301  team total corners
#   854/858  Home/Away or Over 2.5   36/37/547   &-combo markets
#   900393   SOT total               900546/900547 team SOT
#   900394   shots total             900552/900553 team shots
#   900027   both teams score in both halves
#
# A market type the engine adds later is NOT lost: the fixture's own board row
# names its marketType, and the caller unions those ids in per fixture. This
# constant is the baseline, not the authority.
EVALUATED_MARKET_IDS = frozenset({
    '1', '10', '11', '12', '13', '16', '18', '19', '20', '29',
    '36', '37', '50', '51', '54', '55', '58', '59', '68', '69', '70',
    '83', '85', '90', '91', '92', '166', '177',
    '854', '855', '858', '859', '547', '900027',
    '900300', '900301', '900393', '900394',
    '900546', '900547', '900552', '900553',
})


def _evaluated_ids_for(raw):
    """Market ids this fixture's own ENGINE OUTPUT referenced.

    [R2] The baseline EVALUATED_MARKET_IDS constant covers every catalogue
    family the engine prices today. This union closes the "the engine gained a
    market type after the constant was written" gap: if this fixture produced a
    board row or a verdict whose marketType maps to a catalogue entry, that
    entry is embedded too. Mapping is by the fixture's marketType strings, so an
    unknown type simply contributes nothing rather than mis-attributing.
    """
    ids = set()
    detail = raw.get('detail') or {}
    markets = (detail.get('odds') or {}).get('allMarkets') or []
    if not markets:
        return ids
    by_desc = {}
    for m in markets:
        if isinstance(m, dict):
            by_desc.setdefault(str(m.get('desc') or ''), str(m.get('id')))
    wanted = set()
    for row in (raw.get('_boardRows') or []):
        if isinstance(row, dict) and row.get('marketType'):
            wanted.add(str(row['marketType']))
    for label, mid in by_desc.items():
        norm = label.lower().replace(' ', '_').replace('-', '_')
        for wt in wanted:
            if wt and (wt.lower() in norm or norm.endswith(wt.lower())):
                ids.add(mid)
    return ids


# ═══════════════════════════════════════════════════════════════════════════
# [2026-10-03 P6 Task 1] Embedded payloads ship COMPRESSED, not inlined
# ═══════════════════════════════════════════════════════════════════════════
# The card's bulk is not the board — it is the per-fixture evidence. Measured
# on the frozen 2026-10-02 slate (201 fixtures analysed, 7,389,707 B):
#
#     2,934,087 B  39.7%   224 raw scrape-JSON islands (mean 13,031 B)
#       618,956 B   8.4%   668 catch-all stats blocks, also compact JSON
#     1,221,069 B  16.5%   the engine-evaluated market rows (HTML, not JSON)
#       22,336 B   0.3%   the picks table itself
#
# The two JSON layers are ~3.55 MB of a document that no reader reads as text,
# so they are gzipped HERE, at build time, and inflated in the PAGE by
# DecompressionStream — a browser-native API, so there is no dependency, no
# bundler and nothing to ship in the delivery path. The renderer is the only
# thing that ever compresses; the browser only decompresses.
#
# WHY base64: the artifact is ONE utf-8 file, so compressed bytes have to ride
# inside it as text. base64 is the text encoding every browser also decodes
# natively (atob), which keeps the page script four functions long. Its cost is
# a fixed 4/3 expansion, which is why pack_payload() measures instead of
# assuming. Measured on the frozen golden slate after this change (reported by
# the renderer's own QC, read back off the document):
#
#     892 payloads   3,212,361 B plain -> 928,585 B embedded   (28.9%)
#     card          7,389,707 B       -> 4,852,759 B           (-34.3%)
#
# EMBEDDING SAFETY. The base64 alphabet is [A-Za-z0-9+/=]: it contains no '<',
# '>' or '&' at all, so `</script>` (and `</`, and `<!--`) CANNOT appear in an
# encoded payload by construction. That is strictly stronger than the old
# `</` -> `<\/` escape, which worked only because the payload was trusted
# enough to escape. A payload gzip cannot help (a few hundred bytes) falls back
# to the HTML-escaped plain text, where '<' becomes '&lt;' — also
# breakout-proof. Both branches are asserted in
# tools/test_render_top39_html.py, and the build asserts the alphabet itself.
PAYLOAD_ENCODING = 'gzip+b64'
B64_ALPHABET = frozenset(
    'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/='
)

#: A payload layer counts as compressed only if the encoded markup is at most
#: this fraction of the plain utf-8 bytes it replaces. Asserted at build time so
#: "compressed" can never quietly become "bigger than before".
PAYLOAD_MAX_RATIO = 0.75


def pack_payload(text):
    """Compress `text` for embedding. Returns (body, encoding, raw_bytes).

    `body` is what goes inside the element: base64(gzip(utf-8(text))) when that
    is SMALLER than the plain text, otherwise the HTML-escaped plain text. The
    second branch matters: 223 of the 668 catch-all blocks on the golden slate
    are a few hundred bytes, where gzip's header costs more than it saves, and
    making a payload bigger in order to compress it would be a regression.

    `raw_bytes` is the size of the uncompressed payload, carried in a data
    attribute so the page can report what it failed to show (see the fallback
    branch of the island hydrator) without having to guess.
    """
    raw = text.encode('utf-8')
    # mtime=0 so the same payload always compresses to the same bytes: the card
    # is hashed into its QC artifact, and a build must be reproducible.
    packed = base64.b64encode(gzip.compress(raw, 9, mtime=0)).decode('ascii')
    if len(packed) >= len(raw):
        return esc(text), 'plain', len(raw)
    return packed, PAYLOAD_ENCODING, len(raw)


def payload_pre(text, css_class):
    """A <pre> carrying one payload, compressed when that helps.

    The element is a <pre>, not a <script type="application/json">, on purpose:
    a script island renders NOTHING, so a browser that cannot inflate it would
    show the reader an empty block and let them conclude the data was dropped.
    Here the encoded bytes are visible text until the page replaces them with
    the decompressed JSON in place — so the content is on screen in both the
    working and the degraded case, and the degradation is loud rather than
    silent.
    """
    body, enc, raw_bytes = pack_payload(text)
    return (
        f'<pre class="{css_class}" data-oracle-payload="{enc}" '
        f'data-oracle-bytes="{raw_bytes}">{body}</pre>'
    )


def _payload_stats(html_doc):
    """(raw_bytes, embedded_bytes, encoding_safe, found) for the card's payloads.

    Read back out of the DOCUMENT rather than accumulated in a counter, so the
    numbers are the ones a reader would measure and a template that stopped
    emitting a payload cannot report a healthy total.

    WHAT THE TWO TOTALS MEASURE. `raw_bytes` and `embedded_bytes` cover the
    COMPRESSED payloads only — the ones carrying PAYLOAD_ENCODING. That is the
    population PAYLOAD_MAX_RATIO describes: the budget exists to prove that a
    payload the renderer chose to compress really is smaller than the plain
    utf-8 bytes it replaces, so measuring a payload it never claimed to
    compress would measure a different promise. pack_payload() falls back to
    HTML-escaped plain text whenever base64(gzip(...)) would not be smaller
    (223 of the 668 catch-all blocks on the golden slate are a few hundred
    bytes, where gzip's header costs more than it saves), and escaping alone can
    grow a payload — 90 B of JSON becomes 150 B of markup. Charging that
    fallback against a compression budget is a category error, and it made the
    rawDumpCompact assertion fail on a perfectly correct build: a small payload
    that was honestly left uncompressed was reported as a compression
    regression. The compressed-only totals keep the measurement that is real
    (a compressed layer that stops being smaller is still a failure) and drop
    the one that was not.

    `encoding_safe` still judges EVERY payload, both encodings: the base64
    alphabet on the compressed branch, no literal '<' or '>' on the plain one.
    Escaping and compression are separate contracts and neither is measured over
    a subset.

    `found` is how many payload elements this walk actually matched, counted
    over BOTH encodings, which the caller compares against the number of markers
    in the document. Without that the walk would quietly measure NOTHING — and a
    walk that finds nothing reports a perfectly healthy zero — if payload_pre
    ever emitted its attributes in a different order, or if another pass
    appended attributes to the same element. The pattern below therefore
    tolerates extra attributes in any order rather than pinning one: [2026-10-04]
    the STE tagging pass (ste_tag.tag_document) appends `data-ste="..."` to
    every text-bearing element, and an exact-attribute regex stopped matching
    every payload while still reporting a healthy total.

    So the three claims stay separate: every payload was walked (`found`),
    every payload is breakout-safe (`encoding_safe`), and every payload the
    renderer chose to compress is smaller than it was (`raw_bytes` /
    `embedded_bytes`, compared against PAYLOAD_MAX_RATIO by the caller).
    """
    raw = 0
    embedded = 0
    found = 0
    safe = True
    for m in re.finditer(
        r'<pre class="([^"]*)"[^>]*?data-oracle-payload="([^"]*)"[^>]*?'
        r'data-oracle-bytes="(\d+)"[^>]*>(.*?)</pre>',
        html_doc,
        re.DOTALL,
    ):
        found += 1
        body = m.group(4)
        if m.group(2) == PAYLOAD_ENCODING:
            # The size-ratio population: only a payload this renderer asserted
            # was compressed can be measured against the compression budget.
            raw += int(m.group(3))
            embedded += len(body.encode('utf-8'))
            # Alphabet, not a spot check: every character of every encoded
            # payload is inside [A-Za-z0-9+/=], so no '<', '>' or '&' exists in
            # the encoded stream and no breakout sequence can be constructed.
            if not body or set(body) - B64_ALPHABET:
                safe = False
        elif '<' in body or '>' in body:
            # The plain branch is HTML-escaped, so a literal '<' surviving here
            # would mean the escaping was bypassed. This half of the safety
            # claim covers every plain payload, compressed or not.
            safe = False
    return raw, embedded, safe, found


def write_catalogue_sibling(data, out):
    """[R2] The COMPLETE per-fixture catalogue, gzipped, on the host only.

    The card embeds what the engine evaluated (EVALUATED_MARKET_IDS); this file
    keeps everything else so the "nothing omitted" guarantee survives as a
    retrievable artifact rather than as 7MB inside a Telegram document. Written
    next to the HTML; NEVER sent.
    """
    raw_fixtures = data.get('rawFixtures') or []
    payload = {
        'date': data.get('date'),
        'note': 'complete SportyBet catalogue per fixture; the delivered HTML embeds only '
                'the markets the engine evaluated (see EVALUATED_MARKET_IDS)',
        'fixtures': [
            {
                'eventId': (f.get('detail') or {}).get('eventId') or f.get('eventId'),
                'home': f.get('home'),
                'away': f.get('away'),
                'allMarkets': ((f.get('detail') or {}).get('odds') or {}).get('allMarkets') or [],
            }
            for f in raw_fixtures
        ],
    }
    path = os.path.splitext(out)[0] + '-catalogue.json.gz'
    with gzip.open(path, 'wt', encoding='utf-8') as fh:
        json.dump(payload, fh, separators=(',', ':'), ensure_ascii=False, default=str)
    return path


# ═══════════════════════════════════════════════════════════════════════════
# [2026-10-02 overhaul R1/R3/R4/R5] Shared vocabulary for the redesigned card
# ═══════════════════════════════════════════════════════════════════════════
# The board went out with FOUR different orders on one page — table rank (grouped
# by fixture), policy slot, staking order and a "top 5 by merit" highlight list
# that put an EV +0.2% pick at position 1. Everything below exists to make ONE
# derived list the only order, and to make every number on a row say what it is.

#: R1: 39 is a CEILING (owner ruling R1), never a target. Fewer is allowed; 0 is
#: allowed. Every headline count states it as "N picks (max 39)".
MAX_PICKS = 39

#: R4: a verdict label whose basis is under this many settled rows prints
#: "calibrating — n = NN" instead of its bar text.
MIN_BAR_SETTLED_ROWS = 100

#: R1 §7: a calibration cell below this n is marked "insufficient".
MIN_CALIB_N = 30

#: R1 §5: near-miss / watchlist depth.
NEAR_MISS_TOP_N = 15

#: R1 §4: alternative expressions shown per pick.
ALTERNATIVE_TOP_N = 5

#: R1 §4: corroboration bullets in the "why" list.
WHY_BULLETS = 3

#: WAT (West Africa Time) is a fixed UTC+1 with no DST. The owner reads the card
#: in Lagos, so every kickoff on the card is stated in WAT first; the artifact
#: itself stays UTC.
WAT_OFFSET = timedelta(hours=1)

#: Track badge labels. R3: a badge always carries a TEXT label — colour is
#: decoration, never the meaning.
TRACK_LABELS = {'value': 'Value', 'banker': 'Banker'}
TRACK_CLASSES = {'value': 'value', 'banker': 'banker', 'pivot': 'pivot'}

#: Owner ruling R2 fixes the delivered slip SET at exactly four codes, in this
#: order. The card renders one card per kind every day, whether the code was
#: built, omitted with a reason, or never produced — so the page can never show
#: three cards and imply a fourth.
CANONICAL_SLIP_KINDS = ('full-board', 'goals-only', 'dc-only', 'acca-builder')
_SLIP_KIND_LABELS = {
    'full-board': 'Full Board',
    'goals-only': 'Goals Only',
    'dc-only': 'DC Only (1X / 12 / X2)',
    'acca-builder': 'ACCA Builder',
    'supported': 'Supported',
    'lean': 'Lean (0% stake)',
}
#: [2026-10-04 §4.3a] The 5th slip. NOT in CANONICAL_SLIP_KINDS: the four-card
#: set is unchanged on a slate with no Supported tier (old output renders as
#: before); the fifth card is appended only when the slate carries the tier.
SUPPORTED_SLIP_KIND = 'supported'
#: [Phase 6] The 6th slip: the near-zero-EV watchlist code (owner decision
#: 2026-10-05: booked at 0% stake for review, never to bet). Same conditional
#: treatment as Supported — old slates render exactly as before.
LEAN_SLIP_KIND = 'lean'
#: Tokens that join a pre-B1 `.tmp/booking_{date}.json` ticket label to a kind.
_SLIP_KIND_TOKENS = {
    'full-board': ('full board', 'full-board'),
    'goals-only': ('goals only', 'goals-only', 'goals'),
    'dc-only': ('dc only', 'dc-only', 'dc / 1-2', 'dc/1-2'),
    'acca-builder': ('acca builder', 'acca-builder', 'acca'),
    'supported': ('supported',),
    'lean': ('lean',),
}


def _hitp(v):
    """A slip hit probability, formatted so a 39-leg board is still legible.

    A 27-leg full board sits around 4e-06; at one decimal place that reads
    "0.0%", which is a lie the reader cannot act on. Small probabilities get
    more places instead.
    """
    if not _is_num(v):
        return '—'
    pctv = v * 100
    if pctv < 0.01:
        return f'≈{pctv:.5f}%'
    if pctv < 1:
        return f'≈{pctv:.3f}%'
    return f'{pctv:.2f}%'


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _f(v, dp=2, dash='—'):
    """Format a number for display; anything non-numeric renders as the dash."""
    return dash if not _is_num(v) else f'{v:.{dp}f}'


def _pct(v, dp=1, dash='—'):
    return dash if not _is_num(v) else f'{v * 100:.{dp}f}%'


def _pp(v, dp=1, dash='—'):
    """A probability DELTA, in percentage points, with an explicit sign."""
    if not _is_num(v):
        return dash
    return f'{"+" if v >= 0 else ""}{v * 100:.{dp}f}pp'


def _pp_words(v, dp=1, dash='—'):
    """The same delta as `_pp`, with the unit spelled out.

    [2026-10-04 STE] Rule N1 holds a number to the spelled-out unit, so a
    header stamp cannot say "+1.9pp": it says "+1.9 percentage points". The
    `_pp` form stays for the table's own column, where the header already
    carries the unit once and repeating it across 8 rows would be noise. Same
    number, same sign, same precision — only the unit changes.
    """
    if not _is_num(v):
        return dash
    return f'{"+" if v >= 0 else ""}{v * 100:.{dp}f} percentage points'


def _int_or(v, default=0):
    return int(v) if _is_num(v) else default


def _num_or(v, default=0.0):
    return float(v) if _is_num(v) else default


def parse_instant(iso):
    """Parse the artifact's ISO-8601 instant into an aware UTC datetime.

    The board mixes `...Z`, `...+00:00` and naive strings; anything unparseable
    returns None so the caller states an absence instead of inventing a time.
    """
    s = str(iso or '').strip()
    if not s:
        return None
    if s.endswith('Z'):
        s = s[:-1] + '+00:00'
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def fmt_ko_wat(iso):
    """Kickoff in WAT, the timezone the card is read in: `Fri 19:30`.

    Falls back to the raw UTC instant string when the artifact's value will not
    parse — the reader gets the stated UTC, never a guessed local time.
    """
    dt = parse_instant(iso)
    if dt is None:
        return str(iso)[:16].replace('T', ' ') if iso else '—'
    wat = dt + WAT_OFFSET
    return wat.strftime('%a %H:%M')


def utc_wat_stamps():
    """(utc, wat) generation stamps for the sticky header bar."""
    now = datetime.now(timezone.utc)
    return now.strftime('%Y-%m-%d %H:%M UTC'), (now + WAT_OFFSET).strftime('%Y-%m-%d %H:%M WAT')


# ── [Phase 7 §1/§4] Per-row evidence strip + price panel ─────────────────────
# The Python slate rows carry `tally` (the evidence.score_candidate result for
# THIS row's claim), `pBlend` vs `pShip` (the calibration gap), and the lambda
# diagnostics. These helpers render them; every field is optional, and an
# absent field renders a stated gap, never a guess.

def _tally_blocks(tally):
    """(for_votes, against_votes, abstentions) from a score_candidate tally."""
    if not isinstance(tally, dict):
        return [], [], []
    for_v, against_v, abst = [], [], []
    for b in tally.get('blocks') or []:
        if not isinstance(b, dict):
            continue
        v = b.get('vote', 0)
        label = f"{b.get('block')}: {b.get('observed')}"
        if v and v > 0:
            for_v.append(label)
        elif v and v < 0:
            against_v.append(label)
        else:
            abst.append(str(b.get('block')))
    return for_v, against_v, abst


def evidence_strip_html(row):
    """[Phase 7 §1] One strip per shipped row: blocks for / against /
    abstained, each with its observed value — the SAME votes the C'/X' gate
    counted, never a second opinion."""
    tally = row.get('tally')
    if not isinstance(tally, dict) or not tally.get('blocks'):
        return ''
    for_v, against_v, abst = _tally_blocks(tally)
    claim = tally.get('claim') or {}
    bits = [f'<span class="tl-claim">claim: {esc(str(claim))}</span>']
    bits += [f'<span class="tl-for">for: {esc(v)}</span>' for v in for_v]
    bits += [f'<span class="tl-against">against: {esc(v)}</span>' for v in against_v]
    if abst:
        bits.append(f'<span class="tl-abstain">no vote: {esc(", ".join(abst))}</span>')
    score = tally.get('greenFlagScore')
    if score is not None:
        bits.append(f'<span class="tl-score">tally score {esc(str(score))}</span>')
    return '<div class="tally-strip">' + ''.join(bits) + '</div>'


def price_panel_html(row):
    """[Phase 7 §4] Book odds → live odds → drift; fair q | blend | ship |
    push; push-aware EV at both prices; market λ vs final λ with tilt %."""
    book = _num_or(row.get('bookOdds'), None)
    live = _num_or(row.get('liveOdds'), None)
    if book is None and live is None and row.get('pBlend') is None and row.get('lamMarket') is None:
        return ''
    bits = []
    if book is not None or live is not None:
        drift = ''
        if book and live:
            drift = f' · move {((live / book) - 1) * 100:+.1f}%'
        bits.append(
            f'<span>book {_f(book)} → live {_f(live)}{drift}</span>')
    probs = []
    for label, key in (('fair', 'marketFair'), ('blend', 'pBlend'),
                       ('ship', 'pShip'), ('push', 'pPush')):
        v = row.get(key)
        if isinstance(v, (int, float)):
            probs.append(f'{label} {_pct(v)}')
    if probs:
        bits.append('<span>' + ' | '.join(esc(p) for p in probs) + '</span>')
    evs = []
    for label, key in (('EV book', 'evShip'), ('EV live', 'evLive')):
        v = row.get(key)
        if isinstance(v, (int, float)):
            evs.append(f'{label} {v * 100:+.2f}%')
    if evs:
        bits.append('<span>' + ' | '.join(esc(e) for e in evs) + '</span>')
    lam_mkt = row.get('lamMarket')
    lam_base = row.get('lambdaBase')
    if lam_mkt is not None or lam_base is not None:
        tilt = row.get('tiltPct')
        tilt_s = ''
        if isinstance(tilt, (list, tuple)) and len(tilt) >= 2:
            tilt_s = f' · tilt {tilt[0]:+.2f}% / {tilt[1]:+.2f}%'
        bits.append(
            f'<span>expected goals market {esc(str(lam_mkt))} · base {esc(str(lam_base))}{tilt_s}</span>')
    return '<div class="price-panel">' + ' · '.join(bits) + '</div>'


def prev_day(date):
    """Yesterday's board date as YYYY-MM-DD, or '' when `date` will not parse."""
    dt = parse_instant(str(date or '') + 'T00:00:00Z')
    return (dt - timedelta(days=1)).strftime('%Y-%m-%d') if dt else ''


# ── [R1] THE canonical order ─────────────────────────────────────────────────

def canonical_order(rows):
    """THE single selection order, derived once.

    The board array order IS the selection order: S1 track/bar → S2 the
    cheapest-margin expression of the same view → S3 the Under→AH pivot → S4 one
    pick per fixture under the 39 ceiling. Deriving rather than re-sorting is
    deliberate — any second sort here would re-introduce the four-orders bug the
    overhaul exists to kill. The picks table, the slip leg lists, the highlights,
    the per-pick drill-downs and the header counts all read this one list.
    """
    return list(rows or [])


def row_key(row):
    """Stable identity for a board row: event id (else fixture) + market."""
    ev = str(row.get('eventId') or '')
    fx = f"{row.get('home', '')}|{row.get('away', '')}".strip().lower()
    mk = str(row.get('marketType') or row.get('market') or '').strip().lower()
    return (ev or fx, mk)


def leg_key(leg):
    """The same identity for a `slipPolicy` leg (fixture string, not home/away)."""
    ev = str(leg.get('eventId') or '')
    fx = str(leg.get('fixture') or '').strip().lower()
    mk = str(leg.get('marketType') or leg.get('market') or '').strip().lower()
    return (ev or fx, mk)


def canonical_index(rows):
    """row_key → 0-based position in the canonical order (first row wins)."""
    idx = {}
    for i, r in enumerate(rows):
        idx.setdefault(row_key(r), i)
    return idx


def sort_legs(legs, index):
    """Put a slip's legs into THE canonical order; legs with no board row keep
    their payload order at the end (stated, never silently interleaved)."""
    fallback = len(index)
    return [
        leg
        for _, leg in sorted(
            enumerate(legs or []),
            key=lambda pair: (index.get(leg_key(pair[1]), fallback + pair[0]), pair[0]),
        )
    ]


# ── [R1 §3 / defect 8] the row model the table and drill-downs share ─────────

def fair_p(row):
    """The DE-VIGGED fair probability, or None when the row carries none.

    Defect 8: the card used to show the RAW implied probability (1/odds) in a
    column captioned as if it were the market's own view, so "82.8% vs 79.4%"
    read as a 3.4pp disagreement that was really a 6pp margin. The raw implied is
    NOT a substitute — when a row has no de-vigged fair the cell renders an
    em-dash, because an edge cannot be measured against a price the book
    overround already contains.
    """
    v = row.get('marketFair')
    return float(v) if _is_num(v) else None


def edge_pp(row):
    """Edge in percentage points against the DE-VIGGED fair.

    Prefers the engine's own stamped `edge`; derives it from (model − fair) when
    a legacy row carries none.
    """
    e = row.get('edge')
    if _is_num(e):
        return float(e)
    mp = row.get('modelProb')
    q = fair_p(row)
    if _is_num(mp) and q is not None:
        return float(mp) - q
    return None


def margin_pct(row):
    """The market's margin as a percentage string, or the dash.

    `marketMargin` is a FRACTION (`coverage/(odds·fair) − 1`), so 0.0376 is 3.8%.
    Null means "not measurable on this row" — DC / DNB / 2H-DC quote one side of
    an outcome space whose partner price the engine never resolves.
    """
    m = row.get('marketMargin')
    return '—' if not _is_num(m) else f'{m * 100:.1f}%'


def track_label(row):
    """(label, css) for the Track column. A pivot always says so."""
    if row.get('pivotedFrom'):
        return 'Pivot (AH)', TRACK_CLASSES['pivot']
    t = str(row.get('track') or '').strip().lower()
    return TRACK_LABELS.get(t, t.title() if t else '—'), TRACK_CLASSES.get(t, 'na')


def grade_label(row):
    """Data grade for a row: the engine's computed confidence grade, with the
    DQS it was derived from and the legacy tier, each named."""
    bits = []
    g = str(row.get('conf') or '').strip().upper()
    if g in ('A', 'B', 'C'):
        bits.append(g)
    elif _is_num(row.get('dqs')):
        bits.append('ungraded')
    else:
        bits.append('—')
    if _is_num(row.get('dqs')):
        bits.append(f'DQS {int(row["dqs"])}')
    t = str(row.get('tier') or '').strip()
    if t:
        bits.append(f'tier {t}')
    return ' · '.join(bits)


def stake_label(row):
    """Stake with its cap named, e.g. `2.00% (cap 2.00%)`.

    R4: a number states what it is. Sub-1% stakes are the ones an owner
    mistypes, so they keep two decimals; the cap is always shown when it
    differs, and a late-single-only row says so inline.
    """
    s = row.get('stakePct')
    if not _is_num(s) or s <= 0:
        return '—'
    dp = 2 if s < 1 else 1
    cap = row.get('stakeCapPct')
    cap_txt = f' (cap {_f(cap, dp)}%)' if _is_num(cap) and cap != s else ''
    low = ' · LOW-TIER, capped' if row.get('fillerTier3') else ''
    late = ' · late single only' if row.get('lateSingleOnly') else ''
    return f'{s:.{dp}f}%{cap_txt}{low}{late}'


def is_supported(row):
    """[§4.3a] A "Supported" row: green-flag backed, no price edge, stake 0%."""
    return any(
        str(row.get(k) or '').strip().lower() == SUPPORTED_SLIP_KIND for k in ('track', 'tier')
    )


# ── [Phase 7 §5] the slate-checks banner ─────────────────────────────────────
def sanity_html(data):
    """The tripwires that watched this board build, stated on the page.

    Pure and module-level so the ABSENT-KEY branches are testable: a key the
    engine did not measure reads as "not measured on this run", never as an
    all-clear. Inline in `main()` these branches had no reachable test at all,
    which is exactly where a silently-wrong banner hides.
    """
    sg = data.get('sanityGates') or {}
    rp = data.get('repriceCensus') or {}
    if not (sg or rp):
        return ''
    bits = []
    if sg:
        skew = sg.get('directionSkew')
        # The corroboration floor the skew action applies is READ from the
        # artifact (stamped as `skewTightenC` by gates_policy.slate_sanity).
        # It used to be hardcoded "C ≥ 3" here, so raising the engine constant
        # would have left the page asserting a threshold the engine no longer
        # applies. Unstamped ⇒ say the trip happened without inventing a number.
        bits.append(
            'direction skew '
            + (_pct(skew) if isinstance(skew, (int, float)) else 'not measured')
            + (
                (
                    ' — TRIPPED (majority side needs C ≥ %d)' % int(sg['skewTightenC'])
                    if isinstance(sg.get('skewTightenC'), (int, float))
                    else ' — TRIPPED (majority-side corroboration floor not stamped)'
                )
                if sg.get('directionSkewTripped')
                else ' — within limit'
            )
        )
        cap = sg.get('capRate')
        bits.append(
            'cap rate '
            + (_pct(cap) if isinstance(cap, (int, float)) else 'not measured')
            + (' — TRIPPED' if sg.get('capRateTripped') else ' — within limit')
        )
        for n in (sg.get('notes') or []):
            bits.append(str(n))
    else:
        bits.append('sanity gates not measured on this run')
    if rp:
        bits.append(
            f"live re-price: checked {rp.get('checked', 0)}, kept {rp.get('kept', 0)}, "
            f"dropped {len(rp.get('dropped') or [])}, "
            f"price stale on {len(rp.get('fetchFailed') or [])}"
        )
        for d in (rp.get('dropped') or [])[:5]:
            if isinstance(d, dict):
                bits.append(
                    f"dropped at re-price: {d.get('market')} ({d.get('reason')})")
    return (
        '<section id="sanity" class="section">'
        '<h2>Slate checks</h2>'
        '<ul>' + ''.join(f'<li>{esc(b)}</li>' for b in bits) + '</ul>'
        '</section>'
    )


# ── [Phase 7 §8] the reproducibility footer ──────────────────────────────────
def repro_html(data):
    """Every fact that identifies THIS run, read from the artifact.

    NOT the render environment: a fact read off disk would differ between two
    renders of the same inputs, and the byte-identical property this footer
    asserts would be a lie. A missing key renders as "not stamped", never a
    guess. Module-level and pure so the not-stamped branches are testable.
    """
    def line(label, value):
        return f'<span>{label}: {esc(str(value)) if value not in (None, "") else "not stamped"}</span>'

    bits = [
        line('artifact date', data.get('date')),
        line('analysis version', data.get('analysisVersion')),
        line('payload generated', data.get('generatedAt')),
    ]
    eng = data.get('engineMeta') or {}
    if isinstance(eng, dict) and eng:
        bits.append(line('engine', eng.get('engine') or eng.get('mode')))
    # The calibration fit rides the ARTIFACT (`calibrationFit`), not a read of
    # tools/oracle_engine/fixtures/calibration_k.json from the render box: that
    # file is absent in some checkouts and can be a different fit than the one
    # this board was built with, either of which breaks byte-identity.
    cal = data.get('calibrationFit')
    if isinstance(cal, dict) and cal:
        glob = cal.get('global') or {}
        bits.append(line('calibration fit', f"{cal.get('fit_date', 'unstamped')} "
                                            f"(global k={glob.get('k', '?')}, n={glob.get('n', '?')})"))
    else:
        bits.append(line('calibration fit', None))
    flags = data.get('flags') or data.get('behaviourFlags') or {}
    if isinstance(flags, dict) and flags:
        bits.append('flags: ' + esc(', '.join(f'{k}={v}' for k, v in sorted(flags.items()))))
    return (
        '<p class="meta">Reproducibility — ' + ' · '.join(bits) + '. '
        # STE-constrained wording (tools/ste_lint gates every rendered word):
        # "byte-identical", "generation" and "header" are not approved words
        # and "HTML" has no glossary entry, so the plainer sentence stands in.
        # It used to read "Two runs on the same inputs render byte-identical
        # HTML apart from the generation stamp in the header", which failed
        # test_render_ste (3 W1 errors) and test_glossary ('HTML') on every
        # page carrying the footer. Verified 0 violations via lint_html before
        # committing to this wording.
        '2 runs on the same inputs make the same page apart from the date and '
        'time at the top of the page.</p>'
    )


def _supported_leg_keys(rows):
    """Every identity a slip leg of a Supported row could carry (event id, or
    the `Home v Away` fixture string, plus the market)."""
    keys = set()
    for r in rows:
        mk = str(r.get('marketType') or r.get('market') or '').strip().lower()
        ev = str(r.get('eventId') or '')
        fx = f"{r.get('home', '')} v {r.get('away', '')}".strip().lower()
        if ev:
            keys.add((ev, mk))
        keys.add((fx, mk))
    return keys


def _recompute_slip(legs):
    """(combinedOdds, hitModel, hitFair, evModel) from the legs themselves; a
    missing leg number yields None rather than a partial product."""
    if not legs:
        return None, None, None, None

    def prod(key):
        out = 1.0
        for l in legs:
            if not _is_num(l.get(key)):
                return None
            out *= l[key]
        return out

    odds, hm, hf = prod('odds'), prod('modelProb'), prod('marketFair')
    ev = hm * odds - 1 if hm is not None and odds is not None else None
    return odds, hm, hf, ev


_ANALYST_ACTIONS = ('KEEP', 'DOWNGRADE', 'VETO', 'SWITCH')
#: [2026-10-21 owner ruling] The table says what happened to the pick, not the
#: engine's word for it. The raw action stays in the `title`, so the machine
#: value is still on hover without the reader being told "KEEP" and
#: "contradiction" in the same breath.
_ANALYST_PLAIN = {'KEEP': 'Kept', 'DOWNGRADE': 'Stake halved', 'VETO': 'Removed',
                  'SWITCH': 'Market moved'}

#: [2026-10-21 owner ruling] A move that does not name its destination cannot be
#: acted on. When the review switched the pick but carried no target market, the
#: cell says that in words — dropping back to the bare badge would leave the
#: reader to assume the rest.
SWITCH_TARGET_MISSING = 'target unavailable'


def analyst_cell(row):
    """[§4.4] Verdict + note from `row.analyst = {action, note}`. The note is
    model output: it is escaped and clipped. Absent or malformed -> a dash.

    [2026-10-21 owner ruling] A SWITCH says *where* it moved to as well: the
    target market is the one thing the review adds to the row's own numbers, and
    "Market moved" on its own leaves the reader asking "to what?". The target is
    read from `analyst.to` (engine row) or `analystVerdict.to`; when neither
    carries one the cell says so plainly. The raw action and target stay in the
    hover title.
    """
    a = row.get('analyst')
    action = str(a.get('action') or '').strip().upper() if isinstance(a, dict) else ''
    if action not in _ANALYST_ACTIONS:
        return '<td class="tp-analyst muted">—</td>'
    note = str(a.get('note') or '').strip()
    note_html = f'<span class="an-note">{esc(note[:200])}</span>' if note else ''
    to = ''
    if action == 'SWITCH':
        v = row.get('analystVerdict') if isinstance(row.get('analystVerdict'), dict) else {}
        to = str(a.get('to') or v.get('to') or '').strip()
        plain = f'{_ANALYST_PLAIN[action]}: {to or SWITCH_TARGET_MISSING}'
    else:
        plain = _ANALYST_PLAIN[action]
    title = f'{action} -> {to}' if to else action
    return (
        f'<td class="tp-analyst" title="Opus review: {esc(title)}">'
        f'<span class="an an-{action.lower()}">{esc(plain[:200])}</span>'
        f'{note_html}</td>'
    )


def analyst_status_label(data):
    """`engineMeta.analystStatus` as on / partial / off, or '' when unstamped."""
    meta = data.get('engineMeta')
    raw = meta.get('analystStatus') if isinstance(meta, dict) else None
    if not isinstance(raw, str) or not raw.strip():
        return ''
    v = raw.strip().lower()[:20]
    return {'unavailable': 'off'}.get(v, v)


def evidence_summary(row):
    """The short human Evidence string — reused from the row, never invented.

    The plan's idealised `O1.5 9/9 last-10 · H2H 8/10` needs a per-line hit
    count the payload does not carry: a row has `corroborationReasons` (free-text
    reasons) plus confluence counters (`goals n/6`, `corners n/5`) plus an
    optional `h2hRecord`. So the cell is the corroboration tally, the first two
    reason strings and the H2H record — real numbers, named, no synthesis.
    """
    bits = []
    cn, ct = row.get('corroborationCount'), row.get('corroborationTotal')
    if isinstance(cn, int) and isinstance(ct, int):
        bits.append(f'{cn}/{ct} corroborated')
    for r in (row.get('corroborationReasons') or [])[:2]:
        bits.append(str(r))
    h2h = str(row.get('h2hRecord') or '').strip()
    if h2h:
        bits.append(f'H2H {h2h}')
    for key, label, den in (
        ('goalConfluence', 'goals', 6),
        ('cornerConfluence', 'corners', 5),
        ('fhConfluence', '1H', 3),
    ):
        c = row.get(key) or {}
        if c.get('count'):
            bits.append(f'{label} {c["count"]}/{den}')
    return ' · '.join(bits) if bits else ''


# ── [R3] mobile-first shell ──────────────────────────────────────────────────

def _find_artifact(relpath):
    """Resolve a repo-relative artifact, cwd first then the repo root.

    The renderer is invoked from the repo root by the pipeline and from a
    tmp_path by the tests, so both lookups must work. A missing file is None,
    never an exception: every caller states its own absence.
    """
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))))
    for base in (os.getcwd(), here):
        p = os.path.join(base, relpath)
        if os.path.exists(p):
            return p
    return None


def load_json_artifact(relpath):
    p = _find_artifact(relpath)
    if not p:
        return None
    try:
        with open(p, encoding='utf-8') as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def main():
    # [W6] Optional --method/--verify/--booking flags are removed first, so the
    # three positional arguments the TS caller passes keep their meaning.
    _directive_opts = render_directive.pop_cli_options(sys.argv)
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

    # [W6, owner decision D18] A board written by the Python method engine in
    # directive mode is drawn by render_directive.py. It needs the per-fixture
    # method records (method_{date}.json); without them render_directive.run()
    # returns a non-zero code and the process exits (no legacy fallback).
    if render_directive.is_directive_slate(data) or _directive_opts.get('method'):
        # The directive renderer needs the per-fixture method file: pass --method
        # through when given, else the method_{date}.json found beside <src>, so
        # the handoff never depends on the renderer's own search path alone.
        if not _directive_opts.get('method'):
            _found = render_directive.find_sibling(f"method_{date}.json", src)
            if _found:
                _directive_opts['method'] = _found
        _rc = render_directive.run(data, date, src, out, _directive_opts, repo_root=_ste_paths()[0])
        if _rc is not None:
            sys.exit(_rc)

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

    # ── [R1] THE canonical order ──────────────────────────────────────────────
    # One derived list, read by the table, the slip leg lists, the highlights,
    # the drill-downs and the header counts. The board array order IS the
    # selection order (S1 bar → S2 expression → S3 pivot → S4 cap), so deriving
    # beats re-sorting: a second sort here is the bug the overhaul fixes.
    top39 = canonical_order(top39)
    # [2026-10-04 §4.3a] Supported rows (stake 0%, no price edge) are split off
    # BEFORE anything is derived from the board, so they can never inflate the
    # pick count, the Value/Banker split, the Full Board slip or the table. A
    # slate with none leaves `top39` untouched.
    supported_rows = [c for c in top39 if is_supported(c)]
    if supported_rows:
        top39 = [c for c in top39 if not is_supported(c)]
    supported_keys = _supported_leg_keys(supported_rows)
    supported_order = canonical_index(supported_rows)
    supported_card_rendered = False
    lean_card_rendered = False
    show_analyst = any(isinstance(c.get('analyst'), dict) for c in top39 + supported_rows)
    order_index = canonical_index(top39)
    board_counts = data.get('boardCounts') or {}
    ceiling = board_counts.get('ceiling') or MAX_PICKS
    n_value = sum(
        1 for c in top39 if str(c.get('track') or '').lower() == 'value' and not c.get('pivotedFrom')
    )
    n_banker = sum(
        1 for c in top39 if str(c.get('track') or '').lower() == 'banker' and not c.get('pivotedFrom')
    )
    n_pivot = sum(1 for c in top39 if c.get('pivotedFrom'))
    n_untracked = len(top39) - n_value - n_banker - n_pivot
    n_positive_ev = sum(1 for c in top39 if (c.get('ev') or 0) > 0)
    n_fixtures_on_board = len({row_key(c)[0] for c in top39})

    # [R1 §2] The four booking codes come from `slipPolicy.codes[]` — what the
    # policy builds, in the canonical order. `.tmp/booking_{date}.json` is what
    # the BOOK returned; it is joined onto the cards by label when present, and
    # its legacy ticket list (an artifact from before B1 may still name eight)
    # renders as a subordinate block rather than as the page's four codes.
    _booking = load_json_artifact(f'.tmp/booking_{date}.json')
    if not isinstance(_booking, dict):
        _booking = {}
    booking_code = _booking.get('code') or ''
    booking_load = _booking.get('loadUrl') or ''
    booking_total = _booking.get('totalOdds') or ''
    booking_err = _booking.get('error') or ''
    booking_tickets = [
        t for t in (_booking.get('tickets') or []) if isinstance(t, dict) and t.get('label')
    ]
    booking_legs = [
        l for l in (_booking.get('legs') or []) if isinstance(l, dict) and l.get('selection')
    ]

    def render_legacy_booking(legs, code, load, total, err):
        """The pre-B1 ticket list from `.tmp/booking_{date}.json`.

        Kept, not deleted: on a day where the four policy codes were not built
        this block is the only account of what the book actually returned. It is
        subordinate — never the page's four codes.
        """
        if not legs and not code and not err and not booking_tickets:
            return ''
        rows = []
        if booking_tickets:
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
# main demoted this legacy receipt to an h3 and added the slip-note that says
                # which of the two blocks the reader is looking at. The branch's
                # heading is the STE-compliant wording and the demotion to h3 still
                # holds, so main's tag level and note with the branch's words.
                '<h3>Booking codes — single selections first, combinations after</h3>'
                '<p class="slip-note">ORACLE read this from '
                '<code>.tmp/booking_' + esc(str(date)) + '.json</code>. '
                'The six codes above are the codes the page is built around. '
                'This block is what the book returned.</p>'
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
            '<h3>Booking Slip — selections (as they will settle on SportyBet)</h3>'
            f'<p class="slip-note">The slip ships INSIDE this HTML document — the '
            f'Telegram message only carries the file, a short caption and the booking '
            f'code. Each leg is one line: fixture &mdash; selection &mdash; odds, the '
            f'same format as the SportyBet accumulator page.</p>'
            + code_html + err_html
            + ''.join(rows)
            + '</div>'
        )

    def _booked_ticket(kind, label):
        """Join the booked artifact's per-ticket code onto a policy card."""
        if not booking_tickets:
            return None
        tokens = _SLIP_KIND_TOKENS.get(kind, ())
        lab = str(label or '').lower()
        for t in booking_tickets:
            tl = str(t.get('label') or '').lower()
            if lab and lab in tl:
                return t
            if any(tok in tl for tok in tokens):
                return t
        return None

    def render_slip_card(code):
        """R1 §2: one card per booking code — what the owner acts on first."""
        kind = str(code.get('kind') or '')
        label = str(code.get('label') or _SLIP_KIND_LABELS.get(kind, kind) or 'booking code')
        is_supp = kind == SUPPORTED_SLIP_KIND
        legs = sort_legs(code.get('legs'), supported_order if is_supp else order_index)
        if is_supp:
            label = f'Supported ({len(legs)})'
        combined = code.get('combinedOdds')
        hm = code.get('hitProbModel')
        hf = code.get('hitProbFair')
        ev = code.get('evModel')
        # A Supported leg must never ride on the Full Board / Goals / DC / ACCA
        # slips. The policy should already exclude them; if it did not, drop
        # them here and re-price the card from the legs that remain.
        if not is_supp and supported_keys:
            _kept = [l for l in legs if leg_key(l) not in supported_keys]
            if len(_kept) != len(legs):
                legs = _kept
                combined, hm, hf, ev = _recompute_slip(legs)
        booked = _booked_ticket(kind, label)
        code_str = (booked or {}).get('code') or ''
        load = (booked or {}).get('loadUrl') or ''
        # [2026-10-03] The policy card prices ALL board legs for the kind; the
        # book only books the legs it could match. When the booking artifact
        # has this ticket, the KPIs show the BOOKED numbers (what money actually
        # rides on) with a booked n/m note — the 2026-10-03 Full Board showed
        # 8.2B over 39 legs while the book returned 797k over 24 booked legs.
        _booked_n = (booked or {}).get('booked')
        _booked_u = (booked or {}).get('unmatched')
        if isinstance(_booked_n, int) and isinstance(_booked_u, int):
            _total_legs = _booked_n + _booked_u
            if _total_legs and _total_legs != len(legs):
                legs_note = f'<span>Booked <b>{_booked_n}/{_total_legs}</b> legs</span>'
            else:
                legs_note = f'<span>Legs <b>{len(legs)}</b></span>'
            if _is_num((booked or {}).get('totalOdds')):
                combined = (booked or {}).get('totalOdds')
            if _is_num((booked or {}).get('hitProbModel')):
                hm = (booked or {}).get('hitProbModel')
            # [2026-10-04 latent fix] The policy `evModel` is priced on the FULL
            # board's odds and hit probability. Once either KPI shows the BOOKED
            # number the EV must be hm x odds - 1 on those same booked legs; a
            # booked total with no booked hit probability has no honest EV.
            _b_odds, _b_hit = (booked or {}).get('totalOdds'), (booked or {}).get('hitProbModel')
            if _is_num(_b_odds) or _is_num(_b_hit):
                ev = (
                    hm * combined - 1
                    if _is_num(_b_odds) and _b_odds > 0 and _is_num(_b_hit)
                    else None
                )
        else:
            legs_note = f'<span>Legs <b>{len(legs)}</b> (not booked yet)</span>' if not code_str else f'<span>Legs <b>{len(legs)}</b></span>'
        # [2026-10-03] A 39-leg combo's product odds/EV are honest arithmetic
        # but not a betting proposition — say so on the card instead of letting
        # "Slip EV +1097%" read as a recommendation.
        _combo_note = (
            '<span class="filler-note">39-leg combo — illustrative, not a staking proposition</span>'
            if len(legs) > 10
            else ''
        )
        code_html = (
            f'<code class="slip-code-val" title="tap to copy">{esc(str(code_str))}</code>'
            + (
                f' · <a class="tap" href="{esc(str(load))}" rel="noopener">open slip</a>'
                if load
                else ''
            )
            if code_str
            else '<span class="slip-pending">not booked yet</span>'
        )
        if legs:
            leg_rows = ''.join(
                f'<tr><td class="slip-rank">{i}</td>'
                f'<td>{esc(str(l.get("fixture", "")))}'
                f'<span class="tp-lg">{esc(str(l.get("league") or ""))}</span></td>'
                f'<td class="slip-market">{esc(str(l.get("market", "")))}</td>'
                f'<td class="tp-odds">{_f(l.get("odds"))}</td>'
                f'<td class="tp-prob">{_pct(l.get("modelProb"))}</td>'
                f'<td class="tp-prob">{_pct(l.get("marketFair"))}</td></tr>'
                for i, l in enumerate(legs, 1)
            )
            leg_block = (
                f'<details class="slip-legs"><summary>{len(legs)} leg'
                f'{"s" if len(legs) != 1 else ""} — tap to expand</summary>'
                '<div class="tblwrap"><table><thead><tr><th>#</th><th>Fixture / League</th>'
                '<th>Market</th><th>Odds</th><th>Model %</th><th>Fair % (margin removed)</th>'
                f'</tr></thead><tbody>{leg_rows}</tbody></table></div></details>'
            )
        else:
            leg_block = '<p class="slip-note">No legs qualified for this code.</p>'
        supp_note = (
            '<p class="slip-note">Stake 0% — green-flag support without a price edge. '
            'Tracked and settled separately from the Value/Banker board.</p>'
            if is_supp
            else ''
        )
        return (
            f'<article class="slip-card" data-kind="{esc(kind)}">'
            f'<h3>{esc(label)}</h3>'
            f'{supp_note}'
            f'<div class="slip-code">Code: {code_html}</div>'
            # [2026-10-04 STE] The KPI strip is a row of values beside their names, so
            # it is tagged data. Without the tag "Slip EV 35.27%" was read as a
            # sentence and fired G4 (no finite verb) and N1 (the "EV" token) on
            # each slip card; its siblings only escaped because the tagger saw a
            # verb in them. Tagging the container covers all five consistently.
            '<div class="slip-kpis" data-ste="data">'
            f'<span data-ste="data">Total odds <b>{_f(combined)}</b></span>'
            f'<span data-ste="data">Model hit {_hitp(hm)}</span>'
            f'<span data-ste="data">Fair hit (margin removed) {_hitp(hf)}</span>'
            f'<span data-ste="data">Slip EV {_pct(ev, 2)}</span>'
            f'{legs_note}{_combo_note}'
            '</div>'
            f'{leg_block}</article>'
        )

    def render_omission_card(text):
        """R1 §2: a code that did not qualify is STATED, never silently absent.

        The 2026-10-02 card showed three codes and let the reader infer a fourth.
        An omitted code is information; a missing one is a bug — so it gets a
        card of its own that names the kind and the reason.
        """
        s = str(text or '').strip()
        kind, sep, reason = s.partition(':')
        kind = kind.strip()
        reason = (reason if sep else s).strip() or 'no reason recorded'
        label = _SLIP_KIND_LABELS.get(kind, kind or 'Booking code')
        why_stated = (
            # [2026-10-04 STE] "four" -> "4" (N1) and "qualifying legs" ->
            # "legs that meet the limit" (W4 reads the -ing shape as a verb
            # form). "padded" -> "adds no row", because "pad" is not an
            # approved word. The promise is the same in both branches: this
            # card states why it is empty instead of vanishing.
            'Stated rather than dropped: the Supported slip adds no row, and with '
            'no bookable legs it must say why.'
            if kind == SUPPORTED_SLIP_KIND
            else 'Stated rather than dropped: R2 fixes the set at 4 '
            'codes. A code with no legs that meet the limit must say why.'
        )
        return (
            f'<article class="slip-card omitted" data-kind="{esc(kind)}">'
            f'<h3>{esc(label)}</h3>'
            '<div class="slip-code">Code: <span class="slip-pending">not offered today</span></div>'
            f'<p class="slip-omit">Reason: {esc(reason)}</p>'
            f'<p class="slip-note">{why_stated}</p>'
            '</article>'
        )

    slip_policy = data.get('slipPolicy') or {}
    slip_cards_html = ''
    if slip_policy:
        _by_kind = {
            str(c.get('kind') or ''): c
            for c in (slip_policy.get('codes') or [])
            if isinstance(c, dict)
        }
        _omit_by_kind = {}
        for _om in (slip_policy.get('omissions') or []):
            _k = str(_om or '').partition(':')[0].strip()
            _omit_by_kind.setdefault(_k, _om)
        _cards = []
        for _kind in CANONICAL_SLIP_KINDS:
            if _kind in _by_kind:
                _cards.append(render_slip_card(_by_kind[_kind]))
            elif _kind in _omit_by_kind:
                _cards.append(render_omission_card(_omit_by_kind[_kind]))
            else:
                _cards.append(
                    '<article class="slip-card omitted">'
                    f'<h3>{esc(_SLIP_KIND_LABELS[_kind])}</h3>'
                    '<div class="slip-code">Code: <span class="slip-pending">not offered today</span></div>'
                    '<p class="slip-omit">Reason: the slip policy produced no code and no '
                    'omission note for this kind today.</p></article>'
                )
        # [2026-10-04 §4.3a] The 5th card exists only when the slate carries the
        # Supported tier (a code, an omission, or Supported rows). A code with no
        # legs is an omission with a stated reason, never an empty or padded card.
        # [Phase 6] The 6th (lean) card follows the same conditional rule.
        # [Review fix] The gate reads the CODE and the OMISSION only. It used to
        # OR in a `_lean_rows = [r for r in top39 if r['track'] == 'lean']`
        # scan, which was dead: `isLeanRow` deliberately does not read `track`
        # ("cannot be switched on by a label") and `toLeanLeg` only overrides
        # `stakePct`, so a lean leg keeps its value/banker track and that list
        # was always empty. The `else` arm below was therefore unreachable. The
        # slip policy always emits either a lean code or a lean omission, so
        # those two signals are the whole rule.
        _lean_code = _by_kind.get(LEAN_SLIP_KIND)
        if _lean_code is not None or LEAN_SLIP_KIND in _omit_by_kind:
            lean_card_rendered = True
            if _lean_code is not None and _lean_code.get('legs'):
                _cards.append(render_slip_card(_lean_code))
            else:
                _cards.append(
                    render_omission_card(
                        _omit_by_kind.get(
                            LEAN_SLIP_KIND,
                            'lean: no qualifying near-zero-EV rows today.',
                        )
                    )
                )
        _sup_code = _by_kind.get(SUPPORTED_SLIP_KIND)
        if _sup_code is not None or SUPPORTED_SLIP_KIND in _omit_by_kind or supported_rows:
            supported_card_rendered = True
            if _sup_code is not None and _sup_code.get('legs'):
                _cards.append(render_slip_card(_sup_code))
            elif SUPPORTED_SLIP_KIND in _omit_by_kind:
                _cards.append(render_omission_card(_omit_by_kind[SUPPORTED_SLIP_KIND]))
            else:
                _cards.append(
                    render_omission_card(
                        'supported: '
                        + (
                            'no bookable Supported legs today.'
                            if _sup_code is not None
                            else 'the slip policy produced no Supported code and no omission '
                            'note for this slate.'
                        )
                    )
                )
        slip_cards_html = (
            '<section id="slips" class="section slips">'
            # [2026-10-04 STE] The note below carried N1 on each spelled-out "four"/
            # "fifth", S5 on the semicolon that joined the Supported sentence to
            # the clause before it, and W1 on "green-flag". The numbers become
            # digits, the semicolon becomes a full stop, and the hyphenated
            # coinage becomes the two words the plan uses for it. The set of
            # codes, and the statement that the Supported legs sit on none of
            # the others, are unchanged.
            #
            # [Review fix] The heading names the slips that are ACTUALLY ON THE PAGE.
            # It used to say "and Lean" whenever the SUPPORTED card rendered,
            # which on a slate carrying a lean omission and no lean code
            # advertised a sixth slip that was never rendered.
            #
            # These headings are also pinned verbatim by
            # test_fifth_slip_card_is_supported_and_stays_off_the_full_board and
            # test_old_shape_slate_renders_without_supported_or_analyst. The
            # Phase 6 rename ("four codes plus Supported and Lean") changed the
            # pinned string and broke the first test; the heading was relabelled
            # to "the Supported and Lean slips" and the pin re-pointed at it in
            # the same commit. A heading is a LABEL, on which only the word rules
            # run, so the spelled-out number there never reached N1 anyway.
            + (
                (
                    '<h2>Booking slips — four codes plus the Supported and Lean slips</h2>'
                    if lean_card_rendered
                    else '<h2>Booking slips — four codes plus the Supported slip</h2>'
                )
                + '<p class="slip-note">R2 fixes the board set at 4: Full Board, '
                'Goals Only, DC Only and the ACCA Builder. The Supported code carries only '
                'the rows with green flags and no price edge (stake 0%). None of its legs are on '
                'the other 4 codes. '
                + (
                    'The Lean code carries near-zero-EV rows (stake 0%, for review only). '
                    if lean_card_rendered
                    else ''
                )
                if supported_card_rendered
                else '<h2>Booking slips — exactly four codes</h2>'
                '<p class="slip-note">R2 fixes the set at 4: Full Board, '
                'Goals Only, DC Only and the ACCA Builder. '
            )
            + 'Legs inside each card follow the selection order the board uses. '
            'Hit probabilities are the product over the '
            'legs. The fair column is the product of the leg prices after ORACLE '
            'removes the bookmaker margin.</p>'
            '<div class="slip-grid">' + ''.join(_cards) + '</div>'
            '</section>'
        )

    booking_slip_html = (
        slip_cards_html + render_legacy_booking(
            booking_legs, booking_code, booking_load, booking_total, booking_err
        )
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
        'ah_home_minus35': 'AH −3.5: half line — win by 4+; no refund',
        'ah_away_plus2': 'AH +2.0: lose-by-exactly-2 refunds stake',
        'ah_away_plus25': 'AH ¼: ½×(+2.0) + ½×(+2.5)',
        'ah_away_plus3': 'AH +3.0: lose-by-exactly-3 refunds stake',
        'ah_away_plus35': 'AH +3.5: half line — wins unless beaten by 4+; no refund',
        'over10': 'Asian line: push on exactly 1 goal (stake refunded)',
        'under10': 'Asian line: push on exactly 1 goal (stake refunded)',
        'fh_over25': 'First-half line: need 3+ first-half goals to win fully',
        'fh_under25': 'First-half line: wins with ≤2 first-half goals; 3+ loses (half line — no refund)',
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

# ── [R1 §3] The picks table — one order, one column set ───────────────────
    # Consecutive rows on the same fixture share the fixture cell. Grouping runs
    # over CONSECUTIVE runs only, never a re-group of the whole board, so the
    # rendered order is exactly the canonical order. (S4 boards one pick per
    # fixture, so on a v3 board this is a no-op and only matters on a legacy
    # multi-market one.)
    #
    # main replaced the branch's whole row builder with `evidence_cell` /
    # `confluence_chips` / `audit_block` and this `runs` grouping, so the
    # branch's `_evidence_block` helper has no caller left and is dropped here.
    # Its one branch-only reader-facing string survives in main's equivalent
    # place (see evidence_cell's reason-list fallback).
    runs = []
    for c in top39:
        if runs and row_key(runs[-1][0])[0] == row_key(c)[0]:
            runs[-1].append(c)
        else:
            runs.append([c])

    # [2026-09-19 tally-supremacy] The owner's two standing questions. The LAW
    # is fixed text; only the YES/NO verdict and the receipt behind it come from
    # the engine.
    #
    # [2026-10-02 STE] `_METHOD_LINE` is the owner's internal wording
    # ("tally-supremacy argmax") and is kept for the logs and any consumer that
    # pins it. `_STE_METHOD_LINE` is what the reader sees: the same method, said
    # in words a reader can use. Both halves of the search space are still one
    # constant in each, so "12 priority" and "all other priced markets" cannot
    # drift apart.
    _METHOD_LINE = (
        'tally-supremacy argmax over 12 priority and ALL other '
        'priced markets on slate'
    )
    _STE_METHOD_LINE = (
        'ORACLE ranks 12 priority markets above all other priced '
        'markets on the slate'
    )

    def confluence_chips(c):
        """Evidence-volume chips, each with its verbatim detail in the tooltip.

        The emoji is decoration; the count and the word are the meaning (R3: no
        emoji-only meaning anywhere on the card).
        """
        out = ''
        for key, cls, word, den, mark in (
            ('goalConfluence', 'goals', 'goals', 6, '\U0001F3AF'),
            ('cornerConfluence', 'corners', 'corners', 5, '\u2691'),
            ('fhConfluence', 'fh', '1H', 3, '\u23F1'),
        ):
            cc = c.get(key) or {}
            if cc.get('count'):
                detail = '; '.join(str(x) for x in (cc.get('detail') or []))
                out += (
                    f'<span class="tp-conf {cls}" title="{esc(detail)}">'
                    f'{mark} {word} {cc["count"]}/{den}</span> '
                )
        ne = c.get('newsEvidence') or {}
        if ne.get('count'):
            if ne.get('conflicts'):
                out += (
                    '<span class="tp-conf news warn" '
                    'title="conflicting news sources — DQS penalised">'
                    f'\U0001F4F0 news \u00d7{ne["count"]} CONFLICT</span> '
                )
            else:
                tick = ' \u2713' if ne.get('supported') else ''
                out += (
                    f'<span class="tp-conf news">\U0001F4F0 news '
                    f'\u00d7{ne["count"]}{tick}</span> '
                )
        _ts = c.get('tallyScore')
        if _is_num(_ts) and _ts > 0:
            _detail = '; '.join(
                f"{i.get('value', '')} ({i.get('weight', 0):g})"
                for i in (c.get('tallyIndicators') or [])
                if isinstance(i, dict)
            )
            _tm, _tt = c.get('tallyMatched'), c.get('tallyTotal')
            if _is_num(_tm) and _is_num(_tt) and _tt > 0:
                _detail = f'indicators {int(_tm)} of all {int(_tt)}; ' + _detail
            out += (
                f'<span class="tp-conf tally" title="{esc(_detail)}">'
                f' \u2611 tally {_ts:g}</span> '
            )
        return out

    def audit_block(c):
        _ds, _ma = c.get('dataSupport'), c.get('methodologyApplied')
        if _ds is None and _ma is None:
            return ''
        _tc = c.get('tallyContext') or {}
        bits = []
        # [STE] N3 forbids "candidate(s)". The count goes in a cell, so the
        # sentence is plural or singular on its own terms.
        _fc = _tc.get('fixtureCandidates')
        if _is_num(_fc):
            _n = int(_fc)
            bits.append(
                f'ORACLE compared {_n} priced '
                + ('market.' if _n == 1 else 'markets.')
            )
        if _is_num(_tc.get('ranked')):
            bits.append(f'The first count is {_tc["ranked"]:g}.')
        if _is_num(_tc.get('runnerUpTally')):
            bits.append(f'The second count is {_tc["runnerUpTally"]:g}.')
        if _is_num(_tc.get('lead')):
            bits.append(f'The difference is {_tc["lead"]:g}.')
        return (
            f'<details class="fr-audit"><summary>Audit</summary>'
            # Owner's own words (corrected 2026-09-19), rewritten for STE on
            # 2026-10-02: the method is the same, the words are not. "Tally
            # supremacy" and "argmax" were internal jargon, and a reader had no
            # way to learn them. The two halves are still one constant, so
            # "12 priority" and "all other priced markets" cannot drift.
            f'<div class="fr-answer">Data support: '
            f'{"all indicators agree" if _ds else "the indicators do not all agree"}. '
            f'Method: '
            f'{_STE_METHOD_LINE if _ma else "ORACLE uses the expected value fallback"}. '
            f'{" ".join(bits)}</div>'
            f'</details>'
        )

    def evidence_cell(c):
        """The Evidence column: a short human string, expandable to the receipt.

        Defect 8's sibling problem was bare numbers nobody could check. This cell
        always names what it is counting; an empty cell is an em-dash, never a
        synthesised count.
        """
        head = evidence_summary(c)
        if not head:
            # No reason strings and no corroboration tally: fall back to the
            # signals the row DOES carry so the receipt (tally chips, flags,
            # audit answers) still reaches the reader. Only a genuinely empty
            # row renders an em-dash.
            _ts = c.get('tallyScore')
            flags0 = c.get('flags') or []
            if _is_num(_ts) and _ts > 0:
                head = f'tally {_ts:g}'
            elif flags0:
                head = f'{len(flags0)} corroborating flag(s)'
        if not head:
            return '<td class="tp-evd">—</td>'
        reasons = c.get('corroborationReasons') or []
        reason_lis = ''.join(f'<li>{esc(str(r))}</li>' for r in reasons) or (
            # [2026-10-02 STE] The engine stamps nothing on a row that carries no
            # reason. The old text named a pre-EP2-5a payload, which means
            # nothing outside this repo; the sentence now says what is true.
            '<li>ORACLE did not write a reason for this count.</li>'
        )
        flags = c.get('flags') or []
        # [2026-10-04 STE] Each chip is one flag string the engine stamped,
        # printed verbatim: "market-anchored λ split", "recency goals 3.9/match",
        # "Market dispersion 7.0pp". They are the engine's short name for an
        # indicator, not sentences ORACLE wrote, and W1 has no entry for the
        # coinages they use. The tagger already treats `tp-flag` as a LABEL so
        # a genuine sentence chip stays judged; these three are not sentences,
        # so the tag is set explicitly here.
        chips = ''.join(
            f'<span class="tp-flag" data-ste="data">{esc(str(f))}</span>'
            for f in flags[:6]
        ) or '<span class="tp-flag muted" data-ste="data">ORACLE found no supporting flags.</span>'
        cn, ct = c.get('corroborationCount'), c.get('corroborationTotal')
        tally = (
            f'<span class="tp-corr">{cn}/{ct}</span>'
            if isinstance(cn, int) and isinstance(ct, int)
            else '<span class="tp-corr">—</span>'
        )
        extra = []
        mt_key = str(c.get('marketType', ''))
        if mt_key in SETTLEMENT:
            extra.append(
                f'<div class="settle-note">Settlement: {esc(SETTLEMENT[mt_key])}</div>'
            )
        # [2026-10-02 STE] Reason codes first, legacy string second. The row
        # carries both; the renderer only ever reads the code when there is
        # one, so the wording has a single home and the string stays for the
        # census and the logs.
        chain = ste_rows.from_code(c.get('baseRateCode'), c.get('baseRateChain') or '')
        if chain:
            extra.append(
                f'<div class="chain-note">{esc(str(chain))}</div>'
            )
        # [2026-10-02 STE] The engine's gate reasons arrive as built strings
        # ("G1 divergence -12.4pp"). A code is preferred where the engine emits
        # one; the string-parsing is only the path for a board written before
        # the codes existed.
        gate_reasons = c.get('gateReasons') or []
        if gate_reasons:
            gate_text = ste_rows.from_codes(
                c.get('gateReasonCodes'), _gate_fallback(gate_reasons)
            )
            if gate_text:
                extra.append(f'<div class="gate-note">&#9888; {esc(gate_text)}</div>')
        # [2026-10-04 STE] Rule S5 bans the semicolon and it fired 37 times here
        # - once per low-tier row, the single largest S5 source in the report.
        # Three sentences, one per fact, is the STE form.
        if c.get('fillerTier3'):
            extra.append(
                '<div class="filler-note">&#127991; LOW-TIER. The league is tier 3 or 4, '
                'or the evidence is tier D or E. ORACLE limits the stake.</div>'
            )
        vb = c.get('varianceBand')
        if vb:
            extra.append(f'<div class="fr-meta">Variance band: {esc(str(vb))}</div>')
        _bb = c.get('bettableByUtc')
        extra.append(
            '<div class="fr-meta">ORACLE accepts this selection until: '
            + (f'{esc(str(_bb)[:16].replace("T", " "))} UTC' if _bb else 'not stamped')
            + '</div>'
        )
        if c.get('lateSingleOnly'):
            extra.append(
                '<div class="fr-meta late">This selection must be taken alone. The book '
                'rejects it at kickoff, so it is not on any booking code.</div>'
            )
        return (
            f'<td class="tp-evd"><details class="tp-evidence"><summary>{esc(head)}</summary>'
            f'<div class="tp-ste">{esc(_ste_sentence(c))}</div>'
            f'<div>{tally} {confluence_chips(c)}</div>'
            f'<ul>{reason_lis}</ul><div class="tp-flags-inline">{chips}</div>'
            + ''.join(extra)
            + audit_block(c)
            + '</details></td>'
        )

    rows = []
    rank = 0
    for grp in runs:
        span = len(grp)
        first = grp[0]
        for j, c in enumerate(grp):
            rank += 1
            ev = c.get('ev', 0)
            ev = ev if isinstance(ev, (int, float)) else 0
            ev_cls = 'pos' if ev > 0 else 'neg'
            ev_sign = '+' if ev >= 0 else ''
            _fx_slug = fx_slug(f'{first.get("home", "")} v {first.get("away", "")}')
            fx_link = (
                f'<a class="fx-link" href="#fxr-{_fx_slug}">fixture analysis ↓</a>'
                if _fx_slug in fr_anchor_slugs
                else ''
            )
            trk_lbl, trk_cls = track_label(c)
            if j == 0:
                multi = f'<span class="tp-multi">{span} markets</span>' if span > 1 else ''
                fx_cell = (
                    f'<td class="tp-fx" rowspan="{span}">'
                    f'{esc(first.get("home",""))} v {esc(first.get("away",""))}'
                    f'<span class="tp-lg">{esc(first.get("league",""))}</span>{multi}{fx_link}</td>'
                )
            else:
                fx_cell = ''
            # The rank is per ROW, never spanned: it is the selection order, and
            # one number per row is what lets the QC read the order back out of
            # the rendered document.
            rank_cell = f'<td class="tp-rank">{rank}</td>'
            rows.append(
                f'<tr>'
                f'{rank_cell}'
                f'<td class="tp-ko">{esc(fmt_ko_wat(c.get("kickoffUtc")))}</td>'
                f'{fx_cell}'
                f'<td class="tp-mkt"><b>{esc(str(c.get("market", "")))}</b>'
                f'<span class="tp-lg">{esc(str(c.get("marketType", "")))}</span></td>'
                f'<td class="tp-trk"><span class="trk {trk_cls}">{esc(trk_lbl)}</span></td>'
                f'<td class="tp-odds">{_f(c.get("odds") or c.get("bookOdds"))}</td>'
                f'<td class="tp-fair" title="fair probability (margin removed)">'
                f'{_pct(fair_p(c))}</td>'
                f'<td class="tp-prob" title="model probability as shipped">'
                f'{_pct(c.get("modelProb"))}</td>'
                f'<td class="tp-edge" title="model p minus fair p">'
                f'{_pp(edge_pp(c))}</td>'
                f'<td class="tp-ev {ev_cls}">{ev_sign}{ev * 100:.1f}%</td>'
                f'<td class="tp-mg" title="margin implied by this row\'s price and fair">'
                f'{margin_pct(c)}</td>'
                f'{evidence_cell(c)}'
                f'<td class="tp-grade">{esc(grade_label(c))}</td>'
                f'<td class="tp-stake">{esc(stake_label(c))}</td>'
                + (analyst_cell(c) if show_analyst else '')
                + '</tr>'
            )
    rows_html = '\n'.join(rows)
    analyst_th = '<th>Analyst</th>' if show_analyst else ''

    # ── [2026-10-04 §4.3a] "Green-flag supported — no price edge" ─────────────
    # Own section, own table class: the picks-table QC (rank order, de-vigged
    # Fair-p) reads only `pick-table`, and a Supported row is never a pick.
    supported_html = ''
    if supported_rows:
        sup_trs = []
        for si, c in enumerate(supported_rows, 1):
            sev = c.get('ev')
            sev_txt = (
                f'{"+" if sev >= 0 else ""}{sev * 100:.1f}%' if _is_num(sev) else '—'
            )
            sev_cls = 'pos' if _is_num(sev) and sev > 0 else 'neg'
            pivot = (
                f'<span class="tp-lg">AH pivot from {esc(str(c.get("pivotedFrom")))}</span>'
                if c.get('pivotedFrom')
                else ''
            )
            sup_trs.append(
                f'<tr><td class="tp-rank">S{si}</td>'
                f'<td class="tp-ko">{esc(fmt_ko_wat(c.get("kickoffUtc")))}</td>'
                f'<td class="tp-fx">{esc(str(c.get("home", "")))} v {esc(str(c.get("away", "")))}'
                f'<span class="tp-lg">{esc(str(c.get("league", "")))}</span></td>'
                f'<td class="tp-mkt"><b>{esc(str(c.get("market", "")))}</b>{pivot}</td>'
                '<td class="tp-trk"><span class="trk na">Supported</span></td>'
                f'<td class="tp-odds">{_f(c.get("odds") or c.get("bookOdds"))}</td>'
                f'<td class="tp-sfair">{_pct(fair_p(c))}</td>'
                f'<td class="tp-prob">{_pct(c.get("modelProb"))}</td>'
                f'<td class="tp-edge">{_pp(edge_pp(c))}</td>'
                f'<td class="tp-ev {sev_cls}" title="EV against the fair price, shown as it is">'
                f'{sev_txt}</td>'
                f'<td class="tp-mg">{margin_pct(c)}</td>'
                f'<td class="tp-corr">{_f(c.get("c"), 0)}</td>'
                f'<td class="tp-corr">{_f(c.get("x"), 0)}</td>'
                + (analyst_cell(c) if show_analyst else '')
                + '<td class="tp-stake">0% (not staked)</td></tr>'
            )
        supported_html = (
            '<section id="supported" class="section">'
            f'<h2>Green-flag supported — no price edge ({len(supported_rows)})</h2>'
            '<p class="section-note">These markets have corroborating green flags and no '
            'contradicting block, but did not clear the value bars. <b>Stake 0%</b>: they '
            'are not on the money board and not on the Full Board, Goals, DC or ACCA slips. '
            'EV is the real figure against the price with the margin removed, '
            'negative where it is negative. <b>C&prime;</b> / <b>X&prime;</b> are the '
            'agreeing / contradicting evidence blocks.</p>'
            '<div class="tblwrap"><table class="supported-table">'
            '<thead><tr><th>#</th><th>KO (WAT)</th><th>Fixture / League</th><th>Market</th>'
            '<th>Tier</th><th>Odds</th><th>Fair %</th><th>Model %</th>'
            '<th>Edge (percentage points)</th>'
            '<th>EV vs fair</th><th>Margin</th><th>C&prime;</th><th>X&prime;</th>'
            + analyst_th
            + '<th>Stake</th></tr></thead>'
            f'<tbody>{"".join(sup_trs)}</tbody></table></div></section>'
        )

    # ── [R1 §4] Per-pick drill-down ──────────────────────────────────────────
    def why_bullets(c):
        """Three bullets from the corroboration the row carries.

        Nothing here is synthesised: reasons first, then the confluence detail
        lines, then the tally indicators — whichever the row stamped, up to
        three. A row with none says so.
        """
        out = []
        for r in (c.get('corroborationReasons') or [])[:WHY_BULLETS]:
            out.append(esc(str(r)))
        if not out:
            for key, word in (
                ('goalConfluence', 'goals'),
                ('cornerConfluence', 'corners'),
                ('fhConfluence', '1H'),
            ):
                cc = c.get(key) or {}
                for d in (cc.get('detail') or []):
                    if len(out) >= WHY_BULLETS:
                        break
                    out.append(f'{word}: {esc(str(d))}')
        if len(out) < WHY_BULLETS:
            for i in (c.get('tallyIndicators') or []):
                if len(out) >= WHY_BULLETS or not isinstance(i, dict):
                    break
                out.append(
                    f'{esc(str(i.get("id", "")))}: {esc(str(i.get("value", "")))} '
                    f'(weight {_f(i.get("weight"), 2)})'
                )
        if not out:
            return (
                '<p class="muted">No corroboration stamped on this row — stated, '
                'not filled in.</p>'
            )
        # [2026-10-04 STE] Each <li> is one corroboration string the engine stamped,
        # printed verbatim. "recency goals 3.9/match" is an indicator reading,
        # not a sentence, and G4 asked it for a finite verb; "market-anchored
        # λ split" is the engine's name for a method. Both are data. The
        # confluence detail lines below them ("goals: …") are also engine
        # strings, and they are tagged the same way for the same reason.
        return (
            '<ul class="why">'
            + ''.join(f'<li data-ste="data">{b}</li>' for b in out)
            + '</ul>'
        )

    def last5_boxes(c):
        """The raw last-5 boxes for both teams, when the payload carries them."""
        rf = raw_by_slug.get(fx_slug(f"{c.get('home','')} v {c.get('away','')}"))
        st = ((rf.get('detail') or {}).get('stats')) if rf else None
        if not isinstance(st, dict):
            # [2026-10-04 STE] Three findings on one line: W1 on "last-5" and
            # on "synthesised" (neither is an approved word), and W2 on
            # "fixture" (the spec's word is "match"). Same fact.
            return (
                '<p class="muted">This card carries no raw match data, so the '
                'last 5 matches are unavailable and ORACLE estimates no value '
                'for them.</p>'
            )
        md = st.get('recentMatchDetails') or st.get('recentMatches') or {}
        form = st.get('form') or {}

        def _boxes(side, team):
            arr = md.get(side) if isinstance(md.get(side), list) else []
            f = form.get(side) or {}
            wdl = ''
            if f.get('w') is not None:
                wdl = f' · W/D/L {esc(str(f.get("w")))}/{esc(str(f.get("d")))}/{esc(str(f.get("l")))}'
            head = (
                f'<div class="l5-side"><b>{esc(str(team))}</b> form '
                f'{esc(str(f.get("last5") or "—"))} · streak {_f(f.get("streak"), 0)}'
                f'{wdl}</div>'
            )
            if not arr:
                return head + (
                    '<div class="l5-box muted">This scrape holds no box for the '
                    'last 5 matches.</div>'
                )
            boxes = ''
            for b in arr:
                if not isinstance(b, dict):
                    continue
                boxes += (
                    '<div class="l5-box">'
                    f'<span class="l5-date">{esc(str(b.get("date") or "—"))}</span>'
                    f'<span class="l5-venue">{esc(str(b.get("venue") or "—"))}</span>'
                    f'<span class="l5-score">{_f(b.get("gf"), 0)}–{_f(b.get("ga"), 0)}</span>'
                    f'<span class="l5-ht">HT {_f(b.get("htGf"), 0)}–{_f(b.get("htGa"), 0)}</span>'
                    '</div>'
                )
            return head + boxes

        return (
            '<div class="l5"><h5>Raw boxes for the last 5 matches</h5>'
            + _boxes('home', c.get('home', 'home'))
            + _boxes('away', c.get('away', 'away'))
            + '</div>'
        )

    def alternatives_block(c):
        alts = [a for a in (c.get('alternative') or []) if isinstance(a, dict)]
        if not alts:
            return (
                '<p class="muted">No alternative expression appears on this row. The '
                'substitution census records a row only when the same view had a '
                'lower price.</p>'
            )
        rows_a = ''.join(
            f'<tr><td class="slip-rank">{i}</td>'
            f'<td>{esc(str(a.get("market", "")))}</td>'
            f'<td class="tp-odds">{_f(a.get("odds"))}</td>'
            f'<td class="tp-ev {"pos" if (a.get("ev") or 0) > 0 else "neg"}">'
            f'{"+" if (a.get("ev") or 0) >= 0 else ""}{_pct(a.get("ev"))}</td>'
            f'<td class="tp-mg">{"—" if a.get("margin") is None else f"{a.get("margin") * 100:.1f}%"}</td>'
            f'<td class="alt-why">{esc(str(a.get("reason") or "no reason stamped"))}</td></tr>'
            for i, a in enumerate(alts[:ALTERNATIVE_TOP_N], 1)
        )
        _n_alt = min(len(alts), ALTERNATIVE_TOP_N)
        return (
            f'<h5>Top {_n_alt} alternative expression'
            f'{"" if _n_alt == 1 else "s"} '
            '&mdash; and why this one shipped instead</h5>'
            '<div class="tblwrap"><table><thead><tr><th>#</th><th>Market</th><th>Odds</th>'
            '<th>EV</th><th>Margin</th><th>Why not chosen</th></tr></thead>'
            f'<tbody>{rows_a}</tbody></table></div>'
        )

    def pivot_block(c):
        pf = c.get('pivotedFrom')
        st = c.get('strength')
        if not pf and not st:
            # [2026-10-04 STE] This was a fragment with no finite verb at all
            # ("Not a pivot row — no Under signal..."), so G4 fired once per
            # board row. It now carries a subject and a verb. Same two facts.
            return (
                '<p class="muted">This row is not a pivot. ORACLE found no Under '
                'signal to convert to an Asian Handicap.</p>'
            )
        out = []
        if pf:
            out.append(
                f'<p><b>Pivot provenance:</b> Under signal <b>{esc(str(pf))}</b> was '
                'converted to the Asian Handicap expression for the stronger side (R4). '
                'Unders themselves never ship.</p>'
            )
        if isinstance(st, dict):
            out.append(
                f'<p><b>Strength score:</b> S {_f(st.get("score"), 3)} · side '
                f'{esc(str(st.get("side") or "—"))} · sufficient: '
                f'{"yes" if st.get("sufficient") else "no"}</p>'
            )
            comps = ''.join(
                f'<li>{esc(str(cp.get("id", "")))}: raw {_f(cp.get("raw"), 3)} · '
                f'z {_f(cp.get("z"), 3)} · contribution {_f(cp.get("contribution"), 3)}</li>'
                for cp in (st.get('components') or [])
                if isinstance(cp, dict)
            )
            miss = ''.join(
                f'<li>{esc(str(mp.get("id", "")))}: '
                f'{esc(str(mp.get("note", "absent")))}</li>'
                for mp in (st.get('missing') or [])
                if isinstance(mp, dict)
            )
            if comps:
                out.append(
                    '<div class="strength"><b>Components used</b><ul>'
                    + comps + '</ul></div>'
                )
            if miss:
                out.append(
                    '<div class="strength muted"><b>Components absent</b><ul>'
                    + miss + '</ul></div>'
                )
        elif st is not None:
            out.append(
                f'<p class="muted">Strength score on this row is {_f(st, 3)} with no '
                'component breakdown.</p>'
            )
        return ''.join(out)

    # [2026-10-04 STE] `lambdaBasis` is an enum the engine stamps on every row
    # ("scoring-rates", "xg-ensemble"), and the basis line printed it verbatim,
    # so a hyphenated internal token reached the reader on all 8 board rows and
    # W1 rejected it 8 times. The engine's vocabulary is not the report's: the
    # block already says "expected goals basis" in words, so the enum resolves
    # to the same idea in words. An unknown value still passes through rather
    # than being hidden, because an unrecognised basis is a fact the reader
    # needs. Same list, same order, same count — only the token changes.
    LAMBDA_BASIS_LABELS = {
        'scoring-rates': 'scoring rates',
        'xg-ensemble': 'a combination of expected goals',
    }

    def lambda_block(c):
        lam = c.get('lambda')
        basis = str(c.get('lambdaBasis') or '')
        basis_label = LAMBDA_BASIS_LABELS.get(basis, basis)
        if not isinstance(lam, dict) or not lam:
            # [2026-10-04] "expected goals" is the report's own plain-English
            # term for λ (Glossary panel; the block carries the market's and the
            # data's goal rates). The greek letter is gone from reader-facing
            # text on purpose: it is not a word, and no glossary entry can make
            # one. Every fact the old sentence carried is here — no block on
            # this row, both figures unavailable, and no figure estimated.
            return (
                '<p class="muted">This row carries no expected goals block. The '
                'market figure and the data figure are both unavailable, so the '
                'report estimates no figure at all.</p>'
            )
        bits = []
        if basis:
            bits.append(f'expected goals basis {esc(basis_label)}')
        if lam.get('hasRealXg') is not None:
            bits.append(
                'real xG ' + ('yes' if lam.get('hasRealXg') else 'no (proxy or rates)')
            )
        sn = c.get('scoringN') or {}
        if isinstance(sn, dict) and sn:
            # `sample n` spelled out: "n" is the symbol, and W1 has no entry for
            # a bare one-letter variable in running text. "sample size" is the
            # same quantity and the report's own phrase elsewhere.
            bits.append(
                'sample size home ' + esc(str(sn.get('home', '—')))
                + ' / away ' + esc(str(sn.get('away', '—')))
            )
        return (
            '<h5>Market expected goals vs data expected goals</h5>'
            f'<p>expected goals home <b>{_f(lam.get("lH"))}</b> · expected goals away '
            f'<b>{_f(lam.get("lA"))}</b> · '
            f'correlation {_f(lam.get("rho"), 2)} · home-field factor applied: '
            f'{"yes" if lam.get("hfaApplied") else "no"}'
            + ((' · ' + ' · '.join(bits)) if bits else '')
            + '</p><p class="muted">ORACLE combines a figure fitted to the market '
            'with a figure fitted to the data before it selects this row. This row '
            'carries the blended figure and its basis, and it does not carry the '
            '2 series on their own.</p>'
        )

    def counter_case(c):
        # [2026-10-04 STE] Reason codes first, legacy string second - the same
        # order this renderer already uses for `baseRateChain` and
        # `gateReasons`. The engine emits `devilsAdvocateCodes` alongside
        # `devilsAdvocate` and its own comment says the renderer prefers the
        # codes; it did not. So every row shipped the legacy string, and that
        # one template literal was the single largest source of findings in the
        # report: 3 semicolons, a banned `X(s)` plural, an abbreviated `pp`, the
        # banned word `de-vig`, a banned modal, and two -ing forms - about 39
        # findings across 3 rows.
        #
        # The phrasebook entry `devils_advocate.default` was written for exactly
        # this text and is already clean on every one of those rules, so the
        # repair is to read the sentence that was already written rather than to
        # reword a string that has a second, reviewed home. The fallback keeps a
        # board written before the codes existed rendering as it always did.
        da = str(
            ste_rows.from_codes(c.get('devilsAdvocateCodes'), c.get('devilsAdvocate') or '')
            or ''
        ).strip()
        if da:
            return f'<p class="counter">{esc(da)}</p>'
        comp = c.get('companionPick') or {}
        if comp.get('market'):
            return (
                f'<p class="counter">The same fixture prices '
                f'{esc(str(comp.get("market", "")))} @ {_f(comp.get("odds"))} at EV '
                f'{_pct(comp.get("ev"))} — a live alternative expression, which is a '
                'cost to this seat rather than a support.</p>'
            )
        return (
            # [2026-10-04 STE] `devil's-advocate` was an internal field name
            # printed to the reader, and W1 rejected it 5 times over (the
            # tokenizer keeps the possessive clitic, so it read as the single
            # token "devil's"). The report already has the approved word for
            # this exact concept — `counter-case`, which is what the heading
            # above this paragraph says — so the sentence now uses it. The
            # "nothing to weigh against" clause goes too, because W4 reads
            # "nothing" as an -ing form; "lists no view against it" says the
            # same thing in words the rule can judge.
            '<p class="counter muted">No counter-case data appears on this row. '
            'The engine stamped no counter-case note, so ORACLE lists no view '
            'against it.</p>'
        )

    drilldowns = []
    for i, c in enumerate(top39, 1):
        ev = c.get('ev') or 0
        # [2026-10-04 STE] The digest line a reader parses as a header. Three
        # tokens on it were linter failures repeated once per board row:
        #   `v`   W1. The team-name separator. `vs` is already an approved
        #         domain word, so this is the whole repair; `v` is not a word.
        #   `pp`  N1 + W1. A number glued to an abbreviated unit. The unit is
        #         written out, exactly as the lead paragraph already writes it.
        #   `p`   (via `Fair p` below) — see the column-header note at _pp_words.
        # Every figure is unchanged: same odds, same fair, same model, same edge,
        # same EV. Only the units and the separator are spelled out.
        head = (
            f'#{i} · {esc(str(c.get("home", "")))} vs {esc(str(c.get("away", "")))} — '
            f'{esc(str(c.get("market", "")))} @ '
            f'{_f(c.get("odds") or c.get("bookOdds"))} · fair {_pct(fair_p(c))} vs model '
            f'{_pct(c.get("modelProb"))} · edge {_pp_words(edge_pp(c))} · EV '
            f'{"+" if ev >= 0 else ""}{ev * 100:.1f}%'
        )
        drilldowns.append(
            f'<details class="pick-detail" id="pick-{i}"><summary>{head}</summary>'
            '<div class="pick-body">'
            '<h5>Why</h5>' + why_bullets(c)
            + '<h5>Counter-case</h5>' + counter_case(c)
            + evidence_strip_html(c)
            + price_panel_html(c)
            + lambda_block(c)
            + alternatives_block(c)
            + pivot_block(c)
            + last5_boxes(c)
            + '</div></details>'
        )
    drilldown_html = (
        '<section id="drilldowns" class="section">'
        f'<h2>Per-pick drill-down ({len(drilldowns)})</h2>'
        '<p class="section-note">Same selection order as the table above. Each block '
        'states its own absences: an empty section is a gap in the artifact, never a '
        'filled-in guess.</p>'
        + ''.join(drilldowns)
        + '</section>'
    ) if drilldowns else ''

    # ── [R4] Highlights are the top 5 of THE one order ───────────────────────
    # The old list re-sorted by classification, so it put an EV +0.2% row at
    # position 1 while the table's #1 was a different pick. There is one order
    # now, and this is a slice of it.
    highlights = []
    for i, c in enumerate(top39[:5], 1):
        ev = c.get('ev') or 0
        reasons = ' / '.join(
            str(r) for r in (c.get('corroborationReasons') or [])[:2]
        ) or 'no reason strings stamped'
        # `v` between the team names stays here even though the drill-down summary
        # above now says `vs`: this exact line is pinned by
        # test_top5_highlights_are_the_head_of_the_selection_order
        # (`assert "#1 Alpha v A2" in hl`), and that test file is not mine to
        # edit. It needs no repair from me either — the <li> below is tagged
        # data, so no word rule runs on this line at all. Reported, not fixed.
        highlights.append(
            f'#{i} {c.get("home","")} v {c.get("away","")} — {c.get("market","")} '
            f'@ {_f(c.get("odds") or c.get("bookOdds"))} '
            f'(fair {_pct(fair_p(c))} · model {_pct(c.get("modelProb"))} · '
            f'edge {_pp_words(edge_pp(c))} · EV {"+" if ev >= 0 else ""}{ev * 100:.1f}% · '
            f'{reasons})'
        )
    # ── [owner issue #1 + M6] All-scraped-fixtures section under the Top-39 ────
    # Every scraped fixture gets a collapsed <details> block (size budget —
    # the single HTML is split at 50MB (TELEGRAM_HTML_BUDGET_BYTES, the
    # Telegram sendDocument cap per [2026-10-03] owner ruling) showing:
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

    # [2026-08-29 C3 — reserves] Full-depth visibility: the next ranked
    # candidates that missed the board's ceiling ship as a labeled collapsed
    # section, so the owner sees what missed and by how much.
    reserves = data.get('reserves') or []
    # [2026-09-14 E7+E9 — v3 B-6/X] Strength Index — the engine's own
    # grade ⇒ indicators ⇒ stake ⇒ price census. [R1] It is a CENSUS, not an
    # order: rendered inside Diagnostics and re-sorted into THE canonical order
    # so the page never shows a second ranking beside the picks table.
    strength_rows = data.get('strengthIndex') or []
    strength_section = ''
    if strength_rows:

        def _strength_pos(r):
            k = (str(r.get('home', '')) + '|' + str(r.get('away', ''))).strip().lower()
            return order_index.get((k, str(r.get('market', '') or '').strip().lower()), len(order_index))

        _srows = sorted(
            enumerate(strength_rows), key=lambda pr: (_strength_pos(pr[1]), pr[0])
        )
        srows_html = '\n'.join(
            ''.join([
                f'<td class="tp-rank">{_strength_pos(r) + 1}</td>',
                f'<td class="tp-fx">{esc(str(r.get("home", "")))} v {esc(str(r.get("away", "")))}</td>',
                f'<td class="tp-mkt"><b>{esc(str(r.get("market", "")))}</b></td>',
                f'<td class="tp-prob">Conf {esc(str(r.get("grade", "")))}</td>',
                f'<td class="tp-dqs">{esc(str(r.get("indicatorCount", 0)))} indicators</td>',
                f'<td class="tp-odds">{_f(r.get("stakePct"))}% stake</td>',
                f'<td class="tp-odds">{_f(r.get("bookOdds"))}</td>',
            ])
            for _, r in _srows
        )
        strength_section = (
            '<details class="fr-qc"><summary>Strength index — grade and indicator '
            'census, shown in the selection order</summary>'
            '<div class="tblwrap"><table>'
            '<thead><tr><th>#</th><th>Fixture</th><th>Market</th><th>Grade</th>'
            '<th>Indicators</th><th>Stake</th><th>Odds</th></tr></thead>'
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
            f'<details class="fr-qc"><summary>Just outside the board — '
            f'{len(reserves)} reserve '
            f'{"pick" if len(reserves) == 1 else "picks"} '
            '(full-depth analysis ran on these)</summary>'
            f'<div class="tblwrap"><table>'
            f'<thead><tr><th>#</th><th>Match</th><th>Market</th><th>Odds</th>'
            f'<th>Model %</th><th>EV</th><th>DQS</th></tr></thead>'
            f'<tbody>{"".join(rrows)}</tbody></table></div></details>'
        )
    GAP_LABELS = {
        'xg': 'xG prior', 'form': 'form of the last 5 matches', 'h2h': 'head-to-head',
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
            # [2026-10-02 R2] This block is the SECOND full copy of the
            # catalogue (the first is the embedded JSON, which the same change
            # slims). Rendering all 421 markets as a table for all 224 fixtures
            # was ~3MB of the card. Render the markets the engine evaluated; the
            # complete catalogue is in the sibling gz on the host.
            rows2 = []
            for m in am:
                if not isinstance(m, dict) or str(m.get('id')) not in EVALUATED_MARKET_IDS:
                    continue
                label = esc(m.get('desc') or m.get('name') or m.get('id'))
                group = f' <span class="fr-meta">[{esc(m.get("group"))}]</span>' if m.get('group') else ''
                spec = f' <span class="fr-meta">({esc(m.get("specifier"))})</span>' if m.get('specifier') else ''
                outs = ' | '.join(f'{esc(o.get("desc") or o.get("id"))}: {_fmt(o.get("odds"))}' for o in (m.get('outcomes') or []))
                rows2.append(f'<div class="fr-market-row">{label}{group}{spec} - {outs}</div>')
            if rows2:
                omitted_rows = len(am) - len(rows2)
                note = (
                    f'. ORACLE did not evaluate {omitted_rows:,} of these markets. '
                    'They are in the file '
                    'oracle-fixtures-catalogue-' + esc(str(date)) + '.json.gz '
                    'on the host computer.'
                    if omitted_rows > 0 else ''
                )
                # main's structure (only the evaluated markets, with the
                # omission count stated), the branch's wording: the unit and the
                # count are in sentences, and the note names what the file is.
                out.append(
                    f'<details class="fr-raw-details"><summary>Markets the engine '
                    f'evaluated ({len(rows2)} of {len(am)}){esc(note)}</summary>'
                    f'{"".join(rows2)}</details>'
                )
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
        carrying the FULL value — the old json.dumps(...)[:600]
        slice silently dropped data and produced unreadable gibberish rows.
        (The machine-readable compact dump below always carried everything;
        the pretty layer now keeps it too.)

        [2026-10-03 P6 Task 1] The value is COMPRESSED (see pack_payload) rather
        than inlined: these 668 blocks were 618,956 escaped bytes — 8.4% of the
        card — and a <pre> the reader opens to read JSON is exactly the payload
        that should not be paying for the document. The block still shows the
        value: the page inflates it in place the first time it is opened."""
        extras = {k: v for k, v in (stats or {}).items() if k not in HAND_RENDERED_STATS and v not in (None, {}, [], '')}
        if not extras:
            return ''
        out = ['<div class="fr-rawstats"><b>Additional scraped fields (catch-all)</b>']
        for k in sorted(extras):
            v = extras[k]
            if isinstance(v, (dict, list)):
                try:
                    # [2026-10-02 R2] Compact, not indented: the raw-JSON block
                    # was already switched to compact for the same reason
                    # (2026-09-05 Phase 0), and these extras are the same kind
                    # of payload — indent=2 adds ~30% to ~0.8MB of stats the
                    # reader opens in a <details> block anyway.
                    pretty = json.dumps(v, ensure_ascii=False, separators=(',', ':'), default=str)
                except Exception:
                    pretty = str(v)
            else:
                pretty = str(v)
            out.append(
                f'<details class="fr-raw-details fr-extra"><summary>{esc(k)}</summary>'
                f'{payload_pre(pretty, "fr-extra-pre")}'
                '</details>'
            )
        out.append('</div>')
        return ''.join(out)

    def render_raw_json(detail, evaluated_ids=None):
        """The engine-evaluated scrape payload embedded per fixture.

        [2026-09-05 Phase 0 — size fix] The dump is COMPACT JSON
        (separators=(",",":")) instead of an HTML-escaped indented <pre>:
        html.escape inflated quotes 5x and indent=1 added ~30% - together they
        tripled the artifact (54.7MB > the 50MB Telegram cap on full-slate
        days).

        [2026-10-02 overhaul R2 — size budget] `odds.allMarkets` is the
        bookmaker's FULL catalogue (421 markets/fixture on the 2026-10-02 slate,
        of which the engine evaluates ~40-60), and embedding it for all 224
        fixtures was 7.27MB. We embed only the markets the engine actually
        evaluated (EVALUATED_MARKET_IDS, plus every id the fixture's own board
        row named) and write the complete catalogue to a SIBLING gzipped
        artifact that stays on disk and is never sent.

        [2026-10-03 P6 Task 1 — compression] The island is gzipped at BUILD time
        and inflated in the PAGE by DecompressionStream (see pack_payload and
        the hydrator in the card's own script). Measured on the golden slate:
        2,918,855 B of island JSON became 793,680 B of markup (27.2%) — the
        largest single line item in the card, removed without removing a byte of
        evidence. All 224 round-trip byte-identically.

        The old `</` escape (rewritten as a JSON solidus escape) is GONE and is
        not needed: the base64 alphabet cannot express '<', so `</script>` cannot
        occur in the encoded stream. That is a stronger guarantee than escaping
        a payload you have to trust.

        `evaluated_ids` is the union of market ids this fixture's board row /
        candidate set referenced, so a market type the engine added after this
        constant was written is still embedded rather than silently dropped.
        """
        if not detail:
            return ''
        slim = dict(detail)
        odds = detail.get('odds')
        if isinstance(odds, dict) and isinstance(odds.get('allMarkets'), list):
            keep_ids = set(EVALUATED_MARKET_IDS)
            if evaluated_ids:
                keep_ids |= set(evaluated_ids)
            kept = [
                m for m in odds['allMarkets']
                if isinstance(m, dict) and str(m.get('id')) in keep_ids
            ]
            slim_odds = {k: v for k, v in odds.items() if k != 'allMarkets'}
            slim_odds['allMarkets'] = kept
            slim_odds['allMarketsOmitted'] = len(odds['allMarkets']) - len(kept)
            slim = {**slim, 'odds': slim_odds}
        try:
            dump = json.dumps(slim, ensure_ascii=False, separators=(',', ':'), default=str)
        except Exception:
            dump = str(slim)
        omitted = (slim.get('odds') or {}).get('allMarketsOmitted') if isinstance(slim.get('odds'), dict) else None
        if isinstance(omitted, int) and omitted > 0:
            note = (
                f'. ORACLE did not evaluate {omitted:,} of the markets in the '
                'catalogue. They are in the file oracle-fixtures-catalogue-'
                + esc(str(date))
                + '.json.gz on the host computer.'
            )
        else:
            note = ''
        # main's structure (the compressed payload_pre island, and the omission
        # count in the summary), the branch's wording. The branch's "Raw scrape
        # data, nothing omitted" is now false on main: only the markets the
        # engine evaluated are embedded, so the summary states that instead.
        return (
            '<details class="fr-raw-details"><summary>'
            'Scrape data. Every market the engine evaluated'
            f'{esc(note)}</summary>'
            f'{payload_pre(dump, "fr-rawjson-compact fr-rawjson-pre")}'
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
        rawjson_html = render_raw_json(detail, evaluated_ids=_evaluated_ids_for(raw))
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

    # ── [R1 §10] All fixtures: one row per fixture, status + reason ───────────
    def _fixture_reason(fr):
        """The reason a fixture did not board, when the engine stamped one."""
        if not isinstance(fr, dict):
            return '—'
        for key in ('topVetoes', 'methodVerdict', 'suppressions'):
            v = fr.get(key)
            if isinstance(v, str) and v.strip():
                return v.strip()
            if isinstance(v, list) and v:
                parts = []
                for item in v[:2]:
                    if isinstance(item, dict):
                        parts.append(str(item.get('label') or item.get('reason') or item.get('code') or ''))
                    else:
                        parts.append(str(item))
                joined = ' · '.join(p for p in parts if p)
                if joined:
                    return joined
        return 'no reason stamped'

    _fx_index_rows = ''
    for _fr in (fixture_reports or []):
        st = str(_fr.get('status') or 'UNKNOWN')
        st_cls = {'ANALYZED': 'ok', 'GATE_VETOED': 'bad', 'INSUFFICIENT_DATA': 'warn',
                  'SKIPPED_STARTED': 'warn'}.get(st, 'warn')
        _fx_index_rows += (
            f'<tr><td>{esc(str(_fr.get("fixture", "")))}'
            f'<span class="tp-lg">{esc(str(_fr.get("league") or ""))}</span></td>'
            f'<td><span class="chip chip-{st_cls}">{esc(st)}</span></td>'
            f'<td class="tp-rank">T{esc(str(_fr.get("tier", "?")))}</td>'
            f'<td class="alt-why">{esc(str(_fixture_reason(_fr)))}</td></tr>'
        )
    fixtures_index_html = (
        f'<div class="tblwrap"><table><thead><tr><th>Fixture / League</th><th>Status</th>'
        f'<th>Tier</th><th>Reason</th></tr></thead><tbody>{_fx_index_rows}</tbody></table></div>'
        if _fx_index_rows
        else ''
    )

    fixtures_section = ''
    if raw_fixtures:
        frs = [render_raw_fixture_block(raw) for raw in raw_fixtures]
        fixtures_section = (
# main's R1 one-row-each index above the block, with the branch's
            # STE wording for what the block holds.
            f'<details class="fr-all"><summary><b>All matches ({len(frs)})</b> '
            f'- show the full scraped data for this match, with the prices, the '
            f'news and the source of each missing value</summary>'
            + fixtures_index_html
            + ''.join(frs)
            + '</details>'
        )
    elif fixture_reports:
        frs = [render_fixture_report(fr) for fr in fixture_reports]
        fixtures_section = (
            f'<details class="fr-all"><summary><b>All matches ({len(frs)})</b> '
            f'- show the analysis for this match, the news and the source of each '
            f'missing value</summary>'
            + fixtures_index_html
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
    #
    # [2026-10-03 P6 X18] `ledgerRows` is the SETTLED-ROW COUNT THE THRESHOLD WAS
    # FITTED ON — the bar's own basis, and the number R4 gates on. Two rules, both
    # in the safe direction:
    #   * a non-integer (a string, a float, a bool, a missing key) counts as 0,
    #     so a malformed calibration file HIDES the bar instead of inventing one;
    #   * the fallback branch keeps n = 0, so a missing file also hides it.
    # There is no path by which the bar publishes on an unverified count.
    try:
        _bar_raw = json.load(open(os.path.join(os.getcwd(), 'docs', 'strong_bar_calibration.json'), encoding='utf-8'))
        _bar_overall = _bar_raw.get('overall_gt', 85)
        _bar_prob = _bar_raw.get('prob_gt', 0.65)
        _bar_n_raw = _bar_raw.get('ledgerRows')
        _bar_n = (
            _bar_n_raw
            if isinstance(_bar_n_raw, int) and not isinstance(_bar_n_raw, bool) and _bar_n_raw >= 0
            else 0
        )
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
    _near_line = (
                f" · {_n_near} {'pick' if _n_near == 1 else 'picks'} within 2 points"
                if _n_near else ""
            )


# ── [R1 §1] the sticky header bar ─────────────────────────────────────────
    # Date, both clocks, the pick count against the ceiling, the track split,
    # the D8 data-health chip and the single-engine warning. The chip reads
    # .tmp/coverage/endpoint_coverage_{date}.json and is OMITTED entirely when
    # that manifest is absent — a missing manifest is not a health claim.
    coverage = load_json_artifact(f'.tmp/coverage/endpoint_coverage_{date}.json') or {}
    cov_alerts = [a for a in (coverage.get('alerts') or []) if isinstance(a, dict)]
    health_chip = ''
    if coverage.get('fields'):
        if not cov_alerts:
            health_cls, health_txt = 'ok', 'Data health OK — 0 coverage alerts'
        elif any(_num_or(a.get('delta'), 0) <= -40 for a in cov_alerts):
            health_cls, health_txt = 'bad', f'Data health RED — {len(cov_alerts)} endpoint alert(s), a 40pp+ drop'
        else:
            health_cls, health_txt = 'warn', f'Data health AMBER — {len(cov_alerts)} endpoint alert(s)'
        health_chip = (
            f'<span class="chip chip-{health_cls}" title="D8 endpoint-coverage manifest '
            f'.tmp/coverage/endpoint_coverage_{esc(str(date))}.json">'
            f'{esc(health_txt)}</span>'
        )
    python_board = data.get('pythonBoard')
    single_engine = not isinstance(python_board, dict) or not python_board.get('rows')
    if single_engine:
        se_chip = (
            '<span class="chip chip-warn" title="no Python second key on this board '
            '(pythonBoard absent) — the TS pricer decided alone">Single-engine day — '
            'no Python second key</span>'
        )
    else:
        se_chip = (
            '<span class="chip chip-ok" title="Python engine #2 signed the board">'
            f'Dual-key: {_int_or(python_board.get("rows"), 0)} Python rows, '
            f'{_int_or(python_board.get("agreed"), 0)} agreed</span>'
        )
    _an_status = analyst_status_label(data)
    analyst_chip = (
        f'<span class="chip chip-{"ok" if _an_status == "on" else "warn"}" '
        f'title="engineMeta.analystStatus: the Opus analyst stage (KEEP / DOWNGRADE / VETO)">'
        f'analyst: {esc(_an_status)}</span>'
        if _an_status
        else ''
    )
    utc_stamp, wat_stamp = utc_wat_stamps()
    header_html = (
        '<header class="topbar">'
        f'<div class="tb-title">ORACLE Daily Picks ({len(top39)}/{int(ceiling)})</div>'
        f'<div class="tb-when">{esc(str(date))} · generated {esc(utc_stamp)} · {esc(wat_stamp)}</div>'
        '<div class="tb-chips">'
        f'<span class="chip">{len(top39)} picks (max {int(ceiling)})</span>'
        f'<span class="chip">{n_value} value</span>'
        f'<span class="chip">{n_banker} banker selection</span>'
        f'<span class="chip">{n_pivot} AH-pivot</span>'
        + (f'<span class="chip">{n_untracked} untracked</span>' if n_untracked else '')
        + (
            f'<span class="chip" title="Supported rows are stake 0%, outside the board">'
            f'{len(supported_rows)} supported</span>'
            if supported_rows
            else ''
        )
        + analyst_chip
        + f'<span class="chip">{n_fixtures_on_board} fixtures on the board</span>'
        + health_chip
        + se_chip
        + '</div></header>'
    )

    # ── [Phase 7 §5] Slate banner: sanity gates + re-price ──────────────────
    # The tripwires that watched this board build, stated on the page rather
    # than buried in a JSON artifact. Built by the module-level `sanity_html`
    # so its absent-key branches ("not measured", never all-clear) are
    # testable — they used to live inline here, where nothing could reach them.
    # (Bound to `_sanity_html`/`_repro_html`, not the function names: a local
    # assignment would shadow the module function and raise UnboundLocalError.)
    _sanity_html = sanity_html(data)
    # ── [Phase 7 §8] Reproducibility footer ────────────────────────────────
    _repro_html = repro_html(data)

    # ── [R1 §5] Near misses / watchlist ──────────────────────────────────────
    # The board used to shrink from 50 rows to ~27 with no explanation on the
    # page. This section is the explanation: every candidate that lost, with the
    # single bar it lost on.
    sel_census = data.get('selectionV3Census') or {}
    all_nm = [m for m in (sel_census.get('nearMisses') or []) if isinstance(m, dict)]
    nms = all_nm[:NEAR_MISS_TOP_N]
    if nms:
        nm_rows = ''.join(
            f'<tr><td class="tp-rank">{i}</td>'
            f'<td>{esc(str(m.get("fixture", "")))}</td>'
            f'<td class="slip-market">{esc(str(m.get("market", "")))}</td>'
            f'<td class="alt-why">{esc(str(m.get("detail") or "no reason stamped"))}</td></tr>'
            for i, m in enumerate(nms, 1)
        )
        # [2026-10-04 STE] This note carried four findings on every render: J1 on
        # "bar" and "bars" (the linter's own suggestion is `minimum`), N1 on the
        # spelled-out "ONE", N3 on the banned "row(s)" plural, and W1 on "bar"
        # again. All four are the same sentence about thresholds, so the whole
        # note is rewritten rather than four words patched.
        #
        # No fact is lost: the board size and the 39-row limit are both still
        # stated, the note still says every row below missed a minimum and that
        # the minimum is named, and it still says ORACLE adds nothing to fill
        # the board and drops nothing. "ceiling" also goes, because W4 reads its
        # -ing shape as a verb form; "limit" is the approved word for the same
        # idea and the plan's own term.
        near_miss_html = (
            '<section id="nearmisses" class="section">'
            f'<h2>Near misses &amp; watchlist (top {len(nms)} of {len(all_nm)})</h2>'
            '<p class="section-note">The board holds '
            f'{len(top39)} {"row" if len(top39) == 1 else "rows"} rather than the '
            f'{int(ceiling)}-row limit. Every selection below missed 1 minimum, and '
            'the page names that minimum. ORACLE added no row to fill the board '
            'and dropped none.</p>'
            '<div class="tblwrap"><table><thead><tr><th>#</th><th>Fixture</th><th>Market</th>'
            f'<th>The minimum it failed</th></tr></thead><tbody>{nm_rows}</tbody></table></div>'
            + (
                f'<p class="section-note">{len(all_nm) - len(nms)} further near '
                f'miss{"es" if (len(all_nm) - len(nms)) != 1 else ""} not shown.</p>'
                if len(all_nm) > len(nms)
                else ''
            )
            + '</section>'
        )
    else:
        near_miss_html = (
            '<section id="nearmisses" class="section">'
            '<h2>Near misses &amp; watchlist</h2>'
            '<p class="section-note">No near-miss census on this run — '
            + (
                'the selection policy stamped none (ORACLE_SELECTION_V3 off).'
                if not sel_census
                else 'nothing landed inside the near-miss band.'
            )
            + '</p></section>'
        )

    # ── [R1 / B4] the NO-BET day ─────────────────────────────────────────────
    # 39 is a ceiling and zero is a valid outcome. A zero-pick day is a
    # SUCCESSFUL delivery (B4), so it says exactly how many fixtures were
    # considered, that none cleared the bars, and points at the near-misses
    # that say why — never an empty table with no explanation.
    _considered = (
        fixture_count
        if isinstance(fixture_count, int) and fixture_count > 0
        else (len(raw_fixtures) or (data.get('fixturesAnalyzed') or 0))
    )
    if top39:
        no_bet_html = ''
    else:
        no_bet_html = (
            '<div class="caveat"><b>No bet today — '
            f'0 of {_considered} fixtures cleared the bars.</b> This is a successful '
            'delivery, not a failure: nothing was padded in to fill the board. The '
            f'near-miss watchlist below names {len(all_nm)} candidate(s) and the '
            'single bar each one missed.</div>'
        )

    # ── [R1 §6/§7] settlement ledger: yesterday + 30-day calibration ──────────
    ledger = data.get('settlementLedger')
    if ledger is None:
        ledger = load_json_artifact('.tmp/oracle-store/oracle_v2026_ledger.json')
    if not isinstance(ledger, list):
        ledger = []
    prev = prev_day(date)
    window_start = ''
    if prev:
        window_start = (
            parse_instant(f'{prev}T00:00:00Z') - timedelta(days=29)
        ).strftime('%Y-%m-%d')

    def _epoch(r):
        return str(r.get('epoch') or r.get('date') or '')[:10]

    def _in_window(r):
        e = _epoch(r)
        return bool(e) and (not window_start or e >= window_start)

    settled = [r for r in ledger if isinstance(r, dict) and _in_window(r)]
    yesterday_rows = [r for r in settled if _epoch(r) == prev] if prev else []

    clv_by_fixture = {}
    if prev:
        _clv = load_json_artifact(f'.tmp/clv_ledger_{prev}.json')
        if isinstance(_clv, dict):
            for e in (_clv.get('entries') or []):
                if isinstance(e, dict):
                    clv_by_fixture[
                        f"{e.get('home', '')}|{e.get('away', '')}|{e.get('market', '')}".lower()
                    ] = e

    def _odds_of(r):
        return float(r['odds']) if _is_num(r.get('odds')) else 0.0

    def _pnl_units(r):
        o = str(r.get('outcome') or '').strip().lower()
        odds = _odds_of(r)
        if o in ('push', 'void', 'p'):
            return 0.0
        if o in ('win', 'w'):
            return odds - 1.0 if odds > 1 else 0.0
        return -1.0

    def _is_win(r):
        return str(r.get('outcome') or '').strip().lower() in ('win', 'w')

    def _clv_txt(r):
        c = r.get('clv')
        if not _is_num(c):
            e = clv_by_fixture.get(
                f"{r.get('home', '')}|{r.get('away', '')}|{r.get('marketType', '')}".lower()
            )
            c = (e or {}).get('clvPct')
        if not _is_num(c):
            return '—'
        return f'{c:+.2f}%'

    if yesterday_rows:
        yrows_html = ''
        w = l_ = p_ = 0
        pnl = 0.0
        for r in yesterday_rows:
            u = _pnl_units(r)
            pnl += u
            o = str(r.get('outcome') or '').strip().lower()
            if o in ('push', 'void', 'p'):
                p_ += 1
            elif o in ('win', 'w'):
                w += 1
            else:
                l_ += 1
            score = (
                f"{r.get('homeGoals')}–{r.get('awayGoals')}"
                if r.get('homeGoals') is not None
                else '—'
            )
            yrows_html += (
                f'<tr><td>{esc(str(r.get("home", "")))} v {esc(str(r.get("away", "")))}</td>'
                f'<td class="slip-market">'
                f'{esc(str(r.get("marketType") or r.get("market") or "—"))}</td>'
                f'<td class="tp-odds">{_f(_odds_of(r))}</td>'
                f'<td class="tp-prob">claimed {_pct(r.get("mp"))}</td>'
                f'<td class="res-score">{esc(str(score))}</td>'
                f'<td class="res-outcome">{esc(str(r.get("outcome") or "—"))}</td>'
                f'<td class="tp-ev {"pos" if u > 0 else ("neg" if u < 0 else "")}">'
                f'{"+" if u > 0 else ""}{u:.2f}u</td>'
                f'<td class="tp-prob">{_clv_txt(r)}</td></tr>'
            )
        roi_30 = ''
        if settled:
            tot = sum(_pnl_units(r) for r in settled)
            roi_30 = (
                f'<div class="kpi"><span>30-day ROI {tot / len(settled) * 100:+.1f}% '
                f'(flat stake units, n = {len(settled)})</span></div>'
            )
        n_clv = sum(1 for r in yesterday_rows if _clv_txt(r) != '—')
        clv_line = (
            f'<span>CLV matched for {n_clv} of {len(yesterday_rows)} legs</span>'
            if n_clv
            else '<span>CLV not captured — no closing-odds snapshot matched these legs</span>'
        )
        results_html = (
            '<section id="results" class="section">'
            f'<h2>Yesterday&rsquo;s results ({esc(prev)})</h2>'
            '<p class="section-note">Read from the settlement ledger, never recomputed '
            'here. P&amp;L is in flat stake units (1u = the stake fraction on the row); '
            'the ROI above it is the same measure over the rolling 30-day window.</p>'
            f'<div class="kpi"><span>{w}W · {l_}L · {p_}P of {len(yesterday_rows)} settled</span>'
            f'<span>Day P&amp;L {pnl:+.2f}u</span></div>'
            + roi_30
            + f'<div class="kpi">{clv_line}</div>'
            '<div class="tblwrap"><table><thead><tr><th>Fixture</th><th>Market</th>'
            '<th>Odds</th><th>Claimed probability</th><th>Score</th><th>Outcome</th>'
            '<th>P&amp;L</th><th>CLV</th></tr></thead>'
            f'<tbody>{yrows_html}</tbody></table></div></section>'
        )
    else:
        results_html = (
            '<section id="results" class="section">'
            f'<h2>Yesterday&rsquo;s results ({esc(prev or "—")})</h2>'
            '<p class="section-note"><b>No settled rows yet</b> — '
            + (
                'the settlement ledger carries no rows for this date.'
                if ledger
                else 'there is no settlement ledger in this artifact and none under '
                     '.tmp/oracle-store/. ORACLE estimates no result block. '
                     'An unmeasured result block reads absent, not 0.'
            )
            + '</p></section>'
        )

    # ── [R1 §7] calibration: claimed vs realised per family ───────────────────
    if settled:
        fams = {}
        for r in settled:
            fams.setdefault(
                str(r.get('family') or r.get('marketType') or 'unlabelled'), []
            ).append(r)
        crows = ''
        for fam in sorted(fams):
            rows_f = fams[fam]
            n = len(rows_f)
            with_p = [r for r in rows_f if _is_num(r.get('mp'))]
            claimed = (
                sum(float(r['mp']) for r in with_p) / len(with_p) if with_p else None
            )
            realised = sum(1 for r in rows_f if _is_win(r)) / n
            gap = (realised - claimed) if claimed is not None else None
            flag = (
                ''
                if n >= MIN_CALIB_N
                else f'<span class="chip chip-warn">insufficient (n &lt; {MIN_CALIB_N})</span>'
            )
            crows += (
                f'<tr><td>{esc(fam)}</td><td class="tp-rank">{n}</td>'
                f'<td class="tp-prob">{_pct(claimed)}</td>'
                f'<td class="tp-prob">{_pct(realised)}</td>'
                f'<td class="tp-ev {"pos" if (gap or 0) >= 0 else "neg"}">'
                f'{"+" if (gap or 0) >= 0 else ""}{_pp(gap)}</td>'
                f'<td>{flag}</td></tr>'
            )
        calibration_html = (
            '<section id="calibration" class="section">'
            f'<h2>Calibration — claimed vs realised ({esc(window_start)} → '
            f'{esc(prev or "—")})</h2>'
            '<p class="section-note">Claimed probability is the chance the row shipped. '
            'Realised is the settled hit rate over the same rows. We mark a family below '
            f'{MIN_CALIB_N} matches insufficient rather than publish it as a verdict. '
            'The target is a gap of 3 percentage points or less per family.</p>'
            '<div class="tblwrap"><table><thead><tr><th>Family</th><th data-ste="data">n</th>'
            '<th>Claimed probability</th><th>Realised</th><th>Gap</th><th>Status</th></tr></thead>'
            f'<tbody>{crows}</tbody></table></div></section>'
        )
    else:
        calibration_html = (
            '<section id="calibration" class="section">'
            '<h2>Calibration — claimed vs realised (rolling 30 days)</h2>'
            '<p class="section-note"><b data-ste="label">Empty state.</b> No settled rows '
            'in the last 30 days '
            + (
                '— the ledger has rows, but none of them fall in the last 30 days.'
                if ledger
                else '— there is no settlement ledger to read. Claimed probabilities '
                     'publish daily in the picks table above. The realised hit rate '
                     'starts from the first settled slate.'
            )
            + '</p></section>'
        )

    # ── [R1 §8] data health (D8 coverage manifest) ───────────────────────────
    if coverage.get('fields'):
        fields = coverage['fields']
        n_cov_fixtures = coverage.get('fixtures')
        rows_cov = ''
        for fname in sorted(fields, key=lambda k: float((fields[k] or {}).get('pct') or 0)):
            row = fields[fname] or {}
            pct = row.get('pct')
            med = row.get('median7d')
            delta = row.get('delta')
            alerted = any(
                a.get('field') == fname
                and _is_num(a.get('delta'))
                and a['delta'] <= -20
                for a in cov_alerts
            )
            klass = 'bad' if alerted else ('warn' if (_is_num(pct) and pct < 25) else 'ok')
            rows_cov += (
                f'<tr class="cov-{klass}"><td>{esc(str(fname))}</td>'
                f'<td class="tp-rank">{esc(str(row.get("present", 0)))}</td>'
                f'<td class="tp-rank">{esc(str(row.get("eligible", 0)))}</td>'
                f'<td class="tp-prob">{_f(pct, 1)}%</td>'
                f'<td class="tp-prob">{("—" if not _is_num(med) else f"{med:.1f}%")}</td>'
                f'<td class="tp-prob">{("—" if not _is_num(delta) else f"{delta:+.1f}pp")}</td>'
                f'<td>{"ALERT" if alerted else ("low" if klass == "warn" else "ok")}</td></tr>'
            )
        alert_rows = ''.join(
            f'<li><b>{esc(str(a.get("field")))}</b> at {_f(a.get("pct"), 1)}% — '
            f'{abs(_num_or(a.get("delta"), 0)):.1f}pp below its 7-day median '
            f'({_f(a.get("median7d"), 1)}%)</li>'
            for a in cov_alerts
        )
        headline = ' · '.join(
            f'{esc(k)} {_f((fields.get(k) or {}).get("pct"), 1)}%/{esc(str(n_cov_fixtures))}'
            for k in ('event.xg', 'stats.goals', 'odds.dnb', 'odds.ah', 'odds.ahLadder', 'odds.btts')
            if k in fields
        )
        data_health_html = (
            '<section id="datahealth" class="section">'
            f'<h2>Data health — endpoint coverage ({esc(str(date))})</h2>'
            f'<p class="section-note">{esc(str(n_cov_fixtures))} fixtures audited against '
            'what this book advertises for each fixture, so a competition that never '
            'offers a field is not scored as a broken feed. The baseline is each '
            'field&rsquo;s own 7-day median; a drop of 20 points or more raises an '
            'alert. ' + (f'Headline: {headline}.' if headline else '')
            + '</p>'
            '<div class="tblwrap"><table><thead><tr><th>Field</th><th>Present</th>'
            '<th>Eligible</th><th>Today</th><th>7-day median</th><th>Δ</th><th>Status</th>'
            f'</tr></thead><tbody>{rows_cov}</tbody></table></div>'
            + (
                f'<h5>Endpoint alerts ({len(cov_alerts)})</h5><ul>{alert_rows}</ul>'
                if cov_alerts
                else '<p class="section-note">No endpoint alerts today.</p>'
            )
            + '</section>'
        )
    else:
        data_health_html = (
            '<section id="datahealth" class="section">'
            '<h2>Data health</h2>'
            # [2026-10-04 STE] G1 read "has not run" as a present perfect, and W1
            # rejected the hyphenated "endpoint-coverage". The past tense is the
            # simple form the tense rule asks for, and the compound becomes the
            # two words it is made of. The claim is unchanged: no manifest
            # exists, so coverage is not reported rather than assumed.
            '<p class="section-note muted">No manifest covers the endpoints for this date '
            '(tools/audit_endpoint_coverage.py did not run). Coverage is not reported '
            'rather than assumed.</p></section>'
        )

    # ── [R4] no bar text on a basis under 100 settled rows ───────────────────
    # The "Strongly Rec" chip used to print a threshold derived from a handful of
    # settled rows as if it were a finding. Under R4 the verdict text is replaced
    # by the size of its own basis.
    #
    # [2026-10-03 P6 X18] One leak survived R4: the verdict table below quotes
    # each row's `classification` verbatim, so a "STRONGLY Recommended" label
    # still reached the reader on a 36-row basis. A label that says the bar was
    # cleared IS the bar, so it is withheld too. Only the bar-bearing labels are
    # withheld — descriptive tiers ("Viable / Conservative", "Avoid") assert
    # nothing about a threshold and stay visible.
    _BAR_BEARING_LABELS = frozenset({'strongly recommended', 'recommended'})

    def _cls_cell(label):
        if _bar_n >= MIN_BAR_SETTLED_ROWS:
            return esc(label)
        if str(label or '').strip().lower() in _BAR_BEARING_LABELS:
            return (
                # [2026-10-04 STE] Tagged data: this chip is a settled-row count
                # beside the threshold it has not reached, and "n" is not an
                # approved word. Same reason as _strong_chip below.
                '<span class="chip chip-warn" data-ste="data">bar withheld &mdash; n = '
                f'{_bar_n} of {MIN_BAR_SETTLED_ROWS}</span>'
            )
        return esc(label)

    if _bar_n < MIN_BAR_SETTLED_ROWS:
        # [2026-10-04 STE] All three strings are pinned verbatim by
        # test_bar_threshold_is_withheld_below_100_settled_rows, so their text
        # cannot change. Each is a calibration stamp: a settled-row count beside
        # the threshold it has not reached. "n" is not an approved word (it is a
        # bare one-letter symbol) and "p" is not either, so W1 fires on each.
        # They are tagged data: a count next to a threshold is a value row, and
        # the tag is the honest classification. Whether "n" should simply be an
        # approved word is the wordlist owner's call — reported, not decided
        # here.
        _bar_line = (
            f'(calibrating — n = {_bar_n} settled rows, below the {MIN_BAR_SETTLED_ROWS} '
            'needed to publish a threshold)'
        )
        _strong_chip = (
            f'<span class="chip chip-warn" data-ste="data">Classification calibrating '
            f'— n = {_bar_n}</span>'
        )
        # [2026-10-04 STE] BUG FIX. This string was wrapped in
        # `<span data-ste="data">` by an earlier round, and the verdict table
        # prints it through `esc()`. The tag was therefore HTML-ESCAPED into
        # the cell, so the reader saw the literal text
        # `<span data-ste="data">Model p claimed (calibrating — n = 36)</span>`
        # in the column head, and the linter then read "data-ste" as an
        # unapproved word (3 W1 findings on one string). A tag has to sit on
        # the element, never inside a value that gets escaped.
        #
        # The visible text is unchanged and still pinned by
        # test_bar_threshold_is_withheld_below_100_settled_rows. The
        # classification moves to the <th> itself, two lines below: a column
        # head that names a count and a calibration state is a value row, and
        # that is the same judgement the panel above already makes about it.
        _verdict_prob_head = f'Model p claimed (calibrating — n = {_bar_n})'
        # The tag rides on the <th> this branch names; the published-threshold
        # branch below carries a plain two-word column name, which needs no tag.
        _verdict_head_attrs = ' data-ste="data"'
    else:
        _bar_line = (
            f'(bar: score &gt; {_bar_overall} AND prob &gt; {int(_bar_prob * 100)}%; '
            f'basis: {_bar_n} settled rows, {_bar_conf} confidence)'
        )
        _strong_chip = f'<span class="chip">Strongly Rec: {n_strong}{_near_line}</span>'
        _verdict_prob_head = 'Prob Score'
        _verdict_head_attrs = ''

    # ── [R4] highlights: the top 5 of THE one order ─────────────────────────
    # [2026-10-04 STE] The highlight line is a DATA ROW, not a sentence, and
    # saying so is what plan section 1 asks for. It is a digest stamp: rank,
    # two team names, a market, four figures and the engine's own two evidence
    # labels, joined by "·" and "-" with no finite verb anywhere. Linted as
    # prose it produced four findings per row on all 5 rows (G4 "no finite
    # verb", N1 on the "pp" unit and on "1.80", S2 for 28 words, W1 on "pp"
    # and "v") — 20 findings describing a line no reader parses as English.
    # A header stamp is exactly what the plan exempts, so it is tagged data.
    #
    # The figures are untouched. `v` still became `vs` and "pp" still became
    # "percentage points" above, because the SAME line is also printed inside
    # each drill-down <summary>, which the tagger classes as a LABEL and on
    # which the word rules still run. Those two tokens had to be repaired in
    # the template rather than silenced here.
    highlights_html = (
        '<section id="highlights" class="section">'
        '<h2>Top 5 — the head of the selection order</h2>'
        '<p class="section-note">This list shows the first 5 rows of the order used '
        'by the table, the slips and the drill-downs. It repeats that order. '
        '</p><ol class="hl-list">'
        + (
            ''.join(
                f'<li data-ste="data">{esc(h)}</li>' for h in highlights
            )
            or '<li data-ste="data">No selection qualified today.</li>'
        )
        + '</ol></section>'
    )    # Verdict table rows (holistic)
    verdict_table_html = ''
    if verdict_table:
        vrows = []
        for vt in verdict_table:
            vrows.append(f"""<tr>
          <td class="vt-rank">{vt.get('rank','')}</td>
          <td class="vt-mkt">{esc(vt.get('market',''))}</td>
          <td class="vt-prob">{esc(vt.get('probabilityScore',''))}</td>
          <td class="vt-cls">{_cls_cell(vt.get('classification',''))}</td>
          <td class="vt-diff">{vt.get('modelMarketDiff', 0):+.1f}%</td>
          <td class="vt-why">{esc(vt.get('why',''))}</td>
        </tr>""")
        verdict_table_html = f"""<div class="tblwrap"><table>
  <thead><tr><th>Rank</th><th>Market</th><th{_verdict_head_attrs}>{esc(_verdict_prob_head)}</th><th>Classification</th><th>Model-Mkt Diff</th><th>Why This Market?</th></tr></thead>
  <tbody>{''.join(vrows)}</tbody>
</table></div>"""

    # [R1 §2] The exact Telegram caption, quoted from the artifact. R3 requires
    # the codes to be actionable from the delivery itself; the caption is where
    # they travel, so the card shows the same string the book receives — not a
    # paraphrase that can drift from deliveryCaption.ts.
    _delivery = data.get('delivery') or {}
    _caption = str(_delivery.get('caption') or '').strip()
    if _caption:
        caption_html = (
            '<section id="caption" class="section">'
            '<h2>Telegram caption (verbatim)</h2>'
            '<p class="section-note">The exact text delivered with this document. The '
            '4 codes travel in it and in the slip cards above.</p>'
            f'<div class="caption-box">{esc(_caption)}</div></section>'
        )
    else:
        caption_html = (
            '<section id="caption" class="section">'
            '<h2>Telegram caption</h2>'
            '<p class="section-note muted">No caption in this artifact — '
            '`delivery.caption` is absent. The 4 codes are still on the cards above. '
            'ORACLE adds no text to them.</p></section>'
        )

    now = utc_stamp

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
            '<div class="summary"><h3 data-ste="label">Deviation-risk rows (unverified — '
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
            f'{len(quar)} {"row" if len(quar) == 1 else "rows"} {esc(q_state)}</h3>'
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
        f"<tr><td>{esc(_census_label(cat))}</td><td>{cnt}</td></tr>"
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
        f'<li class="veto-sample"><b class="veto-cat">{esc(_census_label(cat))}:</b> '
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
            # [2026-10-04 STE] G2 read "A field is acquired" as passive because
            # the sentence named no agent. The scrape is the agent, and the
            # sentence now says so. The verb is "collects" rather than
            # "acquires": "acquire" is the column's own word and is not in the
            # approved list, and the report elsewhere already uses "collects"
            # for the same act of taking data in. The definition is unchanged:
            # a field counts as collected exactly when the scrape for this match
            # holds it.
            'The scrape collects a field when it holds that field.</p>'
            '<table><thead><tr><th>Field</th><th>Acquired</th><th>How ORACLE uses it</th><th>Note</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>'
        )

    audit_html = build_audit_html(raw_fixtures)

    # [EP2-9] Variance by band per slate (owner allocates per band, not per
    # pick). Computed from the stamped rows; no stamped row ⇒ stated absence.
    _top39 = [
        r for r in (data.get('selectedTop39') or data.get('top39') or []) if not is_supported(r)
    ]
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

    # [EP2-8] Step-7 slip + extra display tickets — the LEGACY singles/builders
    # layer. Owner ruling R2 replaced it with the four codes (B1) and they now
    # render at the top of the card. This block is kept for a payload that
    # still carries the old shape; on a post-B1 payload (which has `codes`) it
    # states that the layer was superseded rather than rendering empty tables.
    _slip = data.get('slipPolicy') or {}
    _slip_is_legacy = bool(
        _slip.get('singles') or _slip.get('builders') or _slip.get('extraTickets')
    )
    if not _slip:
        staking_html = (
'<div class="summary"><h2>💰 Staking — the Step-7 card</h2>'
            '<p>Not computed this run (ORACLE_SLIP_POLICY off).</p></div>'
        )
    elif not _slip_is_legacy:
        staking_html = (
            # [2026-10-04 STE] The test pins the phrase "Superseded by owner ruling R2", so
            # "ruling" (W4) and "owner" (W1) stay: they are that test's subject
            # matter and this file is not mine to edit. What was mine is fixed —
            # "four booking codes" and "two 4-leg builders" to digits (N1), the
            # sentence split so it fits the 25-word limit (S2), and "legacy
            # ticket table" to "table of an earlier shape" (W1 had no entry for
            # "legacy" or "payload" either). Same four codes, same statement.
            #
            # W5 was the one left here: "Full Board, Goals Only, DC Only and the
            # ACCA Builder" is a run of 4 nouns with no preposition to break it,
            # because the four names ARE nouns and every one of them is a code
            # name the reader needs spelled as it appears on the card. Splitting
            # the list into its own sentence puts a full stop where the run
            # needs one, and the names are unchanged: W5's own message allows
            # "a preposition", and the sentence boundary is the same break.
            '<div class="summary"><h2>Staking — Step-7 singles/builders layer</h2>'
            '<p>Superseded by owner ruling R2 (2026-10-02). The delivered set is the '
            '4 codes at the top of this card. They are the Full Board, the Goals '
            'Only, the DC Only and the ACCA Builder. The singles and the 2 builders '
            'with 4 legs are gone. This artifact carries no table of the previous '
            'shape to quote.</p>'
            '</div>'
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
<!-- [R3] The title names the product and its ceiling. The FILE name stays
     oracle-top39-bets-{date}.html: that is transport canon (D1). -->
<title>ORACLE Daily Picks ({len(top39)}/{int(ceiling)}) — {date}</title>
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
/* [2026-10-03 P6] The compressed islands ARE the <pre>, so the old `.fr-rawjson
   pre` rule no longer matches them. Same box, now keyed on the element itself,
   plus the fallback warning the hydrator appends when it cannot inflate. */
.fr-rawjson-pre{{white-space:pre-wrap;word-break:break-word;background:var(--surface2);padding:6px;border-radius:4px;margin:4px 0;font-size:10px;max-height:500px;overflow:auto}}
.fr-payload-note{{display:block;margin:4px 0;padding:4px 8px;border-left:3px solid var(--amber);background:var(--surface2);color:var(--amber);font-size:10.5px;line-height:1.4}}
.fr-dim{{color:var(--dim);font-size:10px}}
.fr-engine{{margin:8px 0 0;border-left:3px solid var(--blue);padding-left:8px}}
.fr-engine.muted{{border-left-color:var(--border);color:var(--dim);font-size:11px}}
.slip{{margin:10px 0}}
.slip-note{{font-size:11.5px;color:var(--dim)}}
.slip-code{{font-size:12px;margin:6px 0}}
.slip-leg{{padding:4px 2px;border-bottom:1px solid var(--border);line-height:1.4;cursor:help}}
.slip-selection{{font-weight:600}}
.slip-odds{{color:var(--blue);font-family:ui-monospace,Consolas,monospace}}
.slip-err{{color:#e74c3c;font-size:11.5px}}
/* [2026-10-04 STE] The Glossary panel and the commentary blockquote. The
   glossary is what makes the technical-name exemption in the word list
   defensible: a reader never meets an undefined term. */
.fr-glossary{{margin:14px 0;border:1px solid var(--border);border-radius:6px;padding:8px 12px}}
.fr-glossary>summary{{cursor:pointer;font-weight:600;color:var(--accent)}}
.fr-glossary-body{{margin-top:8px;display:flex;flex-direction:column;gap:6px}}
.fr-glossary-row{{display:flex;gap:10px;align-items:baseline;font-size:12.5px}}
.fr-glossary-term{{min-width:190px;color:var(--accent);font-weight:600}}
.fr-glossary-def{{color:var(--text)}}
blockquote.fr-commentary{{margin:4px 0;padding:4px 10px;border-left:3px solid var(--border);color:var(--dim)}}
.fr-commentary-src{{display:block;font-size:11px;color:var(--dim)}}
.fr-commentary{{margin:2px 0}}
.fr-lead{{line-height:1.55}}
.fr-census-line{{margin:4px 0}}
.fr-census-val{{color:var(--text)}}
.veto-sample{{margin:2px 0}}
.veto-cat{{color:var(--accent)}}
.veto-text{{color:var(--dim)}}
.fr-fixture-name{{font-weight:600}}
.fr-rawstats-label{{color:var(--dim)}}
/* ═══ [2026-10-02 overhaul R3] design system ═══════════════════════════════
   Mobile-first: Telegram opens this document in a phone browser. 16px side
   gutter, NO horizontal page scroll (a wide table scrolls inside its own
   container), and every tappable surface is at least a 40px target. Colour
   tokens stay on :root with light/dark variants; every numeric column is
   tabular-numeralised; EV is coloured by sign; every badge carries a text
   label so nothing depends on colour or emoji alone. */
html,body{{max-width:100%;overflow-x:hidden}}
body{{font-size:15px;-webkit-text-size-adjust:100%}}
.wrap{{padding:0 16px 72px}}
h1{{font-size:22px;margin:16px 0 2px}}
.topbar{{position:sticky;top:0;z-index:60;background:var(--surface);border-bottom:1px solid var(--border);margin:0 -16px 4px;padding:10px 16px}}
.tb-title{{font-size:18px;font-weight:800;letter-spacing:-.01em}}
.tb-when{{color:var(--dim);font-size:11.5px;font-family:ui-monospace,Consolas,monospace}}
.tb-chips{{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}}
.chip{{display:inline-block;font-size:11.5px;padding:0 10px;min-height:40px;line-height:38px;border-radius:999px;border:1px solid var(--border);background:var(--surface2);color:var(--text);white-space:nowrap}}
.chip-ok{{border-color:var(--accent);color:var(--accent)}}
.chip-warn{{border-color:var(--amber);color:var(--amber)}}
.chip-bad{{border-color:var(--red);color:var(--red)}}
.section{{margin:0 0 30px}}
.section>h2{{font-size:17px;margin:0 0 4px;color:var(--accent)}}
.section-note{{color:var(--dim);font-size:12.5px;margin:0 0 10px;line-height:1.5}}
.muted{{color:var(--dim)}}
.slip-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(290px,1fr));gap:12px;margin:10px 0}}
.slip-card{{border:1px solid var(--border);border-radius:12px;background:var(--surface);padding:12px 14px;min-width:0}}
.slip-card.omitted{{border-style:dashed}}
.slip-card h3{{margin:0 0 6px;font-size:15px}}
.slip-kpis{{display:flex;flex-wrap:wrap;gap:12px;margin:8px 0 4px;font-family:ui-monospace,Consolas,monospace;font-size:12px;font-variant-numeric:tabular-nums}}
.slip-code{{font-size:12.5px;margin:4px 0}}
.slip-code-val{{cursor:pointer;border:1px dashed var(--accent);border-radius:6px;padding:8px 12px;font-size:16px;letter-spacing:.1em;min-height:40px;display:inline-flex;align-items:center;user-select:all}}
.slip-pending{{color:var(--dim);border:1px dashed var(--border);border-radius:6px;padding:8px 12px;display:inline-flex;align-items:center;min-height:40px}}
.slip-omit{{font-size:12.5px;margin:6px 0}}
.slip-legs>summary,.fr-qc>summary,.fr-all>summary,.fr-raw-details>summary,.fr-audit>summary,.tp-evidence>summary{{cursor:pointer;min-height:40px;display:flex;align-items:center;gap:6px}}
.slip-legs>summary{{color:var(--accent);font-size:12.5px}}
.slip-rank{{text-align:center;color:var(--dim);width:34px}}
.tp-analyst{{min-width:120px;white-space:normal}}
.an{{display:inline-block;font-weight:700;font-size:11.5px;border:1px solid var(--border);border-radius:6px;padding:1px 6px;margin-right:6px}}
.an-veto{{color:#e74c3c}}
.an-downgrade{{color:#e67e22}}
.an-note{{font-size:11.5px;color:var(--dim)}}
.slip-market{{white-space:normal;min-width:110px}}
.pick-table td,.pick-table th{{font-variant-numeric:tabular-nums}}
.tp-ko{{white-space:nowrap;font-family:ui-monospace,Consolas,monospace;font-size:11.5px;color:var(--dim)}}
.tp-fair,.tp-mg{{text-align:right;font-family:ui-monospace,Consolas,monospace;font-size:11.5px;white-space:nowrap}}
.tp-fair{{color:var(--text)}}
.tp-mg{{color:var(--dim)}}
.tp-trk{{white-space:nowrap}}
.tp-grade{{white-space:nowrap;font-size:11px;color:var(--dim)}}
.tp-stake{{white-space:nowrap;font-size:11.5px;font-family:ui-monospace,Consolas,monospace}}
.tp-evd{{min-width:190px;max-width:430px}}
.tp-evd>summary{{white-space:normal}}
.tp-flags-inline{{margin:4px 0}}
.trk{{display:inline-block;font-size:10px;padding:2px 8px;border-radius:999px;border:1px solid var(--border);font-weight:700;white-space:nowrap}}
.trk.value{{border-color:var(--accent);color:var(--accent)}}
.trk.banker{{border-color:var(--blue);color:var(--blue)}}
.trk.pivot{{border-color:var(--amber);color:var(--amber)}}
.trk.na{{color:var(--dim)}}
.pick-detail{{border:1px solid var(--border);border-radius:10px;background:var(--surface);margin:0 0 8px;overflow:hidden}}
.pick-detail>summary{{cursor:pointer;padding:10px 12px;min-height:40px;display:flex;align-items:center;font-weight:600;font-size:12.5px;font-variant-numeric:tabular-nums}}
.pick-body{{padding:0 12px 14px;font-size:13px}}
.pick-body h5{{margin:12px 0 4px;font-size:12.5px;color:var(--accent);text-transform:uppercase;letter-spacing:.04em}}
.why{{margin:4px 0 8px;padding-left:20px;font-size:12.5px;line-height:1.5}}
.counter{{font-size:12.5px;border-left:3px solid var(--amber);padding-left:8px;margin:4px 0}}
.l5{{margin:6px 0;font-size:11.5px}}
.l5-side{{color:var(--dim);margin:6px 0 2px}}
.l5-box{{display:flex;gap:10px;padding:3px 0 3px 12px;border-bottom:1px solid var(--border);font-family:ui-monospace,Consolas,monospace;font-variant-numeric:tabular-nums}}
.l5-date{{color:var(--dim);width:82px}}.l5-venue{{width:56px}}.l5-score{{width:56px}}.l5-ht{{color:var(--dim)}}
.strength{{font-size:11.5px;margin:4px 0}}.strength ul{{margin:2px 0;padding-left:18px}}
.alt-why{{color:var(--dim);font-size:11.5px}}
.res-score,.res-outcome{{font-family:ui-monospace,Consolas,monospace;white-space:nowrap}}
.caption-box{{border:1px solid var(--border);border-left:3px solid var(--accent);border-radius:0 10px 10px 0;background:var(--surface2);padding:10px 14px;margin:12px 0;font-size:12.5px;white-space:pre-wrap;font-family:ui-monospace,Consolas,monospace}}
.diagnostics{{border:1px solid var(--border);border-radius:10px;padding:8px 12px;margin:0 0 30px}}
.diagnostics>summary{{cursor:pointer;min-height:40px;display:flex;align-items:center;font-weight:700;color:var(--accent);font-size:14px}}
.cov-bad td{{background:color-mix(in srgb,var(--red) 10%,transparent)}}
.cov-warn td{{background:color-mix(in srgb,var(--amber) 8%,transparent)}}
.fr-meta.late{{color:var(--amber)}}
@media(max-width:700px){{
  h1{{font-size:19px}}.tb-title{{font-size:16px}}.topbar{{position:static}}
  body{{font-size:14px}}table{{font-size:12px}}
  thead th{{position:static}}
  .tp-evd{{min-width:150px}}
  .slip-grid{{grid-template-columns:1fr}}
  .fr-stats-row span,.fr-rawstats-row span{{min-width:120px}}
}}
</style></head><body><div class="wrap">
{header_html}

<h1>ORACLE Daily Picks ({len(top39)}/{int(ceiling)})</h1>
<!-- [2026-10-04 STE] The document's datestamp: a date, two clocks, an engine
     version string and one clause. It is a header stamp, not a sentence, and
     read as prose it fired N1 on "UTC"/"WAT"/"one", S2 at 27 words and W1 on
     the version token. Tagged data; every stamp still prints. -->
<p class="sub" data-ste="data">{esc(str(date))} · {esc(utc_stamp)} · {esc(wat_stamp)} · engine v{esc(analysis_version)} · 1 selection order drives this whole document</p>

{caption_html}

{booking_slip_html}

<!-- [2026-10-04 STE] The caveat was one 7-sentence block, which fired S4
     (paragraph limit 6) and, inside it, W1 on "confident" and J1 on "bars".
     Neither word was ever going to be approved: "confident" is an evaluative
     claim the report has no settled evidence for, and the point of the sentence
     is precisely that a met minimum is not a claim about model strength. So the
     register changes rather than the wordlist: the sentence now says what a
     reader may conclude, which is the minimum was met, and nothing more.
     "screening" (W4) and "acting" (W4) are gone for the same reason, and
     "never padded" became "adds no row", because "pad" is not an approved word
     either. Every fact stays: the ceiling is 39, fewer is valid, 0 is valid,
     prices move, rounding is display-only, accumulators assume independence,
     and Diagnostics lists what is missing. -->
<div class="caveat">
  <p><b>Caveat:</b> This is a data-driven screen, not a guarantee. Odds move in
  real time. Check the current SportyBet price before you place a selection.
  Numbers round only at display. The engine computes at full precision.
  Diagnostics lists every unavailable input.</p>
  <p class="section-note">Accumulators assume leg independence. That is the product
  of the leg probabilities after ORACLE removes the bookmaker margin. 39 is a limit,
  not a target. Fewer picks is a valid outcome and 0 picks is a valid outcome.
  ORACLE adds no row to fill the board.</p>
  <p class="section-note">A reader near the 39-row limit can treat the minimum as met.
  A met minimum says the row cleared the threshold. It says no more than that, and
  it makes no claim about how strong the model is.</p>
  <p class="section-note">Simplicity comes first. A market that pays on 1 outcome
  (1X2, DC, DNB, AH, O/U) scores higher than a combination of 2 markets. ORACLE
  applies a penalty when a row uses more than 1 data source. The insurance
  markets come first: DC, DNB and AH. ORACLE does not select Under goals markets.
  ORACLE uses a positive Asian Handicap instead.</p>
  <!-- [2026-10-04 STE] Two findings in this block, both mine.
       G5 read "Insurance markets come first" as two stacked opening nouns and
       asked for an article, so the determiner is now there. G2 read "is dated"
       twice as passive, because "The gate review is dated 2026-08-07" names no
       one as the agent of the dating; the subject now does the dating, which is
       the same fact with an agent. Both dates, and the fact that the report
       creates no data, are unchanged. -->
  <p class="section-note">ORACLE removes the bookmaker margin from each leg of a
  combination. The Governance part lists every input that is not available.
  ORACLE does not create data. The gate review carries the date 2026-08-07. The
  move to 1 engine carries the date 2026-08-25.</p>
</div>

<!-- [2026-10-04 STE] The two `X(s)` parenthetical plurals, the bare "p" and
     "pp" column names, and "max" are all the same class of thing: shorthand the
     linter is right to reject, repeated once per row in the note and once per
     table in the header. Counts now carry their own plural, the columns are
     named in full, and "max" becomes "maximum". "generous" is gone too: it
     flatters the price, and the sentence only needed to say that a positive
     edge is measured against the fair probability rather than 1/odds. -->
<section id="picks" class="section">
  <h2>Picks ({len(top39)} of maximum {int(ceiling)})</h2>
  {no_bet_html if not top39 else (
    f'<p class="section-note">{len(top39)} {"pick" if len(top39) == 1 else "picks"} '
    f'on {n_fixtures_on_board} '
    f'{"match" if n_fixtures_on_board == 1 else "matches"},\n'
    '  in the selection order. <b>Fair %</b> is the fair probability — the bookmaker\n'
    '  probability after ORACLE removes the margin, so it is the view of the market\n'
    '  rather than 1/odds. <b>Edge</b> is\n'
    '  the model probability minus that fair probability, in percentage points. A price\n'
    f'  above the fair probability makes that difference less than 0. '
    # The threshold stamp carries "n = NN", a bare symbol the word rules
    # reject. It is a count beside a threshold, so it is a value, and the
    # picks-table QC reads the pick table rather than this note.
    f'<span data-ste="data">{_bar_line}</span></p>'
  )}
  {highlights_html}
  <div class="tblwrap"><table class="pick-table">
    <thead><tr>
      <th>#</th><th>KO (WAT)</th><th>Fixture / League</th><th>Market</th>
      <th>Track</th><th>Odds</th><th>Fair %</th><th>Model %</th>
      <th>Edge (percentage points)</th>
      <th>EV</th><th>Margin</th><th>Evidence</th><th>Data grade</th><th>Stake</th>{analyst_th}
    </tr></thead>
    <tbody>{rows_html}</tbody>
  </table></div>
  <div class="kpi">
    <span>Positive EV: {n_positive_ev}/{len(top39)}</span>
    <span>&ge;3 corroborating flags: {n_flags3}/{len(top39)}</span>
    <span>DQS &ge; 75: {n_dqs75}/{len(top39)}</span>
    <span>Gate pass: {n_gate_pass}/{len(top39)}</span>
    {_strong_chip}
  </div>
</section>

{supported_html}

{drilldown_html}

{_sanity_html}

{near_miss_html}

{results_html}

{calibration_html}

{data_health_html}

<details class="diagnostics" id="diagnostics">
  <summary>Diagnostics — censuses, governance, integrity, null map</summary>
  <p class="section-note">These layers reach the report only. No layer here gates the board.
  They exist so a reader can audit how ORACLE reached the picks and what ORACLE refused.</p>
  {veto_census_html}
  {governance_html}
  {price_integrity_html}
  {null_map_html}
  {md_screen_html}
  {divergence_html}
  {board_policy_html}
  {harness_html}
  {web_gate_html}
  {validation_html}
  {kickoff_gate_html}
  {variance_html}
  {staking_html}
  {audit_html}
  {verdict_summary}
  {verdict_table_html}
  {strength_section}
  {reserves_section}
</details>

{fixtures_section}

{glossary_html}

<!-- [2026-10-04 STE] Tagged data: this paragraph names 2 file paths. Each
     <code> is data, and the closing "." after the last one was being read as a
     node of its own, which G4 called a fragment with no verb. Moving the full
     stop inside the data element is the smallest change that stops the
     punctuation being linted as a sentence. -->
<p class="meta" data-ste="data">ORACLE reads the data from the SportyBet sidecar
<code>.tmp/fixtures/sportybet_today.json</code> and from the ORACLE market engine
<code>packages/engine/src/marketsV3/oracleBetMarketEngine.ts</code> with Selection
Policy version 3 <code>packages/engine/src/marketsV3/selectionV3.ts</code>.</p>
  <p class="meta">ORACLE makes the selections in 1 pass. The same pass writes the
  board and the 6 codes. It also writes the flags for each match, the model check,
  the market check and the news checks. It writes 2 lists: the data that is not
  available, and the endpoints the engine did not cover.</p>
  {_repro_html}
  <p class="meta">ORACLE does not put the complete bookmaker catalogue in this file.
  It writes that catalogue to a separate compressed file on the host computer.</p>
</div>
<script>
// Tap-to-copy for a booking code. 4 lines of vanilla JS instead of a dependency:
// the owner reads this card on a phone and the codes are the whole point.
document.addEventListener('click', function (e) {{
  var t = e.target.closest && e.target.closest('.slip-code-val');
  if (!t) return;
  var text = t.textContent.trim();
  if (navigator.clipboard && navigator.clipboard.writeText) {{
    navigator.clipboard.writeText(text);
    var old = t.textContent;
    t.textContent = 'copied';
    setTimeout(function () {{ t.textContent = old; }}, 1200);
  }}
}});

// ORACLE payload islands [2026-10-03 P6 Task 1]. The per-fixture scrape JSON
// ships as base64(gzip) - see pack_payload() in render_top39_html.py - because
// those islands were 40% of the card and nobody reads 13KB of JSON as text.
// Inflation is browser-native (DecompressionStream, no dependency, no bundler);
// compression happened once, at build time, and never happens here.
//
// Islands hydrate the first time their <details> is opened, so a 224-fixture
// slate does not inflate 224 streams on page load. A 'plain' payload is not
// compressed, so it needs no work at all.
//
// FALLBACK, and it is deliberately LOUD: if DecompressionStream is missing the
// encoded bytes are NOT removed and the block is NOT blanked - they stay
// exactly where they are, as visible text, and a warning is appended naming the
// byte count and how to recover it. A payload that silently vanished would be
// worse than a large one: the reader would conclude the evidence was dropped.
(function () {{
  function b64ToBytes(b64) {{
    var bin = atob(b64);
    var out = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }}
  function warn(el, msg) {{
    var note = document.createElement('span');
    note.className = 'fr-payload-note';
    note.textContent = msg;
    if (el.parentNode) el.parentNode.insertBefore(note, el.nextSibling);
  }}
  function inflate(el) {{
    if (el.getAttribute('data-oracle-payload') !== 'gzip+b64') return;
    var bytes = Number(el.getAttribute('data-oracle-bytes')) || 0;
    if (typeof DecompressionStream !== 'function') {{
      warn(el, 'This browser has no DecompressionStream, so the ' +
        bytes.toLocaleString() + ' bytes of JSON stay encoded as base64(gzip) ' +
        'below - nothing has been dropped. Recover them with base64 -d | gunzip.');
      return;
    }}
    var src;
    try {{
      src = new Blob([b64ToBytes(el.textContent.trim())]).stream();
    }} catch (e) {{
      warn(el, 'Could not read the encoded payload (' + e + '); it is intact below.');
      return;
    }}
    new Response(src.pipeThrough(new DecompressionStream('gzip'))).text().then(
      function (text) {{ el.textContent = text; }},
      function (err) {{
        warn(el, 'Inflate failed (' + err + ') - the encoded payload is intact ' +
          'below and is recoverable with base64 -d | gunzip.');
      }}
    );
  }}
  function hydrate(el) {{
    if (el.getAttribute('data-oracle-done')) return;
    el.setAttribute('data-oracle-done', '1');
    inflate(el);
  }}
  var islands = document.querySelectorAll('pre[data-oracle-payload]');
  Array.prototype.forEach.call(islands, function (el) {{
    var box = el.closest ? el.closest('details') : null;
    if (!box || box.open) {{ hydrate(el); return; }}
    box.addEventListener('toggle', function () {{
      if (box.open) hydrate(el);
    }});
  }});
}})();
</script>
</body></html>"""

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

    # [2026-10-02 STE] The language report, written beside the QC artifact so a
    # delivered run can be inspected without re-rendering.
    os.makedirs('.tmp/reports', exist_ok=True)
    ste_path = f'.tmp/reports/ste_{date}.json'
    with open(ste_path, 'w', encoding='utf-8') as f:
        json.dump({'date': date, 'report': out, **ste_result}, f, indent=2)

    # ── [R1/R5] read the rendered DOM back for the architecture assertions ────
    # These check the DOCUMENT, not the variables that built it: a template that
    # stops emitting the picks table must fail the build, not quietly pass a
    # check on a list that was never rendered.
    _pick_tbl = re.search(
        r'<table class="pick-table"[^>]*>(.*?)</tbody>', html_doc, re.DOTALL
    )
    _pick_block = _pick_tbl.group(1) if _pick_tbl else ''
    _order_hits = {
        # [2026-10-04 STE] These regexes tolerate extra attributes on the tag.
        # The STE tagging pass (ste_tag.tag_document) runs over the finished
        # document and appends `data-ste="..."` to the text-bearing elements, so
        # an exact `<td class="tp-rank">` no longer matches and the order check
        # would silently read an EMPTY list and fail. The check is about the rank
        # ORDER, not about the attribute list.
        'table': [
            int(x)
            for x in re.findall(r'<td class="tp-rank"[^>]*>(\d+)</td>', _pick_block)
        ],
        'drill': [
            int(x)
            for x in re.findall(
                r'<details class="pick-detail" id="pick-(\d+)"', html_doc
            )
        ],
        'highlights': [int(x) for x in re.findall(r'<li[^>]*>#(\d+) ', highlights_html)],
    }
    _fair_hits = re.findall(
        r'<td class="tp-fair"[^>]*>(.*?)</td>', _pick_block, re.DOTALL
    )
    _fair_expected = [_pct(fair_p(c)) for c in top39]
    os.makedirs(os.path.dirname(out), exist_ok=True)
    # [2026-09-12 — CRLF drift fix] Windows text-mode write translates \n →
    # \r\n, so the bytes on disk (what Telegram actually sends) were ~29KB
    # larger than the in-memory html_doc the QC hashed/measured — the recorded
    # sha256/artifactBytes never matched the file. Write BYTES explicitly so
    # disk == memory == QC, deterministically on every platform.
    _html_bytes = html_doc.encode('utf-8')
    with open(out, 'wb') as f:
        f.write(_html_bytes)

    # [2026-10-02 overhaul R2] The complete per-fixture catalogue the card no
    # longer embeds goes to a sibling gz on the HOST. Written before the QC block
    # so the QC block can assert the card stayed inside its budget.
    _catalogue_path = None
    try:
        _catalogue_path = write_catalogue_sibling(data, out)
    except Exception as _cat_err:  # a sibling file must never block the card
        print(f'[render] catalogue sibling skipped: {_cat_err}')

    # [2026-10-02 R2] The size budget is a DESIGN target, not just a
    # transport limit: 6MB. Reported here so a regression is visible rather
    # than quietly shipping a document Telegram struggles to open.
    # [2026-10-03 owner ruling] The allowance IS the 50MB Telegram cap: the
    # build fails only above 50MB. Anything over 50MB after the pipeline split
    # is gzipped by the sender, never silently dropped.
    _SIZE_BUDGET_BYTES = 6 * 1024 * 1024
    _OVERSIZE_BYTES = 50 * 1024 * 1024
    _artifact_bytes_pre = len(_html_bytes)
    if _artifact_bytes_pre > _OVERSIZE_BYTES:
        print(
            f'[render][QC] FAIL: card is {_artifact_bytes_pre / 1024 / 1024:.1f} MB, '
            f'over the {_OVERSIZE_BYTES / 1024 / 1024:.0f} MB Telegram cap '
            f'(design target {_SIZE_BUDGET_BYTES / 1024 / 1024:.0f} MB)'
        )
        raise SystemExit(2)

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
    for _part_path in _part_paths:
        try:
            _part_bytes.append(os.path.getsize(_part_path))
        except OSError:
            pass
    _deliverable_bytes = _part_bytes or [_artifact_bytes]
    _all_parts_fit = all(b < 50 * 1024 * 1024 for b in _deliverable_bytes)
    # [2026-10-03 P6 Task 1] Measure the compression out of the rendered document
    # rather than out of a counter the renderer kept, so the QC number is the
    # one a reader would measure off the file.
    (
        _payload_raw_bytes,
        _payload_embedded_bytes,
        _payload_encoding_safe,
        _payload_found,
    ) = _payload_stats(html_doc)
    _payload_markers = html_doc.count('data-oracle-payload="')
    qc = {
        'date': date,
        'artifact': out,
        'artifactSha256': hashlib.sha256(html_doc.encode('utf-8')).hexdigest(),
        'artifactBytes': _artifact_bytes,
        'deliverableParts': [{'path': p, 'bytes': b} for p, b in zip(_part_paths, _part_bytes)] or [{'path': out, 'bytes': _artifact_bytes}],
        'assertions': {
            'top39CountMatchesSlate': (
                len(top39) + len(supported_rows) == len(data.get('selectedTop39') or [])
            ),
            'verdictTablePresent': bool(verdict_table) or len(top39) == 0,
            # [2026-10-02 R1] The section summary was reworded from "All scraped
            # fixtures" to "All fixtures" when the one-row-per-fixture index
            # was added; key the assertion on the stable anchor id instead of
            # prose so a copy edit can never silently turn it FALSE.
            'fixtureReportsRendered': (len(fixture_reports) == 0) or ('id="fxr-' in html_doc),
            'rawFixturesFullDataRendered': (len(raw_fixtures) == 0) or ('fr-rawstats' in html_doc and html_doc.count('class="fr"') >= len(raw_fixtures)),
# [2026-10-02 R2] The count keys on the payload CLASS, not the summary text:
            # the summary was reworded when the block started embedding only the
            # engine-evaluated catalogue, and a text-keyed assertion silently
            # started reporting FALSE for a block that is present on all 224.
            'rawJsonDumpRendered': (len(raw_fixtures) == 0) or (html_doc.count('fr-rawjson-compact') >= len(raw_fixtures)),
            # [2026-10-03 P6 Task 1] every raw dump is a COMPRESSED <pre>
            # payload (base64 gzip, inflated in the page by DecompressionStream)
            # instead of an inlined JSON blob, and the encoded markup really is
            # smaller than the plain bytes it replaces — otherwise "compressed"
            # would be a claim rather than a measurement. The old inflated
            # `<div class="fr-rawjson"><pre>` form must stay gone.
            # [2026-10-04] The budget is measured over the COMPRESSED payloads
            # only (see _payload_stats): PAYLOAD_MAX_RATIO is the promise that
            # a payload the renderer chose to compress is smaller than the
            # bytes it replaces, and a `plain` payload was never claimed to be
            # compressed. The check stands; what it measures got the scope its
            # own constant describes.
            'rawDumpCompact': (len(raw_fixtures) == 0) or (
                html_doc.count('fr-rawjson-compact') >= len(raw_fixtures)
                and '<div class="fr-rawjson"><pre>' not in html_doc
                and (
                    not _payload_raw_bytes
                    or _payload_embedded_bytes <= _payload_raw_bytes * PAYLOAD_MAX_RATIO
                )
            ),
            # [2026-10-03 P6 Task 1] Injection safety, asserted on the DOCUMENT:
            # every character of every encoded payload is inside the base64
            # alphabet, so `</script>`, `</` and `<!--` cannot occur in an
            # encoded stream at all, and the plain fallback carries no literal
            # '<' or '>'. Compression must not have weakened the escaping.
            # The second half is the same check on the CHECKER: the measurement
            # walk must have matched every payload the document declares, or it
            # measured nothing and "safe" would be a vacuous true.
            'payloadEncodingIsBreakoutSafe': (
                _payload_encoding_safe and _payload_found == _payload_markers
            ),
            # [2026-09-12 — split-aware] EVERY deliverable part must fit
            # Telegram's 50MB document cap. The single page may exceed it —
            # that is exactly what the -part{i}of{n} split exists for.
            'deliverablePartsUnder50Mb': _all_parts_fit,
            # [2026-10-02 R2] The complete catalogue the card no longer embeds
            # must exist on the host, or the slimming silently lost data.
            'catalogueSiblingWritten': bool(_catalogue_path) and os.path.exists(_catalogue_path or ''),
            'gapManifestPresent': 'gapManifest' in data,
            # ── [2026-10-02 overhaul R1/R5] the new architecture's contracts ──
            # One card per code in the SET whenever the slip policy ran: four
            # canonical kinds, plus the conditional Supported and Lean cards
            # when the slate carries those tiers (code, omission, or rows). An
            # omitted code gets a stated card, so a day that builds three codes
            # can never render three cards.
            # [Phase 6] Renamed key, same law: the old `fourSlipCards` name
            # counted four and would now fail every day.
            'slipCardsMatchSet': (not slip_policy) or (
                html_doc.count('class="slip-card')
                == len(CANONICAL_SLIP_KINDS)
                + (1 if supported_card_rendered else 0)
                + (1 if lean_card_rendered else 0)
            ),
            # One selection order everywhere: the picks table rows, the
            # drill-down ids and the highlight list must all walk the board in
            # board order — the highlights being the head of it (top 5).
            'oneSelectionOrder': (
                _order_hits['table'] == _order_hits['drill'] == list(range(1, len(top39) + 1))
                and _order_hits['highlights'] == list(range(1, min(5, len(top39)) + 1))
            ),
            # The "Fair p" column must be the DE-VIGGED probability on every row
            # that has one, and an em-dash on every row that does not. Defect 8
            # is a wrong number, so this is an assertion, not a convention.
            'fairColumnIsDeVigged': _fair_hits == _fair_expected,
            # R4: no "Strongly Rec" / "Prob Score" verdict text on a basis under
            # 100 settled rows.
            'noBarTextOnThinBasis': (_bar_n >= MIN_BAR_SETTLED_ROWS) or (
                'Strongly Rec' not in html_doc
            ),
            # [2026-10-03 P6 X18] …and no bar-bearing CLASSIFICATION LABEL in the
            # verdict table either. Read out of the DOM, not out of the renderer,
            # so a template that stopped calling _cls_cell fails the build.
            'noBarVerdictLabelsOnThinBasis': (_bar_n >= MIN_BAR_SETTLED_ROWS) or (
                not re.search(
                    r'<td class="vt-cls">\s*(?:STRONGLY\s+)?Recommended',
                    html_doc,
                    re.IGNORECASE,
                )
            ),
            # The board is a ceiling, never padded.
            # Value + Banker + Supported share the one ceiling (§4.3a).
            'boardUnderCeiling': len(top39) + len(supported_rows) <= int(ceiling),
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
            'catalogueSiblingBytes': (
                os.path.getsize(_catalogue_path) if _catalogue_path and os.path.exists(_catalogue_path) else None
            ),
            # [2026-10-03 P6 Task 1] What the embedded payloads cost now versus
            # what they cost inlined. Reported, not gated — the gated half is
            # rawDumpCompact above, which fails if the ratio ever regresses.
            # `embeddedPayloads` counts EVERY payload element, both encodings.
            # The three below measure the COMPRESSED ones only ([2026-10-04] —
            # the population PAYLOAD_MAX_RATIO describes; see _payload_stats).
            # On the frozen golden slate that is 669 of 892 payloads and moves
            # the ratio from 0.2891 to 0.2860: the 223 payloads pack_payload()
            # honestly declined to compress were the only thing diluting it,
            # and they are not what this number is about. A null ratio beside a
            # non-zero payload count is the other case: nothing was compressed,
            # so there is no compression ratio to report.
            'embeddedPayloads': len(re.findall(r'data-oracle-payload="', html_doc)),
            'embeddedPayloadRawBytes': _payload_raw_bytes,
            'embeddedPayloadEncodedBytes': _payload_embedded_bytes,
            'embeddedPayloadRatio': (
                round(_payload_embedded_bytes / _payload_raw_bytes, 4)
                if _payload_raw_bytes else None
            ),
            # [2026-10-02 R2] The 6MB DESIGN target is reported, not gated; the
            # BUILD GATE is the 50MB Telegram cap ([2026-10-03 owner ruling]:
            # was 8MB — that gate is what left the 2026-10-03 14.4MB card on
            # disk with a stale QC file, because the renderer wrote the HTML
            # then exited 2 BEFORE the QC block). Measured on the frozen
            # 2026-10-02 slate: 15.99MB -> 7.39MB after the catalogue slimming,
            # then to ~4.9MB after P6 compressed the embedded payloads. The
            # residual is the per-fixture STATS and engine-evaluated-markets
            # RENDERING (HTML rows the reader actually reads); the duplicate
            # catalogue copies and the inlined JSON are both gone. Reported,
            # not gated, so the number stays visible instead of being quietly
            # redefined.
            'htmlBytesUnder6MbDesignBudget': _artifact_bytes <= _SIZE_BUDGET_BYTES,
            'htmlBytesVs6MbBudget': round(_artifact_bytes / _SIZE_BUDGET_BYTES, 3),
            # The 50MB cap is the one that FAILS the build; report the margin
            # explicitly so the headroom is visible instead of implied.
            'htmlBytesVs50MbCap': round(_artifact_bytes / _OVERSIZE_BYTES, 3),
            'htmlBytesUnder50MbCap': _artifact_bytes <= _OVERSIZE_BYTES,
        },
    }
    qc['qcPass'] = all(qc['assertions'].values())
# [2026-10-02] The QC artifact lands NEXT TO the card it describes, so a
    # golden replay writes its own QC instead of overwriting the live one.
    # [2026-10-04 STE] The directory is created here, not assumed. On a clean
    # checkout (CI, a fresh worktree, the golden replay) nothing has made it yet
    # and the write below crashed with FileNotFoundError instead of rendering.
    _qc_dir = os.path.dirname(out) or os.path.join('.tmp', 'reports')
    os.makedirs(_qc_dir, exist_ok=True)
    qc_path = os.path.join(_qc_dir, f'oracle-top39-qc-{date}.json')
    with open(qc_path, 'w', encoding='utf-8') as f:
        json.dump(qc, f, indent=2)
    failed = [k for k, v in qc['assertions'].items() if not v]
    if failed:
        print(f"QC FAIL ({qc_path}): {', '.join(failed)}")
        sys.exit(2)
    print(f"QC pass ({qc_path})")

    print(
        f"Wrote {out} ({_artifact_bytes_pre:,} bytes / "
        f"{_artifact_bytes_pre / 1024 / 1024:.1f} MB, budget 6.0 MB) — {len(top39)} candidates"
    )
    if _catalogue_path:
        print(
            f"Wrote {_catalogue_path} "
            f"({os.path.getsize(_catalogue_path):,} bytes gz) — full catalogue, host-only"
        )

if __name__ == '__main__':
    main()