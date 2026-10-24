# DELIVERY PROBE — 2026-10-24

**Question:** why did today's HTML board not reach Telegram?

**Probe window:** 2026-10-24 13:08:05 +01:00 → 13:22 +01:00 (= 12:08Z → 12:22Z).
All log timestamps below are **UTC (`Z`)** exactly as written by the machine.
Local wall clock is **WAT = UTC+1**; where a local time matters I give both.

**Read-only.** No service was restarted, no Telegram message was sent, no scrape
or pipeline was triggered, nothing was committed. Every command used was a read
(`Get-Content`, `Select-String`, `Get-Item`, `Get-FileHash`, `Get-Process`,
`Get-CimInstance`, `python` reading files).

---

## 0. Headline — the premise was true, and then stopped being true mid-probe

| Fact | Value |
|---|---|
| Delivery-ledger records for `2026-10-24` at 12:08Z (probe start) | **0** |
| Delivery-ledger records for `2026-10-24` at 12:17:04.380Z | **1** |
| `sendDocument` calls made today before 12:17:04Z | **0** |

**The owner's premise was correct for the whole morning.** From the 06:00 WAT
chain (`2026-10-24T05:00:00.483Z`) until **12:17:04Z** — **6 h 17 m** — the
machine made **zero** attempts to send the board. Four independent artefacts
agree: no ledger record, no `.tmp/reports/*.delivered-*` file, no
`[fixture-report] DELIVERED` line, no `[telegram-egress] sendDocument` record.

**Then, 9 minutes into this probe, the run that had started at
`2026-10-24T11:53:41.940Z` completed and Telegram accepted the board:**

```
.tmp/servy_worker_stdout.log:87423  [fixture-report] DELIVERED engine top39 report for 2026-10-24 (39 picks / 9298 viable)
.tmp/servy_worker_stdout.log:87424  [worker] 2026-10-24T12:17:04.605Z fixture-report@enriched-followup: ok in 1402.7s
.tmp/delivery_ledger.json  {"date":"2026-10-24","kind":"document",
  "contentHash":"c45f8f71f4cfd4ea7dcba2642eb7ff35e76deb6ac4f894ff7709ff5d0fc6bdc2",
  "subject":"oracle-top39-bets-2026-10-24.html","byteLength":2891366,
  "at":"2026-10-24T12:17:04.380Z"}
.tmp/worker_heartbeat.json  fixtureReportDelivered = {"at":"2026-10-24T12:17:04.487Z","date":"2026-10-24","picks":39,"viable":9298}
```

`recordDelivery` is called **only** from the success branch of
`packages/notify/src/telegramDocument.ts:224-243` — only when `sendWithRetry`
returned `true`, i.e. a 2xx from `api.telegram.org`. This is a confirmed
acceptance, not a hopeful log line. The sha matches the file on disk byte-for-byte
(`Get-FileHash .tmp\reports\oracle-top39-bets-2026-10-24.html` =
`C45F8F71F4CFD4EA7DCBA2642EB7FF35E76DEB6AC4F894FF7709FF5D0FC6BDC2`, 2 891 366 bytes).

**This is a late delivery, not a fix, and I did not cause it.** Nothing I ran can
reach the worker. It is the natural completion of attempt F (§2), whose lock file
`.tmp/oracle_report.lock` (`{"pid":12212,"name":"report","startedAt":
"2026-10-24T11:53:41.952Z"}`) was still present at 13:14 local and gone by
13:20 local — released by that same run finishing.

**The silence class is untouched.** A board that arrives 6 h 17 m late, whose only
warning is a message about a *different* failure, is the defect. §5–6 name it and
fix it.

---


## 1. Was a delivery ATTEMPT made today?

Two different sends live in this chain and they must not be conflated.

### 1a. The HTML board (`sendDocument`) — **no attempt before 12:17:04Z**

| Evidence | Value at probe time | Path |
|---|---|---|
| Newest ledger record | `2026-10-23T06:58:11.490Z` — **no `2026-10-24` row** | `.tmp/delivery_ledger.json` |
| Ledger file mtime | `2026-10-24 12:00:00 AM` local — the midnight prune, **no write all day** | `.tmp/delivery_ledger.json` |
| Last `[fixture-report] DELIVERED` before the late one | `2026-10-23` (stdout:83844) | `.tmp/servy_worker_stdout.log` |
| `.delivered-*` artefacts | newest is `oracle-top39-bets-2026-10-21.delivered-1034Z.html` — **none for today** | `.tmp/reports/archive/` |
| `[telegram-egress] sendDocument` failures | none today; last is `2026-09-30` (stderr:18827) | `.tmp/servy_worker_stderr.log` |
| `[notify] document … not sent` refusals | none today; last is `2026-10-21` (stdout:78635) | `.tmp/servy_worker_stdout.log` |

A failed send **would** have left a trace: `sendWithRetry`'s default `onFailure`
writes `[telegram-egress] <method> failed after N attempt(s)`
(`packages/notify/src/telegramRetryPolicy.ts:183-185`) and
`telegramDocument.ts:221` adds `[telegram-document] send failed for <file>`.
**Neither line exists for today.** So before 12:17:04Z this was **"no attempt was
made"** — not "an attempt failed".

> **Correction to the plan's model.** The plan says a delivered artefact carries a
> `.delivered-<HHMM>Z` suffix. That is **historical, not current behaviour**: no
> source file writes that suffix. The only hits for `delivered-` in `apps/` and
> `packages/` are prose comments (`dailyAcquisition.ts:814`, `runLock.ts:11,25`).
> The `2026-10-21.delivered-1034Z` pair was an operator action. **The
> authoritative record of delivery is `.tmp/delivery_ledger.json` + the
> `fixtureReportDelivered` heartbeat**, both machine-written. Use the ledger, not
> a filename.

### 1b. Telegram *texts* — two were sent

| When (UTC) | What | Proof it was attempted |
|---|---|---|
| ~`2026-10-24T08:36:10Z` | "ORACLE — V-HARNESS FAIL for 2026-10-24 — the board was NOT rendered…" | `dailyAcquisition.ts:923-931` fired because `hasCreds=true` and `harnessFlagged=false`; the placeholder it guards was stamped `2026-10-24T08:36:10.237Z` immediately after |
| `2026-10-24T12:15:39Z` | "ORACLE — Opus review unavailable for 2026-10-24…" | `[analyst-alert] 2026-10-24: analyst unavailable: reviewed 0 of 212 legs (You've hit your weekly limit · resets 11pm (Africa/Lagos))` — stderr:41274 — plus `analystOutageAlert` heartbeat `12:15:39.006Z` |

The first tells the owner the board was **withheld**. The second tells him the
**analyst** was unavailable. **Neither says "your board has not been delivered"**,
and neither fires again. That is the entire owner-visible output for a day whose
board was 6 h 17 m late.


## 2. Where each attempt stopped, and the stated reason

Seven report invocations ran today across **two independent drivers**. Every one is
accounted for.

| # | Started (UTC) | Driver | Ended | Where it stopped / stated reason |
|---|---|---|---|---|
| A | `05:00:00.550Z` | worker `daily-run@06:00-WAT` | **never** | Inside `awaitAcquireDailyJobOrTimeout(ACQUIRE_CHAIN_TIMEOUT_MS = 130 min)` (`index.ts:925`, `dailyAcquisition.ts:404`). **No `[fixture-report] start` and no completion line, ever.** See §7(a). |
| B | `08:19:13.489Z` | worker hourly follow-up | `08:36:10.245Z` (`ok in 1016.8s`) | **`dailyAcquisition.ts:936` — the early `return`.** `[fixture-report] V-HARNESS: FAIL for 2026-10-24 — board NOT rendered (codes: V2-STATUS)` (stderr:41258). Placeholder stamped `harness-fail` `08:36:10.237Z`. |
| C | `10:26:06.746Z` | **watchdog catch-up child** | `10:31:12Z` | **Aborted: `CATCHUP FAILED (exit -1073740791)`** — `0xC0000409`, the Windows code Node reports after `abort()`, i.e. the heap-limit / OOM signature. Last pipeline line: `[pipeline] STRONG-BAR: overall > 85 AND prob > 85%`. |
| D | `10:46:57.492Z` | **watchdog catch-up child** | `10:55:18Z` | Same: `CATCHUP FAILED (exit -1073740791)` after `[pipeline] STRONG-BAR`. |
| E | `11:00:00.163Z` | worker hourly follow-up | **no completion line** | Superseded — its `report` lock was judged stale and stolen at `11:53:41.930Z` (`[fixture-report] run-lock: stale lock stolen`, stdout:87290; `RUN_LOCK_TTL_MS = 90 min`, `runLock.ts:47`). |
| F | `11:53:41.940Z` | worker hourly follow-up | `12:17:04.605Z` (`ok in 1402.7s`) | **Did not stop — it delivered.** Gate passed, board rendered, board sent. |
| — | `12:00:00.562Z` | worker | `0.0s` | `[fixture-report] skip — already running` |

### Attempt B in code (`apps/worker/src/dailyAcquisition.ts`)

```ts
903   if (pipeline?.harnessFailed) {
916     process.stderr.write(`[fixture-report] V-HARNESS: FAIL for ${today} — board NOT rendered (codes: ${failed})\n`);
919     const harnessState = readFixtureReportState();
920     const harnessFlagged =
921       harnessState.placeholderDate === today &&
922       harnessState.placeholderReason === "harness-fail";
923     if (hasCreds && !harnessFlagged) { await sendTelegramText(...); }   // fires ONCE per day
933     if (!harnessFlagged) { writeHeartbeat("fixtureReportPlaceholder", { date: today, reason: "harness-fail" }); }
936     return;                                                             // leaves the function
937   }
...
956   await buildFixtureFeeds(today);                       // never reached by B
957   persistGapManifestFromBoard(today, "report-pipeline"); // never reached by B
997   if (!verifyQcMatches(pipeline.htmlPath, today)) { ... return; }   // never reached by B
1048  const ok = await sendTelegramDocument(...);                       // never reached by B
```

**The plan's structural suspicion is correct.** The `return` at `:936` sits above
`buildFixtureFeeds` (`:956`) and `persistGapManifestFromBoard` (`:957`) — so a
blocked card reaches neither — and it also sits above the QC gate (`:997`) and
`sendTelegramDocument` (`:1048`), so it reaches **no send at all**.

Confirmed empirically: `.tmp/feeds/*` was still frozen at **2026-09-04** at probe
time, and `oracleGapManifest` heartbeat still read `2026-10-23` — both until
`12:16:52Z`, when attempt F finally executed lines 956–957
(`[gap-manifest] 2026-10-24 (report-pipeline): 522 fixture(s) with missing inputs`,
stdout:87422; `fixtureFeed` heartbeat `12:16:52.590Z`). That contrast is the proof:
the same code path, executed only when the gate is cleared.

### Attempt F — what a cleared gate looks like (the control case)

| Time (UTC) | Event | Evidence |
|---|---|---|
| `11:53:41.940Z` | report start | stdout:87291 |
| `12:06:29.119Z` | harness ran | `.tmp/top39_final_2026-10-24.json` → `validationHarness.ranAt` |
| — | `verdict: "PASS"`, `boardBlocked: false`, 6/6 checks ok | `V2-STATUS: "SKIPPED_STARTED 410 · ANALYZED 525 · INSUFFICIENT_DATA 241"` |
| `12:07:12Z` | board written + archived | `.tmp/top39_final_2026-10-24.json` (154 265 314 B); `archive/top39_final_2026-10-24_2026-10-24T12-07-12-295Z.json` |
| `12:08:33Z` | **HTML rendered** 2 891 366 B | `.tmp/reports/oracle-top39-bets-2026-10-24.html` |
| `12:08:34Z` | QC written, `qcPass: true`, sha `c45f8f71…` | `.tmp/reports/oracle-top39-qc-2026-10-24.json` |
| `12:15:39Z` | `alertAnalystOutage` + heartbeat | `analystOutageAlert` |
| `12:16:52Z` | feeds + gap manifest | `fixtureFeed`, `oracleGapManifest` |
| `12:17:04.380Z` | **delivered**, ledger record written | `.tmp/delivery_ledger.json` |

Note the shape: **1402.7 s (23.4 min) for a single successful run**, of which
~9 min elapsed between the HTML render (12:08:33Z) and the send (12:17:04Z) —
consumed by `alertAnalystOutage`, which re-parses the **154 MB** board JSON
(`analystAlert.ts:74`), then `buildFixtureFeeds` (73.6 s, `fixtureFeed` heartbeat
`elapsedS`). A 06:00-WAT chain that only gets its turn at 11:53Z therefore cannot
land before ~13:17 WAT.

---


## 3. What was supposed to fire, did it, and what did it return?

There are **two** schedulers, and the Task Scheduler is not one of them in any
meaningful sense.

### 3a. Scheduled Tasks — almost nothing here

`Get-ScheduledTask` (filtered on name, path and action) returns exactly one
ORACLE task:

```
TaskName                            TaskPath   State
OracleCallClaudeCodeDiagnosticCheck \          Ready
```

**There is no Task Scheduler entry for the worker, the report, or
`tools/oracle_watchdog.ps1`.** Yet `.tmp/oracle_watchdog.log` shows a RUN every
~5 min through `2026-10-24T11:43:54Z`. The invoking mechanism is therefore **not
visible** in `Get-ScheduledTask` — see §7(c).

### 3b. In-process `node-cron` in the `OracleWorker` service (the real scheduler)

Services, all **Running**, StartType **Automatic**:

| Service | PID | Note |
|---|---|---|
| `OracleWorker` | 5292 (`Servy.Service.CLI` host) → node **12212** is the worker | the process that owns the report lock |
| `OracleBot` | 5372 | |
| `OracleRunner` | 5364 | |

| Cron | Fires at | Today |
|---|---|---|
| `daily-run@06:00-WAT` (`"0 6 * * *"`, index.ts:1242) | `05:00:00Z` | **FIRED** `2026-10-24T05:00:00.483Z` (stdout:85839) — **never logged `ok`.** Only `start` + `:start` mem line exist. The chain did not complete. |
| `acquire-daily@back-online` (inside the chain) | `05:00:00.532Z` | **STARTED, never completed** — no `ok` line anywhere on 2026-10-24. Last success in the log: `2026-10-23T06:58:11.499Z` (stdout:83845). |
| `fixture-report@enriched-followup` (05:00:00.550Z) | — | **NEVER RAN ITS BODY** — no `[fixture-report] start`, no completion. See §7(a). |
| `daily-heartbeat@09:00-WAT` (`"0 9 * * *"`, index.ts:1286) | `08:00:00Z` | **NO START LINE.** Last occurrence: `2026-10-23T08:00:00.407Z`. |
| `daily-heartbeat@11:00-WAT` (`"0 11 * * *"`, index.ts:1299) | `10:00:00Z` | **NO START LINE.** Last occurrence: `2026-10-23T10:00:00.055Z`. |
| `catalog-diff@06:35-WAT` | `05:35Z` | fired, `ok in 21.4s` |
| `daily-coverage-watchdog` (`*/20`) | 20-min | fired all day, always `ok in 0.08s` — **`reportState.deliveredDate` was never consulted for an alert** |
| `closing-odds-sweep` (`*/5`) | 5-min | fired all day |

`logJob` (`index.ts:1062-1080`) writes a `start` line unconditionally on every
invocation, so **an absent start line means the callback never ran** — it cannot be
a silent skip inside the job.

**This is the most important finding of the probe.** The two checkpoints whose
entire purpose is to be "the last automatic chance to notice a missing board"
(`index.ts:1290-1298`) **did not execute at all today.** The safety net was not
fooled; it was never deployed.

### 3c. `tools/oracle_watchdog.ps1` catch-up — it fired, it noticed, it told only a log file

```
34947: 2026-10-24T09:46:23Z CATCHUP no card delivered for 2026-10-24 at 646m WAT - running --run-acquire-and-report
34954: 2026-10-24T10:31:12Z CATCHUP FAILED (exit -1073740791): [fixture-report] run-lock: stale lock stolen | [fixture-report] start 2026-10-24T10:26:06.746Z (creds=true) | ... | [pipeline] STRONG-BAR: overall > 85 AND prob > 85%
34960: 2026-10-24T10:36:13Z CATCHUP no card delivered for 2026-10-24 at 696m WAT - running --run-acquire-and-report
34962: 2026-10-24T10:55:18Z CATCHUP FAILED (exit -1073740791): [fixture-report] run-lock: stale lock stolen | [fixture-report] start 2026-10-24T10:46:57.492Z (creds=true) | ...
34968: 2026-10-24T10:56:18Z CATCHUP no card delivered for 2026-10-24 at 716m WAT - running --run-acquire-and-report
34973: 2026-10-24T11:43:53Z CATCHUP no card delivered for 2026-10-24 at 763m WAT - running --run-acquire-and-report
```

Before the 590 m WAT threshold it correctly said `WAIT … nothing is late`
(`2026-10-23T23:01:13Z`, `34401`). After it, **six** `CATCHUP` attempts.

**The machine knew.** It wrote `no card delivered for 2026-10-24 at 646m WAT` to
`.tmp/oracle_watchdog.log` at 10:46 WAT. It did **not** write to Telegram. A
correct diagnosis sat in a log file for 90 minutes while the owner had nothing.

---

## 4. Last successful delivery, and what is materially different today

### Last successful delivery

| Field | Value |
|---|---|
| Ledger `at` | `2026-10-23T06:58:11.490Z` (07:58 WAT) |
| Ledger `subject` | `oracle-top39-bets-2026-10-23.html` |
| Ledger `byteLength` | `1946445` — **matches the file on disk exactly** |
| Ledger `contentHash` | `92644cdedb2c01c6409131f218b009cbfbdf0cc336053f8eb6971f62676cbbcb` |
| Artefact | `.tmp/reports/oracle-top39-bets-2026-10-23.html`, 1 946 445 B, mtime `2026-10-23 07:56:41` local |
| Heartbeat | `fixtureReportDelivered {at: 2026-10-23T06:58:11.494Z, picks: 39, viable: 5168}` |
| Log | `[fixture-report] DELIVERED engine top39 report for 2026-10-23 (39 picks / 5168 viable)` (stdout:83844) |
| Watchdog | no `CATCHUP` on 2026-10-23 |

### What is materially different today

| # | Yesterday (2026-10-23) | Today (2026-10-24) |
|---|---|---|
| 1 | `acquire-daily@back-online` **completed** (`ok in 2782.0s`, 06:58:11.499Z) | **never completed** — no `ok` line at all |
| 2 | one report attempt, start `06:11:49.539Z` → `ok` `06:51:39.548Z` (2390.0 s) | **seven** attempts, three drivers, `05:00:00.550Z`→`12:17:04.605Z` |
| 3 | `V-HARNESS` **PASS** on 2026-10-23 | one **`FAIL (V2-STATUS)`** at `08:36:10Z` → return at `:936` |
| 4 | no watchdog catch-up | **six** `CATCHUP`s; **two aborted** with exit `-1073740791` |
| 5 | `daily-heartbeat@09:00` + `@11:00` **both ran** | **neither ran** |
| 6 | board 1 946 445 B | board 2 891 366 B; board JSON **154 265 314 B** (was 67 463 445 B) |
| 7 | delivered `06:58:11Z` (07:58 WAT) | delivered `12:17:04Z` (**13:17 WAT**) — **5 h 19 m later** |
| 8 | `stats-gapfill` finished | `stats-gapfill` **timed out at 900 000 ms**, twice (`PARTIAL`, stderr:41257/41266) |

Items 1–5 are all *conditions*; the singular difference that turned a late day into
a silent day is item 5 combined with the reasoning in §5.

---


## 5. ROOT CAUSE (one sentence)

**Today's board reached Telegram 6 h 17 m late and with no warning because the
06:00-WAT chain never reached its own delivery step — its report job was parked
inside `awaitAcquireDailyJobOrTimeout` on an `acquire-daily` job that never
completed — and every fallback after it either returned at
`dailyAcquisition.ts:936` on a `V-HARNESS` board block (`V2-STATUS`) or aborted
(exit `-1073740791`), while the two checkpoints that exist to announce "no board
today" (`daily-heartbeat@09:00-WAT` / `@11:00-WAT`, `index.ts:1286`/`:1299`)
logged no start line at all, so the only thing that noticed was a watchdog
writing to a log file.**

### Why nothing could have escalated

Four independent silencers, each provable:

1. **An attempt is not a delivery, but the alarm cannot tell them apart.**
   `sendDailyFixtureReport` stamps `fixtureReportAttempt` on *every* entry
   (`dailyAcquisition.ts:889-893`). The "missing-attempt alarm"
   (`index.ts:940-949`) only fires when
   `reportState.attemptDate !== todayStr`. After `11:53:41.956Z` the attempt stamp
   existed, so **for the rest of the day that alarm was structurally incapable of
   firing** — even though zero bytes had been sent.

2. **The first failure is loud; every retry after it is silent.**
   `harnessFlagged` (`dailyAcquisition.ts:919-922`) is keyed on the *placeholder
   heartbeat for the date*, not on the attempt. The first harness failure sends one
   Telegram text and stamps `harness-fail` (`:923-935`). From then on
   `harnessFlagged === true`, so **the alert is skipped and the placeholder is not
   even re-stamped** (`if (!harnessFlagged)` at `:933`). Attempts C–F produced no
   owner-facing signal whatsoever.

3. **The hourly retry has no notion of lateness.** `index.ts:923` re-runs the
   pipeline whenever `deliveredDate !== todayStr`. It never asks *how late* it is,
   and it never escalates.

4. **The delivery ledger is used only to REFUSE, never to ASSERT.**
   `deliveriesForDate()` / `redeliveryGate()` (`deliveryLedger.ts:136-178`) exist to
   stop duplicates. **Nothing anywhere reads the ledger to ask "should a delivery
   record exist by now, and does it?"** The one artefact written *only* on a
   confirmed Telegram 2xx was, at probe time, the one artefact nobody checked.

---


## 6. PERMANENT FIX — a delivery assertion on the ledger, not on the heartbeat

**Not implemented. Specified only.**

### 6.1 The change

**File 1 — `packages/notify/src/deliveryLedger.ts`** (new exported function,
~15 lines, no I/O beyond the existing `readLedger`):

```ts
export interface DeliveryAssertion {
  ok: boolean;
  /** Why it is not ok — carried verbatim into the alert. */
  why: string;
  deliveredCount: number;
  lastAttemptAt?: string;
}

/** Assert that a delivery EXISTS for `date` once `deadlineUtc` has passed.
 *  Reads the LEDGER only: the ledger is written exclusively on a confirmed
 *  Telegram 2xx (telegramDocument.ts:224-243), so no upstream skip, placeholder
 *  or attempt stamp can satisfy it. Pure: caller supplies the records. */
export function assertDeliveredBy(
  records: DeliveryRecord[],
  date: string,
  nowUtc: Date,
  deadlineUtc: Date,
  kind: DeliveryKind = "document"
): DeliveryAssertion;
```

**File 2 — `apps/worker/src/dailyHeartbeat.ts`, inside `runDailyHeartbeat()`**
(already invoked at `index.ts:618` and wired to `daily-heartbeat@09:00-WAT` /
`@11:00-WAT` at `index.ts:1286`/`:1299`). Replace the heartbeat-derived
"is today delivered?" read with:

1. `assertDeliveredBy(readLedger(ledgerPath(ROOT)).records, today, now, deadline)`
   where **deadline = 09:00Z (10:00 WAT)** — ~3 h after a normal 07:00 WAT landing
   and ~1 h before the watchdog's 590 m WAT (09:50 WAT) threshold;
2. on `ok === false`, send **one** `sendTelegramText` naming four things: the
   ledger count (0), the last `fixtureReportAttempt.at`, the
   `fixtureReportPlaceholder.reason` if any, and the newest `CATCHUP`/`WAIT` line
   from `.tmp/oracle_watchdog.log` — the machine's own diagnosis, pushed to the
   owner instead of left in a file;
3. stamp a distinct heartbeat `deliveryAssertion`
   `{date, ok, why, deliveredCount}` so a repeat is auditable but a first is never
   silent.

**File 3 — `apps/worker/src/index.ts` (companion, same failure class):**
`logJob` cannot detect its own absence. Write a `schedulerRan` heartbeat at the top
of every `logJob` call (`:1062-1064`) and assert at 11:05 WAT that
`daily-heartbeat@11:00-WAT` appears in it. That is what catches a *checkpoint that
never ran* (§3b) rather than a checkpoint that ran and found nothing.

### 6.2 What it would have caught today

At **10:00 WAT (09:00Z)**, the instant the deadline passed:

| Input the assertion reads | Value at that moment |
|---|---|
| `deliveriesForDate(records, "2026-10-24").length` | **0** |
| `fixtureReportAttempt.at` | `2026-10-24T08:36:10.237Z` |
| `fixtureReportPlaceholder` | `{date: "2026-10-24", reason: "harness-fail"}` |

The owner would have received, at 10:00 WAT instead of never:

> ORACLE — no board delivered for 2026-10-24 at 10:00 WAT. Ledger: 0 records.
> Last attempt 08:36:10Z. Withheld: harness-fail. Watchdog: "no card delivered for
> 2026-10-24 at 646m WAT — running --run-acquire-and-report".

That is **4 h 17 m before** the eventual 13:17 WAT delivery, and it depends on none
of the four silencers in §5: not `harnessFlagged`, not the attempt stamp, not
`daily-heartbeat` itself having run (File 3 covers that), not the watchdog's log.
It reads the one file that only a successful send writes.

### 6.3 Why this is the right layer

Every existing gate reads a signal that a *failing* run also writes
(`fixtureReportAttempt`, `fixtureReportPlaceholder`, `deliveredDate`). Only
`.tmp/delivery_ledger.json` is written by nothing except a confirmed Telegram 2xx —
so asserting on it is the one check this failure class cannot satisfy falsely.

### 6.4 Explicitly NOT the fix

- **Do not** treat "move the `return` at `:936` below
  `buildFixtureFeeds`/`persistGapManifestFromBoard`" as the fix. It is a real defect
  (a blocked card leaves `.tmp/feeds` and the gap manifest stale — feeds were
  frozen at 2026-09-04 until 12:16:52Z today) but it would not have delivered a
  board today and would have said nothing. The gate's decision to withhold was
  legitimate; the defect is that the **day** was allowed to pass unasserted.
- **Do not** alert from inside `sendDailyFixtureReport`. Any alert placed there
  inherits the `harnessFlagged` suppression and the attempt stamp that caused this.

---


## 7. What I could NOT determine, and the artefact that would settle it

### (a) Why attempt A (`05:00:00.550Z`) produced no output at all

`index.ts:924-927` logs the job start, then `await awaitAcquireDailyJobOrTimeout(130 min)`,
then `sendDailyFixtureReport()`. Attempt A logged the wrapper start
(`fixture-report@enriched-followup: start`, stdout:85852) but **no
`[fixture-report] start`, no skip line, no completion line — ever**. Its dependency
`acquire-daily@back-online` (started 18 ms earlier, stdout:85846) **also never
logged `ok`**. The 130-min timeout would have expired at `07:10:00Z`, and the
process did not restart between `05:00` and `08:09:13Z` (startup banner
`[worker] effective config`, stdout:86577), so the total absence of any log line at
07:10 is unexplained.

- **Missing fact:** whether the `awaitAcquireDailyJobOrTimeout` promise was ever
  settled — resolve *or* timeout — and whether the acquire job's tracked promise
  rejected unhandled.
- **Artefact that would settle it:** an acquire job-outcome line in
  `.tmp/servy_worker_stdout.log` near `07:10:00Z` (**not present**), or an
  unhandled-rejection trace in `.tmp/servy_worker_stderr.log` between 05:00Z and
  08:09Z (**not present**). Failing that, a completion artefact written by
  `acquire_daily` itself — I found none.

### (b) Why `V2-STATUS` failed at `08:36:10Z`

At `12:06:29Z` the same check **passed**:
`SKIPPED_STARTED 410 · ANALYZED 525 · INSUFFICIENT_DATA 241`. The board the 08:36
gate judged **no longer exists**: `.tmp/top39_final_2026-10-24.json` was overwritten
at `12:07:12Z`, and its own `.prev` snapshot
(`.tmp/top39_final_2026-10-24.json.prev`) carries the **same**
`validationHarness.ranAt = 2026-10-24T12:06:29.119Z` — an earlier write of the
*same* board, not the 08:36 one.

- **Missing fact:** the `detail` string of the failing `V2-STATUS` check at 08:36.
- **Artefact that would settle it:** a per-attempt board snapshot
  (e.g. `.tmp/top39_final_2026-10-24.<HHMM>Z.json` retained when a gate fails), or
  simply printing `firstBoardReason` — already computed at
  `dailyAcquisition.ts:915` — unconditionally into the stderr FAIL line. It is
  currently used only for `scope !== "row"` checks and was empty here.

### (c) What invokes `tools/oracle_watchdog.ps1`

`.tmp/oracle_watchdog.log` shows a RUN every ~5 min up to
`2026-10-24T11:43:54Z`, but **`Get-ScheduledTask` contains no such task** (only
`OracleCallClaudeCodeDiagnosticCheck`). The triggering mechanism is therefore
outside the visible task store.

- **Missing fact:** the command line and owner of the process that writes those
  `RUN start` lines.
- **Artefact that would settle it:** a full `schtasks /query /v /fo LIST` (not
  name-filtered) or the WMI `__FilterToConsumerBinding` subscription, captured while
  a `CATCHUP` child is running.

### (d) What the watchdog child that started at `11:43:53Z` did

It held `.tmp/oracle_acquire.lock`
(`{"pid":12936,"name":"acquire","startedAt":"2026-10-24T11:44:04.256Z"}`) and was
alive at 13:14 local, gone by 13:20. Its stdout is folded by the watchdog into a
**single truncated `CATCHUP FAILED (exit …)` line**, so its work is unreadable after
the fact.

- **Artefact that would settle it:** have the watchdog pipe each catch-up child's
  full stdout to a per-run file (e.g. `.tmp/watchdog_catchup_<HHMM>Z.log`) instead
  of collapsing it into one log line.

### (e) Whether the owner actually received the two texts

`sendTelegramText` returns `void` and cannot report delivery —
`analystAlert.ts:62-63` says so explicitly ("a failed send is still marked as
alerted"). The ledger covers documents only.

- **Missing fact:** the `message_id` of the 08:36:10 and 12:15:39 texts.
- **Artefact that would settle it:** populate the **already-declared but never
  written** `DeliveryRecord.telegramMessageId` field (`deliveryLedger.ts:27`) from
  the `sendMessage`/`sendDocument` response. **No ledger record in the entire file
  carries it**, including the 12:17:04Z delivery — so even a confirmed document
  delivery cannot be tied to a message id after the fact.

---


## Appendix A — corrections to claims now in circulation

| Claim | What the machine shows |
|---|---|
| "a delivered artefact carries a `.delivered-<HHMM>Z` suffix" | **Only historical.** No source writes that suffix. Newest is `2026-10-21.delivered-1034Z`; none for 10-22, 10-23 or 10-24. The machine-readable delivery record is `.tmp/delivery_ledger.json`. |
| "the worker log carries no `preamble` line" (Phase 0.3 doc) | **False.** Today's log carries `[chain-preamble]` at stdout:86579 (`missing for today: stats gap-fill — running stats gap-fill before the scrape`), stdout:86620 (`done in 900.1s`), and stderr:41254 / 41263 (`still running after 600s`). The phrase to search is `chain-preamble`, not `preamble`. |
| "`.tmp/worker_heartbeat.json` carries `picksItems` / `picksSha`" | **Only since 12:16:52Z today.** Those fields are written exclusively by `fixtureFeed.ts:187-195` under the `fixtureFeed` key, which **did not exist** before: `fixtureFeed = {"at":"2026-10-24T12:16:52.590Z","ok":false,"detail":"builder exited cleanly but oracle-picks.json is empty-items","elapsedS":73.6,"picksItems":0,"picksSha":"ec3b72c8ce8f"}`. Note `ok: false` — the feed published with **0 picks**, so the feeds are still not a delivery signal. |
| "the harness blocked the board, so nothing was produced" | **Half true.** A blocked card reaches no feed, no gap manifest, no send — but the **engine board itself was still written** to `.tmp/top39_final_2026-10-24.json` and the HTML rendered for the passing attempt. The withhold happens at the *gate*, not at the *renderer*. |
| "a scheduled task runs the worker" | **False for Task Scheduler** (one unrelated ORACLE task). Scheduling is in-process `node-cron` inside `OracleWorker` (pid 5292 host → node 12212). The watchdog's trigger is not visible in `Get-ScheduledTask` (§7c). |
| "the retry will pick it up" | True mechanically, false operationally: 7 attempts ran and the only owner-facing messages concerned a *withheld board* and an *absent analyst*. Nothing ever says "not delivered". |


## Appendix B — evidence index

| Path | What it proves |
|---|---|
| `.tmp/delivery_ledger.json` | The only write-on-success record. Pre-probe: last record `2026-10-23T06:58:11.490Z`, mtime `2026-10-24 12:00:00 AM` local (midnight prune, no write all day) |
| `.tmp/worker_heartbeat.json` | `fixtureReportAttempt` `11:53:41.956Z`; `fixtureReportPlaceholder` `08:36:10.237Z` `harness-fail`; `fixtureReportDelivered` `2026-10-23T06:58:11.494Z` until `12:17:04.487Z`; `dailyHeartbeat` `2026-10-23T10:00:00.066Z`; `fixtureFeed` `12:16:52.590Z` |
| `.tmp/bot_heartbeat.json` | `{"at":"2026-10-24T12:08:23.968Z"}` — exactly one field, **no** `picksItems`/`picksSha` |
| `.tmp/servy_worker_stdout.log` | 87 398 lines at probe start. Cited: 85839, 85846, 85852, 86577, 86579, 86602, 86620, 86646, 87224, 87290, 87291, 87360, 87362, 87387, 87422, 87423, 87424 |
| `.tmp/servy_worker_stderr.log` | 41 273 lines at probe start. Cited: 41254, 41257, 41258, 41263, 41266, 41274 |
| `.tmp/oracle_watchdog.log` | 34 945–34 974: six `CATCHUP no card delivered …`, two `CATCHUP FAILED (exit -1073740791)` |
| `.tmp/oracle_report.lock` / `.tmp/oracle_acquire.lock` | `{"pid":12212,"report","startedAt":"2026-10-24T11:53:41.952Z"}` / `{"pid":12936,"acquire","startedAt":"2026-10-24T11:44:04.256Z"}` |
| `.tmp/reports/oracle-top39-bets-2026-10-24.html` | 2 891 366 B, mtime `12:08:33Z`, sha `c45f8f71…` |
| `.tmp/reports/oracle-top39-qc-2026-10-24.json` | `qcPass: true`, `artifactSha256: c45f8f71…`, `artifactBytes: 2891366` |
| `.tmp/reports/ste_2026-10-24.json` | `errors: 0`, `nodesLinted: 56197` |
| `.tmp/top39_final_2026-10-24.json` | 154 265 314 B; `validationHarness.verdict "PASS"`, `boardBlocked false`, `ranAt 12:06:29.119Z`, 6/6 checks ok |
| `.tmp/reports/archive/` | `top39_final_2026-10-24_2026-10-24T12-07-12-295Z.json`; newest `.delivered-*` is `2026-10-21.delivered-1034Z` |
| `.tmp/feeds/*` | `oracle-fixtures.json` mtime `2026-09-04 12:53:35` — frozen ~50 days until `12:16:52Z` today |
| Services | `OracleBot` (5372), `OracleRunner` (5364), `OracleWorker` (5292) — all `Running` / `Automatic` |

### Source lines cited

`apps/worker/src/dailyAcquisition.ts` — `:404` (`ACQUIRE_CHAIN_TIMEOUT_MS = 130 min`),
`:814`, `:889-893` (attempt stamp), `:903-936` (harness gate + early return),
`:940-957` (analyst alert → feeds → gap manifest), `:997` (QC gate), `:1048` (send)

`apps/worker/src/index.ts` — `:358` (`ACQUIRE_SLOT_MINUTES = 360`), `:393`
(`WATCHDOG_GRACE_MINUTES = 200`), `:618` (`runDailyHeartbeat`), `:923-927` (hourly
follow-up + `awaitAcquireDailyJobOrTimeout`), `:929-949` (missing-attempt alarm),
`:1062-1080` (`logJob`), `:1242`, `:1286`, `:1299`

`apps/worker/src/runLock.ts:47` (`RUN_LOCK_TTL_MS = 90 min`) ·
`apps/worker/src/fixtureFeed.ts:187-195` · `apps/worker/src/analystAlert.ts:62-63,74,88`

`packages/notify/src/deliveryLedger.ts:27,136-178` ·
`packages/notify/src/telegramDocument.ts:211-243` ·
`packages/notify/src/telegramRetryPolicy.ts:149-187`

---

## Bottom line for the lead

1. **The board was not lost.** It was delivered at **12:17:04Z (13:17 WAT)**,
   confirmed by the delivery ledger against sha `c45f8f71…`.
2. **It was 6 h 17 m late and nobody said so.** Every owner-facing message today was
   about something else.
3. **Why it took that long:** the 06:00 chain's own report job never ran (parked on a
   never-completing acquire), and the fallbacks were a `V-HARNESS (V2-STATUS)` block
   at `dailyAcquisition.ts:936` plus two `-1073740791` aborts.
4. **Why it was silent:** the two `daily-heartbeat` checkpoints never executed, the
   "no attempt" alarm was disarmed by an attempt stamp, the harness alert
   self-suppresses after the first hit, and **nothing anywhere asserts that a ledger
   record exists**.
5. **The fix is the assertion in §6** — `assertDeliveredBy()` in
   `packages/notify/src/deliveryLedger.ts`, called from `runDailyHeartbeat()`, with a
   10:00 WAT deadline. It would have spoken at 10:00 WAT today, 4 h 17 m before the
   board finally arrived. Not implemented.

---
