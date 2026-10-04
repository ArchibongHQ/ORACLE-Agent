"""The phrasebook formatter, in Python.

The renderer is a Python script and the engine is TypeScript, and both must say
the same sentence for the same code. Both read `phrasebook.json`; this file is
the Python half of the pair that `phrase.ts` completes.

Usage:
    from ste_phrase import phrase
    phrase("veto.min_edge", {"market": "Double Chance 1X", "edge": -2.0, "min": 1.5})
"""
from __future__ import annotations

import json
import math
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
DEFAULT_BOOK = HERE.parent.parent / "engine" / "src" / "report" / "ste" / "phrasebook.json"

SLOT = re.compile(r"\{(\w+)(?:\|([^}]+))?\}")

_cache: dict[str, dict] = {}


def load_phrasebook(path: str | pathlib.Path | None = None) -> dict:
    """Load the book. Cached per path, so a render loops over hundreds of codes."""
    target = pathlib.Path(path) if path else DEFAULT_BOOK
    key = str(target)
    if key not in _cache:
        raw = json.loads(target.read_text(encoding="utf-8"))
        # "$" keys hold the book's own documentation, and a scalar key such as
        # "version" is metadata, not a sentence.
        _cache[key] = {
            code: entry
            for code, entry in raw.items()
            if not code.startswith("$")
            and isinstance(entry, dict)
            and isinstance(entry.get("text"), str)
        }
    return _cache[key]


# ── the rounding rule ───────────────────────────────────────────────────────
#
# This is the same arithmetic, in the same order, as ``phrase.ts``. It is written
# out rather than delegated because the built-ins disagreed: Python's ``round``
# and ``%.1f`` round half to even, and JavaScript's ``Math.round`` rounds half
# toward +infinity while ``toFixed`` rounds half away from zero. On a boundary
# the same number rendered as "+3.3" from the engine and "+3.2" from the renderer,
# and 45 percent against 44 percent.
#
# So both halves compute ``floor(|x| + 0.5)`` on the scaled magnitude and put the
# sign back: half away from zero, which is what a reader expects of 44.5 percent
# and which keeps the signed formats symmetric. The digits are then built from
# that integer rather than from a float format, so nothing downstream can
# reintroduce a tie rule, and MAX_DECIMALS keeps a count out of exponential
# notation: a reader must never see "1.23457e+06 matches".

MAX_DECIMALS = 6


def _round_half_away(value: float, places: int) -> int:
    """``value`` scaled by 10**places and rounded half away from zero."""
    scaled = value * 10.0**places
    magnitude = math.floor(abs(scaled) + 0.5)
    # A tie cannot land on 0 from a negative value, so -0 is never returned here
    # and the sign test below cannot see one.
    return -magnitude if scaled < 0 else magnitude


def _digits(magnitude: int, places: int) -> str:
    """A non-negative integer in digits, with ``places`` decimals: 33 -> "3.3"."""
    text = str(magnitude).rjust(places + 1, "0")
    if places == 0:
        return text
    return f"{text[:-places]}.{text[-places:]}"


def _fixed(value: float, places: int) -> str:
    """``value`` with exactly ``places`` decimals. _fixed(3.25, 1) is "3.3"."""
    rounded = _round_half_away(value, places)
    # rounded < 0, not the sign of -rounded: -0 compares false in both this
    # language and JavaScript, so -0.04 prints "0.0" and not "-0.0".
    return f"-{_digits(-rounded, places)}" if rounded < 0 else _digits(rounded, places)


def _plain_number(number: float) -> str:
    """A count as written in a sentence: 17, not 17.0, and never 1.23457e+06."""
    # Rounding to six decimals multiplies by a million, and past about 9e9 that
    # product can no longer hold an integer: 1234567890123 * 1e6 lands on
    # 1234567890123000064, so the sentence would read "1234567890123.000064
    # matches" and blame the number for the formatter's arithmetic. Above that
    # magnitude the value is a whole number, so it is written whole.
    if abs(number * 10.0**MAX_DECIMALS) > 2**53 - 1:
        return _digits(_round_half_away(number, 0), 0)
    text = _fixed(number, MAX_DECIMALS)
    if "." not in text:
        return text
    return text.rstrip("0").rstrip(".")


def _number(value) -> float:
    """A numeric slot value. A value that is not a finite number is a caller bug.

    ``None`` is refused rather than coerced, which is what this function has
    always done, and ``bool`` is now refused with it: ``float(True)`` is 1.0, so a
    boolean in a rate slot used to print "1 percent" here while TypeScript's
    ``Number(true)`` printed the same 1. A boolean is not a measurement and a
    null is not a zero, so both halves refuse both.
    """
    if value is None or isinstance(value, bool):
        raise ValueError(f"phrasebook: '{value}' is not a number")
    if isinstance(value, (int, float)):
        number = value
    else:
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"phrasebook: '{value}' is not a number") from exc
    if not math.isfinite(number):
        raise ValueError(f"phrasebook: '{value}' is not a number")
    return number


def _written(value) -> str:
    """A slot value as written, or as a plain count when it is a number.

    Only a string or a number is a word. ``None`` and a boolean used to reach the
    sentence as "None" and "True" where TypeScript wrote "undefined", "null" and
    "true", so a slot carrying free text could read differently on each side.
    ``verbatim`` is the format that carries free text and the book uses it 49
    times, so this is not a corner.
    """
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return _plain_number(value)
    raise ValueError(f"phrasebook: '{value}' is not a word")


def _format(value, spec: str) -> str:
    if spec == "plural" or spec.startswith("plural:"):
        # The book writes {n|plural:match|matches}: the first bar separates the
        # slot from its format, and the second separates the two word forms. The
        # number stays, so the slot renders as "1 match" or "4 matches".
        forms = spec[len("plural:") :].split("|") if spec.startswith("plural:") else spec.split("|")
        if len(forms) != 2:
            raise ValueError(f"phrasebook: plural format needs 2 forms: '{spec}'")
        number = _number(value)
        word = forms[0] if number == 1 else forms[1]
        return f"{_plain_number(number)} {word}"
    if spec == "digits":
        return _written(value)
    if spec in ("words", "verbatim"):
        return _written(value)
    number = _number(value)
    if spec == "1dp":
        return _fixed(number, 1)
    if spec == "signed_1dp":
        return f"{'+' if number > 0 else ''}{_fixed(number, 1)}"
    if spec == "pct0":
        return f"{_fixed(number, 0)} percent"
    if spec == "pct1":
        return f"{_fixed(number, 1)} percent"
    if spec == "signed_pct0":
        return f"{'+' if number > 0 else ''}{_fixed(number, 0)} percent"
    if spec == "signed_pct1":
        return f"{'+' if number > 0 else ''}{_fixed(number * 100, 1)} percent"
    if spec == "odds2":
        return _fixed(number, 2)
    raise ValueError(f"phrasebook: unknown format '{spec}'")


def phrase(code: str, params: dict | None = None, book_path=None) -> str:
    """Render one code. A missing code or slot raises: both are caller bugs."""
    params = params or {}
    book = load_phrasebook(book_path)
    entry = book.get(code)
    if entry is None:
        raise KeyError(f"phrasebook: no entry for code '{code}'")
    declared = entry.get("params") or {}
    for name in declared:
        if name not in params:
            raise KeyError(f"phrasebook: '{code}' needs the parameter '{name}'")

    def replace(match):
        name, spec = match.group(1), match.group(2)
        if name not in params:
            raise KeyError(f"phrasebook: '{code}' has no format for slot '{name}'")
        resolved = spec or declared.get(name)
        if isinstance(resolved, dict) or resolved is None:
            raise KeyError(f"phrasebook: '{code}' has no format for slot '{name}'")
        return _format(params[name], resolved)

    text = SLOT.sub(replace, entry["text"])
    return normalise(text)


def normalise(text: str) -> str:
    """The owner's 2026-10-03 decision: ORACLE is the subject of every
    sentence about a decision.

    The book says "The engine did not select X" because that was the plan's
    wording. This rewrites it on the way out, matching ``normalise`` in
    ``phrase.ts``, so the decision lives in one place per language and a
    template cannot reintroduce the other subject.
    """
    text = re.sub(r"\bThe engine\b", "ORACLE", text)
    # "the engine's own rule" -> "ORACLE's own rule". The possessive is kept, so
    # the result is a possessive ORACLE rather than ORACLE plus a stray "'s".
    text = re.sub(r"\bthe engine's\b", "ORACLE's", text)
    text = re.sub(r"\bthe engine\b", "ORACLE", text)
    return re.sub(r"\s+", " ", text).strip()


def phrase_type(code: str, book_path=None) -> str:
    """The STE sentence type of a code, which the linter needs for the word limit."""
    return load_phrasebook(book_path)[code]["type"]


def codes() -> list[str]:
    """Every code in the book, sorted. The coverage test diffs this against use."""
    return sorted(load_phrasebook())


def _main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("usage: python ste_phrase.py <code> [key=value ...]", file=sys.stderr)
        return 2
    params: dict = {}
    for pair in argv[2:]:
        key, _, raw = pair.partition("=")
        try:
            params[key] = json.loads(raw)
        except json.JSONDecodeError:
            params[key] = raw
    try:
        print(phrase(argv[1], params))
    except (KeyError, ValueError) as exc:
        print(f"ste_phrase: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv))
