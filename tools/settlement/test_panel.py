"""[2026-10-11 W7] The results-tally panel: Brier / log-loss, claimed vs realised edge,
per-family hit rates with the n < 20 / n < 50 rules, and the one-line caption.

Run: `python -m pytest tools/settlement/test_panel.py -q`
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from tools.settlement import panel  # noqa: E402


def row(result, p=0.6, fair=0.5, pnl=None, per_family=None, **kw):
    r = {"result": result, "p": p, "fair": fair, "p_ship": p, "q": fair, "pnl": pnl,
         "per_family": per_family or {}}
    r.update(kw)
    return r


# ── hand-computed example ──────────────────────────────────────────────────────
#   p     = 0.8  0.6  0.7  0.4      outcomes y = 1 0 1 0   (W L W L)
#   fair  = 0.7  0.5  0.75 0.5
#   Brier(p)    = (0.2^2 + 0.6^2 + 0.3^2 + 0.4^2) / 4   = 0.65   / 4 = 0.1625
#   Brier(fair) = (0.3^2 + 0.5^2 + 0.25^2 + 0.5^2) / 4  = 0.6525 / 4 = 0.163125
#   logloss(p)    = -(ln .8 + ln .4 + ln .7 + ln .6) / 4 = 2.006936 / 4 = 0.501734
#   logloss(fair) = -(ln .7 + ln .5 + ln .75 + ln .5) / 4 = 2.030651 / 4 = 0.507663
#   claimed  = mean(p - fair)  = (.1 + .1 - .05 - .1) / 4 = 0.0125
#   realised = mean(y - fair)  = (.3 - .5 + .25 - .5) / 4 = -0.1125
HAND = [
    row("W", 0.8, 0.7, pnl=1.0), row("L", 0.6, 0.5, pnl=-1.0),
    row("W", 0.7, 0.75, pnl=0.5), row("L", 0.4, 0.5, pnl=-1.0),
]


def test_brier_and_logloss_match_the_hand_computation():
    pairs = [(0.8, 1), (0.6, 0), (0.7, 1), (0.4, 0)]
    assert panel.brier(pairs) == pytest.approx(0.1625)
    assert panel.brier([(0.7, 1), (0.5, 0), (0.75, 1), (0.5, 0)]) == pytest.approx(0.163125)
    assert panel.log_loss(pairs) == pytest.approx(-(math.log(.8) + math.log(.4) + math.log(.7) + math.log(.6)) / 4)
    assert panel.log_loss(pairs) == pytest.approx(0.501734, abs=1e-6)


def test_calibration_block_on_the_hand_example():
    b = panel.calibration_block(HAND)
    assert b["n"] == 4
    assert b["brier_oracle"] == pytest.approx(0.1625) and b["brier_market"] == pytest.approx(0.163125)
    assert b["logloss_oracle"] == pytest.approx(0.501734, abs=1e-6)
    assert b["logloss_market"] == pytest.approx(0.507663, abs=1e-6)
    assert b["brier_skill"] == pytest.approx(1 - 0.1625 / 0.163125, abs=1e-6)
    assert b["claimed_edge"] == pytest.approx(0.0125) and b["realised_edge"] == pytest.approx(-0.1125)
    assert b["edge_gap"] == pytest.approx(-0.125)
    assert b["roi"] == pytest.approx((1 - 1 + 0.5 - 1) / 4)
    # sample stdev of y - fair = [.3, -.5, .25, -.5]; se = sd / sqrt(4)
    d = [.3, -.5, .25, -.5]
    m = sum(d) / 4
    sd = math.sqrt(sum((x - m) ** 2 for x in d) / 3)
    assert b["realised_edge_se"] == pytest.approx(sd / 2, abs=1e-6)
    assert "too few" in b["verdict"]            # n = 4 < 20: no verdict claimed


def test_verdict_names_the_better_scorer_once_n_is_enough():
    good = [row("W", 0.9, 0.6)] * 15 + [row("L", 0.2, 0.6)] * 5          # ORACLE sharper and right
    bad = [row("W", 0.6, 0.9)] * 15 + [row("L", 0.6, 0.2)] * 5
    assert panel.calibration_block(good)["verdict"] == "ORACLE beat the de-vigged market"
    assert panel.calibration_block(bad)["verdict"] == "market beat ORACLE"


def test_pushes_halves_and_unsettled_are_excluded_from_the_probability_scores():
    rows = HAND + [row("P", pnl=0.0), row("V", pnl=0.5), row("U", pnl=-0.5), row(None)]
    b = panel.calibration_block(rows)
    assert b["n"] == 4 and b["n_excluded_push_or_half"] == 3 and b["n_unsettled"] == 1
    assert b["brier_oracle"] == pytest.approx(0.1625)
    assert b["roi_n"] == 7                                         # every priced settled row


def test_no_settled_rows_is_a_clean_empty_block_not_a_zero():
    b = panel.calibration_block([row(None), row(None)])
    assert b["n"] == 0 and b["brier_oracle"] is None and b["verdict"] == "no settled rows"
    assert "No settled rows" in panel.summary_line(b)


def test_log_loss_survives_p_of_exactly_zero_or_one():
    assert math.isfinite(panel.log_loss([(1.0, 0), (0.0, 1)]))


# ── per-family hit rates ───────────────────────────────────────────────────────

def fam_rows(n_wins, n_losses, family="Season", vote="green"):
    pf = {family: {"p_raw": .6, "p_debiased": .6, "vote": vote}}
    return [row("W", per_family=pf) for _ in range(n_wins)] + [row("L", per_family=pf) for _ in range(n_losses)]


def test_family_hit_rate_is_too_few_below_twenty():
    f = panel.family_block(fam_rows(10, 9))["Season"]            # n = 19
    assert f["green_n"] == 19 and f["green_hit_rate"] is None
    assert f["green_label"] == "too few (n=19)" and f["status"] == "too few" and f["brier"] is None


def test_family_hit_rate_shows_at_twenty_but_never_reweights_below_fifty():
    f = panel.family_block(fam_rows(14, 6))["Season"]            # n = 20
    assert f["green_hit_rate"] == pytest.approx(0.7) and f["green_label"] == "70% (n=20)"
    assert f["status"] == "display only" and f["reweight_eligible"] is False
    f49 = panel.family_block(fam_rows(30, 19))["Season"]
    assert f49["reweight_eligible"] is False
    f50 = panel.family_block(fam_rows(30, 20))["Season"]
    assert f50["reweight_eligible"] is True and f50["status"] == "enough to review"


def test_family_votes_are_counted_separately_and_other_families_are_untouched():
    rows = fam_rows(25, 0, "Table", "opposing") + fam_rows(0, 25, "Table", "green")
    t = panel.family_block(rows)["Table"]
    assert t["green_n"] == 25 and t["green_hit_rate"] == 0.0
    assert t["opposing_n"] == 25 and t["opposing_hit_rate"] == 1.0
    assert panel.family_block(rows)["H2H"]["n"] == 0


def test_family_block_covers_the_six_source_families_even_when_empty():
    assert list(panel.family_block([])) == ["Season", "Recent5", "xG(real)", "H2H", "Table", "Context"]


def test_nothing_in_the_panel_module_mutates_its_input():
    rows = fam_rows(30, 20)
    snapshot = [dict(r) for r in rows]
    panel.build_panel(rows, rows[:5])
    assert rows == snapshot


# ── caption ────────────────────────────────────────────────────────────────────

def test_caption_matches_the_requested_shape():
    board = [row("W")] * 18 + [row("L")] * 6 + [row("P")]
    slips = [
        {"kind": "BANKERS", "label": "Bankers", "verdict": "won"},
        {"kind": "ACCA39", "label": "39-acca", "verdict": "lost", "n_lost": 3},
    ]
    assert panel.caption_line(board, slips) == (
        "Yesterday: 18W-6L-1V on singles; Bankers won; 39-acca lost (3 legs)"
    )


def test_caption_mentions_halves_unsettled_and_singular_leg():
    board = [row("W"), row("V"), row("U"), row(None)]
    c = panel.caption_line(board, [{"kind": "GOALS", "label": "Goals", "verdict": "lost", "n_lost": 1},
                                   {"kind": "FULL", "label": "Full", "verdict": "unsettled", "n_unsettled": 2}])
    assert "1W-0L-0V (+1 half-win, 1 half-loss, 1 unsettled) on singles" in c
    assert "Goals lost (1 leg)" in c and "Full unsettled (2 legs open)" in c


# ── §17.4: hit rate and realised edge by number of green groups ────────────────
#   3 groups: 30 rows, 21 wins, fair 0.6  -> hit 0.70, realised edge 0.70 - 0.60 = +0.10
#   0 groups: 19 rows, 5 wins             -> "too few" (n < 20)
#   groups given 4, 5 and 7 all land in the "4+" bucket
def _gg(n, wins, groups, fair=0.6, **kw):
    return [dict({"result": "W" if i < wins else "L", "fair": fair, "n_green_groups": groups}, **kw) for i in range(n)]


def test_green_group_table_hit_rate_and_realised_edge():
    rows = _gg(30, 21, 3) + _gg(19, 5, 0)
    t = panel.green_group_table(rows)
    assert [r["label"] for r in t] == ["0", "1", "2", "3", "4+"]
    assert [r["groups"] for r in t] == [0, 1, 2, 3, 4]
    three = t[3]
    assert three["n"] == 30 and three["wins"] == 21
    assert three["hit_rate"] == pytest.approx(0.7) and three["realised_edge"] == pytest.approx(0.10)
    assert three["hit_label"] == "70% (n=30)"
    zero = t[0]
    assert zero["n"] == 19 and zero["hit_rate"] is None and zero["realised_edge"] is None
    assert zero["hit_label"] == "too few (n=19)"
    assert t[1]["n"] == 0 and t[1]["hit_rate"] is None


def test_green_group_table_top_bucket_and_n_equals_twenty_boundary():
    rows = _gg(8, 6, 4) + _gg(7, 4, 5) + _gg(5, 2, 7)
    t = panel.green_group_table(rows)
    assert t[4]["n"] == 20 and t[4]["wins"] == 12 and t[4]["hit_rate"] == pytest.approx(0.6)
    assert panel.green_group_table(_gg(19, 10, 2))[2]["hit_rate"] is None
    assert panel.green_group_table(_gg(20, 10, 2))[2]["hit_rate"] == pytest.approx(0.5)


def test_green_group_table_reads_every_row_shape_and_skips_unusable_rows():
    # learning rows: outcome 1/0 and a `groups` vote map; ledger rows: result W/L and `green_groups` list
    learning = [{"outcome": 1, "fair": 0.5, "groups": {"a": "green", "b": "green", "c": "neutral"}}] * 20
    ledger = [{"result": "L", "fair": 0.5, "green_groups": ["x"]}] * 20
    families = [{"result": "W", "green": ["Season", "H2H", "Table"]}] * 20  # reference profile: family list
    junk = [
        {"result": "P", "n_green_groups": 2, "fair": 0.5},       # push: not decisive
        {"outcome": "push", "n_green_groups": 2},                # push
        {"outcome": True, "n_green_groups": 2},                  # bool is not an outcome
        {"result": "W"},                                         # cannot say how many groups were green
        {"result": None, "n_green_groups": 2},                   # unsettled
    ]
    t = panel.green_group_table(learning + ledger + families + junk)
    assert t[2]["n"] == 20 and t[2]["hit_rate"] == 1.0 and t[2]["realised_edge"] == pytest.approx(0.5)
    assert t[1]["n"] == 20 and t[1]["hit_rate"] == 0.0 and t[1]["realised_edge"] == pytest.approx(-0.5)
    assert t[3]["n"] == 20 and t[3]["hit_rate"] == 1.0
    assert t[3]["realised_edge"] is None  # no `fair` on these rows: no edge, never zero
    assert sum(r["n"] for r in t) == 60
    assert all(r["n"] == 0 for r in panel.green_group_table([]))


def test_build_panel_carries_by_green_groups():
    p = panel.build_panel(_gg(25, 15, 2))
    assert p["by_green_groups"][2]["n"] == 25 and p["by_green_groups"][2]["hit_rate"] == pytest.approx(0.6)
    assert len(p["by_green_groups"]) == 5
    assert all(r["n"] == 0 for r in panel.build_panel([])["by_green_groups"])
