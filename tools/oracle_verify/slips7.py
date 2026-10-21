"""§23.5 (METHOD_VERSION 2026-10-15.1): the seven booking slips.

Independent re-derivation from contract/method_params.json (`slips` = the seven block,
renamed from `slips7` in 2026-10-15.1; `allowed_markets`, `senior`, `kickoff`) only. Never imports
tools/oracle_engine (D20).

Kinds, labels, maximums (never quotas), one leg per fixture per slip, no
per-market-type cap, no backfill. A fixture may appear in several slips with
different markets.
"""

from __future__ import annotations

import re

from . import market_promotion as MPro
from . import selection_score as SSel
from .data import parse_iso

ORDER = ("ELITE_BANKERS", "TOP39", "BTTS_GG", "GOALS_ONLY", "CORNERS_OVER", "MORNING_KO", "EVENING_KO",
        "HALVES", "DEFENCE", "RESULTS", "SPECIALS", "XG_BACKED")

#: §23.13 (WS9-G) themed-slip membership. Shadow markets never qualify for a
#: real slip; the members below gate WHO could join once live.
_HALVES_IDS = frozenset(("weh_h", "weh_a", "bhu15_no", "fh_o05"))
_HALVES_PREFIXES = ("ou_1h", "tth_1h", "tta_1h", "ou_2h", "tth_2h", "tta_2h",
                    "bh_o", "bh_u", "wtn_both", "wbh_", "hsh_", "btts_1h", "btts_2h")
_DEFENCE_IDS = frozenset(("btts_no", "cs_h", "cs_a", "wtn_h", "wtn_a"))
_DEFENCE_PREFIXES = ("ou_u", "tth_u", "tta_u")
_RESULTS_IDS = frozenset(("x12_h", "x12_a", "dnb_h", "dnb_a", "dc_1x", "dc_x2", "dc_12"))
_SPECIALS_PREFIXES = ("cor_t_u", "cor_h_u", "cor_a_u", "cor_hcp", "cor_1x2", "cor_1h",
                      "cards_", "offsides_", "fouls_", "shots_", "sot_", "points_")


def _status_from(blk, market_id):
    """Contract status for one market id, exact key first then the longest
    matching family prefix (``cards_ou_o25`` -> ``cards``, ``cor_t_o95`` ->
    ``cor_t_o``). ``None`` when no key matches."""
    if not market_id or not isinstance(blk, dict):
        return None
    exact = blk.get(market_id)
    if isinstance(exact, dict) and exact.get("status") in ("live", "shadow", "excluded"):
        return exact["status"]
    best_len, best = -1, None
    for key, cfg in blk.items():
        if str(key).startswith("_") or not isinstance(cfg, dict):
            continue
        st = cfg.get("status")
        if st not in ("live", "shadow", "excluded"):
            continue
        if market_id.startswith(key) and len(key) > best_len:
            best_len, best = len(key), st
    return best


def _allowed_ok(market_id, P) -> bool:
    """True for an explicit ``allowed_markets.ids`` entry, an admitted dynamic
    prefix (owner activation 2026-10-21), or the verifier's own AH spelling."""
    AM = P.get("allowed_markets") or {}
    mid = market_id or ""
    if mid in (AM.get("ids") or []):
        return True
    if mid.startswith(("ah_home_", "ah_away_")):
        return True
    return any(mid.startswith(p) for p in (AM.get("prefixes") or []) if p)


def _market_status(P, market_id):
    """§23.13 rollout status of one market id (pre-WS9 ids default live)."""
    try:
        blk = MPro.apply(P, P.get("markets") or {})   # §23.13 auto-promotion overlay (fail safe)
    except (AttributeError, TypeError):
        blk = {}
    st = _status_from(blk, market_id)
    if st is not None:
        if st == "live" and not _allowed_ok(market_id, P) and not _corner_ok(market_id, P):
            return "shadow"
        return st
    AM = P.get("allowed_markets") or {}
    if _allowed_ok(market_id, P):
        return "live"
    if any((market_id or "").startswith(p) for p in (AM.get("corner_prefixes") or [])):
        return "live"
    # Fail closed: an id the contract does not know can never enter a real slip.
    return "shadow"


def market_is_live(P, market_id) -> bool:
    """§23.13: True when a market may enter real slips (status live)."""
    return _market_status(P, market_id) == "live"


def kinds(P) -> tuple:
    S = P.get("slips") or {}
    return tuple(S.get("kinds") or ORDER)


#: §23.13/§23.14 slip kinds this module can actually rank. Slip 12 `XG_BACKED`
#: (owner 2026-10-21: shown on the board, never booked) is MODELLED here too —
#: `xg_backed()` mirrors the engine's presence rule, so the slip is verified
#: rather than soft-skipped. An unmodelled kind is skipped and reported as
#: `unmodelled_slips` instead of crashing `derive()`, so a future contract
#: addition can never take the verifier down again.
MODELLED_KINDS = frozenset({
    "ELITE_BANKERS", "TOP39", "BTTS_GG", "GOALS_ONLY", "CORNERS_OVER",
    "HALVES", "DEFENCE", "RESULTS", "SPECIALS", "MORNING_KO", "EVENING_KO",
    "XG_BACKED",
})


def is_modelled(kind) -> bool:
    return kind in MODELLED_KINDS


def labels(P) -> dict:
    return dict((P.get("slips") or {}).get("labels") or {})


def max_legs(P, kind) -> int:
    S = P.get("slips") or {}
    try:
        return int((S.get("max_legs") or {})[kind])
    except (TypeError, ValueError, KeyError):
        return int(P["caps"]["max_picks"])


def _tier_rank(c) -> int:
    return 2 if c.get("strong") else (1 if c.get("supported") else 0)


def rank_key(r, c, P=None) -> tuple:
    """§7.3 R (ascending sort key): most flags, then edge.

    (−tier, −|green|, −share, −g, −p_vote, −priority, −DQ, eventId, canonical_index).
    g = edge_vote = p_vote − fair. canonical_index = position in the fixture's
    candidate list (goal rows in universe order, then corner rows in §20.4 order).

    §23.14 (WS10): with ``P`` and ``selection.mode == "two_objective"`` the leg
    key is ``p_sel × r_m`` (``selection_score.slip_key``), with the same tail.
    """
    if P is not None and SSel.two_objective(P):
        return SSel.slip_key(P, r, c)
    vg, va = c.get("vg", 0), max(c.get("va", 0), 1)
    dq = r.get("dq") if isinstance(r.get("dq"), dict) else None
    dqv = (dq or {}).get("score", 0.0)
    try:
        dqv = float(dqv)
    except (TypeError, ValueError):
        dqv = 0.0
    g = c.get("edge_vote", c.get("edge", 0.0))
    pv = c.get("p_vote", c.get("p", 0.0))
    # §23.15: an Under 3.5 / 4.5 leg ranks at gates.under_gap_max (g = cap,
    # p_vote = fair + cap) when its gap exceeds the cap; no goal-rich priority.
    if c.get("market_id") in SSel.UNDER_RANK_IDS:
        cap = _under_gap_max(P)
        if cap is not None and g is not None and g > cap and c.get("fair") is not None:
            g = cap
            pv = float(c["fair"]) + cap
    return (-_tier_rank(c), -vg, -(vg / va), -g, -pv, -SSel.leg_priority(r, c),
            -dqv, str(r.get("eventId")), c.get("order", 0))


_DEFAULT_P = None


def _under_gap_max(P):
    """gates.under_gap_max of ``P`` (the contract file when P is None), or None."""
    global _DEFAULT_P
    if P is None:
        if _DEFAULT_P is None:
            from .data import load_params
            _DEFAULT_P = load_params()
        P = _DEFAULT_P
    v = (P.get("gates") or {}).get("under_gap_max")
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def km_seven(c) -> tuple:
    """Live k_m: the first five components of R, descending (no odds anywhere)."""
    vg, va = c.get("vg", 0), max(c.get("va", 0), 1)
    g = c.get("edge_vote", c.get("edge", 0.0))
    return (_tier_rank(c), vg, vg / va, g, c.get("p_vote", c.get("p", 0.0)))


def kickoff_hm(ev):
    """Minutes after 00:00 UTC of the kickoff (time of day), or None."""
    try:
        t = parse_iso(ev.get("kickoff_utc"))
    except (TypeError, ValueError, AttributeError):
        return None
    return t.hour * 60 + t.minute + t.second / 60


def _hm(s):
    h, m = str(s).split(":")
    return int(h) * 60 + int(m)


def is_thin(ev, P) -> bool:
    """Senior check from P.senior (widened 2026-10-15 regexes, not hard copies)."""
    try:
        if re.search(P["senior"]["non_senior_league_pattern"], ev.get("league") or "", re.IGNORECASE):
            return True
    except re.error:
        pass
    try:
        pat = P["senior"]["non_senior_team_pattern"]
        if re.search(pat, ev.get("home") or "", re.IGNORECASE) or \
                re.search(pat, ev.get("away") or "", re.IGNORECASE):
            return True
    except (re.error, KeyError, TypeError):
        pass
    return False


def is_cup(league, P) -> bool:
    try:
        return bool(re.search((P.get("senior") or {}).get("cup_pattern", "cup"),
                              league or "", re.IGNORECASE))
    except re.error:
        return False


def _corner_ok(market_id, P) -> bool:
    pfx = ((P.get("allowed_markets") or {}).get("corner_prefixes") or [])
    return any((market_id or "").startswith(p) for p in pfx)


def is_eligible(c, r, P) -> bool:
    """§7.1 eligibility mirror over derive-computed flags (no re-scoring).

    ALL must hold: allowed market; odds > 1.0, fair > 0; floor_ok; |g| ≤ veto,
    g ≥ edge_min, p_vote ≥ p_min; STRONG or SUPPORTED (0 opposing); goal ids:
    sop_ok and team_gate_ok; corner ids: corners-eligible, game_state_ok;
    direction_ok; analyst action != VETO.
    """
    G_ = P["gates"]
    mid = c.get("market_id")
    if not _allowed_ok(mid, P) and not _corner_ok(mid, P):
        return False
    if not market_is_live(P, mid):
        return False
    # [2026-10-21 parity] the three §7.1 clauses the mirror was missing, in the
    # engine's order (directive_select.py:455 track=="shadow", :462 restricted,
    # :466 selectable is False). Without them the verifier's pool kept candidates
    # the engine refuses, and its pick could be a market the engine never offers:
    # `Home To Win Either Half Yes` on sr:match:74165966 (n=14 < debias_min_n 15,
    # so the engine stamps selectable False) is the live example — the verifier
    # picked it while the engine picked Away O/U Under 1.5.
    if c.get("track") == "shadow":
        return False
    if c.get("restricted"):
        return False
    if c.get("selectable") is False:
        return False
    o, fair = c.get("odds"), c.get("fair")
    if o is None or not o > 1.0 or fair is None or not fair > 0:
        return False
    if not c.get("floor_ok", True):
        return False
    g = c.get("edge_vote", c.get("edge"))
    pv = c.get("p_vote", c.get("p"))
    if g is None or abs(g) > G_["veto_abs_gap"] or g < G_["edge_min"]:
        return False
    if pv is None or pv < G_["p_min"]:
        return False
    if not (c.get("strong") or c.get("supported")):
        return False
    if _corner_ok(mid, P):
        if not c.get("corners_eligible", True):
            return False
        if not c.get("game_state_ok", True):
            return False
    else:
        if not c.get("sop_ok", True):
            return False
        if not c.get("team_gate_ok", True):
            return False
    if not c.get("direction_ok", True):
        return False
    an = c.get("analyst") if isinstance(c.get("analyst"), dict) else {}
    if (an.get("action") or "KEEP") == "VETO":
        return False
    return True


def elite_exclusion(r, c, P):
    """Elite refusal reason (None = passes): thin / cup / DOWNGRADE / gates."""
    E = ((P.get("slips") or {}).get("elite") or {})
    ev = r.get("ev") if isinstance(r.get("ev"), dict) else {}
    league = ev.get("league") if ev else r.get("league")
    if E.get("exclude_thin", True) and (r.get("thin") or is_thin(ev if ev else {}, P)):
        return "THIN_FIXTURE"
    if E.get("exclude_cup", True) and (r.get("cup") or is_cup(league, P)):
        return "CUP_FIXTURE"
    an = c.get("analyst") if isinstance(c.get("analyst"), dict) else {}
    if E.get("exclude_downgraded", True) and (an.get("action") or "KEEP") == "DOWNGRADE":
        return "ANALYST_DOWNGRADE"
    try:
        p_min = float(E.get("p_vote_min", 0.70))
    except (TypeError, ValueError):
        p_min = 0.70
    try:
        g_min = float(E.get("g_min", 0.05))
    except (TypeError, ValueError):
        g_min = 0.05
    try:
        min_app = int(E.get("min_applicable", 2))
    except (TypeError, ValueError):
        min_app = 2
    g = c.get("edge_vote", c.get("edge"))
    # [2026-10-21 mode flip] the field is `p_vote_min` and the slip's description
    # reads "p_vote >= 0.70": the gate compares p_vote in BOTH modes. Reading p_sel
    # here empties the slip (p_sel sits below p_vote), so the verifier must not.
    pv = c.get("p_vote", c.get("p"))
    if not (c.get("vg", 0) == c.get("va", 0) and (c.get("va", 0) or 0) >= min_app
            and (c.get("vo", 1) or 0) == 0):
        return "ELITE_FLAGS"
    if pv is None or pv < p_min:
        return "ELITE_P"
    if g is None or g < g_min:
        return "ELITE_EDGE"
    return None


def _xg_side_real(side) -> bool:
    """Spec §2.6 from the raw sidecar payload: a non-empty ``src``, no proxy, and
    both ``xgf``/``xga`` present. Re-derived here so the verifier never reads the
    engine's own ``xg_backed`` flag (the two programs share no code)."""
    if not isinstance(side, dict) or not side.get("src"):
        return False
    if "proxy" in str(side["src"]).lower() or side.get("proxy") is True:
        return False
    try:
        return float(side.get("xgf")) is not None and float(side.get("xga")) is not None
    except (TypeError, ValueError):
        return False


def xg_backed(rec: dict) -> bool:
    """[2026-10-21] The XG_BACKED slip: the fixture carries an xG pair on BOTH
    sides, read from the sidecar's raw ``xg`` block.

    Owner ruling 2026-10-21 ("one more slip, made up of only fixture with xG data
    present") and PARITY with the engine (`directive_slips.xg_backed` →
    `source_families.xg_pair_present`): the test is PRESENCE — every tier the
    acquisition produced (understat, fotmob, gismo-proxy, google_ai) counts. It
    is deliberately NOT the real-only test `_xg_side_real` applies: the engine
    keeps proxy pairs on the slip, so a stricter verifier rule would report a
    SLIPS_MISMATCH against a board that is correct.

    `qualifies` had no branch for this kind after the params gained it (owner
    ruling: xG backed is shown on the board, never booked), so `build_seven`
    raised ``ValueError: XG_BACKED`` and crashed the whole verification — a
    board the engine had built correctly would ship UNVERIFIED. Every kind the
    params list must own a rule here."""
    try:
        x = (rec.get("ev") or {}).get("xg") or {}
    except AttributeError:
        return False
    for side in ("home", "away"):
        s = x.get(side)
        if not isinstance(s, dict):
            return False
        try:
            if float(s.get("xgf")) is None or float(s.get("xga")) is None:
                return False
        except (TypeError, ValueError):
            return False
    return True


def qualifies(kind, r, c, P, hm=None) -> bool:
    """Slip-specific rule on top of eligible (§7.5 table)."""
    S7 = P.get("slips") or {}
    AM = P.get("allowed_markets") or {}
    mid = c.get("market_id")
    if kind == "ELITE_BANKERS":
        return elite_exclusion(r, c, P) is None
    if kind == "TOP39":
        return True
    if kind == "BTTS_GG":
        if mid != "btts_yes":
            return False
        if ((S7.get("btts_gg") or {}).get("exclude_cup", False)) and r.get("cup"):
            return False
        return True
    if kind == "GOALS_ONLY":
        if mid not in (AM.get("goal_ids") or []):
            return False
        if ((S7.get("goals") or {}).get("exclude_cup", False)) and r.get("cup"):
            return False
        return True
    if kind == "CORNERS_OVER":
        return _corner_ok(mid, P)
    if kind == "HALVES":
        if not market_is_live(P, mid):
            return False
        return mid in _HALVES_IDS or (mid or "").startswith(_HALVES_PREFIXES)
    if kind == "DEFENCE":
        if not market_is_live(P, mid):
            return False
        return mid in _DEFENCE_IDS or (mid or "").startswith(_DEFENCE_PREFIXES)
    if kind == "RESULTS":
        if not market_is_live(P, mid):
            return False
        return mid in _RESULTS_IDS or (mid or "").startswith("ah_")
    if kind == "SPECIALS":
        if not market_is_live(P, mid):
            return False
        if not (mid or "").startswith(_SPECIALS_PREFIXES):
            return False
        try:
            need = int((P.get("specials") or {}).get("min_matches", 5))
        except (TypeError, ValueError):
            need = 5
        try:
            sr = ((r.get("ev") or {}).get("stats") or {}).get("specialsRecent") or {}
        except (AttributeError, TypeError):
            sr = {}
        for side in ("home", "away"):
            try:
                n = (sr.get(side) or {}).get("n")
            except (AttributeError, TypeError):
                n = None
            try:
                if int(n) < need:
                    return False
            except (TypeError, ValueError):
                return False
        return True
    if kind == "XG_BACKED":
        # [2026-10-21] Shown, never booked: any eligible leg of a fixture whose
        # real xG pair exists (both sides, no proxy).
        return xg_backed(r)
    if kind in ("MORNING_KO", "EVENING_KO"):
        if hm is None:
            hm = kickoff_hm(r.get("ev") or {})
        if hm is None:
            return False
        if kind == "MORNING_KO":
            M = (S7.get("morning") or {})
            return _hm(M.get("start_utc", "10:00")) <= hm < _hm(M.get("end_utc", "14:00"))
        E = (S7.get("evening") or {})
        return hm >= _hm(E.get("start_utc", "14:00"))
    raise ValueError(f"{kind} is not a modelled slip kind (see MODELLED_KINDS)")


def leg_record(r, c, P):
    an = c.get("analyst") if isinstance(c.get("analyst"), dict) else None
    leg = {"eventId": r["eventId"], "type_key": c["type_key"], "market_id": c["market_id"],
           "cat": c["cat"], "side": c["side"], "cap_type": c.get("cap_type"),
           "odds": c["odds"], "fair": c["fair"], "p": c["p"], "p_sel": SSel.p_sel(P, c),
           "p_vote": c["p_vote"],
           "g": c.get("edge_vote", c.get("edge")), "ev": c.get("ev"),
           "tier": "STRONG" if c.get("strong") else ("SUPPORTED" if c.get("supported") else None),
           "green_groups": list(c.get("green_groups") or []),
           "opposing_groups": list(c.get("opposing_groups") or []),
           "applicable_groups": list(c.get("applicable_groups") or []),
           "kickoff_utc": (r.get("ev") or {}).get("kickoff_utc"),
           "book_as": dict(c.get("book_as") or {})}
    if an is not None:
        leg["analyst"] = {"action": an.get("action"), "reason": an.get("reason")}
    if c.get("fair_prop") is not None:
        leg["fair_prop"] = c["fair_prop"]
    return leg


def _two_objective_legs(cands, r, P, kind, want):
    """Best ``want`` legs by p_sel with EV >= 0. [2026-10-21 mode flip] ELITE's
    ``p_vote_min`` gates on p_vote (its own name and the slip's description), so
    it pre-filters here instead of being passed to ``slip_leg`` as ``p_min``."""
    pmin = None
    if kind == "ELITE_BANKERS":
        try:
            pmin = float(((P.get("slips") or {}).get("elite") or {}).get("p_vote_min", 0.70))
        except (TypeError, ValueError):
            pmin = 0.70
    left = list(cands)
    if pmin is not None:
        left = [c for c in left if (c.get("p_vote") if c.get("p_vote") is not None else -1) >= pmin]
        pmin = None
    out = []
    for _ in range(want):
        c = SSel.slip_leg(P, left, r, p_min=pmin)
        if c is None:
            break
        out.append(c)
        left = [x for x in left if x is not c]
    return out


def build_seven(analysed, P, skipped=None) -> tuple:
    """§7.5 -> (slips {kind: [leg]}, slips_meta {kind: {...}}).

    Per fixture the best qualifying candidate by R; sort by R; stop at
    slips.max_legs[kind]; no per-type cap; no backfill. §23.13 WS9-G:
    one leg per fixture in every slip; §23.14 close-out WP-3.6 dropped the
    DEFENCE no-op and the second SPECIALS leg (correlated same-match risk).

    §23.14 WS10: slips fill in ``slips.fill_priority`` order under one fixture
    exposure cap (``slips.max_slips_per_fixture``); in ``two_objective`` mode
    the leg is the highest ``p_sel`` with EV >= 0.

    ``skipped`` (optional list) collects contract slip kinds this module does
    not model (see ``MODELLED_KINDS``); the caller reports them upstream.
    """
    hms = {r["eventId"]: kickoff_hm(r.get("ev") or {}) for r in analysed}
    # §23.14 (WS10): the fixture exposure cap is live in every mode (owner
    # decision 2026-10-19). The score stays shadow-gated; the cap is a risk rule.
    cap = SSel.max_slips_per_fixture(P)
    usage: dict = {}
    order = [k for k in SSel.fill_priority(P) if k in kinds(P)]
    order += [k for k in kinds(P) if k not in order]
    unmodelled = [k for k in order if not is_modelled(k)]
    if skipped is not None and unmodelled:
        skipped.extend(unmodelled)
    order = [k for k in order if is_modelled(k)]
    built: dict = {}
    for kind in order:
        exempt = SSel.is_cap_exempt(P, kind)
        best = []
        for r in analysed:
            eid = r["eventId"]
            if not exempt and usage.get(eid, 0) >= cap:
                continue
            cs = [c for c in (r.get("cands") or []) if is_eligible(c, r, P)
                  and qualifies(kind, r, c, P, hms[eid])]
            if not cs:
                continue
            # §23.14 close-out WP-1.3 (D1): inside an exempt market slip legs
            # rank by p_sel x r_m; the core slips keep rank_R (TOP39 == board).
            key = (lambda c_: SSel.slip_key(P, r, c_)) if exempt else \
                (lambda c_: rank_key(r, c_, P))
            if SSel.two_objective(P):
                for c in _two_objective_legs(cs, r, P, kind, 1):
                    best.append((key(c), r, c))
                continue
            if kind == "SPECIALS":
                cs.sort(key=key)
                for c in cs[:1]:
                    best.append((key(c), r, c))
                continue
            c = min(cs, key=key)
            best.append((key(c), r, c))
        best.sort(key=lambda t: t[0])
        selected = best[:max_legs(P, kind)]
        seen_eids: set = set()
        if not exempt:
            for _t, r, _c in selected:
                eid = r.get("eventId")
                if eid not in seen_eids:
                    seen_eids.add(eid)
                    usage[eid] = usage.get(eid, 0) + 1
        out = [leg_record(r, c, P) for _, r, c in selected]
        built[kind] = (out, slip_meta(kind, out, P))
    slips = {k: built.get(k, ([], slip_meta(k, [], P)))[0] for k in kinds(P)}
    meta = {k: built.get(k, ([], slip_meta(k, [], P)))[1] for k in kinds(P)}
    return slips, meta


def slip_meta(kind, legs, P):
    """Per-slip report values: max_legs, label, joints (None when empty).

    §23.14 WS10: in two_objective mode ``p_joint`` is the product of ``p_sel``.
    """
    fj = pj = to = None
    if legs:
        use_sel = SSel.two_objective(P)
        fj = pj = to = 1.0
        for leg in legs:
            fj *= leg["fair"]
            pj *= leg.get("p_sel", leg["p"]) if use_sel else leg["p"]
            to *= leg["odds"]
    return {"max_legs": max_legs(P, kind), "label": labels(P).get(kind, kind),
            "legs": len(legs), "fair_joint": fj, "p_joint": pj, "total_odds": to,
            "description": labels(P).get(kind, kind),
            "book_by_default": SSel.booked_by_default(P, kind),
            "booked": SSel.booked_by_default(P, kind),
            "cap_exempt": SSel.is_cap_exempt(P, kind)}
