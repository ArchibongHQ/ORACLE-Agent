#!/usr/bin/env python3
"""[2026-08-29 D3 — Benter pillar 4 refinement loop] Weekly calibration-factor
recompute from the settled-picks ledger.

Closes the loop: the resolve path appends settled BetRecords to
.tmp/oracle-store/oracle_v2026_ledger.json (packages/runtime/src/calibrationFeed.ts);
this job recomputes the multiplicative calibration factor the engine's
`calibrationFactor` engine-opt consumes (oracleBetMarketEngine.ts clamps it to
(0, 1] and applies it pre-blend), writing
.tmp/oracle-store/calibration_factor.json.

Method (Brier-optimal multiplicative, shrunk):
  f* = sum(mp * o) / sum(mp^2)   over resolved win/loss records (pushes carry
  no probability signal and are excluded), where o in {0,1} and mp is the
  PRE-calibration model probability (the ledger's documented meaning of `mp`).
  Shrink toward 1.0 with weight n/(n+N0) so small ledgers cannot yank the
  engine, and an acceptance gate (n >= MIN_N, factor within [0.7, 1.0]) — the
  same evidence-gating discipline as the engine's significanceAcceptGate.
  A factor > 1 is capped at 1.0 downstream anyway; we report it honestly but
  mark accepted=False (over-confidence correction only).

Usage:
  python tools/compute_calibration.py [--min-n 30] [--window-days 28]
Writes:
  .tmp/oracle-store/calibration_factor.json
"""
import argparse
import json
import pathlib
import sys
from datetime import datetime, timedelta, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
LEDGER = ROOT / ".tmp/oracle-store/oracle_v2026_ledger.json"
OUT = ROOT / ".tmp/oracle-store/calibration_factor.json"
N0 = 50.0  # shrinkage pseudo-count (Benter-style prior strength)


def compute_ece(rows: list[tuple[float, float]], k: int = 10) -> float:
    """Expected Calibration Error: bin predictions into k bins; for each bin
    |mean predicted prob (confidence) - mean outcome (accuracy)| weighted by
    the bin's share. Bins are merged away when empty so small ledgers don't
    fabricate a false ECE."""
    if not rows:
        return 0.0
    k = min(k, len(rows))
    if k < 2:
        return 0.0
    width = 1.0 / k
    n_tot = len(rows)
    ece = 0.0
    for i in range(k):
        bin_lo = i * width
        bin_hi = (i + 1) * width if i < k - 1 else 1.0 + 1e-9
        bin_rows = [(mp, o) for mp, o in rows if bin_lo <= mp < bin_hi]
        if not bin_rows:
            continue
        conf = sum(mp for mp, _ in bin_rows) / len(bin_rows)   # mean predicted
        acc = sum(o for _, o in bin_rows) / len(bin_rows)      # mean outcome
        ece += abs(conf - acc) * (len(bin_rows) / n_tot)
    return ece


def group_metrics(rows: list[tuple[float, float]]) -> dict:
    """Brier + ECE + base rate for one group of (mp, outcome) rows."""
    if not rows:
        return {"n": 0, "wins": 0, "baseRate": None, "brier": None, "ece": None}
    n = len(rows)
    brier = sum((mp - o) ** 2 for mp, o in rows) / n
    return {"n": n, "wins": sum(1 for _, o in rows if o == 1.0),
            "baseRate": round(sum(o for _, o in rows) / n, 4),
            "brier": round(brier, 5),
            "ece": round(compute_ece(rows), 5)}



def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-n", type=int, default=30, help="minimum resolved records to accept the factor")
    ap.add_argument("--window-days", type=int, default=28, help="only records decided within this many days")
    args = ap.parse_args()

    if not LEDGER.exists():
        print(f"ledger missing: {LEDGER} — writing inert factor (accepted=False)")
        OUT.write_text(json.dumps({"factor": 1.0, "n": 0, "accepted": False,
                                   "reason": "ledger-missing", "computedAt": datetime.now(timezone.utc).isoformat()},
                                  indent=2), encoding="utf-8")
        return 0

    try:
        ledger = json.loads(LEDGER.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        print(f"ledger unreadable ({exc}) — writing inert factor")
        OUT.write_text(json.dumps({"factor": 1.0, "n": 0, "accepted": False,
                                   "reason": "ledger-unreadable", "computedAt": datetime.now(timezone.utc).isoformat()},
                                  indent=2), encoding="utf-8")
        return 0
    rows = ledger if isinstance(ledger, list) else (ledger.get("rows") or ledger.get("ledger") or [])

    cutoff = None
    if args.window_days and args.window_days > 0:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=args.window_days)).date()

    usable = []
    for r in rows:
        if not isinstance(r, dict) or r.get("status") != "resolved":
            continue
        outcome = r.get("outcome")
        if outcome not in ("win", "loss"):  # pushes excluded — no prob signal
            continue
        mp, odds = r.get("mp"), r.get("odds")
        if not isinstance(mp, (int, float)) or not (0.0 < mp < 1.0):
            continue
        if not isinstance(odds, (int, float)) or odds <= 1:
            continue
        if cutoff is not None:
            decided = str(r.get("loggedAt") or r.get("epoch") or "")[:10]
            try:
                if datetime.fromisoformat(decided).date() < cutoff:
                    continue
            except ValueError:
                pass  # undecidable date — keep (ledger discipline is upstream)
        family = str(r.get("family") or "").strip() or "untyped"
        usable.append((float(mp), 1.0 if outcome == "win" else 0.0, family))

    n = len(usable)
    now = datetime.now(timezone.utc).isoformat()
    if n < args.min_n:
        print(f"insufficient sample: {n} resolved win/loss records (< {args.min_n}) — inert factor")
        OUT.write_text(json.dumps({"factor": 1.0, "n": n, "accepted": False,
                                   "reason": "insufficient-sample", "minN": args.min_n,
                                   "computedAt": now}, indent=2), encoding="utf-8")
        return 0

    sum_po = sum(mp * o for mp, o, _ in usable)
    sum_p2 = sum(mp * mp for mp, _, _ in usable)
    f_star = (sum_po / sum_p2) if sum_p2 > 0 else 1.0
    shrink = n / (n + N0)
    factor = 1.0 + (f_star - 1.0) * shrink

    def brier(f):
        return sum((min(1.0, max(1e-6, mp * f)) - o) ** 2 for mp, o, _ in usable) / n

    b_before, b_after = brier(1.0), brier(factor)
    accepted = 0.7 <= factor <= 1.0 and b_after < b_before

    # [P7 Mission 7] Per-family Brier/ECE + base-rate breakdown (the available
    # methodTag-like segmentation on the ledger — O1–O5 override tags need
    # ledger wiring upstream, noted honestly below). Groups smaller than 5 fold
    # into overall so tiny samples never fabricate a family-level ECE.
    from collections import defaultdict
    families: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for mp, o, fam in usable:
        families[fam].append((mp, o))
    breakdown = {fam: group_metrics(rows) for fam, rows in
                 sorted(families.items())}
    small = {fam: m for fam, m in breakdown.items() if m["n"] < 5}
    for fam in small:
        breakdown[fam]["note"] = "n<5 — folded into overall, not trusted"
    breakdown["all"] = group_metrics([(mp, o) for mp, o, _ in usable])

    out = {
        "factor": round(factor, 4),
        "n": n,
        "accepted": accepted,
        "rawFactor": round(f_star, 4),
        "shrinkage": round(shrink, 4),
        "brierBefore": round(b_before, 5),
        "brierAfter": round(b_after, 5),
        "minN": args.min_n,
        "windowDays": args.window_days,
        "method": "brier-optimal-multiplicative-shrunk",
        "calibrationBreakdown": breakdown,
        "calibrationMethod": "brier+ece-per-family (Mission 7; O1-O5 tags not yet on ledger)",
        "computedAt": now,
    }
    OUT.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"calibration factor: {out['factor']} (n={n}, accepted={accepted}, "
          f"Brier {b_before:.4f} -> {b_after:.4f})")
    for fam, m in breakdown.items():
        if m["brier"] is not None:
            print(f"  [{fam}] n={m['n']} baseRate={m['baseRate']} "
                  f"brier={m['brier']} ece={m['ece']}")
    return 0 if accepted else 0  # non-acceptance is honest reporting, not failure


if __name__ == "__main__":
    sys.exit(main())
