"""Report-level STE acceptance: lint the real rendered report.

This is the test that closes the loop. The unit tests prove the rules fire and
the phrasebook is clean. This one renders a real board, runs the same linter over
the resulting HTML, and asserts what a reader would notice.

What it asserts today, and why:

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

It does not yet assert 0 linter errors, because the renderer still emits its own
legacy strings: that is section 4.2 of the plan, and the test is written to be
tightened rather than rewritten when it lands. The counter is reported so the
number is visible while the work is in progress.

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

    The renderer tags nothing yet, so the strict reading of the file lints
    nothing at all and every rule assertion here would be vacuous. Linting the
    untagged nodes anyway measures the real prose debt now, which is the number
    section 4.2 has to bring to zero. The tagging gap stays a separate failing
    test rather than being folded into this one.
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


def test_the_tagger_is_idempotent():
    """Running it twice must not double the attribute or change the output."""
    from packages.runtime.scripts.ste_tag import tag_document

    doc = "<p>Not stamped this run.</p><td>62%</td>"
    once = tag_document(doc)
    assert tag_document(once) == once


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
    """The count is printed on every run, so the distance to zero is visible."""
    tagged, untagged = _tag_counts(report)
    with capsys.disabled():
        print(f"\n[ste] tagging: {tagged} tagged, {untagged} untagged")
    assert untagged >= 0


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
    """The count is printed every run, and it is zero.

    This started as a ratchet at 841, then 200, then 70, then 16, and each time
    the wording moved and the bound moved with it. There is nothing left to
    convert, so the bound is 0 and this is a gate rather than a ceiling.

    Zero is a real target here, not an aspiration: every visible node is tagged,
    so there is no text the linter cannot reach, and every sentence we wrote is
    a phrasebook entry. A new error means a new sentence was hard-coded into the
    renderer instead.
    """
    print(
        f"\n[ste] report-level: {len(report.errors)} errors, "
        f"{len(report.warnings)} warnings, {report.nodes_linted} nodes linted"
    )
    assert report.errors == [], (
        f"{len(report.errors)} errors, and the bound is 0:\n"
        + "\n".join(f"  {v.rule} {v.sentence[:70]}" for v in report.errors[:10])
    )
