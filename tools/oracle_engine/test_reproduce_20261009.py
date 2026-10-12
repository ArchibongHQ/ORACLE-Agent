"""[2026-10-09 W2/W9] The engine reproduces the frozen 2026-10-09 reference run.

Spec: docs/method/ORACLE_METHOD.md §11.6 + §13.1. Under ``profile="reference"``
the method engine, fed the frozen sidecar with the clock pinned to
2026-10-09T14:25:00Z (§11.6: 14:25 also reproduces the census exactly; 14:21
moves sr:match:75264146 from BETTING_CLOSED to INSUFFICIENT_DATA), must equal
``session_outputs/myindep.json`` EXACTLY: calibration, census, the analysed
eventId set, every pick (market, flags, applicable, opposing, tier, p, edge,
odds, fair) and every scored candidate.

The second half is the normative-profile smoke test (§13.2: normative picks may
legitimately differ from the reference).
"""
from __future__ import annotations

import gzip
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

from . import directive_select as D
from .directive import METHOD_PARAMS, METHOD_VERSION

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "docs" / "evidence" / "directive" / "2026-10-09"
NOW = datetime(2026, 10, 9, 14, 25, tzinfo=timezone.utc)


def _events():
    with gzip.open(FIX / "sportybet_sidecar_2026-10-09.json.gz", "rt", encoding="utf-8") as fh:
        return json.load(fh)["events"]


@pytest.fixture(scope="module")
def ref_doc():
    with open(FIX / "session_outputs" / "myindep.json", encoding="utf-8") as fh:
        return json.load(fh)


@pytest.fixture(scope="module")
def ref_run():
    return D.run_method(_events(), NOW, profile="reference")


#: §17 (2026-10-12.1): the interim shrink (w <= 0.15) leaves the 10-09 slate without picks, so the
#: structural smoke below runs on a learned shrink weight of 1 (cap lifted, p_val = p_raw). The
#: interim day itself is locked in test_method_amendments_17.py.
W1_STATE = {"shrink": {k: {"w": 1.0, "se": 0.01, "n": METHOD_PARAMS["shrink"]["outcomes_min_n"]}
                       for k in METHOD_PARAMS["shrink"]["classes"]}}


@pytest.fixture(scope="module")
def norm_run():
    return D.run_method(_events(), NOW, profile="normative", method_state=W1_STATE)


def _analysed(res):
    return {r["eventId"] for r in res["records"]
            if not (r["no_bet"] and r["no_bet"]["reason"] in ("BETTING_CLOSED", "INSUFFICIENT_DATA"))}


def _ne(a, b) -> bool:
    """Exact for labels/lists; floats within 1e-12 (CI on Linux differs in the 17th digit)."""
    if isinstance(a, float) and isinstance(b, float):
        return abs(a - b) > 1e-12
    return a != b


def _diff_lines(res, ref_doc) -> list[str]:
    """Line-by-line differences (empty = exact reproduction)."""
    out: list[str] = []
    by = {r["eventId"]: r for r in res["records"]}
    for x in ref_doc["out"]:
        r = by.get(x["eid"])
        if r is None:
            out.append(f"{x['eid']}: missing from engine output")
            continue
        b, p = x["best"], r["pick"]
        if (b is None) != (p is None):
            out.append(f"{x['eid']}: ref {b and (b['cat'], b['side'])} vs engine {p and (p['cat'], p['side'])}")
            continue
        if b is not None:
            exp = dict(cat=b["cat"], side=b["side"], green=b["sup"], opposing=b["opp"], applicable=b["app"],
                       tier=x["tier"], odds=b["odds"], fair=b["fair"], p=b["p"], edge=b["edge"], push=b["push"])
            for k, v in exp.items():
                if _ne(p[k], v):
                    out.append(f"{x['eid']} pick.{k}: ref {v!r} vs engine {p[k]!r}")
            for fam, v in b["per"].items():
                got = p["per_family"].get(fam, {}).get("p_debiased")
                if _ne(got, v):
                    out.append(f"{x['eid']} pick.per[{fam}]: ref {v!r} vs engine {got!r}")
        cands = r["candidates"]
        if len(cands) != len(x["allc"]):
            out.append(f"{x['eid']}: {len(x['allc'])} ref candidates vs {len(cands)}")
            continue
        for a, c in zip(x["allc"], cands):
            tag = f"{x['eid']} {a['cat']} {a['side']}"
            if (a["cat"], a["side"]) != (c["cat"], c["side"]):
                out.append(f"{tag}: engine has {c['cat']} {c['side']} in this slot")
                continue
            if ("off" in a) != c["selectable"]:
                out.append(f"{tag}: selectable ref {'off' in a} vs engine {c['selectable']}")
            for k_ref, k_eng in (("odds", "odds"), ("fair", "fair"), ("p", "p"), ("edge", "edge"),
                                 ("push", "push"), ("sup", "green"), ("opp", "opposing"), ("app", "applicable")):
                if _ne(a[k_ref], c[k_eng]):
                    out.append(f"{tag} {k_eng}: ref {a[k_ref]!r} vs engine {c[k_eng]!r}")
            if "off" in a and _ne(a["off"], c["offset"]):
                out.append(f"{tag} offset: ref {a['off']!r} vs engine {c['offset']!r}")
            for fam, v in a["per"].items():
                got = c["per_family"][fam]["p_debiased"]
                if _ne(got, v):
                    out.append(f"{tag} per[{fam}]: ref {v!r} vs engine {got!r}")
    return out


# ── reference profile: exact reproduction ────────────────────────────────────
def test_reference_calibration_and_census(ref_run, ref_doc):
    cal = ref_run["calibration"]
    assert [cal["H"], cal["rho"], cal["S"]] == ref_doc["cal"] == [1.04, -0.1, 1.05]
    assert cal["target_n"] == 156
    c, rc = ref_run["census"], ref_doc["census"]
    assert c["BETTING_CLOSED"] == rc["started_or_<25min"] == 133
    assert c["INSUFFICIENT_DATA"] == rc["insufficient_data(season<5 or recent<4)"] == 72
    assert c["STRONG"] == rc["STRONG"] == 71
    assert c["SUPPORTED"] == rc["SUPPORTED"] == 4
    assert c["NO_BET"] == rc["no_market_strongly_supported"] == 91
    # §8.3 closest-candidate headline census on 10-09
    assert c["closest_headline"] == {"OPPOSING": 52, "FLAGS": 14, "P": 14, "VETO": 8, "EDGE": 2, "NONE": 1}
    assert c["no_bet_reasons"] == {"NO_MARKET_PASSES": 83, "DATA_DISAGREEMENT": 8}
    assert ref_run["METHOD_VERSION"] == METHOD_VERSION


def test_reference_analysed_eventid_set(ref_run, ref_doc):
    assert _analysed(ref_run) == {x["eid"] for x in ref_doc["out"]}


def test_reference_picks_and_candidates_exact(ref_run, ref_doc):
    diff = _diff_lines(ref_run, ref_doc)
    if diff:
        print("\n".join(diff[:200]))
    assert not diff, f"{len(diff)} differences vs myindep.json (first: {diff[0]})"


def test_reference_offsets_match_spec_table(ref_run):
    spec = {"Over/Under Over 1.5": (0.0185, 41), "Draw No Bet Away": (0.0051, 117),
            "Asian Handicap Away (+1)": (0.0816, 45), "Asian Handicap Home (+1)": (0.0306, 19),
            "1X2 Draw": (-0.0007, 16), "2nd Half - Double Chance Home or Away": (-0.0253, 138)}
    for k, (off, n) in spec.items():
        o = ref_run["offsets"][k]
        assert o["n"] == n and round(o["offset"], 4) == off and o["selectable"]


def test_reference_acca39_is_first_39_strong_by_rk(ref_run, ref_doc):
    strong = [x for x in ref_doc["out"] if x["tier"] == "STRONG"]
    rk = lambda x: (len(x["best"]["sup"]), len(x["best"]["sup"]) / len(x["best"]["app"]),  # noqa: E731
                    x["best"]["edge"], x["best"]["p"])
    want = [x["eid"] for x in sorted(strong, key=rk, reverse=True)][:39]
    assert [leg["eventId"] for leg in ref_run["slips"]["ACCA39"]] == want


# ── normative profile: smoke ─────────────────────────────────────────────────
def test_normative_smoke(norm_run):
    res = norm_run
    picks = [r for r in res["records"] if r["pick"]]
    acca = res["board"]                      # §18: the single-pick board (no ACCA39 slip in normative)
    assert 0 < len(acca) <= METHOD_PARAMS["caps"]["max_picks"]
    for r in picks:
        pk = r["pick"]
        assert not D.is_restricted(pk["cat"], pk["side"]), pk["type_key"]
        assert not pk["restricted"]
        # §16.3: tiers are counted on evidence groups, not families
        g, a = len(pk["green_groups"]), len(pk["groups"])
        if pk["tier"] == "STRONG":
            assert (g >= 3 or (g >= 2 and g == a)) and not pk["opposing_groups"]
        else:
            assert pk["tier"] == "SUPPORTED"
            assert g == a >= 2 and not pk["opposing_groups"]
        assert "Context" not in pk["applicable"]                       # §16.2 display-only
        # §17.1: edge / p_min on p_val (``edge``/``p``), the 0.15 veto on the vote probability
        assert pk["edge"] >= 0.03 and abs(pk["edge_vote"]) <= 0.15 and pk["p"] >= 0.5
        if pk["ev_gate_applies"]:                                      # §16.6 / §19.3 (off for picks)
            assert pk["ev_gate"] >= METHOD_PARAMS["gates"]["ev_min"]
        assert pk["eventId"] == r["eventId"]
        if pk["cat"] == "Asian Handicap":
            assert pk["ah"]["label"] == f"Asian Handicap {pk['side']}"
            assert pk["book_as"]["market_name"] == "Handicap"
    # SUPPORTED legs only after every STRONG leg in the 39-acca (D6)
    tiers = [leg["tier"] for leg in acca]
    assert tiers == sorted(tiers, key=lambda t: t != "STRONG")
    # type cap <= 12 per slip (§18.1: the leg's own cap type; exempt slips / goal markets / DC12 excluded)
    from . import directive_slips as DS
    assert set(res["slips"]) == set(DS.KINDS)
    for name, legs in res["slips"].items():
        counts: dict = {}
        for leg in legs:
            if not DS.type_cap_exempt(name, leg["market_id"]):
                counts[leg["cap_type"]] = counts.get(leg["cap_type"], 0) + 1
        assert max(counts.values(), default=0) <= METHOD_PARAMS["caps"]["max_same_market_per_slip"], name
        assert len(legs) <= METHOD_PARAMS["caps"]["max_picks"] and len({x["eventId"] for x in legs}) == len(legs)
    # AH pivots are recorded with their trigger
    piv = [r["pick"]["pivot"] for r in picks if r["pick"]["pivot"]]
    assert piv and all(D.is_restricted(*p["from_type_key"].split(" ", 1)) or "Under" in p["from_type_key"]
                       for p in piv)
    assert res["census"]["pivots"] == len(piv)
    # goal-rich only by tournament id (Tier A) or leagueId slate evidence (Tier B)
    ids = {x["tournament_id"] for x in METHOD_PARAMS["goal_rich"]["leagues"]}
    tier_b = D._tier_b_leagues(_events())
    for r in res["records"]:
        lab = r["labels"]
        if lab["goal_rich"]:
            assert lab["senior"]
            assert (lab["goal_rich_tier"] == "A" and r["leagueId"] in ids) or \
                   (lab["goal_rich_tier"] == "B" and r["leagueId"] in tier_b)
        if r["league"] == "Ligue 2" and r["leagueId"] != "sr:tournament:182":
            assert lab["goal_rich_tier"] != "A"
    assert res["method_state_sha256"] is None or len(res["method_state_sha256"]) == 64     # §16.9
    # every NO BET carries one of the five reasons
    assert {r["no_bet"]["reason"] for r in res["records"] if r["no_bet"]} <= set(D.NO_BET_REASONS)
    print(f"normative: {res['census']}; board={len(acca)} slips={ {k: len(v) for k, v in res['slips'].items()} }")


def test_normative_restricted_is_scored_never_shipped(norm_run):
    scored = [c for r in norm_run["records"] for c in r["candidates"] if c["restricted"]]
    assert scored and not any(re.match(r"^Under", c["side"]) is None and c["cat"] == "Over/Under"
                              for c in scored)
