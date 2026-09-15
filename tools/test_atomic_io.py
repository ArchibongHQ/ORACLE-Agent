"""[2026-09-15] Tests for tools/atomic_io.atomic_replace_with_retry — the
Windows file-lock resilience fix for the 09:30-WAT acquire crash (WinError 32
on os.replace of the sportybet sidecar while a concurrent process held the
destination open).

Run: python tools/test_atomic_io.py
No network.
"""
import os
import tempfile
import unittest
from unittest import mock

import atomic_io
from atomic_io import atomic_replace_with_retry


class TestAtomicReplaceWithRetry(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.src = os.path.join(self.tmpdir.name, "part.json.tmp")
        self.dst = os.path.join(self.tmpdir.name, "part.json")
        with open(self.src, "w", encoding="utf-8") as f:
            f.write("{}")

    def _winerr(self, code):
        exc = PermissionError(13, "The process cannot access the file because "
                                  "it is being used by another process")
        exc.winerror = code
        return exc

    def test_succeeds_immediately_when_no_lock(self):
        atomic_replace_with_retry(self.src, self.dst)
        self.assertTrue(os.path.exists(self.dst))
        self.assertFalse(os.path.exists(self.src))

    @mock.patch.object(atomic_io.time, "sleep")
    def test_retries_transient_winerror_32_then_succeeds(self, sleep_mock):
        # First two replaces hit the transient lock, third succeeds.
        with mock.patch.object(atomic_io.os, "replace",
                               side_effect=[self._winerr(32), self._winerr(33), None]) as rep:
            atomic_replace_with_retry(self.src, self.dst, attempts=5, base_delay=0.25)
        self.assertEqual(rep.call_count, 3)
        # Backoff: 0.25 * 2**0, 0.25 * 2**1
        sleep_mock.assert_has_calls([mock.call(0.25), mock.call(0.5)])

    @mock.patch.object(atomic_io.time, "sleep")
    def test_raises_after_exhausting_attempts(self, sleep_mock):
        with mock.patch.object(atomic_io.os, "replace",
                               side_effect=self._winerr(32)) as rep:
            with self.assertRaises(PermissionError):
                atomic_replace_with_retry(self.src, self.dst, attempts=3, base_delay=0.25)
        self.assertEqual(rep.call_count, 3)
        self.assertEqual(sleep_mock.call_count, 2)  # no sleep after the final attempt

    def test_non_retryable_permission_error_raises_immediately(self):
        # winerror 5 (ACCESS_DENIED) is a real error — no retry, no sleep.
        with mock.patch.object(atomic_io.os, "replace",
                               side_effect=self._winerr(5)) as rep:
            with self.assertRaises(PermissionError):
                atomic_replace_with_retry(self.src, self.dst, attempts=5)
        self.assertEqual(rep.call_count, 1)

    def test_non_permission_oserror_raises_immediately(self):
        with mock.patch.object(atomic_io.os, "replace",
                               side_effect=FileNotFoundError("no tmp")) as rep:
            with self.assertRaises(FileNotFoundError):
                atomic_replace_with_retry(self.src, self.dst, attempts=5)
        self.assertEqual(rep.call_count, 1)

    def test_attempts_floor_is_one(self):
        # attempts<1 must still attempt once, not silently no-op.
        with mock.patch.object(atomic_io.os, "replace", side_effect=self._winerr(32)) as rep:
            with self.assertRaises(PermissionError):
                atomic_replace_with_retry(self.src, self.dst, attempts=0)
        self.assertEqual(rep.call_count, 1)


if __name__ == "__main__":
    unittest.main()
