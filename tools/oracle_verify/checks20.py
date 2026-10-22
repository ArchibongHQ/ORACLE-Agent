"""§20 verifier checks: the Corners Only slip (key CORNERS).

Structural (slate + sidecar only; always run, also in safety-only mode): the leg is a §20.4 corner Over
row (Under is restricted), market_id / cap_type / book_as match the row, odds verbatim from the sidecar
(both outcomes priced), no odds floor or window (§23.6), kickoff > analysis_min_minutes
away, Shin fair of the sidecar two-way book, g = p_vote - fair, g >= g_min, |g| <= veto, >= min_green_groups
green groups, `corners.slip.require_tier` when the contract states one (and only
for a leg on the §20 slip), and the §23.6 game-state flag on Home/Away team lines.
Method (NORMAL mode, against the verifier's own derive): the ordered leg list (checks18.method), every
leg's numbers and flags, and every record's `corners` eligibility / reason / expected_total.
"""

from __future__ import annotations

from . import slips20 as s20
from .data import market_index, num, parse_iso
from .devig import fair_two_way, shin_two_way

TOL = 1e-9
FIRST_VERSION = "2026-10-12.3"


def _row_of(tk, P):
    for row in s20.candidate_rows(P):
        if row["type_key"] == tk:
            return row
    return None


def leg_structural(leg, ev, P, prof, now, slip_kind=None) -> list:
    """§20 leg structural checks.

    [2026-10-22 WP-2] `slip_kind` is the seven-slip kind whose leg is being
    checked (checks7 passes it; checks18 omits it because it only ever walks the
    §20 slip). The §20 *slip policy* — `corners.slip.require_tier` below — is
    applied only when the leg belongs to the §20 slip, the same scope guard
    checks18.py:104 has. A `CORNERS_OVER` or display-only `XG_BACKED` leg is
    judged by its own seven-slip rule (slips7.py:397-398), which is corner-market
    membership only. The price/gate checks here are not §20 policy: they are the
    shared corner structural a corner leg needs on any slip, and they stay.
    """
    if slip_kind is None:
        slip_kind = s20.KIND
    S = P["corners"]["slip"]
    G_ = P["gates"]
    tk = str(leg.get("type_key") or "")
    row = _row_of(tk, P)
    if row is None:
        name = next((m[0] for m in s20.MARKETS if tk.startswith(m[0] + " ")), None)
        if name is not None and tk[len(name) + 1:].startswith("Under"):
            return ["RESTRICTED_MARKET(corner Under never ships, §20.4)"]
        return [f"WRONG_MARKET_FOR_SLIP(CORNERS: {tk})"]
    out = []
    if leg.get("market_id") is not None and leg.get("market_id") != row["market_id"]:
        out.append(f"LABEL_MISMATCH(market_id {leg.get('market_id')} vs {row['market_id']})")
    if leg.get("cap_type") is not None and leg.get("cap_type") != row["cap_type"]:
        out.append(f"LABEL_MISMATCH(cap_type {leg.get('cap_type')} vs {row['cap_type']})")
    o = num(leg.get("odds"))
    ba = leg.get("book_as") if isinstance(leg.get("book_as"), dict) else {}
    want = {"market_name": row["name"], "specifier": row["spec"], "selection_desc": row["sel"]}
    for k, v in want.items():
        if ba.get(k) != v:
            out.append(f"WRONG_MARKET_BOUND(book_as.{k} {ba.get(k)!r} vs {v!r})")
    if num(ba.get("odds")) != o:
        out.append(f"ODDS_NOT_VERBATIM(book_as.odds {ba.get('odds')} vs leg {o})")
    m = market_index(ev).get((row["name"], row["spec"])) or {}
    feed, partner = m.get(row["sel"]), m.get(row["partner"])
    if not feed or not partner:
        return out + ["LABEL_MISSING"]
    if o != feed:
        out.append(f"ODDS_NOT_VERBATIM(leg {o} vs sidecar {feed})")
    # §23.6 (2026-10-15.1): no odds floor or window on corner legs. At booking
    # every leg books at whatever live price exists.
    try:
        ko = parse_iso(ev.get("kickoff_utc")).timestamp()
    except (TypeError, ValueError, AttributeError):
        ko = None
    if ko is None or ko <= now.timestamp() + P["kickoff"]["analysis_min_minutes"] * 60:
        out.append("KICKOFF_TOO_CLOSE")
    if prof["devig"] == "shin":
        fair_v = shin_two_way(feed, partner, P["devig"]["z_tol"], P["devig"]["max_iter"])
    else:
        fair_v = fair_two_way(feed, partner)
    fair_s, pv, g = num(leg.get("fair")), num(leg.get("p_vote")), num(leg.get("g"))
    if fair_s is None or fair_v is None or abs(fair_s - fair_v) > TOL:
        out.append(f"FAIR_MISMATCH(slate {fair_s} vs recomputed {prof['devig']} {fair_v})")
    if g is None or pv is None or fair_s is None or abs(g - (pv - fair_s)) > TOL:
        out.append(f"EDGE_VOTE_ARITH(g {g} vs p_vote - fair)")
    if g is None or g < S["g_min"]:
        out.append(f"EDGE_GATE(CORNERS: g {g} < {S['g_min']})")
    if g is None or abs(g) > G_["veto_abs_gap"]:
        out.append(f"VETO_GATE(|g| {g} > {G_['veto_abs_gap']})")
    gg = leg.get("green_groups")
    if not isinstance(gg, list) or len(gg) < S["min_green_groups"] or not set(gg) <= set(s20.GROUPS):
        out.append(f"TIER_GROUPS(CORNERS green_groups {gg} < {S['min_green_groups']})")
    # [2026-10-22 WP-2] The tier bar is now a CONTRACT key, not a literal:
    # `corners.slip.require_tier`. It is absent today, so this check is inert
    # until the owner writes that policy -- which is the point. The literal it
    # replaces (`leg.get("tier") != "STRONG"`) existed only inside the verifier,
    # leaked onto every corner leg of every slip because checks7 had no scope
    # guard, and on 2026-10-22 deleted three legs for a tier PREFERENCE:
    # CORNERS_OVER lost two legs and XG_BACKED one, so the delivered code H1N7D0
    # shipped 1 leg @1.18 where the plan was 3 legs @2.174976. It was also
    # tautological on the verifier's own §20 output (slips20.py:330 stamps tier
    # STRONG into every leg it emits), so it could only ever fire on the engine's
    # seven-slip plan, whose own definitions do not tier-gate
    # (directive_slips.py:504-505, slips7.py:397-398).
    req_tier = S.get("require_tier") if slip_kind == s20.KIND else None
    if isinstance(req_tier, str) and req_tier and leg.get("tier") != req_tier:
        out.append(f"TIER_GROUPS(CORNERS tier {leg.get('tier')!r} != {req_tier!r})")

    # §23.6 game-state flag: a Home/Away team-corners leg must not stand when the
    # backed side is a heavy 1X2 favourite (missing book = na, ok).
    subj = {"Corners - Over/Under": "T", "Home Team Total Corners": "H",
            "Away Team Total Corners": "A"}.get(row["name"])
    if subj in ("H", "A"):
        from .devig import shin_book
        x = market_index(ev).get(("1X2", "")) or {}
        try:
            r_ = shin_book([x.get("Home"), x.get("Draw"), x.get("Away")],
                           P["devig"]["z_tol"], P["devig"]["max_iter"])
            fav = r_[0][0] if subj == "H" else r_[0][2]
        except Exception:
            fav = None
        try:
            maxf = float((P.get("corners") or {}).get("fav_fair_max", 0.60))
        except (TypeError, ValueError):
            maxf = 0.60
        if fav is not None and fav >= maxf:
            out.append(f"GAME_STATE(team {subj} backed at 1X2 fair {fav:.3f} >= {maxf})")
    return out


def _num_ok(a, b):
    a = num(a)
    return a is not None and b is not None and abs(a - b) <= TOL


def method(slate, d) -> dict:
    """Per-leg agreement with the verifier's CORNERS legs (matched by eventId + type_key):
    {index: [reasons]}. Leg set / order are compared by checks18.method."""
    mine = {(x["eventId"], x["type_key"]): x for x in (d["slips"] or {}).get(s20.KIND) or []}
    per = {}
    for i, leg in enumerate((slate.get("slips") or {}).get(s20.KIND) or []):
        if not isinstance(leg, dict):
            continue
        x = mine.get((leg.get("eventId"), leg.get("type_key")))
        if x is None:
            continue
        rs = []
        for f in ("fair", "p_vote", "g", "p", "expected_total"):
            if f in leg and not _num_ok(leg.get(f), x[f]):
                rs.append(f"CORNERS_LEG_MISMATCH({f}: slate {leg.get(f)} vs verifier {x[f]})")
        if num(leg.get("odds")) != x["odds"]:
            rs.append(f"CORNERS_LEG_MISMATCH(odds: slate {leg.get('odds')} vs verifier {x['odds']})")
        if list(leg.get("green_groups") or []) != x["green_groups"]:
            rs.append(f"CORNERS_LEG_MISMATCH(green_groups: slate {leg.get('green_groups')} vs verifier {x['green_groups']})")
        if rs:
            per[i] = rs
    return per


def records(slate, d) -> list:
    """Every stated record `corners` block vs the verifier's (eligible, reason, expected_total)."""
    fx = {r["eventId"]: r.get("corners") for r in d["fixtures"]}
    fails = []
    for r in slate.get("records") or []:
        if not isinstance(r, dict) or not isinstance(r.get("corners"), dict):
            continue
        eid, st = r.get("eventId"), r["corners"]
        mine = fx.get(eid)
        if mine is None:
            fails.append(f"CORNERS_RECORD_MISMATCH({eid}: verifier did not analyse this fixture for corners)")
            continue
        if bool(st.get("eligible")) != mine["eligible"]:
            fails.append(f"CORNERS_RECORD_MISMATCH({eid}.eligible: slate {st.get('eligible')} vs {mine['eligible']})")
        if st.get("reason") != mine["reason"]:
            fails.append(f"CORNERS_RECORD_MISMATCH({eid}.reason: slate {st.get('reason')!r} vs {mine['reason']!r})")
        e_s, e_m = num(st.get("expected_total")), mine["expected_total"]
        if (e_s is None) != (e_m is None) or (e_s is not None and abs(e_s - e_m) > TOL):
            fails.append(f"CORNERS_RECORD_MISMATCH({eid}.expected_total: slate {st.get('expected_total')} vs {e_m})")
    return fails


def meta_structural(m, n_legs) -> list:
    """§20.10 extra slips_meta fields (n_legs, book_by_default) when stated."""
    out = []
    if "n_legs" in m and m.get("n_legs") != n_legs:
        out.append(f"SLIPS_META_MISMATCH(CORNERS.n_legs: slate {m.get('n_legs')} vs {n_legs})")
    if "book_by_default" in m and m.get("book_by_default") is not True:
        out.append(f"SLIPS_META_MISMATCH(CORNERS.book_by_default: slate {m.get('book_by_default')} vs True)")
    return out
