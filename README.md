# ORACLE Agent

**ORACLE Agent is a football prediction engine to help a single power user test betting selections against a deterministic model with hard code-level gates that a language model cannot override.**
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
pnpm --filter @oracle/worker start        # cron daemon (WAT): 04:00 Kaggle refresh → 06:00 daily chain (stats gap-fill → acquire → report) → 06:10 unified-batch fallback → 06:35 catalog diff → 09:00 and 11:00 heartbeats → 10:00 resolve + punt prompt (single delivery) → 10:05 calibration → 10:20 learning loop; hourly heartbeat check, */5 closing-odds sweep, */10 bot heartbeat, Sun 03:00 GBM revalidation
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

**The rule in one line:** for each match, ORACLE picks the allowed market that the most independent data sources agree with, provided it passes that market's own checklist. It does not pick the bet with the biggest theoretical profit, and odds do not decide the ranking.

Plain-English terms:
- **Fair price**: the bookmaker's odds with their built-in profit margin removed, turned into a probability.
- **Green flag**: one independent data source (a "family") that rates a market at least 2 points more likely than the fair price.
- **Opposing flag**: one data source that rates it at least 2 points less likely than the fair price.
- **Edge**: ORACLE's probability minus the fair probability. It is a filter, not the ranking driver.

How a day runs:
1. Six data families vote on every match: Season, Recent5 (last five games), xG (real expected-goals shot data), H2H (head-to-head, last six years), Table (league points) and Context (rest, missing key players).
2. Every fixture is analysed, but only 17 market families are picked: Over 1.5, Asian Over 2, Over 2.5, Asian Over 3, Under 3.5, Under 4.5, Home and Away Over 0.5, Home and Away Over 1.5, Home or Over 2.5, Away or Over 2.5, Both Halves Under 1.5 No, BTTS/GG (Yes), and total, home and away Corners Over. Goal Bounds twins are booked when they pay more. Asian Handicap, 1X2, Double Chance and the rest are out of the live method.
3. Gates. Each market must pass its own checklist (per-market rules such as low-scoring, form and consistency). STRONG = at least 3 green flags, or 2 with every applicable one green, and zero opposing flags. SUPPORTED = every applicable family green, none opposing. Edge must be between 3 and 15 points, and probability at least 50%.
4. A fixture never carries both an Over and an Under total leg. The side whose best candidate ranks higher wins.
5. Ranking: STRONG before SUPPORTED, then more green flags, then the share of families that agree, then the biggest edge, then the highest probability. Odds are not in the ranking.
6. A live Opus 5.5 review can only veto or downgrade a leg; it never adds one or changes a number. Turn it off with `ORACLE_ANALYST=off`.
7. A match with no qualifying market is a NO BET, with a stated reason and the closest market that nearly qualified.
8. 39 is a maximum, never a quota. Fewer picks, or zero, is a valid day.
9. Seven slips, each a maximum and never padded: Elite / Bankers (up to 15: no youth, women, reserve or cup fixtures; probability at least 70%; edge at least 5 points), Top best 39 (the single-pick board), BTTS/GG, Goals (cup fixtures excluded), Corners, Morning kickoffs (10:00 to 14:00 UTC) and Evening kickoffs (14:00 UTC onward).
10. No odds gates. Before booking, an independent verifier re-derives every pick from the raw data. Booking then drops only legs that are not bookable (kickoff under 10 minutes away, market not offered or suspended, wrong market bound). A leg books at whatever live price SportyBet shows. The one exception is the pick-time floor above 1.25 for Over 1.5, Home Over 0.5 and Away Over 0.5.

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
