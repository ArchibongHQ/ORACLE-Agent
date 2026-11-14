"""ORACLE v6 task 0.2: settlement-truth gaps (1UP censoring, AH literal reading, result-or-goals combos,
Goal Bounds / halves specials labels, SportyBet Multiscores)."""
from __future__ import annotations

import itertools

import pytest

from tools.settlement import book_as_grade as B
from tools.settlement import grading


def mr(h, a, h1=None, a1=None, ever_led=None):
    return grading.MatchResult(home_goals=h, away_goals=a, home_goals_ht=h1, away_goals_ht=a1, ever_led=ever_led)


def ba(market, sel, spec=""):
    return {"market_name": market, "specifier": spec, "selection_desc": sel}


def out(b, r):
    g, why = B.grade_book_as(b, r, 1.5)
    return (g.outcome if g else None), why


# -- 1. 1X2 - 1UP: decision table (side = Home) --------------------------------------------------
UP1 = [
    # (FT, HT, expected)
    ((2, 1), None, "win"),           # won the match: it led at some point
    ((1, 0), None, "win"),
    ((0, 0), None, "loss"),          # nobody scored
    ((0, 2), None, "loss"),          # side scored 0: never led
    ((0, 2), (0, 1), "loss"),
    ((1, 1), (1, 0), "win"),         # ahead at half time
    ((1, 2), (2, 1), "win"),         # ahead at half time, then lost
    ((1, 1), None, None),            # drew having scored, goal order unknown: undecidable
    ((2, 3), None, None),            # lost having scored, no HT: undecidable
    ((1, 1), (0, 0), None),          # 1H 0-0, 2H 1-1 in either order: undecidable
    ((1, 1), (1, 1), None),          # 1-0 or 0-1 first: undecidable
    ((2, 2), (1, 1), None),
    ((1, 2), (0, 1), "loss"),        # 1H 0-1; 2H 1-1 can only level it: never ahead
    ((1, 3), (0, 2), "loss"),        # 0 at HT and 1 <= 2 in total: no order of goals reaches a lead
    ((3, 3), (0, 2), None),          # 3 > 2: 2H order home,home,home reaches 3-2
]


@pytest.mark.parametrize("ft,ht,want", UP1)
def test_1up_home_table(ft, ht, want):
    r = mr(*ft, *(ht or (None, None)))
    got, why = out(ba("1X2 - 1UP", "Home"), r)
    assert got == want
    if want is None:
        assert why.startswith("1UP undecidable")


def test_1up_away_side_mirrors_home():
    assert out(ba("1X2 - 1UP", "Away"), mr(1, 2))[0] == "win"
    assert out(ba("1X2 - 1UP", "Away"), mr(2, 0))[0] == "loss"
    assert out(ba("1X2 - 1UP", "Away"), mr(1, 1))[0] is None
    assert out(ba("1X2 - 1UP", "Away"), mr(1, 1, 0, 1))[0] == "win"


def test_1up_provable_rows_hold_for_every_goal_order():
    """Brute force over every FT/HT pair and every order of goals inside each half: a graded row has that outcome
    under ALL consistent orders; an undecidable row has both outcomes possible."""
    def seqs(x, y):
        return set(itertools.permutations(["h"] * x + ["a"] * y))

    def led(s1, s2):
        hh = aa = 0
        for g in list(s1) + list(s2):
            hh, aa = hh + (g == "h"), aa + (g == "a")
            if hh > aa:
                return True
        return False

    for h, a in itertools.product(range(0, 5), repeat=2):
        for h1 in range(0, h + 1):
            for a1 in range(0, a + 1):
                outcomes = {led(s1, s2) for s1 in seqs(h1, a1) for s2 in seqs(h - h1, a - a1)}
                got = out(ba("1X2 - 1UP", "Home"), mr(h, a, h1, a1))[0]
                if got == "win":
                    assert outcomes == {True}, (h, a, h1, a1)
                elif got == "loss":
                    assert outcomes == {False}, (h, a, h1, a1)
                else:
                    assert outcomes == {True, False}, (h, a, h1, a1)


def test_1up_timeline_decides():
    assert out(ba("1X2 - 1UP", "Home"), mr(1, 1, ever_led=(True, False)))[0] == "win"
    assert out(ba("1X2 - 1UP", "Home"), mr(1, 1, ever_led=(False, True)))[0] == "loss"
    assert out(ba("1X2 - 1UP", "Away"), mr(1, 1, ever_led=(False, True)))[0] == "win"


def test_1up_unreadable_selection():
    assert out(ba("1X2 - 1UP", "Draw"), mr(1, 1))[0] is None


# -- 2. Away Asian handicap: the literal type_key line is applied through `line` -----------------
def test_away_ah_literal_reading_via_line_override():
    # type_key "Asian Handicap Away (-1.5)" on engine market_type ah_away_plus15: literal reading = away -1.5.
    assert grading.grade_leg("ah_away_plus15", mr(0, 2), line=-1.5).outcome == "win"
    assert grading.grade_leg("ah_away_plus15", mr(1, 2), line=-1.5).outcome == "loss"
    assert grading.grade_leg("ah_away_plus15", mr(1, 2)).outcome == "win"      # the +1.5 reading differs


# -- 3. result-or-goals combos -------------------------------------------------------------------
@pytest.mark.parametrize("market,sel,score,want", [
    ("Home Team Or Over X.5", "Yes", (1, 0), "win"),
    ("Home Team Or Over X.5", "Yes", (1, 2), "win"),      # home loses but total 3 > 2.5
    ("Home Team Or Over X.5", "Yes", (0, 1), "loss"),
    ("Home Team Or Over X.5", "No", (0, 1), "win"),       # complement
    ("Home Team Or Over X.5", "No", (2, 1), "loss"),
    ("Away Team Or Over X.5", "Yes", (0, 1), "win"),
    ("Away Team Or Over X.5", "Yes", (2, 1), "win"),      # total 3
    ("Away Team Or Over X.5", "Yes", (1, 1), "loss"),     # draw, total 2
    ("Away Team Or Over X.5", "No", (1, 1), "win"),
])
def test_result_or_goals_combo(market, sel, score, want):
    assert out(ba(market, sel, "total=2.5"), mr(*score))[0] == want


def test_result_or_goals_combo_without_total_is_refused():
    assert B.grade_book_as(ba("Home Team Or Over X.5", "Yes"), mr(3, 0))[0] is None


# -- 4. Goal Bounds open-ended labels and halves specials ----------------------------------------
@pytest.mark.parametrize("market,sel,score,ht,want", [
    ("Goal Bounds", "3-5+", (2, 1), None, "win"),
    ("Goal Bounds", "3-5+", (4, 3), None, "win"),         # 7 goals: open-ended
    ("Goal Bounds", "3-5+", (1, 1), None, "loss"),
    ("Goal Bounds - Away", "1-3+", (0, 1), None, "win"),
    ("Goal Bounds - Away", "1-3+", (3, 0), None, "loss"),
    ("Goal Bounds - Home", "1-3+", (5, 0), None, "win"),
    ("Both Halves Under X.5", "No", (2, 1), (1, 1), "win"),
    ("Both Halves Under X.5", "Yes", (1, 0), (1, 0), "win"),
    ("Home To Score In Both Halves", "No", (1, 0), (1, 0), "win"),
    ("Home To Win Both Halves", "No", (1, 0), (1, 0), "win"),
])
def test_goal_bounds_and_halves_specials(market, sel, score, ht, want):
    spec = "total=1.5" if market.startswith("Both Halves") else ""
    assert out(ba(market, sel, spec), mr(*score, *(ht or (None, None))))[0] == want


# -- 5. Multiscores (market 551) -----------------------------------------------------------------
def test_multiscores_exactly_one_outcome_wins_for_every_score():
    labels = grading.MULTISCORE_LABELS
    assert len(labels) == 11
    for h, a in itertools.product(range(10), repeat=2):
        wins = [lab for lab in labels if grading.grade_multiscore(h, a, lab) == "win"]
        losses = [lab for lab in labels if grading.grade_multiscore(h, a, lab) == "loss"]
        assert len(wins) == 1, (h, a, wins)
        assert len(losses) == 10


@pytest.mark.parametrize("score,label", [
    ((1, 0), "1:0, 2:0 or 3:0"), ((3, 0), "1:0, 2:0 or 3:0"), ((0, 2), "0:1, 0:2 or 0:3"),
    ((5, 0), "4:0, 5:0 or 6:0"), ((0, 6), "0:4, 0:5 or 0:6"), ((3, 1), "2:1, 3:1 or 4:1"),
    ((1, 4), "1:2, 1:3 or 1:4"), ((5, 1), "3:2, 4:2, 4:3 or 5:1"), ((4, 3), "3:2, 4:2, 4:3 or 5:1"),
    ((1, 5), "2:3, 2:4, 3:4 or 1:5"), ((7, 0), "Other Homewin"), ((5, 2), "Other Homewin"),
    ((6, 1), "Other Homewin"), ((2, 5), "Other Awaywin"), ((0, 0), "Draw"), ((9, 9), "Draw"),
])
def test_multiscores_named_cases(score, label):
    assert grading.grade_multiscore(*score, label) == "win"


def test_multiscores_book_as_rule_and_unreadable():
    b = ba("Multiscores", "3:2, 4:2, 4:3 or 5:1")
    assert out(b, mr(4, 2))[0] == "win"
    assert out(b, mr(2, 2))[0] == "loss"
    assert out(ba("Multiscores", "Other Homewin"), mr(5, 2))[0] == "win"
    assert out(ba("Multiscores", "Other Homewin"), mr(2, 1))[0] == "loss"     # named in "2:1, 3:1 or 4:1"
    assert out(ba("Multiscores", "gibberish"), mr(1, 0))[0] is None


# -- 3b. the other result-or-goals combo labels stored under sfpt_result_goals_combos -------------
@pytest.mark.parametrize("market,sel,spec,score,want", [
    ("Draw Or GG/NG", "Yes", "", (0, 0), "win"),
    ("Draw Or GG/NG", "Yes", "", (2, 1), "win"),
    ("Draw Or GG/NG", "No", "", (1, 0), "win"),
    ("Double Chance & Total", "Home/Away & Over 1.5", "total=1.5", (2, 0), "win"),
    ("Double Chance & Total", "Home/Away & Over 1.5", "total=1.5", (1, 1), "loss"),
    ("Double Chance & Total", "Draw/Away & Under 3.5", "total=3.5", (1, 1), "win"),
    ("Double Chance & GG/NG", "Home/Draw & Yes", "", (1, 1), "win"),
    ("Double Chance & GG/NG", "Home/Draw & No", "", (0, 1), "loss"),
    ("Over/Under & GG/NG", "Over 2.5 & Yes", "total=2.5", (2, 1), "win"),
    ("Over/Under & GG/NG", "Under 2.5 & No", "total=2.5", (2, 0), "win"),
    ("1X2 & Over/Under", "Home & Over 1.5", "total=1.5", (2, 1), "win"),
    ("1X2 & Over/Under", "Home & Over 1.5", "total=1.5", (1, 0), "loss"),
    ("1X2 & GG/NG", "Away & yes", "", (1, 2), "win"),
])
def test_other_combo_labels(market, sel, spec, score, want):
    assert out(ba(market, sel, spec), mr(*score))[0] == want


# -- 6. directive.leg_spec: away AH whose contract-type sign differs from the pick label ----------
def _ah_cand(ct, side, hc):
    return {"type_key": f"Asian Handicap {side.title()} ({hc:+g})", "contract_market_type": ct, "side": side,
            "ah": {"side": side, "handicap": hc}, "odds": 1.9}


def _ah_spec(ct, side, hc):
    from tools.settlement import directive
    return directive.leg_spec({"eventId": "e1", "home": "H", "away": "A"}, _ah_cand(ct, side, hc), None, {})


@pytest.mark.parametrize("score,want", [((0, 2), "win"), ((1, 1), "loss"), ((0, 1), "push")])
def test_away_ah_sign_mismatch_grades_by_label_line(score, want):
    spec = _ah_spec("ah_away_plus1", "away", -1.0)          # label says away -1, type says away +1
    assert spec["grade_error"] is None and spec["market_type"] == "ah_away_plus1" and spec["line"] == -1.0
    assert grading.grade_leg(spec["market_type"], mr(*score), line=spec["line"]).outcome == want


def test_ah_side_mismatch_still_rejected():
    spec = _ah_spec("ah_home_plus1", "away", -1.0)
    assert spec["grade_error"] and "side mismatch" in spec["grade_error"]


def test_ah_unparseable_type_still_rejected():
    spec = _ah_spec("ah_away_plusxx", "away", -1.0)
    assert spec["grade_error"] and "unparseable" in spec["grade_error"]


# -- 7. Highest Scoring Half book_as rule --------------------------------------------------------
@pytest.mark.parametrize("sel,score,ht,want", [
    ("1st half", (2, 1), (2, 0), "win"),     # 1H 2 goals, 2H 1
    ("1st half", (2, 1), (0, 0), "loss"),
    ("2nd half", (2, 1), (0, 0), "win"),
    ("2nd half", (2, 1), (2, 0), "loss"),
    ("Equal", (2, 2), (1, 1), "win"),         # 2 goals each half
    ("Equal", (2, 1), (2, 0), "loss"),
    ("1st half", (2, 2), (1, 1), "loss"),     # tie between halves loses both half legs
    ("2nd half", (2, 2), (1, 1), "loss"),
])
def test_highest_scoring_half_book_as(sel, score, ht, want):
    assert out(ba("Highest Scoring Half", sel), mr(*score, *ht))[0] == want


def test_highest_scoring_half_needs_ht_and_known_selection():
    assert out(ba("Highest Scoring Half", "1st half"), mr(1, 0))[0] is None
    assert out(ba("Highest Scoring Half", "Other"), mr(1, 0, 1, 0))[0] is None
