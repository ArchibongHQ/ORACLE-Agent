"""Atomic file replace with bounded retry — Windows file-lock resilience.

`os.replace(src, dst)` fails with PermissionError (WinError 32/33) when the
destination is briefly held open by a concurrent process (Windows Defender
scanning the just-written tmp file, the bot/worker service reading the sidecar,
an editor, ...). The 2026-09-15 09:30-WAT acquire died on exactly this:
`write_sportybet_sidecar`'s os.replace raised WinError 32 because
`.tmp/fixtures/sportybet_today.json` was open in another process — the daily
acquire crashed ("acquire_daily err") and the day's delivery only survived via
the worker's back-online chain. A short bounded retry with backoff converts
that transient lock into a non-event while keeping the replace atomic
(a concurrent reader never sees a partial file — the tmp write is untouched).
"""

from __future__ import annotations

import os
import time
from typing import Union

# ERROR_SHARING_VIOLATION (32) / ERROR_LOCK_VIOLATION (33) — the transient
# "file in use" class. Everything else (missing tmp, perms, cross-device) is
# a real error and must surface immediately.
_RETRYABLE_WINERRORS = frozenset({32, 33})


def atomic_replace_with_retry(
    src: Union[str, "os.PathLike[str]"],
    dst: Union[str, "os.PathLike[str]"],
    attempts: int = 5,
    base_delay: float = 0.25,
) -> None:
    """`os.replace(src, dst)` with bounded retry on transient Windows locks.

    Backoff: `base_delay * 2**i` (default 0.25s, 0.5s, 1s, 2s → ~3.75s worst
    case across 5 attempts) — far below any scrape cadence, far above the
    sub-second window in which a Defender scan or a concurrent reader holds
    the destination. Re-raises immediately on non-retryable OSError and after
    the final attempt.
    """
    if attempts < 1:
        attempts = 1
    for i in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError as exc:
            winerror = getattr(exc, "winerror", None)
            if winerror not in _RETRYABLE_WINERRORS or i == attempts - 1:
                raise
            time.sleep(base_delay * (2**i))
