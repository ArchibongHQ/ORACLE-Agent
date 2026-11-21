"""[Phase 8] Write-back: grade the live engine ledger in place.

THE DEFECT THIS EXISTS TO FIX
----------------------------
`oracle_indep_run.py` appends every shipped row to `.tmp/oracle_engine/oracle_settlement.json`
with `"closing_odds": None, "result": None, "profit": None` and the comment
*"result/closing filled post-match from official sources — never from memory"*.
That post-match step was never written. So the ledger accumulated 185 rows in
which `result` was `null` for every single one — no calibration data, no CLV, and
`settlement.summary()` reporting an empty fleet.

Three things were missing, and only the first is obvious:

1. **A job.** Nothing ran. There is no cron entry and no GitHub Actions workflow
   that invokes settlement; `docs/PIPELINE_MAP.md`'s 10:00 "resolve yesterday" is
   the TypeScript worker's `analysisId` resolve (`apps/worker/src/index.ts`), a
   different ledger entirely. `.github/workflows/` holds only `browser-scrape.yml`
   and `ci.yml`, neither of which grades anything.
2. **A market vocabulary.** The ledger identifies a market as
   `marketId "14" / specifier "hcp=1:0" / selection "Home (1:0)"`; the grader
   wants `marketType "ah_home_minus1"`. `settlement/ledger.py` is that
   translation. Without it a perfectly good grader has nothing to grade, which is
   why the fix is an adapter and not a rewrite.
3. **An in-place updater.** `settle_daily.py --ledger-out` APPENDS new rows from
   a board payload. It cannot open an existing ledger and fill three fields on
   rows that are already there, which is the only operation that matters for a
   ledger of shipped rows. That is this module.

WHAT IT WRITES, AND WHAT IT REFUSES TO WRITE
-------------------------------------------
Per row, when a result is available: `result` (W/L/P/V/U), `profit` and `pnl`
(aliases, kept in step), `closing_odds`, `clv` / `clv_log`, `score`,
`result_source`, `settled_at`, and the audit strings. When a result is NOT
available it writes `unsettleable_reason` and leaves `result` `null` — it never
guesses, never voids by timeout, and never downgrades a missing half-time score
to a zero (plan §0.6: missing ⇒ null + documented; zero is not missing).

THE 3-HOUR RULE IS A `kickoffUtc` FILTER, NOT A TIMER
-----------------------------------------------------
A row is a candidate only once `kickoff + horizon` has passed. Two reasons it is
expressed against the row rather than as "run this at 13:00": a backfill of last
week's fixtures must be settleable, and a row whose kickoff is still in the
future must not be settled against a score that some other fixture happened to
share a team name with. `horizon_hours=0` settles everything a source can
resolve, which is what a backfill wants; the default 3.0 is what the nightly
job wants.

IDEMPOTENCE
-----------
Re-running is the normal case, not an error case: the job runs nightly, a
fixture can be re-fetched, and a source can be corrected a day later. A row that
already carries a result is left alone unless `overwrite=True`, so a nightly run
cannot silently rewrite a settled row from a worse source. `--overwrite` exists
for the deliberate backfill-after-a-correction case, and it is opt-in.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from tools.settlement import clv, grading, ledger as ledger_mod
from tools.settlement import families as fam

#: Default settlement horizon after kickoff. A football fixture is over
#: (regulation time) well inside three hours; the margin covers extra time and a
#: slow feed. Deliberately conservative: settling early on an in-play score is a
#: wrong result that is harder to spot than a late one.
DEFAULT_HORIZON_HOURS = 3.0

#: Closing-odds store, same key `settle_daily.py` reads.
CLOSING_ODDS_STORE = ledger_mod.REPO_ROOT / ".tmp" / "oracle-store" / "oracle_v2026_closing_odds.json"

#: The settlement vocabulary, read from `clv` — the one module in this package
#: that owns it and documents which letters count and why. This used to be a
#: second, independent copy of `clv.SETTLED_LETTERS` in the same package, so a
#: change to the vocabulary (a new half-result letter, say) could land in one
#: and silently not the other.
SETTLED_LETTERS = clv.SETTLED_LETTERS


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def is_due(row: dict, now: datetime, horizon_hours: float = DEFAULT_HORIZON_HOURS) -> tuple[bool, str]:
    """Has `kickoff + horizon` passed? `(due, why)`.

    A row with no readable `kickoffUtc` is DUE. That is the opposite of the
    instinct, and it is deliberate: an undated row cannot be shown to be
    premature, and refusing to settle it would leave exactly the oldest,
    worst-provenance rows permanently ungraded. It is still attributable — the
    reason string says so, and the row records which source settled it.
    """
    ko = clv.parse_utc(row.get("kickoffUtc"))
    if ko is None:
        return True, "no kickoffUtc on the row - treated as due (undated rows are never held back)"
    due_at = ko + timedelta(hours=horizon_hours)
    if now >= due_at:
        return True, f"due at {_iso(due_at)}"
    return False, f"not due until {_iso(due_at)}"


def _match_result(row: dict, results: list) -> Optional[Any]:
    """Find this row's `FixtureResult` — eventId first, then the team pair.

    Uses `settle_daily`'s OWN two key builders (`resolve_results` files under
    `e:<eventId>` and `p:<sorted pair>`) and its own orientation flip, so the
    settlement path and this path cannot disagree about what "the same fixture"
    means. A pair-key hit is order-insensitive, so a source that lists the teams
    the other way round is flipped to the row's orientation — otherwise a "Home"
    market gets graded on away goals.
    """
    from tools import settle_daily as sd

    home, away = teams_of(row)
    idx: dict[str, Any] = {}
    for r in results:
        if r.event_id:
            idx.setdefault(f"e:{r.event_id}", r)
        if r.home or r.away:
            idx.setdefault(f"p:{sd._pair_key(r.home, r.away)}", r)
    eid = row.get("eventId")
    hit = idx.get(f"e:{eid}") if eid else None
    if hit is None:
        hit = idx.get(f"p:{sd._pair_key(home, away)}")
    if hit is None:
        return None
    if not home:
        # No orientation is known for this row, so there is nothing to correct
        # towards. Flipping here would be a coin toss presented as a fix.
        return hit
    return sd._orient_to_leg(hit, _LegShim(home))


class _LegShim:
    """The attribute `_orient_to_leg` reads off a `Leg`.

    Passing a shim rather than a real `Leg` keeps this module from importing the
    board-extraction half of `settle_daily`; the orientation rule is identical
    because it only ever compares `home`.
    """

    __slots__ = ("home",)

    def __init__(self, home: str) -> None:
        self.home = home


def teams_of(row: dict) -> tuple[str, str]:
    """`(home, away)` for a ledger row, from the row or from its `fixture` string.

    The two ledgers name the fixture differently: the engine row carries `home`
    and `away`, while a `settle_daily` row carries only
    `fixture: "Home v Away"`. Reading `home` alone therefore leaves every
    settlement-ledger row with an EMPTY home, and `_orient_to_leg` — which flips
    a pair-key hit whenever the source's home is not the row's home — then
    "corrects" an already-correct orientation and reverses home/away on every
    side-specific market. That is not a rounding error: it turns AH Home -1.0
    into AH Away -1.0 and grades the wrong team.

    So the pair is recovered from `fixture` when the explicit fields are absent.
    """
    home = str(row.get("home") or "").strip()
    away = str(row.get("away") or "").strip()
    if home and away:
        return home, away
    fixture = str(row.get("fixture") or "")
    if " v " in fixture:
        a, b = fixture.split(" v ", 1)
        return (home or a.strip()), (away or b.strip())
    return home, away


def grade_row(
    row: dict,
    result: Any,
    *,
    closing_odds: Optional[float] = None,
    clv_usable: bool = True,
    clv_note: str = "",
    now: Optional[datetime] = None,
) -> dict:
    """Grade ONE ledger row against a `FixtureResult`, returning the fields to merge.

    Pure: takes a row and a result, returns a dict of updates. It does not
    mutate `row` and does not decide eligibility — `is_due` does that — so the
    arithmetic is testable without a clock.
    """
    contract = ledger_mod.contract_for_row(row)
    if contract.refused:
        return {
            "result": None,
            "unsettleable_reason": contract.reason,
            "marketType": row.get("marketType"),
        }

    mr = grading.MatchResult(
        home_goals=result.home_goals,
        away_goals=result.away_goals,
        home_goals_ht=result.home_goals_ht,
        away_goals_ht=result.away_goals_ht,
        corners=result.corners,
        shots_on_target=result.shots_on_target,
        # Close-out WP-3.7: the specials counts were never forwarded, so every
        # count-market row hit "count absent" and could not settle through this
        # path even when `match_details` had supplied the numbers. `getattr`
        # keeps older result objects (without the fields) working.
        corners_1h=getattr(result, "corners_1h", None),
        cards=getattr(result, "cards", None),
        cards_1h=getattr(result, "cards_1h", None),
        yellow=getattr(result, "yellow", None),
        red=getattr(result, "red", None),
        offsides=getattr(result, "offsides", None),
        fouls=getattr(result, "fouls", None),
        shots=getattr(result, "shots", None),
        sot=getattr(result, "sot", None),
        player_shots=getattr(result, "player_shots", None),
        source=result.source,
    )
    grade = grading.grade_leg(contract.market_type, mr,
                              odds=_odds(row), line=contract.line)
    updates: dict[str, Any] = {
        "marketType": contract.market_type,
        "line": contract.line,
        "family": fam.family_of(contract.market_type),
    }
    if grade is None:
        reason = grading.unsettled_reason(contract.market_type, mr, contract.line) or "unsettleable"
        updates.update({
            "result": None,
            "pnl": None,
            "profit": None,
            "unsettleable_reason": reason,
        })
        return updates

    pnl = None if grade.pnl is None else round(grade.pnl, 6)
    updates.update({
        "result": grade.result_letter,
        "outcome": grade.outcome,
        "pnl": pnl,
        "profit": pnl,
        "settled": True,
        "unsettleable_reason": None,
        "score": f"{result.home_goals}-{result.away_goals}",
        "result_source": result.source,
        "matched_by": result.matched_by,
        "settled_at": _iso(now) if now else None,
    })
    if closing_odds is not None:
        updates["closing_odds"] = closing_odds
        updates["clv_suspect"] = not clv_usable
        updates["clv_note"] = clv_note
        taken = _odds(row)
        updates["clv"] = clv.clv_linear(taken, closing_odds)
        updates["clv_log"] = clv.clv_log(taken, closing_odds)
    return updates


def _odds(row: dict) -> Optional[float]:
    for key in ("odds", "odds_publish", "bookOdds"):
        v = row.get(key)
        if v is None or isinstance(v, bool):
            continue
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        if f == f and abs(f) != float("inf"):
            return f
    return None


def write_back(
    rows: list[dict],
    *,
    results: list,
    closing_snapshots: Optional[list[dict]] = None,
    now: Optional[datetime] = None,
    horizon_hours: float = DEFAULT_HORIZON_HOURS,
    overwrite: bool = False,
) -> tuple[list[dict], dict]:
    """Fill `result`/`pnl`/`closing_odds` on `rows` IN PLACE (on a copy).

    Returns `(new_rows, report)`. `new_rows` is a fresh list of fresh dicts —
    the input is not mutated, so a caller can diff or dry-run safely.

    The report is the audit: counts by outcome, the by-reason breakdown of what
    could not be settled and why, and the CLV block. `unsettled` is a LIST of
    `{key, reason}`, never just a number — "12 unsettled" with no reasons is
    indistinguishable from twelve rows nobody examined.
    """
    from tools import settle_daily as sd

    now = now or datetime.now(timezone.utc)
    snapshots = closing_snapshots or []
    out: list[dict] = []
    graded = 0
    skipped_already = 0
    not_due = 0
    unsettleable: list[dict] = []
    no_result = 0

    for row in rows:
        new = dict(row)
        # Recover the home/away pair from `fixture` when the row lacks the
        # explicit fields, so the pair key and the orientation flip both work
        # on a settlement-ledger row (`settle_daily.py` writes `fixture` only).
        home, away = teams_of(new)
        if home and not new.get("home"):
            new["home"], new["away"] = home, away
        letter = str(new.get("result") or "").strip().upper()
        if letter in SETTLED_LETTERS and not overwrite:
            skipped_already += 1
            out.append(new)
            continue

        due, why = is_due(new, now, horizon_hours)
        if not due:
            not_due += 1
            new.setdefault("unsettleable_reason", None)
            out.append(new)
            continue

        res = _match_result(new, results)
        if res is None:
            no_result += 1
            unsettleable.append({
                "key": _row_key(new),
                "reason": "no result from any configured source for this fixture",
            })
            new["unsettleable_reason"] = new.get("unsettleable_reason") or (
                "no result from any configured source for this fixture"
            )
            out.append(new)
            continue

        contract = ledger_mod.contract_for_row(new)
        quote_odds, usable, note = (None, False, "no pre-kickoff closing snapshot")
        if contract.ok:
            # Pass the CONTRACT's market type, not `new["marketType"]`: on an
            # engine-ledger row the market type does not exist yet (it is
            # derived from marketId below), so reading the row would look up a
            # closing key for the empty string and return None for every row.
            probe = dict(new, marketType=contract.market_type)
            quote_odds, usable, note = clv.closing_price(
                probe, snapshots, quote_for=sd.closing_quote_for
            )

        updates = grade_row(new, res, closing_odds=quote_odds,
                            clv_usable=usable, clv_note=note, now=now)
        new.update(updates)
        if new.get("result") in SETTLED_LETTERS:
            graded += 1
        else:
            unsettleable.append({
                "key": _row_key(new),
                "reason": str(new.get("unsettleable_reason") or "unsettleable"),
            })
        out.append(new)

    out = [ledger_mod.normalise_row(r) for r in out]
    report = {
        "generated_utc": _iso(now),
        "horizon_hours": horizon_hours,
        "overwrite": overwrite,
        "rows": len(rows),
        "graded": graded,
        "already_settled": skipped_already,
        "not_due": not_due,
        "no_result": no_result,
        "unsettleable": unsettleable,
        "by_result": _by_result(out),
        "clv": clv.mean_clv([r for r in out if r.get("result") in SETTLED_LETTERS]),
        "rows_out": out,
    }
    return out, report


def _row_key(row: dict) -> str:
    eid = str(row.get("eventId") or "").strip()
    mt = str(row.get("marketType") or row.get("selection") or "").strip()
    return f"{eid}|{mt}" if eid else f"{row.get('home')} v {row.get('away')}|{mt}"


def _by_result(rows: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for r in rows:
        k = str(r.get("result") or "unset")
        counts[k] = counts.get(k, 0) + 1
    return counts


# ── atomic persistence ─────────────────────────────────────────────────────────
# The ledger is append-only history; a job killed mid-write must not leave a
# truncated file that the next run reads as 40 rows instead of 185. Write to a
# sibling temp file in the SAME directory (so `os.replace` is atomic on the same
# filesystem) and replace.

def save_rows(path: Path, rows: list[dict]) -> None:
    """Atomically write `rows` as a JSON list to `path`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(rows, fh, indent=1, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ── CLI ────────────────────────────────────────────────────────────────────────

def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--ledger", default=str(ledger_mod.LIVE_LEDGER),
                    help=f"ledger to fill in place (default {ledger_mod.LIVE_LEDGER})")
    ap.add_argument("--recorded-results", action="append", default=[],
                    help="normalised results JSON (repeatable; sidecar/gismo/recorded are "
                         "tried in that order)")
    ap.add_argument("--sidecar-results", default=None)
    ap.add_argument("--gismo-results", default=None)
    ap.add_argument("--closing-odds", default=None)
    ap.add_argument("--horizon-hours", type=float, default=DEFAULT_HORIZON_HOURS,
                    help="settle only rows whose kickoff+horizon has passed (default 3.0)")
    ap.add_argument("--overwrite", action="store_true",
                    help="re-grade rows that already carry a result (backfill after a correction)")
    ap.add_argument("--dry-run", action="store_true", help="report without writing the ledger")
    ap.add_argument("--out", default=None, help="write the full report here (opt-in)")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    led = Path(args.ledger)
    rows = ledger_mod.load_ledger(led)
    if not rows:
        print(f"[writeback] no ledger rows at {led}", file=sys.stderr)
        return 1

    from tools import settle_daily as sd

    results: list[Any] = []
    for path in ([args.sidecar_results] if args.sidecar_results else []) + args.recorded_results:
        if not path:
            continue
        p = Path(path)
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"[writeback] skipping unreadable source {p}: {exc}", file=sys.stderr)
            continue
        results.extend(sd.read_recorded_results(doc))
    if args.gismo_results:
        try:
            results.extend(sd.read_gismo_results(
                json.loads(Path(args.gismo_results).read_text(encoding="utf-8")), []))
        except (OSError, ValueError) as exc:
            print(f"[writeback] skipping gismo source: {exc}", file=sys.stderr)

    clos = Path(args.closing_odds) if args.closing_odds else (
        CLOSING_ODDS_STORE if CLOSING_ODDS_STORE.exists() else None)
    snapshots = sd.load_closing_odds(clos) if clos else []

    new_rows, report = write_back(
        rows, results=results, closing_snapshots=snapshots,
        horizon_hours=args.horizon_hours, overwrite=args.overwrite,
    )
    report["ledger"] = str(led)
    report["sources"] = [str(args.sidecar_results)] + list(args.recorded_results) + (
        [str(args.gismo_results)] if args.gismo_results else [])
    report["results_loaded"] = len(results)

    if args.dry_run:
        report["written"] = False
    else:
        save_rows(led, new_rows)
        report["written"] = True

    if args.out:
        outp = Path(args.out)
        outp.parent.mkdir(parents=True, exist_ok=True)
        outp.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    if not args.quiet:
        c = report["clv"]
        print(f"[writeback] {led}")
        print(f"[writeback] {report['graded']} graded of {report['rows']} rows "
              f"({report['already_settled']} already settled, {report['not_due']} not due, "
              f"{report['no_result']} no result, {len(report['unsettleable'])} unsettleable)")
        print(f"[writeback] by result: {report['by_result']}")
        if c["n"]:
            print(f"[writeback] mean CLV {c['mean_pct']}% over n={c['n']} "
                  f"of {c['rows']} settled rows")
        else:
            print("[writeback] mean CLV unavailable - no row carried both prices")
        print(f"[writeback] {'WROTE' if report['written'] else 'DRY RUN (no write)'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
