/** [2026-11-23 fix plan, Issue 4] Input-health preflight: a checklist run BEFORE the engine.
 *
 *  Why: on 2026-11-23 the board shipped as a plain PASS while four engine inputs were absent —
 *  `football_data_uk/features_<date>.json` (written ~3 min AFTER the engine, by onScrapeComplete),
 *  `.tmp/cs_model.json` (only refit by the 05:30 WAT cron, which never fired: the machine crashed
 *  14:16 the day before and booted 06:51), `.tmp/platform_preds/<date>.json` (nothing schedules the
 *  scraper and its Perplexity key is absent). This module:
 *   1. checks each input (`checkInputs`): ok | missing | stale | empty;
 *   2. rebuilds each rebuildable one once, with a timeout, then re-checks (`runInputPreflight`);
 *   3. writes `.tmp/input_health/<date>.json` (runtime puts it on `engineMeta.inputHealth` and the
 *      harness verdict reads `PASS (degraded inputs: ...)`);
 *   4. sends ONE Telegram line per run, only when something is still missing or was rebuilt.
 *  Fail-open throughout: nothing here can block the run. Flag ORACLE_INPUT_PREFLIGHT (default on).
 *  Pure: file system, Python runner, sender and clock are injected (statsStoryGate.ts style). */
import { join } from "node:path";
import { shouldRefitCsModel } from "./csFit.js";
import { flagEnabled, type PythonResult } from "./learningLoop.js";

export const INPUT_PREFLIGHT_FLAG = "ORACLE_INPUT_PREFLIGHT";
/** Calibration maps are rewritten nightly (10:50 WAT); older than this = stale. */
export const CALIBRATION_MAX_AGE_DAYS = 3;
/** Referee cards table (tools/compute_referee_cards.py) older than this is rebuilt before the engine. */
export const REFEREE_CARDS_MAX_AGE_DAYS = 7;
const TELEGRAM_MAX = 4000;

export type InputStatus = "ok" | "missing" | "stale" | "empty";

export interface InputCheck {
  name: string;
  path: string;
  status: InputStatus;
  rebuildable: boolean;
  /** argv after the python binary, run with cwd = root. */
  rebuildCmd: string[] | null;
  timeoutMs?: number;
  /** Produced on every normal run (not a sign of trouble when rebuilt). */
  routine?: boolean;
  rebuilt?: boolean;
  detail?: string;
}

export interface FileProbe {
  size: number;
  mtimeMs: number;
}

export interface InputHealthDeps {
  root: string;
  python: string;
  env: Record<string, string | undefined>;
  /** null when the file does not exist / cannot be read. */
  stat: (path: string) => FileProbe | null;
  readJson: (path: string) => unknown;
  writeJson: (path: string, value: unknown) => void;
  runPython: (
    python: string,
    script: string,
    args: string[],
    opts: { cwd: string; timeoutMs?: number }
  ) => Promise<PythonResult>;
  send?: (text: string) => Promise<unknown>;
  log?: (line: string) => void;
  now?: () => Date;
  csFitDays?: number;
}

export interface SidecarCoverage {
  listed: number | null;
  captured: number | null;
}

export interface InputHealthResult {
  date: string;
  at: string;
  checks: InputCheck[];
  degraded: string[];
  rebuilt: string[];
  sportybet: SidecarCoverage;
  message: string | null;
}

const DAY_MS = 86_400_000;

function fileStatus(probe: FileProbe | null, emptyBelow = 3): InputStatus {
  if (!probe) return "missing";
  return probe.size < emptyBelow ? "empty" : "ok";
}

/** The checklist. Pure: reads only through `deps.stat` / `deps.readJson`. */
export function checkInputs(
  date: string,
  deps: Pick<InputHealthDeps, "root" | "stat" | "readJson" | "now" | "csFitDays">
): InputCheck[] {
  const tmp = join(deps.root, ".tmp");
  const nowMs = (deps.now ?? (() => new Date()))().getTime();

  const featuresPath = join(tmp, "football_data_uk", `features_${date}.json`);
  const csPath = join(tmp, "cs_model.json");
  const cs = deps.stat(csPath);
  const csStatus: InputStatus = !cs
    ? "missing"
    : shouldRefitCsModel(cs.mtimeMs, nowMs, deps.csFitDays ?? 7)
      ? "stale"
      : fileStatus(cs);

  const predsPath = join(tmp, "platform_preds", `${date}.json`);
  let predsStatus = fileStatus(deps.stat(predsPath));
  if (predsStatus === "ok") {
    const body = deps.readJson(predsPath);
    if (!body || typeof body !== "object" || Object.keys(body).length === 0) predsStatus = "empty";
  }

  // [2026-11-30] Nothing scheduled tools/compute_referee_cards.py; on 30 Nov it was run by hand at
  // 06:22, after the 05:27 engine. Rebuild when missing or older than a week (football_data_features
  // reads it, so it sits before fd_features in the list below).
  const refPath = join(tmp, "oracle-store", "referee_cards.json");
  const ref = deps.stat(refPath);
  const refStatus: InputStatus = !ref
    ? "missing"
    : (nowMs - ref.mtimeMs) / DAY_MS > REFEREE_CARDS_MAX_AGE_DAYS
      ? "stale"
      : fileStatus(ref);

  const calPath = join(tmp, "stats_calibration.json");
  const cal = deps.stat(calPath);
  const calStatus: InputStatus = !cal
    ? "missing"
    : (nowMs - cal.mtimeMs) / DAY_MS > CALIBRATION_MAX_AGE_DAYS
      ? "stale"
      : fileStatus(cal);

  return [
    {
      name: "referee_cards",
      path: refPath,
      status: refStatus,
      rebuildable: true,
      rebuildCmd: ["-m", "tools.compute_referee_cards"],
      timeoutMs: 120_000,
      routine: true,
    },
    {
      name: "fd_features",
      path: featuresPath,
      status: fileStatus(deps.stat(featuresPath)),
      rebuildable: true,
      rebuildCmd: [
        "-m",
        "tools.football_data_features",
        "--data-root",
        ".tmp",
        "--slate",
        ".tmp/fixtures/sportybet_today.json",
        "--as-of",
        date,
      ],
      timeoutMs: 120_000,
      routine: true,
    },
    {
      name: "cs_model",
      path: csPath,
      status: csStatus,
      rebuildable: true,
      rebuildCmd: [
        "-m",
        "tools.hfpts_cs_model",
        "fit",
        "--as-of",
        date,
        "--out",
        csPath,
        "--data-root",
        tmp,
      ],
      timeoutMs: 10 * 60_000,
    },
    {
      name: "platform_preds",
      path: predsPath,
      status: predsStatus,
      // CLAUDE.md rule 6: no provider key is never a blocked state — Google AI Mode last tier.
      rebuildable: true,
      rebuildCmd: [
        join(deps.root, "tools", "scrape_platform_predictions.py"),
        date,
        "--via",
        "google-ai-mode",
        "--budget-s",
        "120",
      ],
      timeoutMs: 180_000,
    },
    {
      name: "stats_gapfill",
      path: join(tmp, "stats", `${date}_gapfill_summary.json`),
      status: fileStatus(deps.stat(join(tmp, "stats", `${date}_gapfill_summary.json`))),
      rebuildable: false,
      rebuildCmd: null,
    },
    {
      name: "calibration_maps",
      path: calPath,
      status: calStatus,
      rebuildable: false,
      rebuildCmd: null,
    },
  ];
}

/** SportyBet API listing total vs events captured, from today's sidecar `coverage` block. */
export function sidecarCoverage(sidecar: unknown, date: string): SidecarCoverage {
  const s = (sidecar ?? {}) as { date?: unknown; coverage?: Record<string, unknown> };
  if (s.date !== date || !s.coverage) return { listed: null, captured: null };
  const num = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : null);
  return { listed: num(s.coverage.apiTotalNum), captured: num(s.coverage.eventsForDate) };
}

/** The one Telegram line, or null when every input is ok and nothing non-routine was rebuilt. */
export function formatInputHealthLine(
  date: string,
  checks: InputCheck[],
  sportybet: SidecarCoverage
): string | null {
  const missing = checks.filter((c) => c.status !== "ok");
  const rebuilt = checks.filter((c) => c.rebuilt && !c.routine);
  if (missing.length === 0 && rebuilt.length === 0) return null;
  const parts: string[] = [];
  if (rebuilt.length > 0) parts.push(`rebuilt: ${rebuilt.map((c) => c.name).join(", ")}`);
  parts.push(
    missing.length > 0
      ? `missing after rebuild: ${missing
          .map((c) => `${c.name} (${c.status}${c.detail ? `, ${c.detail}` : ""})`)
          .join("; ")}`
      : "all inputs OK"
  );
  if (sportybet.listed !== null && sportybet.captured !== null) {
    parts.push(`SportyBet listed ${sportybet.listed}, captured ${sportybet.captured}`);
  }
  return `INPUT HEALTH ${date}: ${parts.join("; ")}`;
}

function lastLine(text: string): string {
  const lines = text.trim().split(/\r?\n/);
  return (lines[lines.length - 1] ?? "").slice(0, 160);
}

/** Check → rebuild once → re-check → record → (maybe) one Telegram line. Never throws. */
export async function runInputPreflight(
  date: string,
  deps: InputHealthDeps
): Promise<InputHealthResult | null> {
  const log = deps.log ?? ((l: string) => process.stdout.write(l));
  if (!flagEnabled(deps.env, INPUT_PREFLIGHT_FLAG)) return null;
  const sidecar = deps.readJson(join(deps.root, ".tmp", "fixtures", "sportybet_today.json"));
  const sportybet = sidecarCoverage(sidecar, date);

  const first = checkInputs(date, deps);
  const notes = new Map<string, string>();
  for (const c of first) {
    if (c.status === "ok" || !c.rebuildable || !c.rebuildCmd) continue;
    const [script, ...args] = c.rebuildCmd;
    try {
      const r = await deps.runPython(deps.python, script as string, args, {
        cwd: deps.root,
        timeoutMs: c.timeoutMs,
      });
      if (r.err) notes.set(c.name, `rebuild failed: ${lastLine(r.err.message)}`);
      else if (r.stdout.trim()) notes.set(c.name, lastLine(r.stdout));
    } catch (e) {
      notes.set(c.name, `rebuild failed: ${e instanceof Error ? e.message : String(e)}`);
    }
  }

  const before = new Map(first.map((c) => [c.name, c.status]));
  const checks = checkInputs(date, deps).map((c) => {
    const wasBad = before.get(c.name) !== "ok";
    const out: InputCheck = { ...c, rebuilt: wasBad && c.rebuildable && c.status === "ok" };
    const note = notes.get(c.name);
    if (c.status !== "ok" && note) out.detail = note;
    return out;
  });
  const degraded = checks.filter((c) => c.status !== "ok").map((c) => c.name);
  const rebuilt = checks.filter((c) => c.rebuilt).map((c) => c.name);
  const message = formatInputHealthLine(date, checks, sportybet);
  const result: InputHealthResult = {
    date,
    at: (deps.now ?? (() => new Date()))().toISOString(),
    checks,
    degraded,
    rebuilt,
    sportybet,
    message,
  };
  try {
    deps.writeJson(join(deps.root, ".tmp", "input_health", `${date}.json`), result);
  } catch (e) {
    log(
      `[input-health] record write failed (ignored) — ${e instanceof Error ? e.message : String(e)}\n`
    );
  }
  log(
    `[input-health] ${date}: degraded=[${degraded.join(", ")}] rebuilt=[${rebuilt.join(", ")}]\n`
  );
  if (message && deps.send) {
    try {
      await deps.send(
        message.length > TELEGRAM_MAX ? `${message.slice(0, TELEGRAM_MAX)}…` : message
      );
    } catch (e) {
      log(
        `[input-health] Telegram send failed (ignored) — ${e instanceof Error ? e.message : String(e)}\n`
      );
    }
  }
  return result;
}
