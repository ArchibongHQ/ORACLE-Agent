"""Policy gates for the single Python engine (plan §4.1 `gates.py` row, §2 owner rules).

Pure functions over a *candidate dict*; no I/O, no clock reads (`now` is a parameter).
Gate functions return ``{"ok": bool, "reason": str | None}``.

Candidate keys used (all optional unless a gate says otherwise):
  market_type str, label str, odds float, p_model, q_fair, p_blend, ev (EV number), margin,
  probs dict {'home','draw','away','over25','btts'}, flags dict, kickoff_utc, and the sidecar
  event dict under ``fixture`` (aliases ``event``; or ``ev`` when it is a dict).

Ported from TS (packages/engine/src/marketsV3/):
  oracleBetMarketEngine.ts  G1-G6 :2465-2491 (G1 FIXED: vs q_fair, not 1/home 1X2 price, cf :6546),
                            call sites :6531-6632, news gating :2343-2456, detectRegime :2571-2620,
                            GEM :7016-7043, slate sanity :9046-9092
  ownerOverrides.ts         O1-O3 + O5 :25-131 ; engine call sites :5657-5684, :6838-6866
  selectionV3.ts            S5 :876-914
  safety/underBan.ts        Under ban regex :52-60
  .claude/skills/oracle-bet-candidates/SKILL.md :113  G7 (no TS implementation existed)
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

# ── Constants ───────────────────────────────────────────────────────────────
G1_DIVERGENCE_VALUE = 0.15  # was 0.30 in the old Python engine; TS was 0.15 for all tracks
G1_DIVERGENCE_BANKER = 0.10
G2_MIN_MODEL_1X2 = 0.50  # model must be strictly > 0.50
G4_OVER25_MAX = 0.45  # BTTS No vetoed when model O2.5 strictly > 0.45
G5_DRAW_MAX = 0.30  # DC12 vetoed when draw strictly > 0.30
G6_LONG_PRICE = 2.5  # Away win at odds strictly > 2.5 ...
G6_MIN_MODEL = 0.40  # ... needs model strictly > 0.40
G7_STRONG_LEAN = 0.55  # NEW constant (no TS original): a "strong 1X2 lean" is a side >= 55%

S5_SHIP_MIN_LEAD_MINUTES = 60
S5_LATE_ROW_MIN_LEAD_MINUTES = 15
KICKOFF_HARD_BUFFER_MINUTES = 10  # owner rule: nothing within 10 min of kickoff, ever

SLATE_CAP_RATE_MAX = 0.25
SLATE_DIRECTION_SKEW_MAX = 0.70
HIGH_STAKES_ENV_DEFLATOR = 0.8
HIGH_VARIANCE_TIER = 3

_EPS = 1e-9


def _ok() -> dict:
    return {"ok": True, "reason": None}


def _fail(reason: str) -> dict:
    return {"ok": False, "reason": reason}


def _num(x):
    """float or None (never raises, rejects NaN/inf/bool)."""
    if isinstance(x, bool) or x is None:
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v and v not in (float("inf"), float("-inf")) else None


def _gt(a: float, b: float) -> bool:
    return a - b > _EPS


def _ge(a: float, b: float) -> bool:
    return a - b > -_EPS


def _flags(c: dict) -> dict:
    return c.get("flags") or {}


def _probs(c: dict) -> dict:
    return c.get("probs") or {}


def _pm(c: dict):
    """Model win prob: `p_model`, falling back to the shared-contract `p_ship`."""
    p = _num(c.get("p_model"))
    return p if p is not None else _num(c.get("p_ship"))


def _pick(d: dict, *keys):
    """First present (non-None) value among alternate key spellings (camelCase / snake_case)."""
    for k in keys:
        if d.get(k) is not None:
            return d[k]
    return None


def _side(c: dict) -> str | None:
    """Candidate side ('home'|'away'|'draw'|...); falls back to parsing the label."""
    s = c.get("side")
    if s:
        return str(s).lower()
    lab = str(c.get("label") or "").lower()
    for w in ("away", "home", "draw"):
        if re.search(r"\b" + w + r"\b", lab):
            return w
    return None


def _event(c: dict) -> dict:
    """The sidecar event dict (key `fixture`, `event`, or a dict-valued `ev`)."""
    for k in ("fixture", "event", "ev"):
        if isinstance(c.get(k), dict):
            return c[k]
    return {}


# ── Under ban ───────────────────────────────────────────────────────────────
# An Under leg anywhere in the market type ("under25", "fh_under05", "home_or_under25",
# "corners_under_7_5", "bh_under15_yes"). Anchored on a digit so "sunderland" never matches.
_UNDER_TYPE = re.compile(r"(?:^|_)under_?\d")
_UNDER_DESC = re.compile(r"\bunder\s*-?\d", re.IGNORECASE)  # safety/underBan.ts:52


# "Both Halves Under 1.5 - No" is an Over-type claim; pinned to the 1.5 line (only that market is on the owner's list)
_BH_UNDER_NO = re.compile(r"^bh_under15_no$")
_BH_UNDER_NO_LABEL = re.compile(r"^\s*both halves under\s*1\.5\s*-?\s*no\s*$", re.I)


def is_under_goals(market_type: str | None) -> bool:
    """True when the market type carries an Under leg (owner rule: no Under ever ships)."""
    mt = str(market_type or "").lower()
    return bool(mt) and not _BH_UNDER_NO.match(mt) and _UNDER_TYPE.search(mt) is not None


def gate_under_ban(c: dict) -> dict:
    """An Under never ships as itself (it is pivoted to the AH ladder instead)."""
    label = str(c.get("label") or "")
    if is_under_goals(c.get("market_type")) or (
        _UNDER_DESC.search(label) and not _BH_UNDER_NO_LABEL.match(label)
    ):
        return _fail("Under ban: an Under never ships as itself (pivot to AH ladder)")
    return _ok()


# ── Post-mortem gates G1-G7 ─────────────────────────────────────────────────
def gate_g1(c: dict, track: str | None = None) -> dict:
    """Divergence veto vs the MARKET'S OWN fair price (q_fair).

    TS bug (oracleBetMarketEngine.ts ~6546) measured against 1/home-1X2-price for every non-DC
    market. Here the reference is the de-vigged fair of the very market being bet. Veto at
    >= 15pp (Value) / 10pp (Banker). Missing p_model or q_fair -> gate cannot fire (inert).
    """
    p, q = _pm(c), _num(c.get("q_fair"))
    if p is None or q is None:
        return _ok()
    track = str(track or _flags(c).get("track") or c.get("track") or "value").lower()
    limit = G1_DIVERGENCE_BANKER if track == "banker" else G1_DIVERGENCE_VALUE
    diff = abs(p - q)
    if _ge(diff, limit):
        return _fail(f"G1 divergence {diff * 100:.1f}pp vs market fair >= {limit * 100:.0f}pp ({track})")
    return _ok()


def gate_g2(c: dict) -> dict:
    """1X2 picks need model > 50% (a Draw leg passes only with flags.draw_admitted)."""
    mt = c.get("market_type")
    if mt not in ("match_result", "match_result_draw"):
        return _ok()
    is_draw = mt == "match_result_draw" or _side(c) == "draw"
    if is_draw and _flags(c).get("draw_admitted"):
        return _ok()
    p = _pm(c)
    if p is None or not _gt(p, G2_MIN_MODEL_1X2):
        return _fail("G2 1X2 model <= 50%")
    return _ok()


def gate_g3(c: dict) -> dict:
    """BTTS Yes vetoed when the Heavy-Superior flag fires (flags.heavy_superior)."""
    if c.get("market_type") == "btts_yes" and _flags(c).get("heavy_superior"):
        return _fail("G3 BTTS Yes vs Heavy Superior")
    return _ok()


def gate_g4(c: dict) -> dict:
    """BTTS No vetoed when model O2.5 > 45% (missing O2.5 -> inert)."""
    if c.get("market_type") != "btts_no":
        return _ok()
    o25 = _num(_probs(c).get("over25"))
    if o25 is not None and _gt(o25, G4_OVER25_MAX):
        return _fail("G4 BTTS No vs O2.5 > 45%")
    return _ok()


def gate_g5(c: dict) -> dict:
    """DC12 vetoed when model draw > 30% (missing draw prob -> inert)."""
    if c.get("market_type") != "dc_12":
        return _ok()
    d = _num(_probs(c).get("draw"))
    if d is not None and _gt(d, G5_DRAW_MAX):
        return _fail(f"G5 DC12 draw {d * 100:.1f}%")
    return _ok()


def gate_g6(c: dict) -> dict:
    """Away win at odds > 2.5 needs model > 40%."""
    if c.get("market_type") != "match_result" or _side(c) != "away":
        return _ok()
    odds, p = _num(c.get("odds")), _pm(c)
    if odds is not None and _gt(odds, G6_LONG_PRICE) and (p is None or not _gt(p, G6_MIN_MODEL)):
        return _fail("G6 Away Win long price needs model > 40%")
    return _ok()


def gate_g7(c: dict) -> dict:
    """Over 2.5 on a fixture with a strong 1X2 lean (side >= 55%) is vetoed: prefer the 1X2 lean.

    Set flags.lean_1x2_available=False when the lean itself cannot ship (owner rule 4: DQS < 70
    or vetoed) so the Over is not killed for nothing.
    """
    if c.get("market_type") != "over25":
        return _ok()
    pr = _probs(c)
    sides = [v for v in (_num(pr.get("home")), _num(pr.get("away"))) if v is not None]
    if sides and _ge(max(sides), G7_STRONG_LEAN) and _flags(c).get("lean_1x2_available", True):
        return _fail(f"G7 strong 1X2 lean {max(sides) * 100:.0f}% preferred over Over 2.5")
    return _ok()


_POST_MORTEM = (gate_g1, gate_g2, gate_g3, gate_g4, gate_g5, gate_g6, gate_g7)


def post_mortem_gates(c: dict) -> dict:
    """Run G1-G7; reasons of every failing gate are joined with '; '."""
    return _combine(g(c) for g in _POST_MORTEM)


def _combine(results) -> dict:
    reasons = [r["reason"] for r in results if not r["ok"]]
    return _fail("; ".join(reasons)) if reasons else _ok()


# ── S5 kickoff lead ─────────────────────────────────────────────────────────
def _parse_utc(s) -> datetime | None:
    if isinstance(s, datetime):
        return s if s.tzinfo else s.replace(tzinfo=timezone.utc)
    try:
        d = datetime.fromisoformat(str(s).strip().replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def minutes_to_kickoff(kickoff_utc, now: datetime) -> float | None:
    ko = _parse_utc(kickoff_utc)
    n = _parse_utc(now)
    if ko is None or n is None:
        return None
    return (ko - n).total_seconds() / 60.0


def kickoff_lead_state(
    kickoff_utc,
    now: datetime,
    ship_min: float = S5_SHIP_MIN_LEAD_MINUTES,
    late_min: float = S5_LATE_ROW_MIN_LEAD_MINUTES,
) -> str:
    """'ship' (>=60 min), 'late' (15-60: table row only, never a slip), else 'exclude'.

    The 10-minute hard buffer always excludes, even if `late_min` is configured lower.
    Unparseable kickoff -> 'exclude' (fail-closed).
    """
    m = minutes_to_kickoff(kickoff_utc, now)
    if m is None or m < KICKOFF_HARD_BUFFER_MINUTES:
        return "exclude"
    if m >= ship_min:
        return "ship"
    if m >= late_min:
        return "late"
    return "exclude"


def gate_kickoff(c: dict, now: datetime, allow_late: bool = False) -> dict:
    """S5 + hard buffer. `allow_late` admits the 15-60 min window (flagged table rows only)."""
    ko = c.get("kickoff_utc") or _pick(_event(c), "kickoff_utc", "kickoffUtc")
    m = minutes_to_kickoff(ko, now)
    if m is None:
        return _fail("kickoff unparseable (S5 fail-closed)")
    if m <= 0:
        return _fail("kickoff passed")
    if m < KICKOFF_HARD_BUFFER_MINUTES:
        return _fail(f"kickoff inside {KICKOFF_HARD_BUFFER_MINUTES}-min hard buffer")
    state = kickoff_lead_state(ko, now)
    if state == "ship" or (state == "late" and allow_late):
        return _ok()
    if state == "late":
        return _fail(f"S5 late window ({m:.0f} min < {S5_SHIP_MIN_LEAD_MINUTES}): not shippable")
    return _fail(f"S5 kickoff in {m:.0f} min < {S5_LATE_ROW_MIN_LEAD_MINUTES}")


# ── Owner overrides O1-O3 (+O5 confidence folding) ──────────────────────────
RIVALRY_PAIRS = (
    ("braga", "guimaraes"), ("everton", "liverpool"), ("arsenal", "tottenham"),
    ("milan", "inter"), ("roma", "lazio"), ("sevilla", "betis"),
    ("flamengo", "fluminense"), ("boca", "river"), ("galatasaray", "fenerbahce"),
    ("celtic", "rangers"), ("partizan", "zvezda"), ("besiktas", "fenerbahce"),
    ("besiktas", "galatasaray"), ("schalke", "dortmund"), ("sporting", "benfica"),
    ("porto", "benfica"),
)  # ownerOverrides.ts:25-42


def _norm(t) -> str:
    return re.sub(r"[^a-z0-9]", "", str(t or "").lower())


def detect_high_stakes(home: str, away: str, standings: dict | None = None) -> dict:
    """O2: rivalry pair or top-4 clash with PPG gap <= 0.5 (ownerOverrides.ts:47-80)."""
    h, a = _norm(home), _norm(away)
    for x, y in RIVALRY_PAIRS:
        if (x in h and y in a) or (y in h and x in a):
            return {"high_stakes": True, "reason": "rivalry pair"}
    sh, sa = (standings or {}).get("home") or {}, (standings or {}).get("away") or {}
    ph, pa = _num(sh.get("pos")), _num(sa.get("pos"))
    pts_h, pts_a = _num(sh.get("points")), _num(sa.get("points"))
    pl_h, pl_a = _num(sh.get("played")) or 0, _num(sa.get("played")) or 0
    if (
        ph is not None and pa is not None and ph <= 4 and pa <= 4
        and pts_h is not None and pts_a is not None and pl_h >= 5 and pl_a >= 5
        and abs(pts_h / pl_h - pts_a / pl_a) <= 0.5 + _EPS
    ):
        return {"high_stakes": True, "reason": "top-4 clash, PPG gap <= 0.5"}
    return {"high_stakes": False, "reason": None}


# Competition tiers. Ported from TS `leagueTier` (oracleBetMarketEngine.ts) so the
# owner rules that key off a tier (O3's high-variance test) read the SAME number
# in both engines. Tiers only order processing and set bar depth; they never
# exclude a fixture, so an unmapped competition falls to 4 (last) rather than
# being guessed upward.
# Patterns are regexes, ported 1:1 from the TS pattern lists. TS anchors Serie A
# with `\b` (so "Serie AB" is NOT tier 1); every other pattern is a plain
# substring there, and stays one here.
_TIER1_PATTERNS = tuple(re.compile(p, re.IGNORECASE) for p in (
    r"premier league", r"la liga|primera divisi", r"serie a\b", r"bundesliga",
    r"ligue 1", r"champions league", r"europa league", r"conference league",
))
_TIER2_PATTERNS = tuple(re.compile(p, re.IGNORECASE) for p in (
    r"championship", r"eredivisie", r"primeira liga", r"super lig|süper lig",
    r"saudi pro league|stars league", r"eliteserien", r"swiss super league",
))
_TIER3_PATTERNS = tuple(re.compile(p, re.IGNORECASE) for p in (
    r"jupiler|pro league", r"scottish premiership", r"mls|major league soccer",
    r"brasileir|serie a \(brazil\)|brazilian serie a",
    r"liga mx|primera argentina|argentina primera",
    r"efa cup|fa cup|copa del rey|dfb pokal|coupe de france",
))


def league_tier(league) -> int:
    """Rank a competition into [1..4]. Mirrors TS `leagueTier` exactly."""
    l = (league or "")
    if not isinstance(l, str):
        l = str(l)
    if any(p.search(l) for p in _TIER1_PATTERNS):
        return 1
    if any(p.search(l) for p in _TIER2_PATTERNS):
        return 2
    if any(p.search(l) for p in _TIER3_PATTERNS):
        return 3
    return 4  # youth / women / cups / lower leagues — last


def is_high_variance_league(tier) -> bool:
    t = _num(tier)
    return t is not None and t >= HIGH_VARIANCE_TIER


def away_clean_sheet_rate(fx: dict) -> float | None:
    """O3: away clean-sheet rate from venue-keyed recent matches; needs >=4 away matches."""
    ms = (((fx or {}).get("stats") or {}).get("recentMatchDetails") or {}).get("away")
    if not ms or len(ms) < 4:
        return None
    away = [m for m in ms if m.get("venue") == "away"]
    if len(away) < 4:
        return None
    return sum(1 for m in away if m.get("ga") == 0) / len(away)


def handicap_risk_veto_reason(
    market_type: str, fav_prob, opp_conceded, opp_scored
) -> str | None:
    """O1: drop AH -1.5 vs low-block (<1.5 conceded/gm) or control-not-blowout profile."""
    if market_type not in ("ah_home_minus15", "ah_away_minus15"):
        return None
    reasons = []
    oc, os_, fp = _num(opp_conceded), _num(opp_scored), _num(fav_prob)
    if oc is not None and oc < 1.5:
        reasons.append(f"opponent concedes {oc:.2f}/gm (low-block profile)")
    if fp is not None and _ge(fp, 0.65) and os_ is not None and os_ < 1.0:
        reasons.append(f"control-not-blowout profile (fav {fp * 100:.0f}%, opponent scores {os_:.2f}/gm)")
    if not reasons:
        return None
    return "handicap risk — downgrade -1.5 to -1.25/-1.0: " + "; ".join(reasons)


def fold_confidence(base: float, factors: list[float]) -> float:
    """O5: multiply confidence by each deflator, clamp to [0, 1]."""
    c = base
    for f in factors:
        c *= f
    return max(0.0, min(1.0, c))


def variance_penalty(tier, short_rest: bool) -> float:
    """O3: heavy favourite in a tier>=3 league on short rest -> confidence x0.85."""
    return 0.85 if is_high_variance_league(tier) and short_rest else 1.0


def gate_owner_overrides(c: dict) -> dict:
    """O1-O3 as vetoes. Inputs ride in c['flags']:
    fav_prob, opp_conceded, opp_scored (O1); high_stakes(+reason), method_tag (O2);
    league_tier, fair_away, away_cs_rate or c['fixture'] (O3).
    """
    f, mt = _flags(c), str(c.get("market_type") or "")
    reasons = []
    r = handicap_risk_veto_reason(mt, f.get("fav_prob"), f.get("opp_conceded"), f.get("opp_scored"))
    if r:
        reasons.append(f"O1 {r}")
    if f.get("high_stakes") and mt in ("over25", "over225", "over275", "btts_yes") \
            and f.get("method_tag") != "GOALS-RICH":
        reasons.append(f"O2 high-stakes deflator ({f.get('high_stakes_reason') or 'derby'}): "
                       f"Over/BTTS pivot to DNB/AH+")
    fair_away = _num(f.get("fair_away"))
    if is_high_variance_league(f.get("league_tier")) and mt == "ah_away_minus05" \
            and fair_away is not None and _ge(fair_away, 0.5):
        cs = f.get("away_cs_rate")
        cs = _num(cs) if cs is not None else away_clean_sheet_rate(_event(c))
        if cs is None or cs <= 0.4 + _EPS:
            reasons.append("O3 travelling favourite -0.5 in high-variance league needs away "
                           "clean-sheet rate > 40% " + ("(insufficient sample)" if cs is None else f"(got {cs * 100:.0f}%)"))
    return _fail("; ".join(reasons)) if reasons else _ok()


# ── News gating ─────────────────────────────────────────────────────────────
_AVAIL_RE = re.compile(r"out|injured|ruled|doubt|suspended|returns|fitness", re.IGNORECASE)
_NEG_RE = re.compile(r"out|injured|ruled|doubt|suspended", re.IGNORECASE)
_POS_RE = re.compile(r"available|return|fit|starting|recover", re.IGNORECASE)
_H48 = 48 * 3600


def evaluate_news_intel(fx: dict) -> dict:
    """Classify news rows (fx['newsIntel']['home'|'away'], TS NewsRowV2 keys) into gating evidence.

    Fail-closed on an unparseable kickoff: freshness is unknowable, so availability rows are stale.
    """
    ni = (fx or {}).get("newsIntel") or {}
    h, a = list(ni.get("home") or []), list(ni.get("away") or [])
    rows = h + a
    ko = _parse_utc(_pick(fx or {}, "kickoff_utc", "kickoffUtc"))
    stale, conflicting, unverified = [], [], 0

    def is_avail(r):
        return r.get("category") in ("injury", "suspension", "availability") or bool(
            _AVAIL_RE.search(str(r.get("summary") or "")))

    def fresh48(r):
        t = _parse_utc(r.get("sourceDateUtc")) if r.get("sourceDateUtc") else None
        return t is not None and ko is not None and (ko - t).total_seconds() <= _H48

    for r in rows:
        if is_avail(r) and (not r.get("source") or not fresh48(r)):
            stale.append(f"Gate2-availability: {r.get('source') or 'unnamed'} {str(r.get('summary') or '')[:60]}")
        if r.get("category") in ("lineup", "tactics") and (not r.get("source") or not r.get("sourceDateUtc")):
            unverified += 1
        if r.get("verified") is False and is_avail(r):
            unverified += 1
    text = [f"{r.get('source') or ''} {r.get('summary') or ''}" for r in rows]
    neg = [t for t in text if _NEG_RE.search(t) and not _POS_RE.search(t)]
    pos = [t for t in text if _POS_RE.search(t) and not _NEG_RE.search(t)]
    if neg and pos:
        conflicting.append(f"availability: conflicting {len(neg)} negative vs {len(pos)} positive")
    by_player: dict[str, list] = {}
    for r in rows:
        if r.get("player"):
            by_player.setdefault(str(r["player"]).lower(), []).append(r)
    for player, rs in by_player.items():
        n_ = sum(1 for r in rs if r.get("polarity") == "negative")
        p_ = sum(1 for r in rs if r.get("polarity") == "positive")
        if n_ and p_:
            conflicting.append(f"v2-{player}: {n_} negative vs {p_} positive")
    concrete = [r for r in rows if len(str(r.get("summary") or "")) > 8]
    return {
        "home": len(h), "away": len(a), "conflicting": conflicting, "stale": stale,
        "unverified": unverified,
        "supportsRecommendation": len(concrete) >= 2 and not conflicting and not stale and unverified == 0,
    }


def apply_news_dqs(fx: dict, dqs: float) -> float:
    """DQS adjustment: +2/row coverage credit (cap 8), -4 per conflict, -4 per stale, -2 per unverified (cap 4)."""
    ev = evaluate_news_intel(fx)
    total = ev["home"] + ev["away"]
    if total == 0:
        return dqs
    credit = min(8, total * 2)
    penalty = len(ev["conflicting"]) * 4 + len(ev["stale"]) * 4 + min(4, ev["unverified"] * 2)
    return max(0, min(100, dqs + credit - penalty))


def news_tier_shift(fx: dict, tier: str) -> str:
    """Conflicting / stale / unverified news demotes confidence one step (A->B, B->C)."""
    ev = evaluate_news_intel(fx)
    if ev["conflicting"] or ev["stale"] or ev["unverified"] > 0:
        return {"A": "B", "B": "C"}.get(tier, tier)
    return tier


def gate_news(c: dict) -> dict:
    """NO BET on material conflicting news sources (BTB §6)."""
    ev = evaluate_news_intel(_event(c))
    if ev["conflicting"]:
        return _fail("NO BET (news): " + "; ".join(ev["conflicting"]))
    return _ok()


# ── Regime / GEM ────────────────────────────────────────────────────────────
def _goals(m: dict) -> float:
    """Total goals of an H2H row (sidecar `home_goals`/`away_goals` or camelCase)."""
    return (_num(_pick(m, "home_goals", "homeGoals")) or 0) + (_num(_pick(m, "away_goals", "awayGoals")) or 0)


def detect_regime(l_h: float, l_a: float, fx: dict, devigged, league_gpg: float) -> dict:
    """Match regime (oracleBetMarketEngine.ts:2571). `devigged` = (home, draw, away) or None.
    league_gpg is passed in (TS reads getLeagueParams) so this stays pure."""
    mu = l_h + l_a
    low, high, signals = [], [], []
    if mu < league_gpg - 0.5:
        low.append(f"μ {mu:.2f} < league {league_gpg}")
    if mu > league_gpg + 0.5:
        high.append(f"μ {mu:.2f} > league {league_gpg}")
    stats = (fx or {}).get("stats") or {}
    fts = (stats.get("overunder") or {}).get("home")
    if isinstance(fts, dict):
        vals = [float(v) for v in fts.values() if _num(v) is not None]
        if vals:
            scale = 100.0 if max(vals) > 1.5 else 1.0
            avg = sum(v / scale for v in vals) / len(vals)
            if avg < 0.4:
                low.append("low over hit-rates")
            if avg > 0.6:
                high.append("high over hit-rates")
    h2h = stats.get("h2h") or {}
    if (h2h.get("total") or 0) >= 3 and h2h.get("matches"):
        ms = h2h["matches"]
        share = sum(1 for m in ms if _goals(m) > 2.5) / len(ms)
        if share <= 0.34:
            low.append("H2H unders trend")
        if share >= 0.67:
            high.append("H2H overs trend")
    draw_heavy = devigged is not None and _ge(devigged[1], 0.32)
    if draw_heavy:
        signals.append(f"de-vigged draw {devigged[1] * 100:.0f}%")
    return {
        "lowScoring": len(low) >= 2, "highScoring": len(high) >= 2, "drawHeavy": draw_heavy,
        "homeDominant": l_h > l_a * 1.5, "awayDominant": l_a > l_h * 1.5,
        "balanced": abs(l_h - l_a) < 0.35, "volatile": False,
        "signals": signals + low + high,
    }


_OBVIOUS = {"dc_1x", "dc_x2", "dc_12", "dnb_home", "dnb_away"}
_GEM_LOW = {"ah_away_plus05", "ah_away_plus1", "btts_no"}
_GEM_HIGH = {"over15", "over25", "team_home_over05", "team_away_over05", "home_either_half",
             "away_either_half", "sh_over05", "home_or_over25", "away_or_over25", "dc12_and_over25"}


def is_gem(market_type: str, ev: float, dqs: float, regime: dict, news_supports: bool) -> bool:
    """GEM = non-obvious family, +EV, DQS >= 60, >= 2 evidence classes (regime + news),
    and direction-matched regime (oracleBetMarketEngine.ts:7016-7043)."""
    classes = (1 if (regime["lowScoring"] or regime["highScoring"]) else 0) + (1 if news_supports else 0)
    return (
        market_type not in _OBVIOUS and ev > 0 and dqs >= 60 and classes >= 2
        and ((regime["lowScoring"] and market_type in _GEM_LOW)
             or (regime["highScoring"] and market_type in _GEM_HIGH))
    )


# ── Slate sanity ────────────────────────────────────────────────────────────
_OVERISH = {
    "over05", "over10", "over15", "over175", "over20", "over25", "over275", "over30", "over325",
    "over35", "over40", "over45", "fh_over05", "fh_over15", "fh_over25", "sh_over05", "sh_over15",
    "sh_over25", "team_home_over05", "team_away_over05", "team_home_over15", "team_away_over15",
    "btts_yes",
}


def is_overish(market_type: str | None) -> bool:
    """True when a leg claims the Over side of the board. Public so the skew
    action in run.py counts the SAME legs the tripwire counted — a private copy
    here and another in run.py would drift on the first new market type."""
    return str(market_type or "") in _OVERISH


#: Corroboration floor the majority-direction legs must clear when the skew
#: tripwire fires (plan §5.3). Below it the row drops with reason
#: `skew_tighten`, never padded back.
SLATE_SKEW_TIGHTEN_C = 3


def tighten_skewed_board(rows: list[dict], sanity: dict) -> tuple[list[dict], list[dict]]:
    """Enforce the skew action on a tripped board: majority-direction rows need
    C >= `SLATE_SKEW_TIGHTEN_C`. Returns (kept, drops) where each drop carries
    reason `skew_tighten`. A non-tripped board (or one with no majority side)
    passes through untouched with no drops — the action is "flag", and flagging
    never removes a row by itself.

    Lives here (not in run.py) so the tripwire, the majority definition and
    the action share one module: three copies of "which side is over" would
    drift on the first new market type.
    """
    if not sanity.get("directionSkewTripped") or sanity.get("majoritySide") is None:
        return list(rows), []
    maj = sanity["majoritySide"]
    kept, drops = [], []
    for r in rows:
        side = "over" if is_overish(r.get("market_type")) else "rest"
        if side == maj and int(r.get("c") or 0) < SLATE_SKEW_TIGHTEN_C:
            drops.append({
                "fixture_id": r.get("fixture_id"), "label": r.get("label"),
                "reason": "skew_tighten",
                "detail": (f"slate skew {sanity['directionSkew'] * 100:.0f}% "
                           f"{maj}-sided with C={int(r.get('c') or 0)} < "
                           f"{SLATE_SKEW_TIGHTEN_C}"),
            })
        else:
            kept.append(r)
    return kept, drops


def slate_sanity(candidates: list[dict], capped_count: int) -> dict:
    """Cap-rate (capped / candidates > 25%) and direction skew (one-sided > 70%) tripwires.

    [Phase 5] Also reports `majoritySide` ("over" / "rest" / None on an empty
    board) and `action` ("flag" when the skew tripped, else "ok"), so the
    caller can tighten the majority side without re-deriving which side won.
    Additive keys only — every pre-Phase-5 reader keeps working.
    """
    n = len(candidates)
    cap_rate = capped_count / n if n else 0.0
    overs = sum(1 for c in candidates if is_overish(c.get("market_type")))
    skew = max(overs, n - overs) / n if n else 0.0
    skew_tripped = skew > SLATE_DIRECTION_SKEW_MAX + _EPS
    majority = None if n == 0 else ("over" if overs * 2 >= n else "rest")
    notes = []
    if cap_rate > SLATE_CAP_RATE_MAX + _EPS:
        notes.append(f"cap-rate {cap_rate * 100:.0f}% > 25% — model likely miscalibrated for this slate")
    if skew_tripped:
        notes.append(f"direction skew {skew * 100:.0f}% one-sided — verify stale baselines vs genuine cluster")
    return {
        "capRate": cap_rate, "capRateTripped": cap_rate > SLATE_CAP_RATE_MAX + _EPS,
        "directionSkew": skew, "directionSkewTripped": skew_tripped,
        # The corroboration floor the skew action applies, stamped rather than
        # left to the consumer. The Phase 7 renderer used to hardcode "C ≥ 3"
        # in its banner, so raising this constant would have left the page
        # asserting a threshold the engine no longer applies.
        "skewTightenC": SLATE_SKEW_TIGHTEN_C,
        "majoritySide": majority,
        "action": "flag" if skew_tripped else "ok",
        "notes": notes,
    }


# ── Aggregate ───────────────────────────────────────────────────────────────
def policy_gates(c: dict, now: datetime, allow_late: bool = False) -> dict:
    """Under ban + S5/hard buffer + G1-G7 + O1-O3 + news NO-BET, reasons joined."""
    r = policy_gate_reasons(c, now, allow_late)
    return _fail("; ".join(r)) if r else _ok()


def policy_gate_reasons(c: dict, now: datetime, allow_late: bool = False, track: str | None = None) -> list[str]:
    """Same gates as `policy_gates`, as a LIST of reason strings (empty = all pass).

    `track` ('banker'|'value') is passed explicitly to G1 so the Banker 10pp limit applies before
    selection has stamped c['track']; falls back to flags.track / c['track'].
    """
    results = [
        gate_under_ban(c), gate_kickoff(c, now, allow_late), gate_g1(c, track),
        *(g(c) for g in _POST_MORTEM[1:]), gate_owner_overrides(c), gate_news(c),
    ]
    return [r["reason"] for r in results if not r["ok"]]
