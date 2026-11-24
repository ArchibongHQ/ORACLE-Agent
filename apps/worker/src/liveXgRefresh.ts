/** The nightly FotMob live-xG refresh — the job that keeps
 *  `.tmp/xg/fotmob_xg.json` fresh, and the reason the daily data-health line
 *  no longer reads "fotmob-xg 21.1d STALE".
 *
 *  WHY THIS FILE EXISTS (2026-10-21, owner report "fotmob-xg 21.1d STALE")
 *  `tools/acquire_daily.py --live-xg-refresh` (PR-7) was written for "its own
 *  off-peak cron slot (e.g. 02:00 WAT)" — but that slot was repurposed for the
 *  stats gap-fill on 2026-10-12 and the standalone call was never re-registered
 *  in apps/worker/src/index.ts. Nothing else writes the artifact:
 *  gapfill_daily.py only rebuilds the Understat/FBref prior (top-5 leagues), so
 *  obscure-league teams had no xG at all and the registry entry aged from the
 *  last manual run on 2026-09-30. Confirmed on disk: fotmob_xg.json mtime
 *  2026-09-30 09:38 while team_xg_table.json was rebuilt every morning.
 *
 *  Contract with the rest of the daily chain:
 *  - runs BEFORE the scrape (it enriches each team's NEXT scrape — the rolling
 *    prior is keyed by team, not by fixture), sequentially, never concurrently
 *    with another Playwright swarm (the 2026-07-05 OOM class);
 *  - bounded (LIVE_XG_TIMEOUT_MS, matches fetch_fotmob_xg's own 1500s budget
 *    plus the build_xg_table rebuild) and best-effort: a failure never takes
 *    down the chain, it is logged and the heartbeat records ok:false;
 *  - stamps `.tmp/live_xg_heartbeat.json` so a second trigger on the same WAT
 *    date (e.g. the 09:30 heartbeat re-running the chain after a miss) is a
 *    fast no-op instead of a second 13-minute browser pass. */

import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { PYTHON_BIN, ROOT } from "./workerContext.js";
import { runPythonScript, watDateString, writeHeartbeat } from "./workerUtils.js";

export const LIVE_XG_HEARTBEAT = join(ROOT, ".tmp", "live_xg_heartbeat.json");
/** fetch_fotmob_xg gets 1500s inside acquire_daily + 180s for the xG-table
 *  rebuild; the outer ceiling only exists so a hung browser cannot stall the
 *  nightly chain that has to reach the scrape and the report. */
export const LIVE_XG_TIMEOUT_MS = 32 * 60 * 1000;

interface LiveXgState {
  date?: string;
  ok?: boolean;
  elapsedMs?: number;
  at?: string;
  /** Runs today (a pre-2026-11-23 heartbeat has none: counted as 1). */
  attempts?: number;
}

/** [2026-11-23 owner decision] A failed run (e.g. a no-network boot: acquire_daily exits 3 when
 *  today's SportyBet listing got no answer) is retried ONCE on a later tick, then the day is
 *  closed: done = succeeded today, or LIVE_XG_MAX_ATTEMPTS runs today. Bounded, never a loop. */
export const LIVE_XG_MAX_ATTEMPTS = 2;

export function liveXgDoneForToday(state: LiveXgState | undefined, today: string): boolean {
  if (state?.date !== today) return false;
  return state.ok === true || (state.attempts ?? 1) >= LIVE_XG_MAX_ATTEMPTS;
}

function readLiveXgState(): LiveXgState | undefined {
  try {
    if (!existsSync(LIVE_XG_HEARTBEAT)) return undefined;
    return (JSON.parse(readFileSync(LIVE_XG_HEARTBEAT, "utf8")) as { liveXg?: LiveXgState }).liveXg;
  } catch {
    return undefined;
  }
}

/** True only when the refresh SUCCEEDED today (heartbeat verdicts). */
export function isLiveXgOkForToday(): boolean {
  const s = readLiveXgState();
  return s?.date === watDateString() && s.ok === true;
}

/** True when the refresh SUCCEEDED today, or already used its one retry today. */
export function isLiveXgFreshForToday(): boolean {
  return liveXgDoneForToday(readLiveXgState(), watDateString());
}

/** Run the standalone FotMob live-xG refresh (tools/acquire_daily.py
 *  --live-xg-refresh), then stamp the heartbeat. Best-effort end-to-end. */
export async function runLiveXgRefresh(): Promise<void> {
  if (isLiveXgFreshForToday()) {
    process.stdout.write("[live-xg] already refreshed today — skipping\n");
    return;
  }
  const startedAt = Date.now();
  process.stdout.write(`[live-xg] start ${new Date().toISOString()}\n`);
  let ok = false;
  try {
    const { stdout, stderr, err } = await runPythonScript(
      PYTHON_BIN,
      join(ROOT, "tools", "acquire_daily.py"),
      ["--live-xg-refresh"],
      { cwd: ROOT, timeoutMs: LIVE_XG_TIMEOUT_MS }
    );
    if (stdout) process.stdout.write(stdout);
    if (stderr) process.stderr.write(stderr);
    ok = !err;
    if (err) process.stderr.write(`[live-xg] refresh error: ${err.message}\n`);
  } catch (err) {
    process.stderr.write(`[live-xg] refresh threw: ${String(err)}\n`);
  }
  const prior = readLiveXgState();
  const state = {
    date: watDateString(),
    ok,
    attempts: (prior?.date === watDateString() ? (prior.attempts ?? 1) : 0) + 1,
    elapsedMs: Date.now() - startedAt,
    at: new Date().toISOString(),
  };
  writeHeartbeat("liveXg", { ...state });
  try {
    mkdirSync(dirname(LIVE_XG_HEARTBEAT), { recursive: true });
    writeFileSync(LIVE_XG_HEARTBEAT, JSON.stringify({ liveXg: state }, null, 2), "utf8");
  } catch (err) {
    process.stderr.write(`[live-xg] heartbeat write failed: ${String(err)}\n`);
  }
  process.stdout.write(
    `[live-xg] done in ${((Date.now() - startedAt) / 1000).toFixed(1)}s ${ok ? "(ok)" : "(FAILED)"}\n`
  );
}
