"""W9 independence proof (spec §11.6.2): the verifier's own re-derivation under the
reference profile reproduces session_outputs/myindep.json exactly."""

from __future__ import annotations

import difflib
import json
import subprocess
import sys

from tools.oracle_verify.conftest import NOW, SIDECAR
from tools.oracle_verify.data import REPO_ROOT


def _lines(fixtures):
    out = []
    for eid, f in fixtures:
        out.append(f"{eid} tier={f['tier']} pick={f['pick']}")
        for c in f["cands"]:
            out.append(f"  cand {c}")
    return out


def _ref_view(ref):
    view = []
    for o in ref["out"]:
        b = o["best"]
        view.append((o["eid"], {
            "tier": o["tier"],
            "pick": None if not b else (b["cat"], b["side"], b["sup"], b["opp"], b["app"]),
            "cands": [(c["cat"], c["side"], c["sup"], c["opp"], c["app"]) for c in o["allc"]],
        }))
    return view


def _mine_view(d, order):
    by = {r["eventId"]: r for r in d["fixtures"] if r["status"] == "ANALYSED"}
    view = []
    for eid in order:
        r = by.get(eid)
        if r is None:
            view.append((eid, {"tier": "<not analysed>", "pick": None, "cands": []}))
            continue
        p = r.get("pick")
        view.append((eid, {
            "tier": p["tier"] if p else None,
            "pick": None if not p else (p["cat"], p["side"], p["green"], p["opposing"], p["applicable"]),
            "cands": [(c["cat"], c["side"], c["green"], c["opposing"], c["applicable"]) for c in r["cands"]],
        }))
    return view


def test_calibration(ref_derived, myindep):
    c = ref_derived["calibration"]
    assert [c["H"], c["rho"], c["S"]] == myindep["cal"] == [1.04, -0.1, 1.05]
    assert c["target_n"] == 156


def test_census(ref_derived, myindep):
    ce, rc = ref_derived["census"], myindep["census"]
    assert ce["BETTING_CLOSED"] == rc["started_or_<25min"] == 133
    assert ce["INSUFFICIENT_DATA"] == rc["insufficient_data(season<5 or recent<4)"] == 72
    assert ce["STRONG"] == rc["STRONG"] == 71
    assert ce["SUPPORTED"] == rc["SUPPORTED"] == 4
    assert ce["NO_BET"] == rc["no_market_strongly_supported"] == 91


def test_analysed_event_ids(ref_derived, myindep):
    mine = [r["eventId"] for r in ref_derived["fixtures"] if r["status"] == "ANALYSED"]
    assert mine == [o["eid"] for o in myindep["out"]]


def test_every_pick_and_candidate_categorical(ref_derived, myindep):
    ref = _ref_view(myindep)
    mine = _mine_view(ref_derived, [e for e, _ in ref])
    a, b = _lines(ref), _lines(mine)
    if a != b:
        diff = "\n".join(difflib.unified_diff(a, b, "myindep.json", "oracle_verify", lineterm="", n=1))
        raise AssertionError("reproduction mismatch:\n" + diff[:20000])


def test_floats_within_1e9(ref_derived, myindep):
    by = {r["eventId"]: r for r in ref_derived["fixtures"] if r["status"] == "ANALYSED"}
    bad = []
    for o in myindep["out"]:
        r = by[o["eid"]]
        # myindep stores mu / fh / family lambdas rounded for display (2-3 dp): compare at that precision.
        assert round(r["mu"], 2) == o["mu"] and round(r["aux"]["fh"], 3) == o["fh"], o["eid"]
        for name, f in o["fams"].items():
            mf = r["fams"][name]
            assert (round(mf["lh"], 2), round(mf["la"], 2), mf["n"]) == (f["lh"], f["la"], f["n"]), (o["eid"], name)
        pairs = list(zip(o["allc"], r["cands"]))
        if o["best"]:
            pairs.append((o["best"], r["pick"]))
        for rc, mc in pairs:
            for k1, k2 in (("odds", "odds"), ("fair", "fair"), ("p", "p"), ("push", "push"), ("edge", "edge"), ("off", "offset")):
                if abs(rc[k1] - mc[k2]) > 1e-9:
                    bad.append((o["eid"], rc["cat"], rc["side"], k1, rc[k1], mc[k2]))
            for n, v in rc["per"].items():
                if abs(v - mc["p_hat"][n]) > 1e-9:
                    bad.append((o["eid"], rc["cat"], rc["side"], n, v, mc["p_hat"][n]))
    assert not bad, bad[:20]


def test_acca39_reference_order(ref_derived, myindep):
    """§11.6.2: the pre-reprice 39-acca = first 39 STRONG by the reference rk."""
    strong = [o for o in myindep["out"] if o["tier"] == "STRONG"]
    rk = sorted(strong, key=lambda o: (-len(o["best"]["sup"]), -len(o["best"]["sup"]) / len(o["best"]["app"]),
                                       -o["best"]["edge"], -o["best"]["p"]))
    assert [l["eventId"] for l in ref_derived["slips"]["ACCA39"]] == [o["eid"] for o in rk[:39]]


def test_derive_cli_reproduces(tmp_path, myindep):
    out = tmp_path / "picks.json"
    r = subprocess.run([sys.executable, "-m", "tools.oracle_verify", "derive", "--sidecar", str(SIDECAR), "--now", NOW,
                        "--profile", "reference", "--out", str(out), "--no-candidates"],
                       cwd=REPO_ROOT, capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stderr
    d = json.loads(out.read_text(encoding="utf-8"))
    assert [d["calibration"][k] for k in ("H", "rho", "S")] == [1.04, -0.1, 1.05]
    exp = {(o["eid"], o["best"]["cat"] + " " + o["best"]["side"], o["tier"]) for o in myindep["out"] if o["best"]}
    assert {(p["eventId"], p["type_key"], p["tier"]) for p in d["picks"]} == exp
