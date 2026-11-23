"""enrich_news.py — per-team news + stats ensemble (Perplexity Sonar, Google AI
Mode, RSS, FotMob, Transfermarkt, Sofascore).

Runs against the day's UNIQUE teams (not per fixture-pair) — injury/suspension/
lineup/motivation/travel signal is team-level and opponent-independent, so this
avoids redundant queries and matches the `news` table's team_slug-keyed schema
(tools/daily_store.py). Reads the day's teams from the `fixtures` lake partition
that tools/acquire_daily.py just wrote — never re-scrapes fixtures itself.

Six source rows per team (additive — one source failing degrades to a skip, not
a block):
  - source="perplexity" — direct structured JSON, same prompt/shape as
    packages/llm/src/callNewsIntel.ts's buildPrompt/callSonar, reworded to a single
    team with no opponent framing (injuries/suspensions/lineup are opponent-
    independent). summary = short joined digest; raw_json = full structured object
    + citations. Falls back to swarm_dispatch.llm_extract_fallback (Kimi -> Haiku
    via Claude Code) when Sonar's response can't be JSON-fence-parsed.
  - source="google_ai"  — Playwright scrape of Google "AI Mode" (reuses
    tools/scrape_google_ai.py's browser/context helpers, one shared context for
    the whole batch — mirrors scrape_fixtures.run_playwright_scrapers). No LLM
    reshape step (Phase A scope, no new Python->Gemini dependency): summary is the
    raw scraped answer text (truncated); raw_json is the full scrape result. The
    engine's existing softContext consumers already read free-text news items, so
    unstructured prose is acceptable input here.
  - source="rss_news" — free, no-auth, no-anti-bot headline scan across BBC Sport
    Football, Sky Sports Football, and The Athletic's football RSS feeds (ESPN's
    RSS endpoints return an empty 202 bot-mitigation response — confirmed dead,
    excluded; see oracle_site_probe_findings memory). Plain stdlib XML parse, no
    Playwright. Per-team match: any feed item whose title/description contains the
    team name (case-insensitive substring) is attached as a headline. The Athletic
    is soft-paywalled — RSS only exposes headline+teaser text, never full article
    body, and this stays that way by design (no login/paywall-bypass attempted).
  - source="transfermarkt" — free, plain HTTP (tools/scrape_transfermarkt_live.py),
    squad list + per-player market value. Genuinely zero browser footprint, uses
    swarm_dispatch's thin-HTTP cap (8 local Windows / unbounded VPS).
  - source="fotmob" — free, Playwright headless response-interception
    (tools/fetch_fotmob.py) — plain HTTP 401s on FotMob's crypto-signed
    X-Fm-Req header, so a real browser computing it correctly is required.
    Uses swarm_dispatch's browser-page cap (4 local Windows / unbounded VPS).
  - source="sofascore" — free, Playwright NON-headless (tools/fetch_sofascore.py)
    — this is the one site in this codebase where headless itself fails a
    TLS/JS fingerprint check, not just the usual ORB-blocked-request issue.
    Needs a real display; degrades to no rows (not a crash) on a VPS without a
    virtual display (Xvfb) configured. Uses the same browser-page cap as FotMob.

Perplexity is COST-GATED by default (owner decision 2026-06-21): only teams in a
priority league or with high market depth (mirrors ORACLE_PRIORITY_LEAGUES +
the marketCount>=40 saturation point in packages/runtime/src/selectFixtures.ts)
get a Perplexity call by default — this keeps spend roughly flat vs. today's
~30-80/day analysis-time cap (newsIntel.ts MAX_JOBS), just moved earlier. Google AI
Mode, RSS, Transfermarkt, FotMob, and Sofascore are all free and always run for
the full slate. Use --perplexity-full-slate to lift the Perplexity gate, or
--no-perplexity / --limit to control cost further.

Usage:
    python tools/enrich_news.py --date 2026-06-21
    python tools/enrich_news.py --date 2026-06-21 --no-perplexity   # skip paid Sonar
    python tools/enrich_news.py --date 2026-06-21 --perplexity-full-slate
    python tools/enrich_news.py --date 2026-06-21 --limit 5         # cap teams (cost control)
    python tools/enrich_news.py --date 2026-06-21 --no-rss          # skip RSS headline scan
    python tools/enrich_news.py --date 2026-06-21 --no-fotmob --no-sofascore  # plain-HTTP sources only
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import threading
import time as _time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional

from defusedxml import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))

import daily_store as ds
import scrape_google_ai as sgai
import swarm_dispatch as _swarm
import fetch_fotmob as _fotmob
import fetch_sofascore as _sofascore
import scrape_transfermarkt_live as _transfermarkt

ROOT = Path(__file__).resolve().parent.parent

PERPLEXITY_ENDPOINT = "https://api.perplexity.ai/chat/completions"
PERPLEXITY_MODELS = ["sonar-pro", "sonar"]
MIN_CONFIDENCE = 0.4
PERPLEXITY_PACE = 0.5  # seconds between calls — gentle, paid API

# Keep in sync with ORACLE_PRIORITY_LEAGUES in packages/runtime/src/selectFixtures.ts
PRIORITY_LEAGUES: frozenset[str] = frozenset({
    # Europe top flights
    "Premier League", "Championship", "La Liga", "Bundesliga", "Serie A",
    "Ligue 1", "Eredivisie", "Primeira Liga", "Belgian Pro League",
    "Scottish Premiership", "Urvalsdeild", "Eliteserien", "Swiss Super League",
    "Danish Superliga",
    # Europe lower divisions
    "2. Bundesliga", "Eerste Divisie", "OBOS-ligaen", "Swedish Division 1",
    "Swedish Division 2", "Danish 1. Division",
    "Regionalliga Bayern", "Regionalliga Nord", "Regionalliga Nordost",
    "Regionalliga Südwest", "Regionalliga West",
    # Asia / Oceania / Middle East
    "NPL Queensland", "NPL New South Wales", "NPL Victoria",
    "Singapore Premier League", "Malaysia Super League", "Qatar Stars League",
    # Americas
    "MLS", "USL League Two", "Bolivia Primera Division", "Liga MX",
    # Cups
    "Faroe Islands Cup", "Lithuanian Cup", "Estonian Cup",
    # Continental / global
    "Champions League", "Europa League", "Conference League",
    "J League", "FIFA World Cup",
})
# Mirrors the marketCount saturation point in selectFixtures.ts scoreFixture()
# (Math.min(marketCount, 40) / 40) — used here as the "high market depth" bar for
# non-priority-league teams to still qualify for a paid Perplexity call.
HIGH_MARKET_DEPTH = 18

SYSTEM_PROMPT = (
    "You are a football pre-match intelligence researcher. Search current sources "
    "for team news within 48 hours of this team's next match. Report ONLY confirmed, "
    "sourced facts — never speculate. Return ONLY valid JSON, no markdown."
)

_GOOGLE_AI_MODE = "https://www.google.com/search?udm=50&q={q}"

# Football-specific RSS feeds confirmed live 2026-06-28 (see oracle_site_probe_findings
# memory). ESPN's RSS endpoints return an empty 202 bot-mitigation response — excluded.
# The Athletic is soft-paywalled: RSS exposes headline+teaser only, never full article
# body — that limitation is inherent to the feed, not a bypass we're avoiding.
# FootballCritic returns 403 without a browser UA — wired in _DEDICATED_NEWS_FEEDS so
# it uses _RSS_HDR (same Chrome UA the others use); confirmed 200 with UA 2026-06-28.
# Olé Internacional follows a 301 redirect — urllib.request handles this natively.
_RSS_FEEDS: dict[str, str] = {
    "bbc_sport": "http://feeds.bbci.co.uk/sport/football/rss.xml",
    "sky_sports": "https://www.skysports.com/rss/0,20514,11095,00.xml",
    "the_athletic": "https://theathletic.com/football/?rss",
    "guardian_football": "https://www.theguardian.com/football/rss",
    "ole_internacional": "http://www.ole.com.ar/rss/futbol-internacional/",
}

# [NEWS-A 2026-09-04] Additional free no-auth RSS/API feeds so RSS runs for the full
# slate even when paid/anti-bot sources are unavailable. FootyStats has no first-class
# RSS; the endpoints below expose plain-XML headline feeds (best-effort — any
# unreachable feed degrades to [] inside _fetch_rss, never blocks). Goal.com and
# ESPN FC are included but may be bot-mitigated (ESPN RSS historically returns an
# empty 202); failures are silent per the additive-source convention.
_DEDICATED_NEWS_FEEDS: dict[str, str] = {
    "onefootball": "https://onefootball.com/en/rss",
    "evening_standard": "https://www.standard.co.uk/sport/football/rss",
    "footballcritic": "https://www.footballcritic.com/rss",
    "goal": "https://www.goal.com/en/feeds/edition/103579",
    "espn_fc": "http://www.espn.com/espn/rss/news",
    "footystats_news": "https://www.footystats.org/news/rss.xml",
}
_RSS_HDR = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    )
}

# [NEWS-A 2026-09-04] Per-source wall-clock bounds so a single hung source (or an
# absent/broken browser) can NEVER block the (incremental) lake partition write —
# the 2026-09 root cause was enrich_news.py being killed by the worker's 900000ms
# DEFAULT_PYTHON_TIMEOUT_MS before its single terminal ds.write_table() ran, leaving
# the news partition empty/absent since 08-31. RSS always runs first and is written
# incrementally so the news table is ALWAYS populated for the day.
_RSS_SOURCE_BUDGET_S = 60         # all RSS feeds combined
_GOOGLE_BUDGET_S = 180            # Google AI Mode browser batch
_FOTMOB_BUDGET_S = 300            # FotMob browser batch
_SOFASCORE_BUDGET_S = 300         # Sofascore NON-headless browser batch
_TRANSFERMARKT_BUDGET_S = 240     # plain-HTTP squad swarm


async def _run_browser_bounded(
    team_names: list[str],
    date_str: str,
    quiet: bool,
    team_leagues: Optional[dict[str, str]] = None,
) -> dict[str, dict]:
    """Run Google AI + FotMob + Sofascore on ONE event loop, each bounded by its
    own wall-clock budget. A missing/unhealthy browser or a hung site degrades
    that source to {} (its handlers already catch per-team failures) — never blocks
    the loop from reaching the incremental lake write.

    [2026-09-23 Q1 id-join] team_leagues + date_str now reach the FotMob batch:
    the previous bare `fetch_fotmob_batch(team_names)` call left tier-1 resolving
    against TODAY regardless of the enrichment date and made tier-2 league
    harvest impossible (`if team_leagues and unresolved`), so the tiered resolver
    (32021ba) was dead from the news path."""
    # [2026-10-03] Each batch fills a dict WE own, so a budget timeout keeps the
    # teams already scraped. wait_for used to cancel the batch and drop its
    # private result dict — every source logged teams_matched:0 on every run
    # because no batch ever finishes a 400-1,400-team slate inside its budget.
    out: dict[str, dict] = {"google": {}, "fotmob": {}, "sofascore": {}}
    try:
        await asyncio.wait_for(
            _fetch_google_ai_batch(team_names, date_str, out=out["google"]),
            timeout=_GOOGLE_BUDGET_S,
        )
    except Exception as exc:
        if not quiet:
            print(f"[enrich_news] google_ai bounded-timeout/failed ({type(exc).__name__}, "
                  f"kept {len(out['google'])} partial): {exc}", file=sys.stderr)
    try:
        await asyncio.wait_for(
            _fotmob.fetch_fotmob_batch(
                team_names, date=date_str, team_leagues=team_leagues or {}, out=out["fotmob"]
            ),
            timeout=_FOTMOB_BUDGET_S,
        )
    except Exception as exc:
        if not quiet:
            print(f"[enrich_news] fotmob bounded-timeout/failed ({type(exc).__name__}, "
                  f"kept {len(out['fotmob'])} partial): {exc}", file=sys.stderr)
    try:
        await asyncio.wait_for(
            _sofascore.fetch_sofascore_batch(team_names, out=out["sofascore"]),
            timeout=_SOFASCORE_BUDGET_S,
        )
    except Exception as exc:
        if not quiet:
            print(f"[enrich_news] sofascore bounded-timeout/failed ({type(exc).__name__}, "
                  f"kept {len(out['sofascore'])} partial): {exc}", file=sys.stderr)
    return out


def _bounded_sync(fn, timeout_s: float, default: dict) -> dict:
    """Run a sync callable on a daemon thread with a wall-clock bound. Returns
    `default` (fail-degraded) if it does not finish inside timeout_s — used for
    plain-HTTP sources (Transfermarkt swarm), never for browser/Playwright work."""
    box: dict = {"done": False, "value": default}

    def _run() -> None:
        try:
            box["value"] = fn() or default
        except Exception:
            box["value"] = default
        finally:
            box["done"] = True

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    t.join(timeout_s)
    if box.get("done"):
        return box.get("value") or default
    return default


def _write_news(date_str: str, rows: list[dict]) -> None:
    """Incremental lake writer — REPLACES the daily news partition with the rows
    built so far (daily_store.write_table semantics), so any downstream kill (worker
    timeout, crash) still leaves a valid, current partition on disk instead of the
    single-terminal-write loss seen 08-31..09-04. Never raises."""
    try:
        ds.write_table("news", date_str, rows)
    except Exception as exc:
        import sys as _sys
        print(f"[enrich_news] incremental news write failed: {exc}", file=_sys.stderr)

# [NEWS-A 2026-09-04] Per-source wall-clock bounds so a single hung source (or a
# absent/broken browser) can NEVER block the (incremental) lake partition write —
# the 2026-09 root cause was enrich_news.py timing out (900000ms worker cap) before
# the single terminal ds.write_table() ran, leaving the news partition empty/absent
# since 08-31. Every browser/network source is bounded; RSS always runs first and is
# written incrementally so the news table is ALWAYS populated for the day.
_RSS_SOURCE_BUDGET_S = 60          # all RSS feeds combined
_GOOGLE_BUDGET_S = 180             # Google AI Mode browser batch
_FOTMOB_BUDGET_S = 300             # FotMob browser batch
_SOFASCORE_BUDGET_S = 300          # Sofascore NON-headless browser batch
_TRANSFERMARKT_BUDGET_S = 240      # plain-HTTP squad swarm




def _load_env() -> dict[str, str]:
    """Mirror tools/fetch_lineups.py's manual .env loader (no python-dotenv dep)."""
    env: dict[str, str] = {}
    env_path = ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                k, _, v = line.partition("=")
                env[k.strip()] = v.strip().strip('"').strip("'")
    if "PERPLEXITY_API_KEY" in os.environ:
        env["PERPLEXITY_API_KEY"] = os.environ["PERPLEXITY_API_KEY"]
    if "KIMI_API_KEY" in os.environ:
        env["KIMI_API_KEY"] = os.environ["KIMI_API_KEY"]
    return env


def slug(team: str) -> str:
    out = [ch if ch.isalnum() else "_" for ch in team.lower().strip()]
    s = "".join(out)
    while "__" in s:
        s = s.replace("__", "_")
    return s.strip("_")


def _teams_from_sidecar(date_str: str) -> list[tuple[str, Optional[str], int]]:
    """[2026-09-20 B1] Sidecar fallback for the enrichment team universe.
    The 09-20 zero-match day was an ORDERING race, not a join failure: a
    back-online re-acquisition can rewrite the lake `fixtures` partition
    (empty or partial) exactly while runNewsEnrichment is between its
    `ds.read_table("fixtures", ...)` and its per-source passes — every source
    then logs teams_matched:0/0 and the news partition ships as rows:0 even
    though the sidecar had 300 events. The sidecar JSON is written by the
    SAME acquire run and is always date-consistent (`date` field checked), so
    it is a safe team-universe fallback. Pure best-effort: unreadable/missing
    sidecar returns [] and the lake read stands alone."""
    # The scraper sidecar (scrape_fixtures SPORTYBET_SIDECAR_PATH) — enrich_news
    # always runs with cwd=repo-root (runPythonScript's cwd: ROOT), so the
    # relative path is stable.
    p = os.path.join(".tmp", "fixtures", "sportybet_today.json")
    try:
        with open(p, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        if raw.get("date") != date_str or not isinstance(raw.get("events"), list):
            return []
    except (OSError, ValueError):
        return []
    out: list[tuple[str, Optional[str], int]] = []
    seen: set[str] = set()
    for ev in raw["events"]:
        for side in ("home", "away"):
            name = ev.get(side)
            if not name or not isinstance(name, str) or name in seen:
                continue
            seen.add(name)
            mc = ev.get("marketCount") or 0
            if not isinstance(mc, int) or mc < 0:
                mc = 0
            out.append((name, ev.get("league"), mc))
    return out


def teams_for_date(date_str: str) -> list[tuple[str, Optional[str], int]]:
    """Unique (team, league, market_count) for today's slate. Primary source:
    the lake `fixtures` partition. [2026-09-20 B1] Falls back to the scraper
    sidecar when the lake partition is empty/absent — the empty-lake window
    during a back-online re-acquisition previously zeroed the whole enrichment
    run (teams:0 rows:0) even though the sidecar held the full slate."""
    fixtures = ds.read_table("fixtures", date_str)
    by_team: dict[str, tuple[Optional[str], int]] = {}
    for fx in fixtures:
        for side in ("home", "away"):
            name = fx.get(side)
            if not name:
                continue
            league = fx.get("league")
            mc = fx.get("market_count") or 0
            prev = by_team.get(name)
            if prev is None:
                by_team[name] = (league, mc)
            elif mc > prev[1]:
                by_team[name] = (prev[0] or league, mc)
    if by_team:
        return [(name, league, mc) for name, (league, mc) in by_team.items()]
    return _teams_from_sidecar(date_str)


def is_perplexity_eligible(league: Optional[str], market_count: int) -> bool:
    if league and league in PRIORITY_LEAGUES:
        return True
    return market_count >= HIGH_MARKET_DEPTH


def _build_prompt(team: str, date_str: str) -> str:
    return f"""Find confirmed pre-match team news for: {team}, ahead of their next match on or after {date_str}.
Report only facts confirmed by reputable sources.
Return ONLY this JSON shape (news_v2 structured schema):
{{
  "items": [
    {{
      "side": "home",
      "category": "injury",
      "polarity": "negative",
      "player": "<player full name, when a specific player is the subject>",
      "entity": "{team}",
      "claimedAtUtc": "<ISO 8601 timestamp of the claim>",
      "source": "<named source, e.g. BBC Sport>",
      "sourceDateUtc": "<ISO 8601 publication date of the source>",
      "summary": "<one-line summary of the claim>",
      "tags": ["injured", "ruled-out"],
      "verified": false
    }}
  ],
  "confidence": 0.0
}}
side: "home" for this team ("away" only if the item concerns the opponent,
"both" only if it changes both teams).
category: one of injury|suspension|lineup|tactics|squad|confidence|context|other.
polarity: positive (player available/returning), negative (unavailable/doubt),
neutral otherwise.
sourceDateUtc: MANDATORY for every item — Gate 2 discards undated claims.
NEVER guess or invent sourceDateUtc/claimedAtUtc: use the ACTUAL publication
date shown by the source. If the publication date is not visible, omit the
field — an omitted date is discarded honestly by the engine, a guessed date
would be trusted.
Items older than 48h before the match: include them with their TRUE date (the
engine's Gate 2 applies the 48-hour rule itself) — do not silently drop the
context and do not backdate or forward-date to make them pass.
verified: true ONLY when a second independent source corroborates the claim;
otherwise leave false. Never mark an item verified on a single source.
Exclude transfer rumours, contract news, and unrelated club news that does not
affect the upcoming match.
confidence: 0.0 if no relevant news found, up to 1.0 if multiple confirmed
reports. An empty items array is fine."""


def _call_sonar(model: str, api_key: str, prompt: str) -> Optional[dict]:
    body = json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0,
    }).encode("utf-8")
    req = urllib.request.Request(
        PERPLEXITY_ENDPOINT,
        data=body,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except Exception:
        return None


def fetch_perplexity(team: str, date_str: str, api_key: str, kimi_api_key: str = "") -> Optional[dict]:
    """Structured per-team news via Perplexity Sonar. None on failure/low confidence.
    If Sonar's response comes back but the expected JSON shape can't be parsed
    out of it (Sonar wrapped it in prose, changed its fence style, etc.), falls
    back to the swarm's Kimi-then-Haiku LLM extractor on that same raw content
    before giving up — a resilience layer over the deterministic parse, not a
    replacement for it (see tools/swarm_dispatch.py)."""
    prompt = _build_prompt(team, date_str)
    for model in PERPLEXITY_MODELS:
        data = _call_sonar(model, api_key, prompt)
        if not data:
            continue
        choices = data.get("choices") or []
        content = (choices[0].get("message", {}) if choices else {}).get("content")
        if not content:
            continue
        cleaned = content.replace("```json", "").replace("```", "").strip()
        start, end = cleaned.find("{"), cleaned.rfind("}")
        obj: Optional[dict] = None
        if start != -1 and end != -1:
            try:
                obj = json.loads(cleaned[start:end + 1])
            except ValueError:
                obj = None
        if obj is None:
            obj = _swarm.llm_extract_fallback(
                content,
                '{"injuries": [string], "suspensions": [string], "lineupHints": [string], '
                '"motivationFlags": [string], "travelFlags": [string], "confidence": float}',
                kimi_api_key,
            )
        if obj is None:
            continue
        try:
            confidence = max(0.0, min(1.0, float(obj.get("confidence", 0) or 0)))
        except (TypeError, ValueError):
            confidence = 0.0
        if confidence < MIN_CONFIDENCE:
            return None
        return {
            "items": obj.get("items") or [],
            "injuries": obj.get("injuries") or [],
            "suspensions": obj.get("suspensions") or [],
            "lineupHints": obj.get("lineupHints") or [],
            "motivationFlags": obj.get("motivationFlags") or [],
            "travelFlags": obj.get("travelFlags") or [],
            "confidence": confidence,
            "sources": (data.get("citations") or [])[:10],
            "model": f"perplexity-{model}",
        }
    return None


async def _fetch_google_ai_batch(
    teams: list[str], date_str: str, max_workers: Optional[int] = None, out: Optional[dict] = None
) -> dict[str, dict]:
    """One shared browser context, bounded concurrency — mirrors
    scrape_fixtures.run_playwright_scrapers' pattern instead of launching a fresh
    browser per team (which would be far slower for a whole-slate batch). Cap
    comes from swarm_dispatch.browser_swarm_max_workers (capped at 4 on local
    Windows — these are real Chromium pages, not thin HTTP workers; see that
    function's docstring for the 2026-06-23 BSOD incident this distinction
    fixes), effectively unbounded on a VPS (ORACLE_IS_VPS=true)."""
    # [2026-10-03] `out` may be a caller-owned dict so a budget timeout keeps
    # what finished (wait_for/_bounded_sync used to discard every partial result).
    out = {} if out is None else out
    if not sgai.HAS_PLAYWRIGHT or not teams:
        return out

    cap = max_workers if max_workers is not None else _swarm.browser_swarm_max_workers(len(teams))

    async with sgai.async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True, args=sgai._launch_args())
        ctx = await browser.new_context(
            user_agent=sgai._CHROME_UA,
            viewport={"width": 1280, "height": 900},
            locale="en-GB",
            extra_http_headers={"Accept-Language": "en-GB,en;q=0.9"},
        )
        await ctx.add_init_script(
            "Object.defineProperty(navigator,'webdriver',{get:()=>undefined})"
        )
        sem = asyncio.Semaphore(cap)

        async def _one(team: str) -> None:
            async with sem:
                query = f"{team} team news injuries suspensions lineup {date_str}"
                url = _GOOGLE_AI_MODE.format(q=urllib.parse.quote_plus(query))
                try:
                    result = await sgai._scrape_url(ctx, url, 4000)
                    if result and result.get("text"):
                        out[team] = result
                except Exception:
                    pass

        await asyncio.gather(*(_one(t) for t in teams))
        await browser.close()
    return out


def _fetch_rss(url: str) -> list[dict]:
    """Fetch + parse one RSS 2.0 feed into [{title, link, pubDate, description}].
    Any failure (network, malformed XML) degrades to [] — never raises, mirrors
    the rest of this module's additive-source failure behaviour."""
    try:
        req = urllib.request.Request(url, headers=_RSS_HDR)
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read()
        root = ET.fromstring(raw)
        items: list[dict] = []
        for item in root.iter("item"):
            items.append({
                "title": (item.findtext("title") or "").strip(),
                "link": (item.findtext("link") or "").strip(),
                "pubDate": (item.findtext("pubDate") or "").strip(),
                "description": (item.findtext("description") or "").strip(),
            })
        return items
    except Exception:
        return []


def _fetch_all_rss_feeds(out: Optional[dict] = None) -> dict[str, list[dict]]:
    """One fetch per feed for the whole batch (not per-team) — feeds are
    slate-wide, matching against team name happens client-side per team.
    [2026-10-03] `out` may be caller-owned: 5 feeds x 15s timeout exceeds the
    60s _RSS_SOURCE_BUDGET_S, and a budget expiry used to discard the feeds
    that HAD loaded (rss feeds:0/5 on 10-03)."""
    out = {} if out is None else out
    for source_name, url in _RSS_FEEDS.items():
        items = _fetch_rss(url)
        if items:
            out[source_name] = items
    return out


#: [2026-11-23 Issue 10] Generic club-form tokens ignored at either end of a
#: team name ("Brentford FC" matches a "Brentford" headline). Not an alias map.
_CLUB_AFFIXES = {"fc", "afc", "cf", "sc", "ac"}
#: Items dropped because their text still held U+FFFD after decoding (logged).
RSS_FFFD_DROPPED: set[str] = set()


def _fold(text: str) -> str:
    """Lower-case, strip diacritics, non-alphanumerics -> single spaces, padded."""
    import unicodedata

    s = unicodedata.normalize("NFKD", text.lower())
    s = "".join(ch if ch.isalnum() else " " for ch in s if not unicodedata.combining(ch))
    return f" {' '.join(s.split())} "


#: [review P2, 23 Nov] Headlines use short club names SportyBet never does. Key = the folded name
#: without a generic club token; value = extra forms a headline may use. MIRRORED in
#: packages/runtime/src/newsRelevance.ts (CLUB_SHORT_NAMES) - change both together.
_CLUB_SHORT_NAMES = {
    "wolverhampton wanderers": ["wolves"],
    "tottenham hotspur": ["tottenham", "spurs"],
    "manchester united": ["man utd", "man united"],
    "manchester city": ["man city"],
    "brighton hove albion": ["brighton"],
    "newcastle united": ["newcastle"],
    "west ham united": ["west ham"],
    "leeds united": ["leeds"],
    "paris saint germain": ["psg"],
    "bayern munchen": ["bayern munich", "bayern"],
    "bayern munich": ["bayern"],
    "internazionale": ["inter milan"],
    "inter": ["inter milan"],
    "atletico madrid": ["atletico"],
}
#: A single-word core that names MORE than one club ("AC Milan" -> "milan" would match "Inter Milan
#: sign striker"): such a core is never used on its own, only the full name is.
_AMBIGUOUS_CORES = {"milan", "united", "city", "real", "sporting", "athletic", "inter", "rovers", "town"}


def team_name_forms(team: str) -> list[str]:
    """Folded name forms to look for: the full name, the name without a leading/trailing
    generic club token (unless that leaves one ambiguous word), and known short names."""
    words = _fold(team).split()
    forms = {" ".join(words)}
    core = list(words)
    while core and core[0] in _CLUB_AFFIXES:
        core = core[1:]
    while core and core[-1] in _CLUB_AFFIXES:
        core = core[:-1]
    if core and not (len(core) == 1 and core[0] in _AMBIGUOUS_CORES):
        forms.add(" ".join(core))
    forms.update(_CLUB_SHORT_NAMES.get(" ".join(core), []))
    return [f for f in forms if f]


def title_names_team(title: str, team: str) -> bool:
    """[2026-11-23 Issue 10, owner: STRICT title-only] True only when the team's
    name appears in the headline TITLE as whole words (case- and
    diacritics-insensitive). The teaser/description is ignored on purpose:
    precision over recall, news is context only."""
    hay = _fold(title or "")
    return any(f" {form} " in hay for form in team_name_forms(team))


def _rss_headlines_for_team(team: str, feeds: dict[str, list[dict]]) -> list[dict]:
    """Headline items across all fetched feeds whose TITLE names `team`
    (title_names_team). Items whose text still holds U+FFFD are dropped and
    counted in RSS_FFFD_DROPPED."""
    hits: list[dict] = []
    for source_name, items in feeds.items():
        for it in items:
            if "�" in f"{it.get('title', '')}{it.get('description', '')}":
                RSS_FFFD_DROPPED.add(f"{source_name}:{it.get('link') or it.get('title')}")
                continue
            if title_names_team(it.get("title", ""), team):
                hits.append({**it, "source": source_name})
    return hits


def _summary_from_structured(obj: dict) -> str:
    parts: list[str] = []
    for key in ("injuries", "suspensions", "lineupHints", "motivationFlags", "travelFlags"):
        parts.extend(obj.get(key) or [])
    # news_v2 structured items: one-line digest per item
    for it in obj.get("items") or []:
        if isinstance(it, dict):
            who = it.get("player") or it.get("entity") or ""
            cat = it.get("category") or "news"
            pol = it.get("polarity") or ""
            summ = it.get("summary") or ""
            parts.append(f"{who} [{cat}/{pol}] {summ}".strip())
    return " | ".join(parts)[:1000] if parts else "no confirmed news"


def _summary_from_fotmob(captured: dict) -> str:
    """captured is {api_url: parsed_json} — heterogeneous by design (see
    fetch_fotmob.py). Best-effort: surface whatever counts are present rather
    than assume a fixed shape, since which endpoints fire depends on what the
    team page itself requests."""
    parts: list[str] = []
    for payload in captured.values():
        if isinstance(payload, dict) and isinstance(payload.get("data"), list):
            parts.append(f"{len(payload['data'])} items")
    return f"FotMob: {', '.join(parts)}" if parts else "FotMob: data captured"


def _summary_from_transfermarkt(result: dict) -> str:
    squad = result.get("squad") or []
    values = [s["market_value"] for s in squad if s.get("market_value")]
    return f"Transfermarkt squad: {len(squad)} players, {len(values)} with market value"


def _summary_from_sofascore(result: dict) -> str:
    stats = result.get("stats") or {}
    return f"Sofascore: {len(stats)} stat streams captured"


def enrich(
    date_str: str,
    use_perplexity: bool = True,
    perplexity_full_slate: bool = False,
    use_google: bool = True,
    use_rss: bool = True,
    use_fotmob: bool = True,
    use_transfermarkt: bool = True,
    use_sofascore: bool = True,
    use_dedicated_news: bool = True,
    limit: Optional[int] = None,
    quiet: bool = False,
) -> list[dict]:
    env = _load_env()
    api_key = env.get("PERPLEXITY_API_KEY", "")
    kimi_api_key = env.get("KIMI_API_KEY", "")
    # [2026-10-03] Deepest markets first: no per-source budget covers a full
    # 1,000+ team slate, so the teams that finish should be the ones that matter.
    teams = sorted(teams_for_date(date_str), key=lambda t: -(t[2] or 0))
    if limit is not None:
        teams = teams[:limit]
    team_names = [t[0] for t in teams]

    # [NEWS-A 2026-09-04] Machine-health gate is now ADVISORY ONLY (deprecated as a
    # hard dependency per owner mandate): a failed gate no longer disables Google AI
    # / FotMob / Sofascore — those sources run for the FULL slate and fail-degraded
    # to {} when the browser/display is genuinely unavailable. Every source is
    # wall-clock bounded (_run_browser_bounded/_bounded_sync) and the lake partition
    # is written incrementally, so a hung source can never again leave the news
    # table empty (the 08-31..09-04 dry-news root cause).
    browser_ok, browser_reason = _swarm.browser_workload_health_gate()
    if not browser_ok and not quiet:
        print(
            f"[enrich_news] browser-swarm health gate advisory — {browser_reason}; "
            "browser sources still run (fail-degraded), bounded per source",
            file=sys.stderr,
        )
    elif not quiet:
        print(f"[enrich_news] browser-swarm health gate ok — {browser_reason}", flush=True)

    scraped_at = ds.utc_now_stamp()
    rows: list[dict] = []

    # RSS headline scan (BBC / Sky / Athletic / Guardian / Olé) — free, no auth,
    # ALWAYS runs first for the full slate and is written to the lake immediately:
    # even if every later source hangs/dies, today's news partition exists.
    if use_rss:
        feeds_live: dict = {}
        _bounded_sync(lambda: _fetch_all_rss_feeds(feeds_live), _RSS_SOURCE_BUDGET_S, {})
        feeds = dict(feeds_live)
        rss_hits = 0
        for team in team_names:
            headlines = _rss_headlines_for_team(team, feeds)
            if not headlines:
                continue
            rss_hits += 1
            rows.append({
                "dt": date_str, "team_slug": slug(team), "source": "rss_news",
                "summary": " | ".join(h["title"] for h in headlines)[:1000],
                "raw_json": json.dumps(headlines, ensure_ascii=False),
                "scraped_at": scraped_at,
            })
        if not quiet:
            print(
                f"[enrich_news] rss feeds:{len(feeds)}/{len(_RSS_FEEDS)} teams_matched:{rss_hits} "
                f"fffd_dropped:{len(RSS_FFFD_DROPPED)}",
                flush=True,
            )
        # FIRST incremental lake write — guarantees the partition exists.
        if rows:
            _write_news(date_str, rows)

    # Dedicated lineup/squad-news feeds (OneFootball, Evening Standard, FootyStats,
    # Goal, ESPN FC) — free, no-auth RSS, one fetch per feed for the whole slate,
    # matched per team. Written under their OWN source name so newsIntel.ts routes
    # them (OneFootball→lineup, others→news). A dead feed degrades to no rows,
    # never blocks. [NEWS-A 2026-09-04] added FootyStats/Goal/ESPN-FC feeds.
    if use_dedicated_news:
        for source_name, url in _DEDICATED_NEWS_FEEDS.items():
            items = _bounded_sync(lambda u=url: _fetch_rss(u), 20, [])
            if not items:
                if not quiet:
                    print(f"[enrich_news] {source_name} feed empty/unreachable", file=sys.stderr)
                continue
            feed_map = {source_name: items}
            matched = 0
            for team in team_names:
                headlines = _rss_headlines_for_team(team, feed_map)
                if not headlines:
                    continue
                matched += 1
                rows.append({
                    "dt": date_str, "team_slug": slug(team), "source": source_name,
                    "summary": " | ".join(h["title"] for h in headlines)[:1000],
                    "raw_json": json.dumps(headlines, ensure_ascii=False),
                    "scraped_at": scraped_at,
                })
            if not quiet:
                print(f"[enrich_news] {source_name} teams_matched:{matched}/{len(team_names)}", flush=True)
        if rows:
            _write_news(date_str, rows)

    # Transfermarkt — free, plain HTTP, full slate, thin-HTTP swarm cap
    # (genuinely zero browser footprint — see scrape_transfermarkt_live.py).
    # [NEWS-A 2026-09-04] bounded by _TRANSFERMARKT_BUDGET_S (fail-degraded).
    if use_transfermarkt:
        # [2026-10-03] shared dict + snapshot: on budget expiry _bounded_sync
        # returned {} and threw away every finished team (0/1357 on 10-03).
        tm_live: dict = {}
        _bounded_sync(
            lambda: _transfermarkt.fetch_transfermarkt_batch(
                team_names, out=tm_live, budget_s=_TRANSFERMARKT_BUDGET_S - 5
            ),
            _TRANSFERMARKT_BUDGET_S, {},
        )
        tm_results = dict(tm_live)
        for team, result in tm_results.items():
            rows.append({
                "dt": date_str, "team_slug": slug(team), "source": "transfermarkt",
                "summary": _summary_from_transfermarkt(result),
                "raw_json": json.dumps(result, ensure_ascii=False),
                "scraped_at": scraped_at,
            })
        if not quiet:
            print(f"[enrich_news] transfermarkt teams_matched:{len(tm_results)}/{len(team_names)}", flush=True)

    # [NEWS-A 2026-09-04] Google AI + FotMob + Sofascore — ONE bounded event loop,
    # each with its own budget. These run for the FULL slate whenever their flags
    # allow (the old health-gate hard-skip is gone); a missing browser or hung site
    # degrades that source to {} instead of disabling it or blocking the lake write.
    browser_results: dict[str, dict] = {"google": {}, "fotmob": {}, "sofascore": {}}
    if use_google or use_fotmob or use_sofascore:
        try:
            # [2026-09-23 Q1 id-join] leagues were available all along in the
            # teams_for_date tuples — without them tier-2 never fired and the
            # bare call pinned tier-1 to today instead of date_str.
            team_leagues = {name: league for name, league, _mc in teams if league}
            browser_results = asyncio.run(
                _run_browser_bounded(team_names, date_str, quiet, team_leagues)
            )
        except Exception as exc:
            if not quiet:
                print(f"[enrich_news] browser batch failed: {exc}", file=sys.stderr)

    if use_google:
        for team, scraped in (browser_results.get("google") or {}).items():
            rows.append({
                "dt": date_str, "team_slug": slug(team), "source": "google_ai",
                "summary": (scraped.get("text") or "")[:1000],
                "raw_json": json.dumps(scraped, ensure_ascii=False),
                "scraped_at": scraped_at,
            })
        if not quiet:
            g = browser_results.get("google") or {}
            print(f"[enrich_news] google_ai teams_matched:{len(g)}/{len(team_names)}", flush=True)

    if use_fotmob:
        for team, result in (browser_results.get("fotmob") or {}).items():
            rows.append({
                "dt": date_str, "team_slug": slug(team), "source": "fotmob",
                "summary": _summary_from_fotmob(result),
                "raw_json": json.dumps(result, ensure_ascii=False),
                "scraped_at": scraped_at,
            })
        if not quiet:
            fm = browser_results.get("fotmob") or {}
            print(f"[enrich_news] fotmob teams_matched:{len(fm)}/{len(team_names)}", flush=True)

    if use_sofascore:
        for team, result in (browser_results.get("sofascore") or {}).items():
            rows.append({
                "dt": date_str, "team_slug": slug(team), "source": "sofascore",
                "summary": _summary_from_sofascore(result),
                "raw_json": json.dumps(result, ensure_ascii=False),
                "scraped_at": scraped_at,
            })
        if not quiet:
            sf = browser_results.get("sofascore") or {}
            print(f"[enrich_news] sofascore teams_matched:{len(sf)}/{len(team_names)}", flush=True)
        if rows:
            _write_news(date_str, rows)

    # Perplexity — paid, cost-gated to priority leagues / high market depth by default.
    # [NEWS-A 2026-09-04] DEPRECATED as a hard dependency: a missing
    # PERPLEXITY_API_KEY no longer degrades the run (the free RSS/FootyStats/
    # FotMob/Sofascore/Transfermarkt sources above already ran and were written
    # incrementally) — it is logged as informational only.
    if use_perplexity and api_key:
        eligible = [
            (team, league, mc) for team, league, mc in teams
            if perplexity_full_slate or is_perplexity_eligible(league, mc)
        ]
        for i, (team, _league, _mc) in enumerate(eligible):
            structured = fetch_perplexity(team, date_str, api_key, kimi_api_key)
            if i > 0:
                _time.sleep(PERPLEXITY_PACE)
            if structured:
                rows.append({
                    "dt": date_str, "team_slug": slug(team), "source": "perplexity",
                    "summary": _summary_from_structured(structured),
                    "raw_json": json.dumps(structured, ensure_ascii=False),
                    "scraped_at": scraped_at,
                })
        if not quiet:
            print(f"[enrich_news] perplexity eligible:{len(eligible)}/{len(teams)} teams", flush=True)
    elif use_perplexity and not api_key and not quiet:
        print(
            "[enrich_news] PERPLEXITY_API_KEY not set — paid Sonar tier skipped "
            "(informational; free RSS/FootyStats/FotMob/Sofascore already enriched + written)",
            file=sys.stderr,
        )

    # Final incremental write (covers the perplexity rows added above; earlier
    # source groups were already written as they completed).
    _write_news(date_str, rows)
    if not quiet:
        print(f"[enrich_news] teams:{len(teams)} rows:{len(rows)}", flush=True)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="ORACLE per-team news ensemble -> Parquet lake")
    parser.add_argument("--date", default=None, help="YYYY-MM-DD (default: UTC today)")
    parser.add_argument("--no-perplexity", action="store_true", help="Skip the paid Perplexity Sonar call entirely")
    parser.add_argument("--perplexity-full-slate", action="store_true",
                        help="Lift the priority-league/market-depth cost gate — query every team")
    parser.add_argument("--no-google", action="store_true", help="Skip the free Google AI Mode scrape")
    parser.add_argument("--no-rss", action="store_true", help="Skip the free BBC/Sky/Athletic RSS headline scan")
    parser.add_argument("--no-fotmob", action="store_true", help="Skip the free FotMob stats scrape")
    parser.add_argument("--no-transfermarkt", action="store_true", help="Skip the free Transfermarkt squad/market-value scrape")
    parser.add_argument("--no-sofascore", action="store_true", help="Skip the free Sofascore stats scrape (needs a real display)")
    parser.add_argument("--no-dedicated-news", action="store_true", help="Skip the OneFootball + Evening Standard lineup/squad-news feeds")
    parser.add_argument("--limit", type=int, default=None, help="Cap the number of teams processed (cost control)")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    date_str = args.date or ds.utc_today()
    rows = enrich(
        date_str,
        use_perplexity=not args.no_perplexity,
        perplexity_full_slate=args.perplexity_full_slate,
        use_google=not args.no_google,
        use_rss=not args.no_rss,
        use_fotmob=not args.no_fotmob,
        use_transfermarkt=not args.no_transfermarkt,
        use_sofascore=not args.no_sofascore,
        use_dedicated_news=not args.no_dedicated_news,
        limit=args.limit,
        quiet=args.quiet,
    )
    print(f"enriched:{len(rows)}", flush=True)


if __name__ == "__main__":
    main()
