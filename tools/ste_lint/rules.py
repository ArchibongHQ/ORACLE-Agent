"""One function per ASD-STE100 rule, each returning a list of ``Violation``.

Rule ids match the table in the implementation plan:
W1 approved words, W2 one word one meaning, W3 technical names (whitelist, no
check of its own), W4 no -ing, W5 noun cluster, G1 verb tense, G2 active voice,
G3 no contractions, G4 no omitted words, G5 articles, S1/S2 sentence length,
S3 one instruction, S4 paragraph length, S5 no semicolons, S6 lists (manual),
N1 numbers and units, N2 no ellipsis, N3 singular/plural, M1 modal verbs,
J1 no jargon.

The verb lexicon below is a project-authored subset, not the ASD dictionary.
It exists so the tense and voice rules keep working in CI, where the licensed
dictionary is absent. It is deliberately incomplete: it holds the verbs this
report's prose reaches. When a rule fires on a sentence a reader calls complete,
the verb is missing from the list and belongs in it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .tokenize import Sentence, Token, words

# ── the violation record ────────────────────────────────────────────────────


@dataclass(frozen=True)
class Violation:
    """One rule hit. ``start``/``end`` are offsets into the linted text."""

    rule: str
    severity: str  # "error" | "warning"
    sentence: str
    start: int
    end: int
    message: str
    suggestion: str = ""

    def as_dict(self) -> dict:
        return {
            "rule": self.rule,
            "severity": self.severity,
            "sentence": self.sentence,
            "start": self.start,
            "end": self.end,
            "message": self.message,
            "suggestion": self.suggestion,
        }


# ── the small closed-class lexicons the rules need ──────────────────────────

# Base-form verbs used by the report, plus the auxiliaries the tense rules need.
# This is a project list, not the ASD dictionary, and it is incomplete by
# construction: it holds the verbs the report's prose already reaches, not every
# verb in English. Roughly a quarter of its entries are never used by this
# report while the verbs it does use have been missing, so padding the list is
# not the repair. When G4 fires on a sentence a reader calls complete, the verb
# is missing here, and the word belongs in this list.
COMMON_VERBS = frozenset(
    """
accept add adjust advise affect agree aim allow analyse analyze apply approve arrive ask
assume attempt avoid base beat begin behave believe belong break bring build buy
calculate call cancel carry cause change check choose claim close collect
combine compare complete compute confirm consider contain continue control
count cover create cross decide decrease define deliver depend describe design
detect determine develop differ disable disagree discard display dispose
divide do double draw drop earn eliminate enable end ensure enter equal
estimate exceed exclude execute expect explain fail fall fetch fight fill find
finish fix follow forbid force forget form gain give go guarantee handle happen
have hit hold identify ignore imply improve include increase indicate infer
inhibit install introduce invert join judge keep know lead learn leave let
limit list live look lose maintain make manage mark mean meet mention miss
modify move need note observe obtain occur offer open operate order override
pass pay perform persist place plan play prevent print produce protect prove
provide publish pull push put qualify query raise reach read receive
recommend record reduce refer reflect refuse regard reject relate release
remain remove rename render repeat replace report require reserve reset
resolve respect restrict result retain return reveal reverse review revise
risk roll round run save say score see seek seem sell send serve set settle
shape share ship show shrink sign sit solve sort sound spend split spread stand
start state stay step stop strike study submit succeed suggest supply support
suppress suppose surprise survive switch take talk teach tell tend test think
throw tie touch train transfer translate travel treat trust try turn understand
undertake update upgrade use vary verify view visit wait want warn watch weigh
    win wish work worry write
    come group grow matter mind name own point rest wear wonder deal face care
    appear block diverge flip lack
""".split()
)

BE_VERBS = frozenset("am is are was were be been being".split())

# Auxiliaries that carry the tense. Without these, G4 reads "The sample has
# only 3 matches." as a fragment, because "has" is not a lexical verb.
AUXILIARIES = frozenset(
    """
    has have had does did will would could shall can may might must
    """.split()
)

MODALS_BANNED = {
    "may": "can",
    "might": "can",
    "should": "must",
    "could": "can",
    "would": "will",
    "shall": "must",
}

DETERMINERS = frozenset(
    """
    a an the this that these those each all any every some most no one two
    three four five six seven eight nine ten his her its their our your my
    """.split()
)

# Closed-class function words: prepositions, conjunctions, pronouns and the
# particles of the STE grammar. The ASD dictionary certainly lists them, but a
# rule about content words must not depend on a licensed file to know that
# "from" is a word. Keeping them here also means W1 stays meaningful when the
# dictionary is absent.
FUNCTION_WORDS = frozenset(
    """
    about above across after against along among around as at before behind
    below beneath beside between beyond by down during except for from in
    inside into near of off on onto out outside over past since through
    throughout to toward towards under until up upon via with within without
    and but nor or so yet because if then than although though while whereas
    who whom whose which what when where why how whether
    i me my we us our you your he him his she her it its they them their
    this that these those there here one ones some any all each every both
    few many much more most less least other another same such own very too
    also not no nor only just very too again further once
    """.split()
)

# Abbreviations that ARE the name of a market, so a sentence may use them.
# Everything else that is an abbreviation must be written out, or introduced
# as "full term (ABBREV)" on first use.
MARKET_ABBREVIATIONS = frozenset(
    "BTTS DC DNB AH ACCA DH O/U".split()
)

# An all-caps token that carries a digit is a code, not an abbreviation: a
# booking code, a market identifier, a status stamp. Rule N1 says nothing about
# codes, and rule 4.1 of the plan tags them as data anyway.
#
# The digit is the test, not the length. "G1" and "X2" are two characters long
# and the original shape required three, so both were judged as abbreviations
# and a reader was told to spell out a gate id. A code is a code at any length:
# no abbreviation in this report carries a digit, and no ordinary English word
# is written in capitals with one.
#
# The colon is here for the event ids the sidecar carries, "SR:MATCH:12345". They
# are codes for the same reason a booking code is, and the original shape
# rejected them too.
CODE_SHAPE = re.compile(r"^(?=.*\d)[A-Z0-9][A-Z0-9\-_/:]*$")

# A possessive is not a contraction. "Netherlands's away record",
# "Bray Wanderers's home game" and "the page's own boards" are nouns with a mark
# of possession, and the old pattern had "'s" in the contraction tail next to
# re/ve/ll/d/m, so G3 read every one of them as "is" and fired on every team
# name in the report. The only thing that separates the two spellings is the
# word in front of the mark: a possessive follows a noun, a contraction follows
# a pronoun or a determiner. So "'s" counts as a contraction only after that
# closed set. "it's", "that's", "there's", "here's", "who's" and "let's" still
# fire, and "side's", "SportyBet's" and "O'Brien's" no longer do.
CONTRACTION_HOSTS = "it|that|there|he|she|what|who|where|here|let|one"

CONTRACTIONS = re.compile(
    r"\b\w+(?:n't|(?<=\w)'(?:re|ve|ll|d|m))\b"
    r"|\b(?:" + CONTRACTION_HOSTS + r")'s\b",
    re.IGNORECASE,
)

ING_FORM = re.compile(r"^[a-z]{3,}ing$")

# STE rule 16 prescribes exactly these two alert words, so W4 must not fire on
# them even though both end in -ing. They are the specification's own words.
ALERT_WORDS = frozenset({"warning", "caution"})

SEMICOLON = ";"
ELLIPSIS = ("\u2026", "...", "\u22ef", "\u2807")

PLURAL_S = re.compile(r"\w+\(s\)", re.IGNORECASE)

# Rule N1: a number glued to an abbreviated unit.
NUMBER_UNIT = re.compile(r"[-+]?\d[\d.,]*\s?(?:pp|%|pct)\b", re.IGNORECASE)

# Rule N1, first half: numbers are written in digits, not in words. The
# dictionary range only, so a report that needs "one" in a name keeps it.
SPELLED_NUMBER = re.compile(
    r"\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b",
    re.IGNORECASE,
)

GREEK_LETTERS = ("\u03bb", "\u03bc", "\u03c3", "\u03b4", "\u03b1", "\u03b2")

# Rule G1: complex tenses only. "had" alone is simple past and is allowed.
# The participle stem is \w* rather than \w+ so a bare irregular form like
# "won" matches; \w+ would swallow it and then find nothing left to match.
COMPLEX_TENSE = re.compile(
    r"\b(?:has|have|had)\s+(?:been\s+)?(?:not\s+)?"
    r"\w*(?:ed|en|won|lost|done|made|scored|drawn|kept|left|put|set|run"
    r"|hit|seen|shown|given|taken)\b"
    r"|\b(?:would|will)\s+have\b"
    r"|\b(?:is|are|was|were)\s+being\b",
    re.IGNORECASE,
)

# Rule G2: a form of "be" followed by a past participle.
PASSIVE = re.compile(
    r"\b(?:am|is|are|was|were|be|been|being)\s+(?:\w+ly\s+)?"
    r"(?:\w+(?:ed|en))\b",
    re.IGNORECASE,
)

PARTICIPLE_SUFFIX = re.compile(r"^[a-z]{2,}(?:ed|en)$", re.IGNORECASE)

# Irregular past participles and past forms that do not end in -ed/-en. The base
# forms live in COMMON_VERBS and this list has to carry their pasts, because
# neither the base nor the past is recognisable from the other: "come" says
# nothing about "came". "came", "ran", "saw", "took" and "grew" were absent, so
# G4 called "the goals came from wasteful finishing" a fragment.
IRREGULAR_VERB_FORMS = frozenset(
    """
    been born bought brought built came caught chose chosen come did done drew
    drawn driven ate eaten fell fallen felt fought found flown forgot forgotten
    gave given gone grew grown heard held hidden hit kept knew known laid led
    left lost made meant met paid put ran read said saw seen sent set shot shown
    shut sold sought spent stood struck swam swum taken thought took told
    understood won wore worn written
    """.split()
)

# Rule S3: an imperative that chains a second base-form verb with "and".
IMPERATIVE_AND = re.compile(
    r"\b(?:and|then|also)\s+(?:\w+\s+){0,2}"
    r"(?:do|use|select|compare|check|read|write|apply|call|click|enter|"
    r"choose|verify|confirm|update|review|book|place|take|make|set|keep)\b",
    re.IGNORECASE,
)


# ── the per-rule input ──────────────────────────────────────────────────────


@dataclass
class Context:
    """Everything one rule needs, built once per sentence by ``lint.py``."""

    sentence: Sentence
    tokens: list[Token]
    kind: str  # "descriptive" | "procedural" | "prose" | "label" | "data"
    is_prose: bool
    approved: frozenset[str] | None
    technical_names: frozenset[str]
    # Approved abbreviations: exempt from W1, but held to the rule N1 definition
    # form at first use, and each needs a Glossary entry.
    abbreviations: frozenset[str]
    technical_verbs: frozenset[str]
    domain_words: frozenset[str]
    alternatives: dict[str, str]
    protected: frozenset[str]
    protected_matcher: object | None
    nouns: frozenset[str]
    avoid: dict[str, str]
    synonyms: dict[str, dict]
    extra: dict = field(default_factory=dict)

    def hit(self, rule, severity, message, suggestion="", token=None) -> Violation:
        start = token.start if token is not None else self.sentence.start
        end = token.end if token is not None else self.sentence.end
        return Violation(
            rule=rule,
            severity=severity,
            sentence=self.sentence.text,
            start=start,
            end=end,
            message=message,
            suggestion=suggestion,
        )

    def is_verb(self, word: str) -> bool:
        """True for a base form or a third-person form of a known verb."""
        w = _lookup_key(word)
        if w in COMMON_VERBS or w in self.technical_verbs:
            return True
        for stem in _third_person_stems(w):
            if stem in COMMON_VERBS or stem in self.technical_verbs:
                return True
        return False

    def is_known_verb_any_form(self, word: str) -> bool:
        """True when this token can serve as a finite verb in a sentence.

        A word that is only a noun here, even though the same spelling is also
        a domain verb, does not count. "Value against the de-vigged market
        price." must read as a fragment, so "price" cannot rescue it.
        """
        w = _lookup_key(word)
        if w in COMMON_VERBS or w in BE_VERBS or w in AUXILIARIES or w in MODALS_BANNED:
            return True
        if w in IRREGULAR_VERB_FORMS:
            return True
        if w in self.nouns and w in self.technical_verbs:
            return False
        if self.is_verb(w):
            return True
        return bool(PARTICIPLE_SUFFIX.match(w))

    def is_conjugated_verb(self, word: str) -> bool:
        """True for a finite verb form, and false for a bare base form.

        G4 has to tell a description that drops its subject from a label that
        happens to be spelled like one. The report emits labels on the words
        this rule would otherwise call subjects — "Rest edge home (+181.0d)"
        from the engine's edge chips, "Round only at display: every number on
        this card ..." from the governance panel — and "rest", "round", "form",
        "draw" and "base" are all in COMMON_VERBS, so the subject test read each
        chip as a sentence with no subject. What separates them from the real
        defect is conjugation. "Survives on 5 sources." opens on a finite verb,
        a third-person form. "Round only at display: ..." opens on a base form,
        which is an imperative, and STE allows an instruction to open on a verb.
        """
        w = _lookup_key(word)
        if not w or w in COMMON_VERBS or w in self.technical_verbs:
            return False
        return any(
            stem in COMMON_VERBS or stem in self.technical_verbs
            for stem in _third_person_stems(w)
        )


# The tokenizer keeps punctuation that its word pattern cannot absorb, so a
# token arrives as "(need", "'edge" or "[Dundalk". A reader sees one word there
# and a lexicon has to be able to find it, so every lookup in this module
# normalises through this. Stripping a leading bracket is not a relaxation: it
# is the difference between recognising "(need >= 2: ...)" as a sentence with a
# verb in it and reading it as a sentence without one.
_LEXICON_TRIM = "()[]{}\"'`,;:.\u2019\u201d"


def _lookup_key(word: str) -> str:
    """The word a lexicon would know, with surrounding punctuation removed."""
    return word.strip(_LEXICON_TRIM).lower()


def _third_person_stems(word: str) -> tuple[str, ...]:
    """Candidate base forms of a conjugated verb, most likely first."""
    if word.endswith("ies"):
        return (word[:-3] + "y", word[:-2])
    if word.endswith("es"):
        return (word[:-2], word[:-1])
    if word.endswith("s") and not word.endswith("ss"):
        return (word[:-1],)
    return ()


def _is_definition_form(sentence: str, token: Token) -> bool:
    """True for the STE abbreviation pattern "full term (ABBREV)"."""
    if token.start == 0:
        return False
    return sentence[token.start - 1] == "("


# ── W1 — approved words only ────────────────────────────────────────────────


def w1_approved_words(ctx: Context) -> list[Violation]:
    """Every word must be in the dictionary, a technical name, or a technical verb.

    The dictionary lists base forms, so a word is accepted when any standard
    inflection of it is approved. Skipped, loudly, when the licensed dictionary
    is not installed.
    """
    if ctx.approved is None:
        return []
    matcher = ctx.protected_matcher
    out = []
    for token in ctx.tokens:
        w = token.lower.rstrip(".")
        if not w or not w[0].isalpha():
            continue
        if matcher is not None and matcher.fullmatch(token.text):
            continue  # a technical name that matched, e.g. "Asian Handicap +0.5"
        if (
            _is_approved(w, ctx)
            or w.isupper()
            or _is_proper_name(token.text, ctx)
            or CODE_SHAPE.match(token.text)
        ):
            continue
        out.append(
            ctx.hit(
                "W1",
                "error",
                f"'{token.text}' is not an approved word.",
                suggestion=_suggestion(w, ctx),
                token=token,
            )
        )
    return out


def _inflections(word: str) -> tuple[str, ...]:
    """The forms of a word a dictionary is likely to list instead of it."""
    forms = [word]
    if word.endswith("ies"):
        forms.append(word[:-3] + "y")
    if word.endswith("es"):
        forms.append(word[:-2])
        forms.append(word[:-1])
    if word.endswith("s") and not word.endswith("ss"):
        forms.append(word[:-1])
    if word.endswith("ed"):
        forms.append(word[:-2])
        forms.append(word[:-1])
    if word.endswith("d"):
        forms.append(word[:-1])
    if word.endswith("ing"):
        stem = word[:-3]
        forms += [stem, stem + "e", stem + "ed"]
    return tuple(f for f in forms if f)


def _is_approved(word: str, ctx: Context) -> bool:
    """True when the word, or an inflection of it, is in scope for this report.

    Every source the specification allows: the baseline dictionary, the
    project's domain extension, technical names, technical verbs, the approved
    abbreviations, the report's own noun list, and the closed-class grammar
    words the rules themselves define.

    ``ctx.abbreviations`` was missing, so W1 rejected "h2h" some 200-odd times
    while ``wordlists/abbreviations.txt`` listed it and N1 already treated it as
    approved. Adding it here only settles W1; N1 still holds an abbreviation to
    the definition form at first use.

    ``ctx.nouns`` is the set W5 and G5 already treat as the nouns of this
    report. ``lint.py`` builds it as ``technical_names | BASE_NOUNS |
    domain_words``, and the other two are consulted here already, so this line
    adds exactly BASE_NOUNS and nothing else. That is the set holding "signal",
    "line" and "time", which W1 rejected while the noun rules read them as
    nouns — one word, two verdicts, from one linter.
    """
    candidates = (word,) + _inflections(word)
    return any(
        c in ctx.approved
        or c in ctx.domain_words
        or c in ctx.technical_names
        or c in ctx.abbreviations
        or c in ctx.nouns
        or c in ctx.technical_verbs
        or c in COMMON_VERBS
        or c in BE_VERBS
        or c in AUXILIARIES
        or c in DETERMINERS
        or c in FUNCTION_WORDS
        or c in MODALS_BANNED
        or c in IRREGULAR_VERB_FORMS
        or PARTICIPLE_SUFFIX.match(c)
        for c in candidates
    )


def _suggestion(word: str, ctx: Context) -> str:
    """The approved replacement, when the baseline knows one."""
    for candidate in (word,) + _inflections(word):
        replacement = ctx.alternatives.get(candidate)
        if replacement:
            return replacement
    return ""


def _is_proper_name(word: str, ctx: Context | None = None) -> bool:
    """True for a capitalised word that is not an ordinary word in lower case.

    Team, league, player and venue names are exempt from W1 by the plan, and
    they only ever appear capitalised. Two shapes qualify: a word with an
    internal capital, such as "SportyBet", and a capitalised word whose lower
    case form is not in scope here, such as "Moldova". An ordinary word in a
    sentence's first position, such as "The", is not a name.

    The exemption is W1 only: a name that is also jargon, or a banned modal,
    still fails its own rule. A name written in lower case is not a name, so an
    unknown lower-case word still fires.
    """
    if not word or not word[:1].isupper():
        return False
    if any(char.isupper() for char in word[1:]):
        return True
    if ctx is not None and word.lower() in FUNCTION_WORDS:
        return False
    return word[1:].islower() or word[1:] == ""


# ── W2 — one word, one meaning ──────────────────────────────────────────────


def w2_one_meaning(ctx: Context) -> list[Violation]:
    """A variant word used outside its allowed scope must become the canonical term."""
    out = []
    for entry in ctx.synonyms.values():
        variant = entry["variant"].lower()
        canonical = entry["canonical"]
        allowed = entry.get("allowed_in", [])
        if ctx.kind in allowed:
            continue
        for token in ctx.tokens:
            if token.lower == variant:
                out.append(
                    ctx.hit(
                        "W2",
                        "error",
                        f"Use '{canonical}', not '{entry['variant']}'.",
                        suggestion=canonical,
                        token=token,
                    )
                )
    return out


# ── W3 — technical names are allowed (whitelist only) ───────────────────────


def w3_technical_names(ctx: Context) -> list[Violation]:
    """No check of its own: W3 grants an exemption that W1 and N1 consume."""
    return []


# ── W4 — no -ing words ──────────────────────────────────────────────────────


def w4_no_ing(ctx: Context) -> list[Violation]:
    """STE bans every -ing form outside a technical name."""
    out = []
    for token in ctx.tokens:
        w = token.lower
        if not ING_FORM.match(w) or w in ALERT_WORDS:
            continue
        out.append(
            ctx.hit(
                "W4",
                "error",
                f"'{token.text}' is an -ing form. Write the verb or the noun.",
                token=token,
            )
        )
    return out


# ── W5 — noun clusters of at most 3 words ───────────────────────────────────


def w5_noun_cluster(ctx: Context) -> list[Violation]:
    """Warn on four or more nouns in a row. Break the run with a preposition."""
    out = []
    run: list[Token] = []
    for token in ctx.tokens + [None]:  # type: ignore[list-item]
        if token is not None and token.lower in ctx.nouns:
            run.append(token)
            continue
        if len(run) >= 4:
            out.append(
                ctx.hit(
                    "W5",
                    "warning",
                    "Noun cluster of "
                    + str(len(run))
                    + " words. Use at most 3, or add a preposition.",
                    token=run[0],
                )
            )
        run = []
    return out


# ── G1 — simple tenses only ─────────────────────────────────────────────────


def g1_verb_tense(ctx: Context) -> list[Violation]:
    """No present perfect, no past perfect, no progressive passive."""
    out = []
    # "haven't" is "have not", so the contraction has to be expanded before the
    # tense pattern can see the construction.
    text = re.sub(r"n['\u2019]t\b", " not", ctx.sentence.text, flags=re.IGNORECASE)
    for match in COMPLEX_TENSE.finditer(text):
        token = _token_at(ctx, match.start())
        out.append(
            ctx.hit(
                "G1",
                "error",
                "Use a simple tense: "
                + f"'{match.group()}' is a complex tense.",
                suggestion=_simplify(match.group()),
                token=token,
            )
        )
    return out


def _simplify(phrase: str) -> str:
    """A concrete replacement for the most common complex tenses."""
    table = {
        "haven't won": "did not win",
        "have won": "won",
        "has won": "won",
        "have been": "was",
        "has been": "was",
        "had been": "was",
    }
    return table.get(phrase.lower(), "use a simple past or simple present tense")


def _token_at(ctx: Context, offset: int) -> Token | None:
    """The token that starts at or contains ``offset`` within the sentence."""
    for token in ctx.tokens:
        if token.start <= offset < token.end:
            return token
    return None


# ── G2 — active voice ───────────────────────────────────────────────────────


def g2_active_voice(ctx: Context) -> list[Violation]:
    """Passive is an error in an instruction and a warning in a description."""
    severity = "error" if ctx.kind == "procedural" else "warning"
    out = []
    for match in PASSIVE.finditer(ctx.sentence.text):
        token = _token_at(ctx, match.start())
        out.append(
            ctx.hit(
                "G2",
                severity,
                f"Passive voice: '{match.group()}'. Name the agent.",
                token=token,
            )
        )
    return out


# ── G3 — no contractions ────────────────────────────────────────────────────


def g3_no_contractions(ctx: Context) -> list[Violation]:
    out = []
    for match in CONTRACTIONS.finditer(ctx.sentence.text):
        token = _token_at(ctx, match.start())
        out.append(
            ctx.hit(
                "G3",
                "error",
                f"No contractions: '{match.group()}'.",
                suggestion=_expand(match.group()),
                token=token,
            )
        )
    return out


def _expand(word: str) -> str:
    table = {
        "don't": "do not",
        "doesn't": "does not",
        "didn't": "did not",
        "isn't": "is not",
        "aren't": "are not",
        "wasn't": "was not",
        "weren't": "were not",
        "haven't": "have not",
        "hasn't": "has not",
        "hadn't": "had not",
        "won't": "will not",
        "can't": "can not",
        "couldn't": "could not",
        "shouldn't": "should not",
        "wouldn't": "would not",
        "it's": "it is",
        "that's": "that is",
        "there's": "there is",
        "they're": "they are",
        "we're": "we are",
        "you're": "you are",
        # The "'s" forms that really are contractions, from CONTRACTION_HOSTS.
        # A possessive never reaches here now, so each row is a true expansion
        # rather than a guess.
        "he's": "he is",
        "she's": "she is",
        "what's": "what is",
        "who's": "who is",
        "where's": "where is",
        "here's": "here is",
        "one's": "one is",
        "let's": "let us",
    }
    return table.get(word.lower(), "write the full form")


# ── G4 — no omitted words, every sentence has a finite verb ──────────────────


def g4_no_omitted_words(ctx: Context) -> list[Violation]:
    """A sentence must carry a subject and a finite verb. Fragments are errors.

    Two ways to fail: no verb at all, or a description that opens on the verb
    and so drops its subject ("Survives on 5 sources."). An instruction is
    allowed to open on a verb, so the subject test skips procedural text, and it
    only runs on a conjugated opener, because the report's labels and chips open
    on bare base forms. See ``Context.is_conjugated_verb``.
    """
    if len(ctx.tokens) < 2:
        return [
            ctx.hit(
                "G4",
                "error",
                "This is a fragment. It has no verb.",
                token=ctx.tokens[0] if ctx.tokens else None,
            )
        ]
    has_verb = any(ctx.is_known_verb_any_form(t.text) for t in ctx.tokens)
    if not has_verb:
        return [
            ctx.hit(
                "G4",
                "error",
                "This is a fragment. It has no finite verb.",
                token=ctx.tokens[0],
            )
        ]
    # An alert label ("Warning: ...") is not the subject. Look past it.
    opener = next(
        (t for t in ctx.tokens if not t.label),
        ctx.tokens[0],
    )
    if ctx.kind != "procedural" and ctx.is_conjugated_verb(opener.text):
        return [
            ctx.hit(
                "G4",
                "error",
                "This description has no subject. Name who does this.",
                suggestion="Name the subject, then the verb.",
                token=opener,
            )
        ]
    return []


# ── G5 — articles and demonstratives ────────────────────────────────────────


def g5_articles(ctx: Context) -> list[Violation]:
    """Warn when a sentence opens with bare stacked nouns.

    Both the opening noun and the token after it must be real words. A label
    prefix is neither: "Method: ORACLE ranks 12 markets" opens with the label
    `Method`, then the subject `ORACLE`, and `ORACLE` is in the noun list as a
    proper noun, so taking `rest[0]` as the "second noun" read `Method` + `ORACLE`
    as a stacked pair and asked for an article in front of a sentence that has a
    subject and a finite verb. That fired 60 times on the shipped report, all on
    "Data support: ... Method: ..." audit lines.

    So the follower is the next non-label token, the same rule the head already
    used. The pair is then judged on the words the clause actually contains.
    """
    if len(ctx.tokens) < 3:
        return []
    head = next((t for t in ctx.tokens if not t.label), ctx.tokens[0])
    rest = [t for t in ctx.tokens if t is not head and not t.label]
    if head.lower in DETERMINERS or len(rest) < 2:
        return []
    if head.lower not in ctx.nouns or rest[0].lower not in ctx.nouns:
        return []
    return [
        ctx.hit(
            "G5",
            "warning",
            "Add 'the', 'a' or 'this' before the opening noun.",
            token=head,
        )
    ]


# ── S1 / S2 — sentence length ───────────────────────────────────────────────


def s1_procedural_length(ctx: Context) -> list[Violation]:
    """An instruction carries at most 20 words."""
    if ctx.kind != "procedural":
        return []
    count = len(ctx.tokens)
    if count <= 20:
        return []
    return [
        ctx.hit(
            "S1",
            "error",
            f"This instruction has {count} words. The limit is 20.",
        )
    ]


def s2_descriptive_length(ctx: Context) -> list[Violation]:
    """A description carries at most 25 words."""
    if ctx.kind == "procedural":
        return []
    count = len(ctx.tokens)
    if count <= 25:
        return []
    return [
        ctx.hit(
            "S2",
            "error",
            f"This sentence has {count} words. The limit is 25.",
        )
    ]


# ── S3 — one instruction per sentence ───────────────────────────────────────


def s3_one_instruction(ctx: Context) -> list[Violation]:
    if ctx.kind != "procedural":
        return []
    if not ctx.is_verb(ctx.tokens[0].text):
        return []
    match = IMPERATIVE_AND.search(ctx.sentence.text)
    if not match:
        return []
    return [
        ctx.hit(
            "S3",
            "warning",
            "One instruction per sentence. Put the second action in its own sentence.",
            token=_token_at(ctx, match.start()),
        )
    ]


# ── S4 — one topic, at most 6 sentences per paragraph ───────────────────────


def s4_paragraph_length(sentences_in_paragraph: int) -> str | None:
    """Return a message when a paragraph runs long. Takes a count, not a Context."""
    if sentences_in_paragraph <= 6:
        return None
    return (
        f"This paragraph has {sentences_in_paragraph} sentences. The limit is 6."
    )


# ── S5 — no semicolons ──────────────────────────────────────────────────────


def s5_no_semicolon(ctx: Context) -> list[Violation]:
    if SEMICOLON not in ctx.sentence.text:
        return []
    return [
        ctx.hit(
            "S5",
            "error",
            "No semicolons in prose. Use two sentences or a vertical list.",
        )
    ]


# ── S6 — vertical lists (review rule) ───────────────────────────────────────


def s6_vertical_lists(ctx: Context) -> list[Violation]:
    """No check: whether a table would read better is a human decision."""
    return []


# ── N1 — numbers, units and abbreviations ───────────────────────────────────


def n1_numbers_and_units(ctx: Context) -> list[Violation]:
    """In prose: no greek letters, no glued unit abbreviations, no bare acronyms."""
    if not ctx.is_prose:
        return []
    out = []
    for letter in GREEK_LETTERS:
        idx = ctx.sentence.text.find(letter)
        while idx != -1:
            token = _token_at(ctx, idx)
            out.append(
                ctx.hit(
                    "N1",
                    "error",
                    f"Write the name, not '{letter}'.",
                    token=token,
                )
            )
            idx = ctx.sentence.text.find(letter, idx + 1)
    for match in NUMBER_UNIT.finditer(ctx.sentence.text):
        token = _token_at(ctx, match.start())
        if match.group().lower().endswith("%"):
            continue  # a percentage is a digit and a sign, both allowed
        out.append(
            ctx.hit(
                "N1",
                "error",
                f"'{match.group()}' is an abbreviated unit. Write 'percentage points'.",
                suggestion="percentage points",
                token=token,
            )
        )
    for token in ctx.tokens:
        word = token.text
        if not word.isupper() or len(word) < 2 or not word.isalnum():
            continue
        if word in MARKET_ABBREVIATIONS:
            continue
        # A product name is a technical name and needs no expansion. Compared
        # case-insensitively because the word lists are folded to lower case at
        # load time, so this used to compare "ORACLE" against {"oracle", ...} and
        # never match. The bug was invisible: CODE_SHAPE, which was any
        # all-caps run of three or more characters, exempted ORACLE and DQS by
        # accident on the way here. Tightening CODE_SHAPE to require a digit
        # exposed it, which is why the two fixes belong in one commit.
        if word.lower() in ctx.technical_names:
            continue
        if word.lower() in ctx.abbreviations:
            # Approved as a word, so W1 is satisfied, but it stands for a term:
            # it still needs the STE definition form, which is the check below.
            pass
        if CODE_SHAPE.match(word):
            continue  # a booking code, not an abbreviation
        if _is_definition_form(ctx.sentence.text, token):
            continue
        out.append(
            ctx.hit(
                "N1",
                "error",
                f"'{word}' is an abbreviation. Write it out, then add "
                f"'{word}' in brackets on first use.",
                suggestion=_spell_out(word, ctx.technical_names),
                token=token,
            )
        )
    for index, match in enumerate(SPELLED_NUMBER.finditer(ctx.sentence.text)):
        word = match.group()
        # "One team has fewer rest days." is a quantifier in subject position,
        # not a number a reader has to add up. Rewriting it to "A single team"
        # is worse English, so that one shape is allowed. "Nine data sources
        # agree." is a number, and the plan's own N1 rule makes it a digit.
        if word.lower() == "one" and match.start() == 0:
            continue
        token = _token_at(ctx, match.start())
        out.append(
            ctx.hit(
                "N1",
                "error",
                f"'{word}' is a number written as a word. Use a digit.",
                suggestion=_DIGITS[word.lower()],
                token=token,
            )
        )
    return out


_DIGITS = {
    "zero": "0",
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
    "ten": "10",
    "eleven": "11",
    "twelve": "12",
}


def _spell_out(abbreviation: str, technical_names: frozenset[str]) -> str:
    """The technical name that a glossary entry gives for this abbreviation."""
    target = abbreviation.upper()
    for name in sorted(technical_names, key=len, reverse=True):
        parts = name.split()
        if parts and parts[-1].upper() == target:
            return name
    return abbreviation


# ── N2 — no ellipsis ────────────────────────────────────────────────────────


def n2_no_ellipsis(ctx: Context) -> list[Violation]:
    for mark in ELLIPSIS:
        if mark in ctx.sentence.text:
            return [
                ctx.hit(
                    "N2",
                    "error",
                    "No ellipsis or truncation mark. Write the whole sentence.",
                )
            ]
    return []


# ── N3 — correct singular and plural ────────────────────────────────────────


def n3_plural(ctx: Context) -> list[Violation]:
    for match in PLURAL_S.finditer(ctx.sentence.text):
        token = _token_at(ctx, match.start())
        return [
            ctx.hit(
                "N3",
                "error",
                f"'{match.group()}' is not a word. Use the singular or the plural.",
                suggestion=match.group().replace("(s)", ""),
                token=token,
            )
        ]
    return []


# ── M1 — modal verbs ────────────────────────────────────────────────────────


def m1_modal_verbs(ctx: Context) -> list[Violation]:
    out = []
    for token in ctx.tokens:
        w = token.lower
        if w in MODALS_BANNED:
            out.append(
                ctx.hit(
                    "M1",
                    "error",
                    f"'{token.text}' is not an approved modal verb.",
                    suggestion=MODALS_BANNED[w],
                    token=token,
                )
            )
    return out


# ── J1 — no slang or internal jargon ────────────────────────────────────────


def j1_no_jargon(ctx: Context) -> list[Violation]:
    out = []
    for token in ctx.tokens:
        replacement = ctx.avoid.get(token.lower)
        if replacement is None:
            continue
        out.append(
            ctx.hit(
                "J1",
                "error",
                f"'{token.text}' is internal jargon.",
                suggestion=replacement,
                token=token,
            )
        )
    return out


# ── the per-sentence rule chain ─────────────────────────────────────────────

# Order matters only for report readability. Each entry is (rule id, callable).
SENTENCE_RULES = (
    ("W1", w1_approved_words),
    ("W2", w2_one_meaning),
    ("W3", w3_technical_names),
    ("W4", w4_no_ing),
    ("W5", w5_noun_cluster),
    ("G1", g1_verb_tense),
    ("G2", g2_active_voice),
    ("G3", g3_no_contractions),
    ("G4", g4_no_omitted_words),
    ("G5", g5_articles),
    ("S1", s1_procedural_length),
    ("S2", s2_descriptive_length),
    ("S3", s3_one_instruction),
    ("S5", s5_no_semicolon),
    ("S6", s6_vertical_lists),
    ("N1", n1_numbers_and_units),
    ("N2", n2_no_ellipsis),
    ("N3", n3_plural),
    ("M1", m1_modal_verbs),
    ("J1", j1_no_jargon),
)

# A label is a heading or a chip: word rules only, never sentence rules.
LABEL_RULES = ("W1", "J1", "N1")

# A data cell is a number, a code or a proper name: not linted at all.
NO_RULES: tuple[str, ...] = ()


def tokenize_sentence(sentence: Sentence, protected: frozenset[str]) -> list[Token]:
    """Re-offset a sentence's tokens onto its parent text. Used by ``lint.py``."""
    return words(sentence.text, protected)
