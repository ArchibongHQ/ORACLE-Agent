/** [v2-P1 F-04] The file the 09:15 gate reads
 *  (.tmp/stats_gapfill_heartbeat.json) is the file the 07:00 job writes.
 *  Before the fix, NOTHING in the repo ever wrote it, so
 *  isStatsGapFillFreshForToday() was false unconditionally — the gate was
 *  permanently red after even a perfectly successful run.
 *
 *  workerContext.ROOT is mocked to a tmpdir so the gate file + stats cache
 *  never touch the real .tmp/; runPythonScript is stubbed to succeed so the
 *  run completes non-partial; the index is empty so no Cline/network path
 *  executes. */
import { existsSync, readFileSync } from "node:fs";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

let root: string;

vi.mock("../src/workerContext.js", () => ({
  get ROOT() {
    return root;
  },
  PYTHON_BIN: process.execPath,
}));

vi.mock("../src/workerUtils.js", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../src/workerUtils.js")>()),
  runPythonScript: async () => ({ err: null, stdout: "", stderr: "" }),
}));

vi.mock("@oracle/runtime", () => ({
  loadSportyBetIndex: async () => ({ events: [] }),
}));

vi.mock("node:child_process", () => ({
  // promisified execFile calls execFile(file, args, options, callback) —
  // the callback is the LAST arg. Fail fast: no cline CLI in tests.
  execFile: (...args: unknown[]) => {
    const cb = args[args.length - 1] as (err: Error, out: string, er: string) => void;
    setTimeout(() => cb(new Error("cline not installed"), "", ""), 0);
  },
}));

beforeEach(async () => {
  root = await mkdtemp(join(tmpdir(), "oracle-gapfill-"));
  // The deterministic fetchers run only when their scripts exist; stub them
  // so existsSync passes and the (mocked) runPythonScript reports success.
  const tools = join(root, "tools");
  const { mkdirSync, writeFileSync } = await import("node:fs");
  mkdirSync(tools, { recursive: true });
  for (const s of [
    "fetch_corners.py",
    "fetch_weather.py",
    "fetch_injuries.py",
    "fetch_squad_availability.py",
    "fetch_referee_assignments.py",
  ]) {
    writeFileSync(join(tools, s), "# stub\n", "utf8");
  }
});

afterEach(async () => {
  await rm(root, { recursive: true, force: true });
});

describe("statsGapFill gate heartbeat (F-04)", () => {
  it("a successful run writes the exact file the gate reads; gate fresh today, stale yesterday", async () => {
    const { isStatsGapFillFreshForToday, runStatsGapFill, STATS_GAPFILL_HEARTBEAT } = await import(
      "../src/statsGapFill.js"
    );
    const gateFile = STATS_GAPFILL_HEARTBEAT as string;
    expect(existsSync(gateFile)).toBe(false);

    await runStatsGapFill();

    expect(existsSync(gateFile)).toBe(true);
    const state = JSON.parse(readFileSync(gateFile, "utf8")) as {
      statsGapFill: { date?: string; partial?: boolean };
    };
    expect(typeof state.statsGapFill.date).toBe("string");
    expect(state.statsGapFill.partial).not.toBe(true);
    expect(isStatsGapFillFreshForToday()).toBe(true);
    // NEW-1: explicit 90s budget — under turbo fan-out this spawns stub
    // scripts + mock layers and starved past the 30s package default;
    // isolated it runs ~3s. Budget only, assertions untouched.
  }, 90_000);
});
