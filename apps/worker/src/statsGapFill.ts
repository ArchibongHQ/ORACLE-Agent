/** [issue #3/Q3] The 07:00 WAT stats gap-filling job — the pre-analysis data
 *  completeness layer. Runs BEFORE the 09:30 acquire-daily scrape so the
 *  engine consumes COMPLETE data (including match context) during the 09:35
 *  oracle-bet-candidates analysis.
 *
 *  Design (per owner decisions):
 *  - Runs at 07:00 WAT (moved from the old 02:00 fotmob-xg-refresh slot).
 *  - NO Playwright browser swarms — avoids the 2026-07-05 OOM/BSOD collision
 *    class entirely. Uses Cline CLI agents (one per fixture, SEQUENTIAL) for
 *    web research + a non-Playwright FotMob xG refresh.
 *  - Writes a stats cache (.tmp/stats/{fixture_id}.json) + stamps a heartbeat
 *    (.tmp/stats_gapfill_heartbeat.json) that the 09:15 gate checks.
 *  - Best-effort: a failure here must never take down the worker daemon.
 *
 *  The Cline CLI agent integration is the owner's requested model chain
 *  (deepseek-v4-flash primary → glm-5.2 / laguna-s-2.1:free / step-3.7-flash
 *  fallback → Claude last-resort). This module shells out to the `cline` CLI
 *  when available; when it isn't, it degrades to the existing deterministic
 *  Python fetchers (fetch_corners.py, fetch_referee_assignments.py, etc.) so
 *  the gap-fill still runs. */

import { execFile } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join, dirname } from "node:path";
import { promisify } from "node:util";
import { loadSportyBetIndex } from "@oracle/runtime";
import { PYTHON_BIN, ROOT } from "./workerContext.js";
import { HEARTBEAT_FILE, runPythonScript, watDateString, writeHeartbeat } from "./workerUtils.js";

const execFileAsync = promisify(execFile);

/** Stats cache directory — one JSON file per fixture. */
export const STATS_CACHE_DIR = join(ROOT, ".tmp", "stats");
/** Heartbeat file the 09:15 gate reads to confirm gap-fill completed. */
export const STATS_GAPFILL_HEARTBEAT = join(ROOT, ".tmp", "stats_gapfill_heartbeat.json");

/** The Cline CLI model chain — primary first, fallbacks in order. */
export const CLINE_MODEL_CHAIN = [
  "deepseek/deepseek-v4-flash",
  "cline-free/glm-5.2",
  "poolside/laguna-s-2.1:free",
  "stepfun/step-3.7-flash",
] as const;

/** The 55+ field Stats Data spec categories the Cline agents acquire per
 *  fixture (from the owner's "Stats Data to acquire" spec). */
export const STATS_FIELDS = [
  "match_performance",
  "attacking",
  "defensive",
  "goal_timing",
  "set_pieces",
  "tactical",
  "squad_availability",
  "match_context",
  "betting_market",
] as const;

/** Whether the `cline` CLI is available on PATH. Cached after first check. */
let clineAvailable: boolean | null = null;
async function isClineAvailable(): Promise<boolean> {
  if (clineAvailable !== null) return clineAvailable;
  try {
    await execFileAsync("cline", ["--version"], { timeout: 5000 });
    clineAvailable = true;
  } catch {
    clineAvailable = false;
  }
  return clineAvailable;
}

/** Run one Cline CLI agent for a single fixture, acquiring the full stats
 *  spec. Sequential (one fixture at a time) per the owner's decision — slower
 *  but safer, and it respects the free-model quota burn rate. */
async function runClineAgentForFixture(
  fixture: { home: string; away: string; league?: string; kickoff_utc?: string },
  model: string
): Promise<{ ok: boolean; data?: Record<string, unknown>; error?: string }> {
  const prompt = [
    `Acquire the complete pre-kickoff stats dataset for this football fixture.`,
    `Home: ${fixture.home}`,
    `Away: ${fixture.away}`,
    `Competition: ${fixture.league ?? "unknown"}`,
    `Kickoff (UTC): ${fixture.kickoff_utc ?? "unknown"}`,
    ``,
    `Use ONLY current, verifiable data from reputable sources (FootyStats.org, FBref, FotMob, SofaScore, WhoScored, Understat, Soccerway, Flashscore, Tribuna, SportRadar, API-Football, Transfermarkt).`,
    `Do NOT fabricate, estimate, or use training knowledge where current data is unavailable.`,
    `Return ONLY a JSON object with these categories: ${STATS_FIELDS.join(", ")}.`,
    `Include data sources and retrieval timestamps.`,
  ].join("\n");

  try {
    const { stdout } = await execFileAsync(
      "cline",
      ["-p", prompt, "--model", model, "--output-format", "json"],
      { timeout: 120_000, maxBuffer: 10 * 1024 * 1024 }
    );
    let data: Record<string, unknown> = {};
    try {
      data = JSON.parse(stdout.trim());
    } catch {
      // Non-JSON output — wrap it so the cache still records the raw text.
      data = { raw: stdout.trim() };
    }
    return { ok: true, data };
  } catch (err) {
    return { ok: false, error: err instanceof Error ? err.message : String(err) };
  }
}

/** Run a deterministic Python fetcher, logging its outcome. Best-effort —
 *  a failure degrades to a log line, never throws. Returns true when the
 *  script exists AND ran without error (so the caller can tally coverage). */
async function runDeterministicFetcher(
  label: string,
  scriptName: string,
  args: string[] = []
): Promise<boolean> {
  const script = join(ROOT, "tools", scriptName);
  if (!existsSync(script)) {
    process.stdout.write(`[stats-gapfill] ${scriptName} not present — skipping ${label}\n`);
    return false;
  }
  const { err, stdout, stderr } = await runPythonScript(PYTHON_BIN, script, args, { cwd: ROOT });
  if (stdout) process.stdout.write(stdout);
  if (stderr) process.stderr.write(stderr);
  if (err) {
    process.stderr.write(`[stats-gapfill] ${label} error: ${err.message}\n`);
    return false;
  }
  process.stdout.write(`[stats-gapfill] ${label}: ok\n`);
  return true;
}

/** Corner stats are ALREADY captured by the main SportyBet scrape
 *  (scrape_fixtures.py extracts recentCorners / recentCornersAgainst /
 *  corners_avg into the sidecar — see that file's §3.9 corners model). A
 *  dedicated fetch_corners.py is therefore redundant; if one exists we run it
 *  as a best-effort supplement, but its absence is NOT a data gap (the data
 *  is already in the sidecar). Returns true (no gap) either way. */
async function runCornerFetch(): Promise<boolean> {
  const script = join(ROOT, "tools", "fetch_corners.py");
  if (!existsSync(script)) {
    process.stdout.write(
      "[stats-gapfill] fetch_corners.py not present — corners already captured by the main scrape, no gap\n"
    );
    return true;
  }
  return runDeterministicFetcher("corners", "fetch_corners.py");
}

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

  // 1. Non-Playwright FotMob xG refresh (reuses the existing off-peak path).
  try {
    const { err, stdout, stderr } = await runPythonScript(
      PYTHON_BIN,
      join(ROOT, "tools", "acquire_daily.py"),
      ["--live-xg-refresh"],
      { cwd: ROOT }
    );
    if (stdout) process.stdout.write(stdout);
    if (stderr) process.stderr.write(stderr);
    if (err) process.stderr.write(`[stats-gapfill] xg-refresh error: ${err.message}\n`);
  } catch (err) {
    process.stderr.write(`[stats-gapfill] xg-refresh threw: ${String(err)}\n`);
  }

  // 2. Deterministic Python fetchers for the spec's data categories that the
  //    Cline agents may not cover (or that are cheaper/faster deterministically).
  //    Each is best-effort; a missing script or a failure is logged, never fatal.
  //    [2026-08-05, data-gap fix] Previously only corners ran here — weather,
  //    injuries, squad availability, and referee assignments were defined in the
  //    "Stats Data to acquire" spec but never wired into the gap-fill, so the
  //    engine consumed incomplete data. Now all are invoked; the 09:15 gate
  //    reports partial coverage when any of them fail.
  const fetcherResults: Record<string, boolean> = {};
  fetcherResults.corners = await runCornerFetch();
  fetcherResults.weather = await runDeterministicFetcher("weather", "fetch_weather.py");
  fetcherResults.injuries = await runDeterministicFetcher("injuries", "fetch_injuries.py");
  fetcherResults.squad = await runDeterministicFetcher(
    "squad-availability",
    "fetch_squad_availability.py",
    ["--kaggle-dir", ".tmp/kaggle/player-scores"]
  );
  fetcherResults.referee = await runDeterministicFetcher(
    "referee-assignments",
    "fetch_referee_assignments.py"
  );
  const failedFetchers = Object.entries(fetcherResults)
    .filter(([, ok]) => !ok)
    .map(([label]) => label);
  if (failedFetchers.length > 0) {
    process.stdout.write(
      `[stats-gapfill] deterministic fetchers with gaps: ${failedFetchers.join(", ")}\n`
    );
    partial = true;
  }

  // 3. Cline CLI agents — one per fixture, SEQUENTIAL, cycling the model chain.
  const today = watDateString();
  const index = await loadSportyBetIndex(today);
  const fixtures = index?.events ?? [];
  const cline = await isClineAvailable();
  let filled = 0;

  if (cline && fixtures.length > 0) {
    mkdirSync(STATS_CACHE_DIR, { recursive: true });
    process.stdout.write(
      `[stats-gapfill] cline available — ${fixtures.length} fixture(s), sequential, model chain ${CLINE_MODEL_CHAIN.join(" → ")}\n`
    );
    for (const fixture of fixtures) {
      const key = fixture.eventId ?? `${fixture.home}-${fixture.away}`;
      const cachePath = join(STATS_CACHE_DIR, `${key}.json`);
      let result: { ok: boolean; data?: Record<string, unknown>; error?: string } | null = null;
      // Cycle the model chain: try each until one succeeds (quota fallback).
      for (const model of CLINE_MODEL_CHAIN) {
        result = await runClineAgentForFixture(fixture, model);
        if (result.ok) break;
        process.stdout.write(
          `[stats-gapfill] ${key}: model ${model} failed (${result.error ?? "unknown"}) — trying next\n`
        );
      }
      if (result?.ok && result.data) {
        try {
          writeFileSync(
            cachePath,
            JSON.stringify(
              {
                ...result.data,
                home: fixture.home,
                away: fixture.away,
                acquiredAt: new Date().toISOString(),
              },
              null,
              2
            ),
            "utf8"
          );
          filled++;
        } catch (err) {
          process.stderr.write(`[stats-gapfill] cache write failed for ${key}: ${String(err)}\n`);
          partial = true;
        }
      } else {
        partial = true;
        process.stderr.write(
          `[stats-gapfill] all models failed for ${key} — ${result?.error ?? "no result"}\n`
        );
      }
    }
  } else {
    process.stdout.write(
      cline
        ? "[stats-gapfill] no fixtures to gap-fill\n"
        : "[stats-gapfill] cline CLI not available — gap-fill degraded to deterministic fetchers only\n"
    );
  }

  // 4. Stamp the heartbeat the 09:15 gate reads.
  //    [F-04] Previously this wrote ONLY `worker_heartbeat.json`, while
  //    isStatsGapFillFreshForToday() read STATS_GAPFILL_HEARTBEAT
  //    (`.tmp/stats_gapfill_heartbeat.json`) — a file nothing in the repo ever
  //    wrote, so the 09:15 gate reported "missing or partial" even after a
  //    perfectly successful 07:00 run. Write the gate's own file too.
  const gapFillState = {
    date: today,
    fixtures: fixtures.length,
    filled,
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
    `[stats-gapfill] done in ${((Date.now() - startedAt) / 1000).toFixed(1)}s — ${filled}/${fixtures.length} fixtures filled${partial ? " (PARTIAL)" : ""}\n`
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
