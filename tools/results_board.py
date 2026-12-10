"""Results & settlement board (owner 2026-12-05): what the day's slips actually did.

Three tiers, in the order the owner reads them:

  Tier 1  Every booked slip, leg by leg, with hit / loss / push / pending and a slip verdict.
  Tier 2  Every fixture that had a selected market that day, with the score and the leg's status.
  Tier 3  The analysis: which markets won, which lost, league form, senior vs junior, price bands,
          the slip scoreboard and the legs that are still waiting on a result.

Sources (all optional-safe, a missing one degrades the board instead of failing it):
  .tmp/booking_<date>.json               the booked slips, codes and the 497 legs with `bookAs`
  .tmp/oracle_engine/method_<date>.json  every priced candidate (Tier 2 universe) + fixture labels
  .tmp/results/results_<date>.json       final scores + count stats (corners/cards/shots/...)
  .tmp/results/results_<date+1>.json     fixtures that finished after midnight UTC

Grading is delegated to `tools.settlement.book_as_grade.grade_book_as` — the same grader the
backtests and the learning loop use. Nothing new decides a win here; a leg with no result is
PENDING with the reason, never guessed and never counted as a loss.

CLI: python -m tools.results_board --date 2026-12-05
     python -m tools.results_board --date 2026-12-05 --out .tmp/oracle_engine/results_board_2026-12-05.json
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from datetime import date as _date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "oracle-results-board/1"

STATUS_ICON = {"win": "WON", "loss": "LOST", "push": "PUSH", "half-win": "HALF WIN",
               "half-loss": "HALF LOSS", "pending": "PENDING"}
LOST_OUTCOMES = ("loss", "half-loss")


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def load_results(root: Path, date: str, extra_days: int = 1) -> dict:
    """{eventId: results row} from results_<date>.json and the next `extra_days` files.
    The earliest file that carries the fixture wins (a match is played once)."""
    out: dict = {}
    d0 = _date.fromisoformat(date)
    for i in range(extra_days + 1):
        blob = _read_json(root / ".tmp" / "results" / f"results_{d0 + timedelta(days=i)}.json")
        for r in (blob or {}).get("results") or []:
            if not isinstance(r, dict) or r.get("home_goals") is None or r.get("away_goals") is None:
                continue
            out.setdefault(str(r.get("event_id")), r)
    return out


def _mr(row):
    if not row:
        return None
    try:
        from tools.v6_shadow import match_result
    except Exception:  # noqa: BLE001  # pragma: no cover - import guard
        return None
    return match_result(row)


def _grade(book_as, mr, odds):
    """(outcome, why) — outcome is win/loss/push/half-win/half-loss, or None with a plain reason."""
    if not isinstance(book_as, dict) or not book_as.get("market_name"):
        return None, "no bookable market on this leg"
    try:
        price = float(odds if odds is not None else book_as.get("odds"))
    except (TypeError, ValueError):
        return None, "no usable price"
    if price <= 1:
        return None, "no usable price"
    if mr is None:
        return None, "no final score yet"
    try:
        from tools.settlement.book_as_grade import grade_book_as
    except Exception:  # noqa: BLE001  # pragma: no cover - import guard
        return None, "grader unavailable"
    try:
        g, why = grade_book_as(book_as, mr, price)
    except Exception as e:  # noqa: BLE001 - never let one leg crash the board
        return None, f"grader error: {e}"
    if g is None:
        return None, why or "not settled by the results feed"
    return str(g.outcome).replace("_", "-"), None


def _band(odds):
    try:
        o = float(odds)
    except (TypeError, ValueError):
        return None
    for lo, hi, label in ((1.0, 1.3, "1.00-1.29"), (1.3, 1.6, "1.30-1.59"), (1.6, 2.0, "1.60-1.99"),
                          (2.0, 3.0, "2.00-2.99"), (3.0, 1e9, "3.00+")):
        if lo <= o < hi:
            return label
    return None


def _score(row):
    if not row:
        return None
    return f"{row['home_goals']}-{row['away_goals']}"


def _public(row: dict) -> dict:
    """A row without the internal `_ret` bookkeeping key — what goes into the JSON and the HTML."""
    return {k: v for k, v in row.items() if not k.startswith("_")}


def _agg(rows: list[dict]) -> dict:
    """Counts over graded legs. `decided` = won + lost (outright), the honest hit-rate base."""
    won = sum(r["status"] == "win" for r in rows)
    lost = sum(r["status"] in LOST_OUTCOMES for r in rows)
    push = sum(r["status"] == "push" for r in rows)
    half = sum(r["status"] in ("half-win", "half-loss") for r in rows)
    pending = sum(r["status"] == "pending" for r in rows)
    decided = won + lost
    ret = sum(r.get("_ret") or 0.0 for r in rows if r["status"] != "pending")
    return {
        "legs": len(rows), "won": won, "lost": lost, "push": push, "half": half,
        "pending": pending, "decided": decided,
        "hit_pct": round(100.0 * won / decided, 1) if decided else None,
        "roi_pct": round(100.0 * ret / (won + lost + push + half), 1) if (won + lost + push + half) else None,
    }


def _group(rows: list[dict], key: str, min_legs: int = 1) -> list[dict]:
    buckets: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        k = r.get(key)
        if k:
            buckets[str(k)].append(r)
    out = []
    for k, v in buckets.items():
        if len(v) < min_legs:
            continue
        out.append({"name": k, **_agg(v)})
    out.sort(key=lambda x: (-x["decided"], -x["legs"], x["name"]))
    return out


def _slip_verdict(legs: list[dict]) -> str:
    if any(l["status"] in LOST_OUTCOMES for l in legs):
        return "LOST"
    if legs and all(l["status"] != "pending" for l in legs):
        return "WON"
    return "PENDING"


def build(root: Path, date: str, fetch: bool = False) -> dict:
    """The whole board as one JSON-able dict. Never raises on missing inputs."""
    tmp = root / ".tmp"
    booking = _read_json(tmp / "booking" / f"booking_{date}.json") or _read_json(tmp / f"booking_{date}.json")
    method = _read_json(tmp / "oracle_engine" / f"method_{date}.json")
    built_at = datetime.now(UTC)

    results = load_results(root, date)
    if fetch:
        try:  # fresh same-day results: the 23:59 board must not read a stale morning file
            from tools.fetch_results import (
                betexplorer_rows,
                fetch_results,
                second_source_enabled,
            )
            prior_path = tmp / "results" / f"results_{date}.json"
            prior = _read_json(prior_path)
            if method:
                blob, counts = fetch_results(
                    method, date, prior=prior,
                    second_source=betexplorer_rows if second_source_enabled() else None,
                )
                if (blob.get("results") or prior is None):
                    prior_path.parent.mkdir(parents=True, exist_ok=True)
                    # Never shrink what is already known: keep the union.
                    merged = {str(r["event_id"]): r for r in (prior or {}).get("results") or []}
                    for r in blob.get("results") or []:
                        merged[str(r["event_id"])] = r
                    blob["results"] = list(merged.values())
                    prior_path.write_text(json.dumps(blob, ensure_ascii=False, indent=1), encoding="utf-8")
                    print(f"[results-board] results refreshed: {counts}", file=sys.stderr)
                    results = load_results(root, date)
        except Exception as e:  # noqa: BLE001 - a fetch failure leaves the board on the prior file
            print(f"[results-board] results fetch skipped: {e}", file=sys.stderr)

    # ---- labels + candidate index from the method file -------------------------------------
    labels_by_event: dict[str, dict] = {}
    cand_index: dict[tuple, dict] = {}
    fixtures_by_event: dict[str, dict] = {}
    for rec in (method or {}).get("records") or []:
        if not isinstance(rec, dict) or not rec.get("eventId"):
            continue
        eid = str(rec["eventId"])
        labels_by_event[eid] = rec.get("labels") or {}
        fixtures_by_event[eid] = rec
        for c in rec.get("candidates") or []:
            if isinstance(c, dict):
                cand_index[(eid, c.get("type_key"))] = c

    # ---- Tier 1 + 2 legs -------------------------------------------------------------------
    # One graded row per distinct (fixture, market, specifier, selection, price): the same leg
    # lives on several slips and must never be graded twice with two different answers.
    seen: dict[tuple, dict] = {}
    slip_legs: dict[str, list[dict]] = {}
    tickets = {str(t.get("kind")): t for t in (booking or {}).get("tickets") or [] if isinstance(t, dict)}

    def leg_row(eid: str, book_as: dict, odds, type_key: str | None, fallback: dict) -> dict:
        sig = (eid, book_as.get("market_name"), book_as.get("specifier") or "",
               book_as.get("selection_desc"), round(float(odds or book_as.get("odds") or 0), 3))
        if sig in seen:
            return seen[sig]
        row = results.get(eid)
        mr = _mr(row)
        outcome, why = _grade(book_as, mr, odds)
        cand = cand_index.get((eid, type_key)) or {}
        labels = labels_by_event.get(eid) or {}
        try:
            price = float(odds or book_as.get("odds"))
        except (TypeError, ValueError):
            price = None
        ret = None
        if outcome == "win":
            ret = price - 1
        elif outcome == "loss":
            ret = -1.0
        elif outcome == "push":
            ret = 0.0
        elif outcome == "half-win":
            ret = (price - 1) / 2
        elif outcome == "half-loss":
            ret = -0.5
        rec = fixtures_by_event.get(eid) or {}
        home = rec.get("home") or fallback.get("home")
        away = rec.get("away") or fallback.get("away")
        out = {
            "eventId": eid,
            "fixture": fallback.get("fixture") or (f"{home} v {away}" if home and away else None),
            "home": home,
            "away": away,
            "league": rec.get("league") or fallback.get("league"),
            "kickoff_utc": rec.get("kickoff_utc") or fallback.get("kickoff_utc"),
            "market": book_as.get("market_name"),
            "specifier": book_as.get("specifier") or "",
            "selection": book_as.get("selection_desc"),
            "odds": price,
            "type_key": type_key,
            "family": cand.get("family") or cand.get("contract_market_type") or fallback.get("family"),
            "market_id": cand.get("market_id"),
            "tier": cand.get("tier") or fallback.get("tier"),
            "senior": labels.get("senior"),
            "women": labels.get("women"),
            "cup": labels.get("cup"),
            "thin": labels.get("thin"),
            "score": _score(row),
            "status": outcome or "pending",
            "why": why,
            "_ret": ret,
            "slips": [],
        }
        seen[sig] = out
        return out

    for leg in (booking or {}).get("legs") or []:
        if not isinstance(leg, dict) or not leg.get("eventId"):
            continue
        book_as = leg.get("bookAs") or leg.get("book_as") or {}
        if not book_as.get("market_name"):
            continue
        row = leg_row(str(leg["eventId"]), book_as, leg.get("odds"), leg.get("typeKey"),
                      {"fixture": leg.get("fixture"), "league": leg.get("league"),
                       "kickoff_utc": leg.get("kickoff"), "tier": leg.get("tier")})
        slip = str(leg.get("slip"))
        if slip and slip not in row["slips"]:
            row["slips"].append(slip)
        slip_legs.setdefault(slip, []).append(row)

    # Slips the method priced but the booker had no code for: still graded (Tier 2 breadth).
    unbooked: list[dict] = []
    for kind, legs in ((method or {}).get("slips") or {}).items():
        if kind in tickets:
            continue
        rows = []
        for leg in legs or []:
            if not isinstance(leg, dict) or not leg.get("eventId"):
                continue
            book_as = leg.get("book_as") or {}
            if not book_as.get("market_name"):
                continue
            r = leg_row(str(leg["eventId"]), book_as, leg.get("odds"), leg.get("type_key"),
                        {"home": leg.get("home"), "away": leg.get("away"), "league": leg.get("league"),
                         "kickoff_utc": leg.get("kickoff_utc"), "tier": leg.get("tier")})
            if kind not in r["slips"]:
                r["slips"].append(kind)
            rows.append(r)
        if rows:
            unbooked.append({"kind": kind, "legs": len(rows), **_agg(rows),
                             "verdict": _slip_verdict(rows)})

    # ---- slip scoreboard -------------------------------------------------------------------
    order = (booking or {}).get("slipOrder") or list(tickets) or list(slip_legs)
    slips = []
    for kind in order:
        legs = slip_legs.get(kind) or []
        if not legs:
            continue
        t = tickets.get(str(kind)) or {}
        agg = _agg(legs)
        verdict = _slip_verdict(legs)
        total_odds = t.get("totalOdds")
        slips.append({
            "kind": kind,
            "label": t.get("label") or kind,
            "code": t.get("code"),
            "load_url": t.get("loadUrl"),
            "total_odds": total_odds,
            "planned": t.get("plannedLegs"),
            "booked": t.get("booked", len(legs)),
            "dropped": (t.get("droppedLegs") or []) + (t.get("verifierDropped") or []),
            "verdict": verdict,
            "return_unit": round(float(total_odds or 0) if verdict == "WON" else 0.0, 2),
            **agg,  # keeps `legs` as the COUNT; the detail list lives in `leg_rows`
            "leg_rows": sorted(legs, key=lambda r: (r["status"] != "pending", r["kickoff_utc"] or "",
                                                    r["fixture"] or "")),
        })
    slips.sort(key=lambda s: ({"LOST": 0, "PENDING": 1, "WON": 2}[s["verdict"]], -(s["decided"] or 0)))

    all_rows = list(seen.values())
    fixtures = [_public(r) for r in sorted(all_rows, key=lambda r: (r["league"] or "", r["kickoff_utc"] or "",
                                                                    r["fixture"] or ""))]
    for s in slips:
        s["leg_rows"] = [_public(r) for r in s["leg_rows"]]

    # ---- Tier 3 analysis -------------------------------------------------------------------
    graded = [r for r in all_rows if r["status"] != "pending"]
    pending_rows = [r for r in all_rows if r["status"] == "pending"]
    best = sorted([r for r in graded if r["status"] == "win" and r["odds"]], key=lambda r: -r["odds"])[:10]
    worst = sorted([r for r in graded if r["status"] in LOST_OUTCOMES and r["odds"]], key=lambda r: -(r["odds"] or 0))[:10]

    by_audience = []
    senior = [r for r in all_rows if r["senior"] is True and not r["women"]]
    junior = [r for r in all_rows if r["senior"] is False and not r["women"]]
    women = [r for r in all_rows if r["women"]]
    for name, rows in (("Senior", senior), ("Junior / reserve / youth", junior), ("Women", women)):
        if rows:
            by_audience.append({"name": name, **_agg(rows)})

    analysis = {
        "by_family": _group(all_rows, "family"),
        "by_market": _group(all_rows, "market", min_legs=2),
        "by_league": _group(all_rows, "league", min_legs=3),
        "by_price_band": sorted(
            [{"name": k, **_agg(v)} for k, v in
             ((b, [r for r in all_rows if _band(r["odds"]) == b]) for b in
              ("1.00-1.29", "1.30-1.59", "1.60-1.99", "2.00-2.99", "3.00+")) if v],
            key=lambda x: x["name"]),
        "by_audience": by_audience,
        "by_slip": [{"name": s["label"], "legs": s["legs"], "won": s["won"], "lost": s["lost"],
                     "pending": s["pending"], "decided": s["decided"], "hit_pct": s["hit_pct"],
                     "roi_pct": s["roi_pct"], "verdict": s["verdict"]} for s in slips],
        "best_wins": [{k: r[k] for k in ("fixture", "league", "market", "selection", "odds", "score")}
                      for r in best],
        "worst_losses": [{k: r[k] for k in ("fixture", "league", "market", "selection", "odds", "score")}
                         for r in worst],
        "pending_why": dict(Counter((r["why"] or "")[:80] for r in pending_rows)),
    }

    counts = {
        "slips": len(slips),
        "slips_won": sum(s["verdict"] == "WON" for s in slips),
        "slips_lost": sum(s["verdict"] == "LOST" for s in slips),
        "slips_pending": sum(s["verdict"] == "PENDING" for s in slips),
        "fixtures": len({r["eventId"] for r in all_rows}),
        "legs": len(all_rows),
        **_agg(all_rows),
    }

    return {
        "schema": SCHEMA,
        "date": date,
        "built_at": built_at.isoformat(timespec="seconds"),
        "cutoff": "23:59 WAT",
        "method_version": (method or {}).get("METHOD_VERSION"),
        "counts": counts,
        "slips": slips,
        "fixtures": fixtures,
        "unbooked": unbooked,
        "analysis": analysis,
        "pending": [{k: r[k] for k in ("fixture", "league", "market", "selection", "odds", "why")}
                    for r in pending_rows],
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build the ORACLE results & settlement board data.")
    ap.add_argument("--date", required=True, help="board date YYYY-MM-DD")
    ap.add_argument("--out", default=None,
                    help="default .tmp/oracle_engine/results_board_<date>.json")
    ap.add_argument("--no-fetch", action="store_true",
                    help="do not refresh results_<date>.json first (read what is on disk)")
    ap.add_argument("--root", default=str(ROOT))
    a = ap.parse_args(argv)
    try:
        datetime.strptime(a.date, "%Y-%m-%d")
    except ValueError:
        print(f"[results-board] bad --date {a.date!r}", file=sys.stderr)
        return 2
    root = Path(a.root)
    out = Path(a.out) if a.out else root / ".tmp" / "oracle_engine" / f"results_board_{a.date}.json"
    board = build(root, a.date, fetch=not a.no_fetch)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(board, ensure_ascii=False, indent=1), encoding="utf-8")
    c = board["counts"]
    print(f"[results-board] {a.date}: {c['slips']} slips ({c['slips_won']} won / {c['slips_lost']} lost / "
          f"{c['slips_pending']} pending) · {c['legs']} legs, {c['decided']} decided, "
          f"{c['hit_pct'] if c['hit_pct'] is not None else 'n/a'}% hit · -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
