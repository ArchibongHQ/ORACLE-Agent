"""[intel §6.4] Confirm/refute — the only path allowed to support a veto.

``confirmed=None`` means "we could not check" and must never be read as "refuted";
``False`` means the page was read and the quote was not on it. Those two outcomes lead to
different verdicts, so each is pinned separately here.

Nothing in this file opens a socket: every network seam (``fetch_fn``, ``urlopen``,
``browser_fetch``, ``robots_allows``, the throttle clock) is injected or monkeypatched.
That matters twice — CI has no network, and a test that fetched a real page would be
asserting on a page that can change under it.
"""
from __future__ import annotations

import urllib.error

import pytest

from tools.fixture_intel import verify_fetch as V

PAGE = ("<html><body><h1>Over 2.5 goals should land</h1>"
        "<p>The model gives a 70% chance to a high-scoring game tonight.</p></body></html>")


@pytest.fixture(autouse=True)
def _clean_caches():
    """robots/throttle state is module-level; one test must not colour the next."""
    V._ROBOTS.clear()
    V._LAST_HIT.clear()
    yield
    V._ROBOTS.clear()
    V._LAST_HIT.clear()


class _Resp:
    """The smallest thing ``fetch_url`` accepts as a urlopen response."""

    def __init__(self, status: int, body: bytes):
        self.status = status
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _fake_fetch(status: int = 200, text: str = PAGE, reason: str = ""):
    def fetch(_url: str) -> dict:
        return {"status": status, "text": text, "reason": reason}
    return fetch


# ── unverified is not refuted ────────────────────────────────────────────────
def test_a_claim_with_no_url_or_no_quote_is_unverified():
    """Absence of a source is not evidence against the pick."""
    assert V.confirm_claim({"quote": "something"}, fetch_fn=_fake_fetch()) == {
        "confirmed": None, "reason": "no_url"}
    assert V.confirm_claim({"url": "https://x.test/1"}, fetch_fn=_fake_fetch()) == {
        "confirmed": None, "reason": "no_quote"}
    assert V.confirm_claim({"url": "https://x.test/1", "quote": "   "},
                           fetch_fn=_fake_fetch()) == {"confirmed": None, "reason": "no_quote"}


def test_a_page_that_was_not_read_is_unverified_and_keeps_the_reason():
    """A timeout is "we could not check", and the reason travels so the audit row says so."""
    assert V.confirm_claim({"url": "https://x.test/1", "quote": "over 2.5 goals"},
                           fetch_fn=_fake_fetch(status=0, text="", reason="timeout")) == {
        "confirmed": None, "reason": "timeout"}
    assert V.confirm_claim({"url": "https://x.test/1", "quote": "over 2.5 goals"},
                           fetch_fn=_fake_fetch(status=200, text="", reason="")) == {
        "confirmed": None, "reason": "unreadable"}


def test_a_403_is_unverified_and_never_reaches_the_browser(monkeypatch):
    """The browser tier is for the real network path only.

    A test's ``fetch_fn`` must stay fake — otherwise a unit test would launch Chromium,
    and a 403 would silently become a different answer depending on what is installed.
    """
    def boom(_url: str, **_kw):
        raise AssertionError("browser_fetch must not run when fetch_fn was injected")

    monkeypatch.setattr(V, "browser_fetch", boom)
    assert V.confirm_claim({"url": "https://www.forebet.com/ru/", "quote": "over 2.5 goals"},
                           fetch_fn=_fake_fetch(status=403, text="")) == {
        "confirmed": None, "reason": "http_403"}
    assert V.confirm_claim({"url": "https://x.test/1", "quote": "over 2.5 goals"},
                           fetch_fn=_fake_fetch(status=429, text="")) == {
        "confirmed": None, "reason": "http_429"}


# ── confirmed vs refuted ────────────────────────────────────────────────────
def test_a_long_quote_on_the_page_confirms():
    quote = "The model gives a 70% chance to a high-scoring game tonight"
    assert V.confirm_claim({"url": "https://x.test/1", "quote": quote},
                           fetch_fn=_fake_fetch()) == {"confirmed": True, "reason": "quote_found"}


def test_a_SHORT_quote_on_the_page_confirms_too():
    """The regression this file was written for.

    The first version compared 6-token shingles on both sides, so any quote shorter than
    six words produced an empty shingle set and could never match — it came back
    ``confirmed=False``, i.e. "the page does not say this", about a sentence sitting on the
    page verbatim. ``False`` may support a veto, so that was a veto invented by a length
    bug, and no run would ever have shown it.
    """
    quote = "Over 2.5 goals"                       # 4 tokens, present verbatim
    assert V.confirm_claim({"url": "https://x.test/1", "quote": quote},
                           fetch_fn=_fake_fetch()) == {"confirmed": True, "reason": "quote_found"}


def test_case_and_punctuation_are_folded():
    quote = "over 2.5 goals should land"
    assert V.confirm_claim({"url": "https://x.test/1", "quote": quote.upper() + "!"},
                           fetch_fn=_fake_fetch())["confirmed"] is True


def test_a_quote_the_page_does_not_carry_is_refuted():
    """Read, checked, absent — the only shape that may argue against the pick."""
    assert V.confirm_claim({"url": "https://x.test/1", "quote": "a corner fest is coming"},
                           fetch_fn=_fake_fetch()) == {
        "confirmed": False, "reason": "quote_absent"}


def test_a_match_cannot_straddle_a_token_boundary():
    """``"a b" in "a bc"`` is true for raw strings and false for words.

    A veto resting on a half-token match is exactly the kind of false positive this module
    exists to avoid.
    """
    page = {"status": 200, "text": "the team plays a bcd formation", "reason": ""}
    assert V.confirm_claim({"url": "https://x.test/1", "quote": "a b"},
                           fetch_fn=lambda _u: page)["confirmed"] is False
    ok = {"status": 200, "text": "the team plays a b formation", "reason": ""}
    assert V.confirm_claim({"url": "https://x.test/1", "quote": "a b"},
                           fetch_fn=lambda _u: ok)["confirmed"] is True


# ── the transport rules: robots, throttle, error mapping ─────────────────────
ROBOTS_TXT = "User-agent: *\nDisallow: /private\n"


def test_robots_txt_is_read_once_per_host_and_cached(monkeypatch):
    """A per-host read of ``robots.txt``, then the parser answers every later question.

    Reading it per URL would double the requests to every host and turn a respect rule
    into a load generator.
    """
    calls: list[str] = []

    def fake_urlopen(req, timeout=None):
        calls.append(req.full_url if hasattr(req, "full_url") else str(req))
        return _Resp(200, ROBOTS_TXT.encode())

    monkeypatch.setattr(V.urllib.request, "urlopen", fake_urlopen)
    assert V.robots_allows("https://x.test/ok/1") is True
    assert V.robots_allows("https://x.test/private/1") is False
    assert len(calls) == 1, calls
    assert calls[0] == "https://x.test/robots.txt"


def test_an_unreadable_robots_txt_is_unverified_not_a_ban(monkeypatch):
    """§6.4: absence of a rule is not a prohibition — and the failure is cached too."""
    calls: list[int] = []

    def fake_urlopen(req, timeout=None):
        calls.append(1)
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(V.urllib.request, "urlopen", fake_urlopen)
    assert V.robots_allows("https://x.test/ok/1") is None
    assert V.robots_allows("https://x.test/ok/2") is None
    assert len(calls) == 1, "an unreadable robots.txt was re-fetched"


def test_fetch_url_refuses_a_disallowed_url_without_requesting_it(monkeypatch):
    """A disallowed fetch costs the site NOTHING — no page request is made at all."""
    hits: list[str] = []
    monkeypatch.setattr(V, "robots_allows", lambda url, **kw: False)
    monkeypatch.setattr(V.urllib.request, "urlopen",
                        lambda req, timeout=None: hits.append(str(req)) or _Resp(200, b"x"))
    assert V.fetch_url("https://x.test/private/1") == {
        "status": 0, "text": "", "reason": "robots_disallow"}
    assert hits == [], hits


def test_a_successful_fetch_returns_the_status_and_the_text(monkeypatch):
    monkeypatch.setattr(V, "robots_allows", lambda url, **kw: True)
    monkeypatch.setattr(V, "_throttle", lambda host: None)
    monkeypatch.setattr(V.urllib.request, "urlopen",
                        lambda req, timeout=None: _Resp(200, b"<html>ok</html>"))
    assert V.fetch_url("https://x.test/1") == {"status": 200, "text": "<html>ok</html>",
                                               "reason": ""}


def test_an_http_error_becomes_a_status_not_an_exception(monkeypatch):
    """The 403 that started this module must arrive as data, so the census can record it."""
    monkeypatch.setattr(V, "robots_allows", lambda url, **kw: True)
    monkeypatch.setattr(V, "_throttle", lambda host: None)

    def fake_urlopen(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, None)

    monkeypatch.setattr(V.urllib.request, "urlopen", fake_urlopen)
    assert V.fetch_url("https://www.forebet.com/ru/") == {
        "status": 403, "text": "", "reason": "http_403"}


def test_a_timeout_is_named_a_timeout_and_anything_else_keeps_its_reason(monkeypatch):
    monkeypatch.setattr(V, "robots_allows", lambda url, **kw: True)
    monkeypatch.setattr(V, "_throttle", lambda host: None)

    def timed_out(req, timeout=None):
        raise urllib.error.URLError("timed out")

    monkeypatch.setattr(V.urllib.request, "urlopen", timed_out)
    assert V.fetch_url("https://x.test/1")["reason"] == "timeout"

    def no_host(req, timeout=None):
        raise urllib.error.URLError("[Errno -2] Name or service not known")

    monkeypatch.setattr(V.urllib.request, "urlopen", no_host)
    out = V.fetch_url("https://x.test/1")
    assert out["status"] == 0 and out["reason"].startswith("url:")


def test_the_throttle_sleeps_the_remainder_of_the_interval(monkeypatch):
    """``≥1 request / 2 s / host`` (R8) — measured on the fake clock, not by sleeping."""
    slept: list[float] = []
    clock = iter([100.5, 101.0])          # 0.5 s after the last hit, then "now" after sleeping
    monkeypatch.setattr(V.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(V.time, "sleep", lambda s: slept.append(s))
    V._LAST_HIT["x.test"] = 100.0
    V._throttle("x.test")
    assert slept == [V.HOST_INTERVAL_S - 0.5]
    assert V._LAST_HIT["x.test"] == 101.0

