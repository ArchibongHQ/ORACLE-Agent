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
        # WS6 D3 (2026-10-17.1) extends the line table to 0.5–5.5, so 0.5 comes
        # back as well; the older 1.5/2.5/3.5 values are unchanged.
        out = _parse_overunder(self.DATA, HOME_UID, AWAY_UID)
        flat = {"over05_pct": 1.0, "over15_pct": 1.0, "over25_pct": 0.5, "over35_pct": 0.0}
        # The same full-time lines are mirrored in the D3 `total` sub-block (no
        # `matches` in this trimmed DATA, so no `played`, and no home/away block
        # → no `venue`).
        assert out["home"] == {**flat, "total": flat}
        # away 1.5 line has 0+0 matches → omitted; 2.5 line has 0/2 → 0.0
        assert out["away"] == {"over25_pct": 0.0, "total": {"over25_pct": 0.0}}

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

    def test_half_time_keys_survive_empty_full_time_lines(self):
        data = {"stats": {str(HOME_UID): {"team": {"_id": HOME_UID}, "matches": 16,
                                          "total": {"ft": {}, "p1": {"0.5": {"over": 13, "under": 3}}}}}}
        out = _parse_overunder(data, HOME_UID, AWAY_UID)
        assert out["home"]["ht_over05_pct"] == round(13 / 16, 3)
        assert "over05_pct" not in out["home"]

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
        # WS6 D7: this trimmed DATA carries no tournament ids, so a different-
        # competition turnaround cannot be proven -> rotation_risk is NOT emitted
        # (the real-capture tests below cover the case with ids).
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
        }
    }

    def test_extracts_yellow_red_for_venue(self):
        out = _parse_disciplinary(self.DATA, "home")
        assert out["yellow_avg"] == 4.83
        assert out["red_avg"] == 0.0
        assert "fouls_avg" not in out    # the endpoint has no fouls key; never faked

    def test_real_capture_reads_the_real_keys_and_has_no_fouls(self):
        """REAL stats_season_teamdisciplinary docs (live 2026-10-17): the endpoint carries
        yellowcards / yellowredcards / redcards / penaltiesawardedagainst (+ ...average)
        and NO fouls key, which is why fouls_avg was always empty."""
        import json as _j
        base = _Path(__file__).resolve().parent / "fixtures" / "gismo"
        neo = _j.loads((base / "stats_season_teamdisciplinary_145948_574741.json").read_text(encoding="utf-8"))
        assert not any("foul" in k for k in neo["stats"])
        # Neo Pipil, season 145948: home yellow 2.0, away 1.5, total 1.8; penalties against
        # home 1/3 -> 0.33, away 0.5, total 0.4; no reds, no second yellows.
        assert _parse_disciplinary(neo, "home") == {
            "yellow_avg": 2.0, "red_avg": 0.0, "yellowred_avg": 0.0, "penalties_against_avg": 0.33,
            "total_avg": 2.0}
        assert _parse_disciplinary(neo, "away") == {
            "yellow_avg": 1.5, "red_avg": 0.0, "yellowred_avg": 0.0, "penalties_against_avg": 0.5,
            "total_avg": 1.5}
        ftc = _j.loads((base / "stats_season_teamdisciplinary_142776_1925.json").read_text(encoding="utf-8"))
        # Ferencvarosi, season 142776: away yellow 2.2, red 0.0; home yellow 1.4, red 0.2 (1 red in 5 home games);
        # total yellow 1.8 + red 0.1 = 1.9; penalties against total 0.1.
        assert _parse_disciplinary(ftc, "home")["total_avg"] == 1.6
        assert _parse_disciplinary(ftc, "total") is not None
        assert _parse_disciplinary(ftc, "total") == {
            "yellow_avg": 1.8, "red_avg": 0.1, "yellowred_avg": 0.0, "penalties_against_avg": 0.1,
            "total_avg": 1.9}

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


# ══════════════════════════════════════════════════════════════════════════════
# WS6 (2026-10-17.1) — one test per new parser / D-item, built from REAL gismo
# captures saved under tools/fixtures/gismo/ (live, 2026-10-16, via _gismo_doc;
# big docs trimmed to the rows a test needs, field shapes untouched).
#
# NOTE on the plan's numbers: the plan quotes Neo Pipil / Sal Y Mar figures from
# the PRE-match screenshot. The capture was taken after that match was played
# (Neo Pipil 1-0), so the raw values are one match later; the pre-match numbers
# are asserted too, as "capture minus the 1-0 result". The plan's "~18%" Sal Y
# Mar conversion and "~3.37" league goals do NOT reproduce from the raw docs
# (raw: 13.2% and 3.33), so those tests assert the raw-derived values.
# ══════════════════════════════════════════════════════════════════════════════
import json as _json
from pathlib import Path as _Path

try:
    from scrape_fixtures import (
        _coords_from_googlecoords,
        _haversine_km,
        _is_finished_match,
        _merge_event_availability,
        _parse_availability,
        _parse_average_squad,
        _parse_conditions,
        _parse_league_baselines,
        _parse_match_squads,
        _parse_position_history,
        _parse_possession_value,
        _parse_scoring_conceding,
        _parse_season_halves,
        _parse_season_injuries,
        _parse_team_profile,
    )
except ImportError:  # repo root on sys.path instead of tools/
    from tools.scrape_fixtures import (
        _coords_from_googlecoords,
        _haversine_km,
        _is_finished_match,
        _merge_event_availability,
        _parse_availability,
        _parse_average_squad,
        _parse_conditions,
        _parse_league_baselines,
        _parse_match_squads,
        _parse_position_history,
        _parse_possession_value,
        _parse_scoring_conceding,
        _parse_season_halves,
        _parse_season_injuries,
        _parse_team_profile,
    )

_GISMO = _Path(__file__).resolve().parent / "fixtures" / "gismo"


def _cap(name):
    return _json.loads((_GISMO / name).read_text(encoding="utf-8"))


# Neo Pipil (home) v CD Sal Y Mar (away), Liga de Ascenso, season 145948.
NEO_ID, NEO_UID = 31903582, 574741
SAL_ID, SAL_UID = 34676312, 1386464
# Ferencvarosi (home) v Plzen (away), Europa League, season 142776.
FTC_ID, FTC_UID = 121676, 1925
PLZ_ID, PLZ_UID = 5493090, 4502
FTC_MATCH = 74172968


class TestWs6D1VenueTable:
    def test_home_away_table_halves(self):
        out = _parse_standings(_cap("stats_season_tables_145948.json"), NEO_ID, SAL_ID)
        neo_home = out["home"]["venue"]["home"]
        sal_away = out["away"]["venue"]["away"]
        # Raw capture (taken after Neo Pipil's 1-0 home win over Sal Y Mar).
        assert neo_home == {"played": 7, "w": 4, "d": 0, "l": 3, "gf": 7, "ga": 8, "points": 12, "pos": 6}
        assert sal_away == {"played": 8, "w": 2, "d": 2, "l": 4, "gf": 10, "ga": 11, "points": 8, "pos": 2}
        # Played = W+D+L, the plan's stated identity.
        for blk in (neo_home, sal_away):
            assert blk["played"] == blk["w"] + blk["d"] + blk["l"]

    def test_plan_prematch_figures_are_capture_minus_the_1_0_result(self):
        out = _parse_standings(_cap("stats_season_tables_145948.json"), NEO_ID, SAL_ID)
        n, s = dict(out["home"]["venue"]["home"]), dict(out["away"]["venue"]["away"])
        # Remove the 1-0 home win (Neo +1 W, +1 GF, +3 pts; Sal +1 L, +1 GA).
        n.update(played=n["played"] - 1, w=n["w"] - 1, gf=n["gf"] - 1, points=n["points"] - 3)
        s.update(played=s["played"] - 1, l=s["l"] - 1, ga=s["ga"] - 1)
        # The screenshot: Neo home 6 played 3-0-3 6:8 9 pts; Sal away 7 played 2-2-3 10:10 8 pts.
        assert (n["played"], n["w"], n["d"], n["l"], n["gf"], n["ga"], n["points"]) == (6, 3, 0, 3, 6, 8, 9)
        assert (s["played"], s["w"], s["d"], s["l"], s["gf"], s["ga"], s["points"]) == (7, 2, 2, 3, 10, 10, 8)


class TestWs6D2PositionHistory:
    def test_currentseason_uid_keyed_series(self):
        out = _parse_position_history(_cap("stats_season_teampositionhistory_145948_574741.json"), NEO_UID)
        assert out["current"] == 10 and out["best"] == 4 and out["worst"] == 11 and out["n"] == 12
        assert out["tableSize"] == 12
        # trend_last5 = position 5 rounds ago (round 7: 11) - now (round 12: 10)
        assert out["trend_last5"] == 1
        assert out["rounds"][0] == [1, 4] and out["rounds"][-1] == [12, 10]

    def test_other_team_series_is_never_used(self):
        # Passing a uid that is not in the doc must NOT fall back to the first series.
        assert _parse_position_history(_cap("stats_season_teampositionhistory_145948_574741.json"), 999) is None


class TestWs6D3OverUnderVenue:
    def test_venue_split_is_the_sides_own_venue(self):
        out = _parse_overunder(_cap("stats_season_overunder_145948.json"), NEO_UID, SAL_UID)
        # Neo Pipil's HOME block: 7 home matches, Over 2.5 = 3/7 (pre-match 3/6 = 50% as in the plan).
        assert out["home"]["venue"]["played"] == 7
        assert out["home"]["venue"]["over25_pct"] == round(3 / 7, 3)
        # Sal Y Mar's AWAY block: 8 away matches.
        assert out["away"]["venue"]["played"] == 8
        assert out["away"]["venue"]["over25_pct"] == 0.375
        assert out["home"]["total"]["played"] == 12 and out["home"]["matches"] == 12

    def test_all_six_lines_present(self):
        out = _parse_overunder(_cap("stats_season_overunder_145948.json"), NEO_UID, SAL_UID)
        for k in ("over05_pct", "over15_pct", "over25_pct", "over35_pct", "over45_pct", "over55_pct"):
            assert k in out["home"] and k in out["home"]["venue"]

    def test_half_blocks_only_where_the_league_has_them(self):
        us = _parse_overunder(_cap("stats_season_overunder_142776.json"), FTC_UID, PLZ_UID)
        assert "ht_over05_pct" in us["home"] and "sh_over05_pct" in us["home"]
        es = _parse_overunder(_cap("stats_season_overunder_145948.json"), NEO_UID, SAL_UID)
        assert "ht_over05_pct" not in es["home"]


class TestWs6D3ScoringConceding:
    def test_el_salvador_has_no_half_time_fields_and_no_minutes(self):
        out = _parse_scoring_conceding(_cap("stats_season_teamscoringconceding_145948_574741_10.json"), "home")
        for blk in (out, out["total"], out["home"], out["away"]):
            for k in ("scoring_1h_rate", "goals_1h_avg", "goals_2h_avg", "conceded_1h_avg", "conceded_2h_avg"):
                assert k not in blk, (k, blk)
        assert "minutes" not in out
        # Full-time figures still come through.
        assert out["total"]["matches"] == 10 and out["total"]["btts_rate"] == 0.2
        assert out["total"]["clean_sheet_rate"] == 0.4 and out["total"]["failed_to_score_rate"] == 0.4
        assert out["home"]["matches"] == 6 and out["away"]["matches"] == 4

    def test_europa_league_team_keeps_real_half_time_data(self):
        out = _parse_scoring_conceding(_cap("stats_season_teamscoringconceding_142776_1925_10.json"), "home")
        assert out["total"]["goals_1h_avg"] == 0.9 and out["total"]["goals_2h_avg"] == 1.2
        assert out["total"]["conceded_1h_avg"] == 0.4 and out["total"]["conceded_2h_avg"] == 0.3
        assert out["total"]["scoring_1h_rate"] == 0.7
        assert out["home"]["goals_2h_avg"] == 1.6 and out["home"]["matches"] == 5
        assert out["minutes"]["scored"]["46-60"] == 0.8 and out["minutes"]["conceded"]["76-90"] == 0.6

    def test_total_block_survives_zero_own_venue_matches(self):
        doc = _cap("stats_season_teamscoringconceding_142776_1925_10.json")
        doc["stats"]["totalmatches"]["home"] = 0
        out = _parse_scoring_conceding(doc, "home")
        assert out is not None and out["total"]["matches"] == 10 and "home" not in out


class TestWs6SeasonHalves:
    def test_europa_league_halves_from_first_half_totals(self):
        # scored 21 (9 in the 1st half) + conceded 7 (4) over 10 matches.
        out = _parse_season_halves(_cap("stats_season_teamscoringconceding_142776_1925_10.json"))
        assert out == {"goals_p1": 13, "goals_p2": 15, "matches": 10}

    def test_no_half_time_data_gives_none_never_zero(self):
        assert _parse_season_halves(_cap("stats_season_teamscoringconceding_145948_574741_10.json")) is None


class TestWs6D4LeagueBaselines:
    def _es(self):
        return _parse_league_baselines(
            _cap("stats_season_overunder_145948.json"),
            _cap("stats_season_fixtures_145948.json"),
            _cap("stats_season_uniqueteamstats_145948.json"),
            196642,
        )

    def test_el_salvador_goals_and_overs(self):
        out = self._es()
        assert out["matches"] == 147
        # Raw league.totals.goalsscored.ft.average is 3.33 (the plan's ~3.37 does not reproduce).
        assert abs(out["goals_ft_avg"] - 3.33) < 0.005
        assert abs(out["goals_ft_avg"] - 3.37) <= 0.05  # still inside the plan's tolerance
        assert abs(out["over"]["1.5"] - 0.79) <= 0.02
        # No half-time record in this league -> absent, never 0.
        assert "goals_p1_avg" not in out and "goals_p2_avg" not in out

    def test_corners_and_cards_are_per_match_not_per_team(self):
        out = self._es()
        teams = _cap("stats_season_uniqueteamstats_145948.json")["stats"]["uniqueteams"]
        tot = sum(t["corner_kicks"]["total"] for t in teams.values())
        mm = sum(t["corner_kicks"]["matches"] for t in teams.values())
        assert out["corners_avg"] == round(2 * tot / mm, 3)
        assert out["corners_avg"] > 9  # ~10.2 per match (both teams), not ~5.1 per team

    # LIMITATION: the saved uniqueteamstats capture holds only 2 teams, so the
    # league corners/cards/conversion checks here prove the formula and per-match
    # doubling on that tiny sample, not league-wide behaviour. No data is invented.
    def test_cards_avg_includes_yellow_red_cards(self):
        uts = {"stats": {"uniqueteams": {
            "1": {"yellow_cards": {"total": 20, "matches": 10},
                  "red_cards": {"total": 1, "matches": 10},
                  "yellowred_cards": {"total": 2, "matches": 10}}}}}
        out = _parse_league_baselines(None, None, uts)
        assert out["cards_avg"] == round(2 * (2.0 + 0.1 + 0.2), 3)

    def test_league_conversion_is_goals_per_shot_on_target(self):
        out = self._es()
        teams = _cap("stats_season_uniqueteamstats_145948.json")["stats"]["uniqueteams"]
        goals = sum(t["goals_scored"]["total"] for t in teams.values())
        sot = sum(t["shots_on_goal"]["total"] for t in teams.values())
        assert out["conversion"] == round(goals / sot, 4)

    def test_btts_uses_the_same_sample_as_league_totals(self):
        # Season 142776 holds finished matches of THREE tournaments (56 + 24 + 36)
        # while league.totals covers only the 36 league-phase matches.
        ou, fx = _cap("stats_season_overunder_142776.json"), _cap("stats_season_fixtures_142776.json")
        out = _parse_league_baselines(ou, fx, None, 151681)
        assert out["matches"] == 36 and out["btts_matches"] == 36
        lp = [
            m for m in fx["matches"]
            if m["_tid"] == 151681 and _is_finished_match(m, 4_000_000_000)
        ]
        assert len(lp) == 36
        both = sum(1 for m in lp if m["result"]["home"] > 0 and m["result"]["away"] > 0)
        assert out["btts_rate"] == round(both / 36, 3) == 0.528
        # The all-tournaments rate (the old bug) is different.
        fin = [m for m in fx["matches"] if _is_finished_match(m, 4_000_000_000)]
        assert len(fin) == 116
        assert round(sum(1 for m in fin if m["result"]["home"] > 0 and m["result"]["away"] > 0) / 116, 3) == 0.474
        assert out["goals_p1_avg"] == 1.28 and out["goals_p2_avg"] == 1.58

    def test_btts_omitted_when_sample_cannot_be_aligned(self):
        ou, fx = _cap("stats_season_overunder_142776.json"), _cap("stats_season_fixtures_142776.json")
        ou["league"]["totals"]["matches"] = 45  # no tournament is within tolerance of 45
        assert "btts_rate" not in _parse_league_baselines(ou, fx, None, None)

    def test_btts_tolerates_a_small_results_lag(self):
        # Finished groups are 56 / 24 / 36: a league block claiming 35 / 37 / 38 is
        # a small results lag against the 36-match league phase -> btts_rate stays.
        for want in (35, 37, 38):
            ou, fx = _cap("stats_season_overunder_142776.json"), _cap("stats_season_fixtures_142776.json")
            ou["league"]["totals"]["matches"] = want
            out = _parse_league_baselines(ou, fx, None, None)
            assert out["btts_rate"] == 0.528 and out["btts_matches"] == 36, want

    def test_unfinished_and_voided_matches_are_not_finished(self):
        base = {"result": {"home": 1, "away": 0}, "time": {"uts": 1_000}}
        assert _is_finished_match(base, 1_000_000)
        assert not _is_finished_match({**base, "postponed": True}, 1_000_000)
        assert not _is_finished_match({**base, "walkover": True}, 1_000_000)
        assert not _is_finished_match({**base, "result": {"home": None, "away": None}}, 1_000_000)
        assert not _is_finished_match({**base, "time": {"uts": 999_000}}, 1_000_000)  # kicked off < 3h ago


class TestWs6D5PossessionValue:
    def test_conversion_and_sample(self):
        out = _parse_possession_value(
            _cap("stats_season_uniqueteamstats_145948.json"), NEO_ID, SAL_ID, NEO_UID, SAL_UID
        )
        # Raw: Neo goals/(on+off+blocked) = 5.66% ; Sal 13.19% (plan's ~5% / ~18% - only Neo reproduces).
        assert abs(out["home"]["conversion"] - 0.0566) < 0.0005
        assert abs(out["away"]["conversion"] - 0.1319) < 0.0005
        assert out["home"]["matches"] == 5 and out["away"]["matches"] == 6
        assert out["home"]["goals_scored_avg"] == 0.6 and out["away"]["clean_sheets"] == 2


class TestWs6D5ZeroMatches:
    def test_team_with_zero_matches_emits_no_goal_averages(self):
        doc = _cap("stats_season_uniqueteamstats_145948.json")
        entry = doc["stats"]["uniqueteams"][str(NEO_UID)]
        entry["matches"]["total"] = 0
        entry["goals_scored"]["average"] = 0.0
        entry["goals_conceded"]["average"] = 0.0
        out = _parse_possession_value(doc, NEO_ID, SAL_ID, NEO_UID, SAL_UID)
        assert "goals_scored_avg" not in out["home"] and "goals_conceded_avg" not in out["home"]
        assert "goals_scored_avg" in out["away"]


class TestWs6D6Availability:
    INJ = None

    def test_injury_rows_are_filtered_to_the_team_and_deduplicated(self):
        inj = _cap("stats_season_injuries_142776.json")
        out = _parse_season_injuries(inj, 2962)
        assert out == {"missing": 1, "doubtful": 0, "missing_ids": [961253], "missing_names": ["Schuurs, Perr"]}
        # Duplicate the same player's row: still one missing player.
        assert _parse_season_injuries(inj + [inj[0]], 2962)["missing"] == 1

    def test_expired_status_is_not_counted(self):
        inj = _cap("stats_season_injuries_142776.json")
        end = inj[0]["status"]["end"]["uts"]
        assert _parse_season_injuries(inj, 2962, kickoff_uts=end - 86400)["missing"] == 1
        assert _parse_season_injuries(inj, 2962, kickoff_uts=end + 86400)["missing"] == 0

    def test_team_without_rows_reads_zero_when_the_league_publishes_a_list(self):
        inj = _cap("stats_season_injuries_142776.json")
        assert _parse_season_injuries(inj, FTC_UID) == {
            "missing": 0, "doubtful": 0, "missing_ids": [], "missing_names": [],
        }
        # An EMPTY league list (El Salvador) stays None - no data is not "all fit".
        assert _parse_season_injuries([], FTC_UID) is None

    def test_average_squad_and_match_squads(self):
        aqs = _parse_average_squad(_cap("stats_team_averagesquad_1925.json"))
        assert aqs["formation"] == "3-5-2" and aqs["avg_age"] == 27.3 and len(aqs["starting_xi_ids"]) == 11
        sq = _parse_match_squads(_cap("match_squads_74172968.json"))
        assert sq["home"]["confirmed"] and len(sq["home"]["player_ids"]) == 11
        assert sq["away"]["formation"] == "4-2-3-1"

    def test_confirmed_xi_vs_usual_xi_drives_missing_starters(self):
        inj = _cap("stats_season_injuries_142776.json")
        aqs = _parse_average_squad(_cap("stats_team_averagesquad_1925.json"))
        sq = _parse_match_squads(_cap("match_squads_74172968.json"))
        tg = {"home": {"top_scorer_name": "Lopes Cruz, Carlos Eduardo", "top_scorer_id": 2044853}}
        out = _parse_availability(inj, sq, {"home": aqs}, tg, FTC_UID, PLZ_UID)
        # Real data: 8 of the usual XI start, so 3 usual starters are not in the XI
        # - but the injury feed lists none of them, so that is ROTATION, not
        # "missing": no missing starters, and the top scorer starting keeps the
        # key-player flag at 1.
        xi, confirmed = set(aqs["starting_xi_ids"]), set(sq["home"]["player_ids"])
        assert len(xi - confirmed) == 3
        assert out["home"]["missing_usual_starters"] == 0
        assert out["home"]["keyPlayerPresent"] == 1
        assert out["home"]["confirmed_xi"] is True and out["home"]["formation"] == "3-5-2"
        assert "missing_top_scorer" not in out["home"]  # the top scorer IS in the XI
        # Plzen: league list exists, no rows, no usual XI -> zero missing, flag 1.
        assert out["away"]["missing"] == 0 and out["away"]["keyPlayerPresent"] == 1

    def test_only_injured_absent_starters_count_as_missing(self):
        inj = _cap("stats_season_injuries_142776.json")
        aqs = _parse_average_squad(_cap("stats_team_averagesquad_1925.json"))
        sq = _parse_match_squads(_cap("match_squads_74172968.json"))
        tg = {"home": {"top_scorer_name": "Lopes Cruz, Carlos Eduardo", "top_scorer_id": 2044853}}
        rotated = sorted(set(aqs["starting_xi_ids"]) - set(sq["home"]["player_ids"]))
        rows = []
        for pid in rotated[:2]:  # two usual starters out injured AND absent from the XI
            row = _json.loads(_json.dumps(inj[0]))
            row["uniqueteam"]["_id"] = FTC_UID
            row["player"]["_id"] = pid
            row["status"]["missing"], row["status"]["doubtful"] = True, False
            rows.append(row)
        out = _parse_availability(inj + rows, sq, {"home": aqs}, tg, FTC_UID, PLZ_UID)
        assert out["home"]["missing_usual_starters"] == 2  # the 3rd rotated starter is not counted
        assert out["home"]["keyPlayerPresent"] == 0

    def test_formation_alone_never_sets_key_player_present(self):
        aqs = _parse_average_squad(_cap("stats_team_averagesquad_1925.json"))
        out = _parse_availability([], None, {"home": aqs}, None, FTC_UID, PLZ_UID)
        assert out["home"] == {"formation": "3-5-2"}
        # confirmed_xi flag with < 11 ids and no injury feed: still no flag.
        out2 = _parse_availability([], {"home": {"confirmed": True, "player_ids": [1, 2, 3]}}, None, None, FTC_UID, None)
        assert "keyPlayerPresent" not in out2["home"]

    def test_merge_never_overwrites_external_zero_with_one(self):
        ext = {"home": {"idx": 3, "keyPlayerPresent": 0}, "away": {"idx": 1, "keyPlayerPresent": 1}}
        gz = {"home": {"keyPlayerPresent": 1, "missing": 0}, "away": {"keyPlayerPresent": 0}}
        out = _merge_event_availability(ext, gz)
        assert out["home"]["keyPlayerPresent"] == 0 and out["home"]["idx"] == 3 and out["home"]["missing"] == 0
        assert out["away"]["keyPlayerPresent"] == 0  # gismo 0 wins over external 1
        assert _merge_event_availability(ext, None) is ext


class TestWs6D7NextMatch:
    FX = None

    def _args(self):
        return _cap("stats_season_fixtures_142776.json"), _cap("stats_team_nextx_1925_5.json")

    def test_cross_competition_next_match_flags_rotation(self):
        fx, nx = self._args()
        # Domestic NB I match (tournament 50) 2 days after a Europa League kickoff (tid 151681).
        ko = nx["matches"][0]["time"]["uts"] - 2 * 86400
        out = _parse_rest_congestion(fx, FTC_ID, PLZ_ID, ko, 151681, FTC_MATCH, {"home": (nx, FTC_UID)})
        assert out["home"]["next_competition"] == "NB I"
        assert out["home"]["next_opponent"] == "Kisvarda FC"
        assert out["home"]["next_days"] == 2.0 and out["home"]["rotation_risk"] is True

    def test_same_competition_or_unknown_tid_is_not_flagged(self):
        fx, nx = self._args()
        ko = nx["matches"][0]["time"]["uts"] - 2 * 86400
        # Same competition id -> False (not True).
        same = _parse_rest_congestion(fx, FTC_ID, PLZ_ID, ko, 50, FTC_MATCH, {"home": (nx, FTC_UID)})
        assert same["home"]["rotation_risk"] is False
        # Unknown own tournament id -> the key is not written at all.
        unk = _parse_rest_congestion(fx, FTC_ID, PLZ_ID, ko, None, FTC_MATCH, {"home": (nx, FTC_UID)})
        assert "rotation_risk" not in unk["home"]

    def test_unsorted_next_list_uses_the_earliest_future_match(self):
        fx, nx = self._args()
        ko = nx["matches"][0]["time"]["uts"] - 2 * 86400
        shuffled = {**nx, "matches": list(reversed(nx["matches"]))}
        base = _parse_rest_congestion(fx, FTC_ID, PLZ_ID, ko, 151681, FTC_MATCH, {"home": (nx, FTC_UID)})
        out = _parse_rest_congestion(fx, FTC_ID, PLZ_ID, ko, 151681, FTC_MATCH, {"home": (shuffled, FTC_UID)})
        assert out["home"]["next_days"] == base["home"]["next_days"] == 2.0
        assert out["home"]["next_opponent"] == base["home"]["next_opponent"]

    def test_far_next_match_is_not_rotation(self):
        fx, nx = self._args()
        ko = nx["matches"][0]["time"]["uts"] - 6 * 86400
        out = _parse_rest_congestion(fx, FTC_ID, PLZ_ID, ko, 151681, FTC_MATCH, {"home": (nx, FTC_UID)})
        assert out["home"]["rotation_risk"] is False

    def test_own_match_is_never_last_or_next(self):
        fx = _cap("stats_season_fixtures_142776.json")
        own = next(m for m in fx["matches"] if m["_id"] == FTC_MATCH)
        ko = own["time"]["uts"]
        with_own = _parse_rest_congestion(fx, FTC_ID, PLZ_ID, ko, 151681, FTC_MATCH)
        fx2 = {**fx, "matches": [m for m in fx["matches"] if m["_id"] != FTC_MATCH]}
        without = _parse_rest_congestion(fx2, FTC_ID, PLZ_ID, ko, 151681, FTC_MATCH)
        assert with_own == without


class TestWs6D8ConditionsAndManager:
    def test_haversine_known_distance(self):
        # London (51.5074, -0.1278) -> Paris (48.8566, 2.3522) is about 344 km.
        assert abs(_haversine_km((51.5074, -0.1278), (48.8566, 2.3522)) - 343.6) < 1.5

    def test_coords_parsing(self):
        assert _coords_from_googlecoords("47.475278,19.096111") == (47.475278, 19.096111)
        assert _coords_from_googlecoords("95,10") is None and _coords_from_googlecoords("x,y") is None
        assert _coords_from_googlecoords(None) is None

    def test_conditions_from_match_info_and_away_stadium(self):
        mi = _cap("match_info_74172968.json")
        away_coords = _coords_from_googlecoords(_cap("stats_team_info_4502.json")["stadium"]["googlecoords"])
        out = _parse_conditions(mi, away_coords, venue_altitude_m=120.0, away_altitude_m=330.0)
        # Plzen (Doosan Arena) -> Budapest (Groupama Arena): about 490 km great-circle.
        assert abs(out["travel_km"] - 490) < 5
        assert out["referee"] == {"name": "Sylwestrzak, Damian", "id": 1606598}
        assert out["weather"] == 2 and out["pitchcondition"] == 1
        assert "wind" not in out and "temperature" not in out  # null in the source: omitted, not 0
        assert out["altitude_m"] == 120.0 and out["away_home_altitude_m"] == 330.0

    def test_forecast_codes_use_strictly_greater_than_threshold(self):
        mi = _cap("match_info_74172968.json")
        rain = _parse_conditions(mi, forecast={"windKph": 45.0, "precipMm": 5.01, "tempC": 8.0})
        assert rain["weather_code"] == "heavy rain" and rain["wind_kmh"] == 45.0
        edge = _parse_conditions(mi, forecast={"windKph": 10.0, "precipMm": 5.0, "tempC": 8.0})
        assert "weather_code" not in edge  # exactly 5.0 mm is not "adverse" (fetch_weather uses >)
        snow = _parse_conditions(mi, forecast={"precipMm": 1.0, "tempC": -2.0})
        assert snow["weather_code"] == "snow"

    def test_manager_tenure_from_membersince(self):
        ko = 1_792_339_200  # 2026-10-18
        prof = _parse_team_profile(_cap("stats_team_info_1925.json"), ko)
        assert prof["manager"] == "Borbely, Balazs"
        assert prof["manager_since"] == 1_780_272_000  # 2026-06-01
        assert prof["manager_days"] == (ko - 1_780_272_000) // 86400 == 139
        prof2 = _parse_team_profile(_cap("stats_team_info_4502.json"), ko)
        assert prof2["manager_days"] == (ko - prof2["manager_since"]) // 86400

    def test_elevation_http_runs_outside_the_lock_and_trips_a_breaker(self, monkeypatch):
        import threading
        import urllib.request

        import scrape_fixtures as sf_mod

        monkeypatch.setattr(sf_mod, "_ELEVATION_CACHE", {})
        monkeypatch.setattr(sf_mod, "_ELEVATION_FAILED", set())
        monkeypatch.setattr(sf_mod, "_ELEVATION_STATE", {"consec_fails": 0})
        monkeypatch.setattr(sf_mod, "_save_elevation_cache", lambda cache: None)
        calls = []

        def boom(req, timeout=None):
            calls.append((timeout, sf_mod._ELEVATION_LOCK.locked()))
            raise OSError("down")

        monkeypatch.setattr(urllib.request, "urlopen", boom)
        for i in range(6):
            assert sf_mod._elevation_m((47.0 + i, 19.0)) is None
        assert len(calls) == 3  # breaker: no more calls after 3 consecutive failures
        assert all(timeout == 4 and not locked for timeout, locked in calls)
        assert isinstance(sf_mod._ELEVATION_LOCK, type(threading.Lock()))


class TestWs6D10UnderstatAdvanced:
    """Understat advanced metrics for the six leagues only (never estimated)."""

    FIX = _Path(__file__).resolve().parent / "fixtures" / "understat"

    def _adv(self, tmp_path):
        import shutil

        import build_xg_table as bxt

        for f in self.FIX.glob("understat_adv_*.json"):
            shutil.copy(f, tmp_path / f.name)
        return bxt, bxt.build_advanced(8, tmp_path)

    def test_rolling_means_and_pooled_ppda(self, tmp_path):
        bxt, adv = self._adv(tmp_path)
        rows = _json.loads((self.FIX / "understat_adv_EPL_2026.json").read_text(encoding="utf-8"))["Arsenal"]
        rec = adv[bxt.normalise("Arsenal")]
        assert rec["adv_n"] == len(rows) <= 8 and rec["src"] == "understat" and rec["div"] == "E0"
        assert rec["npxg"] == round(sum(r["npxG"] for r in rows) / len(rows), 4)
        assert rec["npxga"] == round(sum(r["npxGA"] for r in rows) / len(rows), 4)
        assert rec["ppda"] == round(sum(r["ppda"]["att"] for r in rows) / sum(r["ppda"]["def"] for r in rows), 4)
        assert rec["oppda"] == round(
            sum(r["ppda_allowed"]["att"] for r in rows) / sum(r["ppda_allowed"]["def"] for r in rows), 4
        )
        assert rec["deep"] == round(sum(r["deep"] for r in rows) / len(rows), 4)
        assert rec["deep_allowed"] == round(sum(r["deep_allowed"] for r in rows) / len(rows), 4)

    def test_merge_adds_to_known_teams_and_adds_rfpl_whole(self, tmp_path):
        bxt, adv = self._adv(tmp_path)
        key_ars, key_spa = bxt.normalise("Arsenal"), bxt.normalise("Spartak Moscow")
        table = {key_ars: {"xgf": 2.0, "xga": 0.8, "n": 8, "div": "E0", "src": "understat"},
                 "some fotmob team": {"xgf": 1.0, "xga": 1.0, "n": 5, "div": "", "src": "fotmob"}}
        n = bxt.merge_advanced(table, adv)
        assert n == 3  # Arsenal (updated) + Aston Villa and Spartak (added whole)
        assert table[key_ars]["xgf"] == 2.0 and "npxg" in table[key_ars] and "ppda" in table[key_ars]
        assert table[key_spa]["div"] == "RPL" and table[key_spa]["src"] == "understat"
        # Non-Understat tiers never gain these keys.
        assert "npxg" not in table["some fotmob team"] and "ppda" not in table["some fotmob team"]

    def test_xg_for_passes_fields_through_only_when_present(self):
        import scrape_fixtures as sf_mod

        table = {"arsenal": {"xgf": 2.0, "xga": 0.8, "src": "understat", "npxg": 1.8, "npxga": 0.7,
                             "ppda": 9.5, "oppda": 12.1, "deep": 8.0, "deep_allowed": 5.0},
                 "plain fc": {"xgf": 1.2, "xga": 1.3, "src": "fotmob"}}
        out = sf_mod._xg_for(table, "Arsenal")
        assert out["npxg"] == 1.8 and out["ppda"] == 9.5 and out["deep_allowed"] == 5.0
        plain = sf_mod._xg_for(table, "Plain FC")
        assert not any(k in plain for k in ("npxg", "npxga", "ppda", "oppda", "deep", "deep_allowed"))

    def test_trim_league_data_keeps_only_prior_fields(self):
        import fetch_xg

        payload = {"teams": {"1": {"title": "X", "history": [{"h_a": "h", "xG": 1.0, "scored": 3, "date": "2026-08-01"}]}}}
        assert fetch_xg.trim_league_data(payload) == {"X": [{"h_a": "h", "date": "2026-08-01", "xG": 1.0}]}


# ══════════════════════════════════════════════════════════════════════════════
# WS8 (2026-10-17.1) — lastx matches 6-30 kept for the Recent10 corner group.
# Capture: REAL stats_team_lastxextended/1925 (Ferencvarosi, live 2026-10-17),
# trimmed to its 17 newest matches (shape untouched). The newest 5 belong to Recent5
# (recentMatchDetails / recentCorners); the long rows are matches 6.. only.
# ══════════════════════════════════════════════════════════════════════════════
class TestRecentMatchDetailsLong:
    def _doc(self):
        return _json.loads((_GISMO / "stats_team_lastxextended_1925.json").read_text(encoding="utf-8"))

    def test_corner_counts_per_row_hand_computed(self):
        from scrape_fixtures import _parse_recent_match_details_long
        rows = _parse_recent_match_details_long(self._doc())
        assert len(rows) == 12        # 17 captured matches - the newest 5
        # Venue-keyed {home, away} corners mapped to the queried team (uid 1925), matches 6.. newest first:
        # m5 home 5-1, m6 away (home 4, away 9), m7 away (2, 5), m8 home 9-4, m9 away (7, 5), m10 away (2, 1),
        # m11 away (9, 6), m12 away (2, 3), m13 away (5, 2), m14 away (5, 2), m15 away (8, 2), m16 away (7, 2).
        assert [(r["cf"], r["ca"]) for r in rows] == [
            (5, 1), (9, 4), (5, 2), (9, 4), (5, 7), (1, 2), (6, 9), (3, 2), (2, 5), (2, 5), (2, 8), (2, 7)]
        assert rows[0]["date"] == "06/09/26" and rows[11]["date"] == "26/07/26"
        # Recent10 = matches 6-15 = the first 10 rows: cf 5+9+5+9+5+1+6+3+2+2 = 47, ca 1+4+2+4+7+2+9+2+5+5 = 41
        assert sum(r["cf"] for r in rows[:10]) == 47 and sum(r["ca"] for r in rows[:10]) == 41

    def test_recent5_and_recent10_share_no_match_rows(self):
        from scrape_fixtures import (
            _parse_recent_form_corners, _parse_recent_match_details, _parse_recent_match_details_long)
        d = self._doc()
        short, long_ = _parse_recent_match_details(d), _parse_recent_match_details_long(d)
        d5, d10 = [r["date"] for r in short], [r["date"] for r in long_]
        assert d5 == ["15/10/26", "10/10/26", "20/09/26", "17/09/26", "12/09/26"]
        assert not set(d5) & set(d10) and len(set(d5 + d10)) == 17      # every captured match counted once
        # Recent5's corner means come from those 5 matches only: cf (7+1+7+3+8)/5, ca (3+7+3+11+4)/5
        assert _parse_recent_form_corners(d, "home") == 5.2
        assert _parse_recent_form_corners(d, "home", conceded=True) == 5.6

    def test_cap_and_the_short_parser_is_untouched(self):
        from scrape_fixtures import _parse_recent_match_details, _parse_recent_match_details_long
        d = self._doc()
        assert len(_parse_recent_match_details_long(d, n=8)) == 3          # matches[5:8]
        assert _parse_recent_match_details_long(d, n=5) is None            # nothing after the newest 5
        short = _parse_recent_match_details(d)
        assert len(short) == 5 and short[0] == {
            "venue": "home", "gf": 2.0, "ga": 1.0, "htGf": 0, "htGa": 0, "date": "15/10/26", "fg": "scored"}

    def test_rows_without_corners_postponed_or_foreign_are_skipped(self):
        from scrape_fixtures import _parse_recent_match_details_long
        d = self._doc()
        m = d["matches"]
        m[0]["corners"] = None                  # inside the newest 5: skipped by INDEX, no effect on the long rows
        m[5]["corners"] = None
        m[6]["postponed"] = True
        m[7]["teams"]["home"]["uid"] = m[7]["teams"]["away"]["uid"] = 999
        m[7]["teams"]["home"]["_id"] = m[7]["teams"]["away"]["_id"] = 998
        rows = _parse_recent_match_details_long(d)
        assert len(rows) == 9        # 12 - no corners - postponed - foreign teams
        assert rows[0] == {"cf": 9.0, "ca": 4.0, "date": "27/08/26", "fg": "scored"}
        assert _parse_recent_match_details_long({}) is None
        assert _parse_recent_match_details_long({"team": {"_id": 1}, "matches": []}) is None


def test_squad_parsers_run_inside_safe():
    """A parser bug on one fixture must not null its other stats: `_parse_average_squad` and
    `_parse_match_squads` are called through `_safe(...)` like the other WS6 parsers."""
    import ast as _ast
    src = (_Path(__file__).resolve().parent / "scrape_fixtures.py").read_text(encoding="utf-8")
    tree = _ast.parse(src)
    detail = next(n for n in _ast.walk(tree) if isinstance(n, _ast.FunctionDef) and n.name == "_fetch_fixture_detail")
    direct, wrapped = [], []
    for node in _ast.walk(detail):
        if isinstance(node, _ast.Call):
            if isinstance(node.func, _ast.Name) and node.func.id in ("_parse_average_squad", "_parse_match_squads"):
                direct.append(node.func.id)
            if isinstance(node.func, _ast.Name) and node.func.id == "_safe" and node.args \
                    and isinstance(node.args[0], _ast.Name):
                wrapped.append(node.args[0].id)
    assert direct == [] and {"_parse_average_squad", "_parse_match_squads"} <= set(wrapped)
