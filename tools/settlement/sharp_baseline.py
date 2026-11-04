"""[2026-11-04 Step 0b] Sharp-price baseline for the HFPTS selection engine.

PLAIN ENGLISH
-------------
Before tightening the engine, measure whether its picks beat a sharp price:

* closing-line value (CLV) = did we take a better price than the final pre-kickoff one
  (`odds_taken / closing_odds - 1`; shows skill faster than win/loss);
* hit rate (pushes / half results excluded and counted separately);
* Brier score of the model probability (`p_comb`) and of the market's de-vigged probability
  (`p_mkt`) on the same legs; Brier skill = `1 - Brier(model) / Brier(market)`.
  Positive = the model predicts the result better than the market price does.

One row per slip leg (`method_<date>.json` -> `slips[KIND][i]`, only legs carrying the engine's
`sfpt` packet). Results come from `learning` outcome rows (`outcomes.jsonl`, written by
`settle_daily --learning`); closing prices from `closing_odds` captures
(`.tmp/closing_odds/<date>.jsonl`), falling back to the outcome row's own closing price.
MISSING IS NEVER GUESSED: no closing price -> `closing_odds` / `clv` are null; no result -> `hit`
is null.

    python -m tools.settlement.sharp_baseline --from 2026-10-28 --to 2026-11-03 --out <dir>
"""
from __future__ import annotations

import argparse
import json
import math
import shlex
import sys
from datetime import date as _date, timedelta
from pathlib import Path
from typing import Any, Iterable, Optional

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.settlement import clv as clvmod  # noqa: E402
from tools.settlement import closing_odds as co  # noqa: E402

DEFAULT_ENGINE_DIR = ROOT / ".tmp" / "oracle_engine"
DEFAULT_OUTCOMES = ROOT / ".tmp" / "learning" / "outcomes.jsonl"
DEFAULT_CLOSING_DIR = ROOT / ".tmp" / "closing_odds"

MIN_N = 30  # below this a split is noise and the report says so loudly

SLIP_ORDER = ["TOP39", "ELITE_BANKERS", "BTTS_GG", "GOALS_ONLY", "CORNERS_OVER", "HALVES", "RESULTS",
              "RANDOM_25", "MORNING_KO", "EVENING_KO"]

#: (label, lo inclusive, hi exclusive) on `ev` as a fraction.
EV_BUCKETS: list[tuple[str, float, float]] = [
    ("< -6%", -math.inf, -0.06),
    ("-6% .. -3.5%", -0.06, -0.035),
    ("-3.5% .. -1%", -0.035, -0.01),
    ("-1% .. 0%", -0.01, 0.0),
    ("0% .. +3%", 0.0, 0.03),
    ("> +3%", 0.03, math.inf),
]


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def ev_bucket(ev: Optional[float]) -> Optional[str]:
    if ev is None:
        return None
    for label, lo, hi in EV_BUCKETS:
        if lo <= ev < hi:
            return label
    return None


def fair_odds_of(sf: dict) -> Optional[float]:
    """The packet's `fair_odds`, else recomputed `(1 - push) / p_win` (a push returns the stake,
    so the break-even price on the non-push mass is `(1 - push) / p_win`)."""
    f = _num(sf.get("fair_odds"))
    if f is not None and f > 1.0:
        return f
    pw = _num(sf.get("p_win"))
    if pw is None:
        pw = _num(sf.get("p_comb"))
    if pw is None or pw <= 0.0:
        return None
    push = _num(sf.get("push")) or 0.0
    return (1.0 - push) / pw


def _hit(outcome: Any) -> tuple[Optional[int], Optional[str]]:
    """`(hit 1/0/None, result label)`; a push or half result is void for hit/Brier purposes."""
    if isinstance(outcome, bool) or outcome is None:
        return None, None
    if outcome in (1, 1.0):
        return 1, "win"
    if outcome in (0, 0.0):
        return 0, "loss"
    return None, str(outcome)


def load_method(path: Path) -> Optional[dict]:
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def outcome_index(rows: Iterable[dict]) -> dict[tuple[str, str, str], dict]:
    return {(str(r.get("date")), str(r.get("eventId")), str(r.get("type_key"))): r for r in rows}


def build_rows(
    method: dict,
    date: str,
    *,
    outcomes: Optional[dict[tuple[str, str, str], dict]] = None,
    closing_rows: Optional[list[dict]] = None,
) -> tuple[list[dict], dict]:
    """`(rows, stats)` for one board date: one row per HFPTS slip leg."""
    outcomes = outcomes or {}
    closing = co.latest_closing(closing_rows or [])
    rows: list[dict] = []
    skipped_non_hfpts = 0
    for slip, legs in (method.get("slips") or {}).items():
        if not isinstance(legs, list):
            continue
        for leg in legs:
            if not isinstance(leg, dict):
                continue
            sf = leg.get("sfpt")
            if not isinstance(sf, dict):
                skipped_non_hfpts += 1
                continue
            eid, tk = str(leg.get("eventId")), str(leg.get("type_key"))
            orow = outcomes.get((date, eid, tk)) or {}
            taken = _num(leg.get("odds"))
            cl = closing.get((eid, tk))
            close = _num(cl.get("odds_closing")) if cl else None
            source = "capture" if close is not None else None
            if close is None:
                oc = _num(orow.get("closing_odds"))
                if oc is not None and oc > 1.0:
                    close, source = oc, str(orow.get("closing_source") or "outcome_row")
            clv = clvmod.clv_linear(taken, close)
            hit, result = _hit(orow.get("outcome"))
            rows.append({
                "date": date,
                "slip": slip,
                "kind": "Core" if slip.endswith("_CORE") else "Full",
                "eventId": leg.get("eventId"),
                "type_key": leg.get("type_key"),
                "odds_taken": taken,
                "fair_odds": fair_odds_of(sf),
                "p_mkt": _num(sf.get("p_mkt")),
                "p_model": _num(sf.get("p_comb")),
                "ev": _num(sf.get("ev")),
                "closing_odds": close,
                "closing_source": source,
                "clv": None if clv is None else round(clv, 6),
                "hit": hit,
                "result": result,
                "graded": bool(orow) and orow.get("outcome") is not None,
            })
    return rows, {"date": date, "legs": len(rows), "skipped_non_hfpts": skipped_non_hfpts}


# ── aggregation ───────────────────────────────────────────────────────────────

def _brier(pairs: list[tuple[float, int]]) -> Optional[float]:
    return math.fsum((p - y) ** 2 for p, y in pairs) / len(pairs) if pairs else None


def summarise(rows: list[dict]) -> dict:
    """Headline numbers for one group of rows."""
    n = len(rows)
    graded = [r for r in rows if r["hit"] in (0, 1)]
    wins = sum(r["hit"] for r in graded)
    void = sum(1 for r in rows if r["graded"] and r["hit"] is None)
    clvs = [r["clv"] for r in rows if r["clv"] is not None]
    evs = [r["ev"] for r in rows if r["ev"] is not None]
    both = [r for r in graded if r["p_model"] is not None and r["p_mkt"] is not None]
    bm = _brier([(r["p_model"], r["hit"]) for r in both])
    bk = _brier([(r["p_mkt"], r["hit"]) for r in both])
    skill = None if bm is None or not bk else 1.0 - bm / bk
    return {
        "legs": n,
        "graded": len(graded),
        "void": void,
        "hit_rate": wins / len(graded) if graded else None,
        "clv_n": len(clvs),
        "clv_coverage": len(clvs) / n if n else None,
        "mean_clv": math.fsum(clvs) / len(clvs) if clvs else None,
        "mean_ev": math.fsum(evs) / len(evs) if evs else None,
        "brier_n": len(both),
        "brier_model": bm,
        "brier_market": bk,
        "brier_skill": skill,
        "mean_p_model": math.fsum(r["p_model"] for r in both) / len(both) if both else None,
        "mean_p_mkt": math.fsum(r["p_mkt"] for r in both) / len(both) if both else None,
    }


def dedupe_legs(rows: list[dict]) -> list[dict]:
    """One row per physical leg: the same selection sits in several slips (Full, Core, themed)."""
    seen: set[tuple] = set()
    out = []
    for r in rows:
        k = (r["date"], r["eventId"], r["type_key"])
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


def split(rows: list[dict]) -> dict:
    uniq = dedupe_legs(rows)
    slips: dict[str, dict] = {}
    for name in sorted({r["slip"] for r in rows}, key=lambda s: (_slip_rank(s), s)):
        slips[name] = summarise([r for r in rows if r["slip"] == name])
    buckets = {
        label: summarise([r for r in uniq if ev_bucket(r["ev"]) == label]) for label, _, _ in EV_BUCKETS
    }
    return {"overall_unique": summarise(uniq), "slips": slips, "ev_buckets": buckets}


def _slip_rank(s: str) -> int:
    base = s[:-5] if s.endswith("_CORE") else s
    i = SLIP_ORDER.index(base) if base in SLIP_ORDER else len(SLIP_ORDER)
    return i * 2 + (1 if s.endswith("_CORE") else 0)


# ── report ────────────────────────────────────────────────────────────────────

def _pct(v: Optional[float], nd: int = 1, sign: bool = False) -> str:
    if v is None:
        return "n/a"
    return f"{v * 100:+.{nd}f}%" if sign else f"{v * 100:.{nd}f}%"


def _num_s(v: Optional[float], nd: int = 4, sign: bool = False) -> str:
    if v is None:
        return "n/a"
    return f"{v:+.{nd}f}" if sign else f"{v:.{nd}f}"


def _table(groups: dict[str, dict], first: str) -> list[str]:
    out = [
        f"| {first} | legs | graded | void | hit rate | CLV n (cover) | mean CLV | mean EV | "
        "Brier model | Brier market | Brier skill | warn |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for name, s in groups.items():
        warn = ""
        if s["graded"] < MIN_N or s["brier_n"] < MIN_N:
            warn = f"**n<{MIN_N}: NOISE**"
        if s["clv_n"] < MIN_N:
            warn = (warn + " " if warn else "") + f"**CLV n<{MIN_N}**"
        out.append(
            f"| {name} | {s['legs']} | {s['graded']} | {s['void']} | {_pct(s['hit_rate'])} | "
            f"{s['clv_n']} ({_pct(s['clv_coverage'], 0)}) | {_pct(s['mean_clv'], 2, True)} | "
            f"{_pct(s['mean_ev'], 2, True)} | {_num_s(s['brier_model'])} | {_num_s(s['brier_market'])} | "
            f"{_num_s(s['brier_skill'], 4, True)} | {warn} |"
        )
    return out


def render_report(rows: list[dict], gaps: dict, args_line: str, date_from: str, date_to: str) -> str:
    sp = split(rows)
    o = sp["overall_unique"]
    L = [
        f"# HFPTS sharp-price baseline, {date_from} .. {date_to}",
        "",
        "Generated by `tools/settlement/sharp_baseline.py`. Command:",
        "",
        f"    {args_line}",
        "",
        "## What this measures (plain English)",
        "",
        "- **CLV** (closing-line value) = `odds_taken / closing_odds - 1`. Positive = we got a better price than "
        "the last pre-kickoff price. It needs no result, so it shows skill faster than win/loss.",
        "- **Hit rate** = wins / (wins + losses). Pushes and half results are void and excluded (counted in "
        "`void`).",
        "- **Brier** = mean squared gap between the stated probability and the 0/1 result (lower is better). "
        "`p_model` is the engine's combined probability; `p_market` is the de-vigged market probability "
        "(the engine's `p_mkt`), scored on the same legs.",
        "- **Brier skill** = `1 - Brier(model) / Brier(market)`. Positive = the engine predicts better than the "
        "bookmaker price; zero or negative = no edge over the market.",
        f"- Any split with fewer than {MIN_N} graded legs is noise; it is flagged in the `warn` column. "
        "Overall and EV-bucket numbers count each physical leg once (a selection sitting in several slips is "
        "not double counted); per-slip rows count a leg in every slip it appears in, so slips overlap.",
        "",
        "## Data gaps (read before trusting any number)",
        "",
    ]
    for line in gaps["lines"]:
        L.append(f"- {line}")
    L += ["", "## Overall (unique legs)", ""]
    L += _table({"all HFPTS legs": o}, "group")
    L += ["", "## By EV bucket (unique legs)", ""]
    L += _table(sp["ev_buckets"], "EV bucket")
    L += ["", "## By slip (legs overlap between slips)", ""]
    L += _table(sp["slips"], "slip")
    L += ["", "## By day (unique legs)", ""]
    days = sorted({r["date"] for r in rows})
    L += _table({d: summarise(dedupe_legs([r for r in rows if r["date"] == d])) for d in days}, "date")
    return "\n".join(L) + "\n"


# ── CLI ───────────────────────────────────────────────────────────────────────

def _dates(a: str, b: str) -> list[str]:
    d0, d1 = _date.fromisoformat(a), _date.fromisoformat(b)
    return [(d0 + timedelta(days=i)).isoformat() for i in range((d1 - d0).days + 1)]


def regrade(method: dict, date: str, results_file: Path, closing_rows: list[dict]) -> dict:
    """Outcome index re-graded NOW from a recorded-results file with `learning.build_rows` (which
    settles `sfpt_*` legs from `book_as`). Used instead of the stored outcomes file, which may have
    been written before that fallback existed."""
    from tools.settlement import learning  # noqa: PLC0415

    doc = json.loads(Path(results_file).read_text(encoding="utf-8"))
    rows, _ = learning.build_rows(method, date, recorded=doc, closing_rows=closing_rows)
    return outcome_index(rows)


def run(date_from: str, date_to: str, *, engine_dir: Path, outcomes_path: Path, closing_dir: Path,
        out_dir: Path, args_line: str = "", results_dir: Optional[Path] = None) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    oidx = outcome_index(co.read_rows(Path(outcomes_path)))
    all_rows: list[dict] = []
    lines: list[str] = []
    for d in _dates(date_from, date_to):
        mp = Path(engine_dir) / f"method_{d}.json"
        method = load_method(mp)
        if method is None:
            lines.append(f"{d}: no `method_{d}.json` in {engine_dir} - day skipped.")
            continue
        crows = co.read_rows(Path(closing_dir) / f"{d}.jsonl")
        day_idx = oidx
        rf = Path(results_dir) / f"results_{d}.json" if results_dir else None
        if rf is not None and rf.exists():
            day_idx = {**oidx, **regrade(method, d, rf, crows)}
        elif rf is not None:
            lines.append(f"{d}: no results file {rf.name}; falling back to the stored outcomes file.")
        rows, st = build_rows(method, d, outcomes=day_idx, closing_rows=crows)
        ver = method.get("METHOD_VERSION")
        if not rows:
            lines.append(f"{d}: method {ver} has no HFPTS (`sfpt`) legs ({st['skipped_non_hfpts']} slip legs "
                         "skipped as non-HFPTS, i.e. the previous engine) - day contributes nothing.")
            continue
        uniq = dedupe_legs(rows)
        g = sum(1 for r in uniq if r["hit"] in (0, 1))
        graded_any = sum(1 for r in uniq if r["graded"])
        c = sum(1 for r in uniq if r["closing_odds"] is not None)
        note = f"{d}: method {ver}, {len(rows)} slip legs / {len(uniq)} unique legs, graded 1/0 on {g}, " \
               f"any result on {graded_any}, closing price on {c}."
        if graded_any == 0:
            note += " **NO OUTCOMES for this day (not settled / no result source) - hit rate and Brier exclude it.**"
        elif c < len(uniq):
            note += f" {len(uniq) - c} legs have no closing price (clv left null, never guessed)."
        lines.append(note)
        all_rows.extend(rows)
    with (out_dir / "sharp_baseline_rows.jsonl").open("w", encoding="utf-8") as fh:
        for r in all_rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    report = render_report(all_rows, {"lines": lines}, args_line, date_from, date_to)
    (out_dir / "sharp_baseline_report.md").write_text(report, encoding="utf-8")
    return {"rows": len(all_rows), "split": split(all_rows), "gaps": lines}


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="HFPTS sharp-price baseline (CLV / hit rate / Brier skill)")
    ap.add_argument("--from", dest="date_from", required=True)
    ap.add_argument("--to", dest="date_to", required=True)
    ap.add_argument("--out", required=True, help="output directory")
    ap.add_argument("--engine-dir", default=str(DEFAULT_ENGINE_DIR), help="folder holding method_<date>.json")
    ap.add_argument("--outcomes", default=str(DEFAULT_OUTCOMES))
    ap.add_argument("--closing-dir", default=str(DEFAULT_CLOSING_DIR))
    ap.add_argument("--results-dir", default=None,
                    help="folder of results_<date>.json (recorded results); when a day's file exists the "
                         "outcomes are RE-GRADED from it instead of read from --outcomes")
    a = ap.parse_args(argv)
    line = "python -m tools.settlement.sharp_baseline " + " ".join(shlex.quote(x) for x in (argv if argv is not None else sys.argv[1:]))
    res = run(a.date_from, a.date_to, engine_dir=Path(a.engine_dir), outcomes_path=Path(a.outcomes),
              closing_dir=Path(a.closing_dir), out_dir=Path(a.out), args_line=line,
              results_dir=Path(a.results_dir) if a.results_dir else None)
    print(f"[sharp_baseline] {res['rows']} slip-leg rows -> {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
