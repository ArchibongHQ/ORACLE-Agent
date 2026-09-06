#!/usr/bin/env python3
"""Tests for the P1 --capture-network mode in scrape_fixtures.py.

Run: python tools/test_capture_network.py
Pure/offline tests: the keep-predicate, the jsonl writer task (tmp file), and
the record shape that tools/llm_fallback.py map consumes.
"""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path

import scrape_fixtures as sf


class TestCapturePredicate(unittest.TestCase):
    def test_keeps_json_api(self):
        self.assertTrue(sf._capture_should_keep(
            "https://www.sportybet.com/api/ng/factsCenter/pcUpcomingEvents?page=1",
            "application/json"))
        self.assertTrue(sf._capture_should_keep(
            "https://stats.fn.sportradar.com/sportybet/en/gismo/match_lineup/123",
            "application/json;charset=utf-8"))

    # [2026-09-05 Phase 7] whitelist semantics
    def test_whitelist_keeps_pipeline_families_and_blocks_rest(self):
        kept = (
            "https://www.sportybet.com/api/ng/orders/config/cutbet",
            "https://www.sportybet.com/api/ng/common/config/query",
            "https://www.sportybet.com/api/ng/promotion/v1/sp/query",
            "https://www.sportybet.com/api/ng/sportySim/v1/config/overall?x=1",
            "https://firebaseinstallations.googleapis.com/v1/projects/p/installations",
            "https://firebaseremoteconfig.googleapis.com/v1/projects/p/namespaces/firebase:fetch",
        )
        for url in kept:
            self.assertTrue(sf._capture_should_keep(url, "application/json"), url)
        blocked = (
            # CMS text-table noise — mapped once in the 09-04 discovery pass,
            # never consumed by the pipeline since
            "https://www.sportybet.com/ng/m/cms/pages/getPages",
            "https://www.sportybet.com/ng/m/cms/pages/export/common_bet_ways",
            "https://example.com/config.json",  # non-pipeline host
            "https://www.sportybet.com/api/ng/unknownFamily/thing",
        )
        for url in blocked:
            self.assertFalse(sf._capture_should_keep(url, "application/json"), url)

    def test_capture_allow_all_env_lifts_whitelist(self):
        import os as _os
        old = _os.environ.get("ORACLE_CAPTURE_ALLOW_ALL")
        try:
            _os.environ["ORACLE_CAPTURE_ALLOW_ALL"] = "1"
            self.assertTrue(sf._capture_should_keep(
                "https://example.com/config.json", "text/html"))
        finally:
            if old is None:
                _os.environ.pop("ORACLE_CAPTURE_ALLOW_ALL", None)
            else:
                _os.environ["ORACLE_CAPTURE_ALLOW_ALL"] = old

    def test_rejects_noise(self):
        for url in (
            "https://www.sportybet.com/assets/app.js",
            "https://www.sportybet.com/img/logo.png",
            "https://fonts.example.com/font.woff2",
            "https://google-analytics.com/collect",
            "https://www.sportybet.com/style.css",
        ):
            self.assertFalse(sf._capture_should_keep(url, "application/json"),
                             url)

    def test_rejects_non_json(self):
        self.assertFalse(sf._capture_should_keep(
            "https://www.sportybet.com/ng/sport/football", "text/html"))


class TestCaptureWriter(unittest.TestCase):
    def test_writes_jsonl_and_stops_on_sentinel(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as td:
                path = Path(td) / "network_log_test.jsonl"
                q: asyncio.Queue = asyncio.Queue()
                task = asyncio.ensure_future(sf._capture_writer_task(q, path))
                rec = {"ts": "2026-09-04T12:00:00Z", "status": 200,
                       "contentType": "application/json",
                       "url": "https://www.sportybet.com/api/x",
                       "body": '{"ok": true}'}
                await q.put(rec)
                await q.put(None)
                await asyncio.wait_for(task, timeout=5)
                lines = path.read_text(encoding="utf-8").splitlines()
                self.assertEqual(len(lines), 1)
                parsed = json.loads(lines[0])
                self.assertEqual(set(parsed), {"ts", "status", "contentType",
                                               "url", "body"})
                self.assertEqual(parsed["body"], '{"ok": true}')

        asyncio.run(scenario())

    def test_path_shape(self):
        p = sf._capture_log_path()
        self.assertIn("api_discovery", str(p))
        self.assertTrue(p.name.startswith("network_log_"))
        self.assertTrue(p.name.endswith(".jsonl"))


class TestCliFlag(unittest.TestCase):
    def test_main_accepts_capture_network(self):
        import inspect
        sig = inspect.signature(sf.run_acquisition)
        self.assertIn("capture_network", sig.parameters)
        self.assertIs(sig.parameters["capture_network"].default, False)


if __name__ == "__main__":
    unittest.main(verbosity=2)
