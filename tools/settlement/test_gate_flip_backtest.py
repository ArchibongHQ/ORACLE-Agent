"""§23.14a (2026-10-18) — the automatic EV-gate flip: criterion, split, hysteresis,
reproducible stamped numbers, fit_state stamping, and the staged real file."""
from __future__ import annotations

import json
import math
import random
from pathlib import Path

import pytest

from tools.oracle_engine import directive_select as D
from tools.oracle_engine import ev_gate_flip as EF
from tools.settlement import fit_method_state as F
from tools.settlement import gate_flip_backtest as G
from tools.settlement import grading, learning
from tools.settlement import selection_backtest as SB

ROOT = Path(__file__).resolve().parents[2]
P = json.loads((ROOT / "contract" / "method_params.json").read_text(encoding="utf-8"))
AUTO = P["benter"]["ev_gate_flip_auto"]
MIN_N = P["benter"]["outcomes_min_n"]
# Synthetic files are small: lower the fit threshold (the block is only written at n >= it).
PS = json.loads(json.dumps(P))
PS["benter"]["outcomes_min_n"] = 50
STAGED = Path(r"C:\Users\HP PC\Documents\ORACLE\wt-1016\.tmp\learning_staging\outcomes.jsonl")

GOOD = {"n": 5000, "n_eval": 1500, "n_p_vote_picks": 100, "logloss_gain": 0.004,
        "pass_fraction": 0.5, "roi_delta": 0.0}


def _th(prev=False):
    return EF.thresholds(AUTO, MIN_N, prev)


# ── criterion ────────────────────────────────────────────────────────────────
def test_criterion_approves_when_every_bar_clears():
    ok, why = EF.criterion(GOOD, _th())
    assert ok and len(why) == 6 and all(r.startswith("PASS: ") for r in why)


@pytest.mark.parametrize("key,bad,idx", [
    ("n", MIN_N - 1, 0),
    ("n_eval", AUTO["min_eval_rows"] - 1, 1),
    ("n_p_vote_picks", AUTO["min_eval_picks"] - 1, 2),
    ("logloss_gain", AUTO["min_logloss_gain"] - 1e-4, 3),
    ("pass_fraction", AUTO["min_pass_fraction"] - 0.01, 4),
    ("roi_delta", AUTO["min_roi_delta"] - 0.001, 5),
    ("pass_fraction", None, 4),       # no p_vote-gated picks
    ("roi_delta", None, 5),           # no c-gated picks
])
def test_criterion_each_failing_reason(key, bad, idx):
    ok, why = EF.criterion(dict(GOOD, **{key: bad}), _th())
    assert not ok
    assert why[idx].startswith("FAIL: ")
    assert sum(r.startswith("FAIL: ") for r in why) == 1


def test_hysteresis_stricter_to_switch_on_than_to_stay_on():
    h = AUTO["hysteresis"]
    on, stay = _th(False), _th(True)
    assert stay["min_logloss_gain"] == pytest.approx(AUTO["min_logloss_gain"] - h["logloss_gain"])
    assert stay["min_pass_fraction"] == pytest.approx(AUTO["min_pass_fraction"] - h["pass_fraction"])
    assert stay["min_roi_delta"] == pytest.approx(AUTO["min_roi_delta"] - h["roi_delta"])
    assert stay["min_n"] == on["min_n"] and stay["min_eval_rows"] == on["min_eval_rows"]
    # Between the two bars: OFF stays OFF, ON stays ON.
    mid = dict(GOOD, logloss_gain=0.001, pass_fraction=0.30, roi_delta=-0.03)
    assert not EF.criterion(mid, on)[0]
    assert EF.criterion(mid, stay)[0]
    # Below the stay-on bars it switches back off.
    assert not EF.criterion(dict(mid, pass_fraction=0.20), stay)[0]


def test_n_too_small_fails_even_with_perfect_numbers():
    ok, why = EF.criterion(dict(GOOD, n=10), _th())
    assert not ok and "need >= 1500" in why[0]


# ── synthetic outcomes ───────────────────────────────────────────────────────
def _rows(n_fix=60, seed=7):
    rnd = random.Random(seed)
    rows = []
    for i in range(n_fix):
        ko = f"2026-10-{11 + i // 20:02d}T{10 + (i % 20) // 2:02d}:{(i % 2) * 30:02d}:00Z"
        for j in range(4):
            fair = 0.45 + 0.1 * rnd.random()
            p = min(0.9, fair + 0.04 + 0.08 * rnd.random())
            odds = round(1.0 / (fair * 0.96), 3)
            y = 1 if rnd.random() < (0.5 * p + 0.5 * fair) else 0
            rows.append({"date": ko[:10], "eventId": f"e{i}", "kickoff_utc": ko, "type_key": f"T{j}",
                         "market_id": "ou_o25", "cls": "G", "p": p, "fair": fair, "odds": odds,
                         "push": 0.0, "outcome": y, "selectable": True, "restricted": False,
                         "groups": {"SeasonTable": "green", "Recent5": "green", "xG": "green"}})
    rows.append(dict(rows[0], eventId="r", restricted=True))          # never used
    rows.append(dict(rows[1], eventId="u", outcome=None))              # ungraded: never used
    rows.append(dict(rows[2], eventId="pu", outcome="push",
                     kickoff_utc="2026-10-30T10:00:00Z"))              # settled, no score
    return rows


def test_split_is_chronological_and_never_splits_a_kickoff():
    use = G.usable(_rows())
    fit, ev = G.split(use, 0.3)
    assert fit and ev and len(fit) + len(ev) == len(use)
    assert max(r["kickoff_utc"] for r in fit) < min(r["kickoff_utc"] for r in ev)
    assert {r["eventId"] for r in fit}.isdisjoint({r["eventId"] for r in ev})
    assert all(not r.get("restricted") and r["outcome"] is not None for r in use)
    assert G.split([], 0.3) == ([], [])


def test_stamped_numbers_are_reproducible_from_the_rows():
    rows = _rows()
    blk = G.backtest(rows, PS)
    assert blk is not None and isinstance(blk["approved"], bool)
    # Re-derive every number independently from the rows.
    use = G.usable(rows)
    fit, ev = G.split(use, AUTO["eval_fraction"])
    tfit = F.fit_benter(F.fit_rows(fit), P["recalibration"]["p_clip"], 1)
    assert blk["train_fit"] == tfit
    lo, hi = P["recalibration"]["p_clip"]
    ll = {"p_vote": 0.0, "c": 0.0, "fair": 0.0}
    n_eval = 0
    picks = {"p_vote": 0, "c": 0}
    pnl = {"p_vote": 0.0, "c": 0.0}
    for r in ev:
        c = D.benter_c(min(hi, max(lo, r["p"])), min(hi, max(lo, r["fair"])), tfit["alpha"], tfit["beta"])
        if r["outcome"] in (1, 0):
            n_eval += 1
            for k, q in (("p_vote", r["p"]), ("c", c), ("fair", r["fair"])):
                q = min(hi, max(lo, q))
                ll[k] -= r["outcome"] * math.log(q) + (1 - r["outcome"]) * math.log(1 - q)
        cand = SB.candidate(r)
        cand["ev_gate"] = None
        if not SB.eligible(cand):
            continue
        word = {1: "win", 0: "loss", "push": "push"}[r["outcome"]]
        for k, q in (("p_vote", r["p"]), ("c", c)):
            if q * r["odds"] - 1 >= P["gates"]["ev_min"]:
                picks[k] += 1
                pnl[k] += grading.pnl_units(word, r["odds"])
    assert blk["n"] == len(F.fit_rows(use)) and blk["n_eval"] == n_eval
    for k in ll:
        assert blk["logloss"][k] == pytest.approx(ll[k] / n_eval, abs=1e-6)
    assert blk["logloss_gain"] == pytest.approx((ll["p_vote"] - ll["c"]) / n_eval, abs=2e-6)
    assert blk["picks"]["p_vote"] == picks["p_vote"] and blk["picks"]["c"] == picks["c"]
    if picks["p_vote"]:
        assert blk["picks"]["pass_fraction"] == pytest.approx(picks["c"] / picks["p_vote"], abs=1e-6)
        assert blk["roi"]["p_vote"] == pytest.approx(pnl["p_vote"] / picks["p_vote"], abs=1e-6)
    # approved follows from the stamped (rounded) numbers and thresholds.
    assert blk["thresholds"] == EF.thresholds(AUTO, 50, False)
    assert EF.criterion(EF.block_numbers(blk), blk["thresholds"]) == (blk["approved"], blk["reasons"])
    # Deterministic: the same rows give the same block, shuffled or not.
    shuffled = list(rows)
    random.Random(1).shuffle(shuffled)
    assert G.backtest(shuffled, PS) == blk
    assert blk["data"]["rows_sha256_16"] == G.backtest(rows, PS)["data"]["rows_sha256_16"]


def test_no_usable_rows_or_too_few_means_no_block():
    assert G.backtest([], PS) is None
    assert G.backtest([{"outcome": "push", "p": 0.5, "fair": 0.5}], PS) is None
    assert G.backtest(_rows(), P) is None             # 240 rows < 1500: the fit is not live


def test_fit_state_stamps_the_block_and_hysteresis_reads_the_previous_state():
    rows = _rows()
    st = F.fit_state(rows, PS, fitted_at="2026-10-18T00:00:00Z")
    assert st["ev_gate_flip"] == G.backtest(rows, PS, False)
    assert st["ev_gate_flip"]["thresholds"]["stay_on"] is False
    prev = {"ev_gate_flip": {"approved": True}}
    st2 = F.fit_state(rows, PS, fitted_at="2026-10-18T00:00:00Z", prev_state=prev)
    assert st2["ev_gate_flip"]["thresholds"] == EF.thresholds(AUTO, 50, True)
    assert F._prev_flip_approved({"ev_gate_flip": {"approved": "yes"}}) is False
    assert F._prev_flip_approved(None) is False


def test_summary_line_names_the_failing_bars():
    line = G.summary_line({"approved": False, "reasons": ["PASS: a", "FAIL: b"]})
    assert "approved=false" in line and "b" in line and "PASS" not in line
    assert "no settled rows" in G.summary_line(None)


# ── the staged real outcomes (read-only; skipped when absent) ────────────────
@pytest.mark.skipif(not STAGED.exists(), reason="staged WS2d outcomes not on this machine")
def test_staged_real_outcomes_produce_a_block(capsys):
    rows = learning.load_outcomes(STAGED)
    blk = G.backtest(rows, P)
    with capsys.disabled():
        print("\n[staged ev_gate_flip] " + json.dumps({k: blk[k] for k in (
            "approved", "n", "n_eval", "logloss", "brier", "logloss_gain", "picks", "roi", "reasons")}))
    assert isinstance(blk["approved"], bool)
    assert blk["n"] >= MIN_N and blk["n_eval"] > 0
    assert EF.criterion(EF.block_numbers(blk), blk["thresholds"]) == (blk["approved"], blk["reasons"])
