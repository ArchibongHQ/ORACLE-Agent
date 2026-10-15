"""[2026-10-07 WS3 §3b/§3c/§3d] The claim table, the settlement gate, the census.

STRUCTURE OF THIS FILE
  1. One test per market_type pattern in the plan's §3b table -> its claim.
  2. One test per REFUSED pattern -> ``None`` plus the stated reason (R4: SKIP, do
     not guess).
  3. The legacy-mode pin (plan §6 criterion 7): the rollback table is the
     pre-WS3 table, byte for byte.
  4. §3c: the card settlement verdict, and the ladder-de-vig caveat.
  5. §3d: the census counts refusals and reports a stable top-N.
  6. The audit-A4 regression guard: every family the audit named is now
     REACHABLE, and the ones with no scorer are refused loudly rather than
     scored wrongly.
"""
from __future__ import annotations

import pytest

from . import claims as C
from .candidates import claim_for
from .contract import load_market_types

TYPES = load_market_types()


def _claim(mt, side=None, line=None):
    return C.claim_for_directive(mt, side, line)[0]


def _reason(mt, side=None, line=None):
    return C.claim_for_directive(mt, side, line)[1]


# --------------------------------------------------------------------------- #
# 1. one test per market_type pattern (§3b table, row by row)
# --------------------------------------------------------------------------- #

class TestGoalsPatterns:
    """`over*/under*` FT -> ``goals(side, line)``."""

    @pytest.mark.parametrize("mt,side,line", [
        ("over05", "over", 0.5),
        ("over10", "over", 1.0),
        ("over15", "over", 1.5),
        ("over175", "over", 1.75),
        ("over225", "over", 2.25),
        ("over25", "over", 2.5),
        ("over275", "over", 2.75),
        ("over325", "over", 3.25),
        ("over35", "over", 3.5),
        ("over45", "over", 4.5),
        ("under05", "under", 0.5),
        ("under175", "under", 1.75),
        ("under25", "under", 2.5),
        ("under35", "under", 3.5),
        ("under45", "under", 4.5),
    ])
    def test_goals_claim(self, mt, side, line):
        assert _claim(mt, side, line) == {"kind": "goals", "side": side, "line": line}

    def test_line_is_read_from_the_type_not_the_argument(self):
        """The type is the name of the bet; a caller's `line` is a cross-check,
        not the source. `over175` is 1.75 whatever the caller passed."""
        assert _claim("over175", "over", None)["line"] == 1.75
        assert _claim("over175", "over", 99.0)["line"] == 1.75

    def test_every_contract_goals_type_has_a_claim(self):
        goals = [t for t in TYPES if t.startswith(("over", "under"))]
        assert goals, "the contract has no goals types -- the filter is wrong"
        for t in goals:
            assert _claim(t) is not None, t


class TestTeamGoalPatterns:
    """`team_(home|away)_(over|under)NN` -> ``team_goals(team, side, line)``."""

    @pytest.mark.parametrize("mt,team,side,line", [
        ("team_home_over05", "home", "over", 0.5),
        ("team_home_over15", "home", "over", 1.5),
        ("team_home_under05", "home", "under", 0.5),
        ("team_home_under15", "home", "under", 1.5),
        ("team_away_over05", "away", "over", 0.5),
        ("team_away_over15", "away", "over", 1.5),
        ("team_away_under05", "away", "under", 0.5),
        ("team_away_under15", "away", "under", 1.5),
    ])
    def test_team_goals_claim(self, mt, team, side, line):
        assert _claim(mt) == {"kind": "team_goals", "team": team, "side": side,
                              "line": line, "cover": "win"}

    def test_a_team_total_is_not_a_match_total(self):
        """The whole point of the family. `team_home_over15` and `over15` are
        different claims about the world, so they must not be the same dict."""
        assert _claim("team_home_over15") != _claim("over15")

    def test_every_contract_team_total_has_a_claim(self):
        team = [t for t in TYPES if t.startswith("team_")]
        assert len(team) == 12
        for t in team:
            assert _claim(t)["kind"] == "team_goals", t


class TestHalfGoalPatterns:
    """`fh_(over|under)NN`, `sh_(over|under)NN` -> ``half_goals(half, side, line)``."""

    @pytest.mark.parametrize("mt,half,side,line", [
        ("fh_over05", "fh", "over", 0.5),
        ("fh_under05", "fh", "under", 0.5),
        ("fh_over15", "fh", "over", 1.5),
        ("fh_under25", "fh", "under", 2.5),
        ("sh_over05", "sh", "over", 0.5),
        ("sh_under15", "sh", "under", 1.5),
        ("sh_over25", "sh", "over", 2.5),
        ("sh_under25", "sh", "under", 2.5),
    ])
    def test_half_goals_claim(self, mt, half, side, line):
        assert _claim(mt) == {"kind": "half_goals", "half": half, "side": side,
                              "line": line, "cover": "win"}

    def test_first_and_second_half_are_different_claims(self):
        assert _claim("fh_over15") != _claim("sh_over15")

    def test_every_contract_half_total_has_a_claim(self):
        halves = [t for t in TYPES if t.startswith(("fh_", "sh_over", "sh_under"))]
        halves = [t for t in halves if not t.startswith("sh_dc_")]
        assert len(halves) == 12
        for t in halves:
            assert _claim(t)["kind"] == "half_goals", t


class TestCornersPatterns:
    """`corners_(over|under)_N_5` -> ``corners(side, line)``."""

    @pytest.mark.parametrize("mt,side,line", [
        ("corners_over_7_5", "over", 7.5),
        ("corners_over_8_5", "over", 8.5),
        ("corners_over_9_5", "over", 9.5),
        ("corners_over_10_5", "over", 10.5),
        ("corners_over_11_5", "over", 11.5),
        ("corners_under_7_5", "under", 7.5),
        ("corners_under_11_5", "under", 11.5),
    ])
    def test_corners_claim(self, mt, side, line):
        assert _claim(mt) == {"kind": "corners", "side": side, "line": line, "cover": "win"}

    def test_the_line_is_dot_separated_not_compressed(self):
        """`corners_over_10_5` is 10.5, not 1.05 and not 105. The corners encoding
        is a different one from `over25` and gets its own parse for that reason."""
        assert _claim("corners_over_10_5")["line"] == 10.5
        assert _claim("corners_over_7_5")["line"] == 7.5

    def test_every_contract_corners_type_has_a_claim(self):
        # 2026-10-15.1: the contract lists 25 corner market types (match total Over 5.5-12.5, home/away
        # team Over 1.5-6.5, and the legacy match-total Unders). The WS3 claim vocabulary covers the
        # match-total ones; team-line corners are refused (legacy ``claim_for`` path only - the seven-slip
        # method scores corners through ``corners_slip``, not through claims).
        corners = [t for t in TYPES if t.startswith("corners_")]
        assert len(corners) == 25
        total = [t for t in corners if not t.startswith(("corners_home_", "corners_away_"))]
        team = [t for t in corners if t.startswith(("corners_home_", "corners_away_"))]
        assert len(total) == 13 and len(team) == 12
        for t in total:
            assert _claim(t)["kind"] == "corners", t
        for t in team:
            assert _claim(t) is None and _reason(t) == "unknown_market_type", t


class TestCardsPatterns:
    """`cards_(over|under)_N_5` -> ``cards(side, line)`` (added by §3c)."""

    @pytest.mark.parametrize("mt,side,line", [
        ("cards_over_2_5", "over", 2.5),
        ("cards_over_3_5", "over", 3.5),
        ("cards_over_4_5", "over", 4.5),
        ("cards_over_5_5", "over", 5.5),
        ("cards_over_6_5", "over", 6.5),
        ("cards_under_2_5", "under", 2.5),
        ("cards_under_6_5", "under", 6.5),
    ])
    def test_cards_claim(self, mt, side, line):
        assert _claim(mt) == {"kind": "cards", "side": side, "line": line, "cover": "win"}

    def test_every_contract_cards_type_has_a_claim(self):
        cards = [t for t in TYPES if t.startswith("cards_")]
        assert len(cards) == 10
        for t in cards:
            assert _claim(t)["kind"] == "cards", t

    def test_cards_are_a_different_family_from_corners(self):
        assert _claim("cards_over_9_5" if "cards_over_9_5" in TYPES else "cards_over_6_5")["kind"] == "cards"
        assert _claim("corners_over_9_5")["kind"] == "corners"


class TestBttsPatterns:
    @pytest.mark.parametrize("mt,side", [("btts_yes", "yes"), ("btts_no", "no")])
    def test_btts_claim(self, mt, side):
        assert _claim(mt) == {"kind": "btts", "side": side}


class TestResultPatterns:
    """`match_result` home/away, `dnb_*`, `ah_*`, `dc_1x/x2`, `match_result_draw`."""

    def test_match_result_home_and_away(self):
        """[WS3 §3a] Audit A6: these were `None`, so a team-win pattern could
        never be counted, so it could never ship."""
        assert _claim("match_result", "home") == {"kind": "result", "side": "home", "cover": "win"}
        assert _claim("match_result", "away") == {"kind": "result", "side": "away", "cover": "win"}

    def test_match_result_without_a_side_has_no_claim(self):
        """The contract type is direction-bearing; no side is no bet. Said out
        loud rather than defaulting to home, which would invent a direction."""
        assert _claim("match_result", None) is None
        assert _claim("match_result", "draw") is None

    def test_match_result_draw(self):
        assert _claim("match_result_draw") == {"kind": "result", "side": "draw", "cover": "win"}

    @pytest.mark.parametrize("mt,side", [("dnb_home", "home"), ("dnb_away", "away")])
    def test_dnb(self, mt, side):
        assert _claim(mt) == {"kind": "result", "side": side, "cover": "win"}

    def test_double_chance_is_not_lose(self):
        assert _claim("dc_1x") == {"kind": "result", "side": "home", "cover": "not_lose"}
        assert _claim("dc_x2") == {"kind": "result", "side": "away", "cover": "not_lose"}

    def test_dc_12_is_no_draw(self):
        """[WS3 §3b] `dc_12` was `None` -> C'=0 -> could never clear G5. It is
        now its own claim kind, scored by WS4 as the negation of
        `result(draw, win)`."""
        assert _claim("dc_12") == {"kind": "no_draw", "side": "no_draw", "cover": "win"}

    @pytest.mark.parametrize("mt,side,cover", [
        ("ah_home_minus05", "home", "win"),
        ("ah_home_minus1", "home", "win"),
        ("ah_home_minus15", "home", "win"),
        ("ah_home_minus2", "home", "win"),
        ("ah_away_minus1", "away", "win"),
        ("ah_home_plus05", "home", "not_lose"),
        ("ah_away_plus05", "away", "not_lose"),
        ("ah_away_plus1", "away", "not_lose"),
        ("ah_away_plus15", "away", "not_lose"),
        # +0.25 / -0.25 pin the PRE-EXISTING answer, not the arithmetically
        # tidy one. A quarter line is half-stake on 0 and half on 0.5, so it
        # survives a draw and "not_lose" would read better -- but the legacy
        # table has always answered "win" here (0.25 < 0.5), and WS3's mandate is
        # that the directive table only ADDS families. Changing this is a
        # behaviour change to the claim vocabulary and belongs to whoever owns
        # the AH cover rule, not to a market-translation workstream. Pinned here
        # so the quirk is visible rather than rediscovered later.
        ("ah_home_plus025", "home", "win"),
        ("ah_away_plus025", "away", "win"),
        ("ah_away_minus025", "away", "win"),
    ])
    def test_asian_handicap_cover_follows_the_line(self, mt, side, cover):
        """A whole line must be won; a +0.5-or-wider line survives a draw, so the
        contradicting signal is damped rather than mirrored."""
        got = _claim(mt)
        assert got == {"kind": "result", "side": side, "cover": cover}

    def test_every_contract_ah_type_has_a_claim(self):
        ah = [t for t in TYPES if t.startswith("ah_")]
        # 36 pre-2026-10-07 + the four AH ±2.5 types ("250" digit code).
        assert len(ah) == 40
        for t in ah:
            assert _claim(t)["kind"] == "result", t


class TestEitherHalfPatterns:
    @pytest.mark.parametrize("mt,team", [("home_either_half", "home"),
                                         ("away_either_half", "away")])
    def test_either_half_claim(self, mt, team):
        assert _claim(mt) == {"kind": "either_half", "team": team, "side": team, "cover": "win"}


class TestUnionPatterns:
    @pytest.mark.parametrize("mt,team,side", [("home_or_over25", "home", "over"),
                                              ("away_or_over25", "away", "over")])
    def test_union_over25(self, mt, team, side):
        assert _claim(mt) == {"kind": "union", "team": team, "side": side,
                              "line": 2.5, "cover": "win"}

    @pytest.mark.parametrize("mt,team", [("home_or_under25", "home"),
                                         ("away_or_under25", "away")])
    def test_union_under25_is_a_real_claim_not_a_refusal(self, mt, team):
        """The `_or_under` siblings are computable; they are barred from SHIPPING
        by the Under rule. Calling them uncomputable would be a different and
        wrong statement, and would hide them from the Under-ban census."""
        assert _claim(mt) == {"kind": "union", "team": team, "side": "under",
                              "line": 2.5, "cover": "win"}
        assert TYPES[mt]["underLeg"] is True


class TestHtftPatterns:
    @pytest.mark.parametrize("mt,ht,ft", [
        ("htft_home_home", "home", "home"),
        ("htft_draw_home", "draw", "home"),
        ("htft_draw_draw", "draw", "draw"),
        ("htft_away_away", "away", "away"),
        ("htft_draw_away", "draw", "away"),
    ])
    def test_htft_claim(self, mt, ht, ft):
        got = _claim(mt)
        assert got == {"kind": "htft", "ht_side": ht, "ft_side": ft,
                       "side": ft, "cover": "win"}

    def test_every_contract_htft_type_has_a_claim(self):
        htft = [t for t in TYPES if t.startswith("htft_")]
        assert len(htft) == 5
        for t in htft:
            assert _claim(t)["kind"] == "htft", t


# --------------------------------------------------------------------------- #
# 2. the refusals (R4: SKIP, do not guess)
# --------------------------------------------------------------------------- #

class TestRefusals:
    @pytest.mark.parametrize("mt,reason", [
        ("sh_dc_1x", "sh_double_chance"),
        ("sh_dc_12", "sh_double_chance"),
        ("sh_dc_x2", "sh_double_chance"),
        ("bh_under15_yes", "both_halves"),
        ("bh_under15_no", "both_halves"),
        ("gb_home_0_1", "goal_bounds"),
        ("gb_home_1_3", "goal_bounds"),
        ("gb_home_2_4", "goal_bounds"),
        ("gb_home_3_5", "goal_bounds"),
        ("gb_away_0_1", "goal_bounds"),
        ("gb_away_1_3", "goal_bounds"),
        ("gb_away_2_4", "goal_bounds"),
        ("gb_away_3_5", "goal_bounds"),
        ("shots_over_4_5", "shots_on_target"),
        ("shots_under_13_5", "shots_on_target"),
        ("dc1x_and_over25", "dc_and_total"),
        ("dc12_and_over25", "dc_and_total"),
        ("dcx2_and_over25", "dc_and_total"),
        ("home_to_qualify", "to_qualify"),
        ("away_to_qualify", "to_qualify"),
    ])
    def test_refused_patterns_return_none_with_a_stated_reason(self, mt, reason):
        claim, got = C.claim_for_directive(mt, None, None)
        assert claim is None
        assert got == reason
        assert C.uncomputable_reason(mt) == reason

    @pytest.mark.parametrize("mt", ["not_a_market", "", "  ", "over_2_5",
                                    "corners_over", "cards_over_9", "ah_home_minus",
                                    "over2.5", "over 25", "over 2.5", "under"])
    def test_garbage_is_unknown_not_guessed(self, mt):
        claim, reason = C.claim_for_directive(mt, None, None)
        assert claim is None
        assert reason == "unknown_market_type"

    def test_a_differently_cased_type_still_resolves(self):
        """Case is folded before the patterns run. The contract vocabulary is
        all lower-case so this never fires in production, but
        ``claim_for_directive`` and ``uncomputable_reason`` must fold identically
        or one would say "unknown_market_type" about a type the other resolved."""
        assert _claim("OVER25") == _claim("over25")
        assert C.uncomputable_reason("SH_DC_12") == C.uncomputable_reason("sh_dc_12")

    def test_every_refusal_reason_is_in_the_declared_vocabulary(self):
        """An undeclared reason would be counted under itself by the census and
        then read as a bucket nobody designed."""
        for t in TYPES:
            r = C.uncomputable_reason(t)
            assert r is None or r in C.UNCOMPUTABLE_REASONS, (t, r)

    def test_the_table_refuses_nothing_it_does_not_list(self):
        """Every refusal reason the table can emit is declared, so the census
        vocabulary is closed."""
        emitted = {_reason(t) for t in TYPES} - {None}
        assert emitted <= set(C.UNCOMPUTABLE_REASONS), emitted


# --------------------------------------------------------------------------- #
# 3. the legacy-mode pin (plan §6 criterion 7)
# --------------------------------------------------------------------------- #

class TestLegacyModeIsUnchanged:
    """``ORACLE_SELECTION_MODE=legacy`` must return the PRE-WS3 table.

    This is the rollback flag (S4). If it drifts, "revert without a rebuild"
    stops being true and the flag becomes decoration, so the pre-WS3 table is
    restated here verbatim rather than merely referenced.
    """

    @pytest.mark.parametrize("mt,expected", [
        ("over25", {"kind": "goals", "side": "over", "line": 2.5}),
        ("under25", {"kind": "goals", "side": "under", "line": 2.5}),
        ("over175", {"kind": "goals", "side": "over", "line": 1.75}),
        ("btts_yes", {"kind": "btts", "side": "yes"}),
        ("btts_no", {"kind": "btts", "side": "no"}),
        ("dc_1x", {"kind": "result", "side": "home", "cover": "not_lose"}),
        ("dc_x2", {"kind": "result", "side": "away", "cover": "not_lose"}),
        ("dnb_home", {"kind": "result", "side": "home", "cover": "win"}),
        ("dnb_away", {"kind": "result", "side": "away", "cover": "win"}),
        ("match_result_draw", {"kind": "result", "side": "draw", "cover": "win"}),
        ("ah_home_minus1", {"kind": "result", "side": "home", "cover": "win"}),
        ("ah_away_plus05", {"kind": "result", "side": "away", "cover": "not_lose"}),
    ])
    def test_legacy_keeps_the_three_families_it_had(self, mt, expected):
        assert C.claim_for(mt, None, None, mode="legacy") == expected
        assert C.claim_for_legacy(mt, None, None) == expected

    @pytest.mark.parametrize("mt", [
        "team_home_over05", "team_away_under15", "fh_over05", "sh_under15",
        "corners_over_9_5", "corners_under_7_5", "cards_over_4_5",
        "dc_12", "home_either_half", "away_either_half",
        "home_or_over25", "away_or_under25",
        "htft_home_home", "htft_draw_away",
        "sh_dc_12", "bh_under15_yes", "gb_home_1_3", "shots_over_4_5",
        "home_to_qualify", "dc12_and_over25",
    ])
    def test_legacy_still_returns_none_for_every_new_family(self, mt):
        """The families WS3 added must be INVISIBLE under legacy. A legacy board
        that suddenly contained a corners claim would mean the flag is not a
        rollback."""
        assert C.claim_for(mt, None, None, mode="legacy") is None

    def test_the_two_tables_differ_only_by_addition(self):
        """Every claim legacy returns, directive returns identically. The change
        is purely additive: no legacy claim was re-spelled or withdrawn."""
        for mt in TYPES:
            legacy = C.claim_for_legacy(mt, "home", None)
            if legacy is None:
                continue
            assert _claim(mt, "home") == legacy, mt

    def test_legacy_never_touches_the_census(self):
        """The census is a §3d artefact. Counting it in legacy would change the
        legacy run's own diagnostics for no benefit."""
        census = C.UncomputableCensus()
        C.claim_for("sh_dc_12", None, None, mode="legacy", census=census)
        assert census.total() == 0

    def test_directive_does_count(self):
        census = C.UncomputableCensus()
        C.claim_for("sh_dc_12", None, None, mode="directive", census=census)
        assert census.counts()["sh_double_chance"] == 1

    def test_the_public_wrapper_reads_the_env(self, monkeypatch):
        monkeypatch.setenv("ORACLE_SELECTION_MODE", "legacy")
        assert claim_for("corners_over_9_5", "over", 9.5) is None
        monkeypatch.setenv("ORACLE_SELECTION_MODE", "directive")
        assert claim_for("corners_over_9_5", "over", 9.5) is not None
        monkeypatch.delenv("ORACLE_SELECTION_MODE", raising=False)
        assert claim_for("corners_over_9_5", "over", 9.5) is not None   # directive is the default

    def test_an_unknown_mode_falls_back_to_directive(self, monkeypatch):
        """A typo in the env var must not silently revert the service to the
        pre-alignment board -- that is `directive.selection_mode`'s asymmetry, and
        this asserts WS3 inherits it."""
        monkeypatch.setenv("ORACLE_SELECTION_MODE", "directivee")
        assert claim_for("corners_over_9_5", "over", 9.5) is not None


# --------------------------------------------------------------------------- #
# 4. §3c -- card settlement
# --------------------------------------------------------------------------- #

class TestCardSettlementVerdict:
    """NO result source in this repo carries a card count. Cards are therefore
    ``UNSETTLEABLE_MARKET`` and can never ship. The evidence is in
    ``claims.UNSETTLEABLE_FAMILIES``; these tests pin the consequence."""

    def test_card_types_are_unsettleable(self):
        for t in TYPES:
            if t.startswith("cards_"):
                assert C.settle_gate_reason(t) == C.UNSETTLEABLE_MARKET, t
                assert C.is_settleable_market(t) is False

    @pytest.mark.parametrize("mt", ["corners_over_9_5", "corners_under_7_5",
                                    "over25", "btts_yes", "dnb_home", "dc_12",
                                    "home_either_half", "htft_home_home",
                                    "team_home_over15", "fh_over05", "shots_over_4_5"])
    def test_every_other_family_is_settleable(self, mt):
        assert C.settle_gate_reason(mt) is None
        assert C.is_settleable_market(mt) is True

    def test_the_gate_does_not_match_a_prefix_by_accident(self):
        """`cards_` must not be caught by a rule meant for something else, and a
        type merely CONTAINING the word must not be gated."""
        assert C.settle_gate_reason("team_home_cards_over05") is None
        assert C.settle_gate_reason("") is None
        assert C.settle_gate_reason(None) is None

    def test_under_card_types_exist_but_cannot_ship_either(self):
        """The Under legs exist only as the de-vig complement; both directions
        are unsettleable, which is the honest state today."""
        for t in TYPES:
            if t.startswith("cards_under"):
                assert TYPES[t]["underLeg"] is True
                assert C.settle_gate_reason(t) == C.UNSETTLEABLE_MARKET


class TestTallyScoringHonesty:
    """The legacy eight-block tally must not be handed a family it cannot score."""

    def test_the_three_legacy_kinds_are_scored(self):
        for c in (_claim("over25"), _claim("btts_yes"), _claim("dnb_home")):
            assert C.needs_signal_families(c) is False

    @pytest.mark.parametrize("mt", [
        "team_home_over15", "fh_over05", "sh_under15", "corners_over_9_5",
        "cards_over_4_5", "dc_12", "home_either_half", "away_or_over25",
        "htft_draw_home",
    ])
    def test_every_new_family_is_flagged_for_ws4(self, mt):
        side = "home" if mt in ("htft_draw_home", "home_either_half") else None
        assert C.needs_signal_families(_claim(mt, side)) is True

    def test_match_result_is_immediately_scorable(self):
        """[WS3 §3a] `match_result` maps to a `result` claim, which the existing
        eight-block tally already scores correctly. That is the whole point of
        3a: a team-win pattern becomes countable TODAY, with no WS4 handover --
        it is the one new mapping that is not waiting on a new scorer."""
        assert C.needs_signal_families(_claim("match_result", "home")) is False
        assert _claim("match_result", "home")["kind"] == "result"

    def test_no_claim_is_not_flagged(self):
        """`None` means "no claim at all", which is a different state from "a
        claim WS4 has to score". Both are neutral; only the second is a TODO."""
        assert C.needs_signal_families(None) is False


# --------------------------------------------------------------------------- #
# 5. §3d -- the census
# --------------------------------------------------------------------------- #

class TestUncomputableCensus:
    def test_starts_with_every_declared_bucket_at_zero(self):
        """A census that omits its empty buckets reads as 'we never saw one',
        which is the confusion `settlement.family_census` exists to prevent."""
        assert set(C.UncomputableCensus().counts()) == set(C.CENSUS_REASONS)

    def test_counts_refusals_by_reason(self):
        c = C.UncomputableCensus()
        for mt in ("sh_dc_12", "sh_dc_1x", "gb_home_1_3", "gb_away_0_1", "junk"):
            c.note_market(mt)
        assert c.counts()["sh_double_chance"] == 2
        assert c.counts()["goal_bounds"] == 2
        assert c.counts()["unknown_market_type"] == 1
        assert c.total() == 5

    def test_a_claimed_market_is_not_a_census_entry(self):
        c = C.UncomputableCensus()
        assert c.note_market("corners_over_9_5") is None
        assert c.total() == 0

    def test_top_n_is_the_ten_largest_and_is_stable(self):
        """Plan §3d: the report shows the top 10. Ties break by name so two runs
        over the same data produce the same panel, and zero buckets stay out of
        the panel (they are the `counts()` view's job, not this one's)."""
        c = C.UncomputableCensus()
        for reason, n in [("goal_bounds", 5), ("sh_double_chance", 9),
                          ("to_qualify", 9), ("both_halves", 1),
                          ("shots_on_target", 40), ("dc_and_total", 12)]:
            c.note(reason, n)
        top = c.top(10)
        assert len(top) == 6                      # only six are non-zero
        assert top[0] == ("shots_on_target", 40)
        # the 9/9 tie is broken by name, and both appear
        assert ("sh_double_chance", 9) in top and ("to_qualify", 9) in top
        assert [r for r, _ in top] == sorted(
            [r for r, _ in top], key=lambda r: -dict(top)[r])
        assert c.top(3) == top[:3]
        assert "unknown_market_type" not in dict(top)   # never fired; not on the panel
        assert c.counts()["unknown_market_type"] == 0   # but still visible in counts()

    def test_merge_folds_two_fixtures_together(self):
        a, b = C.UncomputableCensus(), C.UncomputableCensus()
        a.note("goal_bounds", 2)
        b.note("goal_bounds", 3)
        b.note("to_qualify", 1)
        a.merge(b)
        assert a.counts()["goal_bounds"] == 5
        assert a.counts()["to_qualify"] == 1
        assert a.total() == 6

    def test_an_undeclared_reason_is_counted_rather_than_dropped(self):
        """A new refusal mode must be visible in the census, not silently
        bucketed into a declared neighbour."""
        c = C.UncomputableCensus()
        c.note("brand_new_reason")
        assert c.counts()["brand_new_reason"] == 1

    def test_counts_returns_a_copy(self):
        c = C.UncomputableCensus()
        c.note("goal_bounds", 2)
        c.counts()["goal_bounds"] = 99
        assert c.counts()["goal_bounds"] == 2

    def test_reset_clears_every_bucket(self):
        c = C.UncomputableCensus()
        c.note("goal_bounds", 2)
        c.reset()
        assert c.total() == 0
        assert set(c.counts()) == set(C.CENSUS_REASONS)


# --------------------------------------------------------------------------- #
# 6. audit A4 regression guard
# --------------------------------------------------------------------------- #

class TestAuditA4RegressionGuard:
    """A4: "Tally only covers result / FT goals / BTTS. Corners / half / team-total
    patterns never ship." Every family the audit named must now be REACHABLE --
    a claim exists, and the census is not what is stopping it."""

    @pytest.mark.parametrize("mt,kind", [
        ("corners_over_9_5", "corners"),
        ("team_home_over15", "team_goals"),
        ("team_away_under05", "team_goals"),
        ("fh_over15", "half_goals"),
        ("sh_under15", "half_goals"),
        ("cards_over_4_5", "cards"),
        ("dc_12", "no_draw"),
        ("home_either_half", "either_half"),
        ("away_either_half", "either_half"),
        ("home_or_over25", "union"),
        ("htft_home_home", "htft"),
        ("match_result", "result"),
    ])
    def test_the_family_is_reachable(self, mt, kind):
        side = "home" if mt in ("match_result", "home_either_half", "htft_home_home") else None
        assert _claim(mt, side)["kind"] == kind
        assert C.uncomputable_reason(mt) is None

    def test_acceptance_criterion_3_families_all_have_claims(self):
        """Plan §6 criterion 3: "Corners, team totals, half totals, 1X2 and union
        markets appear among candidates with non-zero family counts"."""
        for mt in ("corners_over_9_5", "team_home_over15", "fh_over15",
                   "home_or_over25", "dc_12", "home_either_half", "htft_home_home"):
            assert _claim(mt) is not None, mt

    def test_every_claim_is_json_serialisable_and_hashable(self):
        """The tally cache keys on `tuple(sorted(claim.items()))` and the slate
        serialises the claim, so a nested dict or a set in a claim would break
        both. Guarded per kind."""
        import json
        for mt in TYPES:
            claim = _claim(mt, "home")
            if claim is None:
                continue
            json.dumps(claim)                       # must not raise
            hash(tuple(sorted(claim.items())))       # must not raise

    def test_every_claim_carries_a_side(self):
        """`evidence`'s blocks and `report._norm_dir` both read `claim["side"]`;
        a claim without one is a crash on the display path."""
        for mt in TYPES:
            claim = _claim(mt, "home")
            if claim is not None:
                assert isinstance(claim.get("side"), str), mt

    def test_every_new_claim_carries_a_cover(self):
        """`evidence._b_h2h` falls through to its result branch for any kind that
        is not goals/btts and then reads `claim["cover"]`. Every claim WS3 ADDS
        has one, so a future WS4 handover cannot land on a KeyError. (The
        pre-existing `goals`/`btts` claims do not, and do not need to: both kinds
        return before that line.)"""
        for mt in TYPES:
            claim = _claim(mt, "home")
            if claim is not None and claim["kind"] not in C.LEGACY_SCORED_KINDS:
                assert claim.get("cover") in ("win", "not_lose"), mt

    def test_the_legacy_claims_are_not_rewritten(self):
        """The three kinds WS3 did not invent keep their original dict shape
        exactly -- `test_run.test_claim_for_directions` asserts equality on
        them, and a stray `cover` key would break it."""
        assert _claim("over25") == {"kind": "goals", "side": "over", "line": 2.5}
        assert _claim("btts_yes") == {"kind": "btts", "side": "yes"}
        assert _claim("dnb_home") == {"kind": "result", "side": "home", "cover": "win"}

    def test_claim_constructors_reject_nonsense(self):
        for call in (
            lambda: C.team_goals_claim("middle", "over", 1.5),
            lambda: C.team_goals_claim("home", "sideways", 1.5),
            lambda: C.half_goals_claim("third", "over", 1.5),
            lambda: C.corners_claim("sideways", 9.5),
            lambda: C.cards_claim("sideways", 4.5),
            lambda: C.either_half_claim("middle"),
            lambda: C.union_claim("middle"),
            lambda: C.union_claim("home", 2.5, direction="sideways"),
            lambda: C.htft_claim("middle", "home"),
            lambda: C.htft_claim("home", "extra_time"),
        ):
            with pytest.raises(ValueError):
                call()
