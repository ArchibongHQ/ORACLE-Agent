"""[Phase 2.1 — Under audit artefact, plan FINAL_CLOSEOUT_PLAN_2026_10_24 §2.1]

Emit ``.tmp/under_audit_<date>.json``: one record per Under candidate carrying
fixture, family, line, model p, market fair q, stats-only p, mu stats, mu market
and blend weight.

WHY THIS FILE EXISTS
--------------------
The 2.1 counters (`under_leg_banned_by_family`, `pivotCandidates` /
`pivotAdmitted`) answered "how many Under legs are dropped, per family". They
cannot answer the 2.2 question, which is about the ones we PRICED: "is the model
probability for an Under systematically different from the stats-only
probability?" Today the board reports 4,048 Under candidates and nothing else, so
the five 2.2 hypotheses (market-anchored lambda, league-mu shrinkage, recency
weight, de-vig error, mis-flagging) have no per-leg evidence to falsify them
with. This module records that evidence.

WHAT IT IS NOT
--------------
INSTRUMENTATION, NOT BEHAVIOUR. `run.py` calls it with the flag OFF by default;
when the flag is ON the records are collected from the FINISHED candidate pool
after the slate is already on disk, and the list is never read back. Nothing here
can move a price, a pick, a slip or a slate.

THE ONE RULE THAT MATTERS
-------------------------
An input we do not have is recorded as ``None`` and named in the record's
``missing`` list. It is NEVER defaulted to 0.0. A zeroed ``p_stats_only`` would
make the 7pp flag fire on every single record (|p_model - 0| > 0.07 for any
priced leg) and the artefact would report a 100 % divergence that is entirely an
artefact of the writer. Same for ``mu_market``: on a `lambdaBase: "stats"`
fixture there is no market lambda at all, and printing 0.0 would look like a book
that prices a 0-goal game.

STATS-ONLY p TODAY: nothing in the engine prices one market twice, so no producer
stamps ``p_stats_only`` on a candidate yet and every record will name it missing.
That is the honest reading of the current state and it is 2.2's first task, not
something to fake here.

MU STATS / MU MARKET: `oracle_indep_model.estimate_lambdas` stamps ``lamStats``
(the stats ensemble) and ``lamMarket`` (the market fit) ONLY on the
``ORACLE_LAMBDA_BASE=market`` path; on the stats base the ensemble's lambdas ARE
the model's ``lh``/``la``, so the pair is not on the dict and both μ fields come
back missing. That is coherent rather than broken — H1 ("market-anchored lambda")
and H2 ("league-mu shrinkage") are precisely about the two bases, and the pair is
present exactly on the base where a market μ exists at all. Measured on the
2026-10-02 golden capture: 76/76 Under records carry ``blend_weight``,
``p_model``, ``q_fair``, ``line`` and ``family``, and name
``p_stats_only``/``mu_stats``/``mu_market`` missing under the default config —
which is what a 2.2 run must set ``ORACLE_LAMBDA_BASE=market`` for.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any, Iterable, Optional

from . import claims
from .directive_select import family_of_under

#: The nine fields of one record, in the order the plan names them (§2.1).
#: `RECORD_KEYS` is the contract: a record carries exactly these keys plus
#: :data:`MISSING_KEY`.
RECORD_KEYS = ("fixture", "family", "line", "p_model", "q_fair", "p_stats_only",
               "mu_stats", "mu_market", "blend_weight")

#: Where a record names the inputs it could not read (empty list when complete).
#: A separate key rather than a nested object so a consumer can filter records by
#: it without walking the payload.
MISSING_KEY = "missing"

#: The six Under families: `directive_select.family_of_under`'s vocabulary and
#: the census counter's keys, verbatim. All six are always present in the summary
#: at zero — a zero family is a fact, not an omission (the rule the 2.1 split
#: already follows).
FAMILIES = ("goals", "team_totals", "halves", "corners", "cards", "other")

#: The plan's flag: |p_model - p_stats_only| > 7pp.
FLAG_THRESHOLD = 0.07

#: Decimals the delta is rounded to before the comparison. Pure float hygiene:
#: ``0.77 - 0.70`` is ``0.07000000000000006`` in binary floating point, so an
#: unrounded ``> 0.07`` fires on the boundary case the plan says must not fire.
#: Nine decimal places is far finer than the 1pp resolution a probability has any
#: business claiming, and cannot reorder two deltas.
DELTA_DECIMALS = 9

#: Schema version of the artefact document.
VERSION = 1

#: The document's self-description, for a reader that finds the file alone.
AUDIT_NAME = "under_audit"


# ── the primitives ───────────────────────────────────────────────────────────
def family_of(market_type: Optional[str]) -> str:
    """``goals | team_totals | halves | corners | cards | other`` for one type.

    A RE-EXPORT, not a second implementation: the precedence rule lives in
    :func:`directive_select.family_of_under` (quantity first, scope second) and is
    imported rather than restated, so the census split (what was BANNED) and these
    records (what was PRICED) can never bucket the same leg differently — a
    divergence that would make 2.2 diagnose a family the counters never counted.
    ``None`` / ``""`` lands in ``other``, exactly as it does there.
    """
    return family_of_under(market_type)


def _num(v: Any) -> Optional[float]:
    """A finite float, or ``None`` — never ``0.0`` for an absent value.

    Same rules as ``candidates._num``: a bool is not a number, a non-finite float
    (NaN/inf) is not a probability, and an unparseable string is missing rather
    than zero.
    """
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _mu(pair: Any) -> Optional[float]:
    """μ = lh + la for a two-element lambda pair, else ``None``.

    The sum is the engine's OWN definition of μ: `oracle_indep_run.analyze_fixture`
    recomputes exactly ``lh + la`` once the directive lambdas replace the
    ensemble's, and `candidates.build_fixture` stamps those two numbers onto every
    candidate as ``lamStats`` (the stats ensemble) and ``lamMarket`` (the
    market-fitted pair — present only when `lambdaBase == "market"` and the fit
    succeeded). An absent or ragged pair is missing, not 0.0.
    """
    if not isinstance(pair, (list, tuple)) or len(pair) != 2:
        return None
    lh, la = _num(pair[0]), _num(pair[1])
    if lh is None or la is None:
        return None
    return lh + la


def line_of(cand: dict) -> Optional[float]:
    """The line an Under is struck at, or ``None``.

    Two sources, in order, both derived rather than guessed:

    1. a ``line`` the candidate already carries;
    2. the engine's ONE line-decoding table, :func:`claims.claim_for_directive`,
       which decodes the contract's compressed spellings: ``under25`` -> 2.5,
       ``team_home_under15`` -> 1.5, ``fh_over05`` -> 0.5, and the dot-separated
       count families ``corners_under_9_5`` -> 9.5.

    A type whose claim carries no line (``btts_no``, ``dc_12``) returns ``None``
    and the record names ``line`` missing. Re-implementing the digits-to-line
    arithmetic here would be a second spelling of the contract, which is exactly
    what `claims._goals_line` exists to prevent.
    """
    explicit = _num(cand.get("line"))
    if explicit is not None:
        return explicit
    claim, _why = claims.claim_for_directive(str(cand.get("market_type") or ""), None, None)
    return _num((claim or {}).get("line"))


def _fixture_of(cand: dict) -> Optional[str]:
    """The fixture key the pool uses (``fixture_id``), or ``None``.

    ``candidates.build_fixture`` stamps it from the event's ``eventId``, falling
    back to ``"home|away"``; an empty value is missing rather than an
    empty-string fixture.
    """
    fx = cand.get("fixture_id")
    if fx is None:
        return None
    text = str(fx).strip()
    return text or None


# ── one record, one document ─────────────────────────────────────────────────
def record(cand: dict, family: Optional[str] = None) -> dict:
    """One audit record for ONE Under candidate.

    ``family`` defaults to :func:`family_of` over the candidate's own market type;
    it is a parameter so a caller that has already bucketed the leg does not have
    its answer recomputed from a string.

    The return value carries exactly :data:`RECORD_KEYS` plus :data:`MISSING_KEY`,
    and a value that could not be read is ``None`` in the field AND present in
    ``missing`` — so "0.0" is never something a reader has to interpret, and an
    empty ``missing`` list means the record is complete.
    """
    fam = family if family is not None else family_of(cand.get("market_type"))
    values: dict[str, Any] = {
        "fixture": _fixture_of(cand),
        "family": fam or "other",
        "line": line_of(cand),
        # p_model is the MODEL's conditional probability for this selection
        # (`candidates.build_fixture` -> `p_cond`), q_fair the de-vigged market
        # price, blend_weight the model weight `anchor.model_weight` gave it.
        "p_model": _num(cand.get("p_model")),
        "q_fair": _num(cand.get("q_fair")),
        # Not produced by anything today — see the module docstring. Read with
        # `.get()` so the day 2.2 stamps it on the candidate, this picks it up
        # with no change here.
        "p_stats_only": _num(cand.get("p_stats_only")),
        "mu_stats": _mu(cand.get("lamStats")),
        "mu_market": _mu(cand.get("lamMarket")),
        "blend_weight": _num(cand.get("model_weight")),
    }
    out: dict[str, Any] = {k: values[k] for k in RECORD_KEYS}
    out[MISSING_KEY] = [k for k in RECORD_KEYS if values[k] is None]
    return out


def delta(rec: dict) -> Optional[float]:
    """``p_model - p_stats_only`` — the plan's Δ — or ``None`` when either is absent."""
    p_model, p_stats = _num(rec.get("p_model")), _num(rec.get("p_stats_only"))
    if p_model is None or p_stats is None:
        return None
    return p_model - p_stats


def flagged(rec: dict) -> bool:
    """True iff ``|Δ| > 7pp`` — the 2.2 flag.

    Strictly greater, so exactly 7pp is NOT flagged, and the comparison is made on
    the delta rounded to :data:`DELTA_DECIMALS` so that boundary case cannot fire
    on binary-float noise.
    """
    d = delta(rec)
    return d is not None and abs(round(d, DELTA_DECIMALS)) > FLAG_THRESHOLD


def summarize(records: Iterable[dict]) -> dict:
    """The document's ``summary`` block.

    * ``byFamily`` — all six families, at zero when a family priced nothing;
    * ``flaggedOver7pp`` — records whose |Δ| > 7pp;
    * ``unmeasurable`` — records with no Δ at all (a missing ``p_stats_only``).
      The honest denominator: ``flaggedOver7pp / (records - unmeasurable)`` is the
      rate, and it is undefined rather than 0 when that denominator is 0;
    * ``missingByField`` — how often each of the nine fields could not be read,
      which is how a reader learns that e.g. ``p_stats_only`` is absent
      engine-wide rather than absent on one fixture.
    """
    recs = list(records)
    by_family = {f: 0 for f in FAMILIES}
    missing_by_field = {k: 0 for k in RECORD_KEYS}
    flagged_n = 0
    unmeasurable = 0
    for r in recs:
        fam = r.get("family")
        by_family[fam if fam in by_family else "other"] += 1
        for k in (r.get(MISSING_KEY) or []):
            if k in missing_by_field:
                missing_by_field[k] += 1
        if flagged(r):
            flagged_n += 1
        if delta(r) is None:
            unmeasurable += 1
    return {"records": len(recs), "byFamily": by_family,
            "flaggedOver7pp": flagged_n, "unmeasurable": unmeasurable,
            "flagThreshold": FLAG_THRESHOLD, "missingByField": missing_by_field}


def records_for(cands: Iterable[dict]) -> list[dict]:
    """One record per Under in a candidate pool, in pool order.

    ``is_under`` is the flag `candidates.build_fixture` stamps on every Under leg
    and the same flag the run-level ``underLegs`` census counts, so this collector
    and that counter can only disagree if one of them is broken — which the test
    suite pins.

    Order is the pool's order, not re-sorted: two runs over the same sidecar must
    produce byte-identical artefacts (`run.py`'s determinism contract), and the
    pool is already ordered deterministically.
    """
    return [record(c) for c in cands if c.get("is_under")]


def document(records: Iterable[dict], date: str) -> dict:
    """The whole artefact: schema stamp, date, the record-key contract, the summary
    block and the records.

    No wall clock anywhere — ``date`` is the only time input, so the same pool
    always serialises to the same bytes.
    """
    recs = list(records)
    return {"audit": AUDIT_NAME, "version": VERSION, "date": str(date),
            "recordKeys": list(RECORD_KEYS), "summary": summarize(recs),
            "records": recs}


def build(cands: Iterable[dict], date: str) -> dict:
    """``document(records_for(cands), date)`` — the artefact for one candidate pool."""
    return document(records_for(cands), date)


def dumps(doc: dict) -> str:
    """Serialise one artefact document: ``ensure_ascii=False``, LF line endings, no
    NaN/inf, trailing newline — the shape `run.dumps` gives the slate."""
    return json.dumps(doc, ensure_ascii=False, indent=1, allow_nan=False) + "\n"


def path_for(date: str, out_dir: Optional[str | Path] = None) -> Path:
    """``<out_dir>/under_audit_<date>.json``.

    ``out_dir`` defaults to ``.tmp`` — the plan's path, and the directory a live run
    already writes ``slate_``/``method_``/``odds_open_`` into. A caller with its own
    artefact directory (the CLI run, a test) passes it explicitly, so nothing is
    ever written into the repo by accident.
    """
    base = Path(out_dir) if out_dir is not None else Path(".tmp")
    return base / f"{AUDIT_NAME}_{date}.json"


def write_audit(records: Iterable[dict], date: str,
                path: Optional[str | Path] = None) -> Path:
    """Write the artefact for ``records`` and return its path.

    Atomic — write a sibling temp file, then ``os.replace`` — exactly like the slate
    write: a reader (the 2.2 diagnostic, or a verifier) sees the previous file or
    the whole new one, never half of it. Parent directories are created, because
    ``.tmp`` need not exist on a clean checkout.

    Raises only what the filesystem raises; the caller decides whether a failed
    diagnostic artefact is fatal (in `run.py` it never is).
    """
    target = Path(path) if path is not None else path_for(date)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = dumps(document(records, date))
    tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    try:
        os.replace(tmp, target)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise
    return target
