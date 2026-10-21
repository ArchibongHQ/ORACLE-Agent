"""§23.13 (PR D WS9-F) — the market promotion report.

Covers the three §23.13 gates (settled n >= min_n, the model's log-loss below the market's
de-vigged fair, ROI >= min_roi) on a canned row list, the hand-checked ROI / CLV / Brier /
log-loss maths, the graceful absence of closing prices, and the reported contract status.

Run: `python -m pytest tools/settlement/test_promotion_report.py -q`
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from tools.settlement import promotion_report as pr  # noqa: E402


def row(type_key="ou_o25", p=0.6, fair=0.5, outcome=1, odds=2.0, closing=None, **kw):
    """One learning-loop row (`learning.py` schema subset the report reads)."""
    r = {
        "date": "2026-10-17",
        "eventId": "ev1",
        "type_key": type_key,
        "market_type": "over2.5",
        "p": p,
        "fair": fair,
        "fair_prop": fair,
        "c": None,
        "odds": odds,
        "closing_odds": closing,
        "clv": None,
        "outcome": outcome,
    }
    r.update(kw)
    return r


CONTRACT = {
    "markets": {
        "_doc": "not a market",
        "ou_o25": {"status": "shadow", "slip_eligible": ["TOP39"]},
        "cards_ou": {"status": "shadow", "slip_eligible": ["SPECIALS"]},
        "ou_u15": {"status": "live", "slip_eligible": ["DEFENCE"]},
        "odd_even": {"status": "excluded", "excluded_reason": "Odd/Even: no predictive signal."},
    },
    "markets_promotion": {"min_n": 4, "require_logloss_beats_market": True, "min_roi": 0.0},
}


def params(min_n=4, require=True, min_roi=0.0) -> dict:
    return {
        "markets": CONTRACT["markets"],
        "markets_promotion": {"min_n": min_n, "require_logloss_beats_market": require,
                              "min_roi": min_roi},
    }


def block(rep: dict, market: str) -> dict:
    return next(b for b in rep["blocks"] if b["market"] == market)


# ── gate 1: settled n ────────────────────────────────────────────────────────

def test_a_market_below_min_n_does_not_qualify():
    rows = [row("cards_ou", odds=3.0), row("cards_ou", odds=3.0)]          # n = 2 < 4
    b = block(pr.build_report(rows, params()), "cards_ou")
    assert b["n"] == 2 and b["qualifies"] is False
    assert b["reasons"] == ["settled n=2 < min_n=4"]
    assert b["verdict"] == "does not qualify: settled n=2 < min_n=4"


def test_min_n_counts_every_settled_row_not_just_decisive_ones():
    """A push / half result is settled (it counts for `n`) but not decisive (no score)."""
    rows = [row("cards_ou", odds=2.0, outcome=1)] * 2 + [
        row("cards_ou", odds=1.9, outcome="push"), row("cards_ou", odds=1.9, outcome="half_loss"),
        row("cards_ou", outcome=None),                                     # ungraded: not settled
    ]
    b = block(pr.build_report(rows, params()), "cards_ou")
    assert b["n"] == 4 and b["n_decisive"] == 2 and b["n_unsettled"] == 1
    assert b["qualifies"] is True                                          # 4 >= min_n, +ROI


# ── gate 2 + 3: log-loss and ROI ─────────────────────────────────────────────

def test_a_market_beating_the_markets_logloss_with_positive_roi_qualifies():
    # p = 0.6 every row, fair = 0.5, all four won at 2.00: log-loss 0.511 < 0.693, ROI +100%.
    rows = [row("cards_ou", p=0.6, fair=0.5, odds=2.0, outcome=1) for _ in range(4)]
    b = block(pr.build_report(rows, params()), "cards_ou")
    assert b["logloss_model"] == pytest.approx(-math.log(0.6), abs=1e-6)
    assert b["logloss_market"] == pytest.approx(math.log(2.0), abs=1e-6)
    assert b["logloss_margin"] > 0 and b["roi"] == pytest.approx(1.0)
    assert b["qualifies"] is True and b["reasons"] == []
    assert b["verdict"] == "qualifies - flip markets.cards_ou.status to live in a PR"


def test_a_market_that_does_not_beat_the_markets_logloss_does_not_qualify():
    # p = 0.4 (the market's fair 0.5 is better calibrated) but the ROI is still positive.
    rows = [row("cards_ou", p=0.4, fair=0.5, odds=2.0, outcome=1) for _ in range(4)]
    b = block(pr.build_report(rows, params()), "cards_ou")
    assert b["logloss_model"] == pytest.approx(-math.log(0.4), abs=1e-6)
    assert b["logloss_model"] > b["logloss_market"]
    assert b["roi"] > 0
    assert b["qualifies"] is False
    assert b["reasons"] == ["model log-loss 0.9163 not below the market's 0.6931"]
    assert b["verdict"].startswith("does not qualify: model log-loss")


def test_a_market_with_negative_roi_does_not_qualify_even_when_sharper_than_the_market():
    # 3 wins at 1.30 (+0.3 each) and 1 loss (-1) = -0.1 units; the model (p .8) is still the
    # sharper side of the de-vigged 0.50.
    rows = ([row("cards_ou", p=0.8, fair=0.5, odds=1.3, outcome=1)] * 3
            + [row("cards_ou", p=0.8, fair=0.5, odds=1.3, outcome=0)])
    b = block(pr.build_report(rows, params()), "cards_ou")
    assert b["roi"] == pytest.approx(-0.025)
    assert b["logloss_margin"] > 0
    assert b["qualifies"] is False
    assert b["reasons"] == ["ROI -2.50% < min_roi +0.00%"]


def test_a_live_market_is_reported_as_live_and_an_excluded_one_never_qualifies():
    good = [row("ou_u15", p=0.6, fair=0.5, odds=2.0, outcome=1) for _ in range(4)]
    rep = pr.build_report(good, params())
    live = block(rep, "ou_u15")
    assert live["status"] == "live" and live["qualifies"] is True
    assert live["verdict"] == "qualifies (already live)"

    # odd_even would pass every numeric gate, but the contract excludes it.
    excl_rows = [row("odd_even", p=0.6, fair=0.5, odds=2.0, outcome=1) for _ in range(4)]
    excluded = block(pr.build_report(excl_rows, params()), "odd_even")
    assert excluded["status"] == "excluded" and excluded["qualifies"] is False
    assert excluded["verdict"] == "excluded: Odd/Even: no predictive signal."
    assert excluded["n"] == 4 and excluded["roi"] == pytest.approx(1.0)


def test_min_roi_and_the_logloss_check_are_contract_driven():
    # A losing market passes when the bar is lowered; a worse-than-market model passes when
    # require_logloss_beats_market is false - the report never hard-codes the sibling gate.
    losing = ([row("cards_ou", p=0.8, fair=0.5, odds=1.3, outcome=1)] * 3
              + [row("cards_ou", p=0.8, fair=0.5, odds=1.3, outcome=0)])
    assert block(pr.build_report(losing, params()), "cards_ou")["qualifies"] is False   # ROI -2.5%
    assert block(pr.build_report(losing, params(min_roi=-0.5)), "cards_ou")["qualifies"] is True
    worse = [row("cards_ou", p=0.2, fair=0.5, odds=3.0, outcome=1) for _ in range(4)]
    assert block(pr.build_report(worse, params()), "cards_ou")["qualifies"] is False
    assert block(pr.build_report(worse, params(require=False)), "cards_ou")["qualifies"] is True
    assert pr.promotion_cfg({"markets_promotion": {"min_n": "9"}})["min_n"] == 9
    # A missing block falls back to the documented defaults, never to "no gate".
    assert pr.promotion_cfg({}) == pr.DEFAULT_PROMOTION


def test_a_market_with_no_decisive_rows_cannot_claim_to_have_beaten_the_market():
    rows = [row("cards_ou", outcome="push"), row("cards_ou", outcome="half_loss")]
    b = block(pr.build_report(rows, params()), "cards_ou")
    assert b["n"] == 2 and b["n_scored"] == 0 and b["logloss_model"] is None
    assert b["roi"] == pytest.approx(-0.25)                                # 0.0 and -0.5, one priced row each
    assert b["reasons"] == ["settled n=2 < min_n=4",
                            "no decisive rows to score the model's log-loss",
                            "ROI -25.00% < min_roi +0.00%"]
    assert b["qualifies"] is False


def test_no_priced_rows_fails_the_roi_gate_instead_of_scoring_a_zero():
    rows = [row("cards_ou", p=0.6, fair=0.5, odds=None, outcome=1) for _ in range(4)]
    b = block(pr.build_report(rows, params()), "cards_ou")
    assert b["roi"] is None and b["roi_n"] == 0 and b["reasons"] == ["no priced rows for ROI"]
    assert b["qualifies"] is False


# ── the maths, hand-checked on a tiny canned list ────────────────────────────

#   cards_ou, 5 settled rows:
#     #1  odds 2.00  close 2.20  outcome win       p .8  fair .5   pnl +1.00    clv -0.090909
#     #2  odds 3.00  close 2.50  outcome loss      p .4  fair .5   pnl -1.00    clv +0.200000
#     #3  odds 1.50  no close    outcome half_win  p .7  fair .6   pnl +0.25    (half of odds-1)
#     #4  odds 2.00  no close    outcome push      p .5  fair .5   pnl  0.00
#     #5  no price   no close    outcome win       p .6  fair .5   pnl  n/a
#   n = 5 (all settled), decisive = 3 (#1 #2 #5), hit = 2/3
#   ROI   = (+1.00 -1.00 +0.25 +0.00) / 4 = 0.0625    (4 priced settled rows)
#   CLV   = (-0.0909090909 + 0.2) / 2 = 0.0545454545  (2 rows with a close), 50% beat it
#   Brier model  = (0.04 + 0.16 + 0.16) / 3 = 0.12    Brier market = 0.25
#   log-loss     = -(ln .8 + ln .6 + ln .6) / 3 = 0.4149335   market = ln 2 = 0.6931472
HAND = [
    row("cards_ou", p=0.8, fair=0.5, odds=2.0, closing=2.2, outcome=1),
    row("cards_ou", p=0.4, fair=0.5, odds=3.0, closing=2.5, outcome=0),
    row("cards_ou", p=0.7, fair=0.6, odds=1.5, outcome="half_win"),
    row("cards_ou", p=0.5, fair=0.5, odds=2.0, outcome="push"),
    row("cards_ou", p=0.6, fair=0.5, odds=None, outcome=1),
]


def test_roi_hit_rate_and_clv_are_the_hand_computed_numbers():
    b = block(pr.build_report(HAND, params()), "cards_ou")
    assert (b["n"], b["n_decisive"], b["wins"], b["losses"]) == (5, 3, 2, 1)
    assert b["pushes"] == 1 and b["half_wins"] == 1 and b["half_losses"] == 0
    assert b["hit_rate"] == pytest.approx(2 / 3)
    assert b["roi"] == pytest.approx(0.0625) and b["roi_n"] == 4
    assert b["profit"] == pytest.approx(0.25)
    assert b["clv"]["n"] == 2 and b["clv"]["rows"] == 5
    assert b["clv"]["mean_clv"] == pytest.approx((2.0 / 2.2 - 1 + 3.0 / 2.5 - 1) / 2, abs=1e-6)
    assert b["clv"]["mean_clv_pct"] == pytest.approx(5.455, abs=1e-3)      # panel rounds to 3dp
    assert b["clv"]["pct_beating_close"] == pytest.approx(50.0)


def test_brier_and_logloss_are_the_hand_computed_numbers():
    b = block(pr.build_report(HAND, params()), "cards_ou")
    assert b["n_scored"] == 3
    assert b["brier_model"] == pytest.approx(0.12)
    assert b["brier_market"] == pytest.approx(0.25)
    assert b["brier_skill"] == pytest.approx(0.52)
    assert b["logloss_model"] == pytest.approx(
        -(math.log(0.8) + math.log(0.6) + math.log(0.6)) / 3, abs=1e-6)
    assert b["logloss_market"] == pytest.approx(math.log(2.0), abs=1e-6)
    assert b["logloss_margin"] == pytest.approx(b["logloss_market"] - b["logloss_model"], abs=1e-5)


def test_the_pnl_convention_is_grading_pnl_units():
    from tools.settlement import grading  # noqa: PLC0415
    for odds, outcome, pnl in [(2.0, 1, 1.0), (2.0, 0, -1.0), (2.0, "half_win", 0.5),
                               (2.0, "half_loss", -0.5), (2.0, "push", 0.0)]:
        assert pr.row_pnl(row(odds=odds, outcome=outcome)) == pytest.approx(pnl)
    assert pr.row_pnl(row(odds=1.0, outcome=1)) is None                    # odds <= 1 is not a price
    assert pr.row_pnl(row(odds=None, outcome=1)) is None
    assert grading.pnl_units("half-win", 2.0) == pytest.approx(0.5)
    # A row that carries its own pnl (a ledger row) is taken as written.
    assert pr.row_pnl(row(odds=2.0, outcome=1, pnl=-3.0)) == pytest.approx(-3.0)


def test_the_model_probability_falls_back_to_c_and_c_is_scored_beside_it():
    rows = [row("cards_ou", p=None, c=0.6, fair=0.5, odds=2.0, outcome=1) for _ in range(4)]
    b = block(pr.build_report(rows, params()), "cards_ou")
    assert b["n_scored"] == 4 and b["logloss_model"] == pytest.approx(-math.log(0.6), abs=1e-6)
    assert b["n_c_scored"] == 4 and b["logloss_c"] == pytest.approx(-math.log(0.6), abs=1e-6)
    assert b["qualifies"] is True
    # p_vote wins over p when a row carries both (the §23.13 spelling of the model probability).
    assert pr.model_prob({"p_vote": 0.7, "p": 0.4, "c": 0.2}) == pytest.approx(0.7)
    assert pr.model_prob({}) is None and pr.fair_prob({"fair_prop": 0.4}) == pytest.approx(0.4)
    assert pr.model_prob({"p": "junk"}) is None and pr.model_prob({"p": True}) is None


def test_missing_closing_prices_degrade_gracefully():
    rows = [row("cards_ou", odds=2.0, outcome=1), row("cards_ou", odds=3.0, outcome=0)]
    b = block(pr.build_report(rows, params()), "cards_ou")
    assert b["clv"] == {"rows": 2, "n": 0, "mean_clv": None, "mean_clv_pct": None,
                        "pct_beating_close": None}
    assert "CLV n/a (no closing prices)" in pr.format_report(pr.build_report(rows, params(), store="x"))


# ── grouping and the report shape ────────────────────────────────────────────

def test_rows_group_by_market_id_then_type_key_and_unkeyed_rows_are_dropped():
    rows = [
        row("ou_o25", outcome=1), row("ou_o25", outcome=0),
        row("cards_ou", outcome=1),
        {"type_key": "cards_ou", "market_id": "special_cards", "outcome": 1, "fair": 0.5, "p": 0.6},
        {"market_type": "over2.5", "outcome": 1},                          # no market key at all
    ]
    rep = pr.build_report(rows, params())
    assert rep["rows"] == 5 and rep["rows_unkeyed"] == 1
    assert {b["market"]: b["n"] for b in rep["blocks"] if b["n"]} == {
        "ou_o25": 2, "cards_ou": 1, "special_cards": 1}
    assert block(rep, "special_cards")["status"] is None                   # not in the contract
    assert pr.market_key({"type_key": "ou_o25"}) == "ou_o25"
    assert pr.market_key({"market_id": "special_cards", "type_key": "cards_ou"}) == "special_cards"
    assert pr.market_key({}) is None


def test_market_id_resolves_to_its_contract_family_prefix():
    # §23.13: a concrete line id joins its contract family so a market's
    # evidence accumulates across lines (cards_ou_o35 -> cards).
    assert pr.contract_market_key("cards_ou_o35") == "cards"
    assert pr.contract_market_key("cards_1h_team_h_o15") == "cards_1h"   # longest prefix wins
    assert pr.contract_market_key("cor_t_o95") == "cor_t_o"
    assert pr.contract_market_key("cor_1h_hcp_m05") == "cor_1h_hcp"
    assert pr.market_key({"market_id": "cards_ou_o35", "type_key": "T"}) == "cards"
    assert pr.market_key({"market_id": "special_cards"}) == "special_cards"   # unknown passes through
    assert pr.market_key({"type_key": "cards_ou"}) == "cards_ou"              # no id -> raw type_key


def test_every_contract_market_is_reported_and_zero_row_markets_are_split_out():
    rep = pr.build_report([row("cards_ou", outcome=1)], params())
    ids = [b["market"] for b in rep["blocks"]]
    assert ids == sorted(ids, key=lambda m: (-block(rep, m)["n"], m))
    assert set(ids) == {"ou_o25", "cards_ou", "ou_u15", "odd_even"}        # `_doc` is not a market
    assert rep["markets"] == 4 and rep["markets_with_rows"] == 1
    assert rep["settled"] == 1 and rep["n_shadow"] == 2 and rep["n_live"] == 1
    text = pr.format_report(rep)
    assert "[promotion] bar: n >= 4 AND model log-loss < the market's de-vigged fair AND ROI >= +0.00%" in text
    assert "no settled rows yet (cannot qualify, n=0 < 4): ou_o25 [shadow], ou_u15 [live]" in text
    assert "excluded: odd_even (Odd/Even: no predictive signal.)" in text
    assert "-> flip markets.cards_ou.status to live" not in text           # n=1 < 4: not yet
    assert "does not qualify: settled n=1 < min_n=4" in text


def test_slip_eligible_is_carried_through_for_the_reader():
    b = block(pr.build_report([], params()), "cards_ou")
    assert b["slip_eligible"] == ["SPECIALS"] and b["status"] == "shadow"
    assert b["n"] == 0 and b["hit_rate"] is None and b["roi"] is None
    assert "no settled rows yet" in pr.format_report(pr.build_report([], params(), date="2026-10-17"))


# ── CLI ──────────────────────────────────────────────────────────────────────

def test_cli_reads_the_store_filters_the_date_and_returns_the_json_report(tmp_path, capsys):
    store = tmp_path / "outcomes.jsonl"
    store.write_text("\n".join(json.dumps(r) for r in [
        row("cards_ou", odds=2.0, outcome=1),
        row("cards_ou", odds=2.0, outcome=1, date="2026-10-16"),
    ]) + "\n", encoding="utf-8")
    pfile = tmp_path / "params.json"
    pfile.write_text(json.dumps(params()), encoding="utf-8")

    assert pr.main(["--store", str(store), "--params", str(pfile), "--date", "2026-10-17",
                    "--json"]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["rows"] == 1 and rep["date"] == "2026-10-17" and rep["store"] == str(store)
    assert block(rep, "cards_ou")["n"] == 1

    assert pr.main(["--store", str(store), "--params", str(pfile)]) == 0
    text = capsys.readouterr().out
    assert "[promotion] all dates" in text and "[promotion] 2 outcome rows, 2 settled" in text
    assert "cards_ou" in text and "hit 100.0% (n=2)" in text

    assert pr.main(["--store", str(store), "--params", str(tmp_path / "missing.json")]) == 1
    assert "cannot read" in capsys.readouterr().err


def test_reliability_blocks_are_gated_by_the_selection_floor():
    rows = [row("ou_o25", odds=2.0, outcome=1) for _ in range(4)]
    rep = pr.build_report(rows, params())
    sel = {**params(), "selection": {"reliability_min_n": 3}}
    blocks = pr.reliability_blocks(rep, sel)
    assert blocks["ou_o25"]["n"] == 4
    assert blocks["ou_o25"]["brier_skill"] is not None
    below = {**params(), "selection": {"reliability_min_n": 5}}
    assert pr.reliability_blocks(rep, below) == {}


def test_write_reliability_preserves_existing_state_and_never_touches_status(tmp_path):
    path = tmp_path / "method_state.json"
    path.write_text(json.dumps({"version": "x", "selection_backtest": {"approved": False}}),
                    encoding="utf-8")
    blocks = {"ou_o25": {"n": 4, "brier_skill": 0.12}}
    assert pr.write_reliability(path, blocks, params()) is True
    doc = json.loads(path.read_text(encoding="utf-8"))
    assert doc["market_reliability"] == blocks
    assert doc["selection_backtest"] == {"approved": False}
    assert pr.write_reliability(path, {}, params()) is False


def test_promotion_hold_blocks_a_market_whose_numbers_qualify():
    """[2026-10-18 audit] `markets.<id>.promotion_hold` (booking points / cards: the
    SportyBet rule text is not confirmed verbatim) keeps the verdict 'does not qualify'."""
    from tools.settlement import promotion_report as PR
    stats = {"n": 500, "logloss_model": 0.5, "logloss_market": 0.6, "roi": 0.05}
    cfg = dict(PR.DEFAULT_PROMOTION)
    free = PR.promotion_verdict("points", stats, {"status": "shadow"}, cfg)
    assert free["qualifies"]
    held = PR.promotion_verdict("points", stats, {"status": "shadow", "promotion_hold": "confirm rule"}, cfg)
    assert not held["qualifies"] and "promotion hold: confirm rule" in held["verdict"]
    states = PR.market_status(PR.json.loads(PR.PARAMS_PATH.read_text(encoding="utf-8")))
    # [2026-10-21] Owner activation moved these from shadow to live; the hold is what
    # this test is about (it survives the status change and still blocks promotion).
    for mid in ("points", "cards", "cards_1h", "cards_1x2"):
        assert states[mid]["status"] == "live" and states[mid]["promotion_hold"], mid
