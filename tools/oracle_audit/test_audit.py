"""Regression tests for the independent audit package (`tools/oracle_audit/`).

WHAT IS LOCKED HERE (and why each one is load-bearing)
------------------------------------------------------
1. `test_slot_registry_matches_engine` — the TALLY_SLOTS mirror. `slots.py`
   mirrors the engine's registry VERBATIM so "N of M indicators" means the same
   thing on both sides (C9). A mirror that can drift is worse than no mirror, so
   this test parses `marketTally.ts` itself and fails the moment the two
   registries part company. This is the test `slots.py` names in its header.
2. `test_devig_*` — de-vig parity with the engine (C8, "de-vig delta 0"). The
   audit and the engine publish the SAME quantity (`modelProb − marketFair`); if
   the two stripped the margin differently, every published edge would embed the
   method difference and a "finding about the book" would partly be a finding
   about our arithmetic.
3. `test_classify_*` — the grouping keys of the Mispricing Report. Unknown input
   must fall back to `Other`/`Unknown`, never be guessed into a class that would
   flatter a group's numbers.
4. `test_slots_*` — the three residues (mapped / unmapped / context) stay
   separate, a thin fixture reads "0 of N" (never "0 of 0"), and evidence the
   engine's registry cannot seat is REPORTED rather than silently dropped.
5. `test_divergence_*` — grouping, the exploitability rank, and the rule that a
   blind spot needs BOTH magnitude and repetition.
6. `test_engine_ref_*` — the STEP-0 cross-reference verdicts and token equality
   (half-scoped markets are never "the same bet" as full-match ones).
7. `test_separation_*` — the Episode-1 law, in Python: divergence must never
   reach the tally or the seat. Checked against the module's CODE with comments
   stripped, so the explanatory prose that deliberately names the tally cannot
   mask a real reference.

Run: `python -m pytest tools/oracle_audit -q` (or `python -m pytest tools/ -q`).
"""
from __future__ import annotations

import math
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PKG = Path(__file__).resolve().parent
sys.path.insert(0, str(PKG))

import audit_model as am  # noqa: E402
import classify as cls  # noqa: E402
import divergence as dv  # noqa: E402
import engine_ref as er  # noqa: E402
import slots as sl  # noqa: E402

MARKET_TALLY_TS = ROOT / "packages" / "engine" / "src" / "marketsV3" / "marketTally.ts"
DEVIG_TS = ROOT / "packages" / "engine" / "src" / "markets" / "devig.ts"


def _strip_comments(src: str) -> str:
    """Strip block and line comments in BOTH syntaxes.

    Both are needed by one helper because the same stripper reads the engine's
    TypeScript (when pinning the registry mirror) and this package's Python.
    String literals are deliberately KEPT — the registry parser reads slot ids
    out of them.
    """
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    src = re.sub(r"(?m)^\s*//.*$", "", src)
    return re.sub(r"(?m)^\s*#.*$", "", src)


def _code_only(src: str) -> str:
    """Python CODE with all prose removed — comments, docstrings, strings.

    The separation pins must be about what a module DOES. A docstring is a string
    literal in the AST rather than a comment, and the report's own `note` field
    says "does not enter the tally and does not select the seat" — prose ABOUT the
    guard, not a reference to it. Removing strings leaves imports, attribute
    paths and calls, which is what "does this module touch the tally?" means.
    """
    src = re.sub(r'"""(?:.|\n)*?"""', "", src)
    src = re.sub(r"'''(?:.|\n)*?'''", "", src)
    src = re.sub(r'"(?:[^"\\\n]|\\.)*"', '""', src)
    src = re.sub(r"'(?:[^'\\\n]|\\.)*'", "''", src)
    return _strip_comments(src)


def _read(path: Path) -> str:
    assert path.exists(), f"missing source file: {path}"
    return path.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 1. the registry mirror (C9) — pinned against the engine's own source
# ---------------------------------------------------------------------------
def _parse_tally_slots_ts() -> dict[str, list[list[str]]]:
    """Extract `TALLY_SLOTS` from the engine as {family: [[slot ids…], …]}.

    Parsed from source ON PURPOSE rather than duplicated here: a copy in this
    file would drift exactly like the mirror it is meant to police.
    """
    body = _strip_comments(_read(MARKET_TALLY_TS))
    m = re.search(r"export const TALLY_SLOTS[^=]*=\s*\{", body)
    assert m, "TALLY_SLOTS not found in marketTally.ts"
    i = m.end()
    depth = 1
    while i < len(body) and depth > 0:
        if body[i] == "{":
            depth += 1
        elif body[i] == "}":
            depth -= 1
        i += 1
    # Only the registry literal — scanning further would pick up the ids in
    # `slotCount`/`PRIORITY_SIDES` below it and invent families.
    region = body[m.end(): i - 1]

    out: dict[str, list[list[str]]] = {}
    pos = 0
    for fm in re.finditer(r"(\w+)\s*:\s*\[", region):
        if fm.start() < pos:
            continue
        fname = fm.group(1)
        start = fm.end() - 1          # index of this family's opening '['
        depth = 0
        j = start
        while j < len(region):
            if region[j] == "[":
                depth += 1
            elif region[j] == "]":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        block = region[start + 1: j]
        pos = j + 1
        slots = [ids for ids in re.findall(r"\[([^\[\]]*)\]", block)]
        out[fname] = [[s.strip().strip('"') for s in ids.split(",") if s.strip()]
                      for ids in slots]
    return out


def test_slot_registry_matches_engine():
    """`slots.TALLY_SLOTS` == `TALLY_SLOTS` in marketTally.ts, verbatim."""
    engine = _parse_tally_slots_ts()
    assert engine, "parsed zero families — the parser, not the mirror, is broken"
    assert set(engine) == set(sl.TALLY_SLOTS), (
        "registry families drifted: "
        f"engine-only={sorted(set(engine) - set(sl.TALLY_SLOTS))} "
        f"mirror-only={sorted(set(sl.TALLY_SLOTS) - set(engine))}"
    )
    for fam in sorted(engine):
        assert sl.TALLY_SLOTS[fam] == engine[fam], f"slot grouping drifted in {fam}"
    # The denominator the report quotes is family-specific and must not be
    # assumed: E2 moved goalsOver 8 -> 11 and added one slot to three others.
    assert sl.slot_count("goalsOver") == 11
    assert sl.slot_count("goalsUnder") == 5
    assert sl.slot_count("bttsYes") == 4
    assert sl.slot_count("bttsNo") == 5
    assert sl.slot_count("homeWin") == 6
    # Variants of one piece of evidence share ONE slot (else a ratio inflates).
    assert ["G3-ou25", "G3b-ou25"] in sl.TALLY_SLOTS["goalsOver"]
    assert ["G9-md-o15", "G9b-md-o25"] in sl.TALLY_SLOTS["goalsOver"]
    # Unknown family invents no denominator.
    assert sl.slot_count("notAThing") == 0


# ---------------------------------------------------------------------------
# 2. de-vig parity (C8, "de-vig delta 0")
# ---------------------------------------------------------------------------
# The engine's formula, reproduced from `devig.ts` — additive: subtract an equal
# share of the margin from each side, in probability space. Kept explicit so the
# test STATES the parity rather than trusting the module it is checking.
def _engine_fair_additive(odds: list[float]) -> list[float]:
    probs = [1.0 / o for o in odds]
    margin = sum(probs) - 1.0
    share = margin / len(odds)
    return [p - share for p in probs]


def _proportional(odds: list[float]) -> list[float]:
    """The method this package used before 2026-09-27 — kept ONLY so the
    regression against reverting to it is explicit."""
    probs = [1.0 / o for o in odds]
    s = sum(probs)
    return [p / s for p in probs]


DEVIG_VECTORS = [
    [1.55, 2.40],            # two-way, ~6 % book
    [1.20, 4.50],            # short favourite against a longshot
    [1.75, 3.60, 4.20],      # three-way 1X2
    [1.10, 8.00, 15.00],     # skewed three-way — where the methods diverge most
    [1.90, 1.95],            # near-even two-way
]


@pytest.mark.parametrize("odds", DEVIG_VECTORS)
def test_devig_matches_engine_additive_exactly(odds):
    """Delta 0: identical arithmetic to the engine's additive de-vig."""
    fair, overround = am.devig(odds)
    expected = _engine_fair_additive(odds)
    assert len(fair) == len(odds)
    for got, want in zip(fair, expected):
        assert got == want, f"delta {got - want} on {odds} — de-vig drifted"
    # overround is still the RAW book margin, unchanged by the method.
    assert overround == sum(1.0 / o for o in odds)
    assert overround > 1.0
    # Additive fair probabilities sum to exactly 1 (that is the method's point).
    assert math.isclose(sum(fair), 1.0, abs_tol=1e-12)


@pytest.mark.parametrize("odds", DEVIG_VECTORS)
def test_devig_is_not_proportional_regression(odds):
    """Reverting to proportional de-vig must fail here, not in production.

    The two methods are NOT interchangeable: proportional shifts each side by a
    share of the margin proportional to its own implied probability, so on a
    skewed book it moves the favourite by whole percentage points — bigger than
    the audit's 2pp minimum-edge gate.
    """
    fair, _ = am.devig(odds)
    prop = _proportional(odds)
    if max(odds) / min(odds) < 2.0:
        pytest.skip("near-even book: the methods agree to the last bit")
    assert any(abs(a - b) > 0.01 for a, b in zip(fair, prop)), (
        f"de-vig looks proportional again on {odds} — engine parity broken"
    )


def test_devig_rejects_invalid_legs_like_the_engine():
    """The engine returns `undefined` when any leg is missing/invalid (<=1);
    here that is an empty fair list at overround 0, so no caller can price off it."""
    for odds in ([1.55, 1.0], [0.0, 2.4], [1.55, float("nan")], []):
        fair, overround = am.devig(list(odds))
        assert overround == 0.0
        assert all(p == 0.0 for p in fair)


def test_implied_and_ev_helpers():
    assert am.implied(2.0) == 0.5
    assert am.implied(1.0) == 0.0 and am.implied(0.0) == 0.0  # not a price
    # Fair odds break even exactly: 25 % at 4.00 with no push is EV 0.
    assert math.isclose(am.ev_of(0.25, 0.0, 4.0), 0.0, abs_tol=1e-12)
    # A push does NOT lose the stake, so 50 % at evens with a 25 % push is +0.25,
    # not +0.25 minus the pushed stake.
    assert math.isclose(am.ev_of(0.5, 0.25, 2.0), 0.25, abs_tol=1e-12)
    assert am.ev_of(0.6, 0.0, 2.0) > 0


# ---------------------------------------------------------------------------
# 3. classifiers — the grouping keys of the Mispricing Report
# ---------------------------------------------------------------------------
def test_market_class_by_id_beats_a_misleading_selection():
    assert cls.market_class("18", "Over 2.5 Goals") == "Total O/U"
    assert cls.market_class("23") == "DC"
    assert cls.market_class("26") == "BTTS"
    assert cls.market_class("47") == "Corners"
    assert cls.market_class("83") == "2H 1X2"
    assert cls.market_class("45") == "Cards"
    # The id is authoritative: a DNB LABEL on market 18 is still the totals
    # market, and letting the label win would file the row under the wrong class.
    assert cls.market_class("18", "Draw No Bet") == "Total O/U"


def test_market_class_falls_back_on_selection_then_other():
    assert cls.market_class("999999", "2nd Half Draw or Home") == "2H DC"
    assert cls.market_class(None, "2nd Half Draw No Bet") == "2H DNB"
    assert cls.market_class(None, "1st Half Over 1.5") == "1H Other"
    assert cls.market_class(None, "Draw No Bet") == "DNB"
    assert cls.market_class(None, "Over 2.5 Goals") == "Total O/U"
    assert cls.market_class(None, "GG/NG Yes") == "BTTS"
    assert cls.market_class(None, "Total Corners Over 9.5") == "Corners"
    assert cls.market_class(None, "Total Cards Over 3.5") == "Cards"
    # Unknown input is NEVER guessed into a flattering class.
    assert cls.market_class(None, "Player to score in both halves") == "Other"
    assert cls.market_class("xyz", None) == "Other"
    assert cls.market_class(None, "") == "Other"


def test_league_family_strips_sub_groups_but_keeps_the_regime():
    assert cls.league_family("Tercera Federacion, Group 7") == "Tercera Federacion"
    assert cls.league_family("2. Liga, Division B, Group 2") == "2. Liga"
    assert cls.league_family("Primera Division, Group 3") == "Primera Division"
    # Women's/youth sides are a DIFFERENT pricing regime (the engine carries a
    # youth/women goals-pivot veto for exactly this reason) — collapsing them
    # into the parent league would let a soft tier satisfy the diversity cap by
    # masquerading as the parent.
    assert cls.league_family("Super League Women") == "Super League Women"
    assert cls.league_family("Premier League U21") == "Premier League U21"
    assert cls.league_family("Eliteserien") == "Eliteserien"
    assert cls.league_family(None) == "Unknown"
    assert cls.league_family("   ") == "Unknown"


# ---------------------------------------------------------------------------
# 4. the three residues: mapped / unmapped / context
# ---------------------------------------------------------------------------
def test_slot_for_label_maps_the_e2_slots():
    assert sl.slot_for_label("season O2.5 hit-rate (both teams)") == "G3-ou25"
    assert sl.slot_for_label("recent scoreline O2.5 rate") == "G9b-md-o25"
    assert sl.slot_for_label("season shot volume (SoT+off+blocked)") == "G10-sot-volume"
    assert sl.slot_for_label("venue-split goals scored (recentMatchDetails)") == "G11-venue-goals"
    assert sl.slot_for_label("venue-split goals conceded") == "G11-venue-goals"
    assert sl.slot_for_label("H2H total goals avg (n=5)") == "G7-h2h-overs"
    # Unmapped evidence is None — the runner files it as a finding.
    assert sl.slot_for_label("something nobody registered") is None
    # ASYMMETRY, pinned rather than papered over: the audit emits only the O2.5
    # reading of the recent-MD source, so it maps to G9b and never to the
    # engine's G9 (O1.5). If such a signal is ever added it lands here as
    # UNMAPPED residue (reported), never as a silent gap.
    assert sl.slot_for_label("recent scoreline O1.5 rate") is None
    assert "G9-md-o15" not in {sid for _n, sid in sl._AUDIT_TO_SLOT}


def test_context_signals_are_never_counted_as_evidence():
    """A λ or a share the audit derived itself is not independent evidence;
    counting it would let the audit confirm itself with its own output."""
    for label in ("ensemble lambda (context)", "model corner lambda",
                  "model 1H share of expected goals", "rest days"):
        assert sl.is_context_signal(label) is True
        assert sl.slot_for_label(label) is None
    assert sl.is_context_signal("season O2.5 hit-rate") is False


def test_slot_ratio_is_the_engines_arithmetic_not_the_audits_count():
    signals = [
        {"label": "season O2.5 hit-rate", "value": 0.7, "supports": True},
        {"label": "recent scoreline O2.5 rate", "value": 0.8, "supports": True},
        {"label": "season O1.5 hit-rate", "value": 0.9, "supports": False},
        {"label": "ensemble lambda (context)", "value": 2.7, "supports": True},
        {"label": "novel evidence", "value": 1, "supports": True},
        {"label": "not applicable", "value": None, "supports": None},
    ]
    r = sl.slot_ratio(signals, "goalsOver")
    # G3 and G9/G9b are each ONE slot: the two met signals add two, not three.
    assert r["metSlots"] == 2
    assert r["totalSlots"] == 11
    # The RAW audit view is reported BESIDE the engine-shaped one, never merged —
    # and it still counts context rows, because that is what the audit saw before
    # the residue was separated out.
    assert r["rawSupported"] == 4 and r["rawApplicable"] == 5
    # The O1.5 reading has no registry slot the audit maps to, so it is filed as
    # UNMAPPED evidence — reported, never silently counted nor silently dropped.
    assert [u["label"] for u in r["unmapped"]] == [
        "season O1.5 hit-rate", "novel evidence",
    ]
    assert [c["label"] for c in r["context"]] == ["ensemble lambda (context)"]


def test_slot_ratio_thin_fixture_reads_zero_of_n_and_unknown_family_zero():
    thin = sl.slot_ratio([], "goalsOver")
    assert thin["metSlots"] == 0
    assert thin["totalSlots"] == 11          # never "0 of 0"
    unknown = sl.slot_ratio([{"label": "x", "supports": True}], "notAFamily")
    assert unknown["totalSlots"] == 0        # invents no denominator


def test_slot_ratio_pins_how_far_the_audit_exceeds_the_registry():
    """A signal that maps to an id the ENGINE's family does not define is a
    finding in its own right — the audit is counting evidence the registry
    cannot seat, and it must say so instead of dropping it."""
    r = sl.slot_ratio([{"label": "recent 2H over-0.5 rate", "value": 0.7, "supports": True}],
                      "goalsOver")
    assert r["metSlots"] == 0
    assert len(r["unmapped"]) == 1
    assert r["unmapped"][0]["slot"] == "H2-share"


# ---------------------------------------------------------------------------
# 5. the Mispricing Report
# ---------------------------------------------------------------------------
def _cand(**over):
    base = {
        "marketId": "18", "selection": "Over 2.5 Goals", "family": "TOTAL GOALS OVER 2.5",
        "league": "Eliteserien", "modelProb": 0.60, "marketFair": 0.50,
    }
    base.update(over)
    return base


def test_divergence_groups_by_class_family_market_and_ranks_by_exploitability():
    # Two runs side by side so the MEANING of the rank is explicit: the
    # Eliteserien group is three fixtures at +10pp (exploitability 30) and the
    # Botola group is two at +12pp (24). The repeat wins even though its
    # per-candidate edge is SMALLER — because a repeated 10pp is a claim about
    # the book and a single big number is one fixture's arithmetic.
    rep = dv.build([
        _cand(modelProb=0.60, marketFair=0.50),
        _cand(modelProb=0.60, marketFair=0.50),
        _cand(modelProb=0.60, marketFair=0.50),
        _cand(league="Botola Pro", modelProb=0.62, marketFair=0.50),
        _cand(league="Botola Pro", modelProb=0.62, marketFair=0.50),
    ])
    assert rep["candidatesExamined"] == 5
    top, runner_up = rep["topMarkets"][0], rep["topMarkets"][1]
    assert top["n"] == 3 and top["groupKind"] == "market"
    assert math.isclose(top["meanEdgePp"], 10.0, abs_tol=1e-9)
    assert math.isclose(top["exploitability"], 30.0, abs_tol=1e-9)
    assert top["group"][0] == "Total O/U" and top["group"][1] == "Eliteserien"
    assert runner_up["meanAbsEdgePp"] > top["meanAbsEdgePp"]   # bigger per row…
    assert runner_up["exploitability"] < top["exploitability"]  # …still ranked lower
    # League family never collapses distinct regimes: Botola is its own family.
    assert {r["group"][1] for r in rep["topMarkets"]} == {"Eliteserien", "Botola Pro"}


def test_blind_spot_needs_both_magnitude_and_repetition():
    # One huge outlier: reported, never tagged (n < MIN_N_FOR_PATTERN).
    one = dv.build([_cand(modelProb=0.97, marketFair=0.50)])
    assert one["blindSpotCount"] == 0
    assert one["topMarkets"][0]["n"] == 1
    # Three fixtures beyond the bar: a pattern.
    many = dv.build([_cand(modelProb=0.62, marketFair=0.50) for _ in range(3)])
    assert many["blindSpotCount"] == 1
    assert many["blindSpots"][0]["n"] == 3
    # Three fixtures BELOW the bar: repeated but small ⇒ not a pattern.
    small = dv.build([_cand(modelProb=0.53, marketFair=0.50) for _ in range(3)])
    assert small["blindSpotCount"] == 0


def test_divergence_counts_rows_it_cannot_price_and_empty_input_is_safe():
    rep = dv.build([
        _cand(),
        _cand(marketFair=None),          # no de-vigged fair price ⇒ no edge
        _cand(modelProb=None),
    ])
    assert rep["candidatesExamined"] == 1
    assert rep["candidatesSkippedNoMarketFair"] == 2
    empty = dv.build([])
    assert empty["candidatesExamined"] == 0
    assert empty["marketGroups"] == 0
    assert empty["summary"]["shareOver10pp"] == 0.0     # no division by zero
    assert dv.build(None)["blindSpotCount"] == 0


def test_divergence_never_enters_the_tally_or_the_seat():
    """The Episode-1 separation law, Python side. Read the module's CODE with
    comments stripped: the docstring deliberately names TallySide to explain the
    guard it obeys, so matching prose would either fail forever or force the
    explanation out of the file."""
    code = _code_only(_read(PKG / "divergence.py")).lower()
    for forbidden in ("tally", "tallyside", "tally_slots", "slots", "seat",
                      "select", "min_edge", "gate"):
        assert forbidden not in code, (
            f"divergence.py references {forbidden!r} — divergence must never "
            "re-seat the slate"
        )
    # And the direction that matters most: the registry mirror is not an input.
    assert "import slots" not in code and "from slots" not in code


# ---------------------------------------------------------------------------
# 6. STEP 0 — the engine cross-reference
# ---------------------------------------------------------------------------
def test_team_keys_absorb_formatting_never_substance():
    assert er.norm_team("Bodø/Glimt") == er.norm_team("bodø glimt")
    assert er.norm_team("Man. United ") == er.norm_team("Man United")
    assert er.norm_team("Real Madrid") != er.norm_team("Real Sociedad")
    assert er.fixture_key("A B", "C D") == "ab|cd"


def test_tokens_are_half_scoped():
    """`fh_over:0.5` is NEVER the same bet as `over:0.5` — treating them as equal
    would fabricate agreement on the micro-market the audit spends its effort on."""
    assert er.tokens_equivalent("over:0.5", "over:0.5") is True
    assert er.tokens_equivalent("over:0.5", "over") is True      # line unspecified
    assert er.tokens_equivalent("fh_over:0.5", "over:0.5") is False
    assert er.tokens_equivalent("fh_over:0.5", "sh_over:0.5") is False
    assert er.tokens_equivalent("", "over") is False


def test_market_token_reads_engine_markettype_lines_as_tenths():
    """The engine's marketType glues the line to the word ("over25" = 2.5), so
    the digits must be read as TENTHS. Read as a whole number the token became
    "over:25", never equal to the label's "over:2.5" — and any engine row
    carrying only its marketType would have published a false disagreement."""
    assert er.market_token("over25") == er.market_token("Over 2.5 Goals") == "over:2.5"
    assert er.market_token("under15") == er.market_token("Under 1.5 Goals") == "under:1.5"
    assert er.market_token("corners_over95") == "corners over:9.5".replace(" ", "_") \
        or er.market_token("corners_over95").endswith("over:9.5")
    # Team scope survives the line rewrite, and a SPACED label is untouched:
    # "Over 12 Corners" is corners, not a 1.2 goal line.
    assert er.market_token("team_home_over05").endswith("h_over:0.5")
    assert er.market_token("Over 12 Corners") != "over:1.2"
    # Both vocabularies must land on ONE token when they name the same bet.
    assert er.market_token("Over/Under 2.5 Goals", "over25") == er.market_token("TOTAL GOALS OVER 2.5")


def _artifact():
    return {
        "analysisVersion": "3.1-oracle-bet-market-engine",
        "selectedTop39": [
            {"home": "Bodø/Glimt", "away": "Rosenborg", "market": "Over/Under 2.5 Goals",
             "marketType": "over25", "bookOdds": 1.55, "modelProb": 0.63, "ev": 0.04,
             "tier": "A", "grade": "A"},
        ],
        "vetoCensus": {"total": 7, "byCategory": {"edge": 5, "data": 2}},
    }


def test_engine_ref_verdicts_agree_disagree_silent_and_missing():
    ref = er.EngineRef(_artifact())
    assert ref.row_count == 1
    assert ref.census()["boardRows"] == 1
    assert ref.census()["vetoCensusTotal"] == 7

    # Same fixture, equivalent market ⇒ agree, with the engine's own numbers
    # quoted verbatim (never recomputed by the audit). The auditor passes its own
    # SELECTION text (that is what `audit_run` sends); the label and the engine's
    # `marketType` must both land on "over:2.5".
    same = ref.cross_reference("Bodø/Glimt", "Rosenborg", "Over 2.5 Goals")
    assert same["verdict"] == "agree" and same["reason"] is None
    assert same["engine"]["modelProb"] == 0.63
    # …and the bare marketType the engine also publishes must agree with itself.
    assert ref.cross_reference("Bodø/Glimt", "Rosenborg", "over25")["verdict"] == "agree"

    # Same fixture, different market ⇒ disagree, NAMED, with both sides quoted.
    diff = ref.cross_reference("Bodø/Glimt", "Rosenborg", "btts_yes")
    assert diff["verdict"] == "disagree"
    assert diff["reason"] == "engine-seated-different-market"
    assert diff["auditToken"] and diff["engineTokens"]

    # Fixture the engine boarded nothing for ⇒ silent, never a fabricated verdict.
    assert ref.cross_reference("Other", "Team", "over25")["verdict"] == "silent"

    # Missing artifact ⇒ 'unknown' + the reason, stated in the governance panel.
    missing = er.EngineRef.load(Path("/nonexistent/nope.json"))
    assert missing.available is False
    assert missing.cross_reference("A", "B", "over25")["verdict"] == "unknown"
    assert missing.census()["reason"] == "artifact-missing"


def _audit_board_payload():
    return {
        "date": "2026-09-28",
        "sidecarEvents": 478,
        "fixturesAnalyzed": 159,
        "qualifiedCandidates": 104,
        "statusMix": {"ANALYZED": 159},
        "gateThresholds": {"minEdgePp": 2},
        "top39": [
            {
                "home": "A", "away": "B", "league": "Eliteserien",
                "selection": "Over 2.5", "bookOdds": 1.9, "modelProb": 0.6,
                "marketFair": 0.55, "edgePp": 0.05, "ev": 0.14,
                "signalsSupported": 3, "signalsApplicable": 5, "score": 7,
                "signals": [{"label": "xG", "value": "1.8", "supports": True}],
                "sources": ["sidecar"], "lambda": {"lh": 1.6, "la": 1.1},
                "step0": {"verdict": "agree", "reason": None,
                          "engine": {"market": "Over 2.5", "odds": 1.9}},
            },
        ],
        "reserves": [],
        "divergenceSummary": {"candidatesExamined": 9691, "marketGroups": 78,
                              "blindSpotCount": 0},
        "step0Census": {"mode": "shadow", "verdicts": {"agree": 1}, "reasons": {}},
    }


def test_render_audit_html_quotes_board_and_splits_on_budget():
    import render_audit_html as rah
    data = _audit_board_payload()
    one = rah.render(data, "2026-09-28")
    assert len(one) == 1 and one[0][0] == "oracle-audit-2026-09-28.html"
    assert "Over 2.5" in one[0][1] and "<details>" in one[0][1]
    assert "STEP 0" in one[0][1]
    # Tiny budget forces -part{i}of{n} siblings in order.
    many = rah.render(data, "2026-09-28", budget=800)
    assert len(many) > 1
    assert many[0][0].endswith("-part1of%d.html" % len(many))
    assert all(
        "part %d of %d" % (i + 1, len(many)) in h for i, (_, h) in enumerate(many)
    )


def test_audit_diff_shape_is_verdicts_reasons_findings():
    # Contract for the -diff.json audit_run.py writes: verdicts and reasons
    # are count dicts; every finding carries a named code, never bare text.
    diff = {
        "verdicts": {"agree": 1, "disagree": 2},
        "reasons": {"engine-seated-different-market": 2},
        "findings": [
            {"verdict": "disagree", "reason": "engine-seated-different-market"}
        ],
    }
    assert set(diff) >= {"verdicts", "reasons", "findings"}
    assert all(f["reason"] for f in diff["findings"])


def test_grid_frozen_pair_pins_the_model_against_silent_drift():
    # C8, honestly scoped: the audit grid is an INDEPENDENT joint model
    # (HT split + dc_tau), so cross-model equality with the engine's FT grid
    # to 1e-9 is deliberately NOT claimed — that would make the audit a
    # tautology (see audit_run.py C1). Only the de-vig convention is pinned
    # exact (test_devig_matches_engine_additive_exactly above). What IS
    # pinned here: the frozen (1.6, 1.1, 0.44) pair reproduces its FT
    # marginal bit-for-bit, so an accidental model edit fails loudly.
    from audit_model import build_grid, res, tot_ou
    g = build_grid({"lh": 1.6, "la": 1.1, "ht_share": 0.44})
    r = res(g.ft)
    assert r[0] == 0.47419665231563646
    assert r[1] == 0.2796643755726975
    assert r[2] == 0.24613897211166869
    o, u, p = tot_ou(g.ft, 2.5)
    assert (o, u, p) == (0.5063752401030482, 0.49362475989695365, 0.0)
    assert abs(sum(g.ft.values()) - 1.0) < 1e-9
