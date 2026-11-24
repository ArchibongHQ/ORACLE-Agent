/** [fix plan 2026-11-23, issue 8] Agreement shadow vs engine arm — nightly, after the stats-story gate.
 *
 *  Runs `python -m tools.agreement_compare --data-root <root>/.tmp --as-of <WAT today>`, which grades both arms of
 *  every `.tmp/learning/agreement_shadow/<date>.json` with results (decided won/lost legs only), appends one row to
 *  `.tmp/learning/agreement_compare.jsonl`, and keeps `.tmp/learning/arm_state.json`: the one-way switch to the
 *  agreement arm happens only when both arms have >= 200 settled legs (ORACLE_AGREEMENT_MIN_SETTLED) AND the lower
 *  bound of the 90% fixture-bootstrap interval of the hit-rate difference is above 0. The engine reads that state
 *  on its next run (ORACLE_SELECTION_ARM=engine|agreement|auto overrides). The printed text (one line a day, plus
 *  a switch notice or the one-time ask-the-owner question) goes to Telegram once per run.
 *
 *  Fail-open: a Python failure, a timeout, missing Telegram credentials or a send error is logged and never
 *  throws into the cron daemon; the engine keeps the last arm state. Flag ORACLE_AGREEMENT_COMPARE (default on;
 *  off / false / 0 / no disables). Same shape as statsStoryGate.ts: runner, root and sender are injected. */
import { join } from "node:path";
import { flagEnabled, type PythonResult } from "./learningLoop.js";
import { watDate } from "./statsStoryGate.js";

export const AGREEMENT_COMPARE_FLAG = "ORACLE_AGREEMENT_COMPARE";
/** 10:55 WAT: after the learning loop's results fetch + settle (10:20) and the stats-story gate (10:50). */
export const AGREEMENT_COMPARE_CRON = "55 10 * * *";
export const AGREEMENT_COMPARE_NAME = "agreement-compare@10:55-WAT";
const TIMEOUT_MS = 10 * 60_000;
/** Telegram's sendMessage cap is 4096 characters. */
const TELEGRAM_MAX = 4000;

export interface AgreementCompareDeps {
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

export type AgreementCompareStatus = "disabled" | "failed" | "ok" | "sent";

export async function runAgreementCompare(
  deps: AgreementCompareDeps
): Promise<AgreementCompareStatus> {
  const log = deps.log ?? ((l: string) => process.stdout.write(l));
  if (!flagEnabled(deps.env, AGREEMENT_COMPARE_FLAG)) return "disabled";
  const today = watDate((deps.now ?? (() => new Date()))());
  let text = "";
  try {
    const r = await deps.runPython(
      deps.python,
      "-m",
      ["tools.agreement_compare", "--data-root", join(deps.root, ".tmp"), "--as-of", today],
      { cwd: deps.root, timeoutMs: TIMEOUT_MS }
    );
    if (r.stderr) process.stderr.write(r.stderr);
    if (r.err) {
      log(`[agreement-compare] FAILED — ${r.err.message}\n`);
      return "failed";
    }
    text = r.stdout.trim();
  } catch (e) {
    log(`[agreement-compare] FAILED — ${e instanceof Error ? e.message : String(e)}\n`);
    return "failed";
  }
  if (!text) {
    log("[agreement-compare] no summary printed\n");
    return "failed";
  }
  log(`${text}\n`);
  if (!deps.send) return "ok";
  try {
    await deps.send(text.length > TELEGRAM_MAX ? `${text.slice(0, TELEGRAM_MAX)}…` : text);
    return "sent";
  } catch (e) {
    log(
      `[agreement-compare] Telegram send failed (ignored) — ${e instanceof Error ? e.message : String(e)}\n`
    );
    return "ok";
  }
}
