"""[2026-10-18 WS2d] The staging producer: tiny method file + recorded result -> rows + state, idempotent."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.settlement import backfill_staging as B
from tools.settlement import learning
from tools.settlement.test_learning_loop import PARAMS, RESULTS, _method


@pytest.fixture
def tree(tmp_path):
    mdir = tmp_path / "oracle_engine"
    mdir.mkdir()
    (mdir / "method_2026-10-09.json").write_text(json.dumps(_method()), encoding="utf-8")
    (mdir / "method_2026-10-10.json").write_text(json.dumps(_method()), encoding="utf-8")
    return mdir


def test_regenerates_rows_and_state_idempotently(tree, tmp_path):
    out = tmp_path / "staging"
    s1 = B.backfill(tree, out, PARAMS, recorded=RESULTS, dates=["2026-10-09"])
    assert s1["rows"] == 3 and s1["inserted"] == 3 and s1["total_rows"] == 3
    rows = learning.load_outcomes(out / "outcomes.jsonl")
    assert {r["date"] for r in rows} == {"2026-10-09"} and {r["eventId"] for r in rows} == {"sr:match:1"}
    before = (out / "outcomes.jsonl").read_bytes()
    s2 = B.backfill(tree, out, PARAMS, recorded=RESULTS, dates=["2026-10-09"])
    assert s2["inserted"] == 0 and s2["replaced"] == 3 and s2["total_rows"] == 3
    assert (out / "outcomes.jsonl").read_bytes() == before


def test_all_dates_and_dry_run_writes_nothing(tree, tmp_path):
    out = tmp_path / "staging"
    s = B.backfill(tree, out, PARAMS, recorded=RESULTS, dry_run=True)
    assert set(s["dates"]) == {"2026-10-09", "2026-10-10"} and s["rows"] == 6 and not s["written"]
    assert not out.exists()


def test_fixtures_without_a_result_produce_no_rows(tree, tmp_path):
    s = B.backfill(tree, tmp_path / "s", PARAMS, recorded={"results": []})
    assert s["rows"] == 0


def test_refuses_the_live_learning_dir(tree):
    with pytest.raises(SystemExit):
        B.backfill(tree, B.LIVE_DIR, PARAMS, recorded=RESULTS)
