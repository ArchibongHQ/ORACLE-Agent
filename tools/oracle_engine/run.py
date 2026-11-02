"""[2026-10-04 P8] The one-engine orchestrator: sidecar + inputs file -> slate.

    python -m tools.oracle_engine run --date D [--inputs F] --sidecar S --now ISO \\
        --out DIR [--analyst on|off|replay] [--workers N] [--profile normative|reference]
        [--under-audit on|off]

[2026-10-09 W2] In directive mode (the default) the board is chosen by the
ORACLE method (``directive_select.run_method``, docs/method/ORACLE_METHOD.md):
the slate carries ``engineMeta.method`` (METHOD_VERSION, NOW, profile,
calibration, de-bias offsets, census, slip memberships) and the full §12
per-fixture records are written to ``DIR/method_{D}.json``. ``--profile
reference`` is the §13.1 reproduction profile. ``--inputs`` is optional (an
offline run uses defaults).

**Plain English:** this is the glue that runs the whole Python engine end to
end. It prices every fixture (legacy pricer), turns each priced market into a
candidate (``candidates.py``), lets ``selection.py`` pick at most 39 (never
padded), writes the report blocks (``report.py``), lets the Opus analyst only
KEEP / DOWNGRADE / VETO (``analyst.py``), pulls any row the pre-ship audit
rejects (``audit.py``), checks the result against the shared contract and
writes ``DIR/slate_{D}.json``.

EXIT CODES: 0 written (last stdout line ``wrote <path>``); 2 bad arguments /
unreadable sidecar or inputs / unknown contractVersion; 3 the slate violates
``contract/slate.schema.json`` (nothing written, violations on stderr);
4 unexpected crash (traceback on stderr).

DETERMINISM: no wall-clock read anywhere (``generatedAt`` = ``--now``); every
ordering is explicit; JSON is written ``ensure_ascii=False`` with LF endings.
Same inputs -> byte-identical slate (asserted by ``test_run.py``).

OWNER RULES ENFORCED HERE (beyond the modules): ``calibrationFactor`` is
stamped, never multiplied into a stake; ``webGateBlocked`` drops the
platform / consensus inputs (no Python module consumes them yet either) and is
stamped; ``bannedEventIds`` drop the fixture before selection.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import gzip
import hashlib
import json
import math
import os
import re
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from . import analyst as analyst_mod
from . import audit as audit_mod
from . import calibrate as calibrate_mod
from . import candidates as cand_mod
from . import contract
from . import directive_audit, directive_select
from . import gates_policy
from . import market_scorer
from . import oracle_indep_run as legacy
from . import report
from . import selection
from . import under_audit as under_audit_mod
from .directive import selection_mode
from .shadow_fields import shadow_fields

ROOT = Path(__file__).resolve().parents[2]
CEILING = 39
MAX_PER_LEAGUE_FAMILY = 6
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
#: S2/S4 drop reasons that belong in boardPolicyCensus (rule-block drops are
#: counted in engineMeta.census instead: listing ~30k of them would bloat the slate).
_BOARD_POLICY_REASONS = ("expression_substituted", "fixture_cap", "slate_full", "league_family_cap")


class EngineExit(Exception):
    """A deliberate non-zero exit with a stated cause."""

    def __init__(self, code: int, msg: str):
        super().__init__(msg)
        self.code = code


# ── inputs ────────────────────────────────────────────────────────────────────
def _parse_now(raw: str) -> datetime:
    try:
        dt = datetime.fromisoformat(str(raw).strip().replace("Z", "+00:00"))
    except (TypeError, ValueError) as err:
        raise EngineExit(2, f"--now is not an ISO-8601 timestamp: {raw!r}") from err
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def load_inputs(path: Optional[str | Path]) -> tuple[dict, str, list[str]]:
    """(inputs dict, inputsHash, warnings). Absent path / missing file -> defaults
    + a warning. Unreadable JSON or an unknown contractVersion -> exit 2."""
    if path is None or not Path(path).is_file():
        return {}, "none", [f"inputs file {'not given' if path is None else 'missing: ' + Path(path).name}"
                             " - ran with defaults (no news, no bans, ledger n=0)"]
    data = Path(path).read_bytes()
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as err:
        raise EngineExit(2, f"inputs file is not valid JSON: {err}") from err
    if not isinstance(doc, dict):
        raise EngineExit(2, "inputs file is not a JSON object")
    want = contract.contract_version()
    if str(doc.get("contractVersion")) != want:
        raise EngineExit(2, f"inputs contractVersion {doc.get('contractVersion')!r} unknown (engine speaks {want})")
    return doc, hashlib.sha256(data).hexdigest()[:16], []


def load_sidecar(path: str | Path) -> list[dict]:
    p = Path(path)
    try:
        events, _meta = legacy.load_events(None, p)
    except (OSError, ValueError, EOFError, gzip.BadGzipFile, json.JSONDecodeError, AttributeError) as err:
        raise EngineExit(2, f"sidecar unreadable: {p}: {type(err).__name__}: {err}") from err
    if not isinstance(events, list):
        raise EngineExit(2, f"sidecar has no events list: {p}")
    return [e for e in events if isinstance(e, dict)]


# ── per-fixture stage (pure; parallelisable) ─────────────────────────────────
def _fid(ev: dict) -> str:
    return str(ev.get("eventId") if ev.get("eventId") is not None else f"{ev.get('home')}|{ev.get('away')}")


def _base_fx(ev: dict, status: str) -> dict:
    return {"eventId": _fid(ev), "home": ev.get("home"), "away": ev.get("away"), "league": ev.get("league"),
            "kickoffUtc": ev.get("kickoff_utc"), "status": status, "eligible": False}


def analyze_one(ev: dict, now_iso: str, news_by_team: Optional[dict],
                league_baselines: Optional[dict] = None) -> dict:
    """Price + convert ONE fixture. Never raises: an engine error on one fixture
    becomes an ``ENGINE_ERROR`` fixture row (counted, reported), not a crash.

    ``league_baselines`` is ``inputs.lakeBaselines``, forwarded verbatim to
    ``analyze_fixture``. [2026-10-07 WS2 review fix 1] It was previously dropped
    on the floor here: ``analyze_fixture`` has read a ``league_baselines``
    keyword since §2a, but this call site never passed it, so in a directive run
    ``directive_model`` saw no baselines on ANY fixture and every league fell
    through to the global prior -- ``muSource`` was unconditionally ``"global"``
    and §4.1's per-league rate was dead in production while unit-tested. Defaults
    to None so the pre-existing three-argument call sites are unchanged, and in
    legacy mode it is never read at all (pinned by test).
    """
    now = _parse_now(now_iso)
    try:
        a = legacy.analyze_fixture(ev, now, keep_vetoed=True, league_baselines=league_baselines)
        if a is None:
            return {"fixture": _base_fx(ev, "BAD_KICKOFF"), "candidates": [], "census": None, "error": None}
        if a.get("status") != "ANALYZED":
            return {"fixture": _base_fx(ev, str(a.get("status"))), "candidates": [], "census": None, "error": None}
        out = cand_mod.build_fixture(ev, a, now=now, news_by_team=news_by_team)
        out["fixture"].update(shadow_fields(ev))
        out["error"] = None
        return out
    except Exception as err:  # noqa: BLE001 - one fixture must never sink the board
        return {"fixture": _base_fx(ev, "ENGINE_ERROR"), "candidates": [], "census": None,
                "error": f"{type(err).__name__}: {err}"}


_SUSP_CACHE: Optional[dict] = None


def _cache_suspensions() -> None:
    """``_gate_notes`` re-tries a failing ``import oracle_settlement`` for EVERY
    priced leg (~35% of runtime). The ledger cannot change within a run, so it is
    read once and served from memory. Behaviour-identical."""
    global _SUSP_CACHE
    if _SUSP_CACHE is None:
        orig = legacy._suspension_counts
        _SUSP_CACHE = dict(orig())
        legacy._suspension_counts = lambda: dict(_SUSP_CACHE)  # type: ignore[assignment]


def _worker_init() -> None:
    _cache_suspensions()


def _analyze_star(args: tuple) -> dict:
    return analyze_one(*args)


_MEMO: dict[str, Any] = {}


def analyze_all(events: list[dict], now_iso: str, news_by_team: Optional[dict], workers: int,
                memo_key: Optional[str] = None, league_baselines: Optional[dict] = None) -> list[dict]:
    """Results in sidecar order. The per-fixture stage is pure for a given
    ``ORACLE_LAMBDA_BASE``, so the last result set is memoised in-process by
    (sidecar sha, now, news, lambda base) - a CLI run is one process, so this
    only speeds repeated in-process runs (tests).

    [2026-10-05 Phase 2] The lambda base joined the memo key because the memo's
    own premise -- "the per-fixture stage is pure" -- stopped being true once
    ``ORACLE_LAMBDA_BASE`` became an env input. Without it, two in-process runs
    over the SAME sidecar with different flag values returned byte-identical
    results, the second silently served from the first's cache. A CLI run sets
    one flag per process so it never hit this; anything that replays both ways
    in one process (an A/B harness, a test) would have concluded the flag does
    nothing.

    [2026-10-07 WS2 review fix 1] ``league_baselines`` joins the signature for
    the same reason it is already in ``memo_key`` (``lake:`` segment, set by
    the caller): it is now a real input to the per-fixture stage, so it must
    reach every job AND the memo must already separate two runs that differ
    only by it. It does -- ``run()`` builds the key from ``lake_sha``.
    """
    if memo_key is not None and _MEMO.get("key") == memo_key:
        return _MEMO["value"]
    _cache_suspensions()
    jobs = [(ev, now_iso, news_by_team, league_baselines) for ev in events]
    if workers > 1 and len(jobs) > 1:
        with cf.ProcessPoolExecutor(max_workers=workers, initializer=_worker_init) as ex:
            out = list(ex.map(_analyze_star, jobs, chunksize=4))
    else:
        out = [analyze_one(*j) for j in jobs]
    if memo_key is not None:
        _MEMO.clear()
        _MEMO.update(key=memo_key, value=out)
    return out


# ── board assembly helpers ────────────────────────────────────────────────────
def _enrich(slate_rows: list[dict], contract_rows: list[dict], ledger_n: int) -> list[dict]:
    """Carry the decision evidence the slate row adapter drops (C'/X' blocks,
    gates passed, model/blend p, marginSource, pivotedFrom) onto each slate row.
    Rows are schema-OPEN below the top level, so these are legal extra fields."""
    out = []
    for r, c in zip(slate_rows, contract_rows):
        t = c.get("tally") or {}
        m = c.get("method")
        if m and not t.get("blocks"):
            # [2026-10-10 W3] Directive-mode rows carry the method's per-source votes (Season,
            # Recent5, xG(real), H2H, Table, Context) instead of an F1-F10 tally; stamp them so the
            # TS harness V-1 re-count (C'/X' = +1/-1 votes) agrees with cPrime/xPrime.
            t = {"claim": None, "c": len(m["green"]), "x": len(m["opposing"]),
                 "blocks": [{"block": k, "vote": 1 if k in m["green"] else -1 if k in m["opposing"] else 0,
                             "observed": None} for k in m["applicable"]]}
        r = {**r,
             "pickId": f"{r.get('eventId')}|{r.get('marketType')}",
             "tier": c.get("tier"),
             "marginSource": c.get("margin_source") or "de-vig",
             "pModel": c.get("p_model"),
             "pBlend": c.get("p_blend"),
             "modelWeight": c.get("model_weight"),
             "corroborationCount": int(c.get("c") or 0),
             "ledgerN": int(ledger_n),
             "tally": {"claim": t.get("claim"), "c": t.get("c", 0), "x": t.get("x", 0),
                       "blocks": [{"block": b.get("block"), "vote": b.get("vote"), "observed": b.get("observed")}
                                  for b in t.get("blocks") or []]},
             "gatesPassed": list(cand_mod.GATES_CHECKED)}
        if c.get("is_pivot"):
            r["pivotedFrom"] = c.get("pivoted_from")
        out.append(r)
    return out


MAX_RESERVES = 10


def _tri_state(name: str, default: str = "shadow") -> str:
    """[2026-10-14 G-live] House tri-state env law, mirroring the TS hosts and the
    ORACLE_DIVERGENCE wiring below: missing/unrecognised -> default (shadow)."""
    v = (os.environ.get(name) or "").strip().lower()
    return v if v in ("on", "shadow", "off") else default


def _allowed_contract_types() -> frozenset:
    """§23 (2026-10-15.1, §7.7) contract types the legacy-analysis outputs may
    carry into the report: the CONTRACT_TYPE values of the allowed ids, their
    Goal Bounds twins and the corner types."""
    from .directive import METHOD_PARAMS as _MP
    from .directive_select import CONTRACT_TYPE, _corner_contract_type
    am = _MP.get("allowed_markets") or {}
    out = {CONTRACT_TYPE[m] for m in am.get("ids", ()) if m in CONTRACT_TYPE}
    out |= {"gb_match_2_5", "gb_match_3_5", "gb_home_1_3", "gb_away_1_3",
            "gb_home_2_3", "gb_away_2_3"}
    slip = (_MP.get("corners") or {}).get("slip") or {}
    for _line in list(slip.get("total_lines") or []):
        _ct = _corner_contract_type(f"cor_t_o{str(_line).replace('.', '')}")
        if _ct:
            out.add(_ct)
    for _pre in ("cor_h_o", "cor_a_o"):
        for _line in list(slip.get("team_lines") or []):
            _ct = _corner_contract_type(f"{_pre}{str(_line).replace('.', '')}")
            if _ct:
                out.add(_ct)
    return frozenset(out)


def _reserves(pool: list[dict], board_fids: set[str], fixtures_by_id: dict, ledger_n: int,
              limit: int = MAX_RESERVES) -> list[dict]:
    """[2026-10-04 F] ``reserves`` = the next-best rows that did NOT ship (was
    always ``[]``). One per fixture, never a fixture already on the board, never
    an Under. Value/Banker S1-passers first (board order: ``selection._sort_key``),
    then Supported-eligible overflow (``_supported_key``); <= ``limit`` rows.
    A reserve is a ranked alternative, not a bet: ``stakePct`` is 0."""
    from .evidence import supported_tier_eligible
    best: dict[str, tuple[tuple, dict]] = {}
    for c in pool:
        fid = str(c.get("fixture_id"))
        if fid in board_fids or c.get("is_under"):
            continue
        cc, xx = int(c.get("c") or 0), int(c.get("x") or 0)
        v = selection.evaluate(c)
        if v["track"] is not None:
            row = selection._contract_row(c, track=v["track"], tier=v["track"], ev_used=v["ev"],
                                          rank_key=selection.rank_key(v["ev"], cc, xx),
                                          margin_unknown=selection._num(c.get("margin")) is None)
            key = (0,) + selection._sort_key(row)
        elif (supported_tier_eligible(cc, xx) and selection.rule_block(c) is None
              and (selection._num(c.get("odds")) or 0) >= selection.MIN_SHIPPABLE_ODDS):
            row = selection._contract_row(c, track="supported", tier="supported",
                                          ev_used=selection.ship_ev(c), rank_key=None,
                                          margin_unknown=selection._num(c.get("margin")) is None)
            key = (1,) + selection._supported_key(c)
        else:
            continue
        if fid not in best or key < best[fid][0]:
            best[fid] = (key, row)
    chosen = [r for _, r in sorted(best.values(), key=lambda kr: kr[0])[:limit]]
    out = []
    for r in chosen:
        # [review] stake 0: a reserve is an alternative, never a bet -- a consumer
        # that books every row with a stake must not book a reserve.
        r["stake_pct"] = 0.0
        row = report._slate_row(r, fixtures_by_id.get(str(r.get("fixture_id"))) or {},
                                supported=r["track"] == "supported")
        row["stakePct"] = 0.0
        out.append(row)
    return _enrich(out, chosen, ledger_n)


def _with_league_mu(events: list[dict], baselines: Any) -> list[dict]:
    """[2026-10-04 F, review] Stamp ``leagueGoalsMu`` (inputs.lakeBaselines,
    league name -> goals/game) on each event of that league, for the goals votes
    in evidence.py (which reads no files). Copies; the input list is untouched."""
    if not isinstance(baselines, dict) or not baselines:
        return events
    out = []
    for ev in events:
        v = baselines.get(ev.get("league"))
        ok = isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0
        out.append({**ev, "leagueGoalsMu": float(v)} if ok else ev)
    return out


def _sanitize(v: Any) -> Any:
    """Non-finite floats -> None (JSON has no NaN; a NaN in a report blob must
    not become an invalid file)."""
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, dict):
        return {k: _sanitize(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_sanitize(x) for x in v]
    return v


def dumps(slate: dict) -> str:
    return json.dumps(slate, ensure_ascii=False, indent=1, allow_nan=False) + "\n"


# ─── [2026-10-21 incident] a same-date rewrite must not destroy the delivered artifact ────
# MEASURED DEFECT. The board delivered on 2026-10-21 was built from the 11:24 method artifact.
# A later, NON-DELIVERING rerun of the SAME date then overwrote DIR/method_2026-10-21.json at
# 16:43, stamped with its own NOW. Every clock-derived number in the file moved with it, so a
# verifier reading the file on disk reported disagreement.share 0.983 where the honest number
# was 0.303, with 26 fixtures the delivered engine had already closed still open
# (.tmp/analysis/PARITY_2026-10-21.md §2, .tmp/analysis/BOARD_PROOF_2026-10-21.md §1 — the
# delivered card is 30 s OLDER than the board JSON behind it; docs/audits/
# 2026-10-21-evidence-engine.md §6 and §15).
#
# WHY IT MATTERS. A day's artifacts ARE the evidence: if the file is replaced, the board that
# shipped can no longer be reproduced from disk and the verifier ends up arguing with a file
# that was never delivered. So when a same-date rewrite would CHANGE the content, the outgoing
# file is first COPIED to DIR/archive/method_<date>_<stamp>.json and the replacement carries a
# top-level `supersedes` block naming that copy (path, its own NOW, its sha256). Nothing is
# deleted, so both the delivered and the later reading stay reconstructible.
#
# NOT A GUARD ON CONTENT, A GUARD ON EVIDENCE: the later run still wins the canonical path
# (that is intended — a better analysis for the date is not blocked), it just cannot win it
# silently. A first write of a date gets no `supersedes` key, and a rerun whose content is
# unchanged writes nothing at all (no archive, no key, no mtime change).
def _archive_stamp(doc: Any, path: Path) -> str:
    """Filename-safe UTC stamp for an archived artifact: the OUTGOING file's own ``NOW`` when
    it carries one (that is the clock the numbers in it were computed from, and the whole point
    is to make the difference between the two runs visible), else its mtime. Never this
    process's wall clock — that is exactly the value the incident showed must not silently
    replace the delivered one. Same compact shape as the sidecar snapshots in engineSeam.ts
    (``20261021T164300Z``)."""
    raw = doc.get("NOW") if isinstance(doc, dict) else None
    if isinstance(raw, str) and raw.strip():
        return re.sub(r"[^0-9A-Za-z]+", "", raw.strip()) or "unknown"
    mtime = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    return mtime.strftime("%Y%m%dT%H%M%SZ")


def _archive_superseded(path: Path, old: bytes, doc: Any) -> dict:
    """Copy the outgoing artifact into ``DIR/archive/`` and return the ``supersedes`` block
    that the replacement records.

    The copy is written from the exact bytes read from `path`, so the archived file is
    byte-identical to what was replaced; the sha256 in the block is what proves it (and what a
    verifier can re-check). Two archives that resolve to the SAME outgoing clock must not
    overwrite each other — a suffix is added when the name is taken by different bytes —
    because silently clobbering an archive while claiming to preserve one is the same defect
    one level down."""
    adir = path.parent / "archive"
    adir.mkdir(parents=True, exist_ok=True)
    stamp = _archive_stamp(doc, path)
    target = adir / f"{path.stem}_{stamp}{path.suffix}"
    n = 2
    while target.exists() and target.read_bytes() != old:
        target = adir / f"{path.stem}_{stamp}-{n}{path.suffix}"
        n += 1
    if not target.exists():
        with open(target, "wb") as fh:
            fh.write(old)
    return {
        "archivedAs": target.relative_to(path.parent).as_posix(),
        "archivedNow": doc.get("NOW") if isinstance(doc, dict) else None,
        "archivedSha256": hashlib.sha256(old).hexdigest(),
    }


def _sidecar_book_price(ev: Optional[dict], book_as: Optional[dict]) -> Optional[float]:
    """The sidecar's own decimal price of a ``book_as`` outcome: ``odds.allMarkets``
    (name, specifier, outcome desc), else the ``ahLadder`` rung for a ``Handicap`` pick."""
    if not ev or not book_as:
        return None
    name, spec, desc = book_as.get("market_name"), str(book_as.get("specifier") or ""), book_as.get("selection_desc")
    odds = ev.get("odds") or {}
    for m in odds.get("allMarkets") or []:
        if m.get("name") == name and str(m.get("specifier") or "") == spec:
            for o in m.get("outcomes") or []:
                if o.get("desc") == desc:
                    v = market_scorer.num(o.get("odds"))
                    if v:
                        return float(v)
    if name == "Handicap" and spec.startswith("hcp="):
        rung = market_scorer.ladder_rung(odds.get("ahLadder") or {}, spec[4:])
        side = str(desc or "").split(" ")[0].lower()
        v = market_scorer.num(rung.get(side))
        if v:
            return float(v)
    return None


# ── the run ───────────────────────────────────────────────────────────────────
def run(date: str, inputs_path: Optional[str | Path], sidecar: Optional[str | Path], now: Optional[str],
        out_dir: str | Path, analyst: str = "off", call_fn: Optional[Callable] = None,
        *, workers: Optional[int] = None, stdout=None, stderr=None, profile: str = "normative",
        under_audit: bool = False) -> dict:
    """In-process API. Returns {"slate", "path", "exit", "census", "coverage",
    "underAudit"}; ``exit`` 0/2/3 (4 is ``main``'s: an exception escaping here is a
    crash).

    The six keys are returned on EVERY outcome, including the ``EngineExit`` path
    (where ``slate``/``path``/``census``/``coverage``/``underAudit`` are None and
    ``exit`` is the code) -- see `coverage_exit_line` for why a failed run now
    prints exactly one coverage line naming its reason.

    ``under_audit`` (Phase 2.1, plan §2.1) is the diagnostic artefact switch and
    is OFF by default: with it off nothing is collected and nothing is written, so
    a run with this parameter absent is byte-identical to the run before it
    existed. With it on the run writes ``DIR/under_audit_<date>.json`` from the
    finished candidate pool and changes nothing else (see `_write_under_audit`).
    """
    stdout = stdout or sys.stdout
    stderr = stderr or sys.stderr
    try:
        return _run(date, inputs_path, sidecar, now, out_dir, analyst, call_fn,
                    workers, stdout, profile, under_audit)
    except EngineExit as ex:
        print(f"oracle_engine run: {ex}", file=stderr)
        # [task_0002 D6] A failed run must not be silent about coverage, and must not
        # answer with fewer keys than the docstring above promises. The success path
        # returns six keys, so this path returns the same six: `coverage` and
        # `underAudit` are None here rather than an invented "unavailable" dict,
        # because the success path already types them Optional (a missing census block
        # and an unwritten artefact are both None there) -- a third shape would make
        # every reader branch on the outcome before reading a key it already has to
        # null-check. The reason travels on the coverage line below and on stderr.
        print(coverage_exit_line(ex), file=stdout)
        return {"slate": None, "path": None, "exit": ex.code, "census": None,
                "coverage": None, "underAudit": None}


def _run(date, inputs_path, sidecar, now, out_dir, analyst_mode, call_fn, workers, stdout,
         profile="normative", under_audit: bool = False) -> dict:
    if not isinstance(date, str) or not _DATE_RE.match(date):
        raise EngineExit(2, f"--date must be YYYY-MM-DD, got {date!r}")
    if analyst_mode not in ("on", "off", "replay"):
        raise EngineExit(2, f"--analyst must be on|off|replay, got {analyst_mode!r}")
    if profile not in directive_select.PROFILES:
        raise EngineExit(2, f"--profile must be one of {directive_select.PROFILES}, got {profile!r}")
    inputs, inputs_hash, warnings = load_inputs(inputs_path)
    sidecar = sidecar or inputs.get("sidecarPath")
    now = now or inputs.get("nowUtc")
    if not sidecar:
        raise EngineExit(2, "no sidecar (--sidecar or inputs.sidecarPath)")
    if not now:
        raise EngineExit(2, "no clock (--now or inputs.nowUtc)")
    now_dt = _parse_now(now)
    now_iso = now_dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    events = load_sidecar(sidecar)
    raw_events = events
    try:
        sidecar_sha = hashlib.sha256(Path(sidecar).read_bytes()).hexdigest()
    except OSError as err:
        raise EngineExit(2, f"sidecar unreadable: {err}") from err

    # inputs semantics
    banned = {str(x) for x in (inputs.get("bannedEventIds") or [])}
    news_by_team = inputs.get("newsByTeam") if isinstance(inputs.get("newsByTeam"), dict) else None
    web_blocked = bool(inputs.get("webGateBlocked"))
    if web_blocked:
        warnings.append("webGateBlocked: platform/consensus inputs ignored for this run")
    calib = inputs.get("calibrationFactor")
    ledger_n = int(inputs.get("ledgerN") or 0) if isinstance(inputs.get("ledgerN"), (int, float)) else 0

    workers = workers if workers is not None else max(1, min(4, (os.cpu_count() or 1)))
    news_sha = hashlib.sha256(json.dumps(news_by_team or {}, sort_keys=True, ensure_ascii=False)
                              .encode("utf-8")).hexdigest()
    lake = inputs.get("lakeBaselines") if isinstance(inputs.get("lakeBaselines"), dict) else None
    events = _with_league_mu(events, lake)
    lake_sha = hashlib.sha256(json.dumps(lake or {}, sort_keys=True).encode("utf-8")).hexdigest()[:16]
    # [Replay fix] The memo key MUST include every behaviour flag the analysis
    # reads: without them, two in-process runs under different
    # ORACLE_LAMBDA_BASE values (exactly what backtest --replay-date does)
    # return the first run's cached fixtures for the second, reporting a
    # confident delta of 0.0 on numbers that were never recomputed.
    flags_key = "|".join(f"{k}={(os.environ.get(k) or '').strip().lower()}" for k in
                         ("ORACLE_LAMBDA_BASE", "ORACLE_CALIBRATION", "ORACLE_DIVERGENCE"))
    results = analyze_all(events, now_iso, news_by_team, workers,
                          memo_key=f"{sidecar_sha}|{now_iso}|{news_sha}|lake:{lake_sha}|{flags_key}",
                          league_baselines=lake)

    # census + candidate pool
    census: dict[str, Any] = {"fixtures": len(events), "banned": 0, "byStatus": {}, "errors": [],
                              "entries": 0, "priced": 0, "unshippable": {}, "noPartner": 0, "duplicate": 0,
                              "underLegs": 0, "pivotLegs": 0, "gated": {},
                              # [2026-10-07 WS3 §3d] Markets that reached the claim table and got
                              # none, by reason (claims.UncomputableCensus). Rolled up by key like
                              # `unshippable`/`gated`; `run.py` keeps the full counts and the report
                              # prints the non-zero top ten.
                              "uncomputable": {}, "uncomputableTotal": 0}
    fixtures: list[dict] = []
    pool: list[dict] = []
    banned_fx: list[dict] = []   # [WS5] owner-banned fixtures still get a NO BET line
    for ev, res in zip(events, results):
        fx = res["fixture"]
        if fx["eventId"] in banned:
            census["banned"] += 1
            banned_fx.append(fx)
            continue
        census["byStatus"][fx["status"]] = census["byStatus"].get(fx["status"], 0) + 1
        if res.get("error"):
            census["errors"].append(f"{fx['eventId']}: {res['error']}")
        fixtures.append(fx)
        pool.extend(res["candidates"])
        c = res.get("census")
        if c:
            census["entries"] += c["entries"]
            census["priced"] += c["priced"]
            census["noPartner"] += c["no_partner"]
            census["duplicate"] += c["duplicate"]
            census["underLegs"] += c["under"]
            census["pivotLegs"] += c["pivot"]
            for k, v in c["unshippable"].items():
                census["unshippable"][k] = census["unshippable"].get(k, 0) + v
            for k, v in (c.get("gated") or {}).items():
                census["gated"][k] = census["gated"].get(k, 0) + v
            # [2026-10-07 WS3 §3d] claims.py refusals (UNCOMPUTABLE_SIGNALS sources).
            # Fixture-level dicts arrive pre-filtered to non-zero buckets, so an
            # all-zero fixture contributes nothing and the run-level table stays
            # sorted by frequency for the report's top-ten panel.
            for k, v in (c.get("uncomputable") or {}).items():
                census["uncomputable"][k] = census["uncomputable"].get(k, 0) + v
            census["uncomputableTotal"] += int(c.get("uncomputableTotal") or 0)
    census["shippable"] = sum(1 for c in pool if not c["gate_reasons"] and not c["is_under"])
    census["unshippable"] = dict(sorted(census["unshippable"].items()))
    census["gated"] = dict(sorted(census["gated"].items(), key=lambda kv: (-kv[1], kv[0])))
    census["uncomputable"] = dict(sorted(census["uncomputable"].items(), key=lambda kv: (-kv[1], kv[0])))

    # [2026-10-08 WS5] Mode dispatch (plan WS5 D7): default `directive`, an
    # unrecognised ORACLE_SELECTION_MODE resolves to directive with a census
    # warning (directive.selection_mode — never silently to legacy). Legacy
    # reproduces the golden board byte-for-byte (plan §6 criterion 7).
    mode, mode_warning = selection_mode()
    census["selectionMode"] = mode
    if mode_warning:
        warnings.append(mode_warning)
    method_res = None
    # [2026-10-23 gate] shipped slip legs with no analyst verdict (§7.6 step 10);
    # stays 0 in legacy mode, where the review is board-level, not leg-level.
    _unrev: list[str] = []
    if mode == "directive":
        # [2026-10-09 W2] The ORACLE method decides the directive board from the
        # RAW sidecar (slate-wide mu + calibration need every event). The legacy
        # per-fixture analysis above still feeds the fixture cards / catalogue /
        # divergence report, but none of its gates, tally thresholds or pivots
        # choose a pick here.
        # §23.10 (2026-10-15.2, D4): the analyst packet and the self-audit read the
        # same hygiene-filtered events as the method (stale recent rows removed).
        live_ev, _ = directive_select.live_events(raw_events, now_dt, profile)
        method_res = directive_select.run_method(
            raw_events, now_dt, profile=profile, banned=banned, date=date,
            review_fn=lambda res, _ev=live_ev, _mode=analyst_mode, _cf=call_fn,
                             _cd=(Path(out_dir) / "analyst_cache" if out_dir is not None
                                   else ROOT / analyst_mod.DEFAULT_CACHE_DIR):
                analyst_mod.review_method_legs(res, _ev, _mode, call_fn=_cf, cache_dir=_cd))
        _an = method_res.get("analyst") or {}
        if _an.get("status") in ("unavailable", "partial") and analyst_mode == "on":
            # [2026-10-29] both numbers over the SAME unique shipped legs: the 2026-10-28
            # warning read "reviewed 198 of 138 legs" (verdicts accumulated over two review
            # passes vs one pass's shortlist).
            _ship = directive_select._leg_ids(method_res.get("slips"))
            _rev, _tot = (analyst_mod.leg_coverage(_an.get("verdicts"), _ship) if _ship
                          else (_an.get("reviewed", 0), _an.get("shortlisted", "?")))
            warnings.append(f"analyst {_an.get('status')}: reviewed {_rev} of {_tot} legs"
                            + (f" ({_an['reason']})" if _an.get("reason") else ""))
        # [2026-10-23 gate] §7.6 step 10 rebuilds the slips after the review, so the
        # multi-pass loop in `run_method` can still stop before every shipped leg
        # has a verdict. Say so here — an unreviewed leg is a KEEP by default and
        # silence is what made it look reviewed.
        _unrev = list(_an.get("unreviewed") or [])
        if _unrev and analyst_mode in ("on", "replay"):
            warnings.append(f"analyst: {len(_unrev)} shipped leg(s) carry no verdict "
                            f"(unreviewed, counted as KEEP): {', '.join(_unrev[:3])}"
                            + (" ..." if len(_unrev) > 3 else ""))
        # [2026-10-10 W3] Self-audit BEFORE the board is cut: a pick that fails an
        # arithmetic/provenance check becomes NO BET AUDIT_FAIL(<check>) here.
        aud_m = directive_audit.audit_method(method_res, live_ev, profile)
        census["directiveAudit"] = {"checked": aud_m["checked"], "passed": aud_m["passed"],
                                    "failed": len(aud_m["failed"]), "slipTrims": len(aud_m["slipTrims"])}
        sel = directive_select.select_board(method_res)
        census["noBetFixtures"] = len(sel.get("no_bet") or [])
        census["method"] = {"profile": profile, **method_res["census"]}
        if method_res.get("seven"):
            # §23 (§7.7, E2): the per-fixture report cards (absoluteSelection,
            # topVetoes) read the legacy analysis; only allowed contract types
            # may reach them, and no "pivot to AH" veto line survives.
            # Card rows use the slate spelling (``marketType`` / ``market`` = label,
            # candidates._report_candidates).
            _allowed = _allowed_contract_types()
            for fx in fixtures:
                cands = fx.get("candidates") or []
                keep = [c for c in cands if c.get("marketType") in _allowed]
                labels = tuple(f"{c.get('market')}: " for c in keep)
                fx["candidates"] = keep
                if fx.get("vetoedBy"):
                    fx["vetoedBy"] = [v for v in fx["vetoedBy"]
                                      if v.startswith(labels) and "pivot to AH" not in v]
    else:
        sel = selection.select_board(pool, ceiling=CEILING, max_per_league_family=MAX_PER_LEAGUE_FAMILY,
                                     ledger_n=ledger_n)
    census["selection"] = dict(sorted(sel["census"].items()))
    # [Phase 5 R6] Slate sanity: cap-rate + direction-skew tripwires over the
    # board, EMITTED on the slate (previously computed nowhere — report.py said
    # "not built here" and the TS adapter fell back to "not computed").
    # When the skew trips, the board is KEPT but flagged, and
    # majority-direction rows need C >= SLATE_SKEW_TIGHTEN_C: they drop with
    # reason `skew_tighten`, never padded back.
    capped = sum(1 for d in sel["dropped"]
                 if d.get("reason") in ("slate_full", "league_family_cap"))
    # [Review fix] MEASURED OVER THE PRE-TIGHTEN BOARD, deliberately. The
    # tripwire watches how the board was BUILT: after `tighten_skewed_board`
    # removes the majority-side rows the skew is definitionally resolved, so a
    # post-tighten re-measurement would report "within limit" for a board that
    # visibly tripped (the 7/9-Overs case). The comment here used to claim the
    # opposite of what the code does, which would have led a reader auditing
    # `sanityGates` to believe the numbers describe the shipped rows.
    sanity = gates_policy.slate_sanity(sel["rows"], capped)
    if mode == "legacy":
        kept, cut = gates_policy.tighten_skewed_board(sel["rows"], sanity)
        if cut:
            sel["dropped"].extend(cut)
            sanity["notes"].append(
                f"skew tighten: {len(cut)} {sanity['majoritySide']}-side row(s) below "
                f"C>={gates_policy.SLATE_SKEW_TIGHTEN_C} withheld (never padded)")
        sel["rows"] = kept
    else:
        # [WS5 D6] skew-tighten is a TRIPWIRE, never a veto, in directive mode:
        # `slate_sanity` still measures and flags the board above, but no row is
        # cut here — rows die only at G1-G7, the four hard rules and the 39
        # ceiling. (The legacy branch above is byte-for-byte untouched.)
        pass
    slate_sanity = sanity
    fixtures_by_id = {fx["eventId"]: fx for fx in fixtures}
    money, supp = report.rows_from_selection(sel, fixtures_by_id)
    money = _enrich(money, sel["rows"], ledger_n)
    supp = _enrich(supp, sel["supported"], ledger_n)

    # analyst (VETO / DOWNGRADE / KEEP only)
    analyzed_fx = {fx["eventId"]: fx for fx in fixtures if fx["status"] == "ANALYZED"}
    board = money + supp[: max(0, CEILING - len(money))]
    if method_res is not None:
        # §23 (2026-10-15.1, §7.7): the Opus review ran inside run_method and its
        # verdicts are already applied (method_res["analyst"]); the board-level
        # analyst call is skipped and unreviewed legs count as KEEP.
        ma = method_res.get("analyst") or {}
        ma_verdicts = ma.get("verdicts") or {}
        _veto_rows = []
        for k, v in ma_verdicts.items():
            if not (isinstance(v, dict) and v.get("action") == "VETO"):
                continue
            row = {"pickId": k, "evidence": list(v.get("evidence") or []),
                   "note": v.get("note") or v.get("reason") or ""}
            if v.get("reason") in analyst_mod.REASONS:
                row["reason"] = v["reason"]
            _veto_rows.append(row)
        ares = {"rows": list(board), "analystStatus": ma.get("status", "off"),
                "reviewed": ma.get("reviewed", 0),
                "vetoCensus": _veto_rows,
                "downgraded": sorted(k for k, v in ma_verdicts.items()
                                     if isinstance(v, dict) and v.get("action") == "DOWNGRADE"),
                "promptVersion": None, "model": None}
    else:
        packets = {r["eventId"]: analyst_mod.build_stats_packet(analyzed_fx[r["eventId"]])
                   for r in board if r.get("eventId") in analyzed_fx}
        cache_dir = Path(out_dir) / "analyst_cache" if out_dir is not None else ROOT / analyst_mod.DEFAULT_CACHE_DIR
        ares = analyst_mod.run_analyst(board, packets, analyst_mode, call_fn=call_fn, cache_dir=cache_dir)
    kept = ares["rows"]
    money_k = [r for r in kept if r.get("track") != "supported"]
    supp_k = [r for r in kept if r.get("track") == "supported"]
    census["analyst"] = {"status": ares["analystStatus"], "reviewed": ares["reviewed"],
                         "vetoed": len(ares["vetoCensus"]), "downgraded": len(ares["downgraded"])}

    viable = [{"home": c.get("home"), "away": c.get("away"), "market": c["label"], "marketType": c["market_type"]}
              for c in pool if not c["gate_reasons"] and not c["is_under"]]
    if method_res is not None:
        # §23 (§7.7): legacy-analysis outputs reaching the report carry only
        # allowed contract types (allowed ids + Goal Bounds twins + corners).
        _allowed = _allowed_contract_types()
        viable = [c for c in viable if c.get("marketType") in _allowed]
    dropped = [{"key": d.get("fixture_id"), "fixture": _fx_name(fixtures_by_id.get(str(d.get("fixture_id")))),
                "league": (fixtures_by_id.get(str(d.get("fixture_id"))) or {}).get("league"),
                "market": d.get("label"), "reason": d.get("reason")}
               for d in sel["dropped"] if d.get("reason") in _BOARD_POLICY_REASONS]
    no_bet_cause = None
    if not money_k:
        if money and not money_k:
            no_bet_cause = "the analyst vetoed every money-track row"
        elif sel["reason"]:
            no_bet_cause = sel["reason"]
    result = {"selected": money_k, "supported": supp_k, "candidates": viable, "fixtures": fixtures,
              # §23 (§7.7): no legacy reserves list is built in directive mode.
              "reserves": ([] if method_res is not None
                           else _reserves(pool, {str(r.get("eventId")) for r in board}, fixtures_by_id, ledger_n)),
              "dropped": dropped, "ceiling": CEILING,
              "priceIntegrityMode": _tri_state("ORACLE_PRICE_INTEGRITY"),
              "nullMapMode": _tri_state("ORACLE_TAIL_XG_GUARD")}
    if no_bet_cause:
        result["noBetCause"] = no_bet_cause
    slate = report.assemble_slate(result, schema_version=contract.contract_version(), date=date,
                                  now_utc=now_iso, inputs_hash=inputs_hash,
                                  analyst_status=ares["analystStatus"],
                                  analyst_unreviewed=len(_unrev),
                                  # [R8/R9] the selection census is not part of
                                  # `result` (that dict is built for the board), so
                                  # the boundary guards' receipts are passed in
                                  # explicitly instead of being silently lost.
                                  guard_census=(method_res or {}).get("census"))
    slate["generatedAt"] = now_iso
    if method_res is not None:
        # [2026-10-10 W3] Every NO BET fixture, with its reason and closest market (directive mode only).
        slate["noBetFixtures"] = directive_audit.no_bet_fixtures(method_res["records"])
    # [2026-10-05 C] The Mispricing Report over the BROAD priced pool (gated and
    # Under legs included). Deliberately broader than the TS caller, which feeds
    # per-fixture top candidates (analyzeFixture returns `candidates: top`, so the
    # TS report covers ~1k rows vs ~12k here on 10-04): do not diff the two reports
    # row-for-row. Report-only: built after the board is decided and read by
    # nothing that prices or selects.
    # ORACLE_DIVERGENCE tri-state as TS (unrecognised -> shadow; off -> no key).
    div_mode = (os.environ.get("ORACLE_DIVERGENCE") or "").strip().lower()
    _div_pool = pool
    if method_res is not None:
        # §23 (§7.7): the divergence report input carries only allowed types.
        _allowed = _allowed_contract_types()
        _div_pool = [c for c in pool if c.get("market_type") in _allowed]
    div = report.build_divergence_report(
        ({"home": c.get("home"), "away": c.get("away"), "league": c.get("league"), "market": c.get("label"),
          "marketType": c.get("market_type"), "modelProb": c.get("p_model"), "marketFair": c.get("q_fair")}
         for c in _div_pool),
        generated_at=now_iso, mode=div_mode if div_mode in ("on", "shadow", "off") else "shadow")
    if div is not None:
        slate["divergenceReport"] = div
    # [Phase 5 R6] The sanity tripwires. Always present now — engineSlate.ts keeps its "not computed"
    # fallback only for older slates.
    slate["sanityGates"] = slate_sanity
    # [Review fix] The calibration fit rides the ARTIFACT so the Phase 7
    # reproducibility footer can state which fit produced this board without
    # reading the fitted table off the render box — a file that is absent in
    # some checkouts and may hold a different fit than the one this run used,
    # either of which breaks the byte-identical render the footer asserts. Read
    # through the same gate production application uses, so a gated-off run
    # stamps nothing rather than claiming a fit it did not use.
    #
    # REPORTING ONLY. This never touches a stake: `test_the_stake_is_not_scaled
    # _by_the_calibration` guards that staking.py/selection.py/run.py never
    # read `k` for sizing, and this is the read that guard is about — a stamp
    # for the footer, taken under the same gate.
    if calibrate_mod.calibration_enabled():
        slate["calibrationFit"] = calibrate_mod.load_table()
    # analyst census rides vetoCensus under its own key (vetoCensus is schema-open)
    slate.setdefault("vetoCensus", {})["analyst"] = {
        "total": len(ares["vetoCensus"]), "vetoes": ares["vetoCensus"], "downgraded": ares["downgraded"],
        "status": ares["analystStatus"], "promptVersion": ares.get("promptVersion"), "model": ares.get("model")}
    _stamp_cards(slate, kept, ares["vetoCensus"])
    # [§7 Phase 5] the intel verdict, from the records the board was built from.
    _stamp_intel_cards(slate, method_res.get("records") if method_res else None)

    # pre-ship audit: row-level fail-closed, infrastructure fail-open
    catalogue = {(fx["eventId"], mt): od for fx in fixtures for mt, od in (fx.get("catalogue") or {}).items()}
    if method_res is not None:
        # §23 (§7.7): the fixture catalogue reaching the report carries only
        # allowed contract types.
        _allowed = _allowed_contract_types()
        catalogue = {k: od for k, od in catalogue.items() if k[1] in _allowed}
    if method_res is not None:
        # The audit traces each row's price against the SIDECAR's own price of the
        # pick's booked outcome (book_as) -- never against the pick itself, which
        # would make the price trace vacuous. An unfindable price leaves no entry,
        # so the row fails closed (no_catalogue_price).
        ev_by_id = {str(e.get("eventId")): e for e in raw_events}
        for rec in method_res["records"]:
            pk = rec.get("pick")
            if pk and pk.get("contract_market_type"):
                px = _sidecar_book_price(ev_by_id.get(str(rec["eventId"])), pk.get("book_as"))
                if px is not None:
                    catalogue[(rec["eventId"], pk["contract_market_type"])] = px
    slate, aud = audit_mod.audit_slate(slate, catalogue=catalogue, now_utc=now_iso)
    census["audit"] = {"status": aud.get("status"), "quarantined": len(aud.get("quarantined") or [])}
    warnings += list(aud.get("warnings") or [])
    census["board"] = len(slate.get("selectedTop39") or [])
    census["money"] = sum(1 for r in slate.get("selectedTop39") or [] if r.get("track") != "supported")

    meta = slate["engineMeta"]
    meta["engineVersion"] = "p8-run-1"
    meta["sidecar"] = Path(sidecar).name
    meta["sidecarSha256"] = sidecar_sha
    if inputs.get("sidecarSha256") and inputs["sidecarSha256"] != sidecar_sha:
        warnings.append("inputs.sidecarSha256 differs from the sidecar actually read")
    meta["webGateBlocked"] = web_blocked
    meta["calibrationFactor"] = {"value": calib, "appliedToStakes": False,
                                 "note": "owner rule 8: never multiplied into a stake"}
    meta["ledgerN"] = ledger_n
    meta["audit"] = {"status": aud.get("status"), "checked": aud.get("checked"),
                     "quarantined": aud.get("quarantined") or [], "warnings": aud.get("warnings") or []}
    meta["census"] = census
    meta["warnings"] = warnings
    if method_res is not None:
        # [2026-10-11 §16.9] METHOD_VERSION 2026-10-11.1 also stamps the learned-state sha256 (null when
        # contract/method_state.json is absent), the per-class recalibration (a, b, source, n), the Benter
        # (alpha, beta) of the EV gate and the §16 switches in force.
        meta["method"] = {k: method_res.get(k) for k in ("METHOD_VERSION", "NOW", "profile", "league_mu_group",
                                                         "calibration", "offsets", "recalibration", "benter",
                                                         "method_state_sha256", "method", "census", "slips")}
        # [2026-10-12 §17] the per-class shrink weights of the value probability and the per-slip
        # meta (leg cap, optional long shot, market-fair / model joint chance); normative only.
        for k in ("shrink", "slips_meta"):
            if k in method_res:
                meta["method"][k] = method_res[k]
        # §23 (2026-10-15.1): seven-slip switch, allowed-markets echo and analyst verdicts.
        for k in ("seven", "allowed_markets", "analyst", "board"):
            if k in method_res:
                meta["method"][k] = method_res[k]
    slate = _sanitize(slate)

    try:
        contract.validate_slate(slate)
        text = dumps(slate)
    except (contract.ContractError, ValueError) as err:
        raise EngineExit(3, f"slate violates the contract, nothing written: {err}") from err

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"slate_{date}.json"
    # Atomic: a reader (the TS facade, or a concurrent run on the same date)
    # sees the old file or the whole new one, never a half-written slate.
    tmp = out / f".slate_{date}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    try:
        os.replace(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise
    if method_res is not None:
        mpath = out / f"method_{date}.json"
        # [2026-10-21] _stamp_odds_open only READS mpath (it seeds DIR/odds_open_<date>.json
        # from it), so it still sees the DELIVERED artifact; the archive below copies exactly
        # those bytes, because nothing has replaced the file yet.
        _stamp_odds_open(method_res, out / f"odds_open_{date}.json", mpath)
        new_doc = _sanitize(method_res)
        old_bytes: Optional[bytes] = None
        prev: Any = None
        unchanged = False
        if mpath.is_file():
            try:
                old_bytes = mpath.read_bytes()
                prev = json.loads(old_bytes.decode("utf-8"))
            except (OSError, ValueError):
                prev = None
            if isinstance(prev, dict):
                # Compare CONTENT, not bytes: a file already carrying a `supersedes` block from
                # an earlier archive must not read as "changed" on every later rerun of the same
                # run, which would mint a new archive of an identical file each time.
                unchanged = {k: v for k, v in prev.items() if k != "supersedes"} == new_doc
        if not unchanged:
            # [2026-10-21] Different content on a date that already has an artifact: archive
            # the outgoing file first, then say so in the file that replaces it. A first write
            # of the date archives nothing and carries no `supersedes` key.
            if old_bytes is not None:
                new_doc = {**new_doc, "supersedes": _archive_superseded(mpath, old_bytes, prev)}
            mtmp = out / f".method_{date}.{os.getpid()}.tmp"
            with open(mtmp, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(new_doc, ensure_ascii=False, indent=1, allow_nan=False) + "\n")
            os.replace(mtmp, mpath)
        print(f"method: {method_res['METHOD_VERSION']} profile={profile} "
              f"cal=(H={method_res['calibration']['H']}, rho={method_res['calibration']['rho']}, "
              f"S={method_res['calibration']['S']}) census={json.dumps(method_res['census'], sort_keys=True)}",
              file=stdout)
        if method_res.get("recalibration"):
            print("recalibration: " + "; ".join(
                f"{k}=(a={v['a']:.4f}, b={v['b']:.4f}, {v['source']}, n={v['n']})"
                for k, v in method_res["recalibration"].items())
                + f" benter={method_res.get('benter')} method_state_sha256={method_res.get('method_state_sha256')}",
                file=stdout)
        if method_res.get("shrink"):
            print("shrink: " + "; ".join(f"{k}=(w={v['w_used']:.3f}, {v['source']}, n={v['n']})"
                                         for k, v in method_res["shrink"].items()), file=stdout)
    print(census_line(census), file=stdout)
    # [2026-10-24 plan §1b item 7] The market coverage line, composed from the
    # SCRAPE census -- see market_coverage's docstring for why the candidate
    # census cannot produce it (its uncomputableTotal reads 0 on a slate whose
    # real refusal count was 4,743).
    cov_line, cov_block = market_coverage(date)
    print(cov_line, file=stdout)
    # [Phase 2.1 — Under audit artefact, plan FINAL_CLOSEOUT §2.1] DEFAULT OFF.
    # Placed AFTER the slate and method artifacts are on disk and BEFORE the
    # closing "wrote" line (which stays the last stdout line, as documented at the
    # top of this module): the record list is built from a FINISHED pool, is
    # printed and thrown away, and can therefore never influence selection,
    # pricing or the slate.
    audit_path: Optional[Path] = None
    if under_audit:
        audit_path = _write_under_audit(pool, date, out, stdout, sys.stderr)
    print(f"wrote {path}", file=stdout)
    return {"slate": slate, "path": path, "exit": 0, "census": census,
            "coverage": cov_block, "underAudit": audit_path}


def _stamp_odds_open(method_res: dict, store: Path, mpath: Optional[Path] = None) -> int:
    """[2026-10-17 WS8 / D9] Stamp ``odds_open`` (the FIRST scrape's price of a candidate)
    from an append-only per-date store, ``DIR/odds_open_<date>.json`` ``{"odds": {"<eventId>|<type_key>":
    price}}``, merged read-modify-write through ``tools.atomic_io`` with FIRST WRITE WINS.

    A candidate already in the store (an EARLIER run saw it) gets ``odds_open`` = that price
    and the store is left alone for it; a candidate the store has not seen is recorded at
    its current ``odds`` and gets NO stamp this run (it is the first sighting, so its open is
    its board price and ``movement`` stays null until a later run re-confirms it). Entries
    survive runs that do not carry the candidate (priced in run 1, absent in run 2, repriced
    in run 3 -> run 3 stamps run 1's price), unlike reading only the previous method file.
    When the store does not exist yet but an earlier ``mpath`` method file does (a date
    already analysed before the store shipped), the store is seeded from it (its own
    ``odds_open``, else its ``odds``). Unreadable store/file = start empty. Returns the
    number of candidates stamped."""
    try:
        from tools.atomic_io import atomic_replace_with_retry
    except ImportError:  # tools/ itself on sys.path
        from atomic_io import atomic_replace_with_retry  # type: ignore[no-redef]

    def _key(rec: dict, c: dict) -> str:
        return f"{rec.get('eventId')}|{c.get('type_key')}"

    def _cands(doc: Any):
        for rec in (doc.get("records") or []) if isinstance(doc, dict) else []:
            for c in (rec.get("candidates") or []) if isinstance(rec, dict) else []:
                if isinstance(c, dict):
                    yield rec, c

    store = Path(store)
    seen: dict[str, Any] = {}
    try:
        loaded = json.loads(store.read_text(encoding="utf-8"))
        if isinstance(loaded, dict) and isinstance(loaded.get("odds"), dict):
            seen = dict(loaded["odds"])
    except FileNotFoundError:
        if mpath is not None:
            try:
                for rec, c in _cands(json.loads(Path(mpath).read_text(encoding="utf-8"))):
                    v = c.get("odds_open") if c.get("odds_open") is not None else c.get("odds")
                    if isinstance(v, (int, float)) and not isinstance(v, bool):
                        seen.setdefault(_key(rec, c), v)
            except (OSError, ValueError):
                pass
    except (OSError, ValueError):
        pass
    stamped = 0
    fresh: dict[str, Any] = {}
    for rec, c in _cands(method_res):
        k = _key(rec, c)
        if k in seen:
            c["odds_open"] = seen[k]
            stamped += 1
        elif isinstance(c.get("odds"), (int, float)) and not isinstance(c.get("odds"), bool):
            fresh.setdefault(k, c["odds"])
    if fresh or not store.exists():
        merged = {**fresh, **seen}          # earlier prices win over anything seen this run
        tmp = store.with_name(f".{store.name}.{os.getpid()}.tmp")
        text = json.dumps({"odds": merged}, ensure_ascii=False, indent=1) + "\n"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        try:
            atomic_replace_with_retry(tmp, store)
        except OSError:
            tmp.unlink(missing_ok=True)
            raise
    return stamped


def _stamp_intel_cards(slate: dict, records: list[dict] | None) -> None:
    """[§7 Phase 5] fixtureReports[].intel.verdict from the pick record.

    The report card is built from the fixture dict, and the §4.5 verdict is decided on
    the record — two different objects. This is the one place they meet, kept separate
    from `build_fixture_reports` for the same reason `_stamp_cards` is separate from
    `assemble_slate`: the renderer must not reach into the method's records.

    No-op unless `intel.enabled`. With the flag down there is no card to stamp (the
    block never rides the fixture) and no verdict on any record, so this loop would
    iterate to no effect — the guard makes that a fact rather than a coincidence.
    """
    if not records or not directive_select._intel_cfg().get("enabled"):
        return
    by_event = {str(r.get("eventId")): r for r in records if r.get("intelVerdict")}
    if not by_event:
        return
    for card in slate.get("fixtureReports") or []:
        rec = by_event.get(str(card.get("key")))
        section = card.get("intel")
        if rec is None or not isinstance(section, dict):
            continue
        verdict = report.intel_verdict(rec)
        if verdict is not None:
            section["verdict"] = verdict


def _fx_name(fx: Optional[dict]) -> Optional[str]:
    return f"{fx.get('home')} v {fx.get('away')}" if fx else None


def _stamp_cards(slate: dict, kept: list[dict], vetoes: list[dict]) -> None:
    """fixtureReports[].analystVerdict from the analyst (VETO from the census,
    KEEP/DOWNGRADE from the reviewed rows); unreviewed stays None."""
    by_event: dict[str, dict] = {}
    for v in vetoes:
        ek = str(v.get("pickId", "")).split("|")[0]
        av = {"action": "VETO", "evidence": list(v.get("evidence") or []), "note": v.get("note") or ""}
        if v.get("reason") in analyst_mod.REASONS:
            av["reason"] = v["reason"]
        by_event.setdefault(ek, av)
    for r in kept:
        if r.get("analystVerdict") and str(r.get("eventId")) not in by_event:
            by_event[str(r.get("eventId"))] = r["analystVerdict"]
    for card in slate.get("fixtureReports") or []:
        if card.get("key") in by_event:
            card["analystVerdict"] = by_event[card["key"]]


# ── market coverage line (plan §1b item 7) ───────────────────────────────────
def coverage_exit_line(ex: EngineExit) -> str:
    """The coverage line for a run that ended in ``EngineExit`` (task_0002 D6).

    WHY THIS EXISTS: `market_coverage` is called at the END of ``_run``, so a run
    that raises before reaching that call printed NO coverage line -- the coverage
    print was unreachable on every failure, and an exit-2 run was silent about
    coverage, which is exactly the silence the coverage line was added to end.
    The success path prints the census's line; this one prints the exit reason, in
    the same ``coverage: census unavailable (...)`` shape `market_coverage`'s own
    failure paths use, so a reader grepping stdout for ``coverage:`` sees exactly
    one line on EVERY run and the differencing stays on stdout.

    The reason is collapsed onto one line: an exception message that carried a
    newline would otherwise turn one coverage line into two, and a consumer
    counting them would be reading a different number depending on the failure.
    """
    reason = " ".join(str(ex).split()) or "no reason given"
    return f"coverage: census unavailable (run exited {ex.code}: {reason})"


def market_coverage(date: str, *,
                    tmp_dir: Optional[Path] = None) -> tuple[str, Optional[dict]]:
    """The board's coverage line for ``date``, or an explicit "unavailable".

    WHY THE SCRAPE CENSUS AND NOT THE CANDIDATE CENSUS: the candidate census's
    ``uncomputableTotal`` reads 0 on the 2026-10-23 slate, because it counts only
    the legs that reached a directive before being refused. The 4,743 refused
    legs, the 224,617 unnamed outcomes and the 55 dead types are all visible only
    in the scrape walk (``tools/build_market_census.py``), so that is the artefact
    this line reads. Composing it from candidates would print a flattering zero.

    WHERE IT READS [task_0002 D5]: ``tools/build_market_census.py`` writes
    ``ROOT/.tmp/market_census_<date>.json``, so the default directory here is
    ``ROOT/.tmp`` -- NOT ``Path(".tmp")``, which resolved against the caller's
    CWD and so found the census only when the process happened to start in the
    repo root. One deterministic location plus the ``tmp_dir`` override; no
    walking up the tree, because a search that can find a census in several
    places still cannot tell the operator which one it read.

    Never raises. A live delivery must not die because a report artefact is
    missing or half-written, so every failure path returns a line that says what
    was missing and why -- a silently absent coverage line is the defect this
    function exists to end.
    """
    try:
        from tools.build_market_census import coverage_line
    except Exception as exc:                      # noqa: BLE001 - report, never die
        return (f"coverage: census unavailable (import {type(exc).__name__})", None)
    if tmp_dir is not None:
        base = Path(tmp_dir)
        where = base.as_posix()          # a chosen directory is named in full
    else:
        base = ROOT / ".tmp"
        # Named as the repo-relative ".tmp" it has always printed: a run with no
        # census on disk therefore says exactly the words it said before D5, and
        # only the directory actually globbed has changed.
        where = base.relative_to(ROOT).as_posix()
    try:
        files = sorted(base.glob(f"market_census_{date}*.json"),
                       key=lambda p: p.stat().st_mtime)
    except OSError as exc:                        # noqa: BLE001
        return (f"coverage: census unavailable ({where}: "
                f"{type(exc).__name__})", None)
    if not files:
        return (f"coverage: census unavailable (no market_census_{date}*.json "
                f"in {where})", None)
    path = files[-1]                              # newest walk of that slate
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        line = coverage_line(doc)
    except Exception as exc:                      # noqa: BLE001
        return (f"coverage: census unavailable ({path.name}: "
                f"{type(exc).__name__})", None)
    gates = doc.get("gates") or {}
    totals = doc.get("totals") or {}
    block = {
        "line": line,
        "date": doc.get("date"),
        "named": totals.get("named"),
        "outcomes": totals.get("outcomes"),
        "modelled": len(gates.get("modelled") or []),
        "gradeable": len(gates.get("gradeable") or []),
        "shippable": len(gates.get("shippable") or []),
        "dead": len(gates.get("dead") or []),
        "aliasCollisions": len((gates.get("violations") or {}).get("aliasCollisions") or []),
        "sourceFile": path.as_posix(),
    }
    return line, block


# ── the Phase 2.1 Under audit artefact (plan §2.1) ───────────────────────────
def _write_under_audit(pool: list[dict], date: str, out: Path, stdout, stderr) -> Optional[Path]:
    """Write ``DIR/under_audit_<date>.json`` for ``date``, or return None.

    [Phase 2.1 — plan FINAL_CLOSEOUT §2.1] One record per Under candidate in the
    finished ``pool``, carrying the nine fields 2.2 diagnoses over. The collection
    and the write live in :mod:`tools.oracle_engine.under_audit`; this function is
    only the wiring, and it is called from ONE place, behind a flag that is off by
    default.

    THE RECORDS GO NOWHERE. ``pool`` is not mutated (no stamps, no reordering, no
    pop) and the returned document is not handed to selection, pricing, the
    report, the analyst or the slate — it is written to disk and counted on
    stdout. That property is pinned byte-for-byte by
    ``test_under_audit.test_the_slate_is_byte_identical_with_the_flag_on``.

    NEVER RAISES, deliberately. A delivered board must not be lost because a
    diagnostic artefact could not be written — the same rule
    :func:`market_coverage` follows for a missing census: say what was missing,
    keep exit 0, and let the operator see it on stderr.

    The artefact directory is ``--out`` (production passes ``.tmp``), so the plan's
    ``.tmp/under_audit_<date>.json`` is exactly where this lands.
    """
    try:
        records = under_audit_mod.records_for(pool)
        path = under_audit_mod.write_audit(records, date,
                                           path=under_audit_mod.path_for(date, out))
        summary = under_audit_mod.summarize(records)
    except (OSError, ValueError, TypeError) as exc:     # report it, never die
        print(f"under-audit: not written ({type(exc).__name__}: {exc})", file=stderr)
        return None
    print("under-audit: "
          f"records={summary['records']} "
          f"families={json.dumps(summary['byFamily'], sort_keys=True)} "
          f"flagged7pp={summary['flaggedOver7pp']} "
          f"unmeasurable={summary['unmeasurable']} -> {path.as_posix()}",
          file=stdout)
    return path


def census_line(c: dict) -> str:
    st = c.get("byStatus") or {}
    gated = c.get("gated") or {}
    top = ", ".join(f"{k}={v}" for k, v in list(gated.items())[:8])
    # [2026-10-07 WS3 §3d] The report's top-ten uncomputable panel. The run-level
    # dict arrives FREQUENCY-SORTED from the roll-up above, so the panel is a
    # plain slice: re-sorting here could drift from the slate's engineMeta.census
    # that the WS7 renderer reads the same first-ten from.
    un = c.get("uncomputable") or {}
    un_top = ", ".join(f"{k}={v}" for k, v in list(un.items())[:10])
    return (f"census: fixtures={c.get('fixtures')} analyzed={st.get('ANALYZED', 0)} banned={c.get('banned')} "
            f"errors={len(c.get('errors') or [])} entries={c.get('entries')} priced={c.get('priced')} "
            f"unshippable={sum((c.get('unshippable') or {}).values())} no_partner={c.get('noPartner')} "
            f"under={c.get('underLegs')} pivot={c.get('pivotLegs')} shippable={c.get('shippable')} "
            f"board={c.get('board')} money={c.get('money')} analyst={c.get('analyst', {}).get('status')} "
            f"quarantined={c.get('audit', {}).get('quarantined')} vetoed_by[{top}] "
            f"uncomputable={c.get('uncomputableTotal', 0)} uncomputable_top[{un_top}]")


# ── CLI ───────────────────────────────────────────────────────────────────────
class _Parser(argparse.ArgumentParser):
    def error(self, message: str):  # argparse exits 2 already; keep it explicit
        raise EngineExit(2, message)


def main(argv: Optional[list[str]] = None) -> int:
    try:
        p = _Parser(prog="python -m tools.oracle_engine run", description=__doc__.split("\n\n")[0])
        p.add_argument("--date", required=True)
        p.add_argument("--inputs", default=None)
        p.add_argument("--sidecar", required=True)
        p.add_argument("--now", required=True)
        p.add_argument("--out", required=True)
        p.add_argument("--analyst", default="off", choices=("on", "off", "replay"))
        p.add_argument("--workers", type=int, default=None)
        p.add_argument("--profile", default="normative", choices=directive_select.PROFILES)
        p.add_argument("--engine", default="directive", choices=("directive", "evidence"))
        # [Phase 2.1 — plan §2.1] The Under audit artefact switch: OFF by default,
        # so a run that does not pass it collects nothing and writes nothing (the
        # `on|off` spelling mirrors `--analyst`, the other artefact switch here).
        # Opt-in only: it is a diagnostic for the Phase 2.2 Under question, not a
        # delivery setting.
        p.add_argument("--under-audit", default="off", choices=("on", "off"),
                       dest="under_audit",
                       help="write DIR/under_audit_<date>.json (one record per Under "
                            "candidate) for the Phase 2.2 diagnosis; no effect on the slate")
        a = p.parse_args(argv)
    except EngineExit as ex:
        print(f"oracle_engine run: {ex}", file=sys.stderr)
        return 2
    if a.engine == "evidence":
        from .evidence_engine import main as evidence_main

        return evidence_main(
            [
                "--date",
                a.date,
                "--sidecar",
                a.sidecar,
                "--now",
                a.now,
                "--out",
                a.out,
            ]
        )
    try:
        res = run(a.date, a.inputs, a.sidecar, a.now, a.out, analyst=a.analyst, workers=a.workers,
                  profile=a.profile, under_audit=(a.under_audit == "on"))
        return int(res["exit"])
    except Exception:  # noqa: BLE001 - exit 4 = unexpected crash, traceback for the operator
        traceback.print_exc(file=sys.stderr)
        return 4


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
