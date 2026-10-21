# Audit — evidence-only engine and Under 3.5 / Under 4.5 policy (2026-10-21)

## Scope

This audit covers the new Python evidence path:

- `tools/oracle_engine/evidence_engine.py`
- `tools/oracle_engine/test_evidence_engine.py`
- `tools/oracle_engine/__main__.py` — `evidence` subcommand dispatch
- `tools/oracle_engine/run.py` — `--engine evidence` dispatch only

It does **not** cover the older uncommitted 59-file TS/Python work. That set
remains unstaged and is not part of this commit.

## Owner decisions applied

| Question | Decision |
|---|---|
| Does the “stats project >2–3 goals → no Under” rule apply to Under 3.5? | **No — Under 4.5 only.** Under 3.5 remains governed by positive EV and its noise floor. This preserves Stuttgart Under 3.5 on the reference 9-leg slip. |
| What is “strong stats-backed evidence” for Under 4.5? | Independent two-sided non-mirrored real xG, positive EV, a gap that clears the noise floor, and no opposing family. `n >= 3` is not required because the sidecar’s xG blocks omit `n`. |
| Expected-goals gate | Allow when match expected total `<= 2.5`, **or** league total `<= 2.6`, **or** a cup final; never above a hard cap of `3.0`. |
| Cup context | **Cup finals only** may lift the 2.5 match threshold. Ordinary cup matches still need `<= 2.5`. |
| Where may U4.5 appear? | Value board and evidence-only when the gates pass; never in `evidenceNoUnders`; rejected rows stay visible in analysis. |
| TS/legacy scope | Python evidence engine only for this change. The prior TS `underBan` work stays uncommitted and untouched. |
| Al Nassr Under 4.5 | It fails the gate. Al Nassr is not removed: its best remaining goals candidate is **Under 3.5**, which stays in `goalsCandidates` and the analysis. It is not booked in the strict 9/8 slips because its xG is one-sided/proxy. |

## Reference replay

Command:

```powershell
python -m tools.oracle_engine evidence --date 2026-10-20 `
  --sidecar .tmp/fixtures/archive/sportybet_2026-10-20.json.gz `
  --now "2026-10-20T09:53:35.322Z" `
  --out .tmp/oracle_engine/review_2026-10-20_evidence --json
```

Exact result:

- Evidence-only: **9 legs**, model odds **30.499923957991484**
- No-Unders: **8 legs**, model odds **17.3295022488588**
- Value board: **23 legs**
- Fixtures: `158`
- Value-bet fixtures: `23`
- Goals-candidate fixtures: `134`
- Admitted rows: `341`
- Bookable rows: `46`

The evidence-only legs are:

1. Gillingham — Home Over 0.5 @ 1.42
2. Rotherham — Away Over 0.5 @ 1.38
3. Cheltenham — Home Over 0.5 @ 1.34
4. Stuttgart — Under 3.5 @ 1.76
5. York — Away Over 0.5 @ 1.43
6. Chesterfield — Away Over 0.5 @ 1.47
7. Rochdale — Home Over 0.5 @ 1.30
8. Liverpool — BTTS Yes @ 1.61
9. Luton — BTTS Yes @ 1.50

The no-Unders slip is the same list minus Stuttgart Under 3.5.

The dispatch path was also checked:

```powershell
python -m tools.oracle_engine run --engine evidence --date 2026-10-20 `
  --sidecar .tmp/fixtures/archive/sportybet_2026-10-20.json.gz `
  --now "2026-10-20T09:53:35.322Z" `
  --out .tmp/oracle_engine/review_2026-10-20_evidence_run
```

It printed `evidence-only 9 legs @ 30.50; no-unders 8 legs @ 17.33; value board
23 legs`, and the JSON totals were exact.

## Under 4.5 gate details

`DEFAULT_PARAMS`:

```python
under45Ships = True
under45RequiresIndependentXg = True
under45MaxExpectedGoals = 3.0
under45LowScoringTotal = 2.5
under45LowLeagueTotal = 2.6
under45AllowCup = True
```

A U4.5 row is bookable only when all of these hold:

1. It passes the normal admission tests (positive edge, positive EV, model noise
   floor, allowed market, price/probability minimums).
2. Its xG is independent and two-sided; mirrored/proxy xG is not enough.
3. The fixture’s expected total is at or below `3.0`.
4. At least one low-scoring context is true: match expected `<= 2.5`, league
   total `<= 2.6`, or a cup final.

Rejected U4.5 rows remain in `analysis` and `rejections` with explicit reasons
such as `under45_requires_independent_xg` and `under45_not_low_scoring`.

## Al Nassr

Al Nassr v Neom, Saudi Pro League:

- Expected total: `2.5223`
- xG: one-sided `google_ai` (proxy; not independent)
- U4.5: admitted for visibility, **not bookable**
- Reasons: `insufficient_independent_evidence`,
  `under45_requires_independent_xg`, `under45_not_low_scoring`
- Best remaining goals candidate: **Under 3.5**, `p = 0.7405289843466347`,
  `EV = 0.19225166479808187`, support `1/1`
- Classification: `GOALS_CANDIDATE_NO_VALUE`

The fixture is therefore not removed from the selections/candidate list; it is
simply not booked on U4.5. The older full-slip file
`.tmp/analysis/book_picks.json` also used Al Nassr Under 3.5, so this replacement
is consistent with that history.

## Under 3.5 on goal-rich fixtures

Stuttgart’s UCL Under 3.5 remains the reference leg:

- Expected total: `3.14`
- Independent understat xG
- Gap `0.312` against the UCL `0.30` noise floor
- `goalRich: true` on the slip leg

A goal-rich league is a candidate label, not an automatic Under veto. Under 3.5
must still clear its noise floor and pay positive EV.

## Verification

- `python -m compileall -q tools/oracle_engine` — clean.
- `python -m pytest tools/oracle_engine/test_evidence_engine.py -q` — **22
  passed in ~28s**.
- Direct evidence CLI — exact 9/8 replay above.
- `run --engine evidence` dispatch — exact 9/8 replay above.

## Known limitations and uncommitted work

- The fotmob/understat xG blocks in the sidecar omit `n`. They count as
  independent evidence flags but are not blended into the lambda; the output
  marks `modelUsed: false`. This is the same behavior as the reference card and
  is stated in the report.
- The full Python suite is **not green**: 14 failures remain in older/legacy
  tests (`test_directive_select.py`, `test_manifest.py`,
  `test_method_amendments_17.py`, `test_method_amendments_18.py`,
  `test_reproduce_20261009.py`, `test_two_objective_choice.py`,
  `test_under_env_23_15.py`). They are outside this evidence engine.
- The prior 59-file uncommitted set is **not committed**. Its
  `packages/engine/src/safety/underBan.ts` imposes a global Under ban, and
  `tools/oracle_engine/directive_select.py` bans U3.5/U4.5 on goal-rich
  fixtures; both conflict with the owner policy above.
- `pnpm biome ci .` is not green on the prior set: 12 errors / 108 warnings /
  122 infos across 634 files, including an import-order error in
  `packages/runtime/src/top39Pipeline.ts`. The Python evidence files are not the
  cause.
- The TS/legacy `underBan` path is intentionally unchanged in this commit.
