# `tools/oracle_engine/` source manifest (audit F-E drift guard)

Merged 2026-09-30 from Repo A (`C:\Users\HP PC\Documents\ORACLE\scripts/`,
separate git repo, HEAD `v4.3 conditioned DC12`). Repo A copies are
**untouched** — retirement there is owner scope (§7 D3), not this repo.

Adaptations applied at merge (mechanical, behavior-preserving):
- sibling imports → relative package imports (relative-first, absolute
  fallback for standalone use);
- `ROOT`: `parents[1]` → `parents[2]` (= repo root), `OUT_DIR` =
  `.tmp/oracle_engine/` (was `scripts/`);
- `SIDECAR`: dropped the `"ORACLE Agent"` segment (Repo A-ism);
- usage docstring → `python -m tools.oracle_engine.oracle_indep_run`;
- 2026-10-01: `sys.path` fallback kept; absolute imports converted (F-C).

Post-merge file hashes (sha256 over LF-normalized content, first 16 —
normalized so Windows CRLF and Linux LF checkouts agree; enforced by
`test_manifest.py`, which fails CI if any file changes without this
manifest being updated):

- hygiene:  8cf024f40780997b
- markets:  1b5dd59b25ac1a1f
- model:    38862b50627d366c
- run:      00bfd820e8edc403
- selftest: 626724d63e187690
- signals:  ca27b14f3f4dc659
- golden:   446befccf09884c4
- core:     4edd13b2386d7f3d
- rank_market:         c11ef0e96c0efb9e
- manual_method_layer: 5c91abca7094b5a3
- anchor:              0cfacf5ca79ea34f
- evidence:            5c4c8d483e491b0c
- gates_protocol:     6aa95054be12437f
- gates_policy:       62dbf7dd4b5b7254
- pivot:              34cb4ea4dee19873
- selection:          e66938b963f4b20e
- staking:            5db18aa1a551c3d2
- report:             e38935a4c5a0e8f1
- doctrine:           49670bee8f4bc6ff
- shadow_fields:      08ddcf8a602f7623

Changelog (post-merge edits reflected above):
- 2026-10-04 (engine-merge **P3/P4/P5 modules**, new files, not yet wired — wiring is P8).
  `gates_protocol` (DQS, VL-1..10, nullMap, plausibility), `gates_policy`
  (G1-G7 with G1 vs the market's OWN fair, Under ban, S5, O1-O3, news, regime/GEM,
  slate sanity), `pivot` (full AH ladder -1.5..+1.5, same-line de-vig, push-aware
  EV), `selection` (Selection v3 tracks + C'/X' gate/veto/rank + Supported tier),
  `staking`, `report` (slate report keys + selection adapter), `doctrine` and
  `shadow_fields` (reachable TS layers ported). Shared candidate contract is
  documented in `selection.py`: `p_ship` = P(win | no push), comparable to
  `q_fair`; `p_push` is separate. An independent adversarial review found 12
  defects across the first drafts (pivot/selection key mismatch, p_ship meaning,
  S2 ignoring direction, G6 dead, detect_regime KeyError on real data...); all
  fixed with tests before commit. `evidence.py`: standings block now needs
  >=4 games per side.
- 2026-10-04 (engine-merge **P2**, anchor + evidence). Two NEW modules, no
  existing file touched.
  * `anchor.py` — market-as-prior blend (`pBlend = (1-w)*q + w*p`, w <= 0.40,
    side-family sample damping) and the continuous lambda-anchor weight
    `0.5*K/(n+K)` (no n<6 cliff). Ports TS ~6185-6314 / ~1665-1680.
  * `evidence.py` — direction-aware C'/X' tally, ONE vote per data block (8
    blocks), real xG only, H2H oriented by per-meeting home_team, a
    `greenFlagScore` that exists before any ranking can read it. Replaces the
    per-fixture, directionless, string-deduplicated TS count.
- 2026-10-04 (engine-merge **P1**, §1.4 bugs 1 + 2). Both were written as
  **red tests first** in `test_fixes_devig.py` (9 tests) and watched fail.
  - **bug 1 — "AH is never priced"** (`markets.py` :196, :222-227, :318-324).
    Markets 16 / 66 / 88 read the handicap from `spec["total"]` (the GOALS
    line), but the sidecar carries it in `hcp` as `home:away`. So `line` was
    None for every AH market and the pricer returned None — the market was
    silently UNPRICED, which is worse than mispriced: a wrong price looks like
    a finding, while a missing one leaves no trace at all. New `_ah_line()`
    reads `hcp` and falls back to `total` if a sidecar ever carries it there.
  - **bug 2 — "HNB/ANB fairs are wrong"** (`run.py` :381-386). Both no-bet
    legs used `h + a` as the denominator, pricing a no-bet market as though
    the draw and the loss were the same outcome. A no-bet bet PUSHES on the
    draw, so the home leg is h/(h+d) and the away leg is a/(d+a). The two
    errors push value in OPPOSITE directions (home under-priced ~8pp, away
    over-priced ~12pp on a 40/25/35 grid), so this could manufacture edge on
    either side. `price_goal_market` already computed these correctly from the
    model grid (`markets.py` :204-212) — the inline block was overriding the
    correct value with the wrong one. The block is now extracted as
    `derived_fair()` so the tests call PRODUCTION code rather than restating
    the arithmetic; the bug survived precisely because no test did.
  - `markets` and `run` hashes recalculated above. `model` is untouched.
- 2026-10-03 (engine-merge **P1**, foundation — SCOPE WIDENED by the P0
  reachability pass, `docs/PORT_REACHABILITY_2026-10-03.md`): two new ports,
  neither of which was in the plan's P1 row:
  * `rank_market.py` — TS `rankMarket` (`oracleBetMarketEngine.ts` :2510), the
    A-E ranking framework. The plan §4.1 listed it as NOT PORTED ("patterns
    trap-ranking"); it is REACHABLE and load-bearing, because
    `runOracleBetMarketEngine` :9414-:9418 computes the TOP-LEVEL
    `verdictSummary.confidence` from `top.overallScore`. Also carries
    `confidence_of`, so the one live reader of the score is pinned by a test,
    and `parse_strong_bar`, which reads the committed
    `docs/strong_bar_calibration.json` (85 / **0.85**) rather than the
    hard-coded 85 / 0.65 fallback — the calibrated `prob_gt` is the strict half
    of the STRONG conjunction, so using the fallback would over-label STRONG
    picks by a wide margin.
  * `manual_method_layer.py` — TS `classifyFixture` (`manualMethodLayer.ts`
    :94). Plan §4.1 listed it as NOT PORTED; it ships `methodTag` /
    `methodPick` / `methodConfidence` on EVERY row plus again in
    `fixtureReports`. Its `methodTag` is also read at :10218 and :9799, but
    BOTH of those live inside `selectLumpedSlate` (:9923), which
    `ORACLE_SELECTION_V3=on` never reaches — so this is an OUTPUT obligation,
    not a selection gate. Recorded here because a future phase that revives
    `selectLumpedSlate` must also port that gate.
  * Both are placed at **P1, not P4**: P1 is where the candidate object is first
    built, so a wrong port surfaces in golden replay instead of silently at
    cutover. `contract/slate.schema.json` gains the nine row keys these and the
    two shadow modules produce as DECLARED-OPTIONAL properties (P0's doc found
    them entirely undeclared, so a board could drop `overallScore` and still
    validate while the confidence field read nothing). Optional, not required,
    because the 2026-10-02 TS golden snapshot is the authority on required-ness.
  * `test_rank_and_manual_method.py` — 61 tests. `test_manifest.py` widened to
    lock the two new ports. No pre-existing module's hash changes: P1 adds two
    modules and declares nine schema keys; it moves no pricing logic.
- 2026-10-03 (engine-merge **P0**, contract + seam scaffold): new `contract.py`
  — the Python half of the shared TS↔Python contract. It loads
  `contract/slate.schema.json` and `contract/market_types.json` (both GENERATED
  by `packages/engine/src/marketsV3/marketTypes.ts` and locked by
  `packages/engine/test/marketTypesContract.test.ts`) and exposes
  `validate_slate`, `market_label`, `is_under_market`, `contract_version`.
  Also new: `test_slate_contract.py` (the pytest mirror of
  `packages/runtime/test/slateContract.test.ts`), `port_reachability.py`
  (resolves the real call sites of every plan §4.1 "not ported" candidate — it
  found FOUR of them are reachable, see `docs/PORT_REACHABILITY_2026-10-03.md`),
  and `snapshot_ts_slate.py` (writes the committed golden key map
  `docs/evidence/golden/2026-10-02/ts_slate_keys.json`).
  No existing module's hash changes: P0 adds a contract, it does not move any
  pricing logic. `requirements.txt` gains `jsonschema` — `contract.py` REFUSES
  to validate (and therefore to ship) a slate without it, because a missing
  dependency must never read as a pass.
- 2026-10-02 (overhaul P4/T1+E5): new `core.py` — the canonical Python
  probability core (Poisson grid, de-vig power + Shin, market margin, the
  calibration shrink) extracted so `oracle_indep_run.py` and the TS engine
  price the SAME numbers; `test_core_parity.py` pins the cross-language
  contract against `docs/evidence/golden/2026-10-02/parity_cases.json`.
  `run:` recalculated because E5 re-expressed the calibration shrink as
  `p_s = q + SHRINK_ALPHA*(p - q)` — shrunk toward the DE-VIGGED MARKET
  probability `q` rather than toward 0.5. The old form
  `p_s = 0.5 + (p - 0.5)*0.40` shrank every probability toward a coin flip
  regardless of what the market actually believed, so a 0.80 model reading on a
  0.73 market became 0.66 instead of 0.765 — i.e. it threw away the one piece of
  information the price already carried. `SHRINK_ALPHA` stays an UNCALIBRATED
  midpoint, documented as such, and is not tuned to satisfy a test.
- 2026-10-02 (overhaul P0/G1): `--sidecar <path>` (frozen capture, .gz-aware)
  + `--now <iso>` on `oracle_indep_run`, so the engine replays the committed
  2026-10-02 golden deterministically; new `golden.py` loader mirrors
  `packages/runtime/src/goldenReplay.ts` (same path/date/clock constants).
- 2026-10-01 (flip-on): crown default support→ev (explicit support rollback);
  ORACLE_DRAW_VALUE tri-state (default on) with Draw selection wiring in
  _gate_notes + drawValueMode on the digest/fixtureDigest; drawValue computed
  once per fixture and reused.
- 2026-10-01: overall_score on ledger rows (audit-6); EV-primary crown behind
  ORACLE_CROWN_OBJECTIVE + band/gain scales + AH title (Phase 1.1-1.4); rho
  stamp + shippable predicate/filter (Phase 1.5/1.7); drawValue shadow +
  draw_regime() generalization (Phase 4.1/4.4); per-league rho plumbing.
