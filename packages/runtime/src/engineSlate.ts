/**
 * [2026-10-04 P8 — engine-merge TS seam] The ONE facade every board caller uses
 * to get a slate, whichever engine decides it (plan §4.2).
 *
 * Plain English: callers ask this file for "today's board". Depending on the
 * `ORACLE_ENGINE` setting it returns the old TS engine's board, the new Python
 * engine's board, or the TS board while quietly running Python next to it for
 * comparison. If Python fails in any way, the TS board ships instead and the
 * failure is written on the board — there is always a working answer.
 *
 * ── PUBLIC API (stable; the P8 wiring wave builds on exactly these names) ────
 *
 *   type   SlateResult            = OracleBetMarketSlate & EngineSlateStamp
 *   type   EngineSlateStamp       — optional provenance keys a slate may carry
 *                                   (engine, engineMeta, engineFallback,
 *                                   engineFallbackCause, top39, reserves, ...)
 *   type   PythonEngineSlate      — a slate as Python writes it (schema shape)
 *   type   EngineFailureCause     = "exit" | "timeout" | "spawn" | "schema" | "contract"
 *   type   AnalystMode            = "on" | "off" | "replay"
 *   type   SpawnFn / EngineChild  — injectable child-process seam (tests)
 *   type   EngineSpawnResult      — spawnPythonEngine's resolution
 *   type   EngineValidation       — validateEngineSlate's result
 *   type   RunEngineSlateOpts     — runEngineSlate's options
 *   type   EngineSlateRun         — runEngineSlate's result
 *   type   EngineRunRecord        — what `recordRun` is called with
 *
 *   const  ENGINE_DEFAULT_TIMEOUT_MS = 15 min
 *   const  ENGINE_TAIL_BYTES         = 4096
 *   const  ENGINE_CAUSE_DETAIL_MAX   = 300
 *   const  PYTHON_EXIT_MEANING       — 0 ok · 2 bad args/inputs · 3 invalid slate · 4 crash
 *
 *   fn     spawnPythonEngine(opts): Promise<EngineSpawnResult>
 *   fn     killProcessTree(pid)                  — taskkill /T /F (win32) | kill(-pgid) (POSIX)
 *   fn     validateEngineSlate(slate, opts?): EngineValidation
 *   fn     contractViolations(slate): string[]   — the owner-rule checks alone (pure)
 *   fn     pythonSlateToResult(py): SlateResult  — the documented Python→TS adapter
 *   fn     runEngineSlate(opts): Promise<EngineSlateRun>
 *
 * ── MODES (EngineMode from engineSeam.ts) ────────────────────────────────────
 *   ts      tsRun only; the TS slate passes through UNTOUCHED (no engineMeta).
 *   shadow  tsRun DECIDES. Python is spawned concurrently, best-effort; its slate
 *           is read + validated and `<tmpRoot>/oracle_engine/shadow_diff_{date}.json`
 *           is written. The returned slate is the TS object, by reference,
 *           unmodified. Nothing Python does (crash, hang, bad slate, diff-write
 *           failure) can throw out of shadow mode. NOTE: shadow WAITS for Python
 *           (bounded by timeoutMs) so the diff summary is on the result.
 *   python  Python decides. ok + valid ⇒ the Python slate via pythonSlateToResult,
 *           stamped engineMeta.engine = "python". ANY failure ⇒ tsRun's slate
 *           stamped `engineFallback: "ts"` + `engineFallbackCause: "<cause>: <detail≤300>"`.
 *   In shadow and python, `recordRun` (inject `recordPythonEngineRun` from
 *   top39Pipeline — injected, not imported, to avoid an import cycle) is called
 *   once with the Python outcome. A throwing recorder is swallowed.
 *
 * ── VALIDATION ORDER ─────────────────────────────────────────────────────────
 *   Both the JSON schema (contract/slate.schema.json, ajv 2020 — the same
 *   validator slateContract.test.ts uses) and the owner-rule contract checks
 *   run. Any contract violation ⇒ cause "contract" (the more specific, owner-
 *   facing reason, e.g. "Under leg shipped" beats "row/3 must match pattern");
 *   otherwise any schema error ⇒ cause "schema". The violations list carries both.
 */
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import {
  CONTRACT_VERSION,
  MARKET_TYPE_CLASS,
  MARKET_TYPE_SET,
  type MarketType,
  type OracleBetCandidate,
  type OracleBetMarketSlate,
} from "@oracle/engine";
import AjvModule, { type ErrorObject, type ValidateFunction } from "ajv/dist/2020.js";
import { type EngineMode, engineOutDir } from "./engineSeam.js";
import { diffSlates, type ShadowDiff, shadowDiffPath, writeShadowDiff } from "./shadowDiff.js";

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
  /** Set by TS when it fell back to its own board in `python` mode. */
  engineFallback?: "ts";
  /** "<cause>: <detail truncated to 300>". */
  engineFallbackCause?: string;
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
  [k: string]: unknown;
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
  | { ok: true }
  | { ok: false; cause: "schema" | "contract"; violations: string[] };

export interface EngineRunRecord {
  date: string;
  ok: boolean;
  mode: EngineMode;
  cause?: EngineFailureCause;
  detail?: string;
}

export interface RunEngineSlateOpts {
  mode: EngineMode;
  /** The existing TS engine call (e.g. `() => runOracleBetMarketSlate(...)`). */
  tsRun: () => Promise<OracleBetMarketSlate> | OracleBetMarketSlate;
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
}

export interface EngineSlateRun {
  slate: SlateResult;
  engineUsed: "ts" | "python";
  mode: EngineMode;
  fallback?: { cause: EngineFailureCause; detail: string };
  shadow?: {
    /** Written diff path, null when the write failed. */
    path: string | null;
    summary: ShadowDiff["counts"] | null;
    python: { ok: true } | { ok: false; cause: EngineFailureCause; detail: string };
  };
}

// ── Constants ───────────────────────────────────────────────────────────────

export const ENGINE_DEFAULT_TIMEOUT_MS = 15 * 60_000;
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

// ── spawnPythonEngine ───────────────────────────────────────────────────────

export interface SpawnPythonEngineOpts {
  date: string;
  inputsPath: string;
  sidecarPath: string;
  nowUtc: Date | string;
  /** Directory Python writes `slate_{date}.json` into (= engineOutDir(tmpRoot)). */
  outDir: string;
  analyst: AnalystMode;
  repoRoot?: string;
  pythonBin?: string;
  timeoutMs?: number;
  spawnFn?: SpawnFn;
  killTree?: (pid: number | undefined) => void;
}

/** Run `python -m tools.oracle_engine run ...` and report how it ended. Only
 *  produces causes exit / timeout / spawn — reading and validating the slate
 *  is the caller's job (see runEngineSlate). Never rejects. */
export function spawnPythonEngine(opts: SpawnPythonEngineOpts): Promise<EngineSpawnResult> {
  const started = Date.now();
  const py = opts.pythonBin ?? process.env.PYTHON_BIN ?? "python";
  const nowIso = opts.nowUtc instanceof Date ? opts.nowUtc.toISOString() : opts.nowUtc;
  const args = [
    "-m",
    "tools.oracle_engine",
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
  const slatePath = join(opts.outDir, `slate_${opts.date}.json`);
  const timeoutMs = opts.timeoutMs ?? ENGINE_DEFAULT_TIMEOUT_MS;
  const killTree = opts.killTree ?? killProcessTree;
  const spawnFn = opts.spawnFn ?? defaultSpawn;

  return new Promise<EngineSpawnResult>((resolvePromise) => {
    let out = "";
    let err = "";
    let settled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const fail = (cause: EngineFailureCause, detail: string): void => {
      if (settled) return;
      settled = true;
      if (timer) clearTimeout(timer);
      resolvePromise({
        ok: false,
        cause,
        detail,
        stdoutTail: tail(out),
        stderrTail: tail(err),
        durationMs: Date.now() - started,
      });
    };

    let child: EngineChild;
    try {
      child = spawnFn(py, args, {
        cwd: opts.repoRoot ?? DEFAULT_REPO_ROOT,
        env: process.env,
        detached: process.platform !== "win32",
      });
    } catch (e) {
      fail("spawn", `${py}: ${String(e)}`);
      return;
    }

    child.stdout?.on("data", (d) => {
      out = tail(out + d.toString());
    });
    child.stderr?.on("data", (d) => {
      err = tail(err + d.toString());
    });
    child.on("error", (e) => fail("spawn", `${py}: ${e.message}`));
    child.on("close", (code, signal) => {
      if (settled) return;
      if (code === 0) {
        settled = true;
        if (timer) clearTimeout(timer);
        resolvePromise({
          ok: true,
          slatePath,
          stdoutTail: tail(out),
          durationMs: Date.now() - started,
        });
        return;
      }
      const meaning = code != null ? (PYTHON_EXIT_MEANING[code] ?? "unknown") : `signal ${signal}`;
      const errTail = err.trim().slice(-200);
      fail("exit", `exit ${code ?? "null"} (${meaning})${errTail ? ` — ${errTail}` : ""}`);
    });

    timer = setTimeout(() => {
      if (settled) return;
      killTree(child.pid);
      fail("timeout", `no exit after ${timeoutMs}ms — process tree killed`);
    }, timeoutMs);
  });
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

/** The owner-rule checks the schema cannot express. Pure; never throws.
 *  Checked on the shipped lists (`selectedTop39` and `top39`). */
export function contractViolations(slate: unknown): string[] {
  if (!isRecord(slate)) return ["slate is not an object"];
  const v: string[] = [];
  const sv = slate.schemaVersion;
  if (typeof sv === "string" && sv.split(".")[0] !== CONTRACT_VERSION.split(".")[0]) {
    v.push(`schemaVersion ${sv} is not major-compatible with ${CONTRACT_VERSION}`);
  }
  for (const list of ["selectedTop39", "top39"] as const) {
    const rows = rowsOf(slate[list]);
    if (rows.length > 39) v.push(`${list}: ${rows.length} rows exceeds the 39 ceiling`);
    const seen = new Map<string, number>();
    rows.forEach((r, i) => {
      const at = `${list}[${i}] ${String(r.home ?? "?")} v ${String(r.away ?? "?")}`;
      const mt = r.marketType;
      if (typeof mt !== "string" || mt === "") {
        v.push(`${at}: missing marketType`);
      } else if (!MARKET_TYPE_SET.has(mt)) {
        v.push(`${at}: unknown marketType "${mt}"`);
      } else if (MARKET_TYPE_CLASS[mt as MarketType].underLeg) {
        v.push(`${at}: Under leg "${mt}" on the board (owner rule 2 — pivot, never ship)`);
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
  return { ok: true };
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

// ── runEngineSlate ──────────────────────────────────────────────────────────

type PythonOutcome =
  | { ok: true; slate: PythonEngineSlate; raw: unknown }
  | { ok: false; cause: EngineFailureCause; detail: string; raw: unknown };

async function runAndValidatePython(opts: RunEngineSlateOpts): Promise<PythonOutcome> {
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
    ...(opts.repoRoot ? { repoRoot: opts.repoRoot } : {}),
    ...(opts.pythonBin ? { pythonBin: opts.pythonBin } : {}),
    ...(opts.timeoutMs != null ? { timeoutMs: opts.timeoutMs } : {}),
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
  // priced for THIS run's date and clock; a mismatch is never diffed or shipped.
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

/** The facade. See the file header for the per-mode contract. */
export async function runEngineSlate(opts: RunEngineSlateOpts): Promise<EngineSlateRun> {
  const log = opts.log ?? ((line: string) => process.stdout.write(`${line}\n`));
  const nowIso = opts.nowUtc instanceof Date ? opts.nowUtc.toISOString() : opts.nowUtc;

  if (opts.mode === "ts") {
    const slate: SlateResult = await opts.tsRun();
    return { slate, engineUsed: "ts", mode: "ts" };
  }

  if (opts.mode === "shadow") {
    // Python starts first and runs alongside tsRun; it can never reject.
    const pyPromise: Promise<PythonOutcome> = runAndValidatePython(opts).catch(
      (e: unknown): PythonOutcome => ({ ok: false, cause: "spawn", detail: String(e), raw: null })
    );
    const slate: SlateResult = await opts.tsRun();
    const py = await pyPromise;
    let path: string | null = null;
    let summary: ShadowDiff["counts"] | null = null;
    try {
      const diff = diffSlates(slate, py.raw, {
        date: opts.date,
        nowUtc: nowIso,
        inputsHash: inputsHashOf(opts),
        python: py.ok ? { ok: true } : { ok: false, cause: py.cause, detail: py.detail },
      });
      summary = diff.counts;
      path = writeShadowDiff(opts.tmpRoot, opts.date, diff, opts.writeFile);
    } catch {
      path = null;
    }
    safeRecord(opts, {
      date: opts.date,
      ok: py.ok,
      mode: "shadow",
      ...(py.ok ? {} : { cause: py.cause, detail: py.detail }),
    });
    try {
      log(
        `[engine] shadow: TS decided · python ${py.ok ? "ok" : `${py.cause}: ${truncate(py.detail, 200)}`}` +
          ` · diff ${path ?? `write failed (${shadowDiffPath(opts.tmpRoot, opts.date)})`}`
      );
    } catch {
      // a broken log sink must not break the board
    }
    return {
      slate,
      engineUsed: "ts",
      mode: "shadow",
      shadow: {
        path,
        summary,
        python: py.ok ? { ok: true } : { ok: false, cause: py.cause, detail: py.detail },
      },
    };
  }

  // mode === "python"
  let py: PythonOutcome;
  try {
    py = await runAndValidatePython(opts);
  } catch (e) {
    py = { ok: false, cause: "spawn", detail: String(e), raw: null };
  }
  if (py.ok) {
    safeRecord(opts, { date: opts.date, ok: true, mode: "python" });
    log(`[engine] python decided the board (${py.slate.selectedTop39.length} rows)`);
    return { slate: pythonSlateToResult(py.slate), engineUsed: "python", mode: "python" };
  }
  const detail = truncate(py.detail, ENGINE_CAUSE_DETAIL_MAX);
  safeRecord(opts, { date: opts.date, ok: false, mode: "python", cause: py.cause, detail });
  log(`[engine][ALERT] python failed (${py.cause}: ${detail}) — TS board ships (engineFallback)`);
  const ts = await opts.tsRun();
  const slate: SlateResult = {
    ...ts,
    engineFallback: "ts",
    engineFallbackCause: `${py.cause}: ${detail}`,
  };
  return { slate, engineUsed: "ts", mode: "python", fallback: { cause: py.cause, detail } };
}
