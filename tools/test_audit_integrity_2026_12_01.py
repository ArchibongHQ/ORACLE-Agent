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


# ---- I4 counts reconciliation
def test_i4_reconcile_passes_a_consistent_board_and_names_each_mismatch():
    assert SB.reconcile(10, 6, 4, {"Goals": 4, "Halves": 2}, {"STATS_BEST": 5}, {"STATS_BEST": 5}) == []
    bad = SB.reconcile(10, 6, 3, {"Goals": 4, "Halves": 1}, {"STATS_BEST": 41}, {"STATS_BEST": 40})
    assert len(bad) == 3 and "analysed 10" in bad[0] and "story mix" in bad[1] and "STATS_BEST has 41" in bad[2]


def test_i4_a_clean_board_has_no_warnings_and_a_broken_one_warns_loudly_without_raising():
    assert _board()["count_warnings"] == []
    b = _board()
    b["count_warnings"] = SB.reconcile(5, 3, 3)
    page = R.render(b)
    assert "COUNT MISMATCH" in page and "analysed 5 is not selected 3 + no bet 3" in page


# ---- I7 unverified flag
def test_i7_board_is_unverified_unless_the_analyst_ran():
    assert _board()["unverified"] is True and _board(analyst_status="on")["unverified"] is False
    assert "UNVERIFIED: the second engine did not check this board" in R.render(_board())
    assert "UNVERIFIED" not in R.render(_board(analyst_status="on"))


# ---- I5 duplicate slips and odds-target labels
def _pool(n, odds):
    return [{"eventId": f"e{i}", "key": f"k{i}", "odds": odds, "p_stats": 0.5, "p_stats_win": 0.5} for i in range(n)]


def test_i5_target_slip_with_the_same_legs_as_top20_is_not_issued_twice():
    from tools import hfpts_slips_stats as SS
    out, why = SS.build_target_odds(_pool(19, 1.4), "STATS_ODDS1000")   # 1.4 ** 19 is about 595: pool ran out
    assert out == [] and "same 19 legs as STATS_TOP20" in why
    assert len(SS.build_target_odds(_pool(40, 1.4), "STATS_ODDS1000")[0]) > 20


def test_i5_odds_target_label_names_the_reached_total_outside_the_band():
    import pathlib
    import sys
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "packages" / "runtime" / "scripts"))
    import render_directive as rd
    lab, note = rd.odds_target_label("STATS_ODDS1000", [{"odds": 835.0}])
    assert lab == "835 odds" and "Planned total 1,000" in note
    lab, note = rd.odds_target_label("STATS_ODDS1000", [{"odds": 1050.0}])
    assert lab == "1,000 odds (total 1,050)" and note == ""
    assert rd.odds_target_label("STATS_ODDS100", [{"odds": 95.0}])[0] == "100 odds (total 95)"


# ---- I6 head-to-head display
def test_i6_head_to_head_under_four_meetings_says_not_used():
    from tools import hfpts_story_market as M
    assert M.h2h_count_text(1) == "one meeting only, not used in the estimate"
    assert M.h2h_count_text(3) == "3 meetings only, not used in the estimate"
    assert M.h2h_count_text(4) == "4 meetings" and M.h2h_count_text(8) == "8 meetings"


# ---- 2026-12-01: a story no slip took is a NO BET, so the board and the picks page count the same
def test_a_chosen_leg_that_no_slip_took_counts_as_no_selection_with_a_reason():
    ev, an, status, slips = _data()
    slips = {k: [l for l in v if l["eventId"] != "e0"] for k, v in slips.items()}      # e0 loses its only slip
    status["e0"] = ("NO_BET", None, "priced legs exist but none entered a slip")
    b = SB.build("2026-11-29", "2026-11-29T11:00:00Z", ev, an, status, slips, "m1")
    assert b["counts"]["selected"] == 2 and b["counts"]["no_selection"] == 3
    row = [n for n in b["no_selection"] if n["eventId"] == "e0"][0]
    assert row["reason"].startswith("a story was found but no slip took it") and row["group"] == "A story was found, no slip took it"


def test_refund_market_card_states_win_and_stake_back_separately():
    f = {"home": "H", "away": "A", "odds": 1.4, "p_model": 0.67, "p_price": 0.68, "p_raw": 0.714, "ev_pct": -6.0,
         "p_win": 0.47, "p_refund": 0.24, "market": "Draw No Bet", "selection": "H", "rank_overall": 1, "slips": []}
    page = R._card(f, 1)
    assert "stake back 24%" in page and "win 47%" in page


def test_reconcile_counts_the_nonsenior_picks_so_a_clean_board_does_not_warn():
    assert SB.reconcile(191, 90, 57, nonsenior=44) == []
    assert SB.reconcile(191, 90, 57) == ["analysed 191 is not selected 90 + no bet 57"]


def test_football_data_features_imports_when_run_from_the_tools_folder():
    import pathlib
    import subprocess
    import sys
    tools = pathlib.Path(__file__).resolve().parent
    r = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, '.'); import football_data_features"],
                       cwd=tools, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-300:]
