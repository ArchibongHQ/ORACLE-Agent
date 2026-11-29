"""Raw-field coverage guard for the saved gismo captures (WS8 item 3).

For every raw gismo response saved under tools/fixtures/gismo/, every top-level
field and every per-entity field (match / team / table-row / player / stadium ...)
must be EITHER

  * listed in PARSED_RAW_FIELDS (tools/scrape_fixtures.py reads it), OR
  * listed in IGNORED_RAW_FIELDS with a one-line reason.

A field Sportradar adds to a response therefore FAILS this test instead of being
dropped silently; the author then has to decide: parse it (and give it a
contract/data_ledger.json entry and a consumer) or ignore it with a reason.

Keys are "<query family>.<level>". A reason starting with "CANDIDATE:" marks a field
that is real data but has no consumer yet - the explicit backlog, not a verdict.
"""
import glob
import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
GISMO_DIR = ROOT / "fixtures" / "gismo"
SCRAPER_SRC = (ROOT / "scrape_fixtures.py").read_text(encoding="utf-8")

META = "gismo object metadata (doc type / internal ids / flags); no football signal"
STATE = "live/finished match state; the pre-match scrape does not read it (results come from the lastx/results fetchers)"
DUP = "duplicate of data parsed elsewhere in the same response"

PARSED_RAW_FIELDS: dict[str, set[str]] = {
    "match_info.top": {"match", "stadium", "referee", "statscoverage"},
    "match_info.match": {"_seasonid", "_tid", "teams", "weather", "pitchcondition", "temperature", "wind"},
    "match_info.referee": {"_id", "name"},
    "match_info.stadium": {"name", "city", "country", "capacity", "googlecoords", "pitchsize"},
    "match_squads.top": {"home", "away"},
    "match_squads.side": {"startinglineup"},
    "match_squads.lineup": {"formation", "players"},
    "match_squads.lineup_player": {"playerid", "playername"},
    "stats_season_fixtures.top": {"name", "tournaments", "matches"},
    "stats_season_fixtures.match": {
        "_id", "_tid", "teams", "time", "result", "periods",
        "postponed", "canceled", "walkover", "retired", "disqualified",
    },
    "stats_season_injuries.row": {"uniqueteam", "status", "player"},
    "stats_season_overunder.top": {"league", "stats"},
    "stats_season_overunder.league": {"matches", "goalsscored", "ft"},
    "stats_season_overunder.team": {"matches", "homematches", "awaymatches", "total", "home", "away"},
    "stats_season_tables.top": {"tables"},
    "stats_season_tables.table": {"tablerows", "totalrows"},
    "stats_season_tables.row": {
        "team", "pos", "total", "home", "away",
        "winTotal", "drawTotal", "lossTotal", "goalsForTotal", "goalsAgainstTotal", "goalDiffTotal", "pointsTotal",
        "winHome", "drawHome", "lossHome", "goalsForHome", "goalsAgainstHome", "pointsHome", "posHome",
        "winAway", "drawAway", "lossAway", "goalsForAway", "goalsAgainstAway", "pointsAway", "posAway",
    },
    "stats_season_teampositionhistory.top": {"currentseason", "teamcount"},
    "stats_season_teampositionhistory.row": {"round", "position"},
    "stats_season_teamscoringconceding.top": {"stats"},
    "stats_season_teamscoringconceding.stats": {"totalmatches", "scoring", "conceding"},
    "stats_season_teamscoringconceding.scoring": {
        "goalsscored", "goalsscoredaverage", "bothteamsscoredaverage", "failedtoscoreaverage",
        "scoringathalftimeaverage", "goalsscoredfirsthalf", "goalsscoredfirsthalfaverage", "goalsbyminutes",
    },
    "stats_season_teamscoringconceding.conceding": {
        "goalsconceded", "goalsconcededaverage", "goalsconcededfirsthalf", "goalsconcededfirsthalfaverage",
        "cleansheetsaverage", "goalsbyminutes",
    },
    "stats_season_uniqueteamstats.top": {"stats"},
    "stats_season_uniqueteamstats.team": {
        "matches", "goals_scored", "goals_conceded", "shots_on_goal", "shots_off_goal", "shots_blocked",
        "corner_kicks", "ball_possession", "offside", "freekicks", "yellow_cards", "red_cards", "clean_sheet",
    },
    "stats_team_averagesquad.top": {"players", "formation", "averagestartingxiage"},
    "stats_team_averagesquad.player": {"_id", "name"},
    "stats_team_info.top": {
        "team", "manager", "stadium", "homejersey", "awayjersey", "awayjersey2", "gkjersey",
        "twitter", "hashtag", "matchup",
    },
    "stats_team_info.manager": {"name", "membersince"},
    "stats_team_info.stadium": {"name", "city", "country", "capacity", "googlecoords", "pitchsize"},
    "stats_team_nextx.top": {"matches", "tournaments"},
    "stats_team_nextx.match": {"_id", "_tid", "teams", "time", "postponed", "canceled"},
    "stats_season_teamdisciplinary.top": {"stats"},
    "stats_season_teamdisciplinary.stats": {
        "yellowcardsaverage", "yellowredcardsaverage", "redcardsaverage", "penaltiesawardedagainstaverage",
    },
    "stats_team_lastxextended.top": {"team", "matches"},
    "stats_team_lastxextended.match": {"teams", "corners", "time", "result", "periods", "postponed", "canceled"},
}

_STADIUM_IGNORED = {
    "_doc": META,
    "_id": "stadium id; equals match.stadiumid, no consumer",
    "description": "free-text stadium description, empty in every capture",
    "state": "state/region of the stadium; city + country are kept",
    "cc": "country-code object; the country name is kept",
    "constryear": "CANDIDATE: construction year, no model use shown",
    "hometeams": "teams that play at the stadium; the team_info call already identifies the home side",
}

IGNORED_RAW_FIELDS: dict[str, dict[str, str]] = {
    "match_info.top": {
        "_doc": META,
        "cities": "city list; the venue city comes from stadium.city",
        "tournament": "competition record; the season/competition name arrives in stats_season_* docs",
        "uniquetournament": "competition record; as above",
        "sport": "always soccer on this route",
        "realcategory": "country/category label; the league name comes from the SportyBet listing",
        "season": "season label/dates; the season id is read from match._seasonid",
        "manager": "per-side manager WITHOUT membersince; tenure comes from stats_team_info.manager.membersince",
        "jerseys": "kit colours; report-only, parsed from stats_team_info instead",
    },
    "match_info.match": {
        "_doc": META, "_doctype": META, "_sid": META, "_rcid": META, "_utid": META,
        "_id": "the queried match id itself",
        "_dt": "kickoff datetime; the listing already carries kickoff_utc",
        "round": "round number; not used", "roundname": "round label; not used", "week": "week number; not used",
        "coverage": "per-match coverage flags; the season-level statscoverage is what the scraper stamps",
        "result": STATE, "periods": STATE, "status": STATE, "matchstatus": STATE, "ended_uts": STATE,
        "updated_uts": STATE, "p": STATE, "ptime": STATE, "timeinfo": STATE, "removed": STATE,
        "postponed": STATE, "cancelled": STATE, "walkover": STATE, "cards": STATE,
        "facts": "match fun-facts flags; the funfacts text comes from match_funfacts",
        "localderby": "CANDIDATE: local-derby flag, no consumer yet",
        "stadiumid": "pointer into match_info.stadium, which is embedded in the same response",
        "tobeannounced": STATE, "numberofperiods": "always 2 for football", "periodlength": "always 45",
        "overtimelength": "extra-time length; cup-only", "hf": "unknown half-time flag; no consumer",
        "windadvantage": "CANDIDATE: Sportradar wind-advantage side, semantics unverified, no consumer",
    },
    "match_info.referee": {
        "_doc": META,
        "birthdate": "CANDIDATE: referee age, no consumer",
        "nationality": "CANDIDATE: referee nationality, no consumer",
        "haslogo": META,
    },
    "match_info.stadium": dict(_STADIUM_IGNORED),
    "match_squads.top": {
        "match": DUP + " (match_info)",
        "previous": "previous-match pointer; not used",
        "players": "player-id -> profile dictionary; names are already in startinglineup",
        "events": "match events (goals/cards/subs); post-match, settlement uses the results fetchers",
    },
    "match_squads.side": {
        "substitutes": "bench list; availability compares the starting XI only",
        "manager": "touchline manager; tenure comes from stats_team_info",
        "substitutions": STATE,
    },
    "match_squads.lineup_player": {
        "_type": META, "order": "shirt order in the formation", "matchpos": "formation slot label",
        "pos": "position letter; not used", "shirtnumber": "not used", "name": "formation slot name (e.g. Goalie)",
    },
    "stats_season_fixtures.top": {"currentseasonid": "season id echo; the season id is already known"},
    "stats_season_fixtures.match": {
        "_doc": META, "_doctype": META, "_rcid": META, "_sid": META, "_utid": META,
        "_seasonid": "season id echo",
        "bestof": "cup-tie format; not used", "comment": "free-text note; not used",
        "inlivescore": "True on every row, finished or not (live-checked), so useless as a finished flag",
        "neutralground": "CANDIDATE: neutral-ground flag for the HFA term, no consumer yet",
        "numberofperiods": "always 2", "round": "round number; not used", "roundname": "round label; not used",
        "stadiumid": "stadium pointer; venue comes from match_info", "status": "null in captures; finished is derived from result + kickoff time",
        "tobeannounced": STATE, "week": "week number; not used",
    },
    "stats_season_injuries.row": {
        "_doc": META, "_id": META,
        "_playerid": DUP + " (player._id)",
        "_tid": "0 on every row",
    },
    "stats_season_overunder.top": {"season": "season name/dates; the season id comes from match_info"},
    "stats_season_overunder.league": {
        "conceded": "league conceded == scored (symmetric), so goalsscored is enough",
        "p1": "league first-half over/under lines; only the league goals averages are stored, per-team halves cover the rest",
        "p2": "league second-half over/under lines; as above",
        "home": "league home-only block (only league.totals feeds stats.league)",
        "away": "league away-only block (as above)",
        "totals": "the level's own container key",
    },
    "stats_season_overunder.team": {
        "team": "team identity; the block is keyed by uid already",
        "conceded": "per-team conceded totals; goals come from stats_season_teamscoringconceding",
        "goalsscored": "per-team goals totals; as above",
        "winrate": "season win rate; standings carry W/D/L",
    },
    "stats_season_tables.top": {
        "name": "table title", "currentseasonid": "season id echo",
    },
    "stats_season_tables.table": {
        "_id": META, "abbr": "label", "currentround": "CANDIDATE: current round number, no consumer",
        "end": "table end date", "groupname": "group label", "leaguetypeid": META, "matchtype": META,
        "maxrounds": "CANDIDATE: total rounds, no consumer", "name": "table title", "order": META,
        "parenttableid": META, "parenttableids": META, "presentationid": META, "seasonid": "season id echo",
        "seasontype": META, "seasontypename": META, "seasontypeunique": META, "start": "table start date",
        "tabletype": META, "tournamentid": META,
    },
    "stats_season_tables.row": {
        "_doc": META, "_id": META,
        "changeTotal": "position change since last round; trend comes from teampositionhistory",
        "changeHome": "as changeTotal", "changeAway": "as changeTotal",
        "goalDiffHome": "derivable: goalsForHome - goalsAgainstHome",
        "goalDiffAway": "derivable: goalsForAway - goalsAgainstAway",
        "sortPositionTotal": "tie-break ordering of pos", "sortPositionHome": "tie-break ordering of posHome",
        "sortPositionAway": "tie-break ordering of posAway",
    },
    "stats_season_teampositionhistory.top": {"roundcount": "total rounds; trend uses the rounds actually played"},
    "stats_season_teampositionhistory.row": {
        "_doc": META, "seasonid": "season id echo", "matchid": "match behind each round's position; not used",
    },
    "stats_season_teamscoringconceding.top": {"team": "team identity; the doc is keyed by uid already"},
    "stats_season_teamscoringconceding.stats": {
        "totalwins": "wins; standings carry W/D/L",
        "averagegoalsbyminutes": "league-wide band averages, not the team's; team bands are in scoring/conceding.goalsbyminutes",
    },
    "stats_season_teamscoringconceding.scoring": {
        "atleastonegoal": "= matches - failedtoscore", "atleastonegoalaverage": "= 1 - failedtoscoreaverage",
        "bothteamsscored": "count; the average is parsed", "failedtoscore": "count; the average is parsed",
        "goalmarginatvictoryaverage": "CANDIDATE: margin of victory, no consumer yet",
        "halftimegoalmarginatvictoryaverage": "CANDIDATE: half-time margin of victory, no consumer yet",
        "scoringatfulltime": "count; derivable", "scoringatfulltimeaverage": "derivable",
        "scoringathalftime": "count; the average is parsed",
    },
    "stats_season_teamscoringconceding.conceding": {
        "cleansheets": "count; the average is parsed",
        "minutespergoalconceded": "CANDIDATE: minutes per goal conceded, no consumer yet",
    },
    "stats_season_uniqueteamstats.team": {
        "uniqueteam": "team identity; the block is keyed by uid already",
        "cards_given": "= yellow + red + yellowred; the parts are parsed",
        "yellowred_cards": "CANDIDATE: second-yellow count, no consumer yet",
        "penalty_fail_count": "CANDIDATE: penalties missed, no consumer yet",
        "penalty_success_count": "CANDIDATE: penalties scored, no consumer yet",
        "shots_hit_woodwork": "CANDIDATE: woodwork hits, no consumer yet",
    },
    "stats_team_averagesquad.player": {"position": "position object; not used by the availability compare"},
    "stats_team_info.top": {
        "tournaments": "competitions the team plays in; next-match competition names come from stats_team_nextx.tournaments",
    },
    "stats_team_info.manager": {
        "_doc": META, "_id": "manager id; no consumer", "haslogo": META,
        "birthdate": "CANDIDATE: manager age, no consumer",
        "nationality": "CANDIDATE: manager nationality, no consumer",
        "primarypositiontype": META,
    },
    "stats_team_info.stadium": dict(_STADIUM_IGNORED),
    "stats_team_nextx.top": {
        "team": "team identity; the query is keyed by uid",
        "uniquetournaments": "competition records; the tournaments map carries the names",
        "realcategories": "country/category records; not used",
    },
    "stats_team_nextx.match": {
        "_doc": META, "_doctype": META, "_rcid": META, "_sid": META, "_utid": META, "_seasonid": "season id echo",
        "bestof": "cup-tie format", "comment": "free-text note",
        "cuproundmatchnumber": "cup-round bookkeeping", "cuproundnumberofmatches": "cup-round bookkeeping",
        "inlivescore": "True on every row; not a usable flag", "neutralground": "CANDIDATE: neutral-ground flag, no consumer",
        "matchdifficultyrating": "CANDIDATE: Sportradar difficulty rating, no consumer yet",
        "numberofperiods": "always 2", "periods": STATE, "result": STATE, "retired": STATE, "round": "round number",
        "roundname": "round label", "stadiumid": "stadium pointer", "status": STATE,
        "tobeannounced": STATE, "walkover": STATE, "disqualified": STATE, "week": "week number",
    },
}

_COUNT = "count; the per-match average is parsed"

IGNORED_RAW_FIELDS.update({
    "stats_season_teamdisciplinary.top": {"team": "team identity; the query is keyed by uid already"},
    "stats_season_teamdisciplinary.stats": {
        "totalmatches": "sample size; the averages are already per match",
        "yellowcards": _COUNT, "yellowredcards": _COUNT, "redcards": _COUNT,
        "penaltiesawardedagainst": _COUNT,
    },
    "stats_team_lastxextended.top": {
        "tournaments": "competition names; not used (the match's own _tid is not read either)",
        "uniquetournaments": "competition records; not used",
        "realcategories": "country/category records; not used",
    },
    "stats_team_lastxextended.match": {
        "_doc": META, "_doctype": META, "_rcid": META, "_sid": META, "_utid": META, "_seasonid": "season id echo",
        "_id": "the match's own id; rows are matched by team, not by match",
        "_tid": "tournament id; not used",
        "bestof": "cup-tie format", "comment": "free-text goal list; goals come from result/periods",
        "disqualified": STATE, "retired": STATE, "walkover": STATE, "tobeannounced": STATE,
        "inlivescore": "True on every row; not a usable flag", "status": STATE,
        "neutralground": "CANDIDATE: neutral-ground flag for the HFA term, no consumer yet",
        "firstgoal": "CANDIDATE: which side scored first, no consumer yet",
        "lastgoal": "CANDIDATE: which side scored last, no consumer yet",
        "numberofperiods": "always 2", "round": "round number", "roundname": "round label",
        "stadiumid": "stadium pointer", "week": "week number",
        "cuproundmatchnumber": "cup-round bookkeeping", "cuproundnumberofmatches": "cup-round bookkeeping",
    },
})

# [2026-11-24 PR 9] the eight extra endpoints (live captures; top level only).
_PR9 = "PR 9 extra endpoint"
PARSED_RAW_FIELDS.update({
    "match_insights.top": {"insights"},
    "stats_formtable.top": {"teams"},
    "stats_match_get.top": {"neutralground", "round", "week", "manager"},
    "stats_season_leaguesummary.top": {"matches", "goals", "overunder", "both_teams_to_score", "clean_sheet", "cards"},
    "stats_season_meta.top": {"season", "statscoverage", "cupids"},
    "stats_season_referees.top": {"referees"},
    "stats_season_topcards.top": {"players"},
    "stats_team_transfers.top": {"transfers"},
})
IGNORED_RAW_FIELDS.update({
    "match_insights.top": {"match": DUP + " (match_info)", "uniquetournament": "competition record; not used"},
    "stats_formtable.top": {
        "currentround": "CANDIDATE: current round, no consumer", "losspoints": "points per loss (0)",
        "winpoints": "points per win (3)", "matchtype": "table-variant legend (all/home/away)",
        "tabletype": "table-variant legend (full time / 1st half); the query picks tabletype 2",
        "season": "season record; the season id is already known",
    },
    "stats_match_get.top": {
        **{k: META for k in ("_doc", "_doctype", "_id", "_rcid", "_seasonid", "_sid", "_tid", "_utid")},
        **{k: STATE for k in ("canceled", "disqualified", "inlivescore", "periods", "postponed", "result", "retired",
                              "status", "tobeannounced", "walkover")},
        "bestof": "cup-tie format", "comment": "free-text note", "numberofperiods": "always 2",
        "periodlength": "always 45", "overtimelength": "cup-only", "roundname": "round label",
        "history": "previous/next match pointers; not used", "teamhistory": "per-team previous/next pointers; not used",
        "jerseys": "kit colours; report-only elsewhere", "referee": DUP + " (match_info.referee)",
        "stadium": DUP + " (match_info.stadium)", "stadiumid": "stadium pointer", "statscoverage": DUP + " (match_info)",
        "teams": DUP + " (match_info)", "time": "kickoff; the listing has it", "tournament": "competition record",
        "uniquetournament": "competition record", "realcategory": "country/category record", "season": "season record",
        "sport": "always soccer",
    },
    "stats_season_leaguesummary.top": {"_doc": META, "goalsbyperiod": "null in captures",
                                       "pr_match_stats": "null in captures"},
    "stats_season_meta.top": {
        "brackets": "cup bracket ids; not used", "tableids": "table ids; not used",
        "tournamentids": "tournament ids; not used", "realcategory": "country/category record",
        "sport": "always soccer", "uniquetournament": "competition record",
    },
    "stats_season_referees.top": {"season": "season record; the season id is already known"},
    "stats_season_topcards.top": {"season": "season record", "teams": "uid -> team record; players carry the uid keys"},
    "stats_team_transfers.top": {"team": "team identity; the query is keyed by uid",
                                 "uniqueteams": "counterpart clubs; not used"},
})

# Parsed fields the scraper builds dynamically (f-strings), so a literal "field" is not in the source.
_DYNAMIC_PARSED = {
    "homematches": 'f"{own_key}matches"', "awaymatches": 'f"{own_key}matches"',
}


def _family(filename: str) -> str:
    return re.sub(r"(_\d+)+$", "", filename[: -len(".json")])


def _levels(fam: str, doc) -> dict[str, list[dict]]:
    """The dict objects whose KEYS are the raw fields at each level of a response."""
    if isinstance(doc, list):
        return {"row": [r for r in doc if isinstance(r, dict)]}
    lv: dict[str, list[dict]] = {"top": [doc]}
    if fam == "match_info":
        lv["match"] = [doc["match"]]
        for k in ("stadium", "referee"):
            if isinstance(doc.get(k), dict):
                lv[k] = [doc[k]]
    elif fam == "match_squads":
        lv["side"] = [doc[s] for s in ("home", "away")]
        lv["lineup"] = [doc[s]["startinglineup"] for s in ("home", "away")]
        lv["lineup_player"] = [p for s in ("home", "away") for p in doc[s]["startinglineup"].get("players") or []]
    elif fam == "stats_season_fixtures":
        lv["match"] = doc["matches"]
    elif fam == "stats_season_overunder":
        lv["team"] = list(doc["stats"].values())
        lv["league"] = list(doc["league"].values()) + [doc["league"]]
    elif fam == "stats_season_tables":
        lv["table"] = doc["tables"]
        lv["row"] = [r for t in doc["tables"] for r in t["tablerows"]]
    elif fam == "stats_season_teampositionhistory":
        lv["row"] = [r for v in doc["currentseason"].values() for r in v]
    elif fam == "stats_season_teamscoringconceding":
        lv["stats"] = [doc["stats"]]
        lv["scoring"] = [doc["stats"]["scoring"]]
        lv["conceding"] = [doc["stats"]["conceding"]]
    elif fam == "stats_season_uniqueteamstats":
        lv["team"] = list(doc["stats"]["uniqueteams"].values())
    elif fam == "stats_team_averagesquad":
        lv["player"] = doc["players"]
    elif fam == "stats_team_info":
        lv["stadium"] = [doc["stadium"]]
        lv["manager"] = [doc["manager"]]
    elif fam in ("stats_team_nextx", "stats_team_lastxextended"):
        lv["match"] = doc["matches"]
    elif fam == "stats_season_teamdisciplinary":
        lv["stats"] = [doc["stats"]]
    return lv


def _observed() -> dict[str, dict[str, set[str]]]:
    """{ "<family>.<level>": {field: {files it was seen in}} } over every saved capture."""
    seen: dict[str, dict[str, set[str]]] = {}
    for path in sorted(glob.glob(str(GISMO_DIR / "*.json"))):
        name = os.path.basename(path)
        fam = _family(name)
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
        for level, objs in _levels(fam, doc).items():
            slot = seen.setdefault(f"{fam}.{level}", {})
            for obj in objs:
                for field in obj:
                    slot.setdefault(field, set()).add(name)
    return seen


def test_every_raw_field_is_parsed_or_explicitly_ignored():
    missing = []
    for key, fields in sorted(_observed().items()):
        known = PARSED_RAW_FIELDS.get(key, set()) | set(IGNORED_RAW_FIELDS.get(key, {}))
        for field, files in sorted(fields.items()):
            if field not in known:
                missing.append(f"{key}.{field} (seen in {sorted(files)[0]})")
    assert not missing, (
        "Raw gismo fields neither parsed nor in IGNORED_RAW_FIELDS (parse them, or ignore with a reason):\n  "
        + "\n  ".join(missing)
    )


def test_every_capture_has_a_field_spec():
    for path in glob.glob(str(GISMO_DIR / "*.json")):
        fam = _family(os.path.basename(path))
        assert any(k.startswith(fam + ".") for k in PARSED_RAW_FIELDS), f"no PARSED_RAW_FIELDS entry for family {fam}"


def test_no_field_is_both_parsed_and_ignored():
    both = [
        f"{key}.{f}" for key, fields in IGNORED_RAW_FIELDS.items()
        for f in fields if f in PARSED_RAW_FIELDS.get(key, set())
    ]
    assert not both, both


def test_every_ignore_has_a_one_line_reason():
    bad = [
        f"{key}.{f}" for key, fields in IGNORED_RAW_FIELDS.items()
        for f, reason in fields.items()
        if not isinstance(reason, str) or not reason.strip() or "\n" in reason
    ]
    assert not bad, bad


def test_parsed_fields_really_appear_in_the_scraper():
    """A PARSED claim must at least name a key the scraper source mentions."""
    unknown = []
    for key, fields in PARSED_RAW_FIELDS.items():
        for f in fields:
            if f'"{f}"' in SCRAPER_SRC or f"'{f}'" in SCRAPER_SRC:
                continue
            dyn = _DYNAMIC_PARSED.get(f)
            if dyn and dyn in SCRAPER_SRC:
                continue
            # venue-table columns are built as f"win{suffix}" etc.
            m = re.match(r"(win|draw|loss|goalsFor|goalsAgainst|points|pos)(Home|Away)$", f)
            if m and f'f"{m.group(1)}{{suffix}}"' in SCRAPER_SRC:
                continue
            unknown.append(f"{key}.{f}")
    assert not unknown, unknown
