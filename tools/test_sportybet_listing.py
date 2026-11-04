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
        self.assertEqual(tel["malformedSkipped"], 1)        # the non-dict row
        self.assertEqual(tel["noIdentitySkipped"], 1)      # [2026-10-23] cause named

    def test_srl_virtual_events_never_enter_the_sidecar(self):
        p = _page(1, 4, 4)
        p["data"]["tournaments"][0]["events"][0] = {
            **p["data"]["tournaments"][0]["events"][0],
            "homeTeamName": "Simulated Reality League",
        }
        records, tel = sf.sportybet_parse_listing_pages([p], TODAY)
        self.assertEqual(len(records), 3)
        # [2026-10-23 audit] A banned feed is not a broken record: it gets its own
        # counter so a 14%-short coverage line can be read for what it is.
        self.assertEqual(tel["srlVirtualSkipped"], 1)
        self.assertEqual(tel["malformedSkipped"], 0)
        cov = sf.sportybet_coverage(tel, 4)
        self.assertEqual(cov["srlVirtualSkipped"], 1)
        self.assertEqual(cov["coveragePct"], 75.0)
        self.assertEqual(cov["coveragePctBannedFeedRemoved"], 100.0)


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
        # eventsForDate is the MERGED card, not the browser's stale pre-merge 108
        self.assertEqual(cov["eventsForDate"], 4)
        self.assertEqual(cov["coveragePct"], 1.2)   # 4 events of 347

    def test_enriched_fraction_is_visible(self):
        events = [{"odds": None, "stats": None}, {"odds": {"1x2": "2"}, "stats": {}}]
        cov = sf.sidecar_coverage_block(events, None, 0, 0)
        self.assertEqual(cov["enriched"], 1)
        self.assertEqual(cov["enrichedPct"], 50.0)
        self.assertIsNone(cov["coveragePct"])  # no apiTotal → honest unknown

    def test_coverage_pct_never_exceeds_100(self):
        # Live 2026-09-19 integration finding: the merged card unions three
        # sweeps with different windows while apiTotalNum counts only the
        # primary one, so the raw ratio read "102.0%". Must clamp.
        events = [{"odds": None, "stats": None}] * 260
        cov = sf.sidecar_coverage_block(events, {"apiTotalNum": 255}, 255, 255)
        self.assertEqual(cov["coveragePct"], 100.0)
        self.assertEqual(cov["apiTotalNum"], 255)
        self.assertEqual(cov["eventsForDate"], 260)

    def test_coverage_block_is_self_consistent(self):
        # eventsForDate must always describe the same list coveragePct divides.
        events = [{"odds": {"1x2": "2"}, "stats": {}}] * 40
        cov = sf.sidecar_coverage_block(events, {"eventsForDate": 7}, 0, 0)
        self.assertEqual(cov["eventsForDate"], 40)
        self.assertEqual(cov["enrichedPct"], 100.0)


class TestAcquisitionStatus(unittest.TestCase):
    """[2026-11-03 zero-fixture outage] "could not look" vs "looked, empty".

    Live evidence: 06:12 WAT that morning every source was unreachable
    (ERR_INTERNET_DISCONNECTED / getaddrinfo failed), the sweep walked 0 pages,
    and the sidecar was written as a plain zero-fixture card. Downstream read
    that as a legitimate empty day, stamped `no-fixtures`, and went quiet.
    Four hours later the same scrape returned 172 events, pages=4,
    apiTotalNum=181 — so the two states are distinguishable, and must be.
    """

    def test_events_mean_ok(self):
        self.assertEqual(sf.acquisition_status(True, 4, 181), "ok")

    def test_zero_pages_means_unreachable(self):
        # The 2026-11-03 06:12 shape: nothing read, apiTotalNum unknown.
        self.assertEqual(sf.acquisition_status(False, 0, 0), "unreachable")

    def test_pages_but_total_means_merge_failure_is_retryable(self):
        # The API said fixtures exist and the pages parsed, yet the card is
        # empty — a delivery failure, not an empty day.
        self.assertEqual(sf.acquisition_status(False, 3, 195), "unreachable")

    def test_pages_and_zero_total_means_genuinely_empty(self):
        self.assertEqual(sf.acquisition_status(False, 3, 0), "empty")

    def test_an_empty_terminating_page_still_proves_we_reached_the_source(self):
        # [review catch] `pages` counts only pages that CARRIED events, so a
        # genuinely empty day (page 1 answers with zero tournaments) reports
        # pages=0 — the same numbers as a dead socket. `pages_reached` is the
        # successful-HTTP-read counter that breaks the tie; without it the fix
        # would mislabel every real empty day as an outage and re-scrape all day.
        self.assertEqual(sf.acquisition_status(False, 0, 0), "unreachable")
        self.assertEqual(sf.acquisition_status(False, 0, 0, 1), "empty")

    def test_browser_pages_count_when_the_http_merge_is_off(self):
        # ORACLE_SPORTYBET_HTTP_MERGE=off skips the browserless sweep, so every
        # http counter is 0 even on a healthy day. The Chromium crawl's parsed
        # pages are then the only "the source answered" evidence.
        self.assertEqual(sf.acquisition_status(False, 0, 0, 0, 7), "empty")

    def test_coverage_block_stamps_status_and_pages(self):
        cov = sf.sidecar_coverage_block([], None, 0, 0, 0)
        self.assertEqual(cov["acquisitionStatus"], "unreachable")
        self.assertEqual(cov["httpPages"], 0)
        self.assertEqual(cov["httpPagesReached"], 0)

        healthy = sf.sidecar_coverage_block(
            [{"odds": None, "stats": None}], None, 181, 172, 4, 5
        )
        self.assertEqual(healthy["acquisitionStatus"], "ok")
        self.assertEqual(healthy["httpPages"], 4)
        self.assertEqual(healthy["httpPagesReached"], 5)

        # A genuine empty day stays honest: pages walked, API total zero.
        empty = sf.sidecar_coverage_block([], {"apiTotalNum": 0}, 0, 0, 3, 4)
        self.assertEqual(empty["acquisitionStatus"], "empty")

        # Same empty day, but the browserless sweep only read the terminating
        # empty page (pages=0, pagesReached=1).
        empty_http = sf.sidecar_coverage_block([], {"apiTotalNum": 0}, 0, 0, 0, 1)
        self.assertEqual(empty_http["acquisitionStatus"], "empty")

        # Merge off: only Chromium pages exist.
        merge_off = sf.sidecar_coverage_block([], {"apiTotalNum": 0, "pages": 7}, 0, 0, 0, 0)
        self.assertEqual(merge_off["acquisitionStatus"], "empty")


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


class TestFetchListingTelemetry(unittest.TestCase):
    """fetch_sportybet_api.fetch_listing must expose the same coverage evidence
    the Chromium path produces, from the shared pagination helpers."""

    def _api(self):
        sys.path.insert(0, str(Path(sf.__file__).resolve().parent))
        import fetch_sportybet_api as fsa
        return fsa

    def test_listing_parses_to_records_and_telemetry(self):
        pages = [_page(1, 100, 330), _page(2, 100, 330)]
        records, telemetry = sf.sportybet_parse_listing_pages(pages, TODAY)
        self.assertEqual(telemetry["apiTotalNum"], 330)
        self.assertEqual(telemetry["pages"], 2)
        self.assertEqual(telemetry["eventsAcrossPages"], 200)
        # eventsForDate counts only rows whose kickoff lands on date_str; the
        # staged pages start 13:00Z and step hourly, so today's slice is what
        # survives the filter — never more than what was fetched.
        self.assertLessEqual(telemetry["eventsForDate"], 200)
        self.assertEqual(len(records), telemetry["eventsForDate"])

    def test_api_total_from_first_page_that_has_one(self):
        pages = [{"data": {}}, _page(1, 10, 77)]
        _, telemetry = sf.sportybet_parse_listing_pages(pages, TODAY)
        self.assertEqual(telemetry["apiTotalNum"], 77)

    def test_fetch_listing_signature_keeps_list_return(self):
        import inspect
        fsa = self._api()
        sig = inspect.signature(fsa.fetch_listing)
        self.assertIs(sig.parameters["with_telemetry"].default, False)
        self.assertIn("telemetry", fsa.fetch_listing.__doc__)

    def test_fetch_listing_walks_shared_rule_offline(self):
        # Drive the real fetch_listing against staged payloads by patching its
        # two network seams (api_get_json + time.sleep) — proves page 1 IS
        # requested and that the walk length follows the shared rule.
        import inspect
        from unittest import mock
        fsa = self._api()
        asked: list[int] = []

        def fake_get(url, use_cache=True, cache_ttl=300.0):
            page = int(url.split("pageNum=")[1].split("&")[0])
            asked.append(page)
            return _page(page, 100, 330)

        with mock.patch.object(fsa, "api_get_json", side_effect=fake_get), \
             mock.patch.object(fsa.time, "sleep", lambda *_: None), \
             mock.patch.object(fsa.dns_bootstrap, "ensure", lambda *a, **k: {}):
            records, telemetry = fsa.fetch_listing(
                TODAY, use_cache=False, with_telemetry=True)

        self.assertEqual(asked[0], 1)            # THE regression: page 1 first
        self.assertIn(1, asked)
        self.assertGreaterEqual(telemetry["pages"], 3)
        self.assertEqual(telemetry["apiTotalNum"], 330)
        self.assertLessEqual(len(records), telemetry["eventsForDate"])
        # sanity: the function really read the shared docstring'd seam
        self.assertIn("with_telemetry", inspect.getsource(fsa.fetch_listing))


class TestHttpListingFailureShape(unittest.TestCase):
    def test_a_failed_listing_fetch_still_returns_the_four_values_callers_unpack(self):
        """Taken over from the 11-04 zero-fixture hotfix: the failure branch returned three values while the caller unpacks four."""
        from unittest import mock
        import fetch_sportybet_api as fsa
        with mock.patch.object(fsa, "fetch_listing", side_effect=RuntimeError("dns down")):
            out = sf._sportybet_http_listing_events(TODAY, quiet=True)
        self.assertEqual(out, ([], 0, 0, 0))


if __name__ == "__main__":
    unittest.main(verbosity=2)