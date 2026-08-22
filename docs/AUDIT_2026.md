# ORACLE Full Audit — August 2026

Scope: entire repo (`packages/*`, `apps/*`, `tools/`, `scripts/`, `workflows/`, docs).
Method: read CLAUDE.md / README.md / VISION.md / ORACLE_PRD.md / handoff.md + full source
walk of every package; live-checked current ecosystem versions against npm/endoflife.date.
Status legend: ✅ fixed this session · 🔧 recommended · 🌐 out-of-scope suggestion.

---

## 1. Product requirements — what ORACLE actually is

A deterministic-first football betting decision engine that scrapes SportyBet fixtures,
prices markets from a Poisson/xG blend, cross-checks with an LLM ensemble, gates every
pick through safety/calibration/slate logic, delivers Telegram reports, books selections,
and resolves results into a ledger for CLV calibration.

**Verdict:** the PRD → code alignment is strong. The deterministic engine is genuinely
deterministic (golden tests, pricer-parity audits, monotonicity property tests all pass),
and LLMs are advisory-only. This is the correct architecture for this domain.

## 2. System architecture

```
apps/worker ──cron──▶ scrape SportyBet ──▶ enrich (xG/H2H/news/lineups)
     │                                        │
     ▼                                        ▼
packages/runtime ◀────────────── packages/engine (decide/batch/markets v3)
     │                                            │
     ├── packages/llm (ensemble: Claude/Gemini/OpenRouter/Kimi/Sonar)
     ├── packages/storage (GBrainAdapter persistence)
     ├── packages/notify (Telegram text/document, retry)
     └── apps/web (report server) · apps/cli · apps/bot · apps/booking
```

Findings & fixes:
- ✅ **Orphaned modules wired**: `oddsProviders.ts`, `fixtures.ts`, `resolveFixtures.ts`
  existed but were unreachable from runtime's public surface — now exported.
- ✅ **Typed error hierarchy** (`engine/src/errors.ts`): `OracleError` base +
  `ConfigError/FixtureDataError/OddsError/LLMError/StorageError`, replacing stringly
  `throw new Error(...)` so callers can branch on class instead of message-matching.
- 🔧 **Worker↔runtime contract**: the unified-batch trigger state machine
  (cron/scrape-complete/back-online) is tested but lives partly in worker, partly in
  runtime. Extract a single `BatchTriggerPolicy` type owned by runtime.
- 🔧 **Web app**: only `/health`-style GET routes are tested; document or remove any
  untested routes.
- 🌐 Consider a thin event bus (even just an in-process EventEmitter contract) between
  scrape-complete → batch → report instead of direct function calls, so the bot can
  subscribe without the worker knowing about it.

## 3. Domain model

Entities: Fixture, Market (catalog entry), Outcome, Specifier, Candidate, Decision,
Slate, Punt/Slip, Job, LedgerEntry, CalibrationBaseline, LeagueBaseline, HFA.

Rules verified by tests: EV>0 gating, blend-pricing monotonicity, caps/noise identical
flag-on vs flag-off, slate gate freshness, under-ban, x-carveout, cross-batch veto,
banker selection, short-slip ≤ long-slip sizing.

Suggestions:
- 🔧 The catalog's `family` field is "advisory" while `PRICEABLE_FAMILIES` decides
  pricing — collapse these into one source of truth: add `priceable: boolean` to
  `MarketCatalogEntry` at generation time so the generator owns the policy.
- 🔧 Player-prop markets (ids 38–41, 770–778, 800xxx) carry hundreds of player-name
  outcomes that bloat `catalog.generated.ts` (~8k lines). Move player rosters to a
  separate generated file keyed by fixture-date; keep the catalog structural.
- 🌐 Add an explicit `MarketKey` branded type (`marketId + specifier`) to kill the
  string-tuple convention used across engine/runtime.

## 4. API/contracts

- Internal packages communicate via TS exports; no runtime HTTP between services except
  Telegram + provider APIs. Good.
- ✅ errors.ts gives packages a shared failure vocabulary.
- 🔧 `resolveFixtures`/`oddsProviders` return shapes should be declared as `satisfies`
  against exported interfaces so drift fails typecheck, not tests.
- 🔧 Telegram adapter: retry exists (PR-10) but no idempotency key — a retried send can
  double-post after a timeout-but-delivered response. Add a client-side dedupe map keyed
  by content hash + chatId with a short TTL.
- 🌐 If ORACLE ever exposes an HTTP API, adopt OpenAPI-from-Zod (zod-openapi) so the
  web server routes share validation schemas with clients.

## 5. Design system (reports/UI)

Deliverables are Telegram HTML + XLSX workbooks.
- 🔧 Workbook budget warnings ("fixtures file 8296 bytes exceeds 512-byte budget") fire
  constantly in tests — either raise the budget to match reality or split columns;
  permanent WARN noise trains operators to ignore warnings.
- 🔧 Standardize report section ordering via one shared template module consumed by both
  dailyFixtureReport and goalsWorkbook (currently two renderers drift independently).
- 🌐 A static HTML dashboard (single-file, no build step) served by apps/web would give
  ledger/CLV trends a home without adding a frontend framework.

## 6. Project conventions

- Biome for lint/format, pnpm workspaces + turbo, vitest per package, tsc project refs.
- ✅ .gitignore now covers `_tmp_*` / `*.diff.txt` scratch files.
- 🔧 **Version currency (live-checked Aug 2026)**:
  | Tool | ORACLE | Current (2026-08) | Note |
  |---|---|---|---|
  | Node | (check CI/nixpacks) | **24 LTS** (24.19); Node 26 LTS Oct 2026 | pin engines |
  | TypeScript | 5.x | **7.0.2** (native Go compiler, ~10× faster tsc) | biggest win available |
  | Vitest | 2.1.9 | **4.1.11** | 2 majors behind; v3/v4 improved pool + watch perf |
  | turbo | 2.9.16 | **2.10.11** | minor bump, low risk |
- 🔧 Adopt pnpm `catalog:` protocol (pnpm-workspace.yaml already exists) to pin shared
  dep versions once across all 11 packages.
- 🔧 Enable `turbo.json` `outputs` caching for test tasks' junit/json reporters so CI
  can surface flaky-test history.

## 7–8. Implementation plan & AI-agentic alignment

"How do we implement this agentic, aligned with the objective?" — ORACLE's own pattern
(deterministic core + bounded LLM units + verification) IS the right agentic answer.
Recommendations to push it further:

1. **Bounded-unit prompts**: each LLM call already gets structured context. Formalize it:
   a `PromptUnit` record {contract, contextBlock, verifier} stored next to the code it
   serves, so prompt changes are reviewed like code (promptDocParity tests hint at this —
   extend them to cover all call sites).
2. **Verifier-first**: every LLM output path should have a machine-checkable verifier
   before acceptance (verification.test.ts does this for briefings — replicate for
   newsIntel reshape outputs).
3. **Agent-runbooks**: convert handoff.md-style sessions into `docs/runbooks/*.md` with
   explicit preconditions/postconditions so any agent (or human) can execute a unit
   without conversation history.
4. 🔧 Self-audit loop: a scheduled agent job that re-runs the lowScoringBacktest grid,
   compares recommended thresholds vs adopted ones, and opens an issue when they diverge
   >3pp — closes the calibration loop autonomously.
5. 🌐 MCP server wrapper around the ledger/store so future agents query ORACLE state
   through typed tools instead of ad-hoc scripts.

## 9. Tests

Current: ~1,900+ tests green across 11 packages (engine 1101, llm 163, notify 69,
storage 51, booking 33, web 22, cli 14, runtime ~500). Golden + parity + monotonicity +
property grids present. Fixes this session: new `errors.test.ts`.

- ✅ Verified: full `turbo typecheck test build` — 30/33 first pass; sole failure was
  `fixtureWorkbook > splits markets…` timing out at 5000ms under parallel load, passes
  in 403ms isolated. Runtime re-run: 48/48 files, 9/9 tasks.
- 🔧 Raise default `testTimeout` to 10s (or set per-test) for workbook/report tests —
  they're I/O-bound and trip under parallel load.
- 🔧 Add retry-on-flake (`retry: process.env.CI ? 1 : 0`) so one slow disk doesn't fail CI.
- 🔧 Coverage thresholds: none enforced. Add `coverage.thresholds.lines: 80` for
  engine/math/safety files only (the money paths), not repo-wide.
- 🌐 Contract tests against live SportyBet shape using recorded fixtures (a weekly
  canary job that replays yesterday's real scrape through the parser).

## 10. Review/refactor backlog (prioritized)

P1 (do next):
1. TypeScript 7 migration trial on a scratch branch — measure tsc wall-time; if clean,
   adopt (native compiler also improves editor latency dramatically).
2. Vitest 4 upgrade (breaking changes are mostly config renames; run per-package).
3. Catalog generator: emit `priceable` + split player props into their own file.
4. Telegram send dedupe (idempotency).
5. CI workflow: GitHub Actions running `pnpm turbo run typecheck lint test build` on PR
   + nightly full suite with flake-retry reporting.

P2:
6. Structured logging (pino) with a `reqId`/`batchId` correlation field replacing
   `[prefix] console.log`; ship JSON lines to a rotating file the web app can tail.
7. Exponential backoff + jitter for OpenRouter/Gemini 429/500 cascades; circuit-breaker
   per provider with a health endpoint surfaced on `/health`.
8. Extract `BatchTriggerPolicy`; delete duplicated skip-logic between worker/runtime.
9. pnpm catalogs for shared deps; dependabot/renovate config with grouped minor bumps.
10. Dead-code sweep: `archive/`, root strays (`query`, `pinnacle_clv.html`,
    `oracle-backup-pre-filter-2026-06-10.bundle`) → move bundle out of tree, delete or
    document the rest.

P3 / out-of-scope ideas:
11. 🌐 Static HTML dashboard for ledger/CLV/equity-curve trends.
12. 🌐 MCP server exposing typed queries over the store/ledger for agent consumers.
13. 🌐 Kaggle refresh currently warns "no credentials" in prod-like runs — make it a
    hard config error when the weekly schedule is enabled but creds are absent.
14. 🌐 Multi-bookmaker odds ingestion (the sidecar/Pinnacle CLV plumbing exists) —
    generalize `OddsProvider` into a registry so adding Bet9ja/1xBet is config-only.
15. 🌐 Bankroll simulation harness: Monte-Carlo the ledger's historical picks under
    Kelly/fractional sizing to recommend stake policy empirically.

## Session changelog (implemented & verified)

| Change | File(s) | Verification |
|---|---|---|
| Typed error hierarchy + export | engine/src/errors.ts, index | errors.test.ts 7✓ |
| Wired orphaned modules | runtime exports (oddsProviders/fixtures/resolveFixtures) | 47+2+tests ✓ |
| Doc-rot fixes | README.md, math.ts header | review ✓ |
| GENERATED banner commit guidance | catalog.generated.ts | review ✓ |
| Scratch-file gitignore patterns | .gitignore | review ✓ |
| BTB §26 + slateGate fix | docs + runtime | slateGate.test 16✓ |
| Full pipeline verification | turbo typecheck/test/build | 30/33→48/48 runtime ✓ |

*Generated by the ORACLE audit session, 2026-08-22.*