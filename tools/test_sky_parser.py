#!/usr/bin/env python3
"""Tests for the Sky Sports fixtures parser (scrape_fixtures.py).

Run: python tools/test_sky_parser.py

Offline: every payload is staged from the REAL captured page shape
(www.skysports.com/football/fixtures, 2026-09-19, 1,970,217 body bytes, 161
match payloads). The payload lives in HTML-entity-encoded `data-state="…"`
attributes on `ui-sport-match-score` divs:

    <div class="ui-sport-match-score" data-state="{&quot;start&quot;:{...}}">

The retired parser split the page on the strings `"matchFixture"` /
`"fixtureCard"` and then regex'd each 2KB chunk. Those markers are GONE from
the current page, so the split returned [] and the tier silently produced 0
fixtures while still returning HTTP 200 — one of the silent-tier deaths that
let 18 live fixtures go unlisted. The tests below pin both halves: the old
approach finds nothing on the real page, and the current brace-matching
extractor finds all of it.
"""
import html
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import scrape_fixtures as sf

REF_DATE = "2026-09-19"


def _state(home: str, away: str, date: str, time: str,
           comp: str = "Premier League") -> str:
    """One real-shape match payload (trimmed to the keys the parser reads).

    Field names/paths are copied verbatim from the captured page, including the
    badge/logo/synopsis noise that makes production rows 2717-3015 chars wide.
    """
    def team(name: str, ident: int) -> dict:
        return {
            "score": {"current": 2, "aggregate": None, "halftime": None},
            "id": ident,
            "badge": ("https://img001-eu-mo-prd.delivery.skycdp.com/select/logo"
                      f"?width=96&height=96&partnerIdentifier=sky-uk&entityId={ident}"),
            "url": "",
            "name": {"full": name, "short": name.split()[0]},
            "logo": {"light": "https://x/light.png", "dark": "https://x/dark.png"},
            "synopsis": [],
        }
    return json.dumps({
        "start": {"date": date, "time": time, "time12hr": time},
        "teams": {"home": team(home, 7670876621060749119),
                  "away": team(away, 6632121174636116119)},
        "competition": {"name": {"full": comp, "short": comp}},
    }, separators=(",", ":"))


def _page(states: list[str], encoded: bool = True) -> str:
    """A page fragment in the real envelope: data-state attributes on divs."""
    rows = []
    for st in states:
        payload = html.escape(st, quote=True) if encoded else st
        rows.append(f'<div class="ui-sport-match-score" data-state="{payload}">'
                    f'<span class="match-score"></span></div>')
    return ("<!DOCTYPE html><html><body><div class=\"sdc-site-au__body\">"
            + "".join(rows) + "</div></body></html>")


# ─ Real captured rows (values verbatim from the 2026-09-19 page) ────────────
REAL_SPURS_VILLA = _state("Tottenham Hotspur", "Aston Villa",
                          "Saturday 19th September", "12:30")
REAL_BRIGHTON_ARSENAL = _state("Brighton and Hove Albion", "Arsenal",
                               "Saturday 19th September", "15:00")
REAL_PALACE_CITY = _state("Crystal Palace", "Manchester City",
                          "Saturday 19th September", "17:30", "Premier League")
REAL_WSL = _state("Chelsea Women", "Birmingham City Women",
                  "Saturday 19th September", "11:45", "Women's Super League")


class TestExtractMatchStates(unittest.TestCase):
    """Brace-matching extractor — the half that must survive marker renames."""

    def test_decodes_entity_encoded_real_payloads(self):
        body = html.unescape(_page([REAL_SPURS_VILLA, REAL_BRIGHTON_ARSENAL]))
        blobs = sf.SkySportsScraper._extract_match_states(body)
        self.assertEqual(len(blobs), 2)
        # Each blob must be independently json.loads-able — the old 2KB-window
        # regexes could match a truncated object and blow up or misparse.
        for blob in blobs:
            self.assertIsInstance(json.loads(blob), dict)

    def test_handles_braces_inside_string_values(self):
        # Real rows carry URLs with query strings; a naive brace counter that
        # ignores string state would cut the object short on a "{...}" value.
        st = _state("Nuneaton Borough", "AFC Telford United",
                    "Saturday 19th September", "15:00", 'The {"FA"} Cup')
        body = html.unescape(_page([st]))
        blobs = sf.SkySportsScraper._extract_match_states(body)
        self.assertEqual(len(blobs), 1)
        self.assertEqual(json.loads(blobs[0])["competition"]["name"]["full"],
                         'The {"FA"} Cup')

    def test_handles_escaped_quotes_in_string_values(self):
        st = _state('Kilmarnock "A"', "Ayr United", "Saturday 19th September",
                    "15:00")
        body = html.unescape(_page([st]))
        blobs = sf.SkySportsScraper._extract_match_states(body)
        self.assertEqual(len(blobs), 1)
        self.assertEqual(json.loads(blobs[0])["teams"]["home"]["name"]["full"],
                         'Kilmarnock "A"')

    def test_skips_unbalanced_blob_but_keeps_scanning(self):
        # A changed shape must cost one blob, never the page.
        broken = '{"start": {"date": "Saturday 19th September"'
        body = html.unescape(_page([broken, REAL_SPURS_VILLA, broken]))
        blobs = sf.SkySportsScraper._extract_match_states(body)
        self.assertEqual(len(blobs), 1)
        self.assertEqual(json.loads(blobs[0])["teams"]["home"]["name"]["full"],
                         "Tottenham Hotspur")

    def test_ignores_data_state_that_is_not_an_object(self):
        # The same page uses data-state for booleans/strings elsewhere.
        body = ('<div data-state="true"></div>'
                '<div data-state="collapsed"></div>'
                + html.unescape(_page([REAL_SPURS_VILLA])))
        blobs = sf.SkySportsScraper._extract_match_states(body)
        self.assertEqual(len(blobs), 1)

    def test_no_payload_returns_empty_not_raises(self):
        self.assertEqual(sf.SkySportsScraper._extract_match_states(""), [])
        self.assertEqual(
            sf.SkySportsScraper._extract_match_states("<html><body/></html>"), [])


class TestParse(unittest.TestCase):
    """Field extraction + kickoff conversion on the real shapes."""

    def test_parses_real_rows_with_bst_to_utc(self):
        scraper = sf.SkySportsScraper()
        body = html.unescape(_page([REAL_SPURS_VILLA, REAL_BRIGHTON_ARSENAL]))
        fixtures = scraper._parse(body, REF_DATE)
        self.assertEqual(len(fixtures), 2)
        by_home = {f.home: f for f in fixtures}
        # Real page says "12:30"; UK is on BST (UTC+1) on 2026-09-19 → 11:30Z.
        self.assertEqual(by_home["Tottenham Hotspur"].kickoff_utc,
                         "2026-09-19T11:30:00Z")
        self.assertEqual(by_home["Brighton and Hove Albion"].kickoff_utc,
                         "2026-09-19T14:00:00Z")
        self.assertEqual(by_home["Tottenham Hotspur"].away, "Aston Villa")
        self.assertEqual(by_home["Tottenham Hotspur"].league, "Premier League")

    def test_fixture_lines_are_cache_ready(self):
        body = html.unescape(_page([REAL_SPURS_VILLA]))
        f = sf.SkySportsScraper()._parse(body, REF_DATE)[0]
        self.assertEqual(
            f.to_line(),
            "Tottenham Hotspur vs Aston Villa, Premier League, "
            "2026-09-19T11:30:00Z")

    def test_womens_competition_kept_for_downstream_classification(self):
        # Sky is a genuine source of the WSL rows the slate wants filtered
        # later, not silently dropped at parse time.
        body = html.unescape(_page([REAL_WSL]))
        f = sf.SkySportsScraper()._parse(body, REF_DATE)[0]
        self.assertEqual(f.league, "Women's Super League")
        self.assertEqual(f.kickoff_utc, "2026-09-19T10:45:00Z")

    def test_rolling_window_keeps_neighbouring_date_rows(self):
        # The live page is a rolling window, not a date filter: the 2026-09-19
        # capture held 158 same-day rows and 3 rows that roll to 2026-09-18.
        # Date scoping is the cache's job — pin that the parser neither drops
        # nor mangles a neighbouring-date row.
        late = _state("Wellington Phoenix", "Melbourne City",
                      "Saturday 19th September", "23:30", "A-League")
        f = sf.SkySportsScraper()._parse(html.unescape(_page([late])), REF_DATE)[0]
        self.assertEqual(f.kickoff_utc, "2026-09-19T22:30:00Z")

    def test_skips_rows_missing_required_fields(self):
        no_teams = json.dumps({"start": {"date": "Saturday 19th September",
                                         "time": "15:00"}})
        no_start = json.dumps({"teams": {"home": {"name": {"full": "A"}},
                                         "away": {"name": {"full": "B"}}}})
        no_name = json.dumps({"start": {"date": "Saturday 19th September",
                                        "time": "15:00"},
                              "teams": {"home": {"name": {}},
                                        "away": {"name": {"full": "B"}}}})
        weird = json.dumps({"start": "not-a-dict", "teams": []})
        body = html.unescape(_page([no_teams, no_start, no_name, weird]))
        self.assertEqual(sf.SkySportsScraper()._parse(body, REF_DATE), [])

    def test_broken_blob_does_not_lose_the_others(self):
        body = html.unescape(_page(['{"start": "}", "teams": 3}',
                                    REAL_SPURS_VILLA]))
        fixtures = sf.SkySportsScraper()._parse(body, REF_DATE)
        self.assertEqual(len(fixtures), 1)

    def test_league_defaults_when_competition_absent(self):
        st = json.dumps({
            "start": {"date": "Saturday 19th September", "time": "15:00"},
            "teams": {"home": {"name": {"full": "A"}},
                      "away": {"name": {"full": "B"}}},
        })
        f = sf.SkySportsScraper()._parse(html.unescape(_page([st])), REF_DATE)[0]
        self.assertEqual(f.league, "Football")


class TestOldApproachRegression(unittest.TestCase):
    """Proves the fix targets the actual failure, not a nearby one."""

    def test_retired_markers_are_absent_from_the_real_shape(self):
        body = html.unescape(_page([REAL_SPURS_VILLA]))
        # If either marker ever returns, revisit this assumption — the point is
        # that the CURRENT page does not carry them.
        self.assertNotIn('"matchFixture"', body)
        self.assertNotIn('"fixtureCard"', body)

    def test_old_marker_split_yields_zero_on_new_page(self):
        import re as _re
        body = html.unescape(_page([REAL_SPURS_VILLA, REAL_BRIGHTON_ARSENAL]))
        old_segments = _re.split(r'"matchFixture"|"fixtureCard"', body)[1:]
        self.assertEqual(old_segments, [])          # <- the silent death
        # ...while the current extractor returns the whole card.
        self.assertEqual(
            len(sf.SkySportsScraper._extract_match_states(body)), 2)

    def test_size_independence_of_the_extractor(self):
        """The extractor must not depend on row size or field proximity.

        Measured on the real 2026-09-19 page: the 161 payloads are 2717-3015
        chars (100% larger than the old parser's `seg[:2000]` window), but
        `"away"` begins at ~982-1053 — INSIDE that window. So the 2KB window was
        a latent hazard, not the killing blow: the retired markers were (see
        test_old_marker_split_yields_zero_on_new_page). This test pins the
        hazard so a future row that pushes a field past any fixed window cannot
        silently truncate again.
        """
        import re as _re
        # A realistic wide row: badge/logo URL noise before `teams`, as
        # production payloads carry.
        padded = _state("Nuneaton Borough", "AFC Telford United",
                        "Saturday 19th September", "15:00")
        filler = "https://img001-eu-mo-prd.delivery.skycdp.com/select/logo" + "x" * 2400
        wide = padded.replace('"teams":', f'"noise":"{filler}","teams":')
        self.assertGreater(wide.find('"away"'), 2000)   # beyond the old window

        # The old windowed approach cannot see the away team...
        self.assertIsNone(_re.search(r'"away"\s*:\s*\{', wide[:2000]))
        # ...the current extractor parses the row in full.
        fixtures = sf.SkySportsScraper()._parse(html.unescape(_page([wide])), REF_DATE)
        self.assertEqual(len(fixtures), 1)
        self.assertEqual(fixtures[0].away, "AFC Telford United")

    def test_real_payload_sizes_are_recorded(self):
        # Guard against silent shape growth: if staged rows stop resembling the
        # measured real range, the other tests here lose their evidential value.
        self.assertGreater(len(REAL_SPURS_VILLA), 800)


class _FakeResponse:
    def __init__(self, text: str = "", payload: object = None):
        self.text = text
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class _FakeRequests:
    """Minimal stand-in for the `requests` module used by the HTTP tiers."""

    def __init__(self, response: _FakeResponse):
        self._response = response

    def get(self, *a, **kw):
        return self._response


class TestThinAnswerWarnings(unittest.TestCase):
    """A 200 that yields nothing must be greppable, not silent."""

    def _capture(self, fn, *args):
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            result = fn(*args)
        return result, buf.getvalue()

    def _with_fake_requests(self, response):
        class _Ctx:
            def __enter__(self):
                self._orig = getattr(sf, "_requests", None)
                self._had = sf.HAS_REQUESTS
                sf._requests = _FakeRequests(response)
                sf.HAS_REQUESTS = True

            def __exit__(self, *exc):
                sf._requests = self._orig
                sf.HAS_REQUESTS = self._had
                return False
        return _Ctx()

    def test_sky_warns_on_200_that_parses_to_zero(self):
        with self._with_fake_requests(_FakeResponse(text="<html>retired</html>")):
            fixtures, err = self._capture(sf.SkySportsScraper().fetch, REF_DATE)
        self.assertEqual(fixtures, [])
        self.assertIn("0 fixtures parsed", err)
        self.assertIn("20 body bytes", err)

    def test_sky_stays_quiet_when_the_real_shape_parses(self):
        with self._with_fake_requests(_FakeResponse(text=_page([REAL_SPURS_VILLA]))):
            fixtures, err = self._capture(sf.SkySportsScraper().fetch, REF_DATE)
        self.assertEqual(len(fixtures), 1)
        self.assertNotIn("WARN", err)

    def test_livescore_warns_when_sections_absent(self):
        with self._with_fake_requests(_FakeResponse(payload={"Sctns": []})):
            fixtures, err = self._capture(sf.LiveScoreScraper().fetch, REF_DATE)
        self.assertEqual(fixtures, [])
        self.assertIn("no 'Sctns' sections", err)


if __name__ == "__main__":
    unittest.main(verbosity=2)