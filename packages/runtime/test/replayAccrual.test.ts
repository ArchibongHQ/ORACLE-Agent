import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  buildReplaySets,
  loadPythonBoardReserves,
  replayAccrualEnabled,
  replaySetsDir,
  writeReplaySets,
} from "../src/top39Pipeline.js";

/** One Python-board candidate row (the full crown contract). */
const pyRow = (
  home: string,
  away: string,
  over: Partial<Record<string, unknown>> = {}
): Record<string, unknown> => ({
  home,
  away,
  league: "National League",
  marketId: "19",
  marketName: "Home O/U",
  specifier: "total=1.5",
  selection: "Over 1.5",
  familyGroup: "TEAM",
  weightedSupport: 8.5,
  edgePpShrunk: 0.0347,
  score: 72.4,
  bookOdds: 1.52,
  ev: 0.2992,
  evShrunk: -0.0243,
  ...over,
});

describe("buildReplaySets (pure shape builder — no I/O)", () => {
  it("emits the exact crown schema replay_crown.py consumes", () => {
    const payload = buildReplaySets("2026-10-01", [pyRow("Arsenal", "Chelsea")], {
      generatedAt: "2026-10-01T00:00:00.000Z",
    });
    expect(payload.date).toBe("2026-10-01");
    expect(payload.generatedAt).toBe("2026-10-01T00:00:00.000Z");
    expect(payload.contract).toContain("weightedSupport");
    expect(payload.fixtures).toHaveLength(1);
    const [fx] = payload.fixtures;
    expect(fx.fixture).toBe("Arsenal v Chelsea");
    expect(fx.home).toBe("Arsenal");
    expect(fx.away).toBe("Chelsea");
    expect(fx.league).toBe("National League");
    expect(fx.candidates).toHaveLength(1);
    // Every key replay_crown/crown_fixture reads must be present and numeric.
    expect(fx.candidates[0]).toEqual({
      familyGroup: "TEAM",
      marketId: "19",
      weightedSupport: 8.5,
      edgePpShrunk: 0.0347,
      score: 72.4,
      bookOdds: 1.52,
      ev: 0.2992,
      evShrunk: -0.0243,
      marketName: "Home O/U",
      specifier: "total=1.5",
      selection: "Over 1.5",
      origin: "top39",
    });
    expect(payload.census).toMatchObject({ fixtures: 1, candidates: 1, skippedRows: 0 });
  });

  it("groups a fixture's candidates into ONE pool and keys it home|away", () => {
    const payload = buildReplaySets("2026-10-01", [
      pyRow("Arsenal", "Chelsea", { familyGroup: "TEAM", marketId: "19" }),
      pyRow("Arsenal", "Chelsea", { familyGroup: "GOALS", marketId: "30", specifier: "total=2.5" }),
      pyRow("Real Madrid", "Girona"),
    ]);
    expect(payload.fixtures.map((f) => f.fixture)).toEqual([
      "Arsenal v Chelsea",
      "Real Madrid v Girona",
    ]);
    expect(payload.fixtures[0].candidates.map((c) => c.familyGroup)).toEqual(["TEAM", "GOALS"]);
    expect(payload.census).toMatchObject({ rowsIn: 3, fixtures: 2, candidates: 3, skippedRows: 0 });
  });

  it("merges reserves into the top39 pool and tags each row's origin", () => {
    const payload = buildReplaySets(
      "2026-10-01",
      [pyRow("Arsenal", "Chelsea", { marketId: "19" })],
      { reserves: [pyRow("Arsenal", "Chelsea", { marketId: "69" })] }
    );
    expect(payload.fixtures).toHaveLength(1);
    expect(payload.fixtures[0].candidates.map((c) => [c.marketId, c.origin])).toEqual([
      ["19", "top39"],
      ["69", "reserve"],
    ]);
  });

  it("drops rows that lack the crown contract instead of zero-filling them", () => {
    // A TS-slate-shaped row: no weightedSupport / edgePpShrunk / score.
    const payload = buildReplaySets("2026-10-01", [
      {
        home: "Arsenal",
        away: "Chelsea",
        market: "Over 2.5",
        marketType: "over25",
        bookOdds: 2.1,
        modelProb: 0.55,
        ev: 0.06,
      },
      pyRow("Arsenal", "Chelsea", { marketId: "30" }),
    ]);
    expect(payload.census.skippedRows).toBe(1);
    expect(payload.census.candidates).toBe(1);
    expect(payload.fixtures[0].candidates).toHaveLength(1);
  });

  it("omits ev/evShrunk rather than writing a fake zero", () => {
    const payload = buildReplaySets("2026-10-01", [
      pyRow("Arsenal", "Chelsea", { ev: undefined, evShrunk: null }),
    ]);
    const cand = payload.fixtures[0].candidates[0];
    expect("ev" in cand).toBe(false);
    expect("evShrunk" in cand).toBe(false);
    expect(cand.bookOdds).toBe(1.52);
  });

  it("drops rows with no fixture identity and de-dupes repeated candidates", () => {
    const payload = buildReplaySets(
      "2026-10-01",
      [
        pyRow("", "Chelsea"),
        pyRow("Arsenal", "Chelsea"),
        pyRow("Arsenal", "Chelsea"), // same candidate listed twice
      ],
      { reserves: [pyRow("Arsenal", "Chelsea")] }
    );
    expect(payload.census).toMatchObject({ rowsIn: 4, candidates: 1, skippedRows: 1 });
  });

  it("empty input yields an empty, honest payload (never a throw)", () => {
    const payload = buildReplaySets("2026-10-01", []);
    expect(payload.fixtures).toEqual([]);
    expect(payload.census).toMatchObject({ rowsIn: 0, candidates: 0, skippedRows: 0 });
  });

  it("is deterministic for the same board (stable order, fixed clock)", () => {
    const rows = [pyRow("Arsenal", "Chelsea"), pyRow("Real Madrid", "Girona")];
    const a = buildReplaySets("2026-10-01", rows, { generatedAt: "T" });
    const b = buildReplaySets("2026-10-01", rows, { generatedAt: "T" });
    expect(JSON.stringify(a)).toBe(JSON.stringify(b));
  });
});

describe("replayAccrualEnabled", () => {
  it("defaults on; off/false/0 disable", () => {
    expect(replayAccrualEnabled(undefined)).toBe(true);
    expect(replayAccrualEnabled("")).toBe(true);
    expect(replayAccrualEnabled("on")).toBe(true);
    expect(replayAccrualEnabled("off")).toBe(false);
    expect(replayAccrualEnabled("OFF")).toBe(false);
    expect(replayAccrualEnabled("false")).toBe(false);
    expect(replayAccrualEnabled("0")).toBe(false);
  });
});

describe("loadPythonBoardReserves (fail-open seam)", () => {
  it("returns null when the artifact is missing, malformed, or has no reserves", () => {
    const dir = mkdtempSync(join(tmpdir(), "pyres-"));
    try {
      expect(loadPythonBoardReserves(dir, "2026-10-01")).toBeNull();
      mkdirSync(join(dir, ".tmp", "oracle_engine"), { recursive: true });
      const p = join(dir, ".tmp", "oracle_engine", "oracle_indep_top39_2026-10-01.json");
      writeFileSync(p, "not json{{{", "utf8");
      expect(loadPythonBoardReserves(dir, "2026-10-01")).toBeNull();
      writeFileSync(p, JSON.stringify({ top39: [] }), "utf8");
      expect(loadPythonBoardReserves(dir, "2026-10-01")).toBeNull();
      const reserves = [{ home: "A", away: "B", familyGroup: "GOALS" }];
      writeFileSync(p, JSON.stringify({ top39: [], reserves }), "utf8");
      expect(loadPythonBoardReserves(dir, "2026-10-01")).toEqual(reserves);
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  });
});

describe("writeReplaySets (best-effort I/O, temp dir only)", () => {
  it("writes <date>.json under the sets dir replay_crown.py reads", () => {
    const dir = mkdtempSync(join(tmpdir(), "pyreplay-"));
    try {
      const payload = buildReplaySets("2026-10-01", [pyRow("Arsenal", "Chelsea")], {
        generatedAt: "2026-10-01T00:00:00.000Z",
      });
      const path = writeReplaySets(dir, "2026-10-01", payload);
      expect(path).toBe(join(replaySetsDir(dir), "2026-10-01.json"));
      const written = JSON.parse(readFileSync(path as string, "utf8")) as {
        fixtures: Array<{ fixture: string; candidates: unknown[] }>;
      };
      expect(written.fixtures[0].fixture).toBe("Arsenal v Chelsea");
      expect(written.fixtures[0].candidates).toHaveLength(1);
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  });

  it("refuses a non-date name so a bad date cannot escape the sets dir", () => {
    const dir = mkdtempSync(join(tmpdir(), "pyreplay-"));
    try {
      const payload = buildReplaySets("../escape", [pyRow("Arsenal", "Chelsea")]);
      expect(writeReplaySets(dir, "../escape", payload)).toBeNull();
      expect(writeReplaySets(dir, "2026-10-01x", payload)).toBeNull();
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  });
});
