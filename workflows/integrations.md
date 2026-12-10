# SOP: ORACLE Integrations (push notifications)

## Objective

Deliver each batch's **actionable picks** to external channels. Implemented in `@oracle/notify`
as a pluggable `Notifier` interface; channels activate only when their env vars are present.

## Channels & env (.env)

| Channel | Required env | Notes |
|---|---|---|
| Telegram | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | POST to Bot API `sendMessage` (Markdown) |
| Slack | `SLACK_WEBHOOK_URL` | POST to an incoming webhook |
| Email | `MAIL_API_KEY`, `MAIL_FROM`, `MAIL_TO` (+ optional `MAIL_ENDPOINT`) | HTTP mail API, Resend-style (zero-dep, no SMTP) |
| OpenClaw | `OPENCLAW_GATEWAY_URL`, `OPENCLAW_TOKEN` (+ optional `OPENCLAW_AGENT_ID`) | POST to local OpenClaw agent gateway — routes via any of its configured channels |

A channel with missing/partial env is silently skipped (never an error).

## What is OpenClaw?

[OpenClaw](https://openclaw.ai) is a free, open-source personal AI agent that runs locally and connects LLMs (Claude, GPT, DeepSeek) to real software. It ships a **Gateway HTTP API** that accepts messages from external apps, then routes them via any channel the user has configured: Telegram, Discord, Slack, iMessage, WhatsApp, Matrix, and more.

The [ClawHub marketplace](https://clawhub.ai) already has a **Football Value Bets skill** (`machina-sports/sports-skills`) — ORACLE's picks feed naturally into that ecosystem.

**Gateway API used:** `POST {OPENCLAW_GATEWAY_URL}/v1/responses`
(docs: <https://docs.openclaw.ai/gateway/openresponses-http-api>)

**Setup:**

1. Install and start OpenClaw locally
2. Note your gateway URL (default: `http://127.0.0.1:18789`) and Bearer token from its config
3. Add to `.env`:

```env
OPENCLAW_GATEWAY_URL=http://127.0.0.1:18789
OPENCLAW_TOKEN=<your-gateway-token>
OPENCLAW_AGENT_ID=main
```

## Wiring

The worker calls `buildNotifiers(env)` + `notifyAll(notifiers, summarizeBatch(batch))` after each
daily batch (`apps/worker/src/index.ts`). `notifyAll` uses `Promise.allSettled` — one channel
failing never blocks the others or the batch.

> **SINGLE-DELIVERY LAW (2026-09-13):** notifications via `notifyAll` carry **picks only when
> `ORACLE_ALLOW_PICKS_TEXT=on`** (debug/opt-in). On the daily path the ONE picks delivery is the
> HTML report document (`sendDailyFixtureReport` → `runTop39Pipeline` → `sendTelegramDocument`).
> The `notifyAll` text summaries from oracle-bet-candidates and the goals supplement are gated by
> `workerUtils.allowPicksText()`; operational alerts (no-fixtures / markets-empty / delivery
> failure) bypass the gate and always send.

## Delivery failure modes

### Revoked Telegram token — 2026-12-03..05 (boards lost for 3 days)

**Symptom:** the worker logs `[telegram-egress] sendDocument failed … HTTP 401`, the ledger
(`.tmp/delivery_ledger.json`) stops recording slots, and the chat gets nothing — but the run itself
reports success and exits 0.

**Cause:** `TELEGRAM_BOT_TOKEN` in `.env` was rotated in BotFather; the old value answers
`{"ok":false,"error_code":401,"description":"Unauthorized"}`. Because Telegram is the ONLY
configured channel on this box (`SLACK_WEBHOOK_URL`, `MAIL_*`, `OPENCLAW_*` all empty), the failure
had nowhere else to be reported — the alert channel was the broken channel.

**Guard now in place:** after a failed board/document send, the worker calls
`checkTelegramToken()` (`packages/notify/src/telegramHealth.ts`, a `getMe` call) via
`alertTelegramCredentialFailure()` (`apps/worker/src/telegramCredentialAlert.ts`).

| getMe result | Worker behaviour |
|---|---|
| `ok: true` | silent — the send failed for another reason |
| 401 / 403 / 404 | ONE `[DELIVERY BLOCKED] …` stderr line per board date + heartbeat record `telegramCredentialAlarm` + the alarm is fanned out to every **non-Telegram** channel (if one is ever configured) |
| status 0 / timeout / DNS / 5xx | silent — a network blip is the retry lane's job, not a page |

Dedupe is per board date via `.tmp/worker_heartbeat.json` (`telegramCredentialAlarm.date`), so one
dead token yields one alarm per day, not one per retry.

**Recovery (≈30 seconds):**

1. BotFather → `/mybots` → your bot → *API Token* → *Revoke current token* → copy the new token.
2. Update `.env`: set `TELEGRAM_BOT_TOKEN=<new token>` (leave `TELEGRAM_CHAT_ID` alone). Back up
   the previous file first (`Copy-Item .env .env.bak-<date>-token`).
3. Restart both services so the long-running processes re-read `.env` (each process caches `env`
   at module load):

   ```powershell
   # shell is not admin — elevate once, then:
   Start-Process pwsh -Verb RunAs -ArgumentList '-NoExit','-Command',
     'Restart-Service OracleWorker, OracleBot; Get-Service OracleWorker, OracleBot'
   ```

4. Verify with a live probe before trusting the queue:

   ```powershell
   curl.exe -s "https://api.telegram.org/bot<new token>/getMe"
   ```

   Expect `"ok":true` and the bot's username.
5. Re-send the day's board without re-running the pipeline (re-renders from the day's board JSON,
   never re-books):

   ```powershell
   pnpm --filter @oracle/worker start -- --resend --date=<YYYY-MM-DD> --redeliver-reason "Telegram bot token rotated"
   ```

   Boards older than the current day are normally **not** re-sent — their fixtures have already
   kicked off. The artifacts stay on disk for audit (`--resend` needs a reason of ≥12 chars).

## The three daily boards (owner 2026-12-05)

One chat, three documents, three separate write-once ledger slots — a failure in one can never block
another:

| Slot | When | What it answers | Code |
|---|---|---|---|
| `document` | 06:00 WAT chain | what to back today (the canonical board + booking codes) | `sendDailyFixtureReport` |
| `board2` | straight after the chain | why each selection was made (story-to-market, plain-English rationale) | `apps/worker/src/storyBoard.ts` |
| `board3` | **23:59 WAT**, retry 00:09 | what actually happened: every slip leg by leg, every fixture we took a market on, and the day's analysis | `apps/worker/src/resultsBoard.ts` |

The results board grades with `tools/settlement/book_as_grade.py` — the same grader the backtests and
the learning loop use — so it cannot disagree with them about a result. Two Python steps, in order:

```bash
python -m tools.results_board --date 2026-12-05          # grade (refreshes results_<date>.json first)
python -m tools.render_results_board \
  --board .tmp/oracle_engine/results_board_2026-12-05.json \
  --out .tmp/reports/oracle-results-board-2026-12-05.html
```

Run the whole thing (grade → render → deliver) by hand:

```powershell
pnpm --filter @oracle/worker start -- --results-board --date=2026-12-05
pnpm --filter @oracle/worker start -- --results-board --date=2026-12-05 --no-fetch   # re-grade what is on disk
```

**Pending is not loss.** At 23:59 WAT some fixtures have not finished (or gismo has not published the
score yet). Those legs render as `PENDING` with the reason, are excluded from the hit-rate denominator,
and can never flip a slip to `LOST`. A slip is `LOST` only when a leg actually settled against us, and
`WON` only when every leg settled and none lost. The 00:09 retry re-grades with the late scores; the
ledger refuses the second send, so a landed board is never duplicated.

Inputs (all optional-safe — a missing file degrades the board, it does not fail it):
`.tmp/booking_<date>.json` (or `.tmp/booking/booking_<date>.json`), `.tmp/oracle_engine/method_<date>.json`
(the priced candidates and the senior/junior/women labels), `.tmp/results/results_<date>.json` (+ the
next day's file, for fixtures that finish after midnight UTC).

## Storage retention (2026-12-05 owner ruling)

`.tmp` had grown to 19 GB of regenerable scratch. Two rules now bound it, both fail-open (a
housekeeping error never fails a run):

| What | Rule | Where |
|---|---|---|
| Fixture captures (`fixtures/archive/sportybet_<date>.*`) | **Overwrite-only**: one capture per date, each scrape replaces the previous one. No per-run snapshots, no history. `keepDays` (arg, default `0`) is the escape hatch. | `archiveSidecar` (`packages/runtime/src/engineSeam.ts`) |
| `top39_final_<date>.json` (+ `.prev`), `reports/`, `oracle_engine/` | Pruned after every board write; keep window is **3 days** (`ORACLE_ARTIFACT_KEEP_DAYS`, min 1). Today's card always survives so `--resend` works. | `pruneDailyArtifacts` (`packages/runtime/src/artifactRetention.ts`) |
| `reports/archive/top39_final_<date>_<stamp>.json` | One archive per board date, 14-day window. | `pruneBoardArchives` (`packages/runtime/src/top39Pipeline.ts`) |

Never candidates: `.tmp/oracle-store` (ledger), `.tmp/learning`, `.tmp/models`,
`.tmp/delivery_ledger.json`, `.tmp/worker_heartbeat.json`.

The results board's own artifacts are covered by the same windows: `.tmp/oracle_engine/results_board_<date>.json`
and `.tmp/reports/oracle-results-board-<date>.html` live under the 3-day rule, which is longer than the gap
between the 23:59 build and the 00:09 retry that may need them.

## Test locally

```bash
# Set the env vars you want, then trigger a batch:
pnpm --filter @oracle/worker start:now
# Unset env → that channel is a no-op (asserted in packages/notify/test/notify.test.ts)
```

## Message format

- Chat (Telegram/Slack/OpenClaw): header line + one bullet per actionable pick (market, odds, Kelly %, confidence)
- Email: HTML table of picks

Both rendered via `formatSummaryText` / `formatSummaryHtml` in `@oracle/notify`.

## Follow-ups (not yet built)

- **Two-way Telegram bot** (`apps/bot`): a `getUpdates` long-poll loop accepting `/analyze Home vs Away` → `fetchFixtureByName` + `runAnalysis` → reply with the summary + web report link. Zero-dep (fetch).
- **Slack slash command**: needs the web server publicly reachable (Phase 2 is localhost-only).
