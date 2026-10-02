"""Crown-mode replay comparator (plan Phase 1.1/B1).

Runs support-mode and ev-mode crowns over RECORDED per-fixture candidate
sets and reports agreement + EV deltas. It does NOT reprice: input is a
directory of JSON files, each {"fixture": str, "candidates": [...]} with
candidate dicts carrying familyGroup/marketId/weightedSupport/edgePpShrunk/
score/bookOdds (the crown contract).

History note (honest): no archived Python candidate sets predate this tool, so
a back-replay of earlier dates is impossible and history starts at the first
accrual. Replay at >=20 slate-dirs: report agreement rate + mean-EV delta; until
then this runs on whatever exists (empty dir => exit 0 "no data", never a fake
verdict).

Accrual: packages/runtime/src/top39Pipeline.ts writes
.tmp/oracle_engine/replay_sets/<date>.json after the board artifact lands (its
buildReplaySets block), from the Python board's own rows. A fixture pool whose
crown returns "" in a mode is counted separately and EXCLUDED from the
agreement rate — two empty champions agreeing is not evidence. Every candidate
field is read with a default, so a partial recorded set degrades (crowns less)
instead of crashing.

Usage:
  python tools/replay_crown.py --sets-dir .tmp/oracle_engine/replay_sets
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

# Repo root, not tools/ — `from tools.oracle_engine import ...` needs the parent
# on the path (house convention, cf. tools/reliability_curves.py). The previous
# insert of tools/ alone made the documented `python tools/replay_crown.py`
# invocation die with ModuleNotFoundError before it could report anything.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.oracle_engine import crown_fixture  # noqa: E402


def _champ_counts(sup: dict, evm: dict) -> tuple[int, int, int]:
    """(agreements, total crownable fixtures, no-crown fixtures)."""
    agree = empty = 0
    for f, s in sup.get("champs", {}).items():
        e = evm.get("champs", {}).get(f)
        if not s and not e:
            empty += 1
            continue
        if s == e:
            agree += 1
    return agree, len(sup.get("champs", {})) - empty, empty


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


def count_slate_dirs(sets_dir: Path) -> int:
    """Recorded slate-dates on disk — the checklist replays at >=20."""
    return len(list(sets_dir.glob("*.json"))) if sets_dir.is_dir() else 0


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
    ap.add_argument("--min-slates", type=int, default=20,
                    help="checklist gate: report-only below this many recorded dates")
    args = ap.parse_args(argv)
    sets_dir = Path(args.sets_dir)
    fixture_sets = load_sets(sets_dir)
    slates = count_slate_dirs(sets_dir)
    if not fixture_sets:
        print(f"[replay-crown] no recorded sets in {args.sets_dir} — accrue per PROMOTION_CHECKLIST.md")
        return 0
    sup = run_mode(fixture_sets, "support")
    evm = run_mode(fixture_sets, "ev")
    agree, total, empty = _champ_counts(sup, evm)
    rate = (agree / total * 100) if total else 0.0
    print(f"[replay-crown] fixtures={total} agreement={agree}/{total} ({rate:.1f}%)"
          + (f" — {empty} fixture(s) crowned nothing in either mode (excluded)" if empty else ""))
    print(f"[replay-crown] mean pick EV: support={sup['mean_ev']:.4f} ev={evm['mean_ev']:.4f} "
          f"(n={sup['picks']}/{evm['picks']})")
    if slates < args.min_slates:
        print(f"[replay-crown] BELOW GATE: {slates} recorded date(s) < {args.min_slates} — "
              f"report only, not a promotion verdict")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
