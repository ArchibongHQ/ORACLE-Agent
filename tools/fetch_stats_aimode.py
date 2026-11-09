"""fetch_stats_aimode.py - Google AI-Mode recent-results fallback for fixtures with NO stats block.

Standing rule (CLAUDE.md section 6, "Data is never a blocker"): a sidecar event whose
Sportradar stats docs are missing (synthetic-looking ids such as sr:match:1111111...,
real SportyBet odds) was marked INSUFFICIENT_DATA by tools/hfpts_selection_engine.py and
never got a market. This tool asks Google AI Mode ("udm=50") - through the same
one-browser LiveAsker as tools/fetch_injuries_aimode.py / fetch_referee_aimode.py - for
each team's last 10 completed matches as JSON, validates every row in plain code and
caches the result per event:

  .tmp/stats_aimode/<date>/<eventId with ':' -> '_'>.json
    {"eventId","home","away","league","kickoff_utc","date","source":"aimode","status":"ok"|"insufficient",
     "sides": {"home"|"away": {"team","query","answer","fetchedAt","status","team_named",
                                "rows":[{date YYYY-MM-DD, opponent, venue home|away, gf, ga, htGf, htGa, url}],
                                "rejected":[{"row","reason"}]}}}

tools/remerge_sidecar_gaps.py turns an "ok" cache entry into the minimal stats block the
engine reads (recentMatchDetails / recentMatchDetails_goals_long / recentGoals / form,
provenance stats.source = "aimode", per-row src = "aimode").

Validation (pure, tested): ISO date within the last 365 days and before the kickoff date;
whole-number scores 0-15; venue H/A; half-time score kept only when it fits inside the full
time score; one row per date (later duplicates rejected); the answer must name the same team
(token overlap; a listed youth/reserve tag must be present in the answer too); at least 5 valid
rows per side or the event stays without stats. Nothing is invented: an unknown half-time score
is null, a side the answer did not cover is "insufficient".

ONE browser page at a time, always (this machine BSODed with more). Flags (env, CLI wins):
  ORACLE_STATS_AIMODE=on|off (default on)   ORACLE_STATS_AIMODE_MAX=40 (live queries / run)
  ORACLE_STATS_AIMODE_BUDGET_S=600 (wall clock)   ORACLE_STATS_AIMODE_TIMEOUT_S=45 (per query)
A captcha page stops the run (rc 3, never bypassed). One bad fixture never raises.

Usage:
    python tools/fetch_stats_aimode.py                        # today (UTC)
    python tools/fetch_stats_aimode.py --date 2026-11-09 --sidecar <path> --dry-run
    python tools/fetch_stats_aimode.py --event-id sr:match:1 --include-started
    python tools/fetch_stats_aimode.py --offline              # re-validate the cache, no browser
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import re
import sys
import time
import unicodedata
import urllib.parse
from datetime import date as Date
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fetch_injuries_aimode as core  # noqa: E402

ROOT = core.ROOT
SIDECAR_PATH = core.SIDECAR_PATH
STATS_DIR = ROOT / ".tmp" / "stats_aimode"
SOURCE = "aimode"

ROWS_WANTED = 10
MIN_ROWS = 5
MAX_GOALS = 15
MAX_AGE_DAYS = 365
MAX_ANSWER_CHARS = 8000
DEFAULT_SLEEP_S = 6.0
MAX_EMPTY_STREAK = 3

QUERY_TMPL = (
    "{team} ({league}) football: list {team}'s last 10 completed matches played before {date}, newest first. "
    "Reply with only a JSON object: {{\"team\": team name, \"matches\": [{{\"date\": \"YYYY-MM-DD\", "
    "\"opponent\": name, \"venue\": \"H\" or \"A\", \"goals_for\": {team} goals, \"goals_against\": opponent goals, "
    "\"ht_for\": half-time goals for or null, \"ht_against\": half-time goals against or null, \"source\": url}}]}}"
)


def _warn(msg: str) -> None:
    print(f"[aimode-stats] WARN: {msg}", file=sys.stderr)


def env_on() -> bool:
    return (os.environ.get("ORACLE_STATS_AIMODE") or "on").strip().lower() not in ("off", "0", "false", "no")


def _env_num(name: str, default: float) -> float:
    try:
        v = float(os.environ.get(name) or default)
        return v if v > 0 else default
    except ValueError:
        return default


# -- Fixtures ---------------------------------------------------------------

def _no_stats(ev: dict) -> bool:
    st = ev.get("stats")
    return not (isinstance(st, dict) and st)


def select_fixtures(events: list, date: str, now: Optional[datetime] = None,
                    event_ids: Optional[set] = None) -> list[dict]:
    """Events with no (or an empty) stats block for `date`. Virtual/e-soccer is skipped; youth /
    reserve sides are NOT skipped (the engine decides) but go last: senior fixtures can reach a slip."""
    out = []
    for ev in events:
        if not isinstance(ev, dict) or not _no_stats(ev):
            continue
        home, away, eid = ev.get("home"), ev.get("away"), ev.get("eventId")
        if not (isinstance(home, str) and isinstance(away, str) and eid and home.strip() and away.strip()):
            continue
        if event_ids and str(eid) not in event_ids:
            continue
        if core._SRL_RE.search(home) or core._SRL_RE.search(away):
            continue
        ko = ev.get("kickoff_utc") if isinstance(ev.get("kickoff_utc"), str) else ""
        if not ko or ko[:10] != date:
            continue
        if now is not None:
            try:
                if datetime.strptime(ko, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) < now:
                    continue
            except ValueError:
                pass
        league = ev.get("league") if isinstance(ev.get("league"), str) else ""
        youth = bool(core._YOUTH_RE.search(home) or core._YOUTH_RE.search(away) or core._YOUTH_RE.search(league))
        mc = ev.get("marketCount")
        out.append({"eventId": str(eid), "home": home.strip(), "away": away.strip(), "league": league,
                    "kickoff_utc": ko, "marketCount": mc if isinstance(mc, (int, float)) else 0, "_youth": youth})
    out.sort(key=lambda f: (f["_youth"], -f["marketCount"], f["kickoff_utc"], f["eventId"]))
    return out


def build_query(team: str, league: str, date: str) -> str:
    return QUERY_TMPL.format(team=team, league=league or "football", date=date)


def cache_file(cache_dir: Path, date: str, event_id: str) -> Path:
    return Path(cache_dir) / date / (re.sub(r"[^A-Za-z0-9._-]", "_", event_id) + ".json")


# -- Parsing + validation (pure) --------------------------------------------

_DEC = json.JSONDecoder()


def _json_candidates(text: str) -> list:
    """Every JSON object/array embedded in `text` (outermost first, trailing commas tolerated)."""
    out: list = []
    for src in (text, re.sub(r",\s*([}\]])", r"\1", text)):
        i, n = 0, len(src)
        while i < n:
            j = min([k for k in (src.find("{", i), src.find("[", i)) if k >= 0], default=-1)
            if j < 0:
                break
            try:
                obj, end = _DEC.raw_decode(src, j)
            except ValueError:
                i = j + 1
                continue
            out.append(obj)
            i = end
        if out:
            break
    return out


def extract_matches(answer: str) -> tuple[Optional[str], Optional[list]]:
    """(team named by the answer, raw match list) from the largest JSON candidate; (None, None) if none."""
    best: tuple[Optional[str], Optional[list]] = (None, None)
    for obj in _json_candidates(answer or ""):
        team, rows = None, None
        if isinstance(obj, dict):
            rows = obj.get("matches") if isinstance(obj.get("matches"), list) else None
            t = obj.get("team")
            team = t if isinstance(t, str) else None
        elif isinstance(obj, list) and obj and all(isinstance(x, dict) for x in obj):
            rows = obj
        if rows is not None and len(rows) > len(best[1] or []):
            best = (team, rows)
    return best


def _ascii(s: str) -> str:
    return unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode("ascii").lower()


_AFFIX = {"fc", "sc", "cf", "fk", "sk", "ac", "cd", "ca", "afc", "club", "the", "de", "football", "team"}
_GENERIC = {"real", "fc", "sc", "club", "united", "city", "cd", "ac", "as", "sporting", "athletic", "deportivo"}
_LEVEL_RE = re.compile(r"\b(?:u-?\d{2}|under[- ]?\d{2}|reserves?|reservas?|youth|b|ii)\b")


def _tokens(name: str) -> list[str]:
    return [t for t in re.sub(r"[^a-z0-9]+", " ", _ascii(name)).split() if t not in _AFFIX]


def _level(name: str) -> bool:
    return bool(_LEVEL_RE.search(re.sub(r"[^a-z0-9]+", " ", _ascii(name))))


def same_team(listed: str, answered: Optional[str], answer_text: str = "") -> bool:
    """True when the answer is about the listed side. Uses the answer's "team" field, else the answer text.
    A listed youth/reserve tag (U23, Reserves, B, II) must be carried by the answer too."""
    ref = answered if answered else answer_text
    if not ref:
        return False
    lt = [t for t in _tokens(listed) if len(t) >= 3 and not _LEVEL_RE.fullmatch(t)]
    rt = set(_tokens(ref))
    joined_r = "".join(_tokens(ref))
    # 2026-11-09 review P2-9: generic club words ("Real", "City", "United", "Sporting" ...) never make a match on their own:
    # every distinctive token of the listed name must be in the answer ("Real Madrid" is not "Real Sociedad")
    dist = [t for t in lt if t not in _GENERIC]
    if dist:
        hit = all(t in rt for t in dist) or "".join(dist) in joined_r
    else:                       # an all-generic name ("Sporting CP"): the answer may not add a distinctive word ("Sporting Gijon")
        hit = bool(lt) and set(lt) <= rt and not [t for t in rt if len(t) >= 3 and t not in _GENERIC and not _LEVEL_RE.fullmatch(t)]
    if not hit:
        return False
    if _level(listed):
        lvl_l = set(_LEVEL_RE.findall(re.sub(r"[^a-z0-9]+", " ", _ascii(listed))))
        lvl_r = set(_LEVEL_RE.findall(re.sub(r"[^a-z0-9]+", " ", _ascii(ref))))
        if not lvl_r:
            return False
        if any(x.startswith("u") for x in lvl_l) and not (lvl_l & lvl_r):
            return False
    return True


def _int(v: Any) -> Optional[int]:
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float) and v.is_integer():
        return int(v)
    if isinstance(v, str) and re.fullmatch(r"\s*\d{1,2}\s*", v):
        return int(v)
    return None


def _venue(v: Any) -> Optional[str]:
    s = str(v or "").strip().lower()
    return {"h": "home", "home": "home", "a": "away", "away": "away"}.get(s)


def validate_rows(raw_rows: list, kickoff_date: Date, team: str) -> tuple[list[dict], list[dict]]:
    """(valid rows newest-first, capped at 10; rejected rows with a reason)."""
    good: list[dict] = []
    rejected: list[dict] = []
    seen: set = set()
    lo = kickoff_date - timedelta(days=MAX_AGE_DAYS)
    tkey = "".join(_tokens(team))
    for r in raw_rows or []:
        def rej(reason: str) -> None:
            rejected.append({"row": r if isinstance(r, dict) else str(r)[:200], "reason": reason})
        if not isinstance(r, dict):
            rej("not an object")
            continue
        ds = str(r.get("date") or "").strip()
        try:
            d = datetime.strptime(ds[:10], "%Y-%m-%d").date()
        except ValueError:
            rej("bad date")
            continue
        if d >= kickoff_date:
            rej("date not before kickoff")
            continue
        if d < lo:
            rej("date older than 365 days")
            continue
        gf, ga = _int(r.get("goals_for")), _int(r.get("goals_against"))
        if gf is None or ga is None or not (0 <= gf <= MAX_GOALS and 0 <= ga <= MAX_GOALS):
            rej("implausible score")
            continue
        venue = _venue(r.get("venue"))
        if venue is None:
            rej("bad venue")
            continue
        opp = r.get("opponent")
        if not isinstance(opp, str) or not opp.strip():
            rej("no opponent")
            continue
        if tkey and "".join(_tokens(opp)) == tkey:
            rej("opponent is the team itself")
            continue
        if d in seen:
            rej("duplicate date")
            continue
        hf, ha = _int(r.get("ht_for")), _int(r.get("ht_against"))
        if hf is None or ha is None or hf > gf or ha > ga:
            hf = ha = None
        url = r.get("source") or r.get("url")
        seen.add(d)
        good.append({"date": d.isoformat(), "opponent": opp.strip(), "venue": venue, "gf": gf, "ga": ga,
                     "htGf": hf, "htGa": ha,
                     "url": url.strip() if isinstance(url, str) and url.strip().startswith("http") else None})
    good.sort(key=lambda x: x["date"], reverse=True)
    return good[:ROWS_WANTED], rejected


def parse_side(answer: str, team: str, kickoff_date: Date) -> dict:
    """{"status","team_named","rows","rejected"} for one team's AI-Mode answer."""
    named, raw = extract_matches(answer)
    if raw is None:
        return {"status": "no_json", "team_named": named, "rows": [], "rejected": []}
    if not same_team(team, named, "" if named else answer):
        return {"status": "wrong_team", "team_named": named, "rows": [], "rejected": []}
    rows, rejected = validate_rows(raw, kickoff_date, team)
    return {"status": "ok" if len(rows) >= MIN_ROWS else "insufficient", "team_named": named,
            "rows": rows, "rejected": rejected}


def _kickoff_date(fx: dict, date: str) -> Date:
    try:
        return datetime.strptime((fx.get("kickoff_utc") or date)[:10], "%Y-%m-%d").date()
    except ValueError:
        return datetime.strptime(date, "%Y-%m-%d").date()


def finalize(entry: dict, fx: dict, date: str) -> dict:
    """Re-validate every cached side answer (pure) and set the event status."""
    kd = _kickoff_date(fx, date)
    for side in ("home", "away"):
        s = (entry.get("sides") or {}).get(side)
        if isinstance(s, dict) and isinstance(s.get("answer"), str):
            s.update(parse_side(s["answer"], fx[side], kd))
    sides = entry.get("sides") or {}
    entry["status"] = "ok" if all((sides.get(sd) or {}).get("status") == "ok" for sd in ("home", "away")) else "insufficient"
    return entry


# -- Live asker (one page at a time) -----------------------------------------

async def _scrape_stable(ctx, url: str, timeout_s: float, poll_s: float = 1.5, settle_s: float = 4.5) -> str:
    """Load one AI-Mode page and wait until the streamed answer has appeared (the page grew past the
    echoed prompt) and then stopped changing for settle_s, or timeout_s."""
    page = await ctx.new_page()
    try:
        loop = asyncio.get_running_loop()
        t_end = loop.time() + timeout_s
        await page.goto(url, wait_until="domcontentloaded", timeout=int(min(15.0, timeout_s) * 1000))
        last, stable, base = "", 0.0, None
        while loop.time() < t_end:
            await page.wait_for_timeout(int(poll_s * 1000))
            text = await page.evaluate("() => document.body ? document.body.innerText : ''")
            if core.is_blocked_page(text):
                return text
            if base is None:
                base = len(text)
            if text == last and len(text) >= base + 150:
                stable += poll_s
                if stable >= settle_s:
                    break
            else:
                stable = 0.0
            last = text
        return last
    finally:
        await page.close()


class StatsAsker(core.LiveAsker):
    """core.LiveAsker (one headless Chromium, one context) with a settle-wait page loader: a 10-row
    JSON answer streams for longer than the injuries loader's fixed 8 s."""

    def __init__(self, timeout_s: float):
        super().__init__(wait_ms=4000)
        self.timeout_s = timeout_s

    def ask(self, query: str) -> Optional[str]:
        url = self._sgai._GOOGLE_AI_MODE.format(q=urllib.parse.quote_plus(query))
        try:
            return self._loop.run_until_complete(
                asyncio.wait_for(_scrape_stable(self._ctx, url, self.timeout_s), self.timeout_s + 15))
        except Exception as exc:  # noqa: BLE001 - one bad page never kills the run
            _warn(f"query failed: {type(exc).__name__}: {exc}")
            return None


# -- Run ----------------------------------------------------------------------

def collect(fixtures: list[dict], date: str, cache_dir: Path, ask: Optional[Callable[[str], Optional[str]]],
            max_queries: int = 40, budget_s: float = 600.0, sleep_s: float = DEFAULT_SLEEP_S,
            sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
            query_cost_s: float = 0.0) -> dict:
    """Fill the per-event cache. A side with a cached answer is never re-queried; `ask=None` = offline
    (re-validate only). Stops at max_queries, the wall-clock budget, a captcha or 3 empty answers.
    A query is only started when `query_cost_s` (the per-query timeout) still fits in the budget, so
    the run ends inside it. Each event file is rewritten after every query, so a kill keeps the progress."""
    stats = {"events": len(fixtures), "queried": 0, "cached_sides": 0, "ok": 0, "insufficient": 0,
             "over_cap": 0, "deadline": False, "blocked": False, "errors": 0, "no_json": 0}
    deadline = clock() + budget_s
    empty_streak, stop = 0, False
    for fx in fixtures:
        try:
            path = cache_file(cache_dir, date, fx["eventId"])
            entry = core.load_json(path, {})
            entry.update({k: fx[k] for k in ("eventId", "home", "away", "league", "kickoff_utc")})
            entry.update(date=date, source=SOURCE)
            entry.setdefault("sides", {})
            for side in ("home", "away"):
                cur = entry["sides"].get(side)
                if isinstance(cur, dict) and isinstance(cur.get("answer"), str):
                    stats["cached_sides"] += 1
                    continue
                if ask is None or stop:
                    continue
                if stats["queried"] >= max_queries:
                    stats["over_cap"] += 1
                    continue
                if clock() + query_cost_s >= deadline:
                    stats["deadline"] = True
                    stats["over_cap"] += 1
                    continue
                if stats["queried"]:
                    sleep(max(0.0, sleep_s) + random.uniform(0, 2))
                q = build_query(fx[side], fx["league"], date)
                text = ask(q)
                stats["queried"] += 1
                if text is not None and core.is_blocked_page(text):
                    stats["blocked"] = stop = True
                    _warn("Google served a captcha/unusual-traffic page - stopping (not bypassing)")
                    break
                if text is None:
                    empty_streak += 1
                else:
                    answer = core.extract_answer(text, q)
                    if extract_matches(answer)[1] is None:   # echo/source trimming lost the JSON: keep the page
                        answer = text if extract_matches(text)[1] is not None else (answer or text)
                    if extract_matches(answer)[1] is None:
                        # no JSON at all (answer not rendered yet / prose refusal): not cached, so a later
                        # run asks again; counts towards the empty streak
                        empty_streak += 1
                        stats["no_json"] += 1
                        entry.setdefault("misses", {})[side] = {"fetchedAt": core.utc_now_iso(),
                                                                "excerpt": " ".join(text.split())[-1500:]}
                        core.write_json_atomic(path, entry)
                    else:
                        empty_streak = 0
                        entry["sides"][side] = {"team": fx[side], "query": q, "answer": answer[:MAX_ANSWER_CHARS],
                                                "fetchedAt": core.utc_now_iso()}
                        entry["fetchedAt"] = core.utc_now_iso()
                        finalize(entry, fx, date)
                        core.write_json_atomic(path, entry)
                if empty_streak >= MAX_EMPTY_STREAK:
                    _warn(f"{MAX_EMPTY_STREAK} consecutive empty answers - stopping")
                    stop = True
                    break
            if entry["sides"]:
                before = json.dumps(entry, sort_keys=True)
                finalize(entry, fx, date)
                if json.dumps(entry, sort_keys=True) != before or not path.exists():
                    core.write_json_atomic(path, entry)
                stats["ok" if entry["status"] == "ok" else "insufficient"] += 1
        except Exception as exc:  # noqa: BLE001 - one bad fixture never aborts the run
            stats["errors"] += 1
            _warn(f"{fx.get('eventId')}: {type(exc).__name__}: {exc}")
        if stats["blocked"]:
            break
    return stats


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Google AI-Mode last-10-results fallback for events with no stats block.")
    ap.add_argument("--date", help="Run date YYYY-MM-DD (default: today UTC); a sidecar of another date is skipped")
    ap.add_argument("--sidecar", default=str(SIDECAR_PATH))
    ap.add_argument("--cache-dir", default=str(STATS_DIR))
    ap.add_argument("--max-queries", type=int, default=int(_env_num("ORACLE_STATS_AIMODE_MAX", 40)))
    ap.add_argument("--budget-s", type=float, default=_env_num("ORACLE_STATS_AIMODE_BUDGET_S", 600))
    ap.add_argument("--timeout-s", type=float, default=_env_num("ORACLE_STATS_AIMODE_TIMEOUT_S", 45))
    ap.add_argument("--sleep-s", type=float, default=DEFAULT_SLEEP_S)
    ap.add_argument("--event-id", action="append", default=[], help="Only this event (repeatable)")
    ap.add_argument("--include-started", action="store_true", help="Do not skip fixtures already kicked off")
    ap.add_argument("--offline", action="store_true", help="No browser; re-validate the cache only")
    ap.add_argument("--dry-run", action="store_true", help="List the fixtures and queries; no browser, no writes")
    args = ap.parse_args(argv)
    if not env_on():
        print("[aimode-stats] skipped: ORACLE_STATS_AIMODE=off")
        return 0
    sidecar_date, events = core.load_sidecar(Path(args.sidecar))
    date = args.date or core.utc_today()
    if sidecar_date and sidecar_date != date:
        print(f"[aimode-stats] {date}: skipped: sidecar date {sidecar_date} != run date {date} (no queries)")
        return 0
    now = None if args.include_started else datetime.now(tz=timezone.utc)
    fixtures = select_fixtures(events, date, now, set(args.event_id) or None)
    if args.dry_run:
        print(f"[aimode-stats] {date}: dry-run fixtures={len(fixtures)} (max {args.max_queries} queries, "
              f"budget {args.budget_s:.0f}s, {args.timeout_s:.0f}s/query)")
        for fx in fixtures:
            print(f"  {fx['eventId']} {fx['home']} v {fx['away']} ({fx['league']}) {fx['kickoff_utc']}"
                  f"{' [youth/reserve]' if fx['_youth'] else ''}")
            print(f"    Q: {build_query(fx['home'], fx['league'], date)}")
        return 0
    asker: Optional[StatsAsker] = None
    browser_error = None
    if not args.offline and fixtures:
        try:
            asker = StatsAsker(args.timeout_s)
            asker.start()
        except Exception as exc:  # noqa: BLE001 - playwright missing / launch failure
            _warn(f"cannot start browser ({exc}); cache only")
            asker, browser_error = None, str(exc)
    try:
        stats = collect(fixtures, date, Path(args.cache_dir), asker.ask if asker else None,
                        args.max_queries, args.budget_s, args.sleep_s, query_cost_s=args.timeout_s)
    finally:
        if asker:
            asker.close()
    print(f"[aimode-stats] {date}: fixtures={len(fixtures)} queried={stats['queried']} "
          f"cached_sides={stats['cached_sides']} ok={stats['ok']} insufficient={stats['insufficient']} "
          f"over_cap={stats['over_cap']} errors={stats['errors']} -> {Path(args.cache_dir) / date}")
    if stats["blocked"]:
        print("[aimode-stats] BLOCKED by Google captcha/unusual-traffic page; not bypassed", file=sys.stderr)
        return 3
    if browser_error and not stats["ok"]:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
