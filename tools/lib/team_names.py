"""
team_names.py — Single source of truth for team-name normalisation (audit M2-1).

Every Python tool that joins match data across sources MUST use
``normalise_team`` so that football-data.co.uk abbreviations ("Man United",
"Nott'm Forest", "Sheffield Utd", "Wolves"), Understat full names
("Manchester United", "Paris Saint Germain"), Beat-the-Bookie/odds-portal
names ("Newcastle Utd", "B. Monchengladbach") and slehkyi/Kaggle variants all
collapse to the SAME canonical key.

Semantics (inherited from gbm_residual.py, the historical base):
  lowercase -> transliterate diacritics to ASCII -> strip non-alphanumerics
  (keep spaces) -> collapse whitespace -> alias lookup.

[2026-09-23 Q2 / B3 — diacritic FOLD + empty-key guard]
The old fold DELETED any character outside [a-z0-9\\s], so an accent was not
transliterated but dropped: "Saarbrücken" -> "saarbrcken" while a source that
wrote "Saarbrucken" -> "saarbrucken" — the same club got TWO keys and the join
missed. The B1 unmatched-fixture dump (.tmp/unmatched_fixtures.txt, 09-22)
carries exactly that class: the same DFB-Pokal fixture twice, once as
"Saarbrücken vs Hertha BSC" and once as "Saarbrucken vs Hertha Berlin", plus
Marítimo / Académico de Viseu. Folding (NFKD + drop combining marks, with the
non-decomposing letters ß/ø/ł/æ/... transliterated) makes both sides agree.

Second defect, same dump audit: a fully non-Latin name folded to NOTHING
("Динамо Киев" -> ""), so every Cyrillic club shared the SAME '' key — two
distinct clubs silently merging. If no ASCII letter survives the fold, the
lowercased, punctuation-stripped ORIGINAL is kept instead, so a name we cannot
romanise stays a distinct (unmatched) name rather than a collision.

Same slice, second half: the dump's remaining miss class is a LANGUAGE variant
of one club (English feed spelling vs the club's own): "Viktoria Cologne" /
"Viktoria Köln", "1. FC Nuremberg" / "1. FC Nürnberg", "1860 Munich" /
"1860 München", "Sparta Prague" / "Sparta Praha". Those pairs are added below
so BOTH sides collapse whichever spelling a provider sends. Deliberately NOT
added: truly ambiguous bare names ("Bohemians" = Bohemians Praha AND Bohemian
FC Dublin) — a wrong match is worse than an unmatched fixture, so a name with
two real clubs stays distinct and the fixture reports INSUFFICIENT instead.

Scope note (evidence, 09-22 dump): only the cross-spelling rows are
alias-fixable. The K League / Chinese Super League / NZ National League /
Liga de Expansión MX rows are missing from the results feed entirely — no
alias can conjure them; they stay unmatched and visible.

Guarantees enforced at import time:
  * every key in TEAM_ALIASES is stored both raw-lowercased (so callers that
    look up pre-regex strings, e.g. scrape_fixtures country dedup, still hit)
    and regex-normalised;
  * every VALUE is a fixed point of ``normalise_team`` (alias chains are
    resolved), which makes ``normalise_team`` idempotent.

Merged alias sources (superset):
  - tools/gbm_residual.py  _TEAM_ALIASES   (base — wins on conflict)
  - tools/scrape_fixtures.py _COUNTRY_ALIASES
  - new entries closing the OTS/AH 0-hit join gap (fdco abbreviations vs
    Beat-the-Bookie / Understat full names).

NOT merged: gbm_residual._CLUBELO_ALIASES — it maps names to ClubElo DISPLAY
names ("Man City", "Nottm Forest") used as keys of the ClubElo ratings dict.
Merging it would conflict with every canonical value here and break Elo
lookups; it stays a provider-specific map in gbm_residual.py.
"""
from __future__ import annotations

import re
import unicodedata

_NONALNUM_RE = re.compile(r"[^a-z0-9\s]")
# Punctuation-only strip that KEEPS every Unicode letter (fallback path).
_NONLETTER_RE = re.compile(r"[^\w\s]", re.UNICODE)
_HAS_ASCII_LETTER_RE = re.compile(r"[a-z]")
_WS_RE = re.compile(r"\s+")

# Letters that NFKD does NOT decompose, hand-transliterated (the standard
# ASCII spellings used by sports feeds): German ß, Nordic/German ø, Polish ł,
# Danish/Norwegian æ/ø, Icelandic þ/ð, Turkish dotless ı, Croatian đ, ...
_SPECIAL_LETTERS = str.maketrans({
    "ß": "ss", "æ": "ae", "œ": "oe", "ø": "o", "đ": "d", "ð": "d",
    "ł": "l", "þ": "th", "ı": "i", "ħ": "h", "ŋ": "n", "ĸ": "k",
})


def _fold_diacritics(name: str) -> str:
    """Transliterate a name to ASCII letters: hand-mapped specials, then
    NFKD with combining marks dropped ("ü" -> "u", "é" -> "e"). Never DELETES
    a letter (the pre-2026-09-23 behaviour that split "Saarbrücken" from
    "Saarbrucken")."""
    s = str(name).lower().translate(_SPECIAL_LETTERS)
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c))


def _norm_raw(name: str) -> str:
    """Lowercase, TRANSLITERATE diacritics to ASCII, strip punctuation,
    collapse whitespace.

    [Q2 guard] If nothing ASCII survived (a fully non-Latin name, e.g.
    Cyrillic), keep the lowercased punctuation-stripped original: deleting it
    would give every such club the same '' key and merge distinct teams.
    """
    s = _NONALNUM_RE.sub("", _fold_diacritics(name))
    s = _WS_RE.sub(" ", s).strip()
    if _HAS_ASCII_LETTER_RE.search(s):
        return s
    fallback = _WS_RE.sub(" ", _NONLETTER_RE.sub("", str(name).lower())).strip()
    return fallback or s


# Raw alias entries.  Keys may contain punctuation (they are normalised AND
# kept raw-lowercased); values are canonicalised + chain-resolved below.
_RAW_ALIASES: dict[str, str] = {
    # ── gbm_residual.py base (football-data.co.uk → Understat) ──
    "man city":              "manchester city",
    "man united":            "manchester united",
    "man utd":               "manchester united",
    "newcastle":             "newcastle united",
    "nott'm forest":         "nottingham forest",
    "nottm forest":          "nottingham forest",
    "wolves":                "wolverhampton wanderers",
    "spurs":                 "tottenham hotspur",
    "tottenham":             "tottenham hotspur",
    "west brom":             "west bromwich albion",
    "sheffield utd":         "sheffield united",
    "sheff utd":             "sheffield united",
    "sheff wed":             "sheffield wednesday",
    "leicester":             "leicester city",
    "brighton":              "brighton and hove albion",
    "norwich":               "norwich city",
    "cardiff":               "cardiff city",
    "swansea":               "swansea city",
    "stoke":                 "stoke city",
    "hull":                  "hull city",
    "ipswich":               "ipswich town",
    "luton":                 "luton town",
    "burnley":               "burnley",
    "brentford":             "brentford",
    "celta":                 "celta vigo",
    "atletico madrid":       "atletico de madrid",
    "atletico":              "atletico de madrid",
    "real betis":            "real betis",
    "betis":                 "real betis",
    "sociedad":              "real sociedad",
    "real sociedad":         "real sociedad",
    "hertha":                "hertha bsc",
    "hertha bsc berlin":     "hertha bsc",
    "rb leipzig":            "rasenballsport leipzig",
    "eintracht frankfurt":   "frankfurt",
    "bayer leverkusen":      "bayer 04 leverkusen",
    "leverkusen":            "bayer 04 leverkusen",
    "schalke":               "fc schalke 04",
    "schalke 04":            "fc schalke 04",
    "hannover":              "hannover 96",
    "mainz":                 "1 fsv mainz 05",
    "mainz 05":              "1 fsv mainz 05",
    "freiburg":              "sport-club freiburg",
    "sc freiburg":           "sport-club freiburg",
    "augsburg":              "fc augsburg",
    "wolfsburg":             "vfl wolfsburg",
    "inter":                 "internazionale",
    "inter milan":           "internazionale",
    "ac milan":              "milan",
    "verona":                "hellas verona",
    "hellas verona fc":      "hellas verona",
    "spal":                  "spal 2013",
    "chievo":                "chievo verona",
    "cagliari":              "cagliari",
    "psg":                   "paris saint-germain",
    "paris sg":              "paris saint-germain",
    "st etienne":            "saint-etienne",
    "saint etienne":         "saint-etienne",
    "lyon":                  "olympique lyonnais",
    "marseille":             "olympique de marseille",
    "nantes":                "fc nantes",
    "rennes":                "stade rennais fc",
    "stade rennais":         "stade rennais fc",
    "bordeaux":              "girondins de bordeaux",
    "lille":                 "losc lille",
    "losc":                  "losc lille",
    "monaco":                "as monaco",
    "nice":                  "ogc nice",
    "strasbourg":            "rc strasbourg alsace",
    "metz":                  "fc metz",
    "reims":                 "stade de reims",
    # ── bridges: old hyphenated canonicals → Understat raw-normalised form ──
    # (the gbm values above contain "-" which their own regex strips, so they
    #  never matched the Understat side; these entries chain-resolve the gap)
    "paris saintgermain":    "paris saint germain",
    "paris saint germain":   "paris saint germain",
    # ── OTS/AH gap: Beat-the-Bookie / odds-portal / Understat variants ──
    # England
    "newcastle utd":         "newcastle united",
    "nottingham":            "nottingham forest",
    "sheffield wed":         "sheffield wednesday",
    "sheffield weds":        "sheffield wednesday",
    "qpr":                   "queens park rangers",
    "peterboro":             "peterborough",
    "oxford utd":            "oxford",
    "oxford united":         "oxford",
    # Spain
    "ath madrid":            "atletico de madrid",
    "atl madrid":            "atletico de madrid",
    "ath bilbao":            "athletic club",
    "athletic bilbao":       "athletic club",
    "espanol":               "espanyol",
    "sp gijon":              "sporting gijon",
    "gijon":                 "sporting gijon",
    "vallecano":             "rayo vallecano",
    "granada cf":            "granada",
    "dep la coruna":         "la coruna",
    "deportivo la coruna":   "la coruna",
    "real valladolid":       "valladolid",
    # Germany
    "ein frankfurt":         "frankfurt",
    "m'gladbach":            "borussia monchengladbach",
    "mgladbach":             "borussia monchengladbach",
    "gladbach":              "borussia monchengladbach",
    "b monchengladbach":     "borussia monchengladbach",
    "borussia mgladbach":    "borussia monchengladbach",
    "borussia dortmund":     "dortmund",
    "bvb":                   "dortmund",
    "koln":                  "fc koln",
    "1 fc koln":             "fc koln",
    "fc cologne":            "fc koln",
    "cologne":               "fc koln",
    "hamburger sv":          "hamburg",
    "vfb stuttgart":         "stuttgart",
    "hertha berlin":         "hertha bsc",
    "sv werder bremen":      "werder bremen",
    "arminia bielefeld":     "bielefeld",
    "fortuna duesseldorf":   "fortuna dusseldorf",
    "dusseldorf":            "fortuna dusseldorf",
    "nuernberg":             "nurnberg",
    "leipzig":               "rasenballsport leipzig",
    "hannover 96":           "hannover 96",
    # Italy
    "as roma":               "roma",
    # France
    "gfc ajaccio":           "ajaccio gfco",
    "ac ajaccio":            "ajaccio",
    "sc bastia":             "bastia",
    # Netherlands
    "psv":                   "psv eindhoven",
    "ga eagles":             "go ahead eagles",
    "breda":                 "nac breda",
    "az alkmaar":            "az alkmaar",
    # Portugal
    "fc porto":              "porto",
    "braga":                 "sp braga",
    "sporting":              "sp lisbon",
    "sporting cp":           "sp lisbon",
    "sporting lisbon":       "sp lisbon",
    "ferreira":              "pacos ferreira",
    "pacos de ferreira":     "pacos ferreira",
    "u madeira":             "uniao madeira",
    "vitoria guimaraes":     "guimaraes",
    # Belgium
    "club brugge kv":        "club brugge",
    "cercle brugge ksv":     "cercle brugge",
    "kv mechelen":           "mechelen",
    "st liege":              "standard",
    "standard liege":        "standard",
    "zulte waregem":         "waregem",
    # Scotland
    "inverness":             "inverness c",
    "dundee utd":            "dundee united",
    "dundee fc":             "dundee",
    # ── scrape_fixtures.py _COUNTRY_ALIASES (cross-source fixture dedup) ──
    "czech republic":        "czechia",
    "türkiye":               "turkey",
    "turkiye":               "turkey",
    "côte d'ivoire":         "ivory coast",
    "cote divoire":          "ivory coast",
    "ivory coast":           "ivory coast",
    "bosnia and herzegovina": "bosnia herzegovina",
    "bosnia & herzegovina":  "bosnia herzegovina",
    "republic of ireland":   "ireland",
    "northern mariana islands": "nmi",
    "democratic republic of congo": "dr congo",
    "cape verde":            "cabo verde",
    "south korea":           "korea",
    "korea republic":        "korea",
    "football union of russia": "russia",
    "chinese taipei":        "taiwan",
    # ── [2026-09-23 Q2 / B3] dump-evidenced LANGUAGE variants of ONE club ──
    # .tmp/unmatched_fixtures.txt (09-22) spells the same DFB-Pokal fixture two
    # ways ("Saarbrücken vs Hertha BSC" / "Saarbrucken vs Hertha Berlin") — the
    # fold above closes the accent half; these entries close the translation
    # half. Both spellings of a pair must land on ONE key; a variant is only
    # listed when it cannot denote a different club.
    "viktoria cologne":      "viktoria koln",
    "viktoria koln":         "viktoria koln",
    "1. fc nuremberg":       "nurnberg",
    "1 fc nuremberg":        "nurnberg",
    "1. fc nurnberg":        "nurnberg",
    "1 fc nurnberg":         "nurnberg",
    "1860 munchen":          "1860 munich",
    "sparta praha":          "sparta prague",
    "slavia praha":          "slavia prague",
    # NOTE: "bohemians" is intentionally absent — it names BOTH Bohemians Praha
    # and Bohemian FC (Dublin). Mapping it would silently join the wrong club;
    # an unmatched fixture is the honest outcome.
}


def _build_aliases(raw: dict[str, str]) -> dict[str, str]:
    aliases: dict[str, str] = {}
    for k, v in raw.items():
        nv = _norm_raw(v)
        for key in {k.strip().lower(), _norm_raw(k)}:
            if key:
                aliases[key] = nv
    # Resolve alias chains so every value is a fixed point (idempotence).
    for key in list(aliases):
        seen = {key}
        val = aliases[key]
        while val in aliases and aliases[val] != val and val not in seen:
            seen.add(val)
            val = aliases[val]
        aliases[key] = val
    return aliases


TEAM_ALIASES: dict[str, str] = _build_aliases(_RAW_ALIASES)


def normalise_team(name: str) -> str:
    """
    Canonicalise a team (or national-side) name for cross-source joins.

    Lowercase, strip punctuation, collapse whitespace, then alias lookup.
    Idempotent: normalise_team(normalise_team(x)) == normalise_team(x).
    """
    s = _norm_raw(str(name))
    return TEAM_ALIASES.get(s, s)
