"""Tests for the ASD-STE100 linter.

Every rule has one passing sentence and one failing sentence. The failing
cases are the real strings from the 2026-10-02 delivered report, so a rule that
stops firing on them is a regression, not a style preference.

W1 needs the licensed dictionary. When it is absent the W1 tests assert the
documented skip instead of silently passing.
"""
from __future__ import annotations

import json
import pathlib
import re

import pytest

import tools.ste_lint.lint as _lint
import tools.ste_lint.rules as rules
from tools.ste_lint import lint_html, lint_text
from tools.ste_lint.lint import WordLists, load_wordlists

LINT_PATH = _lint.__file__
from tools.ste_lint.rules import MODALS_BANNED
from tools.ste_lint.tokenize import sentences, word_count, words

WL = load_wordlists()

# ── the approved-word contract ──────────────────────────────────────────────
#
# The real dictionary is licensed and absent in CI, so W1 cannot be proven here
# against ASD's word list. What this file does assert is the wiring: W1 fires on
# a word the dictionary does not hold, and stays silent when it does.
#
# APPROVED_VOCABULARY below stands in for the plan's own claim, in section 3.2,
# that the words its rewrites use are approved. It is deliberately narrow. Its
# job is to catch a later phrasebook edit that slips in an unvetted word: a new
# entry is not in PASSING, so a new word is not in the vocabulary, so W1 fires.

APPROVED_VOCABULARY = frozenset(
    """
    the a an this that these those each all some most no one two three every
    model probability fair market odds price edge value expected goals number
    data source agree support match selection team home away half second first
    goal league kickoff stake bookmaker margin sample points percentage point
    minimum season average recent rate decrease opponent score concede venue
    win lose draw rest day risk fatigue change other more less than is are was
    were be been do does did will can must not yes before after only it its
    Asian Handicap SportyBet unit return total minus has in last matches
    fewer each if wins draws lost away season record won
    engine select does for enough at with or and day days get set drew start use
    """.split()
)


def _wl_with_plan_dictionary() -> WordLists:
    wl = load_wordlists()
    wl.approved = APPROVED_VOCABULARY
    return wl


def rules_fired(text: str, kind: str = "descriptive") -> set[str]:
    return {v.rule for v in lint_text(text, kind=kind, wl=WL)}


# ── the tokenizer ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text,expected",
    [
        ("The edge is 7.4 percentage points.", 6),
        ("The odds are 1.52 and the edge is 7.4.", 9),
        ("Select Over 2.5 Goals.", 3),  # Over 2.5 is one protected token
        ("The line is AH +0.5 for the home team.", 8),
        ("No. 3 in the table.", 5),  # an abbreviation does not end a sentence
        ("The price is 1.5. The edge is 2 points.", 9),  # a decimal does not
    ],
)
def test_token_count_keeps_decimals_and_names_whole(text, expected):
    assert word_count(text, WL.protected) == expected


def test_multi_word_technical_name_is_one_token():
    tokens = [t.text for t in words("Over 2.5 Goals", WL.protected)]
    assert "Over 2.5" in tokens


def test_hyphenated_technical_name_is_one_token():
    tokens = [t.text for t in words("A head-to-head record", WL.protected)]
    assert "head-to-head" in tokens


def test_sentence_split_survives_decimals_and_abbreviations():
    found = [s.text for s in sentences("The edge is 7.4 points. It is high.")]
    assert found == ["The edge is 7.4 points.", "It is high."]


def test_sentence_split_survives_a_protected_name_with_a_period():
    text = "Use the No. 3 rule. Then stop."
    assert len(sentences(text)) == 2


# ── the failing cases named in the plan, from the real report ───────────────


def test_de_vigged_phrase_is_a_fragment_and_jargon():
    found = rules_fired("Value against the de-vigged market price.")
    assert "G4" in found, "no finite verb"
    assert "J1" in found, "de-vigged is internal jargon"


def test_a_node_with_no_letter_is_not_a_fragment():
    """The absent-value marker is not a sentence, so G4 must stay quiet on it.

    The renderer prints "—" for a number it does not have ("Spread: —"), inside
    a prose row. Before this, G4 fired on all 224 of those dashes on the
    shipped report - one per cross-market table row - and buried the 4 real G4s
    the same report carried. A dash was never a clause, so it cannot have lost
    its verb.

    The test covers the letterless shapes that reached the linter from the real
    report: the absent-value em dash, an en dash, a divider, a symbol and an
    ellipsis. Each is punctuation alone, and each was previously reported as a
    fragment.
    """
    from tools.ste_lint.lint import lint_html

    for node in ("\u2014", "\u2013", "\u2500\u2500", "\u2022", "\u2026"):
        errors = lint_html(f'<p data-ste="prose">{node}</p>').errors
        assert errors == [], f"{node!r} was reported as a fragment: {errors}"


def test_a_number_with_a_unit_is_still_linted_in_prose():
    """The other side of the guard: 'pp' and a digit are NOT letterless.

    A node like "2.1pp" carries a unit abbreviation, which rule N1 exists to
    catch in prose, and it carries no verb, which rule G4 exists to catch. The
    letterless guard must not mute either, and it does not: the guard tests for
    a LETTER, and this node has one.
    """
    from tools.ste_lint.lint import lint_html

    found = {v.rule for v in lint_html('<p data-ste="prose">2.1pp</p>').errors}
    assert {"G4", "N1"} <= found

    # And the rule still fires on a real fragment, so this is not a blanket mute.
    still = rules_fired("Spread:")
    assert "G4" in still, "a bare word with no verb is still a fragment"


def test_a_word_bearing_node_is_still_linted():
    """The guard must skip only letterless runs, not short prose generally."""
    from tools.ste_lint.lint import lint_html

    errors = lint_html('<p data-ste="prose">Spread</p>').errors
    assert any(v.rule == "G4" for v in errors)


def test_survives_on_line_fires_plural_units_jargon_and_fragment():
    text = "Survives on 5 quantitative corroboration(s) and blended edge 7.4pp over de-vig."
    found = rules_fired(text)
    assert {"N3", "N1", "J1", "G4"} <= found


def test_counter_case_fires_semicolon_modal_passive_and_ellipsis():
    text = (
        "Counter-case: base-rate context may already be priced; "
        "regression-to-mean risk if recent goals came from wasteful finishing."
    )
    found = rules_fired(text)
    assert "S5" in found, "a semicolon in prose"
    assert "M1" in found, "'may' is not an approved modal verb"


def test_counter_case_with_ellipsis_also_fires_n2():
    text = "Counter-case: the sample is thin \u2026 but the edge is 7.4 points."
    assert "N2" in rules_fired(text)


def test_model_leans_is_jargon():
    assert "J1" in rules_fired("The model leans on that side's Asian Handicap.")


def test_havent_won_fires_contraction_and_complex_tense():
    text = "Moldova haven't won in their last 17 games."
    found = rules_fired(text)
    assert "G3" in found, "a contraction"
    assert "G1" in found, "a present perfect tense"


def test_twenty_seven_word_sentence_exceeds_the_descriptive_limit():
    text = " ".join(["word"] * 27) + "."
    assert "S2" in rules_fired(text)


def test_twenty_five_word_sentence_passes_the_descriptive_limit():
    text = " ".join(["word"] * 25) + "."
    assert "S2" not in rules_fired(text)


# ── rule by rule ────────────────────────────────────────────────────────────


def test_w2_rejects_a_synonym_outside_its_allowed_scope():
    assert "W2" in rules_fired("The team did not win the game.")
    # 'game' stays legal in a data cell
    assert "W2" not in rules_fired("Barcelona game 3", kind="data")


def test_w4_rejects_an_ing_form():
    assert "W4" in rules_fired("The scoring data is not enough.")
    assert "W4" not in rules_fired("The goal data is not enough.")


def test_w5_warns_on_a_long_noun_cluster():
    text = "The market model probability fair margin edge number number."
    assert "W5" in rules_fired(text)


def test_g5_warns_on_a_bare_stacked_opener():
    assert "G5" in rules_fired("Margin edge number number is 3.")


def test_g5_does_not_pair_a_subject_with_a_label_prefix():
    """A "<Word>: <clause>" prefix is a label, not the second stacked noun.

    "Method: ORACLE ranks 12 markets" has a subject and a finite verb, but the
    old follower took `rest[0]` = the label `Method`, so the pair read
    `ORACLE` + `Method` - two nouns - and G5 asked a well-formed sentence for an
    article. That fired 60 times on the shipped report, every one on an audit
    line beginning "Data support: ... Method: ...".

    The head already skipped labels; the follower now does too, so the pair is
    judged on the words the clause really contains.
    """
    # A real stacked opener still warns, label prefix or not.
    assert "G5" in rules_fired("Method: Margin edge number number is 3.")
    # A subject followed by a verb does not.
    assert "G5" not in rules_fired(
        "Method: ORACLE ranks 12 priority markets above all other priced markets."
    )
    assert "G5" not in rules_fired(
        "Data support: all indicators agree. Method: ORACLE ranks 12 markets."
    )


def test_s1_limits_an_instruction_to_twenty_words():
    text = "Select the selection " + " ".join(["again"] * 22) + "."
    assert "S1" in rules_fired(text, kind="procedural")


def test_s1_leaves_a_twenty_word_instruction_alone():
    text = "Select the selection " + " ".join(["again"] * 17) + "."
    assert "S1" not in rules_fired(text, kind="procedural")


def test_s3_warns_when_one_instruction_chains_two_actions():
    text = "Select the market and compare the price."
    assert "S3" in rules_fired(text, kind="procedural")


def test_s4_caps_a_paragraph_at_six_sentences():
    text = " ".join(["The edge is 2 points."] * 7)
    assert "S4" in rules_fired(text)


def test_n1_rejects_a_bare_acronym_but_allows_a_definition():
    assert "N1" in rules_fired("The EV is 0.05 for each unit.")
    # the STE definition form "full term (ABBREV)" is allowed
    assert "N1" not in rules_fired("The expected value (EV) is 0.05 for each unit.")


def test_n1_rejects_a_number_written_as_a_word():
    hits = [v for v in lint_text("Nine data sources agree.", wl=WL) if v.rule == "N1"]
    assert hits and hits[0].suggestion == "9"


def test_n1_accepts_a_number_in_digits():
    assert "N1" not in rules_fired("9 data sources agree with this market.")


def test_n1_allows_one_as_a_subject_quantifier():
    # "One team has fewer rest days." counts a subject, not a number to add up.
    assert "N1" not in rules_fired("One team has fewer rest days than the other.")


def test_n1_still_flags_a_numbered_one_inside_a_sentence():
    assert "N1" in rules_fired("The engine used one data source for this market.")


def test_n1_rejects_greek_letters_in_prose():
    assert "N1" in rules_fired("The total \u03bb is 3.3 goals.")


def test_n1_allows_a_percentage_but_not_a_glued_unit():
    assert "N1" not in rules_fired("The model probability is 82.8 percent.")
    assert "N1" in rules_fired("The edge is 7.4pp over the price.")


def test_n2_rejects_an_ellipsis():
    assert "N2" in rules_fired("The report is short\u2026")


def test_n3_rejects_a_plural_in_parentheses():
    assert "N3" in rules_fired("The engine uses 5 corroboration(s).")


def test_m1_covers_every_banned_modal():
    for word, replacement in MODALS_BANNED.items():
        found = rules_fired(f"The odds {word} change before kickoff.")
        assert "M1" in found, word
        assert replacement


def test_j1_covers_the_internal_jargon_list():
    for word in ("de-vig", "vig", "leans", "fires", "seat-carry", "punt", "acca"):
        assert "J1" in rules_fired(f"The report uses {word} in this line."), word


def test_j1_suggests_the_replacement():
    hits = lint_text("The model leans on this line.", wl=WL)
    assert any(v.suggestion == "selects" for v in hits)


def test_w1_rejects_an_unapproved_word_when_the_dictionary_is_present():
    wl = _wl_with_plan_dictionary()
    hits = lint_text("The zorptitude of the data is high.", wl=wl)
    assert [v.rule for v in hits if v.rule == "W1"]


def test_w1_accepts_a_proper_name_the_plan_exempts():
    # Team, league and player names are out of scope for W1 by the plan.
    wl = _wl_with_plan_dictionary()
    hits = lint_text("Moldova did not win in the last 17 matches.", wl=wl)
    assert [v.rule for v in hits if v.rule == "W1"] == []


def test_w1_skips_cleanly_when_the_dictionary_is_absent():
    wl = load_wordlists()
    wl.approved = None
    assert lint_text("The zorptitude is high.", wl=wl) == []


# ── the passing rewrites from the plan, section 3.2 ─────────────────────────

PASSING = [
    "The model probability is more than the fair probability.",
    "The edge is 7.4 percentage points.",
    "The minimum edge is 1.5 percentage points.",
    "The engine did not select this market for the second half.",
    "The goal data for this match is not enough.",
    "The sample has only 3 matches.",
    "Moldova did not win in the last 17 matches.",
    "The away team lost the last 4 away matches.",
    "At home this season, the team won 8, drew 4 and lost 2 matches.",
    "The engine selects only from matches that did not start.",
    "One team has fewer rest days than the other team.",
    "This report does not guarantee a result.",
    "Odds change before kickoff.",
    "Compare each price with SportyBet before you use a booking code.",
    "Expected value (EV) is the average return for each unit of stake.",
    "Edge is the model probability minus the fair probability.",
    "Asian Handicap +0.5 wins if the team wins or draws.",
]


@pytest.mark.parametrize("sentence", PASSING)
def test_plan_rewrites_pass(sentence):
    # An instruction is procedural, so it is held to the 20-word limit; a
    # description is held to 25. Both are exercised here.
    kind = "procedural" if _opens_with_an_imperative(sentence) else "descriptive"
    errors = [v for v in lint_text(sentence, kind=kind, wl=WL) if v.severity == "error"]
    assert errors == [], [v.as_dict() for v in errors]


def _opens_with_an_imperative(sentence: str) -> bool:
    from tools.ste_lint.lint import IMPERATIVE_OPENERS

    first = sentence.strip().split()[0].lower()
    return first in IMPERATIVE_OPENERS


@pytest.mark.parametrize("sentence", PASSING)
def test_plan_rewrites_use_only_words_the_plan_calls_approved(sentence):
    """W1 against the plan's own approved vocabulary.

    If the real ASD dictionary later rejects one of these words, this is the
    test that surfaces it, and the phrasebook entry is what gets reworded.
    """
    wl = _wl_with_plan_dictionary()
    kind = "procedural" if _opens_with_an_imperative(sentence) else "descriptive"
    errors = [v for v in lint_text(sentence, kind=kind, wl=wl) if v.severity == "error"]
    assert errors == [], [v.as_dict() for v in errors]


# ── the HTML walker ─────────────────────────────────────────────────────────

PROSE_HTML = """<html><body>
<p data-ste="prose">The model probability is more than the fair probability.</p>
<h2 data-ste="label">Top selections</h2>
<td data-ste="data">7.4</td>
<blockquote data-ste="quote">Arsenal star ruled out with an injury.</blockquote>
<style>.a{color:red}</style>
<script type="application/json">{"de-vig": 1}</script>
</body></html>"""


def test_lint_html_lints_only_tagged_nodes():
    report = lint_html(PROSE_HTML, wl=WL)
    assert report.nodes_untagged == 0
    # the script and style payloads are never prose
    assert not any("de-vig" in v.sentence for v in report.violations)


def test_lint_html_flags_an_untagged_visible_node():
    report = lint_html("<html><body><p>An untagged sentence here.</p></body></html>", wl=WL)
    assert report.nodes_untagged == 1
    assert any(v.rule == "TAG" for v in report.errors)


def test_lint_html_marks_a_data_node_clean():
    html = '<td data-ste="data">corroboration(s) de-vig 7.4pp</td>'
    assert lint_html(html, wl=WL).violations == []


def test_lint_html_marks_a_quote_clean():
    html = '<blockquote data-ste="quote">Moldova haven\'t won \u2026</blockquote>'
    assert lint_html(html, wl=WL).violations == []


def test_lint_html_treats_a_label_as_a_label_not_a_sentence():
    # a long label is not an S2 error, but the jargon still fires
    report = lint_html('<h2 data-ste="label">the de-vig report</h2>', wl=WL)
    assert not any(v.rule == "S2" for v in report.violations)
    assert any(v.rule == "J1" for v in report.errors)


def test_lint_html_inherits_the_kind_from_an_ancestor():
    html = '<div data-ste="prose"><span>The odds may change.</span></div>'
    report = lint_html(html, wl=WL)
    assert any(v.rule == "M1" for v in report.errors)


def test_report_json_is_serialisable():
    payload = lint_html(PROSE_HTML, wl=WL).as_dict()
    assert json.loads(json.dumps(payload))["nodesUntagged"] == 0


def test_the_committed_baseline_loads_by_default():
    # The baseline ships in the tree, so CI polices W1 without any setup.
    wl = load_wordlists()
    assert wl.approved is not None and len(wl.approved) > 500
    assert wl.approved_source is not None


def test_the_baseline_rejects_a_word_it_does_not_hold():
    wl = load_wordlists()
    hits = [v for v in lint_text("The zorptitude is high.", wl=wl) if v.rule == "W1"]
    assert hits, "an invented word must not pass the committed baseline"


def test_the_baseline_accepts_the_words_rule_16_prescribes():
    # "Warning:" and "Caution:" are the two alert words the specification
    # requires. The aerospace baseline has neither, so domain_words.txt adds
    # them; without that line the linter would fail its own rule.
    wl = load_wordlists()
    assert "warning" in wl.domain_words
    assert "caution" in wl.domain_words


def test_a_dictionary_path_can_still_override_the_baseline(tmp_path, monkeypatch):
    path = tmp_path / "approved.txt"
    path.write_text("# comment\nzorptitude\n", encoding="utf-8")
    monkeypatch.setenv("ORACLE_STE_WORDLIST", str(path))
    wl = load_wordlists()
    assert "zorptitude" in (wl.approved or set())
    assert wl.approved_source == str(path)


def test_a_phrase_entry_is_kept_whole():
    # The baseline holds phrases such as "ask for" and "in progress". Splitting
    # them on whitespace invented two words the wordset never approved, and the
    # loader lost 18 real entries that way.
    wl = load_wordlists()
    assert "ask for" in (wl.approved or set())
    assert "in progress" in (wl.approved or set())


def test_an_empty_override_does_not_silently_disable_w1(tmp_path, monkeypatch):
    # A present-but-empty file used to read as "no dictionary" and switch W1
    # off without a word. An empty file is a mistake, so it must not disable it.
    empty = tmp_path / "approved.txt"
    empty.write_text("", encoding="utf-8")
    monkeypatch.setenv("ORACLE_STE_WORDLIST", str(empty))
    wl = load_wordlists()
    assert wl.approved is not None


# ── the vendored baseline stays honest ───────────────────────────────────────


def test_the_baseline_is_the_vendored_openste_wordset_not_a_hand_typed_list():
    # "Generated" has to mean generated. If approved_words.txt is ever hand
    # edited, this fails and names the command that rebuilds it.
    wordlists = pathlib.Path(LINT_PATH).with_name("wordlists")
    vendor = json.loads((wordlists / "vendor" / "openste.json").read_text(encoding="utf-8"))
    expected = set()
    for entry in vendor["words"]:
        if entry.get("wordstatus") != "approved":
            continue
        for key in ("title", "plural"):
            word = (entry.get(key) or "").strip().lower()
            if word:
                expected.add(word)

    generated = {
        line.strip().lower()
        for line in (wordlists / "approved_words.txt")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip() and not line.startswith("#")
    }
    assert expected == generated, (
        "approved_words.txt has drifted from the vendored wordset; "
        "run python tools/build_ste_wordlists.py. "
        f"only in the wordset: {sorted(expected - generated)[:5]}; "
        f"only in the file: {sorted(generated - expected)[:5]}"
    )
    assert expected <= set(load_wordlists().approved or set())


def test_the_domain_extension_is_justified_and_small():
    """A project word list must not grow until the rule means nothing.

    Two caps, both deliberate. The list exists to cover gaps in an aerospace
    baseline, so most of it is domain nouns and ordinary English the baseline
    omits. If it ever reaches a few hundred entries the baseline is being
    replaced by a private dictionary, and W1 stops being checkable.
    """
    wl = load_wordlists()
    assert len(wl.domain_words) < 200, (
        f"domain_words.txt has {len(wl.domain_words)} entries; the baseline is "
        "meant to carry the common English, not be replaced by it"
    )


def test_every_domain_word_is_absent_from_the_baseline():
    """A word the baseline already approves does not belong in the extension."""
    wl = load_wordlists()
    overlap = sorted(wl.domain_words & (wl.approved or set()))
    assert not overlap, f"these are already approved, so they are not gaps: {overlap}"


def test_alternatives_power_the_w1_suggestion():
    # "whilst" is not in the baseline and the baseline maps it to "while", so
    # rejecting it must come with the replacement attached. A rejection with no
    # suggestion is the finding a reviewer has to research by hand.
    wl = load_wordlists()
    assert "whilst" in wl.alternatives and wl.alternatives["whilst"] == "while"
    hits = lint_text("The system whilst the valve is closed.", wl=wl)
    suggestions = {
        v.message.split("'")[1].lower(): v.suggestion
        for v in hits
        if v.rule == "W1"
    }
    assert suggestions.get("whilst") == "while"

def test_a_two_character_code_is_a_code_not_an_abbreviation():
    """G1 and X2 are gate and market ids.

    CODE_SHAPE used to need three or more characters, so both were judged as
    abbreviations and the linter told a reader to spell out a gate id. The test
    is the digit, not the length: no abbreviation in this report carries one.
    """
    for text in ("The G1 gate failed.", "The 1X2 model must be more than 50 percent."):
        fired = {v.rule for v in lint_text(text, wl=load_wordlists()) if v.severity == "error"}
        assert "N1" not in fired, text
        assert "W1" not in fired, text


def test_a_capitalised_word_is_not_treated_as_a_code():
    """The other half of the fix: a name is not a booking code.

    Before the digit requirement, CODE_SHAPE matched any capitalised run of three
    or more letters, which is why ORACLE and DQS were quietly exempt from N1.
    """
    assert not rules.CODE_SHAPE.match("ORACLE")
    assert not rules.CODE_SHAPE.match("DQS")
    assert rules.CODE_SHAPE.match("G1")
    assert rules.CODE_SHAPE.match("X2")
    assert rules.CODE_SHAPE.match("SR:1234")


def test_a_product_name_needs_no_expansion():
    """ORACLE is coined, so there is no full term to write out first."""
    wl = load_wordlists()
    fired = {v.rule for v in lint_text("ORACLE did not select this market.", wl=wl)
             if v.severity == "error"}
    assert "N1" not in fired


def test_an_abbreviation_still_needs_the_definition_form():
    """EV is approved as a word, so W1 is satisfied, but it stands for a term.

    This is the distinction the two lists exist to keep, and it is the whole
    reason abbreviations.txt was split out of technical_names.txt.
    """
    wl = load_wordlists()
    bare = {v.rule for v in lint_text("The EV is 0.05 for each unit.", wl=wl)
            if v.severity == "error"}
    defined = {v.rule for v in lint_text("The expected value (EV) is 0.05.", wl=wl)
               if v.severity == "error"}
    assert "N1" in bare
    assert "N1" not in defined


def test_every_abbreviation_is_also_a_glossary_term_or_a_market_name():
    """Each abbreviation the linter accepts needs an explanation somewhere.

    The pairing is the reason abbreviations.txt can exist at all: the report is
    allowed to print EV because the Glossary panel says what it means.
    """
    wl = load_wordlists()
    panel = _glossary_definitions()
    market_names = {"AH", "DC", "DNB", "O/U", "SOT"}
    missing = sorted(
        a.upper()
        for a in wl.abbreviations
        if a.upper() not in panel and a.upper() not in market_names
    )
    assert not missing, f"accepted but never explained: {missing}"


def test_the_two_word_lists_do_not_overlap():
    """A name listed in both files would get the weaker treatment silently."""
    wl = load_wordlists()
    overlap = sorted(wl.abbreviations & wl.technical_names)
    assert not overlap, f"listed twice, so the abbreviation rule is skipped: {overlap}"


def _glossary_definitions() -> set[str]:
    """The uppercase abbreviations the Glossary panel introduces in brackets."""
    import importlib.util
    import pathlib
    import sys

    repo = pathlib.Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(repo / "packages" / "runtime" / "scripts"))
    spec = importlib.util.spec_from_file_location(
        "ste_glossary", repo / "packages" / "runtime" / "scripts" / "ste_glossary.py"
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ste_glossary"] = mod
    spec.loader.exec_module(mod)

    found: set[str] = set()
    for _term, code in mod.TERMS:
        for match in re.finditer(r"\(([A-Z][A-Z0-9]{0,3})\)", mod.ste_phrase.phrase(code, {})):
            found.add(match.group(1))
    for term, _code in mod.TERMS:
        if term.isupper():
            found.add(term)
    return found
