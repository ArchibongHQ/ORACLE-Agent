import { mkdirSync, mkdtempSync, readdirSync, utimesSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { ARCHIVE_RETENTION_DAYS, pruneBoardArchives } from "../src/top39Pipeline.js";

/** The archive directory is the settlement seeder's join target, so the prune
 *  must never leave a board date without exactly one copy — and must never
 *  take one away from a date inside the retention window. */
function seed(dir: string, names: string[], mtimes: number[]): void {
  names.forEach((n, i) => {
    writeFileSync(join(dir, n), "{}");
    const t = new Date(mtimes[i]!);
    utimesSync(join(dir, n), t, t);
  });
}

describe("pruneBoardArchives", () => {
  it("keeps exactly one archive per board date, newest wins", () => {
    const dir = mkdtempSync(join(tmpdir(), "arch-"));
    const now = Date.parse("2026-10-02T09:00:00Z");
    const fresh = now - 86_400_000; // yesterday: inside retention
    seed(
      dir,
      [
        "top39_final_2026-10-01_2026-10-01T09-00-00-000Z.json",
        "top39_final_2026-10-01_2026-10-01T14-00-00-000Z.json",
        "top39_final_2026-10-01_2026-10-01T22-00-00-000Z.json",
      ],
      [fresh, fresh, fresh]
    );
    // bump mtimes so "newest" is unambiguous
    utimesSync(
      join(dir, "top39_final_2026-10-01_2026-10-01T09-00-00-000Z.json"),
      new Date(fresh),
      new Date(fresh)
    );
    utimesSync(
      join(dir, "top39_final_2026-10-01_2026-10-01T14-00-00-000Z.json"),
      new Date(fresh + 60_000),
      new Date(fresh + 60_000)
    );
    utimesSync(
      join(dir, "top39_final_2026-10-01_2026-10-01T22-00-00-000Z.json"),
      new Date(fresh + 120_000),
      new Date(fresh + 120_000)
    );

    const removed = pruneBoardArchives(dir, now);
    expect(removed.sort()).toEqual([
      "top39_final_2026-10-01_2026-10-01T09-00-00-000Z.json",
      "top39_final_2026-10-01_2026-10-01T14-00-00-000Z.json",
    ]);
    expect(readdirSync(dir)).toEqual(["top39_final_2026-10-01_2026-10-01T22-00-00-000Z.json"]);
  });

  it("drops whole board dates past the retention window", () => {
    const dir = mkdtempSync(join(tmpdir(), "arch-"));
    const now = Date.parse("2026-10-02T09:00:00Z");
    const fresh = now - 86_400_000;
    const stale = Date.parse("2026-08-28T00:00:00Z");
    seed(
      dir,
      [
        "top39_final_2026-08-28_2026-08-28T10-00-00-000Z.json",
        "top39_final_2026-10-01_2026-10-01T09-00-00-000Z.json",
      ],
      [stale, fresh]
    );
    const removed = pruneBoardArchives(dir, now);
    expect(removed).toEqual(["top39_final_2026-08-28_2026-08-28T10-00-00-000Z.json"]);
    expect(readdirSync(dir)).toEqual(["top39_final_2026-10-01_2026-10-01T09-00-00-000Z.json"]);
  });

  it("retention is on the BOARD date, not the run's mtime", () => {
    // A stale board re-run today is still a stale board: retention must drop it.
    const dir = mkdtempSync(join(tmpdir(), "arch-"));
    const now = Date.parse("2026-10-02T09:00:00Z");
    seed(dir, ["top39_final_2026-07-01_2026-10-02T08-00-00-000Z.json"], [now]);
    expect(pruneBoardArchives(dir, now)).toEqual([
      "top39_final_2026-07-01_2026-10-02T08-00-00-000Z.json",
    ]);
  });

  it("default retention is 14 days, and 0 disables the age cut", () => {
    expect(ARCHIVE_RETENTION_DAYS).toBe(14);
    const dir = mkdtempSync(join(tmpdir(), "arch-"));
    const now = Date.parse("2026-10-02T09:00:00Z");
    seed(dir, ["top39_final_2026-07-01_2026-07-01T10-00-00-000Z.json"], [now]);
    expect(pruneBoardArchives(dir, now, 0)).toEqual([]);
    expect(readdirSync(dir)).toHaveLength(1);
  });

  it("never throws on an unreadable directory, and ignores unrelated files", () => {
    const missing = join(tmpdir(), "definitely-not-here-9f3a");
    expect(pruneBoardArchives(missing, Date.now())).toEqual([]);
    const dir = mkdtempSync(join(tmpdir(), "arch-"));
    mkdirSync(join(dir, "subdir"), { recursive: true });
    writeFileSync(join(dir, "notes.txt"), "keep me");
    const now = Date.parse("2026-10-02T09:00:00Z");
    seed(dir, ["top39_final_2026-10-01_2026-10-01T09-00-00-000Z.json"], [now]);
    expect(pruneBoardArchives(dir, now)).toEqual([]);
    expect(readdirSync(dir).sort()).toEqual([
      "notes.txt",
      "subdir",
      "top39_final_2026-10-01_2026-10-01T09-00-00-000Z.json",
    ]);
  });
});
