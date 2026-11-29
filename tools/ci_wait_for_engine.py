"""CI guard: do not start heavy test work while the production pipeline is running (owner close-out 2026-11-29).

On 2026-11-29 the daily HFPTS engine got ~80 CPU-seconds in 17 minutes because a CI pytest run on the same 8 GB box was
using the CPU, so the engine hit its time budget and the board fell back to the old engine. The production worker holds
`.tmp/oracle_report.lock` while it builds/delivers the card and `.tmp/oracle_acquire.lock` while it scrapes (each file is
JSON with the holder's `pid`). This step waits, up to a cap, while a LIVE holder exists, then lets the job proceed: a
diagnostic or courtesy step must never be the thing that fails a build.

Usage: python tools/ci_wait_for_engine.py [--prod-root PATH] [--max-wait-s 2700] [--poll-s 30]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

LOCKS = ("oracle_report.lock", "oracle_acquire.lock")
DEFAULT_PROD_ROOT = r"C:\Users\HP PC\Documents\ORACLE\ORACLE Agent"


def pid_alive(pid) -> bool:
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            return bool(k32.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def live_holders(prod_root: Path) -> list[str]:
    """Lock files whose recorded pid is still running (a stale lock from a crashed run is ignored)."""
    out = []
    for name in LOCKS:
        p = prod_root / ".tmp" / name
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if pid_alive((data or {}).get("pid")):
            out.append(f"{name} (pid {data.get('pid')})")
    return out


def wait(prod_root: Path, max_wait_s: float, poll_s: float, sleep=time.sleep, now=time.monotonic, say=print) -> bool:
    """True when the pipeline is idle (or the cap ran out - the job proceeds either way)."""
    start = now()
    first = True
    while True:
        holders = live_holders(prod_root)
        if not holders:
            if not first:
                say(f"[ci-wait] production pipeline idle after {now() - start:.0f}s - starting")
            return True
        if now() - start >= max_wait_s:
            say(f"[ci-wait] still busy after {max_wait_s:.0f}s ({', '.join(holders)}) - proceeding anyway")
            return False
        if first:
            say(f"[ci-wait] production pipeline is running ({', '.join(holders)}) - waiting so the engine keeps the CPU")
            first = False
        sleep(poll_s)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prod-root", default=os.environ.get("ORACLE_PROD_ROOT", DEFAULT_PROD_ROOT))
    ap.add_argument("--max-wait-s", type=float, default=2700.0)
    ap.add_argument("--poll-s", type=float, default=30.0)
    a = ap.parse_args(argv)
    try:
        wait(Path(a.prod_root), a.max_wait_s, a.poll_s)
    except Exception as e:  # noqa: BLE001 - never fail a build over a courtesy wait
        print(f"[ci-wait] skipped: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
