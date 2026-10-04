# Owner rules O2 / O3 on the Python candidate path — 2026-10-04

Evidence for the PR that makes the owner mandatory overrides O1–O3 reachable on
`candidates.py::build_fixture`. Measured on the frozen 2026-10-02 golden replay
(224 fixtures, clock `2026-10-02T08:57:00Z`, `python -m tools.oracle_engine run
--analyst off`), because a claim about which rows ship is only worth what its
replay is worth.

## What was broken

`gate_owner_overrides` (`gates_policy.py`) reads `league_tier`, `fair_away` and
`method_tag` from a candidate's flags. `candidates.flags_for` supplied none of
them — it emitted `"fair_away": None` literally:

```python
f = {"heavy_superior": ..., "draw_admitted": ..., "lean_1x2_available": dqs >= 70,
     "high_stakes": high["high_stakes"], "high_stakes_reason": high["reason"],
     "fair_away": None}
```

Two distinct failures, both silent:

| Rule | Condition | State before |
|---|---|---|
| **O3** travelling favourite | `is_high_variance_league(league_tier)` and `fair_away >= 0.5` | `league_tier` absent ⇒ `is_high_variance_league(None)` is `False` for **every** candidate, and `fair_away is not None` was unsatisfiable. **Unreachable.** |
| **O2** derby deflator | high-stakes and Over/BTTS and `method_tag != "GOALS-RICH"` | `method_tag` absent ⇒ `None != "GOALS-RICH"` always ⇒ the exemption could never apply. **Over-fired.** |

O1 was already correctly scoped: `handicap_risk_veto_reason` only governs
`ah_home_minus15` / `ah_away_minus15`, and `flags_for` populated exactly those.
No change made to O1.

## Measured: golden replay, before and after

`candidateCensus.vetoedByCategory`, both runs on the same frozen capture:

| | O1 | O2 | O3 | pricedEligible | shipped |
|---|---|---|---|---|---|
| before | 29 | 10 | **absent** | 2696 | 4 |
| after | 29 | 10 | **10** | 2690 | 4 |

`boardCounts` is **unchanged**: 24 selected rows, 4 money rows, 20 Supported,
0 quarantined, ceiling 39 — in both runs. So O3 now withholds 10 candidates it
should have been withholding all along, and the shipped board does not move.

## Why O2's count did not move (and why that is not "the fix did nothing")

The tag is genuinely computed — it is not still coming back `None`:

| tag | all 224 fixtures | high-stakes (derby) fixtures |
|---|---|---|
| AVOID | 170 | 1 |
| LEAN | 17 | — |
| **GOALS-RICH** | **25** | **0** |
| LOW-CEILING | 12 | 4 |
| *(None)* | **0** | 0 |

`classify_fixture` returns a tag for every fixture. O2's count is unchanged
because **no derby fixture on this capture is GOALS-RICH** — 25 fixtures carry
that tag, none of them a derby. The condition is now evaluable; it evaluates to
"not exempt", which is what it did before by accident.

**Worth the owner's attention (not a code defect, not changed here).** The
derby deflator is applied to the goals environment *before* the tag is cut:
`env = goals_environment(inp) * HIGH_STAKES_ENV_DEFLATOR` on a high-stakes
fixture, and GOALS-RICH needs `env >= 2.7`. Cutting the environment by 20% is
what suppresses the very tag O2's exemption is keyed on, so
`GOALS-RICH ∩ high-stakes` is close to empty by construction — 0 of 5 on this
capture. As written, O2's GOALS-RICH exemption can essentially never fire. That
is a doctrine question about the rule text, so it is reported here rather than
changed.

## Also fixed

`gates_policy.py` gains `league_tier`, a port of the TS `leagueTier` table, so
both engines read the same competition tier. Unmapped competitions fall to 4
(last) rather than being guessed upward — the tier orders processing and sets bar
depth, it never excludes a fixture.

`candidates.py` computes the tag once per fixture and hoists the de-vigged 1X2
above the candidate loop so the owner rules, the tag and the pivot all share one
number instead of three derivations.

## Reverted deliberately

A candidate that never went through the method layer has no tag, and O2 still
vetoes it (`None != "GOALS-RICH"`). That is the fail-closed reading of the rule
as written and is left alone; `test_owner_rules_live.py` pins it so a future
change to that default is a visible decision rather than silent drift.

## Board quality, unchanged by this PR and still open

Every one of the 24 board rows on this capture is `over15`, and the 10 most recent
live-size runs the previous session measured were similarly concentrated. That is
the selection-policy problem this work was sequenced behind, and it is the reason
the Python engine is still on `shadow` rather than deciding the board. This PR
does not move it and does not claim to.