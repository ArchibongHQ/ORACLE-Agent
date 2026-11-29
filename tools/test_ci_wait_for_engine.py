"""CI wait-for-engine guard: waits only for a LIVE lock holder, never fails the build."""
import json
import os

from tools import ci_wait_for_engine as W


def _lock(root, name, pid):
    (root / ".tmp").mkdir(exist_ok=True)
    (root / ".tmp" / name).write_text(json.dumps({"pid": pid, "name": "acquire"}), encoding="utf-8")


def test_idle_when_no_lock_files(tmp_path):
    assert W.live_holders(tmp_path) == []
    assert W.wait(tmp_path, 10, 1, sleep=lambda s: None, say=lambda m: None) is True


def test_a_stale_lock_from_a_dead_pid_is_ignored(tmp_path):
    _lock(tmp_path, "oracle_report.lock", 2_000_000_000)
    assert W.live_holders(tmp_path) == []


def test_a_live_holder_is_waited_for_then_released(tmp_path):
    _lock(tmp_path, "oracle_acquire.lock", os.getpid())
    clock = {"t": 0.0}
    said = []

    def sleep(s):
        clock["t"] += s
        if clock["t"] >= 90:                      # the production run ends after 90 s
            (tmp_path / ".tmp" / "oracle_acquire.lock").unlink()

    assert W.wait(tmp_path, 2700, 30, sleep=sleep, now=lambda: clock["t"], say=said.append) is True
    assert said and "waiting" in said[0] and "idle" in said[-1]


def test_the_wait_is_capped_and_the_job_proceeds(tmp_path):
    _lock(tmp_path, "oracle_report.lock", os.getpid())
    clock = {"t": 0.0}

    def sleep(s):
        clock["t"] += s

    assert W.wait(tmp_path, 100, 30, sleep=sleep, now=lambda: clock["t"], say=lambda m: None) is False


def test_main_never_fails_even_on_a_bad_root():
    assert W.main(["--prod-root", "Z:/does/not/exist", "--max-wait-s", "1", "--poll-s", "1"]) == 0
