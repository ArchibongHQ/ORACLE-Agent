import { EventEmitter } from "node:events";
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { CONTRACT_VERSION, type OracleBetMarketSlate } from "@oracle/engine";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  ENGINE_CAUSE_DETAIL_MAX,
  type EngineChild,
  type EngineRunRecord,
  pythonSlateToResult,
  type RunEngineSlateOpts,
  runEngineSlate,
  type SpawnFn,
  spawnPythonEngine,
  validateEngineSlate,
} from "../src/engineSlate.js";

/** [2026-10-04 P8] The engine facade. No real python runs here: every spawn
 *  goes through a fake child that writes (or does not write) the slate. */

let tmpRoot: string;
beforeEach(() => {
  tmpRoot = mkdtempSync(join(tmpdir(), "engineSlate-"));
});
afterEach(() => {
  rmSync(tmpRoot, { recursive: true, force: true });
});

const DATE = "2026-10-02";

function pyRow(i: number, over: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    home: `Home${i}`,
    away: `Away${i}`,
    league: "1st Division",
    kickoffUtc: "2026-10-02T17:00:00Z",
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

function tsSlate(): OracleBetMarketSlate {
  return {
    date: DATE,
    analysisVersion: "ts-test",
    fixturesAnalyzed: 10,
    viableCount: 1,
    candidates: [],
    selectedTop39: [pyRow(1) as unknown as OracleBetMarketSlate["selectedTop39"][number]],
    fixtureCount: 1,
    verdictTable: [],
    verdictSummary: { bestSupported: "", userSelected: "", biggestRisk: "", confidence: "Low" },
    sanityGates: {
      capRate: 0,
      capRateTripped: false,
      directionSkew: 0,
      directionSkewTripped: false,
      sideSkew: 0,
      sideSkewTripped: false,
      sideAwayCount: 0,
      sideHomeCount: 0,
      note: "",
    },
    noBet: false,
    validationChecks: {},
    gapManifest: [],
    vetoCensus: { total: 0, byCategory: {}, samples: {} },
    tailGuardedRows: 0,
    fixtureReports: [],
  };
}

type FakeChild = EngineChild & EventEmitter & { stdout: EventEmitter; stderr: EventEmitter };

/** A fake python. `slate` = what it writes to --out; `code` = exit code;
 *  `hang` = never exits; `spawnThrows` / `errorEvent` simulate a missing binary. */
function fakeSpawn(behaviour: {
  slate?: unknown;
  rawSlate?: string;
  code?: number;
  hang?: boolean;
  spawnThrows?: boolean;
  errorEvent?: boolean;
  stderr?: string;
}): { spawnFn: SpawnFn; calls: Array<{ cmd: string; args: readonly string[]; cwd: string }> } {
  const calls: Array<{ cmd: string; args: readonly string[]; cwd: string }> = [];
  const spawnFn: SpawnFn = (cmd, args, options) => {
    calls.push({ cmd, args, cwd: options.cwd });
    if (behaviour.spawnThrows) throw new Error("ENOENT python");
    const child = Object.assign(new EventEmitter(), {
      pid: 4242,
      stdout: new EventEmitter(),
      stderr: new EventEmitter(),
    }) as FakeChild;
    setImmediate(() => {
      if (behaviour.errorEvent) {
        child.emit("error", new Error("spawn python ENOENT"));
        return;
      }
      if (behaviour.hang) return;
      const out = args[args.indexOf("--out") + 1];
      if (behaviour.rawSlate != null)
        writeFileSync(join(out, `slate_${DATE}.json`), behaviour.rawSlate);
      else if (behaviour.slate !== undefined)
        writeFileSync(join(out, `slate_${DATE}.json`), JSON.stringify(behaviour.slate));
      child.stdout.emit("data", Buffer.from("python says hi\n"));
      if (behaviour.stderr) child.stderr.emit("data", Buffer.from(behaviour.stderr));
      child.emit("close", behaviour.code ?? 0, null);
    });
    return child;
  };
  return { spawnFn, calls };
}

function baseOpts(over: Partial<RunEngineSlateOpts>): RunEngineSlateOpts {
  const inputsPath = join(tmpRoot, "inputs.json");
  writeFileSync(inputsPath, '{"date":"2026-10-02"}');
  return {
    mode: "python",
    tsRun: async () => tsSlate(),
    date: DATE,
    inputsPath,
    sidecarPath: "sidecar.json.gz",
    nowUtc: new Date("2026-10-02T08:57:00Z"),
    analyst: "off",
    tmpRoot,
    log: () => {},
    ...over,
  };
}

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
    expect(calls[0].cmd).toBe("py3");
    expect(calls[0].cwd).toBe("/repo");
    expect(calls[0].args).toEqual([
      "-m",
      "tools.oracle_engine",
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

describe("validateEngineSlate", () => {
  it("accepts a valid python slate", () => {
    expect(validateEngineSlate(pySlate([pyRow(1), pyRow(2)]))).toEqual({ ok: true });
  });

  it("flags an Under leg as a CONTRACT violation", () => {
    const v = validateEngineSlate(pySlate([pyRow(1, { marketType: "under25" })]));
    expect(v.ok).toBe(false);
    if (!v.ok) {
      expect(v.cause).toBe("contract");
      expect(v.violations.join(" ")).toContain("Under leg");
    }
  });

  it("flags a missing marketType, a 41-row board, a duplicate fixture", () => {
    const missing = pyRow(1);
    delete missing.marketType;
    const a = validateEngineSlate(pySlate([missing]));
    expect(a.ok === false && a.cause).toBe("contract");
    const b = validateEngineSlate(pySlate(Array.from({ length: 41 }, (_, i) => pyRow(i))));
    expect(b.ok === false && b.cause).toBe("contract");
    expect(b.ok === false && b.violations.join(" ")).toContain("exceeds the 39 ceiling");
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

describe("runEngineSlate — mode ts", () => {
  it("runs TS only and passes the slate through untouched", async () => {
    const ts = tsSlate();
    const { spawnFn, calls } = fakeSpawn({ slate: pySlate([]) });
    const r = await runEngineSlate(baseOpts({ mode: "ts", tsRun: () => ts, spawnFn }));
    expect(r.slate).toBe(ts);
    expect(r.engineUsed).toBe("ts");
    expect(calls).toHaveLength(0);
    expect("engineMeta" in r.slate).toBe(false);
  });
});

describe("runEngineSlate — mode python", () => {
  it("returns the python slate stamped engineMeta.engine python", async () => {
    const { spawnFn } = fakeSpawn({ slate: pySlate([pyRow(1), pyRow(2, { bookOdds: "2.10" })]) });
    const tsRun = vi.fn(async () => tsSlate());
    const records: EngineRunRecord[] = [];
    const r = await runEngineSlate(baseOpts({ tsRun, spawnFn, recordRun: (x) => records.push(x) }));
    expect(r.engineUsed).toBe("python");
    expect(r.fallback).toBeUndefined();
    expect(r.slate.engineMeta?.engine).toBe("python");
    expect(r.slate.selectedTop39).toHaveLength(2);
    expect(r.slate.selectedTop39[1].bookOdds).toBe(2.1);
    expect(tsRun).not.toHaveBeenCalled();
    expect(records).toEqual([{ date: DATE, ok: true, mode: "python" }]);
  });

  const fallbackCases: Array<{
    name: string;
    cause: string;
    behaviour: Parameters<typeof fakeSpawn>[0];
  }> = [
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
      name: "Under leg",
      cause: "contract",
      behaviour: { slate: pySlate([pyRow(1, { marketType: "under25" })]) },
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

  for (const c of fallbackCases) {
    it(`falls back to TS on ${c.name} (cause ${c.cause})`, async () => {
      const { spawnFn } = fakeSpawn(c.behaviour);
      const records: EngineRunRecord[] = [];
      const r = await runEngineSlate(baseOpts({ spawnFn, recordRun: (x) => records.push(x) }));
      expect(r.engineUsed).toBe("ts");
      expect(r.fallback?.cause).toBe(c.cause);
      expect(r.slate.engineFallback).toBe("ts");
      expect(r.slate.engineFallbackCause?.startsWith(`${c.cause}: `)).toBe(true);
      expect(r.slate.engineFallbackCause!.length).toBeLessThanOrEqual(
        c.cause.length + 2 + ENGINE_CAUSE_DETAIL_MAX + 1
      );
      expect(r.slate.analysisVersion).toBe("ts-test");
      expect(records).toHaveLength(1);
      expect(records[0].ok).toBe(false);
      expect(records[0].cause).toBe(c.cause);
    });
  }

  it("falls back on timeout and kills the whole process tree", async () => {
    const { spawnFn } = fakeSpawn({ hang: true });
    const killTree = vi.fn();
    const r = await runEngineSlate(baseOpts({ spawnFn, killTree, timeoutMs: 30 }));
    expect(r.fallback?.cause).toBe("timeout");
    expect(killTree).toHaveBeenCalledWith(4242);
    expect(r.slate.engineFallbackCause).toContain("timeout:");
  });

  it("falls back when the inputs file was never written", async () => {
    const { spawnFn, calls } = fakeSpawn({ slate: pySlate([]) });
    const r = await runEngineSlate(baseOpts({ spawnFn, inputsPath: null }));
    expect(r.fallback?.cause).toBe("spawn");
    expect(calls).toHaveLength(0);
  });

  it("a throwing recorder never breaks the board", async () => {
    const { spawnFn } = fakeSpawn({ code: 2 });
    const r = await runEngineSlate(
      baseOpts({
        spawnFn,
        recordRun: () => {
          throw new Error("disk full");
        },
      })
    );
    expect(r.engineUsed).toBe("ts");
  });
});

describe("runEngineSlate — mode shadow", () => {
  it("TS decides; python runs; the diff is written; the TS slate is untouched", async () => {
    const ts = tsSlate();
    const before = JSON.stringify(ts);
    const { spawnFn, calls } = fakeSpawn({
      slate: pySlate([pyRow(1), pyRow(7, { marketType: "btts_yes" })]),
    });
    const records: EngineRunRecord[] = [];
    const r = await runEngineSlate(
      baseOpts({ mode: "shadow", tsRun: () => ts, spawnFn, recordRun: (x) => records.push(x) })
    );
    expect(r.slate).toBe(ts);
    expect(JSON.stringify(r.slate)).toBe(before);
    expect(r.engineUsed).toBe("ts");
    expect(calls).toHaveLength(1);
    expect(r.shadow?.python).toEqual({ ok: true });
    expect(r.shadow?.summary).toMatchObject({ tsRows: 1, pyRows: 2, both: 1, pyOnly: 1 });
    const path = r.shadow?.path as string;
    expect(path).toBe(join(tmpRoot, "oracle_engine", `shadow_diff_${DATE}.json`));
    const diff = JSON.parse(readFileSync(path, "utf8"));
    expect(diff.generatedFrom.inputsHash).toMatch(/^[0-9a-f]{64}$/);
    expect(records).toEqual([{ date: DATE, ok: true, mode: "shadow" }]);
  });

  it("still writes a diff (python side empty) when python fails", async () => {
    const { spawnFn } = fakeSpawn({ slate: pySlate([pyRow(1, { marketType: "under25" })]) });
    const ts = tsSlate();
    const r = await runEngineSlate(baseOpts({ mode: "shadow", tsRun: () => ts, spawnFn }));
    expect(r.slate).toBe(ts);
    expect(r.shadow?.python).toMatchObject({ ok: false, cause: "contract" });
    expect(existsSync(r.shadow?.path as string)).toBe(true);
    // An invalid slate is still diffed: the Under leg is the evidence.
    expect(r.shadow?.summary?.pyUnderLegs).toBe(1);
  });

  it("never diffs another run's slate left at the same date's path", async () => {
    const stale = { ...pySlate([pyRow(1), pyRow(2)]), nowUtc: "2026-10-02T06:00:00Z" };
    const { spawnFn } = fakeSpawn({ slate: stale });
    const ts = tsSlate();
    const r = await runEngineSlate(baseOpts({ mode: "shadow", tsRun: () => ts, spawnFn }));
    expect(r.slate).toBe(ts);
    expect(r.shadow?.python).toMatchObject({ ok: false, cause: "contract" });
    expect(r.shadow?.summary?.pyRows).toBe(0);
  });

  it("never throws and never alters TS when python AND the diff writer both fail", async () => {
    const ts = tsSlate();
    const before = JSON.stringify(ts);
    const { spawnFn } = fakeSpawn({ spawnThrows: true });
    const r = await runEngineSlate(
      baseOpts({
        mode: "shadow",
        tsRun: () => ts,
        spawnFn,
        writeFile: () => {
          throw new Error("EACCES");
        },
        recordRun: () => {
          throw new Error("also broken");
        },
        log: () => {
          throw new Error("log sink broken");
        },
      })
    );
    expect(r.slate).toBe(ts);
    expect(JSON.stringify(r.slate)).toBe(before);
    expect(r.shadow?.path).toBeNull();
    expect(r.shadow?.python).toMatchObject({ ok: false, cause: "spawn" });
  });

  it("does not wait past the timeout for a hung python", async () => {
    const { spawnFn } = fakeSpawn({ hang: true });
    const killTree = vi.fn();
    const ts = tsSlate();
    const r = await runEngineSlate(
      baseOpts({ mode: "shadow", tsRun: () => ts, spawnFn, killTree, timeoutMs: 30 })
    );
    expect(r.slate).toBe(ts);
    expect(killTree).toHaveBeenCalledWith(4242);
    expect(r.shadow?.python).toMatchObject({ ok: false, cause: "timeout" });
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
    expect(r.selectedTop39[0].flags).toEqual([]);
    expect(r.engine).toBe("python");
    expect(r.boardCounts?.ceiling).toBe(39);
  });
});
