"""prior_features.py - candidate features from the dropped prior-engine data sources (fix plan 2026-11-23, issue 16).

Nothing here is wired into live picks. Each source is one fail-open function `<source>(leg, data_root)` that returns
{"value": float, "ts": ISO time the information was known, "src": short note} or None. Any error, missing file or
failed team join gives None, never an exception. The value is oriented to the leg: positive means "this selection is
more likely to win" (rating sources need the leg's side, see `orientation`).

No look-ahead: `feature(source, leg, data_root)` drops a value whose `ts` is not strictly before the leg's kickoff.
Rating sources only use matches dated before the kickoff date.

Each source sits behind its own flag `ORACLE_PRIOR_<SOURCE>` (default OFF; `enabled(source)`); the owner turns one on
only after the replay report (`tools/prior_features_wf.py`) shows it clears the acceptance bar.

Sources (data under <data_root>, normally the live .tmp, read only):
  odds_move                  log(06:00 odds) - log(latest closing sighting before kickoff), closing_odds/<date>.jsonl.
                             Positive = the price shortened. Known only at about T-20 min, never at 06:00.
  spi                        FiveThirtyEight SPI (spi/spi_features.csv). Discontinued (frozen 2023, site shut 2025):
                             historical only.
  elo_fd                     SPI replacement: Elo walk-forward over football_data_uk/matches.jsonl.gz.
  clubelo                    SPI replacement: cached ClubElo snapshot clubelo/ratings_<date>.json.
  transfermarkt_value_ratio  log(home squad value / away squad value) from the Kaggle Transfermarkt valuations
                             (kaggle/player-scores/player_valuations.csv + clubs.csv).
  sofascore_xg               xg/sofascore_xg.json team xG difference, only where the leg's xG did not come from Sofascore.
  aimode_stats               stats_aimode/<date>/<event>.json goal difference per game of the last matches.
  apify_stats                apify/<date>/<event>.json (only stored when APIFY_TOKEN runs) goal difference per game.
  kaggle                     kaggle/xg-ppda/understat_per_game.csv rolling expected points per game (ends 2020).
PR 9 hooks (stubs, always None until feature/sportybet-data-wiring lands): referees, fh_table, league_summary,
top_cards, insights, p_sb.
"""
import csv
import gzip
import json
import logging
import math
import os
import re
from collections import defaultdict
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from tools.lib.team_names import normalise_team

log = logging.getLogger("prior_features")

SOURCES = ("odds_move", "spi", "elo_fd", "clubelo", "transfermarkt_value_ratio", "sofascore_xg", "aimode_stats",
           "apify_stats", "kaggle")
PR9_HOOKS = ("referees", "fh_table", "league_summary", "top_cards", "insights", "p_sb")
ELO_K, ELO_HFA, ELO_START = 20.0, 60.0, 1500.0
MAX_STALE_DAYS = 400   # a rating last updated longer ago than this is not a current prior (SPI 2018, Understat 2020)


def flag_name(source):
    return f"ORACLE_PRIOR_{source.upper()}"


def enabled(source):
    """True only when ORACLE_PRIOR_<SOURCE>=on. Default off for every source."""
    return os.environ.get(flag_name(source), "").strip().lower() == "on"


# ------------------------------------------------------------------ leg helpers
def parse_ts(x):
    if not x:
        return None
    try:
        s = str(x).strip().replace("Z", "+00:00")
        if len(s) == 10:
            s += "T00:00:00+00:00"
        d = datetime.fromisoformat(s)
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def kickoff(leg):
    return parse_ts(leg.get("kickoff_utc"))


def _date(leg):
    ko = kickoff(leg)
    return ko.date().isoformat() if ko else None


_POS = re.compile(r"\b(over|yes)\b", re.I)
_NEG = re.compile(r"\b(under|no)\b", re.I)


def orientation(leg):
    """+1 when a stronger HOME side makes this selection more likely, -1 when a stronger AWAY side does, None when the
    selection has no side (totals, BTTS, 'Home or Away', draws)."""
    b = leg.get("book_as") or {}
    mn, sel = str(b.get("market_name") or "").lower(), str(b.get("selection_desc") or "").strip().lower()
    if not mn:
        return None
    if mn.startswith(("1x2", "double chance", "handicap", "asian handicap", "draw no bet", "1st half - double chance",
                      "2nd half - double chance", "1st half - 1x2", "2nd half - 1x2")):
        if sel in ("home or away", "12", "draw", "x") or not sel:
            return None
        if sel.startswith(("home", "1")):
            return 1
        if sel.startswith(("away", "2", "draw or away", "x2")):
            return -1
        return None
    if mn == "multiscores":
        m = re.match(r"\s*(\d+)\s*:\s*(\d+)", sel)
        if not m or int(m.group(1)) == int(m.group(2)):
            return None
        return 1 if int(m.group(1)) > int(m.group(2)) else -1
    team = 1 if re.search(r"\bhome\b", mn) else (-1 if re.search(r"\baway\b", mn) else 0)
    if not team or "no bet" in mn:
        return None
    if _POS.search(sel):
        return team
    if _NEG.search(sel):
        return -team
    return None


# ------------------------------------------------------------------ team join
class TeamIndex:
    """Name -> source key. Exact normalised name first, then the SportyBet -> football-data alias from
    football_data_uk/team_map.json, then a unique shared-core-word match."""

    def __init__(self, names, aliases=None):
        self.by_norm = {}
        for n in names:
            self.by_norm.setdefault(normalise_team(n), n)
        self.aliases = aliases or {}
        self.by_tok = defaultdict(set)
        for k in self.by_norm:
            for t in k.split():
                if len(t) >= 4:
                    self.by_tok[t].add(k)

    def find(self, name):
        if not name:
            return None
        k = normalise_team(name)
        if k in self.by_norm:
            return self.by_norm[k]
        a = self.aliases.get(k)
        if a and normalise_team(a) in self.by_norm:
            return self.by_norm[normalise_team(a)]
        cands = None
        for t in k.split():
            if len(t) >= 4 and t in self.by_tok:
                cands = self.by_tok[t] if cands is None else cands & self.by_tok[t]
        if cands and len(cands) == 1:
            return self.by_norm[next(iter(cands))]
        return None


@lru_cache(maxsize=4)
def _aliases(data_root):
    """{normalised SportyBet name: football-data name} from the evidence-backed team map."""
    try:
        d = json.loads((Path(data_root) / "football_data_uk" / "team_map.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for v in (d.get("teams") or {}).values():
        for sn in v.get("sporty_names") or []:
            out[normalise_team(sn)] = v.get("fd_team")
    return out


def _pair(idx, leg):
    return idx.find(leg.get("home")), idx.find(leg.get("away"))


def _asof(series, d):
    """Last (date, value) in a date-sorted series with date < d."""
    best = None
    for sd, v in series:
        if sd >= d:
            break
        best = (sd, v)
    return best


# ------------------------------------------------------------------ odds movement
@lru_cache(maxsize=64)
def _closing(data_root, date):
    out = {}
    p = Path(data_root) / "closing_odds" / f"{date}.jsonl"
    if not p.exists():
        return out
    with open(p, encoding="utf-8") as fh:
        for line in fh:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            k = (str(r.get("eventId")), str(r.get("type_key")))
            out.setdefault(k, []).append((str(r.get("seen_at") or ""), r.get("odds_closing")))
    for v in out.values():
        v.sort()
    return out


def odds_move(leg, data_root):
    ko, d = kickoff(leg), _date(leg)
    if not ko or not d or not leg.get("odds"):
        return None
    rows = _closing(str(data_root), d).get((str(leg.get("eventId")), str(leg.get("type_key")))) or []
    rows = [(s, o) for s, o in rows if parse_ts(s) and parse_ts(s) < ko and o and float(o) > 1]
    if not rows:
        return None
    seen, close = rows[-1]
    return {"value": math.log(float(leg["odds"])) - math.log(float(close)), "ts": seen, "src": "closing_odds"}


# ------------------------------------------------------------------ ratings
@lru_cache(maxsize=4)
def _spi(data_root):
    series = defaultdict(list)
    with open(Path(data_root) / "spi" / "spi_features.csv", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            for side in ("home", "away"):
                try:
                    series[r[side]].append((r["date"], float(r[f"{side}_spi"])))
                except (KeyError, ValueError, TypeError):
                    continue
    for v in series.values():
        v.sort()
    return series, TeamIndex(series.keys(), _aliases(data_root))


def _age_days(a, b):
    try:
        return (datetime.fromisoformat(b[:10]) - datetime.fromisoformat(str(a)[:10])).days
    except ValueError:
        return 10 ** 6


def _rating_feature(series, idx, leg, scale, src):
    sign, d = orientation(leg), _date(leg)
    if sign is None or not d:
        return None
    h, a = _pair(idx, leg)
    if not h or not a:
        return None
    rh, ra = _asof(series[h], d), _asof(series[a], d)
    if not rh or not ra or _age_days(min(rh[0], ra[0]), d) > MAX_STALE_DAYS:
        return None
    return {"value": sign * (rh[1] - ra[1]) / scale, "ts": max(rh[0], ra[0]), "src": src}


def spi(leg, data_root):
    series, idx = _spi(str(data_root))
    return _rating_feature(series, idx, leg, 10.0, "spi")


@lru_cache(maxsize=4)
def _elo_fd(data_root):
    """{team: [(match date, rating after that match)]}, Elo over every played football-data match."""
    rows = []
    with gzip.open(Path(data_root) / "football_data_uk" / "matches.jsonl.gz", "rt", encoding="utf-8") as fh:
        for line in fh:
            try:
                m = json.loads(line)
            except ValueError:
                continue
            if m.get("played") and m.get("date") and m.get("fthg") is not None and m.get("ftag") is not None:
                rows.append((m["date"], m["home"], m["away"], int(m["fthg"]), int(m["ftag"])))
    rows.sort()
    r, series = {}, defaultdict(list)
    for d, h, a, hg, ag in rows:
        eh, ea = r.get(h, ELO_START), r.get(a, ELO_START)
        exp = 1 / (1 + 10 ** (-(eh + ELO_HFA - ea) / 400))
        res = 1.0 if hg > ag else (0.5 if hg == ag else 0.0)
        k = ELO_K * math.log(abs(hg - ag) + 1 + 1e-9) if hg != ag else ELO_K
        r[h], r[a] = eh + k * (res - exp), ea - k * (res - exp)
        series[h].append((d, r[h]))
        series[a].append((d, r[a]))
    return series, TeamIndex(series.keys(), _aliases(data_root))


def elo_fd(leg, data_root):
    series, idx = _elo_fd(str(data_root))
    return _rating_feature(series, idx, leg, 400.0, "elo_fd")


@lru_cache(maxsize=4)
def _clubelo(data_root):
    snaps = sorted((Path(data_root) / "clubelo").glob("ratings_*.json"))
    series = defaultdict(list)
    for p in snaps:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for c in d.get("clubs") or []:
            if c.get("club") and c.get("elo") is not None:
                series[c["club"]].append((str(d.get("date")), float(c["elo"])))
    for v in series.values():
        v.sort()
    return series, TeamIndex(series.keys(), _aliases(data_root))


def clubelo(leg, data_root):
    series, idx = _clubelo(str(data_root))
    return _rating_feature(series, idx, leg, 400.0, "clubelo")


@lru_cache(maxsize=4)
def _tm_raw(data_root):
    base = Path(data_root) / "kaggle" / "player-scores"
    names = {}
    with open(base / "clubs.csv", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            names[r["club_id"]] = r["name"]
    per_player = defaultdict(list)
    with open(base / "player_valuations.csv", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            try:
                per_player[r["player_id"]].append((r["date"], float(r["market_value_in_eur"]), r["current_club_id"]))
            except (KeyError, ValueError):
                continue
    for v in per_player.values():
        v.sort()
    return names, per_player


@lru_cache(maxsize=64)
def _tm_asof(data_root, d):
    """{club name: (squad value, latest valuation date)} from each player's last valuation before d (only valuations
    within 400 days, so retired / moved-abroad players drop out)."""
    names, per_player = _tm_raw(data_root)
    lo = f"{int(d[:4]) - 1}{d[4:]}"
    tot, last = defaultdict(float), {}
    for vals in per_player.values():
        v = _asof([(x[0], x) for x in vals], d)
        if not v or v[0] < lo:
            continue
        _, (vd, val, club) = v
        n = names.get(club)
        if n:
            tot[n] += val
            last[n] = max(last.get(n, ""), vd)
    return {n: (tot[n], last[n]) for n in tot}, TeamIndex(tot.keys(), _aliases(data_root))


def transfermarkt_value_ratio(leg, data_root):
    sign, d = orientation(leg), _date(leg)
    if sign is None or not d:
        return None
    vals, idx = _tm_asof(str(data_root), d)
    h, a = _pair(idx, leg)
    if not h or not a or vals[h][0] <= 0 or vals[a][0] <= 0:
        return None
    return {"value": sign * math.log(vals[h][0] / vals[a][0]), "ts": max(vals[h][1], vals[a][1]), "src": "tm"}


# ------------------------------------------------------------------ team-form sources
@lru_cache(maxsize=4)
def _sofascore(data_root):
    p = Path(data_root) / "xg" / "sofascore_xg.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    ts = datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat()
    teams = d.get("teams", d) if isinstance(d, dict) else {}
    return teams, ts, TeamIndex(teams.keys(), _aliases(data_root))


def sofascore_xg(leg, data_root):
    st = leg.get("stats") or {}
    if "sofascore" in json.dumps(st.get("xg_src") or st.get("xg_source") or "").lower():
        return None  # already the xG source of this leg
    sign = orientation(leg)
    if sign is None:
        return None
    teams, ts, idx = _sofascore(str(data_root))
    h, a = _pair(idx, leg)
    if not h or not a:
        return None
    th, ta = teams[h], teams[a]
    return {"value": sign * ((th["xgf"] - th["xga"]) - (ta["xgf"] - ta["xga"])), "ts": ts, "src": "sofascore"}


def _gd_per_game(rows, d):
    rs = [r for r in rows or [] if str(r.get("date") or "") < d and r.get("gf") is not None and r.get("ga") is not None]
    if len(rs) < 3:
        return None
    return sum(float(r["gf"]) - float(r["ga"]) for r in rs) / len(rs)


def _event_file_feature(leg, data_root, sub, src):
    sign, d = orientation(leg), _date(leg)
    if sign is None or not d:
        return None
    p = Path(data_root) / sub / d / (str(leg.get("eventId")).replace(":", "_") + ".json")
    if not p.exists():
        return None
    doc = json.loads(p.read_text(encoding="utf-8"))
    sides = doc.get("sides") or {}
    gh = _gd_per_game((sides.get("home") or {}).get("rows"), d)
    ga = _gd_per_game((sides.get("away") or {}).get("rows"), d)
    if gh is None or ga is None:
        return None
    return {"value": sign * (gh - ga), "ts": doc.get("fetchedAt"), "src": src}


def aimode_stats(leg, data_root):
    return _event_file_feature(leg, data_root, "stats_aimode", "aimode")


def apify_stats(leg, data_root):
    return _event_file_feature(leg, data_root, "apify", "apify")


@lru_cache(maxsize=4)
def _kaggle(data_root):
    series = defaultdict(list)
    with open(Path(data_root) / "kaggle" / "xg-ppda" / "understat_per_game.csv", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            try:
                series[r["team"]].append((r["date"][:10], float(r["xpts"])))
            except (KeyError, ValueError):
                continue
    roll = {}
    for t, v in series.items():
        v.sort()
        out = []
        for i in range(len(v)):
            w = v[max(0, i - 9):i + 1]
            out.append((v[i][0], sum(x[1] for x in w) / len(w)))
        roll[t] = out
    return roll, TeamIndex(roll.keys(), _aliases(data_root))


def kaggle(leg, data_root):
    series, idx = _kaggle(str(data_root))
    return _rating_feature(series, idx, leg, 1.0, "kaggle_understat_xpts")


def _pr9_stub(leg, data_root):
    """Placeholder until PR 9 (feature/sportybet-data-wiring) stores the block in the event stats."""
    return None


referees = fh_table = league_summary = top_cards = insights = p_sb = _pr9_stub

FUNCS = {s: globals()[s] for s in SOURCES + PR9_HOOKS}


# ------------------------------------------------------------------ public entry
def feature(source, leg, data_root):
    """Fail-open, look-ahead-guarded value of one source for one leg: float or None."""
    try:
        r = FUNCS[source](leg, data_root)
    except Exception as e:  # noqa: BLE001 - fail open by design
        log.debug("prior source %s failed: %s", source, e)
        return None
    if not r or r.get("value") is None or not math.isfinite(float(r["value"])):
        return None
    ts, ko = parse_ts(r.get("ts")), kickoff(leg)
    if ts is None or ko is None or ts >= ko:
        return None
    return float(r["value"])


def join_rate(source, legs, data_root):
    """Share of distinct fixtures (eventId) with a value on at least one leg; logged."""
    ev, hit = set(), set()
    for leg in legs:
        ev.add(leg.get("eventId"))
        if feature(source, leg, data_root) is not None:
            hit.add(leg.get("eventId"))
    rate = len(hit) / len(ev) if ev else 0.0
    log.info("prior source %s: joined %d of %d fixtures (%.1f%%)", source, len(hit), len(ev), 100 * rate)
    return rate
