"""ORACLE v7 slip builders (evidence-v1), plan section 6 / owner decisions D1, D2, D3, D6.

Pure functions over leg dicts. Nothing here reads files, the clock or the environment and nothing imports the
engine. Every builder returns ``(legs, reason)``; ``reason`` is a plain-English sentence when the slip is empty
or short, else ''.

LEG FIELDS THIS MODULE READS (written by Phase 3 `tools/hfpts_model_v7.py`; Phase 2 writes the first two):
    registry_family  str   market family from the Phase 2 registry (cards, shots, corners, ...)
    gradeable        bool  False for player / throw-in / goal-order markets (priced and logged only)
    fair_chance      float our chance that the leg WINS (0-1): sharp reference, else fixture score grid
    fair_source      str   "sharp" | "grid"
    edge             float fair_chance * odds - 1 (EV per unit staked)
    uncertainty      float standard error of fair_chance * odds (same EV units as edge); the leg must clear
                           edge >= k_required * uncertainty (the required edge grows with uncertainty)
    evidence_weight  float weighted evidence strength (picks the market within a fixture)
    evidence_n       float effective number of matches behind the evidence
    evidence_lines   list  [{label, text, weight, n}] shown in the per-leg report
    reliability      dict  {won (rate 0-1), n, flagged} "legs like this won 71% of 412"
    input_moves      list  [{input, pts}] inputs that moved the chance
    n_searched       int   markets searched for this fixture (selection correction)

A leg missing ``fair_chance``, ``edge`` or ``uncertainty`` is NOT a candidate: the evidence slips never fall back to
the bookmaker price (v6 ``p`` is only the price through a curve, so a fallback would copy the price-only list).
The price-only Top 40 (``TOP39``) and Multiscore are not evidence slips and keep their v6 builders.

Each returned leg is a *view*: a copy whose p_win / p_notlose / p_hat are the model chance (so the v6 slip
maths, rank keys and 3-odds search read the model chance), carrying a ``v7`` report dict for the renderer.
"""
import math

from tools import hfpts_slips_v6 as S6

DEFAULTS = {
    "max_legs": 40,
    "family_cap_share": 0.30,       # a safety rail on the Evidence Top 40 only, applied to the FINAL slip size
    "family_cap_min": 3,            # a family may always hold this many legs, so a short slip is not collapsed
    "value_gate": True,             # False (owner, 18 Nov): no edge test at all; a leg qualifies on being gradeable, priced and modelled
    "k_required": 1.0,              # required edge = k_required * uncertainty
    "min_edge": 0.0,                # value must also be non-negative on its own
    "exclude_dog_or_draw": False,   # D6: no price or side filter; the owner may switch this on
    "themes": {
        "GOALS_ONLY": {}, "BTTS_GG": {}, "RESULTS": {}, "HALVES": {},
        "CORNERS_OVER": {"registry_families": ["corners", "team_corners", "half_corners", "cards", "booking_points",
                                               "shots", "shots_on_target", "fouls", "offsides"]},
    },
    "odds3": {"target": 3.0, "lo": 2.85, "hi": 3.15, "min_legs": 3, "max_legs": 5, "pool": 200,
              "leg_odds_min": 1.26, "leg_odds_max": 3.0, "bucket": 0.05},   # owner 2026-11-22: >1.25 floor (overrides D6)
    "multiscore": {"max_legs": 40, "n_outcomes": 11},   # the full list is not booked; its Top 3 rung is
}

EVIDENCE_FIELDS = ("fair_chance", "edge", "uncertainty")
EPS = 1e-12


# ------------------------------------------------------------------ helpers
def _cfg(cfg, name):
    d = dict(DEFAULTS[name]) if isinstance(DEFAULTS[name], dict) else DEFAULTS[name]
    if isinstance(d, dict):
        d.update((cfg or {}).get(name) or {})
        return d
    v = (cfg or {}).get(name)
    return DEFAULTS[name] if v is None else v


def _f(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None    # NaN / inf is missing


def _clean(x):
    """A JSON-safe copy of a pass-through report value (method files are written with allow_nan=False)."""
    if isinstance(x, dict):
        return {str(k): _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    if x is None or isinstance(x, (str, bool)):
        return x
    if isinstance(x, int):
        return int(x)
    return _f(x)


def family_of(r):
    """The family the 30% cap counts: the registry family, else the v6 theme family / family."""
    return str(r.get("registry_family") or r.get("theme_fam") or r.get("fam") or "?")


def has_evidence(r):
    """True when the leg carries the three model fields (a number each)."""
    return all(_f(r.get(k)) is not None for k in EVIDENCE_FIELDS)


def required_edge(r, cfg=None):
    return float(_cfg(cfg, "k_required")) * float(_f(r.get("uncertainty")) or 0.0)


def qualifies(r, cfg=None):
    """The value test of plan section 6a, with no price floor or ceiling: gradeable, priced, evidence present,
    edge >= max(min_edge, k_required * uncertainty)."""
    o = _f(r.get("odds"))
    if r.get("gradeable") is False or not has_evidence(r) or o is None or o <= 1:
        return False
    if _cfg(cfg, "exclude_dog_or_draw") and r.get("dog_or_draw"):
        return False
    fc = _f(r["fair_chance"])
    if fc is None or not 0.0 < fc <= 1.0:
        return False
    if not _cfg(cfg, "value_gate"):
        return True            # ranked, not gated: strength_key still orders by evidence weight then margin
    return float(r["edge"]) >= max(float(_cfg(cfg, "min_edge")), required_edge(r, cfg)) - EPS


def view(r, cfg=None):
    """The leg with the model chance in the v6 chance fields and its ``v7`` report dict. p_push is kept, so a
    push-capable leg still counts a refund as not-lose."""
    fc = float(r["fair_chance"])
    push = S6.p_push(r)
    rel = r.get("reliability") if isinstance(r.get("reliability"), dict) else None
    v7 = {"fair_chance": fc, "fair_source": r.get("fair_source"), "edge": _f(r.get("edge")),
          "required_edge": required_edge(r, cfg), "reliability": rel,
          "evidence_lines": list(r.get("evidence_lines") or []), "input_moves": list(r.get("input_moves") or []),
          "n_searched": r.get("n_searched"), "evidence_weight": _f(r.get("evidence_weight")),
          "evidence_n": _f(r.get("evidence_n")), "family": family_of(r)}
    return dict(r, odds=_f(r.get("odds")), p_win=fc, p_notlose=min(1.0, fc + push), p_hat=fc, v7=_clean(v7))


def strength_key(r, cfg=None):
    """Within a fixture: strongest weighted evidence first, then the biggest margin over the required edge,
    then the higher chance, then a stable tie-break."""
    w = _f(r.get("evidence_weight"))
    margin = float(r["edge"]) - required_edge(r, cfg)
    return (-(w if w is not None else 0.0), -round(margin, 6), -float(r["fair_chance"]), str(r["eventId"]), r["key"])


def win_chance_key(r):
    """Slip order: chance to win outright, ties at 3 dp to the higher price."""
    return (-round(S6.p_win(r), 3), -r["odds"], str(r["eventId"]), r["key"])


def _qualified_by_fixture(legs, pred, cfg):
    by = {}
    for r in legs:
        if pred(r) and qualifies(r, cfg):
            by.setdefault(str(r["eventId"]), []).append(r)
    for e in by:
        by[e].sort(key=lambda r: strength_key(r, cfg))
    return by


def _short(name, legs, mx, what):
    """v6's reason sentence, with the article dropped after "no " ("no leg ...", not "no a leg ...")."""
    if not legs:
        noun = what[2:] if what.startswith("a ") else what[3:] if what.startswith("an ") else what
        return f"{name}: no {noun}"
    return S6._short(name, legs, mx, what)


def _missing_reason(legs, name):
    n = sum(1 for r in legs if has_evidence(r))
    if not legs:
        return f"{name}: no legs"
    if n == 0:
        return f"{name}: no leg carries a model chance, edge and uncertainty (the v7 model is not wired); never filled from the price"
    return ""


# ------------------------------------------------------------------ Evidence Top 40
def _assign(by, order, cap, mx, cfg):
    """Greedy pass: fixtures in strength order take their first candidate whose family is under the cap."""
    count, out = {}, []
    for e in order:
        if len(out) >= mx:
            break
        for r in by[e]:
            f = family_of(r)
            if count.get(f, 0) < cap:
                count[f] = count.get(f, 0) + 1
                out.append(r)
                break
    return out


def build_evidence40(legs, cfg=None):
    """EVIDENCE40: one leg per senior fixture (the market with the strongest weighted evidence that passes the value
    test), any price, no family above family_cap_share of the FINAL slip (a fixture whose best market is capped falls
    through to its next qualifying market), never padded, ordered by chance to win so the first 10 and first 5 are the
    Top 10 and Top 5 rungs."""
    mx = int(_cfg(cfg, "max_legs"))
    share = float(_cfg(cfg, "family_cap_share"))
    by = _qualified_by_fixture(legs, lambda r: r.get("senior"), cfg)
    if not by:
        return [], _missing_reason(legs, "Evidence Top 40") or \
            "Evidence Top 40: no senior leg passes the value test (edge >= k x uncertainty); never padded"
    order = sorted(by, key=lambda e: strength_key(by[e][0], cfg))
    floor = int(_cfg(cfg, "family_cap_min"))
    cap = max(floor, int(share * min(mx, len(order))))
    out = _assign(by, order, cap, mx, cfg)
    while True:                        # the cap is on the final size: shrink it until it fits the slip it produces
        nxt = max(floor, int(share * len(out)))
        if nxt >= cap:
            break
        cap = nxt
        out = _assign(by, order, cap, mx, cfg)
    out = sorted((view(r, cfg) for r in out), key=win_chance_key)
    left = min(mx, len(order)) - len(out)
    if left > 0:                       # the short slip is the family cap's doing, not a lack of qualifying fixtures
        return out, (f"Evidence Top 40: {len(out)} of max {mx} - {len(order)} fixtures pass the value test, {left} left out by "
                     f"the {share:.0%} family cap (at least {floor} per family); never padded")
    return out, _short("Evidence Top 40", out, mx, "a leg that passes the value test")


# ------------------------------------------------------------------ themed and clock slips
def _theme_pred(kind, cfg):
    base = S6.THEMES[kind]
    fams = set((_cfg(cfg, "themes").get(kind) or {}).get("registry_families") or [])
    if not fams:
        return base
    return lambda r: base(r) or str(r.get("registry_family") or "") in fams


def _best_per_fixture(legs, pred, cfg, mx):
    by = _qualified_by_fixture(legs, pred, cfg)
    best = sorted((by[e][0] for e in by), key=lambda r: strength_key(r, cfg))[:mx]     # same rule as the Evidence Top 40 (owner 17 Nov)
    return sorted((view(r, cfg) for r in best), key=win_chance_key)


def build_theme(legs, kind, cfg=None):
    """A themed slip: the same evidence-and-value rule inside the theme, senior fixtures, any price."""
    mx = int(_cfg(cfg, "max_legs"))
    pred = _theme_pred(kind, cfg)
    out = _best_per_fixture(legs, lambda r: r.get("senior") and pred(r), cfg, mx)
    return out, _missing_reason(legs, kind) or _short(kind, out, mx, "a leg in this theme that passes the value test")


def build_ko(legs, kind, median, cfg=None):
    """MORNING_KO (kick-off at or before the median) / EVENING_KO (after), evidence-and-value rule, senior only."""
    if median is None:
        return [], f"{kind}: no median kickoff (no analysed fixtures)"
    m, morning, mx = S6._ts(median), kind == "MORNING_KO", int(_cfg(cfg, "max_legs"))
    out = _best_per_fixture(legs, lambda r: r.get("senior") and r.get("ko") and ((S6._ts(r["ko"]) <= m) == morning),
                            cfg, mx)
    side = "at or before" if morning else "after"
    return out, _missing_reason(legs, kind) or _short(kind, out, mx, f"a qualifying leg kicking off {side} the median {median}")


def build_nonsenior(legs, cfg=None):
    """NONSENIOR: women's, youth, reserve, thin and no-stats fixtures, kept apart from the senior data (D2)."""
    mx = int(_cfg(cfg, "max_legs"))
    out = _best_per_fixture(legs, lambda r: not r.get("senior"), cfg, mx)
    return out, _missing_reason(legs, "Women's, youth & reserve") or _short(
        "Women's, youth & reserve", out, mx, "a qualifying non-senior leg")


def build_odds3(legs, cfg=None):
    """ODDS3: the 3-5 value-qualified legs (one per fixture) whose odds multiply to about 3.0 with the highest joint
    chance. Reuses the exact v6 search on the model-chance views."""
    oc = _cfg(cfg, "odds3")
    ev = [view(r, cfg) for r in legs if r.get("senior") and qualifies(r, cfg) and not r.get("dog_or_draw")]
    if not ev:
        return [], _missing_reason(legs, "3-odds") or "3-odds: no senior leg passes the value test"
    ev = [dict(r, evidence_ok=True) for r in ev]
    return S6.build_odds3(ev, {"odds3": oc})


def build_multiscore(legs, cfg=None):
    """MULTISCORE (booked as its Top 3 rung): not a value slip (the market margin is about 24%, flagged in the report). Uses the model
    chance where present, else the v6 price chance, because it is a price product of its own. The 551 legs first go
    through tools/hfpts_multiscore_v7 (score grid from all the fixture's goals data, capped near the price); a fixture
    it cannot model, or a module error, keeps the price rule."""
    mc = _cfg(cfg, "multiscore")
    MS = None
    try:
        from tools import hfpts_multiscore_v7 as MS
        legs = MS.annotate(legs, dict(mc, k_required=_cfg(cfg, "k_required")))
    except Exception:  # noqa: BLE001 - any model failure falls back to the price rule below
        MS = None
    vs = [view(r, cfg) if has_evidence(r) else r for r in legs]
    out, reason = S6.build_multiscore(vs, {"multiscore": mc})
    return out, (MS.slip_reason(out, reason) if MS else reason)
