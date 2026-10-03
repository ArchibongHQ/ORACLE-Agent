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

import re

STE_ATTR = "data-ste"

# Payload, not prose. Text inside these is never reader-visible words.
NON_PROSE_TAGS = frozenset(
    {"script", "style", "head", "meta", "link", "title", "noscript", "template"}
)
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
    r"\b(tp-|fr-raw|audit-|gap-|badge|cell|num|corr|odds|ev-|delta|streak|"
    r"rank|score-|stat-|json|pre|raw|hl-row|fr-fixture-name|"
    r"fr-market-row|fr-market|fr-meta|fr-gap|fr-rawstats-row|"
    # fr-qc-ev holds a gate's evidence line: "pHome+pDraw+pAway = 0.302+0.270+
    # 0.428 = 1.000" and "EV=(0.738x1.37)-1=0.0108". That is an engine diagnostic,
    # a value the owner reads to check the arithmetic, not a sentence ORACLE
    # wrote. It is monospaced in the stylesheet for the same reason. Data.
    r"fr-qc-ev)\b"
)
LABEL_CLASS = re.compile(
    r"\b(chip|tag|label|verdict|risk-|flag-|class|fr-rawstats-label)\b"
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

_TAG = re.compile(r"<(/?)([a-zA-Z][\w:-]*)((?:\"[^\"]*\"|'[^']*'|[^>\"'])*?)(/?)>")
_ATTR = re.compile(r"""([\w:-]+)\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)""")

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


def classify(tag: str, attrs: dict[str, str], text: str) -> str:
    """Decide one element's kind. Stricter means prose."""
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
    if LABEL_CLASS.search(classes):
        return "label"
    if tag in DATA_TAGS:
        return "data"
    if tag in LABEL_TAGS:
        # A heading can hold a real sentence. Judging it as a label would let a
        # long sentence through untouched, which is the worse error.
        return "prose" if looks_like_prose(text) else "label"
    if VALUE_ONLY.match(text) or MARKET_NAME.match(text):
        return "data"
    if SENTENCEY.search(text):
        return "prose"
    # No full stop, not a bare value: a short heading or a chip label. Anything
    # longer than a label's worth of words is prose the reader has to parse.
    return "label" if len(text.split()) <= 8 else "prose"


def looks_like_prose(text: str) -> bool:
    """True when the text reads as a sentence the rules should judge.

    Used to demote a heading that is really a sentence. "ORACLE — Top 50 Value
    Picks" is a title; "No other market for this match has more agreement" is
    prose that happens to sit in a <b>. A lower-case function word or a finite
    verb is the signal, because neither appears in a real title.
    """
    stripped = text.strip()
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

def tag_document(html: str) -> str:
    """Return the document with a data-ste attribute on every text-bearing element."""
    out: list[str] = []
    stack: list[_Open] = []
    pos = 0

    for match in _TAG.finditer(html):
        text = html[pos : match.start()]
        if text.strip() and stack and not stack[-1].is_payload:
            innermost = stack[-1]
            if not innermost.kind:
                innermost.kind = classify(innermost.tag, innermost.attrs, text)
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
            innermost.kind = classify(innermost.tag, innermost.attrs, tail)
            _rewrite(out, innermost)
    out.append(tail)

    return "".join(out)


def _rewrite(out: list[str], element: _Open) -> None:
    """Re-emit an element's start tag with its resolved data-ste attribute."""
    original = out[element.index]
    if f' {STE_ATTR}=' in original:
        return
    out[element.index] = original[:-1].rstrip() + f' {STE_ATTR}="{element.kind}">'
