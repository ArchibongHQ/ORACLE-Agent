/** [X1 — ORACLE overhaul 2026-10-02] The null map must audit the SIDECAR's
 *  stats, not the adapter's projection of them.
 *
 *  THE BUG THIS LOCKS
 *  ------------------
 *  `marketsV3/nullMap.ts` audits 14 stat-block names that are the SPORTYBET
 *  SIDECAR's own names (`recentGoals`, `scoringConceding`, `recentMatchDetails`,
 *  `recentCorners`, `disciplinary`, `lineup`, …) but was handed
 *  `OracleEngineFixture.stats` — the runtime adapter's TYPED PROJECTION of the
 *  same data. The projection renames three blocks (`recentMatchDetails` →
 *  `recentMatches`, `recentCorners` → `corners`, `disciplinary` → `cards`) and
 *  drops three others entirely (`recentGoals`, `scoringConceding`, `lineup`).
 *  Sidecar names read off the projection therefore missed EVERY fixture, and the
 *  2026-10-02 golden replay reported:
 *
 *      recentGoals        absent 206/206      (sidecar carries it on 216/224)
 *      scoringConceding   absent 206/206      (sidecar: 203/224)
 *      recentMatchDetails absent 206/206      (sidecar: 216/224)
 *
 *  A census that calls a field the feed delivers ~95% of the time absent for
 *  100% of fixtures is measuring the plumbing, not the feed.
 *
 *  THE GROUND TRUTH
 *  ----------------
 *  Every number below is measured from the COMMITTED capture, not invented:
 *
 *      docs/evidence/golden/2026-10-02/sportybet_sidecar_2026-10-02.reparsed.json.gz
 *
 *  a GZIPPED sidecar (`{date, events[]}`; 224 events). `parseSidecarEvent`
 *  (runtime/src/selectFixtures.ts) turns each event into
 *  `detail = {eventId, odds, stats, statscoverage}` with
 *  `stats = {...event.stats, xg, availability, weather, referee, liveInjuries}`
 *  (each top-level enrichment block merged in only when non-null), and
 *  `toOracleEngineFixture` forwards that whole detail verbatim as
 *  `fx.rawScraped` — the same object `dataConsumption.ts` reads. That merged
 *  `stats` blob is what the census must be given, so this test rebuilds it
 *  exactly (see `rawScrapedOf`) and hands it over as `stats`.
 *
 *  The 21 in the audit's threshold is not arbitrary: 21 is exactly how many of
 *  the capture's 224 events lack `scoringConceding` — 8 with no `stats` block at
 *  all and 13 where the scoring/O-U sub-tab was simply not captured.
 */

import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { gunzipSync } from "node:zlib";
import { describe, expect, it } from "vitest";
import {
  buildNullMapReport,
  buildNullMapRow,
  hasGranularGoalsSource,
  NULL_MAP_FIELDS,
  type NullMapFixture,
} from "../src/index.js";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");
const GOLDEN_SIDECAR = join(
  ROOT,
  "docs/evidence/golden/2026-10-02/sportybet_sidecar_2026-10-02.reparsed.json.gz"
);

interface GoldenEvent {
  eventId?: string;
  home?: string;
  away?: string;
  league?: string;
  stats?: Record<string, unknown> | null;
  xg?: unknown;
  availability?: unknown;
  weather?: unknown;
  referee?: unknown;
  liveInjuries?: unknown;
}

const goldenEvents: GoldenEvent[] = (
  JSON.parse(gunzipSync(readFileSync(GOLDEN_SIDECAR)).toString("utf8")) as {
    events: GoldenEvent[];
  }
).events;

/** The sidecar detail the adapter hands the engine as `fx.rawScraped`, rebuilt
 *  exactly as `parseSidecarEvent` assembles it. */
function rawScrapedOf(ev: GoldenEvent): Record<string, unknown> {
  const base = ev.stats ?? null;
  const xg = ev.xg ?? null;
  const availability = ev.availability ?? null;
  const weather = ev.weather ?? null;
  const referee = ev.referee ?? null;
  const liveInjuries = ev.liveInjuries ?? null;
  const stats =
    base != null ||
    xg != null ||
    availability != null ||
    weather != null ||
    referee != null ||
    liveInjuries != null
      ? {
          ...(base ?? {}),
          ...(xg != null ? { xg } : {}),
          ...(availability != null ? { availability } : {}),
          ...(weather != null ? { weather } : {}),
          ...(referee != null ? { referee } : {}),
          ...(liveInjuries != null ? { liveInjuries } : {}),
        }
      : null;
  return { eventId: ev.eventId, stats, statscoverage: null };
}

const fixtures: NullMapFixture[] = goldenEvents.map((ev) => {
  const raw = rawScrapedOf(ev);
  return {
    key: ev.eventId ?? `${ev.home}|${ev.away}`,
    fixture: `${ev.home} v ${ev.away}`,
    league: ev.league ?? "",
    stats: raw,
    hasGoalsSource: hasGranularGoalsSource(raw),
  };
});

const census = buildNullMapReport(fixtures, { mode: "shadow" });
const missing = census?.missingByField ?? {};

describe("X1 — the null map audits the sidecar's stats, not the projection", () => {
  it("reads the COMMITTED golden capture (224 events, gzipped)", () => {
    expect(goldenEvents).toHaveLength(224);
    expect(census?.fixturesAudited).toBe(224);
    expect(census?.fieldCount).toBe(NULL_MAP_FIELDS.length);
  });

  it("recentGoals / scoringConceding / recentMatchDetails are present, not 206/206 absent", () => {
    // The audit's acceptance bound. Tightened to the measured truth for the two
    // blocks the feed effectively always delivers; scoringConceding keeps the
    // plan's ≤ 21 bar, which is exactly the count of events that lack it.
    expect(missing.recentGoals).toBe(8);
    expect(missing.recentMatchDetails).toBe(8);
    expect(missing.scoringConceding).toBeLessThanOrEqual(21);
    expect(missing.scoringConceding).toBe(21);
  });

  it("reports the FULL measured per-field census of the 2026-10-02 feed", () => {
    // Present-and-non-empty counts over all 224 events, measured from the
    // committed capture. Exact numbers, not bounds: a bound would let a later
    // regression in the READING through, which is the defect this test exists
    // to catch. The three blocks the old code could never see are the ones that
    // moved most (206 absent → 8 / 21 / 8).
    expect(missing).toEqual({
      xg: 199,
      goals: 80,
      overunder: 39,
      scoringConceding: 21,
      recentMatchDetails: 8,
      recentGoals: 8,
      h2h: 44,
      standings: 98,
      form: 8,
      availability: 215,
      lineup: 203,
      possessionValue: 47,
      recentCorners: 20,
      disciplinary: 24,
    });
  });

  it("resolves the adapter's RENAMED blocks too, so a projection-only caller is not 206/206", () => {
    // `fx.stats` calls these `recentMatches` / `corners` / `cards`. A census
    // handed the projection must still find them — otherwise the same three
    // fields read as absent for every fixture, which is the X1 shape.
    const projected = buildNullMapRow({
      key: "renamed",
      fixture: "A v B",
      league: "L",
      stats: {
        recentMatches: { home: [{ venue: "home", gf: 1, ga: 0 }] },
        corners: { home: { for: 5, against: 4 } },
        cards: { home: { yellowAvg: 2, redAvg: 0.2 } },
      },
    });
    expect(projected.missing).not.toContain("recentMatchDetails");
    expect(projected.missing).not.toContain("recentCorners");
    expect(projected.missing).not.toContain("disciplinary");
    expect(projected.presentCount).toBe(3);
  });

  it('an empty/null/[]/"" block stays ABSENT — the rule did not loosen to fit', () => {
    const row = buildNullMapRow({
      key: "blank",
      fixture: "C v D",
      league: "L",
      // Present keys holding nothing are absent; a sibling `stats` sub-object is
      // read too, so a populated inner block is not lost to a blank outer one.
      stats: {
        recentGoals: {},
        scoringConceding: null,
        recentMatchDetails: [],
        h2h: "",
        stats: { recentGoals: { home: { avg: 1.4 }, away: {} } },
      },
    });
    expect(row.missing).toContain("scoringConceding");
    expect(row.missing).toContain("recentMatchDetails");
    expect(row.missing).toContain("h2h");
    expect(row.missing).not.toContain("recentGoals"); // resolved from .stats
    expect(row.presentCount).toBe(1);
  });

  it("only the eight events with no stats block at all have no goals source", () => {
    // 216/224 events carry a granular goals block; the eight with no `stats`
    // at all are the only no-source fixtures (the old projection-only read
    // reported 56, inventing 48 "priced off a prior" fixtures).
    expect(census?.noGoalsSourceCount).toBe(8);
    expect(census?.noGoalsSource).toHaveLength(8);
    const noStats = goldenEvents.filter((ev) => ev.stats == null).length;
    expect(noStats).toBe(census?.noGoalsSourceCount);
  });
});

describe("X1 — the census shape is unchanged", () => {
  it("still reports mean coverage over the audited fixtures", () => {
    expect(census?.mode).toBe("shadow");
    // Mean share of the 14 audited blocks present per fixture, measured from
    // the capture: (224*14 - 1014 absent) / (224*14) = 2122/3136. The old
    // projection-only read reported 0.355 on the 206 analysed fixtures.
    expect(census?.meanCoverageShare).toBeCloseTo(2122 / 3136, 12);
    expect(census?.fixtures.length).toBeGreaterThan(0);
    expect(typeof census?.note).toBe("string");
  });
});
