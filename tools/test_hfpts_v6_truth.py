"""ORACLE v6 Phase 0 truth layer (0.1 store scales / first-write-wins / cross-date dedupe, 0.4 verdict log).

Run: python -m pytest tools/test_hfpts_v6_truth.py -q
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_selection_engine as H  # noqa: E402
from tools.settlement import learning  # noqa: E402

METHOD = {"NOW": "2026-11-10T05:00:00Z"}


def _hfpts_cand(push):
    p_comb = 0.60
    return {"p": p_comb * (1 - push), "fair": 0.55 * (1 - push), "c": p_comb, "push": push,
            "sfpt": {"p_comb": p_comb, "p_cal": 0.58, "p_win": p_comb * (1 - push), "push": push}}


def test_scales_hfpts_with_push():
    s = learning.prob_scales(_hfpts_cand(0.25), METHOD)
    assert s["prob_scale"] == "unconditional"
    assert s["p_cond"] == pytest.approx(0.60) and s["p_uncond"] == pytest.approx(0.45)
    assert s["fair_cond"] == pytest.approx(0.55) and s["fair_uncond"] == pytest.approx(0.4125)
    assert s["p_comb"] == 0.60 and s["p_cal"] == 0.58 and s["engine_run"] == "2026-11-10T05:00:00Z"


def test_scales_hfpts_without_push():
    s = learning.prob_scales(_hfpts_cand(0.0), METHOD)
    assert s["prob_scale"] == "unconditional"
    assert s["p_cond"] == s["p_uncond"] == pytest.approx(0.60)
    assert s["fair_cond"] == s["fair_uncond"] == pytest.approx(0.55)


def test_scales_older_engine_conditional_and_no_cal():
    s = learning.prob_scales({"p": 0.60, "fair": 0.55, "c": 0.58, "push": 0.2}, {})
    assert s["prob_scale"] == "conditional"
    assert s["p_cond"] == 0.60 and s["p_uncond"] == pytest.approx(0.48)
    assert s["fair_uncond"] == pytest.approx(0.44)
    assert s["p_comb"] == 0.58 and s["p_cal"] is None and s["engine_run"] is None


def _row(**kw):
    base = {"date": "2026-11-09", "eventId": "e1", "type_key": "OU Over 1.5", "kickoff_utc": "2026-11-09T19:00:00Z",
            "p": 0.6, "fair": 0.55, "odds": 1.4, "c": 0.6, "p_comb": 0.6, "p_cal": 0.58, "engine_run": "run1",
            "prob_scale": "unconditional", "closing_odds": None, "outcome": None, "score": None, "result_source": None,
            "unsettleable_reason": "no result"}
    base.update(kw)
    return base


def test_first_seen_probabilities_survive_and_settlement_updates(tmp_path):
    dest = tmp_path / "o.jsonl"
    assert learning.upsert_rows_stats([_row()], dest) == {"inserted": 1, "replaced": 0, "prob_differs": 0}
    later = _row(p=0.7, fair=0.5, odds=1.9, p_cal=0.69, engine_run="run2", closing_odds=1.5, clv=-0.07,
                 outcome=1, score="2-0", result_source="x")
    st = learning.upsert_rows_stats([later], dest)
    assert st == {"inserted": 0, "replaced": 1, "prob_differs": 1}
    r = learning.load_outcomes(dest)[0]
    assert (r["p"], r["fair"], r["odds"], r["p_cal"], r["engine_run"]) == (0.6, 0.55, 1.4, 0.58, "run1")
    assert r["closing_odds"] == 1.5 and r["outcome"] == 1 and r["score"] == "2-0"
    assert r["unsettleable_reason"] is None
    # identical probabilities: not counted
    assert learning.upsert_rows_stats([_row(outcome=1)], dest)["prob_differs"] == 0
    # tuple API unchanged
    assert learning.upsert_rows([_row()], dest) == (0, 1)


def test_legacy_row_is_not_backfilled_with_new_fields(tmp_path):
    dest = tmp_path / "o.jsonl"
    old = {k: v for k, v in _row().items() if k not in ("p_comb", "p_cal", "engine_run", "prob_scale")}
    dest.write_text(json.dumps(old) + "\n", encoding="utf-8")
    learning.upsert_rows([_row(outcome=0)], dest)
    r = learning.load_outcomes(dest)[0]
    assert "prob_scale" not in r and "engine_run" not in r and r["outcome"] == 0


def test_dedupe_cross_date_rule():
    a = _row(date="2026-11-08", kickoff_utc="2026-11-09T19:00:00Z")
    b = _row(date="2026-11-09", kickoff_utc="2026-11-09T19:00:00Z")
    assert learning.dedupe_cross_date([a, b]) == [b]
    assert learning.dedupe_cross_date([b, a]) == [b]
    # no date equals the kickoff date: later date wins
    c = _row(date="2026-11-07", kickoff_utc="2026-11-09T19:00:00Z")
    assert learning.dedupe_cross_date([c, a]) == [a]
    other = _row(eventId="e2")
    assert len(learning.dedupe_cross_date([a, b, other])) == 2


def test_verdict_log_appends_and_includes_keep(tmp_path):
    p = tmp_path / "verifier_verdict_log_2026-11-10.jsonl"
    final_v = {"e1|A": {"verdict": "KEEP", "action": "KEEP", "source": "llm", "reason": None, "to": None, "note": None},
               "e2|B": {"verdict": "REMOVE", "source": "deterministic", "reason": "DATA_SANITY", "to": "e2|C"},
               "e3|D": {"verdict": "KEEP", "source": "llm", "note": "ADDED by Sonnet: x"}}
    pool = {"e1|A": {"odds": 1.5, "p_comb": 0.6, "p_mkt": 0.55, "ev": 0.02}}
    H.write_verdict_log(p, "2026-11-10", final_v, pool, run_ts="t1")
    H.write_verdict_log(p, "2026-11-10", {"e1|A": final_v["e1|A"]}, pool, run_ts="t2")
    rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 4
    assert [r["run_ts"] for r in rows] == ["t1", "t1", "t1", "t2"]
    assert rows[0]["verdict"] == "KEEP" and rows[0]["leg_id"] == "e1|A" and rows[0]["source"] == "llm"
    assert rows[1]["to"] == "e2|C" and rows[1]["source"] == "deterministic" and rows[1]["reason"] == "DATA_SANITY"
    assert rows[2]["added"] is True and rows[0]["added"] is False and rows[0]["date"] == "2026-11-10"
