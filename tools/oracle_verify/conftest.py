"""Shared fixtures: the frozen 10-09 sidecar derived once per session in each profile."""

from __future__ import annotations

import copy
import json

import pytest

from tools.oracle_verify import data, method
from tools.oracle_verify.data import REPO_ROOT, load_json_any, load_params

EVID = REPO_ROOT / "docs" / "evidence" / "directive" / "2026-10-09"
SIDECAR = EVID / "sportybet_sidecar_2026-10-09.json.gz"
MYINDEP = EVID / "session_outputs" / "myindep.json"
PARITY = REPO_ROOT / "docs" / "evidence" / "golden" / "2026-10-02" / "parity_cases.json"
NOW = "2026-10-09T14:25:00Z"


@pytest.fixture(scope="session")
def P():
    return load_params()


@pytest.fixture(scope="session", autouse=True)
def _no_learned_method_state(tmp_path_factory):
    """[2026-10-21] The verifier's numeric pins are CONTRACT pins, not machine pins.

    ``derive()`` reads and stamps ``contract/method_state.json`` — a git-ignored,
    continuously refit artifact (`.git/info/exclude`). Once a refit lands on a box
    (2026-10-21 10:33Z), every suite that derives the frozen 10-09 sidecar silently
    picks up that box's learned state — shrink ``w``, the recalibration source, the
    Benter α/β pair, the H2H skill verdict, kappa — and pins fail locally while
    passing in CI. That is a test-hermeticity bug, not a method change (§16.9: the
    interim behaviour IS the missing/invalid state path).

    Point the DEFAULT state path at a path that does not exist for the whole
    session. A test that wants learned state passes ``state_path=`` explicitly
    (``test_method_v16.test_sha_mismatch_safety_only`` writes its own file).
    """
    absent = tmp_path_factory.mktemp("method_state") / "absent.json"
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(data, "method_state_path", lambda params: absent)
        yield


@pytest.fixture(scope="session")
def sidecar():
    return load_json_any(SIDECAR)


@pytest.fixture(scope="session")
def myindep():
    with open(MYINDEP, encoding="utf-8") as fh:
        return json.load(fh)


@pytest.fixture(scope="session")
def ref_derived(sidecar, P):
    return method.derive(sidecar, P, "reference", NOW)


@pytest.fixture(scope="session")
def norm_derived(sidecar, P):
    return method.derive(sidecar, P, "normative", NOW)


@pytest.fixture(scope="session")
def norm_output(norm_derived, P):
    return method.to_output(norm_derived, P, include_candidates=False)


def myindep_slate(ref: dict, version: str) -> dict:
    """myindep.json converted to the verifier's flat slate form (§12 per-pick fields)."""
    picks = []
    for o in ref["out"]:
        b = o["best"]
        if not b:
            continue
        picks.append({
            "eventId": o["eid"], "home": o["home"], "away": o["away"], "cat": b["cat"], "side": b["side"],
            "odds": b["odds"], "fair": b["fair"], "p": b["p"], "push": b["push"], "edge": b["edge"], "offset": b["off"],
            "tier": o["tier"], "green": list(b["sup"]), "opposing": list(b["opp"]), "applicable": list(b["app"]),
            "per_family": {n: {"p_debiased": v} for n, v in b["per"].items()},
        })
    return {"METHOD_VERSION": version, "NOW": NOW, "picks": picks}


@pytest.fixture()
def ref_slate(myindep, P):
    return copy.deepcopy(myindep_slate(myindep, P["METHOD_VERSION"]))


@pytest.fixture(scope="session")
def P_w1(P):
    """Params with the §17.2 interim shrink caps at 1 (w_k = 1 -> p_val = p_raw).

    Under the real interim caps (0.15 / 0.10) the normative 10-09 slate has 0 picks, so the
    §11.2 / §16 check tests that need picks to tamper with (AH sign, bound market, slip caps,
    EV gate, Shin fair, group tier) run on this pick-bearing lens. Those checks do not depend
    on w; the w-specific rules are tested in test_method_v17.py with the real params."""
    Q = copy.deepcopy(P)
    Q["shrink"]["w_cap_default"] = 1.0
    Q["shrink"]["w_cap_ah"] = 1.0
    return Q


@pytest.fixture(scope="session")
def norm_w1_derived(sidecar, P_w1):
    return method.derive(sidecar, P_w1, "normative", NOW)


@pytest.fixture(scope="session")
def norm_w1_output(norm_w1_derived, P_w1):
    return method.to_output(norm_w1_derived, P_w1, include_candidates=False)


@pytest.fixture(scope="session")
def P_w1_five(P_w1):
    """The P_w1 lens with the §18 eleven slips switched off (slips.eleven = false): the §17 five-slip
    rules (BANKERS/GOALS/GOALRICH/ACCA39/FULL) stay under test as the eleven=false behaviour."""
    Q = copy.deepcopy(P_w1)
    Q["slips"]["eleven"] = False
    return Q


@pytest.fixture(scope="session")
def five_derived(sidecar, P_w1_five):
    return method.derive(sidecar, P_w1_five, "normative", NOW)


@pytest.fixture(scope="session")
def five_output(five_derived, P_w1_five):
    return method.to_output(five_derived, P_w1_five, include_candidates=False)
