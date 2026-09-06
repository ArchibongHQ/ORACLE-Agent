/** Unit tests for the [P4 RSS-P5] feed tier of loadSportyBetIndex:
 *  tryLoadFromFeed (feed parsing, date filter, odds detail) + getFeedHealth. */

import { mkdtempSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import {
  getFeedHealth,
  sidecarKey,
  tryLoadFromFeed,
} from "../src/selectFixtures.js";

const TODAY = "2026-09-04";

function feedBlob() {
  return {
    version: "https://jsonfeed.org/version/1.1",
    title: "ORACLE fixtures",
    items: [
      {
        id: "e1",
        url: "x",
        title: "Arsenal vs Chelsea",
        content_text: "s",
        date_modified: "2026-09-04T19:00:00Z",
        _oracle: {
          eventId: "sr:match:1",
          home: "Arsenal",
          away: "Chelsea",
          league: "Premier League",
          leagueId: "sr:tournament:17",
          kickoff_utc: "2026-09-04T19:00:00Z",
          marketCount: 212,
          odds: { home: 2.1, draw: 3.4, away: 3.2 },
        },
      },
      {
        id: "e2",
        url: "x",
        title: "Future Fixture",
        content_text: "s",
        date_modified: "2026-09-06T15:00:00Z",
        _oracle: {
          eventId: "sr:match:2",
          home: "Bayern",
          away: "Dortmund",
          league: "Bundesliga",
          kickoff_utc: "2026-09-06T15:00:00Z",
          marketCount: 140,
        },
      },
      {
        id: "e3",
        url: "x",
        title: "No extension",
        content_text: "s",
        date_modified: "2026-09-04T12:00:00Z",
      },
    ],
  };
}

describe("P4 feed tier", () => {
  const dirs: string[] = [];
  afterEach(() => {
    for (const d of dirs.splice(0)) rmSync(d, { recursive: true, force: true });
  });

  it("builds a feed-sourced index for today only, with odds detail", async () => {
    const dir = mkdtempSync(join(tmpdir(), "feed-"));
    dirs.push(dir);
    const p = join(dir, "oracle-fixtures.json");
    writeFileSync(p, JSON.stringify(feedBlob()));
    const idx = await tryLoadFromFeed(TODAY, p);
    expect(idx).not.toBeNull();
    expect(idx!.source).toBe("feed");
    expect(idx!.date).toBe(TODAY);
    expect(idx!.events.map((e) => e.home)).toEqual(["Arsenal"]);
    expect(idx!.events[0]!.detail?.odds?.home).toBe(2.1);
    expect(idx!.events[0]!.marketCount).toBe(212);
    expect(idx!.byKey.get(sidecarKey("Arsenal", "Chelsea"))).toBe(212);
    expect(
      idx!.detailByKey.get(sidecarKey("Arsenal", "Chelsea"))?.eventId
    ).toBe("sr:match:1");
  });

  it("returns null for a missing, corrupt, or today-empty feed", async () => {
    const dir = mkdtempSync(join(tmpdir(), "feed-"));
    dirs.push(dir);
    expect(await tryLoadFromFeed(TODAY, join(dir, "nope.json"))).toBeNull();
    const corrupt = join(dir, "corrupt.json");
    writeFileSync(corrupt, "{not json");
    expect(await tryLoadFromFeed(TODAY, corrupt)).toBeNull();
    const empty = join(dir, "empty.json");
    writeFileSync(empty, JSON.stringify({ version: "1.1", items: [] }));
    expect(await tryLoadFromFeed(TODAY, empty)).toBeNull();
    const otherDay = join(dir, "other.json");
    writeFileSync(otherDay, JSON.stringify(feedBlob()));
    expect(await tryLoadFromFeed("2030-01-01", otherDay)).toBeNull();
  });

  it("getFeedHealth reports counts and honest absence", async () => {
    const dir = mkdtempSync(join(tmpdir(), "feed-"));
    dirs.push(dir);
    const missing = await getFeedHealth(TODAY, join(dir, "nope.json"));
    expect(missing.exists).toBe(false);
    expect(missing.todayCount).toBe(0);
    const p = join(dir, "oracle-fixtures.json");
    writeFileSync(p, JSON.stringify(feedBlob()));
    const health = await getFeedHealth(TODAY, p);
    expect(health.exists).toBe(true);
    expect(health.itemCount).toBe(3);
    expect(health.todayCount).toBe(1);
  });
});
