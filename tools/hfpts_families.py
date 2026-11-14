"""Market families: which SportyBet market ids are priced and corrected together.

A "family" is a group of markets that share one de-vig method (how the bookmaker's
margin is removed) and one calibration map (the nightly correction from price-implied
chance to observed win rate). Shared by tools/hfpts_devig.py, tools/hfpts_calibration.py
and tools/backtest_v6.py so the three never disagree on the grouping.

Add a market: one entry in FAMILY_OF_MID. Unknown ids fall in "other".
"""

FAMILY_OF_MID = {
    "1": "1x2",
    "10": "double_chance",
    "18": "totals",
    "19": "team_totals",
    "20": "team_totals",
    "68": "half_totals",
    "90": "half_totals",
    "29": "btts",
    "31": "clean_sheet",
    "32": "clean_sheet",
    "166": "corners",
    "900300": "team_corners",
    "900301": "team_corners",
    "551": "multiscore",
}

OTHER = "other"
POOLED = "pooled"


def family_of_mid(mid):
    """Family name for a SportyBet market id (str or int); "other" when unmapped."""
    return FAMILY_OF_MID.get(str(mid), OTHER)
