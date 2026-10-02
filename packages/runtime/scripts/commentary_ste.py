"""Rewrite scraped SportyBet commentary into a sentence we are responsible for.

The sidecar carries a `commentary` list per fixture: short sentences written by
SportyBet, not by ORACLE. They are full of contractions ("haven't"), synonyms
the report does not use ("games" for matches), and -ing forms. Rewriting them
would attribute our words to SportyBet, so the honest options are both: rewrite
what we can recognise with confidence, and show the rest as a labelled quote.

The distinction matters, so it is enforced rather than assumed. A pattern only
fires when it matches the WHOLE line and every captured group is non-empty. A
partial match would silently drop or invent information, which is worse than
showing the original.

Anything unmatched is returned with `matched=False`, and the renderer renders
that as a quote with a source line. Nothing is guessed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# ── the patterns ────────────────────────────────────────────────────────────
#
# Each is (compiled regex, phrasebook code, group names in order). The regex must
# match the whole line, and every named group must take part, or the line falls
# through to the quote path.

PATTERNS: list[tuple[re.Pattern, str, tuple[str, ...]]] = [
    # "X haven't won in their last 17 games."
    (
        re.compile(
            r"^(?P<team>.+?)\s+haven['’]t\s+won\s+in\s+(?:their|the)\s+last\s+"
            r"(?P<n>\d+)\s+games?\.?$",
            re.IGNORECASE,
        ),
        "commentary.no_win_streak",
        ("team", "n"),
    ),
    # "X haven't lost in their last N games."
    (
        re.compile(
            r"^(?P<team>.+?)\s+haven['’]t\s+lost\s+in\s+(?:their|the)\s+last\s+"
            r"(?P<n>\d+)\s+games?\.?$",
            re.IGNORECASE,
        ),
        "commentary.no_loss_streak",
        ("team", "n"),
    ),
    # "X have lost N away matches in a row" / "X are on a N-game losing run away"
    (
        re.compile(
            r"^(?P<team>.+?)\s+have\s+lost\s+(?P<n>\d+)\s+away\s+matches?\s+"
            r"(?:in\s+a\s+row|consecutively)\.?$",
            re.IGNORECASE,
        ),
        "commentary.away_loss_streak",
        ("team", "n"),
    ),
    (
        re.compile(
            r"^(?P<team>.+?)\s+have\s+won\s+(?P<n>\d+)\s+away\s+matches?\s+"
            r"(?:in\s+a\s+row|consecutively)\.?$",
            re.IGNORECASE,
        ),
        "commentary.away_win_streak",
        ("team", "n"),
    ),
    # "X have drawn N away matches in a row"
    (
        re.compile(
            r"^(?P<team>.+?)\s+have\s+drawn\s+(?P<n>\d+)\s+away\s+matches?\s+"
            r"(?:in\s+a\s+row|consecutively)\.?$",
            re.IGNORECASE,
        ),
        "commentary.away_draw_streak",
        ("team", "n"),
    ),
    # "X's home record this season: W-D-L"
    (
        re.compile(
            r"^(?P<team>.+?)['’]s\s+home\s+record\s+this\s+season\s*:\s*"
            r"(?P<w>\d+)\s*-\s*(?P<d>\d+)\s*-\s*(?P<l>\d+)\s*$",
            re.IGNORECASE,
        ),
        "commentary.home_record",
        ("team", "w", "d", "l"),
    ),
    # "X's away record this season: W-D-L"
    (
        re.compile(
            r"^(?P<team>.+?)['’]s\s+away\s+record\s+this\s+season\s*:\s*"
            r"(?P<w>\d+)\s*-\s*(?P<d>\d+)\s*-\s*(?P<l>\d+)\s*$",
            re.IGNORECASE,
        ),
        "commentary.away_record",
        ("team", "w", "d", "l"),
    ),
    # "X are unbeaten in N games"
    (
        re.compile(
            r"^(?P<team>.+?)\s+(?:are|is|have\s+been)\s+unbeaten\s+in\s+"
            r"(?:their|the\s+last\s+)?(?P<n>\d+)\s+games?\.?$",
            re.IGNORECASE,
        ),
        "commentary.unbeaten_streak",
        ("team", "n"),
    ),
    # "X have not scored in N games"
    (
        re.compile(
            r"^(?P<team>.+?)\s+have\s+not\s+scored\s+in\s+(?:their|the\s+last\s+)?"
            r"(?P<n>\d+)\s+games?\.?$",
            re.IGNORECASE,
        ),
        "commentary.no_goals_streak",
        ("team", "n"),
    ),
]


@dataclass(frozen=True)
class Commentary:
    """One commentary line, either rewritten or kept as a quote."""

    original: str
    text: str
    matched: bool
    code: str | None = None


def rewrite(line: str, phrase) -> Commentary:
    """Rewrite one line, or keep it as a quote.

    ``phrase`` is the phrasebook's callable, injected so this module does not
    import from the engine or reach for a path. The renderer passes
    ``ste_phrase.phrase``; the tests pass a stub.
    """
    raw = (line or "").strip()
    if not raw:
        return Commentary(original=raw, text="", matched=False)

    for pattern, code, groups in PATTERNS:
        match = pattern.match(raw)
        if not match:
            continue
        params = {name: match.group(name) for name in groups}
        # A pattern that did not take part in the match is a bug in the pattern,
        # not a line to skip quietly.
        if any(value is None for value in params.values()):
            continue
        try:
            text = phrase(code, params)
        except (KeyError, ValueError):
            # The code is not in the book. Fall through to the quote path rather
            # than losing the line: an unrewritable line is still information.
            continue
        return Commentary(original=raw, text=text, matched=True, code=code)

    return Commentary(original=raw, text=raw, matched=False)


def rewrite_all(lines, phrase) -> list[Commentary]:
    """Rewrite every line, keeping the order."""
    return [rewrite(line, phrase) for line in (lines or [])]


def match_rate(lines, phrase) -> tuple[int, int]:
    """How many lines converted, out of how many non-empty ones.

    The plan sets a target of 80%. This returns the raw numbers so the caller can
    decide, rather than hiding the ratio.
    """
    converted = 0
    total = 0
    for item in rewrite_all(lines, phrase):
        if not item.original:
            continue
        total += 1
        converted += 1 if item.matched else 0
    return converted, total
