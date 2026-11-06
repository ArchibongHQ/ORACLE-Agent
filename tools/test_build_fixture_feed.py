#!/usr/bin/env python3
"""Tests for build_fixture_feed.py — P3 RSS-P4 feed builder (offline).

Run: python tools/test_build_fixture_feed.py
"""
import json
import os
import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET

import build_fixture_feed as bf


def _fake_events():
    return [
        {"eventId": "e1", "home": "Arsenal", "away": "Chelsea",
         "league": "Premier League", "kickoff_utc": "2026-09-04T19:00:00Z",
         "marketCount": 212, "odds": {"home": 2.10, "draw": 3.40, "away": 3.20}},
        {"eventId": "", "home": "Bad Row", "away": "", "league": "X",
         "kickoff_utc": "2026-09-04T20:00:00Z", "marketCount": 5, "odds": None},
    ]


def _fake_top39(tmp, changed=False):
    frs = [{"key": "Arsenal|Chelsea|2026-09-04T19:00:00Z",
            "absoluteSelection": {
                "bestBet": {"market": "Home", "odds": 2.10, "ev": 0.06,
                            "modelProb": 0.53},
                "verdict": "BET"}}]
    if changed:
        frs.append({"key": "Bayern|Dortmund|2026-09-04T17:30:00Z",
                    "absoluteSelection": {"bestBet": {"market": "Over 2.5",
                                                      "odds": 1.75, "ev": 0.04,
                                                      "modelProb": 0.61}}})
    p = os.path.join(tmp, "top39_final_2026-09-04.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"date": "2026-09-04", "generatedAt": "2026-09-04T12:00:00Z",
                   "fixtureReports": frs}, f)
    return p


class TestFixtureItems(unittest.TestCase):
    def test_shape_and_skip_malformed(self):
        items = bf.fixture_items(_fake_events())
        self.assertEqual(len(items), 1)  # the malformed row is skipped
        it = items[0]
        self.assertEqual(it["id"], "e1")
        self.assertIn("Arsenal vs Chelsea", it["title"])
        self.assertIn("odds home=2.1", it["summary"])
        self.assertTrue(it["url"].endswith("/e1"))

    # ── [2026-09-05 Phase 7] leagueId cache fallback + banned flag ──────────────
    def test_league_id_cache_fills_missing_league_id(self):
        events = [{"eventId": "e2", "home": "Lyon", "away": "Auxerre",
                   "league": "Ligue 1", "kickoff_utc": "2026-09-04T19:00:00Z",
                   "marketCount": 90, "odds": {}}]  # no leagueId on the event
        cache = {"Ligue 1": "sr:tournament:841"}
        items = bf.fixture_items(events, league_cache=cache)
        self.assertEqual(items[0]["extras"]["leagueId"], "sr:tournament:841")

    def test_sidecar_league_id_wins_over_cache(self):
        events = [{"eventId": "e3", "home": "A", "away": "B",
                   "league": "Ligue 1", "leagueId": "sr:tournament:999",
                   "kickoff_utc": "2026-09-04T19:00:00Z", "marketCount": 9}]
        cache = {"Ligue 1": "sr:tournament:841"}
        items = bf.fixture_items(events, league_cache=cache)
        self.assertEqual(items[0]["extras"]["leagueId"], "sr:tournament:999")

    def test_unknown_league_stays_empty_honest(self):
        events = [{"eventId": "e4", "home": "A", "away": "B",
                   "league": "Unknown League", "kickoff_utc": "2026-09-04T19:00:00Z",
                   "marketCount": 9}]
        items = bf.fixture_items(events, league_cache={"Ligue 1": "x"})
        self.assertEqual(items[0]["extras"]["leagueId"], "")

    def test_banned_event_flagged_on_item(self):
        events = [{"eventId": "b1", "home": "A", "away": "B",
                   "league": "L", "kickoff_utc": "2026-09-04T19:00:00Z",
                   "marketCount": 9},
                  {"eventId": "ok1", "home": "C", "away": "D",
                   "league": "L", "kickoff_utc": "2026-09-04T20:00:00Z",
                   "marketCount": 9}]
        items = bf.fixture_items(events, banned={"b1"})
        self.assertTrue(items[0]["extras"].get("banned") is True)
        self.assertNotIn("banned", items[1]["extras"])


class TestWritersAndDelta(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old_feeds = bf.FEEDS_DIR
        bf.FEEDS_DIR = self.tmp

    def tearDown(self):
        bf.FEEDS_DIR = self.old_feeds
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_rss_and_jsonfeed_valid(self):
        items = bf.fixture_items(_fake_events())
        bf.write_rss(os.path.join(self.tmp, "f.rss"), "t", "u", items)
        bf.write_jsonfeed(os.path.join(self.tmp, "f.json"), "t", "u", items)
        root = ET.parse(os.path.join(self.tmp, "f.rss")).getroot()
        self.assertEqual(root.tag, "rss")
        chans = root.findall("channel/item")
        self.assertEqual(len(chans), 1)
        self.assertEqual(chans[0].findtext("guid"), "e1")
        feed = json.load(open(os.path.join(self.tmp, "f.json"), encoding="utf-8"))
        self.assertEqual(feed["version"], "https://jsonfeed.org/version/1.1")
        self.assertEqual(feed["items"][0]["id"], "e1")

    def test_delta_first_identical_changed(self):
        items = bf.fixture_items(_fake_events())
        d1 = bf.write_delta("fixtures", "2026-09-04", items)
        self.assertTrue(d1["delta"])  # first run → everything is new
        d2 = bf.write_delta("fixtures", "2026-09-04", items)
        self.assertFalse(d2["delta"])  # identical → no delta
        self.assertFalse(os.path.exists(os.path.join(self.tmp,
                                                     "oracle-fixtures-delta.rss")))
        items[0]["summary"] += " | odds changed"
        d3 = bf.write_delta("fixtures", "2026-09-04", items)
        self.assertTrue(d3["delta"])
        self.assertEqual(d3["deltaItems"], 1)

    def test_pick_items_reads_the_hfpts_top39_board(self):
        p = os.path.join(tempfile.mkdtemp(), "b.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"generatedAt": "2026-11-06T05:00:00Z", "fixtureReports": [{"key": "A|B", "status": "x"}],
                       "top39": [{"home": "A", "away": "B", "eventId": "sr:match:1", "market": "Over/Under Over 1.5",
                                  "bookOdds": 1.3, "ev": 0.01, "tier": "STRONG", "kickoffUtc": "2026-11-06T16:00:00Z"}]}, f)
        picks = bf.pick_items(p)
        self.assertEqual(len(picks), 1)
        self.assertIn("Over/Under Over 1.5@1.30", picks[0]["title"])

    def test_pick_items(self):
        p = _fake_top39(self.tmp)
        picks = bf.pick_items(p)
        self.assertEqual(len(picks), 1)
        self.assertIn("Arsenal", picks[0]["title"])
        self.assertIn("bestBet=Home@2.10", picks[0]["summary"])
        # changed top39 → second pick appears
        _fake_top39(self.tmp, changed=True)
        picks2 = bf.pick_items(p)
        self.assertEqual(len(picks2), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
