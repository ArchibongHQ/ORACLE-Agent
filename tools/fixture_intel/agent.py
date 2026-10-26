"""The cron agent: one intake per fixture, assembled from Tier A (free) and Tier B (paid).

The clock is kick-off relative (plan §5.2) because the evidence decays: predictions are
published on the morning of the match, team news appears hours later, and a lineup veto
that was true at 09:00 may be false at 14:00. This module therefore does not schedule
itself — the caller decides *when*, and the block records *what it saw* and *how old it is*.

Three rules, each of which exists because of a named failure mode:

* **A missing key or an unreachable site is never an error exit.** It is ``blocked[]``
  plus ``status: partial``. A data outage must look like a data outage, not like a broken
  cron job (``workflows/news_intel.md:84-88``).
* **Every cap that bites is recorded.** ``max_fixtures``, ``max_panel_calls_per_day`` and
  ``max_confirm_fetches_per_fixture`` all write a ``blocked[]`` entry, so the invoice is
  explainable from the artifact (plan §8: money is bounded by calls, not by a promise).
* **Nothing is merged that the contract rejects.** ``validate_intel`` runs before the
  merge; a violation is exit 3 and the sidecar is untouched.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Callable

DEFAULT_SIDECAR = ".tmp/fixtures/sportybet_today.json"
REPO = Path(__file__).resolve().parents[2]
PARAMS = REPO / "contract" / "method_params.json"
LOCK_STALE_SECONDS = 30 * 60


def _cfg() -> dict:
    """The contract's ``intel`` block with the plan's defaults filled in.

    Defaults live here as well as in the contract so the agent still runs (inert) if an
    older contract is checked out — and so a missing key can never crash a cron job.
    """
    base = {
        "enabled": False, "gate": "off", "rank": "off",
        "min_sources": 10, "min_prediction_sources": 6, "min_matrix_rows": 15,
        "require_ru_source": True, "support_min": 60, "switch_delta": 10,
        "weights": {"matrix": 0.4, "sources": 0.4, "green": 0.2},
        "row_weight": {"model": 1.0, "source": 0.7, "soft": 0.25},
        "max_fixtures": 60, "max_panel_calls_per_day": 120,
        "max_confirm_fetches_per_fixture": 3,
        "ttl_minutes": {"predictions": 360, "news": 120, "matrix": 10080},
        "retention_days": 30,
    }
    try:
        got = json.loads(PARAMS.read_text(encoding="utf-8")).get("intel") or {}
    except (OSError, ValueError):
        return base
    merged = dict(base)
    merged.update({k: v for k, v in got.items() if not k.startswith("_")})
    return merged


def _events(doc: Any) -> list[dict]:
    evs = doc.get("events") if isinstance(doc, dict) else doc
    return [e for e in evs if isinstance(e, dict)] if isinstance(evs, list) else []


def _coverage_line(status: str, n_src: int, n_attempt: int, n_ru: int, cov: int, total: int,
                   blocked: list[dict]) -> str:
    return (f"intel {status}: sources {n_src}/{n_attempt} (ru {n_ru}) · matrix {cov}/{total} rows"
            f" · blocked {len(blocked)}")


def _lock(path: Path) -> tuple[bool, str | None]:
    """Take ``<sidecar>.intel.lock``; return (held, reason). Stale locks are taken over."""
    try:
        if path.exists():
            age = time.time() - path.stat().st_mtime
            if age < LOCK_STALE_SECONDS:
                return False, "held"
            path.unlink(missing_ok=True)                    # stale: take it over
        path.write_text(str(os.getpid()), encoding="utf-8")
        return True, None
    except OSError as exc:                                   # noqa: BLE001
        return False, f"lock_error:{type(exc).__name__}"


def _unlock(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _audit(rec: dict, *, date: str, audit_dir: Path | None = None) -> None:
    """Append one JSONL row for one run (plan §5.4).

    WHY THE DEFAULT IS ``.tmp`` AND NOT ``docs/``: it used to be
    ``docs/evidence/fixture_intel/``, so every cron run appended to a *tracked* directory —
    the working tree went dirty on each slate and an operational log could be committed as
    if it were evidence. The audit is telemetry (wall ms, call counts, merge counters), not
    evidence, so it lives with the other machine output:
    ``.tmp/fixture_intel/{date}/audit.jsonl`` (plan §5.4; the location is settled in
    ``docs/evidence/fixture_intel/OWNER_DECISIONS_2026_10_26.md``).

    ``audit_dir`` still overrides the directory — and is now reachable from the CLI
    (``--audit-dir``), which is what makes that override true for a cron job and not only
    for a test.
    """
    d = Path(audit_dir) if audit_dir is not None else (REPO / ".tmp" / "fixture_intel" / date)
    try:
        d.mkdir(parents=True, exist_ok=True)
        with (d / "audit.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")
    except OSError:
        pass                                                  # an audit failure never fails a run


def _run_coverage_line(*, counts: dict[str, int], sources: int, attempted: int, ru: int,
                       blocked: int, thin: int, calls: int) -> str:
    """The run's single coverage line (plan §5.4), a pure function of the run's censuses.

    Shape:

        intel: complete 41 · partial 17 · unavailable 2 · sources 11/11 (ru 7) ·
        blocked 1 · thin 2 · calls 60

    Every status is printed **even at zero**: a line that omits ``unavailable 0`` makes
    "no fixture came back empty" indistinguishable from "that counter was never wired",
    which is the failure the engine's own ``coverage_line`` exists to prevent.

    ``sources returned/attempted`` is §6.2 verbatim — attempted is the registry times the
    fixtures actually sent to the panel, never the number that answered. ``calls`` stands in
    for the plan's trailing ``6.2 min``: calls are what the owner's ceiling caps and what an
    invoice can be checked against, while minutes are a property of the box.
    """
    return (f"intel: complete {counts.get('complete', 0)}"
            f" · partial {counts.get('partial', 0)}"
            f" · unavailable {counts.get('unavailable', 0)}"
            f" · sources {sources}/{attempted} (ru {ru})"
            f" · blocked {blocked} · thin {thin} · calls {calls}")


def _n_prediction(srcs: list[dict]) -> int:
    """How many of ``srcs`` are prediction-class (§6.2's "≥6 must be P1").

    A source with no ``kind`` counts as prediction, deliberately: the field was added after
    the first blocks were written, and a block that predates it must not be reclassified as
    evidence-free on the day this check appears.
    """
    return sum(1 for s in srcs if str(s.get("kind") or "prediction") == "prediction")


def _market_ids(ev: dict) -> list[str]:
    """The priced market ids worth aligning — the intersection with ``allowed_markets``.

    Aligning a market the engine can never book would spend panel weight on a number no
    board reads, so the target list is the priced set, not the registry.
    """
    try:
        am = json.loads(PARAMS.read_text(encoding="utf-8")).get("allowed_markets") or {}
    except (OSError, ValueError):
        am = {}
    ids = set(am.get("ids") or ())
    prefixes = tuple(p for p in (am.get("prefixes") or ()) if p) + \
        tuple(p for p in (am.get("corner_prefixes") or ()) if p)
    priced = set()
    for m in ((ev.get("odds") or {}).get("allMarkets") or []):
        mid = str(m.get("id") or "")
        if mid in ids or (prefixes and mid.startswith(prefixes)):
            priced.add(mid)
    return sorted(priced)


def run_date(date: str, *, sidecar: str | Path | None = None, limit: int | None = None,
             dry_run: bool = False, no_llm: bool = False, fixture: str | None = None,
             now: str | None = None, call_fn: Callable[[str], str | None] | None = None,
             fetch_fn: Callable[[str], dict] | None = None,
             audit_dir: Path | None = None) -> dict:
    """Build (and unless ``dry_run``) merge the ``intel`` blocks for one date.

    Exit codes mirror ``run.run``: ``0`` success (including a *partial* panel), ``2``
    unreadable input/sidecar, ``3`` contract violation. A missing API key is NOT an error.
    """
    cfg = _cfg()
    path = Path(sidecar) if sidecar else (REPO / DEFAULT_SIDECAR)
    out: dict[str, Any] = {"date": date, "blocks": 0, "status": {}, "blocked": [], "calls": 0,
                           "merged": False, "coverageLine": "", "exitCode": 0, "lock": None,
                           "thin": [], "archive": {}}
    if not path.is_file():
        out.update(exitCode=2, coverageLine=f"intel unavailable: sidecar not found ({path.name})")
        return out
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        out.update(exitCode=2, coverageLine="intel unavailable: sidecar unreadable")
        return out
    events = _events(doc)
    if fixture:
        events = [e for e in events if str(e.get("eventId")) == fixture]
    if not events:
        out.update(exitCode=2, coverageLine="intel unavailable: no matching fixtures")
        return out

    lock_path = path.with_name(path.name + ".intel.lock")
    held, why = _lock(lock_path)
    if not held:
        out.update(lock=why, coverageLine=f"intel skipped: lock {why}")
        return out
    try:
        return _run_locked(out, cfg, path, events, date=date, limit=limit, dry_run=dry_run,
                           no_llm=no_llm, now=now, call_fn=call_fn, audit_dir=audit_dir)
    finally:
        _unlock(lock_path)


def _run_locked(out: dict, cfg: dict, path: Path, events: list[dict], *, date: str,
                limit: int | None, dry_run: bool, no_llm: bool, now: str | None,
                call_fn: Callable[[str], str | None] | None,
                audit_dir: Path | None) -> dict:
    """The body of a run that already holds the lock."""
    # §5.4 asks the audit row for wall ms. `time.monotonic()` and not `time.time()`: this is
    # CLI/cron code (nothing here is a pure function), and a clock step would be able to
    # print a negative or absurd `wallMs` — the one number that tells an operator whether
    # the panel got slower. Measured from the top of the *locked* body, so it excludes lock
    # wait and sidecar parsing: what the caps govern is the panel work.
    started = time.monotonic()
    from . import history as HI
    from . import matrix as MX
    from . import merge as MG
    from . import sources as SR
    from tools.oracle_engine import intel_alignment as IA
    from tools.oracle_engine import intel_contract as IC

    matrices = {str(e.get("eventId")): MX.build_matrix(e, now=now) for e in events}
    tier_b = [e for e in events
              if matrices[str(e.get("eventId"))]["coverageN"] >= int(cfg["min_matrix_rows"])]
    cap = int(cfg["max_fixtures"])
    if len(tier_b) > cap:
        out["blocked"].append({"source": "tier_b", "reason": f"capped_at_{cap}"})
        tier_b = tier_b[:cap]
    if limit is not None:
        tier_b = tier_b[: max(0, int(limit))]

    sources_by_ev: dict[str, list[dict]] = {}
    calls = 0
    budget = int(cfg["max_panel_calls_per_day"])
    if no_llm:
        out["blocked"].append({"source": "panel", "reason": "no_llm"})
    else:
        from . import search_llm as SL                      # lazy: the only network import
        for ev in tier_b:
            if calls >= budget:
                out["blocked"].append({"source": "panel", "reason": "budget_exhausted"})
                break
            got = SL.panel_claims(ev, call_fn=call_fn,
                                  # The cap must be the COMPLETENESS floor, not the P1 floor:
                                  # capping at min_prediction_sources (6) made `complete`
                                  # (>= min_sources 10) unreachable by construction.
                                  limit_sources=int(cfg["min_sources"]))
            calls += int(got.get("calls") or 0)
            sources_by_ev[str(ev.get("eventId"))] = list(got.get("sources") or [])
            out["blocked"].extend(got.get("blocked") or [])
    out["calls"] = calls

    blocks: dict[str, dict] = {}
    counts: dict[str, int] = {}
    thin: list[str] = []          # §5.5 "intel thin": rows exist, but too few to veto on
    for ev in events:
        fid = str(ev.get("eventId"))
        mx = matrices[fid]
        srcs = sources_by_ev.get(fid, [])
        # §5.5: "matrix has <15 rows ⇒ reported `intel thin`". Read as
        # `0 < coverageN < min_matrix_rows`: a fixture with ZERO rows is not thin, it is
        # `unavailable` — a *stated* absence — and calling it thin would count the same
        # fact twice as two severities. That is also the distinction the status enum below
        # already enforces.
        if 0 < int(mx["coverageN"]) < int(cfg["min_matrix_rows"]):
            thin.append(fid)
        alignment = IA.build_alignment(mx, srcs, _market_ids(ev),
                                       weights=(cfg["weights"]["matrix"],
                                                cfg["weights"]["sources"],
                                                cfg["weights"]["green"]),
                                       row_weight=cfg["row_weight"],
                                       support_min=float(cfg["support_min"]))
        n_ru = sum(1 for s in srcs if str(s.get("lang") or "").lower() == "ru")
        n_pred = _n_prediction(srcs)
        # §6.2: "≥6 must be P1 (predictions with a stated pick), or the panel is partial".
        #
        # NON-BINDING TODAY, and stated so rather than discovered: `search_llm.parse_panel`
        # stamps every claim `kind="prediction"` unconditionally, so `n_pred == len(srcs)`
        # and the `min_sources` floor (10) is always reached first. Wired anyway, because
        # the day a stats-class claim enters the panel — one that builds matrix rows and may
        # never vote (§6.1) — the completeness test already counts it as what it is instead
        # of silently passing at ten stats pages and no pick.
        #
        # NOTE: `kind` is not `tier`. A `stats` entry is `kind="stats"` at P2/P3, and the
        # registry's real P1 count is 8 of 25. If the owner wants the P1 *tier* rule rather
        # than the prediction *class* rule, this has to read `sources.by_id(...).tier`.
        complete = (mx["coverageN"] >= int(cfg["min_matrix_rows"])
                    and len(srcs) >= int(cfg["min_sources"])
                    and n_pred >= int(cfg["min_prediction_sources"])
                    and (n_ru > 0 or not cfg.get("require_ru_source")))
        status = "complete" if complete else ("partial" if (mx["coverageN"] or srcs)
                                              else "unavailable")
        counts[status] = counts.get(status, 0) + 1
        blocked_fx = [b for b in out["blocked"] if b.get("fixture") == fid]
        blocks[fid] = {
            "version": 1,
            "status": status,
            "generatedAtUtc": now,
            "ttlMinutes": int(cfg["ttl_minutes"]["predictions"]),
            "matrix": mx,
            "sources": srcs,
            "alignment": alignment,
            "blocked": blocked_fx,
            "coverageLine": _coverage_line(status, len(srcs), len(SR.panel()), n_ru,
                                           mx["coverageN"],
                                           mx["coverageN"] + len(mx["missing"]), blocked_fx),
            # NO ``enabled`` key. The block is CACHED DATA; ``intel.enabled`` is a
            # RUNTIME switch and lives in `contract/method_params.json`. Stamping the
            # switch into the cache coupled the two: every block written while the flag
            # was off declared itself dead to `parse_intel`, and because the merge used
            # to be fill-only those dead blocks were then un-replaceable — flipping the
            # flag and re-running would have reported "merged, exit 0" while the engine
            # still read nothing. `parse_intel` still honours an ``enabled: false`` that
            # someone writes by hand, as a kill-switch for one block.
        }
        errs, _warns = IC.validate_intel(blocks[fid])
        if errs:
            out.update(exitCode=3, coverageLine=f"intel contract violation: {errs[0]}",
                       status=counts)
            return out

    # Sources are aggregated over the fixtures the panel was actually CALLED for
    # (`sources_by_ev` keys), not over every block: §6.2 defines coverage as
    # `returned / attempted`, and a fixture that never reached tier B was never attempted.
    # Counting it in the denominator would make the panel look emptier the *thinner* the
    # slate is — a number that punishes the fixtures the matrix already disqualified.
    panel_n = len(SR.panel())
    sources_returned = sum(len(v) for v in sources_by_ev.values())
    sources_attempted = len(sources_by_ev) * panel_n
    ru_returned = sum(1 for blk in blocks.values() for s in blk["sources"]
                      if str(s.get("lang") or "").lower() == "ru")

    out["blocks"] = len(blocks)
    out["status"] = counts
    out["thin"] = thin
    out["coverageLine"] = _run_coverage_line(
        counts=counts, sources=sources_returned, attempted=sources_attempted, ru=ru_returned,
        blocked=len(out["blocked"]), thin=len(thin), calls=calls)
    if not dry_run:
        out["merge"] = MG.merge_intel(path, blocks)
        out["merged"] = bool(out["merge"].get("ok"))
        # [intel D-5] The archive is written whether or not the merge landed: `blocks` is
        # THIS run's measured data, and the night the sidecar could not be written is
        # exactly the night whose evidence would otherwise be lost — which is the failure
        # D-5 exists for. Skipped on `dry_run`, because a dry run must write nothing.
        # `today=date` anchors retention on the SLATE, not the machine clock, so re-running
        # an old slate prunes the same set every time instead of deleting live history
        # because somebody backfilled January.
        out["archive"] = HI.archive_blocks(
            date, blocks, retention_days=int(cfg["retention_days"]), today=date)
        # The audit trail is one directory per slate too, so the same window bounds it.
        # Without this the key bounds the archive and leaves the other half of
        # `.tmp/fixture_intel/` to grow forever.
        HI.prune_audit(retention_days=int(cfg["retention_days"]), today=date)
    # Which markets each pick carried and the support beside them is what a later
    # calibration needs; the ids alone are not scored picks (see `history.scored_picks`).
    _audit({"date": date, "ts": now, "blocks": len(blocks), "status": counts,
            "calls": calls, "blocked": out["blocked"], "merged": out["merged"],
            "wallMs": int(round((time.monotonic() - started) * 1000)),
            "thin": thin,
            "sources": sources_returned, "sourcesAttempted": sources_attempted,
            "ru": ru_returned,
            "archive": out.get("archive") or {},
            # The merge numbers ride the audit row because a merge that changed NOTHING
            # is the failure mode worth seeing: it still returns ok=True, and without
            # these counters a latched sidecar looks exactly like a healthy write.
            "mergeFilled": (out.get("merge") or {}).get("filled", 0),
            "mergeReplaced": (out.get("merge") or {}).get("replaced", 0),
            "mergeSkipped": (out.get("merge") or {}).get("skipped", 0)},
           date=date, audit_dir=audit_dir)
    return out


