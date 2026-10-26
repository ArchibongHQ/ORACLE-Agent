"""Direct fetch — used ONLY to confirm or refute a claim a veto will rest on.

Measured on 2026-10-25 (re-measured 2026-10-26): ``forebet.com/ru`` answers **HTTP 403**
to a plain fetch. That single result is why this module exists in the shape it does —
a ``blocked[]`` census plus an optional browser tier, instead of a ``requests.get()`` loop
written as though twelve sites answer politely (plan §6.4).

Rules that are not negotiable:

* ``robots.txt`` is respected per host, ``≥1 request / 2 s / host``, and a site whose terms
  forbid automated access is ``disabled`` in the registry rather than bypassed (R8).
* A page that could not be read returns ``confirmed=None`` — **unverified is not refuted**.
  That distinction is the difference between "we checked and it is wrong" and "we could not
  check", and only the first may support a veto.
* Playwright is imported INSIDE the browser tier, never at module import: CI must not need it.
"""
from __future__ import annotations

import time
import urllib.error
import urllib.request
from typing import Callable
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

HOST_INTERVAL_S = 2.0
_LAST_HIT: dict[str, float] = {}
_ROBOTS: dict[str, RobotFileParser | None] = {}
_UA = "ORACLE-fixture-intel/1.0 (polite; robots-respecting)"


def _throttle(host: str) -> None:
    """Sleep as needed so one host is hit at most once per ``HOST_INTERVAL_S``."""
    last = _LAST_HIT.get(host)
    now = time.monotonic()
    if last is not None and now - last < HOST_INTERVAL_S:
        time.sleep(HOST_INTERVAL_S - (now - last))
    _LAST_HIT[host] = time.monotonic()


def robots_allows(url: str, *, timeout: float = 10.0) -> bool | None:
    """True/False per ``robots.txt``; ``None`` when it could not be read (fail-open)."""
    host = urlparse(url).netloc
    if host in _ROBOTS:
        rp = _ROBOTS[host]
        return None if rp is None else rp.can_fetch(_UA, url)
    try:
        req = urllib.request.Request(f"https://{host}/robots.txt", headers={"User-Agent": _UA})
        with urllib.request.urlopen(req, timeout=timeout) as rsp:     # noqa: S310 - fixed host
            text = rsp.read().decode("utf-8", "ignore")
        rp = RobotFileParser()
        rp.parse(text.splitlines())
        _ROBOTS[host] = rp
        return rp.can_fetch(_UA, url)
    except Exception:                                    # noqa: BLE001 - absence is not a ban
        _ROBOTS[host] = None
        return None


def fetch_url(url: str, *, timeout: float = 15.0) -> dict:
    """``{"status", "text", "reason"}``. No HTTP failure raises."""
    host = urlparse(url).netloc
    if robots_allows(url) is False:
        return {"status": 0, "text": "", "reason": "robots_disallow"}
    _throttle(host)
    req = urllib.request.Request(url, headers={"User-Agent": _UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as rsp:     # noqa: S310 - caller's url
            return {"status": int(rsp.status), "text": rsp.read().decode("utf-8", "ignore"),
                    "reason": ""}
    except urllib.error.HTTPError as exc:
        return {"status": int(exc.code), "text": "", "reason": f"http_{exc.code}"}
    except urllib.error.URLError as exc:
        reason = "timeout" if "timed out" in str(exc.reason).lower() else f"url:{exc.reason}"
        return {"status": 0, "text": "", "reason": reason}
    except Exception as exc:                             # noqa: BLE001
        return {"status": 0, "text": "", "reason": f"error:{type(exc).__name__}"}


def browser_fetch(url: str, *, timeout: float = 30000.0) -> dict:
    """Browser tier for a 403/429 host. A no-op with a named reason when Playwright is absent."""
    try:
        from playwright.sync_api import sync_playwright       # local by design
    except Exception:                                    # noqa: BLE001
        return {"status": 0, "text": "", "reason": "playwright_unavailable"}
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            page = browser.new_page(user_agent=_UA)
            rsp = page.goto(url, timeout=timeout)
            text = page.content()
            status = int(rsp.status) if rsp is not None else 0
            browser.close()
            return {"status": status, "text": text,
                    "reason": "" if status == 200 else f"http_{status}"}
    except Exception as exc:                             # noqa: BLE001
        return {"status": 0, "text": "", "reason": f"browser_error:{type(exc).__name__}"}


def _shingles(text: str, n: int = 6) -> set[str]:
    toks = "".join(c.lower() if c.isalnum() else " " for c in text).split()
    return {" ".join(toks[i:i + n]) for i in range(max(0, len(toks) - n + 1))}


def confirm_claim(claim: dict, *, fetch_fn: Callable[[str], dict] | None = None) -> dict:
    """Confirm or refute ONE claim against its own page.

    ``confirmed`` is ``True`` (quote found), ``False`` (page read, quote absent) or
    ``None`` (page not read). Only ``True``/``False`` may carry a veto.
    """
    url = str(claim.get("url") or "")
    quote = str(claim.get("quote") or "").strip()
    if not url:
        return {"confirmed": None, "reason": "no_url"}
    if not quote:
        return {"confirmed": None, "reason": "no_quote"}
    got = (fetch_fn or fetch_url)(url)
    status = int(got.get("status") or 0)
    if status in (403, 429):
        # Browser tier only on the real network path: a test's fake fetch_fn must stay fake.
        alt = browser_fetch(url) if fetch_fn is None else {"status": 0, "text": ""}
        if alt.get("text"):
            got = alt
        else:
            return {"confirmed": None, "reason": f"http_{status}"}
    if not got.get("text"):
        return {"confirmed": None, "reason": got.get("reason") or "unreadable"}
    hay = _shingles(got["text"])
    want = _shingles(quote) or {" ".join(quote.lower().split())}
    hit = bool(hay & want)
    return {"confirmed": hit, "reason": "quote_found" if hit else "quote_absent"}
