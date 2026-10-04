"""Report-level STE acceptance: lint the real rendered report.

This is the test that closes the loop. The unit tests prove the rules fire and
the phrasebook is clean. This one renders a real board, runs the same linter over
the resulting HTML, and asserts what a reader would notice.

What it asserts, and why:

    100% of visible text nodes tagged   the renderer tags every node with a
                                        data-ste attribute, so the linter knows
                                        what kind of text it is. An untagged node
                                        is a node nobody lints, so it is an error
                                        in its own right rather than a gap.
    0 untagged nodes                    same, measured.
    no banned token in a prose node     the plan's acceptance list, scoped to the
                                        tagged nodes so a number in a table cell
                                        or a raw scrape dump cannot pass or fail
                                        it by accident.
    every added panel is really in it   a coverage test over the panel markers.
                                        Without it, dropping a panel from the
                                        fixture below would silently shrink
                                        coverage and make the error bound look
                                        better, which is the failure this file
                                        once had.
    an error-count ratchet              see the ratchet test for the number and
                                        for what is authoritative.

What this file does NOT cover, plainly:

    It does not lint the shipped report. `_payload()` here is a synthetic
    two-fixture board; the delivered report has ~131,000 visible nodes, and most
    of its panels (census panels, divergence report, governance, fixture reports,
    protocol traces) are absent from this fixture. So a green run of this file is
    NOT a bill of health for the report that ships — it is a bill of health for
    the ~400 nodes this fixture renders.

    The authoritative check for the shipped report is `tools/ste_gate.py` run
    against the committed golden HTML. That gate owns the number that matters.
    This file's bound only has to catch regressions in the panels it does render.

Run: python -m pytest tools/test_render_ste.py -q
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

RENDERER = REPO / "packages" / "runtime" / "scripts" / "render_top39_html.py"
DATE = "2026-01-15"

# The plan's list. Each is checked only inside a tagged prose or label node, so a
# market name in a table cell cannot fail the test and a JSON dump of scraped
# commentary cannot pass it.
BANNED = (
    "de-vig",
    "\u03bb",  # lambda
    "\u03bc",  # mu
    "corroboration(s)",
    "tally-supremacy",
    "SEAT-CARRY",
    "\u2026",  # ellipsis
)


def _candidate(home, away, market, ev=0.05):
    """A row shaped like the ones the engine boards."""
    return {
        "home": home,
        "away": away,
        "league": "Test League",
        "market": market,
        "marketType": "over25",
        "odds": 2.0,
        "modelProb": 0.55,
        "bookProb": 0.5,
        "ev": ev,
        "edge": 0.05,
        "flagCount": 3,
        "flags": ["Flag A"],
        "dqs": 80,
        "tier": "B",
        "consensus": 5.0,
        "gatePass": True,
        "gateReasons": ["G1 divergence -12.4pp"],
        "rationale": "single-\u03bb (1.84\u20131.22) high scoring; DQS 78",
        "corroborationCount": 3,
        "corroborationTotal": 7,
        "corroborationReasons": ["H2H overs trend", "real xG data"],
        "vetoedBy": ["Over 3.5 Goals: deep total line needs real-xG \u03bb"],
        "tallyScore": 3.4,
        "tallyIndicators": [{"id": "G2", "value": "O2.5 last5 4/5", "weight": 0.9}],
        "dataSupport": True,
        "methodologyApplied": True,
        "tallyContext": {"ranked": 3.4, "fixtureCandidates": 4, "runnerUpTally": 2.1, "lead": 1.3},
    }


def _payload():
    return {
        "date": DATE,
        "generatedAt": "2026-01-15T09:00:00Z",
        "analysisVersion": "test",
        "fixturesAnalyzed": 2,
        "viableCount": 2,
        "selectedTop39": [
            _candidate("Arsenal", "Chelsea", "Over 2.5", ev=0.08),
            _candidate("Barcelona", "Real Madrid", "Over 1.5", ev=0.06),
        ],
        "verdictTable": [
            {
                "rank": 1,
                "market": "Over 2.5",
                "probabilityScore": "62%",
                "classification": "Recommended",
                "modelMarketDiff": 5.2,
                "why": "test row",
            }
        ],
        "validationChecks": {
            "oddsJoinComplete": True,
            "groupingConsistent": True,
            "qcBudgetOk": True,
        },
        "fixtureReports": [
            {"key": "arsenal-chelsea", "fixture": "Arsenal v Chelsea", "tier": 2,
             "status": "ANALYZED", "greenFlags": {"flags": []}},
        ],
        "gapManifest": [],
        "reserves": [],
        # The four panels below are the ones the zero-error gate was blind to.
        # They are copied from the shapes tools/test_render_top39_html.py already
        # builds, so the shapes here stay the shapes the renderer is tested
        # against elsewhere — not simplified stand-ins.
        "validationHarness": {
            "verdict": "PASS",
            "mode": "shadow",
            "quarantineEnforced": False,
            "quarantine": [],
            "checks": [],
            "v1": {"matched": 5, "sampled": 5, "skipped": 0},
            "v3": "PENDING",
            "vPi": {"status": "PASS", "matched": 5, "mismatched": 0, "skipped": 0},
            "vDiv": {"status": "PASS", "groupsChecked": 69},
            "vNull": {"status": "PASS", "tailGuardedOnBoard": 0},
        },
        "kickoffGate": {
            "nowUtc": "2026-01-15T09:00:00Z",
            "bufferMin": 45,
            "boarded": 3,
            "stillToPlay": 2,
            "skippedStarted": 1,
        },
        "boardPolicyCensus": {
            "mode": "shadow",
            "n": 39,
            "seen": 5,
            "boarded": 2,
            "byTier": {"A": 1, "B": 1, "C": 0},
            "byLeagueFamily": {"Premier League": 2},
            "droppedByReason": {"tier_bar": 2, "slate_full": 1},
            "droppedByCorr": 0,
            "goalsShare": 0.5,
            "rows": [
                {"key": "arsenal|chelsea", "market": "Over 2.5", "policyTier": "A", "boardSlot": 1},
                {"key": "barcelona|madrid", "market": "Double Chance 1X", "policyTier": "B", "boardSlot": 2},
            ],
            "dropped": [],
        },
        "slipPolicy": {
            "mode": "shadow",
            "singles": [
                {"fixture": "Arsenal v Chelsea", "market": "Over 2.5 Goals", "odds": 1.22,
                 "corroborationCount": 5, "varianceBand": "low", "stakePct": 1.0},
                {"fixture": "Barcelona v Real Madrid", "market": "Over 1.5 Goals", "odds": 1.25,
                 "corroborationCount": 4, "varianceBand": "low", "stakePct": 1.0},
            ],
            "builders": [
                [
                    {"fixture": "Arsenal v Chelsea", "market": "Over 2.5 Goals", "odds": 2.0,
                     "corroborationCount": 4, "varianceBand": "med", "stakePct": 0.5},
                    {"fixture": "Barcelona v Real Madrid", "market": "BTTS Yes", "odds": 1.8,
                     "corroborationCount": 3, "varianceBand": "med", "stakePct": 0.5},
                ]
            ],
            "builderOdds": [3.6],
            "flatFractionPct": 2,
            "extraTickets": [
                {
                    "label": "Full board (2 legs, informational — not the policy ticket)",
                    "legs": [
                        {"fixture": "Arsenal v Chelsea", "market": "Over 2.5 Goals", "odds": 1.22},
                        {"fixture": "Barcelona v Real Madrid", "market": "Over 1.5 Goals", "odds": 1.25},
                    ],
                    "combinedOdds": 1.525,
                },
                {
                    "label": "Mega-combo (3 legs, informational — not the policy ticket)",
                    "legs": [
                        {"fixture": "Arsenal v Chelsea", "market": "Over 2.5 Goals", "odds": 1.22},
                    ],
                    "combinedOdds": 1.22,
                },
            ],
        },
    }


@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    """Render the payload with the real renderer, in an isolated directory."""
    tmp = tmp_path_factory.mktemp("render_ste")
    base = tmp / ".tmp"
    base.mkdir(parents=True, exist_ok=True)
    (base / f"top39_final_{DATE}.json").write_text(json.dumps(_payload()), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(RENDERER), DATE],
        cwd=tmp,
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        timeout=120,
    )
    assert proc.returncode == 0, f"renderer failed:\n{proc.stdout}\n{proc.stderr}"
    out = base / "reports" / f"oracle-top39-bets-{DATE}.html"
    assert out.is_file(), f"no report written: {proc.stdout}\n{proc.stderr}"
    return out.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def report(rendered):
    """The report with every untagged node linted as prose.

    The strict reading of the file is what the renderer actually emits, and the
    renderer tags every node it emits: `nodes_untagged` is 0, so
    `treat_untagged_as="prose"` changes no node and the debt pass carries the same
    rule findings as the strict pass.

    The mode is kept anyway so the two objects stay comparable, and so that if a
    future renderer regresses and starts emitting untagged nodes, the rule
    assertions here keep measuring real text instead of silently going vacuous
    the moment the tagging test starts failing for a different reason. The counts
    the tagging contract needs are recovered from the TAG findings in
    `_tag_counts`, not from `nodes_linted`, which this mode inflates.
    """
    from tools.ste_lint import lint_html

    strict = lint_html(rendered)
    debt = lint_html(rendered, treat_untagged_as="prose")
    # The debt pass carries the rule findings and keeps the TAG findings too, so
    # a caller can tell a tagging gap from a wording problem in one object.
    debt.nodes_untagged = strict.nodes_untagged
    return debt


# ── the tagging contract ─────────────────────────────────────────────────────


def test_the_report_has_visible_text(report):
    """A zero-node result would make every other assertion here vacuous."""
    assert report.nodes_linted + report.nodes_untagged > 100


def test_every_visible_text_node_is_tagged(rendered, report):
    """An untagged node is a node nobody lints, so it fails rather than hides."""
    tagged, untagged = _tag_counts(report)
    assert untagged == 0, (
        f"{untagged} of {tagged + untagged} visible text nodes carry no "
        "data-ste tag"
    )


def test_the_renderer_tags_what_it_outputs(rendered):
    assert 'data-ste="prose"' in rendered
    assert 'data-ste="data"' in rendered
    assert 'data-ste="label"' in rendered


# ── the tagger itself ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "html,expected",
    [
        # A bare value is data whichever element holds it.
        ("<td>62%</td>", "data"),
        ("<td>-</td>", "data"),
        ("<td class='tp-var'>low</td>", "data"),
        # A market name is a technical name, so data.
        ("<li>Over 2.5</li>", "data"),
        ("<li>Asian Handicap -1</li>", "data"),
        ("<li>BTTS Yes</li>", "data"),
        # A heading with no clause is a label.
        ("<h2>Exec Summary</h2>", "label"),
        ("<h1>ORACLE — Top 50 Value Picks</h1>", "label"),
        ("<th>Rank</th>", "label"),
        # A heading that is really a sentence must still be judged, or a long
        # sentence hides inside a title tag.
        ("<h2>The engine did not select this market.</h2>", "prose"),
        ("<b>No other market for this match has more agreement.</b>", "prose"),
        # Ordinary prose.
        ("<p>Not stamped this run.</p>", "prose"),
        ("<li>The engine did not select this market.</li>", "prose"),
        # External text is a quote and is never rewritten.
        ("<div class='fr-news-row'>Arsenal star ruled out.</div>", "quote"),
        ("<blockquote>Moldova haven't won</blockquote>", "quote"),
    ],
)
def test_the_tagger_classifies_each_kind(html, expected):
    """Every kind the linter branches on must be reachable from real markup.

    This is the contract between the two modules: if the tagger could only
    produce "prose" and "data", the label and quote branches would be untested
    code paths in the linter, and a mis-tagged quote would be rewritten as if
    ORACLE had written it.
    """
    import re

    from packages.runtime.scripts.ste_tag import classify

    open_tag = re.match(r"<([\w-]+)([^>]*)>", html)
    assert open_tag, html
    tag, raw_attrs = open_tag.group(1), open_tag.group(2)
    attrs = {k: v for k, v in re.findall(r"""([\w-]+)=["']([^"']*)["']""", raw_attrs)}
    text = html[open_tag.end() : html.rindex("</")]
    assert classify(tag, attrs, text) == expected


def test_a_quote_source_line_is_our_own_prose():
    """The "The source is X" line inside a quote is ours, so it must be linted.

    It inherits quote from the blockquote by default, which would mean the one
    sentence on the block that ORACLE actually wrote is the one sentence the
    linter skips.
    """
    from packages.runtime.scripts.ste_tag import tag_document

    doc = (
        '<blockquote class="fr-commentary">They have not won. '
        '<span class="fr-commentary-src">The source is SportyBet.</span>'
        '</blockquote>'
    )
    tagged = tag_document(doc)
    assert 'class="fr-commentary-src" data-ste="prose"' in tagged
    assert 'class="fr-commentary" data-ste="quote"' in tagged


def test_the_tagger_leaves_script_and_style_alone():
    from packages.runtime.scripts.ste_tag import tag_document

    doc = "<script>var x = 1;</script><p>Real prose.</p>"
    tagged = tag_document(doc)
    assert "data-ste" not in tagged.split("</script>")[0]
    assert 'data-ste="prose"' in tagged


def test_the_tagger_does_not_stamp_markup_inside_a_script_string():
    """A tag inside a <script> string literal must not be stamped.

    The scanner used to treat the "<p>" in `var x = "<p>hi</p>";` as a real
    element, push it onto the stack, and then inject data-ste into it, which
    corrupts the script. The old test only used `var x = 1;`, which has no tag in
    it, so this went unnoticed.
    """
    from packages.runtime.scripts.ste_tag import tag_document

    body = 'var x = "<p>hi</p>";'
    doc = f"<script>{body}</script><p>Real prose.</p>"
    tagged = tag_document(doc)
    assert f"<script>{body}</script>" in tagged
    assert 'data-ste' not in tagged.split("</script>")[0]


def test_the_tagger_leaves_a_json_payload_in_a_script_alone():
    """The report escapes JSON inside <script>; that payload must pass through.

    This is the shape that actually occurs in the shipped document, so it is the
    one that matters.
    """
    from packages.runtime.scripts.ste_tag import tag_document

    body = 'var ROWS = {"m": "<b>Over 2.5</b>", "n": 3};'
    doc = f'<script type="application/json">{body}</script><p>Real prose.</p>'
    tagged = tag_document(doc)
    assert f'<script type="application/json">{body}</script>' in tagged


def test_a_stylesheet_string_containing_a_tag_is_untouched():
    from packages.runtime.scripts.ste_tag import tag_document

    body = 'a::after{content:"<b>x</b>"}'
    doc = f"<style>{body}</style><p>Real prose.</p>"
    tagged = tag_document(doc)
    assert f"<style>{body}</style>" in tagged


def test_the_tagger_is_idempotent():
    """Running it twice must not double the attribute or change the output."""
    from packages.runtime.scripts.ste_tag import tag_document

    doc = "<p>Not stamped this run.</p><td>62%</td>"
    once = tag_document(doc)
    assert tag_document(once) == once


# ── [2026-10-03] Values, names and price lists are not sentences ─────────────
# Each of these is the real text of a node that was being linted as prose and
# produced a G4 fragment finding. They are values.


@pytest.mark.parametrize(
    "html,expected",
    [
        # A price list, one row per line.
        ('<div class="fr-protocol">PROTOCOL env=2.25 | band=in | h2h=R2_VOLATILE | VL-7=BTTS-banned | ship>=0.55</div>', "data"),
        ('<div class="fr-ou">O/U 1.5: 81/19 O/U 2.5: 58/42</div>', "data"),
        ('<div class="fr-stats-row">H 1.00/1.50 | A 0.50/1.50</div>', "data"),
        ('<div class="fr-sample">sample n=1 / 1</div>', "data"),
        ('<span class="fr-tier">2. Division A</span>', "data"),
        ('<span class="fr-tier">Int. Friendly Games</span>', "data"),
        ('<div class="stake-note">stake 0.50% (cap 0.5%)</div>', "data"),
        ('<div class="occam-note">Occam \u221212pp (variable-count)</div>', "data"),
        ('<td class="tp-mkt">Over 2.5 Goals</td>', "data"),
        ('<td class="tp-mkt">Home/Away &amp; Over 2.5</td>', "data"),
        ('<div class="tp-rawstat">recentGoals home scored_avg 2.4</div>', "data"),
        ('<span class="fr-insufficient-stamp">INSUFFICIENT \u2014 not captured in scrape</span>', "data"),
        # The non-muted fr-sel is a price row.
        ('<div class="fr-sel"><b>BEST SELECTION:</b> Over 2.5 Goals @ 1.90 \u2014 EV +3.2%, model 54.1%</div>', "data"),
        # A green-flag chip is a badge, so it keeps the word rules.
        ('<span class="fr-flag">Low-corner fixture (5.4/match)</span>', "label"),
        ('<span class="tp-flag">Balanced</span>', "label"),
        ('<a class="fx-link" href="#fxr-x">analysis \u2193</a>', "label"),
        ('<div class="fr-h2h">\u2194 Home won 4 of the last 6</div>', "label"),
        # A bare payload key as a <details> summary.
        ('<details class="fr-extra"><summary>teamProfiles</summary></details>', "data"),
    ],
)
def test_values_and_names_are_data_or_label_not_prose(html, expected):
    import re

    from packages.runtime.scripts.ste_tag import classify

    m = re.match(r"<([\w-]+)([^>]*)>", html)
    tag, raw = m.group(1), m.group(2)
    attrs = {k: v for k, v in re.findall(r"""([\w-]+)=["']([^"']*)["']""", raw)}
    text = html[m.end() : html.rindex("</")]
    assert classify(tag, attrs, text) == expected


@pytest.mark.parametrize(
    "html",
    [
        # The muted fr-sel holds the phrasebook verdict: a real sentence.
        '<div class="fr-sel muted">ORACLE did not select a market for this match.</div>',
        # fr-ce holds one real sentence next to bare values.
        '<div class="fr-ce">0 bookmakers checked, 2 agreed with the selection.</div>',
        # A heading can hold a genuine sentence and must stay prose.
        "<h2>No other market for this match has more agreement.</h2>",
        # A single-hump technical name is legitimate prose.
        "<p>The xG for both sides supports the selection.</p>",
        # A file path in a meta paragraph is snake_case, not a camelCase
        # identifier, so the IDENTIFIER guard must not claim it.
        "<p>The full payload is in sportybet_today.json and nothing is omitted.</p>",
    ],
)
def test_real_sentences_are_never_reclassified(html):
    """Every case here is a sentence ORACLE wrote; each must stay prose."""
    import re

    from packages.runtime.scripts.ste_tag import classify

    m = re.match(r"<([\w-]+)([^>]*)>", html)
    tag, raw = m.group(1), m.group(2)
    attrs = {k: v for k, v in re.findall(r"""([\w-]+)=["']([^"']*)["']""", raw)}
    text = html[m.end() : html.rindex("</")]
    assert classify(tag, attrs, text) == "prose"


def test_a_column_header_is_still_a_label():
    """The shape predicates must not swallow <th> column headers."""
    import re

    from packages.runtime.scripts.ste_tag import classify

    for header in ("Model", "De-vig market", "\u0394"):
        m = re.match(r"<th>([^<]*)</th>", f"<th>{header}</th>")
        assert classify("th", {}, header) == "label"


def test_a_real_summary_heading_is_not_a_bare_field_name():
    """Real headings start upper case; that capital is the whole discriminator."""
    from packages.runtime.scripts.ste_tag import classify

    for heading in ("Audit", "Glossary", "Checked values (4/5 pass)"):
        assert classify("summary", {}, heading) == "label"


def _tag_counts(report):
    """Tagged and untagged node counts, independent of the debt-measuring mode.

    ``treat_untagged_as`` lints the untagged nodes so the rule assertions are
    not vacuous, and that inflates ``nodes_linted``. The tagging acceptance needs
    the counts before that mode applies, so they are recovered from the TAG
    findings rather than from the linted-node counter.
    """
    untagged = sum(1 for v in report.violations if v.rule == "TAG")
    return report.nodes_linted - untagged, untagged


def test_the_untagged_count_is_reported_so_the_gap_is_visible(report, capsys):
    """Print the count every run, and assert the real number rather than none.

    This used to end in `assert untagged >= 0` on a value produced by counting a
    generator. That can never fail, so it was decoration on top of a print
    statement dressed up as a test. The claim it was reaching for is now stated
    outright: the count is zero, which is what makes every rule assertion in this
    file reach real text. `test_every_visible_text_node_is_tagged` asserts the same
    fact with the full breakdown; this one exists to report the number on every run
    and to fail loudly here if the two ever disagree about what is being counted.
    """
    tagged, untagged = _tag_counts(report)
    with capsys.disabled():
        print(f"\n[ste] tagging: {tagged} tagged, {untagged} untagged")
    assert untagged == 0, f"{untagged} of {tagged + untagged} visible nodes untagged"
    assert tagged == report.nodes_linted - untagged


# ── the fixture actually renders what it claims to ──────────────────────────

# Each entry is a panel `_payload()` now carries, and the marker that can only
# appear if that panel rendered. A panel dropped from the payload makes the render
# fall back to its "Not computed this run" absence line, so each marker goes with
# it and this test fails instead of the error count quietly improving.
#
# This is the test that stops the original problem recurring. Before it existed,
# the fixture omitted every panel, the rendered file was 321 nodes instead of
# ~131,000, and `report.errors == []` was true for the wrong reason: nothing to
# lint. Shrinking coverage made the gate look better.
PANEL_MARKERS = {
    "validationHarness": ("Self-check:", "ORACLE checked the prices again.", "ORACLE checked the league groups again."),
    "kickoffGate": ("Kickoff gate", "Still to play:", "skipped started:"),
    "boardPolicyCensus": (
        "Selection Policy version 2",
        "would board",
        "the tier was not allowed",
    ),
    "slipPolicy": ("Staking \u2014 the Step-7 card", "Single selections, one at a time:", "Builder 1"),
}


@pytest.mark.parametrize("panel,markers", sorted(PANEL_MARKERS.items()))
def test_each_panel_added_to_the_fixture_is_really_rendered(rendered, panel, markers):
    """A marker per panel, asserted present, so coverage cannot shrink silently.

    Each panel's absence path renders the panel title with a one-line
    "not computed this run" statement instead of its content, so the absence of
    these markers is exactly the shape of the bug this file is being fixed for:
    a fixture that stops carrying a panel, and a bound that goes down because
    there is less to lint rather than because the prose got better.
    """
    missing = [m for m in markers if m not in rendered]
    assert not missing, (
        f"the {panel} panel is not in the rendered report: {missing} absent. "
        f"It is in PANEL_MARKERS and _payload() carries it, so either the payload "
        f"key was renamed or the renderer stopped rendering this panel."
    )


# ── the linter runs over the real thing ──────────────────────────────────────


def test_the_linter_reaches_the_text_it_is_meant_to_reach(rendered, report):
    """Zero findings must mean clean text, not a linter that sees nothing.

    This test used to assert that errors existed, because a non-zero count was
    the only evidence the linter was reaching the renderer at all. Now that the
    target is zero that argument inverts: zero is what a broken linter also
    produces, so the count can no longer carry the proof.

    So it is proved directly instead. A report with no defects is seeded with one
    known sentence that breaks five rules, and the linter must find every one of
    them. That is reachability, measured, rather than inferred from a number that
    used to be non-zero for the wrong reason.
    """
    assert report.nodes_linted > 250, (
        f"only {report.nodes_linted} nodes linted; the tagger is not covering the "
        "document"
    )

    # Four sentences, one per rule, each one taken from a real finding this
    # project has had: a word the baseline does not hold ("valve"), a number as
    # a word ("Nine"), a banned coinage ("de-vigged"), and a description that
    # drops its subject.
    seeded = (
        rendered.replace(
            "<body>",
            # Tagged as prose, because an untagged node is a TAG finding and the
            # other rules deliberately skip it. The claim under test is that a
            # node the linter accepts has its content linted, so the seed has to
            # be a node it accepts.
            '<body><p data-ste="prose">The valve is closed. '
            "Nine data sources agree. The goal data was de-vigged. "
            "Survives on 5 sources.</p>",
            1,
        )
    )
    from tools.ste_lint import lint_html

    found = {v.rule for v in lint_html(seeded).errors}
    missing = {"W1", "N1", "J1", "G4"} - found
    assert not missing, (
        f"the linter did not find {sorted(missing)} in sentences written to "
        f"break them. It found {sorted(found)}."
    )


def test_the_linter_reports_the_w1_status(report):
    # W1 must be enabled now that a baseline ships in the tree. If this ever
    # reports disabled, the committed vocabulary went missing.
    assert report.w1_enabled, "the committed STE baseline did not load"


# ── the plan's acceptance list, scoped to tagged nodes ──────────────────────


def test_no_banned_token_in_a_prose_node(rendered, report):
    """The plan's list, checked per tagged node rather than over the file.

    Checking the raw HTML would be wrong in both directions: the scraped JSON
    dumps legitimately contain the words, and a market name in a table cell is
    not prose.
    """
    from tools.ste_lint.lint import _Walker

    walker = _Walker()
    walker.feed(rendered)
    offenders = []
    for kind, text, _offset in walker.nodes:
        if kind not in ("prose", "label"):
            continue
        for token in BANNED:
            if token in text:
                offenders.append((token, text[:110]))
    assert not offenders, (
        f"{len(offenders)} banned tokens in reader-facing text. These are the "
        f"findings section 4.2 clears, listed so the work is visible while it "
        f"is outstanding:\n"
        + "\n".join(f"  {tok!r} in {text!r}" for tok, text in offenders)
    )


def test_the_linter_would_catch_a_banned_token(report):
    """Prove the check above is real by planting one and expecting a finding."""
    from tools.ste_lint import lint_html as _lint

    planted = '<p data-ste="prose">The engine uses de-vig here.</p>'
    assert _lint(planted).errors, "a planted banned token produced no finding"


# ── the number the work is driving down ─────────────────────────────────────


def test_the_error_count_is_reported_and_bounded(report):
    """The count is printed every run, and the bound is zero again.

    History of this number, because a bound without its history is just a
    constant:

        841   the first full lint of the shipped report, before any wording work
         200  after the first pass of phrasebook conversions
          70  after the second
          16   after the third
           0   asserted as a gate, on a fixture that carried no panels at all
         50  the real number, once the fixture carried all four panels
          0   again, with the panel prose converted

    The step from 0 to 50 is the one that matters. The fixture rendered two
    matches and no panels, 321 visible nodes, and every panel added to
    `_payload()` immediately produced findings. So `== []` had been true only
    because the payload omitted everything worth linting, and the number had
    stopped describing the report. It is zero again, and this time the fixture
    reaches the panels, so zero means what it says.

    THIS IS NOT THE SHIPPED-REPORT NUMBER. This fixture renders ~400 visible
    nodes; the report that ships renders ~131,000. The authoritative gate for that
    is `tools/ste_gate.py` against the committed golden HTML, which lints the real
    artifact. This bound only has to catch regressions in the panels below, and it
    is genuinely satisfiable only by the complete fixture — which is what
    `test_each_panel_added_to_the_fixture_is_really_rendered` enforces.
    """
    print(
        f"\n[ste] report-level: {len(report.errors)} errors, "
        f"{len(report.warnings)} warnings, {report.nodes_linted} nodes linted"
    )
    assert report.errors == [], (
        f"{len(report.errors)} errors, and the bound is 0 again:\n"
        + "\n".join(f"  {v.rule} {v.sentence[:70]}" for v in report.errors[:10])
    )
    # Zero is only meaningful against a fixture that still has panels in it, so
    # pin the size too: 321 nodes was the panel-free fixture, and a drop below
    # this means panels were lost, not that prose improved.
    assert report.nodes_linted > 380, (
        f"only {report.nodes_linted} nodes linted. The panel-free fixture rendered "
        f"321 and the complete one renders 404, so this means panels were dropped "
        f"from _payload() rather than errors being fixed. See "
        f"test_each_panel_added_to_the_fixture_is_really_rendered."
    )
