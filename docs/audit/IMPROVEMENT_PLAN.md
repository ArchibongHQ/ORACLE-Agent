# ORACLE Improvement Plan — August 2026

Companion to `AUDIT_REPORT_2026-08.md`. Every item is a **bounded, independently implementable
unit** (PRD §11A style): objective → files touched → acceptance criteria. Priorities:
**P0** = do now · **P1** = next sprint(s) · **P2** = research/infra tracks.

Governing rule: every change must serve the objective chain
**calibration → CLV (liquid gate) → profit**, pass
`pnpm turbo run typecheck test build && pnpm exec biome ci .`, and never auto-modify quant-core
parameters (PRD §8.4).

---

## P0 — Contract & hygiene (do now)

### P0-1 · Typed AgentError taxonomy (closes W2 / PRD §11A.2)
- **Objective:** replace prose `throw new Error("...")` at provider/pipeline boundaries with the
  PRD's typed enum so operators branch programmatically.
- **Files:** new `packages/engine/src/errors.ts` (or shared `@oracle/types`); touch
  `runtime/oddsProviders.ts`, `runtime/fixtures.ts`, `runtime/resolveFixtures.ts`, `notify/*`
  boundary catches.
- **Spec:** `class OracleError extends Error { code: AgentErrorCode; retriable: boolean;
  fixtureId?: string; detail?: unknown }`. Keep message text identical; add `code` + `retriable`.
  Catch sites map unknown throws → `{ code: 'INTERNAL', retriable: false }`.
- **Accept:** unit test asserting each provider failure maps to the right code; RunManifest
  errors carry codes; no behavior change on happy paths.

### P0-2 · Doc-rot fixes (closes W5)
- README "Run things" schedules → actual worker times (09:30 acquire / 09:35 batch / 10:00 resolve,
  Africa/Lagos).
- `packages/engine/src/math/index.ts` header: delete stale "buildMatrix onward remain stubs"
  port-status paragraph.
- Root cleanup: remove `_tmp_20992_*`, `_tmp_betCandidates_diff.txt`, `_tmp_index_diff.txt`,
  `query`, `pinnacle_clv.html` (or move under `docs/research/` if wanted); add `.tmp_*` patterns
  to `.gitignore`.
- Add loud GENERATED banner atop `markets/catalog.generated.ts`.

### P0-3 · Python reproducibility
- Pin `requirements.txt` exact versions (`pip freeze` from a clean venv) + hashes; split
  `requirements-ml.txt` for numpy/pandas/xgboost so GBM env is declarable.
- Add `pip-audit` step to CI; document venv bootstrap in `workflows/local-development.md`.

### P0-4 · Dependency modernization wave (closes W3)
- Order of operations (each its own PR, verification loop between):
  1. Refresh lockfile (`pnpm install`) — zero code change.
  2. Biome 2.4→2.5.
  3. Vitest 2→3→4 (run full suite between majors).
  4. Node CI 22→24 (+ engines field in root package.json).
  5. TypeScript floor raise + fix any new type errors.
  6. `@anthropic-ai/sdk` 0.52→0.120 last (breaking-change review against `callClaude.ts`).
- **Accept:** pipeline green after each step; no test edits except where APIs genuinely changed.

---

## P1 — Objective alignment & architecture

### P1-1 · Opening-odds snapshot + line-movement ledger (closes W1 / BTB §15+§21)
- **Objective:** persist per-fixture opening prices at first observation; compute verified
  movement (open→current) instead of proxy-only signals; upgrade CLV quality tagging.
- **Design:** extend the existing frozen-odds registry pattern — on first odds fetch per
  `(fixtureId, market)` write `{ openedAt, openOdds }` via StoragePort (`upsertBulk`, idempotent);
  later fetches append `{ observedAt, odds }` samples (cap N=20). New pure module
  `packages/runtime/src/lineMovement.ts`: `computeMovement(open, current)` → velocity, direction,
  RLM flag vs model fair line. Feed result into decision soft-context as a timestamped evidence
  item (BTB §21 honesty: state only what's verifiable).
- **Accept:** idempotency test (double-fetch doesn't duplicate opening record); movement math
  unit tests; decision prompt includes movement block only when ≥2 observations exist.

### P1-2 · Wire Absolute Selection into delivery surfaces (completes BTB §26)
- The new `buildAbsoluteSelection()` needs consumers: render it as section J ("Final Decision")
  in the daily HTML report and as the Telegram punt summary header.
- **Files:** `runtime/dailyFixtureReport.ts` (or `fixtureWorkbook.ts`), `apps/bot` message
  builder.
- **Accept:** report shows all seven slots or explicit NO_BET; bot message ≤4096 chars; golden
  snapshot test for the rendered block.

### P1-3 · Legacy/V3 pricer retirement criterion
- Write down (in `docs/oracle-engine-change-list.md`) the measurable condition under which the
  legacy `markets/` pricer retires (e.g., stage-2 shadow parity ≥99% over 30 consecutive slates +
  significance gate), then execute removal. Deletes ~2k lines of dual-maintenance surface.

### P1-4 · Machine-readable QC assertion (BTB §34)
- Emit `qc: { checks: Array<{id, passed}> }` with every analysis — the 21 BTB final-QC questions
  as deterministic predicates where possible (EV computed, vig removed, AH tested, low-scoring
  tested, GEM searched, NO-BET allowed…). Surface failures in RunManifest.
- **Accept:** QC block round-trips; a deliberately broken fixture fails ≥1 check in tests.

### P1-5 · Mega-module splits (closes W4) — one PR per file, pure moves only
- `execution/index.ts` → `execution/{scanMarkets,ranking,riskModifiers,stakeSizing}.ts`
- `math/index.ts` → `math/{distributions,matrix,kelly,diagnostics,regime}.ts` (keep barrel export
  so imports don't change)
- `batch/index.ts` → `batch/{runner,pool,twoTierSlate,llmExecutorTier}.ts`
- `safety/index.ts` → `safety/{convergence,mlFilter,antiSycophancy,pipeline}.ts`
- `tools/scrape_fixtures.py` → package `tools/sportybet/` (fetch, parse, cache CLI entrypoints)
- **Accept:** byte-identical exports (barrel re-export), full pipeline green, no logic edits.

### P1-6 · High-scoring trigger symmetry (BTB §8)
- Add an explicit `HIGH_SCORING` regime branch mirroring §7's low-scoring trigger: when combined
  λ/xG/shots indicators fire, boost priority of Over/Asian-total-over families in candidate
  ordering (still EV-gated). Small, symmetric, testable.

### P1-7 · Dataset-label enum (BTB §4)
- Introduce `type DatasetLabel = 'LIVE'|'LAST_5'|'LAST_10'|'SEASON'|'HISTORICAL'|'MARKET'` and
  stamp feature-bearing records; backfill mapping from existing fields (`form.last5` → LAST_5).
  Enables uniform recency auditing and leakage checks.

---

## P2 — Research & infrastructure tracks

| ID | Item | Rationale |
|----|------|-----------|
| P2-1 | Conformal prediction intervals on calibrated probs | Distribution-free coverage guarantees; complements bootstrap-CI significance gate |
| P2-2 | Feature-drift monitors (PSI/KS) on GBM matrix | Catch silent distribution shift between retrains |
| P2-3 | Experiment tracking for GBM retrains | Model JSON provenance currently prose-only |
| P2-4 | Property-based tests (fast-check) on math invariants | Matrix normalization, Kelly caps, devig Σ=1, Skellam marginals |
| P2-5 | Mutation testing (StrykerJS) on safety/ | Prove gate tests kill mutants |
| P2-6 | CI hardening: gitleaks, pnpm audit, pip-audit, Renovate | Supply-chain risk |
| P2-7 | E2E smoke: one recorded fixture through full daily pipeline | Catches integration rot CI can't see |
| P2-8 | Dockerfile beside nixpacks.toml | Reproducible deploys |
| P2-9 | Ledger restore drill job | Backup exists; restore never exercised |
| P2-10 | Observability: structured logs + OTel traces + staleness alerts | Worker failures currently visible only at /health |
| P2-11 | MCP server exposing slate/pick/ledger queries | Fits agentic operating model |
| P2-12 | Telegram webhook + inline keyboards | Latency + richer punt UX |
| P2-13 | Multi-book best-price comparison table | Extends P1-1 once ≥2 price sources per market exist |
| P2-14 | Legal/disclaimer footer artifact (PRD §12) | Required before any sharing beyond owner |
| P2-15 | CatBoost research track (PRD §8.6b) behind eval harness | Literature frontier RPS ≈0.19; interpretability trade-off documented |

---

## Sequencing

```
P0-2, P0-3 ──► P0-1 ──► P0-4 (staged) ──► P1-1 ──► P1-2 ──► P1-4 ──► P1-6/P1-7
                                        └─► P1-5 (parallel, one file per PR)
                                        └─► P1-3 (after 30-slate parity window)
P2 items slot in as capacity allows; P2-6/P2-10 recommended immediately after P0-4.
```

## Completed (2026-08-22)

- **BTB §26 Absolute Selection** implemented (`packages/engine/src/marketsV3/absoluteSelection.ts`,
  12 unit tests) — see AUDIT_REPORT_2026-08.md §"Implemented".
- **slateGate time-bomb fixed**: `test/slateGate.test.ts`'s `job()` helper hardcoded
  `kickoff: "2026-08-01T15:00:00Z"`; once that date passed, the gate's
  `already_kicked_off` discard removed every fixture and 10 tests failed. The helper
  now derives a dynamic +24h kickoff; the explicit past-kickoff discard test is
  unaffected. Full runtime suite green: 793/793.
  *Lesson for the repo*: audit all test fixtures for absolute dates — prefer
  relative-to-now construction everywhere (candidate follow-up: grep for
  absolute ISO dates in test/ dirs).

---

*Definition of Done for every item:* advances the vision, passes the full verification loop, and
maintains or improves GBM gate accuracy (VISION.md).