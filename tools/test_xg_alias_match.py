"""xG table lookup: conservative club-affix/alias fold (xg_funnel.xg_lookup_keys).

Live miss 2026-10-12: the table holds `como`, `auxerre`, `la coruna`; the
sidecar said `Como 1907`, `AJ Auxerre`, `RC Deportivo`. No network.
"""
import json

try:
    import xg_funnel as xf
except ImportError:  # repo root on sys.path instead of tools/
    from tools import xg_funnel as xf

try:
    import fetch_xg_fallback as fxf
except ImportError:
    from tools import fetch_xg_fallback as fxf

TABLE = {
    "como": {"xgf": 1.1, "xga": 1.3},
    "auxerre": {"xgf": 1.2, "xga": 1.4},
    "la coruna": {"xgf": 1.0, "xga": 1.0},
}


def test_alias_three_live_misses_now_match():
    for team, key in (("Como 1907", "como"), ("AJ Auxerre", "auxerre"), ("RC Deportivo", "la coruna")):
        found = xf.find_record(TABLE, team)
        assert found is not None and found[0] == key, team


def test_alias_exact_match_always_wins_over_stripped():
    table = {"como 1907": {"xgf": 9.0}, "como": {"xgf": 1.0}}
    key, rec = xf.find_record(table, "Como 1907")
    assert key == "como 1907" and rec["xgf"] == 9.0


def test_alias_previous_keys_unchanged_and_stripped_only_appended():
    # Every previously produced key stays first, in the same order.
    keys = xf.xg_lookup_keys("Getafe CF")
    assert keys[:2] == ("getafe cf", "getafe")
    assert xf.xg_lookup_keys("Arsenal") == ("arsenal",)
    assert xf.xg_lookup_keys("Real Madrid") == ("real madrid",)


def test_alias_does_not_invent_matches_for_unrelated_teams():
    assert xf.find_record(TABLE, "Real Madrid") is None
    assert xf.find_record(TABLE, "Comoros") is None
    assert xf.find_record(TABLE, "") is None
    # A bare affix token is never stripped to nothing.
    assert xf.xg_lookup_keys("FC") == ("fc",)


def test_alias_fallback_residual_uses_same_lookup(tmp_path):
    p = tmp_path / "table.json"
    p.write_text(json.dumps(TABLE), encoding="utf-8")
    residual = fxf._residual_teams(["Como 1907", "AJ Auxerre", "RC Deportivo", "Brand New FC"], p)
    assert residual == ["Brand New FC"]
