import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  applyPythonBoardAgreement,
  loadPythonBoard,
  parsePythonEngineMode,
} from "../src/top39Pipeline.js";

describe("parsePythonEngineMode (Phase 3.4 cutover)", () => {
  it("defaults to on (owner flip-on), unknown values fall back to on", () => {
    expect(parsePythonEngineMode(undefined)).toBe("on");
    expect(parsePythonEngineMode("")).toBe("on");
    expect(parsePythonEngineMode("banana")).toBe("on");
    expect(parsePythonEngineMode("ON")).toBe("on");
  });

  it("respects explicit off/shadow (case-insensitive)", () => {
    expect(parsePythonEngineMode("off")).toBe("off");
    expect(parsePythonEngineMode("OFF")).toBe("off");
    expect(parsePythonEngineMode("shadow")).toBe("shadow");
  });
});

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

describe("applyPythonBoardAgreement (merge seam)", () => {
  const ts = (home: string, away: string, market: string, marketType: string) => ({
    home,
    away,
    market,
    marketType,
  });
  const py = (home: string, away: string, familyGroup: string) => ({ home, away, familyGroup });

  it("stamps agreement rows and orders them first (stable)", () => {
    const tsRows = [
      ts("Arsenal", "Chelsea", "Over 2.5", "over25"),
      ts("Real Madrid", "Girona", "Match Result", "match_result"),
      ts("Arsenal", "Chelsea", "BTTS Yes", "btts_yes"),
    ];
    const pyRows = [py("Arsenal", "Chelsea", "GOALS")];
    const { rows, agreed } = applyPythonBoardAgreement(tsRows, pyRows);
    expect(agreed).toBe(1);
    expect(rows[0]).toMatchObject({ home: "Arsenal", away: "Chelsea", pythonAgree: true });
    // Relative order preserved: agreed row first, the rest keep TS order.
    expect(rows.map((r) => r.market)).toEqual(["Over 2.5", "Match Result", "BTTS Yes"]);
    expect(rows[1]).not.toHaveProperty("pythonAgree");
  });

  it("matches fixtures regardless of home/away order", () => {
    const tsRows = [ts("Chelsea", "Arsenal", "Over 2.5", "over25")];
    const { agreed } = applyPythonBoardAgreement(tsRows, [py("Arsenal", "Chelsea", "GOALS")]);
    expect(agreed).toBe(1);
  });

  it("requires the same coarse family (no fixture-only agreement)", () => {
    const tsRows = [ts("Arsenal", "Chelsea", "Match Result", "match_result")];
    const { rows, agreed } = applyPythonBoardAgreement(tsRows, [py("Arsenal", "Chelsea", "GOALS")]);
    expect(agreed).toBe(0);
    expect(rows[0]).not.toHaveProperty("pythonAgree");
  });

  it("empty python board leaves the TS selection untouched", () => {
    const tsRows = [ts("Arsenal", "Chelsea", "Over 2.5", "over25")];
    const { rows, agreed } = applyPythonBoardAgreement(tsRows, []);
    expect(agreed).toBe(0);
    expect(rows).toEqual(tsRows);
  });
});
