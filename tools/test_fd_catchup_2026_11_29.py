"""2026-11-29: the football-data copy went 5 days stale because a missed 05:30 cron left no trace.
Every fetch run now stamps last_run.json; the engine says so when the copy is old."""
import datetime as dt
import json

from tools import hfpts_engine_v6 as E
from tools.test_fetch_football_data_uk import MAIN, U, Fake, go


def _stamp(tmp):
    return json.loads((tmp / "football_data_uk" / "last_run.json").read_text(encoding="utf-8"))


def test_every_run_writes_a_freshness_stamp_even_when_nothing_changed(tmp_path):
    fake = Fake({U: [(200, MAIN.encode(), {"ETag": '"abc"'}), (304, b"", {})]})
    go(tmp_path, fake)
    first = _stamp(tmp_path)
    assert first["downloaded"] == 1 and first["complete"] is True and first["at"]
    go(tmp_path, fake)                                   # all-304 run: manifest and matches untouched, stamp renewed
    second = _stamp(tmp_path)
    assert second["downloaded"] == 0 and second["unchanged"] == 1 and second["at"] >= first["at"]


def test_a_run_stopped_by_its_time_budget_is_marked_incomplete(tmp_path):
    fake = Fake({U: [(200, MAIN.encode(), {})]})
    go(tmp_path, fake, budget_s=0.0)
    assert _stamp(tmp_path)["complete"] is False


def test_engine_reports_a_stale_or_unstamped_copy(tmp_path):
    root = tmp_path / "football_data_uk"
    root.mkdir()
    assert "no fetch stamp" in E.fd_db_staleness(tmp_path)
    now = dt.datetime(2026, 11, 29, 6, 0, tzinfo=dt.timezone.utc)
    (root / "last_run.json").write_text(json.dumps({"at": (now - dt.timedelta(hours=5)).isoformat()}), encoding="utf-8")
    assert E.fd_db_staleness(tmp_path, now=now) == ""
    (root / "last_run.json").write_text(json.dumps({"at": (now - dt.timedelta(days=5)).isoformat()}), encoding="utf-8")
    assert "120 h ago" in E.fd_db_staleness(tmp_path, now=now)
