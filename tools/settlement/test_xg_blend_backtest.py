"""R2 xG-blend backtest — the arithmetic, on hand-built rows (no data, no lake)."""
from __future__ import annotations

import math

import pytest

from tools.settlement import xg_blend_backtest as X


def test_parse_score_reads_the_feed_string_and_rejects_non_scores():
    assert X.parse_score("0-3") == (0, 3)
    assert X.parse_score(" 2-2 ") == (2, 2)
    assert X.parse_score("10-0") == (10, 0)
    for bad in ("", "postponed", "0-", "-1", None, ["1", "2"], "-1-2"):
        assert X.parse_score(bad) is None


def test_poisson_pmf_is_a_distribution_and_over_p_is_its_tail():
    lam = 2.6
    total = sum(X.poisson_pmf(k, lam) for k in range(0, 60))
    assert total == pytest.approx(1.0, abs=1e-9)
    assert X.poisson_pmf(-1, lam) == 0.0
    assert X.over_p(lam, 2.5) == pytest.approx(1.0 - sum(X.poisson_pmf(k, lam) for k in range(3)), abs=1e-12)
    assert X.over_p(4.0, 2.5) > X.over_p(2.0, 2.5)          # more goals -> more Overs


def test_blend_is_an_interpolation_with_a_floor():
    assert X.blend(2.0, 3.0, 0.0) == pytest.approx(2.0)
    assert X.blend(2.0, 3.0, 1.0) == pytest.approx(3.0)
    assert X.blend(2.0, 3.0, 0.5) == pytest.approx(2.5)
    assert X.blend(2.0, 0.0, 1.0) == X._MIN_LAM              # a zero xG total cannot zero the rate


def _rows(goals, lam, xg):
    return [dict(date="d", eventId=f"e{i}", lam=lam, xg=xg, goals=g) for i, g in enumerate(goals)]


def test_score_rewards_the_weight_that_points_at_the_real_totals():
    # The truth is the xG number: 1.0 must beat 0.0 on both rules.
    goals = [2, 3, 4, 3, 1, 4, 2, 3] * 6
    rows = _rows(goals, lam=2.0, xg=float(sum(goals)) / len(goals))
    base, full = X.score(rows, 0.0), X.score(rows, 1.0)
    assert full["ll"] > base["ll"]
    assert full["ou25"] > base["ou25"]
    assert full["brier"] < base["brier"]


def test_score_of_an_empty_sample_is_null_not_a_crash():
    out = X.score([], 0.5)
    assert out["n"] == 0 and out["ll"] is None and out["brier"] is None


def test_run_reports_the_delta_and_the_promotion_bar(monkeypatch):
    goals = [2, 3, 4, 3, 1, 4, 2, 3] * 3
    rows = _rows(goals, lam=2.0, xg=float(sum(goals)) / len(goals))
    monkeypatch.setattr(X, "load_rows", lambda dates=None: rows)
    out = X.run(["2026-10-19"])
    assert out["rows"] == len(rows) and out["dates"] == ["d"]
    assert out["table"][0]["w"] == 0.0 and "d_ll" not in out["table"][0]
    assert out["table"][1]["d_ll"] == pytest.approx(out["table"][1]["ll"] - out["table"][0]["ll"])
    # 24 rows is nowhere near the bar, so the verdict must refuse to promote.
    assert out["promotable"] is False
    assert "BELOW the" in out["verdict"] and str(X.MIN_ROWS_FOR_PROMOTION) in out["verdict"]


def test_run_without_any_winner_keeps_the_xg_gap_report_only(monkeypatch):
    # Every total equal to lambda: blending can only hurt, so no w wins both rules.
    rows = _rows([2, 2, 3, 3, 2, 2, 3, 3] * 2, lam=2.5, xg=0.2)
    monkeypatch.setattr(X, "load_rows", lambda dates=None: rows)
    out = X.run(None)
    assert out["best_w"] is None and out["promotable"] is False
    assert "report-only" in out["verdict"]


def test_load_rows_names_which_field_supplied_the_xg(monkeypatch, tmp_path):
    import json

    (tmp_path / "method_2026-10-19.json").write_text(json.dumps({"records": [
        # live field, with the engine's per-side source label
        dict(eventId="a", **{"lambda": {"total": 2.4}},
             goalGap={"xg": 2.8}, xg_src="gismo-proxy/understat"),
        # live field, no label -> the field itself is the source
        dict(eventId="b", **{"lambda": {"total": 2.0}}, goalGap={"xg": 2.6}),
        # pre-2026-10-22 shape: no goalGap.xg, so the sidecar supplies it
        dict(eventId="c", **{"lambda": {"total": 2.2}}),
        # no xG anywhere -> counted, not silently dropped into the sample
        dict(eventId="d", **{"lambda": {"total": 2.1}}),
    ]}), encoding="utf-8")
    outcomes = tmp_path / "outcomes.jsonl"
    outcomes.write_text("\n".join(json.dumps(dict(date="2026-10-19", eventId=e, score=s))
                                  for e, s in (("a", "2-1"), ("b", "1-1"),
                                               ("c", "3-0"), ("d", "0-0"))), encoding="utf-8")
    monkeypatch.setattr(X, "METHOD_DIR", tmp_path)
    monkeypatch.setattr(X, "OUTCOMES", outcomes)
    monkeypatch.setattr(X, "_sidecar_xg", lambda date: {"c": 2.5})

    rows = {r["eventId"]: r for r in X.load_rows(["2026-10-19"])}
    assert rows["a"]["xg_src"] == "gismo-proxy/understat"
    assert rows["a"]["xg_from"] == "goalGap" and rows["a"]["xg"] == 2.8
    assert rows["b"]["xg_from"] == "goalGap" and rows["b"]["xg_src"] is None
    # No `goalGap.xg` on the record: the archived sidecar carries the number, and
    # the row says so rather than passing the provider label off as the source.
    assert rows["c"]["xg_from"] == "sidecar" and rows["c"]["xg"] == 2.5
    assert "d" not in rows and X.SKIPPED["no_xg"] == 1
    assert all(r["goals"] in (2, 3) for r in rows.values())


def test_markdown_renders_one_row_per_weight():
    rows = [dict(date="d", eventId="e1", lam=2.0, xg=3.0, goals=3)]
    res = dict(table=[X.score(rows, 0.0), X.score(rows, 0.5)], verdict="v")
    res["table"][1]["d_ll"] = 0.1
    res["table"][1]["d_ou25"] = 0.1
    md = X.to_markdown(res)
    assert md.count("\n| 0.") == 2 and "**v**" in md
