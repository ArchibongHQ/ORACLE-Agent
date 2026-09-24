/**
 * [2026-09-24 Q6 — F1 CLV coverage clock] Worker-side tests for the observe-only
 * clock: per-day matched/coverage recording, consecutive-day streak math, the
 * sub-bar break rule, same-day idempotence, and fail-open behavior. The F1 bar
 * (≥60% × 7 consecutive days) is measured here — never auto-acted on.
 */
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  F1_COVERAGE_BAR_DAYS,
  F1_COVERAGE_BAR_PCT,
  readF1CoverageClock,
  streakOf,
  updateF1CoverageClock,
} from "../src/f1CoverageClock.js";

const CLOCK = "f1_coverage_clock.json";
const TODAY = "2026-09-24";

function dirWithClock(history: unknown[]): string {
  const dir = mkdtempSync(join(tmpdir(), "oracle-f1clock-"));
  writeFileSync(join(dir, CLOCK), JSON.stringify(history, null, 2), "utf8");
  return dir;
}

const entries = (matched: number, total: number): Array<{ matched: boolean }> =>
  Array.from({ length: total }, (_, i) => ({ matched: i < matched }));

describe("updateF1CoverageClock", () => {
  it("records today's coverage into a fresh clock and computes streak 1", () => {
    const dir = mkdtempSync(join(tmpdir(), "oracle-f1clock-"));
    const state = updateF1CoverageClock(TODAY, entries(6, 10), { dir });
    expect(state).not.toBeNull();
    expect(state?.history).toHaveLength(1);
    expect(state?.history[0]).toMatchObject({ date: TODAY, picks: 10, matched: 6, pct: 60 });
    expect(state?.streak).toBe(1);
    expect(state?.barReached).toBe(false);
    // persisted and re-readable
    expect(readF1CoverageClock(join(dir, CLOCK))).toEqual(state?.history);
  });

  it("accumulates the streak across consecutive ≥bar days (3 seeded + today = 4)", () => {
    const dir = dirWithClock([
      { date: "2026-09-21", picks: 5, matched: 5, pct: 100 },
      { date: "2026-09-22", picks: 5, matched: 4, pct: 80 },
      { date: "2026-09-23", picks: 10, matched: 6, pct: 60 },
    ]);
    const state = updateF1CoverageClock(TODAY, entries(6, 10), { dir });
    expect(state?.streak).toBe(4);
  });

  it("a sub-bar day breaks the streak (bar counts only CONSECUTIVE days)", () => {
    const dir = dirWithClock([
      { date: "2026-09-20", picks: 10, matched: 9, pct: 90 },
      { date: "2026-09-21", picks: 10, matched: 9, pct: 90 },
      { date: "2026-09-22", picks: 10, matched: 4, pct: 40 }, // break
      { date: "2026-09-23", picks: 10, matched: 6, pct: 60 },
    ]);
    const state = updateF1CoverageClock(TODAY, entries(6, 10), { dir });
    expect(state?.streak).toBe(2);
  });

  it("a zero-pick seeded day breaks the streak (no picks is not coverage evidence)", () => {
    const dir = dirWithClock([{ date: "2026-09-23", picks: 0, matched: 0, pct: 0 }]);
    const state = updateF1CoverageClock(TODAY, entries(6, 10), { dir });
    expect(state?.streak).toBe(1);
  });

  it("is idempotent per date: a same-day re-run REPLACES the row, never duplicates", () => {
    const dir = dirWithClock([]);
    updateF1CoverageClock(TODAY, entries(2, 10), { dir });
    const state = updateF1CoverageClock(TODAY, entries(6, 10), { dir });
    expect(state?.history).toHaveLength(1);
    expect(state?.history[0]?.matched).toBe(6);
  });

  it("reaching the bar is observable but never auto-acts (barReached flag only)", () => {
    // Seed the 6 days BEFORE today (offsets -6..-1); the caller records today's
    // own row, and streakOf counts it — 6 seeded + today = 7 = the bar.
    const history = Array.from({ length: F1_COVERAGE_BAR_DAYS - 1 }, (_, i) => {
      const d = new Date(`${TODAY}T00:00:00Z`);
      d.setUTCDate(d.getUTCDate() - (F1_COVERAGE_BAR_DAYS - 1 - i));
      return { date: d.toISOString().slice(0, 10), picks: 10, matched: 7, pct: 70 };
    });
    const dir = dirWithClock(history);
    const state = updateF1CoverageClock(TODAY, entries(7, 10), { dir });
    expect(state?.streak).toBe(F1_COVERAGE_BAR_DAYS);
    expect(state?.barReached).toBe(true);
    expect(F1_COVERAGE_BAR_PCT).toBe(60);
  });

  it("an empty entries array records nothing and leaves history untouched", () => {
    const dir = dirWithClock([{ date: "2026-09-23", picks: 10, matched: 6, pct: 60 }]);
    const before = readF1CoverageClock(join(dir, CLOCK));
    const state = updateF1CoverageClock(TODAY, [], { dir });
    expect(state).toBeNull();
    expect(readF1CoverageClock(join(dir, CLOCK))).toEqual(before);
  });

  it("fails open: a corrupt clock file starts fresh instead of throwing", () => {
    const dir = mkdtempSync(join(tmpdir(), "oracle-f1clock-"));
    writeFileSync(join(dir, CLOCK), "{not json", "utf8");
    const state = updateF1CoverageClock(TODAY, entries(6, 10), { dir });
    expect(state?.history).toHaveLength(1);
    expect(state?.streak).toBe(1);
  });

  it("fails open: an unwritable dir returns null instead of throwing", () => {
    const state = updateF1CoverageClock(TODAY, entries(6, 10), {
      dir: join(mkdtempSync(join(tmpdir(), "oracle-f1clock-")), "nope", "deeper"),
    });
    expect(state).toBeNull();
  });
});

describe("streakOf (pure)", () => {
  it("returns 0 on an empty history or a malformed today", () => {
    expect(streakOf([], TODAY)).toBe(0);
    expect(streakOf([{ date: TODAY, picks: 10, matched: 9, pct: 90 }], "not-a-date")).toBe(0);
  });

  it("counts backward across unsorted history and stops at the first gap", () => {
    const history = [
      { date: "2026-09-18", picks: 10, matched: 9, pct: 90 },
      { date: "2026-09-23", picks: 10, matched: 7, pct: 70 },
      { date: "2026-09-22", picks: 10, matched: 7, pct: 70 },
      { date: TODAY, picks: 10, matched: 7, pct: 70 }, // today's own row (caller-recorded)
      { date: "2026-09-20", picks: 10, matched: 7, pct: 70 }, // 09-21 missing → gap
    ];
    expect(streakOf(history, TODAY)).toBe(3);
  });

  it("does not count days AFTER today (future rows are ignored)", () => {
    const history = [
      { date: "2026-09-25", picks: 10, matched: 9, pct: 90 },
      { date: TODAY, picks: 10, matched: 9, pct: 90 },
    ];
    expect(streakOf(history, TODAY)).toBe(1);
  });
});
