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
