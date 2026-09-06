#!/usr/bin/env python3
"""Tests for refresher_odds_delta.py — P6 fresh-odds re-verification (offline)."""
import json
import os
import tempfile
import unittest
from unittest import mock

import refresher_odds_delta as rd


class TestParsing(unittest.TestCase):
    def test_load_top39_picks_shape(self):
        tmp = tempfile.mkdtemp()
        os.makedirs(tmp, exist_ok=True)
        fake = os.path.join(tmp, "top39_final_2026-09-04.json")
        with open(fake, "w", encoding="utf-8") as f:
            json.dump({"fixtureReports": [
                {"key": "Arsenal|Chelsea|2026-09-04T19:00:00Z",
                 "absoluteSelection": {
                     "bestBet": {"market": "Home", "side": "home", "odds": 2.1,
                                 "ev": 0.06},
                     "avoid": {"market": "Away", "side": "away", "odds": 3.2,
                               "ev": -0.02}}},
                {"key": "X|Y|...", "absoluteSelection": {"bad": 1}},
            ]}, f)
        with mock.patch.object(rd, "TMP", tmp):
            picks = rd._load_top39_picks("2026-09-04")
        self.assertEqual(len(picks), 2)
        self.assertEqual(picks[0]["market"], "Home")
        self.assertEqual(picks[0]["ev"], 0.06)

    def test_event_for_lookup(self):
        events = [{"home": "Arsenal", "away": "Chelsea"},
                  {"home": "Bayern", "away": "Dortmund"}]
        self.assertEqual(rd._event_for(events, "Arsenal", "Chelsea"),
                         events[0])
        self.assertEqual(rd._event_for(events, "Arsenal ", "  Chelsea"),
                         events[0])  # whitespace-insensitive
        self.assertIsNone(rd._event_for(events, "Nowhere", "FC"))


class TestDelta(unittest.TestCase):
    def test_delta_logic_no_network(self):
        # bestBet moved (+0.05), bestAlternative thin-negative (dropped),
        # other-slot pick outside PRIMARY (not checked), missing event (unverified)
        picks = [
            {"fixtureKey": "A|B|t", "home": "A", "away": "B", "slot": "bestBet",
             "market": "Home", "side": "home", "odds": 2.0, "ev": 0.05},
            {"fixtureKey": "A|B|t", "home": "A", "away": "B", "slot": "bestAlternative",
             "market": "Away", "side": "away", "odds": 3.0, "ev": 0.01},
            {"fixtureKey": "Not|Listed|t", "home": "Nowhere", "away": "FC",
             "slot": "bestBet", "market": "Home", "side": "home", "odds": 2.0, "ev": 0.04},
            {"fixtureKey": "A|B|t", "home": "A", "away": "B", "slot": "bestGem",
             "market": "Home", "side": "home", "odds": 2.0, "ev": 0.06},
        ]
        events = [
            {"home": "A", "away": "B", "eventId": "e1"},
            {"home": "C", "away": "D", "eventId": "e2"},
        ]
        am = [
            {"name": "1X2", "desc": "1X2", "outcomes": [
                {"desc": "Home", "odds": "2.05"},
                {"desc": "Draw", "odds": "3.3"},
                {"desc": "Away", "odds": "2.55"}]},
        ]
        with mock.patch.object(rd.fsa, "fetch_listing", return_value=events), \
             mock.patch.object(rd, "_load_top39_picks", return_value=picks), \
             mock.patch.object(rd, "_fresh_all_markets_for", return_value=am):
            out = rd.build_delta("2026-09-04", threshold=0.03)
        self.assertEqual(out["checked"], 3)          # 2 bestBet + 1 bestAlternative
        self.assertEqual(out["kept"], 0)             # A|B Home 2.0->2.05 +0.05 → moved
        self.assertEqual(out["moved"], 1)            # bestBet
        self.assertEqual(out["dropped"], 1)          # bestAlternative Away 3.0->2.55 -0.45 thin-EV
        self.assertEqual(out["unverified"], 1)       # Not|Listed
        self.assertIn("RE-FRESH ODDS DELTA", out["delta"])


if __name__ == "__main__":
    unittest.main(verbosity=2)