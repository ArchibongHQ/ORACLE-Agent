# The universe gap, measured (2026-10-23, follow-up to `2026-10-23-gate.md` §5)

§5 recorded that `test_engine_and_verifier_pick_identically[normative]` is `xfail(strict=True)`
because the two sides do not price the same markets, and named the family list from
`ORACLE_METHOD.md`. This file replaces that memory with the frozen-artifact numbers and splits the
gap into the two questions it actually contains — one about **rules**, one about **coverage** —
because only the second is a universe problem.

Reproduce (artifacts are the frozen 2026-10-09 CLIs from `tools/test_ci_lock_20261009.py`):

```powershell
python .tmp\universe_gap.py        # reads .tmp/cilock/engine/method_2026-10-09.json
                                   #   + .tmp/cilock/verify_normative.json
```

## 1. The 65 verifier picks the engine cannot price are two different things

§5 attributed all 65 to "families absent from `contract/market_types.json`". Measured:

| bucket | picks | what it is |
|---|---|---|
| **Under legs** (`home/away O/U Under 1.5/2.5/3/3.5`, `O/U Under 2.5/3`, `1st/2nd half Under 1.5`, `Home O/U Under 0.5`) | **47** | **not a universe gap.** The engine prices the Over side and carries the Under as the de-vig partner (`book_as`), but Under legs are excluded from the board **by rule** (`census.under_leg_banned`, `gates_policy.is_under_goals`). The verifier ships them. |
| highest scoring half `hsh_*` | 8 | universe |
| clean sheet, 1st half (`cs_1h_h/a`) | 5 | universe |
| 1st half team totals (`1st half - home/away O/U … Over 0.5`) | 4 | universe |
| team scores both halves (`wbh_away`) | 1 | universe |

So **18 of 65** are a coverage gap and **47 of 65** are the Under-leg ban. Any convergence plan
that treats the 65 as one number would "fix" 47 picks by adding markets that already price, and
would not touch the rule that decides them.

That split is the decision the next slate has to make: **does the engine ship Under legs?** —
`ORACLE_METHOD.md` §8.1 says the normative universe does not; the verifier's `base_rows` does. Until
that is ruled, pick-set equality cannot converge, because one side is not trying to.

## 2. The market-mapping gap: 4415 rows, 70 SportyBet types, 12 families

`census.unmapped_market = 4415` on the frozen fixture; the 70 distinct types roll up cleanly:

| family | unmapped rows | what the engine would need |
|---|---|---|
| highest scoring half (`hsh_1h`, `hsh_2h`, `hsh_equal`, `hsh_*_1h/2h/eq`) | **1281** | compare half-grid totals: `argmax(tot(F), tot(S), eq)` |
| team scores both halves (`team_scores_both_halves_*`, `wbh_*`) | **484** | `P(F_i>0) · P(S_i>0)` per team |
| corner under rungs (`corners_{home,away}_under_{2.5…6.5}`) | **394** | corner grids already exist; these are the Under side of the corner ladders |
| clean sheet (`clean_sheet_home/away`) | **312** | `g[0, :]` / `g[:, 0]` — already available, no new math |
| `X or Over 2.5` No side (`home/away/draw_or_over25_no`) | **303** | `1 − (hsh-style union)` on the full grid |
| team totals under (`team_*_under25/35`) | **289** | Under side of team-total rows the engine already sums |
| BTTS by half (`fh_btts_yes`, `sh_btts_yes`) | **284** | `F[1:,1:]` / `S[1:,1:]` sums |
| 1st half clean sheet (`cs_1h_h/a`) | **284** | `F[0,:]` / `F[:,0]` |
| 1st half team totals (`fh_team_*_over05`) | **277** | row/column sums of the F grid |
| win to nil (`win_to_nil_home/away`) | **200** | `P(win) − P(win ∧ concede)` = `g[i>j ∧ j=0]` |
| 2nd half team totals (`team_*_2h_over_1_5`) | **164** | row/column sums of the S grid |
| both halves over 1.5 (`bh_over15_yes`) | **143** | `P(F≥2) · P(S≥2)` |
| | **4415** | |

None of the twelve needs a new model — every one is a sum over grids the engine already builds
(`g`, `F`, `S`, corner grids). The gap is **mapping and gating**, not probability theory, which is
why §5 could state that the shared core is exact on every market both sides price: **0 numeric
disagreements across 113 + 78 cross-priced picks**.

## 3. What landing it requires, in order

1. **Rule first.** Rule on the Under-leg ban (§1). If the engine keeps the ban, the 47 picks are an
   accepted, documented divergence and the normative xfail must say so in its reason string; if the
   ban goes, that is a board-composition change and goes through `docs/PROMOTION_CHECKLIST.md`
   (CLV/RPS bar, not a point comparison).
2. **Then the twelve families**, in the order above (highest-scoring-half alone is 29% of the rows).
   Each is: a row in `contract/market_types.json` (the 191-type list generated from
   `packages/engine/src/marketsV3/marketTypes.ts`), the same row in the engine's `_REF_ROWS` /
   `_NORM_ROWS` with its `fn`, and the verifier's rung. `tools/oracle_engine/test_method_params.py`
   and `tools/test_calibration_class_parity.py` already pin the id-level mirrors, so a half-landed
   family reds a test instead of drifting.
3. **Then delete the xfail.** `test_engine_and_verifier_pick_identically[normative]` is
   `strict=True`: the day the sets converge it XPASSes, the gate reds, and the marker comes off with
   the change. That is the tripwire; it is deliberately not a soft skip.

## 4. Why this is not in the gate-green commit

Adding a family changes which markets reach the board (`TOP39`, the seven slips, `gate_edge`), i.e.
it changes what ships — the same reason `fh_o05`'s recal class waited for a ruling (§8 of the gate
evidence). The measured inventory above is the input to that decision, and it is the part that can
be made irreversible today: the numbers, the split, and the reproduction command.

**Status: scoped and measured. Not landed: the Under-leg ruling and the twelve families.**
