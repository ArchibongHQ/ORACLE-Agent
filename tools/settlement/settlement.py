"""Settlement intelligence (v4.1 Phase 6): score ledgers, calibration bins,
suspension counts. Replaces ad-hoc per-run arithmetic.

Ledger row schema (both files):
  date, fixture|home+away, league, market(+marketId/selection),
  odds_publish, model_prob, devig_prob, ev, corr, result in {W,L,P,V,U},
  profit (W: odds-1, L: -1, P/V: 0, U: None), susp_key, closing_odds.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
#: The live engine ledger `oracle_indep_run.py` appends to, and the one
#: `tools/settlement/writeback.py` fills. It lives in gitignored `.tmp/`, so it is
#: absent on a fresh clone — `load_rows` tolerates that (below) rather than
#: failing, because a reporting module that raises when a scratch ledger is
#: missing is a reporting module nobody runs.
ENGINE_LEDGER = ROOT.parents[1] / ".tmp" / "oracle_engine" / "oracle_settlement.json"

#: The frozen 09-29 import adapter output, plus the settlement-output ledger
#: (`settle_daily.py --ledger-out`), plus the live engine ledger.
#:
#: [Phase 8] The engine ledger was MISSING from this list. That is the
#: third reason the 185-row ledger looked empty even to the reporter: it was
#: written to `.tmp/oracle_engine/` and read from `tools/settlement/data/`, so
#: no reader and no writer ever named the same file.
FILES = [ROOT / "data" / "settlement_2026-09-29.json",
         ROOT / "data" / "oracle_settlement.json",
         ENGINE_LEDGER]


def _rows_from(doc: object) -> list[dict]:
    """Rows out of either ledger shape: a bare array, or `{rows: [...]}`.

    `settle_daily.py --out` writes an object with a `rows` array beside its
    `summary`; `oracle_indep_run.py` writes a bare array. Accepting both is what
    lets one reader serve both ledgers.
    """
    if isinstance(doc, list):
        return [r for r in doc if isinstance(r, dict)]
    if isinstance(doc, dict):
        rows = doc.get("rows")
        if isinstance(rows, list):
            return [r for r in rows if isinstance(r, dict)]
    return []


def load_rows() -> list[dict]:
    rows: list[dict] = []
    for f in FILES:
        try:
            rows.extend(_rows_from(json.loads(f.read_text(encoding="utf-8"))))
        except (OSError, ValueError):
            continue
    return rows


def settled(rows: list[dict] | None = None) -> list[dict]:
    return [r for r in (rows if rows is not None else load_rows())
            if r.get("result") in ("W", "L")]


def _f(v: object) -> float | None:
    """float(v), or None. Never raises on a string/None/bool cell."""
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return f if f == f and abs(f) != float("inf") else None


def _row_pnl(r: dict) -> float | None:
    """A settled row's P&L, from the recorded value when there is one.

    [Phase 8] The recorded `pnl`/`profit` is preferred over re-deriving
    `(odds - 1)`, because the re-derivation cannot express a HALF outcome: a
    half-win `V` and a half-loss `U` are the whole reason `grading.py` exists,
    and the old flat formula scored both as a full loss. `settled()` already
    filters to W/L, so the flat path only runs where it is correct — but the
    recorded value is still preferred, because a future caller widening that
    filter must not silently mis-price the halves.
    """
    for key in ("pnl", "profit"):
        v = _f(r.get(key))
        if v is not None:
            return v
    odds = _f(r.get("odds_publish")) if r.get("odds_publish") is not None else _f(r.get("odds"))
    if odds is None:
        return None
    return (odds - 1.0) if str(r.get("result")) == "W" else -1.0


def summary(rows: list[dict] | None = None) -> dict:
    s = settled(rows)
    w = sum(1 for r in s if r["result"] == "W")
    n = len(s)
    pnls = [_row_pnl(r) for r in s]
    # Rows with no recoverable P&L are EXCLUDED from the net rather than counted
    # as zero, and the exclusion is published as `pnl_missing`. A win with no
    # captured price is an unknown P&L; scoring it 0 is how a broken feed hides
    # inside a green report.
    known = [p for p in pnls if p is not None]
    net = round(sum(known), 2)
    return {"n": n, "w": w, "hit": round(w / n, 4) if n else 0.0,
            "net": net, "roi": round(net / len(known), 4) if known else 0.0,
            "pnl_known": len(known), "pnl_missing": len(pnls) - len(known)}


def _band(r: dict) -> str:
    c = r.get("corr")
    try:
        c = int(c)
    except (TypeError, ValueError):
        return "?"
    return str(c)


def by_corr(rows: list[dict] | None = None) -> dict:
    s = settled(rows)
    groups: dict[str, list[dict]] = {}
    for r in s:
        groups.setdefault(_band(r), []).append(r)
    return {k: summary(v) for k, v in sorted(groups.items())}


def by_league(rows: list[dict] | None = None) -> dict:
    s = settled(rows)
    groups: dict[str, list[dict]] = {}
    for r in s:
        groups.setdefault(str(r.get("league") or "?"), []).append(r)
    return {k: summary(v) for k, v in sorted(groups.items())}


def by_market(rows: list[dict] | None = None) -> dict:
    def fam(r: dict) -> str:
        m = str(r.get("market") or r.get("selection") or "")
        u = m.upper()
        if "DNB" in u:
            return "DNB"
        if u.startswith("DC") or "DOUBLE CHANCE" in u:
            return "DC"
        if "FH " in u or "1H" in u or "FIRST" in u:
            return "FH"
        if "SH " in u or "2H" in u or "SECOND" in u:
            return "SH"
        if "BTTS" in u or "GG" in u:
            return "BTTS"
        if "OVER 1.5" in u:
            return "O1.5"
        if "OVER 2.5" in u:
            return "O2.5"
        if "OVER" in u:
            return "Other Over"
        return "Other"
    s = settled(rows)
    groups: dict[str, list[dict]] = {}
    for r in s:
        groups.setdefault(fam(r), []).append(r)
    return {k: summary(v) for k, v in sorted(groups.items())}


def calibration(rows: list[dict] | None = None, width: float = 0.10) -> list[dict]:
    """Bin settled picks by model_prob; compare mean claim vs actual rate."""
    s = [r for r in settled(rows) if r.get("model_prob") is not None]
    bins: dict[str, list[dict]] = {}
    for r in s:
        try:
            p = float(r["model_prob"])
        except (TypeError, ValueError):
            continue
        lo = int(p // width) * width
        bins.setdefault(f"{lo:.1f}-{lo + width:.1f}", []).append(r)
    out = []
    for k in sorted(bins):
        v = bins[k]
        w = sum(1 for r in v if r["result"] == "W")
        mp = sum(float(r["model_prob"]) for r in v) / len(v)
        out.append({"bin": k, "n": len(v), "mean_claim": round(mp, 3),
                    "actual": round(w / len(v), 3),
                    "gap_pp": round((mp - w / len(v)) * 100, 1)})
    return out


def susp_counts(rows: list[dict] | None = None) -> dict:
    counts: dict[str, int] = {}
    for r in settled(rows):
        k = r.get("susp_key") or ""
        counts[k] = counts.get(k, 0) + 1
    return counts


def by_odds_band(rows: list[dict] | None = None) -> dict:
    """[plan 1.8] Favourite-longshot check on ORACLE's OWN ledger (A3).

    Buckets settled picks by published odds and reports hit/ROI per band, so
    any band-discounting is calibrated against this book — never against
    William Hill/betbrain averages from the literature. Small-n bands are
    reported, not hidden; interpret them with the n beside them.
    """
    def band(r: dict) -> str:
        try:
            o = float(r.get("odds_publish"))
        except (TypeError, ValueError):
            return "?"
        if o < 1.5:
            return "<1.5"
        if o < 2.0:
            return "1.5-2.0"
        if o < 2.5:
            return "2.0-2.5"
        if o < 3.5:
            return "2.5-3.5"
        return "3.5+"
    s = settled(rows)
    groups: dict[str, list[dict]] = {}
    for r in s:
        groups.setdefault(band(r), []).append(r)
    order = ["<1.5", "1.5-2.0", "2.0-2.5", "2.5-3.5", "3.5+", "?"]
    return {k: summary(v) for k, v in sorted(groups.items(), key=lambda kv: order.index(kv[0]) if kv[0] in order else 99)}


def draw_bias(rows: list[dict] | None = None) -> dict:
    """[plan 1.8] Draw-bias check on ORACLE's own ledger (A3).

    Compares the mean model draw probability (where stamped) against the
    realised draw share among decided fixtures, plus the hit-rate of shipped
    draw-covering markets (DC/DNB). Positive gap = model overprices draws.
    """
    s = settled(rows)
    draws = [r for r in s if str(r.get("result")) == "D"]
    cover = [r for r in s if any(k in str(r.get("market") or "") for k in ("DC", "DOUBLE CHANCE", "DNB"))]
    probs = []
    for r in s:
        try:
            probs.append(float(r.get("draw_prob")))
        except (TypeError, ValueError):
            continue
    return {
        "n": len(s),
        "draw_share": round(len(draws) / len(s), 4) if s else 0.0,
        "mean_model_draw_prob": round(sum(probs) / len(probs), 4) if probs else None,
        "cover_n": len(cover),
        "cover_hit": round(sum(1 for r in cover if r.get("result") == "W") / len(cover), 4) if cover else None,
    }


def clv_summary(rows: list[dict] | None = None, **kw) -> dict:
    """Mean CLV over the settled rows — the log form, per `settlement.clv`.

    Re-exported here so a consumer that already imports this module for
    `summary`/`calibration` gets CLV from the same place rather than reaching
    for a second import path. `calibration()` and this function answer the same
    question from opposite ends: one asks "were the claims right", the other
    "were the prices good". Both are needed, because a model can be well
    calibrated and still take bad prices, and vice versa.
    """
    from tools.settlement import clv as _clv

    return _clv.mean_clv(settled(rows), **kw)


def report() -> str:
    rows = load_rows()
    L = ["# Settlement report", ""]
    s = summary(rows)
    L.append(f"Overall: {s['w']}/{s['n']} hit={s['hit'] * 100:.1f}% net={s['net']} roi={s['roi'] * 100:.1f}%")
    if s["pnl_missing"]:
        L.append(f"({s['pnl_missing']} settled rows carried no recoverable price and are "
                 f"excluded from net/roi, not scored as 0)")
    L.append("")
    L.append("## Closing-line value (log form)")
    c = clv_summary(rows)
    if c["n"]:
        L.append(f"- mean CLV {c['mean_pct']}% over n={c['n']} of {c['rows']} settled rows "
                 f"(median {c['median']:.4f}, sd {c['stdev']:.4f})")
    else:
        L.append("- unavailable: no settled row carried both a taken price and a closing price")
    L.append("")
    L.append("## By corr")
    for k, v in by_corr(rows).items():
        L.append(f"- corr {k}: {v['w']}/{v['n']} hit={v['hit'] * 100:.0f}% roi={v['roi'] * 100:.1f}%")
    L.append("## By league")
    for k, v in by_league(rows).items():
        L.append(f"- {k}: {v['w']}/{v['n']} roi={v['roi'] * 100:.1f}%")
    L.append("## By market family")
    for k, v in by_market(rows).items():
        L.append(f"- {k}: {v['w']}/{v['n']} roi={v['roi'] * 100:.1f}%")
    L.append("## Calibration (model_prob bins)")
    for b in calibration(rows):
        L.append(f"- {b['bin']}: n={b['n']} claim={b['mean_claim']} actual={b['actual']} gap={b['gap_pp']}pp")
    L.append("## By odds band (own-book favourite-longshot check)")
    for k, v in by_odds_band(rows).items():
        L.append(f"- {k}: {v['w']}/{v['n']} hit={v['hit'] * 100:.1f}% roi={v['roi'] * 100:.1f}%")
    db = draw_bias(rows)
    L.append(f"## Draw bias (own-book): share={db['draw_share'] * 100:.1f}% "
             f"model_draw={db['mean_model_draw_prob']} cover={db['cover_n']} "
             f"cover_hit={db['cover_hit']}")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    print(report())
