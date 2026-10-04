// Display surfaces (/picks/, fixtures-markets) read the shipped board first and
// run the TS engine only when no usable board exists. They must never spawn Python.
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";

const spawnSpy = vi.fn();
vi.mock("node:child_process", async (orig) => {
  const real = await orig<typeof import("node:child_process")>();
  return {
    ...real,
    spawn: (...a: unknown[]) => {
      spawnSpy(...a);
      return (real.spawn as (...x: unknown[]) => unknown)(...a);
    },
    spawnSync: (...a: unknown[]) => {
      spawnSpy(...a);
      return (real.spawnSync as (...x: unknown[]) => unknown)(...a);
    },
    execFile: (...a: unknown[]) => {
      spawnSpy(...a);
      return (real.execFile as (...x: unknown[]) => unknown)(...a);
    },
  };
});

const { loadDisplayCandidates } = await import("../src/displayCandidates.js");

const DATE = "2026-10-04";
function root(body?: unknown): string {
  const dir = mkdtempSync(join(tmpdir(), "display-cand-"));
  if (body !== undefined) {
    mkdirSync(join(dir, ".tmp"), { recursive: true });
    writeFileSync(
      join(dir, ".tmp", `top39_final_${DATE}.json`),
      typeof body === "string" ? body : JSON.stringify(body),
      "utf8"
    );
  }
  return dir;
}
const ROW = {
  home: "Shipped FC",
  away: "Board United",
  league: "L",
  market: "over15",
  bookOdds: 1.5,
  modelProb: 0.7,
  bookProb: 0.62,
  ev: 0.05,
  edge: 0.04,
  flags: ["x"],
  flagCount: 1,
  dqs: 80,
  consensus: 2,
  rationale: "why",
};
const tsRun = vi.fn(() => ({
  selectedTop39: [{ ...ROW, home: "Live TS", bookProb: 0.5 }],
}));

afterEach(() => {
  vi.clearAllMocks();
  vi.unstubAllEnvs();
});

describe("loadDisplayCandidates", () => {
  it("shipped board present: shows shipped rows, no TS run, no child process (ORACLE_ENGINE=python)", async () => {
    vi.stubEnv("ORACLE_ENGINE", "python");
    const r = await loadDisplayCandidates({
      root: root({ engine: "python", selectedTop39: [ROW] }),
      date: DATE,
      tsRun: tsRun as never,
    });
    expect(r.source).toBe("artifact");
    expect(r.candidates.map((c) => c.home)).toEqual(["Shipped FC"]);
    expect(r.candidates[0]?.marketProb).toBe(0.62);
    expect(tsRun).not.toHaveBeenCalled();
    expect(spawnSpy).not.toHaveBeenCalled();
  });

  it("shipped board present but empty: shows zero picks, does not fall back", async () => {
    const r = await loadDisplayCandidates({
      root: root({ selectedTop39: [] }),
      date: DATE,
      tsRun: tsRun as never,
    });
    expect(r.source).toBe("artifact");
    expect(r.candidates).toEqual([]);
    expect(tsRun).not.toHaveBeenCalled();
  });

  it.each([
    ["absent", undefined],
    ["malformed", "{not json"],
    ["non-object", "null"],
  ])("%s: falls back to the TS display run, never spawning Python", async (_n, body) => {
    vi.stubEnv("ORACLE_ENGINE", "python");
    const r = await loadDisplayCandidates({
      root: root(body),
      date: DATE,
      tsRun: tsRun as never,
    });
    expect(r.source).toBe("live-ts");
    expect(r.candidates.map((c) => c.home)).toEqual(["Live TS"]);
    expect(tsRun).toHaveBeenCalledOnce();
    expect(spawnSpy).not.toHaveBeenCalled();
  });
});
