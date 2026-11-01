// Display surfaces (/picks/, fixtures-markets) read the shipped board first and,
// when none exists, the PYTHON board the daily run wrote to disk (verifier verdicts
// applied) or an explicit NO-BET card. They never run the TS engine (retired, D20a)
// and never spawn Python.
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { CONTRACT_VERSION } from "@oracle/engine";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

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
function root(body?: unknown, python?: { slate: unknown; verify?: unknown }): string {
  const dir = mkdtempSync(join(tmpdir(), "display-cand-"));
  if (python !== undefined) {
    const out = join(dir, ".tmp", "oracle_engine");
    mkdirSync(out, { recursive: true });
    writeFileSync(join(out, `slate_${DATE}.json`), JSON.stringify(python.slate), "utf8");
    if (python.verify !== undefined)
      writeFileSync(join(out, `verify_${DATE}.json`), JSON.stringify(python.verify), "utf8");
  }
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

function pyRow(i: number): Record<string, unknown> {
  return {
    home: `Py Home ${i}`,
    away: `Py Away ${i}`,
    league: "L",
    kickoffUtc: "2026-10-04T17:00:00Z",
    eventId: `sr:match:${i}`,
    market: "Over 2.5 Goals",
    marketType: "over25",
    bookOdds: 1.9,
    modelProb: 0.6,
    bookProb: 0.52,
    ev: 0.05,
    edge: 0.04,
    track: "value",
    stakePct: 1,
  };
}
function pySlate(rows: Array<Record<string, unknown>>): Record<string, unknown> {
  return {
    schemaVersion: CONTRACT_VERSION,
    engine: "python",
    date: DATE,
    nowUtc: "2026-10-04T08:57:00Z",
    engineMeta: {
      engine: "python",
      schemaVersion: CONTRACT_VERSION,
      analystStatus: "off",
      inputsHash: "abc",
    },
    boardCounts: { ceiling: 39, selectedRows: rows.length },
    fixturesAnalyzed: 5,
    viableCount: rows.length,
    fixtureCount: rows.length,
    top39: rows,
    selectedTop39: rows,
    reserves: [],
    noBet: false,
  };
}
const verdicts = (drop: string[]): Record<string, unknown> => ({
  mode: "NORMAL",
  picks: [1, 2].map((i) => ({
    eventId: `sr:match:${i}`,
    market: "over25",
    verdict: drop.includes(`sr:match:${i}`) ? "DROP" : "PASS",
    reasons: drop.includes(`sr:match:${i}`) ? ["METHOD_DISAGREE"] : [],
  })),
  summary: { total: 2, PASS: 2 - drop.length, DROP: drop.length, SAFETY_ONLY: 0 },
  alerts: [],
  all_checks_pass: drop.length === 0,
});

beforeEach(() => {
  // [2026-10-28 D4] verdicts are applied only while the (default-off) verifier is on
  vi.stubEnv("ORACLE_VERIFIER", "on");
});
afterEach(() => {
  vi.clearAllMocks();
  vi.unstubAllEnvs();
});

describe("loadDisplayCandidates", () => {
  it("shipped board present: shows shipped rows, no child process (ORACLE_ENGINE=python)", async () => {
    vi.stubEnv("ORACLE_ENGINE", "python");
    const r = await loadDisplayCandidates({
      root: root({ engine: "python", selectedTop39: [ROW] }),
      date: DATE,
    });
    expect(r.source).toBe("artifact");
    expect(r.candidates.map((c) => c.home)).toEqual(["Shipped FC"]);
    expect(r.candidates[0]?.marketProb).toBe(0.62);
    expect(spawnSpy).not.toHaveBeenCalled();
  });

  it("shipped board present but empty: shows zero picks, does not fall back to the python files", async () => {
    const r = await loadDisplayCandidates({
      root: root({ selectedTop39: [] }, { slate: pySlate([pyRow(1)]) }),
      date: DATE,
    });
    expect(r.source).toBe("artifact");
    expect(r.candidates).toEqual([]);
  });

  it.each([
    ["absent", undefined],
    ["malformed", "{not json"],
    ["non-object", "null"],
  ])("%s shipped artifact: falls back to the PYTHON board on disk, verdicts applied, never spawning", async (_n, body) => {
    vi.stubEnv("ORACLE_ENGINE", "python");
    const r = await loadDisplayCandidates({
      root: root(body, { slate: pySlate([pyRow(1), pyRow(2)]), verify: verdicts(["sr:match:2"]) }),
      date: DATE,
    });
    expect(r.source).toBe("python-slate");
    // the verifier-DROPped pick is not displayed
    expect(r.candidates.map((c) => c.home)).toEqual(["Py Home 1"]);
    expect(r.candidates[0]?.marketProb).toBe(0.52);
    expect(spawnSpy).not.toHaveBeenCalled();
  });

  it("no shipped artifact and no python board yet: an explicit NO-BET card (zero picks), never a TS board", async () => {
    const r = await loadDisplayCandidates({ root: root(), date: DATE });
    expect(r.source).toBe("python-slate");
    expect(r.candidates).toEqual([]);
    expect(spawnSpy).not.toHaveBeenCalled();
  });
});
