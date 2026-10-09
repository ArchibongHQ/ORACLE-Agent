"""[2026-10-04] The owner rules O2 and O3 are owner MANDATORY overrides. O3 was
dead on the candidate path and O2 was over-firing, because the flags it reads were
never populated.

`candidates.py::flags_for` built its flag dict as::

    {"heavy_superior": ..., "draw_admitted": ..., "lean_1x2_available": ...,
     "high_stakes": high["high_stakes"], "high_stakes_reason": high["reason"],
     "fair_away": None}                      # <-- hardcoded

`gate_owner_overrides` then reads:

  O2  if high_stakes and mt in (over25, over225, over275, btts_yes)
         and method_tag != "GOALS-RICH":  veto
  O3  if is_high_variance_league(league_tier) and mt == "ah_away_minus05"
         and fair_away >= 0.5:            veto

Two consequences, both silent:

  O3 COULD NOT FIRE. `league_tier` was never set, so `is_high_variance_league(None)`
  is False for every candidate, and `fair_away` was literally None so the second
  conjunct could not be satisfied either. The rule was unreachable code on the
  path that decides the board.

  O2 OVER-FIRED. `method_tag` was never set, so `method_tag != "GOALS-RICH"` was
  always true. In a derby, EVERY Over 2.5 and BTTS-Yes leg was vetoed even when
  the manual-method layer had classified the fixture GOALS-RICH — which is the one
  exemption the owner wrote into the rule. The veto is real money being withheld
  on a condition that was never evaluated.

These tests drive the real `gate_owner_overrides`, not a copy, and assert the
owner rules are reachable in both directions: O3 must fire when its conditions
hold, and O2 must NOT fire on the GOALS-RICH exemption.
"""
from __future__ import annotations

import pytest

from . import gates_policy as G
from .gates_policy import gate_owner_overrides, league_tier, policy_gate_reasons


@pytest.fixture(autouse=True)
def _legacy_mode(monkeypatch):
    """[2026-10-08 WS5 §7 item 5] Retired legacy policy (O1-O3, G1-G7, S5, VL
    bans) — pinned to ORACLE_SELECTION_MODE=legacy so the assertions stay
    byte-for-byte valid; `candidates._MODE` is import-time cached, hence the
    second patch. Directive counterparts: test_directive_select.py."""
    monkeypatch.setenv("ORACLE_SELECTION_MODE", "legacy")
    from . import candidates as _cand
    monkeypatch.setattr(_cand, "_MODE", ("legacy",))


# ── league_tier: the port TS already had ────────────────────────────────────

@pytest.mark.parametrize("league,tier", [
    ("English Premier League", 1),
    ("La Liga", 1),
    ("Bundesliga", 1),
    ("UEFA Champions League", 1),
    ("EFL Championship", 2),
    ("Primeira Liga", 2),
    ("Saudi Pro League", 2),
    ("Belgian Pro League", 3),
    ("Scottish Premiership", 3),
    ("Liga MX", 3),
    ("FA Cup", 3),
    ("U19 League", 4),
    ("Women Super League", 4),
    ("Some Unknown Competition", 4),
    ("Serie A", 1),
    ("Italian Serie A", 1),
    ("Serie A Women", 1),      # TS `/serie a\b/` matches here too; follow TS
    ("Serie AB", 4),           # no word boundary after "a": TS does not match
    ("Serie Argentina", 4),
    ("Brazilian Serie A", 1),  # TS tier-1 `serie a\b` wins before the tier-3 brazil pattern
    ("Brasileirao", 3),
    (None, 4),
    ("", 4),
])
def test_league_tier_matches_the_ts_table(league, tier):
    assert league_tier(league) == tier


def test_high_variance_tiers_are_reachable():
    """O3 keys off `tier >= 3`, so the port must be able to produce 3 and 4."""
    assert G.is_high_variance_league(league_tier("Scottish Premiership")) is True
    assert G.is_high_variance_league(league_tier("U19 League")) is True
    assert G.is_high_variance_league(league_tier("La Liga")) is False


# ── O3: the travelling-favourite veto, which could never fire ────────────────

def _o3_candidate(**flag_overrides):
    """A travelling favourite on ah_away_minus05 — the only market O3 governs."""
    flags = {
        "league_tier": 4,          # high variance
        "fair_away": 0.55,         # model thinks away is more likely than not
        "high_stakes": False,
    }
    flags.update(flag_overrides)
    return {"market_type": "ah_away_minus05", "flags": flags}


def test_o3_fires_when_its_conditions_hold():
    """The regression: this exact candidate returns ok today because
    `league_tier` and `fair_away` never reach the gate."""
    r = gate_owner_overrides(_o3_candidate())
    assert r["ok"] is False
    assert "O3" in (r["reason"] or "")


def test_o3_does_not_fire_in_a_low_variance_league():
    r = gate_owner_overrides(_o3_candidate(league_tier=1))
    assert r["ok"] is True


def test_o3_does_not_fire_when_the_away_side_is_not_a_favourite():
    r = gate_owner_overrides(_o3_candidate(fair_away=0.40))
    assert r["ok"] is True


def test_o3_only_governs_its_own_market():
    """O3 is a rule about a straight -0.5 travelling favourite. It must not
    reach any other market type."""
    for mt in ("ah_home_minus05", "over25", "btts_yes", "ah_away_minus1", "dc_12"):
        r = gate_owner_overrides(_o3_candidate(market_type=mt) if False else
                                 {"market_type": mt, "flags": _o3_candidate()["flags"]})
        assert r["ok"] is True, f"O3 leaked onto {mt}"


# ── O2: the high-stakes deflator, and the exemption that never applied ───────

def _o2_candidate(method_tag, mt="over25"):
    return {
        "market_type": mt,
        "flags": {"high_stakes": True, "high_stakes_reason": "derby", "method_tag": method_tag},
    }


def test_o2_fires_on_a_normal_derby_method():
    r = gate_owner_overrides(_o2_candidate("BALANCED"))
    assert r["ok"] is False
    assert "O2" in (r["reason"] or "")


def test_o2_does_not_fire_on_the_goals_rich_exemption():
    """The regression: `method_tag` was never populated, so this exemption was
    dead and every derby Over 2.5 was vetoed regardless of the method layer."""
    r = gate_owner_overrides(_o2_candidate("GOALS-RICH"))
    assert r["ok"] is True


def test_o2_does_not_fire_outside_a_high_stakes_fixture():
    c = _o2_candidate("BALANCED", mt="over25")
    c["flags"]["high_stakes"] = False
    assert gate_owner_overrides(c)["ok"] is True


def test_o2_ignores_a_missing_method_tag_only_by_being_conservative():
    """A candidate that never went through the method layer has no tag. The rule
    as written vetoes it (not GOALS-RICH), which is the fail-closed reading and is
    left alone — this test records that on purpose, so a future change to the
    default is a visible decision rather than a silent drift."""
    r = gate_owner_overrides(_o2_candidate(None))
    assert r["ok"] is False


# ── the two rules together, through the real gate chain ──────────────────────

def test_o3_is_reachable_through_policy_gate_reasons():
    """`policy_gate_reasons` is what `candidates.py` actually calls. O3 has to be
    visible there, not only in the unit it is defined in."""
    c = _o3_candidate()
    c["p_model"] = 0.55
    c["odds"] = 1.9
    c["kickoff_utc"] = None
    reasons = policy_gate_reasons(c, __import__("datetime").datetime(2026, 10, 4, 9, 0))
    assert any("O3" in x for x in reasons), reasons


# ── the wiring: do the flags actually REACH the gate? ───────────────────────
#
# The tests above supply the flags by hand, so they pass whether or not the
# candidate path populates them. These go through `build_fixture` — the function
# that owns `flags_for` — and inspect what it produced. Without them the gate
# could be perfect and the rule still dead, which is exactly the state this PR
# found the code in.

def _ah_market(home_odds="1.90", away_odds="1.90"):
    """SportyBet market id 16: outcomes 1714 = Home, 1715 = Away, line in the
    specifier. Both sides must be quoted or `market_fair` has no partner.

    `hcp=0.5` is the home handicap, so the home side RECEIVES +0.5 and the away
    side RECEIVES -0.5 — which is the `ah_away_minus05` leg O3 governs. The
    market map checks the specifier against each outcome desc and refuses a
    mismatch (`spec_desc_mismatch`), so the two have to agree."""
    return {"id": "16", "name": "Handicap", "specifier": "hcp=0.5",
            "outcomes": [
                {"id": "1714", "desc": "Home (+0.5)", "odds": home_odds},
                {"id": "1715", "desc": "Away (-0.5)", "odds": away_odds},
            ]}


def _x12_market(h="4.20", d="3.60", a="1.80"):
    """Full-time 1X2 (market id 1). Away 1.80 de-vigs to ~0.52, i.e. above O3's
    0.50 bar, while the MODEL p_a in `_analysis` is 0.55 — so the two sources
    are distinguishable."""
    return {"id": "1", "name": "1X2", "specifier": None,
            "outcomes": [{"id": "1", "desc": "Home", "odds": h},
                         {"id": "2", "desc": "Draw", "odds": d},
                         {"id": "3", "desc": "Away", "odds": a}]}


def _derby_event(**stats_extra):
    """A high-variance-league derby with an away favourite on -0.5 quoted —
    precisely the fixture O3 exists to catch."""
    return {
        "eventId": "sr:match:1",
        "home": "Rivals United",
        "away": "Rivals Town",
        "league": "U19 Northern League",
        "kickoff_utc": "2026-10-05T14:00:00Z",
        "odds": {"allMarkets": [_ah_market(), _x12_market()]},
        "stats": stats_extra,
    }


def _analysis(away_odds="1.90"):
    """Away strongly favoured, so `fair_away` clears O3's 0.50 bar."""
    return {
        "candidates": [{
            "marketId": "16",
            "specifier": "hcp=0.5",
            "marketName": "Handicap",
            "selection": "Away (-0.5)",
            "bookOdds": away_odds,
        }],
        "model": {
            "res": [0.20, 0.25, 0.55],
            "ft": {(0, 0): 0.02, (1, 0): 0.10, (0, 1): 0.10, (1, 1): 0.10,
                   (2, 1): 0.15, (1, 2): 0.15, (2, 0): 0.12, (0, 2): 0.12,
                   (3, 1): 0.08, (2, 2): 0.06},
            "o25": 0.50,
            "hasRealXg": False,
            "mu": 2.6,
            "lh": 1.3,
            "la": 1.3,
        },
    }


def test_build_fixture_populates_the_flags_the_owner_rules_read():
    """The regression, stated as a wiring check: `flags_for` used to emit
    `fair_away: None` and no `league_tier` and no `method_tag` at all, which is
    what made O3 unreachable and O2's exemption dead."""
    from .candidates import build_fixture

    now = __import__("datetime").datetime(2026, 10, 4, 9, 0)
    out = build_fixture(_derby_event(), _analysis(), now=now)
    rows = out.get("candidates") or []

    assert rows, "expected a candidate from the quoted -0.5 market"
    for r in rows:
        f = r.get("flags") or {}
        assert "league_tier" in f, f"flags missing league_tier: {sorted(f)}"
        assert "fair_away" in f, f"flags missing fair_away: {sorted(f)}"
        assert "method_tag" in f, f"flags missing method_tag: {sorted(f)}"

    # league_tier is the real number for this competition, not None.
    assert all(r["flags"]["league_tier"] == 4 for r in rows), \
        [r["flags"]["league_tier"] for r in rows]

    # fair_away is the de-vigged MARKET fair (shared fair1x2[2], TS fair[2]),
    # NOT the model's p_a (0.55 in `_analysis`).
    from .core import devig_shin
    expected = devig_shin([4.20, 3.60, 1.80])[2]
    ah = [r for r in rows if r.get("market_type") == "ah_away_minus05"]
    assert ah, f"no ah_away_minus05 candidate: {[r.get('market_type') for r in rows]}"
    assert ah[0]["flags"]["fair_away"] == pytest.approx(expected)
    assert ah[0]["flags"]["fair_away"] != pytest.approx(0.55, abs=1e-3)


def test_fair_away_is_none_without_a_quoted_1x2():
    """No 1X2 -> no market fair -> O3's conjunct stays silent (TS: fair null)."""
    from .candidates import build_fixture

    ev = _derby_event()
    ev["odds"] = {"allMarkets": [_ah_market()]}
    now = __import__("datetime").datetime(2026, 10, 4, 9, 0)
    rows = build_fixture(ev, _analysis(), now=now).get("candidates") or []
    assert rows and all(r["flags"]["fair_away"] is None for r in rows)


def test_o3_keys_off_market_fair_not_model_p_a():
    """Model says away 0.55 but the market (away 2.40) says ~0.41: O3 must NOT fire."""
    from .candidates import build_fixture

    ev = _derby_event()
    ev["odds"] = {"allMarkets": [_ah_market(), _x12_market(h="2.80", d="3.30", a="2.40")]}
    now = __import__("datetime").datetime(2026, 10, 4, 9, 0)
    rows = build_fixture(ev, _analysis(), now=now).get("candidates") or []
    ah = [r for r in rows if r.get("market_type") == "ah_away_minus05"]
    assert ah and ah[0]["flags"]["fair_away"] < 0.5
    assert "O3" not in " ".join(ah[0].get("gate_reasons") or [])


def test_o3_now_actually_vetoes_a_travelling_favourite_through_build_fixture():
    """End to end: the owner rule that could not fire, firing."""
    from .candidates import build_fixture

    now = __import__("datetime").datetime(2026, 10, 4, 9, 0)
    out = build_fixture(_derby_event(), _analysis(), now=now)
    rows = out.get("candidates") or []
    ah = [r for r in rows if r.get("market_type") == "ah_away_minus05"]
    assert ah, "expected the -0.5 away leg to be quoted"
    reasons = " ".join(ah[0].get("gate_reasons") or [])
    assert "O3" in reasons, f"O3 still unreachable end-to-end; reasons={reasons!r}"


def test_o3_stays_silent_in_a_top_league():
    """Same fixture, Premier League instead of a youth league: the rule must not
    fire, or the tier port is simply inverting the owner's intent."""
    from .candidates import build_fixture

    now = __import__("datetime").datetime(2026, 10, 4, 9, 0)
    ev = _derby_event()
    ev["league"] = "English Premier League"
    out = build_fixture(ev, _analysis(), now=now)
    rows = out.get("candidates") or []
    ah = [r for r in rows if r.get("market_type") == "ah_away_minus05"]
    assert ah
    reasons = " ".join(ah[0].get("gate_reasons") or [])
    assert "O3" not in reasons, f"O3 fired in a Tier-1 league: {reasons!r}"