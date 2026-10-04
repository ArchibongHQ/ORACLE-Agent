"""Tag every visible text node in the rendered report with its STE kind.

The renderer emits the document as one large f-string, so threading a
``data-ste`` argument through three hundred call sites would touch almost every
line for no benefit. Instead this walks the finished document once and stamps
each element that actually outputs text.

The tag is what the linter reads to decide which rules apply:

    data-ste="prose"   sentences the reader parses. All rules apply.
    data-ste="label"   headings, column headers, chips. Word rules only, because
                       a heading is not a sentence and the sentence-length limit
                       would be measuring the wrong thing.
    data-ste="data"    numbers, odds, codes, market names, team names. Not
                       linted. These are values, not prose.
    data-ste="quote"   text ORACLE did not write: news headlines, scraped
                       commentary. Not linted, because rewriting someone else's
                       sentence would misattribute it.

An untagged node is an error rather than a default, so classification is
deliberately strict: anything the classifier cannot place becomes ``prose``,
which is the direction that produces a finding to investigate. A node wrongly
called prose is noise a reviewer dismisses once. A node wrongly left alone is a
gap nobody sees.

Stamping is idempotent. An element that already carries the attribute keeps it,
so this can run over a partly-tagged document.
"""
from __future__ import annotations

import html
import re

STE_ATTR = "data-ste"

# Payload, not prose. Text inside these is never reader-visible words.
NON_PROSE_TAGS = frozenset(
    {"script", "style", "head", "meta", "link", "title", "noscript", "template"}
)
# Elements whose content is CDATA, not markup. Everything between the open and
# close tag of one of these is text a script or a stylesheet parses, and any
# "<tag>" in there is a string literal rather than an element. They are handled
# separately from the rest of NON_PROSE_TAGS because head contains real markup
# (script, style, meta) that still has to be stepped over correctly, whereas
# these must be copied through byte for byte.
RAW_TEXT_TAGS = frozenset({"script", "style", "title", "textarea"})
VOID_TAGS = frozenset(
    {"br", "hr", "img", "input", "source", "col", "area", "base", "wbr"}
)

# Elements that are labels by construction: a heading or a column header is not
# a sentence, and treating it as one produces a wall of false positives.
LABEL_TAGS = frozenset(
    {"h1", "h2", "h3", "h4", "h5", "h6", "th", "summary", "caption", "legend", "label"}
)

# Elements that hold a value by construction.
DATA_TAGS = frozenset({"td", "code", "samp", "kbd", "var", "output", "time"})

# Class-name signals the renderer already uses.
QUOTE_CLASS = re.compile(r"\b(fr-news-row|fr-news-more|fr-commentary|slip-leg|quote)\b")
# The source line inside a quote is OUR sentence, so it must not inherit the
# quote kind. It is matched first, before the class-prefix rules below.
QUOTE_SRC_CLASS = re.compile(r"\bfr-commentary-src\b")

# [2026-10-02 STE] fr-market-row, fr-meta and fr-gap were missing here, and the
# cost was large. A price list is not prose:
#
#   <div class="fr-market-row">O/U 1.5: <span class="fr-meta">O 1.47 / U 2.75
#   <div class="fr-market-row">1X2 from 1 to 5 minute <span class="fr-meta">
#   <span class="fr-gap">xG prior</span>
#
# All of it fell through to prose, and 33k W1 findings came from the market
# catalogue and the gap-field names. These are values and field names, so they
# are data. fr-rawstats-row is here for the same reason: its leading span is a
# label and everything after it is a price.
DATA_CLASS = re.compile(
    # The tp- prefix is a negative lookahead so tp-flag survives to LABEL_CLASS:
    # a green-flag chip ("Balanced") is a badge carrying reader-facing words, and
    # data gets no rules at all, which would hide a banned word in it.
    r"\b(tp-(?!flag)|fr-raw|audit-|gap-|badge|cell|num|corr|odds|ev-|delta|streak|"
    r"rank|score-|stat-|json|pre|raw|hl-row|fr-fixture-name|"
    r"fr-market-row|fr-market|fr-meta|fr-gap|fr-rawstats-row|"
    # fr-qc-ev holds a gate's evidence line: "pHome+pDraw+pAway = 0.302+0.270+
    # 0.428 = 1.000" and "EV=(0.738x1.37)-1=0.0108". That is an engine diagnostic,
    # a value the owner reads to check the arithmetic, not a sentence ORACLE
    # wrote. It is monospaced in the stylesheet for the same reason. Data.
    r"fr-qc-ev"
    # [2026-10-03] The rest of the engine-diagnostic furniture. Each line below
    # is a value, a name or a price list; none of them is a sentence, so each
    # was being linted as one and every fragment word was a false positive.
    #   fr-protocol  "PROTOCOL env=2.25 | band=in | h2h=R2_VOLATILE |
    #                VL-7=BTTS-banned | ship>=0.55" — the gate trail, key=value.
    #   fr-ou        "O/U 1.5: 81/19 O/U 2.5: 58/42" — de-vig over/under prices.
    #   fr-stats-row "H 1.00/1.50 | A 0.50/1.50" — home/away scraped stat pair.
    #   fr-sample    "sample n=1 / 1" — the sample sizes behind a rate.
    #   fr-tier      "2. Division A" / "Int. Friendly Games" — league tier and
    #                league name, both printed verbatim from the payload.
    #   stake-note   "stake 0.50% (cap 0.5%)" — the stake number and its cap.
    #   occam-note   "Occam −12pp (variable-count)" — a penalty in points.
    #   settle-note  "⚖ Split at 90 minutes." — the settlement rule as a code
    #                table value; it is printed from SETTLEMENT, one of a fixed
    #                set of clauses, not authored per fixture.
    #   fr-extra     a <details> wrapper whose <summary> is a bare payload key
    #                (see BARE_FIELD_NAME) around a JSON dump.
    #   fr-extra-pre the pretty-printed JSON itself. Never reader-visible words.
    #   fr-raw-details  the <details> wrapper for a raw block. Its own summary is
    #                "All markets from the scrape (412)" / "Raw scrape data,
    #                nothing omitted" — a caption, and its rows carry values.
    #   tp-mkt       "Over 2.5 Goals" / "Home/Away & Over 2.5" — the market name
    #                the engine picked, verbatim from the payload.
    #   fr-val       a price row: market name, odds, EV and model probability in
    #                one line. A price list, by construction.
    #   tp-rawstat   "recentGoals home scored_avg 2.4" — an evidence list row:
    #                a field path plus its value.
    #   comp-note    "➕ Companion: Over 2.5 Goals @ 1.90 · EV +3.2% · model
    #                54.1%" — the second market's price on the same fixture.
    #   fr-insufficient-stamp  "INSUFFICIENT — not captured in scrape" — an
    #                absent-data marker, one of a fixed set of stamps.
    #   fr-status    "ok" / "partial" — the capture status, a single token.
    #   fr-rawodds   "Full scraped odds" plus its rows: the odds catalogue.
    #   fr-glossary-term  "Expected value" — a term being defined. It is the
    #                left-hand cell of a definition row.
    #
    # fr-sel is here only in its non-muted form. The same class carries both a
    # price row ("BEST SELECTION: Over 2.5 Goals @ 1.90 — EV +3.2%, model
    # 54.1%") and, in its muted variant, the phrasebook verdict sentence
    # ("ORACLE did not select a market for this match."). The negative lookahead
    # matches only the price-row variant and leaves the sentence to prose.
    #
    # fr-ce is deliberately NOT here either. It holds a real sentence ("0
    # bookmakers checked, 2 agreed with the selection.") next to bare values, so
    # the class as a whole cannot be data.
    r"|fr-sel\b(?! muted)"
    r"|fr-protocol|fr-ou|fr-stats-row|fr-sample|fr-tier|stake-note"
    r"|occam-note|settle-note|fr-extra|fr-extra-pre|fr-raw-details|tp-mkt"
    r"|fr-val|tp-rawstat|comp-note|fr-insufficient-stamp|fr-status"
    r"|fr-rawodds|fr-glossary-term|"
    # A league-group name in the board-policy census: "Premier League 2". The
    # trailing digit, followed by the paragraph's own full stop, read as a
    # sentence, so rule G4 asked a competition name for a finite verb.
    r"fr-census-val|fr-census-line|"
    # veto-text  a Veto Census row quoting the engine's own veto string
    #            verbatim ("half-total lacks fixture scoring basis"). Plan
    #            section 3.1 keeps those strings for the census, so they are
    #            engine words, not sentences ORACLE wrote, and a veto string is
    #            a fragment - exactly what G4 rejects. Data, like fr-qc-ev.
    # veto-cat   the category name beside it ("min-edge bar"). A label, so W1
    #            and J1 still run on it. The word rules do not reach data.
    r"veto-text)\b"
)
LABEL_CLASS = re.compile(
    # fr-flag and tp-flag are the green-flag chips: "Low-corner fixture
    # (5.4/match)" and "Balanced". A chip is a badge, not a sentence — but it is
    # a badge carrying reader-facing words, so label (word rules) rather than
    # data (no rules) is the honest kind: a banned word in a chip is still
    # reader-visible and worth finding.
    # fr-h2h is the head-to-head caption ("↔ Home won 4 of the last 6"), fx-link
    # is the "analysis ↓" jump link, and fr-glossary-term is the defined term in
    # a glossary row ("Expected value"). fr-rawstats-label was already here.
    r"\b(chip|tag|label|verdict|risk-|flag-|class|fr-rawstats-label"
    r"|fr-flag|tp-flag|fr-h2h|fx-link|fr-glossary-term|"
    # veto-cat  the Veto Census category name. See veto-text above: the string
    #           beside it is data, this is a label, and the two classes are on
    #           different elements for exactly that reason.
    r"veto-cat)\b"
)

# A node holding only one of these is data whichever element encloses it.
VALUE_ONLY = re.compile(
    r"""^\s*(
          [\u2014\u2013-]+                                  # an em dash, the absent marker
        | [+~-]?\d[\d.,:]*\s*%?                       # a number, signed, a percent
        | \d{1,2}[:.]\d{1,2}                          # a clock or a score
        | [A-Z][A-Z0-9]*(?:[-_/][A-Z0-9]+)+          # VL-5, G1, x-1
        | [A-Z0-9]{3,}                                # ABC123, INSUFFICIENT
        | [+-]\d+(?:\.\d+)?                           # an Asian Handicap line
        | [+\u2212-]\s*\d+(?:\.\d+)?\s*Goals?
    )\s*$""",
    re.VERBOSE,
)

# A market name is a technical name, so it is data, not prose. These are the
# names the report prints verbatim from the engine, with the specifier the
# bookmaker uses.
MARKET_NAME = re.compile(
    r"""^\s*(
          (?:Over|Under)\s+\d+(?:\.\d+)?
        | Over/Under
        | (?:Asian\s+Handicap|AH)\s*[+\u2212-]?\s*\d+(?:\.\d+)?
        | (?:Double\s+Chance|DC)\s*(?:1X2|12|1X|X2)?
        | (?:Draw\s+No\s+Bet|DNB)
        | BTTS\s*(?:Yes|No)?
        | (?:Corners?|Shots?|Cards?)\s*[-+]?\s*(?:Over|Under)\s*\d+(?:\.\d+)?
        | Goals?\s+Only
        | Full\s+Board
        | BetBuilder
        | (?:1st|first)[-\s]?half\s*(?:Over|Under)\s*\d+(?:\.\d+)?
        | (?:2nd|second)[-\s]?half\s*(?:Over|Under)\s*\d+(?:\.\d+)?
        | Over/Under\s+\d+(?:\.\d+)?
        | [A-Z][\w]*(?:\s+[A-Z][\w]*){0,3}       # a Proper Noun: a team name
    )\s*$""",
    re.VERBOSE,
)

# Signals that a node is a sentence rather than a fragment.
SENTENCEY = re.compile(r"[.!?]")

# ── [2026-10-03] Content-shape predicates ─────────────────────────────────────
# These classify by the SHAPE of the text rather than by the element or class
# that holds it. They exist because the same element legitimately holds both a
# price row and a real sentence (fr-sel, fr-ce), and because the scrape dump
# carries field names that appear in elements with no distinctive class.
#
# They are deliberately checked BELOW the LABEL_TAGS branch in classify(). A
# heading or column header is a label by construction, and <th> cells hold short
# strings like "Model" and "Δ". Hoisting any of these above that branch would
# sweep every column header into data and stop word rules applying to headings.
#
# Each one requires the absence of sentence punctuation, because that absence is
# what makes the shape decisive: a real sentence in this report ends in a full
# stop, so it can never satisfy any of them.

# A run of key=value pairs, e.g. "PROTOCOL env=2.25 | band=in | ship>=0.55".
# Decisive because no prose in this report contains "=": an equals sign only
# appears where a machine printed an assignment. Two pairs are required, so a
# lone "x = 5" quoted inside a sentence is not swept up. The negative lookahead
# rejects any node carrying sentence punctuation, which is what a sentence in
# this report always has.
KEY_VALUE_RUN = re.compile(
    r"^(?![^.!?]*[.!?])"                            # no sentence punctuation
    r".*\b[\w.\[\]/+-]{2,}=[^=]"                    # a key=value pair
    r".*[|;]\s*[\w.\[\]/+-]{2,}=[^=]"                # and a second one
)

# Ends on a number, optionally with a unit and a closing bracket: "recentMD boxes
# 10", "O/U home over25_pct 0.913". Decisive because the trailing number is the
# value the node exists to show. A real sentence ends in a full stop, so the
# no-punctuation lookahead can never let one match.
TRAILING_NUMBER = re.compile(
    r"^(?![^.!?]*[.!?])"            # no sentence punctuation anywhere
    r"\S.*\d\s*[%a-zA-Z/]*\s*\)?\s*$"  # ENDS on a digit, unit and bracket optional
)

# A MULTI-HUMP camelCase token: "recentMatchDetails",
# "rawFixturesFullDataRendered", "modelMarketDiff". The multi-hump requirement is
# load-bearing. A single hump such as "xG" or "npxGF" is a legitimate technical
# name the report writes inside prose ("the xG for both sides"), so matching it
# would strip real sentences. Two or more humps means the token is a JSON field
# name from the scrape dump, which the report never writes in a sentence. The
# no-punctuation guard also keeps the meta paragraph that names the file path
# "sportybet_today.json" as prose, since that token is snake_case rather than
# camelCase.
IDENTIFIER = re.compile(
    r"^(?![^.!?]*[.!?])(?=[^\n]*\b[a-z]{2,}[A-Z][a-z]+[A-Z][A-Za-z0-9]*\b).+$"
)

# A <summary> whose entire text is ONE lower-case token: "teamProfiles" inside a
# scrape-dump details block. Decisive because real headings start upper case —
# "Audit", "Glossary", "Checked values (4/5 pass)" — and that capital is exactly
# what separates a heading from a payload key.
BARE_FIELD_NAME = re.compile(r"^[a-z][a-zA-Z0-9]{2,}$")

_TAG = re.compile(r"<(/?)([a-zA-Z][\w:-]*)((?:\"[^\"]*\"|'[^']*'|[^>\"'])*?)(/?)>")
_ATTR = re.compile(r"""([\w:-]+)\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)""")

# fr-lead  the lead sentence of a panel. A <p> holding several sentences of our
#           own prose, with values in <b> children. Without a class of its own it
#           is judged on its FIRST text slice - "of them are strong. A blind
#           spot needs..." - because the numbers in <b> split it, so a whole
#           prose paragraph was linted as a label and only the word rules ran on
#           it. Naming the class makes it prose, which is what it is.
LABEL_CLASS_EXTRA = "fr-lead"

# A quoted attribute value must survive a re-emit unchanged, so the attribute
# parser is deliberately simple and re-emits from the captured raw slice instead
# of reconstructing quotes.


def _parse_attrs(raw: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for match in _ATTR.finditer(raw):
        value = match.group(2)
        if value[:1] in ("\"", "'"):
            value = value[1:-1]
        out[match.group(1)] = value
    return out


def _parent_kind(stack) -> str:
    """The kind a child should inherit from the element around it.

    Two sources, in order. First the parent's already-decided kind. Failing
    that, the parent's CLASS, because a parent's own text often sits inside the
    child: for `<p class="fr-val"><b>Builder 1 (2 legs)</b></p>` the paragraph
    has not been classified when the bold is reached, since the bold holds the
    only text. Its class is an explicit statement of intent, so it is read
    directly rather than waiting for a text node that will never come.

    Only "data" and "quote" are inherited. A prose parent teaches nothing,
    because a child with real sentences in it must be judged on those.
    """
    for frame in reversed(stack[:-1]):
        if frame.kind in ("data", "quote"):
            return frame.kind
    for frame in reversed(stack[:-1]):
        classes = frame.attrs.get("class", "")
        if QUOTE_SRC_CLASS.search(classes):
            continue
        if QUOTE_CLASS.search(classes):
            return "quote"
        if DATA_CLASS.search(classes):
            return "data"
    return ""


def classify(
    tag: str, attrs: dict[str, str], text: str, parent_kind: str = ""
) -> str:
    """Decide one element's kind. Stricter means prose.

    `parent_kind` is the kind already decided for the enclosing element. A
    child with no class of its own inherits it, because a child of a value is
    part of that value: `<p class="fr-val"><b>Builder 1 (2 legs)</b></p>` is a
    price row, and the bold label inside it is part of the price row rather than
    a sentence in its own right. Without this the bold was judged as prose and
    rule G4 asked it for a finite verb.

    Inheritance is deliberately one-way. A parent never becomes data because a
    child is, and a quote parent still forces quote, because text we did not
    write must not be linted whichever element it sits in.
    """
    if tag in NON_PROSE_TAGS or tag in VOID_TAGS:
        return ""
    existing = attrs.get(STE_ATTR)
    if existing:
        return existing
    if tag == "blockquote":
        return "quote"

    classes = attrs.get("class", "")
    if QUOTE_SRC_CLASS.search(classes):
        return "prose"
    if QUOTE_CLASS.search(classes):
        return "quote"
    if DATA_CLASS.search(classes):
        return "data"
    # Inheritance comes AFTER every explicit class check above, so an element
    # that names its own kind always wins. The source line inside a quote is the
    # one case that matters: it sits in a quote, and it is ORACLE's own sentence,
    # so it must stay prose and stay linted. Checking inheritance first would
    # have made it a quote and silently stopped the linter reading it.
    if parent_kind in ("data", "quote") and not classes:
        return parent_kind
    if LABEL_CLASS.search(classes):
        # [2026-10-03] A chip can hold a real sentence. The green-flag chips
        # carry scraped sentences verbatim: "Roma haven't won any of their last
        # 3 games against Barcelona." Judging that as a label would stop the
        # grammar rules running on a sentence, which is the same error as
        # judging a <h2> sentence a label. Chips that are badges ("Balanced",
        # "Low-corner fixture (5.4/match)") have no sentence punctuation and stay
        # labels.
        return "prose" if looks_like_prose(text) else "label"
    if tag in DATA_TAGS:
        return "data"
    if tag in LABEL_TAGS:
        # A heading can hold a real sentence. Judging it as a label would let a
        # long sentence through untouched, which is the worse error.
        #
        # A <summary> is the one exception worth carving out here, and only when
        # its whole text is one lower-case token. A <details> summary that names
        # a JSON payload key ("teamProfiles") is a field name, not a heading, and
        # the real headings that share the element all start upper case.
        if tag == "summary" and BARE_FIELD_NAME.match(text.strip()):
            return "data"
        return "prose" if looks_like_prose(text) else "label"
    # [2026-10-03] Content shapes, checked after the label branch on purpose: a
    # <th> column header is short and would satisfy none of these, but hoisting
    # them above would reclassify every header as data. Each requires the absence
    # of sentence punctuation, so a genuine sentence always falls through to
    # prose below.
    if KEY_VALUE_RUN.match(text):
        return "data"
    if TRAILING_NUMBER.match(text):
        return "data"
    if IDENTIFIER.match(text):
        return "data"
    if VALUE_ONLY.match(text) or MARKET_NAME.match(text):
        return "data"
    if SENTENCEY.search(text):
        return "prose"
    # No full stop, not a bare value: a short heading or a chip label. Anything
    # longer than a label's worth of words is prose the reader has to parse.
    if LABEL_CLASS_EXTRA in classes:
        # Named above as a panel's lead sentence. Checked AFTER SENTENCEY so a
        # panel whose lead happens to end in a full stop is still prose on the
        # sentence test, and before the word-count fallback so a long lead is
        # prose even without terminal punctuation.
        return "prose"
    return "label" if len(text.split()) <= 8 else "prose"


def looks_like_prose(text: str) -> bool:
    """True when the text reads as a sentence the rules should judge.

    Used to demote a heading that is really a sentence. "ORACLE — Top 50 Value
    Picks" is a title; "No other market for this match has more agreement" is
    prose that happens to sit in a <b>. A lower-case function word or a finite
    verb is the signal, because neither appears in a real title.
    """
    # [2026-10-03] classify() is handed the RAW slice of the document, so an
    # apostrophe arrives as "&#x27;" and "haven't" would tokenise as
    # ["haven", "x", "t"] with no finite verb in it. That silently demoted real
    # sentences to labels — the scraped green flags are the visible case. The
    # entities are decoded first so the verb is the verb.
    stripped = html.unescape(text).strip()
    if not stripped or not SENTENCEY.search(stripped):
        return False
    words = re.findall(r"[A-Za-z']+", stripped.lower())
    if not words:
        return False
    return any(word in FINITE_VERBS for word in words)


# A clause needs a verb, not just a function word. "Why This Market?" is a
# column header that happens to contain a demonstrative; it is not a sentence.
# Checking for a verb is what tells the two apart.
FINITE_VERBS = frozenset(
    """
    is are was were be been being am
    has have had do does did can could must shall should will would may might
    select selects selected choose chooses chose
    show shows showed state states stated
    need needs needed count counts counted
    come comes came go goes went find finds found
    give gives gave use uses used make makes made
    fail fails failed pass passes passed
    include includes included exclude excludes excluded
    write writes wrote record records recorded
    compare compares compared rank ranks ranked
    sort sorts sorted deliver delivers delivered
    produce produces produced apply applies applied
    mean means meant mean agree agrees agreed
    return returns returned start starts started
    run runs ran keep keeps kept
    not isn't doesn't don't hasn't haven't wasn't weren't
    stamped listed drawn calculated measured
    """.split()
)


class _Open:
    """One open element, with the buffer position of its start tag."""

    __slots__ = ("tag", "attrs", "kind", "index")

    def __init__(self, tag: str, attrs: dict[str, str], index: int) -> None:
        self.tag = tag
        self.attrs = attrs
        # An empty kind means "not decided yet". A payload element such as
        # <script> or <style> classifies to "" as well, so it carries a separate
        # flag: otherwise the first text inside it would be tagged prose.
        self.kind = ""
        self.index = index

    @property
    def is_payload(self) -> bool:
        return self.tag in NON_PROSE_TAGS

    @property
    def is_raw_text(self) -> bool:
        return self.tag in RAW_TEXT_TAGS

def tag_document(html: str) -> str:
    """Return the document with a data-ste attribute on every text-bearing element."""
    out: list[str] = []
    stack: list[_Open] = []
    pos = 0

    for match in _TAG.finditer(html):
        # [2026-10-03] Inside a raw-text element the scanner is looking at a
        # string literal, not markup. "<script>var x = "<p>hi</p>";</script>"
        # used to open a real <p> on the stack, and the next text node was then
        # stamped inside the script, which corrupts it. A raw-text element is
        # therefore skipped wholesale: its body and its close tag are copied
        # through untouched.
        if stack and stack[-1].is_raw_text:
            closing, tag = match.group(1), match.group(2)
            out.append(html[pos : match.end()])
            pos = match.end()
            if closing and tag == stack[-1].tag:
                del stack[len(stack) - 1 :]
            continue

        text = html[pos : match.start()]
        if text.strip() and stack and not stack[-1].is_payload:
            innermost = stack[-1]
            if not innermost.kind:
                innermost.kind = classify(
                    innermost.tag, innermost.attrs, text, _parent_kind(stack)
                )
                _rewrite(out, innermost)
        out.append(text)
        pos = match.end()
        out.append(match.group(0))
        start_index = len(out) - 1

        closing, tag, raw, self_closing = match.groups()
        if closing:
            for i in range(len(stack) - 1, -1, -1):
                if stack[i].tag == tag:
                    del stack[i:]
                    break
            continue
        if tag in VOID_TAGS or self_closing:
            continue
        stack.append(_Open(tag, _parse_attrs(raw), start_index))

    tail = html[pos:]
    if tail.strip() and stack and not stack[-1].is_payload:
        innermost = stack[-1]
        if not innermost.kind:
            innermost.kind = classify(
                innermost.tag, innermost.attrs, tail, _parent_kind(stack)
            )
            _rewrite(out, innermost)
    out.append(tail)

    return "".join(out)


def _rewrite(out: list[str], element: _Open) -> None:
    """Re-emit an element's start tag with its resolved data-ste attribute."""
    original = out[element.index]
    if f' {STE_ATTR}=' in original:
        return
    out[element.index] = original[:-1].rstrip() + f' {STE_ATTR}="{element.kind}">'
