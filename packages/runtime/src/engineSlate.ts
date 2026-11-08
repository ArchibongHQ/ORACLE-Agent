/**
 * [2026-10-04 P8 / rewritten 2026-10-11 W5b] The ONE facade every board caller
 * uses to get a slate. A PYTHON engine is the only decider.
 *
 * Plain English: callers ask this file for "today's board". The HFPTS engine
 * (`tools.hfpts_selection_engine`, the default since 2026-10-28) decides it. If
 * it fails in ANY way, the deprecated engine (`tools.oracle_engine`) is run ONCE
 * for that day (D7; the cause rides on `engineMeta.warnings` and an alert); if
 * both fail the answer is a NO-BET card plus an operator alert - the old TS
 * engine is never asked to invent a board (owner decision D20a). An OPTIONAL
 * second program (`tools/oracle_verify`, only when ORACLE_VERIFIER is on, D4)
 * re-derives the picks and checks them: a disagreeing pick is removed; if the
 * verifier itself breaks, the picks ship stamped UNVERIFIED with an alert.
 * Off (the default) the board ships as the engine decided it. Nothing is silent.
 *
 * ── PUBLIC API ────────────────────────────────────────────────────────────────
 *
 *   type   SlateResult            = OracleBetMarketSlate & EngineSlateStamp
 *   type   EngineSlateStamp       - optional provenance keys a slate may carry
 *                                   (engine, engineMeta, verifier, engineAlerts,
 *                                   engineFailure, methodSlips, top39, reserves...)
 *   type   PythonEngineSlate      - a slate as Python writes it (schema shape)
 *   type   EngineFailureCause     = "exit" | "timeout" | "spawn" | "schema" | "contract"
 *   type   AnalystMode            = "on" | "off" | "replay"
 *   type   SpawnFn / EngineChild  - injectable child-process seam (tests)
 *   type   EngineSpawnResult / VerifierSpawnResult / VerifierOutput / VerifierSummary
 *   type   EngineValidation, RunEngineSlateOpts, EngineSlateRun, EngineRunRecord
 *
 *   const  ENGINE_DEFAULT_TIMEOUT_MS = 15 min · VERIFIER_DEFAULT_TIMEOUT_MS = 5 min
 *   const  PYTHON_EXIT_MEANING       - 0 ok · 2 bad args/inputs · 3 invalid slate · 4 crash
 *
 *   fn     spawnPythonEngine(opts)   - `python -m <HFPTS or legacy module> run ...`
 *   fn     spawnVerifier(opts)       - `python -m tools.oracle_verify ...` (same python,
 *                                      cwd, timeout + process-tree kill)
 *   fn     killProcessTree(pid)
 *   fn     validateEngineSlate / contractViolations
 *   fn     pythonSlateToResult(py)   - the documented Python->TS adapter
 *   fn     engineFailureSlate(...)   - the NO-BET card for a Python failure
 *   fn     applyVerifierVerdicts(...) - DROP removes, SAFETY_ONLY / ENGINE_MISMATCH /
 *                                      UNVERIFIED label (pure)
 *   fn     loadPythonSlateFromDisk() - display-only read of a finished run
 *   fn     runEngineSlate(opts)
 *
 * ── MODES (EngineMode from engineSeam.ts) ────────────────────────────────────
 *   hfpts   DEFAULT. HFPTS engine, one fallback shot at the deprecated engine.
 *   python  The deprecated engine on its own (logs a deprecation line).
 *   ts, shadow  RETIRED (D20a). Still readable from ORACLE_ENGINE for back-compat;
 *           each logs a deprecation warning and behaves exactly like `python`.
 *           `tsRun` is accepted for call compatibility and NEVER called.
 *
 * ── FAILURE MODES (all stated, none silent) ──────────────────────────────────
 *   Python fails (spawn / exit / timeout / bad slate / contract)
 *       -> NO-BET slate (`noBet: true`, `noBetCause: "ENGINE_FAILURE ..."`,
 *          `engineFailure`), an operational alert, `recordRun(ok:false)`.
 *   Verifier says DROP for a pick  -> removed from the board and every slip.
 *   Verifier mode SAFETY_ONLY / ENGINE_MISMATCH -> picks that passed the safety
 *          checks ship with `verifierLabel` + an alert.
 *   Verifier crashes / times out / writes unreadable output / method file missing
 *       -> engine picks ship labelled `verifierLabel: "UNVERIFIED"` + an alert.
 *   Clean path: verifier exit 0 AND "ALL CHECKS PASS" on stdout.
 *
 * ── VALIDATION ORDER ─────────────────────────────────────────────────────────
 *   Both the JSON schema (contract/slate.schema.json, ajv 2020 - the same
 *   validator slateContract.test.ts uses) and the owner-rule contract checks
 *   run. Any contract violation => cause "contract" (the more specific, owner-
 *   facing reason, e.g. "Under leg shipped" beats "row/3 must match pattern");
 *   otherwise any schema error => cause "schema". The violations list carries both.
 */
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, rmSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import {
  CONTRACT_VERSION,
  MARKET_TYPE_SET,
  type OracleBetCandidate,
  type OracleBetMarketSlate,
} from "@oracle/engine";
import AjvModule, { type ErrorObject, type ValidateFunction } from "ajv/dist/2020.js";
import {
  type EngineMode,
  engineOutDir,
  HFPTS_ENGINE_MODULE,
  LEGACY_ENGINE_MODULE,
  verifierEnabled,
} from "./engineSeam.js";
import { ALERT_PREFIX } from "./pipelineAlerts.js";
import type { ShadowDiff } from "./shadowDiff.js";
import {
  type ActiveMethod,
  type MethodFileLike,
  type MethodSlips,
  methodLegIndex,
  methodSlipsOf,
  setActiveMethod,
} from "./slipPolicy.js";

// ── Types ───────────────────────────────────────────────────────────────────

export type EngineFailureCause = "exit" | "timeout" | "spawn" | "schema" | "contract";
export type AnalystMode = "on" | "off" | "replay";

/** Provenance block the schema requires on a Python slate (`engineMeta`). */
export interface EngineMeta {
  engine: "ts" | "python";
  schemaVersion: string;
  analystStatus: "on" | "partial" | "unavailable" | "off" | "replay";
  inputsHash: string;
  engineVersion?: string;
  /** [2026-10-28] `"hfpts"` on a slate the HFPTS engine wrote (the schema's `engine`
   *  enum stays `"python"`, so the real id rides here); absent = the old engine. */
  engineId?: string;
  [k: string]: unknown;
}

/** Optional keys a slate may carry beyond the TS `OracleBetMarketSlate`. All
 *  optional, so a plain TS slate IS a SlateResult with no cast. */
export interface EngineSlateStamp {
  engine?: "ts" | "python";
  schemaVersion?: string;
  nowUtc?: string;
  engineMeta?: EngineMeta;
  boardCounts?: { ceiling: number; selectedRows: number; [k: string]: unknown };
  top39?: OracleBetCandidate[];
  reserves?: OracleBetCandidate[];
  noBetCause?: string;
  /** Retired (D20a): the TS fallback board no longer exists, so this is never set
   *  by the facade. Kept in the type because the schema and older artifacts carry it. */
  engineFallback?: "ts";
  engineFallbackCause?: string;
  /** [W5b D20a] Set when the Python engine failed and this slate is the NO-BET
   *  card: why it failed. */
  engineFailure?: { cause: EngineFailureCause; detail: string };
  /** [W5b D20e] What the independent verifier concluded about this board. */
  verifier?: VerifierStamp;
  /** [W5b] Operational alert lines raised while building this slate (engine
   *  failure, verifier disagreement, UNVERIFIED, ...). Empty/absent = none. */
  engineAlerts?: string[];
  /** [W5b D19] The method's five slips (eventId + type_key in rank order), with
   *  verifier-dropped fixtures removed. Membership is the engine's, not TS's. */
  methodSlips?: MethodSlips;
  /** The fitted calibration table this run applied (gated by
   *  ORACLE_CALIBRATION=on; absent otherwise). Read through by the TS payload
   *  so the Phase 7 reproducibility footer can name the fit. */
  calibrationFit?: Record<string, unknown>;
}

/** The slate every caller receives, whichever engine decided it. */
export type SlateResult = OracleBetMarketSlate & EngineSlateStamp;

/** A Python slate as written to disk (contract/slate.schema.json). Rows are
 *  plain JSON records; `pythonSlateToResult` is the ONLY place they are
 *  re-typed as TS candidates. */
export interface PythonEngineSlate {
  schemaVersion: string;
  engine: "ts" | "python";
  date: string;
  nowUtc: string;
  engineMeta: EngineMeta;
  boardCounts: { ceiling: number; selectedRows: number; [k: string]: unknown };
  fixturesAnalyzed: number;
  viableCount: number;
  fixtureCount: number;
  top39: Array<Record<string, unknown>>;
  selectedTop39: Array<Record<string, unknown>>;
  reserves: Array<Record<string, unknown>>;
  noBet: boolean;
  noBetCause?: string;
  /** Directive mode only: every fixture the method did not bet, with reason + closest market. */
  noBetFixtures?: PythonNoBetFixture[];
  [k: string]: unknown;
}

/** One `noBetFixtures` entry (contract/slate.schema.json). `reason` is a spec §8.3 reason or `AUDIT_FAIL(<check>)`. */
export interface PythonNoBetFixture {
  eventId: string;
  home: string;
  away: string;
  league: string | null;
  kickoff_utc: string | null;
  reason: string;
  closest: { type_key: string; why_rejected: string[] } | null;
}

/** Minimal child-process surface the spawner needs (node's ChildProcess fits). */
export interface EngineChild {
  pid?: number;
  stdout?: { on(event: "data", listener: (chunk: Buffer | string) => void): unknown } | null;
  stderr?: { on(event: "data", listener: (chunk: Buffer | string) => void): unknown } | null;
  on(event: "close", listener: (code: number | null, signal: string | null) => void): unknown;
  on(event: "error", listener: (err: Error) => void): unknown;
}

export type SpawnFn = (
  command: string,
  args: readonly string[],
  options: { cwd: string; env: NodeJS.ProcessEnv; detached: boolean }
) => EngineChild;

export type EngineSpawnResult =
  | { ok: true; slatePath: string; stdoutTail: string; durationMs: number }
  | {
      ok: false;
      cause: EngineFailureCause;
      detail: string;
      stdoutTail: string;
      stderrTail: string;
      durationMs: number;
    };

export type EngineValidation =
  | {
      ok: true;
      /** Tolerated oddities (e.g. an hfpts marketType the contract json lacks). */
      warnings?: string[];
    }
  | { ok: false; cause: "schema" | "contract"; violations: string[] };

export interface EngineRunRecord {
  date: string;
  ok: boolean;
  mode: EngineMode;
  cause?: EngineFailureCause;
  detail?: string;
}

/** An operational alert raised by the facade (also logged with ALERT_PREFIX). */
export interface EngineAlert {
  code:
    | "engine_failure"
    | "engine_fallback"
    | "verifier_unverified"
    | "verifier_mismatch"
    | "verifier_safety_only"
    | "verifier_drop"
    | "verifier_other";
  line: string;
}

/** What the verifier concluded, as stamped on the slate. */
export interface VerifierStamp {
  /** One line for the caption: `ALL CHECKS PASS` | `2 dropped ...` | `UNVERIFIED`. */
  status: string;
  /** `clean` | `partial` (drops / labels) | `unverified` (verifier did not run or crashed). */
  outcome: "clean" | "partial" | "unverified";
  /** The verifier's own mode (NORMAL | SAFETY_ONLY | ENGINE_MISMATCH), when it ran. */
  mode: string | null;
  dropped: number;
  labelled: number;
  /** Fixtures the verifier DROPped. */
  droppedEventIds: string[];
  /** Why UNVERIFIED, when it is. */
  reason?: string;
  outPath?: string;
}

export interface RunEngineSlateOpts {
  /** RETIRED values `ts` / `shadow` log a deprecation warning and behave as `python`. */
  mode: EngineMode;
  /** @deprecated D20a - the TS engine no longer decides or backs up a board. Accepted
   *  so existing call sites compile; it is NEVER called. */
  tsRun?: () => Promise<OracleBetMarketSlate> | OracleBetMarketSlate;
  date: string;
  /** Path returned by `writeEngineInputs`; null ⇒ Python cannot run (cause "spawn"). */
  inputsPath: string | null;
  sidecarPath: string;
  nowUtc: Date | string;
  analyst: AnalystMode;
  /** Artifact root (`<root>/.tmp` live, `.tmp/replay/<date>` for a replay). */
  tmpRoot: string;
  pythonBin?: string;
  timeoutMs?: number;
  /** Verifier timeout; default VERIFIER_DEFAULT_TIMEOUT_MS. */
  verifierTimeoutMs?: number;
  /** Environment for `ORACLE_VERIFIER`; default process.env. */
  env?: NodeJS.ProcessEnv;
  /** Millisecond clock for the hfpts + fallback budget; default Date.now. */
  nowMs?: () => number;
  /** Repo root = Python cwd + schema location. Default: derived from this file. */
  repoRoot?: string;
  spawnFn?: SpawnFn;
  killTree?: (pid: number | undefined) => void;
  readFile?: (path: string) => string;
  writeFile?: (path: string, data: string) => void;
  /** Inject `(r) => recordPythonEngineRun(root, r.date, r.ok)`. */
  recordRun?: (record: EngineRunRecord) => void;
  /** One-line log sink; default process.stdout. */
  log?: (line: string) => void;
  /** Operational-alert sink (in addition to the `[pipeline][ALERT]` log line). */
  alert?: (alert: EngineAlert) => void;
}

export interface EngineSlateRun {
  slate: SlateResult;
  /** Always "python" now. When Python FAILED the slate is the NO-BET card and
   *  `fallback` says why (the name is historical: nothing falls back to TS). */
  engineUsed: "ts" | "python";
  mode: EngineMode;
  fallback?: { cause: EngineFailureCause; detail: string };
  /** [2026-10-28 D7] Set when hfpts failed and the deprecated python engine decided
   *  the board instead (the slate also carries an `engine-fallback:` warning). */
  hfptsFailure?: { cause: EngineFailureCause; detail: string };
  /** The alerts raised this run (also on `slate.engineAlerts`). */
  alerts?: string[];
  /** Retired (shadow mode no longer exists); never set. */
  shadow?: {
    /** Written diff path, null when the write failed. */
    path: string | null;
    summary: ShadowDiff["counts"] | null;
    python: { ok: true } | { ok: false; cause: EngineFailureCause; detail: string };
  };
}

// ── Constants ───────────────────────────────────────────────────────────────

export const ENGINE_DEFAULT_TIMEOUT_MS = 25 * 60_000;
/** [2026-10-28 D7] hfpts attempt + deprecated-python fallback together never exceed this. */
export const ENGINE_TOTAL_BUDGET_MS = 60 * 60_000;
/** A fallback with less than this left is not worth spawning. */
export const ENGINE_FALLBACK_MIN_MS = 60_000;
export const VERIFIER_DEFAULT_TIMEOUT_MS = 5 * 60_000;
export const ENGINE_TAIL_BYTES = 4096;
export const ENGINE_CAUSE_DETAIL_MAX = 300;
/** The Python CLI's exit-code contract (tools/oracle_engine `run`). */
export const PYTHON_EXIT_MEANING: Readonly<Record<number, string>> = {
  0: "ok",
  2: "bad args/inputs",
  3: "invalid slate",
  4: "crash",
};

const HERE = dirname(fileURLToPath(import.meta.url));
/** packages/runtime/{src,dist} → repo root. */
const DEFAULT_REPO_ROOT = resolve(HERE, "..", "..", "..");

const truncate = (s: string, n: number): string => (s.length > n ? `${s.slice(0, n)}…` : s);
const tail = (s: string): string =>
  s.length > ENGINE_TAIL_BYTES ? s.slice(s.length - ENGINE_TAIL_BYTES) : s;

// ── Process tree kill ───────────────────────────────────────────────────────

/** Kill the whole process tree. The Python engine itself spawns `claude -p`
 *  (the analyst); killing only the parent would orphan that child on a
 *  timeout. Never throws (the process may already be gone). */
export function killProcessTree(pid: number | undefined): void {
  if (pid == null) return;
  try {
    if (process.platform === "win32") {
      const k = spawn("taskkill", ["/T", "/F", "/PID", String(pid)], {
        stdio: "ignore",
        windowsHide: true,
      });
      k.on("error", () => {});
    } else {
      // The child was spawned `detached`, so it leads its own process group.
      process.kill(-pid, "SIGKILL");
    }
  } catch {
    // already exited
  }
}

const defaultSpawn: SpawnFn = (command, args, options) =>
  spawn(command, [...args], {
    cwd: options.cwd,
    env: options.env,
    detached: options.detached,
    stdio: ["ignore", "pipe", "pipe"],
    windowsHide: true,
  });

// ── shared python-module runner ─────────────────────────────────────────────

interface RunPyModuleOpts {
  args: readonly string[];
  repoRoot?: string;
  pythonBin?: string;
  timeoutMs: number;
  spawnFn?: SpawnFn;
  killTree?: (pid: number | undefined) => void;
  /** Exit codes that count as "the process finished" (engine: [0]; verifier: [0, 1]). */
  okCodes: readonly number[];
  exitMeaning: (code: number | null, signal: string | null) => string;
}

type RunPyModuleResult =
  | { ok: true; code: number; stdoutTail: string; stderrTail: string; durationMs: number }
  | {
      ok: false;
      cause: "exit" | "timeout" | "spawn";
      detail: string;
      stdoutTail: string;
      stderrTail: string;
      durationMs: number;
    };

/** Spawn `<python> <args...>` with the engine's cwd / env / process-group rules,
 *  a hard timeout that kills the whole tree, and bounded stdout/stderr tails.
 *  Never rejects. The one place python is spawned, so the engine and the
 *  verifier cannot drift apart on resolution, cwd or timeout handling. */
function runPythonModule(o: RunPyModuleOpts): Promise<RunPyModuleResult> {
  const started = Date.now();
  const py = o.pythonBin ?? process.env.PYTHON_BIN ?? "python";
  const killTree = o.killTree ?? killProcessTree;
  const spawnFn = o.spawnFn ?? defaultSpawn;

  return new Promise<RunPyModuleResult>((resolvePromise) => {
    let out = "";
    let err = "";
    let settled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const settle = (
      r:
        | { ok: true; code: number }
        | { ok: false; cause: "exit" | "timeout" | "spawn"; detail: string }
    ): void => {
      if (settled) return;
      settled = true;
      if (timer) clearTimeout(timer);
      resolvePromise({
        ...r,
        stdoutTail: tail(out),
        stderrTail: tail(err),
        durationMs: Date.now() - started,
      });
    };

    let child: EngineChild;
    try {
      child = spawnFn(py, o.args, {
        cwd: o.repoRoot ?? DEFAULT_REPO_ROOT,
        env: process.env,
        detached: process.platform !== "win32",
      });
    } catch (e) {
      settle({ ok: false, cause: "spawn", detail: `${py}: ${String(e)}` });
      return;
    }

    child.stdout?.on("data", (d) => {
      out = tail(out + d.toString());
    });
    child.stderr?.on("data", (d) => {
      err = tail(err + d.toString());
    });
    child.on("error", (e) => settle({ ok: false, cause: "spawn", detail: `${py}: ${e.message}` }));
    child.on("close", (code, signal) => {
      if (settled) return;
      if (code != null && o.okCodes.includes(code)) {
        settle({ ok: true, code });
        return;
      }
      const errTail = err.trim().slice(-200);
      settle({
        ok: false,
        cause: "exit",
        detail: `exit ${code ?? "null"} (${o.exitMeaning(code, signal)})${errTail ? ` — ${errTail}` : ""}`,
      });
    });

    timer = setTimeout(() => {
      if (settled) return;
      killTree(child.pid);
      settle({
        ok: false,
        cause: "timeout",
        detail: `no exit after ${o.timeoutMs}ms — process tree killed`,
      });
    }, o.timeoutMs);
  });
}

// ── spawnPythonEngine ───────────────────────────────────────────────────────

export interface SpawnPythonEngineOpts {
  date: string;
  inputsPath: string;
  sidecarPath: string;
  nowUtc: Date | string;
  /** Directory Python writes `slate_{date}.json` into (= engineOutDir(tmpRoot)). */
  outDir: string;
  analyst: AnalystMode;
  /** Python module to run; default the HFPTS engine (the 2026-10-28 default). */
  module?: string;
  repoRoot?: string;
  pythonBin?: string;
  timeoutMs?: number;
  spawnFn?: SpawnFn;
  killTree?: (pid: number | undefined) => void;
}

/** Run `python -m <engine module> run ...` and report how it ended. Only
 *  produces causes exit / timeout / spawn — reading and validating the slate
 *  is the caller's job (see runEngineSlate). Never rejects. */
export async function spawnPythonEngine(opts: SpawnPythonEngineOpts): Promise<EngineSpawnResult> {
  const nowIso = opts.nowUtc instanceof Date ? opts.nowUtc.toISOString() : opts.nowUtc;
  const args = [
    "-m",
    opts.module ?? HFPTS_ENGINE_MODULE,
    "run",
    "--date",
    opts.date,
    "--inputs",
    opts.inputsPath,
    "--sidecar",
    opts.sidecarPath,
    "--now",
    nowIso,
    "--out",
    opts.outDir,
    "--analyst",
    opts.analyst,
  ];
  const r = await runPythonModule({
    args,
    ...(opts.repoRoot ? { repoRoot: opts.repoRoot } : {}),
    ...(opts.pythonBin ? { pythonBin: opts.pythonBin } : {}),
    timeoutMs: opts.timeoutMs ?? ENGINE_DEFAULT_TIMEOUT_MS,
    ...(opts.spawnFn ? { spawnFn: opts.spawnFn } : {}),
    ...(opts.killTree ? { killTree: opts.killTree } : {}),
    okCodes: [0],
    exitMeaning: (code, signal) =>
      code != null ? (PYTHON_EXIT_MEANING[code] ?? "unknown") : `signal ${signal}`,
  });
  if (!r.ok) return r;
  return {
    ok: true,
    slatePath: join(opts.outDir, `slate_${opts.date}.json`),
    stdoutTail: r.stdoutTail,
    durationMs: r.durationMs,
  };
}

// ── spawnVerifier ───────────────────────────────────────────────────────────

export interface SpawnVerifierOpts {
  /** `method_<date>.json` written by the engine. */
  slatePath: string;
  sidecarPath: string;
  nowUtc: Date | string;
  /** `verify_<date>.json` is written here by the verifier (`--out`). */
  outPath: string;
  repoRoot?: string;
  pythonBin?: string;
  timeoutMs?: number;
  spawnFn?: SpawnFn;
  killTree?: (pid: number | undefined) => void;
}

export type VerifierSpawnResult =
  | { ok: true; exitCode: 0 | 1; stdoutTail: string; stderrTail: string; durationMs: number }
  | {
      ok: false;
      cause: "exit" | "timeout" | "spawn";
      detail: string;
      stdoutTail: string;
      stderrTail: string;
      durationMs: number;
    };

/** Run `python -m tools.oracle_verify --slate ... --profile normative --out ...`.
 *  Exit 0 = ALL CHECKS PASS, exit 1 = checks ran and found something (the verdicts
 *  are in the `--out` file); any other exit, a timeout or a spawn failure is a
 *  verifier CRASH. NOTE: an uncaught Python exception also exits 1, so the
 *  caller must still require a readable `--out` file before trusting exit 1.
 *  Never rejects. */
export async function spawnVerifier(opts: SpawnVerifierOpts): Promise<VerifierSpawnResult> {
  const nowIso = opts.nowUtc instanceof Date ? opts.nowUtc.toISOString() : opts.nowUtc;
  const r = await runPythonModule({
    args: [
      "-m",
      "tools.oracle_verify",
      "--slate",
      opts.slatePath,
      "--sidecar",
      opts.sidecarPath,
      "--now",
      nowIso,
      "--profile",
      "normative",
      "--out",
      opts.outPath,
    ],
    ...(opts.repoRoot ? { repoRoot: opts.repoRoot } : {}),
    ...(opts.pythonBin ? { pythonBin: opts.pythonBin } : {}),
    timeoutMs: opts.timeoutMs ?? VERIFIER_DEFAULT_TIMEOUT_MS,
    ...(opts.spawnFn ? { spawnFn: opts.spawnFn } : {}),
    ...(opts.killTree ? { killTree: opts.killTree } : {}),
    okCodes: [0, 1],
    exitMeaning: (code, signal) => (code != null ? "verifier crash" : `signal ${signal}`),
  });
  if (!r.ok) return r;
  return {
    ok: true,
    exitCode: r.code as 0 | 1,
    stdoutTail: r.stdoutTail,
    stderrTail: r.stderrTail,
    durationMs: r.durationMs,
  };
}

// ── validateEngineSlate ─────────────────────────────────────────────────────

// ajv ships CJS; under NodeNext the default import is the module object, whose
// `.default` is the class (the same import slateContract.test.ts uses).
type AjvCtor = new (o: {
  allErrors: boolean;
  strict: boolean;
}) => {
  compile(schema: object): ValidateFunction;
};
const Ajv2020 = ((AjvModule as unknown as { default?: AjvCtor }).default ??
  (AjvModule as unknown as AjvCtor)) as AjvCtor;

const validatorCache = new Map<string, ValidateFunction>();
function schemaValidator(schemaPath: string): ValidateFunction {
  const hit = validatorCache.get(schemaPath);
  if (hit) return hit;
  const schema = JSON.parse(readFileSync(schemaPath, "utf8")) as object;
  const v = new Ajv2020({ allErrors: true, strict: false }).compile(schema);
  validatorCache.set(schemaPath, v);
  return v;
}

const isRecord = (v: unknown): v is Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v);
const rowsOf = (v: unknown): Array<Record<string, unknown>> =>
  Array.isArray(v) ? v.filter(isRecord) : [];
const normTeam = (s: unknown): string =>
  String(s ?? "")
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim();
const fixtureIdOf = (r: Record<string, unknown>): string =>
  typeof r.eventId === "string" && r.eventId !== ""
    ? `id:${r.eventId}`
    : `${normTeam(r.home)}|${normTeam(r.away)}`;

/** [2026-10-28 D11] "Top best 40": the board ceiling, up from 39. Old-engine boards of
 *  <= 39 rows still validate. */
export const BOARD_ROW_CEILING = 40;

/** True for a slate the HFPTS engine wrote (`engineMeta.engineId === "hfpts"`). */
export const isHfptsSlate = (slate: unknown): boolean =>
  isRecord(slate) && isRecord(slate.engineMeta) && slate.engineMeta.engineId === "hfpts";

/** The owner-rule checks the schema cannot express. Pure; never throws.
 *  Checked on the shipped lists (`selectedTop39` and `top39`).
 *  [2026-10-28 D5] The "no Under markets except under35/under45" check is gone (the
 *  owner relaxed it). An hfpts slate may carry a marketType the contract json does
 *  not list yet: it must still be a non-empty string, and is reported by
 *  `contractWarnings` instead of failing the card. */
export function contractViolations(slate: unknown): string[] {
  if (!isRecord(slate)) return ["slate is not an object"];
  const v: string[] = [];
  const hfpts = isHfptsSlate(slate);
  const sv = slate.schemaVersion;
  if (typeof sv === "string" && sv.split(".")[0] !== CONTRACT_VERSION.split(".")[0]) {
    v.push(`schemaVersion ${sv} is not major-compatible with ${CONTRACT_VERSION}`);
  }
  for (const list of ["selectedTop39", "top39"] as const) {
    const rows = rowsOf(slate[list]);
    if (rows.length > BOARD_ROW_CEILING)
      v.push(`${list}: ${rows.length} rows exceeds the ${BOARD_ROW_CEILING} ceiling`);
    const seen = new Map<string, number>();
    rows.forEach((r, i) => {
      const at = `${list}[${i}] ${String(r.home ?? "?")} v ${String(r.away ?? "?")}`;
      const mt = r.marketType;
      if (typeof mt !== "string" || mt === "") {
        v.push(`${at}: missing marketType`);
      } else if (!MARKET_TYPE_SET.has(mt) && !hfpts) {
        v.push(`${at}: unknown marketType "${mt}"`);
      }
      const fx = fixtureIdOf(r);
      const prev = seen.get(fx);
      if (prev != null) v.push(`${at}: second row on one fixture (first at ${list}[${prev}])`);
      else seen.set(fx, i);
      const supportedTier = typeof r.tier === "string" && r.tier.toLowerCase() === "supported";
      if (supportedTier && r.track !== "supported") {
        v.push(`${at}: Supported row without track:"supported"`);
      }
      if ((supportedTier || r.track === "supported") && Number(r.stakePct ?? 0) !== 0) {
        v.push(`${at}: Supported row carries stake ${String(r.stakePct)} (must be 0)`);
      }
    });
  }
  return v;
}

/** Non-fatal notes on a slate: marketTypes an hfpts slate carries that
 *  `contract/market_types.json` does not list (tolerated, but worth seeing). */
export function contractWarnings(slate: unknown): string[] {
  if (!isHfptsSlate(slate) || !isRecord(slate)) return [];
  const unknown = new Set<string>();
  for (const list of ["selectedTop39", "top39"] as const) {
    for (const r of rowsOf(slate[list])) {
      const mt = r.marketType;
      if (typeof mt === "string" && mt !== "" && !MARKET_TYPE_SET.has(mt)) unknown.add(mt);
    }
  }
  return unknown.size === 0
    ? []
    : [
        `contract: marketType not in market_types.json (tolerated for hfpts): ${[...unknown].join(", ")}`,
      ];
}

const errText = (errs: ErrorObject[] | null | undefined): string[] =>
  (errs ?? []).map((e) => `schema ${e.instancePath || "/"} ${e.message ?? "invalid"}`);

/** Schema (ajv 2020 over contract/slate.schema.json) + contract checks. */
export function validateEngineSlate(
  slate: unknown,
  opts: { schemaPath?: string; repoRoot?: string } = {}
): EngineValidation {
  const schemaPath =
    opts.schemaPath ?? join(opts.repoRoot ?? DEFAULT_REPO_ROOT, "contract", "slate.schema.json");
  let schemaErrors: string[];
  try {
    const validate = schemaValidator(schemaPath);
    schemaErrors = validate(slate) ? [] : errText(validate.errors);
  } catch (e) {
    schemaErrors = [`schema unavailable: ${String(e)}`];
  }
  const contract = contractViolations(slate);
  if (contract.length > 0)
    return { ok: false, cause: "contract", violations: [...contract, ...schemaErrors] };
  if (schemaErrors.length > 0) return { ok: false, cause: "schema", violations: schemaErrors };
  const warnings = contractWarnings(slate);
  return warnings.length > 0 ? { ok: true, warnings } : { ok: true };
}

// ── Python → TS adapter ─────────────────────────────────────────────────────

/** THE documented adapter. A validated Python slate carries every field the
 *  slips / caption / booking / settlement read (the schema's required row set),
 *  but not every field of the TS `OracleBetCandidate` (gateReasons, flags, dqs,
 *  lambda, ...). Rows are re-typed here and nowhere else, with:
 *   - `bookOdds` coerced to a number (the schema admits numeric strings);
 *   - `flags` / `gateReasons` defaulted to [] (an absent list = none recorded);
 *   - TS-only slate keys the Python engine does not produce defaulted to
 *     explicitly-empty values (`validationChecks: {}` = NOT computed, never a
 *     guessed PASS; `sanityGates.note` says it was not computed).
 *  `candidates` = selectedTop39 + reserves (Python does not export its full
 *  candidate pool). Every key Python wrote is carried through verbatim. */
export function pythonSlateToResult(py: PythonEngineSlate): SlateResult {
  const toCandidate = (r: Record<string, unknown>): OracleBetCandidate =>
    ({
      ...r,
      bookOdds: Number(r.bookOdds),
      flags: Array.isArray(r.flags) ? r.flags : [],
      gateReasons: Array.isArray(r.gateReasons) ? r.gateReasons : [],
    }) as unknown as OracleBetCandidate;
  const selectedRaw = py.selectedTop39.length > 0 ? py.selectedTop39 : py.top39;
  const selected = rowsOf(selectedRaw).map(toCandidate);
  const top39 = rowsOf(py.top39).map(toCandidate);
  const reserves = rowsOf(py.reserves).map(toCandidate);
  const base = py as Record<string, unknown>;
  const get = <T>(k: string, fallback: T): T => (base[k] != null ? (base[k] as T) : fallback);
  return {
    ...base,
    date: py.date,
    analysisVersion: get(
      "analysisVersion",
      `python-engine ${py.engineMeta.engineVersion ?? py.schemaVersion}`
    ),
    fixturesAnalyzed: py.fixturesAnalyzed,
    viableCount: py.viableCount,
    fixtureCount: py.fixtureCount,
    candidates: [...selected, ...reserves],
    selectedTop39: selected,
    top39,
    reserves,
    verdictTable: get<OracleBetMarketSlate["verdictTable"]>("verdictTable", []),
    verdictSummary: get<OracleBetMarketSlate["verdictSummary"]>("verdictSummary", {
      bestSupported: "",
      userSelected: "",
      biggestRisk: "",
      confidence: "Low",
    }),
    sanityGates: get<OracleBetMarketSlate["sanityGates"]>("sanityGates", {
      capRate: 0,
      capRateTripped: false,
      directionSkew: 0,
      directionSkewTripped: false,
      sideSkew: 0,
      sideSkewTripped: false,
      sideAwayCount: 0,
      sideHomeCount: 0,
      note: "not computed by the python engine",
    }),
    noBet: py.noBet,
    validationChecks: get<Record<string, boolean>>("validationChecks", {}),
    gapManifest: get<OracleBetMarketSlate["gapManifest"]>("gapManifest", []),
    vetoCensus: get<OracleBetMarketSlate["vetoCensus"]>("vetoCensus", {
      total: 0,
      byCategory: {},
      samples: {},
    }),
    tailGuardedRows: get<number>("tailGuardedRows", 0),
    fixtureReports: get<OracleBetMarketSlate["fixtureReports"]>("fixtureReports", []),
    engine: "python",
    engineMeta: { ...py.engineMeta, engine: "python" },
  };
}

// ── NO-BET card for an engine failure (D20a) ────────────────────────────────

/** The slate shipped when the Python engine failed: an EMPTY board that says why.
 *  Schema-valid (`noBet: true` + `noBetCause`), `engineFailure` names the cause.
 *  The TS engine is never asked to invent picks instead. */
export function engineFailureSlate(args: {
  date: string;
  nowUtc: string;
  inputsHash: string | null;
  cause: EngineFailureCause;
  detail: string;
  alerts: string[];
}): SlateResult {
  const py: PythonEngineSlate = {
    schemaVersion: CONTRACT_VERSION,
    engine: "python",
    date: args.date,
    nowUtc: args.nowUtc,
    engineMeta: {
      engine: "python",
      schemaVersion: CONTRACT_VERSION,
      analystStatus: "unavailable",
      inputsHash: args.inputsHash ?? "unavailable",
      engineVersion: "none (engine failed)",
    },
    boardCounts: { ceiling: BOARD_ROW_CEILING, selectedRows: 0 },
    fixturesAnalyzed: 0,
    viableCount: 0,
    fixtureCount: 0,
    top39: [],
    selectedTop39: [],
    reserves: [],
    noBet: true,
    noBetCause: `ENGINE_FAILURE ${args.cause}: ${args.detail}`,
    noBetFixtures: [],
  };
  return {
    ...pythonSlateToResult(py),
    engineFailure: { cause: args.cause, detail: args.detail },
    engineAlerts: [...args.alerts],
    methodSlips: {},
    verifier: {
      status: "NOT RUN (engine failed)",
      outcome: "unverified",
      mode: null,
      dropped: 0,
      labelled: 0,
      droppedEventIds: [],
      reason: "engine failed",
    },
  };
}

// ── Verifier output + verdicts ───────────────────────────────────────────────

export interface VerifierPickVerdict {
  eventId: string;
  market?: string | null;
  verdict: "PASS" | "DROP" | "SAFETY_ONLY";
  reasons: string[];
}

/** `verify_<date>.json` as far as the facade reads it (tools/oracle_verify). */
export interface VerifierOutput {
  mode: string;
  picks: VerifierPickVerdict[];
  summary: { total?: number; PASS?: number; DROP?: number; SAFETY_ONLY?: number };
  alerts: string[];
  all_checks_pass: boolean;
  NOW?: string;
}

/** Strict-enough parse: anything that is not the documented shape is rejected
 *  (and so treated as a verifier crash), never half-trusted. */
export function parseVerifierOutput(raw: unknown): VerifierOutput | null {
  if (!isRecord(raw)) return null;
  if (typeof raw.mode !== "string" || !Array.isArray(raw.picks)) return null;
  if (typeof raw.all_checks_pass !== "boolean" || !isRecord(raw.summary)) return null;
  const picks: VerifierPickVerdict[] = [];
  for (const p of raw.picks) {
    if (!isRecord(p) || typeof p.eventId !== "string") return null;
    if (p.verdict !== "PASS" && p.verdict !== "DROP" && p.verdict !== "SAFETY_ONLY") return null;
    picks.push({
      eventId: p.eventId,
      market: typeof p.market === "string" ? p.market : null,
      verdict: p.verdict,
      reasons: Array.isArray(p.reasons) ? p.reasons.map(String) : [],
    });
  }
  return {
    mode: raw.mode,
    picks,
    summary: raw.summary as VerifierOutput["summary"],
    alerts: Array.isArray(raw.alerts) ? raw.alerts.map(String) : [],
    all_checks_pass: raw.all_checks_pass,
    ...(typeof raw.NOW === "string" ? { NOW: raw.NOW } : {}),
  };
}

const eventIdOfRow = (r: unknown): string | null =>
  isRecord(r) && typeof r.eventId === "string" && r.eventId !== "" ? r.eventId : null;

/** Apply the verifier's verdicts to a Python-decided slate. Pure.
 *   - `v === null` (verifier missing / crashed): every board row is labelled
 *     `verifierLabel: "UNVERIFIED"`; nothing is removed.
 *   - DROP verdict: the pick is removed from `selectedTop39`, `top39` and
 *     `candidates`. If that empties the board it becomes a NO-BET with a cause.
 *   - SAFETY_ONLY verdict (version mismatch / ENGINE_MISMATCH / missing fields):
 *     the pick ships with `verifierLabel` = `ENGINE_MISMATCH` or `SAFETY_ONLY`.
 *   - A board row with NO verdict at all is labelled `UNVERIFIED` (the verifier
 *     must account for every shipped pick; a gap is not a pass).
 *  Returns the new slate, the dropped eventIds (for slip exclusion) and a count
 *  of labelled rows. */
export function applyVerifierVerdicts(
  slate: SlateResult,
  v: VerifierOutput | null
): { slate: SlateResult; droppedIds: Map<string, string>; labelled: number } {
  const droppedIds = new Map<string, string>();
  const label = (r: OracleBetCandidate, text: string): OracleBetCandidate =>
    ({ ...r, verifierLabel: text }) as unknown as OracleBetCandidate;
  if (v === null) {
    const all = (rows: OracleBetCandidate[]): OracleBetCandidate[] =>
      rows.map((r) => label(r, "UNVERIFIED"));
    const selected = all(slate.selectedTop39);
    return {
      slate: {
        ...slate,
        selectedTop39: selected,
        top39: all(slate.top39 ?? []),
        candidates: all(slate.candidates),
      },
      droppedIds,
      labelled: selected.length,
    };
  }
  const byId = new Map<string, VerifierPickVerdict>();
  for (const p of v.picks) {
    byId.set(p.eventId, p);
    if (p.verdict === "DROP") droppedIds.set(p.eventId, `verifier DROP: ${p.reasons.join("; ")}`);
  }
  const mismatch = v.mode === "ENGINE_MISMATCH";
  const apply = (rows: OracleBetCandidate[]): OracleBetCandidate[] => {
    const out: OracleBetCandidate[] = [];
    for (const r of rows) {
      const id = eventIdOfRow(r);
      if (id !== null && droppedIds.has(id)) continue;
      const verdict = id !== null ? byId.get(id) : undefined;
      if (!verdict) out.push(label(r, "UNVERIFIED"));
      else if (verdict.verdict === "SAFETY_ONLY") {
        out.push(
          label(
            r,
            mismatch || verdict.reasons.includes("ENGINE_MISMATCH")
              ? "ENGINE_MISMATCH"
              : "SAFETY_ONLY"
          )
        );
      } else out.push(r);
    }
    return out;
  };
  const selected = apply(slate.selectedTop39);
  const labelled = selected.filter(
    (r) => (r as unknown as { verifierLabel?: string }).verifierLabel
  ).length;
  const next: SlateResult = {
    ...slate,
    selectedTop39: selected,
    top39: apply(slate.top39 ?? []),
    candidates: apply(slate.candidates),
    ...(slate.boardCounts
      ? { boardCounts: { ...slate.boardCounts, selectedRows: selected.length } }
      : {}),
  };
  if (selected.length === 0 && slate.selectedTop39.length > 0) {
    next.noBet = true;
    next.noBetCause = `verifier dropped all ${slate.selectedTop39.length} engine pick(s)`;
  }
  return { slate: next, droppedIds, labelled };
}

/** The one-line status the caption prints. */
export function verifierStatusLine(
  outcome: VerifierStamp["outcome"],
  v: VerifierOutput | null,
  dropped: number,
  labelled: number,
  reason?: string
): string {
  if (outcome === "unverified") return `UNVERIFIED${reason ? ` (${reason})` : ""}`;
  if (outcome === "clean") return "ALL CHECKS PASS";
  const parts: string[] = [];
  if (dropped > 0) parts.push(`${dropped} dropped`);
  if (labelled > 0) {
    parts.push(
      `${labelled} labelled ${v?.mode === "ENGINE_MISMATCH" ? "ENGINE_MISMATCH" : "SAFETY_ONLY"}`
    );
  }
  if (parts.length === 0) parts.push("checks not clean");
  return parts.join(" · ");
}

function stampVerifierSlips(slips: MethodSlips, dropped: ReadonlyMap<string, string>): MethodSlips {
  // Every key the method listed (base kinds and their `_CORE` lists alike).
  const out: MethodSlips = {};
  for (const k of Object.keys(slips) as Array<keyof MethodSlips>) {
    const arr = slips[k];
    if (arr) out[k] = arr.filter((e) => !dropped.has(e.eventId));
  }
  return out;
}

// ── runEngineSlate ──────────────────────────────────────────────────────────

type PythonOutcome =
  | { ok: true; slate: PythonEngineSlate; raw: unknown }
  | { ok: false; cause: EngineFailureCause; detail: string; raw: unknown };

async function runAndValidatePython(
  opts: RunEngineSlateOpts,
  module: string,
  timeoutMs: number | undefined
): Promise<PythonOutcome> {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(opts.date)) {
    return { ok: false, cause: "spawn", detail: `bad date "${opts.date}"`, raw: null };
  }
  if (opts.inputsPath == null) {
    return { ok: false, cause: "spawn", detail: "engine inputs file was not written", raw: null };
  }
  const outDir = engineOutDir(opts.tmpRoot);
  try {
    mkdirSync(outDir, { recursive: true });
  } catch {
    // Python creates it too; a failure here surfaces as a missing slate.
  }
  const spawned = await spawnPythonEngine({
    date: opts.date,
    inputsPath: opts.inputsPath,
    sidecarPath: opts.sidecarPath,
    nowUtc: opts.nowUtc,
    outDir,
    analyst: opts.analyst,
    module,
    ...(opts.repoRoot ? { repoRoot: opts.repoRoot } : {}),
    ...(opts.pythonBin ? { pythonBin: opts.pythonBin } : {}),
    ...(timeoutMs != null ? { timeoutMs } : {}),
    ...(opts.spawnFn ? { spawnFn: opts.spawnFn } : {}),
    ...(opts.killTree ? { killTree: opts.killTree } : {}),
  });
  if (!spawned.ok) return { ok: false, cause: spawned.cause, detail: spawned.detail, raw: null };
  const read = opts.readFile ?? ((p: string) => readFileSync(p, "utf8"));
  let raw: unknown;
  try {
    raw = JSON.parse(read(spawned.slatePath));
  } catch (e) {
    return {
      ok: false,
      cause: "schema",
      detail: `slate unreadable at ${spawned.slatePath}: ${String(e)}`,
      raw: null,
    };
  }
  const v = validateEngineSlate(raw, opts.repoRoot ? { repoRoot: opts.repoRoot } : {});
  if (!v.ok) {
    return {
      ok: false,
      cause: v.cause,
      detail: `${v.violations.length} violation(s): ${v.violations.slice(0, 5).join("; ")}`,
      raw,
    };
  }
  // [P8 review] The slate path is per DATE, so a concurrent run on the same date
  // (live + manual) could leave another run's slate there. Accept only the slate
  // priced for THIS run's date and clock; a mismatch is never shipped.
  const got = raw as { date?: unknown; nowUtc?: unknown };
  const wantNow = opts.nowUtc instanceof Date ? opts.nowUtc.getTime() : Date.parse(opts.nowUtc);
  if (got.date !== opts.date || Date.parse(String(got.nowUtc)) !== wantNow) {
    return {
      ok: false,
      cause: "contract",
      detail: `slate is not this run's (date ${String(got.date)}, nowUtc ${String(got.nowUtc)}; expected ${opts.date}, ${String(opts.nowUtc instanceof Date ? opts.nowUtc.toISOString() : opts.nowUtc)}) — concurrent run on the same date?`,
      raw: null,
    };
  }
  // Tolerated oddities travel on the slate itself so the alert / report paths see them.
  if (v.warnings && v.warnings.length > 0 && isRecord(raw) && isRecord(raw.engineMeta)) {
    const meta = raw.engineMeta;
    meta.warnings = [...(Array.isArray(meta.warnings) ? meta.warnings : []), ...v.warnings];
  }
  return { ok: true, slate: raw as PythonEngineSlate, raw };
}

function safeRecord(opts: RunEngineSlateOpts, record: EngineRunRecord): void {
  try {
    opts.recordRun?.(record);
  } catch {
    // monitoring is never a gate
  }
}

function inputsHashOf(opts: RunEngineSlateOpts): string | null {
  if (opts.inputsPath == null) return null;
  try {
    const read = opts.readFile ?? ((p: string) => readFileSync(p, "utf8"));
    return createHash("sha256").update(read(opts.inputsPath)).digest("hex");
  } catch {
    return null;
  }
}

/** `method_<date>.json` / `verify_<date>.json` live next to `slate_<date>.json`. */
export const methodFilePath = (outDir: string, date: string): string =>
  join(outDir, `method_${date}.json`);
export const verifyFilePath = (outDir: string, date: string): string =>
  join(outDir, `verify_${date}.json`);

/** The `reason` of a VerifierRun that was skipped on purpose (ORACLE_VERIFIER off). */
const VERIFIER_OFF_REASON = "verifier off (ORACLE_VERIFIER not enabled)";

type VerifierRun =
  | { ok: true; out: VerifierOutput; clean: boolean; method: MethodFileLike }
  | { ok: false; reason: string; method: MethodFileLike | null };

/** Read this run's method file, run the verifier, read + parse its verdicts. A
 *  stale `verify_<date>.json` from an earlier run is deleted first so it can never
 *  be mistaken for this run's. Never throws. */
async function runVerifier(
  opts: RunEngineSlateOpts,
  nowIso: string,
  enabled: boolean
): Promise<VerifierRun> {
  const outDir = engineOutDir(opts.tmpRoot);
  const methodPath = methodFilePath(outDir, opts.date);
  const outPath = verifyFilePath(outDir, opts.date);
  const read = opts.readFile ?? ((p: string) => readFileSync(p, "utf8"));
  let method: MethodFileLike;
  try {
    const parsed: unknown = JSON.parse(read(methodPath));
    if (!isRecord(parsed)) throw new Error("not an object");
    const mNow = (parsed as { NOW?: unknown }).NOW;
    if (Date.parse(String(mNow)) !== Date.parse(nowIso)) {
      return {
        ok: false,
        reason: `method file is not this run's (NOW ${String(mNow)}, expected ${nowIso})`,
        method: null,
      };
    }
    method = parsed as MethodFileLike;
  } catch (e) {
    return {
      ok: false,
      reason: `method file unreadable at ${methodPath}: ${String(e)}`,
      method: null,
    };
  }
  // [2026-10-28 D4] OFF by default: the method file is still read (the slips need it)
  // but nothing is spawned and nothing is judged.
  if (!enabled) return { ok: false, reason: VERIFIER_OFF_REASON, method };
  if (!opts.sidecarPath) return { ok: false, reason: "no sidecar path for the verifier", method };
  try {
    rmSync(outPath, { force: true });
  } catch {
    // a leftover that cannot be removed is caught by the NOW check below
  }
  const spawned = await spawnVerifier({
    slatePath: methodPath,
    sidecarPath: opts.sidecarPath,
    nowUtc: nowIso,
    outPath,
    ...(opts.repoRoot ? { repoRoot: opts.repoRoot } : {}),
    ...(opts.pythonBin ? { pythonBin: opts.pythonBin } : {}),
    timeoutMs: opts.verifierTimeoutMs ?? VERIFIER_DEFAULT_TIMEOUT_MS,
    ...(opts.spawnFn ? { spawnFn: opts.spawnFn } : {}),
    ...(opts.killTree ? { killTree: opts.killTree } : {}),
  });
  if (!spawned.ok) {
    return {
      ok: false,
      reason: `verifier ${spawned.cause}: ${truncate(spawned.detail, 200)}`,
      method,
    };
  }
  let out: VerifierOutput | null;
  try {
    out = parseVerifierOutput(JSON.parse(read(outPath)));
  } catch (e) {
    return {
      ok: false,
      reason: `verifier exit ${spawned.exitCode} but no readable verdicts at ${outPath}: ${truncate(String(e), 120)}`,
      method,
    };
  }
  if (out === null) {
    return { ok: false, reason: "verifier output has an unexpected shape", method };
  }
  if (out.NOW !== undefined && Date.parse(out.NOW) !== Date.parse(nowIso)) {
    return { ok: false, reason: `verifier output is not this run's (NOW ${out.NOW})`, method };
  }
  const marker = spawned.stdoutTail.includes("ALL CHECKS PASS");
  if (spawned.exitCode === 0 && !(marker && out.all_checks_pass)) {
    return {
      ok: false,
      reason: "verifier exit 0 without ALL CHECKS PASS + all_checks_pass (inconsistent)",
      method,
    };
  }
  if (spawned.exitCode === 1 && out.all_checks_pass) {
    return {
      ok: false,
      reason: "verifier exit 1 yet reports all_checks_pass (inconsistent)",
      method,
    };
  }
  return { ok: true, out, clean: spawned.exitCode === 0, method };
}

/** The facade. Python decides; the independent verifier checks. See the header. */
export async function runEngineSlate(opts: RunEngineSlateOpts): Promise<EngineSlateRun> {
  const log = opts.log ?? ((line: string) => process.stdout.write(`${line}\n`));
  const safeLog = (line: string): void => {
    try {
      log(line);
    } catch {
      // a broken log sink must not break the board
    }
  };
  const nowIso = opts.nowUtc instanceof Date ? opts.nowUtc.toISOString() : opts.nowUtc;
  const alerts: string[] = [];
  const raise = (code: EngineAlert["code"], text: string): void => {
    const line = `${ALERT_PREFIX} engine ${text}`;
    alerts.push(line);
    safeLog(line);
    try {
      opts.alert?.({ code, line });
    } catch {
      // alerting must never break the board
    }
  };

  // `hfpts` (the default) runs the HFPTS engine, with ONE shot at the old engine if it
  // fails (D7). `python` is the deprecated old engine on its own; `ts` / `shadow` are
  // retired and behave as `python`.
  const primary: "hfpts" | "python" = opts.mode === "hfpts" ? "hfpts" : "python";
  if (opts.mode === "python") {
    safeLog("[engine][DEPRECATED] python engine (tools.oracle_engine) is deprecated; use hfpts");
  } else if (opts.mode !== "hfpts") {
    safeLog(
      `[engine][DEPRECATED] ORACLE_ENGINE=${opts.mode} is retired (D20a): the TS engine no longer ` +
        `decides or backs up a board. Behaving as python.`
    );
  }

  // ── 1. The engine decides ───────────────────────────────────────────────────
  const clock = opts.nowMs ?? Date.now;
  const startedAt = clock();
  const attempt = async (module: string, timeoutMs: number | undefined): Promise<PythonOutcome> => {
    try {
      return await runAndValidatePython(opts, module, timeoutMs);
    } catch (e) {
      return { ok: false, cause: "spawn", detail: String(e), raw: null };
    }
  };
  let py = await attempt(
    primary === "hfpts" ? HFPTS_ENGINE_MODULE : LEGACY_ENGINE_MODULE,
    opts.timeoutMs
  );
  let hfptsFailure: { cause: EngineFailureCause; detail: string } | undefined;
  if (!py.ok && primary === "hfpts") {
    hfptsFailure = { cause: py.cause, detail: truncate(py.detail, ENGINE_CAUSE_DETAIL_MAX) };
    // The fallback gets its own budget, but hfpts + fallback together stay inside 60 min.
    const left = ENGINE_TOTAL_BUDGET_MS - (clock() - startedAt);
    const budget = Math.min(opts.timeoutMs ?? ENGINE_DEFAULT_TIMEOUT_MS, left);
    if (budget < ENGINE_FALLBACK_MIN_MS) {
      safeLog(
        `[engine-fallback] hfpts failed (${hfptsFailure.cause}); no time left for the deprecated python engine`
      );
    } else {
      safeLog(
        `[engine-fallback] hfpts failed (${hfptsFailure.cause}); ran deprecated python engine`
      );
      const fb = await attempt(LEGACY_ENGINE_MODULE, budget);
      if (fb.ok) {
        py = fb;
      } else {
        py = {
          ok: false,
          cause: fb.cause,
          detail: `hfpts ${hfptsFailure.cause}: ${hfptsFailure.detail}; fallback python ${fb.cause}: ${fb.detail}`,
          raw: fb.raw,
        };
      }
    }
  }
  const recordMode: EngineMode = primary;
  if (!py.ok) {
    const detail = truncate(py.detail, ENGINE_CAUSE_DETAIL_MAX);
    safeRecord(opts, { date: opts.date, ok: false, mode: recordMode, cause: py.cause, detail });
    setActiveMethod(null);
    raise(
      "engine_failure",
      `${primary === "hfpts" ? "hfpts" : "python"} failed (${py.cause}: ${detail}) — NO-BET card shipped, no TS board invented`
    );
    return {
      slate: engineFailureSlate({
        date: opts.date,
        nowUtc: nowIso,
        inputsHash: inputsHashOf(opts),
        cause: py.cause,
        detail,
        alerts,
      }),
      engineUsed: "python",
      mode: recordMode,
      fallback: { cause: py.cause, detail },
      ...(hfptsFailure ? { hfptsFailure } : {}),
      alerts,
    };
  }
  safeRecord(opts, { date: opts.date, ok: true, mode: recordMode });
  const ranFallback = hfptsFailure !== undefined;
  safeLog(
    `[engine] ${ranFallback ? "deprecated python (hfpts fallback)" : primary} decided the board ` +
      `(${py.slate.selectedTop39.length} rows)`
  );
  let decided = pythonSlateToResult(py.slate);
  if (hfptsFailure) {
    // Make the cause visible to every downstream surface (report, Telegram, learning log).
    const warning = `engine-fallback: hfpts ${hfptsFailure.cause}: ${hfptsFailure.detail}`;
    decided = {
      ...decided,
      engineMeta: {
        ...(decided.engineMeta as EngineMeta),
        warnings: [
          ...(Array.isArray(decided.engineMeta?.warnings)
            ? (decided.engineMeta.warnings as unknown[])
            : []),
          warning,
        ],
      },
    };
    raise(
      "engine_fallback",
      `hfpts failed (${hfptsFailure.cause}: ${hfptsFailure.detail}) — the deprecated python engine decided today's board`
    );
  }

  // ── 2. The old tools/oracle_verify cross-check (OFF unless ORACLE_VERIFIER is on, D4; the Sonnet review ran inside the engine) ─
  const verifierOn = verifierEnabled(opts.env ?? process.env);
  let run: VerifierRun;
  try {
    run = await runVerifier(opts, nowIso, verifierOn);
  } catch (e) {
    run = {
      ok: false,
      reason: `verifier wrapper threw: ${truncate(String(e), 200)}`,
      method: null,
    };
  }
  const outPath = verifyFilePath(engineOutDir(opts.tmpRoot), opts.date);
  let slate: SlateResult;
  let stamp: VerifierStamp;
  let droppedIds = new Map<string, string>();
  if (!verifierOn) {
    // Off: nothing spawned, no verdicts applied, rows keep the engine's own outcome
    // (never stamped UNVERIFIED). The code below still gets the method file's slips.
    slate = decided;
    stamp = {
      // [review 2026-11-04] say what the Sonnet review actually did; "on" only when the engine reports it ran in full
      status: `Sonnet review ${
        hfptsFailure
          ? "off (fallback engine decided)"
          : (decided.engineMeta?.analystStatus ?? "off")
      } · old second-engine cross-check off`,
      outcome: "unverified",
      mode: null,
      dropped: 0,
      labelled: 0,
      droppedEventIds: [],
      reason: run.ok ? VERIFIER_OFF_REASON : run.reason,
    };
  } else if (!run.ok) {
    const applied = applyVerifierVerdicts(decided, null);
    slate = applied.slate;
    stamp = {
      status: verifierStatusLine("unverified", null, 0, applied.labelled, run.reason),
      outcome: "unverified",
      mode: null,
      dropped: 0,
      labelled: applied.labelled,
      droppedEventIds: [],
      reason: run.reason,
    };
    raise(
      "verifier_unverified",
      `verifier did not complete (${run.reason}) — engine picks ship UNVERIFIED`
    );
  } else {
    const applied = applyVerifierVerdicts(decided, run.out);
    slate = applied.slate;
    droppedIds = applied.droppedIds;
    const outcome: VerifierStamp["outcome"] = run.clean ? "clean" : "partial";
    stamp = {
      status: verifierStatusLine(outcome, run.out, droppedIds.size, applied.labelled),
      outcome,
      mode: run.out.mode,
      dropped: droppedIds.size,
      labelled: applied.labelled,
      droppedEventIds: [...droppedIds.keys()],
      outPath,
    };
    if (droppedIds.size > 0) {
      raise(
        "verifier_drop",
        `verifier DROPped ${droppedIds.size} pick(s): ${[...droppedIds.keys()].slice(0, 10).join(", ")}`
      );
    }
    if (run.out.mode === "ENGINE_MISMATCH") {
      raise(
        "verifier_mismatch",
        `ENGINE_MISMATCH — ${applied.labelled} safety-passing pick(s) ship labelled ENGINE_MISMATCH`
      );
    } else if (run.out.mode === "SAFETY_ONLY" || applied.labelled > 0) {
      raise(
        "verifier_safety_only",
        `verifier mode ${run.out.mode}: ${applied.labelled} pick(s) ship labelled (SAFETY_ONLY / UNVERIFIED)`
      );
    }
    for (const a of run.out.alerts) {
      if (!/^(ENGINE_MISMATCH|SAFETY_DROP|VERSION_MISMATCH)/.test(a))
        raise("verifier_other", `verifier: ${a}`);
    }
  }

  // ── 3. Slips: the method's membership, minus anything the verifier dropped ──
  let methodSlips: MethodSlips = {};
  if (run.method) {
    methodSlips = stampVerifierSlips(methodSlipsOf(run.method), droppedIds);
    const active: ActiveMethod = {
      date: opts.date,
      slips: methodSlipsOf(run.method),
      legs: methodLegIndex(run.method),
      boardEventIds: new Set(
        slate.selectedTop39.map((r) => eventIdOfRow(r)).filter((x): x is string => x !== null)
      ),
      excluded: droppedIds,
      ...(decided.engineMeta?.engineId === "hfpts" ? { allowUnder: true } : {}),
    };
    setActiveMethod(active);
  } else {
    setActiveMethod(null);
  }

  return {
    slate: { ...slate, verifier: stamp, engineAlerts: alerts, methodSlips },
    engineUsed: "python",
    mode: recordMode,
    ...(hfptsFailure ? { hfptsFailure } : {}),
    alerts,
  };
}

// ── display-only read of a finished run ──────────────────────────────────────

/** Load the board a previous `runEngineSlate` produced, from disk, without
 *  spawning anything: `slate_<date>.json` (validated) plus, when present,
 *  `verify_<date>.json` (verdicts applied). For the display surfaces (`/picks/`,
 *  fixtures-markets HTML, the caption summary), which describe the Python board
 *  but have no engine inputs file to run it themselves. Never throws. */
export function loadPythonSlateFromDisk(args: {
  tmpRoot: string;
  date: string;
  repoRoot?: string;
  readFile?: (path: string) => string;
}): { ok: true; slate: SlateResult; verified: boolean } | { ok: false; detail: string } {
  const outDir = engineOutDir(args.tmpRoot);
  const read = args.readFile ?? ((p: string) => readFileSync(p, "utf8"));
  const slatePath = join(outDir, `slate_${args.date}.json`);
  let raw: unknown;
  try {
    raw = JSON.parse(read(slatePath));
  } catch (e) {
    return {
      ok: false,
      detail: `no readable python slate at ${slatePath}: ${truncate(String(e), 120)}`,
    };
  }
  const v = validateEngineSlate(raw, args.repoRoot ? { repoRoot: args.repoRoot } : {});
  if (!v.ok) {
    return {
      ok: false,
      detail: `python slate at ${slatePath} is invalid (${v.cause}): ${v.violations.slice(0, 3).join("; ")}`,
    };
  }
  let slate = pythonSlateToResult(raw as PythonEngineSlate);
  let verified = false;
  try {
    // [D4] Verdicts are applied only while the verifier is on (a stale verify file must not bite).
    if (!verifierEnabled()) throw new Error("verifier off");
    const out = parseVerifierOutput(JSON.parse(read(verifyFilePath(outDir, args.date))));
    if (out !== null) {
      slate = applyVerifierVerdicts(slate, out).slate;
      verified = true;
    }
  } catch {
    // no verdicts yet (pipeline still running) - show the board as the engine wrote it
  }
  return { ok: true, slate, verified };
}
