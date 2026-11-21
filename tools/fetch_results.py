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

MANUAL FALLBACK when gismo is unreachable for days: `tools/scrape_match_results.py` (not called
automatically).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "gismo-lastx"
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


def fetch_results(
    method: dict, date: str, now: Optional[datetime] = None, prior: Optional[dict] = None,
    workers: Optional[int] = None,
) -> tuple[dict, dict]:
    """`(recorded_blob, counts)` for every ANALYSED record in `method`.

    Records with no `candidates` are skipped (they only burn time; `learning.build_rows` ignores
    them too). `prior` is the previously written blob for this date: event ids already resolved
    there are carried over without a fetch, and ids a previous run deferred (deadline / gismo
    outage) are tried first, so a rerun makes progress instead of repeating the same prefix.
    """
    now = now or datetime.now(timezone.utc)
    prior = prior if isinstance(prior, dict) else {}
    have = {str(r["event_id"]): r for r in prior.get("results") or []
            if isinstance(r, dict) and r.get("event_id")}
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

    def task(rec: dict) -> Optional[dict]:
        with lock:
            if stopped():
                counts["errors"] += 1
                deferred.append(str(rec["eventId"]))     # not attempted: first in line next run
                return None
        out = one(rec)
        with lock:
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
    blob = {
        "header": {
            "source": SOURCE, "recorded": True, "synthetic": False, "date": date,
            "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        },
        "results": results,
    }
    if deferred:
        blob["header"]["deferred"] = deferred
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
    blob, c = fetch_results(method, args.date, prior=prior)
    # Never lose earlier good results: keep already-resolved fixtures this run did not resolve.
    if isinstance(prior, dict):
        old = prior.get("results") or []
        have = {r.get("event_id") for r in blob["results"]}
        blob["results"].extend(r for r in old if isinstance(r, dict) and r.get("event_id") not in have)
    if blob["results"] or not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(out.suffix + ".tmp")
        tmp.write_text(json.dumps(blob, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, out)
    print(f"[fetch_results] {args.date} fixtures={c['fixtures']} resolved={c['resolved']} "
          f"unplayed={c['unplayed']} errors={c['errors']} -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
