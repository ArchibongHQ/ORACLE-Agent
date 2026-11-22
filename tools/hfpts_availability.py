"""Availability adjustment (stats-v1 Phase 2): injuries and suspensions as a small, capped factor on expected goals.

Pure function, no I/O. `availability_factors(event, cap)` -> per-lambda multipliers for the home and away expected
goals of one fixture, plus a reason dict. tools/hfpts_stats_story.analyse_fixture multiplies lh / la by them right
after hfpts_cs_model.stats_lambdas (contract switch `slips.stats.availability_adjust`, cap `availability_cap`).

Inputs (sidecar event, tools/scrape_fixtures.py; parsing follows tools/hfpts_model_v7.py `miss()`):
- `stats.availability.<side>` (gismo, built for THIS fixture by `_parse_squad_availability`): `missing_usual_starters`
  (usual-XI starters on the league injury/suspension list, or absent from the confirmed XI AND on that list) and
  `missing_top_scorer`. The event-level `availability.<side>` is read only when it carries those same gismo keys:
  its bare `idx` / `keyPlayerPresent` come from the Kaggle Transfermarkt table (a team's last recorded matchday, not
  today's) and are never used here.
- `liveInjuries.<side>.players` (API-Football / Google AI Mode): only to see whether `stats.topGoals.<side>`'s top
  scorer is listed definitely out (type out / suspended / Missing Fixture). Doubtful, questionable or unspecified
  entries are ignored.
Missing or unknown data is neutral (1.0); nothing is guessed. A side with data moves only its own contributions.

Formula (side s, opponent o):
  own_attack(s) = (1 - KEY_ATTACKER if s's top scorer is out) x (1 - STARTER_ATT) ** excess(s)
  leak(s)       = (1 + STARTER_DEF) ** excess(s)              (s's absences weaken its defence -> o scores more)
  excess(s)     = max(0, missing_usual_starters - [1 if the top scorer is out] - BASELINE_STARTERS)
  factor(lambda_s) = clamp(own_attack(s) x leak(o), cap), cap inside LAMBDA_CLAMP (0.90-1.10)
The sidecar has no player positions, so an absent usual starter other than the top scorer is split between attack
and defence; the top scorer is the only player known to be an attacker (stats.topGoals).

Sizing (research 2026-11-22; the sources fix direction and order of magnitude, the constants are a deliberately
conservative judgement inside the dismissal upper bound and the +/-10% engine clamp):
- Hagglund et al. 2013, "Injuries affect team performance negatively in professional football: an 11-year follow-up
  of the UEFA Champions League injury study", BJSM 47(12):738-742 (https://pubmed.ncbi.nlm.nih.gov/23645832/): lower
  injury burden / higher match availability (mean 86%) goes with more points per league match and a better final
  rank. 86% availability is ~1.5 of the XI out on a normal day, which the venue rates already contain, so the first
  absent usual starter is the baseline (BASELINE_STARTERS = 1) and only absences beyond it move lambda.
- BMJ Open Sport Exerc Med 6(1):e000675 (https://bmjopensem.bmj.com/content/6/1/e000675): Premier
  League days lost to injury vs actual-minus-expected league position r = -0.46.
- Perez 2021, "Will we lose if we lose you? Players' absence, teams' performance and the overlapping of
  competitions", J Sports Econ 22(6):722-734 (https://econpapers.repec.org/RePEc:sae:jospec:v:22:y:2021:i:6:p:722-734):
  Africa Cup of Nations call-ups (absences unrelated to form) lower European clubs' results.
- Arntzen & Hvattum 2021, "Predicting match outcomes in association football using team ratings and player
  ratings", Statistical Modelling 21(5):449-470 (https://statmod.org/smij/Vol21/Iss5/Arntzen/Abstract.html): who
  plays adds significant forecast information beyond team ratings, but team ratings already carry most of it ->
  a small adjustment, not a re-rating.
- Hvattum 2020, "Offensive and defensive plus-minus player ratings for soccer", Applied Sciences 10(20):7345
  (https://himolde.brage.unit.no/himolde-xmlui/handle/11250/3031900): a player's value splits into an offensive part
  (own goals for) and a defensive part (opponent goals); dismissals split the same way -> two channels here.
- Vecer, Kopriva & Ichiba 2009, "Estimating the effect of the red card in soccer", J Quant Anal Sports 5(1)
  (https://econpapers.repec.org/RePEc:bpj:jqsprt:v:5:y:2009:i:1:n:8): a sending-off (a player lost with NO
  replacement) cuts the penalised team's scoring intensity significantly and raises the opponent's only slightly.
  An injured starter is replaced, so his effect is a fraction of that upper bound, and the own-attack channel is
  larger than the defensive leak (STARTER_ATT > STARTER_DEF).
"""
from __future__ import annotations

from tools.hfpts_selection_engine import LAMBDA_CLAMP

KEY_ATTACKER = 0.06        # top scorer out: own attack x0.94
STARTER_ATT = 0.02         # each excess absent usual starter: own attack x0.98
STARTER_DEF = 0.015        # ... and the opponent's attack x1.015 (defensive leak)
BASELINE_STARTERS = 1      # absences already priced into the venue rates (Hagglund 2013: 86% availability)
OUT_TYPES = {"out", "suspended", "missing fixture"}
SIDES = ("home", "away")


def _int(v):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 else None


def _name(s):
    return str(s).split("\t")[0].strip().casefold() if isinstance(s, str) else ""


def _side_block(event, side):
    """(block, src) of the gismo-grade availability for one side, or (None, None)."""
    st = (event.get("stats") or {}) if isinstance(event.get("stats"), dict) else {}
    for src, av in (("stats.availability", st.get("availability")), ("event.availability", event.get("availability"))):
        b = av.get(side) if isinstance(av, dict) else None
        if isinstance(b, dict) and ("missing_usual_starters" in b or "missing_top_scorer" in b):
            return b, src
    return None, None


def _top_scorer_listed_out(event, side):
    """True when stats.topGoals.<side>'s top scorer is in liveInjuries.<side> as definitely out, else None."""
    st = (event.get("stats") or {}) if isinstance(event.get("stats"), dict) else {}
    scorer = _name(((st.get("topGoals") or {}).get(side) or {}).get("top_scorer_name"))
    li = ((event.get("liveInjuries") or {}).get(side) or {}) if isinstance(event.get("liveInjuries"), dict) else {}
    players = li.get("players") if isinstance(li, dict) else None
    if not scorer or not isinstance(players, list):
        return None
    return True if any(isinstance(p, dict) and _name(p.get("name")) == scorer
                       and str(p.get("type") or "").strip().casefold() in OUT_TYPES for p in players) else None


def side_inputs(event, side):
    """{src, missing_usual_starters, missing_top_scorer, excess} for one side; src None = no data (neutral)."""
    b, src = _side_block(event, side)
    m = _int((b or {}).get("missing_usual_starters"))
    top = True if (b or {}).get("missing_top_scorer") is True else None
    if top is None and _top_scorer_listed_out(event, side):
        top, src = True, src or "liveInjuries"
    if src is None:
        return {"src": None, "missing_usual_starters": None, "missing_top_scorer": None, "excess": 0}
    excess = max(0, (m or 0) - (1 if top and m else 0) - BASELINE_STARTERS) if m is not None else 0
    return {"src": src, "missing_usual_starters": m, "missing_top_scorer": bool(top), "excess": excess}


def availability_factors(event, cap=None):
    """{"home": f_lh, "away": f_la, "applied": bool, "cap": [lo, hi], "reasons": {side: {...}}} for one event.
    f_lh multiplies the home expected goals (home attack x away defensive leak), f_la the away ones. 1.0 = neutral."""
    lo, hi = (cap or LAMBDA_CLAMP)[:2]
    lo, hi = max(float(lo), LAMBDA_CLAMP[0]), min(float(hi), LAMBDA_CLAMP[1])
    ins = {s: side_inputs(event if isinstance(event, dict) else {}, s) for s in SIDES}
    att = {s: (1 - KEY_ATTACKER if ins[s]["missing_top_scorer"] else 1.0) * (1 - STARTER_ATT) ** ins[s]["excess"]
           for s in SIDES}
    leak = {s: (1 + STARTER_DEF) ** ins[s]["excess"] for s in SIDES}
    out = {"cap": [lo, hi], "reasons": {}}
    for s, o in (("home", "away"), ("away", "home")):
        raw = att[s] * leak[o]
        f = round(min(hi, max(lo, raw)), 4)
        out[s] = f
        out["reasons"][s] = dict(ins[s], own_attack=round(att[s], 4), opponent_leak=round(leak[o], 4),
                                 raw=round(raw, 4), capped=f != round(raw, 4))
    out["applied"] = out["home"] != 1.0 or out["away"] != 1.0
    return out


def evidence_text(av, home="Home", away="Away"):
    """One plain line for the story evidence, or None when nothing was applied."""
    if not av or not av.get("applied"):
        return None
    why = []
    for s, team in (("home", home), ("away", away)):
        r = av["reasons"][s]
        if r["missing_top_scorer"]:
            why.append(f"{team} top scorer out")
        if r["missing_usual_starters"]:
            why.append(f"{team} {r['missing_usual_starters']} usual starter(s) out")
    return (f"Availability: expected goals {home} x{av['home']:.2f}, {away} x{av['away']:.2f}"
            + (f" ({'; '.join(why)})" if why else ""))
