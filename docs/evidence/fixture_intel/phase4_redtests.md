# Red-test inventory — `intel.gate = "on"` (written BEFORE the flip, as required)

`docs/PROMOTION_CHECKLIST.md:28-37` is explicit: a selection-mode change must write down the
red-test inventory **before** the flip, name each pin it invalidates and why, and either
re-base it or record it as an accepted delta. Without that, a flip cannot be told apart from
a regression.

**State today: nothing has been flipped.** `contract/method_params.json` ships
`intel.enabled=false`, `gate="off"`, `rank="off"`. The inventory below is the *predicted*
inventory, and the measured baseline it will be judged against.

## Measured baseline (2026-10-26, intel inert)

| Suite | Result | Command |
|---|---|---|
| `test_directive_select` | **29 passed** (15.3 s) | `python -m pytest tools/oracle_engine/test_directive_select.py -q` |
| `test_directive_select` + `test_method_amendments_23` + `test_selection_score` + `test_board_quality` | **206 passed** (361.7 s) | the same four files in one run |
| `test_method_params` | **232 passed** (1.1 s) | `python -m pytest tools/oracle_engine/test_method_params.py -q` |
| `test_method_params` + `test_method_params_guard` | **217 passed** before the `intel` pins were added (232 after) | the two files |
| `test_intel_absent_is_noop` (the licence) | **4 passed** (10.5 s) | `python -m pytest tools/oracle_engine/test_intel_absent_is_noop.py -q` |
| `test_intel_contract` | **112 passed** | `python -m pytest tools/oracle_engine/test_intel_contract.py -q` |
| `test_intel_alignment` | **47 passed** | `python -m pytest tools/oracle_engine/test_intel_alignment.py -q` |
| `test_intel_rank_tiebreak` / `_gate` / `_verdict` | **19 / 8 / 7 passed** | the three files |
| `test_intel_report` / `_packet` (+ `test_analyst`) | **61 passed** | the three files |
| `test_intel_golden_4` | **10 passed** | `python -m pytest tools/oracle_engine/test_intel_golden_4.py -q` |
| `tools/fixture_intel` (matrix, merge, agent) | **23 passed** | `python -m pytest tools/fixture_intel -q` |

## Pins the `gate="on"` flip will legitimately move

| Pin | Why it moves | Disposition |
|---|---|---|
| `test_directive_select` (live choice, `_eligible` order) | a `contradicted` market leaves the eligible pool, so the chosen leg can change on any fixture whose block says `contradicted` | **re-base** on the archived slates, per-fixture, with each new pick traced to a named `killerRow` |
| `test_method_amendments_23` (board == pick) | the same exclusion changes board membership | **accepted delta** — the invariant it pins (board row equals the chosen pick) still holds; only the pick's identity moves |
| `test_selection_score` | ranking sees a smaller pool when a market is excluded | **accept delta**, re-base if the two-objective branch picks a different leg |
| `test_board_quality` | ≤39 / never padded / one leg per fixture / no Over+Under twin all still hold; the *contents* move | **re-base** the membership assertions only; the invariant assertions must stay green untouched |
| `test_method_params` (`intel.gate`) | the approved value itself changes from `"off"` to `"on"` | **re-base**: that one line, deliberately, in the same commit as the flip |

## Pins that must NOT move (a failure here is a bug, not a delta)

- `test_intel_absent_is_noop` — a slate with no `intel` key must stay byte-identical. If this
  goes red, the feature has leaked into the no-intel path and the flip is wrong, not the pin.
- `test_intel_contract` — `None`, never 50; malformed block == no block.
- `test_intel_alignment` — neutral scores 0; a `partial` alignment cannot veto.
- `test_intel_report` / `test_intel_packet` — no block ⇒ no key, on the card and in the packet.

## What the flip commit must carry

1. The `intel.gate` line plus its `test_method_params` pin, in one commit.
2. The re-based/ accepted-delta list above, filled with **measured** counts from a real run
   over the last 10 archived slates — not this prediction.
3. Phase 4's acceptance evidence (§7 Phase 4): every excluded candidate has a named
   `killerRow` with a source; no fixture loses its only candidate without a `NO BET` reason;
   the board still satisfies every invariant in `docs/PIPELINE_MAP.md` §3b.
