"""Derive the STRONGLY bar (overall-score AND model-prob conjunction) from the
settlement ledger.

Honest limitation, stated in the output: ledger rows carry NO overallScore
(`score` is the scoreline string), so the overall half is UNIDENTIFIED and
held at the 85 fallback. The prob half is grid-calibrated over
(corr_min, prob_gt), argmax settled precision subject to n >= 10.
Emits "confidence": "low" when ledgerRows < 100 (36 rows cannot support a
robust threshold — displayed verbatim on the report).

Usage: python tools/calibrate_strong_bar.py --out docs/strong_bar_calibration.json
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / "tools" / "oracle_audit" / "data" / "settlement_2026-09-29.json"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "docs" / "strong_bar_calibration.json"))
    args = ap.parse_args()

    rows = json.loads(LEDGER.read_text(encoding="utf-8"))
    settled = [r for r in rows if r.get("result") in ("W", "L")]
    best = None
    for c_min in (4, 5, 6):
        for p_gt in (0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85):
            sel = [
                r
                for r in settled
                if (r.get("corr") or 0) >= c_min and (r.get("model_prob") or 0) > p_gt
            ]
            n = len(sel)
            if n < 10:
                continue
            w = sum(1 for r in sel if r["result"] == "W")
            prec = w / n
            if best is None or (prec, n) > (best["precision"], best["n"]):
                best = {
                    "prob_gt": p_gt,
                    "corr_min": c_min,
                    "n": n,
                    "wins": w,
                    "losses": n - w,
                    "precision": round(prec, 4),
                }
    if best is None:
        best = {"prob_gt": 0.65, "corr_min": 5, "n": 0, "wins": 0, "losses": 0,
                "precision": 0.0, "note": "no (corr, prob) pair reached n>=10 — fallback held"}
    out = {
        "overall_gt": 85,
        "overall_basis": "held at fallback — ledger rows carry no overallScore (score is the scoreline string)",
        **best,
        "ledgerRows": len(settled),
        "confidence": "low" if len(settled) < 100 else "medium",
        "derivedAt": datetime.now(timezone.utc).isoformat(),
        "method": "grid argmax settled precision subject to n>=10 over (corr_min, prob_gt); overall half unidentified",
    }
    Path(args.out).write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
