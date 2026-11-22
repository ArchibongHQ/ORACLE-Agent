"""[2026-10-11 L16] All-fixture outcome dataset for the learning loop (spec §16.9-§16.10).

`settle_daily.py` settles the DELIVERED picks and slips. The fitters need the opposite
population: EVERY scored candidate of EVERY analysed fixture, picked or not, otherwise the
fit sees only the selection-biased winners. This module turns a `method_<date>.json` plus the
fixture results into one row per candidate and upserts them into
`.tmp/learning/outcomes.jsonl`.

ROW SCHEMA (one JSON object per line; key = (date, eventId, type_key))
---------------------------------------------------------------------
    date, eventId, home, away, league, kickoff_utc, method_version
    cls                  market class R/G/H/C (spec §3.10) - null if the engine did not stamp one
    type_key, market_type (grader vocabulary), is_pick, tier
    p_raw                combined probability BEFORE recalibration (fit input for §16.4)
    p_raw_by_family      {family: p_raw}
    p                    LEGACY field, scale depends on the engine (see prob_scale below): older engines wrote
                         the probability CONDITIONAL on no refund; the HFPTS engine (method_version
                         "...hfpts1" onward) writes the UNCONDITIONAL p_comb*(1-push). Read p_cond / p_uncond.
    fair                 Shin (or engine-default) de-vigged fair, same scale split as p; fair_prop proportional fair
    p_cond, fair_cond    [v6] probability / fair conditional on no refund (new rows only)
    p_uncond, fair_uncond [v6] the same multiplied by (1 - push)  (new rows only)
    p_comb               [v6] the engine's selection probability (HFPTS p_comb; `c` holds the same value)
    p_cal                [v6] the engine's calibrated ranking probability (null when not supplied)
    prob_scale           [v6] "conditional" | "unconditional": what the legacy `p` / `fair` hold on this row
    engine_run           [v6] the method file's NOW / generated timestamp of the run that first wrote the row
    (Rows are first-write-wins for probabilities, price and engine_run: a later upsert only updates
    closing, outcome, score and settlement fields. Readers should call `dedupe_cross_date`.)
    c                    Benter gate probability the engine used (null on pre-2026-10-11.1 files)
    ev, ev_gate, push (Q), odds (price taken), selectable, restricted, groups
    h2h_applied          True when the H2H family produced a probability for this candidate
    h2h_p                H2H family probability (recalibrated if the engine reports it, else p_raw)
    h2h_p_raw
    closing_odds, closing_seen_at, closing_source ("capture" | "legacy_snapshot")
    clv                  odds / closing_odds - 1   (null when either price is missing)
    odds_open            the first scrape's price of this candidate, stamped by the engine on a LATER run
                         of the same date (`run._stamp_odds_open`, from the per-date store); null when no
                         earlier run saw the candidate
    movement             (odds_open - close) / odds_open, the market's own line movement (WS6 D9); null
                         without an engine-stamped odds_open (the board price is NOT a substitute: against
                         the same close it makes movement a function of clv)
    outcome              1 win | 0 loss | "push" | "half_win" | "half_loss" | null (ungradable)
    score, result_source, unsettleable_reason

Only candidates of fixtures with a result are written (a fixture with no score yet is retried
on the next run, so the dataset never holds a guess). Pushes and half results are kept but the
fitters use outcome in {1, 0} only (spec §16.4).
"""
from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

from tools.settlement import book_as_grade
from tools.settlement import clv as clvmod
from tools.settlement import closing_odds as co
from tools.settlement import directive, grading

ROOT = Path(__file__).resolve().parents[2]
OUTCOMES_PATH = ROOT / ".tmp" / "learning" / "outcomes.jsonl"
CLOSING_DIR = ROOT / ".tmp" / "closing_odds"

_OUTCOME_OF_LETTER = {"W": 1, "L": 0, "P": "push", "V": "half_win", "U": "half_loss"}


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def clv_ratio(odds: Any, closing: Any) -> Optional[float]:
    """`odds / closing_odds - 1` (the ratio form `settle_daily` publishes); None if either
    price is unusable. Delegates to the audited `clv.clv_linear`."""
    v = clvmod.clv_linear(odds, closing)
    return None if v is None else round(v, 6)


def movement(odds: Any, closing: Any) -> Optional[float]:
    """`(open − close) / open` for one candidate (WS6 D9) — the opening price is
    the first daily scrape's price (`odds`), the close is the closing sweep's
    (`closing_odds`). Positive = the price shortened (money came in); None when
    either price is unusable. Distinct from `clv`, which is the bettor's
    `odds/closing − 1`; this is the market's own line movement, for the Benter
    fit as a logged feature until the owner approves it (WS2e).
    """
    o = _num(odds)
    c = _num(closing)
    if o is None or c is None or o <= 0:
        return None
    return round((o - c) / o, 6)


_RE_OU_UNDER = re.compile(r"^ou_u(\d+)$")
_RE_TT_UNDER = re.compile(r"^tt([ha])_u(\d+)$")
_RE_OR_NO = re.compile(r"^or([hda])(\d+)_no$")
_OR_PREFIX = {"h": "home", "a": "away", "d": "draw"}
_FLIP = {1: 0, 0: 1, "half_win": "half_loss", "half_loss": "half_win", "push": "push"}


def _two_digit(d: str) -> str:
    """Engine goal-line digits: `3` is the 3.0 line (-> `30`), `15`/`225` are kept."""
    return d + "0" if len(d) == 1 else d


def derive_grader_type(cand: dict) -> Optional[tuple[str, bool]]:
    """`(grader market type, flip)` for a scored candidate the engine did not stamp a
    `contract_market_type` on (the Unders, BTTS-No and the `... Or Over - No` complements are
    unshippable, so the engine leaves it null, but they are still scored candidates and a fit
    that grades only the Overs would be biased). `flip` = grade the Yes market and invert it.
    None when no rule applies - the row is then ungradable, never guessed."""
    mid = str(cand.get("market_id") or "")
    if mid in ("btts_yes", "btts_no"):
        return mid, False
    m = _RE_OU_UNDER.match(mid)
    if m:
        return "under" + _two_digit(m.group(1)), False
    m = _RE_TT_UNDER.match(mid)
    if m:
        return f"team_{'home' if m.group(1) == 'h' else 'away'}_under{_two_digit(m.group(2))}", False
    m = _RE_OR_NO.match(mid)
    if m:
        return f"{_OR_PREFIX[m.group(1)]}_or_over{m.group(2)}", True
    return None


def _h2h(cand: dict) -> tuple[bool, Optional[float], Optional[float]]:
    pf = (cand.get("per_family") or {}).get("H2H")
    if not isinstance(pf, dict):
        return False, None, None
    raw = _num(pf.get("p_raw"))
    if raw is None:
        return False, None, None
    shown = None
    for k in ("p_recal", "p", "p_debiased"):
        shown = _num(pf.get(k))
        if shown is not None:
            break
    return True, (shown if shown is not None else raw), raw


def prob_scales(cand: dict, method: dict) -> dict:
    """[v6 0.1] Explicit probability scales for one candidate. The HFPTS engine (candidate carries an
    `sfpt` block with `p_win`) stamps `p`/`fair` UNCONDITIONAL (already x(1-push)); older engines
    stamp them CONDITIONAL on no refund. `p_cond`/`fair_cond` are conditional, `p_uncond`/`fair_uncond`
    multiplied by (1-push)."""
    sf = cand.get("sfpt") if isinstance(cand.get("sfpt"), dict) else None
    push = _num(cand.get("push")) or 0.0
    keep = 1.0 - push
    p, fair = _num(cand.get("p")), _num(cand.get("fair"))
    p_comb = _num(sf.get("p_comb")) if sf else None
    if p_comb is None:
        p_comb = _num(cand.get("p_comb"))
    if p_comb is None:
        p_comb = _num(cand.get("c"))
    p_cal = (_num(sf.get("p_cal")) if sf else None)
    if p_cal is None:
        p_cal = _num(cand.get("p_cal"))
    uncond = sf is not None and _num(sf.get("p_win")) is not None
    if uncond:
        p_cond = p_comb if p_comb is not None else (p / keep if p is not None and keep > 0 else None)
        fair_cond = fair / keep if fair is not None and keep > 0 else fair
        p_un, fair_un = p, fair
    else:
        p_cond, fair_cond = p, fair
        p_un = p * keep if p is not None else None
        fair_un = fair * keep if fair is not None else None

    def r6(v: Optional[float]) -> Optional[float]:
        return None if v is None else round(v, 6)
    return {
        "p_cond": r6(p_cond), "fair_cond": r6(fair_cond), "p_uncond": r6(p_un), "fair_uncond": r6(fair_un),
        "p_comb": p_comb, "p_cal": p_cal,
        "prob_scale": "unconditional" if uncond else "conditional",
        "engine_run": method.get("NOW") or method.get("generated") or method.get("generated_at"),
    }


def _cand_row(rec: dict, cand: dict, date: str, method: dict, picks: dict[str, str]) -> dict:
    spec = directive.leg_spec(rec, cand, None, method)
    applied, h2h_p, h2h_raw = _h2h(cand)
    pf = cand.get("per_family") if isinstance(cand.get("per_family"), dict) else {}
    tk = cand.get("type_key")
    return {
        **prob_scales(cand, method),
        "date": date,
        "eventId": rec.get("eventId"),
        "home": rec.get("home"),
        "away": rec.get("away"),
        "league": rec.get("league"),
        "kickoff_utc": rec.get("kickoff_utc"),
        "method_version": method.get("METHOD_VERSION") or rec.get("method_version"),
        "cls": cand.get("cls"),
        "market_id": cand.get("market_id"),
        "track": cand.get("track"),
        "type_key": tk,
        "market_type": spec["market_type"],
        "is_pick": picks.get(str(rec.get("eventId"))) == tk,
        "tier": (rec.get("pick") or {}).get("tier") if picks.get(str(rec.get("eventId"))) == tk else None,
        "p_raw": _num(cand.get("p_raw")),
        "p_raw_by_family": {k: _num(v.get("p_raw")) for k, v in pf.items() if isinstance(v, dict)},
        "p": _num(cand.get("p")),
        # §23.14a: the vote probability the EV pick gate reads (gate_flip_backtest judges p_vote vs c).
        "p_vote": _num(cand.get("p_vote")),
        "fair": _num(cand.get("fair")),
        "fair_prop": _num(cand.get("fair_prop")),
        "c": _num(cand.get("c")),
        "ev": _num(cand.get("ev")),
        "ev_gate": _num(cand.get("ev_gate")),
        "push": _num(cand.get("push")),
        "odds": _num(cand.get("odds")),
        # WS6 D9: the earliest scrape's price, only when the engine stamped one (never the board price).
        "odds_open": _num(cand.get("odds_open")),
        "selectable": cand.get("selectable"),
        "restricted": bool(cand.get("restricted")),
        "groups": cand.get("groups"),
        "h2h_applied": applied,
        "h2h_p": h2h_p,
        "h2h_p_raw": h2h_raw,
        "_line": spec["line"],
        "_grade_error": spec["grade_error"],
    }


def build_rows(
    method: dict,
    date: str,
    *,
    sidecar: Optional[dict] = None,
    gismo: Optional[dict] = None,
    recorded: Optional[dict] = None,
    closing_rows: Optional[list[dict]] = None,
    legacy_snapshots: Optional[list[dict]] = None,
) -> tuple[list[dict], dict]:
    """`(rows, summary)` for every candidate of every record that has a result."""
    from tools import settle_daily as sd  # noqa: PLC0415 (settle_daily imports this module lazily)

    records = [r for r in method.get("records") or [] if isinstance(r, dict) and r.get("candidates")]
    targets = [
        {"home": r.get("home"), "away": r.get("away"), "kickoffUtc": r.get("kickoff_utc"),
         "eventId": r.get("eventId")}
        for r in records
    ]
    results = sd.resolve_results(targets, sidecar=sidecar, gismo=gismo, recorded=recorded)
    closing = co.latest_closing(closing_rows or [])
    picks = {
        str(r.get("eventId")): (r.get("pick") or {}).get("type_key")
        for r in records if isinstance(r.get("pick"), dict) and r.get("status") != "NO_BET"
    }

    rows: list[dict] = []
    n_cand = n_no_result = n_fx_no_result = 0
    for rec in records:
        eid = rec.get("eventId")
        res = results.get(str(eid)) or results.get(f"p:{sd._pair_key(rec.get('home'), rec.get('away'))}")
        res = sd._orient_to_leg(res, SimpleNamespace(home=rec.get("home")))
        cands = [c for c in rec.get("candidates") or [] if isinstance(c, dict)]
        n_cand += len(cands)
        if res is None:
            n_no_result += len(cands)
            n_fx_no_result += 1
            continue
        mr = grading.MatchResult(
            home_goals=res.home_goals, away_goals=res.away_goals,
            home_goals_ht=res.home_goals_ht, away_goals_ht=res.away_goals_ht,
            corners=res.corners, shots_on_target=res.shots_on_target,
            # §23.13 (WS9-E): carry the match_details counts through, or every
            # specials/half-count shadow row is ungraded ("cards count absent")
            # and the promotion ledger never accrues n.
            corners_1h=getattr(res, "corners_1h", None), cards=getattr(res, "cards", None),
            cards_1h=getattr(res, "cards_1h", None), yellow=getattr(res, "yellow", None),
            red=getattr(res, "red", None), offsides=getattr(res, "offsides", None),
            fouls=getattr(res, "fouls", None), shots=getattr(res, "shots", None),
            sot=getattr(res, "sot", None), player_shots=getattr(res, "player_shots", None), source=res.source,
        )
        for cand in cands:
            row = _cand_row(rec, cand, date, method, picks)
            err = row.pop("_grade_error")
            line = row.pop("_line")
            outcome: Any = None
            reason = err
            flip = False
            if err and not cand.get("contract_market_type"):
                d = derive_grader_type(cand)
                if d:
                    row["market_type"], flip = d[0], d[1]
                    err = reason = None
            if not err:
                g = grading.grade_leg(row["market_type"], mr, odds=row["odds"], line=line)
                book_why = None
                if g is None and str(row["market_type"]).startswith("sfpt_"):
                    # HFPTS legs have no exact contract type: settle from the booked market text,
                    # exactly as settle_daily's leg ledger does (never guessed).
                    g, book_why = book_as_grade.grade_book_as(cand.get("book_as"), mr, odds=row["odds"])
                if g is None:
                    reason = (book_why or grading.unsettled_reason(row["market_type"], mr, line)
                              or "unsettleable")
                else:
                    outcome = _OUTCOME_OF_LETTER.get(g.result_letter)
                    if flip:
                        outcome = _FLIP.get(outcome, outcome)
            cl = closing.get((str(eid), str(row["type_key"])))
            close_odds = _num(cl.get("odds_closing")) if cl else None
            seen = cl.get("seen_at") if cl else None
            source = "capture" if cl else None
            if close_odds is None and legacy_snapshots:
                q = sd.closing_quote_for_target(
                    {"eventId": eid, "home": rec.get("home"), "away": rec.get("away"),
                     "kickoffUtc": rec.get("kickoff_utc"), "marketType": row["market_type"]},
                    legacy_snapshots,
                )
                if q.odds is not None and q.usable:
                    close_odds, source = q.odds, "legacy_snapshot"
            row.update(
                closing_odds=close_odds, closing_seen_at=seen, closing_source=source,
                clv=clv_ratio(row["odds"], close_odds),
                movement=movement(row["odds_open"], close_odds), outcome=outcome,
                score=f"{res.home_goals}-{res.away_goals}", result_source=res.source,
                unsettleable_reason=reason,
            )
            # [§23] corner legs carry the subject, model mean and real count for the φ fit.
            subj = directive.corner_subject(cand)
            if subj:
                row["corner_subject"] = subj
                row["corner_lam"] = directive.corner_lambda(rec, cand)
                row["corner_y"] = directive.corner_actual(res.corners, cand)
            rows.append(row)
    summary = {
        "date": date, "fixtures": len(records), "candidates": n_cand,
        "rows": len(rows), "skipped_no_result": n_no_result,
        "fixtures_no_result": n_fx_no_result,
        "graded": sum(1 for r in rows if r["outcome"] in (1, 0)),
        "closing": sum(1 for r in rows if r["closing_odds"] is not None),
        "clv": sum(1 for r in rows if r["clv"] is not None),
    }
    return rows, summary


def _ident(r: dict) -> tuple:
    return (r.get("date"), r.get("eventId"), r.get("type_key"))


# [v6 0.1] Fields frozen at first sight: a later engine run for a past date must never rewrite them.
# Everything else (closing, clv, movement, outcome, score, result_source, unsettleable_reason,
# corner_*) is settlement data and is updated.
FROZEN_FIELDS = (
    "method_version", "cls", "market_id", "track", "market_type", "is_pick", "tier",
    "p_raw", "p_raw_by_family", "p", "p_vote", "fair", "fair_prop", "c", "ev", "ev_gate", "push",
    "odds", "selectable", "restricted", "groups", "h2h_applied", "h2h_p", "h2h_p_raw",
    "p_cond", "fair_cond", "p_uncond", "fair_uncond", "p_comb", "p_cal", "prob_scale", "engine_run",
)
_PROB_COMPARE = ("p", "fair", "odds", "p_comb", "p_cal", "c")


def _same(a: Any, b: Any) -> bool:
    fa, fb = _num(a), _num(b)
    if fa is None or fb is None:
        return fa is None and fb is None
    return abs(fa - fb) <= 1e-9


def _prob_differs(old: dict, new: dict) -> bool:
    """True when the incoming probabilities/price differ from the stored (first-seen) ones."""
    return any(k in old and not _same(old.get(k), new.get(k)) for k in _PROB_COMPARE)


def _merge(old: dict, new: dict) -> dict:
    """[v6 0.1] Settlement fields come from `new`; probabilities, price and engine_run stay as first
    seen (`old`). A rerun without a closing price or an outcome must not erase what an earlier run had."""
    out = dict(new)
    for k in FROZEN_FIELDS:
        if k in old:
            out[k] = old[k]
        else:
            out.pop(k, None)     # a legacy row has no such field: never mix in a later run's value
    for k in ("closing_odds", "closing_seen_at", "closing_source", "clv", "movement", "outcome", "score",
              "result_source"):
        if out.get(k) is None and old.get(k) is not None:
            out[k] = old[k]
    if out.get("odds_open") is None and old.get("odds_open") is not None:
        out["odds_open"] = old["odds_open"]
    if out.get("outcome") is not None:
        out["unsettleable_reason"] = None
    # the price is frozen at first sight, so CLV and movement are measured against the stored price
    if out.get("closing_odds") is not None:
        out["clv"] = clv_ratio(out.get("odds"), out["closing_odds"])
        out["movement"] = movement(out.get("odds_open"), out["closing_odds"])
    return out


def dedupe_cross_date(rows: list[dict]) -> list[dict]:
    """[v6 0.1] Reader-side de-duplication by (eventId, type_key): the same match can sit under two
    dates. Keep the row whose `date` equals the fixture's kickoff date (`kickoff_utc[:10]`) when
    present, else the later date. Pure; the store file is never rewritten. Order of first appearance
    of each key is kept."""
    best: dict[tuple, dict] = {}
    order: list[tuple] = []
    for r in rows:
        k = (r.get("eventId"), r.get("type_key"))
        cur = best.get(k)
        if cur is None:
            best[k] = r
            order.append(k)
            continue

        def rank(x: dict) -> tuple:
            ko = str(x.get("kickoff_utc") or "")[:10]
            return (1 if ko and x.get("date") == ko else 0, str(x.get("date") or ""))
        if rank(r) > rank(cur):
            best[k] = r
    return [best[k] for k in order]


def upsert_rows(new_rows: list[dict], path: Path = OUTCOMES_PATH) -> tuple[int, int]:
    """Idempotent upsert by (date, eventId, type_key) -> `(inserted, replaced)`.

    [v6 0.1] First-seen probabilities/price/engine_run are kept on re-upsert (see `FROZEN_FIELDS`);
    `upsert_rows_stats` also reports how many incoming rows differed from them."""
    s = upsert_rows_stats(new_rows, path)
    return s["inserted"], s["replaced"]


def upsert_rows_stats(new_rows: list[dict], path: Path = OUTCOMES_PATH) -> dict:
    """As `upsert_rows` but returns `{"inserted", "replaced", "prob_differs"}`; `prob_differs` counts
    existing rows whose incoming p/fair/odds/p_comb/p_cal/c differed from the stored first-seen values.

    The file is rewritten atomically (temp file + `os.replace`); line order is kept for
    existing rows and new rows are appended."""
    path = Path(path)
    prob_differs = 0
    fresh = {_ident(r): r for r in new_rows}
    kept: list[str] = []
    replaced = 0
    seen: set[tuple] = set()
    if path.exists():
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                s = line.strip()
                if not s:
                    continue
                try:
                    d = json.loads(s)
                except ValueError:
                    continue
                k = _ident(d)
                if k in fresh:
                    replaced += 1
                    seen.add(k)
                    if _prob_differs(d, fresh[k]):
                        prob_differs += 1
                    kept.append(json.dumps(_merge(d, fresh[k]), ensure_ascii=False))
                else:
                    kept.append(s)
    inserted = 0
    for k, r in fresh.items():
        if k not in seen:
            kept.append(json.dumps(r, ensure_ascii=False))
            inserted += 1
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
    os.replace(tmp, path)
    return {"inserted": inserted, "replaced": replaced, "prob_differs": prob_differs}


def load_outcomes(path: Path = OUTCOMES_PATH) -> list[dict]:
    return co.read_rows(Path(path))


def panel_rows(rows: list[dict]) -> list[dict]:
    """Outcome rows in the ledger vocabulary `panel.py` reads. Every row is kept (CLV does not
    depend on the result); `result` is W/L for 1/0, P/V/U for push/half results, None otherwise,
    so the probability scores use W/L only exactly as the delivered-picks panel does."""
    letter = {1: "W", 0: "L", "push": "P", "half_win": "V", "half_loss": "U"}
    out = []
    for r in rows:
        o = r.get("outcome")
        out.append({"date": r.get("date"), "result": None if isinstance(o, bool) else letter.get(o),
                    "p": r.get("p"), "fair": r.get("fair"), "odds": r.get("odds"),
                    "closing_odds": r.get("closing_odds"), "clv": r.get("clv")})
    return out
