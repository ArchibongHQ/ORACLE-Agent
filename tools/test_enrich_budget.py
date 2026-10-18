"""[2026-10-03] Enrichment stop/scale fixes — offline, no network.

1. The gismo memo makes ONE request per query per pass, even when 8 threads
   ask for the same season document at once.
2. _sb_get retries a 429 once and classifies failures for telemetry.
3. The enrichment budget really stops the pass: queued fixtures are cancelled
   instead of all running anyway when the `with ThreadPoolExecutor` exits.
4. enrich_news keeps partial results when a source's budget expires.
5. budget_sec=0 disables the wall-clock stop (the --enrich-missing default
   since 2026-10-12): every fixture enriches, only failures ship None.
"""
from __future__ import annotations

import asyncio
import io
import threading
import time
import urllib.error

import pytest

import scrape_fixtures as sf


def test_gismo_memo_dedupes_concurrent_identical_queries(monkeypatch):
    calls: list[str] = []
    lock = threading.Lock()

    def fake_fetch(q):
        with lock:
            calls.append(q)
        time.sleep(0.05)  # hold the request open so the other threads pile up
        return {"q": q}

    monkeypatch.setattr(sf, "_gismo_doc_fetch", fake_fetch)
    sf._sb_timing_reset()
    results: list = []
    threads = [
        threading.Thread(target=lambda: results.append(sf._gismo_doc("stats_season_tables/1")))
        for _ in range(8)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert calls == ["stats_season_tables/1"]
    assert results == [{"q": "stats_season_tables/1"}] * 8
    # a new pass starts with an empty memo
    sf._sb_timing_reset()
    sf._gismo_doc("stats_season_tables/1")
    assert len(calls) == 2


def test_gismo_memo_caches_none(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(sf, "_gismo_doc_fetch", lambda q: calls.append(q))
    sf._sb_timing_reset()
    assert sf._gismo_doc("stats_season_dead/1") is None
    assert sf._gismo_doc("stats_season_dead/1") is None
    assert calls == ["stats_season_dead/1"]


def test_gismo_memo_retries_transient_failures(monkeypatch):
    calls: list[str] = []

    def fake_fetch(q):
        calls.append(q)
        return sf._GISMO_TRANSIENT if len(calls) == 1 else {"ok": 1}

    monkeypatch.setattr(sf, "_gismo_doc_fetch", fake_fetch)
    sf._sb_timing_reset()
    assert sf._gismo_doc("stats_season_tables/7") is None
    assert sf._gismo_doc("stats_season_tables/7") == {"ok": 1}
    assert sf._gismo_doc("stats_season_tables/7") == {"ok": 1}
    assert len(calls) == 2


def test_gismo_memo_skips_per_match_and_per_team_docs(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(sf, "_gismo_doc_fetch", lambda q: calls.append(q) or {"q": q})
    sf._sb_timing_reset()
    for q in ("match_info/1", "match_info/1", "stats_season_teamdisciplinary/9/3",
              "stats_season_teamdisciplinary/9/3"):
        sf._gismo_doc(q)
    assert len(calls) == 4
    assert sf._GISMO_MEMO == {}


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_sb_get_retries_429_once_then_succeeds(monkeypatch):
    attempts = {"n": 0}

    def fake_urlopen(req, timeout):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many", {"Retry-After": "0"}, None)
        return _Resp(b'{"ok": 1}')

    monkeypatch.setattr(sf.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(sf.time, "sleep", lambda s: None)
    _, hits = sf._sb_timing_reset()
    assert sf._sb_get("https://x/gismo/stats_team_info/1") == {"ok": 1}
    assert attempts["n"] == 2
    assert hits.get("__fail", 0) == 0


def test_sb_get_classifies_failures(monkeypatch):
    def fake_urlopen(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 429, "Too Many", {}, None)

    monkeypatch.setattr(sf.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(sf.time, "sleep", lambda s: None)
    _, hits = sf._sb_timing_reset()
    assert sf._sb_get("https://x/gismo/a/1") is None
    assert hits["__fail"] == 1
    assert hits["fail:http_429"] == 1
    assert sf._sb_fail_kind(TimeoutError()) == "timeout"
    assert sf._sb_fail_kind(urllib.error.URLError(TimeoutError())) == "timeout"
    assert sf._sb_fail_kind(urllib.error.URLError("dns")) == "conn"


def test_budget_cancels_queued_fixtures(monkeypatch):
    """With the budget already spent after the first fixture finishes, the pass
    must return without running the other queued fixtures."""
    for name in ("_load_xg_table", "_load_availability_table", "_load_referee_assignments_table",
                 "_load_injuries_table"):
        monkeypatch.setattr(sf, name, lambda *a, **k: {})
    monkeypatch.setattr(sf, "_load_weather_table", lambda events: {})
    monkeypatch.setattr(sf, "_load_referee_cards_table", lambda: ({}, {}))
    monkeypatch.setattr(sf.dns_bootstrap, "ensure", lambda hosts: None)
    monkeypatch.setattr(sf, "write_sportybet_sidecar", lambda *a, **k: None)
    monkeypatch.setattr(sf, "apply_xg_proxy", lambda row: None)
    monkeypatch.setenv("ORACLE_ENRICH_BUDGET_SEC", "60")

    started: list[str] = []
    lock = threading.Lock()

    def fake_detail(eid, *a, **kw):
        with lock:
            started.append(eid)
        time.sleep(0.2)
        return {"odds": {"x": 1}, "stats": {}, "statscoverage": None}

    monkeypatch.setattr(sf, "_fetch_fixture_detail", fake_detail)

    # Clock: real for setup, then jumps past the 60s budget once anything is done.
    real_time = time.time
    t0 = real_time()

    def fake_time():
        return t0 + (1000 if started else 0) + (real_time() - t0)

    monkeypatch.setattr(time, "time", fake_time)
    events = [{"eventId": f"e{i}", "home": f"H{i}", "away": f"A{i}", "kickoff_utc": f"2026-10-03T{i:02d}"}
              for i in range(40)]
    t_start = real_time()
    out = sf.enrich_sportybet_events(events, max_workers=2, date="2026-10-03")
    elapsed = real_time() - t_start
    monkeypatch.setattr(time, "time", real_time)

    assert len(out) == 40  # every fixture still ships (un-enriched ones as None)
    assert len(started) <= 4, f"queued fixtures kept running after the budget: {len(started)}"
    assert elapsed < 3
    assert sum(1 for r in out if r.get("odds") is None) >= 36


def test_unbounded_budget_runs_to_completion(monkeypatch):
    """budget_sec=0 (the --enrich-missing default since 2026-10-12) disables
    the wall-clock stop: every queued fixture enriches, only real failures
    ship un-enriched."""
    for name in ("_load_xg_table", "_load_availability_table", "_load_referee_assignments_table",
                 "_load_injuries_table"):
        monkeypatch.setattr(sf, name, lambda *a, **k: {})
    monkeypatch.setattr(sf, "_load_weather_table", lambda events: {})
    monkeypatch.setattr(sf, "_load_referee_cards_table", lambda: ({}, {}))
    monkeypatch.setattr(sf.dns_bootstrap, "ensure", lambda hosts: None)
    monkeypatch.setattr(sf, "write_sportybet_sidecar", lambda *a, **k: None)
    monkeypatch.setattr(sf, "apply_xg_proxy", lambda row: None)

    def fake_detail(eid, *a, **kw):
        time.sleep(0.05)
        return {"odds": {"x": 1}, "stats": {}, "statscoverage": None}

    monkeypatch.setattr(sf, "_fetch_fixture_detail", fake_detail)
    events = [{"eventId": f"e{i}", "home": f"H{i}", "away": f"A{i}", "kickoff_utc": f"2026-10-12T{i:02d}"}
              for i in range(20)]
    out = sf.enrich_sportybet_events(events, max_workers=2, date="2026-10-12", budget_sec=0)
    assert len(out) == 20
    assert sum(1 for r in out if r.get("odds") is not None) == 20


def test_env_zero_budget_is_unbounded(monkeypatch):
    """ORACLE_ENRICH_BUDGET_SEC=0 must mean unbounded, like budget_sec=0.

    The old ``max(60, int(env))`` turned 0 into a 60-second pass; the live
    10-18 scrape enriched 1 of 964 fixtures and aborted.
    """
    for name in ("_load_xg_table", "_load_availability_table", "_load_referee_assignments_table",
                 "_load_injuries_table"):
        monkeypatch.setattr(sf, name, lambda *a, **k: {})
    monkeypatch.setattr(sf, "_load_weather_table", lambda events: {})
    monkeypatch.setattr(sf, "_load_referee_cards_table", lambda: ({}, {}))
    monkeypatch.setattr(sf.dns_bootstrap, "ensure", lambda hosts: None)
    monkeypatch.setattr(sf, "write_sportybet_sidecar", lambda *a, **k: None)
    monkeypatch.setattr(sf, "apply_xg_proxy", lambda row: None)
    monkeypatch.setenv("ORACLE_ENRICH_BUDGET_SEC", "0")
    monkeypatch.setattr(sf, "_fetch_fixture_detail",
                        lambda eid, *a, **kw: {"odds": {"x": 1}, "stats": {}, "statscoverage": None})
    events = [{"eventId": f"e{i}", "home": f"H{i}", "away": f"A{i}",
               "kickoff_utc": f"2026-10-18T{i:02d}"} for i in range(12)]
    out = sf.enrich_sportybet_events(events, max_workers=2, date="2026-10-18")
    assert sum(1 for r in out if r.get("odds") is not None) == 12


def test_transfermarkt_budget_cancels_queued_teams(monkeypatch):
    import scrape_transfermarkt_live as tm

    started: list[str] = []
    lock = threading.Lock()

    def fake_team(team):
        with lock:
            started.append(team)
        time.sleep(0.2)
        return {"team": team}

    monkeypatch.setattr(tm, "fetch_transfermarkt_team", fake_team)
    out: dict = {}
    t0 = time.time()
    tm.fetch_transfermarkt_batch([f"T{i}" for i in range(40)], max_workers=2, out=out, budget_s=0.3)
    assert time.time() - t0 < 1.5
    time.sleep(0.5)  # let in-flight teams finish; nothing queued may start
    assert len(started) <= 6, f"queued teams kept running after the budget: {len(started)}"
    assert 1 <= len(out) <= 4


def test_enrich_news_browser_timeout_keeps_partial(monkeypatch):
    import enrich_news as en

    async def slow_google(teams, date_str, max_workers=None, out=None):
        out["Arsenal"] = {"text": "news"}
        await asyncio.sleep(10)

    async def slow_fotmob(teams, date=None, team_leagues=None, out=None, max_workers=None):
        out["Chelsea"] = {"x": 1}
        await asyncio.sleep(10)

    async def slow_sofa(teams, max_workers=None, out=None):
        out["Spurs"] = {"y": 1}
        await asyncio.sleep(10)

    monkeypatch.setattr(en, "_fetch_google_ai_batch", slow_google)
    monkeypatch.setattr(en._fotmob, "fetch_fotmob_batch", slow_fotmob)
    monkeypatch.setattr(en._sofascore, "fetch_sofascore_batch", slow_sofa)
    monkeypatch.setattr(en, "_GOOGLE_BUDGET_S", 0.05)
    monkeypatch.setattr(en, "_FOTMOB_BUDGET_S", 0.05)
    monkeypatch.setattr(en, "_SOFASCORE_BUDGET_S", 0.05)
    res = asyncio.run(en._run_browser_bounded(["Arsenal", "Chelsea", "Spurs"], "2026-10-03", True))
    assert list(res["google"]) == ["Arsenal"]
    assert list(res["fotmob"]) == ["Chelsea"]
    assert list(res["sofascore"]) == ["Spurs"]


def test_rss_fetch_fills_callers_dict(monkeypatch):
    import enrich_news as en

    monkeypatch.setattr(en, "_RSS_FEEDS", {"a": "u1", "b": "u2"})
    monkeypatch.setattr(en, "_fetch_rss", lambda url: [{"title": url}] if url == "u1" else [])
    live: dict = {}
    en._fetch_all_rss_feeds(live)
    assert live == {"a": [{"title": "u1"}]}


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
