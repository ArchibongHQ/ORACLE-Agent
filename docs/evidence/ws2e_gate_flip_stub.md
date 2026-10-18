# WS2e gate-flip replay table — STUB (fill after the first archived sidecars exist)

**Status 2026-10-17: not produced.** The sidecars for 10-13, 10-14 and 10-15 were overwritten by later
scrapes (the hash in each `inputs_<date>.json` matches no surviving file), so an exact A/B replay of those
days is impossible. Re-scraping the past is not allowed: gismo "last matches" documents now contain the
later results (look-ahead leakage).

Since this PR, every live pipeline run keeps `.tmp/fixtures/archive/sportybet_<date>.json.gz` + `.sha256`
(`archiveSidecar`, `packages/runtime/src/engineSeam.ts`), and `learning_health_check` warns when a day is
missing. From the first archived day onward the table below is one command per cell.

## Commands (PowerShell, in a worktree; the live `.tmp/` is read-only input)

```
# copy the day's inputs + archive from the live .tmp/ into the worktree's .tmp/ first (read-only copy)
py -3 -X utf8 tools/replay_board.py --date 2026-10-18 --arm A
py -3 -X utf8 tools/replay_board.py --date 2026-10-18 --arm B --state .tmp/learning_staging/method_state.json
```

Arm A = shipped behaviour (gate `p_vote`). Arm B = staged `method_state.json` with `ev_gate_flip_approved`
forced true IN MEMORY only. Analyst is off in both arms so they are comparable. Each command prints one row:
`| date | arm | picks | legs per slip | stake % total | ev_gate_source_used | verifier parity |`.

## Table to paste (one pair of rows per archived date)

| date | arm | picks | legs per slip | stake % total | ev_gate_source_used | verifier parity |
|---|---|---|---|---|---|---|
| | A | | | | | |
| | B | | | | | |

## What is already known (proxy, NOT an exact replay)

From PR #193: replaying the stored pick rows of 10-12…10-15 against the staged Benter fit (α −0.138)
leaves **0** picks with EV ≥ 0 on every date, i.e. flipping the gate would empty the board. That used the
recorded pick rows, not a re-run of the engine, so treat it as an indication only.

**Do not set `ev_gate_flip_approved: true` on the strength of this stub.** Owner approval comes after the
real table above exists and shows a board worth keeping.
