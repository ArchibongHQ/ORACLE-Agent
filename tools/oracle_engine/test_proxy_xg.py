"""[2026-10-03 R2] `gismo-proxy` xG must never enter the lambda ensemble.

THE DEFECT
    `estimate_lambdas`'s "S4 xG attack x defence" block read `ev["xg"]` with no
    `src` filter at all. A `gismo-proxy` row is a FIT ON THE SAME SEASON GOALS
    the S1/S3 sources already use, so accepting it double-counted one signal and
    -- worse -- set `has_real_xg` True, which feeds `anchor.model_weight`'s +0.10
    term, which feeds `p_blend`, which is the number every shipped probability
    comes from. So this was never a diagnostics-only defect.

THE RULE UNDER TEST
    Either side's `src` starting with `gismo-proxy`/`proxy` (case-insensitively)
    drops S4 entirely. Absent `src` stays real, matching the TS `isRealXgSide`.

These live in their own file rather than in `test_fixes_devig.py` because the
assertions span four modules (the lambda ensemble plus the three other call sites
of the shared predicate) and one of them needs the sidecar fixture, which that
file deliberately does not read.
"""
from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tools.oracle_engine import oracle_indep_model as model
from tools.oracle_engine.oracle_indep_model import estimate_lambdas
from tools.oracle_engine.xg_source import (
    PROXY_XG_SRC_PREFIXES,
    is_proxy_xg_side,
    is_real_xg_side,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"

XG_KEY = "xG attack x defence"
GOLDEN_NOW = datetime(2026, 10, 3, 9, tzinfo=timezone.utc)


def _ev(home_xg: dict, away_xg: dict) -> dict:
    """A fixture where the xG source is the ONLY thing under test.

    The venue fields matter: home attack prefers `venueXgf` and away defence
    prefers `venueXga`, so a proxy row must be rejected before any of that, and
    the plain `xgf`/`xga` must be present for away attack / home defence. The
    recent-match rows exist so `venue_*_used` is True and the preferred path is
    the one exercised -- the bug was reachable on both paths and must be closed
    on both.
    """
    return {
        "home": "H",
        "away": "A",
        "stats": {
            "recentMatchDetails": {
                "home": [{"venue": "home", "gf": 1.4, "ga": 1.1} for _ in range(4)],
                "away": [{"venue": "away", "gf": 1.0, "ga": 1.2} for _ in range(4)],
            },
        },
        "xg": {
            "home": {"venueXgf": 1.8, "venueXga": 0.6, "venueN": 5,
                     "xgf": 1.8, "xga": 0.6, **home_xg},
            "away": {"venueXgf": 1.0, "venueXga": 1.2, "venueN": 5,
                     "xgf": 1.0, "xga": 1.2, **away_xg},
        },
    }


def _la_roche() -> dict:
    with open(FIXTURES / "la_roche_2026-10-03.json", encoding="utf-8") as fh:
        return json.load(fh)["event"]


# ── 1. the acceptance test ───────────────────────────────────────────────────
def test_proxy_xg_produces_no_xg_source():
    """THE acceptance test: a proxy row yields no `"xG attack x defence"` key.

    Asserted as key-absence rather than a value, because the bug was not a
    wrong number -- it was a source that should not have existed at all, blended
    at weight 0.30 (the joint-highest in the ensemble).
    """
    lams = estimate_lambdas(_ev({"src": "gismo-proxy"}, {"src": "gismo-proxy"}))
    assert XG_KEY not in lams["sources"]


def test_proxy_xg_still_leaves_the_genuine_sources_in_place():
    """Skipping S4 must not skip the ensemble: the point is independence, not
    "this fixture is unusable". A proxy fixture is priced off its real sources.
    """
    lams = estimate_lambdas(_ev({"src": "gismo-proxy"}, {"src": "gismo-proxy"}))
    assert lams["source_count"] >= 1
    assert "venue-split recent goals" in lams["sources"]
    assert lams["mu"] > 0


# ── 2. the reverse: real xG still produces the source ───────────────────────
def test_real_xg_still_produces_the_source():
    """A named non-proxy provider is real xG. This is the control for test 1 --
    without it, "no key" would also pass if S4 were simply deleted."""
    lams = estimate_lambdas(_ev({"src": "understat"}, {"src": "understat"}))
    assert XG_KEY in lams["sources"]
    assert lams["sources"][XG_KEY][2] == pytest.approx(0.30)


# ── 3. cross-engine parity ────────────────────────────────────────────────────
_TS_DOCTRINE = (
    Path(__file__).resolve().parents[2]
    / "packages" / "engine" / "src" / "marketsV3" / "doctrineLayer.ts"
)


def _ts_source() -> str:
    assert _TS_DOCTRINE.is_file(), f"TS mirror missing at {_TS_DOCTRINE}"
    return _TS_DOCTRINE.read_text(encoding="utf-8")


def test_ts_mirror_shares_the_python_proxy_prefixes():
    """The TS `isProxyXgSide` and this module state the SAME rule, and the repo
    already has the pattern for pinning it (`test_selection_staking.py` reads the
    TS source and asserts equality).

    They did NOT agree: TS matched only the literal `"gismo-proxy"`, case-
    sensitively, so `"Gismo-Proxy"` was credited as REAL xG by the TS engine
    (+0.10 blend bonus, DQS, corroboration) while Python correctly treated it as
    a proxy — the same row read two ways by the two engines, which is the exact
    double-count this layer exists to prevent. TS has been aligned; this test is
    what stops it drifting back.
    """
    src = _ts_source()
    assert "PROXY_XG_SRC_PREFIXES" in src, (
        "the TS predicate no longer declares a named prefix list — if it was "
        "inlined, re-point this test at whatever now owns the rule"
    )
    for prefix in PROXY_XG_SRC_PREFIXES:
        assert f'"{prefix}"' in src, (
            f"TS isProxyXgSide no longer matches the {prefix!r} prefix this "
            f"module treats as a proxy; the two engines would disagree"
        )


@pytest.mark.parametrize(
    "src_value,proxy",
    [
        ("gismo-proxy", True),
        ("gismo-proxy-v2", True),
        ("Gismo-Proxy", True),      # the case that used to defeat TS
        ("GISMO-PROXY", True),
        ("proxy", True),
        ("proxy-2", True),
        ("understat", False),
        ("sofascore", False),
        ("", False),
        (None, False),              # absent src stays real, never assumed proxy
    ],
)
def test_proxy_predicate_is_case_insensitive_and_covers_the_family(src_value, proxy):
    """The predicate a capitalisation bug defeated. Python is the authority;
    TS is asserted to match by the test above."""
    assert is_proxy_xg_side({"src": src_value, "xgf": 1.5}) is proxy


def test_real_xg_requires_a_finite_number_and_a_non_proxy_src():
    assert is_real_xg_side({"src": "understat", "xgf": 1.5}) is True
    assert is_real_xg_side({"src": "gismo-proxy", "xgf": 1.5}) is False
    assert is_real_xg_side({"src": "Gismo-Proxy", "xgf": 1.5}) is False
    assert is_real_xg_side({"src": "understat", "xgf": float("nan")}) is False
    assert is_real_xg_side({"src": "understat", "xgf": float("inf")}) is False
    assert is_real_xg_side({"src": "understat"}) is False
    # a numeric STRING is not a real observation — the TS side requires a number
    assert is_real_xg_side({"src": "understat", "xgf": "1.5"}) is False
    assert is_real_xg_side(None) is False
    assert is_real_xg_side("nonsense") is False


def test_la_roche_real_sidecar_fixture_is_a_proxy_and_is_rejected():
    """The real 2026-10-03 sidecar event, unmodified.

    La Roche VF v Aubagne carries `gismo-proxy` on BOTH xG sides at the top
    level and inside `stats` (fixture lines ~985/991 and ~1041/1047). So the
    fixture that drove the 672/683 mislabel is the acceptance case -- if this
    passes, the production defect is closed.
    """
    ev = _la_roche()
    lams = estimate_lambdas(ev, now=GOLDEN_NOW)
    assert XG_KEY not in lams["sources"], (
        "the sidecar event's gismo-proxy xG still entered the lambda ensemble"
    )
    assert lams["has_real_xg"] is False


def test_la_roche_with_the_src_retagged_produces_the_source():
    """The positive case on the SAME numbers.

    Changing only `src` from `gismo-proxy` to a real provider -- no figure
    touched -- is what makes the exclusion provably about provenance and not
    about this fixture's xG values.
    """
    ev = _la_roche()
    for holder in (ev, ev.get("stats") or {}):
        xg = holder.get("xg") if isinstance(holder, dict) else None
        if not isinstance(xg, dict):
            continue
        for side in ("home", "away"):
            if isinstance(xg.get(side), dict):
                xg[side]["src"] = "understat"

    lams = estimate_lambdas(ev, now=GOLDEN_NOW)
    assert XG_KEY in lams["sources"], (
        "real xG was rejected too -- the exclusion is over-broad, not the source"
    )
    assert lams["has_real_xg"] is True


# ── 3. has_real_xg ───────────────────────────────────────────────────────────
@pytest.mark.parametrize("src,expected", [
    ("gismo-proxy", False),
    ("gismo-proxy-ols", False),
    ("proxy", False),
    ("proxy-2", False),
    ("understat", True),
    (None, True),
])
def test_has_real_xg_follows_provenance(src, expected):
    """`has_real_xg` is the model-weight credit, so it must track the source
    rule exactly rather than merely the presence of numbers."""
    kw = {} if src is None else {"src": src}
    lams = estimate_lambdas(_ev(kw, dict(kw)))
    assert lams["has_real_xg"] is expected
    assert (XG_KEY in lams["sources"]) is expected


# ── 4. the rule is "either side" ─────────────────────────────────────────────
@pytest.mark.parametrize("home_src,away_src,label", [
    ("gismo-proxy", "gismo-proxy", "both proxy"),
    ("understat", "gismo-proxy", "home real, away proxy"),
    ("gismo-proxy", "understat", "home proxy, away real"),
])
def test_either_side_being_proxy_drops_the_source(home_src, away_src, label):
    """A mixed fixture is rejected.

    Home attack and away defence are ONE product (`xgf_h * xga_a`), and away
    attack / home defence the other. If only one side were checked, a
    half-proxy product would still double-count -- and the "real" side would be
    vouching for a proxy partner.
    """
    lams = estimate_lambdas(_ev({"src": home_src}, {"src": away_src}))
    assert XG_KEY not in lams["sources"], f"{label} was accepted"


def test_the_rule_is_not_satisfiable_by_mixing_sides():
    """The mixed case must be rejected, not merely flagged: no partial credit."""
    both_real = estimate_lambdas(_ev({"src": "understat"}, {"src": "understat"}))
    mixed = estimate_lambdas(_ev({"src": "understat"}, {"src": "gismo-proxy"}))
    assert both_real["has_real_xg"] is True
    assert mixed["has_real_xg"] is False


# ── 5. case-insensitivity ────────────────────────────────────────────────────
@pytest.mark.parametrize("src", ["Gismo-Proxy", "Gismo-Proxy-OLS", "PROXY", "ProXy"])
def test_proxy_detection_is_case_insensitive(src):
    """The `gates_protocol` copy matched only `"gismo-proxy"` and did not
    case-fold, so `"Gismo-Proxy"` slipped past the DQS proxy penalty. Now one
    predicate serves all four call sites, so this holds for all of them.
    """
    assert is_proxy_xg_side({"xgf": 1.5, "src": src}) is True
    assert is_real_xg_side({"xgf": 1.5, "src": src}) is False
    assert XG_KEY not in estimate_lambdas(_ev({"src": src}, {"src": src}))["sources"]


def test_gates_protocol_now_catches_the_mixed_case_src():
    """The behaviour fix, asserted at the call site that had the bug."""
    from tools.oracle_engine.gates_protocol import _is_proxy_xg_side

    assert _is_proxy_xg_side({"xgf": 1.5, "src": "Gismo-Proxy"}) is True
    assert _is_proxy_xg_side({"xgf": 1.5, "src": "gismo-proxy-ols"}) is True
    assert _is_proxy_xg_side({"xgf": 1.5, "src": "understat"}) is False


def test_gates_protocol_non_dict_side_is_not_a_crash():
    """`_d` coerces a non-dict to `{}`, so a malformed side is "not proxy"
    rather than an exception -- unchanged behaviour, still asserted."""
    from tools.oracle_engine.gates_protocol import _is_proxy_xg_side

    assert _is_proxy_xg_side(None) is False
    assert _is_proxy_xg_side("gismo-proxy") is False


# ── 6. absent src = real (TS semantics) ──────────────────────────────────────
def test_absent_src_is_real():
    """Legacy and test producers predate the tag. Assuming untagged == proxy
    would silently delete xG from the whole fleet; assuming untagged == real is
    what the TS does and what the fixture format supports."""
    assert is_proxy_xg_side({"xgf": 1.5}) is False
    assert is_real_xg_side({"xgf": 1.5}) is True
    assert XG_KEY in estimate_lambdas(_ev({}, {}))["sources"]


def test_empty_and_null_src_are_real():
    """`src: null` and `src: ""` are the ABSENT case, not a proxy claim."""
    for src in (None, "", "   "):
        assert is_proxy_xg_side({"xgf": 1.5, "src": src}) is False


# ── the other three call sites, now on the shared predicate ─────────────────
def test_all_four_call_sites_agree_on_the_same_rows():
    """One definition means the four consumers cannot disagree about a row.

    Before this change `gates_protocol` answered True for `"proxy"`-tagged rows
    that the other three called real, and False for `"Gismo-Proxy"` rows that
    they all called proxy -- so DQS and the lambda ensemble were reading
    different data.
    """
    from tools.oracle_engine.analyst import _xg_flagged
    from tools.oracle_engine.doctrine import _is_real_xg_side
    from tools.oracle_engine.evidence import _real_xg
    from tools.oracle_engine.gates_protocol import _is_proxy_xg_side

    rows = [
        {"xgf": 1.5, "xga": 0.8, "src": "gismo-proxy"},
        {"xgf": 1.5, "xga": 0.8, "src": "gismo-proxy-ols"},
        {"xgf": 1.5, "xga": 0.8, "src": "Gismo-Proxy"},
        {"xgf": 1.5, "xga": 0.8, "src": "proxy-2"},
        {"xgf": 1.5, "xga": 0.8, "src": "understat"},
        {"xgf": 1.5, "xga": 0.8},
    ]
    expected = [True, True, True, True, False, False]

    for row, proxied in zip(rows, expected):
        assert _is_proxy_xg_side(row) is proxied
        assert _is_real_xg_side(row) is (not proxied)
        assert (_real_xg(row) is None) is proxied
        assert _xg_flagged({"home": row})["home"]["kind"] == ("proxy" if proxied else "real")


def test_no_second_copy_of_the_exclusion_tuple_remains():
    """Structural guard: a hand-rolled fifth copy is exactly the failure mode
    this change removes -- `gates_protocol` had already drifted that way.

    Parsed, not grepped: a comment or docstring MENTIONING "gismo-proxy" is
    documentation, whereas a `startswith` CALL on that literal is a predicate.
    Only the latter is a duplication. Test files are excluded -- they name the
    srcs as fixtures on purpose.
    """
    import ast

    here = Path(__file__).resolve().parent
    offenders = []
    for path in sorted(here.glob("*.py")):
        if path.name in ("xg_source.py", Path(__file__).name) or path.name.startswith("test_"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "startswith"):
                continue
            for arg in node.args:
                value = arg.value if isinstance(arg, ast.Constant) else None
                if isinstance(value, str) and value.startswith(("gismo-proxy", "proxy")):
                    offenders.append(f"{path.name}:{node.lineno}")
    assert offenders == [], (
        f"proxy-xG exclusion re-implemented via startswith in: {offenders}"
    )


def test_all_four_call_sites_import_the_shared_predicate():
    """Positive half of the guard: the four sites must be reading `xg_source`,
    not merely stopping their own hand-rolled checks."""
    here = Path(__file__).resolve().parent
    for name in ("doctrine", "evidence", "analyst", "gates_protocol", "oracle_indep_model"):
        body = (here / f"{name}.py").read_text(encoding="utf-8")
        assert "from .xg_source import" in body, f"{name}.py does not use xg_source"


def test_estimate_lambdas_binds_the_overunder_block_before_reading_it():
    """The latent `NameError`.

    `ou` was bound inside `if sources:` but read again further down for the
    half-time share. It survived only because the empty-sources case returns
    early; nothing enforced that, so the fix is structural -- the binding now
    sits before the branch that used to own it.
    """
    from pathlib import Path as _P

    src = (_P(__file__).resolve().parent / "oracle_indep_model.py").read_text(encoding="utf-8")
    body = src.split("def estimate_lambdas", 1)[1].split("\ndef ", 1)[0]
    bind = body.index('    ou = stats.get("overunder")')
    branch = body.index("\n    if sources:")
    assert bind < branch, (
        "`ou` is still bound inside the `if sources:` branch it is read outside of"
    )


def test_a_fixture_with_no_sources_and_no_overunder_still_prices():
    """The control for the `ou` fix: the empty path must not raise.

    `mu` is asserted as `lh + la`, NOT as the `LEAGUE_MU` constant. The empty
    branch used to report the constant 2.65 while its own `lh`/`la` were
    `half_mu*HFA + half_mu` = 2.7825 — i.e. `mu` disagreed with the two numbers
    it is supposed to summarize, and `mu` is read downstream as "the total"
    (`oracle_indep_run.py:567` rounds it into the report, `pivot.py:135` pairs it
    with `p_under25`). Phase 2 routed both branches through the same market
    helper, which made `mu == lh + la` true everywhere. That is the fix; the
    constant was the inconsistency.
    """
    lams = estimate_lambdas({"home": "H", "away": "A", "stats": {}})
    assert lams["sources"] == {}
    assert lams["mu"] == pytest.approx(lams["lh"] + lams["la"])
    # and the prior is the league base rate, not an invented one
    assert lams["mu"] == pytest.approx(model.LEAGUE_MU * (1 + model.HFA) / 2)
    assert lams["lambdaBase"] == "stats"


def test_the_proxy_exclusion_is_not_gated_behind_an_env_flag():
    """The fix is unconditional.

    A `gismo-proxy` row is a double-counted signal, not a tunable preference --
    so there must be no environment flag that can switch the exclusion back on.
    """
    src = (Path(__file__).resolve().parent / "oracle_indep_model.py").read_text(encoding="utf-8")
    body = src.split("def estimate_lambdas", 1)[1].split("\ndef ", 1)[0]
    s4 = body.split("# S4 xG attack x defence", 1)[1].split("# S5", 1)[0]
    assert "getenv" not in s4 and "environ" not in s4, (
        "the S4 proxy exclusion must not be flag-gated"
    )
    assert "is_real_xg_side" in s4


def test_deepcopy_isolation_of_the_fixture_variant():
    """Guard on the test above itself: a mutated fixture must not leak into
    another test through the module-level cache."""
    ev = _la_roche()
    before = copy.deepcopy(ev)
    ev["xg"]["home"]["src"] = "understat"
    assert _la_roche() == before