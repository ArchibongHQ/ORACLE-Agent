# Opponent-Adjusted Team Ratings with Time Decay — Proposal

Status: **proposed, DISABLED by default**. This file is the entire normative
source for the ratings experiment. `docs/method/ORACLE_METHOD.md` is
deliberately untouched: nothing here is method until the enable gate (§6)
passes, at which point a method amendment promotes the formulas (not the other
way round).

Contract stub (already present, read — never edited by this proposal):

```json
"ratings": {"enabled": false, "halflife_days": 90, "cap_margin": 4, "prior_n": 4, "min_n": 50}
```

## 1. Goal

Season and Recent5 rates are raw scoring averages: they credit a team for
beating weak opponents the same as for beating strong ones, and they treat a
game from August the same as one from last week. The ratings are a second,
opponent- and time-aware opinion of the same two quantities (attack, defence)
that tilts — never replaces — those two families.

## 2. Time decay

Each settled result carries weight

```
w = 2^(-days_ago / halflife_days),   halflife_days = 90
```

`days_ago` is fractional days from the rating date (`asof`) to kickoff.
Played today weighs 1, one half-life ago weighs 0.5, two weigh 0.25.
Only results with kickoff at or before `asof` enter (settled only);
anything dated after `asof` is excluded, never imputed.

## 3. Margin cap

Single-game scorelines are capped to a goal margin of `±cap_margin` (`4`):

```
m = gf - ga
m > +4  →  (ga + 4, ga)      # 6-0 becomes 4-0
m < -4  →  (gf, gf + 4)      # 0-6 becomes 0-4
else    →  unchanged          # a margin exactly on the cap is untouched
```

The loser's goals are kept; the winner's are trimmed. One blowout cannot
dominate a team's rating.

## 4. Ratings in ratio space, with prior

Ratings live as **ratios to the league mean** (`1.0` = exactly average), so a
team changing leagues keeps a meaningful prior. For a fixture with league
per-team mean `mu`, the attack observation is `gf_capped / mu` and the defence
observation is `ga_capped / mu`.

Two passes over the usable fixtures:

```
pass 1 (raw):
  raw_attack[T]  = (Σ w·gf_c/mu + prior_n) / (Σ w + prior_n)
  raw_defence[T] = (Σ w·ga_c/mu + prior_n) / (Σ w + prior_n)

pass 2 (opponent-adjusted): each observation is divided by the opponent's
RAW ratio — scoring through a tight defence (raw < 1) counts more, conceding
to a strong attack counts less — then blended with the same prior:
  attack[T]  = (Σ w·(gf_c/mu)/raw_defence[opp]  + prior_n) / (Σ w + prior_n)
  defence[T] = (Σ w·(ga_c/mu)/raw_attack[opp]   + prior_n) / (Σ w + prior_n)
```

`prior_n = 4` pseudo-games at exactly league mean (ratio `1.0`): a new team
with no rated games has no row and reads `1.0` (identity); a team with one
game sits between its observation and `1.0`. The prior is strictly positive,
so no division by zero can occur (both implementations still guard).

## 5. Application to the families

Only when **all** of these hold — `ratings.enabled` true, the store holds at
least `min_n = 50` rated fixtures, and the side has a rating row — the Season
and Recent5 attack/defence rates are scaled **before** `lam_mult`:

```
Ah' = Ah · attack[home]      Dh' = Dh · defence[home]
Aa' = Aa · attack[away]      Da' = Da · defence[away]
```

Below `min_n` rated fixtures, for unrated sides, or with the flag off, the
families return their legacy outputs **bit-for-bit** (the adjustment returns
its inputs unchanged — not multiplied by `1.0` — so not even one ulp drifts).
No other family (xG, H2H, Table, Context), scorer, slip, staking, runtime, or
settlement code is touched.

## 6. Enable gate (measured at nightlies — numbers still TBD)

The flag flips to `true` only when a walk-forward evaluation, run nightly over
settled picks, shows **both**:

1. **Brier skill > 0** — the ratings-adjusted combined probability beats the
   legacy (no-ratings) probability on the same fixtures:
   `skill = 1 − Brier(adjusted) / Brier(legacy)`, computed walk-forward (each
   slate rated only from results settled before it), over a minimum settled
   sample to be fixed by the nightly harness.
2. **Underdog-plus bias < 2pts** — on settled single picks backing the
   less-likely side (pre-match de-vigged fair < 0.5), the mean calibration
   error `mean(p_vote − outcome)` stays within ±2 percentage points, i.e. the
   tilt must not buy its skill by systematically overweighting longshots.

Neither number has been measured yet: the store builder, the walk-forward
harness, and the nightly Brier/bias ledger do not exist in this change (which
adds only the math, its independent verifier mirror, and the gated hook).
This section records the bar; the nightlies record the evidence.

## 7. Verification contract

* Engine: `tools/oracle_engine/ratings.py` (+ `test_ratings.py`: decay math,
  cap, prior, `min_n` gate, disabled==legacy identity on 2+ fixtures).
* Verifier: `tools/oracle_verify/ratings_check.py` re-implements §2–§5 with
  zero engine imports; `check_store` recomputes a store from settled results,
  `check_adjusted` demands exact identity when disabled and factor-exactness
  when enabled.
* Regression: `tools/oracle_engine/test_reproduce_20261009.py` must stay
  exact — the flag defaults off, and the reference/normative runs pass no
  store, so the hook is a no-op on both profiles.
