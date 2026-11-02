import { EventEmitter } from "node:events";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { CONTRACT_VERSION } from "@oracle/engine";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { SpawnFn } from "../src/engineSlate.js";
import { buildGoldenIndex, GOLDEN_DATE, goldenEngineOpts } from "../src/goldenReplay.js";
import * as pipeline from "../src/top39Pipeline.js";
import { runTop39Pipeline } from "../src/top39Pipeline.js";

/** [2026-10-04 P8 wave 2 / rewritten 2026-10-11 W5b] The facade wired into
 *  runTop39Pipeline. No real python: every spawn goes through an injected fake
 *  child. A 40-fixture slice of the golden sidecar keeps each pipeline run to seconds.
 *
 *  The TS engine is retired (D20a), so there is no "TS baseline board" to compare
 *  against any more. Replaced vs the pre-W5b file: "shadow ships the byte-for-byte
 *  same board as ts" and "python mode falls back to the TS board" (both assert a TS
 *  board that no longer exists) became NO-BET-card tests; the Python-decided tests
 *  take their rows from the real directive-mode fixture, retargeted onto golden-slice
 *  fixtures, instead of from a TS run. */

const SLICE = 40;
let root: string;
const saved: Record<string, string | undefined> = {};
const KEYS = [
  "ORACLE_ENGINE",
  "ORACLE_PYTHON_ENGINE",
  "ENABLE_SPORTYBET_BOOKING",
  "ORACLE_NOW_UTC",
  "ORACLE_VERIFIER",
];

beforeEach(() => {
  for (const k of KEYS) saved[k] = process.env[k];
  delete process.env.ORACLE_PYTHON_ENGINE;
  delete process.env.ORACLE_NOW_UTC;
  process.env.ENABLE_SPORTYBET_BOOKING = "false";
  // [2026-10-28 D4] The Sonnet verifier is off by default; these cases exercise it.
  process.env.ORACLE_VERIFIER = "on";
  root = mkdtempSync(join(tmpdir(), "engineWiring-"));
  mkdirSync(join(root, "out"), { recursive: true });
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

type FakeChild = EventEmitter & { pid: number; stdout: EventEmitter; stderr: EventEmitter };
const newChild = (): FakeChild => {
  const child = new EventEmitter() as FakeChild;
  child.pid = 4242;
  child.stdout = new EventEmitter();
  child.stderr = new EventEmitter();
  return child;
};

/** Fake child that closes with `code` and writes nothing. */
function fakeSpawn(code: number, captured: string[][]): SpawnFn {
  return (_cmd, args) => {
    captured.push([...args]);
    const child = newChild();
    setImmediate(() => child.emit("close", code, null));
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
  // "" = ORACLE_ENGINE unset (the hfpts default)
  if (mode === "") delete process.env.ORACLE_ENGINE;
  else process.env.ORACLE_ENGINE = mode;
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

const FIXTURE = JSON.parse(
  readFileSync(join(__dirname, "fixtures", "directive_slate_2026-10-09.json"), "utf8")
) as { selectedTop39: Array<Record<string, unknown>> };

/** `n` Python-shaped rows (real directive-mode rows, tally included) retargeted
 *  onto the first `n` events of the golden slice so the renderer joins resolve. */
function directiveRows(n: number): Array<Record<string, unknown>> {
  const events = goldenSlice().events;
  return FIXTURE.selectedTop39.slice(0, n).map((r, i) => {
    const ev = events[i] as { home: string; away: string; league?: string; eventId?: string };
    const eventId = ev.eventId ?? `sr:match:90000${i}`;
    return {
      ...r,
      home: ev.home,
      away: ev.away,
      league: ev.league ?? "L",
      kickoffUtc: "2026-10-02T17:00:00Z",
      eventId,
      pickId: `${eventId}|${String(r.marketType)}`,
    };
  });
}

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

/** Fake python AND verifier. The engine call writes the slate + method files; the
 *  verifier call writes an all-PASS verdict file and prints the pass marker. */
function pythonThatDecides(rows: Array<Record<string, unknown>>, calls: string[][]): SpawnFn {
  const nowIso = "2026-10-02T08:57:00.000Z";
  return (_cmd, args) => {
    calls.push([...args]);
    const child = newChild();
    setImmediate(() => {
      const out = argOf(args, "--out") as string;
      if (args[1] === "tools.oracle_verify") {
        writeFileSync(
          out,
          JSON.stringify({
            mode: "NORMAL",
            picks: rows.map((r) => ({
              eventId: r.eventId,
              market: r.marketType,
              verdict: "PASS",
              reasons: [],
            })),
            summary: { total: rows.length, PASS: rows.length, DROP: 0, SAFETY_ONLY: 0 },
            alerts: [],
            all_checks_pass: true,
            NOW: nowIso,
          })
        );
        child.stdout.emit("data", Buffer.from("ALL CHECKS PASS\n"));
        child.emit("close", 0, null);
        return;
      }
      mkdirSync(out, { recursive: true });
      writeFileSync(join(out, `slate_${GOLDEN_DATE}.json`), JSON.stringify(slateOf(rows)));
      writeFileSync(
        join(out, `method_${GOLDEN_DATE}.json`),
        JSON.stringify({ METHOD_VERSION: "test", NOW: nowIso, slips: {}, records: [] })
      );
      child.emit("close", 0, null);
    });
    return child as never;
  };
}

describe("runTop39Pipeline engine wiring", () => {
  it("retired the agreement-merge: applyPythonBoardAgreement / runPythonEngineBoard are gone", () => {
    expect((pipeline as Record<string, unknown>).applyPythonBoardAgreement).toBeUndefined();
    expect((pipeline as Record<string, unknown>).runPythonEngineBoard).toBeUndefined();
    expect((pipeline as Record<string, unknown>).parsePythonEngineMode).toBeUndefined();
    const src = readFileSync(join(__dirname, "..", "src", "top39Pipeline.ts"), "utf8");
    expect(src).not.toMatch(/applyPythonBoardAgreement\(/);
    expect(src).not.toMatch(/pythonAgree/);
  });

  it.each([
    "python",
    "ts",
    "shadow",
  ])("ORACLE_ENGINE=%s with a failing python ships a NO-BET board (no TS board is invented)", async (mode) => {
    const calls: string[][] = [];
    const r = await run(mode, fakeSpawn(4, calls));
    // python was spawned once; the verifier never started (nothing to verify)
    expect(calls).toHaveLength(1);
    expect(calls[0]?.[1]).toBe("tools.oracle_engine");
    expect(r.board.noBet).toBe(true);
    expect(r.board.selectedTop39).toEqual([]);
    expect(r.board.engineFallback).toBeUndefined();
    expect(r.result.caption).toContain("NO BET");
    // retired modes behave as python and never write a shadow diff
    expect(existsSync(join(r.dir, "oracle_engine", `shadow_diff_${GOLDEN_DATE}.json`))).toBe(false);
  }, 180_000);

  it("ORACLE_ENGINE unset spawns the HFPTS engine; its failure runs the old engine once, then ships the NO-BET card", async () => {
    const calls: string[][] = [];
    const r = await run("", fakeSpawn(4, calls));
    expect(calls.map((c) => c[1])).toEqual(["tools.hfpts_selection_engine", "tools.oracle_engine"]);
    expect(r.board.noBet).toBe(true);
    expect(r.result.engine).toMatchObject({ mode: "hfpts", used: "python" });
  }, 180_000);

  it("ORACLE_ENGINE=hfpts selects the same engine as unset", async () => {
    const calls: string[][] = [];
    await run("hfpts", fakeSpawn(4, calls));
    expect(calls[0]?.[1]).toBe("tools.hfpts_selection_engine");
  }, 180_000);

  it("a golden replay hands python the golden sidecar, clock, analyst replay and a hermetic out dir", async () => {
    const calls: string[][] = [];
    const { dir } = await run("python", fakeSpawn(4, calls));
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

  it("a live-shaped run (no sidecarPath) defaults the analyst to ON (Opus 5.5 review), off via ORACLE_ANALYST=off", async () => {
    // [§23 / plan §10 item 3] The live Opus 5.5 review is ON by default (was off):
    // only ORACLE_ANALYST=off disables it. A replay run still forces "replay" (above).
    const live = { index: goldenSlice() };
    const prior = process.env.ORACLE_ANALYST;
    delete process.env.ORACLE_ANALYST;
    try {
      const a: string[][] = [];
      await run("python", fakeSpawn(4, a), { ...live, sidecarPath: undefined, analyst: undefined });
      expect(argOf(a[0] ?? [], "--analyst")).toBe("on");
      process.env.ORACLE_ANALYST = "off";
      const b: string[][] = [];
      await run("python", fakeSpawn(4, b), { ...live, sidecarPath: undefined, analyst: undefined });
      expect(argOf(b[0] ?? [], "--analyst")).toBe("off");
    } finally {
      if (prior === undefined) delete process.env.ORACLE_ANALYST;
      else process.env.ORACLE_ANALYST = prior;
    }
  }, 180_000);

  it("python decided + verifier clean: python's rows ship, the verifier ran on the METHOD file, no TS re-sort", async () => {
    const rows = directiveRows(3);
    // [P8 review] one stake-0 Supported row: the dual-key receipt counts money rows only
    rows[rows.length - 1] = { ...rows[rows.length - 1], track: "supported", stakePct: 0 };
    const calls: string[][] = [];
    const py = await run("python", pythonThatDecides(rows, calls));
    expect(calls.map((c) => c[1])).toEqual(["tools.oracle_engine", "tools.oracle_verify"]);
    const v = calls[1] ?? [];
    expect(argOf(v, "--slate")).toBe(join(py.dir, "oracle_engine", `method_${GOLDEN_DATE}.json`));
    expect(argOf(v, "--profile")).toBe("normative");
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
    expect(py.result.caption).toContain(`· ${rows.length - 1} picks (max 40)`);
  }, 180_000);

  it("[G] the harness V-1 checks a python board's C'/X' against its block votes (tamper FAILs)", async () => {
    const tamper = (rows: Array<Record<string, unknown>>, c: number | null) =>
      rows.map((r, i) => (i === 0 && c != null ? { ...r, cPrime: c, corroborationCount: c } : r));
    const runPy = (rows: Array<Record<string, unknown>>) =>
      run("python", pythonThatDecides(rows, []));
    type H = {
      v1: { sampled: number; matched: number; mismatches: string[] };
      checks: Array<{ code: string; ok: boolean }>;
    };
    const base = directiveRows(3);
    const cleanRun = await runPy(tamper(base, null));
    const n = (cleanRun.board.selectedTop39 as unknown[]).length;
    expect(n).toBeGreaterThan(1);
    const clean = cleanRun.board.validationHarness as H;
    // every python row is checked (no 5-row sample), and every one matches
    expect(clean.v1).toMatchObject({ sampled: n, matched: n, mismatches: [] });
    expect(clean.checks.some((c) => c.code === "V1-MISMATCH")).toBe(false);
    const tampered = (await runPy(tamper(base, 2))).board.validationHarness as H;
    expect(tampered.v1.mismatches).toHaveLength(1);
    expect(tampered.v1.mismatches[0]).toMatch(/engine=C'2.*rederived=C'5\/X'0/);
    expect(tampered.checks.some((c) => c.code === "V1-MISMATCH" && !c.ok)).toBe(true);
  }, 300_000);
});
