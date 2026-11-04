"""Tests for ci_runner_health — the probes that record what a CI run started on
and name the cause when the job dies with its runner.

The incident these exist for is run 40110204112: `python-tools` ended 19 minutes
in with step 7 `in_progress` and no log at all, while the host had four unclean
shutdowns that day. GitHub calls that `failure`; it is not a verdict about the
code, and `classify()` is the thing that must never let it look like one.
"""
import json
import os
import sys
import time

try:
    import ci_runner_health as h
except ImportError:  # repo root on sys.path instead of tools/
    from tools import ci_runner_health as h


NOW = 1_800_000_000.0


def _healthy(monkeypatch, mem=8000.0, disk=50.0, boot=NOW - 7200):
    monkeypatch.setattr(h, "available_memory_mb", lambda: mem)
    monkeypatch.setattr(h, "free_disk_gb", lambda path=".": disk)
    monkeypatch.setattr(h, "boot_epoch", lambda now=None: boot)
    monkeypatch.setattr(h, "unclean_shutdowns", lambda since, timeout_s=25.0: [])


def test_preflight_warns_below_memory_floor(monkeypatch):
    _healthy(monkeypatch, mem=200.0)
    result = h.preflight(now=NOW)
    assert result["below_floor"] is True
    assert any("low free memory" in w and "200 MB" in w for w in result["warnings"])


def test_preflight_warns_below_disk_floor(monkeypatch):
    _healthy(monkeypatch, disk=1.5)
    result = h.preflight(now=NOW)
    assert result["below_floor"] is True
    assert any("low free disk" in w for w in result["warnings"])


def test_preflight_is_silent_on_a_healthy_box(monkeypatch):
    _healthy(monkeypatch)
    result = h.preflight(now=NOW)
    assert result["warnings"] == []
    assert result["below_floor"] is False


def test_preflight_flags_a_fresh_boot(monkeypatch):
    # A box that booted 4 minutes ago just lost the previous run.
    _healthy(monkeypatch, boot=NOW - 240)
    result = h.preflight(now=NOW)
    assert any("booted 4 min ago" in w for w in result["warnings"])


def test_preflight_flags_recent_unclean_shutdowns(monkeypatch):
    _healthy(monkeypatch)
    monkeypatch.setattr(
        h,
        "unclean_shutdowns",
        lambda since, timeout_s=25.0: [
            {"id": 41, "timeCreated": "2026-10-24T09:00:00Z", "provider": "Kernel-Power"},
            {"id": 6008, "timeCreated": "2026-10-24T09:00:05Z", "provider": "EventLog"},
        ],
    )
    result = h.preflight(now=NOW)
    assert any("2 unclean shutdown" in w and "41" in w for w in result["warnings"])


def test_preflight_fails_open_when_unmeasurable(monkeypatch):
    _healthy(monkeypatch, mem=None, disk=None, boot=None)
    monkeypatch.setattr(h, "unclean_shutdowns", lambda since, timeout_s=25.0: None)
    result = h.preflight(now=NOW)
    assert result["below_floor"] is False  # nothing proven, nothing blocked
    assert any("unmeasurable" in w for w in result["warnings"])



def test_classify_reboot_during_run_is_a_non_verdict():
    verdict, sentence = h.classify(
        run_start_epoch=NOW - 600, boot=NOW - 60, events=[], mem_mb=8000.0, disk_gb=50.0
    )
    assert verdict == h.VERDICT_REBOOTED
    assert "NO verdict about the code" in sentence


def test_classify_reboot_outranks_logged_shutdowns():
    verdict, _ = h.classify(
        run_start_epoch=NOW - 600,
        boot=NOW - 60,
        events=[{"id": 41, "timeCreated": "2026-10-24T09:00:00Z", "provider": "Kernel-Power"}],
        mem_mb=8000.0,
        disk_gb=50.0,
    )
    assert verdict == h.VERDICT_REBOOTED


def test_classify_unclean_shutdown_in_window():
    verdict, sentence = h.classify(
        run_start_epoch=NOW - 600,
        boot=NOW - 99999,
        events=[
            {"id": 6008, "timeCreated": "2026-10-24T09:00:05Z", "provider": "EventLog"},
            {"id": 41, "timeCreated": "2026-10-24T09:00:00Z", "provider": "Kernel-Power"},
        ],
        mem_mb=8000.0,
        disk_gb=50.0,
    )
    assert verdict == h.VERDICT_UNCLEAN
    # names the earliest event, not the most recent one
    assert "2026-10-24T09:00:00Z" in sentence


def test_classify_bugcheck_in_window():
    verdict, sentence = h.classify(
        run_start_epoch=NOW - 600,
        boot=NOW - 99999,
        events=[{"id": 1001, "timeCreated": "2026-10-24T09:00:00Z", "provider": "BugCheck"}],
        mem_mb=8000.0,
        disk_gb=50.0,
    )
    assert verdict == h.VERDICT_BUGCHECK
    assert "dump" in sentence


def test_classify_resources_below_floor():
    verdict, sentence = h.classify(
        run_start_epoch=NOW - 600, boot=NOW - 99999, events=[], mem_mb=200.0, disk_gb=50.0
    )
    assert verdict == h.VERDICT_RESOURCES
    assert "below floor" in sentence


def test_classify_healthy_names_a_code_failure():
    verdict, sentence = h.classify(
        run_start_epoch=NOW - 600, boot=NOW - 99999, events=[], mem_mb=8000.0, disk_gb=50.0
    )
    assert verdict == h.VERDICT_HEALTHY
    assert "code failure" in sentence


def test_classify_unmeasurable_is_not_exonerated():
    verdict, sentence = h.classify(None, None, None, None, None)
    assert verdict == h.VERDICT_UNKNOWN
    assert "not exonerated" in sentence


def test_classify_notes_unreadable_system_log():
    _, sentence = h.classify(NOW - 600, NOW - 99999, None, 8000.0, 50.0)
    assert "system log unreadable" in sentence


def test_classify_a_starved_start_outranks_a_healthy_end():
    """Run 40168336612, verbatim: python-tools started at 550 MB free, was killed
    by the 180 s watchdog with no failing test, and the post-mortem — measuring
    only the calm after the kill, 1545 MB — said "treat this failure as a code
    failure". The start reading is the one that explains the kill."""
    verdict, sentence = h.classify(
        run_start_epoch=NOW - 600,
        boot=NOW - 99999,
        events=[],
        mem_mb=1545.0,
        disk_gb=16.7,
        start_mem_mb=550.0,
        start_disk_gb=21.9,
    )
    assert verdict == h.VERDICT_RESOURCES
    assert "550 MB free RAM at start" in sentence
    assert "1545 MB by the end" in sentence
    assert "NOT a verdict about the code" in sentence
    assert "code failure" not in sentence


def test_classify_a_starved_start_is_readable_without_an_end_reading():
    verdict, sentence = h.classify(
        NOW - 600, NOW - 99999, [], None, None, start_mem_mb=200.0
    )
    assert verdict == h.VERDICT_RESOURCES
    assert "200 MB free RAM at start" in sentence
    assert "by the end" not in sentence  # nothing was measured to compare against


def test_classify_a_starved_start_outranks_an_unmeasurable_end():
    # The end probes failed, but the start was on record: this must not fall
    # through to "box showed no reboot and no resource breach".
    verdict, _ = h.classify(NOW - 600, NOW - 99999, [], None, None, start_mem_mb=900.0)
    assert verdict == h.VERDICT_RESOURCES


def test_classify_a_starved_start_on_disk_alone_is_enough():
    verdict, sentence = h.classify(
        NOW - 600, NOW - 99999, [], 8000.0, 50.0, start_disk_gb=1.5
    )
    assert verdict == h.VERDICT_RESOURCES
    assert "free disk at start" in sentence


def test_classify_a_healthy_start_and_end_still_names_a_code_failure():
    # The fix must not turn every failure into an environmental excuse.
    verdict, sentence = h.classify(
        NOW - 600, NOW - 99999, [], 8000.0, 50.0, start_mem_mb=7000.0, start_disk_gb=60.0
    )
    assert verdict == h.VERDICT_HEALTHY
    assert "code failure" in sentence


def test_unclean_shutdowns_none_off_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert h.unclean_shutdowns(NOW) is None


def test_unclean_shutdowns_parses_single_object(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")

    class _Proc:
        stdout = json.dumps(
            {"Id": 41, "TimeCreated": "2026-10-24T09:00:00.0000000Z", "ProviderName": "Kernel-Power"}
        )
        returncode = 0

    monkeypatch.setattr(h.subprocess, "run", lambda *a, **k: _Proc())
    assert h.unclean_shutdowns(NOW) == [
        {"id": 41, "timeCreated": "2026-10-24T09:00:00.0000000Z", "provider": "Kernel-Power"}
    ]


def test_unclean_shutdowns_empty_output_is_read_and_empty(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")

    class _Proc:
        stdout = ""
        returncode = 0

    monkeypatch.setattr(h.subprocess, "run", lambda *a, **k: _Proc())
    assert h.unclean_shutdowns(NOW) == []  # read it; nothing there


def test_unclean_shutdowns_unreadable_is_none(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")

    def _boom(*a, **k):
        raise OSError("powershell.exe not found")

    monkeypatch.setattr(h.subprocess, "run", _boom)
    assert h.unclean_shutdowns(NOW) is None  # did not read it


def test_default_state_path_is_outside_the_checkout(monkeypatch, tmp_path):
    """A marker inside the checkout is deleted by the next job's `git clean -ffdx`
    (`actions/checkout` runs it at every job start), so the unclosed-marker probe
    could never fire. Run 40129364190 lost `runner-health-verify.json` that way:
    only the running job's marker was left in the workspace."""
    workspace = tmp_path / "ORACLE-Agent" / "ORACLE-Agent"
    workspace.mkdir(parents=True)
    monkeypatch.setenv("GITHUB_WORKSPACE", str(workspace))
    monkeypatch.setenv("GITHUB_JOB", "python-tools")
    path = os.path.abspath(h.default_state_path())
    assert not path.startswith(os.path.abspath(str(workspace)) + os.sep)
    assert path.startswith(os.path.abspath(str(workspace.parent)) + os.sep)
    assert os.path.basename(path) == "runner-health-python-tools.json"


def test_default_state_path_separates_the_two_jobs(monkeypatch, tmp_path):
    """Per job, so neither can overwrite the other's marker whatever order the
    runner picks. The two jobs queue on today's single-worker runner, and would
    overlap on a bigger pool; the invariant has to hold either way."""
    monkeypatch.setenv("GITHUB_WORKSPACE", str(tmp_path / "repo" / "repo"))
    monkeypatch.setenv("GITHUB_JOB", "verify")
    first = h.default_state_path()
    monkeypatch.setenv("GITHUB_JOB", "python-tools")
    second = h.default_state_path()
    assert first != second
    assert os.path.dirname(first) == os.path.dirname(second)  # one box, one directory


def test_default_state_path_without_ci_env_is_local(monkeypatch):
    monkeypatch.delenv("GITHUB_WORKSPACE", raising=False)
    monkeypatch.delenv("GITHUB_JOB", raising=False)
    assert h.default_state_path().endswith("runner-health-local.json")


def test_preflight_then_diagnose_round_trip_on_the_default_path(monkeypatch, tmp_path):
    """The pair has to work through `main()` with no `--state`, i.e. at the path the
    workflow actually uses: preflight creates the directory, diagnose closes it."""
    monkeypatch.setenv("GITHUB_WORKSPACE", str(tmp_path / "repo" / "repo"))
    monkeypatch.setenv("GITHUB_JOB", "verify")
    _healthy(monkeypatch)
    path = h.default_state_path()
    assert h.main(["--preflight"]) == 0
    opened = h.read_state(path)
    assert opened is not None and "closed_epoch" not in opened
    assert h.main(["--diagnose", "--job-status", "success"]) == 0
    closed = h.read_state(path)
    assert closed["verdict"] == h.VERDICT_PASSED
    assert "closed_epoch" in closed



def test_state_roundtrip(tmp_path):
    path = str(tmp_path / "ci" / "runner-health.json")
    state = {"epoch": NOW, "iso": "x", "mem_mb": 1.0, "disk_gb": 2.0, "boot_epoch": NOW - 10}
    h.write_state(state, path)
    assert h.read_state(path) == state


def test_read_state_missing_file_is_none(tmp_path):
    assert h.read_state(str(tmp_path / "absent.json")) is None


def test_main_preflight_warns_but_exits_zero(monkeypatch, tmp_path, capsys):
    _healthy(monkeypatch, mem=200.0)
    state_path = str(tmp_path / "runner-health.json")
    code = h.main(["--preflight", "--state", state_path])
    out = capsys.readouterr().out
    assert code == 0  # a warning must not red the job
    assert "::warning title=runner health::" in out
    assert h.read_state(state_path)["mem_mb"] == 200.0


def test_main_preflight_strict_exits_two(monkeypatch, tmp_path):
    _healthy(monkeypatch, mem=200.0)
    assert h.main(["--preflight", "--strict", "--state", str(tmp_path / "h.json")]) == 2


def test_main_diagnose_always_exits_zero(monkeypatch, tmp_path, capsys):
    _healthy(monkeypatch)  # healthy at preflight
    state_path = str(tmp_path / "h.json")
    assert h.main(["--preflight", "--state", state_path]) == 0
    # ...then the box rebooted while the job ran: run started 10 min ago, host
    # came up 30 s ago. --run-started pins the window so the test does not
    # depend on when preflight happened to run.
    run_started = time.time() - 600
    monkeypatch.setattr(h, "boot_epoch", lambda now=None: time.time() - 30)
    code = h.main(["--diagnose", "--state", state_path, "--run-started", str(run_started)])
    out = capsys.readouterr().out
    assert code == 0  # the post-mortem must never become the failure it reports
    assert h.VERDICT_REBOOTED in out
    assert "NO verdict about the code" in out


def test_main_diagnose_without_preflight_marker(monkeypatch, tmp_path, capsys):
    _healthy(monkeypatch, mem=200.0)
    code = h.main(["--diagnose", "--state", str(tmp_path / "never-written.json")])
    out = capsys.readouterr().out
    assert code == 0
    assert h.VERDICT_RESOURCES in out


# --- the marker pair: an unclosed marker IS the incident ---------------------


def test_age_is_readable():
    assert h._age(240) == "4 min"
    assert h._age(3 * 3600 + 300) == "3 h 05 min"
    assert h._age(2 * 86400 + 4 * 3600) == "2 d 4 h"


def test_marker_status_names_absent_and_closed_as_silence(tmp_path):
    assert h.marker_status(str(tmp_path / "absent.json"), NOW) == (h.MARKER_ABSENT, None)
    path = str(tmp_path / "closed.json")
    h.write_state({"epoch": NOW - 3600, "closed_epoch": NOW - 60}, path)
    assert h.marker_status(path, NOW) == (h.MARKER_CLOSED, None)


def test_marker_status_a_marker_with_an_epoch_and_no_close_is_open(tmp_path):
    path = str(tmp_path / "open.json")
    h.write_state({"epoch": NOW - 5400, "mem_mb": 200.0, "host": "RUNNER"}, path)
    status, prior = h.marker_status(path, NOW)
    assert status == h.MARKER_OPEN
    assert prior["age_s"] == 5400 and prior["host"] == "RUNNER"


def test_marker_status_truncated_json_is_unreadable_not_absent(tmp_path):
    """The hole §4 item 9 named: a reset landing inside write_state's json.dump
    leaves a file that parses to nothing. Reading that as `absent` threw away the
    only surviving trace of the run that died."""
    path = str(tmp_path / "cut.json")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write('{"epoch": 1799999')  # write cut mid-value, as a reset would
    status, prior = h.marker_status(path, NOW)
    assert (status, prior) == (h.MARKER_UNREADABLE, None)


def test_marker_status_non_object_json_is_unreadable(tmp_path):
    path = str(tmp_path / "list.json")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("[1, 2, 3]")
    assert h.marker_status(path, NOW)[0] == h.MARKER_UNREADABLE


def test_marker_status_without_a_close_epoch_reads_as_unreadable(tmp_path):
    path = str(tmp_path / "partial.json")
    h.write_state({"iso": "x", "mem_mb": 1.0}, path)
    assert h.marker_status(path, NOW)[0] == h.MARKER_UNREADABLE


def test_preflight_names_an_unreadable_previous_marker(monkeypatch, tmp_path):
    _healthy(monkeypatch)
    path = str(tmp_path / "h.json")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write('{"epoch": 1799999')
    result = h.preflight(path, now=NOW)
    assert result["prior_marker"] == h.MARKER_UNREADABLE
    assert result["prior_unclosed"] is None
    assert any(
        "exists but cannot be read" in w and "unknown, not as a" in w for w in result["warnings"]
    )
    # Box evidence, like a dead previous run: never a resource breach, never a gate.
    assert result["below_floor"] is False


def test_preflight_is_silent_when_no_marker_was_ever_written(monkeypatch, tmp_path):
    _healthy(monkeypatch)
    result = h.preflight(str(tmp_path / "never.json"), now=NOW)
    assert result["prior_marker"] == h.MARKER_ABSENT
    assert result["warnings"] == []


def test_main_diagnose_on_an_unreadable_marker_says_so(monkeypatch, tmp_path, capsys):
    _healthy(monkeypatch)
    path = str(tmp_path / "h.json")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write('{"epoch": 1799999')
    code = h.main(["--diagnose", "--state", path])
    out = capsys.readouterr().out
    assert code == 0  # a mangled marker is still never a failed job
    assert "unreadable" in out
    assert "no preflight marker" not in out  # the file is there; do not deny it


def test_preflight_names_a_previous_run_that_never_closed(monkeypatch, tmp_path):
    """The case the tool exists for: the previous job stopped existing, so its
    post-mortem never ran. Only the next run's preflight can still see it."""
    _healthy(monkeypatch)
    path = str(tmp_path / "h.json")
    h.write_state(
        {"epoch": NOW - 5400, "iso": "x", "mem_mb": 200.0, "disk_gb": 1.0,
         "boot_epoch": NOW - 7200, "host": "RUNNER"},
        path,
    )
    result = h.preflight(path, now=NOW)
    assert result["prior_unclosed"]["age_s"] == 5400
    assert any(
        "previous run on this box started" in w
        and "never wrote a post-mortem" in w
        and "1 h 30 min ago" in w
        and "not a verdict about the code" in w
        for w in result["warnings"]
    )
    # A prior dead run is evidence about the box, not a resource breach: it must
    # not flip `below_floor` and must never gate anything.
    assert result["below_floor"] is False


def test_preflight_is_silent_when_the_previous_run_closed(monkeypatch, tmp_path):
    _healthy(monkeypatch)
    path = str(tmp_path / "h.json")
    h.write_state(
        {"epoch": NOW - 5400, "iso": "x", "mem_mb": 8000.0, "disk_gb": 50.0,
         "boot_epoch": NOW - 7200, "closed_epoch": NOW - 5300},
        path,
    )
    result = h.preflight(path, now=NOW)
    assert result["prior_unclosed"] is None
    assert result["warnings"] == []


def test_diagnose_closes_the_marker_it_was_given(monkeypatch, tmp_path):
    _healthy(monkeypatch)
    path = str(tmp_path / "h.json")
    h.write_state({"epoch": NOW - 600, "iso": "x", "mem_mb": 8000.0}, path)
    h.main(["--diagnose", "--state", path])
    state = h.read_state(path)
    assert state["closed_epoch"] is not None
    assert state["verdict"] == h.VERDICT_HEALTHY
    # ...and the next preflight therefore has nothing to report
    assert h.marker_status(path, NOW) == (h.MARKER_CLOSED, None)


def test_main_diagnose_on_success_is_one_quiet_line(monkeypatch, tmp_path, capsys):
    _healthy(monkeypatch)
    path = str(tmp_path / "h.json")
    h.write_state({"epoch": NOW - 600, "iso": "x", "mem_mb": 8000.0}, path)
    code = h.main(["--diagnose", "--job-status", "success", "--state", path])
    out = capsys.readouterr().out
    assert code == 0
    assert h.VERDICT_PASSED in out
    assert "::notice" not in out  # a green run must not grow a diagnostics panel
    assert h.read_state(path)["verdict"] == h.VERDICT_PASSED
    assert h.read_state(path)["closed_epoch"] is not None


def test_diagnose_judges_the_run_by_its_start_not_only_its_end(monkeypatch, tmp_path):
    """The marker is the only surviving record of how starved the box was when
    the job began, so `diagnose` has to read it — not just re-measure and hope
    the pressure is still there."""
    path = str(tmp_path / "h.json")
    h.write_state({"epoch": NOW - 600, "iso": "x", "mem_mb": 549.8, "disk_gb": 21.9}, path)
    _healthy(monkeypatch, mem=1545.0, disk=16.7)
    result = h.diagnose(path)
    assert result["verdict"] == h.VERDICT_RESOURCES
    assert "550 MB free RAM at start" in result["sentence"]
    # ...and through main(), both readings end up in the marker, so the next
    # reader never sees "mem_mb: 549" beside an "environment_healthy" verdict.
    assert h.main(["--diagnose", "--state", path]) == 0
    closed = h.read_state(path)
    assert closed["verdict"] == h.VERDICT_RESOURCES
    assert closed["mem_mb"] == 549.8
    assert closed["closed_mem_mb"] == 1545.0
    assert closed["closed_disk_gb"] == 16.7


def test_diagnose_without_a_start_reading_can_still_blame_the_code(
    monkeypatch, tmp_path
):
    # A job that failed before preflight wrote no numbers: no evidence of
    # starvation either, so the healthy-end verdict stands.
    path = str(tmp_path / "h.json")
    h.write_state({"epoch": NOW - 600, "iso": "x"}, path)
    _healthy(monkeypatch)
    assert h.diagnose(path)["verdict"] == h.VERDICT_HEALTHY


def test_diagnose_survives_mangled_start_numbers(monkeypatch, tmp_path):
    path = str(tmp_path / "h.json")
    h.write_state(
        {"epoch": NOW - 600, "iso": "x", "mem_mb": "lots", "disk_gb": None}, path
    )
    _healthy(monkeypatch)
    assert h.diagnose(path)["verdict"] == h.VERDICT_HEALTHY


def test_main_diagnose_names_a_starved_start_instead_of_the_code(
    monkeypatch, tmp_path, capsys
):
    state_path = str(tmp_path / "h.json")
    h.write_state(
        {"epoch": NOW - 600, "iso": "x", "mem_mb": 549.8, "disk_gb": 21.9}, state_path
    )
    _healthy(monkeypatch, mem=1545.0, disk=16.7)
    assert h.main(["--diagnose", "--state", state_path]) == 0
    out = capsys.readouterr().out
    assert h.VERDICT_RESOURCES in out
    assert "at start" in out
    assert "code failure" not in out

    _healthy(monkeypatch)
    path = str(tmp_path / "h.json")
    h.write_state({"epoch": NOW - 600, "iso": "x", "mem_mb": 8000.0}, path)
    code = h.main(["--diagnose", "--job-status", "success", "--state", path])
    out = capsys.readouterr().out
    assert code == 0
    assert h.VERDICT_PASSED in out
    assert "::notice" not in out  # a green run must not grow a diagnostics panel
    assert h.read_state(path)["verdict"] == h.VERDICT_PASSED
    assert h.read_state(path)["closed_epoch"] is not None


def test_main_diagnose_on_cancel_names_the_cancel(monkeypatch, tmp_path, capsys):
    _healthy(monkeypatch)
    path = str(tmp_path / "h.json")
    h.write_state({"epoch": NOW - 600, "iso": "x", "mem_mb": 8000.0}, path)
    code = h.main(["--diagnose", "--job-status", "cancelled", "--state", path])
    out = capsys.readouterr().out
    assert code == 0
    assert h.VERDICT_CANCELLED in out
    assert "cancelled by the workflow" in out
    assert h.read_state(path)["closed_epoch"] is not None


def test_main_diagnose_names_a_failure_for_a_human(monkeypatch, tmp_path, capsys):
    _healthy(monkeypatch)
    path = str(tmp_path / "h.json")
    h.write_state({"epoch": NOW - 600, "iso": "x", "mem_mb": 8000.0}, path)
    code = h.main(["--diagnose", "--job-status", "failure", "--state", path])
    out = capsys.readouterr().out
    assert code == 0
    assert "::notice title=runner health::" in out
    assert "code failure" in out
    assert h.read_state(path)["verdict"] == h.VERDICT_HEALTHY


def test_main_diagnose_says_when_the_job_died_before_preflight(
    monkeypatch, tmp_path, capsys
):
    _healthy(monkeypatch)
    path = str(tmp_path / "absent.json")
    code = h.main(["--diagnose", "--state", path])
    out = capsys.readouterr().out
    assert code == 0
    assert "no preflight marker" in out  # that run has a log; do not imply otherwise

