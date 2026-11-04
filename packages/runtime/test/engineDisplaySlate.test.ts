// [2026-10-11 W5b D20a] The display-only entry (worker caption summary, unified-batch
// candidates writer, /picks/, fixtures-markets table): it shows the PYTHON board the
// daily run wrote to disk, verifier verdicts applied; with no board it returns an
// explicit NO-BET card. It never runs the TS engine and never spawns anything.
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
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
  };
});

const { runDisplaySlate } = await import("../src/engineDisplaySlate.js");

const DATE = "2026-10-11";
const dirs: string[] = [];
beforeEach(() => {
  // [2026-10-28 D4] verdicts are applied only while the (default-off) verifier is on
  vi.stubEnv("ORACLE_VERIFIER", "on");
});
afterEach(() => {
  vi.clearAllMocks();
  vi.unstubAllEnvs();
  for (const d of dirs.splice(0)) rmSync(d, { recursive: true, force: true });
});

const row = (i: number): Record<string, unknown> => ({
  home: `Home${i}`,
  away: `Away${i}`,
  league: "L",
  kickoffUtc: "2026-10-11T17:00:00Z",
  eventId: `sr:match:${i}`,
  market: "Over 2.5 Goals",
  marketType: "over25",
  bookOdds: 1.9,
  ev: 0.05,
  track: "value",
  stakePct: 1,
});

function rootWith(rows: Array<Record<string, unknown>>, verify?: unknown): string {
  const root = mkdtempSync(join(tmpdir(), "display-slate-"));
  dirs.push(root);
  const out = join(root, ".tmp", "oracle_engine");
  mkdirSync(out, { recursive: true });
  writeFileSync(
    join(out, `slate_${DATE}.json`),
    JSON.stringify({
      schemaVersion: CONTRACT_VERSION,
      engine: "python",
      date: DATE,
      nowUtc: "2026-10-11T08:57:00Z",
      engineMeta: {
        engine: "python",
        schemaVersion: CONTRACT_VERSION,
        analystStatus: "off",
        inputsHash: "x",
      },
      boardCounts: { ceiling: 39, selectedRows: rows.length },
      fixturesAnalyzed: 3,
      viableCount: rows.length,
      fixtureCount: rows.length,
      top39: rows,
      selectedTop39: rows,
      reserves: [],
      noBet: false,
    })
  );
  if (verify !== undefined) writeFileSync(join(out, `verify_${DATE}.json`), JSON.stringify(verify));
  return root;
}

describe("runDisplaySlate", () => {
  it("returns the python board from disk; verifier DROPs are removed; nothing is spawned", async () => {
    const root = rootWith([row(1), row(2)], {
      mode: "NORMAL",
      picks: [
        { eventId: "sr:match:1", market: "over25", verdict: "PASS", reasons: [] },
        { eventId: "sr:match:2", market: "over25", verdict: "DROP", reasons: ["METHOD_DISAGREE"] },
      ],
      summary: { total: 2, PASS: 1, DROP: 1, SAFETY_ONLY: 0 },
      alerts: [],
      all_checks_pass: false,
    });
    const slate = await runDisplaySlate({ date: DATE, root });
    expect(slate.engine).toBe("python");
    expect(slate.selectedTop39.map((r) => r.home)).toEqual(["Home1"]);
    expect(spawnSpy).not.toHaveBeenCalled();
  });

  it("no verdicts yet: the board as the engine wrote it", async () => {
    const slate = await runDisplaySlate({ date: DATE, root: rootWith([row(1), row(2)]) });
    expect(slate.selectedTop39).toHaveLength(2);
    expect(slate.noBet).toBe(false);
  });

  it("no python board on disk: an explicit NO-BET card that says why, no TS board, no spawn", async () => {
    const root = mkdtempSync(join(tmpdir(), "display-slate-empty-"));
    dirs.push(root);
    const slate = await runDisplaySlate({ date: DATE, root });
    expect(slate.noBet).toBe(true);
    expect(slate.selectedTop39).toEqual([]);
    expect(slate.noBetCause).toContain("no python board to display yet");
    expect(spawnSpy).not.toHaveBeenCalled();
  });

  it("[2026-10-25] root is mandatory: an omitted root throws, it never falls back to the cwd", async () => {
    // The worker runs with cwd = apps/worker, and apps/worker/.tmp has no
    // oracle_engine/slate_*.json — the old `args.root ?? process.cwd()` default
    // therefore returned an empty board on every morning while the real board sat
    // in <repo>/.tmp. A @ts-expect-error keeps the parameter required: if it ever
    // becomes optional again this line stops type-checking and the suite fails.
    // @ts-expect-error root is required
    await expect(runDisplaySlate({ date: DATE })).rejects.toThrow(/root is required/);
    await expect(runDisplaySlate({ date: DATE, root: "   " })).rejects.toThrow(/root is required/);
  });
});
