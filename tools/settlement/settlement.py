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
# The live ledger (`settle_daily.py --ledger-out`) still lives at its historical
# path under tools/oracle_audit/ (audit_run.py reads it there too); moving it is a
# data move owed before that fork is deleted, not part of this code move.
FILES = [ROOT / "data" / "settlement_2026-09-29.json",
         ROOT.parent / "oracle_audit" / "oracle_settlement.json"]


def load_rows() -> list[dict]:
    rows: list[dict] = []
    for f in FILES:
        try:
            rows.extend(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return rows


def settled(rows: list[dict] | None = None) -> list[dict]:
    return [r for r in (rows if rows is not None else load_rows())
            if r.get("result") in ("W", "L")]


def summary(rows: list[dict] | None = None) -> dict:
    s = settled(rows)
    w = sum(1 for r in s if r["result"] == "W")
    n = len(s)
    net = round(sum((r["odds_publish"] - 1) if r["result"] == "W" else -1.0 for r in s), 2)
    return {"n": n, "w": w, "hit": round(w / n, 4) if n else 0.0,
            "net": net, "roi": round(net / n, 4) if n else 0.0}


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


def report() -> str:
    rows = load_rows()
    L = ["# Settlement report", ""]
    s = summary(rows)
    L.append(f"Overall: {s['w']}/{s['n']} hit={s['hit'] * 100:.1f}% net={s['net']} roi={s['roi'] * 100:.1f}%")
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
