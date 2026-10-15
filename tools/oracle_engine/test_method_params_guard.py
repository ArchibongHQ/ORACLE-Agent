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
    del bad["gates"]["odds_min"]  # the exact 2026-10-15 killer
    p = tmp_path / "method_params.json"
    p.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(MethodParamsError, match=r"gates\.odds_min"):
        load_method_params(p)


def test_slips7_rename_fails_loud(tmp_path):
    """The 2026-10-15 working-tree edit renamed slips7 -> slips."""
    import json

    bad = _good()
    bad["slips"] = bad.pop("slips7")
    p = tmp_path / "method_params.json"
    p.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(MethodParamsError, match=r"slips7\.kinds"):
        load_method_params(p)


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
