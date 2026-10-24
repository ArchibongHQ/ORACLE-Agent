# Phase 0 observability, 2026-10-24: what changed, and what is actually running

Phase 0.1 and 0.3 are implemented and green. 0.2 landed as heartbeat fields but not as
`phases[]`. All of it is **uncommitted**, and only part of it is in the build the worker
is running. Section 1 is the part that was wrong in `handoff.md` and is the reason this
file exists.

## 1. What the worker is running, measured

`apps/worker/dist` was written **2026-10-23 22:14:07 local** (21:14:07Z). The Servy service
log (`C:\ProgramData\Servy\logs\Servy.Service.log`) shows the worker restarting after that:

- `2026-10-23T21:38:41Z` `[OracleWorker]` child PID **11596** cancelled, replacement child
  **2008** started `21:38:48Z`.
- `2026-10-23T22:52:18Z` `[OracleWorker]` child PID **11556** started. That is the node
  process running now (`StartTime` 2026-10-23 23:52:18 local, args
  `--max-old-space-size=2048 dist/index.js`, working directory `...\apps\worker`).

So the 22:14 dist **is** loaded. What that does and does not cover:

| file | source mtime | in `dist` (2026-10-23 22:14:07) | live now |
|---|---|---|---|
| `apps/worker/src/gapManifest.ts` | 2026-10-23 22:07:26 | `dist/gapManifest.js` | loaded |
| `apps/worker/src/chainPreamble.ts` | 2026-10-23 22:00:13 | `dist/chainPreamble.js` | loaded |
| `apps/worker/src/dailyHeartbeat.ts` | 2026-10-23 22:01:46 | `dist/dailyHeartbeat.js` | loaded |
| `apps/worker/src/oracleBetCandidates.ts` | 2026-10-23 22:07:19 | `dist/oracleBetCandidates.js` | loaded |
| `apps/worker/src/dailyAcquisition.ts` | 2026-10-23 22:06:22 | `dist/dailyAcquisition.js` (imports L18/L19, calls L774/L775) | loaded |
| `apps/worker/src/fixtureFeed.ts` | **2026-10-24 01:44:44** | `dist/fixtureFeed.js` from 2026-10-23 22:14:07 | **NOT live** |
| `apps/worker/test/fixtureFeed.test.ts` | 2026-10-24 01:45:08 | tests only | n/a |

`dist/fixtureFeed.js` contains the string `oracle-fixtures` (L44, L115) and **no**
`oracle-picks` entry, no `verifyPicksArtefact` and no `picksItems`: the Phase 0.3 picks
verification is source-only until the worker is rebuilt and restarted.

**Loaded is not observed.** `.tmp/worker_heartbeat.json` has no `fixtureFeed` key at all, and
`oracleGapManifest` is still the `2026-10-23T06:51:42.745Z` entry
(`fixturesWithGaps: 0`, `gaps: []`, `tally: {}`, and no `source` field). The process is
alive and running jobs, though: `clvLedger` and `f1Coverage` were written
`2026-10-23T22:55:08Z`. The last delivery stamp is `fixtureReportDelivered`
`2026-10-23T06:58:11.494Z`, before the restart, so no delivery has exercised the new code
paths yet.


## 2. What changed, file:function

### `apps/worker/src/gapManifest.ts` (new) - Phase 0.1
- `engineSlatePath(date)` L58: `.tmp/oracle_engine/slate_<date>.json`, the artefact the
  engine itself writes.
- `readEngineSlate(date)` L63: that file parsed, `null` when absent or unreadable.
- `gapManifestFromSlate(slate, date, source)` L73: returns `null` for anything that is not
  a board. Rejects `engineFailure`, a `noBetCause` starting `ENGINE_FAILURE`, and a missing
  or non-array `gapManifest`. Entries whose `missing` filters down to zero are dropped; the
  tally is built from what survives.
- `persistGapManifest(manifest, opts)` L107: writes the `oracleGapManifest` heartbeat only
  when handed a manifest. Otherwise it prints
  `[gap-manifest] not persisted - <reason>` and returns `false`.
- `persistGapManifestFromBoard(date, source)` L131: read and persist in one call.
- Call sites: `dailyAcquisition.ts:957` `persistGapManifestFromBoard(today,
  "report-pipeline")`, immediately after delivery and one line after
  `buildFixtureFeeds(today)` at :956, which is the one funnel every delivery path passes
  through. `oracleBetCandidates.ts:422` still writes with source `display-slate`, now behind
  the same null guard, so a failed display read can no longer overwrite a real manifest.

### `apps/worker/src/fixtureFeed.ts` (new, extended for Phase 0.3)
- `fixtureFeedScript()`, `feedsDir()`, `fixtureFeedFiles()` L37-48: paths as functions, not
  module constants (an import-time `join(ROOT, ...)` hits the test double's TDZ).
- `picksFeedFiles()` L55 (new in 0.3): `oracle-picks.rss`, `oracle-picks.json`.
- `PicksArtefactCheck` L59 and `verifyPicksArtefact(dir)` L73 (both new in 0.3): reads
  `oracle-picks.json` and returns `{ok, sha256, items, reason}`. `reason` is one of
  `missing | empty | unparseable | no-items | empty-items`; `sha256` is the full 64-hex
  digest of the bytes actually read, so the heartbeat names which board the feed described.
- `buildOnce()` L132: after the fixtures files exist, it now also requires both picks files
  (`did not write ...`) and a passing `verifyPicksArtefact()` (`oracle-picks.json is
  <reason>`), sets `detail = published (picks N)` on success, and computes `newestMtimeMs`
  across all four files (L178).
- Heartbeat: `fixtureFeed` gains `picksItems` and `picksSha` (first 12 hex chars).
  `FixtureFeedOutcome` gains `picksSha256` (full digest, `null` when unreadable) and
  `picksItems` (`null` unreadable, `0` when it published empty).

### `apps/worker/src/chainPreamble.ts` (new, same slice)
- `planChainPreamble(state)` L83: pure decision. Skips when both steps are fresh, the chain
  is in flight, it is pre-slot, there are no fixtures today, or the card already shipped;
  otherwise it names exactly what is missing.
- `runChainPreambleCatchUp(state, deps)` L126: runs the missing steps in order (gap-fill
  then xG), bounded by `DEFAULT_PREAMBLE_BUDGET_MS` (10 min), returns
  `{plan, timedOut, ran}` and never throws. On budget expiry it logs
  `still running after Ns` and lets the scrape proceed.
- Wiring: `index.ts:776` builds the state and calls `planChainPreamble`; `index.ts:782`
  calls `runChainPreambleCatchUp` behind `chainPreambleGate.shouldFire`, before the acquire
  and batch triggers, so enrichment happens before the scrape rather than after it.

### `apps/worker/src/dailyHeartbeat.ts` (edited) - Phase 0.2, partial
- `dailyHeartbeatVerdict(s)` prints `xg=ok|MISSING` and `gapfill=ok|partial|MISSING`
  (L80-85) and returns `warnings: string[]` that names a stale or missing preamble, and
  says live-xG enriches the next scrape, not this card (L89-97). `index.ts` persists the
  warnings.
- There is **no `phases[]` array** in the type, the verdict or the heartbeat payload.

### `apps/worker/src/oracleBetCandidates.ts` (edited, same slice)
- A NO-BET engine-failure card returns `engineFailed` / `failureDetail` and skips both
  `lastBatch` and `lastOracleBetCandidates` stamps, with a WARN. Previously that card
  stamped both, so the 6 h back-online trigger believed analysis had finished.

## 3. Why: the artefact-ordering bug

`tools/build_fixture_feed.py`, `main()`:

- **L285-288** writes the full-slate stream from the sidecar: `oracle-fixtures.rss`,
  `oracle-fixtures.json`, then the fixtures delta.
- **L291-293** only then looks for `top39_final_<date>.json` (or `--picks-file`).
- **L294-296** writes `oracle-picks.{rss,json}` from whatever it found, including nothing.

So the existence of `oracle-fixtures.json` is evidence about the sidecar, and says nothing
about whether a card was built. The files on disk make the point better than the argument:

| artefact | mtime | size | content |
|---|---|---|---|
| `.tmp/feeds/oracle-picks.json` | 2026-09-04 12:53:35 | 237 B | `"title": "ORACLE picks 2026-09-04"`, `"items": []` |
| `.tmp/feeds/oracle-picks.rss` | 2026-09-04 12:53:35 | 330 B | header only |
| `.tmp/feeds/oracle-fixtures.json` | 2026-09-04 12:53:35 | 35,800,237 B | full-slate stream |
| `.tmp/top39_final_2026-10-23.json` | 2026-10-23 07:57:57 | 67,864,127 B | the 10-23 board |

A seven-week-old, zero-item picks feed sits next to a 35 MB fixtures feed. An existence
check calls that "published"; `verifyPicksArtefact()` returns
`{ok: false, reason: "empty-items", items: 0}`. That is why the check reads content and
records a sha rather than testing `existsSync`.

The failure mode is the same shape as the gap-manifest bug in section 2: on 2026-10-23 the
engine slate carried a 285-entry `gapManifest` (newsIntel x281, h2h x54, xg x5, form x5, as
recorded in the `gapManifest.ts` header and the 10-23 post-mortem), while the worker
heartbeat for the same day said `fixturesWithGaps: 0`. In both cases an early or failed
read was serialised as a finding. A zero-item picks feed means the builder ran before the
board existed, and it must be reported as a failure, not as a quiet day.

## 4. How to test

Expected counts below are the ones measured in this session.

Three Phase 0 suites:

```
cd "C:\Users\HP PC\Documents\ORACLE\ORACLE Agent\apps\worker"
npx vitest run test/gapManifest.test.ts test/chainPreamble.test.ts test/fixtureFeed.test.ts
```

Expected: **3 files, 28 tests passed** (`gapManifest` 8, `chainPreamble` 12,
`fixtureFeed` 8).

Full worker suite:

```
cd "C:\Users\HP PC\Documents\ORACLE\ORACLE Agent\apps\worker"
npx vitest run
```

Expected: **31 files, 318 tests passed**.

Repo pipeline:

```
cd "C:\Users\HP PC\Documents\ORACLE\ORACLE Agent"
pnpm turbo run typecheck test
```

Expected: **30 tasks successful, 30 total, 0 failed** (worker 318 tests, runtime 1,593).

What the 28 tests pin:

- `gapManifest` (8): real 3-entry board tallied (2 with gaps, 1 complete, tally
  `{newsIntel: 2, h2h: 1}`); `engineFailure` marker rejected; `ENGINE_FAILURE` `noBetCause`
  rejected; missing `gapManifest` key, `null` and `[]` rejected as non-boards; a genuinely
  empty manifest kept as a real zero-gap result; malformed entries ignored instead of
  throwing; `persistGapManifest(null)` writes nothing; `engineSlatePath` points at
  `.tmp/oracle_engine/slate_<date>.json`.
- `chainPreamble` (12): runs both steps after the slot; runs only the missing one; does
  nothing when both are fresh; skips pre-slot, chain-in-flight, already-delivered and
  no-fixtures days; runs in order and logs; does not call either step when the plan says
  skip; returns on budget while the work continues; never throws when a step rejects; the
  default budget is 600,000 ms.
- `fixtureFeed` (8): 4 wiring guards (builder path exists, publishes into `.tmp/feeds`, the
  file the runtime reads, the picks stream) and 4 checks on `verifyPicksArtefact` (absent
  is `missing` with a `null` sha; present returns the item count and a 64-hex sha that
  changes with the content; empty is `empty-items` with `items: 0`; truncated is
  `unparseable`, `{}` is `no-items`, zero bytes is `empty`).

To see the picks verification in a running worker you must also build and restart, since
the tests run from source:

```
cd "C:\Users\HP PC\Documents\ORACLE\ORACLE Agent"
pnpm --filter @oracle/worker build
Restart-Service OracleWorker
```

Neither command was run for this document. `dist` is still the 2026-10-23 22:14:07 build.


## 5. Still open

| item | state | evidence |
|---|---|---|
| 0.1 board-sourced gap manifest | **implemented**, green (8 tests), **uncommitted** (file untracked), in `dist` and loaded; not yet observed on a live delivery | `gapManifest.ts` L58-137; `dailyAcquisition.ts:957`; `oracleGapManifest` heartbeat still the 06:51:42Z entry with no `source` |
| 0.2 `phases[]` in the heartbeat | **outstanding**. The heartbeat names `gapfill=` and `xg=` and returns `warnings[]`; there is no `phases[]` | `dailyHeartbeat.ts` L80-97 has no `phases` identifier |
| 0.3 picks-artefact verification | **implemented**, green (8 tests, 4 of them on `verifyPicksArtefact`), **uncommitted**, **not built**: source 2026-10-24 01:44:44, `dist/fixtureFeed.js` 2026-10-23 22:14:07 | `fixtureFeed.ts` L55-91, L132-202; `dist/fixtureFeed.js` has no `oracle-picks` and no `verifyPicksArtefact` |
| 0.4 this document and the handoff correction | **done** (this file, plus the dated correction and status block in `handoff.md`) | `handoff.md`, section "Not live yet (as written on 10-23)" and its corrected paragraph |
| 0.5 `--signals` | **not started, deferred to Phase 9** | `tools/build_fixture_feed.py` argparse has `--date`, `--picks-file`, `--out-dir` only (L274-278); no `signals` identifier in `apps/worker/src` other than a comment in `triggerGate.ts:13` |

Uncommitted scope, measured with `git diff --numstat` before this document was written:
**+291 / -48 across 7 tracked files**, of which `handoff.md` is **+54**. The three new
modules (`gapManifest.ts`, `chainPreamble.ts`, `fixtureFeed.ts`) and their three test files
are **untracked**, so they are outside that figure.

## 6. Left as unverified

- **Whether the loaded fixes fire correctly on the next delivery.** No heartbeat carries
  `fixtureFeed`, `picksItems`, `picksSha` or a `source` field on `oracleGapManifest` yet.
  Loaded is not observed.
- **The picks check against a real 39-pick feed.** `verifyPicksArtefact` has only run
  against temporary directories in tests; it has not been run against a fresh
  `oracle-picks.json` produced by the builder on a real board.
- **Which of the two restarts actually took effect for the code paths.** Both restarts
  post-date the 22:14 build, so the build is loaded either way; no log line ties a specific
  code path to a specific restart because none has fired.
- **How often a delivery precedes the board (frequency).** The 2026-10-23 case is proven;
  the rate across earlier days was not counted.
- **Scope of Phase 9 for `--signals`.** No design, flag name or acceptance number exists in
  the repo, so nothing is claimed about it beyond the deferral.
