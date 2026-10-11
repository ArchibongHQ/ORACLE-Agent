"""[2026-10-09 W2] Directive selection mode = the ORACLE method (green-flag-first).

Plain English: for every fixture ORACLE picks the market that the MOST
independent data families (season table, last-5 matches, real xG, head-to-head,
league points, rest/availability) rate above the bookmaker's fair price. Value
(edge) is only a filter; Under / BTTS-No / "X or Over - No" never ship and
re-route to the Asian Handicap ladder; every fixture without a pick gets a
stated reason plus the market that came closest.

Normative source: ``docs/method/ORACLE_METHOD.md`` (METHOD_VERSION in
``contract/method_params.json``). This module implements §2 eligibility, §7
flags/gates, §8 restricted markets + AH pivot + NO BET reasons, §9 ranking and
caps, §10 slip pools and the §12 output record. The arithmetic lives in
``source_families`` (§3), ``market_scorer`` (§4-§5) and ``slate_calibration``
(§6).

Two profiles:
  * ``normative`` (default) - the method as specified;
  * ``reference`` - the §13.1 overrides (``reference_profile`` in the params)
    that reproduce ``docs/evidence/directive/2026-10-09/session_outputs/
    myindep.json`` exactly (test_reproduce_20261009.py).

The 2026-10-07 attempt (G1-G7 vs vig-included 1/odds, F1-F10 tally with the
0.60 absolute support threshold, the market-anchored SHRINK, PIVOT_LINES
+-0.5/+-1, CONFLICTING_SIGNALS) is retired from directive mode: none of it is
read here. ``ORACLE_SELECTION_MODE=legacy`` never reaches this module.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from . import market_scorer as MS
from . import slate_calibration as SC
from . import source_families as SF
from .directive import KELLY_CAP, KELLY_MULTIPLIER, METHOD_PARAMS, METHOD_PARAMS_PATH, METHOD_VERSION
from .staking import push_aware_kelly

_P = METHOD_PARAMS
_G = _P["gates"]
_FL = _P["flags"]
_CAPS = _P["caps"]
_REF = _P["reference_profile"]
_EG = _P["evidence_groups"]
_BENTER = _P["benter"]
_SHRINK = _P["shrink"]
#: §16.3 evidence groups: (name, member families) in params order.
GROUPS = tuple((g["name"], tuple(g["members"])) for g in _EG["groups"])
#: §16.9 learned-state file (repo-relative path from the params).
METHOD_STATE_PATH = METHOD_PARAMS_PATH.parents[1] / _P["method_state"]["path"]
_DEFAULT_STATE = object()

PROFILES = ("normative", "reference")
CEILING = _CAPS["max_picks"]          # a CEILING, never a quota (D12)

#: §8.3 - exactly five reasons, in priority order.
NO_BET_REASONS = ("BETTING_CLOSED", "INSUFFICIENT_DATA", "RESTRICTED_NO_PIVOT",
                  "DATA_DISAGREEMENT", "NO_MARKET_PASSES")

#: §13.4f - the 2026-10-07 reason names mapped onto the five normative ones.
LEGACY_REASON_MAP = {"NO_MARKET_PASSED_GATES": "NO_MARKET_PASSES", "ODDS_TOO_LOW": "NO_MARKET_PASSES",
                     "NO_POSITIVE_EV": "NO_MARKET_PASSES", "CONFLICTING_SIGNALS": "NO_MARKET_PASSES",
                     "INSUFFICIENT_DATA": "INSUFFICIENT_DATA", "BETTING_CLOSED": "BETTING_CLOSED"}

#: Reference-profile goal-rich test (§13.2 #6): substring tokens on norm(league),
#: copied from myindep.py's GOALRICH list. Not in the params file because the
#: normative method never matches names; used ONLY under ``profile="reference"``
#: and it does not affect the picks.
REFERENCE_GOALRICH_TOKENS = ("eerste divisie", "eliteserien", "obos", "ligue 2", "bundesliga", "eredivisie",
                             "challenge league", "super league", "pro league", "a league", "mls", "besta",
                             "singapore", "malaysia", "new zealand")

_RESTRICTED_RULES = [(re.compile(r["category_pattern"], re.I), re.compile(r["side_pattern"], re.I), r["id"])
                     for r in _P["restricted"]["markets"]]

#: Method market id -> contract market type (contract/market_types.json).
#: AH rungs and Goal Bounds bookings are resolved in ``contract_market_type``.
CONTRACT_TYPE = {
    "ou_o15": "over15", "ou_o2": "over20", "ou_o25": "over25", "ou_o3": "over30", "ou_o35": "over35",
    "orh25": "home_or_over25", "ora25": "away_or_over25",
    "weh_h": "home_either_half", "weh_a": "away_either_half", "bhu15_no": "bh_under15_no",
    "dnb_h": "dnb_home", "dnb_a": "dnb_away", "x12_h": "match_result", "x12_d": "match_result_draw",
    "dc_1x": "dc_1x", "dc_x2": "dc_x2", "dc_12": "dc_12",
    "sh_d": "sh_draw", "shdc_12": "sh_dc_12", "shdc_1x": "sh_dc_1x", "shdc_x2": "sh_dc_x2",
    "tth_o05": "team_home_over05", "tth_o15": "team_home_over15",
    "tta_o05": "team_away_over05", "tta_o15": "team_away_over15",
    "tth_o25": "team_home_over25", "tth_o35": "team_home_over35",
    "tta_o25": "team_away_over25", "tta_o35": "team_away_over35",
    "cor75": "corners_over_7_5",
}
_GB_TYPE = {("Goal Bounds", "3-5+"): "gb_match_3_5", ("Goal Bounds", "2-5+"): "gb_match_2_5",
            ("Goal Bounds - Home", "1-3+"): "gb_home_1_3", ("Goal Bounds - Away", "1-3+"): "gb_away_1_3"}


# ── small helpers ────────────────────────────────────────────────────────────
def is_restricted(cat: str, side: str) -> bool:
    """§8.1: ANY params rule matches (category AND side patterns)."""
    return any(cp.search(cat or "") and sp.search(side or "") for cp, sp, _ in _RESTRICTED_RULES)


def _parse_utc(s: Any) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _profile_cfg(profile: str) -> dict:
    if profile not in PROFILES:
        raise ValueError(f"unknown method profile {profile!r} (expected one of {PROFILES})")
    ref = profile == "reference"
    return dict(
        profile=profile, reference=ref,
        league_mu_group=_REF["league_mu_group"] if ref else _P["families"]["league_mu_group"],
        context=not ref or bool(_REF["context_family"]),
        restricted_pivot=not ref or bool(_REF["restricted_pivot"]),
        rank_reference=ref and _REF["rank_key"] == "reference",
        supported_fill=not ref or bool(_REF["supported_fill"]),
        type_caps=not ref or bool(_REF["type_caps"]),
        team_name_senior=not ref or bool(_REF["team_name_senior_check"]),
        goal_rich_tokens=ref and _REF["goal_rich"] == "reference_tokens",
        # §16 switches: normative = on, reference = the 2026-10-09 behaviour.
        groups=not ref or bool(_REF["evidence_groups"]),
        recal="offsets" if ref and _REF["recalibration"] == "offsets" else "logit",
        devig=_REF["devig"] if ref else _P["devig"]["method"],
        coherent=bool(_REF["halves_coherent"]) if ref else bool(_P["halves"]["coherent"]),
        benter=not ref or bool(_REF["benter"]),
        ev_gate=not ref or bool(_REF["ev_gate"]),
        h2h_fix=not ref or bool(_REF["h2h_fix"]),
        # §17 switches: p_val shrunk toward the market, class A for AH rungs,
        # the §17.3 slip caps + slips_meta (normative only; reference unchanged).
        shrink=not ref or bool(_REF["shrink_to_market"]),
        ah_class=not ref or bool(_REF["ah_class"]),
        slips17=not ref,
        goal_uncapped=not ref and bool(_CAPS.get("goal_markets_uncapped")),
        display_only=(frozenset() if ref and _REF["context_votes"]
                      else frozenset(_EG["display_only_families"])),
    )


# ── §16.9 learned state ──────────────────────────────────────────────────────
def load_method_state(path: Path | str | None = None) -> tuple[dict | None, str | None]:
    """``(state, sha256)`` of ``contract/method_state.json``; ``(None, None)``
    when the file is absent (interim behaviour). An unreadable / non-object
    file still stamps its sha (so the verifier sees what was on disk) but is
    used as no state."""
    pth = Path(path) if path is not None else METHOD_STATE_PATH
    try:
        raw = pth.read_bytes()
    except OSError:
        return None, None
    sha = hashlib.sha256(raw).hexdigest()
    try:
        state = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None, sha
    return (state if isinstance(state, dict) else None), sha


def benter_params(state: dict | None) -> dict:
    """§16.6 (alpha, beta): fitted values when ``n >= benter.outcomes_min_n``, else the defaults."""
    b = (state or {}).get("benter") or {}
    if (isinstance(b, dict) and b.get("alpha") is not None and b.get("beta") is not None
            and (b.get("n") or 0) >= _BENTER["outcomes_min_n"]):
        return dict(alpha=float(b["alpha"]), beta=float(b["beta"]), source="outcomes", n=int(b["n"]))
    return dict(alpha=_BENTER["alpha_default"], beta=_BENTER["beta_default"], source="default",
                n=int(b.get("n") or 0) if isinstance(b, dict) else 0)


def h2h_dropped(state: dict | None) -> bool:
    """§16.8 auto-drop: H2H Brier skill <= threshold over >= skill_min_n settled."""
    h = (state or {}).get("h2h") or {}
    if not isinstance(h, dict) or h.get("brier_skill") is None:
        return False
    return ((h.get("n") or 0) >= _P["h2h"]["skill_min_n"]
            and h["brier_skill"] <= _P["h2h"]["drop_if_brier_skill_le"])


def shrink_weights(state: dict | None) -> dict:
    """§17.2 ``{k: {w_used, source, n}}`` for every class in ``shrink.classes``.

    Interim: ``w_cap_ah`` for class A, else ``w_cap_default``. Learned
    (``method_state.shrink[k] = {w, se, n}`` with ``n >= shrink.outcomes_min_n``):
    ``w_fit = clamp(w, 0, 1)``; the cap is lifted (``w_used = w_fit``) only when
    ``w - 1.96 se > 0``, else ``w_used = min(w_fit, cap_k)``. A fit without
    ``se`` never lifts the cap."""
    fitted = (state or {}).get("shrink") or {}
    out = {}
    for k in _SHRINK["classes"]:
        cap = _SHRINK["w_cap_ah"] if k == "A" else _SHRINK["w_cap_default"]
        f = fitted.get(k) if isinstance(fitted, dict) else None
        f = f if isinstance(f, dict) else {}
        n = int(f.get("n") or 0)
        if f.get("w") is not None and n >= _SHRINK["outcomes_min_n"]:
            w = float(f["w"])
            w_fit = min(1.0, max(0.0, w))
            se = f.get("se")
            lifted = se is not None and w - 1.96 * float(se) > 0
            out[k] = dict(w_used=w_fit if lifted else min(w_fit, cap), source="outcomes", n=n)
        else:
            out[k] = dict(w_used=cap, source="interim", n=n)
    return out


def shrink_class(c: dict, ah_class: bool = True) -> str:
    """§17.2 value-path class: every Asian Handicap rung is class A; every other
    candidate keeps its §16.4 recalibration class (R / G / H / C)."""
    return "A" if ah_class and c.get("cat") == "Asian Handicap" else c["recal_class"]


def benter_c(p: float, f: float, alpha: float, beta: float) -> float:
    """§16.6 gate probability ``c = p^a f^b / (p^a f^b + (1-p)^a (1-f)^b)``."""
    num_ = p ** alpha * f ** beta
    den = num_ + (1 - p) ** alpha * (1 - f) ** beta
    return num_ / den if den > 0 else 0.0


def contract_market_type(c: dict) -> str | None:
    """Contract type of the market actually booked (``book_as``), or None."""
    b = c.get("book_as") or {}
    gb = _GB_TYPE.get((b.get("market_name"), b.get("selection_desc")))
    if gb:
        return gb
    if c.get("cat") == "Asian Handicap":
        from .market_map import _ah_type          # noqa: PLC0415 - one spelling table for AH
        return _ah_type(c["ah_side"], c["ah_line"])
    return CONTRACT_TYPE.get(c.get("market_id"))


# ── §7 votes and gates (+ §16.3 evidence groups, §16.6 EV gate) ──────────────
def votes(c: dict, groups: bool = False) -> None:
    """Green / opposing per family (§7.1) over the applicable (non-display)
    families; with ``groups`` (§16.3) also the per-group votes."""
    f = c["fair"]
    app = c.get("app", list(c["per"]))
    c["applicable"] = list(app)
    c["green"] = [k for k in app if c["per"][k] >= f + _FL["green_margin"]]
    c["opposing"] = [k for k in app if c["per"][k] <= f - _FL["oppose_margin"]]
    c["share"] = len(c["green"]) / len(c["applicable"]) if c["applicable"] else 0.0
    if groups:
        gv = group_votes(c["applicable"], c["green"], c["opposing"])
        c["groups"] = gv
        c["green_groups"] = [k for k, v in gv.items() if v == "green"]
        c["opposing_groups"] = [k for k, v in gv.items() if v == "opposing"]
        c["group_share"] = len(c["green_groups"]) / len(gv) if gv else 0.0


def group_votes(applicable: Iterable[str], green: Iterable[str], opposing: Iterable[str]) -> dict:
    """§16.3 ``{group: "green"|"opposing"|"neutral"}`` for the applicable groups
    (a group is applicable when any member family is). GREEN iff every
    applicable member is green; OPPOSING iff any applicable member opposes."""
    app, grn, opp = set(applicable), set(green), set(opposing)
    out = {}
    for name, members in GROUPS:
        m = [k for k in members if k in app]
        if not m:
            continue
        out[name] = ("opposing" if any(k in opp for k in m) else
                     "green" if all(k in grn for k in m) else "neutral")
    return out


def counts(c: dict) -> tuple[int, int, int, float]:
    """``(green, applicable, opposing, share)`` at the voting level in force:
    evidence groups (§16.3) when the candidate carries them, else families."""
    if "groups" in c:
        return len(c["green_groups"]), len(c["groups"]), len(c["opposing_groups"]), c["group_share"]
    return len(c["green"]), len(c["applicable"]), len(c["opposing"]), c["share"]


def gate_flags(c: dict) -> dict:
    edge, p = c["edge"], c["p"]                  # value: p_val under §17.1 (= p_vote otherwise)
    evg = c.get("ev_gate")
    return dict(edge=edge >= _G["edge_min"], veto=abs(c.get("edge_vote", edge)) <= _G["veto_abs_gap"],
                p=p >= _G["p_min"],
                ev=evg is None or evg >= _G["ev_min"])


def _flags_strong(c: dict) -> bool:
    g, a, o, _ = counts(c)
    if "groups" in c:
        alt = g >= _EG["strong_alt_min_groups"] and (g == a or not _EG["strong_alt_requires_all_applicable_green"])
        return o <= _EG["strong_max_opposing"] and (g >= _EG["strong_min_groups"] or alt)
    return g >= _G["strong_min_flags"] and o <= _G["strong_max_opposing"]


def _flags_supported(c: dict) -> bool:
    g, a, o, _ = counts(c)
    mn = _EG["supported_min_applicable"] if "groups" in c else _G["supported_min_applicable"]
    return a >= mn and g == a and o == 0


def is_strong(c: dict) -> bool:
    g = gate_flags(c)
    return _flags_strong(c) and g["edge"] and g["veto"] and g["p"] and g["ev"]


def is_supported(c: dict) -> bool:
    g = gate_flags(c)
    return not is_strong(c) and _flags_supported(c) and g["edge"] and g["veto"] and g["p"] and g["ev"]


def k_m(c: dict) -> tuple:
    """Within-fixture key (§8.2; §16.3 green-group count + share), descending.
    §17.1: the rank reads the VOTE probability (``p_vote`` / ``edge_vote``)."""
    g, _, _, share = counts(c)
    return (g, share, c.get("edge_vote", c["edge"]), c.get("p_vote", c["p"]))


def best_of(cands: list[dict]) -> dict | None:
    """``max`` by K_m; ``max`` keeps the FIRST maximal element, i.e. canonical
    order breaks ties (earlier wins), exactly as the reference."""
    return max(cands, key=k_m) if cands else None


def why_rejected(c: dict) -> list[str]:
    """Every failing check, fixed order (§8.3, then the §16.6 ``EV_NEGATIVE``);
    first entry = headline."""
    out = []
    g, a, o, _ = counts(c)
    if o:
        out.append(f"OPPOSING({o})")
    if not (_flags_strong(c) or _flags_supported(c)):
        out.append(f"FLAGS({g} of {a})")
    gf = gate_flags(c)
    if not gf["edge"]:
        out.append(f"EDGE(<{_G['edge_min']:.2f})")
    if not gf["veto"]:
        out.append(f"VETO(|edge|>{_G['veto_abs_gap']:.2f})")
    if not gf["p"]:
        out.append(f"P(<{_G['p_min']:.2f})")
    if not gf["ev"]:
        out.append("EV_NEGATIVE")
    return out


# ── labels: senior / goal-rich / DQ (§2.5, §9.5, §9.6) ───────────────────────
def _tier_b_leagues(events: list[dict]) -> dict:
    """``{leagueId: mean t}`` for senior groups passing §9.5 Tier B."""
    groups: dict[str, list[float]] = {}
    names: dict[str, str] = {}
    mp = _P["families"]["league_mu_min_played"]
    for e in events:
        lid = e.get("leagueId")
        if not lid:
            continue
        names.setdefault(lid, str(e.get("league") or ""))
        st = SF.stats_of(e).get("standings") or {}
        h, a = st.get("home") or {}, st.get("away") or {}
        ph, pa = SF.num(h.get("played")) or 0, SF.num(a.get("played")) or 0
        vals = [SF.num(h.get("gf")), SF.num(h.get("ga")), SF.num(a.get("gf")), SF.num(a.get("ga"))]
        if ph >= mp and pa >= mp and None not in vals:
            t = ((vals[0] + vals[1]) / ph + (vals[2] + vals[3]) / pa) / 2
            groups.setdefault(lid, []).append(t)
    out = {}
    for lid, ts in groups.items():
        if SF._THIN_LEAGUE.search(names[lid]):
            continue
        if len(ts) >= _P["goal_rich"]["min_fixtures"]:
            m = sum(ts) / len(ts)
            if m >= _P["goal_rich"]["slate_mean_min"]:
                out[lid] = m
    return out


def labels_for(ev: dict, cfg: dict, tier_b: dict) -> dict:
    thin = SF.is_thin(ev, team_check=cfg["team_name_senior"])
    senior = not thin
    tier, reason = None, None
    if cfg["goal_rich_tokens"]:
        nl = SF.norm_name(ev.get("league"))
        hit = next((t for t in REFERENCE_GOALRICH_TOKENS if t in nl), None)
        if hit:
            tier, reason = "A", f"reference token {hit!r} in league name"
    elif senior:
        ids = {x["tournament_id"] for x in _P["goal_rich"]["leagues"]}
        lid = ev.get("leagueId")
        if lid and lid in ids:
            tier, reason = "A", f"leagueId {lid} on the named list"
        elif lid and lid in tier_b:
            tier, reason = "B", f"slate mean {tier_b[lid]:.3f} goals over >= {_P['goal_rich']['min_fixtures']} fixtures"
    return dict(senior=senior, thin=thin, goal_rich=tier is not None, goal_rich_tier=tier,
                goal_rich_reason=reason)


def dq_of(ev: dict, fams: dict, mu_has_sample: bool) -> dict:
    d = _P["dq"]
    ded = []
    x = ev.get("xg") or {}
    has_x = any(isinstance(x.get(s), dict) and x.get(s) for s in ("home", "away"))
    if SF.XG not in fams:
        ded.append(("PROXY_XG", d["proxy_xg"], "xG exists but is a goals proxy / one-sided")
                   if has_x else ("NO_XG", d["no_real_xg"], "no xG record on either side"))
    st = SF.stats_of(ev).get("standings") or {}
    if any((SF.num((st.get(s) or {}).get("played")) or 0) < d["baseline_n"] for s in ("home", "away")):
        ded.append(("NO_BASELINE", d["no_baseline"], f"a team has played < {d['baseline_n']} games"))
    if SF.H2H not in fams:
        ded.append(("NO_H2H", d["no_h2h"], "head-to-head family not applicable"))
    av = ev.get("availability") or {}
    for s in ("home", "away"):
        if SF.num((av.get(s) or {}).get("keyPlayerPresent")) == 0:
            ded.append(("KEY_PLAYER_OUT", d["key_player_out"], f"{s} key player absent"))
    if not mu_has_sample:
        ded.append(("NO_LEAGUE_MU", d["no_league_mu"], "league has no mu sample (uses the global mean)"))
    score = round(max(0.0, 1 - sum(a for _, a, _ in ded)), 6)
    return dict(score=score, deductions=[dict(code=c, amount=a, plain=p) for c, a, p in ded])


# ── the per-fixture choice (§8.2 / §8.3) ─────────────────────────────────────
def choose(cands: list[dict], cfg: dict) -> dict:
    """``{pick, tier, pivot, reason, detail, closest}`` for one analysed fixture."""
    sel = [c for c in cands if c["selectable"] and not c.get("ah_blocked")]
    c_s = [c for c in sel if is_strong(c)]
    c_p = [c for c in sel if is_supported(c)]
    pool, tier = (c_s, "STRONG") if c_s else (c_p, "SUPPORTED")
    top = best_of(pool)
    if top is not None and not top["restricted"]:
        return dict(pick=top, tier=tier, pivot=None, reason=None, detail=None, closest=None)
    if top is not None:
        def ah(cs): return [c for c in cs if c["cat"] == "Asian Handicap"]
        def plain(cs): return [c for c in cs if c["cat"] != "Asian Handicap" and not c["restricted"]]
        for step, cs, t in (("a", ah(c_s), "STRONG"), ("b", plain(c_s), "STRONG"),
                            ("c", ah(c_p), "SUPPORTED"), ("d", plain(c_p), "SUPPORTED")):
            b = best_of(cs)
            if b is not None:
                return dict(pick=b, tier=t, pivot=dict(from_type_key=top["type_key"], step=step),
                            reason=None, detail=None, closest=None)
        return dict(pick=None, tier=None, pivot=None, reason="RESTRICTED_NO_PIVOT",
                    detail=f"best-supported market {top['type_key']!r} is restricted and no AH rung or "
                           f"other market qualifies", closest=_closest(sel))
    closest = _closest(sel)
    if closest is None:
        return dict(pick=None, tier=None, pivot=None, reason="NO_MARKET_PASSES",
                    detail="no selectable candidate", closest=None)
    why = closest["why_rejected"]
    reason = "DATA_DISAGREEMENT" if why == [f"VETO(|edge|>{_G['veto_abs_gap']:.2f})"] else "NO_MARKET_PASSES"
    return dict(pick=None, tier=None, pivot=None, reason=reason,
                detail=f"closest {closest['cat']} {closest['side']}: {', '.join(why)}", closest=closest)


def _closest(sel: list[dict]) -> dict | None:
    c = best_of([x for x in sel if not x["restricted"]])
    if c is None:
        return None
    out = dict(cat=c["cat"], side=c["side"], type_key=c["type_key"], odds=c["odds"], fair=c["fair"],
               p=c["p"], edge=c["edge"], green=list(c["green"]), opposing=list(c["opposing"]),
               applicable=list(c["applicable"]), why_rejected=why_rejected(c))
    if "groups" in c:
        out.update(groups=dict(c["groups"]), green_groups=list(c["green_groups"]))
    if c.get("ev_gate") is not None:
        out.update(c=c["c"], ev=c["ev"], ev_gate=c["ev_gate"])
    if "w" in c:
        out.update(p_vote=c["p_vote"], edge_vote=c["edge_vote"], w=c["w"], shrink_class=c["shrink_class"])
    return out


# ── ranking + slips (§9.3-§10) ───────────────────────────────────────────────
def k_f(rec: dict, c: dict, cfg: dict) -> tuple:
    """Cross-fixture key, compared descending (§9.3); reference = ``rk``."""
    g, _, _, share = counts(c)
    edge, p = c.get("edge_vote", c["edge"]), c.get("p_vote", c["p"])      # §17.1 vote probability
    if cfg["rank_reference"]:
        return (g, share, edge, p)
    lab = rec["labels"]
    prio = 2 if lab["goal_rich"] else (1 if lab["senior"] else 0)
    return (g, share, prio, edge, p, rec["dq"]["score"])


def _rank(items: list[tuple[dict, dict]], cfg: dict) -> list[tuple[dict, dict]]:
    # sorted(reverse=True) is stable: equal keys keep sidecar order (§9.3).
    return sorted(items, key=lambda rc: k_f(rc[0], rc[1], cfg), reverse=True)


_GOAL_MARKET = re.compile(r"^(ou_o|tth_o|tta_o)|^bhu15_no$")


def is_goal_market(market_id: str | None) -> bool:
    """§17.3 goal market (owner 2026-10-12): Over/Under Over lines, team-total Overs (Goal Bounds
    bookings ride these rows) and Both Halves Under 1.5 - No."""
    return bool(market_id and _GOAL_MARKET.search(market_id))


def cap_walk(ranked: list[tuple[dict, dict]], limit: int | None, cfg: dict) -> list[tuple[dict, dict]]:
    """Walk the ranked legs up to ``limit``; ``max_same_market_per_slip`` per cap type, except goal
    markets when ``caps.goal_markets_uncapped`` (normative, §17.3)."""
    out, counts = [], {}
    cap = _CAPS["max_same_market_per_slip"]
    for rec, c in ranked:
        if limit is not None and len(out) >= limit:
            break
        t = c["cap_type"]
        exempt = cfg.get("goal_uncapped") and is_goal_market(c.get("market_id"))
        if cfg["type_caps"] and not exempt and counts.get(t, 0) >= cap:
            continue
        counts[t] = counts.get(t, 0) + 1
        out.append((rec, c))
    return out


def build_slips(records: list[dict], cfg: dict) -> dict:
    """Pre-reprice slip memberships (eventIds in slip order). Booking safety
    (§10.7) runs at booking time, outside the analysis engine."""
    strong = _rank([(r, r["pick"]) for r in records if r["pick"] and r["pick"]["tier"] == "STRONG"], cfg)
    supp = _rank([(r, r["pick"]) for r in records if r["pick"] and r["pick"]["tier"] == "SUPPORTED"], cfg)
    mx = _CAPS["max_picks"]
    bk = _P["slips"]["bankers"]
    bank = [(r, c) for r, c in strong if c["p"] >= bk["p_min"] and counts(c)[0] == counts(c)[1]
            and (r["labels"]["senior"] or not bk["senior_only"]) and c["odds"] <= bk["odds_max"]]
    bank = sorted(bank, key=lambda rc: (counts(rc[1])[0], rc[1].get("p_vote", rc[1]["p"])), reverse=True)
    goals = []
    for r in records:
        gc = [c for c in r.get("_cands") or [] if c["selectable"] and not c["restricted"] and c["cls"] == "G"
              and is_strong(c)]
        b = best_of(gc)
        if b is not None:
            goals.append((r, b))
    goals = _rank(goals, cfg)
    acca_pool = strong + (supp if cfg["supported_fill"] else [])
    lim = slip_limits(cfg)
    slips = {
        "BANKERS": cap_walk(bank, bk["max_legs"], cfg),
        "GOALS": cap_walk(goals, lim["GOALS"], cfg),
        "GOALRICH": cap_walk([rc for rc in strong if rc[0]["labels"]["goal_rich"]], lim["GOALRICH"], cfg),
        "ACCA39": cap_walk(acca_pool, mx, cfg),
        "FULL": cap_walk(strong, None, cfg),
    }
    return {k: [dict(eventId=r["eventId"], type_key=c["type_key"], tier=c.get("tier") or "STRONG",
                     odds=c["odds"]) for r, c in v] for k, v in slips.items()}, strong, supp


def slip_limits(cfg_or_slips17: dict | bool) -> dict:
    """Leg limit per slip kind (None = unlimited). §17.3 (normative): GOALS and
    GOALRICH at ``slips.goals/goalrich.max_legs`` (39 = the booking-code limit,
    owner 2026-10-12); reference: ``caps.max_picks``."""
    s17 = cfg_or_slips17["slips17"] if isinstance(cfg_or_slips17, dict) else bool(cfg_or_slips17)
    mx = _CAPS["max_picks"]
    sl = _P["slips"]
    return {"BANKERS": sl["bankers"]["max_legs"],
            "GOALS": sl["goals"]["max_legs"] if s17 else mx,
            "GOALRICH": sl["goalrich"]["max_legs"] if s17 else mx,
            "ACCA39": mx, "FULL": None}


#: §17.3 slips that are reported but booked only on request (ORACLE_BOOK_LONG_SHOTS=on).
LONG_SHOT_SLIPS = ("ACCA39", "FULL")


def _leg_cand(rec: dict, type_key: str) -> dict | None:
    """The record's candidate a slip leg is booked on: the pick when its type
    matches (a GOALS leg may be a different candidate of the same fixture)."""
    pk = rec.get("pick")
    if pk and pk.get("type_key") == type_key:
        return pk
    return next((c for c in rec.get("candidates") or [] if c.get("type_key") == type_key), None)


def slips_meta(slips: dict, records: list[dict]) -> dict:
    """§17.3 ``{KIND: {max_legs, optional_long_shot, book_by_default, n_legs,
    odds_total, fair_joint, p_joint}}``: market-fair chance ``prod fair``, model
    chance ``prod p_val`` (the record's ``p``), total odds ``prod odds``; the
    three are None for an empty slip. Sibling of ``slips`` so the leg lists keep
    their shape."""
    by = {r["eventId"]: r for r in records}
    lim = slip_limits(True)
    ls = _P["slips"]["long_shots"]
    out = {}
    for kind, legs in slips.items():
        fj = pj = ot = 1.0
        for leg in legs:
            c = _leg_cand(by[leg["eventId"]], leg["type_key"])
            fj *= c["fair"]
            pj *= c["p"]
            ot *= leg["odds"]
        long_shot = kind in LONG_SHOT_SLIPS
        out[kind] = dict(max_legs=lim.get(kind), optional_long_shot=long_shot,
                         book_by_default=bool(ls["book_by_default"]) if long_shot else True,
                         n_legs=len(legs), odds_total=ot if legs else None,
                         fair_joint=fj if legs else None, p_joint=pj if legs else None)
    return out


# ── candidate record (§12) ───────────────────────────────────────────────────
def _vote(c: dict, k: str) -> str:
    if k not in c["applicable"]:
        return "display"                       # §16.2 / §16.8 display-only family
    return "green" if k in c["green"] else ("opposing" if k in c["opposing"] else "neutral")


def _cand_record(c: dict) -> dict:
    """§12 candidate record + the §16.10 learning fields (per-family p_raw,
    combined p, Shin fair + fair_prop, c, class, book_as)."""
    per = {k: dict(p_raw=c["per_raw"][k], p_q3=c["per_q3"][k], p_debiased=c["per"][k], vote=_vote(c, k))
           for k in c["per"]}
    out = dict(market_id=c["market_id"], cat=c["cat"], side=c["side"], type_key=c["type_key"],
               cap_type=c["cap_type"], cls=c["cls"], recal_class=c.get("recal_class"),
               market_name=c["market_name"], specifier=c["specifier"],
               selection_desc=c["selection_desc"], book_as=c["book_as"], odds=c["odds"], fair=c["fair"],
               fair_prop=c.get("fair_prop"), fair_method=c["fair_method"], p_raw=c["p_raw"],
               offset=c["offset"], recal=c.get("recal"), p=c["p"], push=c["push"],
               edge=c["edge"], ev=c["ev"], c=c.get("c"), ev_gate=c.get("ev_gate"), per_family=per,
               green=list(c["green"]), opposing=list(c["opposing"]), applicable=list(c["applicable"]),
               share=c["share"],
               selectable=c["selectable"], restricted=c["restricted"], ah_blocked=bool(c.get("ah_blocked")),
               contract_market_type=contract_market_type(c),
               ah=(dict(ladder_key=c["src_key"], side=c["ah_side"], handicap=c["ah_line"],
                        label=f"Asian Handicap {c['side']}") if c["cat"] == "Asian Handicap" else None))
    if "groups" in c:
        out.update(groups=dict(c["groups"]), green_groups=list(c["green_groups"]),
                   opposing_groups=list(c["opposing_groups"]), group_share=c["group_share"])
    if "w" in c:                                # §17.1: p / edge above are the VALUE probability p_val
        out.update(p_vote=c["p_vote"], edge_vote=c["edge_vote"], w=c["w"], shrink_class=c["shrink_class"])
    return out


# ── the run ──────────────────────────────────────────────────────────────────
def run_method(events: list[dict], now: datetime, *, profile: str = "normative",
               banned: Iterable[Any] = (), method_state: Any = _DEFAULT_STATE,
               method_state_sha256: str | None = None) -> dict:
    """The whole method over one sidecar. No wall clock; the only I/O is the
    §16.9 learned-state read when ``method_state`` is not passed.

    ``method_state``: the parsed ``contract/method_state.json`` (None = absent
    -> interim behaviour); omitted -> read from ``METHOD_STATE_PATH``. The
    reference profile never reads it.

    Returns the §12 envelope: ``METHOD_VERSION``, ``NOW``, ``profile``,
    ``calibration``, ``offsets``, ``recalibration``, ``benter``,
    ``method_state_sha256``, ``census``, ``slips``, ``records`` (one per
    sidecar event, sidecar order)."""
    cfg = _profile_cfg(profile)
    if cfg["reference"]:
        state, state_sha = None, None
    elif method_state is _DEFAULT_STATE:
        state, state_sha = load_method_state()
    else:
        state, state_sha = method_state, method_state_sha256
    display_only = set(cfg["display_only"])
    if not cfg["reference"] and h2h_dropped(state):
        display_only.add(SF.H2H)
    display_only = frozenset(display_only)
    now = now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)
    banned_ids = {str(b.get("eventId") if isinstance(b, dict) else b) for b in banned}
    group = cfg["league_mu_group"]
    mus, gmu, nsamp = SF.league_mu(events, group)
    tier_b = {} if cfg["goal_rich_tokens"] else _tier_b_leagues(events)
    cutoff = now + timedelta(minutes=_P["kickoff"]["analysis_min_minutes"])

    records: list[dict] = []
    pre: list[tuple[dict, dict, dict]] = []      # (record, event, families)
    for ev in events:
        key = SF.league_key(ev, group)
        mu = mus.get(key, gmu) if key is not None else gmu
        rec = dict(method_version=METHOD_VERSION, eventId=str(ev.get("eventId")), home=ev.get("home"),
                   away=ev.get("away"), league=ev.get("league"), leagueId=ev.get("leagueId"),
                   kickoff_utc=ev.get("kickoff_utc"), labels=labels_for(ev, cfg, tier_b),
                   status="NO_BET", mu_league=float(mu), gmu=gmu, fh_share=None, calibration=None,
                   families={}, dq=None, pick=None, no_bet=None, candidates=[])
        records.append(rec)
        ko = _parse_utc(ev.get("kickoff_utc"))
        if rec["eventId"] in banned_ids:
            rec["no_bet"] = dict(reason="BETTING_CLOSED", detail="banned by owner", closest_candidate=None)
            continue
        if ko is None or ko <= cutoff:
            rec["no_bet"] = dict(reason="BETTING_CLOSED",
                                 detail="kickoff unparseable" if ko is None else
                                 f"kickoff within {_P['kickoff']['analysis_min_minutes']} min of NOW or started",
                                 closest_candidate=None)
            continue
        fams, why_not = SF.build_families(ev, mu, now, h2h_fix=cfg["h2h_fix"])
        rec["dq"] = dq_of(ev, fams, key is not None and key in nsamp)
        if SF.SEASON not in fams or SF.RECENT not in fams:
            rec["no_bet"] = dict(reason="INSUFFICIENT_DATA",
                                 detail="; ".join(f"{k}: {v}" for k, v in why_not.items()
                                                  if k in (SF.SEASON, SF.RECENT)),
                                 closest_candidate=None)
            rec["families"] = _fam_view(fams, why_not)
            continue
        rec["_why_not"] = why_not
        pre.append((rec, ev, fams))

    # §6.2-§6.4 calibration over the analysed fixtures (Context not built yet;
    # display-only families never enter a combined p, so not the targets either).
    targets = []
    for rec, ev, fams in pre:
        t = SC.target_row(ev)
        if t is not None:
            fm = {k: v for k, v in fams.items() if k not in display_only}
            targets.append((fm, *t, SF.fh_share(ev)))
    cal = SC.calibrate(targets, coherent=cfg["coherent"])
    if cal["H"] is None:      # empty target set: identity scaling, stated (spec is silent)
        cal.update(H=1.0, rho=_P["calibration"]["rho_grid"][0], S=1.0, note="no calibration targets; identity")
    for rec, ev, fams in pre:
        SC.apply_calibration(fams, cal)
        if cfg["context"]:
            ctx = SF.fam_context(ev, fams.get(SF.SEASON))
            if ctx:
                fams[SF.CONTEXT] = ctx
            else:
                rec["_why_not"][SF.CONTEXT] = "no rest / availability signal, or the two disagree"

    # §4 scoring (raw) for every analysed fixture.
    all_cands: list[dict] = []
    for rec, ev, fams in pre:
        sh = SF.fh_share(ev)
        rec["fh_share"] = sh
        grids = {k: MS.family_grids(v["lh"], v["la"], cal["rho"], sh, coherent=cfg["coherent"])
                 for k, v in fams.items()}
        cands = MS.score_fixture(ev, fams, grids, reference=cfg["reference"], devig=cfg["devig"],
                                 display_only=display_only)
        proof = MS.ah_sign_proof(ev)
        rec["ah_sign_proof"] = proof
        for c in cands:
            c["restricted"] = bool(c.get("restricted")) or is_restricted(c["cat"], c["side"])
            if c["cat"] == "Asian Handicap":
                c["ah_blocked"] = not (proof["label_ok"] and proof["monotone_ok"])
        rec["_cands"] = cands
        all_cands.extend(cands)

    # §6.5 de-bias (reference) or §16.4 logit recalibration (normative), §7 /
    # §16.3 votes, §16.6 Benter gate probability + EV gate.
    offsets = SC.debias_offsets(all_cands)
    recal = SC.fit_recalibration(all_cands, state) if cfg["recal"] == "logit" else None
    benter = benter_params(state) if cfg["benter"] else None
    shrink = shrink_weights(state) if cfg["shrink"] else None
    for c in all_cands:
        o = offsets[c["type_key"]]
        c["selectable"] = o["selectable"]
        if recal is not None:
            SC.apply_recalibration(c, recal[c["recal_class"]])
        else:
            SC.apply_debias(c, o["offset"])
        votes(c, groups=cfg["groups"])
        # §17.1: p_vote (flags, groups, veto, rank) = the §16.4 recalibrated p;
        # p_val (edge, p_min, c, EV, EV_gate, stakes, slips) = p_raw shrunk toward fair.
        c["p_vote"], c["edge_vote"] = c["p"], c["edge"]
        if shrink is not None:
            k = shrink_class(c, cfg["ah_class"])
            c["shrink_class"], c["w"] = k, shrink[k]["w_used"]
            c["p"] = SC.shrink_to_market(c["p_raw"], c["fair"], c["w"])
            c["edge"] = c["p"] - c["fair"]
        c["ev"] = c["p"] * (1 - c["push"]) * c["odds"] + c["push"] - 1
        c["c"] = c["ev_gate"] = None
        if benter is not None:
            c["c"] = benter_c(c["p"], c["fair"], benter["alpha"], benter["beta"])
        if cfg["ev_gate"]:
            cc = c["c"] if c["c"] is not None else c["p"]
            c["ev_gate"] = cc * (1 - c["push"]) * c["book_as"]["odds"] + c["push"] - 1

    census = {"events": len(events), "BETTING_CLOSED": 0, "INSUFFICIENT_DATA": 0, "analysed": len(pre),
              "STRONG": 0, "SUPPORTED": 0, "NO_BET": 0, "no_bet_reasons": {}, "closest_headline": {},
              "pivots": 0}
    for rec, ev, fams in pre:
        ch = choose(rec["_cands"], cfg)
        rec["families"] = _fam_view(fams, rec.pop("_why_not"))
        rec["calibration"] = dict(H=cal["H"], rho=cal["rho"], S=cal["S"], target_n=cal["target_n"])
        if ch["pick"] is not None:
            c = ch["pick"]
            c["tier"] = ch["tier"]
            c["_pivot"] = ch["pivot"]
            rec["status"] = "PICK"
            rec["pick"] = dict(_cand_record(c), tier=ch["tier"], pivot=ch["pivot"])
            rec["_pick_cand"] = c
            census[ch["tier"]] += 1
            census["pivots"] += int(ch["pivot"] is not None)
        else:
            rec["no_bet"] = dict(reason=ch["reason"], detail=ch["detail"], closest_candidate=ch["closest"])
            census["NO_BET"] += 1
            census["no_bet_reasons"][ch["reason"]] = census["no_bet_reasons"].get(ch["reason"], 0) + 1
            head = (ch["closest"]["why_rejected"][0].split("(")[0] if ch["closest"] and ch["closest"]["why_rejected"]
                    else "NONE")
            census["closest_headline"][head] = census["closest_headline"].get(head, 0) + 1
        rec["candidates"] = [_cand_record(c) for c in rec["_cands"]]
    for rec in records:
        if rec["no_bet"] and rec["no_bet"]["reason"] in ("BETTING_CLOSED", "INSUFFICIENT_DATA"):
            census[rec["no_bet"]["reason"]] += 1

    # §9-§10: rank + slips (pre-reprice).
    for rec in records:
        if rec.get("_pick_cand") is not None:
            rec["pick"] = rec["_pick_cand"]          # temporarily the live candidate for ranking
    slips, strong, supp = build_slips(records, cfg)
    pos = {id(r): i + 1 for i, (r, _) in enumerate(strong + supp)}
    memberships: dict[str, list[str]] = {}
    for name, legs in slips.items():
        for leg in legs:
            memberships.setdefault(leg["eventId"], []).append(name)
    for rec in records:
        c = rec.pop("_pick_cand", None)
        rec.pop("_cands", None)
        if c is None:
            continue
        rec["pick"] = dict(_cand_record(c), eventId=rec["eventId"], tier=c["tier"], pivot=rec_pivot(rec, c),
                           rank=dict(key=list(k_f(rec, c, cfg)), position=pos.get(id(rec))),
                           slips=memberships.get(rec["eventId"], []),
                           booking=dict(live_odds=None, bound_market=None, bound_selection=None, dropped_from=[]))
    offsets_out = {k: dict(offset=v["offset"] if recal is None else None, n=v["n"], selectable=v["selectable"])
                   for k, v in offsets.items()}
    out = dict(METHOD_VERSION=METHOD_VERSION, NOW=now.isoformat().replace("+00:00", "Z"), profile=profile,
                league_mu_group=group, gmu=gmu,
                calibration=dict(H=cal["H"], rho=cal["rho"], S=cal["S"], target_n=cal["target_n"],
                                 market_means=cal.get("market_means"), model_means=cal.get("model_means")),
                offsets=offsets_out, recalibration=recal, benter=benter,
                method_state_sha256=state_sha,
                method=dict(devig=cfg["devig"], halves_coherent=cfg["coherent"], evidence_groups=cfg["groups"],
                            ev_gate=cfg["ev_gate"], h2h_fix=cfg["h2h_fix"], display_only=sorted(display_only),
                            recalibration=cfg["recal"]),
                census=census, slips=slips, records=records)
    if shrink is not None:                       # §17 stamps (normative only; reference envelope unchanged)
        out["shrink"] = shrink
        out["method"].update(shrink_to_market=True, ah_class=cfg["ah_class"])
    if cfg["slips17"]:
        out["slips_meta"] = slips_meta(slips, records)
    return out


def rec_pivot(rec: dict, c: dict) -> dict | None:
    return c.get("_pivot")


def _fam_view(fams: dict, why_not: dict) -> dict:
    out = {}
    for k in SF.FAMILY_ORDER:
        if k in fams:
            v = fams[k]
            out[k] = dict(applicable=True, lh=v["lh"], la=v["la"], w=v["w"], n=v["n"], reason_if_not=None)
        elif k in why_not:
            out[k] = dict(applicable=False, lh=None, la=None, w=None, n=None, reason_if_not=why_not[k])
    return out


# ── adapter for run.py (directive branch) ────────────────────────────────────
def _contract_row(rec: dict, track: str) -> dict:
    """A ``selection._contract_row``-shaped row for ``report.rows_from_selection``."""
    pk = rec["pick"]
    kelly = push_aware_kelly(pk["p"] * (1 - pk["push"]), pk["push"], pk["odds"])
    stake = display_stake(pk["p"], pk["push"], pk["odds"], track, pk["pivot"] is not None)
    return {
        "fixture_id": rec["eventId"], "market_type": pk["contract_market_type"],
        # "Over/Under Over 2.5" would read as an Under row to the audit's label
        # scan, so the full-time total is labelled by its side alone.
        "label": pk["side"] if pk["cat"] == "Over/Under" else f"{pk['cat']} {pk['side']}",
        "odds": pk["odds"], "p_ship": pk["p"], "p_blend": pk["p"], "q_fair": pk["fair"], "p_push": pk["push"],
        "edge": pk["edge"], "ev_ship": pk["ev"], "ev_used": pk["ev"], "margin": None,
        "dqs": rec["dq"]["score"] if rec.get("dq") else None, "kickoff_utc": rec["kickoff_utc"],
        "c": len(pk["green"]), "x": len(pk["opposing"]), "is_under": False,
        "is_pivot": pk["pivot"] is not None, "gate_reasons": [], "track": track, "tier": pk["tier"],
        "stake_pct": stake, "kelly_fraction": kelly, "side": pk["side"],
        "home": rec["home"], "away": rec["away"], "league": rec["league"],
        "method": dict(type_key=pk["type_key"], green=pk["green"], opposing=pk["opposing"],
                       applicable=pk["applicable"], rank=pk["rank"], slips=pk["slips"], pivot=pk["pivot"],
                       book_as=pk["book_as"], method_version=METHOD_VERSION,
                       **({"p_vote": pk["p_vote"], "p_val": pk["p"], "w": pk["w"], "shrink_class": pk["shrink_class"]}
                          if "w" in pk else {})),
    }


#: Display-only stake (the method has no staking rule and gates nothing on it):
#: the slate schema's conventions (contract/slate.schema.json ``stakePct``):
#: Supported 0%, pivot 0.25%, Banker flat 0.5%, Value half-Kelly (5% Kelly cap)
#: shown at most 2%.
_P_STAKE_CAP_PCT = 2.0


def display_stake(p: float, push: float, odds: float, track: str, is_pivot: bool) -> float:
    if track == "supported":
        return 0.0
    if is_pivot:
        return 0.25
    if track == "banker":
        return 0.5
    kelly = push_aware_kelly(p * (1 - push), push, odds)
    return min(_P_STAKE_CAP_PCT, 100.0 * min(KELLY_CAP, KELLY_MULTIPLIER * kelly))


def select_board(result: dict) -> dict:
    """``run_method`` result -> the ``select_board`` shape run.py consumes
    (``status``/``reason``/``rows``/``supported``/``dropped``/``census``/``no_bet``).
    ``rows`` = the STRONG legs of the 39-acca (track ``banker`` when also on the
    Bankers slip, else ``value``); ``supported`` = its SUPPORTED filler legs."""
    by_id = {r["eventId"]: r for r in result["records"]}
    bankers = {leg["eventId"] for leg in result["slips"]["BANKERS"]}
    rows, supported = [], []
    for leg in result["slips"]["ACCA39"]:
        rec = by_id[leg["eventId"]]
        if rec["pick"]["tier"] == "STRONG":
            rows.append(_contract_row(rec, "banker" if rec["eventId"] in bankers else "value"))
        else:
            supported.append(_contract_row(rec, "supported"))
    in_acca = {leg["eventId"] for leg in result["slips"]["ACCA39"]}
    dropped = [{"fixture_id": r["eventId"], "label": f"{r['pick']['cat']} {r['pick']['side']}",
                "reason": "slate_full", "detail": "39-acca ceiling or type cap (a ceiling, never a quota)"}
               for r in result["records"] if r["pick"] and r["eventId"] not in in_acca]
    no_bet = [{"fixture_id": r["eventId"], "fixture": f"{r['home']} v {r['away']}",
               "kickoff_utc": r["kickoff_utc"], "league": r["league"], "reason": r["no_bet"]["reason"],
               "detail": r["no_bet"]["detail"], "closest_candidate": r["no_bet"]["closest_candidate"]}
              for r in result["records"] if r["no_bet"]]
    cen = result["census"]
    census = {"analysed": cen["analysed"], "strong": cen["STRONG"], "supported": cen["SUPPORTED"],
              "rows": len(rows), "supported_rows": len(supported), "pivots": cen["pivots"],
              "no_bet": dict(sorted(cen["no_bet_reasons"].items())), "gated": {}}
    if rows:
        return {"status": "OK", "reason": None, "rows": rows, "supported": supported, "dropped": dropped,
                "census": census, "no_bet": no_bet}
    reasons = cen["no_bet_reasons"]
    reason = ("no fixtures analysed" if not cen["analysed"] else
              "no STRONG pick on any fixture" + (f" ({', '.join(f'{k}={v}' for k, v in sorted(reasons.items()))})"
                                                 if reasons else ""))
    return {"status": "NO_BET", "reason": reason, "rows": [], "supported": supported, "dropped": dropped,
            "census": census, "no_bet": no_bet}


__all__ = ["PROFILES", "CEILING", "NO_BET_REASONS", "LEGACY_REASON_MAP", "is_restricted", "run_method",
           "select_board", "choose", "why_rejected", "k_m", "k_f", "best_of", "is_strong", "is_supported",
           "cap_walk", "contract_market_type", "group_votes", "counts", "benter_c", "benter_params",
           "h2h_dropped", "load_method_state", "GROUPS", "METHOD_STATE_PATH", "shrink_weights",
           "shrink_class", "slip_limits", "slips_meta", "LONG_SHOT_SLIPS", "is_goal_market"]
