"""Crown-mode replay comparator (plan Phase 1.1/B1).

Runs support-mode and ev-mode crowns over RECORDED per-fixture candidate
sets and reports agreement + EV deltas. It does NOT reprice: input is a
directory of JSON files, each {"fixture": str, "candidates": [...]} with
candidate dicts carrying familyGroup/marketId/weightedSupport/edgePpShrunk/
score/bookOdds (the crown contract).

History note (honest): no archived Python candidate sets predate this tool,
so a 20-slate back-replay is impossible today. Accrual procedure (see
PROMOTION_CHECKLIST.md): archive each date's candidate pools alongside the
sidecar; replay when >=20 slate-dirs exist. Until then this runs on
whatever sets exist (empty dir => exit 0 "no data", never a fake verdict).

Usage:
  python tools/replay_crown.py --sets-dir .tmp/oracle_engine/replay_sets
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tools.oracle_engine import crown_fixture  # noqa: E402


def load_sets(sets_dir: Path) -> list[dict]:
    out = []
    if not sets_dir.is_dir():
        return out
    for p in sorted(sets_dir.glob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        items = d if isinstance(d, list) else d.get("fixtures", [])
        out.extend(x for x in items if isinstance(x, dict) and x.get("candidates"))
    return out


def run_mode(fixture_sets: list[dict], mode: str) -> dict:
    os.environ["ORACLE_CROWN_OBJECTIVE"] = mode
    champs = {}
    ev_sum, n = 0.0, 0
    for fs in fixture_sets:
        champ, members = crown_fixture([dict(c) for c in fs["candidates"]])
        champs[str(fs.get("fixture"))] = champ
        for m in members:
            try:
                ev_sum += float(m.get("evShrunk", m.get("ev", 0)) or 0)
                n += 1
            except (TypeError, ValueError):
                continue
    return {"champs": champs, "mean_ev": (ev_sum / n) if n else 0.0, "picks": n}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Compare crown modes on recorded sets.")
    ap.add_argument("--sets-dir", default=".tmp/oracle_engine/replay_sets")
    args = ap.parse_args(argv)
    fixture_sets = load_sets(Path(args.sets_dir))
    if not fixture_sets:
        print(f"[replay-crown] no recorded sets in {args.sets_dir} — accrue per PROMOTION_CHECKLIST.md")
        return 0
    sup = run_mode(fixture_sets, "support")
    evm = run_mode(fixture_sets, "ev")
    agree = sum(1 for f in sup["champs"] if sup["champs"][f] == evm["champs"].get(f))
    total = len(sup["champs"])
    print(f"[replay-crown] fixtures={total} agreement={agree}/{total} "
          f"({agree / total * 100:.1f}%)")
    print(f"[replay-crown] mean pick EV: support={sup['mean_ev']:.4f} ev={evm['mean_ev']:.4f} "
          f"(n={sup['picks']}/{evm['picks']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
