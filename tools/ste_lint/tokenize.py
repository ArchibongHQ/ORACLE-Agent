"""Sentence and word splitting for the STE linter.

Two jobs, in order:

1. ``sentences(text)`` splits prose into sentences without cutting inside a
   decimal (``7.4``), a multi-word technical name (``Asian Handicap``), an
   abbreviation (``H2H``, ``No.``) or the ``X v Y`` match-name form.

2. ``words(sentence, protected)`` walks one sentence and yields tokens with
   their spans, keeping decimals, protected names and hyphenated names whole.
   Sentence punctuation is never glued to a word, so ``points.`` tokenizes as
   ``points`` and every lexical rule can match it.

Both work on plain ``str``. ``lint.lint_html`` hands them the text of a single
DOM text node, so no markup ever reaches this module.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# A sentence ends at . ! or ? followed by whitespace. The abbreviation check
# below is what keeps "No. 3" whole.
_SENTENCE_END = re.compile(r"[.!?][\"')\]]*\s+")

# Punctuation that may trail a word. Stripped from the token, kept out of the
# word itself, so lookups against the word lists behave.
_TRAILING_PUNCT = ".,;:!?\"')]"

# Never split on the dot of an abbreviation or an initial.
_ABBREVIATIONS = frozenset(
    """
    e.g i.e etc vs no fig approx mr mrs ms dr prof st jr sr
    """.split()
)

# The ordinal has to be matched before the number, or "1st-half" lexes as the
# number "1" and the word "st-half", and W1 then tells a developer to approve a
# word that does not exist. An ordinal is a digit and a suffix, and it is one
# unit, so it comes back as a Token with the same shape as any other word:
# every rule then judges it the way it judges a word. It is not a number to N1,
# which looks for spelled-out numbers and units glued to digits, and it is not a
# spelled number to W1, which starts from a letter.
_TOKEN_RE = re.compile(
    r"""
      (?P<ordinal> \d+(?:st|nd|rd|th) )             # 1st  2nd  3rd  4th
    | (?P<number>  [-+]?\d+(?:[.,]\d+)* )            # 7.4  1.52  1,234  -2.0
    | (?P<word>    [^\W\d_][\w'\u2019\-]* )          # model  don't  head-to-head
    | (?P<symbol>  [^\s]+ )                          # anything else, e.g. +0.5
    """,
    re.VERBOSE | re.UNICODE,
)

# A protected name may contain an "N" placeholder for the line or the specifier,
# e.g. "over N.N" and "asian handicap N.N". Those entries compile to a regex
# that accepts an optional sign and any number in each N slot. The capture
# group makes str.split() return the slots alongside the literal segments, and
# the word boundaries keep the letter n inside "asian" or "insufficient" from
# being mistaken for a slot.
_PLACEHOLDER = re.compile(r"\b(N(?:\.N)*)\b", re.IGNORECASE)
_NUM_SLOT = r"[-+]?\d+(?:\.\d+)?"


@dataclass(frozen=True)
class Sentence:
    """One sentence and where it sits in the text it came from."""

    text: str
    start: int
    end: int


@dataclass(frozen=True)
class Token:
    """One word-like unit and where it sits in the sentence it came from."""

    text: str
    start: int
    end: int
    label: bool = False

    @property
    def lower(self) -> str:
        return self.text.lower()


def _is_abbreviation(chunk: str) -> bool:
    """True when a trailing dot belongs to an abbreviation, not a sentence end."""
    bare = chunk.rstrip(".!?")
    if not bare:
        return False
    if bare.lower() in _ABBREVIATIONS:
        return True
    # A single capital, as in "A." or an initial.
    return len(bare) == 1 and bare.isupper()


def sentences(text: str) -> list[Sentence]:
    """Split ``text`` into sentences. Never raises; empty input gives []."""
    if not text.strip():
        return []
    out: list[Sentence] = []
    pos = 0
    for match in _SENTENCE_END.finditer(text):
        head = text[pos : match.start()]
        parts = head.split()
        if parts and _is_abbreviation(parts[-1]):
            continue
        out.append(Sentence(text[pos : match.start() + 1].strip(), pos, match.start() + 1))
        pos = match.end()
    tail = text[pos:]
    if tail.strip():
        out.append(Sentence(tail.strip(), pos, len(text)))
    return out


def build_protected_matcher(protected) -> re.Pattern | None:
    """Compile the protected names into one longest-first alternation.

    ``protected`` may hold plain names (``asian handicap``) and names with a
    digit placeholder (``over N.N``). Returns None when there is nothing to
    protect, so the hot path pays nothing.
    """
    if not protected:
        return None
    names = sorted((p for p in protected if " " in p or "-" in p), key=len, reverse=True)
    patterns = []
    for name in names:
        # Escape each literal word, then swap each placeholder for a number
        # slot. Escaping first would turn the dot in "N.N" into "\." and the
        # placeholder would no longer be findable, and re.escape turns a space
        # into "\ ", which would collide with the separator below.
        pattern = r"\s+".join(
            _NUM_SLOT
            if _PLACEHOLDER.fullmatch(part)
            else r"\s+".join(re.escape(word) for word in part.split())
            for part in _PLACEHOLDER.split(name)
            if part.strip()
        )
        patterns.append(pattern)
    if not patterns:
        return None
    return re.compile(r"(?<!\w)(?:" + "|".join(patterns) + r")(?!\w)", re.IGNORECASE)


def words(sentence: str, protected=frozenset()) -> list[Token]:
    """Split one sentence into tokens.

    ``protected`` holds lowercased multi-word, hyphenated or digit-placeholder
    technical names. Each becomes a single token, so "Over 2.5" and
    "head-to-head" count as one word and never trip a length limit. Sentence
    punctuation is stripped from the token text and from its span.

    An ordinal is one token, so "1st-half" is the ordinal "1st" and the word
    "half" rather than the number "1" and the word "st-half".
    """
    if isinstance(protected, re.Pattern):
        matcher = protected
    else:
        matcher = build_protected_matcher(protected)
    tokens: list[Token] = []
    pos = 0
    length = len(sentence)
    while pos < length:
        if sentence[pos].isspace():
            pos += 1
            continue
        if matcher is not None:
            hit = matcher.match(sentence, pos)
            if hit:
                tokens.append(Token(hit.group(), pos, hit.end()))
                pos = hit.end()
                continue
        hit = _TOKEN_RE.match(sentence, pos)
        if hit is None:  # pragma: no cover - the symbol branch catches the rest
            pos += 1
            continue
        raw = hit.group()
        start = hit.start()
        if (raw[:1].isdigit() or raw[:1] in "+-") and hit.lastgroup != "ordinal":
            # A number or a symbol keeps every character, including a sign. An
            # ordinal is the one digit-led token that does not: it is a word with
            # a digit in front of it, so it falls through to the word branch and
            # gives up its trailing punctuation, as "1st." must.
            tokens.append(Token(raw, start, hit.end()))
            pos = hit.end()
            continue
        stripped = raw.rstrip(_TRAILING_PUNCT)
        if stripped:
            end = start + len(stripped)
            # STE prescribes an alert label in the form "Warning: do ...". The
            # label belongs to the sentence but is not its subject, so it is
            # marked here and the subject rules skip it. The colon is not part
            # of the word pattern, so it is read from the source text.
            is_label = not tokens and end < len(sentence) and sentence[end] == ":"
            tokens.append(Token(stripped, start, end, is_label))
        # else: pure punctuation carries no word, so it is not a token. The
        # sentence splitter already used it to find the boundary.
        pos = hit.end()
    return tokens


def word_count(text: str, protected=frozenset()) -> int:
    """Number of tokens across every sentence, which is what the limits count."""
    matcher = protected if isinstance(protected, re.Pattern) else build_protected_matcher(protected)
    total = 0
    for sentence in sentences(text):
        total += len(words(sentence.text, matcher))
    return total
