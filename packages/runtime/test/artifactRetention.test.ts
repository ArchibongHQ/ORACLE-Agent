/** [2026-12-05 storage clean-up] `.tmp` reached 19 GB because nothing bounded the
 *  board JSON at the root, `reports/` or `oracle_engine/`. These pin the rule the
 *  owner asked for: today's artifacts stay (the card must remain re-sendable), older
 *  ones go, and nothing else — the GBrain ledger, learning data, models — is ever a
 *  candidate. */
import { existsSync, mkdirSync, mkdtempSync, rmSync, utimesSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { ARTIFACT_KEEP_DAYS, pruneDailyArtifacts } from "../src/artifactRetention.js";

let root: string;
const NOW = Date.parse("2026-12-05T14:00:00Z");
const DAY = 86_400_000;

beforeEach(() => {
  root = mkdtempSync(join(tmpdir(), "artifactRetention-"));
});
afterEach(() => {
  rmSync(root, { recursive: true, force: true });
});

function write(rel: string, body = "x", ageDays = 0): string {
  const full = join(root, rel);
  mkdirSync(join(full, ".."), { recursive: true });
  writeFileSync(full, body);
  if (ageDays > 0) {
    const t = (NOW - ageDays * DAY) / 1000;
    utimesSync(full, t, t);
  }
  return full;
}

describe("pruneDailyArtifacts", () => {
  it("keeps the keep-window and drops older board JSONs (+ their .prev)", () => {
    const today = write(".tmp/top39_final_2026-12-05.json", "today");
    const todayPrev = write(".tmp/top39_final_2026-12-05.json.prev", "today");
    // 3-day window from 12-05 = 12-03, 12-04, 12-05
    const kept = write(".tmp/top39_final_2026-12-03.json", "oldest kept");
    const dropped = write(".tmp/top39_final_2026-12-02.json", "one day too old");
    const old = write(".tmp/top39_final_2026-11-07.json", "old");
    const oldPrev = write(".tmp/top39_final_2026-11-07.json.prev", "old");

    const r = pruneDailyArtifacts(root, { nowMs: NOW, keepDays: ARTIFACT_KEEP_DAYS });

    expect(r.boards).toBe(3);
    expect(existsSync(today)).toBe(true);
    expect(existsSync(todayPrev)).toBe(true);
    expect(existsSync(kept)).toBe(true);
    expect(existsSync(dropped)).toBe(false);
    expect(existsSync(old)).toBe(false);
    expect(existsSync(oldPrev)).toBe(false);
  });

  it("drops old report and engine scratch, keeps the fresh run's files and unrelated state", () => {
    const oldReport = write(".tmp/reports/oracle-top39-bets-2026-11-01.html", "old", 30);
    const freshReport = write(".tmp/reports/oracle-top39-bets-2026-12-05.html", "fresh", 0);
    const oldInputs = write(".tmp/oracle_engine/inputs_2026-11-01.json", "old", 30);
    const freshInputs = write(".tmp/oracle_engine/inputs_2026-12-05.json", "fresh", 0);
    // state that must NEVER be touched, however old
    const ledger = write(".tmp/oracle-store/oracle_v2026_ledger.json", "ledger", 200);
    const learning = write(".tmp/learning/outcomes.jsonl", "learn", 200);

    const r = pruneDailyArtifacts(root, { nowMs: NOW, keepDays: ARTIFACT_KEEP_DAYS });

    expect(r.reports).toBe(1);
    expect(r.engine).toBe(1);
    expect(existsSync(oldReport)).toBe(false);
    expect(existsSync(freshReport)).toBe(true);
    expect(existsSync(oldInputs)).toBe(false);
    expect(existsSync(freshInputs)).toBe(true);
    expect(existsSync(ledger)).toBe(true);
    expect(existsSync(learning)).toBe(true);
  });

  it("reports the bytes it freed", () => {
    write(".tmp/reports/big-old.html", "x".repeat(4096), 30);
    const r = pruneDailyArtifacts(root, { nowMs: NOW, keepDays: 3 });
    expect(r.bytes).toBe(4096);
  });

  it("reads the window from ORACLE_ARTIFACT_KEEP_DAYS and never goes below one day", () => {
    // 5-day window from 12-05 = 12-01 .. 12-05
    const oldestKept = write(".tmp/top39_final_2026-12-01.json", "x");
    const tooOld = write(".tmp/top39_final_2026-11-30.json", "x");

    pruneDailyArtifacts(root, {
      nowMs: NOW,
      env: { ORACLE_ARTIFACT_KEEP_DAYS: "5" } as NodeJS.ProcessEnv,
    });
    expect(existsSync(oldestKept)).toBe(true);
    expect(existsSync(tooOld)).toBe(false);

    // a value below 1 falls back to the default rather than deleting everything
    expect(ARTIFACT_KEEP_DAYS).toBe(3);
    const result = pruneDailyArtifacts(root, {
      nowMs: NOW,
      env: { ORACLE_ARTIFACT_KEEP_DAYS: "0" } as NodeJS.ProcessEnv,
    });
    // default 3 days: 12-01 is now outside the window and goes
    expect(result.boards).toBe(1);
    expect(existsSync(oldestKept)).toBe(false);
  });

  it("never touches reports/archive, which keeps the 14-day board copies", () => {
    const archived = write(
      ".tmp/reports/archive/top39_final_2025-01-01_2025-01-01T00-00-00-000Z.json",
      "x",
      300
    );
    const oldReport = write(".tmp/reports/oracle-top39-bets-2025-01-01.html", "x", 300);

    const r = pruneDailyArtifacts(root, { nowMs: NOW, keepDays: 3 });

    expect(r.reports).toBe(1);
    expect(existsSync(oldReport)).toBe(false);
    expect(existsSync(archived)).toBe(true);
  });

  it("is a no-op on a missing .tmp and never throws", () => {
    expect(pruneDailyArtifacts(root, { nowMs: NOW })).toEqual({
      boards: 0,
      reports: 0,
      engine: 0,
      bytes: 0,
    });
  });
});
