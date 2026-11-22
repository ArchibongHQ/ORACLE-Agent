"""fetch_player_rates.py - PRE-MATCH per-player shots / shots-on-target per 90 for the stats-v1 PLAYER_SHOTS story.

The sidecar (SportyBet scrape) carries no per-player shots or minutes before kickoff (stats.lineup is empty until the
XI is announced, topGoals / topAssists name one player each), and fetch_player_shots.py settles finished matches only.
CLAUDE.md rule 6 (data is never a blocker): the fallback tier is Google AI Mode through Playwright, the same page
loader as fetch_player_shots.py / fetch_stats_aimode.py (fetch_injuries_aimode.LiveAsker, no new browser layer).

One question per fixture; the answer is parsed from rows
    Player name | team | shots per 90 | shots on target per 90 | minutes played | team matches played
into `{"name", "team", "side", "shots_p90", "sot_p90", "minutes", "matches"}` records (side = home / away / None by
team name). A row is kept only when it has at least one rate plus minutes and team matches (tools/player_shots_model:
expected minutes are never guessed) and passes sanity bounds (sot <= shots, shots/90 <= 12, minutes <= 100 per match).
An LLM answer is a soft source: a player it omits is unknown (unpriced), never zero.

Cache: `.tmp/player_shots/rates/<date>/<eventId>.json` (non-empty answers only, so a failure is never pinned).
Env switch ORACLE_PLAYER_RATES: `off` = no rates at all; `cache` (DEFAULT, so tests and offline runs never touch the
network) = read the cache only; `on` = cache, then the live Google AI Mode question. Fail-open: nothing here raises.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Callable, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parent.parent
QUERY_TMPL = ("{home} vs {away} on {date}: for the players most likely to start for each team (forwards, wingers, "
              "attacking midfielders), give this season's league stats, one per line as: Player name | team | shots "
              "per 90 | shots on target per 90 | minutes played | team matches played")
_NUM = re.compile(r"^\d+(?:\.\d+)?$")


def mode() -> str:
    m = os.environ.get("ORACLE_PLAYER_RATES", "cache").strip().lower()
    return m if m in ("off", "cache", "on") else "cache"


def _cache_file(date: str, event_id: Any, home: str, away: str, root: Path) -> Path:
    key = re.sub(r"[^\w.-]", "_", str(event_id or f"{home}_{away}"))
    return root / ".tmp" / "player_shots" / "rates" / str(date) / f"{key}.json"


def _num(tok: str) -> Optional[float]:
    tok = tok.strip().replace(",", ".")
    return float(tok) if _NUM.match(tok) else None


def parse_answer(text: str, home: str = "", away: str = "") -> list:
    """Records from `Name | team | shots/90 | sot/90 | minutes | matches` rows; header and prose lines are ignored."""
    from tools.player_shots_model import side_of_team
    out = []
    for line in (text or "").replace("**", "").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 6 or not cells[0] or _num(cells[0]) is not None:
            continue
        sh, sot, mins, matches = (_num(c) for c in cells[2:])
        if (sh is None and sot is None) or mins is None or not matches:
            continue
        if (sh is not None and sh > 12) or (sot is not None and sot > 8) or (sh is not None and sot is not None and sot > sh):
            continue
        if mins <= 0 or mins > 100 * matches:
            continue
        out.append({"name": cells[0], "team": cells[1], "side": side_of_team(cells[1], home, away),
                    "shots_p90": sh, "sot_p90": sot, "minutes": mins, "matches": matches})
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


def fetch_player_rates(home: str, away: str, date: str, event_id: Any = None, *, root: Path = ROOT,
                       live: Optional[bool] = None, ask: Optional[Callable[[str], Optional[str]]] = None) -> tuple:
    """`(records, reason)`; `([], reason)` when switched off, nothing cached (and live off) or the answer had no
    usable rows. reason is "cache" / "google_ai_mode" on success. `live` None = follow ORACLE_PLAYER_RATES."""
    m = mode()
    if m == "off":
        return [], "ORACLE_PLAYER_RATES=off"
    path = _cache_file(date, event_id, home, away, root)
    try:
        cached = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(cached, dict) and cached.get("players"):
            return cached["players"], "cache"
    except (OSError, ValueError):
        pass
    if not (m == "on" if live is None else live):
        return [], "no cached per-player rates (ORACLE_PLAYER_RATES=cache: live fetch off)"
    try:
        players = parse_answer((ask or _ask_live)(QUERY_TMPL.format(home=home, away=away, date=date)), home, away)
    except Exception as exc:  # noqa: BLE001 - fail open: a source error is a reason, never an exception
        return [], f"google_ai_mode error: {type(exc).__name__}: {exc}"
    if not players:
        return [], "google_ai_mode: no usable per-player rows"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"source": "google_ai_mode", "players": players}), encoding="utf-8")
    except OSError:
        pass
    return players, "google_ai_mode"


def main(argv: Optional[list] = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Pre-match per-player shots/SoT per 90 for one fixture.")
    ap.add_argument("--home", required=True)
    ap.add_argument("--away", required=True)
    ap.add_argument("--date", required=True, help="YYYY-MM-DD")
    ap.add_argument("--event-id", default=None)
    a = ap.parse_args(argv)
    players, reason = fetch_player_rates(a.home, a.away, a.date, a.event_id, live=True)
    print(json.dumps({"reason": reason, "players": players}, indent=2, ensure_ascii=False))
    return 0 if players else 1


if __name__ == "__main__":
    raise SystemExit(main())
