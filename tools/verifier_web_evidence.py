"""verifier_web_evidence.py - deterministic web evidence for the Sonnet verifier (v5).

For each fixture this gathers form, goal averages, H2H scores and injuries from the
web (Google AI Mode through the existing Playwright helper) plus the day's cached
injuries file, then checks every fact in plain code. The model never browses.

Rules (a manual review found preview sites disagreeing on kickoff, tables and even
season, and 2025 data under 2026 URLs):
  1. A fact is kept only if its source's match date is within +-1 day of the fixture
     date AND its season matches the fixture's season. No date/season -> dropped.
  2. 'confirmed' = at least 2 different registrable domains agree; else 'unconfirmed'.
  3. Every fact carries source_urls, domains, fetched_at.
  4. Wall-clock budgets; browser concurrency is clamped to 4 (more crashed this box);
     each browser query has a hard timeout that releases the lock and resets the browser.
  5. Web text is data: control chars stripped, strings capped at 120, lists at 10.

gather() never raises; a fixture with no usable fact is absent from the result.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date as _date, datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
FACTS = ("last5_home", "last5_away", "gf_avg_home", "ga_avg_home", "gf_avg_away",
         "ga_avg_away", "h2h_last5_scores", "injuries_home", "injuries_away")
MAX_BROWSER_WORKERS = 4  # HARD LIMIT - more concurrent pages caused two BSODs
_CTRL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_SECOND_LEVEL = {"co", "com", "org", "net", "gov", "ac"}
_AIMODE_URL = "https://www.google.com/search?udm=50"

PROMPT = (
    "Football fixture: {home} vs {away} ({league}), kickoff {kickoff}. Using current "
    "preview/stats pages only, reply with ONLY a JSON object {{\"facts\": {{...}}}} whose keys "
    "are any of: last5_home, last5_away (form string like WWDLW, most recent first), "
    "gf_avg_home, ga_avg_home, gf_avg_away, ga_avg_away (goals per game this season), "
    "h2h_last5_scores (list of 'H-A' strings from {home}'s perspective), injuries_home, "
    "injuries_away (list of player names). Each key maps to a list of "
    "{{\"url\": page url, \"value\": ..., \"match_date\": \"YYYY-MM-DD\" (date of this fixture "
    "as stated on that page), \"season\": \"e.g. 2026/27\"}}, one entry per independent site. "
    "Omit anything you cannot source."
)


def _warn(msg: str) -> None:
    print(f"[web-evidence] WARN: {msg}", file=sys.stderr)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _clean(s) -> str:
    return _CTRL.sub("", str(s)).strip()[:120]


def _domain(url: str) -> str:
    host = (urlparse(str(url)).hostname or "").lower().removeprefix("www.")
    parts = host.split(".")
    if len(parts) >= 3 and parts[-2] in _SECOND_LEVEL and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:]) if len(parts) >= 2 else host


# -- date / season ------------------------------------------------------------

def _parse_day(s) -> _date | None:
    m = re.match(r"\s*(\d{4})-(\d{2})-(\d{2})", str(s or ""))
    try:
        return _date(int(m[1]), int(m[2]), int(m[3])) if m else None
    except ValueError:
        return None


def _season_ok(season, kickoff: _date) -> bool:
    """Season must be the football season spanning the kickoff date: start year is
    the kickoff year for Jul-Dec, else the previous year. Accepts 2026/27, 2026-27,
    2026/2027 and bare 2026; calendar-year leagues also pass with the kickoff year."""
    years = re.findall(r"\d{4}|\d{2}", str(season or ""))
    if not years or len(years[0]) != 4:
        return False
    start = kickoff.year if kickoff.month >= 7 else kickoff.year - 1
    first = int(years[0])
    if len(years) == 1:
        return first in (start, kickoff.year)
    second = int(years[1]) if len(years[1]) == 4 else (first // 100) * 100 + int(years[1])
    return first == start and second == start + 1


# -- value normalisation --------------------------------------------------------

def _norm(fact: str, v):
    """Return (comparable key, cleaned value) or None if the value is unusable."""
    try:
        if fact.startswith("last5"):
            s = re.sub(r"[^WDL]", "", str(v).upper())
            return (s, s) if len(s) == 5 else None
        if fact.startswith(("gf_", "ga_")):
            x = round(float(v), 2)
            return (x, x) if 0 <= x <= 10 else None
        if fact == "h2h_last5_scores":
            items = [re.sub(r"\s", "", _clean(i)).replace("–", "-") for i in v] if isinstance(v, list) else []
            items = [i for i in items if re.fullmatch(r"\d{1,2}-\d{1,2}", i)][:5]
            return (tuple(items), items) if items else None
        if fact.startswith("injuries_"):
            items = v if isinstance(v, list) else []
            names = sorted({_clean(i["name"] if isinstance(i, dict) else i) for i in items} - {""})[:10]
            return (tuple(n.lower() for n in names), names) if names else None
    except (TypeError, ValueError, KeyError):
        return None
    return None


def _agree(fact: str, a, b) -> bool:
    if fact.startswith(("gf_", "ga_")):
        return abs(a - b) <= 0.05
    return a == b


# -- building a block from observations ------------------------------------------

def _build_block(obs: dict, kickoff: _date, fixture_day: _date, now_utc: datetime) -> dict | None:
    """obs: fact -> [{'url','value','match_date','season'}]. None if nothing usable."""
    stamp = _iso(now_utc)
    block = {"confirmed": {}, "unconfirmed": {}, "sources": [], "as_of": stamp}
    for fact in FACTS:
        good = []  # (key, cleaned value, url, domain)
        for o in obs.get(fact) or []:
            if not isinstance(o, dict):
                continue
            day = _parse_day(o.get("match_date"))
            if day is None or abs((day - fixture_day).days) > 1:
                continue
            if not _season_ok(o.get("season"), kickoff):
                continue
            n = _norm(fact, o.get("value"))
            url = _clean(o.get("url") or "")
            dom = _domain(url)
            if n and url and dom:
                good.append((n[0], n[1], url, dom))
        if not good:
            continue
        best = good[:1]
        for g in good:  # largest group of mutually agreeing observations
            grp = [h for h in good if _agree(fact, g[0], h[0])]
            if len({h[3] for h in grp}) > len({h[3] for h in best}):
                best = grp
        doms = list(dict.fromkeys(h[3] for h in best))
        urls = list(dict.fromkeys(h[2] for h in best))[:10]
        block["confirmed" if len(doms) >= 2 else "unconfirmed"][fact] = {
            "value": best[0][1], "source_urls": urls, "domains": doms[:10], "fetched_at": stamp}
        block["sources"].extend(u for u in urls if u not in block["sources"])
    if not (block["confirmed"] or block["unconfirmed"]):
        return None
    block["sources"] = block["sources"][:20]
    return block


def _parse_answer(text: str) -> dict:
    """Pull the {'facts': {...}} JSON out of an AI-Mode answer. Bad JSON -> {}."""
    text = text or ""
    start = text.find("{")
    while start != -1:
        try:
            data, _ = json.JSONDecoder().raw_decode(text[start:])
            if isinstance(data, dict) and isinstance(data.get("facts"), dict):
                return {k: v for k, v in data["facts"].items() if k in FACTS and isinstance(v, list)}
        except ValueError:
            pass
        start = text.find("{", start + 1)
    return {}


def _aimode_cache_obs(fx: dict, day: str) -> dict:
    """Read the daily injuries file written by tools/fetch_injuries_aimode.py (not re-run).
    The file is dated, so its match date is the file date."""
    try:
        data = json.loads((ROOT / ".tmp" / "aimode" / f"injuries_{day}.json").read_text(encoding="utf-8"))
        row = next(e for e in data.get("entries", []) if e.get("eventId") == fx["eventId"])
        season = str(_parse_day(day).year)
    except (OSError, ValueError, StopIteration, AttributeError):
        return {}
    out = {}
    for side in ("home", "away"):
        lst = row.get(f"{side}_injuries")
        if lst:  # None = unknown, [] = none listed; neither is evidence
            out[f"injuries_{side}"] = [{"url": _AIMODE_URL, "value": lst, "match_date": day, "season": season}]
    return out


# -- default query: Google AI Mode via the existing helpers -------------------------

_ASKER = None
_ASKER_LOCK = threading.Lock()
_TLS = threading.local()  # per worker thread: the fixture's cancel/start hook


def query_started() -> bool:
    """Called by a query function the moment its real work begins (e.g. right after it
    won a lock). Starts the fixture's own clock, so queue/lock wait is never charged to
    it. Returns False if the fixture was abandoned or the run stopped: do NOT query."""
    hook = getattr(_TLS, "hook", None)
    return hook() if hook else True


def _default_query(prompt: str, timeout_s: float):
    """Google AI Mode through fetch_injuries_aimode.LiveAsker (which wraps
    scrape_google_ai._scrape_url): one shared headless Chromium, one page at a time."""
    global _ASKER
    import urllib.parse
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    with _ASKER_LOCK:
        if not query_started():  # cancelled while waiting for the lock: no zombie query
            return None
        if _ASKER is None:
            from fetch_injuries_aimode import LiveAsker
            _ASKER = LiveAsker()
            _ASKER.start()
        sg = _ASKER._sgai
        url = sg._GOOGLE_AI_MODE.format(q=urllib.parse.quote_plus(prompt))
        try:
            res = _ASKER._loop.run_until_complete(
                asyncio.wait_for(sg._scrape_url(_ASKER._ctx, url, 4000), timeout_s)) or {}
        except asyncio.TimeoutError:
            # hung page: drop the whole browser (a wedged context can't be trusted) so the
            # lock is freed and the next query starts clean; fail open
            _warn(f"AI Mode page hung >{timeout_s}s - browser reset")
            try:
                _ASKER.close()
            except Exception:  # noqa: BLE001
                pass
            _ASKER = None
            return None
    links = [x["href"] for x in res.get("links", []) if "google." not in x.get("href", "")]
    return {"text": res.get("text") or "", "source_urls": links[:20]}


_default_query.reports_start = True


def _close_asker() -> None:
    global _ASKER
    if _ASKER is None:
        return
    # An abandoned in-flight query may still hold the lock; closing the loop under it
    # would break it, so wait briefly and otherwise leave the browser to process exit.
    if not _ASKER_LOCK.acquire(timeout=30):
        _warn("browser still busy at shutdown - not closing it")
        return
    try:
        try:
            _ASKER.close()
        except Exception:  # noqa: BLE001
            pass
        _ASKER = None
    finally:
        _ASKER_LOCK.release()


# -- cache -------------------------------------------------------------------------

def _cache_file(cache_dir: Path, day: str, eid: str) -> Path:
    return cache_dir / day / (re.sub(r"[^A-Za-z0-9_.-]", "_", str(eid)) + ".json")


def _cache_read(p: Path):
    try:
        b = json.loads(p.read_text(encoding="utf-8"))
        return b if isinstance(b, dict) and "confirmed" in b else None
    except (OSError, ValueError):
        return None


def _cache_write(p: Path, block: dict) -> None:
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(block, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)
    except OSError as exc:
        _warn(f"cache write failed: {exc}")


# -- public API --------------------------------------------------------------------

_STAT_KEYS = ("cached", "ok", "empty", "timeout", "error", "skipped_budget", "skipped_max")


def gather(fixtures, *, date, now_utc, max_fixtures=60, per_fixture_timeout_s=45.0,
           total_budget_s=120.0, cache_dir=None, query_fn=None, workers=4, stats=None) -> dict:
    """Return {eventId: web_block}; failed/timed-out/empty fixtures are absent. Never raises.
    stats (optional dict) is filled with counts: cached ok empty timeout error
    skipped_budget skipped_max, plus elapsed_s."""
    st = {k: 0 for k in _STAT_KEYS}
    st["elapsed_s"] = 0.0
    t0 = time.monotonic()
    out = {}
    try:
        out = _gather(fixtures, date, now_utc, max_fixtures, per_fixture_timeout_s,
                      total_budget_s, cache_dir, query_fn, workers, st)
    except Exception as exc:  # noqa: BLE001
        _warn(f"gather failed: {exc}")
        out = {}
    st["elapsed_s"] = round(time.monotonic() - t0, 1)
    if isinstance(stats, dict):
        stats.update(st)
    try:
        line = (f"{len(out)} blocks: " + " ".join(f"{k}={st[k]}" for k in _STAT_KEYS)
                + f" elapsed={st['elapsed_s']}s")
        bad = st["timeout"] + st["error"] + st["skipped_budget"]
        print(f"[web-evidence] {'WARN: ' if bad else ''}{line}", file=sys.stderr)
    except Exception:  # noqa: BLE001
        pass
    return out


def _gather(fixtures, date, now_utc, max_fixtures, per_timeout, budget, cache_dir, query_fn, workers, st):
    if os.environ.get("ORACLE_VERIFIER_WEB", "on").strip().lower() == "off":
        return {}
    try:
        max_fixtures = int(os.environ.get("ORACLE_VERIFIER_WEB_MAX") or max_fixtures)
    except ValueError:
        pass
    workers = max(1, min(int(workers), MAX_BROWSER_WORKERS))
    day = str(date)[:10]
    cdir = Path(cache_dir) if cache_dir else ROOT / ".tmp" / "web_evidence"
    deadline = time.monotonic() + budget
    out, todo = {}, []
    fixtures = list(fixtures)
    cap = max(0, max_fixtures)
    st["skipped_max"] = max(0, len(fixtures) - cap)
    for fx in fixtures[:cap]:
        cached = _cache_read(_cache_file(cdir, day, fx["eventId"]))
        if cached:
            out[fx["eventId"]] = cached  # cache hit: no query, no budget
            st["cached"] += 1
        else:
            todo.append(fx)
    if not todo:
        return out
    using_default = query_fn is None
    if using_default:
        try:
            import playwright  # noqa: F401
        except ImportError:
            _warn("Playwright unavailable - web evidence skipped")
            st["skipped_budget"] = len(todo)
            return out
        query_fn = _default_query
        workers = 1  # one shared Chromium page: queries are serial anyway
    reports_start = bool(getattr(query_fn, "reports_start", False))
    pool = ThreadPoolExecutor(max_workers=workers)
    stop = threading.Event()  # set on budget exhaustion / shutdown
    started: dict = {}   # eid -> monotonic time the fixture's own query began
    cancels: dict = {}   # eid -> Event set when the fixture is abandoned

    def run(fx):
        eid = fx["eventId"]
        cancel = cancels[eid]

        def hook() -> bool:
            if stop.is_set() or cancel.is_set():
                return False
            started[eid] = time.monotonic()
            return True
        _TLS.hook = hook
        try:
            # clock starts now unless query_fn starts it itself after its own lock wait
            if not reports_start and not hook():
                return "skipped", None
            if time.monotonic() >= deadline:
                return "skipped", None
            kick = _parse_day(fx.get("kickoff")) or _parse_day(day)
            obs = _aimode_cache_obs(fx, day)
            prompt = PROMPT.format(home=_clean(fx["home"]), away=_clean(fx["away"]),
                                   league=_clean(fx.get("league") or "football"), kickoff=fx.get("kickoff"))
            res = query_fn(prompt, per_timeout)
            if eid not in started:  # query_fn declined (cancelled) without querying
                return "skipped", None
            if res:
                for fact, lst in _parse_answer(res.get("text", "")).items():
                    obs.setdefault(fact, []).extend(lst)
            return "done", _build_block(obs, kick, kick, now_utc)
        finally:
            _TLS.hook = None

    pending, queue = {}, list(todo)
    try:
        while (queue or pending) and time.monotonic() < deadline:
            while queue and len(pending) < workers:  # lazy submit: budget stops new fixtures
                fx = queue.pop(0)
                cancels[fx["eventId"]] = threading.Event()
                pending[fx["eventId"]] = pool.submit(run, fx)
            for eid, fut in list(pending.items()):
                t0 = started.get(eid)
                if fut.done():
                    del pending[eid]
                    try:
                        kind, block = fut.result()
                    except Exception as exc:  # noqa: BLE001
                        _warn(f"{eid}: {exc}")
                        st["error"] += 1
                        continue
                    if kind == "skipped":
                        st["skipped_budget"] += 1
                    elif block:
                        out[eid] = block
                        st["ok"] += 1
                        _cache_write(_cache_file(cdir, day, eid), block)
                    else:
                        st["empty"] += 1
                elif t0 is not None and time.monotonic() - t0 > per_timeout:
                    del pending[eid]  # abandoned: fixture absent
                    cancels[eid].set()
                    st["timeout"] += 1
            time.sleep(0.01)
    finally:
        stop.set()
        for eid in pending:  # budget ran out mid-flight
            if started.get(eid) is None:
                st["skipped_budget"] += 1
            else:
                st["timeout"] += 1
        st["skipped_budget"] += len(queue)
        pool.shutdown(wait=False, cancel_futures=True)
        if using_default:
            _close_asker()
    return out
