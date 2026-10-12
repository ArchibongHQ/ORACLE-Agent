"""fetch_referee_aimode.py - Google AI-Mode match-referee gap-fill.

Standing rule (CLAUDE.md section 6, "Data is never a blocker"): the only keyed-free
referee source in the repo (tools/fetch_referee_assignments.py) is EPL-only and
needs a hand-supplied article URL, so every other league had no referee. This
tool asks Google AI Mode ("udm=50") through Playwright, reusing the page loader,
the per-fixture-per-day raw-answer cache, the throttling and the captcha stop
from tools/fetch_injuries_aimode.py (ONE query per fixture serves both tools; if
the injuries fetcher already ran today, this one makes zero new queries). The
orchestrators (gapfill_daily, acquire_daily) ALWAYS run this tool with --offline:
cached fixtures are not counted against --max-queries, so a second LIVE run would
double the query cap; the injuries step's budget is the only budget.

Output, in the shape the existing consumer already reads:
  .tmp/oracle-store/referee_assignments.json
    {"assignments": [{"home","away","referee","dateRaw", ...}]}
  (tools/scrape_fixtures.py `_load_referee_assignments_table` -> sidecar
  `referee`, with cardsRate looked up from referee_cards.json or the league-mean
  fallback). Entries added here also carry source="google_ai_mode", fetchedAt,
  evidence (raw answer excerpt) and, when the answer states them,
  avgYellowCards / penaltiesPerMatch. The consumer ignores those extra keys.
  Only a fixture with a parsed referee NAME is merged into the store; unknowns
  stay in the detail file .tmp/aimode/referee_<date>.json. An existing entry from
  another source (the EPL article scrape) is never overwritten.

Parsing is conservative: a referee needs a "Referee:" style label (or "referee
is/will be ...", "officiated by ...") and at least two capitalised name tokens;
"TBC"/"to be announced" is `unknown`. Averages are accepted only when stated
explicitly as yellow cards per match and within a believable range.

Usage:
    python tools/fetch_referee_aimode.py                       # today (UTC), 40 queries max
    python tools/fetch_referee_aimode.py --offline             # cache only, no browser
    python tools/fetch_referee_aimode.py --fixture-file answers.json
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fetch_injuries_aimode as core  # noqa: E402

ROOT = core.ROOT
STORE_PATH = ROOT / ".tmp" / "oracle-store" / "referee_assignments.json"
SOURCE = core.SOURCE

_TOK = r"[A-Z\u00c0-\u00d6\u00d8-\u00de][\w'\u2019\-]+"
_INITIAL = r"[A-Z]\."
_PARTICLE = r"(?:de|da|di|do|dos|van|von|der|den|el|al|le|la|ter|ten)"
_NAME = rf"(?:{_TOK}|{_INITIAL})(?:[ \t]+(?:{_PARTICLE}[ \t]+)*(?:{_TOK}|{_INITIAL})){{1,3}}"

_REFEREE_PATTERNS = [
    re.compile(rf"(?i:\breferee)\s*[:\-\u2013\u2014]\s*({_NAME})"),
    re.compile(rf"(?i:\breferee\b[^.\n]{{0,40}}?\b(?:is|will be|has been (?:named|appointed)(?: as)?|appointed(?: as)?)\s+)({_NAME})"),
    re.compile(rf"(?i:officiated by|refereed by|referee for (?:this|the) (?:match|game|fixture) is|match official(?:s)?:?\s+referee)\s+({_NAME})"),
    re.compile(rf"({_NAME})\s+(?i:will (?:be the referee|referee|take charge|officiate))"),
]
# Trailing role words the name regex can swallow ("John Brooks VAR").
_ROLE_WORDS = {"var", "avar", "assistants", "assistant", "fourth", "official", "officials", "referee",
               "linesman", "linesmen", "the", "and", "who"}
_PLACEHOLDER_RE = re.compile(
    r"\b(?:tbc|tba|to be (?:confirmed|announced|determined)|not (?:yet )?(?:announced|confirmed|known|available))\b",
    re.I,
)
_YELLOW_PATTERNS = [
    re.compile(r"averag\w*\s+yellow\s+cards?[^:\n]{0,60}:\s*~?\s*(\d+(?:\.\d+)?)", re.I),
    re.compile(r"averag\w*\s+(?:of\s+)?(\d+(?:\.\d+)?)\s+yellow", re.I),
    re.compile(r"(\d+(?:\.\d+)?)\s+yellow\s+cards?\s+(?:per|a|each|/)\s*(?:match|game)", re.I),
    re.compile(r"yellow\s+cards?\s+(?:per|a|each|/)\s*(?:match|game)[^\d\n]{0,30}(\d+(?:\.\d+)?)", re.I),
    re.compile(r"averag\w*[^\n]{0,40}?(\d+(?:\.\d+)?)\s+yellows?\b", re.I),
]
_PENALTY_PATTERN = re.compile(r"(\d+(?:\.\d+)?)\s+penalt(?:y|ies)\s+(?:per|a|each|/)\s*(?:match|game)", re.I)


def _clean_name(name: str) -> Optional[str]:
    toks = name.split()
    while toks and toks[-1].lower().rstrip(".") in _ROLE_WORDS:
        toks.pop()
    if len(toks) < 2:
        return None
    cleaned = " ".join(toks)
    if _PLACEHOLDER_RE.search(cleaned):
        return None
    return cleaned


def _in_range(v: float, lo: float, hi: float) -> bool:
    return lo <= v <= hi


def parse_referee_answer(answer: str) -> dict:
    """{"referee": name|None, "avgYellowCards": float|None,
    "penaltiesPerMatch": float|None, "status": "found"|"unknown"}.

    Averages are only reported when a referee name was found."""
    text = (answer or "").replace("\xa0", " ")
    name: Optional[str] = None
    for pat in _REFEREE_PATTERNS:
        for m in pat.finditer(text):
            cand = _clean_name(m.group(1))
            if cand:
                name = cand
                break
        if name:
            break
    out = {"referee": name, "avgYellowCards": None, "penaltiesPerMatch": None,
           "status": "found" if name else "unknown"}
    if not name:
        return out
    for pat in _YELLOW_PATTERNS:
        m = pat.search(text)
        if m:
            v = float(m.group(1))
            if _in_range(v, 0.5, 8.0):
                out["avgYellowCards"] = v
                break
    m = _PENALTY_PATTERN.search(text)
    if m:
        v = float(m.group(1))
        if _in_range(v, 0.0, 1.5):
            out["penaltiesPerMatch"] = v
    return out


def build_entries(fixtures: list[dict], cache: dict) -> list[dict]:
    rows = []
    for fx in fixtures:
        c = cache.get(fx["eventId"])
        if not c:
            continue
        p = parse_referee_answer(c.get("answer", ""))
        rows.append({
            "eventId": fx["eventId"], "home": fx["home"], "away": fx["away"],
            "league": fx["league"], "source": SOURCE, "fetchedAt": c.get("fetchedAt", ""),
            "status": p["status"], "referee": p["referee"],
            "avgYellowCards": p["avgYellowCards"], "penaltiesPerMatch": p["penaltiesPerMatch"],
            "evidence": core.evidence_excerpt(c.get("answer", "")),
        })
    return rows


def merge_into_store(rows: list[dict], date: str, store_path: Path) -> int:
    """Merge 'found' rows into the consumer file; returns rows added/replaced."""
    store = core.load_json(store_path, {})
    existing = store.get("assignments") if isinstance(store.get("assignments"), list) else []
    index = {(core._key(e.get("home", "")), core._key(e.get("away", ""))): i
             for i, e in enumerate(existing) if isinstance(e, dict)}
    changed = 0
    for r in rows:
        if r["status"] != "found":
            continue
        entry = {"home": r["home"], "away": r["away"], "referee": r["referee"], "dateRaw": date,
                 "source": SOURCE, "fetchedAt": r["fetchedAt"], "evidence": r["evidence"],
                 "avgYellowCards": r["avgYellowCards"], "penaltiesPerMatch": r["penaltiesPerMatch"]}
        k = (core._key(r["home"]), core._key(r["away"]))
        i = index.get(k)
        if i is None:
            index[k] = len(existing)
            existing.append(entry)
            changed += 1
        elif existing[i].get("source") == SOURCE:
            existing[i] = entry
            changed += 1
    if changed:
        store["assignments"] = existing
        store.setdefault("computedAt", core.utc_now_iso())
        store.setdefault("source", SOURCE)
        core.write_json_atomic(store_path, store)
    return changed


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Google AI-Mode match-referee gap-fill.")
    core.add_common_args(ap)
    ap.add_argument("--store", default=str(STORE_PATH), help="Consumer file merged into (oracle-store/referee_assignments.json)")
    args = ap.parse_args(argv)
    date, fixtures, cfile, stats = core.prepare(args)
    if stats.get("skipped"):
        print(f"[aimode-referee] {date}: {stats['skipped']}")
        return 0
    rows = build_entries(fixtures, core.load_json(cfile, {}))
    detail = Path(args.out_dir) / f"referee_{date}.json"
    core.write_json_atomic(detail, {"date": date, "source": SOURCE, "generatedAt": core.utc_now_iso(),
                                    "entries": rows})
    merged = 0 if args.no_store else merge_into_store(rows, date, Path(args.store))
    found = sum(1 for r in rows if r["status"] == "found")
    print(f"[aimode-referee] {date}: fixtures={len(fixtures)} cached={stats['cached']} "
          f"queried={stats['queried']} over_cap={stats['over_cap']} parsed={len(rows)} "
          f"found={found} merged_to_store={merged} -> {detail}")
    if stats.get("blocked"):
        print("[aimode-referee] BLOCKED by Google captcha/unusual-traffic page; not bypassed", file=sys.stderr)
        return 3
    if stats.get("browser_error") and not rows:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
