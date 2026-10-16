"""[2026-10-15 probe] Regression tests for four engine bugs found by the 10-15 probe.

1. analysed records shipped ``families: {}`` (the fill in ``_settle`` was guarded by
   ``"families" not in rec``, never true after the ``families={}`` init);
2. ``fam_recent``'s ``wavg`` counted a missing recent score as 0 goals;
3. the analyst SDK fallback read only ``ANTHROPIC_API_KEY`` (the live .env holds ``CLAUDE_API_KEY``);
4. the self-audit TIER check hard-coded the tier rule instead of the selector's predicates.
"""
from __future__ import annotations

import gzip
import json
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

import pytest

from . import analyst as AN
from . import directive_audit as DA
from . import directive_select as D
from . import source_families as SF
from .directive import METHOD_PARAMS
from .test_directive_audit import FAIR, _event, _pick, _rows

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "docs" / "evidence" / "directive" / "2026-10-09"
NOW = datetime(2026, 10, 9, 14, 25, tzinfo=timezone.utc)


# ── 1. analysed records carry their families (and λ) ─────────────────────────
@pytest.fixture(scope="module")
def norm_run():
    with gzip.open(FIX / "sportybet_sidecar_2026-10-09.json.gz", "rt", encoding="utf-8") as fh:
        events = json.load(fh)["events"]
    return D.run_method(events, NOW, profile="normative")


def _analysed(res):
    return [r for r in res["records"]
            if not (r["no_bet"] and r["no_bet"]["reason"] in ("BETTING_CLOSED", "INSUFFICIENT_DATA",
                                                              "DATA_ENTITY_MISMATCH"))]


def test_analysed_records_carry_families_and_lambda(norm_run):
    recs = _analysed(norm_run)
    assert recs
    for r in recs:
        assert "_why_not" not in r                     # internal scratch never leaks to the slate
        fams = r["families"]
        # §23.10 (D1): Recent5 is the only required family; Season may be not applicable
        assert fams[SF.RECENT]["applicable"] is True and fams[SF.RECENT]["lh"] > 0 and fams[SF.RECENT]["la"] > 0
        assert fams[SF.SEASON]["applicable"] is (r.get("season_applicable") is not False)
        if fams[SF.SEASON]["applicable"]:
            assert fams[SF.SEASON]["lh"] > 0 and fams[SF.SEASON]["la"] > 0
        assert set(fams) <= set(SF.FAMILY_ORDER)
        for v in fams.values():
            assert (v["lh"] is None) == (not v["applicable"]) == (v["reason_if_not"] is not None)
        lam = r["lambda"]
        assert lam["home"] > 0 and lam["away"] > 0
        assert lam["total"] == pytest.approx(lam["home"] + lam["away"], abs=1e-12)


def test_insufficient_records_keep_their_family_view(norm_run):
    ins = [r for r in norm_run["records"] if r["no_bet"] and r["no_bet"]["reason"] == "INSUFFICIENT_DATA"]
    for r in ins:
        assert any(not v["applicable"] for v in r["families"].values())


# ── 2. wavg: a missing recent score is skipped, never 0 goals ────────────────
def _row(venue, gf, ga):
    return {"venue": venue, "gf": gf, "ga": ga}


def _recent_ev(home_rows, away_rows):
    return {"stats": {"recentMatchDetails": {"home": home_rows, "away": away_rows}}}


H_FULL = [_row("home", 2, 1), _row("away", 0, 0), _row("home", 3, 2), _row("away", 1, 1), _row("home", 1, 0)]
A_FULL = [_row("away", 1, 2), _row("home", 2, 2), _row("away", 0, 1), _row("home", 1, 0), _row("away", 2, 3)]


def _expected(H, A, mu):
    """Hand formula: venue-weighted mean over rows WITH the score, shrunk on len(rows)."""
    vw, k = float(METHOD_PARAMS["families"]["recent_venue_weight"]), METHOD_PARAMS["families"]["recent_shrink_k"]

    def avg(rows, side, key):
        pr = [(SF.num(r.get(key)), vw if r["venue"] == side else 1.0) for r in rows]
        pr = [(v, w) for v, w in pr if v is not None]
        return sum(v * w for v, w in pr) / sum(w for _, w in pr)
    ah, dh = SF.shrink(avg(H, "home", "gf"), len(H), mu, k), SF.shrink(avg(H, "home", "ga"), len(H), mu, k)
    aa, da = SF.shrink(avg(A, "away", "gf"), len(A), mu, k), SF.shrink(avg(A, "away", "ga"), len(A), mu, k)
    return SF.lam_mult(ah, dh, aa, da, mu, METHOD_PARAMS["families"]["recent_hfa"])


def test_wavg_unchanged_when_scores_present():
    got = SF.fam_recent(_recent_ev(H_FULL, A_FULL), 1.35)
    assert (got["lh"], got["la"]) == _expected(H_FULL, A_FULL, 1.35)


def test_wavg_skips_missing_score_instead_of_zero():
    H = [dict(r) for r in H_FULL]
    H[2]["gf"] = None                                  # the 3-2 home win lost its score
    got = SF.fam_recent(_recent_ev(H, A_FULL), 1.35)
    assert (got["lh"], got["la"]) == pytest.approx(_expected(H, A_FULL, 1.35), abs=1e-12)
    # the old ``or 0`` would have scored that row 0 goals -> a lower home lambda
    zero = [dict(r) for r in H]
    zero[2]["gf"] = 0
    assert got["lh"] > SF.fam_recent(_recent_ev(zero, A_FULL), 1.35)["lh"]


def test_wavg_all_scores_missing_drops_the_family():
    H = [_row(r["venue"], None, r["ga"]) for r in H_FULL]
    assert SF.fam_recent(_recent_ev(H, A_FULL), 1.35) is None


def test_wavg_mirrors_the_verifier():
    from tools.oracle_verify import method as VM
    H = [dict(r) for r in H_FULL]
    H[1]["ga"] = None
    A = [dict(r) for r in A_FULL]
    A[4]["gf"] = "n/a"
    ev = _recent_ev(H, A)
    got = SF.fam_recent(ev, 1.35)
    vf, _ = VM.build_families(ev, 1.35, METHOD_PARAMS, NOW.timestamp())
    assert got["lh"] == pytest.approx(vf["Recent5"]["lh"], abs=1e-12)
    assert got["la"] == pytest.approx(vf["Recent5"]["la"], abs=1e-12)
    assert got["n"] == vf["Recent5"]["n"]


# ── 3. analyst SDK fallback accepts CLAUDE_API_KEY ───────────────────────────
def test_sdk_key_prefers_anthropic_then_claude(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("CLAUDE_API_KEY", raising=False)
    assert AN.sdk_api_key() is None
    assert AN.call_anthropic_sdk("x", 1.0) is None
    monkeypatch.setenv("CLAUDE_API_KEY", "ck")
    assert AN.sdk_api_key() == "ck"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ak")
    assert AN.sdk_api_key() == "ak"


def test_sdk_fallback_runs_with_claude_api_key_only(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("CLAUDE_API_KEY", "ck-secret")
    seen = {}

    class _Msgs:
        def create(self, **kw):
            return types.SimpleNamespace(stop_reason="end_turn",
                                         content=[types.SimpleNamespace(type="text", text="ok")])

    class _Client:
        def __init__(self, **kw):
            seen.update(kw)
            self.messages = _Msgs()

    monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(Anthropic=_Client))
    assert AN.call_anthropic_sdk("prompt", 5.0) == "ok"
    assert seen["api_key"] == "ck-secret"


# ── 4. audit TIER follows the selector's tier predicates ─────────────────────
def _two_green_pick():
    pk = _pick()
    pk["green"] = pk["green"][:2]
    pk["per_family"]["H2H"]["p_debiased"] = FAIR            # neutral vote, consistent with the list
    return pk


def test_audit_tier_today_unchanged():
    assert DA.check_pick(_pick(), _event(), _rows(_event())) == []
    assert "TIER" in DA.check_pick(_two_green_pick(), _event(), _rows(_event()))


def test_audit_tier_tracks_a_selector_tier_change(monkeypatch):
    # a relaxed selector STRONG rule (>= 2 green, 0 opposing) must not trip AUDIT_FAIL(TIER)
    monkeypatch.setattr(D, "_flags_strong", lambda c: D.counts(c)[0] >= 2 and D.counts(c)[2] == 0)
    assert "TIER" not in DA.check_pick(_two_green_pick(), _event(), _rows(_event()))
    # and a tightened one makes the audit reject what the selector would no longer call STRONG
    monkeypatch.setattr(D, "_flags_strong", lambda c: False)
    assert "TIER" in DA.check_pick(_pick(), _event(), _rows(_event()))
