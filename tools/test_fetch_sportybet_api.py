#!/usr/bin/env python3
"""Tests for fetch_sportybet_api.py — P2 hybrid direct-API client (offline).

Run: python tools/test_fetch_sportybet_api.py
No network: transport is mocked; rate limiter and disk cache are exercised.
"""
import json
import shutil
import tempfile
import time
import unittest
from unittest import mock

import fetch_sportybet_api as fa


class TestTransportSelection(unittest.TestCase):
    def test_hybrid_tiers_present(self):
        # the module must import cleanly with at least one transport available
        self.assertTrue(fa.HAS_REQUESTS or fa.HAS_CURL_CFFI,
                        "requests or curl_cffi must be importable")

    def test_rate_limit_spacing(self):
        fa._last_hit[0] = 0.0
        t0 = time.monotonic()
        fa._rate_limit()
        first = time.monotonic() - t0
        fa._rate_limit()
        second_gap = time.monotonic() - t0 - first
        # first call may sleep up to _MIN_INTERVAL; second must also wait
        self.assertGreaterEqual(second_gap, fa._MIN_INTERVAL - 0.05)


class TestApiGetJson(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old_cache = fa.CACHE_DIR
        fa.CACHE_DIR = self.tmp

    def tearDown(self):
        fa.CACHE_DIR = self.old_cache
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_parses_and_caches(self):
        payload = {"data": {"tournaments": [1, 2]}}
        with mock.patch.object(fa, "_requests") as rq:
            rq.get.return_value = mock.Mock(status_code=200,
                                            text=json.dumps(payload))
            rq.get.return_value.raise_for_status = lambda: None
            out = fa.api_get_json("https://x/api?a=1")
        self.assertEqual(out, payload)
        # second call must be served from cache (no network)
        with mock.patch.object(fa, "_requests") as rq:
            out2 = fa.api_get_json("https://x/api?a=1")
            rq.get.assert_not_called()
        self.assertEqual(out2, payload)

    def test_cache_ttl_expiry(self):
        payload = {"data": {"ok": 1}}
        cp = fa._cache_path("https://x/ttl")
        with open(cp, "w", encoding="utf-8") as f:
            json.dump({"_t": time.time() - 9999, "data": payload}, f)
        with mock.patch.object(fa, "_requests") as rq:
            rq.get.return_value = mock.Mock(status_code=200,
                                            text=json.dumps({"data": {"fresh": 2}}))
            rq.get.return_value.raise_for_status = lambda: None
            out = fa.api_get_json("https://x/ttl", cache_ttl=1.0)
        self.assertEqual(out, {"data": {"fresh": 2}})

    def test_raises_on_http_error(self):
        with mock.patch.object(fa, "_requests") as rq:
            rq.get.return_value = mock.Mock(status_code=500)
            rq.get.return_value.raise_for_status = mock.Mock(
                side_effect=RuntimeError("500"))
            with self.assertRaises(RuntimeError):
                fa.api_get_json("https://x/err", use_cache=False)


class TestListingParse(unittest.TestCase):
    def test_record_shape_and_date_filter(self):
        import scrape_fixtures as sf
        ev = {"eventId": "123", "homeTeamName": "A", "awayTeamName": "B",
              "estimateStartTime": 1785912000000, "totalMarketSize": 10}
        rec = sf._sportybet_event_to_record(ev, "Premier League", "sr:tournament:17")
        # builder is the shared one — it must expose the sidecar keys
        for key in ("eventId", "home", "away", "league", "kickoff_utc", "marketCount"):
            self.assertIn(key, rec)


# ── [2026-09-05 Phase 7] integration endpoints ─────────────────────────────────

class TestPhase7Endpoints(unittest.TestCase):
    def test_banned_events_parse_and_failopen(self):
        with mock.patch.object(fa, "api_get_json",
                               return_value={"bizCode": 10000,
                                             "data": ["sr:match:1", "sr:match:2", ""]}):
            self.assertEqual(fa.fetch_banned_events(), ["sr:match:1", "sr:match:2"])
        with mock.patch.object(fa, "api_get_json", return_value=None):
            self.assertEqual(fa.fetch_banned_events(), [])
        with mock.patch.object(fa, "api_get_json", side_effect=RuntimeError("down")):
            self.assertEqual(fa.fetch_banned_events(), [])

    def test_league_cache_flattens_taxonomy(self):
        payload = {"data": {"sportList": [
            {"id": "sr:sport:1", "name": "Football", "categories": [
                {"id": "sr:category:1", "name": "England", "tournaments": [
                    {"id": "sr:tournament:17", "name": "Premier League"},
                    {"id": "sr:tournament:841", "name": "Ligue 1"}]},
                {"id": "sr:category:4", "name": "Intl", "tournaments": [
                    {"id": "sr:tournament:1", "name": ""}]}]}]}}
        with mock.patch.object(fa, "api_get_json", return_value=payload):
            cache = fa.fetch_league_cache()
        self.assertEqual(cache.get("Premier League"), "sr:tournament:17")
        self.assertEqual(cache.get("Ligue 1"), "sr:tournament:841")
        self.assertEqual(len(cache), 2)  # nameless tournament skipped

    def test_odds_keys_and_cutbet_failopen(self):
        with mock.patch.object(fa, "api_get_json", return_value={
                "bizCode": 10000,
                "data": {"oddsKey": 0.65, "oddsKeys": {"3": 0.95},
                         "flexibleMinOdds": "1.01"}}):
            keys = fa.fetch_odds_keys()
        self.assertEqual(keys["oddsKeys"]["3"], 0.95)
        self.assertEqual(keys["flexibleMinOdds"], "1.01")
        with mock.patch.object(fa, "api_get_json", return_value={"bizCode": 1}):
            self.assertIsNone(fa.fetch_odds_keys())
        with mock.patch.object(fa, "api_get_json", return_value={
                "isAvailable": True, "data": {"status": 0}}):
            self.assertTrue(fa.fetch_cutbet_config()["isAvailable"])

    def test_outright_prior_derivation(self):
        entries = [
            {"sport": {"category": {"tournament": {"name": "Premier League",
                                                   "id": "sr:tournament:17"}}},
             "oddsBoost": True, "banned": False},
            {"sport": {"category": {"tournament": {"name": "Premier League"}}},
             "oddsBoost": False},
            {"sport": {"category": {"tournament": {"name": "Serie A"}}},
             "oddsBoost": True},
        ]
        prior = fa.build_outright_prior(entries)
        self.assertEqual(prior["leagues"], ["Premier League", "Serie A"])
        self.assertEqual(prior["leagueCount"], 2)
        self.assertEqual(prior["oddsBoostCount"], 2)
        self.assertEqual(prior["entryCount"], 3)
        # empty input stays honest
        empty = fa.build_outright_prior([])
        self.assertEqual(empty, {"leagues": [], "leagueCount": 0,
                                 "oddsBoostCount": 0, "entryCount": 0})

    def test_merge_endpoint_map_adds_and_bumps(self):
        import tempfile
        import os as _os
        with tempfile.TemporaryDirectory() as td:
            mp = _os.path.join(td, "map.json")
            # existing map with one known template
            with open(mp, "w", encoding="utf-8") as f:
                json.dump({"generatedAt": "x", "generator": "llm_fallback.map",
                           "endpoints": [{"urlTemplate":
                                          "https://www.sportybet.com/api/ng/factsCenter/event{query}",
                                          "hits": 4}]}, f)
            records = [
                {"url": "https://www.sportybet.com/api/ng/factsCenter/event?eventId=1",
                 "body": "{\"a\":1}"},
                {"url": "https://stats.fn.sportradar.com/sportybet/en/gismo/match_info/9",
                 "body": "{\"b\":2}"},
            ]
            out = fa.merge_endpoint_map(records, map_path=mp)
            self.assertEqual(out["added"], 1)
            self.assertEqual(out["updated"], 1)
            self.assertEqual(out["records"], 2)
            with open(mp, "r", encoding="utf-8") as f:
                merged = json.load(f)
            urls = {e["urlTemplate"]: e for e in merged["endpoints"]}
            self.assertEqual(urls["https://www.sportybet.com/api/ng/factsCenter/event{query}"]["hits"], 5)
            gismo = urls["https://stats.fn.sportradar.com/sportybet/en/gismo/match_info/9"]
            self.assertEqual(gismo["verification"]["source"], "p7-enrichment-capture")
            # malformed existing map degrades to fresh without raising
            with open(mp, "w", encoding="utf-8") as f:
                f.write("not json{")
            out2 = fa.merge_endpoint_map(records[:1], map_path=mp)
            self.assertEqual(out2["added"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
