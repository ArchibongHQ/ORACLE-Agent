"""Youth, women's and reserve fixture rules for the story board (board fact-check 2026-11-30).

tools/hfpts_story_market.is_non_senior used one regex that (a) dropped the senior Rwandan club "Kabati Youth FC" because
"Youth" appeared anywhere in the name and (b) let reserve sides through when a club suffix followed the marker
("Foolad Khuzestan B FC"), when the marker was written as one word ("AL Rayyan Nextgen") or as a number
("FC Kolos Kovalivka 2"). This module holds the corrected rules so the story engine can delegate to it.
"""
import re

#: a marker anywhere in the team name
_ANYWHERE = re.compile(r"\b(Castilla|Futuro|Next ?Gen|Jong|Jeugd|Women|Womens|Ladies|Feminino|Femenino|Femminile|"
                       r"Primavera|Reserves?|Celta Fortuna|Bilbao Athletic)\b|\(R\)|\(W\)|\bU-?(15|16|17|18|19|20|21|23)\b",
                       re.I)
#: a marker only at the end of the name, optionally followed by a club-type word ("Foolad Khuzestan B FC");
#: "Youth" / "Academy" only count here, so a senior club called "Kabati Youth FC" is not a youth side
_SUFFIX = re.compile(r"((\s(B|II|W)|[\s-]2)(\s+(FC|SC|CF|FK|AC|SK))?|\s(Youth|Academy))$", re.I)
_LEAGUE = re.compile(r"women|femenin|frauen|youth|u-?(15|16|17|18|19|20|21|23)\b|reserve|\sW$", re.I)


def is_non_senior_team(name) -> bool:
    s = str(name or "").strip()
    return bool(_ANYWHERE.search(s) or _SUFFIX.search(s))


def is_non_senior(event) -> bool:
    """Youth, women's and reserve fixtures: not a senior-level story (owner 2026-11-29)."""
    e = event if isinstance(event, dict) else {}
    return bool(any(is_non_senior_team(e.get(k)) for k in ("home", "away"))
                or _LEAGUE.search(str(e.get("league") or "")))
