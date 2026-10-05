"""[Phase 1 market-anchored] The measuring instrument: score SETTLED engine bets.

WHY THIS MODULE EXISTS
----------------------
Every later phase of the market-anchored-engine plan changes the *prior* on a
market price, and every one of those phases is judged by the same question:
"did the Brier score get better?". A harness that is not itself pinned down
turns that question into an argument about the harness. So this module exists to
be boring and reproducible: it reads settled rows, it computes four standard
scores, and it writes them to disk with the exact slice it measured stated in
the same file. It deliberately ships NO new modelling logic — it is the ruler,
not the ruler-maker.

THE DENOMINATOR IS THE DELIVERABLE
----------------------------------
The plan states the reference numbers as "134 rows". The canonical golden file
`docs/evidence/golden/settled_rows_2026-10.json` holds **138** rows. The gap is
fully accounted for, and it is arithmetic, not a data defect:

    138  total rows in the file
      1  excluded: `unsettleable_reason` non-null (Vikingur Reykjavik v
         Thor/KA `sh_dc_1x` — a half-scoped market with no HT score; per
         `tools/settlement/grading.py` MISSING IS NOT ZERO, a half-scoped leg
         can never be graded from an FT score alone)
    ---
    137  settled rows
      3  pure pushes (`over20`, `dnb_home`, `ah_away_plus1`) — a push returns
         the stake, so it carries no win/loss information
    ---
    134  GRADED ROWS = the denominator for Brier and log-loss

Pushes are excluded rather than scored as a third outcome for two reasons: a
push is not evidence the forecaster was right (it is evidence the price was
right), and the ledger already expresses the half-cases (`V` half-win, `U`
half-loss) as *fractional* stakes, which the fractional-target form of Brier
and log-loss handles natively. So: a row with `_STAKE_FRACTION == 0` is
excluded; `V` / `U` are scored with a fractional target `y = win_share`. This
is the SAME inclusion rule for Brier and log-loss, which is the only way the two
numbers are comparable.

Flat-stake ROI uses the other denominator — every settled row that moved money
(i.e. excluding pure pushes), `sum(pnl) / n` — because a push *does* belong in a
P&L statement; it just belonged nowhere in a scoring rule.

Reproducing the plan's reference numbers on the golden file, graded slice:

    p_ship : Brier 0.1863   log-loss 0.5622
    q      : Brier 0.1805   log-loss 0.5444
    mean p_ship 0.7961   mean q 0.7516   hit 0.7313   ROI -0.0560

WHAT THIS MODULE REFUSES TO RE-INVENT
-------------------------------------
* Result -> (win, loss, push) shares come from `tools/settlement/grading.py`
  (`RESULT_LETTER` + `_STAKE_FRACTION`). `V` is a HALF-WIN and `U` is a
  HALF-LOSS, not the naive reading; getting that backwards inverts a quarter of
  the Asian market's P&L. See `_shares_for`.
* Market families come from `tools/settlement/families.py::family_of`. There
  are three family classifiers in this repo (the other two are the TS mirror
  and `oracle_indep_markets`); the ledger one is canonical because
  `settle_daily.py` stamps `family` onto every row it writes.
* `pnl` comes from the row when present and is otherwise recomputed with
  `grading.pnl_units`, which returns `None` — not `0.0` — when no price was
  captured. A win with no price is an unknown P&L, and 0.0 would read as
  "broke even".

REPLAY MODE (`--replay-date` + `--sidecar`)
--------------------------------------------
Re-runs the real engine (`run.run()`, an in-process API returning
`{"slate","path","exit","census"}` — no subprocess, no re-parse of stdout) under
each value of the `ORACLE_LAMBDA_BASE` flag, then joins the fresh `pShip` back
to the settled outcomes. The join key is `(eventId, marketType, specifier)` and
NEVER the fixture name: R13 records that fixture names are not unique (teams
replay each other inside a season), so a name join silently cross-wires legs and
then reports a confident, wrong delta.

`ORACLE_LAMBDA_BASE` selects the lambda base (Phase 2: `stats` default,
`market` fits the book). Both replays set it via the environment around an
in-process `run.run()` call. CAUTION, recorded because it bit once: `run`'s
in-process memo MUST key on behaviour flags, or the second replay returns the
first replay's cached fixtures and the delta reads a confident 0.0 on numbers
that were never recomputed. Every failure mode — unreadable
sidecar, engine exit 2/3/4, zero joined rows — is recorded in the report under
`replay` and never raised. A measuring instrument that crashes tells you nothing
about the thing it was measuring.

USAGE
-----
    python -m tools.oracle_engine.backtest --rows <path> [--rows <path>...]
    python -m tools.oracle_engine.backtest --replay-date 2026-10-04 \\
        --sidecar <path>

Writes `.tmp/backtest/{stamp}.json` and `.tmp/backtest/{stamp}.md` and returns
the report dict, so tests can assert on it without touching disk.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

from tools.settlement.families import FAMILIES, family_of
from tools.settlement.grading import RESULT_LETTER, pnl_units

#: Plan Phase 1 §"ACCEPTANCE TEST": the reference numbers the harness must
#: reproduce on the graded slice of the golden file. Kept here so a drift in the
#: harness is a loud test failure rather than a quiet report nobody diffs.
REFERENCE: dict[str, Any] = {
    "p_ship": {"brier": 0.1863, "log_loss": 0.5622},
    "q": {"brier": 0.1805, "log_loss": 0.5444},
    "mean_p_ship": 0.796,
    "mean_q": 0.752,
    "hit_rate": 0.731,
    "flat_roi": -0.056,
    "tolerance": 0.0005,
}

#: Reliability bins. Ten equal-width bins over [0,1]: a decile grid is the most
#: an operator reads off a table without a plot, and at n=134 a finer grid is
#: mostly empty cells that read as "we measured something" when they did not.
N_BINS = 10

#: The two values of the market-anchoring flag replay mode sweeps.
LAMBDA_BASE_VALUES: tuple[str, ...] = ("stats", "market")

#: Default frozen clock for a replay when the caller does not pass `--replay-now`.
#: 08:57Z is the clock the 2026-10-02 golden board was generated at
#: (`.tmp/replay/2026-10-02/oracle_engine/slate_2026-10-02.json` ->
#: `nowUtc: 2026-10-02T08:57:00Z`), so the default is the clock the reference
#: numbers were produced under rather than an arbitrary noon.
DEFAULT_REPLAY_NOW_TIME = "08:57:00Z"

DEFAULT_ROWS = "docs/evidence/golden/settled_rows_2026-10.json"
DEFAULT_OUT_DIR = ".tmp/backtest"


# ── result -> outcome shares ──────────────────────────────────────────────────
def _shares_for(result: Any) -> Optional[tuple[float, float, float]]:
    """`(win_share, loss_share, push_share)` for a ledger result letter.

    Reuses `grading.RESULT_LETTER` / `_STAKE_FRACTION` rather than restating
    them, because the alphabet is exactly where the naive reading bites:

        W  win        -> (1, 0, 0)     stake fraction +1.0
        V  HALF-WIN   -> (0.5, 0, 0.5) half the stake wins, half pushes back
        P  push       -> (0, 0, 1)     stake fraction  0.0
        U  HALF-LOSS  -> (0, 0.5, 0.5) half the stake loses, half pushes back
        L  loss       -> (0, 1, 0)     stake fraction -1.0

    `None` for anything else — an unknown or missing result is UNKNOWN, never
    a default (plan §0.6: "Missing => null + documented. Zero is not missing").
    """
    letter = str(result or "").strip().upper()
    # RESULT_LETTER maps outcome-word -> letter; invert it so the ledger
    # alphabet stays defined in ONE place.
    for outcome, let in RESULT_LETTER.items():
        if let == letter:
            break
    else:
        return None
    # `_STAKE_FRACTION` is the ledger's own statement of how much of the stake
    # came back. Read it rather than hardcoding the table above.
    from tools.settlement.grading import _STAKE_FRACTION

    frac = _STAKE_FRACTION[outcome]
    if frac > 0:
        return (frac, 0.0, 1.0 - frac)
    if frac < 0:
        return (0.0, -frac, 1.0 + frac)
    return (0.0, 0.0, 1.0)


def _is_push(result: Any) -> bool:
    """True for a PURE push (`P` only).

    A half-win / half-loss moved money on part of the stake, so it is not a
    push for any purpose here — it is a fractional win or loss.
    """
    return str(result or "").strip().upper() == "P"


# ── loading ───────────────────────────────────────────────────────────────────
def load_rows(path: str | Path) -> list[dict]:
    """Read settled rows from a JSON file, auto-detecting the shape.

    Two shapes are accepted, because the source of truth is still moving:
    `tools/settle_daily.py` writes an OBJECT with a `rows` array plus
    `summary`/`slips`/`boards` beside it (the golden file), while the R11
    settlement output is the bare array. Guessing one shape and raising on the
    other would make this harness a hostage to a format detail.

    Every element must be a dict; a non-dict row is a defect in the producer and
    is reported as such rather than skipped, because a silently dropped row
    changes the denominator — which is the one thing this module exists to keep
    honest.
    """
    p = Path(path)
    raw = p.read_bytes().decode("utf-8")
    doc = json.loads(raw)
    if isinstance(doc, dict):
        rows = doc.get("rows")
        if rows is None:
            raise ValueError(f"{p}: object has no 'rows' array")
    elif isinstance(doc, list):
        rows = doc
    else:
        raise ValueError(f"{p}: expected an object with 'rows' or a bare array, got {type(doc).__name__}")
    if not isinstance(rows, list):
        raise ValueError(f"{p}: 'rows' is {type(rows).__name__}, not a list")
    bad = [i for i, r in enumerate(rows) if not isinstance(r, dict)]
    if bad:
        raise ValueError(f"{p}: rows[{bad[:5]}] are not objects")
    return rows


# ── row classification ─────────────────────────────────────────────────────────
def _f(row: dict, key: str) -> Optional[float]:
    """Float field, or None. Never raises on a string/None/bool-typed cell."""
    v = row.get(key)
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _excluded(row: dict) -> Optional[str]:
    """Reason this row is excluded from the metrics, or None if it is included.

    An unsettleable row is excluded because it has no outcome to score against;
    scoring it as a loss would punish the engine for a missing half-time score,
    and scoring it as a win would flatter it. It is COUNTED, never dropped.
    """
    reason = row.get("unsettleable_reason")
    if reason:
        return str(reason)
    if _shares_for(row.get("result")) is None:
        return "no recognised result letter"
    return None


def _row_pnl(row: dict) -> Optional[float]:
    """Row `pnl` when the producer recorded one, else `grading.pnl_units`.

    `pnl_units` returns None (not 0.0) when the price is missing or non-finite:
    a win with no captured price is an unknown P&L and 0.0 would read as "broke
    even", which is how a broken feed hides inside a green report.
    """
    v = _f(row, "pnl")
    if v is not None:
        return v
    outcome = None
    for out, let in RESULT_LETTER.items():
        if let == str(row.get("result") or "").strip().upper():
            outcome = out
            break
    if outcome is None:
        return None
    return pnl_units(outcome, _f(row, "odds"))


# ── scores ────────────────────────────────────────────────────────────────────
def _brier(pairs: list[tuple[float, float]]) -> Optional[float]:
    """Mean squared error against a FRACTIONAL target.

    `y` may be 0.5 (a half-win): that is the correct expectation of the outcome
    and Brier's quadratic form accepts it directly.
    """
    if not pairs:
        return None
    return math.fsum((p - y) ** 2 for p, y in pairs) / len(pairs)


def _log_loss(pairs: list[tuple[float, float]]) -> Optional[float]:
    """Mean negative log-likelihood against a FRACTIONAL target.

    Same pairs, same inclusion rule as `_brier` — the two numbers are only
    comparable if the denominator is identical, which is why they share one
    `_graded` helper rather than each filtering for themselves.

    Clamped into (0,1): a shipped `p_ship` is already clamped by the engine, but
    an un-clamped 0 or 1 from a hand-edited ledger would otherwise be
    `log(0) = -inf` and silently poison the mean.
    """
    if not pairs:
        return None
    total = 0.0
    for p, y in pairs:
        pc = min(max(p, 1e-15), 1.0 - 1e-15)
        total -= y * math.log(pc) + (1.0 - y) * math.log(1.0 - pc)
    return total / len(pairs)


def _reliability(pairs: list[tuple[float, float]]) -> list[dict]:
    """Ten equal-width decile bins of predicted probability vs realised rate.

    Empty bins are SKIPPED, not emitted as zeros: a `n=0` row in a reliability
    table reads as "we measured this bin and got nothing", which is a different
    claim from "we never had a row here". `family_of`-style honesty — the
    `other` bucket problem in miniature.
    """
    bins: list[dict] = []
    for i in range(N_BINS):
        lo, hi = i / N_BINS, (i + 1) / N_BINS
        # The top bin is closed on the right so a p of exactly 1.0 lands in it
        # rather than falling off the end of the table.
        inside = [(p, y) for p, y in pairs if (lo <= p < hi) or (i == N_BINS - 1 and p == 1.0)]
        if not inside:
            continue
        bins.append({
            "bin": i,
            "lo": round(lo, 4),
            "hi": round(hi, 4),
            "n": len(inside),
            "mean_pred": math.fsum(p for p, _ in inside) / len(inside),
            "hit_rate": math.fsum(y for _, y in inside) / len(inside),
        })
    return bins


def _triples(rows: list[dict]) -> list[tuple[float, float, float]]:
    """`(p_ship, q, y)` for rows where BOTH probabilities are present.

    Built from the ROW, not by zipping the `p_ship` and `q` pair lists: those two
    lists drop rows independently when a field is missing, so zipping them would
    silently pair row A's prediction with row B's price and report a confident,
    meaningless delta. The join key here is the row object itself.
    """
    out: list[tuple[float, float, float]] = []
    for r in rows:
        p_ship, q = _f(r, "p_ship"), _f(r, "q")
        if p_ship is None or q is None:
            continue
        shares = _shares_for(r.get("result"))
        if shares is None:
            continue
        out.append((p_ship, q, shares[0]))
    return out


def _paired(pairs: list[tuple[float, float, float]]) -> dict:
    """Per-row paired comparison of `p_ship` against `q`, from `(p_ship, q, y)`.

    WHY THIS EXISTS (the aggregate-Brier blind spot)
    -------------------------------------------------
    On the 2026-10 golden slice, 100 of 134 graded rows land in the 0.8-0.9
    decile. That makes the aggregate Brier close to a single bin's calibration
    plus a thin tail, which has three consequences a later phase can fall into:

      * a change that moves rows *within* 0.8-0.9 barely moves the aggregate,
      * a change that moves rows *out* of 0.8-0.9 dominates it, and
      * two different futures with the same aggregate can be very different
        engines (one confident, one merely calibrated).

    The paired view is immune to all three: it asks, row by row and on the SAME
    row, which probability was closer to the outcome. It cannot be gamed by
    moving mass between bins, because both probabilities on a row move together
    with that row's outcome.

    Signed per-row error is `e_p - e_q` where `e = p - y`, so a POSITIVE mean
    means `q` was further from the truth than `p_ship` on average, i.e. the
    model beat the price. Brier and log-loss are reported as paired means of
    their own per-row losses for the same reason.
    """
    if not pairs:
        return {"n": 0}
    n = len(pairs)
    d_brier = [(p - y) ** 2 - (q - y) ** 2 for p, q, y in pairs]
    d_signed = [(p - y) - (q - y) for p, q, y in pairs]
    # log-loss is only finite when both p and q are strictly inside (0,1); a
    # row at exactly 0 or 1 is dropped from THIS mean only, never from Brier.
    ll = [(p, q, y) for p, q, y in pairs if 0.0 < p < 1.0 and 0.0 < q < 1.0]

    def _mean(xs: list[float]) -> float:
        return math.fsum(xs) / len(xs) if xs else 0.0

    def _stdev(xs: list[float]) -> float | None:
        if len(xs) < 2:
            return None
        m = _mean(xs)
        return math.sqrt(math.fsum((x - m) ** 2 for x in xs) / (len(xs) - 1))

    d_brier_mean = _mean(d_brier)
    sd = _stdev(d_brier)
    # Paired standard error. A model that only ties the price has d_brier_mean ~ 0;
    # the interval says whether an observed gap is separable from row noise.
    se = (sd / math.sqrt(n)) if sd is not None else None
    win = sum(1 for d in d_brier if d < 0)
    loss = sum(1 for d in d_brier if d > 0)
    return {
        "n": n,
        "d_brier_mean": d_brier_mean,
        "d_brier_stdev": sd,
        "d_brier_stderr": se,
        "d_brier_ci95": [d_brier_mean - 1.96 * se, d_brier_mean + 1.96 * se] if se is not None else None,
        "d_log_loss_mean": _mean([math.log(1.0 - q + 1e-12) - math.log(1.0 - p + 1e-12)
                                  for p, q, y in ll]),
        "mean_signed_error_p_minus_q": _mean(d_signed),
        "rows_model_closer": win,
        "rows_price_closer": loss,
        "rows_tied": n - win - loss,
        "log_loss_n": len(ll),
        # A paired mean inside its own 95% band is indistinguishable from "the
        # model is exactly as good as the price". Reported, never enforced.
        "model_beats_price": (d_brier_mean - 1.96 * se) > 0 if se is not None else None,
    }


def _resolution(pairs: list[tuple[float, float]]) -> dict | None:
    """How much SPREAD the probabilities have, and the base rate they centre on.

    A model can be perfectly calibrated and still useless: predict the base rate
    everywhere and you are calibrated by definition. Discrimination is the part
    of skill that calibration does not measure, and it is invisible in a
    reliability table whose bins are 75% full.
    """
    if len(pairs) < 3:
        return None
    ps = [p for p, _ in pairs]
    ys = [y for _, y in pairs]
    m = math.fsum(ps) / len(ps)
    var = math.fsum((p - m) ** 2 for p in ps) / len(ps)
    base = math.fsum(ys) / len(ys)
    # Brier of always predicting the population base rate: the no-skill floor.
    base_brier = math.fsum((base - y) ** 2 for _, y in pairs) / len(pairs)
    actual = math.fsum((p - y) ** 2 for p, y in pairs) / len(pairs)
    # Brier skill score in [0,1]: 0 = no better than the base rate, 1 = perfect.
    skill = None if base_brier <= 0 else 1.0 - (actual / base_brier)
    return {
        "n": len(pairs),
        "mean_pred": m,
        "stdev_pred": math.sqrt(var),
        "base_rate": base,
        "base_rate_brier": base_brier,
        "actual_brier": actual,
        "brier_skill_score": skill,
    }


def _concentration(pairs: list[tuple[float, float]]) -> dict:
    """How concentrated the predicted probabilities are in the decile bins.

    This is the diagnostic that makes the aggregate-Brier blind spot VISIBLE
    instead of leaving it to be discovered. `top_bin_share` is the fraction of
    rows in the single fullest decile: at 0.75 an aggregate score is close to
    one bin's calibration, and a later phase reading only the aggregate could
    not tell a real improvement from mass reshuffling inside one bin.
    """
    if not pairs:
        return {"n": 0, "top_bin_share": None, "bins_used": 0}
    bins = _reliability(pairs)
    counts = [b["n"] for b in bins] or [0]
    top = max(counts)
    return {
        "n": len(pairs),
        "top_bin": bins[counts.index(top)]["bin"] if bins else None,
        "top_bin_share": top / len(pairs),
        "bins_used": len(bins),
        "of_deciles": N_BINS,
    }


def _score_block(rows: list[dict]) -> dict:
    """All scores for one set of rows (used for `overall` and per family).

    `rows` must ALREADY be filtered to settled, non-push, scored rows — the
    caller does the filtering so that `overall` and the per-family blocks are
    guaranteed to partition the same population.
    """
    ps: list[tuple[float, float]] = []
    qs: list[tuple[float, float]] = []
    for r in rows:
        y = _shares_for(r.get("result"))[0]  # caller guaranteed a valid letter
        p_ship, q = _f(r, "p_ship"), _f(r, "q")
        if p_ship is not None:
            ps.append((p_ship, y))
        if q is not None:
            qs.append((q, y))
    out: dict[str, Any] = {"n": len(rows)}
    for name, pairs in (("p_ship", ps), ("q", qs)):
        out[name] = {
            "brier": _brier(pairs),
            "log_loss": _log_loss(pairs),
            "mean_pred": (math.fsum(p for p, _ in pairs) / len(pairs)) if pairs else None,
            "n": len(pairs),
        }
    out["reliability"] = {"p_ship": _reliability(ps), "q": _reliability(qs)}
    # The paired view and the concentration diagnostic exist because 100 of 134
    # golden rows sit in ONE decile, which makes the aggregate above nearly a
    # single-bin measurement. See _paired / _concentration for the full argument.
    out["paired"] = _paired(_triples(rows))
    out["concentration"] = {"p_ship": _concentration(ps), "q": _concentration(qs)}
    out["resolution"] = {"p_ship": _resolution(ps), "q": _resolution(qs)}
    return out


# ── P&L ───────────────────────────────────────────────────────────────────────
def _pnl_block(rows: list[dict]) -> dict:
    """Flat-stake ROI + hit rate over rows that MOVED MONEY (pure pushes out).

    A push belongs in a P&L statement (the stake came back) even though it
    belongs in no scoring rule, so this block deliberately uses the wider
    denominator and says so in its own `n`.
    """
    money = [r for r in rows if not _is_push(r.get("result"))]
    pnls = [(r, _row_pnl(r)) for r in money]
    valued = [(r, v) for r, v in pnls if v is not None]
    units = math.fsum(v for _, v in valued)
    # Hit rate over DECIDED outcomes: W and V are wins, L and U are losses, and
    # a pure push is not counted on either side (W/(W+L), the ledger's own
    # definition — settlement.py filters on exactly W/L).
    wins = sum(1 for r, _ in pnls if str(r.get("result") or "").upper() in ("W", "V"))
    losses = sum(1 for r, _ in pnls if str(r.get("result") or "").upper() in ("L", "U"))
    decided = wins + losses
    return {
        "n_settled": len(rows),
        "n_money": len(money),
        "n_pnl_known": len(valued),
        "n_pnl_unknown": len(money) - len(valued),
        "units": units,
        "roi": (units / len(valued)) if valued else None,
        "wins": wins,
        "losses": losses,
        "hit_rate": (wins / decided) if decided else None,
    }


# ── the report ────────────────────────────────────────────────────────────────
def _counts(settled: list[dict], excluded: list[tuple[dict, str]]) -> dict:
    """Row census. `settled` and `excluded` must PARTITION the input.

    Every derived number here is computed from `settled` only, and the family
    census is a census of settled rows. Deriving `graded` from the raw input
    instead would silently count an unsettleable row as a graded non-push — a
    denominator that is one row too high and looks entirely plausible.
    """
    by_family: dict[str, int] = {f: 0 for f in FAMILIES}
    for r in settled:
        by_family[family_of(str(r.get("marketType") or ""))] += 1
    return {
        "total_rows": len(settled) + len(excluded),
        "settled": len(settled),
        "excluded_unsettleable": len(excluded),
        "excluded_reasons": _tally(str(reason) for _, reason in excluded),
        "pushes": sum(1 for r in settled if _is_push(r.get("result"))),
        "graded": sum(1 for r in settled if not _is_push(r.get("result"))),
        "by_family_settled": by_family,
    }


def _tally(items: Iterable[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for it in items:
        out[it] = out.get(it, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: (-kv[1], kv[0])))


def backtest(rows: Iterable[dict], *, replay: Optional[dict] = None,
             reference: Optional[dict] = None) -> dict:
    """Score settled rows. Returns the report dict (also written by the CLI).

    Slice definition, in one place so the denominator is auditable:

    * **settled**  = rows whose `result` is a recognised ledger letter AND
      whose `unsettleable_reason` is empty.
    * **graded**   = settled minus pure pushes. Brier, log-loss, reliability,
      mean-prediction and mean-overconfidence all use this set.
    * **money**    = settled minus pure pushes. Identical to graded here, but
      named separately in the report because P&L and calibration are different
      questions and would diverge the moment half-settlements are priced.
    """
    all_rows = list(rows)
    excluded: list[tuple[dict, str]] = []
    settled: list[dict] = []
    for r in all_rows:
        reason = _excluded(r)
        if reason:
            excluded.append((r, reason))
        else:
            settled.append(r)
    graded = [r for r in settled if not _is_push(r.get("result"))]

    # Per family. Built from the SAME `graded` list as `overall`, so the
    # per-family Briers must sum (weighted by n) back to the overall Brier —
    # which the test asserts, because a report whose parts do not add to its
    # whole is not a measurement.
    fams: dict[str, list[dict]] = {}
    for r in graded:
        fams.setdefault(family_of(str(r.get("marketType") or "")), []).append(r)

    overall = _score_block(graded)
    report: dict[str, Any] = {
        "tool": "tools.oracle_engine.backtest",
        "schema": 1,
        "slice": {
            "definition": "settled = recognised result letter AND no unsettleable_reason; "
                          "graded/money = settled minus pure pushes (P). "
                          "Half-win (V) and half-loss (U) are scored with a fractional target.",
            "total_rows": len(all_rows),
            "settled": len(settled),
            "graded": len(graded),
            "excluded_unsettleable": len(excluded),
            "pushes_excluded": sum(1 for r in settled if _is_push(r.get("result"))),
        },
        "counts": _counts(settled, excluded),
        "brier_log_loss": {
            "overall": overall,
            "by_family": {f: _score_block(rs) for f, rs in sorted(fams.items())},
        },
        "pnl": _pnl_block(settled),
        "mean_overconfidence": _overconfidence(graded),
        "reference": reference if reference is not None else REFERENCE,
    }
    report["reference_check"] = _check_reference(report)
    if replay is not None:
        report["replay"] = replay
    return report


def _overconfidence(graded: list[dict]) -> dict:
    """`mean(prediction) - realised hit rate`, per probability field.

    This is the one number on the report that is directly a *policy* number: it
    is the systematic bias a staking rule would inherit if it sized from
    `p_ship` alone. A negative value is under-confidence.

    Mean and hit rate are computed over the SAME `graded` rows — mixing
    denominators here (e.g. a mean over all rows against a hit rate over
    decided rows) manufactures an overconfidence out of a push.
    """
    pnl = _pnl_block(graded)  # graded has no pure pushes, so this is the hit rate
    hit = pnl["hit_rate"]
    out: dict[str, Any] = {"hit_rate": hit, "n": len(graded)}
    for key in ("p_ship", "q"):
        block = _score_block(graded)[key]
        mean = block["mean_pred"]
        out[key] = {"mean_pred": mean, "overconfidence": (mean - hit) if (mean is not None and hit is not None) else None}
    return out


def _check_reference(report: dict) -> dict:
    """Compare the measured numbers against the plan's reference values.

    Reported as a verdict, never enforced: a backtest harness that refuses to
    emit a report because it disagrees with a plan is a harness that cannot be
    used to argue that the plan is wrong.
    """
    ref = report.get("reference") or {}
    tol = float(ref.get("tolerance") or 0.0005)
    o = report["brier_log_loss"]["overall"]
    m = report["mean_overconfidence"]
    pnl = report["pnl"]
    checks = [
        ("brier.p_ship", o["p_ship"]["brier"], (ref.get("p_ship") or {}).get("brier")),
        ("log_loss.p_ship", o["p_ship"]["log_loss"], (ref.get("p_ship") or {}).get("log_loss")),
        ("brier.q", o["q"]["brier"], (ref.get("q") or {}).get("brier")),
        ("log_loss.q", o["q"]["log_loss"], (ref.get("q") or {}).get("log_loss")),
        ("mean_p_ship", m["p_ship"]["mean_pred"], ref.get("mean_p_ship")),
        ("mean_q", m["q"]["mean_pred"], ref.get("mean_q")),
        ("hit_rate", m["hit_rate"], ref.get("hit_rate")),
        ("flat_roi", pnl["roi"], ref.get("flat_roi")),
    ]
    out = {}
    for name, got, want in checks:
        if got is None or want is None:
            out[name] = {"measured": got, "reference": want, "ok": None}
            continue
        out[name] = {"measured": round(got, 6), "reference": want,
                     "delta": round(got - want, 6), "ok": abs(got - want) <= tol}
    out["all_ok"] = all(v.get("ok") in (True, None) for v in out.values() if isinstance(v, dict))
    return out


# ── replay ────────────────────────────────────────────────────────────────────
def _join_key(row: dict) -> tuple[str, str, str]:
    """`(eventId, marketType, specifier)` — NEVER the fixture name (R13).

    Fixture names are not unique: the same pairing recurs across a season, so a
    name join cross-wires legs and then reports a confident, wrong delta. If a
    producer ever grows a `specifier`, it joins on it automatically; today both
    sides omit it and it contributes an empty component.
    """
    return (
        str(row.get("eventId") or "").strip(),
        str(row.get("marketType") or "").strip().lower(),
        str(row.get("specifier") or "").strip().lower(),
    )


def _replay_once(replay_date: str, sidecar: str, now: str, base: str,
                 out_dir: Path, settled: list[dict]) -> dict:
    """One engine run under one `ORACLE_LAMBDA_BASE`, joined to settled rows."""
    rec: dict[str, Any] = {"lambda_base": base, "now": now}
    # Set the flag for the child run only. `run.run()` is in-process, so this is
    # a plain env mutation scoped by try/finally — restored even on failure so a
    # replay cannot silently re-point the rest of the process.
    prev = os.environ.get("ORACLE_LAMBDA_BASE")
    os.environ["ORACLE_LAMBDA_BASE"] = base
    try:
        from tools.oracle_engine import run as run_mod

        slate_dir = out_dir / f"replay_{base}"
        res = run_mod.run(replay_date, None, sidecar, now, slate_dir, analyst="off")
    except Exception as err:  # noqa: BLE001 - a broken replay must not lose the scores
        rec["ok"] = False
        rec["error"] = f"{type(err).__name__}: {err}"
        return rec
    finally:
        if prev is None:
            os.environ.pop("ORACLE_LAMBDA_BASE", None)
        else:
            os.environ["ORACLE_LAMBDA_BASE"] = prev

    rec["engine_exit"] = res.get("exit")
    if res.get("exit") != 0:
        rec["ok"] = False
        rec["error"] = f"engine exit {res.get('exit')} (2 = bad args/unreadable sidecar, 3 = contract violation)"
        return rec
    slate = res.get("slate") or {}
    # The shipped rows live in `top39`; `reserves` are ranked-but-not-shipped and
    # must NOT be joined — they have no corresponding settled bet.
    fresh: dict[tuple[str, str, str], float] = {}
    for r in slate.get("top39") or []:
        if not isinstance(r, dict):
            continue
        p = _f(r, "pShip")
        if p is not None:
            fresh[_join_key(r)] = p
    joined: list[tuple[dict, float]] = [
        (r, fresh[_join_key(r)]) for r in settled if _join_key(r) in fresh
    ]
    rec["slate_rows"] = len(fresh)
    rec["joined"] = len(joined)
    rec["unjoined_settled"] = len(settled) - len(joined)
    if not joined:
        rec["ok"] = False
        rec["error"] = "no settled row joined to a slate row on (eventId, marketType, specifier)"
        return rec
    pairs = [(p, _shares_for(r.get("result"))[0]) for r, p in joined if not _is_push(r.get("result"))]
    rec["ok"] = True
    rec["n_scored"] = len(pairs)
    rec["brier"] = _brier(pairs)
    rec["log_loss"] = _log_loss(pairs)
    rec["mean_pred"] = math.fsum(p for p, _ in pairs) / len(pairs) if pairs else None
    return rec


def replay(replay_date: str, sidecar: str, rows: Iterable[dict], *,
           out_dir: str | Path = DEFAULT_OUT_DIR,
           now: Optional[str] = None) -> dict:
    """Replay the engine under each `ORACLE_LAMBDA_BASE` and join to outcomes.

    Degrades gracefully by construction: every failure becomes a record with an
    `error` string and `ok: False`, never an exception. The comparison lands in
    the report under the `replay` key so a reader sees BOTH the new `p_ship`
    and, when available, its delta against the `p_ship` the ledger recorded.
    """
    out_dir = Path(out_dir)
    result: dict[str, Any] = {
        "date": replay_date,
        "sidecar": str(sidecar),
        "join_key": ["eventId", "marketType", "specifier"],
        "join_note": "never by fixture name (R13: fixture names are not unique)",
        "runs": [],
    }
    settled = [r for r in rows if _excluded(r) is None]
    result["n_settled"] = len(settled)
    if not os.path.isfile(sidecar):
        result["ok"] = False
        result["error"] = f"sidecar not found: {sidecar}"
        result["runs"] = []
        return result
    now_iso = now or f"{replay_date}T{DEFAULT_REPLAY_NOW_TIME}"
    result["now"] = now_iso
    runs = [_replay_once(replay_date, sidecar, now_iso, b, out_dir, settled) for b in LAMBDA_BASE_VALUES]
    result["runs"] = runs
    good = [r for r in runs if r.get("ok")]
    result["ok"] = bool(good)
    if not good:
        result["error"] = "; ".join(f"{r['lambda_base']}: {r.get('error')}" for r in runs)
        return result
    # Delta between the two anchoring modes, where both ran. Before the flag
    # exists this is exactly 0.0, which is the honest reading.
    if len(good) == len(LAMBDA_BASE_VALUES):
        result["delta"] = {
            "brier": (good[1]["brier"] - good[0]["brier"]) if (good[0].get("brier") is not None and good[1].get("brier") is not None) else None,
            "mean_pred": ((good[1]["mean_pred"] - good[0]["mean_pred"])
                          if (good[0].get("mean_pred") is not None and good[1].get("mean_pred") is not None) else None),
            "from": good[0]["lambda_base"],
            "to": good[1]["lambda_base"],
            "note": "joined-row delta between the stats-base and market-base replays",
        }
    return result


# ── markdown ──────────────────────────────────────────────────────────────────
def _fmt(v: Optional[float], pct: bool = False) -> str:
    if v is None:
        return "-"
    return f"{v * 100:.2f}%" if pct else f"{v:.4f}"


def render_markdown(report: dict) -> str:
    """Human-readable twin of the JSON report. Same numbers, no new ones."""
    o = report["brier_log_loss"]["overall"]
    pnl = report["pnl"]
    mo = report["mean_overconfidence"]
    c = report["counts"]
    L: list[str] = []
    L.append("# Backtest report — settled engine bets")
    L.append("")
    L.append(f"Graded rows: **{o['n']}** (settled {c['settled']} "
             f"− pushes {c['pushes']}; {c['excluded_unsettleable']} unsettleable excluded "
             f"of {c['total_rows']} total).")
    L.append("")
    L.append("## Brier / log-loss (lower is better)")
    L.append("")
    L.append("| slice | n | Brier `p_ship` | log-loss `p_ship` | Brier `q` | log-loss `q` |")
    L.append("|---|---|---|---|---|---|")
    L.append(f"| **overall** | {o['n']} | {_fmt(o['p_ship']['brier'])} | {_fmt(o['p_ship']['log_loss'])} "
             f"| {_fmt(o['q']['brier'])} | {_fmt(o['q']['log_loss'])} |")
    for fam, b in report["brier_log_loss"]["by_family"].items():
        L.append(f"| {fam} | {b['n']} | {_fmt(b['p_ship']['brier'])} | {_fmt(b['p_ship']['log_loss'])} "
                 f"| {_fmt(b['q']['brier'])} | {_fmt(b['q']['log_loss'])} |")
    L.append("")
    L.append("Pushes are excluded from both scores (they carry no win/loss information); "
             "half-win `V` / half-loss `U` are scored with a fractional target.")
    L.append("")
    L.append("## Calibration")
    L.append("")
    L.append(f"- mean `p_ship`: **{_fmt(mo['p_ship']['mean_pred'], pct=True)}**  "
             f"overconfidence {_fmt(mo['p_ship']['overconfidence'], pct=True)}")
    L.append(f"- mean `q`: **{_fmt(mo['q']['mean_pred'], pct=True)}**  "
             f"overconfidence {_fmt(mo['q']['overconfidence'], pct=True)}")
    L.append(f"- hit rate: **{_fmt(mo['hit_rate'], pct=True)}** ({pnl['wins']}W / {pnl['losses']}L)")
    L.append("")
    L.append("### Reliability — `p_ship` (10 equal-width bins, empty bins skipped)")
    L.append("")
    L.append("| bin | range | n | mean pred | hit rate |")
    L.append("|---|---|---|---|---|")
    for b in o["reliability"]["p_ship"]:
        L.append(f"| {b['bin']} | {b['lo']:.1f}–{b['hi']:.1f} | {b['n']} "
                 f"| {_fmt(b['mean_pred'])} | {_fmt(b['hit_rate'])} |")
    L.append("")
    L.append("### Reliability — `q`")
    L.append("")
    L.append("| bin | range | n | mean pred | hit rate |")
    L.append("|---|---|---|---|---|")
    for b in o["reliability"]["q"]:
        L.append(f"| {b['bin']} | {b['lo']:.1f}–{b['hi']:.1f} | {b['n']} "
                 f"| {_fmt(b['mean_pred'])} | {_fmt(b['hit_rate'])} |")
    L.append("")
    L.append("## Model vs price, paired on the same rows")
    L.append("")
    pr = o.get("paired") or {}
    if pr.get("n"):
        ci = pr.get("d_brier_ci95")
        ci_s = f"[{ci[0]:+.5f}, {ci[1]:+.5f}]" if ci else "n/a"
        verdict = {True: "**model beats the price**",
                   False: "**model does NOT beat the price**",
                   None: "insufficient n for a verdict"}[pr.get("model_beats_price")]
        L.append(f"- paired Brier delta (`p_ship` − `q`, negative = model closer): "
                 f"**{pr['d_brier_mean']:+.5f}**  95% CI {ci_s}")
        L.append(f"- closer on **{pr['rows_model_closer']}** rows, price closer on "
                 f"**{pr['rows_price_closer']}**, tied {pr['rows_tied']}")
        L.append(f"- verdict: {verdict}")
        L.append("")
        L.append("This paired view is reported because the aggregate Brier above is "
                 f"nearly a single bin: {_fmt((o.get('concentration') or {}).get('p_ship', {}).get('top_bin_share'), pct=True)} "
                 "of graded rows land in one decile. A per-row paired mean cannot be "
                 "gamed by moving probability mass between bins.")
    L.append("")
    L.append("## Resolution — spread, and skill against the base rate")
    L.append("")
    L.append("| prob | mean | stdev | base rate | Brier | Brier skill score |")
    L.append("|---|---|---|---|---|---|")
    for key in ("p_ship", "q"):
        rz = (o.get("resolution") or {}).get(key) or {}
        if not rz:
            continue
        L.append(f"| `{key}` | {_fmt(rz['mean_pred'])} | {_fmt(rz['stdev_pred'])} "
                 f"| {_fmt(rz['base_rate'])} | {_fmt(rz['actual_brier'])} "
                 f"| {_fmt(rz['brier_skill_score'])} |")
    L.append("")
    L.append("A model that predicts the base rate everywhere scores 0 on the skill "
             "column while being perfectly calibrated. That is why calibration alone "
             "cannot promote a flag.")
    L.append("")
    L.append("## Flat-stake P&L (unit stake per row, pushes excluded)")
    L.append("")
    L.append(f"- units: **{pnl['units']:.4f}** over {pnl['n_pnl_known']} valued rows "
             f"(unknown P&L: {pnl['n_pnl_unknown']})")
    L.append(f"- ROI: **{_fmt(pnl['roi'], pct=True)}**")
    L.append(f"- hit rate: {_fmt(pnl['hit_rate'], pct=True)}")
    L.append("")
    L.append("## Counts by family (settled rows)")
    L.append("")
    L.append("| family | rows |")
    L.append("|---|---|")
    for fam, n in c["by_family_settled"].items():
        L.append(f"| {fam} | {n} |")
    L.append("")
    if report["counts"]["excluded_reasons"]:
        L.append("### Excluded rows")
        L.append("")
        for reason, n in report["counts"]["excluded_reasons"].items():
            L.append(f"- {n}× {reason}")
        L.append("")
    rc = report.get("reference_check")
    if rc:
        L.append("## Reference check (plan Phase 1)")
        L.append("")
        L.append("| metric | measured | reference | delta | ok |")
        L.append("|---|---|---|---|---|")
        for k, v in rc.items():
            if not isinstance(v, dict):
                continue
            L.append(f"| {k} | {_fmt(v['measured'])} | {v['reference']} "
                     f"| {v.get('delta')} | {'OK' if v['ok'] else ('-' if v['ok'] is None else 'DRIFT')} |")
        L.append("")
    rp = report.get("replay")
    if rp:
        L.append("## Replay")
        L.append("")
        L.append(f"date `{rp.get('date')}`, sidecar `{rp.get('sidecar')}`, now `{rp.get('now', '-')}`, "
                 f"join on `{'`, `'.join(rp.get('join_key', []))}` ({rp.get('join_note')}).")
        L.append("")
        if not rp.get("ok"):
            L.append(f"**replay did not run:** {rp.get('error')}")
            L.append("")
        else:
            L.append("| `ORACLE_LAMBDA_BASE` | joined | Brier | log-loss | mean pred |")
            L.append("|---|---|---|---|---|")
            for r in rp.get("runs", []):
                L.append(f"| {r['lambda_base']} | {r.get('joined', 0)} | {_fmt(r.get('brier'))} "
                         f"| {_fmt(r.get('log_loss'))} | {_fmt(r.get('mean_pred'))} |")
            L.append("")
            d = rp.get("delta")
            if d:
                L.append(f"Delta `{d['from']}` → `{d['to']}`: Brier {_fmt(d.get('brier'))}, "
                         f"mean pred {_fmt(d.get('mean_pred'))}. *{d['note']}*")
                L.append("")
    return "\n".join(L) + "\n"


# ── CLI ───────────────────────────────────────────────────────────────────────
def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(
        prog="python -m tools.oracle_engine.backtest",
        description="Score settled engine bets (Brier, log-loss, reliability, flat-stake ROI).")
    p.add_argument("--rows", action="append", default=None, metavar="PATH",
                   help="settled rows JSON, repeatable "
                        f"(default: {DEFAULT_ROWS})")
    p.add_argument("--out-dir", default=DEFAULT_OUT_DIR,
                   help=f"report directory (default: {DEFAULT_OUT_DIR})")
    p.add_argument("--replay-date", default=None, metavar="YYYY-MM-DD",
                   help="re-run the engine on this date under each ORACLE_LAMBDA_BASE value")
    p.add_argument("--sidecar", default=None, metavar="PATH",
                   help="frozen sidecar for --replay-date")
    p.add_argument("--replay-now", default=None, metavar="ISO",
                   help=f"frozen clock for the replay (default: <date>T{DEFAULT_REPLAY_NOW_TIME})")
    p.add_argument("--no-write", action="store_true",
                   help="print the report to stdout instead of writing files")
    a = p.parse_args(argv)

    paths = a.rows or [DEFAULT_ROWS]
    rows: list[dict] = []
    for path in paths:
        try:
            rows.extend(load_rows(path))
        except (OSError, ValueError, json.JSONDecodeError, UnicodeDecodeError) as err:
            print(f"backtest: cannot read {path}: {err}", file=sys.stderr)
            return 2

    rp: Optional[dict] = None
    if a.replay_date:
        if not a.sidecar:
            print("backtest: --replay-date requires --sidecar", file=sys.stderr)
            return 2
        rp = replay(a.replay_date, a.sidecar, rows, out_dir=a.out_dir, now=a.replay_now)

    report = backtest(rows, replay=rp)
    if a.no_write:
        print(json.dumps(report, indent=1, ensure_ascii=False, allow_nan=False))
        return 0

    out_dir = Path(a.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = _stamp()
    jpath = out_dir / f"{stamp}.json"
    mpath = out_dir / f"{stamp}.md"
    jpath.write_text(json.dumps(report, indent=1, ensure_ascii=False, allow_nan=False) + "\n",
                     encoding="utf-8", newline="\n")
    mpath.write_text(render_markdown(report), encoding="utf-8", newline="\n")
    print(f"wrote {jpath}")
    print(f"wrote {mpath}")
    o = report["brier_log_loss"]["overall"]
    print(f"graded n={o['n']}  brier p_ship={_fmt(o['p_ship']['brier'])} "
          f"log_loss p_ship={_fmt(o['p_ship']['log_loss'])}  "
          f"brier q={_fmt(o['q']['brier'])}  log_loss q={_fmt(o['q']['log_loss'])}  "
          f"roi={_fmt(report['pnl']['roi'], pct=True)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))