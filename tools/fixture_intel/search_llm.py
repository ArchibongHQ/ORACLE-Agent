"""One structured search-extraction call per fixture — the panel, not twelve scrapers.

Why one call and not a crawl: §8 costs this by *calls*, not by sites, and
`scrape_platform_predictions.py` already proves the shape works (one prompt, strict JSON,
a rule that forbids inventing a platform). This module extends that prompt rather than
replacing it, and it never fetches a page itself — `verify_fetch` does that, and only for
a claim a veto will rest on.

**A missing key is not an error** (§5.1): it returns zero sources, zero calls and a
``blocked`` entry naming the reason, so a keyless run is a *partial* block, not a crash.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Callable

_SCHEMA = (
    "Return STRICT JSON only, shape: "
    '{"sources":[{"name":"<site>","url":"<page url>","lang":"ru|en",'
    '"market":"<allowed market id>","side":"for|against","quote":"<verbatim>",'
    '"facts":["<verbatim stat>"]}]}. '
    "Every source MUST be a real site you actually saw for this fixture. "
    "Never invent a site, a URL or a number. If a site has no prediction, omit it."
)


def _allowed_ids() -> set[str]:
    from pathlib import Path
    p = Path(__file__).resolve().parents[2] / "contract" / "method_params.json"
    try:
        am = json.loads(p.read_text(encoding="utf-8")).get("allowed_markets") or {}
    except (OSError, ValueError):
        return set()
    return set(am.get("ids") or ())


def build_prompt(ev: dict) -> str:
    """The panel prompt for one fixture. Extends the existing scraper's wording."""
    base = ""
    try:
        from tools.scrape_platform_predictions import _build_prompt as _scraper_prompt
        base = _scraper_prompt(str(ev.get("home")), str(ev.get("away")),
                               str(ev.get("league") or ""), str(ev.get("kickoff_utc") or ""))
    except Exception:                                    # noqa: BLE001 - scraper is optional
        base = (f"Fixture: {ev.get('home')} v {ev.get('away')} "
                f"({ev.get('league') or 'unknown league'}).")
    return f"{base}\n\n{_SCHEMA}"


def _strip_fences(text: str) -> str:
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(.+?)```", t, re.S)
    return m.group(1).strip() if m else t


#: Plan §5.4: "quotes are capped (≤280 chars) and stored verbatim".
QUOTE_MAX = 280


def _cap_quote(text: str) -> tuple[str, bool]:
    """§5.4, resolved: a quote over the cap is cut at a WORD boundary and marked.

    The plan's sentence carries two rules that fight: *capped* and *verbatim*. Dropping an
    over-long quote loses a usable claim; paraphrasing it would be indistinguishable from
    invention afterwards, which is the thing §5.4 is protecting. So the text is cut (never
    rewritten) and the claim carries ``quoteTruncated: True``, which is what lets a reviewer
    see that what is on the card is not the whole sentence. Under the cap nothing is touched
    at all — whitespace included.
    """
    if len(text) <= QUOTE_MAX:
        return text, False
    cut = text[:QUOTE_MAX]
    space = cut.rfind(" ")
    if space > QUOTE_MAX // 2:                     # only cut on a word boundary if one is near
        cut = cut[:space]
    return cut.rstrip() + "…", True


def parse_panel(content: str) -> dict:
    """Strict JSON → ``{"sources": [...], "blocked": [...]}``. Never raises."""
    if not isinstance(content, str) or not content.strip():
        return {"sources": [], "blocked": [{"source": "panel", "reason": "empty"}]}
    try:
        doc = json.loads(_strip_fences(content))
    except ValueError:
        return {"sources": [], "blocked": [{"source": "panel", "reason": "unparseable"}]}
    raw = doc.get("sources") if isinstance(doc, dict) else None
    if not isinstance(raw, list):
        return {"sources": [], "blocked": [{"source": "panel", "reason": "no_sources_key"}]}
    known = _allowed_ids()
    out, blocked = [], []
    for s in raw:
        if not isinstance(s, dict):
            continue
        name, url = str(s.get("name") or "").strip(), str(s.get("url") or "").strip()
        if not name or not url.startswith("http"):
            blocked.append({"source": name or "panel", "reason": "no_url"})
            continue
        market = str(s.get("market") or "").strip()
        if known and market not in known:
            blocked.append({"source": name, "reason": f"market_not_allowed:{market}"})
            continue                                        # a claim the engine cannot book
        quote, quote_cut = _cap_quote(str(s.get("quote") or ""))
        claim = {"id": re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_"),
                 "name": name, "url": url, "lang": str(s.get("lang") or "en").lower(),
                 # §6.2: the class decides whether this claim can count toward the
                 # prediction floor, so a panel that declares one must be believed
                 # (a "stats" claim can only ever *reduce* completeness). Absent, the
                 # default is prediction — the same default the reader applies to blocks
                 # written before the field existed.
                 "kind": str(s.get("kind") or "prediction").strip().lower() or "prediction",
                 "market": market,
                 "side": str(s.get("side") or "").lower(), "quote": quote,
                 "facts": [str(f) for f in (s.get("facts") or []) if str(f).strip()][:3]}
        if quote_cut:                                  # §5.4: say that this is not the whole text
            claim["quoteTruncated"] = True
        out.append(claim)
    return {"sources": out, "blocked": blocked}


def _default_call(prompt: str) -> str | None:
    """The paid call. Returns ``None`` when no key is configured — never raises."""
    key = os.environ.get("PERPLEXITY_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if not key:
        return None
    try:
        import urllib.request
        body = json.dumps({"model": os.environ.get("INTEL_PANEL_MODEL", "sonar"),
                           "messages": [{"role": "user", "content": prompt}],
                           "temperature": 0}).encode("utf-8")
        req = urllib.request.Request(
            "https://api.perplexity.ai/chat/completions", data=body,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=90) as rsp:      # noqa: S310 - fixed host
            doc = json.loads(rsp.read().decode("utf-8"))
        return doc["choices"][0]["message"]["content"]
    except Exception:                                    # noqa: BLE001 - reported by the caller
        return None


def panel_claims(ev: dict, *, call_fn: Callable[[str], str | None] | None = None,
                 limit_sources: int | None = None) -> dict:
    """One call, one panel. ``{"sources", "blocked", "calls"}`` — never raises."""
    fn = call_fn or _default_call
    prompt = build_prompt(ev)
    content = fn(prompt)
    if content is None:
        return {"sources": [], "blocked": [{"source": "panel", "reason": "no_api_key"}],
                "calls": 0}
    got = parse_panel(content)
    sources, blocked = got["sources"], got["blocked"]
    try:
        from .sources import dedupe_claims
        sources = dedupe_claims(sources)
    except Exception:                                    # noqa: BLE001 - registry is optional
        pass
    if limit_sources is not None:
        sources = sources[: max(0, int(limit_sources))]
    return {"sources": sources, "blocked": blocked, "calls": 1}
