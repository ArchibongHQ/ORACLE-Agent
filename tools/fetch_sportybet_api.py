#!/usr/bin/env python3
"""fetch_sportybet_api.py — P2 RSS-P3 hybrid direct-API client.

THE STRUCTURAL FIX for the 2026-09-04 outage class: a second path to the
daily card that needs NO browser and no single-host dependence.

  2026-09-04: www.sportybet.com was DNS-dead in this env all day → the
  Chromium listing scrape produced 0 events and no card could be delivered.
  This tool fetches the SAME factsCenter endpoints the browser page calls
  (pcUpcomingEvents listing sweeps + factsCenter/event odds + gismo stats)
  via plain HTTP, so the card survives when either (a) the browser path
  breaks or (b) DNS needs the public-resolver heal (tools/dns_bootstrap.py
  is applied FIRST — verified live 2026-09-04: local resolver FAILED ->
  public-DNS answered, then the API returned HTTP 200 with 346 events).

Hybrid transport (per the RSS-P3 plan):
  1. curl_cffi TLS-impersonation when the package is installed (best
     CloudFront compatibility), else
  2. requests (always present in this env), else urllib — permanent fallback.
Every response is rate-limited (shared min-interval) and disk-cached
(.tmp/api_cache/, TTL) so re-runs are cheap and gentle on SportyBet.

Pipeline (mirrors the browser card byte-shape):
  listing sweeps (3 sweeps, paginated) -> _sportybet_event_to_record (the
  SAME parser the Chromium path uses) -> date filter + dedupe ->
  enrich_sportybet_events (odds + B-0 stats via gismo/factsCenter) ->
  write_sportybet_sidecar.

Usage:
  python tools/fetch_sportybet_api.py                  # today, full card
  python tools/fetch_sportybet_api.py --date 2026-09-04
  python tools/fetch_sportybet_api.py --listing-only   # no per-fixture enrich
  python tools/fetch_sportybet_api.py --no-cache --cache-ttl 60
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import threading
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import dns_bootstrap  # MUST run before any HTTP — heals local-resolver outages

HOSTS = ["www.sportybet.com", "stats.fn.sportradar.com"]
_MIN_INTERVAL = 0.4  # seconds between ANY two API hits (be polite)
_rate_lock = threading.Lock()
_last_hit = [0.0]

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
_HEADERS = {
    "User-Agent": _UA,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-GB,en;q=0.9",
    "Referer": "https://www.sportybet.com/ng/sport/football/today",
    "Origin": "https://www.sportybet.com",
}

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_DIR = os.path.join(ROOT, ".tmp", "api_cache")

try:  # hybrid transport tier 1: curl_cffi (TLS fingerprint impersonation)
    from curl_cffi import requests as _cffi_requests  # type: ignore
    HAS_CURL_CFFI = True
except ImportError:
    _cffi_requests = None
    HAS_CURL_CFFI = False

try:  # tier 2: requests
    import requests as _requests
    HAS_REQUESTS = True
except ImportError:
    _requests = None
    HAS_REQUESTS = False

# tier 3: urllib — permanent fallback, always available
import urllib.request


def _rate_limit() -> None:
    with _rate_lock:
        now = time.monotonic()
        wait = _MIN_INTERVAL - (now - _last_hit[0])
        if wait > 0:
            time.sleep(wait)
        _last_hit[0] = time.monotonic()


def _cache_path(url: str) -> str:
    return os.path.join(CACHE_DIR, hashlib.sha256(url.encode()).hexdigest() + ".json")


def api_get_json(url: str, timeout: float = 20.0, use_cache: bool = True,
                 cache_ttl: float = 300.0) -> dict:
    """GET a JSON API url through the hybrid transport, rate-limited + cached.
    Raises on non-200/parse failure (honest failure — caller decides)."""
    cp = _cache_path(url)
    if use_cache and os.path.exists(cp):
        try:
            with open(cp, "r", encoding="utf-8") as f:
                blob = json.load(f)
            if time.time() - blob.get("_t", 0) < cache_ttl:
                return blob.get("data", {})
        except (OSError, ValueError):
            pass

    _rate_limit()
    body = None
    if HAS_CURL_CFFI:
        try:
            r = _cffi_requests.get(url, headers=_HEADERS, timeout=timeout,
                                   impersonate="chrome")
            if r.status_code == 200:
                body = r.text
        except Exception:
            body = None  # fall through to tier 2
    if body is None and HAS_REQUESTS:
        r = _requests.get(url, headers=_HEADERS, timeout=timeout)
        r.raise_for_status()
        body = r.text
    elif body is None:
        req = urllib.request.Request(url, headers=_HEADERS)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")

    data = json.loads(body)
    if use_cache:
        os.makedirs(CACHE_DIR, exist_ok=True)
        try:
            with open(cp, "w", encoding="utf-8") as f:
                json.dump({"_t": time.time(), "url": url, "data": data}, f)
        except OSError:
            pass
    return data


def fetch_listing(date_str: str, use_cache: bool = True,
                  cache_ttl: float = 300.0,
                  with_telemetry: bool = False):
    """Run the 3 pcUpcomingEvents sweeps (todayGames + upcoming + 3-day),
    paginate each from PAGE 1 by EVENT count, parse with the SAME record
    builder the Chromium path uses, filter to date_str, dedupe.

    [2026-09-19] Pagination is now driven by the shared pure helpers in
    scrape_fixtures (sportybet_next_page / sportybet_max_pages /
    sportybet_listing_total / sportybet_page_event_count /
    sportybet_parse_listing_pages) instead of an inline `range(1, 11)` +
    event-count compare, so this browserless path and the Chromium sweep can
    never disagree about how big the card is again — that divergence is what
    silently shipped 108-of-347 on 2026-09-19.

    Returns sidecar events, or (events, telemetry) when with_telemetry=True —
    the telemetry is the honest listing-coverage evidence the sidecar
    `coverage` block / data-health line consumes. Existing callers
    (fetch_card, refresher_odds_delta, scrape_fixtures) keep the list return.
    """
    import scrape_fixtures as sf

    # Idempotent DNS heal — fetch_listing may be library-called (refresher_odds_delta)
    dns_bootstrap.ensure(HOSTS)

    sweeps = [sf.SportyBetScraper.API_BASE, sf.SportyBetScraper.API_BASE_UPCOMING,
              sf.SportyBetScraper.API_BASE_3DAY]
    api_pages: list[dict] = []
    api_total = 0  # primary sweep's totalNum — the ground truth for today's card
    # [2026-11-03 zero-fixture outage] Successful HTTP page READS, including the
    # empty page that legitimately ends a sweep. `pages_fetched` cannot do this
    # job: it only counts pages that carried events, so a genuinely empty day
    # (page 1 answers with zero tournaments) looks identical to a dead socket.
    # Kept as its own counter so the pagination arithmetic is untouched.
    pages_reached = 0
    for sweep_idx, sweep in enumerate(sweeps):
        fetched_events = 0
        pages_fetched = 0
        sweep_total = 0  # per-sweep: the three sweeps have DIFFERENT totals,
        # so one sweep's totalNum must never bound another sweep's walk.
        while True:
            next_page = sf.sportybet_next_page(sweep_total, fetched_events, pages_fetched)
            if next_page is None:
                break
            url = (sweep.format(page=next_page)
                   + f"&_t={int(time.time() * 1000)}")
            try:
                data = api_get_json(url, use_cache=use_cache, cache_ttl=cache_ttl)
            except Exception as exc:
                _warn(f"listing sweep page {next_page}: {exc}")
                break
            pages_reached += 1  # the source answered, whatever it answered
            page_events = sf.sportybet_page_event_count(data)
            if page_events == 0:
                # Empty page (or no tournaments at all) ends this sweep — the
                # same "break on an empty tournaments list" rule as before.
                break
            api_pages.append(data)
            pages_fetched += 1
            fetched_events += page_events
            if not sweep_total:
                sweep_total = sf.sportybet_listing_total(data)
                if sweep_idx == 0 and not api_total:
                    api_total = sweep_total
            if sweep_total > 0 and fetched_events >= sweep_total:
                break
            if sweep_total <= 0 and fetched_events < pages_fetched * sf.SPORTYBET_PAGE_SIZE:
                break  # short page with no totalNum → the API has run out
            time.sleep(1.0)  # pagination pacing on top of the rate limiter

    if with_telemetry:
        records, telemetry = sf.sportybet_parse_listing_pages(api_pages, date_str)
        # [2026-11-03] Additive: transport reach, distinct from `pages` (which
        # counts only pages that carried events).
        telemetry["pagesReached"] = pages_reached
        return records, telemetry

    seen: set[tuple[str, str, str]] = set()
    events: list[dict] = []
    for api_data in api_pages:
        for tournament in (api_data.get("data", {}) or {}).get("tournaments", []):
            league = tournament.get("name", "Football")
            league_id = str(tournament.get("id") or "")
            for ev in tournament.get("events", []):
                record = sf._sportybet_event_to_record(ev, league, league_id)
                if record and record["kickoff_utc"][:10] == date_str:
                    key = (record["home"], record["away"], record["kickoff_utc"])
                    if key in seen:
                        continue
                    seen.add(key)
                    events.append(record)
    return events


def _warn(msg: str) -> None:
    print(f"[fetch-api] WARN: {msg}", file=sys.stderr, flush=True)


# ── [2026-09-05 Phase 7] Integration endpoints (shapes verified against the
#    real captured payloads in .tmp/api_discovery/sportybet_endpoint_map.json,
#    2026-09-04 capture). Every fetcher is FAIL-OPEN (None/[] on any failure)
#    — endpoint data is never a blocker for the card. ─────────────────────────
BANNED_EVENTS_URL = "https://www.sportybet.com/api/ng/factsCenter/banned/events"
POPULAR_SPORT_LIST_URL = (
    "https://www.sportybet.com/api/ng/factsCenter/popularAndSportList?sportId=sr:sport:1"
)
OUTRIGHT_EVENTS_URL = "https://www.sportybet.com/api/ng/factsCenter/outrightEvents?sportId=sr:sport:1"
ODDS_KEY_URL = (
    "https://www.sportybet.com/api/ng/factsCenter/flexiblebet/v2/getOddsKey?product=3"
)
CUTBET_URL = "https://www.sportybet.com/api/ng/orders/config/cutbet"

BANNED_TTL = 900.0              # 15 min — the banned set moves intraday
LEAGUE_CACHE_TTL = 7 * 86400.0  # weekly — the tournament taxonomy is stable
OUTRIGHT_TTL = 7 * 86400.0      # weekly per plan (league-strength prior)
ODDS_KEY_TTL = 86400.0
CUTBET_TTL = 86400.0

ENDPOINT_MAP_PATH = os.path.join(ROOT, ".tmp", "api_discovery", "sportybet_endpoint_map.json")


def fetch_banned_events(use_cache: bool = True,
                        cache_ttl: float = BANNED_TTL) -> list[str]:
    """SportyBet's banned/events list — eventIds barred from coupon activity.
    data is a flat list of 'sr:match:...' ids (verified shape). [] on failure."""
    try:
        resp = api_get_json(BANNED_EVENTS_URL, use_cache=use_cache, cache_ttl=cache_ttl)
        data = resp.get("data") if isinstance(resp, dict) else None
        if isinstance(data, list):
            return [str(x) for x in data if x]
    except Exception as exc:
        _warn(f"banned/events fetch failed (fail-open): {exc}")
    return []


def fetch_league_cache(use_cache: bool = True,
                       cache_ttl: float = LEAGUE_CACHE_TTL) -> dict:
    """The leagueId cache: Football tournament name → 'sr:tournament:{id}'.
    Source: popularAndSportList's sportList→categories→tournaments taxonomy
    (the only endpoint that exposes the full league tree without paging).
    First name wins; nameless tournaments are skipped. {} on failure."""
    try:
        resp = api_get_json(POPULAR_SPORT_LIST_URL, use_cache=use_cache,
                            cache_ttl=cache_ttl)
        data = (resp or {}).get("data") if isinstance(resp, dict) else None
        sports = data.get("sportList") if isinstance(data, dict) else None
        out: dict = {}
        for sport in sports or []:
            if not isinstance(sport, dict):
                continue
            for cat in sport.get("categories") or []:
                if not isinstance(cat, dict):
                    continue
                for t in cat.get("tournaments") or []:
                    if not isinstance(t, dict):
                        continue
                    name = (t.get("name") or "").strip()
                    tid = t.get("id")
                    if name and tid and name not in out:
                        out[name] = str(tid)
        return out
    except Exception as exc:
        _warn(f"popularAndSportList fetch failed (fail-open): {exc}")
    return {}


def fetch_odds_keys(use_cache: bool = True,
                    cache_ttl: float = ODDS_KEY_TTL) -> Optional[dict]:
    """getOddsKey — the flexible-bet odds-multiplier table (oddsKeys keyed by
    selection count) + flexibleMinOdds. None on failure."""
    try:
        resp = api_get_json(ODDS_KEY_URL, use_cache=use_cache, cache_ttl=cache_ttl)
        data = (resp or {}).get("data") if isinstance(resp, dict) else None
        if isinstance(data, dict) and data.get("oddsKeys") is not None:
            return data
    except Exception as exc:
        _warn(f"getOddsKey fetch failed (fail-open): {exc}")
    return None


def fetch_cutbet_config(use_cache: bool = True,
                        cache_ttl: float = CUTBET_TTL) -> Optional[dict]:
    """cutbet availability config (low-priority note; verified shape
    {"isAvailable":bool,"data":{...}}). None on failure."""
    try:
        resp = api_get_json(CUTBET_URL, use_cache=use_cache, cache_ttl=cache_ttl)
        if isinstance(resp, dict):
            return {"isAvailable": bool(resp.get("isAvailable")),
                    "data": resp.get("data") or {}}
    except Exception as exc:
        _warn(f"cutbet config fetch failed (fail-open): {exc}")
    return None


def fetch_outright_events(use_cache: bool = True,
                          cache_ttl: float = OUTRIGHT_TTL) -> list[dict]:
    """outrightEvents — season-long winner markets. A league carrying outright
    markets is a strong/major league (the prior), and each entry carries the
    oddsBoost honesty flag. Verified shape: data[].sport.category.tournament
    .{name,id} + data[].oddsBoost + data[].banned. [] on failure."""
    try:
        resp = api_get_json(OUTRIGHT_EVENTS_URL, use_cache=use_cache,
                            cache_ttl=cache_ttl)
        data = (resp or {}).get("data") if isinstance(resp, dict) else None
        if isinstance(data, list):
            return [x for x in data if isinstance(x, dict)]
    except Exception as exc:
        _warn(f"outrightEvents fetch failed (fail-open): {exc}")
    return []


def build_outright_prior(entries: list) -> dict:
    """Derive the weekly league-strength prior + oddsBoost honesty flag from
    raw outrightEvents entries. Honest: derived ONLY from returned fields."""
    leagues: list = []
    odds_boost = 0
    for e in entries:
        t = ((((e.get("sport") or {}).get("category") or {}).get("tournament")) or {})
        name = (t.get("name") or "").strip()
        if name and name not in leagues:
            leagues.append(name)
        if e.get("oddsBoost") is True:
            odds_boost += 1
    return {
        "leagues": sorted(leagues),
        "leagueCount": len(leagues),
        "oddsBoostCount": odds_boost,
        "entryCount": len(entries),
    }


def merge_endpoint_map(records: list, map_path: str = ENDPOINT_MAP_PATH) -> dict:
    """Deterministically merge enrichment-capture records into
    sportybet_endpoint_map.json (the llm_fallback.map artifact). Query strings
    collapse to a {query} placeholder; existing templates only bump hits; new
    templates append with a p7-enrichment-capture verification block. Never
    drops existing entries; a malformed map degrades to a fresh one."""
    agg: dict = {}
    for rec in records:
        url = str(rec.get("url") or "")
        if not url:
            continue
        base, _, qs = url.partition("?")
        template = base + ("{query}" if qs else "")
        e = agg.setdefault(template, {"hits": 0, "sampleBody": str(rec.get("body") or "")})
        e["hits"] += 1
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        with open(map_path, "r", encoding="utf-8") as f:
            existing = json.load(f)
        if not isinstance(existing, dict):
            existing = {}
    except (OSError, ValueError):
        existing = {}
    endpoints = existing.get("endpoints")
    if not isinstance(endpoints, list):
        endpoints = []
        existing["endpoints"] = endpoints
        existing.setdefault("generator", "llm_fallback.map")
    by_url = {e.get("urlTemplate"): e for e in endpoints if isinstance(e, dict)}
    added = updated = 0
    for template, agg_e in agg.items():
        hit = by_url.get(template)
        if hit is not None:
            hit["hits"] = int(hit.get("hits") or 0) + agg_e["hits"]
            updated += 1
        else:
            new_e = {
                "urlTemplate": template,
                "hits": agg_e["hits"],
                "shapeVariants": 1,
                "shapeStable": True,
                "sampleBody": agg_e["sampleBody"][:100_000],
                "needsLLM": False,
                "verification": {
                    "field": "endpoint",
                    "source": "p7-enrichment-capture",
                    "retrievedUtc": now,
                    "value": template,
                    "status": "Verified",
                },
            }
            endpoints.append(new_e)
            by_url[template] = new_e
            added += 1
    existing["phase7EnrichmentCapture"] = {
        "mergedAt": now, "added": added, "updated": updated, "records": len(records),
    }
    os.makedirs(os.path.dirname(map_path), exist_ok=True)
    with open(map_path, "w", encoding="utf-8") as f:
        json.dump(existing, f, ensure_ascii=False, indent=2)
    return {"added": added, "updated": updated, "records": len(records)}


class _EnrichmentCapture:
    """Sink + jsonl writer installed around an enrichment run. Records mirror
    the P1 browser-capture shape ({ts,status,contentType,url,body}) so the
    same tooling reads both."""

    def __init__(self, max_body: int = 2_000_000) -> None:
        self.records: list = []
        self.max_body = max_body
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        self.path = os.path.join(ROOT, ".tmp", "api_discovery",
                                 f"network_log_enrich_{ts}.jsonl")
        os.makedirs(os.path.dirname(self.path), exist_ok=True)

    def sink(self, url: str, payload: dict) -> None:
        try:
            body = json.dumps(payload, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            body = str(payload)
        if len(body) > self.max_body:
            body = body[: self.max_body]
        rec = {
            "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "status": 200,
            "contentType": "application/json",
            "url": url,
            "body": body,
        }
        self.records.append(rec)
        try:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def install(self) -> None:
        import scrape_fixtures as sf
        sf.set_enrichment_capture_sink(self.sink)

    def uninstall(self) -> None:
        import scrape_fixtures as sf
        sf.set_enrichment_capture_sink(None)


def _write_json_artifact(path: str, payload: dict) -> bool:
    """Best-effort artifact write — False (never raise) when unwritable."""
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        return True
    except OSError:
        return False


def fetch_card(date_str: str, listing_only: bool = False, use_cache: bool = True,
               cache_ttl: float = 300.0, write_sidecar: bool = True,
               capture_enrichment: bool = False, enrich_limit: int = 0) -> dict:
    """Full direct-API card for one date. Returns a summary dict (honest).

    [2026-09-05 Phase 7] Also pulls the integration endpoints (all fail-open)
    and writes their artifacts:
      .tmp/banned_events_{date}.json  — the banned/events gate input
      .tmp/feeds/league_cache.json    — leagueId cache for the fixture feed
      .tmp/outright_prior.json        — weekly league-strength prior + oddsBoost
    With capture_enrichment=True the per-fixture enrichment runs on at most
    enrich_limit events with a response sink installed, and the seen
    factsCenter/event + gismo responses are merged into the endpoint map.
    Capture mode NEVER writes the sidecar (a --limit-N enrich would be a
    truncated card — mapping runs are dedicated, not card runs)."""
    t0 = time.perf_counter()
    events = fetch_listing(date_str, use_cache=use_cache, cache_ttl=cache_ttl)
    summary = {"date": date_str, "transport": "curl_cffi" if HAS_CURL_CFFI
               else ("requests" if HAS_REQUESTS else "urllib"),
               "listingEvents": len(events), "enriched": 0,
               "sidecarWritten": False, "dnsOverrides": dns_bootstrap.chromium_args() is not None}

    # Phase 7 integration endpoints — each independent and fail-open.
    banned = fetch_banned_events(use_cache=use_cache)
    summary["bannedCount"] = len(banned)
    if banned:
        summary["bannedArtifact"] = _write_json_artifact(
            os.path.join(ROOT, ".tmp", f"banned_events_{date_str}.json"),
            {"date": date_str, "fetchedAt": datetime.now(timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"), "source": BANNED_EVENTS_URL,
             "eventIds": banned},
        )
    league_cache = fetch_league_cache(use_cache=use_cache)
    summary["leagueCacheSize"] = len(league_cache)
    if league_cache:
        _write_json_artifact(
            os.path.join(ROOT, ".tmp", "feeds", "league_cache.json"),
            {"generatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
             "leagues": league_cache},
        )
    prior = build_outright_prior(fetch_outright_events(use_cache=use_cache))
    if prior["entryCount"]:
        _write_json_artifact(
            os.path.join(ROOT, ".tmp", "outright_prior.json"),
            {**prior, "generatedAt": datetime.now(timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"), "ttl": "weekly"},
        )
    summary["outrightLeagueCount"] = prior["leagueCount"]
    summary["oddsBoostEntries"] = prior["oddsBoostCount"]
    summary["oddsKeys"] = bool(fetch_odds_keys(use_cache=use_cache))
    summary["cutbet"] = (fetch_cutbet_config(use_cache=use_cache) or {}).get("isAvailable")

    if events and not listing_only:
        import scrape_fixtures as sf
        if capture_enrichment:
            # Dedicated mapping run: bounded subset + response sink, NO sidecar.
            subset = events[:enrich_limit] if enrich_limit > 0 else events
            cap = _EnrichmentCapture()
            cap.install()
            try:
                sf.enrich_sportybet_events(subset, date=date_str)
            finally:
                cap.uninstall()
            summary["enrichCapture"] = {
                "logPath": cap.path, "records": len(cap.records),
                **merge_endpoint_map(cap.records),
            }
        else:
            events = sf.enrich_sportybet_events(events, date=date_str)
            summary["enriched"] = len(events)
            if write_sidecar:
                sf.write_sportybet_sidecar(date_str, events)
                summary["sidecarWritten"] = True
    elif events and listing_only and write_sidecar:
        import scrape_fixtures as sf
        sf.write_sportybet_sidecar(date_str, events)
        summary["sidecarWritten"] = True

    summary["seconds"] = round(time.perf_counter() - t0, 1)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(
        description="P2 direct-API SportyBet card (no browser, DNS-healed)")
    parser.add_argument("--date", default=None, help="YYYY-MM-DD (default: UTC today)")
    parser.add_argument("--listing-only", action="store_true",
                        help="Skip per-fixture odds/stats enrichment")
    parser.add_argument("--no-write", action="store_true",
                        help="Do not write the sidecar (report only)")
    parser.add_argument("--no-cache", action="store_true", help="Bypass the disk cache")
    parser.add_argument("--cache-ttl", type=float, default=300.0,
                        help="Cache TTL seconds (default 300)")
    parser.add_argument("--capture-enrichment", action="store_true",
                        help="[Phase 7] Log factsCenter/event + gismo responses during "
                             "enrichment and merge them into the endpoint map "
                             "(mapping run only — never writes the sidecar)")
    parser.add_argument("--limit", type=int, default=2,
                        help="[Phase 7] Events to enrich in --capture-enrichment mode (default 2)")
    args = parser.parse_args()

    # DNS heal FIRST — the whole point of this client (verified 2026-09-04).
    overrides = dns_bootstrap.ensure(HOSTS)
    if not overrides:
        print("[fetch-api] local DNS fine for all hosts — no overrides needed")

    date_str = args.date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    summary = fetch_card(date_str, listing_only=args.listing_only,
                         use_cache=not args.no_cache, cache_ttl=args.cache_ttl,
                         write_sidecar=not (args.no_write or args.capture_enrichment),
                         capture_enrichment=args.capture_enrichment,
                         enrich_limit=args.limit)
    print(json.dumps(summary, indent=2))
    if summary["listingEvents"] == 0:
        print("[fetch-api] 0 listing events — honest empty card (nothing fabricated)")
        sys.exit(2)


if __name__ == "__main__":
    main()
