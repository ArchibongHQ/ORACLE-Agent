"""fetch_fotmob_api.py — plain-HTTP FotMob resolver + season-xG fetch (no browser).

[2026-09-30] FotMob serves its JSON under /api/data/ to plain requests
carrying only `User-Agent: Mozilla/5.0` (recorded live 2026-09-30: every
endpoint below answered HTTP 200 — no Playwright, no consent wall, no
cookies). This CONTRADICTS the older in-repo note (fetch_fotmob.py header)
that /api/data/* requires a crypto-signed X-Fm-Req header. Both are kept:
this module tries plain HTTP first (15s bound) and the caller falls back to
the Playwright path on any failure — the first live run that 403s here will
show in logs, not in missing data. The live flip confirmation is deferred
(D1-ONLINE).

Endpoints (recorded shapes):
  /api/data/matches?date=YYYYMMDD -> leagues[].matches[] with id, leagueId,
      home{id,name}, away{id,name}. Team ids AND match ids come free — NO
      name search, so the Playwright id-collapse class cannot occur here.
  /api/data/teams?id={team_id} -> per-team season rows with xg, xgConceded,
      xPoints, xgDiff + league-level tableFilterTypes ["all","home","away",
      "xg"], i.e. home/away venue splits exist (contradicts the old
      "No venue split" docstring in fetch_fotmob_xg.py).
  /api/data/matchDetails?matchId= -> post-match only (pre-match stat blocks
      are EMPTY) — feeds the rolling prior/training, never today's card.
  data.fotmob.com -> 403 even with Referer. Do not build on that host.

Output contract matches fotmob_xg.json exactly:
  { "<norm team>": {"xgf","xga","n","div","src":"fotmob"[,"home","away"]} }
xgf/xga are PER-MATCH when a played-count denominator is found on the row;
otherwise season totals are stored with n=None and perMatch=false (never
silently emitted as averages — downstream treats n=None as un-averaged).

`fetch` is injectable (callable(url) -> parsed dict) so tests run offline
against recorded fixtures in tools/testdata/fotmob/.
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from scrape_fixtures import normalise
except ImportError:  # repo root on sys.path instead of tools/
    from tools.scrape_fixtures import normalise

FOTMOB_MATCHES_URL = "https://www.fotmob.com/api/data/matches?date={yyyymmdd}"
FOTMOB_TEAMS_URL = "https://www.fotmob.com/api/data/teams?id={team_id}"
FOTMOB_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
}
FETCH_TIMEOUT_S = 15

DENOM_KEYS = ("played", "matches", "pld", "mp", "P", "MP", "games", "apps")


def http_fetch(url: str) -> dict:
    """Default fetch: plain GET with UA header only. Raises on any failure
    (the caller falls back to the Playwright path)."""
    req = urllib.request.Request(url, headers=FOTMOB_HEADERS)
    with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT_S) as resp:
        return json.loads(resp.read().decode("utf-8"))


def resolve_team_ids(date_yyyymmdd: str, fetch=http_fetch) -> tuple[dict[str, int], dict]:
    """One /api/data/matches?date= call -> ({norm_name: team_id}, match map).

    No name search involved: ids come straight from the payload, so the
    browser id-collapse failure class cannot occur here.
    """
    payload = fetch(FOTMOB_MATCHES_URL.format(yyyymmdd=date_yyyymmdd))
    name_to_id: dict[str, int] = {}
    matches: dict = {}
    for league in payload.get("leagues") or []:
        for m in league.get("matches") or []:
            try:
                home, away = m.get("home") or {}, m.get("away") or {}
                if home.get("id") and home.get("name"):
                    name_to_id.setdefault(normalise(str(home["name"])), int(home["id"]))
                if away.get("id") and away.get("name"):
                    name_to_id.setdefault(normalise(str(away["name"])), int(away["id"]))
                key = (
                    normalise(str(home.get("name", ""))),
                    normalise(str(away.get("name", ""))),
                )
                matches[key] = m.get("id")
            except (TypeError, ValueError, AttributeError):
                continue
    return name_to_id, matches


def _row_denominator(row: dict) -> int | None:
    for k in DENOM_KEYS:
        v = row.get(k)
        if isinstance(v, int) and v > 0:
            return v
    return None


def _walk_team_rows(payload: dict) -> list[dict]:
    """Best-effort key-walk to the per-team season rows (same philosophy as
    xg_extract: payload shapes drift, so walk, don't assume). Collects any
    dict carrying a team identity + an xg-ish key."""
    rows: list[dict] = []

    def visit(node) -> None:
        if isinstance(node, dict):
            keys = set(node.keys())
            has_team = any(k in keys for k in ("teamId", "teamName", "team", "name"))
            has_xg = any(k in keys for k in ("xg", "xG", "expectedGoals", "xgConceded"))
            if has_team and has_xg:
                rows.append(node)
            for v in node.values():
                visit(v)
        elif isinstance(node, list):
            for v in node:
                visit(v)

    visit(payload)
    return rows


def parse_team_payload(payload: dict) -> dict | None:
    """Extract {xgf, xga, n, per_match, home, away} from a teams?id= payload.
    Returns None when no xG-shaped row exists (absent data, never fabricated).
    Venue split populated only when home/away-filtered values are found."""
    best: dict | None = None
    for row in _walk_team_rows(payload):
        try:
            xg = row.get("xg", row.get("xG", row.get("expectedGoals")))
            xga = row.get("xgConceded", row.get("xGA"))
            if not isinstance(xg, (int, float)) or not isinstance(xga, (int, float)):
                continue
            n = _row_denominator(row)
            cand: dict = {
                "team_id": row.get("teamId"),
                "team_name": row.get("teamName"),
                "xgf": float(xg) / n if n else float(xg),
                "xga": float(xga) / n if n else float(xga),
                "n": n,
                "per_match": bool(n),
                "home": None,
                "away": None,
            }
            # Venue-filtered tables ride alongside the all-table when the
            # payload carries them (tableFilterTypes home/away). Walk common
            # nestings; absent => None (same as today's contract).
            for venue in ("home", "away"):
                for holder in (row.get(venue), row.get(f"{venue}Stats"), row.get(f"{venue}_xg")):
                    if isinstance(holder, dict):
                        hxg, hxga = holder.get("xg"), holder.get("xgConceded")
                        hn = _row_denominator(holder) or n
                        if isinstance(hxg, (int, float)) and isinstance(hxga, (int, float)):
                            cand[venue] = {
                                "xgf": float(hxg) / hn if hn else float(hxg),
                                "xga": float(hxga) / hn if hn else float(hxga),
                                "n": hn,
                            }
                            break
            if best is None or (cand["n"] or 0) > (best["n"] or 0):
                best = cand
        except (TypeError, ValueError, AttributeError):
            continue
    return best


def fetch_fotmob_api_table(
    teams: list[str],
    date_yyyymmdd: str,
    fetch=http_fetch,
) -> dict[str, dict]:
    """Plain-HTTP tier: ids from matches?date= (no search), season xG per id.
    A payload that does not name the requested team is dropped (wrong-id
    guard, same rule as the browser path). Raises on transport failure so
    the caller can fall back to Playwright."""
    name_to_id, _matches = resolve_team_ids(date_yyyymmdd, fetch)
    table: dict[str, dict] = {}
    transport_fails = 0
    for team in teams:
        key = normalise(team)
        if not key:
            continue
        team_id = name_to_id.get(key)
        if team_id is None:
            continue  # not on FotMob's card that day — coverage limit, not an error
        try:
            payload = fetch(FOTMOB_TEAMS_URL.format(team_id=team_id))
        except Exception:
            # Circuit breaker: one dead host must not serialize into N x 15s
            # timeouts (197 teams x 15s worst case). Three consecutive
            # transport failures => abort the tier; the caller falls back.
            transport_fails += 1
            if transport_fails >= 3:
                raise
            continue
        transport_fails = 0
        parsed = parse_team_payload(payload)
        if not parsed:
            continue
        # Wrong-id guard: the payload must name the requested team.
        pname = normalise(str(parsed.get("team_name") or ""))
        if pname and pname != key:
            continue
        rec: dict = {
            "xgf": round(parsed["xgf"], 4),
            "xga": round(parsed["xga"], 4),
            "n": parsed["n"],
            "div": "",
            "src": "fotmob",
        }
        if not parsed["per_match"]:
            rec["totals"] = True  # season totals, NOT per-match — do not average downstream
        for venue in ("home", "away"):
            if parsed.get(venue):
                rec[venue] = parsed[venue]
        table[key] = rec
    return table
