"""Runner-health instrumentation for the self-hosted CI box.

Motivated by run 40110204112 (docs/evidence/CLOSEOUT_2026_10_24.md §2.1a): its
`python-tools` job ended 19 minutes in with step 7 still `in_progress` and *no
log at all* (the logs API answers `log not found`), while the host had logged
four unclean shutdowns that day and was down to 0.2 GB free of 7.8 GB. GitHub
renders a vanished runner as job `failure`, which in the checks UI is
indistinguishable from a red test suite — that ambiguity cost one close-out pass
on 2026-10-24, where a dead runner was read as a wall-clock kill.

Deliberately modelled on `swarm_dispatch.browser_workload_health_gate`: measure
what is measurable, name the reason in one sentence, and fail OPEN when the probe
itself cannot run (an unmeasurable box must not block work).

Subcommands
  --preflight   record resources + boot time for this run; warn when below floor,
                and name a previous run on this box whose marker was never closed
  --diagnose    at the end of the job, close the marker and classify the outcome
                (`--job-status success|failure|cancelled`)

The two halves only work as a pair. A job whose runner stops existing never runs
its post-mortem, so its marker stays *unclosed* — and the next run's preflight
is the only probe that can still see it. That is why the post-mortem step is
`if: always()` rather than `if: failure()`: a run that passed closes its marker
silently, which is what makes an unclosed one mean something.

The marker is per job and lives *outside* the checkout (see `default_state_path`):
inside the tree it is deleted by the next job's `git clean -ffdx` before any
preflight can read it, which silently turns the pair into a no-op. Per job, too:
`verify` and `python-tools` share one box — they queue on the single-worker
runner used here and would overlap on a bigger pool — and with one shared file
either job's write would close the other's marker. The design must not depend on
which order the runner happens to pick.

Neither subcommand changes the job conclusion. `--diagnose` always exits 0: a
diagnostic that could fail a job would just be a new way to lose the verdict.
"""
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

# Advisory floors. RAM is a WARNING threshold, not a gate: on 2026-10-24 the
# `verify` job passed in 10m46s at 0.2 GB free, so low memory alone is not
# proof of an unfit box — but the pytest job died twice in the same window, and
# that asymmetry is what a reader needs to see. Raising this to a hard failure
# is a one-line policy change (`--strict`), deliberately left to the owner.
_MIN_FREE_MB = 1024
_MIN_FREE_DISK_GB = 5.0

# System-log ids: 41 / 6008 are the unclean-shutdown pair (41 has no 1001
# BugCheck when the box was reset rather than crashing), 1001 is a BugCheck.
_UNCLEAN_IDS = (41, 6008)
_EVENT_IDS = _UNCLEAN_IDS + (1001,)

VERDICT_REBOOTED = "runner_rebooted_mid_run"
VERDICT_UNCLEAN = "unclean_shutdown_in_run_window"
VERDICT_BUGCHECK = "bugcheck_in_run_window"
VERDICT_RESOURCES = "resources_below_floor"
VERDICT_HEALTHY = "environment_healthy"
VERDICT_UNKNOWN = "unmeasurable"
VERDICT_PASSED = "run_passed"
VERDICT_CANCELLED = "run_cancelled"

# What a *previous* run's marker can say. `absent` and `closed` are silence — the
# ordinary cases: no run before this one, or one that finished and closed its
# marker. `open` means a job stopped existing mid-run, which is the signal this
# tool exists for. `unreadable` is the one that used to hide: a file that is
# there but cannot be turned into a claim (a reset landing inside the ~1 ms
# `json.dump` of the preflight snapshot, a truncated or partial write). Folding
# it into `absent` threw away the only surviving trace of the exact event being
# looked for, so it gets a name of its own.
MARKER_ABSENT = "absent"
MARKER_CLOSED = "closed"
MARKER_OPEN = "open"
MARKER_UNREADABLE = "unreadable"

# Statuses that need no probes: the job already told us what happened.
_QUIET_STATUSES = ("success", "cancelled")


def available_memory_mb() -> Optional[float]:
    """Available physical memory in MB, or None when unmeasurable.

    psutil first, then a pure-stdlib ctypes GlobalMemoryStatusEx call on
    Windows (same fallback shape as swarm_dispatch._available_memory_mb)."""
    try:
        import psutil  # optional dep

        return psutil.virtual_memory().available / (1024 * 1024)
    except Exception:
        pass
    if sys.platform == "win32":
        try:
            import ctypes

            class _MEMSTAT(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MEMSTAT()
            stat.dwLength = ctypes.sizeof(_MEMSTAT)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return stat.ullAvailPhys / (1024 * 1024)
        except Exception:
            pass
    return None


def free_disk_gb(path: str = ".") -> Optional[float]:
    """Free space on the volume holding `path`, or None when unmeasurable."""
    try:
        import shutil

        return shutil.disk_usage(path).free / (1024 ** 3)
    except Exception:
        return None


def uptime_seconds() -> Optional[float]:
    """Seconds since boot, or None when unmeasurable."""
    try:
        import psutil  # optional dep

        return max(0.0, time.time() - psutil.boot_time())
    except Exception:
        pass
    if sys.platform == "win32":
        try:
            import ctypes

            return ctypes.windll.kernel32.GetTickCount64() / 1000.0
        except Exception:
            return None
    try:
        with open("/proc/uptime", encoding="utf-8") as fh:
            return float(fh.read().split()[0])
    except Exception:
        return None


def boot_epoch(now: Optional[float] = None) -> Optional[float]:
    """Epoch seconds at which this host booted, or None when unmeasurable."""
    up = uptime_seconds()
    if up is None:
        return None
    return (now if now is not None else time.time()) - up

def unclean_shutdowns(
    since_epoch: float, timeout_s: float = 25.0
) -> Optional[List[Dict[str, Any]]]:
    """System-log events (ids 41 / 6008 / 1001) since `since_epoch`.

    Returns a list (possibly empty) of `{id, timeCreated, provider}`, or None when
    the log cannot be read — non-Windows, no powershell.exe, or unparseable
    output. None and [] are different answers and callers must not conflate them:
    [] means "read it, nothing there", None means "did not read it"."""
    if sys.platform != "win32":
        return None
    since = datetime.fromtimestamp(since_epoch).strftime("%Y-%m-%dT%H:%M:%S")
    ids = ",".join(str(i) for i in _EVENT_IDS)
    script = (
        "$ErrorActionPreference = 'Stop';"
        "try {"
        "  $e = Get-WinEvent -FilterHashtable @{LogName='System'; "
        f"Id=@({ids}); StartTime='{since}'}} -MaxEvents 40 -ErrorAction SilentlyContinue"
        "} catch { $e = $null };"
        "if ($null -eq $e) { Write-Output '' } else {"
        "  $e | Select-Object Id, @{n='TimeCreated';e={$_.TimeCreated.ToString('o')}}, "
        "ProviderName | ConvertTo-Json -Compress"
        "}"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
    except Exception:
        return None
    out = (proc.stdout or "").strip()
    if not out:
        return []
    try:
        data = json.loads(out)
    except Exception:
        return None
    if isinstance(data, dict):
        data = [data]
    events: List[Dict[str, Any]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        try:
            ev_id = int(item.get("Id"))
        except (TypeError, ValueError):
            continue
        events.append(
            {
                "id": ev_id,
                "timeCreated": item.get("TimeCreated"),
                "provider": item.get("ProviderName"),
            }
        )
    return events


def _iso(epoch: Optional[float]) -> str:
    if epoch is None:
        return "unknown"
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def classify(
    run_start_epoch: Optional[float],
    boot: Optional[float],
    events: Optional[List[Dict[str, Any]]],
    mem_mb: Optional[float],
    disk_gb: Optional[float],
    start_mem_mb: Optional[float] = None,
    start_disk_gb: Optional[float] = None,
) -> Tuple[str, str]:
    """Turn probes into (verdict, one sentence a human can act on).

    Order matters: a host reboot outranks a logged shutdown, which outranks
    resource pressure, which outranks "healthy". A run that was cut by a restart
    must not be reported as a code failure — that is the whole point.

    `mem_mb` / `disk_gb` are measured *now*, at post-mortem time; `start_mem_mb`
    / `start_disk_gb` are what the preflight recorded before the job's first
    step. Both matter, because a suite can start starved and end on a box that
    looks fine: the heavy step's memory is released the moment it is killed, so
    the post-mortem's own reading is the one measurement guaranteed to be taken
    *after* the pressure has passed. Run 40168336612 did exactly that — 550 MB
    at start, killed by the 180 s watchdog with no failing test, 1545 MB at
    post-mortem — and the instant reading alone turned a starved box into "treat
    this failure as a code failure". The start reading therefore outranks a
    healthy end, the same way a reboot does."""
    if boot is not None and run_start_epoch is not None and boot >= run_start_epoch:
        return VERDICT_REBOOTED, (
            f"host booted {_iso(boot)}, after this run started {_iso(run_start_epoch)} — "
            "the job was cut by a restart, so this run carries NO verdict about the code; "
            "re-run once the box is stable"
        )
    caveat = "" if events is not None else " (system log unreadable, reboot check incomplete)"
    if events:
        unclean = [e for e in events if e.get("id") in _UNCLEAN_IDS]
        if unclean:
            first = sorted(unclean, key=lambda e: str(e.get("timeCreated")))[0]
            return VERDICT_UNCLEAN, (
                f"{len(unclean)} unclean shutdown event(s) in this run's window, earliest "
                f"{first.get('timeCreated')} ({first.get('provider')}) — the runner died with the box, "
                f"so this run carries NO verdict about the code{caveat}"
            )
        bugchecks = [e for e in events if e.get("id") == 1001]
        if bugchecks:
            first = sorted(bugchecks, key=lambda e: str(e.get("timeCreated")))[0]
            return VERDICT_BUGCHECK, (
                f"BugCheck (id 1001) at {first.get('timeCreated')} — the host crashed during this run; "
                f"read the dump before blaming the suite{caveat}"
            )
    below = []
    if mem_mb is not None and mem_mb < _MIN_FREE_MB:
        below.append(f"{mem_mb:.0f} MB free RAM (< {_MIN_FREE_MB} MB)")
    if disk_gb is not None and disk_gb < _MIN_FREE_DISK_GB:
        below.append(f"{disk_gb:.1f} GB free disk (< {_MIN_FREE_DISK_GB:g} GB)")
    if below:
        return VERDICT_RESOURCES, (
            "below floor: "
            + "; ".join(below)
            + " — heavy suite steps can be killed mid-run at this level; free resources and re-run "
            "before treating this as a code failure"
            + caveat
        )
    starved = []
    if start_mem_mb is not None and start_mem_mb < _MIN_FREE_MB:
        starved.append(f"{start_mem_mb:.0f} MB free RAM at start (< {_MIN_FREE_MB} MB)")
    if start_disk_gb is not None and start_disk_gb < _MIN_FREE_DISK_GB:
        starved.append(f"{start_disk_gb:.1f} GB free disk at start (< {_MIN_FREE_DISK_GB:g} GB)")
    if starved:
        recovered = ""
        if mem_mb is not None:
            recovered = (
                f"; it read {mem_mb:.0f} MB by the end, after the killed step's own memory "
                "was released"
            )
        return VERDICT_RESOURCES, (
            "below floor when this job started: "
            + "; ".join(starved)
            + recovered
            + " — a suite that starts starved is killed mid-step without a single test "
            "failing, and the post-mortem only ever measures the calm after the kill, so this "
            "is NOT a verdict about the code; free resources and re-run"
            + caveat
        )
    if mem_mb is None and disk_gb is None and boot is None and events is None:
        return VERDICT_UNKNOWN, (
            "no probe could measure this host — the failure is unclassified, not exonerated"
        )
    if mem_mb is not None and disk_gb is not None:
        return VERDICT_HEALTHY, (
            f"box was healthy ({mem_mb:.0f} MB free RAM, {disk_gb:.1f} GB free disk, "
            f"up since {_iso(boot)}) — treat this failure as a code failure{caveat}"
        )
    return VERDICT_HEALTHY, (
        f"box showed no reboot and no resource breach — treat this failure as a code failure{caveat}"
    )


def snapshot(path: str = ".", now: Optional[float] = None) -> Dict[str, Any]:
    """The measurements a later `--diagnose` needs in order to judge this run's
    window. Boot time is captured once, so a restart *during* the job is visible
    even though the post-mortem only runs after it."""
    now = time.time() if now is None else now
    boot = boot_epoch(now)
    return {
        "epoch": now,
        "iso": _iso(now),
        "mem_mb": available_memory_mb(),
        "disk_gb": free_disk_gb(path),
        "boot_epoch": boot,
        "boot_iso": _iso(boot),
        "host": os.environ.get("COMPUTERNAME") or os.environ.get("HOSTNAME"),
    }


def default_state_path() -> str:
    """Marker path used when `--state` is not given.

    Deliberately OUTSIDE `GITHUB_WORKSPACE`. `actions/checkout` runs `git clean
    -ffdx` in the checkout at the start of every job, and `.tmp/` is gitignored,
    so a marker kept inside the tree is deleted by the *next* job's checkout —
    before that job's preflight could ever read it, and the pair silently
    degrades to "no previous marker" forever. Caught on run 40129364190 by
    listing the runner's workspace mid-job: `runner-health-python-tools.json`
    present, `runner-health-verify.json` already gone.

    `GITHUB_WORKSPACE/..` is the repo's parent inside `_work/`: no checkout
    touches it, and it survives across jobs and runs of the same runner.
    """
    job = (os.environ.get("GITHUB_JOB") or "").strip() or "local"
    safe = "".join(ch if (ch.isalnum() or ch in "-_") else "-" for ch in job)
    workspace = os.environ.get("GITHUB_WORKSPACE") or ""
    if workspace:
        base = os.path.join(os.path.dirname(os.path.abspath(workspace)), "ci-health")
    else:  # local run: nothing is going to git-clean an ignored directory
        base = os.path.join(".tmp", "ci")
    return os.path.join(base, f"runner-health-{safe}.json")


def write_state(state: Dict[str, Any], state_path: str) -> None:
    parent = os.path.dirname(os.path.abspath(state_path))
    os.makedirs(parent, exist_ok=True)
    with open(state_path, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2)


def read_state(state_path: str) -> Optional[Dict[str, Any]]:
    """The parsed preflight snapshot, or None when there is nothing to parse.

    None is deliberately ambiguous — the file may be absent, cut off mid-write,
    or JSON that is not an object. `marker_status` is the reader that tells those
    apart; use it whenever the difference matters, and it usually does: an
    unreadable marker is evidence a run started on this box, an absent one is not.
    """
    try:
        with open(state_path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _state_num(state: Optional[Dict[str, Any]], key: str) -> Optional[float]:
    """A number from the preflight marker, or None when it is missing/mangled.

    The marker is written by an earlier process, so a value here can be absent,
    null, or not a number at all. A bad field must degrade the verdict, never
    raise: the post-mortem is the last thing that runs on a dying job."""
    if not isinstance(state, dict):
        return None
    try:
        return float(state.get(key))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def close_state(
    state_path: str,
    verdict: str,
    now: float,
    sentence: str = "",
    end: Optional[Dict[str, Any]] = None,
) -> bool:
    """Record that this run's post-mortem ran to completion.

    `end` is the post-mortem's own measurement; when given, it is stored beside
    the preflight's numbers (`closed_mem_mb` / `closed_disk_gb`) so the marker
    carries both readings. Without it a marker can say `mem_mb: 550` and
    `verdict: environment_healthy` in the same breath, which is the exact
    contradiction run 40168336612 produced and a reader had to untangle.

    Returns True when a marker was actually updated, False when there was none to
    update (a job that failed before preflight) or the write failed. A marker
    that cannot be closed is a degraded signal, never a failed job."""
    state = read_state(state_path) if state_path else None
    if state is None:
        return False
    state["closed_epoch"] = now
    state["closed_iso"] = _iso(now)
    state["verdict"] = verdict
    if sentence:
        state["sentence"] = sentence
    for key in ("mem_mb", "disk_gb"):
        value = _state_num(end, key)
        if value is not None:
            state[f"closed_{key}"] = value
    try:
        write_state(state, state_path)
        return True
    except Exception:
        return False


def marker_status(
    state_path: str, now: Optional[float] = None
) -> Tuple[str, Optional[Dict[str, Any]]]:
    """Name what the previous run's marker says: absent, closed, open, unreadable.

    Only `open` returns a payload — the marker, aged. `open` is the case the tool
    exists for: the job stopped existing mid-run, so nothing closed its marker
    (run 40110204112 — step 7 `in_progress`, no log at all, and every later reader
    took GitHub's `failure` for a fact about the code). A previous job that failed
    *before* preflight leaves no marker and is invisible here by construction —
    that job at least has a log.

    `unreadable` is kept distinct from `absent` because the file's existence is
    itself a fact: a run reached preflight on this box and its marker survived in
    a mangled form, so a reader must not be told "nothing here". That is what a
    reset landing inside `write_state`'s `json.dump` produces, and it is the
    closest the tool can get to the death it is looking for.

    One reader, not two: this is the only function that decides what a marker
    says. When the marker logic lived in a second helper, the two answers could
    drift — and the answer that mattered was the one that stayed silent.

    Never raises: an unreadable marker is a degraded signal, never a failed job.
    """
    if not state_path or not os.path.exists(state_path):
        return MARKER_ABSENT, None
    state = read_state(state_path)
    if state is None:
        return MARKER_UNREADABLE, None
    if state.get("closed_epoch") is not None:
        return MARKER_CLOSED, None
    try:
        epoch = float(state.get("epoch"))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        # A marker that made it to disk without an epoch is not a complete
        # snapshot: the write was interrupted before the first field landed, or
        # something else wrote the file. Either way it cannot be aged, so it
        # cannot be claimed as an open run — but it is not silence either.
        return MARKER_UNREADABLE, None
    now = time.time() if now is None else now
    return MARKER_OPEN, {
        "epoch": epoch,
        "iso": _iso(epoch),
        "age_s": max(0.0, now - epoch),
        "mem_mb": state.get("mem_mb"),
        "disk_gb": state.get("disk_gb"),
        "host": state.get("host"),
    }


def _age(seconds: float) -> str:
    """Coarse, readable age: '4 min', '3 h 05 min', '2 d 4 h'."""
    minutes = int(seconds // 60)
    if minutes < 60:
        return f"{minutes} min"
    hours, minutes = divmod(minutes, 60)
    if hours < 24:
        return f"{hours} h {minutes:02d} min"
    days, hours = divmod(hours, 24)
    return f"{days} d {hours} h"


def preflight(
    state_path: str = "", now: Optional[float] = None, disk_path: str = "."
) -> Dict[str, Any]:
    """Measure this run's starting conditions and name anything worrying.

    Pure: it does not write the state file (main() does), so the logic is
    testable without touching disk. Never raises — a broken probe degrades to a
    warning, never to a blocked job.

    `state_path` matters even though this function does not write it: the marker
    left by the *previous* run on this box is the only surviving evidence of a
    job that stopped existing mid-run, so it is read here and named in a warning.
    """
    now = time.time() if now is None else now
    state = snapshot(disk_path, now)
    mem, disk, boot = state["mem_mb"], state["disk_gb"], state["boot_epoch"]
    warnings: List[str] = []
    below_floor = False
    marker, prior = marker_status(state_path, now)
    if prior is not None:
        warnings.append(
            f"previous run on this box started {prior['iso']} ({_age(prior['age_s'])} ago) "
            "and never wrote a post-mortem — that job stopped existing mid-run (runner reset, "
            "agent lost, or hard-killed), so its `failure` is not a verdict about the code"
        )
    elif marker == MARKER_UNREADABLE:
        warnings.append(
            f"previous marker at {state_path} exists but cannot be read (truncated or partial "
            "write) — a reset may have landed inside the preflight write, so the run that left it "
            "has no readable post-mortem either way: treat its absence as unknown, not as a "
            "verdict about the code, and read that run's log before re-running"
        )
    if mem is not None and mem < _MIN_FREE_MB:
        below_floor = True
        warnings.append(
            f"low free memory ({mem:.0f} MB < {_MIN_FREE_MB} MB) — heavy suite steps can be "
            "killed mid-run at this level; free RAM before re-running"
        )
    if disk is not None and disk < _MIN_FREE_DISK_GB:
        below_floor = True
        warnings.append(
            f"low free disk ({disk:.1f} GB < {_MIN_FREE_DISK_GB:g} GB) — install and artefact "
            "writes can fail mid-step"
        )
    if boot is not None and (now - boot) < 1800:
        warnings.append(
            f"host booted {int((now - boot) // 60)} min ago — a fresh boot usually means the "
            "previous run died with the box, so read that result as a non-verdict"
        )
    recent = unclean_shutdowns(now - 86400)
    if recent:
        ids = sorted({int(e["id"]) for e in recent if e.get("id") is not None})
        warnings.append(
            f"{len(recent)} unclean shutdown / BugCheck event(s) in the last 24h (ids {ids}) — "
            "this box has been resetting; a long job may not survive"
        )
    if mem is None and disk is None:
        warnings.append(
            "resources unmeasurable — recording the timestamp only; the job proceeds"
        )
    return {
        "state": state,
        "state_path": state_path,
        "warnings": warnings,
        "below_floor": below_floor,
        "recent_events": recent,
        "prior_marker": marker,
        "prior_unclosed": prior,
    }


def diagnose(
    state_path: str,
    run_started: Optional[float] = None,
    disk_path: str = ".",
    now: Optional[float] = None,
    job_status: str = "failure",
) -> Dict[str, Any]:
    """Read the run's start marker, re-measure now, and classify the outcome.

    The window starts 5 minutes before the run did, so an event logged just as
    the runner came up is still visible.

    `job_status` is GitHub's `job.status` (success / failure / cancelled). A
    success or a cancel needs no probes — the job already said what happened —
    and both exit through the same one-sentence shape so the step can run on
    every outcome without adding noise to a green run."""
    now = time.time() if now is None else now
    status = (job_status or "failure").strip().lower()
    state = read_state(state_path) if state_path else None
    run_start = run_started
    if run_start is None and state is not None:
        try:
            run_start = float(state.get("epoch"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            run_start = None
    if status in _QUIET_STATUSES:
        if status == "success":
            verdict = VERDICT_PASSED
            sentence = "job reported success — nothing to diagnose; marker closed"
        else:
            verdict = VERDICT_CANCELLED
            sentence = (
                "job was cancelled by the workflow, not by the code — marker closed; "
                "re-run before reading anything into this result"
            )
        return {
            "verdict": verdict,
            "sentence": sentence,
            "job_status": status,
            "run_start": run_start,
            "run_start_iso": _iso(run_start),
            "preflight": state,
            "now": {"iso": _iso(now)},
            "events": None,
        }
    window_from = (run_start if run_start is not None else now - 3600.0) - 300.0
    events = unclean_shutdowns(window_from)
    mem = available_memory_mb()
    disk = free_disk_gb(disk_path)
    boot = boot_epoch(now)
    verdict, sentence = classify(
        run_start,
        boot,
        events,
        mem,
        disk,
        start_mem_mb=_state_num(state, "mem_mb"),
        start_disk_gb=_state_num(state, "disk_gb"),
    )
    return {
        "job_status": status,
        "verdict": verdict,
        "sentence": sentence,
        "run_start": run_start,
        "run_start_iso": _iso(run_start),
        "preflight": state,
        "now": {"iso": _iso(now), "mem_mb": mem, "disk_gb": disk, "boot_iso": _iso(boot)},
        "events": events,
    }


def _summary(markdown: str) -> None:
    """Append to the job summary when GitHub gives us one; never fail over it."""
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(markdown)
    except Exception:
        pass


def _fmt_num(value: Optional[float], unit: str = "") -> str:
    return "unmeasurable" if value is None else f"{value:.0f}{unit}"


def main(argv: Optional[List[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="Health probes for the self-hosted CI runner: record what the "
        "run started on, and name the cause when it dies."
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--preflight", action="store_true", help="record resources + boot time for this run"
    )
    mode.add_argument(
        "--diagnose", action="store_true", help="classify a failure as the box's or the code's"
    )
    parser.add_argument(
        "--state",
        default=None,
        help="run-start marker, written by --preflight (default: a per-job path outside "
        "the checkout — see default_state_path)",
    )
    parser.add_argument(
        "--job-status",
        default="failure",
        choices=("success", "failure", "cancelled"),
        help="GitHub's `job.status` for the step that is failing (default: failure)",
    )
    parser.add_argument(
        "--run-started",
        type=float,
        default=None,
        help="run start in epoch seconds (default: the preflight marker)",
    )
    parser.add_argument("--disk-path", default=".", help="volume to measure free space on")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="--preflight exits 2 when below floor (default: warn only)",
    )
    parser.add_argument("--json", action="store_true", help="also print the full result as JSON")
    args = parser.parse_args(argv)
    state_path = args.state or default_state_path()

    if args.preflight:
        result = preflight(state_path, disk_path=args.disk_path)
        state = result["state"]
        write_state(state, state_path)
        print(
            "runner health: {mem} RAM, {disk} GB free disk, up since {boot}, host {host}".format(
                mem=_fmt_num(state["mem_mb"], " MB"),
                disk=_fmt_num(state["disk_gb"]),
                boot=state["boot_iso"],
                host=state["host"] or "unknown",
            )
        )
        for warning in result["warnings"]:
            print(f"::warning title=runner health::{warning}")
        rows = "".join(f"| {w} |\n" for w in result["warnings"]) or "| none |\n"
        _summary(
            "### Runner health (preflight)\n\n"
            f"- free RAM: {_fmt_num(state['mem_mb'], ' MB')}\n"
            f"- free disk: {_fmt_num(state['disk_gb'], ' GB')}\n"
            f"- up since: {state['boot_iso']}\n\n"
            f"| warning |\n|---|\n{rows}"
        )
        if args.json:
            print(json.dumps(result, indent=2, default=str))
        return 2 if (args.strict and result["below_floor"]) else 0

    result = diagnose(
        state_path, args.run_started, disk_path=args.disk_path, job_status=args.job_status
    )
    closed = close_state(
        state_path,
        result["verdict"],
        time.time(),
        result["sentence"],
        end=result.get("now"),
    )
    quiet = result["verdict"] in (VERDICT_PASSED, VERDICT_CANCELLED)
    if quiet:
        print(f"runner health verdict: {result['verdict']} — {result['sentence']}")
    else:
        print(f"::notice title=runner health::{result['sentence']}")
        print(f"runner health verdict: {result['verdict']}")
        print(f"  {result['sentence']}")
        if result["run_start_iso"] != "unknown":
            print(f"  run started: {result['run_start_iso']}")
        if not closed:
            # Nothing was closed. Either this job died before its first step (it
            # has a log, so it is diagnosable the ordinary way) or its own marker
            # was mangled by a reset landing inside the write — say which of the
            # two, rather than implying the box was cleared of a marker that is
            # in fact still sitting on disk.
            own_marker, _ = marker_status(state_path)
            if own_marker == MARKER_UNREADABLE:
                print(
                    "  preflight marker for this run is unreadable (truncated or partial write) — "
                    "the box was reset during it; read the log"
                )
            elif own_marker == MARKER_ABSENT:
                print("  no preflight marker for this run — it died before preflight; read its log")
        _summary(
            f"### Runner health (post-mortem)\n\n**{result['verdict']}** — {result['sentence']}\n"
        )
    if args.json:
        print(json.dumps({**result, "marker_closed": closed}, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())


