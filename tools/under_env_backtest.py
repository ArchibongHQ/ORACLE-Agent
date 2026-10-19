"""§23.15 re-check: replay the LOW_ENV Under rule on a graded Under-candidate CSV.

Plain English: ORACLE's Under 3.5 / Under 4.5 picks used to come from games
where the model's goal estimate sat furthest below the bookmaker's, not from
genuinely low-scoring games. §23.15 (METHOD_VERSION 2026-10-19.2) refuses an
Under 3.5/4.5 leg unless the market itself rates it highly (fair >= fair_min)
AND both the Season and the Recent5 goal estimates are low (lh + la <=
family_total_max). This script re-applies that rule, with the thresholds read
from ``contract/method_params.json`` (``sop.under_env``), to a CSV of graded
Under candidates and prints baseline vs rule on a chronological train/test
split, so the evidence quoted in docs/method/ORACLE_METHOD.md §23.15 can be
reproduced and re-checked once >= 150 more Under legs have settled.

CSV columns read (one row per scored Under candidate, the 2026-10-18 probe's
``under_rows.csv`` layout): ``day``, ``market_id``, ``fair``, ``odds``,
``p_vote`` / ``p_raw`` / ``p``, ``is_pick``, ``on_board``, ``in_slip``,
``fam_Season_tot``, ``fam_Recent5_tot``, ``total``, ``win``, ``pnl``.

Usage::

    py -3 tools/under_env_backtest.py --csv path/to/under_rows.csv [--split-day 16]

Read-only: prints a table, writes nothing.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IDS = ("ou_u35", "ou_u45")


def _f(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x else None


def _b(v) -> bool:
    return str(v).strip().lower() in ("true", "1", "yes")


def load_rows(path: str) -> list[dict]:
    """Graded live Under 3.5/4.5 rows with a price, a fair and a vote probability."""
    out = []
    with open(path, encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            if r.get("market_id") not in IDS:
                continue
            win, fair, odds = _f(r.get("win")), _f(r.get("fair")), _f(r.get("odds"))
            if win is None or not fair or not odds:
                continue
            pv = next((x for x in (_f(r.get("p_vote")), _f(r.get("p_raw")), _f(r.get("p"))) if x is not None), None)
            if pv is None:
                continue
            out.append(dict(day=int(float(r["day"])), market_id=r["market_id"], fair=fair, odds=odds, win=int(win),
                            pnl=_f(r.get("pnl")), total=_f(r.get("total")),
                            season=_f(r.get("fam_Season_tot")), recent5=_f(r.get("fam_Recent5_tot")),
                            shipped=_b(r.get("is_pick")) or _b(r.get("on_board")) or _b(r.get("in_slip"))))
    return out


def low_env_ok(r: dict, cfg: dict) -> bool:
    """The §23.15 LOW_ENV rule (boundaries pass; a missing family fails)."""
    mid = r["market_id"]
    if r["fair"] < float(cfg["fair_min"][mid]):
        return False
    lim = float(cfg["family_total_max"][mid])
    return r["season"] is not None and r["recent5"] is not None and r["season"] <= lim and r["recent5"] <= lim


def metrics(rows: list[dict]) -> dict:
    n = len(rows)
    if not n:
        return dict(n=0)
    pnl = [r["pnl"] for r in rows if r["pnl"] is not None]
    k = {"ou_u35": 3, "ou_u45": 4}
    heavy = sum(1 for r in rows if r["total"] is not None and r["total"] >= k[r["market_id"]] + 1)
    return dict(n=n, hit=round(sum(r["win"] for r in rows) / n, 3),
                fair=round(sum(r["fair"] for r in rows) / n, 3),
                roi=round(sum(pnl) / len(pnl), 3) if pnl else None, heavy_losses=heavy)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--csv", required=True)
    ap.add_argument("--split-day", type=int, default=16, help="train = day <= this, test = later days")
    ap.add_argument("--params", default=str(ROOT / "contract" / "method_params.json"))
    a = ap.parse_args(argv)
    cfg = json.loads(Path(a.params).read_text(encoding="utf-8"))["sop"]["under_env"]
    rows = load_rows(a.csv)
    print(f"thresholds: fair_min={cfg['fair_min']} family_total_max={cfg['family_total_max']}")
    for uni in ("shipped", "all"):
        for name, S in ((f"train<={a.split_day}", [r for r in rows if r["day"] <= a.split_day]),
                        (f"test>{a.split_day}", [r for r in rows if r["day"] > a.split_day])):
            base = [r for r in S if uni == "all" or r["shipped"]]
            kept = [r for r in base if low_env_ok(r, cfg)]
            print(f"{uni:8s} {name:10s} baseline {metrics(base)}")
            print(f"{uni:8s} {name:10s} LOW_ENV  {metrics(kept)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
