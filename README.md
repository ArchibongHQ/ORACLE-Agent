# ORACLE Agent

A self-improving football-prediction and betting-analysis engine for a single power user.
A deterministic quant core (Poisson/Dixon-Coles scorelines, Elo/pi ratings, GBM residual model,
hierarchical calibration) produces eligible bets; a multi-tier LLM cascade (Claude → Gemini →
OpenRouter, with a deterministic last resort) selects among them; hard code-level gates the LLM
cannot override validate the result. Delivery is via CLI, a localhost web UI, a Telegram bot, and
a daily cron worker.

## Quick start

```bash
pnpm install
cp .env.example .env        # fill in CLAUDE_API_KEY, GEMINI_API_KEY, ODDS_API_KEY at minimum
pnpm turbo run typecheck test build
```

Run things:

```bash
pnpm --filter @oracle/worker start        # cron daemon (WAT): 07:00 stats-gapfill → 09:30 acquire+report → 09:35 unified batch (daily+goals) → 10:00 resolve + punt prompt (12:00/13:00 retries); hourly heartbeat/back-online checks, */5 closing-odds sweep, Sat 04:00 Kaggle refresh, Sun 03:00 GBM revalidation
pnpm --filter @oracle/worker start:now    # one-shot batch + resolve
pnpm --filter @oracle/web start           # web UI/API on http://127.0.0.1:8787
node apps/cli/dist/cli.js help            # CLI (after build)
python -m pytest tools/ -q                # Python tool tests
```

## Layout

| Path | What it is |
|---|---|
| `packages/engine` | Deterministic quant core — math, batch, decision cascade, calibration, safety gates, swarm, RAG |
| `packages/storage` | `StoragePort` + Memory/GBrain(PGlite)/Sql adapters |
| `packages/llm` | LLM provider clients + model cascades (`cascade.ts` is the canonical model-ID table) |
| `packages/runtime` | Shared app layer — fixtures, analysis orchestration, reports, punt pipeline |
| `packages/notify` | Telegram/Slack/Email/OpenClaw push (env-gated, optional) |
| `apps/worker` | Cron daemon; stamps `.tmp/worker_heartbeat.json` (surfaced at `/health`) |
| `apps/web` | Zero-dep node:http UI/API, localhost-only |
| `apps/cli` | `oracle` command |
| `apps/bot` | Telegram punt bot (single chat-ID gated) |
| `apps/booking` | Playwright SportyBet accumulator agent (anonymous, no real money) |
| `tools/` | Python data-acquisition + ML scripts (see `tools/lib/` for shared helpers) |
| `workflows/` | Operational SOPs — the authoritative how-to for every recurring task |
| `archive/` | Pre-refactor monolith, kept for provenance only |

## How ORACLE picks

**The rule in one line:** for each match, ORACLE picks the market that the most independent data sources agree with. It does not pick the bet with the biggest theoretical profit.

Plain-English terms:
- **Fair price**: the bookmaker's odds with their built-in profit margin removed, turned into a probability.
- **Green flag**: one independent data source (a "family") that rates a market at least 2 points more likely than the fair price.
- **Opposing flag**: one data source that rates it at least 2 points less likely than the fair price.
- **Edge**: ORACLE's probability minus the fair probability. It is a filter, not the ranking driver.

How a day runs:
1. Six data families vote on every match: Season, Recent5 (last five games), xG (real expected-goals shot data), H2H (head-to-head, last six years), Table (league points) and Context (rest, missing key players).
2. Every market for the match is scored against its fair price (over/under, Asian Handicap, Draw No Bet, Double Chance, and others).
3. Gates. STRONG = at least 3 green flags, zero opposing flags, edge between 3 and 15 points, probability at least 50%. SUPPORTED = every applicable family green, none opposing, same value gates. SUPPORTED picks only fill the 39-acca.
4. Ranking: more green flags first, then the share of families that agree, then league priority, then edge, probability and data quality. Edge only breaks ties.
5. Banned markets never ship: Under N, BTTS-No, and "Home/Away/Draw or Over N - No". If the best-supported market is banned, ORACLE pivots to the best-supported Asian Handicap line (between -2.5 and +2.5).
6. A match with no qualifying market is a NO BET, with a stated reason and the closest market that nearly qualified.
7. 39 is a maximum, never a quota. Fewer picks, or zero, is a valid day.
8. Five slips: Bankers (senior men's, up to 6 legs, each at 70%+ probability and odds 1.65 or less), Goals, Goal-rich (leagues that score a lot), 39-acca, and Full board. No more than 12 legs of one market type per slip.
9. Before booking, an independent verifier re-derives every pick from the raw data. Live re-price then drops any leg whose odds fell more than 4%, fell below 1.25, or kicks off in under 10 minutes.

Full spec: `docs/method/ORACLE_METHOD.md`. Every number: `contract/method_params.json`.

## Where to read next

- `VISION.md` — goals, KPIs, roadmap
- `CLAUDE.md` — standing instructions for agent sessions (WAT framework, verification loop)
- `ORACLE_PRD.md` — historical spec; rationale for the objective function and methodology gates
- `workflows/` — per-task SOPs (daily run, resolve, backfill, backtest, skillopt, …)

## Verification

Every change must pass the full local pipeline before it lands:

```bash
pnpm turbo run typecheck test build && pnpm exec biome ci .
```

CI (`.github/workflows/ci.yml`) enforces the same pipeline plus `pytest tools/` on every push.
