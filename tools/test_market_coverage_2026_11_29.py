"""Owner 2026-11-29: every acquired market is analysed or recorded with a reason; nothing is dropped silently."""
from tools import hfpts_market_coverage as C


def _event(*names):
    return {"odds": {"allMarkets": [{"id": mid, "name": nm, "outcomes": []} for mid, nm in names]}}


def _leg(name):
    return {"book_as": {"market_name": name}}


def test_a_market_with_a_priced_leg_is_priced():
    cov = C.fixture_coverage(_event(("18", "Over/Under"), ("1", "1X2")), [_leg("Over/Under"), _leg("1X2")])
    assert {d["status"] for d in cov.values()} == {"priced"}


def test_every_acquired_name_gets_a_status_and_a_reason_when_not_priced():
    ev = _event(("18", "Over/Under"), ("1", "1X2"), ("999999", "Some Player Prop Market"))
    cov = C.fixture_coverage(ev, [_leg("Over/Under")])
    assert set(cov) == {"Over/Under", "1X2", "Some Player Prop Market"}           # no name vanishes
    for name, d in cov.items():
        assert d["status"] in C.STATUSES
        if d["status"] != "priced":
            assert d["reason"], name


def test_unknown_market_is_unrecognised_with_a_reason():
    cov = C.fixture_coverage(_event(("999999", "Zzz Unheard Of Market")), [])
    d = cov["Zzz Unheard Of Market"]
    assert d["status"] == "unrecognised" and d["reason"]


def test_summary_counts_each_name_once_and_reports_zero_silent_drops():
    a = C.fixture_coverage(_event(("18", "Over/Under"), ("999999", "Zzz Market")), [_leg("Over/Under")])
    b = C.fixture_coverage(_event(("18", "Over/Under"), ("999999", "Zzz Market")), [])
    s = C.summarise({"a": a, "b": b})
    names = [r["name"] for r in s["rows"]]
    assert sorted(names) == sorted(set(names)) == ["Over/Under", "Zzz Market"]
    ou = next(r for r in s["rows"] if r["name"] == "Over/Under")
    assert ou["fixtures"] == 2 and ou["priced_fixtures"] == 1
    assert s["silent_drops"] == 0 and s["fixtures"] == 2 and sum(s["by_status"].values()) == s["names"]


def test_a_registry_failure_is_recorded_not_raised(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(C.registry, "classify", boom)
    st, fam, why = C.classify_name("1", "1X2")
    assert st == "unrecognised" and "registry error" in why
