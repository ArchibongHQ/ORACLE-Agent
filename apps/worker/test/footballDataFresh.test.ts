import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { footballDataNeedsFetch } from "../src/footballDataFresh.js";

const NOW = Date.parse("2026-11-29T06:00:00Z");
const ago = (h: number) => new Date(NOW - h * 3_600_000).toISOString();

describe("footballDataNeedsFetch", () => {
  it("fetches when there is no stamp or it is unreadable", () => {
    expect(footballDataNeedsFetch(null, NOW)).toBe(true);
    expect(footballDataNeedsFetch({}, NOW)).toBe(true);
    expect(footballDataNeedsFetch({ at: "garbage" }, NOW)).toBe(true);
  });
  it("does not refetch a copy from today's 05:30 run", () => {
    expect(footballDataNeedsFetch({ at: ago(0.5), complete: true }, NOW)).toBe(false);
  });
  it("catches up once the copy is a day old (a missed 05:30 cron)", () => {
    expect(footballDataNeedsFetch({ at: ago(24), complete: true }, NOW)).toBe(true);
    expect(footballDataNeedsFetch({ at: ago(5 * 24), complete: true }, NOW)).toBe(true);
  });
  it("retries a run that stopped on its time budget after a few hours, not a day", () => {
    expect(footballDataNeedsFetch({ at: ago(1), complete: false }, NOW)).toBe(false);
    expect(footballDataNeedsFetch({ at: ago(4), complete: false }, NOW)).toBe(true);
  });
  it("treats a stamp dated in the future as untrustworthy", () => {
    expect(footballDataNeedsFetch({ at: ago(-2), complete: true }, NOW)).toBe(true);
  });
});

describe("ensureFootballDataFresh call sites (index.ts)", () => {
  // [2026-11-30] After a service restart only the daily-batch back-online trigger fired, and it never
  // called the catch-up, so .tmp/football_data_uk/last_run.json was not written that day.
  it("the daily-batch back-online trigger catches up a missed 05:30 fetch", () => {
    const src = readFileSync(
      join(dirname(fileURLToPath(import.meta.url)), "..", "src", "index.ts"),
      "utf8"
    );
    const start = src.indexOf('logJob("unified-batch@back-online"');
    expect(start).toBeGreaterThan(-1);
    const body = src.slice(start, src.indexOf("runUnifiedBatchOnce(", start));
    expect(body).toContain("ensureFootballDataFresh(");
  });
});
