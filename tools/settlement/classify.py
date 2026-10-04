"""Shared classifiers: market class and league family.

Both exist so that GROUPING in the mispricing report and the diversity caps uses
one definition rather than three ad-hoc ones. Unit-tested in test_audit.py.
"""
from __future__ import annotations

import re

# SportyBet market ids the audit prices. Grouped by the STRUCTURAL class the
# Mispricing Report reasons about — because the finding we care about is
# "2nd-Half Double Chance is systematically mispriced", not "market 90 is".
_MARKET_CLASS = {
    "1": "1X2", "10": "DC", "11": "DC", "12": "DC",
    "16": "DNB", "15": "DNB",
    "18": "Total O/U", "68": "1H Total", "90": "2H Total",
    "19": "Team Total H", "20": "Team Total A",
    "69": "FH Team Total H", "70": "FH Team Total A",
    "91": "2H Team Total H", "92": "2H Team Total A",
    "23": "DC", "24": "DC",
    "26": "BTTS", "27": "BTTS", "28": "BTTS",
    "74": "2H BTTS", "94": "2H BTTS",
    "29": "1H BTTS", "75": "1H BTTS", "95": "2H BTTS",
    "60": "1H 1X2", "83": "2H 1X2",
    "63": "1H 1X2", "85": "2H 1X2",
    "64": "1H 1X2", "86": "2H 1X2",
    "65": "1H AH", "66": "1H AH", "87": "2H AH", "88": "2H AH",
    "548": "2H DNB", "549": "2H DNB", "550": "2H DNB",
    "552": "1H DNB", "553": "2H DNB", "551": "2H DNB",
    "47": "Corners", "48": "Corners", "50": "Corners", "51": "Corners",
    "52": "Corners", "55": "Corners", "56": "Corners", "57": "Corners",
    "45": "Cards", "166": "Combo", "177": "Combo",
    "900300": "Combo", "900301": "Combo", "900302": "Combo", "900303": "Combo",
    "162": "Combo", "173": "Combo", "165": "Combo",
}

_GROUP_SUFFIX = re.compile(r"\s*[,—-]\s*(group|grp|division|div)\b[^,]*$", re.I)


def market_class(market_id: str | int | None, selection: str | None = None) -> str:
    """Structural class for a priced market. Unknown ids fall back on the
    selection text, then on 'Other' — never guessed into a class that would
    flatter a group's numbers."""
    cls = _MARKET_CLASS.get(str(market_id))
    if cls:
        return cls
    low = (selection or "").lower()
    if "2nd half" in low or low.startswith("2h"):
        if "draw no bet" in low:
            return "2H DNB"
        if "draw" in low and ("or" in low):
            return "2H DC"
        return "2H Other"
    if "1st half" in low or low.startswith("1h"):
        return "1H Other"
    if "draw no bet" in low:
        return "DNB"
    if "draw" in low and "or" in low:
        return "DC"
    if "both teams" in low or "gg" in low:
        return "BTTS"
    # [2026-09-27] Corners/Cards BEFORE the over/under test. These labels are
    # literally "Total Corners Over 9.5" / "Total Cards Over 3.5", so testing
    # for "over" first filed every corners and cards row into the goals-totals
    # class — silently merging three book markets into one Mispricing group and
    # inflating its n. (Ids 47/48/45 are mapped above, so this bites exactly the
    # label-only rows the fallback exists for.)
    if "corner" in low:
        return "Corners"
    if "card" in low:
        return "Cards"
    if "over" in low or "under" in low:
        return "Total O/U"
    return "Other"


def league_family(league: str | None) -> str:
    """League without its sub-group, for diversity caps and grouping.

    "Tercera Federacion, Group 7" -> "Tercera Federacion"
    "2. Liga, Division B, Group 2" -> "2. Liga"
    Women's/youth markers are KEPT as part of the family: they are a distinct
    pricing regime (the engine has a `youth/women goals-pivot` veto for exactly
    this reason), and collapsing them would let one soft-tier group satisfy the
    diversity cap by masquerading as the parent league.
    """
    name = (league or "").strip()
    if not name:
        return "Unknown"
    trimmed = _GROUP_SUFFIX.sub("", name).strip()
    if "," in trimmed:
        trimmed = trimmed.split(",", 1)[0].strip()
    return trimmed or name
