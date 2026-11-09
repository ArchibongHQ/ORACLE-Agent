"""fetch_injuries_aimode.py - Google AI-Mode injuries/suspensions gap-fill.

Standing rule (CLAUDE.md section 6, "Data is never a blocker"): when no keyed
source (API-Football) is wired, today's injury/suspension news is acquired by
asking Google AI Mode ("udm=50") through Playwright - the same surface as
tools/scrape_google_ai.py and tools/fetch_xg_fallback.py, whose
`scrape_google_ai._scrape_url` page loader is REUSED here (no new browser layer).

ONE question per fixture covers BOTH injuries and the match referee, and the raw
answer is cached per fixture per day in `.tmp/aimode/raw_<date>.json`.
tools/fetch_referee_aimode.py reads the same cache, so running both fetchers
costs one Google query per fixture, not two (less captcha risk).

Output, in the shape the existing consumer already reads:
  .tmp/oracle-store/injuries.json
    {"injuries": [{"home","away","home_injuries":[{name,type,reason}],
                   "away_injuries":[...],"home_count","away_count", ...}]}
  (tools/scrape_fixtures.py `_load_injuries_table` -> sidecar `liveInjuries`).
  Entries added here also carry source="google_ai_mode", fetchedAt, evidence
  (raw answer excerpt) and home_status/away_status ("listed"|"none_reported"|
  "unknown"). A side whose status is "unknown" is written with count=null and
  injuries=null (never 0 / []): "the answer did not say" must not read as "no
  injuries" (the legacy reader coerces null to 0 - tools/remerge_sidecar_gaps.py
  re-marks such sides null in the sidecar). Existing entries from another source (API-Football) that list
  players are never overwritten; only a fixture with at least one parsed player
  is merged into the store ("unknown"/"none_reported" stays in the detail file
  so a guess never masquerades as "confirmed no injuries").
  Full per-fixture detail incl. unknowns: .tmp/aimode/injuries_<date>.json

Parsing is conservative: a name needs an explicit status word (out, doubtful,
suspended, injured...) next to it; anything else is `unknown`, never invented.

Google may show a consent overlay (the answer still renders underneath) or a
captcha ("unusual traffic"). A captcha aborts the run (rc=3) - it is never
bypassed.

Run date: --date, else today (UTC). A sidecar whose own date differs (e.g. still
yesterday's file before the day's scrape) is SKIPPED with a clear status line
("skipped: sidecar date X != run date Y"); nothing is queried or written.

Usage:
    python tools/fetch_injuries_aimode.py                       # today (UTC), 40 queries max
    python tools/fetch_injuries_aimode.py --max-queries 5 --sleep-s 8
    python tools/fetch_injuries_aimode.py --offline             # cache only, no browser
    python tools/fetch_injuries_aimode.py --fixture-file answers.json   # canned answers, no browser
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import re
import sys
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

from atomic_io import atomic_replace_with_retry  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SIDECAR_PATH = ROOT / ".tmp" / "fixtures" / "sportybet_today.json"
AIMODE_DIR = ROOT / ".tmp" / "aimode"
STORE_PATH = ROOT / ".tmp" / "oracle-store" / "injuries.json"

SOURCE = "google_ai_mode"
DEFAULT_MAX_QUERIES = 40
DEFAULT_SLEEP_S = 6.0
MAX_EVIDENCE_CHARS = 1500
MAX_EMPTY_STREAK = 3  # consecutive empty answers => Google is not serving us; stop

QUERY_TMPL = (
    "{home} vs {away} ({league}) on {date}: list each team's confirmed injured, "
    "suspended or doubtful players with status, and name the match referee with "
    "that referee's average yellow cards per match this season"
)

# Same virtual/e-soccer and youth/reserve/women exclusions as acquire_daily.py
# (kept local: importing acquire_daily drags in the whole scraper).
_SRL_RE = re.compile(
    r"simulated\s*reality|\bsrl\b|\be-?soccer\b|\besports?\b|virtual\s*(football|soccer|sport)?",
    re.IGNORECASE,
)
_YOUTH_RE = re.compile(
    r"\b(u\d{1,2}|u-\d{1,2}|youth|junior|juniors|reserves?|reservas?|b[\s-]?team|women|womens|wom[ae]n|ladies|femenino|feminino)",
    re.IGNORECASE,
)


def _warn(msg: str) -> None:
    print(f"[aimode] WARN: {msg}", file=sys.stderr)


def utc_now_iso() -> str:
    return datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_today() -> str:
    return datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")


# -- Fixtures ---------------------------------------------------------------

def load_sidecar(path: Path) -> tuple[Optional[str], list[dict]]:
    """(sidecar date, events). Unreadable/malformed -> (None, [])."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, []
    if not isinstance(payload, dict):
        return None, []
    events = payload.get("events")
    date = payload.get("date")
    return (date if isinstance(date, str) else None), (events if isinstance(events, list) else [])


def select_fixtures(
    events: list[dict], date: str, now: Optional[datetime] = None
) -> list[dict]:
    """Senior, real, not-yet-started fixtures for `date`, most-liquid first.

    Priority = marketCount desc (a bigger market book is a proxy for a fixture
    that can actually reach a slip); kickoff asc then eventId break ties so the
    order is deterministic. `now=None` disables the already-started filter.
    """
    out: list[dict] = []
    for ev in events:
        if not isinstance(ev, dict):
            continue
        home, away = ev.get("home"), ev.get("away")
        eid = ev.get("eventId")
        if not (isinstance(home, str) and isinstance(away, str) and eid and home.strip() and away.strip()):
            continue
        if _SRL_RE.search(home) or _SRL_RE.search(away) or _YOUTH_RE.search(home) or _YOUTH_RE.search(away):
            continue
        ko = ev.get("kickoff_utc") if isinstance(ev.get("kickoff_utc"), str) else ""
        if ko:
            if ko[:10] != date:
                continue
            if now is not None:
                try:
                    kt = datetime.strptime(ko, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                    if kt < now:
                        continue
                except ValueError:
                    pass
        mc = ev.get("marketCount")
        out.append({
            "eventId": str(eid),
            "home": home.strip(),
            "away": away.strip(),
            "league": ev.get("league") if isinstance(ev.get("league"), str) else "",
            "kickoff_utc": ko,
            "marketCount": mc if isinstance(mc, (int, float)) else 0,
        })
    out.sort(key=lambda f: (-f["marketCount"], f["kickoff_utc"], f["eventId"]))
    return out


def build_query(fx: dict, date: str) -> str:
    league = fx.get("league") or "football"
    return QUERY_TMPL.format(home=fx["home"], away=fx["away"], league=league, date=date)


# -- Answer extraction --------------------------------------------------------

_PUBLISHERS = {
    "espn", "bbc", "bbc sport", "sky sports", "sports mole", "transfermarkt", "the guardian",
    "goal", "goal.com", "wikipedia", "fotmob", "sofascore", "whoscored", "premier league",
    "reuters", "flashscore", "livescore", "the athletic", "fantasy football scout",
    "physioroom", "football.london", "the sun", "mirror", "marca", "as", "kicker", "l'equipe",
    "google sports data", "show all",
}
_BLOCK_MARKERS = ("unusual traffic", "i'm not a robot", "i’m not a robot", "recaptcha")


def is_blocked_page(text: str) -> bool:
    low = (text or "").lower()
    return any(m in low for m in _BLOCK_MARKERS)


def extract_answer(page_text: str, query: str) -> str:
    """The AI-Mode answer body: text after the echoed query up to the first
    source/publisher block. Falls back to the text after "Search Results", else
    the whole text (the parsers are conservative, so chrome is harmless)."""
    if not page_text:
        return ""
    lines = [ln.replace("\xa0", " ").strip() for ln in page_text.splitlines()]
    probe = query.strip()[:40].lower()
    start = None
    for i, ln in enumerate(lines):
        if probe and ln.lower().startswith(probe):
            start = i + 1
            break
    if start is None:
        for i, ln in enumerate(lines):
            if ln.lower() == "search results":
                start = i + 1
                break
    body = lines[start:] if start is not None else lines
    kept: list[str] = []
    for ln in body:
        low = ln.lower().rstrip(":")
        if low in _PUBLISHERS or low.startswith("would you like"):
            break
        if ln:
            kept.append(ln)
    return "\n".join(kept)


# -- Injuries parsing (pure) ------------------------------------------------

_NAME_TOK = r"[A-ZÀ-ÖØ-Þ][\w'’\-]+"
_PARTICLE = r"(?:de|da|di|do|dos|van|von|der|den|el|al|bin|le|la|ter|ten|mac|mc)"
_NAME = rf"{_NAME_TOK}(?:\s+(?:{_PARTICLE}\s+)*{_NAME_TOK}){{0,3}}"
_ENTRY_PATTERNS = [
    re.compile(rf"^({_NAME})\s*[–—\-]\s*(.+)$"),            # Name - Out (Knee)
    re.compile(rf"^({_NAME})\s*\(([^)]+)\)\s*(.*)$"),                  # Name (hamstring, doubtful)
    re.compile(rf"^({_NAME})\s*:\s*(.+)$"),                            # Name: out with a knee injury
]
_NOT_NAMES = {
    "injuries", "injury", "suspensions", "suspension", "status", "key", "doubts", "doubt",
    "out", "doubtful", "suspended", "injured", "unavailable", "team", "news", "match",
    "referee", "var", "none", "no", "confirmed", "reported", "the", "here", "note",
}
_SUSPENDED_RE = re.compile(r"suspen|banned|\bban\b|red card|serving|yellow[- ]card accumulation", re.I)
_DOUBTFUL_RE = re.compile(
    r"doubt|questionable|fitness test|late test|50[-/ ]?50|touch and go|uncertain|being assessed|"
    r"to be assessed|monitor|race against time|minor knock",
    re.I,
)
_OUT_RE = re.compile(
    r"\bout\b|ruled out|injur|sidelined|\bmiss(?:es|ing)?\b|unavailable|absent|surgery|"
    r"long[- ]term|\bstrain|\bknee|\bhamstring|\bankle|\bcalf|\bquad|\bgroin|\bback\b|\bmuscle|"
    r"\bknock|\billness|\bsick|\bacl\b|\bfracture|\bbroken",
    re.I,
)
_NONE_RE = re.compile(
    r"\bno\s+(?:known|reported|confirmed|major|new|fresh|significant|injury|injuries|"
    r"suspensions?|absences?)\b|\bfull[- ]strength\b|\bfull squad\b|\bnone\s+(?:reported|listed)\b",
    re.I,
)
_PROSE_LEAD_RE = re.compile(
    r"(?:sidelined|injured|doubtful|unavailable|absent|missing|suspended|out)[^:\n]{0,60}?"
    r"(?:including|such as|namely|:)\s+(.+)$",
    re.I,
)


def _key(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def _strip_md(line: str) -> str:
    s = line.strip()
    s = re.sub(r"^[#>\s]+", "", s)
    s = re.sub(r"^(?:[-*•·]\s+|\d+[.)]\s+)", "", s)
    s = s.replace("**", "").replace("__", "").replace("`", "")
    return s.strip()


def _match_team(line: str, home: str, away: str) -> Optional[str]:
    """'home' / 'away' if `line` is a short heading naming exactly that team."""
    core = line.rstrip(":").strip()
    if not core or len(core.split()) > 7 or re.search(r"\d", core):
        return None
    lk = _key(core)
    best: Optional[str] = None
    best_len = 0
    for side, team in (("home", home), ("away", away)):
        tk = _key(team)
        if not tk:
            continue
        hit = tk in lk or (len(lk) >= 5 and tk.startswith(lk))
        if hit and len(tk) > best_len:
            best, best_len = side, len(tk)
    return best


def classify(detail: str) -> Optional[str]:
    """'suspended' | 'doubtful' | 'out' | None (no status word -> not an entry)."""
    if _SUSPENDED_RE.search(detail):
        return "suspended"
    if _DOUBTFUL_RE.search(detail):
        return "doubtful"
    if _OUT_RE.search(detail):
        return "out"
    return None


def _split_top_level(s: str) -> list[str]:
    parts: list[str] = []
    depth, cur = 0, []
    for ch in s:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        if ch in ";," and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur))
    return [p.strip() for p in parts if p.strip()]


_STATUS_WORDS_RE = re.compile(r"\b(?:ruled out|out|doubtful|suspended|injured|questionable)\b", re.I)


def _clean_reason(detail: str, status: str) -> str:
    r = _STATUS_WORDS_RE.sub("", detail)
    r = re.sub(r"\(\s*\)", "", r)  # parens emptied by the status strip, e.g. "Quad ()"
    paren = re.search(r"\(([^)]+)\)", r)
    r = paren.group(1) if paren else r
    r = re.sub(r"\s+", " ", r).strip(" -\u2013\u2014:;,.").strip()
    return "" if r.lower() == "unspecified" else r


def _parse_piece(piece: str, teams: set[str]) -> Optional[dict]:
    piece = piece.strip().rstrip(".").strip()
    for pat in _ENTRY_PATTERNS:
        m = pat.match(piece)
        if not m:
            continue
        name = m.group(1).strip()
        detail = " ".join(g for g in m.groups()[1:] if g).strip()
        first = name.split()[0].lower()
        if name.lower() in _NOT_NAMES or first in _NOT_NAMES or _key(name) in teams:
            return None
        status = classify(detail)
        if status is None:
            return None
        return {"name": name, "type": status, "reason": _clean_reason(detail, status)}
    return None


def _parse_prose_list(line: str, teams: set[str]) -> list[dict]:
    """'... sidelined and doubtful players including A, B and C ...' -> names only,
    type 'unspecified' (the answer gave no per-player status)."""
    m = _PROSE_LEAD_RE.search(line)
    if not m:
        return []
    tail = re.split(r"\.\s|\bFor\b|\bplease\b", m.group(1))[0]
    names: list[dict] = []
    for part in re.split(r",|\band\b", tail):
        part = part.strip(" .")
        if re.fullmatch(_NAME, part) and _key(part) not in teams and part.lower() not in _NOT_NAMES:
            names.append({"name": part, "type": "unspecified", "reason": ""})
    return names


def _dedupe(players: list[dict]) -> list[dict]:
    seen, out = set(), []
    for p in players:
        k = p["name"].lower()
        if k not in seen:
            seen.add(k)
            out.append(p)
    return out


def parse_injuries_answer(answer: str, home: str, away: str) -> dict:
    """Structured injuries from an AI-Mode answer.

    Returns {"home": [...], "away": [...], "home_status", "away_status", "status"}
    where each *_status is 'listed' | 'none_reported' | 'unknown' and `status` is
    'found' | 'none_reported' | 'unknown'. Players are {name, type, reason} with
    type in out|doubtful|suspended|unspecified. Never invents: no explicit status
    word next to a name -> that name is dropped.
    """
    teams = {_key(home), _key(away)}
    players: dict[str, list[dict]] = {"home": [], "away": []}
    none_side: dict[str, bool] = {"home": False, "away": False}
    side: Optional[str] = None
    global_none = False

    for raw in (answer or "").splitlines():
        line = _strip_md(raw)
        if not line:
            continue
        # Inline "Team: A (x), B (y)" - heading with content after the colon.
        if ":" in line:
            head, _, rest = line.partition(":")
            hs = _match_team(head, home, away)
            if hs and rest.strip():
                side, line = hs, rest.strip()
            elif _match_team(line, home, away):
                side = _match_team(line, home, away)
                continue
        else:
            hs = _match_team(line, home, away)
            if hs and classify(line) is None:
                side = hs
                continue
        found: list[dict] = []
        for piece in _split_top_level(line):
            e = _parse_piece(piece, teams)
            if e:
                found.append(e)
        if not found:
            found = _parse_prose_list(line, teams)
        if not found and _NONE_RE.search(line) and not re.search(r"\b(?:but|however|except|although)\b", line, re.I):
            if side:
                none_side[side] = True
            else:
                global_none = True
            continue
        if found and side:
            players[side].extend(found)

    for s in ("home", "away"):
        players[s] = _dedupe(players[s])

    def side_status(s: str) -> str:
        if players[s]:
            return "listed"
        if none_side[s] or global_none:
            return "none_reported"
        return "unknown"

    hs, as_ = side_status("home"), side_status("away")
    if hs == "listed" or as_ == "listed":
        status = "found"
    elif hs == "none_reported" and as_ == "none_reported":
        status = "none_reported"
    else:
        status = "unknown"
    return {"home": players["home"], "away": players["away"],
            "home_status": hs, "away_status": as_, "status": status}


# -- Cache + live asker ---------------------------------------------------

def cache_path(date: str, out_dir: Path = AIMODE_DIR) -> Path:
    return out_dir / f"raw_{date}.json"


def load_json(path: Path, default: Any) -> Any:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    return data if isinstance(data, type(default)) else default


def write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    atomic_replace_with_retry(tmp, path)


class LiveAsker:
    """One headless Chromium context reused for every query (same launch args,
    UA and GPU-safety as scrape_google_ai). Sequential by design."""

    def __init__(self, wait_ms: int = 4000):
        self.wait_ms = wait_ms
        self._loop = asyncio.new_event_loop()
        self._pw = self._browser = self._ctx = None
        self._sgai = None

    def start(self) -> None:
        import scrape_google_ai as sgai
        if not sgai.HAS_PLAYWRIGHT:
            raise RuntimeError("playwright not installed")
        self._sgai = sgai
        self._loop.run_until_complete(self._start())

    async def _start(self) -> None:
        from playwright.async_api import async_playwright
        sgai = self._sgai
        self._pw = await async_playwright().start()
        self._browser = await self._pw.chromium.launch(headless=True, args=sgai._launch_args())
        self._ctx = await self._browser.new_context(
            user_agent=sgai._CHROME_UA,
            viewport={"width": 1280, "height": 900},
            locale="en-GB",
            extra_http_headers={"Accept-Language": "en-GB,en;q=0.9"},
        )
        await self._ctx.add_init_script("Object.defineProperty(navigator,'webdriver',{get:()=>undefined})")

    def ask(self, query: str) -> Optional[str]:
        url = self._sgai._GOOGLE_AI_MODE.format(q=urllib.parse.quote_plus(query))
        try:
            res = self._loop.run_until_complete(self._sgai._scrape_url(self._ctx, url, self.wait_ms))
        except Exception as exc:  # noqa: BLE001 - one bad page never kills the run
            _warn(f"query failed: {exc}")
            return None
        return (res or {}).get("text") or ""

    def close(self) -> None:
        async def _close() -> None:
            if self._browser:
                await self._browser.close()
            if self._pw:
                await self._pw.stop()
        async def _drain() -> None:
            # Let the driver subprocess transport/pipes finish closing and cancel any
            # leftover task (playwright Connection.run) BEFORE the loop is discarded;
            # otherwise exit prints "closed pipe" / "Task was destroyed" noise.
            await asyncio.sleep(0.25)
            me = asyncio.current_task()
            rest = [t for t in asyncio.all_tasks() if t is not me and not t.done()]
            for t in rest:
                t.cancel()
            if rest:
                await asyncio.gather(*rest, return_exceptions=True)
            await self._loop.shutdown_asyncgens()
            await asyncio.sleep(0.1)
        try:
            self._loop.run_until_complete(_close())
        except Exception:  # noqa: BLE001
            pass
        try:
            self._loop.run_until_complete(_drain())
        except Exception:  # noqa: BLE001
            pass
        self._loop.close()


def collect_answers(
    fixtures: list[dict],
    date: str,
    cache_file: Path,
    ask: Optional[Callable[[str], Optional[str]]],
    max_queries: int = DEFAULT_MAX_QUERIES,
    sleep_s: float = DEFAULT_SLEEP_S,
    sleep: Callable[[float], None] = time.sleep,
    deadline: Optional[float] = None,
) -> dict:
    """Fill the per-day raw-answer cache. Cached fixtures are never re-queried.

    `ask=None` (offline) never queries. The cache is rewritten after every
    query so a timeout/kill keeps all progress. Returns run stats; `blocked`
    is True when a captcha page was seen (the run stops, nothing is bypassed).
    `deadline` (a time.monotonic() value) stops new queries once passed
    (`stats["deadline"]`), so a time-boxed caller exits cleanly instead of being
    killed mid-browser. Cached fixtures do NOT count against max_queries, so a
    second fetcher sharing this cache must run offline (ask=None) or it would get
    a fresh budget of its own - one shared per-run budget, enforced by the callers.
    """
    cache = load_json(cache_file, {})
    stats = {"cached": 0, "queried": 0, "empty": 0, "over_cap": 0, "blocked": False,
             "offline": ask is None, "deadline": False}
    empty_streak = 0
    for fx in fixtures:
        eid = fx["eventId"]
        if eid in cache:
            stats["cached"] += 1
            continue
        if ask is None:
            continue
        if stats["queried"] >= max_queries:
            stats["over_cap"] += 1
            continue
        if deadline is not None and time.monotonic() >= deadline:
            stats["deadline"] = True
            stats["over_cap"] += 1
            continue
        if stats["queried"]:
            sleep(max(0.0, sleep_s) + random.uniform(0, 2))
        query = build_query(fx, date)
        text = ask(query)
        stats["queried"] += 1
        if text is not None and is_blocked_page(text):
            stats["blocked"] = True
            _warn("Google served a captcha/unusual-traffic page - stopping (not bypassing)")
            break
        if text is None:
            empty_streak += 1
        else:
            answer = extract_answer(text, query)
            if not answer:
                stats["empty"] += 1
                empty_streak += 1
            else:
                empty_streak = 0
            cache[eid] = {
                "home": fx["home"], "away": fx["away"], "league": fx["league"],
                "query": query, "answer": answer[:4000], "source": SOURCE,
                "fetchedAt": utc_now_iso(),
            }
            write_json_atomic(cache_file, cache)
        if empty_streak >= MAX_EMPTY_STREAK:
            _warn(f"{MAX_EMPTY_STREAK} consecutive empty answers - stopping")
            break
    return stats


# -- Output ------------------------------------------------------------------

def evidence_excerpt(answer: str) -> str:
    return " ".join(answer.split())[:MAX_EVIDENCE_CHARS]


def build_entries(fixtures: list[dict], cache: dict) -> list[dict]:
    """Detail rows (incl. unknown) for every fixture that has a cached answer."""
    rows = []
    for fx in fixtures:
        c = cache.get(fx["eventId"])
        if not c:
            continue
        p = parse_injuries_answer(c.get("answer", ""), fx["home"], fx["away"])
        # An "unknown" side (the answer said nothing about it) is written as null
        # count / null list, never 0 / []: 0 would read as "confirmed no injuries".
        h_unk, a_unk = p["home_status"] == "unknown", p["away_status"] == "unknown"
        rows.append({
            "eventId": fx["eventId"], "home": fx["home"], "away": fx["away"],
            "league": fx["league"], "source": SOURCE, "fetchedAt": c.get("fetchedAt", ""),
            "status": p["status"], "home_status": p["home_status"], "away_status": p["away_status"],
            "home_injuries": None if h_unk else p["home"], "away_injuries": None if a_unk else p["away"],
            "home_count": None if h_unk else len(p["home"]), "away_count": None if a_unk else len(p["away"]),
            "evidence": evidence_excerpt(c.get("answer", "")),
        })
    return rows


def merge_into_store(rows: list[dict], store_path: Path) -> int:
    """Merge 'found' rows into the consumer file; returns rows added/replaced.
    Never overwrites a non-AI-mode entry that already lists players."""
    store = load_json(store_path, {})
    existing = store.get("injuries") if isinstance(store.get("injuries"), list) else []
    index = {(_key(e.get("home", "")), _key(e.get("away", ""))): i
             for i, e in enumerate(existing) if isinstance(e, dict)}
    changed = 0
    for r in rows:
        if r["status"] != "found":
            continue
        entry = {k: r[k] for k in (
            "home", "away", "home_injuries", "away_injuries", "home_count", "away_count",
            "home_status", "away_status", "source", "fetchedAt", "evidence")}
        entry["fixture_id"] = r["eventId"]
        k = (_key(r["home"]), _key(r["away"]))
        i = index.get(k)
        if i is None:
            index[k] = len(existing)
            existing.append(entry)
            changed += 1
        else:
            old = existing[i]
            if old.get("source") != SOURCE and (old.get("home_count") or old.get("away_count")):
                continue
            existing[i] = entry
            changed += 1
    if changed:
        store["injuries"] = existing
        write_json_atomic(store_path, store)
    return changed


# -- CLI -----------------------------------------------------------------------

def load_fixture_file(path: Path) -> dict[str, str]:
    """{eventId: answer text | {"answer": ...}} -> {eventId: answer}."""
    raw = load_json(path, {})
    out = {}
    for k, v in raw.items():
        a = v.get("answer") if isinstance(v, dict) else v
        if isinstance(a, str):
            out[str(k)] = a
    return out


def seed_cache_from_file(fixtures: list[dict], answers: dict[str, str], date: str, cache_file: Path) -> int:
    cache = load_json(cache_file, {})
    n = 0
    for fx in fixtures:
        a = answers.get(fx["eventId"])
        if a is None or fx["eventId"] in cache:
            continue
        cache[fx["eventId"]] = {
            "home": fx["home"], "away": fx["away"], "league": fx["league"],
            "query": build_query(fx, date), "answer": a[:4000], "source": SOURCE,
            "fetchedAt": utc_now_iso(),
        }
        n += 1
    if n:
        write_json_atomic(cache_file, cache)
    return n


def add_common_args(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("--date", help="Run date YYYY-MM-DD (default: today UTC); a sidecar of another date is skipped")
    ap.add_argument("--sidecar", default=str(SIDECAR_PATH))
    ap.add_argument("--out-dir", default=str(AIMODE_DIR), help="Raw cache + detail files")
    ap.add_argument("--max-queries", type=int, default=DEFAULT_MAX_QUERIES,
                    help=f"Live Google queries per run (default {DEFAULT_MAX_QUERIES})")
    ap.add_argument("--sleep-s", type=float, default=DEFAULT_SLEEP_S, help="Pause between queries (+0-2s jitter)")
    ap.add_argument("--wait-ms", type=int, default=4000)
    ap.add_argument("--deadline-s", type=float, default=0.0,
                    help="Stop starting new live queries after this many seconds (0 = no limit)")
    ap.add_argument("--offline", action="store_true", help="Never open a browser; parse the cache only")
    ap.add_argument("--fixture-file", help="JSON {eventId: answer text}; seeds the cache, implies --offline")
    ap.add_argument("--include-started", action="store_true", help="Do not skip fixtures already kicked off")
    ap.add_argument("--no-store", action="store_true", help="Write the detail file only, do not touch oracle-store")


def prepare(args: argparse.Namespace) -> tuple[str, list[dict], Path, dict]:
    """Shared run: resolve date+fixtures, fill the raw cache (live unless offline)."""
    sidecar_date, events = load_sidecar(Path(args.sidecar))
    date = args.date or utc_today()
    out_dir = Path(args.out_dir)
    cfile = cache_path(date, out_dir)
    if sidecar_date and sidecar_date != date:
        # e.g. the 07:00 gap-fill runs before the day's scrape: the file on disk is
        # yesterday's. Say so instead of silently selecting zero fixtures.
        msg = f"skipped: sidecar date {sidecar_date} != run date {date} (no queries, nothing written)"
        _warn(msg)
        return date, [], cfile, {"offline": True, "cached": 0, "queried": 0, "empty": 0, "over_cap": 0,
                                 "blocked": False, "deadline": False, "skipped": msg}
    now = None if args.include_started else datetime.now(tz=timezone.utc)
    fixtures = select_fixtures(events, date, now)
    if args.fixture_file:
        seed_cache_from_file(fixtures, load_fixture_file(Path(args.fixture_file)), date, cfile)
    asker: Optional[LiveAsker] = None
    stats: dict = {"offline": True, "cached": 0, "queried": 0, "empty": 0, "over_cap": 0, "blocked": False,
                   "deadline": False}
    if not (args.offline or args.fixture_file) and fixtures:
        try:
            asker = LiveAsker(args.wait_ms)
            asker.start()
        except Exception as exc:  # noqa: BLE001 - playwright missing / launch failure
            _warn(f"cannot start browser ({exc}); parsing cache only")
            asker = None
            stats["browser_error"] = str(exc)
    try:
        deadline = time.monotonic() + args.deadline_s if args.deadline_s and args.deadline_s > 0 else None
        run = collect_answers(fixtures, date, cfile, asker.ask if asker else None,
                              args.max_queries, args.sleep_s, deadline=deadline)
        stats.update(run)
    finally:
        if asker:
            asker.close()
    return date, fixtures, cfile, stats


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Google AI-Mode injuries/suspensions gap-fill.")
    add_common_args(ap)
    ap.add_argument("--store", default=str(STORE_PATH), help="Consumer file merged into (oracle-store/injuries.json)")
    args = ap.parse_args(argv)
    date, fixtures, cfile, stats = prepare(args)
    if stats.get("skipped"):
        print(f"[aimode-injuries] {date}: {stats['skipped']}")
        return 0
    rows = build_entries(fixtures, load_json(cfile, {}))
    detail = Path(args.out_dir) / f"injuries_{date}.json"
    write_json_atomic(detail, {"date": date, "source": SOURCE, "generatedAt": utc_now_iso(),
                               "entries": rows})
    merged = 0 if args.no_store else merge_into_store(rows, Path(args.store))
    found = sum(1 for r in rows if r["status"] == "found")
    print(f"[aimode-injuries] {date}: fixtures={len(fixtures)} cached={stats['cached']} "
          f"queried={stats['queried']} over_cap={stats['over_cap']} parsed={len(rows)} "
          f"found={found} merged_to_store={merged} -> {detail}")
    if stats.get("blocked"):
        print("[aimode-injuries] BLOCKED by Google captcha/unusual-traffic page; not bypassed", file=sys.stderr)
        return 3
    if stats.get("browser_error") and not rows:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
