"""[2026-10-18 WS2d] Regenerate the learning STAGING store from archived method files + results.

Plain English: the WS2d backfill (docs/evidence/ws2d_backfill_2026-10-18.md) graded every candidate of
past boards against their real results and kept the rows in `.tmp/learning_staging/` (outcomes.jsonl
+ method_state.json) so the WS10 backtest and the WS9 promotion report had history to chew on. The
script that produced it was never committed. This is that producer, built only from code that already
exists: `learning.build_rows` (the same grader the nightly loop uses) + `learning.upsert_rows` +
`fit_method_state.fit_state`.

    python -m tools.settlement.backfill_staging \\
        --methods-dir .tmp/oracle_engine --recorded-results .tmp/results/merged.json \\
        [--sidecar-results S.json] [--gismo-results G.json] [--dates 2026-10-11 2026-10-12] \\
        [--out-dir .tmp/learning_staging] [--dry-run]

* Every `method_<date>.json` in --methods-dir (or only --dates) is graded against the result sources
  (first source to resolve a fixture wins - settle_daily order: sidecar, gismo, recorded). Fixtures
  with no result are skipped, never guessed.
* IDEMPOTENT: rows upsert on (date, eventId, type_key) and the state file is rewritten only when the
  fit changed, so re-running with the same inputs changes nothing.
* Writes ONLY under --out-dir (default `.tmp/learning_staging`); it refuses the live
  `.tmp/learning` directory and never touches `contract/method_state.json` or the audit log.

LIMITS (read before trusting the output):
* Exact REPLAY of a board before 2026-10-17 is impossible: sidecar archiving only starts then, and
  `replay_board.py` correctly refuses. This tool re-GRADES the stored candidates; it does not re-run
  the engine, so it reproduces the rows only to the extent the method files and a results source for
  those dates still exist.
* GUESSWORK: the original run's result sources and any `closing_odds` for 10-11..10-15 are not
  recorded in the evidence doc; the 14,897-row store may have used a results file that is no longer
  on disk. Closing odds are read from --closing-dir when present (CLV null otherwise).
* The staged `market_reliability` block of the original (written by promotion_report) is NOT
  regenerated here; run `promotion_report --write-state ... --write-reliability` afterwards if wanted.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.settlement import closing_odds as co  # noqa: E402
from tools.settlement import directive, fit_method_state, learning  # noqa: E402

STAGING_DIR = ROOT / ".tmp" / "learning_staging"
LIVE_DIR = ROOT / ".tmp" / "learning"


def _load(path: Optional[str]) -> Optional[dict]:
    if not path:
        return None
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise SystemExit(f"[backfill] cannot read {path}: {e}")
    return d if isinstance(d, dict) else None


def method_files(methods_dir: Path, dates: Optional[list[str]] = None) -> list[tuple[str, Path]]:
    """`[(date, path)]` for `method_<date>.json`, sorted by date; only `dates` when given."""
    out = []
    for p in sorted(Path(methods_dir).glob("method_*.json")):
        d = directive.board_date({}, p)
        if d and (not dates or d in dates):
            out.append((d, p))
    return out


def backfill(methods_dir: Path, out_dir: Path, params: dict, *, dates: Optional[list[str]] = None,
             sidecar: Optional[dict] = None, gismo: Optional[dict] = None, recorded: Optional[dict] = None,
             closing_dir: Optional[Path] = None, dry_run: bool = False) -> dict[str, Any]:
    """Grade every method file and (unless dry_run) upsert the rows + refit the staging state."""
    out_dir = Path(out_dir)
    if out_dir.resolve() == LIVE_DIR.resolve():
        raise SystemExit("[backfill] refusing to write the live .tmp/learning store; use a staging dir")
    store, state_path = out_dir / "outcomes.jsonl", out_dir / "method_state.json"
    new_rows: list[dict] = []
    per_date: dict[str, dict] = {}
    for date, path in method_files(methods_dir, dates):
        try:
            method = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            per_date[date] = {"error": "unreadable method file"}
            continue
        closing = co.read_rows(Path(closing_dir) / f"{date}.jsonl") if closing_dir else []
        rows, summ = learning.build_rows(method, date, sidecar=sidecar, gismo=gismo, recorded=recorded,
                                         closing_rows=closing)
        per_date[date] = summ
        new_rows.extend(rows)
    summary: dict[str, Any] = {"dates": per_date, "rows": len(new_rows), "written": False}
    if dry_run:
        return summary
    ins, rep = learning.upsert_rows(new_rows, store)
    allrows = learning.load_outcomes(store)
    state = fit_method_state.fit_state(allrows, params)
    wrote = fit_method_state.write_state(state, state_path) if state is not None else False
    summary.update(written=True, inserted=ins, replaced=rep, total_rows=len(allrows), state_written=wrote,
                   store=str(store))
    return summary


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--methods-dir", default=str(ROOT / ".tmp" / "oracle_engine"))
    ap.add_argument("--out-dir", default=str(STAGING_DIR))
    ap.add_argument("--params", default=str(fit_method_state.PARAMS_PATH))
    ap.add_argument("--dates", nargs="*", default=None, help="board dates (default: every method file)")
    ap.add_argument("--sidecar-results", default=None)
    ap.add_argument("--gismo-results", default=None)
    ap.add_argument("--recorded-results", default=None)
    ap.add_argument("--closing-dir", default=None, help="dir of <date>.jsonl closing-odds captures (optional)")
    ap.add_argument("--dry-run", action="store_true", help="grade and report, write nothing")
    a = ap.parse_args(argv)
    params = json.loads(Path(a.params).read_text(encoding="utf-8"))
    s = backfill(Path(a.methods_dir), Path(a.out_dir), params, dates=a.dates,
                 sidecar=_load(a.sidecar_results), gismo=_load(a.gismo_results),
                 recorded=_load(a.recorded_results), closing_dir=a.closing_dir, dry_run=a.dry_run)
    for d, v in s["dates"].items():
        print(f"[backfill] {d}: {json.dumps(v)}")
    print("[backfill] " + json.dumps({k: v for k, v in s.items() if k != "dates"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
