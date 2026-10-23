"""Verifier checks (spec §11.2 safety, §11.3 method agreement, §11.4 version guard, D20e).

Input slate: per-pick fields from spec §12. Accepted shapes (extra fields tolerated):
  * {"METHOD_VERSION", "NOW"?, "records": [§12 record, ...]}  — picks are records with a non-null `pick`;
  * {"METHOD_VERSION", "picks": [flat pick, ...]}               — a flat pick carries `eventId` plus the §12 pick fields
                                                                  (a nested `pick` object is merged in too).
Optional: top-level `slips` {name: [leg, ...]} (leg = {eventId, type_key?} or an eventId string; otherwise
membership is read from each pick's `slips` list) and top-level `bookedLegs` [{eventId, slip?, sportyMarket,
selectionLabel, booked_at?}] (or per-pick `booking` {bound_market, bound_selection, booked_at?}).
"""

from __future__ import annotations

import re

from . import VERIFIER_METHOD_VERSION
from . import method as mt
from . import stakes as ST
from .data import (
    ladder_keys, ladder_lookup, ladder_of, load_method_state, market_index, num, odds_num, parse_iso, resolve_profile,
)
from .devig import fair_two_way

TOL = 1e-9
NUM_TOL = 1e-6  # engine-vs-verifier numeric agreement (JSON round-trip safe); gates keep TOL
REQUIRED = ("eventId", "cat", "side", "odds", "fair", "p", "edge", "tier", "green", "opposing", "applicable", "per_family")
MONEY_SLIPS = ("BANKERS", "GOALS", "GOALRICH", "ACCA39", "FULL")

#: [2026-10-21] Pick-level reasons that record a VERIFIER knowledge gap rather
#: than a proven safety failure: the verifier has no universe row for an
#: allowed market (`LABEL_UNKNOWN`) or cannot compute a fair price from the
#: sidecar (`FAIR_UNDEFINED`). Absence of verifier knowledge must not delete a
#: pick the contract allows — it ships labelled SAFETY_ONLY. Proven violations
#: (price not verbatim, gate failure, not-allowed/restricted market, …) and the
#: §11.3 method veto still DROP.
SOFT_PICK_PREFIXES = ("LABEL_UNKNOWN(", "FAIR_UNDEFINED")

#: [2026-10-22 WP-2] Slip-leg reasons that DELETE the leg: facts about the
#: world. A share code (the SportyBet composite the owner loads) cannot carry an
#: annotation -- the leg is in the code or it is not -- so a leg we can prove
#: wrong (price not verbatim, binding mismatch, restricted/not-allowed market,
#: kickoff inside the gate, unknown event, a value mismatch on a leg both sides
#: agree on, an analyst VETO, or the leg's own gate failures) must be removed
#: before the code is built.
LEG_SAFETY_REASONS = frozenset({
    "ANALYST_DOWNGRADE", "ANALYST_VETO", "CORNERS_LEG_MISMATCH", "CUP_FIXTURE",
    "DC12_SCREEN_MISMATCH", "DUPLICATE_FIXTURE", "EDGE_GATE", "EDGE_VOTE_ARITH",
    "ELITE_EDGE", "ELITE_FLAGS", "ELITE_P", "FAIR_MISMATCH", "GAME_STATE",
    "KICKOFF_TOO_CLOSE", "LABEL_MISMATCH", "LABEL_MISSING", "NOT_ALLOWED_MARKET",
    "ODDS_FLOOR_MISUSE", "ODDS_NOT_VERBATIM", "ODDS_WINDOW", "PICK_FLOOR", "P_GATE",
    "RESTRICTED_MARKET", "SLIPS_META_MISMATCH", "SLIP_DUPLICATE_FIXTURE",
    "SLIP_KIND_MISSING", "SLIP_KIND_UNEXPECTED", "SLIP_LEG_MISMATCH", "THIN_FIXTURE",
    "TIER_GROUPS", "TIER_UNKNOWN", "UNKNOWN_EVENT", "VETO_GATE", "WRONG_KICKOFF_WINDOW",
    "WRONG_MARKET_BOUND",
})

#: [2026-10-22 WP-2] Slip-leg reasons that only LABEL the leg: facts about us --
#: membership, tier, ranking position, slip-market preference, and a verifier
#: knowledge gap. Deleting on one of these silently rewrites the product: on
#: 2026-10-22 a tier preference alone turned the delivered CORNERS_OVER code
#: H1N7D0 from the planned 3 legs @2.174976 into 1 leg @1.18, and none of the
#: three dropped legs carried a safety reason (`.tmp/audit/a6-verifier.md` §1.3).
LEG_PREFERENCE_REASONS = frozenset({
    "FAIR_UNDEFINED", "LABEL_UNKNOWN", "SLIPS_MISMATCH", "SLIP_DISPLAY_ONLY",
    "SLIP_OVER_LIMIT", "SLIP_TYPE_CAP", "SLIP_UNMODELLED", "WRONG_MARKET_FOR_SLIP",
    # [2026-10-22 owner audit] Two engines that agree on the FIXTURE and rank a
    # different eligible market of it. That is a preference, not a safety
    # failure — classifying it as safety deleted 5 booked legs on the first
    # re-run of the 2026-10-22 board (ELITE_BANKERS, TOP39 x2, DEFENCE x2).
    "SLIP_LEG_CHOICE", "SLIP_ORDER_INFO", "SLIPS_FIXTURES_DIFFER", "RANK_ORDER",
})

#: [2026-10-22 WP-2] The one reason family that is both, so the tag alone is not
#: enough. `TIER_GROUPS(CORNERS tier 'SUPPORTED' != 'STRONG')` was a tier
#: preference typed into the verifier (checks20.py:82-83, a §20 slip rule); the
#: other `TIER_GROUPS(` forms are a stated-flag lie (`STRONG with 2 of 5 groups
#: green`, a short `green_groups` list) and keep deleting. Most specific first.
_LEG_REASON_OVERRIDES = (
    ("TIER_GROUPS(CORNERS tier ", "preference"),
)


def leg_reason_tag(reason: str) -> str:
    """The reason family of a leg reason: `EDGE_GATE(x < 0.03)` -> `EDGE_GATE`."""
    r = str(reason)
    i = r.find("(")
    return r[:i] if i > 0 else r


def leg_reason_class(reason: str):
    """`"safety"`, `"preference"`, or None if nobody classified this reason.

    [2026-10-22 WP-2] One policy, named in one place, instead of the hand-typed
    tuple that used to sit at the call site (a reason that fell outside it was
    deleted by default, which is how a tier preference re-cut a delivered code).
    A None still deletes -- a new reason must fail loudly, not ship silently --
    and `test_every_leg_reason_is_classified_once` pins that every reason
    `checks20.leg_structural` / `checks7._kind_market` / `checks7._leg_gates`
    can build is in exactly one of the two sets.
    """
    r = str(reason)
    for prefix, cls in _LEG_REASON_OVERRIDES:
        if r.startswith(prefix):
            return cls
    tag = leg_reason_tag(r)
    if tag in LEG_PREFERENCE_REASONS:
        return "preference"
    if tag in LEG_SAFETY_REASONS:
        return "safety"
    return None


def _leg_verdict(reasons, slip, mode: str, display_only_kinds=()) -> str:
    """DELETE or LABEL one slip leg (§11.2 safety vs §11.3 method, WP-2 2026-10-22).

    A leg is deleted only on a SAFETY-class reason. A display-only kind
    (`slips.display_only.kinds`, today XG_BACKED) never issues a booking code,
    so in NORMAL mode it can never raise SLIP_LEG_DROP: a would-be delete ships
    SAFETY_ONLY instead, matching `checks7.method`'s SLIP_DISPLAY_ONLY tag and
    `docs/PIPELINE_MAP.md` R2.
    """
    hard = [r for r in reasons if leg_reason_class(r) != "preference"]
    if mode == "NORMAL" and slip in set(display_only_kinds or ()):
        # A display-only kind never issues a code, so none of its legs can be deleted.
        # A leg whose parity was skipped must not read PASS either: the reason that
        # carries it (`SLIP_DISPLAY_ONLY`) says the check did not run, and PASS would
        # claim an agreement the verifier never established.
        return "SAFETY_ONLY" if reasons else "PASS"
    if hard:
        return "DROP"
    if mode in ("SAFETY_ONLY", "ENGINE_MISMATCH"):
        return "SAFETY_ONLY"
    return "PASS"

# §10.7(3) observed SportyBet bindings, keyed by universe row id.
_OBSERVED_BIND = {
    "orh25": ("Home Team or Over 2.5", "Yes"),
    "ora25": ("Away or Over 2.5", "Yes"),
    "weh_h": ("Win Either Half", "Yes"),
    "weh_a": ("Win Either Half", "Yes"),
    "bhu15_no": ("Both Halves Under 1.5", "No"),
}

_AH_SIDE = re.compile(r"^(Home|Away) \(([+-]?\d+(?:\.\d+)?)\)$")


# ---------------------------------------------------------------------------
# Label -> universe row (§4.8, §4.4)
# ---------------------------------------------------------------------------

_LABELS = None


def _label_rows():
    global _LABELS
    if _LABELS is None:
        _LABELS = {}
        # Normative rows first (they carry the Goal Bounds alt prices a booked pick
        # resolves through), then the reference base (still carrying the WP1-banned draw
        # rows), so every shippable label resolves in both profiles: a shipped draw fails
        # as BANNED_MARKET, not LABEL_UNKNOWN, and a GB booking is not a LABEL_MISMATCH.
        # §23 (2026-10-15.1): the seven goal rows (incl. btts_yes) resolve too.
        seen = set()
        for row in mt.base_rows(True) + mt.base_rows(False) + mt.restricted_rows() + mt.seven_universe_rows():
            if row["id"] in seen:
                continue
            seen.add(row["id"])
            key = (row["cat"], row["side"])
            prev = _LABELS.get(key)
            # [2026-10-21] The §8.1 legacy rows (``r_ou_u2.5`` …,
            # ``restricted: True``) and the live universe (``ou_u25`` …) name the
            # SAME display label. `setdefault` kept whichever came first — the
            # legacy row — so the verifier resolved "Over/Under Under 2.5" to
            # ``r_ou_u2.5`` (outside allowed_markets) while the engine shipped the
            # allowed ``ou_u25``. On 2026-10-21 that read as 12
            # RESTRICTED_MARKET / NOT_ALLOWED_MARKET DROPs and pushed the
            # disagreement share to 0.31 (ENGINE_MISMATCH on a board the engine
            # had built correctly). A live row wins its label here; the reference
            # profile still resolves the legacy row (see `_legacy_label_rows`).
            if prev is None or (prev.get("restricted") and not row.get("restricted")):
                _LABELS[key] = row
    return _LABELS


_LEGACY_LABELS = None


def _legacy_label_rows():
    """§8.1 reference rows only, by label. The reference profile ships the frozen
    restricted universe, so its label lookups must keep resolving ``r_*`` rows."""
    global _LEGACY_LABELS
    if _LEGACY_LABELS is None:
        _LEGACY_LABELS = {}
        for row in mt.restricted_rows():
            _LEGACY_LABELS.setdefault((row["cat"], row["side"]), row)
    return _LEGACY_LABELS


def row_for_label(cat, side, P, prof=None):
    """Universe row for a display label, or None. AH labels map to the ladder key.
    Without the profile's extra markets (reference §13.1) there is no Goal Bounds alt price.
    §23: any §20.4 corner Over row (total / home / away) resolves from the live
    corner lines, not from a single corners.line."""
    if cat == "Asian Handicap":
        m = _AH_SIDE.match(side or "")
        if not m:
            return None
        h = float(m.group(2))
        sd = m.group(1).lower()
        key = h if sd == "home" else -h
        if key == 0:
            key = 0.0
        return {"id": f"ah_{sd}_{key:g}", "cat": cat, "side": side, "cls": "R", "restricted": False,
                "price": {"kind": "ah", "key": key, "side": sd}}
    if cat in ("Corners - Over/Under", "Home Team Total Corners", "Away Team Total Corners"):
        from . import slips20 as s20
        for row in s20.candidate_rows(P):
            if row["name"] == cat and row["sel"] == side:
                return {"id": row["market_id"], "cat": cat, "side": side, "cls": "C", "restricted": False,
                        "price": {"kind": "two", "name": row["name"], "spec": row["spec"], "sel": row["sel"],
                                  "partner": row["partner"], "gb": None},
                        "cap_type": row["cap_type"]}
        return None
    row = (_legacy_label_rows().get((cat, side)) if prof is not None and not prof.get("seven") else None) \
        or _label_rows().get((cat, side))
    if row is not None and prof is not None and not prof["extra_markets"] and row["price"].get("gb"):
        row = dict(row, price=dict(row["price"], gb=None))
    return row


def expected_cap_type(row) -> str:
    if row["cat"] == "Asian Handicap":
        return "Asian Handicap"
    return f"{row['price']['name']}|{row['price']['spec']}"


# ---------------------------------------------------------------------------
# AH sign proof (§5.4)
# ---------------------------------------------------------------------------

def _hcp_value(desc, side):
    m = re.match(r"^" + side + r" \(([+-]?\d+(?:\.\d+)?)\)$", desc or "")
    return float(m.group(1)) if m else None


def ah_sign_proof(ev, P) -> list:
    """Returns the list of failed §5.4 checks for this fixture (empty = proven)."""
    fails = []
    ladder = ladder_of(ev)
    mk = market_index(ev)
    # (1) label identity
    for (name, spec), sel in mk.items():
        if name != "Handicap" or not spec.startswith("hcp=") or ":" in spec:
            continue
        k = num(spec[4:])
        if k is None:
            continue
        ks, rung = ladder_lookup(ladder, k)
        if rung is None:
            continue
        for desc, o in sel.items():
            hv, av = _hcp_value(desc, "Home"), _hcp_value(desc, "Away")
            if hv is not None and hv == k and o != odds_num(rung.get("home")):
                fails.append(f"AH_LABEL_IDENTITY(hcp={spec[4:]} home {o} != ladder {rung.get('home')})")
            if av is not None and av == -k and o != odds_num(rung.get("away")):
                fails.append(f"AH_LABEL_IDENTITY(hcp={spec[4:]} away {o} != ladder {rung.get('away')})")
    # (2) DNB anchor
    _, r0 = ladder_lookup(ladder, 0.0)
    dnb = mk.get(("Draw No Bet", ""))
    if r0 is not None and dnb:
        lh, la = odds_num(r0.get("home")), odds_num(r0.get("away"))
        dh, da = dnb.get("Home"), dnb.get("Away")
        if lh and la and dh and da:
            if (lh < la) != (dh < da) or (lh == la) != (dh == da):
                fails.append("AH_DNB_ORDER(cheaper side differs)")
            gap = abs(fair_two_way(lh, la) - fair_two_way(dh, da))
            if gap > P["verify"]["ah_dnb_fair_tol"]:
                fails.append(f"AH_DNB_FAIR(gap {gap:.4f} > {P['verify']['ah_dnb_fair_tol']})")
    # (3) monotonicity
    prev = None
    for k in ladder_keys(ladder):
        _, rung = ladder_lookup(ladder, k)
        h, a = odds_num(rung.get("home")), odds_num(rung.get("away"))
        if h is None or a is None:
            continue
        if prev is not None and (h > prev[1] or a < prev[2]):
            fails.append(f"AH_MONOTONIC(key {prev[0]:g} -> {k:g})")
        prev = (k, h, a)
    return fails


# ---------------------------------------------------------------------------
# Slate normalisation
# ---------------------------------------------------------------------------

def _version_of(slate):
    for k in ("METHOD_VERSION", "method_version"):
        if slate.get(k):
            return slate[k]
    for r in slate.get("records") or []:
        if r.get("method_version"):
            return r["method_version"]
    for p in ([] if isinstance(slate.get("records"), list) else slate.get("picks") or []):
        if isinstance(p, dict) and p.get("method_version"):
            return p["method_version"]
    return None


def normalise_slate(slate: dict):
    """-> (picks, engine_no_bet_ids, slips{name: [eventId...]}, booked{(eventId): [leg...]})."""
    picks, nobet = [], set()
    if isinstance(slate.get("records"), list):
        for r in slate["records"]:
            if not isinstance(r, dict):
                continue
            if r.get("pick"):
                p = dict(r["pick"])
                for k in ("eventId", "home", "away", "kickoff_utc", "method_version", "labels"):
                    if k in r and k not in p:
                        p[k] = r[k]
                picks.append(p)
            elif r.get("eventId"):
                nobet.add(r["eventId"])
    for p in ([] if isinstance(slate.get("records"), list) else slate.get("picks") or []):
        if not isinstance(p, dict):
            continue
        q = dict(p)
        if isinstance(p.get("pick"), dict):
            q.update(p["pick"])
        picks.append(q)
    for p in picks:
        if "type_key" not in p and p.get("cat") is not None and p.get("side") is not None:
            p["type_key"] = f"{p['cat']} {p['side']}"
    slips: dict = {}
    if isinstance(slate.get("slips"), dict):
        for name, legs in slate["slips"].items():
            ids = []
            for leg in legs or []:
                ids.append(leg if isinstance(leg, str) else (leg or {}).get("eventId"))
            slips[name] = ids
    else:
        for p in picks:
            for name in p.get("slips") or []:
                slips.setdefault(name, []).append(p.get("eventId"))
    booked: dict = {}
    for leg in slate.get("bookedLegs") or []:
        if isinstance(leg, dict) and leg.get("eventId"):
            booked.setdefault(leg["eventId"], []).append(leg)
    for p in picks:
        b = p.get("booking")
        if isinstance(b, dict) and (b.get("bound_market") is not None or b.get("bound_selection") is not None):
            booked.setdefault(p.get("eventId"), []).append(
                {"eventId": p.get("eventId"), "sportyMarket": b.get("bound_market"),
                 "selectionLabel": b.get("bound_selection"), "booked_at": b.get("booked_at")})
    return picks, nobet, slips, booked


def slate_universe(slate: dict) -> dict:
    """[2026-10-21] §11.3 pick-level parity: the engine's per-fixture CANDIDATE
    UNIVERSE ``{eventId: [market_id, ...]}``, read from the method/slate file's
    ``records[*].candidates``.

    Why this exists. `derive()` re-derived the whole SELECTION policy on its own
    universe, so the verifier picked markets the engine never generates (Unders) and
    called the engine's Double Chance picks a disagreement: 0.984 share on the
    12-slip board of 2026-10-21 (audit §1/§11). The engine's candidate list is a
    statement of MARKET POLICY plus what the feed offered — it holds every scored
    row, including the ones the engine rejects — so taking it as the pool honours
    the "one policy, two implementations" rule while every number (fair, p, edge,
    votes, tier) is still re-derived here. A file without `candidates` (an older
    slate, a top39 artifact) yields {} and the verifier keeps its own universe.
    """
    out: dict = {}
    for r in slate.get("records") or []:
        if not isinstance(r, dict):
            continue
        eid, cands = r.get("eventId"), r.get("candidates")
        if not eid or not isinstance(cands, list):
            continue
        mids = [c.get("market_id") for c in cands if isinstance(c, dict) and c.get("market_id")]
        if mids:
            out[eid] = mids
    return out


# ---------------------------------------------------------------------------
# Per-pick safety (§11.2)
# ---------------------------------------------------------------------------

def _feed_triple(p, row):
    """The (name, specifier, desc) the pick claims it is booked at."""
    ba = p.get("book_as") if isinstance(p.get("book_as"), dict) else None
    if ba and ba.get("market_name") is not None:
        return ba.get("market_name"), ba.get("specifier") or "", ba.get("selection_desc")
    if p.get("market_name") is not None:
        return p.get("market_name"), p.get("specifier") or "", p.get("selection_desc")
    if row is None:
        return None
    pr = row["price"]
    if pr["kind"] == "ah":
        return "ahLadder", None, pr["side"]
    return pr["name"], pr["spec"], pr["sel"]


def _ah_book_as_check(ba, key, side):
    """book_as must be the Handicap outcome at the same home-handicap key and side.

    Ladder keys are the HOME handicap (spec §5.4), so hcp=<key>; the away side's
    own handicap is -key.
    """
    out = []
    if ba.get("market_name") not in ("Handicap", "Asian Handicap"):
        out.append(f"BOOK_AS_MISMATCH(AH booked as {ba.get('market_name')})")
        return out
    spec = str(ba.get("specifier") or "")
    hcp = num(spec.split("=", 1)[1]) if "=" in spec else num(spec)
    if hcp is None or abs(hcp - key) > 1e-9:
        out.append(f"AH_SIGN(book_as {spec} != ladder key {key:g})")
    desc = str(ba.get("selection_desc") or "").lower()
    if not desc.startswith(side):
        out.append(f"AH_SIGN(book_as selection {ba.get('selection_desc')} is not the {side} side)")
    return out


def _expected_triples(row):
    pr = row["price"]
    if pr["kind"] == "ah":
        return None
    out = [(pr["name"], pr["spec"], pr["sel"])]
    if pr.get("gb"):
        out.append((pr["gb"][0], pr["gb"][1], pr["gb"][2]))
    return out


def _f(x):
    return num(x)


def _close(a, b):
    return a is not None and b is not None and abs(a - b) <= NUM_TOL


def safety_checks(p, ev, P, now, prof, bent=None, shr=None, goal_rich=None) -> list:
    """Returns the failure reasons (empty = pass) for checks 1-4, 7, 8 and 9 of §11.2.
    With `shr` (§17 shrink weights, normative): p is p_val; the veto reads p_vote."""
    reasons = []
    G_ = P["gates"]
    cat, side = p.get("cat"), p.get("side")
    row = row_for_label(cat, side, P, prof) if cat is not None else None

    # WP1 §8.1: x12_d / sh_d MUST NOT ship as single picks (label-matched: the normative
    # universe no longer carries these rows). Normative only: reference keeps 2026-10-09.
    if (cat, side) in mt.BANNED_SINGLE_LABELS and mt.wp1_applies(prof):
        reasons.append(f"BANNED_MARKET({cat} / {side} never ships as a single pick, §8.1 WP1)")
    # 4. restricted (label and the booked triple; WP1 §8.1: Under 3.5/4.5 sides are shippable)
    # §23.3: the seven profile has no restricted rows (NOT_ALLOWED_MARKET below covers
    # anything outside allowed_markets); other profiles read reference_profile.restricted.
    if cat is not None and (mt.is_restricted_wp1(cat, side or "", P, prof) or (row is not None and row.get("restricted"))):
        reasons.append("RESTRICTED_MARKET")
    trip = _feed_triple(p, row)
    if trip is not None and trip[0] not in (None, "ahLadder") and mt.is_restricted_wp1(trip[0], trip[2] or "", P, prof):
        if "RESTRICTED_MARKET" not in reasons:
            reasons.append("RESTRICTED_MARKET")

    # 2. label match
    if row is None:
        reasons.append(f"LABEL_UNKNOWN({cat} / {side})")
        return reasons
    mk = market_index(ev)
    ladder = ladder_of(ev)
    feed_price = None
    if row["price"]["kind"] == "ah":
        key = row["price"]["key"]
        # Price triple: the ladder rung the pick was priced on (book_as is the
        # SportyBet "Handicap" outcome it books at, checked separately below).
        if p.get("market_name") is not None:
            trip = (p.get("market_name"), p.get("specifier") or "", p.get("selection_desc"))
        ba = p.get("book_as") if isinstance(p.get("book_as"), dict) else None
        if ba and ba.get("market_name") not in (None, "ahLadder"):
            reasons.extend(_ah_book_as_check(ba, key, row["price"]["side"]))
        if trip[0] != "ahLadder":
            reasons.append(f"LABEL_MISMATCH(AH label booked as {trip[0]})")
        else:
            if trip[1] not in (None, "") and num(trip[1]) != key:
                reasons.append(f"AH_SIGN(label {side} = key {key:g}, pick uses key {trip[1]})")
            if (trip[2] or "").lower() != row["price"]["side"]:
                reasons.append(f"AH_SIGN(label {side} is the {row['price']['side']} side, pick uses {trip[2]})")
        ks, rung = ladder_lookup(ladder, key)
        if rung is None:
            reasons.append(f"LABEL_MISSING(ahLadder key {key:g})")
        else:
            feed_price = odds_num(rung.get(row["price"]["side"]))
        # 3. AH sign proof
        reasons.extend(ah_sign_proof(ev, P))
    else:
        exp = _expected_triples(row)
        if trip not in exp:
            reasons.append(f"LABEL_MISMATCH({cat} / {side} cannot be booked as {trip})")
        else:
            m = mk.get((trip[0], trip[1]))
            if m is None or trip[2] not in m:
                reasons.append(f"LABEL_MISSING({trip} not in allMarkets)")
            else:
                feed_price = m.get(trip[2])

    # 1. odds verbatim
    o = _f(p.get("odds"))
    # [2026-10-21] Never print Python's None: these reasons reach the card's audit
    # strip, and the renderer's noPlaceholders QC fails the whole artifact on the
    # word "None" (a real DROP became an unrenderable board). "absent" states the
    # same fact in words the card can carry.
    slate_label = "absent" if o is None else p.get("odds")
    feed_label = "absent" if feed_price is None else feed_price
    if feed_price is None or o is None or o != feed_price:
        reasons.append(f"ODDS_NOT_VERBATIM(slate {slate_label} vs sidecar {feed_label})")
    ba = p.get("book_as") if isinstance(p.get("book_as"), dict) else None
    if ba and ba.get("odds") is not None and _f(ba.get("odds")) != feed_price:
        reasons.append(f"ODDS_NOT_VERBATIM(book_as {ba.get('odds')} vs sidecar {feed_label})")

    # §23 (2026-10-15.1) live: no odds window anywhere. A shipped pick whose
    # market is outside the allowed universe drops as NOT_ALLOWED_MARKET; the
    # three A2 ids drop as PICK_FLOOR at analysed odds <= 1.25 (strict >).
    # Reference: the frozen 1.25–3.20 window from reference_profile.
    if o is not None and prof.get("seven"):
        if not mt.is_allowed_id(row["id"], P):
            reasons.append(f"NOT_ALLOWED_MARKET({cat} / {side} is outside allowed_markets)")
        floors = ((P.get("allowed_markets") or {}).get("pick_odds_floor_exclusive") or {})
        if row["id"] in floors:
            ba = p.get("book_as") if isinstance(p.get("book_as"), dict) else {}
            ob = _f(ba.get("odds"))
            ob = ob if ob is not None else o
            try:
                fl = float(floors[row["id"]])
            except (TypeError, ValueError):
                fl = None
            if fl is not None and ob is not None and ob <= fl:
                reasons.append(f"PICK_FLOOR({row['id']}: analysed odds {ob} <= {fl})")
    elif o is not None and prof.get("eleven_slips") is not None:
        # Reference: the frozen 1.25–3.20 window of reference_profile (§13.1). The
        # pre-2026-10-15.1 normative profile (no contract any more) read the retired
        # gates window and the WP1 §19.5 goal-rich low floor (gates.goalrich_low_floor).
        if prof.get("name") == "reference":
            rp = P["reference_profile"]
            lo, hi = rp["odds_min"], rp["odds_max"]
        else:
            lo, hi = G_["odds_min"], G_["odds_max"]
        gr_floor = None
        if prof.get("odds_floor_goalrich_over") and row["id"] in mt.GOALRICH_OVER_IDS and (goal_rich or {}).get(p.get("eventId")):
            gr_floor = G_.get("goalrich_low_floor", G_.get("odds_min_goalrich_over"))
            lo = gr_floor
        if o < lo - TOL:
            reasons.append(f"ODDS_FLOOR_MISUSE(pick odds {o} < {lo}; the {gr_floor} floor is for "
                           f"goal-rich Overs only)" if gr_floor is not None
                           else f"ODDS_FLOOR_MISUSE(pick odds {o} < {lo})")
        if o > hi + TOL:
            reasons.append(f"ODDS_WINDOW(pick odds {o} > {hi})")

    # 7. kickoff
    ko = ev.get("kickoff_utc")
    try:
        ko_ts = parse_iso(ko).timestamp()
    except (TypeError, ValueError, AttributeError):
        ko_ts = None
    if ko_ts is None or ko_ts <= now.timestamp() + P["kickoff"]["analysis_min_minutes"] * 60:
        reasons.append("KICKOFF_TOO_CLOSE")

    # 8. arithmetic
    # §5 / §16.5: fair recomputed with the profile's de-vig (Shin in the normative profile).
    priced = mt.price_row(row, mk, ladder, prof["devig"], P)
    fair_s, p_s, edge_s = _f(p.get("fair")), _f(p.get("p")), _f(p.get("edge"))
    if priced is None:
        reasons.append("FAIR_UNDEFINED")
    else:
        o_v, fair_v, _, _, fprop_v = priced
        if not _close(fair_v, fair_s):
            reasons.append(f"FAIR_MISMATCH(slate {fair_s} vs recomputed {prof['devig']} {fair_v})")
        fp_s = _f(p.get("fair_prop"))
        if fp_s is not None and not _close(fprop_v, fp_s):
            reasons.append(f"FAIR_PROP_MISMATCH(slate {fp_s} vs recomputed {fprop_v})")
        if o is not None and o_v != o:
            reasons.append(f"BOOKED_PRICE_NOT_BEST(slate {o} vs {o_v})")
    pv_s = _f(p.get("p_vote"))
    on_vote = bool(prof.get("pick_edge_on_vote"))
    if on_vote:
        # §19.7: edge = p_vote − fair is the gate; edge_val = p_val − fair (p) is reported separately.
        if pv_s is not None and fair_s is not None and not _close(edge_s, pv_s - fair_s):
            reasons.append(f"EDGE_ARITH(edge {edge_s} != p_vote - fair {pv_s - fair_s})")
        ev_v = _f(p.get("edge_val"))
        if ev_v is None:
            reasons.append("EDGE_VAL_MISSING")
        elif p_s is not None and fair_s is not None and not _close(ev_v, p_s - fair_s):
            reasons.append(f"EDGE_VAL_ARITH(edge_val {ev_v} != p - fair {p_s - fair_s})")
    elif p_s is not None and fair_s is not None and not _close(edge_s, p_s - fair_s):
        reasons.append(f"EDGE_ARITH(edge {edge_s} != p - fair {p_s - fair_s if p_s is not None else None})")
    if edge_s is None or edge_s < G_["edge_min"] - TOL:
        reasons.append(f"EDGE_GATE(edge {edge_s} < {G_['edge_min']})")
    if shr is not None:
        # §17.1: p is the value probability p_val; p_vote drives the veto, flags and groups.
        reasons.extend(shrink_check(p, row, P, prof, shr, fair_s, p_s))
    elif edge_s is None or abs(edge_s) > G_["veto_abs_gap"] + TOL:
        reasons.append(f"VETO_GATE(|edge| {edge_s} > {G_['veto_abs_gap']})")
    p_floor = pv_s if on_vote else p_s  # §19.7: probability floor on p_vote
    if p_floor is None or p_floor < G_["p_min"] - TOL:
        reasons.append(f"P_GATE({'p_vote' if on_vote else 'p'} {p_floor} < {G_['p_min']})")
    ev_s = _f(p.get("ev"))
    if ev_s is not None and p_s is not None and o is not None:
        q = _f(p.get("push")) or 0.0
        if not _close(ev_s, p_s * (1 - q) * o + q - 1):
            reasons.append(f"EV_ARITH(ev {ev_s} != {p_s * (1 - q) * o + q - 1})")
    if prof["ev_gate"]:
        reasons.extend(ev_gate_check(p, P, prof, bent, fair_s, p_s, o))
    pf = p.get("per_family")
    app = list(p.get("applicable") or [])
    if isinstance(pf, dict) and fair_s is not None:
        gthr = fair_s + P["flags"]["green_margin"]
        othr = fair_s - P["flags"]["oppose_margin"]
        grn, opp = [], []
        for n in app:
            v = pf.get(n)
            v = _family_p(v)
            if v is None:
                reasons.append(f"FLAG_INPUT_MISSING({n})")
                continue
            if v >= gthr:
                grn.append(n)
            elif v <= othr:
                opp.append(n)
        if set(grn) != set(p.get("green") or []):
            reasons.append(f"GREEN_RECOMPUTE(slate {sorted(p.get('green') or [])} vs {sorted(grn)})")
        if set(opp) != set(p.get("opposing") or []):
            reasons.append(f"OPPOSING_RECOMPUTE(slate {sorted(p.get('opposing') or [])} vs {sorted(opp)})")
    tier = p.get("tier")
    if prof["evidence_groups"]:
        reasons.extend(group_tier_check(p, P, prof))
    else:
        g, a, op = len(p.get("green") or []), len(app), len(p.get("opposing") or [])
        if tier == "STRONG":
            if not (g >= G_["strong_min_flags"] and op <= G_["strong_max_opposing"]):
                reasons.append(f"TIER_FLAGS(STRONG with {g} green, {op} opposing)")
        elif tier == "SUPPORTED":
            if not (a >= G_["supported_min_applicable"] and g == a and op == 0):
                reasons.append(f"TIER_FLAGS(SUPPORTED with {g} of {a} green, {op} opposing)")
        else:
            reasons.append(f"TIER_UNKNOWN({tier})")
    # WP-2.1: re-derive the displayed stake; never trust the number on the row.
    want, got = ST.check_row(p, G_["ev_min"])
    if want is not None and abs(want - float(got)) > 1e-9:
        reasons.append(f"STAKE_ARITH(stake {got:g} != {want:g} from p_gate/ev_pick)")
    return reasons


def expected_shrink_class(row, prof) -> str:
    """§17.2 class of a universe row: A for every AH rung, C corners, H half-grid rows, else R/G."""
    if row["cat"] == "Asian Handicap":
        return "A" if prof.get("ah_class") else "R"
    if row["cls"] == "C":
        return "C"
    if row["id"] in mt.HALF_ROW_IDS:
        return "H"
    return row["cls"]


def shrink_check(p, row, P, prof, shr, fair_s, p_s) -> list:
    """§17.1/§17.2 value-probability checks on the stated fields:
    shrink_class = the label's class; w = the verifier's w_k for that class (params +
    method_state); p (= p_val) = fair-anchored shrink of the stated p_raw with that w;
    veto |p_vote − fair| ≤ veto_abs_gap; edge_vote = p_vote − fair when stated."""
    G_ = P["gates"]
    miss = [k for k in ("p_raw", "p_vote", "w", "shrink_class") if p.get(k) is None]
    if miss:
        return [f"SHRINK_INPUT_MISSING({', '.join(miss)})"]
    out = []
    k_exp = expected_shrink_class(row, prof)
    if p.get("shrink_class") != k_exp:
        out.append(f"SHRINK_CLASS_MISMATCH(slate {p.get('shrink_class')} vs {k_exp})")
    w_exp = shr[k_exp]["w_used"]
    w_s = _f(p.get("w"))
    if not _close(w_s, w_exp):
        out.append(f"SHRINK_W_MISMATCH(slate w {w_s} vs w_{k_exp} {w_exp} ({shr[k_exp]['source']}))")
    p_raw, p_vote = _f(p.get("p_raw")), _f(p.get("p_vote"))
    if fair_s is not None and p_raw is not None:
        p_val = mt.shrink_value(p_raw, fair_s, w_exp, P)
        if not _close(p_s, p_val):
            hint = ""
            if _close(p_s, p_vote) or _close(p_s, p_raw):
                hint = "; stated p is the UNSHRUNK " + (
                    "p_vote (= p_raw)" if _close(p_s, p_vote) and _close(p_s, p_raw)
                    else ("p_vote" if _close(p_s, p_vote) else "p_raw"))
            out.append(f"P_VAL_MISMATCH(stated p {p_s} != p_val {p_val} = p_raw {p_raw} shrunk toward fair "
                       f"{fair_s} with w_{k_exp} {w_exp}{hint})")
    if p_vote is None or fair_s is None or abs(p_vote - fair_s) > G_["veto_abs_gap"] + TOL:
        out.append(f"VETO_GATE(|p_vote - fair| {None if p_vote is None or fair_s is None else p_vote - fair_s} "
                   f"> {G_['veto_abs_gap']})")
    ev_s = _f(p.get("edge_vote"))
    if ev_s is not None and p_vote is not None and fair_s is not None and not _close(ev_s, p_vote - fair_s):
        out.append(f"EDGE_VOTE_ARITH(edge_vote {ev_s} != p_vote - fair {p_vote - fair_s})")
    return out


def shrink_stamp_check(slate, shr, min_n) -> list:
    """§17.2 stamp: the slate's `shrink` {k: {w_used, source, n}} equals the verifier's."""
    st = slate.get("shrink")
    if not isinstance(st, dict):
        return ["SHRINK_STAMP_MISSING"]
    out = []
    for k, v in shr.items():
        e = st.get(k)
        if not isinstance(e, dict):
            out.append(f"SHRINK_STAMP_MISMATCH({k}: missing)")
            continue
        # n: exact for a learned ("outcomes") weight; for an interim weight the spec does not say what n
        # stands at, so absent / null / 0 / any n below outcomes_min_n all describe "no usable fit".
        en = _f(e.get("n"))
        n_ok = en == v["n"] if v["source"] == "outcomes" else (en is None or en < min_n)
        if not _close(_f(e.get("w_used")), v["w_used"]) or e.get("source") != v["source"] or not n_ok:
            out.append(f"SHRINK_STAMP_MISMATCH({k}: slate {e} vs {v})")
    return out


def slips_meta_check(slate, picks, P, prof) -> list:
    """§17.3 slips_meta: max_legs = the slip's leg limit, optional_long_shot only for ACCA39/FULL,
    book_by_default false for long shots (params), fair_joint = Π fair and p_joint = Π p over
    the slip's legs (legs resolved by (eventId, type_key) against picks and record candidates)."""
    meta = slate.get("slips_meta")
    if not isinstance(meta, dict):
        return ["SLIPS_META_MISSING"]
    lims = mt.slip_limits(P, prof)
    vals = {}
    for r in slate.get("records") or []:
        for c in (r.get("candidates") or []) if isinstance(r, dict) else []:
            vals[(r.get("eventId"), c.get("type_key"))] = (_f(c.get("fair")), _f(c.get("p")))
    for q in picks:
        vals[(q.get("eventId"), q.get("type_key"))] = (_f(q.get("fair")), _f(q.get("p")))
    out = []
    raw = slate.get("slips") if isinstance(slate.get("slips"), dict) else {}
    for kind in lims:
        m = meta.get(kind)
        if not isinstance(m, dict):
            out.append(f"SLIPS_META_MISMATCH({kind}: missing)")
            continue
        ls = kind in mt.LONG_SHOT_SLIPS
        exp = {"max_legs": lims[kind], "optional_long_shot": ls,
               "book_by_default": bool(P["reference_profile"]["long_shots"]["book_by_default"]) if ls else True}
        for f, v in exp.items():
            if m.get(f) != v:
                out.append(f"SLIPS_META_MISMATCH({kind}.{f}: slate {m.get(f)} vs {v})")
        legs = raw.get(kind) or []
        fj = pj = None
        ok = True
        if legs:
            fj = pj = 1.0
            for leg in legs:
                key = (leg.get("eventId"), leg.get("type_key")) if isinstance(leg, dict) else None
                fp = vals.get(key) if key else None
                if fp is None or None in fp:
                    ok = False
                    break
                fj *= fp[0]
                pj *= fp[1]
        if not ok:
            continue  # leg values not resolvable from the slate: joint products not checkable
        for f, v in (("fair_joint", fj), ("p_joint", pj)):
            sv = _f(m.get(f))
            # relative tolerance: a 39-leg product is ~1e-13, below the absolute NUM_TOL
            if (v is None) != (sv is None) or (v is not None and abs(sv - v) > NUM_TOL * abs(v)):
                out.append(f"SLIPS_META_MISMATCH({kind}.{f}: slate {m.get(f)} vs {v})")
    return out


def goal_rich_map(sidecar, P, prof) -> dict:
    """§9.5 goal-rich per eventId from the sidecar alone (tier A by leagueId, tier B by slate mean)."""
    fx = [{"ev": e} for e in sidecar.get("events") or []]
    mt.goal_rich_labels(fx, P, prof)
    return {r["ev"].get("eventId"): r["goal_rich"] for r in fx}


def calibration_check(slate, d, prof) -> list:
    """§19.4 / §19.1 slate stamps vs the verifier: (H, rho, S, kappa) and the recalibration source / b."""
    out = []
    sc, mc = slate.get("calibration") or {}, d["calibration"]
    keys = ("H", "rho", "S") + (("kappa",) if prof.get("strength_gap") else ())
    for k in keys:
        if k not in sc:
            out.append(f"CALIBRATION_STAMP_MISSING({k})")
        elif not _close(_f(sc.get(k)), mc.get(k)):
            out.append(f"CALIBRATION_MISMATCH({k}: slate {sc.get(k)} vs verifier {mc.get(k)})")
    if prof.get("identity_votes") and isinstance(d.get("recalibration"), dict):
        sr = slate.get("recalibration") or {}
        for k, v in d["recalibration"].items():
            e = sr.get(k) if isinstance(sr.get(k), dict) else None
            if e is None or e.get("source") != v["source"] or not _close(_f(e.get("b")), v["b"]):
                out.append(f"RECALIBRATION_MISMATCH({k}: slate {e} vs verifier source {v['source']} b {v['b']})")
    return out


def _pk_ident(p) -> tuple:
    """``(market_id, label)`` of a pick row, whichever it carries.

    The verifier's own output rows carry a label (``market`` / ``type_key``)
    while the derived records carry a ``market_id``, so comparing "the same bet"
    needs both halves: ids when both sides have one, labels when they do not.
    """
    p = p if isinstance(p, dict) else {}
    mid = p.get("market_id")
    label = p.get("type_key") or p.get("market")
    return (mid or None, label or None)


def _same_bet(a: tuple, b: tuple) -> bool:
    """True when two pick rows are the same bet (or cannot be told apart)."""
    am, al = a
    bm, bl = b
    if am and bm:
        return am == bm
    if al and bl:
        return al == bl
    return True


def _slate_picks(slate) -> list[tuple]:
    """``[(eventId, (market_id, label))]`` in the engine's board order.

    The identity is needed to tell an ORDER difference from a PICK difference; a
    slate that carries no market identity at all (the shape the v19 unit tests
    build) yields ``(None, None)`` and the check falls back to positional
    comparison.
    """
    if isinstance(slate.get("picks"), list) and slate["picks"]:
        return [(p.get("eventId"), _pk_ident(p))
                for p in slate["picks"] if isinstance(p, dict)]
    pos = []
    for r in slate.get("records") or []:
        if not isinstance(r, dict):
            continue
        pk = r.get("pick") if isinstance(r.get("pick"), dict) else {}
        rp = pk.get("rank") if isinstance(pk.get("rank"), dict) else None
        if isinstance(rp, dict) and rp.get("position") is not None:
            pos.append((rp["position"], r.get("eventId"), _pk_ident(pk)))
    return [(e, ident) for _, e, ident in sorted(pos, key=lambda t: t[0])]


def rank_order_check(slate, d, share_max: float = 0.25, notes: list | None = None) -> list:
    """§19.6 K_f: the engine's board order must agree with the verifier's ranked order.

    [2026-10-22 owner audit] This compared the two orders position by position
    and failed on the first difference — on the 2026-10-22 board that was one
    swap at position 19 of 20 between two legs that both ship, and it turned the
    whole verifier banner red. Two independent engines that agree on the legs
    but break a tie differently are not a defect; the invariant is that they
    RANK alike, within the same tolerance the method-disagreement gate already
    uses. Material disagreement (share > ``share_max`` of the common board, i.e.
    a re-ordering that changes which legs are at the top) still fails.

    [2026-10-23 owner ruling] The comparison ALSO has to be between the same
    bets. The engine refuses a market the contract cannot name (R8) and an Under
    leg other than Under 3.5/4.5 (R9) before it picks, so on those fixtures it
    takes its next eligible market; the verifier's independent selection never
    learnt those two guards and keeps the refused leg (measured on the
    2026-10-18 replay: it wanted `ou_u3`, an Under 3, where the engine shipped
    `cor_t_o95`). Comparing positions across DIFFERENT bets reported 37 of 38
    positions differing — a 0.974 share — on a card where, restricted to the 31
    fixtures both sides priced the same way, the two orders were IDENTICAL (0 of
    31 differing). A pick difference belongs to the pick-level checks
    (`_method_diff` / `ENGINE_MISMATCH`), which compare the engine's own pick;
    an order difference belongs here. So: compare the legs both sides agree on,
    and SAY how many were set aside and why — never silently.
    """
    eng_rows = _slate_picks(slate)
    eng = [e for e, _ in eng_rows]
    vpick = {r["eventId"]: (r.get("pick") or {}) for r in d["ranked"] if isinstance(r, dict)}
    mine = [r["eventId"] for r in d["ranked"]]
    both = set(eng) & set(mine)
    same = {e for e, ident in eng_rows if e in both and _same_bet(ident, _pk_ident(vpick.get(e)))}
    same &= both
    a = [e for e in eng if e in same]
    b = [e for e in mine if e in same]
    if not a:
        return []
    set_aside = len(both - same)
    if set_aside and notes is not None:
        notes.append(
            f"RANK_SCOPE: {set_aside} of {len(both)} common fixture(s) picked a different "
            f"market on each side (the engine takes the next market the contract allows, the "
            f"verifier keeps the refused leg); order compared on the {len(a)} same-market leg(s) "
            f"and those picks are judged by the pick-level checks")
    if a == b:
        return []
    displaced = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
    share = len(displaced) / len(a)
    i = displaced[0]
    msg = (f"RANK_ORDER(K_f order differs at position {i + 1}: engine {a[i]}, "
           f"verifier {b[i]}; {len(displaced)} of {len(a)} positions differ, share {share:.3f})")
    if share <= share_max:
        if notes is not None:
            notes.append(msg + " — within the disagreement tolerance, both legs ship")
        return []
    return [msg + f" > {share_max:.2f}"]


def _family_p(v):
    """The family probability flags are decided on: §6.5 p_debiased (reference) or the
    §16.4 recalibrated value (accepted under any of the names below)."""
    if isinstance(v, dict):
        for k in ("p_debiased", "p_recal", "p_cal", "p"):
            if _f(v.get(k)) is not None:
                return _f(v.get(k))
        return None
    return _f(v)


def _draw_vote_from_stated(p, P, prof):
    """§18.5: the Draw group of a DC 'Home or Away' pick, rebuilt from its stated dc12_screen checks."""
    if not (prof and prof.get("dc12")) or p.get("cat") != "Double Chance" or p.get("side") != "Home or Away":
        return None
    st = p.get("dc12_screen")
    if not isinstance(st, dict):
        return "missing"
    from .slips18 import draw_vote
    chk = st.get("checks") or {}
    ev_n = sum(1 for v in chk.values() if v in ("pass", "fail"))
    passed = ev_n >= P["dc12"]["min_evaluable"] and not any(v == "fail" for v in chk.values())
    return draw_vote({"checks": chk, "passed": passed})


def group_tier_check(p, P, prof=None) -> list:
    """§16.3 group-tier consistency: evidence-group votes rebuilt from the pick's family
    green / opposing / applicable lists must support the stated tier; group lists or
    counts the slate states must match the rebuilt ones.

    §23: corner picks (market_id with a corner prefix) carry corner data groups,
    not evidence groups — their votes are checked against the stated per-group
    votes instead."""
    mid = p.get("market_id") or ""
    pfx = ((P.get("allowed_markets") or {}).get("corner_prefixes") or [])
    if any(mid.startswith(x) for x in pfx) or p.get("cat") in (
            "Corners - Over/Under", "Home Team Total Corners", "Away Team Total Corners"):
        return corner_group_check(p, P)
    out = []
    gv = mt.group_votes(p.get("applicable") or [], p.get("green") or [], p.get("opposing") or [], P)
    dv = _draw_vote_from_stated(p, P, prof)
    if dv == "missing":
        out.append("DC12_SCREEN_MISSING")
    elif dv is not None:
        gv.append({"group": "Draw", "vote": dv})
    grn = [g["group"] for g in gv if g["vote"] == "green"]
    opp = [g["group"] for g in gv if g["vote"] == "opposing"]
    app = [g["group"] for g in gv]
    for key, mine in (("green_groups", grn), ("opposing_groups", opp), ("applicable_groups", app)):
        st = p.get(key)
        if st is None:
            continue
        if isinstance(st, (int, float)) and not isinstance(st, bool):
            if int(st) != len(mine):
                out.append(f"GROUP_RECOMPUTE({key}: slate {st} vs {len(mine)})")
        elif set(st) != set(mine):
            out.append(f"GROUP_RECOMPUTE({key}: slate {sorted(st)} vs {sorted(mine)})")
    strong, supp = mt.flag_tiers(len(grn), len(opp), len(app), P, True)
    tier = p.get("tier")
    if tier == "STRONG" and not strong:
        out.append(f"TIER_GROUPS(STRONG with {len(grn)} of {len(app)} groups green, {len(opp)} opposing)")
    elif tier == "SUPPORTED" and not supp:
        out.append(f"TIER_GROUPS(SUPPORTED with {len(grn)} of {len(app)} groups green, {len(opp)} opposing)")
    elif tier not in ("STRONG", "SUPPORTED"):
        out.append(f"TIER_UNKNOWN({tier})")
    return out


def corner_group_check(p, P) -> list:
    """§23 corner-tier consistency: the pick's corner-group green / opposing /
    applicable lists must match its stated per-group votes and support the
    stated tier (flag thresholds, not evidence-group mapping)."""
    out = []
    pf = p.get("per_family") if isinstance(p.get("per_family"), dict) else {}
    app = list(p.get("applicable") or [])
    grn = [n for n in app if isinstance(pf.get(n), dict) and pf[n].get("vote") == "green"]
    opp = [n for n in app if isinstance(pf.get(n), dict) and pf[n].get("vote") == "opposing"]
    if set(grn) != set(p.get("green") or []):
        out.append(f"GREEN_RECOMPUTE(slate {sorted(p.get('green') or [])} vs {sorted(grn)})")
    if set(opp) != set(p.get("opposing") or []):
        out.append(f"OPPOSING_RECOMPUTE(slate {sorted(p.get('opposing') or [])} vs {sorted(opp)})")
    for key, mine in (("green_groups", grn), ("opposing_groups", opp), ("applicable_groups", app)):
        st = p.get(key)
        if st is None:
            continue
        if isinstance(st, (int, float)) and not isinstance(st, bool):
            if int(st) != len(mine):
                out.append(f"GROUP_RECOMPUTE({key}: slate {st} vs {len(mine)})")
        elif set(st) != set(mine):
            out.append(f"GROUP_RECOMPUTE({key}: slate {sorted(st)} vs {sorted(mine)})")
    strong, supp = mt.flag_tiers(len(grn), len(opp), len(app), P, True)
    tier = p.get("tier")
    if tier == "STRONG" and not strong:
        out.append(f"TIER_GROUPS(STRONG with {len(grn)} of {len(app)} groups green, {len(opp)} opposing)")
    elif tier == "SUPPORTED" and not supp:
        out.append(f"TIER_GROUPS(SUPPORTED with {len(grn)} of {len(app)} groups green, {len(opp)} opposing)")
    elif tier not in ("STRONG", "SUPPORTED"):
        out.append(f"TIER_UNKNOWN({tier})")
    return out


def ev_gate_check(p, P, prof, bent, fair_s, p_s, o) -> list:
    """§16.6 EV-gate recomputation: c from the pick's p and fair with (α, β), EV_gate at
    the booked odds (book_as.odds, else odds). DROP when EV_gate < ev_min; a stated c or
    ev_gate must match the recomputation."""
    if fair_s is None or p_s is None:
        return ["EV_GATE_INPUT_MISSING"]
    ba = p.get("book_as") if isinstance(p.get("book_as"), dict) else {}
    ob = _f(ba.get("odds")) or o
    if ob is None:
        return ["EV_GATE_INPUT_MISSING(odds)"]
    q = _f(p.get("push")) or 0.0
    a, b = (bent["alpha"], bent["beta"]) if (prof["benter"] and bent) else (1.0, 0.0)
    c = mt.benter_c(p_s, fair_s, a, b)
    evg = c * (1 - q) * ob + q - 1  # §16.6 EV on c (display field ev_gate)
    evp = evg
    on_vote = mt.ev_gate_on_vote(prof, bent)
    if on_vote:
        # §23.10 D3 (amended): the pick gate tests EV on p_vote until Benter is fitted ("auto").
        pv = _f(p.get("p_vote"))
        if pv is None:
            return ["EV_GATE_INPUT_MISSING(p_vote)"]
        evp = pv * (1 - q) * ob + q - 1
    out = []
    c_s, evg_s, evp_s = _f(p.get("c")), _f(p.get("ev_gate")), _f(p.get("ev_pick"))
    if c_s is not None and not _close(c_s, c):
        out.append(f"BENTER_C_ARITH(c {c_s} != {c})")
    if evg_s is not None and not _close(evg_s, evg):
        out.append(f"EV_GATE_ARITH(ev_gate {evg_s} != {evg})")
    if evp_s is not None and not _close(evp_s, evp):
        out.append(f"EV_PICK_ARITH(ev_pick {evp_s} != {evp})")
    src_s = p.get("ev_gate_source")
    if src_s is not None and src_s != ("p_vote" if on_vote else "c"):
        out.append(f"EV_GATE_SOURCE(slate {src_s} vs {'p_vote' if on_vote else 'c'})")
    pg_s = _f(p.get("p_gate"))                   # §23.11 (D1): the staking probability
    if pg_s is not None and not _close(pg_s, pv if on_vote else c):
        out.append(f"P_GATE_ARITH(p_gate {pg_s} != {pv if on_vote else c})")
    # §19.3: with benter.ev_gate_picks = false the gate is arithmetic only (staking still requires it).
    if prof.get("ev_gate_picks", True) and evp < P["gates"]["ev_min"] - TOL:
        out.append(f"EV_GATE(ev_{'pick' if on_vote else 'gate'} {evp:.6f} < {P['gates']['ev_min']})")
    return out


def bound_market_check(p, row, legs, P) -> list:
    """§10.7(3) for every booked leg of this pick."""
    reasons = []
    if row is None:
        return reasons
    pr = row["price"]
    if row["id"] in _OBSERVED_BIND:
        exp_m, exp_s = _OBSERVED_BIND[row["id"]]
    elif pr["kind"] == "ah":
        exp_m, exp_s = "Handicap", row["side"]
    else:
        trip = _feed_triple(p, row)
        exp_m, exp_s = trip[0], trip[2]
    for leg in legs:
        bm, bs = leg.get("sportyMarket"), leg.get("selectionLabel")
        ok_m = bm == exp_m
        if pr["kind"] == "ah":
            # AH binding not yet observed (spec §10.7(3)); accept the allMarkets label of the same handicap value.
            h = _hcp_value(bs or "", row["price"]["side"].capitalize())
            sh = _hcp_value(row["side"], row["price"]["side"].capitalize())
            ok_s = h is not None and sh is not None and h == sh
            ok_m = bm in ("Handicap", "Asian Handicap")
        else:
            ok_s = bs == exp_s
        if not (ok_m and ok_s):
            reasons.append(f"WRONG_MARKET_BOUND(bound {bm} / {bs}, expected {exp_m} / {exp_s})")
        bat = leg.get("booked_at")
        if bat:
            try:
                ko = parse_iso(p.get("kickoff_utc") or "").timestamp()
                if ko - parse_iso(bat).timestamp() < P["kickoff"]["booking_min_minutes"] * 60:
                    reasons.append("BOOKED_TOO_CLOSE_TO_KICKOFF")
            except (TypeError, ValueError, AttributeError):
                pass
    return reasons


def slip_checks(slips, picks_by_id, P, prof) -> dict:
    """§11.2(6). Returns {eventId: [reasons]} for legs that break a slip limit."""
    out: dict = {}
    # Per-type cap: the frozen reference_profile.type_cap (§13.1); the live seven
    # profile has no cap and never reaches here (its slips are checks7's).
    # The retired 2026-10-14.2 cap key may be absent: fall back to the frozen value.
    cmax = (P["reference_profile"]["type_cap"] if prof.get("name") == "reference"
            else P["caps"].get("max_same_market_per_slip", P["reference_profile"]["type_cap"]))
    lims = mt.slip_limits(P, prof)  # §17.3: GOALS / GOALRICH = slips.<kind>.max_legs (normative)
    ex = mt.goal_cap_exempt(P, prof)  # §17.3: goal markets exempt from the per-type cap
    for name, ids in slips.items():
        limit = lims.get(name, P["caps"]["max_picks"])
        counts: dict = {}
        seen = set()
        for i, eid in enumerate(ids):
            if eid in seen:
                out.setdefault(eid, []).append(f"SLIP_DUPLICATE_FIXTURE({name})")
                continue
            seen.add(eid)
            if limit is not None and i >= limit:
                out.setdefault(eid, []).append(f"SLIP_OVER_LIMIT({name} > {limit})")
            p = picks_by_id.get(eid)
            if p is None:
                out.setdefault(eid, []).append(f"SLIP_LEG_NOT_A_PICK({name})")
                continue
            if name in MONEY_SLIPS and prof["type_caps"]:
                row = row_for_label(p.get("cat"), p.get("side"), P, prof)
                if row is not None and not (ex and mt.is_goal_market(row["cat"], row["side"], row.get("id"))):
                    ct = expected_cap_type(row)
                    counts[ct] = counts.get(ct, 0) + 1
                    if counts[ct] > cmax:
                        out.setdefault(eid, []).append(f"SLIP_TYPE_CAP({name}: {ct} > {cmax})")
    return out


# ---------------------------------------------------------------------------
# Verdict
# ---------------------------------------------------------------------------

#: Exact money-line equivalents of the Asian Handicap rungs the engine prices.
#:
#: [2026-10-22 owner audit, R3 close-out] Three of the board's 37 picks shipped
#: SAFETY_ONLY ("No second check") because the verifier had no candidate row for
#: an AH rung — yet an AH rung at 0 or ±0.5 IS one of the money lines it does
#: price, bet for bet:
#:
#:   Home (+0.5) = 1X   Away (+0.5) = X2   Home (0) = DNB Home
#:   Away (0)    = DNB Away              Home (-0.5) = 1X2 Home   Away (-0.5) = 1X2 Away
#:
#: Comparing the two engines' probability for the same event set is a real
#: second check, not a rubber stamp: the verifier's number comes from its own
#: grid and its own de-vig. A rung with no equivalent (e.g. +1.5, which is not a
#: single money line) keeps METHOD_UNMODELLED.
AH_EQUIVALENT = {
    "Asian Handicap Home (+0.5)": "Double Chance Home or Draw",
    "Asian Handicap Away (+0.5)": "Double Chance Draw or Away",
    "Asian Handicap Home (0)": "Draw No Bet Home",
    "Asian Handicap Away (0)": "Draw No Bet Away",
    "Asian Handicap Home (-0.5)": "1X2 Home",
    "Asian Handicap Away (-0.5)": "1X2 Away",
}

#: How far apart the two engines' probabilities may sit on an equivalent bet.
AH_EQUIV_TOL = 0.02


def ah_equivalent_type(p) -> str | None:
    """The money line whose outcome set equals this pick's, or None."""
    return AH_EQUIVALENT.get(str((p or {}).get("type_key") or "")) or AH_EQUIVALENT.get(
        str((p or {}).get("label") or ""))


def _method_diff(p, vp) -> list:
    """Compare an engine pick with the verifier's pick for the same fixture."""
    if vp is None:
        return ["METHOD_DISAGREE(verifier: NO BET)"]
    diffs = []
    if p.get("type_key") != vp["type_key"]:
        diffs.append(f"METHOD_DISAGREE(market: engine {p.get('type_key')}, verifier {vp['type_key']})")
    elif p.get("tier") != vp["tier"]:
        diffs.append(f"METHOD_DISAGREE(tier: engine {p.get('tier')}, verifier {vp['tier']})")
    else:
        for k_e, k_v in (("green", "green"), ("opposing", "opposing"), ("applicable", "applicable")):
            if list(p.get(k_e) or []) != list(vp[k_v]) and set(p.get(k_e) or []) != set(vp[k_v]):
                diffs.append(f"METHOD_DISAGREE({k_e}: engine {p.get(k_e)}, verifier {vp[k_v]})")
        for k in ("fair", "p", "edge", "p_vote"):
            if k not in vp:
                continue
            if not _close(_f(p.get(k)), vp[k]):
                diffs.append(f"METHOD_DISAGREE({k}: engine {p.get(k)}, verifier {vp[k]})")
    return diffs


def _pick_unmodelled(p, mids, P, prof) -> bool:
    """[2026-10-21] True when the engine's pick market is one this verifier never
    generates a candidate row for (the engine's candidate universe minus ours).

    Such a pick cannot be judged for SELECTION: the verifier has no row to score, so
    calling it a METHOD disagreement would assert a verdict it never computed. It is
    the same class as `LABEL_UNKNOWN` (pick) and `SLIP_UNMODELLED` (slip 12) and is
    reported as `METHOD_UNMODELLED`, a label. Every §11.2 safety check on the pick
    still runs and still DROPs — a not-allowed or restricted market is caught there,
    not here.
    """
    if not mids:
        return False
    mid = p.get("market_id")
    if mid is not None:
        return mid in mids
    return row_for_label(p.get("cat"), p.get("side"), P, prof) is None


# [2026-10-21 parity] How far the caller's clock may drift from the slate's own
# ``NOW`` before the report says so. Advisory: the alert changes no verdict, it
# explains one.
CLOCK_SKEW_ALERT_MINUTES = 30


def clock_skew_alert(slate: dict, now) -> list:
    """[] or one CLOCK_MISMATCH line comparing the slate's ``NOW`` with the verify clock.

    A slate verified at a clock far from its own stamp is not a policy signal: the
    engine's OPEN/CLOSED set is re-derived at the caller's clock, so different
    fixtures are analysable, ``calibrate()`` fits a different target set, and every
    vote, flag, edge and eligible pool moves with the fit. On 2026-10-21 the 16:43
    slate checked at the 11:24 board clock reported disagreement.share 0.983, of
    which 0.68 (26 fixtures the engine had already closed) was this skew alone --
    .tmp/analysis/PARITY_2026-10-21.md section 2. Saying so turns a phantom policy
    divergence into the artifact mismatch it is.
    """
    stamp = slate.get("NOW")
    if not isinstance(stamp, str) or not stamp.strip():
        return []
    try:
        own = parse_iso(stamp)
    except (TypeError, ValueError):
        return []
    skew = (now - own).total_seconds() / 60.0
    if abs(skew) < CLOCK_SKEW_ALERT_MINUTES:
        return []
    return [f"CLOCK_MISMATCH(slate NOW {stamp} vs verified at {now.isoformat()}: {skew:+.0f} min. "
            f"The analysed set and the calibration fit follow the verification clock, so a "
            f"disagreement share computed here can be an artifact mismatch, not a method one)"]


def _sha_of(slate):
    """The engine's stamped method_state sha256 (top level, else the first record that
    carries it); null or absent -> None."""
    if "method_state_sha256" in slate:
        return slate.get("method_state_sha256") or None
    for r in slate.get("records") or []:
        if isinstance(r, dict) and "method_state_sha256" in r:
            return r.get("method_state_sha256") or None
    return None


def _slip_leg_drop_alert(drops, limit: int = 10) -> str:
    """The SLIP_LEG_DROP sentence: every dropped leg named, and why.

    [2026-10-22 WP-2] The old message printed a Python list repr of `(slip,
    eventId)` tuples: unreadable on the board, two legs of one fixture
    collapsed into one entry, and the leg's `type_key` — the only thing that
    tells two lines of the same market apart — was absent. This keeps every
    dropped leg identifiable (slip, fixture, market, the reason that deleted
    it) and says so when the list is truncated.
    """
    def _one(x):
        name = f"{x['slip']} {x['eventId']}"
        if x.get("type_key"):
            name += f" ({x['type_key']})"
        why = next((r for r in x["reasons"] if leg_reason_class(r) == "safety"), "")
        return f"{name} — {why}" if why else name

    shown = [_one(x) for x in drops[:limit]]
    more = "" if len(drops) <= limit else f"; {len(drops) - limit} further leg(s) not listed"
    return (f"SLIP_LEG_DROP: {len(drops)} slip leg(s) failed a safety check and were removed from the "
            f"code(s) that would have carried them: " + "; ".join(shown) + more)


def verify(slate: dict, sidecar: dict, P: dict, now_iso: str, profile: str = "normative", derived=None,
           state_path=None) -> dict:
    prof = resolve_profile(P, profile)
    now = parse_iso(now_iso)
    events = {e.get("eventId"): e for e in sidecar.get("events") or []}
    picks, nobet, slips, booked = normalise_slate(slate)
    alerts = []
    # [2026-10-22 owner audit] `notes` are labelled differences that are not
    # failures: two engines that agree on every fixture and pick different
    # eligible markets, or the same legs in a different order. They print under
    # the warnings so the owner sees them, and they never turn the banner red.
    notes: list[str] = []
    # [2026-10-22 R3] Asian Handicap rungs verified through their money-line
    # equivalent (see `AH_EQUIVALENT`). Provenance only; a confirmation is a PASS.
    ah_checked: list[dict] = []
    # [2026-10-21 parity] Explain a phantom divergence before reporting one: the
    # slate stamps its own NOW and this run may be verifying it at a different clock.
    alerts.extend(clock_skew_alert(slate, now))

    eng_ver = _version_of(slate)
    safety_only = eng_ver != VERIFIER_METHOD_VERSION or eng_ver != P["METHOD_VERSION"] \
        or VERIFIER_METHOD_VERSION != P["METHOD_VERSION"]
    so_reason = "VERSION_MISMATCH"
    if safety_only:
        alerts.append(f"VERSION_MISMATCH: engine {eng_ver!r}, verifier {VERIFIER_METHOD_VERSION!r}, "
                      f"params {P['METHOD_VERSION']!r} -> safety checks only, no method veto (§11.4)")
    state, my_sha = load_method_state(P, state_path)
    bent = mt.benter_params(P, prof, state)
    shr = mt.shrink_weights(P, prof, state)
    if prof.get("method_state"):
        # §16.9: a learned-state sha mismatch is treated like a METHOD_VERSION mismatch (§11.4).
        eng_sha = _sha_of(slate)
        if eng_sha != my_sha:
            safety_only, so_reason = True, ("METHOD_STATE_MISMATCH" if not safety_only else "VERSION_MISMATCH")
            alerts.append(f"METHOD_STATE_MISMATCH: engine method_state_sha256 {eng_sha!r}, verifier {my_sha!r} "
                          f"-> safety checks only, no method veto (§16.9, §11.4)")

    goal_rich = goal_rich_map(sidecar, P, prof)
    per = []  # [pick, reasons_safety, reasons_info]
    count_by_id: dict = {}
    for p in picks:
        count_by_id[p.get("eventId")] = count_by_id.get(p.get("eventId"), 0) + 1
    picks_by_id = {p.get("eventId"): p for p in picks}
    eleven = bool(prof.get("eleven_slips"))
    seven = bool(prof.get("seven"))
    # §23.7 analyst verdicts are input data: VETO = ineligible, DOWNGRADE =
    # Elite exclusion only (seven path; ignored elsewhere).
    verdicts = {}
    for container in (slate.get("analyst"), (slate.get("method") or {}).get("analyst")
                      if isinstance(slate.get("method"), dict) else None):
        if isinstance(container, dict) and isinstance(container.get("verdicts"), dict):
            verdicts.update(container["verdicts"])
    # §18: slip legs are pool candidates, not picks -> slips are verified leg by leg (checks18), not per pick.
    # §23: the seven slips likewise (checks7).
    slip_fail = {} if (eleven or seven) else slip_checks(slips, picks_by_id, P, prof)
    report_fail = []
    if shr is not None:
        # §17.2 shrink stamp and §17.3 slip report values: slate-level, they fail the run, not a pick.
        report_fail = shrink_stamp_check(slate, shr, P["shrink"]["outcomes_min_n"])
        if not eleven and not seven:
            report_fail += slips_meta_check(slate, picks, P, prof)
    leg_rows = []
    if seven:
        from . import checks7
        leg_rows, f7 = checks7.structural(slate, events, P, prof, now)
        report_fail += f7
    elif eleven:
        from . import checks18
        leg_rows, f18 = checks18.structural(slate, events, P, prof, now)
        report_fail += f18
    for x in report_fail:
        alerts.append(x)

    for p in picks:
        eid = p.get("eventId")
        safety, info = [], []
        missing = [k for k in REQUIRED if p.get(k) is None]
        if missing:
            info.append(f"MISSING_FIELDS({', '.join(missing)})")
        ev = events.get(eid)
        if ev is None:
            safety.append("UNKNOWN_EVENT")
        else:
            if p.get("kickoff_utc") is None:
                p["kickoff_utc"] = ev.get("kickoff_utc")
            safety.extend(safety_checks(p, ev, P, now, prof, bent, shr, goal_rich))
            row = row_for_label(p.get("cat"), p.get("side"), P, prof)
            safety.extend(bound_market_check(p, row, booked.get(eid, []), P))
        if count_by_id.get(eid, 0) > 1:
            safety.append("DUPLICATE_FIXTURE")
        safety.extend(slip_fail.get(eid, []))
        per.append([p, safety, info])

    # §11.3 method agreement
    mode = "SAFETY_ONLY" if safety_only else "NORMAL"
    disagree_ids: dict = {}
    unmodelled: dict = {}
    uni_stats: dict = {}
    share = None
    verifier_only = []
    if not safety_only:
        if derived is not None:
            d = derived
        else:
            # [2026-10-21] §11.3 parity: selection runs on the engine's candidate
            # universe, arithmetic stays here. See `slate_universe`.
            uni = slate_universe(slate)
            if seven:
                d = mt.derive(sidecar, P, profile, now_iso, state_path, verdicts, universe=uni)
            else:
                d = mt.derive(sidecar, P, profile, now_iso, state_path, universe=uni)
        # Markets the engine generated for a fixture that this verifier has no row
        # for (specials / AH rungs / corner 1X2 — the WS9-C surface the verifier does
        # not price). A pick there cannot be judged for SELECTION; it is a knowledge
        # gap (`METHOD_UNMODELLED`, label-only), never a disagreement. The pick's own
        # safety checks (not-allowed, restricted, odds, gates) still run and still DROP.
        unmodelled = {r["eventId"]: set(r.get("unmodelled_mids") or []) for r in d["fixtures"]}
        # [2026-10-22] The verifier's own candidate rows, by market type — the
        # pool the AH-equivalence check reads when it has no pick of its own.
        vcands = {r["eventId"]: {str(c.get("type_key")): c for c in (r.get("cands") or [])
                                 if isinstance(c, dict)}
                  for r in d["fixtures"]}
        uni_stats = d.get("engine_universe") or {}
        vpicks = {}
        for r in d["fixtures"]:
            if r.get("pick"):
                c = r["pick"]
                vpicks[r["eventId"]] = {"type_key": c["type_key"], "tier": c["tier"], "green": c["green"],
                                        "opposing": c["opposing"], "applicable": c["applicable"],
                                        "fair": c["fair"], "p": c["p"], "edge": c["edge"]}
                if "shrink_class" in c:
                    vpicks[r["eventId"]]["p_vote"] = c["p_vote"]
        eng_ids = set()
        for p, _, info in per:
            if any(x.startswith("MISSING_FIELDS") for x in info):
                continue
            eid = p.get("eventId")
            eng_ids.add(eid)
            vp = vpicks.get(eid)
            # [2026-10-22 owner audit, R3] An AH rung at 0 or +-0.5 is a money
            # line under another name. When the verifier priced that money line
            # (as its pick, or as a candidate row it chose not to pick), the rung
            # IS checkable: compare the two probabilities for the same event set.
            eq = ah_equivalent_type(p)
            if eq:
                eq_row = None
                if vp is not None and vp.get("type_key") == eq:
                    eq_row = vp
                if eq_row is None:
                    # The verifier's own pick may be a different market of the
                    # same fixture (`BHU No` on sr:match:74173258 where the
                    # engine booked `AH Away (0)`), so the candidate rows are
                    # consulted whenever the pick row is not the equivalent.
                    eq_row = (vcands.get(eid) or {}).get(eq)
                if eq_row is not None:
                    pe, pv = _f(p.get("p")), _f(eq_row.get("p"))
                    if pe is not None and pv is not None and abs(pe - pv) <= AH_EQUIV_TOL:
                        # A confirmation is a PASS: it must not enter `info`, which
                        # every pick-level consumer reads as "labelled, not checked".
                        ah_checked.append({"eventId": eid, "rung": p.get("type_key"),
                                           "moneyLine": eq, "pEngine": pe, "pVerifier": pv})
                        continue
                    if pe is not None and pv is not None:
                        disagree_ids[eid] = [
                            f"METHOD_DISAGREE(p on the same bet: engine {pe:.3f} vs verifier {pv:.3f} — "
                            f"{p.get('type_key')} vs {eq})"]
                        continue
            if vp is None and _pick_unmodelled(p, unmodelled.get(eid), P, prof):
                # [2026-10-21] knowledge gap, not a disagreement: see `_pick_unmodelled`.
                info.append(f"METHOD_UNMODELLED(market {p.get('type_key')}: "
                            f"verifier has no candidate row for it)")
                continue
            diffs = _method_diff(p, vp)
            if diffs:
                disagree_ids[eid] = diffs
        for eid in vpicks:
            if eid not in eng_ids and eid not in picks_by_id:
                verifier_only.append(eid)
        if seven:
            # §23: ordered seven-slip legs + the slate stamps (no dc12, no
            # standalone corners block — corners ride the main pool).
            m_fail, m_notes, m_per = checks7.method(slate, d, P)
            m_fail += calibration_check(slate, d, prof) + rank_order_check(
                slate, d, P["disagreement"]["engine_mismatch_share"], m_notes)
            for x in leg_rows:
                x["reasons"].extend(m_per.get((x["slip"], x["index"]), []))
            report_fail += m_fail
            alerts.extend(m_fail)
            notes.extend(m_notes)
        elif eleven:
            # §18.5 screen of a DC 'Home or Away' pick is part of the method agreement for that pick.
            fxd = {r["eventId"]: r for r in d["fixtures"]}
            for p, _, info in per:
                eid = p.get("eventId")
                if p.get("cat") == "Double Chance" and p.get("side") == "Home or Away" and (fxd.get(eid) or {}).get("dc12"):
                    dd = checks18.dc12_screen_diff(p.get("dc12_screen"), fxd[eid]["dc12"])
                    if dd:
                        disagree_ids.setdefault(eid, []).extend(dd)
            m_fail, m_per = checks18.method(slate, d, P, leg_rows)
            m_fail += calibration_check(slate, d, prof) + rank_order_check(slate, d)
            m_fail += checks18.dc12_screens(slate, d)
            if prof.get("corners_slip"):
                from . import checks20
                m_fail += checks20.records(slate, d)  # §20.10 per-record corners eligibility
            for x in leg_rows:
                x["reasons"].extend(m_per.get((x["slip"], x["index"]), []))
            report_fail += m_fail
            alerts.extend(m_fail)
        either = eng_ids | set(vpicks)
        n_dis = len(disagree_ids) + len(verifier_only)
        share = (n_dis / len(either)) if either else 0.0
        if share > P["disagreement"]["engine_mismatch_share"]:
            mode = "ENGINE_MISMATCH"
            alerts.append(f"ENGINE_MISMATCH: disagreement share {share:.3f} > {P['disagreement']['engine_mismatch_share']} "
                          f"({n_dis} of {len(either)} fixtures); safety-passing picks ship labelled ENGINE_MISMATCH (§11.3)")
        elif n_dis:
            # [2026-10-22 owner audit] A disagreement BELOW the contract threshold
            # is a labelled difference, not a warning: the picks ship LABELLED
            # either way, and printing it as a warning made a normal two-engine
            # day look broken.
            notes.append(f"METHOD_DISAGREEMENT: {n_dis} fixture(s) disagree (share {share:.3f}); engine picks "
                         f"ship LABELLED (not dropped): {sorted(disagree_ids)}; "
                         f"verifier-only picks: {sorted(verifier_only)}")

    out = []
    for p, safety, info in per:
        eid = p.get("eventId")
        # A verifier knowledge gap (`SOFT_PICK_PREFIXES`) labels the pick; only a
        # proven failure drops it. Before this split, an allowed market the
        # verifier had no row for (Total Booking Points, Corners 1X2) or an
        # incomputable fair deleted the pick outright.
        soft = [r for r in safety if r.startswith(SOFT_PICK_PREFIXES)]
        hard = [r for r in safety if not r.startswith(SOFT_PICK_PREFIXES)]
        reasons = list(safety)
        if hard:
            verdict = "DROP"
        elif soft:
            verdict, reasons = "SAFETY_ONLY", soft + list(info)
        elif mode == "SAFETY_ONLY":
            verdict, reasons = "SAFETY_ONLY", [so_reason] + info
        elif info:
            verdict, reasons = "SAFETY_ONLY", info
        elif mode == "ENGINE_MISMATCH":
            verdict, reasons = "SAFETY_ONLY", ["ENGINE_MISMATCH"] + disagree_ids.get(eid, [])
        # [2026-10-21 owner ruling — P1, closed 2026-10-22] A method disagreement
        # LABELS, it never deletes. §11.3 parity: the mode-level ENGINE_MISMATCH
        # (share > threshold) already ships its picks as SAFETY_ONLY, and the
        # agreement side of the same question must not be harsher just because
        # the count fell the other side of the line.
        #
        # The measured cost of the old DROP is what settled it (31 picks,
        # mode=NORMAL, .tmp/verify_ownclock_post.json): 6 DROPs, of which only
        # four were numeric ticks on one market (Under 2.5, |Δp| <= 0.003,
        # edge <= 0.015) and TWO were market-level divergences — the verifier's
        # own derive preferred a different MARKET for the same fixture
        # (sr:match:72341308 2nd-Half DC Draw-or-Away vs O/U Under 2.5;
        # sr:match:73773738 AH Home -0.5 vs 1X2 Home). Deleting a priced,
        # booked pick because the verifier's method would have chosen another
        # market is not a safety act: nothing about the pick is unsafe, and the
        # verifier has no standing to overrule the engine's market selection.
        #
        # It was also load-bearing by accident: disagreement.share sat EXACTLY
        # on the 0.250 threshold (8/32) and the mode test above is `>` not `>=`,
        # so a single extra disagreement flipped all six from DROP to
        # SAFETY_ONLY. A delete/label boundary that turns on `>` versus `>=` is
        # not a policy anyone chose — hence this ruling rather than inheriting
        # it. A proven SAFETY failure still DROPs (the `hard` branch above).
        elif eid in disagree_ids:
            verdict, reasons = "SAFETY_ONLY", disagree_ids[eid]
        else:
            verdict = "PASS"
        if hard and info:
            reasons += info
        out.append({"eventId": eid, "market": p.get("type_key"), "verdict": verdict, "reasons": reasons})

    # [2026-10-22 P1] No pick can carry a METHOD_DISAGREE reason AND a DROP
    # verdict any more (the disagreement branch labels), so a DROP here is by
    # construction a §11.2 safety failure. The `METHOD_DISAGREE` exclusion is
    # kept as a guard against a future branch reintroducing the old coupling.
    drops = [o for o in out if o["verdict"] == "DROP" and not o["reasons"][0].startswith("METHOD_DISAGREE")]
    if drops:
        alerts.append(f"SAFETY_DROP: {len(drops)} pick(s) failed §11.2 safety checks: {sorted(str(o['eventId']) for o in drops)}")
    summary = {"total": len(out), "PASS": 0, "DROP": 0, "SAFETY_ONLY": 0}
    for o in out:
        summary[o["verdict"]] += 1
    # [2026-10-22 WP-2] Kinds that are drawn and never booked (`XG_BACKED` today).
    # `_leg_verdict` needs them here, not only in checks7.method.
    display_only_kinds = frozenset(((P.get("slips") or {}).get("display_only") or {}).get("kinds") or ())
    legs_out = []
    for x in leg_rows:
        # [2026-10-21] §11.3 parity: a method disagreement is not a safety failure.
        # In ENGINE_MISMATCH the picks already ship labelled SAFETY_ONLY, so the legs
        # must do the same. A membership-only mismatch (`SLIPS_MISMATCH`: the verifier's
        # own derive ranked different legs) used to DROP every engine leg the verifier's
        # slip did not contain, which deleted whole §23 slips off the card (2026-10-21:
        # EVENING_KO and RESULTS lost every leg, leaving 2 distinct booking codes).
        # A value mismatch on a leg both sides agree on (`SLIP_LEG_MISMATCH`) and every
        # structural/safety reason still DROP.
        # `SLIP_UNMODELLED` is the same class of gap: the verifier has no rule for that
        # contract slip (slip 12 `XG_BACKED`), so it cannot rank its legs — it labels.
        # [2026-10-21 owner ruling #2] `SLIP_DISPLAY_ONLY` is the same class again: the
        # kind is drawn but never booked, so leg parity is not a safety question.
        # [2026-10-21] `LABEL_UNKNOWN` / `FAIR_UNDEFINED` on a SLIP LEG are the same
        # class as on a pick (see SOFT_PICK_PREFIXES): the verifier has no label for
        # that market (`Corners 1X2 Away`, a §23.3 addition it cannot price yet), so
        # it cannot check the leg at all. Dropping the leg deleted it from a slip the
        # engine had priced and booked — on 2026-10-21 that is how CORNERS_OVER,
        # RESULTS and EVENING_KO lost legs. Unverifiable ships LABELLED, never deleted.
        #
        # [2026-10-22 WP-2] The tuple that used to live here (a hand-typed list of
        # five soft prefixes) is now one named policy: `LEG_SAFETY_REASONS` /
        # `LEG_PREFERENCE_REASONS` / `leg_reason_class` above. Same split, one
        # authority, and a reason nobody classified still deletes (loud, not
        # silent). The measured cost of the old tuple: three CORNERS_OVER /
        # XG_BACKED legs deleted for `TIER_GROUPS(CORNERS tier 'SUPPORTED' !=
        # 'STRONG')`, which is a tier PREFERENCE, and the delivered code H1N7D0
        # shipped 1 leg @1.18 where the plan was 3 legs @2.174976.
        # Display-only kinds never reach a booking code, so in NORMAL mode they
        # cannot raise SLIP_LEG_DROP at all (see `_leg_verdict`).
        v_ = _leg_verdict(x["reasons"], x["slip"], mode, display_only_kinds)
        reasons = x["reasons"] if x["reasons"] or mode != "SAFETY_ONLY" else [so_reason]
        if v_ == "SAFETY_ONLY" and not reasons:
            reasons = ["ENGINE_MISMATCH" if mode == "ENGINE_MISMATCH" else so_reason]
        legs_out.append({"slip": x["slip"], "eventId": x["eventId"], "type_key": x["type_key"], "verdict": v_,
                         "reasons": reasons})
    leg_drops = [x for x in legs_out if x["verdict"] == "DROP"]
    if leg_drops:
        alerts.append(_slip_leg_drop_alert(leg_drops))
    all_pass = (summary["PASS"] == summary["total"] and not verifier_only and mode == "NORMAL" and not report_fail
                and not leg_drops)
    return {
        "verifier": "oracle_verify",
        "METHOD_VERSION": VERIFIER_METHOD_VERSION,
        "engine_METHOD_VERSION": eng_ver,
        "NOW": now_iso,
        "profile": prof["name"],
        "mode": mode,
        "disagreement": {"share": share, "threshold": P["disagreement"]["engine_mismatch_share"],
                         "engine_picks_disagreeing": sorted(disagree_ids), "verifier_only_picks": sorted(verifier_only)},
        # [2026-10-21] §11.3 parity: what the selection pool was taken from (the
        # engine's candidate universe) and how much of it this verifier cannot price.
        "engine_universe": {"applied": bool(uni_stats.get("applied")),
                            "fixtures": uni_stats.get("fixtures", 0),
                            "dropped_candidates": uni_stats.get("dropped_candidates", 0),
                            "unmodelled_picks": sum(1 for o in out
                                                    if any(str(x).startswith("METHOD_UNMODELLED(") for x in o["reasons"]))},
        "picks": out,
        "slip_legs": legs_out,
        "slip_legs_summary": {v: sum(1 for x in legs_out if x["verdict"] == v) for v in ("PASS", "DROP", "SAFETY_ONLY")},
        "summary": summary,
        "alerts": alerts,
        "notes": notes,
        "ah_equivalent": ah_checked,
        "all_checks_pass": all_pass,
    }
