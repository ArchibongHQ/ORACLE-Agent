/** [PR 4b] stats-v1 story gate job: flag, the Python call, the Telegram summary and fail-open paths.
 *  No Python is run: `runPython` is a recording fake. */
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import cron from "node-cron";
import { describe, expect, it } from "vitest";
import type { PythonResult } from "../src/learningLoop.js";
import {
  runStatsStoryGate,
  STATS_GATE_CRON,
  STATS_GATE_FLAG,
  type StatsGateDeps,
  watDate,
} from "../src/statsStoryGate.js";

const ROOT = "/repo";
const SUMMARY = "ORACLE stats stories 2026-11-22: 12 live, 0 suspended\nGOALS LIVE n=40 | ...";

function fakes(over: Partial<StatsGateDeps> & { result?: Partial<PythonResult> } = {}) {
  const calls: Array<{ script: string; args: string[] }> = [];
  const sent: string[] = [];
  const deps: StatsGateDeps = {
    root: ROOT,
    python: "python",
    env: {},
    log: () => undefined,
    now: () => new Date("2026-11-22T09:50:00.000Z"),
    runPython: async (_py, script, args): Promise<PythonResult> => {
      calls.push({ script, args });
      return { err: null, stdout: `${SUMMARY}\n`, stderr: "", ...over.result };
    },
    send: async (text) => {
      sent.push(text);
    },
    ...over,
  };
  return { deps, calls, sent };
}

describe("runStatsStoryGate", () => {
  it("runs the gate for the WAT date and sends its summary", async () => {
    const { deps, calls, sent } = fakes();
    expect(await runStatsStoryGate(deps)).toBe("sent");
    expect(calls).toHaveLength(1);
    expect(calls[0]?.script).toBe("-m");
    const args = calls[0]?.args ?? [];
    expect(args[0]).toBe("tools.stats_story_gate");
    expect(args.slice(-2)).toEqual(["--as-of", "2026-11-22"]);
    expect(args[2]?.split(String.fromCharCode(92)).join("/")).toBe("/repo/.tmp");
    expect(sent).toEqual([SUMMARY]);
  });

  it("is off only when ORACLE_STATS_GATE is switched off", async () => {
    const { deps, calls } = fakes({ env: { [STATS_GATE_FLAG]: "off" } });
    expect(await runStatsStoryGate(deps)).toBe("disabled");
    expect(calls).toHaveLength(0);
  });

  it("fails open: a Python failure or an empty summary sends nothing", async () => {
    const a = fakes({ result: { err: new Error("boom"), stdout: "" } });
    expect(await runStatsStoryGate(a.deps)).toBe("failed");
    expect(a.sent).toHaveLength(0);
    const b = fakes({ result: { stdout: "  \n" } });
    expect(await runStatsStoryGate(b.deps)).toBe("failed");
    const c = fakes({
      runPython: async () => {
        throw new Error("spawn ENOENT");
      },
    });
    expect(await runStatsStoryGate(c.deps)).toBe("failed");
  });

  it("no credentials or a send error still reports ok", async () => {
    const { deps } = fakes({ send: undefined });
    expect(await runStatsStoryGate(deps)).toBe("ok");
    const t = fakes({
      send: async () => {
        throw new Error("429");
      },
    });
    expect(await runStatsStoryGate(t.deps)).toBe("ok");
  });

  it("WAT date rolls over at 23:00 UTC", () => {
    expect(watDate(new Date("2026-11-21T22:59:00Z"))).toBe("2026-11-21");
    expect(watDate(new Date("2026-11-21T23:00:00Z"))).toBe("2026-11-22");
  });

  it("the cron expression is valid and index.ts registers the job", () => {
    expect(cron.validate(STATS_GATE_CRON)).toBe(true);
    const index = readFileSync(
      join(dirname(fileURLToPath(import.meta.url)), "..", "src", "index.ts"),
      "utf8"
    );
    expect(index).toContain("cron.schedule(STATS_GATE_CRON");
    expect(index).toContain("statsStoryGateJob");
  });
});
