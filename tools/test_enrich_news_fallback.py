"""Tests for enrich_news.py's 2026-09-20 B1 fix — teams_for_date's sidecar
fallback. The 09-20 zero-match day: a back-online re-acquisition rewrote the
lake `fixtures` partition while enrichment was starting, so
ds.read_table("fixtures", date) returned [] and every source logged
teams_matched:0/0 (rows:0) despite a fully-populated sidecar. These tests pin:
lake-first precedence, sidecar fallback on empty/absent lake, date-consistency
gate on the sidecar, and malformed-row tolerance.

[2026-09-24 Q3-B4] Daily regression pin — `enriched > 0` must hold whenever the
team universe is non-empty. The guard-chain around the final print is load
bearing (any exception between `rows` construction and `_write_news` zeroes
the daily news partition), so a test runs the REAL `enrich()` with every
source stubbed and asserts (a) the returned row count is > 0 and (b) the lake
partition is actually written with the same rows. Sources are monkeypatched
at module level so no network/browser/Playwright work happens.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("defusedxml")

try:
    import enrich_news as en
except ImportError:  # repo root on sys.path instead of tools/
    from tools import enrich_news as en  # type: ignore[no-redef]


def _write_sidecar(tmp_path: Path, date: str, events: list[dict]) -> Path:
    p = tmp_path / ".tmp" / "fixtures"
    p.mkdir(parents=True, exist_ok=True)
    p = p / "sportybet_today.json"
    p.write_text(json.dumps({"date": date, "events": events}), encoding="utf-8")
    return p


def _events() -> list[dict]:
    return [
        {"home": "Arsenal", "away": "Chelsea", "league": "Premier League", "marketCount": 1200},
        {"home": "Valencia", "away": "Real Sociedad", "league": "La Liga", "marketCount": 900},
    ]


class TestTeamsForDateSidecarFallback:
    def test_lake_rows_take_precedence(self, tmp_path, monkeypatch):
        monkeypatch.setattr(en, "ds", type("DS", (), {"read_table": staticmethod(lambda t, d: [{"home": "A", "away": "B", "league": "L", "market_count": 5}])})())
        monkeypatch.setattr(en, "_teams_from_sidecar", lambda d: pytest.fail("sidecar must not be consulted when the lake has rows"))
        teams = en.teams_for_date("2026-09-20")
        assert {t[0] for t in teams} == {"A", "B"}

    def test_empty_lake_falls_back_to_sidecar(self, tmp_path, monkeypatch):
        monkeypatch.setattr(en, "ds", type("DS", (), {"read_table": staticmethod(lambda t, d: [])})())
        monkeypatch.chdir(tmp_path)
        _write_sidecar(tmp_path, "2026-09-20", _events())
        teams = en.teams_for_date("2026-09-20")
        names = [t[0] for t in teams]
        assert set(names) == {"Arsenal", "Chelsea", "Valencia", "Real Sociedad"}
        assert all(t[1] is not None for t in teams)

    def test_sidecar_date_mismatch_is_ignored(self, tmp_path, monkeypatch):
        monkeypatch.setattr(en, "ds", type("DS", (), {"read_table": staticmethod(lambda t, d: [])})())
        monkeypatch.chdir(tmp_path)
        _write_sidecar(tmp_path, "2026-09-19", _events())  # yesterday's sidecar
        assert en.teams_for_date("2026-09-20") == []

    def test_missing_or_corrupt_sidecar_returns_empty_never_raises(self, tmp_path, monkeypatch):
        monkeypatch.setattr(en, "ds", type("DS", (), {"read_table": staticmethod(lambda t, d: [])})())
        monkeypatch.chdir(tmp_path)
        assert en.teams_for_date("2026-09-20") == []
        p = tmp_path / ".tmp" / "fixtures"
        p.mkdir(parents=True, exist_ok=True)
        (p / "sportybet_today.json").write_text("{not json", encoding="utf-8")
        assert en.teams_for_date("2026-09-20") == []

    def test_malformed_rows_are_skipped(self, tmp_path, monkeypatch):
        monkeypatch.setattr(en, "ds", type("DS", (), {"read_table": staticmethod(lambda t, d: [])})())
        monkeypatch.chdir(tmp_path)
        _write_sidecar(tmp_path, "2026-09-20", [
            {"home": "Good Home", "away": "Good Away", "league": "L", "marketCount": 10},
            {"home": "", "away": "NoHome", "league": "L", "marketCount": 10},
            {"home": 123, "away": "NumericHome", "league": "L", "marketCount": -5},
            {},
        ])
        teams = en.teams_for_date("2026-09-20")
        names = {t[0] for t in teams}
        # "" home is skipped, its valid away kept; non-string home skipped,
        # its away kept; empty dict contributes nothing.
        assert names == {"Good Home", "Good Away", "NoHome", "NumericHome"}


class TestEnrichPositiveRowPin:
    """[2026-09-24 Q3-B4] `enriched > 0` daily regression pin.

    Runs the REAL enrich() guard-chain with every network/browser source
    stubbed: one RSS hit for a single team (the cheapest row-producer) plus
    empty-but-present results for the other sources so the incremental-write
    path executes exactly as in production.
    """

    @staticmethod
    def _stub_sources(monkeypatch, hit_team: str = "Arsenal"):
        monkeypatch.setattr(en, "_load_env", lambda: {})
        monkeypatch.setattr(en, "_swarm", type("SW", (), {
            "browser_workload_health_gate": staticmethod(lambda: (True, "test-ok")),
        })())
        # production wraps the fetch in _bounded_sync(fn, timeout, default) —
        # execute fn synchronously so the transfermarkt row-path runs for real.
        monkeypatch.setattr(en, "_bounded_sync", lambda fn, timeout_s, default: fn())
        # [2026-10-03] production passes a caller-owned dict the fetch fills, so
        # a budget expiry keeps the feeds that loaded — the stub fills it too.
        monkeypatch.setattr(en, "_fetch_all_rss_feeds", lambda out: out.update({
            "bbc_sport": [{"title": f"{hit_team} seal late win", "link": "http://x",
                           "pubDate": "Mon, 01 Jan 2024 00:00:00 GMT",
                           "description": f"{hit_team} news"}],
        }) or out)
        # _DEDICATED_NEWS_FEEDS is emptied so the dedicated loop is a no-op;
        # _fetch_rss is stubbed to [] regardless so no feed fetch can escape
        # the sandbox even if a future edit re-adds a feed URL.
        monkeypatch.setattr(en, "_DEDICATED_NEWS_FEEDS", {})
        monkeypatch.setattr(en, "_fetch_rss", lambda url: [])

        async def _fake_browser(team_names, date_str, quiet, team_leagues=None):
            # mirrors production _run_browser_bounded's return SHAPE exactly:
            # a triple-keyed dict {google, fotmob, sofascore}. (The real
            # function never raises — it degrades each source to {} — so no
            # side effect to mirror beyond the shape.)
            assert isinstance(team_names, list) and team_names, \
                "browser batch must receive the non-empty team universe"
            return {"google": {}, "fotmob": {}, "sofascore": {}}

        monkeypatch.setattr(en, "_run_browser_bounded", _fake_browser)
        monkeypatch.setattr(en, "_transfermarkt", type("TM", (), {
            # production call is fetch_transfermarkt_batch(team_names, out=...)
            # [2026-10-03] — the stub keeps that exact shape so the pin
            # exercises the real call path, not a forgiving fake.
            "fetch_transfermarkt_batch": staticmethod(lambda names, *, out, budget_s=None: out),
        })())

    def test_enrich_returns_positive_rows_and_writes_partition(self, tmp_path, monkeypatch):
        written: list = []
        monkeypatch.setattr(en, "ds", type("DS", (), {
            "read_table": staticmethod(lambda t, d: [
                {"home": "Arsenal", "away": "Chelsea", "league": "Premier League",
                 "market_count": 1200},
            ]),
            "write_table": staticmethod(lambda t, d, rows: written.append((t, d, list(rows)))),
            # production stamps rows with ds.utc_now_stamp() before any source
            # runs — the stub mirrors it so the pin reaches the row-path.
            "utc_now_stamp": staticmethod(lambda: "2026-09-24T00:00:00Z"),
        })())
        self._stub_sources(monkeypatch)
        # NOTE — sandbox audit for reviewers: production enrich() touches
        # (1) ds.read_table/write_table/utc_now_stamp → stubbed above; (2)
        # _fetch_all_rss_feeds → stubbed; (3) _fetch_rss (dedicated feeds) →
        # dedicated loop iterates _DEDICATED_NEWS_FEEDS → emptied; (5) Transfermarkt
        # via _bounded_sync → executes stub returning {}; (6) browser batch
        # (google/fotmob/sofascore) → _fake_browser returns all-empty;
        # (7) _swarm.browser_workload_health_gate → stubbed ok; (8) perplexity
        # → use_perplexity=False skips fetch_perplexity entirely (api_key is ""
        # from the stubbed _load_env anyway). No network, no browser, no cost.
        rows = en.enrich("2026-09-24", use_perplexity=False, quiet=True)
        # (a) the daily `enriched:N` count is positive
        assert len(rows) > 0, "enrich() returned zero rows for a non-empty team universe"
        # (b) the positive rows actually reached the lake partition
        news_writes = [w for w in written if w[0] == "news" and w[1] == "2026-09-24"]
        assert news_writes, "no news partition write happened"
        assert len(news_writes[-1][2]) == len(rows)

    def test_empty_team_universe_still_writes_without_raising(self, tmp_path, monkeypatch):
        written: list = []
        monkeypatch.setattr(en, "ds", type("DS", (), {
            "read_table": staticmethod(lambda t, d: []),
            "write_table": staticmethod(lambda t, d, rows: written.append((t, d, list(rows)))),
            "utc_now_stamp": staticmethod(lambda: "2026-09-24T00:00:00Z"),
        })())
        monkeypatch.chdir(tmp_path)  # no sidecar here → truly empty universe
        self._stub_sources(monkeypatch)
        # NOTE: the browser-batch arg assertion only holds for a non-empty
        # universe — an empty run passes [] in production, so swap in the
        # permissive shape-only fake for this test.
        async def _fake_browser_empty_ok(team_names, date_str, quiet, team_leagues=None):
            return {"google": {}, "fotmob": {}, "sofascore": {}}

        monkeypatch.setattr(en, "_run_browser_bounded", _fake_browser_empty_ok)
        rows = en.enrich("2026-09-24", use_perplexity=False, quiet=True)
        assert rows == []
        assert written, "even an empty run must leave a (possibly empty) partition write"


# ── [2026-11-23 Issue 10] STRICT title-only relevance + U+FFFD guard ─────────

_GUARDIAN = {
    "title": "Thomas Frank\u2019s to-do list: lift mood, fix defence and fire up Sarr and Mateta",
    "link": "https://www.theguardian.com/football/2026/nov/17/thomas-frank-crystal-palace",
    "pubDate": "Tue, 17 Nov 2026 08:00:08 GMT",
    "description": "<p>newly installed Crystal Palace manager ... Brentford\u2019s training ground</p>",
}


def test_guardian_frank_story_is_rejected_for_brentford_and_crystal_palace():
    feeds = {"guardian_football": [_GUARDIAN]}
    assert en._rss_headlines_for_team("Brentford", feeds) == []
    assert en._rss_headlines_for_team("Crystal Palace", feeds) == []  # accepted trade-off


def test_short_club_names_match_and_ambiguous_core_never_does():
    """[review P2, 23 Nov] mirrors packages/runtime/test/newsRelevance.test.ts."""
    t = en.title_names_team
    assert t("Wolves sign midfielder", "Wolverhampton Wanderers")
    assert t("Spurs eye new keeper", "Tottenham Hotspur")
    assert t("Man Utd confirm injury", "Manchester United")
    assert t("Brighton boss on Welbeck", "Brighton & Hove Albion")
    assert not t("Inter Milan sign striker", "AC Milan")  # 'ac milan' must not become 'milan'
    assert t("AC Milan sign striker", "AC Milan")
    assert not t("Wolves sign midfielder", "Wolverhampton Wanderers U21")  # senior short name, not the youth side


def test_title_match_is_word_bounded_case_and_diacritics_insensitive():
    assert en.title_names_team("Atlético Madrid sign striker", "Atletico Madrid")
    assert en.title_names_team("BRENTFORD sweat on Mbeumo", "Brentford FC")
    assert not en.title_names_team("Brentfordshire derby", "Brentford")
    assert not en.title_names_team("Arsenal win", "Brentford")


def test_items_still_holding_u_fffd_are_dropped_and_counted():
    en.RSS_FFFD_DROPPED.clear()
    bad = {**_GUARDIAN, "title": "Brentford\ufffds new signing", "link": "x"}
    good = {**_GUARDIAN, "title": "Brentford\u2019s new signing", "link": "y"}
    hits = en._rss_headlines_for_team("Brentford", {"g": [bad, good]})
    assert [h["link"] for h in hits] == ["y"]
    assert len(en.RSS_FFFD_DROPPED) == 1