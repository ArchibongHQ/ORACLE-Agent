"""R2 xG-blend backtest — does putting the xG total inside the goal model help?

THE QUESTION. The engine prices a total-goals market off ``lambda.total`` and
separately reports ``goalGap = {directive, xg}`` — the goals model's total next
to the xG model's total. It does NOT blend them; the gap is report-only (owner
audit 2026-10-22, item R2). Blending changes every total-goals price on every
card, so it needs evidence, not taste.

THE MEASUREMENT. For every settled fixture the pipeline already holds:
  * ``.tmp/oracle_engine/method_<date>.json`` → per record ``lambda.total`` and
    ``goalGap.xg`` (the xG-based total, present only when the fixture has an xG
    source),
  * ``.tmp/learning/outcomes.jsonl`` → the realised ``score`` ("0-3").

For a grid of weights the blended mean is ``lam_w = (1-w)*lambda + w*xg``, and
two proper scoring rules judge it against the realised total:

  * ``ll``   — mean log-likelihood of the realised total under a Poisson at
    ``lam_w`` (a density forecast scores the whole distribution, not one line,
    so no line-selection bias),
  * ``ou25`` — mean log-loss of the binary Over/Under 2.5 at ``lam_w``,
  * ``brier`` and calibration (mean predicted vs hit rate) for reading.

Reported as deltas against ``w = 0`` (today's method). A weight only earns its
place if ``ll`` and ``ou25`` both improve on the SAME rows — a blend that wins
one rule and loses the other is noise.

Usage
    python -m tools.settlement.xg_blend_backtest --out .tmp/xg_blend.json
    python -m tools.settlement.xg_blend_backtest --dates 2026-10-18,2026-10-19
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
METHOD_DIR = ROOT / ".tmp" / "oracle_engine"
OUTCOMES = ROOT / ".tmp" / "learning" / "outcomes.jsonl"

#: The grid the owner asked about: 0.0 is today's method, 1.0 is pure xG.
DEFAULT_WEIGHTS = (0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.75, 1.0)
#: Below this a Poisson total is effectively degenerate at the top of the grid.
_MIN_LAM = 0.05
#: Rows needed before a blend weight may be PROMOTED (not merely measured). The
#: same bar the recalibration/Benter fits use (`outcomes_min_n`): a weight that
#: wins on 200 fixtures is a hint, not evidence. Under it the harness reports the
#: number and the method keeps the xG gap report-only.
MIN_ROWS_FOR_PROMOTION = 1500


def parse_score(score) -> tuple[int, int] | None:
    """``"0-3"`` → ``(0, 3)``; anything else → None (never raises).

    The outcomes store writes the score as the feed's ``"home-away"`` string.
    A postponed/abandoned row carries a non-score there, and inventing 0-0 for
    it would silently train the model on a match that never happened.
    """
    if not isinstance(score, str):
        return None
    parts = score.strip().split("-")
    if len(parts) != 2:
        return None
    try:
        h, a = int(parts[0]), int(parts[1])
    except (TypeError, ValueError):
        return None
    if h < 0 or a < 0:
        return None
    return h, a


def _f(v) -> float | None:
    try:
        out = float(v)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def poisson_pmf(k: int, lam: float) -> float:
    """P(X = k) for a Poisson mean; 0 for k < 0. Never raises."""
    if k < 0:
        return 0.0
    lam = max(float(lam), 1e-9)
    try:
        return math.exp(-lam + k * math.log(lam) - math.lgamma(k + 1))
    except ValueError:
        return 0.0


def over_p(lam: float, line: float = 2.5) -> float:
    """P(total > line) under a Poisson mean. Half-lines only (no push)."""
    lam = max(float(lam), 1e-9)
    k_max = int(math.floor(line))
    return max(0.0, 1.0 - sum(poisson_pmf(k, lam) for k in range(0, k_max + 1)))


def blend(lam: float, xg: float, w: float) -> float:
    """``(1-w)*lam + w*xg``, floored so a degenerate xG total cannot zero a rate."""
    return max(_MIN_LAM, (1.0 - float(w)) * float(lam) + float(w) * float(xg))

def load_rows(dates: list[str] | None = None) -> list[dict]:
    """Join the method files to the settled outcomes on ``(date, eventId)``.

    One row per settled fixture that carries BOTH a directive total and an xG
    total; a fixture without xG cannot answer the question and is dropped (the
    drop counts are kept in ``SKIPPED`` so ``run`` can report them, and the
    sample is never quietly narrowed).
    """
    goals: dict[tuple[str, str], tuple[int, int]] = {}
    if OUTCOMES.exists():
        with OUTCOMES.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                sc = parse_score(row.get("score"))
                if sc is None:
                    continue
                key = (str(row.get("date") or ""), str(row.get("eventId") or ""))
                if not key[1]:
                    continue
                goals[key] = sc
    wanted = set(dates) if dates else None
    rows: list[dict] = []
    skipped = {"no_method_file": 0, "no_lambda": 0, "no_xg": 0, "no_goal": 0}
    for path in sorted(METHOD_DIR.glob("method_*.json")):
        date = path.stem.split("_", 1)[1]
        if wanted is not None and date not in wanted:
            continue
        xg_by_event = _sidecar_xg(date)
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            skipped["no_method_file"] += 1
            continue
        for rec in doc.get("records") or []:
            if not isinstance(rec, dict):
                continue
            eid = str(rec.get("eventId") or "")
            if not eid:
                continue
            lam = _f((rec.get("lambda") or {}).get("total"))
            if lam is None:
                skipped["no_lambda"] += 1
                continue
            # Prefer the record's own xG total (`goalGap.xg`, stamped since
            # 2026-10-22); older method files predate that field, so fall back
            # to the archived sidecar the run was built from — the same rule the
            # engine uses (`recommendations.xg_total_from_sidecar`). `xg_src` is
            # the provider pair the run recorded; `xg_from` says WHICH of the two
            # carried the number, because a blend weight measured mostly off
            # sidecars is a different claim from one measured off the live field.
            xg = _f((rec.get("goalGap") or {}).get("xg"))
            from_field = "goalGap" if xg is not None else "sidecar"
            if xg is None:
                xg = _f(xg_by_event.get(eid))
            if xg is None:
                skipped["no_xg"] += 1
                continue
            sc = goals.get((date, eid))
            if sc is None:
                skipped["no_goal"] += 1
                continue
            rows.append(dict(date=date, eventId=eid, lam=lam, xg=xg,
                             goals=sc[0] + sc[1], xg_src=rec.get("xg_src"),
                             xg_from=from_field))
    SKIPPED.clear()
    SKIPPED.update(skipped)
    return rows


def _sidecar_xg(date: str) -> dict[str, float]:
    """``{eventId: xG total}`` from the archived sidecar of ``date``.

    The xG total is a property of the fixture, not of the board, so the sidecar
    is the right source — and it is the source the engine itself reads
    (`recommendations.xg_total_from_sidecar`). A missing archive yields ``{}``
    (the day then contributes nothing, counted under ``no_xg``).
    """
    path = ROOT / ".tmp" / "fixtures" / "archive" / f"sportybet_{date}.json.gz"
    if not path.exists():
        return {}
    try:
        import gzip

        doc = json.loads(gzip.open(path, "rb").read().decode("utf-8"))
    except (OSError, ValueError):
        return {}
    try:
        from tools.oracle_engine.recommendations import xg_total_from_sidecar
    except Exception:  # noqa: BLE001 - the backtest must run without the engine
        return {}
    out: dict[str, float] = {}
    for ev in doc.get("events") or []:
        if not isinstance(ev, dict):
            continue
        eid = str(ev.get("eventId") or "")
        if not eid:
            continue
        tot = _f(xg_total_from_sidecar(ev))
        if tot is not None:
            out[eid] = tot
    return out


#: Drop counts of the last ``load_rows`` call (module-level so ``run`` can report
#: them without changing the return shape every caller would unpack).
SKIPPED: dict[str, int] = {}


def score(rows: list[dict], w: float, line: float = 2.5) -> dict:
    """Score one blend weight: density log-loss, Over/Under log-loss, Brier."""
    n = 0
    ll = 0.0
    ou = 0.0
    brier = 0.0
    p_sum = 0.0
    hits = 0
    for r in rows:
        lam = blend(r["lam"], r["xg"], w)
        total = int(r["goals"])
        ll += math.log(max(poisson_pmf(total, lam), 1e-12))
        p_over = over_p(lam, line)
        won = 1 if total > line else 0
        p_win = p_over if won else 1.0 - p_over
        ou += math.log(max(min(p_win, 1 - 1e-12), 1e-12))
        brier += (p_over - won) ** 2
        p_sum += p_over
        hits += won
        n += 1
    if not n:
        return dict(w=w, n=0, ll=None, ou25=None, brier=None, mean_p=None, hit_rate=None)
    return dict(w=w, n=n, ll=ll / n, ou25=ou / n, brier=brier / n,
                mean_p=p_sum / n, hit_rate=hits / n)


def run(dates: list[str] | None = None, weights=DEFAULT_WEIGHTS, line: float = 2.5) -> dict:
    """The whole backtest: rows, one score per weight, and the deltas vs w=0."""
    rows = load_rows(dates)
    table = [score(rows, w, line) for w in weights]
    base = table[0] if table else None
    for row in table[1:]:
        if base and base["ll"] is not None and row["ll"] is not None:
            row["d_ll"] = row["ll"] - base["ll"]
            row["d_ou25"] = row["ou25"] - base["ou25"]
    out = dict(dates=sorted({r["date"] for r in rows}),
               rows=len(rows),
               skipped=dict(SKIPPED),
               xg_sources=sorted({str(r.get("xg_src") or "?") for r in rows}),
               xg_from={k: sum(1 for r in rows if r.get("xg_from") == k)
                        for k in ("goalGap", "sidecar")},
               line=line, table=table)
    # The verdict is deliberately narrow: a weight must win BOTH rules.
    winners = [r for r in table[1:]
               if r.get("d_ll") is not None and r["d_ll"] > 0 and r.get("d_ou25") is not None
               and r["d_ou25"] > 0]
    best = max(winners, key=lambda r: r["d_ll"]) if winners else None
    out["best_w"] = best["w"] if best else None
    out["promotable"] = bool(best and len(rows) >= MIN_ROWS_FOR_PROMOTION)
    if best and not out["promotable"]:
        out["verdict"] = ("w=%.2f wins both rules on %d rows (d_ll %+.5f, d_ou25 %+.5f) — "
                          "BELOW the %d-row promotion bar, so this is a measurement, not a "
                          "mandate: keep the xG total report-only and keep measuring"
                          % (best["w"], len(rows), best["d_ll"], best["d_ou25"],
                             MIN_ROWS_FOR_PROMOTION))
    elif best:
        out["verdict"] = ("blend helps at w=%.2f (d_ll %+.5f, d_ou25 %+.5f) over %d rows — "
                          "promotion-grade; a contract change still needs the checklist"
                          % (best["w"], best["d_ll"], best["d_ou25"], len(rows)))
    else:
        out["verdict"] = ("no weight beats w=0 on both rules — the xG total does not earn a "
                          "place in the goal model on this sample; keep it report-only")
    return out


def to_markdown(res: dict) -> str:
    """The table an audit reads: one row per weight, deltas against w=0."""
    head = ("| w | n | log-loss(total) | d | OU2.5 log-loss | d | Brier | mean p | hit |\n"
            "|---|---|---|---|---|---|---|---|---|\n")
    rows = []
    for r in res["table"]:
        if not r["n"]:
            rows.append(f"| {r['w']:.2f} | 0 | – | – | – | – | – | – | – |")
            continue
        rows.append("| {w:.2f} | {n} | {ll:.5f} | {dl} | {ou:.5f} | {do} | {b:.5f} | {mp:.4f} | {hr:.3f} |".format(
            w=r["w"], n=r["n"], ll=r["ll"],
            dl=("–" if "d_ll" not in r else f"{r['d_ll']:+.5f}"),
            ou=r["ou25"], do=("–" if "d_ou25" not in r else f"{r['d_ou25']:+.5f}"),
            b=r["brier"], mp=r["mean_p"], hr=r["hit_rate"]))
    return head + "\n".join(rows) + f"\n\n**{res['verdict']}**\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dates", default="", help="comma-separated YYYY-MM-DD (default: every method file)")
    ap.add_argument("--line", type=float, default=2.5)
    ap.add_argument("--out", default="", help="write the JSON result here")
    a = ap.parse_args(argv)
    dates = [d.strip() for d in a.dates.split(",") if d.strip()] or None
    res = run(dates, line=a.line)
    print(to_markdown(res))
    print(f"rows {res['rows']} across {len(res['dates'])} day(s); "
          f"xG carried by {res['xg_from']['goalGap']} goalGap field(s) / "
          f"{res['xg_from']['sidecar']} sidecar(s); "
          f"providers: {', '.join(res['xg_sources']) or 'none'}; skipped {res['skipped']}")
    if a.out:
        Path(a.out).write_text(json.dumps(res, indent=2), encoding="utf-8")
        print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

