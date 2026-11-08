"""[2026-11-04 Step 0b] HFPTS legs reach settlement / CLV / closing / panel writers, and the sharp
baseline arithmetic. Offline: everything lives under tmp_path."""
from __future__ import annotations

import json
import math

import pytest

from tools.settlement import learning, panel
from tools.settlement import sharp_baseline as sb
from tools.settlement.test_learning_loop import RESULTS

KO = "2026-10-09T19:00:00Z"


def _sfpt_cand(type_key, market_name, spec, sel, odds, *, p=0.7, p_mkt=0.6, ev=0.02, push=0.0):
    return {
        "type_key": type_key, "market_id": "sfpt_x", "market_name": market_name, "specifier": spec,
        "selection_desc": sel, "book_as": {"market_name": market_name, "specifier": spec,
                                           "selection_desc": sel, "odds": odds},
        "odds": odds, "fair": p_mkt, "p": p, "push": push, "ev": ev,
        "contract_market_type": "sfpt_result_goals_combos", "per_family": {}, "applicable": [],
        "sfpt": {"p_mkt": p_mkt, "p_stats": p, "p_comb": p, "p_win": p, "push": push, "ev": ev,
                 "fair_odds": None},
    }


def _method(cands):
    rec = {"eventId": "sr:match:1", "home": "Alpha FC", "away": "Beta FC", "league": "L",
           "kickoff_utc": KO, "candidates": cands}
    return {"METHOD_VERSION": "2026-10-29.hfpts1", "records": [rec],
            "slips": {"TOP39": cands, "TOP39_CORE": cands[:1]}}


# ── Task 1: HFPTS legs reach the writers ─────────────────────────────────────

def test_hfpts_sfpt_leg_is_graded_closed_and_panelled():
    win = _sfpt_cand("Home Team Or GG/NG Yes", "Home Team Or GG/NG", "", "Yes", 1.30)   # 2-0 home win
    lose = _sfpt_cand("Home Team Or GG/NG No", "Home Team Or GG/NG", "", "No", 3.10)
    closing = [{"eventId": "sr:match:1", "type_key": win["type_key"], "odds_closing": 1.26,
                "seen_at": "2026-10-09T18:40:00Z", "kickoff_utc": KO}]
    rows, summ = learning.build_rows(_method([win, lose]), "2026-10-09", recorded=RESULTS,
                                     closing_rows=closing)
    by = {r["type_key"]: r for r in rows}
    # settlement writer: graded from book_as, not dropped as "no grading rule"
    assert by[win["type_key"]]["market_type"] == "sfpt_result_goals_combos"
    assert by[win["type_key"]]["outcome"] == 1 and by[lose["type_key"]]["outcome"] == 0
    assert by[win["type_key"]]["unsettleable_reason"] is None
    # closing-odds + CLV writers: keyed by (eventId, type_key), so the sfpt leg is matched
    assert by[win["type_key"]]["closing_odds"] == 1.26
    assert by[win["type_key"]]["clv"] == pytest.approx(1.30 / 1.26 - 1, abs=1e-6)
    assert by[lose["type_key"]]["closing_odds"] is None and by[lose["type_key"]]["clv"] is None
    # panel writer: rows carry W/L and CLV, so the Brier / CLV blocks count them
    assert {r["result"] for r in learning.panel_rows(rows)} == {"W", "L"}
    assert panel.clv_block(rows)["n"] == 1
    assert summ["graded"] == 2


def test_unreadable_book_as_stays_ungraded_with_the_reason():
    bad = _sfpt_cand("Mystery X", "Totally Unknown Market", "", "Yes", 2.0)
    rows, _ = learning.build_rows(_method([bad]), "2026-10-09", recorded=RESULTS)
    assert rows[0]["outcome"] is None and "no book_as rule" in rows[0]["unsettleable_reason"]


# ── Tasks 2/3: the baseline ──────────────────────────────────────────────────

def test_fair_odds_recomputes_with_push():
    assert sb.fair_odds_of({"fair_odds": 1.5}) == 1.5
    assert sb.fair_odds_of({"p_win": 0.5, "push": 0.2}) == pytest.approx(1.6)
    assert sb.fair_odds_of({"p_comb": 0.5}) == pytest.approx(2.0)
    assert sb.fair_odds_of({}) is None


def test_ev_buckets_edges():
    f = sb.ev_bucket
    assert f(-0.07) == "< -6%" and f(-0.06) == "-6% .. -3.5%" and f(-0.035) == "-3.5% .. -1%"
    assert f(-0.01) == "-1% .. 0%" and f(0.0) == "0% .. +3%" and f(0.03) == "> +3%" and f(None) is None


def _legs():
    return [
        _sfpt_cand("A", "m", "", "Yes", 2.0, p=0.8, p_mkt=0.5, ev=0.04),
        _sfpt_cand("B", "m", "", "Yes", 2.0, p=0.8, p_mkt=0.5, ev=-0.02),
        _sfpt_cand("C", "m", "", "Yes", 2.0, p=0.8, p_mkt=0.5, ev=-0.02),
    ]


def test_build_rows_clv_hit_void_and_missing_never_guessed():
    m = _method(_legs())
    for leg in m["slips"]["TOP39"]:
        leg["eventId"] = "e1"
    outcomes = {("d", "e1", "A"): {"outcome": 1}, ("d", "e1", "B"): {"outcome": "push"},
                ("d", "e1", "C"): {"outcome": 0, "closing_odds": 2.5, "closing_source": "legacy_snapshot"}}
    closing = [{"eventId": "e1", "type_key": "A", "odds_closing": 1.6, "seen_at": "2026-10-09T18:50:00Z",
                "kickoff_utc": KO}]
    rows, st = sb.build_rows(m, "d", outcomes=outcomes, closing_rows=closing)
    full = {r["type_key"]: r for r in rows if r["slip"] == "TOP39"}
    assert len(rows) == 4 and st["skipped_non_hfpts"] == 0
    assert full["A"]["hit"] == 1 and full["A"]["clv"] == pytest.approx(0.25) and full["A"]["kind"] == "Full"
    assert full["B"]["hit"] is None and full["B"]["result"] == "push" and full["B"]["graded"]
    assert full["B"]["closing_odds"] is None and full["B"]["clv"] is None       # no close => null
    assert full["C"]["hit"] == 0 and full["C"]["closing_source"] == "legacy_snapshot"
    assert full["C"]["clv"] == pytest.approx(2.0 / 2.5 - 1)
    assert [r["kind"] for r in rows if r["slip"] == "TOP39_CORE"] == ["Core"]


def test_non_hfpts_legs_are_skipped_and_counted():
    rows, st = sb.build_rows({"slips": {"TOP39": [{"eventId": "e", "type_key": "X", "odds": 1.5}]}}, "d")
    assert rows == [] and st["skipped_non_hfpts"] == 1


def test_summarise_brier_skill_and_dedupe():
    base = dict(date="d", kind="Full", closing_odds=None, closing_source=None, odds_taken=2.0, fair_odds=2.0)
    rows = [
        dict(base, slip="S1", eventId="e", type_key="A", p_model=0.9, p_mkt=0.5, ev=0.0, clv=0.1,
             hit=1, result="win", graded=True),
        dict(base, slip="S1", eventId="e", type_key="B", p_model=0.9, p_mkt=0.5, ev=0.0, clv=None,
             hit=0, result="loss", graded=True),
        dict(base, slip="S1", eventId="e", type_key="C", p_model=0.9, p_mkt=0.5, ev=0.0, clv=None,
             hit=None, result="push", graded=True),
        dict(base, slip="S2", eventId="e", type_key="A", p_model=0.9, p_mkt=0.5, ev=0.0, clv=0.1,
             hit=1, result="win", graded=True),
    ]
    s = sb.summarise(rows[:3])
    assert s["graded"] == 2 and s["void"] == 1 and s["hit_rate"] == 0.5
    assert s["brier_model"] == pytest.approx((0.01 + 0.81) / 2)
    assert s["brier_market"] == pytest.approx(0.25)
    assert s["brier_skill"] == pytest.approx(1 - 0.41 / 0.25)
    assert s["clv_n"] == 1 and s["clv_coverage"] == pytest.approx(1 / 3) and s["mean_clv"] == pytest.approx(0.1)
    assert len(sb.dedupe_legs(rows)) == 3
    assert sb.summarise([])["hit_rate"] is None


def test_cli_end_to_end_writes_rows_and_report(tmp_path):
    eng, out = tmp_path / "eng", tmp_path / "out"
    eng.mkdir()
    cands = _legs()
    for c in cands:
        c["eventId"] = "e1"
    (eng / "method_2026-10-09.json").write_text(json.dumps(_method(cands)), encoding="utf-8")
    oc = tmp_path / "outcomes.jsonl"
    oc.write_text("\n".join(json.dumps({"date": "2026-10-09", "eventId": "e1", "type_key": k, "outcome": o})
                            for k, o in (("A", 1), ("B", 0))) + "\n", encoding="utf-8")
    rc = sb.main(["--from", "2026-10-08", "--to", "2026-10-09", "--out", str(out), "--engine-dir", str(eng),
                  "--outcomes", str(oc), "--closing-dir", str(tmp_path / "none")])
    assert rc == 0
    rows = [json.loads(x) for x in (out / "sharp_baseline_rows.jsonl").read_text("utf-8").splitlines()]
    need = {"date", "slip", "kind", "eventId", "type_key", "odds_taken", "fair_odds", "p_mkt", "p_model",
            "ev", "closing_odds", "clv", "hit"}
    assert len(rows) == 4 and all(set(r) >= need for r in rows)
    rep = (out / "sharp_baseline_report.md").read_text("utf-8")
    assert "2026-10-08: no `method_2026-10-08.json`" in rep and "NOISE" in rep and "Brier skill" in rep
    assert not any(math.isnan(r["odds_taken"]) for r in rows)


def test_results_dir_regrades_sfpt_legs(tmp_path):
    eng, out, res = tmp_path / "eng", tmp_path / "out", tmp_path / "res"
    eng.mkdir()
    res.mkdir()
    win = _sfpt_cand("Home Team Or GG/NG Yes", "Home Team Or GG/NG", "", "Yes", 1.30)
    win["eventId"] = "sr:match:1"
    (eng / "method_2026-10-09.json").write_text(json.dumps(_method([win])), encoding="utf-8")
    (res / "results_2026-10-09.json").write_text(json.dumps(RESULTS), encoding="utf-8")
    sb.main(["--from", "2026-10-09", "--to", "2026-10-09", "--out", str(out), "--engine-dir", str(eng),
             "--outcomes", str(tmp_path / "missing.jsonl"), "--closing-dir", str(tmp_path / "none"),
             "--results-dir", str(res)])
    rows = [json.loads(x) for x in (out / "sharp_baseline_rows.jsonl").read_text("utf-8").splitlines()]
    assert rows and all(r["hit"] == 1 and r["clv"] is None for r in rows)


# ── calibration vs market (v5 workstream C) ──────────────────────────────────

import random  # noqa: E402


def _r(date="2026-11-05", fam="goals", hit=1, p_comb=0.6, p_stats=0.6, p_mkt=0.6, p_mm=None, W=5.0, i=0):
    return {"date": date, "eventId": f"e{i}", "type_key": f"t{i}", "fam": fam, "hit": hit,
            "p_model": p_comb, "p_stats": p_stats, "p_mkt": p_mkt, "p_mm": p_mm, "W": W}


def test_score_block_hand_computed_and_missing_mm_counted():
    rows = [_r(hit=1, p_comb=0.8, p_stats=0.7, p_mkt=0.5, p_mm=0.5, i=1),
            _r(hit=0, p_comb=0.6, p_stats=0.6, p_mkt=0.5, p_mm=0.5, i=2),
            _r(hit=1, p_comb=0.9, p_stats=0.9, p_mkt=0.9, p_mm=None, i=3),
            _r(hit=None, p_comb=0.9, p_stats=0.9, p_mkt=0.9, p_mm=0.9, i=4)]  # push: excluded
    g = sb.score_block(rows, 30, "2026-11-08")["overall"]
    assert g["n_graded"] == 3 and g["n_missing_mm"] == 1
    assert g["without_mm"]["n"] == 3 and g["with_mm"]["n"] == 2
    c = g["with_mm"]["probs"]
    assert c["p_comb"]["brier"] == pytest.approx(((0.2) ** 2 + (0.6) ** 2) / 2)
    assert c["p_mkt"]["logloss"] == pytest.approx(-math.log(0.5))
    assert c["p_mm"]["mean_p"] == pytest.approx(0.5) and c["p_mm"]["hit_rate"] == pytest.approx(0.5)
    assert c["p_comb"]["thin"] is True


def test_score_block_window_and_family_split():
    rows = [_r(date="2026-11-05", fam="a", i=1), _r(date="2026-07-01", fam="b", i=2)]
    blk = sb.score_block(rows, 30, "2026-11-08")
    assert list(blk["by_family"]) == ["a"]
    assert sb.score_block(rows, 200, "2026-11-08")["overall"]["n_graded"] == 2


def test_logloss_clips_extremes():
    assert sb._logloss([(0.0, 1)]) == pytest.approx(-math.log(1e-4))


def test_uplift_alert_threshold():
    ok = [_r(p_comb=0.62, p_mm=0.60, i=1)]
    hi = [_r(p_comb=0.64, p_mm=0.60, i=1)]
    assert sb.mean_uplift_vs_mm(ok)["alert"] is False
    u = sb.mean_uplift_vs_mm(hi)
    assert u["alert"] is True and u["mean_uplift_points"] == pytest.approx(4.0)
    assert sb.mean_uplift_vs_mm([_r(i=1)])["n"] == 0


def _synthetic(k_true, n, seed=1):
    rnd = random.Random(seed)
    rows = []
    for i in range(n):
        pm, ps, w = rnd.uniform(0.2, 0.8), rnd.uniform(0.2, 0.8), 5.0
        p = (k_true * pm + w * ps) / (k_true + w)
        rows.append(_r(hit=int(rnd.random() < p), p_comb=ps, p_stats=ps, p_mkt=pm, p_mm=pm, W=w, i=i))
    return rows


def test_propose_market_weight_recovers_k_and_refuses_when_thin():
    rows = _synthetic(5.0, 20000)
    out = sb.propose_market_weight(rows, min_n=300)["goals"]
    assert out["n"] == 20000 and 3.0 < out["k"] < 8.0
    assert out["beats_p_comb"] is True and "Proposal only" in out["proposal"]
    thin = sb.propose_market_weight(rows[:100], min_n=300)["goals"]
    assert thin["k"] is None and "no proposal" in thin["proposal"]
