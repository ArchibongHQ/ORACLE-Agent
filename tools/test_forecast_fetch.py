"""Tests for L2: the match-day forecast at the real stadium coordinates
(scrape_fixtures._forecast_for_venue, Open-Meteo, keyless).

Fully offline: urllib.request.urlopen is monkeypatched. The happy-path payload is
a REAL capture (tools/fixtures/open_meteo/forecast_sample.json, Groupama Arena
47.4753,19.0961, 2026-10-17 15:00-17:00 UTC, fetched 2026-10-17). Payloads
labelled SYNTHETIC exist only to exercise branches a calm real day cannot (rain,
snow, storm, missing hours).
"""
import json
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import pytest

try:
    import scrape_fixtures as sf
except ImportError:  # repo root on sys.path instead of tools/
    from tools import scrape_fixtures as sf

FIX = Path(__file__).parent / "fixtures"
REAL = json.loads((FIX / "open_meteo" / "forecast_sample.json").read_text(encoding="utf-8"))
COORDS = (47.4753, 19.0961)
KICKOFF = "2026-10-17T15:00:00Z"
HOUR = datetime(2026, 10, 17, 15, 0, tzinfo=timezone.utc)


class _Resp:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    monkeypatch.delenv("ORACLE_FETCH_FORECAST", raising=False)
    monkeypatch.setattr(sf, "_FORECAST_CACHE", {})
    monkeypatch.setattr(sf, "_FORECAST_FAILED", set())
    monkeypatch.setattr(sf, "_FORECAST_STATE", {"consec_fails": 0})
    monkeypatch.setattr(sf, "_FORECAST_PACE", 0)
    monkeypatch.setattr(sf, "_save_forecast_cache", lambda cache: None)


def _serve(monkeypatch, payload):
    calls = []

    def fake(req, timeout=None):
        calls.append((req.full_url, timeout, sf._FORECAST_LOCK.locked()))
        return _Resp(payload)

    monkeypatch.setattr(urllib.request, "urlopen", fake)
    return calls


def _no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network must not be called")

    monkeypatch.setattr(urllib.request, "urlopen", boom)


def _synthetic(wind, precip, temp, code):
    times = ["2026-10-17T15:00", "2026-10-17T16:00", "2026-10-17T17:00"]
    return {
        "hourly": {
            "time": times,
            "temperature_2m": temp,
            "wind_speed_10m": wind,
            "precipitation": precip,
            "weather_code": code,
        }
    }


def test_url_builder_exact_query_string():
    assert sf._forecast_url(COORDS, HOUR) == (
        "https://api.open-meteo.com/v1/forecast?latitude=47.4753&longitude=19.0961"
        "&hourly=temperature_2m,wind_speed_10m,precipitation,weather_code"
        "&start_hour=2026-10-17T15:00&end_hour=2026-10-17T17:00&timezone=UTC"
    )


def test_kickoff_hour_is_floored_and_converted_to_utc():
    assert sf._forecast_kickoff_hour("2026-10-17T15:45:00Z") == HOUR
    assert sf._forecast_kickoff_hour("2026-10-17T17:00:00+02:00") == HOUR
    assert sf._forecast_kickoff_hour("2026-10-17T15:00:00") == HOUR  # naive = UTC
    assert sf._forecast_kickoff_hour("garbage") is None
    assert sf._forecast_kickoff_hour(None) is None


def test_parse_real_capture():
    out = sf._parse_forecast(REAL, HOUR)
    assert out == {
        "source": "open-meteo",
        "forHour": "2026-10-17T15:00",
        "windKph": 8.3,  # max of 6.5 / 8.3 / 7.9
        "precipMm": 0.0,  # 0 + 0 + 0
        "tempC": 19.0,  # AT the kickoff hour, not the window
        "weatherCode": 0,
    }


def test_parse_synthetic_window_aggregation():
    payload = _synthetic([10, 55.4, 20], [1.2, 3.0, 0.55], [8.0, 7.0, 6.0], [61, 82, 3])
    out = sf._parse_forecast(payload, HOUR)
    assert out["windKph"] == 55.4 and out["precipMm"] == 4.75
    assert out["tempC"] == 8.0 and out["weatherCode"] == 82


def test_parse_missing_kickoff_hour_returns_none():
    payload = _synthetic([1, 2, 3], [0, 0, 0], [1, 1, 1], [0, 0, 0])
    later = datetime(2026, 10, 17, 18, 0, tzinfo=timezone.utc)
    assert sf._parse_forecast(payload, later) is None
    assert sf._parse_forecast({}, HOUR) is None
    assert sf._parse_forecast({"hourly": {"time": "x"}}, HOUR) is None


def test_parse_nulls_are_omitted_not_zeroed():
    payload = _synthetic([None, None, None], [0.4, None, 0.1], [None, 5, 5], [None, None, None])
    out = sf._parse_forecast(payload, HOUR)
    assert "windKph" not in out and "tempC" not in out and "weatherCode" not in out
    assert out["precipMm"] == 0.5
    assert sf._parse_forecast(_synthetic([None] * 3, [None] * 3, [1] * 3, [0] * 3), HOUR) is None


def test_forecast_for_venue_real_capture_and_lock_not_held(monkeypatch):
    calls = _serve(monkeypatch, REAL)
    out = sf._forecast_for_venue(COORDS, KICKOFF)
    assert out["windKph"] == 8.3 and out["tempC"] == 19.0 and out["source"] == "open-meteo"
    assert len(calls) == 1
    url, timeout, locked = calls[0]
    assert url == sf._forecast_url(COORDS, HOUR)
    assert timeout == sf._FORECAST_TIMEOUT and locked is False  # HTTP outside the lock


def test_cache_hit_makes_zero_network_calls(monkeypatch):
    calls = _serve(monkeypatch, REAL)
    first = sf._forecast_for_venue(COORDS, KICKOFF)
    assert len(calls) == 1
    _no_network(monkeypatch)
    again = sf._forecast_for_venue((47.4760, 19.0970), "2026-10-17T15:30:00Z")  # same 2dp cell + hour
    assert again == first


def test_stale_cache_entry_is_refetched(monkeypatch):
    calls = _serve(monkeypatch, REAL)
    sf._forecast_for_venue(COORDS, KICKOFF)
    for entry in sf._FORECAST_CACHE.values():
        entry["at"] -= sf._FORECAST_TTL_SEC + 1
    sf._forecast_for_venue(COORDS, KICKOFF)
    assert len(calls) == 2


def test_flag_off_makes_zero_calls(monkeypatch):
    _no_network(monkeypatch)
    for value in ("off", "OFF", "0", "false", "no"):
        monkeypatch.setenv("ORACLE_FETCH_FORECAST", value)
        assert sf._forecast_for_venue(COORDS, KICKOFF) is None


def test_no_coordinates_or_bad_kickoff_is_none_without_error(monkeypatch):
    _no_network(monkeypatch)
    assert sf._forecast_for_venue(None, KICKOFF) is None
    assert sf._forecast_for_venue(COORDS, None) is None
    assert sf._forecast_for_venue(COORDS, "not a date") is None


def test_beyond_horizon_is_none_without_a_call(monkeypatch):
    _no_network(monkeypatch)
    assert sf._forecast_for_venue(COORDS, "2099-01-01T15:00:00Z") is None


def test_http_error_returns_none_and_breaker_opens(monkeypatch):
    calls = []

    def boom(req, timeout=None):
        calls.append(sf._FORECAST_LOCK.locked())
        raise urllib.error.HTTPError(req.full_url, 503, "down", {}, None)

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    for i in range(6):
        assert sf._forecast_for_venue((40.0 + i, 10.0), KICKOFF) is None
    assert len(calls) == sf._FORECAST_MAX_CONSEC_FAILS == 3
    assert not any(calls)  # never inside the lock


def test_http_400_out_of_range_does_not_trip_the_breaker(monkeypatch):
    calls = []

    def rejected(req, timeout=None):
        calls.append(1)
        raise urllib.error.HTTPError(req.full_url, 400, "out of range", {}, None)

    monkeypatch.setattr(urllib.request, "urlopen", rejected)
    for i in range(5):
        assert sf._forecast_for_venue((40.0 + i, 10.0), KICKOFF) is None
    assert len(calls) == 5 and sf._FORECAST_STATE["consec_fails"] == 0


def test_failed_key_is_not_retried_in_the_same_run(monkeypatch):
    calls = []

    def boom(req, timeout=None):
        calls.append(1)
        raise OSError("down")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    assert sf._forecast_for_venue(COORDS, KICKOFF) is None
    assert sf._forecast_for_venue(COORDS, KICKOFF) is None
    assert len(calls) == 1


def test_missing_hour_in_response_is_none(monkeypatch):
    _serve(monkeypatch, _synthetic([1, 2, 3], [0, 0, 0], [1, 1, 1], [0, 0, 0]) | {"hourly": {"time": ["2026-10-17T09:00"]}})
    assert sf._forecast_for_venue(COORDS, KICKOFF) is None


# -- the producer: _parse_conditions folds the forecast into the keys the engine reads --

def _mi():
    return json.loads((FIX / "gismo" / "match_info_74172968.json").read_text(encoding="utf-8"))


def test_conditions_from_real_capture_use_engine_key_names():
    fc = sf._parse_forecast(REAL, HOUR)
    out = sf._parse_conditions(_mi(), forecast=fc)
    assert out["wind_kmh"] == 8.3 and out["precip_mm"] == 0.0 and out["temp_c"] == 19.0
    assert "weather_code" not in out  # WMO 0 (clear) is not a bad-weather label


@pytest.mark.parametrize(
    "wmo,label",
    [(65, "heavy rain"), (82, "heavy rain"), (73, "snow"), (86, "snow"), (95, "storm"), (99, "storm")],
)
def test_wmo_code_becomes_the_label_the_engine_matches(wmo, label):
    out = sf._parse_conditions(_mi(), forecast={"windKph": 10.0, "precipMm": 0.0, "tempC": 8.0, "weatherCode": wmo})
    assert out["weather_code"] == label


def test_wmo_calm_codes_and_derived_label_precedence():
    mi = _mi()
    for wmo in (0, 3, 51, 61, 80):
        assert "weather_code" not in sf._parse_conditions(mi, forecast={"windKph": 5.0, "precipMm": 0.2, "tempC": 9.0, "weatherCode": wmo})
    # the existing deterministic derivation keeps precedence over the WMO label
    both = sf._parse_conditions(mi, forecast={"precipMm": 6.0, "tempC": 9.0, "weatherCode": 95})
    assert both["weather_code"] == "heavy rain"


def test_engine_and_verifier_read_what_the_producer_writes():
    """Producer -> consumers: a windy / stormy forecast flips both conditions votes."""
    from tools.oracle_engine.source_families import conditions_under_vote as eng_vote
    from tools.oracle_verify import method as ver
    from tools.oracle_verify.data import load_params

    windy = sf._parse_conditions(_mi(), forecast={"windKph": 45.0, "precipMm": 0.0, "tempC": 9.0})
    stormy = sf._parse_conditions(_mi(), forecast={"windKph": 5.0, "precipMm": 0.0, "tempC": 9.0, "weatherCode": 96})
    calm = sf._parse_conditions(_mi(), forecast=sf._parse_forecast(REAL, HOUR))
    params = load_params()
    for conds, expected in ((windy, True), (stormy, True), (calm, False)):
        ev = {"stats": {"conditions": conds}}
        assert eng_vote(ev) is expected
        assert ver.conditions_under_vote(ev, params) is expected


# -- the call site --

def _detail(monkeypatch, forecast_arg, venue_forecast):
    mi = _mi()
    monkeypatch.setattr(sf, "_SB_PACE", 0)
    monkeypatch.setattr(sf, "_sb_get", lambda *a, **k: None)
    monkeypatch.setattr(sf, "_gismo_doc", lambda path, *a, **k: mi if path.startswith("match_info/") else None)
    monkeypatch.setattr(sf, "_elevation_m", lambda c: None)
    seen = []

    def fake_forecast(coords, kickoff):
        seen.append((coords, kickoff))
        return venue_forecast

    monkeypatch.setattr(sf, "_forecast_for_venue", fake_forecast)
    detail = sf._fetch_fixture_detail("sr:match:74172968", KICKOFF, "H", "A", forecast=forecast_arg)
    return detail, seen


def test_call_site_fills_conditions_when_legacy_table_gave_nothing(monkeypatch):
    detail, seen = _detail(monkeypatch, None, {"windKph": 47.0, "precipMm": 0.0, "tempC": 9.0, "weatherCode": 3})
    assert seen == [((47.475278, 19.096111), KICKOFF)]  # the REAL stadium googlecoords
    assert detail["stats"]["conditions"]["wind_kmh"] == 47.0


def test_call_site_legacy_table_wins_and_forecast_not_requested(monkeypatch):
    legacy = {"windKph": 12.0, "precipMm": 0.0, "tempC": 10.0}
    detail, seen = _detail(monkeypatch, legacy, {"windKph": 99.0})
    assert seen == []
    assert detail["stats"]["conditions"]["wind_kmh"] == 12.0
