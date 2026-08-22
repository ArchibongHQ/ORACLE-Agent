# ORACLE Full-System Audit Report — August 2026

**Scope:** Entire repository (`ORACLE Agent/`) — product requirements, architecture, domain model,
contracts, algorithms, code quality, dependencies, security, agent-operations, and alignment with
the **Beat The Bookies (BTB) core objective** (`Beat The Bookies Search Analysis`, 34 sections).
**Method:** Documentation review (CLAUDE.md, README.md, VISION.md, ORACLE_PRD.md v1.2.1,
workflows/, docs/), parallel subagent audits of `apps/` and infrastructure, direct deep-reads of
`packages/engine` (math, calibration, decision, safety, marketsV3), `packages/storage`,
`packages/llm`, `packages/runtime`, live online verification of current stack versions
(endoflife.date, npm registry — checked 2026-08-22).

---

## 1. Executive summary

ORACLE is in **unusually good shape** for a solo-operated system: the deterministic quant core has
already absorbed the PRD's full research agenda (bivariate Poisson, Skellam, Sarmanov τ, NB
overdispersion, hierarchical shrinkage, GBM residual blending), the BTB core objective is already
encoded in `marketsV3/oracleBetMarketEngine.ts` (regime detectors, AH/Asian-total pivots,
cross-market consistency, GEM detector, uncertainty penalties, CLV honesty, tiered ranking,
NO-BET protection), test culture is strong (zero TODO/FIXME debt, large dedicated suites per
module), and the WAT workflow layer is coherent.

The genuine weaknesses are concentrated in five areas:

| # | Weakness | Severity |
|---|----------|----------|
| W1 | **No opening-odds capture / line-movement ledger** (BTB §15/§21) — movement signals come from a proxy (`lstmMarketDecoderProxy`), CLV quality is capped because opening prices are never persisted | High |
| W2 | **String-typed errors instead of the PRD §11A.2 `AgentErrorCode` taxonomy** (~64 throw sites emit prose like `"Odds API: quota exhausted"`) — operators cannot branch programmatically | High |
| W3 | **Stack modernization debt** — TypeScript floor ^5.5 (latest 7.0.2), Vitest ^2.0 (latest 4.1.11), `@anthropic-ai/sdk` ^0.52 (latest 0.120.0), Node CI on 22 (Node 24 is active LTS), pnpm-lock 6 weeks stale | Medium-High |
| W4 | **Mega-modules** — `execution/index.ts` (2,195 ln), `math/index.ts` (1,831), `batch/index.ts` (1,684), `safety/index.ts` (1,435), `tools/scrape_fixtures.py` (2,672), `gbm_residual.py` (1,461) concentrate too much surface per file | Medium |
| W5 | **Doc rot & repo hygiene** — README schedules contradict worker code (09:00/14:00 documented vs 09:30/09:35/10:00 actual); `math/index.ts` header still claims "buildMatrix onward remain stubs"; stray `_tmp_*` files, `query`, `pinnacle_clv.html` at root; Python deps unpinned | Medium |

Everything else — including most of the BTB checklist — is implemented and tested. Section 5 gives
the complete BTB §1–34 coverage matrix with file references.

---

## 2. Product requirements & objective function

- The PRD v1.2.1 objective chain (**calibration → CLV (liquid-only gate) → profit**) is correctly
  reflected in code: RPS/reliability machinery in `packages/engine/src/calibration/index.ts`
  (hierarchical shrinkage global→tier→league→segment, pooling constant `K_CALIB_FACTOR = 20`),
  realised-CLV resolution with `clvSourceQuality` tags in `packages/runtime/src/resolveFixtures.ts`
  (+ `resolveClv.test.ts`), and profit appearing only as validation outputs.
- VISION.md KPIs (GBM ≥52%, <5 min runtime, zero worker FAILURES/30d, all tests green) are
  measurable from existing artifacts (heartbeat, RunManifest, CI).
- **Operational blocker:** roadmap "Now" item is topping up Anthropic/Gemini credits before the
  next live batch — nothing in the audit changes that dependency.

## 3. System architecture

```
apps/{worker,web,cli,bot,booking}   →  packages/runtime  →  packages/engine ⇄ packages/storage
                                        packages/llm         (engine imports ONLY storage + llm)
                                        packages/notify      packages/research (Google AI Mode)
tools/*.py                          ← invoked via child process (scrapers, GBM training, backfill)
```

Verified properties:
- **Layering holds.** `@oracle/engine` depends only on `@oracle/storage` + `@oracle/llm`
  (confirmed in `packages/engine/CLAUDE.md` and import scans). No React/window/key access inside
  the engine boundary.
- **StoragePort is the sole persistence contract** (`packages/storage/src/StoragePort.ts`) with
  adapters Memory / GBrain(PGlite) / Sql / DuckDB, plus `upsertBulk` implementing PRD §11A.3
  idempotency semantics.
- **Odds acquisition is a real tier chain** (`packages/runtime/src/oddsProviders.ts`): SharpAPI.io →
  API-Football → Odds-API.io → SportsGameOdds → OddsPapi → SportyBet sidecar → Gemini/web-search
  degraded path, with quota-aware error handling per provider.
- **LLM cascade is extensive and well-documented** (`packages/llm/src/cascade.ts`): local Claude
  Code (Opus) → Gemini 3.5 Flash → OpenRouter free-tier rungs (GLM-5.2→Nemotron→Gemma 4), with
  owner-mandated ordering pinned in comments and verified against OpenRouter availability
  (2026-07-06/07-10 notes).

Architecture-level gaps:
- `packages/engine/src/markets/` (legacy pricer) and `marketsV3/` coexist behind shadow-run
  plumbing (`pricerParity.ts`, stage-2 shadow diff in `batch/index.ts`). This is deliberate A/B
  infrastructure, but it doubles maintenance surface; the retirement criterion should be written
  down (see Improvement Plan P1-3).
- `decision/index.ts` itself flags dead code: `DecisionShadow` type retained "for API
  compatibility… a candidate for a future cleanup pass."

## 4. Algorithms & math audit (`packages/engine/src/math/index.ts` et al.)

Implemented and unit-tested (file refs):
- **Independent Poisson + Dixon–Coles τ** (`dixonColesTau`, log-space PMF, MAX_GOALS=14) — the
  locked goalsV3 decision keeps DC for exact tails.
- **Sarmanov τ extension** (`sarmanovTau`, order>0 with ω=ρ) for high-λ/overdispersed leagues
  (Michels et al. 2023, BLOCK B8).
- **Bivariate Poisson** (`bivariatePoisson`, `buildBivariateMatrix`, DEFAULT_BIVARIATE_LAMBDA3 ≈
  Karlis–Ntzoufras 0.10–0.20) behind `useBivariatePoisson`.
- **Negative-binomial marginals** (`useNegBinom`, dispersion default 10) — mutually exclusive with
  bivariate path.
- **Skellam cross-check** (`skellamPMF/skellamProbs/skellamAHCover`) behind `useSkellam`, with a
  documented activation criterion (walk-forward significance gate) — correctly dormant.
- **Kelly staking** (`optimizedKelly`: f* = edge/(odds−1), cap 0.15, multiplied by clamped DQS
  0.4–1.0, council penalty, variance multiplier, drawdown penalty, calibFactor) plus
  `simulateRuin` and Lee recovery constraint (flagged house default, honestly annotated).
- **Calibration:** Platt scaling, isotonic FP calibration, hierarchical calibFactor shrinkage,
  segment (league×family) two-level pooling, drift alerting (`calibration/index.ts`).
- **Ratings:** Elo + pi-ratings with sample-count tracking feeding λ shrinkage
  (`ratings/index.ts`, `goalsV3/lambda.ts` SHRINK_N n≥8 rule).
- **GBM residual model** (`gbm/index.ts` + `tools/gbm_residual.py`): feature-length validation,
  fail-open load/predict, low-weight blend into fp (same shape as Skellam blend), walk-forward
  significance gate noted on the saved model.
- **Mispricing diagnostics:** `klDivergence` (D_KL + JS, hard signal >0.15 bits),
  `checkLambdaInconsistency` (Poisson-vs-OU25-implied >5%), `normalizedEfficiency` (favourite-
  longshot bias read), Gaussian-copula portfolio correlation with hard ρ ceiling 0.9.

Assessment: numerically disciplined (log-space PMFs, clamps everywhere, floored λ), honestly
annotated (house defaults flagged vs literature-backed), and gated behind config flags pending
walk-forward evidence — exactly what PRD §8.4 demands. No correctness defects found in sampled
code paths.

## 5. BTB core-objective coverage matrix (§1–34)

Legend: ✅ implemented · 🟡 partial · ❌ gap. Primary evidence file(s) listed.

| BTB § | Requirement | Status | Evidence |
|---|---|---|---|
| 1 | Risk-adjusted +EV objective, NO BET capable | ✅ | `marketsV3/oracleBetMarketEngine.ts` header + implementation |
| 2 | Source hierarchy, multi-source | 🟡 | `runtime/oddsProviders.ts` tier chain; hierarchy implicit in ordering, not a declared config |
| 3 | No fabrication / honesty labels | ✅ | F4 circularity gate (`lambdaFallback.ts` CIRCULAR_LAMBDA_BASES), `unpriced.ts` decline-with-reason, v6.2 §3.1c honesty rule, `odds_quality: "degraded"` tags |
| 4 | Recency framework (live/form/season/historical labels) | 🟡 | `form.last5`, season aggregates, H2H fields exist; no uniform dataset-label enum carried through records |
| 5 | Data Quality Score | ✅ | Two DQS implementations: `runtime/betCandidates.ts::computeDqs` (additive 0–100) and `marketsV3/oracleBetMarketEngine.ts::computeDqs` (55-field spec); feeds Kelly clamp, 1X2 DQS≥70 gate, banker conviction |
| 6 | Match regime detector | ✅ | `math::detectLowScoringRegime`, v3 `MatchRegime`, advisory `callRegimeHint` |
| 7 | Low-scoring engine + auto-priority unders | ✅ | regime gating, under-priority routing, low-scoring AH substitutes (`betCandidates.ts`), Under ban guard (`safety/underBan.ts`) |
| 8 | High-scoring detection | 🟡 | priced via same matrix/OU machinery; no symmetric named "high-scoring trigger" block |
| 9 | Team-strength & matchup engine | ✅ | Elo/pi, xG/npxG differentials, HFA, venue splits, congestion, motivation (`sportyBetStats.ts::buildMotivation`) |
| 10 | AH value engine + pivot rule | ✅ | `asianHandicapPivot` (+ `underAhPivot.test.ts`), qEV settlement helper, allMarkets AH pricing |
| 11 | Asian totals incl. quarter lines | ✅ | marketsV3 grid/classes quarter-lines (header: "Asian totals quarter-lines") |
| 12 | Cross-market consistency engine | ✅ | `checkLambdaInconsistency`, `klDivergence`, header-declared consistency engine |
| 13 | GEM / mispricing detector | ✅ | `gem` flag: non-obvious family ∧ EV>0 ∧ regime agreement ∧ DQS≥60 (`oracleBetMarketEngine.ts`) |
| 14 | Evidence-weighted probability model | ✅ | multiplicative λ + shrinkage + xG blend, GBM blend, wModel market-anchored blending |
| 15 | Multi-book pricing w/ opening odds + timestamps | ❌ | single-book (SportyBet) + provider consensus; **no opening-odds snapshot or best-price table** |
| 16 | Implied probability / vig removal | ✅ | `powerMethodVigRemoval`, `markets/devig.ts`, overround validation in `callOdds.ts` |
| 17 | Fair odds incl. Asian push/half mechanics | ✅ | fair-odds derivation + `qEV` win/push/half-win settlement |
| 18 | EV computation | ✅ | `adjEV`, tiered `evGate.ts`, carve-out logic (`xCarveout.test.ts`) |
| 19 | Edge calculation (prob edge + odds edge) | ✅ | `rawEdge`/`adjustedEdge`/`penaltyPts`; marketProb fields on candidates |
| 20 | Uncertainty penalty | ✅ | variance multiplier, drawdown penalty, calibFactor, DQS-in-Kelly, `HIGH_PARAM_UNCERTAINTY ×0.70`, `LOW_XG_CONFIDENCE ×0.75` |
| 21 | Market-movement analysis | 🟡 | `MarketSignal` (velocity/rlm/steam) via `lstmMarketDecoderProxy`; no persisted opening price → movement history unverifiable |
| 22 | CLV honesty | ✅ | `clvProjection` (pre-close projection clearly separated), realised CLV with `clvSourceQuality` tags (`resolveFixtures.ts`, `resolveClv.test.ts`) |
| 23 | Required market search breadth | ✅ | `markets/catalog.generated.ts` (9,766-line catalogue) + `feedDictionary.ts` |
| 24 | Don't force every market | ✅ | `unpriced.ts` explicit decline reasons; Tier② watchlist with `shortfall` |
| 25 | Tiered final ranking | ✅ | Classification→tier A–E mapping (`oracleBetMarketEngine.ts`), ConvergenceScorer APEX/PRIME/VIABLE/MARGINAL/NOISE with kellyMultiplier |
| 26 | Absolute selection rule (BEST BET/ALT/AH/TOTAL/GEM/AVOID/NO BET) | 🟡 | per-fixture §4.3 reduction + slate TOP-5 bankers exist; **no consolidated absolute-selection block** → closed this pass (see §7) |
| 27 | Probability ≠ value | ✅ | explicit doctrine comment + adjustedEdge ranking |
| 28 | Low-scoring pivot away from 1X2 | ✅ | regime-gated routing; 1X2 deprioritized last-resort (G2 + DQS≥70) |
| 29 | AH pivot on close matches | ✅ | `asianHandicapPivot` + draw-risk ML block |
| 30 | GEM validation requirements | ✅ | multi-condition gem predicate (above) |
| 31 | NO-BET protection | ✅ | NO_BET first-class; deterministic fallback honest grading; ev floors; NOISE veto |
| 32 | Decision-oriented output structure | 🟡 | rich panels/slates exist; not literally BTB §32 A–J sections |
| 33 | Source transparency | ✅ | `basisLabel`, `odds_source`, `dataQualityNote`, `dormantModules`, rationale strings |
| 34 | Final QC checklist | 🟡 | enforced implicitly via gates/tests; no machine-readable QC assertion emitted with analyses |

**Net assessment:** 24 ✅ / 8 🟡 / 2 ❌. The two hard gaps (§15 opening-odds ledger, and the
consolidated §26 block — now implemented) plus the four partials define the objective-alignment
backlog.

## 6. Code quality, dependencies, security

### Code quality
- Zero TODO/FIXME/HACK markers across `packages/**` (regex scan). Comments are exceptionally
  high-signal (decision records inline, e.g. cascade reorder provenance, Skellam activation
  criteria).
- Test culture: large dedicated suites (`decision.test.ts` 1,250 ln, `marketsV3.test.ts` 1,378 ln,
  `marketsV3BatchIntegration.test.ts` 1,528 ln, parity harness `analysis/pricerParity.ts`).
- Error handling: ~64 `throw new Error` sites — mostly test mocks and provider boundaries. Live
  provider errors are prose-typed ("sharpapi-io: quota exhausted"), defeating PRD §11A.2's typed
  `AgentErrorCode` contract. Expected conditions elsewhere correctly return null/typed outcomes.
- Mega-modules listed in W4; `catalog.generated.ts` (9,766 ln) is generated and acceptable but
  should carry a louder DO-NOT-EDIT banner.

### Dependencies (verified live 2026-08-22)

| Package | Repo floor | Latest (verified) | Action |
|---|---|---|---|
| typescript | ^5.5.0 | **7.0.2** (beta 6.0.0 line superseded; TS 7 = Go-native compiler) | Raise floor; plan TS 5.x→latest-LTS migration carefully (typecheck-only impact expected) |
| vitest | ^2.0.0 | **4.1.11** | Two majors behind; migrate (config API changes modest) |
| turbo | ^2.0.0 | 2.10.11 | Caret OK; refresh lockfile |
| @biomejs/biome | 2.4.16 | 2.5.10 | Minor bump |
| @anthropic-ai/sdk | ^0.52.0 | **0.120.0** | Very far behind; verify breaking changes before bump |
| @types/node | ^24.0.0 | aligned | Keep; move CI runtime Node 22→24 (active LTS, EOL 2028-04; Node 26 support until 2027-10) |
| pnpm-lock.yaml | — | last touched 2026-07-07 | Refresh (`pnpm install` + `pnpm up --latest` scoped) |
| Python requirements.txt | >= loose pins | — | Pin exact versions + hashes; add `pip-audit`; numpy/pandas/xgboost commented-out = unreproducible GBM env |

### Security
- Good: localhost-only web binding, chat-ID-gated bot, prompt-injection sanitization in the
  decision prompt (`_sanitizePromptData`), keys env-only, `.env.example` template discipline,
  defusedxml in Python.
- Gaps: no secrets scanning in CI (gitleaks/trufflehog), no `pnpm audit`/`pip-audit` step, HTML
  report renderer builds markup by string concatenation (escape discipline exists — `escHtml` —
  but a CSP meta tag on self-contained reports would harden further).

### Agent-operations contract (PRD §11A)
- RunManifest, heartbeat, idempotency keys, cost ceilings: implemented (worker emits manifests;
  heartbeat surfaced at `/health`; batch halts cleanly).
- Typed error taxonomy: **not implemented** (W2). This is the largest contract deviation found.

## 7. Changes made in this pass

1. **New: `packages/engine/src/marketsV3/absoluteSelection.ts`** — implements BTB §26 as a pure,
   deterministic `buildAbsoluteSelection()` producing BEST_BET / BEST_ALTERNATIVE (different
   family) / BEST_ASIAN_HANDICAP / BEST_ASIAN_TOTAL / BEST_GEM / AVOID (highest-probability
   negative-EV trap) / NO_BET verdict, with per-slot BTB-style rationale strings. Exported from
   `@oracle/engine`. Unit-tested in `packages/engine/test/absoluteSelection.test.ts`.
2. **This report** and the companion `IMPROVEMENT_PLAN.md`.

No existing behavior was modified (surgical-edits rule); the new module is additive and wired into
the package's public export surface only.

## 8. Out-of-scope recommendations (not previously tracked anywhere)

1. **Observability stack:** structured logging (pino) + OpenTelemetry traces across
   worker→runtime→llm; alert when heartbeat staleness > threshold (currently only visible at
   `/health`).
2. **Conformal prediction** layer on top of Platt/isotonic for distribution-free calibration
   intervals (2025/26 standard practice; complements the bootstrap-CI significance gate).
3. **Feature-drift monitors** (PSI/KS) on the GBM 110-feature matrix between retrains.
4. **Experiment tracking** (MLflow-lite or DVC) for GBM retrains — currently model JSONs land in
   `.tmp/models/` with prose provenance.
5. **Property-based testing** (fast-check) for math invariants (matrix normalization, Kelly caps,
   devig sums-to-1, Skellam marginals).
6. **Mutation testing** spot-checks (StrykerJS) on `safety/` to prove the gates' tests kill
   mutants.
7. **CI additions:** gitleaks, pnpm audit, pip-audit, Renovate/Dependabot, e2e smoke of one
   fixture through the full daily pipeline against recorded fixtures.
8. **Containerization:** Dockerfile alongside nixpacks.toml for reproducible deploys.
9. **Ledger restore drill:** scheduled job that re-imports the NDJSON backup export into a scratch
   adapter and asserts record-count parity (backup exists; restore is never exercised).
10. **Legal/disclaimer artifact** (PRD §12 open item): jurisdiction note + "not financial advice"
    rendered into every report footer before any sharing beyond the owner.
11. **MCP server wrapper** exposing ORACLE queries (today's slate, pick explanations, ledger
    stats) to agent clients — natural fit given the repo's agentic operating model.
12. **Telegram UX:** inline keyboards for pick confirmation + webhook mode (vs polling) to cut
    latency and enable richer punt interactions.

---

*End of audit report. Companion backlog: `docs/audit/IMPROVEMENT_PLAN.md`.*