import { EventEmitter } from "node:events";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { CONTRACT_VERSION } from "@oracle/engine";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { SpawnFn } from "../src/engineSlate.js";
import { buildGoldenIndex, GOLDEN_DATE, goldenEngineOpts } from "../src/goldenReplay.js";
import * as pipeline from "../src/top39Pipeline.js";
import { runTop39Pipeline } from "../src/top39Pipeline.js";

/** [2026-10-04 P8 wave 2] The facade wired into runTop39Pipeline. No real
 *  python: every spawn goes through an injected fake child. A 40-fixture slice of
 *  the golden sidecar keeps each pipeline run to seconds. */

const SLICE = 40;
let root: string;
let outDir: string;
const saved: Record<string, string | undefined> = {};
const KEYS = [
  "ORACLE_ENGINE",
  "ORACLE_PYTHON_ENGINE",
  "ENABLE_SPORTYBET_BOOKING",
  "ORACLE_NOW_UTC",
];

beforeEach(() => {
  for (const k of KEYS) saved[k] = process.env[k];
  delete process.env.ORACLE_PYTHON_ENGINE;
  delete process.env.ORACLE_NOW_UTC;
  process.env.ENABLE_SPORTYBET_BOOKING = "false";
  root = mkdtempSync(join(tmpdir(), "engineWiring-"));
  outDir = join(root, "out");
  mkdirSync(outDir, { recursive: true });
});
afterEach(() => {
  for (const k of KEYS) {
    if (saved[k] === undefined) delete process.env[k];
    else process.env[k] = saved[k];
  }
  rmSync(root, { recursive: true, force: true });
});

function goldenSlice() {
  const full = buildGoldenIndex();
  return { ...full, events: full.events.slice(0, SLICE) };
}

/** Fake child that closes with `code` (and optionally writes a slate first). */
function fakeSpawn(
  code: number,
  captured: string[][],
  beforeClose?: (args: readonly string[]) => void
): SpawnFn {
  return (_cmd, args) => {
    captured.push([...args]);
    const child = new EventEmitter() as EventEmitter & {
      pid: number;
      stdout: EventEmitter;
      stderr: EventEmitter;
    };
    child.pid = 4242;
    child.stdout = new EventEmitter();
    child.stderr = new EventEmitter();
    setImmediate(() => {
      beforeClose?.(args);
      child.emit("close", code, null);
    });
    return child as never;
  };
}

const argOf = (args: readonly string[], flag: string): string | undefined =>
  args[args.indexOf(flag) + 1];

async function run(
  mode: string,
  spawnFn: SpawnFn,
  extra: Partial<Parameters<typeof runTop39Pipeline>[0]> = {}
) {
  process.env.ORACLE_ENGINE = mode;
  const dir = join(root, `run-${mode}-${Math.random().toString(36).slice(2, 8)}`);
  mkdirSync(dir, { recursive: true });
  const result = await runTop39Pipeline({
    date: GOLDEN_DATE,
    root,
    index: goldenSlice(),
    outDir: dir,
    skipRender: true,
    engineSpawnFn: spawnFn,
    ...goldenEngineOpts(),
    ...extra,
  });
  if (!result) throw new Error("no board");
  const board = JSON.parse(readFileSync(result.jsonPath, "utf8")) as Record<string, unknown>;
  return { result, board, dir };
}

/** The decision-bearing parts of a board (generatedAt etc. legitimately differ). */
const boardCore = (b: Record<string, unknown>): string =>
  JSON.stringify({
    top39: b.top39,
    selectedTop39: b.selectedTop39,
    reserves: b.reserves,
    strengthIndex: b.strengthIndex,
    boardCounts: b.boardCounts,
    noBet: b.noBet,
    verdictTable: b.verdictTable,
    slipPolicy: b.slipPolicy,
    fixturesAnalyzed: b.fixturesAnalyzed,
    viableCount: b.viableCount,
  });

describe("runTop39Pipeline engine wiring", () => {
  it("retired the agreement-merge: applyPythonBoardAgreement / runPythonEngineBoard are gone", () => {
    expect((pipeline as Record<string, unknown>).applyPythonBoardAgreement).toBeUndefined();
    expect((pipeline as Record<string, unknown>).runPythonEngineBoard).toBeUndefined();
    expect((pipeline as Record<string, unknown>).parsePythonEngineMode).toBeUndefined();
    const src = readFileSync(join(__dirname, "..", "src", "top39Pipeline.ts"), "utf8");
    expect(src).not.toMatch(/applyPythonBoardAgreement\(/);
    expect(src).not.toMatch(/pythonAgree/);
  });

  it("shadow with a failing python ships the byte-for-byte same board as ts", async () => {
    const tsCalls: string[][] = [];
    const ts = await run("ts", fakeSpawn(4, tsCalls));
    const shCalls: string[][] = [];
    const sh = await run("shadow", fakeSpawn(4, shCalls));
    expect(tsCalls).toHaveLength(0); // ts never spawns python
    expect(shCalls).toHaveLength(1); // shadow does
    expect((ts.board.selectedTop39 as unknown[]).length).toBeGreaterThan(0);
    expect(boardCore(sh.board)).toBe(boardCore(ts.board));
    expect(sh.result.caption).toBe(ts.result.caption); // no single-engine warning in shadow
    // shadow never stamps a fallback or a python engine on the TS board
    expect(sh.board.engineFallback).toBeUndefined();
    expect(sh.board.engine).toBeUndefined();
    expect(sh.result.engine).toMatchObject({ mode: "shadow", used: "ts" });
    // and the diff was written, recording the python failure
    const diff = JSON.parse(
      readFileSync(join(sh.dir, "oracle_engine", `shadow_diff_${GOLDEN_DATE}.json`), "utf8")
    ) as { python: { ok: boolean; cause?: string } };
    expect(diff.python).toMatchObject({ ok: false, cause: "exit" });
  }, 180_000);

  it("python mode falls back to the TS board stamped engineFallback + cause", async () => {
    const calls: string[][] = [];
    const ts = await run("ts", fakeSpawn(4, []));
    const py = await run("python", fakeSpawn(4, calls));
    expect(calls).toHaveLength(1);
    expect(py.board.engineFallback).toBe("ts");
    expect(String(py.board.engineFallbackCause)).toMatch(/^exit: exit 4/);
    expect(py.result.engine).toMatchObject({ mode: "python", used: "ts" });
    expect(boardCore(py.board)).toBe(boardCore(ts.board));
  }, 180_000);

  it("a golden replay hands python the golden sidecar, clock, analyst replay and a hermetic out dir", async () => {
    const calls: string[][] = [];
    const { dir } = await run("shadow", fakeSpawn(4, calls));
    const args = calls[0] ?? [];
    expect(args.slice(0, 3)).toEqual(["-m", "tools.oracle_engine", "run"]);
    const g = goldenEngineOpts();
    expect(argOf(args, "--sidecar")).toBe(g.sidecarPath);
    expect(argOf(args, "--now")).toBe(g.nowUtc.toISOString());
    expect(argOf(args, "--analyst")).toBe("replay");
    expect(argOf(args, "--date")).toBe(GOLDEN_DATE);
    expect(argOf(args, "--out")).toBe(join(dir, "oracle_engine"));
    expect(argOf(args, "--inputs")).toBe(join(dir, "oracle_engine", `inputs_${GOLDEN_DATE}.json`));
  }, 180_000);

  it("a live-shaped run (no sidecarPath) defaults the analyst to off, or on via ORACLE_ANALYST", async () => {
    const live = { index: goldenSlice() };
    const a: string[][] = [];
    await run("shadow", fakeSpawn(4, a), { ...live, sidecarPath: undefined, analyst: undefined });
    expect(argOf(a[0] ?? [], "--analyst")).toBe("off");
    process.env.ORACLE_ANALYST = "on";
    try {
      const b: string[][] = [];
      await run("shadow", fakeSpawn(4, b), { ...live, sidecarPath: undefined, analyst: undefined });
      expect(argOf(b[0] ?? [], "--analyst")).toBe("on");
    } finally {
      delete process.env.ORACLE_ANALYST;
    }
  }, 180_000);

  it("python decided: the TS grade / strength re-sort is skipped and python's rows ship", async () => {
    const ts = await run("ts", fakeSpawn(4, []));
    const rows = (ts.board.selectedTop39 as Array<Record<string, unknown>>).slice(0, 3).map((r) => {
      const { conf: _c, gradeStakePct: _g, ...rest } = r;
      return rest;
    });
    expect(rows.length).toBeGreaterThan(1);
    // [P8 review] one stake-0 Supported row: the dual-key receipt counts money rows only
    rows[rows.length - 1] = { ...rows[rows.length - 1], track: "supported", stakePct: 0 };
    const slate = {
      schemaVersion: CONTRACT_VERSION,
      engine: "python",
      date: GOLDEN_DATE,
      nowUtc: "2026-10-02T08:57:00Z",
      engineMeta: {
        engine: "python",
        schemaVersion: CONTRACT_VERSION,
        analystStatus: "replay",
        inputsHash: "x",
      },
      boardCounts: { ceiling: 39, selectedRows: rows.length },
      fixturesAnalyzed: 40,
      viableCount: rows.length,
      fixtureCount: rows.length,
      top39: rows,
      selectedTop39: rows,
      reserves: [],
      noBet: false,
    };
    const py = await run(
      "python",
      fakeSpawn(0, [], (args) => {
        const out = argOf(args, "--out") as string;
        mkdirSync(out, { recursive: true });
        writeFileSync(join(out, `slate_${GOLDEN_DATE}.json`), JSON.stringify(slate));
      })
    );
    expect(py.result.engine).toMatchObject({ mode: "python", used: "python" });
    expect(py.board.engine).toBe("python");
    expect((py.board.engineMeta as { analystStatus: string }).analystStatus).toBe("replay");
    expect(py.board.engineFallback).toBeUndefined();
    const shipped = py.board.selectedTop39 as Array<Record<string, unknown>>;
    expect(shipped.length).toBeGreaterThan(0);
    // no TS grade was stamped, and no TS strength re-sort ran
    for (const r of shipped) expect(r).not.toHaveProperty("conf");
    expect(py.board.strengthIndex).toEqual([]);
    expect(py.board.pythonBoard).toMatchObject({
      mode: "python",
      rows: rows.length - 1,
      agreed: rows.length - 1,
    });
    // the caption counts money picks only (the Supported row has its own code)
    expect(py.result.caption).toContain(`· ${rows.length - 1} picks (max 39)`);
  }, 180_000);

  it("[G] the harness V-1 checks a python board's C'/X' against its block votes (tamper FAILs)", async () => {
    const ts = await run("ts", fakeSpawn(4, []));
    // Python-shaped rows: no family confluence counters, a C'/X' tally instead.
    const pyRows = (tamperC: number | null) =>
      (ts.board.selectedTop39 as Array<Record<string, unknown>>).slice(0, 3).map((r, i) => {
        const {
          conf: _c,
          gradeStakePct: _g,
          goalConfluence: _gc,
          fhConfluence: _fc,
          cornerConfluence: _cc,
          suppressionConfluence: _sc,
          ...rest
        } = r;
        const blocks = [
          "ou",
          "h2h",
          "standings",
          "form",
          "xg",
          "venue",
          "recent",
          "news",
          "doctrine",
        ].map((block, j) => ({ block, vote: j < 2 ? 1 : 0, observed: null }));
        const c = i === 0 && tamperC != null ? tamperC : 2;
        return { ...rest, cPrime: c, xPrime: 0, corroborationCount: c, tally: { c, x: 0, blocks } };
      });
    const slateOf = (rows: unknown[]) => ({
      schemaVersion: CONTRACT_VERSION,
      engine: "python",
      date: GOLDEN_DATE,
      nowUtc: "2026-10-02T08:57:00Z",
      engineMeta: {
        engine: "python",
        schemaVersion: CONTRACT_VERSION,
        analystStatus: "replay",
        inputsHash: "x",
      },
      boardCounts: { ceiling: 39, selectedRows: rows.length },
      fixturesAnalyzed: 40,
      viableCount: rows.length,
      fixtureCount: rows.length,
      top39: rows,
      selectedTop39: rows,
      reserves: [],
      noBet: false,
    });
    const runPy = (rows: unknown[]) =>
      run(
        "python",
        fakeSpawn(0, [], (args) => {
          const out = argOf(args, "--out") as string;
          mkdirSync(out, { recursive: true });
          writeFileSync(join(out, `slate_${GOLDEN_DATE}.json`), JSON.stringify(slateOf(rows)));
        })
      );
    type H = {
      v1: { sampled: number; matched: number; mismatches: string[] };
      checks: Array<{ code: string; ok: boolean }>;
    };
    const cleanRun = await runPy(pyRows(null));
    const n = (cleanRun.board.selectedTop39 as unknown[]).length;
    expect(n).toBeGreaterThan(1);
    const clean = cleanRun.board.validationHarness as H;
    // every python row is checked (no 5-row sample), and every one matches
    expect(clean.v1).toMatchObject({ sampled: n, matched: n, mismatches: [] });
    expect(clean.checks.some((c) => c.code === "V1-MISMATCH")).toBe(false);
    const tampered = (await runPy(pyRows(5))).board.validationHarness as H;
    expect(tampered.v1.mismatches).toHaveLength(1);
    expect(tampered.v1.mismatches[0]).toContain("engine=C'5/X'0 rederived=C'2/X'0");
    expect(tampered.checks.some((c) => c.code === "V1-MISMATCH" && !c.ok)).toBe(true);
  }, 300_000);
});
