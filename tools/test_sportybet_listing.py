#!/usr/bin/env python3
"""Tests for the SportyBet listing pagination core (scrape_fixtures.py).

Run: python tools/test_sportybet_listing.py
Fully offline: every fixture payload is staged from the REAL captured shapes in
.tmp/api_cache (96 pcUpcomingEvents payloads) and
.tmp/api_discovery/network_log_20260904_114604.jsonl — pageSize=100 pages carry
~100 events across ~47 tournaments, and totalNum (330-485 for the today card)
counts EVENTS, not tournaments. The old code compared a tournament count
against that event total and never requested page 1 at all, which is exactly
why 36 live fixtures (Trabzonspor v Galatasaray, River Plate v Huracan, Luzern
v Grasshopper …) were missing from the 2026-09-19 sidecar.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import scrape_fixtures as sf

TODAY = "2026-09-19"
OTHER_DAY = "2026-09-20"


def _ev(i: int, ts_ms: int, market_count: int = 90) -> dict:
    """One event shaped like the captured pcUpcomingEvents rows."""
    return {
        "eventId": f"sr:match:{70000000 + i}",
        "homeTeamName": f"Home Team {i}",
        "awayTeamName": f"Away Team {i}",
        "estimateStartTime": ts_ms,
        "totalMarketSize": market_count,
    }


def _page(page_num: int, n_events: int, total_num: int, day: str = TODAY) -> dict:
    """One listing page shaped like the real captured payloads.

    Real shape (api_cache d9c4627e…): {"bizCode","message","data":{…}} with
    tournaments split ~47 per 100 events (~2.1 events/tournament) — so a
    tournaments count is meaningless as a progress unit (the old code's bug).
    """
    from datetime import datetime, timezone

    base = datetime.fromisoformat(f"{day}T13:00:00+00:00").timestamp() * 1000
    tournaments = []
    remaining = n_events
    t = 0
    while remaining > 0:
        take = min(2, remaining)  # real payloads average ~2.1 events/tournament
        tournaments.append({
            "id": f"sr:tournament:{900 + t}",
            "name": f"League {t}",
            "events": [_ev(page_num * 1000 + t * 10 + j, int(base) + j * 3_600_000)
                       for j in range(take)],
        })
        remaining -= take
        t += 1
    return {"bizCode": 10000, "message": "0#0", "data": {
        "totalNum": total_num, "tournaments": tournaments,
    }}


class TestPaginationRule(unittest.TestCase):
    def test_starts_at_page_1(self):
        # THE regression: the old loop began at page 2 and treated the SPA's
        # response (a different query window) as its page 1.
        self.assertEqual(sf.sportybet_next_page(0, 0, 0), 1)

    def test_full_card_walk_by_events(self):
        # totalNum=330 → ceil(330/100)=4 pages + 2 spare; the walk must stop at
        # the API's own event total, not after a tournament-count threshold.
        self.assertEqual(sf.sportybet_max_pages(330), 6)
        seq = []
        total, fetched, pages = 330, 0, 0
        while True:
            nxt = sf.sportybet_next_page(total, fetched, pages)
            if nxt is None:
                break
            seq.append(nxt)
            pages = nxt
            fetched += 100  # each page returns 100 events
        self.assertEqual(seq, [1, 2, 3, 4])  # stop once fetched(400) >= total(330)

    def test_stops_when_events_reach_total(self):
        self.assertIsNone(sf.sportybet_next_page(330, 330, 4))
        self.assertIsNone(sf.sportybet_next_page(330, 400, 4))

    def test_unknown_total_uses_short_page_rule(self):
        # totalNum missing → the budget opens to the hard cap and the walk ends
        # via the short-page rule (a short page means no more results).
        self.assertEqual(sf.sportybet_max_pages(0), sf.SPORTYBET_MAX_PAGES_HARD_CAP)
        self.assertEqual(sf.sportybet_next_page(0, 100, 1), 2)
        self.assertIsNone(sf.sportybet_next_page(0, 30, 1))  # short page → stop

    def test_hard_cap_bounds_the_walk(self):
        # A totalNum of 100000 (bogus/growing) must not walk forever.
        self.assertEqual(sf.sportybet_max_pages(100000), sf.SPORTYBET_MAX_PAGES_HARD_CAP)
        seq, total, fetched, pages = [], 100000, 0, 0
        while True:
            nxt = sf.sportybet_next_page(total, fetched, pages)
            if nxt is None:
                break
            seq.append(nxt)
            pages = nxt
            fetched += 100
        self.assertEqual(len(seq), sf.SPORTYBET_MAX_PAGES_HARD_CAP)


class TestPayloadHelpers(unittest.TestCase):
    def test_total_from_raw_http_shape(self):
        self.assertEqual(sf.sportybet_listing_total(_page(1, 94, 330)), 330)

    def test_total_from_cache_wrapper_shape(self):
        # api_cache files wrap the raw shape: {"_t","url","data":{raw}}.
        wrapped = {"_t": 1788528265.375, "url": "https://www.sportybet.com/api/…",
                   "data": {"bizCode": 10000, "message": "0#0",
                            "data": {"totalNum": 29, "tournaments": []}}}
        self.assertEqual(sf.sportybet_listing_total(wrapped), 29)

    def test_total_missing_is_zero(self):
        for junk in (None, {}, {"data": {}}, {"data": {"totalNum": "abc"}}, "nope"):
            self.assertEqual(sf.sportybet_listing_total(junk), 0)

    def test_page_event_count_counts_events_not_tournaments(self):
        # 47 tournaments × 2 events = 94 events; the old code counted 47.
        p = _page(1, 94, 330)
        self.assertEqual(sf.sportybet_page_event_count(p), 94)
        self.assertEqual(len(p["data"]["tournaments"]), 47)


class TestListingParse(unittest.TestCase):
    def test_parses_events_across_tournaments(self):
        pages = [_page(1, 94, 330), _page(2, 94, 330)]
        records, tel = sf.sportybet_parse_listing_pages(pages, TODAY)
        self.assertEqual(len(records), 188)
        self.assertEqual(tel["eventsForDate"], 188)
        self.assertEqual(tel["eventsAcrossPages"], 188)
        self.assertEqual(tel["pages"], 2)
        # league + leagueId must ride along (sidecar disambiguation keys)
        rec = records[0]
        for k in ("eventId", "home", "away", "league", "leagueId", "kickoff_utc",
                  "marketCount"):
            self.assertIn(k, rec)

    def test_date_filter_keeps_only_requested_day(self):
        pages = [_page(1, 94, 330, day=OTHER_DAY), _page(2, 94, 330, day=TODAY)]
        records, tel = sf.sportybet_parse_listing_pages(pages, TODAY)
        self.assertEqual(len(records), 94)
        self.assertEqual(tel["otherDatesSkipped"], 94)
        self.assertEqual(tel["eventsForDate"], 94)

    def test_dedupe_by_event_id_and_key(self):
        p = _page(1, 94, 330)
        records, tel = sf.sportybet_parse_listing_pages([p, p], TODAY)
        self.assertEqual(len(records), 94)
        self.assertEqual(tel["duplicatesSkipped"], 94)

    def test_malformed_events_are_counted_not_fatal(self):
        p = _page(1, 10, 10)
        p["data"]["tournaments"][0]["events"].append({"eventId": "x"})  # no teams/time
        p["data"]["tournaments"][0]["events"].append("not-a-dict")
        records, tel = sf.sportybet_parse_listing_pages([p], TODAY)
        self.assertEqual(len(records), 10)
        self.assertEqual(tel["malformedSkipped"], 2)

    def test_srl_virtual_events_never_enter_the_sidecar(self):
        p = _page(1, 4, 4)
        p["data"]["tournaments"][0]["events"][0] = {
            **p["data"]["tournaments"][0]["events"][0],
            "homeTeamName": "Simulated Reality League",
        }
        records, tel = sf.sportybet_parse_listing_pages([p], TODAY)
        self.assertEqual(len(records), 3)
        self.assertEqual(tel["malformedSkipped"], 1)  # dropped by the SRL gate


class TestCoverage(unittest.TestCase):
    def test_coverage_block_math(self):
        _, tel = sf.sportybet_parse_listing_pages([_page(1, 94, 330)], TODAY)
        cov = sf.sportybet_coverage(tel, 330)
        self.assertEqual(cov["apiTotalNum"], 330)
        self.assertEqual(cov["eventsForDate"], 94)
        self.assertEqual(cov["coveragePct"], 28.5)  # the honest partial-card signal
        self.assertEqual(cov["pages"], 1)

    def test_coverage_honest_when_total_unknown(self):
        cov = sf.sportybet_coverage({"eventsForDate": 108}, 0)
        self.assertIsNone(cov["coveragePct"])
        self.assertEqual(cov["apiTotalNum"], 0)


class TestCrossSourceMerge(unittest.TestCase):
    def test_merge_unions_and_prefers_primary(self):
        a = {"eventId": "1", "home": "A", "away": "B", "kickoff_utc": "2026-09-19T13:00:00Z",
             "odds": {"1x2": "1.9"}}
        b = {"eventId": "2", "home": "C", "away": "D", "kickoff_utc": "2026-09-19T15:00:00Z"}
        dup = {"eventId": "1", "home": "A", "away": "B",
               "kickoff_utc": "2026-09-19T13:00:00Z", "odds": None}
        merged = sf.merge_sportybet_events([a], [dup, b])
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[0]["eventId"], "1")
        self.assertEqual(merged[0]["odds"], {"1x2": "1.9"})  # primary wins
        self.assertEqual(merged[1]["eventId"], "2")

    def test_merge_dedupes_by_key_when_ids_differ(self):
        a = {"eventId": "1", "home": "A", "away": "B", "kickoff_utc": "2026-09-19T13:00:00Z"}
        b = {"eventId": "2", "home": "A", "away": "B", "kickoff_utc": "2026-09-19T13:00:00Z"}
        self.assertEqual(len(sf.merge_sportybet_events([a], [b])), 1)

    def test_merge_skips_malformed(self):
        merged = sf.merge_sportybet_events(["junk", None], [{"eventId": "3"}])
        self.assertEqual([m["eventId"] for m in merged], ["3"])


class TestSidecarCoverageBlock(unittest.TestCase):
    def test_http_total_upgrades_browser_total(self):
        cov = sf.sidecar_coverage_block(
            events=[{"odds": None, "stats": None}] * 3 + [{"odds": {"1x2": "2.1"}, "stats": None}],
            browser_coverage={"apiTotalNum": 330, "eventsForDate": 108, "pages": 5},
            http_total=347,
            http_events=20,
        )
        self.assertEqual(cov["apiTotalNum"], 347)   # the browser path under-reported
        self.assertEqual(cov["httpMergedEvents"], 20)
        self.assertEqual(cov["enriched"], 1)
        self.assertEqual(cov["enrichedPct"], 25.0)
        self.assertEqual(cov["coveragePct"], 1.2)   # 4 events of 347

    def test_enriched_fraction_is_visible(self):
        events = [{"odds": None, "stats": None}, {"odds": {"1x2": "2"}, "stats": {}}]
        cov = sf.sidecar_coverage_block(events, None, 0, 0)
        self.assertEqual(cov["enriched"], 1)
        self.assertEqual(cov["enrichedPct"], 50.0)
        self.assertIsNone(cov["coveragePct"])  # no apiTotal → honest unknown


class TestScraperWiring(unittest.TestCase):
    """The scraper must use the shared helpers — the old bespoke loop is retired."""

    def test_scraper_body_uses_shared_pagination(self):
        src = Path(sf.__file__).read_text(encoding="utf-8")
        cls = src[src.index("class SportyBetScraper"):
                  src.index("# ── WhoScored scraper")]
        # the old broken lines must be gone from the scraper body
        self.assertNotIn("while fetched < total and page_num <= 10", cls)
        self.assertNotIn('fetched = len(first.get("data", {}).get("tournaments", []))', cls)
        self.assertNotIn("page_num = 2", cls)
        self.assertNotIn("page_num_sw = 2", cls)
        # and the shared pagination rule must be in use
        self.assertIn("sportybet_next_page(", cls)
        self.assertIn("sportybet_parse_listing_pages(", cls)

    def test_sidecar_writer_takes_coverage(self):
        import inspect
        sig = inspect.signature(sf.write_sportybet_sidecar)
        self.assertIn("coverage", sig.parameters)
        self.assertIs(sig.parameters["coverage"].default, None)

    def test_run_acquisition_merges_http_listing(self):
        src = Path(sf.__file__).read_text(encoding="utf-8")
        fn = src[src.index("def run_acquisition("):src.index("def main()")]
        self.assertIn("_sportybet_http_listing_events", fn)
        self.assertIn("merge_sportybet_events", fn)
        self.assertIn("sidecar_coverage_block", fn)
        self.assertIn("ORACLE_SPORTYBET_HTTP_MERGE", fn)

    def test_enrich_budget_is_tunable_and_ordered(self):
        src = Path(sf.__file__).read_text(encoding="utf-8")
        fn = src[src.index("def enrich_sportybet_events("):
                 src.index("def sportybet_parse_listing_pages(")]
        self.assertIn("ORACLE_ENRICH_BUDGET_SEC", fn)
        # submission order is value-ordered, but the index pairing is preserved
        self.assertIn("ordered_idx = sorted(range(len(events)), key=_prio)", fn)
        self.assertIn("pool.submit(_worker, events[i]): i", fn)


if __name__ == "__main__":
    unittest.main(verbosity=2)