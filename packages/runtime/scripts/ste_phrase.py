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


def _format(value, spec: str) -> str:
    if spec.startswith("plural:"):
        # The book writes {n|plural:match|matches}: the first bar separates the
        # slot from its format, and the second separates the two word forms. The
        # number stays, so the slot renders as "1 match" or "4 matches".
        forms = spec[len("plural:") :].split("|")
        if len(forms) != 2:
            raise ValueError(f"phrasebook: plural format needs 2 forms: '{spec}'")
        number = value if isinstance(value, (int, float)) else _number(value)
        word = forms[0] if number == 1 else forms[1]
        return f"{_trim_number(number)} {word}"
    if spec == "digits":
        return str(value)
    if spec in ("words", "verbatim"):
        return str(value)
    number = value if isinstance(value, (int, float)) else _number(value)
    if spec == "1dp":
        return f"{number:.1f}"
    if spec == "signed_1dp":
        return f"+{number:.1f}" if number > 0 else f"{number:.1f}"
    if spec == "pct0":
        return f"{round(number)} percent"
    if spec == "pct1":
        return f"{number:.1f} percent"
    if spec == "signed_pct0":
        return f"{'+' if number > 0 else ''}{round(number)} percent"
    if spec == "signed_pct1":
        return f"{'+' if number > 0 else ''}{number * 100:.1f} percent"
    if spec == "odds2":
        return f"{number:.2f}"
    raise ValueError(f"phrasebook: unknown format '{spec}'")


def _number(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"phrasebook: '{value}' is not a number") from exc


def _trim_number(number: float) -> str:
    """A count as written in a sentence: 17, not 17.0."""
    return str(int(number)) if float(number).is_integer() else f"{number:g}"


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
