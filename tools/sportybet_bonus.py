"""SportyBet Nigeria multiple-bet bonus, as captured on 2026-11-11.

Source: GET https://www.sportybet.com/api/ng/promotion/v2/bonus/plans/valid (plan MBB_1788955181864)
and the web app's bet-slip code; every displayed slip figure at 2, 5, 10, 20, 30, 40 and 50 legs
was reproduced exactly (probe files: wt-v6/.tmp/bonus_probe/).

How it pays (plain English):
- Only legs priced 1.20 or more "qualify"; the bonus rate depends on how many qualify (2..50).
- The rate is a band [min, max] per leg count; for football the top of the band is cut to 60% of max
  (50% when a leg is in one of two listed tournaments). Football slips land on that cut-down top.
- Bonus = stake x (product of the QUALIFYING legs' odds) x rate, paid only if the slip wins.
  Legs under 1.20 still multiply the main payout but are left out of the bonus base.
- No bonus above 50 legs; max payout 200,000,000 NGN.

Re-capture the plan if SportyBet changes it; CAPTURED_ON says when this table was read.
"""

CAPTURED_ON = "2026-11-11"
QUALIFYING_ODDS = 1.20
MAX_LEGS = 50
SPORT_FACTOR = 0.6                                   # football
TOURNAMENT_FACTOR = {"sr:tournament:2112": 0.5, "sr:tournament:1191": 0.5}
# qualifying legs -> (min, max) as fractions of the qualifying-odds product
BANDS = {n: (lo / 10000, hi / 10000) for n, lo, hi in [
    (2, 0, 300), (3, 0, 500), (4, 0, 800), (5, 500, 1200), (6, 700, 1600), (7, 700, 2000),
    (8, 1000, 2500), (9, 1000, 3000), (10, 1000, 3300), (11, 1500, 3500), (12, 1500, 3700),
    (13, 1500, 4000), (14, 1500, 4200), (15, 1500, 4500), (16, 2500, 5000), (17, 2500, 5500),
    (18, 3000, 6000), (19, 3000, 6500), (20, 3000, 7000), (21, 3500, 7500), (22, 3500, 8000),
    (23, 3500, 8500), (24, 4000, 9000), (25, 4000, 9500), (26, 4000, 10000), (27, 4500, 11000),
    (28, 4500, 12000), (29, 5000, 13000), (30, 5000, 16000), (31, 5000, 18000), (32, 5500, 19000),
    (33, 5500, 20000), (34, 6000, 21000), (35, 6000, 22000), (36, 6000, 23000), (37, 6500, 24000),
    (38, 6500, 25000), (39, 7000, 26000), (40, 7000, 27000), (41, 7000, 28000), (42, 7500, 29000),
    (43, 7500, 30000), (44, 8000, 30000), (45, 8000, 30000), (46, 8500, 30000), (47, 8500, 30000),
    (48, 9000, 30000), (49, 9000, 30000), (50, 10000, 30000)]}


def bonus_rate(legs):
    """Bonus rate for a slip; legs = [{"odds": float, "tournament": str|None}, ...].

    Assumes the slip-code's raw rate is above the cap, which held for every football slip tested
    (legs 1.20-1.60). Returns 0.0 when fewer than 2 legs qualify or more than 50 legs are on the slip."""
    if len(legs) > MAX_LEGS:
        return 0.0
    q = [g for g in legs if g["odds"] >= QUALIFYING_ODDS]
    band = BANDS.get(len(q))
    if not band:
        return 0.0
    factor = min([SPORT_FACTOR] + [TOURNAMENT_FACTOR[g["tournament"]] for g in q
                                   if g.get("tournament") in TOURNAMENT_FACTOR])
    lo, hi = band
    return max(lo, hi * factor)


def bonus_multiplier(legs):
    """Winning payout per unit stake divided by plain total odds: 1 + rate x (qualifying product / total)."""
    total = 1.0
    qual = 1.0
    for g in legs:
        total *= g["odds"]
        if g["odds"] >= QUALIFYING_ODDS:
            qual *= g["odds"]
    return 1.0 + bonus_rate(legs) * qual / total if total > 0 else 1.0
