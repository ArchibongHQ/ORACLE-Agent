/** [issue #3/Q3] The stats gap-filling job — the pre-analysis data completeness
 *  layer. Runs as step 1 INSIDE runDailyChain (apps/worker/src/index.ts), at the
 *  chain slot itself, before live-xG and the acquire-daily scrape, so the engine
 *  consumes COMPLETE data (including match context) when it analyses the card.
 *
 *  Design (per owner decisions):
 *  - Schedule: owned by the daily chain, not by a slot of its own.
 *    [2026-10-22] The chain is `0 6 * * *` WAT (was `5 0 * * *`), so this job
 *    now runs at 06:00 WAT. The header used to say "07:00 WAT", which was
 *    already stale (that was the 2026-10-12 layout) and is doubly wrong after
 *    the move. There is no gap-fill cron of its own any more: index.ts calls
 *    runDailyChain, and runDailyChain calls this before anything else.
 *  - NO Playwright browser swarms — avoids the 2026-07-05 OOM/BSOD collision
 *    class entirely. Delegates to the deterministic Python orchestrator
 *    tools/gapfill_daily.py.
 *  - Stamps a heartbeat (.tmp/stats_gapfill_heartbeat.json) plus the worker
 *    heartbeat's statsGapFill record. isStatsGapFillFreshForToday() below reads
 *    only the file.
 *  - Best-effort: a failure here must never take down the worker daemon.
 *
 *  The "09:15 gate" named in older comments is ADVISORY ONLY:
 *  isStatsGapFillFreshForToday() (below, :140+) only answers a question and only
 *  logs — it never blocks, never throws, and nothing in the chain waits on it.
 *  With the gap-fill running inside the chain ahead of the scrape, the gate is a
 *  visibility stamp, not a schedule: a false return means "say so and continue",
 *  which is exactly why a slow or partial gap-fill cannot cost the day's card.
 *
 *  [2026-10-12] The per-fixture Cline CLI gap-fill (old step 3, wrote
 *  .tmp/stats/{eventId}.json, merged into `stats.gapFill` by
 *  selectFixtures.mergeGapFillCache) was removed: nothing consumed its output
 *  and the Python engine never saw it. packages/runtime/src/clineAgent.ts
 *  stays — runPunt.ts uses it. */

import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { PYTHON_BIN, ROOT } from "./workerContext.js";
import { HEARTBEAT_FILE, runPythonScript, watDateString, writeHeartbeat } from "./workerUtils.js";

/** Output directory for tools/gapfill_daily.py (its per-run summary lands here). */
export const STATS_CACHE_DIR = join(ROOT, ".tmp", "stats");
/** Heartbeat file the advisory freshness check below reads (never a gate that
 *  blocks — see isStatsGapFillFreshForToday). */
export const STATS_GAPFILL_HEARTBEAT = join(ROOT, ".tmp", "stats_gapfill_heartbeat.json");

/** The daily-chain stats gap-fill job (step 1 of runDailyChain, 06:00 WAT since
 *  2026-10-22). Best-effort end-to-end: any step that fails degrades to a log
 *  line and the job still stamps its heartbeat (with a `partial: true` flag) so
 *  the advisory freshness check can report incomplete data — it can never make
 *  the chain wait. */
export async function runStatsGapFill(): Promise<void> {
  const startedAt = Date.now();
  process.stdout.write(`[stats-gapfill] start ${new Date().toISOString()}\n`);
  let partial = false;

  // 0. [Phase 5 hybrid flow] Consume the engine's gap manifest from the last
  //    bet-candidates run (heartbeat event "oracleGapManifest") and target
  //    THIS run's logging/priority at exactly the fields the engine reported
  //    missing. Fail-open: absent/stale manifest ⇒ global pass as before
  //    (data is never a blocker).
  try {
    const hb = JSON.parse(readFileSync(HEARTBEAT_FILE, "utf8")) as {
      oracleGapManifest?: {
        date?: string;
        fixturesWithGaps?: number;
        tally?: Record<string, number>;
      };
    };
    const m = hb.oracleGapManifest;
    if (m) {
      const tally = m.tally ?? {};
      const top = Object.entries(tally)
        .sort((a, b) => b[1] - a[1])
        .slice(0, 6)
        .map(([k, v]) => `${k}×${v}`)
        .join(", ");
      process.stdout.write(
        `[stats-gapfill] engine gap manifest (${m.date ?? "?"}): ${m.fixturesWithGaps ?? 0} fixture(s) ` +
          `with gaps — prioritising: ${top || "none"}\n`
      );
    }
  } catch {
    /* manifest unreadable — proceed with the global pass */
  }

  // 1+2. [v2-P5] ONE deterministic orchestrator (tools/gapfill_daily.py)
  //    covering xG, injuries, squad availability, referee, weather and
  //    corners (sidecar-recorded) by invoking the existing fetchers — no new
  //    scraping logic, no browser swarms, no Cline dependency. Replaces the
  //    old acquire_daily --live-xg-refresh step and the five inline fetcher
  //    calls below (kept as dead-code-free deletion: runCornerFetch and
  //    runDeterministicFetcher are removed). Best-effort: a missing script
  //    or a failure is a named gap (partial=true), never fatal.
  const today0 = watDateString();
  try {
    const { err, stdout, stderr } = await runPythonScript(
      PYTHON_BIN,
      join(ROOT, "tools", "gapfill_daily.py"),
      ["--date", today0, "--out", STATS_CACHE_DIR],
      { cwd: ROOT }
    );
    if (stdout) process.stdout.write(stdout);
    if (stderr) process.stderr.write(stderr);
    if (err) {
      process.stderr.write(`[stats-gapfill] gapfill_daily error: ${err.message}\n`);
      partial = true;
    } else {
      try {
        const summary = JSON.parse(
          readFileSync(join(STATS_CACHE_DIR, `${today0}_gapfill_summary.json`), "utf8")
        ) as { partial?: boolean; missing?: string[] };
        if (summary.partial) {
          process.stdout.write(
            `[stats-gapfill] deterministic fetchers with gaps: ${(summary.missing ?? []).join(", ")}\n`
          );
          partial = true;
        }
      } catch {
        /* summary unreadable — the rc=0 print above is the record */
      }
    }
  } catch (err) {
    process.stderr.write(`[stats-gapfill] gapfill_daily threw: ${String(err)}\n`);
    partial = true;
  }

  // 3. Stamp the heartbeat the 09:15 gate reads.
  //    [F-04] Previously this wrote ONLY `worker_heartbeat.json`, while
  //    isStatsGapFillFreshForToday() read STATS_GAPFILL_HEARTBEAT
  //    (`.tmp/stats_gapfill_heartbeat.json`) — a file nothing in the repo ever
  //    wrote, so the 09:15 gate reported "missing or partial" even after a
  //    perfectly successful 07:00 run. Write the gate's own file too.
  const gapFillState = {
    date: today0,
    partial,
    elapsedMs: Date.now() - startedAt,
    at: new Date().toISOString(),
  };
  writeHeartbeat("statsGapFill", gapFillState);
  try {
    mkdirSync(dirname(STATS_GAPFILL_HEARTBEAT), { recursive: true });
    writeFileSync(
      STATS_GAPFILL_HEARTBEAT,
      JSON.stringify({ statsGapFill: gapFillState }, null, 2),
      "utf8"
    );
  } catch (err) {
    process.stderr.write(`[stats-gapfill] gate-heartbeat write failed: ${String(err)}\n`);
    partial = true;
  }
  process.stdout.write(
    `[stats-gapfill] done in ${((Date.now() - startedAt) / 1000).toFixed(1)}s ${partial ? "(PARTIAL)" : "(complete)"}\n`
  );
}

/** [2026-11-01] SECOND gap-fill pass, run by `onScrapeComplete` AFTER the scrape wrote today's sidecar and
 *  BEFORE the engine reads it. The first pass (step 1 of the chain) runs at 06:00 WAT, when the sidecar on
 *  disk is still yesterday's, so `injuries-aimode`, `referee-aimode` and `sidecar-remerge` skipped on
 *  `sidecar date X != card date Y` every single day and the heartbeat was PARTIAL every day. This pass runs
 *  only those steps (`gapfill_daily.py --pass sidecar`), merges into the first pass's summary and restamps
 *  the gap-fill heartbeat, so the engine sees liveInjuries/referee and "complete" is true when it is.
 *  Best-effort and bounded: a failure leaves the first-pass result and never blocks the batch. */
export const SIDECAR_PASS_TIMEOUT_MS = 12 * 60 * 1000;

export async function runSidecarGapFillPass(): Promise<{ partial: boolean; missing: string[] }> {
  const startedAt = Date.now();
  const today = watDateString();
  process.stdout.write(`[stats-gapfill] sidecar pass start ${new Date().toISOString()}
`);
  let partial = true;
  let missing: string[] = ["sidecar-pass-not-run"];
  try {
    const { err, stdout, stderr } = await runPythonScript(
      PYTHON_BIN,
      join(ROOT, "tools", "gapfill_daily.py"),
      ["--date", today, "--out", STATS_CACHE_DIR, "--pass", "sidecar"],
      { cwd: ROOT, timeoutMs: SIDECAR_PASS_TIMEOUT_MS }
    );
    if (stdout) process.stdout.write(stdout);
    if (stderr) process.stderr.write(stderr);
    if (err) {
      process.stderr.write(`[stats-gapfill] sidecar pass error: ${err.message}
`);
    } else {
      const summary = JSON.parse(
        readFileSync(join(STATS_CACHE_DIR, `${today}_gapfill_summary.json`), "utf8")
      ) as { partial?: boolean; missing?: string[] };
      partial = summary.partial === true;
      missing = summary.missing ?? [];
    }
  } catch (err) {
    process.stderr.write(`[stats-gapfill] sidecar pass threw: ${String(err)}
`);
  }
  const state = {
    date: today,
    partial,
    elapsedMs: Date.now() - startedAt,
    at: new Date().toISOString(),
  };
  writeHeartbeat("statsGapFill", state);
  try {
    mkdirSync(dirname(STATS_GAPFILL_HEARTBEAT), { recursive: true });
    writeFileSync(
      STATS_GAPFILL_HEARTBEAT,
      JSON.stringify({ statsGapFill: state }, null, 2),
      "utf8"
    );
  } catch (err) {
    process.stderr.write(`[stats-gapfill] gate-heartbeat write failed: ${String(err)}
`);
  }
  process.stdout.write(
    `[stats-gapfill] sidecar pass done in ${((Date.now() - startedAt) / 1000).toFixed(1)}s ${partial ? `(PARTIAL: ${missing.join(", ")})` : "(complete)"}
`
  );
  return { partial, missing };
}

/** ADVISORY freshness check — did the daily chain's gap-fill complete for
 *  today's WAT date? Returns true only when the gap-fill ran today AND completed
 *  (not partial). It never blocks anything: nothing waits on it and it cannot
 *  throw, so a false return is a log line, not a schedule.
 *
 *  [2026-10-22] Header corrected. This used to be described as "the 09:15 WAT
 *  gate" guarding "the 07:00 gap-fill" — both of those slots are long gone (the
 *  09:15 gate left with the 2026-10-12 layout, the gap-fill moved into the chain
 *  and now runs at 06:00 WAT). The function body was always advisory-only; only
 *  the comment claimed otherwise.
 *
 *  [2026-08-05, false-positive fix] Previously returned `true` when there was
 *  no heartbeat file at all — so a gap-fill that never ran was logged as
 *  "fresh/complete" by the (then) 09:15 gate, hiding the missing data. Now a
 *  missing heartbeat is reported as NOT fresh, making the gap visible. Because
 *  the check is advisory, returning false here cannot stall the pipeline; it
 *  only surfaces the gap. */
/** Today's gap-fill heartbeat, split into the two facts the verdict needs:
 *  did it run at all today, and did it finish partial? `isStatsGapFillFreshForToday`
 *  collapses both into one boolean, which is right for a freshness gate but
 *  loses the difference between "never ran" (a reachability defect — see
 *  chainPreamble.ts) and "ran but some fetchers had gaps" (a data-coverage
 *  fact). The 09:00/11:00 heartbeat reports the distinction. */
export function statsGapFillStateForToday(): { ranToday: boolean; partial: boolean } {
  try {
    if (!existsSync(STATS_GAPFILL_HEARTBEAT)) return { ranToday: false, partial: false };
    const state = JSON.parse(readFileSync(STATS_GAPFILL_HEARTBEAT, "utf8")) as {
      statsGapFill?: { date?: string; partial?: boolean };
    };
    const gap = state.statsGapFill;
    return { ranToday: gap?.date === watDateString(), partial: gap?.partial === true };
  } catch {
    return { ranToday: false, partial: false };
  }
}

export function isStatsGapFillFreshForToday(): boolean {
  const state = statsGapFillStateForToday();
  // Fresh only when it ran today and completed (not partial).
  return state.ranToday && !state.partial;
}
