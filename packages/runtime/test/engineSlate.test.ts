import { EventEmitter } from "node:events";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { CONTRACT_VERSION, type OracleBetMarketSlate } from "@oracle/engine";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { HFPTS_ENGINE_MODULE, LEGACY_ENGINE_MODULE } from "../src/engineSeam.js";
import {
  applyVerifierVerdicts,
  type EngineAlert,
  type EngineChild,
  type EngineRunRecord,
  loadPythonSlateFromDisk,
  parseVerifierOutput,
  pythonSlateToResult,
  type RunEngineSlateOpts,
  runEngineSlate,
  type SlateResult,
  type SpawnFn,
  spawnPythonEngine,
  spawnVerifier,
  validateEngineSlate,
  verifierStatusLine,
} from "../src/engineSlate.js";
import { buildSlipPolicy, getActiveMethod, setActiveMethod } from "../src/slipPolicy.js";

/** [2026-10-11 W5b] The engine facade. No real python runs here: every spawn goes
 *  through a fake child that writes (or does not write) the slate, the method file
 *  and the verifier verdicts. The TS engine is RETIRED (D20a): `tsRun` is passed to
 *  every run and asserted NEVER called.
 *
 *  Replaced vs the pre-W5b file (and why):
 *   - "mode ts" test (TS slate passed through untouched): TS is no longer a decider.
 *   - "falls back to TS on <cause>" x10 + timeout + inputs-missing: the fallback is
 *     retired; the same failure causes now assert the NO-BET card + alert.
 *   - "mode shadow" x5: shadow is retired (behaves as python + deprecation log). */

let tmpRoot: string;
beforeEach(() => {
  tmpRoot = mkdtempSync(join(tmpdir(), "engineSlate-"));
  // [2026-10-28 D4] The Sonnet verifier is OFF by default; the verifier cases below
  // exercise it, so the suite turns it on (the "verifier off" cases pass `env: {}`).
  vi.stubEnv("ORACLE_VERIFIER", "on");
});
afterEach(() => {
  vi.unstubAllEnvs();
  setActiveMethod(null);
  rmSync(tmpRoot, { recursive: true, force: true });
});

const DATE = "2026-10-02";
const NOW_ISO = "2026-10-02T08:57:00.000Z";

function pyRow(i: number, over: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    home: `Home${i}`,
    away: `Away${i}`,
    league: "1st Division",
    kickoffUtc: "2026-10-02T17:00:00Z",
    eventId: `sr:match:${i}`,
    market: "Over 2.5 Goals",
    marketType: "over25",
    bookOdds: 1.9,
    ev: 0.05,
    track: "value",
    stakePct: 1,
    ...over,
  };
}

function pySlate(rows: Array<Record<string, unknown>>): Record<string, unknown> {
  return {
    schemaVersion: CONTRACT_VERSION,
    engine: "python",
    date: DATE,
    nowUtc: "2026-10-02T08:57:00Z",
    engineMeta: {
      engine: "python",
      schemaVersion: CONTRACT_VERSION,
      analystStatus: "off",
      inputsHash: "abc",
    },
    boardCounts: { ceiling: 39, selectedRows: rows.length },
    fixturesAnalyzed: 10,
    viableCount: rows.length,
    fixtureCount: rows.length,
    top39: rows,
    selectedTop39: rows,
    reserves: [],
    noBet: false,
  };
}

/** `method_<date>.json` for a set of board rows: one STRONG over-2.5 pick each,
 *  and the five slips (BANKERS = first 2, GOALRICH = first 3, the rest = all). */
function methodFor(
  rows: Array<Record<string, unknown>>,
  over: Record<string, unknown> = {}
): Record<string, unknown> {
  const entry = (r: Record<string, unknown>): Record<string, unknown> => ({
    eventId: r.eventId,
    type_key: "over25",
    tier: "STRONG",
  });
  const all = rows.map(entry);
  return {
    METHOD_VERSION: "test",
    NOW: NOW_ISO,
    slips: {
      BANKERS: all.slice(0, 2),
      GOALS: all,
      GOALRICH: all.slice(0, 3),
      ACCA39: all,
      FULL: all,
    },
    records: rows.map((r) => ({
      eventId: r.eventId,
      home: r.home,
      away: r.away,
      league: r.league,
      kickoff_utc: r.kickoffUtc,
      pick: {
        type_key: "over25",
        cat: "Over/Under",
        side: "Over 2.5",
        cap_type: "over25",
        contract_market_type: "over25",
        odds: 1.9,
        p: 0.6,
        fair: 0.5,
        tier: "STRONG",
      },
      candidates: [],
    })),
    ...over,
  };
}

function verdictFor(
  rows: Array<Record<string, unknown>>,
  per: Record<string, "PASS" | "DROP" | "SAFETY_ONLY"> = {},
  over: Record<string, unknown> = {}
): Record<string, unknown> {
  const picks = rows.map((r) => ({
    eventId: r.eventId,
    market: "over25",
    verdict: per[String(r.eventId)] ?? "PASS",
    reasons: per[String(r.eventId)] === "DROP" ? ["METHOD_DISAGREE"] : [],
  }));
  const count = (v: string): number => picks.filter((p) => p.verdict === v).length;
  const clean = picks.every((p) => p.verdict === "PASS");
  return {
    mode: "NORMAL",
    picks,
    summary: {
      total: picks.length,
      PASS: count("PASS"),
      DROP: count("DROP"),
      SAFETY_ONLY: count("SAFETY_ONLY"),
    },
    alerts: [],
    all_checks_pass: clean,
    NOW: NOW_ISO,
    ...over,
  };
}

type FakeChild = EngineChild & EventEmitter & { stdout: EventEmitter; stderr: EventEmitter };
interface Call {
  cmd: string;
  args: readonly string[];
  cwd: string;
}

interface Behaviour {
  // ── python engine ──
  slate?: unknown;
  rawSlate?: string;
  code?: number;
  hang?: boolean;
  spawnThrows?: boolean;
  errorEvent?: boolean;
  stderr?: string;
  /** What lands in method_<date>.json. Default: `methodFor(slate rows)`. `false` = not written. */
  method?: unknown;
  // ── verifier ──
  verifier?: {
    /** Written to --out. Default: every pick PASS. `false` = nothing written. */
    verdict?: unknown;
    rawVerdict?: string;
    code?: number;
    stdout?: string;
    hang?: boolean;
    spawnThrows?: boolean;
    errorEvent?: boolean;
  };
}

/** A fake python. Dispatches on the module name: tools.oracle_engine writes the
 *  slate + method files into --out; tools.oracle_verify writes its verdicts to --out. */
function fakeSpawn(b: Behaviour): { spawnFn: SpawnFn; calls: Call[] } {
  const calls: Call[] = [];
  const spawnFn: SpawnFn = (cmd, args, options) => {
    calls.push({ cmd, args, cwd: options.cwd });
    const isVerifier = args[1] === "tools.oracle_verify";
    const v = b.verifier ?? {};
    if (isVerifier ? v.spawnThrows : b.spawnThrows) throw new Error("ENOENT python");
    const child = Object.assign(new EventEmitter(), {
      pid: isVerifier ? 5252 : 4242,
      stdout: new EventEmitter(),
      stderr: new EventEmitter(),
    }) as FakeChild;
    setImmediate(() => {
      if (isVerifier ? v.errorEvent : b.errorEvent) {
        child.emit("error", new Error("spawn python ENOENT"));
        return;
      }
      if (isVerifier ? v.hang : b.hang) return;
      const out = args[args.indexOf("--out") + 1] as string;
      if (isVerifier) {
        const rows = ((b.slate as { selectedTop39?: Array<Record<string, unknown>> } | undefined)
          ?.selectedTop39 ?? []) as Array<Record<string, unknown>>;
        if (v.rawVerdict != null) writeFileSync(out, v.rawVerdict);
        else if (v.verdict !== false)
          writeFileSync(out, JSON.stringify(v.verdict ?? verdictFor(rows)));
        child.stdout.emit("data", Buffer.from(v.stdout ?? "ALL CHECKS PASS\n"));
        child.emit("close", v.code ?? 0, null);
        return;
      }
      if (b.rawSlate != null) writeFileSync(join(out, `slate_${DATE}.json`), b.rawSlate);
      else if (b.slate !== undefined) {
        writeFileSync(join(out, `slate_${DATE}.json`), JSON.stringify(b.slate));
        const rows = (b.slate as { selectedTop39: Array<Record<string, unknown>> }).selectedTop39;
        if (b.method !== false)
          writeFileSync(
            join(out, `method_${DATE}.json`),
            JSON.stringify(b.method ?? methodFor(rows))
          );
      }
      child.stdout.emit("data", Buffer.from("python says hi\n"));
      if (b.stderr) child.stderr.emit("data", Buffer.from(b.stderr));
      child.emit("close", b.code ?? 0, null);
    });
    return child;
  };
  return { spawnFn, calls };
}

function baseOpts(over: Partial<RunEngineSlateOpts> = {}): RunEngineSlateOpts & {
  alerts: EngineAlert[];
} {
  const inputsPath = join(tmpRoot, "inputs.json");
  writeFileSync(inputsPath, '{"date":"2026-10-02"}');
  const alerts: EngineAlert[] = [];
  return {
    mode: "python",
    date: DATE,
    inputsPath,
    sidecarPath: "sidecar.json.gz",
    nowUtc: new Date("2026-10-02T08:57:00Z"),
    analyst: "off",
    tmpRoot,
    log: () => {},
    alert: (a) => alerts.push(a),
    ...over,
    alerts,
  };
}

const SCHEMA_KEYS = new Set(
  Object.keys(
    (
      JSON.parse(
        readFileSync(new URL("../../../contract/slate.schema.json", import.meta.url), "utf8")
      ) as { properties: Record<string, unknown> }
    ).properties
  )
);

const tsNever = (): OracleBetMarketSlate => {
  throw new Error("tsRun must never be called (D20a)");
};

describe("spawnPythonEngine", () => {
  it("passes the full plan §4.2 argument list", async () => {
    const { spawnFn, calls } = fakeSpawn({ slate: pySlate([]) });
    const r = await spawnPythonEngine({
      date: DATE,
      inputsPath: "in.json",
      sidecarPath: "side.json",
      nowUtc: new Date("2026-10-02T08:57:00Z"),
      outDir: tmpRoot,
      analyst: "replay",
      pythonBin: "py3",
      repoRoot: "/repo",
      spawnFn,
    });
    expect(r.ok).toBe(true);
    expect(calls[0]?.cmd).toBe("py3");
    expect(calls[0]?.cwd).toBe("/repo");
    // [2026-10-28] The default module is the HFPTS engine; the old one is opt-in.
    expect(calls[0]?.args).toEqual([
      "-m",
      "tools.hfpts_selection_engine",
      "run",
      "--date",
      DATE,
      "--inputs",
      "in.json",
      "--sidecar",
      "side.json",
      "--now",
      "2026-10-02T08:57:00.000Z",
      "--out",
      tmpRoot,
      "--analyst",
      "replay",
    ]);
    if (r.ok) expect(r.stdoutTail).toContain("python says hi");
  });

  it("module: 'tools.oracle_engine' spawns the deprecated engine with the same arguments", async () => {
    const { spawnFn, calls } = fakeSpawn({ slate: pySlate([]) });
    await spawnPythonEngine({
      date: DATE,
      inputsPath: "in.json",
      sidecarPath: "side.json",
      nowUtc: "2026-10-02T08:57:00Z",
      outDir: tmpRoot,
      analyst: "off",
      module: LEGACY_ENGINE_MODULE,
      spawnFn,
    });
    expect(calls[0]?.args.slice(0, 3)).toEqual(["-m", "tools.oracle_engine", "run"]);
    expect(HFPTS_ENGINE_MODULE).toBe("tools.hfpts_selection_engine");
  });

  it("names the exit-code meaning on a non-zero exit", async () => {
    const { spawnFn } = fakeSpawn({ code: 3, stderr: "row 4 Under leg" });
    const r = await spawnPythonEngine({
      date: DATE,
      inputsPath: "i",
      sidecarPath: "s",
      nowUtc: "2026-10-02T08:57:00Z",
      outDir: tmpRoot,
      analyst: "off",
      spawnFn,
    });
    expect(r.ok).toBe(false);
    if (!r.ok) {
      expect(r.cause).toBe("exit");
      expect(r.detail).toContain("exit 3 (invalid slate)");
      expect(r.stderrTail).toContain("Under leg");
    }
  });
});

describe("spawnVerifier", () => {
  it("runs `python -m tools.oracle_verify --slate <METHOD file> ... --profile normative --out <verify file>`", async () => {
    const rows = [pyRow(1)];
    const { spawnFn, calls } = fakeSpawn({ slate: pySlate(rows) });
    const r = await spawnVerifier({
      slatePath: "out/method_2026-10-02.json",
      sidecarPath: "side.json",
      nowUtc: new Date("2026-10-02T08:57:00Z"),
      outPath: join(tmpRoot, "verify_2026-10-02.json"),
      pythonBin: "py3",
      repoRoot: "/repo",
      spawnFn,
    });
    expect(r.ok).toBe(true);
    expect(calls[0]?.cmd).toBe("py3");
    expect(calls[0]?.cwd).toBe("/repo");
    expect(calls[0]?.args).toEqual([
      "-m",
      "tools.oracle_verify",
      "--slate",
      "out/method_2026-10-02.json",
      "--sidecar",
      "side.json",
      "--now",
      NOW_ISO,
      "--profile",
      "normative",
      "--out",
      join(tmpRoot, "verify_2026-10-02.json"),
    ]);
  });

  it("exit 1 is a finished run (verdicts in --out); any other exit is a crash", async () => {
    const one = await spawnVerifier({
      slatePath: "m",
      sidecarPath: "s",
      nowUtc: NOW_ISO,
      outPath: join(tmpRoot, "v.json"),
      spawnFn: fakeSpawn({ verifier: { code: 1, stdout: "" } }).spawnFn,
    });
    expect(one).toMatchObject({ ok: true, exitCode: 1 });
    const two = await spawnVerifier({
      slatePath: "m",
      sidecarPath: "s",
      nowUtc: NOW_ISO,
      outPath: join(tmpRoot, "v.json"),
      spawnFn: fakeSpawn({ verifier: { code: 2 } }).spawnFn,
    });
    expect(two).toMatchObject({ ok: false, cause: "exit" });
  });
});

describe("validateEngineSlate", () => {
  it("accepts a valid python slate", () => {
    expect(validateEngineSlate(pySlate([pyRow(1), pyRow(2)]))).toEqual({ ok: true });
  });

  it("accepts an Under leg now (D5: the owner relaxed the Under rule)", () => {
    expect(validateEngineSlate(pySlate([pyRow(1, { marketType: "under25" })]))).toEqual({
      ok: true,
    });
  });

  it("flags an unknown marketType as a CONTRACT violation for the old engine, tolerates it (as a warning) for hfpts", () => {
    const old = validateEngineSlate(pySlate([pyRow(1, { marketType: "not_a_market" })]));
    expect(old.ok === false && old.cause).toBe("contract");
    const slate = pySlate([pyRow(1, { marketType: "not_a_market" })]);
    (slate.engineMeta as Record<string, unknown>).engineId = "hfpts";
    const v = validateEngineSlate(slate);
    expect(v.ok).toBe(true);
    expect(v.ok && v.warnings?.join(" ")).toContain("not_a_market");
    // still required to be present
    const blank = pySlate([pyRow(1, { marketType: "" })]);
    (blank.engineMeta as Record<string, unknown>).engineId = "hfpts";
    expect(validateEngineSlate(blank).ok).toBe(false);
  });

  it("ceiling is 40: a 40-row board and an old 39-row board validate, 41 does not", () => {
    const board = (n: number) => pySlate(Array.from({ length: n }, (_, i) => pyRow(i)));
    expect(validateEngineSlate(board(39))).toEqual({ ok: true });
    expect(validateEngineSlate(board(40))).toEqual({ ok: true });
    expect(validateEngineSlate(board(41)).ok).toBe(false);
  });

  it("flags a missing marketType, a 41-row board, a duplicate fixture", () => {
    const missing = pyRow(1);
    delete missing.marketType;
    const a = validateEngineSlate(pySlate([missing]));
    expect(a.ok === false && a.cause).toBe("contract");
    const b = validateEngineSlate(pySlate(Array.from({ length: 41 }, (_, i) => pyRow(i))));
    expect(b.ok === false && b.cause).toBe("contract");
    expect(b.ok === false && b.violations.join(" ")).toContain("exceeds the 40 ceiling");
    const c = validateEngineSlate(pySlate([pyRow(1), pyRow(1, { marketType: "btts_yes" })]));
    expect(c.ok === false && c.violations.join(" ")).toContain("second row on one fixture");
  });

  it("flags a Supported row without track supported, and a staked Supported row", () => {
    const a = validateEngineSlate(pySlate([pyRow(1, { tier: "supported", stakePct: 0 })]));
    expect(a.ok === false && a.violations.join(" ")).toContain('without track:"supported"');
    const b = validateEngineSlate(pySlate([pyRow(1, { track: "supported", stakePct: 0.5 })]));
    expect(b.ok === false && b.violations.join(" ")).toContain("carries stake");
    expect(validateEngineSlate(pySlate([pyRow(1, { track: "supported", stakePct: 0 })]))).toEqual({
      ok: true,
    });
  });

  it("reports a pure schema problem as cause schema", () => {
    const s = { ...pySlate([pyRow(1)]), surpriseField: 1 };
    const v = validateEngineSlate(s);
    expect(v.ok === false && v.cause).toBe("schema");
  });
});

describe("runEngineSlate — clean path", () => {
  it("python decides, the verifier passes it: stamped clean, TS never called, 5 slips built from the method file", async () => {
    const rows = [pyRow(1), pyRow(2, { bookOdds: "2.10" }), pyRow(3)];
    const { spawnFn, calls } = fakeSpawn({ slate: pySlate(rows) });
    const tsRun = vi.fn(tsNever);
    const records: EngineRunRecord[] = [];
    const opts = baseOpts({ tsRun, spawnFn, recordRun: (x) => records.push(x) });
    const r = await runEngineSlate(opts);

    expect(r.engineUsed).toBe("python");
    expect(r.fallback).toBeUndefined();
    expect(tsRun).not.toHaveBeenCalled();
    expect(r.slate.engineMeta?.engine).toBe("python");
    expect(r.slate.selectedTop39).toHaveLength(3);
    expect(r.slate.selectedTop39[1]?.bookOdds).toBe(2.1);
    expect(r.slate.noBet).toBe(false);
    expect(r.slate.verifier).toMatchObject({ status: "ALL CHECKS PASS", outcome: "clean" });
    expect(r.slate.engineAlerts).toEqual([]);
    expect(opts.alerts).toEqual([]);
    expect(records).toEqual([{ date: DATE, ok: true, mode: "python" }]);

    // engine first, then the verifier, with the METHOD file as --slate
    expect(calls.map((c) => c.args[1])).toEqual(["tools.oracle_engine", "tools.oracle_verify"]);
    const v = calls[1]?.args ?? [];
    expect(v[v.indexOf("--slate") + 1]).toBe(join(tmpRoot, "oracle_engine", `method_${DATE}.json`));
    expect(v[v.indexOf("--out") + 1]).toBe(join(tmpRoot, "oracle_engine", `verify_${DATE}.json`));
    expect(v[v.indexOf("--profile") + 1]).toBe("normative");
    expect(v[v.indexOf("--now") + 1]).toBe(NOW_ISO);
    expect(v[v.indexOf("--sidecar") + 1]).toBe("sidecar.json.gz");

    // five slips, in the method's own order
    expect(Object.keys(r.slate.methodSlips ?? {})).toEqual([
      "BANKERS",
      "GOALS",
      "GOALRICH",
      "ACCA39",
      "FULL",
    ]);
    const policy = buildSlipPolicy(r.slate.selectedTop39 as never, "on");
    expect(policy.codes.map((c) => c.kind)).toEqual([
      "BANKERS",
      "GOALS",
      "GOALRICH",
      "ACCA39",
      "FULL",
    ]);
    expect(policy.codes.map((c) => c.legs.length)).toEqual([2, 3, 3, 3, 3]);
  });

  it.each([
    "ts",
    "shadow",
  ] as const)("ORACLE_ENGINE=%s is retired: logs a deprecation warning and behaves as python", async (mode) => {
    const { spawnFn, calls } = fakeSpawn({ slate: pySlate([pyRow(1)]) });
    const tsRun = vi.fn(tsNever);
    const lines: string[] = [];
    const r = await runEngineSlate(baseOpts({ mode, tsRun, spawnFn, log: (l) => lines.push(l) }));
    expect(lines.join("\n")).toContain("DEPRECATED");
    expect(r.engineUsed).toBe("python");
    expect(r.slate.selectedTop39).toHaveLength(1);
    expect(calls.map((c) => c.args[1])).toEqual(["tools.oracle_engine", "tools.oracle_verify"]);
    expect(tsRun).not.toHaveBeenCalled();
  });
});

describe("runEngineSlate — Python failure => NO-BET card (D20a)", () => {
  const failureCases: Array<{ name: string; cause: string; behaviour: Behaviour }> = [
    { name: "non-zero exit", cause: "exit", behaviour: { code: 4, stderr: "Traceback boom" } },
    { name: "spawn throws", cause: "spawn", behaviour: { spawnThrows: true } },
    { name: "spawn error event", cause: "spawn", behaviour: { errorEvent: true } },
    { name: "unreadable slate", cause: "schema", behaviour: { rawSlate: "{not json" } },
    {
      name: "schema violation",
      cause: "schema",
      behaviour: { slate: { ...pySlate([pyRow(1)]), surpriseField: true } },
    },
    {
      name: "unknown marketType",
      cause: "contract",
      behaviour: { slate: pySlate([pyRow(1, { marketType: "not_a_market" })]) },
    },
    {
      name: "missing marketType",
      cause: "contract",
      behaviour: {
        slate: pySlate([
          Object.fromEntries(Object.entries(pyRow(1)).filter(([k]) => k !== "marketType")),
        ]),
      },
    },
    {
      // [P8 review] another run's slate for the same date (different clock)
      name: "a slate priced for another clock",
      cause: "contract",
      behaviour: { slate: { ...pySlate([pyRow(1)]), nowUtc: "2026-10-02T11:00:00Z" } },
    },
    {
      name: "a slate for another date",
      cause: "contract",
      behaviour: { slate: { ...pySlate([pyRow(1)]), date: "2026-10-01" } },
    },
    {
      name: "41 rows",
      cause: "contract",
      behaviour: { slate: pySlate(Array.from({ length: 41 }, (_, i) => pyRow(i))) },
    },
  ];

  for (const c of failureCases) {
    it(`ships a NO-BET card + alert on ${c.name} (cause ${c.cause}); tsRun never called`, async () => {
      const { spawnFn, calls } = fakeSpawn(c.behaviour);
      const tsRun = vi.fn(tsNever);
      const records: EngineRunRecord[] = [];
      const opts = baseOpts({ tsRun, spawnFn, recordRun: (x) => records.push(x) });
      const r = await runEngineSlate(opts);

      expect(tsRun).not.toHaveBeenCalled();
      expect(r.fallback?.cause).toBe(c.cause);
      const s = r.slate;
      expect(s.noBet).toBe(true);
      expect(s.noBetCause?.startsWith(`ENGINE_FAILURE ${c.cause}: `)).toBe(true);
      expect(s.selectedTop39).toEqual([]);
      expect(s.top39).toEqual([]);
      expect(s.engineFailure?.cause).toBe(c.cause);
      expect(s.engineFallback).toBeUndefined();
      expect(s.methodSlips).toEqual({});
      expect(s.verifier?.outcome).toBe("unverified");
      // the schema-governed part of the card is a valid slate (the TS-side stamps -
      // engineFailure / verifier / methodSlips / candidates - are outside the contract)
      const inSchema = Object.fromEntries(Object.entries(s).filter(([k]) => SCHEMA_KEYS.has(k)));
      expect(validateEngineSlate(inSchema)).toEqual({ ok: true });
      // verifier was never started (nothing to verify)
      expect(calls.every((x) => x.args[1] === "tools.oracle_engine")).toBe(true);
      // operational alert on both channels: log-prefixed line on the slate + the sink
      expect(opts.alerts.map((a) => a.code)).toEqual(["engine_failure"]);
      expect(opts.alerts[0]?.line).toContain("[pipeline][ALERT]");
      expect(s.engineAlerts).toEqual(opts.alerts.map((a) => a.line));
      expect(records).toHaveLength(1);
      expect(records[0]?.ok).toBe(false);
      expect(records[0]?.cause).toBe(c.cause);
      // no stale method slot survives a failed run
      expect(getActiveMethod()).toBeNull();
    });
  }

  it("on timeout kills the whole process tree and ships the NO-BET card", async () => {
    const { spawnFn } = fakeSpawn({ hang: true });
    const killTree = vi.fn();
    const tsRun = vi.fn(tsNever);
    const r = await runEngineSlate(baseOpts({ tsRun, spawnFn, killTree, timeoutMs: 30 }));
    expect(r.fallback?.cause).toBe("timeout");
    expect(killTree).toHaveBeenCalledWith(4242);
    expect(r.slate.noBetCause).toContain("ENGINE_FAILURE timeout:");
    expect(tsRun).not.toHaveBeenCalled();
  });

  it("with no inputs file Python is never spawned; NO-BET card + alert", async () => {
    const { spawnFn, calls } = fakeSpawn({ slate: pySlate([]) });
    const opts = baseOpts({ spawnFn, inputsPath: null });
    const r = await runEngineSlate(opts);
    expect(r.fallback?.cause).toBe("spawn");
    expect(calls).toHaveLength(0);
    expect(r.slate.noBet).toBe(true);
    expect(opts.alerts.map((a) => a.code)).toEqual(["engine_failure"]);
  });

  it("a throwing recorder, alert sink or log sink never breaks the card", async () => {
    const { spawnFn } = fakeSpawn({ code: 2 });
    const r = await runEngineSlate(
      baseOpts({
        spawnFn,
        recordRun: () => {
          throw new Error("disk full");
        },
        alert: () => {
          throw new Error("sink down");
        },
        log: () => {
          throw new Error("log sink broken");
        },
      })
    );
    expect(r.slate.noBet).toBe(true);
  });
});

describe("runEngineSlate — independent verifier (D20 / D20e)", () => {
  it("DROP removes the pick from the board AND from every slip, and alerts", async () => {
    const rows = [pyRow(1), pyRow(2), pyRow(3)];
    const { spawnFn } = fakeSpawn({
      slate: pySlate(rows),
      verifier: { verdict: verdictFor(rows, { "sr:match:2": "DROP" }), code: 1, stdout: "" },
    });
    const opts = baseOpts({ spawnFn });
    const r = await runEngineSlate(opts);
    const ids = (xs: Array<Record<string, unknown>>): unknown[] => xs.map((x) => x.eventId);

    expect(ids(r.slate.selectedTop39 as never)).toEqual(["sr:match:1", "sr:match:3"]);
    expect(ids(r.slate.top39 as never)).toEqual(["sr:match:1", "sr:match:3"]);
    expect(ids(r.slate.candidates as never)).not.toContain("sr:match:2");
    expect(r.slate.boardCounts?.selectedRows).toBe(2);
    expect(r.slate.verifier).toMatchObject({
      outcome: "partial",
      dropped: 1,
      droppedEventIds: ["sr:match:2"],
      status: "1 dropped",
    });
    // slips: the dropped fixture is gone from the method's lists and from the built codes
    for (const k of ["BANKERS", "GOALS", "GOALRICH", "ACCA39", "FULL"] as const) {
      expect((r.slate.methodSlips?.[k] ?? []).map((e) => e.eventId)).not.toContain("sr:match:2");
    }
    const policy = buildSlipPolicy(r.slate.selectedTop39 as never, "on");
    const legEvents = policy.codes.flatMap((c) => c.legs.map((l) => l.eventId));
    expect(legEvents).not.toContain("sr:match:2");
    expect(policy.codes.find((c) => c.kind === "FULL")?.legs).toHaveLength(2);
    expect(policy.codes.find((c) => c.kind === "FULL")?.dropped?.[0]?.reason).toContain(
      "verifier DROP"
    );
    expect(opts.alerts.map((a) => a.code)).toContain("verifier_drop");
  });

  it("dropping every pick turns the board into a NO-BET with a stated cause", async () => {
    const rows = [pyRow(1)];
    const { spawnFn } = fakeSpawn({
      slate: pySlate(rows),
      verifier: { verdict: verdictFor(rows, { "sr:match:1": "DROP" }), code: 1, stdout: "" },
    });
    const r = await runEngineSlate(baseOpts({ spawnFn }));
    expect(r.slate.selectedTop39).toEqual([]);
    expect(r.slate.noBet).toBe(true);
    expect(r.slate.noBetCause).toContain("verifier dropped all 1");
  });

  it("ENGINE_MISMATCH: safety-passing picks ship labelled ENGINE_MISMATCH + alert", async () => {
    const rows = [pyRow(1), pyRow(2)];
    const { spawnFn } = fakeSpawn({
      slate: pySlate(rows),
      verifier: {
        verdict: verdictFor(
          rows,
          { "sr:match:1": "SAFETY_ONLY", "sr:match:2": "SAFETY_ONLY" },
          { mode: "ENGINE_MISMATCH", alerts: ["ENGINE_MISMATCH share 0.40"] }
        ),
        code: 1,
        stdout: "",
      },
    });
    const opts = baseOpts({ spawnFn });
    const r = await runEngineSlate(opts);
    const labels = r.slate.selectedTop39.map(
      (x) => (x as unknown as { verifierLabel?: string }).verifierLabel
    );
    expect(labels).toEqual(["ENGINE_MISMATCH", "ENGINE_MISMATCH"]);
    expect(r.slate.verifier).toMatchObject({
      outcome: "partial",
      mode: "ENGINE_MISMATCH",
      labelled: 2,
    });
    expect(r.slate.verifier?.status).toContain("ENGINE_MISMATCH");
    expect(opts.alerts.map((a) => a.code)).toContain("verifier_mismatch");
    // labelled picks still ship on the slips (only DROP removes)
    expect(buildSlipPolicy(r.slate.selectedTop39 as never, "on").codes).toHaveLength(5);
  });

  it("SAFETY_ONLY (version guard): picks ship labelled SAFETY_ONLY + alert", async () => {
    const rows = [pyRow(1)];
    const { spawnFn } = fakeSpawn({
      slate: pySlate(rows),
      verifier: {
        verdict: verdictFor(rows, { "sr:match:1": "SAFETY_ONLY" }, { mode: "SAFETY_ONLY" }),
        code: 1,
        stdout: "",
      },
    });
    const opts = baseOpts({ spawnFn });
    const r = await runEngineSlate(opts);
    expect((r.slate.selectedTop39[0] as unknown as { verifierLabel?: string }).verifierLabel).toBe(
      "SAFETY_ONLY"
    );
    expect(opts.alerts.map((a) => a.code)).toContain("verifier_safety_only");
  });

  const crashCases: Array<{ name: string; verifier: NonNullable<Behaviour["verifier"]> }> = [
    { name: "exit 2 (crash)", verifier: { code: 2, verdict: false, stdout: "" } },
    { name: "spawn error event", verifier: { errorEvent: true } },
    { name: "spawn throws", verifier: { spawnThrows: true } },
    {
      name: "exit 1 with no readable verdicts (uncaught python exception)",
      verifier: { code: 1, verdict: false, stdout: "" },
    },
    { name: "unparseable verdicts", verifier: { code: 1, rawVerdict: "{oops", stdout: "" } },
    {
      name: "verdicts of the wrong shape",
      verifier: { code: 1, rawVerdict: '{"mode":"NORMAL"}', stdout: "" },
    },
    {
      name: "verdicts from another clock",
      verifier: { code: 0, verdict: verdictFor([pyRow(1)], {}, { NOW: "2026-10-02T06:00:00Z" }) },
    },
    { name: "exit 0 without the ALL CHECKS PASS marker", verifier: { code: 0, stdout: "" } },
  ];
  for (const c of crashCases) {
    it(`verifier ${c.name}: picks ship labelled UNVERIFIED + alert, nothing removed`, async () => {
      const rows = [pyRow(1), pyRow(2)];
      const { spawnFn } = fakeSpawn({ slate: pySlate(rows), verifier: c.verifier });
      const opts = baseOpts({ spawnFn });
      const r = await runEngineSlate(opts);
      expect(r.slate.selectedTop39).toHaveLength(2);
      expect(
        r.slate.selectedTop39.map((x) => (x as unknown as { verifierLabel?: string }).verifierLabel)
      ).toEqual(["UNVERIFIED", "UNVERIFIED"]);
      expect(r.slate.verifier?.outcome).toBe("unverified");
      expect(r.slate.verifier?.status.startsWith("UNVERIFIED")).toBe(true);
      expect(opts.alerts.map((a) => a.code)).toContain("verifier_unverified");
      expect(r.slate.noBet).toBe(false);
      // slips are still the method's (nothing was dropped)
      expect(buildSlipPolicy(r.slate.selectedTop39 as never, "on").codes).toHaveLength(5);
    });
  }

  it("verifier timeout kills its process tree and ships UNVERIFIED", async () => {
    const { spawnFn } = fakeSpawn({ slate: pySlate([pyRow(1)]), verifier: { hang: true } });
    const killTree = vi.fn();
    const opts = baseOpts({ spawnFn, killTree, verifierTimeoutMs: 30 });
    const r = await runEngineSlate(opts);
    expect(killTree).toHaveBeenCalledWith(5252);
    expect(r.slate.verifier?.outcome).toBe("unverified");
    expect(r.slate.verifier?.reason).toContain("timeout");
  });

  it("a missing / stale method file means the verifier is not run: UNVERIFIED + no slips", async () => {
    const rows = [pyRow(1)];
    for (const method of [false, methodFor(rows, { NOW: "2026-10-02T06:00:00Z" })] as const) {
      const { spawnFn, calls } = fakeSpawn({ slate: pySlate(rows), method });
      const opts = baseOpts({ spawnFn });
      const r = await runEngineSlate(opts);
      expect(calls.map((c) => c.args[1])).toEqual(["tools.oracle_engine"]);
      expect(r.slate.verifier?.outcome).toBe("unverified");
      expect(r.slate.methodSlips).toEqual({});
      expect(getActiveMethod()).toBeNull();
      expect(opts.alerts.map((a) => a.code)).toContain("verifier_unverified");
    }
  });
});

describe("applyVerifierVerdicts / verifierStatusLine / parseVerifierOutput (pure)", () => {
  const slate = (rows: Array<Record<string, unknown>>): SlateResult =>
    pythonSlateToResult(pySlate(rows) as never);

  it("a board row the verifier never mentions is UNVERIFIED, not PASS", () => {
    const s = slate([pyRow(1), pyRow(2)]);
    const v = parseVerifierOutput(verdictFor([pyRow(1)]));
    const out = applyVerifierVerdicts(s, v);
    expect(
      out.slate.selectedTop39.map((x) => (x as unknown as { verifierLabel?: string }).verifierLabel)
    ).toEqual([undefined, "UNVERIFIED"]);
    expect(out.labelled).toBe(1);
  });

  it("null verifier output labels every row UNVERIFIED and removes none", () => {
    const out = applyVerifierVerdicts(slate([pyRow(1)]), null);
    expect(out.droppedIds.size).toBe(0);
    expect(out.slate.selectedTop39).toHaveLength(1);
  });

  it("status lines", () => {
    expect(verifierStatusLine("clean", null, 0, 0)).toBe("ALL CHECKS PASS");
    expect(verifierStatusLine("partial", null, 2, 0)).toBe("2 dropped");
    expect(verifierStatusLine("unverified", null, 0, 0, "verifier timeout")).toBe(
      "UNVERIFIED (verifier timeout)"
    );
  });

  it("parseVerifierOutput rejects anything but the documented shape", () => {
    expect(parseVerifierOutput(null)).toBeNull();
    expect(parseVerifierOutput({ mode: "NORMAL" })).toBeNull();
    expect(parseVerifierOutput({ ...verdictFor([pyRow(1)]), picks: [{ eventId: 5 }] })).toBeNull();
    expect(parseVerifierOutput(verdictFor([pyRow(1)]))?.all_checks_pass).toBe(true);
  });
});

describe("loadPythonSlateFromDisk (display-only)", () => {
  const outDir = (): string => {
    const d = join(tmpRoot, "oracle_engine");
    mkdirSync(d, { recursive: true });
    return d;
  };

  it("reads the Python board and applies the verifier's DROPs", () => {
    const rows = [pyRow(1), pyRow(2)];
    const d = outDir();
    writeFileSync(join(d, `slate_${DATE}.json`), JSON.stringify(pySlate(rows)));
    writeFileSync(
      join(d, `verify_${DATE}.json`),
      JSON.stringify(verdictFor(rows, { "sr:match:2": "DROP" }))
    );
    const r = loadPythonSlateFromDisk({ tmpRoot, date: DATE });
    expect(r.ok).toBe(true);
    if (r.ok) {
      expect(r.verified).toBe(true);
      expect(r.slate.selectedTop39.map((x) => x.home)).toEqual(["Home1"]);
    }
  });

  it("no verdicts yet: shows the board as written, verified=false", () => {
    const d = outDir();
    writeFileSync(join(d, `slate_${DATE}.json`), JSON.stringify(pySlate([pyRow(1)])));
    const r = loadPythonSlateFromDisk({ tmpRoot, date: DATE });
    expect(r.ok && r.verified).toBe(false);
    expect(r.ok && r.slate.selectedTop39).toHaveLength(1);
  });

  it("no slate / invalid slate: ok=false with a reason", () => {
    expect(loadPythonSlateFromDisk({ tmpRoot, date: DATE }).ok).toBe(false);
    const d = outDir();
    writeFileSync(
      join(d, `slate_${DATE}.json`),
      JSON.stringify(pySlate([pyRow(1, { marketType: "not_a_market" })]))
    );
    const r = loadPythonSlateFromDisk({ tmpRoot, date: DATE });
    expect(r.ok).toBe(false);
  });
});

/** One fake python that answers per engine module (hfpts vs the deprecated one). */
function dispatchSpawn(
  hfpts: Behaviour,
  legacy: Behaviour
): { spawnFn: SpawnFn; modules: string[] } {
  const a = fakeSpawn(hfpts);
  const b = fakeSpawn(legacy);
  const modules: string[] = [];
  const spawnFn: SpawnFn = (cmd, args, options) => {
    modules.push(String(args[1]));
    return (args[1] === HFPTS_ENGINE_MODULE ? a : b).spawnFn(cmd, args, options);
  };
  return { spawnFn, modules };
}

const hfptsSlate = (rows: Array<Record<string, unknown>>): Record<string, unknown> => {
  const s = pySlate(rows);
  (s.engineMeta as Record<string, unknown>).engineId = "hfpts";
  return s;
};

describe("runEngineSlate — engine switch (2026-10-28)", () => {
  it("mode hfpts spawns tools.hfpts_selection_engine with no deprecation log; the record names hfpts", async () => {
    const rows = [pyRow(1), pyRow(2)];
    const { spawnFn, modules } = dispatchSpawn({ slate: hfptsSlate(rows) }, {});
    const logs: string[] = [];
    const records: EngineRunRecord[] = [];
    const r = await runEngineSlate(
      baseOpts({
        mode: "hfpts",
        spawnFn,
        log: (l) => logs.push(l),
        recordRun: (x) => records.push(x),
      })
    );
    expect(modules).toEqual([HFPTS_ENGINE_MODULE, "tools.oracle_verify"]);
    expect(r.slate.noBet).toBe(false);
    expect(r.slate.engineMeta?.engineId).toBe("hfpts");
    expect(r.hfptsFailure).toBeUndefined();
    expect(logs.some((l) => l.includes("DEPRECATED"))).toBe(false);
    expect(records).toEqual([{ date: DATE, ok: true, mode: "hfpts" }]);
  });

  it("mode python runs the OLD engine only and logs the deprecation line", async () => {
    const { spawnFn, modules } = dispatchSpawn({}, { slate: pySlate([pyRow(1)]) });
    const logs: string[] = [];
    await runEngineSlate(baseOpts({ mode: "python", spawnFn, log: (l) => logs.push(l) }));
    expect(modules[0]).toBe(LEGACY_ENGINE_MODULE);
    expect(logs).toContain(
      "[engine][DEPRECATED] python engine (tools.oracle_engine) is deprecated; use hfpts"
    );
  });

  it("an old engine in mode python that fails is NOT retried and has no fallback (NO-BET)", async () => {
    const { spawnFn, modules } = dispatchSpawn({}, { code: 4 });
    const r = await runEngineSlate(baseOpts({ mode: "python", spawnFn }));
    expect(modules).toEqual([LEGACY_ENGINE_MODULE]);
    expect(r.slate.noBet).toBe(true);
  });
});

describe("runEngineSlate — hfpts failure falls back once to the old engine (D7)", () => {
  const causes: Array<{ name: string; cause: string; hf: Behaviour }> = [
    { name: "non-zero exit", cause: "exit", hf: { code: 4 } },
    { name: "spawn throws", cause: "spawn", hf: { spawnThrows: true } },
    { name: "invalid JSON", cause: "schema", hf: { rawSlate: "{not json" } },
    {
      name: "schema violation",
      cause: "schema",
      hf: { slate: { ...hfptsSlate([pyRow(1)]), surpriseField: true } },
    },
    {
      name: "41-row board",
      cause: "contract",
      hf: { slate: hfptsSlate(Array.from({ length: 41 }, (_, i) => pyRow(i))) },
    },
  ];
  for (const c of causes) {
    it(`${c.name}: old engine decides, cause is visible in engineMeta.warnings, log and alert`, async () => {
      const { spawnFn, modules } = dispatchSpawn(c.hf, { slate: pySlate([pyRow(1), pyRow(2)]) });
      const logs: string[] = [];
      const opts = baseOpts({ mode: "hfpts", spawnFn, log: (l) => logs.push(l) });
      const r = await runEngineSlate(opts);
      expect(modules).toEqual([HFPTS_ENGINE_MODULE, LEGACY_ENGINE_MODULE, "tools.oracle_verify"]);
      expect(r.slate.noBet).toBe(false);
      expect(r.slate.selectedTop39).toHaveLength(2);
      expect(r.fallback).toBeUndefined();
      expect(r.hfptsFailure?.cause).toBe(c.cause);
      const warnings = (r.slate.engineMeta?.warnings ?? []) as string[];
      expect(warnings.some((w) => w.startsWith(`engine-fallback: hfpts ${c.cause}`))).toBe(true);
      expect(logs).toContain(
        `[engine-fallback] hfpts failed (${c.cause}); ran deprecated python engine`
      );
      expect(opts.alerts.map((a) => a.code)).toContain("engine_fallback");
      expect(r.slate.engineAlerts?.some((a) => a.includes("hfpts failed"))).toBe(true);
    });
  }

  it("both engines fail: the existing NO-BET card, hfpts tried exactly once", async () => {
    const { spawnFn, modules } = dispatchSpawn({ code: 4 }, { code: 4 });
    const opts = baseOpts({ mode: "hfpts", spawnFn });
    const r = await runEngineSlate(opts);
    expect(modules).toEqual([HFPTS_ENGINE_MODULE, LEGACY_ENGINE_MODULE]);
    expect(r.slate.noBet).toBe(true);
    expect(r.slate.noBetCause?.startsWith("ENGINE_FAILURE exit: ")).toBe(true);
    expect(r.slate.engineFailure?.detail).toContain("hfpts exit");
    expect(r.slate.engineFailure?.detail).toContain("fallback python exit");
    expect(opts.alerts.map((a) => a.code)).toContain("engine_failure");
  });

  it("no fallback when hfpts has already used the 60-minute budget", async () => {
    const { spawnFn, modules } = dispatchSpawn({ code: 4 }, { slate: pySlate([pyRow(1)]) });
    const ticks = [0, 59.5 * 60_000];
    const r = await runEngineSlate(
      baseOpts({ mode: "hfpts", spawnFn, nowMs: () => ticks.shift() ?? 59.5 * 60_000 })
    );
    expect(modules).toEqual([HFPTS_ENGINE_MODULE]);
    expect(r.slate.noBet).toBe(true);
  });
});

describe("runEngineSlate — the Sonnet verifier is OFF by default (D4)", () => {
  it("off: nothing spawned, rows keep their outcome (no UNVERIFIED), slips still come from the method file", async () => {
    const rows = [pyRow(1), pyRow(2)];
    const { spawnFn, calls } = fakeSpawn({ slate: pySlate(rows) });
    const opts = baseOpts({ spawnFn, env: {} });
    const r = await runEngineSlate(opts);
    expect(calls.map((c) => c.args[1])).toEqual(["tools.oracle_engine"]);
    expect(
      r.slate.selectedTop39.map((x) => (x as { verifierLabel?: string }).verifierLabel)
    ).toEqual([undefined, undefined]);
    expect(r.slate.verifier?.status).toContain("cross-check off");
    expect(opts.alerts.map((a) => a.code)).not.toContain("verifier_unverified");
    expect(Object.keys(r.slate.methodSlips ?? {}).length).toBeGreaterThan(0);
    expect(getActiveMethod()).not.toBeNull();
  });

  it("on (ORACLE_VERIFIER=1|true|yes) spawns it", async () => {
    for (const v of ["1", "true", "yes", "ON"]) {
      const { spawnFn, calls } = fakeSpawn({ slate: pySlate([pyRow(1)]) });
      await runEngineSlate(baseOpts({ spawnFn, env: { ORACLE_VERIFIER: v } }));
      expect(calls.map((c) => c.args[1])).toContain("tools.oracle_verify");
    }
  });

  it("an hfpts slate marks the active method allowUnder (D5)", async () => {
    const { spawnFn } = dispatchSpawn({ slate: hfptsSlate([pyRow(1)]) }, {});
    await runEngineSlate(baseOpts({ mode: "hfpts", spawnFn }));
    expect(getActiveMethod()?.allowUnder).toBe(true);
  });
});

describe("pythonSlateToResult", () => {
  it("fills TS-only keys with explicitly-empty values and keeps python keys", () => {
    const s = pySlate([pyRow(1)]);
    const r = pythonSlateToResult({
      ...s,
      vetoCensus: { total: 3, byCategory: { a: 3 }, samples: {} },
    } as never);
    expect(r.validationChecks).toEqual({});
    expect(r.vetoCensus.total).toBe(3);
    expect(r.candidates).toHaveLength(1);
    expect(r.selectedTop39[0]?.flags).toEqual([]);
    expect(r.engine).toBe("python");
    expect(r.boardCounts?.ceiling).toBe(39);
  });
});
