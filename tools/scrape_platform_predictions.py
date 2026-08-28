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


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    args = sys.argv[1:]
    date_str = args[0] if args and not args[0].startswith("--") else _date.today().isoformat()
    limit = 0
    if "--limit" in args:
        limit = int(args[args.index("--limit") + 1])

    sidecar = ROOT / ".tmp/fixtures/sportybet_today.json"
    if not sidecar.exists():
        print("[platform-preds] no sidecar — run the fixture scrape first", file=sys.stderr)
        return
    payload = json.loads(sidecar.read_text(encoding="utf-8"))
    events = payload.get("events") or []

    env = _load_env()
    api_key = env.get("PERPLEXITY_API_KEY", "")
    if not api_key:
        print(
            "[platform-preds] PERPLEXITY_API_KEY missing — cannot acquire; "
            "stage stays UNAVAILABLE (honest)",
            file=sys.stderr,
        )
        return

    out_path = ROOT / ".tmp/platform_preds" / f"{date_str}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cache: dict[str, list] = (
        json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else {}
    )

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