"""[Phase 8] Closing-line value (CLV) — the log form, and the kickoff window.

WHY THIS IS ITS OWN MODULE
--------------------------
CLV is the only edge measure in the repo that is available BEFORE the result is
known: `odds_taken / odds_close` is a fact about two prices, so it survives a
postponement that the win/loss column does not. It is also the measure most
easily reported wrongly, because two different formulas are both called "CLV":

* `odds_taken / odds_close - 1`  — a *ratio*, linear in price.
* `log(odds_taken / odds_close)` — the *log* form the plan asks for.

They agree in sign and ordering (log is a monotone transform of the ratio) and
disagree in every other respect that matters: the log form is symmetric around
"no value" (`-10%` and `+10%` are the same magnitude), it is additive across
picks (a mean of logs is a geometric mean of ratios, so the headline number is
not dominated by one longshot), and it is the natural scale for a price, whose
ratios are multiplicative. `settle_daily.py` publishes the RATIO on its `clv`
field; this module publishes the LOG on `clv_log` and never overwrites the other,
because a consumer that silently switched formulas would report a different
headline for the same day with no diff to show for it.

    clv_linear = expm1(clv_log)        exactly, by construction

MISSING IS NOT ZERO
-------------------
Every entry point returns `None` for a missing/invalid price, never `0.0`. A
`0.0` CLV is a real, meaningful claim ("we took exactly the closing price"); using
it as the fallback for "we never captured a close" would make an unmeasured
fleet look perfectly efficient. `mean_clv` therefore reports `n` (rows with both
prices) and `rows` (rows considered) beside the mean, so an absent close is a
counted gap rather than a silent zero.

THE KICKOFF WINDOW
------------------
`closing_price` picks the LAST re-price strictly BEFORE kickoff. A snapshot
taken after the whistle carries in-play prices, and pasting an in-play price
into a `closing_odds` field manufactures CLV out of a price the book never
offered pre-match. Snapshots with no parseable `snapshotAt` are DROPPED rather
than assumed to be pre-kickoff: an undated snapshot has no position on the
timeline, and "probably before" is how a closing price becomes an in-play one.

The quote RESOLUTION itself (which snapshot block holds our price, and the
partner-price + overround corroboration that proves the block is this
selection) is NOT reimplemented here — it is `settle_daily.closing_quote_for`,
which is the audited one. This module only chooses the WINDOW and does the
arithmetic.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Iterable, Optional

#: Result letters that count as a *settled* row for CLV purposes. `P` (push) and
#: the half outcomes still have a real price movement, so they are INCLUDED; only
#: a row with no result at all is excluded, because CLV does not depend on the
#: result and excluding a settled row would quietly bias the mean.
SETTLED_LETTERS: frozenset[str] = frozenset({"W", "L", "P", "V", "U"})


def _price(v: Any) -> Optional[float]:
    """A usable decimal price > 1.0, else None.

    `1.0` is refused, not clamped: a 1.0 "price" is a missing price, and
    `log(taken / 1.0)` is a large finite number that would read as enormous CLV
    rather than as the absence of a close.
    """
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, str):
        try:
            f = float(v.strip())
        except ValueError:
            return None
    elif isinstance(v, (int, float)):
        f = float(v)
    else:
        return None
    if not math.isfinite(f) or f <= 1.0:
        return None
    return f


def parse_utc(v: Any) -> Optional[datetime]:
    """ISO-8601 -> aware UTC datetime, or None.

    A naive string is read as UTC rather than as local time: every timestamp in
    this repo (kickoff, snapshotAt, settledAt) is written with an explicit `Z`,
    and guessing a local offset on the few that are not would move a snapshot
    across the kickoff boundary — which is precisely the boundary CLV depends on.
    """
    if not isinstance(v, str):
        return None
    s = v.strip()
    if not s:
        return None
    if s.endswith(("Z", "z")):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def clv_log(odds_taken: Any, closing_odds: Any) -> Optional[float]:
    """`log(odds_taken / odds_close)`, or None when either price is unusable.

    Positive = we took a better price than the close = we beat the market. This
    is the plan's definition, verbatim.
    """
    taken = _price(odds_taken)
    close = _price(closing_odds)
    if taken is None or close is None:
        return None
    return math.log(taken / close)


def clv_linear(odds_taken: Any, closing_odds: Any) -> Optional[float]:
    """`odds_taken / odds_close - 1`. The RATIO form `settle_daily.py` publishes.

    Kept so a consumer can convert either way without re-deriving the algebra,
    and so the two fields can be asserted consistent against each other in a
    test rather than trusted to agree.
    """
    taken = _price(odds_taken)
    close = _price(closing_odds)
    if taken is None or close is None:
        return None
    return taken / close - 1.0


def clv_pct(odds_taken: Any, closing_odds: Any) -> Optional[float]:
    """`clv_log` as a percentage. `-3.0` means 3% behind the close.

    Part of the public CLV surface alongside `clv_log` / `clv_linear`: the
    ledger stores the log form and a reader wanting a percentage multiplies by
    100 (as `mean_clv` does internally). Kept as a named entry point so the
    three forms cannot drift apart, and pinned by
    `test_settlement_writeback.py::test_all_three_clv_forms_are_one_transform`.
    """
    v = clv_log(odds_taken, closing_odds)
    return None if v is None else v * 100.0


# ── the kickoff window ─────────────────────────────────────────────────────────

def snapshots_before_kickoff(
    snapshots: Iterable[dict], kickoff_utc: Any
) -> list[dict]:
    """Snapshots taken strictly before `kickoff_utc`, oldest first.

    Dated at or after kickoff (in-play prices), and undated snapshots, are
    dropped. Ordered by `snapshotAt` ascending so the caller can take the last
    element as "the closing re-price".
    """
    ko = parse_utc(kickoff_utc)
    if ko is None:
        return []
    kept: list[tuple[datetime, dict]] = []
    for s in snapshots or []:
        at = parse_utc(s.get("snapshotAt") or s.get("capturedAt") or s.get("at"))
        if at is None or at >= ko:
            continue
        kept.append((at, s))
    kept.sort(key=lambda pair: pair[0])
    return [s for _, s in kept]


def closing_price(
    row: dict, snapshots: Iterable[dict], *, quote_for
) -> tuple[Optional[float], bool, str]:
    """The closing price for one ledger row: `(odds, usable, why)`.

    `quote_for(market_type, odds_block) -> ClosingQuote` is INJECTED — pass
    `settle_daily.closing_quote_for`. The corroboration rules (partner leg
    present, implied overround > 1) live in that function and are the audited
    ones; duplicating them here would be a second place for the feed-swap bug to
    hide. What this function owns is the window: it hands `quote_for` only the
    pre-kickoff snapshots and lets the latest one win.

    `usable=False` does NOT mean the price is discarded — it is returned so the
    row can publish an auditable number alongside a flag saying the block could
    not be proven to be this selection. `mean_clv(..., require_usable=True)` is
    what excludes them.
    """
    market_type = str(row.get("marketType") or row.get("market_type") or "")
    window = snapshots_before_kickoff(snapshots, row.get("kickoffUtc"))
    if not window:
        return None, False, "no pre-kickoff closing snapshot captured for this fixture"
    last = window[-1]
    q = quote_for(market_type, last.get("odds") or {})
    return q.odds, bool(q.usable), q.why


# ── aggregation ────────────────────────────────────────────────────────────────

def _row_prices(row: dict) -> tuple[Any, Any, bool]:
    """`(odds_taken, closing_odds, settled)` from a row, tolerating both spellings.

    `settle_daily.py` writes `odds`; the engine ledger stamped by
    `oracle_indep_run.py` writes `odds_publish`; `workflows/settlement.md` calls
    the same field "the taken price" in both. Reading only one of them is how a
    whole fleet silently reports n=0 CLV.
    """
    taken = row.get("odds")
    if taken is None:
        taken = row.get("odds_publish")
    close = row.get("closing_odds")
    letter = str(row.get("result") or "").strip().upper()
    settled = letter in SETTLED_LETTERS
    return taken, close, settled


def mean_clv(
    rows: Iterable[dict],
    *,
    require_usable: bool = True,
    field: str = "clv_log",
    settled_only: bool = True,
) -> dict:
    """Mean CLV over `rows`, with the denominator published beside it.

    * `settled_only=False` counts rows with no result yet (CLV is a fact about two
      prices, known before the match ends); the default keeps the old behaviour.

    * `field` names the per-row value to average. Defaults to `clv_log` (the
      plan's log form). Pass `field="clv"` to average the ratio form.
    * `require_usable` (default) drops rows whose closing block failed
      corroboration — the typed-field corruption documented in
      `settle_daily.closing_quote_for` produced a -65% CLV on one row by
      reading a second-half DNB *away* price as the full-time DNB *home* price.
    * Rows whose recorded `field` is absent fall back to recomputing from
      `odds`/`closing_odds`, so a row written before this module existed is
      still counted instead of being dropped for want of a derived field.

    Returns `{n, rows, mean, mean_pct, median, stdev, min, max}` with `mean`
    None when nothing was measurable. `n` is what went into the mean; `rows` is
    how many settled rows were offered, so `n < rows` is the count of rows lost
    to a missing or unusable close.
    """
    values: list[float] = []
    considered = 0
    for row in rows or []:
        taken, close, settled = _row_prices(row)
        if settled_only and not settled:
            continue
        considered += 1
        if require_usable and row.get("clv_suspect"):
            continue
        v = row.get(field)
        if v is None or isinstance(v, bool):
            v = clv_log(taken, close) if field == "clv_log" else clv_linear(taken, close)
        if v is None or isinstance(v, bool):
            continue
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        if math.isfinite(f):
            values.append(f)

    n = len(values)
    if n == 0:
        return {"n": 0, "rows": considered, "mean": None, "mean_pct": None,
                "median": None, "stdev": None, "min": None, "max": None}
    mean = math.fsum(values) / n
    ordered = sorted(values)
    mid = n // 2
    median = ordered[mid] if n % 2 else (ordered[mid - 1] + ordered[mid]) / 2.0
    var = math.fsum((v - mean) ** 2 for v in values) / n
    return {
        "n": n,
        "rows": considered,
        "mean": round(mean, 6),
        "mean_pct": round(mean * 100.0, 3),
        "median": round(median, 6),
        "stdev": round(math.sqrt(var), 6),
        "min": round(ordered[0], 6),
        "max": round(ordered[-1], 6),
    }


def clv_by(rows: Iterable[dict], key: str, **kw) -> dict[str, dict]:
    """`mean_clv` grouped by one row field (e.g. `family`, `league`, `track`).

    Groups with nothing measurable are still present, with `mean: None` — an
    absent cell in a CLV table is a claim about a family, and hiding it is how a
    family with no closing capture looks like a family nobody bet.
    """
    groups: dict[str, list[dict]] = {}
    for row in rows or []:
        groups.setdefault(str(row.get(key) if row.get(key) is not None else "?"), []).append(row)
    return {k: mean_clv(v, **kw) for k, v in sorted(groups.items())}
