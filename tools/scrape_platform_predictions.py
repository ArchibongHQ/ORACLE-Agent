"""scrape_platform_predictions.py — BTB v3 Stage 18 Consensus Cross-Examination
acquisition. Gathers named prediction platforms' 1X2 / O-U 2.5 / BTTS leans for
each fixture and caches them for the engine's platformPredictions intake.

Mirrors tools/enrich_news.py's proven acquisition chain (Perplexity Sonar,
keyed). Cache: .tmp/platform_preds/{date}.json keyed "{home_slug}|{away_slug}"
matching runtime teamSlugOf exactly. Fail-open: any per-fixture failure just
omits that fixture (stage reports UNAVAILABLE honestly — never fabricated).

Usage: python tools/scrape_platform_predictions.py 2026-08-28 [--limit N]
"""
from __future__ import annotations

import json
import re
import sys
import urllib.request
from datetime import date as _date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PERPLEXITY_ENDPOINT = "https://api.perplexity.ai/chat/completions"
MIN_PLATFORMS = 4  # below this the engine reports PARTIAL; 0 ⇒ UNAVAILABLE

SYSTEM_PROMPT = (
    "You are a football betting-market research agent. Look up what named "
    "prediction websites currently forecast for this specific fixture. Report "
    "ONLY what the platforms actually publish — if a platform has no visible "
    "prediction for this fixture, omit it. Never invent a platform's pick. "
    "Return ONLY valid JSON, no markdown."
)


def team_slug_of(team: str) -> str:
    """Mirror packages/runtime/src/oracleBetMarketSlate.ts teamSlugOf exactly —
    cache keys must match the runtime lookup or predictions silently miss."""
    s = team.lower().strip()
    s = re.sub(r"[^\w]|_", "_", s, flags=re.UNICODE)
    s = re.sub(r"_{2,}", "_", s)
    return s.strip("_")


def _build_prompt(home: str, away: str, league: str, date_str: str) -> str:
    platforms = (
        "Forebet, PredictZ, WinDrawWin, Soccervista, SportyTrader, Betimate, "
        "FootyStats, WhoScored, Tipstrr, Sports Mole, Sambafoot, Predict Galaxy"
    )
    return f"""For the match {home} vs {away} ({league}) on {date_str}, what does EACH of
these prediction platforms forecast: {platforms}?
Search each platform's current prediction page for this fixture.
Return ONLY this JSON shape:
{{
  "predictions": [
    {{
      "platform": "<exact platform name>",
      "pred1x2": "H" | "D" | "A",
      "ou25Lean": "over" | "under" | null,
      "bttsLean": "yes" | "no" | null,
      "dataFacts": ["<short fact the platform cites>"]
    }}
  ]
}}
Include a platform ONLY when its prediction is actually visible/verifiable for
this fixture. dataFacts: 1-3 concrete facts the platform cites. Empty array fine."""


def _load_env() -> dict[str, str]:
    env: dict[str, str] = {}
    env_path = ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def _parse_predictions(content: str) -> list[dict]:
    cleaned = content.replace("```json", "").replace("```", "").strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end == -1:
        return []
    try:
        obj = json.loads(cleaned[start : end + 1])
    except ValueError:
        return []
    preds = obj.get("predictions") or []
    out: list[dict] = []
    for p in preds:
        if not isinstance(p, dict):
            continue
        platform = str(p.get("platform") or "").strip()
        if not platform:
            continue
        row: dict = {"platform": platform}
        if p.get("pred1x2") in ("H", "D", "A"):
            row["pred1x2"] = p["pred1x2"]
        if p.get("ou25Lean") in ("over", "under"):
            row["ou25Lean"] = p["ou25Lean"]
        if p.get("bttsLean") in ("yes", "no"):
            row["bttsLean"] = p["bttsLean"]
        facts = p.get("dataFacts")
        if isinstance(facts, list):
            row["dataFacts"] = [str(f)[:120] for f in facts[:4]]
        out.append(row)
    return out


def scrape_fixture_predictions(
    home: str, away: str, league: str, date_str: str, api_key: str, quiet: bool = False
) -> list[dict]:
    """Perplexity-first; returns [] on failure (fail-open, never fabricated)."""
    prompt = _build_prompt(home, away, league, date_str)
    for model in ("sonar-pro", "sonar"):
        body = json.dumps({
            "model": model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0,
        }).encode("utf-8")
        req = urllib.request.Request(
            PERPLEXITY_ENDPOINT,
            data=body,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                data = json.load(r)
            content = ((data.get("choices") or [{}])[0].get("message", {}) or {}).get("content")
            if not content:
                continue
            preds = _parse_predictions(content)
            if len(preds) >= MIN_PLATFORMS:
                if not quiet:
                    print(f"[platform-preds] {home} v {away}: {len(preds)} platforms")
                return preds
        except Exception as e:
            if not quiet:
                print(f"[platform-preds] {home} v {away}: {model} failed: {e}", file=sys.stderr)
    return []


# ── [2026-11-23 Issue 4] Google AI Mode last tier (CLAUDE.md rule 6: a missing
# key is never a blocked state). ONE browser page, sequential, time-boxed,
# fail-open; same Playwright helpers as fetch_xg_fallback.py / verifier_web_evidence.
AIMODE_MIN_PLATFORMS = 2  # prose answers rarely name 4 sites; below 2 = no consensus
_AIMODE_PLATFORMS = (
    "Forebet", "PredictZ", "WinDrawWin", "Soccervista", "SportyTrader", "Betimate",
    "FootyStats", "WhoScored", "Tipstrr", "Sports Mole", "Sambafoot", "Predict Galaxy",
)


_AIMODE_QUERY_TAIL = "each site's predicted result, over/under 2.5 goals and both teams to score"


def _aimode_query(home: str, away: str, league: str, date_str: str) -> str:
    return (
        f"{home} vs {away} ({league}) {date_str} predictions from Forebet, PredictZ, "
        f"WinDrawWin, SportyTrader, FootyStats and Sports Mole: {_AIMODE_QUERY_TAIL}"
    )


def parse_aimode_predictions(text: str, home: str, away: str) -> list[dict]:
    """Platform leans from a Google AI Mode answer. Strict JSON first (the shape
    _parse_predictions reads); else prose: for each named platform, read the text
    up to the next platform name (max 240 chars). Only platforms with at least
    one recognised lean are kept — never a fabricated pick."""
    if not text:
        return []
    as_json = _parse_predictions(text)
    if as_json:
        return as_json
    low = text.lower()
    # The page text echoes our query, which names six sites next to "over/under 2.5" and
    # "both teams to score". Read only the answer AFTER the last echo, or that text
    # becomes invented leans (review P1, 23 Nov).
    tail = _AIMODE_QUERY_TAIL.lower()
    cut = low.rfind(tail)
    if cut >= 0:
        low = low[cut + len(tail):]
    hits = sorted(
        (low.find(p.lower()), p) for p in _AIMODE_PLATFORMS if low.find(p.lower()) >= 0
    )
    out: list[dict] = []
    for i, (pos, platform) in enumerate(hits):
        end = hits[i + 1][0] if i + 1 < len(hits) else len(low)
        win = low[pos + len(platform): min(end, pos + len(platform) + 240)]
        row: dict = {"platform": platform}
        h, a = home.lower(), away.lower()
        if re.search(r"\bdraw\b", win):
            row["pred1x2"] = "D"
        elif (h and f"{h} win" in win) or re.search(r"\bhome win\b", win):
            row["pred1x2"] = "H"
        elif (a and f"{a} win" in win) or re.search(r"\baway win\b", win):
            row["pred1x2"] = "A"
        if re.search(r"\bover 2\.5\b", win):
            row["ou25Lean"] = "over"
        elif re.search(r"\bunder 2\.5\b", win):
            row["ou25Lean"] = "under"
        if re.search(r"\bbtts[:\s-]*no\b|\bnot both teams to score\b|\bboth teams not to score\b", win):
            row["bttsLean"] = "no"
        elif re.search(r"\bbtts[:\s-]*yes\b|\bboth teams to score\b", win):
            row["bttsLean"] = "yes"
        if len(row) > 1:
            row["via"] = "google_ai_mode"
            out.append(row)
    return out


async def _aimode_scrape(jobs: list[tuple[str, str, str, str]], date_str: str, budget_s: float) -> dict:
    """jobs = [(key, home, away, league)]. One page at a time; stops at the budget."""
    import asyncio
    import time
    import urllib.parse

    import scrape_google_ai as sgai
    from playwright.async_api import async_playwright

    deadline = time.monotonic() + budget_s
    found: dict[str, list] = {}
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True, args=sgai._launch_args())
        try:
            ctx = await browser.new_context(user_agent=sgai._CHROME_UA, locale="en-GB")
            for key, home, away, league in jobs:
                left = deadline - time.monotonic()
                if left < 15:
                    break
                url = sgai._GOOGLE_AI_MODE.format(
                    q=urllib.parse.quote_plus(_aimode_query(home, away, league, date_str))
                )
                try:
                    res = await asyncio.wait_for(sgai._scrape_url(ctx, url, 4000), timeout=left)
                except Exception as exc:  # noqa: BLE001 — fail-open per fixture
                    print(f"[platform-preds] ai-mode {home} v {away}: {exc}", file=sys.stderr)
                    continue
                preds = parse_aimode_predictions((res or {}).get("text", ""), home, away)
                if len(preds) >= AIMODE_MIN_PLATFORMS:
                    found[key] = preds
        finally:
            await browser.close()
    return found


def scrape_via_google_ai_mode(
    events: list[dict], cache: dict, date_str: str, budget_s: float = 120.0
) -> dict:
    """Data-rich fixtures first (marketCount), skipping cached ones. Never raises."""
    import asyncio

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    jobs = []
    for ev in sorted(events, key=lambda e: -int(e.get("marketCount") or 0)):
        home, away = ev.get("home") or "", ev.get("away") or ""
        key = f"{team_slug_of(home)}|{team_slug_of(away)}"
        if home and away and key not in cache:
            jobs.append((key, home, away, ev.get("league") or ""))
    if not jobs:
        return {}
    try:
        if sys.platform == "win32":
            asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
        return asyncio.run(asyncio.wait_for(_aimode_scrape(jobs, date_str, budget_s), budget_s + 20))
    except Exception as exc:  # noqa: BLE001 — fail-open: no Playwright, timeout, crash
        print(f"[platform-preds] ai-mode tier failed: {exc}", file=sys.stderr)
        return {}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    args = sys.argv[1:]
    date_str = args[0] if args and not args[0].startswith("--") else _date.today().isoformat()
    limit = 0
    if "--limit" in args:
        limit = int(args[args.index("--limit") + 1])
    via = args[args.index("--via") + 1] if "--via" in args else "perplexity"
    budget_s = float(args[args.index("--budget-s") + 1]) if "--budget-s" in args else 120.0

    sidecar = ROOT / ".tmp/fixtures/sportybet_today.json"
    if not sidecar.exists():
        print("[platform-preds] no sidecar — run the fixture scrape first", file=sys.stderr)
        return
    payload = json.loads(sidecar.read_text(encoding="utf-8"))
    events = payload.get("events") or []

    env = _load_env()
    api_key = env.get("PERPLEXITY_API_KEY", "")

    out_path = ROOT / ".tmp/platform_preds" / f"{date_str}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cache: dict[str, list] = (
        json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else {}
    )

    if via == "google-ai-mode" or not api_key:
        if not api_key and via != "google-ai-mode":
            print("[platform-preds] PERPLEXITY_API_KEY missing — Google AI Mode tier", file=sys.stderr)
        found = scrape_via_google_ai_mode(events, cache, date_str, budget_s)
        if found:
            cache.update(found)
            out_path.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
        print(
            f"[platform-preds] google-ai-mode: cache covers {len(cache)} fixture(s); "
            f"acquired this run: {len(found)}"
        )
        return

    new_count = 0
    for ev in events:
        home, away = ev.get("home") or "", ev.get("away") or ""
        if not home or not away:
            continue
        key = f"{team_slug_of(home)}|{team_slug_of(away)}"
        if key in cache:
            continue
        if limit and new_count >= limit:
            break
        preds = scrape_fixture_predictions(
            home, away, ev.get("league") or "", date_str, api_key, quiet=False
        )
        if preds:
            cache[key] = preds
            new_count += 1
            out_path.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"[platform-preds] cache covers {len(cache)} fixture(s); acquired this run: {new_count}")


if __name__ == "__main__":
    main()