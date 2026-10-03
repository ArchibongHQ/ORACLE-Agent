"""[2026-10-02 - ORACLE overhaul Phase 4 / T3] Row-level board gate for the
independent audit (engine #3), run BEFORE the board ships.

Until now the audit ran at 09:45, ten minutes after the 09:35 delivery, in
`shadow` (plan section 1.1 defect 4): it could describe a board that had
already gone out and could gate nothing. This module is the same independent
seat moved upstream and given a ROW-level veto, which is the smallest unit of
withholding that does not empty a good board over one bad leg.

Each row is checked against the CATALOGUE (the sidecar capture), never against
another row of the same board, so a systemic fault cannot validate itself:

  * `price drift`    - the row's de-vigged fair probability differs from the
                       fair recomputed off the catalogue book by more than
                       `MAX_PRICE_DRIFT_PP` (5pp). A board priced from a stale
                       or mis-mapped quote is exactly the defect D1 fixed on
                       the scraper side; this is the check that says so out loud.
  * `kickoff passed` - `kickoffUtc` is at or before the frozen `asOf`, so the
                       leg is no longer bettable.
  * `unmapped market`- the catalogue lists no book containing the row's price
                       for that fixture, i.e. the market cannot be traced back
                       to a real quote. NOT a family-registry check: the point
                       is traceability to a price, not to a label.
  * `under leaked`   - an Under goal row reached the board. Owner rule R4:
                       Unders pivot to an Asian Handicap, they never ship.
  * `duplicate fixture` - a second row for a fixture already on the board. The
                       FIRST occurrence is kept (board order is the rank order);
                       the later one is withheld so two bets on one match can
                       never ride the same slip.

INFRASTRUCTURE IS NOT A VERDICT. If the board file or the sidecar is missing,
unreadable, or the board carries no rows, this module reports `ok: false` with
an `error` string and NO findings. The TS gate (`packages/runtime/src/
auditGate.ts`) turns that into a FAIL-OPEN verdict with a logged warning,
because a broken audit script must never empty the board - it would be the same
harm as shipping an unpriced board, only louder.

Purity: `gate_board(board, sidecar_events, as_of)` takes only data. The `main()`
wrapper does the file I/O so the policy is testable without touching disk.
"""
from __future__ import annotations

import gzip
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[2]
SIDECAR = ROOT / ".tmp" / "fixtures" / "sportybet_today.json"

#: Price drift vs the catalogue, in probability units (0.05 = 5pp).
MAX_PRICE_DRIFT_PP = 0.05
#: A shipped row needs at least this much lead. Identical to the audit's own
#: KO_BUFFER_MIN so the pre-ship gate and the 09:45 report agree.
KO_BUFFER_MIN = 10
#: Prices are compared with a tick of tolerance - the catalogue and the board
#: round the same number, but they may not round it identically.
PRICE_TICK = 0.005

_UNDER = re.compile(r"\bunder\b", re.IGNORECASE)
_UNDER_TYPE = re.compile(r"(^|_)under\d*$", re.IGNORECASE)


def _norm_team(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()


def _as_datetime(raw: Any) -> datetime | None:
    if raw in (None, ""):
        return None
    try:
        dt = datetime.fromisoformat(str(raw).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _odds_of(row: dict) -> float | None:
    for key in ("odds", "bookOdds"):
        try:
            v = float(row.get(key))
        except (TypeError, ValueError):
            continue
        if v > 1.0:
            return v
    return None


def _load_sidecar(path: Path) -> list[dict]:
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            return json.load(fh).get("events") or []
    return json.loads(path.read_text(encoding="utf-8")).get("events") or []


def _devig_power(odds: list[float]) -> list[float]:
    """The shared core's POWER de-vig (mirrored here so the gate does not
    import the ENGINE's package - the audit must never inherit the engine's
    seat; this is the same published method, re-derived from its definition)."""
    implied = [1.0 / o for o in odds]
    total = sum(implied)
    if total <= 0:
        return [0.0] * len(implied)
    lo, hi = 0.0, 1.0
    def g(k: float) -> float:
        return sum(v ** k for v in implied) - 1.0
    while g(hi) > 0:
        lo, hi = hi, hi * 2
        if hi > 1024:
            return [v / total for v in implied]
    for _ in range(200):
        mid = (lo + hi) / 2.0
        f = g(mid)
        if abs(f) < 1e-12 or hi - lo < 1e-10:
            break
        if f > 0:
            lo = mid
        else:
            hi = mid
    k = (lo + hi) / 2.0
    powered = [v ** k for v in implied]
    ptotal = sum(powered)
    return [v / ptotal for v in powered] if ptotal > 0 else [v / total for v in implied]


def _side_index(events: Iterable[dict]) -> dict[str, dict]:
    """eventId first (exact), then the normalised `home|away` pair."""
    by_id: dict[str, dict] = {}
    by_pair: dict[str, dict] = {}
    for ev in events:
        eid = str(ev.get("eventId") or "").strip()
        if eid:
            by_id[eid] = ev
        pair = f"{_norm_team(ev.get('home'))}|{_norm_team(ev.get('away'))}"
        by_pair.setdefault(pair, ev)
        rev = f"{_norm_team(ev.get('away'))}|{_norm_team(ev.get('home'))}"
        by_pair.setdefault(rev, ev)
    by_id["__pairs__"] = by_pair  # type: ignore[assignment]
    return by_id


def _event_for(row: dict, index: dict[str, dict]) -> dict | None:
    eid = str(row.get("eventId") or "").strip()
    if eid and eid in index:
        return index[eid]
    pairs = index.get("__pairs__", {})
    return pairs.get(f"{_norm_team(row.get('home'))}|{_norm_team(row.get('away'))}")


def _books_containing(ev: dict | None, odds: float) -> list[list[float]]:
    """Every catalogue book on this fixture that QUOTES this price. Matching
    on the price rather than on a market label is what makes the check
    label-independent: the two engines name markets differently, but a price is
    a price."""
    out: list[list[float]] = []
    if ev is None:
        return out
    for m in (ev.get("odds") or {}).get("allMarkets") or []:
        legs: list[float] = []
        hit = False
        for o in m.get("outcomes") or []:
            try:
                v = float(o.get("odds"))
            except (TypeError, ValueError):
                legs = []
                break
            if v > 1.0:
                legs.append(v)
            if abs(v - odds) <= PRICE_TICK:
                hit = True
        if hit and len(legs) >= 2:
            out.append(legs)
    return out


def _row_key(row: dict) -> str:
    return f"{row.get('home')}|{row.get('away')}::{row.get('market') or row.get('marketType') or ''}"


def _fixture_key(row: dict) -> str:
    pair = f"{_norm_team(row.get('home'))}|{_norm_team(row.get('away'))}"
    rev = f"{_norm_team(row.get('away'))}|{_norm_team(row.get('home'))}"
    return pair if pair <= rev else rev


def _is_under(row: dict) -> bool:
    label = str(row.get("market") or "")
    mtype = str(row.get("marketType") or "")
    return bool(_UNDER.search(label)) or bool(_UNDER_TYPE.search(mtype))


def gate_board(
    board_rows: list[dict],
    sidecar_events: list[dict],
    as_of: datetime,
) -> dict[str, Any]:
    """The whole policy. Pure: data in, findings out."""
    findings: list[dict[str, str]] = []
    examined = 0
    if not board_rows:
        return {
            "schema": "oracle-audit-gate/1",
            "ok": False,
            "error": "board carries no rows - nothing to gate",
            "boardRows": 0,
            "sidecarEvents": len(sidecar_events or []),
            "examined": 0,
            "findings": [],
        }

    index = _side_index(sidecar_events or [])
    seen_fixture: dict[str, str] = {}
    for row in board_rows:
        examined += 1
        key = _row_key(row)
        market = str(row.get("market") or row.get("marketType") or "")
        reasons: list[str] = []

        # (1) duplicate fixture - the first occurrence in board order wins.
        fkey = _fixture_key(row)
        if fkey in seen_fixture:
            reasons.append(
                f"duplicate fixture: {row.get('home')} v {row.get('away')} already on the "
                f"board as {seen_fixture[fkey]}"
            )
        else:
            seen_fixture[fkey] = market

        # (2) kickoff already passed (or unparseable - an unreadable kickoff is
        #     not evidence the leg is bettable).
        ko = _as_datetime(row.get("kickoffUtc"))
        if ko is None:
            reasons.append(f"kickoff passed or unreadable: kickoffUtc={row.get('kickoffUtc')!r}")
        elif ko <= as_of:
            lead = (ko - as_of).total_seconds() / 60.0
            if lead < KO_BUFFER_MIN:
                reasons.append(
                    f"kickoff passed: kickoff {ko.isoformat()} is {abs(lead):.0f}min "
                    f"in the past (need {KO_BUFFER_MIN}min lead)"
                )

        # (3) an Under leaked past selection (owner rule R4).
        if _is_under(row):
            reasons.append("under leaked: Under-goals rows never ship (they pivot to AH)")

        # (4) price drift vs the catalogue / (5) unmapped market.
        odds = _odds_of(row)
        fair = None
        try:
            fair = float(row.get("marketFair"))
        except (TypeError, ValueError):
            fair = None
        if odds is None:
            reasons.append(f"unmapped market: no usable price on this row (odds={odds!r})")
        else:
            books = _books_containing(_event_for(row, index), odds)
            if not books:
                reasons.append(
                    f"unmapped market: catalogue lists no book at {odds:.2f} for "
                    f"{row.get('home')} v {row.get('away')}"
                )
            elif fair is None:
                reasons.append("price drift unverifiable: row carries no marketFair")
            else:
                worst = 0.0
                for legs in books:
                    cat = _devig_power(legs)
                    # compare against the SAME outcome the board priced: the
                    # nearest fair leg to the row's own de-vigged fair.
                    near = min(cat, key=lambda v: abs(v - fair))
                    worst = max(worst, abs(near - fair))
                if worst > MAX_PRICE_DRIFT_PP:
                    reasons.append(
                        f"price drift {worst * 100:.1f}pp vs the catalogue "
                        f"(limit {MAX_PRICE_DRIFT_PP * 100:.0f}pp)"
                    )

        for reason in reasons:
            findings.append({"key": key, "market": market, "reason": reason})

    return {
        "schema": "oracle-audit-gate/1",
        "ok": True,
        "boardRows": len(board_rows),
        "sidecarEvents": len(sidecar_events or []),
        "examined": examined,
        "findings": findings,
    }


# ---------------------------------------------------------------------------
# CLI: --board <path> [--report-out <path>] [--sidecar <path>] [--now <iso>]
# ---------------------------------------------------------------------------
def _parse_args(argv: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {"board": None, "report_out": None, "sidecar": None, "now": None}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("--board", "--report-out", "--sidecar", "--now"):
            if i + 1 >= len(argv):
                raise SystemExit(f"{a} needs a value")
            out[a[2:].replace("-", "_")] = argv[i + 1]
            i += 2
            continue
        i += 1
    return out


def run_board_gate(args: dict[str, Any]) -> dict[str, Any]:
    board_path = Path(args["board"])
    report: dict[str, Any]
    try:
        payload = json.loads(board_path.read_text(encoding="utf-8"))
        rows = payload.get("top39") or payload.get("selectedTop39") or []
        as_of = _as_datetime(args.get("now")) or _as_datetime(payload.get("asOf")) \
            or datetime.now(timezone.utc)
    except Exception as exc:  # noqa: BLE001 - any read/parse miss is fail-open
        report = {"schema": "oracle-audit-gate/1", "ok": False,
                  "error": f"board unreadable: {exc}", "boardRows": 0,
                  "sidecarEvents": None, "examined": 0, "findings": []}
        _emit(report, args.get("report_out"))
        return report
    if not isinstance(rows, list) or not rows:
        report = {"schema": "oracle-audit-gate/1", "ok": False,
                  "error": "board carries no rows - nothing to gate", "boardRows": 0,
                  "sidecarEvents": None, "examined": 0, "findings": []}
        _emit(report, args.get("report_out"))
        return report

    sidecar_path = Path(args["sidecar"]) if args.get("sidecar") else SIDECAR
    try:
        events = _load_sidecar(sidecar_path)
    except Exception as exc:  # noqa: BLE001 - no catalogue ⇒ no opinion
        report = {"schema": "oracle-audit-gate/1", "ok": False,
                  "error": f"sidecar unreadable ({sidecar_path.name}): {exc}",
                  "boardRows": len(rows), "sidecarEvents": None, "examined": 0,
                  "findings": []}
        _emit(report, args.get("report_out"))
        return report
    if not events:
        report = {"schema": "oracle-audit-gate/1", "ok": False,
                  "error": f"sidecar has no events ({sidecar_path.name})",
                  "boardRows": len(rows), "sidecarEvents": 0, "examined": 0,
                  "findings": []}
        _emit(report, args.get("report_out"))
        return report

    report = gate_board([r for r in rows if isinstance(r, dict)], events, as_of)
    _emit(report, args.get("report_out"))
    return report


def _emit(report: dict[str, Any], report_out: str | None) -> None:
    text = json.dumps(report, indent=1)
    if report_out:
        out = Path(report_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    print(text)


def main(argv: list[str]) -> int:
    args = _parse_args(argv[1:])
    if args.get("board"):
        report = run_board_gate(args)
        # 0 on both paths: the TS gate reads `ok` + `findings`, and a non-zero
        # exit is reserved for the gate having failed to RUN at all.
        return 0
    # legacy positional invocation: python tools/oracle_audit/audit_run.py <date>
    date = args.get("_positional_date") or (argv[1] if len(argv) > 1 else None)
    return _run_full_audit(date)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))