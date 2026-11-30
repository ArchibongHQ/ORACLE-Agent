"""scrape_fixtures.py — populate .tmp/fixtures/today.txt from multiple sources.

Also writes .tmp/fixtures/sportybet_today.json (SportyBet event sidecar with
market counts) — consumed by packages/runtime/src/selectFixtures.ts to gate the
pre-analysis fixture selection.

Sources (in order):
  ESPN JSON API   — 16 ORACLE leagues, stdlib urllib, no key
  Sky Sports HTML — HTML-entity-encoded JSON, requires requests
  BBC Sport       — Playwright headless browser (client-side rendered)
  Flashscore      — Playwright headless browser
  LiveScore       — Playwright headless browser
  365Scores       — Playwright headless browser
  OneFootball     — Playwright headless browser
  BetExplorer     — Playwright headless browser
  SportyBet       — Playwright headless browser
  WhoScored       — Playwright headless browser (Cloudflare-blocked, returns [])

Usage:
    python tools/scrape_fixtures.py                   # scrape today (UTC)
    python tools/scrape_fixtures.py --date 2026-06-10 # specific date
    python tools/scrape_fixtures.py --dry-run          # print without writing
    python tools/scrape_fixtures.py --quiet            # suppress output
    python tools/scrape_fixtures.py --no-playwright    # skip all Playwright scrapers
"""
from __future__ import annotations

import argparse
import asyncio
import html
import json
import os
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Callable, Optional

# [2026-09-05 Phase 8] SRL/virtual + youth/reserve/women exclusion at SCRAPE
# time. These mirror packages/runtime/src/srlPatterns.ts's SRL_VIRTUAL_RE and
# YOUTH_RESERVE_WOMEN_RE (and tools/acquire_daily.py's _SRL_VIRTUAL_RE /
# _YOUTH_RESERVE_WOMEN_RE) — TOKEN-anchored so real clubs whose names CONTAIN
# "esport" (Desportivo Aves, Esporte Clube Bahia, Desportivo Brasil) are NOT
# misclassified as e-sports. The TS/Python parity test asserts the three
# sources stay byte-equivalent.
_SRL_VIRTUAL_RE = re.compile(
    r"simulated\s*reality|\bsrl\b|\be-?soccer\b|\besports?\b|virtual\s*(football|soccer|sport)?",
    re.IGNORECASE,
)
_YOUTH_RESERVE_WOMEN_RE = re.compile(
    r"\b(u\d{1,2}|u-\d{1,2}|youth|junior|juniors|reserves?|reservas?|reservisten?\b|b[\s-]?team|women|womens|wom[ae]n|ladies|femenino|feminino|da[mv]s|sa[mv]\b)",
    re.IGNORECASE,
)

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

try:
    import requests as _requests
    HAS_REQUESTS = True
except ImportError:
    HAS_REQUESTS = False

try:
    from playwright.async_api import async_playwright, BrowserContext, Page
    HAS_PLAYWRIGHT = True
except ImportError:
    HAS_PLAYWRIGHT = False

# [2026-11-09] Sibling tools are top-level modules; make them importable under
# `python -m tools.scrape_fixtures` as well as `python tools/scrape_fixtures.py`.
_TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

import dns_bootstrap  # local-resolver outage heal — see tools/dns_bootstrap.py docstring
from atomic_io import atomic_replace_with_retry  # WinError 32 lock-resilient os.replace

# ── Config ────────────────────────────────────────────────────────────────────

ROOT = Path(__file__).resolve().parent.parent
FIXTURE_CACHE = ROOT / ".tmp" / "fixtures" / "today.txt"
# SportyBet sidecar — consumed by packages/runtime/src/selectFixtures.ts to gate
# the pre-analysis fixture selection (membership + market depth).
SPORTYBET_SIDECAR = ROOT / ".tmp" / "fixtures" / "sportybet_today.json"
# [2026-11-09] Test/staging override so a scrape run outside production never
# overwrites the live sidecar. `--out` and ORACLE_SIDECAR_PATH are equivalent;
# today.txt is written next to the sidecar when overridden. Default unchanged.
SIDECAR_ENV = "ORACLE_SIDECAR_PATH"


def apply_sidecar_override(path: "str | Path | None") -> None:
    """Point SPORTYBET_SIDECAR (+ FIXTURE_CACHE beside it) at `path`. No-op if falsy.

    Also exported via the env var so any other copy of this module imported in
    the same process (e.g. `import scrape_fixtures as sf` from tools/) agrees.
    """
    global SPORTYBET_SIDECAR, FIXTURE_CACHE
    if not path or not str(path).strip():
        return
    p = Path(str(path).strip()).expanduser().resolve()
    SPORTYBET_SIDECAR = p
    FIXTURE_CACHE = p.parent / "today.txt"
    os.environ[SIDECAR_ENV] = str(p)


apply_sidecar_override(os.environ.get(SIDECAR_ENV))

ESPN_LEAGUE_MAP: dict[str, str] = {
    # [2026-09-19] Seven slugs were REMOVED here because they do not exist in
    # ESPN's soccer catalog and could therefore never return a fixture —
    # they only produced a permanent `HTTP Error 400: Bad Request` WARN on
    # every run, which is exactly the kind of standing noise that hides a real
    # tier failure (see the Sky parser repair in this file for how that ends).
    #   removed: isl.1 (Urvalsdeild), che.1 (Swiss Super League),
    #            far.cup (Faroe Islands Cup), ltu.cup (Lithuanian Cup),
    #            est.cup (Estonian Cup), qat.1 (Qatar Stars League),
    #            usa.3 (USL League Two)
    # Evidence: the full catalog is
    #   https://sports.core.api.espn.com/v2/sports/soccer/leagues?limit=500
    # (219 leagues on 2026-09-19). None of the seven appear in it under any
    # spelling, and ESPN carries no Iceland / Switzerland / Qatar / Faroe /
    # Lithuania / Estonia league at all. `usa.usl.l2` does not exist either —
    # ESPN has usa.usl.1 (Championship) and usa.usl.l1 (League One) only, so
    # usa.3 was pointing at a competition ESPN does not serve. Those fixtures
    # still reach the slate through SportyBet / LiveScore / the browser tiers,
    # so nothing is lost by dropping the dead entries here.
    # Adding NEW competitions (e.g. swe.1 Allsvenskan, aut.1 Bundesliga, which
    # ARE in ESPN's catalog and do return events) is a coverage decision for
    # the owner, not a bug fix — deliberately not bundled in here.
    #
    # ── Europe (top flights) ──────────────────────────────────────────────────
    "eng.1":            "Premier League",
    "eng.2":            "Championship",
    "esp.1":            "La Liga",
    "ger.1":            "Bundesliga",
    "ita.1":            "Serie A",
    "fra.1":            "Ligue 1",
    "ned.1":            "Eredivisie",
    "por.1":            "Primeira Liga",
    "bel.1":            "Belgian Pro League",
    "sco.1":            "Scottish Premiership",
    "nor.1":            "Eliteserien",
    "den.1":            "Danish Superliga",
    # ── Europe (lower divisions) ──────────────────────────────────────────────
    "ger.2":            "2. Bundesliga",
    "ned.2":            "Eerste Divisie",
    "nor.2":            "OBOS-ligaen",
    "den.2":            "Danish 1. Division",
    # ── Asia / Oceania / Middle East ──────────────────────────────────────────
    "sgp.1":            "Singapore Premier League",
    "mys.1":            "Malaysia Super League",
    # ── The Americas ─────────────────────────────────────────────────────────
    "usa.1":            "MLS",
    "bol.1":            "Bolivia Primera Division",
    "mex.1":            "Liga MX",
    "bra.1":            "Brazilian Serie A",
    "bra.2":            "Brazilian Serie B",
    "arg.1":            "Argentine Primera Division",
    # ── Europe (continental / global) ────────────────────────────────────────
    "uefa.champions":   "Champions League",
    "uefa.europa":      "Europa League",
    "uefa.europa.conf": "Conference League",
    "jpn.1":            "J League",
    "fifa.world":       "FIFA World Cup",
}

_SUFFIX_RE = re.compile(
    r"\b(fc|afc|sc|cf|ac|as|ss|ssc|sv|bk|if|cd|ud|fk|hfc|bsc|rsc|vfb|rb)\b"
)
_NONALNUM_RE = re.compile(r"[^a-z0-9\s]")
_WS_RE = re.compile(r"\s+")

# Country/team aliases for cross-source dedup now live in the shared module
# (audit M2-1) — TEAM_ALIASES is a superset of the old _COUNTRY_ALIASES and
# also canonicalises club-name variants across sources.
try:
    from lib.team_names import TEAM_ALIASES as _COUNTRY_ALIASES
except ImportError:  # repo root on sys.path instead of tools/
    from tools.lib.team_names import TEAM_ALIASES as _COUNTRY_ALIASES

# PR-25 item 2: referee cards-rate normaliser (compute_referee_cards.py) —
# needed to key from a referee's full name (fetch_referee_assignments.py's
# premierleague.com scrape) into the lake's abbreviated-name cards rates.
try:
    from compute_referee_cards import (is_person_name as _is_person_name,
                                       league_for_tournament as _league_for_tournament,
                                       normalise_referee as _normalise_referee)
except ImportError:  # repo root on sys.path instead of tools/
    from tools.compute_referee_cards import (is_person_name as _is_person_name,
                                             league_for_tournament as _league_for_tournament,
                                             normalise_referee as _normalise_referee)

# Women/U-age suffix patterns stripped before dedup
_WOMEN_RE = re.compile(r"\s+(women|w|ladies)$", re.IGNORECASE)
_AGE_RE   = re.compile(r"\s+u\d{2}$", re.IGNORECASE)

_CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/125.0.0.0 Safari/537.36"
)

# ── Data class ────────────────────────────────────────────────────────────────

@dataclass
class Fixture:
    home: str
    away: str
    league: str
    kickoff_utc: str  # ISO-8601 UTC, e.g. "2026-06-07T15:00:00Z"

    def to_line(self) -> str:
        # Guard: collapse any newlines that slipped through source-level cleaning
        home   = " ".join(self.home.split())
        away   = " ".join(self.away.split())
        league = " ".join(self.league.split())
        return f"{home} vs {away}, {league}, {self.kickoff_utc}"


# ── Shared helpers ────────────────────────────────────────────────────────────

def normalise(name: str) -> str:
    s = name.lower().strip()
    # Canonicalise Women/W/Ladies → single "w" token (keeps gender in dedup key)
    s = _WOMEN_RE.sub(" w", s)
    # Strip U-age suffixes (U21/U19 etc — same match reported with and without)
    s = _AGE_RE.sub("", s)
    # Apply country aliases (with and without trailing " w")
    if s.endswith(" w"):
        base = s[:-2].strip()
        s = _COUNTRY_ALIASES.get(base, base) + " w"
    else:
        s = _COUNTRY_ALIASES.get(s, s)
    s = _SUFFIX_RE.sub("", s)
    s = _NONALNUM_RE.sub("", s)
    s = _WS_RE.sub(" ", s).strip()
    return s


_KNOWN_ACRONYMS = re.compile(
    r"\b(USL|UEFA|FIFA|NPL|GFA|MLS|USL|RFEF|AFC|CAF|CONMEBOL|CONCACAF|OFC|ASEAN|EAFF)\b",
    re.IGNORECASE,
)

def _clean_league(raw: str) -> str:
    """Sanitise a raw league string: collapse whitespace/newlines, strip junk prefixes."""
    s = re.sub(r"[\r\n\t]+", " ", raw)
    s = _WS_RE.sub(" ", s).strip()
    # Strip leading "- " artifact (BetExplorer league headers with missing parent)
    s = re.sub(r"^[-–]\s*", "", s).strip()
    # Title-case ALL-CAPS strings, then restore known acronyms to uppercase
    if s == s.upper() and len(s) > 3:
        s = s.title()
        s = _KNOWN_ACRONYMS.sub(lambda m: m.group().upper(), s)
    return s or "Football"


def dedup_key(home: str, away: str, kickoff_utc: str) -> str:
    return f"{normalise(home)}_vs_{normalise(away)}_{kickoff_utc[:10]}"


def _warn(msg: str) -> None:
    print(f"[scrape] WARN: {msg}", file=sys.stderr)


def _utc_today() -> str:
    return datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")


#: [2026-10-22 00:05-WAT incident] WAT is UTC+1 with no DST, so for the first
#: hour of every WAT day the UTC date is still YESTERDAY. The 00:05 WAT daily
#: chain ran at 23:05Z and this module keyed "today" off UTC, so it scraped
#: 2026-10-21's dying card (3 events vs an API total of 7) while every consumer
#: downstream — the worker's `watDateString`, `dt=` partitions, the report —
#: asked for 2026-10-22. Result: `dt=2026-10-22` was never written, the report
#: stamped `no-fixtures` for a day nobody had looked at, and the shrink guard
#: correctly refused to let the 3-row scrape replace 10-21's 183 rows.
#:
#: The sidecar, the lake partition and the board are all keyed by the WAT day,
#: so "today" for acquisition MUST be the WAT day too. Keep `_utc_today` for
#: anything genuinely UTC-keyed (kickoff stamps, cache TTLs).
def _wat_today(now: Optional[datetime] = None) -> str:
    """The WAT (UTC+1, no DST) calendar date — the key the whole pipeline uses.

    `now` exists so tests can pin the 23:00-23:59Z window in which the UTC date
    and the WAT date differ; production callers pass nothing.
    """
    instant = now or datetime.now(tz=timezone.utc)
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    return (instant.astimezone(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%d")


def _normalise_iso(ts: str) -> str:
    """Normalise various UTC timestamp formats to YYYY-MM-DDTHH:MM:SSZ."""
    ts = ts.strip()
    if ts.endswith("+00:00"):
        ts = ts[:-6] + "Z"
    if not ts.endswith("Z"):
        ts += "Z"
    # Trim sub-second precision
    ts = re.sub(r"\.\d+Z$", "Z", ts)
    return ts


def _cet_to_utc(time_str: str, date_str: str) -> Optional[str]:
    """Convert HH:MM CET/CEST (UTC+1 winter / UTC+2 summer) → UTC ISO-8601."""
    try:
        h, m = (int(x) for x in time_str.strip().split(":"))
        year, month, day = (int(x) for x in date_str.split("-"))
        offset = 2 if 4 <= month <= 10 else 1
        dt = datetime(year, month, day, h, m, tzinfo=timezone.utc) - timedelta(hours=offset)
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, TypeError):
        return None


def _bst_to_utc(time_str: str, date_str: str) -> Optional[str]:
    """Convert HH:MM BST/GMT (UTC+1 Apr-Oct / UTC otherwise) → UTC ISO-8601."""
    try:
        h, m = (int(x) for x in time_str.strip().split(":"))
        year, month, day = (int(x) for x in date_str.split("-"))
        offset = 1 if 4 <= month <= 10 else 0
        dt = datetime(year, month, day, h, m, tzinfo=timezone.utc) - timedelta(hours=offset)
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, TypeError):
        return None


def _wat_to_utc(time_str: str, date_str: str) -> Optional[str]:
    """Convert HH:MM WAT (UTC+1, no DST — West Africa Time) → UTC ISO-8601."""
    try:
        h, m = (int(x) for x in time_str.strip().split(":"))
        year, month, day = (int(x) for x in date_str.split("-"))
        dt = datetime(year, month, day, h, m, tzinfo=timezone.utc) - timedelta(hours=1)
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, TypeError):
        return None


# ── ESPN scraper ──────────────────────────────────────────────────────────────

# [2026-09-19] VERIFIED LIVE: ESPN's site.api.espn.com 403s any request carrying
# a custom User-Agent, including a real Chrome UA — while sending NO User-Agent
# at all returns 200. Measured directly:
#     no UA header  -> 200, 5 events
#     "ORACLE/1.0"  -> 403 Forbidden
#     Chrome 125 UA -> 403 Forbidden
# The tier previously sent "ORACLE/1.0" and therefore failed 36/36 leagues with
# zero fixtures and only per-league WARN lines, which is how it went unnoticed.
# So: deliberately send no UA and let urllib's default through. Do NOT "fix"
# this by adding a browser UA — that is the thing that breaks it.
ESPN_SEND_NO_USER_AGENT = True


class ESPNScraper:
    BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard"
    TIMEOUT = 15

    def fetch_league(self, slug: str, league_name: str, date_str: str) -> list[Fixture]:
        url = self.BASE.format(slug=slug) + f"?dates={date_str.replace('-', '')}"
        try:
            req = urllib.request.Request(url)
            if not ESPN_SEND_NO_USER_AGENT:
                req.add_header("User-Agent", "ORACLE/1.0")
            with urllib.request.urlopen(req, timeout=self.TIMEOUT) as resp:
                data = json.loads(resp.read())
        except Exception as exc:
            _warn(f"ESPN {slug}: {exc}")
            return []
        if not data.get("events"):
            # [2026-09-19] A 200 that carries no events is a THIN answer, not a
            # failure — but it is also exactly what a silently-retired response
            # shape looks like (cf. the Sky tier: 200 + 2.1MB + 0 parsable
            # fixtures). Log it so an all-leagues-zero day is greppable instead
            # of indistinguishable from a genuine no-fixtures day.
            _warn(f"ESPN {slug}: HTTP 200 but 0 events returned")

        fixtures: list[Fixture] = []
        for event in data.get("events", []):
            comps = event.get("competitions", [])
            if not comps:
                continue
            comp = comps[0]
            if comp.get("status", {}).get("type", {}).get("state") == "post":
                continue
            competitors = comp.get("competitors", [])
            home_name = away_name = None
            for c in competitors:
                name = c.get("team", {}).get("displayName", "")
                if c.get("homeAway") == "home":
                    home_name = name
                elif c.get("homeAway") == "away":
                    away_name = name
            if not home_name or not away_name:
                continue
            kickoff = event.get("date", "")
            if not kickoff:
                continue
            fixtures.append(Fixture(home=home_name, away=away_name,
                                    league=league_name,
                                    kickoff_utc=_normalise_iso(kickoff)))
        return fixtures

    def fetch_all(self, date_str: str) -> list[Fixture]:
        results: list[Fixture] = []
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = {
                pool.submit(self.fetch_league, slug, league, date_str): slug
                for slug, league in ESPN_LEAGUE_MAP.items()
            }
            for fut in as_completed(futures):
                try:
                    results.extend(fut.result())
                except Exception as exc:
                    _warn(f"ESPN worker: {exc}")
        return results


# ── Sky Sports scraper ────────────────────────────────────────────────────────

class SkySportsScraper:
    URL = "https://www.skysports.com/football/fixtures"
    TIMEOUT = 20

    def fetch(self, date_str: str) -> list[Fixture]:
        if not HAS_REQUESTS:
            _warn("Sky Sports: requests not installed — skipping")
            return []
        try:
            resp = _requests.get(self.URL, headers={
                "User-Agent": _CHROME_UA,
                "Accept": "text/html,application/xhtml+xml",
                "Accept-Language": "en-GB,en;q=0.9",
            }, timeout=self.TIMEOUT)
            resp.raise_for_status()
            body = html.unescape(resp.text)
        except Exception as exc:
            _warn(f"Sky Sports: {exc}")
            return []
        fixtures = self._parse(body, date_str)
        if not fixtures:
            # [2026-09-19] A 200 that parses to zero is exactly how this tier
            # died silently for months (Sky retired its "matchFixture"/
            # "fixtureCard" payload markers; the page still returns 200 with
            # ~2MB of HTML). Loud on the line so a retired payload shape never
            # again reads as a no-fixtures day with nothing to grep for.
            _warn(f"Sky Sports: HTTP 200 ({len(body)} body bytes) but 0 fixtures parsed")
        return fixtures

    def _parse(self, body: str, date_str: str) -> list[Fixture]:
        fixtures: list[Fixture] = []
        for blob in self._extract_match_states(body):
            try:
                state = json.loads(blob)
            except ValueError:
                continue
            if not isinstance(state, dict):
                continue
            teams = state.get("teams")
            start = state.get("start")
            if not isinstance(teams, dict) or not isinstance(start, dict):
                continue
            home = (teams.get("home") or {}).get("name", {})
            away = (teams.get("away") or {}).get("name", {})
            home_name = (home or {}).get("full")
            away_name = (away or {}).get("full")
            raw_date = start.get("date")
            raw_time = start.get("time")
            if not (home_name and away_name and raw_date and raw_time):
                continue
            comp = ((state.get("competition") or {}).get("name") or {}).get("full", "Football")
            kickoff = self._to_utc(str(raw_date), str(raw_time), date_str)
            if kickoff:
                fixtures.append(Fixture(home=home_name, away=away_name,
                                        league=comp, kickoff_utc=kickoff))
        return fixtures

    @staticmethod
    def _extract_match_states(body: str) -> list[str]:
        """Raw JSON payloads from Sky's `data-state="…"` match attributes.

        [2026-09-19] The old parser split the page on Sky's own JSON-shape
        markers ("matchFixture"/"fixtureCard") and then regex'd each 2KB chunk
        for fields. Sky retired those markers — the split returned [] and the
        tier silently yielded 0 fixtures — while the payload itself survived in
        `data-state` attributes on `ui-sport-match-score` divs, HTML-entity
        encoded. So: unescape first (entity quotes decode to real quotes), then
        brace-match from each `data-state="` — never trust a neighbouring
        marker to delimit a JSON object. A brace matcher costs ~20 lines and is
        immune to marker renames AND to size: measured against the real page,
        these payloads are 2717-3015 chars and the old `seg[:2000]` window was
        a latent truncation hazard for any row that pushes a field past it.
        """
        out: list[str] = []
        marker = 'data-state="'
        i = 0
        n = len(body)
        while True:
            j = body.find(marker, i)
            if j < 0:
                break
            k = j + len(marker)
            if k >= n or body[k] != "{":
                # Not a JSON payload (or a shape we don't parse) — skip one
                # char past the marker rather than aborting the whole page.
                i = k
                continue
            depth = 0
            in_string = False
            escaped = False
            pos = k
            while pos < n:
                ch = body[pos]
                if in_string:
                    if escaped:
                        escaped = False
                    elif ch == "\\":
                        escaped = True
                    elif ch == '"':
                        in_string = False
                else:
                    if ch == '"':
                        in_string = True
                    elif ch == "{":
                        depth += 1
                    elif ch == "}":
                        depth -= 1
                        if depth == 0:
                            break
                pos += 1
            if depth != 0:
                # Unbalanced — the page changed shape again; bail on this blob,
                # keep scanning the rest of the page.
                i = k
                continue
            out.append(body[k:pos + 1])
            i = pos + 1
        return out

    @staticmethod
    def _to_utc(date_human: str, time_str: str, ref_date: str) -> Optional[str]:
        clean = re.sub(r"(\d+)(st|nd|rd|th)", r"\1", date_human)
        m = re.search(r"(\d+)\s+(\w+)", clean)
        if not m:
            return None
        day = int(m.group(1))
        month_map = {"january":1,"february":2,"march":3,"april":4,"may":5,"june":6,
                     "july":7,"august":8,"september":9,"october":10,"november":11,"december":12}
        month = month_map.get(m.group(2).lower())
        if not month:
            return None
        try:
            h, mn = (int(x) for x in time_str.split(":"))
        except ValueError:
            return None
        return _bst_to_utc(f"{h:02d}:{mn:02d}", f"{ref_date[:4]}-{month:02d}-{day:02d}")


# ── BBC Sport scraper (Playwright) ───────────────────────────────────────────
# BBC Sport loads fixtures entirely client-side; requests cannot access the data.

class BBCSportScraper:
    URL = "https://www.bbc.co.uk/sport/football/scores-fixtures/{date}"

    async def fetch(self, ctx: "BrowserContext", date_str: str) -> list[Fixture]:
        page = await ctx.new_page()
        fixtures: list[Fixture] = []
        try:
            await page.goto(self.URL.format(date=date_str),
                            wait_until="domcontentloaded", timeout=30_000)
            await _dismiss_consent(page)
            try:
                await page.wait_for_selector('[data-testid*="fixture"]', timeout=15_000)
            except Exception:
                return fixtures
            await page.wait_for_timeout(500)

            # BBC Sport adds screen-reader spans: "Mexico versus South Africa kick off 20:00"
            # Walk HeaderWrapper sections to associate competition names with matches.
            raw: list[dict] = await page.evaluate("""
                () => {
                    const out = [];
                    for (const wrapper of document.querySelectorAll('[class*="HeaderWrapper"]')) {
                        const h2 = wrapper.querySelector('h2');
                        const h3 = wrapper.querySelector('h3');
                        const league = ((h2 ? h2.innerText.trim() : '') +
                                        (h3 ? ' - ' + h3.innerText.trim() : '')).trim() || 'Football';
                        for (const li of wrapper.querySelectorAll('li[class*="HeadToHead"]')) {
                            for (const span of li.querySelectorAll('[class*="VisuallyHidden"]')) {
                                const m = span.textContent.match(
                                    /(.+?) versus (.+?) kick off (\\d{1,2}:\\d{2})/
                                );
                                if (m) {
                                    out.push({home: m[1].trim(), away: m[2].trim(),
                                              time: m[3], league});
                                    break;
                                }
                            }
                        }
                    }
                    return out;
                }
            """)
            for item in raw:
                kickoff = _bst_to_utc(item["time"], date_str)
                if kickoff:
                    fixtures.append(Fixture(home=item["home"], away=item["away"],
                                             league=item["league"], kickoff_utc=kickoff))
        except Exception as exc:
            _warn(f"BBC Sport: {exc}")
        finally:
            await page.close()
        return fixtures


# ── JSON fixture collector (recursive) ───────────────────────────────────────

def _collect_fixtures(node: object, out: list[dict], depth: int = 0) -> None:
    """Walk arbitrary JSON, collecting dicts that look like fixture objects."""
    if depth > 12:
        return
    if isinstance(node, dict):
        if ("homeTeam" in node or "home" in node) and ("awayTeam" in node or "away" in node):
            out.append(node)
            return
        for v in node.values():
            _collect_fixtures(v, out, depth + 1)
    elif isinstance(node, list):
        for item in node:
            _collect_fixtures(item, out, depth + 1)


# ── Playwright helpers ────────────────────────────────────────────────────────

_CONSENT_SELECTORS = [
    "#onetrust-accept-btn-handler",
    "#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll",
    "button:has-text('Accept all')",
    "button:has-text('Accept All')",
    "button:has-text('I Accept')",
    "button:has-text('Accept & Continue')",
    "button:has-text('Agree')",
    ".cc-allow",
    "#cookie-accept",
    "[data-testid='accept-button']",
    "[aria-label='Accept all cookies']",
]


async def _dismiss_consent(page: "Page") -> None:
    for sel in _CONSENT_SELECTORS:
        try:
            loc = page.locator(sel).first
            if await loc.is_visible(timeout=1500):
                await loc.click()
                await page.wait_for_timeout(600)
                return
        except Exception:
            pass


async def _text(el, default: str = "") -> str:
    try:
        return (await el.inner_text()).strip()
    except Exception:
        return default


async def _attr(el, name: str, default: str = "") -> str:
    try:
        return (await el.get_attribute(name) or default).strip()
    except Exception:
        return default


# ── Flashscore scraper ────────────────────────────────────────────────────────

class FlashscoreScraper:
    URL = "https://www.flashscore.com/football/"

    async def fetch(self, ctx: "BrowserContext", date_str: str) -> list[Fixture]:
        page = await ctx.new_page()
        fixtures: list[Fixture] = []
        try:
            await page.goto(self.URL, wait_until="domcontentloaded", timeout=30_000)
            await _dismiss_consent(page)
            await page.wait_for_selector(".event__match--scheduled", timeout=20_000)
            await page.wait_for_timeout(800)

            # Scheduled matches are siblings of .headerLeague__wrapper inside div.sportName.
            # Walk the DOM in JS for efficiency.
            raw_items: list[dict] = await page.evaluate("""
                () => {
                    const out = [];
                    for (const sn of document.querySelectorAll('div.sportName')) {
                        let league = 'Football';
                        for (const child of sn.children) {
                            if (child.classList.contains('headerLeague__wrapper')) {
                                const hdr = child.querySelector('[data-testid="wcl-headerLeague"]');
                                if (hdr) league = hdr.innerText.trim();
                            } else if (child.classList.contains('event__match') &&
                                       child.classList.contains('event__match--scheduled')) {
                                const link = child.querySelector('.eventRowLink');
                                const timeEl = child.querySelector('.event__time');
                                const label = link ? link.getAttribute('aria-label') : '';
                                const timeStr = timeEl ? timeEl.innerText.trim() : '';
                                if (label && timeStr) out.push({label, timeStr, league});
                            }
                        }
                    }
                    return out;
                }
            """)
            for item in raw_items:
                label: str = item.get("label", "")
                time_raw: str = item.get("timeStr", "")
                league_raw: str = re.split(r"\s*/\s*|\s+[A-Z]{2,}:", item.get("league", "Football"))[0].strip() or "Football"
                league = _clean_league(league_raw)
                time_m = re.search(r"\d{1,2}:\d{2}", time_raw)
                if not label or not time_m:
                    continue
                parts = label.split(" - ", 1)
                if len(parts) != 2:
                    continue
                kickoff = _cet_to_utc(time_m.group(), date_str)
                if kickoff:
                    fixtures.append(Fixture(home=parts[0].strip(), away=parts[1].strip(),
                                             league=league, kickoff_utc=kickoff))
        except Exception as exc:
            _warn(f"Flashscore: {exc}")
        finally:
            await page.close()
        return fixtures


# ── LiveScore scraper (direct API — no Playwright) ───────────────────────────

class LiveScoreScraper:
    """Uses LiveScore's internal REST API directly — no browser needed."""
    API = ("https://prod-cdn-mev-api.livescore.com/api/v2/date/soccer"
           "/{date}/1?countryCode=NG&paging=false&locale=en")
    TIMEOUT = 15

    def fetch(self, date_str: str) -> list[Fixture]:
        if not HAS_REQUESTS:
            _warn("LiveScore: requests not installed — skipping")
            return []
        date_compact = date_str.replace("-", "")
        try:
            resp = _requests.get(
                self.API.format(date=date_compact),
                headers={"User-Agent": _CHROME_UA, "Referer": "https://www.livescore.com/"},
                timeout=self.TIMEOUT,
            )
            resp.raise_for_status()
            data = resp.json()
        except Exception as exc:
            _warn(f"LiveScore: {exc}")
            return []
        if not isinstance(data, dict) or not data.get("Sctns"):
            # [2026-09-19] Thin-answer signal, same rationale as the ESPN/Sky
            # zero-yield WARNs added today: a 200 whose transport payload has
            # no rows means the API retired the shape we parse — the class of
            # bug that killed both HTML tiers silently for months.
            _warn("LiveScore: HTTP 200 but no 'Sctns' sections in response")

        fixtures: list[Fixture] = []
        for section in data.get("Sctns", []):
            stage = section.get("Ts", {})
            league = _clean_league(stage.get("Snm", "") or stage.get("Cnm", "") or "Football")
            for ev in stage.get("Evs", []):
                if ev.get("Eps") != "NS":  # only not-started
                    continue
                t1 = (ev.get("T1") or [{}])[0]
                t2 = (ev.get("T2") or [{}])[0]
                home = t1.get("Nm", "")
                away = t2.get("Nm", "")
                unix_ts = ev.get("Est")
                if not home or not away or not unix_ts:
                    continue
                try:
                    kickoff = datetime.fromtimestamp(unix_ts, tz=timezone.utc).strftime(
                        "%Y-%m-%dT%H:%M:%SZ"
                    )
                    fixtures.append(Fixture(home=home, away=away, league=league,
                                             kickoff_utc=kickoff))
                except Exception:
                    pass
        return fixtures


# ── 365Scores scraper ─────────────────────────────────────────────────────────

class Scores365Scraper:
    URL = "https://www.365scores.com/football"

    async def fetch(self, ctx: "BrowserContext", date_str: str) -> list[Fixture]:
        page = await ctx.new_page()
        fixtures: list[Fixture] = []
        try:
            await page.goto(self.URL, wait_until="domcontentloaded", timeout=30_000)
            await _dismiss_consent(page)
            await page.wait_for_timeout(3000)

            # 365scores embeds game data in window.__INITIAL_STATE__ or via JSON-LD
            state = await page.evaluate("() => JSON.stringify(window.__INITIAL_STATE__ || {})")
            data = json.loads(state) if state != "{}" else {}
            if data:
                items: list[dict] = []
                _collect_fixtures(data, items, 0)
                for entry in items:
                    home = entry.get("homeCompetitor", {}).get("name", "")
                    away = entry.get("awayCompetitor", {}).get("name", "")
                    ts = entry.get("startTime") or entry.get("startDate") or ""
                    league = entry.get("competition", {}).get("name", "Football")
                    if home and away and ts:
                        try:
                            fixtures.append(Fixture(home=home, away=away, league=league,
                                                     kickoff_utc=_normalise_iso(ts)))
                        except Exception:
                            pass
                if fixtures:
                    return fixtures

            # DOM fallback
            cards = await page.query_selector_all('[class*="game-"], [class*="Game"], [data-testid*="game"]')
            for card in cards:
                teams = await card.query_selector_all('[class*="competitor-name"], [class*="team"]')
                time_el = await card.query_selector('[class*="game-time"], [class*="GameTime"]')
                if len(teams) >= 2:
                    home = await _text(teams[0])
                    away = await _text(teams[1])
                    time_str = await _text(time_el) if time_el else ""
                    if home and away and re.match(r"^\d{1,2}:\d{2}$", time_str):
                        kickoff = _cet_to_utc(time_str, date_str)
                        if kickoff:
                            fixtures.append(Fixture(home=home, away=away, league="Football",
                                                     kickoff_utc=kickoff))
        except Exception as exc:
            _warn(f"365Scores: {exc}")
        finally:
            await page.close()
        return fixtures


# ── OneFootball scraper ───────────────────────────────────────────────────────

class OneFootballScraper:
    URL = "https://onefootball.com/en/competition/premier-league-8/fixtures"

    async def fetch(self, ctx: "BrowserContext", date_str: str) -> list[Fixture]:
        page = await ctx.new_page()
        fixtures: list[Fixture] = []
        try:
            await page.goto(self.URL, wait_until="domcontentloaded", timeout=45_000)
            await _dismiss_consent(page)
            await page.wait_for_timeout(3000)

            # OneFootball uses Next.js
            raw = await page.evaluate("""
                () => {
                    const nd = document.getElementById('__NEXT_DATA__');
                    return nd ? nd.textContent : '';
                }
            """)
            if raw:
                data = json.loads(raw)
                items: list[dict] = []
                _collect_fixtures(data, items, 0)
                for entry in items:
                    home = entry.get("homeTeam", {})
                    away = entry.get("awayTeam", {})
                    h = home.get("name", "") if isinstance(home, dict) else ""
                    a = away.get("name", "") if isinstance(away, dict) else ""
                    ts = entry.get("kickoff") or entry.get("startTime") or entry.get("date") or ""
                    if h and a and ts:
                        try:
                            fixtures.append(Fixture(home=h, away=a, league="Football",
                                                     kickoff_utc=_normalise_iso(ts)))
                        except Exception:
                            pass

            # DOM fallback — match cards
            if not fixtures:
                cards = await page.query_selector_all('[class*="MatchCard"], [class*="match-card"]')
                for card in cards:
                    teams = await card.query_selector_all('[class*="team-name"], [class*="TeamName"]')
                    time_el = await card.query_selector('[class*="kickoff"], [class*="time"]')
                    if len(teams) >= 2:
                        home = await _text(teams[0])
                        away = await _text(teams[1])
                        time_str = await _text(time_el) if time_el else ""
                        if home and away and re.match(r"^\d{1,2}:\d{2}$", time_str):
                            kickoff = _cet_to_utc(time_str, date_str)
                            if kickoff:
                                fixtures.append(Fixture(home=home, away=away, league="Football",
                                                         kickoff_utc=kickoff))
        except Exception as exc:
            _warn(f"OneFootball: {exc}")
        finally:
            await page.close()
        return fixtures


# ── BetExplorer scraper ───────────────────────────────────────────────────────

class BetExplorerScraper:
    def _url(self, date_str: str) -> str:
        y, m, d = date_str.split("-")
        return f"https://www.betexplorer.com/soccer/?yr={y}&mo={m}&dy={d}"

    async def fetch(self, ctx: "BrowserContext", date_str: str) -> list[Fixture]:
        page = await ctx.new_page()
        fixtures: list[Fixture] = []
        try:
            await page.goto(self._url(date_str), wait_until="domcontentloaded", timeout=30_000)
            await _dismiss_consent(page)
            await page.wait_for_selector("table.table-main tbody tr", timeout=15_000)

            rows = await page.query_selector_all("table.table-main tbody tr")
            current_league = "Football"
            for row in rows:
                cls = await _attr(row, "class")
                if "js-tournament" in cls:
                    # League header: th > a.table-main__tournament
                    league_el = await row.query_selector("a.table-main__tournament")
                    if league_el:
                        raw = await _text(league_el)
                        # "Asia: ASEAN Championship U19" → strip "Region: " prefix
                        stripped = re.sub(r"^[^:]+:\s*", "", raw).strip() or raw.strip()
                        current_league = _clean_league(stripped)
                    continue

                # Match row: td > span.table-main__time + a (match name)
                time_el = await row.query_selector("td span.table-main__time")
                match_el = await row.query_selector("td a[href*='/football/']")
                if not time_el or not match_el:
                    continue
                time_str = await _text(time_el)
                match_name = await _text(match_el)
                if not re.match(r"^\d{1,2}:\d{2}$", time_str):
                    continue
                parts = match_name.split(" - ", 1)
                if len(parts) != 2:
                    continue
                kickoff = _cet_to_utc(time_str, date_str)
                if kickoff:
                    fixtures.append(Fixture(home=parts[0].strip(), away=parts[1].strip(),
                                             league=current_league, kickoff_utc=kickoff))
        except Exception as exc:
            _warn(f"BetExplorer: {exc}")
        finally:
            await page.close()
        return fixtures


# ── SportyBet scraper ─────────────────────────────────────────────────────────
# Uses SportyBet's internal pcUpcomingEvents API, intercepted via Playwright.
# Timestamps are UTC Unix ms — no timezone conversion needed.
# todayGames=true limits to today; pageSize=100 with pagination covers all matches.

def _sportybet_event_to_record(ev: dict, league: str, league_id: str = "",
                               skip: dict | None = None) -> Optional[dict]:
    """Map a pcUpcomingEvents event to a sidecar record, or None if malformed
    OR if the fixture is SRL/virtual OR youth/reserve/women (Phase 8 — those
    are filtered at SCRAPE time so they never enter the sidecar/lake at all).

    [2026-10-23 audit] ``skip`` is an out-parameter: when the event is dropped
    the caller gets the REASON in ``skip["reason"]`` instead of one undifferentiated
    "malformed" count. Measured on the 2026-10-22 card: listing 135 events, 116
    shipped, 73 dropped — and the sidecar printed every one of those 73 as
    "malformedSkipped", which reads like data loss when most of them are the
    SRL/virtual feed the method bans by design. A coverage line that cannot tell
    a banned simulation from a broken record is not coverage evidence.
    Callers that pass nothing keep the old signature and behaviour.
    """
    home = ev.get("homeTeamName", "")
    away = ev.get("awayTeamName", "")
    ts_ms = ev.get("estimateStartTime")
    if not (home and away and ts_ms):
        if skip is not None:
            skip["reason"] = "no_identity"
        return None
    # [2026-09-05 Phase 8] Token-anchored SRL/virtual + youth/reserve/women
    # exclusion at the conversion boundary — the very start of the pipeline.
    # The old "esports?" substring classed D(esport)ivo Aves / (Esport)e Clube
    # Bahia / Desportivo Brasil as e-sports and silently dropped real fixtures.
    if _SRL_VIRTUAL_RE.search(league) or _SRL_VIRTUAL_RE.search(home) or _SRL_VIRTUAL_RE.search(away):
        if skip is not None:
            skip["reason"] = "srl_virtual"
        return None
    # [2026-09-07 owner — Step 4] U21/U23/youth/reserve/women leagues are REAL
    # fixtures with REAL scraped data — NEVER dropped at scrape time. The engine
    # pivots their candidate pool to goals-markets only (shouldPivotGoalsOnly).
    # The old `return None` here was what silently removed Damac U21, AL Taawoun
    # U21, AL Wahda U23 etc. from the lake despite 900+ markets of real data.
    try:
        kickoff = datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
    except Exception:
        if skip is not None:
            skip["reason"] = "bad_start_time"
        return None
    # marketCount is remote-controlled web content — a bad value must not
    # abort the parse loop, just degrade to 0 for this event
    try:
        market_count = max(0, int(ev.get("totalMarketSize") or len(ev.get("markets") or [])))
    except (TypeError, ValueError):
        market_count = 0
    return {
        "eventId": str(ev.get("eventId", "")),
        "home": home,
        "away": away,
        "league": league,
        # Sportradar tournament ID (e.g. "sr:tournament:17"), when the API
        # response includes one — closes the league-name-collision gap where
        # two unrelated competitions sharing a generic label (e.g. a
        # lower-tier "Premier League") would otherwise be indistinguishable
        # downstream. Empty string, not None, when absent (Parquet-friendly).
        "leagueId": league_id,
        "kickoff_utc": kickoff,
        "marketCount": market_count,
    }


# ── SportyBet per-fixture enrichment (sidecar v2) ────────────────────────────
# Plain anonymous HTTP — no Playwright.  All endpoints verified in spike
# (see .tmp/sportybet_api_capture/FINDINGS.md).

_SB_HDR = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/125.0.0.0"}
_SB_EVENT_URL = "https://www.sportybet.com/api/ng/factsCenter/event?eventId={eid}&productId=3"
_SB_GISMO = "https://stats.fn.sportradar.com/sportybet/en/Etc:UTC/gismo/{q}"
_SB_PACE = 0.15  # seconds between requests within one fixture's fetch

# Rolling team-xG prior (built by tools/build_xg_table.py). Optional — absent for
# leagues outside Understat's top-5 coverage; the TS scorer falls back to the
# sidecar goals-average proxy when a team is missing.
# [2026-09-24 cwd-independence] ROOT-anchored, like SPORTYBET_SIDECAR above. This
# (and the four table paths below) used to be bare relative paths, so enriching
# from any cwd other than the repo root silently produced a card with NO xG, NO
# squad availability, NO injuries and NO referee data — measured: 214 table teams
# from the repo root vs 0 from tools/. That is the exact "absent from payload"
# class the 2026-09-23 external review flagged (xG/injuries/availability null).
_XG_TABLE_PATH = ROOT / ".tmp" / "xg" / "team_xg_table.json"


def _load_xg_table() -> dict[str, dict]:
    """Load the team-xG prior table, keyed by normalise()'d team name. Missing or
    corrupt file → empty dict (xg blocks degrade to null, never fatal)."""
    try:
        data = json.loads(_XG_TABLE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _xg_for(table: dict[str, dict], team: str, venue: Optional[str] = None) -> Optional[dict]:
    """Look up a team's {xgf, xga, src, venueXgf, venueXga} prior by normalised
    name. None when uncovered.

    xgf/xga are the season aggregate (as before). When `venue` ("home"|"away")
    is given and build_xg_table.py recorded matches at that venue, venueXgf/
    venueXga are ALSO populated — the SAME team's xG conditioned on playing at
    this fixture's venue only (goals-market-analysis-prompt-v3 gap-closure) —
    along with venueN (match count) so the TS override can gate on sample size.
    xgf is required; xga may be null on tables built before build_xg_table.py's
    estimated-xGA fill, or carry xgaSrc="estimated" after it (all-markets v3
    §0.3) — the TS override downgrades confidence on that tag.

    [2026-09-24] The name lookup is a UNION of both folds (xg_funnel.find_record):
    the table may be keyed by either one, and each fold misses real teams the
    other finds — `Getafe CF` resolves to legacy `getafe` (present in every
    table written to date) while the canonical fold yields `getafe cf`, and
    `Saarbrücken` resolves to canonical `saarbrucken` while the legacy fold
    deletes the umlaut to `saarbrcken`. Trying both can only ADD matches — the
    canonical fold ALONE would have regressed the live card from 7 covered teams
    to 2."""
    try:
        from xg_funnel import find_record
    except ImportError:  # repo root on sys.path instead of tools/
        from tools.xg_funnel import find_record
    found = find_record(table, team)
    rec = found[1] if found is not None else None
    if not rec:
        return None
    xgf, xga = rec.get("xgf"), rec.get("xga")
    if not isinstance(xgf, (int, float)):
        return None
    src = rec.get("src") if isinstance(rec.get("src"), str) else None
    out = {
        "xgf": float(xgf),
        "xga": float(xga) if isinstance(xga, (int, float)) else None,
        "src": src,
    }
    if rec.get("xga_src") == "estimated":
        out["xgaSrc"] = "estimated"
    # PR-25 item 4: non-penalty xG / expected-assisted-goals, FBref-only (see
    # build_xg_table.py's _load_fbref_xg) — distinct signals, not a replacement
    # for xgf/xga, so pass through only when present rather than defaulting.
    npxgf = rec.get("npxgf")
    if isinstance(npxgf, (int, float)):
        out["npxgf"] = float(npxgf)
    xagf = rec.get("xagf")
    if isinstance(xagf, (int, float)):
        out["xagf"] = float(xagf)
    # [WS6 D10] Understat advanced metrics (six leagues only; build_xg_table's
    # merge_advanced writes them, nothing else does). Passed through ONLY when
    # present: a team outside those leagues gets none of these keys, never an
    # estimate. The engine's xG family prefers npxg/npxga over xgf/xga, and the
    # Context `press` signal reads ppda.
    for adv_key in ("npxg", "npxga", "ppda", "oppda", "deep", "deep_allowed"):
        v = rec.get(adv_key)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[adv_key] = float(v)
    venue_rec = rec.get(venue) if venue in ("home", "away") else None
    if isinstance(venue_rec, dict) and isinstance(venue_rec.get("xgf"), (int, float)):
        out["venueXgf"] = float(venue_rec["xgf"])
        vxga = venue_rec.get("xga")
        out["venueXga"] = float(vxga) if isinstance(vxga, (int, float)) else None
        vn = venue_rec.get("n")
        if isinstance(vn, (int, float)):
            out["venueN"] = int(vn)
    return out


# [2026-10-02 overhaul D5] xG proxy coefficients, fitted offline by
# tools/build_xg_table.py's sibling fit and committed at
# tools/out/xg_proxy_coeffs.json: an OLS fit of a side's goals on the PRE-MATCH
# expanding GF/GA averages of itself and its opponent, fitted separately for home
# and away, over 19,722 rows from 5 top-5 domestic leagues and 10 seasons.
# The file labels itself `goals_proxy` with
# "shot-less goals-based proxy - NEVER present as real xG", and its honest R^2 is
# 0.177 (home) / 0.158 (away). That low R^2 is precisely why the plan gives the
# proxy tier a LOWER weight than real xG downstream, and why every value carries
# `src: "gismo-proxy"` so no consumer can mistake it for event-level xG.
#
# [NOTE vs the plan's D5 wording] The plan asks for a shot-based formula
# (xgf = a*SOT + b*shots_off + c*blocked + d). No such coefficients exist in this
# repo - the committed artefact is goals-based - and inventing them would be
# fabricating a model. The proxy below uses the coefficients that ARE fitted and
# versioned, which achieves the same purpose (a both-sides xG-shaped input
# wherever a real xG table misses) with traceable accuracy.
_XG_PROXY_COEFFS_PATH = ROOT / "tools" / "out" / "xg_proxy_coeffs.json"
_XG_PROXY_COEFFS: Optional[dict] = None


def _load_xg_proxy_coeffs() -> Optional[dict]:
    global _XG_PROXY_COEFFS
    if _XG_PROXY_COEFFS is None:
        try:
            _XG_PROXY_COEFFS = json.loads(_XG_PROXY_COEFFS_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _XG_PROXY_COEFFS = {}
    return _XG_PROXY_COEFFS or None


def _side_scoring(stats: Optional[dict], side: str) -> Optional[tuple[float, float, str, int]]:
    """(avg scored, avg conceded, src, n) for one side.

    Tier 1: `stats.goals` (the stats_season_goals row, or the standings-derived
    one from D2) - the same shape the proxy coefficients were fitted on.
    Tier 2: `stats.recentGoals`, the last-5 means, on 216/224 golden fixtures. A
    noisier input (5 matches, and a form sample rather than a season rate), so it
    is stamped `recent5` and the proxy built on it is stamped
    `gismo-proxy-recent5` - a downstream consumer can down-weight it, and E3's
    proxy weight is already the lowest of the λ sources.
    None when neither is available.
    """
    goals = ((stats or {}).get("goals") or {}).get(side)
    if isinstance(goals, dict):
        scored, conceded = goals.get("avg_scored"), goals.get("avg_conceded")
        if isinstance(scored, (int, float)) and isinstance(conceded, (int, float)):
            n = goals.get("n")
            return (
                float(scored),
                float(conceded),
                str(goals.get("src") or "season_goals"),
                int(n) if isinstance(n, (int, float)) else 0,
            )
    recent = ((stats or {}).get("recentGoals") or {}).get(side)
    if isinstance(recent, dict):
        scored, conceded = recent.get("scored_avg"), recent.get("conceded_avg")
        if isinstance(scored, (int, float)) and isinstance(conceded, (int, float)):
            n = recent.get("n")
            return (
                float(scored),
                float(conceded),
                "recent5",
                int(n) if isinstance(n, (int, float)) else 0,
            )
    return None


def _xg_proxy_for(stats: Optional[dict]) -> dict:
    """Both-sides proxy xG from the fitted goals model, or {} when the inputs
    are missing. Real xG is NEVER overwritten - callers only consult this for a
    side the real-xG table left empty."""
    coeffs = _load_xg_proxy_coeffs()
    if not coeffs:
        return {}
    out: dict[str, dict] = {}
    for side, opp, key in (("home", "away", "coef_home"), ("away", "home", "coef_away")):
        own = _side_scoring(stats, side)
        other = _side_scoring(stats, opp)
        c = coeffs.get(key)
        if own is None or other is None or not isinstance(c, dict):
            continue
        xg = (
            c["intercept"]
            + c["own_gf"] * own[0]
            + c["own_ga"] * own[1]
            + c["opp_gf"] * other[0]
            + c["opp_ga"] * other[1]
        )
        n = min(own[3], other[3])
        # A form-sample input is a weaker claim than a season one: say so in the
        # src tag rather than letting it read as a season-derived proxy.
        src = "gismo-proxy" if "recent5" not in (own[2], other[2]) else "gismo-proxy-recent5"
        out[side] = {
            "xgf": round(max(0.0, xg), 3),
            "xga": None,
            "src": src,
            "n": int(n),
        }
    return out


def apply_xg_proxy(event: dict) -> dict:
    """Fill a missing side of `event.xg` from the fitted proxy. Mutates and
    returns the event (the enrichment pass works in place)."""
    stats = event.get("stats")
    if not isinstance(stats, dict):
        return event
    xg = event.get("xg")
    if not isinstance(xg, dict):
        return event
    proxy = _xg_proxy_for(stats)
    if not proxy:
        return event
    for side, val in proxy.items():
        cur = xg.get(side)
        if isinstance(cur, dict) and isinstance(cur.get("xgf"), (int, float)):
            continue  # real xG present - never overwritten
        xg[side] = val
    # xga is the opponent's xgf for the other side, once both are known.
    for side, opp in (("home", "away"), ("away", "home")):
        cur, other = xg.get(side), xg.get(opp)
        if not isinstance(cur, dict) or not isinstance(other, dict):
            continue
        if cur.get("xga") is None and isinstance(other.get("xgf"), (int, float)):
            cur["xga"] = other["xgf"]
    event["xg"] = xg
    return event


# Reserve/Women/youth level markers used by D9's entity-resolution guard.
# [2026-11-16] Matched as WHOLE TOKENS. The old substring test (" b", " 2",
# " res") flagged every club with a word starting in B ("AC Bra", "AS
# Bisceglie", "Naestved BK"): 37 of the 46 sides flagged on the 2026-11-15
# slate were false alarms, and each one cost its fixture the stats.
_YOUTH_LEVEL_RE = re.compile(r"u-?\d{2}")


def entity_level_markers(name: Optional[str]) -> frozenset:
    """The level a team name declares: any of 'reserve', 'youth', 'women'."""
    tokens = re.sub(r"[().,;:\[\]]", " ", str(name or "").lower()).split()
    out = set()
    level_word = lambda t: t in ("women", "ladies", "w", "youth", "reserve", "reserves") or bool(_YOUTH_LEVEL_RE.fullmatch(t))
    for i, tok in enumerate(tokens):
        # "last" = nothing but level words after it ("Athletic Bilbao B Women")
        last = i > 0 and all(level_word(t) for t in tokens[i + 1:])
        if tok in ("reserve", "reserves", "res") or (tok in ("2", "b") and last) or (tok == "ii" and i > 0):
            out.add("reserve")
        elif tok == "b" and i + 1 < len(tokens) and tokens[i + 1] == "team":
            out.add("reserve")
        elif tok in ("academy", "development", "youth") or _YOUTH_LEVEL_RE.fullmatch(tok):
            out.add("youth")
        elif tok in ("women", "ladies") or (tok == "w" and last):
            out.add("women")
    return frozenset(out)


def profile_entity_name(profile: Optional[dict]) -> Optional[str]:
    """A Sportradar team profile's name WITH the level it carries in separate
    fields: Sportradar names a youth side without its tag ("FC Lorient") and
    puts the level in `suffix` ("U19") and `sex` ("f")."""
    if not isinstance(profile, dict) or not profile.get("name"):
        return None
    name = str(profile["name"])
    if profile.get("suffix"):
        name = f"{name} {profile['suffix']}"
    if profile.get("sex") == "f" and "women" not in entity_level_markers(name):
        name = f"{name} Women"
    return name


def entity_mismatch(listing: Optional[str], stats_name: Optional[str]) -> bool:
    """D9: is the stats entity plausibly the SAME team the listing named?

    Observed on the 2026-10-02 slate: the stats entity for
    "FC Dinamo Bucuresti 1948 2" (a reserve side) was "Dinamo 1948" (the first
    team), and "De Red FC" resolved to "Dejan FC". When a listing carries a
    reserve / women / youth marker and the matched stats entity does not, the
    season stats almost certainly belong to somebody else - so the engine must
    price that fixture from the market only and claim no data edge (DQS
    `wModel = 0`). Conservative by construction: it can only ever suppress an
    edge claim, never invent one.

    [2026-11-16] Stays ONE-WAY on purpose. The stats entity comes from the
    match's own Sportradar team ids, and SportyBet listings routinely omit the
    level ("Fulham Lfc" in the Women's FA Cup, "France" in U20 friendlies,
    "Malmo FF" in Damallsvenskan): replaying a both-ways check on the
    2026-11-15 slate raised 24 new false alarms and no real one.
    """
    if not listing or not stats_name:
        return False
    listed = entity_level_markers(listing)
    return bool(listed) and not listed <= entity_level_markers(stats_name)


# Match-day squad availability index (tools/fetch_squad_availability.py, Kaggle
# Transfermarkt backfill of top-5-league matchday squads). The table is a
# per-past-match backfill, not a live feed — there's no such thing as "today's"
# row for a fixture that hasn't been played yet, so this looks up each club's
# MOST RECENT known row as a recency proxy for their current squad depth
# (same "last known state as a prior for the next match" pattern as
# applyTemporalDecay elsewhere in this pipeline). Optional — absent for any
# league outside top-5 domestic Kaggle coverage, or if the CSV was never built.
_AVAILABILITY_TABLE_PATH = ROOT / ".tmp" / "squad-availability" / "availability_features.csv"


#: [2026-11-01 Kaggle-mapping audit] The Kaggle/Understat club tables describe SENIOR MEN'S first teams, but the
#: lookups matched on a normalised club name only (normalise() even strips U-age suffixes), so a U19 / Juvenil /
#: reserve / women's fixture of the same club silently received the senior side's availability index and xG
#: (12 of 13 Kaggle availability matches and ~21 xG sides on 2026-11-01 were such false matches).
_NON_SENIOR_LEAGUE_RE = re.compile(
    r"\b(u-?\d{2}|juvenil|youth|reserves?|primavera|nachwuchsliga|diski|women'?s?|ladies|f[eé]minin[ae]?|"
    r"academy|junior(es)?|under[- ]?\d{2})\b",
    re.IGNORECASE,
)
_NON_SENIOR_TEAM_RE = re.compile(
    r"(\bu-?\d{2}|[\s-](ii|b|2|w|wfc|women|ladies|reserves?|youth|juvenil))$", re.IGNORECASE
)


def is_senior_men_fixture(ev: dict) -> bool:
    """False for a youth / reserve / B-team / women's fixture (league or team-name markers)."""
    league = " ".join(str(ev.get(k) or "") for k in ("league", "category", "tournament"))
    if _NON_SENIOR_LEAGUE_RE.search(league):
        return False
    return not any(_NON_SENIOR_TEAM_RE.search(str(ev.get(k) or "").strip()) for k in ("home", "away"))


def _fold_accents(name: str) -> str:
    """'Borussia Mönchengladbach' -> 'Borussia Monchengladbach'. normalise() DELETES accented letters
    ('mnchengladbach'), which can never match a table key; fold them first on the lookup path only."""
    import unicodedata

    return "".join(c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c))


#: Availability rows older than this are not "current" squad state (the table kept each club's LAST row, however
#: old: QPR 2015, Hull 2017, Norwich 2020 were served as today's availability).
AVAILABILITY_MAX_AGE_DAYS = int(os.environ.get("ORACLE_AVAIL_MAX_AGE_DAYS", "365"))


def _load_availability_table() -> dict[str, dict]:
    """Load the squad-availability CSV, keyed by normalise()'d club name, keeping
    only each club's most recent row (by date). Missing/corrupt file or row →
    that club (or field) is simply absent — availability blocks degrade to
    null, never fatal."""
    import csv

    import math

    table: dict[str, dict] = {}
    try:
        with _AVAILABILITY_TABLE_PATH.open("r", encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                club, date, idx_raw = row.get("club"), row.get("date"), row.get("availability_idx")
                if not club or not date or not idx_raw:
                    continue
                try:
                    idx = float(idx_raw)
                except ValueError:
                    continue
                # Defense-in-depth: fetch_squad_availability.py's own min(ratio, 1.0)
                # cap should make this unreachable today, but a NaN/Infinity or
                # out-of-range value would otherwise flow unvalidated into the
                # sidecar JSON (json.dumps's default allow_nan=True would emit the
                # non-standard NaN/Infinity tokens, breaking Node's JSON.parse for
                # the WHOLE day's sidecar file, not just this one row/fixture).
                if not math.isfinite(idx) or not (0.0 <= idx <= 1.0):
                    continue
                try:
                    age_days = (datetime.now(timezone.utc).date() - datetime.fromisoformat(date[:10]).date()).days
                except ValueError:
                    continue
                if age_days > AVAILABILITY_MAX_AGE_DAYS:
                    continue
                key = normalise(_fold_accents(club))
                existing = table.get(key)
                if existing is not None and existing["date"] >= date:
                    continue
                kp_raw = row.get("key_player_present")
                table[key] = {
                    "date": date,
                    "idx": idx,
                    "keyPlayerPresent": int(kp_raw) if kp_raw in ("0", "1") else None,
                }
    except (OSError, ValueError):
        return {}
    return table


def _availability_for(table: dict[str, dict], team: str) -> Optional[dict]:
    """Look up a team's most recent {idx, keyPlayerPresent} by normalised name.
    None when uncovered (team outside top-5 Kaggle coverage, or table absent)."""
    rec = table.get(normalise(_fold_accents(team)))
    if not rec:
        return None
    out: dict = {"idx": rec["idx"]}
    if rec.get("keyPlayerPresent") is not None:
        out["keyPlayerPresent"] = rec["keyPlayerPresent"]
    return out


# PR-25: match-day weather (tools/fetch_weather.py's forecast-endpoint half —
# Open-Meteo, keyless, plain HTTP, disk-cached by (lat,lon,date) so a repeat
# run on the same slate is free). Weather is regional/venue-level, keyed by
# the HOME team's city only (one block per fixture, not per side) — the away
# team plays wherever the home team's ground is.
#
# Gated by ORACLE_FETCH_WEATHER, DEFAULT OFF — NOT a cheap/harmless default-on
# feature. Populating this table means fixtures.ts's toEngineWeather() starts
# setting RunState.pipeline.fetched.weather, which is the ONLY gate on
# @oracle/engine's applyEnvironmentalPenalties (execution/index.ts) — an
# already-live, UNCONDITIONAL lambda adjustment (wind >18.5mph: -8%, rain
# >5mm: -6%) that has been fully dormant since it was ported from the
# original monolith, simply because nothing ever populated fetched.weather
# until this PR. Turning this flag on is therefore a real, immediate pricing
# change on every fixture with adverse conditions, not just a new report
# column — matches the "no λ change without backtest" caveat in the PR-25
# plan. Flip to "on" only as a deliberate owner decision.
#
# Built as a table BEFORE the threaded enrichment pool starts (same
# convention as xg/availability) rather than fetching per-event inside the
# pool, so the sequential, throttled, disk-cached fetch loop below never
# stacks concurrent requests against Open-Meteo from multiple worker threads
# at once.


def _load_weather_table(events: list[dict]) -> dict[tuple[str, str], dict]:
    """One Open-Meteo forecast call per DISTINCT (home-team-city, kickoff
    date) pair across today's slate — typically a few dozen even on a
    90-fixture day, since most fixtures cluster into a handful of leagues/
    cities. Missing coordinate coverage (team outside TEAM_CITY) or any
    fetch failure simply omits that key — degrades to no weather for that
    fixture, never fatal to acquisition. A per-event fetch/parse error is
    caught and skips only that event, so one bad record can't blank out
    weather for the rest of the slate (this loop runs before the
    ThreadPoolExecutor below, so nothing else isolates it)."""
    if os.environ.get("ORACLE_FETCH_WEATHER", "off").strip().lower() != "on":
        return {}
    try:
        import fetch_weather as fw
    except ImportError:
        from tools import fetch_weather as fw  # repo root on sys.path instead of tools/

    table: dict[tuple[str, str], dict] = {}
    # Cache the FETCH RESULT (not just "already fetched") per (lat, lon,
    # date) — two teams sharing a city (Inter/Milan, Roma/Lazio) must both
    # get a table entry from the one shared network call, not just the
    # first team processed. Keying only a "seen" set here previously caused
    # the second team to silently get no weather at all.
    fetched: dict[tuple[float, float, str], dict | None] = {}
    for ev in events:
        home = normalise(ev.get("home", ""))
        date_iso = (ev.get("kickoff_utc") or "")[:10]
        if not home or not date_iso:
            continue
        coords = fw.city_for_team(home)
        if not coords:
            continue
        key = (coords[0], coords[1], date_iso)
        try:
            if key not in fetched:
                fetched[key] = fw.fetch_forecast(coords[0], coords[1], date_iso)
            wx = fetched[key]
            if wx is None:
                continue
            is_adverse = wx["precip_mm"] > fw.ADVERSE_PRECIP_MM or wx["wind_kph"] > fw.ADVERSE_WIND_KPH
            table[(home, date_iso)] = {
                "tempC": round(wx["temp_c"], 1),
                "precipMm": round(wx["precip_mm"], 2),
                "windKph": round(wx["wind_kph"], 1),
                "isAdverse": is_adverse,
            }
        except Exception as exc:  # noqa: BLE001 — one bad event must not blank the slate
            print(f"[weather] skipping {home} {date_iso}: {exc}", flush=True)
            continue
    return table


def _weather_for(table: dict[tuple[str, str], dict], home_team: str, kickoff_utc: str) -> Optional[dict]:
    """Look up today's fixture weather by (normalised home team, date)."""
    date_iso = (kickoff_utc or "")[:10]
    if not date_iso:
        return None
    return table.get((normalise(home_team), date_iso))


# PR-25 item 2: referee assignment + cards-rate (EPL only — see
# tools/fetch_referee_assignments.py's module docstring for the premierleague.
# com scrape + its "no automated discovery yet" limitation, and
# tools/compute_referee_cards.py for the lake-computed shrunk cards rate).
# Both tables are optional/best-effort — a fixture with no referee
# assignment (any non-EPL league, or a week the scraper wasn't run) simply
# gets no referee block, same fail-open convention as xg/availability/weather.
_REFEREE_ASSIGNMENTS_PATH = ROOT / ".tmp" / "oracle-store" / "referee_assignments.json"
_REFEREE_CARDS_PATH = ROOT / ".tmp" / "oracle-store" / "referee_cards.json"

# tools/fetch_live_injuries.py's aggregated live per-fixture injuries/
# suspensions (API-Football /injuries, ANY league, daily-refreshed — see
# that file's module docstring for how this differs from the OTHER two
# injury-adjacent signals: fetch_squad_availability.py's Kaggle squad-value
# proxy (top-5 leagues, feeds SportyBetStats.availability/keyPlayerPresent)
# and fetch_injuries.py's Kaggle season injury-burden CSV. This table is
# optional/best-effort, same fail-open convention as referee/xg/availability/
# weather — a fixture with no entry (fetcher never run, or API-Football
# returned nothing for that fixture) simply gets no liveInjuries block.
_INJURIES_PATH = ROOT / ".tmp" / "oracle-store" / "injuries.json"


def _load_referee_assignments_table() -> dict[tuple[str, str], str]:
    """Load referee_assignments.json, keyed by (normalise(home),
    normalise(away)) -> raw referee display name. Missing/corrupt file or an
    empty assignments list (e.g. --url never given, or the scrape failed
    open) -> empty dict, never fatal."""
    try:
        data = json.loads(_REFEREE_ASSIGNMENTS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    table: dict[tuple[str, str], str] = {}
    for a in data.get("assignments") or []:
        home, away, ref = a.get("home"), a.get("away"), a.get("referee")
        if not home or not away or not ref:
            continue
        table[(normalise(home), normalise(away))] = ref
    return table


def _load_referee_cards_table() -> tuple[dict[str, dict], dict[str, float]]:
    """Load referee_cards.json (tools/compute_referee_cards.py). Returns
    (by_key, league_means) in the SAME shapes that tool writes — by_key keyed
    by "{league}|{normalise_referee(name)}", league_means keyed by league name
    for the fallback path below. Missing/corrupt file -> both empty."""
    try:
        data = json.loads(_REFEREE_CARDS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, {}
    by_key = data.get("byKey") if isinstance(data.get("byKey"), dict) else {}
    league_means = data.get("leagueMeans") if isinstance(data.get("leagueMeans"), dict) else {}
    return by_key, league_means


def _referee_for(
    assignments: dict[tuple[str, str], str],
    cards_by_key: dict[str, dict],
    league_means: dict[str, float],
    home: str,
    away: str,
    league: str,
    league_id: str = "",
) -> Optional[dict]:
    """Look up this fixture's assigned referee + shrunk cards rate.

    [board fact-check 2026-11-30] The cards table covers only the competitions
    tools.compute_referee_cards.league_for_tournament maps from the event's
    Sportradar `league_id`; the SportyBet `league` label is NOT used to pick a
    table league, because Israel's, Kenya's, Russia's... top flights are all
    labelled "Premier League" and were getting the English mean (3.735). Any
    other competition keeps the name with a null rate. A non-person string
    ("The Football Kenya Federation") is rejected -> None.

    None when no assignment exists for this fixture (the common case for any
    non-EPL league, or any week the appointment scraper wasn't run/found
    nothing) — the caller degrades to no referee block, never a crash.

    When an assignment DOES exist but the referee has no entry in the lake's
    cards table (e.g. a newly-promoted official with zero backfill history),
    falls back to that league's overall mean cards rate (cardsRateSrc:
    "league_mean_fallback") rather than dropping the referee entirely — a
    referee IS being appointed either way, so "average referee" is a better
    prior than no signal at all. Only drops to a null rate (rare — would need
    the whole league missing from the lake) while still keeping the name,
    since the assignment itself is still useful context even without a rate.
    """
    ref = assignments.get((normalise(home), normalise(away)))
    if not ref or not _is_person_name(ref):
        return None
    league = _league_for_tournament(league_id)
    if not league:
        return {"name": ref, "cardsRate": None, "cardsRateSrc": None}
    key = f"{league}|{_normalise_referee(ref)}"
    entry = cards_by_key.get(key)
    if entry and isinstance(entry.get("shrunkRate"), (int, float)):
        return {"name": ref, "cardsRate": entry["shrunkRate"], "cardsRateSrc": "empirical"}
    mean = league_means.get(league)
    if isinstance(mean, (int, float)):
        return {"name": ref, "cardsRate": mean, "cardsRateSrc": "league_mean_fallback"}
    return {"name": ref, "cardsRate": None, "cardsRateSrc": None}


def _load_injuries_table() -> dict[tuple[str, str], dict]:
    """Load injuries.json (tools/fetch_live_injuries.py), keyed by
    (normalise(home), normalise(away)) -> {"home": [...], "away": [...],
    "home_count": int, "away_count": int}. Missing/corrupt file or an empty
    injuries list -> empty dict, never fatal.

    [2026-10-12] Unknown-side preservation: tools/fetch_injuries_aimode.py
    writes a side the answer said nothing about as count null / injuries null
    with home_status/away_status "unknown" (see build_entries there). Such a
    side is kept as None count / None players plus its status, never coerced
    to 0 / [] — "the answer did not say" must not read as "confirmed no
    injuries". A legacy entry without *_status keys (API-Football) keeps the
    old `or []` / `or 0` defaults exactly, so golden-era stores replay
    byte-identical."""
    try:
        data = json.loads(_INJURIES_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    table: dict[tuple[str, str], dict] = {}
    for entry in data.get("injuries") or []:
        if not isinstance(entry, dict):
            continue
        home, away = entry.get("home"), entry.get("away")
        if not home or not away:
            continue
        home_status = entry.get("home_status")
        away_status = entry.get("away_status")
        if home_status == "unknown":
            home_players: Optional[list] = None
            home_count: Optional[int] = None
        else:
            home_players = entry.get("home_injuries") or []
            home_count = entry.get("home_count") or 0
        if away_status == "unknown":
            away_players: Optional[list] = None
            away_count: Optional[int] = None
        else:
            away_players = entry.get("away_injuries") or []
            away_count = entry.get("away_count") or 0
        table[(normalise(home), normalise(away))] = {
            "home": home_players,
            "away": away_players,
            "home_count": home_count,
            "away_count": away_count,
            "home_status": home_status,
            "away_status": away_status,
        }
    return table


def _injuries_for(
    table: dict[tuple[str, str], dict], home: str, away: str
) -> Optional[dict]:
    """Look up this fixture's live per-team injuries/suspensions block.

    None when no entry exists for this fixture (the common case whenever
    tools/fetch_live_injuries.py hasn't been run today, or API-Football had
    nothing for this fixture) — the caller degrades to no liveInjuries
    block, never a crash.

    [2026-10-12] A side the store marks "unknown" is emitted as None, never
    {"count": 0}: a null count coerced to 0 would read as "confirmed no
    injuries" downstream. A confirmed zero (count 0, any other status) still
    emits {"count": 0, "players": [...]} exactly as before."""
    entry = table.get((normalise(home), normalise(away)))
    if not entry:
        return None

    def _side(side: str, count_key: str) -> Optional[dict]:
        if entry.get(f"{side}_status") == "unknown":
            return None
        count = entry.get(count_key)
        if count is None:
            return None
        return {"count": count, "players": entry.get(side)}

    return {
        "home": _side("home", "home_count"),
        "away": _side("away", "away_count"),
    }


def _sb_url_family(url: str) -> str:
    """Coarse endpoint family for the enrichment timing telemetry (never raises)."""
    try:
        if "sportradar" in url and "/gismo/" in url:
            return "gismo/" + url.split("/gismo/", 1)[1].split("/", 1)[0]
        if "/factsCenter/" in url:
            return "factsCenter/" + url.split("/factsCenter/", 1)[1].split("?", 1)[0]
    except Exception:
        pass
    return "other"


# [2026-09-19] Enrichment timing telemetry — WHERE the 5.1s/fixture wall time
# goes. Measured live on 2026-09-19: 108 fixtures took 553.5s at 8-way
# (5.12s/fixture) against a ~0.6s/fixture ideal at 8-way, so ~8x of headroom was
# being lost with no way to see whether it was factsCenter, gismo, DNS or
# retries. Aggregate per-endpoint-family seconds + hit/failure counts, logged
# once per enrichment pass; instrumentation is lock-guarded because the pool is
# multi-threaded, and it must never affect the request itself.
_SB_TIMING_LOCK = threading.Lock()
_SB_TIMING: dict[str, float] = {}
_SB_TIMING_HITS: dict[str, int] = {}


def _sb_timing_reset() -> tuple[dict, dict]:
    with _SB_TIMING_LOCK:
        _SB_TIMING.clear()
        _SB_TIMING_HITS.clear()
    # [2026-10-03] a new pass starts with an empty gismo memo (see _gismo_doc)
    with _GISMO_MEMO_LOCK:
        _GISMO_MEMO.clear()
    return _SB_TIMING, _SB_TIMING_HITS


def _sb_timing_record(family: str, seconds: float, ok: bool, kind: str = "") -> None:
    with _SB_TIMING_LOCK:
        _SB_TIMING[family] = _SB_TIMING.get(family, 0.0) + seconds
        _SB_TIMING_HITS["__total"] = _SB_TIMING_HITS.get("__total", 0) + 1
        if not ok:
            _SB_TIMING_HITS["__fail"] = _SB_TIMING_HITS.get("__fail", 0) + 1
            if kind:
                _SB_TIMING_HITS["fail:" + kind] = _SB_TIMING_HITS.get("fail:" + kind, 0) + 1


def _sb_fail_kind(exc: BaseException) -> str:
    """Coarse failure class for the [enrich-timing] line (never raises).
    [2026-10-03] Every failure used to be swallowed as a bare None, so a 683-
    fixture card losing 2,196 calls could not be told apart as rate limiting,
    dead sockets or 404s."""
    import socket
    if isinstance(exc, urllib.error.HTTPError):
        return "http_429" if exc.code == 429 else f"http_{exc.code // 100}xx"
    reason = getattr(exc, "reason", exc)
    if isinstance(exc, (TimeoutError, socket.timeout)) or isinstance(reason, (TimeoutError, socket.timeout)):
        return "timeout"
    if isinstance(exc, (urllib.error.URLError, ConnectionError, OSError)):
        return "conn"
    return "other"


def _sb_get(url: str, timeout: float = 8, attempts: int = 2) -> Optional[dict]:
    """`timeout` / `attempts` are raised only for the one-off heavy event page (see _SB_EVENT_URL): a 1,400-market
    match (Arsenal v Man City) did not fit 8 s and silently came back with no odds (2026-11-29)."""
    _t0 = time.perf_counter()
    _ok = False
    _kind = ""
    try:
        req = urllib.request.Request(url, headers=_SB_HDR)
        # [2026-10-03] One retry on 429/503 (Retry-After, else ~2s jittered).
        # Big cards (683 fixtures) push the 8-way pool hard enough that a
        # throttled answer is the expected failure; a second try is cheap and
        # still bounded (max 2 x 8s socket timeout + ≤5s wait).
        for attempt in range(max(2, attempts)):
            try:
                # [2026-08-30 stall-proof] 15s timeout allowed a single stalled socket to
                # hang a worker for the full window × 12 requests × 289 fixtures = the
                # multi-hour enrichment stall. Sportradar answers in 1-3s normally; 8s
                # bounds a dead socket without cutting healthy ones.
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    data = json.load(r)
                break
            except urllib.error.HTTPError as e:
                if attempt == 0 and e.code in (429, 503):
                    try:
                        wait = float(e.headers.get("Retry-After") or 0)
                    except (TypeError, ValueError):
                        wait = 0.0
                    time.sleep(min(5.0, wait) if wait > 0 else 1.5 + random.random())
                    continue
                raise
            except (TimeoutError, urllib.error.URLError, OSError) as e:
                if attempt < max(2, attempts) - 1 and attempts > 2:   # a slow heavy page is retried; normal calls keep their old bound
                    time.sleep(1.5 + random.random())
                    continue
                raise
        # [2026-09-05 Phase 7] enrichment-phase capture (best-effort, off by default)
        _capture_enrichment_response(url, data)
        _ok = True
        return data
    except Exception as e:
        _kind = _sb_fail_kind(e)
        return None
    finally:
        _sb_timing_record(_sb_url_family(url), time.perf_counter() - _t0, _ok, _kind)


# [2026-10-03] Per-pass gismo memo. ~9 of the ~26 gismo calls per fixture are
# season-level (stats_season_tables/goals/overunder/fixtures/topgoals/...) and
# identical for every fixture in the same league, but were re-fetched per
# fixture — thousands of duplicate calls on a 683-fixture card, which is what
# tipped Sportradar into failing ~30% of requests. One Future per query: the
# first thread fetches, concurrent callers for the same query wait on it.
# None results are memoised too (a dead season is not retried 40x). Cleared by
# _sb_timing_reset() at the start of every enrichment pass.
_GISMO_MEMO_LOCK = threading.Lock()
_GISMO_MEMO: dict = {}


def _gismo_doc(query: str) -> Optional[dict]:
    """Return first doc's data dict from a gismo response, or None on any failure."""
    from concurrent.futures import Future
    # Only season-level docs (`stats_season_x/{season}`) repeat across fixtures;
    # memoising per-match/per-team docs would just hold ~15 large dicts per
    # fixture in RAM for the whole pass.
    if not (query.startswith("stats_season_") and query.count("/") == 1):
        fetched = _gismo_doc_fetch(query)
        return None if fetched is _GISMO_TRANSIENT else fetched
    with _GISMO_MEMO_LOCK:
        fut = _GISMO_MEMO.get(query)
        owner = fut is None
        if owner:
            fut = Future()
            _GISMO_MEMO[query] = fut
    if not owner:
        return fut.result()
    try:
        val = _gismo_doc_fetch(query)
    except BaseException:
        val = _GISMO_TRANSIENT
    if val is _GISMO_TRANSIENT:
        # HTTP-level failure (after _sb_get's retry): don't pin None on the
        # whole league for the rest of the pass — callers already waiting get
        # None, later callers try again.
        val = None
        with _GISMO_MEMO_LOCK:
            if _GISMO_MEMO.get(query) is fut:
                del _GISMO_MEMO[query]
    fut.set_result(val)
    return val


_GISMO_TRANSIENT = object()


def _gismo_doc_fetch(query: str):
    j = _sb_get(_SB_GISMO.format(q=query))
    if j is None:
        return _GISMO_TRANSIENT
    if not j:
        return None
    docs = j.get("doc", [])
    if not docs:
        return None
    doc = docs[0]
    if doc.get("event") == "exception":
        return None
    return doc.get("data")


def _p_sb(outcome: dict) -> dict:
    """[PR 9] SportyBet's own ``probability`` for an outcome as ``{"p_sb": float}``, or ``{}``.

    Live 2026-11-24 (factsCenter/event): every outcome carries ``probability`` as a
    10-decimal STRING in 0-1 ("0.7041360000") beside ``voidProbability``; the 1X2 trio sums
    to 1.0. Omitted (not nulled) when missing or out of range, so a payload without it
    produces the old outcome dict unchanged. Logged only: nothing prices on it."""
    try:
        p = float(outcome.get("probability"))
    except (TypeError, ValueError):
        return {}
    return {"p_sb": round(p, 6)} if 0.0 < p <= 1.0 else {}


def _parse_all_markets(markets_data: dict) -> list[dict]:
    """Generic capture of EVERY market SportyBet returns for a fixture (a live
    fixture carries 900+ markets — machine-verified 2026-06-23 against
    sr:match:66457034, Portugal vs Uzbekistan: 951 markets, including named
    exotics like "Home To Win Either Half" (id 50), "Both Halves Under X.5"
    (id 59), "1st Half - Over/Under" (id 68), "2nd Half - Total" (id 90)).

    Hand-picking market-by-market (the old _parse_odds approach) cannot keep
    up with SportyBet's catalogue or its own additions over time, so this
    captures the full markets[] array in a stable generic shape instead. Each
    outcome's `desc` field is already a human-readable label (e.g. "Over 1.5",
    "Yes", "Under 1") straight from the API — no separate id→label table needed.
    Cheap: ~900 small dicts is a few hundred KB of JSON per fixture, written
    once per scrape.
    """
    out: list[dict] = []
    for market in markets_data.get("markets") or []:
        outcomes = [
            {"id": str(o.get("id", "")), "desc": o.get("desc"), "odds": o.get("odds"), **_p_sb(o)}
            for o in market.get("outcomes") or []
            if o.get("odds")
        ]
        if not outcomes:
            continue
        out.append({
            "id": str(market.get("id", "")),
            "name": market.get("name"),
            "desc": market.get("desc"),
            "group": market.get("group"),
            "specifier": market.get("specifier"),
            "outcomes": outcomes,
        })
    return out


def _spec_num(spec: Optional[str], key: str) -> Optional[float]:
    """Parse one numeric value out of a `k=v|k2=v2` specifier.

    SportyBet puts the Asian-handicap line in the MARKET specifier
    ("hcp=-0.5"), never on the outcome — the old code read
    `outcome["handicap"]`, which SportyBet does not send, so the whole AH family
    parsed as null on 224/224 fixtures (overhaul D1).
    """
    if not spec or not key:
        return None
    for part in spec.split("|"):
        k, _, v = part.partition("=")
        if k.strip() != key:
            continue
        try:
            return float(v.strip())
        except (TypeError, ValueError):
            return None
    return None


def _fmt_line(line: float) -> str:
    """Canonical ladder key for an AH line: "-0.5", "0", "1", "1.5"."""
    if line == int(line):
        return str(int(line))
    return f"{line:g}"


def _parse_odds(markets_data: dict) -> dict:
    """Extract 1X2, OU1.5/2.5/3.5, team-totals, BTTS, DC, DNB, AH odds from
    factsCenter/event markets.

    Market IDs (machine-verified live 2026-06-15 against sr:match:67126172, and
    re-verified against the frozen 2026-10-02 golden on all 224 events — D1):
      1=1X2, 18=Over/Under (total goals), 19=Home O/U, 20=Away O/U,
      10=Double Chance (9=1X, 10=12, 11=X2), 29=GG/NG (74=Yes, 76=No),
      11=Draw No Bet (4=Home, 5=Away), 16=Asian Handicap (1714=Home, 1715=Away).

    [2026-10-02 overhaul D1] EVERY branch matches on the market ID alone. The
    old code also matched on substrings of the display `name`, which the
    half-time variants share verbatim — `"1st Half - Draw No Bet"` therefore
    overwrote the full-time DNB on 221/224 fixtures, and the same for BTTS and
    AH. Names are display text; only `id` + `specifier` are reliable.

    Two more D1 corrections, both silent 224/224 losses before:
      * DNB outcome ids were 5/6; SportyBet's are 4 (Home) and 5 (Away), so
        `dnb.away` was null everywhere and `dnb.home` held a 2nd-half price.
      * the AH line lives in the specifier (`hcp=-0.5`) and the outcome desc
        ("Home (-0.5)"), not on `outcome["handicap"]`, so AH never parsed.
        The full ladder is now captured in `ahLadder`; `ah` keeps the
        closest-to-zero line for back-compat with existing consumers.
    """
    result: dict[str, Optional[dict]] = {
        "1x2": None, "ou15": None, "ou25": None, "ou35": None,
        "tt_home_05": None, "tt_away_05": None,
        "btts": None, "dc": None, "dnb": None, "ah": None,
    }
    ladder: dict[str, dict] = {}

    def _ou_line_key(spec: Optional[str]) -> Optional[str]:
        """Map a 'total=<line>' specifier to the ou15/ou25/ou35 result key."""
        if not spec:
            return None
        line = spec.split("total=", 1)[-1].strip() if "total=" in spec else ""
        return {"1.5": "ou15", "2.5": "ou25", "3.5": "ou35"}.get(line)

    def _fill_over_under(market: dict, target: dict) -> None:
        """Populate {over,under} from an O/U market's outcomes (id 12=over, 13=under)."""
        for o in market.get("outcomes") or []:
            odds_val = o.get("odds")
            if not odds_val:
                continue
            oid = str(o.get("id", ""))
            desc = (o.get("desc") or o.get("name") or "").lower()
            if oid == "12" or desc.startswith("over"):
                target["over"] = odds_val
            elif oid == "13" or desc.startswith("under"):
                target["under"] = odds_val

    for market in markets_data.get("markets") or []:
        mid = str(market.get("id", ""))
        spec = market.get("specifier")
        outcomes = {str(o.get("id", "")): o.get("odds") for o in market.get("outcomes") or []}

        if mid == "1":
            # outcomes: 1=home, 2=draw, 3=away
            result["1x2"] = {
                "home": outcomes.get("1"), "draw": outcomes.get("2"), "away": outcomes.get("3"),
            }
        elif mid == "18":
            # Total-goals Over/Under — one market per line, line in the specifier.
            key = _ou_line_key(spec)
            if key:
                result[key] = result.get(key) or {}
                _fill_over_under(market, result[key])  # type: ignore[arg-type]
        elif mid == "19" and spec == "total=0.5":
            # Home team total Over/Under 0.5 → engine label "Home Total Over 0.5".
            result["tt_home_05"] = result.get("tt_home_05") or {}
            _fill_over_under(market, result["tt_home_05"])  # type: ignore[arg-type]
        elif mid == "20" and spec == "total=0.5":
            # Away team total Over/Under 0.5 → engine label "Away Total Over 0.5".
            result["tt_away_05"] = result.get("tt_away_05") or {}
            _fill_over_under(market, result["tt_away_05"])  # type: ignore[arg-type]
        elif mid == "10":
            # Double Chance: outcomes 9=1X, 10=12, 11=X2.
            result["dc"] = {
                "1x": outcomes.get("9"), "12": outcomes.get("10"), "x2": outcomes.get("11"),
            }
        elif mid == "11":
            # Draw No Bet, FULL TIME. Outcome ids 4=Home, 5=Away.
            pair = {"home": outcomes.get("4"), "away": outcomes.get("5")}
            if pair["home"] or pair["away"]:
                result["dnb"] = pair
        elif mid == "29":
            # GG/NG, FULL TIME. Outcome ids 74=Yes, 76=No.
            pair = {"yes": outcomes.get("74"), "no": outcomes.get("76")}
            if pair["yes"] or pair["no"]:
                result["btts"] = pair
        elif mid == "16":
            # Asian Handicap, FULL TIME — one market per line. Outcome ids
            # 1714=Home, 1715=Away; the line is in the specifier, never on the
            # outcome (the old `o["handicap"]` read was always None).
            line = _spec_num(spec, "hcp")
            if line is not None:
                pair = {"home": outcomes.get("1714"), "away": outcomes.get("1715")}
                if pair["home"] or pair["away"]:
                    ladder[_fmt_line(line)] = pair

    if ladder:
        result["ahLadder"] = ladder
        # Back-compat: the closest-to-zero line keeps the old {line,home,away}
        # shape so existing consumers keep working while they migrate to
        # ahLadder (D1 consumer list).
        best_key = min(ladder, key=lambda k: abs(float(k)))
        best = ladder[best_key]
        if best.get("home") or best.get("away"):
            result["ah"] = {"line": float(best_key), "home": best["home"], "away": best["away"]}

    return result


def _parse_half_markets(markets_data: dict) -> dict:
    """Typed accessors for the named half-related exotics on top of the generic
    _parse_all_markets capture — these are the markets users actually mention by
    name (Win Either Half, half-time/2nd-half O/U, Both Halves Over/Under) and
    that the booking layer (apps/booking/src/marketMap.ts) already recognises
    by label, so the sidecar should carry their odds too instead of only the
    market name. IDs verified live 2026-06-23 against sr:match:66457034:
      50=Home To Win Either Half, 51=Away To Win Either Half (outcomes 74=Yes/76=No)
      58=Both Halves Over X.5, 59=Both Halves Under X.5 (outcomes 74=Yes/76=No, line in specifier)
      68=1st Half O/U, 90=2nd Half - Total (outcomes 12=Over/13=Under, line in specifier)
      69=1st Half Home O/U, 70=1st Half Away O/U, 91=2nd Half Home Total, 92=2nd Half Away Total
    """
    result: dict[str, Optional[dict]] = {
        "win_either_half": None, "both_halves_ou": None,
        "ht_ou": {}, "h2_ou": {},
        "ht_team_ou": {}, "h2_team_ou": {},
    }

    def _yes_no(outcomes: dict) -> dict:
        return {"yes": outcomes.get("74"), "no": outcomes.get("76")}

    def _over_under(outcomes: dict) -> dict:
        return {"over": outcomes.get("12"), "under": outcomes.get("13")}

    def _line_key(spec: Optional[str]) -> Optional[str]:
        if not spec or "total=" not in spec:
            return None
        return spec.split("total=", 1)[-1].strip()

    win_either_half: dict[str, Optional[dict]] = {}
    for market in markets_data.get("markets") or []:
        mid = str(market.get("id", ""))
        spec = market.get("specifier")
        outcomes = {str(o.get("id", "")): o.get("odds") for o in market.get("outcomes") or [] if o.get("odds")}
        if not outcomes:
            continue

        if mid == "50":
            win_either_half["home"] = _yes_no(outcomes)
        elif mid == "51":
            win_either_half["away"] = _yes_no(outcomes)
        elif mid in ("58", "59"):
            line = _line_key(spec)
            if line:
                result["both_halves_ou"] = result["both_halves_ou"] or {}
                result["both_halves_ou"][line] = result["both_halves_ou"].get(line) or {}  # type: ignore[union-attr]
                result["both_halves_ou"][line]["over" if mid == "58" else "under"] = _yes_no(outcomes).get("yes")  # type: ignore[index]
        elif mid == "68":
            line = _line_key(spec)
            if line:
                result["ht_ou"][line] = _over_under(outcomes)  # type: ignore[index]
        elif mid == "90":
            line = _line_key(spec)
            if line:
                result["h2_ou"][line] = _over_under(outcomes)  # type: ignore[index]
        elif mid in ("69", "70"):
            line = _line_key(spec)
            if line:
                side = "home" if mid == "69" else "away"
                result["ht_team_ou"].setdefault(side, {})[line] = _over_under(outcomes)  # type: ignore[index]
        elif mid in ("91", "92"):
            line = _line_key(spec)
            if line:
                side = "home" if mid == "91" else "away"
                result["h2_team_ou"].setdefault(side, {})[line] = _over_under(outcomes)  # type: ignore[index]

    if win_either_half:
        result["win_either_half"] = win_either_half

    return result


def _parse_combo_markets(markets_data: dict) -> dict:
    """Typed accessors for the joint 1X2+BTTS / 1X2+O-U / O-U+BTTS combo markets
    on top of the generic _parse_all_markets capture, feeding the engine's BLOCK
    12 (packages/engine/src/execution/index.ts). IDs verified live 2026-06-29
    against the Brazil vs Japan fixture (45 combo-group entries present):
      35=1X2 & GG/NG (outcomes 78=Home&Yes, 80=Home&No, 82=Draw&Yes, 84=Draw&No,
         86=Away&Yes, 88=Away&No)
      37=1X2 & Over/Under (line in specifier "total=<line>"; outcomes 794=Home&Under,
         796=Home&Over, 798=Draw&Under, 800=Draw&Over, 802=Away&Under, 804=Away&Over)
      36=Over/Under & GG/NG (line in specifier; outcomes are Over&Yes/Over&No/Under&Yes/Under&No
         — exact ids vary by line, matched by outcome desc instead of id)
    """
    result: dict[str, Optional[dict]] = {
        "1x2_btts": None, "ou_btts": {}, "1x2_ou": {},
    }

    def _line_key(spec: Optional[str]) -> Optional[str]:
        if not spec or "total=" not in spec:
            return None
        return spec.split("total=", 1)[-1].strip()

    for market in markets_data.get("markets") or []:
        mid = str(market.get("id", ""))
        spec = market.get("specifier")
        outcomes = market.get("outcomes") or []
        by_id = {str(o.get("id", "")): o.get("odds") for o in outcomes if o.get("odds")}
        if not by_id:
            continue

        if mid == "35":
            result["1x2_btts"] = {
                "home_yes": by_id.get("78"), "home_no": by_id.get("80"),
                "draw_yes": by_id.get("82"), "draw_no": by_id.get("84"),
                "away_yes": by_id.get("86"), "away_no": by_id.get("88"),
            }
        elif mid == "37":
            line = _line_key(spec)
            if line:
                result["1x2_ou"][line] = {  # type: ignore[index]
                    "home_under": by_id.get("794"), "home_over": by_id.get("796"),
                    "draw_under": by_id.get("798"), "draw_over": by_id.get("800"),
                    "away_under": by_id.get("802"), "away_over": by_id.get("804"),
                }
        elif mid == "36":
            line = _line_key(spec)
            if line:
                cell: dict[str, Optional[str]] = {}
                for o in outcomes:
                    desc = (o.get("desc") or "").lower()
                    odds_val = o.get("odds")
                    if not odds_val:
                        continue
                    if "over" in desc and "yes" in desc:
                        cell["over_yes"] = odds_val
                    elif "over" in desc and "no" in desc:
                        cell["over_no"] = odds_val
                    elif "under" in desc and "yes" in desc:
                        cell["under_yes"] = odds_val
                    elif "under" in desc and "no" in desc:
                        cell["under_no"] = odds_val
                if cell:
                    result["ou_btts"][line] = cell  # type: ignore[index]

    return result


def _parse_form(form_data: dict) -> Optional[dict]:
    """Extract last-5 W/D/L from stats_match_form response.

    Live gismo shape: teams.{home,away} = {team:{name,…}, form:[{type:"W"},…]}.
    `form` is a list of recent-results objects (most-recent-first), not a string.
    """
    if not form_data:
        return None
    teams = form_data.get("teams", {})
    out: dict[str, dict] = {}
    for side in ("home", "away"):
        team = teams.get(side) or {}
        form_list = team.get("form") or []
        # Newest-first → take the most recent 5, normalise to W/D/L letters.
        letters = [
            (f.get("type") or "").upper()
            for f in form_list
            if isinstance(f, dict) and (f.get("type") or "").upper() in ("W", "D", "L")
        ][:5]
        name = (team.get("team") or {}).get("name") or team.get("name")
        # Current streak, derived from last5 (most-recent-first): length of the
        # leading run of identical results. Signed: +N win streak, -N loss streak,
        # 0 when the most recent match was a draw (no streak direction).
        streak = 0
        if letters:
            if letters[0] == "D":
                streak = 0
            else:
                run = 1
                for ch in letters[1:]:
                    if ch == letters[0]:
                        run += 1
                    else:
                        break
                streak = run if letters[0] == "W" else -run
        out[side] = {
            "name": name,
            "last5": "".join(letters),
            "w": letters.count("W"),
            "d": letters.count("D"),
            "l": letters.count("L"),
            "streak": streak,
        }
    return out or None


def _parse_standings(tables_data: dict, home_id: Optional[int], away_id: Optional[int]) -> Optional[dict]:
    """Extract league position, points, goals, and win/draw/loss record for both
    teams from stats_season_tables.

    Live gismo shape: tables[0].tablerows[] where each row has team:{_id,…} and
    totals fields pointsTotal / total (matches played) / goalsForTotal /
    goalsAgainstTotal / winTotal / drawTotal / lossTotal / goalDiffTotal. (The
    old tot_pts/tot_sp/_id schema was never returned.) winTotal/drawTotal/
    lossTotal/goalDiffTotal confirmed live-present in the same row already
    being read for pos/points/played/gf/ga (2026-07-20) — previously fetched
    but discarded.

    [2026-10-07 WS2 review fix 2] `tableSize`, from the table's own `totalrows`.
    The two per-team rows carry no league-table size, so "bottom 3" was
    undecidable downstream and §4.1's relegation half of the motivation rule
    could not be evaluated without inventing one — and an invented 20 would
    misprice 8th place in a ten-team league as a relegation fight.

    WHY `totalrows` AND NOT `len(tablerows)`: the two disagree, and the payload
    says which is right. A live 2026-10-07 capture of a World Cup group table
    reports `totalrows: 4` with only 2 `tablerows` in the page (the group is
    still being paginated), while a Premier League table reports
    `totalrows: 20` with 20 rows. `len()` would report a 2-team league for that
    group — under which "bottom 3" is every team, i.e. the rule would fire on
    all of them. `totalrows` is the table's own declared size.

    Emitted ONLY when the payload carries it (see the omit-rather-than-null
    convention above): `tableSize` is absent on a table that does not expose it,
    and the consumer skips the bottom-3 half rather than guessing.

    [2026-10-14 multi-table fix] Group-stage / split-season payloads carry
    SEVERAL tables (AFC Champions League Two: 8 groups of 4; Russian Cup: 4;
    Copa Venezuela: 5; Primera LPF: 4 splits). The old code read ONLY
    ``tables[0]``, so any tie whose teams play in another group parsed as
    "standings missing" even though the endpoint returned their rows. Now every
    table is searched for a table containing BOTH teams; among those, the one
    with the most played (then the first) wins. When no table holds both sides
    the legacy tables[0] partial behaviour is kept (a one-sided row is still
    better than nothing for diagnostics, and the engine gates it the same way).
    """
    if not tables_data:
        return None
    tables = (tables_data.get("tables") or []) if isinstance(tables_data, dict) else []
    if not tables:
        return None

    def _venue_split(row: dict) -> dict:
        """Per-venue table halves (WS6 D1). Live gismo shape (2026-10-16,
        season 145948): each tablerow carries the venue columns
        winHome/drawHome/lossHome/goalsForHome/goalsAgainstHome/pointsHome/posHome
        plus a per-venue played count under the `home`/`away` keys, and the Away
        equivalents. `home played` = the row's own `home` count when present,
        else winHome+drawHome+lossHome (the plan's stated identity). Returns
        {} when the row carries no venue columns (old/thin payloads), so the
        key is omitted rather than emitting nulls.
        """
        out: dict[str, dict] = {}
        for suffix, played_key in (("Home", "home"), ("Away", "away")):
            block: dict[str, object] = {}
            for src, out_key in (
                (f"win{suffix}", "w"),
                (f"draw{suffix}", "d"),
                (f"loss{suffix}", "l"),
                (f"goalsFor{suffix}", "gf"),
                (f"goalsAgainst{suffix}", "ga"),
                (f"points{suffix}", "points"),
                (f"pos{suffix}", "pos"),
            ):
                v = row.get(src)
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    block[out_key] = v
            played = row.get(played_key)
            if isinstance(played, (int, float)) and not isinstance(played, bool):
                block["played"] = played
            elif all(k in block for k in ("w", "d", "l")):
                block["played"] = block["w"] + block["d"] + block["l"]
            if block:
                out[played_key] = block
        return out

    def _entries(rows: list) -> dict:
        found: dict[str, dict] = {}
        for row in rows:
            tid = (row.get("team") or {}).get("_id")
            # Guard against None ids: a malformed row with no team._id must not match
            # when home_id/away_id are themselves None (mirrors _parse_goals).
            if tid is not None and tid in (home_id, away_id):
                label = "home" if tid == home_id else "away"
                entry = {
                    "pos": row.get("pos"),
                    "points": row.get("pointsTotal"),
                    "played": row.get("total"),
                    "gf": row.get("goalsForTotal"),
                    "ga": row.get("goalsAgainstTotal"),
                }
                # WS6 D1: the home/away halves of the same row (previously
                # downloaded and discarded — only the overall total was kept).
                venue = _venue_split(row)
                if venue:
                    entry["venue"] = venue
                # w/d/l/diff omitted entirely (not set to None) when the source
                # row lacks them — matches this file's "never fabricate, omit
                # rather than null" convention (see _parse_disciplinary) and
                # keeps the base 5-field shape's existing callers/tests untouched.
                for key, out_key in (
                    ("winTotal", "w"),
                    ("drawTotal", "d"),
                    ("lossTotal", "l"),
                    ("goalDiffTotal", "diff"),
                ):
                    v = row.get(key)
                    if v is not None:
                        entry[out_key] = v
                found[label] = entry
            if len(found) == 2:
                break
        return found

    def _played(e: dict) -> int:
        p = e.get("played")
        return p if isinstance(p, int) and not isinstance(p, bool) else -1

    best: dict | None = None
    best_size: int | None = None
    best_idx = 0
    best_min_played = -1
    for idx, table in enumerate(tables):
        rows = table.get("tablerows", []) or []
        found = _entries(rows)
        if len(found) == 2:
            mp = min(_played(found["home"]), _played(found["away"]))
            if mp > best_min_played:
                best, best_min_played, best_idx = found, mp, idx
                size = table.get("totalrows")
                best_size = (int(size) if isinstance(size, (int, float))
                             and not isinstance(size, bool) and size >= 2 else None)
    if best is not None:
        if best_size is not None:
            best["tableSize"] = best_size
        return best
    # Legacy fallback: no single table holds both sides — parse tables[0]
    # partially (one-sided or empty), exactly as before this fix.
    table = tables[0]
    rows = table.get("tablerows", []) or []
    result: dict[str, Optional[dict]] = _entries(rows)
    if not result:
        return None
    # Table-level, not row-level, so it is stamped on the standings object
    # itself rather than duplicated into both sides. Emitted only when the
    # upstream table declares a usable size; there is deliberately no default.
    size = table.get("totalrows")
    if isinstance(size, (int, float)) and not isinstance(size, bool) and size >= 2:
        result["tableSize"] = int(size)
    return result


def standings_status(
    tables_data: dict | None,
    season_id: Optional[int],
    standings: Optional[dict],
) -> str:
    """One-word acquisition verdict for the standings fetch (2026-10-14).

    Stamped into ``statscoverage["standings_status"]`` (a loose dict, additive
    + fail-open like the granular telemetry below). Lets the report tell a
    knockout cup with no table (``tables_empty`` — the J.League Cup case, where
    ``statscoverage.leaguetable`` is True but the endpoint returns ``data: []``)
    apart from a parse miss. Values: ``found`` / ``found_partial`` /
    ``tables_empty`` / ``no_table_with_both_teams`` / ``no_season_id`` /
    ``no_tables_payload``.
    """
    if not season_id:
        return "no_season_id"
    if tables_data is None:
        return "no_tables_payload"
    tables = (tables_data.get("tables") or []) if isinstance(tables_data, dict) else []
    if not tables or not any((t.get("tablerows") or []) for t in tables):
        return "tables_empty"
    if not standings:
        return "no_table_with_both_teams"
    if "home" in standings and "away" in standings:
        return "found"
    return "found_partial"


# [2026-10-03 A1] stats_season_goals sums a goals-by-MINUTE breakdown, i.e. only
# goals Sportradar recorded a minute for. Cymru Premier 143528 live: league
# totals {"scoredsum": 124, "matches": 88} = 1.41 goals/match (real ~2.7), and
# Connah's Quay showed scoredsum 4 against a table gf of 27. Any league whose
# own total sits below this is under-recorded, so its per-team rows are wrong.
_SEASON_GOALS_MIN_LEAGUE_GPM = 1.6


def _season_goals_league_gpm(goals_data: Optional[dict]) -> Optional[float]:
    """League-wide goals per match implied by stats_season_goals `totals`
    (the coverage signal for the minute-breakdown undercount), or None."""
    totals = (goals_data or {}).get("totals")
    if not isinstance(totals, dict):
        return None
    scored, matches = totals.get("scoredsum"), totals.get("matches")
    if not isinstance(scored, (int, float)) or not isinstance(matches, (int, float)) or matches <= 0:
        return None
    return scored / matches


def _parse_goals(
    goals_data: dict,
    home_id: Optional[int],
    away_id: Optional[int],
    home_uid: Optional[int] = None,
    away_uid: Optional[int] = None,
) -> Optional[dict]:
    """Extract per-team avg goals scored/conceded from stats_season_goals.

    Live gismo shape: teams is keyed by array index ("0","1",…) — NOT by team id —
    and each entry holds team:{_id,…}, scoredsum, concededsum, matches. The per-game
    average is derived (scoredsum / matches). (The old avgGoalsFor/Against fields and
    id-keyed lookup were never returned by this endpoint.)

    [2026-10-02 overhaul D2] Three corrections, all verified against the frozen
    2026-10-02 golden:
      * the `_id`-vs-`uid` trap that already bit H2H / season-overunder
        (documented at :2890) — the row is now indexed by BOTH `team._id` and
        `team.uid` and each side is looked up by both its ids, because
        stats_season_goals is keyed by whichever the endpoint chose;
      * a side whose scored AND conceded totals are both 0 while it has played
        ≥3 matches is a PLACEHOLDER, not a real 0.0/0.0 scoring rate — three
        Danish fixtures shipped exactly that. Emitted as absent + a
        `[scrape] WARN zero-placeholder goals` line (D4: zero is not missing,
        and missing is not zero — a fake 0 makes the engine's `?? leagueGpg/2`
        fallback unreachable and earns the row a DQS bonus for "goals present");
      * every side now carries `n` (matches) and `src`, so downstream weighting
        can distinguish a 1-game sample from a 30-game one.
    """
    if not goals_data:
        return None
    raw = goals_data.get("teams", {})
    entries = (
        list(raw.values()) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
    )
    by_id: dict[int, dict] = {}
    for e in entries:
        if not isinstance(e, dict):
            continue
        team = e.get("team") or {}
        for key in ("_id", "uid"):
            tid = team.get(key)
            if isinstance(tid, int) and tid not in by_id:
                by_id[tid] = e
    result: dict[str, Optional[dict]] = {}
    for label, ids in (("home", (home_id, home_uid)), ("away", (away_id, away_uid))):
        entry = None
        for tid in ids:
            if tid is not None and tid in by_id:
                entry = by_id[tid]
                break
        if not entry:
            continue
        played = entry.get("matches")
        scored = entry.get("scoredsum")
        conceded = entry.get("concededsum")
        if not isinstance(played, int) or played <= 0:
            continue
        zero_placeholder = (
            played >= 3
            and (not isinstance(scored, (int, float)) or scored == 0)
            and (not isinstance(conceded, (int, float)) or conceded == 0)
        )
        if zero_placeholder:
            team_name = ((entry.get("team") or {}).get("name")) or label
            print(f"[scrape] WARN zero-placeholder goals {team_name} ({played} matches) - emitted as absent")
            continue
        result[label] = {
            "avg_scored": round(scored / played, 3) if isinstance(scored, (int, float)) else None,
            "avg_conceded": round(conceded / played, 3) if isinstance(conceded, (int, float)) else None,
            "n": played,
            "src": "season_goals",
        }
    return result or None


def _derive_goals_from_standings(standings: Optional[dict]) -> Optional[dict]:
    """D2 tier 2: season scoring rates from the league table's goals for/against.

    The league table already carries `gf`/`ga`/`played` for both sides on 126 of
    the 224 golden fixtures, yet `stats.goals` was present on only 51 - so the
    expected-goals inputs were missing on a third of the slate for no good
    reason. Deriving them here is arithmetic on data already fetched, not a new
    request. Emitted with `src: "standings"` so nothing downstream can mistake
    it for the stats_season_goals row (a different endpoint, same claim).
    """
    if not standings:
        return None
    derived: dict[str, dict] = {}
    for label in ("home", "away"):
        row = standings.get(label)
        if not isinstance(row, dict):
            continue
        played = row.get("played")
        gf = row.get("gf")
        ga = row.get("ga")
        if not isinstance(played, int) or played < 1:
            continue
        if not isinstance(gf, (int, float)) or not isinstance(ga, (int, float)):
            continue
        if gf == 0 and ga == 0 and played >= 3:
            continue  # same placeholder guard as D4 - a 0/0 table row is not data
        derived[label] = {
            "avg_scored": round(gf / played, 3),
            "avg_conceded": round(ga / played, 3),
            "n": played,
            "src": "standings",
        }
    return derived or None


def merge_goals(
    goals: Optional[dict], standings: Optional[dict], league_gpm: Optional[float] = None
) -> Optional[dict]:
    """League-table derivation first, `stats_season_goals` only where the table is silent.

    Per side independently.

    [2026-10-03 A1] Precedence INVERTED (it was "never overwrite a real row with
    a derived one"). The season_goals "real" row is a sum of a goals-by-minute
    breakdown and undercounts massively on low-coverage leagues (Connah's Quay:
    scoredsum 4, concededsum 3 vs table gf 27 / ga 8 over 11 played; 40/920
    team-sides on one card disagreed with the table by >0.35 goals/game and
    those wrong rates drove fake edges). The table is the results tally, so it
    wins. A season_goals row survives only for a side with no table row, and is
    dropped there too when `league_gpm` (see _season_goals_league_gpm) is below
    _SEASON_GOALS_MIN_LEAGUE_GPM - absent beats wrong; the engine falls back to
    league baselines.
    """
    derived = _derive_goals_from_standings(standings)
    if not goals and not derived:
        return None
    merged: dict[str, dict] = {}
    for label in ("home", "away"):
        real = (goals or {}).get(label)
        fallback = (derived or {}).get(label)
        # [2026-10-02 D4 gap closed in the MERGE] "Never overwrite a real row with
        # a derived one" is the right rule, but it was applying "real" to a 0/0
        # PLACEHOLDER as though it were a measurement. Both producers guard
        # against emitting one (`_parse_goals`, `_derive_goals_from_standings`
        # each drop a 0/0 row at played >= 3), but the row arriving here from the
        # sidecar can predate those guards and carry no `n` to prove a sample
        # exists.
        #
        # Measured on the frozen 2026-10-02 capture: Naestved BK v Nykoebing
        # arrived with goals = {0.0, 0.0} on BOTH sides, while its league table
        # carried played 9 / gf 13 / ga 11 - i.e. 1.44 scored and 1.22 conceded
        # per game, real and available. The 0.0 won, so the engine priced the
        # fixture's goals markets off a team that scores nothing. That is D4's
        # exact failure ("a fake 0 makes the engine's `?? leagueGpg/2` fallback
        # unreachable and earns the row a DQS bonus for 'goals present'") arriving
        # through the one door the guards did not cover.
        if isinstance(fallback, dict):
            # [2026-10-03 review F7] Split-phase leagues (Apertura/Clausura, split
            # rounds) restart the table: played 2 beat season_goals n 30. The
            # season row wins only when it is provably the bigger sample AND
            # cannot be an undercount (minute-bucket sums only undercount, so
            # avg_scored >= table avg) AND its league passes the gpm floor.
            # Equal/smaller n, or any disagreement downward, keeps the table.
            if (
                isinstance(real, dict)
                and not _is_zero_placeholder(real)
                and isinstance(real.get("n"), int)
                and real["n"] > fallback["n"]
                and (league_gpm is None or league_gpm >= _SEASON_GOALS_MIN_LEAGUE_GPM)
                and isinstance(real.get("avg_scored"), (int, float))
                and real["avg_scored"] >= fallback["avg_scored"]
            ):
                merged[label] = real
                continue
            merged[label] = fallback
            continue
        if (
            isinstance(real, dict)
            and league_gpm is not None
            and league_gpm < _SEASON_GOALS_MIN_LEAGUE_GPM
        ):
            continue
        if isinstance(real, dict) and not _is_zero_placeholder(real):
            merged[label] = real
            continue
        # No derived row either: keep the placeholder ONLY if it is all we have,
        # and say so in `src` so nothing downstream reads it as a measurement.
        if isinstance(real, dict):
            merged[label] = {**real, "src": "unverified-zero-placeholder"}
    return merged or None


def repair_goals_block(stats: dict) -> dict:
    """[2026-10-03 A1] Return a copy of an already-scraped sidecar `stats` dict
    with `goals` recomputed table-first from its own `standings`. The league
    gpm is not stored in the sidecar, so only the table-first rule applies here
    (a no-table season_goals row is kept). Pure; never mutates the input."""
    out = dict(stats or {})
    merged = merge_goals(out.get("goals"), out.get("standings"))
    if merged:
        out["goals"] = merged
    else:
        out.pop("goals", None)
    return out


def repair_event_goals(event: dict) -> dict:
    """[2026-10-03 A1] Repair one sidecar event in place: table-first goals, then
    regenerate the proxy xG that was derived from the old (wrong) rates. Only
    sides whose xG src is a `gismo-proxy*` tag are dropped and refilled; real xG
    (any other src) is never overwritten. Mutates and returns the event."""
    stats = event.get("stats")
    if not isinstance(stats, dict):
        return event
    event["stats"] = repair_goals_block(stats)
    xg = event.get("xg")
    if isinstance(xg, dict):
        old_proxy_xgf: dict[str, object] = {}
        for side in ("home", "away"):
            cur = xg.get(side)
            if isinstance(cur, dict) and str(cur.get("src") or "").startswith("gismo-proxy"):
                old_proxy_xgf[side] = cur.get("xgf")
                xg[side] = None
        # [2026-10-03 review F6] apply_xg_proxy fills a side's xga from the
        # opposing xgf only when None, so a REAL side whose xga was copied from
        # the (old, wrong) opposing proxy kept it. Provenance: a real side's xga
        # that equals the old proxy's xgf was copied (a measured xGA matching a
        # proxy to full precision is not a coincidence we keep) - clear it so
        # apply_xg_proxy re-derives it from the regenerated proxy.
        for side, opp in (("home", "away"), ("away", "home")):
            cur = xg.get(side)
            old = old_proxy_xgf.get(opp)
            if isinstance(cur, dict) and isinstance(old, (int, float)) and cur.get("xga") == old:
                cur["xga"] = None
        apply_xg_proxy(event)
    return event


def _is_zero_placeholder(row: dict) -> bool:
    """True when a goals row claims a team scores AND concedes exactly nothing.

    A 0/0 pair is never a plausible football average, so it is treated as absent
    rather than as data - the same judgement D4 already makes at both producers,
    now also applied where the two sources are combined. A row where only ONE of
    the two is zero is left alone: a team that has scored and not conceded (or the
    reverse) over one match is thin data, not a placeholder.
    """
    scored = row.get("avg_scored")
    conceded = row.get("avg_conceded")
    return (
        isinstance(scored, (int, float))
        and isinstance(conceded, (int, float))
        and scored == 0
        and conceded == 0
    )


def _parse_h2h(versus_data: dict) -> Optional[dict]:
    """Summarize H2H from stats_team_versusrecent — empty arrays are common for low-tier.

    Live gismo shape: matches[].result is an object {home, away, winner} where
    winner ∈ home/away/draw (relative to that match's home/away team), NOT a
    string status. We count by winner. The home/away split here is per-historical-
    match, so it reflects head-to-head dominance, not the current fixture's sides.

    Besides the aggregate counters (home_wins/away_wins/draws — relied on by the
    engine scorer and test_gismo_parsers.py), this also surfaces a `matches` list
    of the most-recent meetings with their scoreline and date (verified live
    2026-06-29: each match carries result{home,away,winner}, time{date,uts}, and
    teams{home.name, away.name}). The per-match detail was previously fetched but
    discarded; the report/spreadsheet and the LLM arbiter want the actual results
    (e.g. "2-0; 2-2; 3-1"), not just the tally. The summary shape is unchanged.

    CONFIRMED DATA ABSENCE (live-verified 2026-07-20, not an extraction gap):
    each match object here carries NO corners/cards fields at all — checked the
    raw response for a real fixture with 24 H2H entries, keys are exactly
    {_doc, _doctype, _id, _rcid, _seasonid, _sid, _tid, _utid, bestof, canceled,
    comment, disqualified, inlivescore, neutralground, numberofperiods, periods,
    postponed, result, retired, round, roundname, stadiumid, status, teams,
    time, tobeannounced, walkover, week}. This is a materially different shape
    from stats_team_lastxextended's match objects, which DO carry a per-match
    `corners` field — head-to-head corners/cards genuinely do not exist on this
    endpoint, so BTTS%/Over1.5%/Over2.5% (computed in
    packages/runtime/src/selectFixtures.ts's computeH2hAggregate(), from the
    goals already in `result` above) are the full extent of derivable H2H
    aggregate stats. Do not re-probe this without a new reason to suspect the
    schema changed.
    """
    if not versus_data:
        return None
    matches = versus_data.get("matches") or []
    if not matches:
        return None
    window = matches[:10]
    # `total` is the size of the counted window (not len(matches)) so home_wins +
    # away_wins + draws always reconciles to total — otherwise the report's
    # "last N meetings, H/A/D" line never adds up.
    summary: dict = {"total": len(window), "home_wins": 0, "away_wins": 0, "draws": 0}
    detail: list[dict] = []
    for m in window:
        res = m.get("result")
        # Defend against the legacy string-result shape: a bare string has no
        # .get(), so only an object carries a countable winner.
        if not isinstance(res, dict):
            continue
        winner = (res.get("winner") or "").lower()
        h, a = res.get("home"), res.get("away")
        if winner == "home":
            summary["home_wins"] += 1
        elif winner == "away":
            summary["away_wins"] += 1
        elif winner == "draw":
            summary["draws"] += 1
        elif isinstance(h, (int, float)) and isinstance(a, (int, float)) and h == a:
            # Live gismo records draws as winner:null with equal home/away goals
            # (verified 2026-06-25 — e.g. {home:2,away:2,winner:null}), never the
            # literal "draw" string. Infer the draw from the scoreline so drawn
            # meetings aren't silently dropped from the H2H tally.
            winner = "draw"
            summary["draws"] += 1

        teams = m.get("teams") or {}
        tm = m.get("time") or {}
        if isinstance(h, (int, float)) and isinstance(a, (int, float)):
            detail.append({
                "date": tm.get("date"),
                "uts": tm.get("uts"),
                "home_team": (teams.get("home") or {}).get("name"),
                "away_team": (teams.get("away") or {}).get("name"),
                "home_goals": int(h),
                "away_goals": int(a),
                "winner": winner or None,
            })
    if detail:
        summary["matches"] = detail
    return summary


def _parse_overunder(ou_data: dict, home_uid: Optional[int], away_uid: Optional[int]) -> Optional[dict]:
    """Season over/under rates per team from stats_season_overunder (WS6 D3).

    Live gismo shape (2026-10-16, seasons 145948 / 142776): `stats` is keyed by
    the team's "uniqueteam" id (`team.uid`), NOT the "team" doctype `_id` that
    match_info/stats_season_tables/stats_season_goals/stats_season_fixtures key
    by (verified live 2026-06-20 — Czechia: _id=9509, uid=4714; callers must
    pass uid). Each entry carries `team`, the played counts
    `matches`/`homematches`/`awaymatches`, and three line blocks — `total`,
    `home`, `away` — each with `ft` (full-time), and, in leagues with half-time
    data, `p1` (first half) / `p2` (second half) siblings, every line a
    `{"<line>": {over, under}}` record. Rate = over/(over+under); a line with no
    matches recorded is omitted rather than reported as 0%. The season doc also
    carries a top-level `league` object (see _parse_league_baselines).

    Output, per side: the original flat full-time keys (`over05_pct` … — kept for
    existing consumers), the half-time keys (`ht_*` / `sh_*` from the total
    block), `matches`, and the WS6 D3 venue split. Each split block flattens its
    full-time lines and nests its halves, so the plan's
    `overunder.<side>.venue.over25_pct` resolves for the side's OWN venue
    (home-only for the home side, away-only for the away side):

        venue: {overNN_pct…, p1: {overNN_pct…}, p2: {overNN_pct…}, played}
        total: {…}   both venues combined (played = the side's season matches)
    """
    if not ou_data:
        return None
    stats = ou_data.get("stats", {})
    if not isinstance(stats, dict):
        return None

    _LINES = ("0.5", "1.5", "2.5", "3.5", "4.5", "5.5")
    _FT_KEYS = {ln: f"over{ln.replace('.', '')}_pct" for ln in _LINES}
    _P1_KEYS = {ln: f"ht_over{ln.replace('.', '')}_pct" for ln in _LINES}
    _P2_KEYS = {ln: f"sh_over{ln.replace('.', '')}_pct" for ln in _LINES}

    def pct_for(lines: dict, mapping: dict) -> dict[str, float]:
        pct: dict[str, float] = {}
        for line_key, out_key in mapping.items():
            rec = lines.get(line_key)
            if not isinstance(rec, dict):
                continue
            over, under = rec.get("over"), rec.get("under")
            if isinstance(over, (int, float)) and isinstance(under, (int, float)) and (over + under) > 0:
                pct[out_key] = round(over / (over + under), 3)
        return pct

    def _count(value) -> Optional[int]:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return int(value)
        if isinstance(value, str) and value.strip().isdigit():
            return int(value.strip())
        return None

    def flat_block(block) -> dict:
        """One line block (total/home/away) as {overNN_pct…, p1, p2, played}."""
        if not isinstance(block, dict):
            return {}
        out = pct_for(block.get("ft") or {}, _FT_KEYS)
        p1 = pct_for(block.get("p1") or {}, _FT_KEYS)
        if p1:
            out["p1"] = p1
        p2 = pct_for(block.get("p2") or {}, _FT_KEYS)
        if p2:
            out["p2"] = p2
        return out

    result: dict[str, Optional[dict]] = {}
    for label, tid in (("home", home_uid), ("away", away_uid)):
        entry = stats.get(str(tid)) if tid is not None else None
        if not isinstance(entry, dict):
            continue
        total = entry.get("total") or {}
        # The side's own venue: home side → its home block; away side → its away block.
        own_key = "home" if label == "home" else "away"
        own = entry.get(own_key) or {}

        ft = pct_for(total.get("ft") or {}, _FT_KEYS)
        ht = pct_for(total.get("p1") or {}, _P1_KEYS)
        sh = pct_for(total.get("p2") or {}, _P2_KEYS)
        if not (ft or ht or sh):
            continue
        # Flat compat keys: full-time rates (unprefixed) + half rates (ht_/sh_).
        # Half-time keys are still emitted when the full-time lines are empty.
        side: dict = dict(ft)
        side.update(ht)
        side.update(sh)
        matches = _count(entry.get("matches"))
        if matches is not None:
            side["matches"] = matches

        for name, block, played in (
            ("total", total, entry.get("matches")),
            ("venue", own, entry.get(f"{own_key}matches")),
        ):
            sub = flat_block(block)
            if not sub:
                continue
            played_n = _count(played)
            if played_n is not None:
                sub["played"] = played_n
            side[name] = sub
        result[label] = side
    return result or None


def _parse_rest_congestion(
    fixtures_data: dict,
    home_id: Optional[int],
    away_id: Optional[int],
    kickoff_uts: Optional[int],
    current_tid: Optional[int] = None,
    own_match_id: Optional[int] = None,
    next_matches: Optional[dict] = None,
) -> Optional[dict]:
    """Derive rest days (since last match) and days-to-next-match per team from
    stats_season_fixtures, relative to this fixture's own kickoff.

    Live gismo shape: matches[] is a flat season schedule with teams.home/away._id
    and time.uts (unix seconds). Postponed/canceled entries are excluded — they
    didn't actually consume a match slot. `rest_days` feeds the engine's existing
    (currently-dormant) restH/restA fatigue-decay input.

    WS6 D7 additions, live-verified 2026-10-16 (`match_info/74172968`: the match
    carries `_tid` 151681; `stats_season_fixtures/142776` carries a `tournaments`
    map keyed by tournament id → `{name, groupname}` and per-match `_tid`):
    `next_opponent`, `next_competition` (resolved from the NEXT match's own `_tid`
    through that map — the season doc's own `name` is only the fallback, since a
    season umbrella spans several tournaments, e.g. UEFA league phase + qualifiers)
    and `rotation_risk` = a congested turnaround (next_days ≤ 3) in a DIFFERENT
    competition than this one (a European tie mid-week, say). `current_tid` is
    this fixture's own `match_info.match._tid`. `rotation_risk` is emitted ONLY
    when both tournament ids are known (an unprovable difference emits nothing),
    and the fixture's own match (`own_match_id`) is never counted as last/next.

    The season fixtures doc only holds THIS season's tournaments, so a next match
    in another competition (a domestic game after a European one) is invisible
    there. `next_matches` ({"home"/"away": (stats_team_nextx doc, team uid)})
    supplies it: live-verified 2026-10-16, `stats_team_nextx/{uid}/5` lists the
    team's next matches across ALL competitions, each with `_tid` and a top-level
    `tournaments` map {tid: {name}}. When present for a side, its first match
    after kickoff replaces the season doc's next match if it is earlier or equal.
    """
    if not kickoff_uts or (not fixtures_data and not next_matches):
        return None
    matches = (fixtures_data or {}).get("matches") or []
    if not isinstance(matches, list):
        return None
    season_name = (fixtures_data or {}).get("name")

    def _competition_name(tid: Optional[int]) -> Optional[str]:
        if tid is None:
            return None
        tourneys = (fixtures_data or {}).get("tournaments")
        rec = tourneys.get(str(tid)) if isinstance(tourneys, dict) else None
        if isinstance(rec, dict):
            for key in ("name", "groupname"):
                val = rec.get(key)
                if isinstance(val, str) and val.strip():
                    return val.strip()
        return None

    result: dict[str, Optional[dict]] = {}
    for label, tid in (("home", home_id), ("away", away_id)):
        if tid is None:
            continue
        last_uts: Optional[int] = None
        next_uts: Optional[int] = None
        next_opponent: Optional[str] = None
        next_tid: Optional[int] = None
        for m in matches:
            if not isinstance(m, dict) or m.get("postponed") or m.get("canceled"):
                continue
            if own_match_id is not None and m.get("_id") == own_match_id:
                continue
            teams = m.get("teams") or {}
            mh = (teams.get("home") or {}).get("_id")
            ma = (teams.get("away") or {}).get("_id")
            if tid != mh and tid != ma:
                continue
            uts = ((m.get("time") or {}).get("uts"))
            if not isinstance(uts, (int, float)):
                continue
            if uts < kickoff_uts and (last_uts is None or uts > last_uts):
                last_uts = uts
            elif uts > kickoff_uts and (next_uts is None or uts < next_uts):
                next_uts = uts
                # WS6 D7: the next opponent (the other side of the next fixture).
                if tid == mh:
                    next_opponent = (teams.get("away") or {}).get("name")
                else:
                    next_opponent = (teams.get("home") or {}).get("name")
                mtid = m.get("_tid")
                next_tid = int(mtid) if isinstance(mtid, (int, float)) and not isinstance(mtid, bool) else None
        next_comp: Optional[str] = _competition_name(next_tid)
        # Team-level next matches (all competitions) win when earlier or equal.
        nx = (next_matches or {}).get(label)
        if nx:
            nx_doc, nx_uid = nx
            nx_names = nx_doc.get("tournaments") if isinstance(nx_doc, dict) else None
            # The list is not guaranteed sorted: take the earliest future match.
            nx_future: list[tuple[float, dict]] = []
            for m in (nx_doc or {}).get("matches") or []:
                if not isinstance(m, dict) or m.get("postponed") or m.get("canceled"):
                    continue
                if own_match_id is not None and m.get("_id") == own_match_id:
                    continue
                uts = (m.get("time") or {}).get("uts") if isinstance(m.get("time"), dict) else None
                if not isinstance(uts, (int, float)) or uts <= kickoff_uts:
                    continue
                nx_future.append((uts, m))
            nx_future.sort(key=lambda t: t[0])
            for uts, m in nx_future[:1]:
                if next_uts is None or uts <= next_uts:
                    teams = m.get("teams") or {}
                    if (teams.get("home") or {}).get("uid") == nx_uid:
                        next_opponent = (teams.get("away") or {}).get("name")
                    else:
                        next_opponent = (teams.get("home") or {}).get("name")
                    mtid = m.get("_tid")
                    next_tid = int(mtid) if isinstance(mtid, (int, float)) and not isinstance(mtid, bool) else None
                    rec = nx_names.get(str(next_tid)) if isinstance(nx_names, dict) and next_tid is not None else None
                    next_comp = rec.get("name") if isinstance(rec, dict) and rec.get("name") else None
                    next_uts = uts
                break
        entry: dict = {}
        if last_uts is not None:
            entry["rest_days"] = round((kickoff_uts - last_uts) / 86400, 2)
        if next_uts is not None:
            entry["next_days"] = round((next_uts - kickoff_uts) / 86400, 2)
            if next_opponent:
                entry["next_opponent"] = str(next_opponent)
            if not next_comp and isinstance(season_name, str) and next_tid is not None:
                next_comp = season_name
            if next_comp:
                entry["next_competition"] = next_comp
            # WS6 D7: a congested turnaround (<= 3 days) in a DIFFERENT competition.
            # Only emitted when both tournament ids are known: if either is
            # missing the difference cannot be proven, so no flag is written.
            if current_tid is not None and next_tid is not None:
                entry["rotation_risk"] = (
                    entry["next_days"] <= 3 and int(current_tid) != next_tid
                )
        if entry:
            result[label] = entry
    return result or None


def _parse_possession_value(
    uniqueteamstats_data: dict,
    home_id: Optional[int],
    away_id: Optional[int],
    home_uid: Optional[int] = None,
    away_uid: Optional[int] = None,
) -> Optional[dict]:
    """Extract season-aggregate shots/corners/possession per team from
    stats_season_uniqueteamstats — the possession-value proxy feeding the engine's
    feature store (no raw xG field exists anywhere in SportyBet/Sportradar's gismo
    API, confirmed live-probed 2026-06-23; shots_on_goal + shots_off_goal is the
    closest available shot-volume proxy).

    [2026-09-09 id-keying drift fix] The doc's `stats.uniqueteams` dict was
    verified 2026-06-23 to key by the team's match_info `_id`; live re-probe
    2026-09-09 (AEK Athens uid 3250 / _id 122668, season 140786) shows it is now
    keyed by the **uid** — the `_id` key missed entirely (home half silently
    absent). The parser now tries uid FIRST then `_id` per side, so both keying
    regimes resolve. Each stat is {average, total, matches} over the season;
    `average` is what feeds the model.
    """
    if not uniqueteamstats_data:
        return None
    teams = (uniqueteamstats_data.get("stats") or {}).get("uniqueteams")
    if not isinstance(teams, dict):
        return None
    result: dict[str, dict] = {}
    for label, tid, tuid in (
        ("home", home_id, home_uid),
        ("away", away_id, away_uid),
    ):
        entry = None
        for cand in (tuid, tid):  # uid-first: the live keying regime
            entry = teams.get(str(cand)) if cand is not None else None
            if isinstance(entry, dict):
                break
        if not isinstance(entry, dict):
            continue
        out: dict[str, float] = {}
        for key, out_key in (
            ("shots_on_goal", "shots_on_target_avg"),
            ("shots_off_goal", "shots_off_target_avg"),
            ("shots_blocked", "shots_blocked_avg"),
            ("corner_kicks", "corners_avg"),
            ("ball_possession", "possession_pct_avg"),
            # WS6 D5: goals and the real match count were previously discarded,
            # so shot conversion could not be computed and the corner sample
            # fell back to the league table's played count.
            ("goals_scored", "goals_scored_avg"),
            ("goals_conceded", "goals_conceded_avg"),
            ("offside", "offsides_avg"),
            ("offsides", "offsides_avg"),
            ("freekicks", "freekicks_avg"),
            ("yellow_cards", "yellow_cards_avg"),
            ("red_cards", "red_cards_avg"),
        ):
            avg = (entry.get(key) or {}).get("average")
            if isinstance(avg, (int, float)) and not isinstance(avg, bool):
                out[out_key] = round(float(avg), 2)
        matches = (entry.get("matches") or {}).get("total")
        if isinstance(matches, (int, float)) and not isinstance(matches, bool) and matches > 0:
            out["matches"] = int(matches)
        elif isinstance(matches, (int, float)) and not isinstance(matches, bool):
            # A team with 0 played matches has no goals average, not a 0.0 one.
            out.pop("goals_scored_avg", None)
            out.pop("goals_conceded_avg", None)
        # clean_sheet arrives as {"total": "<n>"} (string) — coerce, never fabricate.
        cs_total = (entry.get("clean_sheet") or {}).get("total")
        if isinstance(cs_total, str) and cs_total.strip().isdigit():
            out["clean_sheets"] = int(cs_total.strip())
        elif isinstance(cs_total, (int, float)) and not isinstance(cs_total, bool):
            out["clean_sheets"] = int(cs_total)
        # WS6 D5: conversion = goals ÷ (on-target + off-target + blocked) shots,
        # both totals from this same entry.
        def _total(key: str) -> Optional[float]:
            t = (entry.get(key) or {}).get("total")
            return float(t) if isinstance(t, (int, float)) and not isinstance(t, bool) else None

        goals_t = _total("goals_scored")
        shots_t = [
            _total(k) for k in ("shots_on_goal", "shots_off_goal", "shots_blocked")
        ]
        if goals_t is not None and all(s is not None for s in shots_t):
            denom = sum(s for s in shots_t if s is not None)
            if denom > 0:
                out["conversion"] = round(goals_t / denom, 4)
        if out:
            result[label] = out
    return result or None


def _is_finished_match(m: dict, now_ts: float) -> bool:
    """A `stats_season_fixtures` match that really finished and counts: not
    postponed / canceled / walkover / retired / disqualified, kicked off more than
    3 hours ago (`inlivescore` is True on every row, finished or not, so it cannot
    be used), and carrying a numeric result."""
    if any(m.get(k) for k in ("postponed", "canceled", "walkover", "retired", "disqualified")):
        return False
    uts = (m.get("time") or {}).get("uts") if isinstance(m.get("time"), dict) else None
    if isinstance(uts, (int, float)) and uts > now_ts - 3 * 3600:
        return False
    res = m.get("result")
    return isinstance(res, dict) and isinstance(res.get("home"), (int, float)) and isinstance(res.get("away"), (int, float))


def _parse_league_baselines(
    ou_data: dict, fixtures_data: dict, uts_data: dict, current_tid: Optional[int] = None
) -> Optional[dict]:
    """League-wide baselines (WS6 D4).

    Live-verified shape 2026-10-16 (`stats_season_overunder/{season}`, seasons
    145948 / 142776): the season doc carries a top-level `league` object with
    `{totals, home, away}`, each holding `matches`, `goalsscored`/`conceded`
    (`{ft, p1, p2: {average, total, matches}}`) and `ft`/`p1`/`p2` line blocks of
    `{totalover, totalunder, over, under}`. The plan's
    `stats_season_overunder.league.totals` therefore resolves WITHOUT a separate
    query (the `.../{season}/league` path is what returns gismo `exception` — the
    plan's phrasing pointed at a sub-endpoint that does not exist, but the data
    itself does, inline). So the goals/over rates come straight from the league
    block when present; the finished-fixture scan in `stats_season_fixtures`
    stays as the fallback for leagues whose block is thin.

    - `btts_rate`: worked out from the finished matches in `stats_season_fixtures`
      (both teams scored ÷ finished) — the plan's stated source — over the SAME
      sample `league.totals` describes. A season umbrella can hold several
      tournaments (live 2026-10-16, season 142776: Europa League qualification
      `_tid` 10910 = 56 finished, playoff 135399 = 24, league phase 151681 = 36,
      while `league.totals.matches` = 36; season 145948 has two groups of 74 whose
      sum 148 = `league.totals.matches`). The tournament set whose finished count
      equals `league.totals.matches` is used (this fixture's own `current_tid` is
      preferred when it matches). Results can lag the league block by a match or
      two, so when none is exact the group closest to it within
      `max(2, 5% of league.totals.matches)` is used (this fixture's own
      `current_tid` first; an equally close tie is not guessed). When no set
      aligns, or there is no league block and the tournament is ambiguous,
      `btts_rate` is omitted rather than mixed.
      `btts_matches` records the sample size used.
    - Half-time goal averages (`goals_p1_avg`/`goals_p2_avg`) are emitted only when
      the league really records half-time scores (a first-half average of 0 beside
      a non-zero full-time average means "not recorded", and is dropped).
    - `conversion`: league goals ÷ league SHOTS ON TARGET, pooled over every team's
      season totals in `stats_season_uniqueteamstats`. This is NOT the per-team
      `possessionValue.conversion` (goals ÷ on+off+blocked shots): the engine's
      ShotsProxy multiplies a side's shots-on-target average by it, so goals per
      shot on target is the matching basis.
    - `corners_avg`/`cards_avg`: matches-weighted average over every team in
      `stats_season_uniqueteamstats` (one doc covers the whole league), doubled
      from per-team-match to per MATCH (both teams combined).

    The `league.home`/`league.away` venue baselines are consumed by the per-side
    `_parse_overunder` venue split; only the totals feed `stats.league`.

    Returns `{matches, goals_ft_avg, goals_p1_avg, goals_p2_avg, over:{...},
    btts_rate, corners_avg, cards_avg}` (each key omitted when unsupported), or
    None when no source carries data.
    """
    out: dict = {}

    # WS6 D4 primary source: the inline `league.totals` block of the season doc.
    league = (ou_data or {}).get("league")
    totals = league.get("totals") if isinstance(league, dict) else None
    if isinstance(totals, dict):
        n = totals.get("matches")
        if isinstance(n, (int, float)) and not isinstance(n, bool) and n > 0:
            out["matches"] = int(n)
        scored = totals.get("goalsscored") or {}
        if isinstance(scored, dict):
            for phase, key in (("ft", "goals_ft_avg"), ("p1", "goals_p1_avg"), ("p2", "goals_p2_avg")):
                blk = scored.get(phase) or {}
                avg = blk.get("average") if isinstance(blk, dict) else None
                if isinstance(avg, (int, float)) and not isinstance(avg, bool):
                    out[key] = round(float(avg), 3)
        ft = totals.get("ft") or {}
        if isinstance(ft, dict):
            over: dict[str, float] = {}
            for ln, rec in ft.items():
                val = rec.get("over") if isinstance(rec, dict) else None
                if isinstance(val, (int, float)) and not isinstance(val, bool):
                    over[str(ln)] = round(float(val), 3)
            if over:
                out["over"] = over
        # No half-time record: a first-half average of 0 beside real full-time
        # goals is "not recorded", not "no first-half goals".
        if out.get("goals_p1_avg") == 0 and (out.get("goals_ft_avg") or 0) > 0:
            out.pop("goals_p1_avg", None)
            out.pop("goals_p2_avg", None)

    matches = (fixtures_data or {}).get("matches")
    if isinstance(matches, list):
        # Finished matches, grouped by tournament, so the fallback scan and the
        # BTTS rate use the same sample as `league.totals` (see docstring).
        finished: list[tuple[Optional[int], dict]] = []
        now_ts = time.time()
        for m in matches:
            if not isinstance(m, dict) or not _is_finished_match(m, now_ts):
                continue
            res = m.get("result")
            if not isinstance(res, dict):
                continue
            hg, ag = res.get("home"), res.get("away")
            if not (isinstance(hg, (int, float)) and isinstance(ag, (int, float))):
                continue
            if isinstance(hg, bool) or isinstance(ag, bool):
                continue
            mt = m.get("_tid")
            finished.append((int(mt) if isinstance(mt, (int, float)) and not isinstance(mt, bool) else None, m))
        by_tid: dict[Optional[int], list[dict]] = {}
        for t_id, m in finished:
            by_tid.setdefault(t_id, []).append(m)
        want = out.get("matches") if isinstance(totals, dict) else None
        sample: Optional[list[dict]] = None
        if want:
            if len(finished) == want:
                sample = [m for _, m in finished]
            elif current_tid in by_tid and len(by_tid[current_tid]) == want:
                sample = by_tid[current_tid]
            else:
                aligned = [g for g in by_tid.values() if len(g) == want]
                if len(aligned) == 1:
                    sample = aligned[0]
            if sample is None:
                # Results lag the league block by a match or two: accept the
                # closest group within max(2, 5% of want); ties stay omitted.
                tol = max(2, int(want * 0.05))
                cands = list(by_tid.values())
                if len(by_tid) > 1:
                    cands.append([m for _, m in finished])
                if current_tid in by_tid and abs(len(by_tid[current_tid]) - want) <= tol:
                    sample = by_tid[current_tid]
                else:
                    near = [(abs(len(g) - want), i) for i, g in enumerate(cands)
                            if g and abs(len(g) - want) <= tol]
                    if near:
                        best = min(d for d, _ in near)
                        picks = [i for d, i in near if d == best]
                        if len(picks) == 1:
                            sample = cands[picks[0]]
        elif len(by_tid) <= 1:
            sample = [m for _, m in finished]
        elif current_tid in by_tid:
            sample = by_tid[current_tid]
        n = n_p1 = 0
        tot = p1 = p2 = 0.0
        btts = 0
        over = {ln: 0 for ln in (0.5, 1.5, 2.5, 3.5, 4.5)}
        for m in sample or []:
            res = m["result"]
            hg, ag = res["home"], res["away"]
            n += 1
            g = hg + ag
            tot += g
            if hg > 0 and ag > 0:
                btts += 1
            for ln in over:
                if g > ln:
                    over[ln] += 1
            periods = m.get("periods") or {}
            p1d = periods.get("p1") or {}
            if isinstance(p1d.get("home"), (int, float)) and isinstance(p1d.get("away"), (int, float)):
                h1 = p1d["home"] + p1d["away"]
                p1 += h1
                p2 += g - h1
                n_p1 += 1
        if n:
            # League block (above) wins where it resolved; this scan only fills gaps.
            out.setdefault("matches", n)
            out.setdefault("goals_ft_avg", round(tot / n, 3))
            if p1 > 0 and n_p1:  # p1 == 0 means no half-time scores recorded
                # Averaged over the matches that CARRY a first-half score only.
                out.setdefault("goals_p1_avg", round(p1 / n_p1, 3))
                out.setdefault("goals_p2_avg", round(p2 / n_p1, 3))
            if "over" not in out:
                out["over"] = {str(ln): round(over[ln] / n, 3) for ln in over}
            out["btts_rate"] = round(btts / n, 3)
            out["btts_matches"] = n

    teams = ((uts_data or {}).get("stats") or {}).get("uniqueteams")
    if isinstance(teams, dict):
        def weighted(key: str) -> Optional[float]:
            tot_sum = 0.0
            matches_sum = 0.0
            for entry in teams.values():
                if not isinstance(entry, dict):
                    continue
                rec = entry.get(key)
                if not isinstance(rec, dict):
                    continue
                t, mm = rec.get("total"), rec.get("matches")
                if (
                    isinstance(t, (int, float)) and not isinstance(t, bool)
                    and isinstance(mm, (int, float)) and not isinstance(mm, bool) and mm > 0
                ):
                    tot_sum += float(t)
                    matches_sum += float(mm)
            return round(tot_sum / matches_sum, 3) if matches_sum > 0 else None

        # uniqueteamstats averages are per TEAM-match; the league baselines are
        # per MATCH (both teams), which is what corners_slip.league_corners_avg
        # (divides by 2) and the H2H "League" column expect -> x2.
        corners = weighted("corner_kicks")
        if corners is not None:
            out["corners_avg"] = round(2 * corners, 3)
        y = weighted("yellow_cards")
        r = weighted("red_cards")
        yr = weighted("yellowred_cards")
        if y is not None or r is not None:
            # Same weighting as the per-match counts: yellow + red + yellow/red.
            out["cards_avg"] = round(2 * ((y or 0.0) + (r or 0.0) + (yr or 0.0)), 3)

        # Close-out WP-3.5: the count markets need a league baseline per stat;
        # a missing one is not-applicable rather than a fallback to the two
        # teams' own recent matches. Same per-TEAM -> per-MATCH x2 as above.
        off = weighted("offsides")
        if off is None:
            off = weighted("offside")
        if off is not None:
            out["offsides_avg"] = round(2 * off, 3)
        fouls = weighted("freekicks")
        if fouls is not None:
            out["fouls_avg"] = round(2 * fouls, 3)
        sot = weighted("shots_on_goal")
        if sot is not None:
            out["sot_avg"] = round(2 * sot, 3)
        shots = [weighted(k) for k in ("shots_on_goal", "shots_off_goal", "shots_blocked")]
        if any(s is not None for s in shots):
            out["shots_avg"] = round(2 * sum(s or 0.0 for s in shots), 3)
        if y is not None:
            out["yellow_avg"] = round(2 * y, 3)
        if r is not None or yr is not None:
            out["red_avg"] = round(2 * ((r or 0.0) + (yr or 0.0)), 3)

        # League conversion = league goals ÷ league shots on target (the engine's
        # ShotsProxy multiplies a side's shots-on-target average by it). Summed
        # over every team's season totals in the same doc, so it is a pooled
        # ratio, not a mean of ratios. Needs a real sample of both; omitted else.
        def _sum_total(key: str) -> float:
            acc = 0.0
            for entry in teams.values():
                rec = entry.get(key) if isinstance(entry, dict) else None
                t = rec.get("total") if isinstance(rec, dict) else None
                if isinstance(t, (int, float)) and not isinstance(t, bool):
                    acc += float(t)
            return acc

        goals_sum, sot_sum = _sum_total("goals_scored"), _sum_total("shots_on_goal")
        if goals_sum > 0 and sot_sum > 0:
            out["conversion"] = round(goals_sum / sot_sum, 4)
    return out or None


def _lastx_doc_for(
    team_uid: Optional[int], team_id: Optional[int]
) -> Optional[dict]:
    """Fetch stats_team_lastxextended for one team, uid-first, with ownership
    validation and cross-sport fallback.

    [2026-09-09 root-cause fix — cross-sport id collision] This endpoint is keyed
    by the team's uniqueteam `uid`, NOT the `_id` — but the two id spaces
    COLLIDE across sports: live probe 2026-09-09 (AEK Athens, uid 3250 / _id
    122668) showed `stats_team_lastxextended/122668` resolving to a **tennis
    player** ("Daniel, Jaeda") whose uid happens to be 122668 — a 384KB doc of
    tennis matches that parses to None and silently dropped the entire
    recentCorners/recentGoals/recentMatchDetails family for every fixture in the
    2026-09-08 lake (0/202 coverage). The correct football doc lives under the
    uid (43KB, 30 football matches with corners/result/periods).

    Validation: a doc is accepted only when its `team._id`/`team.uid` matches one
    of the caller's ids — so a cross-sport collision can never be mistaken for
    this team's data. uid is tried first (the live keying), `_id` second.
    """
    for q in (
        f"stats_team_lastxextended/{team_uid}" if team_uid is not None else None,
        f"stats_team_lastxextended/{team_id}" if team_id is not None else None,
    ):
        if not q:
            continue
        d = _gismo_doc(q)
        if not d:
            continue
        team = d.get("team") or {}
        doc_ids = {team.get("_id"), team.get("uid")}
        if team_uid is not None and team_uid in doc_ids:
            return d
        if team_id is not None and team_id in doc_ids:
            return d
    return None



def _parse_match_details_counts(doc: dict) -> Optional[dict]:
    """Per-match counts from one ``match_details`` doc (halves + totals).

    Two shapes are accepted:
    * the real Gismo doc: ``{"values": {"124": {"name": "Corner kicks",
      "value": {"home": 5, "away": 6}}, ...}}`` (the format the live endpoint
      returns; the first D draft read a synthetic ``corners.total`` shape and
      therefore never built a single specialsRecent row);
    * the synthetic ``{"corners": {"total": {...}, "p1": {...}}}`` shape the
      original unit tests use.
    Missing pieces are omitted, never zero-filled.
    """
    if not isinstance(doc, dict):
        return None
    values = doc.get("values")
    src = values if isinstance(values, dict) else doc.get("details", doc)

    def _pair(block, *names) -> Optional[tuple]:
        for nm in names:
            b = block.get(nm) if isinstance(block, dict) else None
            if isinstance(b, dict):
                h, a = _num_or_none(b.get("home")), _num_or_none(b.get("away"))
                if h is not None and a is not None:
                    return (h, a)
        return None

    def _find(*names) -> Optional[dict]:
        for nm in names:
            b = src.get(nm) if isinstance(src, dict) else None
            if isinstance(b, dict):
                return b
        return None

    def _value(*keys, names=()) -> Optional[tuple]:
        """Real Gismo ``{"name", "value": {home, away}}`` lookup by key or name."""
        if not isinstance(src, dict):
            return None
        for k in keys:
            e = src.get(str(k))
            if isinstance(e, dict):
                v = e.get("value") if isinstance(e.get("value"), dict) else e
                h, a = _num_or_none(v.get("home")), _num_or_none(v.get("away"))
                if h is not None and a is not None:
                    return (h, a)
        for e in src.values():
            if isinstance(e, dict) and e.get("name") in names:
                v = e.get("value") if isinstance(e.get("value"), dict) else e
                h, a = _num_or_none(v.get("home")), _num_or_none(v.get("away"))
                if h is not None and a is not None:
                    return (h, a)
        return None

    out: dict = {}
    if isinstance(values, dict):
        # Real Gismo match_details: type ids/names per side, full time only.
        corners = _value("124", "corners", names=("Corner kicks",))
        yellow = _value("40", names=("Yellow cards",))
        red = _value("50", names=("Red cards",))
        yr = _value("45", names=("Yellow/red cards",))
        # [2026-10-18 decision, §23.13 WS9-E] type 40 counts cautions EXCLUDING a
        # second yellow, 45 counts second-yellow dismissals, 50 straight reds
        # (checked against match_timeline for 66887092 / 68823386 / 68823400). A
        # yellow/red is a dismissal, so it joins `red`: a two-yellow sending-off
        # is 1 yellow + 1 red = 2 cards and 10 + 25 = 35 booking points, the
        # SportyBet / industry rule (sources in grading.py's booking-points rule).
        if red is not None and yr is not None:
            red = (red[0] + yr[0], red[1] + yr[1])
        if corners is not None:
            out["corners"] = corners
        if yellow is not None:
            out["yellow"] = yellow
        if red is not None:
            out["red"] = red
        if yellow is not None and red is not None:
            out["cards"] = (yellow[0] + red[0], yellow[1] + red[1])
        for keys, key, names in (("123", "offsides", ("Offsides",)),
                                 ("129", "fouls", ("Fouls",)),
                                 ("125", "sot", ("Shots on target",))):
            v = _value(keys, names=names)
            if v is not None:
                out[key] = v
        shots = _value("goalattempts", names=("Goal attempts",))
        if shots is None:
            parts = [out.get("sot"), _value("126", names=("Shots off target",)),
                     _value("171", names=("Shots blocked",))]
            if all(p is not None for p in parts):
                shots = (sum(p[0] for p in parts), sum(p[1] for p in parts))
        if shots is not None:
            out["shots"] = shots
        # Coverage guard (audit 2026-10-18): Sportradar serves zeros for matches it does
        # not cover. A (0, 0) pair for corners / fouls / shots / shots on target never
        # happens in a covered match, so it is dropped as 'not covered', never kept as a
        # real count (cards and offsides can legitimately be 0-0 and are left alone).
        for _k in ("corners", "fouls", "shots", "sot"):
            if out.get(_k) == (0, 0):
                del out[_k]
        if out and all(v == (0, 0) for v in out.values()):
            return None
        return out or None

    corners = _find("corners", "corner")
    if corners is not None:
        tot = _pair(corners, "total", "ft", "fulltime", "full_time", "")
        h1 = _pair(corners, "p1", "first_half", "firsthalf", "ht", "1h")
        if tot is not None:
            out["corners"] = tot
        if h1 is not None:
            out["corners_1h"] = h1
    cards = _find("cards", "bookings")
    if cards is not None:
        for key, nms in (("cards", ("total", "ft", "")), ("cards_1h", ("p1", "first_half", "ht", "1h")),
                         ("yellow", ("yellow", "yellowcards", "yellow_cards")),
                         ("red", ("red", "redcards", "red_cards"))):
            v = _pair(cards, *nms)
            if v is not None:
                out[key] = v
    for stat, key in (("offsides", "offsides"), ("offside", "offsides"), ("fouls", "fouls"),
                      ("foul", "fouls"), ("shots", "shots"), ("shots_total", "shots"),
                      ("sot", "sot"), ("shots_on_target", "sot"), ("shotsontarget", "sot")):
        blk = _find(stat)
        if blk is None or key in out:
            continue
        tot = _pair(blk, "total", "ft", "")
        if tot is not None:
            out[key] = tot
    return out or None


def _build_specials_recent(lastx_data: dict, fetch=None) -> Optional[dict]:
    """§23.13 WS9-A: ``{n, for, against}`` per-match specials averages.

    Match ids of the team's last 10 played matches come from the
    already-fetched ``stats_team_lastxextended`` doc; ``match_details/{id}``
    is fetched per match (disk-cached forever). ``for`` averages the queried
    team's own counts, ``against`` the opponents'. ``fetch`` is injectable so
    tests run offline. None when no match yielded counts. At most the 10 most
    recent matches are attempted, and uncached fetches share a per-run budget
    (``ORACLE_SPECIALS_FETCH_BUDGET``, see ``_fetch_match_details_budgeted``).
    """
    if not isinstance(lastx_data, dict):
        return None
    team = lastx_data.get("team") or {}
    team_ids = {v for v in (team.get("_id"), team.get("uid")) if v is not None}
    matches = lastx_data.get("matches")
    if not isinstance(matches, list) or not team_ids:
        return None
    do_fetch = fetch or _fetch_match_details_budgeted
    sums_for: dict[str, float] = {}
    sums_ag: dict[str, float] = {}
    n = 0
    # lastx is most-recent-first: only the 10 most recent matches are ever tried,
    # so empty match_details can never fan out to the whole 30-match doc.
    for m in matches[:10]:
        if not isinstance(m, dict) or m.get("postponed") or m.get("canceled"):
            continue
        mid = m.get("_id", m.get("id"))
        if not str(mid or "").isdigit():
            continue
        teams = m.get("teams") or {}
        home, away = teams.get("home") or {}, teams.get("away") or {}
        if home.get("_id") in team_ids or home.get("uid") in team_ids:
            hi = 0
        elif away.get("_id") in team_ids or away.get("uid") in team_ids:
            hi = 1
        else:
            continue
        try:
            counts = _parse_match_details_counts(do_fetch(str(mid)) or {})
        except Exception as exc:  # noqa: BLE001 - one bad match never kills the average
            print(f"[enrich] WARN specialsRecent match {mid} failed: {type(exc).__name__}: {exc}",
                  flush=True)
            counts = None
        if not counts:
            continue
        got_any = False
        for key in ("corners", "cards", "yellow", "red", "offsides", "fouls",
                    "shots", "sot", "corners_1h", "cards_1h"):
            tot = counts.get(key)
            if not isinstance(tot, (list, tuple)) or len(tot) != 2:
                continue
            try:
                mine, theirs = float(tot[hi]), float(tot[1 - hi])
            except (TypeError, ValueError):
                continue
            sums_for[key] = sums_for.get(key, 0.0) + mine
            sums_ag[key] = sums_ag.get(key, 0.0) + theirs
            got_any = True
        if got_any:
            n += 1
        if n >= 10:
            break
    if n == 0:
        return None
    return {"n": n,
            "for": {k: round(v / n, 2) for k, v in sums_for.items()},
            "against": {k: round(v / n, 2) for k, v in sums_ag.items()}}


def _parse_recent_form_corners(
    lastx_data: dict, side: str, n: int = 5, conceded: bool = False
) -> Optional[float]:
    """Average corners won (for the queried team) across its last N matches from
    stats_team_lastxextended — recency-weighted complement to the season-aggregate
    corners_avg above. With conceded=True, returns the OPPONENTS' corners in those
    same matches instead (corners against — the missing half of the v3 §3.9
    Negative-Binomial corners model; uniqueteamstats only carries corners-for).

    Live gismo shape: matches[] is ordered most-recent-first; each match's
    `corners` is {home, away} keyed by venue, not by which side is the queried
    team — must match against `teams.home/away._id` per match to pick the right
    side (verified live 2026-06-23 against sr:match:66457034, team uid 4704/4723).

    [2026-09-09 id-matching fix] The uid-fetched doc's `team._id` carries the
    uniqueteam id, while each match's `teams.home/away` carry BOTH `_id` and
    `uid` (uid==team._id of the doc) — so the queried team must be matched
    against per-match teams by `_id` OR `uid` (matching `_id` alone returned
    None for every match when the doc was fetched by uid, live-verified
    2026-09-09). `n`-match averaging retained.
    """
    if not lastx_data:
        return None
    team = lastx_data.get("team") or {}
    team_ids = {v for v in (team.get("_id"), team.get("uid")) if v is not None}
    matches = lastx_data.get("matches")
    if not isinstance(matches, list) or not team_ids:
        return None
    vals: list[float] = []
    for m in matches[:n]:
        if not isinstance(m, dict):
            continue
        corners = m.get("corners")
        teams = m.get("teams") or {}
        if not isinstance(corners, dict):
            continue
        home = teams.get("home") or {}
        away = teams.get("away") or {}
        if home.get("_id") in team_ids or home.get("uid") in team_ids:
            v = corners.get("away" if conceded else "home")
        elif away.get("_id") in team_ids or away.get("uid") in team_ids:
            v = corners.get("home" if conceded else "away")
        else:
            continue
        if isinstance(v, (int, float)):
            vals.append(float(v))
    if not vals:
        return None
    return round(sum(vals) / len(vals), 2)


def _parse_recent_form_goals(
    lastx_data: dict, n: int = 5
) -> Optional[dict]:
    """Average goals scored/conceded (for the queried team) across its last N
    matches from stats_team_lastxextended — a true recency signal for the goals
    model, complementing the season-aggregate goals.avg_scored/avg_conceded.

    Reuses the SAME lastxextended doc already fetched for recent corners (no extra
    HTTP call). Live gismo shape: matches[] is ordered most-recent-first; each
    match's `result` is {home, away} keyed by venue — must match against
    `teams.home/away._id` per match to attribute scored vs conceded to the queried
    team (same venue-keying as corners, verified live 2026-06-25 against
    stats_team_lastxextended/44: result {home,away} carries the scoreline).
    Returns {scored_avg, conceded_avg, n} or None when no countable matches.
    """
    if not lastx_data:
        return None
    team = lastx_data.get("team") or {}
    team_ids = {v for v in (team.get("_id"), team.get("uid")) if v is not None}
    matches = lastx_data.get("matches")
    if not isinstance(matches, list) or not team_ids:
        return None
    scored: list[float] = []
    conceded: list[float] = []
    for m in matches[:n]:
        if not isinstance(m, dict) or m.get("postponed") or m.get("canceled"):
            continue
        res = m.get("result")
        teams = m.get("teams") or {}
        if not isinstance(res, dict):
            continue
        h, a = res.get("home"), res.get("away")
        if not (isinstance(h, (int, float)) and isinstance(a, (int, float))):
            continue
        home = teams.get("home") or {}
        away = teams.get("away") or {}
        if home.get("_id") in team_ids or home.get("uid") in team_ids:
            scored.append(float(h))
            conceded.append(float(a))
        elif away.get("_id") in team_ids or away.get("uid") in team_ids:
            scored.append(float(a))
            conceded.append(float(h))
    if not scored:
        return None
    return {
        "scored_avg": round(sum(scored) / len(scored), 2),
        "conceded_avg": round(sum(conceded) / len(conceded), 2),
        "n": len(scored),
    }


def _first_goal_flag(m: dict, queried_is_home: bool) -> Optional[str]:
    """[2026-11-02] First-goal flag for the queried team from a lastx match dict.
    Raw `firstgoal` is the venue string "home"/"away" (or null); `result` is
    venue-keyed too. 'scored' = queried team scored first, 'conceded' = the
    opponent did, 'none' = a 0-0 (result numeric and both zero). Anything else
    (field missing/null/unknown with goals in the match, or unreadable result)
    returns None so the caller omits the key - never guessed."""
    fg = m.get("firstgoal")
    if fg in ("home", "away"):
        return "scored" if (fg == "home") == queried_is_home else "conceded"
    res = m.get("result")
    if isinstance(res, dict):
        h, a = res.get("home"), res.get("away")
        if (
            all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (h, a))
            and h == 0
            and a == 0
        ):
            return "none"
    return None


def _parse_recent_match_details(lastx_data: dict, n: int = 5, skip: int = 0) -> Optional[list]:
    """[2026-08-30 W2] Per-match last-N details from stats_team_lastxextended —
    the data behind the BTB Loop's doc-exact DRI (clean-sheet rate last-5
    home/away) and the recency-weighted λ (W = [0.40,0.25,0.15,0.12,0.08]).

    Live shape (probe 2026-08-30, real fixture): each match carries
      result  = {home, away, winner}   (venue-keyed scoreline)
      periods = {ft: {home, away}, p1: {home, away}}   (p1 = half-time score)
      time    = {date: "dd/mm/yy", uts}
      teams   = {home: {_id}, away: {_id}}

    Returns a list ordered MOST-RECENT-FIRST:
      [{venue: "home"|"away", gf, ga, htGf, htGa, date}]
    htGf/htGa are None when the match's periods doc lacks p1 (older matches).
    Empty/None when no countable matches — callers degrade gracefully.

    [2026-11-04] ``skip`` starts after the newest ``skip`` matches (index-based, like
    _parse_recent_match_details_long) so the goals-long block (skip=5) never repeats
    a recent row. Default 0 = the unchanged 5-row recentMatchDetails.
    """
    if not lastx_data:
        return None
    team = lastx_data.get("team") or {}
    team_ids = {v for v in (team.get("_id"), team.get("uid")) if v is not None}
    matches = lastx_data.get("matches")
    if not isinstance(matches, list) or not team_ids:
        return None
    out: list = []
    for m in matches[skip:skip + n] if skip else matches[:n]:
        if not isinstance(m, dict) or m.get("postponed") or m.get("canceled"):
            continue
        res = m.get("result")
        teams = m.get("teams") or {}
        if not isinstance(res, dict):
            continue
        h, a = res.get("home"), res.get("away")
        if not (isinstance(h, (int, float)) and isinstance(a, (int, float))):
            continue
        home = teams.get("home") or {}
        away = teams.get("away") or {}
        if home.get("_id") in team_ids or home.get("uid") in team_ids:
            venue, gf, ga = "home", float(h), float(a)
        elif away.get("_id") in team_ids or away.get("uid") in team_ids:
            venue, gf, ga = "away", float(a), float(h)
        else:
            continue
        periods = m.get("periods") or {}
        p1 = periods.get("p1") or {}
        if home.get("_id") in team_ids or home.get("uid") in team_ids:
            ht_gf, ht_ga = p1.get("home"), p1.get("away")
        else:
            ht_gf, ht_ga = p1.get("away"), p1.get("home")
        entry: dict = {
            "venue": venue,
            "gf": gf,
            "ga": ga,
            "htGf": ht_gf if isinstance(ht_gf, (int, float)) else None,
            "htGa": ht_ga if isinstance(ht_ga, (int, float)) else None,
        }
        tdate = ((m.get("time") or {}).get("date")) or ""
        if tdate:
            entry["date"] = tdate
        fg_flag = _first_goal_flag(m, venue == "home")
        if fg_flag is not None:
            entry["fg"] = fg_flag
        out.append(entry)
        if len(out) >= n:
            break
    return out or None


def _parse_recent_match_details_long(
    lastx_data: dict, skip: int = 5, n: int = 30
) -> Optional[list]:
    """[2026-10-17 WS8] Matches 6-30 of `stats_team_lastxextended` (`matches[skip:n]`,
    i.e. everything AFTER the newest `skip` = 5 that `_parse_recent_match_details`,
    `_parse_recent_form_corners` and `_parse_recent_form_goals` already read), kept as
    per-match corner counts for the Recent10 corner group. Skipping those 5 by INDEX
    is what keeps Recent10 independent of Recent5: the two groups never share a match.

    Same `stats_team_lastxextended` doc and ordering (matches[] most-recent-first,
    live-checked 2026-10-17 on uid 1925: 30 football matches, each with
    `corners {home, away}` keyed by venue, `teams.home/away` {_id, uid}, `time
    {date: "dd/mm/yy"}`). A row is kept only when the queried team is one of the
    two sides, the match was played (not postponed/canceled) and BOTH corner
    counts are numeric; rows are never filled in. `cf` = corners the queried team
    won, `ca` = corners it conceded (the opponent's), `date` = the match date
    (the engine's recent-row age hygiene reads it). At most `n - skip` = 25 rows.
    """
    if not lastx_data:
        return None
    team = lastx_data.get("team") or {}
    team_ids = {v for v in (team.get("_id"), team.get("uid")) if v is not None}
    matches = lastx_data.get("matches")
    if not isinstance(matches, list) or not team_ids:
        return None
    out: list = []
    for m in matches[skip:n]:
        if not isinstance(m, dict) or m.get("postponed") or m.get("canceled"):
            continue
        corners = m.get("corners")
        if not isinstance(corners, dict):
            continue
        ch, ca_ = corners.get("home"), corners.get("away")
        if not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (ch, ca_)):
            continue
        teams = m.get("teams") or {}
        home, away = teams.get("home") or {}, teams.get("away") or {}
        if home.get("_id") in team_ids or home.get("uid") in team_ids:
            cf, conceded, is_home = float(ch), float(ca_), True
        elif away.get("_id") in team_ids or away.get("uid") in team_ids:
            cf, conceded, is_home = float(ca_), float(ch), False
        else:
            continue
        row: dict = {"cf": cf, "ca": conceded}
        tdate = ((m.get("time") or {}).get("date")) or ""
        if tdate:
            row["date"] = tdate
        fg_flag = _first_goal_flag(m, is_home)
        if fg_flag is not None:
            row["fg"] = fg_flag
        out.append(row)
    return out or None


def _scyc_has_half_time(stats: dict) -> bool:
    """True when a `stats_season_teamscoringconceding` doc carries REAL half-time
    data. Leagues without half-time scores (live: El Salvador Liga de Ascenso,
    season 145948) return `goalsscoredfirsthalf` / `goalsconcededfirsthalf` /
    `scoringathalftime` as stored zeros beside non-zero full-time goals, with no
    `goalsbyminutes` key. Real data = any first-half goal in the sample, or any
    non-zero goals-by-minute band. A side with real data but zero first-half
    goals scored AND conceded over its sample is vanishingly rare and is treated
    as missing (conservative: omit rather than assert 0)."""
    def _tot(block, key):
        rec = block.get(key) if isinstance(block, dict) else None
        v = rec.get("total") if isinstance(rec, dict) else None
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0

    scoring, conceding = stats.get("scoring") or {}, stats.get("conceding") or {}
    if _tot(scoring, "goalsscoredfirsthalf") + _tot(conceding, "goalsconcededfirsthalf") > 0:
        return True
    for blk in (scoring, conceding):
        bm = blk.get("goalsbyminutes") if isinstance(blk, dict) else None
        if isinstance(bm, dict):
            for rec in bm.values():
                if isinstance(rec, dict) and any(
                    isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0
                    for x in rec.values()
                ):
                    return True
    return False


def _parse_scoring_conceding(scyc_data: dict, venue: str) -> Optional[dict]:
    """Extract season scoring/conceding profile from stats_season_teamscoringconceding.

    This is the "Scoring & Conceding" stats subtab — the richest pre-match goals
    signal SportyBet exposes. Endpoint shape verified live 2026-06-25:
    stats_season_teamscoringconceding/{seasonid}/{uid}/{limit} (keyed by uid, the
    uniqueteam id — NOT _id) returns data.stats with `scoring`/`conceding` blocks,
    each carrying {total, home, away} venue splits for goalsscored, BTTS rate,
    failed-to-score rate, half-time scoring, and a goals-by-minute histogram.

    `venue` selects which venue split to surface for this fixture's role: "home"
    for the home team, "away" for the away team — a team's home goal rate is the
    relevant prior when it plays at home. Returns a dict of the goals-relevant
    averages (flat, venue-applied, for existing consumers) plus the WS6 D3
    `total` / `home` / `away` venue sub-blocks (each with its own `matches`) and
    the 15-minute `minutes` goal histogram, or None when the season has no
    recorded matches yet.
    """
    if not scyc_data:
        return None
    stats = scyc_data.get("stats")
    if not isinstance(stats, dict):
        return None
    # Gate on the side's TOTAL matches, not only its own-venue count: a side with 0
    # matches at its venue but matches elsewhere still has a usable total block.
    if not ((stats.get("totalmatches") or {}).get("total")) and not (
        (stats.get("totalmatches") or {}).get(venue)
    ):
        return None
    scoring = stats.get("scoring") or {}
    conceding = stats.get("conceding") or {}
    half_time = _scyc_has_half_time(stats)

    def avg(block: dict, key: str, v: str) -> Optional[float]:
        rec = block.get(key)
        val = rec.get(v) if isinstance(rec, dict) else None
        return round(float(val), 2) if isinstance(val, (int, float)) else None

    def _bands(block: dict, v: str) -> dict[str, float]:
        """15-minute goal bands for one block/venue (WS6 D3)."""
        bm = block.get("goalsbyminutes")
        out: dict[str, float] = {}
        if isinstance(bm, dict):
            for band, rec in bm.items():
                val = rec.get(v) if isinstance(rec, dict) else None
                if isinstance(val, (int, float)):
                    out[band] = round(float(val), 2)
        return out

    def block_for(v: str) -> dict:
        """The goals-relevant rates for one venue split (total/home/away)."""
        m = ((stats.get("totalmatches") or {}).get(v)) or 0
        if not m:
            return {}
        out = {
            "matches": int(m),
            "scored_avg": avg(scoring, "goalsscoredaverage", v),
            "conceded_avg": avg(conceding, "goalsconcededaverage", v),
            "btts_rate": avg(scoring, "bothteamsscoredaverage", v),
            "failed_to_score_rate": avg(scoring, "failedtoscoreaverage", v),
            "clean_sheet_rate": avg(conceding, "cleansheetsaverage", v),
        }
        # Half-time fields only for a league that records half-time scores: in
        # one that does not (El Salvador's second tier) every first-half figure
        # is a stored 0, which would read as "never scores in the first half".
        if half_time:
            out["scoring_1h_rate"] = avg(scoring, "scoringathalftimeaverage", v)
            out["goals_1h_avg"] = avg(scoring, "goalsscoredfirsthalfaverage", v)
            scored_bands = _bands(scoring, v)
            conc_bands = _bands(conceding, v)
            if scored_bands:
                out["goals_2h_avg"] = round(sum(scored_bands.get(b, 0.0) for b in ("46-60", "61-75", "76-90")), 2)
            if conc_bands:
                out["conceded_2h_avg"] = round(sum(conc_bands.get(b, 0.0) for b in ("46-60", "61-75", "76-90")), 2)
            out["conceded_1h_avg"] = avg(conceding, "goalsconcededfirsthalfaverage", v)
        return {k: x for k, x in out.items() if x is not None}

    out = block_for(venue)
    # Drop keys that came back null so the report only shows real values.
    cleaned = {k: v for k, v in out.items() if v is not None}
    # WS6 D3: the total block and BOTH venue blocks as sibling sub-blocks, each
    # carrying its own `matches` sample — the flat venue-applied keys above stay
    # for the existing consumers (sportyBetStats.ts gates on them). The engine's
    # E2 season-rates screen reads `scoringConceding.<side>.<side>` (a side's own
    # venue) with a fallback to the flat keys.
    for block_name in ("total", "home", "away"):
        blk = block_for(block_name)
        if blk:
            cleaned[block_name] = blk
    # WS6 D3: goals-by-minute histogram (15-minute bands) for this side's venue.
    # Live shape (Ferencvarosi 142776/1925): `scoring.goalsbyminutes` and
    # `conceding.goalsbyminutes` map each band to {total, home, away} per-match
    # averages; leagues without half-time data have no such key at all.
    scored_bands = _bands(scoring, venue) if half_time else {}
    conc_bands = _bands(conceding, venue) if half_time else {}
    if scored_bands or conc_bands:
        cleaned["minutes"] = {"scored": scored_bands, "conceded": conc_bands}
    return cleaned if any(k != "matches" for k in cleaned) else None


def _parse_funfacts(funfacts_data: dict) -> Optional[list[str]]:
    """Extract pre-match textual facts from match_funfacts — the closest verified
    gismo equivalent to a "commentary" subtab (live-probed 2026-06-21: no
    `probability`/`commentary`-named gismo endpoint exists under any plausible
    query string; SportyBet's implied "probability" is just de-vigged odds, which
    the engine already derives via Shin power-method de-vig from the captured
    `odds` block — no extra fetch needed for that).
    """
    if not funfacts_data:
        return None
    facts = funfacts_data.get("funfacts") or []
    out = [str(f) for f in facts if f]
    return out or None


def _parse_season_halves(scyc_data: dict) -> Optional[dict]:
    """First/second-half goal totals for one side's matches (WS6 / engine E2).

    Source: the same `stats_season_teamscoringconceding/{season}/{uid}/10` doc
    `_parse_scoring_conceding` reads (live-verified 2026-10-16, season 145948 /
    uid 574741): `stats.scoring.goalsscored.total` + `goalsscoredfirsthalf.total`
    and `stats.conceding.goalsconceded.total` + `goalsconcededfirsthalf.total`,
    over `stats.totalmatches.total` matches (the doc's `/10` argument is a
    last-10-matches window, so `matches` is that real sample, not the season's
    played count). Output is `{goals_p1, goals_p2, matches}`: goals scored AND
    conceded in the side's matches, split first half / second half (second =
    total minus first). The engine pools the two sides into a first-half share.

    Returns None when the half split is not usable: any figure missing, no
    matches, or first-half goals of 0 despite goals in the matches — leagues
    without half-time data (El Salvador's second tier) record
    `goalsscoredfirsthalf` = 0 for everyone, which would otherwise read as
    "no goals ever in the first half". Never estimated.
    """
    if not scyc_data or not isinstance(scyc_data, dict):
        return None
    stats = scyc_data.get("stats")
    if not isinstance(stats, dict):
        return None

    def _tot(block: dict, key: str) -> Optional[float]:
        rec = block.get(key) if isinstance(block, dict) else None
        v = rec.get("total") if isinstance(rec, dict) else None
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None

    scoring = stats.get("scoring") or {}
    conceding = stats.get("conceding") or {}
    gs, gs1 = _tot(scoring, "goalsscored"), _tot(scoring, "goalsscoredfirsthalf")
    gc, gc1 = _tot(conceding, "goalsconceded"), _tot(conceding, "goalsconcededfirsthalf")
    matches = _tot(stats, "totalmatches")
    if None in (gs, gs1, gc, gc1, matches) or matches <= 0:
        return None
    total = gs + gc
    p1 = gs1 + gc1
    if total <= 0 or p1 <= 0 or p1 > total:
        return None
    return {"goals_p1": int(p1), "goals_p2": int(total - p1), "matches": int(matches)}


def _parse_disciplinary(disc_data: dict, venue: str) -> Optional[dict]:
    """Cards/fouls per team from stats_season_teamdisciplinary/{seasonid}/{uid}.

    Marginal goals signal (card-heavy refs → stoppages, fewer goals). Defensive
    against unverified schema: known gismo disciplinary docs expose a `stats` dict
    with per-match averages; we read the documented keys and return None on any
    shape mismatch (never fabricate — see oracle_gismo_parsers).
    `venue` selects the home/away split when present, falling back to `total`.

    [2026-10-17 WS8 — fouls key] Live-checked 2026-10-17 (season 145948 team
    574741 and season 142776 team 1925, both saved under tools/fixtures/gismo/):
    the doc's `stats` keys are `totalmatches`, `yellowcards[average]`,
    `yellowredcards[average]`, `redcards[average]` and
    `penaltiesawardedagainst[average]`, each `{total, home, away}`. There is NO
    fouls key: `foulsaverage` never existed, so `fouls_avg` was always empty. It
    is removed rather than faked (free kicks awarded are not fouls committed).
    The real keys the endpoint does carry are read instead: `yellowred_avg` and
    `penalties_against_avg`.
    """
    if not disc_data:
        return None
    stats = disc_data.get("stats")
    if not isinstance(stats, dict):
        return None

    def avg(key: str) -> Optional[float]:
        rec = stats.get(key)
        if isinstance(rec, dict):
            v = rec.get(venue, rec.get("total"))
        else:
            v = rec
        return round(float(v), 2) if isinstance(v, (int, float)) else None

    out: dict[str, Optional[float]] = {
        "yellow_avg": avg("yellowcardsaverage"),
        "red_avg": avg("redcardsaverage"),
        "yellowred_avg": avg("yellowredcardsaverage"),
        "penalties_against_avg": avg("penaltiesawardedagainstaverage"),
    }
    # Total-cards display figure (owner reference-screenshot request, 2026-07-20):
    # only computed when yellow is present — red defaults to 0.0 when genuinely
    # absent, but a missing yellow means the whole record is unreliable, so no
    # total is fabricated from red_avg alone.
    if out["yellow_avg"] is not None:
        out["total_avg"] = round(out["yellow_avg"] + (out["red_avg"] or 0.0), 2)
    cleaned = {k: v for k, v in out.items() if v is not None}
    return cleaned or None


def _parse_position_history(ph_data: dict, uid: Optional[int] = None) -> Optional[dict]:
    """League-position trend from stats_season_teampositionhistory/{seasonid}/{uid}.

    Momentum signal: a team climbing vs sliding over recent rounds. Defensive parse —
    returns {current, best, worst, trend} where trend = sign(earliest − latest) so a
    positive trend means improving (lower position number). None on shape mismatch.

    [2026-10-16 WS6 D2 — root-cause fix] The old parser looked for a key named
    `positionhistory`/`history`, which does not exist: live probe (season 145948)
    shows the payload's `currentseason` is a dict keyed by the team's uniqueteam
    `uid` (string) whose value is a list of `{_doc: seasonpos, round, position,
    seasonid, matchid}` rows, most-recent-last. That mismatch gave 0/131 coverage.
    `uid` selects the right team's series; `tableSize` comes from the doc's own
    `teamcount`. `trend_last5` is (position 5 rounds ago − now), positive =
    climbed. `rounds` is the sorted [[round, position], …] series.
    """
    if not ph_data:
        return None
    rows: Optional[list] = None
    cs = ph_data.get("currentseason") if isinstance(ph_data, dict) else None
    if isinstance(cs, dict):
        # With a uid, ONLY that team's series is accepted (never another team's).
        keys = [str(uid)] if uid is not None else list(cs.keys())
        for key in keys:
            rec = cs.get(key)
            if isinstance(rec, list) and rec:
                rows = rec
                break
    if not rows:
        # Legacy fallback for older/fixture payloads that carried a flat list.
        hist = ph_data.get("positionhistory") or ph_data.get("history")
        rows = hist if isinstance(hist, list) and hist else None
    if not rows:
        return None
    series: list[tuple[float, int]] = []
    for entry in rows:
        if isinstance(entry, dict):
            p = entry.get("position")
            r = entry.get("round")
        else:
            p, r = entry, None
        if isinstance(p, (int, float)):
            series.append((float(r) if isinstance(r, (int, float)) else float(len(series) + 1), int(p)))
    if not series:
        return None
    series.sort(key=lambda t: t[0])
    positions = [p for _, p in series]
    current = positions[-1]
    trend = positions[0] - current  # >0 = climbed (lower number = better)
    out: dict = {
        "current": current,
        "best": min(positions),
        "worst": max(positions),
        "trend": trend,
        "n": len(positions),
        "rounds": [[int(r) if float(r).is_integer() else r, p] for r, p in series],
    }
    if len(positions) >= 6:
        out["trend_last5"] = positions[-6] - current
    teamcount = ph_data.get("teamcount") if isinstance(ph_data, dict) else None
    if isinstance(teamcount, (int, float)) and not isinstance(teamcount, bool) and teamcount >= 2:
        out["tableSize"] = int(teamcount)
    return out


def _parse_top_goals(tg_data: dict, team_id: Optional[int], team_uid: Optional[int]) -> Optional[dict]:
    """Top-scorer concentration from stats_season_topgoals/{seasonid}.

    Key-player-absence signal when paired with news intel: a team whose goals are
    concentrated in one scorer is more fragile to that player's absence. Returns
    {top_scorer_goals, top_scorer_name} for this fixture's team. Defensive parse.

    [2026-09-09 shape-drift fix] Live re-probe (season 140786): entries are
    `_doc: toplistentry` with `teams: {<uid>: {goals, matches, ...}}` — a
    per-team dict keyed by uid string — NOT the flat `team: {_id, uid}` +
    top-level `goals` shape the original parse assumed (which returned None for
    every fixture, dropping topGoals to 0/202 in the 2026-09-08 lake). Both
    shapes are handled; the uid-keyed dict is matched by uid OR _id string.
    NO `total` fallback (that would wrongly return the league's overall top
    scorer for every side — same rule as _parse_top_assists).
    """
    if not tg_data:
        return None
    players = tg_data.get("topgoals") or tg_data.get("players")
    if not isinstance(players, list) or not players:
        return None
    id_strs = {str(v) for v in (team_id, team_uid) if v is not None}
    for p in players:
        if not isinstance(p, dict):
            continue
        goals: Optional[float] = None
        # New shape: teams is a dict keyed by team-id string.
        teams = p.get("teams")
        if isinstance(teams, dict):
            for key, rec in teams.items():
                if not isinstance(rec, dict):
                    continue
                if str(key) in id_strs:
                    g = rec.get("goals")
                    if isinstance(g, (int, float)):
                        goals = float(g)
                    break
        # Legacy shape: flat team object + top-level goals.
        if goals is None:
            team = p.get("team") or {}
            tid = team.get("_id") if isinstance(team, dict) else None
            tuid = team.get("uid") if isinstance(team, dict) else None
            if (team_id and tid == team_id) or (team_uid and tuid == team_uid):
                g = p.get("goals")
                if isinstance(g, (int, float)):
                    goals = float(g)
        if goals is None:
            continue
        pobj = p.get("player")
        name = "?"
        if isinstance(pobj, dict) and pobj.get("name"):
            name = pobj.get("name")
        elif p.get("name"):
            name = p.get("name")
        res = {
            "top_scorer_goals": int(goals),
            "top_scorer_name": str(name),
        }
        # Player id (when the entry carries one) lets availability match the top
        # scorer against injury / lineup rows by id instead of by spelling.
        pid = pobj.get("_id") if isinstance(pobj, dict) else None
        if isinstance(pid, (int, float)) and not isinstance(pid, bool):
            res["top_scorer_id"] = int(pid)
        return res
    return None


def _parse_squad_averages(squad_data: dict) -> Optional[dict]:
    """Mean age/height/weight across a team's roster from stats_team_squad/{uid}.

    Live gismo shape (verified 2026-07-20 against a live MLS Next Pro fixture):
    keyed by the team's "uniqueteam" `uid` — NOT the "team" doctype `_id` that
    match_info/stats_season_tables/stats_season_goals/stats_season_fixtures use
    (passing `_id` here returns an empty `players` list, not an error — the
    same silent-mismatch trap documented on _parse_overunder). `players[]` each
    carry `birthdate.uts` (age computed from this vs. now), `height` (cm),
    `weight` (kg).

    Data-quality gotcha (live-verified, not assumed): lower-tier leagues have
    real gaps in this roster data — height/weight are `0` (a null sentinel,
    not a real measurement — no professional player is 0cm/0kg) for a material
    fraction of players (4/13 and 4/19 on the two sides of the verifying
    fixture). Zero-valued height/weight are excluded from their averages so a
    missing-data sentinel never silently drags the mean down; age has no such
    sentinel (birthdate was 100% populated on both verifying rosters) but is
    still defensively skipped per-player on any unparseable birthdate.
    """
    if not squad_data:
        return None
    players = squad_data.get("players")
    if not isinstance(players, list) or not players:
        return None
    now = time.time()
    ages: list[float] = []
    heights: list[float] = []
    weights: list[float] = []
    for p in players:
        if not isinstance(p, dict):
            continue
        bd = p.get("birthdate")
        uts = bd.get("uts") if isinstance(bd, dict) else None
        if isinstance(uts, (int, float)) and uts > 0:
            ages.append((now - uts) / 31_557_600)  # seconds per Julian year
        h = p.get("height")
        if isinstance(h, (int, float)) and h > 0:
            heights.append(float(h))
        w = p.get("weight")
        if isinstance(w, (int, float)) and w > 0:
            weights.append(float(w))
    out: dict[str, float] = {}
    if ages:
        out["avg_age"] = round(sum(ages) / len(ages), 1)
    if heights:
        out["avg_height_cm"] = round(sum(heights) / len(heights), 1)
    if weights:
        out["avg_weight_kg"] = round(sum(weights) / len(weights), 1)
    return out or None


def _parse_top_assists(ta_data: dict, team_id: Optional[int], team_uid: Optional[int]) -> Optional[dict]:
    """Top-assister concentration from stats_season_topassists/{seasonid}.

    [B-0 2026-09-04] Live-probed confirmed no-auth endpoint (Real Sociedad season
    142176): response is `{season, players[], teams{}}`, mirroring
    stats_season_topgoals. Each `players[]` entry carries `player.name`,
    `teams{<uid>: {assists, matches, minutes_played, substituted_in}}` and a
    `total{assists,...}`. Mirrors `_parse_top_goals`: returns this fixture's
    team's lead assister (team concentration → creative-absence fragility).
    """
    if not ta_data:
        return None
    entries = ta_data.get("topassists") or ta_data.get("players")
    if not isinstance(entries, list) or not entries:
        return None
    for p in entries:
        if not isinstance(p, dict):
            continue
        # teams dict keyed by the team's id string (uid-like). Match ONLY the
        # fixture's own team — no `total` fallback (that would wrongly return the
        # league's overall top assister for every side, see oracle_gismo_parsers).
        teams = p.get("teams")
        assists: Optional[float] = None
        if isinstance(teams, dict):
            for key, rec in teams.items():
                if not isinstance(rec, dict):
                    continue
                if (team_uid is not None and str(key) == str(team_uid)) or (
                    team_id is not None and str(key) == str(team_id)
                ):
                    a = rec.get("assists")
                    if isinstance(a, (int, float)):
                        assists = float(a)
                    break
        if assists is None:
            continue
        name = "?"
        pobj = p.get("player")
        if isinstance(pobj, dict) and pobj.get("name"):
            name = pobj.get("name")
        elif p.get("name"):
            name = p.get("name")
        return {
            "top_assister_assists": int(assists),
            "top_assister_name": str(name),
        }
    return None


def _parse_lineup(lu_data: dict) -> Optional[dict]:
    """Per-team match lineups from stats_match_lineup/{mid}.

    [B-0 2026-09-04] Live-probed confirmed no-auth endpoint (match 72478584):
    `{teams{home,away}, players{home[],away[]}, substitutes{home[],away[]},
    didnotplay{home[],away[]}, managers{home,away}}`. Each lineup player carries
    `{player{name,_id}, team, substitute, shirtnumber, position{name,matchpos},
    minutesplayed}` — the `position.matchpos` string IS the formation slot code
    (G=GK, D/M/F for defenders/midfielders/forwards etc.), so this single call
    covers the **lineups**, **formations**, **substitutions** and
    **staff/managers** tables advertised in `statscoverage`. Compacted to
    report-friendly summaries; the full payload lives verbatim in the sidecar's
    raw catch-all + raw-JSON dump.
    """
    if not lu_data or not isinstance(lu_data.get("teams"), dict):
        return None
    managers = lu_data.get("managers") if isinstance(lu_data.get("managers"), dict) else {}

    def compact(entries):
        players = []
        for e in entries or []:
            if not isinstance(e, dict):
                continue
            p = e.get("player")
            pos = e.get("position") or {}
            players.append({
                "name": p.get("name") if isinstance(p, dict) and p.get("name") else "?",
                "shirtnumber": e.get("shirtnumber"),
                "position": pos.get("name"),
                "formation_code": pos.get("matchpos"),
                "substitute": bool(e.get("substitute")),
                "minutesplayed": e.get("minutesplayed"),
            })
        return players

    sides = {}
    for side in ("home", "away"):
        sides[side] = {
            "count": len((lu_data.get("players", {}) or {}).get(side) or []),
            "players": compact((lu_data.get("players", {}) or {}).get(side)),
            "manager": managers.get(side, {}).get("name") if isinstance(managers.get(side), dict) else None,
        }
    return {
        "home": sides["home"],
        "away": sides["away"],
        "substitutes": (lu_data.get("substitutes") or {}),
        "didnotplay": (lu_data.get("didnotplay") or {}),
    }


def _parse_team_profile(ti_data: dict, ref_uts: Optional[float] = None) -> Optional[dict]:
    """Team identity/kit/staff from stats_team_info/{uid}.

    [B-0 2026-09-04] Live-probed confirmed no-auth endpoint: `{team{name,
    founded}, homejersey, awayjersey, awayjersey2, gkjersey, stadium, manager,
    matchup, twitter, hashtag}`. Covers the **jerseys**, **stadium** and
    **staff/managers** tables advertised in `statscoverage` for each fixture
    side. Report-only descriptive context (kit/founding) — not a pricing signal.

    [WS6 2026-10-17 manager tenure] Live-checked 2026-10-16 (Ferencvarosi uid
    1925, Plzen uid 4502): `manager` is a player-style object whose
    `membersince.uts` is the appointment date (Unix seconds). That is the one
    working source — `match_info.manager.<side>` carries NO `membersince`, and
    `stats_uniqueteam_seasonofficials/{season}/{uid}` returns an unrelated
    season doc / nothing, so neither is used. With a reference time `ref_uts`
    (the fixture kickoff, else now) it adds `manager_since` (uts) and
    `manager_days` (whole days in post, never negative) — the new-manager
    signal the Context family reads. Omitted when `membersince` is absent.
    """
    if not ti_data:
        return None
    out: dict = {}
    tm = ti_data.get("team") or {}
    if isinstance(tm, dict):
        if tm.get("name"):
            out["name"] = tm.get("name")
        if tm.get("founded"):
            out["founded"] = tm.get("founded")
        # [2026-11-04 no-selection audit Q6] Sportradar's team id and its level fields. The doc names a youth side
        # without its tag ('SSC Napoli', _id 1177127) but carries suffix 'U20' (senior Napoli: _id 2714, suffix
        # null); the engine's entity gate reads them to clear a false "different team" warning, never to admit one.
        if isinstance(tm.get("_id"), int) and not isinstance(tm.get("_id"), bool):
            out["uid"] = tm["_id"]
        if isinstance(tm.get("suffix"), str) and tm["suffix"].strip():
            out["suffix"] = tm["suffix"].strip()
        if tm.get("sex") in ("m", "f"):
            out["sex"] = tm["sex"]
    for key in ("homejersey", "awayjersey", "awayjersey2", "gkjersey"):
        j = ti_data.get(key)
        if isinstance(j, dict) and j.get("base"):
            out[key] = {"base": j.get("base"), "type": j.get("type"), "real": bool(j.get("real"))}
    m = ti_data.get("manager")
    if isinstance(m, dict) and m.get("name"):
        out["manager"] = m.get("name")
        since = (m.get("membersince") or {}).get("uts") if isinstance(m.get("membersince"), dict) else None
        if isinstance(since, (int, float)) and not isinstance(since, bool) and since > 0:
            out["manager_since"] = int(since)
            ref = float(ref_uts) if isinstance(ref_uts, (int, float)) and not isinstance(ref_uts, bool) else time.time()
            out["manager_days"] = max(0, int((ref - since) // 86400))
    elif isinstance(m, str) and m:
        out["manager"] = m
    st = ti_data.get("stadium")
    if isinstance(st, dict) and st.get("name"):
        out["stadium"] = {"name": st.get("name"), "city": st.get("city"), "capacity": st.get("capacity")}
    for k in ("twitter", "hashtag", "matchup"):
        v = ti_data.get(k)
        if isinstance(v, str) and v:
            out[k] = v
    return out or None


def _parse_match_stats(ms_data: dict) -> Optional[dict]:
    """Per-player match statistics from stats_match_stats/{mid}.

    [B-0 2026-09-04] Live-probed confirmed no-auth endpoint: match-level
    `complexstat` — each side's `players{<pid>: {position, stats{minutes,
    shots_on_goal, shots_off_goal, saves, starting}}}`. Only populated after the
    match is live/completed (pre-match fixtures return nothing), so this is a
    post-match/matchdetails capture — not a pre-match signal.
    """
    if not ms_data:
        return None
    match = ms_data.get("match") or {}
    teams = match.get("teams") or {}
    out: dict = {}
    for side in ("home", "away"):
        t = teams.get(side)
        if not isinstance(t, dict):
            continue
        players = []
        for pid, rec in (t.get("players") or {}).items():
            if not isinstance(rec, dict):
                continue
            pos = rec.get("position") or {}
            stats = rec.get("stats") or {}
            row = {"name": rec.get("name"), "position": pos.get("name")}
            for skey in ("minutes", "shots_on_goal", "shots_off_goal", "saves", "starting"):
                branch = stats.get(skey)
                sv = (branch or {}).get("value", {}).get("total") if isinstance(branch, dict) else None
                if sv is not None:
                    row[skey] = sv
            players.append(row)
        if players:
            out[side] = players
    return out or None


def _probe_first_gismo(candidates: list[str]) -> Optional[dict]:
    """Return the first gismo doc whose query resolves (non-exception), else None.

    [B-0 2026-09-04] Used for the two `statscoverage` tables (goal minutes, injury
    list) that DID NOT resolve on the no-auth host under any probed name — they
    sit behind the SIR token host (see oracle_gismo_parsers). This helper keeps a
    best-effort probe list live so a renamed/newly-exposed no-auth equivalent is
    captured with zero config change, degrading safely to None otherwise.
    """
    for q in candidates:
        data = _gismo_doc(q)
        if data:
            return data
    return None


# §23.13 (WS9-A, D11) match_details cache: finished matches never change, so
# each id is fetched once and cached forever on disk.
_MATCH_DETAILS_DIR = ROOT / ".tmp" / "cache" / "match_details"


def _match_details_path(match_id: str) -> "Path":
    return _MATCH_DETAILS_DIR / f"{match_id}.json"


def _read_match_details_cache(match_id: str) -> Optional[dict]:
    try:
        raw = _match_details_path(match_id).read_text(encoding="utf-8")
        doc = json.loads(raw)
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError):
        return None


def _write_match_details_cache(match_id: str, doc: dict) -> None:
    import uuid
    # Unique tmp name per writer: concurrent fixtures can fetch the same match.
    tmp = _MATCH_DETAILS_DIR / f"{match_id}.{os.getpid()}.{uuid.uuid4().hex}.json.tmp"
    try:
        _MATCH_DETAILS_DIR.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, _MATCH_DETAILS_DIR / f"{match_id}.json")
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        # cache is an optimisation, never fatal


def _fetch_match_details(match_id: str) -> Optional[dict]:
    """§23.13 WS9-A: one finished match's half-split counts from gismo.

    ``match_details/{id}`` returns per match, split by half: cards, offsides,
    fouls, corners, shots on/off target, saves, possession. Cached forever in
    ``.tmp/cache/match_details/<id>.json`` (finished matches never change).
    Only numeric match ids are fetched (path-traversal guard, same as the
    fixture detail). Returns the ``data`` dict, or None on any failure.
    """
    if not str(match_id).isdigit():
        return None
    cached = _read_match_details_cache(str(match_id))
    if cached is not None:
        return cached
    doc = _gismo_doc(f"match_details/{match_id}")
    import time as _time
    _time.sleep(_SB_PACE)
    if not isinstance(doc, dict):
        return None
    # An empty / exception / unparseable doc is never cached (it would pin a
    # transient failure forever); the caller just sees "no data".
    if not _parse_match_details_counts(doc):
        return None
    _write_match_details_cache(str(match_id), doc)
    return doc


_SPECIALS_FETCHES = 0
_SPECIALS_LOCK = threading.Lock()


def _specials_fetch_budget() -> float:
    """Per-run cap on UNCACHED match_details fetches for specialsRecent.

    ``ORACLE_SPECIALS_FETCH_BUDGET`` (default 300); ``<= 0`` means unbounded,
    like ``ORACLE_ENRICH_BUDGET_SEC``. A bad value falls back to the default.
    """
    try:
        raw = int(os.environ.get("ORACLE_SPECIALS_FETCH_BUDGET", "300"))
    except ValueError:
        raw = 300
    return float("inf") if raw <= 0 else raw


def _fetch_match_details_budgeted(match_id: str) -> Optional[dict]:
    """``_fetch_match_details`` for specialsRecent: cached reads are free; an
    uncached fetch spends one unit of the per-run budget and, once spent, is
    skipped (None) so a cold cache cannot blow the scrape-time limit."""
    global _SPECIALS_FETCHES
    mid = str(match_id)
    if mid.isdigit():
        cached = _read_match_details_cache(mid)
        if cached is not None:
            return cached
        with _SPECIALS_LOCK:
            if _SPECIALS_FETCHES >= _specials_fetch_budget():
                return None
            _SPECIALS_FETCHES += 1
    return _fetch_match_details(mid)


def _num_or_none(v) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _parse_goal_minutes(gm_data: dict) -> Optional[dict]:
    """Best-effort goal-minute chart (scored goals binned by minute).

    [B-0 2026-09-04] The `goalminute`/`goalminscorer` tables did not resolve on
    the no-auth host under ~16 probed names (stats_match_goalminutes,
    stats_team_goalminutes/{uid}, stats_season_goalminutes, stats_tabdata_* etc.)
    — they are behind the SIR token host. This parser accepts whatever shape
    resolves and normalises to `{home:[...], away:[...]}` or a raw list, returning
    None (degrade) on any shape mismatch. Record shell for a future
    token-harvested capture — never fabricates.
    """
    if not gm_data:
        return None
    out: dict = {}
    raw = gm_data.get("goalsminute") or gm_data.get("minutes")
    for side in ("home", "away"):
        rec = gm_data.get(side) or raw
        if isinstance(rec, list):
            out[side] = rec
    return out or gm_data


def _parse_injuries(inj_data: dict) -> Optional[dict]:
    """Best-effort injury-list capture.

    [B-0 2026-09-04] `injurylist` did not resolve on the no-auth host under
    ~10 probed names (stats_team_injurylist, stats_team_injuries, stats_match_*,
    stats_tabdata_*). Record shell for a future token-harvested capture; returns
    the raw doc structure as captured or None (degrade) on absence — never
    fabricates. No team-name → player mapping is attempted here (that belongs to
    the reconcile layer).
    """
    return inj_data if inj_data else None


def _parse_season_injuries(
    inj_data: dict, uid: Optional[int], kickoff_uts: Optional[float] = None
) -> Optional[dict]:
    """Per-team injury/suspension summary from stats_season_injuries/{season} (WS6 D6).

    Live-verified shape 2026-10-16 (season 142776, UEFA Europa League; the El
    Salvador league returns []): `data` is a LIST of `playerstatus` objects, each
    carrying `uniqueteam._id` (the uid), `player.{_id, name}` and
    `status.{missing, doubtful, start.uts, end.uts}` (`end` = expected return).
    The list covers the WHOLE league, so it is filtered to one team here.

    - A status whose `end.uts` is before `kickoff_uts` has expired by kickoff and
      is not counted (neither missing nor doubtful); one with no `end` counts.
    - A player is counted once (de-duplicated by player id, falling back to name):
      a missing row wins over a doubtful one.
    - An EMPTY league list means "this league publishes no injury data" -> None.
      A NON-empty list where this team has no rows means "nobody reported" ->
      `{missing: 0, doubtful: 0, missing_ids: [], missing_names: []}`, so a
      side-versus-side comparison can still fire.

    Returns {missing, doubtful, missing_ids, missing_names}.
    """
    if not isinstance(inj_data, list) or not inj_data or uid is None:
        return None
    seen: dict = {}
    for rec in inj_data:
        if not isinstance(rec, dict):
            continue
        team = rec.get("uniqueteam") or {}
        if team.get("_id") != uid:
            continue
        status = rec.get("status") or {}
        end = (status.get("end") or {}).get("uts") if isinstance(status.get("end"), dict) else None
        if (
            isinstance(end, (int, float)) and not isinstance(end, bool)
            and kickoff_uts is not None and end < kickoff_uts
        ):
            continue
        missing, doubtful = bool(status.get("missing")), bool(status.get("doubtful"))
        if not (missing or doubtful):
            continue
        player = rec.get("player") or {}
        pid = player.get("_id")
        pid = int(pid) if isinstance(pid, (int, float)) and not isinstance(pid, bool) else None
        name = player.get("name").strip() if isinstance(player.get("name"), str) else ""
        key = pid if pid is not None else (name or id(rec))
        prev = seen.get(key)
        if prev is None or (missing and not prev[0]):
            seen[key] = (missing, pid, name)
    missing_ids = sorted({p for m, p, _ in seen.values() if m and p is not None})
    missing_names = [n for m, _, n in seen.values() if m and n]
    n_missing = sum(1 for m, _, _ in seen.values() if m)
    n_doubtful = sum(1 for m, _, _ in seen.values() if not m)
    return {
        "missing": n_missing,
        "doubtful": n_doubtful,
        "missing_ids": missing_ids,
        "missing_names": missing_names,
    }


def _parse_average_squad(aqs_data: dict) -> Optional[dict]:
    """Usual starting XI + formation from stats_team_averagesquad/{uid} (WS6 D6).

    Live-verified shape 2026-10-16 (uid 1925, Ferencvari): `data` carries
    `players` (the usual XI, each a player object with `_id`/`name`),
    `formation` ("4-2-3-1") and `averagestartingxiage`. Absent for small leagues
    (El Salvador returned {"players": null}).
    """
    if not aqs_data or not isinstance(aqs_data, dict):
        return None
    players = aqs_data.get("players")
    if not isinstance(players, list) or not players:
        return None
    out: dict = {}
    ids: list[int] = []
    names: list[str] = []
    for p in players:
        if not isinstance(p, dict):
            continue
        pid = p.get("_id")
        if isinstance(pid, (int, float)) and not isinstance(pid, bool):
            ids.append(int(pid))
        if isinstance(p.get("name"), str) and p["name"].strip():
            names.append(p["name"].strip())
    if ids:
        out["starting_xi_ids"] = ids
    if names:
        out["starting_xi_names"] = names
    fmt = aqs_data.get("formation")
    if isinstance(fmt, str) and fmt.strip():
        out["formation"] = fmt.strip()
    age = aqs_data.get("averagestartingxiage")
    if isinstance(age, (int, float)) and not isinstance(age, bool):
        out["avg_age"] = round(float(age), 1)
    return out or None


def _parse_match_squads(squads_data: dict) -> Optional[dict]:
    """Confirmed XI + formation from match_squads/{match} (WS6 D6).

    Live-verified shape 2026-10-16 (match 74172968): `data.home`/`data.away`
    each carry `startinglineup.{formation, players[]}` (players[] hold
    `playerid`/`playername`), filled close to kick-off and empty pre-match a
    long way out. Returns {home:{formation, player_ids, player_names, confirmed},
    away:{…}} or None.
    """
    if not squads_data or not isinstance(squads_data, dict):
        return None
    out: dict = {}
    for side in ("home", "away"):
        block = squads_data.get(side)
        if not isinstance(block, dict):
            continue
        sl = block.get("startinglineup")
        if not isinstance(sl, dict):
            continue
        players = sl.get("players")
        ids: list[int] = []
        names: list[str] = []
        if isinstance(players, list):
            for p in players:
                if not isinstance(p, dict):
                    continue
                pid = p.get("playerid")
                if isinstance(pid, (int, float)) and not isinstance(pid, bool):
                    ids.append(int(pid))
                nm = p.get("playername") or p.get("name")
                if isinstance(nm, str) and nm.strip():
                    names.append(nm.strip())
        entry: dict = {"confirmed": bool(ids)}
        if ids:
            entry["player_ids"] = ids
        if names:
            entry["player_names"] = names
        fmt = sl.get("formation")
        if isinstance(fmt, str) and fmt.strip():
            entry["formation"] = fmt.strip()
        out[side] = entry
    return out or None


def _parse_availability(
    inj_data: Optional[dict],
    squads_doc: Optional[dict],
    avg_squads: Optional[dict],
    top_goals: Optional[dict],
    home_uid: Optional[int],
    away_uid: Optional[int],
    kickoff_uts: Optional[float] = None,
) -> Optional[dict]:
    """Per-side squad availability (WS6 D6), merged into stats.availability.

    Combines three sources: the league injury list (`stats_season_injuries`,
    filtered to the team), the confirmed XI (`match_squads`), and the usual XI +
    formation (`stats_team_averagesquad`).

    Evidence rules (nothing is invented):
    - `missing` / `doubtful` / injury-based `missing_usual_starters` are emitted
      only when the league publishes an injury list at all (non-empty); a team
      with no rows then reads 0 / 0 / 0.
    - When a confirmed XI of >= 11 players AND the usual XI both exist, the
      lineup is authoritative for the top scorer (missing when not in it), and
      `missing_usual_starters` = usual starters absent from the confirmed XI AND
      on the injury/suspension list (`missing`). A usual starter merely rotated
      out is NOT missing; without an injury feed the count is not emitted.
    - `keyPlayerPresent` (the flag `source_families.context_signals` reads) is
      set ONLY when one of those two evidence bases exists: 0 when the top
      scorer is out or >= 2 usual starters are, else 1. A formation or
      `confirmed_xi` flag alone never sets it.
    Returns None when no side has any availability signal.
    """
    if not inj_data and not squads_doc and not avg_squads:
        return None
    top_goals = top_goals or {}
    feed = isinstance(inj_data, list) and bool(inj_data)
    out: dict = {}
    for side, uid in (("home", home_uid), ("away", away_uid)):
        entry: dict = {}
        inj = _parse_season_injuries(inj_data, uid, kickoff_uts) if feed else None
        if inj is not None:
            entry["missing"] = inj["missing"]
            entry["doubtful"] = inj["doubtful"]
        aqs = (avg_squads or {}).get(side) or {}
        xi_ids = set(aqs.get("starting_xi_ids") or [])
        if aqs.get("formation"):
            entry["formation"] = aqs["formation"]
        squads = (squads_doc or {}).get(side) or {}
        confirmed_ids = set(squads.get("player_ids") or [])
        if squads:
            entry["confirmed_xi"] = bool(squads.get("confirmed"))
            if squads.get("formation"):
                entry.setdefault("formation", squads["formation"])

        tg = top_goals.get(side) or {}
        scorer_id, scorer = tg.get("top_scorer_id"), tg.get("top_scorer_name")
        basis = False
        top_out = False
        if inj is not None:
            basis = True
            if xi_ids:
                entry["missing_usual_starters"] = len(xi_ids & set(inj["missing_ids"]))
            if isinstance(scorer_id, int):
                top_out = scorer_id in inj["missing_ids"]
            elif isinstance(scorer, str) and scorer:
                top_out = scorer in (inj["missing_names"] or [])
        if len(confirmed_ids) >= 11 and xi_ids:
            # Rotation (a usual starter simply not in the XI) is NOT "missing":
            # count only absent starters the injury feed flags missing/doubtful.
            if inj is not None:
                entry["missing_usual_starters"] = len((xi_ids - confirmed_ids) & set(inj["missing_ids"]))
            basis = True
            if isinstance(scorer_id, int):
                top_out = scorer_id not in confirmed_ids
        if top_out:
            entry["missing_top_scorer"] = True
        if basis:
            entry["keyPlayerPresent"] = 0 if (
                top_out or (entry.get("missing_usual_starters") or 0) >= 2
            ) else 1
        if entry:
            out[side] = entry
    return out or None


def _merge_event_availability(external: Optional[dict], gismo: Optional[dict]) -> Optional[dict]:
    """Event-level `availability` = external (Kaggle) table + the gismo block (WS6 D6).

    `source_families.context_signals` and the verifier read
    `ev.availability.<side>.{keyPlayerPresent, missing_usual_starters}` at the
    EVENT level, while the scraper builds the gismo block under `stats.availability`;
    this folds the latter into the former, per side, with the gismo value
    winning wherever it has one (the external `idx`/`keyPlayerPresent` stays as
    the fallback for sides gismo says nothing about). A real external
    `keyPlayerPresent = 0` is never overwritten by a gismo 1 (the absence is
    kept if either source reports it). Returns the external block untouched when
    gismo has nothing, and never invents a side."""
    if not gismo:
        return external
    out: dict = {"home": None, "away": None}
    for side in ("home", "away"):
        ext = (external or {}).get(side)
        gz = gismo.get(side)
        if isinstance(gz, dict) and gz:
            merged = {**(ext if isinstance(ext, dict) else {}), **gz}
            if isinstance(ext, dict) and ext.get("keyPlayerPresent") == 0:
                merged["keyPlayerPresent"] = 0
            out[side] = merged
        else:
            out[side] = ext
    return out


def _parse_venue(mi_data: dict) -> Optional[dict]:
    """Stadium name/city/country/capacity from match_info's embedded `stadium`
    object — report-only descriptive context, NOT a pricing signal.

    Discovery note (2026-07-21): there is NO separate gismo venue/stadium query.
    8 plausible names (venue/{id}, stadium/{id}, stats_venue/{id}, venueinfo/{id},
    stats_stadium/{id}, stadiuminfo/{id}, stats_venue_info/{id},
    stats_venue_details/{id}) all return the gismo "exception" doc shape. The
    venue data is embedded in match_info's own `data.stadium` object;
    `match.stadiumid` is just that object's `_id` pointer (verified equal live:
    2322==2322 for Kalmar's "Guldfageln Arena", 72069==72069 for Rapid
    Bucuresti's "Stadionul Rapid-Giulesti"). No new gismo call is made — this
    reuses the match_info response already fetched as call #2 of
    _fetch_fixture_detail (stats_team_info/{uid} carries the same object, but
    reading it there would cost a redundant extra request).

    Live-verified shape (2026-07-21, real CLUB fixtures — Allsvenskan/Superliga):
    stadium = {name, city, country, capacity, googlecoords, pitchsize, ...}.
    Gotchas (verified, not assumed):
    - `capacity` is a STRING ("12500"), not an int — coerced to int, dropped if
      non-numeric or <= 0.
    - the whole `stadium` object is absent (None) for neutral-ground / venue-
      unknown fixtures (a club friendly returned stadium=None) — returns None.
    - `name`/`city`/`country` can be empty strings; treated as missing (omitted,
      never fabricated — same "omit rather than null" convention as
      _parse_disciplinary/_parse_standings).
    """
    if not mi_data:
        return None
    st = mi_data.get("stadium")
    if not isinstance(st, dict):
        return None
    out: dict = {}
    for key in ("name", "city", "country"):
        v = st.get(key)
        if isinstance(v, str) and v.strip():
            out[key] = v.strip()
    cap = st.get("capacity")
    if isinstance(cap, bool):  # bool is an int subclass — never a capacity
        cap = None
    if isinstance(cap, (int, float)) and cap > 0:
        out["capacity"] = int(cap)
    elif isinstance(cap, str) and cap.strip().isdigit() and int(cap) > 0:
        out["capacity"] = int(cap.strip())
    # WS6 D8: coordinates + pitch dimensions (previously downloaded and ignored).
    coords = _coords_from_googlecoords(st.get("googlecoords"))
    if coords is not None:
        out["googlecoords"] = {"lat": coords[0], "lon": coords[1]}
    ps = st.get("pitchsize")
    if isinstance(ps, dict):
        x, y = ps.get("x"), ps.get("y")
        if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (x, y)):
            out["pitchsize"] = {"x": int(x), "y": int(y)}
    return out or None


def _coords_from_googlecoords(value) -> Optional[tuple[float, float]]:
    """Parse a gismo `googlecoords` string ("56.691230,16.314930") to (lat, lon).

    Live-verified 2026-10-16 (match_info/74172968 stadium: "47.475278,19.096111",
    pitchsize {"x":105,"y":68}). Returns None on any malformed / out-of-range value
    — never fabricates a coordinate.
    """
    if not isinstance(value, str):
        return None
    parts = value.split(",")
    if len(parts) != 2:
        return None
    try:
        lat, lon = float(parts[0].strip()), float(parts[1].strip())
    except ValueError:
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None
    return (lat, lon)


def _haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Great-circle distance between two (lat, lon) points, kilometres."""
    import math as _math

    lat1, lon1 = _math.radians(a[0]), _math.radians(a[1])
    lat2, lon2 = _math.radians(b[0]), _math.radians(b[1])
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = _math.sin(dlat / 2) ** 2 + _math.cos(lat1) * _math.cos(lat2) * _math.sin(dlon / 2) ** 2
    return 2 * 6371.0088 * _math.asin(min(1.0, _math.sqrt(h)))


# WS6 D8: the adverse-precipitation threshold, mirroring
# tools/fetch_weather.py's ADVERSE_PRECIP_MM — kept as a local constant so the
# conditions parser never has to import fetch_weather.
_ADVERSE_PRECIP_MM = 5.0

# WS6 D8: stadium elevation, from Open-Meteo's elevation API (free, no key).
# Cached forever per rounded coordinate in .tmp/cache/elevation.json, because a
# stadium's altitude never changes — so the cost is one call per NEW venue, not
# one per fixture. Fail-open: any fetch/parse failure omits the altitude for that
# fixture (never fabricates a value) and is NOT persisted, so a transient outage
# cannot poison the cache for good.
_ELEVATION_PATH = ROOT / ".tmp" / "cache" / "elevation.json"
_ELEVATION_URL = "https://api.open-meteo.com/v1/elevation"
_ELEVATION_CACHE: Optional[dict] = None
_ELEVATION_LOCK = threading.Lock()


def _elevation_key(coords: tuple[float, float]) -> str:
    """Cache key for a coordinate pair, 3 dp (~110 m) — plenty for a stadium."""
    return f"{coords[0]:.3f},{coords[1]:.3f}"


def _load_elevation_cache() -> dict:
    global _ELEVATION_CACHE
    if _ELEVATION_CACHE is None:
        try:
            data = json.loads(_ELEVATION_PATH.read_text(encoding="utf-8"))
            _ELEVATION_CACHE = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            _ELEVATION_CACHE = {}
    return _ELEVATION_CACHE


def _save_elevation_cache(cache: dict) -> None:
    try:
        _ELEVATION_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = _ELEVATION_PATH.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, _ELEVATION_PATH)
    except OSError:
        pass  # cache is an optimisation, never fatal


# Per-run circuit breaker: after this many CONSECUTIVE failures the elevation API
# is treated as down for the rest of the run (no more 4 s waits per fixture), and
# coordinates that already failed are not retried within the run.
_ELEVATION_MAX_CONSEC_FAILS = 3
_ELEVATION_FAILED: set = set()
_ELEVATION_STATE = {"consec_fails": 0}
_ELEVATION_TIMEOUT = 4


def _elevation_m(coords: Optional[tuple[float, float]]) -> Optional[float]:
    """Metres above sea level for a (lat, lon), cached per coordinate (WS6 D8).

    One Open-Meteo call per unseen coordinate; the response is
    `{"elevation": [<m>]}`. Returns None when coords are absent, the API fails,
    or it reports no data — the caller then omits the key. The HTTP call runs
    OUTSIDE `_ELEVATION_LOCK` (the lock only guards the cache read and write), so
    a slow API never serialises the enrichment pool; a failed coordinate is
    remembered for the run, and after `_ELEVATION_MAX_CONSEC_FAILS` consecutive
    failures the lookup stops calling the API at all.
    """
    if coords is None:
        return None
    key = _elevation_key(coords)
    with _ELEVATION_LOCK:
        cache = _load_elevation_cache()
        if key in cache:
            val = cache[key]
            return float(val) if isinstance(val, (int, float)) and not isinstance(val, bool) else None
        if key in _ELEVATION_FAILED or _ELEVATION_STATE["consec_fails"] >= _ELEVATION_MAX_CONSEC_FAILS:
            return None
    url = f"{_ELEVATION_URL}?latitude={coords[0]:.4f}&longitude={coords[1]:.4f}"
    metres: Optional[float] = None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "oracle-agent/1.0"})
        with urllib.request.urlopen(req, timeout=_ELEVATION_TIMEOUT) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        vals = payload.get("elevation") or []
        if vals and isinstance(vals[0], (int, float)) and not isinstance(vals[0], bool):
            metres = round(float(vals[0]), 1)
    except Exception:  # noqa: BLE001 — never fatal to acquisition
        metres = None
    with _ELEVATION_LOCK:
        if metres is None:
            _ELEVATION_FAILED.add(key)
            _ELEVATION_STATE["consec_fails"] += 1
            return None
        _ELEVATION_STATE["consec_fails"] = 0
        cache = _load_elevation_cache()
        cache[key] = metres
        _save_elevation_cache(cache)
    return metres


# L2: match-day forecast at the REAL stadium (gismo `googlecoords`), from
# Open-Meteo's keyless forecast API. It feeds ONLY `_parse_conditions(forecast=)`
# -> `stats.conditions.{wind_kmh,precip_mm,temp_c,weather_code}`, i.e. the
# votes-only Context / bad-weather Under signal. It is deliberately NOT the
# legacy ORACLE_FETCH_WEATHER table (TEAM_CITY keyed, default off, and when on it
# also feeds the TypeScript lambda penalty via fetched.weather): that path and
# `_load_weather_table` are untouched, and the legacy table wins when it has a block.
# Live-verified 2026-10-17: hourly=temperature_2m,wind_speed_10m,precipitation,
# weather_code with start_hour/end_hour (ISO, no seconds) and timezone=UTC returns
# km/h, mm and WMO codes; an out-of-range hour is HTTP 400 {"error":true,"reason":...}.
# Flag: ORACLE_FETCH_FORECAST (default on; off/0/false/no skips every call).
# Cache: .tmp/cache/forecast.json keyed (lat 2dp, lon 2dp, kickoff hour) with a
# 6 h freshness TTL (a forecast ages, unlike an elevation); same breaker/lock rules
# as `_elevation_m`: the HTTP call is made OUTSIDE `_FORECAST_LOCK`.
_FORECAST_PATH = ROOT / ".tmp" / "cache" / "forecast.json"
_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
_FORECAST_HOURLY = "temperature_2m,wind_speed_10m,precipitation,weather_code"
_FORECAST_CACHE: Optional[dict] = None
_FORECAST_LOCK = __import__("threading").Lock()
_FORECAST_MAX_CONSEC_FAILS = 3
_FORECAST_FAILED: set = set()
_FORECAST_STATE = {"consec_fails": 0}
_FORECAST_TIMEOUT = 6
_FORECAST_PACE = 0.1  # seconds after each real network call
_FORECAST_TTL_SEC = 6 * 3600
_FORECAST_HORIZON_DAYS = 15  # Open-Meteo forecasts reach 16 days; stay inside


def _forecast_enabled() -> bool:
    return os.environ.get("ORACLE_FETCH_FORECAST", "on").strip().lower() not in ("off", "0", "false", "no")


def _forecast_kickoff_hour(kickoff_utc) -> Optional[datetime]:
    """Kickoff floored to the UTC hour, or None when unparseable."""
    if not isinstance(kickoff_utc, str) or not kickoff_utc.strip():
        return None
    try:
        dt = datetime.fromisoformat(kickoff_utc.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    return dt.replace(minute=0, second=0, microsecond=0)


def _forecast_url(coords: tuple[float, float], hour: datetime) -> str:
    """Exact query: kickoff hour through kickoff+2 h, UTC (no DST shift)."""
    fmt = "%Y-%m-%dT%H:%M"
    return (
        f"{_FORECAST_URL}?latitude={coords[0]:.4f}&longitude={coords[1]:.4f}"
        f"&hourly={_FORECAST_HOURLY}"
        f"&start_hour={hour.strftime(fmt)}&end_hour={(hour + timedelta(hours=2)).strftime(fmt)}"
        f"&timezone=UTC"
    )


def _parse_forecast(payload, hour: datetime) -> Optional[dict]:
    """Collapse an Open-Meteo hourly payload to the kickoff window.

    windKph = max wind (km/h) over kickoff..+2 h, precipMm = sum (mm),
    tempC = value AT the kickoff hour, weatherCode = highest WMO code in the
    window. None when the kickoff hour is absent or neither wind nor precip is
    available. Never fabricates a missing value (the key is omitted)."""
    if not isinstance(payload, dict):
        return None
    hourly = payload.get("hourly")
    if not isinstance(hourly, dict) or not isinstance(hourly.get("time"), list):
        return None
    times = hourly["time"]
    fmt = "%Y-%m-%dT%H:%M"
    kick = hour.strftime(fmt)
    if kick not in times:
        return None
    window = {(hour + timedelta(hours=i)).strftime(fmt) for i in range(3)}

    def _col(name: str) -> list:
        col = hourly.get(name)
        return col if isinstance(col, list) else []

    def _vals(name: str) -> list:
        col = _col(name)
        return [
            col[i] for i, t in enumerate(times)
            if t in window and i < len(col)
            and isinstance(col[i], (int, float)) and not isinstance(col[i], bool)
        ]

    winds, precips, codes = _vals("wind_speed_10m"), _vals("precipitation"), _vals("weather_code")
    if not winds and not precips:
        return None
    out: dict = {"source": "open-meteo", "forHour": kick}
    if winds:
        out["windKph"] = round(float(max(winds)), 1)
    if precips:
        out["precipMm"] = round(float(sum(precips)), 2)
    temps = _col("temperature_2m")
    ki = times.index(kick)
    if ki < len(temps) and isinstance(temps[ki], (int, float)) and not isinstance(temps[ki], bool):
        out["tempC"] = round(float(temps[ki]), 1)
    if codes:
        out["weatherCode"] = int(max(codes))
    return out


def _load_forecast_cache() -> dict:
    global _FORECAST_CACHE
    if _FORECAST_CACHE is None:
        try:
            data = json.loads(_FORECAST_PATH.read_text(encoding="utf-8"))
            _FORECAST_CACHE = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            _FORECAST_CACHE = {}
    return _FORECAST_CACHE


def _save_forecast_cache(cache: dict) -> None:
    # Drop entries older than a day: the TTL is 6 h, so they can never be a hit.
    cutoff = time.time() - 86400
    for k in [k for k, v in cache.items()
              if not isinstance(v, dict) or not isinstance(v.get("at"), (int, float)) or v["at"] < cutoff]:
        del cache[k]
    try:
        _FORECAST_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = _FORECAST_PATH.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, _FORECAST_PATH)
    except OSError:
        pass  # cache is an optimisation, never fatal


def _forecast_for_venue(coords: Optional[tuple[float, float]], kickoff_utc) -> Optional[dict]:
    """Kickoff-window forecast at a stadium's (lat, lon), or None on ANY failure.

    Returns {"windKph", "precipMm", "tempC", "weatherCode", "source": "open-meteo",
    "forHour": "<UTC ISO hour>"}. None when the flag is off, coordinates or
    kickoff are absent/unparseable, the kickoff is beyond the forecast horizon,
    the API fails, or the kickoff hour is missing. One failure memo per cache key
    per run; after `_FORECAST_MAX_CONSEC_FAILS` consecutive transport failures
    the API is treated as down for the run. An HTTP 400 (out-of-range hour) is
    a per-key answer, not an outage, so it never counts toward the breaker."""
    if coords is None or not _forecast_enabled():
        return None
    hour = _forecast_kickoff_hour(kickoff_utc)
    if hour is None:
        return None
    if hour > datetime.now(timezone.utc) + timedelta(days=_FORECAST_HORIZON_DAYS):
        return None
    key = f"{coords[0]:.2f},{coords[1]:.2f},{hour.strftime('%Y-%m-%dT%H')}"
    with _FORECAST_LOCK:
        hit = _load_forecast_cache().get(key)
        if (isinstance(hit, dict) and isinstance(hit.get("at"), (int, float))
                and time.time() - hit["at"] < _FORECAST_TTL_SEC and isinstance(hit.get("value"), dict)):
            return dict(hit["value"])
        if key in _FORECAST_FAILED or _FORECAST_STATE["consec_fails"] >= _FORECAST_MAX_CONSEC_FAILS:
            return None
    result: Optional[dict] = None
    transport_ok = False
    try:
        req = urllib.request.Request(_forecast_url(coords, hour), headers={"User-Agent": "oracle-agent/1.0"})
        with urllib.request.urlopen(req, timeout=_FORECAST_TIMEOUT) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        transport_ok = True
        result = _parse_forecast(payload, hour)
    except urllib.error.HTTPError as exc:
        transport_ok = exc.code == 400  # per-key rejection (e.g. out of range), not an outage
    except Exception:  # noqa: BLE001 — never fatal to acquisition
        result = None
    if _FORECAST_PACE:
        time.sleep(_FORECAST_PACE)
    with _FORECAST_LOCK:
        if transport_ok:
            _FORECAST_STATE["consec_fails"] = 0
        else:
            _FORECAST_STATE["consec_fails"] += 1
        if result is None:
            _FORECAST_FAILED.add(key)
            return None
        cache = _load_forecast_cache()
        cache[key] = {"at": time.time(), "value": result}
        _save_forecast_cache(cache)
    return dict(result)


# WMO weather_code -> the label vocabulary `source_families.conditions_under_vote`
# (and its verifier twin) already match on ("heavy rain" / "snow" / "storm").
_WMO_LABELS = {
    65: "heavy rain", 67: "heavy rain", 82: "heavy rain",
    71: "snow", 73: "snow", 75: "snow", 77: "snow", 85: "snow", 86: "snow",
    95: "storm", 96: "storm", 99: "storm",
}


def _parse_conditions(
    mi_data: dict,
    away_coords: Optional[tuple[float, float]] = None,
    venue_altitude_m: Optional[float] = None,
    away_altitude_m: Optional[float] = None,
    forecast: Optional[dict] = None,
) -> Optional[dict]:
    """Match-day conditions from match_info (WS6 D8) — previously downloaded and ignored.

    Live-verified shape 2026-10-16 (match_info/74172968): `data.referee` is a
    player-style object {name, _id, nationality}; the match object carries
    `_tid` (this fixture's tournament), `weather`/`pitchcondition` (raw int
    codes), `temperature`, `wind` (may be null); the venue's coordinates live on
    `data.stadium.googlecoords`. `travel_km` is the haversine distance from the
    away team's home stadium (passed in from stats_team_info/{away uid}) to this
    venue, emitted only when both coordinate pairs resolve.

    `altitude_m` (this venue) and `away_home_altitude_m` (the away team's own
    stadium) are the Open-Meteo elevations resolved by the caller via
    `_elevation_m` — the parser itself stays pure/offline so it can be unit
    tested without network. They are the pair the engine's altitude signal reads
    (high venue + low away home).

    `forecast` is the optional open-meteo match-day forecast block
    ({tempC, precipMm, windKph}) that the gated ORACLE_FETCH_WEATHER table
    already carries; when present it adds `wind_kmh`/`precip_mm`/`temp_c` plus a
    deterministic `weather_code` ("snow" when freezing with precipitation,
    "heavy rain" at/above fetch_weather's adverse-precipitation threshold) for
    the totals screens' bad-weather vote. Every field is omitted rather than
    nulled when absent.
    """
    if not mi_data:
        return None
    out: dict = {}
    ref = mi_data.get("referee")
    if isinstance(ref, dict):
        r: dict = {}
        if isinstance(ref.get("name"), str) and ref["name"].strip():
            r["name"] = ref["name"].strip()
        if isinstance(ref.get("_id"), (int, float)) and not isinstance(ref.get("_id"), bool):
            r["id"] = int(ref["_id"])
        if r:
            out["referee"] = r
    match = mi_data.get("match") or {}
    for key in ("weather", "pitchcondition", "temperature", "wind"):
        v = match.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[key] = v
    venue_coords = _coords_from_googlecoords((mi_data.get("stadium") or {}).get("googlecoords"))
    if venue_coords is not None and away_coords is not None:
        out["travel_km"] = round(_haversine_km(away_coords, venue_coords), 1)
    if isinstance(venue_altitude_m, (int, float)) and not isinstance(venue_altitude_m, bool):
        out["altitude_m"] = round(float(venue_altitude_m), 1)
    if isinstance(away_altitude_m, (int, float)) and not isinstance(away_altitude_m, bool):
        out["away_home_altitude_m"] = round(float(away_altitude_m), 1)
    if isinstance(forecast, dict):
        wind = forecast.get("windKph")
        if isinstance(wind, (int, float)) and not isinstance(wind, bool):
            out["wind_kmh"] = round(float(wind), 1)
        precip = forecast.get("precipMm")
        has_precip = isinstance(precip, (int, float)) and not isinstance(precip, bool)
        if has_precip:
            out["precip_mm"] = round(float(precip), 2)
        temp = forecast.get("tempC")
        has_temp = isinstance(temp, (int, float)) and not isinstance(temp, bool)
        if has_temp:
            out["temp_c"] = round(float(temp), 1)
        if has_precip and has_temp and float(temp) <= 0.0 and float(precip) > 0:
            out["weather_code"] = "snow"
        elif has_precip and float(precip) > _ADVERSE_PRECIP_MM:
            out["weather_code"] = "heavy rain"
        if "weather_code" not in out:
            # L2: the venue forecast carries the worst WMO code in the kickoff window.
            wmo = forecast.get("weatherCode")
            if isinstance(wmo, (int, float)) and not isinstance(wmo, bool) and int(wmo) in _WMO_LABELS:
                out["weather_code"] = _WMO_LABELS[int(wmo)]
    return out or None


def _safe(fn, *args, **kwargs):
    """Run one of the new WS6 parsers and return None if it raises, so a parser
    bug on one fixture can never null that fixture's odds / other stats blocks."""
    try:
        return fn(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001 - isolation is the point
        print(f"[enrich] WARN {getattr(fn, '__name__', 'parser')} failed: {type(exc).__name__}: {exc}",
              flush=True)
        return None


# ── [2026-11-24 fix plan PR 9] Extra gismo endpoints, budgeted ───────────────
# Eight no-auth gismo endpoints nobody fetched before. They run as ONE pass after
# the whole card is enriched, so season docs (one request per season, shared by
# every fixture of that league) go first and the per-match / per-team docs spend
# whatever is left. `ORACLE_GISMO_EXTRA_BUDGET` caps the requests (default 150;
# 0 switches the pass off). Every failure is fail-open: a block is just absent.
_GISMO_EXTRA_IDS: dict[str, dict] = {}
_GISMO_EXTRA_LOCK = threading.Lock()
GISMO_EXTRA_MAX_SEC = 120.0   # hard wall-clock cap of the pass (fix plan target: under +120 s)
GISMO_EXTRA_WORKERS = 4       # the scraper's usual HTTP concurrency

# (query family, stats key) in priority order: the two flagged model hooks first.
GISMO_EXTRA_SEASON = (
    ("stats_season_referees", "referees"),
    ("stats_formtable", "formtable"),
    ("stats_season_leaguesummary", "leagueSummary"),
    ("stats_season_topcards", "topCards"),
    ("stats_season_meta", "seasonMeta"),
)
GISMO_EXTRA_MATCH = (("match_insights", "matchInsights"), ("stats_match_get", "matchGet"))
GISMO_EXTRA_TEAM = (("stats_team_transfers", "teamTransfers"),)
# stats_formtable/{season}/2 is the FIRST-HALF table (tabletype 2); see _parse_formtable.
_GISMO_EXTRA_SUFFIX = {"stats_formtable": "/2"}


def _num(v) -> Optional[float]:
    """A finite number from an int / float / numeric string, else None (bools excluded)."""
    if isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and f not in (float("inf"), float("-inf")) else None


def _side_ids(ids: dict, side: str) -> set:
    return {x for x in (ids.get(f"{side}_id"), ids.get(f"{side}_uid")) if x}


def _parse_season_referees(ref_data: dict, referee_id: Optional[int]) -> Optional[dict]:
    """``stats_season_referees/{seasonid}`` (season-keyed; live 2026-11-24, UCL 140786: 422
    referees, 113 KB). ``referees`` is a dict keyed by referee ``_id`` (the same id as
    ``match_info.referee._id``) whose records are a ROSTER ONLY: ``{_id, name, fullname,
    birthdate, nationality, secondarynationality}``. There are NO card counts and NO games
    officiated in this feed (checked the full record set), so the block says who the
    referee is and whether he is on the season roster; a card factor needs another source
    (``referee_games`` / ``referee_cards_avg`` stay absent)."""
    refs = (ref_data or {}).get("referees")
    if not isinstance(refs, dict) or not refs or not referee_id:
        return None
    rec = refs.get(str(referee_id))
    if not isinstance(rec, dict):
        return {"referee_id": int(referee_id), "on_roster": False, "roster_size": len(refs)}
    out = {"referee_id": int(referee_id), "on_roster": True, "roster_size": len(refs)}
    if isinstance(rec.get("name"), str):
        out["referee_name"] = rec["name"]
    nat = rec.get("nationality")
    if isinstance(nat, dict) and isinstance(nat.get("name"), str):
        out["referee_country"] = nat["name"]
    return out


def _parse_formtable(ft_data: dict, ids: dict) -> Optional[dict]:
    """``stats_formtable/{seasonid}/2`` = the season's FIRST-HALF table (live 2026-11-24:
    path is ``/{season}/{tabletype}/{matchtype}``; tabletype 2 = "1st half", matchtype
    1 = all matches. The bare ``/{season}`` is the full-time table, which
    ``stats_season_tables`` already covers). ``teams[]`` rows carry ``team`` with BOTH
    ``_id`` and ``uid`` (matched on either) and ``{total, home, away}`` counts for played /
    win / draw / loss / goalsfor / goalsagainst / position. Returns each side's 1st-half
    record plus the league's 1st-half goals per match over every row."""
    rows = (ft_data or {}).get("teams")
    if not isinstance(rows, list) or not rows:
        return None
    gsum = played = 0.0
    for r in rows:
        g, p = _num(((r or {}).get("goalsfor") or {}).get("total")), _num(((r or {}).get("played") or {}).get("total"))
        if g is not None and p:
            gsum, played = gsum + g, played + p
    out: dict = {}
    if played > 0:
        out["league_fh_goals_pm"] = round(2.0 * gsum / played, 4)   # goals per MATCH (each match is played by two rows)
    for side in ("home", "away"):
        want = _side_ids(ids, side)
        row = next((r for r in rows if want & {((r or {}).get("team") or {}).get("_id"),
                                               ((r or {}).get("team") or {}).get("uid")}), None)
        if not row:
            continue
        t = lambda k: _num((row.get(k) or {}).get("total"))  # noqa: E731
        rec = {"fh_played": t("played"), "fh_won": t("win"), "fh_drawn": t("draw"), "fh_lost": t("loss"),
               "fh_gf": t("goalsfor"), "fh_ga": t("goalsagainst"), "fh_pos": t("position")}
        rec = {k: v for k, v in rec.items() if v is not None}
        if rec.get("fh_played"):
            out[side] = rec
    return out if ("home" in out or "away" in out) else None


def _parse_league_summary(ls_data: dict) -> Optional[dict]:
    """``stats_season_leaguesummary/{seasonid}`` (season-keyed, ~0.6 KB). Percentages are
    0-100 in the feed (``overunder`` keyed by line string, ``matches.home_wins`` ...);
    stored here as 0-1 rates. Cards are season TOTALS, divided by matches played."""
    d = ls_data or {}
    played = _num((d.get("matches") or {}).get("played"))
    if not played:
        return None
    goals, ou, cards = d.get("goals") or {}, d.get("overunder") or {}, d.get("cards") or {}
    pct = lambda v: None if _num(v) is None else round(_num(v) / 100.0, 4)  # noqa: E731
    out = {
        "matches": int(played),
        "goals_pm": _num(goals.get("pr_match")),
        "home_win_rate": pct((d.get("matches") or {}).get("home_wins")),
        "draw_rate": pct((d.get("matches") or {}).get("draws")),
        "over15_rate": pct(ou.get("1.5")), "over25_rate": pct(ou.get("2.5")), "over35_rate": pct(ou.get("3.5")),
        "btts_rate": _num((d.get("both_teams_to_score") or {}).get("pr_match")),
        "clean_sheet_rate": _num((d.get("clean_sheet") or {}).get("pr_match")),
    }
    y, r = _num((cards.get("yellow") or {}).get("total")), _num((cards.get("red") or {}).get("total"))
    if y is not None:
        out["yellow_pm"] = round(y / played, 4)
    if r is not None:
        out["red_pm"] = round(r / played, 4)
    return {k: v for k, v in out.items() if v is not None}


def _parse_top_cards(tc_data: dict, ids: dict) -> Optional[dict]:
    """``stats_season_topcards/{seasonid}`` (season-keyed, ~200 KB). ``players[]`` each carry
    ``teams`` keyed by the team **uid** (live-checked: Real Madrid uid 2829 present, its
    ``_id`` 6494 absent) with ``yellow_cards`` / ``red_cards`` / ``matches``. Per side: how
    many of the team's players are on the season card list and their total cards."""
    players = (tc_data or {}).get("players")
    if not isinstance(players, list) or not players:
        return None
    out: dict = {}
    for side in ("home", "away"):
        uid = ids.get(f"{side}_uid")
        if not uid:
            continue
        n = y = r = 0
        for p in players:
            t = ((p or {}).get("teams") or {}).get(str(uid))
            if isinstance(t, dict):
                n += 1
                y += int(_num(t.get("yellow_cards")) or 0)
                r += int(_num(t.get("red_cards")) or 0)
        if n:
            out[side] = {"carded_players": n, "yellow_total": y, "red_total": r}
    return out or None


def _parse_season_meta(meta_data: dict) -> Optional[dict]:
    """``stats_season_meta/{seasonid}`` (season-keyed, ~2.4 KB): season name/dates and the
    ``statscoverage`` flags (which stats Sportradar covers for this competition)."""
    d = meta_data or {}
    season = d.get("season") or {}
    cov = d.get("statscoverage") or {}
    out: dict = {}
    if isinstance(season.get("name"), str):
        out["season_name"] = season["name"]
    for k in ("start", "end"):
        u = _num((season.get(k) or {}).get("uts"))
        if u is not None:
            out[f"season_{k}_uts"] = int(u)
    if isinstance(cov, dict) and cov:
        out["coverage_true"] = sorted(k for k, v in cov.items() if v is True)
    out["cup"] = bool(d.get("cupids")) if "cupids" in d else None
    return {k: v for k, v in out.items() if v is not None} or None


def _parse_match_insights(ins_data: dict) -> Optional[list]:
    """``match_insights/{matchid}`` (match-keyed, ~10 KB): Sportradar's pre-match text
    insights. ``insights[]`` each ``{translationId, relevancy, message, markets}``; the
    message uses ``[h1]...[/h1]`` emphasis and ``{home_competitor}`` placeholders (kept)."""
    rows = (ins_data or {}).get("insights")
    if not isinstance(rows, list):
        return None
    out = []
    for i in rows:
        if not isinstance(i, dict) or not isinstance(i.get("message"), str):
            continue
        out.append({"insight": str(i.get("translationId") or ""),
                    "relevancy": round(_num(i.get("relevancy")) or 0.0, 3),
                    "text": re.sub(r"\[/?h1\]", "", i["message"]).strip()})
    out.sort(key=lambda x: -x["relevancy"])
    return out[:10] or None


def _parse_match_get(mg_data: dict) -> Optional[dict]:
    """``stats_match_get/{matchid}`` (match-keyed, ~6 KB): the full match document. Nearly
    everything duplicates ``match_info``; kept are the fields match_info does not give the
    scraper: neutral ground, round/week and the managers' names."""
    d = mg_data or {}
    if not d:
        return None
    out: dict = {}
    if isinstance(d.get("neutralground"), bool):
        out["neutralground"] = d["neutralground"]
    for k in ("round", "week"):
        v = _num(d.get(k))
        if v is not None:
            out[k] = int(v)
    mgr = d.get("manager") or {}
    for side in ("home", "away"):
        m = mgr.get(side) if isinstance(mgr, dict) else None
        if isinstance(m, dict) and isinstance(m.get("name"), str):
            out[f"manager_{side}"] = m["name"]
    return out or None


def _parse_team_transfers(tr_data: dict, ref_uts: Optional[float] = None, days: int = 120) -> Optional[dict]:
    """``stats_team_transfers/{uid}`` — **uid-keyed** (live 2026-11-24: Real Madrid uid 2829
    returns Real Madrid; its ``_id`` 6494 silently returns a DIFFERENT team, "VV Ter Leede",
    and Slovan's ``_id`` returns an exception). ``transfers = {"in": [...], "out": [...]}``,
    each row with ``start.uts``. Counts all rows and the ones that started within ``days``
    of ``ref_uts`` (now when not given)."""
    tr = (tr_data or {}).get("transfers")
    if not isinstance(tr, dict):
        return None
    ref = ref_uts if ref_uts is not None else time.time()
    out: dict = {}
    for k in ("in", "out"):
        rows = [r for r in tr.get(k) or [] if isinstance(r, dict)]
        recent = [r for r in rows if (_num((r.get("start") or {}).get("uts")) or 0) >= ref - days * 86400
                  and (_num((r.get("start") or {}).get("uts")) or 0) <= ref]
        out[f"{k}_total"] = len(rows)
        out[f"{k}_recent"] = len(recent)
    return out if (out["in_total"] or out["out_total"]) else None


def _gismo_extra_budget() -> int:
    """``ORACLE_GISMO_EXTRA_BUDGET`` (default 150): requests the extra pass may make.
    ``<= 0`` switches the pass off (unlike the specials budget, 0 is NOT unbounded:
    it is the rollback switch). A bad value falls back to the default."""
    try:
        raw = int(os.environ.get("ORACLE_GISMO_EXTRA_BUDGET", "150"))
    except ValueError:
        raw = 150
    return max(0, raw)


def _note_gismo_extra_ids(event_id, mid, season_id, home_uid, away_uid, home_id, away_id, mi_data) -> None:
    """Remember the ids the extra pass needs for this fixture (never raises)."""
    try:
        ref = (mi_data or {}).get("referee") if isinstance(mi_data, dict) else None
        ref_id = ref.get("_id") if isinstance(ref, dict) else None
        ids = {
            "mid": str(mid), "season": season_id,
            "home_uid": home_uid, "away_uid": away_uid, "home_id": home_id, "away_id": away_id,
            "referee_id": int(ref_id) if isinstance(ref_id, (int, float)) and not isinstance(ref_id, bool) else None,
        }
        with _GISMO_EXTRA_LOCK:
            _GISMO_EXTRA_IDS[str(event_id)] = ids
    except Exception:  # noqa: BLE001 - bookkeeping only
        pass


def _gismo_extra_plan(ids_list: list[dict]) -> list[str]:
    """Ordered, de-duplicated query list: every season doc first (by endpoint, the
    hooked ones first), then the per-match docs, then the per-team docs, each in
    the card's own order (soonest kickoff first)."""
    seasons = list(dict.fromkeys(i["season"] for i in ids_list if i.get("season")))
    out = [f"{fam}/{s}{_GISMO_EXTRA_SUFFIX.get(fam, '')}" for fam, _ in GISMO_EXTRA_SEASON for s in seasons]
    for i in ids_list:
        if str(i.get("mid") or "").isdigit():
            out += [f"{fam}/{i['mid']}" for fam, _ in GISMO_EXTRA_MATCH]
    for i in ids_list:
        for uid in (i.get("home_uid"), i.get("away_uid")):
            if uid:
                out += [f"{fam}/{uid}" for fam, _ in GISMO_EXTRA_TEAM]
    return list(dict.fromkeys(out))


def _gismo_extra_fetch(
    queries: list[str], budget: int, max_sec: float = GISMO_EXTRA_MAX_SEC,
    fetch: Optional[Callable[[str], Optional[dict]]] = None,
) -> tuple[dict, dict]:
    """Fetch the first ``budget`` queries (4 at a time, paced) inside ``max_sec``.

    Returns ``(docs, telemetry)``: ``docs`` maps query -> data dict (None on any
    failure); queries beyond the budget or left when the clock ran out are never
    fetched and never raise. telemetry: planned / requests / skipped / timed_out / ok /
    seconds."""
    from concurrent.futures import wait as _wait
    fetch = fetch or _gismo_doc
    t0 = time.perf_counter()
    planned = queries[: max(0, budget)]
    docs: dict = {}
    tel = {"planned": len(queries), "requests": 0, "skipped": len(queries) - len(planned),
           "timed_out": 0, "ok": 0, "seconds": 0.0}
    if not planned or max_sec <= 0:
        tel["skipped"] = len(queries)
        return docs, tel

    def _one(q: str):
        try:
            return fetch(q)
        except Exception:  # noqa: BLE001 - fail-open per request
            return None
        finally:
            time.sleep(_SB_PACE)

    pool = ThreadPoolExecutor(max_workers=GISMO_EXTRA_WORKERS)
    try:
        futs = {pool.submit(_one, q): q for q in planned}
        done, not_done = _wait(futs, timeout=max_sec)
        for f in done:
            try:
                docs[futs[f]] = f.result()
            except Exception:  # noqa: BLE001
                docs[futs[f]] = None
        started = sum(1 for f in not_done if f.running())
        tel["requests"] = len(done) + started
        tel["timed_out"] = len(not_done)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    tel["ok"] = sum(1 for v in docs.values() if v)
    tel["seconds"] = round(time.perf_counter() - t0, 1)
    return docs, tel


def _kickoff_uts(row: dict) -> Optional[float]:
    try:
        return datetime.fromisoformat(str(row.get("kickoff_utc")).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def _attach_gismo_extra(rows: list[dict], docs: dict, ids_by_event: dict) -> int:
    """Parse the fetched docs into each enriched row's ``stats`` (only non-empty
    blocks; rows with no stats are left alone). Returns the number of blocks set."""
    n = 0
    for row in rows:
        ids = ids_by_event.get(str((row or {}).get("eventId") or ""))
        stats = (row or {}).get("stats")
        if not ids or not isinstance(stats, dict):
            continue
        s, mid = ids.get("season"), ids.get("mid")
        doc = lambda fam, key: docs.get(f"{fam}/{key}") if key else None  # noqa: E731
        referees = _safe(_parse_season_referees, doc("stats_season_referees", s), ids.get("referee_id"))
        if referees:
            stats["referees"] = referees
            n += 1
        formtable = _safe(_parse_formtable, doc("stats_formtable", f"{s}/2" if s else None), ids)
        if formtable:
            stats["formtable"] = formtable
            n += 1
        league_summary = _safe(_parse_league_summary, doc("stats_season_leaguesummary", s))
        if league_summary:
            stats["leagueSummary"] = league_summary
            n += 1
        top_cards = _safe(_parse_top_cards, doc("stats_season_topcards", s), ids)
        if top_cards:
            stats["topCards"] = top_cards
            n += 1
        season_meta = _safe(_parse_season_meta, doc("stats_season_meta", s))
        if season_meta:
            stats["seasonMeta"] = season_meta
            n += 1
        match_insights = _safe(_parse_match_insights, doc("match_insights", mid))
        if match_insights:
            stats["matchInsights"] = match_insights
            n += 1
        match_get = _safe(_parse_match_get, doc("stats_match_get", mid))
        if match_get:
            stats["matchGet"] = match_get
            n += 1
        transfers: dict = {}
        for side in ("home", "away"):
            parsed = _safe(_parse_team_transfers, doc("stats_team_transfers", ids.get(f"{side}_uid")), _kickoff_uts(row))
            if parsed:
                transfers[side] = parsed
        if transfers:
            stats["teamTransfers"] = transfers
            n += 1
    return n


def _run_gismo_extra(rows: list[dict], max_sec: float = GISMO_EXTRA_MAX_SEC) -> Optional[dict]:
    """The whole budgeted extra pass over an enriched card; prints one telemetry line.
    Returns the telemetry dict, or None when the pass is off (budget 0)."""
    budget = _gismo_extra_budget()
    with _GISMO_EXTRA_LOCK:
        ids_by_event = dict(_GISMO_EXTRA_IDS)
    if budget <= 0:
        return None
    # Only rows that got stats, soonest kickoff first (the main pass's priority).
    live = sorted((r for r in rows if isinstance((r or {}).get("stats"), dict)),
                  key=lambda r: str(r.get("kickoff_utc") or "9999"))
    ids_list = [ids_by_event[k] for k in (str(r.get("eventId") or "") for r in live) if k in ids_by_event]
    queries = _gismo_extra_plan(ids_list)
    docs, tel = _gismo_extra_fetch(queries, budget, max_sec)
    tel["blocks"] = _attach_gismo_extra(rows, docs, ids_by_event)
    tel["budget"] = budget
    print(
        f"[gismo-extra] budget={budget} planned={tel['planned']} requests={tel['requests']} ok={tel['ok']} "
        f"skipped={tel['skipped']} timed_out={tel['timed_out']} blocks={tel['blocks']} seconds={tel['seconds']}",
        flush=True,
    )
    return tel


def _fetch_fixture_detail(
    event_id: str,
    kickoff_utc: Optional[str] = None,
    home: str = "",
    away: str = "",
    forecast: Optional[dict] = None,
) -> dict:
    """
    Fetch markets + stats for one fixture via anonymous plain HTTP.

    Returns a dict with keys: odds, stats, statscoverage.
    Any sub-call failure degrades that field to None — never raises.

    home/away are used ONLY for the optional, dormant Apify reliability fallback
    (tools/fetch_apify_stats.py) — a no-op unless APIFY_TOKEN is set. gismo stays
    the primary source; Apify only fills H2H/standings when gismo returned null.

    `forecast` is this fixture's match-day weather block from the gated
    ORACLE_FETCH_WEATHER table (None when the gate is off) — folded into
    stats.conditions so the engine's bad-weather totals vote can read it.
    """
    mid = event_id.rsplit(":", 1)[-1]
    # Validate mid is numeric-only before using it in Gismo URL paths to prevent path traversal
    if not mid.isdigit():
        return {"odds": None, "stats": None, "statscoverage": {}}
    import urllib.parse as _uparse
    eid_enc = _uparse.quote(event_id)

    # 1. Markets (factsCenter/event)
    import time as _time
    event_data = _sb_get(_SB_EVENT_URL.format(eid=eid_enc), timeout=25, attempts=3)
    _time.sleep(_SB_PACE)

    odds: Optional[dict] = None
    if event_data:
        markets_payload = event_data.get("data", event_data)
        odds = _parse_odds(markets_payload)
        odds["half"] = _parse_half_markets(markets_payload)
        odds["combo"] = _parse_combo_markets(markets_payload)
        odds["allMarkets"] = _parse_all_markets(markets_payload)

    # 2. match_info → team IDs, seasonId, statscoverage
    mi_data = _gismo_doc(f"match_info/{mid}")
    _time.sleep(_SB_PACE)

    home_id: Optional[int] = None
    away_id: Optional[int] = None
    # stats_season_overunder keys its `stats` dict by the team's "uniqueteam" id
    # (`team.uid`), NOT the "team" doctype `_id` that match_info/stats_season_tables/
    # stats_season_goals/stats_season_fixtures all key by — verified live 2026-06-20
    # (Czechia: _id=9509, uid=4714; both ids coexist on the same team object).
    home_uid: Optional[int] = None
    away_uid: Optional[int] = None
    season_id: Optional[int] = None
    statscoverage: dict = {}

    if mi_data:
        match = mi_data.get("match", {})
        teams = match.get("teams", {})
        # Validate IDs are numeric before using in Gismo URL paths (path-traversal guard)
        _raw_home = teams.get("home", {}).get("_id")
        _raw_away = teams.get("away", {}).get("_id")
        _raw_home_uid = teams.get("home", {}).get("uid")
        _raw_away_uid = teams.get("away", {}).get("uid")
        _raw_season = match.get("_seasonid")
        home_id = int(_raw_home) if str(_raw_home).isdigit() else None
        away_id = int(_raw_away) if str(_raw_away).isdigit() else None
        home_uid = int(_raw_home_uid) if str(_raw_home_uid).isdigit() else None
        away_uid = int(_raw_away_uid) if str(_raw_away_uid).isdigit() else None
        season_id = int(_raw_season) if str(_raw_season).isdigit() else None
        statscoverage = mi_data.get("statscoverage") or {}
        # [PR 9] ids for the budgeted extra-endpoint pass that runs after the whole card.
        _note_gismo_extra_ids(event_id, mid, season_id, home_uid, away_uid, home_id, away_id, mi_data)

    # 3. Form (stats_match_form)
    form_data = _gismo_doc(f"stats_match_form/{mid}")
    _time.sleep(_SB_PACE)
    form = _parse_form(form_data)

    # 4. Standings (stats_season_tables)
    standings_data = _gismo_doc(f"stats_season_tables/{season_id}") if season_id else None
    _time.sleep(_SB_PACE)
    standings = _parse_standings(standings_data, home_id, away_id)
    try:
        statscoverage = statscoverage or {}
        statscoverage["standings_status"] = standings_status(
            standings_data, season_id, standings)
    except Exception:
        pass

    # 5. Season goals (stats_season_goals), falling back to the league table's
    # goals for/against where the endpoint has no row for that side (D2).
    goals_data = _gismo_doc(f"stats_season_goals/{season_id}") if season_id else None
    _time.sleep(_SB_PACE)
    goals = merge_goals(
        _parse_goals(goals_data, home_id, away_id, home_uid, away_uid),
        standings,
        league_gpm=_season_goals_league_gpm(goals_data),
    )

    # 6. H2H (stats_team_versusrecent) — keyed by the team's "uniqueteam" id (`uid`),
    # NOT the "team" doctype `_id` (verified live 2026-06-25 against match 66457034,
    # Portugal vs Uzbekistan: _id=9531/311459 returns an empty doc, uid=4704/4723
    # returns the matches array). This is the same uid-vs-_id gismo trap that bites
    # stats_season_overunder. Passing _id here silently emptied H2H for every fixture
    # whose _id != uid (i.e. virtually all non-classic teams — classic clubs like
    # Liverpool happen to have _id==uid and masked the bug). Empty arrays remain
    # common for genuinely-unmet low-tier pairs; parse defensively either way.
    h2h_data = (
        _gismo_doc(f"stats_team_versusrecent/{home_uid}/{away_uid}")
        if (home_uid and away_uid)
        else None
    )
    if h2h_data:
        _time.sleep(_SB_PACE)
    h2h = _parse_h2h(h2h_data)

    # 6b. DORMANT Apify reliability fallback — only fires when gismo returned no H2H
    # AND APIFY_TOKEN is set (no token = no call, no cost). gismo stays primary.
    if not h2h and home and away:
        try:
            from fetch_apify_stats import fetch_apify_subtab
        except ImportError:  # repo root on sys.path instead of tools/
            try:
                from tools.fetch_apify_stats import fetch_apify_subtab
            except ImportError:
                fetch_apify_subtab = None  # type: ignore[assignment]
        if fetch_apify_subtab is not None:
            ap_h2h = fetch_apify_subtab(home, away, "h2h")
            if ap_h2h:
                h2h = ap_h2h

    # 7. Season over/under % (stats_season_overunder) — keyed by uid, not _id (see above)
    ou_data = _gismo_doc(f"stats_season_overunder/{season_id}") if season_id else None
    _time.sleep(_SB_PACE)
    overunder = _parse_overunder(ou_data, home_uid, away_uid)

    # 8. Rest days + fixture congestion (stats_season_fixtures), relative to this
    # fixture's own kickoff — reuses the season fixture list already fetched for
    # standings context, no extra season-id resolution needed.
    kickoff_uts: Optional[int] = None
    if kickoff_utc:
        try:
            kickoff_uts = int(
                datetime.fromisoformat(kickoff_utc.replace("Z", "+00:00")).timestamp()
            )
        except ValueError:
            kickoff_uts = None
    fixtures_data = _gismo_doc(f"stats_season_fixtures/{season_id}") if season_id else None
    current_tid: Optional[int] = None
    if mi_data:
        _raw_tid = (mi_data.get("match") or {}).get("_tid")
        current_tid = int(_raw_tid) if isinstance(_raw_tid, (int, float)) and not isinstance(_raw_tid, bool) else None
    # WS6 D7: team-level next matches across ALL competitions (the season doc only
    # holds this season's tournaments). One small call per side, uid-keyed.
    next_matches: dict[str, tuple] = {}
    if kickoff_uts:
        for _side, _uid in (("home", home_uid), ("away", away_uid)):
            if _uid:
                _time.sleep(_SB_PACE)
                _nx = _gismo_doc(f"stats_team_nextx/{_uid}/5")
                if isinstance(_nx, dict) and _nx.get("matches"):
                    next_matches[_side] = (_nx, _uid)
    congestion = _safe(
        _parse_rest_congestion, fixtures_data, home_id, away_id, kickoff_uts, current_tid,
        own_match_id=int(mid), next_matches=next_matches or None,
    )

    # 9. Pre-match facts (match_funfacts) — additive, best-effort "commentary" subtab.
    _time.sleep(_SB_PACE)
    funfacts_data = _gismo_doc(f"match_funfacts/{mid}")
    commentary = _parse_funfacts(funfacts_data)

    # 10. Possession-value proxy: season-aggregate shots/corners/possession
    # (stats_season_uniqueteamstats — [2026-09-09] uid-keyed, pass BOTH id
    # candidates so the parser can resolve either keying regime).
    _time.sleep(_SB_PACE)
    uts_data = _gismo_doc(f"stats_season_uniqueteamstats/{season_id}") if season_id else None
    possession_value = _parse_possession_value(
        uts_data, home_id, away_id, home_uid, away_uid
    )

    # 10b. [WS6 D4] League baselines — the inline `league.totals` block of the
    # season over/under doc (already fetched at step 7) is the primary source
    # (goals + over rates); the finished-fixture scan of stats_season_fixtures
    # (step 8) fills BTTS and any gaps, and the corner/card averages are
    # matches-weighted over every team in uniqueteamstats (step 10).
    league = _safe(_parse_league_baselines, ou_data, fixtures_data, uts_data, current_tid)

    # 11. Recent-form corners (last 5 matches per team), recency complement to #10.
    # [2026-09-09] _lastx_doc_for: uid-first fetch + ownership validation — the
    # old `_id` fetch silently returned ANOTHER SPORT's doc (cross-sport id
    # collision), zeroing the whole recentCorners/recentGoals family.
    _time.sleep(_SB_PACE)
    home_lastx = _lastx_doc_for(home_uid, home_id)
    _time.sleep(_SB_PACE)
    away_lastx = _lastx_doc_for(away_uid, away_id)
    recent_corners: dict[str, float] = {}
    h_corners = _parse_recent_form_corners(home_lastx, "home")
    a_corners = _parse_recent_form_corners(away_lastx, "away")
    if h_corners is not None:
        recent_corners["home"] = h_corners
    if a_corners is not None:
        recent_corners["away"] = a_corners

    # 11a. Corners AGAINST (opponents' corners in the same last-5 matches) — the
    # other half of the v3 §3.9 corners model; reuses the lastxextended docs.
    recent_corners_against: dict[str, float] = {}
    h_corners_ag = _parse_recent_form_corners(home_lastx, "home", conceded=True)
    a_corners_ag = _parse_recent_form_corners(away_lastx, "away", conceded=True)
    if h_corners_ag is not None:
        recent_corners_against["home"] = h_corners_ag
    if a_corners_ag is not None:
        recent_corners_against["away"] = a_corners_ag

    # 11b. Recent-form goals (last 5 scored/conceded per team) — reuses the SAME
    # lastxextended docs above (no extra fetch). The strongest recency signal for a
    # goals model; previously the per-match scoreline in lastxextended was fetched
    # but only corners were extracted, discarding the goals entirely.
    recent_goals: dict[str, dict] = {}
    h_rg = _parse_recent_form_goals(home_lastx)
    a_rg = _parse_recent_form_goals(away_lastx)
    if h_rg is not None:
        recent_goals["home"] = h_rg
    if a_rg is not None:
        recent_goals["away"] = a_rg

    # 11b1. [2026-10-18 WS9-A D11] Specials history: per-match specials
    # averages from match_details of each team's last 10 matches (disk-cached
    # forever; first run warms ~2,600 calls paced over two days, then ~1 new
    # call per team per day). Gated by env ORACLE_FETCH_SPECIALS (default on);
    # any failure degrades to no specialsRecent (never fatal).
    specials_recent: dict[str, dict] = {}
    if os.environ.get("ORACLE_FETCH_SPECIALS", "on").strip().lower() == "on":
        # _safe: additive, never fatal, and a failure prints a WARN line.
        h_sr = _safe(_build_specials_recent, home_lastx or {})
        a_sr = _safe(_build_specials_recent, away_lastx or {})
        if h_sr:
            specials_recent["home"] = h_sr
        if a_sr:
            specials_recent["away"] = a_sr

    # 11b2. [2026-08-30 W2] Per-match last-5 details (venue, gf, ga, HT scores,
    # date) — reuses the SAME lastxextended docs (no extra fetch). Feeds the
    # doc-exact DRI (clean-sheet rate last-5 home/away) and the recency-weighted
    # λ W=[0.40,0.25,0.15,0.12,0.08] in the engine.
    recent_matches: dict[str, list] = {}
    h_rm = _parse_recent_match_details(home_lastx)
    a_rm = _parse_recent_match_details(away_lastx)
    if h_rm:
        recent_matches["home"] = h_rm
    if a_rm:
        recent_matches["away"] = a_rm
    # 11b3. [2026-10-17 WS8] Matches 6-30 of the SAME lastx docs, kept as
    # per-match corner counts (previously thrown away) for the Recent10 group.
    recent_matches_long: dict[str, list] = {}
    h_rml = _parse_recent_match_details_long(home_lastx)
    a_rml = _parse_recent_match_details_long(away_lastx)
    if h_rml:
        recent_matches_long["home"] = h_rml
    if a_rml:
        recent_matches_long["away"] = a_rml
    # 11b4. [2026-11-04 no-selection audit] Matches 6-25 of the SAME lastx docs as
    # goal rows (venue, gf, ga, HT scores, date, fg) — the source carries 30 scored
    # matches per team but only the newest 5 were kept for goals, which left every
    # HFPTS team-form source at reliability 5/13. A separate, additive block: the
    # 5-row recentMatchDetails (and every consumer of it) is unchanged.
    recent_matches_goals_long: dict[str, list] = {}
    for _sd, _lx in (("home", home_lastx), ("away", away_lastx)):
        _rows = _parse_recent_match_details(_lx, n=20, skip=5)
        if _rows:
            recent_matches_goals_long[_sd] = _rows

    # 11c. Scoring & Conceding profile (stats_season_teamscoringconceding) — the
    # richest pre-match goals subtab: BTTS rate, failed-to-score rate, half-time
    # scoring, venue-split goal averages. Keyed by uid + seasonid + limit (verified
    # live 2026-06-25). home team's "home" venue split + away team's "away" split
    # are the relevant priors for this fixture's matchup.
    scoring_conceding: dict[str, dict] = {}
    season_halves: dict[str, dict] = {}
    if season_id and home_uid:
        _time.sleep(_SB_PACE)
        h_scyc = _gismo_doc(f"stats_season_teamscoringconceding/{season_id}/{home_uid}/10")
        parsed = _parse_scoring_conceding(h_scyc, "home")
        if parsed:
            scoring_conceding["home"] = parsed
        halves = _safe(_parse_season_halves, h_scyc)
        if halves:
            season_halves["home"] = halves
    if season_id and away_uid:
        _time.sleep(_SB_PACE)
        a_scyc = _gismo_doc(f"stats_season_teamscoringconceding/{season_id}/{away_uid}/10")
        parsed = _parse_scoring_conceding(a_scyc, "away")
        if parsed:
            scoring_conceding["away"] = parsed
        halves = _safe(_parse_season_halves, a_scyc)
        if halves:
            season_halves["away"] = halves

    # 12. Disciplinary (cards/fouls) — stats_season_teamdisciplinary/{seasonid}/{uid}.
    # Marginal goals signal (referee/foul proxy). uid-keyed like overunder/h2h.
    disciplinary: dict[str, dict] = {}
    if season_id and home_uid:
        _time.sleep(_SB_PACE)
        h_disc = _gismo_doc(f"stats_season_teamdisciplinary/{season_id}/{home_uid}")
        parsed = _parse_disciplinary(h_disc, "home")
        if parsed:
            disciplinary["home"] = parsed
    if season_id and away_uid:
        _time.sleep(_SB_PACE)
        a_disc = _gismo_doc(f"stats_season_teamdisciplinary/{season_id}/{away_uid}")
        parsed = _parse_disciplinary(a_disc, "away")
        if parsed:
            disciplinary["away"] = parsed

    # 13. Position history (momentum trend) — stats_season_teampositionhistory/{seasonid}/{uid}.
    position_history: dict[str, dict] = {}
    if season_id and home_uid:
        _time.sleep(_SB_PACE)
        h_ph = _gismo_doc(f"stats_season_teampositionhistory/{season_id}/{home_uid}")
        parsed = _safe(_parse_position_history, h_ph, home_uid)
        if parsed:
            position_history["home"] = parsed
    if season_id and away_uid:
        _time.sleep(_SB_PACE)
        a_ph = _gismo_doc(f"stats_season_teampositionhistory/{season_id}/{away_uid}")
        parsed = _safe(_parse_position_history, a_ph, away_uid)
        if parsed:
            position_history["away"] = parsed

    # 14. Top scorers (key-player concentration) — stats_season_topgoals/{seasonid}.
    # One doc covers the whole league; extract each team's lead scorer.
    top_goals: dict[str, dict] = {}
    if season_id:
        _time.sleep(_SB_PACE)
        tg_data = _gismo_doc(f"stats_season_topgoals/{season_id}")
        h_tg = _parse_top_goals(tg_data, home_id, home_uid)
        a_tg = _parse_top_goals(tg_data, away_id, away_uid)
        if h_tg:
            top_goals["home"] = h_tg
        if a_tg:
            top_goals["away"] = a_tg

    # 15. Squad averages (age/height/weight) — stats_team_squad/{uid}. uid-keyed
    # (verified live 2026-07-20: passing the team _id here silently returns an
    # empty players[] instead of an error — same trap class as overunder/h2h).
    squad_averages: dict[str, dict] = {}
    if home_uid:
        _time.sleep(_SB_PACE)
        h_squad = _gismo_doc(f"stats_team_squad/{home_uid}")
        parsed = _parse_squad_averages(h_squad)
        if parsed:
            squad_averages["home"] = parsed
    if away_uid:
        _time.sleep(_SB_PACE)
        a_squad = _gismo_doc(f"stats_team_squad/{away_uid}")
        parsed = _parse_squad_averages(a_squad)
        if parsed:
            squad_averages["away"] = parsed

    # 16. Venue/stadium (name/city/country/capacity) — embedded in match_info's
    # own `stadium` object (call #2 above), NOT a separate gismo query. No extra
    # request. Report-only descriptive context; see _parse_venue for the shape.
    venue = _parse_venue(mi_data)

    # 17. [B-0 2026-09-04] Match lineups + formations + substitutes + managers —
    # stats_match_lineup/{mid} (live-probed confirmed no-auth endpoint, match
    # 72478584). Players carry `position.matchpos` = formation slot code and a
    # `substitute` flag; substitutes[]/didnotplay[]/managers{} complete the
    # lineups/formations/substitutions/staff tables advertised in statscoverage.
    lineup: Optional[dict] = None
    if mi_data:
        _time.sleep(_SB_PACE)
        lu_data = _gismo_doc(f"stats_match_lineup/{mid}")
        lineup = _parse_lineup(lu_data)

    # 18. [B-0 2026-09-04] Top assists — stats_season_topassists/{seasonid}
    # (live-probed confirmed no-auth endpoint, season 142176). Mirror of
    # stats_season_topgoals (#15): lead assister per side.
    top_assists: dict[str, dict] = {}
    if season_id:
        _time.sleep(_SB_PACE)
        ta_data = _gismo_doc(f"stats_season_topassists/{season_id}")
        h_ta = _parse_top_assists(ta_data, home_id, home_uid)
        a_ta = _parse_top_assists(ta_data, away_id, away_uid)
        if h_ta:
            top_assists["home"] = h_ta
        if a_ta:
            top_assists["away"] = a_ta

    # 19. [B-0 2026-09-04] Team profiles — jerseys/stadium/manager/founded from
    # stats_team_info/{uid} (live-probed confirmed no-auth endpoint, Real
    # Sociedad uid 2824). Covers the jerseys + stadium + staff/managers tables.
    team_profiles: dict[str, dict] = {}
    # [WS6] Manager tenure for the Context `new_manager` signal. The engine and
    # verifier read it from `stats.teamInfo.<side>.manager_days`; the same value
    # also rides on `teamProfiles.<side>` next to the manager's name.
    team_info: dict[str, dict] = {}
    home_ti_doc = away_ti_doc = None
    if home_uid:
        _time.sleep(_SB_PACE)
        h_ti = _gismo_doc(f"stats_team_info/{home_uid}")
        home_ti_doc = h_ti
        parsed = _parse_team_profile(h_ti, kickoff_uts)
        if parsed:
            team_profiles["home"] = parsed
            if "manager_days" in parsed:
                team_info["home"] = {"manager_days": parsed["manager_days"]}
    if away_uid:
        _time.sleep(_SB_PACE)
        a_ti = _gismo_doc(f"stats_team_info/{away_uid}")
        away_ti_doc = a_ti
        parsed = _parse_team_profile(a_ti, kickoff_uts)
        if parsed:
            team_profiles["away"] = parsed
            if "manager_days" in parsed:
                team_info["away"] = {"manager_days": parsed["manager_days"]}

    # 20. [B-0 2026-09-04] Match-level complex stats — stats_match_stats/{mid}.
    # Only populated post-live (pre-match fixtures return nothing); best-effort.
    match_stats: Optional[dict] = None
    if mi_data:
        _time.sleep(_SB_PACE)
        ms_data = _gismo_doc(f"stats_match_stats/{mid}")
        match_stats = _parse_match_stats(ms_data)

    # 21. [B-0 2026-09-04] Goal-minute chart — behind the SIR token host in this
    # fixture's probe batch; `_probe_first_gismo` keeps a best-effort no-auth
    # candidate list live, degrading to None when nothing resolves.
    goal_minutes: Optional[dict] = None
    if season_id and home_uid:
        _time.sleep(_SB_PACE)
        gm_data = _probe_first_gismo([
            f"stats_match_goalminutes/{mid}",
            f"stats_team_goalminutes/{season_id}/{home_uid}",
            f"stats_season_goalminutes/{season_id}",
        ])
        goal_minutes = _parse_goal_minutes(gm_data)

    # 22. [B-0 2026-09-04] Injury list — same token-host status as goal minutes.
    injurylist: Optional[dict] = None
    if home_uid:
        _time.sleep(_SB_PACE)
        inj_data = _probe_first_gismo([
            f"stats_team_injurylist/{home_uid}",
            f"stats_team_injuries/{home_uid}",
            f"stats_season_injurylist/{season_id}" if season_id else "",
        ])
        injurylist = _parse_injuries(inj_data)
    if injurylist is not None and away_uid:
        _time.sleep(_SB_PACE)
        inj_data2 = _probe_first_gismo([
            f"stats_team_injurylist/{away_uid}",
            f"stats_team_injuries/{away_uid}",
        ])
        injurylist["away"] = _parse_injuries(inj_data2)

    # 23. [WS6 D6] Availability — league injury list (cached per season), the
    # usual XI + formation (stats_team_averagesquad/{uid}), and the confirmed XI
    # (match_squads/{mid}). Merged into stats.availability; keyPlayerPresent is
    # the event-level flag the Context family reads.
    season_injuries: Optional[dict] = None
    if season_id:
        _time.sleep(_SB_PACE)
        season_injuries = _gismo_doc(f"stats_season_injuries/{season_id}")
    avg_squads: dict[str, dict] = {}
    for side, uid in (("home", home_uid), ("away", away_uid)):
        if uid:
            _time.sleep(_SB_PACE)
            parsed = _safe(_parse_average_squad, _gismo_doc(f"stats_team_averagesquad/{uid}"))
            if parsed:
                avg_squads[side] = parsed
    squads_doc: Optional[dict] = None
    if mi_data:
        _time.sleep(_SB_PACE)
        squads_doc = _safe(_parse_match_squads, _gismo_doc(f"match_squads/{mid}"))
    availability = _safe(
        _parse_availability,
        season_injuries, squads_doc, avg_squads, top_goals, home_uid, away_uid, kickoff_uts,
    )

    # 23b. [WS6 D8] Match conditions — referee + weather codes, pitch condition,
    # temperature, wind from match_info, plus travel distance from the venue to
    # the away team's own home stadium (both googlecoords from gismo stadium
    # objects) and the two stadium elevations (Open-Meteo, cached per venue).
    # The optional match-day forecast (legacy ORACLE_FETCH_WEATHER table, else L2's
    # Open-Meteo venue forecast under ORACLE_FETCH_FORECAST) adds wind_kmh
    # and the derived weather_code for the totals screens' bad-weather vote.
    away_coords = _coords_from_googlecoords(
        ((away_ti_doc or {}).get("stadium") or {}).get("googlecoords")
    )
    venue_coords = _coords_from_googlecoords(
        ((mi_data or {}).get("stadium") or {}).get("googlecoords")
    )
    # L2: when the legacy table gave nothing, ask Open-Meteo at the real stadium
    # (ORACLE_FETCH_FORECAST, default on). Feeds only stats.conditions, never the
    # TS-side fetched.weather lambda penalty.
    if forecast is None:
        forecast = _safe(_forecast_for_venue, venue_coords, kickoff_utc)
    conditions = _safe(
        _parse_conditions,
        mi_data,
        away_coords,
        venue_altitude_m=_elevation_m(venue_coords),
        away_altitude_m=_elevation_m(away_coords),
        forecast=forecast,
    )

    # [2026-09-09 granular-fetch telemetry] Stamp WHICH granular families
    # resolved for THIS fixture into statscoverage — the report/data-health can
    # then show honest per-fixture coverage instead of silent absence (the
    # 2026-09-08 lake had corners/goals/pv at 0/202 with no trace of why).
    # Additive + fail-open: consumers treat statscoverage as a loose dict.
    granular_flags = {
        "possessionValue": bool(possession_value),
        "recentCorners": bool(recent_corners),
        "recentCornersAgainst": bool(recent_corners_against),
        "recentGoals": bool(recent_goals),
        "recentMatchDetails": bool(recent_matches),
        "specialsRecent": bool(specials_recent),
        "scoringConceding": bool(scoring_conceding),
        "topGoals": bool(top_goals),
        "goalMinutes": bool(goal_minutes),
        "injuries": bool(injurylist),
        "league": bool(league),
        "availability": bool(availability),
        "conditions": bool(conditions),
        "seasonHalves": bool(season_halves),
        "teamInfo": bool(team_info),
    }
    try:
        statscoverage = statscoverage or {}
        statscoverage["granular"] = granular_flags
        statscoverage["granularTs"] = int(time.time())
    except Exception:
        pass
    if not all(granular_flags.values()):
        missing = [k for k, v in granular_flags.items() if not v]
        print(f"[enrich-granular] {mid} missing: {','.join(missing)}", flush=True)

    stats: dict = {}
    if form:
        stats["form"] = form
    if standings:
        stats["standings"] = standings
    if goals:
        stats["goals"] = goals
    if h2h:
        stats["h2h"] = h2h
    if overunder:
        stats["overunder"] = overunder
    if congestion:
        stats["congestion"] = congestion
    if commentary:
        stats["commentary"] = commentary
    if possession_value:
        stats["possessionValue"] = possession_value
    if recent_corners:
        stats["recentCorners"] = recent_corners
    if recent_corners_against:
        stats["recentCornersAgainst"] = recent_corners_against
    if recent_goals:
        stats["recentGoals"] = recent_goals
    if recent_matches:
        stats["recentMatchDetails"] = recent_matches
    if recent_matches_long:
        stats["recentMatchDetails_long"] = recent_matches_long
    if recent_matches_goals_long:
        stats["recentMatchDetails_goals_long"] = recent_matches_goals_long
    if specials_recent:
        stats["specialsRecent"] = specials_recent
    if scoring_conceding:
        stats["scoringConceding"] = scoring_conceding
    if disciplinary:
        stats["disciplinary"] = disciplinary
    if position_history:
        stats["positionHistory"] = position_history
    if top_goals:
        stats["topGoals"] = top_goals
    if squad_averages:
        stats["squadAverages"] = squad_averages
    if venue:
        stats["venue"] = venue
    if lineup:
        stats["lineup"] = lineup
    if top_assists:
        stats["topAssists"] = top_assists
    if team_profiles:
        stats["teamProfiles"] = team_profiles
    if match_stats:
        stats["matchStats"] = match_stats
    if goal_minutes:
        stats["goalMinutes"] = goal_minutes
    if injurylist:
        stats["injuries"] = injurylist
    if season_halves:
        stats["seasonHalves"] = season_halves
    if team_info:
        stats["teamInfo"] = team_info
    if league:
        stats["league"] = league
    if availability:
        stats["availability"] = availability
    if conditions:
        stats["conditions"] = conditions

    return {
        "odds": odds,
        "stats": stats or None,
        "statscoverage": statscoverage or None,
    }


def enrich_sportybet_events(
    events: list[dict],
    max_workers: Optional[int] = None,
    date: Optional[str] = None,
    on_checkpoint: Optional[Callable[[list[dict]], None]] = None,
    budget_sec: Optional[int] = None,
) -> list[dict]:
    """
    Add per-fixture odds/stats to the sidecar event list (sidecar v2).

    Each fixture makes ~6 serial anonymous HTTP GETs (factsCenter + gismo), so
    this is network-bound, not CPU-bound — a natural swarm shard, one worker per
    fixture. max_workers defaults to swarm_dispatch.swarm_max_workers(len(events)):
    capped at 8 on local Windows (measured: 115 fixtures 187s → ~95s at 8-way,
    gentle enough on stats.fn.sportradar.com to avoid 429s) but one worker per
    fixture (effectively unbounded) on a VPS deployment, per owner instruction
    2026-06-23 to scale acquisition fan-out OS-bound locally / unbounded on VPS.
    Each event record gains: odds, stats, statscoverage keys.
    A fetch failure degrades that record's fields to None; the event is not dropped.

    [2026-10-03 A3] `on_checkpoint(finished_events)` replaces the default
    checkpoint (write_sportybet_sidecar(date, finished_subset), which REPLACES
    the live sidecar with just that list). enrich_missing_only passes one that
    merges into the full event list, so a top-up on a leftover subset can never
    shrink the file. `budget_sec` overrides ORACLE_ENRICH_BUDGET_SEC (the top-up pass
    runs under a shorter worker kill timer than the main scrape).
    """
    # DNS bootstrap (idempotent) — covers enrichment-only callers that bypass
    # run_acquisition (factsCenter odds + gismo stats are plain HTTP here).
    dns_bootstrap.ensure(["www.sportybet.com"])
    import time as _time

    try:
        from swarm_dispatch import swarm_max_workers
    except ImportError:  # repo root on sys.path instead of tools/
        from tools.swarm_dispatch import swarm_max_workers

    if not events:
        return events

    if max_workers is None:
        max_workers = swarm_max_workers(len(events))

    # [2026-09-19] reset the per-endpoint timing accumulators for this pass.
    timing_by_host, timing_hits = _sb_timing_reset()
    with _GISMO_EXTRA_LOCK:   # [PR 9] ids of THIS pass only
        _GISMO_EXTRA_IDS.clear()

    xg_table = _load_xg_table()
    availability_table = _load_availability_table()
    # PR-25: sequential + disk-cached, so this runs to completion BEFORE the
    # threaded pool below starts — see _load_weather_table's docstring for why.
    weather_table = _load_weather_table(events)
    # PR-25 item 2: referee assignment + cards-rate (EPL only, best-effort —
    # both tables degrade to empty when absent, same as the tables above).
    referee_assignments_table = _load_referee_assignments_table()
    referee_cards_by_key, referee_league_means = _load_referee_cards_table()
    injuries_table = _load_injuries_table()

    def _xg_block(ev: dict) -> dict:
        if not is_senior_men_fixture(ev):          # youth / reserve / women's: never the senior club's xG
            return {"home": None, "away": None}
        return {
            "home": _xg_for(xg_table, _fold_accents(ev.get("home", "")), venue="home"),
            "away": _xg_for(xg_table, _fold_accents(ev.get("away", "")), venue="away"),
        }

    def _availability_block(ev: dict) -> dict:
        if not is_senior_men_fixture(ev):          # youth / reserve / women's: never the senior club's squad index
            return {"home": None, "away": None}
        return {
            "home": _availability_for(availability_table, ev.get("home", "")),
            "away": _availability_for(availability_table, ev.get("away", "")),
        }

    def _weather_block(ev: dict) -> Optional[dict]:
        return _weather_for(weather_table, ev.get("home", ""), ev.get("kickoff_utc", ""))

    def _referee_block(ev: dict) -> Optional[dict]:
        return _referee_for(
            referee_assignments_table, referee_cards_by_key, referee_league_means,
            ev.get("home", ""), ev.get("away", ""), ev.get("league", ""), ev.get("leagueId", ""),
        )

    def _injuries_block(ev: dict) -> Optional[dict]:
        return _injuries_for(injuries_table, ev.get("home", ""), ev.get("away", ""))

    def _worker(ev: dict) -> dict:
        eid = ev.get("eventId", "")
        xg = _xg_block(ev)
        availability = _availability_block(ev)
        weather = _weather_block(ev)
        referee = _referee_block(ev)
        live_injuries = _injuries_block(ev)
        if not eid:
            return {
                **ev, "odds": None, "stats": None, "statscoverage": None,
                "xg": xg, "availability": availability, "weather": weather,
                "referee": referee, "liveInjuries": live_injuries,
            }
        try:
            detail = _fetch_fixture_detail(
                eid, ev.get("kickoff_utc"), ev.get("home", ""), ev.get("away", ""),
                forecast=weather,
            )
            # WS6 D6: fold the gismo availability into the event-level block the
            # engine reads (the external table stays the fallback).
            availability = _merge_event_availability(
                availability, ((detail.get("stats") or {}).get("availability"))
            )
            return {
                **ev, **detail, "xg": xg, "availability": availability,
                "weather": weather, "referee": referee, "liveInjuries": live_injuries,
            }
        except Exception:
            return {
                **ev, "odds": None, "stats": None, "statscoverage": None,
                "xg": xg, "availability": availability, "weather": weather,
                "referee": referee, "liveInjuries": live_injuries,
            }

    enriched: list[dict] = [{}] * len(events)
    # [2026-08-30 stall-proof] Wall-clock budget + progress watchdog. A single
    # stalled socket (SSL egress) can otherwise hang the enrichment for hours
    # (observed live: 289 fixtures stalled at 100/289). ENRICH_BUDGET_SEC bounds
    # the whole pass — any fixture not finished inside the budget ships UN-
    # enriched (stats/odds None) rather than blocking the daily. The watchdog
    # also force-unblocks a stall where NO future completed for > WATCHDOG_SILENCE.
    import time as _wall
    from concurrent.futures import as_completed as _as_completed

    _enrich_start = _wall.time()
    # [2026-09-19] Tunable wall-clock cap. The default is unchanged (30 min,
    # healthy pass ~10-15 min at 8-way), but a complete card is ~3x the old
    # truncated one (330-485 events vs the ~108 the old pagination yielded), so
    # the hard-coded cap could silently stop the pass and ship fixtures with
    # odds/stats None — the other half of the "no granular data, no markets"
    # symptom. ORACLE_ENRICH_BUDGET_SEC raises it for a fat day.
    # [2026-10-03] Default 1800 → 1200. The worker kills acquire_daily.py at
    # ACQUIRE_PY_TIMEOUT_MS (apps/worker/src/dailyAcquisition.ts), and listing +
    # lake write need headroom AFTER this budget — a 30-min budget under a 25-min
    # kill meant the graceful stop could never fire (observed: "timed out after
    # 1500000ms", acquired:0, no lake write). Keep this < that kill.
    try:
        _raw_budget = int(os.environ.get("ORACLE_ENRICH_BUDGET_SEC", "1200"))
    except ValueError:
        _raw_budget = 1200
    # [2026-10-19 PR E] `0` means UNBOUNDED, the same convention as
    # `budget_sec=0`; the old `max(60, ...)` silently turned it into a 60-second
    # pass (observed: 1 of 964 fixtures enriched, then the daily aborted).
    ENRICH_BUDGET_SEC = float("inf") if _raw_budget <= 0 else max(60, _raw_budget)
    if budget_sec is not None:
        # [2026-10-12] budget_sec <= 0 = unbounded (the --enrich-missing
        # default): the pass runs to completion and only WATCHDOG_SILENCE
        # can stop it early. float("inf") keeps the wall-clock check below
        # total without a special case.
        ENRICH_BUDGET_SEC = float("inf") if budget_sec <= 0 else max(60, budget_sec)
    WATCHDOG_SILENCE = 180  # force-stop if no fixture finished in 3 min
    _last_progress_at = _wall.time()
    # [2026-10-03] Explicit pool instead of `with`: leaving a `with` block calls
    # shutdown(wait=True), which ran EVERY queued fixture after the budget
    # "stopped" the pass — the break only stopped reading results. The finally
    # below cancels queued work and returns without waiting on stragglers.
    from concurrent.futures import FIRST_COMPLETED as _FIRST_COMPLETED, wait as _wait_futures

    def _enrich_checkpoint(done: int) -> None:
        # [2026-08-30] Incremental sidecar write every 50 fixtures — a stall
        # can never destroy today's data; the analysis runs on whatever was
        # enriched before the budget/watchdog stops the pass.
        # [2026-09-04 guard] Only clobber the LIVE sidecar when enriching
        # TODAY's card. A past-date re-enrich (B-0 backfill of top39_final)
        # writes checkpoints with ITS OWN date — overwriting
        # sportybet_today.json with another day's events silently breaks
        # loadSportyBetIndex's date match for the real today (observed live:
        # a 2026-09-03 re-enrich left date=2026-09-03/100 events in the
        # sidecar on the 4th). Past-date runs skip the checkpoint write.
        if done % 50 == 0:
            print(f"[enrich] {done}/{len(events)} fixtures enriched", flush=True)
            if on_checkpoint is not None:
                on_checkpoint([e for e in enriched if e.get("eventId")])
            elif (date or _wat_today()) == _wat_today():
                write_sportybet_sidecar(date or _wat_today(), [e for e in enriched if e.get("eventId")])
            else:
                print(
                    f"[enrich] skipping incremental sidecar write (past-date re-enrich: {date})",
                    flush=True,
                )

    pool = ThreadPoolExecutor(max_workers=max_workers)
    try:
        # [2026-09-19] Deterministic submission order: soonest kickoff first
        # (richest marketCount breaks ties). as_completed still returns in
        # completion order, but the ORDER WORK IS SUBMITTED IN decides which
        # fixtures are already done when the budget fires — so a budget stop now
        # degrades the tail by value (latest kickoffs, thinnest markets) instead
        # of an arbitrary slice. Previously the order was whatever the crawler
        # emitted, i.e. effectively random w.r.t. usefulness.
        # NOTE: submission order only — `futures` still maps future → the event's
        # ORIGINAL index, so the `enriched[idx]` pairing below stays correct
        # (reordering events themselves would mispair teams across fixtures).
        def _prio(i: int) -> tuple[str, int]:
            ev = events[i]
            try:
                mc = -int(ev.get("marketCount") or 0)
            except (TypeError, ValueError):
                mc = 0
            return (str(ev.get("kickoff_utc") or "9999"), mc)

        ordered_idx = sorted(range(len(events)), key=_prio)
        futures = {pool.submit(_worker, events[i]): i for i in ordered_idx}
        done = 0
        pending = set(futures)
        while pending:
            # [2026-08-30] Budget + watchdog: stop pulling when the wall-clock
            # budget is spent OR no fixture finished for WATCHDOG_SILENCE
            # seconds. Anything uncompleted ships un-enriched.
            # [2026-10-03] wait(timeout=...) instead of as_completed, so the
            # check runs on a timer even when NO future completes (as_completed
            # only re-entered the loop on a completion).
            if _wall.time() - _enrich_start > ENRICH_BUDGET_SEC or (
                _wall.time() - _last_progress_at > WATCHDOG_SILENCE and done > 0
            ):
                print(
                    f"[enrich] stopping early ({_wall.time()-_enrich_start:.0f}s, {done}/{len(events)} done) "
                    f"— budget/watchdog fired; completing {len(events)-done} fixtures un-enriched",
                    flush=True,
                )
                # keep fixtures that finished since the last wait, then exit
                finished, pending = {f for f in pending if f.done()}, set()
            else:
                finished, pending = _wait_futures(pending, timeout=5, return_when=_FIRST_COMPLETED)
            for fut in finished:
                idx = futures[fut]
                try:
                    enriched[idx] = fut.result()
                except Exception:
                    enriched[idx] = {
                        **events[idx],
                        "odds": None, "stats": None, "statscoverage": None,
                        "xg": _xg_block(events[idx]),
                        "availability": _availability_block(events[idx]),
                        "weather": _weather_block(events[idx]),
                        "referee": _referee_block(events[idx]),
                        "liveInjuries": _injuries_block(events[idx]),
                    }
                done += 1
                _last_progress_at = _wall.time()
                _enrich_checkpoint(done)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    # Fill any un-enriched {} slots with the base event + None stats.
    for i, row in enumerate(enriched):
        if not row:
            enriched[i] = {
                **events[i],
                "odds": None, "stats": None, "statscoverage": None,
                "xg": _xg_block(events[i]),
                "availability": _availability_block(events[i]),
                "weather": _weather_block(events[i]),
                "referee": _referee_block(events[i]),
                "liveInjuries": _injuries_block(events[i]),
            }

    # [2026-11-24 PR 9] Budgeted extra gismo endpoints, after the whole card so the
    # season docs go first. Runs only inside what is left of the enrichment budget
    # (never past ENRICH_BUDGET_SEC, so the worker's acquire kill timer still holds).
    _extra_left = ENRICH_BUDGET_SEC - (_wall.time() - _enrich_start)
    if _gismo_extra_budget() > 0:
        if _extra_left >= 10:
            _safe(_run_gismo_extra, enriched, min(GISMO_EXTRA_MAX_SEC, _extra_left))
        else:
            print(f"[gismo-extra] skipped: {_extra_left:.0f}s of the enrichment budget left", flush=True)

    # [2026-10-02 overhaul D5] Fill every xG side the real-xG table missed from
    # the fitted proxy, now that stats.goals covers ~2.7x more fixtures than the
    # xG table does. Runs AFTER enrichment (it needs stats) and never overwrites
    # a real value. D9 stamps stats.entityMismatch on the same pass.
    for row in enriched:
        if row:
            apply_xg_proxy(row)
            stats = row.get("stats")
            if isinstance(stats, dict):
                profiles = stats.get("teamProfiles") or {}
                for side in ("home", "away"):
                    listed = row.get(side)
                    entity = profile_entity_name(profiles.get(side))
                    if entity_mismatch(listed, entity):
                        stats["entityMismatch"] = True
                        stats.setdefault("entityMismatchSides", []).append(side)

    # [2026-09-19] Honest enrich-coverage telemetry. A fixture can be listed
    # correctly and STILL ship with odds/stats None (budget/watchdog stop, or a
    # failed sub-call) — that is the second half of the "no granular data, no
    # markets → no adjudication possible" symptom, and it used to be invisible
    # because the final line only reported the count.
    enriched_n = sum(
        1 for row in enriched
        if row.get("odds") is not None or row.get("stats") is not None
    )
    if timing_by_host:
        hop = " ".join(
            f"{k}={v:.1f}s" for k, v in sorted(timing_by_host.items(), key=lambda kv: -kv[1])
        )
        print(
            f"[enrich-timing] {hop} "
            f"(hits={timing_hits.get('__total', 0)}, "
            f"failures={timing_hits.get('__fail', 0)}"
            + "".join(
                f" {k[5:]}={v}" for k, v in sorted(timing_hits.items()) if k.startswith("fail:")
            )
            + ")",
            flush=True,
        )
    print(
        f"[enrich] done — {len(enriched)} fixtures; {enriched_n} with odds/stats "
        f"({round(100.0 * enriched_n / len(enriched), 1) if enriched else 0.0}% enrich coverage)",
        flush=True,
    )
    return enriched


def _is_enriched(ev: dict) -> bool:
    return isinstance(ev, dict) and (ev.get("odds") is not None or ev.get("stats") is not None)


def enrich_missing_only(date: Optional[str] = None) -> dict:
    """[2026-10-03 A3] Top-up pass: enrich only the sidecar events the main pass
    left with odds AND stats None (522/683 shipped that way on 2026-10-03 when
    the budget fired), then merge them back by eventId into the FULL event list.

    Every checkpoint and the final write go through `_write_merged`, which always
    writes the complete list and preserves the file's `coverage` block (only
    enriched/enrichedPct are refreshed) - never the partial subset. Fail-open:
    returns a status dict, never raises on a missing/unreadable sidecar.
    """
    target = date or _wat_today()
    try:
        doc = json.loads(SPORTYBET_SIDECAR.read_text(encoding="utf-8"))
        full: list[dict] = list(doc.get("events") or [])
    except (OSError, ValueError):
        print("[enrich-missing] no readable sidecar - nothing to do", flush=True)
        return {"attempted": 0, "enriched": 0, "total": 0, "enrichedPct": None}
    if doc.get("date") != target:
        print(f"[enrich-missing] sidecar date {doc.get('date')} != {target} - skipping", flush=True)
        return {"attempted": 0, "enriched": 0, "total": len(full), "enrichedPct": None}
    base_coverage = dict(doc.get("coverage") or {})
    missing = [e for e in full if e.get("eventId") and not _is_enriched(e)]
    if not missing:
        return {"attempted": 0, "enriched": 0, "total": len(full), "enrichedPct": base_coverage.get("enrichedPct")}

    results: dict[str, dict] = {}

    # [2026-10-03 review F8] A concurrent full scrape (bot /scrape spawns its own
    # worker) may replace the sidecar mid-run; writing our stale snapshot over it
    # would destroy the fresh file. Baseline = scraped_at we loaded, refreshed
    # after each of OUR writes (every write stamps a new scraped_at).
    def _scraped_at() -> Optional[str]:
        try:
            return json.loads(SPORTYBET_SIDECAR.read_text(encoding="utf-8")).get("scraped_at")
        except (OSError, ValueError):
            return None

    baseline = {"at": doc.get("scraped_at")}
    replaced = {"flag": False}

    def _write_merged(finished: list[dict]) -> dict:
        for e in finished:
            results[e["eventId"]] = e
        merged = [results.get(e.get("eventId"), e) for e in full]
        n = sum(1 for e in merged if _is_enriched(e))
        cov = dict(base_coverage)
        cov["enriched"] = n
        cov["enrichedPct"] = round(100.0 * n / len(merged), 1) if merged else None
        if replaced["flag"] or _scraped_at() != baseline["at"]:
            if not replaced["flag"]:
                print("[enrich-topup] sidecar replaced mid-run - not overwriting", flush=True)
            replaced["flag"] = True
            return cov
        write_sportybet_sidecar(target, merged, coverage=cov)
        baseline["at"] = _scraped_at()
        return cov

    print(f"[enrich-missing] topping up {len(missing)}/{len(full)} un-enriched fixtures", flush=True)
    # [2026-10-12] No wall-clock budget by default (0 = unbounded): the top-up
    # runs to completion so fat days stop shipping partially-enriched sidecars
    # (2026-10-10/11 both stranded ~40% of fixtures). Backstops: the 3-min
    # silence watchdog inside enrich_sportybet_events plus the worker-side kill
    # (TOPUP_ENRICH_TIMEOUT_MS, pinned by timeoutLadder.test.ts).
    # ORACLE_TOPUP_BUDGET_SEC re-imposes a cap in seconds when set > 0.
    try:
        topup_budget = int(os.environ.get("ORACLE_TOPUP_BUDGET_SEC", "0"))
    except ValueError:
        topup_budget = 0
    out = enrich_sportybet_events(
        missing, date=target, on_checkpoint=_write_merged, budget_sec=topup_budget
    )
    cov = _write_merged([e for e in out if e.get("eventId")])
    gained = sum(1 for e in out if _is_enriched(e))
    print(f"[enrich-missing] done - {gained}/{len(missing)} newly enriched; coverage {cov['enrichedPct']}%", flush=True)
    return {"attempted": len(missing), "enriched": gained, "total": len(full), "enrichedPct": cov["enrichedPct"]}


# ── [2026-09-19] Listing pagination — pure, offline-testable core ────────────
# ROOT CAUSE of the "fixture is on SportyBet but Oracle never scraped it"
# class (36 fixtures missing 2026-09-19: Trabzonspor v Galatasaray, River Plate
# v Huracan, Luzern v Grasshopper, Young Boys v Servette, Sion v Zurich,
# Charleroi v Cercle Brugge, CFR Cluj v Botosani, Craiova v FCSB, Radnik
# Surdulica v Partizan, Odense v Midtjylland, Maccabi Netanya v Maccabi Tel
# Aviv, Chelsea U21 v Fulham U21, ES Setif v CS Constantine, TNS v Llandudno,
# KAS Eupen v RFC Liege, Gimnasia Mendoza v Riestra, Corum FK v Alanyaspor,
# Atletico Mineiro v Chapecoense …):
#
#   SportyBetScraper.fetch started its sweep at page 2 — it treated the SPA's
#   own intercepted pcUpcomingEvents response as page 1 of its sweep — and
#   compared a TOURNAMENT count (len(tournaments)) against `totalNum`, which
#   the API defines as the total EVENT count for the query (verified against
#   96 real captured payloads in .tmp/api_cache: pageSize=100 → 100 events
#   across ~47 tournaments per page; totalNum 330-485 for
#   todayGames=true&timeline=1.4). The SPA fires a DIFFERENT query than any of
#   the scraper's sweeps (captured live 2026-09-04:
#   todayGames=true&timeline=11.2 → totalNum=347; and timeline=0.4 in the
#   June spike capture), so page 1 of the 1.4 sweep was structurally
#   unreachable and the stop rule was meaningless. Net effect observed live:
#   108 events captured vs ~347 available, all inside a ~10h window from the
#   crawl minute, so every fixture outside that arbitrary slice silently
#   vanished from the sidecar — hence "no granular data, no markets → no
#   adjudication possible" for those fixtures.
#
# Both the Chromium path (async fetch adapter below) and the browserless path
# (tools/fetch_sportybet_api.fetch_listing) share these helpers, so the two
# sources can never disagree about pagination again.

SPORTYBET_PAGE_SIZE = 100           # matches every captured pcUpcomingEvents request
SPORTYBET_MAX_PAGES_HARD_CAP = 12   # never walk past this, whatever totalNum claims
SPORTYBET_MAX_SPARE_PAGES = 2       # tolerance for totalNum growing between pages
SPORTYBET_SPA_BONUS_CAP = 40        # SPA-fired payloads kept as a bonus source


def sportybet_max_pages(
    total: int,
    page_size: int = SPORTYBET_PAGE_SIZE,
    spare: int = SPORTYBET_MAX_SPARE_PAGES,
) -> int:
    """Pages the API's own `totalNum` implies, plus `spare` for growth.

    Replaces the old hard-coded `page_num <= 10`, which collided exactly with
    the unit-mismatched stop rule on a 485-event card (485/47 ≈ 10 iterations
    needed to satisfy a tournaments-vs-events comparison). When totalNum is
    unknown (0) the budget opens to the hard cap and the caller's short-page
    rule (sportybet_next_page) ends the walk as soon as a page comes back short
    — mirroring fetch_sportybet_api's "break on an empty tournaments list".
    """
    if total <= 0:
        return SPORTYBET_MAX_PAGES_HARD_CAP
    return min(SPORTYBET_MAX_PAGES_HARD_CAP, -(-int(total) // page_size) + spare)


def sportybet_next_page(
    total: int,
    fetched_events: int,
    pages_fetched: int,
    page_size: int = SPORTYBET_PAGE_SIZE,
) -> Optional[int]:
    """Pure pagination rule: the next page number to request, or None when done.

    Progress is counted in EVENTS — the unit `pageSize`/`totalNum` actually use —
    so the walk stops as soon as the API's own total is satisfied. The old code
    compared a tournament count to an event count, which both over-fetched small
    cards and hit the hard page ceiling on big ones.

    When `totalNum` is absent (0), fall back to the standard "stop once a page
    comes back short" heuristic instead of trusting a possibly-broken page 1.
    """
    if pages_fetched >= sportybet_max_pages(total, page_size):
        return None
    if total > 0 and fetched_events >= total:
        return None
    if total <= 0 and fetched_events < pages_fetched * page_size:
        return None
    return pages_fetched + 1


def sportybet_listing_total(payload: object) -> int:
    """`totalNum` (total EVENT count for this query) from a listing payload.

    Tolerates both the raw HTTP shape ({"bizCode","message","data":{...}}) and
    the on-disk api_cache wrapper ({"_t","url","data":{raw shape}}). 0 when the
    field is missing/unparseable — callers must then use the short-page rule.
    """
    if not isinstance(payload, dict):
        return 0
    data = payload.get("data", payload)
    if not isinstance(data, dict):
        return 0
    if not isinstance(data.get("tournaments"), list) and isinstance(data.get("data"), dict):
        data = data["data"]
    try:
        return max(0, int(data.get("totalNum") or 0))
    except (TypeError, ValueError):
        return 0


def sportybet_page_event_count(payload: object) -> int:
    """Event count actually carried by one listing page (NOT its tournament count)."""
    if not isinstance(payload, dict):
        return 0
    data = payload.get("data", payload)
    if not isinstance(data, dict):
        return 0
    if not isinstance(data.get("tournaments"), list) and isinstance(data.get("data"), dict):
        data = data["data"]
    tournaments = data.get("tournaments") or []
    if not isinstance(tournaments, list):
        return 0
    n = 0
    for t in tournaments:
        if isinstance(t, dict):
            events = t.get("events") or []
            if isinstance(events, list):
                n += len(events)
    return n


def sportybet_parse_listing_pages(
    pages: list, date_str: str
) -> tuple[list[dict], dict]:
    """Parse pcUpcomingEvents payloads into sidecar records for `date_str`.

    Dedupes by eventId AND by (home, away, kickoff_utc): pagination can replay
    events across pages, and two sweeps (plus the SPA's own bonus request) may
    all carry the same fixture. Never raises.

    Returns (records, telemetry) where telemetry is the honest listing-coverage
    evidence the daily report needs to flag a partial card instead of shipping
    `qcPass: true` over a 31%-complete slate.
    """
    records: list[dict] = []
    seen_ids: set[str] = set()
    seen_keys: set[tuple[str, str, str]] = set()
    telemetry = {
        "pages": 0,
        "eventsAcrossPages": 0,
        "duplicatesSkipped": 0,
        "otherDatesSkipped": 0,
        "malformedSkipped": 0,
        # [2026-10-23 audit] The 73 drops on the 2026-10-22 card were one number
        # and three causes. Split so the coverage block names which one it is:
        # a banned SRL/virtual simulation is not data loss, and a record with no
        # teams or no start time is.
        "srlVirtualSkipped": 0,
        "noIdentitySkipped": 0,
        "badStartTimeSkipped": 0,
        "eventsForDate": 0,
        # The API's own total EVENT count for the query — the ground truth the
        # sidecar `coverage` block compares eventsForDate against. Taken from
        # the FIRST page that carries one (the caller's primary sweep), so it
        # can never be an unrelated sweep's total.
        "apiTotalNum": 0,
    }
    for payload in pages:
        if not isinstance(payload, dict):
            continue
        telemetry["pages"] += 1
        if not telemetry["apiTotalNum"]:
            telemetry["apiTotalNum"] = sportybet_listing_total(payload)
        data = payload.get("data", payload)
        if not isinstance(data, dict):
            continue
        if not isinstance(data.get("tournaments"), list) and isinstance(data.get("data"), dict):
            data = data["data"]
        tournaments = data.get("tournaments") or []
        if not isinstance(tournaments, list):
            continue
        for tournament in tournaments:
            if not isinstance(tournament, dict):
                continue
            league = tournament.get("name", "Football")
            # Sportradar tournament ID (e.g. "sr:tournament:28424") — disambiguates
            # leagues sharing a generic name downstream.
            league_id = str(tournament.get("id") or "")
            events = tournament.get("events") or []
            if not isinstance(events, list):
                continue
            telemetry["eventsAcrossPages"] += len(events)
            for ev in events:
                if not isinstance(ev, dict):
                    telemetry["malformedSkipped"] += 1
                    continue
                why: dict = {}
                record = _sportybet_event_to_record(ev, league, league_id, skip=why)
                if record is None:
                    reason = why.get("reason")
                    if reason == "srl_virtual":
                        # Banned feed, not a broken record: counted apart so the
                        # coverage block stops calling it data loss.
                        telemetry["srlVirtualSkipped"] += 1
                    elif reason == "no_identity":
                        telemetry["noIdentitySkipped"] += 1
                    elif reason == "bad_start_time":
                        telemetry["badStartTimeSkipped"] += 1
                    else:
                        telemetry["malformedSkipped"] += 1
                    continue
                if record["kickoff_utc"][:10] != date_str:
                    telemetry["otherDatesSkipped"] += 1
                    continue
                eid = record["eventId"]
                key = (record["home"], record["away"], record["kickoff_utc"])
                if eid in seen_ids or key in seen_keys:
                    telemetry["duplicatesSkipped"] += 1
                    continue
                seen_ids.add(eid)
                seen_keys.add(key)
                records.append(record)
                telemetry["eventsForDate"] += 1
    return records, telemetry


def sportybet_coverage(telemetry: dict, api_total: int) -> dict:
    """Assemble the sidecar `coverage` block — the honest completeness evidence.

    `apiTotalNum` is the strongest available ground truth for how big the card
    should be; `eventsForDate` is what we actually hold. A ratio well below 1.0
    is the exact signal that used to pass silently as a healthy card.

    [2026-10-23 audit] The drop reasons are reported separately (``srlVirtualSkipped``
    = the banned SRL/virtual feed, ``noIdentitySkipped`` = a record with no teams
    or no id, ``badStartTimeSkipped`` = a record with no parseable kickoff, and
    ``malformedSkipped`` = a row that is not an object at all), so a card can be
    audited line by line instead of accepting one "malformed" number.
    ``coveragePctBannedFeedRemoved`` is the same ratio with the banned feed taken
    out of the denominator — the number that actually measures scraping health.
    """
    total_for_date = telemetry.get("eventsForDate", 0)
    pct = round(100.0 * total_for_date / api_total, 1) if api_total > 0 else None
    srl = telemetry.get("srlVirtualSkipped", 0)
    real_total = max(0, api_total - srl)
    pct_real = round(100.0 * total_for_date / real_total, 1) if real_total > 0 else None
    return {
        "apiTotalNum": api_total,
        "eventsForDate": total_for_date,
        "coveragePct": pct,
        "pages": telemetry.get("pages", 0),
        "eventsAcrossPages": telemetry.get("eventsAcrossPages", 0),
        "duplicatesSkipped": telemetry.get("duplicatesSkipped", 0),
        "otherDatesSkipped": telemetry.get("otherDatesSkipped", 0),
        "malformedSkipped": telemetry.get("malformedSkipped", 0),
        "srlVirtualSkipped": srl,
        "noIdentitySkipped": telemetry.get("noIdentitySkipped", 0),
        "badStartTimeSkipped": telemetry.get("badStartTimeSkipped", 0),
        "coveragePctBannedFeedRemoved": pct_real,
    }


def sportybet_today_sweep_gap(per_sweep: list, date_str: str, n_records: int) -> Optional[str]:
    """Warning text when the `today` sweep came back empty but the date card is thin.

    SportyBet's todayGames=true window is cut at the UTC day boundary, so in the
    first hour after WAT midnight it legitimately returns 0. The 24h sweep covers
    the gap; this line makes any remaining thin card explicit instead of silent.
    """
    today = [s for s in per_sweep if s.get("sweep") == "today-1.4"]
    if not today or today[0].get("totalNum") or today[0].get("events"):
        return None
    # one entry per sweep (2026-11-09 review P2-10): per_sweep holds a cumulative entry per PAGE, so a sweep's last entry is its total
    last = {}
    for s in per_sweep:
        last[s.get("sweep")] = s
    others = [s for k, s in last.items() if k != "today-1.4"]
    return (
        f"SportyBet today-1.4 sweep returned 0 events (UTC-day window ended) - "
        f"{n_records} events for {date_str} come from "
        + ", ".join(f"{s.get('sweep')}={s.get('events')}/{s.get('totalNum')}" for s in others)
        + "; card may be thin until the UTC day rolls over"
    )


def _today_sweep_warn(per_sweep: list, date_str: str, n_records: int) -> None:
    msg = sportybet_today_sweep_gap(per_sweep, date_str, n_records)
    if msg:
        _warn(msg)


class SportyBetScraper:
    PAGE_URL = "https://www.sportybet.com/ng/sport/football/today"
    API_BASE = (
        "https://www.sportybet.com/api/ng/factsCenter/pcUpcomingEvents"
        "?sportId=sr%3Asport%3A1"
        "&marketId=1%2C18%2C10%2C29%2C11%2C26%2C36%2C14%2C60100"
        "&pageSize=100"
        "&pageNum={page}"
        "&todayGames=true"
        "&timeline=1.4"
    )
    # [2026-11-09] `timeline` is HOURS FROM NOW, not days (live probe 08:04 UTC:
    # timeline=1 -> 7 events all starting inside the next hour; 3 -> 11; 24 -> 80;
    # 48 -> 142). timeline=1 made the "upcoming-1d" sweep a 1-HOUR window, and
    # `todayGames=true` ends at the UTC day boundary, so just after WAT midnight
    # (23:40 UTC) the today sweep returned 0 and this sweep only the next hour:
    # 12 fixtures for a whole WAT day at 00:40 WAT. timeline=24 makes it the
    # rolling next-24h window it was always labelled as, which covers the rest
    # of the current WAT day from any hour.
    # Secondary sweep: todayGames=false with timeline=24 captures fixtures SportyBet
    # serves under tournament/cup headers that the todayGames=true sweep misses
    # (e.g. World Cup group games that appear on separate tournament pages).
    API_BASE_UPCOMING = (
        "https://www.sportybet.com/api/ng/factsCenter/pcUpcomingEvents"
        "?sportId=sr%3Asport%3A1"
        "&marketId=1%2C18%2C10%2C29%2C11%2C26%2C36%2C14%2C60100"
        "&pageSize=100"
        "&pageNum={page}"
        "&todayGames=false"
        "&timeline=24"
    )
    # Tertiary sweep: 3-day window catches WC/tournament legs punters book ahead.
    API_BASE_3DAY = (
        "https://www.sportybet.com/api/ng/factsCenter/pcUpcomingEvents"
        "?sportId=sr%3Asport%3A1"
        "&marketId=1%2C18%2C10%2C29%2C11%2C26%2C36%2C14%2C60100"
        "&pageSize=100"
        "&pageNum={page}"
        "&todayGames=false"
        "&timeline=3"
    )

    def __init__(self) -> None:
        # Sidecar records for the requested date — read by run_playwright_scrapers
        self.captured_events: list[dict] = []
        # Honest listing-coverage evidence (see sportybet_coverage) — read by
        # run_playwright_scrapers → run_acquisition → the sidecar `coverage` block.
        self.coverage: dict = {}

    async def fetch(self, ctx: "BrowserContext", date_str: str) -> list[Fixture]:
        page = await ctx.new_page()
        fixtures: list[Fixture] = []
        # Payloads fetched by OUR sweeps (explicitly, from page 1) and the SPA's
        # own payloads (bonus source only). The two are kept apart because
        # treating the SPA's response as our page 1 is exactly what made page 1
        # of the 1.4 sweep unreachable (see the note above sportybet_max_pages).
        sweep_pages: list[dict] = []
        spa_pages: list[dict] = []
        per_sweep: list[dict] = []

        try:
            async def on_response(resp: "Page") -> None:
                # Bonus pass ONLY — never consulted for pagination. The SPA
                # queries a different `timeline` (captured live: 11.2; June: 0.4)
                # than any of our sweeps, so its payload is a different window,
                # not our page 1.
                if "pcUpcomingEvents" not in resp.url:
                    return
                if len(spa_pages) >= SPORTYBET_SPA_BONUS_CAP:
                    return
                try:
                    spa_pages.append(await resp.json())
                except Exception:
                    pass

            page.on("response", on_response)
            await page.goto(self.PAGE_URL, wait_until="domcontentloaded", timeout=40_000)
            await page.wait_for_timeout(3_000)

            # Primary sweep: todayGames=true&timeline=1.4 — the today card.
            # Secondary sweep: todayGames=false&timeline=1 — catches WC/tournament
            # fixtures that the todayGames=true endpoint omits (e.g. World Cup
            # groups served under separate tournament headers on SportyBet).
            # [2026-09-05 Phase 0 — crawl-variance flattening] The timeline=3
            # sweep pulls the full 3-day slate (141→250+ events). Because the
            # renderer embeds every scraped fixture's complete payload, a
            # cron retry on a fat day re-rendered 54.7MB — over Telegram's
            # 50MB cap. The 3-day sweep is now OPT-IN
            # (ORACLE_INCLUDE_3DAY_SWEEP=true) so the daily worker artifact
            # stays flat; the todayGames=true + timeline=1 sweeps still cover
            # WC/tournament fixtures for the requested date.
            # [2026-09-19] BOTH sweeps now start at page 1 (the primary sweep
            # previously never requested page 1 at all) and walk by EVENTS via
            # the shared pure pagination rule, with the page budget derived from
            # totalNum instead of a hard-coded 10.
            sweeps: list[tuple[str, str]] = [
                ("today-1.4", self.API_BASE),
                ("upcoming-1d", self.API_BASE_UPCOMING),
            ]
            if os.environ.get("ORACLE_INCLUDE_3DAY_SWEEP", "").strip().lower() == "true":
                sweeps.append(("upcoming-3d", self.API_BASE_3DAY))

            async def _fetch_listing_page(base: str, page_num: int) -> Optional[dict]:
                url = (base.format(page=page_num)
                       + f"&_t={int(datetime.now(tz=timezone.utc).timestamp() * 1000)}")
                try:
                    resp = await page.goto(url, wait_until="domcontentloaded", timeout=15_000)
                except Exception as exc:
                    _warn(f"SportyBet listing page {page_num}: {exc}")
                    return None
                if resp is None:
                    return None
                try:
                    return await resp.json()
                except Exception as exc:
                    _warn(f"SportyBet listing page {page_num} not JSON "
                          f"(HTTP {resp.status}): {exc}")
                    return None

            first_request = True
            for sweep_label, sweep_base in sweeps:
                total = 0
                fetched = 0
                pages_fetched = 0
                consecutive_failures = 0
                while True:
                    next_page = sportybet_next_page(total, fetched, pages_fetched)
                    if next_page is None:
                        break
                    if consecutive_failures >= 2:
                        _warn(f"SportyBet {sweep_label}: {consecutive_failures} consecutive "
                              f"page failures after page {pages_fetched} — stopping sweep")
                        break
                    # Delay 3–7 s between requests to avoid rate-limiting / IP
                    # blocks. The very first request skips the jitter (the SPA
                    # load above already idled 3 s), preserving the old pacing.
                    if not first_request:
                        await asyncio.sleep(random.uniform(3, 7))
                    first_request = False
                    data = await _fetch_listing_page(sweep_base, next_page)
                    pages_fetched += 1
                    if data is None:
                        consecutive_failures += 1
                        continue
                    consecutive_failures = 0
                    sweep_pages.append(data)
                    n = sportybet_page_event_count(data)
                    fetched += n
                    page_total = sportybet_listing_total(data)
                    if page_total > total:
                        total = page_total
                    per_sweep.append({
                        "sweep": sweep_label,
                        "pages": pages_fetched,
                        "events": fetched,
                        "totalNum": total,
                    })
                    print(
                        f"[sportybet] {sweep_label} page {next_page}/"
                        f"{sportybet_max_pages(total)} +{n} events "
                        f"({fetched}/{total or '?'})",
                        flush=True,
                    )

            # Parse everything we hold (our sweeps + the SPA's bonus payloads),
            # dedupe, keep only the requested date. The shared parser is the one
            # the browserless path uses too, so the two sources cannot disagree.
            records, listing_telemetry = sportybet_parse_listing_pages(
                sweep_pages + spa_pages, date_str
            )
            # Ground truth = the primary (today) sweep's own total. Only when it
            # is 0 (just after midnight UTC, see API_BASE_UPCOMING) fall back to
            # the largest sweep total so coverage is not reported against nothing.
            api_total = max(
                (s_["totalNum"] for s_ in per_sweep if s_["sweep"] == "today-1.4"),
                default=0,
            ) or max((sportybet_listing_total(p) for p in sweep_pages), default=0)
            _today_sweep_warn(per_sweep, date_str, len(records))
            self.captured_events = records
            self.coverage = {
                **sportybet_coverage(listing_telemetry, api_total),
                "sweeps": per_sweep,
                "spaBonusPayloads": len(spa_pages),
            }
            if api_total and records and len(records) < api_total:
                _warn(
                    f"SportyBet PARTIAL CARD: {len(records)} events for {date_str} "
                    f"vs API totalNum={api_total} "
                    f"({self.coverage.get('coveragePct')}% coverage)"
                )
            for record in records:
                fixtures.append(Fixture(
                    home=record["home"], away=record["away"],
                    league=record["league"], kickoff_utc=record["kickoff_utc"],
                ))

        except Exception as exc:
            _warn(f"SportyBet: {exc}")
        finally:
            await page.close()
        return fixtures


# ── WhoScored scraper ─────────────────────────────────────────────────────────

class WhoScoredScraper:
    """Cloudflare-protected — likely returns [] but implemented for completeness."""
    URL = "https://www.whoscored.com/Fixtures"

    async def fetch(self, ctx: "BrowserContext", date_str: str) -> list[Fixture]:
        page = await ctx.new_page()
        fixtures: list[Fixture] = []
        try:
            await page.goto(self.URL, wait_until="domcontentloaded", timeout=30_000)
            # Cloudflare challenge check
            title = await page.title()
            if "Just a moment" in title or "Cloudflare" in title or "challenge" in title.lower():
                _warn("WhoScored: Cloudflare challenge — skipping")
                return fixtures
            await _dismiss_consent(page)
            await page.wait_for_timeout(3000)

            rows = await page.query_selector_all('[class*="Match-module_fixture"],'
                                                  '[id*="match-row"], .fixture')
            for row in rows:
                home_el = await row.query_selector('[class*="home"], .home')
                away_el = await row.query_selector('[class*="away"], .away')
                time_el = await row.query_selector('[class*="time"], .time')
                home = await _text(home_el)
                away = await _text(away_el)
                time_str = await _text(time_el)
                if home and away and re.match(r"^\d{1,2}:\d{2}$", time_str):
                    kickoff = _bst_to_utc(time_str, date_str)
                    if kickoff:
                        fixtures.append(Fixture(home=home, away=away, league="Football",
                                                 kickoff_utc=kickoff))
        except Exception as exc:
            _warn(f"WhoScored: {exc}")
        finally:
            await page.close()
        return fixtures


# ── Playwright runner ─────────────────────────────────────────────────────────

# ── P1 RSS-P1: network capture mode (endpoint discovery for llm_fallback.map) ─
# When --capture-network is set, every JSON response seen by ANY page in the
# browser context is appended (async write queue, never blocks the crawl) to
# .tmp/api_discovery/network_log_{ts}.jsonl as {"ts","status","contentType",
# "url","body"} lines — the exact record shape tools/llm_fallback.py map
# consumes to build the deterministic endpoint map. JSON-only + noise-filtered
# + 2MB body cap keeps the log to API payloads (not asset sludge).
CAPTURE_NOISE_RE = re.compile(
    r"telemetry|analytics|doubleclick|google-analytics|googletagmanager|"
    r"facebook|hotjar|sentry|adservice|gtm|\.png|\.jpe?g|\.gif|\.svg|\.webp|"
    r"\.woff2?|\.ttf|\.mp4|\.ico|\.css|\.js(?:\?|$)",
    re.I,
)
CAPTURE_MAX_BODY = 2_000_000  # bytes — skip/retruncate larger payloads

# [2026-09-05 Phase 7] Capture whitelist — only the endpoint families the
# pipeline actually consumes are logged: factsCenter / orders / common /
# promotion, sportySim, the firebase installation + remote-config hosts, and
# the gismo (Sportradar stats) host. The 09-04 discovery capture mapped 30
# endpoints, most of them one-shot CMS text tables (getPages, common_bet_ways,
# …) that no consumer ever reads — the whitelist keeps the jsonl to the API
# families that feed the pipeline while still letting a fresh capture map
# factsCenter/event + the gismo B-0 suite. ORACLE_CAPTURE_ALLOW_ALL=1 lifts
# the whitelist for ad-hoc discovery runs (deliberate opt-in, logged).
CAPTURE_ALLOWLIST_RE = re.compile(
    r"sportybet\.com/api/ng/(?:factsCenter|orders|common|promotion|sportySim)/|"
    r"firebaseinstallations\.googleapis\.com|"
    r"firebaseremoteconfig\.googleapis\.com|"
    r"stats\.fn\.sportradar\.com",
    re.I,
)


# [2026-09-05 Phase 7] Enrichment-phase capture sink — fetch_sportybet_api's
# --capture-enrichment installs a callable here so every factsCenter/event +
# gismo B-0 response seen during enrichment (_sb_get is the single HTTP funnel
# for that phase) can be logged for endpoint mapping. Default None = zero
# overhead, zero behavior change.
_ENRICH_CAPTURE_SINK: Optional[Callable[[str, dict], None]] = None


def set_enrichment_capture_sink(sink: Optional[Callable[[str, dict], None]]) -> None:
    """Install (or, with None, remove) the enrichment-phase capture sink."""
    global _ENRICH_CAPTURE_SINK
    _ENRICH_CAPTURE_SINK = sink


def _capture_enrichment_response(url: str, payload: dict) -> None:
    """Best-effort sink dispatch — capture must never break enrichment."""
    sink = _ENRICH_CAPTURE_SINK
    if sink is None:
        return
    try:
        sink(url, payload)
    except Exception:
        pass


def _capture_log_path() -> Path:
    # Anchor to the repo root regardless of process CWD, so llm_fallback.map's
    # ROOT/.tmp/api_discovery scan always finds the log (cron/engine launches
    # can run from any directory).
    out_dir = Path(__file__).resolve().parents[1] / ".tmp" / "api_discovery"
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    return out_dir / f"network_log_{ts}.jsonl"


async def _capture_writer_task(queue: "asyncio.Queue", path: Path) -> None:
    """Append capture records to the jsonl log; exits on the None sentinel."""
    with path.open("a", encoding="utf-8") as f:
        while True:
            rec = await queue.get()
            if rec is None:
                break
            try:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                f.flush()
            except (OSError, ValueError, TypeError):
                pass


def _capture_should_keep(url: str, content_type: str) -> bool:
    """JSON-only + noise-filtered + WHITELISTED predicate for the P1 network
    capture (whitelist added Phase 7 — see CAPTURE_ALLOWLIST_RE above)."""
    if not url.startswith("http") or CAPTURE_NOISE_RE.search(url):
        return False
    bare = url.split("?", 1)[0]
    if not ("json" in content_type or bare.endswith(".json")):
        return False
    if os.environ.get("ORACLE_CAPTURE_ALLOW_ALL", "").strip().lower() in ("1", "true", "yes"):
        return True
    return bool(CAPTURE_ALLOWLIST_RE.search(url))


def _attach_capture(ctx: "BrowserContext", queue: "asyncio.Queue") -> None:
    """Wire a context-wide response hook: JSON-only, noise-filtered, bounded."""

    async def on_response(resp: "Page") -> None:
        try:
            url = resp.url
            ct = (resp.headers or {}).get("content-type", "")
            if not _capture_should_keep(url, ct):
                return
            body = await resp.text()
            if len(body) > CAPTURE_MAX_BODY:
                body = body[:CAPTURE_MAX_BODY]
            queue.put_nowait({
                "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "status": resp.status,
                "contentType": ct,
                "url": url,
                "body": body,
            })
        except asyncio.QueueFull:
            pass  # capture must never slow down or break the crawl
        except Exception:
            pass

    ctx.on("response", lambda r: asyncio.ensure_future(on_response(r)))


async def run_playwright_scrapers(
    date_str: str, capture_network: bool = False
) -> tuple[list[Fixture], list[dict], dict]:
    if not HAS_PLAYWRIGHT:
        _warn("Playwright not installed — skipping JS scrapers. "
              "Run: pip install playwright && python -m playwright install chromium")
        return [], []

    sportybet = SportyBetScraper()
    scrapers = [
        ("BBC Sport",    BBCSportScraper()),
        ("Flashscore",   FlashscoreScraper()),
        ("365Scores",    Scores365Scraper()),
        ("OneFootball",  OneFootballScraper()),
        ("BetExplorer",  BetExplorerScraper()),
        ("SportyBet",    sportybet),
        ("WhoScored",    WhoScoredScraper()),
    ]

    results: list[Fixture] = []
    counts: dict[str, int] = {}

    # On local Windows, disable GPU rendering to prevent driver crashes causing hard reboots.
    # Auto-disabled on VPS/cloud (ORACLE_IS_VPS=true or non-Windows) where GPU is not the issue.
    _is_local_windows = sys.platform == "win32" and os.environ.get("ORACLE_IS_VPS", "").lower() != "true"
    _pw_args = ["--no-sandbox", "--disable-blink-features=AutomationControlled"]
    if _is_local_windows:
        _pw_args += ["--disable-gpu", "--disable-dev-shm-usage", "--disable-software-rasterizer"]
    # DNS bootstrap (idempotent): Chromium bypasses socket.getaddrinfo, so the
    # browser path needs --host-resolver-rules pinning hosts to public-DNS IPs.
    _pw_args += dns_bootstrap.chromium_args()

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=True,
            args=_pw_args,
        )
        ctx = await browser.new_context(
            user_agent=_CHROME_UA,
            viewport={"width": 1280, "height": 800},
            locale="en-GB",
            extra_http_headers={"Accept-Language": "en-GB,en;q=0.9"},
        )
        # Mask automation flag
        await ctx.add_init_script(
            "Object.defineProperty(navigator,'webdriver',{get:()=>undefined})"
        )

        # P1 network capture: context-wide JSON response log for endpoint mapping
        cap_queue: "asyncio.Queue" = asyncio.Queue(maxsize=2000)
        cap_task = None
        cap_path = None
        if capture_network:
            cap_path = _capture_log_path()
            cap_task = asyncio.ensure_future(_capture_writer_task(cap_queue, cap_path))
            _attach_capture(ctx, cap_queue)
            _warn(f"capture-network ON -> {cap_path}")

        # Run scrapers concurrently — each opens its own ctx.new_page(), so the
        # shared context is safe to fan out. A semaphore caps simultaneous pages so
        # the slow zero-yield sites (OneFootball/365Scores/WhoScored) overlap the
        # productive ones instead of serialising behind them — collapses the crawl
        # from sum() toward max() wall time. Cap 4 on local Windows (CPU-contended;
        # higher just inflates each page's load time — see oracle_latency_twotier_fix);
        # all scrapers in one wave on the VPS where there's headroom.
        sem = asyncio.Semaphore(4 if _is_local_windows else len(scrapers))

        async def _run_one(name: str, scraper: object) -> tuple[str, list[Fixture]]:
            async with sem:
                try:
                    return name, await scraper.fetch(ctx, date_str)
                except Exception as exc:
                    _warn(f"{name} runner: {exc}")
                    return name, []

        for name, fx in await asyncio.gather(
            *(_run_one(name, scraper) for name, scraper in scrapers)
        ):
            counts[name] = len(fx)
            results.extend(fx)

        await browser.close()

    # P1 capture teardown: drain the queue and close the jsonl log cleanly
    if capture_network and cap_task is not None:
        try:
            cap_queue.put_nowait(None)
            await asyncio.wait_for(cap_task, timeout=10)
        except Exception:
            pass
        n_lines = -1
        if cap_path is not None:
            try:
                n_lines = sum(1 for _ in cap_path.open("r", encoding="utf-8"))
            except OSError:
                pass
            _warn(f"capture-network log closed: {cap_path} ({n_lines} records)")

    if counts:
        summary = " ".join(f"{k.lower().replace(' ','')}:{v}" for k, v in counts.items())
        print(f"[scrape] playwright — {summary}", flush=True)

    return results, sportybet.captured_events, sportybet.coverage


# ── Cache helpers ─────────────────────────────────────────────────────────────

def read_cache() -> list[str]:
    if not FIXTURE_CACHE.exists():
        return []
    return [l.strip() for l in FIXTURE_CACHE.read_text(encoding="utf-8").splitlines() if l.strip()]


def write_cache(lines: list[str]) -> None:
    FIXTURE_CACHE.parent.mkdir(parents=True, exist_ok=True)
    FIXTURE_CACHE.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ── [2026-09-19] Cache retention ──────────────────────────────────────────────
# `.tmp/fixtures/today.txt` is append-only and had NO retention: `read_cache()`
# returns every line ever written, `merge_and_dedup` re-writes the whole set,
# and `parseFixtureList` (packages/runtime/src/fixtures.ts) parses all of it on
# the fallback fast path. Measured on 2026-09-19 the file was 104,867 lines /
# 7.0 MB spanning 2026-06-06 → 2026-09-19 — growing ~1 MB per month forever.
#
# This is NOT a correctness bug: selectFixtures filters the pool to kickoffs
# that are in the FUTURE and on today's UTC day, so stale rows are already
# dropped downstream. It is a hygiene/perf bug, so the fix is deliberately
# conservative — a bounded window rather than a "today only" rewrite, because
# the file's own consumers (scrape_live_odds.py --fixtures, the runtime
# fallback) are date-agnostic readers and removing multi-day history outright
# would be a behaviour change nobody asked for.
#
# ORACLE_FIXTURE_CACHE_RETENTION_DAYS:
#   unset/30 → keep 30 days (default; cuts the file to ~1 MB)
#   0        → disable pruning entirely (restores the old unbounded behaviour)
FIXTURE_CACHE_RETENTION_DAYS_DEFAULT = 30


def cache_retention_days() -> int:
    """Retention window in days; 0 disables pruning. Never negative."""
    raw = os.environ.get("ORACLE_FIXTURE_CACHE_RETENTION_DAYS")
    if raw is None or not str(raw).strip():
        return FIXTURE_CACHE_RETENTION_DAYS_DEFAULT
    try:
        return max(0, int(str(raw).strip()))
    except ValueError:
        _warn(f"ORACLE_FIXTURE_CACHE_RETENTION_DAYS={raw!r} is not an int — "
              f"using default {FIXTURE_CACHE_RETENTION_DAYS_DEFAULT}")
        return FIXTURE_CACHE_RETENTION_DAYS_DEFAULT


def _cache_line_kickoff(line: str) -> str:
    """Best-effort kickoff date (YYYY-MM-DD prefix) from a today.txt line.

    `Fixture.to_line()` writes `{home} vs {away}, {league}, {kickoff_utc}` —
    the kickoff is always the LAST field. A plain `split(", ")[2]` is wrong for
    the 2,963 measured real lines whose LEAGUE contains a comma-space (e.g.
    "Ascoli Calcio 1898 vs Union Brescia, Serie C, Promotion Playoffs,
    2026-06-07T16:00:00Z", where parts[2] is "Promotion Playoffs"). So try
    parts[2] first (the common, cheap case) and fall back to the final field.

    Returns "" when no field reads as a date. Callers must treat "" as "age
    unknown → keep": never drop a row whose staleness cannot be proven.
    """
    parts = line.split(", ")
    if len(parts) < 3:
        return ""
    for candidate in (parts[2], parts[-1]):
        stamp = candidate.strip()[:10]
        try:
            datetime.strptime(stamp, "%Y-%m-%d")
            return stamp
        except ValueError:
            continue
    return ""


def prune_cache_lines(
    lines: list[str], today: str, keep_days: int,
) -> tuple[list[str], int]:
    """Drop cache lines whose kickoff date is older than `keep_days` before `today`.

    Pure and order-preserving. Only the DATE is compared, so a fixture does not
    vanish mid-day. Lines whose kickoff cannot be read as a YYYY-MM-DD prefix
    are KEPT (unknown age is not evidence of staleness) — the same
    never-drop-on-doubt rule merge_and_dedup uses for line shapes it cannot key.

    [2026-09-19] NOTE — `parse_existing_line` below still takes parts[2] as the
    kickoff, so for those comma-in-league lines its dedup key omits the date.
    That is harmless here (a key without a date can never collide with a real
    fixture's dated key, so no fixture is wrongly dropped) but it is why such
    rows were effectively immortal before this retention bound. Fixing
    parse_existing_line would change dedup semantics and is deliberately NOT
    bundled into a completeness fix.
    """
    if keep_days <= 0:
        return lines, 0
    try:
        cutoff = (datetime.strptime(today, "%Y-%m-%d").date()
                  - timedelta(days=keep_days))
    except ValueError:
        return lines, 0
    kept: list[str] = []
    dropped = 0
    for line in lines:
        stamp = _cache_line_kickoff(line)
        if stamp:
            if datetime.strptime(stamp, "%Y-%m-%d").date() < cutoff:
                dropped += 1
                continue
        kept.append(line)
    return kept, dropped


def write_sportybet_sidecar(
    date_str: str, events: list[dict], coverage: Optional[dict] = None
) -> None:
    """Write sidecar v2 — events enriched with odds/stats blocks.

    Written even when events is empty (TS selector fails open on empty list).
    Atomic write — a concurrent reader must never see a partial file.
    Each event record shape: {eventId, home, away, league, leagueId, kickoff_utc, marketCount,
      odds: {1x2, ou15, ou25, ou35, btts, dc, dnb, ah}, stats: {form, standings, goals, h2h},
      statscoverage: {leaguetable, formtable, headtohead, …},
      xg: {home: {xgf, xga|null, src} | null, away: ...}  # Understat top-5 + FBref fallback}

    `coverage` (optional, [2026-09-19]) is the honest completeness evidence —
    apiTotalNum vs eventsForDate etc. Additive only: loadSportyBetIndex reads
    just `date`/`events`, and the incremental mid-enrich checkpoint writes (see
    enrich_sportybet_events) intentionally omit it because their event list is
    still partial by design.
    """
    SPORTYBET_SIDECAR.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "date": date_str,
        "scraped_at": datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "events": events,
    }
    if coverage:
        payload["coverage"] = coverage
    # [2026-11-29 incident] A mid-enrich checkpoint (no coverage block, partial by design) of a run that was killed
    # replaced the day's complete 623-event sidecar with 50 events: the engine then analysed zero fixtures all day.
    # A checkpoint may never replace a complete same-day sidecar that holds more events; it goes beside it instead.
    if _checkpoint_would_shrink(date_str, events, coverage):
        part = SPORTYBET_SIDECAR.with_name("sportybet_today.partial.json")
        part.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"[sidecar] WARN checkpoint of {len(events)} events NOT written over today's complete sidecar "
              f"({_sidecar_meta().get('n_events')} events); saved to {part.name}", file=sys.stderr)
        return
    tmp = SPORTYBET_SIDECAR.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    # [2026-09-15] Bounded retry on WinError 32/33 — the destination is briefly
    # held open by a concurrent process (Defender scan / bot service reader) and
    # a bare os.replace killed the 09:30-WAT acquire that day.
    atomic_replace_with_retry(tmp, SPORTYBET_SIDECAR)
    try:
        SPORTYBET_SIDECAR_META.write_text(json.dumps({"date": date_str, "n_events": len(events),
                                                      "has_coverage": bool(coverage)}), encoding="utf-8")
    except OSError:
        pass


SPORTYBET_SIDECAR_META = SPORTYBET_SIDECAR.with_name("sportybet_today.meta.json")


def _sidecar_meta() -> dict:
    try:
        return json.loads(SPORTYBET_SIDECAR_META.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return {}


def _checkpoint_would_shrink(date_str: str, events: list, coverage) -> bool:
    """True when this write is a coverage-less checkpoint smaller than a complete same-day sidecar already on disk."""
    if coverage:
        return False
    m = _sidecar_meta()
    return bool(m.get("date") == date_str and m.get("has_coverage") and int(m.get("n_events") or 0) > len(events))


def parse_existing_line(line: str) -> Optional[tuple[str, str, str]]:
    parts = line.split(", ")
    if len(parts) < 3:
        return None
    vs_parts = parts[0].split(" vs ", 1)
    if len(vs_parts) != 2:
        return None
    return vs_parts[0].strip(), vs_parts[1].strip(), parts[2].strip()


def merge_and_dedup(existing: list[str], new_fixtures: list[Fixture]) -> tuple[list[str], int]:
    seen: set[str] = set()
    merged: list[str] = []
    for line in existing:
        # Skip clearly malformed lines (no comma = likely a split newline artifact)
        if ", " not in line:
            continue
        parsed = parse_existing_line(line)
        if parsed:
            key = dedup_key(parsed[0], parsed[1], parsed[2])
            if key not in seen:
                seen.add(key)
                merged.append(line)
    added = 0
    for fix in new_fixtures:
        key = dedup_key(fix.home, fix.away, fix.kickoff_utc)
        if key not in seen:
            seen.add(key)
            merged.append(fix.to_line())
            added += 1
    return merged, added


# ── [2026-09-19] Browserless SportyBet listing net ────────────────────────────
# The Chromium crawl is a single point of failure for the whole daily card, and
# it is exactly the path that was truncating the slate (108 of ~347 events on
# 2026-09-19). fetch_sportybet_api (P2 hybrid direct-API client) is an
# independent, already-built path to the same listing: no browser, TLS-impersonating
# transport tier, disk cache, rate limiting and its own DNS heal. Wiring it in as
# a completeness net means a partial browser card is topped up instead of
# shipping silently incomplete — and the sidecar can now be produced with NO
# browser at all (the 2026-09-04 outage class).


def _sportybet_http_listing_events(
    date_str: str, quiet: bool = False
) -> tuple[list[dict], int, int, int]:
    """Browserless listing via fetch_sportybet_api (P2 hybrid direct-API client).

    Returns (records, api_total, pages, pages_reached). Records are the SAME
    sidecar shape the Chromium path produces (both go through
    _sportybet_event_to_record), so merge_sportybet_events can union them and
    enrichment treats them identically. Never raises — failures degrade to
    ([], 0, 0, 0) and are logged honestly.

    [2026-11-03 zero-fixture outage] `pages`/`pages_reached` are returned
    because they are the ONE pair of numbers that separates "we looked and there
    was nothing" from "we could not look". 2026-11-03 06:12 WAT: every source
    was unreachable (DNS/ERR_INTERNET_DISCONNECTED), the sweep read 0 pages, and
    the sidecar was still written as a plain zero-fixture card — which
    downstream read as a legitimate empty day and silenced all recovery. A
    healthy sweep reports pages_reached>0 (172 events / pages=4 /
    apiTotalNum=181 minutes later that morning).

    `pages` alone is NOT enough: it counts only pages that carried events, so a
    genuinely empty day (page 1 answers with zero tournaments) also reports 0
    and would be misread as an outage.
    """
    try:
        try:
            import fetch_sportybet_api as fsa
        except ImportError:  # repo root on sys.path instead of tools/
            from tools import fetch_sportybet_api as fsa
    except Exception as exc:
        _warn(f"sportybet http listing unavailable: {exc}")
        return [], 0, 0, 0

    # Idempotent DNS heal — this path is plain HTTP, so it needs the
    # getaddrinfo override (fetch_listing does its own, but the page-1 probe
    # below runs before that and must not race it).
    try:
        dns_bootstrap.ensure(["www.sportybet.com"])
    except Exception:
        pass

    try:
        records, telemetry = fsa.fetch_listing(
            date_str, use_cache=True, cache_ttl=180.0, with_telemetry=True
        )
    except Exception as exc:
        _warn(f"sportybet http listing failed: {exc}")
        return [], 0, 0, 0

    # totalNum ground truth comes straight from the primary sweep's own page 1
    # (carried in the telemetry) rather than a second probe request — same
    # number, one fewer network hop, and it can never disagree with the pages
    # this call actually walked.
    api_total = int(telemetry.get("apiTotalNum") or 0)
    pages_fetched = int(telemetry.get("pages") or 0)
    pages_reached = int(telemetry.get("pagesReached") or 0)

    if not quiet:
        print(
            f"[sportybet-http] {len(records)} events for {date_str} "
            f"(pages={telemetry.get('pages', 0)}, "
            f"pagesReached={pages_reached}, "
            f"apiTotalNum={api_total or '?'}, "
            f"dupes={telemetry.get('duplicatesSkipped', 0)})",
            flush=True,
        )
    return records, api_total, pages_fetched, pages_reached


def merge_sportybet_events(
    primary: list[dict], secondary: list[dict]
) -> list[dict]:
    """Union two listing sources; the primary wins on a key collision.

    Applies the same dedupe rule sportybet_parse_listing_pages uses within one
    source (eventId + (home, away, kickoff_utc)), but ACROSS the Chromium and
    browserless paths, so a fixture present in either survives. Malformed rows
    are skipped, never fatal.
    """
    merged: list[dict] = []
    seen: set[tuple[str, str, str]] = set()
    ids: set[str] = set()
    for source in (primary, secondary):
        for rec in source:
            if not isinstance(rec, dict):
                continue
            eid = str(rec.get("eventId") or "")
            key = (
                str(rec.get("home") or ""),
                str(rec.get("away") or ""),
                str(rec.get("kickoff_utc") or ""),
            )
            if eid and eid in ids:
                continue
            if key in seen:
                continue
            if eid:
                ids.add(eid)
            seen.add(key)
            merged.append(rec)
    return merged


def acquisition_status(
    has_events: bool,
    pages_fetched: int,
    api_total: int,
    pages_reached: int = 0,
    browser_pages: int = 0,
) -> str:
    """One verdict that separates "looked, found nothing" from "could not look".

    [2026-11-03 zero-fixture outage] The sidecar could only ever say "0 events",
    so a DNS outage and a genuinely empty match day were the same artifact. That
    conflation is what let the 06:12 WAT run stamp a *legitimate*
    `no-fixtures` placeholder and go quiet for the rest of the day.

    Values (additive; consumers that do not know this key keep the old
    behaviour):

      * ``"ok"``          — fixtures are in hand. Nothing else matters.
      * ``"empty"``       — we reached SportyBet and it reported 0 fixtures for
                            the date. A real empty day: no retry is warranted,
                            and stamping `no-fixtures` is honest.
      * ``"unreachable"`` — retryable. Either no listing page was ever read
                            (DNS/socket outage) or the API said N>0 fixtures
                            exist and none survived (data-delivery failure).
                            Both mean "we do not know that the day is empty",
                            so nothing may claim that it is.

    "Reached" needs all three page counters because each path counts a
    different thing, and any one of them being non-zero proves the source
    answered:

      * ``pages_fetched``  — browserless pages that yielded events. An empty
                             terminating page does NOT count here.
      * ``pages_reached``  — browserless *successful HTTP responses*, including
                             that empty terminating page. This is the one that
                             makes a genuinely empty day read as `empty`
                             instead of a (false) outage.
      * ``browser_pages``  — Chromium pages that parsed. The only signal when
                             ``ORACLE_SPORTYBET_HTTP_MERGE=off`` skips the
                             browserless sweep entirely.
    """
    if has_events:
        return "ok"
    if api_total > 0:
        return "unreachable"
    if pages_fetched > 0 or pages_reached > 0 or browser_pages > 0:
        return "empty"
    return "unreachable"


def sidecar_coverage_block(
    events: list[dict],
    browser_coverage: Optional[dict],
    http_total: int,
    http_events: int,
    http_pages: int = 0,
    http_reached: int = 0,
) -> dict:
    """Final sidecar `coverage` block — listing completeness + enrich coverage.

    `apiTotalNum` is the ground truth for how big the card should be: the
    browserless page-1 probe is preferred over the Chromium figure because the
    browser path can truncate its own sweeps and therefore under-report its own
    total. `enriched`/`enrichedPct` expose the second half of the "no granular
    data, no markets" symptom — a fixture can be listed yet still ship with
    odds/stats None when the enrichment budget stops the pass.

    [2026-09-19] Two corrections to how the ratio is reported, both caught by a
    live integration check that produced `coveragePct: 102.0`:

      * `eventsForDate` is recomputed from `events` (the MERGED card), not
        inherited from `browser_coverage`. The browser's figure describes only
        the Chromium source, so keeping it here made the block self-
        contradictory — it reported 50 events next to a ratio computed from 260.
      * `coveragePct` is CLAMPED to 100. `apiTotalNum` counts only the primary
        sweep's query, while the merged card unions three sweeps with different
        windows (todayGames / upcoming / 3-day), so the raw ratio can legitimately
        exceed 1.0. A "102% coverage" reading is nonsense to a human reading the
        data-health line, so the metric is defined as a floor-of-completeness
        indicator: 100 means the API's own total for its primary query was met.
    """
    coverage: dict = dict(browser_coverage or {})
    coverage["httpMergedEvents"] = http_events
    coverage["eventsForDate"] = len(events)
    enriched = sum(
        1 for e in events
        if isinstance(e, dict) and (e.get("odds") is not None or e.get("stats") is not None)
    )
    coverage["enriched"] = enriched
    coverage["enrichedPct"] = (
        round(100.0 * enriched / len(events), 1) if events else None
    )
    if http_total and http_total > (coverage.get("apiTotalNum") or 0):
        coverage["apiTotalNum"] = http_total
    api_total = coverage.get("apiTotalNum") or 0
    coverage["coveragePct"] = (
        min(100.0, round(100.0 * len(events) / api_total, 1)) if api_total else None
    )
    # [2026-11-03 zero-fixture outage] Additive: how many listing pages the
    # browserless sweep actually walked, plus the single retryability verdict
    # built on it. `eventsForDate` alone cannot tell a dead socket from an
    # empty day; these can.
    #
    # `pages` in `browser_coverage` counts Chromium pages that PARSED (the sweep
    # only appends a payload once it is a dict), so it is a valid "the source
    # answered" signal — and the only one available when
    # ORACLE_SPORTYBET_HTTP_MERGE=off skips the browserless sweep.
    browser_pages = int((browser_coverage or {}).get("pages") or 0)
    coverage["httpPages"] = http_pages
    coverage["httpPagesReached"] = http_reached
    coverage["acquisitionStatus"] = acquisition_status(
        bool(events), http_pages, api_total, http_reached, browser_pages
    )
    return coverage


# ── Main ──────────────────────────────────────────────────────────────────────

def run_acquisition(
    date_str: str,
    quiet: bool = False,
    no_playwright: bool = False,
    dry_run: bool = False,
    capture_network: bool = False,
) -> tuple[list[str], list[dict]]:
    """Run the full fixture-list + SportyBet sidecar acquisition for one date.

    Extracted from main() (no behavior change) so tools/acquire_daily.py can
    import and call this directly instead of forking a second `scrape_fixtures.py`
    process — cache/sidecar writes stay byte-identical to the original CLI path.
    Returns (merged_cache_lines, enriched_sportybet_events). The events list is
    empty only when both the Chromium crawl and the browserless listing net
    (ORACLE_SPORTYBET_HTTP_MERGE, default on) yield nothing — no_playwright no
    longer implies an empty sidecar, because the listing net needs no browser.
    """
    t_other_start = time.perf_counter()
    # DNS bootstrap FIRST (idempotent): heals local-resolver outages (e.g.
    # www.sportybet.com getaddrinfo-failed all day 2026-09-04) via public DNS
    # for the plain-HTTP path; the Chromium path gets host-resolver-rules in
    # run_playwright_scrapers below.
    dns_bootstrap.ensure(["www.sportybet.com"])
    espn_fixtures      = ESPNScraper().fetch_all(date_str)
    sky_fixtures       = SkySportsScraper().fetch(date_str)
    livescore_fixtures = LiveScoreScraper().fetch(date_str)
    t_other = time.perf_counter() - t_other_start

    if no_playwright:
        pw_fixtures, sportybet_events, sb_coverage = [], [], {}
        pw_ran = False
        t_playwright = 0.0
    else:
        t_pw_start = time.perf_counter()
        pw_fixtures, sportybet_events, sb_coverage = asyncio.run(
            run_playwright_scrapers(date_str, capture_network=capture_network)
        )
        t_playwright = time.perf_counter() - t_pw_start
        pw_ran = HAS_PLAYWRIGHT

    # [2026-09-19] Browserless completeness net. The Chromium crawl was silently
    # truncating the slate (108 events vs API totalNum≈347 on 2026-09-19), and it
    # is the only path the sidecar previously had. fetch_sportybet_api's
    # fetch_listing pages from page 1 by EVENT count over the same sweeps, is
    # disk-cached + rate-limited and heals its own DNS — so a partial browser
    # card is topped up here and a card can now be produced with no browser at
    # all. Union, browser rows first (they win on a key collision).
    # ORACLE_SPORTYBET_HTTP_MERGE=off restores the old single-path behaviour.
    http_merge_on = os.environ.get(
        "ORACLE_SPORTYBET_HTTP_MERGE", "on"
    ).strip().lower() != "off"
    http_events: list[dict] = []
    http_total = 0
    http_pages = 0
    http_reached = 0
    if http_merge_on:
        t_http_start = time.perf_counter()
        http_events, http_total, http_pages, http_reached = _sportybet_http_listing_events(
            date_str, quiet=quiet
        )
        t_http = time.perf_counter() - t_http_start
        browser_n = len(sportybet_events)
        sportybet_events = merge_sportybet_events(sportybet_events, http_events)
        if not quiet:
            print(
                f"[timing] sportybet_http_listing={t_http:.1f}s "
                f"(browser={browser_n} http={len(http_events)} merged={len(sportybet_events)})",
                flush=True,
            )
    elif not quiet:
        print("[sportybet-http] skipped (ORACLE_SPORTYBET_HTTP_MERGE=off)", flush=True)

    all_new = espn_fixtures + sky_fixtures + livescore_fixtures + pw_fixtures
    existing = read_cache()
    merged, added = merge_and_dedup(existing, all_new)

    # [2026-09-19] Bound the append-only cache. Pruning happens AFTER the merge
    # (so a fresh row can never be pruned by its own run) and BEFORE any write /
    # dry-run output, so the reported line count is what the file will hold.
    # Existing rows only — see the retention block above for why this is a
    # hygiene fix, not a correctness one. ORACLE_FIXTURE_CACHE_RETENTION_DAYS=0
    # restores the old unbounded behaviour.
    keep_days = cache_retention_days()
    merged, pruned = prune_cache_lines(merged, date_str, keep_days)

    if not quiet:
        print(
            f"[scrape] {len(merged)} fixtures ({added} new) — "
            f"espn:{len(espn_fixtures)} sky:{len(sky_fixtures)} "
            f"livescore:{len(livescore_fixtures)} pw:{len(pw_fixtures)} "
            f"existing:{len(existing)}"
            + (
                f" pruned:{pruned} (retention {keep_days}d)"
                if pruned or keep_days else " retention:off"
            )
        )
        print(
            f"[timing] non_playwright={t_other:.1f}s playwright_crawl={t_playwright:.1f}s",
            flush=True,
        )

    if dry_run:
        for line in merged:
            sys.stdout.buffer.write((line + "\n").encode("utf-8"))
        return merged, sportybet_events

    write_cache(merged)
    # [2026-09-19] The sidecar is no longer gated on Playwright having run: the
    # browserless listing can produce a complete card with no browser, which is
    # the 2026-09-04 outage class (www.sportybet.com unresolvable for Chromium →
    # 0 events → no card → nothing adjudicable).
    if sportybet_events:
        print(f"[enrich] enriching {len(sportybet_events)} SportyBet fixtures with odds+stats …", flush=True)
        t_enrich_start = time.perf_counter()
        sportybet_events = enrich_sportybet_events(sportybet_events, date=date_str)
        t_enrich = time.perf_counter() - t_enrich_start
        print(f"[timing] enrichment={t_enrich:.1f}s ({len(sportybet_events)} fixtures)", flush=True)
    elif pw_ran and not quiet:
        print(
            "[enrich] no SportyBet fixtures — writing empty sidecar (honest fail-open)",
            flush=True,
        )
    if pw_ran or sportybet_events or http_events:
        write_sportybet_sidecar(
            date_str,
            sportybet_events,
            coverage=sidecar_coverage_block(
                sportybet_events,
                sb_coverage,
                http_total,
                len(http_events),
                http_pages,
                http_reached,
            ),
        )
    return merged, sportybet_events


def main() -> None:
    parser = argparse.ArgumentParser(description="Scrape today's football fixtures")
    parser.add_argument("--date", default=None, help="YYYY-MM-DD (default: UTC today)")
    parser.add_argument("--dry-run", action="store_true", help="Print without writing")
    parser.add_argument("--quiet", action="store_true", help="Suppress output")
    parser.add_argument("--no-playwright", action="store_true",
                        help="Skip all Playwright scrapers (faster, ESPN+Sky+BBC only; "
                             "the SportyBet sidecar still comes from the browserless "
                             "listing net)")
    parser.add_argument("--capture-network", action="store_true",
                        help="P1: log every JSON API response to "
                             ".tmp/api_discovery/network_log_{ts}.jsonl for "
                             "llm_fallback.py map endpoint discovery")
    parser.add_argument("--enrich-missing", action="store_true",
                        help="Top-up pass: enrich only the un-enriched events already in the "
                             "live sidecar and merge them back (never shrinks the file)")
    parser.add_argument("--out", default=None,
                        help="Sidecar JSON path (default .tmp/fixtures/sportybet_today.json; "
                             "env ORACLE_SIDECAR_PATH is equivalent). today.txt is written "
                             "next to it.")
    args = parser.parse_args()
    apply_sidecar_override(args.out)

    # [2026-10-22] The WAT business day, not the UTC day: at 00:05 WAT the UTC
    # date is still yesterday, and keying the scrape off UTC made the 00:05 chain
    # acquire the outgoing card into the wrong `dt=` (see `_wat_today`).
    date_str = args.date or _wat_today()
    if args.enrich_missing:
        enrich_missing_only(date_str)
        return
    run_acquisition(date_str, quiet=args.quiet, no_playwright=args.no_playwright,
                    dry_run=args.dry_run, capture_network=args.capture_network)


if __name__ == "__main__":
    main()
