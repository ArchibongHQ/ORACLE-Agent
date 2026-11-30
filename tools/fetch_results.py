"""Fetch final results for one board date from SportyBet's no-auth gismo host.

WHY THIS EXISTS (2026-10-16): `tools/settle_daily.py` deliberately does not fetch. The nightly
learning loop used to feed it only today's sidecar, which matched 0 of 72 / 0 of 90 fixtures on
the 10-13 / 10-14 boards, so `.tmp/learning/outcomes.jsonl` stayed 0 bytes. This tool resolves
results by the board's own event id and writes the normalised "recorded" shape that
`settle_daily.read_recorded_results` already reads (`--recorded-results`).

    py -3 tools/fetch_results.py --date YYYY-MM-DD [--out .tmp/results/results_YYYY-MM-DD.json]

HOW A RESULT IS FOUND (matched by id ONLY, never by team name)
  1. `.tmp/oracle_engine/method_<date>.json` -> `records[]` -> `eventId` ("sr:match:<N>"), home,
     away, kickoff_utc. The method/inputs files store NO team uid, so it is fetched.
  2. VERIFIED LIVE 2026-10-16 (sr:match:74172952, Alkmaar v Hapoel Be'er Sheva):
     `scrape_fixtures._gismo_doc("match_info/<N>")` -> `match.teams.{home,away}.{uid,_id}`
     (home uid 2950 / _id 374037). That is the same read `scrape_fixtures` does before its
     step 11. No auth host is involved.
  3. `scrape_fixtures._lastx_doc_for(uid, _id)` -> the gismo `stats_team_lastxextended` document:
     `matches[]` (30, most recent first) with `_id`, `result {home, away, period}`,
     `periods {ft, p1}`, `corners {home, away}`, `teams`, `time {date, uts}`. The entry whose
     `_id` == <N> is the fixture (it was entry 0 on the day after the match). Team docs are
     cached by uid per run; calls are paced by `scrape_fixtures._SB_PACE`.
  4. The home team's document is tried first; if it lacks the match the away team's is tried.
  5. Full time comes from `periods.ft` (90 minutes, what the markets settle on), falling back to
     `result`; half time from `periods.p1`.
  6. §23.13 (WS9-E): the fixture's OWN counts are read from the separate gismo
     `match_details/<N>` document — cards (FT + 1H, plus the yellow/red splits), offsides,
     fouls, shots, shots on target and first-half corners — through the parser and the
     forever-cache `tools/scrape_fixtures.py` already owns (`_fetch_match_details` /
     `_parse_match_details_counts`). Reusing them keeps ONE definition of that feed. The
     fetch is non-fatal: if it fails the counts are simply ABSENT (never zero-filled) and
     the resolved score is still written.

OUTCOME COUNTS: `fixtures` (board records), `resolved` (a played result was emitted), `unplayed`
(kickoff still in the future, match absent from both docs, or entry has no result: not played /
postponed), `errors` (match_info or both team documents could not be fetched). A `match_details`
failure is NOT an error: the fixture resolved, so it is `resolved` with those counts absent.

EXIT CODES: 0 on a normal run, even with resolved=0 or gismo unreachable (an empty result set is
written, but an existing non-empty file is never clobbered by an all-error run). Non-zero (2) only
for bad arguments or a missing method file.

NO SECOND CORNER SOURCE (probed live 2026-10-17, plan L3): `stats_match_stats/<N>` is NOT a team
statistics document. For finished matches in 5 leagues (UEL x2, Ligue 3, Egyptian 2nd Div,
Kazakh Pervaya Liga, Honduras/Nicaragua) it returns `match.{teams.{home,away}.players{<pid>:
{stats{minutes,starting,shots_on_goal,shots_off_goal,saves,yellow_cards,goals,assists}}}, periods,
result}` only: no `corners` key anywhere, and no team-level stats block. Small leagues return no
`players` at all. So it cannot fill missing corners; lastx stays the only corner source. Real
captures: tools/fixtures/gismo_probes/stats_match_stats_{74172980,72523980,69854900}.json (probe evidence, not parser fixtures).

RERUNS MAKE PROGRESS (2026-10-18 audit): records with no `candidates` are skipped (never analysed,
so nothing to learn from); event ids already resolved in the existing output file are carried over
without a fetch; ids a run could not attempt (deadline / gismo outage) are listed in
`header.deferred` and tried first on the next run.

SECOND SOURCE (owner decision D7, 2026-11-30): BetExplorer's day-results page is a second,
independent FINAL-SCORE source (best effort; its failure never changes the flow above). Matched to
the board's fixtures by normalised team names + date (never by id). Validated 2026-11-29: gismo
lacked a score for 67 fixtures, BetExplorer filled them and confirmed 440 others.
  - gismo has a score, BetExplorer agrees        -> kept, tagged `confirmed_by: "betexplorer"`.
  - gismo has no score, BetExplorer has one      -> row written with `source: "betexplorer"`
    (full time + half time only; corners/cards are ABSENT, never zero-filled). A later run retries
    gismo for these rows so the richer counts can still arrive.
  - both have a score and they DISAGREE          -> DISPUTED: no result is written (ungraded), the
    pair of scores is logged and listed in `header.disputed`; a rerun keeps it held while the
    scores stay as they were and BetExplorer cannot re-check.
  Only plain 90-minute `d:d` rows count: postponed / cancelled / abandoned / awarded and
  extra-time / penalty rows are skipped, never read as 0-0. Women's and youth/reserve sides only
  match their own kind. `ORACLE_RESULTS_SECOND_SOURCE=off` disables it.

MANUAL FALLBACK when gismo is unreachable for days: `tools/scrape_match_results.py` (not called
automatically).
"""
from __future__ import annotations

import argparse
import html as _html
import json
import os
import re
import sys
import threading
import time
import unicodedata
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

try:
    from lib.team_names import normalise_team as _normalise_team
except ImportError:  # repo root on sys.path instead of tools/
    from tools.lib.team_names import normalise_team as _normalise_team

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "gismo-lastx"
SECOND_SOURCE = "betexplorer"
#: Seconds between BetExplorer page requests (politeness: >= 2 s) and per-request timeout.
BE_PACE_SEC = 2.0
BE_TIMEOUT_SEC = 20
BE_URL = "https://www.betexplorer.com/football/results/?year={y}&month={m}&day={d}"
BE_USER_AGENT = "ORACLE-results-crosscheck/1.0 (personal football research; low-volume, 2+ s between requests)"
#: Stop spending time once gismo looks down: this many consecutive FETCH FAILURES (network
#: exceptions, not "no such match"), or this many seconds in total (below the worker's 10 min timeout).
MAX_CONSECUTIVE_ERRORS = 8
DEADLINE_SEC = 480
#: Real Sportradar match ids are 7-8 digits. Anything shorter, or starting "1111", is a
#: synthetic/test id gismo has never heard of: an unknown match_info for it is NOT an outage.
_REAL_ID_MIN_DIGITS = 7
#: Substrings of a lastx `status` that mean the match was not played to a result.
_NOT_PLAYED_STATUS = ("abandon", "cancel", "postpone", "walkover", "walk over")


def _is_synthetic_id(n: str) -> bool:
    return len(n) < _REAL_ID_MIN_DIGITS or n.startswith("1111")


def _sf():
    """Import scrape_fixtures lazily (it pulls in playwright/dns_bootstrap); tests never need it."""
    tools_dir = str(Path(__file__).resolve().parent)
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    import scrape_fixtures  # noqa: PLC0415

    return scrape_fixtures


def _match_info_ids(n: str) -> Optional[dict]:
    """`{home: {uid, id}, away: {uid, id}}` from gismo `match_info/<N>`, or None."""
    sf = _sf()
    doc = sf._gismo_doc(f"match_info/{n}")
    time.sleep(sf._SB_PACE)
    teams = ((doc or {}).get("match") or {}).get("teams") or {}
    out: dict = {}
    for side in ("home", "away"):
        t = teams.get(side) or {}
        uid, tid = t.get("uid"), t.get("_id")
        out[side] = {
            "uid": int(uid) if str(uid).isdigit() else None,
            "id": int(tid) if str(tid).isdigit() else None,
        }
    if not any(out[s]["uid"] is not None or out[s]["id"] is not None for s in out):
        return None
    return out


def _lastx(uid: Optional[int], tid: Optional[int]) -> Optional[dict]:
    sf = _sf()
    doc = sf._lastx_doc_for(uid, tid)
    time.sleep(sf._SB_PACE)
    return doc


def _int(v: Any) -> Optional[int]:
    if isinstance(v, bool) or v is None:
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _pair(d: Any) -> Optional[dict]:
    if not isinstance(d, dict):
        return None
    h, a = _int(d.get("home")), _int(d.get("away"))
    return {"home": h, "away": a} if h is not None and a is not None else None


def _find_match(doc: Optional[dict], n: str) -> Optional[dict]:
    for m in (doc or {}).get("matches") or []:
        if isinstance(m, dict) and str(m.get("_id") or m.get("id") or "") == n:
            return m
    return None


def _result_from_match(m: dict) -> Optional[dict]:
    """Full/half-time scores + corners (+ shots on target) from one lastx `matches[]` entry,
    or None when the entry carries no played result (walkover / cancelled / postponed /
    abandoned entries carry a placeholder score that must never be graded)."""
    if any(m.get(k) for k in ("canceled", "cancelled", "postponed", "walkover")):
        return None
    status = m.get("status")
    status = status.get("name") if isinstance(status, dict) else status
    if isinstance(status, str) and any(w in status.lower() for w in _NOT_PLAYED_STATUS):
        return None
    ft = _pair((m.get("periods") or {}).get("ft"))
    if ft is None:
        # `result` is the final score: it includes extra time / penalties (period "ot"/"ap"),
        # which 90-minute markets must not settle on. Only a normal-time result is a fallback.
        res = m.get("result")
        if isinstance(res, dict) and res.get("period") == "nt":
            ft = _pair(res)
    if ft is None:
        return None
    ht = _pair((m.get("periods") or {}).get("p1"))
    return {
        "home_goals": ft["home"],
        "away_goals": ft["away"],
        "home_goals_ht": ht["home"] if ht else None,
        "away_goals_ht": ht["away"] if ht else None,
        "corners": _pair(m.get("corners")),
        "shots_on_target": _pair(m.get("shotsontarget")),
    }


#: §23.13 (WS9-E) recorded count stats, each written as a `{home, away}` pair.
#: `cards` is handled separately: it carries the halves and the colour splits.
_COUNT_STATS = ("offsides", "fouls", "shots", "sot", "corners_1h")


def _tup(v: Any) -> Optional[tuple[int, int]]:
    """`(home, away)` ints from a `(home, away)` sequence, else None."""
    if isinstance(v, (list, tuple)) and len(v) == 2:
        h, a = _int(v[0]), _int(v[1])
        if h is not None and a is not None:
            return (h, a)
    return None


def _counts_to_recorded(counts: Optional[dict]) -> dict:
    """Recorded specials fields from `_parse_match_details_counts` output.

    §23.13 WS9-E. `cards` is `{home, away, home_1h, away_1h, yellow, red}` — the
    card COUNTS are yellow + red combined (a straight red is a card too), and the
    colour splits are kept so booking points (`10·yellow + 25·red`, computed at
    GRADING time, `tools/settlement/grading.py`) have their raw inputs. Every
    other stat is a plain `{home, away}` pair. A stat the feed did not supply is
    OMITTED, never zero-filled: settlement then reads it as None and reports the
    market unsettleable rather than grading on a made-up 0.
    """
    if not isinstance(counts, dict) or not counts:
        return {}
    out: dict = {}
    yellow, red = _tup(counts.get("yellow")), _tup(counts.get("red"))
    cards = _tup(counts.get("cards"))
    if yellow is not None and red is not None:
        cards = (yellow[0] + red[0], yellow[1] + red[1])
    if cards is not None or yellow is not None or red is not None:
        block: dict = {}
        if cards is not None:
            block["home"], block["away"] = cards
        first_half = _tup(counts.get("cards_1h"))
        if first_half is not None:
            block["home_1h"], block["away_1h"] = first_half
        if yellow is not None:
            block["yellow"] = {"home": yellow[0], "away": yellow[1]}
        if red is not None:
            block["red"] = {"home": red[0], "away": red[1]}
        out["cards"] = block
    for stat in _COUNT_STATS:
        pair = _tup(counts.get(stat))
        if pair is not None:
            out[stat] = {"home": pair[0], "away": pair[1]}
    return out


def _match_details_counts(n: str) -> Optional[dict]:
    """Parsed per-match counts from gismo `match_details/<n>`, or None.

    Reuses the scraper's forever-cached fetch (`_fetch_match_details`) and its
    parser (`_parse_match_details_counts`); neither is duplicated here. The
    document is keyed by the MATCH id, so nothing but `<n>` is needed (unlike the
    lastx documents, which are keyed by team).
    """
    sf = _sf()
    return sf._parse_match_details_counts(sf._fetch_match_details(n) or {})


def _specials_fields(n: str) -> dict:
    """Recorded specials fields for match `<n>`, or `{}` on ANY failure.

    Non-fatal by construction, in this file's error style: the score is already
    resolved and MUST still be written when `match_details` is unreachable or its
    document is malformed. Such a failure is reported on stderr and is NOT
    counted as an `errors` fixture — the result itself was not an error — and it
    never raises.
    """
    try:
        return _counts_to_recorded(_match_details_counts(n))
    except Exception as e:  # noqa: BLE001 (a counts failure must never lose a score)
        print(f"[fetch_results] match_details {n} failed: {e}", file=sys.stderr)
        return {}


def _player_shots_field(n: str) -> dict:
    """`{"player_shots": {...}}` from gismo `stats_match_stats/<n>` (structured source only; the Google AI Mode
    fallback is `tools/fetch_player_shots.py`, too slow for a full slate), or `{}` on any failure or no players.
    One extra gismo request per resolved fixture; `ORACLE_PLAYER_SHOTS=off` skips it."""
    if os.environ.get("ORACLE_PLAYER_SHOTS", "on").strip().lower() == "off":
        return {}
    try:
        sf = _sf()                      # also puts tools/ on sys.path
        from fetch_player_shots import parse_gismo_players  # noqa: PLC0415
        players = parse_gismo_players(sf._gismo_doc(f"stats_match_stats/{n}"))
        return {"player_shots": players} if players else {}
    except Exception as e:  # noqa: BLE001 (never lose a score over player stats)
        print(f"[fetch_results] stats_match_stats {n} failed: {e}", file=sys.stderr)
        return {}


def _kickoff_in_future(iso: Any, now: datetime) -> bool:
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return False
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt > now


def results_workers() -> int:
    """Parallel gismo fetches (ORACLE_RESULTS_WORKERS, default 8, 1-8). Plain HTTP, no browser pages (the 4-page cap is
    for Playwright). Measured 2026-11-08 on the 895-fixture 11-07 slate: 1 worker 157 resolved in 480 s, 4 workers 420,
    8 workers ~1.7 fixtures/s (467 in 279 s, 0 errors) - about 815 per 480 s run; the rest go first next run."""
    try:
        return min(8, max(1, int(os.environ.get("ORACLE_RESULTS_WORKERS") or 8)))
    except ValueError:
        return 8


# ── Second final-score source: BetExplorer day-results page (D7, 2026-11-30) ─────────────────────

_BE_TR = re.compile(r"<tr\b([^>]*)>(.*?)</tr>", re.S)
_BE_DT = re.compile(r'data-dt="(\d{1,2}),(\d{1,2}),(\d{4})')
_BE_TT = re.compile(r'class="table-main__tt">.*?<a href="[^"]*">(.*?)</a>', re.S)
_BE_RES = re.compile(r'class="table-main__result">(.*?)</td>', re.S)
_BE_PART = re.compile(r'class="table-main__partial"[^>]*>(.*?)</td>', re.S)
_BE_TOURN = re.compile(r'class="table-main__tournament"[^>]*>(.*?)</a>', re.S)
_BE_SCORE = re.compile(r"(\d{1,2}):(\d{1,2})")
#: Words that make a side a DIFFERENT team from the senior men's club of the same name.
_KIND_MARKERS = frozenset({"w", "women", "ladies", "fem", "u17", "u18", "u19", "u20", "u21", "u23",
                           "ii", "iii", "b", "res", "reserves", "youth"})
#: Club-form filler that carries no identity (kept in step with the 2026-11-29 validation helper).
_NAME_STOP = frozenset({
    "fc", "cf", "sc", "ac", "cd", "ca", "club", "de", "afc", "fk", "sk", "if", "bk", "the", "rj", "sp", "rs",
    "mg", "pr", "sv", "vfl", "vfb", "tsg", "fsv", "as", "us", "ss", "ud", "rcd", "real", "atletico", "sporting",
    "deportivo", "united", "city", "utd", "al", "el", "fbc", "calcio", "ec", "se", "cr", "aa", "ad", "cs", "csd",
    "rc", "sd", "ue", "nk", "hnk", "jk"})


def _strip_tags(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s)).strip()


def parse_betexplorer_day(page: str) -> list[dict]:
    """Finished plain-score rows of a BetExplorer day-results page.

    One `<tr>` at a time, so a row without a result (not started) can never swallow the next row.
    A page lists roughly the day before, the day and the day after; each row carries its own
    `data-dt` date (site time). Only a bare `d:d` result counts: `POSTP.`, `CAN.`, `ABN.`,
    `AWA.` and `AET` / `AfP` (extra time / penalties: not the 90-minute score) are skipped, so
    they can never be read as 0-0 or graded.
    """
    rows: list[dict] = []
    league = ""
    for attrs, body in _BE_TR.findall(page):
        tm = _BE_TOURN.search(body)
        if tm:
            league = _html.unescape(_strip_tags(tm.group(1)))
            continue
        dt, tt, res = _BE_DT.search(attrs), _BE_TT.search(body), _BE_RES.search(body)
        if not (dt and tt and res):
            continue
        sm = _BE_SCORE.fullmatch(_strip_tags(res.group(1)))
        if not sm:
            continue
        row = {
            "teams": _html.unescape(_strip_tags(tt.group(1))), "league": league,
            "date": f"{dt.group(3)}-{int(dt.group(2)):02d}-{int(dt.group(1)):02d}",
            "hg": int(sm.group(1)), "ag": int(sm.group(2)), "hg_ht": None, "ag_ht": None,
        }
        pm = _BE_PART.search(body)
        hm = re.match(r"\((\d{1,2}):(\d{1,2})", _strip_tags(pm.group(1))) if pm else None
        if hm:                          # "(1H score, 2H score)": the first pair is the half-time score
            row["hg_ht"], row["ag_ht"] = int(hm.group(1)), int(hm.group(2))
        rows.append(row)
    return rows


def _name_tokens(s: Any) -> list[str]:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.findall(r"[a-z0-9]+", s)


def _same_team(a: Any, b: Any) -> bool:
    """Same club: equal after the shared alias map, or one name's identity tokens contain the other's.

    Women / youth / reserve markers must agree on both sides ("Ibis" is not "Ibis W")."""
    ta, tb = _name_tokens(a), _name_tokens(b)
    if {t for t in ta if t in _KIND_MARKERS} != {t for t in tb if t in _KIND_MARKERS}:
        return False
    if _normalise_team(str(a)) == _normalise_team(str(b)):
        return True
    ia = {t for t in ta if t not in _NAME_STOP and t not in _KIND_MARKERS and len(t) > 1}
    ib = {t for t in tb if t not in _NAME_STOP and t not in _KIND_MARKERS and len(t) > 1}
    return bool(ia and ib and (ia <= ib or ib <= ia))


def _day_gap(a: str, b: str) -> Optional[int]:
    try:
        return abs((datetime.strptime(a, "%Y-%m-%d") - datetime.strptime(b, "%Y-%m-%d")).days)
    except (TypeError, ValueError):
        return None


def find_betexplorer_row(rows: list[dict], home: str, away: str, day: str) -> Optional[dict]:
    """The BetExplorer row for `home` v `away` on `day` (+-1 day: site time vs kickoff UTC), or None.

    The nearest date wins; two different scores for the same pairing on the nearest date is
    ambiguous and yields None (never guess)."""
    hits: list[tuple[int, dict]] = []
    for r in rows:
        gap = _day_gap(r.get("date", ""), day)
        if gap is None or gap > 1:
            continue
        parts = str(r.get("teams") or "").split(" - ")
        if any(_same_team(" - ".join(parts[:i]), home) and _same_team(" - ".join(parts[i:]), away)
               for i in range(1, len(parts))):
            hits.append((gap, r))
    if not hits:
        return None
    best = min(g for g, _ in hits)
    near = [r for g, r in hits if g == best]
    if len({(r["hg"], r["ag"]) for r in near}) > 1:
        return None
    return near[0]


def _fetch_betexplorer_day(day: str) -> str:
    y, m, d = day.split("-")
    req = urllib.request.Request(BE_URL.format(y=int(y), m=int(m), d=int(d)),
                                 headers={"User-Agent": BE_USER_AGENT})
    with urllib.request.urlopen(req, timeout=BE_TIMEOUT_SEC) as resp:  # fixed https URL
        return resp.read().decode("utf-8", "replace")


def betexplorer_rows(days: list[str]) -> list[dict]:
    """Parsed finished rows for each requested day page, best effort: a page that fails is logged
    and skipped, never raised. Pages are fetched one at a time, `BE_PACE_SEC` apart."""
    out: list[dict] = []
    seen: set[tuple] = set()
    for i, day in enumerate(sorted(set(days))):
        if i:
            time.sleep(BE_PACE_SEC)
        try:
            page_rows = parse_betexplorer_day(_fetch_betexplorer_day(day))
        except Exception as e:  # noqa: BLE001 (second source must never break the first)
            print(f"[fetch_results] betexplorer {day} failed: {e}", file=sys.stderr)
            continue
        for r in page_rows:
            key = (r["date"], r["teams"], r["hg"], r["ag"])
            if key not in seen:
                seen.add(key)
                out.append(r)
    return out


def second_source_enabled() -> bool:
    return os.environ.get("ORACLE_RESULTS_SECOND_SOURCE", "on").strip().lower() != "off"


def _record_day(rec: dict, default: str) -> str:
    ko = str(rec.get("kickoff_utc") or "")
    return ko[:10] if re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", ko) else default


def apply_second_source(
    records: list[dict], results: list[dict], be_rows: list[dict], date: str,
    kinds: dict[str, str], now: datetime, prior_disputed: Optional[dict] = None,
) -> tuple[list[dict], list[dict], dict]:
    """Reconcile `results` with BetExplorer rows. Returns `(results, disputed, delta)`.

    `kinds[eid]` is gismo's outcome for the fixture (resolved | unplayed | error | deferred);
    `delta` holds the count changes (`confirmed`, `filled`, `disputed`). Pure: no network."""
    by_id = {str(r.get("event_id")): r for r in results}
    prior_disputed = prior_disputed or {}
    # `resolved` / `unplayed` / `errors` are the fetch_results counters this adjusts (a fill moves a
    # fixture out of unplayed|errors into resolved; a dispute takes one out of resolved).
    delta = {"confirmed": 0, "filled": 0, "disputed": 0, "resolved": 0, "unplayed": 0, "errors": 0}
    disputed: list[dict] = []
    held: set[str] = set()
    checked: set[str] = set()
    for rec in records:
        eid = str(rec["eventId"])
        if _kickoff_in_future(rec.get("kickoff_utc"), now):
            continue
        row = by_id.get(eid)
        hit = find_betexplorer_row(be_rows, str(rec.get("home") or ""), str(rec.get("away") or ""),
                                   _record_day(rec, date)) if be_rows else None
        if hit is None:
            continue
        checked.add(eid)
        be = [hit["hg"], hit["ag"]]
        if row is None:
            if kinds.get(eid) not in ("unplayed", "error"):
                continue                 # deferred (not attempted): gismo gets its turn next run
            new = {"event_id": eid, "home": rec.get("home"), "away": rec.get("away"),
                   "home_goals": hit["hg"], "away_goals": hit["ag"],
                   "home_goals_ht": hit["hg_ht"], "away_goals_ht": hit["ag_ht"],
                   "source": SECOND_SOURCE, "matched_by": "team names + date"}
            results.append(new)
            by_id[eid] = new
            delta["filled"] += 1
            delta["resolved"] += 1
            delta["unplayed" if kinds.get(eid) == "unplayed" else "errors"] -= 1
            kinds[eid] = "filled"
        elif [row.get("home_goals"), row.get("away_goals")] == be:
            row["confirmed_by"] = SECOND_SOURCE
            delta["confirmed"] += 1
        else:
            gs = [row.get("home_goals"), row.get("away_goals")]
            print(f"[fetch_results] DISPUTED {eid} {rec.get('home')} v {rec.get('away')}: "
                  f"{row.get('source') or SOURCE} {gs[0]}-{gs[1]} vs {SECOND_SOURCE} {be[0]}-{be[1]} "
                  f"({hit['teams']}) - held ungraded", file=sys.stderr)
            disputed.append({"event_id": eid, "home": rec.get("home"), "away": rec.get("away"),
                             "gismo_score": gs, "betexplorer_score": be, "betexplorer_teams": hit["teams"]})
            held.add(eid)
            delta["disputed"] += 1
            delta["resolved"] -= 1
    # A dispute from an earlier run stays held while BetExplorer cannot re-check it and gismo is unchanged.
    for eid, d in prior_disputed.items():
        row = by_id.get(eid)
        if eid in checked or row is None or eid in held:
            continue
        if [row.get("home_goals"), row.get("away_goals")] == d.get("gismo_score"):
            disputed.append(d)
            held.add(eid)
            delta["disputed"] += 1
            delta["resolved"] -= 1
    return [r for r in results if str(r.get("event_id")) not in held], disputed, delta


def fetch_results(
    method: dict, date: str, now: Optional[datetime] = None, prior: Optional[dict] = None,
    workers: Optional[int] = None,
    second_source: Optional[Callable[[list[str]], list[dict]]] = None,
) -> tuple[dict, dict]:
    """`(recorded_blob, counts)` for every ANALYSED record in `method`.

    Records with no `candidates` are skipped (they only burn time; `learning.build_rows` ignores
    them too). `prior` is the previously written blob for this date: event ids already resolved
    there are carried over without a fetch, and ids a previous run deferred (deadline / gismo
    outage) are tried first, so a rerun makes progress instead of repeating the same prefix.

    `second_source(days) -> rows` (default None = off) is the BetExplorer final-score cross-check
    (see the module docstring): it fills missing scores, confirms agreeing ones and holds
    disagreeing ones out of `results` (listed in `header.disputed`). It is best effort.
    """
    now = now or datetime.now(timezone.utc)
    prior = prior if isinstance(prior, dict) else {}
    # A row the second source filled is NOT carried: gismo is retried so corners/cards can still arrive.
    have = {str(r["event_id"]): r for r in prior.get("results") or []
            if isinstance(r, dict) and r.get("event_id") and r.get("source") != SECOND_SOURCE}
    prior_disputed = {str(d["event_id"]): d for d in (prior.get("header") or {}).get("disputed") or []
                      if isinstance(d, dict) and d.get("event_id")}
    first = {str(e) for e in ((prior.get("header") or {}).get("deferred") or [])}
    records = [r for r in method.get("records") or []
               if isinstance(r, dict) and r.get("eventId") and r.get("candidates")]
    records.sort(key=lambda r: str(r["eventId"]) not in first)      # stable: deferred first
    deferred: list[str] = []
    cache: dict[Any, Optional[dict]] = {}
    lock = threading.Lock()

    def team_doc(uid: Optional[int], tid: Optional[int]) -> Optional[dict]:
        key = uid if uid is not None else ("id", tid)
        with lock:
            if key in cache:
                return cache[key]
        try:
            doc = _lastx(uid, tid)
        except Exception as e:  # noqa: BLE001 (any fetch failure is an error count, never a crash)
            print(f"[fetch_results] lastx {key} failed: {e}", file=sys.stderr)
            doc = None
        with lock:
            cache.setdefault(key, doc)
            return cache[key]

    def one(rec: dict) -> tuple[str, Optional[dict], Optional[str]]:
        """Fetch one fixture: (kind resolved|unplayed|error, result row, outage step '+' | '0' | None)."""
        eid = str(rec["eventId"])
        n = eid.rsplit(":", 1)[-1]
        if not n.isdigit():
            return "error", None, None
        if _kickoff_in_future(rec.get("kickoff_utc"), now):
            return "unplayed", None, None
        try:
            ids = _match_info_ids(n)
        except Exception as e:  # noqa: BLE001
            print(f"[fetch_results] match_info {n} failed: {e}", file=sys.stderr)
            return "error", None, "+"
        if not ids:
            # `_sb_get` swallows network errors, so an outage surfaces here as None, not as an
            # exception: count it toward the stop unless the id is synthetic (never a real match).
            return "error", None, (None if _is_synthetic_id(n) else "+")
        match = None
        docs_ok = 0
        for side in ("home", "away"):
            doc = team_doc(ids[side]["uid"], ids[side]["id"])
            if doc is None:
                continue
            docs_ok += 1
            match = _find_match(doc, n)
            if match is not None:
                break
        if docs_ok == 0:
            return "error", None, "+"
        res = _result_from_match(match) if match is not None else None
        if res is None:
            return "unplayed", None, "0"
        return "resolved", {
            "event_id": eid, "home": rec.get("home"), "away": rec.get("away"), **res,
            "source": SOURCE, "matched_by": "match _id",
            # §23.13 WS9-E: cards/offsides/fouls/shots/SOT/1H corners. Absent
            # (never zero-filled) when the match_details fetch failed.
            **_specials_fields(n), **_player_shots_field(n),
        }, "0"

    counts = {"fixtures": len(records), "resolved": 0, "unplayed": 0, "errors": 0}
    state = {"consec": 0}
    deadline = time.monotonic() + DEADLINE_SEC

    def stopped() -> bool:             # gismo is down/slow: stop spending the worker's timeout
        return state["consec"] >= MAX_CONSECUTIVE_ERRORS or time.monotonic() > deadline

    def apply(out: tuple[str, Optional[dict], Optional[str]]) -> Optional[dict]:
        kind, row, step = out
        if step == "+":
            state["consec"] += 1
        elif step == "0":
            state["consec"] = 0
        counts["errors" if kind == "error" else kind] += 1
        return row

    kinds: dict[str, str] = {}         # gismo's outcome per event id (the second source reads it)

    def task(rec: dict) -> Optional[dict]:
        with lock:
            if stopped():
                counts["errors"] += 1
                deferred.append(str(rec["eventId"]))     # not attempted: first in line next run
                kinds[str(rec["eventId"])] = "deferred"
                return None
        out = one(rec)
        with lock:
            kinds[str(rec["eventId"])] = out[0]
            return apply(out)

    got: dict[str, Optional[dict]] = {}
    todo = [r for r in records if str(r["eventId"]) not in have]
    n_workers = results_workers() if workers is None else max(1, int(workers))
    if n_workers <= 1:                 # one at a time, in order (the tests pin this path)
        for rec in todo:
            got[str(rec["eventId"])] = task(rec)
    else:                              # 2026-11-08: an 895-fixture slate deferred 736 fixtures at 480 s one at a time
        with ThreadPoolExecutor(max_workers=n_workers) as ex:
            for rec, row in zip(todo, ex.map(task, todo)):
                got[str(rec["eventId"])] = row
        order = {str(r["eventId"]): i for i, r in enumerate(records)}
        deferred.sort(key=lambda e: order.get(e, 0))
    results: list[dict] = []
    for rec in records:
        eid = str(rec["eventId"])
        if eid in have:                    # resolved by an earlier run: keep it, no fetch
            results.append(have[eid])
            counts["resolved"] += 1
        elif got.get(eid) is not None:
            results.append(got[eid])
    disputed: list[dict] = []
    if second_source is not None:
        # Best effort by construction: nothing here may lose or change a gismo result on failure.
        try:
            days = sorted({_record_day(r, date) for r in records} | {date})
            try:
                be_rows = second_source(days) or []
            except Exception as e:  # noqa: BLE001
                print(f"[fetch_results] second source failed: {e}", file=sys.stderr)
                be_rows = []
            if not be_rows:
                print("[fetch_results] betexplorer gave no rows; nothing filled or cross-checked",
                      file=sys.stderr)
            if be_rows or prior_disputed:      # earlier disputes stay held even while BetExplorer is down
                results, disputed, delta = apply_second_source(
                    records, results, be_rows, date, kinds, now, prior_disputed)
                for k, v in delta.items():
                    counts[k] = counts.get(k, 0) + v
        except Exception as e:  # noqa: BLE001
            print(f"[fetch_results] second source failed: {e}", file=sys.stderr)
    blob = {
        "header": {
            "source": SOURCE, "recorded": True, "synthetic": False, "date": date,
            "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        },
        "results": results,
    }
    if deferred:
        blob["header"]["deferred"] = deferred
    if disputed:
        blob["header"]["disputed"] = disputed
    return blob, counts


def method_from_snapshot(path: Path, date: str) -> dict:
    """v7 Phase 1 backfill: a method-shaped `{records: [...]}` holding EVERY event of a sidecar snapshot
    (`sportybet_<date>*.json[.gz]`) that kicks off on `date` after the snapshot was taken - the fixtures the
    replay harness (`tools/backtest_v6._day_candidates`) can grade - not only the ones the engine analysed."""
    import gzip  # noqa: PLC0415
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as f:
        d = json.load(f)
    events, scraped = (d.get("events") or [], d.get("scraped_at")) if isinstance(d, dict) else (d, None)
    records = []
    for ev in events:
        ko = ev.get("kickoff_utc") if isinstance(ev, dict) else None
        if not ev.get("eventId") or (ko and (str(ko)[:10] != date or (scraped and str(ko) <= str(scraped)))):
            continue
        records.append({"eventId": ev["eventId"], "home": ev.get("home"), "away": ev.get("away"),
                        "kickoff_utc": ko, "candidates": [True]})
    return {"records": records}


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--date", required=True, help="board date YYYY-MM-DD")
    ap.add_argument("--method", default=None,
                    help="method file (default .tmp/oracle_engine/method_<date>.json)")
    ap.add_argument("--snapshot", default=None,
                    help="fetch every fixture of this sidecar snapshot instead of the method file (backfill)")
    ap.add_argument("--out", default=None, help="default .tmp/results/results_<date>.json")
    args = ap.parse_args(argv)
    try:
        datetime.strptime(args.date, "%Y-%m-%d")
    except ValueError:
        print(f"[fetch_results] bad --date {args.date!r}", file=sys.stderr)
        return 2
    if args.snapshot:
        spath = Path(args.snapshot)
        if not spath.is_file():
            print(f"[fetch_results] snapshot not found: {spath}", file=sys.stderr)
            return 2
        method = method_from_snapshot(spath, args.date)
    else:
        mpath = Path(args.method) if args.method else ROOT / ".tmp" / "oracle_engine" / f"method_{args.date}.json"
        if not mpath.is_file():
            print(f"[fetch_results] method file not found: {mpath}", file=sys.stderr)
            return 2
        method = json.loads(mpath.read_text(encoding="utf-8"))
    out = Path(args.out) if args.out else ROOT / ".tmp" / "results" / f"results_{args.date}.json"
    prior = None
    if out.exists():
        try:
            prior = json.loads(out.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            prior = None
    blob, c = fetch_results(method, args.date, prior=prior,
                            second_source=betexplorer_rows if second_source_enabled() else None)
    # Never lose earlier good results: keep already-resolved fixtures this run did not resolve
    # (but never one this run held as disputed).
    if isinstance(prior, dict):
        old = prior.get("results") or []
        have = {r.get("event_id") for r in blob["results"]}
        held = {d.get("event_id") for d in blob["header"].get("disputed") or []}
        blob["results"].extend(r for r in old if isinstance(r, dict) and r.get("event_id") not in have
                               and r.get("event_id") not in held)
    if blob["results"] or not out.exists() or blob["header"].get("disputed"):
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(out.suffix + ".tmp")
        tmp.write_text(json.dumps(blob, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, out)
    print(f"[fetch_results] {args.date} fixtures={c['fixtures']} resolved={c['resolved']} "
          f"unplayed={c['unplayed']} errors={c['errors']} confirmed={c.get('confirmed', 0)} "
          f"filled={c.get('filled', 0)} disputed={c.get('disputed', 0)} -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
