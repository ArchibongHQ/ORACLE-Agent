"""Protocol gates (VL-1..VL-10), data-quality score, null map, match plausibility.

Pure, no I/O, no env reads, no clock reads. Port of the TypeScript engine:

  packages/engine/src/marketsV3/protocolConstants.ts   (VL / ENV_BAND / H2H_LADDER / SHIP_FLOOR)
  packages/engine/src/marketsV3/protocolGates.ts       (evaluateProtocolGates)
  packages/engine/src/marketsV3/oracleBetMarketEngine.ts:2271 (computeDqs)
  packages/engine/src/marketsV3/nullMap.ts             (buildNullMapRow, hasGranularGoalsSource)
  packages/engine/src/marketsV3/matchPlausibility.ts   (screenMatchDetails and friends)

Input is the raw sidecar event dict ``ev`` (``ev['stats']`` holds form/goals/h2h/...,
``ev['xg']`` / ``ev['availability']`` / ``ev['odds']`` sit beside it; a copy of xg /
availability inside ``ev['stats']`` is also accepted, as the TS adapter merges them).
Returned dicts use the TS camelCase key names so they can be compared 1:1 with the
TS output.

NOT here (owned by gates_policy.py): G1-G7, Under ban, S5, news, regime, owner overrides.
"""

from __future__ import annotations

import math
import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from .xg_source import is_proxy_xg_side

# ── frozen constants (protocolConstants.ts defaults; env overrides deliberately dropped) ──

ENV_BAND = {"min": 1.2, "max": 4.5}
H2H_LADDER = {"r1DominantShare": 0.8, "r2VolatileShare": 0.5, "minMeetings": 4, "staleDays": 900}
VL = {
    "v1NoScoreConfCap": 0.6,
    "v2EarlySeasonPlayed": 6,
    "v2EarlySeasonDeflator": 0.75,
    "v2SkewCap": 2.6,
    "v4EliteCupAhFloor": 2.5,
    "v5StressLambda": 2.0,
    "v5StressMinP": 0.45,
    "v6Over15PerGame": 2.0,
    "v6Over05PerGame": 1.2,
    "v7BttsMinRate": 1.1,
    "v7H2hUndersMax": 0.6,
    "v10ComboMinLegProb": 0.75,
    "v8AgreementMaxPp": 12,
    "v8AuditFlagPp": 30,
}
SHIP_FLOOR = 0.55

# ── tiny local helpers (JS semantics the TS relies on) ──


def _num(v: Any) -> float | int | None:
    """Numeric-string tolerant finite number, else None (TS `num`). Integral -> int."""
    if isinstance(v, bool):
        return None
    if isinstance(v, str):
        t = v.strip()
        if t in ("", "—", "-"):
            return None
        try:
            v = float(t)
        except ValueError:
            return None
    if not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return int(v) if float(v).is_integer() else v


def _t(v: Any) -> bool:
    """JS truthiness: {} and [] are truthy; None/False/0/''/NaN are falsy."""
    if v is None or v is False or v == 0 or v == "":
        return False
    return not (isinstance(v, float) and math.isnan(v))


def _js_round(x: float) -> int:
    return math.floor(x + 0.5)


def _fixed(x: float, d: int) -> str:
    """JS Number.prototype.toFixed (round-half-up on the exact binary value)."""
    q = Decimal(1).scaleb(-d)
    return str(Decimal(x).quantize(q, rounding=ROUND_HALF_UP))


def _n(x: Any) -> str:
    """JS template-literal number formatting: 3.0 -> '3', None -> 'null'."""
    if x is None:
        return "null"
    if isinstance(x, float) and x.is_integer():
        return str(int(x))
    return str(x)


def _d(v: Any) -> dict:
    return v if isinstance(v, dict) else {}


def _stats(ev: dict) -> dict:
    return _d(ev.get("stats"))


def _block(ev: dict, name: str) -> Any:
    """Top-level enrichment block (xg, availability) with the stats-merged copy as fallback."""
    v = ev.get(name)
    return v if v is not None else _stats(ev).get(name)


# ═════════════════════════════════════════════════════════════════════════════
# DQS
# ═════════════════════════════════════════════════════════════════════════════


# [2026-10-03 R2] The proxy-xG test is the shared ``xg_source`` predicate, not a
# local copy. This copy was a latent bug waiting to happen: it matched ONLY
# "gismo-proxy" and did NOT case-fold, so a "Gismo-Proxy" src -- or any other
# "proxy*" tag -- skipped the DQS proxy penalty entirely. Same module, one
# definition. Return type is still bool.
def _is_proxy_xg_side(side: Any) -> bool:
    return is_proxy_xg_side(_d(side))


def compute_dqs(ev: dict) -> int:
    """Data-quality score 0-100 (computeDqs). News DQS adjustment is NOT included."""
    st = _stats(ev)
    odds = _d(ev.get("odds"))
    dqs = 0.0
    if _t(odds.get("1x2")):
        dqs += 15
    form = _d(st.get("form"))
    if _t(_d(form.get("home")).get("last5")) and _t(_d(form.get("away")).get("last5")):
        dqs += 15
    goals = _d(st.get("goals"))
    gh, ga = _d(goals.get("home")), _d(goals.get("away"))
    if _num(gh.get("avg_scored")) is not None and _num(ga.get("avg_scored")) is not None:
        dqs += 15
    if _num(gh.get("avg_conceded")) is not None and _num(ga.get("avg_conceded")) is not None:
        dqs += 15
    ou = _d(st.get("overunder"))
    if _t(ou.get("home")) and _t(ou.get("away")):
        dqs += 10
    xg = _d(_block(ev, "xg"))
    xh, xa = xg.get("home"), xg.get("away")
    # B4: the xG credit is for REAL xG only (a gismo-proxy row adds nothing new).
    if _t(xh) and _t(xa) and not _is_proxy_xg_side(xh) and not _is_proxy_xg_side(xa):
        dqs += 10
    if (_num(_d(st.get("h2h")).get("total")) or 0) > 0:
        dqs += 10
    av = _d(_block(ev, "availability"))
    if _t(av.get("home")) and _t(av.get("away")):
        dqs += 5
    cong = _d(st.get("congestion"))
    if (
        _num(_d(cong.get("home")).get("rest_days")) is not None
        and _num(_d(cong.get("away")).get("rest_days")) is not None
    ):
        dqs += 5
    sq = _d(st.get("squadAverages"))
    if _t(sq.get("home")) and _t(sq.get("away")):
        dqs += 5
    # Corners: the TS adapter only builds `corners` when BOTH recentCorners and
    # recentCornersAgainst exist, per side only when both sides' values are present.
    rc, rca = st.get("recentCorners"), st.get("recentCornersAgainst")

    def _corner_for(side: str) -> float | int | None:
        if not (_t(rc) and _t(rca)):
            return None
        rc_s, rca_s = _d(rc).get(side), _d(rca).get(side)
        return _num(rc_s) if rc_s is not None and rca_s is not None else None

    if _corner_for("home") is not None and _corner_for("away") is not None:
        dqs += 4
    disc = _d(st.get("disciplinary"))
    if (
        _num(_d(disc.get("home")).get("yellow_avg")) is not None
        and _num(_d(disc.get("away")).get("yellow_avg")) is not None
    ):
        dqs += 3
    if len(_d(odds).get("allMarkets") or []) >= 50:
        dqs += 5
    # F4 small-sample penalty: season-aggregate components (50 pts) scale by min(1, n/6).
    stand = _d(st.get("standings"))
    nh, na = _num(_d(stand.get("home")).get("played")), _num(_d(stand.get("away")).get("played"))
    if _t(nh) and _t(na):
        sample_n: float | int | None = min(nh, na)  # type: ignore[type-var]
    elif nh is not None and na is not None:
        sample_n = min(nh, na)
    else:
        sample_n = None
    if sample_n is not None and sample_n < 6:
        factor = max(0.25, sample_n / 6)
        dqs = dqs - 50 + 50 * factor
    return int(min(100, max(0, _js_round(dqs))))


# ═════════════════════════════════════════════════════════════════════════════
# Protocol gates (step-0, H2H ladder, VL-1..VL-10)
# ═════════════════════════════════════════════════════════════════════════════

# Owner-sanctioned rivalry list (ownerOverrides.ts RIVALRY_PAIRS), needed by VL-3 / VL-7.
_RIVALRY_PAIRS = [
    ("braga", "guimaraes"), ("everton", "liverpool"), ("arsenal", "tottenham"),
    ("milan", "inter"), ("roma", "lazio"), ("sevilla", "betis"),
    ("flamengo", "fluminense"), ("boca", "river"), ("galatasaray", "fenerbahce"),
    ("celtic", "rangers"), ("partizan", "zvezda"), ("besiktas", "fenerbahce"),
    ("besiktas", "galatasaray"), ("schalke", "dortmund"), ("sporting", "benfica"),
    ("porto", "benfica"),
]  # fmt: skip


def _norm(t: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(t or "").lower())


def detect_high_stakes(home: str, away: str, standings: dict | None = None) -> dict:
    """O2 derby / high-stakes detection (ownerOverrides.detectHighStakes)."""
    h, a = _norm(home), _norm(away)
    for x, y in _RIVALRY_PAIRS:
        if (x in h and y in a) or (y in h and x in a):
            return {"highStakes": True, "reason": "rivalry pair"}
    sh, sa = _d(_d(standings).get("home")), _d(_d(standings).get("away"))
    if (
        sh.get("pos") is not None
        and sa.get("pos") is not None
        and sh["pos"] <= 4
        and sa["pos"] <= 4
        and sh.get("points") is not None
        and sa.get("points") is not None
        and (sh.get("played") or 0) >= 5
        and (sa.get("played") or 0) >= 5
    ):
        if abs(sh["points"] / sh["played"] - sa["points"] / sa["played"]) <= 0.5:
            return {"highStakes": True, "reason": "top-4 clash, PPG gap <= 0.5"}
    return {"highStakes": False, "reason": None}


_ELITE_CUP_RE = re.compile(
    r"\b(champions league|europa league|europa conference|libertadores|sudamericana"
    r"|copa do brasil|fa cup|copa del rey|dfb pokal|coppa italia|knvb beker|turkish cup"
    r"|taca|cup)\b",
    re.I | re.A,
)


def is_elite_cup_league(league: str | None) -> bool:
    """VL-4: elite club-cup league label (CUP only, never domestic leagues)."""
    return bool(league) and _ELITE_CUP_RE.search(league) is not None


def _pick(m: dict, snake: str, camel: str) -> Any:
    return m[snake] if snake in m else m.get(camel)


def _derive_h2h(ev: dict) -> dict:
    home, away = ev.get("home"), ev.get("away")
    ms = _d(_stats(ev).get("h2h")).get("matches") or []
    out = {"total": len(ms), "homeWins": 0, "awayWins": 0, "draws": 0, "noScore": 0}
    for m in ms:
        m = _d(m)
        hg = _num(_pick(m, "home_goals", "homeGoals")) or 0
        ag = _num(_pick(m, "away_goals", "awayGoals")) or 0
        if hg == 0 and ag == 0:
            out["noScore"] += 1
        winner = m.get("winner")
        if not _t(winner) and hg != ag:
            winner = _pick(m, "home_team", "homeTeam") if hg > ag else _pick(m, "away_team", "awayTeam")
        if not _t(winner) or winner == "draw":
            out["draws"] += 1
        elif winner == home:
            out["homeWins"] += 1
        elif winner == away:
            out["awayWins"] += 1
        elif hg > ag:  # winner named neither side verbatim: fall back to goals
            out["homeWins"] += 1
        elif ag > hg:
            out["awayWins"] += 1
        else:
            out["draws"] += 1
    return out


def _h2h_rung(h2h: dict) -> tuple[str, str]:
    total = h2h["total"]
    if total < H2H_LADDER["minMeetings"]:
        return "R0_UNKNOWN", f"h2h meetings {total} < {H2H_LADDER['minMeetings']}"
    if h2h["homeWins"] + h2h["awayWins"] == 0:
        return "R1_DOMINANT", "all meetings drawn"
    top = max(h2h["homeWins"], h2h["awayWins"])
    share = top / total
    if share >= H2H_LADDER["r1DominantShare"]:
        side = "home" if h2h["homeWins"] > h2h["awayWins"] else "away"
        pct = _fixed(H2H_LADDER["r1DominantShare"] * 100, 0)
        return "R1_DOMINANT", f"{side} won {top}/{total} (>= {pct}%)"
    return "R2_VOLATILE", f"no dominance (top share {_fixed(share * 100, 0)}% over {total})"


def _env_total(ev: dict) -> float | None:
    g = _d(_stats(ev).get("goals"))
    gh, ga = _d(g.get("home")), _d(g.get("away"))
    hs, hc = _num(gh.get("avg_scored")), _num(gh.get("avg_conceded"))
    as_, ac = _num(ga.get("avg_scored")), _num(ga.get("avg_conceded"))
    if hs is None or as_ is None:
        return None
    view1 = hs + (ac if ac is not None else hs)
    view2 = as_ + (hc if hc is not None else as_)
    return float(Decimal((view1 + view2) / 2).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def evaluate_protocol_gates(ev: dict) -> dict:
    """Step-0 + H2H ladder + VL-1..VL-10 for one fixture (evaluateProtocolGates).

    BAN gates remove candidate families (``bttsBanned`` VL-7, ``combosBanned`` VL-1);
    ``confCap`` / ``earlySeasonDeflator`` / ``skewCap`` are the CAP/DEFLATE outputs.
    Per-candidate parts of VL-5 / VL-8 / VL-10 are enforced elsewhere (as in TS).
    """
    verdicts: list[dict] = []
    env = _env_total(ev)
    env_in_band = env is not None and ENV_BAND["min"] <= env <= ENV_BAND["max"]
    h2h = _derive_h2h(ev)
    lo, hi = _n(ENV_BAND["min"]), _n(ENV_BAND["max"])

    # step-0
    step0_excluded, step0_reason = False, None
    if env is None:
        step0_excluded, step0_reason = True, "step-0: goals environment unknown (no scoring rates)"
    elif not env_in_band:
        step0_excluded, step0_reason = True, f"step-0: env total {_n(env)} outside band [{lo},{hi}]"
    verdicts.append({
        "gate": "step0-env-band", "pass": not step0_excluded, "action": "NOTE",
        "detail": step0_reason or f"env total {_n(env)} in [{lo},{hi}]",
    })  # fmt: skip

    rung, rung_detail = _h2h_rung(h2h)
    verdicts.append({"gate": "h2h-ladder", "pass": True, "detail": f"{rung}: {rung_detail}", "action": "NOTE"})

    # VL-1: no-score H2H lock
    v1_locked = h2h["noScore"] > 0
    if v1_locked:
        verdicts.append({
            "gate": "VL-1-no-score-h2h-lock", "pass": False, "action": "BAN",
            "detail": f"{h2h['noScore']} scoreless H2H meeting(s) — combos banned, conf capped {_n(VL['v1NoScoreConfCap'])}",
        })  # fmt: skip

    # VL-2: early-season deflator + skew cap
    stand = _d(_stats(ev).get("standings"))
    ph = _num(_d(stand.get("home")).get("played"))
    pa = _num(_d(stand.get("away")).get("played"))
    played = min(99 if ph is None else ph, 99 if pa is None else pa)
    early = played < VL["v2EarlySeasonPlayed"]
    deflator = VL["v2EarlySeasonDeflator"] if early else 1
    skew_cap = VL["v2SkewCap"] if early else math.inf
    capped = min(env, skew_cap) if env is not None else None
    if early:
        verdicts.append({
            "gate": "VL-2-early-season", "pass": False, "action": "DEFLATE",
            "detail": f"played {_n(played)} < {VL['v2EarlySeasonPlayed']}: env x{_n(VL['v2EarlySeasonDeflator'])}, "
                      f"skew capped {_n(capped)} (raw {_n(env) if env is not None else '?'})",
        })  # fmt: skip

    # VL-3: derby realignment. Mirrors the TS adapter, which projects standings down to
    # {played, points} (drops `pos`), so the top-4 clash branch is inert there too.
    proj = {s: {k: _d(stand.get(s)).get(k) for k in ("played", "points")} for s in ("home", "away")}
    proj = {s: {k: _num(v) for k, v in d.items()} for s, d in proj.items()}
    hs_ = detect_high_stakes(ev.get("home"), ev.get("away"), proj)
    verdicts.append({
        "gate": "VL-3-derby", "pass": True, "action": "NOTE",
        "detail": f"derby/high-stakes ({hs_['reason']}) — O2 deflator applies" if hs_["highStakes"] else "not a derby",
    })  # fmt: skip

    # VL-4: elite-cup AH floor (eligibility note; enforced at selection)
    elite = is_elite_cup_league(ev.get("league"))
    verdicts.append({
        "gate": "VL-4-elite-cup-ah-floor", "pass": (not elite) or env is None or env >= 0, "action": "NOTE",
        "detail": f"elite cup — AH picks must clear {_n(VL['v4EliteCupAhFloor'])} (enforced at selection)"
                  if elite else "not an elite cup — floor not applied",
    })  # fmt: skip

    # VL-6: team-total gates
    g = _d(_stats(ev).get("goals"))
    home_sc = _num(_d(g.get("home")).get("avg_scored"))
    away_sc = _num(_d(g.get("away")).get("avg_scored"))
    if home_sc is None or away_sc is None:
        v6_ok = True  # unknown rates pass (completeness handled by step-0/DQS)
        v6_detail = "scoring rates unknown — inert"
    else:
        v6_ok = (
            home_sc >= VL["v6Over15PerGame"]
            or away_sc >= VL["v6Over15PerGame"]
            or (home_sc >= VL["v6Over05PerGame"] and away_sc >= VL["v6Over05PerGame"])
        )
        v6_detail = (
            f"H {_fixed(home_sc, 2)}/gm · A {_fixed(away_sc, 2)}/gm vs "
            f"O1.5 {_n(VL['v6Over15PerGame'])}/O0.5 {_n(VL['v6Over05PerGame'])}"
        )
    verdicts.append({"gate": "VL-6-team-totals", "pass": v6_ok, "detail": v6_detail, "action": "NOTE" if v6_ok else "BAN"})

    # VL-7: BTTS gate
    both_rate = min(home_sc, away_sc) if home_sc is not None and away_sc is not None else None
    h2h_unders = h2h["draws"] / h2h["total"] if h2h["total"] > 0 else None  # drawish-share proxy
    derby = hs_["highStakes"]
    btts_banned, v7_detail = False, "scoring rates unknown — inert"
    if both_rate is not None and h2h_unders is not None:
        btts_banned = both_rate < VL["v7BttsMinRate"] or derby or h2h_unders >= VL["v7H2hUndersMax"]
        v7_detail = (
            f"min rate {_fixed(both_rate, 2)}/gm (need {_n(VL['v7BttsMinRate'])}), derby={str(derby).lower()}, "
            f"h2h-drawish {_fixed(h2h_unders * 100, 0)}% (max {_fixed(VL['v7H2hUndersMax'] * 100, 0)}%)"
        )
    elif both_rate is not None:
        btts_banned = both_rate < VL["v7BttsMinRate"] or derby
        v7_detail = (
            f"min rate {_fixed(both_rate, 2)}/gm (need {_n(VL['v7BttsMinRate'])}), "
            f"derby={str(derby).lower()}, h2h unders unknown"
        )
    verdicts.append({"gate": "VL-7-btts", "pass": not btts_banned, "detail": v7_detail, "action": "BAN" if btts_banned else "NOTE"})

    # VL-10: combo discipline (fixture-level ban is VL-1's; per-leg floor enforced per candidate)
    combos_banned = v1_locked
    if not v1_locked:
        verdicts.append({
            "gate": "VL-10-combo-discipline", "pass": True, "action": "NOTE",
            "detail": f"combo legs must each carry >= {_n(VL['v10ComboMinLegProb'])} model prob (enforced per candidate)",
        })  # fmt: skip

    # §12.3 trace line
    bits = [
        f"env={_fixed(env, 2) if env is not None else '?'}",
        f"band={'in' if env_in_band else 'OUT'}",
        f"h2h={rung}",
    ]
    if early:
        bits.append(f"VL-2=x{_n(VL['v2EarlySeasonDeflator'])},skew<={_n(VL['v2SkewCap'])}")
    if btts_banned:
        bits.append("VL-7=BTTS-banned")
    if v1_locked:
        bits.append(f"VL-1=locked,conf<={_n(VL['v1NoScoreConfCap'])}")
    if hs_["highStakes"]:
        bits.append("O2=derby")
    if env is not None and env < VL["v5StressLambda"]:
        bits.append("VL-9=internal-LOW-CEILING(under-qualified)")
    bits.append(f"ship>={_n(SHIP_FLOOR)}")

    return {
        "step0Excluded": step0_excluded,
        "step0Reason": step0_reason,
        "envTotal": env,
        "envInBand": env_in_band,
        "eliteCup": elite,
        "h2hRung": rung,
        "bttsBanned": btts_banned,
        "combosBanned": combos_banned,
        "comboBanReason": "VL-1 no-score H2H lock" if v1_locked else None,
        "confCap": VL["v1NoScoreConfCap"] if v1_locked else 1,
        "earlySeasonDeflator": deflator,
        "skewCap": skew_cap,
        "traceLine": "PROTOCOL " + " · ".join(bits),
        "verdicts": verdicts,
        "failureTags": [],
    }


# ═════════════════════════════════════════════════════════════════════════════
# Null map (which granular sidecar fields are absent)
# ═════════════════════════════════════════════════════════════════════════════

NULL_MAP_FIELDS = [
    "xg", "goals", "overunder", "scoringConceding", "recentMatchDetails", "recentGoals",
    "h2h", "standings", "form", "availability", "lineup", "possessionValue",
    "recentCorners", "disciplinary",
]  # fmt: skip
# sidecar block name -> the adapter's typed name for it (so a projected fx.stats also resolves)
_TYPED_ALIASES = {
    "recentMatchDetails": ["recentMatches"],
    "recentCorners": ["corners"],
    "disciplinary": ["cards"],
}
_GOALS_SOURCE_FIELDS = ["goals", "recentGoals", "recentMatchDetails", "xg"]


def _present(v: Any) -> bool:
    """Non-empty: an object counts only if it holds at least one non-empty own value."""
    if v is None or isinstance(v, bool):
        return False
    if isinstance(v, (list, tuple)):
        return len(v) > 0
    if isinstance(v, str):
        return v.strip() != ""
    if isinstance(v, (int, float)):
        return math.isfinite(v)
    if isinstance(v, dict):
        return any(_present(x) for x in v.values())
    return False


def _stat_blocks(blob: Any) -> list[dict]:
    """The blob itself plus its nested ``stats`` sub-dict (sidecar event / rawScraped shape)."""
    if not isinstance(blob, dict):
        return []
    inner = blob.get("stats")
    return [blob, inner] if isinstance(inner, dict) else [blob]


def _field_present(field: str, blocks: list[dict]) -> bool:
    return any(_present(b.get(f)) for f in [field, *_TYPED_ALIASES.get(field, [])] for b in blocks)


def has_granular_goals_source(ev: dict) -> bool:
    """Any of goals / recentGoals / recentMatchDetails / xg present (Step 2.2 coverage gate)."""
    blocks = _stat_blocks(ev)
    return any(_field_present(f, blocks) for f in _GOALS_SOURCE_FIELDS)


def null_map(ev: dict, key: str | None = None) -> dict:
    """One fixture's null-map row (buildNullMapRow): which of the 14 audited blocks are missing."""
    blocks = _stat_blocks(ev)
    missing = [f for f in NULL_MAP_FIELDS if not _field_present(f, blocks)]
    present = len(NULL_MAP_FIELDS) - len(missing)
    home, away = ev.get("home"), ev.get("away")
    return {
        "key": key or ev.get("eventId") or f"{home}|{away}",
        "fixture": f"{home} v {away}",
        "league": ev.get("league") or "",
        "missing": missing,
        "presentCount": present,
        "fieldCount": len(NULL_MAP_FIELDS),
        "coverageShare": present / len(NULL_MAP_FIELDS),
        "noGoalsSource": not has_granular_goals_source(ev),
    }


# ═════════════════════════════════════════════════════════════════════════════
# Match plausibility (E1 ingestion screen over recentMatchDetails + X15)
# ═════════════════════════════════════════════════════════════════════════════

MD_HARD_MAX_DEFAULT = 12
MD_SOFT_MAX_DEFAULT = 8
MD_SOFT_MAX_SENIOR_MEN_TOTAL = 9  # X15 bound is STRICTLY greater than this (10+ goals)
V3_FIRST_HALF_SHARE_DEFAULT = 0.44
MD_CORRUPTION_RULES = ["MD-SHAPE", "MD-HT-ORDER", "MD-TOTAL-HARD"]
_RULE_ORDER = ["MD-SHAPE", "MD-HT-ORDER", "MD-TOTAL-HARD", "MD-TOTAL-SOFT", "MD-NULL"]

# Frozen default config: screen ON, soft band report-only. Callers pass their own dict.
MD_SCREEN_DEFAULT = {
    "mode": "on",
    "hardMaxTotal": MD_HARD_MAX_DEFAULT,
    "softMaxTotal": MD_SOFT_MAX_DEFAULT,
    "softEnforce": False,
}

# engine PIVOT_GOALS_ONLY_RE: youth / reserve / women labels
_YOUTH_WOMEN_RE = re.compile(
    r"\b(u\d{1,2}|u-\d{1,2}|youth|junior|juniors|reserves?|reservas?|reservisten?\b"
    r"|b[\s-]?team|women|womens|wom[ae]n|ladies|femenino|feminino|da[mv]s|sa[mv]\b)",
    re.I | re.A,
)


def md_league_archetype(league: str | None) -> str:
    """'SENIOR_MEN' | 'YOUTH_WOMEN' | 'UNKNOWN' (blank league is never guessed)."""
    lg = (league or "").strip()
    if lg == "":
        return "UNKNOWN"
    return "YOUTH_WOMEN" if _YOUTH_WOMEN_RE.search(lg) else "SENIOR_MEN"


def is_feed_corruption_excluded(row: dict, league: str | None, cfg: dict) -> dict | None:
    """X15: exclusion reason for a soft-band box with total > 9 in a senior men's league, else None."""
    if cfg["mode"] != "on" or row.get("rule") != "MD-TOTAL-SOFT":
        return None
    if row.get("gf") is None or row.get("ga") is None:
        return None
    total = row["gf"] + row["ga"]
    if not total > MD_SOFT_MAX_SENIOR_MEN_TOTAL:
        return None
    archetype = md_league_archetype(league)
    if archetype != "SENIOR_MEN":
        return None
    return {
        "rule": "MD-TOTAL-SOFT",
        "archetype": archetype,
        "total": total,
        "reason": (
            f'total {total} > {MD_SOFT_MAX_SENIOR_MEN_TOTAL} in senior men\'s league "{(league or "").strip()}" — '
            "soft band promoted to exclusion (X15): LAMBDA_MAX is 4.5 PER SIDE, so a box of "
            "this size cannot be a real result the engine can price from"
        ),
    }


def _absent(v: Any) -> bool:
    return v is None or (isinstance(v, str) and v.strip() == "")


def _invalid_int(v: Any) -> bool:
    """Present but not a non-negative integer. Absent is deliberately NOT a violation."""
    if _absent(v):
        return False
    n = _num(v)
    return n is None or n < 0 or not float(n).is_integer()


def _s(v: Any) -> str:
    return "null" if v is None else str(v)


def screen_match_details_side(
    boxes: list | None, side: str, cfg: dict, league: str | None = None
) -> dict:
    """Screen one side's recentMatchDetails boxes. Returns {kept, rules, ledger, scraped}."""
    lst = boxes if isinstance(boxes, list) else []
    out: dict = {"kept": [], "rules": [], "ledger": [], "scraped": len(lst)}
    if cfg["mode"] == "off":  # byte-identical verbatim pass-through
        for m in lst:
            m = _d(m)
            box = {
                "venue": "away" if m.get("venue") == "away" else "home",
                "gf": _num(m.get("gf")) or 0,
                "ga": _num(m.get("ga")) or 0,
                "htGf": _num(m["htGf"]) if m.get("htGf") is not None else None,
                "htGa": _num(m["htGa"]) if m.get("htGa") is not None else None,
            }
            if _t(m.get("date")):
                box["date"] = str(m["date"])
            out["kept"].append(box)
        return out

    for i, m in enumerate(lst):
        m = _d(m)
        gf, ga = _num(m.get("gf")), _num(m.get("ga"))
        ht_gf = _num(m["htGf"]) if m.get("htGf") is not None else None
        ht_ga = _num(m["htGa"]) if m.get("htGa") is not None else None
        date = str(m["date"]) if _t(m.get("date")) else None

        rule, detail = None, ""
        if any(_invalid_int(m.get(k)) for k in ("gf", "ga", "htGf", "htGa")):
            rule = "MD-SHAPE"
            detail = f"gf={_s(m.get('gf'))} ga={_s(m.get('ga'))} (present but not a non-negative integer pair)"
        elif (
            (ht_gf is not None and ht_gf > (gf or 0))
            or (ht_ga is not None and ht_ga > (ga or 0))
            or (ht_gf is not None and ht_ga is not None and (gf or 0) + (ga or 0) < ht_gf + ht_ga)
        ):
            rule = "MD-HT-ORDER"
            detail = f"FT {_s(gf)}-{_s(ga)} vs HT {_s(ht_gf)}-{_s(ht_ga)} (half cannot exceed full time)"
        else:
            total = (gf or 0) + (ga or 0)
            if total >= cfg["hardMaxTotal"]:
                rule, detail = "MD-TOTAL-HARD", f"total {total} (>= hard max {cfg['hardMaxTotal']})"
            elif total >= cfg["softMaxTotal"]:
                rule, detail = "MD-TOTAL-SOFT", f"total {total} (>= soft max {cfg['softMaxTotal']})"
            elif _absent(m.get("gf")) or _absent(m.get("ga")):
                rule = "MD-NULL"
                detail = f"gf={_s(m.get('gf'))} ga={_s(m.get('ga'))} (cell absent — opposing goals default to 0)"

        is_soft = rule == "MD-TOTAL-SOFT"
        report_only = rule == "MD-NULL"  # purely informational
        x15 = None
        if rule is not None and not report_only:
            x15 = is_feed_corruption_excluded({"gf": gf, "ga": ga, "rule": rule}, league, cfg)
        excludes = rule is not None and not report_only and (x15 is not None or not is_soft or cfg["softEnforce"])
        enforced = cfg["mode"] == "on" and excludes

        if rule is not None:
            if rule not in out["rules"]:
                out["rules"].append(rule)
            entry = {
                "side": side, "index": i, "gf": gf, "ga": ga, "htGf": ht_gf, "htGa": ht_ga,
                "date": date, "rule": rule,
                "detail": f"{date or 'no-date'} {detail}" + (f"; EXCLUDED — {x15['reason']}" if x15 else ""),
                "excluded": enforced,
            }  # fmt: skip
            if x15:
                entry["excludedBy"] = "X15-SENIOR-MEN-SOFT"
            out["ledger"].append(entry)

        if enforced:
            continue  # dropped — never enters `kept`
        box = {
            "venue": "away" if m.get("venue") == "away" else "home",
            "gf": gf or 0, "ga": ga or 0, "htGf": ht_gf, "htGa": ht_ga,
        }  # fmt: skip
        if date:
            box["date"] = date
        out["kept"].append(box)

    out["rules"].sort(key=_RULE_ORDER.index)
    return out


def backfill_half_splits(boxes: list[dict], share_override: float | None = None) -> dict:
    """R4: infer absent HT splits from the side's own observed share (clamped [0.35, 0.62])."""
    ht = ft = 0
    for b in boxes:
        if b["htGf"] is None or b["htGa"] is None:
            continue
        ht += b["htGf"] + b["htGa"]
        ft += b["gf"] + b["ga"]
    observed = ht / ft if ft > 0 else None
    if share_override is not None and math.isfinite(share_override):
        share = share_override
    else:
        share = observed if observed is not None else V3_FIRST_HALF_SHARE_DEFAULT
    clamped = max(0.35, min(0.62, share))
    inferred, out = 0, []
    for b in boxes:
        need_gf, need_ga = b["htGf"] is None, b["htGa"] is None
        if not need_gf and not need_ga:
            out.append(b)
            continue
        inferred += 1
        nb = dict(b)
        if need_gf:
            nb["htGf"] = min(_js_round(b["gf"] * clamped), b["gf"])
            nb["htGfInferred"] = True
        if need_ga:
            nb["htGa"] = min(_js_round(b["ga"] * clamped), b["ga"])
            nb["htGaInferred"] = True
        nb["htInferred"] = True
        out.append(nb)
    return {"boxes": out, "inferred": inferred, "share": clamped}


def screen_match_details(details: dict | None, cfg: dict | None = None) -> dict:
    """Screen both sides then R4-backfill. ``details`` = {home: [...], away: [...], league}.

    Returns {home, away, summary}. Pass ``league`` for the X15 senior-men's exclusion;
    without it the soft band stays flag-only (never guessed)."""
    cfg = cfg or MD_SCREEN_DEFAULT
    details = _d(details)
    league = details.get("league")
    h = screen_match_details_side(details.get("home"), "home", cfg, league)
    a = screen_match_details_side(details.get("away"), "away", cfg, league)
    bfh, bfa = backfill_half_splits(h["kept"]), backfill_half_splits(a["kept"])
    ledger = h["ledger"] + a["ledger"]
    rules = sorted({*h["rules"], *a["rules"]}, key=_RULE_ORDER.index)
    excluded = sum(1 for r in ledger if r["excluded"])
    return {
        "home": bfh["boxes"],
        "away": bfa["boxes"],
        "summary": {
            "mode": cfg["mode"],
            "hardMaxTotal": cfg["hardMaxTotal"],
            "softMaxTotal": cfg["softMaxTotal"],
            "softEnforced": cfg["softEnforce"],
            "homeScraped": h["scraped"],
            "homeKept": len(bfh["boxes"]),
            "awayScraped": a["scraped"],
            "awayKept": len(bfa["boxes"]),
            "excluded": excluded,
            "flaggedOnly": len(ledger) - excluded,
            "rules": rules,
            "reportedOnly": sorted({r["rule"] for r in ledger if not r["excluded"]}, key=_RULE_ORDER.index),
            "ledger": ledger,
            "allLost": (h["scraped"] > 0 and not bfh["boxes"]) or (a["scraped"] > 0 and not bfa["boxes"]),
            "htInferred": bfh["inferred"] + bfa["inferred"],
            "archetype": md_league_archetype(league),
            "softExcluded": sum(1 for r in ledger if r.get("excludedBy") == "X15-SENIOR-MEN-SOFT"),
            "softOverSeniorBoundKept": sum(
                1
                for r in ledger
                if r["rule"] == "MD-TOTAL-SOFT" and not r["excluded"]
                and r["gf"] is not None and r["ga"] is not None
                and r["gf"] + r["ga"] > MD_SOFT_MAX_SENIOR_MEN_TOTAL
            ),
        },
    }  # fmt: skip


def detect_feed_corruption_clusters(fixtures: list[dict], min_fixtures: int = 3) -> list[dict]:
    """R5: dates (or league+dates) where >= min_fixtures DISTINCT fixtures carry an
    impossibility-class box. ``fixtures`` = [{key, league, ledger}]. Soft/NULL rows never cluster."""
    groups: dict[tuple, dict] = {}

    def bump(scope: str, league: str | None, date: str, key: str, shape: str) -> None:
        g = groups.setdefault((scope, league or "", date), {
            "scope": scope, "league": league, "date": date, "keys": set(), "shapes": {},
        })  # fmt: skip
        g["keys"].add(key)
        g["shapes"][shape] = g["shapes"].get(shape, 0) + 1

    for f in fixtures:
        for row in f["ledger"]:
            if row["gf"] is None or row["ga"] is None or row["date"] is None:
                continue
            if row["rule"] not in MD_CORRUPTION_RULES:
                continue
            shape = f"{row['gf']}-{row['ga']}"
            bump("date", None, row["date"], f["key"], shape)
            bump("league-date", f["league"], row["date"], f["key"], shape)

    out = []
    for g in groups.values():
        if len(g["keys"]) < min_fixtures:
            continue
        modal, modal_count = "", -1
        for shape, count in g["shapes"].items():  # first-seen wins ties (JS Map order)
            if count > modal_count:
                modal, modal_count = shape, count
        mg, ma = modal.split("-")[:2]
        out.append({
            "scope": g["scope"], "league": g["league"], "date": g["date"],
            "fixtures": len(g["keys"]), "modalShape": modal,
            "modalTotal": (_num(mg) or 0) + (_num(ma) or 0),
            "samples": sorted(g["keys"])[:5],
        })  # fmt: skip
    out.sort(
        key=lambda c: (
            -c["fixtures"],
            -c["modalTotal"],
            0 if c["scope"] == "league-date" else 1,
            c["league"] or "",
            c["date"],
        )
    )
    return out


def format_md_ledger_row(r: dict) -> str:
    """Human-readable ledger line (verbatim numbers)."""
    score = f"{r['gf']}-{r['ga']}" if r["gf"] is not None and r["ga"] is not None else f"gf={_s(r['gf'])} ga={_s(r['ga'])}"
    ht = f" HT {_s(r['htGf'])}-{_s(r['htGa'])}" if r["htGf"] is not None or r["htGa"] is not None else ""
    if r.get("excludedBy") == "X15-SENIOR-MEN-SOFT":
        verdict = "EXCLUDED (X15)"
    else:
        verdict = "EXCLUDED" if r["excluded"] else "flagged"
    return f"{r['side']}[{r['index']}] {score}{ht} {r['date'] or 'no-date'} — {r['rule']} ({verdict}: {r['detail']})"
