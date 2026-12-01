"""Youth, women's and reserve fixture rules for the story board (board fact-check 2026-11-30).

tools/hfpts_story_market.is_non_senior used one regex that (a) dropped the senior Rwandan club "Kabati Youth FC" because
"Youth" appeared anywhere in the name and (b) let reserve sides through when a club suffix followed the marker
("Foolad Khuzestan B FC"), when the marker was written as one word ("AL Rayyan Nextgen") or as a number
("FC Kolos Kovalivka 2"). This module holds the corrected rules so the story engine can delegate to it.

Owner 2026-12-01: no fixture is excluded by category any more. `classify` places each fixture in one of three classes
from its competition (senior / development / women_senior); the team-name markers above only decide when the
competition name carries none.
"""
import re

#: a marker anywhere in the team name
_ANYWHERE = re.compile(r"\b(Castilla|Futuro|Next ?Gen|Jong|Jeugd|Women|Womens|Ladies|Feminino|Femenino|Femminile|"
                       r"Primavera|Reserves?|Celta Fortuna|Bilbao Athletic)\b|\(R\)|\(W\)|\bU-?(15|16|17|18|19|20|21|23)\b",
                       re.I)
#: a marker only at the end of the name, optionally followed by a club-type word ("Foolad Khuzestan B FC");
#: "Youth" / "Academy" only count here, so a senior club called "Kabati Youth FC" is not a youth side
_SUFFIX = re.compile(r"((\s(B|II|W)|[\s-]2)(\s+(FC|SC|CF|FK|AC|SK))?|\s(Youth|Academy))$", re.I)


def is_non_senior_team(name) -> bool:
    s = str(name or "").strip()
    return bool(_ANYWHERE.search(s) or _SUFFIX.search(s))


SENIOR, DEVELOPMENT, WOMEN_SENIOR = "senior", "development", "women_senior"
#: the classes whose picks go to the NONSENIOR slip (owner 2026-11-30), never to a senior slip
NONSENIOR_CLASSES = (DEVELOPMENT, WOMEN_SENIOR)
CLASS_CAVEAT = {
    DEVELOPMENT: "development fixture (youth / U-age / reserve): thinner, less stable data than a senior match",
    WOMEN_SENIOR: "senior women's fixture: thinner data than senior men's football",
}
#: competition markers (owner 2026-12-01: the competition decides the class, not the team names)
_L_DEV = re.compile(r"youth|junior|primavera|next ?gen|development|reserve|\bu-?(15|16|17|18|19|20|21|23)\b", re.I)
_L_WOMEN = re.compile(r"women|femenin|feminin|frauen|ladies|\(w\)|\sW$", re.I)
_T_WOMEN = re.compile(r"\b(Women|Womens|Ladies|Feminino|Femenino|Femminile)\b|\(W\)|\sW$", re.I)


def _team_class(name):
    s = str(name or "").strip()
    if _T_WOMEN.search(s):
        return WOMEN_SENIOR
    return DEVELOPMENT if is_non_senior_team(s) else SENIOR


def classify(event):
    """(class, review_reason) of one fixture (owner 2026-12-01): 'senior', 'development' (U21 / U23 / youth / reserve)
    or 'women_senior'. The competition name decides: a U-age, youth or reserve competition is development (also when
    it is a women's one), a women's competition is women_senior, any other competition is senior even when one side
    is a B / reserve team (LaLiga 2: Real Oviedo v RC Celta Fortuna). Only a competition with no marker where BOTH
    sides are reserve / U-age teams is development from the names. review_reason is None when the class is placed;
    otherwise it says why, and the class is the provisional one read from the team names (the fixture is still
    analysed and listed in the board's review_queue)."""
    e = event if isinstance(event, dict) else {}
    league = str(e.get("league") or "").strip()
    tc = [_team_class(e.get(k)) for k in ("home", "away")]
    if not league:
        prov = WOMEN_SENIOR if WOMEN_SENIOR in tc else DEVELOPMENT if DEVELOPMENT in tc else SENIOR
        return prov, "no competition name on the fixture"
    if _L_DEV.search(league):
        return DEVELOPMENT, None
    if _L_WOMEN.search(league):
        return WOMEN_SENIOR, None
    if tc.count(WOMEN_SENIOR) == 2:
        return WOMEN_SENIOR, None
    if WOMEN_SENIOR in tc:
        return WOMEN_SENIOR, f"one women's side in a competition not named as women's ({league})"
    return (DEVELOPMENT if tc.count(DEVELOPMENT) == 2 else SENIOR), None


def fixture_class(event) -> str:
    return classify(event)[0]
