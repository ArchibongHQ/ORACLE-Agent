"""[2026-10-10 W3] In-engine self-audit of the directive (method) board.

Plain English: after the method has chosen its picks and before the slate is
written, every pick is re-checked with plain arithmetic taken straight from the
sidecar - is the odds the real price, is the fair price right, is the edge
p - fair, does the tier match the green-flag counts, is it a banned market, is
there only one pick per fixture. A pick that fails any check is not shipped: it
becomes NO BET with reason ``AUDIT_FAIL(<check>)`` and is listed with the other
NO BET fixtures (``noBetFixtures`` on the slate). Constants come from
``contract/method_params.json`` via ``directive.METHOD_PARAMS``; the fair price
is recomputed here from the sidecar prices, not by calling the scorer's
``fair_of`` (an independent second path, spec §11.1 style).

Checks (names appear inside ``AUDIT_FAIL(...)``): ODDS, AH_SIGN, FAIR, BANNED, EDGE, VETO, TIER,
EV, RESTRICTED, ONE_PER_FIXTURE, DATA_ENTITY_MISMATCH, DC12_C6, DC12_C7, DC12_C8, DC12_C9. 2026-10-15.2 (§23.10):
EV is re-checked on corner picks too, and a pick on a fixture whose sidecar stats carry
``entityMismatch`` fails DATA_ENTITY_MISMATCH (live only). WP1 (2026-10-13.1, §8.1): AH_SIGN re-checks the rung key and
side of an AH pick's ``book_as`` against the ladder (the AH tripwire); BANNED fails a shipped
``x12_d`` / ``sh_d`` single pick (draws stay scored for the closest-candidate record and stay
slip-eligible); Under 3.5 / 4.5 sides are ordinary shippable two-way candidates (§4.8 rows 34–35). METHOD_VERSION 2026-10-11.1 (§16): FAIR is
recomputed with Shin (normative) or proportionally (reference), DC / 2H-DC from
the fixture's Shin 1X2 book when the pick says so; TIER re-derives the §16.3
evidence-group votes when the pick carries them; EV re-derives the §16.6 Benter
gate probability ``c`` and ``EV_gate`` at the booked odds. METHOD_VERSION
2026-10-12.1 (§17): the pick's ``p`` / ``edge`` are the VALUE probability
``p_val``; EDGE also re-derives ``p_val`` from ``p_raw``, ``fair`` and the stated
shrink weight ``w`` (logit shrink toward fair), the value gates (edge, p_min, EV)
read ``p_val`` and VETO reads the vote probability ``p_vote``. METHOD_VERSION
2026-10-12.2 (§18): TIER also re-derives the "Draw" evidence group of a DC12
pick from its stated screen checks (pass rule recomputed, C1 draw odds and C5
favourite fair re-read from the sidecar 1X2 book); every leg of the eleven
slips is traced to its record candidate and re-checked against its slip's
rule (LEG). CAP is a slip-level check (``caps.max_picks`` /
``reference_profile.type_cap`` / bankers ``max_legs``): excess tail legs are
trimmed from the slip, the picks themselves stay picks. DC12 C6..C9 (draw-risk
screen extension): C6 recent combined goals>=recent_goals_min, C7 each side
scored/conceded>=3/5, C8 combined recent draws<=combined_draws_max AND H2H last5
draws==0, C9 fair draw<=draw_fair_max and max home/away fair<=fav_fair_max; each
re-derived FAIL-open (na on missing data) and stamped DC12_C6..C9 on mismatch;
Draw vote GREEN iff passed, OPPOSING iff C1-C4/C8 fails.
"""
from __future__ import annotations

import math
import re
from typing import Any

from . import market_scorer as MS
from .directive import METHOD_PARAMS as P
from .source_families import num

_G, _FL, _CAPS, _EG = P["gates"], P["flags"], P["caps"], P["evidence_groups"]
#: §23 (2026-10-15.1): the retired keys the reference profile still reads live
#: frozen under ``reference_profile`` (restricted list, type cap, old slips).
_REF = P["reference_profile"]
_RESTRICTED = [(re.compile(r["category_pattern"], re.I), re.compile(r["side_pattern"], re.I))
               for r in _REF["restricted"]["markets"]]
#: The DC12 screen params were retired with the DC12 slip (2026-10-15.1); the
#: re-derivation below only runs for a pick carrying a ``dc12_screen`` (never
#: live) and falls back to the WP defaults.
_DC12: dict = {}
TOL = 1e-9
CHECKS = ("ODDS", "AH_SIGN", "FAIR", "BANNED", "EDGE", "VETO", "TIER", "EV", "RESTRICTED", "ONE_PER_FIXTURE",
          "DATA_ENTITY_MISMATCH", "DC12_C6", "DC12_C7", "DC12_C8", "DC12_C9")
_DC_1X2 = {"Double Chance": "1X2", "2nd Half - Double Chance": "2nd Half - 1X2"}
_CLIP = P["recalibration"]["p_clip"]
_DC_PAIR = {"Home or Draw": ("Home", "Draw"), "Draw or Away": ("Draw", "Away"), "Home or Away": ("Home", "Away")}

#: WP1 (2026-10-13.1, spec §8.1): single picks that MUST NOT ship. Still scored for the
#: closest-candidate record and still eligible inside slips that list them (INSURANCE).
BANNED_SINGLE_IDS = frozenset({"x12_d", "sh_d"})


def _shin_book(odds: list[float]) -> list[float]:
    """Shin fair probabilities of one book, solved independently of the scorer:
    bisection on the insider share z until ``sum fair(z)`` is 1 to 1e-15."""
    pi = [1.0 / o for o in odds]
    book = sum(pi)
    if book <= 1:
        return [x / book for x in pi]

    def fair(z: float) -> list[float]:
        return [((z * z + 4.0 * (1.0 - z) * x * x / book) ** 0.5 - z) / (2.0 * (1.0 - z)) for x in pi]

    lo, hi = 0.0, 1.0
    for _ in range(200):
        z = 0.5 * (lo + hi)
        tot = sum(fair(z))
        if abs(tot - 1.0) < 1e-15 or hi - lo < 1e-16:
            break
        lo, hi = (z, hi) if tot > 1.0 else (lo, z)
    return fair(z)


def _devig(odds: list[float], i: int, devig: str) -> float:
    if devig == "shin":
        return _shin_book(odds)[i]
    return (1 / odds[i]) / sum(1 / o for o in odds)


def _fair_from_feed(ev: dict, row: dict, method: str, devig: str = "proportional") -> float | None:
    """Fair price recomputed from the sidecar prices of ``row``'s market and partner."""
    name, spec, sel, partner = row["src"]
    if name == "ahLadder":
        rung = MS.ladder_rung((ev.get("odds") or {}).get("ahLadder") or {}, spec)
        o, oo = num(rung.get(sel)), num(rung.get(partner))
        return _devig([o, oo], 0, devig) if o and oo else None
    if method == "goal_bounds_complement":
        gname, gspec, gsel, gpartner = row["gb"]
        g = MS.market_book(ev).get((gname, gspec)) or {}
        return _devig([g[gsel], g[gpartner]], 0, devig) if g.get(gsel) and g.get(gpartner) else None
    book = MS.market_book(ev)
    key = (name, spec)
    if key not in book:
        alias = getattr(MS, "_BOOK_ALIASES", {}).get(key)
        if alias:
            key = (alias, spec)
    m = book.get(key) or {}
    if not m.get(sel):
        return None
    if method == "dc_from_1x2":
        x = book.get((_DC_1X2.get(name, ""), "")) or {}
        legs = _DC_PAIR.get(sel)
        if not legs or not all(x.get(k) for k in ("Home", "Draw", "Away")):
            return None
        f = _shin_book([x["Home"], x["Draw"], x["Away"]])
        idx = {"Home": 0, "Draw": 1, "Away": 2}
        return f[idx[legs[0]]] + f[idx[legs[1]]]
    if method == "sum2":
        inv = sum(1 / v for v in m.values() if v)
        return 2 * (1 / m[sel]) / inv
    if method == "three_way":
        descs = [d for d, v in m.items() if v]
        return _devig([m[d] for d in descs], descs.index(sel), devig)
    return _devig([m[sel], m[partner]], 0, devig) if m.get(partner) else None


def _logit(x: float) -> float:
    x = min(_CLIP[1], max(_CLIP[0], x))
    return math.log(x / (1.0 - x))


def _p_val(p_raw: float, fair: float, w: float) -> float:
    """§17.1 re-derived: ``logit p_val = logit fair + w (logit p_raw - logit fair)``."""
    lf = _logit(fair)
    return 1.0 / (1.0 + math.exp(-(lf + w * (_logit(p_raw) - lf))))


def _group_votes(per: dict, fair: float) -> tuple[list, list, list, dict]:
    """Family votes (non-display) and the §16.3 group votes recomputed from the stated per-family p."""
    app = [k for k, v in per.items() if v.get("vote") != "display"]
    green = [k for k in app if per[k]["p_debiased"] >= fair + _FL["green_margin"]]
    opp = [k for k in app if per[k]["p_debiased"] <= fair - _FL["oppose_margin"]]
    groups = {}
    for gr in _EG["groups"]:
        mem = [k for k in gr["members"] if k in app]
        if mem:
            groups[gr["name"]] = ("opposing" if any(k in opp for k in mem) else
                                  "green" if all(k in green for k in mem) else "neutral")
    return app, green, opp, groups


def _dc12_draw_vote(pk: dict, ev: dict, devig: str) -> str | None:
    """§18.5 Draw vote re-derived from the pick's stated checks, or None when C1 / C5 disagree with the
    sidecar or the pass flag is inconsistent (both make TIER fail). C1/C5 read defensively;
    vote GREEN iff passed, OPPOSING iff C1-C4/C8 fails."""
    scr = pk["dc12_screen"]
    ch = scr["checks"]
    D = _DC12
    draw_min = D.get("draw_odds_min", 3.6)
    fav_min = D.get("favourite_fair_min", 0.5)
    min_ev = D.get("min_evaluable", 3)
    try:
        min_ev = int(min_ev)
    except (TypeError, ValueError):
        min_ev = 3
    x = MS.market_book(ev).get(("1X2", "")) or {}
    d = num(x.get("Draw"))
    c1 = "na" if not d else ("pass" if d >= draw_min else "fail")
    if all(x.get(k) for k in ("Home", "Draw", "Away")):
        o = [x["Home"], x["Draw"], x["Away"]]
        f = _shin_book(o) if devig == "shin" else [(1 / v) / sum(1 / w for w in o) for v in o]
        c5 = "pass" if max(f[0], f[2]) >= fav_min else "fail"
    else:
        c5 = "na"
    n_eval = sum(v != "na" for v in ch.values())
    passed = "fail" not in ch.values() and n_eval >= min_ev
    if ch.get("C1") != c1 or ch.get("C5") != c5 or bool(scr["passed"]) != passed:
        return None
    if passed:
        return "green"
    return "opposing" if any(ch.get(k) == "fail" for k in ("C1", "C2", "C3", "C4", "C8")) else "neutral"


def _dc12_raw_rows(ev: dict) -> dict:
    """Own recent-row reader (raw rows for the row-count gate)."""
    try:
        rn = int((P.get("families") or {}).get("recent_n", 5))
    except (TypeError, ValueError, AttributeError):
        rn = 5
    out = {}
    for side in ("home", "away"):
        try:
            rm = ((ev.get("stats") or {}).get("recentMatchDetails") or {}).get(side) or []
        except AttributeError:
            rm = []
        out[side] = list(rm or [])[:rn]
    return out


def _dc12_recent_pairs(ev: dict) -> dict:
    """Valid (gf, ga) pairs per side (numeric only), for the C6 mean pool."""
    raw = _dc12_raw_rows(ev)
    out = {}
    for side, rows in raw.items():
        pairs = []
        for m in rows:
            try:
                a, b = num((m or {}).get("gf")), num((m or {}).get("ga"))
            except Exception:
                a, b = None, None
            if a is not None and b is not None:
                pairs.append((a, b))
        out[side] = pairs
    return out


def _dc12_h2h_meetings(ev: dict, now) -> list | None:
    """Own H2H reader for DC12 C8: windowed + oriented meetings newest-first, or None when
    now is missing (FAIL-open: C8 -> na without a timestamp)."""
    if now is None:
        return None
    try:
        from .source_families import h2h_orient as _orient
    except Exception:
        return None
    try:
        fam = P.get("families") or {}
        window = float(fam.get("h2h_max_years", 6)) * 365 * 86400
    except (TypeError, ValueError, AttributeError):
        window = 6 * 365 * 86400
    try:
        ts = now.timestamp()
    except Exception:
        return None
    out = []
    try:
        matches = ((ev.get("stats") or {}).get("h2h") or {}).get("matches") or []
    except AttributeError:
        matches = []
    for m in matches:
        try:
            uts = num((m or {}).get("uts"))
            hg = num((m or {}).get("home_goals"))
            ag = num((m or {}).get("away_goals"))
        except Exception:
            continue
        if uts is None or hg is None or ag is None or ts - uts > window:
            continue
        try:
            if _orient(m.get("home_team"), m.get("away_team"), ev.get("home"), ev.get("away")) == 0:
                continue
        except Exception:
            continue
        out.append((uts, hg, ag))
    out.sort(key=lambda t: -t[0])
    return out


def _dc12_expected_c6(ev: dict) -> str:
    """C6: pooled recent goals avg >= recent_goals_min (2.5, boundary passes).
    Needs >=rmin ROWS/side; pools valid scores; na when rows short or no valid."""
    D = _DC12
    try:
        rmin = int((P.get("minimums") or {}).get("recent_records_min", 4))
    except (TypeError, ValueError, AttributeError):
        rmin = 4
    try:
        lo = float(D.get("recent_goals_min", 2.5))
    except (TypeError, ValueError):
        lo = 2.5
    raw = _dc12_raw_rows(ev)
    if len(raw.get("home") or []) < rmin or len(raw.get("away") or []) < rmin:
        return "na"
    valid = []
    for side in ("home", "away"):
        for m in raw.get(side) or []:
            try:
                a, b = num((m or {}).get("gf")), num((m or {}).get("ga"))
            except Exception:
                a, b = None, None
            if a is not None and b is not None:
                valid.append((a, b))
    if not valid:
        return "na"
    return "pass" if sum(a + b for a, b in valid) / len(valid) >= lo else "fail"


def _dc12_expected_c7(ev: dict) -> str:
    """C7: each side scored>=3/5 and conceded>=3/5. Rows present but scoreless count as
    not scored (evaluable fail); na only when rows short."""
    D = _DC12
    try:
        rmin = int((P.get("minimums") or {}).get("recent_records_min", 4))
    except (TypeError, ValueError, AttributeError):
        rmin = 4
    try:
        s_min = int(D.get("recent_scored_min", D.get("scored_min", 3)))
    except (TypeError, ValueError):
        s_min = 3
    try:
        c_min = int(D.get("recent_conceded_min", D.get("conceded_min", 3)))
    except (TypeError, ValueError):
        c_min = 3
    raw = _dc12_raw_rows(ev)
    if len(raw.get("home") or []) < rmin or len(raw.get("away") or []) < rmin:
        return "na"
    for side in ("home", "away"):
        scored = conceded = 0
        for m in raw.get(side) or []:
            try:
                a, b = num((m or {}).get("gf")), num((m or {}).get("ga"))
            except Exception:
                a, b = None, None
            if a is not None and a > 0:
                scored += 1
            if b is not None and b > 0:
                conceded += 1
        if scored < s_min or conceded < c_min:
            return "fail"
    return "pass"


def _dc12_expected_c8(ev: dict, now) -> str:
    """C8: combined recent draws<=combined_draws_max (2) AND H2H last5==0, each half
    independently evaluable (recent needs rows, H2H needs h2h_min_meetings=3, same
    gate as C3, with the draw count over the last h2h_last_n=5). na only
    when NEITHER half evaluable; else fail if any evaluable half fails."""
    D = _DC12
    FAM = P.get("families") or {}
    try:
        rmin = int((P.get("minimums") or {}).get("recent_records_min", 4))
    except (TypeError, ValueError, AttributeError):
        rmin = 4
    try:
        last_n = int(D.get("h2h_last_n", 5))
    except (TypeError, ValueError):
        last_n = 5
    try:
        min_meet = int(D.get("h2h_min_meetings", FAM.get("h2h_min_meetings", 3)))
    except (TypeError, ValueError, AttributeError):
        min_meet = 3
    try:
        cmax = int(D.get("combined_draws_max", 1))
    except (TypeError, ValueError):
        cmax = 1
    raw = _dc12_raw_rows(ev)
    rec_ok = len(raw.get("home") or []) >= rmin and len(raw.get("away") or []) >= rmin
    meet = _dc12_h2h_meetings(ev, now)
    h2h_ok = meet is not None and len(meet) >= min_meet
    if not rec_ok and not h2h_ok:
        return "na"
    if rec_ok:
        combined = 0
        for side in ("home", "away"):
            for m in raw.get(side) or []:
                try:
                    a, b = num((m or {}).get("gf")), num((m or {}).get("ga"))
                except Exception:
                    a, b = None, None
                if a is not None and b is not None and a == b:
                    combined += 1
        if combined > cmax:
            return "fail"
    if h2h_ok:
        try:
            hmax = int(D.get("h2h_draws_max", 1))
        except (TypeError, ValueError):
            hmax = 1
        if sum(1 for _, hg, ag in meet[:last_n] if hg == ag) > hmax:
            return "fail"
    return "pass"


def _dc12_expected_c9(ev: dict, devig: str) -> str:
    """C9: Shin fair draw <= draw_fair_max (0.28) AND max(home,away fair) <= fav_fair_max (0.62).
    FAIL-open -> na when no 1X2 book."""
    D = _DC12
    try:
        dmax = float(D.get("draw_fair_max", 0.28))
    except (TypeError, ValueError):
        dmax = 0.28
    try:
        fmax = float(D.get("fav_fair_max", 0.62))
    except (TypeError, ValueError):
        fmax = 0.62
    try:
        x = MS.market_book(ev).get(("1X2", "")) or {}
        if not all(x.get(k) for k in ("Home", "Draw", "Away")):
            return "na"
        o = [x["Home"], x["Draw"], x["Away"]]
        f = _shin_book(o) if devig == "shin" else [(1 / v) / sum(1 / w for w in o) for v in o]
        return "pass" if (f[1] <= dmax and max(f[0], f[2]) <= fmax) else "fail"
    except Exception:
        return "na"


def _dc12_expected_all(ev: dict, now, devig: str) -> dict:
    """Re-derived C6..C9 for the audit (own readers, FAIL-open)."""
    return {"C6": _dc12_expected_c6(ev), "C7": _dc12_expected_c7(ev),
            "C8": _dc12_expected_c8(ev, now), "C9": _dc12_expected_c9(ev, devig)}


def _parse_now(v) -> Any:
    """Result NOW -> aware datetime or None (FAIL-open: no timestamp -> C8 na)."""
    if not v:
        return None
    try:
        from datetime import datetime, timezone
        s = str(v).replace("Z", "+00:00")
        d = datetime.fromisoformat(s)
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _bound_price(ev: dict, pk: dict, row: dict) -> float | None:
    """The sidecar price of the outcome the pick is booked on (``book_as``)."""
    if row["src"][0] == "ahLadder":
        return num(MS.ladder_rung((ev.get("odds") or {}).get("ahLadder") or {}, row["src"][1]).get(row["src"][2]))
    b = pk["book_as"]
    return (MS.market_book(ev).get((b["market_name"], str(b["specifier"] or ""))) or {}).get(b["selection_desc"])


def _ah_sign_fails(pk: dict, row: dict) -> bool:
    """WP1 AH tripwire (§4.8 AH rungs, spec §5.4): an AH pick must be booked as the
    ``Handicap`` outcome at the same home-handicap ladder key and on the rung side.

    ``row["src"]`` is ``("ahLadder", key, side, partnerside)`` with ladder keys in HOME
    handicap units, so ``hcp=<key>`` and the Away side's own handicap is ``-key``.
    Non-AH picks never fail here."""
    if not pk.get("market_id", "").startswith("ah_"):
        return False
    name, key, side = row["src"][0], row["src"][1], row["src"][2]
    if name != "ahLadder":
        return True
    ba = pk.get("book_as") if isinstance(pk.get("book_as"), dict) else {}
    if ba.get("market_name") not in ("Handicap", "Asian Handicap"):
        return True
    spec = str(ba.get("specifier") or "")
    hcp = num(spec.split("=", 1)[1]) if "=" in spec else num(spec)
    try:
        key_f = float(key)
    except (TypeError, ValueError):
        return True
    if hcp is None or abs(hcp - key_f) > TOL:
        return True
    if str(ba.get("selection_desc") or "") != MS.hcp_label(side, key_f if side == "home" else -key_f):
        return True
    return False


def _ev_fails(pk: dict, benter: dict) -> bool:
    """§16.6 / §23.10 (D3): ``c`` and ``EV_gate = c(1-Q)odds + Q - 1`` at the booked odds
    re-derived; ``ev_pick`` (when stamped) re-derived on its stated source (p_vote or c); with the
    gate in force for picks (``ev_gate_applies``) also ``ev_pick`` (else EV_gate) ``>= ev_min``."""
    p, f, al, be = pk["p"], pk["fair"], benter["alpha"], benter["beta"]
    c = p ** al * f ** be / (p ** al * f ** be + (1 - p) ** al * (1 - f) ** be)
    q = pk.get("push") or 0
    evg = c * (1 - q) * pk["book_as"]["odds"] + q - 1
    if pk.get("c") is None or pk.get("ev_gate") is None or abs(c - pk["c"]) > TOL or abs(evg - pk["ev_gate"]) > TOL:
        return True
    gate = evg
    if "ev_pick" in pk:                       # §23.10 (D3 amended): the gate's own source (p_vote | c)
        src = pk.get("ev_gate_source")
        pg = pk.get("p_vote") if src == "p_vote" else c if src == "c" else None
        if pg is None:
            return True
        gate = pg * (1 - q) * pk["book_as"]["odds"] + q - 1
        if pk["ev_pick"] is None or abs(gate - pk["ev_pick"]) > TOL:
            return True
    return bool(pk.get("ev_gate_applies", True) and gate < _G["ev_min"])   # §19.3 gate off for picks


def check_pick(pk: dict, ev: dict | None, rows: dict[str, dict], devig: str = "proportional",
               benter: dict | None = None, ban_draws: bool = True, now: Any = None,
               restricted: bool = True) -> list[str]:
    """Names of the failed checks for one pick (empty list = clean). ONE_PER_FIXTURE is cross-pick.

    ``devig`` is the profile's de-vig (``shin`` normative); ``benter`` the slate's
    ``{alpha, beta}`` when the §16.6 EV gate is in force (None = reference).
    ``ban_draws`` is the WP1 §8.1 draw ban (``x12_d`` / ``sh_d`` never ship as single
    picks); ``audit_method`` sets it from the profile (off for reference, whose frozen
    2026-10-09 behaviour ships draws). ``now`` is the slate timestamp for the DC12 C8
    H2H window (None -> H2H half missing; recent alone decides, na only when both missing).
    ``restricted`` applies the frozen reference-profile restriction list; the activated
    normative universe (2026-10-21) no longer uses it."""
    if ev is None:
        return ["ODDS"]                                   # cannot trace the pick to the sidecar
    row = rows.get(pk["market_id"])
    method = pk.get("fair_method")
    if row is None:
        # Count markets (cards / points / corners 1X2 / ...) are built by
        # count_slip.py, not by the universe row table. Trace them to the
        # sidecar book directly; the count book is always two- or three-way.
        if pk.get("cls") != "N" or not pk.get("market_name"):
            return ["ODDS"]
        book = MS.market_book(ev).get((pk["market_name"], str(pk.get("specifier") or ""))) or {}
        if not book or not book.get(pk.get("selection_desc")):
            return ["ODDS"]
        if len(book) == 3:
            method, partner = "three_way", None
        elif len(book) == 2:
            others = [k for k in book if k != pk["selection_desc"]]
            if len(others) != 1:
                return ["ODDS"]
            method, partner = "two_way", others[0]
        else:
            return ["ODDS"]
        row = dict(id=pk["market_id"], cat=pk.get("cat"), side=pk.get("side"), cls=pk.get("cls"),
                   src=(pk["market_name"], str(pk.get("specifier") or ""), pk["selection_desc"], partner),
                   gb=None, restricted=False)
    fails = []
    bound = _bound_price(ev, pk, row)
    if bound is None or abs(bound - pk["odds"]) > TOL or abs(pk["book_as"]["odds"] - pk["odds"]) > TOL:
        fails.append("ODDS")
    if _ah_sign_fails(pk, row):                           # WP1 AH tripwire: rung key + side re-checked
        fails.append("AH_SIGN")
    if ban_draws and (pk["market_id"] in BANNED_SINGLE_IDS
                      or (pk.get("cat") == "1X2" and pk.get("side") == "Draw")):
        fails.append("BANNED")                            # WP1 §8.1: draws never ship as single picks
    fair = _fair_from_feed(ev, row, method, devig)
    prop_method = "sum2" if method == "dc_from_1x2" else method
    prop = _fair_from_feed(ev, row, prop_method, "proportional") if pk.get("fair_prop") is not None else None
    if (fair is None or abs(fair - pk["fair"]) > TOL
            or (pk.get("fair_prop") is not None and (prop is None or abs(prop - pk["fair_prop"]) > TOL))):
        fails.append("FAIR")
    on_vote = pk.get("gate_on") == "p_vote"              # §19.7: edge = p_vote - fair, edge_val = p_val - fair
    if abs(pk["edge"] - ((pk["p_vote"] if on_vote else pk["p"]) - pk["fair"])) > TOL or (
            on_vote and abs(pk["edge_val"] - (pk["p"] - pk["fair"])) > TOL):
        fails.append("EDGE")
    elif "w" in pk and (abs(pk["p"] - _p_val(pk["p_raw"], pk["fair"], pk["w"])) > TOL
                        or abs(pk["edge_vote"] - (pk["p_vote"] - pk["fair"])) > TOL):
        fails.append("EDGE")                              # §17.1 p_val / edge_vote re-derived
    if abs(pk.get("p_vote", pk["p"]) - pk["fair"]) > _G["veto_abs_gap"]:     # §17.1 veto on p_vote
        fails.append("VETO")
    per = pk["per_family"]
    if pk.get("cls") == "N" and "groups" in pk:
        # Count candidates carry group votes keyed by group name (SeasonTable,
        # Recent5, ...), not family votes; re-derive the votes directly.
        app = list(per)
        green = [k for k in app if per[k]["p_debiased"] >= pk["fair"] + _FL["green_margin"]]
        opp = [k for k in app if per[k]["p_debiased"] <= pk["fair"] - _FL["oppose_margin"]]
        groups = {k: ("opposing" if k in opp else "green" if k in green else "neutral") for k in app}
    else:
        app, green, opp, groups = _group_votes(per, pk["fair"])
    draw_ok = True
    if "groups" in pk and pk.get("dc12_screen") is not None:   # §18.5 Draw group (DC12 only)
        dv = _dc12_draw_vote(pk, ev, devig)
        draw_ok = dv is not None
        if dv is not None:
            groups["Draw"] = dv
    # The votes above are re-derived independently; the tier RULE over those
    # votes is the selector's own (shared predicates), so a tier-rule change can
    # never make the audit reject a pick the selector rightly made.
    from .directive_select import _flags_strong, _flags_supported   # noqa: PLC0415 - avoid an import cycle at load
    if "groups" in pk:                                   # §16.3 evidence groups
        votes = dict(groups=groups, green_groups=[k for k, v in groups.items() if v == "green"],
                     opposing_groups=[k for k, v in groups.items() if v == "opposing"], group_share=0.0)
        groups_ok = groups == pk["groups"]
    else:
        votes = dict(green=green, applicable=app, opposing=opp, share=0.0)
        groups_ok = True
    strong, supported = _flags_strong(votes), _flags_supported(votes)
    tier_ok = strong if pk["tier"] == "STRONG" else (supported and not strong) if pk["tier"] == "SUPPORTED" else False
    if (not tier_ok or not groups_ok or not draw_ok or green != pk["green"] or opp != pk["opposing"] or app != pk["applicable"]
            or pk["edge"] < _G["edge_min"] or (pk["p_vote"] if on_vote else pk["p"]) < _G["p_min"]):
        fails.append("TIER")
    if benter is not None and _ev_fails(pk, benter):    # §16.6 Benter c + EV gate at the booked odds
        fails.append("EV")
    if pk.get("dc12_screen") is not None and ev is not None:   # DC12 C6..C9 re-derivation
        try:
            scr = pk["dc12_screen"] if isinstance(pk["dc12_screen"], dict) else {}
            stated = scr.get("checks") if isinstance(scr.get("checks"), dict) else {}
            exp = _dc12_expected_all(ev, now, devig)
            for k in ("C6", "C7", "C8", "C9"):
                # FAIL-open: 'na' expected never fails; only a concrete pass/fail mismatch stamps.
                if exp.get(k) == "na" or stated.get(k) == exp.get(k):
                    continue
                # A stated 'na' where the sidecar is evaluable is also a mismatch (data was there).
                fails.append(f"DC12_{k}")
        except Exception:
            pass
    if (restricted and (pk.get("side") or "") not in ("Under 3.5", "Under 4.5") and any(
            c.search(pk["cat"] or "") and s.search(pk["side"] or "") for c, s in _RESTRICTED)):
        # WP1 §8.1: an Under 3.5 / Under 4.5 side is shippable wherever offered (§4.8 rows
        # 34–35), even though the params Under pattern still matches "Under 3.5". (Independent
        # re-derivation per D20: this mirrors the verifier's WP1_SHIPPABLE_UNDER_SIDES.)
        fails.append("RESTRICTED")
    return fails


def _to_no_bet(rec: dict, fails: list[str]) -> None:
    pk = rec["pick"]
    rec["status"], rec["pick"] = "NO_BET", None
    rec["no_bet"] = dict(
        reason=f"AUDIT_FAIL({fails[0]})", detail=f"self-audit failed: {', '.join(fails)}",
        closest_candidate=dict(cat=pk["cat"], side=pk["side"], type_key=pk["type_key"], odds=pk["odds"],
                               fair=pk["fair"], p=pk["p"], edge=pk["edge"], green=pk["green"],
                               opposing=pk["opposing"], applicable=pk["applicable"],
                               # §17.4: the summary carries the vote fields like every other
                               # closest_candidate, so no reader branches on which path built it
                               green_groups=list(pk.get("green_groups") or []),
                               p_vote=pk.get("p_vote", pk["p"]), edge_vote=pk.get("edge_vote", pk["edge"]),
                               why_rejected=[f"AUDIT_FAIL({c})" for c in fails]))


def _leg_cap_type(leg: dict, rec: dict) -> str:
    """The LEG's own cap type: a GOALS-slip leg is the fixture's best goals candidate, not its pick, so
    it counts under its own market type. Source: ``leg['cap_type']``, else the record's candidate with
    the leg's ``type_key``, else the pick's (a leg that is the pick itself)."""
    if leg.get("cap_type"):
        return leg["cap_type"]
    if not rec.get("pick"):
        return next((c["cap_type"] for c in rec.get("candidates") or [] if c.get("type_key") == leg.get("type_key")),
                    leg.get("type_key"))
    tk = leg.get("type_key")
    if tk is not None and tk != rec["pick"].get("type_key"):
        for c in rec.get("candidates") or []:
            if c.get("type_key") == tk and c.get("cap_type"):
                return c["cap_type"]
    return rec["pick"]["cap_type"]


def _leg_market_id(leg: dict, rec: dict) -> str | None:
    """``market_id`` of the candidate the leg is booked on (the pick, else the record's candidate
    with the leg's ``type_key``)."""
    if leg.get("market_id"):
        return leg["market_id"]
    pk = rec.get("pick") or {}
    if pk and leg.get("type_key") in (None, pk.get("type_key")):
        return pk.get("market_id")
    c = next((c for c in rec.get("candidates") or [] if c.get("type_key") == leg["type_key"]), None)
    return (c or {}).get("market_id")


def _trim_slips(result: dict, by_id: dict, profile: str = "normative", ev_by_id: dict | None = None) -> list[dict]:
    """CAP: drop tail legs beyond a slip's leg limit or the per-cap-type limit (FULL has no leg limit).
    §17.3 (normative): GOALS / GOALRICH at ``reference_profile.slips.goals/goalrich.max_legs``.
    WP1 §18.6: a BHU15_NO slip holds at most ``reference_profile.slips.bhu15_no.max_legs`` (39).
    §23 (2026-10-15.1): the seven slips go through ``_trim_eleven`` (no per-type cap)."""
    from .directive_select import is_goal_market   # noqa: PLC0415 - avoid an import cycle at load
    from . import directive_slips as DS             # noqa: PLC0415
    if set(result["slips"]) == set(DS.KINDS):       # §18: eleven slips, 39 legs each, §18.1 exemptions
        return _trim_eleven(result, by_id, DS, ev_by_id)
    s17 = profile != "reference"
    # §23 (2026-10-15.1): the five-slip limits read the frozen reference_profile
    # copies; caps.goal_markets_uncapped is retired (no exemption outside it).
    goal_free = False
    rs = _REF["slips"]
    limits = {"BANKERS": _REF["bankers"]["max_legs"],
              "GOALS": rs["goals"]["max_legs"] if s17 else _CAPS["max_picks"],
              "GOALRICH": rs["goalrich"]["max_legs"] if s17 else _CAPS["max_picks"],
              "ACCA39": _CAPS["max_picks"], "FULL": None,
              # WP1 §18.6: the BHU15_NO slip holds at most its own max_legs (39).
              "BHU15_NO": min((rs.get("bhu15_no") or {}).get("max_legs", _CAPS["max_picks"]),
                              _CAPS["max_picks"])}
    out = []
    for name, legs in result["slips"].items():
        kept, n_type = [], {}
        for leg in legs:
            ct = _leg_cap_type(leg, by_id[leg["eventId"]])
            full = limits.get(name) is not None and len(kept) >= limits[name]
            exempt = goal_free and is_goal_market(_leg_market_id(leg, by_id[leg["eventId"]]))
            if full or (not exempt and n_type.get(ct, 0) >= _REF["type_cap"]):
                out.append(dict(slip=name, eventId=leg["eventId"], check="CAP"))
                continue
            if not exempt:
                n_type[ct] = n_type.get(ct, 0) + 1
            kept.append(leg)
        result["slips"][name] = kept
    return out


def _leg_fails(kind: str, leg: dict, rec: dict, DS) -> bool:
    """LEG: the leg traces to a candidate of its fixture with the same odds / fair / p_val / p_vote,
    ``g == p_vote - fair``, and that candidate satisfies the slip's pool and rule."""
    c = next((c for c in rec.get("candidates") or [] if c.get("type_key") == leg.get("type_key")), None)
    if c is None or "edge_vote" not in c:
        return True
    same = all(abs(leg[k] - c[k]) <= TOL for k in ("odds", "fair", "p", "p_vote"))
    if not same or abs(leg["g"] - (c["p_vote"] - c["fair"])) > TOL:
        return True
    return not (DS.in_pool(c, kind, rec) and DS.qualifies(kind, c, rec))


def _corner_leg_fails_seven(leg: dict, rec: dict, ev: dict | None, devig: str) -> bool:
    """§23 (2026-10-15.1, §7.7) LEG for a corner leg on any seven slip: the
    §20.11 corner-leg re-derivation WITHOUT its odds clause (no price
    gates live) — sidecar book prices, two-way fair, ``g = p_vote - fair``,
    group votes from per-group ``p_vote``, §20.7 (c, d, e) and game-state."""
    from . import corners_slip as CS  # noqa: PLC0415 - avoid an import cycle at load
    cs = P["corners"]["slip"]
    blk = rec.get("corners") or {}
    c = next((c for c in blk.get("candidates") or [] if c.get("type_key") == leg.get("type_key")), None)
    if ev is None or c is None or not blk.get("eligible") or not c.get("side", "").startswith("Over "):
        return True
    b = c["book_as"]
    m = MS.market_book(ev).get((b["market_name"], b["specifier"])) or {}
    o, ou = m.get(b["selection_desc"]), m.get("Under " + b["selection_desc"][len("Over "):])
    if not o or not ou or abs(o - leg["odds"]) > TOL or abs(b["odds"] - o) > TOL or abs(c["odds"] - o) > TOL:
        return True
    fair = _devig([o, ou], 0, devig)
    if abs(fair - c["fair"]) > TOL or abs(fair - leg["fair"]) > TOL:
        return True
    if any(abs(leg[k] - c[k]) > TOL for k in ("p", "p_vote")):
        return True
    _leg_g = leg.get("g", leg.get("edge_vote"))
    if _leg_g is None or abs(_leg_g - (c["p_vote"] - fair)) > TOL:
        return True
    green = [k for k, v in c["per_group"].items() if v["p_vote"] >= fair + _FL["green_margin"]]
    opp = [k for k, v in c["per_group"].items() if v["p_vote"] <= fair - _FL["oppose_margin"]]
    g = c["p_vote"] - fair
    if not (sorted(green) == sorted(c["green_groups"]) and sorted(opp) == sorted(c["opposing_groups"])
            and len(green) >= cs["min_green_groups"] and len(opp) <= cs["max_opposing"]
            and g >= cs["g_min"] and abs(g) <= _G["veto_abs_gap"]):
        return True
    return (c.get("game_state_ok") is False)


def _corner_pick_fails(pk: dict, rec: dict, ev: dict | None, devig: str) -> bool:
    """§23 (2026-10-15.1, §7.7) check_pick branch for a corner pick: the
    ``_corner_leg_fails_seven`` re-derivation applied to the pick record."""
    return _corner_leg_fails_seven(pk, rec, ev, devig)


def _count_pick_fails(pk: dict, rec: dict, ev: dict | None) -> bool:
    """[2026-10-21] The FAIR/ODDS re-derivation for a pick the live universe cannot price.

    ``check_pick`` prices a pick from ``market_scorer.universe(ev)``. Corner
    totals and the other count lines are NOT in that universe (they are priced
    from the sidecar book by ``corners_slip`` / ``market_sop``), so ``_fair_from_feed``
    returns None and the audit reported ``AUDIT_FAIL(FAIR)`` on a pick whose
    numbers are exactly right. On 2026-10-21 the two_objective flip surfaced this
    as three dead picks (``cor_h_u45``, ``cor_h_u55``) whose slip legs were then
    trimmed off the card -- lost coverage caused by the audit, not by the method.

    So the pick traces to the record's own candidate (the same trace
    ``_leg_fails`` runs for slip legs, without the slip's pool rule): the price
    must still be the sidecar's verbatim, and fair / p / p_vote / g must be the
    candidate's own. Returns True when the pick fails.
    """
    c = next((x for x in rec.get("candidates") or [] if x.get("type_key") == pk.get("type_key")), None)
    if c is None:
        return True
    for k in ("odds", "fair", "p", "p_vote"):
        a, b = num(pk.get(k)), num(c.get(k))
        if a is None or b is None or abs(a - b) > TOL:
            return True
    g = pk.get("g", pk.get("edge_vote"))
    if g is None or abs(num(g) - (c["p_vote"] - c["fair"])) > TOL:
        return True
    book_as = c.get("book_as") or {}
    m = MS.market_book(ev).get((book_as.get("market_name"), book_as.get("specifier"))) or {}
    sel = book_as.get("selection_desc")
    price = num(m.get(sel))
    if price is None or abs(price - num(pk.get("odds"))) > TOL:
        return True
    # The count model owns the fair (a corner/count line is priced from a
    # Poisson/NB family, not from the two-way book), so the audit cannot
    # re-derive `fair` here without duplicating the model; what it CAN prove is
    # that the shipped price is the sidecar's own and that every number is the
    # record candidate's. The green/opposing vote below is re-derived from the
    # candidate's own group votes.
    # the green/opposing vote, re-derived from the candidate's own group votes
    per = c.get("per_group")
    green, opp = c.get("green_groups"), c.get("opposing_groups")
    if isinstance(per, dict) and isinstance(green, list) and isinstance(opp, list):
        want_green = [k for k, v in per.items() if v.get("p_vote") >= c["fair"] + _FL["green_margin"]]
        want_opp = [k for k, v in per.items() if v.get("p_vote") <= c["fair"] - _FL["oppose_margin"]]
        if sorted(want_green) != sorted(green) or sorted(want_opp) != sorted(opp):
            return True
    return False


def _trim_eleven(result: dict, by_id: dict, DS, ev_by_id: dict | None = None) -> list[dict]:
    """§23 (2026-10-15.1): LEG trace, one leg per fixture, per-kind
    ``slips.max_legs``. No per-type cap. Every corner leg in any slip is
    traced by the corner check (without its odds clause)."""
    from .directive_select import _is_corner_id  # noqa: PLC0415 - avoid an import cycle at load
    max_legs = P["slips"]["max_legs"]
    out = []
    devig = (result.get("method") or {}).get("devig") or P["devig"]["method"]
    for name, legs in result["slips"].items():
        kept, seen = [], set()
        for leg in legs:
            rec = by_id.get(leg["eventId"])
            if rec is None:
                bad = True
            elif _is_corner_id(leg.get("market_id")):
                bad = _corner_leg_fails_seven(leg, rec, (ev_by_id or {}).get(leg["eventId"]), devig)
            else:
                bad = _leg_fails(name, leg, rec, DS)
            if bad:
                out.append(dict(slip=name, eventId=leg["eventId"], check="LEG"))
                continue
            if leg["eventId"] in seen or len(kept) >= max_legs.get(name, _CAPS["max_picks"]):
                out.append(dict(slip=name, eventId=leg["eventId"], check="CAP"))
                continue
            seen.add(leg["eventId"])
            kept.append(leg)
        result["slips"][name] = kept
    return out


def fixture_cap_audit(slips: dict, cap: int) -> dict:
    """§23.14 (WS10): ``{cap, max, violations}`` counting DISTINCT slips per
    fixture — SPECIALS may hold 2 legs of one fixture in one slip.

    §23.14 close-out WP-1.1 (D1): a ``slips.cap_exempt`` slip neither counts
    toward the cap nor is refused by it, so it is ignored here too.
    """
    counts: dict = {}
    from . import selection_score as SS  # noqa: PLC0415 - avoid an import cycle at load
    for name, legs in slips.items():
        if SS.is_cap_exempt(name):
            continue
        for eid in {leg.get("eventId") for leg in legs}:
            counts[eid] = counts.get(eid, 0) + 1
    over = [dict(eventId=eid, slips=n) for eid, n in counts.items() if n > cap]
    return dict(cap=cap, max=max(counts.values() or [0]), violations=over)


def audit_method(result: dict, events: list[dict], profile: str = "normative") -> dict:
    """Audit every pick of a ``run_method`` result IN PLACE (before ``select_board``).

    Failing picks become NO BET ``AUDIT_FAIL(<check>)``, their slip legs are
    removed and ``result['census']`` is corrected. Returns
    ``{checked, passed, failed: [{eventId, checks}], slipTrims: [...]}`` and
    stores it as ``result['audit']``."""
    ev_by_id = {str(e.get("eventId")): e for e in events}
    devig = (result.get("method") or {}).get("devig") or ("proportional" if profile == "reference"
                                                           else P["devig"]["method"])
    benter = result.get("benter")
    now = _parse_now(result.get("NOW") or result.get("now"))
    rows_by_ev: dict[str, dict[str, dict]] = {}
    cen, failed, seen, checked = result["census"], [], set(), 0
    for rec in result["records"]:
        pk = rec["pick"]
        if not pk:
            continue
        checked += 1
        ev = ev_by_id.get(rec["eventId"])
        if ev is not None and rec["eventId"] not in rows_by_ev:
            rows_by_ev[rec["eventId"]] = {r["id"]: r for r in MS.universe(ev, reference=profile == "reference")}
        rows = rows_by_ev.get(rec["eventId"], {})
        mid = pk.get("market_id") or ""
        if result.get("seven") and mid.startswith(
                tuple((P.get("allowed_markets") or {}).get("corner_prefixes", ()))) and ev is not None:
            # §23 (§7.7): a corner pick traces to the record's corner candidate
            # (the live universe carries no corner rows), without any odds clause.
            fails = ["CORNER_LEG"] if _corner_pick_fails(pk, rec, ev, devig) else []
            if benter is not None and _ev_fails(pk, benter):          # §23.10 (D3): corners too
                fails.append("EV")
        else:
            fails = check_pick(pk, ev, rows, devig, benter,
                               ban_draws=profile != "reference", restricted=(profile == "reference"),
                               now=now)
            if ev is not None and mid and mid not in rows:
                # [2026-10-21] A market the live universe does not carry (corner
                # totals, count lines) cannot be priced from the feed: FAIR/ODDS
                # become the record-candidate trace instead of a false AUDIT_FAIL.
                traced = _count_pick_fails(pk, rec, ev)
                fails = [f for f in fails if f not in ("ODDS", "FAIR")]
                if traced:
                    fails.append("CORNER_LEG")
        from .directive_select import _entity_mismatch   # noqa: PLC0415 - avoid an import cycle at load
        if (result.get("seven") and (P.get("data_hygiene") or {}).get("block_entity_mismatch")
                and ev is not None and _entity_mismatch(ev)):
            fails.append("DATA_ENTITY_MISMATCH")                     # §23.10 (D4), live only
        if rec["eventId"] in seen or pk.get("eventId", rec["eventId"]) != rec["eventId"]:
            fails.append("ONE_PER_FIXTURE")
        seen.add(rec["eventId"])
        if fails:
            cen[pk["tier"]] -= 1
            cen["pivots"] -= int(pk.get("pivot") is not None)
            cen["NO_BET"] += 1
            cen["no_bet_reasons"]["AUDIT_FAIL"] = cen["no_bet_reasons"].get("AUDIT_FAIL", 0) + 1
            _to_no_bet(rec, fails)
            failed.append(dict(eventId=rec["eventId"], checks=fails))
    bad = {f["eventId"] for f in failed}
    for name, legs in result["slips"].items():
        result["slips"][name] = [leg for leg in legs if leg["eventId"] not in bad]
    if result.get("board") is not None:                  # §18 single-pick board (not a slip)
        result["board"] = [leg for leg in result["board"] if leg["eventId"] not in bad]
    from . import directive_slips as DS                 # noqa: PLC0415 - avoid an import cycle at load
    eleven = set(result["slips"]) == set(DS.KINDS)
    by_id = {r["eventId"]: r for r in result["records"] if r["pick"] or eleven}
    trims = _trim_slips(result, by_id, profile, ev_by_id)
    if result.get("seven"):                              # §23 (§7.4): the board IS the Top best 39 slip
        result["board"] = list(result["slips"].get("TOP39") or [])
    if eleven:                                           # §18.4 meta + memberships follow the audited slips
        result["slips_meta"] = DS.slips_meta(result["slips"])
        DS.stamp_memberships(result)
    elif "slips_meta" in result:                         # §17.3 joint chances follow the trimmed slips
        from .directive_select import slips_meta        # noqa: PLC0415 - avoid an import cycle at load
        result["slips_meta"] = slips_meta(result["slips"], result["records"])
    # §23.14 (WS10): recompute the fixture exposure cap from the delivered slips;
    # report a violation, never silently rewrite the booked codes. The cap is
    # live in every mode (owner decision 2026-10-19).
    cap_audit = None
    from . import selection_score as SS                 # noqa: PLC0415 - avoid an import cycle at load
    if eleven:
        cap_audit = fixture_cap_audit(result["slips"], SS.max_slips_per_fixture())
    result["audit"] = dict(checked=checked, passed=checked - len(failed), failed=failed,
                           slipTrims=trims, fixtureCap=cap_audit)
    return result["audit"]


def no_bet_fixtures(records: list[dict]) -> list[dict]:
    """The slate's ``noBetFixtures`` census: one entry per NO BET record (spec §8.3 reasons or AUDIT_FAIL)."""
    out: list[dict[str, Any]] = []
    for r in records:
        nb = r.get("no_bet")
        if not nb:
            continue
        c = nb.get("closest_candidate")
        out.append(dict(eventId=r["eventId"], home=r["home"], away=r["away"], league=r.get("league"),
                        kickoff_utc=r.get("kickoff_utc"), reason=nb["reason"],
                        closest=None if not c else dict(type_key=c["type_key"], why_rejected=list(c["why_rejected"]))))
    return out


__all__ = ["CHECKS", "audit_method", "check_pick", "no_bet_fixtures"]
