"""fetch_fotmob.py — per-team squad/form stats via FotMob (Playwright interception).

FotMob's `/api/data/*` endpoints require a crypto-signed `X-Fm-Req` header
(added ~Oct 2024 — see oracle_market_capture_and_swarm_scope memory). Plain
unauthenticated HTTP now 401s; even the established `soccerdata` scraping
library removed FotMob support over this rather than reverse-engineer the
signature. The reliable path (verified live 2026-06-23, probe script at
.tmp/site_probes/probe_fotmob.py) is letting a REAL browser load the team page
— it computes the header correctly itself — and intercepting the resulting
`fotmob.com/api/...` JSON responses via Playwright's response listener. No
header-forging, no reverse-engineering the secret.

Team-ID resolution: FotMob has no public unauthenticated search either, so
this also goes through the browser — loads FotMob's search page for the team
name and reads the first team-result link's id out of the rendered DOM.

GPU-safety: this is a Playwright/browser-page workload (see
oracle_swarm_gpu_bsod_incident memory) — call sites MUST run this
sequentially, never fan it out concurrently with scrape_fixtures.py's or
enrich_news.py's own browser-page swarms on local Windows. One shared browser
per run() call, like scrape_google_ai.py.

Usage:
    python tools/fetch_fotmob.py --team "Arsenal"
    python tools/fetch_fotmob.py --team "Arsenal" --out .tmp/fotmob/arsenal.json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import urllib.parse
from pathlib import Path
from typing import Any, Optional

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from playwright.async_api import async_playwright, BrowserContext
    HAS_PLAYWRIGHT = True
except ImportError:
    HAS_PLAYWRIGHT = False

import scrape_google_ai as sgai

try:
    from lib.team_names import normalise_team
except ImportError:  # repo root on sys.path instead of tools/
    from tools.lib.team_names import normalise_team

ROOT = Path(__file__).resolve().parent.parent
FOTMOB_DIR = ROOT / ".tmp" / "fotmob"

SEARCH_URL = "https://www.fotmob.com/search?term={q}"


def _warn(msg: str) -> None:
    print(f"[fetch-fotmob] WARN: {msg}", file=sys.stderr)


def _norm_name(name: str) -> str:
    """Shared normaliser for resolver map keys (accent-fold, lowercase, strip
    common club suffixes). Local mirror so fetch_fotmob.py does not import
    scrape_fixtures (which pulls the full scraper module graph into every
    caller). Both map keys and lookups go through this, so matching only
    requires consistency — accent-folding additionally bridges spelling
    drift (ORACLE 'Malmo FF' vs FotMob 'Malmö FF')."""
    import unicodedata

    n = unicodedata.normalize("NFKD", name or "").lower()
    n = "".join(c for c in n if not unicodedata.combining(c))
    n = re.sub(r"[^a-z0-9 ]+", " ", n).strip()
    for token in (" fc", " cf", " sc", " ac", " afc", " if", " ik", " sk", " fk", " ff"):
        if n.endswith(token):
            n = n[: -len(token)]
    return n.strip()


def _canonical(name: str) -> str:
    """[2026-09-23 Q1 id-join] Accent-fold via _norm_name, THEN the shared
    cross-source alias table (lib.team_names) — so "Man United" and
    "Manchester United" collapse to the SAME key. Every side of an id join
    goes through this; a display-name difference across sources must never
    drop a team from the capture batch."""
    return normalise_team(_norm_name(name))


def resolve_team_ids(
    teams: list[str], id_map: dict[str, Any]
) -> dict[str, Any]:
    """[2026-09-23 Q1 id-join] Alias-aware {team: id|None} over a resolver id
    map (keys = _norm_name'd source names). Exact _norm_name key wins first
    (behaviour for consistent names is unchanged); the canonical alias index
    (first-wins on collisions — deterministic) is the fallback. A team with
    no confident match gets None — never a guessed id."""
    index: dict[str, Any] = {}
    for key, val in id_map.items():
        ck = _canonical(str(key))
        if ck and ck not in index:
            index[ck] = val
    out: dict[str, Any] = {}
    for t in teams:
        tid = id_map.get(_norm_name(t)) or index.get(_canonical(t))
        out[t] = tid
    return out


async def _resolve_team_ids_via_matches(
    ctx: BrowserContext, date: Optional[str]
) -> tuple[dict[str, str], dict[str, str]]:
    """[2026-09-10 matches-payload resolver] Load fotmob.com/matches?date=…,
    intercept /api/data/matches (the browser computes the signed X-Fm-Req),
    and return ({normalised team name: team id} for every fixture ON THAT
    DATE, {normalised league name: league id} from the same page's
    allLeagues payload — tier-2 fuel for _harvest_league_team_ids).
    `date` is YYYYMMDD (the fixture card's date; the SPA passes the page
    param through to the API verbatim — ISO dashes yield an empty len-4
    payload, live-verified 2026-09-10)."""
    page = await ctx.new_page()
    matches_payload: Optional[dict[str, Any]] = None
    leagues_payload: Optional[dict[str, Any]] = None

    async def on_response(resp: Any) -> None:
        nonlocal matches_payload, leagues_payload
        try:
            if resp.status != 200 or "json" not in resp.headers.get("content-type", ""):
                return
            if "/api/data/matches" in resp.url and matches_payload is None:
                matches_payload = json.loads(await resp.text())
            elif "/api/data/allLeagues" in resp.url and leagues_payload is None:
                leagues_payload = json.loads(await resp.text())
        except Exception:
            pass

    page.on("response", lambda r: asyncio.ensure_future(on_response(r)))
    # Pin format: YYYYMMDD (derive from either ISO or compact input).
    compact = re.sub(r"\D", "", date or "")
    try:
        url = "https://www.fotmob.com/matches" + (f"?date={compact}" if compact else "")
        await page.goto(url, wait_until="domcontentloaded", timeout=20000)
        await page.wait_for_timeout(6000)
    except Exception as exc:
        _warn(f"matches page load failed (date={date}): {exc}")
        return {}, {}
    finally:
        await page.close()

    def harvest_ids(payload: Any, cap: int = 12) -> dict[str, int]:
        out: dict[str, int] = {}

        def walk(node: Any, depth: int = 0) -> None:
            if depth > cap:
                return
            if isinstance(node, dict):
                nid, nname = node.get("id"), node.get("name")
                if isinstance(nid, int) and isinstance(nname, str):
                    key = _norm_name(nname)
                    if key and key not in out:
                        out[key] = nid
                for v in node.values():
                    walk(v, depth + 1)
            elif isinstance(node, list):
                for v in node:
                    walk(v, depth + 1)

        walk(payload)
        return out

    id_map = harvest_ids(matches_payload) if isinstance(matches_payload, dict) else {}
    if not id_map:
        _warn("no /api/data/matches team ids intercepted")

    league_map: dict[str, int] = {}
    if isinstance(leagues_payload, dict):
        # allLeagues carries ONLY league entries ({id, name, ...}) — no team
        # dicts — so every harvest hit is a league (ids seen: 42–232, 9100,
        # 9470; note team ids overlap that range, so never filter by size).
        league_map = harvest_ids(leagues_payload)
    return id_map, league_map


def _league_id_for(oracle_league: str, league_map: dict[str, int]) -> Optional[int]:
    """Match an ORACLE/SportyBet league name to a FotMob league id: exact
    normalised match first, then containment (both ≥8 chars — 'uefa champions
    league' ↔ 'champions league'), live-probed 33/63 card leagues matched
    2026-09-10. None when no confident match — never guess (a wrong league
    would silently feed wrong-team ids)."""
    key = _norm_name(oracle_league)
    if not key:
        return None
    if key in league_map:
        return league_map[key]
    for fname, fid in league_map.items():
        if len(key) >= 8 and len(fname) >= 8 and (fname in key or key in fname):
            return fid
    return None


async def _harvest_league_team_ids(
    ctx: BrowserContext, league_ids: list[int]
) -> dict[str, str]:
    """Tier-2 resolver: one page per league fires leagues?id={id} carrying the
    league's table (every team's {id, name}) — live probe 2026-09-10: six
    league pages yielded +73 previously-unresolvable team ids, one Championship
    page alone +138. Sequential navigations (GPU-safety contract)."""
    found: dict[str, str] = {}
    for lid in league_ids:
        page = await ctx.new_page()
        got: dict[str, str] = {}

        async def on_response(resp: Any, _lid: int = lid) -> None:
            try:
                if (f"leagues?id={_lid}" in resp.url and resp.status == 200
                        and "body" not in got):
                    got["body"] = await resp.text()
            except Exception:
                pass

        page.on("response", lambda r: asyncio.ensure_future(on_response(r)))
        try:
            await page.goto(f"https://www.fotmob.com/leagues/{lid}",
                            wait_until="domcontentloaded", timeout=20000)
            await page.wait_for_timeout(4000)
            if "body" in got:
                for key, nid in _harvest_pairs(json.loads(got["body"])).items():
                    found.setdefault(key, str(nid))
        except Exception as exc:
            _warn(f"league page {lid} failed: {exc}")
        finally:
            await page.close()
    return found


def _harvest_pairs(payload: Any, cap: int = 10) -> dict[str, int]:
    """Recursive {id, name}-pair walk (league tables nest deep — the
    Championship table sits ~6 levels down, live-verified)."""
    out: dict[str, int] = {}

    def walk(node: Any, depth: int = 0) -> None:
        if depth > cap:
            return
        if isinstance(node, dict):
            nid, nname = node.get("id"), node.get("name")
            if isinstance(nid, int) and isinstance(nname, str):
                key = _norm_name(nname)
                if key and key not in out:
                    out[key] = nid
            for v in node.values():
                walk(v, depth + 1)
        elif isinstance(node, list):
            for v in node:
                walk(v, depth + 1)

    walk(payload)
    return out


async def _resolve_team_id(ctx: BrowserContext, team: str) -> Optional[str]:
    """Browser-rendered FotMob search → first team result's numeric id, read
    straight off the rendered link's href (/teams/{id}/...) — no API call."""
    page = await ctx.new_page()
    try:
        url = SEARCH_URL.format(q=urllib.parse.quote_plus(team))
        await page.goto(url, wait_until="domcontentloaded", timeout=10000)
        await page.wait_for_timeout(2500)
        hrefs = await page.evaluate(
            "() => Array.from(document.querySelectorAll('a[href*=\"/teams/\"]'))"
            ".map(a => a.getAttribute('href'))"
        )
        for href in hrefs or []:
            parts = [p for p in (href or "").split("/") if p]
            if "teams" in parts:
                idx = parts.index("teams")
                if idx + 1 < len(parts) and parts[idx + 1].isdigit():
                    return parts[idx + 1]
        return None
    except Exception as exc:
        _warn(f"team-id resolve failed for {team!r}: {exc}")
        return None
    finally:
        await page.close()


async def _fetch_team_json(ctx: BrowserContext, team_id: str, team: str) -> Optional[dict[str, Any]]:
    """Load the team's overview page and intercept the JSON the browser itself
    requests from fotmob.com/api/* (correctly X-Fm-Req-signed by the browser)."""
    captured: dict[str, str] = {}

    async def _on_response(resp: Any) -> None:
        try:
            url = resp.url
            if "fotmob.com/api" in url and resp.status == 200:
                ctype = resp.headers.get("content-type", "")
                if "json" in ctype and url not in captured:
                    captured[url] = await resp.text()
        except Exception:
            pass

    page = await ctx.new_page()
    page.on("response", lambda r: asyncio.ensure_future(_on_response(r)))
    try:
        slug = team.lower().replace(" ", "-")
        url = f"https://www.fotmob.com/teams/{team_id}/overview/{slug}"
        await page.goto(url, wait_until="domcontentloaded", timeout=15000)
        await page.wait_for_timeout(4000)
        # [2026-09-09 — live-verified FotMob schema fix] The team OVERVIEW page
        # alone never fires the xG-bearing API: probing a real session showed
        # only match/tltable/tlnews/translationmapping responses (no xG-shaped
        # key anywhere → fetch_fotmob_xg 0/40). The "Team stats" TAB (*link*,
        # href /teams/{id}/stats/{slug}/teams) navigates to the stats PAGE,
        # which fires /api/data/teamseasonstats carrying the cumulative
        # ExpectedGoals(+Conceded) in tournamentStats.Goals(/GoalsAgainst) and
        # the match count on TopStats[].StatList[].MatchesPlayed. Clicking the
        # tab under multi-team batch contention timed out and the in-flight
        # navigation destroyed the page's response listener — so navigate to
        # the stats URL DIRECTLY (the browser fires the same API, and the
        # interceptor stays bound to the page across navigation). Bounded +
        # fail-open: if navigation fails, keep today's degraded capture.
        stats_url = f"https://www.fotmob.com/teams/{team_id}/stats/{slug}/teams"
        try:
            await page.goto(stats_url, wait_until="domcontentloaded", timeout=15000)
            await page.wait_for_timeout(3500)
        except Exception as nav_exc:
            _warn(f"team-stats nav failed for {team!r} (id={team_id}): {nav_exc}")
    except Exception as exc:
        _warn(f"team-page load failed for {team!r} (id={team_id}): {exc}")
    finally:
        await page.close()

    if not captured:
        return None

    parsed: dict[str, Any] = {}
    for url, body in captured.items():
        try:
            parsed[url] = json.loads(body)
        except ValueError:
            continue
    return parsed or None


async def fetch_fotmob_team(team: str) -> Optional[dict[str, Any]]:
    """Single-team fetch: launches its OWN browser. Convenient for the CLI/
    one-off case, but do NOT call this in a loop for multiple teams — each
    call is a full Chromium process. Use fetch_fotmob_batch for more than one
    team (shared browser, one page per worker, properly capped)."""
    if not HAS_PLAYWRIGHT:
        _warn("Playwright not installed — skipping FotMob")
        return None

    async with async_playwright() as pw:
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
        try:
            team_id = await _resolve_team_id(ctx, team)
            if not team_id:
                return None
            return await _fetch_team_json(ctx, team_id, team)
        finally:
            await browser.close()


async def _fetch_one_in_ctx(ctx: BrowserContext, team: str) -> Optional[dict[str, Any]]:
    team_id = await _resolve_team_id(ctx, team)
    if not team_id:
        return None
    return await _fetch_team_json(ctx, team_id, team)


async def fetch_fotmob_batch(
    teams: list[str],
    max_workers: Optional[int] = None,
    date: Optional[str] = None,
    team_leagues: Optional[dict[str, str]] = None,
    out: Optional[dict] = None,
) -> dict[str, dict[str, Any]]:
    """Multi-team fetch: ONE shared browser context, bounded concurrency via
    swarm_dispatch.browser_swarm_max_workers — mirrors enrich_news.py's
    _fetch_google_ai_batch pattern instead of one browser process per team
    (which is exactly the GPU-overload pattern that caused the 2026-06-23 BSOD
    incident, see oracle_swarm_gpu_bsod_incident memory). A team's fetch
    failure degrades to that team being absent from the result dict — never
    raises, never blocks the rest of the batch.

    [2026-09-09 — live-verified batch race fix] Team-id resolution ran
    CONCURRENTLY inside the same shared context: each _resolve_team_id opens
    its own page but the sibling workers' navigations share the context, so a
    fast team's evaluate read another team's hrefs — the probe caught
    "Manchester City" resolving to Arsenal's teamId 8456 (and returning
    Arsenal's urls as Manchester's). The batch now resolves ALL ids
    SEQUENTIALLY (one page at a time) before the bounded-parallel capture
    phase, so ids can never cross-talk.

    [2026-09-10 — matches-payload id resolution] `date` (YYYY-MM-DD) pins the
    fotmob.com/matches page whose /api/data/matches payload supplies team ids
    for that day's fixtures in ONE navigation — see
    _resolve_team_ids_via_matches. Teams absent from that payload still fall
    through to the (consent-walled, low-yield) search-page resolver."""
    # [2026-10-03] `out` may be a caller-owned dict so a budget timeout keeps
    # what finished (wait_for/_bounded_sync used to discard every partial result).
    out = {} if out is None else out
    if not HAS_PLAYWRIGHT or not teams:
        return out

    try:
        from swarm_dispatch import browser_swarm_max_workers
    except ImportError:  # repo root on sys.path instead of tools/
        from tools.swarm_dispatch import browser_swarm_max_workers

    cap = max_workers if max_workers is not None else browser_swarm_max_workers(len(teams))
    sem = asyncio.Semaphore(max(1, cap))

    async with async_playwright() as pw:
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

        # Phase 1a — [2026-09-10 tiered resolver] replaces the per-team
        # search-page navigation, which is consent-walled on this box and
        # collapses EVERY query to one featured team id (live probe: all 40
        # batch queries resolved to Arsenal 8456; the wrong-id guard dropped
        # all 40, leaving coverage 0).
        #   Tier 1: ONE page load of fotmob.com/matches?date=YYYYMMDD fires
        #     /api/data/matches for the card date carrying every fixture's
        #     {home,away}.{id,name} (plus the allLeagues payload for tier 2).
        #   Tier 2: one page per matched league fires leagues?id=… carrying
        #     that league's full table — live probe 2026-09-10: tier 1 14/389,
        #     six tier-2 pages +73, with 33/63 card leagues name-matched.
        #   Tier 3: legacy search-page resolver for the residual.
        id_map, league_map = await _resolve_team_ids_via_matches(ctx, date)
        if id_map:
            _warn(f"tier-1 matches-payload: {len(id_map)} team ids (date={date or 'today'})")

        # [2026-09-23 Q1 id-join] alias-aware: a bare _norm_name lookup dropped
        # every team whose ORACLE display name differs from FotMob's payload
        # spelling ("Man United" vs "Manchester United").
        ids: dict[str, Any] = resolve_team_ids(teams, id_map)

        unresolved = [t for t in teams if not ids[t]]
        league_team_map: dict[str, str] = {}
        if team_leagues and unresolved:
            league_ids: list[int] = []
            for t in unresolved:
                fid = _league_id_for(team_leagues.get(t, ""), league_map)
                if fid and fid not in league_ids:
                    league_ids.append(fid)
            league_ids = league_ids[:40]  # bound: 40 pages ≈ 5 min worst case
            if league_ids:
                _warn(f"tier-2 league harvest: {len(league_ids)} leagues "
                      f"for {len(unresolved)} unresolved teams")
                league_team_map = await _harvest_league_team_ids(ctx, league_ids)
                _warn(f"tier-2 league harvest: {len(league_team_map)} team ids")
                tier2 = resolve_team_ids(unresolved, league_team_map)
                for t in unresolved:
                    if not ids[t]:
                        ids[t] = tier2.get(t)

        # Tier 3 — legacy search-page resolution for the remainder. OFF by
        # default: live-verified 2026-09-09/10 that this box's headless search
        # page is consent-walled (every query resolves to one featured id, so
        # the wrong-id guard drops the capture afterwards) — running it wastes
        # ~4s + one capture per unresolved team and pushed the 09-10 batch past
        # acquire_daily's 1200s subprocess timeout. Enable explicitly via
        # ORACLE_FOTMOB_SEARCH_FALLBACK=on on boxes without the consent wall.
        if os.environ.get("ORACLE_FOTMOB_SEARCH_FALLBACK", "off").strip().lower() == "on":
            for team in teams:
                if not ids[team]:
                    ids[team] = await _resolve_team_id(ctx, team)
        resolved = sum(1 for v in ids.values() if v)
        _warn(f"id resolution funnel: {resolved}/{len(teams)} teams resolved "
              f"(tier-1 {len(id_map)}, tier-2 {len(league_team_map)})")

        # Phase 2 — bounded-parallel capture using the already-correct ids.
        async def _one(team: str) -> None:
            team_id = ids.get(team)
            if not team_id:
                return
            async with sem:
                try:
                    result = await _fetch_team_json(ctx, team_id, team)
                    if result:
                        out[team] = result
                except Exception as exc:
                    _warn(f"batch fetch failed for {team!r}: {exc}")

        try:
            await asyncio.gather(*(_one(t) for t in teams))
        finally:
            await browser.close()

    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="FotMob per-team squad/form fetch (Playwright interception).")
    ap.add_argument("--team", required=True, help="Team name, e.g. 'Arsenal'")
    ap.add_argument("--out", help="Write JSON here instead of stdout")
    args = ap.parse_args()

    result = asyncio.run(fetch_fotmob_team(args.team))
    if result is None:
        print("[fetch-fotmob] no data captured", file=sys.stderr)
        return 3

    payload = json.dumps(result, indent=2, ensure_ascii=False)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(payload, encoding="utf-8")
        print(f"[fetch-fotmob] wrote {out_path}")
    else:
        # Windows' default console codepage (cp1252) can't encode every
        # character FotMob's JSON may contain (e.g. U+200E LEFT-TO-RIGHT MARK,
        # live-hit 2026-06-23) — write raw UTF-8 bytes directly to stdout's
        # buffer instead of going through print()'s text-mode encoder.
        sys.stdout.buffer.write(payload.encode("utf-8"))
        sys.stdout.buffer.write(b"\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
