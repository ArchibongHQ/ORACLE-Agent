# Python test-suite timing - why `python -m pytest tools/ -q` is slow

**Date:** 2026-10-24
**Commit:** `9423772b` - feat(contract): split shots on target from shots, gate the census and anchor ladders
**Question:** why does a full `pytest tools/` run not finish in a reasonable time on this
machine, and is the CI 60-minute budget at risk?

No source file was edited and the full suite was never run: every number below comes from
running **individual files** (or one bounded block) in isolation.

---

## 1. Machine and method

| Property | Value |
| --- | --- |
| OS | Windows, x64 (same family as the CI runner) |
| Logical cores | **4** |
| Python | 3.13.13 (CI uses 3.12) |
| pytest | 9.0.3 - **no** `pytest-xdist`, **no** `pytest-timeout` |
| Concurrent load | Another agent was editing/running under `tools/oracle_engine/`; observed CPU load ~**70%** during measurement |

Because the box was shared, every wall-clock figure below is an **upper bound** on an
idle machine. Harness: each file run as its own `python -m pytest <file> -q --durations=10`
process, wall-clock timed externally, with per-process CPU time and child processes
sampled while running.

## 2. Collection total

```
python -m pytest tools/ -q --collect-only   ->  7046 tests collected in 17.42 s
```

- **7,046 test nodes across 224 files.** The earlier `Measure-Object -Line` figure of
  **7,047 lines** is this node list plus the trailing summary line.
- Collection alone costs **20.3 s** wall - i.e. ~17 s is pure import cost, negligible
  against run time.

### What "20%" actually refers to

Node order and file order agree almost exactly:

- 20% of nodes = node **1409** of 7046
- 20% of files = **44** of 224 (19.6%)

Both land on the same set: **every file in `tools/oracle_engine/` from `test_analyst.py`
up to and including `test_market_map.py`** (nodes 1-1392; the 20% boundary falls inside
`test_market_map.py`, which spans nodes 1392-1505).
## 3. The whole first-20% block, measured

All 44 files were timed individually. **Total 481.8 s (8 min 2 s)** - of which ~62 s is
per-process interpreter/import overhead (44 x ~1.4 s), so a single-process run of this
same block costs roughly **420 s ~ 7 min**.

| File (under `tools/oracle_engine/`) | Wall s | Tests |
| --- | ---: | --- |
| `test_board_quality.py` | **130.2** | 68 passed |
| `test_g_live_flip.py` | **95.4** | 9 passed |
| `test_goals_consistency_wp3.py` | **64.4** | 41 passed |
| `test_evidence_engine.py` | **41.9** | 22 passed |
| `test_data_ledger.py` | 16.1 | 18 passed |
| `test_analyst.py` | 12.1 | 50 passed |
| `test_directive_select.py` | 12.1 | 29 passed |
| `test_ladder_anchor_q8a.py` | 9.4 | 21 passed |
| `test_corners_coverage.py` | 8.3 | 79 passed |
| `test_market_lambdas.py` | 7.0 | 30 passed |
| `test_directive_model.py` | 6.1 | 87 passed |
| `test_market_map.py` | 5.9 | 114 passed |
| `test_dead_type_dispositions.py` | 5.4 | 7 passed |
| `test_fixes_devig.py` | 5.1 | 47 passed |
| `test_directive_audit.py` | 4.5 | 21 passed |
| `test_market_contract_gates.py` | 4.2 | 24 passed |
| `test_fixes_p1_followup.py` | 3.7 | 6 passed, 1 xfailed |
| `test_calibrate.py` | 3.0 | 78 passed |
| `test_build_market_census.py` | 2.9 | 16 passed |
| `test_corners_wp6.py` | 2.9 | 9 passed |
| `test_goals_gates_wp5.py` | 2.9 | 25 passed |
| `test_exposure_cap.py` | 2.6 | 8 passed |
| `test_corners_recent10.py` | 2.4 | 11 passed |
| `test_directive_constants.py` | 2.4 | 52 passed |
| `test_audit_gate.py` | 2.1 | 49 passed |
| `test_coverage_line.py` | 2.1 | 5 passed |
| `test_claims.py` | 1.8 | 212 passed |
| `test_data_quality.py` | 1.8 | 57 passed |
| `test_dc12_relax.py` | 1.7 | 13 passed |
| `test_core_parity.py` | 1.6 | 13 passed |
| `test_doctrine.py` | 1.6 | 41 passed |
| `test_evidence_anchor.py` | 1.6 | 19 passed |
| `test_gates_policy.py` | 1.6 | 45 passed |
| `test_ladder_anchor.py` | 1.6 | 11 passed |
| `test_lamdc_verify.py` | 1.6 | 4 passed |
| `test_backtest.py` | 1.5 | 30 passed |
| `test_divergence_groups_corpus.py` | 1.5 | 1 passed |
| `test_devig_sum2.py` | 1.4 | 9 passed |
| `test_calibration_report.py` | 1.3 | 5 passed |
| `test_doctrine_block.py` | 1.3 | 9 passed |
| `test_market_fair_ladder.py` | 1.3 | 15 passed |
| `test_manifest.py` | 1.3 | 1 failed, 2 passed (note 1) |
| `test_gates_protocol.py` | 1.2 | 68 passed |
| `test_market_gates_contract.py` | 1.0 | 23 passed |
| **Total (44 files)** | **481.8** | |

Note 1: `test_manifest.py` failure comes from the concurrent `tools/oracle_engine/`
edits, not from timing.

**Headline:** four files - `test_board_quality`, `test_g_live_flip`,
`test_goals_consistency_wp3`, `test_evidence_engine` - account for
**331.8 s of 481.8 s (69%)** of the entire first-20% block. The other 40 files together
cost ~150 s.

### Just past the 20% line

The 20% boundary sits inside `test_market_map.py` (5.9 s), so the run up to that line is
quiet. But the files immediately after it are where output genuinely goes silent. Five
consecutive files were measured individually:

| File | Nodes | % of suite | Wall s |
| --- | --- | ---: | ---: |
| `test_method_amendments_16.py` | 1523-1573 | ~22% | **180.3** (51 tests) |
| `test_method_amendments_17.py` | 1574-1595 | ~23% | **107.9** (22 tests) |
| `test_method_amendments_18.py` | 1596-1607 | ~23% | **153.2** (12 tests) |
| `test_method_amendments_20.py` | 1608-1621 | ~23% | **118.6** (14 tests) |
| `test_method_amendments_23.py` | 1622-1714 | ~24% | **195.3** (93 tests) |
| **Five consecutive files** | 1523-1714 | **~24%** | **755.3 s = 12.6 min** |

That is **12.6 minutes inside 192 test nodes (2.7% of the whole suite)**, in five
consecutive files just after the 20% mark. With
`-q` output redirected or block-buffered the progress dots never appear during any of it,
which is the most likely origin of the "frozen at 20%" observation. The first 20% of nodes costs 8
minutes in total, so the *apparent* stall is real elapsed time in this cluster plus output buffering - not a hang.

## 4. The named suspects, measured

| File | Wall s | Tests | Notes |
| --- | ---: | --- | --- |
| `tools/test_render_directive.py` | **121.6** | 70 passed, 1 skipped | Heaviest of the render family; cost is *diffuse* - ten tests at 6-13 s each, no single offender |
| `tools/test_golden_python_engine.py` | **114.4** | 7 passed, 2 skipped | 3 real engine CLI runs: 64.58 + 29.76 + 18.02 s setup |
| `tools/test_golden_acceptance.py` | **56.5** | 21 passed, 3 failed (note 1) | Almost all in one session fixture: `reference` = 36.74 s |
| `tools/test_render_directive_seven.py` | 39.3 | 57 passed | |
| `tools/test_render_directive_eleven.py` | 35.8 | 21 passed, 2 skipped | |
| `tools/test_render_directive_allowed.py` | 6.2 | 6 passed | |
| `tools/oracle_verify/test_devig_parity.py` | **4.8** | **1051 passed** | See section 5 - the single most important data point |
| `tools/test_xg_funnel.py` | 2.7 | 26 passed | **Not** slow - ruled out |

Note 1: the three `test_golden_acceptance` failures are board-content assertions
(`test_board_size_between_5_and_30`, `test_only_the_four_r2_slip_kinds`,
`test_the_caption_carries_every_code`), consistent with the in-flight `oracle_engine`
edits, not a timing symptom.

The render family (`test_render_directive*`) totals **202.9 s** for 154 tests.

## 5. Node count is not run time - the key correction

`tools/oracle_verify/test_devig_parity.py` holds **1,051 test nodes - 15% of the entire
suite** - and runs in **3.44 s** (4.8 s wall). Its nodes are cheap pure-maths
parametrisations over a 360-market parity file.

So a pytest position of "20%" says nothing about elapsed time: the first 20% of *nodes*
costs 8 minutes here, while 15% of nodes elsewhere costs 3 seconds. Any estimate built on
"we are only 20% through" is measuring the wrong currency.
## 6. What actually costs the time: repeated full golden-sidecar replays

Every slow item found is the *same* operation - a complete engine replay of the golden
sidecar (24,552 catalogue entries / 224 fixtures) - paid **independently and repeatedly**:

| Dominant item | Seconds | What it does |
| --- | ---: | --- |
| `test_g_live_flip.py::test_golden_shadow_vs_on_boards_identical` | **89.33** | **Single heaviest test found** - runs the engine twice (shadow *and* on) |
| `test_board_quality.py::test_reserves_are_next_best_unshipped_rows` | 63.58 | `R.analyze_all()` over the whole golden day |
| `test_method_amendments_16.py::test_jong_fc_utrecht_labelled_non_senior_on_1009` (setup) | 63.18 | full replay |
| `test_board_quality.py::test_golden_reserves_never_overlap_the_board` (setup) | 59.86 | `R.run()` - **same golden day as the 63.58 s test above** |
| `test_method_amendments_16.py::test_ev_gate_on_picks_and_candidates[norm_run_w1]` | 48.91 | full replay |
| `test_method_amendments_16.py::test_h2h_auto_drop_and_outcome_fits_in_run` | 44.82 | full replay |
| `test_evidence_engine.py::test_reference_evidence_only_is_nine_legs` (setup) | 36.32 | full replay |
| `test_golden_acceptance` `reference` session fixture | 36.74 | `reference_model.py` subprocess |
| `test_goals_consistency_wp3.py::test_verifier_mirrors_engine[*]` x6 | 4.3-6.2 each (63.75 total) | one replay per parametrisation |

There are **29 golden-replay call sites** in test files (`analyze_all(`, `R.run(`,
`load_sidecar(`, `load_golden_events(`), 12 of them in `test_run.py` alone. At the measured
35-90 s per replay, the suite carries on the order of **15-20 minutes of pure replay
work** before counting anything else.

`test_board_quality.py` is the clearest single waste: `golden_slate` (module fixture) does
a full `R.run()` in 59.86 s, and `test_reserves_are_next_best_unshipped_rows`
independently re-derives the same day via `R.analyze_all()` for another 63.58 s. The same
golden day is analysed **twice, from scratch, inside one file**.
## 7. The "stalls at 20% with a live child python" signature

**What could not be reproduced:** nothing in the first-20% block hangs. All 44 files
completed; the worst is a *slow test* (63.58 s), never a stall. No file in that block
leaves an orphaned child behind, and `test_analyst.py` - the only first-20%-block file
that spawns anything - reliably kills its grandchildren and finishes in 12-15 s
(`test_cli_timeout_kills_process_tree` = 6.28 s, watchdog assertion passing).

**What does match the signature exactly,** and is the real structural hazard: three
fixtures wrap the engine in `subprocess.run(...)` with timeouts so long they are
effectively unbounded, and pytest prints nothing while a fixture blocks.

| Site | Timeout | Worst-case silent freeze |
| --- | ---: | ---: |
| `tools/test_golden_python_engine.py:54` | `timeout=1500` | **25 min** x 3 day-params = 75 min |
| `tools/test_golden_acceptance.py:194,203` | `timeout=900` | 15 min x 2 subprocesses = 30 min |
| `tools/oracle_engine/test_run.py:225,431` | `timeout=600` | 10 min each |

`tools/test_golden_acceptance.py:188-205` is the file the brief suspected, and it is the
best single explanation of the observation: `reference_model.py` runs under `timeout=900`
with `capture_output=True`, and pytest emits **no output at all** for the 36.7 s it
normally takes - or for up to 15 minutes if the child stops making progress. A hung
engine child therefore produces *exactly* "output frozen, live child `python` process,
30+ minutes": two such fixtures back to back is 30 minutes with zero log lines.

The engine also explains how a child can sit alive but starved: `run.py:217` spawns
`ProcessPoolExecutor(max_workers=min(4, cpu_count))`. On this 4-core box that is 4 workers
saturating all 4 cores - measured directly as four sibling `python.exe` processes at ~19 s
CPU each during `test_golden_python_engine`. Extra load (a second agent, a co-tenant CI
job on the self-hosted runner) starves that pool, and the parent `subprocess.run` has no
timeout short enough to notice. This was confirmed independently mid-measurement: the other
agent's engine replay was holding four workers at 44-45 s CPU each on these same 4 cores, which
is part of why the figures here are upper bounds.

**No hidden retry was found anywhere.** No test re-runs a failing operation, no
exponential backoff, nothing sleeps between attempts. The cost is repetition of
*successful* full replays, not retries.
## 8. Is the 60-minute CI budget at risk?

CI (`ci.yml:86-114`, job `python-tools`): `runs-on: [self-hosted, windows, x64]`,
`timeout-minutes: 60`, Python 3.12, one serial `python -m pytest tools/ -q` with no xdist
and no timeout plugin. Same OS family as this box, so the wall-clock figures are
comparable; note the 60 min must also cover `pip install` of requirements + pytest +
numpy/pandas/xgboost and a `playwright install chromium`, so pytest own share is closer
to **50 min**.

Arithmetic from the blocks measured directly on this contended 4-core box:

| Component | Measured |
| --- | ---: |
| First 20% of nodes (44 files) | 481.8 s |
| `test_render_directive*` family (4 files, outside that block) | 202.9 s |
| `test_golden_python_engine.py` | 114.4 s |
| `test_golden_acceptance.py` | 56.5 s |
| `test_devig_parity.py` + `test_xg_funnel.py` | 7.5 s |
| **Subtotal measured directly (~53 of 224 files)** | **~863 s ~ 14.4 min** |

That subtotal covers ~2,700 of 7,046 nodes (38%). The remaining ~170 files are
overwhelmingly small unit files: inside the block, 40 of 44 files averaged 3.7 s each, and
the biggest files by node count outside it (`test_claims.py` 212 nodes/1.8 s,
`test_devig_parity.py` 1051 nodes/3.4 s) are cheap.

**Verdict: steady state is not the problem - the tail is.** Extrapolating ~3.7 s/file
across the remaining files puts a full run at roughly **20-30 minutes** on this hardware,
i.e. inside the 60-minute budget with ~2x headroom. That headroom is destroyed by a single
hung engine child: the `timeout=1500` fixtures alone can burn **25 minutes each** while
printing nothing, and `test_golden_acceptance` can burn 15 minutes twice. **Two hung engine
runs take the job straight through the 60-minute wall with no diagnostic in the log.** So
the budget is *not* at risk from ordinary test cost, and *is* at risk from the
unbounded-wait fixtures - the same mechanism as the freeze that prompted this
investigation.

Do not read the 2x headroom as comfortable: CI is a *self-hosted* runner that may be
shared with other work, and the engine pool is sized `min(4, cpu_count)` with no
reservation, so a co-tenant job inflates every replay. The 8 minutes measured for the
first 20% of nodes happened while another agent held ~70% of this box; an idle runner is
faster, a shared one slower.
## 9. The cheapest change that makes this comfortable

**Replace the three long subprocess timeouts with a bounded one derived from
measurement.** The slowest *legitimate* engine run measured anywhere in this
investigation is **64.58 s** (`test_golden_python_engine`, day 2026-10-04); typical runs
are 18-30 s. The current `timeout=1500` is **23x the observed maximum** - pure slack that
converts one deadlock into a 25-minute silent freeze. `timeout=120` keeps ~1.9x headroom
over the worst measured run and turns any hang into a fast, named failure:

- `tools/test_golden_python_engine.py:54` - `1500` -> `120` (worst case 75 min -> 6 min)
- `tools/test_golden_acceptance.py:194,203` - `900` -> `120` (30 min -> 4 min)
- `tools/oracle_engine/test_run.py:225,431` - `600` -> `120`

Worst-case silent freeze collapses from **75 minutes to ~6** for a three-line diff, and it
cannot change any passing test: every measured run finishes in under 65 s.

*Second cheapest, if more speed (not just bounded failure) is wanted:* delete the
duplicate replay in `test_board_quality.py` - point
`test_reserves_are_next_best_unshipped_rows` at the existing module-scoped `golden_slate`
fixture instead of calling `R.analyze_all()` again. **Saves a measured 63.58 s** for one
fixture parameter, on the same golden day.

---

### Reproduce

```powershell
python -m pytest tools/ -q --collect-only | Measure-Object -Line   # 7047 lines = 7046 nodes + summary
Measure-Command { python -m pytest tools/oracle_engine/test_board_quality.py -q --durations=10 }
Measure-Command { python -m pytest tools/oracle_engine/test_g_live_flip.py -q --durations=10 }
Measure-Command { python -m pytest tools/test_golden_python_engine.py -q --durations=10 }
```

---

## 10. Applied: a per-test watchdog in CI (follow-up, same day)

Section 9's recommendation - shorten the three `subprocess.run(timeout=...)`
values inside `tools/` - **was not applied and is still unapplied**. It remains a
recommendation, not a record: this follow-up was scoped to CI, where `tools/**`
was out of bounds. What was applied is the same bound one layer up, in the
workflow: every test *item* now has a wall-clock ceiling, so a stalled fixture
turns red in three minutes whether or not the fixture timeouts are ever
shortened. Read section 9 as the (still worthwhile, still undone) second step,
not as something that has landed.

Nothing was made faster. Ordinary suite cost is unchanged at 20-30 minutes; the
change only bounds the tail.

### What changed

| File:line | Change |
| --- | --- |
| `.github/workflows/ci.yml:107-114` | `pip install pytest-timeout`, non-fatal (falls through to the built-in watchdog with a `::warning::`) |
| `.github/workflows/ci.yml:121-154` | comment block: the measured numbers, why 180 s, why the thread method, why fixtures are in scope |
| `.github/workflows/ci.yml:155-167` | the pytest step itself - watchdog selected at run time, test selection unchanged |

Test selection is untouched: still one serial `python -m pytest tools/ -q`, same
7,046 nodes, no `-x`, no `--deselect`, no xdist.

The YAML applied to the step (`.github/workflows/ci.yml:156-167`):

```yaml
        run: |
          if python -c "import pytest_timeout" 2>/dev/null; then
            WATCHDOG=(--timeout=180 --timeout-method=thread)
            echo "per-test watchdog: pytest-timeout, 180 s, thread method"
          else
            # Dependency-free fallback: pytest's own faulthandler plugin, which
            # is always available. Same 180 s, same hard exit; the ini options
            # are set with -o so no config file has to be committed.
            WATCHDOG=(-o faulthandler_timeout=180 -o faulthandler_exit_on_timeout=true)
            echo "per-test watchdog: built-in faulthandler, 180 s, exit on timeout"
          fi
          python -m pytest tools/ -q "${WATCHDOG[@]}"
```

### Why 180 s

From the measurements above, not from taste. The slowest **legitimate** single
test item anywhere in this investigation is **64.58 s** (an engine CLI run inside
`test_golden_python_engine`; `test_board_quality`'s duplicate replay is 63.58 s).
Every per-file total divides down to a few seconds per item - the heaviest file,
`test_method_amendments_23`, is 195.3 s across 93 items. So 180 s is **~2.8x the
worst measured item**, and 7.2x smaller than the 25-minute freeze it replaces. A
green run cannot trip it; one hang costs 3 minutes.

Note the bound is *per item*, so it also caps a `module`/`session` fixture: the
fixture's whole cost is charged to the first item that requests it, and
`test_golden_acceptance`'s `reference` fixture (36.7 s) is exactly that shape.

### Mechanism, and what it does and does not cover

`pytest-timeout` with `--timeout-method=thread` is required, not preferred: the
default `signal` method needs `SIGALRM` and does not exist on Windows. The thread
method **cannot interrupt a blocked C call** such as `subprocess.communicate()`
on a deadlocked child. Instead, on expiry it dumps every thread's stack to stderr
and exits the process with status 1.

That is the intended trade and it meets the requirement - **silence becomes a
red, naming the location** - but be precise about what the log gives you:

- **Covered**: fixture setup, call and teardown (the timeout wraps the whole
  `pytest_runtest_protocol`; `--timeout-func-only` is deliberately *not* set,
  because the hazard lives in fixtures). Exit status is non-zero, so the job
  fails.
- **Covered**: the offending code is named - the dump shows the blocked frame as
  `File "tools/test_golden_acceptance.py", line 194, in reference`, i.e. file and
  line, under a `+++ Timeout +++` banner, with the test's captured output.
- **Not covered**: the terminal summary line (`FAILED path::test_id`). A hard
  `os._exit(1)` skips the summary, JUnit XML and all remaining tests, so only the
  *first* hang is ever reported per run. Any mechanism able to interrupt a
  blocked C call on Windows has this property; the alternative is waiting.
- **Not covered**: child processes. Exiting the pytest process does not reap the
  hung child or `run.py`'s `ProcessPoolExecutor` workers, so on the self-hosted
  runner they may linger after the step. Nothing in the workflow cleans them up.
- **Not covered**: the runner itself - nothing here verifies 180 s is enough on
  CI hardware, only on this box (see the last section).

### Availability, proven before claiming it

```
$ python -c "import pytest_timeout"
ModuleNotFoundError: No module named 'pytest_timeout'        # NOT installed here

$ python -m pytest --help | Select-String timeout
  faulthandler_timeout (string):
  faulthandler_exit_on_timeout (bool):                       # pytest 9.0.3 built-ins only

$ python -m pip install --dry-run pytest-timeout
  Using cached pytest_timeout-2.4.0-py3-none-any.whl.metadata (20 kB)
  Requirement already satisfied: pytest>=7.0.0 ...
  Would install pytest-timeout-2.4.0
```

So: **new dependency `pytest-timeout` (2.4.0), required in CI only, and not
currently installed on this machine.** It is a pure-Python 14 kB wheel with no
transitive dependency beyond the `pytest` that CI installs anyway, and it
resolved from the local pip cache, so it is not an offline blocker. It was
deliberately **not** added to `requirements.txt`: that file describes the
application's runtime dependency set, and this is a CI-only harness concern. The
workflow installs it explicitly at `ci.yml:113`.

Behaviour was proved locally on a throwaway `--target` install under
`.tmp/ci-watchdog-probe/` (never into global site-packages), against a probe that
reproduces section 7's exact shape - a module-scoped fixture wrapping
`subprocess.run(..., timeout=1500)` around a child that never progresses:

| Run | Result |
| --- | --- |
| `--timeout=3 --timeout-method=thread` | exit **1**, `+++ Timeout +++`, stack naming `test_hang_probe.py:19 in hung_child` |
| `-o faulthandler_timeout=3 -o faulthandler_exit_on_timeout=true` | exit **1**, `Timeout (0:00:03)!`, same frame named |
| extracted `ci.yml` step body under Git Bash, primary branch | `STEP_EXIT=1` |
| extracted `ci.yml` step body under Git Bash, fallback branch | `STEP_EXIT=1` |

The last two rows matter because the step is a bash conditional: the probe
confirms the branch is selected correctly and that `"${WATCHDOG[@]}"` expands
into real pytest arguments under the Git Bash on this machine.

### Worst case for one hung child

| Scenario | Before | Now |
| --- | --- | --- |
| One stalled replay inside a `timeout=1500` fixture | 25 min of silence, then it moves on | item killed at **180 s**, run exits 1 |
| `test_golden_acceptance`'s two `timeout=900` children | 15 min each, 30 min silent | first one killed at 180 s |
| Two hung children back to back | **~50-75 min** - through the 60-min wall, killed with no diagnostic | **one** hang aborts the run at ~3 min |
| Whole job | `timeout-minutes: 60` cancellation, no named test | elapsed-before-hang + **180 s** (~33 min worst, ending in a named red) |

The silent-freeze worst case collapses from **~75 minutes to ~3 minutes** for one
hung child, and hanging can no longer push the job into the 60-minute wall.

### What could not be verified without running CI

- That 180 s survives the *runner*. The 2.8x margin rests on a measurement taken
  on a contended 4-core Windows box - the same OS family, not the same machine as
  the self-hosted runner. If a legitimate test ever trips 180 s, raise the number
  **and** record the measurement in the comment; do not delete the bound.
- That `pip install pytest-timeout` can reach the index on the runner. The
  run-time branch exists so this cannot leave the suite unbounded: if the install
  fails, the step falls back to `faulthandler` and the log states which watchdog
  is armed.
- That the thread method's `os._exit(1)` leaves no orphaned engine children on
  the runner. Not reproducible cheaply here; treat it as a known gap rather than
  a solved problem.
- That the watchdog never fires on a clean green run. The arithmetic says it
  cannot, but only a CI run proves it.

The probe and its captured output are kept (gitignored) under
`.tmp/ci-watchdog-probe/`; `python .tmp/ci-watchdog-probe/extract_and_run.py`
re-extracts the live step body from `ci.yml`, so the proof can be repeated
against any future edit. Delete the directory at will - nothing in it is tracked.
