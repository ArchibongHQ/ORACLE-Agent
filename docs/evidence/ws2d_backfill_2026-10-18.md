# WS2d backfill + WS10 selection backtest — 2026-10-18

**Status:** staging data restored; WS10 writer shipped; **auto-flip NOT approved** on this
sample. No live mode, market status or contract threshold changed.

## 1. Data recovered

The WS2d graded-history staging store was present in the PR-B worktree but not in
`main` (`.tmp/learning_staging/` is gitignored):

| Item | Value |
|---|---|
| Source | `wt-1016/.tmp/learning_staging/outcomes.jsonl` |
| Size | 15,300,433 bytes |
| Rows | 14,897 |
| Fixtures (`date, eventId`) | 541 |
| Dates | 2026-10-11 … 2026-10-15 |
| Settled | 14,869 (28 ungraded) |
| Method versions | 2026-10-11.1, 2026-10-12.4, 2026-10-14.1, 2026-10-14.2, 2026-10-15.1 |
| Staged state | `wt-1016/.tmp/learning_staging/method_state.json` (n_by_class R=5,889 / G=4,834 / C=321) |

Copied to `main/.tmp/learning_staging/{outcomes.jsonl,method_state.json}`. The legacy rows
carry `groups = {name: green|opposing|neutral}` and no `market_id`; the new backtest
normalises both this shape and the current `green_groups` / `opposing_groups` shape.

## 2. WS10 paired replay (rank_R vs two-objective)

Command:

```
python -m tools.settlement.selection_backtest \
  --outcomes .tmp/learning_staging/outcomes.jsonl \
  --state .tmp/learning_staging/method_state.json --write
```

| Metric | Value |
|---|---|
| Paired decisive fixtures (`n`) | **101** |
| Required `auto_flip_min_n` | 150 |
| Log-loss baseline | 0.677992 |
| Log-loss two-objective | 0.670613 |
| **Log-loss gain** | **+0.007379** (positive) |
| **ROI two-objective** | **−2.2574%** |
| ROI baseline | +0.1683% |
| Fixtures with an eligible pool | 187 |
| Two-objective declined | 72 |
| Picks that differ | 38 |
| Baseline rows marked `is_pick` | 53 |

**Verdict: `approved: false`.** Two floors fail: `n=101 < 150` and `roi=-2.26% < 0.0`.
The log-loss gain is positive, so this is not a “no signal” result; it is a small,
underpowered sample with negative flat-stake ROI. `selection.mode` therefore remains
`shadow` and the live board stays `rank_R`.

The block was merged ONLY into `.tmp/learning_staging/method_state.json`
(`selection_backtest`), keeping the staged recalibration/benter/h2h unchanged.

## 3. Promotion report

Command:

```
python -m tools.settlement.promotion_report \
  --store .tmp/learning_staging/outcomes.jsonl \
  --write-state .tmp/learning_staging/method_state.json --write-reliability
```

| Metric | Value |
|---|---|
| Outcome rows | 14,897 |
| Settled | 14,869 |
| Market keys with rows | 168 |
| Qualifying under `markets_promotion` | **1** |
| Reliability blocks written (n≥150) | 44 |

The single qualifying key is `Asian Handicap Away (+1)` (n=166, log-loss 0.611975 vs
0.615784, ROI +1.05%). It is a **legacy `type_key`, not a contract market family**;
`contract/method_params.json` has no `ah_*` market key to flip. All 69 WS9 shadow
families have `n=0` in this pre-WS9 dataset, so **no WS9 market is promotable yet**.
The reliability writer is available but its type-key ids will only line up with
`selection_score.reliability` once learning rows stamp the contract `market_id`.

## 4. What remains data-gated

* WS10 flip: needs **49 more paired decisive fixtures** with ROI ≥ 0 at the current
  thresholds, or a longer history. The nightly `fit_method_state` now writes
  `selection_backtest` automatically once the backfilled/live outcomes store grows.
* WS9 promotion: needs settled shadow rows for each family (`n ≥ 150`, log-loss below
  de-vigged fair, ROI ≥ 0). The 10-18 smoke created the candidates; settlement must
  accumulate them.
* Exact replay before 2026-10-17 is impossible: sidecar archiving starts then (PR #196);
  the replay tool refuses to pretend otherwise.

## 5. Repeatability (added 2026-10-18)

The producer is now in the repo: `tools/settlement/backfill_staging.py` (test:
`test_backfill_staging.py`). It grades every `method_<date>.json` with the same
`learning.build_rows` the nightly loop uses, upserts into `.tmp/learning_staging/outcomes.jsonl`
(idempotent on `(date, eventId, type_key)`) and refits `.tmp/learning_staging/method_state.json`:

```
python -m tools.settlement.backfill_staging --methods-dir .tmp/oracle_engine   --recorded-results <results.json> [--sidecar-results ...] [--gismo-results ...] [--dates ...]
```

Honest limits: this **re-grades stored candidates**, it does not re-run the engine, and exact
replay of any board before 2026-10-17 stays impossible (sidecar archiving only starts then;
`replay_board.py` refuses). The result sources the original 14,897-row run used are not recorded
in this note, so reproducing those exact rows needs the same results file; closing odds (CLV) are
read only if `--closing-dir` is given. The staged `market_reliability` block is not regenerated
(run `promotion_report --write-state ... --write-reliability` afterwards).
