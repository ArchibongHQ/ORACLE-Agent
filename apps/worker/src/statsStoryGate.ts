/** [PR 4b] stats-v1 per-story gate — nightly, after the learning loop has fetched results and settled.
 *
 *  Runs `python -m tools.stats_story_gate --data-root <root>/.tmp --as-of <WAT today>`, which reads the
 *  method files dated before today, writes `.tmp/stats_story_state.json` (suspended stories; the engine
 *  subtracts them from slips.stats.live_stories) and `.tmp/stats_calibration.json` (per-story maps), and
 *  prints one summary line per story. That text goes to Telegram once per run.
 *
 *  Fail-open: a Python failure, a timeout, missing Telegram credentials or a send error is logged and
 *  never throws into the cron daemon; the engine keeps the last state / no maps. Flag ORACLE_STATS_GATE
 *  (default on). Dependency-free like learningLoop.ts: the real runner, root and sender are injected. */
import { join } from "node:path";
import { flagEnabled, type PythonResult } from "./learningLoop.js";

export const STATS_GATE_FLAG = "ORACLE_STATS_GATE";
/** 10:50 WAT: after resolve-yesterday (10:00) and the learning loop's results fetch + settle (10:20). */
export const STATS_GATE_CRON = "50 10 * * *";
export const STATS_GATE_NAME = "stats-story-gate@10:50-WAT";
const TIMEOUT_MS = 10 * 60_000;
/** Telegram's sendMessage cap is 4096 characters. */
const TELEGRAM_MAX = 4000;

export interface StatsGateDeps {
  root: string;
  python: string;
  env: Record<string, string | undefined>;
  runPython: (
    python: string,
    script: string,
    args: string[],
    opts: { cwd: string; timeoutMs?: number }
  ) => Promise<PythonResult>;
  /** Sends the summary (Telegram); absent = no credentials. */
  send?: (text: string) => Promise<unknown>;
  log?: (line: string) => void;
  now?: () => Date;
}

export type StatsGateStatus = "disabled" | "failed" | "ok" | "sent";

/** WAT (UTC+1) calendar date of `d`. */
export function watDate(d: Date): string {
  return new Date(d.getTime() + 3_600_000).toISOString().slice(0, 10);
}

export async function runStatsStoryGate(deps: StatsGateDeps): Promise<StatsGateStatus> {
  const log = deps.log ?? ((l: string) => process.stdout.write(l));
  if (!flagEnabled(deps.env, STATS_GATE_FLAG)) return "disabled";
  const today = watDate((deps.now ?? (() => new Date()))());
  let text = "";
  try {
    const r = await deps.runPython(
      deps.python,
      "-m",
      ["tools.stats_story_gate", "--data-root", join(deps.root, ".tmp"), "--as-of", today],
      { cwd: deps.root, timeoutMs: TIMEOUT_MS }
    );
    if (r.stderr) process.stderr.write(r.stderr);
    if (r.err) {
      log(`[stats-gate] FAILED — ${r.err.message}\n`);
      return "failed";
    }
    text = r.stdout.trim();
  } catch (e) {
    log(`[stats-gate] FAILED — ${e instanceof Error ? e.message : String(e)}\n`);
    return "failed";
  }
  if (!text) {
    log("[stats-gate] no summary printed\n");
    return "failed";
  }
  log(`${text}\n`);
  if (!deps.send) return "ok";
  try {
    await deps.send(text.length > TELEGRAM_MAX ? `${text.slice(0, TELEGRAM_MAX)}…` : text);
    return "sent";
  } catch (e) {
    log(
      `[stats-gate] Telegram send failed (ignored) — ${e instanceof Error ? e.message : String(e)}\n`
    );
    return "ok";
  }
}
