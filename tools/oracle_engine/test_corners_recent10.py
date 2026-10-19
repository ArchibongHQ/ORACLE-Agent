"""§23.12 (2026-10-17.1, WS8) the Recent10 corner group.

Rows are ``stats.recentMatchDetails_long.<side>[{cf, ca, date}]`` (corners won / conceded, newest
first). Expected values are HAND-COMPUTED literals. Contract: ``corners.slip.recent10_weight`` = 0.7 =
``families.recent_weight``; ``corners.lambda_clamp`` = [1.5, 12].
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from . import corners_slip as CS
from . import source_families as SF
from .directive import METHOD_PARAMS as P
from .test_corners_wp6 import _by_id, _ev, _mk, _x12

NOW = datetime(2026, 10, 17, 12, 0, tzinfo=timezone.utc)


def _rows(cf, ca, n=12, date="10/10/26"):
    return [{"cf": cf, "ca": ca, "date": date} for _ in range(n)]


def _with_long(ev, home, away):
    ev["stats"]["recentMatchDetails_long"] = {"home": home, "away": away}
    return ev


def test_the_weight_is_a_contract_key_equal_to_the_recent_family_weight():
    assert P["corners"]["slip"]["recent10_weight"] == P["families"]["recent_weight"] == 0.7
    assert CS.GROUPS == ("Recent5", "Recent10", "SeasonTable")


def test_recent10_lambdas_hand_computed():
    # home won 6 / conceded 4, away won 5 / conceded 3 per match:
    # lh = (6 + 3) / 2 = 4.5, la = (5 + 4) / 2 = 4.5, lt = 9.
    g = CS.corner_groups(_with_long(_ev([]), _rows(6, 4), _rows(5, 3)))
    assert list(g) == ["Recent5", "Recent10", "SeasonTable"]
    r = g["Recent10"]
    assert (r["lh"], r["la"], r["lt"], r["w"], r["n_home"], r["n_away"]) == (4.5, 4.5, 9.0, 0.7, 10, 10)
    # Recent5 and SeasonTable are untouched by the new group: (6+6)/2, (5+5)/2.
    assert (g["Recent5"]["lh"], g["Recent5"]["la"]) == (6.0, 5.0)


def test_only_the_newest_ten_rows_count():
    home = _rows(6, 4, 10) + _rows(100, 100, 2)        # rows 11-12 are wild and must be ignored
    g = CS.corner_groups(_with_long(_ev([]), home, _rows(5, 3)))
    assert (g["Recent10"]["lh"], g["Recent10"]["la"]) == (4.5, 4.5)


def test_rows_without_numbers_do_not_count_and_nine_rows_is_not_enough():
    home = _rows(6, 4, 9) + [{"cf": None, "ca": 3, "date": "01/10/26"}, {"cf": 6, "date": "01/10/26"}]
    assert "Recent10" not in CS.corner_groups(_with_long(_ev([]), home, _rows(5, 3)))
    # a tenth numeric row behind the junk makes the window
    home.append({"cf": 6, "ca": 4, "date": "01/10/26"})
    assert "Recent10" in CS.corner_groups(_with_long(_ev([]), home, _rows(5, 3)))


def test_one_side_short_or_key_absent_means_no_group_and_old_pricing_exactly():
    base = CS.corner_groups(_ev([]))
    assert "Recent10" not in base
    assert "Recent10" not in CS.corner_groups(_with_long(_ev([]), _rows(6, 4), _rows(5, 3, 8)))
    assert "Recent10" not in CS.corner_groups(_with_long(_ev([]), _rows(6, 4), []))
    same = CS.corner_groups(_with_long(_ev([]), [], []))
    assert same == base


def test_lambda_clamp_applies():
    g = CS.corner_groups(_with_long(_ev([]), _rows(40, 40), _rows(40, 40)))["Recent10"]
    assert (g["lh"], g["la"]) == (12, 12)                     # corners.lambda_clamp high
    g = CS.corner_groups(_with_long(_ev([]), _rows(0, 0), _rows(0, 0)))["Recent10"]
    assert (g["lh"], g["la"]) == (1.5, 1.5)                   # corners.lambda_clamp low


def test_expected_total_averages_three_groups():
    # Recent5 lt 11, SeasonTable lt 11, Recent10 lt 9 -> E = 31/3 (>= rich_min_total 10 ... 10.333)
    mkts = [_mk("Corners - Over/Under", 8.5, 1.9, 1.9)]
    blk = CS.score_corners(_with_long(_ev(mkts), _rows(6, 4), _rows(5, 3)), "shin", None, None)
    assert blk["expected_total"] == pytest.approx(31 / 3)
    assert blk["eligible"] is True
    # a cold Recent10 (lt 6) drags E to 28/3 = 9.33 < 10: not corners rich
    cold = CS.score_corners(_with_long(_ev(mkts), _rows(3, 3), _rows(3, 3)), "shin", None, None)
    assert cold["expected_total"] == pytest.approx(28 / 3) and cold["eligible"] is False
    assert cold["reason"] == "not corners rich"


def test_candidate_votes_with_three_groups_and_weighted_p_raw():
    mkts = [_mk("Corners - Over/Under", 8.5, 1.9, 1.9), _x12(2.6, 3.3, 2.7)]
    blk = CS.score_corners(_with_long(_ev(mkts), _rows(6, 4), _rows(5, 3)), "shin", None, None)
    c = _by_id({"corners": blk})["cor_t_o85"]
    assert set(c["per_group"]) == {"Recent5", "Recent10", "SeasonTable"}
    phi, dist = CS._phi(), CS._distribution()
    pr = {"Recent5": CS._over_p(11.0, 8.5, phi, dist), "Recent10": CS._over_p(9.0, 8.5, phi, dist),
          "SeasonTable": CS._over_p(11.0, 8.5, phi, dist)}
    w = {"Recent5": 0.7, "Recent10": 0.7, "SeasonTable": 1.0}
    assert c["p_raw"] == pytest.approx(sum(pr[k] * w[k] for k in pr) / sum(w.values()))
    for k in pr:
        assert c["per_group"][k]["p_raw"] == pytest.approx(pr[k])
    # the bar is unchanged: >= 2 green groups and 0 opposing; group_share is green / applicable groups
    assert c["group_share"] == pytest.approx(len(c["green_groups"]) / 3)
    assert set(c["green_groups"]) <= {"Recent5", "Recent10", "SeasonTable"}


def _hot_ev(mkts):
    ev = _ev(mkts)
    st = ev["stats"]
    st["recentCorners"] = dict(home=12.0, away=12.0)
    st["recentCornersAgainst"] = dict(home=12.0, away=12.0)
    st["possessionValue"] = dict(home=dict(corners_avg=12.0), away=dict(corners_avg=12.0))
    return ev


def test_one_opposing_group_blocks_the_flag_bar_and_a_neutral_third_group_does_not():
    mkts = [_mk("Corners - Over/Under", 8.5, 1.9, 1.9)]
    # Recent5 and SeasonTable lt 24 (green); a cold Recent10 (lt 4) votes opposing -> E = 52/3 stays
    # corners-rich, 2 green but 1 opposing -> fails the bar (letter c: max_opposing 0).
    blk = CS.score_corners(_with_long(_hot_ev(mkts), _rows(2, 2), _rows(2, 2)), "shin", None, None)
    c = blk["candidates"][0]
    assert blk["eligible"] is True and blk["expected_total"] == pytest.approx(52 / 3)
    assert c["groups"] == {"Recent5": "green", "Recent10": "opposing", "SeasonTable": "green"}
    assert c["green_groups"] == ["Recent5", "SeasonTable"] and c["opposing_groups"] == ["Recent10"]
    assert c["why_not"] == "c" and c["qualifies"] is False
    # a hot Recent10 makes it 3 green, 0 opposing: qualifies, group_share 1.0
    hot = CS.score_corners(_with_long(_hot_ev(mkts), _rows(12, 12), _rows(12, 12)), "shin", None, None)
    h = hot["candidates"][0]
    assert h["green_groups"] == ["Recent5", "Recent10", "SeasonTable"] and h["group_share"] == 1.0
    # the flag bar (c) is passed; this lopsided p (g 0.49) is then stopped by the separate veto-gap bar (e)
    assert h["opposing_groups"] == [] and h["why_not"] == "e"


def test_stale_long_rows_are_dropped_by_the_age_hygiene_without_touching_the_census_counts():
    ev = _with_long(_ev([]), _rows(6, 4, 10, "10/10/26") + _rows(9, 9, 2, "01/01/26"), _rows(5, 3, 10, "10/10/26"))
    ev["stats"]["recentMatchDetails"] = {"home": [{"venue": "home", "gf": 1, "ga": 0, "date": "10/10/26"}], "away": []}
    ev2, dropped, undated = SF.drop_stale_recent(ev, NOW, 120)
    assert (dropped, undated) == (0, 0)                  # census counts only the Recent5 block
    assert ev2 is not ev and len(ev2["stats"]["recentMatchDetails_long"]["home"]) == 10
    assert len(ev["stats"]["recentMatchDetails_long"]["home"]) == 12            # input never mutated
    # rows 7 months old leave the window: the home side falls under 10 rows -> no group
    old = _with_long(_ev([]), _rows(6, 4, 4, "10/10/26") + _rows(9, 9, 8, "01/01/26"), _rows(5, 3))
    assert "Recent10" not in CS.corner_groups(SF.drop_stale_recent(old, NOW, 120)[0])
    # an event with neither block comes back unchanged (same object)
    plain = _ev([])
    assert SF.drop_stale_recent(plain, NOW, 120) == (plain, 0, 0)


def _recent5_only(mkts):
    ev = _ev(mkts)
    del ev["stats"]["possessionValue"], ev["stats"]["standings"]      # no SeasonTable
    return ev


def test_recent5_plus_recent10_is_not_enough_until_a_season_level_group_exists():
    mkts = [_mk("Corners - Over/Under", 8.5, 1.9, 1.9)]
    alone = CS.score_corners(_recent5_only(mkts), "shin", None, None)
    assert list(alone["groups"]) == ["Recent5"] and alone["eligible"] is False
    assert alone["reason"] == "corner data incomplete"
    # Recent10 (lastx matches 6-15, never Recent5's matches) is the second group:
    # lh = (7+4)/2, la = (6+5)/2 -> E 11. D4 (2026-10-19.3) still refuses it:
    # two recent groups are not a season-level sample.
    two = CS.score_corners(_with_long(_recent5_only(mkts), _rows(7, 5), _rows(6, 4)), "shin", None, None)
    assert list(two["groups"]) == ["Recent5", "Recent10"] and two["groups"]["Recent10"]["lt"] == 11.0
    assert two["expected_total"] == 11.0 and two["eligible"] is False
    assert two["reason"] == "needs a season-level corner group"
    # Adding the season block makes the same fixture eligible.
    three = CS.score_corners(_with_long(_ev(mkts), _rows(7, 5), _rows(6, 4)), "shin", None, None)
    assert "SeasonTable" in three["groups"] and three["eligible"] is True and three["reason"] is None
    # Recent10 + SeasonTable without a usable Recent5 is also two groups.
    no5 = _ev(mkts)
    del no5["stats"]["recentCorners"]
    got = CS.corner_groups(_with_long(no5, _rows(7, 5), _rows(6, 4)))
    assert list(got) == ["Recent10", "SeasonTable"]
