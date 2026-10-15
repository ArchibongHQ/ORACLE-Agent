"confirms the 2026-10-15 engine-killer contract shape fails loud"
import copy

import pytest

from .method_params import (
    REQUIRED_PATHS,
    MethodParamsError,
    _resolve,
    load_method_params,
)
from . import directive as D


def _good() -> dict:
    import json
    from pathlib import Path

    repo = Path(__file__).resolve().parents[2]
    return json.loads((repo / "contract" / "method_params.json").read_text(encoding="utf-8"))


def test_load_ok_on_committed_contract(tmp_path):
    import json

    p = tmp_path / "method_params.json"
    p.write_text(json.dumps(_good()), encoding="utf-8")
    assert load_method_params(p)["METHOD_VERSION"]


def test_missing_key_names_dotted_path(tmp_path):
    import json

    bad = _good()
    del bad["gates"]["edge_min"]  # a live key directive.py reads at import
    p = tmp_path / "method_params.json"
    p.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(MethodParamsError, match=r"gates\.edge_min"):
        load_method_params(p)


def test_slips_rename_fails_loud(tmp_path):
    """2026-10-15.1 renamed slips7 -> slips; renaming it back must fail loud."""
    import json

    bad = _good()
    bad["slips7"] = bad.pop("slips")
    p = tmp_path / "method_params.json"
    p.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(MethodParamsError, match=r"slips\.kinds"):
        load_method_params(p)


def test_reference_profile_key_deletion_fails_loud(tmp_path):
    """The frozen 2026-10-09 replay reads its retired keys from reference_profile."""
    import json

    bad = _good()
    del bad["reference_profile"]["type_cap"]
    p = tmp_path / "method_params.json"
    p.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(MethodParamsError, match=r"reference_profile\.type_cap"):
        load_method_params(p)


#: plan §4 Step 3: keys deleted from the live contract (2026-10-15.1).
RETIRED_PATHS = (
    "gates.odds_min", "gates.odds_max", "gates.odds_min_goalrich_over", "gates.goalrich_over_markets",
    "gates.goalrich_low_floor", "gates.banker_odds_min", "gates.banker_odds_max", "gates.banker_p_min",
    "booking.odds_min", "booking.reprice_min_ratio", "caps.max_same_market_per_slip",
    "caps.goal_markets_uncapped", "caps.dc12_uncapped", "team_gates.away_over_odds_max",
    "corners.line", "corners.slip.odds_min", "restricted", "ah_ladder", "dc12",
    "evidence_groups_extra", "rank19", "slips7",
)


def test_no_retired_key_is_required_and_none_is_in_the_contract():
    good = _good()
    for path in RETIRED_PATHS:
        assert not any(r == path or r.startswith(path + ".") for r in REQUIRED_PATHS), path
        with pytest.raises(MethodParamsError):
            _resolve(good, path)


def test_wrong_type_fails(tmp_path):
    import json

    bad = _good()
    bad["caps"]["max_picks"] = "39"
    p = tmp_path / "method_params.json"
    p.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(MethodParamsError, match=r"caps\.max_picks"):
        load_method_params(p)


def test_every_directive_mirror_path_is_required():
    """Every dotted path test_method_params DIRECTIVE_MIRRORS reads must be guarded."""
    import re

    text = (D.__file__ and open(D.__file__, encoding="utf-8").read()) or ""
    used = set(re.findall(r'_MP\["([^"]+)"\]\["([^"]+)"\]', text))
    dotted = {f"{a}.{b}" for a, b in used}
    missing = sorted(dotted - set(REQUIRED_PATHS))
    assert not missing, f"directive.py reads unguarded contract paths: {missing}"


def test_resolve_names_absent_part():
    with pytest.raises(MethodParamsError, match="absent part 'odds_min'"):
        _resolve({"gates": {}}, "gates.odds_min")
