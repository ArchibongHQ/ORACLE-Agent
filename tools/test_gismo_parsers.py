"""Tests for the SportyBet gismo stats parsers in scrape_fixtures.py.

Fixtures below are trimmed copies of REAL stats.fn.sportradar.com gismo responses
(Superettan match sr:match:67126172, season 138194; H2H from Barca vs Real). They
guard against the schema-mismatch bugs that silently emptied the sidecar: form was
read as a string (it's a list of {type} objects), standings/goals were keyed by
team id (they're keyed by row order, team id is nested under .team._id), goals used
non-existent avgGoalsFor fields (real fields are scoredsum/concededsum/matches), and
h2h read result as a string (it's an object with a .winner field).
"""

try:
    from scrape_fixtures import (
        _parse_disciplinary,
        _parse_form,
        _parse_goals,
        _parse_h2h,
        _parse_overunder,
        _parse_rest_congestion,
        _parse_squad_averages,
        _parse_standings,
        _parse_venue,
        standings_status,
    )
except ImportError:  # repo root on sys.path instead of tools/
    from tools.scrape_fixtures import (
        _parse_disciplinary,
        _parse_form,
        _parse_goals,
        _parse_h2h,
        _parse_overunder,
        _parse_rest_congestion,
        _parse_squad_averages,
        _parse_standings,
        _parse_venue,
        standings_status,
    )


HOME_ID = 679779  # GIF Sundsvall
AWAY_ID = 6360  # Osters IF


class TestParseForm:
    DATA = {
        "teams": {
            "home": {
                "team": {"_id": HOME_ID, "name": "Sundsvall"},
                "form": [{"type": "W"}, {"type": "L"}, {"type": "L"}, {"type": "W"}, {"type": "L"},
                         {"type": "L"}, {"type": "L"}],  # newest-first, 7 entries
            },
            "away": {
                "team": {"_id": AWAY_ID, "name": "Osters"},
                "form": [{"type": "W"}, {"type": "W"}, {"type": "W"}, {"type": "L"}, {"type": "L"}],
            },
        }
    }

    def test_extracts_last5_from_object_list(self):
        out = _parse_form(self.DATA)
        assert out["home"]["last5"] == "WLLWL"  # only the most recent 5
        assert out["home"]["w"] == 2 and out["home"]["l"] == 3
        assert out["home"]["name"] == "Sundsvall"
        assert out["away"]["last5"] == "WWWLL"

    def test_streak_is_leading_run_of_identical_results(self):
        out = _parse_form(self.DATA)
        # home last5 "WLLWL" — most recent is a single W → streak +1
        assert out["home"]["streak"] == 1
        # away last5 "WWWLL" — most recent 3 are wins → streak +3
        assert out["away"]["streak"] == 3

    def test_streak_is_zero_on_a_draw(self):
        data = {
            "teams": {
                "home": {"team": {"name": "X"}, "form": [{"type": "D"}, {"type": "W"}]},
                "away": {"team": {"name": "Y"}, "form": []},
            }
        }
        out = _parse_form(data)
        assert out["home"]["streak"] == 0

    def test_streak_is_negative_for_a_loss_run(self):
        data = {
            "teams": {
                "home": {"team": {"name": "X"}, "form": [{"type": "L"}, {"type": "L"}, {"type": "W"}]},
                "away": {"team": {"name": "Y"}, "form": []},
            }
        }
        out = _parse_form(data)
        assert out["home"]["streak"] == -2

    def test_none_on_empty(self):
        assert _parse_form(None) is None

    def test_handles_missing_form_list(self):
        out = _parse_form({"teams": {"home": {"team": {"name": "X"}}, "away": {}}})
        assert out["home"]["last5"] == ""
        assert out["home"]["w"] == 0

    def test_counts_draws_and_ignores_non_dict_entries(self):
        data = {
            "teams": {
                "home": {
                    "team": {"name": "X"},
                    # mix a draw and a stray non-dict element (malformed feed)
                    "form": [{"type": "D"}, "garbage", {"type": "W"}, {"type": "D"}],
                },
                "away": {"team": {"name": "Y"}, "form": []},
            }
        }
        out = _parse_form(data)
        assert out["home"]["last5"] == "DWD"  # non-dict skipped, no raise
        assert out["home"]["d"] == 2 and out["home"]["w"] == 1


class TestParseStandings:
    DATA = {
        "tables": [
            {
                "tablerows": [
                    {
                        "team": {"_id": AWAY_ID, "name": "Osters"},
                        "pos": 7, "pointsTotal": 17, "total": 11,
                        "goalsForTotal": 15, "goalsAgainstTotal": 18,
                    },
                    {
                        "team": {"_id": HOME_ID, "name": "Sundsvall"},
                        "pos": 16, "pointsTotal": 9, "total": 11,
                        "goalsForTotal": 9, "goalsAgainstTotal": 20,
                    },
                ]
            }
        ]
    }

    def test_extracts_both_teams_by_nested_id(self):
        out = _parse_standings(self.DATA, HOME_ID, AWAY_ID)
        assert out["home"] == {"pos": 16, "points": 9, "played": 11, "gf": 9, "ga": 20}
        assert out["away"] == {"pos": 7, "points": 17, "played": 11, "gf": 15, "ga": 18}

    def test_none_when_no_rows_match(self):
        assert _parse_standings(self.DATA, 111, 222) is None

    def test_none_on_empty(self):
        assert _parse_standings(None, HOME_ID, AWAY_ID) is None

    def test_null_team_id_row_does_not_match_null_target_ids(self):
        # Regression: when home_id/away_id are None (non-digit feed ids) but a
        # season was still resolved, a malformed row with no team._id must NOT
        # match via `None in (None, None)` and get mislabeled as a real team.
        data = {"tables": [{"tablerows": [{"team": {}, "pos": 1, "pointsTotal": 30}]}]}
        assert _parse_standings(data, None, None) is None

    def test_extracts_wdl_and_diff_when_present(self):
        # Live-verified 2026-07-20: winTotal/drawTotal/lossTotal/goalDiffTotal
        # sit in the same row already read for pos/points/played/gf/ga.
        data = {
            "tables": [
                {
                    "tablerows": [
                        {
                            "team": {"_id": HOME_ID}, "pos": 21, "pointsTotal": 26, "total": 19,
                            "goalsForTotal": 31, "goalsAgainstTotal": 35,
                            "winTotal": 6, "drawTotal": 4, "lossTotal": 9, "goalDiffTotal": -4,
                        }
                    ]
                }
            ]
        }
        out = _parse_standings(data, HOME_ID, AWAY_ID)
        assert out["home"]["w"] == 6
        assert out["home"]["d"] == 4
        assert out["home"]["l"] == 9
        assert out["home"]["diff"] == -4
        # w + d + l reconciles to played, matching this row's own numbers.
        assert out["home"]["w"] + out["home"]["d"] + out["home"]["l"] == out["home"]["played"]

    def test_omits_wdl_keys_entirely_when_source_lacks_them(self):
        # Never fabricate: a row missing winTotal/etc. must not report w/d/l/diff
        # as None — the keys should be absent, matching _parse_disciplinary's
        # "omit rather than null" convention.
        out = _parse_standings(self.DATA, HOME_ID, AWAY_ID)
        assert "w" not in out["home"]
        assert "d" not in out["home"]
        assert "l" not in out["home"]
        assert "diff" not in out["home"]

    def _row(self, tid, played=1, pts=3, pos=1):
        return {"team": {"_id": tid}, "pos": pos, "pointsTotal": pts, "total": played,
                "goalsForTotal": 2, "goalsAgainstTotal": 1}

    def test_finds_teams_in_non_first_group_table(self):
        # 2026-10-14: group-stage payloads (AFC2: 8x4, RUS Cup: 4x4, VEN: 5x4)
        # hold the tie's teams outside tables[0]; tables[0]-only parsing
        # reported "standings missing" on data the endpoint returned.
        data = {"tables": [
            {"totalrows": 4, "tablerows": [self._row(111), self._row(222)]},
            {"totalrows": 4, "tablerows": [self._row(333), self._row(444)]},
            {"totalrows": 4, "tablerows": [self._row(HOME_ID), self._row(AWAY_ID)]},
        ]}
        out = _parse_standings(data, HOME_ID, AWAY_ID)
        assert out["home"]["played"] == 1 and out["away"]["played"] == 1
        assert out["tableSize"] == 4

    def test_prefers_both_team_table_with_most_played(self):
        # Split-season payloads (Primera: overall + splits) hold both teams in
        # several tables; the most-played one is the current full table.
        data = {"tables": [
            {"totalrows": 15, "tablerows": [self._row(HOME_ID, 11, 19), self._row(AWAY_ID, 11, 16)]},
            {"totalrows": 15, "tablerows": [self._row(HOME_ID, 16, 19), self._row(AWAY_ID, 16, 29)]},
        ]}
        out = _parse_standings(data, HOME_ID, AWAY_ID)
        assert out["home"]["played"] == 16 and out["away"]["played"] == 16

    def test_split_across_groups_falls_back_to_first_table_partial(self):
        # No single table holds both sides: legacy tables[0] partial is kept
        # (one-sided row for diagnostics; the engine still gates it).
        data = {"tables": [
            {"totalrows": 4, "tablerows": [self._row(HOME_ID), self._row(111)]},
            {"totalrows": 4, "tablerows": [self._row(AWAY_ID), self._row(222)]},
        ]}
        out = _parse_standings(data, HOME_ID, AWAY_ID)
        assert out is not None and "home" in out and "away" not in out

    def test_standings_status_values(self):
        assert standings_status(None, None, None) == "no_season_id"
        assert standings_status({"tables": []}, 1, None) == "tables_empty"
        assert standings_status({"tables": [{"tablerows": []}]}, 1, None) == "tables_empty"
        assert standings_status({"tables": [{"tablerows": [self._row(111)]}]}, 1, None) \
            == "no_table_with_both_teams"
        both = {"home": {"played": 1}, "away": {"played": 1}}
        assert standings_status({"tables": [{"tablerows": [self._row(1)]}]}, 1, both) == "found"
        assert standings_status({"tables": [{"tablerows": [self._row(1)]}]}, 1,
                                {"home": {"played": 1}}) == "found_partial"


class TestParseGoals:
    # teams keyed by array index, team id nested, raw sums (not averages)
    DATA = {
        "teams": {
            "0": {"team": {"_id": HOME_ID}, "scoredsum": 9, "concededsum": 20, "matches": 11},
            "1": {"team": {"_id": AWAY_ID}, "scoredsum": 15, "concededsum": 18, "matches": 11},
        }
    }

    def test_derives_average_from_sums(self):
        out = _parse_goals(self.DATA, HOME_ID, AWAY_ID)
        assert out["home"]["avg_scored"] == round(9 / 11, 3)
        assert out["home"]["avg_conceded"] == round(20 / 11, 3)
        assert out["away"]["avg_scored"] == round(15 / 11, 3)

    def test_skips_team_with_zero_matches(self):
        data = {"teams": {"0": {"team": {"_id": HOME_ID}, "scoredsum": 0, "matches": 0}}}
        assert _parse_goals(data, HOME_ID, AWAY_ID) is None

    def test_none_on_empty(self):
        assert _parse_goals(None, HOME_ID, AWAY_ID) is None

    def test_string_team_id_is_skipped(self):
        # Documents current behaviour: ids are matched as ints (isinstance check),
        # so a stringified team._id is not matched. Live match_info ids are ints.
        data = {"teams": {"0": {"team": {"_id": str(HOME_ID)}, "scoredsum": 9, "matches": 11}}}
        assert _parse_goals(data, HOME_ID, AWAY_ID) is None


class TestParseH2H:
    DATA = {
        "matches": [
            {"result": {"home": 2, "away": 0, "winner": "home"}},
            {"result": {"home": 1, "away": 1, "winner": "draw"}},
            {"result": {"home": 0, "away": 3, "winner": "away"}},
        ]
    }

    @staticmethod
    def _summary(out):
        # The aggregate contract the engine scorer + report line depend on. `matches`
        # is additive per-meeting detail (verified live 2026-06-29) asserted separately
        # — assert the summary subset here, not whole-dict equality.
        return {k: out[k] for k in ("total", "home_wins", "away_wins", "draws")}

    def test_counts_by_winner_object(self):
        out = _parse_h2h(self.DATA)
        assert self._summary(out) == {"total": 3, "home_wins": 1, "away_wins": 1, "draws": 1}

    def test_emits_match_by_match_detail(self):
        # The per-match scoreline/winner behind the counters (e.g. "2-0; 1-1; 0-3").
        out = _parse_h2h(self.DATA)
        assert len(out["matches"]) == 3
        assert out["matches"][0]["home_goals"] == 2
        assert out["matches"][0]["away_goals"] == 0
        assert out["matches"][0]["winner"] == "home"

    def test_none_on_empty_matches(self):
        assert _parse_h2h({"matches": []}) is None
        assert _parse_h2h({}) is None

    def test_legacy_string_result_does_not_raise(self):
        # A bare-string result (legacy schema) has no .get() — must be ignored,
        # not crash. Valid winner-object matches still count.
        data = {
            "matches": [
                {"result": "home"},  # legacy string shape
                {"result": {"home": 2, "away": 1, "winner": "home"}},
            ]
        }
        out = _parse_h2h(data)
        assert self._summary(out) == {"total": 2, "home_wins": 1, "away_wins": 0, "draws": 0}

    def test_null_winner_equal_score_counts_as_draw(self):
        # Real live shape (verified 2026-06-25, Liverpool vs Man Utd): draws come
        # back as winner:null with equal home/away goals, NOT the literal "draw"
        # string. These must be inferred from the scoreline, not dropped.
        data = {
            "matches": [
                {"result": {"home": 2, "away": 2, "winner": None}},  # draw
                {"result": {"home": 0, "away": 0, "winner": None}},  # draw
                {"result": {"home": 3, "away": 1, "winner": "home"}},
                {"result": {"home": 1, "away": 2, "winner": None}},  # non-equal null → not a draw
            ]
        }
        out = _parse_h2h(data)
        assert self._summary(out) == {"total": 4, "home_wins": 1, "away_wins": 0, "draws": 2}
        # the inferred draws also surface tagged "draw" in the per-match detail
        assert [m["winner"] for m in out["matches"]] == ["draw", "draw", "home", None]

    def test_total_reconciles_to_counted_window(self):
        # `total` must equal the size of the counted window (<=10), so
        # home_wins + away_wins + draws always reconciles for the report line.
        data = {"matches": [{"result": {"home": 1, "away": 0, "winner": "home"}}] * 15}
        out = _parse_h2h(data)
        assert out["total"] == 10
        assert out["home_wins"] + out["away_wins"] + out["draws"] == out["total"]


# Real shape verified live 2026-06-20 against stats_season_overunder/101177 (WC 2026):
# `stats` is keyed by the team's "uniqueteam" id (team.uid), NOT the "team" doctype
# `_id` that match_info/stats_season_tables/stats_season_goals/stats_season_fixtures
# all key by — Czechia: _id=9509, uid=4714 on the same match_info team object.
HOME_UID = 4714  # Czechia
AWAY_UID = 4736  # South Africa


class TestParseOverunder:
    DATA = {
        "stats": {
            str(HOME_UID): {
                "team": {"_id": HOME_UID, "name": "Czechia"},
                "total": {"ft": {
                    "0.5": {"over": 2, "under": 0},
                    "1.5": {"over": 2, "under": 0},
                    "2.5": {"over": 1, "under": 1},
                    "3.5": {"over": 0, "under": 2},
                }},
            },
            str(AWAY_UID): {
                "team": {"_id": AWAY_UID, "name": "South Africa"},
                "total": {"ft": {
                    "1.5": {"over": 0, "under": 0},  # zero matches recorded — omitted, not 0%
                    "2.5": {"over": 0, "under": 2},
                }},
            },
        }
    }

    def test_derives_pct_from_over_under_counts(self):
        out = _parse_overunder(self.DATA, HOME_UID, AWAY_UID)
        assert out["home"] == {"over15_pct": 1.0, "over25_pct": 0.5, "over35_pct": 0.0}
        # away 1.5 line has 0+0 matches → omitted; 2.5 line has 0/2 → 0.0
        assert out["away"] == {"over25_pct": 0.0}

    def test_none_on_empty(self):
        assert _parse_overunder(None, HOME_UID, AWAY_UID) is None

    def test_none_when_uid_not_found(self):
        assert _parse_overunder(self.DATA, 999, 888) is None

    def test_id_keyed_lookup_misses_uid_keyed_data(self):
        # Regression guard: passing the "team" doctype _id (9509/17949) instead of
        # uid must NOT silently match — this was the live schema-mismatch bug.
        assert _parse_overunder(self.DATA, 9509, 17949) is None

    def test_extracts_ht_lines_from_p1_when_present(self):
        # Live-verified 2026-07-20: `total.p1` (first-half) sits alongside
        # `total.ft`, same {over,under} shape.
        data = {
            "stats": {
                str(HOME_UID): {
                    "team": {"_id": HOME_UID, "name": "Czechia"},
                    "total": {
                        "ft": {"1.5": {"over": 2, "under": 0}},
                        "p1": {
                            "0.5": {"over": 13, "under": 3},
                            "1.5": {"over": 5, "under": 11},
                        },
                    },
                }
            }
        }
        out = _parse_overunder(data, HOME_UID, AWAY_UID)
        assert out["home"]["over15_pct"] == 1.0
        assert out["home"]["ht_over05_pct"] == round(13 / 16, 3)
        assert out["home"]["ht_over15_pct"] == round(5 / 16, 3)

    def test_no_p1_block_contributes_no_ht_keys(self):
        # self.DATA has no `p1` — must not fabricate ht_over*_pct keys.
        out = _parse_overunder(self.DATA, HOME_UID, AWAY_UID)
        assert "ht_over05_pct" not in out["home"]
        assert "ht_over15_pct" not in out["home"]


class TestParseRestCongestion:
    # Real shape verified live 2026-06-20 against stats_season_fixtures/101177:
    # flat matches[] list, teams.home/away._id (team doctype id), time.uts (unix secs).
    HOME_ID = 9509
    AWAY_ID = 17949
    DATA = {
        "matches": [
            {  # home's previous match, 3 days before kickoff
                "teams": {"home": {"_id": HOME_ID}, "away": {"_id": 111}},
                "time": {"uts": 1_000_000 - 3 * 86400},
            },
            {  # away's previous match, 5 days before kickoff
                "teams": {"home": {"_id": 222}, "away": {"_id": AWAY_ID}},
                "time": {"uts": 1_000_000 - 5 * 86400},
            },
            {  # home's next match, 2 days after kickoff
                "teams": {"home": {"_id": HOME_ID}, "away": {"_id": 333}},
                "time": {"uts": 1_000_000 + 2 * 86400},
            },
            {  # postponed — must not count as home's "previous" match despite the closer date
                "teams": {"home": {"_id": HOME_ID}, "away": {"_id": 444}},
                "time": {"uts": 1_000_000 - 1 * 86400},
                "postponed": True,
            },
        ]
    }

    def test_derives_rest_and_next_days_per_team(self):
        out = _parse_rest_congestion(self.DATA, self.HOME_ID, self.AWAY_ID, 1_000_000)
        assert out["home"] == {"rest_days": 3.0, "next_days": 2.0}
        assert out["away"] == {"rest_days": 5.0}  # no future match in the fixture list

    def test_postponed_matches_are_excluded(self):
        # If postponed weren't excluded, home's rest_days would be 1.0, not 3.0
        out = _parse_rest_congestion(self.DATA, self.HOME_ID, self.AWAY_ID, 1_000_000)
        assert out["home"]["rest_days"] == 3.0

    def test_none_on_empty(self):
        assert _parse_rest_congestion(None, self.HOME_ID, self.AWAY_ID, 1_000_000) is None

    def test_none_when_team_has_no_matches(self):
        assert _parse_rest_congestion({"matches": []}, self.HOME_ID, self.AWAY_ID, 1_000_000) is None

    def test_none_when_team_ids_not_in_data(self):
        # DATA has real matches, but neither queried id (555/666) appears in
        # any of them — distinct from the empty-matches-list case above.
        assert _parse_rest_congestion(self.DATA, 555, 666, 1_000_000) is None


class TestParseDisciplinary:
    DATA = {
        "stats": {
            "yellowcardsaverage": {"home": 4.83, "total": 3.5},
            "redcardsaverage": {"home": 0.0, "total": 0.1},
            "foulsaverage": {"home": 12.1, "total": 11.0},
        }
    }

    def test_extracts_yellow_red_fouls_for_venue(self):
        out = _parse_disciplinary(self.DATA, "home")
        assert out["yellow_avg"] == 4.83
        assert out["red_avg"] == 0.0
        assert out["fouls_avg"] == 12.1

    def test_total_avg_sums_yellow_and_red(self):
        out = _parse_disciplinary(self.DATA, "home")
        assert out["total_avg"] == 4.83

    def test_total_avg_treats_missing_red_as_zero(self):
        # yellow present, red genuinely absent from the source (not 0.0) —
        # total_avg still computes (red treated as 0), matching the docstring's
        # "only fabricate the sum, not the underlying reds" contract.
        data = {"stats": {"yellowcardsaverage": {"home": 3.0}}}
        out = _parse_disciplinary(data, "home")
        assert out["total_avg"] == 3.0
        assert "red_avg" not in out

    def test_no_total_avg_when_yellow_absent(self):
        # A missing yellow makes the whole record unreliable — no fabricated
        # total from red_avg alone.
        data = {"stats": {"redcardsaverage": {"home": 1.0}}}
        out = _parse_disciplinary(data, "home")
        assert "total_avg" not in out

    def test_falls_back_to_total_when_venue_split_absent(self):
        out = _parse_disciplinary(self.DATA, "away")  # no "away" key in any stat
        assert out["yellow_avg"] == 3.5  # falls back to "total"

    def test_none_on_empty(self):
        assert _parse_disciplinary(None, "home") is None


class TestParseSquadAverages:
    # Real shape verified live 2026-07-20 against stats_team_squad/206019
    # (Real Monarchs SLC, MLS Next Pro) — height/weight=0 is Sportradar's null
    # sentinel for an unmeasured player, not a real 0cm/0kg measurement.
    DATA = {
        "players": [
            {"birthdate": {"uts": 1_015_891_200}, "height": 185, "weight": 78},  # ~2002 birth
            {"birthdate": {"uts": 1_069_977_600}, "height": 190, "weight": 84},  # ~2003 birth
            {"birthdate": {"uts": 1_000_000_000}, "height": 0, "weight": 0},  # sentinel — excluded
        ]
    }

    def test_computes_mean_height_and_weight_excluding_zero_sentinel(self):
        out = _parse_squad_averages(self.DATA)
        assert out["avg_height_cm"] == round((185 + 190) / 2, 1)
        assert out["avg_weight_kg"] == round((78 + 84) / 2, 1)

    def test_computes_mean_age_from_birthdate(self):
        out = _parse_squad_averages(self.DATA)
        # All 3 players have a valid birthdate (unlike height/weight, no
        # sentinel observed for this field) — age uses all 3.
        assert isinstance(out["avg_age"], float)
        assert 15 < out["avg_age"] < 40  # sanity bound, not an exact value (uses live "now")

    def test_none_on_empty(self):
        assert _parse_squad_averages(None) is None
        assert _parse_squad_averages({"players": []}) is None

    def test_no_height_weight_keys_when_all_are_zero_sentinel(self):
        # Valid birthdate but sentinel height/weight — out is a real dict
        # (age present) that must simply omit the height/weight keys, not
        # report them as 0.
        data = {"players": [{"birthdate": {"uts": 1_000_000_000}, "height": 0, "weight": 0}]}
        out = _parse_squad_averages(data)
        assert out is not None
        assert "avg_height_cm" not in out
        assert "avg_weight_kg" not in out

    def test_ignores_non_dict_player_entries(self):
        data = {"players": [{"height": 180, "weight": 75}, "garbage", None]}
        out = _parse_squad_averages(data)
        assert out["avg_height_cm"] == 180.0


class TestParseVenue:
    # Real shape verified live 2026-07-21 against match_info/67126642 (Kalmar FF
    # vs Malmo, Allsvenskan) — venue data is embedded in match_info's own
    # `stadium` object, there is NO separate gismo venue query. `capacity` is a
    # STRING in the live response, not an int.
    DATA = {
        "match": {"stadiumid": 2322},
        "stadium": {
            "_doc": "stadium",
            "_id": "2322",
            "name": "Guldfageln Arena",
            "city": "Kalmar",
            "country": "Sweden",
            "capacity": "12500",
            "googlecoords": "56.691230,16.314930",
        },
    }

    def test_extracts_name_city_country_and_coerces_capacity_to_int(self):
        out = _parse_venue(self.DATA)
        assert out["name"] == "Guldfageln Arena"
        assert out["city"] == "Kalmar"
        assert out["country"] == "Sweden"
        assert out["capacity"] == 12500  # string "12500" coerced to int

    def test_none_when_stadium_absent(self):
        # Neutral-ground / venue-unknown fixtures return no stadium object at all
        # (a club friendly returned stadium=None live) — must degrade to None.
        assert _parse_venue({"match": {"stadiumid": 0}}) is None
        assert _parse_venue({"stadium": None}) is None
        assert _parse_venue(None) is None

    def test_omits_empty_string_fields_never_fabricates(self):
        data = {"stadium": {"name": "Some Ground", "city": "", "country": "  "}}
        out = _parse_venue(data)
        assert out == {"name": "Some Ground"}
        assert "city" not in out and "country" not in out

    def test_drops_non_numeric_or_zero_capacity(self):
        assert _parse_venue({"stadium": {"name": "X", "capacity": "n/a"}}) == {"name": "X"}
        assert _parse_venue({"stadium": {"name": "X", "capacity": "0"}}) == {"name": "X"}
        assert _parse_venue({"stadium": {"name": "X", "capacity": True}}) == {"name": "X"}

    def test_capacity_as_native_int_also_accepted(self):
        out = _parse_venue({"stadium": {"name": "X", "capacity": 40000}})
        assert out["capacity"] == 40000

# ── [B-0 2026-09-04] Deep-table captures (lineups/formations/substitutions/
#    staff-managers, top assists, team profile: jerseys/stadium/manager) ──────
# Fixture shapes are trimmed copies of REAL gismo responses captured live from the
# no-auth host: stats_match_lineup/72478584 (Real Sociedad vs Celta, LaLiga season
# 142176) and stats_season_topassists/142176 / stats_team_info/2824.

HOME_ID_B0 = 5134  # Real Sociedad (team doctype _id)
HOME_UID_B0 = 2824
AWAY_ID_B0 = 5201  # Celta
AWAY_UID_B0 = 2821

LINEUP_DOC = {
    "teams": {
        "home": {"_id": HOME_ID_B0, "uid": HOME_UID_B0, "name": "Real Sociedad"},
        "away": {"_id": AWAY_ID_B0, "uid": AWAY_UID_B0, "name": "Celta"},
    },
    "players": {
        "home": [
            {
                "_doc": "matchplayer",
                "player": {"_id": 791759, "name": "Remiro, Alex"},
                "team": "home",
                "substitute": False,
                "shirtnumber": "1",
                "position": {"_id": 1, "name": "Goalkeeper", "matchpos": "G", "shortname": "GK"},
                "minutesplayed": 90,
            },
            {
                "_doc": "matchplayer",
                "player": {"_id": 1, "name": "Oyarzabal, Mikel"},
                "team": "home",
                "substitute": False,
                "shirtnumber": "10",
                "position": {"_id": 8, "name": "Forward", "matchpos": "F"},
                "minutesplayed": 82,
            },
        ],
        "away": [
            {
                "_doc": "matchplayer",
                "player": {"_id": 2, "name": "Roman Gonzalez, Miguel"},
                "team": "away",
                "substitute": True,
                "shirtnumber": "7",
                "position": {"_id": 6, "name": "Midfielder", "matchpos": "M"},
                "minutesplayed": 30,
            },
        ],
    },
    "substitutes": {
        "home": [{"player": {"name": "Bench, Home"}}],
        "away": [{"player": {"name": "Bench, Away"}}],
    },
    "didnotplay": {"home": [], "away": []},
    "managers": {
        "home": {"_id": 4556, "name": "Matarazzo, Pellegrino"},
        "away": {"_id": 259573, "name": "Giraldez, Claudio"},
    },
}

TOPASSISTS_DOC = {
    "season": {"_id": 142176},
    "players": [
        {
            "_doc": "toplistentry",
            "player": {"_id": 1, "name": "Oyarzabal, Mikel"},
            "teams": {str(HOME_UID_B0): {"assists": 2, "matches": 3}},
            "total": {"assists": 2},
        },
        {
            "_doc": "toplistentry",
            "player": {"_id": 2, "name": "Roman Gonzalez, Miguel"},
            "teams": {str(AWAY_UID_B0): {"assists": 1, "matches": 3}},
            "total": {"assists": 1},
        },
        # A league-wide leader for an unrelated club — must NOT be matched
        {"_doc": "toplistentry", "player": {"_id": 3, "name": "League Leader"}, "teams": {"9999": {"assists": 9}}},
    ],
    "teams": {},
}

TEAMINFO_DOC = {
    "team": {"_id": HOME_UID_B0, "name": "Real Sociedad", "founded": "1909"},
    "homejersey": {"base": "ffffff", "sleeve": "1e68bf", "type": "short_sleeves", "real": True},
    "awayjersey": {"base": "141414", "type": "short_sleeves", "real": True},
    "gkjersey": {"base": "4cc7ce", "type": "short_sleeves", "real": True},
    "manager": {"_id": 4556, "name": "Matarazzo, Pellegrino"},
    "stadium": {"name": "Reale Arena", "city": "San Sebastian", "capacity": "32000"},
    "twitter": "RealSociedad",
    "hashtag": "#RealSociedad",
}

MATCHSTATS_DOC = {
    "match": {
        "_id": 72478584,
        "teams": {
            "home": {
                "_id": HOME_ID_B0,
                "players": {
                    "791759": {
                        "name": "Remiro, Alex",
                        "position": {"name": "Goalkeeper"},
                        "stats": {
                            "minutes": {"value": {"total": "90"}},
                            "saves": {"value": {"total": "2"}},
                            "starting": {"value": {"total": "1"}},
                        },
                    },
                },
            },
        },
    }
}


class TestParseLineup:
    def test_full_shape_captured(self):
        from scrape_fixtures import _parse_lineup
        out = _parse_lineup(LINEUP_DOC)
        assert out is not None
        assert out["home"]["count"] == 2
        p0 = out["home"]["players"][0]
        assert p0["name"] == "Remiro, Alex"
        assert p0["formation_code"] == "G"  # position.matchpos = formation slot
        assert p0["substitute"] is False
        assert out["away"]["players"][0]["substitute"] is True
        assert out["home"]["manager"] == "Matarazzo, Pellegrino"
        assert out["away"]["manager"] == "Giraldez, Claudio"
        assert out["substitutes"]["home"] == [{"player": {"name": "Bench, Home"}}]

    def test_degrades_on_missing_teams(self):
        from scrape_fixtures import _parse_lineup
        assert _parse_lineup(None) is None
        assert _parse_lineup({"players": {"home": []}}) is None


class TestParseTopAssists:
    def test_matches_only_fixture_teams_no_total_fallback(self):
        from scrape_fixtures import _parse_top_assists
        h = _parse_top_assists(TOPASSISTS_DOC, HOME_ID_B0, HOME_UID_B0)
        a = _parse_top_assists(TOPASSISTS_DOC, AWAY_ID_B0, AWAY_UID_B0)
        assert h == {"top_assister_assists": 2, "top_assister_name": "Oyarzabal, Mikel"}
        assert a == {"top_assister_assists": 1, "top_assister_name": "Roman Gonzalez, Miguel"}

    def test_unrelated_team_returns_none_never_league_leader(self):
        # The regression: falling back to `total` returned the LEAGUE's top assister
        # (a Real Sociedad player) for the AWAY side — must return None instead.
        from scrape_fixtures import _parse_top_assists
        assert _parse_top_assists(TOPASSISTS_DOC, 999, 888) is None

    def test_degrades_on_empty(self):
        from scrape_fixtures import _parse_top_assists
        assert _parse_top_assists(None, HOME_ID_B0, HOME_UID_B0) is None
        assert _parse_top_assists({"players": []}, HOME_ID_B0, HOME_UID_B0) is None


class TestParseTeamProfile:
    def test_jerseys_manager_stadium_captured(self):
        from scrape_fixtures import _parse_team_profile
        out = _parse_team_profile(TEAMINFO_DOC)
        assert out["name"] == "Real Sociedad"
        assert out["founded"] == "1909"
        assert out["homejersey"]["base"] == "ffffff"
        assert out["gkjersey"]["base"] == "4cc7ce"
        assert out["manager"] == "Matarazzo, Pellegrino"
        assert out["stadium"]["name"] == "Reale Arena"
        assert out["twitter"] == "RealSociedad"

    def test_degrades_on_missing(self):
        from scrape_fixtures import _parse_team_profile
        assert _parse_team_profile(None) is None
        assert _parse_team_profile({}) is None


class TestParseMatchStats:
    def test_player_rows_captured(self):
        from scrape_fixtures import _parse_match_stats
        out = _parse_match_stats(MATCHSTATS_DOC)
        assert out is not None
        assert out["home"][0]["name"] == "Remiro, Alex"
        assert out["home"][0]["minutes"] == "90"
        assert out["home"][0]["saves"] == "2"

    def test_degrades(self):
        from scrape_fixtures import _parse_match_stats
        assert _parse_match_stats(None) is None
        assert _parse_match_stats({"match": {}}) is None


# ── [2026-09-09] Id-keying drift + cross-sport collision regression tests ─────
# Fixtures are trimmed copies of LIVE 2026-09-09 responses (AEK Athens, uid 3250 /
# _id 122668, season 140786). They pin the root-cause fixes for the 0/202
# granular coverage in the 2026-09-08 lake: lastxextended fetched by `_id`
# silently returned a TENNIS player's doc (uid 122668 is a tennis player),
# possession_value was keyed by uid while the parser only tried `_id`, and
# topgoals entries moved to a `teams: {uid: {...}}` shape.


def _uid_lastx_doc():
    """Football doc as returned by stats_team_lastxextended/3250 (uid-keyed)."""
    return {
        "team": {"_doc": "team", "_id": 3250, "name": "AEK Athens"},
        "matches": [
            {
                "_sid": 1,
                "result": {"home": 1, "away": 0, "winner": "home"},
                "periods": {"ft": {"home": 1, "away": 0}, "p1": {"home": 1, "away": 0}},
                "corners": {"home": 7, "away": 3},
                "teams": {
                    "home": {"_id": 122668, "uid": 3250, "name": "AEK Athens"},
                    "away": {"_id": 999, "uid": 888, "name": "Opponent"},
                },
            },
            {
                "_sid": 1,
                "result": {"home": 0, "away": 2, "winner": "away"},
                "periods": {"ft": {"home": 0, "away": 2}, "p1": {"home": 0, "away": 1}},
                "corners": {"away": 3, "home": 3},
                "teams": {
                    "home": {"_id": 777, "uid": 666, "name": "Other"},
                    "away": {"_id": 122668, "uid": 3250, "name": "AEK Athens"},
                },
            },
        ],
    }


def _tennis_lastx_doc():
    """What stats_team_lastxextended/122668 ACTUALLY returned (cross-sport collision)."""
    return {
        "team": {"_doc": "team", "_id": 6857681, "name": "Daniel, Jaeda"},
        "matches": [
            {"_doctype": "tennis", "_sid": 5, "teams": {"home": {"_id": 6857681, "uid": 122668},
                                                        "away": {"_id": 10218268, "uid": 777}}},
        ],
    }


class TestUidKeyedLastxParsers:
    def test_corners_matched_by_uid_when_doc_fetched_by_uid(self):
        from scrape_fixtures import _parse_recent_form_corners
        d = _uid_lastx_doc()
        # home = 7 (venue home, queried team is home) + 3 (venue away, queried is away)
        assert _parse_recent_form_corners(d, "home") == 5.0
        # against: 3 + 3
        assert _parse_recent_form_corners(d, "home", conceded=True) == 3.0

    def test_recent_goals_matched_by_uid(self):
        from scrape_fixtures import _parse_recent_form_goals
        out = _parse_recent_form_goals(_uid_lastx_doc())
        assert out == {"scored_avg": 1.5, "conceded_avg": 0.0, "n": 2}

    def test_match_details_ht_by_uid(self):
        from scrape_fixtures import _parse_recent_match_details
        out = _parse_recent_match_details(_uid_lastx_doc())
        assert out is not None and len(out) == 2
        assert out[0] == {"venue": "home", "gf": 1.0, "ga": 0.0, "htGf": 1, "htGa": 0}
        assert out[1]["venue"] == "away"
        assert out[1]["gf"] == 2.0 and out[1]["htGf"] == 1

    def test_tennis_doc_yields_none_not_wrong_data(self):
        from scrape_fixtures import _parse_recent_form_corners
        from scrape_fixtures import _parse_recent_form_goals
        t = _tennis_lastx_doc()
        assert _parse_recent_form_corners(t, "home") is None
        assert _parse_recent_form_goals(t) is None


class TestPossessionValueDualKey:
    def _doc(self):
        return {"stats": {"uniqueteams": {
            "3250": {  # uid-keyed (live 2026-09-09 regime)
                "shots_on_goal": {"average": 3.67},
                "corner_kicks": {"average": 5.0},
                "ball_possession": {"average": 48.0},
            },
        }}}

    def test_uid_key_resolves_home_side(self):
        from scrape_fixtures import _parse_possession_value
        out = _parse_possession_value(self._doc(), 122668, None, 3250, None)
        assert out is not None and "home" in out
        assert out["home"]["corners_avg"] == 5.0

    def test_id_key_still_resolves_when_uid_keying_absent(self):
        from scrape_fixtures import _parse_possession_value
        doc = {"stats": {"uniqueteams": {
            "122668": {"corner_kicks": {"average": 4.0}},
        }}}
        out = _parse_possession_value(doc, 122668, None, None, None)
        assert out is not None and out["home"]["corners_avg"] == 4.0

    def test_neither_key_gives_none(self):
        from scrape_fixtures import _parse_possession_value
        assert _parse_possession_value(self._doc(), 1, 2, 3, 4) is None


class TestTopGoalsTeamsDictShape:
    def test_uid_keyed_teams_dict_matches(self):
        from scrape_fixtures import _parse_top_goals
        doc = {"players": [
            {"player": {"name": "Other Guy"}, "teams": {"42": {"goals": 9}}},
            {"player": {"name": "Marin, Razvan"}, "teams": {"3250": {"goals": 1}}},
        ]}
        assert _parse_top_goals(doc, 122668, 3250) == {
            "top_scorer_goals": 1, "top_scorer_name": "Marin, Razvan"}

    def test_no_total_fallback(self):
        from scrape_fixtures import _parse_top_goals
        doc = {"players": [
            {"player": {"name": "League Leader"}, "teams": {"42": {"goals": 9}},
             "total": {"goals": 9}},
        ]}
        assert _parse_top_goals(doc, 122668, 3250) is None

    def test_legacy_flat_shape_still_works(self):
        from scrape_fixtures import _parse_top_goals
        doc = {"players": [
            {"player": {"name": "Legacy"}, "team": {"_id": 122668}, "goals": 4},
        ]}
        assert _parse_top_goals(doc, 122668, 3250) == {
            "top_scorer_goals": 4, "top_scorer_name": "Legacy"}
