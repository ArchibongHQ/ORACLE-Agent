"""fetch_player_shots.py - per-player shots / shots-on-target for one finished fixture (PR 3b).

Settles SportyBet "Player shots" (id 776) and "Player shots on goal" (id 777), see tools/market_registry.py
PLAYER_SHOTS and tools/settlement/book_as_grade.py. Returns `({player_name: {"shots", "sot", "played"}}, reason)`.

OUTCOME SHAPES (archived sidecar tools/testdata/v6_engine_2026-11-12.json.gz, 80 market instances of 776/777/8002xx):
  776  "Player shots"          specifier "variant=pre:playerprops:<event>:<player>"; one instance per player,
                               outcomes "De Bruyne, Kevin (Belgium) 2+", "... 3+" ... (ladder from 1+/2+ up)
  777  "Player shots on goal"  same shape, ladder from 1+
  800231 "Player SOT outside box" / 800233 "left foot SOT" / 800234 "right foot SOT" / 800261 "2nd half SOT" /
  800285 "1st half SOT"        no specifier, outcomes "Ozan Kabak (Turkey) 1+" ... : need shot location, body part or
                               half split, which no source carries -> stay player_prop, logged only.
  830162 / 830230 H2H player shots (outcomes "<Name> (<Team>)" / "Draw", specifier pair=<id>-<id>): not graded.
  Names are "Surname, First" or "First Surname"; the "(Team)" part is dropped before matching. Every shape is "N+"
  (at least N); no "Over/Under" player shot outcome was found (the grader still reads one).

SOURCES, in order (first non-empty wins; CLAUDE.md rule 6, data is never a blocker):
  1. gismo `stats_match_stats/<matchId>` through scrape_fixtures._gismo_doc: structured per-player `shots_on_goal`
     and `minutes`. LIMITS: only some leagues carry `players` (small leagues none), and it has no blocked shots, so
     it fills `sot` and `played` only; `shots` stays None and a 776 leg stays ungraded rather than under-counted.
  2. Google AI Mode through Playwright (the fetch_injuries_aimode.LiveAsker page loader, no new browser layer):
     one question, answer parsed from `Name | shots | shots on target` rows. LIMITS: an LLM answer, only parsed when
     a row has both integers; a player missing from the answer is unknown (never 0, never "did not play").

Cached per fixture in `.tmp/player_shots/<date>/<eventId>.json` (non-empty answers only, so a failure is never
pinned). Fail-open: any error returns `({}, reason)`; nothing here raises. Tests mock `ask` / `gismo_doc`.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any, Callable, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parent.parent

QUERY_TMPL = ("{home} vs {away} on {date}: list every player who had at least one shot, with the number of total "
              "shots and shots on target, one per line as: Player name | shots | shots on target")
_ROW = re.compile(r"^[\s|*\-•]*([^|\d][^|]*?)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|?\s*$")


def _cache_file(date: str, event_id: Any, home: str, away: str, root: Path) -> Path:
    key = re.sub(r"[^\w.-]", "_", str(event_id or f"{home}_{away}"))
    return root / ".tmp" / "player_shots" / str(date) / f"{key}.json"


def _int(v: Any) -> Optional[int]:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _total(stats: dict, key: str) -> Optional[int]:
    return _int((((stats.get(key) or {}).get("value")) or {}).get("total"))


def parse_gismo_players(doc: Optional[dict]) -> dict:
    """{name: {shots: None, sot, played}} from a `stats_match_stats` doc; players without any stats are skipped."""
    out: dict = {}
    for side in ("home", "away"):
        players = (((doc or {}).get("match") or {}).get("teams") or {}).get(side, {}).get("players") or {}
        for p in players.values():
            st, name = p.get("stats") or {}, p.get("name")
            if not name or not st:
                continue
            mins = _total(st, "minutes")
            sot = _total(st, "shots_on_goal")
            if mins is None and sot is None:
                continue
            out[name] = {"shots": None, "sot": sot, "played": None if mins is None else mins > 0}
    return out


def parse_aimode_answer(text: str) -> dict:
    """{name: {shots, sot, played: None}} from `Name | shots | sot` rows; header and prose lines are ignored."""
    out: dict = {}
    for line in (text or "").splitlines():
        m = _ROW.match(line.replace("**", ""))
        if m and int(m.group(3)) <= int(m.group(2)):        # SOT can never exceed total shots
            out[m.group(1).strip()] = {"shots": int(m.group(2)), "sot": int(m.group(3)), "played": None}
    return out


def _ask_live(query: str) -> Optional[str]:
    import fetch_injuries_aimode as aim
    asker = aim.LiveAsker()
    try:
        asker.start()
        text = asker.ask(query)
    finally:
        asker.close()
    if aim.is_blocked_page(text or ""):
        raise RuntimeError("google captcha / unusual-traffic page")
    return aim.extract_answer(text or "", query)


def _gismo_live(query: str) -> Optional[dict]:
    import scrape_fixtures as sf
    return sf._gismo_doc(query)


def fetch_player_shots(home: str, away: str, date: str, event_id: Any = None, *, root: Path = ROOT,
                       ask: Optional[Callable[[str], Optional[str]]] = None,
                       gismo_doc: Optional[Callable[[str], Optional[dict]]] = None) -> tuple[dict, str]:
    """`({name: {"shots": int|None, "sot": int|None, "played": bool|None}}, reason)`; `{}` + reason when no source
    answered. `reason` names the source on success ("gismo", "google_ai_mode", "cache")."""
    path = _cache_file(date, event_id, home, away, root)
    try:
        cached = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(cached, dict) and cached.get("players"):
            return cached["players"], "cache"
    except (OSError, ValueError):
        pass
    why: list[str] = []
    mid = str(event_id or "").rsplit(":", 1)[-1]
    sources = []
    if mid.isdigit():
        sources.append(("gismo", lambda: parse_gismo_players((gismo_doc or _gismo_live)(f"stats_match_stats/{mid}"))))
    sources.append(("google_ai_mode", lambda: parse_aimode_answer(
        (ask or _ask_live)(QUERY_TMPL.format(home=home, away=away, date=date)))))
    for name, run in sources:
        try:
            players = run()
        except Exception as exc:  # noqa: BLE001 - fail open: a source error moves on to the next, never raises
            why.append(f"{name} error: {type(exc).__name__}: {exc}")
            continue
        if players:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"source": name, "players": players}), encoding="utf-8")
            except OSError:
                pass
            return players, name
        why.append(f"{name}: no player shots")
    return {}, "; ".join(why)


def main(argv: Optional[list[str]] = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Per-player shots / SOT for one finished fixture.")
    ap.add_argument("--home", required=True)
    ap.add_argument("--away", required=True)
    ap.add_argument("--date", required=True, help="YYYY-MM-DD")
    ap.add_argument("--event-id", default=None, help="e.g. sr:match:12345678 (enables the gismo source)")
    a = ap.parse_args(argv)
    players, reason = fetch_player_shots(a.home, a.away, a.date, a.event_id)
    print(json.dumps({"reason": reason, "players": players}, indent=2, ensure_ascii=False))
    return 0 if players else 1


if __name__ == "__main__":
    raise SystemExit(main())
