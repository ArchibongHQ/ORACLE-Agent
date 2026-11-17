"""scrape_match_results.py — multi-source consensus match-result resolver.

Last-resort results source for fixtures that neither API-Football nor
football-data.org resolved (resolveFixtures.ts's `unmatched` list) — the
results counterpart to scrape_live_odds.py's consensus-odds fallback.
Implements CLAUDE.md §6 (no-data-blocker): missing/exhausted result APIs
must never block resolution; search engines and live-score sites already
have the score, so scrape it.

[2026-11-17] SofaScore + Flashscore DISABLED (bot-blocked, see DISABLED_SOURCES);
BetExplorer rewritten onto its per-day results page; TheSportsDB added.
Sources (in priority order), mirroring scrape_live_odds.py's source set
plus ESPN (structured JSON, already used for fixtures in scrape_fixtures.py)
and Google AI Mode (scrape_google_ai.py) as a 5th cross-check:
  ESPN            — site.api.espn.com scoreboard, status=post, no Playwright
  Flashscore      — Playwright, client-side JS state extraction
  BetExplorer     — requests + BeautifulSoup, results table
  SofaScore       — public REST API (search + event + score)
  Google AI Mode  — scrape_google_ai.py, parses "X-Y" scoreline from prose

A result is accepted only when >= min_consensus sources agree on the exact
same (home_goals, away_goals) scoreline — goals are integers, so "consensus"
means identical, not within-variance like odds.

Usage:
    python tools/scrape_match_results.py --match "Arsenal_Chelsea_Premier League_2026-06-05"
    python tools/scrape_match_results.py --fixtures .tmp/fixtures/unmatched_2026-06-21.txt
    python tools/scrape_match_results.py --dry-run
    python tools/scrape_match_results.py --quiet
    python tools/scrape_match_results.py --no-playwright
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

try:
    import requests as _requests
    HAS_REQUESTS = True
except ImportError:
    HAS_REQUESTS = False

try:
    from bs4 import BeautifulSoup
    HAS_SOUP = True
except ImportError:
    HAS_SOUP = False

try:
    from playwright.async_api import async_playwright
    HAS_PLAYWRIGHT = True
except ImportError:
    HAS_PLAYWRIGHT = False

# ── Config ────────────────────────────────────────────────────────────────────

ROOT = Path(__file__).resolve().parent.parent
RESULTS_CACHE_DIR = ROOT / ".tmp" / "results"
RESULTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)

SCRAPE_TIMEOUT = 20
DEFAULT_MIN_CONSENSUS = 2  # goals are exact integers — 2 agreeing sources is a strong signal

_CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/125.0.0.0 Safari/537.36"
)

# Same 16-league map as scrape_fixtures.py — ESPN's scoreboard endpoint covers
# the same slate this tool needs to resolve, including FIFA World Cup.
ESPN_LEAGUE_MAP: dict[str, str] = {
    "eng.1": "Premier League", "eng.2": "Championship", "esp.1": "La Liga",
    "ger.1": "Bundesliga", "ita.1": "Serie A", "fra.1": "Ligue 1",
    "ned.1": "Eredivisie", "por.1": "Primeira Liga", "bel.1": "Belgian Pro League",
    "sco.1": "Scottish Premiership", "uefa.champions": "Champions League",
    "uefa.europa": "Europa League", "uefa.europa.conf": "Conference League",
    "jpn.1": "J League", "usa.1": "MLS", "fifa.world": "FIFA World Cup",
}


def _warn(msg: str) -> None:
    print(f"[scrape-results] WARN: {msg}", file=sys.stderr)


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _names_match(a: str, b: str) -> bool:
    na, nb = _norm(a), _norm(b)
    return na == nb or na in nb or nb in na


# ── Result dataclasses ──────────────────────────────────────────────────────────

@dataclass
class ScoreResult:
    source: str
    status: str  # "success", "no_match", "parse_error", "network_error", "unavailable"
    home_goals: Optional[int] = None
    away_goals: Optional[int] = None
    # [B1 2026-08-27] Half-time score — required to settle FH/SH markets
    # (36% of the slate). ESPN linescores carry per-period values when available.
    home_goals_ht: Optional[int] = None
    away_goals_ht: Optional[int] = None
    timestamp: str = ""

    def __post_init__(self) -> None:
        if not self.timestamp:
            self.timestamp = datetime.now(timezone.utc).isoformat()


@dataclass
class ConsensusResult:
    home: str
    away: str
    league: str
    date: str
    home_goals: int
    away_goals: int
    actual_result: str  # "home" | "draw" | "away"
    confidence: float
    agreeing_sources: int
    total_sources: int
    source_breakdown: dict[str, Any]
    # [B1 2026-08-27] HT score carried through when any source provided it —
    # no consensus required (single-source HT is fine for settlement).
    # [2026-10-11] Declared AFTER the required fields: defaults placed before
    # `actual_result` made `@dataclass` raise TypeError at import, which killed
    # the whole results fallback (every caller imports this module) since B1.
    home_goals_ht: Optional[int] = None
    away_goals_ht: Optional[int] = None
    resolved_at: str = ""

    def __post_init__(self) -> None:
        if not self.resolved_at:
            self.resolved_at = datetime.now(timezone.utc).isoformat()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ── ESPN (structured JSON, no Playwright) ───────────────────────────────────────

def scrape_espn(home: str, away: str, date_str: str, quiet: bool = False) -> ScoreResult:
    date_compact = date_str.replace("-", "")
    for slug in ESPN_LEAGUE_MAP:
        url = (
            f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard"
            f"?dates={date_compact}"
        )
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "ORACLE/1.0"})
            with urllib.request.urlopen(req, timeout=SCRAPE_TIMEOUT) as resp:
                data = json.loads(resp.read())
        except Exception:
            continue

        for event in data.get("events", []):
            comps = event.get("competitions", [])
            if not comps:
                continue
            comp = comps[0]
            if comp.get("status", {}).get("type", {}).get("state") != "post":
                continue
            competitors = comp.get("competitors", [])
            # [B1] HT from per-period linescores: index 0 = first half.
            # Only meaningful once period >= 2 (match reached/past HT).
            status_period = comp.get("status", {}).get("period", 0) or 0
            h_ht = a_ht = None
            if status_period >= 2:
                for c in competitors:
                    ls = c.get("linescores") or []
                    if ls and isinstance(ls[0], dict) and ls[0].get("value") is not None:
                        try:
                            if c.get("homeAway") == "home":
                                h_ht = int(ls[0]["value"])
                            else:
                                a_ht = int(ls[0]["value"])
                        except (TypeError, ValueError):
                            pass
            h_name = h_score = a_name = a_score = None
            for c in competitors:
                name = c.get("team", {}).get("displayName", "")
                score = c.get("score")
                if c.get("homeAway") == "home":
                    h_name, h_score = name, score
                elif c.get("homeAway") == "away":
                    a_name, a_score = name, score
            if not h_name or not a_name:
                continue
            if _names_match(home, h_name) and _names_match(away, a_name):
                try:
                    return ScoreResult(
                        source="espn", status="success",
                        home_goals=int(h_score), away_goals=int(a_score),
                        home_goals_ht=h_ht, away_goals_ht=a_ht,
                    )
                except (TypeError, ValueError):
                    continue
    return ScoreResult(source="espn", status="no_match")


# ── Disabled sources (verified dead 2026-11-17 — logged, never faked) ───────────

DISABLED_SOURCES: dict[str, str] = {
    "flashscore": (
        "no stable public search endpoint (search page 404s without JS, s.livesport.com "
        "search API does not resolve) and the client-side day navigation only reaches +/-7 days"
    ),
    "sofascore": (
        "api.sofascore.com and www.sofascore.com return 403 / 'Verifying you are human' "
        "to plain HTTP and headless Chromium alike (bot challenge) — needs auth/solver"
    ),
}
_logged_disabled: set[str] = set()


def _disabled_result(source: str, quiet: bool = False) -> ScoreResult:
    if not quiet and source not in _logged_disabled:
        _logged_disabled.add(source)
        print(f"[{source}] DISABLED: {DISABLED_SOURCES[source]}", file=sys.stderr)
    return ScoreResult(source=source, status="unavailable")


def scrape_flashscore_result(home: str, away: str, quiet: bool = False) -> ScoreResult:
    return _disabled_result("flashscore", quiet)


def scrape_sofascore_result(home: str, away: str, quiet: bool = False) -> ScoreResult:
    return _disabled_result("sofascore", quiet)


# ── BetExplorer (per-day results page, requests only) ───────────────────────────
# The old /search/?q= endpoint 404s. The per-day results page
# /football/results/?year=&month=&day= lists every finished match worldwide
# (incl. lower leagues) in one static HTML table, so we fetch it once per date
# and look the fixture up in it.

_BE_ROW_RE = re.compile(
    r'<td class="table-main__tt">.*?<a href="[^"]*">(?P<teams>.*?)</a></td>\s*'
    r'<td class="table-main__result">(?P<res>.*?)</td>\s*'
    r'(?:<td class="table-main__partial"[^>]*>(?P<part>.*?)</td>)?',
    re.S,
)
_be_day_cache: dict[str, str] = {}


def _strip_tags(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s)).strip()


def parse_betexplorer_day(html: str) -> list[dict[str, Any]]:
    """Parse a BetExplorer day-results page into finished-match rows."""
    rows: list[dict[str, Any]] = []
    for m in _BE_ROW_RE.finditer(html):
        res = _strip_tags(m.group("res"))
        sm = re.fullmatch(r"(\d{1,2}):(\d{1,2})", res)
        if not sm:
            continue  # postponed / awarded / cancelled / not a plain final score
        teams = _strip_tags(m.group("teams")).replace("&amp;", "&")
        row: dict[str, Any] = {"teams": teams, "hg": int(sm.group(1)), "ag": int(sm.group(2)),
                               "hg_ht": None, "ag_ht": None}
        pm = re.match(r"\((\d{1,2}):(\d{1,2})", _strip_tags(m.group("part") or ""))
        if pm:
            row["hg_ht"], row["ag_ht"] = int(pm.group(1)), int(pm.group(2))
        rows.append(row)
    return rows


def _split_teams(teams: str, home: str, away: str) -> Optional[tuple[str, str]]:
    parts = teams.split(" - ")
    for i in range(1, len(parts)):
        h, a = " - ".join(parts[:i]), " - ".join(parts[i:])
        if _names_match(home, h) and _names_match(away, a):
            return h, a
    return None


def find_betexplorer_match(rows: list[dict[str, Any]], home: str, away: str) -> Optional[dict[str, Any]]:
    """Exact-normalised team match wins; a fuzzy match is used only if unambiguous."""
    exact, fuzzy = [], []
    for r in rows:
        sp = _split_teams(r["teams"], home, away)
        if not sp:
            continue
        (exact if _norm(sp[0]) == _norm(home) and _norm(sp[1]) == _norm(away) else fuzzy).append(r)
    if exact:
        return exact[0]
    return fuzzy[0] if len(fuzzy) == 1 else None


def _fetch_betexplorer_day(date_str: str) -> str:
    if date_str in _be_day_cache:
        return _be_day_cache[date_str]
    y, mo, d = date_str.split("-")
    resp = _requests.get(
        "https://www.betexplorer.com/football/results/",
        params={"year": y, "month": int(mo), "day": int(d)},
        headers={"User-Agent": _CHROME_UA}, timeout=SCRAPE_TIMEOUT,
    )
    resp.raise_for_status()
    _be_day_cache[date_str] = resp.text
    return resp.text


def scrape_betexplorer_result(home: str, away: str, date_str: str = "", quiet: bool = False) -> ScoreResult:
    if not HAS_REQUESTS:
        return ScoreResult(source="betexplorer", status="unavailable")
    from datetime import timedelta
    try:
        base = datetime.strptime(date_str, "%Y-%m-%d")
    except ValueError:
        return ScoreResult(source="betexplorer", status="parse_error")
    try:
        # Site time zone can shift late kickoffs across midnight: try +/-1 day on a miss.
        for delta in (0, 1, -1):
            day = (base + timedelta(days=delta)).strftime("%Y-%m-%d")
            hit = find_betexplorer_match(parse_betexplorer_day(_fetch_betexplorer_day(day)), home, away)
            if hit:
                return ScoreResult(
                    source="betexplorer", status="success",
                    home_goals=hit["hg"], away_goals=hit["ag"],
                    home_goals_ht=hit["hg_ht"], away_goals_ht=hit["ag_ht"],
                )
        return ScoreResult(source="betexplorer", status="no_match")
    except Exception as e:
        if not quiet:
            print(f"[betexplorer] Error: {e}", file=sys.stderr)
        return ScoreResult(source="betexplorer", status="network_error")


# ── TheSportsDB (free public JSON API, test key "123") ──────────────────────────
# Replaces the dead SofaScore/Flashscore tier; covers lower leagues worldwide.

def parse_thesportsdb(payload: dict[str, Any], home: str, away: str, date_str: str) -> Optional[ScoreResult]:
    for ev in payload.get("event") or []:
        if ev.get("dateEvent") != date_str and ev.get("dateEventLocal") != date_str:
            continue
        if not (_names_match(home, ev.get("strHomeTeam") or "") and _names_match(away, ev.get("strAwayTeam") or "")):
            continue
        try:
            return ScoreResult(
                source="thesportsdb", status="success",
                home_goals=int(ev["intHomeScore"]), away_goals=int(ev["intAwayScore"]),
            )
        except (TypeError, ValueError, KeyError):
            continue  # not finished / no score yet
    return None


def scrape_thesportsdb_result(home: str, away: str, date_str: str, quiet: bool = False) -> ScoreResult:
    if not HAS_REQUESTS:
        return ScoreResult(source="thesportsdb", status="unavailable")
    try:
        q = f"{home}_vs_{away}".replace(" ", "_")
        resp = _requests.get(
            "https://www.thesportsdb.com/api/v1/json/123/searchevents.php",
            params={"e": q}, headers={"User-Agent": _CHROME_UA}, timeout=SCRAPE_TIMEOUT,
        )
        resp.raise_for_status()
        hit = parse_thesportsdb(resp.json(), home, away, date_str)
        return hit or ScoreResult(source="thesportsdb", status="no_match")
    except Exception as e:
        if not quiet:
            print(f"[thesportsdb] Error: {e}", file=sys.stderr)
        return ScoreResult(source="thesportsdb", status="network_error")


# ── Google AI Mode (scrape_google_ai.py subprocess) ─────────────────────────────

_GOOGLE_BLOCK_MARKERS = (
    "unusual traffic from your computer network",
    "before you continue to google",
    "this page checks to see if it's really you",
)


def parse_google_score(text: str, home: str, away: str) -> Optional[tuple[int, int]]:
    """Strict scoreline extraction tied to BOTH team names, home first.

    Never falls back to a bare "N-M" in the prose: dates ("2026-11", "2026-10-24"),
    times ("18:30"), odds ("1.85") and years are not scorelines. Separator is a
    hyphen/en-dash only (a colon is a clock time) and digits may not touch other
    digits or date/decimal punctuation.
    """
    sc = r"(?<![\d.:/-])(\d{1,2})\s*[-–]\s*(\d{1,2})(?![\d.:/-])"
    h, a = re.escape(home), re.escape(away)
    for pat in (
        rf"{h}[^\d\n]{{0,15}}?{sc}[^\d\n]{{0,15}}?{a}",          # Arsenal 2-0 Everton
        rf"{h}[^\d\n]{{0,40}}?{a}[^\d\n]{{0,25}}?{sc}",          # Arsenal beat Everton 2-0
    ):
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            return int(m.group(1)), int(m.group(2))
    return None


def scrape_google_ai_result(home: str, away: str, league: str, date_str: str, quiet: bool = False) -> ScoreResult:
    import subprocess
    script = ROOT / "tools" / "scrape_google_ai.py"
    query = f"{home} vs {away} {league} final score {date_str}"
    try:
        result = subprocess.run(
            [sys.executable, str(script), "--query", query, "--wait-ms", "4000"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=35,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        if result.returncode != 0 or not result.stdout:
            return ScoreResult(source="google_ai_mode", status="network_error")
        payload = json.loads(result.stdout)
        if not payload.get("ok") or not payload.get("result", {}).get("text"):
            return ScoreResult(source="google_ai_mode", status="no_match")
        text = payload["result"]["text"]
        if any(mk in text.lower() for mk in _GOOGLE_BLOCK_MARKERS):
            if not quiet:
                print("[google_ai_mode] blocked (CAPTCHA / consent wall) — source unavailable", file=sys.stderr)
            return ScoreResult(source="google_ai_mode", status="unavailable")
        sc = parse_google_score(text, home, away)
        if not sc:
            return ScoreResult(source="google_ai_mode", status="parse_error")
        return ScoreResult(source="google_ai_mode", status="success", home_goals=sc[0], away_goals=sc[1])
    except Exception as e:
        if not quiet:
            print(f"[google_ai_mode] Error: {e}", file=sys.stderr)
        return ScoreResult(source="google_ai_mode", status="network_error")


# ── Consensus ─────────────────────────────────────────────────────────────────

def compute_result_consensus(
    home: str, away: str, league: str, date_str: str,
    results: list[ScoreResult],
    min_consensus: int = DEFAULT_MIN_CONSENSUS,
) -> Optional[ConsensusResult]:
    successful = [r for r in results if r.status == "success" and r.home_goals is not None and r.away_goals is not None]
    if len(successful) < min_consensus:
        return None

    tally = Counter((r.home_goals, r.away_goals) for r in successful)
    (best_score, agree_count) = tally.most_common(1)[0]
    if agree_count < min_consensus:
        return None

    home_goals, away_goals = best_score
    actual_result = "home" if home_goals > away_goals else "away" if away_goals > home_goals else "draw"
    confidence = min(agree_count / max(len(successful), 1), 1.0)
    # [B1] HT needs no consensus — first successful source that has both legs.
    ht_pair = next(
        ((r.home_goals_ht, r.away_goals_ht) for r in successful
         if r.home_goals_ht is not None and r.away_goals_ht is not None),
        (None, None),
    )

    return ConsensusResult(
        home=home, away=away, league=league, date=date_str,
        home_goals=home_goals, away_goals=away_goals,
        home_goals_ht=ht_pair[0], away_goals_ht=ht_pair[1],
        actual_result=actual_result,
        confidence=round(confidence, 3),
        agreeing_sources=agree_count,
        total_sources=len(results),
        source_breakdown={r.source: {"status": r.status, "score": (r.home_goals, r.away_goals)} for r in results},
    )


def scrape_consensus_result(
    home: str, away: str, league: str, date_str: str,
    min_consensus: int = DEFAULT_MIN_CONSENSUS,
    quiet: bool = False,
    use_playwright: bool = True,
) -> Optional[ConsensusResult]:
    if not quiet:
        print(f"[oracle] Scraping result consensus: {home} vs {away} ({league}, {date_str})")

    results: list[ScoreResult] = []
    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = {
            executor.submit(scrape_espn, home, away, date_str, quiet): "espn",
            executor.submit(scrape_betexplorer_result, home, away, date_str, quiet): "betexplorer",
            executor.submit(scrape_thesportsdb_result, home, away, date_str, quiet): "thesportsdb",
            executor.submit(scrape_google_ai_result, home, away, league, date_str, quiet): "google_ai_mode",
        }
        # flashscore / sofascore are disabled (see DISABLED_SOURCES) - not submitted.

        for future in as_completed(futures, timeout=SCRAPE_TIMEOUT * 3):
            try:
                results.append(future.result())
            except Exception as e:
                source_name = futures[future]
                if not quiet:
                    print(f"[executor] {source_name} error: {e}", file=sys.stderr)
                results.append(ScoreResult(source=source_name, status="network_error"))

    if not quiet:
        ok = len([r for r in results if r.status == "success"])
        print(f"[oracle] Collected {len(results)} scrape results, {ok} successful")

    consensus = compute_result_consensus(home, away, league, date_str, results, min_consensus)
    if consensus:
        if not quiet:
            print(
                f"[oracle] Result consensus: {consensus.home_goals}-{consensus.away_goals} "
                f"({consensus.agreeing_sources}/{consensus.total_sources} sources, "
                f"{consensus.confidence:.0%} confidence)"
            )
        return consensus
    if not quiet:
        print("[oracle] No result consensus (insufficient agreeing sources)")
    return None


# ── CLI ───────────────────────────────────────────────────────────────────────

def _slug(home: str, away: str, league: str, date_str: str) -> str:
    raw = f"{home}_{away}_{league}_{date_str}"
    return re.sub(r"[^a-zA-Z0-9_-]", "_", raw)


def main() -> int:
    ap = argparse.ArgumentParser(description="Multi-source consensus match-result resolver (ORACLE results fallback).")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--match", help="Match spec: 'Home_Away_League_YYYY-MM-DD'")
    g.add_argument("--fixtures", help="Path to a file of unmatched fixtures, one 'home vs away, league, YYYY-MM-DDTHH:MM:SSZ' per line")
    ap.add_argument("--dry-run", action="store_true", help="Print without writing")
    ap.add_argument("--quiet", action="store_true", help="Suppress progress output")
    ap.add_argument("--no-playwright", action="store_true", help="Skip Flashscore (Playwright)")
    ap.add_argument(
        "--min-consensus", type=int, default=DEFAULT_MIN_CONSENSUS,
        help=f"Minimum agreeing sources required (default {DEFAULT_MIN_CONSENSUS})",
    )
    args = ap.parse_args()

    jobs: list[tuple[str, str, str, str]] = []
    if args.match:
        parts = args.match.split("_")
        if len(parts) < 4:
            print(f"Invalid match spec: {args.match} (expected Home_Away_League_YYYY-MM-DD)", file=sys.stderr)
            return 1
        home, away, league, date_str = parts[0], parts[1], "_".join(parts[2:-1]), parts[-1]
        jobs.append((home, away, league, date_str))
    else:
        fixture_path = Path(args.fixtures)
        if not fixture_path.exists():
            print(f"Fixtures file not found: {fixture_path}", file=sys.stderr)
            return 1
        for line in fixture_path.read_text(encoding="utf-8").strip().split("\n"):
            m = re.match(r"(.+?)\s+vs\s+(.+?),\s+(.+?),\s+(.+)", line.strip())
            if not m:
                continue
            home, away, league, kickoff = m.groups()
            jobs.append((home, away, league, kickoff[:10]))

    any_resolved = False
    for home, away, league, date_str in jobs:
        consensus = scrape_consensus_result(
            home, away, league, date_str,
            min_consensus=args.min_consensus,
            quiet=args.quiet,
            use_playwright=not args.no_playwright,
        )
        if consensus and not args.dry_run:
            out_path = RESULTS_CACHE_DIR / f"{_slug(home, away, league, date_str)}.json"
            out_path.write_text(json.dumps(consensus.to_dict(), indent=2), encoding="utf-8")
            if not args.quiet:
                print(f"[oracle] Saved to {out_path}")
            any_resolved = True
        elif consensus:
            print(json.dumps(consensus.to_dict(), indent=2))
            any_resolved = True

    return 0 if any_resolved else 3


if __name__ == "__main__":
    sys.exit(main())
