"""[2026-10-04 P9] Python engine CLI replay on every golden day.

Runs the real entry point the TS seam spawns,

    python -m tools.oracle_engine run --date D --inputs <absent> --sidecar <golden>
        --now <frozen clock> --out <tmp> --analyst replay

per registered golden day (tools/oracle_engine/golden.py::GOLDEN_DAYS) and asserts
CONTRACT INVARIANTS only - never board row counts, so engine improvements in flight
cannot break it: <=39 rows, no Under goals row, one row per fixture, stake caps,
shipped p <= blend, rows kick off after the frozen clock. Plus the 2026-10-03 owner
expectations: La Roche Vendee (home) is absent, and Le Puy-En-Velay has no AH Away row.

    python -m pytest tools/test_golden_python_engine.py -q
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.oracle_engine import contract, golden  # noqa: E402
from tools.oracle_engine.gates_policy import is_under_goals  # noqa: E402

DAYS = list(golden.GOLDEN_DAYS)


def _ts(iso: str) -> datetime:
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


@pytest.fixture(scope="module", params=DAYS)
def run_day(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory):
    date = request.param
    cfg = golden.GOLDEN_DAYS[date]
    assert Path(cfg["sidecar"]).is_file(), f"missing golden sidecar for {date}"
    out = tmp_path_factory.mktemp(f"py_{date}")
    # [2026-10-08 WS5 §7 item 5] Pinned to ORACLE_SELECTION_MODE=legacy: the
    # stake/band assertions below encode the pre-alignment policy and must stay
    # byte-for-byte (plan §6 criterion 7). The directive counterpart is at the
    # bottom of this file.
    proc = subprocess.run(
        [sys.executable, "-m", "tools.oracle_engine", "run", "--date", date,
         "--inputs", str(out / "absent_inputs.json"), "--sidecar", str(cfg["sidecar"]),
         "--now", cfg["nowUtc"], "--out", str(out), "--analyst", "replay"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=1500,
        env={**os.environ, "PYTHONUTF8": "1", "ORACLE_SELECTION_MODE": "legacy"})
    assert proc.returncode == 0, proc.stderr[-3000:]
    slate = json.loads((out / f"slate_{date}.json").read_text(encoding="utf-8"))
    return date, cfg, slate


def test_slate_is_contract_valid_and_clocked(run_day):
    date, cfg, slate = run_day
    contract.validate_slate(slate)
    assert slate["date"] == date
    assert slate["generatedAt"] == slate["nowUtc"] == cfg["nowUtc"]
    assert slate["engineMeta"]["engine"] == "python"


def test_board_contract_invariants(run_day):
    date, cfg, slate = run_day
    board = slate["selectedTop39"]
    types = contract.load_market_types()
    now = _ts(cfg["nowUtc"])
    assert len(board) <= 39                                   # a ceiling, 0 allowed
    ids = [r["eventId"] for r in board]
    assert len(ids) == len(set(ids)), "more than one row for a fixture"
    for r in board:
        assert r["marketType"] in types
        assert not is_under_goals(r["marketType"]) and not types[r["marketType"]]["underLeg"]
        assert "under" not in r["market"].lower(), f"Under goals row: {r['market']}"
        assert r["pShip"] <= r["pBlend"] + 1e-12
        assert _ts(r["kickoffUtc"]) > now, f"{r['home']} v {r['away']} already kicked off at the frozen clock"
        if r["track"] == "supported":
            assert r["stakePct"] == 0.0
        elif r.get("isPivot"):
            assert r["stakePct"] == 0.25
        elif r["track"] == "banker":
            assert r["stakePct"] == 0.5
        else:
            assert r["track"] == "value" and 0.0 <= r["stakePct"] <= 2.0
    assert slate["noBet"] is (not any(r["track"] != "supported" for r in board))
    assert slate["boardCounts"]["selectedRows"] == len(board)


def test_2026_10_03_owner_expectations(run_day):
    date, _cfg, slate = run_day
    if date != "2026-10-03":
        pytest.skip("2026-10-03-only expectations")
    board = slate["selectedTop39"]
    # Both fixtures must have been ANALYZED at the frozen clock (not skipped as
    # started), so their absence is an engine decision. NOTE: at 18:17Z both are
    # inside the S5 late window (kickoff 18:45Z, 28 min < 60), so the late-window
    # gate alone also keeps them off; the scraped_at of this capture is 28 min
    # before kickoff and cannot be rewound without fabricating a clock.
    status = {f["fixture"]: f["status"] for f in slate["fixtureReports"]}
    for name in ("La Roche Vendee Football v SC Aubagne Air Bel", "Le Puy-En Velay FC v Thionville US Lusitanos"):
        assert status.get(name) == "ANALYZED", f"{name}: {status.get(name)}"
    assert not [r for r in board if "la roche" in r["home"].lower()], "La Roche Vendee must not ship"
    puy_ah_away = [r for r in board
                   if "le puy" in r["home"].lower() and str(r["marketType"]).startswith("ah_away")]
    assert not puy_ah_away, f"Le Puy AH Away must not ship: {[r['market'] for r in puy_ah_away]}"
