"""The lint driver: plain text in, violations out; and the HTML walker.

``lint_text`` runs the sentence rules over a block of prose.
``lint_html`` walks a rendered report, reads the ``data-ste`` tag on each
element, and runs only the rules that tag allows. An untagged text node is
itself a finding, because an untagged node is a node nobody linted.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

from . import rules as R
from .rules import Violation
from .tokenize import Sentence, build_protected_matcher, sentences

WORDLISTS = pathlib.Path(__file__).with_name("wordlists")

# Nouns the noun-cluster heuristic (W5) recognises. Technical names are unioned
# in at load time, so this list only needs the connective tissue of the prose.
BASE_NOUNS = frozenset(
    """
    advantage agreement answer average basis block book bookmaker chance check
    code column condition count day detail difference disagreement effect error
    event example fact factor figure form gap goal goals group idea impact item
    job kind law level limit line list logic loss margin market match method
    model moment money month name number objective order part pattern percentage
    phase plan point problem process question range rate reason record report
    result return review risk rule sample score season section sentence series
    shape sign signal size source stake state step story style subject sum table
    team term test text time total trade trend type unit value verdict view
    warning week year
    """.split()
)


# ── word lists ──────────────────────────────────────────────────────────────


def _read_list(path: pathlib.Path) -> list[str]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.append(line)
    return out


def _read_json(path: pathlib.Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


@dataclass
class WordLists:
    """Every list the rules read, loaded once per process."""

    technical_names: frozenset[str] = frozenset()
    # Approved abbreviations. Exempt from W1 like a technical name, but still
    # held to the rule N1 definition form at first use, and each one needs a
    # Glossary entry. tools/test_glossary.py enforces the pairing.
    abbreviations: frozenset[str] = frozenset()
    technical_verbs: frozenset[str] = frozenset()
    domain_words: frozenset[str] = frozenset()
    nouns: frozenset[str] = frozenset()
    avoid: dict[str, str] = field(default_factory=dict)
    synonyms: dict[str, dict] = field(default_factory=dict)
    alternatives: dict[str, str] = field(default_factory=dict)
    approved: frozenset[str] | None = None
    approved_source: str | None = None
    matcher: object | None = None

    @property
    def protected(self) -> frozenset[str]:
        """Multi-word names the tokenizer must keep whole."""
        return frozenset(
            n.lower()
            for n in self.technical_names
            if " " in n or "-" in n
        )


def load_wordlists() -> WordLists:
    """Load the project lists plus the licensed dictionary, if it is installed.

    The dictionary is searched in this order: ``$ORACLE_STE_WORDLIST``,
    ``.ste/approved_words.txt`` in the repo root, then
    ``wordlists/approved_words.txt``. See ``wordlists/README.md``.
    """
    names = frozenset(n.lower() for n in _read_list(WORDLISTS / "technical_names.txt"))
    # Abbreviations used to share technical_names.txt. They are split out
    # because the two get opposite treatment from rule N1: a technical name is
    # coined and needs no expansion, an abbreviation stands for a term and must
    # give the term in brackets at first use. See wordlists/abbreviations.txt.
    # A test asserts the two lists do not overlap, so a name cannot be given the
    # weaker treatment by being listed twice.
    abbrevs = frozenset(a.lower() for a in _read_list(WORDLISTS / "abbreviations.txt"))
    verbs = frozenset(v.lower() for v in _read_list(WORDLISTS / "technical_verbs.txt"))
    domain = frozenset(w.lower() for w in _read_list(WORDLISTS / "domain_words.txt"))
    avoid = {
        k.lower(): v
        for k, v in _read_json(WORDLISTS / "avoid_words.json").items()
        if not k.startswith("_")
    }
    alternatives = {
        k.lower(): v
        for k, v in _read_json(WORDLISTS / "alternatives.json").items()
        if not k.startswith("_")
    }
    raw_synonyms = _read_json(WORDLISTS / "synonyms.json")
    synonyms = {
        k.lower(): {
            "variant": k,
            "canonical": v["canonical"],
            "allowed_in": [s.lower() for s in v.get("allowed_in", [])],
        }
        for k, v in raw_synonyms.items()
        if not k.startswith("_")
    }

    approved, source = _load_approved()
    names_lower = frozenset(n.lower() for n in names)
    return WordLists(
        technical_names=names_lower,
        abbreviations=frozenset(a.lower() for a in abbrevs),
        technical_verbs=verbs,
        domain_words=domain,
        nouns=names_lower | BASE_NOUNS | domain,
        avoid=avoid,
        synonyms=synonyms,
        alternatives=alternatives,
        approved=approved,
        approved_source=source,
        matcher=build_protected_matcher(
            frozenset(n.lower() for n in names if " " in n or "-" in n)
        ),
    )


def _load_approved() -> tuple[frozenset[str] | None, str | None]:
    """Find the baseline vocabulary. First match wins; see PROVENANCE.md.

    A phrase entry such as "ask for" or "in progress" is kept whole: it is one
    dictionary entry, and splitting it on whitespace would invent two words the
    wordset never approved. The tokenizer matches multi-word names separately,
    so a phrase here is harmless.
    """
    candidates = []
    env = os.environ.get("ORACLE_STE_WORDLIST")
    if env:
        candidates.append(pathlib.Path(env))
    repo_root = WORDLISTS.parent.parent.parent
    candidates.append(repo_root / ".ste" / "approved_words.txt")
    candidates.append(WORDLISTS / "approved_words.txt")
    for path in candidates:
        if not path.is_file() or path.stat().st_size == 0:
            continue
        words = frozenset(
            line.strip().lower()
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        )
        return words, str(path)
    return None, None


# ── the report ──────────────────────────────────────────────────────────────


@dataclass
class Report:
    """Violations plus the counts the caller needs to gate on."""

    violations: list[R.Violation] = field(default_factory=list)
    nodes_untagged: int = 0
    nodes_linted: int = 0
    w1_enabled: bool = True
    notes: list[str] = field(default_factory=list)

    @property
    def errors(self) -> list[R.Violation]:
        return [v for v in self.violations if v.severity == "error"]

    @property
    def warnings(self) -> list[R.Violation]:
        return [v for v in self.violations if v.severity == "warning"]

    def counts_by_rule(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for v in self.violations:
            if v.severity != "error":
                continue
            counts[v.rule] = counts.get(v.rule, 0) + 1
        return counts

    def as_dict(self) -> dict:
        return {
            "errors": len(self.errors),
            "warnings": len(self.warnings),
            "nodesLinted": self.nodes_linted,
            "nodesUntagged": self.nodes_untagged,
            "w1Enabled": self.w1_enabled,
            "notes": self.notes,
            "byRule": self.counts_by_rule(),
            "violations": [v.as_dict() for v in self.violations],
        }


# ── plain text ──────────────────────────────────────────────────────────────

# How a caller names a block of text. "procedural" and "descriptive" are STE
# sentence types; "prose", "label" and "data" are the HTML data-ste tags.
PROCEDURAL_KINDS = frozenset({"procedural"})
DESCRIPTIVE_KINDS = frozenset({"descriptive", "prose"})


def _context(sentence: Sentence, kind: str, wl: WordLists) -> R.Context:
    return R.Context(
        sentence=sentence,
        tokens=R.tokenize_sentence(sentence, wl.matcher),
        kind=kind,
        is_prose=kind in DESCRIPTIVE_KINDS,
        approved=wl.approved,
        technical_names=wl.technical_names,
        abbreviations=wl.abbreviations,
        technical_verbs=wl.technical_verbs,
        domain_words=wl.domain_words,
        alternatives=wl.alternatives,
        protected=wl.protected,
        protected_matcher=wl.matcher,
        nouns=wl.nouns,
        avoid=wl.avoid,
        synonyms=wl.synonyms,
    )


def lint_text(
    text: str,
    kind: str = "descriptive",
    wl: WordLists | None = None,
) -> list[R.Violation]:
    """Run the rules that apply to ``kind`` over ``text``.

    ``kind`` types the block. Within a descriptive block each sentence is then
    typed on its own, because a block can hold an instruction between two
    descriptions: "Caution: This report does not guarantee a result. Odds change
    before kickoff. Compare each price with SportyBet." The third sentence is an
    instruction and gets the 20-word limit and no subject requirement, which is
    what STE rule 3.3 asks for.
    """
    wl = wl or load_wordlists()
    if kind in ("data", "quote"):
        return []
    rules = (
        R.SENTENCE_RULES
        if kind not in ("label",)
        else tuple((rid, fn) for rid, fn in R.SENTENCE_RULES if rid in R.LABEL_RULES)
    )
    out: list[R.Violation] = []
    for sentence in sentences(text):
        sentence_kind = kind if kind != "descriptive" else _sentence_kind(kind, sentence.text)
        ctx = _context(sentence, sentence_kind, wl)
        for _rule_id, fn in rules:
            out.extend(fn(ctx))
    out.extend(_paragraph_rule(text, kind))
    return out


def _paragraph_rule(text: str, kind: str) -> list[R.Violation]:
    """Rule S4: at most 6 sentences per paragraph. Paragraphs split on blank lines."""
    out: list[R.Violation] = []
    offset = 0
    for block in re.split(r"\n\s*\n", text):
        found = sentences(block)
        message = R.s4_paragraph_length(len(found))
        if message:
            out.append(
                R.Violation(
                    rule="S4",
                    severity="error",
                    sentence=block.strip()[:200],
                    start=offset,
                    end=offset + len(block),
                    message=message,
                )
            )
        offset += len(block) + 2
    return out


# ── the HTML walker ─────────────────────────────────────────────────────────

# Elements whose text is not reader-visible prose. A text node inside one of
# these is never expected to carry a data-ste tag.
NON_PROSE_TAGS = frozenset({"script", "style", "head", "meta", "title", "noscript"})

# Void elements inside NON_PROSE_TAGS. They have no end tag, so they must not
# open a hidden scope.
VOID_TAGS = frozenset({"meta", "link", "br", "hr", "img", "input", "source"})

# The tag the renderer puts on every element that outputs visible text.
STE_ATTR = "data-ste"

# Default sentence type per tag, used when the element carries no explicit
# kind. Instructions are recognised by their opening verb.
IMPERATIVE_OPENERS = frozenset(
    """
    do not use select compare check read apply choose verify confirm update
    review book place take make set keep enter click call write
    """.split()
)


class _Walker(HTMLParser):
    """Collect (kind, text, offset) for every visible text node.

    A node inherits the kind of its nearest tagged ancestor, so tagging a table
    or a row once covers every cell inside it.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, dict, str | None]] = []
        self.nodes: list[tuple[str | None, str, int]] = []
        self.offset = 0
        self.hidden_depth = 0

    def handle_starttag(self, tag, attrs):
        attrd = {k: (v or "") for k, v in attrs}
        kind = attrd.get(STE_ATTR)
        if kind is None and self.stack:
            kind = self.stack[-1][2]
        if tag in NON_PROSE_TAGS and tag not in VOID_TAGS:
            # <style>, <script> and friends carry payload, not prose. A void
            # element such as <meta> has no end tag, so it must not open a
            # hidden scope or nothing after it would ever be read.
            self.hidden_depth += 1
            kind = None
        self.stack.append((tag, attrd, kind))

    def handle_endtag(self, tag):
        while self.stack:
            popped, _attrs, _kind = self.stack.pop()
            if popped in NON_PROSE_TAGS and popped not in VOID_TAGS:
                self.hidden_depth = max(0, self.hidden_depth - 1)
            if popped == tag:
                break

    def handle_data(self, data):
        if self.hidden_depth or not data.strip():
            return
        kind = self.stack[-1][2] if self.stack else None
        self.nodes.append((kind, data.strip(), self.offset))
        self.offset += len(data)


def lint_html(
    html: str,
    wl: WordLists | None = None,
    treat_untagged_as: str | None = None,
    apply_kind_rules: bool = True,
) -> Report:
    """Lint a rendered report by reading each element's ``data-ste`` tag.

    ``treat_untagged_as`` exists for measuring the debt before the tagging
    lands. Pass a kind such as ``"prose"`` and every untagged node is linted as
    if it carried that tag, while still being counted and reported as untagged.
    Strict CI leaves it None, so an untagged node is a finding and nothing more
    is assumed about it.

    ``apply_kind_rules=False`` keeps the per-node rule selection but skips G4, so
    the whole-document debt pass can be attributed to real findings rather than
    to every heading in the file lacking a verb. That matters when measuring the
    prose debt across a document the tagger has not classified yet.
    """
    wl = wl or load_wordlists()
    report = Report(w1_enabled=wl.approved is not None)
    if wl.approved is None:
        report.notes.append("W1 skipped: no dictionary")

    walker = _Walker()
    walker.feed(html)

    report.nodes_untagged = sum(1 for kind, _, _ in walker.nodes if kind is None)
    for kind, text, offset in walker.nodes:
        if kind is None:
            report.violations.append(
                R.Violation(
                    rule="TAG",
                    severity="error",
                    sentence=text[:120],
                    start=offset,
                    end=offset + len(text),
                    message="Visible text with no data-ste tag, so nothing lints it.",
                    suggestion='Add data-ste="prose", "label", "data" or "quote".',
                )
            )
            if treat_untagged_as is None:
                continue
            kind = treat_untagged_as
        report.nodes_linted += 1
        report.violations.extend(_lint_node(kind, text, wl, apply_kind_rules))

    return report


# A run of text with no letter in it is punctuation or a symbol, not a
# sentence: the absent-value marker the renderer prints for a missing number
# ("Spread: —"), an emoji standing alone, a divider. Rule G4 asks every
# sentence for a finite verb, and on "—" it fired 224 times on the shipped
# report - one finding per row of a cross-market table, all of them the same
# absent marker. There is no verb missing from a dash, because a dash was
# never a clause, so the rule has nothing to say about it and calling it a
# fragment buries the real G4s (4 on this report) under 224 false positives.
#
# The test is the absence of a letter, not the absence of punctuation: "0.5pp"
# has digits and punctuation but no verb either, and it is just as not a
# sentence. Node text is already stripped by the time it arrives here, so an
# all-whitespace node cannot reach this line.
NO_LETTER = re.compile(r"[^\W\d_]", re.UNICODE)


def _lint_node(
    kind: str, text: str, wl: WordLists, apply_kind_rules: bool = True
) -> list[R.Violation]:
    """Run the rules one tagged node allows, in that node's sentence type."""
    if kind in ("data", "quote"):
        return []
    if not NO_LETTER.search(text):
        # Not a sentence: a dash, a symbol, a number with a unit. Nothing to lint.
        return []
    sentence_kind = _sentence_kind(kind, text)
    if not apply_kind_rules:
        # G4 is the only rule that depends on classifying the whole node rather
        # than a word in it, so it is the only one safe to drop when the tagger
        # has not classified the document yet.
        return [
            v
            for v in lint_text(text, sentence_kind, wl=wl)
            if v.rule != "G4"
        ]
    return lint_text(text, sentence_kind, wl=wl)


def _sentence_kind(kind: str, text: str) -> str:
    """Map a data-ste tag, or one sentence inside a block, to its STE type."""
    if kind == "label":
        return "label"
    first = text.strip().split()
    if first and first[0].lower().strip(".:") in IMPERATIVE_OPENERS:
        return "procedural"
    if len(first) > 1 and first[0].lower() == "do":
        return "procedural"
    return "descriptive"
