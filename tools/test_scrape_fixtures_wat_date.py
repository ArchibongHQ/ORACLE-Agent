"""[2026-10-22 00:05-WAT incident] The acquisition's "today" must be the WAT day.

The 00:05 WAT daily chain runs at 23:05Z, when the UTC date is still the
PREVIOUS day. Keying the scrape off the UTC date made that chain re-scrape the
outgoing card (3 events, apiTotalNum=7) while the worker's `watDateString`, the
`dt=` partitions and the fixture report all asked for the new day. The lake
writer then (correctly) refused the 3-row write over 10-21's 183 rows, no
`dt=2026-10-22` partition ever appeared, and the report stamped `no-fixtures`
for a day nobody had looked at.

These tests pin the boundary directly: same instant, two different answers, and
the WAT one is the one the pipeline keys on.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from scrape_fixtures import _utc_today, _wat_today


def test_wat_today_is_utc_today_outside_the_midnight_window() -> None:
    # 08:30Z = 09:30 WAT, the morning acquisition slot: no ambiguity.
    instant = datetime(2026, 10, 21, 8, 30, tzinfo=timezone.utc)
    assert _wat_today(instant) == "2026-10-21"
    assert _utc_today() == datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")


def test_wat_today_rolls_over_an_hour_before_utc() -> None:
    # 23:05Z on the 21st is 00:05 WAT on the 22nd — the exact instant the daily
    # chain starts. The scrape must ask for the 22nd.
    instant = datetime(2026, 10, 21, 23, 5, tzinfo=timezone.utc)
    assert _wat_today(instant) == "2026-10-22"


def test_wat_today_covers_the_whole_boundary_window() -> None:
    for minute_utc in range(0, 60, 7):
        instant = datetime(2026, 10, 21, 23, minute_utc, tzinfo=timezone.utc)
        assert _wat_today(instant) == "2026-10-22", minute_utc
    # 00:00Z on the 22nd is 01:00 WAT on the 22nd — still the same WAT day.
    assert _wat_today(datetime(2026, 10, 22, 0, 0, tzinfo=timezone.utc)) == "2026-10-22"


def test_wat_today_treats_a_naive_datetime_as_utc() -> None:
    naive = datetime(2026, 10, 21, 23, 30)
    assert _wat_today(naive) == "2026-10-22"


def test_wat_today_is_not_pinned_to_a_dst_boundary() -> None:
    # WAT has no DST: UTC+1 holds in both hemispheres' summer/winter dates.
    winter = datetime(2026, 1, 15, 23, 30, tzinfo=timezone.utc)
    summer = datetime(2026, 7, 15, 23, 30, tzinfo=timezone.utc)
    assert _wat_today(winter) == "2026-01-16"
    assert _wat_today(summer) == "2026-07-16"
    # And a UTC-midnight instant is always the same WAT day, never the next one.
    midnight = datetime(2026, 7, 15, 0, 0, tzinfo=timezone.utc)
    assert _wat_today(midnight) == midnight.strftime("%Y-%m-%d")


def test_daily_store_wat_today_agrees_with_the_scraper() -> None:
    """The `--date` the worker actually passes comes from `daily_store.wat_today`
    (acquire_daily.py:662), NOT from this module's default — so the two MUST
    agree. Fixing only one of them was the near-miss on 2026-10-22: the scraper
    default was corrected while acquire_daily.py still passed `utc_today()`."""
    import daily_store as ds

    assert ds.wat_today() == _wat_today()
    # At the 23:05Z boundary the WAT day is exactly one day ahead of the UTC day —
    # the discrepancy that made the 00:05 chain scrape the wrong card.
    instant = datetime(2026, 10, 21, 23, 5, tzinfo=timezone.utc)
    assert _wat_today(instant) == "2026-10-22"
    assert instant.strftime("%Y-%m-%d") == "2026-10-21"
