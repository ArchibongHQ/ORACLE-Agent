"""Owner 2026-11-30: Under / BTTS-No reached the slips because the pivot never looked at Draw No Bet (the 0 line;
owner 2026-11-29: DNB is a valid pivot) and SportyBet's Asian handicap market seldom prices the backed side's 0 /
-0.5 lines. A kept Under / BTTS-No must be shown on Board 2 with its reason.

Run: python -m pytest tools/test_pivot_dnb_2026_11_30.py -q -p no:cacheprovider
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_story_board as SB
from tools import hfpts_story_market as M
from tools import render_story_board as R
from tools.test_story_market_2026_11_29 import _ctx

EV = {"eventId": "e1", "home": "Home", "away": "Away", "league": "L", "kickoff_utc": "2026-11-30T15:00:00Z"}
# 30 Nov shape (Sheger Ketema v Gamo Chencha): only the other side's +0.5 in the AH market, both DNBs priced
ROWS = [{"fam": "Asian Handicap", "key": "ah|a|+0.5", "selection": "Away +0.5", "odds": 1.5, "p_stats": 0.6},
        {"fam": "DNB / No Bet", "key": "dnb|h", "selection": "Home Draw No Bet", "odds": 1.63, "p_stats": 0.58},
        {"fam": "DNB / No Bet", "key": "dnb|a", "selection": "Away Draw No Bet", "odds": 2.05, "p_stats": 0.42}]
BTTS_NO = {"fam": "BTTS", "key": "btts|no", "selection": "BTTS - No", "odds": 1.48, "p_stats": 0.62}


def _seen():
    return {"BTTS": dict(BTTS_NO, story="BTTS", story_name="BTTS_NO", story_strength=0.8)}


def test_backed_side_dnb_is_the_zero_line():
    ctx = _ctx(1.45, 1.0)                                       # gd +0.45: the home side is backed
    c = M.central(ctx)
    seen = _seen()
    M.apply_pivot(EV, seen, c, ctx, ROWS)
    assert "BTTS" not in seen
    got = seen["RESULT_HANDICAP"]
    assert got["selection"] == "Home Draw No Bet" and got["story_name"] == "HOME_AH" and got["pivot_from"] == "BTTS - No"


def test_dnb_not_used_when_a_priced_zero_line_exists():
    rows = ROWS + [{"fam": "Asian Handicap", "key": "ah|h|0", "selection": "Home +0", "odds": 1.6, "p_stats": 0.58}]
    assert [r["selection"] for x, r in M._ah_rows_of(rows, "Home") if x == 0] == ["Home +0"]


def test_no_clear_side_keeps_it_with_a_reason_on_board2():
    ctx = _ctx(1.05, 1.0)                                       # gd +0.05: no side the data backs
    c = M.central(ctx)
    seen = _seen()
    M.apply_pivot(EV, seen, c, ctx, ROWS)
    leg = seen["BTTS"]
    assert leg["selection"] == "BTTS - No" and leg["pivot_note"].startswith("Under / BTTS-No kept:")
    leg.update(rationale="r", key_data={}, caveats=[], story_label="Few goals")
    an = {"chosen": leg, "story_legs": [leg]}
    slips = {"STATS_BTTS": [{"eventId": "e1", "key": "btts|no"}]}
    board = SB.build("2026-11-30", "2026-11-30T05:30:00Z", [EV], {"e1": an}, {}, slips, "v")
    assert board["counts"]["pivot_kept"] == 1
    kept = board["pivot_kept"][0]
    assert kept["selection"] == "BTTS - No" and "kept" in kept["pivot_note"] and kept["slips"] == ["STATS_BTTS"]
    page = R.render(board)
    assert "Under / BTTS-No kept" in page and "no clear side" in page
