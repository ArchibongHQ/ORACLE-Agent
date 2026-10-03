"""Turn a row's reason codes into the sentences the reader sees.

The engine emits both: the legacy strings it has always emitted, which the veto
census and the logs read, and the codes added for this work, which the renderer
reads. This module is the boundary.

Two rules, and the second matters more than the first:

1. A code is preferred. When the row carries `rationaleCode`, the renderer asks
   the phrasebook for the sentence and never looks at the string.

2. A missing or malformed code falls back to the legacy string, never to an
   exception. A board written before the codes existed has no codes at all, and
   the report must still render. A linter bug or a typo must cost the owner one
   sentence, not their report.

The fallback is where the remaining non-STE wording lives, so it is a single
function rather than scattered through the renderer. When the engine is fully
converted, this collapses to the error path and the report is clean.
"""
from __future__ import annotations

import re
import sys

import ste_phrase


def _phrase(code, params):
    """The phrasebook sentence, or None if it cannot be produced.

    Never raises. A code the book does not hold, or a parameter that is missing,
    is a bug in the caller; the caller's correct response is to render the
    fallback rather than lose the row.
    """
    try:
        return ste_phrase.phrase(code, params or {})
    except (KeyError, ValueError, TypeError):
        return None


def _codes(value):
    """The valid codes in a list, dropping anything malformed.

    The value comes off disk from a worker that may be an older build, so a
    field can be absent, null, or a list holding something unexpected.
    """
    if not isinstance(value, list):
        return []
    return [
        item
        for item in value
        if isinstance(item, dict)
        and isinstance(item.get("code"), str)
        and item["code"]
        and isinstance(item.get("params", {}), dict)
    ]


def _code(value):
    """One code, or None."""
    return value if _codes([value]) else None


def from_code(value, fallback=""):
    """Render one reason code, falling back to the legacy string."""
    code = _code(value)
    if code:
        text = _phrase(code["code"], code.get("params", {}))
        if text is not None:
            return text
    return fallback or ""


def from_codes(value, fallback=""):
    """Render a list of reason codes, falling back to the legacy strings."""
    codes = _codes(value)
    if codes:
        sentences = []
        for code in codes:
            text = _phrase(code["code"], code.get("params", {}))
            if text is not None:
                sentences.append(text)
        if sentences:
            return " ".join(sentences)
    return fallback or ""


def numbers(value):
    """The numeric parameters of a code, for the fields a table cell still needs.

    A sentence is for the reader; a table cell wants the number. This pulls the
    numbers back out of the same params the sentence was built from, so the two
    cannot disagree.
    """
    code = _code(value)
    if not code:
        return {}
    out = {}
    for name, param in code.get("params", {}).items():
        if isinstance(param, (int, float)):
            out[name] = param
    return out


def coverage(row, field):
    """How many of a row's codes are renderable. Reported, never asserted."""
    codes = _codes(row.get(field))
    if not codes:
        return 0, 0
    ok = sum(1 for c in codes if _phrase(c["code"], c.get("params", {})) is not None)
    return ok, len(codes)


# ── the verdict field ───────────────────────────────────────────────────────
#
# The engine writes the verdict as free English, and that text is the last place
# the plan's own banned list survives: "NO BET", "BEST BET", a section sign and a
# clause number ("BTB §31"), and one 190-character sentence repeated 224 times.
# None of it can be linted as written, and a rule that flags "BET" in a two-word
# stamp is the rule working, not the rule misfiring.
#
# So the string is read as a code and the sentence comes from the phrasebook. The
# match is on the opening words only, which is what makes it safe: each pattern
# below is distinctive enough that no other verdict can reach it, and a value
# that matches nothing is passed through rather than guessed at.
VERDICT_CODES = (
    (re.compile(r"^BEST BET:\s*(?P<market>.+?)\s*@\s*(?P<odds>[\d.]+)\s*\(EV\s*"
                r"(?P<ev>[+-]?[\d.]+)%", re.IGNORECASE),
     "verdict.best_selection"),
    (re.compile(r"^NO BET\b.*not analyzed", re.IGNORECASE),
     "verdict.no_selection_not_analyzed"),
    (re.compile(r"^NO BET\b", re.IGNORECASE),
     "verdict.no_selection_below_threshold"),
    (re.compile(r"^PARTIAL/UNAVAILABLE", re.IGNORECASE),
     "verdict.platform_unavailable"),
    (re.compile(r"^PASS\b", re.IGNORECASE), "verdict.pass"),
    # Same situation, same treatment: the closing-line note is engine free text.
    (re.compile(r"^Closing Line Value:\s*Not yet determinable", re.IGNORECASE),
     "clv.not_determinable"),
)


def verdict(value):
    """The sentence for one verdict string, or the string when unmapped.

    Passing through unmapped is deliberate. A verdict added by a newer engine
    must reach the reader unchanged, because a guessed sentence about a selection
    is worse than an ugly one that is true.
    """
    text = (value or "").strip()
    if not text:
        return ""
    for pattern, code in VERDICT_CODES:
        match = pattern.match(text)
        if not match:
            continue
        params = {
            name: float(match.group(name))
            for name in ("odds", "ev")
            if match.groupdict().get(name)
        }
        if "ev" in params:
            # The engine writes "EV +8.6%": the number is already a percentage.
            # The phrasebook formats take fractions, because every other caller
            # has a probability in hand. The conversion belongs here, at the one
            # place that reads the engine's convention, so the formats stay
            # uniform and the next caller cannot get it wrong.
            params["ev"] = params["ev"] / 100.0
        market = match.groupdict().get("market")
        if market:
            params["market"] = market
        sentence = _phrase(code, params)
        if sentence is not None:
            return sentence
    return text


# ── the QC gate names ───────────────────────────────────────────────────────
#
# The engine names each check after its own rule id: "Gate6 EV arithmetic (best
# pick)", "Gate12 base-rate anchoring enforced where rates known". A reader
# cannot resolve either, and "Gate" is not a word the report uses. These say what
# the check did.
#
# The map is deliberately not exhaustive. A gate added later renders as it was
# written rather than being dropped, and the coverage test reports the misses so
# the gap is visible instead of silent.
GATE_NAMES = {
    "Gate6 EV arithmetic (best pick)": "Expected value check on the best selection",
    "Gate5 cross-market consistency": "Check that the prices agree",
    "Gate7 model sanity (1X2 sums to 100%)": "Check that the 1X2 probabilities total 100 percent",
    "Gate12 base-rate anchoring enforced where rates known": (
        "League goal rates applied where they are known"
    ),
    "Corroboration present on all picks": (
        "More than 1 data source agrees with each selection"
    ),
}


def gate_name(value):
    """The reader-facing name of a gate, or the engine's when unmapped."""
    text = (value or "").strip()
    return GATE_NAMES.get(text, text)


def unmapped_gate_names(values):
    """The gate names in a set that the map does not cover.

    Reported, never asserted, so a new gate shows up as a number someone can act
    on rather than as a finding buried in 130,000 nodes.
    """
    return sorted(
        {
            v.strip()
            for v in values or []
            if isinstance(v, str)
            and v.strip()
            and v.strip() not in GATE_NAMES
            and re.match(r"^(Gate\d|Corroboration)", v.strip())
        }
    )
