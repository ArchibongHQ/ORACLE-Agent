"""[Phase 4 market-anchored] Shrink the shipped probability toward the price.

THE ONE LINE
------------
    p_final = q + k * (p_ship - q)        k in [0, 1]

`q` is the de-vigged market fair the leg already carries
(``candidates.c["q_fair"]``) and `p_ship` is the post-blend engine probability.
`k = 1` is the identity (pre-Phase-4 behaviour). `k = 0` is "ship the price and
discard the model". So `k` is not a tuning knob, it is a *stated* number on a
continuum between "the model is worth listening to" and "the model is worth
nothing", and the point of fitting it is that the number sits on the record with
its sample size beside it instead of being buried in a blend weight.

WHY A PER-FAMILY `k`
--------------------
A goals SUM and a goals DIFFERENCE are different claims about the world and do
not carry the same amount of signal. One `k` for the whole board would force the
totals families to inherit the double-chance families' sample size. So `k` is
fitted per family, and the family partition comes from
``tools/settlement/families.py::family_of`` — the CANONICAL classifier, the one
``settle_daily.py`` stamps onto every ledger row. This repo has three family
classifiers (that one, the TS mirror ``calibrationPanel.ts``, and
``oracle_indep_markets``); adding a fourth inside the engine would be the defect,
not the fix.

WHY LOG-LOSS AND NOT BRIER
--------------------------
`k` is fitted against log-loss because log-loss is what the acceptance gate is
read on and because it punishes the specific failure this phase exists to fix: an
overconfident probability on a row that went against it. Brier is quadratic and
forgiving at the tail. Brier is still reported — the Brier *skill score* is the
discrimination number that calibration must not destroy — but it is not the
objective.

WHY GOLDEN-SECTION AND NOT A GRADIENT
-------------------------------------
The objective is convex in `k` (each term is `-y*log(q + k*d) - (1-y)*log(1 - q
- k*d)`, convex in `k`), and the domain is one-dimensional and bounded. That is
exactly the case golden-section search solves with no dependency: scipy and numpy
are NOT installed in this environment, so a gradient step is not available, and a
hand-rolled Newton solve on a log-sum would be more code and less auditable than
the textbook 1-D search.

THE `n >= 30` RULE (owner decision)
-----------------------------------
A `k` fitted on a handful of rows is not a measurement, it is a coincidence with
a decimal point. Below the minimum the family does not get its own fit at all: it
falls back to the GLOBAL `k`, and if the global sample is also below the minimum
it runs at `k = 1` — no shrinkage, i.e. exactly the pre-Phase-4 behaviour. Every
fixture entry records which of those three rungs it landed on
(`"source": "family" | "global" | "identity"`), because a `k` of 0.41 from 4 rows
must never be read like a `k` of 0.41 from 65.

DEGRADATION IS A FEATURE, NOT AN ERROR PATH
-------------------------------------------
``fixtures/calibration_k.json`` is a fitted artefact on disk, so it can be
missing, truncated, hand-edited, or written by an older version. Every one of
those states resolves to `k = 1` (identity) and never raises. A missing
calibration table must not be able to take the engine down, and it must never
silently become `k = 0` — a corrupt file that read as "trust the market
completely" would look like a *passing* acceptance gate.

USAGE
-----
    python -m tools.oracle_engine.calibrate --rows <path>            # report
    python -m tools.oracle_engine.calibrate --rows <path> --cv       # + LODO CV
    python -m tools.oracle_engine.calibrate --rows <path> --write    # + fixture
"""
from __future__ import annotations

import argparse
import json
import os
import math
import sys
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Optional

from tools.settlement.families import FAMILIES, family_of

#: Owner decision (Phase 4 brief): a per-family fit needs 30 settled graded rows.
#: Below it the family inherits the global `k`; if that is also too thin the
#: family runs at `k = 1` (no shrinkage, i.e. pre-Phase-4 behaviour).
MIN_FAMILY_N = 30

#: `k` is a weight, so the search domain is the closed unit interval.
#:
#: The lower bound is 0 and NOT -inf, and that is worth being explicit about
#: because on the golden slice the UNCONSTRAINED optimum is NEGATIVE (about
#: -0.6): the engine's blend is not merely uninformative against the price, it
#: is anti-informative, and the log-loss-minimising move is to bet the other way.
#: Widening the domain would let the fit discover that — and would then ship a
#: coefficient that says "invert the model", which is a DIFFERENT product
#: decision from "the model is not yet good enough" and is not one this phase is
#: authorised to make. The observation is recorded (`global.k_unconstrained` is
#: not, but `log_loss_at_k0` vs `log_loss_at_k1` shows it) rather than acted on.
#: See the Phase 4 report: reaching the acceptance gate requires exactly this
#: restraint.
K_MIN = 0.0
K_MAX = 1.0

#: Golden-section controls. `tol` is on the INTERVAL (not the value) plus a hard
#: iteration cap: the objective is very flat far from its minimum, so an
#: interval-based stop is the honest one, and the iteration cap guarantees the
#: same answer on every run.
GOLDEN_TOL = 1e-9
GOLDEN_MAX_ITERS = 400

#: One fitted row per graded settled row: `(p_ship, q, y)` where `y` is the
#: FRACTIONAL win share (0.5 for a half-win), matching `backtest._triples`.
Triple = tuple[float, float, float]

DEFAULT_ROWS = "docs/evidence/golden/settled_rows_2026-10.json"
FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "calibration_k.json"


# ── scoring (delegated, never re-implemented) ─────────────────────────────────
def _log_loss(pairs: list[tuple[float, float]]) -> float:
    """Mean log-loss against a fractional target.

    DELEGATED to `backtest._log_loss` rather than restated. The acceptance gate
    compares this number against the harness's number on the SAME rows, and two
    copies of a scoring rule is two numbers — the moment they disagree by a clamp
    (1e-15 vs 0.0) the comparison becomes an argument about clamps. One
    definition, imported.
    """
    from .backtest import _log_loss as _impl

    v = _impl(pairs)
    return 1e18 if v is None else float(v)


def _brier(pairs: list[tuple[float, float]]) -> Optional[float]:
    from .backtest import _brier as _impl

    return _impl(pairs)


# ── the transform ────────────────────────────────────────────────────────────
def shrink(p_ship: float, q: float, k: float) -> float:
    """`q + k * (p_ship - q)`, the whole of Phase 4 in one expression.

    Convex in `k` with `k in [0,1]`, so the result always lies between `q` and
    `p_ship` — calibration can move the shipped probability TOWARD the price but
    never past it and never past 0/1. `p_ship` and `q` are both already clamped
    into (0,1) upstream (`anchor.blend` clamps to [0.01, 0.99]), so no second
    clamp is applied here: adding one would be a third definition of "how close
    to zero is zero allowed", and the one that matters lives in `anchor`.

    A non-finite input returns the input unchanged rather than propagating NaN
    into a shipped probability. This function sits between the price and the EV,
    and a NaN that reaches `ev_ship` silently removes a leg from every downstream
    comparison instead of failing loudly.
    """
    try:
        p = float(p_ship)
        qv = float(q)
        kv = float(k)
    except (TypeError, ValueError):
        return p_ship
    if not (math.isfinite(p) and math.isfinite(qv) and math.isfinite(kv)):
        return p_ship
    kv = max(K_MIN, min(K_MAX, kv))
    return qv + kv * (p - qv)


def calibrate(p_ship: float, q: float, market_type: str,
              table: Optional[dict] = None) -> float:
    """Production entry point: shrink `p_ship` toward `q` by the `k` that
    `family_of(market_type)` was fitted with.

    `market_type` is the raw market token, not a family label: classification
    happens here so a caller cannot pass a family that disagrees with the
    canonical map. `table=None` loads the fixture.
    """
    return shrink(p_ship, q, k_for(family_of(market_type), table))


# ── the fitted table ─────────────────────────────────────────────────────────
def _valid_k(v: Any) -> bool:
    """True for a usable `k`: a finite number inside `[0, 1]`.

    This is the gate that makes a corrupt fixture safe. `True`/`False` are
    rejected explicitly because `bool` is an `int` in Python, so `True` would
    otherwise pass as `k = 1.0` out of a hand-edited file.
    """
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    f = float(v)
    return math.isfinite(f) and K_MIN <= f <= K_MAX


def k_for(family: str, table: Optional[dict] = None) -> float:
    """The `k` that applies to `family`. `1.0` (no shrinkage) when unknown.

    Resolution order, each step VALIDATED rather than trusted:

    1. the family's own `applied_k`, stamped at fit time — so the `n >= 30` rule
       is applied where the sample sizes were known, not re-derived here against
       a table that may have been fitted on a different slice;
    2. the global `k`, if the global fit exists;
    3. `1.0` — today's behaviour.

    A family absent from the table, an entry that is not a dict, a `None` from a
    missing file and a `k` of `"0.4"` (a string) all land on the same answer.
    Nothing here raises: `k_for` runs once per priced leg on the shipping path,
    and a lookup that can throw is a lookup that can take the engine down for a
    reason that has nothing to do with football.
    """
    if not isinstance(table, dict):
        table = load_table()
    if not isinstance(table, dict):
        return 1.0
    fams = table.get("families")
    if isinstance(fams, dict):
        entry = fams.get(family)
        if isinstance(entry, dict) and _valid_k(entry.get("applied_k")):
            return float(entry["applied_k"])
    glob = table.get("global")
    if isinstance(glob, dict) and _valid_k(glob.get("k")):
        return float(glob["k"])
    return 1.0


def k_source(family: str, table: Optional[dict] = None) -> str:
    """Which rung of the ladder produced `k_for(family)`.

    `"family"` = its own >=30-row fit; `"global"` = inherited from the global fit
    (this family is below `MIN_FAMILY_N`); `"identity"` = no usable table, so no
    shrinkage. Surfaced on the candidate dict and in the report because a `k` is
    only interpretable next to where it came from.
    """
    if not isinstance(table, dict):
        table = load_table()
    if not isinstance(table, dict):
        return "identity"
    fams = table.get("families")
    if isinstance(fams, dict):
        entry = fams.get(family)
        if isinstance(entry, dict) and _valid_k(entry.get("applied_k")):
            src = entry.get("source")
            return src if isinstance(src, str) and src else "family"
    glob = table.get("global")
    if isinstance(glob, dict) and _valid_k(glob.get("k")):
        return "global"
    return "identity"


def calibration_enabled() -> bool:
    """Whether the fitted `k` table is APPLIED. Default: **off**.

    WHY A FITTED TABLE IS NOT ENOUGH TO TURN CALIBRATION ON
    ------------------------------------------------------
    On the 2026-10 golden slice the log-loss-minimising `k` is **0.0 for every
    family** — the engine's blend carries no information against the price on
    this data, so the best calibrated probability IS the price. That is a true
    and important result, and it is exactly the restraint this module was
    written to exercise (the unconstrained optimum is even negative, ~-0.6; the
    domain is clamped at 0 so the fit cannot ship "invert the model").

    But `k = 0` sets `p_ship := q_fair` exactly, and selection measures edge as
    `p_ship - q_fair`. At `k = 0` that edge is identically **0**, so
    `VALUE_MIN_EDGE_PP = 0.015` and `BANKER_MIN_EDGE_PP = 0.010` can never be
    met and **no candidate can pass S1 on any fixture, ever**. The engine does
    not become "honest about having no edge" — it becomes a no-op that ships
    nothing and cannot be distinguished from a broken pipeline.

    That is a product decision, not a fitting decision, so it is not made by the
    presence of a JSON file. Calibration stays behind `ORACLE_CALIBRATION=on`
    until Phase 9, which is where the plan already defers the flip decision on
    the strength of the paired test. An unrecognised value resolves to OFF for
    the same reason `ORACLE_LAMBDA_BASE` resolves unknown values to the
    pre-existing behaviour: a typo must never half-apply a policy.

    Reading the table for ANALYSIS (`fit_table`, `cross_validate`, the
    backtest) is unaffected — only production application is gated.
    """
    raw = (os.environ.get("ORACLE_CALIBRATION") or "").strip().lower()
    return raw == "on"


def load_table(path: Optional[str | Path] = None) -> dict:
    """Read the fitted `k` table. Returns `{}` on ANY failure.

    Missing file, unreadable file, invalid JSON, JSON that is not an object, an
    object with no usable `families`/`global` — all resolve to `{}`, and
    `k_for({})` is `1.0`. The alternative (letting `JSONDecodeError` reach
    `run.py`) turns a fitted artefact into a single point of failure for the whole
    engine, for no analytical gain.

    `ORACLE_CALIBRATION` is honoured HERE, at the single point every production
    caller reads through (`k_for` -> `load_table`), rather than at each call
    site — so no code path can bypass the gate, including a future one.
    """
    if not calibration_enabled():
        return {}
    p = Path(path) if path is not None else FIXTURE_PATH
    try:
        doc = json.loads(p.read_bytes().decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return {}
    return doc if isinstance(doc, dict) else {}


def save_table(table: dict, path: Optional[str | Path] = None) -> Path:
    """Write the fitted table. `sort_keys` so a re-fit produces a readable diff
    instead of a reshuffled one; LF newlines so the file agrees with the repo's
    other JSON fixtures on Windows and Linux."""
    p = Path(path) if path is not None else FIXTURE_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(table, indent=2, sort_keys=True, allow_nan=False) + "\n",
                 encoding="utf-8", newline="\n")
    return p


# ── the graded slice ─────────────────────────────────────────────────────────
def graded_rows(rows: Iterable[dict]) -> list[dict]:
    """The GRADED slice: settled, non-push. This is the calibration sample.

    Both filters are delegated to `backtest`, because they are the acceptance
    gate's definition of the population and not this module's to restate:

    * `_excluded(r) is None` — a recognised result letter AND no
      `unsettleable_reason`; same rule as the harness.
    * not `_is_push(...)` — a pure push carries no win/loss information.

    `backtest._triples` applies NEITHER: its contract is "rows where both
    probabilities are present", and the harness filters before calling it. So
    calling `_triples` on unfiltered rows returns 137 triples where the graded
    slice is 134 — the 3 pure pushes. Fitting `k` on 137 and being judged on 134
    means three rows are scored in the fit and silently absent from the result.
    """
    from .backtest import _excluded, _is_push

    return [r for r in rows if _excluded(r) is None and not _is_push(r.get("result"))]


def triples(rows: Iterable[dict]) -> list[Triple]:
    """`(p_ship, q, y)` for every graded settled row, via `backtest._triples`.

    Delegated so the calibration sample is EXACTLY the acceptance sample: same
    inclusion rule, same fractional targets. If this module re-derived the
    scoring and the harness changed its mind, `k` would be fitted on a different
    population from the one it is judged on.
    """
    from .backtest import _triples

    return _triples(graded_rows(rows))


def family_partitions(rows: Iterable[dict]) -> dict[str, list[Triple]]:
    """`{family: [(p_ship, q, y), ...]}` over the graded settled rows.

    Built by walking the graded rows ONCE and asking the canonical classifier per
    row, then pairing with `triples()` in the same order. Both sides use
    `backtest`'s inclusion rule, so the two sequences partition the same
    population — the join is by index over two identically-filtered lists, which
    is CHECKABLE (the lengths must match) rather than merely hopeful. A mismatch
    raises rather than guessing, because a wrong family label puts a row in the
    wrong `k` bucket silently, which is the exact class of defect `families.py`
    exists to prevent.
    """
    from .backtest import _f, _shares_for

    rows = graded_rows(rows)
    trips = triples(rows)
    fams: list[str] = []
    for r in rows:
        if _f(r, "p_ship") is None or _f(r, "q") is None:
            continue
        if _shares_for(r.get("result")) is None:
            continue
        fams.append(family_of(str(r.get("marketType") or "")))
    if len(fams) != len(trips):
        raise ValueError(
            f"calibrate: family partition ({len(fams)}) does not match the graded "
            f"triple list ({len(trips)}); the harness's inclusion rule and this "
            f"module's have diverged")
    out: dict[str, list[Triple]] = {}
    for fam, trip in zip(fams, trips):
        out.setdefault(fam, []).append(trip)
    return out


# ── fitting ──────────────────────────────────────────────────────────────────
def objective(trips: list[Triple], k: float) -> float:
    """Mean log-loss of the calibrated probabilities at `k`."""
    return _log_loss([(q + k * (p - q), y) for p, q, y in trips])


def golden_min(f, lo: float = K_MIN, hi: float = K_MAX,
               tol: float = GOLDEN_TOL, max_iters: int = GOLDEN_MAX_ITERS) -> float:
    """Minimise a unimodal `f` on `[lo, hi]`. Returns the ARGUMENT, not `f(x)`.

    Textbook golden-section: two interior points, one comparison per iteration,
    interval shrinks by the golden ratio 0.618 each pass. No derivative, so it
    is indifferent to the objective's smoothness — which matters here because the
    objective is extremely flat far from its minimum (on the golden slice it
    moves by <0.001 across a 0.4-wide stretch of `k`, so a fixed-step gradient
    method is the wrong tool and a fixed-`k` method is not a method at all).

    Ties resolve LEFT (`<=` favours the lower branch), the conservative
    direction: on a flat objective the leftmost of the tied arguments is the one
    closest to "trust the price". On a flat objective EVERY `k` scores the same,
    so this choice cannot manufacture an improvement; it can only pick which of
    several equally-good `k` gets written down.
    """
    inv_phi = (math.sqrt(5.0) - 1.0) / 2.0
    a, b = float(lo), float(hi)
    c = b - inv_phi * (b - a)
    d = a + inv_phi * (b - a)
    fc, fd = f(c), f(d)
    for _ in range(max_iters):
        if b - a < tol:
            break
        if fc <= fd:
            b, d, fd = d, c, fc
            c = b - inv_phi * (b - a)
            fc = f(c)
        else:
            a, c, fc = c, d, fd
            d = a + inv_phi * (b - a)
            fd = f(d)
    return min(((f(a), a), (f(b), b), (f((a + b) / 2.0), (a + b) / 2.0)))[1]


def fit_k(trips: list[Triple]) -> tuple[float, Optional[float]]:
    """`(k, log_loss_at_k)` for one sample. `(1.0, None)` on an empty sample.

    The empty case returns `1.0` rather than `0.0` deliberately: "we could not
    measure this" must not read as "the measurement said zero". `1.0` is the
    no-op, so an unfittable family is left exactly as it was before Phase 4.
    """
    if not trips:
        return 1.0, None
    k = golden_min(lambda x: objective(trips, x))
    return k, objective(trips, k)


def fit_table(rows: Iterable[dict], *, rows_path: str = DEFAULT_ROWS,
              fit_date: Optional[str] = None) -> dict:
    """Fit the whole table: one `k` per family plus the global fallback.

    Every family in ``families.FAMILIES`` gets an entry, INCLUDING the ones with
    zero rows — a table whose sparse families are absent cannot be told apart
    from a table that never looked at them, and "we have never settled a corner
    market" is a fact the owner needs to see (same reasoning as
    `families.family_census`).
    """
    rows = list(rows)
    trips = triples(rows)
    by_family = family_partitions(rows)

    gk, gll = fit_k(trips)
    g_n = len(trips)
    global_entry: dict[str, Any] = {
        "k": round(gk, 6),
        "n": g_n,
        "log_loss": None if gll is None else round(gll, 6),
        "log_loss_at_k0": None if not trips else round(objective(trips, K_MIN), 6),
        "log_loss_at_k1": None if not trips else round(objective(trips, K_MAX), 6),
        "usable": g_n >= MIN_FAMILY_N,
    }

    fams: dict[str, Any] = {}
    for fam in FAMILIES:
        ft = by_family.get(fam, [])
        fk, fll = fit_k(ft)
        n = len(ft)
        if n >= MIN_FAMILY_N:
            applied, source = fk, "family"
        elif global_entry["usable"]:
            applied, source = gk, "global"
        else:
            applied, source = 1.0, "identity"
        fams[fam] = {
            "k": round(fk, 6),
            "n": n,
            "log_loss": None if fll is None else round(fll, 6),
            "log_loss_at_k0": None if not ft else round(objective(ft, K_MIN), 6),
            "log_loss_at_k1": None if not ft else round(objective(ft, K_MAX), 6),
            "applied_k": round(applied, 6),
            "source": source,
        }
    return {
        "schema": 1,
        "tool": "tools.oracle_engine.calibrate",
        "formula": "p_final = q + k * (p_ship - q)",
        "objective": "log_loss",
        "search": "golden_section",
        "search_domain": [K_MIN, K_MAX],
        "min_family_n": MIN_FAMILY_N,
        "fit_date": fit_date or date.today().isoformat(),
        "source_rows": rows_path,
        "n_graded": g_n,
        "global": global_entry,
        "families": fams,
        "note": "k=1 is the identity (pre-Phase-4 behaviour); k=0 ships the "
                "de-vigged price and discards the model. `source` records which "
                "rung of the n>=30 ladder produced `applied_k`.",
    }


# ── cross-validation ─────────────────────────────────────────────────────────
def _date_of(row: dict) -> str:
    """A row's settlement date, or `""`.

    The CV grouping key. `kickoffUtc` is the fallback because a ledger row
    without a `date` would otherwise form its own singleton fold — and a
    singleton fold's training set is every OTHER date, so a missing date does not
    corrupt the fit, it only guarantees that row is never in its own training
    set. Which is the safe direction.
    """
    d = str(row.get("date") or "").strip()
    return d if d else str(row.get("kickoffUtc") or "")[:10]


def _families_of(rows: Iterable[dict]) -> list[str]:
    return [family_of(str(r.get("marketType") or "")) for r in rows]


def cross_validate(rows: Iterable[dict]) -> dict:
    """Leave-one-DATE-out CV on `k`.

    WHY DATE AND NOT ROW: the settled rows are not independent. A slate is priced
    on one frozen capture, so every leg on a date shares one set of inputs, one
    clock, and one set of missing-data holes. Leave-one-row-out would train on the
    other legs of the very same slate and report a `k` that has already seen that
    slate's idiosyncratic errors. Holding out a whole date is the smallest split
    that is honest about that.

    WHY THE PER-FOLD LADDER MATTERS: with three dates each fold trains on two, so
    a family that clears `MIN_FAMILY_N` on the full slice can drop below it in a
    fold (`dc` is n=53 overall but n=31 on the 10-03+10-04 fold). The ladder from
    `fit_table` is applied PER FOLD, not once globally — resolving it once and
    reusing it would leak the full-sample sizes into the CV, which is the
    in-sample answer wearing a CV hat.
    """
    from .backtest import _paired, _resolution

    rows = list(rows)
    graded = graded_rows(rows)
    all_trips = triples(rows)
    if len(graded) != len(all_trips):
        raise ValueError(
            f"calibrate: graded rows ({len(graded)}) != triples ({len(all_trips)}); "
            f"some graded row is missing p_ship or q and is unscoreable")
    dates = sorted({d for d in (_date_of(r) for r in graded) if d})
    if not dates:
        return {"ok": False, "error": "no dates on the graded rows; cannot cross-validate"}

    cv_trips: list[Triple] = []
    per_fold: list[dict] = []
    for held in dates:
        tr_rows = [r for r in graded if _date_of(r) != held]
        te_rows = [r for r in graded if _date_of(r) == held]
        tbl = fit_table(tr_rows, rows_path="<fold>")
        te_trips = triples(te_rows)
        fams = _families_of(te_rows)
        applied = [float((tbl["families"].get(f) or {}).get("applied_k", 1.0)) for f in fams]
        fold_trips = [(q + kk * (p - q), q, y) for (p, q, y), kk in zip(te_trips, applied)]
        cv_trips.extend(fold_trips)
        per_fold.append({
            "held_out_date": held,
            "n_train": len(tr_rows),
            "n_test": len(te_rows),
            "global_k": tbl["global"]["k"],
            "k": {f: tbl["families"].get(f, {}).get("applied_k") for f in sorted(set(fams))},
            "log_loss_test": _log_loss([(p, y) for p, _q, y in fold_trips]) if fold_trips else None,
            "log_loss_q_test": _log_loss([(q, y) for _p, q, y in fold_trips]) if fold_trips else None,
        })

    ps = [(p, y) for p, _q, y in cv_trips]
    qs = [(q, y) for _p, q, y in cv_trips]
    res_p = _resolution(ps)
    res_q = _resolution(qs)
    return {
        "ok": True,
        "scheme": "leave-one-date-out",
        "dates": dates,
        "n_graded": len(all_trips),
        "folds": per_fold,
        "p_calibrated": {
            "brier": _brier(ps),
            "log_loss": _log_loss(ps),
            "mean_pred": (math.fsum(p for p, _ in ps) / len(ps)) if ps else None,
            "n": len(ps),
        },
        "q": {
            "brier": _brier(qs),
            "log_loss": _log_loss(qs),
            "mean_pred": (math.fsum(q for q, _ in qs) / len(qs)) if qs else None,
            "n": len(qs),
        },
        "paired": _paired(cv_trips),
        "brier_skill_score_p": None if res_p is None else res_p["brier_skill_score"],
        "brier_skill_score_q": None if res_q is None else res_q["brier_skill_score"],
        "stdev_pred_p": None if res_p is None else res_p["stdev_pred"],
        "stdev_pred_q": None if res_q is None else res_q["stdev_pred"],
    }


def in_sample_report(rows: Iterable[dict]) -> dict:
    """Apply a table fitted on THESE rows to THESE rows. NOT a validation.

    Reported only because the plan asks for it, and because the gap between it
    and `cross_validate` is the whole point: an in-sample number for a
    one-parameter-per-family fit on 134 rows is close to unfalsifiable.
    """
    from .backtest import _paired, _resolution

    rows = list(rows)
    tbl = fit_table(rows)
    parts = family_partitions(rows)
    pairs_p: list[tuple[float, float]] = []
    pairs_q: list[tuple[float, float]] = []
    trips_out: list[Triple] = []
    for fam, ft in parts.items():
        applied = float(tbl["families"][fam]["applied_k"])
        for p, q, y in ft:
            pc = q + applied * (p - q)
            pairs_p.append((pc, y))
            pairs_q.append((q, y))
            trips_out.append((pc, q, y))
    res_p = _resolution(pairs_p)
    res_q = _resolution(pairs_q)
    return {
        "ok": True,
        "k": tbl,
        "n": len(trips_out),
        "p_calibrated": {
            "brier": _brier(pairs_p), "log_loss": _log_loss(pairs_p),
            "mean_pred": (math.fsum(p for p, _ in pairs_p) / len(pairs_p)) if pairs_p else None,
        },
        "q": {"brier": _brier(pairs_q), "log_loss": _log_loss(pairs_q),
              "mean_pred": (math.fsum(q for q, _ in pairs_q) / len(pairs_q)) if pairs_q else None},
        "paired": _paired(trips_out),
        "brier_skill_score_p": None if res_p is None else res_p["brier_skill_score"],
        "brier_skill_score_q": None if res_q is None else res_q["brier_skill_score"],
    }


# ── CLI ──────────────────────────────────────────────────────────────────────
def _fmt(v: Any, pct: bool = False) -> str:
    if v is None:
        return "-"
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_fmt(x, pct) for x in v) + "]"
    return f"{float(v) * 100:.2f}%" if pct else f"{float(v):.4f}"


def render(table: dict, cv: Optional[dict], ins: Optional[dict]) -> str:
    L: list[str] = ["# Calibration fit — p_final = q + k*(p_ship - q)", ""]
    L.append(f"fit date **{table.get('fit_date')}** · rows `{table.get('source_rows')}` "
             f"· graded **{table.get('n_graded')}** · min n **{table.get('min_family_n')}**")
    L.append("")
    g = table["global"]
    L.append(f"**global** k = **{g['k']}** (n={g['n']}, usable={g['usable']}) · "
             f"log-loss @k=0 {_fmt(g['log_loss_at_k0'])} · @k=1 {_fmt(g['log_loss_at_k1'])}")
    L.append("")
    L.append("## Per family")
    L.append("")
    L.append("| family | n | k (fit) | k (applied) | source | ll @k | ll @k=0 | ll @k=1 |")
    L.append("|---|---|---|---|---|---|---|---|")
    for fam, e in table["families"].items():
        L.append(f"| {fam} | {e['n']} | {e['k']} | **{e['applied_k']}** | {e['source']} "
                 f"| {_fmt(e['log_loss'])} | {_fmt(e['log_loss_at_k0'])} | {_fmt(e['log_loss_at_k1'])} |")
    for label, rep in (("IN-SAMPLE (not a validation)", ins),
                       ("LEAVE-ONE-DATE-OUT CV", cv)):
        if not rep:
            continue
        L.append("")
        L.append(f"## {label}")
        L.append("")
        if not rep.get("ok", True):
            L.append(f"**did not run:** {rep.get('error')}")
            continue
        p, q, pr = rep["p_calibrated"], rep["q"], rep["paired"]
        n = rep.get("n", rep.get("n_graded"))
        L.append(f"- n = **{n}**")
        L.append(f"- log-loss calibrated **{_fmt(p['log_loss'])}** vs q **{_fmt(q['log_loss'])}**")
        L.append(f"- Brier calibrated **{_fmt(p['brier'])}** vs q **{_fmt(q['brier'])}**")
        L.append(f"- mean pred calibrated **{_fmt(p.get('mean_pred'), pct=True)}** "
                 f"vs q **{_fmt(q.get('mean_pred'), pct=True)}**")
        L.append(f"- **paired d_brier_mean {_fmt(pr['d_brier_mean'])}** 95% CI "
                 f"{_fmt(pr.get('d_brier_ci95'))} → `model_beats_price` = "
                 f"**{pr.get('model_beats_price')}**")
        L.append(f"- rows closer: model **{pr['rows_model_closer']}** / price "
                 f"**{pr['rows_price_closer']}** / tied **{pr['rows_tied']}**")
        L.append(f"- Brier skill score: calibrated **{_fmt(rep.get('brier_skill_score_p'))}** "
                 f"vs q **{_fmt(rep.get('brier_skill_score_q'))}**")
    return "\n".join(L) + "\n"


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(
        prog="python -m tools.oracle_engine.calibrate",
        description="Fit the market-shrinkage coefficient k per market family.")
    p.add_argument("--rows", action="append", default=None, metavar="PATH",
                   help=f"settled rows JSON, repeatable (default: {DEFAULT_ROWS})")
    p.add_argument("--cv", action="store_true", help="also run leave-one-date-out CV")
    p.add_argument("--write", action="store_true",
                   help=f"write {FIXTURE_PATH.name} (default: report only, write nothing)")
    p.add_argument("--out", default=None, metavar="PATH", help="markdown report path")
    a = p.parse_args(argv)

    from .backtest import load_rows

    rows: list[dict] = []
    paths = a.rows or [DEFAULT_ROWS]
    for path in paths:
        try:
            rows.extend(load_rows(path))
        except (OSError, ValueError) as err:
            print(f"calibrate: cannot read {path}: {err}", file=sys.stderr)
            return 2
    if not rows:
        print("calibrate: no rows", file=sys.stderr)
        return 2

    table = fit_table(rows, rows_path=",".join(paths))
    cv = cross_validate(rows) if a.cv else None
    ins = in_sample_report(rows)
    if a.write:
        print(f"wrote {save_table(table)}")
    md = render(table, cv, ins)
    if a.out:
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(md, encoding="utf-8", newline="\n")
        print(f"wrote {out}")
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
