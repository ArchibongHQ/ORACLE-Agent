"""CLI: ``python -m tools.fixture_intel --date YYYY-MM-DD [options]``.

Exit codes mirror ``run.py``'s convention: ``0`` success, ``2`` unreadable input/sidecar,
``3`` contract violation. A missing API key or an unreachable site is NEVER an error exit
— it is a ``partial`` status with a named ``blocked[]`` entry (§5.1), because a data
outage must look like a data outage and not like a broken cron job.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from typing import Optional

from . import agent


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m tools.fixture_intel",
        description="Build the fixture-intelligence intake for one date (inert by default).")
    p.add_argument("--date", required=True, help="slate date, YYYY-MM-DD")
    p.add_argument("--limit", type=int, default=None, help="max fixtures for the panel tier")
    p.add_argument("--fixture", default=None, help="one eventId only (debugging)")
    p.add_argument("--dry-run", action="store_true", help="fetch and report, never merge")
    p.add_argument("--no-llm", action="store_true", help="matrix only (zero network cost)")
    p.add_argument("--sidecar", default=None, help="sidecar path (default: today's fixture file)")
    p.add_argument("--json", action="store_true", help="print the full result as JSON")
    return p


def main(argv: Optional[list[str]] = None) -> int:
    args = _parser().parse_args(argv)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = agent.run_date(args.date, sidecar=args.sidecar, limit=args.limit,
                         dry_run=args.dry_run, no_llm=args.no_llm, fixture=args.fixture,
                         now=now)
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(out.get("coverageLine") or "")
        if out.get("blocked"):
            print("blocked: " + ", ".join(f"{b.get('source')}={b.get('reason')}"
                                          for b in out["blocked"]))
    return int(out.get("exitCode") or 0)


if __name__ == "__main__":                                # pragma: no cover
    sys.exit(main())
