/** [2026-10-11 L16] Learning data loop — scheduling logic (spec §16.9-§16.10, §23.13).
 *
 *  Three steps, all thin wrappers over the Python tools that own the work:
 *   1. closing-odds capture (`tools/settlement/closing_odds.py`) — runs INSIDE the existing
 *      5-min `closing-odds-sweep` tick (dailyAcquisition.ts `closingOddsSweepJob`), not as a
 *      parallel cron. For every fixture in today's `method_<date>.json` kicking off in the next
 *      20 min it records the live price of every scored candidate's booked outcome to
 *      `.tmp/closing_odds/<date>.jsonl`. Flag: ORACLE_CLOSING_ODDS (default ON).
 *   2. nightly learning (`LEARNING_LOOP_CRON`): `tools/fetch_results.py --date` (real results by event id ->
 *      `.tmp/results/results_<date>.json`, passed on as --recorded-results) then
 *      `tools/settle_daily.py --method ... --learning`
 *      for yesterday (and the day before, to pick up late results / closes) appends EVERY
 *      analysed fixture's candidates to `.tmp/learning/outcomes.jsonl`, then
 *      `python -m tools.settlement.fit_method_state` refits `contract/method_state.json`.
 *      Flag: ORACLE_LEARNING_LOOP (default ON).
 *   3. the promotion report (`tools/settlement/promotion_report.py`, §23.13 WS9-F): the same
 *      nightly tick applies `markets_promotion` to the markets' settled n / model log-loss vs
 *      the de-vigged fair / ROI so the shadow markets' evidence is in the log beside the fit.
 *      Reporting only — it writes nothing and never changes the returned status. Runs when the
 *      outcomes store exists (this module's other optional inputs are gated the same way).
 *
 *  Dependency-free on purpose (no workerContext / storage imports) so the decisions are unit
 *  testable; the real `runPython`, ROOT and PYTHON_BIN are injected by the caller. Every function
 *  here fails soft: a missing file or a Python failure is logged and returns a status, it never
 *  throws into the cron daemon. */
import { existsSync, mkdirSync } from "node:fs";
import { join } from "node:path";

/** Env flag names. */
export const CLOSING_ODDS_FLAG = "ORACLE_CLOSING_ODDS";
export const LEARNING_LOOP_FLAG = "ORACLE_LEARNING_LOOP";
/** v7 model nightly fit (plan §5, Phase 3). OFF unless explicitly "on" (unlike the other flags). */
export const V7_MODEL_FIT_FLAG = "ORACLE_V7_MODEL_FIT";

/** True only when ORACLE_V7_MODEL_FIT is "on" (case-insensitive): default off. */
export function v7ModelFitEnabled(env: Record<string, string | undefined>): boolean {
  return env[V7_MODEL_FIT_FLAG]?.trim().toLowerCase() === "on";
}

/** Nightly job, 10:20 WAT: after the 09:30 scrape has landed the sidecar whose
 *  `recentMatchDetails` carry yesterday's final scores, and after resolve-yesterday (10:00). */
export const LEARNING_LOOP_CRON = "20 10 * * *";
export const LEARNING_LOOP_NAME = "learning-loop@10:20-WAT";

/** Capture window (minutes before kickoff) — the Python default, kept explicit here. */
export const CLOSING_WINDOW_MIN = 20;
const TIMEOUT_MS = 10 * 60_000;

type EnvLike = Record<string, string | undefined>;

/** ON unless explicitly switched off ("off" | "false" | "0" | "no", case-insensitive). */
export function flagEnabled(env: EnvLike, name: string): boolean {
  const v = env[name]?.trim().toLowerCase();
  return !(v === "off" || v === "false" || v === "0" || v === "no");
}

export const methodFilePath = (root: string, date: string): string =>
  join(root, ".tmp", "oracle_engine", `method_${date}.json`);

export const resultsFilePath = (root: string, date: string): string =>
  join(root, ".tmp", "results", `results_${date}.json`);

/** The learning-loop outcome store (`learning.OUTCOMES_PATH`): every graded candidate row. */
export const outcomesFilePath = (root: string): string =>
  join(root, ".tmp", "learning", "outcomes.jsonl");

/** `[settle] <date> graded=<n> candidates=<n> no_result=<n>` (settle_daily.py --quiet). */
export function parseSettleSummary(stdout: string): { graded: number; candidates: number } | null {
  const m = /graded=(\d+)\s+candidates=(\d+)/.exec(stdout);
  return m ? { graded: Number(m[1]), candidates: Number(m[2]) } : null;
}

export interface PythonResult {
  err: Error | null;
  stdout: string;
  stderr: string;
}

export interface LoopDeps {
  root: string;
  python: string;
  env: EnvLike;
  runPython: (
    python: string,
    script: string,
    args: string[],
    opts: { cwd: string; timeoutMs?: number }
  ) => Promise<PythonResult>;
  exists?: (path: string) => boolean;
  /** Test seam for creating the scoreboard folder (default: recursive mkdirSync). */
  mkdir?: (path: string) => void;
  log?: (line: string) => void;
  /** Test seam for "today" (default: the real clock). */
  now?: () => Date;
}

export type ClosingCaptureStatus = "disabled" | "no-method" | "ok" | "failed";

/** One closing-odds capture tick for `date` (the WAT board date). */
export async function runMethodClosingCapture(
  date: string,
  deps: LoopDeps,
  now: Date = new Date()
): Promise<ClosingCaptureStatus> {
  const log = deps.log ?? ((l: string) => process.stdout.write(l));
  if (!flagEnabled(deps.env, CLOSING_ODDS_FLAG)) return "disabled";
  const method = methodFilePath(deps.root, date);
  if (!(deps.exists ?? existsSync)(method)) return "no-method";
  const r = await deps.runPython(
    deps.python,
    join(deps.root, "tools", "settlement", "closing_odds.py"),
    [
      "--method",
      method,
      "--date",
      date,
      "--now",
      now.toISOString(),
      "--window-min",
      String(CLOSING_WINDOW_MIN),
    ],
    { cwd: deps.root, timeoutMs: TIMEOUT_MS }
  );
  if (r.stderr) process.stderr.write(r.stderr);
  if (r.err) {
    log(`[closing-odds] method capture FAILED — ${r.err.message}\n`);
    return "failed";
  }
  if (r.stdout.trim()) log(r.stdout.endsWith("\n") ? r.stdout : `${r.stdout}\n`);
  return "ok";
}

const SCOREBOARD_TIMEOUT_MS = 5 * 60_000;

/** `date` (YYYY-MM-DD) shifted by `days` calendar days, in UTC. */
function shiftDate(date: string, days: number): string {
  const d = new Date(`${date}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

/** Scoreboard over the 30 days ending `yesterday` (today minus 30 .. yesterday). Fail-open:
 *  any failure or timeout is logged as a warning and never changes the loop's status. */
async function runScoreboardStep(
  yesterday: string | undefined,
  deps: LoopDeps,
  log: (line: string) => void
): Promise<void> {
  if (!yesterday) return;
  try {
    const outDir = join(deps.root, ".tmp", "scoreboard");
    (deps.mkdir ?? ((p: string) => void mkdirSync(p, { recursive: true })))(outDir);
    const r = await deps.runPython(
      deps.python,
      "-m",
      [
        "tools.scoreboard",
        "--data-root",
        join(deps.root, ".tmp"),
        "--from",
        shiftDate(yesterday, -29),
        "--to",
        yesterday,
        "--out",
        join(outDir, `scoreboard_${yesterday}.json`),
      ],
      { cwd: deps.root, timeoutMs: SCOREBOARD_TIMEOUT_MS }
    );
    if (r.stderr) process.stderr.write(r.stderr);
    if (r.err) log(`[learning] WARN scoreboard FAILED — ${r.err.message}\n`);
    else if (r.stdout.trim()) log(r.stdout.endsWith("\n") ? r.stdout : `${r.stdout}\n`);
  } catch (e) {
    log(`[learning] WARN scoreboard FAILED — ${e instanceof Error ? e.message : String(e)}\n`);
  }
}

/** One fail-open `python -m <module>` step: a failure or timeout is logged and never changes the status. */
async function runModuleStep(
  name: string,
  args: string[],
  timeoutMs: number,
  deps: LoopDeps,
  log: (line: string) => void
): Promise<void> {
  try {
    const r = await deps.runPython(deps.python, "-m", args, { cwd: deps.root, timeoutMs });
    if (r.stderr) process.stderr.write(r.stderr);
    if (r.err) log(`[learning] WARN ${name} FAILED — ${r.err.message}\n`);
    else if (r.stdout.trim()) log(r.stdout.endsWith("\n") ? r.stdout : `${r.stdout}\n`);
  } catch (e) {
    log(`[learning] WARN ${name} FAILED — ${e instanceof Error ? e.message : String(e)}\n`);
  }
}

/** v6 nightly shadow steps (all fail-open): football-data team map, calibration refit, shadow log. */
async function runV6ShadowSteps(deps: LoopDeps, log: (line: string) => void): Promise<void> {
  const data = join(deps.root, ".tmp");
  const wat = new Date((deps.now ?? (() => new Date()))().getTime() + 3_600_000);
  const today = wat.toISOString().slice(0, 10);
  await runModuleStep(
    "team map",
    [
      "tools.football_data_team_map",
      "--data-root",
      data,
      "--slates-root",
      join(data, "fixtures", "archive"),
      "--results-root",
      join(data, "results"),
      "--as-of",
      today,
    ],
    5 * 60_000,
    deps,
    log
  );
  await runModuleStep(
    "calibration refit",
    ["tools.hfpts_calibration", "fit", "--data-root", data, "--as-of", today, "--min-days", "7"],
    10 * 60_000,
    deps,
    log
  );
  if (v7ModelFitEnabled(deps.env)) {
    await runModuleStep(
      "v7 model fit",
      [
        "tools.hfpts_model_v7",
        "fit",
        "--data-root",
        data,
        "--as-of",
        today,
        "--out",
        join(data, "hfpts_model_v7.json"),
        "--min-days",
        "7",
      ],
      45 * 60_000,
      deps,
      log
    );
  }
  await runModuleStep(
    "v6 shadow",
    ["tools.v6_shadow", "--data-root", data, "--dates", "D-1..D-8"],
    10 * 60_000,
    deps,
    log
  );
  // D1 (2026-11-30, shadow): grade the price blend's shadow picks against the live ones; never switches it on
  await runModuleStep(
    "d1 monitor",
    [
      "tools.d1_monitor",
      "--results-dir",
      join(data, "results"),
      "--store",
      join(data, "oracle-store"),
    ],
    5 * 60_000,
    deps,
    log
  );
  // D6 (2026-11-30, shadow): grade the cards / congestion / injuries would-be picks; never switches a factor on
  await runModuleStep(
    "d6 monitor",
    [
      "tools.d6_monitor",
      "--results-dir",
      join(data, "results"),
      "--store",
      join(data, "oracle-store"),
    ],
    5 * 60_000,
    deps,
    log
  );
}

/** [stats-v1, PR 5] Alert lines in `tools.stats_clv` stdout: `ALERT: <text>`. */
export function parseStatsClvAlerts(stdout: string): string[] {
  return stdout
    .split("\n")
    .map((l) => l.trim())
    .filter((l) => l.startsWith("ALERT: "))
    .map((l) => l.slice("ALERT: ".length));
}

/** Per-leg CLV roll-up per story for `date` (`python -m tools.stats_clv`, runs after the closing snapshots
 *  and settlement). Returns the alert texts (rolling 100-leg CLV below 0); alert only, nothing is suspended.
 *  Fail-open: a Python failure is logged and returns []. */
export async function runStatsClvStep(date: string, deps: LoopDeps): Promise<string[]> {
  const log = deps.log ?? ((l: string) => process.stdout.write(l));
  try {
    const r = await deps.runPython(
      deps.python,
      "-m",
      ["tools.stats_clv", "--data-root", join(deps.root, ".tmp"), "--as-of", date],
      { cwd: deps.root, timeoutMs: SCOREBOARD_TIMEOUT_MS }
    );
    if (r.stderr) process.stderr.write(r.stderr);
    if (r.err) {
      log(`[learning] WARN stats CLV FAILED — ${r.err.message}\n`);
      return [];
    }
    if (r.stdout.trim()) log(r.stdout.endsWith("\n") ? r.stdout : `${r.stdout}\n`);
    return parseStatsClvAlerts(r.stdout);
  } catch (e) {
    log(`[learning] WARN stats CLV FAILED — ${e instanceof Error ? e.message : String(e)}\n`);
    return [];
  }
}

export type LearningStatus = "disabled" | "ok" | "partial" | "failed";

/** The nightly settle -> fit chain. `dates` are board dates (newest first), each settled
 *  when its method file exists. The fit runs once, after the last settle. */
export async function runLearningLoop(dates: string[], deps: LoopDeps): Promise<LearningStatus> {
  const log = deps.log ?? ((l: string) => process.stdout.write(l));
  if (!flagEnabled(deps.env, LEARNING_LOOP_FLAG)) return "disabled";
  const exists = deps.exists ?? existsSync;
  const sidecar = join(deps.root, ".tmp", "fixtures", "sportybet_today.json");
  let settled = 0;
  let failed = 0;
  let empty = 0;
  let fetchFailed = 0;
  for (const date of dates) {
    const method = methodFilePath(deps.root, date);
    if (!exists(method)) {
      log(`[learning] ${date}: no method file — skipped\n`);
      continue;
    }
    // Fetch real results by event id first (the sidecar alone matched 0 of 72 fixtures).
    const fetched = await deps.runPython(
      deps.python,
      join(deps.root, "tools", "fetch_results.py"),
      ["--date", date],
      { cwd: deps.root, timeoutMs: TIMEOUT_MS }
    );
    if (fetched.stderr) process.stderr.write(fetched.stderr);
    if (fetched.err) {
      fetchFailed++;
      log(`[learning] ${date}: results fetch FAILED — ${fetched.err.message}\n`);
    } else if (fetched.stdout.trim())
      log(fetched.stdout.endsWith("\n") ? fetched.stdout : `${fetched.stdout}\n`);
    const args = ["--method", method, "--date", date, "--learning", "--quiet"];
    const recorded = resultsFilePath(deps.root, date);
    if (exists(recorded)) args.push("--recorded-results", recorded);
    if (exists(sidecar)) args.push("--sidecar-results", sidecar);
    const r = await deps.runPython(deps.python, join(deps.root, "tools", "settle_daily.py"), args, {
      cwd: deps.root,
      timeoutMs: TIMEOUT_MS,
    });
    if (r.stderr) process.stderr.write(r.stderr);
    if (r.err) {
      failed++;
      log(`[learning] ${date}: settle FAILED — ${r.err.message}\n`);
    } else {
      settled++;
      if (r.stdout.trim()) log(r.stdout.endsWith("\n") ? r.stdout : `${r.stdout}\n`);
      const sum = parseSettleSummary(r.stdout);
      if (!sum) {
        // --quiet always prints the `[settle] ... graded= candidates=` line; its absence means the
        // run's outcome is unknown, so the night must not report a clean "ok".
        empty++;
        log(`[learning] ${date}: settle printed no parseable summary line — partial
`);
      } else if (sum.graded === 0 && sum.candidates > 0) {
        empty++;
        log(
          `[learning] ${date}: 0 graded of ${sum.candidates} candidates — results source empty\n`
        );
      }
    }
  }
  await runV6ShadowSteps(deps, log);
  await runScoreboardStep(dates[0], deps, log);
  // Fit even when only some days settled: it reads the whole dataset, not the new rows.
  const fit = await deps.runPython(
    deps.python,
    join(deps.root, "tools", "settlement", "fit_method_state.py"),
    [],
    { cwd: deps.root, timeoutMs: TIMEOUT_MS }
  );
  if (fit.stderr) process.stderr.write(fit.stderr);
  if (fit.err) {
    log(`[learning] fit FAILED — ${fit.err.message}\n`);
    return "failed";
  }
  if (fit.stdout.trim()) log(fit.stdout.endsWith("\n") ? fit.stdout : `${fit.stdout}\n`);
  // §23.13 (WS9-F item 7): the promotion report rides the same nightly tick. It is read-only
  // over the outcomes store, so a failure here is LOGGED but never changes the status above —
  // the loop's status stays about settling, and reporting cannot fail the night's learning.
  const store = outcomesFilePath(deps.root);
  if (exists(store)) {
    const promo = await deps.runPython(
      deps.python,
      join(deps.root, "tools", "settlement", "promotion_report.py"),
      [
        "--store",
        store,
        "--write-state",
        join(deps.root, "contract", "method_state.json"),
        "--write-slip-promotion",
      ],
      { cwd: deps.root, timeoutMs: TIMEOUT_MS }
    );
    if (promo.stderr) process.stderr.write(promo.stderr);
    if (promo.err) log(`[learning] promotion report FAILED — ${promo.err.message}\n`);
    else if (promo.stdout.trim())
      log(promo.stdout.endsWith("\n") ? promo.stdout : `${promo.stdout}\n`);
  }
  if (failed > 0) return settled === 0 ? "failed" : "partial";
  return empty > 0 || fetchFailed > 0 ? "partial" : "ok";
}

export interface HealthVerdict {
  status: "OK" | "WARN" | "FAIL" | "ERROR";
  /** Every check that is not OK (WARN + FAIL + ERROR) — for the log line. */
  failing: string[];
  /** Only the checks that are FAIL or ERROR — for the Telegram alert suffix.
   *  [2026-10-13] A FAIL alert used to list WARN checks too (e.g. cold-start
   *  panel_values), which read as failures. */
  failed: string[];
}

/** Run `tools/learning_health_check.py --json` for a board date and reduce it to a status and the
 *  names of the checks that are not OK. Never throws; an unreadable verdict is "ERROR". */
export async function runLearningHealthCheck(date: string, deps: LoopDeps): Promise<HealthVerdict> {
  const r = await deps.runPython(
    deps.python,
    join(deps.root, "tools", "learning_health_check.py"),
    ["--root", deps.root, "--date", date, "--json"],
    { cwd: deps.root, timeoutMs: TIMEOUT_MS }
  );
  try {
    const v = JSON.parse(r.stdout) as {
      status?: string;
      checks?: Array<{ name?: string; status?: string }>;
    };
    const status =
      v.status === "OK" || v.status === "WARN" || v.status === "FAIL" ? v.status : "ERROR";
    const checks = (v.checks ?? []).map((c) => ({
      name: String(c.name),
      status: String(c.status),
    }));
    const failing = checks.filter((c) => c.status !== "OK").map((c) => c.name);
    const failed = checks
      .filter((c) => c.status === "FAIL" || c.status === "ERROR")
      .map((c) => c.name);
    return { status, failing, failed };
  } catch {
    return { status: "ERROR", failing: [], failed: [] };
  }
}
