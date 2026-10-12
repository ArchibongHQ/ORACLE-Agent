/** [issue #3/Q3] The 07:00 WAT stats gap-filling job — the pre-analysis data
 *  completeness layer. Runs BEFORE the 09:30 acquire-daily scrape so the
 *  engine consumes COMPLETE data (including match context) during the 09:35
 *  oracle-bet-candidates analysis.
 *
 *  Design (per owner decisions):
 *  - Runs at 07:00 WAT (moved from the old 02:00 fotmob-xg-refresh slot).
 *  - NO Playwright browser swarms — avoids the 2026-07-05 OOM/BSOD collision
 *    class entirely. Delegates to the deterministic Python orchestrator
 *    tools/gapfill_daily.py.
 *  - Stamps a heartbeat (.tmp/stats_gapfill_heartbeat.json) that the 09:15
 *    gate checks.
 *  - Best-effort: a failure here must never take down the worker daemon.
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
/** Heartbeat file the 09:15 gate reads to confirm gap-fill completed. */
export const STATS_GAPFILL_HEARTBEAT = join(ROOT, ".tmp", "stats_gapfill_heartbeat.json");

/** The 07:00 WAT stats gap-fill job. Best-effort end-to-end: any step that
 *  fails degrades to a log line and the job still stamps its heartbeat (with
 *  a `partial: true` flag) so the 09:15 gate can decide whether to wait or
 *  proceed with incomplete data. */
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

/** The 09:15 WAT gate — checks whether the 07:00 gap-fill completed for today.
 *  Returns true only when the gap-fill ran today AND completed (not partial).
 *
 *  [2026-08-05, false-positive fix] Previously returned `true` when there was
 *  no heartbeat file at all — so a gap-fill that never ran (e.g. the 07:00
 *  cron didn't fire, or the worker was down) was logged as "fresh/complete"
 *  by the 09:15 gate, hiding the missing data. Now a missing heartbeat is
 *  reported as NOT fresh, making the gap visible. The gate is advisory (it
 *  only logs) — it never blocks the 09:30/09:35 analysis, so returning false
 *  here cannot stall the pipeline; it only surfaces the gap. */
export function isStatsGapFillFreshForToday(): boolean {
  try {
    if (!existsSync(STATS_GAPFILL_HEARTBEAT)) return false; // never ran — not fresh
    const raw = readFileSync(STATS_GAPFILL_HEARTBEAT, "utf8");
    const state = JSON.parse(raw) as { statsGapFill?: { date?: string; partial?: boolean } };
    const gap = state.statsGapFill;
    if (!gap?.date) return false; // heartbeat exists but no gap-fill record — not fresh
    // Fresh only when it ran today and completed (not partial).
    return gap.date === watDateString() && gap.partial !== true;
  } catch {
    return false; // unreadable heartbeat — treat as not fresh so the gap is visible
  }
}
