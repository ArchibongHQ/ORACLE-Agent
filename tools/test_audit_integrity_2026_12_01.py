"""Audit-integrity fixes (2026-12-01): price check, counts, duplicate slips, H2H display, unverified flag."""
from tools import hfpts_story_board as SB
from tools import render_story_board as R
from tools.test_story_board_2026_11_29 import _data


def _board(**kw):
    return SB.build("2026-11-29", "2026-11-29T11:00:00Z", *_data(), "m1", **kw)


def test_i1_entry_has_raw_break_even_and_expected_return():
    e = next(x for x in _board()["families"][0]["fixtures"] if x["eventId"] == "e1")
    assert e["p_raw"] == 0.625                      # 1 / 1.6, margin included
    assert e["ev_pct"] == -4.0                      # 0.6 * 1.6 - 1
    assert e["p_price"] == 0.55 and e["gap_pts"] == 5.0


def test_i1_refund_market_return_counts_the_refund():
    ev, an, status, slips = _data()
    an["e0"]["chosen"].update(p_stats=0.6, p_stats_win=0.48, p_stats_push=0.2, odds=1.5)
    b = SB.build("2026-11-29", "2026-11-29T11:00:00Z", ev, an, status, slips, "m1")
    e = next(x for x in b["families"][0]["fixtures"] if x["eventId"] == "e0")
    assert e["ev_pct"] == -8.0                      # 1.5 * 0.48 + 0.2 - 1, not 0.6 * 1.5 - 1


def test_i1_card_prints_all_three_numbers_and_the_return():
    page = R.render(_board())
    assert "break-even at this price 62%" in page
    assert "margin removed 55%" in page and "our chance 60%" in page
    assert "expected return per 1 staked -4.0%" in page and "Edge vs the margin-free price (+5.0 pts)" in page


def test_i3_both_halves_glossary_says_one_half_with_two_goals():
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[1] / "packages" / "runtime" / "scripts"
           / "render_directive.py").read_text(encoding="utf-8")
    assert "each half has 1 goal" not in src
    assert src.count("wins when at least 1 half has 2 or more goals") == 2
