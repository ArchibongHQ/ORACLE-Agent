#!/usr/bin/env python3
"""Tests for compute_calibration.py — P7 Mission 7 per-family Brier/ECE.

Run: python tools/test_compute_calibration.py
Offline: the math helpers are pure; the end-to-end run uses a synthetic ledger
in a temp dir (never touches the real .tmp/oracle-store).
"""
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import compute_calibration as cc


def _run_main(argv: list[str]) -> int:
    """Call cc.main() with an explicit argv.

    [2026-09-19] cc.main() builds an argparse parser and calls parse_args()
    with no argument, so it reads the LIVE sys.argv. Called directly from a
    test that means pytest's own argv ("tools -q -p no:cacheprovider …"),
    which argparse rejects with SystemExit(2) — the two TestEndToEnd cases
    below failed under pytest while passing standalone. Same fix as
    test_build_market_catalog.py's _run_main: pin sys.argv for the duration of
    the call rather than changing the production entry point, whose CLI
    contract (python tools/compute_calibration.py --min-n N) must stay intact.
    """
    with mock.patch.object(cc.sys, "argv", ["compute_calibration.py", *argv]):
        return cc.main()


class TestEceMath(unittest.TestCase):
    def test_perfectly_calibrated(self):
        # half the rows at p=0.25 all win, half at p=0.75 all win — no, use
        # classic: rows where mean(mp) == mean(o) in every bin → ECE 0.
        rows = [(0.25, 0.25), (0.75, 0.75)]  # bin means equal outcome means
        self.assertAlmostEqual(cc.compute_ece(rows), 0.0, places=6)

    def test_perfect_predictions_zero_ece(self):
        rows = [(0.9, 1.0), (0.1, 0.0)]
        # bin1: conf 0.9 acc 1.0 |diff| 0.1; bin0: conf 0.1 acc 0.0 → 0.1
        # weighted 0.5 each → 0.1
        self.assertAlmostEqual(cc.compute_ece(rows), 0.1, places=6)

    def test_empty_rows(self):
        self.assertEqual(cc.compute_ece([]), 0.0)


class TestGroupMetrics(unittest.TestCase):
    def test_basic(self):
        m = cc.group_metrics([(0.5, 1.0), (0.5, 0.0)])
        self.assertEqual(m["n"], 2)
        self.assertEqual(m["wins"], 1)
        self.assertEqual(m["baseRate"], 0.5)
        self.assertAlmostEqual(m["brier"], 0.25, places=5)
        self.assertIsNotNone(m["ece"])

    def test_empty(self):
        m = cc.group_metrics([])
        self.assertEqual(m["n"], 0)
        self.assertIsNone(m["brier"])


class TestEndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        # loggedAt relative to today: the tool filters to a 28-day window,
        # so hardcoded 2026-09-01 dates age out and the test starves (n=0).
        self.stamp = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT10:00:00Z")
        rows = []
        # 40 resolved picks: family "1x2" (mp 0.6, 60% win) + "btts" (mp 0.4, 40% win)
        for i in range(30):
            rows.append({"status": "resolved", "outcome": "win" if i % 5 < 3 else "loss",
                         "mp": 0.6, "odds": 2.0, "family": "1x2",
                         "loggedAt": self.stamp})
        for i in range(10):
            rows.append({"status": "resolved", "outcome": "loss",
                         "mp": 0.4, "odds": 2.5, "family": "btts",
                         "loggedAt": self.stamp})
        Path(self.tmp, "oracle_v2026_ledger.json").write_text(
            json.dumps(rows), encoding="utf-8")
        self.old_ledger, self.old_out = cc.LEDGER, cc.OUT
        cc.LEDGER = Path(self.tmp, "oracle_v2026_ledger.json")
        cc.OUT = Path(self.tmp, "calibration_factor.json")

    def tearDown(self):
        cc.LEDGER, cc.OUT = self.old_ledger, self.old_out

    def test_breakdown_written(self):
        rc = _run_main([])
        self.assertEqual(rc, 0)
        out = json.loads(cc.OUT.read_text(encoding="utf-8"))
        self.assertIn("calibrationBreakdown", out)
        bd = out["calibrationBreakdown"]
        self.assertIn("1x2", bd)
        self.assertEqual(bd["1x2"]["n"], 30)
        self.assertEqual(bd["btts"]["n"], 10)
        self.assertAlmostEqual(bd["1x2"]["baseRate"], 0.6, places=3)
        self.assertAlmostEqual(bd["all"]["brier"], out["brierBefore"], places=4)
        self.assertIn("O1-O5", out["calibrationMethod"])

    def test_pushes_excluded(self):
        rows = json.loads(cc.LEDGER.read_text(encoding="utf-8"))
        rows.append({"status": "resolved", "outcome": "push", "mp": 0.5,
                     "odds": 2.0, "family": "1x2",
                     "loggedAt": self.stamp})
        cc.LEDGER.write_text(json.dumps(rows), encoding="utf-8")
        _run_main([])
        out = json.loads(cc.OUT.read_text(encoding="utf-8"))
        self.assertEqual(out["n"], 40)  # push not counted


if __name__ == "__main__":
    unittest.main(verbosity=2)
