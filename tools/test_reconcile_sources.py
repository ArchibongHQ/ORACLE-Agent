#!/usr/bin/env python3
"""Tests for reconcile_sources.py — P5 Fabric B per-field truth + DQS.

Run: python tools/test_reconcile_sources.py
Offline: source payloads are fakes in a temp .tmp tree.
"""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import reconcile_sources as rsc


def _fake_env(tmp):
    """sidecar (2 events) + feed (1 matching, 1 conflicting odds) + cdm (1)."""
    fixtures = os.path.join(tmp, "fixtures")
    fabric = os.path.join(tmp, "fabric")
    feeds = os.path.join(tmp, "feeds")
    for d in (fixtures, fabric, feeds):
        os.makedirs(d, exist_ok=True)

    sidecar = {"date": "2026-09-04", "events": [
        {"eventId": "sr:match:1", "home": "Arsenal", "away": "Chelsea",
         "league": "Premier League", "leagueId": "sr:tournament:17",
         "kickoff_utc": "2026-09-04T19:00:00Z", "marketCount": 212,
         "odds": {"home": 2.1, "draw": 3.4, "away": 3.2}},
        {"eventId": "", "home": "Ghost", "away": "FC",
         "league": "League One", "leagueId": "",
         "kickoff_utc": "2026-09-04T20:00:00Z", "marketCount": 0,
         "odds": None},
    ]}
    with open(os.path.join(fixtures, "sportybet_2026-09-04.json"), "w",
              encoding="utf-8") as f:
        json.dump(sidecar, f)

    feed = {"items": [
        {"id": "e1", "_oracle": {
            "eventId": "sr:match:1", "home": "Arsenal", "away": "Chelsea",
            "league": "Premier League", "leagueId": "sr:tournament:17",
            "kickoff_utc": "2026-09-04T19:00:00Z", "marketCount": 212,
            "odds": {"home": 2.1, "draw": 3.4, "away": 3.2}}},
        {"id": "e2", "_oracle": {
            "eventId": "", "home": "Ghost", "away": "FC",
            "league": "League One", "kickoff_utc": "2026-09-04T20:00:00Z",
            "marketCount": 0}},
    ]}
    with open(os.path.join(feeds, "oracle-fixtures.json"), "w",
              encoding="utf-8") as f:
        json.dump(feed, f)

    with open(os.path.join(fabric, "cdm_snapshot_2026-09-04.json"), "w",
              encoding="utf-8") as f:
        json.dump({"understat": {}, "clubelo": {}, "verification": []}, f)


class TestReconcile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        _fake_env(self.tmp)
        self.old_tmp = rsc.TMP
        rsc.TMP = self.tmp

    def tearDown(self):
        rsc.TMP = self.old_tmp
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _reconcile(self, idx):
        return rsc.reconcile_fixture(rsc.load_sources("2026-09-04"),
                                     rsc.load_registry(), idx)

    def test_matching_sources_verified(self):
        r = self._reconcile(0)
        by = {f["field"]: f for f in r["fields"]}
        self.assertEqual(by["home"]["status"], "Verified")
        self.assertEqual(by["odds.home"]["value"], 2.1)
        # eventIds agree across sidecar+feed → Verified
        self.assertEqual(by["eventId"]["status"], "Verified")
        self.assertEqual(r["dqs"]["missing"], 0)

    def test_conflict_flagged_primary_kept(self):
        # feed tier carries Arsenal with DIFFERENT odds than the sidecar
        sources = rsc.load_sources("2026-09-04")
        conflicting = dict(sources["feed"][0])
        conflicting["odds"] = {"home": 1.95, "draw": 3.4, "away": 3.2}
        sources["feed"] = [conflicting]
        r = rsc.reconcile_fixture(sources, rsc.load_registry(), 0)
        by = {f["field"]: f for f in r["fields"]}
        self.assertEqual(by["odds.home"]["status"], "Conflicting")
        self.assertEqual(by["odds.home"]["value"], 2.1)  # sidecar (BTB winner)

    def test_missing_fields_are_honest(self):
        r = self._reconcile(1)  # Ghost FC: no eventId, no odds
        by = {f["field"]: f for f in r["fields"]}
        self.assertEqual(by["eventId"]["status"], "Missing")
        self.assertEqual(by["odds.home"]["status"], "Missing")
        self.assertEqual(by["home"]["status"], "Verified")

    def test_dqs_math(self):
        self.assertEqual(rsc.compute_dqs([])["dqs"], 0.85)
        self.assertTrue(rsc.compute_dqs([])["neutral"])
        fields = [{"status": "Verified", "required": True},
                  {"status": "Conflicting", "required": False},
                  {"status": "Missing", "required": False}]
        self.assertEqual(rsc.compute_dqs(fields)["dqs"], round(2.5 / 4, 4))

    def test_main_writes_artifact(self):
        # main() uses module TMP — already patched
        sys_argv = ["reconcile_sources.py", "--date", "2026-09-04",
                    "--max-fixtures", "2"]
        with mock.patch.object(rsc.sys, "argv", sys_argv):
            rsc.main()
        out = os.path.join(self.tmp, "fabric", "reconciled_2026-09-04.json")
        blob = json.load(open(out, encoding="utf-8"))
        self.assertEqual(blob["fixturesReconciled"], 2)
        self.assertFalse(blob["dqs"]["neutral"])
        self.assertGreater(blob["dqs"]["dqs"], 0.5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
