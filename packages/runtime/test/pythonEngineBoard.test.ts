import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  appendPythonEngineRun,
  loadPythonBoard,
  PYTHON_ENGINE_ALERT_MIN_RUNS,
  PYTHON_ENGINE_HEALTH_WINDOW,
  pythonEngineHealth,
  readPythonEngineHistory,
  recordPythonEngineRun,
} from "../src/top39Pipeline.js";

describe("loadPythonBoard (fail-open seam)", () => {
  it("returns null when the artifact is missing", () => {
    const dir = mkdtempSync(join(tmpdir(), "pyboard-"));
    try {
      expect(loadPythonBoard(dir, "2026-10-01")).toBeNull();
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  });

  it("returns null on malformed JSON or a missing top39 array", () => {
    const dir = mkdtempSync(join(tmpdir(), "pyboard-"));
    try {
      mkdirSync(join(dir, ".tmp", "oracle_engine"), { recursive: true });
      const p = join(dir, ".tmp", "oracle_engine", "oracle_indep_top39_2026-10-01.json");
      writeFileSync(p, "not json{{{", "utf8");
      expect(loadPythonBoard(dir, "2026-10-01")).toBeNull();
      writeFileSync(p, JSON.stringify({ date: "2026-10-01" }), "utf8");
      expect(loadPythonBoard(dir, "2026-10-01")).toBeNull();
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  });

  it("loads the top39 array when present", () => {
    const dir = mkdtempSync(join(tmpdir(), "pyboard-"));
    try {
      mkdirSync(join(dir, ".tmp", "oracle_engine"), { recursive: true });
      const rows = [{ home: "Arsenal", away: "Chelsea", familyGroup: "GOALS" }];
      writeFileSync(
        join(dir, ".tmp", "oracle_engine", "oracle_indep_top39_2026-10-01.json"),
        JSON.stringify({ top39: rows }),
        "utf8"
      );
      expect(loadPythonBoard(dir, "2026-10-01")).toEqual(rows);
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  });
});

describe("pythonEngineHealth (Phase 3.4 observability)", () => {
  const runs = (...oks: boolean[]) =>
    oks.map((ok, i) => ({ date: `2026-10-${String(i + 1).padStart(2, "0")}`, ok }));

  it("empty history never alerts", () => {
    expect(pythonEngineHealth([])).toEqual({ n: 0, fallbacks: 0, fallbackRate: 0, alert: false });
  });

  it("a single fallback below the min-runs floor does not alert", () => {
    const h = pythonEngineHealth(runs(false));
    expect(h.n).toBe(1);
    expect(h.alert).toBe(false);
  });

  it("alerts only once there are enough runs AND a high fallback rate", () => {
    // 4 runs: below the floor even at 100% fallback
    expect(pythonEngineHealth(runs(false, false, false, false)).alert).toBe(false);
    // 5 runs at 40% fallback — below the rate threshold
    expect(pythonEngineHealth(runs(false, false, true, true, true)).alert).toBe(false);
    // 5 runs at 60% fallback — trips both conditions
    const hot = pythonEngineHealth(runs(false, false, false, true, true));
    expect(hot.n).toBe(PYTHON_ENGINE_ALERT_MIN_RUNS);
    expect(hot.fallbacks).toBe(3);
    expect(hot.alert).toBe(true);
  });

  it("a healthy run history never alerts", () => {
    expect(pythonEngineHealth(runs(true, true, true, true, true, true)).alert).toBe(false);
  });

  it("only the most recent window is considered", () => {
    const old = Array.from({ length: 10 }, (_, i) => ({
      date: `2026-09-${String(i + 1).padStart(2, "0")}`,
      ok: false, // all old fallbacks — outside the considered window
    }));
    const recent = Array.from({ length: PYTHON_ENGINE_HEALTH_WINDOW }, (_, i) => ({
      date: `2026-10-${String(i + 1).padStart(2, "0")}`,
      ok: true,
    }));
    const h = pythonEngineHealth([...old, ...recent]);
    expect(h.n).toBe(PYTHON_ENGINE_HEALTH_WINDOW);
    expect(h.fallbacks).toBe(0);
    expect(h.alert).toBe(false);
  });
});

describe("appendPythonEngineRun (pure history)", () => {
  it("de-dupes by date — a re-run replaces the earlier entry", () => {
    const base = appendPythonEngineRun([], { date: "2026-10-01", ok: false });
    const replaced = appendPythonEngineRun(base, { date: "2026-10-01", ok: true });
    expect(replaced).toEqual([{ date: "2026-10-01", ok: true }]);
  });

  it("caps the retained depth, dropping the oldest", () => {
    let h: ReturnType<typeof appendPythonEngineRun> = [];
    for (let i = 0; i < 5; i++) h = appendPythonEngineRun(h, { date: `d${i}`, ok: true }, 3);
    expect(h.map((r) => r.date)).toEqual(["d2", "d3", "d4"]);
  });
});

describe("recordPythonEngineRun / readPythonEngineHistory (best-effort I/O)", () => {
  it("initialises history on a missing file, then round-trips", () => {
    const dir = mkdtempSync(join(tmpdir(), "pyhealth-"));
    try {
      expect(readPythonEngineHistory(dir)).toEqual([]);
      const h1 = recordPythonEngineRun(dir, "2026-10-01", false);
      expect(h1.fallbacks).toBe(1);
      const h2 = recordPythonEngineRun(dir, "2026-10-02", true);
      expect(h2.n).toBe(2);
      expect(readPythonEngineHistory(dir)).toEqual([
        { date: "2026-10-01", ok: false },
        { date: "2026-10-02", ok: true },
      ]);
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  });
});
